"""The rows of a view tree that come from code: actions of buttons and content closures of scenes.

docs/swift/SWIFT_VIEW_TREES_CONTRACT.md §8. Inspected bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import bisect
import re
import struct

import swift_static_data_reference as D

# §8.2 The initializers that are read: symbol → (kind, register of the function, of its context).
INITIALIZERS = {
    '$s7SwiftUI6ButtonVA2A4TextVRszrlE_6actionACyAEGAA18LocalizedStringKeyV_yyctcfC': ('action', 4, 5),
    '$s7SwiftUI6ButtonV6action5labelACyxGyyc_xyXEtcfC': ('action', 0, 1),
    '$s7SwiftUI11WindowGroupV2id5title11lazyContentACyxGSSSg_AA4TextVSgxyctcfC': ('closure', 6, 7),
    '$s7SwiftUI6WindowV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC': ('closure', 6, 7),
}
OTHER_BUTTON = re.compile(r'\$s7SwiftUI6ButtonV.*fC')
ALLOCATION = 'swift_allocObject'
CAPTURE_LIMIT = 64
BOX_KIND = 0x400


def calls_of(data: bytes):
    """The reader of the static data, its address flow and the state before every call."""
    calls: dict[int, tuple] = {}
    found: list = []
    plain = D.Flow

    class Recording(plain):
        def call(self, state, target, place, facts, depth=0):
            if not found:
                found.append(self)
            if depth == 0:
                symbol = self.symbol_of(target) if target else None
                calls[place] = (symbol, {r: state.regs.get(r) for r in range(8)})
            return super().call(state, target, place, facts, depth)

    D.Flow = Recording
    try:
        reader = D.Reader(data)
        reader.document()
    finally:
        D.Flow = plain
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

    def forwards(self, function: int) -> int | None:
        """§8.3: where a function goes that only loads from its context and branches on."""
        loaded = False
        for at, word in self.words(function):
            if word & 0xFC000000 == 0x14000000:  # B
                offset = word & 0x3FFFFFF
                target = at + 4 * (offset - (offset >> 25 << 26))
                return target if loaded and target in self.known else None
            if word & 0xFFC00000 in (0xF9400000, 0xA9400000):  # LDR, LDP of 64 bits
                loaded = loaded or word >> 5 & 31 == 20
            elif word & 0xFFE0FFE0 != 0xAA0003E0:  # MOV between registers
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


def rows_from_code(data: bytes, walk, types) -> None:
    """§8: add the `action` and `closure` rows under the roots that `walk` holds."""
    code = Code(data)
    if code.flow is None:
        return
    found, taken = [], set()
    for place, (symbol, regs) in sorted(code.calls.items()):
        name = symbol_name(symbol)
        entry = INITIALIZERS.get(name)
        if entry is None:
            if OTHER_BUTTON.fullmatch(name):
                found.append((place, name, 'action', None))
            continue
        kind, function, context = entry
        value = code.value(regs.get(function), regs.get(context), types)
        found.append((place, name, kind, value))
        if kind == 'action':  # an action is not searched for what a body shows
            for key in ('function', 'address'):
                if key in value:
                    taken.add(int(value[key], 16))
    roots = [row for row in walk.rows if row['kind'] in ('app', 'body') and 'address' in row]
    addresses = {int(row['address'], 16) for row in roots}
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
            row = walk.add(kind, root['id'], kind, evidence=evidence, **values)
            walk.unknown(row, 'node' if kind == 'action' else 'scene', 'notProven')
            if value is None:
                walk.unknown(row, 'closure', 'unlistedInitializer')
