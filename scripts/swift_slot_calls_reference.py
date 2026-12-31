#!/usr/bin/env python3
"""Reference reader for the slot calls of one ARM64 Mach-O Swift image.

This is the check on the native reader. It follows
docs/swift/SWIFT_SLOT_CALLS_CONTRACT.md, and the parts below name its
sections, in order. "S" is the slot contract, read by
swift_dispatch_slots_reference.py; "D" is the static data contract, whose
functions, stubs and flow swift_static_data_reference.py reads. Inspected
bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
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


_HERE = Path(__file__).resolve().parent
S = _load('swift_dispatch_slots_reference', _HERE / 'swift_dispatch_slots_reference.py')
D = _load('swift_static_data_reference', _HERE / 'swift_static_data_reference.py')
M, F, A = S.M, S.F, D.A
# D is this module's own instance: it must raise and catch the errors of the reader of S.
D.M, D.Refusal, D.Declined = M, M.Refusal, M.Declined

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal
MASK = D.MASK

KIND = 'airs.swift-slot-calls'
MODEL = 'swift-slot-calls-v5'
FLOW_MODEL = 'swift-slot-flow-v5'

# What §3 adds to D's instruction kinds.
ZERO, MOVK, SXTW, SUM, SUM_SIGNED, AND, PAC = range(100, 107)
ROUND, BLOCK = 107, 108  # AND #~15; SUB or SUBS with a register
BELOW = -(1 << 62)  # `low` below every slot
STACK_PROBES = ('__chkstk_darwin', '___chkstk_darwin')
# Runtime functions that take type metadata, and the registers in which they take it.
METADATA_ARGUMENTS = {
    'swift_getTupleTypeMetadata2': (1, 2), 'swift_getFunctionTypeMetadata1': (1, 2),
    'swift_getTupleTypeMetadata3': (1, 2, 3), 'swift_allocBox': (0,), 'swift_checkMetadataState': (1,),
    'swift_getDynamicType': (1,), 'swift_getEnumTagSinglePayloadGeneric': (2,),
    'swift_storeEnumTagSinglePayloadGeneric': (3,), '$sSaMa': (1,), '$sSqMa': (1,),
    '$ss23_ContiguousArrayStorageCMa': (1,), '$ss6ResultOMa': (1, 2), 'swift_getMetatypeMetadata': (0,),
    'swift_conformsToProtocol': (0,), 'swift_conformsToProtocol2': (0,), 'swift_getWitnessTable': (1,),
    'swift_getAssociatedTypeWitness': (2,), 'swift_getAssociatedConformanceWitness': (1, 2),
    'swift_dynamicCast': (2, 3)}
# arm64e: the discriminators of the function slots of a value witness table.
ROLE_DISCRIMINATORS = {0: 0xDA4A, 8: 0x04F8, 16: 0xE3BA, 24: 0x8751, 32: 0x48D8, 40: 0xEFDA, 48: 0x60F0,
                       56: 0xA0D1, 88: 0xA3B5, 96: 0x041D, 104: 0xB2E4}

METHOD_ROLES = frozenset(S.FUNCTION_REQUIREMENTS)
VALUE_ROLES = {offset: name for offset, name in S.OPERATIONS + S.ENUM_OPERATIONS}
ISA_MASK = 'swift_isaMask'
ALLOCATE = ('swift_allocObject', 'swift_initStackObject')
METADATA_OF_NONE = (
    'swift_getObjectType', 'swift_getAssociatedTypeWitness', 'swift_getTupleTypeMetadata',
    'swift_getTupleTypeMetadata2', 'swift_getTupleTypeMetadata3', 'swift_getFunctionTypeMetadata',
    'swift_getFunctionTypeMetadata0', 'swift_getFunctionTypeMetadata1', 'swift_getFunctionTypeMetadata2',
    'swift_getFunctionTypeMetadata3', 'swift_getMetatypeMetadata', 'swift_getExistentialMetatypeMetadata',
    'swift_getExistentialTypeMetadata', 'swift_getGenericMetadata', 'swift_getSingletonMetadata',
    'swift_checkMetadataState', 'swift_getDynamicType', 'swift_getForeignTypeMetadata',
    'swift_getTypeByMangledNameInContext', 'swift_getTypeByMangledNameInContext2',
    'swift_getTypeByMangledNameInContextInMetadataState2')
# §3, the mangled name helper: its words, None for the BL, and whom that calls.
NAME_HELPER = (0xA9BE4FF4, 0xA9017BFD, 0x910043FD, 0xAA0003F3, 0xF9400000, 0x92400008, 0xF100001F,
               0xFA401900, 0x54000120, 0xF9400029, 0x9360FD28, 0x8B29C020, 0xAA0803E1, 0xD2800002,
               0xD2800003, None, 0xF9000260, 0xA9417BFD, 0xA8C24FF4, 0xD65F03C0)
NAME_LOOKUPS = ('swift_getTypeByMangledNameInContext', 'swift_getTypeByMangledNameInContext2')
WITNESS_LOOKUPS = ('swift_getWitnessTable', 'swift_getAssociatedConformanceWitness')
ISA_DIVERSITY, VALUE_DIVERSITY = 0x6AE1, 0x2E3F
ARGUMENTS = (0, 1, 2, 3, 4, 5, 6, 7, 20, 22)
MAX_STEPS = 8
PASSED_REGISTERS = (0, 1, 2, 3, 4, 5, 6, 7, 20)
PASSED_LIMIT = 64
PASSED_BASES = ('passedObject', 'passedType', 'passedTable')
NOTHING = ('nothing',)  # §5.2 "nothing known"; None is "no answer yet"
# §5.1: the register of a value witness's own metadata, by its role.
OWN_REGISTERS = dict(
    dict.fromkeys(('destroy', 'getEnumTag', 'destructiveProjectEnumData'), 1),
    **dict.fromkeys(('initializeBufferWithCopyOfBuffer', 'initializeWithCopy', 'assignWithCopy',
                     'initializeWithTake', 'assignWithTake', 'getEnumTagSinglePayload',
                     'destructiveInjectEnumTag'), 2),
    storeEnumTagSinglePayload=3)


# §2 Instructions --------------------------------------------------------------

def branch_form(word: int):
    """(form, target register, modifier register or None) of an indirect branch word."""
    n, m = (word >> 5) & 31, word & 31
    plain = word & 0xFFFFFC1F
    if plain == 0xD63F0000:
        return 'blr', n, None
    if plain == 0xD61F0000:
        return 'br', n, None
    for base, form in ((0xD63F081F, 'blraaz'), (0xD63F0C1F, 'blrabz'),
                       (0xD61F081F, 'braaz'), (0xD61F0C1F, 'brabz')):
        if plain == base:
            return form, n, None
    for base, form in ((0xD73F0800, 'blraa'), (0xD73F0C00, 'blrab'),
                       (0xD71F0800, 'braa'), (0xD71F0C00, 'brab')):
        if word & 0xFFFFFC00 == base:
            return form, n, m
    return None


def added(word: int):
    """(what, effect, registers written, number) of a word that §2 or §3 adds to D, or None."""
    d, n, m = word & 31, (word >> 5) & 31, (word >> 16) & 31
    written = () if d == 31 else (d,)
    form = branch_form(word)
    if form is not None:
        if form[0].startswith('blr'):
            return D.BLR, A.Effect('call_register', (30,), rn=form[1]), (30,), None
        return D.BR, A.Effect('branch_register', rn=form[1]), (), 0
    if word in (0xD65F0BFF, 0xD65F0FFF):
        return D.RET, A.Effect('return', rn=30), (), 0
    # PAC, AUT and XPAC write Xd only.
    compute = A.Effect('compute', written)
    for index, key in enumerate((None, None, None, None, 'IA', 'IB', 'DA', 'DB')):
        base = 0xDAC10000 + 0x400 * index
        if word & 0xFFFFFC00 == base:
            return PAC, compute, written, (key, d, n)
        if word & 0xFFFFFFE0 == base + 0x23E0:
            return PAC, compute, written, (key, d, None)
    if word & 0xFFFFFFE0 in (0xDAC143E0, 0xDAC147E0):
        return PAC, compute, written, (None, d, None)
    if word & 0xFFFFFFE0 == 0xD2800000:
        return ZERO, compute, written, d
    if word & 0xFFE00000 == 0xF2E00000:
        return MOVK, compute, written, (d, (word >> 5) & 0xFFFF)
    if word & 0xFFFFFC00 == 0x93407C00:
        return SXTW, compute, written, (d, n)
    if word & 0xFFE0FC00 == 0x8B000000:
        return SUM, compute, written, (d, n, m)
    if word & 0xFFE0FC00 == 0x8B20C000 and d != 31:  # ADD Xd, Xn, Wm, SXTW; 31 is SP, which D forgets
        return SUM_SIGNED, compute, written, (d, n, m)
    if word & 0xFFE0FC00 == 0x8A000000:
        return AND, compute, written, (d, n, m)
    if word & 0xFFFFFC00 == 0x927CEC00 and d != 31:  # AND Xd, Xn, #~15; 31 is SP, which D forgets
        return ROUND, compute, written, (d, n)
    # SUB or SUBS Xd, Xn, Xm{, shift} (31 as Xn is XZR) and the extended forms (31 is SP).
    if word & 0xDF200000 == 0xCB000000 and n != 31 or word & 0xDFE00000 == 0xCB200000:
        made = () if d == 31 and word & 1 << 29 else (d,)
        return BLOCK, A.Effect('compute', made, writes_sp=d == 31 and not word & 1 << 29), made, (d, n, m)
    return None


def read_registers(word, effect):
    """The registers that a word may read: at least those that it reads."""
    if effect is None:
        return range(32)
    kind = effect.kind
    d, n, a, m = word & 31, word >> 5 & 31, word >> 10 & 31, word >> 16 & 31
    # The encodings whose other fields are an immediate, a condition or part of the opcode.
    if word & 0x1F000000 == 0x10000000 or word & 0xFFFFF01F == 0xD503201F or word & 0xFFF00000 == 0xD5300000 \
            or word & 0x7C000000 == 0x14000000 and word >> 31 == 0 or word & 0xFF000010 == 0x54000000:
        return ()  # ADR, ADRP, a hint, MRS, B, B.cond
    if word & 0x1F800000 == 0x12800000:  # MOVZ and MOVN read nothing, MOVK keeps bits of Rd
        return (d,) if word & 0x60000000 == 0x60000000 else ()
    if word & 0x7C000000 == 0x34000000 or word & 0xFFF00000 == 0xD5100000:
        return (d,)  # CBZ, CBNZ, TBZ, TBNZ, MSR
    if word & 0x1F000000 == 0x11000000 and kind not in ('store', 'update', 'load'):
        return (n,)  # ADD and SUB of an immediate
    if word & 0x1F800000 == 0x13000000:
        return (n, d) if word & 0x60000000 == 0x20000000 else (n,)  # a bitfield move; BFM keeps bits of Rd
    if kind == 'store' and word & 0x3A000000 == 0x28000000:
        return (n, d, a)  # STP
    if kind == 'store' and (word & 0x3B000000 == 0x39000000 or word & 0x3B200C00 == 0x38000000):
        return (n, d)  # STR and STUR with an immediate
    if kind == 'constant':
        return (d,) if word & 0x7F800000 == 0x72800000 else ()
    if kind == 'move':
        return (effect.rm,)
    if kind in ('call', 'call_register', 'branch_register', 'return'):
        return (0, 1, 2, 3, 4, 5, 6, 7, 8, 15, 20) + (() if effect.rn is None else (effect.rn,))
    if kind in ('store', 'update'):
        return (n, m, d, a)
    if kind == 'load':
        return (n, m) if word & 0x3B200C00 == 0x38200800 else (n,)
    if kind in ('add', 'logical'):
        return (n,)
    if word & 0x7F800000 in (0x33000000, 0x72800000) or word >> 16 == 0xDAC1:
        return (n, m, a, d)
    return (n, m, a)


# §3 Terms ---------------------------------------------------------------------

class Marked(tuple):
    """A term with a mark beside it. Equality and hashing are the term's."""


def mark_of(term):
    return getattr(term, 'mark', None)


def calls_of(entries):
    """§5.3: of what a value came through, the calls that gave it, by their places, and the addresses."""
    return frozenset(x[:2] for x in entries if x[0] in ('result', 'address'))


def shape(term):
    """§5.3: a term as the value that its loads start from and their offsets."""
    offsets = []
    while term[0] == 'load':
        offsets.append(term[2])
        term = term[1]
    return tuple(term), tuple(offsets)


def marked_within(term):
    """§5.2: whether the term has a mark, or is built on a term that has one."""
    return mark_of(term) is not None or any(isinstance(part, tuple) and marked_within(part) for part in term)


def with_mark(parts, mark):
    if mark is None:
        return tuple(parts)
    term = Marked(parts)
    term.mark = mark
    return term


def steps(term):
    """Each term is one step and holds at most one other term."""
    count = 0
    while term is not None:
        count += 1
        following = None
        if term[0] in ('load', 'plus', 'blend', 'isa', 'half', 'offset', 'code', 'amount'):
            following = term[1]
        term = following
    return count


def bounded(term):
    return None if term is None or steps(term) > MAX_STEPS else term


def common(mine, theirs):
    """§3, the meet of two equal terms: a mark stays only when both sides have it."""
    if mine is theirs:
        return mine
    parts, changed = [], False
    for a, b in zip(mine, theirs):
        if isinstance(a, tuple) and a and isinstance(a[0], str):
            kept = common(a, b)
            changed = changed or kept is not a
            a = kept
        parts.append(a)
    mark = mark_of(mine)
    if mark != mark_of(theirs):
        mark, changed = None, True
    return with_mark(parts, mark) if changed else mine


def built_on(term, p):
    """§3, loaded words: whether the term, or the modifier of a mark on it, is built on `word(p, i)`."""
    if term is None:
        return False
    if term[0] == 'word' and term[1] == p:
        return True
    mark = mark_of(term)
    if mark is not None and built_on(mark[1], p):
        return True
    return any(isinstance(part, tuple) and part and built_on(part, p) for part in term)


def words_of(term):
    """The addresses of the loads whose words the term is built on."""
    if term[0] == 'word':
        yield term[1]
    for part in term:
        if isinstance(part, tuple) and part and isinstance(part[0], str):
            yield from words_of(part)


def computes(word):
    """§3, addresses that move: the sources of a 64-bit word that computes another value, else nothing.
    The register that it writes is one of them when the word keeps a part of it."""
    if not word >> 31:
        return ()
    if word >> 26 & 7 == 4:  # with an immediate
        form, flags = word >> 23 & 7, word >> 29 & 3
        if form == 5 and flags == 3 and word >> 21 & 3 != 3 and word & 31 != 31:  # MOVK below bit 48
            return (word & 31,)
        if form in (0, 1, 5) or form == 2 and not flags & 1:  # ADR, MOVZ and their like, ADD, SUB
            return ()
        zero = form in (6, 7) or form == 2 or form == 4 and flags == 3  # 31 is not SP as the result
        if zero and word & 31 == 31:
            return ()
        sources = [word >> 5 & 31] if form in (2, 3) or word >> 5 & 31 != 31 else []
        if form == 7 and word >> 16 & 31 != 31:  # EXTR
            sources.append(word >> 16 & 31)
        if form == 6 and flags == 1:  # BFM and its aliases
            sources.append(word & 31)
        return sources
    if word & 31 == 31 and word >> 21 & 0xFF != 0x59:
        return ()
    if word & 31 == 31 and word >> 29 & 1:  # ADDS, SUBS with an extended register: 31 is no SP
        return ()
    if word >> 25 & 7 != 5 or word >> 16 == 0xDAC1 or word >> 21 & 0xFF == 0xD2:
        return ()
    if word & 0xFFE0FFE0 == 0xAA0003E0:  # MOV of a register
        return ()
    first, second, third = word >> 5 & 31, word >> 16 & 31, word >> 10 & 31
    extended = word >> 21 & 0xFF == 0x59  # ADD, SUB with an extended register: 31 is SP
    sources = [first] if first != 31 or extended else []
    if word >> 21 & 0xFF != 0xD6 or word >> 30 & 1 == 0:  # not a word with one source
        sources += [second] if second != 31 else []
    if word >> 24 & 31 == 0x1B and third != 31:  # MADD, MSUB and their like
        sources.append(third)
    return sources


class State(D.State):
    # via: {register or ('slot', d): frozenset of what the value came through}
    __slots__ = ('via',)

    def __init__(self, regs=None, slots=None, low=None, via=None):
        super().__init__(regs, slots, low)
        self.via = {} if via is None else via

    def copy(self):
        return State(self.regs.copy(), self.slots.copy(), self.low, self.via.copy())

    def meet(self, other) -> bool:
        moved = self.low != BELOW and any(
            term[0] == 's' and (key not in (29, 31) or mine is self.slots or mine is other.slots)
            and theirs.get(key) != term
            for one, two in ((self.regs, other.regs), (self.slots, other.slots))
            for mine, theirs in ((one, two), (two, one)) for key, term in mine.items())
        changed = super().meet(other)
        if moved:
            self.low, changed = BELOW, True
        for key, found in other.via.items():
            held = self.via.get(key, frozenset())
            if not found <= held:
                self.via[key] = held | found
                changed = True
        for mine, theirs in ((self.regs, other.regs), (self.slots, other.slots)):
            for key, term in list(mine.items()):
                kept = common(term, theirs[key])
                if kept is not term:
                    mine[key] = kept
                    changed = True
        return changed


def isa_load(term):
    """u of `load(u, 0)` or `isa(u)`; else None."""
    if term is not None and (term[0] == 'isa' or term[0] == 'load' and term[2] == 0):
        return term[1]
    return None


class DataFlow(D.Flow):
    """D's own flow with the larger table of §2: its uses are those of condition 3 of §5."""

    def decode(self, index):
        if index not in self.data:
            word = self.words[index]
            if branch_form(word) is not None or word in (0xD65F0BFF, 0xD65F0FFF):
                return added(word)
        return super().decode(index)


def witness_form(term):
    """§3: whether a call of `term` has the form of a witness call, `load(load(m, -8), o)`."""
    if term is not None and term[0] == 'code':
        term = term[1]
    return (term is not None and term[0] == 'load' and term[1][0] == 'load' and term[1][2] == -8
            and OWN_REGISTERS.get(VALUE_ROLES.get(term[2])) is not None)


class Flow(D.Flow):
    def __init__(self, reader, base, words, starts, data):
        self.reader = reader
        self.sites: dict = {}  # address: registers before the branch
        self.calls: dict = {}  # address of a branch to a start: the registers that §5.2 passes
        self.reached: dict = {}  # address of a branch: what its registers came through
        self.stacked: dict = {}  # address of a block SUB: (number of the function, m)
        self.used: dict = {}  # address of a call: (number, terms in metadata registers)
        self.walked: dict = {}  # (function, address of a BL): the uses in the callee that it walks
        self.walk_at, self.walk_called = None, False
        self.chain: list = []  # the BLs of the walks that are open
        self.limit = None
        self.base_memo: dict = {}
        self.left: dict = {}  # number of a function: whether it leaves x8 alone
        self.home = 0  # the start of the function whose flow runs
        self.named = None  # what the innermost call that gave metadata called
        self.kinds: dict = {}  # address of a BLR: 'probe' or 'other', found after an address passed it
        self.strict: set = set()  # functions in which every call reads x8
        self.strict_now = False
        self.crossed, self.spared, self.again = set(), set(), False
        self.spared_by: dict = {}  # number of a function: the witness calls by which an x8 address passed
        self.walking = 0  # how many callees the flow walks through at the moment
        self.taken: set = set()  # (start of the function, p): a load that it takes from such a callee
        super().__init__(base, words, starts, data, reader.stubs.stub_symbol)

    def decode(self, index):
        if index not in self.data:
            found = added(self.words[index])
            if found is not None:
                return found
        return super().decode(index)

    def address(self, value):
        """§3: an address that is an address point of metadata is `metadata(T)` from the start."""
        found = self.reader.points.get(value)
        if found is not None:
            self.made = value
            self.reader.metadata_addresses.setdefault(found, value)
        return ('metadata', found) if found is not None else ('a', value)

    def sum(self, term, k, place, facts):
        """64-bit ADD/SUB of an immediate, and the change of a base register."""
        tag = term[0]
        if tag == 'block':
            return term
        if tag in ('p', 'a'):
            value = (term[1] + k) & MASK
            if facts is not None:
                facts.uses.append((value, 'formed' if tag == 'p' else 'moved', place, None))
            return self.address(value)
        if tag == 's':
            return ('s', term[1] + k)
        if tag == 'plus':
            return ('plus', term[1], term[2] + k)
        return tuple(term) if not k else bounded(('plus', term, k))

    @staticmethod
    def put(state, register, term):
        if term is not None and register != 31:
            state.set(register, term)

    def step(self, state, op, place, facts):
        """One word, and what the values that it writes came through."""
        what, effect, writes, number = op
        regs, via = state.regs, state.via
        reloads: dict = {}
        if what == D.MOVE and writes and effect.rm in via:
            reloads[effect.rd] = via[effect.rm]
        elif what == ROUND and number[1] in via:  # the amount of a block still came from its metadata
            if calls_of(via[number[1]]):
                reloads[number[0]] = calls_of(via[number[1]])
        elif what == PAC and number[1] in via:
            reloads[number[1]] = via[number[1]]
        elif what == D.MEMORY and effect.rn is not None:
            base = regs.get(effect.rn)
            eights = not effect.vector and effect.width == 8 and len(effect.registers) <= 2
            offset = effect.offset
            if base is not None and base[0] == 's' and offset is not None and eights:
                for i, r in enumerate(effect.registers):
                    d = base[1] + offset + 8 * i
                    if effect.kind == 'load' and d in state.slots:
                        held = via.get(('slot', d), frozenset())
                        stores = frozenset(x[1] for x in held if x[0] == 'store')
                        reloads[r] = (held - {x for x in held if x[0] == 'store'}
                                      | {('reload', d, place, stores, state.slots[d])})
                    elif effect.kind == 'store':
                        via[('slot', d)] = via.get(r, frozenset()) | {('store', place)}
            elif base is not None and effect.kind == 'load' and effect.rn in via:
                for r in effect.registers:
                    reloads[r] = via[effect.rn]
        # §5.3 (c): arithmetic on an address leaves what the pointer came from.
        base = effect.rn if what in (D.ADD, D.MEMORY) else None
        if base is not None and base in via and base in writes:
            reloads.setdefault(base, via[base])
        if what == D.ADD and writes and base in via:
            found = frozenset(x for x in via[base] if x[0] in ('result', 'address'))
            if found:
                reloads[effect.rd] = found
        self.made = None
        self.one(state, op, place, facts)
        if self.made is not None:
            for r in writes:
                if r not in reloads and r in regs and regs[r][0] == 'metadata':
                    reloads[r] = frozenset({('address', self.made)})
        for r in writes:
            via.pop(r, None)
        via.update(reloads)

    def one(self, state, op, place, facts):
        what, effect, writes, number = op
        regs = state.regs

        def take(r):
            return None if r == 31 else regs.get(r)

        def forget():
            for r in writes:
                regs.pop(r, None)

        block = self.block_word(state, what, effect, number, place)
        if not block:
            for r in computes(self.words[(place - self.base) // 4]):
                if r in regs and regs[r][0] == 's':
                    state.low = BELOW

        if what == D.MEMORY:
            base = regs.get(effect.rn) if effect.rn is not None else None
            word = self.words[(place - self.base) // 4]
            index = take(word >> 16 & 31)

            def framed(term):
                return term is not None and term[0] == 's'

            registered = word & 0x3B200C00 == 0x38200800  # the offset is a register
            if (effect.kind != 'load' and effect.offset is None and (framed(base) or registered and framed(index))
                    or number and effect.step is None and (framed(base) or framed(index))):
                state.low = BELOW
            self.memory(state, effect, writes, number, place, facts)
        elif what == BLOCK:
            d, n, m = number
            second = take(m)
            forget()
            if not block:
                return
            if second is not None and second[0] == 'amount' and facts is not None:
                came = calls_of(state.via.get(m, frozenset()))
                if self.walking:
                    self.walked_use('sized', (second[1], came))
                else:
                    self.stacked[self.home, place] = second[1], came
            state.set(d, ('block',))
        elif what == ROUND:
            d, n = number
            term = take(n)
            forget()
            if (term is not None and term[0] == 'plus' and term[2] == 15
                    and term[1][0] == 'load' and term[1][2] == 64):
                self.put(state, d, ('amount', term[1]))
        elif what == D.ADD:
            source = regs.get(effect.rn)
            forget()
            if source is not None and writes:
                value = self.sum(source, effect.value, place, facts)
                if value is not None:
                    if value[0] == 's' and effect.rd != 31 and self.private(effect.rd, place, facts):
                        regs[effect.rd] = value  # the address escapes to nobody: `low` stays
                    else:
                        state.set(effect.rd, value)
        elif what == D.ADDRESS:
            forget()
            if writes:
                facts.uses.append((effect.value, 'formed', place, effect.rd))
                state.set(effect.rd, self.address(effect.value))
        elif what == D.MOVE:
            value = ('zero',) if effect.rm == 31 else regs.get(effect.rm)
            forget()
            if writes:
                self.put(state, effect.rd, value)
        elif what == D.PAGE or what == D.REFUSED:
            super().step(state, op, place, facts)
        elif what == PAC:
            key, d, n = number
            term = take(d)
            forget()
            if term is None:
                return
            if key is None:  # PAC and XPAC drop the mark
                self.put(state, d, tuple(term))
                return
            if n is None:
                modifier = ('zero',)
            else:
                modifier = regs.get(n) if n != d else term
                modifier = None if modifier is None else tuple(modifier)
            self.put(state, d, with_mark(term, (key, modifier)))
        elif what == ZERO:
            forget()
            self.put(state, number, ('zero',))
        elif what == MOVK:
            d, k = number
            term = take(d)
            forget()
            if term is not None:
                self.put(state, d, bounded(('blend', term, k)))
        elif what == SXTW:
            d, n = number
            term = take(n)
            forget()
            if term is not None and term[0] == 'half':
                self.put(state, d, bounded(('offset', term[1])))
        elif what in (SUM, SUM_SIGNED):
            d, n, m = number
            first, second = take(n), take(m)
            forget()
            if first is None or second is None:
                return
            if what == SUM_SIGNED:
                if second == ('half', first):
                    self.put(state, d, bounded(('code', first)))
                return
            for offset, term in ((first, second), (second, first)):
                if offset == ('offset', term):
                    self.put(state, d, bounded(('code', term)))
        elif what == AND:
            d, n, m = number
            first, second = take(n), take(m)
            forget()
            for load, mask in ((first, second), (second, first)):
                if mask == ('mask',) and load is not None and load[0] == 'load' and load[2] == 0:
                    self.put(state, d, bounded(('isa', load[1], load[3])))
        else:
            forget()

    def loaded(self, base, a, place):
        """§3, the load of one 8-byte general register at `base` + `a`."""
        reader = self.reader
        tag = base[0]
        if tag in ('p', 'a'):
            v = base[1]
            symbol = reader.binding((v + a) & MASK)
            if symbol is not None:
                return ('import', symbol)
            found = reader.witness_at(v)
            if found is not None:
                return bounded(('load', ('a', found), v - found + a, place))
            return None
        if tag in ('s', 'block'):
            return None
        if base == ('import', ISA_MASK) and a == 0:
            return ('mask',)
        if tag == 'plus':
            return bounded(('load', base[1], base[2] + a, place))
        return bounded(('load', base, a, place))

    def memory(self, state, effect, writes, number, place, facts):
        regs, kind, rn, offset = state.regs, effect.kind, effect.rn, effect.offset
        eights = kind == 'load' and not effect.vector and effect.width == 8 and len(effect.registers) <= 2
        if eights:
            # §3, loaded words: an older result of this word is another value.
            if self.walking:
                self.taken.add((self.home, place))
            for held in (state.regs, state.slots):
                for key in [key for key, term in held.items() if built_on(term, place)]:
                    del held[key]
        if rn is None:  # a literal load gives nothing but its words
            if number is not None and kind == 'load':
                facts.uses.append((number, 'accessed', place, None))
            for r in writes:
                regs.pop(r, None)
            if eights:
                self.words_given(state, effect.registers, (), place)
            return
        base = regs.get(rn)
        step = effect.step if number else None
        if kind != 'load' and base == ('block',):  # a store at a block changes no slot
            for r in writes:
                regs.pop(r, None)
            if step is not None:
                state.set(rn, base)
        elif kind != 'load':
            super().memory(state, effect, writes, number, place, facts)
        else:
            results = []
            word = self.words[(place - self.base) // 4]
            registers = effect.registers
            if base is not None and offset is not None:
                if base[0] in ('p', 'a'):
                    facts.uses.append(((base[1] + offset) & MASK, 'accessed', place, rn))
                if effect.vector:
                    pass
                elif effect.width == 8 and len(registers) <= 2:
                    for i, r in enumerate(registers):
                        if base[0] == 's':
                            results.append((r, state.slots.get(base[1] + offset + 8 * i)))
                        else:
                            results.append((r, self.loaded(base, offset + 8 * i, place)))
                elif effect.width == 4 and offset == 0:
                    # LDRSW and LDURSW give offset(t). The other loads that extend a sign
                    # (LDPSW, LDTRSW, LDAPURSW) give nothing.
                    named = (word & 0xFF800000 in (0xB9800000, 0xB8800000)
                             and word & 0xFFE00C00 != 0xB8800800)
                    signed = (named or word & 0xFFE00C00 in (0xB8800800, 0x99800000)
                              or word & 0xFE400000 == 0x68400000)
                    if signed:
                        if named:
                            results = [(registers[0], bounded(('offset', base)))]
                    else:
                        results = [(registers[0], bounded(('half', base)))]
            for r in writes:
                regs.pop(r, None)
            for r, value in results:
                if value is not None and r != 31 and registers.count(r) == 1 and not (number and r == rn):
                    state.set(r, value)
            if eights:
                given = {r for r, value in results if value is not None}
                if number:
                    given.add(rn)  # a base that the word writes back gets none
                self.words_given(state, registers, given, place)
        loaded = effect.registers if kind == 'load' and not effect.vector else ()
        if step is not None and base is not None and rn not in loaded:
            moved = self.sum(base, step, place, None)
            if moved is not None:
                state.set(rn, moved)

    @staticmethod
    def words_given(state, registers, known, place):
        """§3: `word(p, i)` for each register of a load at `p` of which nothing else is said."""
        for i, r in enumerate(registers):
            if r != 31 and registers.count(r) == 1 and r not in known:
                state.set(r, ('word', place, i))

    def block_word(self, state, what, effect, number, place):
        """§3, "Stack blocks": whether the word is a block word here."""
        if what != BLOCK:
            return False
        d, n, m = number
        first, second = state.regs.get(n), state.regs.get(m) if m != 31 else None
        return ((n == 31 or first is not None and (first[0] == 'block' or first == state.regs.get(31)))
                and m != 31 and not (second is not None and second[0] in ('c', 'zero'))
                and self.becomes_sp((place - self.base) // 4, d, effect))

    def becomes_sp(self, index, d, effect):
        """§3, "Stack blocks": whether the result of the `SUB` at `index` is written to SP in the same
        instruction block, by the word or by the first `MOV SP, Xb` behind it."""
        if d == 31:
            return effect.writes_sp
        for later in range(index + 1, len(self.words) if self.limit is None else self.limit):
            if self.words[later] == 0x9100001F | d << 5:
                return True
            what, after, writes, _ = self.ops[later]
            if what in (D.DATA, D.B, D.COND) or after is None or after.writes_sp or d in writes or 31 in writes \
                    or after.kind in ('call', 'call_register', 'branch_register', 'return'):
                return False
        return False

    def private(self, register, place, facts):
        """§3: whether the frame address that the `ADD` or `SUB` at `place` writes to `register` does
        not lower `low`: `register` is a base register, or the address only serves as a base."""
        index = (place - self.base) // 4
        if facts is None or self.limit is None:
            return False
        if (register == 19 or 23 <= register <= 28) and self.words[index] == 0x910003E0 | register and self.base_register(register, index):
            return True
        crossed, witness = [], []
        for later in range(index + 1, self.limit):
            what, effect, writes, number = self.ops[later]
            word, at = self.words[later], self.base + 4 * later
            if what == D.DATA or effect is None:
                return False
            if effect.kind in ('call', 'call_register', 'branch_register'):
                kind = 'other'
                if what == D.BL and not self.strict_now and register == 8 and self.leaves_x8(self.ops[later][3]):
                    kind = 'leaves'
                elif effect.kind == 'call_register':
                    kind = 'other' if self.strict_now and self.kinds.get(at) != 'probe' \
                        else self.kinds.get(at, 'witness')
                    crossed.append(at)
                elif what == D.BL and self.symbol_of(self.ops[later][3]) in STACK_PROBES:
                    kind = 'probe'
                target = effect.kind != 'call' and effect.rn == register
                passed = register <= 7 or register in (15, 20) or register == 8 and kind not in ('witness', 'leaves')
                if target or passed or register == 9 and kind == 'probe':
                    return False
                written = (register in (16, 17) or register == 8 and kind in ('witness', 'leaves')
                           or 9 <= register <= 14)
                if written:
                    if register == 8 and kind == 'witness':
                        witness.append(at)
                    break
                continue
            read = register in read_registers(word, effect)
            if read:
                based = (effect.kind in ('load', 'store') and effect.rn == register and not effect.step
                         and effect.offset is not None
                         and not (effect.kind == 'store' and register in effect.registers))
                sub = (what == BLOCK and number[1] == register and number[2] != register
                       and self.becomes_sp(later, number[0], effect))
                if not (based or sub):
                    return False
            if register in writes:
                if read and not (effect.kind == 'load' and register in effect.registers
                                 or what == BLOCK and number[0] == register):
                    return False
                break
        else:
            return False
        self.crossed.update(crossed)
        self.spared.update(witness)
        return True

    def leaves_x8(self, target):
        """§3: whether the function of F that starts at `target` writes all of x8 on every way from its
        first word before it reads it, calls, leaves or takes an indirect branch."""
        number = self.function.get(target)
        if number is None:
            return False
        found = self.left.get(number)
        if found is None:
            first, end = self.starts[number], self.ends[number]
            seen, pending, found = set(), [first], True
            while pending and found:
                index = pending.pop()
                if index in seen:
                    continue
                seen.add(index)
                if not first <= index < end:
                    found = False
                    break
                self.reader.m.work(1)
                what, effect, writes, _ = self.ops[index]
                if what == D.DATA or effect is None or effect.kind in ('call', 'call_register', 'branch_register'):
                    found = False
                elif effect.kind == 'return':
                    continue
                elif 8 in read_registers(self.words[index], effect):
                    found = False
                elif 8 in writes and not effect.vector:
                    continue
                elif what in (D.B, D.COND):
                    goal = (self.ops[index][3] - self.base) // 4
                    if not first < goal < end:
                        found = False
                    else:
                        pending.append(goal)
                        if what == D.COND:
                            pending.append(index + 1)
                elif what not in D.NO_PASS:
                    pending.append(index + 1)
            self.left[number] = found
        return found

    def base_register(self, register, index):
        number = bisect_right(self.starts, index) - 1
        found = self.base_memo.get((number, register))
        if found is None:
            found, moved = True, False  # `moved`: a MOV Xa, SP has been passed
            for i in range(self.starts[number], self.ends[number]):
                what, effect, writes, _ = self.ops[i]
                word = self.words[i]
                if what == D.DATA or effect is None:
                    continue
                constant = effect.kind == 'add' and effect.rn == register and (
                    effect.rd != register)
                based = effect.kind in ('load', 'store') and effect.rn == register and effect.offset is not None \
                    and not effect.step and register not in effect.registers
                if register in writes:
                    from_sp = word == 0x910003E0 | register
                    moved = moved or from_sp
                    reload = effect.kind == 'load' and register in effect.registers and effect.rn in (29, 31)
                    found = found and (from_sp or reload)
                elif effect.kind in ('call', 'call_register', 'branch_register', 'return'):
                    found = found and effect.rn != register
                elif effect.kind in ('store', 'update'):
                    found = found and (based or register not in (word & 31, word >> 10 & 31, effect.rn) or
                                       (not moved and effect.kind == 'store' and effect.rn in (29, 31)
                                        and register in effect.registers))
                elif register in read_registers(word, effect):
                    found = found and (based or constant)
            self.base_memo[number, register] = found
        return found

    def probe(self, state, op, target):
        """§3: whether the call is that of the stack probe, whose effect is then made."""
        if op[0] == D.BLR:
            held = state.regs.get(op[1].rn)
            found = held is not None and held[0] == 'import' and held[1] in STACK_PROBES
        else:
            found = target is not None and self.symbol_of(target) in STACK_PROBES
        if found:
            for r in (9, 16, 17, 30):
                state.regs.pop(r, None)
                state.via.pop(r, None)
        return found

    def metadata_uses(self, state, op, target, place):
        """§5.3: what the call at `place` takes in registers that hold type metadata."""
        self.used[place] = self.metadata_taken(state, op, target)

    def walked_use(self, kind, term):
        """§5.3, uses: one in a callee that is walked through is one at the BL that begins the walk; it
        counts towards the ends only when no call stands before it in the walk."""
        if self.walk_at is not None:
            self.walked.setdefault((self.home, self.walk_at), []).append((kind, term, not self.walk_called))

    def metadata_taken(self, state, op, target):
        if op[0] == D.BLR:
            held = state.regs.get(op[1].rn)
            symbol = held[1] if held is not None and held[0] == 'import' else None
        else:
            symbol = None if target is None else self.symbol_of(target)
        registers = METADATA_ARGUMENTS.get(symbol, ())
        known = self.reader.accessors.get(target) if target is not None else None
        if known is not None:
            held = self.reader.generic_arguments(known)
            if len(held) <= 3:
                registers = tuple(1 + i for i, kind in enumerate(held) if kind == 'metadata')
        return tuple((state.regs[r], calls_of(state.via.get(r, frozenset())))
                     for r in registers if r in state.regs)

    def called(self, target):
        """§5.3: the symbol of the import that a call takes, or the address of the function."""
        symbol = self.symbol_of(target)
        if target in self.function or symbol is None:
            return 'function', hexadecimal(target)
        return 'symbol', symbol

    # §3 Calls
    def result(self, target, x0):
        """(whether the callee is one of the table, the term in x0 after the call)."""
        if target is None:
            return False, None
        symbol = self.symbol_of(target)
        if symbol in ALLOCATE:
            if x0 is not None and x0[0] == 'metadata' and self.reader.class_of(x0[1]):
                return True, ('object', x0[1])
            return True, None
        if target in self.reader.accessors:
            known = self.reader.accessors[target]
            return True, None if known is None else ('metadata', known)
        if symbol is None and self.name_helper(target):
            return True, ('metadata', None)
        if symbol is not None:
            if symbol.startswith('$s') and symbol.endswith('Ma'):
                return True, ('metadata', ('symbol', symbol))
            if symbol in METADATA_OF_NONE:
                return True, ('metadata', None)
            if symbol in WITNESS_LOOKUPS:
                return True, ('witness',)
        return False, None

    def name_helper(self, target):
        """§3: whether the function at `target` is the mangled name helper, word for word."""
        number = self.function.get(target)
        if number is None:
            return False
        first, end = self.starts[number], self.ends[number]
        arm64e = self.reader.arm64e
        if arm64e and first < end and self.words[first] == 0xD503237F:  # PACIBSP
            first += 1
        if end - first != len(NAME_HELPER):
            return False
        for index, word in enumerate(NAME_HELPER):
            found = self.words[first + index]
            if word is None:
                op = self.ops[first + index]
                if op[0] != D.BL or self.symbol_of(op[3]) not in NAME_LOOKUPS:
                    return False
            elif found != word and not (arm64e and word == 0xD65F03C0 and found == 0xD65F0FFF):  # RETAB
                return False
        return True

    def call(self, state, target, place, facts, depth=0):
        regs = state.regs
        listed, value = self.result(target, regs.get(0))
        body = None
        if target is not None and not listed and depth < D.SHORT_DEPTH:
            body = self.short(target)
        if body is not None:
            self.reader.m.work(len(body))
            if not self.walking:
                index = (place - self.base) // 4
                self.walk_at = place if self.ops[index][0] in (D.BL, D.BLR) else None
                self.walk_called = False
                self.walked.pop((self.home, place), None)
            self.walking += 1
            self.chain.append(place)
            for i in body:
                op = self.ops[i]
                what, at = op[0], self.base + 4 * i
                if what in (D.BL, D.BLR):
                    regs.pop(30, None)
                    for term in self.metadata_taken(state, op, op[3]):
                        self.walked_use('used', term)
                    self.walk_called = True
                    self.call(state, op[3], at, facts, depth + 1)
                elif what == D.B:
                    self.call(state, op[3], at, facts, depth + 1)
                elif what != D.RET:
                    limit, self.limit = self.limit, None
                    self.step(state, op, at, facts)
                    self.limit = limit
            self.walking -= 1
            self.chain.pop()
            return
        if 21 in regs and regs[21][0] in ('zero', 'c'):
            del regs[21]
        if 22 in regs:
            if self.home in self.reader.async_functions:
                del regs[22]
        for r in [r for r in regs if r <= 18 or r == 30]:
            del regs[r]
        state.forget_above()
        number = None if target is None else self.function.get(target)
        if number is not None:
            if number not in self.summaries:
                self.reader.m.work(self.ends[number] - self.starts[number])
            lost, every = self.summary(number)
            for r in lost:
                if r not in (21, 22):
                    regs.pop(r, None)
            if every:
                state.slots.clear()
        if value is not None:
            state.set(0, value)
            if value[0] == 'metadata' and target is not None:
                self.named = self.called(target)
                if self.named:
                    # §5.3: the place of a call: the BLs of the walks that lead to it, and its word.
                    state.via[0] = frozenset({('result', (*self.chain, place), self.named)})

    # §3 Order: D §4.4, but a block that nothing reaches passes its state on like any other.
    def run(self, number):
        """One function, again when a call that an address passed by turns out to be no witness call."""
        first, end = self.base + 4 * self.starts[number], self.base + 4 * self.ends[number]
        self.strict_now = number in self.strict
        while True:
            self.home = first
            for held in (self.sites, self.reached, self.calls, self.used):
                for place in range(first, end, 4):
                    held.pop(place, None)
            for held in (self.stacked, self.walked):
                for key in [key for key in held if key[0] == first]:
                    del held[key]
            self.crossed, self.spared, self.again = set(), set(), False
            self.run_once(number)
            if not self.again:
                break
        self.spared_by[number] = sorted(self.spared)

    def run_once(self, number):
        first, end = self.starts[number], self.ends[number]
        if first == end:
            return
        ops, base, words = self.ops, self.base, self.words
        low_address, high_address = base + 4 * first, base + 4 * end
        leaders = {first}
        for index in range(first, end):
            what = ops[index][0]
            if what in D.ENDS:
                leaders.add(index + 1)
                if (what == D.B or what == D.COND) and low_address <= ops[index][3] < high_address:
                    leaders.add((ops[index][3] - base) // 4)
        jumps = self.reader.edges
        # (table, anchor): the words of this function that its cases lead to. An open switch is of one
        # function and one anchor, so the table alone does not name its cases.
        cases: dict = {}
        for index in range(first, end):
            if index in jumps:
                table, targets, anchor = jumps[index]
                key = table, anchor
                if key in cases:
                    continue
                self.reader.m.work(len(targets))
                cases[key] = [(target - base) // 4 for target in targets if low_address <= target < high_address]
                leaders.update(cases[key])
        leaders.discard(end)
        order = sorted(leaders)
        limits = dict(zip(order, order[1:] + [end]))
        entry = {r: ('arg', r) for r in ARGUMENTS}
        entry[31] = ('s', 0)
        # The arguments that the caller left on the stack.
        states = {first: State(entry, {d: ('stackArg', d) for d in range(0, 512, 8)})}
        facts: dict = {}
        pending, queued, unreached = [first], {first}, 0
        while True:
            while pending:
                block = heapq.heappop(pending)
                queued.discard(block)
                state, found = states[block].copy(), D.Facts()
                facts[block] = found
                limit = limits[block]
                self.reader.m.work(limit - block + len(state.regs) + len(state.slots))
                what = D.OTHER
                self.limit = limit
                for index in range(block, limit):
                    op = ops[index]
                    what = op[0]
                    if what != D.DATA and words[index] >> 25 == 0x6B and branch_form(words[index]):
                        self.sites[base + 4 * index] = dict(state.regs)
                        self.reached[base + 4 * index] = dict(state.via)
                    if what in D.BRANCHES or what == D.DATA:
                        place, target = base + 4 * index, op[3]
                        if what in (D.B, D.BL, D.COND) and target in self.function:
                            self.calls[place] = {r: state.regs[r] for r in PASSED_REGISTERS if r in state.regs}
                        if what == D.BL or what == D.BLR:
                            state.regs.pop(30, None)
                            held = state.regs.get(op[1].rn) if what == D.BLR else None
                            probed = self.probe(state, op, target)
                            if what == D.BLR and place in self.crossed:
                                actual = 'probe' if probed else 'witness' if witness_form(held) else 'other'
                                known = self.kinds.get(place, 'witness')
                                if actual != known and known == 'witness' and not (
                                        self.strict_now and actual == 'other'):
                                    self.kinds[place], self.again = actual, True
                            if not probed:
                                self.metadata_uses(state, op, target, place)
                                self.named = None
                                self.call(state, target, place, found)
                                for r in [r for r in state.via if isinstance(r, int) and r not in state.regs]:
                                    del state.via[r]
                        elif what == D.B:
                            if not low_address <= target < high_address or target == low_address:
                                self.call(state, target, place, found)
                        elif what == D.COND:
                            if not low_address <= target < high_address:
                                self.call(state.copy(), target, place, found)
                    else:
                        self.step(state, op, base + 4 * index, found)
                passed = []
                if what == D.B or what == D.COND:
                    target = ops[limit - 1][3]
                    if low_address <= target < high_address and not (what == D.B and target == low_address):
                        passed.append((target - base) // 4)
                if what not in D.NO_PASS and limit < end:
                    passed.append(limit)
                if what == D.BR and limit - 1 in jumps:
                    # A BR passes nowhere else. Each case costs a meet of the whole state.
                    table, _, anchor = jumps[limit - 1]
                    passed = cases[table, anchor]
                    self.reader.m.work(len(passed) * 16 * (32 + len(state.slots)))
                for successor in passed:
                    held = states.get(successor)
                    if held is None:
                        states[successor] = state.copy()
                    elif not held.meet(state):
                        continue
                    if successor not in queued:
                        queued.add(successor)
                        heapq.heappush(pending, successor)
            while unreached < len(order) and order[unreached] in states:
                unreached += 1
            if unreached == len(order):
                break
            block = order[unreached]
            states[block] = State()
            pending, queued = [block], {block}


# §5.2 What the callers pass ----------------------------------------------------

# A value is ('tables', W), ('witness',), ('types', Y), ('objects', Y), NOTHING or, before an
# answer, None. Y is a frozenset of (descriptor, exact); Y of types is None for types({other}),
# which absorbs, as NOTHING does.

def merged(mine, theirs):
    found: dict = {}
    for identity, exact in list(mine) + list(theirs):
        found[identity] = found.get(identity, True) and exact
    return frozenset(found.items())


def join(a, b):
    if a is None or a == b:
        return b
    if b is None:
        return a
    kinds = {a[0], b[0]}
    if kinds == {'tables'}:
        found = a[1] | b[1]
        return ('witness',) if len(found) > PASSED_LIMIT else ('tables', found)
    if kinds <= {'tables', 'witness'}:
        return ('witness',)
    if kinds == {'types'}:
        if a[1] is None or b[1] is None:
            return ('types', None)
        found = merged(a[1], b[1])
        return ('types', None if len(found) > PASSED_LIMIT else found)
    if kinds == {'objects'}:
        found = merged(a[1], b[1])
        return NOTHING if len(found) > PASSED_LIMIT else ('objects', found)
    return NOTHING


def a_type(identity, exact=True):
    """types({T}) for a T of this image, else types({other})."""
    local = identity is not None and identity[0] == 'type'
    return ('types', frozenset({(identity[1], exact)}) if local else None)


# The reader -------------------------------------------------------------------

class Stubs(D.Reader):
    """D's functions and import stubs over an image that is already read."""

    def __init__(self, image, fixups):
        self.image, self.fixups = image, fixups
        self.commands()


def export_trie(image, work):
    """§6: {address: number of names}, or None without the command or when the trie is declined."""
    data = image.data
    position = 32
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        command, size = struct.unpack_from('<2I', data, position)
        if command in (0x80000033, 0x22, 0x80000022):
            at, needed = (8, 16) if command == 0x80000033 else (40, 48)
            if size < needed:
                return None
            offset, length = struct.unpack_from('<2I', data, position + at)
            break
        position += size
    else:
        return None
    if offset + length > len(data):
        return None
    work(length)
    blob = data[offset:offset + length]

    def number(at, end):
        value = 0
        for i in range(10):
            if at >= end:
                raise IndexError
            byte = blob[at]
            at += 1
            value |= (byte & 0x7F) << 7 * i
            if not byte & 0x80:
                if value >> 64:
                    raise IndexError
                return value, at
        raise IndexError

    names: dict = {}
    pending, seen = [0] if blob else [], {0}
    try:
        while pending:
            size, at = number(pending.pop(), length)
            end = at + size
            if end > length:
                return None
            if size:
                flags, at = number(at, end)
                if not flags & 8:
                    found = []
                    if flags & 16:
                        for _ in range(2):
                            value, at = number(at, end)
                            found.append(value)
                    else:
                        value, at = number(at, end)
                        if flags & 3 != 2:
                            found.append(value)
                    for value in set(found):
                        address = (image.base + value) & MASK
                        names[address] = names.get(address, 0) + 1
            if end >= length:
                return None
            count, at = blob[end], end + 1
            for _ in range(count):
                label = blob.find(0, at)
                if label < 0:
                    return None
                child, at = number(label + 1, length)
                if child in seen:
                    return None
                seen.add(child)
                pending.append(child)
    except IndexError:
        return None
    return names


class Reader:
    def __init__(self, data: bytes):
        # S reads F, F reads M: an image that one of them refuses is refused with its code.
        self.s = S.Reader(data)
        self.metadata_addresses: dict = {}
        self.unsourced: list = []
        self.async_functions: set = set()
        mapped = self.s.map
        items = [mapped]
        while items:
            item = items.pop()
            if isinstance(item, dict):
                if 'asyncRecord' in item and 'function' in item:
                    self.async_functions.add(int(item['function'], 16))
                items.extend(item.values())
            elif isinstance(item, list):
                items.extend(item)
        for key in ('asyncEntries', 'asyncContinuations', 'asyncReturns'):
            self.async_functions.update(int(e['function'], 16) for e in mapped.get(key, ()) if 'function' in e)
        self.slot_document = self.s.document()
        self.m, self.image, self.fixups = self.s.m, self.s.image, self.s.fixups
        self.arm64e = self.image.architecture == 'arm64e'
        self.stubs = Stubs(self.image, self.fixups)
        self.exports = export_trie(self.image, self.m.work)
        self.index_slots()
        self.exported_memo: dict = {}
        self.argument_memo: dict = {}
        self.receivers: dict = {}
        self.witnesses: dict = {}  # value witness: (register of its own metadata, T or None)
        self.jumps: dict = {}  # word index of a table jump: (table, targets, anchor)
        self.passed_counts = True
        self.case_names: dict = {}  # table: its targets as the rows state them
        # number of a function that is not closed inside: an address in it, or None for unread pointers
        self.open_functions: dict = {}
        self.tails: set = set()  # word indices of the tail calls

    def table_jumps(self, base):
        """§3: {index of a plain BR: (table, targets, anchor)} from the proven `jumpTable` records of D."""
        self.static = D.Reader(bytes(self.image.data))
        document = self.static_document = self.static.document()
        cases: dict = {}  # table: the addresses that its cases lead to
        for reference in document['references']:
            if reference['role'] == 'case':
                cases.setdefault(reference['record'], set()).add(int(reference['address'], 16))
        named: dict = {}
        for record in document['records']:
            if record.get('state') == 'proven' and record.get('kind') == 'jumpTable':
                # One list for each table, shared by its branches.
                targets = tuple(sorted(cases.get(record['address'], ())))
                self.m.work(len(targets))
                jump = int(record['address'], 16), targets, int(record['anchor'], 16)
                for branch in record['provenBy']:
                    named.setdefault((int(branch, 16) - base) // 4, []).append(jump)
        # A branch that two records name has no one table.
        return {index: found[0] for index, found in named.items() if len(found) == 1}

    def open_switch_tables(self, flow):
        """§3: {index of a plain BR: (table, possible cases, anchor)} of the open switches."""
        reader, base = self.static, flow.base
        records = sorted(int(record['address'], 16) for record in self.static_document['records'])
        candidates: dict = {}  # function number: {index of the BR: entry}
        named: dict = {}
        for table, branches in reader.tables.items():
            for branch in branches:
                named.setdefault((branch[0] - base) // 4, set()).add((table, branch[3], branch[4], branch[5], branch[6]))
        for index, found in sorted(named.items()):
            if index in self.jumps or len(found) != 1:
                continue
            table, width, signed, shift, anchor = next(iter(found))
            place = reader.place(table)
            if place is None or place.segment != b'__TEXT' or table % width:
                continue
            number = bisect_right(flow.starts, index) - 1
            first, end = flow.starts[number], flow.ends[number]
            following = bisect_right(records, table)
            stop = min([place.end] + records[following:following + 1])
            if (stop - table) // width > 4096:
                continue
            cases, at = set(), table
            while at + width <= stop and self.image.mapped(at, width):
                self.m.work(1)
                entry = int.from_bytes(self.image.read(at, width), 'little', signed=signed)
                target = (anchor + (entry << shift)) & MASK
                word = (target - base) // 4
                if not target % 4 and first <= word < end and word not in flow.data:
                    cases.add(target)
                elif at == table:
                    break
                at += width
            if cases:
                candidates.setdefault(number, {})[index] = (table, sorted(cases), anchor)
        found = {}
        for number, switches in candidates.items():
            if self.every_block_reached(flow, number, switches):
                found.update(switches)
        return found

    def every_block_reached(self, flow, number, switches):
        """§3: whether a path leads from the start of the function to each of its blocks."""
        first, end = flow.starts[number], flow.ends[number]
        base, ops = flow.base, flow.ops
        self.m.work(end - first)

        def word(address):
            return (address - base) // 4

        edges = {index: found[1] for index, found in self.jumps.items() if first <= index < end}
        edges.update((index, found[1]) for index, found in switches.items())
        leaders = {first}
        for index in range(first, end):
            what = ops[index][0]
            if what in D.ENDS:
                leaders.add(index + 1)
                if what in (D.B, D.COND) and first <= word(ops[index][3]) < end:
                    leaders.add(word(ops[index][3]))
            leaders.update(word(target) for target in edges.get(index, ()))
        leaders.discard(end)
        order = sorted(leaders)
        limits = dict(zip(order, order[1:] + [end]))
        reached, pending = {first}, [first]
        while pending:
            last = limits[pending.pop()] - 1
            what = ops[last][0]
            found = [word(target) for target in edges.get(last, ())]
            if what in (D.B, D.COND) and first <= word(ops[last][3]) < end:
                found.append(word(ops[last][3]))
            if what not in D.NO_PASS and last + 1 < end:
                found.append(last + 1)
            self.m.work(len(found))
            for block in found:
                if block not in reached:
                    reached.add(block)
                    pending.append(block)
        return len(reached) == len(order)

    def index_slots(self):
        document = self.slot_document
        self.types = {int(t['address'], 16): t for t in document['types']}
        self.class_tables: dict = {}  # descriptor: [table]
        self.chains: dict = {}  # descriptor: the classes above it
        self.value_tables: dict = {}
        self.witness_tables: dict = {}  # start: (end, table)
        self.points: dict = {}  # address point of metadata: ('type', descriptor)
        for table in document['tables']:
            at = int(table['address'], 16)
            if table['kind'] in ('class', 'runtimeClass'):
                identity = int(table['type'], 16)
                self.chains.setdefault(identity, set()).update(int(a, 16) for a in table.get('chain', ()))
                self.class_tables.setdefault(identity, []).append(table)
                if table['kind'] == 'class':
                    self.points[at] = ('type', identity)
            elif table['kind'] == 'valueWitness':
                self.value_tables[at] = table
            elif table['kind'] == 'protocolWitness' and table['state'] == 'proven':
                self.witness_tables[at] = (int(table['end'], 16), table)
        for address, known in self.types.items():
            for point in known.get('metadata', ()):
                self.points[int(point, 16)] = ('type', address)
        self.witness_order = sorted(self.witness_tables)
        self.slots: dict = {}  # (table, kind): {offset: slot}
        for slot in document['slots']:
            if 'offset' in slot:
                key = int(slot['table'], 16), slot['tableKind']
                self.slots.setdefault(key, {})[slot['offset']] = slot
        self.partial = {(int(slot['table'], 16), slot['tableKind'])
                        for slot in document['slots'] if 'offset' not in slot}
        self.accessors: dict = {}
        self.accessor_of: dict = {}
        for known in self.s.map['types']:
            function = known.get('accessor', {}).get('function')
            if function is not None:
                # Two descriptors with one accessor name no type.
                found = 'type', int(known['address'], 16)
                if self.accessors.setdefault(int(function, 16), found) != found:
                    self.accessors[int(function, 16)] = None
        for known in self.s.metadata['types']:
            if 'accessor' in known:
                self.accessor_of.setdefault(int(known['address'], 16), []).append(int(known['accessor'], 16))

    def witness_at(self, address):
        """The start of the proven protocol witness table that holds the address."""
        index = bisect_right(self.witness_order, address) - 1
        if index >= 0 and address < self.witness_tables[self.witness_order[index]][0]:
            return self.witness_order[index]
        return None

    def binding(self, slot):
        """The symbol that the pointer slot at `slot` binds, or None."""
        if slot % 8 or not self.image.mapped(slot, 8):
            return None
        found = self.s.resolved(slot)
        return found[1] if found and found[0] == 'import' else None

    # §5 The base type ----------------------------------------------------------

    def prepare_receivers(self, flow):
        mapped = self.s.map
        methods: dict = {}  # function: [(class, element)]
        others: set = set()
        witnessed: dict = {}  # function: the slots of S that hold it

        def other(element):
            if 'function' in element:
                others.add(int(element['function'], 16))

        for known in mapped['types']:
            for element in list(known.get('methods', ())) + list(known.get('overrides', ())):
                if 'function' in element:
                    methods.setdefault(int(element['function'], 16), []).append((int(known['address'], 16), element))
            for key in ('accessor', 'completion'):
                other(known.get(key, {}))
        for known in mapped['protocols']:
            for element in known.get('defaults', ()):
                other(element)
        for known in mapped['conformances']:
            for element in list(known.get('witnesses', ())) + list(known.get('resilientWitnesses', ())):
                other(element)
        for slot in self.slot_document['slots']:
            if 'function' in slot:
                witnessed.setdefault(int(slot['function'], 16), []).append(slot)
        declared = set(others)  # without the value witnesses
        others = declared | {f for f, slots in witnessed.items()
                             if any(slot['tableKind'] == 'valueWitness' for slot in slots)}

        ranges = [(int(t['start'], 16), int(t['end'], 16))
                  for tables in self.class_tables.values() for t in tables if 'start' in t]
        # And the method entries of the descriptors: 8 bytes of a method, 12 of an override.
        for known in mapped['types']:
            for key, size in (('methods', 8), ('overrides', 12)):
                ranges += [(int(e['address'], 16), int(e['address'], 16) + size) for e in known.get(key, ())]
        ranges.sort()
        joined: list = []
        for low, high in ranges:
            if joined and low <= joined[-1][1]:
                joined[-1] = joined[-1][0], max(joined[-1][1], high)
            else:
                joined.append((low, high))
        class_starts = [low for low, _ in joined]
        def leads_to(address):
            """f when `address` is f, or a record of f: a mapped word that leads to it."""
            found = [address]
            if self.image.mapped(address, 4):
                found.append(address + self.image.i32(address))
            return found

        values = sorted((at, int(t['end'], 16)) for at, t in self.value_tables.items())
        starts_of_values = [low for low, _ in values]

        def in_values(slot):
            index = bisect_right(starts_of_values, slot) - 1
            return index >= 0 and slot < values[index][1]

        pointed: set = set()  # functions that a pointer slot outside class tables leads to
        beyond: set = set()  # and those that a slot outside value witness tables leads to
        stated: set = set()  # addresses that the image states, for "closed inside" of §3
        led_all: set = set()  # functions that any pointer slot leads to
        for slot, found in self.entry_pointers():
            if found[0] == 'local':
                stated.add(found[1])
                index = bisect_right(class_starts, slot) - 1
                in_class = index >= 0 and slot < joined[index][1]
                in_value = in_values(slot)
                if not in_class or not in_value:
                    led = leads_to(found[1])
                    led_all.update(led)
                    if not in_class:
                        pointed.update(led)
                    if not in_value:
                        beyond.update(led)

        entered = self.branch_targets(flow)
        given: set = set()  # functions whose address, or that of a record, code gives
        # §3, §5: an ADR of any code word, in a function or not, states and gives its address.
        for address, word in self.code_words():
            if word & 0x9F000000 == 0x10000000:
                value = A.decode_effect(word, address).value
                stated.add(value)
                given.update(leads_to(value))
        for number, start in enumerate(flow.starts):
            end = flow.ends[number]
            pages, immediates = set(), set()
            self.m.work(end - start)
            for index in range(start, end):
                op = flow.ops[index]
                if op[0] == D.DATA:
                    continue
                word = flow.words[index]
                if word & 0x9F000000 == 0x90000000:
                    pages.add(A.decode_effect(word, flow.base + 4 * index).value)
                elif word & 0xFFC00000 == 0x91000000:
                    immediates.add((word >> 10) & 0xFFF)
                elif word & 0x9F000000 == 0x10000000:
                    value = A.decode_effect(word, flow.base + 4 * index).value
                    stated.add(value)
                    given.update(leads_to(value))
            self.m.work(len(pages) * len(immediates))
            for page in pages:
                for immediate in immediates:
                    stated.add((page + immediate) & MASK)
                    given.update(leads_to((page + immediate) & MASK))
        uses = DataFlow(flow.base, flow.words, [flow.base + 4 * start for start in flow.starts], flow.data,
                        self.stubs.stub_symbol, self.bound_symbol).facts()[0]
        for address in {use[0] for use in uses}:
            stated.add(address)
            given.update(leads_to(address))
        self.declared = declared | set(methods)
        for key in ('asyncEntries', 'asyncContinuations', 'asyncReturns'):
            self.declared.update(int(e['function'], 16) for e in mapped.get(key, ()) if 'function' in e)
        self.pointed, self.given = led_all, given
        ordered = sorted(stated)
        # §3: the anchor and the table of a function's own table jumps do not count.
        starts = [flow.base + 4 * start for start in flow.starts]
        own: dict = {}  # number: addresses
        for index, (table, _, anchor) in self.edges.items():
            own.setdefault(bisect_right(starts, flow.base + 4 * index) - 1, set()).update((table, anchor))
        unread = self.unread = self.pointers_unread()
        self.m.work(len(ordered) + len(flow.starts) + len(self.edges))
        for number, start in enumerate(starts):
            end, excluded = flow.base + 4 * flow.ends[number], own.get(number, ())
            index = bisect_right(ordered, start)
            while index < len(ordered) and ordered[index] < end and ordered[index] in excluded:
                index += 1
            if unread or index < len(ordered) and ordered[index] < end:
                self.open_functions[number] = None if unread else ordered[index]

        def conditions(function):
            """§5: conditions 3 and 4 of a receiver."""
            return (self.exports is not None and self.exports.get(function, 0) <= 1
                    and function not in entered and function not in given)

        # §3: without all the pointers there is no receiver and no value witness.
        if unread:
            return

        for function, slots in witnessed.items():
            roles = {slot.get('role') for slot in slots}
            if (len(roles) != 1 or next(iter(roles)) not in OWN_REGISTERS
                    or any(slot['state'] != 'proven' or slot['tableKind'] != 'valueWitness' for slot in slots)):
                continue
            if function in declared or function in methods or function in beyond or not conditions(function):
                continue
            types = set()  # the `types` of each table, as a whole
            for slot in slots:
                named = self.value_tables.get(int(slot['table'], 16), {}).get('types', ())
                self.m.work(1 + len(named))
                types.add(tuple(named))
            only = next(iter(types)) if len(types) == 1 else ()
            identity = ('type', int(only[0], 16)) if len(only) == 1 else None
            self.witnesses[function] = (OWN_REGISTERS[next(iter(roles))], identity)

        for function, elements in methods.items():
            if len(elements) != 1 or not conditions(function):
                continue
            if function in others or function in pointed:
                continue
            known, element = elements[0]
            if element.get('kind') in (None, 'init'):
                continue
            # An element says `instance` false by leaving it out.
            self.receivers[function] = (known, bool(element.get('instance')))

    # §3 Other entries ----------------------------------------------------------

    def handler_functions(self, flow):
        """The numbers of the functions that the unwind data names a handler table for."""
        found, table = None, None
        excepts = False
        for segment in self.image.segments:
            for name, address, size in segment.sections:
                if name == b'__gcc_except_tab' and size:
                    excepts = True
                if name == b'__unwind_info' and segment.name == b'__TEXT' and table is None:
                    table = (address, size)
        offsets = None if table is None else self.handler_offsets(*table)
        if offsets is None:
            return set(range(len(flow.starts))) if excepts else set()
        starts = [flow.base + 4 * s for s in flow.starts]
        found = set()
        for offset in offsets:
            address = self.image.base + offset
            number = bisect_right(starts, address) - 1
            if number >= 0 and address < flow.base + 4 * flow.ends[number]:
                found.add(number)
        return found

    def handler_offsets(self, address, size):
        image = self.image

        def part(at, length):
            if at + length > size or not image.mapped(address + at, length):
                raise Declined('unwind')
            return image.read(address + at, length)

        try:
            version, = struct.unpack('<I', part(0, 4))
            index, count = struct.unpack('<2I', part(20, 8))
            if version != 1 or not count:
                return None
            entries = part(index, 12 * count)
            low = struct.unpack_from('<I', entries, 8)[0]
            high = struct.unpack_from('<I', entries, 12 * (count - 1) + 8)[0]
            if high < low or (high - low) % 8:
                return None
            self.m.work((high - low) // 8 + 1)
            blob = part(low, high - low)
        except Declined:
            return None
        return [struct.unpack_from('<I', blob, at)[0] for at in range(0, len(blob), 8)]

    def other_entries(self, flow, sites):
        """{function number: why it can be entered at any word}."""
        found: dict = {}
        self.witness_jumps = []  # (index, number): tail calls only if their own rows prove it
        self.passed_counts = True  # §3: in the check of a witness jump the origin `passed` is none
        for index, number in sites:
            form, register, _ = branch_form(flow.words[index])
            if not form.startswith('br') or index in self.edges:
                continue
            regs = flow.sites.get(flow.base + 4 * index, {})
            v = None if register == 31 else regs.get(register)
            low, high = flow.base + 4 * flow.starts[number], flow.base + 4 * flow.ends[number]
            leaves = v is not None and (v[0] == 'import' or v[0] == 'a' and not low <= v[1] < high)
            loaded = v is not None and (v[0] == 'load' or v[0] == 'code' and v[1][0] == 'load')
            if leaves or number not in self.open_functions and (loaded or self.pointer_jump(flow, index, number)):
                self.tails.add(index)
            elif (v is not None and v[0] == 'load' and witness_form(v)
                    and self.frame_released(flow, index, number)):
                self.tails.add(index)
                self.witness_jumps.append((index, number))
            else:
                found.setdefault(number, []).append(('br', index, None if v is None else v[0]))
        for number, start in enumerate(flow.starts):
            for index in range(start, flow.ends[number]):
                op = flow.ops[index]
                if op[0] not in (D.B, D.BL, D.COND):
                    continue
                target = (op[3] - flow.base) // 4
                if not flow.starts[0] <= target < len(flow.words):
                    continue
                into = bisect_right(flow.starts, target) - 1
                if into != number and target != flow.starts[into]:
                    found.setdefault(into, []).append(('middle', index, None))
        for number in self.handler_functions(flow):
            found.setdefault(number, []).append(('handler', None, None))
        return found

    def entry_pointers(self):
        """§3, §5: (slot, what it resolves to) of the pointer slots by which a function is entered."""
        for slot in self.s.pointer_slots():
            found = self.s.resolved(slot)
            if found:
                yield slot, found

    def pointers_unread(self):
        """§3: whether a pointer of the image can be one that is not listed."""
        fixups, image = self.fixups, self.image
        if fixups.failure:
            return True
        if not image.fixup_commands:
            return False
        if fixups.table is None:
            return True
        blob = fixups.blob
        for segment, at in zip(image.segments, fixups.table):
            if not at:
                continue
            if at + 22 > len(blob):
                return True
            _, page_size, form, offset, _, pages = struct.unpack_from('<IHHQIH', blob, at)
            if (at + 22 + 2 * pages > len(blob) or offset != segment.address - image.base
                    or page_size != 0x4000 or form not in (2, 6, 12)):
                return True
            self.m.work(pages)
            for page in range(pages):
                start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
                if start != 0xFFFF and (start & 0x8000 or page * 0x4000 + start + 8
                                        > min((page + 1) * 0x4000, segment.mapped)):
                    return True
        return False

    def pointer_jump(self, flow, index, number):
        """§3: whether the BR takes a pointer that was loaded as a whole."""
        first = flow.starts[number]
        block = index
        while block > first and block not in self.leaders and flow.ops[block - 1][0] not in D.ENDS:
            block -= 1
        self.m.work(index - block + 1)
        register, before = branch_form(flow.words[index])[1], index
        while register != 31:
            before = flow.last_write(register, before, block)
            if before is None:
                return False
            what, effect, _, writeback = flow.ops[before]
            word = flow.words[before]
            if what == D.MOVE and word & 0xFFE0FFE0 == 0xAA0003E0:
                register = (word >> 16) & 31
            elif what != PAC:
                return (what == D.MEMORY and effect.kind == 'load' and not effect.vector
                        and effect.width == 8 and len(effect.registers) <= 2 and register in effect.registers
                        and effect.rn is not None and effect.rn not in (29, 31)
                        and not (writeback and register == effect.rn))
        return False

    def frame_released(self, flow, index, number):
        """§3, witness jumps: the function stores x29 and x30 nowhere, or loads both again, in one
        word, in the 16 words before the BR, with no branch, call or return between."""
        first, end = flow.starts[number], flow.ends[number]
        self.m.work(end - first)

        def stores(i):
            what, effect, _, _ = flow.ops[i]
            return (what == D.MEMORY and effect.kind != 'load' and not effect.vector
                    and (29 in effect.registers or 30 in effect.registers))

        if not any(stores(i) for i in range(first, end)):
            return True
        for i in range(index - 1, max(index - 17, first - 1), -1):
            what, effect, _, _ = flow.ops[i]
            word = flow.words[i]
            if what in D.ENDS or what in (D.BL, D.BLR) or branch_form(word) is not None:
                return False
            if what == D.MEMORY and effect.kind == 'load' and not effect.vector \
                    and {29, 30} <= set(effect.registers):
                return True
        return False

    # §5.2 What the callers pass --------------------------------------------------

    def entry_points(self):
        """§5.2 condition 2: the address of `LC_MAIN`'s entry, and whether there is `LC_UNIXTHREAD`
        or `LC_ROUTINES_64`."""
        data, position = self.image.data, 32
        entries, thread = set(), False
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == 0x80000028 and size >= 16:
                entries.add(self.image.base + struct.unpack_from('<Q', data, position + 8)[0])
            thread = thread or command in (0x5, 0x1A)
            position += size
        return entries, thread

    def word_led(self, candidates):
        """§5.2 condition 3: the candidates that a signed 32-bit word outside the code leads to."""
        found: set = set()
        image = self.image
        raw = self.s.f.targets.sections.raw
        for segment in image.segments:
            for (name, _, _), (address, size, flags) in zip(segment.sections, raw[id(segment)]):
                typeref = name == b'__swift5_typeref'
                if flags & F.INSTRUCTIONS and not typeref:
                    continue
                # They say where functions start and end for the unwinder, which calls none of these starts.
                if segment.name == b'__TEXT' and name in (b'__unwind_info', b'__eh_frame'):
                    continue
                end = min(address + size, segment.address + segment.mapped)
                start = address if typeref else address + -address % 4
                if start + 4 > end or not image.mapped(start, end - start):
                    continue
                step = 1 if typeref else 4
                self.m.work((end - start) // step)
                blob = image.read(start, end - start)
                for at in range(0, len(blob) - 3, step):
                    value = int.from_bytes(blob[at:at + 4], 'little', signed=True)
                    for target in ((start + at + value) & MASK, (image.base + value) & MASK):
                        if target in candidates:
                            found.add(target)
        return found

    def passes(self, flow):
        """§5.2: {(start of an internal function, register): what is passed}."""
        entries, thread = self.entry_points()
        if self.exports is None or self.unread or thread:
            return {}
        starts = [flow.base + 4 * start for start in flow.starts]
        internal: dict = {}  # f: [(address of the call, number of its function)]
        for number, f in enumerate(starts):
            sources = self.branches_to.get(f)
            if (not sources or f in self.declared or f in self.pointed or f in self.given
                    or self.exports.get(f) or f in entries):
                continue
            calls = []
            for source in sources:
                self.m.work(1)
                index = (source - flow.base) // 4
                caller = bisect_right(flow.starts, index) - 1
                if (caller < 0 or not 0 <= index < len(flow.words) or caller in self.other
                        or source not in flow.calls):
                    break
                calls.append((source, caller))
            else:
                internal[f] = calls
        for f in self.word_led(internal):
            del internal[f]

        values: dict = {}
        dependents: dict = {}
        for f, calls in internal.items():
            for register in PASSED_REGISTERS:
                self.m.work(len(calls))
                value = None
                for source, caller in calls:
                    term = flow.calls[source].get(register)
                    given = self.passed_term(term, starts[caller], internal)
                    if given[0] == 'from':
                        dependents.setdefault(given[1], []).append((f, register))
                    else:
                        value = join(value, given)
                values[f, register] = value
        pending = [node for node, value in values.items() if value is not None]
        while pending:
            node = pending.pop()
            for user in dependents.get(node, ()):
                self.m.work(1)
                value = join(values[user], values[node])
                if value != values[user]:
                    values[user] = value
                    pending.append(user)
        return {node: value for node, value in values.items() if value is not None and value != NOTHING}

    def passed_term(self, term, function, internal):
        """§5.2: what one call gives for a register that holds `term`; ('from', node) hands on."""
        if term is None or marked_within(term) or any(True for _ in words_of(term)):
            return NOTHING
        tag = term[0]
        if tag == 'a' and term[1] in self.witness_tables:
            return 'tables', frozenset({term[1]})
        if tag == 'witness':
            return 'witness',
        if tag == 'metadata':
            return a_type(term[1])
        if tag == 'object' and term[1] is not None and term[1][0] == 'type':
            return 'objects', frozenset({(term[1][1], True)})
        if tag == 'load':
            held = self.generic_argument(term, function)
            if held:
                return ('witness',) if held == 'witness' else a_type(None)
        if tag == 'arg':
            register = term[1]
            receiver = self.receivers.get(function)
            if register == 20 and receiver:
                return 'objects' if receiver[1] else 'types', frozenset({(receiver[0], False)})
            own, identity = self.own_metadata(term, function)
            if own:
                return a_type(identity)
            if function in internal and register in PASSED_REGISTERS:
                return 'from', (function, register)
        return NOTHING

    def passed_in(self, term, function):
        """What is passed in r when `term` is `arg(r)` without a mark, else NOTHING."""
        if term is None or term[0] != 'arg' or mark_of(term) is not None:
            return NOTHING
        return self.passed.get((function, term[1]), NOTHING)

    @staticmethod
    def elements(value):
        """The set of a value as [(identity, exact)], and whether it has `other`."""
        if value[1] is None:
            return [], True
        return [(('type', address), exact) for address, exact in sorted(value[1])], False

    def rule_class_passed_object(self, t, function):
        u = isa_load(t)
        if u is not None and not self.other_mark(t):
            value = self.passed_in(u, function)
            if value[0] == 'objects':
                return 'passedObject', ('set', *self.elements(value))

    def rule_class_passed_type(self, t, function):
        value = self.passed_in(t, function)
        if value[0] == 'types':
            elements, other = self.elements(value)
            if not other and elements and all(self.class_of(identity) for identity, _ in elements):
                return 'passedType', ('set', elements, other)

    def rule_value_passed_type(self, t, function):
        if t[0] == 'load' and t[2] == -8 and (mark_of(t) is None or self.rule_value_pointer_auth(t, function)):
            value = self.passed_in(t[1], function)
            if value[0] == 'types':
                return 'passedType', ('set', *self.elements(value))

    def rule_witness_passed_table(self, t, function):
        value = self.passed_in(t, function)
        if value[0] == 'tables':
            return 'passedTable', ('set', [(address, False) for address in sorted(value[1])], False)
        if value[0] == 'witness':
            return 'passedTable', ('set', [], True)

    def indicated(self, v, regs):
        """§4: the offset of a call that has the form of a value witness call, or None."""
        if v[0] != 'load' or v[1][0] != 'load':
            return None
        t, offset = v[1], v[2]
        m = t[1]
        if t[2] != -8 or m[0] not in ('arg', 'load', 'word') or offset not in VALUE_ROLES:
            return None
        mark = mark_of(t)
        if mark is not None and mark != ('DA', ('blend', ('plus', m, -8), VALUE_DIVERSITY)):
            return None
        register = OWN_REGISTERS.get(VALUE_ROLES[offset])
        return offset if register is not None and regs.get(register) == m else None

    # §4 The table: one function for each rule -----------------------------------

    def class_of(self, identity):
        """Whether `metadata(T)` is of a class."""
        if identity is None:
            return False
        if identity[0] == 'symbol':
            return identity[1].endswith('CMa')
        return self.types.get(identity[1], {}).get('kind') == 'class'

    def rule_class_address(self, t, function):
        if t[0] == 'metadata' and self.class_of(t[1]):
            return 'address', t[1]

    def isa_marked(self, t):
        """An isa mark on the load of u."""
        u = isa_load(t)
        return u is not None and mark_of(t) == ('DA', ('blend', u, ISA_DIVERSITY))

    def other_mark(self, t):
        return mark_of(t) is not None and not self.isa_marked(t)

    def rule_class_allocation(self, t, function):
        u = isa_load(t)
        if u is not None and u[0] == 'object' and self.class_of(u[1]) and not self.other_mark(t):
            return 'allocation', u[1]

    def rule_class_receiver_type(self, t, function):
        found = self.receivers.get(function)
        if found and not found[1] and t == ('arg', 20):
            return 'receiverType', ('type', found[0])

    def rule_class_receiver(self, t, function):
        found = self.receivers.get(function)
        if found and found[1] and isa_load(t) == ('arg', 20) and not self.other_mark(t):
            return 'receiver', ('type', found[0])

    def rule_class_isa_auth(self, t, function):
        if self.isa_marked(t):
            return 'isaAuth', None

    def rule_class_isa_mask(self, t, function):
        if t[0] == 'isa' and not self.other_mark(t):
            return 'isaMask', None

    def class_kind(self, t, function):
        for rule in (self.rule_class_address, self.rule_class_allocation, self.rule_class_receiver_type,
                     self.rule_class_receiver, self.rule_class_passed_object, self.rule_class_passed_type,
                     self.rule_class_isa_auth, self.rule_class_isa_mask):
            found = rule(t, function)
            if found:
                return found
        return None

    def rule_value_metadata(self, t, function):
        if t[0] == 'load' and t[2] == -8:
            m = t[1]
            if m[0] == 'metadata':
                return 'metadata', m[1]
            if self.class_kind(m, function):
                return 'metadata', None

    def own_metadata(self, m, function):
        """§5.1: (whether m is the own metadata of a value witness, T or None)."""
        found = self.witnesses.get(function)
        if found and m == ('arg', found[0]):
            return True, found[1]
        return False, None

    def generic_arguments(self, identity):
        """§5.1: what each word from byte 16 of metadata of T holds, as far as it is certain."""
        if identity is None or identity[0] != 'type':
            return ()
        found = self.argument_memo.get(identity[1])
        if found is None:
            found = self.argument_memo[identity[1]] = self.read_arguments(identity[1])
        return found

    def read_arguments(self, address):
        known = self.s.types.get(address, {})
        context = known.get('generic')
        if known.get('kind') not in ('struct', 'enum') or context is None:
            return ()
        parameters, requirements = context.get('parameters', []), context.get('requirements', [])
        self.m.work(len(parameters) + len(requirements))
        if any(parameter['kind'] != 'type' for parameter in parameters):
            return ()
        held = ['metadata' for parameter in parameters if parameter.get('key')]
        for requirement in requirements:
            if requirement.get('declined') == 'objcProtocolReference':
                continue
            protocol = requirement.get('protocol', {})
            if 'declined' in requirement or 'declined' in protocol:
                return ()
            if requirement['kind'] == 'conformance' and requirement.get('key'):
                held.append('witness')
        return tuple(held)

    def generic_argument(self, t, function):
        """§5.1: 'metadata', 'witness' or None."""
        if t[0] != 'load' or t[2] < 16 or t[2] % 8:
            return None
        m = t[1]
        if m[0] == 'metadata':
            identity = m[1]
        else:
            identity = self.own_metadata(m, function)[1]
        held = self.generic_arguments(identity)
        index = (t[2] - 16) // 8
        return held[index] if index < len(held) else None

    def rule_value_own_metadata(self, t, function):
        if t[0] == 'load' and t[2] == -8:
            own, identity = self.own_metadata(t[1], function)
            if own:
                return 'ownMetadata', identity

    def rule_value_generic_argument(self, t, function):
        if t[0] == 'load' and t[2] == -8 and self.generic_argument(t[1], function) == 'metadata':
            return 'genericArgument', None

    def rule_witness_generic_argument(self, t, function):
        if self.generic_argument(t, function) == 'witness':
            return 'genericArgument', None

    def rule_value_pointer_auth(self, t, function):
        if t[0] == 'load' and t[2] == -8 and mark_of(t) == ('DA', ('blend', ('plus', t[1], -8), VALUE_DIVERSITY)):
            return 'pointerAuth', None

    def rule_witness_address(self, t, function):
        if t[0] == 'a' and t[1] in self.witness_tables:
            return 'address', None

    def rule_witness_runtime(self, t, function):
        if t == ('witness',):
            return 'runtime', None

    def table_kind(self, t, function):
        """(table, basis, T) or None."""
        found = self.class_kind(t, function)
        if found:
            return ('class', *found)
        for table, rule in (('valueWitness', self.rule_value_metadata),
                            ('valueWitness', self.rule_value_own_metadata),
                            ('valueWitness', self.rule_value_generic_argument),
                            ('valueWitness', self.rule_value_passed_type),
                            ('valueWitness', self.rule_value_pointer_auth),
                            ('protocolWitness', self.rule_witness_address),
                            ('protocolWitness', self.rule_witness_runtime),
                            ('protocolWitness', self.rule_witness_generic_argument),
                            ('protocolWitness', self.rule_witness_passed_table)):
            found = rule(t, function)
            if found:
                return (table, *found)
        return None

    @staticmethod
    def rule_unproven(t):
        if t == ('arg', 20) or t[0] == 'load' and t[1] == ('arg', 20) and t[2] == 0:
            return 'receiverNotProven'
        return 'untypedTable'

    # §5.3 The convention of a value witness call --------------------------------

    def evidence(self, flow):
        """§5.3: per function, the values that it uses as metadata and those it sizes a block by, and
        where it does so."""
        self.flow = flow
        self.graphs: dict = {}  # number: (successors of each word, words on a cycle)
        self.reach: dict = {}  # (function, value): what condition "every path" needs
        # function: [((term, calls), 'used' or 'sized', index of the word, counts towards the ends)]
        uses: dict = {}
        for place, held in flow.used.items():
            number = bisect_right(flow.starts, (place - flow.base) // 4) - 1
            function = flow.base + 4 * flow.starts[number]
            for found in held:
                uses.setdefault(function, []).append((found, 'used', (place - flow.base) // 4, True))
        found = [(key, 'sized', held, True) for key, held in flow.stacked.items()]
        found += [(key, *held) for key, several in flow.walked.items() for held in several]
        for (function, place), kind, (term, came), ends in found:
            if kind == 'sized':
                if not (term[0] == 'load' and term[1][0] == 'load' and term[1][2] == -8):
                    continue
                term = term[1][1]
            uses.setdefault(function, []).append(((term, came), kind, (place - flow.base) // 4, ends))
        # By the shape of the term; a register whose term has itself a mark shows no use.
        self.uses: dict = {}  # (function, shape): [(term, calls, kind, index, counts towards the ends)]
        for function, several in uses.items():
            for (term, came), kind, index, ends in several:
                if mark_of(term) is None:
                    self.uses.setdefault((function, shape(term)), []).append((term, came, kind, index, ends))

    def stable(self, term, came, function, place):
        """§5.3: whether the loads of `term` are out of metadata at this site, where they give one value
        however often they run."""
        if term[0] in ('arg', 'stackArg', 'metadata', 'word'):  # a word: its caller asks whether it is once
            return True
        if term[0] != 'load' or mark_of(term) is not None:
            return False
        m = term[1]
        # A term counts as metadata when it has an origin here; a use on some path is not enough.
        return (self.origin(m, came, function, place, False)[0] is not None
                and self.stable(m, came, function, place))

    def same_value(self, m, came, function, place):
        """§5.3: whether `m` is one value wherever the function has it."""
        if any(not self.once(p, function) for p in words_of(m)):
            return False
        if shape(m)[0][0] == 'metadata' and len(came) != 1:  # which call gave it, or which address
            return False
        if m[0] in ('arg', 'stackArg', 'metadata', 'word'):
            return True
        if m[0] != 'load' or mark_of(m) is not None:
            return False
        return self.once(m[3], function) or self.stable(m, came, function, place)

    def uses_of(self, m, came, function, place):
        """§5.3: the uses of the value of `m`."""
        called = shape(m)[0][0] == 'metadata'
        for term, other, kind, index, ends in self.uses.get((function, shape(m)), ()):
            if called and other != came:  # two calls that give one term can give two types
                continue
            if term != m and not (self.stable(m, came, function, place)
                                  and self.stable(term, other, function, place)):
                continue
            yield kind, index, ends

    def graph(self, number):
        """§3: the successors of each word of a function, None for an end, and the words on a cycle."""
        found = self.graphs.get(number)
        if found is not None:
            return found
        flow = self.flow
        first, end, base = flow.starts[number], flow.ends[number], flow.base
        self.m.work(end - first)
        after: dict = {}
        for i in range(first, end):
            what = flow.ops[i][0]
            if i in self.edges:
                targets = [(t - base) // 4 for t in self.edges[i][1]]
            else:
                targets = []
                if what == D.B or what == D.COND:
                    target = (flow.ops[i][3] - base) // 4
                    targets.append(None if what == D.B and target == first else target)
                if what not in D.NO_PASS:
                    targets.append(i + 1)
            # A return, a tail call, a word without a successor, a branch that nothing follows.
            after[i] = [t if t is not None and first <= t < end else None for t in targets] or [None]
        # Tarjan's components: a word is on a cycle when its component has another word, or itself.
        index: dict = {}
        low: dict = {}
        stack: list = []
        on: set = set()
        cyclic: set = set()
        for root in range(first, end):
            if root in index:
                continue
            walk = [(root, iter(after[root]))]
            index[root] = low[root] = len(index)
            stack.append(root)
            on.add(root)
            while walk:
                i, following = walk[-1]
                for j in following:
                    if j is None:
                        continue
                    if j == i:
                        cyclic.add(i)
                    if j not in index:
                        index[j] = low[j] = len(index)
                        stack.append(j)
                        on.add(j)
                        walk.append((j, iter(after[j])))
                        break
                    if j in on:
                        low[i] = min(low[i], index[j])
                else:
                    walk.pop()
                    if walk:
                        low[walk[-1][0]] = min(low[walk[-1][0]], low[i])
                    if low[i] == index[i]:
                        component = []
                        while True:
                            component.append(stack.pop())
                            on.discard(component[-1])
                            if component[-1] == i:
                                break
                        if len(component) > 1:
                            cyclic.update(component)
        self.graphs[number] = after, cyclic
        return after, cyclic

    def once(self, p, function):
        """§3: whether the load word at `p` of the function runs at most once."""
        flow = self.flow
        number = bisect_right(flow.starts, (function - flow.base) // 4) - 1
        index = (p - flow.base) // 4
        if not flow.starts[number] <= index < flow.ends[number] or (function, p) in flow.taken:
            return False
        return index not in self.graph(number)[1]

    def on_every_path(self, uses, ending, function, place):
        """§5.3, uses: every path from the start to `place` goes through a use of the value, or every
        path from `place` to an end does, before any other call."""
        flow = self.flow
        number = bisect_right(flow.starts, (function - flow.base) // 4) - 1
        first, site = flow.starts[number], (place - flow.base) // 4
        after, _ = self.graph(number)
        found = self.reach.get((function, uses, ending))
        if found is None:
            self.m.work(2 * len(after))
            every, around, pending = {first}, {first}, [first]
            while pending:  # what is reached at all
                for j in after[pending.pop()]:
                    if j is not None and j not in every:
                        every.add(j)
                        pending.append(j)
            pending = [first]
            while pending:  # what is reached around the uses
                i = pending.pop()
                if i in uses:
                    continue
                for j in after[i]:
                    if j is not None and j not in around:
                        around.add(j)
                        pending.append(j)
            before: dict = {}
            for i, targets in after.items():
                for j in targets:
                    before.setdefault(j, []).append(i)
            # The words from which an end or another call is reached around the uses.
            pending = [i for i in after if i not in ending
                       and (None in after[i] or flow.ops[i][0] in (D.BL, D.BLR))]
            missed = set(pending)
            while pending:
                for i in before.get(pending.pop(), ()):
                    if i not in missed and i not in ending:
                        missed.add(i)
                        pending.append(i)
            found = self.reach[function, uses, ending] = every, around, missed
        every, around, missed = found
        if site in every and site not in around:
            return True
        return all(j is not None and j not in missed for j in after[site])

    def origin(self, m, came, function, place, signed):
        """§5.3 (b): (the origin or None, whether the function sizes a block by `m`)."""
        covered = used = sized = False
        once = self.same_value(m, came, function, place)
        if once:
            found = list(self.uses_of(m, came, function, place))
            used = any(kind == 'used' for kind, _, _ in found)
            sized = any(kind == 'sized' for kind, _, _ in found)
            covered = bool(found) and self.on_every_path(
                frozenset(index for _, index, _ in found), frozenset(index for _, index, ends in found if ends),
                function, place)
        sized = sized and covered
        if m[0] == 'metadata':
            return 'metadata', sized
        if self.own_metadata(m, function)[0]:
            return 'ownMetadata', sized
        if self.generic_argument(m, function) == 'metadata':
            return 'genericArgument', sized
        if self.passed_counts and self.passed_in(m, function)[0] == 'types':
            return 'passed', sized
        if covered:
            return 'typeParameter' if used else 'stackSize', sized
        # arm64e: the table in front of `m` is authenticated, or the call would not be looked at.
        return 'signedTable' if signed and once else None, sized

    def convention(self, v, regs, came, form, target_register, k, function, place):
        """(convention or None, conventionReason or None) of a call of `v`; None when `v` is no
        value witness call."""
        if v is None or v[0] != 'load' or v[1][0] != 'load' or v[1][2] != -8:
            return None
        t, offset = v[1], v[2]
        m = t[1]
        role = VALUE_ROLES.get(offset)
        register = OWN_REGISTERS.get(role)
        if register is None:
            return None, 'slotNotAFunction'
        signed = struct.unpack_from('<I', self.image.data, 8)[0] & 0xFFFFFF == 2
        mark = mark_of(t)
        expected = ('DA', ('blend', ('plus', m, -8), VALUE_DIVERSITY)) if signed else None
        if signed and (not form.startswith(('blraa', 'braa')) or k != ROLE_DISCRIMINATORS.get(offset)):
            return None, 'slotNotAFunction'
        if mark != expected:
            return None, 'typeNotProven'
        came_type = came.get(register, frozenset())
        origin, sized = self.origin(m, calls_of(came_type), function, place, signed)
        if origin is None:
            return None, 'typeNotProven'
        held = regs.get(register)
        if held is None or mark_of(held) is not None or (held != m and not (
                m[0] == 'load' and shape(held) == shape(m) and all(self.once(p, function) for p in words_of(m))
                and self.stable(m, calls_of(came_type), function, place)
                and self.stable(held, calls_of(came_type), function, place))):
            return None, 'typeNotPassed'
        came_target = came.get(target_register, frozenset())
        root = m
        while root[0] == 'load':
            root = root[1]
        if root[0] == 'metadata':  # equal terms can be two types: one call, by its place, or one address
            sources = [{x[:2] for x in c if x[0] in ('result', 'address')} for c in (came_target, came_type)]
            if sources[0] != sources[1] or len(sources[0]) != 1:
                return None, 'typeNotPassed'
        source = self.metadata_from(m, came_type)
        if source is None:
            return None, 'typeNotProven'
        kept = []
        for entry in came_target | came_type:
            if entry[0] == 'reload':
                _, d, load, stores, term = entry
                value = 'target' if term == v else 'table' if term == t else 'type' if term == m else None
                if value:
                    kept.append({'value': value, 'slot': d, 'load': hexadecimal(load),
                                 'stores': [hexadecimal(a) for a in sorted(stores)]})
        # One entry for each value, load and slot, in the order of the numbers.
        found: dict = {}
        for x in kept:
            key = int(x['load'], 16), x['slot'], ('target', 'table', 'type').index(x['value'])
            stores = set(x['stores']) | set(found.get(key, {}).get('stores', ()))
            found[key] = {**x, 'stores': sorted(stores, key=lambda a: int(a, 16))}
        kept = [found[key] for key in sorted(found)]
        found = {'role': role, 'origin': origin, 'register': register, 'metadataFrom': source, 'kept': kept}
        if sized:
            found['stackSize'] = True
        return found, None

    def metadata_from(self, m, came):
        """§5.3: the one source of `m`: the root and the offsets of the loads from it to `m`."""
        offsets, root = [], m
        while root[0] == 'load':
            offsets.append(root[2])
            root = root[1]
        offsets.reverse()
        if root[0] == 'word':
            return {'root': 'word', 'address': hexadecimal(root[1]), 'index': root[2], 'loads': offsets}
        if root[0] == 'stackArg':
            return {'root': 'stackArgument', 'slot': root[1], 'loads': offsets}
        if root[0] == 'arg':
            return {'root': 'argument', 'register': root[1], 'loads': offsets}
        if root[0] == 'metadata':
            results = sorted({x[2] for x in came if x[0] == 'result'})
            if results:
                return {'root': 'result', results[0][0]: results[0][1], 'loads': offsets}
            addresses = sorted({x[1] for x in came if x[0] == 'address'})
            address = addresses[0] if addresses else self.metadata_addresses.get(root[1])
            if address is not None:
                return {'root': 'address', 'address': hexadecimal(address), 'loads': offsets}
        elif root[0] == 'a':
            return {'root': 'address', 'address': hexadecimal(root[1]), 'loads': offsets}
        self.unsourced.append(m)
        return None

    # §4 The stated table and the three checks

    def stated_table(self, table, basis, identity, t):
        """(entry, {offset: slot}) or None."""
        entry = None
        if table == 'protocolWitness':
            if basis == 'address':
                entry = self.witness_tables[t[1]][1]
        elif identity is not None and identity[0] == 'type':
            if table == 'class':
                tables = self.class_tables.get(identity[1], [])
                found = ([e for e in tables if e['kind'] == 'class']
                         or [e for e in tables if e['kind'] == 'runtimeClass'])
                entry = found[0] if found else None
            else:
                known = self.types.get(identity[1], {})
                if known.get('kind') in ('struct', 'enum') and 'valueWitnessTable' in known:
                    entry = self.value_tables.get(int(known['valueWitnessTable'], 16))
        if entry is None or entry['state'] != 'proven':
            return None
        key = int(entry['address'], 16), entry['kind']
        if key in self.partial:
            return None
        return entry, self.slots.get(key, {})

    def check_no_slot(self, table, stated, offset):
        if offset % 8 or table == 'valueWitness' and offset not in VALUE_ROLES:
            return True
        if stated is None:
            return False
        role = stated[1].get(offset, {}).get('role')
        if table == 'class':
            return role not in METHOD_ROLES
        if table == 'valueWitness':
            return role not in VALUE_ROLES.values()
        return role in (None, 'conformanceDescriptor')

    @staticmethod
    def check_record(stated, offset, coded):
        slot = None if stated is None else stated[1].get(offset)
        if slot is None or slot['content'] != 'function':
            return False
        return ('asyncRecord' in slot) != coded

    def check_discriminator(self, stated, offset, k):
        if not self.arm64e or k is None or stated is None or stated[0]['kind'] == 'runtimeClass':
            return False
        at = int(stated[0]['address'], 16) + offset
        if self.s.resolved(at) is None:
            return False
        if not self.signing_chain(at):
            return True
        value = int.from_bytes(self.image.read(at, 8), 'little')
        return not value >> 63 or not value >> 48 & 1 or (value >> 32) & 0xFFFF != k

    def signing_chain(self, slot):
        """Whether the chain of this pointer slot has the arm64e format, the one that authenticates."""
        table = getattr(self.fixups, 'table', None)  # opcode fixups have none
        if table is None:
            return False
        at = table[self.image.segments.index(self.image.segment_of(slot, 8))]
        return struct.unpack_from('<H', self.fixups.blob, at + 6)[0] == 12

    # §5 base

    @staticmethod
    def base_keys(table, basis, identity):
        stated = basis in ('receiver', 'receiverType', 'allocation', 'address', 'metadata', 'ownMetadata')
        if not stated or identity is None:
            return {'baseReason': 'notStated'}, None, False
        exact = basis not in ('receiver', 'receiverType')
        if identity[0] == 'symbol':
            return {'baseSymbol': identity[1], 'exact': exact}, identity, exact
        return {'base': hexadecimal(identity[1]), 'exact': exact}, identity, exact

    # §6 Targets, closed and open

    def prepare_hierarchy(self):
        imports = set()
        for slot in self.s.pointer_slots():
            found = self.s.resolved(slot)
            if found and found[0] == 'import':
                imports.add(found[1])
        self.hierarchy_open = any(
            t['state'] == 'unknown' or t.get('chainBroken')
            or 'outside' in t and t['outside'] not in imports and not t['outside'].startswith('So')
            for tables in self.class_tables.values() for t in tables)
        self.hierarchy_open = self.hierarchy_open or any(
            s['name'] in ('__swift5_types', '__swift5_types2')
            and (s.get('declined') or s.get('read', 0) < s.get('records', 0))
            for s in self.slot_document['sections'])
        self.families: dict = {}  # K: K and every class whose chain holds it
        for c, chain in self.chains.items():
            self.m.work(1 + len(chain))
            self.families.setdefault(c, set()).add(c)
            for above in chain:
                self.families.setdefault(above, set()).add(c)

    def exported(self, address):
        if self.exports is None:
            return True
        found = self.exported_memo.get(address)
        if found is None:
            at = [address] + [int(a, 16) for a in self.types.get(address, {}).get('metadata', ())]
            at += self.accessor_of.get(address, [])
            at += [int(t['address'], 16) for t in self.class_tables.get(address, ()) if t['kind'] == 'class']
            found = self.exported_memo[address] = any(self.exports.get(a) for a in at)
        return found

    def family(self, identity, exact):
        return [identity] if exact else sorted(self.families.get(identity, {identity}))

    def shared_record(self, address):
        """Whether the runtime may use a metadata record that is not this image's: it makes that of a generic
        type, and keeps one for all images of a type that comes from C."""
        traits = self.s.types.get(address, {}).get('traits', ())
        return 'generic' in traits or 'foreignInitialization' in traits

    def candidates(self, table, identity, exact, stated, offset):
        """(slots, whether a candidate table is made at run time, whether a table is unknown)."""
        slots, runtime, unknown = [], False, False
        local = identity is not None and identity[0] == 'type'
        if table == 'class':
            if local:
                for c in self.family(identity[1], exact):
                    tables = self.class_tables.get(c, [])
                    self.m.work(1 + len(tables))
                    unknown = unknown or not tables
                    for entry in tables:
                        runtime = runtime or entry['kind'] == 'runtimeClass' or bool(entry.get('provisional'))
                        if entry['state'] != 'proven':
                            unknown = True
                            continue
                        slots.append(self.slots.get((int(entry['address'], 16), entry['kind']), {}).get(offset))
        elif stated is not None and (table == 'protocolWitness' or local and exact):
            runtime = bool(stated[0].get('provisional'))
            if table == 'valueWitness':
                runtime = runtime or self.shared_record(identity[1]) or any(
                    self.shared_record(int(address, 16)) for address in stated[0].get('types', ()))
            slots.append(stated[1].get(offset))
        return slots, runtime, unknown

    @staticmethod
    def targets(slots):
        functions, imports, unproven = set(), set(), False
        for slot in slots:
            if slot is None or slot['state'] != 'proven':
                unproven = True
            elif slot['content'] == 'function':
                functions.add(int(slot['function'], 16))
            elif slot['content'] == 'import':
                imports.add(slot['symbol'])
            else:
                unproven = True
        return [hexadecimal(a) for a in sorted(functions)] + sorted(imports), bool(imports), unproven

    @staticmethod
    def open_runtime_table(basis, runtime):
        return basis == 'runtime' or runtime

    @staticmethod
    def open_outside_image(identity, imported):
        return identity is not None and identity[0] == 'symbol' or imported

    @staticmethod
    def open_candidate_unknown(slots, unknown, unproven):
        return not slots or unknown or unproven

    def open_hierarchy_unknown(self, exact, identity):
        return identity is not None and not exact and self.hierarchy_open

    def open_exported_class(self, exact, identity):
        return (identity is not None and not exact and identity[0] == 'type'
                and any(self.exported(c) for c in self.family(identity[1], False)))

    def passed_elements(self, table, basis, identity, t):
        """§5.2: the base keys, [(identity, exact, stated table)] and whether something is unknown."""
        _, found, other = identity
        self.m.work(len(found))
        if table == 'protocolWitness':
            elements = [(None, True, self.stated_table(table, 'address', None, ('a', address)))
                        for address, _ in found]
            return ({'baseReason': 'notStated'} if other else {}), elements, other
        elements = [(element, exact, self.stated_table(table, basis, element, t)) for element, exact in found]
        if other or not found:
            keys = {'baseReason': 'notStated'}
        else:
            exact = all(exact for _, exact in found)
            named = [hexadecimal(element[1]) for element, _ in found]
            keys = ({'base': named[0], 'exact': exact} if len(named) == 1
                    else {'bases': named, 'exact': exact})
        return keys, elements, other

    def gives(self, table, identity, exact, stated, offset):
        """§6: whether an element of a passed set gives all its candidates."""
        def has(slot):
            return slot is not None and slot['state'] == 'proven' and slot['content'] in ('function', 'import')

        if table == 'class':
            for c in self.family(identity[1], exact):
                tables = self.class_tables.get(c, [])
                self.m.work(1 + len(tables))
                if not any(entry['kind'] in ('class', 'runtimeClass') and entry['state'] == 'proven'
                           and has(self.slots.get((int(entry['address'], 16), entry['kind']), {}).get(offset))
                           for entry in tables):
                    return False
            return True
        if table == 'valueWitness' and (self.class_of(identity) or not exact):
            return False
        return stated is not None and has(stated[1].get(offset))

    def closed(self, table, basis, elements, other, offset):
        """(targets, openReason or None) of the elements [(identity, exact, stated table)]."""
        slots, runtime, unknown = [], False, False
        for identity, exact, stated in elements:
            found, made, lacking = self.candidates(table, identity, exact, stated, offset)
            slots += found
            runtime = runtime or made
            unknown = unknown or lacking or basis in PASSED_BASES and not self.gives(
                table, identity, exact, stated, offset)
        self.m.work(len(slots))
        targets, imported, unproven = self.targets(slots)
        for reason, holds in (
                ('baseUnknown', lambda: table in ('class', 'valueWitness') and other),
                ('runtimeTable', lambda: self.open_runtime_table(basis, runtime)
                                         or basis == 'passedTable' and other),
                ('outsideImage', lambda: any(self.open_outside_image(identity, False)
                                             for identity, _, _ in elements) or imported),
                ('candidateUnknown', lambda: self.open_candidate_unknown(slots, unknown, unproven)),
                ('hierarchyUnknown', lambda: any(self.open_hierarchy_unknown(exact, identity)
                                                 for identity, exact, _ in elements)),
                ('exportedClass', lambda: any(self.open_exported_class(exact, identity)
                                              for identity, exact, _ in elements))):
            if holds():
                return targets, reason
        return targets, None

    # §7 Self, error and record

    @staticmethod
    def rule_self(table, basis, t, x20):
        if table != 'class' or x20 is None:
            return False
        u = isa_load(t)
        if u is not None:
            return x20 == u
        return basis in ('receiverType', 'passedType') and x20 == t

    @staticmethod
    def rule_error_cleared(x21):
        return x21 == ('zero',)

    def rule_error_tested(self, flow, index, number, form):
        if not form.startswith('blr'):
            return False
        for i in range(index + 1, flow.ends[number]):
            if i in self.leaders:
                return False
            what, _, writes, _ = flow.ops[i]
            word = flow.words[i]
            if what == D.COND and word & 0xFE000000 == 0xB4000000 and word & 31 == 21:
                return True
            if what in (D.BL, D.BLR, D.REFUSED) or what in D.ENDS or 21 in writes:
                return False
            self.m.work(1)
        return False

    @staticmethod
    def rule_record(v, form):
        if v is None or v[0] != 'code':
            return None
        return 'async' if form.startswith('br') else 'coroutine'

    # §8 Document ----------------------------------------------------------------

    def loads(self, term):
        """The loads of a term, the innermost first, as (address, offset)."""
        if term is None:
            return []
        if term[0] == 'load':
            return self.loads(term[1]) + [(term[3], term[2])]
        if term[0] == 'isa':
            return self.loads(term[1]) + [(term[2], 0)]
        if term[0] in ('plus', 'blend', 'half', 'offset', 'code'):
            return self.loads(term[1])
        return []

    def row(self, flow, index, number, other):
        place = flow.base + 4 * index
        function = flow.base + 4 * flow.starts[number]
        form, target_register, modifier = branch_form(flow.words[index])
        row = {'address': hexadecimal(place), 'function': hexadecimal(function), 'form': form}
        if number in other:
            row.update(state='unknown', reason='otherEntry')
            return row
        if index in self.jumps:
            table, targets, _ = self.jumps[index]
            if table not in self.case_names:
                self.case_names[table] = [hexadecimal(a) for a in targets]
            row.update(state='jumpTable', jumpTable=hexadecimal(table), targets=self.case_names[table])
            return row
        switch = index in self.open_switches
        if index in self.tails:
            row['tailCall'] = True
        regs = flow.sites.get(place, {})
        v = None if target_register == 31 else regs.get(target_register)
        if v is not None:  # §3: a `word`, or a table that is one, is nothing known to a call
            given = v[1] if v[0] == 'code' else v
            if given[0] == 'word' or given[0] == 'load' and given[1][0] == 'word':
                v = None
        coded = v is not None and v[0] == 'code'
        given = v[1] if coded else v
        t = given[1] if given is not None and given[0] == 'load' else None

        held = None if modifier is None else regs.get(modifier)
        k = held[2] if held is not None and held[0] == 'blend' else None
        row['discriminator'] = k

        proven, basis = None, None
        if switch:
            row.update(state='unknown', reason='tableExtent')
        elif v is None:
            row.update(state='unknown', reason='untracked')
        elif v[0] == 'import':
            row.update(state='notSlot', reason='importPointer', symbol=v[1])
        elif v[0] == 'a':
            row.update(state='notSlot', reason='constantTarget', target=hexadecimal(v[1]))
        elif t is None:
            row.update(state='unknown', reason='noTable')
        else:
            found = self.table_kind(t, function)
            if found is None:
                offset = self.indicated(v, regs)
                if offset is None:
                    row.update(state='unknown', reason=self.rule_unproven(t))
                else:
                    row.update(state='indicated', table='valueWitness', basis='metadataPassed', offset=offset)
            else:
                table, basis, identity = found
                offset = given[2]
                if basis in PASSED_BASES:
                    keys, elements, other = self.passed_elements(table, basis, identity, t)
                else:
                    keys, base, exact = self.base_keys(table, basis, identity)
                    elements = [(base, exact, self.stated_table(table, basis, base, t))]
                    other = base is None
                stated = [element[2] for element in elements] or [None]
                if any(self.check_no_slot(table, entry, offset) for entry in stated):
                    row.update(state='unknown', reason='noSlot')
                elif any(self.check_record(entry, offset, coded) for entry in stated):
                    row.update(state='unknown', reason='recordDisagrees')
                elif any(self.check_discriminator(entry, offset, k) for entry in stated):
                    row.update(state='unknown', reason='discriminatorDisagrees')
                else:
                    proven = table
                    targets, reason = self.closed(table, basis, elements, other, offset)
                    row.update(state='proven', table=table, basis=basis, offset=offset, **keys)
                    row.update(targets=targets, closed=reason is None)
                    if reason:
                        row['openReason'] = reason

        if not switch and row.get('table') in (None, 'valueWitness'):
            refused = row['state'] == 'unknown' and row.get('reason') in (
                'otherEntry', 'tableExtent', 'noTable', 'noSlot', 'recordDisagrees', 'discriminatorDisagrees')
            found = None if refused else self.convention(
                v, regs, flow.reached.get(place, {}), form, target_register, k, function, place)
            if found:
                convention, why = found
                if convention is None:
                    row['conventionReason'] = why
                else:
                    row['convention'] = convention
                    if row.get('state') != 'proven':
                        for key in ('reason', 'basis'):
                            row.pop(key, None)
                        row.update(state='convention', table='valueWitness', offset=v[2])

        chain = self.loads(v)
        if chain:
            last = len(chain) - 1 if given is not None and given[0] in ('load', 'isa') else None
            of_table = None
            if proven in ('class', 'valueWitness') and t[0] in ('load', 'isa'):
                of_table = len(self.loads(t)) - 1
            listed = []
            for i, (at, offset) in enumerate(chain):
                kind = ('slot' if i == last else
                        ('isa' if proven == 'class' else 'valueWitnessTable') if i == of_table else 'load')
                listed.append({'address': hexadecimal(at), 'kind': kind, 'offset': offset})
            row['loads'] = listed

        row['record'] = self.rule_record(v, form)
        row['self'] = self.rule_self(proven, basis, t, regs.get(20))
        row['errorCleared'] = self.rule_error_cleared(regs.get(21))
        row['errorTested'] = self.rule_error_tested(flow, index, number, form)
        keep = tuple(key for key in ('exact', 'closed', 'targets', 'bases', 'convention') if key in row)
        return compact(row, keep)

    def bound_symbol(self, slot):
        found = self.s.resolved(slot)
        return found[1] if found and found[0] == 'import' else None

    def branch_targets(self, flow):
        """§5: the targets of the B, BL and conditional branches of all code words, but for a
        branch of a function to its own start."""
        found = set()
        self.branches_to: dict = {}  # target: the addresses of all branches to it
        low, high = flow.base + 4 * (flow.starts[0] if flow.starts else 0), flow.base + 4 * len(flow.words)
        for address, word in self.code_words():
            kind = D.classify(word, address)
            if kind[0] not in (D.B, D.BL, D.COND):
                continue
            target = kind[3]
            self.branches_to.setdefault(target, []).append(address)
            if flow.starts and low <= address < high:
                number = bisect_right(flow.starts, (address - flow.base) // 4) - 1
                if target == flow.base + 4 * flow.starts[number]:
                    continue
            found.add(target)
        return found

    def code_words(self):
        """§5: (address, word) of each word at a multiple of 4 of the code sections, stubs and data
        words left out, as far as it is mapped, each once."""
        if self.words_of_code is None:
            self.words_of_code = list(self.read_code_words())
        return self.words_of_code

    def read_code_words(self):
        data = set()
        if D.LC_DATA_IN_CODE in self.stubs.linkedit:
            entries = self.stubs.linkedit_data(D.LC_DATA_IN_CODE) or b''
            for at in range(0, len(entries) - 7, 8):
                offset, length = struct.unpack_from('<IH', entries, at)
                first = self.image.base + offset
                data.update(range(first & ~3, first + length, 4))
        seen: list = []  # ascending ranges that do not touch
        sections = self.s.f.targets.sections.raw
        for owner in self.image.segments:
            for address, size, flags in sections[id(owner)]:
                if not flags & F.INSTRUCTIONS or flags & 0xFF == F.SYMBOL_STUBS or size < 4:
                    continue
                segment = self.image.segment_of(address, 1)
                if segment is None:
                    continue
                end = min(address + size, segment.address + segment.mapped)
                self.m.work(end - address + len(seen))
                free, at, kept = [], address, []
                for low, high in seen:
                    if high < address or low > end:
                        kept.append((low, high))
                        continue
                    if low > at:
                        free.append((at, low))
                    at = max(at, high)
                if at < end:
                    free.append((at, end))
                joined = [pair for pair in seen if not (pair[1] < address or pair[0] > end)]
                kept.append((min([address] + [low for low, _ in joined]), max([end] + [high for _, high in joined])))
                seen = sorted(kept)
                for low, high in free:
                    for place in range(low + -low % 4, high, 4):
                        if place + 4 <= end and place not in data:
                            yield place, struct.unpack('<I', self.image.read(place, 4))[0]

    def outside_functions(self, start, end):
        return sum(1 for address, word in self.code_words()
                   if word >> 25 == 0x6B and not start <= address < end and branch_form(word) is not None)

    def document(self) -> dict:
        declined, words, starts, data = self.stubs.functions()
        base = self.stubs.code[0] if self.stubs.code else 0
        self.m.work(len(words))
        self.jumps = self.table_jumps(base)
        flow = Flow(self, base, words, starts, data)
        self.open_switches = self.open_switch_tables(flow)
        self.edges = {**self.jumps, **self.open_switches}
        sites = []
        self.leaders, self.words_of_code = set(), None
        cased: set = set()  # the tables whose cases are leaders
        for number in range(len(flow.starts)):
            first, end = flow.starts[number], flow.ends[number]
            for index in range(first, end):
                op = flow.ops[index]
                if op[0] in (D.B, D.COND):
                    target = (op[3] - base) // 4
                    if first <= target < end:
                        self.leaders.add(target)
                if index not in flow.data and branch_form(words[index]) is not None:
                    sites.append((index, number))
                if index in self.edges:
                    table, targets, anchor = self.edges[index]
                    if (table, anchor) not in cased:
                        cased.add((table, anchor))
                        self.leaders.update((target - base) // 4 for target in targets)
        # Every function is read: an ADR or ADD anywhere counts for §5.
        for number in range(len(flow.starts)):
            flow.run(number)
        self.prepare_receivers(flow)
        self.prepare_hierarchy()
        if len(sites) > M.ITEM_LIMIT:
            raise Refusal('documentLimit')
        self.other = self.other_entries(flow, sites)
        self.passed = {}  # empty while the terms of the calls are read
        self.passed = self.passes(flow)
        self.evidence(flow)
        # §3: a witness call that an address passed by has a row with a convention, or the function's
        # flow is done once more, in which every call reads x8.
        while True:
            # §3: a witness jump whose own row does not prove it is another entry of its function.
            refused = []
            for index, number in self.witness_jumps:
                if number not in self.other:
                    self.passed_counts = False
                    if 'convention' not in self.row(flow, index, number, self.other):
                        refused.append((index, number))
                    self.passed_counts = True
            if refused:
                for index, number in refused:
                    self.tails.discard(index)
                    self.other.setdefault(number, []).append(('br', index, 'load'))
                self.passed = {}
                self.passed = self.passes(flow)
                self.evidence(flow)
                continue
            again = [number for number, places in sorted(flow.spared_by.items())
                     if number not in flow.strict and any(
                         'convention' not in self.row(flow, (place - base) // 4, number, self.other)
                         for place in places)]
            if not again:
                break
            for number in again:
                flow.strict.add(number)
                flow.run(number)
            self.passed = {}
            self.passed = self.passes(flow)
            self.evidence(flow)
        self.second_runs = [base + 4 * flow.starts[number] for number in sorted(flow.strict)]
        calls, items = [], 0
        unread = 'declined' in self.slot_document['image']['pointers']
        for index, number in sites:
            row = self.row(flow, index, number, self.other)
            # No pointer was read: the call was not looked at with the tables of the image.
            if unread and row['state'] not in ('proven', 'indicated', 'jumpTable', 'convention'):
                row['reason'] = 'pointersNotRead'
            items += 1 + sum(len(row.get(key, ())) for key in ('loads', 'targets', 'bases'))
            if items > M.ITEM_LIMIT:
                raise Refusal('documentLimit')
            calls.append(row)

        low = base + 4 * flow.starts[0] if flow.starts else 0
        high = base + 4 * len(words) if flow.starts else 0
        counts = {'sites': len(calls), 'outsideFunctions': self.outside_functions(low, high),
                  'state': {}, 'reason': {}, 'table': {}, 'closed': 0, 'open': 0}
        for call in calls:
            for key in ('state', 'reason', 'table'):
                if key in call and (key != 'table' or call['state'] == 'proven'):
                    counts[key][call[key]] = counts[key].get(call[key], 0) + 1
            if 'closed' in call:
                counts['closed' if call['closed'] else 'open'] += 1
        slots = self.slot_document
        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL, 'flowModel': FLOW_MODEL,
                    'slotModel': S.MODEL, 'metadataModel': slots['metadataModel'],
                    'functionModel': slots['functionModel'], 'image': slots['image'],
                    'counts': counts, 'calls': calls}
        S.limits(document)
        return document


def read_slot_calls(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Reader(bytes(data)).document()


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def lines(document: dict) -> bytes:
    """S §7: the document as JSON lines."""
    head = {key: value for key, value in document.items() if key != 'calls'}
    uuid = document['image'].get('uuid')
    named = {} if uuid is None else {'image': uuid}
    out = [canonical(dict(head, row='image'))]
    out += [canonical(dict(element, row='call', **named)) for element in document['calls']]
    return b''.join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift slot calls of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--lines', action='store_true', help='write JSON lines')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        document = read_slot_calls(M.select_slice(data, options.arch))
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
