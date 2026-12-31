#!/usr/bin/env python3
"""The stored property that an action is read from, for a row whose code names no function.

docs/swift/SWIFT_VIEW_TREES_CONTRACT.md §8.9. The code loads the function and its context from `B + o`,
where `o` is the 32-bit field offset that it loads from the metadata of a struct `T`; the record of that
field names it. This states what the action is read from: not which value of `T`, and no function.

The flow is that of the literals reader, which is that of the static data reader: this module follows the
metadata, the offsets, the addresses and the loaded words in its registers and frame cells, and joins two
paths so that only equal facts stay. Nothing is loaded or run.

A value here is a tuple whose first item starts with `x`:

- ('xm', type, constant, calls): metadata of `type`, and a constant added to it;
- ('xo', type, k, calls, loads): the 32-bit word at metadata + k, sign-extended; `type` None, not proven;
- ('xp', base, type, k, calls, loads, constant): a base plus such an offset, plus a constant;
- ('xf', base, type, k, calls, loads, constant, places): the 8 bytes loaded at such an address;
- ('xl', place): 8 bytes loaded from anywhere else;
- ('x?', offset): the paths to here disagree about one of the facts above; `offset` when one of them
  has an 'xo' here.

A base is named by the word that adds the offset to it, and by nothing else: paths that bring different
bases into one addition read the same property.
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swift_view_trees_literals as L  # noqa: E402

D = L.D
FACTS = ('xm', 'xo', 'xp', 'xf', 'x?')
UNLIKE = ('x?', False)
WORD_LIMIT = 16_384  # of one function
VISIT_LIMIT = 16     # of one block
# §8.9: each condition is one method of `Sources`, and `REASONS` is the order of the reasons.
REASONS = ('functionNotRead', 'flowLimit', 'unlikeOnPaths', 'notALoad', 'offsetNotFromMetadata',
           'metadataNotProven', 'notAFunctionField')
STEPS = REASONS[2:6]  # a row says `notProven` for these


def join(one, two):
    """What stays of two values where two paths meet: a fact only when both paths have the same one,
    with the same loads, metadata call, offset load and address. None when nothing is known."""
    if one == two:
        return one
    if not any(value and value[0] in FACTS for value in (one, two)):
        return None
    return 'x?', any(value and (value[0] == 'xo' or value == ('x?', True)) for value in (one, two))


def unlike(value) -> bool:
    return bool(value) and value[0] == 'x?'


class State(D.State):
    __slots__ = ()

    def copy(self):
        return State(self.regs.copy(), self.slots.copy(), self.low)

    def meet(self, other) -> bool:
        before = self.regs.copy(), self.slots.copy(), self.low
        kept = []
        for mine, theirs in ((self.regs, other.regs), (self.slots, other.slots)):
            joined = {key: join(mine.get(key), theirs.get(key)) for key in {*mine, *theirs}}
            kept.append({key: value for key, value in joined.items() if value and value[0] in FACTS})
        super().meet(other)
        self.regs.update(kept[0])
        self.slots.update(kept[1])
        return before != (self.regs, self.slots, self.low)


def signed(value: int, bits: int) -> int:
    return value - ((value >> bits - 1 & 1) << bits)


class SourceFlow(L.ConstantFlow):
    """The literals reader's flow that also follows field offsets and what is loaded through them."""

    accessors: dict = {}  # address of a metadata accessor: the one type whose descriptor names it
    visits: dict = {}
    limited = False
    at_call: dict = {}    # (place, call): registers there, joined over every walk
    origin = None         # the word of the function walked that the calls below it come from

    def walk(self, state, block, limit, bounds, found, watched=None, held=None):
        self.visits[block] = self.visits.get(block, 0) + 1
        if self.visits[block] > VISIT_LIMIT:
            self.limited = True
        return super().walk(state, block, limit, bounds, found, watched, held)

    def _forget(self, state, place):
        """A word that names a value again ends what was named by it before."""
        for held in (state.regs, state.slots):
            for key, value in list(held.items()):
                if value[0] in ('xp', 'xf') and value[1] == place:
                    del held[key]

    def _base(self, state, other, place):
        """The name of the base that the word at `place` adds an offset to, or None when `other`, the
        operand beside the offset, may be an offset too."""
        if other == ('x?', True):
            return None
        self._forget(state, place)
        return place

    def step(self, state, op, place, facts):
        word = self.words[(place - self.base) // 4]
        found = self._offset(state, word, place) or self._sum(state, word, place) \
            or self._written_back(state, word) or {}
        loaded = self._loads(state, word, place)
        super().step(state, op, place, facts)
        for register, value in found.items():
            if register != 31:
                state.set(register, value)
        for register, (value, own) in loaded.items():
            # A word of the frame that the flow knows stays; another load names what it read.
            if register != 31 and (own or register not in state.regs):
                state.set(register, value)

    def _offset(self, state, word, place):
        """Condition 2 and 3: `LDRSW` from metadata at a constant."""
        rt, rn, rm = word & 31, word >> 5 & 31, word >> 16 & 31
        if word & 0xFFC00000 == 0xB9800000:  # LDRSW, unsigned offset
            constant = (word >> 10 & 0xFFF) * 4
        elif word & 0xFFE00C00 == 0xB8800000:  # LDURSW
            constant = signed(word >> 12 & 0x1FF, 9)
        elif word & 0xFFE00C00 == 0xB8A00800:  # LDRSW, register offset
            index = state.regs.get(rm)
            if not index or index[0] != 'k':
                return {rt: ('xo', None, None, frozenset(), frozenset((place,)))}
            constant = index[1] << (2 if word >> 12 & 1 else 0)
        else:
            return None
        base = state.regs.get(rn)
        if unlike(base):
            return {rt: ('x?', True)}
        if base and base[0] == 'xm':
            return {rt: ('xo', base[1], base[2] + constant, base[3], frozenset((place,)))}
        return {rt: ('xo', None, constant, frozenset(), frozenset((place,)))}

    def _sum(self, state, word, place):
        """Condition 2: `ADD Xd, B, o`, or a constant added to an address or to metadata."""
        rd, rn, rm = word & 31, word >> 5 & 31, word >> 16 & 31
        shifted = word & 0xFF20FC00 == 0x8B000000
        extended = word & 0xFFE01C00 == 0x8B200000 and word >> 13 & 7 in (3, 6, 7)  # UXTX, SXTW, SXTX
        if shifted or extended:
            values = [state.regs.get(r) if r != 31 else None for r in (rn, rm)]
            if extended and word >> 13 & 7 == 6 and values[0] and values[0][0] == 'xo':
                return None  # SXTW widens the other operand: the sum is not B + o
            offsets = [value for value in values if value and value[0] == 'xo']
            if len(offsets) != 1:
                return {rd: UNLIKE} if any(map(unlike, values)) else None
            offset = offsets[0]
            base = self._base(state, values[0] if offset is values[1] else values[1], place)
            return {rd: UNLIKE if base is None else
                    ('xp', base, offset[1], offset[2], offset[3], offset[4], 0)}
        if word & 0xFF800000 == 0x91000000:  # ADD of an immediate, 64 bits
            source = state.regs.get(rn) if rn != 31 else None
            number = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
            if source and source[0] == 'xp':
                return {rd: source[:6] + (source[6] + number,)}
            if source and source[0] == 'xm':
                return {rd: ('xm', source[1], source[2] + number, source[3])}
            if unlike(source):
                return {rd: UNLIKE}
        return None

    def _written_back(self, state, word):
        """A load that moves its base: metadata stays metadata, with the constant added. The
        value witness table is read this way, before the field offsets."""
        rn = word >> 5 & 31
        if word & 0xFFE00400 == 0xF8400400:  # LDR, pre- or post-index
            step = signed(word >> 12 & 0x1FF, 9)
        elif word & 0xFE400000 == 0xA8400000 and word >> 30 == 2 and word >> 23 & 7 in (1, 3):  # LDP
            step = signed(word >> 15 & 0x7F, 7) * 8
        else:
            return None
        value = state.regs.get(rn) if rn != 31 else None
        if value and value[0] == 'xm' and rn not in (word & 31, word >> 10 & 31):
            return {rn: ('xm', value[1], value[2] + step, value[3])}
        return None

    def _loads(self, state, word, place):
        """Condition 1: each 64-bit load of a word: {register: (value, whether it replaces the flow's)}."""
        rt, rn, rm = word & 31, word >> 5 & 31, word >> 16 & 31
        registers = (rt,)
        index = None
        if word & 0xFFC00000 == 0xF9400000:  # LDR, unsigned offset
            constant = (word >> 10 & 0xFFF) * 8
        elif word & 0xFFE00000 == 0xF8400000 and word >> 10 & 3 != 2:  # LDUR, pre- and post-index
            constant = 0 if word >> 10 & 3 == 1 else signed(word >> 12 & 0x1FF, 9)
        elif word & 0xFFE00C00 == 0xF8600800:  # LDR, register offset
            constant, index = 0, rm
        elif word & 0xFE400000 == 0xA8400000 and word >> 30 == 2 and word >> 23 & 7 in (1, 2, 3):  # LDP
            constant = 0 if word >> 23 & 7 == 1 else signed(word >> 15 & 0x7F, 7) * 8
            registers = (rt, word >> 10 & 31)
        else:
            return {}
        base = state.regs.get(rn) if rn != 31 else None
        address = None
        if index is not None:
            other = state.regs.get(index) if index != 31 else None
            plain = not word >> 12 & 1 and word >> 13 & 7 in (3, 6, 7)
            pair = [value for value in (base, other) if value and value[0] == 'xo']
            if word >> 13 & 7 == 6 and base and base[0] == 'xo':
                pair = []  # SXTW widens the index, which must then be the offset
            name = None
            if plain and len(pair) == 1:
                offset = pair[0]
                name = self._base(state, base if offset is other else other, place)
            if name is not None:
                address = ('xp', name, offset[1], offset[2], offset[3], offset[4], 0)
            elif unlike(base) or unlike(other):
                return {r: (UNLIKE, True) for r in registers}
        elif base and base[0] == 'xp':
            address = base
        elif unlike(base):
            return {r: (UNLIKE, True) for r in registers}
        elif base and base[0] == 's':
            return {}  # a frame cell: the flow has it or nothing
        found = {}
        for number, register in enumerate(registers):
            if address is None:
                found[register] = ('xl', place), False
            else:
                found[register] = ('xf', *address[1:6], address[6] + constant + 8 * number,
                                   frozenset((place,))), True
        return found

    def call(self, state, target, place, facts, depth=0):
        if not depth:
            self.origin = place
        held = {r: state.regs.get(r) for r in (*range(9), 20)}
        key = self.origin, place
        before = self.at_call.get(key)
        self.at_call[key] = held if before is None else {r: join(before[r], v) for r, v in held.items()}
        super().call(state, target, place, facts, depth)
        type_ = self.accessors.get(target)
        if type_ is not None:  # condition 3: the result of the accessor that T's descriptor names
            state.set(0, ('xm', type_, 0, frozenset((place,))))


class Sources(L.Literals):
    """`of(place, call, function, context)` states §8.9 for the pair in those registers at the call
    that the place (§8.8) leads to."""

    def __init__(self, base, words, starts, data=frozenset(), section=lambda address, length: None,
                 symbol_of=lambda target: None, bound_of=lambda slot: None, types=()):
        super().__init__(base, words, starts, data, section, symbol_of, bound_of)
        self.flow = SourceFlow(base, words, starts, data, symbol_of, bound_of)
        self.read: dict = {}  # number of a function: (registers at its calls, whether a limit was passed)
        self.use(types)

    def use(self, types):
        """The type entries of the image's metadata."""
        self.types = {int(entry['address'], 16): entry for entry in types}
        named: dict = {}
        for address, entry in self.types.items():
            if 'accessor' in entry:
                named.setdefault(int(entry['accessor'], 16), []).append(address)
        self.flow.accessors = {accessor: held[0] for accessor, held in named.items() if len(held) == 1}

    def _state(self, place, call):
        """The registers at a call, or the reason why its function is not read."""
        index = (place - self.base) // 4
        number = self._function_of(index)
        if number is None:
            return 'functionNotRead'
        if number not in self.read:
            flow = self.flow
            if any(flow.ops[i][0] == D.BR for i in range(flow.starts[number], flow.ends[number])):
                self.read[number] = 'functionNotRead'
            elif flow.ends[number] - flow.starts[number] > WORD_LIMIT:
                self.read[number] = 'flowLimit'
            else:
                flow.seen, flow.at_call, flow.visits, flow.limited = {}, {}, {}, False
                plain, D.State = D.State, State
                try:
                    flow.follow(number)
                finally:
                    D.State = plain
                self.read[number] = 'flowLimit' if flow.limited else flow.at_call
        if index not in self._reached(number):  # the place: the call that stands in this function
            return 'functionNotRead'
        found = self.read[number]
        return found if isinstance(found, str) else found.get((place, call), 'functionNotRead')

    def _reached(self, number):
        """The words that a path of direct branches reaches from the start of a function."""
        flow = self.flow
        first, end = flow.starts[number], flow.ends[number]
        reached, pending = set(), [first]
        while pending:
            index = pending.pop()
            while first <= index < end and index not in reached:
                reached.add(index)
                op = flow.ops[index]
                if op[0] in (D.B, D.COND) and self.base + 4 * first <= op[3] < self.base + 4 * end:
                    pending.append((op[3] - self.base) // 4)
                if op[0] in (D.B, D.BR, D.RET, D.TRAP, D.DATA):
                    break
                index += 1
        return reached

    def _function_of(self, index):
        flow = self.flow
        import bisect
        number = bisect.bisect_right(flow.starts, index) - 1
        return number if number >= 0 and index < flow.ends[number] else None

    # The conditions, each in its own place. Each gives a reason, or None where it holds.
    @staticmethod
    def alike(one, two):
        return 'unlikeOnPaths' if unlike(one) or unlike(two) else None

    @staticmethod
    def loaded(one, two):
        """Condition 1: both words are loads, of P and P + 8 of one P."""
        if not all(value and value[0] in ('xf', 'xl') for value in (one, two)):
            return 'notALoad'
        if one[0] == 'xl' or two[0] == 'xl':
            return 'offsetNotFromMetadata'
        if one[1:6] != two[1:6] or one[6] != 0 or two[6] != 8:  # one P, by one offset load
            return 'notALoad'
        return None

    @staticmethod
    def proven(one):
        """Condition 3: the offset was loaded from the metadata of a known type."""
        return None if one[2] is not None else 'metadataNotProven'

    def field(self, one):
        """Conditions 4 and 5: (the type, the field's record, whether it is optional), or None."""
        entry, constant = self.types[one[2]], one[3]
        fields, vector = entry.get('fields'), entry.get('fieldOffsetVector')
        if entry['kind'] != 'struct' or fields is None or vector is None or (constant - 8 * vector) % 4:
            return None
        number = (constant - 8 * vector) // 4
        if not 0 <= number < len(fields):
            return None
        record = fields[number]
        mangled = record.get('type', {}).get('mangled', '')
        optional = mangled.endswith('Sg')
        text = record.get('type', {}).get('text', '')
        if 'name' not in record or 'declined' in record or ' -> ' not in text \
                or not mangled.removesuffix('Sg').endswith('c'):
            return None
        return entry, record, optional

    def of(self, place: int, call: int, function: int, context: int) -> dict:
        """{'source': …, 'evidence': […]} or {'sourceUnknown': reason}."""
        held = self._state(place, call)
        if isinstance(held, str):
            return {'sourceUnknown': held}
        one, two = held.get(function), held.get(context)
        reason = self.alike(one, two) or self.loaded(one, two) or self.proven(one)
        if reason:
            return {'sourceUnknown': reason}
        found = self.field(one)
        if found is None:
            return {'sourceUnknown': 'notAFunctionField'}
        entry, record, optional = found
        evidence = [f'{name}:0x{place:x}' for name, places in (('metadata', one[4]), ('offset', one[5]),
                                                               ('field', one[7])) for place in sorted(places)]
        return {'source': {'type': entry['name'], 'descriptor': entry['address'], 'field': record['name'],
                           'optional': optional}, 'evidence': evidence}
