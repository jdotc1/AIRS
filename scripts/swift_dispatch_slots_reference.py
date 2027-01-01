#!/usr/bin/env python3
"""Reference reader for the dispatch slots of one ARM64 Mach-O Swift image.

This is the check on the native reader. It follows
docs/swift/SWIFT_DISPATCH_SLOTS_CONTRACT.md, and the parts below name its
sections, in order. "M" and "F" are the contracts it builds on, read by
swift_metadata_reference.py and swift_function_map_reference.py. Inspected
bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import argparse
import bisect
import importlib.util
from pathlib import Path
import struct
import sys


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Loaded by path: an isolated interpreter does not have this folder on its module path.
F = _load('swift_function_map_reference', Path(__file__).resolve().parent / 'swift_function_map_reference.py')
M = F.M

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal

KIND = 'airs.swift-dispatch-slots'
MODEL = 'swift-dispatch-slots-v4'

# §7
SECTIONS = ('__swift5_types', '__swift5_types2', '__swift5_protos', '__swift5_proto')
# §3.2
NOT_LOCATED = ('tables:', 'resilientSuperclass:', 'completion:', 'methods:', 'overrides:')
# §3.4
FIXED_ROLES = {-24: 'layoutString', -16: 'destroy', -8: 'valueWitnessTable', 0: 'isa', 8: 'superclass',
               16: 'cache', 24: 'cache', 32: 'data', 40: 'flagsAndInstanceAddressPoint',
               48: 'instanceSizeAndAlignMask', 56: 'classSizeAndAddressPoint', 64: 'descriptor',
               72: 'ivarDestroyer'}
# §4
FUNCTION_REQUIREMENTS = ('method', 'init', 'getter', 'setter', 'readCoroutine', 'modifyCoroutine')
# §5
OPERATIONS = ((0x00, 'initializeBufferWithCopyOfBuffer'), (0x08, 'destroy'), (0x10, 'initializeWithCopy'),
              (0x18, 'assignWithCopy'), (0x20, 'initializeWithTake'), (0x28, 'assignWithTake'),
              (0x30, 'getEnumTagSinglePayload'), (0x38, 'storeEnumTagSinglePayload'))
ENUM_OPERATIONS = ((0x58, 'getEnumTag'), (0x60, 'destructiveProjectEnumData'),
                   (0x68, 'destructiveInjectEnumTag'))
WORD_ROLES = {0x40: 'size', 0x48: 'stride', 0x50: 'flagsAndExtraInhabitantCount'}
ENUM_FLAG, INCOMPLETE_FLAG, KNOWN_FLAGS = 0x200000, 0x400000, 0x03FB00FF


def held(function: dict):
    """(content, its keys, why it is declined) of an entry as F writes it."""
    if 'declined' in function:
        return 'unknown', {}, function['declined']
    if 'symbol' in function:
        return 'import', {'symbol': function['symbol']}, None
    if 'function' in function:
        keys = {key: function[key] for key in ('function', 'asyncRecord', 'contextSize') if key in function}
        return 'function', keys, None
    return 'null', {'empty': True}, None


# §3.5
STANDARD = frozenset('abdfiPpqQRrSuVv')
DEPTH_LIMIT = 64
NAME_TEXT_LIMIT = 4_194_304
# §4: words of imported patterns. Neither these nor the keys of §3.5 count against the limits of §7.
WORD_LIMIT = 65_536
WORD_TEXT_LIMIT = 4_194_304
OWN_BOUND = frozenset(('words', 'runtimeName', 'runtimeNameReason', 'runtimeNameDetailReason', 'privateDiscriminator',
                       'enclosingPrivateDiscriminator', 'enclosing'))


class NameParser:
    """The old-style runtime name of a class. Declined('nameGrammar') for anything that is not read."""

    def __init__(self, text: str):
        self.text, self.at, self.depth = text, 0, 0
        self.path: list = []
        self.discriminator = self.enclosing = None
        self.own = False  # the last `declared` of the path is private

    def parse(self):
        if not self.text.isascii() or not self.text.startswith('_Tt'):
            self.fail()
        self.at = 3
        bound = self.take('G')
        if not self.take('C'):
            self.fail()
        self.nominal(True)
        if bound:
            self.type()
            while not self.take('_'):
                self.type()
        if self.at != len(self.text):
            self.fail()

    def fail(self):
        raise Declined('nameGrammar')

    def peek(self) -> str:
        return self.text[self.at:self.at + 1]

    def take(self, character: str) -> bool:
        if self.peek() != character:
            return False
        self.at += 1
        return True

    def digits(self) -> str:
        start = self.at
        while '0' <= self.peek() <= '9':
            self.at += 1
        return self.text[start:self.at]

    def index(self):
        self.digits()
        if not self.take('_'):
            self.fail()

    def identifier(self) -> str:
        length = self.digits()
        if not length or length[0] == '0' or len(length) > 6 or int(length) > len(self.text) - self.at:
            self.fail()
        start = self.at
        self.at += int(length)
        return self.text[start:self.at]

    def declared(self, on_path: bool) -> str:
        if on_path:
            self.own = self.peek() == 'P'
        if self.take('P'):
            discriminator = self.identifier()
            if on_path:
                if len(discriminator) != 33 or discriminator[0] != '_' \
                        or any(c not in '0123456789ABCDEF' for c in discriminator[1:]):
                    self.fail()
                self.discriminator = discriminator
        elif self.take('L'):
            self.index()
        return self.identifier()

    def nominal(self, on_path: bool):
        """context declared"""
        self.context(on_path)
        name = self.declared(on_path)
        if on_path:
            self.path.append(name)

    def enter(self):
        self.depth += 1
        if self.depth > DEPTH_LIMIT:
            self.fail()

    def context(self, on_path: bool):
        self.enter()
        start = self.at
        if self.take('s'):
            if on_path:
                self.path.append('Swift')
        elif '0' <= self.peek() <= '9':
            name = self.identifier()
            if on_path:
                self.path.append(name)
        elif self.take('C') or self.take('V') or self.take('O'):
            self.nominal(on_path)
        else:
            self.take('Z')
            if not self.take('F'):
                self.fail()
            self.function(on_path)
            if on_path:
                self.enclosing = self.text[start:self.at]
        self.depth -= 1

    def function(self, on_path: bool):
        self.context(on_path)
        if self.take('U'):
            self.index()
            self.type()
        elif self.take('c') or self.take('C'):
            self.type()
        elif not (self.take('d') or self.take('D')):
            if not self.take('g'):
                self.take('s')
            self.declared(on_path)
            self.type()

    def type(self):
        self.enter()
        if self.take('S'):
            if self.peek() in STANDARD:
                self.at += 1
            else:
                self.index()
        elif self.take('C') or self.take('V') or self.take('O'):
            self.nominal(False)
        elif self.take('G'):
            self.type()
            self.type()
            while not self.take('_'):
                self.type()
        elif self.take('T') or self.take('t'):
            while not self.take('_'):
                if '0' <= self.peek() <= '9':
                    self.identifier()
                self.type()
        elif self.take('F'):
            self.take('z')
            self.take('Z')
            self.type()
            self.type()
        elif self.take('R') or self.take('M'):
            self.type()
        elif self.take('P'):
            while not self.take('_'):
                self.protocol()
        else:
            self.fail()
        self.depth -= 1

    def protocol(self):
        if self.take('S'):
            self.index()
            if self.peek() in ('P', 'L') or '0' <= self.peek() <= '9':
                self.declared(False)
        else:
            self.nominal(False)


def name_detail(name: str, stated) -> dict:
    """§3.5: what a runtime name says, for a type that M names `stated`."""
    if not name.startswith('_Tt'):
        return {}
    parser = NameParser(name)
    try:
        parser.parse()
        if '.'.join(parser.path) != stated:
            raise Declined('nameDisagrees')
    except Declined as error:
        return {'runtimeNameDetailReason': error.reason}
    return {'privateDiscriminator' if parser.own else 'enclosingPrivateDiscriminator': parser.discriminator,
            'enclosing': parser.enclosing}


class Reader:
    def __init__(self, data: bytes):
        # F reads M first: an image that either refuses is refused here with the same code.
        self.f = F.Reader(data, pointers=2)
        self.map = self.f.document()
        self.m, self.metadata = self.f.m, self.f.metadata
        self.image, self.fixups, self.targets = self.f.image, self.f.fixups, self.f.targets
        self.types = {int(t['address'], 16): t for t in self.metadata['types']}
        self.map_types = {int(t['address'], 16): t for t in self.map['types']}
        self.conformances = {int(c['address'], 16): c for c in self.metadata['conformances']}
        self.map_conformances = {int(c['address'], 16): c for c in self.map['conformances']}
        self.tables: list = []  # (address, kind, conformance), entry
        self.slots: list = []  # order key, entry
        self.witness_tables: dict = {}  # address of a value witness table: (reason, flags)
        self.users: dict = {}  # address of a value witness table: descriptors
        self.provisional: set = set()  # address, kind of each provisional table
        self.imported_patterns: list = []  # (table entry, conformance) that may list its words
        self.items = 0
        self.name_text = self.word_count = self.word_text = 0

    def add_items(self, count: int) -> None:
        self.items += count
        if self.items > M.ITEM_LIMIT:
            raise Refusal('documentLimit')

    def table(self, address: int, kind: str, reason=None, order=0, **keys) -> None:
        self.add_items(1)
        entry = {'address': hexadecimal(address), 'kind': kind, 'state': 'unknown' if reason else 'proven',
                 'reason': reason, **keys}
        if keys.get('provisional'):
            self.provisional.add((address, kind))
        self.tables.append(((address, kind, order), compact(entry)))

    def slot(self, table: int, kind: str, source: int, content: str, keys: dict,
             offset=None, reason=None, **more) -> None:
        self.add_items(1)
        entry = {'table': hexadecimal(table), 'tableKind': kind, 'offset': offset,
                 'state': 'proven' if offset is not None and content != 'unknown' else 'unknown',
                 'reason': reason, 'provisional': (table, kind) in self.provisional,
                 'from': hexadecimal(source), 'content': content, **more, **keys}
        order = (table, kind, offset is None, offset or 0, source)
        self.slots.append((order, compact(entry)))

    # §6 Content of a word that asks for nothing more.
    def word(self, at: int):
        """(content, keys, reason)."""
        try:
            kind, target = self.fixups.resolve(at)
        except Declined as error:
            if error.reason != 'slotNotAFixup' or self.opcodes() and F.fixup_near(self.fixups, at):
                return 'unknown', {}, error.reason
            value = int.from_bytes(self.image.read(at, 8), 'little')
            if not value:
                return 'null', {'empty': True}, None
            return 'integer', {'value': value}, None
        if kind == 'import':
            return 'import', {'symbol': target}, None
        try:
            self.targets.code_address(target)
        except Declined:
            return 'local', {'target': hexadecimal(target)}, None
        return 'function', {'function': hexadecimal(target)}, None

    def opcodes(self) -> bool:
        """Whether the pointers are those that rebase and bind opcodes state."""
        return isinstance(self.fixups, M.OpcodeFixups)

    def empty(self, at: int) -> bool:
        return F.empty(self.image, self.fixups, at)

    def resolved(self, at: int):
        try:
            return self.fixups.resolve(at)
        except Declined:
            return None

    # §2 Metadata ----------------------------------------------------------------

    def pointer_slots(self):
        """The address of every slot of every chain, or of every fixup of the opcodes."""
        image, fixups = self.image, self.fixups
        if self.opcodes():
            for slot in fixups.all():
                self.m.work(1)
                yield slot
            return
        if fixups.table is None:
            return
        blob = fixups.blob
        for segment, at in zip(image.segments, fixups.table):
            if not at or at + 22 > len(blob):
                continue
            _, page_size, form, offset, _, pages = struct.unpack_from('<IHHQIH', blob, at)
            if (at + 22 + 2 * pages > len(blob) or offset != segment.address - image.base
                    or page_size != 0x4000 or form not in (2, 6, 12)):
                continue
            for page in range(pages):
                start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
                if start & 0x8000 or page * 0x4000 + start + 8 > segment.mapped:
                    continue
                for position in sorted(fixups._chain(segment, page, start, form)):
                    self.m.work(1)
                    yield segment.address + position

    def outside_text(self, address: int, size: int) -> bool:
        if address < 0:
            return False
        segment = self.image.segment_of(address, size)
        return segment is not None and segment.name != b'__TEXT'

    def class_metadata(self, a: int, descriptor: int):
        """(p, z) when every check holds at address point a."""
        image = self.image
        if a % 8 or not self.outside_text(a, 80) or self.resolved(a) is None:
            return None
        data = self.resolved(a + 32)
        # Bit 1 marks a Swift class; a class for iOS before 12.2, whose pointers are opcodes, is marked with bit 0.
        if data is None or data[0] != 'local' or data[1] & 3 not in ((1, 2) if self.opcodes() else (2,)):
            return None
        z, p = image.u32(a + 56), image.u32(a + 60)
        if p % 8 or p < 24 or z - p < 80 or (z - p) % 8 or a < p or not image.mapped(a - p, z):
            return None
        if not image.mapped(descriptor + 24, 8) or p != 8 * image.u32(descriptor + 24) \
                or z - p != 8 * image.u32(descriptor + 28):
            return None
        return p, z

    def value_metadata(self, a: int, kind: str) -> bool:
        if a % 8 or not self.outside_text(a - 8, 24):
            return False
        number = int.from_bytes(self.image.read(a, 8), 'little')
        if number not in {'struct': (0x200,), 'enum': (0x201, 0x202)}[kind]:
            return False
        found = self.resolved(a - 8)
        if found is None:
            return False
        if found[0] == 'import':
            return found[1].endswith('WV')
        return self.witness_check(found[1])[0] is None

    def find_metadata(self):
        candidates: dict = {address: {} for address in self.types}
        for slot in self.pointer_slots():
            found = self.resolved(slot)
            if found is None or found[0] != 'local':
                continue
            known = self.types.get(found[1])
            if known is None:
                continue
            if known['kind'] == 'class':
                if 'resilientSuperclass' in known.get('traits', ()):
                    continue
                record = self.class_metadata(slot - 64, found[1])
                if record is not None:
                    candidates[found[1]][slot - 64] = record
            elif self.value_metadata(slot - 8, known['kind']):
                candidates[found[1]][slot - 8] = None
        self.metadata_of, self.reasons = {}, {}
        # Without a slot that resolves, no metadata was looked for.
        missing = 'pointersNotRead' if 'declined' in self.metadata['image']['pointers'] else 'notFound'
        for address, known in self.types.items():
            traits, found = known.get('traits', ()), candidates[address]
            generic = 'generic' in traits
            if 'resilientSuperclass' in traits and known['kind'] == 'class':
                reason = 'resilientSuperclass'
            elif len(found) > 1 and not generic:
                reason = 'severalMetadata'
            elif found:
                reason = None
            else:
                reason = 'generic' if generic else missing
            self.metadata_of[address] = {} if reason else dict(sorted(found.items()))
            self.reasons[address] = reason

    # §3 Classes -----------------------------------------------------------------

    def section_holds(self, address: int, size: int, data: bool) -> bool:
        """Whether one section holds the mapped range, outside __TEXT for data."""
        segment = self.image.segment_of(address, size)
        if segment is None or data and segment.name == b'__TEXT':
            return False
        self.m.work(len(segment.sections))
        return any(start <= address and address + size <= start + length for _, start, length in segment.sections)

    def name_at(self, a: int) -> str:
        """§3.5, the checks at one address point."""
        ro = self.fixups.resolve(a + 32)[1] & ~7
        if ro % 8:
            raise Declined('misalignedAddress')
        if not self.section_holds(ro, 72, True):
            raise Declined('classDataNotInSection')
        if self.image.u32(ro) & 1:
            raise Declined('metaclassData')
        kind, target = self.fixups.resolve(ro + 24)
        if kind != 'local':
            raise Declined('nameNotLocal')
        name = self.m.c_string(target)
        if not name:
            raise Declined('emptyName')
        if not self.section_holds(target, len(name.encode('utf-8')) + 1, False):
            raise Declined('nameNotInSection')
        return name

    def runtime_name(self, address: int) -> dict:
        if not self.metadata_of[address]:
            return {'runtimeNameReason': self.reasons[address]}
        try:
            names = {self.name_at(a) for a in self.metadata_of[address]}
            if len(names) != 1:
                raise Declined('severalNames')
        except Declined as error:
            return {'runtimeNameReason': error.reason}
        name = names.pop()
        length = len(name.encode('utf-8'))
        if self.name_text + length > NAME_TEXT_LIMIT:
            return {'runtimeNameReason': 'nameLimit'}
        self.name_text += length
        self.m.work(length)
        return {'runtimeName': name, **name_detail(name, self.types[address].get('name'))}

    def superclass(self, address: int):
        """(next class or None, outside or None); Declined when M declined the superclass."""
        record = self.types[address].get('superclass')
        if record is None:
            if self.image.direct(address + 20) is not None:
                raise Declined('chain')
            return None, None
        if 'declined' in record:
            raise Declined('chain')
        code, positions = self.m.scan(self.image.direct(address + 20))
        if code.startswith('\0') and positions[0][0] in (1, 2):
            found = self.m.reference(positions[0][0], positions[0][1], 0).record
            if 'symbol' in found:
                return None, found['symbol']
            if 'address' in found:
                target = int(found['address'], 16)
                if target in self.types and self.types[target]['kind'] == 'class':
                    return target, None
        return None, record.get('mangled')

    def chain(self, address: int):
        """(classes from this one up, outside, reason)."""
        found, seen = [address], {address}
        while True:
            try:
                following, outside = self.superclass(found[-1])
            except Declined:
                return found, None, 'chain'
            if following is None:
                return found, outside, None
            if following in seen:
                return found, None, 'chain'
            found.append(following)
            seen.add(following)
            self.m.work(1)
            self.m.work(len(found))

    def superclass_agrees(self, a: int, chain: list, outside) -> bool:
        if self.empty(a + 8):
            return True
        found = self.resolved(a + 8)
        if found is None:
            return False
        if len(chain) > 1:
            return found[0] == 'local' and found[1] in self.metadata_of[chain[1]]
        return found[0] == 'import' or bool(outside and outside.startswith('So'))

    def methods(self, chain: list):
        """The method slots of §3.3: (offset or None, keys, declaring class, entry, override)."""
        entries = [self.map_types[c] for c in chain]
        self.m.work(sum(1 + len(e.get('overrides', ())) + len(e.get('methods', ())) for e in entries))
        first: list = []  # for each class of the chain: {method address: override}
        for entry in entries:
            table: dict = {}
            for override in entry.get('overrides', ()):
                address = override.get('method', {}).get('address')
                if address is not None:
                    table.setdefault(address, override)
            first.append(table)
        resilient, behind = [False] * len(chain), False
        for i in range(len(chain) - 1, -1, -1):
            behind = behind or 'resilientSuperclass' in self.types[chain[i]].get('traits', ())
            resilient[i] = behind
        nearest: dict = {}  # method address: (class, override), over the classes in front
        found = []
        for i, c in enumerate(chain):
            for method in entries[i].get('methods', ()):
                offset = None if resilient[i] else 8 * (entries[i]['methodTableOffset'] + method['index'])
                keys = {'role': method.get('kind'), 'instance': method.get('instance'),
                        'async': method.get('async'), 'calleeAllocated': method.get('calleeAllocated'),
                        'declaring': hexadecimal(c), 'declaration': method['address'], 'index': method['index']}
                override = nearest.get(method['address'])
                if override is not None:
                    keys['implementing'] = hexadecimal(override[0])
                found.append((offset, keys, c, method, override[1] if override else None))
            for address, override in first[i].items():
                nearest.setdefault(address, (c, override))
        return found

    def overrides_resolve(self, chain: list) -> bool:
        """§3.2: every override of the chain says which slot it fills, and none of a class fills one twice."""
        place = {hexadecimal(c): i for i, c in enumerate(chain)}
        for i, c in enumerate(chain):
            overrides, seen = self.map_types[c].get('overrides', ()), set()
            self.m.work(1 + len(overrides))
            for override in overrides:
                method, declaring = override.get('method', {}), override.get('class', {})
                if 'symbol' in method:
                    filled, known = ('symbol', method['symbol']), 'symbol' in declaring
                else:
                    filled = ('address', method.get('address'))
                    known = 'index' in method and place.get(declaring.get('address'), -1) > i
                if not known or filled in seen:
                    return False
                seen.add(filled)
        return True

    def imported_methods(self, chain: list):
        """§3.3, one for each imported method that the chain overrides."""
        found: dict = {}
        for c in chain:
            for override in self.map_types[c].get('overrides', ()):
                symbol = override.get('method', {}).get('symbol')
                declaring = override.get('class', {}).get('symbol')
                if symbol is not None and declaring is not None:
                    found.setdefault(symbol, (declaring, override))
        return found

    def extra_roles(self, chain: list, first: int, end: int):
        """§3.4: {offset: keys} of fieldOffset, then genericArgument, within [first, end)."""
        fields: dict = {}
        arguments: dict = {}
        behind = False
        usable = [False] * len(chain)
        for i in range(len(chain) - 1, -1, -1):
            behind = behind or 'resilientSuperclass' in self.types[chain[i]].get('traits', ())
            usable[i] = not behind

        def place(table, role, c, base, count):
            low = max(0, first // 8 - base)
            high = min(count, max(0, end // 8 - base))
            self.m.work(max(0, high - low))
            for index in range(low, high):
                offset = 8 * (base + index)
                # The rule gives the word to two classes: it has no role.
                table[offset] = {} if offset in table else {'role': role, 'declaring': hexadecimal(c), 'index': index}

        image = self.image
        for i, c in enumerate(chain):
            if not usable[i]:
                continue
            known = self.types[c]
            if image.mapped(c + 36, 8) and image.u32(c + 40):
                place(fields, 'fieldOffset', c, image.u32(c + 40), image.u32(c + 36))
            declined = any(item.startswith('generic:') for item in known.get('declined', ()))
            if 'generic' in known.get('traits', ()) and not declined and image.mapped(c + 56, 2):
                place(arguments, 'genericArgument', c, image.u32(c + 28) - image.u32(c + 32), image.u16(c + 56))
        return {**arguments, **fields}

    def method_slot(self, table: int, kind: str, point, found) -> None:
        offset, keys, c, method, override = found
        if point is not None and offset is not None:
            declaration = self.f.method_tables[c][1][method['index']][1]
            source = point + offset
            content, held_keys, reason = held(self.targets.slot(source, declaration))
        else:
            element = override or method
            source = int(element['address'], 16)
            content, held_keys, reason = held(element)
        if offset is None:
            reason = 'resilientSuperclass'
        self.slot(table, kind, source, content, held_keys, offset, reason, **keys)

    def imported_slot(self, table: int, kind: str, symbol: str, declaring: str, override: dict) -> None:
        content, held_keys, _ = held(override)
        self.slot(table, kind, int(override['address'], 16), content, held_keys, None, 'outsideImage',
                  declaringSymbol=declaring, declarationSymbol=symbol)

    def classes(self, address: int) -> None:
        known = self.types[address]
        traits = known.get('traits', ())
        points = self.metadata_of[address]
        runtime = 'generic' in traits or 'resilientSuperclass' in traits
        chain, outside, broken = self.chain(address)
        identity = {'type': hexadecimal(address), 'chain': [hexadecimal(c) for c in chain[1:]],
                    'chainBroken': bool(broken), 'outside': outside}
        if not runtime and not points:
            self.table(address, 'class', self.reasons[address], **identity)
            return
        chain_traits = [self.types[c].get('traits', ()) for c in chain]

        def has(name):
            return any(name in t for t in chain_traits)

        dynamic = sorted(name for name, trait in (
            ('genericClass', 'generic'), ('incompleteMetadata', 'singletonInitialization'),
            ('resilientSuperclass', 'resilientSuperclass')) if has(trait))
        shared = {'dynamic': dynamic, **identity,
                  'unread': ['outsideMethods'] if outside and not outside.startswith('So') else None}
        # The first reasons of §3.2, which both kinds of table have.
        first = ('chain' if broken
                 else 'notLocated' if any(item.startswith(NOT_LOCATED) for c in chain
                                          for item in self.map_types[c].get('declined', ()))
                 else 'overrideUnresolved' if not self.overrides_resolve(chain) else None)
        methods, imported = ([], {}) if first else (self.methods(chain), self.imported_methods(chain))
        offsets = [m[0] for m in methods if m[0] is not None]
        overlap = len(offsets) != len(set(offsets))

        if runtime:
            reason = first or ('defaultOverrides' if has('defaultOverrideTable')
                               else 'methodsOverlap' if overlap else None)
            if reason:
                self.table(address, 'runtimeClass', reason, **identity)
            else:
                self.table(address, 'runtimeClass', **shared)
                for found in methods:
                    self.method_slot(address, 'runtimeClass', None, found)
                for symbol, (declaring, override) in imported.items():
                    self.imported_slot(address, 'runtimeClass', symbol, declaring, override)

        for a, (p, z) in points.items():
            reason = first or ('superclassDisagrees' if not self.superclass_agrees(a, chain, outside)
                               else 'methodOutsideMetadata' if any(o < 80 or o + 8 > z - p for o in offsets)
                               else 'methodsOverlap' if overlap else None)
            if reason:
                self.table(a, 'class', reason, **identity)
                continue
            self.table(a, 'class', start=hexadecimal(a - p), end=hexadecimal(a - p + z),
                       provisional=has('singletonInitialization') or has('generic'), **shared)
            if self.items + z // 8 - len(offsets) > M.ITEM_LIMIT:
                raise Refusal('documentLimit')
            taken = set(offsets)
            for found in methods:
                self.method_slot(a, 'class', a, found)
            for symbol, (declaring, override) in imported.items():
                self.imported_slot(a, 'class', symbol, declaring, override)
            extra = self.extra_roles(chain, -p, z - p)
            for offset in range(-p, z - p, 8):
                if offset in taken:
                    continue
                self.m.work(8)
                role = FIXED_ROLES.get(offset)
                keys = {'role': role} if role else extra.get(offset, {})
                content, held_keys, why = self.word(a + offset)
                self.slot(a, 'class', a + offset, content, held_keys, offset, why, **keys)

    # §4 Witness tables ----------------------------------------------------------

    def identity(self, known: dict) -> dict:
        protocol, conforming = known['protocol'], known['type']
        keys = {'conformance': known['address']}
        if 'address' in protocol:
            keys['protocol'] = protocol['address']
        elif 'symbol' in protocol:
            keys['protocolSymbol'] = protocol['symbol']
        for source, key in (('address', 'type'), ('symbol', 'typeSymbol'), ('name', 'typeName')):
            if source in conforming:
                keys[key] = conforming[source]
                break
        return keys

    def declared(self, protocol, index: int, requirement: dict) -> dict:
        keys = {'declaring': hexadecimal(protocol.address),
                'declaration': hexadecimal(protocol.first + 8 * index), 'index': index}
        if 'declined' not in requirement:
            keys['role'] = requirement.get('kind')
            for name in ('instance', 'async', 'calleeAllocated'):
                keys[name] = requirement.get(name)
        return keys

    def extent(self, known: dict, r: int):
        """(words, privateWords or None), or None when nothing states the extent."""
        image = self.image
        address, flags, traits = int(known['address'], 16), known['flags'], known.get('traits', ())
        resilient = 'resilientWitnesses' in traits
        if 'genericWitnessTable' not in traits:
            return None if resilient else (1 + r, None)
        stated = self.stated_words(known)
        if stated is None or not stated[0] or stated[0] > 1 + r:
            return None
        return stated

    def stated_words(self, known: dict):
        """(words, privateWords) as the descriptor of a generic pattern states them, or None."""
        image = self.image
        address, flags, traits = int(known['address'], 16), known['flags'], known.get('traits', ())
        if any(item.startswith(('trailing:', 'conditions:', 'witnesses:')) for item in known.get('declined', ())):
            return None
        q = address + 16 + (4 if 'retroactive' in traits else 0)
        q += 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24)
        if 'resilientWitnesses' in traits:
            if not image.mapped(q, 4):
                return None
            q += 4 + 8 * image.u32(q)
        if not image.mapped(q, 4):
            return None
        return image.u16(q), image.u16(q + 2) >> 1

    def witness_table(self, known: dict) -> None:
        address, t = int(known['address'], 16), int(known['witnessTable'], 16)
        identity = self.identity(known)
        declined = self.map_conformances[address].get('declined', ())
        reason = next((item[len('witnesses:'):] for item in declined if item.startswith('witnesses:')), None)
        protocol = self.f.located_protocol(known['protocol'])
        size = None
        if reason is None:
            size = None if protocol is None else self.extent(known, len(protocol.requirements))
            if size is None:
                reason = 'extent'
        if reason is None and not self.image.mapped(t, 8 * size[0]):
            reason = 'extent'
        if reason:
            self.table(t, 'protocolWitness', reason, address, **identity)
            if reason == 'importedProtocol' and 'genericWitnessTable' in known.get('traits', ()):
                self.imported_patterns.append((self.tables[-1][1], known))
            return
        words, private = size
        traits = known.get('traits', ())
        pattern = 'genericWitnessTable' in traits
        self.table(t, 'protocolWitness', None, address, end=hexadecimal(t + 8 * words), provisional=pattern,
                   privateWords=private,
                   unread=['requirementsBeyondEnd'] if words < 1 + len(protocol.requirements) else None,
                   dynamic=sorted(n for n in ('genericWitnessTable', 'resilientWitnesses') if n in traits),
                   **identity)
        content, keys, why = self.word(t)
        self.slot(t, 'protocolWitness', t, content, keys, 0, why, role='conformanceDescriptor')
        for index in range(words - 1):
            self.m.work(8)
            self.requirement_slot(t, t + 8 * (index + 1), protocol, index)

    def requirement_slot(self, table: int, at: int, protocol, index: int) -> None:
        requirement = protocol.requirements[index]
        keys = self.declared(protocol, index, requirement)
        if 'declined' in requirement:
            content, held_keys, reason = 'unknown', {}, requirement['declined']
        elif requirement['kind'] in FUNCTION_REQUIREMENTS:
            content, held_keys, reason = held(self.targets.slot(at, protocol.keys(index)[1]))
        else:
            content, held_keys, reason = self.data_requirement(at, requirement['kind'])
        self.slot(table, 'protocolWitness', at, content, held_keys, 8 * (index + 1), reason, **keys)

    # §4 Patterns of imported protocols

    def in_data_section(self, address: int, size: int) -> bool:
        """Whether one section of a segment other than __TEXT holds the range."""
        segment = self.image.segment_of(address, size)
        return segment is not None and segment.name != b'__TEXT' and any(
            start <= address and address + size <= start + length for _, start, length in segment.sections)

    def imported_words(self) -> None:
        """The words of each generic pattern whose protocol is in another image. Runs after every
        table is listed: another table shows where a stated size is wrong."""
        if not self.imported_patterns:
            return
        starts, spans = [], []
        for (address, _, _), entry in self.tables:
            starts.append(address)
            if entry['state'] == 'proven' and 'end' in entry:
                spans.append((int(entry.get('start', entry['address']), 16), int(entry['end'], 16)))
        starts.sort()
        spans.sort()
        firsts, reach = [first for first, _ in spans], []
        for _, end in spans:
            reach.append(max(end, reach[-1] if reach else end))
        for entry, known in self.imported_patterns:
            stated = self.stated_words(known)
            if stated is None or not stated[0]:
                entry['wordsReason'] = 'extent'
                continue
            words, private = stated
            entry['privateWords'] = private
            t = int(entry['address'], 16)
            end = t + 8 * words
            after, before = bisect.bisect_right(starts, t), bisect.bisect_left(firsts, end)
            if t % 8:
                entry['wordsReason'] = 'misalignedAddress'
            elif not self.image.mapped(t, 8 * words):
                entry['wordsReason'] = 'unmappedAddress'
            elif not self.in_data_section(t, 8 * words):
                entry['wordsReason'] = 'outsideSection'
            elif after < len(starts) and starts[after] < end or before and reach[before - 1] > t:
                entry['wordsReason'] = 'tableOverlap'
            elif self.word_count + words - 1 > WORD_LIMIT:
                entry['wordsReason'] = 'wordLimit'
            elif words > 1:
                made, text = [], 0
                for index in range(1, words):
                    made.append(self.imported_word(index, t + 8 * index))
                    text += len(made[-1].get('symbol', '').encode('utf-8'))
                    if self.word_text + text > WORD_TEXT_LIMIT:
                        entry['wordsReason'] = 'wordLimit'
                        break
                else:
                    entry['words'] = made
                    self.word_count += words - 1
                    self.word_text += text

    def imported_word(self, index: int, at: int) -> dict:
        self.m.work(8)
        content, keys, reason = self.word(at)
        return compact({'index': index, 'address': hexadecimal(at), 'content': content, 'reason': reason, **keys},
                       ('index', 'address', 'content'))

    def data_requirement(self, at: int, kind: str):
        image = self.image
        if self.empty(at):
            return 'null', {'empty': True}, None
        try:
            what, target = self.fixups.resolve(at)
        except Declined as error:
            return 'unknown', {}, error.reason
        return self.data_witness(what, target, kind)

    def data_witness(self, what: str, target, kind: str, resilient=False):
        """What a witness that is data holds, from where its word leads."""
        image = self.image
        try:
            if kind == 'baseProtocol' and not (resilient and what == 'local' and target & 1):
                if what == 'import':
                    return 'import', {'symbol': target}, None
                if target % 8:
                    raise Declined('misalignedAddress')
                return 'local', {'target': hexadecimal(target), 'witnessTable': hexadecimal(target)}, None
            form = 'associatedTypeForm' if kind == 'associatedType' else 'associatedConformanceForm'
            if what != 'local' or not target & 1:
                raise Declined(form)
            name = target - 1
            keys = {'target': hexadecimal(target), 'typeName': hexadecimal(name)}
            if kind == 'associatedType':
                try:
                    code, _ = self.m.scan(name)
                except Declined:
                    raise Declined(form) from None
                if not code:
                    raise Declined(form)
                return 'local', keys, None
            if not image.mapped(name, 6):
                raise Declined(form)
            head = image.read(name, 2)
            accessor = image.direct(name + 2)
            if head[0] != 0xFF or head[1] not in (7, 8) or accessor is None:
                raise Declined(form)
            try:
                self.targets.code_address(accessor)
            except Declined:
                raise Declined(form) from None
            keys['accessor'] = hexadecimal(accessor)
            return 'local', keys, None
        except Declined as error:
            return 'unknown', {}, error.reason

    def runtime_witness(self, known: dict) -> None:
        address = int(known['address'], 16)
        identity = self.identity(known)
        entry = self.map_conformances[address]
        prefix = 'resilientWitnesses:'
        reason = next((item[len(prefix):] for item in entry.get('declined', ()) if item.startswith(prefix)), None)
        elements = entry.get('resilientWitnesses', ())
        protocol = self.f.located_protocol(known['protocol'])
        data = [] if reason else self.data_pairs(known, protocol, elements)
        filled = [(key, e['requirement'][key]) for e in elements for key in ('index', 'symbol')
                  if key in e.get('requirement', {})]
        filled += [(key, more[key]) for _, _, more in data for key in ('index', 'declarationSymbol') if key in more]
        filled = [('symbol' if key == 'declarationSymbol' else key, value) for key, value in filled]
        if reason is None and len(filled) != len(set(filled)):
            reason = 'repeatedRequirement'
        if reason:
            self.table(address, 'runtimeWitness', reason, address, **identity)
            return
        traits = known.get('traits', ())
        stated = {index for key, index in filled if key == 'index'}
        complete = protocol is not None and len(stated) == len(protocol.requirements)
        self.table(address, 'runtimeWitness', None, address, unread=None if complete else ['requirementDefaults'],
                   dynamic=sorted(n for n in ('genericWitnessTable', 'resilientWitnesses') if n in traits),
                   **identity)
        for element in elements:
            content, keys, declined = held(element)
            requirement = element.get('requirement', {})
            more, offset, why = {}, None, declined
            if 'index' in requirement and protocol is not None:
                index = requirement['index']
                offset = 8 * (index + 1)
                more = self.declared(protocol, index, protocol.requirements[index])
                if 'declined' in protocol.requirements[index]:
                    content, keys, why = 'unknown', {}, protocol.requirements[index]['declined']
            elif 'symbol' in requirement:
                why, more = 'importedProtocol', {'declarationSymbol': requirement['symbol']}
            self.slot(address, 'runtimeWitness', int(element['address'], 16), content, keys, offset, why, **more)
        for element, role, more in data:
            offset = 8 * (more['index'] + 1) if 'index' in more else None
            requirement = protocol.requirements[more['index']] if 'index' in more else {}
            if 'declined' in requirement:
                content, keys, why = 'unknown', {}, requirement['declined']
            else:
                content, keys, why = self.resilient_data(element + 4, role)
                more = {'role': role, **more}
            self.slot(address, 'runtimeWitness', element, content, keys, offset,
                      why or (None if offset else 'importedProtocol'), **more)

    def data_pairs(self, known: dict, protocol, elements) -> list:
        """(address, role, keys of the requirement) for each stored pair that F does not list, because its
        requirement is a base protocol, an associated type or an associated conformance."""
        address, flags = int(known['address'], 16), known['flags']
        at = address + 16 + (4 if flags & 0x40 else 0) + 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24)
        listed = {int(element['address'], 16) for element in elements}
        found = []
        for number in range(self.image.u32(at)):
            element = at + 4 + 8 * number
            if element in listed:
                continue
            self.m.work(8)
            value = self.image.i32(element)
            if value & 1:
                kind, target = self.fixups.resolve(element + (value & ~1))
            else:
                kind, target = 'local', element + value
            if kind == 'import':
                role = {'Tl': 'associatedType', 'Tn': 'associatedConformance', 'Tb': 'baseProtocol'}[target[-2:]]
                found.append((element, role, {'declarationSymbol': target}))
            else:
                index = (target - protocol.first) // 8
                more = self.declared(protocol, index, protocol.requirements[index])
                found.append((element, protocol.requirements[index]['kind'], more))
        return found

    def resilient_data(self, at: int, role: str):
        """The witness of such a pair: a relative pointer, with the bit of a mangled name as a table has it."""
        value = self.image.i32(at)
        if not value:
            return 'unknown', {}, 'nullReference'
        target = at + value
        if not self.image.mapped(target & ~1, 1):
            return 'unknown', {}, 'unmappedAddress'
        return self.data_witness('local', target, role, resilient=True)

    # §5 Value witness tables ----------------------------------------------------

    def witness_check(self, address: int):
        """(reason or None, flags)."""
        found = self.witness_tables.get(address)
        if found is None:
            found = self.witness_tables[address] = self._witness_check(address)
        return found

    def _witness_check(self, address: int):
        image = self.image
        self.m.work(112)
        if address % 8:
            return 'misalignedAddress', 0
        if address < 0 or not image.mapped(address, 88):
            return 'unmappedAddress', 0
        flags = image.u32(address + 0x50)
        if flags & ENUM_FLAG and not image.mapped(address, 112):
            return 'unmappedAddress', flags
        alignment = (flags & 0xFF) + 1
        if flags & ~KNOWN_FLAGS or alignment & (alignment - 1):
            return 'valueWitnessFlags', flags
        size = int.from_bytes(image.read(address + 0x40, 8), 'little')
        stride = int.from_bytes(image.read(address + 0x48, 8), 'little')
        if not flags & INCOMPLETE_FLAG and stride != max(1, (size + alignment - 1) // alignment * alignment):
            return 'valueWitnessStride', flags
        for offset, _ in OPERATIONS + (ENUM_OPERATIONS if flags & ENUM_FLAG else ()):
            made = self.targets.slot(address + offset, F.PLAIN)
            if 'function' not in made and 'symbol' not in made:
                return 'valueWitnessFunction', flags
        return None, flags

    def pattern(self, descriptor: int):
        """What the pattern of a generic struct or enum leads to: the three keys of the type."""
        image = self.image
        try:
            image.require(descriptor + 28, 8)
            pattern = image.direct(descriptor + 32)
            if pattern is None:
                return {}
            if pattern % 4:
                raise Declined('misalignedAddress')
            if pattern < 0:
                raise Declined('unmappedAddress')
            image.require(pattern, 16)
            at = pattern + 12
            value = image.i32(at)
            if not value:
                return {}
            if value & 1:
                what, target = self.fixups.resolve(at + (value & ~1))
                if what == 'import':
                    return {'valueWitnessSymbol': target}
            else:
                target = at + value
            reason, _ = self.witness_check(target)
            if reason:
                raise Declined(reason)
        except Declined as error:
            return {'valueWitnessReason': error.reason}
        self.users.setdefault(target, set()).add(descriptor)
        return {'valueWitnessTable': hexadecimal(target)}

    def value_type(self, address: int) -> dict:
        known = self.types[address]
        generic = 'generic' in known.get('traits', ())
        keys = {}
        for a in self.metadata_of[address]:
            what, target = self.fixups.resolve(a - 8)
            if what == 'local':
                self.users.setdefault(target, set()).add(address)
            if not generic:
                keys = {'valueWitnessSymbol' if what == 'import' else 'valueWitnessTable':
                        target if what == 'import' else hexadecimal(target)}
        if generic and 'trailing:unrecognizedFlags' not in known.get('declined', ()):
            keys = self.pattern(address)
        return keys

    def value_witness_tables(self) -> None:
        image = self.image
        for address, users in self.users.items():
            flags = self.witness_check(address)[1]
            enum = bool(flags & ENUM_FLAG)
            self.add_items(len(users))
            self.table(address, 'valueWitness', end=hexadecimal(address + (112 if enum else 88)),
                       provisional=bool(flags & INCOMPLETE_FLAG),
                       dynamic=['incompleteValue'] if flags & INCOMPLETE_FLAG else None,
                       types=[hexadecimal(d) for d in sorted(users)],
                       size=int.from_bytes(image.read(address + 0x40, 8), 'little'),
                       stride=int.from_bytes(image.read(address + 0x48, 8), 'little'),
                       flags=flags, extraInhabitants=image.u32(address + 0x54))
            for offset, role in OPERATIONS + (ENUM_OPERATIONS if enum else ()):
                content, keys, reason = held(self.targets.slot(address + offset, F.PLAIN))
                self.slot(address, 'valueWitness', address + offset, content, keys, offset, reason, role=role)
            for offset, role in WORD_ROLES.items():
                content, keys, reason = self.word(address + offset)
                self.slot(address, 'valueWitness', address + offset, content, keys, offset, reason, role=role)

    # §7 Document ----------------------------------------------------------------

    def document(self) -> dict:
        self.find_metadata()
        types, type_counts = [], {}
        for known in self.metadata['types']:
            address = int(known['address'], 16)
            entry = {'address': known['address'], 'kind': known['kind'],
                     'metadata': [hexadecimal(a) for a in self.metadata_of[address]],
                     'reason': self.reasons[address]}
            if known['kind'] != 'class':
                entry.update(self.value_type(address))
            else:
                entry.update(self.runtime_name(address))
            label = self.reasons[address] or 'metadata'
            type_counts[label] = type_counts.get(label, 0) + 1
            types.append(compact(entry))
        self.add_items(len(types))
        for known in self.metadata['types']:
            if known['kind'] == 'class':
                self.classes(int(known['address'], 16))
        for known in self.metadata['conformances']:
            if 'witnessTable' in known:
                self.witness_table(known)
            if 'resilientWitnesses' in known.get('traits', ()):
                self.runtime_witness(known)
        self.value_witness_tables()
        self.imported_words()

        self.tables.sort(key=lambda item: item[0])
        self.slots.sort(key=lambda item: item[0])
        tables = [entry for _, entry in self.tables]
        slots = [entry for _, entry in self.slots]
        counts = {'types': type_counts, 'tables': {}, 'slots': {}}
        for name, entries, key in (('tables', tables, 'kind'), ('slots', slots, 'tableKind')):
            for entry in tables:
                counts[name].setdefault(entry['kind'], {'proven': 0, 'unknown': 0})
            for entry in entries:
                counts[name][entry[key]][entry['state']] += 1
        # The keys of a section row that this document's contract lists, by name.
        listed = ('name', 'address', 'bytes', 'records', 'read', 'declined')
        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL,
                    'metadataModel': self.metadata['model'], 'functionModel': self.map['model'],
                    'pointerModel': self.metadata['pointerModel'], 'image': self.metadata['image'],
                    'sections': [{key: s[key] for key in listed if key in s}
                                 for s in self.metadata['sections'] if s['name'] in SECTIONS],
                    'counts': counts, 'types': types, 'tables': tables, 'slots': slots}
        limits(document)
        return document


def limits(document) -> None:
    """M §3.1, where an item is an element of any list in the document."""
    items = strings = 0
    lengths: dict = {}
    stack = [document]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            length = lengths.get(value)
            if length is None:
                length = lengths[value] = M.utf8_length(value)
            strings += length
        elif isinstance(value, dict):
            stack.extend(v for k, v in value.items() if k not in OWN_BOUND)
        elif isinstance(value, list):
            items += len(value)
            stack.extend(value)
        if items > M.ITEM_LIMIT or strings > M.STRING_LIMIT:
            raise Refusal('documentLimit')


def read_dispatch_slots(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Reader(bytes(data)).document()


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def lines(document: dict) -> bytes:
    """§7: the document as JSON lines."""
    listed = (('types', 'type'), ('tables', 'table'), ('slots', 'slot'))
    head = {key: value for key, value in document.items() if key not in dict(listed)}
    uuid = document['image'].get('uuid')
    named = {} if uuid is None else {'image': uuid}
    out = [canonical(dict(head, row='image'))]
    for key, row in listed:
        out += [canonical(dict(element, row=row, **named)) for element in document[key]]
    return b''.join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift dispatch slots of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--lines', action='store_true', help='write JSON lines')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            # A universal file may be larger than the limit of one slice; read a bounded amount.
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        document = read_dispatch_slots(M.select_slice(data, options.arch))
        output = lines(document) if options.lines else canonical(document)
    except Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
