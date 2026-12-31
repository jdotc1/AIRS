"""The rows of a view tree that come from code: actions of buttons and content closures of scenes.

docs/swift/SWIFT_VIEW_TREES_CONTRACT.md §8. Inspected bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path
import re
import struct

import swift_static_data_reference as D
import swift_view_trees_captures as K
import swift_view_trees_literals as L
import swift_view_trees_sources as S

# §8.2 The initializers that are read: symbol → (kind, register of the function, of its context).
# The table is written by scripts/gen-swift-view-trees-initializers.py.
TABLE = Path(__file__).resolve().parents[1] / 'docs/swift/swift_view_trees_initializers.json'


def initializers() -> dict:
    return json.loads(TABLE.read_text())['initializers'] if TABLE.exists() else {}


OTHER_BUTTON = re.compile(r'\$s7SwiftUI6ButtonV.*fC')
ALLOCATION = 'swift_allocObject'
CAPTURE_LIMIT = 64
# §8.5 The calls whose `String` arguments are read: symbol → the first register of each. A register
# outside this list can still hold what an earlier statement left there.
STRINGS = {
    '$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC': (0,),
    '$s7SwiftUI5ImageV10systemNameACSS_tcfC': (0,),
    '$s7SwiftUI5LabelVA2A4TextVRszAA5ImageVRs_rlE_06systemE0ACyAeGGAA18LocalizedStringKeyV_SStcfC': (4,),
}
BOX_KIND = 0x400
CLEAR_FLAG = 0x12000002  # `and w2, wN, #1`, without its source register
KEY = '$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC'


def calls_of(data: bytes):
    """The reader of the static data, its address flow and the state before every call."""
    readings: dict[int, dict] = {}  # by function: the calls of its last reading
    current: dict = {}
    found: list = []
    plain = D.Flow

    class Recording(plain):
        def follow(self, number, *args, **options):
            # A function can be read several times, and only the last reading is used.
            nonlocal current
            current = readings[number] = {}
            return super().follow(number, *args, **options)

        def call(self, state, target, place, facts, depth=0):
            if not found:
                found.append(self)
            if depth == 0:
                # A call block is walked once for each path to it: a register has a value at the call
                # only when every walk gives the same one.
                symbol = self.symbol_of(target) if target else None
                held = {r: state.regs.get(r) for r in range(8)}
                before = current.get(place)
                if before is not None:
                    held = {r: v if before[1][r] == v else None for r, v in held.items()}
                current[place] = (symbol, held)
            return super().call(state, target, place, facts, depth)

    D.Flow = Recording
    try:
        reader = D.Reader(data)
        reader.document()
    finally:
        D.Flow = plain
    calls = {place: call for reading in readings.values() for place, call in reading.items()}
    return reader, (found[0] if found else None), calls


class Code:
    def __init__(self, data: bytes):
        self.reader, self.flow, self.calls = calls_of(data)
        flow = self.flow
        self.starts = [flow.base + 4 * s for s in flow.starts] if flow else []
        self.known = set(self.starts)

    def words(self, address: int):
        """(address, word) of the function that starts at an address."""
        i = bisect.bisect_left(self.starts, address)
        base = self.flow.base
        for index in range(self.flow.starts[i], self.flow.ends[i]):
            yield base + 4 * index, self.flow.words[index]

    def containing(self, place: int) -> int | None:
        i = bisect.bisect_right(self.starts, place) - 1
        return self.starts[i] if i >= 0 else None

    def leads_to(self, function: int) -> set[int]:
        """§8.1: the functions that one function branches to or forms the address of."""
        pages: dict[int, int] = {}
        found = set()
        for at, word in self.words(function):
            rd, rn = word & 31, word >> 5 & 31
            if word & 0x7C000000 == 0x14000000:  # B, BL
                offset = word & 0x3FFFFFF
                found.add(at + 4 * (offset - (offset >> 25 << 26)))
            elif word & 0x1F000000 == 0x10000000:  # ADR, ADRP
                offset = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
                offset -= offset >> 20 << 21
                if word >> 31:
                    pages[rd] = (at & ~0xFFF) + (offset << 12)
                else:
                    pages.pop(rd, None)
                    found.add(at + offset)
                continue
            elif word & 0xFFC00000 == 0x91000000 and rn in pages:  # ADD (immediate)
                found.add(pages[rn] + (word >> 10 & 0xFFF))
            pages.pop(rd, None)
        return found & self.known

    def key_before(self, place: int) -> int | None:
        """§8.6: the call of `LocalizedStringKey(stringLiteral:)` whose four result words are in `x0`
        to `x3` at `place`: the last such call on a straight line that nothing branches into, its
        words followed through moves between registers and through other calls."""
        flow, start = self.flow, self.containing(place)
        ops = [(at, flow.ops[(at - flow.base) // 4]) for at, _ in self.words(start)]
        targets = {op[3] for _, op in ops if op[0] in (D.B, D.COND)}
        index = (place - start) // 4
        for first in range(index - 1, -1, -1):
            at, op = ops[first]
            if at + 4 in targets or op[0] in D.BRANCHES and op[0] not in (D.BL, D.BLR):
                return None
            if op[0] == D.BL and symbol_name(flow.symbol_of(op[3])) == KEY:
                break
        else:
            return None
        held = {0: 0, 1: 1, 2: 2, 3: 3}  # register: which word of the key it holds
        for at, op in ops[first + 1:index]:
            word = flow.words[(at - flow.base) // 4]
            rd, rm = word & 31, word >> 16 & 31
            if word & 0xFFE0FFE0 == 0xAA0003E0:  # MOV between registers
                value = held.get(rm)
            elif word & 0xFFFFFC1F == CLEAR_FLAG:  # `and w2, wN, #1`: the key's flag, as it is
                value = held.get(word >> 5 & 31)
                value = value if value == 2 else None
            else:
                value = None
                if op[0] in (D.BL, D.BLR):  # a call keeps x19 to x28 only, outlined code maybe less
                    lost = L.lost_registers(flow, op[3]) if op[0] == D.BL else set()
                    held = {r: v for r, v in held.items() if 19 <= r <= 28 and r not in lost}
                    continue
                for register in op[2]:
                    held.pop(register, None)
                continue
            held.pop(rd, None)
            if value is not None:
                held[rd] = value
        return ops[first][0] if all(held.get(r) == r for r in range(4)) else None

    def forwards(self, function: int) -> int | None:
        """§8.3: where a function goes that only loads from its context and branches on."""
        for at, word in self.words(function):
            if word & 0xFC000000 == 0x14000000:  # B
                offset = word & 0x3FFFFFF
                target = at + 4 * (offset - (offset >> 25 << 26))
                return target if target in self.known else None
            # Anything but an LDR or an LDP of 64 bits and a MOV between registers is more than that.
            if word & 0xFFC00000 not in (0xF9400000, 0xA9400000) and word & 0xFFE0FFE0 != 0xAA0003E0:
                return None
        return None

    def captured(self, metadata: int, types) -> list | None:
        """§8.4: the types that the capture descriptor of a box's metadata names."""
        try:
            if struct.unpack('<Q', types.image.read(metadata, 8))[0] != BOX_KIND:
                return None  # not a box that the compiler made for captures
        except Exception as error:  # the reader of `types` declines with its own class
            if type(error).__name__ != 'Declined':
                raise
            return None
        found = self.reader.resolved(metadata + 16)
        if not found or 'address' not in found:
            return None
        at, image = int(found['address'], 16), types.image
        try:
            count, sources, _ = struct.unpack('<3I', image.read(at, 12))
            if sources or not 0 < count <= CAPTURE_LIMIT:
                return None
            names = []
            for i in range(count):
                field = at + 12 + 4 * i
                record, node = types.type_ref(image.direct(field))
                text = types.named(record, node).get('text')
                if text is None:
                    return None
                names.append(text)
        except Exception as error:  # a part of the image that cannot be read proves nothing
            if type(error).__name__ not in ('Declined', 'Refusal'):
                raise
            return None
        return names

    def context(self, term, types) -> dict:
        if term == ('c', 0):
            return {'captures': 'none'}
        if term and term[0] == 'r':
            target, arguments = term[1], term[2]
            if (self.flow.symbol_of(target) or '').lstrip('_') == ALLOCATION and arguments[0]:
                names = self.captured(arguments[0], types)
                if names is not None:
                    return {'captures': [{'type': name, 'value': 'unknown'} for name in names],
                            'box': '0x%x' % arguments[0]}
        return {'captures': 'unknown'}

    def value(self, term, context, types) -> dict:
        """§8.3, §8.4: the function, forwarder, address and captures of one closure value."""
        row = self.context(context, types)
        if not term or term[0] != 'a' or term[1] not in self.known:
            return row
        function = term[1]
        row['function'] = '0x%x' % function
        if row['captures'] == 'none':
            row['address'] = row['function']
        elif 'box' in row:
            row['forwarder'] = row['function']
            target = self.forwards(function)
            if target is not None:
                row['branchesTo'] = '0x%x' % target
        return row


def symbol_name(symbol: str | None) -> str:
    return '$' + symbol.partition('$')[2] if symbol and '$' in symbol else ''


def captured_values(captures, place: int, register: int, values: dict) -> list:
    """§8.4: the types of a box's captures, each with what the code stores into it or why not."""
    box = captures.box(place, register)
    types = [capture['type'] for capture in values['captures']]
    reason = box.get('reason') if box['state'] != 'box' else \
        None if box['metadata'] == int(values['box'], 16) else 'anotherBox'
    if reason:
        return [{'type': name, 'value': {'kind': 'unknown', 'reason': reason}} for name in types]
    return captures.values(box, types)


def rows_from_code(data: bytes, walk, types, described=None) -> None:
    """§8: add the `action` and `closure` rows under the roots that `walk` holds. `described`, the
    type entries of the metadata, asks for §8.9 on the rows that name no function."""
    code = Code(data)
    if code.flow is None:
        return
    found, taken, table = [], set(), initializers()
    for place, (symbol, regs) in sorted(code.calls.items()):
        name = symbol_name(symbol)
        entry = table.get(name)
        if entry is None:
            if OTHER_BUTTON.fullmatch(name):
                found.append((place, name, 'action', None))
            continue
        kind = entry['kind']
        value = code.value(regs.get(entry['function']), regs.get(entry['context']), types)
        found.append((place, name, kind, value))
        if kind == 'action':  # an action is not searched for what a body shows
            for key in ('function', 'address'):
                if key in value:
                    taken.add(int(value[key], 16))
    roots = [row for row in walk.rows if row['kind'] in ('app', 'body') and 'address' in row]
    addresses = {int(row['address'], 16) for row in roots}
    reader = L.Literals.from_image(data)
    tied: set = set()  # (call, register) of the strings that stand under a row of their initializer
    reached = {}
    for root in roots:
        start = int(root['address'], 16)
        seen, work = set(), [start] if start in code.known else []
        while work:
            function = work.pop()
            if function in seen:
                continue
            seen.add(function)
            work.extend(code.leads_to(function) - taken - (addresses - {start}))
        reached[root['id']] = seen
    captures = K.Captures.from_image(data) if any('box' in (value or {}) for *_, value in found) else None
    sources = None
    if described is not None:
        sources = S.Sources.from_image(data)
        sources.use(described)
    for root in roots:
        for place, name, kind, value in found:
            function = code.containing(place)
            if function not in reached[root['id']] or (kind == 'closure' and root['kind'] != 'app'):
                continue
            shared = sum(function in other for other in reached.values()) > 1
            evidence = ['call:0x%x' % place, 'symbol:' + name, 'function:0x%x' % function]
            if shared:
                evidence.append('sharedFunction')
            values = dict(value) if value is not None else {'captures': 'unknown'}
            if 'box' in values:
                values['captures'] = captured_values(captures, place, table[name]['context'], values)
            if sources and value is not None and 'function' not in values:  # §8.9
                stated = sources.of(place, table[name]['function'], table[name]['context'])
                evidence += stated.pop('evidence', [])
                values.update(stated)
            row = walk.add(kind, root['id'], kind, evidence=evidence, **values)
            walk.unknown(row, 'node' if kind == 'action' else 'scene', 'notProven')
            if value is None:
                walk.unknown(row, 'closure', 'unlistedInitializer')
            # §8.6: what the same call is also given.
            entry, arguments = table.get(name, {}), []
            if entry.get('title'):
                arguments.append(('title', code.key_before(place), 0, KEY))
            if 'id' in entry:
                arguments.append(('id', place, entry['id'], name))
            for role, call, register, callee in arguments:
                if call is None:
                    continue
                text = reader.text(call, register)
                if text['state'] == 'text':
                    tied.add((call, register))
                    walk.add('literal', row, role, value=text['text'], address='0x%x' % call,
                             evidence=['call:0x%x' % place, 'symbol:' + callee, 'register:x%d' % register,
                                       'form:' + text['form'], *['word:' + w for w in text['evidence']]])
    literals(walk, reader, roots, reached, tied)


def literals(walk, reader, roots: list, reached: dict, tied: set) -> None:
    """§8.5: the `String`s that reached code passes to the calls of STRINGS."""
    for root in roots:
        for function in sorted(reached[root['id']]):
            shared = sum(function in other for other in reached.values()) > 1
            for call in reader.calls(function):
                target = reader.flow.ops[(call - reader.base) // 4][3]
                if target is None:
                    continue
                name = symbol_name(reader.flow.symbol_of(target))
                for register in STRINGS.get(name, ()):
                    found = reader.text(call, register)
                    if found['state'] != 'text' or (call, register) in tied:
                        continue
                    evidence = ['call:0x%x' % call, 'symbol:' + name,
                                'function:0x%x' % function, 'register:x%d' % register,
                                'form:' + found['form'], *['word:' + word for word in found['evidence']]]
                    if shared:
                        evidence.append('sharedFunction')
                    row = walk.add('literal', root['id'], 'literal', value=found['text'],
                                   address='0x%x' % call, evidence=evidence)
                    walk.unknown(row, 'node', 'notProven')
