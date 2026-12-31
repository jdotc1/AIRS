#!/usr/bin/env python3
"""Reference reader for the static data of one ARM64 Mach-O Swift image.

This is the check on the native reader. It follows
docs/swift/SWIFT_STATIC_DATA_CONTRACT.md, and the parts below name its
sections, in order. "M" is the contract it builds on, read by
swift_metadata_reference.py; instructions are read with arm64_effects.
Inspected bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
import heapq
import importlib.util
from pathlib import Path
import struct
import sys


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Loaded by path: an isolated interpreter has neither folder on its module path.
_ROOT = Path(__file__).resolve().parents[1]
M = _load('swift_metadata_reference', _ROOT / 'scripts/swift_metadata_reference.py')
A = _load('arm64_effects', _ROOT / 'src/airs/arm64_effects.py')

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal
MASK = (1 << 64) - 1

KIND = 'airs.swift-static-data'
MODEL = 'swift-static-data-v4'
FLOW_MODEL = 'swift-address-flow-v3'

LC_FUNCTION_STARTS, LC_DATA_IN_CODE = 0x26, 0x29
SYMBOL_STUBS = 8
TEXT_PLACES = (b'__const', b'__constg_swiftt', b'__swift5_typeref', b'__swift5_capture')
OTHER_PLACES = (b'__const', b'__data', b'__bss', b'__common')
# §4.3: symbol: (register of the name, register of the length).
TYPE_LOOKUPS = {'swift_getTypeByMangledNameInContext': (0, 1),
                'swift_getTypeByMangledNameInContext2': (0, 1),
                'swift_getTypeByMangledNameInContextInMetadataState': (1, 2),
                'swift_getTypeByMangledNameInContextInMetadataState2': (1, 2)}
# §4.5: the metadata is in x0.
ALLOCATIONS = ('swift_allocObject', 'swift_initStackObject')
SHORT_WORDS, SHORT_DEPTH = 16, 4
# §4.5: initialization takes the object in x1; layout takes these registers, or
# the array at x3 with the number of elements in x2.
INITIALIZATION = 'swift_initStaticObject'
LAYOUTS = {'swift_getTupleTypeLayout2': (1, 2), 'swift_getTupleTypeLayout3': (1, 2, 3),
           **dict.fromkeys(('swift_initEnumMetadataSingleCase', 'swift_initEnumMetadataSinglePayload',
                            'swift_initRawStructMetadata', 'swift_initRawStructMetadata2'), (2,))}
LAYOUT_ARRAYS = dict.fromkeys(('swift_initStructMetadata', 'swift_initClassMetadata', 'swift_initClassMetadata2',
                               'swift_updateClassMetadata', 'swift_updateClassMetadata2',
                               'swift_initEnumMetadataMultiPayload'), MASK)  # the bits of x2 that count
LAYOUT_ARRAYS['swift_getTupleTypeLayout'] = 0xFFFF
WITNESS_TABLE_LAYOUT = 64  # §6.4
# §5.10: the two imports of a complete array, the class of an initialized one, and
# the stride of each element type that has one.
STATIC_ARRAY = '$ss20__StaticArrayStorageCN'
IMMORTAL = '_swiftImmortalRefCount'
ARRAY_CLASS = b's23_ContiguousArrayStorageC'
ARRAY_CLASS_SYMBOL = '$ss23_ContiguousArrayStorageCMn'
STRIDES = {name: stride for stride, names in (
    (8, (b'Si', b'Su', b'Sd', b's5Int64V', b's6UInt64V')), (4, (b'Sf', b's5Int32V', b's6UInt32V')),
    (2, (b's5Int16V', b's6UInt16V')), (1, (b'Sb', b's4Int8V', b's5UInt8V')), (16, (b'SS',)),
    (24, (b's12StaticStringV',))) for name in names}
PAIR_WORK = 64  # of the work limit, for each resilient witness
TARGET_KINDS = {'class': 'typeDescriptor', 'struct': 'typeDescriptor', 'enum': 'typeDescriptor',
                'nominal': 'typeDescriptor', 'protocol': 'protocolDescriptor',
                'opaqueType': 'opaqueTypeDescriptor', 'accessor': 'code'}
# §5.4: the kinds of a key path component, and the words of a computed one.
OPTIONALS = ('optionalChain', 'optionalWrap', 'optionalForce')
FIELDS = {1: 'struct', 3: 'class'}
WITNESS_ROLES = ('destroy', 'copy', 'equals', 'hash')
# §5.7, §5.8: the control bytes whose targets may be records, and the kinds of those.
SHAPES = {10: 'existentialShape', 11: 'nonUniqueExistentialShape'}
OBJC_REFERENCE = 12
NAMED_TARGETS = (*SHAPES.values(), 'objcProtocolReference')


# §3, §4 Instructions and address flow ------------------------------------------

# What one word does to the flow.
(PAGE, ADDRESS, MOVE, ADD, NAME, LENGTH, TAG, MEMORY, OTHER,
 B, COND, BR, RET, TRAP, BL, BLR, REFUSED, DATA, CONSTANT) = range(19)
ENDS = frozenset((B, COND, BR, RET, TRAP, DATA))
NO_PASS = frozenset((B, BR, RET, TRAP, DATA))
BRANCHES = frozenset((B, COND, BR, RET, TRAP, BL, BLR))

# A value is (tag, number): 'p' page, 'a' address, 's' stack, 'e' entry, 'w' word,
# 'n' name, 'l' length, 't' type, 'c' constant; bound(s, a) is ('b', s, a) and
# result(f, a) is ('r', f, a). None, or no entry, is nothing known.
ENTRY = tuple(('e', r) for r in range(8))


def classify(word: int, address: int):
    """(what, effect, registers written, number) of one word that is not data."""
    effect = A.decode_effect(word, address)
    if effect is None:
        # §4.2: signing, authenticating and stripping write one register only.
        if word >> 16 == 0xDAC1 and word >> 10 & 63 <= 17:
            return OTHER, None, (word & 31,) if word & 31 != 31 else (), 0
        return REFUSED, None, (), 0
    kind = effect.kind
    writes = effect.writes + (31,) if effect.writes_sp else effect.writes
    what, number = OTHER, 0
    if kind == 'constant':
        form = word & 0x9F000000
        if form == 0x90000000:
            what = PAGE
        elif form == 0x10000000:
            what = ADDRESS
        elif word & 0x7FE00000 == 0x52800000:  # MOVZ without a shift
            what, number = CONSTANT, effect.value
    elif kind == 'move':
        what = MOVE
    elif kind == 'add':
        what = ADD
    elif kind == 'add_extended':
        if word & 0xFFE0FC00 == 0x8B20C000:
            what = NAME
    elif kind == 'logical':
        if effect.operation == 'orr' and effect.rn == 31:
            what, number = CONSTANT, effect.value
        elif effect.operation == 'orr' and effect.value == 1:
            what = TAG
    elif kind == 'compute':
        if word & 0xFFFFFC00 == 0x9360FC00:
            what, number = LENGTH, (word >> 5) & 31
        elif word & 0xFF8003E0 == 0x320003E0:  # 32-bit ORR with the zero register
            what, number = CONSTANT, A.logical_mask(False, word >> 22 & 1, word >> 16 & 63, word >> 10 & 63)
    elif kind in ('load', 'store', 'update'):
        what = MEMORY
        if effect.rn is None and kind == 'load':  # literal
            immediate = (word >> 5) & 0x7FFFF
            number = (address + 4 * (immediate - ((immediate & 0x40000) << 1))) & MASK
            if word >> 30 > (2 if word >> 26 & 1 else 1):  # LDRSW
                number = None
        else:  # whether the base register is changed, by zero too
            family = (word >> 27) & 7
            number = bool(effect.step != 0
                          or family == 5 and word >> 23 & 1
                          or family == 7 and not word >> 24 & 1 and not word >> 21 & 1 and word >> 10 & 1)
    elif kind == 'branch':
        what, number = B, effect.target
    elif kind == 'branch_if':
        what, number = COND, effect.target
    elif kind == 'branch_register':
        what = BR
    elif kind == 'return':
        what = RET
    elif kind == 'trap':
        what = TRAP
    elif kind == 'call':
        what, number = BL, effect.target
    elif kind == 'call_register':
        what, number = BLR, None
    return what, effect, writes, number


class State:
    __slots__ = ('regs', 'slots', 'low')

    def __init__(self, regs=None, slots=None, low=None):
        self.regs = {} if regs is None else regs
        self.slots = {} if slots is None else slots
        self.low = low

    def copy(self):
        return State(self.regs.copy(), self.slots.copy(), self.low)

    def set(self, register, value):
        self.regs[register] = value
        if value[0] == 's' and register != 29 and register != 31:
            if self.low is None or value[1] < self.low:
                self.low = value[1]

    def forget_above(self):
        """Every slot that ends above `low`."""
        if self.low is not None and self.slots:
            for d in [d for d in self.slots if d + 8 > self.low]:
                del self.slots[d]

    def meet(self, other) -> bool:
        changed = False
        for mine, theirs in ((self.regs, other.regs), (self.slots, other.slots)):
            lost = [k for k, v in mine.items() if theirs.get(k) != v]
            for k in lost:
                del mine[k]
            changed = changed or bool(lost)
        if other.low is not None and (self.low is None or other.low < self.low):
            self.low, changed = other.low, True
        return changed


class Facts:
    """§4.5, of one block: uses (address, by, from, register), roles, calls,
    initializations (object, from, result in x0 or None), type layouts (address,
    from, register) and imported layouts (from, register, slot, symbol)."""
    __slots__ = ('uses', 'roles', 'calls', 'initializations', 'layouts', 'imported')

    def __init__(self):
        self.uses, self.roles, self.calls = [], [], []
        self.initializations, self.layouts, self.imported = [], [], []


class Flow:
    """The flow over the words of the code. `symbol_of` names what a stub leads to,
    `bound_of` the symbol that a pointer slot resolves to."""

    def __init__(self, base: int, words, starts, data=frozenset(), symbol_of=lambda target: None,
                 bound_of=lambda slot: None):
        self.base, self.words, self.data, self.symbol_of = base, words, data, symbol_of
        self.bound_of = bound_of
        # Filled by facts(): {object: (calls, references)}, {address: calls
        # that take a layout there}, {(from, register, slot, symbol)}.
        self.initializations, self.layouts, self.imported = {}, {}, set()
        self.starts = [(start - base) // 4 for start in starts]
        self.ends = self.starts[1:] + [len(words)]
        self.function = {start: index for index, start in enumerate(starts)}
        self.ops: list = [None] * len(words)
        self.memo: dict = {}
        self.shorts: dict = {}
        self.summaries: dict = {}
        self.refused = 0
        for index in range(self.starts[0] if self.starts else len(words), len(words)):
            self.ops[index] = self.decode(index)
            self.refused += self.ops[index][0] == REFUSED

    def decode(self, index):
        if index in self.data:
            return DATA, None, (), 0
        word = self.words[index]
        found = self.memo.get(word)
        if found is None:
            found = classify(word, self.base + 4 * index)
            effect = found[1]
            relative = effect is not None and (effect.kind in ('constant', 'branch', 'branch_if', 'call')
                                               or effect.kind == 'load' and effect.rn is None)
            if not relative:
                self.memo[word] = found
        return found

    # §4.2 One instruction; calls and branches are not here.
    def step(self, state: State, op, place: int, facts: Facts):
        what, effect, writes, number = op
        regs = state.regs
        if what == OTHER:
            for r in writes:
                regs.pop(r, None)
        elif what == MEMORY:
            self.memory(state, effect, writes, number, place, facts)
        elif what == ADD:
            source = regs.get(effect.rn)
            for r in writes:
                regs.pop(r, None)
            if source is not None and writes:
                if source[0] in 'pa':
                    value = (source[1] + effect.value) & MASK
                    facts.uses.append((value, 'formed' if source[0] == 'p' else 'moved', place, effect.rd))
                    state.set(effect.rd, ('a', value))
                elif source[0] == 's':
                    state.set(effect.rd, ('s', source[1] + effect.value))
                elif source[0] == 'b':
                    state.set(effect.rd, ('b', source[1], (source[2] + effect.value) & MASK))
        elif what == PAGE or what == ADDRESS:
            for r in writes:
                regs.pop(r, None)
            if writes:
                if what == ADDRESS:
                    facts.uses.append((effect.value, 'formed', place, effect.rd))
                state.set(effect.rd, ('p' if what == PAGE else 'a', effect.value))
        elif what == MOVE:
            value = None if effect.rm == 31 else regs.get(effect.rm)
            for r in writes:
                regs.pop(r, None)
            if value is not None and writes:
                state.set(effect.rd, value)
        elif what == NAME:
            first, second = regs.get(effect.rn), None if effect.rm == 31 else regs.get(effect.rm)
            for r in writes:
                regs.pop(r, None)
            if writes and first and second and first[0] == 'e' and second == ('w', first[1]) and effect.rd != 31:
                state.set(effect.rd, ('n', first[1]))
        elif what == LENGTH:
            source = None if number == 31 else regs.get(number)
            for r in writes:
                regs.pop(r, None)
            if source and source[0] == 'w' and writes:
                state.set(writes[0], ('l', source[1]))
        elif what == TAG:
            source = None if effect.rn == 31 else regs.get(effect.rn)
            for r in writes:
                regs.pop(r, None)
            if source and source[0] == 't' and writes:
                state.set(effect.rd, source)
        elif what == CONSTANT:
            for r in writes:
                regs.pop(r, None)
            if writes:
                state.set(writes[0], ('c', number))
        elif what == REFUSED:
            regs.clear()
            state.slots.clear()

    def memory(self, state, effect, writes, number, place, facts):
        regs, kind, rn, offset = state.regs, effect.kind, effect.rn, effect.offset
        if rn is None:  # literal load
            if number is not None:
                facts.uses.append((number, 'accessed', place, None))
            for r in writes:
                regs.pop(r, None)
            return
        base = regs.get(rn)
        tag = base[0] if base else ''
        if offset is not None and (tag == 'p' or tag == 'a'):
            facts.uses.append(((base[1] + offset) & MASK, 'accessed', place, rn))
        at = base[1] + offset if tag == 's' and offset is not None else None
        eights = not effect.vector and effect.width == 8 and kind != 'update'
        results = []
        if eights and kind == 'load':
            if at is not None:
                results = [(r, state.slots.get(at + 8 * i)) for i, r in enumerate(effect.registers)]
            elif tag == 'e' and offset == 0 and len(effect.registers) == 1:
                results = [(effect.registers[0], ('w', base[1]))]
            elif (tag == 'p' or tag == 'a') and offset is not None and len(effect.registers) == 1:
                slot = (base[1] + offset) & MASK
                symbol = self.bound_of(slot)
                if symbol is not None:
                    results = [(effect.registers[0], ('b', slot, 0))]
        stored = None
        if eights and kind == 'store':
            stored = [None if r == 31 else regs.get(r) for r in effect.registers]
            if len(stored) == 1 and stored[0] and stored[0][0] == 't' and tag == 'e' and offset == 0:
                facts.roles.append((base[1], stored[0][1]))
        for r in writes:
            regs.pop(r, None)
        if kind != 'load':
            if at is not None:
                if state.slots:
                    end = at + effect.size
                    for d in [d for d in state.slots if d < end and d + 8 > at]:
                        del state.slots[d]
                if stored:
                    for i, value in enumerate(stored):
                        if value is not None:
                            state.slots[at + 8 * i] = value
            elif rn == 29 or rn == 31:
                state.slots.clear()
            else:
                state.forget_above()
        moved = None
        if number:  # the base register is changed
            if effect.step is not None and tag:
                if tag == 'p' or tag == 'a':
                    moved = ('a', (base[1] + effect.step) & MASK)
                elif tag == 's':
                    moved = ('s', base[1] + effect.step)
        loaded = effect.registers if kind == 'load' and not effect.vector else ()
        for r, value in results:
            if value is not None and r != 31 and loaded.count(r) == 1 and not (number and r == rn):
                state.set(r, value)
        if moved is not None and rn not in loaded:
            state.set(rn, moved)

    # §4.3 Calls
    def short(self, target):
        """The word indexes of a function the flow goes through, or None."""
        found = self.shorts.get(target, False)
        if found is False:
            found = None
            number = self.function.get(target)
            if number is not None:
                start, end = self.starts[number], self.ends[number]
                if 0 < end - start <= SHORT_WORDS:
                    ops = self.ops[start:end]
                    whats = [op[0] for op in ops]
                    last, goal = whats[-1], ops[-1][3]
                    leaves = last == B and (goal == target or not
                                            self.base + 4 * start <= goal < self.base + 4 * end)
                    if ((last == RET or leaves) and REFUSED not in whats and DATA not in whats
                            and not any(w in (B, COND, BR, RET, TRAP) for w in whats[:-1])
                            and whats.count(BL) + whats.count(BLR) <= 1):
                        found = range(start, end)
            self.shorts[target] = found
        return found

    def summary(self, number):
        """(registers of x19-x28 that are lost, whether every slot is)."""
        found = self.summaries.get(number)
        if found is None:
            written, saved, stores, moves = set(), set(), False, False
            for what, effect, writes, _ in self.ops[self.starts[number]:self.ends[number]]:
                written.update(writes)
                moves = moves or bool(effect and effect.writes_sp)
                if effect and effect.kind in ('store', 'update'):
                    stores = stores or effect.rn == 31
                    if (effect.kind == 'store' and not effect.vector and effect.width == 8
                            and effect.rn in (29, 31)):
                        saved.update(effect.registers)
            found = self.summaries[number] = (
                tuple(r for r in range(19, 29) if r in written and r not in saved), stores and not moves)
        return found

    def call(self, state: State, target, place: int, facts: Facts, depth=0):
        regs = state.regs
        if target is not None:
            held = tuple(regs.get(r) for r in range(8))
            if any(v is not None and v[0] in 'ea' for v in held):
                facts.calls.append((place, target, held))
            body = self.short(target) if depth < SHORT_DEPTH else None
            if body is not None:
                for index in body:
                    op = self.ops[index]
                    what, at = op[0], self.base + 4 * index
                    if what == BL or what == BLR:
                        regs.pop(30, None)
                        self.call(state, op[3], at, facts, depth + 1)
                    elif what == B:
                        self.call(state, op[3], at, facts, depth + 1)
                    elif what != RET:
                        self.step(state, op, at, facts)
                return
        found = None
        number = None if target is None else self.function.get(target)
        if target is not None:
            symbol = self.symbol_of(target)
            if symbol == INITIALIZATION:
                self.initialization(regs, place, facts)
            elif symbol in LAYOUTS or symbol in LAYOUT_ARRAYS:
                self.layout(state, symbol, place, facts)
            if symbol in TYPE_LOOKUPS:
                first, second = TYPE_LOOKUPS[symbol]
                name, length = regs.get(first), regs.get(second)
                if name and name[0] == 'n' and length == ('l', name[1]):
                    found = ('t', name[1])
        for r in [r for r in regs if r <= 18 or r == 30]:
            del regs[r]
        state.forget_above()
        if number is not None:
            lost, every = self.summary(number)
            for r in lost:
                regs.pop(r, None)
            if every:
                state.slots.clear()
        if found is None and target is not None:
            found = ('r', target, tuple(v[1] if v is not None and v[0] == 'a' else None for v in held))
        if found is not None:
            state.set(0, found)

    def initialization(self, regs, place, facts):
        """§4.5: a call of swift_initStaticObject, from the state before it."""
        address, metadata = regs.get(1), regs.get(0)
        if address and address[0] == 'a':
            facts.uses.append((address[1], 'initialized', place, 1))
            facts.initializations.append(
                (address[1], place, metadata if metadata and metadata[0] == 'r' else None))

    def layout(self, state, symbol, place, facts):
        """§4.5: a call that hands type layouts to the runtime."""
        regs = state.regs
        if symbol in LAYOUTS:
            held = [(register, regs.get(register)) for register in LAYOUTS[symbol]]
        else:
            array, count = regs.get(3), regs.get(2)
            if not (array and array[0] == 's' and count and count[0] == 'c'):
                return
            # Over the slots that hold something: the count may be anything.
            first, end = array[1], array[1] + 8 * (count[1] & LAYOUT_ARRAYS[symbol])
            held = [(3, value) for d, value in state.slots.items() if first <= d < end and not (d - first) % 8]
        for register, value in held:
            if value is None:
                continue
            if value[0] == 'a':
                facts.uses.append((value[1], 'layout', place, register))
                facts.layouts.append((value[1], place, register))
            elif value[0] == 'b' and value[2] == WITNESS_TABLE_LAYOUT:
                name = self.bound_of(value[1])
                if name.endswith('WV'):
                    facts.imported.append((place, register, value[1], name))

    # §4.4 Order
    def run(self, number: int) -> list[Facts]:
        """The facts of each block of one function, from the states that stand at the end."""
        first, end = self.starts[number], self.ends[number]
        if first == end:
            return []
        ops, base = self.ops, self.base
        low_address, high_address = base + 4 * first, base + 4 * end
        leaders = {first}
        for index in range(first, end):
            what = ops[index][0]
            if what in ENDS:
                leaders.add(index + 1)
                if (what == B or what == COND) and low_address <= ops[index][3] < high_address:
                    leaders.add((ops[index][3] - base) // 4)
        leaders.discard(end)
        order = sorted(leaders)
        limits = dict(zip(order, order[1:] + [end]))
        states: dict = {first: State({**dict(enumerate(ENTRY)), 31: ('s', 0)})}
        facts: dict = {}
        pending, queued, closed, fresh = [first], {first}, set(), [first]
        unreached = 0
        while True:
            while pending:
                block = heapq.heappop(pending)
                queued.discard(block)
                state, found = states[block].copy(), Facts()
                facts[block] = found
                limit = limits[block]
                what = OTHER
                for index in range(block, limit):
                    op = ops[index]
                    what = op[0]
                    if what in BRANCHES or what == DATA:
                        place = base + 4 * index
                        target = op[3]
                        if what == BL or what == BLR:
                            state.regs.pop(30, None)
                            self.call(state, target, place, found)
                        elif what == B:
                            if not low_address <= target < high_address or target == low_address:
                                self.call(state, target, place, found)
                        elif what == COND:
                            if not low_address <= target < high_address:
                                self.call(state.copy(), target, place, found)
                    else:
                        self.step(state, op, base + 4 * index, found)
                passed = []
                if what == B or what == COND:
                    target = ops[limit - 1][3]
                    if low_address <= target < high_address and not (what == B and target == low_address):
                        passed.append((target - base) // 4)
                if what not in NO_PASS and limit < end:
                    passed.append(limit)
                for successor in passed:
                    if successor in closed:
                        continue
                    held = states.get(successor)
                    if held is None:
                        states[successor] = state.copy()
                        fresh.append(successor)
                    elif not held.meet(state):
                        continue
                    if successor not in queued:
                        queued.add(successor)
                        heapq.heappush(pending, successor)
            while unreached < len(order) and order[unreached] in states:
                unreached += 1
            if unreached == len(order):
                return [facts[block] for block in order]
            closed.update(fresh)
            block = order[unreached]
            states[block] = State()
            pending, queued, fresh = [block], {block}, [block]

    def facts(self):
        """(uses as a set, {function: roles}, {(cell, reference): calls}, {metadata: calls that
        allocate with it}) of the whole code."""
        uses, roles, sites = set(), {}, {}
        initializations = []
        for number, start in enumerate(self.starts):
            address = self.base + 4 * start
            for found in self.run(number):
                uses.update(found.uses)
                initializations.extend(found.initializations)
                for value, place, _ in found.layouts:
                    self.layouts.setdefault(value, set()).add(place)
                self.imported.update(found.imported)
                if found.roles:
                    roles.setdefault(address, set()).update(found.roles)
                for place, target, held in found.calls:
                    sites.setdefault(target, set()).add((address, place, held))
        spread = [(function, role) for function, held in roles.items() for role in held]
        while spread:
            function, (c, r) = spread.pop()
            for caller, _, held in sites.get(function, ()):
                first, second = held[c], held[r]
                if first and second and first[0] == 'e' and second[0] == 'e':
                    role = (first[1], second[1])
                    if role not in roles.setdefault(caller, set()):
                        roles[caller].add(role)
                        spread.append((caller, role))
        lookups: dict = {}
        for function, held_roles in roles.items():
            for _, place, held in sites.get(function, ()):
                for c, r in held_roles:
                    first, second = held[c], held[r]
                    if first and second and first[0] == 'a' and second[0] == 'a':
                        lookups.setdefault((first[1], second[1]), set()).add(place)
                        uses.add((first[1], 'cell', place, c))
                        uses.add((second[1], 'reference', place, r))
        for value, place, result in initializations:
            calls, references = self.initializations.setdefault(value, (set(), set()))
            calls.add(place)
            if result is not None:
                held = result[2]
                found = {held[r] for c, r in roles.get(result[1], ())
                         if held[c] is not None and held[r] is not None}
                if len(found) == 1:
                    references.update(found)
        allocated: dict = {}
        for (place, value, register) in self.allocations(sites):
            allocated.setdefault(value, set()).add(place)
            uses.add((value, 'allocated', place, register))
        return uses, roles, lookups, allocated

    def allocations(self, sites):
        """(call, metadata address, register) of every allocation of §4.5."""
        found = set()
        holders = {target: {0} for target in sites
                   if target not in self.function and self.symbol_of(target) in ALLOCATIONS}
        spread = [(target, 0) for target in holders]
        while spread:
            target, register = spread.pop()
            for caller, place, held in sites.get(target, ()):
                value = held[register]
                if value is None:
                    continue
                if value[0] == 'a':
                    found.add((place, value[1], register))
                elif value[0] == 'e' and value[1] not in holders.setdefault(caller, set()):
                    holders[caller].add(value[1])
                    spread.append((caller, value[1]))
        return found


# The reader -------------------------------------------------------------------

def spelled(name: bytes) -> str:
    return ''.join(chr(b) if 0x21 <= b <= 0x7E and b not in b',%' else '%%%02x' % b for b in name)


class Place:
    def __init__(self, segment, name, address, size, writable):
        self.segment, self.name, self.address, self.end = segment, name, address, address + size
        self.text = '%s,%s' % (spelled(segment), spelled(name))
        self.writable = writable


class Reader:
    def __init__(self, data: bytes):
        # M reads first: an image that it refuses is refused here with the same code.
        self.m = M.Reader(data)
        self.metadata = self.m.document()
        self.image, self.fixups = self.m.image, self.m.fixups
        self.commands()
        self.uses: dict[int, set] = {}
        self.queue: list[int] = []
        self.candidates: dict = {}  # (address, kind): entry
        self.tried_environments: set[int] = set()  # tried as one
        self.tries: list = []  # (control byte, target, name) of the symbolic references to try
        self.shape_forms: dict = {}  # target: the control bytes of shapes that lead to it
        self.linked = 0  # the rows of conformance descriptors: those of overlapping ones count each time
        self.misfits: set = set()  # (address, kind) of a shape or reference that does not fit
        self.pointer_slots: list[int] = []  # every slot of every chain, ascending
        self.bound: dict = {}  # slot: the symbol it resolves to, or None
        self.initializations: dict = {}  # object: (calls, references)
        self.layouts: dict = {}  # address: the calls that take a layout there

    # §2 Places, and what §3 needs of the load commands.
    def commands(self):
        data, image = self.image.data, self.image
        self.linkedit: dict = {}
        self.ordered: list[Place] = []
        self.place_starts: list[int] = []
        self.sections: list[tuple[int, int]] = []
        self.stubs: list[tuple[int, int, int]] = []
        self.code = self.names = self.captures = None
        position, segments = 32, iter(image.segments)
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == M.LC_SEGMENT_64:
                self.segment(next(segments), position, size)
            elif command in (LC_FUNCTION_STARTS, LC_DATA_IN_CODE):
                self.linkedit.setdefault(command, (position, size))
            position += size

    def segment(self, segment, position, size):
        data = self.image.data
        protection = struct.unpack_from('<I', data, position + 60)[0]
        read_only = struct.unpack_from('<I', data, position + 68)[0] & 0x10
        writable = bool(protection & 2) and not read_only
        headers = range(position + 72, position + size, 80)
        for at, (name, address, length) in zip(headers, segment.sections):
            flags, stride = struct.unpack_from('<I', data, at + 64)[0], struct.unpack_from('<I', data, at + 72)[0]
            inside = segment.address <= address and address + length <= segment.address + segment.size
            if length and inside:
                self.sections.append((address, address + length))
            text = segment.name == b'__TEXT'
            if text:
                if name == b'__text' and self.code is None:
                    self.code = (address, length)
                if flags & 0xFF == SYMBOL_STUBS:
                    self.stubs.append((address, length, stride))
            place = None
            if (name in (TEXT_PLACES if text else OTHER_PLACES) and length and inside
                    and address + length <= MASK):
                index = bisect_right(self.place_starts, address)
                if ((index == 0 or self.ordered[index - 1].end <= address)
                        and (index == len(self.ordered) or address + length <= self.place_starts[index])):
                    place = Place(segment.name, name, address, length, writable)
                    self.ordered.insert(index, place)
                    self.place_starts.insert(index, address)
            if text and name == b'__swift5_typeref' and not hasattr(self, 'seen_names'):
                self.seen_names, self.names = True, place
            if text and name == b'__swift5_capture' and not hasattr(self, 'seen_captures'):
                self.seen_captures, self.captures = True, place

    def place(self, address: int, size: int = 1):
        index = bisect_right(self.place_starts, address) - 1
        if index >= 0 and address + size <= self.ordered[index].end:
            return self.ordered[index]
        return None

    def zero(self, address: int) -> bool:
        """§2: eight bytes are zero."""
        if self.image.mapped(address, 8):
            return self.image.read(address, 8) == bytes(8)
        if any(start <= address and address + 8 <= end for start, end in self.sections):
            for segment in self.image.segments:
                if segment.address <= address and address + 8 <= segment.address + segment.size:
                    return address >= segment.address + segment.filesize
        return False

    # §3.1 Functions
    def linkedit_data(self, command):
        position, size = self.linkedit[command]
        if size < 16:
            return None
        offset, length = struct.unpack_from('<2I', self.image.data, position + 8)
        if offset + length > len(self.image.data):
            return None
        return self.image.data[offset:offset + length]

    def functions(self):
        """(declined reason or None, words, function starts, data word indexes)."""
        if self.code is None or self.code[0] % 4 or not self.image.mapped(*self.code):
            return 'noCode', (), [], set()
        address, size = self.code
        found = {command: self.linkedit_data(command) for command in self.linkedit}
        if None in found.values():
            return 'functionStarts', (), [], set()
        stream = found.get(LC_FUNCTION_STARTS, b'')
        starts, at, value = [], 0, self.image.base
        while at < len(stream):
            delta = shift = count = 0
            while True:
                if at >= len(stream) or count == 10:
                    return 'functionStarts', (), [], set()
                byte = stream[at]
                at += 1
                count += 1
                delta |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            if not delta:
                break
            value += delta
            if value > MASK:
                return 'functionStarts', (), [], set()
            if address <= value < address + size:
                if value % 4:
                    return 'functionStarts', (), [], set()
                starts.append(value)
        if not starts:
            return 'noFunctionStarts', (), [], set()
        count = size // 4
        words = struct.unpack_from('<%dI' % count, self.image.read(address, size))
        data = set()
        entries = found.get(LC_DATA_IN_CODE, b'')
        for at in range(0, len(entries) - 7, 8):
            offset, length = struct.unpack_from('<IH', entries, at)
            start = self.image.base + offset - address
            if length:
                data.update(range(max(0, start // 4), min(count, (start + length + 3) // 4)))
        return None, words, starts, data

    # §3.2 Import stubs
    def stub_symbol(self, target: int):
        for start, size, stride in self.stubs:
            if start <= target < start + size:
                if stride not in (12, 16) or (target - start) % stride or target + stride > start + size:
                    return None
                segment = self.image.segment_of(start, 1)
                if segment is None or target + stride > segment.address + segment.mapped:
                    return None
                words = struct.unpack('<%dI' % (stride // 4), self.image.read(target, stride))
                slot = self.stub_slot(words, target)
                if slot is None:
                    return None
                try:
                    kind, symbol = self.fixups.resolve(slot)
                except Declined:
                    return None
                return symbol if kind == 'import' else None
        return None

    @staticmethod
    def stub_slot(words, address):
        register = words[0] & 31
        if words[0] & 0x9F000000 != 0x90000000 or register == 31:
            return None
        page = A.decode_effect(words[0], address).value
        if len(words) == 3:
            if (words[1] & 0xFFC003FF == 0xF9400000 | register << 5 | 16 and words[2] == 0xD61F0200):
                return (page + 8 * (words[1] >> 10 & 0xFFF)) & MASK
            return None
        if (words[1] & 0xFF8003FF == 0x91000000 | register << 5 | register
                and words[2] == 0xF9400000 | register << 5 | 16 and words[3] == 0xD71F0A00 | register):
            return (page + A.decode_effect(words[1]).value) & MASK
        return None

    # §5 Records
    def reach(self, address: int, by: str, source: int, register=None):
        held = self.uses.get(address)
        if held is None:
            held = self.uses[address] = set()
            self.queue.append(address)
        held.add((by, source, register))

    def slots(self):
        """§5: every slot of every chain of the image."""
        fixups, image = self.fixups, self.image
        if fixups.failure or fixups.table is None:
            return
        blob = fixups.blob
        for segment, at in zip(image.segments, fixups.table):
            if not at or at + 22 > len(blob):
                continue
            form, pages = struct.unpack_from('<H', blob, at + 6)[0], struct.unpack_from('<H', blob, at + 20)[0]
            if at + 22 + 2 * pages > len(blob) or form not in (2, 6, 12):
                continue
            for page in range(min(pages, (segment.mapped + 0x3FFF) // 0x4000)):
                start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
                if start & 0x8000:
                    continue
                try:
                    positions = fixups._chain(segment, page, start, form)
                except Declined:
                    continue
                for position in sorted(positions):
                    self.pointer_slots.append(segment.address + position)
                    try:
                        kind, target = fixups.resolve(segment.address + position)
                    except Declined:
                        continue
                    if kind == 'local':
                        self.reach(target, 'pointer', segment.address + position)
                    elif target == STATIC_ARRAY:  # §5.10: whether or not anything reaches it
                        self.complete_array(segment.address + position)
        self.pointer_slots.sort()

    def bound_symbol(self, slot: int):
        """§4.1: the symbol that the pointer slot at an address resolves to, or None."""
        found = self.bound.get(slot, False)
        if found is False:
            try:
                kind, target = self.fixups.resolve(slot)
            except Declined:
                kind = target = None
            found = self.bound[slot] = target if kind == 'import' else None
        return found

    def name_end(self, address: int):
        """The address after the zero byte of the name at `address`, or None when it is no name."""
        names = self.names
        if names is None or not names.address <= address < names.end:
            return None
        try:
            self.m.scan(address)
        except Declined:
            return None
        image, at = self.image, address
        while at < names.end and image.mapped(at, 1):
            byte = image.read(at, 1)[0]
            if not byte:
                return at + 1 if at > address else None
            at += 5 if byte <= 0x17 else 1
        return None

    def source_end(self, address: int):
        names = self.names
        if names is None or not names.address <= address < names.end:
            return None
        at = address
        while at < names.end and self.image.mapped(at, 1):
            byte = self.image.read(at, 1)[0]
            if not byte:
                return at + 1 if at > address else None
            if not 0x21 <= byte <= 0x7E:
                return None
            at += 1
        return None

    def named_word(self, at: int):
        """(target, end) of a direct reference to a name, or None."""
        target = self.image.direct(at)
        if target is None:
            return None
        end = self.name_end(target)
        return None if end is None else (target, end)

    def length_record(self, address: int, sign: int):
        """§5.1: (name, end) of a typeNameReference (sign 1) or a selfNamedTypeCell (-1)."""
        place = self.place(address, 8)
        if place is None or address % 8 or not self.image.mapped(address, 8):
            return None
        if sign > 0 and not (place.segment == b'__TEXT' and place.name == b'__const'):
            return None
        if sign < 0 and place.segment == b'__TEXT':
            return None
        found = self.named_word(address)
        if found is None:
            return None
        length = found[1] - 1 - found[0]
        return found if self.image.u32(address + 4) == (sign * length) & 0xFFFFFFFF else None

    def cell_place(self, address: int) -> bool:
        place = self.place(address, 8)
        return (place is not None and place.segment != b'__TEXT' and not address % 8
                and self.zero(address))

    def candidate(self, address, kind, end, **more):
        found = self.candidates.get((address, kind))
        if found is None:
            found = self.candidates[address, kind] = dict(address=address, kind=kind, end=end,
                                                          provenBy=set(), references=[], **more)
            return found, True
        return found, False

    def name_reference(self, record, at, role, target, end):
        """A direct reference from a record to a name."""
        address = record['address']
        record['references'].append(self.direct_row(at - address, role, target))
        self.reach(target, 'record', address)
        self.type_name_at(target, end, address)

    def type_name_at(self, target, end, source):
        name, new = self.candidate(target, 'typeName', end)
        name['provenBy'].add(source)
        if new:
            self.type_name(name)

    def type_name(self, record):
        address = record['address']
        _, positions = self.m.scan(address)
        record['name'] = self.m.written(address)[0]
        for control, at in positions:
            found = self.m.reference(control, at, 0).record
            row = dict(offset=at - address, role='symbolic', control=control,
                       address=found.get('address'), symbol=found.get('symbol'),
                       declined=found.get('declined'))
            if found.get('form') == 'indirect':
                row['indirect'] = True
                slot = at + self.image.i32(at)
                if 0 <= slot <= MASK:
                    row['slot'] = hexadecimal(slot)
            if control in SHAPES or control == OBJC_REFERENCE:
                value = self.image.i32(at)
                # §6.2: M declines every 0x0a; here it leads to its target.
                if control == 10 and value and 0 <= at + value <= MASK and self.image.mapped(at + value, 1):
                    row.update(address=hexadecimal(at + value), declined=None, targetKind='data')
                if value and (control != OBJC_REFERENCE or found.get('declined') is None):
                    self.tries.append((control, at + value, address))
            if control == 7 and self.image.i32(at) and self.in_code(at + self.image.i32(at)):
                row.update(address=hexadecimal(at + self.image.i32(at)), declined=None, targetKind='code')
            if 'kind' in found:
                row['targetKind'] = TARGET_KINDS.get(found['kind'], 'data')
            record['references'].append(row)
            if row['address'] is not None:
                self.reach(int(row['address'], 16), 'record', address)

    def walk(self):
        """§5.2: (records that fit, where the walk stopped or None)."""
        place = self.captures
        if place is None:
            return 0, None
        start, end = place.address, place.end
        if start % 4 or not self.image.mapped(start, end - start):
            return 0, start
        position, records = start, 0
        while position < end:
            if end - position < 12:
                return records, position
            count, sources, bindings = struct.unpack('<3I', self.image.read(position, 12))
            size = 12 + 4 * count + 8 * sources
            if size > end - position:
                return records, position
            records += 1
            self.reach(position, 'section', start)
            self.descriptor(position, size, count, sources, bindings, start)
            position += size
        return records, None

    def metadata_names(self):
        """§5.3: the names that the metadata sections refer to."""
        image = self.image
        for name in ('__swift5_fieldmd', '__swift5_assocty', '__swift5_builtin'):
            at, size = image.record_sections.get(name, (0, 0))
            end = at + size
            if at % 4:
                continue
            while at < end:
                if name == '__swift5_builtin':
                    words, length = [0], 20
                    if length > end - at or not image.mapped(at, length):
                        break
                else:
                    if end - at < 16 or not image.mapped(at, end - at):
                        break
                    if name == '__swift5_fieldmd':
                        width, (stored, count) = 12, struct.unpack('<HI', image.read(at + 10, 6))
                    else:
                        width, (count, stored) = 8, struct.unpack('<2I', image.read(at + 8, 8))
                    length = 16 + width * count
                    if stored != width or length > end - at:
                        break
                    words = [0, 4] + [16 + width * i + 4 for i in range(count)]
                for word in words:
                    found = self.named_word(at + word)
                    if found is not None:
                        self.reach(found[0], 'metadata', at + word)
                        self.type_name_at(*found, at + word)
                at += length

    def placed(self):
        """§6.3: (address, kind) of what M's document places."""
        found = {(int(entry['address'], 16), kind)
                 for key, kind in (('types', 'typeDescriptor'), ('protocols', 'protocolDescriptor'),
                                   ('conformances', 'conformanceDescriptor'))
                 for entry in self.metadata[key]}
        found |= {(int(entry['witnessTable'], 16), 'witnessTable')
                  for entry in self.metadata['conformances'] if 'witnessTable' in entry}
        return sorted(found)

    def descriptor(self, address, size, count, sources, bindings, start):
        words = [(address + 12 + 4 * i, 'captureType') for i in range(count)]
        for i in range(sources):
            at = address + 12 + 4 * count + 8 * i
            words += [(at, 'sourceType'), (at + 4, 'metadataSource')]
        references = []
        for at, role in words:
            if role == 'metadataSource':
                target = self.image.direct(at)
                if target is None:
                    continue
                end = self.source_end(target)
                found = None if end is None else (target, end)
            else:
                found = self.named_word(at)
            if found is None:
                return
            references.append((at, role, found))
        record, _ = self.candidate(address, 'captureDescriptor', address + size,
                                   captures=count, sources=sources, bindings=bindings)
        record['provenBy'].add(start)
        for at, role, (target, end) in references:
            if role == 'metadataSource':
                record['references'].append(self.direct_row(at - address, role, target))
                self.reach(target, 'record', address)
                text = self.image.read(target, end - 1 - target).decode('ascii')
                found, _ = self.candidate(target, 'metadataSource', end, text=text)
                found['provenBy'].add(address)
            else:
                self.name_reference(record, at, role, target, end)

    # §5.4 Key path patterns
    def tagged_name(self, at: int):
        """(start, end) of the name that a tagged name leads to, or None."""
        value = self.image.i32(at)
        if not value & 1:
            return None
        end = self.name_end(at + value - 1)
        return None if end is None else (at + value - 1, end)

    def in_code(self, address) -> bool:
        return bool(self.code) and self.code[0] <= address < self.code[0] + self.code[1] and not address % 4

    def in_segment(self, address) -> bool:
        return any(s.address <= address < s.address + s.size for s in self.image.segments)

    def resolved(self, slot: int):
        """What a pointer slot leads to as part of a row, or None."""
        try:
            kind, target = self.fixups.resolve(slot)
        except Declined:
            return None
        if kind != 'local':
            return {'symbol': target}
        return {'address': hexadecimal(target), 'targetKind': 'code' if self.in_code(target) else 'data'}

    def indirectable(self, at: int):
        """A row for an indirectable reference that is not null, or None."""
        value = self.image.i32(at)
        if value & 1:
            slot = at + value - 1
            found = self.resolved(slot) if 0 <= slot <= MASK else None
            return found and dict(found, indirect=True, slot=hexadecimal(slot))
        target = at + value
        if not value or not self.in_segment(target):
            return None
        return {'address': hexadecimal(target), 'targetKind': 'code' if self.in_code(target) else 'data'}

    def key_path_pattern(self, address: int):
        place = self.place(address, 24)
        if (place is None or address % 8 or place.segment != b'__TEXT' or place.name != b'__const'
                or not self.image.mapped(address, 24)):
            return
        image = self.image
        header = image.u32(address + 20)
        size = header & 0xFFFFFF
        end = address + 24 + size
        if header & 0x7F000000 or size % 4 or end > place.end or not image.mapped(address, 24 + size):
            return
        rows, names, components = [], [], []
        token, environment, text = (image.direct(address + offset) for offset in (0, 4, 16))
        witnesses = []

        def code(at, role):
            target = image.direct(at)
            if target is None or not self.in_code(target):
                return False
            rows.append(dict(offset=at - address, role=role, address=hexadecimal(target), targetKind='code'))
            return True

        def name(at, role):
            found = self.tagged_name(at)
            if found is None:
                return False
            rows.append(dict(self.direct_row(at - address, role, found[0]), tag=1))
            names.append(found)
            return True

        if token is not None:
            if not self.cell_place(token):
                return
            rows.append(self.direct_row(0, 'onceToken', token))
        if environment is not None:
            if environment % 4 or self.names is None or not self.names.address <= environment < self.names.end:
                return
            rows.append(self.direct_row(4, 'genericEnvironment', environment))
        if text is not None:
            try:
                self.m.c_string(text)
            except Declined:
                return
            rows.append(self.direct_row(16, 'objcKeyPath', text))
        if not name(address + 8, 'rootType') or not name(address + 12, 'valueType'):
            return
        proof = set(names)

        def computed(at, flags):
            """The address after the body, or None."""
            how, numeric = flags & 15, flags & 0x300000
            if flags & 0x07FFF0 or how > 2 or numeric == 0x300000 or numeric and how:
                return None
            words = 2 + bool(flags & 0x400000) + 3 * bool(flags & 0x80000)
            if at + 4 * words > end:
                return None
            if not numeric:
                target = image.direct(at)
                if target is None:
                    return None
                row = dict(offset=at - address, role='identifier')
                if how == 2:
                    found = self.resolved(target) if 0 <= target <= MASK else None
                    if found is None:
                        return None
                    row.update(found, indirect=True, slot=hexadecimal(target))
                else:
                    if how == 1 and not self.in_code(target) or not self.in_segment(target):
                        return None
                    row.update(address=hexadecimal(target),
                               targetKind='code' if self.in_code(target) else 'data')
                rows.append(row)
            at += 4
            if not code(at, 'getter'):
                return None
            at += 4
            if flags & 0x400000:
                if not code(at, 'setter'):
                    return None
                at += 4
            if flags & 0x80000:
                table = image.direct(at + 4)
                if not code(at, 'argumentLayout') or not code(at + 8, 'argumentInitializer'):
                    return None
                if table is not None:
                    if not self.argument_witnesses(table):
                        return None
                    witnesses.append(table)
                    rows.append(self.direct_row(at + 4 - address, 'argumentWitnesses', table))
                at += 12
            return at

        at, external = address + 24, False
        while size:
            if at + 4 > end:
                return
            header = image.u32(at)
            kind, payload, start = header >> 24, header & 0xFFFFFF, at
            at += 4
            if external and kind not in (1, 2, 3):
                return
            external = False
            if kind in FIELDS:
                word = FIELDS[kind]
                offset = payload & 0x7FFFFF
                if offset >= 0x7FFFFD:
                    if at + 4 > end:
                        return
                    if offset == 0x7FFFFD:
                        found = self.indirectable(at)
                        if found is None:
                            return
                        rows.append(dict(found, offset=at - address, role='fieldOffset'))
                    at += 4
            elif kind == 2:
                word = 'computed'
                at = computed(at, payload)
                if at is None:
                    return
            elif kind == 4:
                if payload >= len(OPTIONALS):
                    return
                word = OPTIONALS[payload]
            elif kind == 0:
                word, external = 'external', True
                if at + 4 + 4 * payload > end:
                    return
                if image.u32(at):
                    found = self.indirectable(at)
                    if found is None:
                        return
                    if 'address' in found:
                        found['targetKind'] = 'propertyDescriptor'
                    rows.append(dict(found, offset=at - address, role='propertyDescriptor'))
                if not all(name(at + 4 + 4 * i, 'externalArgument') for i in range(payload)):
                    return
                at += 4 + 4 * payload
            else:
                return
            components.append({'offset': start - address, 'kind': word, 'header': hexadecimal(header)})
            if external:
                continue
            if at == end:
                break
            if at + 4 > end or not name(at, 'componentType'):
                return
            at += 4

        record, _ = self.candidate(address, 'keyPathPattern', end)
        if components:
            record['components'] = components
        record['provenBy'].update(start for start, _ in proof)
        record['references'].extend(rows)
        for row in rows:
            if 'address' in row:
                self.reach(int(row['address'], 16), 'record', address)
        for start, stop in names:
            self.type_name_at(start, stop, address)
        if token is not None:
            self.candidate(token, 'keyPathOnceToken', token + 8)[0]['provenBy'].add(address)
        for table in witnesses:
            found, new = self.candidate(table, 'keyPathArgumentWitnesses', table + 32)
            found['provenBy'].add(address)
            if new:
                found['references'].extend(self.argument_witnesses(table))
                self.follow(found)
        if environment is not None:
            self.generic_environment(environment, address)

    def follow(self, record):
        for row in record['references']:
            if 'address' in row:
                self.reach(int(row['address'], 16), 'record', record['address'])

    def direct_row(self, offset, role, target):
        return dict(offset=offset, role=role, address=hexadecimal(target),
                    targetKind='code' if self.in_code(target) else 'data')

    def pointer_row(self, slot, offset, role, found):
        return dict(found, offset=offset, role=role, width=8, form='bind' if 'symbol' in found else 'absolute')

    def argument_witnesses(self, address: int):
        """The rows of a keyPathArgumentWitnesses, or None."""
        place = self.place(address, 32)
        if place is None or address % 8 or place.segment == b'__TEXT' or not self.image.mapped(address, 32):
            return None
        rows = []
        for index, role in enumerate(WITNESS_ROLES):
            slot = address + 8 * index
            if not index and self.zero(slot):
                continue
            found = self.resolved(slot)
            if found is None or 'address' in found and found['targetKind'] != 'code':
                return None
            rows.append(self.pointer_row(slot, 8 * index, role, dict(found, targetKind='code')))
        return rows

    # §5.5
    def generic_environment(self, address: int, source: int):
        found = self.candidates.get((address, 'genericEnvironment'))
        if found is not None:
            found['provenBy'].add(source)
        elif address not in self.tried_environments:
            self.tried_environments.add(address)
            self.read_environment(address, source)

    def read_environment(self, address: int, source: int):
        image, names = self.image, self.names

        def holds(size):
            return address + size <= names.end and image.mapped(address, size)

        if not holds(4):
            return
        flags = image.u32(address)
        levels, count = flags & 0xFFF, flags >> 12 & 0xFFFF
        if flags >> 28 or not levels or not holds(4 + 2 * levels):
            return
        counts = struct.unpack('<%dH' % levels, image.read(address + 4, 2 * levels))
        parameters = counts[-1]
        last = 4 + 2 * levels + parameters
        first = M.align4(last)
        size = first + 12 * count
        if list(counts) != sorted(counts) or not holds(size) or any(image.read(address + last, first - last)):
            return
        rows, found = [], []
        last = -1  # the highest parameter of a requirement of kind 5
        read, at = 0, address + first

        def requirement():
            """§5.5: whether the 12 bytes at `at` fit as a requirement; adds its rows."""
            nonlocal last
            flags = image.u32(at)
            kind = flags & 31
            if flags & ~0x1BF or kind not in M.REQUIREMENT_KINDS or kind == 3:
                return False
            added = []
            for word, role in ((at + 4, 'requirementSubject'), (at + 8, 'requirementType')):
                if role == 'requirementType' and kind not in (1, 2, 4):
                    continue
                target = self.named_word(word)
                if target is None:
                    return False
                added.append(self.direct_row(word - address, role, target[0]))
                found.append(target)
            if not kind:
                protocol = None if image.u32(at + 8) & 2 else self.indirectable(at + 8)
                if protocol is None:
                    return False
                if 'address' in protocol:
                    protocol['targetKind'] = 'protocolDescriptor'
                added.append(dict(protocol, offset=at + 8 - address, role='requirementProtocol'))
            if kind == 5 and image.u16(at + 8) != 0xFFFF:
                last = max(last, image.u16(at + 8))
            rows.extend(added)
            return True

        while read < count:
            if not requirement():
                return
            read, at = read + 1, at + 12
        while holds(at + 12 - address):
            flags, _, index, suppressed = struct.unpack('<2I2H', image.read(at, 12))
            if (flags not in (5, 0x25) or not last < index < parameters or not 1 <= suppressed <= 3
                    or not requirement()):
                break
            read, at = read + 1, at + 12
        size = at - address
        record, _ = self.candidate(address, 'genericEnvironment', address + size, parameters=parameters,
                                   requirements=read)
        record['provenBy'].add(source)
        record['references'].extend(rows)
        self.follow(record)
        for target, end in found:
            self.type_name_at(target, end, address)

    # §5.6
    def box(self, address: int):
        place = self.place(address, 40)
        if place is None or address % 8 or place.segment == b'__TEXT' or not self.image.mapped(address, 40):
            return
        _, witnesses, kind, first, rest, _ = struct.unpack('<3Q2IQ', self.image.read(address, 40))
        if witnesses or kind != 0x400 or rest or 0 < first < 16:
            return
        destructor = self.resolved(address)
        if destructor is None or destructor.get('targetKind') != 'code':
            return
        rows = [self.pointer_row(address, 0, 'destructor', destructor)]
        if self.zero(address + 32):
            proof = self.allocated.get(address + 16)
            if not proof:
                return
        else:
            found = self.resolved(address + 32)
            if found is None or 'address' not in found:
                return
            descriptor = int(found['address'], 16)
            if (descriptor, 'captureDescriptor') not in self.candidates:
                return
            rows.append(self.pointer_row(address + 32, 32, 'captureDescriptor', found))
            proof = {descriptor}
        record, new = self.candidate(address, 'boxMetadata', address + 40, addressPoint=address + 16,
                                     firstCapture=first)
        if new:
            record['provenBy'].update(proof)
            record['references'].extend(rows)
            self.follow(record)

    # §5.7
    def plain_name(self, at: int):
        """(target, end) of a direct reference to a name without symbolic references, or None."""
        found = self.named_word(at)
        if found is None or self.m.scan(found[0])[1]:
            return None
        return found

    def constant(self, address: int, size: int) -> bool:
        place = self.place(address, size)
        return (place is not None and place.segment == b'__TEXT' and place.name == b'__const'
                and not address % 4 and self.image.mapped(address, size))

    def shape_protocol(self, at: int, objc: bool):
        """The row of the protocol of a shape's requirement, or None."""
        value = self.image.i32(at)
        if bool(value & 2) != objc:
            return None
        offset = value & ~3
        if not offset:
            return None
        if value & 1:
            slot = at + offset
            found = self.resolved(slot) if 0 <= slot <= MASK else None
            if found is None:
                return None
            row = dict(found, indirect=True, slot=hexadecimal(slot))
        else:
            target = at + offset
            if not self.in_segment(target):
                return None
            row = {'address': hexadecimal(target)}
        if 'address' in row:
            row['targetKind'] = 'data' if objc else 'protocolDescriptor'
        if objc:
            row['tag'] = 2
        return row

    def existential_shape(self, control: int, address: int, source: int):
        kind = SHAPES[control]
        found = self.candidates.get((address, kind))
        if found is not None:
            found['provenBy'].add(source)
            return
        if (address, kind) in self.misfits:
            return
        read = self.shape(address, 4 if control == 11 else 0)
        if read is None:
            self.misfits.add((address, kind))
            return
        size, more, rows, names, cache = read
        record, _ = self.candidate(address, kind, address + size, **more)
        record['provenBy'].add(source)
        record['references'].extend(rows)
        self.follow(record)
        if cache is not None:
            self.candidate(cache, 'existentialShapeCache', cache + 8)[0]['provenBy'].add(address)
        for target, end in names:
            self.type_name_at(target, end, address)

    def shape(self, address: int, b: int):
        """(size, keys, rows, names, cache) of the shape at an address, or None."""
        image = self.image
        if not self.constant(address, b + 16):
            return None
        rows, names = [], []

        def name(at, role, found):
            if found is None:
                return False
            rows.append(self.direct_row(at - address, role, found[0]))
            names.append(found)
            return True

        cache = None
        if b:
            cache = image.direct(address)
            if cache is None or not self.cell_place(cache):
                return None
            rows.append(self.direct_row(0, 'uniqueCache', cache))
        flags = image.u32(address + b)
        special = flags & 0xFF
        general, expressed = bool(flags & 0x100), bool(flags & 0x200)
        if (special > 2 or flags & ~0x1BFF or expressed != (special == 2)
                or flags & 0x1000 and not general):
            return None
        if not name(address + b + 4, 'existentialType', self.plain_name(address + b + 4)):
            return None
        head = b + 16 + 8 * general
        fixed = head + 4 * expressed
        if not self.constant(address, fixed):
            return None
        headers = [struct.unpack('<4H', image.read(address + b + 8 + 8 * i, 8)) for i in range(1 + general)]
        if any(header[3] for header in headers):
            return None
        p = headers[0][0]
        g = headers[1][0] if general else 0
        if p != g + 1 or general and not g:
            return None
        if expressed:
            found = self.plain_name(address + head)
            if found is None:
                return None
            text = image.read(found[0], found[1] - 1 - found[0])
            if len(text) < 2 or text != b'x' + b'm' * (len(text) - 1):
                return None
            name(address + head, 'typeExpression', found)
        own = 0 if flags & 0x800 else p
        outer = 0 if flags & 0x1000 or not general else g
        first = M.align4(fixed + own + outer)
        count = sum(header[1] for header in headers)
        size = first + 12 * count
        if not self.constant(address, size):
            return None
        descriptors = image.read(address + fixed, own + outer)
        if any(d not in (0, 0x80) for d in descriptors) or any(image.read(address + fixed + own + outer,
                                                                          first - fixed - own - outer)):
            return None
        counted = (p if flags & 0x800 else descriptors[:own].count(0x80),
                   g if flags & 0x1000 else descriptors[own:].count(0x80))
        at = address + first
        for index, (parameters, requirements, keys, _) in enumerate(headers):
            witnessed = 0
            for _ in range(requirements):
                word = image.u32(at)
                if word not in (0x80, 0, 1, 2, 5, 0x1F):
                    return None
                if not name(at + 4, 'requirementSubject', self.named_word(at + 4)):
                    return None
                if word in (0x80, 0):
                    row = self.shape_protocol(at + 8, not word)
                    if row is None:
                        return None
                    rows.append(dict(row, offset=at + 8 - address, role='requirementProtocol'))
                    witnessed += word == 0x80
                elif word in (1, 2):
                    if not name(at + 8, 'requirementType', self.named_word(at + 8)):
                        return None
                elif word == 5:
                    which, suppressed = image.u16(at + 8), image.u16(at + 10)
                    if not (which == 0xFFFF and suppressed in (0xFFFE, 0xFFFD)
                            or which < parameters and 1 <= suppressed <= 3):
                        return None
                elif image.u32(at + 8):
                    return None
                at += 12
            if keys != counted[index] + witnessed:
                return None
        signatures = [dict(parameters=h[0], requirements=h[1], keyArguments=h[2]) for h in headers]
        return size, dict(flags=hexadecimal(flags), signatures=signatures), rows, names, cache

    # §5.8
    def objc_protocol_reference(self, address: int, source: int):
        found = self.candidates.get((address, 'objcProtocolReference'))
        if found is not None:
            found['provenBy'].add(source)
            return
        if not self.constant(address, 8):
            return
        slot, name = self.image.direct(address), self.plain_name(address + 4)
        if slot is None or name is None or not 0 <= slot <= MASK or slot % 8 or self.resolved(slot) is None:
            return
        record, _ = self.candidate(address, 'objcProtocolReference', address + 8)
        record['provenBy'].add(source)
        record['references'].append(self.direct_row(0, 'protocolSlot', slot))
        self.reach(slot, 'record', address)
        self.name_reference(record, address + 4, 'protocolName', *name)

    # §5.9
    def conformances(self):
        at, size = self.image.record_sections.get('__swift5_proto', (0, 0))
        listed = {int(entry['address'], 16): entry for entry in self.metadata['conformances']}
        if at % 4 or not listed:
            return
        for word in range(at, at + size // 4 * 4, 4):
            # A later word for the same descriptor is a duplicate: M reads no conformance there.
            entry = listed.pop(self.image.direct(word), None)
            if entry is not None:
                address = int(entry['address'], 16)
                self.reach(address, 'metadata', word)
                self.conformance(address, entry, word)

    def conformance(self, address: int, entry, source: int):
        kind = 'conformanceDescriptor'
        if (address, kind) in self.candidates:
            self.candidates[address, kind]['provenBy'].add(source)
            return
        read = None if entry.get('unrecognizedFlags') else self.conformance_parts(address)
        if read is None:
            return
        size, more, rows, names = read
        self.linked += len(rows)
        if self.linked > M.ITEM_LIMIT:
            raise Refusal('workLimit')
        record, _ = self.candidate(address, kind, address + size, traits=entry.get('traits', []), **more)
        record['provenBy'].add(source)
        record['references'].extend(rows)
        self.follow(record)
        for target, end in names:
            self.type_name_at(target, end, address)

    def conformance_parts(self, address: int):
        """(size, keys, rows, names) of the descriptor at an address, or None."""
        image = self.image
        if not self.constant(address, 16):
            return None
        rows, names, more = [], [], {}
        flags = image.u32(address + 12)
        at = address

        def add(role, row, target_kind=None):
            if row is None:
                return False
            row = dict(row, offset=at - address, role=role)
            if target_kind and 'address' in row:
                row['targetKind'] = target_kind
            rows.append(row)
            return True

        def direct(clear=0):
            value = image.i32(at) & ~clear
            target = at + value
            if not value or not self.in_segment(target):
                return None
            return {'address': hexadecimal(target), 'targetKind': 'code' if self.in_code(target) else 'data'}

        def name(role):
            found = self.named_word(at)
            if found is None:
                return False
            names.append(found)
            return add(role, direct())

        def requirement():
            nonlocal at
            word = image.u32(at)
            kind = word & 0x1F
            if word & ~(0xBF if not kind else 0x13F) or kind not in (0, 1, 2, 4, 5, 31):
                return False
            at += 4
            if not name('requirementSubject'):
                return False
            at += 4
            if not kind:
                fits = add('requirementProtocol', self.shape_protocol(at, not word & 0x80))
            elif kind == 5:
                which, suppressed = image.u16(at), image.u16(at + 2)
                fits = suppressed in ((0xFFFE, 0xFFFD) if which == 0xFFFF else (1, 2, 3))
            elif kind == 31:
                fits = not image.u32(at)
            else:
                fits = name('requirementType')
            at += 4
            return fits

        if not add('protocol', self.indirectable(at), 'protocolDescriptor'):
            return None
        at += 4
        form = flags >> 3 & 7
        # A conformance of a protocol belongs to an extension.
        described = 'contextDescriptor' if flags & 0x40000 else 'typeDescriptor'
        if form == 1:
            slot = image.direct(at)
            found = self.resolved(slot) if slot is not None and 0 <= slot <= MASK else None
            if not add('conformingType', found and dict(found, indirect=True, slot=hexadecimal(slot)), described):
                return None
        elif form in (0, 2):
            if form:
                try:
                    if not self.m.c_string(image.direct(at) or 0):
                        return None
                except Declined:
                    return None
            if not add('conformingType', direct(), None if form else described):
                return None
        else:
            return None
        at += 4
        generic = bool(flags & 0x20000)
        if not add('witnessTable', direct(), 'witnessTable') and (image.u32(at) or not generic):
            return None
        at += 8
        conditions, packs = flags >> 8 & 0xFF, flags >> 24
        size = 16 + 4 * bool(flags & 0x40) + 12 * conditions + 8 * packs
        if not self.constant(address, size):
            return None
        if flags & 0x40:
            if not add('retroactiveContext', self.indirectable(at), 'contextDescriptor'):
                return None
            at += 4
        for _ in range(conditions):
            if not requirement():
                return None
        for _ in range(packs):
            if image.u16(at) > 1 or image.u16(at + 6):
                return None
            at += 8
        if flags & 0x10000:
            if not self.constant(address, size + 4):
                return None
            count = image.u32(at)
            size += 4 + 8 * count
            if not count or not self.constant(address, size):
                return None
            more['witnesses'] = count
            at += 4
            for _ in range(count):
                self.m.work(PAIR_WORK)
                if not add('witnessRequirement', self.indirectable(at), 'protocolRequirement'):
                    return None
                at += 4
                tagged = image.u32(at) & 1
                row = direct(1)
                if not add('witness', row and (dict(row, tag=1) if tagged else row)):
                    return None
                if tagged:
                    target = int(row['address'], 16)
                    end = self.name_end(target)
                    if end is not None:
                        names.append((target, end))
                at += 4
        size += 12 * generic + 8 * bool(flags & 0x80000)
        if not self.constant(address, size):
            return None
        if generic:
            private = image.u16(at + 2)
            if not private & 1:
                return None
            more['instantiation'] = {'words': image.u16(at), 'privateWords': private >> 1}
            at += 4
            row = direct()
            if image.u32(at) and (row is None or row['targetKind'] != 'code' or not add('instantiator', row)):
                return None
            at += 4
            if image.u32(at) and not add('privateData', direct()):
                return None
            at += 4
        if flags & 0x80000:
            if not name('globalActor'):
                return None
            at += 4
            if not add('globalActorConformance', self.indirectable(at), 'conformanceDescriptor'):
                return None
        if conditions:
            more['requirements'] = conditions
        if packs:
            more['packs'] = packs
        return size, more, rows, names

    # §5.10 Static arrays and objects
    def array_count(self, address: int):
        """The count at an address, when the word after it agrees; or None."""
        count, capacity = struct.unpack('<2Q', self.image.read(address, 16))
        return count if count >= 1 and capacity in (2 * count, 2 * count + 1) else None

    def writable_record(self, address: int, size: int) -> bool:
        place = self.place(address, size)
        return (place is not None and place.segment != b'__TEXT' and not address % 8
                and self.image.mapped(address, size))

    def complete_array(self, address: int):
        if not self.writable_record(address, 32) or self.bound_symbol(address + 8) != IMMORTAL:
            return
        count = self.array_count(address + 16)
        if count is None:
            return
        record, _ = self.candidate(address, 'staticArrayHeader', address + 32, count=count)
        record['provenBy'].update((address, address + 8))
        record['references'].extend(
            self.pointer_row(address + 8 * i, 8 * i, role, {'symbol': symbol})
            for i, (role, symbol) in enumerate((('metadata', STATIC_ARRAY), ('referenceCount', IMMORTAL))))

    def element_type(self, reference: int):
        """T when the name of a typeNameReference is _ContiguousArrayStorage<T>, or None. A T that is the
        descriptor of a type of the standard library is written as that type is."""
        found = self.length_record(reference, 1)
        if found is None:
            return None
        name, end = found
        text = self.image.read(name, end - 1 - name)
        if text.startswith(ARRAY_CLASS):
            rest = text[len(ARRAY_CLASS):]
        elif len(text) >= 5 and text[0] == 2 and self.bound_symbol(name + 1 + self.image.i32(name + 1)) == \
                ARRAY_CLASS_SYMBOL:
            rest = text[5:]
        else:
            return None
        if len(rest) < 3 or rest[:1] != b'y' or rest[-1:] != b'G':
            return None
        element = rest[1:-1]
        if len(element) == 5 and element[0] == 2:
            at = end - 1 - 5  # the offset of the reference, before `G` and the zero byte
            symbol = self.bound_symbol(at + self.image.i32(at)) or ''
            if symbol.startswith('$ss') and symbol.endswith('Mn'):
                return symbol[2:-2].encode()
        return element

    def static_object(self, address: int, calls, references):
        """The object at `address`, which `calls` initialize with the types of `references`."""
        start = address - 8
        if not self.writable_record(start, 24) or self.image.read(start, 24) != bytes(24):
            return
        reference = next(iter(references)) if len(references) == 1 else None
        element = None if reference is None else self.element_type(reference)
        if element is None:
            record, _ = self.candidate(start, 'staticObjectHeader', start + 24, addressPoint=address)
            record['provenBy'].update(calls)
            return
        if not self.writable_record(start, 40):
            return
        count = self.array_count(address + 16)
        if count is None:
            return
        stride = STRIDES.get(element)
        if stride is None:
            record, _ = self.candidate(start, 'staticArrayHeader', address + 32, addressPoint=address, count=count)
        else:
            end = address + 32 + count * stride
            if not self.writable_record(start, end - start):
                return
            record, _ = self.candidate(start, 'staticArray', end, addressPoint=address, count=count,
                                       stride=stride, element=element.decode('ascii'))
            first = bisect_left(self.pointer_slots, address + 32)
            for slot in self.pointer_slots[first:bisect_left(self.pointer_slots, end)]:
                try:
                    kind, target = self.fixups.resolve(slot)
                except Declined as error:
                    found = {'declined': error.reason}
                else:
                    found = self.resolved(slot) if kind == 'local' else {'symbol': target}
                record['references'].append(self.pointer_row(slot, slot - start, 'element', found))
            self.follow(record)
        record['provenBy'].update(calls)
        record['provenBy'].add(reference)

    # §5.11
    def type_layout(self, address: int, calls):
        if address % 8 or not self.constant(address, 24):
            return
        size, stride, flags, inhabitants = struct.unpack('<2Q2I', self.image.read(address, 24))
        mask = flags & 0xFF
        if (size >> 63 or mask & (mask + 1) or stride != max(1, (size + mask) & ~mask)
                or flags & ~0x03BB00FF or flags & 0x00120000 == 0x00100000 or inhabitants > 0x7FFFFFFF):
            return
        record, _ = self.candidate(address, 'typeLayout', address + 24, size=size, stride=stride,
                                   flags=hexadecimal(flags), extraInhabitants=inhabitants)
        record['provenBy'].update(calls)

    def recognize(self, lookups_of):
        """The records that are tried at each reached address."""
        while self.queue or self.tries:
            if self.tries:
                control, target, source = self.tries.pop()
                if control == OBJC_REFERENCE:
                    self.objc_protocol_reference(target, source)
                else:
                    self.shape_forms.setdefault(target, set()).add(control)
                    self.existential_shape(control, target, source)
                continue
            address = self.queue.pop()
            if self.place(address) is None:
                continue
            if address in self.initializations:
                self.static_object(address, *self.initializations[address])
            if address in self.layouts:
                self.type_layout(address, self.layouts[address])
            self.key_path_pattern(address)
            self.box(address)
            self.box(address - 16)
            for kind, sign in (('typeNameReference', 1), ('selfNamedTypeCell', -1)):
                found = self.length_record(address, sign)
                if found:
                    record, _ = self.candidate(address, kind, address + 8)
                    record['provenBy'].add(found[0])
                    self.name_reference(record, address, 'name', *found)
            looked = lookups_of.get(address)
            if looked and len(looked) == 1 and self.cell_place(address):
                reference = next(iter(looked))
                if self.length_record(reference, 1):
                    record, _ = self.candidate(address, 'typeNameCell', address + 8, lookup=reference)
                    record['provenBy'].update(looked[reference])
                    record['provenBy'].add(reference)

    def proven(self):
        """§5.12: (the proven records by address, addresses of those dropped)."""
        ordered = sorted(self.candidates.values(), key=lambda r: (r['address'], r['end']))
        kept, dropped = {}, set()
        cluster, limit = [], 0

        def close():
            if len(cluster) == 1:
                kept[cluster[0]['address']] = cluster[0]
            else:
                dropped.update(r['address'] for r in cluster)

        for record in ordered:
            if cluster and record['address'] >= limit:
                close()
                cluster = []
            cluster.append(record)
            limit = max(limit, record['end']) if len(cluster) > 1 else record['end']
        if cluster:
            close()
        # §5.7: an address that both forms of a shape lead to is two kinds.
        for address, controls in self.shape_forms.items():
            if len(controls) > 1 and kept.get(address, {}).get('kind') in SHAPES.values():
                del kept[address]
                dropped.add(address)
        # A cell needs its reference to be proven.
        for address, record in list(kept.items()):
            if record['kind'] == 'typeNameCell' and kept.get(record['lookup'], {}).get('kind') != 'typeNameReference':
                del kept[address]
        return kept, dropped

    # §6, §7 Document
    def document(self) -> dict:
        declined, words, starts, data = self.functions()
        flow = Flow(self.code[0] if self.code else 0, words, starts, data, self.stub_symbol, self.bound_symbol)
        used, roles, lookups, self.allocated = flow.facts()
        self.initializations, self.layouts = flow.initializations, flow.layouts
        if declined:
            code = {'declined': declined}
        else:
            first = flow.starts[0]
            code = {'functions': len(starts), 'words': len(words) - first,
                    'data': sum(1 for index in data if index >= first), 'refused': flow.refused,
                    'lookupFunctions': len(roles)}
        for address, by, source, register in used:
            self.reach(address, by, source, register)
        lookups_of: dict = {}
        for (cell, reference), places in lookups.items():
            lookups_of.setdefault(cell, {})[reference] = places
        self.slots()
        captured, stopped = self.walk()
        self.metadata_names()
        self.conformances()
        self.recognize(lookups_of)
        kept, dropped = self.proven()

        uses_of: dict[int, list] = {}
        elsewhere = {'code': 0, 'other': 0}
        kept_starts = sorted(kept)
        for address, held in self.uses.items():
            if self.place(address) is None:
                inside = self.code and self.code[0] <= address < self.code[0] + self.code[1]
                elsewhere['code' if inside else 'other'] += 1
                continue
            index = bisect_right(kept_starts, address) - 1
            start = address
            if index >= 0 and address < kept[kept_starts[index]]['end']:
                start = kept_starts[index]
            uses_of.setdefault(start, []).extend((address - start, by, source, register)
                                                 for by, source, register in held)

        records, references = [], []
        counts = {'proven': {}, 'unknown': {}}
        for address in sorted(set(uses_of) | set(kept)):
            place, found = self.place(address), kept.get(address)
            uses = [compact({'by': by, 'from': hexadecimal(source), 'register': register,
                             'offset': offset or None}, ('register',) if register is not None else ())
                    for offset, by, source, register in
                    sorted(uses_of.get(address, ()), key=lambda u: (u[0], u[1], u[2], -1 if u[3] is None else u[3]))]
            entry = {'address': hexadecimal(address), 'section': place.text, 'uses': uses}
            if place.writable:
                entry['writable'] = True
            if found is None:
                looked = lookups_of.get(address)
                if address in dropped:
                    reason = 'overlap'
                elif looked and not self.cell_place(address):
                    reason = 'cellNotZero'
                elif looked and len(looked) > 1:
                    reason = 'lookupsDisagree'
                elif looked and kept.get(next(iter(looked)), {}).get('kind') != 'typeNameReference':
                    reason = 'lookupReference'
                else:
                    reason = 'notRecognized'
                entry.update(state='unknown', reason=reason)
                counts['unknown'][reason] = counts['unknown'].get(reason, 0) + 1
            else:
                kind = found['kind']
                entry.update(state='proven', kind=kind, end=hexadecimal(found['end']),
                             provenBy=[hexadecimal(a) for a in sorted(found['provenBy'])])
                if 'lookup' in found:
                    entry['lookup'] = hexadecimal(found['lookup'])
                if 'addressPoint' in found:
                    entry['addressPoint'] = hexadecimal(found['addressPoint'])
                for key in ('captures', 'sources', 'bindings', 'firstCapture', 'components', 'flags',
                            'signatures', 'parameters', 'requirements', 'traits', 'packs', 'witnesses',
                            'instantiation', 'count', 'stride', 'element', 'size', 'extraInhabitants', 'name',
                            'text'):
                    if key in found:
                        entry[key] = found[key]
                counts['proven'][kind] = counts['proven'].get(kind, 0) + 1
                for row in sorted(found['references'], key=lambda r: r['offset']):
                    row = dict({'width': 4, 'form': 'relative'}, record=hexadecimal(address), **row)
                    if row['role'] == 'symbolic' and row.get('address') is not None:
                        target = kept.get(int(row['address'], 16), {}).get('kind')
                        if target in NAMED_TARGETS:
                            row['targetKind'] = target
                    references.append(compact(row, ('record', 'offset', 'width', 'form', 'role', 'control')))
            records.append(compact(entry, tuple(key for key in entry if key != 'traits')))

        unclaimed, unclaimed_bytes = [], 0
        index = 0
        for place in self.ordered:
            position = place.address
            while index < len(kept_starts) and kept_starts[index] < place.end:
                record = kept[kept_starts[index]]
                if record['address'] > position:
                    unclaimed.append((position, record['address'], place))
                position = max(position, record['end'])
                index += 1
            if position < place.end:
                unclaimed.append((position, place.end, place))
        ranges, placed = [], self.placed()
        for start, end, place in unclaimed:
            unclaimed_bytes += end - start
            ranges.append(compact({'address': hexadecimal(start), 'end': hexadecimal(end),
                                   'section': place.text, 'writable': place.writable,
                                   'metadata': [{'address': hexadecimal(address), 'kind': kind}
                                                for address, kind in placed[bisect_left(placed, (start, '')):
                                                                            bisect_left(placed, (end, ''))]]},
                                  ('address', 'end', 'section')))

        captures = {'records': captured,
                    'proven': sum(1 for r in kept.values() if r['kind'] == 'captureDescriptor')}
        if stopped is not None:
            captures['stopped'] = hexadecimal(stopped)
        counts.update(references=len(references), unclaimed=len(ranges), unclaimedBytes=unclaimed_bytes)
        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL, 'flowModel': FLOW_MODEL,
                    'metadataModel': self.metadata['model'], 'pointerModel': self.metadata['pointerModel'],
                    'image': self.metadata['image'], 'code': code, 'captures': captures,
                    'elsewhere': elsewhere, 'counts': counts, 'records': records,
                    'references': references, 'unclaimed': ranges}
        if flow.imported:  # §6.4
            document['importedLayouts'] = [
                {'from': hexadecimal(source), 'register': register, 'slot': hexadecimal(slot), 'symbol': symbol,
                 'offset': WITNESS_TABLE_LAYOUT}
                for source, register, slot, symbol in sorted(flow.imported)]
        limits(document)
        return document


def limits(document) -> None:
    """M §3.1, where an item is an element of any list in the document."""
    items = strings = 0
    stack = [document]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            strings += M.utf8_length(value)
        elif isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            items += len(value)
            stack.extend(value)
        if items > M.ITEM_LIMIT or strings > M.STRING_LIMIT:
            raise Refusal('documentLimit')


def read_static_data(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Reader(bytes(data)).document()


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def lines(document: dict) -> bytes:
    """§7: the document as JSON lines."""
    tables = (('records', 'record'), ('references', 'reference'), ('unclaimed', 'range'),
              ('importedLayouts', 'importedLayout'))
    listed = {key for key, _ in tables}
    head = {key: value for key, value in document.items() if key not in listed}
    uuid = document['image'].get('uuid')
    named = {} if uuid is None else {'image': uuid}
    out = [canonical(dict(head, table='image'))]
    for key, table in tables:
        out += [canonical(dict(element, table=table, **named)) for element in document.get(key, ())]
    return b''.join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift static data of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--lines', action='store_true', help='write JSON lines')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            # A universal file may be larger than the limit of one slice; read a bounded amount.
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        document = read_static_data(M.select_slice(data, options.arch))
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
