#!/usr/bin/env python3
"""Reference for the register contract of each listed arm64 function.

Uses the image and instruction readers, never a native reader's conclusions.
The input is read only as data. See docs/swift/SWIFT_FUNCTION_REGISTERS_CONTRACT.md.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
import importlib.util
from pathlib import Path
import struct
import sys
from typing import NamedTuple


def _reader():
    path = Path(__file__).with_name('swift_static_data_reference.py')
    spec = importlib.util.spec_from_file_location('register_image_reader', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


D = _reader()
A, W, M = D.A, D.W, D.M
Refusal, canonical = M.Refusal, M.canonical
MODEL = 'swift-function-registers-v2'
KIND = 'airs.swift-function-registers'
FUNCTION_LIMIT, WORD_LIMIT, WORK_LIMIT = 100_000, 8_388_608, 16_777_216
BODY_LIMIT, STATE_LIMIT, EXIT_LIMIT = 4096, 4096, 32
FRAME_LIMIT, SPAN_LIMIT = 1_048_576, 64
# X0...X30, a gap for SP/XZR, V0...V31. A vector bit only tracks its low part.
ALL = ((1 << 64) - 1) ^ (1 << 31)
LINK = 1 << 30
INPUT = ALL ^ LINK
SAVED = sum(1 << r for r in (*range(19, 30), *range(40, 48)))
SAVEABLE = SAVED | LINK


class Blocked(Exception):
    """The first path that cannot be completed."""


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def answer(mask, reason, vector, conditional=False):
    names = [f'x{r}' if r < 32 else f'{vector}{r - 32}' for r in bits(mask)]
    if reason:
        return {'state': 'unknown', 'reason': reason, 'registers': names}
    return {'state': 'byConvention' if conditional else 'complete', 'registers': names}


UNTOUCHED, FULL, NARROW, IMPORT_RESULT, UNKNOWN_WIDTH = 1, 2, 4, 8, 16
WRITES = {'full': FULL, 'narrow': NARROW, 'unknownWidth': UNKNOWN_WIDTH}
RESULTS = ('x0', 'x1', 'd0')


def result_answer(mask, reason, conditional):
    if not mask:
        return {'state': 'unknown', 'reason': reason}
    if mask & (IMPORT_RESULT | UNKNOWN_WIDTH):
        return {'state': 'unknown', 'reason': 'importedResult' if mask & IMPORT_RESULT else 'unknownWidth'}
    known = {'state': 'byConvention' if conditional else 'complete'}
    if mask & UNTOUCHED:
        return dict(known, written=False)
    return dict(known, written=True, width={FULL: 'full', NARROW: 'narrow', FULL | NARROW: 'mixed'}[mask])


class Summary(NamedTuple):
    kept: int
    preservation_reason: str | None
    inputs: int
    inputs_reason: str | None
    exits: tuple = ()
    escapes: bool = False
    borrow: tuple | None = None
    conditional: bool = False
    results: tuple = (0, 0, 0)

    def row(self, start):
        return {'address': M.hexadecimal(start), **({'usesConvention': True} if self.conditional else {}),
                'preservation': answer(self.kept, self.preservation_reason, 'd', self.conditional),
                'inputs': answer(self.inputs, self.inputs_reason, 'v'),
                'results': {key: result_answer(mask, self.preservation_reason, self.conditional)
                            for key, mask in zip(RESULTS, self.results)}}


def unknown(reason):
    return Summary(0, reason, 0, reason)


# §5. A confirmed import is a condition for a separate answer, never a proof.
IMPORTED = Summary(SAVED, None, 0, 'importedCall', (SAVED | LINK,), conditional=True, results=(IMPORT_RESULT,) * 3)


def import_layout(image):
    """Only regular, named dependencies in the two-level namespace, counting every load kind."""
    cursor, ordinal, libraries = 32, 0, set()
    protections, offsets = {}, {}
    segments = iter(image.segments)
    for _ in range(struct.unpack_from('<I', image.data, 16)[0]):
        cmd, size = struct.unpack_from('<II', image.data, cursor)
        if cmd in (0x0C, 0x80000018, 0x8000001F, 0x20, 0x80000023):
            ordinal += 1
            if cmd == 0x0C and size >= 24 and ordinal <= 240:
                start, marker = struct.unpack_from('<II', image.data, cursor + 8)
                plain = start >= 24
                if marker == 0x1A741800:
                    plain = size >= 28 and start == 28 and struct.unpack_from('<I', image.data, cursor + 24)[0] == 0
                if plain and start < size:
                    end = image.data.find(b'\0', cursor + start, cursor + size)
                    if end > cursor + start:
                        try:
                            image.data[cursor + start:end].decode('utf-8')
                        except UnicodeDecodeError:
                            pass
                        else:
                            libraries.add(ordinal)
        elif cmd == M.LC_SEGMENT_64:
            segment = next(segments)
            protections[segment] = struct.unpack_from('<I', image.data, cursor + 60)[0]
            if segment.name == b'__TEXT':
                for i, (_, address, _) in enumerate(segment.sections):
                    offsets[address] = struct.unpack_from('<I', image.data, cursor + 72 + 80 * i + 48)[0]
        cursor += size
    return libraries, protections, offsets


def regular_binding(reader, slot, libraries):
    """A format-1 entry in a closed 64-bit chain. Reject addends and weak or special selectors."""
    image, fixups = reader.image, reader.fixups
    raw = int.from_bytes(image.read(slot, 8), 'little')
    index = raw & 0xFFFFFF
    if not raw >> 63 or raw >> 24 & 0x7FFFFFF or index >= fixups.import_count:
        return False
    record = struct.unpack_from('<I', fixups.blob, fixups.imports + 4 * index)[0]
    if record & 0x1FF not in libraries:  # includes the weak bit
        return False
    name_at = fixups.symbols + (record >> 9)
    if fixups.blob.find(b'\0', name_at, name_at + 257) <= name_at:
        return False
    try:
        kind, name = fixups.resolve(slot)
    except M.Declined:
        return False
    segment = image.segment_of(slot, 8)
    starts = struct.unpack_from('<I', fixups.blob, 4)[0]
    at = fixups.table[image.segments.index(segment)]
    length = struct.unpack_from('<I', fixups.blob, at)[0]
    pages = struct.unpack_from('<H', fixups.blob, at + 20)[0]
    if (starts < 28 or at < starts + 4 + 4 * len(fixups.table) or length < 22 + 2 * pages or
            at + length > fixups.imports or fixups.imports + 4 * fixups.import_count > fixups.symbols):
        return False
    page = (segment.address, (slot - segment.address) // 0x4000)
    return (kind == 'import' and name and page not in fixups.broken and
            not name.startswith(('$s', '$S', '_T')))


def register_imports(reader, records):
    """Admit only disjoint, bounded, ordinary stub sections with scratch-register veneers."""
    image, fixups = reader.image, reader.fixups
    flags = struct.unpack_from('<I', image.data, 24)[0]
    if (flags & 0x180 != 0x80 or image.opcode_commands or fixups.failure or fixups.table is None
            or fixups.imports_format != 1 or not set(fixups.formats) <= {2, 6}
            or len(image.segments) > 128 or len(records) % 8):
        return set()
    text = [s for s in image.segments if s.name == b'__TEXT']
    if len(text) != 1 or len(text[0].sections) > 4096 or len(reader.stubs) > 64:
        return set()
    libraries, protections, offsets = import_layout(image)
    spans = sorted((s.offset, s.offset + s.filesize) for s in image.segments if s.filesize)
    if (not libraries or protections[text[0]] != 5 or
            any(end > start for (_, end), (start, _) in zip(spans, spans[1:]))):
        return set()
    code, size = reader.code
    if (image.segment_of(code, size) is not text[0] or
            offsets.get(code) != text[0].offset + code - text[0].address):
        return set()
    for offset, length, _ in struct.iter_unpack('<IHH', records):
        if length and not code <= image.base + offset <= code + size - length:
            return set()
    found = set()
    count = 0
    for start, length, stride in reader.stubs:
        if not length:
            continue
        if (start % 4 or stride != 12 or length % 12 or image.segment_of(start, length) is not text[0]
                or offsets.get(start) != text[0].offset + start - text[0].address
                or start + length >= 1 << 64 or start < code + size and code < start + length):
            continue
        overlaps = sum(bool(n and lo < start + length and start < lo + n) for _, lo, n in text[0].sections)
        if overlaps != 1:
            continue
        count += length // stride
        if count > 65_536:
            return set()
        blob = image.read(start, length)
        for index, words in enumerate(struct.iter_unpack('<3I', blob)):
            if words[0] != 0xD503201F and W.rd(words[0]) not in (16, 17):
                continue
            address = start + index * stride
            slot = reader.stub_slot(words, address)
            if slot is None or slot % 8 or abs(slot - address) > 0x100008000:
                continue
            if words[0] != 0xD503201F and abs(A.decode_effect(words[0], address).value - address) > 0x100001000:
                continue
            segment = image.segment_of(slot, 8)
            if (segment is not None and segment.name in (b'__DATA_CONST', b'__DATA')
                    and protections[segment] in (1, 3) and regular_binding(reader, slot, libraries)):
                found.add(address)
    return found


# §1. Read the start deltas with a bound before allocating an array of instructions.
# Reuse the section and load-command selection of static data but retain the bytes of
# __text as a byte string. Data words are marked once, even when data ranges overlap.
class Code:
    def __init__(self, data):
        self.reader = D.Reader(data)
        self.info = self.reader.metadata['image']
        self.starts = []
        self.imports = set()
        self.data = bytearray()
        self.declined = self.read()

    def read(self):
        reader, image = self.reader, self.reader.image
        if reader.code is None or reader.code[0] % 4 or not image.mapped(*reader.code):
            return 'noCode'
        start, size = reader.code
        if size // 4 > WORD_LIMIT:
            raise Refusal('workLimit')
        tables = {key: reader.linkedit_data(key) for key in reader.linkedit}
        if None in tables.values():
            return 'functionStarts'
        stream = tables.get(D.LC_FUNCTION_STARTS, b'')
        pos, address = 0, image.base
        self.end = start + size
        while pos < len(stream):
            delta = 0
            for i in range(10):
                if pos >= len(stream):
                    return 'functionStarts'
                byte = stream[pos]
                pos += 1
                delta += (byte & 127) << (7 * i)
                if byte < 128:
                    break
            else:
                return 'functionStarts'
            if not delta:
                break
            address += delta
            if address > D.MASK:
                return 'functionStarts'
            if start <= address < self.end:
                if address % 4:
                    return 'functionStarts'
                if len(self.starts) == FUNCTION_LIMIT:
                    raise Refusal('workLimit')
                self.starts.append(address)
        if not self.starts:
            return 'noFunctionStarts'
        self.base = start
        self.text = image.read(start, size)
        entries = tables.get(D.LC_DATA_IN_CODE, b'')
        if entries:
            # The start stream and data-in-code table share the static reader's work limit.
            charged = pos + 8 * (len(entries) // 8)
            count = size // 4
            self.data = bytearray(count)
            for at in range(0, len(entries) - 7, 8):
                offset, length = struct.unpack_from('<IH', entries, at)
                first = image.base + offset - start
                lo, hi = max(0, first // 4), min(count, (first + length + 3) // 4)
                if length and first < size and first + length > 0:
                    charged += (min(first + length, size) + 3) // 4 - lo
                    if charged > M.WORK_LIMIT:
                        raise Refusal('workLimit')
                if length and hi > lo:
                    self.data[lo:hi] = b'\1' * (hi - lo)
        if self.info['architecture'] == 'arm64':
            self.imports = register_imports(reader, entries)
        return None

    def body(self, start, end):
        start_index = (start - self.base) // 4
        result = []
        for i in range((end - start) // 4):
            index = start_index + i
            if self.data and self.data[index]:
                result.append((None, None))
            else:
                word = struct.unpack_from('<I', self.text, index * 4)[0]
                result.append((word, A.decode_effect(word, start + 4 * i)))
        return result


# §4. The private interval is [sp, 0). A saved word identifies which register's
# entry value is there. The separate initialized set includes ordinary stores too.
class Frame:
    def __init__(self, state):
        self.live, self.sp, aliases, saves, self.initialized = state
        self.aliases, self.saves = dict(aliases), dict(saves)

    def freeze(self):
        return (self.live, self.sp, tuple(sorted(self.aliases.items())),
                tuple(sorted(self.saves.items())), self.initialized)

    def replace(self, r):
        self.live &= ~(1 << r)
        self.aliases.pop(r, None)

    @staticmethod
    def depth(value):
        if not -FRAME_LIMIT <= value <= 0 or value % 16:
            raise Blocked('frameAddress')

    def set_sp(self, value):
        self.depth(value)
        if value > self.sp:
            if any(a < value < a + 8 for a in self.saves):
                raise Blocked('partialSave')
            self.saves = {a: r for a, r in self.saves.items() if a >= value}
            self.initialized = tuple((max(a, value), b) for a, b in self.initialized if b > value)
        self.sp = value

    def inside(self, address, width, depth):
        if address < min(self.sp, depth):
            raise Blocked('frameAddress')
        if address + width > 0:
            raise Blocked('callerStack')

    def load(self, address, width, register=None):
        """(restored, consumed inputs) including reads through a borrowed address."""
        end = address + width
        if not any(a <= address and end <= b for a, b in self.initialized):
            raise Blocked('uninitializedFrame')
        if register is not None and width == 8 and self.saves.get(address) == register:
            return True, 0
        used = 0
        for a, r in self.saves.items():
            if a < end and address < a + 8:
                used |= 1 << r
        return False, used & INPUT

    def write(self, address, width, register):
        end = address + width
        for a in tuple(self.saves):
            if address < a + 8 and a < end:
                if a < address or a + 8 > end:
                    raise Blocked('partialSave')
                del self.saves[a]
        spans = []
        for lo, hi in sorted((*self.initialized, (address, end))):
            if spans and lo <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], hi))
            else:
                spans.append((lo, hi))
        self.initialized = tuple(spans)
        save = width == 8 and bool(self.live & SAVEABLE & (1 << register))
        if save:
            self.saves[address] = register
        if len(self.saves) > SPAN_LIMIT or len(spans) > SPAN_LIMIT:
            raise Blocked('functionLimit')
        return save


def memory_form(word, effect):
    """Ordinary single and paired accesses with no ambiguous destination or base."""
    if not W.modelled_access(word):
        raise Blocked('instruction')
    if effect.kind == 'load' and len(effect.registers) != len(set(effect.registers)):
        raise Blocked('instruction')
    update = effect.rn is not None and W.changes_base(word, effect)
    if update and not effect.vector and effect.rn != 31 and effect.rn in effect.registers:
        raise Blocked('instruction')
    return update


def borrower(body):
    """The one supported way the callee can use an incoming private frame address."""
    if len(body) < 2:
        return None
    (word, load), (_, ret) = body[:2]
    if (ret and ret.kind == 'return' and ret.rn == 30 and load and load.kind == 'load'
            and len(load.registers) == 1 and load.rn not in (None, 31) and load.offset is not None
            and W.modelled_access(word) and not W.changes_base(word, load)):
        return load.rn, load.offset, load.width
    return None


def result_flow(start, body, finished, imports):
    """Last writes on a closed frame graph. Each new visit adds at least one of 15 bits."""
    state = [(0, 0, 0)] * len(body)
    queue = deque()
    exits = (0, 0, 0)

    def enqueue(i, incoming):
        merged = tuple(a | b for a, b in zip(state[i], incoming))
        if state[i] != merged:
            state[i] = merged
            queue.append(i)

    enqueue(0, (UNTOUCHED,) * 3)
    visits = 0
    while queue:
        i = queue.popleft()
        visits += 1
        if visits > 15 * len(body):
            raise Refusal('workLimit')
        current = state[i]
        word, effect = body[i]
        kind = effect.kind
        if kind == 'trap':
            continue
        if kind in ('branch', 'branch_if'):
            dest = (effect.target - start) // 4
            if 0 <= dest < len(body):
                enqueue(dest, current)
                if kind == 'branch_if':
                    enqueue(i + 1, current)
                continue
        if kind in ('call', 'branch'):
            callee = finished.get(effect.target)
            if callee is None and effect.target in imports:
                callee = IMPORTED
            current = tuple((old if out & UNTOUCHED else 0) | (out & ~UNTOUCHED)
                            for old, out in zip(current, callee.results))
        elif kind != 'return':
            widths = W.register_result_widths(word, effect)
            current = tuple(WRITES[width] if width else old for width, old in zip(widths, current))
        if kind in ('branch', 'return'):
            exits = tuple(a | b for a, b in zip(exits, current))
        else:
            enqueue(i + 1, current)
    return exits


class Walk:
    """One function, expanded only against final summaries. No call-stack recursion."""

    def __init__(self, start, body, finished, imports=()):
        self.start, self.body, self.finished = start, body, finished
        self.imports = imports
        self.conditional = False
        self.pending = deque()
        self.queued = set()
        self.visits = 0
        self.enqueue(0, (ALL, 0, (), (), ()))
        self.inputs, self.incomplete = 0, None
        self.exits = set()
        self.escapes = False

    def enqueue(self, i, state):
        # Keep one extra cursor so a preceding blocker can still win over the state limit.
        cursor = (i, state)
        if len(self.queued) <= STATE_LIMIT and cursor not in self.queued:
            self.queued.add(cursor)
            self.pending.append(cursor)

    def use(self, frame, register):
        self.inputs |= frame.live & INPUT & (1 << register)

    def memory(self, frame, word, effect):
        update = memory_form(word, effect)
        base = effect.rn
        if base is not None:
            self.use(frame, base)
        if W.is_register_offset(word):
            index = W.rm(word)
            self.use(frame, index)
            if index in frame.aliases or base == 31 or base in frame.aliases:
                raise Blocked('frameAddress')
        location = frame.sp if base == 31 else frame.aliases.get(base)
        new_sp = frame.sp
        if location is not None:
            if effect.offset is None or effect.step is None:
                raise Blocked('frameAddress')
            if base == 31 and update:
                new_sp += effect.step
                frame.depth(new_sp)
            frame.inside(location + effect.offset, effect.size, new_sp)
        for i, register in enumerate(effect.registers):
            number = register + (32 if effect.vector else 0)
            if location is not None:
                place = location + effect.offset + effect.width * i
            if effect.kind == 'load':
                frame.replace(number)
                if location is not None:
                    restored, used = frame.load(place, effect.width, number)
                    self.inputs |= used
                    if restored:
                        frame.live |= 1 << number
            else:
                if number in frame.aliases:
                    raise Blocked('frameEscape')
                if location is None or not frame.write(place, effect.width, number):
                    self.use(frame, number)
        if update:
            if base == 31:
                frame.set_sp(new_sp)
            else:
                frame.replace(base)
                if location is not None:
                    frame.aliases[base] = location + effect.step

    def process(self, frame, word, effect):
        """A word other than a control transfer or a load/store."""
        kind = effect.kind
        if (kind == 'update' or (kind == 'none' and W.modelled_access(word))
                or (W.is_hint(word) and word != 0xD503201F)):
            raise Blocked('instruction')
        sources = W.source_registers(word, effect)
        for r in sources:
            self.use(frame, r)
        vectors = W.register_fp_sources(word)
        if vectors == 'unknown':
            # An independent gap must also prevent propagation after an earlier import.
            self.incomplete = 'vectorRead'
            if kind != 'vector' or any(r != 31 for r in sources):
                raise Blocked('vectorRead')
        elif vectors is not None:
            for r in vectors:
                self.use(frame, r + 32)

        if kind == 'add':
            src, dest, delta = effect.rn, effect.rd, effect.value
            address = frame.sp if src == 31 else frame.aliases.get(src)
            if dest == 31:
                if address is None:
                    raise Blocked('frameAddress')
                frame.set_sp(address + delta)
                return
        elif kind == 'move':
            src, dest, delta = effect.rm, effect.rd, 0
            address = frame.aliases.get(src)
        else:
            if (effect.writes_sp or W.adds_or_subtracts_from_sp(word)
                    or any(r in frame.aliases for r in sources)):
                raise Blocked('frameAddress')
            for r in effect.writes:
                frame.replace(r)
            for r in effect.vector_writes:
                # Only a whole V copy has one vector source and writes a vector destination.
                if vectors != (r,):
                    frame.replace(32 + r)
            return
        if dest != 31 and (src != dest or delta):
            frame.replace(dest)
            if address is not None:
                frame.aliases[dest] = address + delta

    @staticmethod
    def return_state(frame):
        if frame.sp or not frame.live & LINK:
            raise Blocked('returnState')

    def exit(self, frame):
        self.exits.add(frame.live)
        self.escapes |= bool(frame.aliases)
        if len(self.exits) > EXIT_LIMIT:
            raise Blocked('functionLimit')

    def call(self, frame, target, continuation):
        callee = self.finished.get(target)
        if callee is None and target in self.imports:
            callee = IMPORTED
        if callee is None:
            raise Blocked('externalCall' if continuation is not None else 'outsideFunction')
        if callee.preservation_reason or (callee.inputs_reason and
                                          not (callee.conditional and callee.inputs_reason == 'importedCall')):
            raise Blocked('calleeUnknown')
        if continuation is None:
            self.return_state(frame)
        if callee.conditional:
            if any(r != 29 for r in frame.aliases):
                raise Blocked('frameEscape')
            self.conditional = True
            self.incomplete = self.incomplete or 'importedCall'
        self.inputs |= callee.inputs & frame.live
        if callee.escapes:
            raise Blocked('frameEscape')
        for r, address in frame.aliases.items():
            if r == 30 or not callee.inputs & (1 << r):
                continue
            if not callee.borrow or callee.borrow[0] != r:
                raise Blocked('frameEscape')
            _, offset, width = callee.borrow
            frame.inside(address + offset, width, frame.sp)
            self.inputs |= frame.load(address + offset, width)[1]

        # Never merge the intact bits of two different returns into a fictitious exit.
        if continuation is not None:
            frame.replace(30)
        for mask in callee.exits:
            next_frame = Frame(frame.freeze())
            next_frame.live &= mask
            next_frame.aliases = {r: a for r, a in frame.aliases.items() if mask & (1 << r)}
            if continuation is None:
                self.exit(next_frame)
            else:
                self.enqueue(continuation, next_frame.freeze())

    def step(self, i, frame):
        word, effect = self.body[i]
        if effect is None:
            raise Blocked('dataInCode' if word is None else 'instruction')
        kind = effect.kind
        if kind == 'return':
            if effect.rn != 30:
                raise Blocked('returnState')
            self.return_state(frame)
            self.exit(frame)
        elif kind == 'trap':
            return
        elif kind in ('call_register', 'branch_register'):
            self.use(frame, effect.rn)
            raise Blocked('indirectCall' if kind == 'call_register' else 'indirectBranch')
        elif kind == 'call':
            self.call(frame, effect.target, i + 1)
        elif kind in ('branch', 'branch_if'):
            dest = (effect.target - self.start) // 4
            if kind == 'branch_if':
                self.process(frame, word, effect)
                self.enqueue(i + 1, frame.freeze())
            elif not 0 <= dest < len(self.body):
                self.call(frame, effect.target, None)
                return
            self.enqueue(dest, frame.freeze())
        else:
            if kind in ('load', 'store'):
                self.memory(frame, word, effect)
            else:
                self.process(frame, word, effect)
            self.enqueue(i + 1, frame.freeze())

    def run(self):
        try:
            while self.pending:
                index, state = self.pending.popleft()
                if not 0 <= index < len(self.body):
                    raise Blocked('outsideFunction')
                if self.visits == STATE_LIMIT:
                    raise Blocked('functionLimit')
                self.visits += 1
                self.step(index, Frame(state))
        except Blocked as stop:
            return Summary(0, str(stop), self.inputs, self.incomplete or str(stop), conditional=self.conditional)
        if not self.exits:
            return Summary(0, 'noReturn', self.inputs, self.incomplete, conditional=self.conditional)
        kept = SAVED
        for mask in self.exits:
            kept &= mask
        return Summary(kept, 'notRestored' if kept != SAVED else None, self.inputs, self.incomplete,
                       tuple(sorted(self.exits)), self.escapes, borrower(self.body), self.conditional,
                       result_flow(self.start, self.body, self.finished, self.imports))


def dependencies(start, body, starts):
    """Callees and tail targets from this entry, excluding dead instructions after terminators."""
    found, visited, queue = set(), set(), [0]
    while queue:
        i = queue.pop()
        if i in visited or not 0 <= i < len(body):
            continue
        visited.add(i)
        effect = body[i][1]
        if not effect or effect.kind in ('return', 'trap', 'call_register', 'branch_register'):
            continue
        if effect.kind in ('branch', 'branch_if'):
            dest = (effect.target - start) // 4
            if 0 <= dest < len(body):
                queue.append(dest)
            elif effect.kind == 'branch' and effect.target in starts:
                found.add(effect.target)
            if effect.kind == 'branch':
                continue
        elif effect.kind == 'call' and effect.target in starts:
            found.add(effect.target)
        queue.append(i + 1)
    return found


def summaries(code):
    """Resolve the dependency graph bottom up. Unresolved nodes need a call cycle."""
    starts = code.starts
    if code.info['architecture'] == 'arm64e':
        return {a: unknown('arm64e') for a in starts}
    ends = dict(zip(starts, [*starts[1:], code.end]))
    finished, needed, callers = {}, {}, defaultdict(list)
    ready = deque()
    for start, end in ends.items():
        if (end - start) // 4 > BODY_LIMIT:
            finished[start] = unknown('functionLimit')
            targets = set()
        else:
            targets = dependencies(start, code.body(start, end), ends)
        needed[start] = len(targets)
        if not targets:
            ready.append(start)
        for target in targets:
            callers[target].append(start)

    work = 0
    while ready:
        start = ready.popleft()
        if start not in finished:
            walk = Walk(start, code.body(start, ends[start]), finished, code.imports)
            finished[start] = walk.run()
            work += walk.visits
            if work > WORK_LIMIT:
                raise Refusal('workLimit')
        for caller in callers.pop(start, ()):
            needed[caller] -= 1
            if not needed[caller]:
                ready.append(caller)
    for start in starts:
        if start not in finished:
            finished[start] = unknown('dependencyCycle')
    return finished


def read_function_registers(data: bytes) -> dict:
    code = Code(data)
    functions = []
    counts = {'functions': 0, 'preservationComplete': 0, 'preservationByConvention': 0, 'inputsComplete': 0,
              'resultsComplete': 0, 'resultsByConvention': 0}
    result = {'kind': KIND, 'model': MODEL, 'schemaVersion': 1, 'image': code.info,
              'functions': functions, 'counts': counts}
    if code.declined:
        result['declined'] = code.declined
        return result
    finished = summaries(code)
    meter = code.reader.m
    meter.items = meter.strings = 0
    if not meter.fits(result):
        raise Refusal('documentLimit')
    for start in code.starts:
        item = finished[start]
        row = item.row(start)
        if not meter.fits([row]):
            raise Refusal('documentLimit')
        functions.append(row)
        counts['functions'] += 1
        counts['preservationComplete'] += row['preservation']['state'] == 'complete'
        counts['preservationByConvention'] += row['preservation']['state'] == 'byConvention'
        counts['inputsComplete'] += item.inputs_reason is None
        if all(info['state'] != 'unknown' for info in row['results'].values()):
            counts['resultsByConvention' if item.conditional else 'resultsComplete'] += 1
    return result


def lines(document: dict) -> bytes:
    header = {key: value for key, value in document.items() if key != 'functions'}
    uuid = document['image'].get('uuid')
    image = {'image': uuid} if uuid is not None else {}
    return canonical(dict(header, row='image')) + b''.join(
        canonical(dict(row, row='function', **image)) for row in document['functions'])


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read preserved registers, inputs and result writes of arm64 functions.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--lines', action='store_true')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        doc = read_function_registers(M.select_slice(data, options.arch))
        sys.stdout.buffer.write(lines(doc) if options.lines else canonical(doc))
    except Refusal as error:
        print(error.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
