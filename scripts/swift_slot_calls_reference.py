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
import copy
import heapq
import importlib.util
import itertools
from pathlib import Path
import re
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
W = D.W  # the decoder module
branch_form, writes_flags = W.branch_form, W.writes_flags
M, F, A = S.M, S.F, D.A
# D is this module's own instance: it must raise and catch the errors of the reader of S.
D.M, D.Refusal, D.Declined = M, M.Refusal, M.Declined

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal
MASK = D.MASK

KIND = 'airs.swift-slot-calls'
MODEL = 'swift-slot-calls-v26'
FLOW_MODEL = 'swift-slot-flow-v14'

# What §3 adds to D's instruction kinds.
ZERO, MOVK, SXTW, SUM, SUM_SIGNED, AND, PAC = range(100, 107)
ROUND, BLOCK = 107, 108  # AND #~15; SUB or SUBS with a register
BELOW = D.BELOW  # `low` below every slot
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
# §3: the modify or read accessor of a variable or a subscript; `Z` a static member, `Tj` a dispatch thunk.
COROUTINE_ACCESSOR = re.compile(r'\$s.*(vM|vr|iM|ir)Z?(?:Tj)?', re.DOTALL)
ALLOCATE = ('swift_allocObject', 'swift_initStackObject')
METADATA_OF_NONE = (
    'swift_getObjectType', 'swift_getAssociatedTypeWitness', 'swift_getTupleTypeMetadata',
    'swift_getTupleTypeMetadata2', 'swift_getTupleTypeMetadata3', 'swift_getFunctionTypeMetadata',
    'swift_getFunctionTypeMetadata0', 'swift_getFunctionTypeMetadata1', 'swift_getFunctionTypeMetadata2',
    'swift_getFunctionTypeMetadata3', 'swift_getMetatypeMetadata', 'swift_getExistentialMetatypeMetadata',
    'swift_getExistentialTypeMetadata', 'swift_getGenericMetadata', 'swift_getSingletonMetadata',
    'swift_checkMetadataState', 'swift_getDynamicType', 'swift_getForeignTypeMetadata',
    'swift_getOpaqueTypeMetadata', 'swift_getOpaqueTypeMetadata2',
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
MAX_ADDRESSES = 8  # §3, joined loads: of one load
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


BLOCK_COPY = '_Block_copy'
# arm64e, before a word that leaves a function: AUTIBSP, EOR X16, X30, X30, LSL #1, TBZ X16, #62 over
# the next word, BRK #0xC471.
RETURN_CHECK = (0xD50323FF, 0xCA1E07D0, 0xB6F00050, 0xD4388E20)
# PACIASP, PACIBSP, AUTIASP, AUTIBSP, XPACLRI: they sign, check or strip x30 where it stands.
LINK_SIGNS = frozenset((0xD503233F, 0xD503237F, 0xD50323BF, 0xD50323FF, 0xD50320FF))
FRAME_MARK = 0xB24403BD  # ORR X29, X29, #0x1000000000000000: the word of an async function
NOP = 0xD503201F
TAIL_ASSUMPTION = 'brIsTailCall'  # §8.1
SPILL_ASSUMPTION = 'calleeKeepsSpills'  # §8.1
STORE_ASSUMPTION = 'storesKeepSpills'  # §8.1
CONTEXT_ASSUMPTION = 'contextKeepsTables'  # §8.1
PARTS_LIMIT, CONTEXT_LIMIT = 64, 512  # §8.1: parts that are joined, and slots at one place
UNKNOWN_CONTEXT = ('ctx', None)  # §8.1: in the context, without a number
PART_LISTS = (('asyncEntries', 'entry'), ('asyncReturns', 'return'), ('asyncContinuations', 'continuation'))
CHAIN_LIMIT, WAY_LIMIT = 12, 16  # §5.5
BASE_KEYS = ('base', 'bases', 'baseSymbol', 'baseReason', 'exact')
# §5.5: where the ways differ in a key of a group, each of `ways` states all that it has of the group.
WAY_KEYS = (('targets',), ('closed', 'openReason'), ('basis',), BASE_KEYS, ('convention', 'conventionReason'),
            ('loads',))
# §3, async returns: the blocks that a stretch can hold, and the stretches of one branch.
STRETCH_BLOCKS, STRETCH_LIMIT = 12, 16
# §5.4: the C functions of a transparent call, which take nothing in x20. The list is closed:
# swift_willThrow takes x20, and so does a retain or release that is named after that register.
C_FUNCTIONS = frozenset("""swift_retain swift_release swift_retain_n swift_release_n swift_bridgeObjectRetain
swift_bridgeObjectRelease swift_unknownObjectRetain swift_unknownObjectRelease swift_errorRetain
swift_errorRelease swift_allocObject swift_deallocObject swift_deallocClassInstance swift_initStackObject
swift_setDeallocating swift_slowAlloc swift_slowDealloc swift_allocBox swift_projectBox
swift_isUniquelyReferenced_nonNull_native swift_beginAccess swift_endAccess swift_once swift_getObjectType
swift_getWitnessTable swift_getAssociatedTypeWitness swift_getAssociatedConformanceWitness
swift_checkMetadataState swift_getSingletonMetadata swift_getGenericMetadata swift_getForeignTypeMetadata
swift_getTypeByMangledNameInContext swift_getTypeByMangledNameInContext2
swift_getTypeByMangledNameInContextInMetadataState swift_getTypeByMangledNameInContextInMetadataState2
swift_arrayInitWithCopy swift_arrayDestroy swift_dynamicCast objc_retain objc_release objc_opt_self memcpy
memmove memset bzero __chkstk_darwin __stack_chk_fail""".split())
# §5.4, kept memory: images for systems before macOS 12 read this where later ones set the word of an async
# function.
ASYNC_FLAGS = 'swift_async_extendedFramePointerFlags'  # named as `binding` names it, without the underscore of Mach-O
# Where the terms that name a word keep it.
NAMED_AT = {'load': 3, 'isa': 2, 'word': 1, 'returned': 1, 'either': 1}


# §2 Instructions --------------------------------------------------------------

def added(word: int):
    """(what, effect, registers written, number) of a word that §2 or §3 adds to D, or None."""
    d = W.rd(word)
    written = () if d == 31 else (d,)
    form = branch_form(word)
    if form is not None:
        if form[0].startswith('blr'):
            return D.BLR, A.Effect('call_register', (30,), rn=form[1]), (30,), None
        return D.BR, A.Effect('branch_register', rn=form[1]), (), 0
    if W.is_authenticated_return(word):
        return D.RET, A.Effect('return', rn=30), (), 0
    # PAC, AUT and XPAC write Xd only.
    compute = A.Effect('compute', written)
    signed = W.pac_form(word)
    if signed is not None:
        return PAC, compute, written, signed
    if W.is_movz_x_zero(word):
        return ZERO, compute, written, d
    if W.movk_x_48(word) is not None:
        return MOVK, compute, written, W.movk_x_48(word)
    if W.sxtw_x(word) is not None:
        return SXTW, compute, written, W.sxtw_x(word)
    summed = W.add_x_shifted_left(word)
    if summed is not None and not summed[3]:
        return SUM, compute, written, summed[:3]
    if W.is_add_x_sxtw(word) and d != 31:  # ADD Xd, Xn, Wm, SXTW; 31 is SP, which D forgets
        return SUM_SIGNED, compute, written, (d, W.rn(word), W.rm(word))
    if W.and_x_registers(word) is not None:
        return AND, compute, written, W.and_x_registers(word)
    if W.rounds_down_16(word) is not None and d != 31:  # AND Xd, Xn, #~15; 31 is SP, which D forgets
        return ROUND, compute, written, W.rounds_down_16(word)
    # SUB or SUBS Xd, Xn, Xm{, shift} (31 as Xn is XZR) and the extended forms (31 is SP).
    subtracted = W.subtracts_x_register(word)
    if subtracted is not None:
        flags = W.sets_flags_bit(word)
        made = () if d == 31 and flags else (d,)
        return BLOCK, A.Effect('compute', made, writes_sp=d == 31 and not flags), made, subtracted
    return None


def reads_of_branch(word, effect, register):
    """Whether a BLR or BR form reads `register` as its target or, authenticated with one, its modifier."""
    return effect.rn == register or bool(W.has_modifier_register(word)) and W.rd(word) == register


def read_registers(word, effect):
    """The registers that a word may read: at least those that it reads. A call or a jump reads the
    registers of the arguments."""
    if effect is None:
        return range(32)
    if effect.kind in ('call', 'call_register', 'branch_register', 'return'):
        found = (0, 1, 2, 3, 4, 5, 6, 7, 8, 15, 20) + (() if effect.rn is None else (effect.rn,))
        if effect.kind != 'call' and W.has_modifier_register(word):  # BLRAA and its like also read the modifier
            found += (W.rd(word),)
        return found
    return D.source_registers(word, effect)


# §3 Terms ---------------------------------------------------------------------

class Marked(tuple):
    """A term with a mark beside it. Equality and hashing are the term's."""


def coroutine_accessor(symbol: str) -> bool:
    """§3: whether the symbol ends in the letters of a coroutine accessor, and they are the accessor: no part of
    a suffix, of an identifier or of a run of substitutions."""
    found = COROUTINE_ACCESSOR.fullmatch(symbol)
    if found is None or '.' in symbol or re.search(r'A[0-9a-z]*\Z', symbol[:found.start(1)]):
        return False
    name = symbol.encode('utf-8', 'surrogateescape')
    low, high = len(name) - len(symbol[found.end(1):]), len(name)  # behind the two letters, and the end
    digits = len(str(high))
    for run in re.finditer(rb'[0-9]+', name):
        # Each suffix of the run; a longer one counts as a shorter one does, or beyond the end.
        for first in range(max(run.start(), run.end() - digits), run.end()):
            if low <= run.end() + int(name[first:run.end()]) <= high:
                return False
    return True


def mark_of(term):
    return getattr(term, 'mark', None)


def calls_of(entries):
    """§5.3: of what a value came through, the calls that gave it, by their places, and the addresses."""
    return frozenset(x[:2] for x in entries if x[0] in ('result', 'address'))


# §3, joined loads. The place of a load is an address, or the ascending tuple of several.

def places(place):
    return place if isinstance(place, tuple) else (place,)


def is_joined(term):
    """§3: whether the term is, or is built on, a load with several addresses. Marks are no part of a term."""
    if term is None:
        return False
    if term[0] == 'load' and isinstance(term[3], tuple):
        return True
    return any(isinstance(part, tuple) and part and isinstance(part[0], str) and is_joined(part) for part in term)


def joined_loads(one, two):
    """§3, the meet of two loads that are equal but for their addresses. NotImplemented when they are none of
    the two that are joined, None when a load would have too many addresses."""
    if one[0] != 'load' or two[0] != 'load' or one[2] != two[2]:
        return NotImplemented
    a, b = one[1], two[1]
    if one[2] == -8 and a[0] == 'metadata' and a == b:
        base = common(a, b)
    elif (a[0] == 'load' and b[0] == 'load' and a[2] == -8 == b[2] and a[1][0] == 'metadata' and a[1] == b[1]):
        base = joined_loads(a, b)
        if base is None:
            return None
    else:
        return NotImplemented
    found = tuple(sorted(set(places(one[3])) | set(places(two[3]))))
    if len(found) > MAX_ADDRESSES:
        return None
    mark = mark_of(one) if mark_of(one) == mark_of(two) else None
    return with_mark(('load', base, one[2], found[0] if len(found) == 1 else found), mark)


def reaches(term, whole):
    """§5.3 (d): whether a reload of `term` is one of `whole`: the same loads, at addresses that `whole` has."""
    if term == whole:
        return True
    return (term[0] == 'load' == whole[0] and term[2] == whole[2] and reaches(term[1], whole[1])
            and set(places(term[3])) <= set(places(whole[3])))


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
    if mark is not None and mark != mark_of(theirs):  # a mark that only `theirs` has changes nothing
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


def arms(term):
    """The terms that `term` stands for: itself, or those of the arms of an `either`, at any depth."""
    if term[0] == 'either':
        yield from arms(term[3])
        yield from arms(term[4])
    else:
        yield term


def innermosts(term):
    """The terms that the chains of single steps of the arms of `term` start with."""
    for arm in arms(term):
        while arm[0] in ('load', 'plus', 'blend', 'isa', 'half', 'offset', 'code', 'amount'):
            arm = arm[1]
        if arm[0] == 'either':
            yield from innermosts(arm)
        else:
            yield arm


def reads_frame(word, effect):
    """Whether the word reads SP or x29."""
    if 29 in D.source_registers(word, effect):
        return True
    if effect.kind in ('load', 'store', 'update'):
        return effect.rn == 31
    # Of the other words, ADD and SUB of an immediate or an extended register read 31 as SP.
    return W.rn(word) == 31 and (word & 0x1F800000 == 0x11000000 or word & 0x1FE00000 == 0x0B200000)


def words_of(term):
    """The addresses of the loads whose words the term is built on."""
    if term[0] == 'word':
        yield term[1]
    for part in term:
        if isinstance(part, tuple) and part and isinstance(part[0], str):
            yield from words_of(part)


def dependent(term, tags, p):
    """§3: whether the term, or the modifier of a mark on it, is built on a term of `tags` at `p`."""
    if term is None:
        return False
    if term[0] in tags and p in places(term[NAMED_AT[term[0]]]):
        return True
    mark = mark_of(term)
    if mark is not None and dependent(mark[1], tags, p):
        return True
    return any(isinstance(part, tuple) and part and dependent(part, tags, p) for part in term)


def unsettled(term):
    """§5.3: whether the term is, or is built on, a `returned` or an `either`."""
    if term is None:
        return False
    if term[0] in ('returned', 'either'):
        return True
    return any(isinstance(part, tuple) and part and unsettled(part) for part in term)


def drop(state, tags, p):
    for held in (state.regs, state.slots, getattr(state, 'context', {})):
        for key in [key for key, term in held.items() if dependent(term, tags, p)]:
            del held[key]
            if held is state.regs:
                state.via.pop(key, None)


class State(D.State):
    # via: {register or ('slot', d): frozenset of what the value came through}
    # bases: {p: what the base register of the load at p held in front of it}, of the loads in callees that the way
    # walked through (§5.4, kept memory); None where ways with different ones meet
    __slots__ = ('via', 'bases')

    def __init__(self, regs=None, slots=None, low=None, via=None):
        super().__init__(regs, slots, low)
        self.via = {} if via is None else via
        self.bases = {}

    def copy(self):
        found = State(self.regs.copy(), self.slots.copy(), self.low, self.via.copy())
        found.bases = self.bases.copy()
        return found

    def meet(self, other) -> bool:
        # §3, joined loads: two loads that differ in their addresses alone become one term on both sides
        # before D's meet, which drops what is not equal. `other` is passed on elsewhere and stays as it is.
        joined = False
        theirs_joined = {}
        for name in ('regs', 'slots'):
            mine, theirs = getattr(self, name), getattr(other, name)
            given = None
            for key, term in mine.items():
                second = theirs.get(key)
                if second is None or term == second:
                    continue
                found = joined_loads(term, second)
                if found is NotImplemented or found is None:  # too many addresses: nothing known
                    continue
                if found != term or common(term, found) is not term:
                    joined = True
                mine[key] = found
                if given is None:
                    given = theirs.copy()
                given[key] = found
            if given is not None:
                theirs_joined[name] = given
        if theirs_joined:
            held_bases = other.bases
            other = State(theirs_joined.get('regs', other.regs), theirs_joined.get('slots', other.slots),
                          other.low, other.via)
            other.bases = held_bases
        changed = super().meet(other) or joined
        for place, found in other.bases.items():
            if place not in self.bases:
                self.bases[place], changed = found, True
            elif self.bases[place] is not None and self.bases[place] != found:
                self.bases[place], changed = None, True
        far = {r for r, t in self.regs.items() if t == D.MAYBE}
        far |= {('slot', d) for d, t in self.slots.items() if t == D.MAYBE}
        for key in far:
            self.via.pop(key, None)
        for key, found in other.via.items():
            held = self.via.get(key, frozenset())
            if key not in far and not found <= held:
                self.via[key] = held | found
                changed = True
        for mine, theirs in ((self.regs, other.regs), (self.slots, other.slots)):
            for key, term in list(mine.items()):
                if term == D.MAYBE:
                    continue
                kept = common(term, theirs[key])
                if kept is not term:
                    mine[key] = kept
                    changed = True
        return changed


def spilled_table(term):
    """§8.1: whether a slot with this term is a spilled table, `load(m, -8)` or `load(load(m, -8), o)`.
    A joined term is none (§3)."""
    return (term[0] == 'load' and (term[2] == -8 or term[1][0] == 'load' and term[1][2] == -8)
            and not is_joined(term))


def handed_bytes(given, d):
    """§8.1: whether a call with these (register, term) is handed the bytes of the slot at `d`."""
    for register, term in given:
        if register != 8 and term is not None and term[0] == 's' and d - 40 < term[1] <= d:
            return True
    return False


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


# §8.2 How a call is signed. A note is (stamp, signature), each None when there is none. A stamp is
# ('number' or 'stamped', constant or None for `differs`) or WIDE; a signature is (key, constant, address,
# constantReason, term of the address that the `AUT` word accepted).

WIDE = ('wide', None)
NO_NOTE = (None, None)


def holds_constant(stamp):
    """§8.2: whether the stamp is a `number` or `wide`."""
    return stamp is not None and stamp[0] != 'stamped'


def met_stamps(one, two):
    if one == two:
        return one
    if WIDE in (one, two):
        return WIDE
    kinds = [None if stamp is None else stamp[0] for stamp in (one, two)]
    if kinds[0] == kinds[1]:
        return kinds[0], None
    return WIDE if 'number' in kinds else None


def met_signatures(one, two):
    if one is None or two is None or one[0] != two[0]:
        return None
    if one == two:
        return one
    key, constant, address, _, term = one
    reason = 'untracked' if 'untracked' in (one[3], two[3]) else 'differs'
    term = term if term == two[4] else None
    if address != two[2]:
        return key, None, None, reason, term
    if constant is not None and constant == two[1]:
        return key, constant, address, None, term
    return key, None, address, reason, term


def met_notes(one, two):
    found = {}
    for key in one.keys() | two.keys():
        mine, theirs = one.get(key, NO_NOTE), two.get(key, NO_NOTE)
        note = met_stamps(mine[0], theirs[0]), met_signatures(mine[1], theirs[1])
        if note != NO_NOTE:
            found[key] = note
    return found


def says(key, constant, address, reason, source=None):
    """§8.2: the `signed` of one row."""
    found = {'key': key, 'constant': constant, 'address': address}
    if constant is None:
        found['constantReason'] = reason
    if address and source is not None:
        found['addressFrom'] = source
    return found


def branch_key(form):
    return 'IA' if form.startswith(('blraa', 'braa')) else 'IB'


def built_of(term, tag):
    """Whether the term is, or is built on, a term of `tag`."""
    return term[0] == tag or any(isinstance(part, tuple) and part and isinstance(part[0], str)
                                 and built_of(part, tag) for part in term)


class Flow(D.Flow):
    def __init__(self, reader, base, words, starts, data):
        self.reader = reader
        self.sites: dict = {}  # address: registers before the branch
        self.accessed: dict = {}  # address: (kind, stack(d), registers, width, vector) of a word on the frame
        self.calls: dict = {}  # address of a branch to a start: the registers that §5.2 passes
        self.reached: dict = {}  # address of a branch: what its registers came through
        self.stacked: dict = {}  # address of a block SUB: (number of the function, m)
        self.used: dict = {}  # address of a call: (number, terms in metadata registers)
        self.walked: dict = {}  # (function, address of a BL): the uses in the callee that it walks
        self.walk_at, self.walk_called = None, False
        self.chain: list = []  # the BLs of the walks that are open
        self.exits: dict = {}  # address of a return: what x0 and x1 hold there
        self.framed: set = set()  # loads of 8-byte registers whose base held a frame address
        # start of a function: {p: what the base register of its load at p holds in front of it} (§5.4)
        self.bases: dict = {}
        self.site_bases: dict = {}  # address of a branch: the `bases` of the state there
        self.extended: set = set()  # starts of the functions that read the async flags (§5.4)
        self.block_first = 0  # the first word of the instruction block that the flow reads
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
        self.walked_words: set = set()  # the words that the open walk has gone through
        self.restore_memo: dict = {}  # number of a function: the registers of x19-x29 that it restores
        self.taken: set = set()  # (start of the function, p): a load that it takes from such a callee
        super().__init__(base, words, starts, data, reader.stubs.stub_symbol)
        self.spills = False  # whether the flow is that of `calleeKeepsSpills`
        self.spilling: set = set()  # functions in which a call loses a spilled table that it is not handed
        self.stores = False  # with `spills`: whether the flow is that of `storesKeepSpills`
        self.storing: set = set()  # functions in which a store that is not known to be of the frame loses a spilled table
        self.watch: frozenset = frozenset()  # §5.5: the blocks whose edges are watched
        self.entering: dict = {}  # (block, watched block): the state that passes
        self.starting = frozenset(starts)
        self.signing = False  # whether a function is read a second time, for `signed` (§8.2)
        self.signed: dict = {}  # address of an authenticating branch: its `signed`
        self.notes = None  # {register or ('slot', d): note}, during the second reading
        self.walked_through: dict = {}  # address of a function: the words of the callees that it walks through
        self.stripped = False  # whether the function of the second reading has an `XPAC` word
        self.ended = None  # what the flow of the last function ended with

    def charge(self, words):
        self.reader.m.work(words)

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
        if is_joined(term):  # §3: no word computes a term from a joined one
            return None
        tag = term[0]
        if tag == 'block':
            return term
        if tag == 'resume':  # §3: only its row says anything of it
            return None
        if tag == 'amount':
            return term if not k else None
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
        noted = None if self.notes is None else self.note_word(state, op, place)
        if writes_flags(self.words[(place - self.base) // 4]):  # §3: a select of these flags is past
            drop(state, ('either',), place)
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
                    if effect.kind == 'load' and d in state.slots and state.slots[d] != D.MAYBE:
                        held = via.get(('slot', d), frozenset())
                        self.reader.m.work(len(held))  # a value can be reloaded often: the members are charged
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
            found = frozenset(x for x in via[base] if x[0] in ('result', 'address', 'reload'))
            if found:
                reloads[effect.rd] = found
        self.made = None
        self.one(state, op, place, facts)
        for r in writes:
            if regs.get(r) == D.MAYBE:
                reloads.pop(r, None)
        if self.made is not None:
            for r in writes:
                if r not in reloads and r in regs and regs[r][0] == 'metadata':
                    reloads[r] = frozenset({('address', self.made)})
        for r in writes:
            via.pop(r, None)
        via.update(reloads)
        if noted is not None:
            noted()

    def one(self, state, op, place, facts):
        what, effect, writes, number = op
        regs = state.regs

        def take(r):  # a frame address without its number is nothing known to every rule that asks
            return None if r == 31 or regs.get(r) == D.MAYBE else regs[r] if r in regs else None

        def forget():
            for r in writes:
                regs.pop(r, None)

        block = self.block_word(state, what, effect, number, place)
        if not block:
            for r in D.computes(self.words[(place - self.base) // 4]):
                if r in regs and regs[r][0] in ('s', 'maybe'):
                    state.low = BELOW
            self.maybe_source(state, what, effect, writes, place)

        if what == D.MEMORY:
            if effect.rn is not None and D.moved_by_register(self.words[(place - self.base) // 4], effect, number, regs):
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
            elif facts is not None and not self.walking:  # what an earlier turn over the word recorded is gone
                self.stacked.pop((self.home, place), None)
            state.set(d, ('block',))
        elif what == ROUND:
            d, n = number
            term = take(n)
            forget()
            if (term is not None and not is_joined(term) and term[0] == 'plus' and term[2] == 15
                    and term[1][0] == 'load' and term[1][2] == 64):
                self.put(state, d, ('amount', term[1]))
        elif what == D.ADD:
            source = regs.get(effect.rn)
            forget()
            if source == D.MAYBE and writes:
                if effect.rd == 29 or effect.rd == 31:
                    state.low = BELOW
                else:
                    state.lower(effect.value)
                    state.set(effect.rd, D.MAYBE)
            elif source is not None and writes:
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
            if value == D.MAYBE and writes and (effect.rd == 29 or effect.rd == 31):
                state.low = BELOW
            elif writes:
                self.put(state, effect.rd, value)
        elif what == D.PAGE or what == D.REFUSED:
            super().step(state, op, place, facts)
        elif what == PAC:
            key, d, n = number
            term = take(d)
            forget()
            if term is None or is_joined(term):
                return
            if key is None:  # PAC and XPAC drop the mark
                self.put(state, d, tuple(term))
                return
            if n is None:
                modifier = ('zero',)
            else:
                modifier = take(n) if n != d else term
                if is_joined(modifier):  # §3: nor does a joined term go into the modifier of a mark
                    return
                modifier = None if modifier is None else tuple(modifier)
            self.put(state, d, with_mark(term, (key, modifier)))
        elif what == ZERO:
            forget()
            self.put(state, number, ('zero',))
        elif what == MOVK:
            d, k = number
            term = take(d)
            forget()
            if term is not None and not is_joined(term):
                self.put(state, d, bounded(('blend', term, k)))
        elif what == SXTW:
            d, n = number
            term = take(n)
            forget()
            if term is not None and term[0] == 'half' and not is_joined(term):
                self.put(state, d, bounded(('offset', term[1])))
        elif what in (SUM, SUM_SIGNED):
            d, n, m = number
            first, second = take(n), take(m)
            forget()
            if first is None or second is None or is_joined(first) or is_joined(second):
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
                if mask == ('mask',) and load is not None and load[0] == 'load' and load[2] == 0 \
                        and not is_joined(load):
                    self.put(state, d, bounded(('isa', load[1], load[3])))
        elif W.is_csel_x(self.words[(place - self.base) // 4]):  # CSEL Xd, Xn, Xm, cond
            word = self.words[(place - self.base) // 4]
            d, n, m = W.rd(word), W.rn(word), W.rm(word)
            value = self.selected(take, n, m, W.csel_condition(word), (place - self.base) // 4)
            forget()
            if value is not None:
                self.put(state, d, value)
        else:
            forget()

    def selected(self, take, n, m, condition, index):
        """§3, selects: the term of the CSEL at `index`, or None."""
        lower = self.block_first
        if self.walking:
            lower = self.starts[bisect_right(self.starts, index) - 1]
        flags = None
        for i in range(index - 1, lower - 1, -1):
            what, effect, _, _ = self.ops[i]
            if what in (D.DATA, D.REFUSED, D.BL, D.BLR) or effect is None:
                return None
            if writes_flags(self.words[i]):
                flags = i
                break
        if flags is None:
            return None
        arms = [('zero',) if r == 31 else take(r) for r in (n, m)]
        for arm in arms:
            if arm is None or is_joined(arm) or marked_within(arm) or arm[0] not in ('arg', 'a', 'zero', 'load', 's', 'returned', 'either'):
                return None
            if arm[0] == 'either' and any(inner[0] == 'either' for inner in arm[3:]):
                return None
        if arms[0] == arms[1]:
            return common(*arms)
        return ('either', self.base + 4 * flags, condition, *arms)

    def loaded(self, base, a, place):
        """§3, the load of one 8-byte general register at `base` + `a`."""
        reader = self.reader
        tag = base[0]
        # §3: of the loads with a joined base, only the one out of a joined value witness table gives a term.
        if is_joined(base) and not (tag == 'load' and base[2] == -8 and base[1][0] == 'metadata'):
            return None
        # §3, loads out of a result: what a function returned is an object like any other, so a load out of it
        # gives a word; the block's load at 16 out of `_Block_copy` is the one that is followed.
        if unsettled(base) and not (tag == 'returned' and base[2] == 0 and a == 16
                                    and self.symbol_of(self.ops[(base[1] - self.base) // 4][3]) == BLOCK_COPY):
            return None
        if tag in ('p', 'a'):
            v = base[1]
            symbol = reader.binding((v + a) & MASK)
            if symbol is not None:
                return ('import', symbol)
            found = reader.witness_at(v)
            if found is not None:
                return bounded(('load', ('a', found), v - found + a, place))
            return None
        if tag in ('s', 'block', 'amount', 'resume'):
            return None
        if base == ('import', ISA_MASK) and a == 0:
            return ('mask',)
        if tag == 'plus':
            return bounded(('load', base[1], base[2] + a, place))
        return bounded(('load', base, a, place))

    def second_load(self, place):
        """§3, pairs of loads: the address of the second load when the load at `place` is the first of
        two that read adjacent words from one base register, with at most a `CBZ` or `CBNZ` between."""
        index = (place - self.base) // 4
        first = W.x_load(self.words[index])
        if first is None or first[1] in (29, 31) or first[0] == first[1]:
            return None
        other = index + 1
        if other < len(self.words) and W.is_compare_and_branch(self.words[other]):
            other += 1
        if other >= len(self.words) or any(i in self.reader.leaders or i in self.data or i in self.starting
                                           for i in range(index + 1, other + 1)):
            return None
        second = W.x_load(self.words[other])
        if second is None or second[1] != first[1] or abs(second[2] - first[2]) != 8:
            return None
        return self.base + 4 * other

    def framed_store(self, state, effect, number, place):
        """§8.1: whether the base of a store is SP or x29, or the base or an offset register holds an address
        of the frame, with or without its number."""
        if effect.rn in (29, 31):
            return True
        word = self.words[(place - self.base) // 4]
        held = [state.regs.get(effect.rn)]
        # A register offset, or the post-index register of a structure; 31 is no register there.
        if (number and effect.step is None or W.is_register_offset(word)) and W.rm(word) != 31:
            held.append(state.regs.get(W.rm(word)))
        return any(term is not None and term[0] in ('s', 'maybe') for term in held)

    def memory(self, state, effect, writes, number, place, facts):
        regs, kind, rn, offset = state.regs, effect.kind, effect.rn, effect.offset
        eights = kind == 'load' and not effect.vector and effect.width == 8 and len(effect.registers) <= 2
        if eights and len(effect.registers) == 2:
            # §3, two-register loads: what an earlier run of this word read is another value.
            drop(state, ('load', 'isa', 'word'), place)
        if eights:
            if regs.get(rn) is not None and regs[rn][0] == 's':
                self.framed.add(place)
            # §3, loaded words: an older result of this word is another value.
            if self.walking:
                self.taken.add((self.home, place))
            for held in (state.regs, state.slots):
                for key in [key for key, term in held.items() if built_on(term, place)]:
                    del held[key]
        if eights and len(effect.registers) == 1:
            # §3, pairs of loads: what an earlier run of the second load read belongs to another turn.
            other = self.second_load(place)
            if other is not None:
                drop(state, ('load', 'isa', 'word'), other)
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
        far = kind == 'load' and self.maybe_memory(state, effect, number, place)
        if eights:
            if self.walking:
                state.bases[place] = base
            else:
                self.bases.setdefault(self.home, {})[place] = base
            if not self.walking and base is not None and base[0] in ('p', 'a') and offset is not None \
                    and self.words[(place - self.base) // 4] & 0xFFC00000 == 0xF9400000 \
                    and self.reader.binding((base[1] + offset) & MASK) == ASYNC_FLAGS:
                self.extended.add(self.home)
        if base == D.MAYBE and kind == 'load':
            base = None
        if base is not None and base[0] == 's' and offset is not None and not self.walking:
            self.accessed[place] = (kind, base[1] + offset, tuple(effect.registers), effect.width, effect.vector)
        if kind != 'load' and base == ('block',):  # a store at a block changes no slot
            self.maybe_memory(state, effect, number, place)
            for r in writes:
                regs.pop(r, None)
            if step is not None:
                state.set(rn, base)
        elif kind != 'load':
            # §8.1: a store whose registers are not known to hold an address of the frame forgets every slot
            # above `low`. Under `storesKeepSpills` the spilled tables stay.
            spared = {}
            if not self.framed_store(state, effect, number, place):
                spared = {d: t for d, t in state.slots.items() if spilled_table(t)}
            super().memory(state, effect, writes, number, place, facts)
            spared = {d: t for d, t in spared.items() if d not in state.slots}
            if self.stores:
                state.slots.update(spared)
            elif spared:
                self.storing.add(self.running)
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
                elif effect.width == 4 and offset == 0 and base[0] not in ('amount', 'resume') and not unsettled(base) \
                        and not is_joined(base):
                    # LDRSW and LDURSW give offset(t). The other loads that extend a sign
                    # (LDPSW, LDTRSW, LDAPURSW) give nothing.
                    named, signed = W.sign_extending_load(word)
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
        if far and step is not None and rn not in loaded:
            state.set(rn, D.MAYBE)
        if step is not None and base is not None and base != D.MAYBE and rn not in loaded:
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
        return (first is not None and (first[0] == 'block' or first[0] == 's' and first == state.regs.get(31))
                and m != 31 and not (second is not None and second[0] in ('c', 'zero'))
                and self.becomes_sp((place - self.base) // 4, d, effect))

    def becomes_sp(self, index, d, effect):
        """§3, "Stack blocks": whether the result of the `SUB` at `index` is written to SP in the same
        instruction block, by the word or by the first `MOV SP, Xb` behind it."""
        if d == 31:
            return effect.writes_sp
        for later in range(index + 1, len(self.words) if self.limit is None else self.limit):
            if W.mov_to_sp(self.words[later]) == d:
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
        if (register == 19 or 23 <= register <= 28) and W.mov_from_sp(self.words[index]) == register and self.base_register(register, index):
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
                target = effect.kind != 'call' and reads_of_branch(word, effect, register)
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
                based = (effect.kind in ('load', 'store') and effect.rn == register and effect.step == 0
                         and effect.offset is not None
                         and not (effect.kind == 'store' and not effect.vector and register in effect.registers))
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
                    found = effect.rn != 8  # RET X8 goes to the address in it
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
                if what == D.DATA:
                    continue
                if effect is None:  # a refused word may read anything; signing reads its registers
                    found = found and what != D.REFUSED and register not in writes and register != W.rn(word)
                    continue
                constant = effect.kind == 'add' and effect.rn == register and (
                    effect.rd != register)
                based = effect.kind in ('load', 'store') and effect.rn == register and effect.offset is not None \
                    and effect.step == 0 and (effect.vector or register not in effect.registers)
                if register in writes:
                    from_sp = W.mov_from_sp(word) == register
                    moved = moved or from_sp
                    reload = effect.kind == 'load' and register in effect.registers and effect.rn in (29, 31)
                    found = found and (from_sp or reload)
                elif effect.kind in ('call', 'call_register', 'branch_register', 'return'):
                    found = found and not (effect.kind != 'call' and reads_of_branch(word, effect, register))
                elif effect.kind in ('store', 'update'):
                    found = found and (based or register not in read_registers(word, effect) or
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
                if self.notes is not None:
                    self.notes.pop(r, None)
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
                     for r in registers if state.regs.get(r, D.MAYBE) != D.MAYBE)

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
            if coroutine_accessor(symbol):
                return True, ('resume', symbol)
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
        listed, value = self.result(target, None if regs.get(0) == D.MAYBE else regs.get(0))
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
            restored = self.restored(self.function[target])
            held = [(r, regs.get(r), state.via.get(r)) for r in restored]
            noted = None if self.notes is None else [(r, self.notes.get(r)) for r in restored]
            self.walked_through.setdefault(self.home, set()).update(body)
            outer, self.walked_words = self.walked_words, {self.base + 4 * i for i in body}
            for i in body:
                op = self.ops[i]
                what, at = op[0], self.base + 4 * i
                if what in (D.BL, D.BLR):
                    regs.pop(30, None)
                    if self.notes is not None:
                        self.notes.pop(30, None)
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
            self.give_back(state, held)
            for r, note in noted or ():  # a stamp is the bits, which the callee puts back
                self.notes.pop(r, None)
                if note is not None:
                    self.notes[r] = note
            outer |= self.walked_words
            self.walked_words = outer
            return
        if 21 in regs and regs[21][0] in ('zero', 'c'):
            del regs[21]
        if 22 in regs:
            if self.home in self.reader.async_functions:
                del regs[22]
        given = [(r, regs.get(r)) for r in (*range(9), 20)]
        for r in [r for r in regs if r <= 18 or r == 30]:
            del regs[r]
        number = None if target is None else self.function.get(target)
        lost, every, refused, _, through = D.NOTHING if number is None else self.lost_by_call(target)
        if through:
            state.low = D.BELOW
        # §8.1: the spilled tables that stay under `calleeKeepsSpills`. A call that loses every slot keeps none.
        spared = {}
        if state.low is not None and not every and not through:
            spared = {d: t for d, t in state.slots.items()
                      if d + 8 > state.low and spilled_table(t) and not handed_bytes(given, d)}
        state.forget_above()
        if self.spills:
            state.slots.update(spared)
        elif spared:
            self.spilling.add(self.running)
        if number is not None:
            for r in lost:
                if r not in (21, 22) or refused:
                    regs.pop(r, None)
            if every:
                state.slots.clear()
        # §3, results of calls.
        results = ()
        if not self.walking and target is not None and self.ops[(place - self.base) // 4][0] == D.BL:
            symbol = self.symbol_of(target)
            if symbol == BLOCK_COPY:
                results = (0,)
            elif symbol is None and number is not None:
                results = (0, 1)
        if results:
            drop(state, ('returned',), place)
            for i in results:
                if i or value is None:
                    state.set(i, ('returned', place, i))
                    state.via.pop(i, None)
        if self.notes is not None:
            self.lose_notes(state, () if number is None else lost, number is not None and every,
                            number is not None and refused)
        if value is not None:
            state.set(0, value)
            if value[0] == 'metadata' and target is not None:
                self.named = self.called(target)
                if self.named:
                    # §5.3: the place of a call: the BLs of the walks that lead to it, and its word.
                    state.via[0] = frozenset({('result', (*self.chain, place), self.named)})

    # §3 Registers that a walked callee restores
    def give_back(self, state, held):
        for r, term, came in held:
            if term is not None and any(dependent(term, ('load', 'isa', 'word', 'either'), place)
                                        for place in self.walked_words):
                continue  # the walk ran that word again: what the walk left stays
            state.regs.pop(r, None)
            state.via.pop(r, None)
            if term is not None:
                state.regs[r] = term
            if came is not None:
                state.via[r] = came

    def restored(self, number):
        """§3: the registers of x19-x29 that a walked function restores, read from its words."""
        found = self.restore_memo.get(number)
        if found is None:
            self.reader.m.work(self.ends[number] - self.starts[number])
            found = self.restore_memo[number] = self.restores(number)
        return found

    def restores(self, number):
        first, end = self.starts[number], self.ends[number]
        if self.ops[end - 1][0] != D.RET:
            return ()
        sp, before, calls = 0, [], []
        stores = []  # (index, distance, size, the registers that it keeps)
        loads, last = {}, {}
        saves, taken = set(), []  # where x29 is stored; every load and atomic word with base SP
        for i in range(first, end):
            what, effect, writes, _ = self.ops[i]
            word = self.words[i]
            if i in self.data or what in (D.DATA, D.REFUSED) or effect is None:
                return ()
            before.append(sp)
            call = what in (D.BL, D.BLR)
            memory = effect.kind in ('load', 'store', 'update')
            if memory and effect.rn == 29:
                return ()
            if effect.kind in ('store', 'update') and effect.rn == 31:
                if effect.offset is None or not effect.size:
                    return ()
                plain = (effect.kind == 'store' and not effect.vector and effect.width == 8
                         and not W.is_exclusive(word))  # no store exclusive
                stores.append((i, sp + effect.offset, effect.size, effect.registers if plain else ()))
                if plain and 29 in effect.registers:  # the pair x29, x30
                    if 29 in last:
                        return ()  # it can be an address in this frame, for the function behind a BL to load
                    saves.add(sp + effect.offset)
            if effect.kind in ('load', 'update') and effect.rn == 31:
                taken.append((None if effect.offset is None else sp + effect.offset, effect))
            if effect.kind == 'load' and effect.rn == 31 and not effect.vector and effect.width == 8 \
                    and effect.offset is not None and not W.is_authenticated_load(word):  # no LDRAA, LDRAB
                for n, r in enumerate(effect.registers):
                    if effect.registers.count(r) == 1:
                        loads[i, r] = sp + effect.offset + 8 * n
            for r in writes:
                if 19 <= r <= 29:
                    last.setdefault(r, []).append(i)
            if call:
                calls.append(i)
                form = branch_form(word)
                if form is not None and 29 in form[1:3]:
                    return ()
                if what == D.BL and not self.leaves_frame(effect.target):
                    return ()
                continue
            if 31 in writes or effect.writes_sp:
                moved = self.stack_moved(word, effect)
                if moved is None:
                    return ()
                sp += moved
            elif W.from_stack(word) and not W.is_add_x29_sp(word):  # ADD x29, SP, #k
                return ()
            if what == D.RET:
                if W.ret_register(word) == 29:
                    return ()
            elif self.reads_frame_register(word, effect):
                return ()
        if sp or self.takes_saved_x29(saves, taken):
            return ()
        found = []
        for r, written in sorted(last.items()):
            e = loads.get((written[-1], r))
            if e is None or e + 8 > 0 or calls and written[-1] <= calls[-1]:
                continue
            for save, distance, _, registers in stores:
                if (distance + 8 * registers.index(r) != e if r in registers else True):
                    continue
                if save >= written[0] or calls and save >= calls[0]:
                    continue
                if any(before[i - first] > e for i in range(save + 1, written[-1] + 1)):
                    continue
                if any(i != save and d < e + 8 and e < d + size for i, d, size, _ in stores):
                    continue
                found.append(r)
                break
        return tuple(found)

    @staticmethod
    def takes_saved_x29(saves, loads):
        """§3: whether a load or an atomic word with base SP takes the bytes of a stored x29 elsewhere than to x29.
        `saves` are the distances of the stores, `loads` the pairs (distance or None, effect)."""
        for at, effect in loads if saves else ():
            if at is None or not effect.size:
                return True
            if effect.kind == 'load' and not effect.vector and effect.width == 8 and effect.size == 8 * len(effect.registers):
                parts = [(at + 8 * n, 8, r) for n, r in enumerate(effect.registers)]
            else:
                parts = [(at, effect.size, None)]
            if any(d < e + 8 and e < d + size and not (r == 29 and d == e) for d, size, r in parts for e in saves):
                return True
        return False

    @staticmethod
    def reads_frame_register(word, effect):
        """Whether the word reads x29 and is no store of the pair x29, x30 with base SP."""
        return 29 in D.source_registers(word, effect) and not (
            effect.kind == 'store' and effect.rn == 31 and not effect.vector
            and tuple(effect.registers) == (29, 30))

    @staticmethod
    def stack_moved(word, effect):
        """What a word that writes SP adds to it, when it is one of those that are followed."""
        immediate = W.adds_x_immediate(word)
        if immediate is not None and immediate[0] == 31 and W.rd(word) == 31:  # ADD, SUB SP, SP, #imm
            return immediate[1]
        if effect.kind in ('load', 'store') and effect.rn == 31 and effect.step is not None:
            return effect.step
        return None

    def leaves_frame(self, target):
        """§3: whether a BL of a walked function goes to a stub, or to a function that leaves its caller's frame
        alone."""
        if self.symbol_of(target) is not None:
            return True
        number = self.function.get(target)
        if number is None:
            return False
        i, end, sp, followed = self.starts[number], self.ends[number], 0, set()
        saves, loads = set(), []
        while i < end:
            what, effect, writes, _ = self.ops[i]
            word = self.words[i]
            self.reader.m.work(1)
            if i in self.data or what in (D.DATA, D.REFUSED, D.TRAP) or effect is None:
                return False
            if what in (D.BL, D.BLR, D.COND, D.BR):
                return sp <= 0 and not self.takes_saved_x29(saves, loads)
            if what == D.RET:
                return not sp and not self.takes_saved_x29(saves, loads)
            if what == D.B:
                if self.symbol_of(effect.target) is not None:
                    return not sp and not self.takes_saved_x29(saves, loads)
                other = self.function.get(effect.target)
                if other is None or i in followed:
                    return False
                followed.add(i)
                i, end = self.starts[other], self.ends[other]
                continue
            if effect.kind in ('store', 'update'):
                if effect.rn == 29:
                    return False
                if effect.rn == 31 and (effect.offset is None or not effect.size
                                        or sp + effect.offset + effect.size > 0):
                    return False
            if self.reads_frame_register(word, effect):
                return False
            if effect.kind in ('load', 'update') and effect.rn == 31:
                loads.append((None if effect.offset is None else sp + effect.offset, effect))
            elif effect.kind == 'store' and effect.rn == 31 and not effect.vector and 29 in effect.registers:
                saves.add(sp + effect.offset)  # the pair x29, x30
            if 31 in writes or effect.writes_sp:
                moved = self.stack_moved(word, effect)
                if moved is None:
                    return False
                sp += moved
            elif W.from_stack(word) and not W.is_add_x29_sp(word):
                return False
            i += 1
        return False

    # §8.2 The second reading ---------------------------------------------------

    def signs(self, number):
        """§8.2: whether the function can have a `signed`; also notes whether it has an `XPAC` word."""
        first, end = self.starts[number], self.ends[number]
        words = self.words
        forms = {found[0] for found in map(branch_form, words[first:end]) if found is not None}
        if not forms:
            return False
        walked = self.walked_through.get(self.base + 4 * first, ())
        read = [words[i] for i in (*range(first, end), *walked)]
        if forms <= {'blr', 'br'} and not any(
                found is not None and found[0] in ('IA', 'IB') for found in map(W.pac_form, read)):
            return False
        self.stripped = any(word & 0xFFFFFBE0 == 0xDAC143E0 for word in read)
        return True

    def sign(self, number):
        """§8.2: the stamps and signatures of one function, over the terms and marks that its flow ended with.
        It counts no work."""
        if self.ended is None:
            return
        states, unknown, limits, cases = self.ended
        metered = self.reader.m
        worked, metered.worked = metered.worked, -(1 << 62)
        entries = {block: {} for block in unknown}
        pending, queued = sorted(entries), set(entries)
        try:
            while pending:
                block = heapq.heappop(pending)
                queued.discard(block)
                self.notes = dict(entries[block])
                self.block_first, self.limit = block, limits[block]
                self.walk(number, states[block].copy(), block, limits[block], D.Facts())
                for successor in self.successors(number, block, limits[block], cases):
                    held = entries.get(successor)
                    met = dict(self.notes) if held is None else met_notes(held, self.notes)
                    if met != held:
                        entries[successor] = met
                        if successor not in queued:
                            queued.add(successor)
                            heapq.heappush(pending, successor)
        finally:
            self.notes = None
            metered.worked = worked

    def note_word(self, state, op, place):
        """§8.2: what the word at `place` makes of the stamps and signatures, as a function that is applied
        when the flow has taken the word."""
        what, effect, writes, number = op
        word = self.words[(place - self.base) // 4]
        notes = self.notes
        d, n = word & 31, word >> 5 & 31
        packed = word & 0xFFE0FC00 == 0x9AC03000  # PACGA
        if what == D.REFUSED:
            def refused():
                notes.clear()
                if packed and d != 31:
                    notes[d] = WIDE, None
            return refused
        made: dict = {}  # register, or ('slot', d): note
        gone = None  # the slots that a store takes: 'all', 'above' or (start, end)
        signed = W.pac_form(word) if what == PAC else None
        if packed:
            made[d] = WIDE, None
        elif what == D.MOVE:
            made[effect.rd] = (('number', 0), None) if effect.rm == 31 else notes.get(effect.rm, NO_NOTE)
        elif word & 0x1F800000 == 0x12800000:  # MOVN, MOVZ, MOVK
            opc, shift, k = word >> 29 & 3, word >> 21 & 3, word >> 5 & 0xFFFF
            if opc == 3:
                if holds_constant(notes.get(d, NO_NOTE)[0]):
                    made[d] = WIDE, None
                elif word >> 31 and shift == 3:
                    made[d] = ('stamped', k), None
            else:
                made[d] = (('number', k) if opc == 2 and not shift else WIDE), None
        elif word & 0x1F800000 == 0x11000000:  # ADD, SUB of an immediate
            if holds_constant(notes.get(n, NO_NOTE)[0]):
                made[d] = WIDE, None
        elif word & 0x7F800000 == 0x32000000 and n == 31:  # ORR of an immediate with the zero register
            made[d] = WIDE, None
        elif signed is not None:
            key, _, modifier = signed
            if key is None:
                if word & 0xFFFFFBE0 != 0xDAC143E0:  # a PAC word, not an XPAC word
                    made[d] = WIDE, None
            elif key in ('IA', 'IB'):
                if modifier is None:
                    read = 0, False, None, None
                else:
                    v = state.regs.get(d)
                    read = self.read_modifier(state, modifier, None if v == D.MAYBE else v)
                made[d] = None, (key, *read)
        elif what == D.MEMORY and effect.rn is not None:
            base = state.regs.get(effect.rn)
            offset = effect.offset
            general = not effect.vector and effect.width == 8 and len(effect.registers) <= 2
            at = base[1] + offset if base is not None and base[0] == 's' and offset is not None else None
            if effect.kind == 'load':
                if at is not None and general:
                    for i, r in enumerate(effect.registers):
                        if effect.registers.count(r) == 1 and not (number and r == effect.rn):
                            made[r] = notes.get(('slot', at + 8 * i), NO_NOTE)
            elif base != ('block',):
                if at is None:
                    gone = 'all' if effect.rn in (29, 31) else 'above'
                else:
                    gone = at, at + effect.size
                    if general and effect.kind == 'store':
                        for i, r in enumerate(effect.registers):
                            if r != 31:
                                made['slot', at + 8 * i] = notes.get(r, NO_NOTE)

        def apply():
            for r in writes:
                notes.pop(r, None)
            if gone is not None:
                for key in [key for key in notes if isinstance(key, tuple)]:
                    held = key[1]
                    if (gone == 'all' or gone == 'above' and state.low is not None and held + 8 > state.low
                            or isinstance(gone, tuple) and held < gone[1] and held + 8 > gone[0]):
                        del notes[key]
            for key, note in made.items():
                if note != NO_NOTE and (isinstance(key, tuple) or key in writes):
                    notes[key] = note

        return apply

    def lose_notes(self, state, lost, every, refused):
        """§8.2: a stamp and a signature are lost at a call as a term is."""
        notes = self.notes
        stamp, signature = notes.get(21, NO_NOTE)
        if stamp is not None and stamp[0] == 'number':
            notes.pop(21)
            if signature is not None:
                notes[21] = None, signature
        gone = [r for r in notes if not isinstance(r, tuple) and (r <= 18 or r == 30)]
        if self.home in self.reader.async_functions:
            gone.append(22)
        gone += [r for r in lost if r not in (21, 22) or refused]
        gone += [key for key in notes if isinstance(key, tuple)
                 and (every or state.low is not None and key[1] + 8 > state.low)]
        for key in gone:
            notes.pop(key, None)

    def by_form(self, m, v):
        """§8.2: whether the modifier term `m` is an address by its form, `v` being the term of the target."""
        if m is None or is_joined(m):
            return False
        if m[0] in ('a', 's', 'block'):
            return True
        if m[0] == 'plus' and m[1][0] in ('import', 'metadata', 'object', 'witness'):
            return True
        if v is not None and v[0] == 'code':
            v = v[1]
        if v is None or v[0] != 'load':
            return False
        t, o = v[1], v[2]
        if o == 0 and m == t:
            base = m
        elif m[0] == 'plus' and m[1] == t and m[2] == o and mark_of(m) is None:
            base = m[1]
        else:
            return False
        if built_of(t, 'blend') or exactly(base) != exactly(t):
            return False
        return marked_within(t) or not self.stripped

    def address_term(self, m, v):
        """§8.2: the term of the address in the modifier `m`, or None."""
        if m is not None and m[0] == 'blend':
            return m[1]
        return m if self.by_form(m, v) else None

    def read_modifier(self, state, register, v):
        """§8.2: (constant, address, constantReason, term of the address) of the modifier in `register`."""
        stamp = self.notes.get(register, NO_NOTE)[0]
        m = state.regs.get(register)
        if m == D.MAYBE:
            m = None
        if stamp == WIDE:
            return None, None, 'untracked', None
        if stamp is not None:
            kind, constant = stamp
            address = kind == 'stamped'
            return (constant, address, 'differs' if constant is None else None,
                    self.address_term(m, v) if address else None)
        if m == ('zero',):
            return 0, False, None, None
        if self.by_form(m, v):
            return 0, True, None, m
        return None, None, 'untracked', None

    def sign_branch(self, state, index):
        """§8.2: the `signed` of the branch at `index`, when it authenticates."""
        form, target, register = branch_form(self.words[index])
        v = state.regs.get(target)
        if v == D.MAYBE:
            v = None
        place = self.base + 4 * index
        term = None
        if form in ('blr', 'br'):
            signature = self.notes.get(target, NO_NOTE)[1]
            if signature is None:
                self.signed.pop(place, None)
                return
            key, constant, address, reason, accepted = signature
            mark = mark_of(v)
            if address and mark is not None and mark[0] in ('IA', 'IB') and mark[1] is not None:
                # The mark holds its modifier without that term's own mark, so the place that the target was loaded
                # from is known again by the term that the `AUT` word accepted.
                term = mark[1] if mark[1] == accepted else self.address_term(mark[1], None)
        else:
            key = branch_key(form)
            if register is None:
                constant, address, reason = 0, False, None
            else:
                constant, address, reason, term = self.read_modifier(state, register, v)
        source = None if term is None else self.reader.address_from(term)
        self.signed[place] = says(key, constant, address, reason, source)

    # §3 Order: D §4.4, but a block that nothing reaches passes its state on like any other.
    def run(self, number):
        """One function, again when a call that an address passed by turns out to be no witness call."""
        first, end = self.base + 4 * self.starts[number], self.base + 4 * self.ends[number]
        self.running = number
        self.strict_now = number in self.strict
        while True:
            self.home = first
            for held in (self.sites, self.reached, self.site_bases, self.calls, self.used, self.exits, self.signed):
                for place in range(first, end, 4):
                    held.pop(place, None)
            self.bases.pop(first, None)
            for held in (self.stacked, self.walked):
                for key in [key for key in held if key[0] == first]:
                    del held[key]
            self.walked_through.pop(first, None)
            self.crossed, self.spared, self.again = set(), set(), False
            self.run_once(number)
            if not self.again:
                break
        self.spared_by[number] = sorted(self.spared)
        if self.signing and self.signs(number):
            self.sign(number)
        self.ended = None

    def blocks(self, number):
        """(the first words of the instruction blocks, {block: its end}, {(table, anchor): the cases})."""
        first, end = self.starts[number], self.ends[number]
        ops, base = self.ops, self.base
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
        return order, limits, cases

    def walk(self, number, state, block, stop, found):
        """The words of a block from its start up to `stop`, over `state`."""
        first, end = self.starts[number], self.ends[number]
        ops, base, words = self.ops, self.base, self.words
        low_address, high_address = base + 4 * first, base + 4 * end
        for index in range(block, stop):
            op = ops[index]
            what = op[0]
            if what != D.DATA and W.is_branch_register_group(words[index]) and branch_form(words[index]):
                self.sites[base + 4 * index] = {r: t for r, t in state.regs.items() if t != D.MAYBE}
                self.reached[base + 4 * index] = dict(state.via)
                self.site_bases[base + 4 * index] = dict(state.bases)
                if self.notes is not None:
                    self.sign_branch(state, index)
            if what in D.BRANCHES or what == D.DATA:
                place, target = base + 4 * index, op[3]
                if what in (D.B, D.BL, D.COND) and target in self.function:
                    self.calls[place] = {r: state.regs[r] for r in PASSED_REGISTERS
                                         if state.regs.get(r, D.MAYBE) != D.MAYBE}
                if what == D.RET:
                    self.exits[place] = tuple(None if t == D.MAYBE else t for t in (state.regs.get(0), state.regs.get(1)))
                if what == D.BL or what == D.BLR:
                    state.regs.pop(30, None)
                    if self.notes is not None:
                        self.notes.pop(30, None)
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
                        notes, self.notes = self.notes, None  # the call is on the branch's way alone
                        self.call(state.copy(), target, place, found)
                        self.notes = notes
            else:
                self.step(state, op, base + 4 * index, found)

    def successors(self, number, block, limit, cases):
        """The blocks to which the block [block, limit) passes its state."""
        first, end = self.starts[number], self.ends[number]
        ops, base = self.ops, self.base
        low_address, high_address = base + 4 * first, base + 4 * end
        jumps = self.reader.edges
        what = ops[limit - 1][0]
        passed = []
        if what == D.B or what == D.COND:
            target = ops[limit - 1][3]
            if low_address <= target < high_address and not (what == D.B and target == low_address):
                passed.append((target - base) // 4)
        if what not in D.NO_PASS and limit < end:
            passed.append(limit)
        if what == D.BR and limit - 1 in jumps:
            # A BR passes nowhere else.
            table, _, anchor = jumps[limit - 1]
            passed = cases[table, anchor]
        return passed

    def entry_state(self, number):
        entry = {r: ('arg', r) for r in ARGUMENTS}
        entry[31] = ('s', 0)
        # The arguments that the caller left on the stack.
        return State(entry, {d: ('stackArg', d) for d in range(0, 512, 8)})

    def unreached_state(self):
        return State()

    def run_once(self, number):
        first, end = self.starts[number], self.ends[number]
        if first == end:
            return
        order, limits, cases = self.blocks(number)
        jumps = self.reader.edges
        unknown = [first]  # the blocks that start with no stamps and no signatures
        states = {first: self.entry_state(number)}
        facts: dict = {}
        falls: dict = {}
        pending, queued, unreached = [first], {first}, 0
        while True:
            while pending:
                block = heapq.heappop(pending)
                queued.discard(block)
                state, found = states[block].copy(), D.Facts()
                facts[block] = found
                limit = limits[block]
                self.block_first = block
                self.reader.m.work(limit - block + len(state.regs) + len(state.slots))
                self.limit = limit
                self.walk(number, state, block, limit, found)
                passed = self.successors(number, block, limit, cases)
                if self.ops[limit - 1][0] == D.BR and limit - 1 in jumps:
                    # Each case costs a meet of the whole state.
                    self.reader.m.work(len(passed) * 16 * (32 + len(state.slots)))
                for successor in passed:
                    if successor in self.watch:
                        self.entering[block, successor] = state.copy()
                    held = states.get(successor)
                    if held is None:
                        states[successor] = state.copy()
                    else:
                        self.reader.m.work(sum(map(len, state.via.values())))
                        if not D.widened(held, state, successor <= block, falls, successor):
                            continue
                    if successor not in queued:
                        queued.add(successor)
                        heapq.heappush(pending, successor)
            while unreached < len(order) and order[unreached] in states:
                unreached += 1
            if unreached == len(order):
                break
            block = order[unreached]
            states[block] = self.unreached_state()
            unknown.append(block)
            pending, queued = [block], {block}
        self.ended = states, unknown, limits, cases


# §8.1, contextKeepsTables ------------------------------------------------------
# A second flow over the parts of the async functions. The flow of §3 is `Flow` and stays as it is.

def context_table(term):
    """§8.1: whether the term is a spilled table in the sense of the slots of a context, joined terms included."""
    if term is None or term[0] != 'load':
        return False
    inner = term[1]
    if term[2] == -8 and inner[0] == 'metadata':
        return True
    return inner[0] == 'load' and inner[2] == -8 and inner[1][0] == 'metadata'


def exactly(term):
    """A term with its marks, which equality leaves out."""
    mark = mark_of(term)
    return (tuple(exactly(x) if isinstance(x, tuple) else x for x in term),
            None if mark is None else exactly(mark))


class ContextState(State):
    __slots__ = ('context', 'came')  # {k: term}; {register or ('slot', d): frozenset of (load, k, value)}

    def __init__(self, regs=None, slots=None, low=None, via=None, context=None, came=None):
        super().__init__(regs, slots, low, via)
        self.context = {} if context is None else context
        self.came = {} if came is None else came

    def copy(self):
        found = ContextState(self.regs.copy(), self.slots.copy(), self.low, self.via.copy(), self.context.copy(),
                             self.came.copy())
        found.bases = self.bases.copy()
        return found

    def meet(self, other) -> bool:
        # Addresses of the context with different `k`, or on only some paths, are one in it without a number.
        theirs, changed = other.copy(), False
        for name, mine, given in (('regs', self.regs, theirs.regs), ('slots', self.slots, theirs.slots)):
            for key in [*mine, *(key for key in given if key not in mine)]:
                one, two = mine.get(key), given.get(key)
                if one == two or not any(term is not None and term[0] == 'ctx' for term in (one, two)):
                    continue
                changed = changed or one != UNKNOWN_CONTEXT
                mine[key] = given[key] = UNKNOWN_CONTEXT
                mark = key if name == 'regs' else ('slot', key)
                self.via.pop(mark, None)
                theirs.via.pop(mark, None)
                for term in (one, two):  # where it can be a frame address, `low` still counts its number
                    if term is not None and term[0] == 's' and (self.low is None or term[1] < self.low):
                        self.low, changed = term[1], True
        changed = super().meet(theirs) or changed
        # The slots meet as registers do.
        held = State(dict(self.context))
        if held.meet(State(dict(other.context))):
            changed = True
        self.context = held.regs
        for key, found in other.came.items():
            alive = key[1] in self.slots if isinstance(key, tuple) else key in self.regs
            before = self.came.get(key, frozenset())
            if alive and not found <= before:
                self.came[key] = before | found
                changed = True
        return changed


class ContextFlow(Flow):
    """§8.1: the flow of one part with the context of its function. `read_part` sets what a part starts with."""

    def entry_state(self, number):
        state = super().entry_state(number)
        start = ContextState(state.regs, state.slots, context=dict(self.starting_context))
        start.bases = state.bases
        start.regs[22] = ('callee',) if self.part_kinds[number] == 'return' else ('ctx', 0)
        return start

    def unreached_state(self):
        return ContextState()

    def read_part(self, number, context, excluded):
        """The part with the slots `context` at its start, in which no slot at a `k` of `excluded` is set."""
        self.starting_context, self.excluded = context, excluded
        self.handed, self.ways_out, self.came_at, self.over = {}, {}, {}, False
        self.run(number)

    def note(self, place, what, found):
        # The last reading of a word is the one with the state of the fixed point.
        self.handed[tuple(self.chain), place, what] = found

    def note_call(self, state, place):
        """§8.1, slots that go out: a `context(d)` in x0-x7 or x20."""
        found = set()
        for r in (0, 1, 2, 3, 4, 5, 6, 7, 20):
            term = state.regs.get(r)
            if term is not None and term[0] == 'ctx' and term[1] is not None:
                found.update(range(term[1], term[1] + 40))
        self.note(place, 'call', found)

    def walk(self, number, state, block, stop, found):
        first, end = self.starts[number], self.ends[number]
        low, high = self.base + 4 * first, self.base + 4 * end
        self.reader.m.work(len(state.context))
        for index in range(block, stop):
            op = self.ops[index]
            what, place = op[0], self.base + 4 * index
            if what != D.DATA and W.is_branch_register_group(self.words[index]):
                form = branch_form(self.words[index])
                if form:
                    self.came_at[place] = state.came.get(form[1], frozenset())
            leaving = (what == D.RET or what == D.BR and index not in self.reader.edges
                       or what in (D.B, D.COND) and (not low <= op[3] < high or what == D.B and op[3] == low))
            if leaving or what in (D.BL, D.BLR):
                self.note_call(state, place)
            if leaving and not (what == D.BR and index in self.reader.async_returns):
                self.ways_out[place] = dict(state.context)
            super().walk(number, state, index, index + 1, found)

    def call(self, state, target, place, facts, depth=0):
        """§8.1: a BL or BLR leaves x22 what it was, whatever term that is, in this reading only."""
        self.note_call(state, place)
        regs = state.regs
        walked = (target is not None and depth < D.SHORT_DEPTH
                  and not self.result(target, None if regs.get(0) == D.MAYBE else regs.get(0))[0]
                  and self.short(target) is not None)
        if walked:
            restored = self.restored(self.function[target])
            held = [(r, state.came.get(r)) for r in restored]
            super().call(state, target, place, facts, depth)
            for r, came in held:
                if came is not None and r in regs:
                    state.came[r] = came
            return
        kept, came = regs.get(22), state.via.get(22)
        super().call(state, target, place, facts, depth)
        # What this call returns is new each time it runs: a result of an earlier run does not stay.
        if kept is not None and not dependent(kept, ('returned',), place):
            regs[22] = kept
            if came is not None:
                state.via[22] = came
        for r in (*range(19), 30):
            state.came.pop(r, None)

    def sum(self, term, k, place, facts):
        if term[0] == 'ctx':
            return ('ctx', None if term[1] is None else term[1] + k)
        if term[0] in ('callee', 'unauthed'):
            return term if not k else None
        return super().sum(term, k, place, facts)

    def loaded(self, base, a, place):
        if base[0] == 'callee':  # the parent's context, which `AUT` still has to check on arm64e
            if a:
                return None
            return ('unauthed',) if self.reader.arm64e else ('ctx', 0)
        if base[0] in ('ctx', 'unauthed'):
            return None  # a slot is put in `step`
        return super().loaded(base, a, place)

    def memory(self, state, effect, writes, number, place, facts):
        if effect.kind == 'load' and not effect.vector and effect.width == 8 and len(effect.registers) <= 2:
            for k in [k for k, term in state.context.items() if built_on(term, place)]:
                del state.context[k]
        super().memory(state, effect, writes, number, place, facts)

    def step(self, state, op, place, facts):
        what, effect, writes, number = op
        regs, came = state.regs, state.came
        index = (place - self.base) // 4
        word = self.words[index]
        base = stored = None
        computed = False
        carried = {}
        if what == D.MEMORY and effect.rn is not None:
            base = regs.get(effect.rn)
            stored = [None if r == 31 or effect.vector else regs.get(r) for r in effect.registers]
            eights = not effect.vector and effect.width == 8 and len(effect.registers) <= 2
            if base is not None and base[0] == 's' and effect.offset is not None and eights:
                for i, r in enumerate(effect.registers):
                    d = base[1] + effect.offset + 8 * i
                    if effect.kind == 'load':
                        if d in state.slots and ('slot', d) in came:
                            carried[r] = came['slot', d]
                    elif r in came:
                        came['slot', d] = came[r]
                    else:
                        came.pop(('slot', d), None)
            elif base is not None and effect.kind == 'load' and effect.rn in came:
                carried = {r: came[effect.rn] for r in effect.registers}
        elif what == D.MOVE and effect.rm in came:
            carried[effect.rd] = came[effect.rm]
        elif what == D.ADD and effect.rn in came:
            carried[effect.rd] = came[effect.rn]
        elif what == PAC and number[1] in came:
            carried[number[1]] = came[number[1]]
        if what not in (D.MEMORY, D.MOVE, D.ADD, PAC, D.PAGE, D.ADDRESS, ZERO, D.REFUSED) and effect is not None:
            computed = any(r != 31 and regs.get(r, D.MAYBE)[0] == 'ctx' for r in D.source_registers(word, effect))
        authenticated = what == PAC and number[0] is not None and regs.get(number[1]) == ('unauthed',)
        if what == D.REFUSED:
            state.context.clear()
        super().step(state, op, place, facts)
        for r in writes:
            came.pop(r, None)
        came.update((r, found) for r, found in carried.items() if r in regs)
        if authenticated:
            regs[number[1]] = ('ctx', 0)
        if computed:  # another address from one in the context
            for r in writes:
                if r != 31 and (r not in regs or regs[r][0] != 'blend'):
                    regs[r] = UNKNOWN_CONTEXT
        if 22 in writes:  # the parent's context counts only before x22 is written
            for r in [r for r, term in regs.items() if term == ('callee',)]:
                del regs[r]
        if stored is None:
            return
        offset = effect.offset
        eights = not effect.vector and effect.width == 8 and len(effect.registers) <= 2
        if effect.kind == 'load':
            if base is not None and base[0] == 'ctx' and base[1] is not None and offset is not None and eights:
                for i, r in enumerate(effect.registers):
                    k = base[1] + offset + 8 * i
                    term = state.context.get(k)
                    if term is None or r == 31 or effect.registers.count(r) != 1 or number and r == effect.rn:
                        continue
                    regs[r] = term
                    inner = term[1]
                    came[r] = frozenset({(place, k, 'table' if inner[0] == 'metadata' else 'target')})
            return
        # A store. The parent's context is not carried through the frame.
        for d in [d for d, term in state.slots.items() if term[0] in ('callee', 'unauthed')]:
            del state.slots[d]
        # §8.1: a `context(d)` that is stored, but for x22 itself.
        self.note(place, 'store', {term[1] for r, term in zip(effect.registers, stored)
                                   if r != 22 and term is not None and term[0] == 'ctx' and term[1] is not None})
        other = None
        if (number and effect.step is None or W.is_register_offset(word)) and W.rm(word) != 31:
            other = regs.get(W.rm(word))
        context = state.context
        if other == UNKNOWN_CONTEXT:
            context.clear()
        if base is None or base[0] != 'ctx':
            return
        if base[1] is None or offset is None:
            context.clear()
            return
        at = base[1] + offset
        whole = eights and effect.kind == 'store'
        parts = [(at + 8 * i, 8) for i in range(len(effect.registers))] if whole else [(at, effect.size)]
        for i, (k, size) in enumerate(parts):
            for slot in [slot for slot in context if slot < k + size and slot + 8 > k]:
                del context[slot]
            if whole and context_table(stored[i]) and k not in self.excluded:
                context[k] = stored[i]
        if len(context) > CONTEXT_LIMIT:
            self.over = True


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
    if kinds == {'functions'}:
        found = a[1] | b[1]
        return NOTHING if len(found) > PASSED_LIMIT else ('functions', found)
    return NOTHING


# §5.2: what the witness of a requirement is, by the end of the symbol of the requirement and by its kind.
# M §3: the lists whose entries lead to records, and what stands there.
RECORD_LISTS = {'__swift5_types': 'type', '__swift5_types2': 'type', '__swift5_protos': 'protocol',
                '__swift5_proto': 'conformance'}
WITNESS_SYMBOLS = {'Tl': 'type', 'Tb': 'conformance', 'Tn': 'conformance'}
WITNESS_KINDS = {0: 'conformance', **dict.fromkeys(range(1, 5), F.Declaration('open')), 7: 'type', 8: 'conformance'}

# §5.3, imported metadata: the names that state a type, at the symbol or 8 bytes behind it.
FULL_RECORDS = re.compile(r'\$s(ytN|ypN|yXlN|B[A-Za-z0-9_]+N)')
ADDRESS_POINTS = re.compile(r'\$s(S[JSWbdfisuvw]N|(?!B)[A-Za-z0-9_]*(VN|ON|CN))')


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


def copied(thing):
    """A copy whose own tables can be changed without changing those of `thing`."""
    found = copy.copy(thing)
    for name, held in vars(thing).items():
        if type(held) in (dict, set, list):
            setattr(found, name, held.copy())
    return found


class Reader:
    def __init__(self, data: bytes):
        # S reads F, F reads M: an image that one of them refuses is refused with its code.
        self.s = S.Reader(data)
        self.metadata_addresses: dict = {}
        self.unsourced: list = []
        self.async_functions: set = set()
        mapped = self.s.map
        early: dict = {}
        items = [mapped]
        while items:
            item = items.pop()
            if isinstance(item, dict):
                if 'asyncRecord' in item and 'function' in item:
                    self.async_functions.add(int(item['function'], 16))
                    early[int(item['asyncRecord'], 16)] = int(item['function'], 16)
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
        self.based: dict = {}
        self.open_functions: dict = {}
        self.words_inside = None
        self.failing: dict = {}  # f: the place by which it fails condition 3 or 5 of §5.2
        self.ways = None  # f: the slot or the word that gives its address
        self.own_read = None  # the words that count from their own address alone
        self.anchors_formed = None
        self.handled = None
        self.taking: dict = {}  # (address, register): whether the code there takes it as it is
        self.other_words = None  # the code words by address
        self.tails: set = set()  # word indices of the tail calls
        self.data = data
        self.records = early  # address of an async function pointer record: its function
        self.checks = None  # where the checks of the return address stand
        self.records_of_data = False  # whether D's records have been read
        self.async_marked: dict = {}
        self.predecessors: dict = {}
        self.context_memo: dict = {}
        self.transparent_memo: dict = {}  # a value witness call: whether its row has a convention
        self.users_memo: dict = {}
        self.takes_memo: dict = {}
        # §5.4: the starts at which x20 can hold an error.
        self.async_parts = {int(e['function'], 16) for key in ('asyncContinuations', 'asyncReturns')
                            for e in mapped.get(key, ()) if 'function' in e}
        self.destroyers: dict = {}  # box destroyer: the metadata words of its context
        self.led_methods = None  # the receiver functions that a relative word leads to
        self.receiver_memo: dict = {}  # class: the offsets of its metadata that hold a type
        self.unfixed = None  # the symbols that a slot binds which can be written after load
        self.internal: dict = {}
        self.not_internal: dict = {}
        self.coroutine_rests: set = set()  # §5.4, kept memory, clause 3: the starts of those functions
        self.async_keepers: set = set()  # and those of clause 1
        self.values: dict = {}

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

    def anchor_words(self, flow):
        """§3: the words that form the anchor or the table of a table jump or open switch for that jump
        alone: an ADR, or the ADD behind an ADRP, whose register the jump's ADD (the anchor) or table load
        (the table) writes over, with nothing between that reads it. An ADR that gives its own address as
        the anchor, as arm64e code does, need not be written over: no label of the source stands there."""
        found = self.anchors_formed
        if found is not None:
            return found
        found = self.anchors_formed = set()
        self.tables_read = set()  # the loads whose use of the table is that of their own jump alone
        for index, (table, _, anchor) in self.edges.items():
            number = bisect_right(flow.starts, index) - 1
            first = flow.starts[number]
            block = index
            while block > first and block not in self.leaders and flow.ops[block - 1][0] not in D.ENDS:
                block -= 1
            self.m.work(index - block + 1)
            add = self.written(flow, branch_form(flow.words[index])[1], index, block)
            if add is None or W.add_x_shifted_left(flow.words[add]) is None:
                continue
            operands = (W.rn(flow.words[add]), W.rm(flow.words[add]))
            for entry in operands:
                load = self.written(flow, entry, add, block)
                if load is None or flow.ops[load][0] != D.MEMORY or flow.ops[load][1].rn is None:
                    continue
                # The other operand is the anchor, the base of the load is the table.
                for register, value, consumer in ((operands[operands[0] == entry], anchor, add),
                                                  (flow.ops[load][1].rn, table, load)):
                    formed = self.written(flow, register, consumer, block)
                    if formed is None:
                        continue
                    word, address = flow.words[formed], flow.base + 4 * formed
                    own = consumer == add and value == address and W.is_adr(word)
                    if W.rd(flow.words[consumer]) != register and not own:
                        continue
                    added_to = W.add_x_immediate(word)
                    if not (W.is_adr(word) and A.decode_effect(word, address).value == value
                            or added_to is not None and added_to[2] == value & 0xFFF):
                        continue
                    if not any(self.may_read(flow, i, register) for i in range(formed + 1, consumer)):
                        found.add(formed)
                        if consumer == load:
                            self.tables_read.add(load)
        return found

    def may_read(self, flow, index, register):
        """§3: whether a word between the forming word and its use can give the register away."""
        what, word = flow.ops[index][0], flow.words[index]
        # An atomic can store a register that no field names: CASP its second ones.
        if what == D.MEMORY and flow.ops[index][1].kind == 'update':
            return True
        return (what in (D.B, D.COND, D.BR, D.RET, D.TRAP, D.BL, D.BLR, D.REFUSED, D.DATA)
                or index in self.leaders
                or W.names_register(word, register))

    def page_sums(self, flow, number, immediates, forming):
        """§3, where a page goes: the sums of each ADRP of the function with the 64-bit ADDs that its page
        reaches, or with each ADD of the function where sight of the page is lost. `immediates` are those of
        the ADDs that are not left out, `forming` the words that are."""
        pages: dict = {}  # page: [(word behind an ADRP of it, its register)]
        for index in range(flow.starts[number], flow.ends[number]):
            word = flow.words[index]
            if flow.ops[index][0] != D.DATA and W.is_adrp(word):
                page = A.decode_effect(word, flow.base + 4 * index).value
                pages.setdefault(page, []).append((index + 1, W.rd(word)))
        found = set()
        for page, places in pages.items():
            reached = self.page_reach(flow, number, places, forming)
            found.update((page + immediate) & MASK for immediate in (immediates if reached is None else reached))
        return found

    def page_reach(self, flow, number, places, forming):
        """§3: the immediates of the ADDs that the page in `places`, [(word, register that holds it)], reaches,
        or None when sight of it is lost."""
        first, end = flow.starts[number], flow.ends[number]
        reached, stack, seen = set(), list(places), set()
        while stack:
            at = stack.pop()
            index, register = at
            if register == 31 or at in seen:
                continue
            seen.add(at)
            self.m.work(1)
            # A register that the code behind a return or a jump out can read: x0-x8 and x19-x29.
            left = register <= 8 or 19 <= register <= 29
            if not first <= index < end:  # by a direct branch or a fall-through
                if left or self.takes(flow, flow.base + 4 * index, register):
                    return None
                continue
            what, effect, written, writeback = flow.ops[index]
            word = flow.words[index]
            if what in (D.DATA, D.REFUSED):
                return None
            if what in (D.BL, D.BLR):
                if what == D.BLR and reads_of_branch(word, effect, register):
                    return None
                # The unwinder enters a landing pad with x19-x28 as they were at the call.
                if number in self.handlers(flow) or register <= 8 or register in (20, 22):
                    return None
                if register != 30:  # a callee can leave any other register as it was
                    if what == D.BL and self.takes(flow, effect.target, register):
                        return None  # it can be an outlined function that finishes the address
                    stack.append((index + 1, register))
            elif what == D.BR:
                # A BR that nothing explains can lead to a word of this function, as a computed goto does.
                if reads_of_branch(word, effect, register) or index not in self.edges:
                    return None
                stack.extend(((address - flow.base) // 4, register) for address in self.edges[index][1])
            elif what == D.RET:
                if reads_of_branch(word, effect, register) or left:
                    return None
            elif what == D.B:
                stack.append(((flow.ops[index][3] - flow.base) // 4, register))
            else:
                add = W.add_x_immediate(word)
                if add is not None and add[1] == register:
                    if index not in forming:
                        reached.add(add[2])
                elif W.moved_register_x(word) == register:
                    stack.append((index + 1, W.rd(word)))
                else:
                    # PAC, AUT and XPAC have no effect of their own here: they change Rd.
                    read = (W.rd(word), W.rn(word)) if effect is None else \
                        tuple(D.source_registers(word, effect)) + W.hint_reads(word)
                    only_base = (what == D.MEMORY and effect.rn == register and read.count(register) == 1
                                 and effect.offset is not None and not writeback)
                    if register in read and not only_base:
                        return None
                if what == D.TRAP:
                    continue
                if what == D.COND:
                    stack.append(((flow.ops[index][3] - flow.base) // 4, register))
                if register not in written or what == D.MEMORY and effect.vector and effect.rn != register:
                    stack.append((index + 1, register))
        return reached

    def takes(self, flow, address, register):
        """§3: whether the code at `address` takes `register` as it is: a path from there, through functions
        too, comes to a word that reads it before one writes it."""
        known = self.taking.get((address, register))
        if known is not None:
            return known
        before, stack = {address: None}, [address]  # each word passed, with the one it was reached from
        while stack:
            at = stack.pop()
            found = self.taking.get((at, register))
            if found is False:
                continue
            read, following = (True, ()) if found else self.taken_by(flow, at, register)
            if read:  # and so does each word on the way here
                while at is not None:
                    self.taking[at, register] = True
                    at = before[at]
                return True
            for target in following:
                if target not in before:
                    before[target] = at
                    stack.append(target)
        for at in before:
            self.taking[at, register] = False
        return False

    def taken_by(self, flow, address, register):
        """§3: of the word at `address`, whether it reads `register`, and else the words that a path goes on to
        with the register as it was."""
        self.m.work(1)
        index = (address - flow.base) // 4
        inside = 0 <= index < len(flow.words)
        if inside:
            word, op = flow.words[index], flow.ops[index]
        else:  # another section of code; a stub, a data word and what is no code end the path
            if self.other_words is None:
                self.other_words = dict(self.code_words())
            word = self.other_words.get(address)
            if word is None:
                return False, ()
            form = branch_form(word) is not None or word in (0xD65F0BFF, 0xD65F0FFF)
            op = added(word) if form else D.classify(word, address)
        what, effect, written, target = op
        if what == D.DATA:
            return False, ()
        if what == D.REFUSED:
            return True, ()
        following = address + 4
        if what == D.BL:
            return False, (effect.target, following)
        if what == D.B:
            return False, (target,)
        if what in (D.BR, D.RET, D.BLR):
            if reads_of_branch(word, effect, register):
                return True, ()
            if what == D.BLR:
                return False, (following,)
            return False, self.edges[index][1] if what == D.BR and inside and index in self.edges else ()
        # A store of general registers into the frame (D §4.4) is how a callee saves them: it reads its base alone.
        # Atomics and store exclusives are of another kind.
        if (what == D.MEMORY and effect.kind == 'store' and not effect.vector and effect.rn in (29, 31)
                and effect.offset is not None):
            if register == effect.rn:
                return True, ()
        else:
            read = (W.rd(word), W.rn(word)) if effect is None else \
                tuple(D.source_registers(word, effect)) + W.hint_reads(word)
            if register in read:
                return True, ()
        if what == D.TRAP or register in written and not (what == D.MEMORY and effect.vector
                                                          and effect.rn != register):
            return False, ()
        return False, (target, following) if what == D.COND else (following,)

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
        # §3, §5: an ADR of any code word, in a function or not, states and gives its address. One that
        # forms an anchor gives it too, and states it only for its jump.
        anchors = {flow.base + 4 * index for index in self.anchor_words(flow)}
        named = self.named_addresses = set(self.symbol_values())  # §5.2: from which relative words can count
        named.update(found[1] for _, found in self.entry_pointers() if found[0] == 'local')
        named.update(self.exports or ())
        for address, word in self.code_words():
            if W.is_adr(word):
                value = A.decode_effect(word, address).value
                named.add(value)
                if address not in anchors:
                    stated.add(value)
                given.update(leads_to(value))
        # §3: the words that form the anchor of a table jump for that jump state nothing for "closed inside".
        forming = self.anchor_words(flow)
        starts = [flow.base + 4 * start for start in flow.starts]
        # by the number of a function, the starts of functions that its words give as a value
        starts_given: list = [set() for _ in starts]
        self.states = states = [set() for _ in starts]  # §8.1: the addresses that the words of a function state
        for number, start in enumerate(flow.starts):
            end = flow.ends[number]
            immediates, counted = set(), set()
            left_out = False  # an ADD of the function forms an anchor
            self.m.work(end - start)
            for index in range(start, end):
                op = flow.ops[index]
                if op[0] == D.DATA:
                    continue
                word = flow.words[index]
                if W.add_x_immediate(word) is not None:
                    immediates.add(W.add_x_immediate(word)[2])
                    if index in forming:
                        left_out = True
                    else:
                        counted.add(W.add_x_immediate(word)[2])
                elif W.is_adr(word):
                    value = A.decode_effect(word, flow.base + 4 * index).value
                    if index not in forming:
                        stated.add(value)
                        starts_given[number].add(value)
                        states[number].add(value)
                    given.update(leads_to(value))
            # §3, where a page goes: an ADRP goes only with the ADDs that its page reaches. §5.2 leaves no word out.
            formed = self.page_sums(flow, number, immediates, frozenset()) if immediates else set()
            for value in formed:
                named.add(value)
                given.update(leads_to(value))
            # §3: for "closed inside" the words of the anchors are left out.
            if counted:
                sums = self.page_sums(flow, number, counted, forming) if left_out else formed
                stated.update(sums)
                starts_given[number].update(sums)
                states[number].update(sums)
        uses = DataFlow(flow.base, flow.words, [flow.base + 4 * start for start in flow.starts], flow.data,
                        self.stubs.stub_symbol, self.bound_symbol).facts()[0]
        slots_to = {slot: found[1] for slot, found in self.entry_pointers() if found[0] == 'local'}
        named.update(use[0] for use in uses)
        for use in uses:
            index = (use[2] - flow.base) // 4
            if not (index in forming or use[1] == 'table' and index in self.tables_read):
                stated.add(use[0])
                number = bisect_right(flow.starts, index) - 1
                if number >= 0:
                    starts_given[number].update((use[0], slots_to.get(use[0])))
                    states[number].add(use[0])
        for address in {use[0] for use in uses}:
            given.update(leads_to(address))
        self.declared = declared | set(methods)
        for key in ('asyncEntries', 'asyncContinuations', 'asyncReturns'):
            self.declared.update(int(e['function'], 16) for e in mapped.get(key, ()) if 'function' in e)
        self.pointed, self.given = led_all, given
        self.stated = stated
        ordered = sorted(stated)
        unread = self.unread = self.pointers_unread()
        self.m.work(len(ordered) + len(flow.starts) + len(self.edges) + len(flow.words))
        for number, start in enumerate(starts):
            end = flow.base + 4 * flow.ends[number]
            index = bisect_right(ordered, start)
            if unread or index < len(ordered) and ordered[index] < end:
                self.open_functions[number] = None if unread else ordered[index]
            elif start in starts_given[number] or any(start in starts_given[n] for n in self.walked_from(flow, number)):
                self.open_functions[number] = start
            elif any(flow.ops[i][0] == D.BR for i in range(flow.starts[number], flow.ends[number])):
                back = flow.own_return(number)  # only a BR asks whether the function is closed inside
                if back is not None:
                    self.open_functions[number] = back

        def conditions(function):
            """§5: conditions 3 and 4 of a receiver."""
            return (self.exports is not None and self.exports.get(function, 0) <= 1
                    and function not in entered and function not in given)

        # §3: without all the pointers there is no receiver and no value witness.
        if unread:
            return

        self.destroyers = self.box_destroyers(flow, leads_to)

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

    # §5.3 Box destroyers -------------------------------------------------------

    def box_destroyers(self, flow, leads_to):
        """§5.3: {function: the offsets that are a metadata word of every box record that names it}."""
        descriptors = {int(r['address'], 16): r for r in self.static_document['records']
                       if r.get('kind') == 'captureDescriptor' and r.get('state') == 'proven'}
        slots = dict(self.entry_pointers())
        starts = {flow.base + 4 * start for start in flow.starts}
        image = self.image
        records: dict = {}  # f: [(the slot that names it, its metadata words)]
        for slot, found in slots.items():
            p = slot - 16
            if found[0] != 'local' or found[1] not in descriptors or p < 16 or p % 8 or p in slots:
                continue
            named = slots.get(p - 16)
            if (not named or named[0] != 'local' or named[1] not in starts or not image.mapped(p, 16)
                    or int.from_bytes(image.read(p, 8), 'little') != 0x400):
                continue
            offset = int.from_bytes(image.read(p + 8, 4), 'little')
            if offset < 16 or offset % 8:  # the words at 0 and 8 are the header of the object
                continue
            words = self.metadata_words(found[1], descriptors[found[1]], offset)
            records.setdefault(named[1], []).append((p - 16, words))
        naming: dict = {}  # f: the slots by which its box records name it
        for f, named in records.items():
            self.m.work(len(named))
            naming[f] = {at for at, _ in named}
        others = set()  # functions that another pointer slot leads to
        for slot, found in slots.items():
            if found[0] == 'local':
                for f in leads_to(found[1]):
                    self.m.work(1)
                    if f in records and slot not in naming[f]:
                        others.add(f)
        if records:
            others.update(self.word_led(records, slots))  # and those that a relative word leads to
        entries, thread = self.entry_points()
        found = {}
        for f, named in records.items():
            if (f in others or f in self.branches_to or f in self.given or f in self.declared or f in entries
                    or thread or self.exports is None or f in self.exports):
                continue
            words = frozenset.intersection(*(words for _, words in named))
            self.m.work(1 + len(named))
            if words:
                found[f] = words
        return found

    def metadata_words(self, address, record, offset):
        """§5.3: the offsets in a context at which the descriptor at `address` says that metadata stands."""
        found = set()
        first = address + 12 + 4 * record.get('captures', 0)
        for n in range(record.get('sources', 0)):
            self.m.work(1)
            at = first + 8 * n
            name, source = (self.reference_text(at + 4 * i) for i in (0, 1))
            if name is None:
                return frozenset()  # a type name that cannot be read to its end
            if source is None or None in source or name[-2:] == [0x51, 0x50]:  # QP: a pack
                continue
            matched = re.fullmatch(rb'B(0|[1-9][0-9]{0,8})', bytes(source))
            if matched and int(matched[1]) < record.get('bindings', 0):
                found.add(offset + 8 * int(matched[1]))
        return frozenset(found)

    def reference_text(self, at):
        """The mangled string that the relative reference at `at` leads to, a symbolic reference in it as one
        None, or None when the reference is null or the string cannot be read to its end."""
        if not self.image.mapped(at, 4) or not self.image.i32(at):
            return None
        return self.reference_text_at(at + self.image.i32(at))

    def reference_text_at(self, position):
        """The mangled string at an address, as `reference_text` gives it."""
        found = []
        while len(found) <= 4096:
            if position < 0 or not self.image.mapped(position, 1):
                return None
            byte = self.image.read(position, 1)[0]
            if not byte:
                return found
            self.m.work(1)
            if byte <= 0x1F:
                size = 5 if byte <= 0x17 else 9
                if not self.image.mapped(position, size):
                    return None
                found.append(None)
            else:
                size = 1
                found.append(byte)
            position += size
        return None

    def captured(self, t, function):
        """§5.3: whether `t` is a metadata word of the context of a box destroyer."""
        return (t[0] == 'load' and t[1] == ('arg', 20) and mark_of(t) is None and mark_of(t[1]) is None
                and t[2] in self.destroyers.get(function, ()))

    # §5.3 The generic arguments of the class of self ---------------------------

    def self_argument(self, t, function):
        """§5.3: whether `t` is a generic argument read from the class metadata of the receiver object."""
        if t[0] != 'load' or mark_of(t) is not None:
            return False
        c = t[1]
        if isa_load(c) != ('arg', 20) or mark_of(c[1]) is not None or self.other_mark(c):
            return False
        found = self.receivers.get(function)
        if not found or not found[1] or not self.class_of(('type', found[0])):
            return False
        if self.led_methods is None:
            self.led_methods = self.methods_led()
        if function in self.led_methods:
            return False
        words = self.receiver_memo.get(found[0])
        if words is None:
            words = self.receiver_memo[found[0]] = self.argument_words(found[0])
        return t[2] in words

    def shape_in(self, term, function):
        """§5.3: the shape of a term in a function; an argument of self is one value, whether its class came from
        `load(arg(x20), 0)` or from `isa(arg(x20))`."""
        offsets, below = [], term
        while below[0] == 'load':
            if self.self_argument(below, function):
                return ('selfArgument', below[2]), tuple(offsets)
            offsets.append(below[2])
            below = below[1]
        return shape(term)

    def methods_led(self):
        """§5.3: the receiver functions that a relative word other than a method or override entry leads to."""
        entries = {int(element['address'], 16) + size
                   for known in self.s.map['types']
                   for key, size in (('methods', 4), ('overrides', 8)) for element in known.get(key, ())}
        self.m.work(len(entries))
        return self.word_led(self.receivers, dict(self.entry_pointers()), entries)

    def argument_words(self, identity):
        """§5.3: the offsets in the metadata of an object of class `identity` that hold a type."""
        classes = {identity} | self.chains.get(identity, set())
        if any(self.s.types.get(a, {}).get('kind') != 'class' or
               {'resilientSuperclass', 'negativeImmediateMembers'} & set(self.s.types[a].get('traits', ()))
               for a in classes):
            return frozenset()
        types, others = set(), set()
        for address in classes:
            context = self.s.types[address].get('generic')
            if context is None:
                continue
            parameters, requirements = context.get('parameters', []), context.get('requirements', [])
            self.m.work(1 + len(parameters) + len(requirements))
            if (any(parameter['kind'] == 'pack' for parameter in parameters)
                    or any('declined' in r and r['declined'] != 'objcProtocolReference'
                           or 'declined' in r.get('protocol', {}) for r in requirements)
                    or not self.image.mapped(address + 28, 8)):
                continue
            positive, immediate = struct.unpack('<2I', self.image.read(address + 28, 8))
            if not 2 <= positive - immediate <= 1 << 20:
                continue
            offset = 8 * (positive - immediate)
            for parameter in parameters:
                if parameter.get('key'):
                    (types if parameter['kind'] == 'type' else others).add(offset)
                    offset += 8
            for requirement in requirements:
                if requirement.get('kind') == 'conformance' and requirement.get('key') and 'declined' not in requirement:
                    others.add(offset)
                    offset += 8
        return frozenset(types - others)

    # §5.3 Imported metadata ----------------------------------------------------

    def fixed(self, symbol):
        """§5.3: whether no pointer slot that binds `symbol` can be written after load."""
        if self.unread:  # without all the pointers, a writable slot may be missed
            return False
        if self.unfixed is None:
            places = self.writable_places()
            self.unfixed = {found[1] for slot, found in self.entry_pointers()
                            if found[0] == 'import' and any(low <= slot < high for low, high in places)}
        return symbol not in self.unfixed

    def writable_places(self):
        """The ranges in which a slot can be written: writable segments, `__got` and `__auth_got` left out."""
        data, position, found = self.image.data, 32, []
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == 0x19:
                low, length = struct.unpack_from('<2Q', data, position + 24)
                protection, count, flags = (struct.unpack_from('<I', data, position + 60 + 4 * i)[0] for i in (0, 1, 2))
                if protection & 2 and not flags & 0x10:
                    ranges = [(low, low + length)]
                    for i in range(count):
                        header = position + 72 + 80 * i
                        if data[header:header + 16].rstrip(b'\0') in (b'__got', b'__auth_got'):
                            start, extent = struct.unpack_from('<2Q', data, header + 32)
                            ranges = [part for a, b in ranges
                                      for part in ((a, min(b, start)), (max(a, start + extent), b))
                                      if part[0] < part[1]]
                    found += ranges
            position += size
        return found

    def imported_metadata(self, m):
        """§5.3: the symbol whose name states that `m` is metadata, or None."""
        if m[0] == 'import':
            names, symbol = ADDRESS_POINTS, m[1]
        elif m[0] == 'plus' and m[1][0] == 'import' and m[2] == 8 and mark_of(m[1]) is None:
            names, symbol = FULL_RECORDS, m[1][1]
        else:
            return None
        return symbol if mark_of(m) is None and names.fullmatch(symbol) and self.fixed(symbol) else None

    # §3 Other entries ----------------------------------------------------------

    def handlers(self, flow):
        """`handler_functions`, read once."""
        if self.handled is None:
            self.handled = self.handler_functions(flow)
        return self.handled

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
        self.async_returns: set = set()
        self.direct: dict = {}  # word index of a direct async call: the function of its record
        for index, number in sites:
            form, register, _ = branch_form(flow.words[index])
            if not form.startswith('br') or index in self.edges:
                continue
            regs = flow.sites.get(flow.base + 4 * index, {})
            v = None if register == 31 else regs.get(register)
            low, high = flow.base + 4 * flow.starts[number], flow.base + 4 * flow.ends[number]
            if self.async_return(flow, index, number, v):
                self.tails.add(index)
                self.async_returns.add(index)
                continue
            found_record = self.direct_call(flow, index, number, v)
            if found_record is not None:
                self.tails.add(index)
                self.direct[index] = found_record
                continue
            leaves = (v is not None and (v[0] == 'import' or v[0] == 'a' and not low <= v[1] < high)
                      and regs.get(31) == ('s', 0) and index not in flow.behind_calls(number))
            loaded = v is not None and (v[0] == 'load' or v[0] == 'code' and v[1][0] == 'load')
            if leaves or number not in self.open_functions and self.loaded_jump(flow, index, number, v, loaded):
                self.tails.add(index)
            elif (v is not None and v[0] == 'load' and witness_form(v)
                    and self.frame_released(flow, index, number)):
                self.tails.add(index)
                self.witness_jumps.append((index, number))
            elif self.whole_jump(flow, index, number, v):
                self.tails.add(index)
            else:
                found.setdefault(number, []).append(('br', index, None if v is None else v[0]))
        for index, _ in sites:  # a constant target behind the start of a function
            register = branch_form(flow.words[index])[1]
            v = None if register == 31 else flow.sites.get(flow.base + 4 * index, {}).get(register)
            v = v[1] if v is not None and v[0] == 'code' else v
            into = flow.number_of(v[1]) if v is not None and v[0] == 'a' else None
            if into is not None and v[1] != flow.base + 4 * flow.starts[into]:
                found.setdefault(into, []).append(('middle', index, None))
        for number, start in enumerate(flow.starts):
            for index in range(start, flow.ends[number]):
                op = flow.ops[index]
                if op[0] not in (D.B, D.BL, D.COND):
                    continue
                target = (op[3] - flow.base) // 4
                into = flow.number_of(op[3])
                if into is not None and (into != number or op[0] == D.BL) and target != flow.starts[into]:
                    found.setdefault(into, []).append(('middle', index, None))
        for number in self.handlers(flow):
            found.setdefault(number, []).append(('handler', None, None))
        return found

    def loaded_jump(self, flow, index, number, v, loaded):
        """§3: whether the BR takes a loaded pointer: the term is a load or the jump is a pointer jump,
        the stack pointer holds what it held at the start, and no load of the two has a frame address
        as its base."""
        if not (loaded or self.pointer_jump(flow, index, number)):
            return False
        if flow.sites.get(flow.base + 4 * index, {}).get(31) != ('s', 0):
            return False
        if loaded:
            taken = v[1] if v[0] == 'code' else v
            return self.unframed(flow, number, taken[3])
        return True

    def unframed(self, flow, number, address):
        """§3: whether the load at an address is one of the function's own whose base holds no frame address.
        A load that the flow takes from a callee is none: nothing is said of its base. A load with several
        addresses is one when it is so at each."""
        return all(flow.starts[number] <= index < flow.ends[number]
                   and index not in self.frame_based(flow, number)
                   for index in ((a - flow.base) // 4 for a in places(address)))

    def frame_based(self, flow, number):
        """§3: the loads of the function whose base can hold a frame address. A register can when a
        path writes it from SP, or writes it by a word that is no load and no call and names such a
        register, or loads it from a frame word that such a register was stored to."""
        found = self.based.get(number)
        if found is not None:
            return found
        first, end = flow.starts[number], flow.ends[number]
        after: dict = {}
        preds = self.ways_into(flow, number)
        for i, several in preds.items():
            for before in several:
                after.setdefault(before, []).append(i)
        # A state is (the registers that can hold one, as bits, and the frame words as (base, offset)).
        # x29 holds the frame of the caller at the start.
        states = {i: (1 << 29, frozenset()) for i in range(first, end) if i == first or not preds.get(i)}
        pending, found = list(states), set()
        while pending:
            i = pending.pop()
            held, slots = states[i]
            self.m.work(1 + len(slots))
            what, effect, written, writeback = flow.ops[i]
            word = flow.words[i]
            if what in (D.BL, D.BLR):
                held &= ~(0x3FFFF | 1 << 30)
            elif what == D.MEMORY:
                base = effect.rn is not None and bool((held | 1 << 31) >> effect.rn & 1)
                if base and effect.kind == 'load':
                    found.add(i)
                placed = effect.rn in (29, 31) and effect.offset is not None and not effect.vector
                for n, r in enumerate(effect.registers):
                    key = (effect.rn, effect.offset + effect.width * n) if placed else None
                    if effect.kind != 'load':
                        if placed:
                            slots = slots | {key} if r != 31 and held >> r & 1 else slots - {key}
                    elif not (writeback and r == effect.rn):
                        held = held | 1 << r if key in slots else held & ~(1 << r)
                for r in written:
                    if r not in effect.registers and not (writeback and r == effect.rn):
                        held &= ~(1 << r)
            elif what not in (D.DATA, D.REFUSED):
                from_sp = W.adds_or_subtracts_from_sp(word)
                named = from_sp or any(r != 31 and held >> r & 1 for r in W.source_fields(word))
                for r in written:
                    held = held | 1 << r if named else held & ~(1 << r)
            for j in after.get(i, ()):
                before = states.get(j)
                joined = (held, slots) if before is None else (before[0] | held, before[1] | slots)
                if joined != before:
                    states[j] = joined
                    pending.append(j)
        self.based[number] = found
        return found

    def whole_jump(self, flow, index, number, v):
        """§3, jumps with a whole target: (1) the target was taken whole, (2) no address inside the
        function can be such a value, and (3) the function leaves as a tail call does."""
        if number in self.open_functions or number in self.led_inside(flow):
            return False
        if flow.sites.get(flow.base + 4 * index, {}).get(31) != ('s', 0):
            return False
        preds = self.ways_into(flow, number)
        if v is None:
            if not self.whole_on_every_path(flow, index, number, preds):
                return False
        else:
            taken = v[1] if v[0] == 'code' else v
            if taken[0] == 'word':
                # A word of the frame can be a sum that was spilled.
                if not self.unframed(flow, number, taken[1]):
                    return False
            elif taken[0] not in ('arg', 'stackArg', 'returned', 'load'):
                return False
            elif taken[0] == 'load' and not self.unframed(flow, number, taken[3]):
                return False
        return self.restored(flow, index, number, preds)

    @staticmethod
    def goes_through(flow, target):
        """Whether the flow goes through the function at an address (D §4.3)."""
        return (target in flow.function and flow.short(target) is not None
                and not flow.result(target, None)[0])

    def walked_from(self, flow, number):
        """The numbers of the functions that the flow of a function walks through (D §4.3)."""
        found, front = set(), {number}
        for _ in range(D.SHORT_DEPTH):
            called = {op[3] for n in front for op in flow.ops[flow.starts[n]:flow.ends[n]]
                      if op[0] in (D.BL, D.B, D.COND)}
            front = {flow.function[target] for target in called if self.goes_through(flow, target)} - found
            found |= front
        return found

    def led_inside(self, flow, own=False):
        """§3: the functions that a signed 32-bit word outside the code leads into behind their start. With `own`, as
        §5.5 asks: from its own address alone, and the words of the pointer slots too."""
        found = None if own else self.words_inside
        if found is None:
            starts = [flow.base + 4 * start for start in flow.starts]
            ends = [flow.base + 4 * end for end in flow.ends]
            found = set()
            if not own:
                self.words_inside = found

            class Inside:
                def __contains__(_, target):
                    number = bisect_right(starts, target) - 1
                    # §3: an instruction stands at a multiple of 4 only.
                    if number >= 0 and starts[number] < target < ends[number] and not target % 4:
                        found.add(number)
                    return False

            self.word_led(Inside(), () if own else dict(self.entry_pointers()), from_base=not own, behind=True)
        return found

    def ways_into(self, flow, number):
        """{word: the words of the function that lead to it}, over direct branches, fall-through and
        the cases of table jumps and open switches."""
        first, end = flow.starts[number], flow.ends[number]
        self.m.work(end - first)
        found: dict = {}
        for i in range(first, end):
            op = flow.ops[i]
            if i + 1 < end and op[0] not in (D.B, D.BR, D.RET, D.TRAP, D.DATA):
                found.setdefault(i + 1, []).append(i)
            if op[0] in (D.B, D.COND):
                target = (op[3] - flow.base) // 4
                if first <= target < end:
                    found.setdefault(target, []).append(i)
            if i in self.edges:
                for address in self.edges[i][1]:
                    found.setdefault((address - flow.base) // 4, []).append(i)
        return found

    def whole_on_every_path(self, flow, index, number, preds):
        """§3 (1): on every path the target register was last set by an 8-byte load, by a call, or
        is an argument or a context register from the start of the function."""
        first = flow.starts[number]
        stack, seen = [(index, branch_form(flow.words[index])[1])], set()
        while stack:
            at, register = stack.pop()
            if at == first:
                if not (register <= 8 or register in (20, 22)):
                    return False
            elif not preds.get(at):
                return False
            for i in preds.get(at, ()):
                if (i, register) in seen:
                    continue
                seen.add((i, register))
                self.m.work(1)
                op = what, effect, written, writeback = flow.ops[i]
                word = flow.words[i]
                if what in (D.BL, D.BLR):
                    if register <= 17 or register == 30:
                        # What a callee that the flow goes through does to the register is known: no call sets it.
                        if register > 1 or what == D.BL and self.goes_through(flow, op[3]):
                            return False
                    else:
                        stack.append((i, register))
                elif what in (D.REFUSED, D.DATA):
                    return False
                elif register not in written or what == PAC:
                    stack.append((i, register))
                elif what == D.MOVE and W.moved_register_x(word) not in (None, 31):
                    stack.append((i, W.moved_register_x(word)))
                elif not (what == D.MEMORY and effect.kind == 'load' and not effect.vector
                          and effect.width == 8 and register in effect.registers
                          and effect.rn is not None and i not in self.frame_based(flow, number)
                          and not (writeback and register == effect.rn)):
                    return False
        return True

    def restored(self, flow, index, number, preds):
        """§3 (3): x29, x30 and each of x19-x28 that the function stores in its frame are, on every
        path back from the BR, last written by a load from the frame, or not written."""
        first, end = flow.starts[number], flow.ends[number]
        saved = {29, 30}
        for i in range(first, end):
            what, effect, _, _ = flow.ops[i]
            if what == D.MEMORY and effect.kind != 'load' and not effect.vector and effect.rn in (29, 31):
                saved.update(r for r in effect.registers if 19 <= r <= 28)
        if self.is_async(flow, number):
            saved.discard(22)
        for register in sorted(saved):
            stack, seen = [index], set()
            while stack:
                at = stack.pop()
                for i in preds.get(at, ()):
                    if i in seen:
                        continue
                    seen.add(i)
                    self.m.work(1)
                    what, effect, written, _ = flow.ops[i]
                    if register == 30 and what in (D.BL, D.BLR):
                        return False
                    if what in (D.BL, D.BLR, PAC) or register not in written \
                            or register == 30 and flow.words[i] in LINK_SIGNS \
                            or register == 29 and W.is_and_x29(flow.words[i]):
                        stack.append(i)
                    elif not (what == D.MEMORY and effect.kind == 'load' and effect.rn in (29, 31)):
                        return False
        return True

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

    def return_checks(self, flow):
        """§3: where the four words of a check of the return address stand that the rules pass over."""
        found = self.checks
        if found is None:
            found = self.checks = set()
            if self.arm64e:
                cases = {target for _, targets, _ in self.edges.values() for target in targets}
                self.m.work(len(flow.words))
                for number, first in enumerate(flow.starts):
                    for i in range(first, flow.ends[number] - 4):
                        if flow.words[i] != RETURN_CHECK[0] or tuple(flow.words[i:i + 4]) != RETURN_CHECK \
                                or any(j in flow.data for j in range(i, i + 4)):
                            continue
                        for j in range(i, i + 5):
                            address = flow.base + 4 * j
                            sources = set(self.branches_to.get(address, ()))
                            if j == i + 4:
                                sources.discard(flow.base + 4 * (i + 2))
                            if sources or address in cases:
                                break
                        else:
                            found.add(i)
        return found

    def block_of(self, flow, index, first):
        """The first word of the block of the `BR` at `index`, as the rules that look backwards take it."""
        checks, block = self.return_checks(flow), index
        while block > first:
            if block - 4 >= first and block - 4 in checks:
                block -= 4
            elif block not in self.leaders and flow.ops[block - 1][0] not in D.ENDS:
                block -= 1
            else:
                break
        return block

    def written(self, flow, register, before, block):
        """D's `last_write`, over the checks of the return address: a search for X16 ends at one."""
        checks, index = self.return_checks(flow), before - 1
        while index >= block:
            if index - 3 in checks:
                if register == 16:
                    return None
                index -= 4
                continue
            if flow.ops[index][0] in (D.BL, D.BLR, D.REFUSED, D.DATA) or register in flow.ops[index][2]:
                return index
            index -= 1
        return None

    def pointer_jump(self, flow, index, number):
        """§3: whether the BR takes a pointer that was loaded as a whole."""
        first = flow.starts[number]
        block = self.block_of(flow, index, first)
        self.m.work(index - block + 1)
        register, before = branch_form(flow.words[index])[1], index
        while register != 31:
            before = self.written(flow, register, before, block)
            if before is None:
                return False
            what, effect, _, writeback = flow.ops[before]
            word = flow.words[before]
            if what == D.MOVE and W.moved_register_x(word) is not None:
                register = W.moved_register_x(word)
            elif what != PAC:
                return (before not in self.frame_based(flow, number) and what == D.MEMORY and effect.kind == 'load' and not effect.vector
                        and effect.width == 8 and len(effect.registers) <= 2 and register in effect.registers
                        and effect.rn is not None and effect.rn not in (29, 31)
                        and not (writeback and register == effect.rn))
        return False

    def stores_frame(self, flow, number):
        """§3: whether a word of the function stores x29 or x30."""
        first, end = flow.starts[number], flow.ends[number]
        self.m.work(end - first)
        for i in range(first, end):
            what, effect, _, _ = flow.ops[i]
            if (what == D.MEMORY and effect.kind != 'load' and not effect.vector
                    and (29 in effect.registers or 30 in effect.registers)):
                return True
        return False

    def frame_released(self, flow, index, number):
        """§3, witness jumps: the function stores x29 and x30 nowhere, or loads both again, in one
        word, in the 16 words before the BR, with no branch, call or return between."""
        first = flow.starts[number]
        if not self.stores_frame(flow, number):
            return True
        checks, i, counted = self.return_checks(flow), index, 0
        while counted < 16 and i > first:
            i -= 1
            if i - 3 in checks:
                i -= 3  # the four words count for none
                continue
            counted += 1
            what, effect, _, _ = flow.ops[i]
            word = flow.words[i]
            if what in D.ENDS or what in (D.BL, D.BLR) or branch_form(word) is not None:
                return False
            if what == D.MEMORY and effect.kind == 'load' and not effect.vector \
                    and {29, 30} <= set(effect.registers):
                return True
        return False

    def is_async(self, flow, number):
        if flow.base + 4 * flow.starts[number] in self.async_functions:
            return True
        found = self.async_marked.get(number)
        if found is None:
            first, end = flow.starts[number], flow.ends[number]
            self.m.work(end - first)
            found = self.async_marked[number] = any(
                flow.words[i] == FRAME_MARK and i not in flow.data for i in range(first, end))
        return found

    def async_return(self, flow, index, number, v):
        """§3, async returns: every stretch back from the branch meets conditions 1 to 4."""
        register = branch_form(flow.words[index])[1]
        if v is not None and v[0] in ('import', 'a') or register == 31:
            return False
        if not self.is_async(flow, number):
            return False
        first, stores = flow.starts[number], self.stores_frame(flow, number)
        block = self.block_of(flow, index, first)
        # [(the words of a stretch in the order in which they run, the first words of its blocks)]
        pending, finished, into = [(list(range(block, index + 1)), (block,))], 0, None
        while pending:
            words, blocks = pending.pop()
            self.m.work(len(words))
            met = self.stretch_meets(flow, words, stores)
            if met is False:
                return False
            if met:
                finished += 1
                continue
            top = blocks[-1]
            # Without all the pointers, no address is known to be stated by nothing.
            if top == first or self.unread or flow.base + 4 * top in self.stated:
                return False
            if into is None:
                into = self.ways_into(flow, number)
            ways: dict = {}  # the first word of a block with an edge to `top`: its last such word
            for source in into.get(top, ()):
                start = self.block_of(flow, source, first)
                self.m.work(source - start + 1)
                ways[start] = max(source, ways.get(start, source))
            if not ways or len(blocks) >= STRETCH_BLOCKS or finished + len(pending) + len(ways) > STRETCH_LIMIT:
                return False
            for start, source in sorted(ways.items()):
                if start in blocks:
                    return False
                pending.append((list(range(start, source + 1)) + words, (*blocks, start)))
        return True

    def stretch_meets(self, flow, words, stores):
        """§3, async returns: whether the stretch `words`, the BR last, meets conditions 1 to 4; None while it
        does not and more words in front of it could."""
        index = words[-1]
        form, register, modifier = branch_form(flow.words[index])
        checks, last = self.return_checks(flow), len(words) - 1

        def written(reg, before):
            """The position of the last write of `reg` in front of `before`: None without one, False where the
            search ends at a check of the return address."""
            k = before - 1
            while k >= 0:
                i = words[k]
                if i - 3 in checks:
                    if reg == 16:
                        return False
                    k -= 4
                    continue
                if flow.ops[i][0] in (D.BL, D.BLR, D.REFUSED, D.DATA) or reg in flow.ops[i][2]:
                    return k
                k -= 1
            return None

        def writes(k, r):
            what, effect, out, _ = flow.ops[words[k]]
            return r in out and not (effect.vector and effect.rn != r)

        def clean(start):
            """No call and nothing unknown from `start` to the branch."""
            return all(flow.ops[i][0] not in (D.BL, D.BLR, D.DATA, D.REFUSED) and flow.ops[i][1] is not None
                       for i in words[start:last])

        def kept(start):
            return not any(writes(k, 22) for k in range(start, last))

        def moved(k):
            return W.moved_register_x(flow.words[words[k]])

        def released():
            """Condition 1."""
            if not stores:
                return True
            k, counted = last, 0
            while counted < 16 and k > 0:
                k -= 1
                if words[k] - 3 in checks:
                    k -= 3  # the four words count for none
                    continue
                counted += 1
                what, effect, _, _ = flow.ops[words[k]]
                if what in D.ENDS or what in (D.BL, D.BLR) or branch_form(flow.words[words[k]]) is not None:
                    return False
                if what == D.MEMORY and effect.kind == 'load' and not effect.vector \
                        and {29, 30} <= set(effect.registers):
                    return True
            return None if counted < 16 else False

        def loaded():
            """Conditions 2 and 3."""
            target, load = register, last
            while True:
                load = written(target, load)
                if load is None:
                    return None
                if load is False:
                    return False
                what = flow.ops[words[load]][0]
                word = flow.words[words[load]]
                if what == D.MOVE and moved(load) not in (None, 31):
                    target = moved(load)
                elif what != PAC:
                    break
            pre = W.is_ldr_x_pre_8(word)
            context = W.rn(word)
            first_word, second_word = W.rd(word), W.ra(word)
            if pre or (W.ldr_x_unsigned(word) or (0, 0, 0))[2] == 1:
                if first_word != target:
                    return False
            else:
                # One half of a pair: LDP Xt, Xo, [Xb, #8] or LDP Xo, Xt, [Xb].
                halves = {'first': (first_word, second_word), 'second': (second_word, first_word)}
                taken, other = halves.get(W.ldp_x_offset(word), (None, None))
                if taken != target or other in (taken, context):
                    return False
            if context in (29, 31):
                return False
            if context == 22:  # a
                return not pre and clean(load) and kept(load + 1)
            if not pre and clean(load):  # c
                for k in range(load + 1, last):
                    if moved(k) == context and W.rd(flow.words[words[k]]) == 22:
                        if kept(k + 1):
                            return True
                        break
                    if writes(k, context):
                        break
            move = written(context, load)  # b
            if move is None:
                return None if clean(0) and kept(0) else False
            return (move is not False and moved(move) == 22 and W.rd(flow.words[words[move]]) == context
                    and clean(move) and kept(move))

        def signed():
            """Condition 4."""
            if not self.arm64e:
                return form == 'br'
            if form != 'braa' or modifier == 31:
                return False
            at = written(modifier, last)
            if at is None:
                return None
            return at is not False and W.movk_x_48(flow.words[words[at]]) == (modifier, 0xD707)

        met = []
        for condition in (signed, released, loaded):
            found = condition()
            if found is False:
                return False
            met.append(found)
        return None if None in met else True

    def direct_call(self, flow, index, number, v):
        """§3, direct async calls: the function of the record, or None."""
        form = branch_form(flow.words[index])[0]
        if form != 'br' or v is None or v[0] != 'code' or v[1][0] != 'a':
            return None
        function = self.async_record(v[1][1])
        if function is None or function not in flow.function or flow.symbol_of(function) is not None:
            return None
        return function if self.frame_released(flow, index, number) else None

    def async_record(self, address):
        """The function of the async function pointer record that F or D proves at `address`."""
        found = self.records.get(address)
        if found is None and not self.records_of_data:
            self.records_of_data = True
            try:
                document = D.Reader(self.data).document()
            except D.Refusal:
                return None
            for record in document.get('records', ()):
                if record.get('kind') != 'asyncFunctionPointer':
                    continue
                at = int(record['address'], 16)
                self.records.setdefault(at, self.image.direct(at))  # its first word leads to the function
            found = self.records.get(address)
        return found

    # §5.2 What the callers pass --------------------------------------------------

    def entry_points(self):
        """§5.2 condition 2: the address of `LC_MAIN`'s entry, and whether there is `LC_UNIXTHREAD`,
        `LC_ROUTINES_64` or a table of function variants."""
        data, position = self.image.data, 32
        entries, thread = set(), False
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == 0x80000028 and size >= 16:
                entries.add(self.image.base + struct.unpack_from('<Q', data, position + 8)[0])
            # A table of function variants names further entries, which no export says.
            thread = thread or command in (0x5, 0x1A, 0x37, 0x38)
            position += size
        return entries, thread

    def symbol_values(self):
        """§5.2: the values of the symbols of `LC_SYMTAB` that are in a section."""
        data, position = self.image.data, 32
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == 0x2 and size >= 24:
                offset, count = struct.unpack_from('<2I', data, position + 8)
                if offset + 16 * count <= len(data):
                    self.m.work(count)
                    for i in range(count):
                        _, kind, _, _, value = struct.unpack_from('<IBBHQ', data, offset + 16 * i)
                        if kind & 0xE0 == 0 and kind & 0x0E == 0x0E:
                            yield value
            position += size

    def names_of(self, blob):
        """§3: [(start, end)] of the names of a __swift5_typeref section, ascending."""
        found, failed, at, size = [], bytearray(len(blob)), 0, len(blob)
        while at < size:
            if not blob[at]:
                at += 1
                continue
            end, seen = at, []
            # A scan that comes to a byte of a failed one fails as that one did.
            while end < size and not failed[end]:
                byte = blob[end]
                if not byte:
                    break
                seen.append(end)
                if byte <= 0x17:
                    end += 5
                elif 0x21 <= byte <= 0x7E or byte == 0xFF:
                    end += 1
                else:
                    end = size
            self.m.work(len(seen) + 1)
            if end < size and not blob[end] and not failed[end]:
                found.append((at, end + 1))
                at = end + 1
                continue
            for index in seen:
                failed[index] = 1
            zero = blob.find(0, at + 1)
            at = size if zero < 0 else zero + 1
        return found

    def word_led(self, candidates, slots=(), passed=(), named=(), from_base=True, behind=False):
        """§5.2 condition 3: the candidates that a signed 32-bit word outside the code leads to.
        Without `from_base` each word counts from its own address alone (§5.5).
        With `behind` (§3, words that lead behind a start) a __swift5_typeref section gives the words at a multiple
        of 4 that are not inside a name.
        A word that stands in one of `slots` is part of a pointer and is passed over, as is one at a `passed` address. {candidate: the lowest such word}."""
        found: dict = {}
        image = self.image
        raw, own = self.s.f.targets.sections.raw, self.own_words()
        for segment in image.segments:
            for (name, _, _), (address, size, flags) in zip(segment.sections, raw[id(segment)]):
                typeref = name == b'__swift5_typeref'
                if flags & F.INSTRUCTIONS and not typeref:
                    continue
                # They say where functions start and end for the unwinder, which calls none of these starts.
                if segment.name == b'__TEXT' and name in (b'__unwind_info', b'__eh_frame'):
                    continue
                end = min(address + size, segment.address + segment.mapped)
                spelled = typeref and behind
                start = address if typeref else address + -address % 4
                if start + 4 > end or not image.mapped(start, end - start):
                    continue
                step = 1 if typeref else 4
                self.m.work((end - start) // step * (2 if named else 1))
                blob = image.read(start, end - start)
                positions = range(0, len(blob) - 3, step)
                if spelled:
                    names = self.names_of(blob)
                    begins = [first for first, _ in names]
                    positions = [at for at in range(-start % 4, len(blob) - 3, 4)
                                 if not ((k := bisect_right(begins, at) - 1) >= 0 and at + 4 <= names[k][1])]
                for at in positions:
                    if (start + at) & ~7 in slots or start + at in passed:
                        continue
                    value = int.from_bytes(blob[at:at + 4], 'little', signed=True)
                    targets = [(start + at + value) & MASK]
                    if from_base and start + at not in own:
                        targets.append((image.base + value) & MASK)
                        before = bisect_right(named, start + at) - 1
                        if before >= 0 and named[before] >= address:  # relative to a table that starts there
                            targets.append((named[before] + value) & MASK)
                    for target in targets:
                        if target in candidates:
                            found[target] = min(start + at, found.get(target, start + at))
        return found

    # §5.2 condition 3: the words that count from their own address alone -------

    def own_words(self):
        """§5.2: the addresses of the words of proven records, which count from their own address alone."""
        if self.own_read is None:
            self.own_read = self.words_of_records()
        return self.own_read

    def words_of_records(self):
        document, image = self.s.metadata, self.image
        slots = dict(self.entry_pointers())
        proven, extents = [], []
        for known in document['types']:
            at = int(known['address'], 16)
            size = 44 if known['kind'] == 'class' else 28
            extents.append((at, self.record_end('type', at), ('type', at)))
            fields = image.direct(at + 16)
            if fields is not None and image.mapped(fields, 16):
                extents.append((fields, fields + 16 + image.u16(fields + 10) * image.u32(fields + 12),
                                ('fields', fields)))
            size = self.type_header(known, at, size)
            if size:
                proven.append((at, at + size, ('type', at)))
        for known in document['protocols']:
            at = int(known['address'], 16)
            extents.append((at, self.record_end('protocol', at), ('protocol', at)))
        for known in document['conformances']:
            at = int(known['address'], 16)
            extents.append((at, self.record_end('conformance', at), ('conformance', at)))
            size = self.conformance_size(known, at, slots)
            if size:
                proven.append((at, at + size, ('conformance', at)))
        for name, (address, size) in image.record_sections.items():
            extents.append((address, address + size, None))
            # What an entry of a list leads to counts as a record of the list, also when M declines it.
            if name in RECORD_LISTS:
                self.m.work(size // 4)
                for entry in range(address, address + size - size % 4, 4):
                    if not image.mapped(entry, 4):
                        break
                    value = image.i32(entry)
                    target = entry + (value & ~3)
                    if value & 3:
                        found = slots.get(target)
                        target = found[1] if found and found[0] == 'local' else None
                    if value and target is not None:
                        kind = RECORD_LISTS[name]
                        extents.append((target, self.record_end(kind, target), (kind, target)))
        for slot in slots:
            extents.append((slot, slot + 8, None))
        # An address that M states behind the start of a record is another thing in it.
        starts, pending = {start for start, _, _ in proven}, [document]
        while pending:
            item = pending.pop()
            self.m.work(1)
            if isinstance(item, dict):
                if isinstance(item.get('address'), str):
                    at = int(item['address'], 16)
                    if at not in starts:
                        extents.append((at, at + 1, None))
                pending.extend(item.values())
            elif isinstance(item, list):
                pending.extend(item)
        extents += proven
        extents.sort(key=lambda extent: extent[:2])
        found: set = set()
        refused, reach, before = set(), -1, None
        # Two extents that share a byte refuse both, unless they are of one record.
        for start, end, record in extents:
            if start < reach and record != before:
                refused.update((record, before))
            if end > reach or start >= reach:
                reach, before = max(end, reach), record
        for start, end, record in proven:
            if record not in refused:
                self.m.work((end - start) // 4)
                found.update(range(start, end, 4))
        return found

    def record_end(self, kind, at):
        """§5.2: the end of the record of this kind at `at` as its flags and counts state it, proven or not; it ends in
        front of a part whose count cannot be read. It can lie behind the mapped bytes."""
        end = at + 1
        try:
            for end in getattr(self, kind + '_ends')(at):
                pass
        except D.M.Declined:
            pass
        return end

    def protocol_ends(self, at):
        flags = self.image.u32(at)
        if flags & 31 != 3:
            yield at + 4
            return
        end = at + 24
        yield end
        if flags & 0xFF00:  # the version of the layout
            return
        end += 12 * self.image.u32(at + 12)
        yield end
        yield end + 8 * self.image.u32(at + 16)

    def conformance_ends(self, at):
        yield at + 16
        flags = self.image.u32(at + 12)
        end = at + 16 + (4 if flags & 0x40 else 0) + 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24)
        yield end
        if flags & 0x10000:
            end += 4 + 8 * self.image.u32(end)
        yield end + (12 if flags & 0x20000 else 0) + (8 if flags & 0x80000 else 0)

    def type_ends(self, at):
        u16, u32, align4 = self.image.u16, self.image.u32, D.M.align4
        flags = u32(at)
        kind, size = D.M.CONTEXT_KINDS.get(flags & 31, (None, 0))
        if kind not in D.M.NOMINAL:
            yield at + 4
            return
        end = at + size
        yield end
        if flags & 0xFF00:
            return
        bits, generic, is_class = flags >> 16, flags & 0x80, kind == 'class'
        if generic:  # two pointers, then the generic context
            yield end + 8
            parts = u16(end + 14)
            end = align4(end + 16 + u16(end + 8)) + 12 * u16(end + 10)
            yield end
            if parts & 1:
                end += 4 + 8 * u16(end)
                yield end
            if parts & 2:
                protocols, last = u16(end), 0
                end += 2
                yield end
                if protocols & ~3:
                    return
                for bit in range(2):
                    if protocols >> bit & 1:
                        last = u16(end)
                        end += 2
                        yield end
                end = align4(end) + 12 * last
                yield end
            if parts & 4:
                end = align4(end)
                end += 4 + 4 * u32(end)
                yield end
            if parts & ~7:
                return
            end = align4(end)
        if is_class and bits & 0x2000:  # the resilient superclass
            end += 4
            yield end
        if bits & 3 == 3:
            return
        if bits & 3:
            end += 12 if bits & 1 else 4
            yield end
        if is_class:
            if bits & 0x8000:  # methods
                end += 8 + 8 * u32(end + 4)
                yield end
            if bits & 0x4000:  # overrides
                end += 4 + 12 * u32(end)
                yield end
            if bits & 0x2000 and u32(at + 28) & 1:  # the Objective-C stub
                end += 4
                yield end
        if generic and bits & 8:  # prespecialized metadata, for a class with accessors, and a token
            end += 8 + (8 if is_class else 4) * u32(end)
            yield end
        if flags & 0x20:  # invertible protocols
            end += 2
            yield end
        if not generic and bits & 8:  # the pointer to the singleton metadata
            end = align4(end) + 4
            yield end
        if is_class and bits & 0x40:  # default overrides
            end = align4(end)
            yield end + 4 + 12 * u32(end)

    def in_data(self, address, writable=False):
        """Whether 4 aligned bytes stand in a section without code, or in a data segment behind its bytes in the file;
        with `writable` in a data segment."""
        if address is None or address % 4:
            return False
        for segment in self.image.segments:
            if segment.address <= address and address + 4 <= segment.address + segment.size:
                data = segment.name.startswith(b'__DATA')
                if not self.image.mapped(address, 4):
                    return data
                flags = self.s.f.targets.sections.flags(address)
                return flags is not None and not flags & F.INSTRUCTIONS and (data or not writable)
        return False

    def leads_to_code(self, at, null=True):
        """Whether the direct word at `at` is null or leads to a function or an async record."""
        if self.image.direct(at) is None:
            return null
        return 'function' in self.s.f.targets.word(at)

    @staticmethod
    def without_refusal(item):
        pending = [item]
        while pending:
            item = pending.pop()
            if isinstance(item, dict):
                if 'declined' in item:
                    return False
                pending.extend(item.values())
            elif isinstance(item, list):
                pending.extend(item)
        return True

    def type_header(self, known, at, size):
        """§5.2: the length of the fixed part of a type descriptor and the two pointers behind it, or 0."""
        image, traits = self.image, known.get('traits', ())
        if (known.get('declined') or known.get('unrecognizedFlags') or not known.get('module')
                or not image.i32(at + 4) or not image.i32(at + 8) or not self.leads_to_code(at + 12)):
            return 0
        if image.i32(at + 16) and known['fieldMetadata'] != 'read':
            return 0
        if known['kind'] == 'class':
            if image.i32(at + 20) and not self.without_refusal(known.get('superclass', {'declined': ''})):
                return 0
            if 'resilientSuperclass' in traits and (
                    not self.in_data(image.direct(at + 24)) or image.u32(at + 28) > 1):
                return 0
        if 'generic' in traits:
            pattern = image.direct(at + size + 4)
            if (not self.in_data(image.direct(at + size), True) or not self.in_data(pattern)
                    or not image.mapped(pattern, 8) or not self.leads_to_code(pattern, False)
                    or not self.leads_to_code(pattern + 4)):
                return 0
            size += 8
            return size
        if 'resilientSuperclass' in traits:  # one word more, the superclass
            if not image.mapped(at + size, 4) or not self.superclass_word(at + size, known['flags'] >> 25 & 7):
                return 0
            size += 4
        if 'singletonInitialization' in traits:
            # A cache, the incomplete metadata or its pattern, and the function that completes it.
            if (not image.mapped(at + size, 12) or not self.in_data(image.direct(at + size), True)
                    or not self.in_data(image.direct(at + size + 4)) or not self.leads_to_code(at + size + 8, False)):
                return 0
            size += 12
        return size

    def superclass_word(self, at, kind):
        """Whether the word at `at` leads to a class descriptor, `kind` 0, or to a slot that holds one, 1."""
        target = self.image.direct(at)
        if target is None or kind > 1:
            return False
        if kind:
            try:
                form, target = self.fixups.resolve(target)
            except D.M.Declined:
                return False
            if form == 'import':
                return target.startswith('$s') and target.endswith('Mn')
        return self.s.types.get(target, {}).get('kind') == 'class'

    def conformance_size(self, known, at, slots):
        """§5.2: the length of a conformance descriptor whose every word is proven, or 0."""
        image, flags = self.image, known['flags']
        if not self.without_refusal(known) or known.get('unrecognizedFlags') or flags >> 24 or flags & 0x80000:
            return 0
        table = image.direct(at + 8)
        if table is not None and slots.get(table) != ('local', at):
            return 0
        position = at + 16 + (4 if flags & 0x40 else 0) + 12 * (flags >> 8 & 0xFF)
        if flags & 0x10000:
            if not image.mapped(position, 4):
                return 0
            count = image.u32(position)
            position += 4
            if not image.mapped(position, 8 * count):
                return 0
            self.m.work(count)
            for pair in range(position, position + 8 * count, 8):
                if not self.witness_word(self.requirement_kind(known, pair), pair + 4):
                    return 0
            position += 8 * count
        if flags & 0x20000:
            if not image.mapped(position, 12) or not self.leads_to_code(position + 4):
                return 0
            private = image.direct(position + 8)
            if private is not None and not self.in_data(private, True):
                return 0
            position += 12
        return position - at

    def requirement_kind(self, known, at):
        """What the requirement asks for that the word at `at` leads to, by the symbol that its slot binds or by its
        place in the protocol of the image: F's declaration of a method, `type`, `conformance` or None."""
        value, image = self.image.i32(at), self.image
        if value & 1:
            try:
                found = self.fixups.resolve(at + (value & ~1))
            except D.M.Declined:
                return None
            if found[0] != 'import' or not found[1].startswith('$s'):
                return None
            return WITNESS_SYMBOLS.get(found[1][-2:]) or (
                F.imported_declaration(found[1]) if found[1].endswith('Tq') else None)
        protocol = known['protocol']
        if not value or protocol.get('form') != 'direct' or 'address' not in protocol:
            return None
        start = int(protocol['address'], 16)
        if not image.mapped(start, 24):
            return None
        first = start + 24 + 12 * image.u32(start + 12)
        if not first <= at + value < first + 8 * image.u32(start + 16) or (at + value - first) % 8:
            return None
        return WITNESS_KINDS.get(image.u32(at + value) & 15) if image.mapped(at + value, 4) else None

    def witness_word(self, kind, at):
        """Whether the word at `at` is a witness of this kind."""
        if isinstance(kind, F.Declaration):  # a method: null, a function or an async record
            found = self.s.f.targets.word(at, kind)
            return not found or 'function' in found
        target, image = self.image.direct(at), self.image
        if kind is None or target is None or not target & 1:
            return False
        target -= 1  # the low bit marks a name
        if kind == 'type':
            return bool(self.reference_text_at(target))
        return (image.mapped(target, 6) and image.read(target, 2) == b'\xff\x07'
                and self.leads_to_code(target + 2, False))

    def passes(self, flow, sites):
        """§5.2 and §5.4: {(start of an internal function, register): what is passed}, solved together
        with what functions return."""
        entries, thread = self.entry_points()
        starts = [flow.base + 4 * start for start in flow.starts]
        internal: dict = {}  # f: [(address of the call, number of its function)]
        failed: dict = {}  # f: the number of the lowest condition that fails
        candidates: dict = {}
        for number, f in enumerate(starts):
            if f in self.declared or f in self.pointed or f in self.given:
                failed[f] = 1
            elif self.exports is None or thread or self.exports.get(f) or f in entries:
                failed[f] = 2
            else:
                candidates[f] = number
        led = self.word_led(candidates, named=sorted(self.named_addresses))
        # §5.4, kept memory: the first part of a coroutine hands out the address of its rest, so code gives it.
        self.async_keepers, self.coroutine_rests = self.kept_functions(
            flow, starts, {f for f in starts if f in self.given})
        self.failing = {}  # f: the word outside the code, or the branch, by which it fails
        for f in candidates:
            if f in led:
                failed[f], self.failing[f] = 3, led[f]
                continue
            if self.unread:
                failed[f] = 4
                continue
            calls, wrong = [], []
            for source in self.branches_to.get(f, ()):
                self.m.work(1)
                index = (source - flow.base) // 4
                caller = bisect_right(flow.starts, index) - 1
                if (caller < 0 or not 0 <= index < len(flow.words) or caller in self.other
                        or source not in flow.calls):
                    wrong.append(source)
                else:
                    calls.append((source, caller))
            if calls and not wrong:
                internal[f] = calls
            else:
                failed[f] = 5
                if wrong:
                    self.failing[f] = min(wrong)
        # §5.2, condition 6: something leads in. The set is the least one: first the functions with a call in a function
        # that is none of the above, then those with a call in a function that is found.
        led_in, onward = [], {}
        for f, calls in internal.items():
            holders = {caller for _, caller in calls}
            self.m.work(1 + len(holders))
            for caller in holders:
                if starts[caller] in internal:
                    onward.setdefault(starts[caller], []).append(f)
                else:
                    led_in.append(f)
        found = set()
        while led_in:
            f = led_in.pop()
            if f not in found:
                found.add(f)
                led_in += onward.get(f, ())
        failed.update((f, 6) for f in internal if f not in found)
        internal = {f: calls for f, calls in internal.items() if f in found}
        self.internal, self.not_internal = internal, failed

        # A node is ('p', f, register) or ('r', number of a function, i). Its inputs are values,
        # and (node, strict): strict takes a set of functions only.
        self.values, self.solved_flow = {}, flow
        wanted = [('p', f, register) for f in internal for register in PASSED_REGISTERS]
        for index, number in sites:
            form, register, _ = branch_form(flow.words[index])
            term = flow.sites.get(flow.base + 4 * index, {}).get(register)
            if term is None or term[0] not in ('returned', 'either'):
                continue
            for leaf in self.leaves(tuple(term)):  # as the site asks: a mark of the whole term is left out
                if leaf[0] == 'returned':
                    wanted += [node for _, node in self.function_set(flow, leaf, starts[number]) if node]
        self.solve(flow, wanted)
        return {node[1:]: value for node, value in self.values.items()
                if node[0] == 'p' and value is not None and value != NOTHING}

    def solve(self, flow, wanted):
        """§5.4, the least solution, of the nodes `wanted` and of all that they take from, added to `self.values`.
        The nodes that are there already are solved and stay as they are."""
        inputs: dict = {}
        while wanted:
            node = wanted.pop()
            if node in inputs or node in self.values:
                continue
            if node[0] == 'p':
                _, f, register = node
                found = []
                for source, caller in self.internal[f]:
                    self.m.work(1)
                    found += self.passed_term(flow, flow.calls[source].get(register),
                                              flow.base + 4 * flow.starts[caller])
            else:
                found = self.results(flow, node[1], node[2])
            inputs[node] = found
            wanted += [held for _, held in found if held]

        values: dict = {**self.values, **dict.fromkeys(inputs)}
        dependents: dict = {}
        for node, found in inputs.items():
            for value, held in found:
                if held:
                    dependents.setdefault(held, []).append(node)
        pending = list(inputs)
        while pending:
            node = pending.pop()
            value = self.contribution(inputs[node], values)
            self.m.work(1 + len(inputs[node]))
            value = join(values[node], value)
            if value != values[node]:
                values[node] = value
                pending += dependents.get(node, ())
        # §5.4: what has no answer at the end is nothing known, also as one arm of an `either`.
        # A cycle of passed tables that nothing feeds adds nothing, as before; only a set of functions is asked so.
        unanswered = {held for found in inputs.values() for strict, held in found
                      if held and strict is True and values[held] is None}
        for node in unanswered:
            values[node] = NOTHING
        pending = [held for node in unanswered for held in dependents.get(node, ())]
        while pending:
            node = pending.pop()
            value = join(values[node], self.contribution(inputs[node], values))
            self.m.work(1 + len(inputs[node]))
            if value != values[node]:
                values[node] = value
                pending += dependents.get(node, ())
        self.values.update((node, values[node]) for node in inputs)

    def value_of(self, inputs, final=False):
        """What `inputs` give at the end of the solution. A way of §5.5, or a reading of §8.1, can ask what a function
        returns that no site of the plain flow asked for."""
        missing = [node for _, node in inputs if node and node not in self.values]
        if missing:
            self.solve(self.solved_flow, missing)
        return self.contribution(inputs, self.values, final)

    @staticmethod
    def contribution(inputs, values, final=False):
        found = None
        for value, node in inputs:
            if node:
                strict, value = value, values[node]
                if strict and (value[0] != 'functions' if value is not None else final):
                    value = NOTHING
            if value is not None:
                found = join(found, value)
        return found

    @staticmethod
    def leaves(term):
        if term[0] != 'either':
            return [term]
        return [leaf for arm in term[3:] for leaf in Reader.leaves(arm)]

    def is_function(self, flow, address):
        """Whether the address is the start of a function of F that is no stub and no data word."""
        number = flow.function.get(address)
        return number is not None and flow.starts[number] not in flow.data and flow.symbol_of(address) is None

    def function_set(self, flow, term, function):
        """§5.4, `Set(t)`, as inputs of a node."""
        nothing = [(NOTHING, None)]
        if term is None or marked_within(term) or is_joined(term) or any(True for _ in words_of(term)):
            return nothing
        tag = term[0]
        if tag == 'a' and self.is_function(flow, term[1]):
            return [(('functions', frozenset({term[1]})), None)]
        if tag == 'either':
            return [found for arm in term[3:] for found in self.function_set(flow, arm, function)]
        if tag == 'arg' and term[1] in PASSED_REGISTERS and function in self.internal:
            return [(True, ('p', function, term[1]))]
        if tag == 'returned':
            index = (term[1] - flow.base) // 4
            target = flow.ops[index][3]
            if flow.symbol_of(target) is None and target in flow.function:
                return [(True, ('r', flow.function[target], term[2]))]
        return nothing

    def results(self, flow, number, i):
        """§5.4, `results(h, i)`, as inputs of a node."""
        nothing = [(NOTHING, None)]
        first, end = flow.starts[number], flow.ends[number]
        if number in self.other or first == end:
            return nothing
        self.m.work(end - first)
        found: list = []
        for index in range(first, end):
            if index in flow.data:
                continue
            what = flow.ops[index][0]
            place = flow.base + 4 * index
            form = branch_form(flow.words[index])
            if form is not None and form[0].startswith('br'):
                return nothing
            if what == D.RET:
                held = flow.exits.get(place)
                found += self.function_set(flow, held[i] if held else None, flow.base + 4 * first)
            elif what in (D.B, D.COND):
                target = flow.ops[index][3]
                goal = (target - flow.base) // 4
                if first <= goal < end:
                    continue
                other = flow.function.get(target)
                if other is None or flow.symbol_of(target) is not None:
                    return nothing
                found.append((True, ('r', other, i)))
        if end - 1 in flow.data or flow.ops[end - 1][0] not in (D.RET, D.B, D.TRAP):
            return nothing
        return found

    def passed_term(self, flow, term, function):
        """§5.2: what one call gives for a register that holds `term`, as inputs of a node."""
        nothing = [(NOTHING, None)]
        if term is None or marked_within(term) or is_joined(term) or any(True for _ in words_of(term)):
            return nothing

        def value(found):
            return [(found, None)]

        tag = term[0]
        if (self.imported_metadata(term) or self.captured(term, function)
                or self.self_argument(term, function)):
            return value(a_type(None))
        if tag == 'a' and term[1] in self.witness_tables:
            return value(('tables', frozenset({term[1]})))
        if tag == 'a' and self.is_function(flow, term[1]) or tag in ('either', 'returned'):
            return self.function_set(flow, term, function)
        if tag == 'witness':
            return value(('witness',))
        if tag == 'metadata':
            return value(a_type(term[1]))
        if tag == 'object' and term[1] is not None and term[1][0] == 'type':
            return value(('objects', frozenset({(term[1][1], True)})))
        if tag == 'load':
            held = self.generic_argument(term, function)
            if held:
                return value(('witness',) if held == 'witness' else a_type(None))
        if tag == 'arg':
            register = term[1]
            receiver = self.receivers.get(function)
            if register == 20 and receiver:
                return value(('objects' if receiver[1] else 'types', frozenset({(receiver[0], False)})))
            own, identity = self.own_metadata(term, function)
            if own:
                return value(a_type(identity))
            if function in self.internal and register in PASSED_REGISTERS:
                return [(False, ('p', function, register))]
        return nothing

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
        if t[2] != -8 or is_joined(m) or m[0] not in ('arg', 'load', 'word') or offset not in VALUE_ROLES:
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
        if t[0] == 'load' and t[2] == -8 and not is_joined(t[1]):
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
        if t[0] == 'load' and t[2] == -8 and not is_joined(t[1]) \
                and mark_of(t) == ('DA', ('blend', ('plus', t[1], -8), VALUE_DIVERSITY)):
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
                if not (term[0] == 'load' and term[1][0] == 'load'):
                    continue
                table = term[1]
                if table[2] == -8:
                    term = table[1]
                elif table[2] == 0 and table[1][0] == 'import' and FULL_RECORDS.fullmatch(table[1][1]):
                    term = ('plus', table[1], 8)  # §5.3: the table of a full record stands at its symbol
                else:
                    continue
            uses.setdefault(function, []).append(((term, came), kind, (place - flow.base) // 4, ends))
        # By the shape of the term; a register whose term has itself a mark shows no use.
        self.uses: dict = {}  # (function, shape): [(term, calls, kind, index, counts towards the ends)]
        for function, several in uses.items():
            for (term, came), kind, index, ends in several:
                if mark_of(term) is None and not is_joined(term):
                    self.uses.setdefault((function, self.shape_in(term, function)), []).append((term, came, kind, index, ends))

    def stable(self, term, came, function, place):
        """§5.3: whether the loads of `term` are out of metadata at this site, where they give one value
        however often they run."""
        key = 'stable', id(term), came, function, place
        if key not in self.answers:  # asked once per use at every level of loads
            self.answers[key] = term, self.stable_once(term, came, function, place)
        return self.answers[key][1]

    def stable_once(self, term, came, function, place):
        if term[0] in ('arg', 'stackArg', 'metadata', 'word'):  # a word: its caller asks whether it is once
            return True
        if self.imported_metadata(term) or self.captured(term, function) or self.self_argument(term, function):
            return True
        if term[0] != 'load' or mark_of(term) is not None:
            return False
        m = term[1]
        # A term counts as metadata when it has an origin here; a use on some path is not enough.
        return (self.origin(m, came, function, place, False)[0] is not None
                and self.stable(m, came, function, place))

    def same_value(self, m, came, function, place):
        """§5.3: whether `m` is one value wherever the function has it."""
        if self.imported_metadata(m) or self.captured(m, function) or self.self_argument(m, function):
            return True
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
        for term, other, kind, index, ends in self.uses.get((function, self.shape_in(m, function)), ()):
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
        key = 'origin', id(m), came, function, place, signed
        if key not in self.answers:
            self.answers[key] = m, self.origin_once(m, came, function, place, signed)
        return self.answers[key][1]

    def origin_once(self, m, came, function, place, signed):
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
        if self.imported_metadata(m):
            return 'importedSymbol', sized
        if self.captured(m, function):
            return 'captureDescriptor', sized
        if self.self_argument(m, function):
            return 'selfArgument', sized
        # arm64e: the table in front of `m` is authenticated, or the call would not be looked at.
        return 'signedTable' if signed and once else None, sized

    @staticmethod
    def signs_slot(v, form, modifier):
        """§5.3 (a): whether the pointer `v` is authenticated with the key IA and, as the modifier, the address
        of its slot with the discriminator of the witness, by the branch or by an AUTIA before it."""
        t, offset = tuple(v[1]), v[2]
        if form in ('blr', 'br'):
            key, modifier = mark_of(v) or (None, None)
            if key != 'IA':
                return False
        elif form not in ('blraa', 'braa'):
            return False
        return modifier == ('blend', ('plus', t, offset) if offset else t, ROLE_DISCRIMINATORS.get(offset))

    def convention(self, v, regs, came, form, target_register, modifier, function, place):
        """(convention or None, conventionReason or None) of a call of `v`; None when `v` is no
        value witness call."""
        if v is None or v[0] != 'load' or v[1][0] != 'load':
            return None
        t, offset = v[1], v[2]
        m = t[1]
        if t[2] == 0 and m[0] == 'import' and FULL_RECORDS.fullmatch(m[1]):
            m = ('plus', m, 8)  # the table stands 8 bytes in front of the type, at the symbol
        elif t[2] != -8:
            return None
        role = VALUE_ROLES.get(offset)
        register = OWN_REGISTERS.get(role)
        if register is None:
            return None, 'slotNotAFunction'
        signed = struct.unpack_from('<I', self.image.data, 8)[0] & 0xFFFFFF == 2
        mark = mark_of(t)
        expected = ('DA', ('blend', ('plus', m, -8), VALUE_DIVERSITY)) if signed else None
        if signed and not self.signs_slot(v, form, modifier):
            return None, 'slotNotAFunction'
        if signed and m[0] == 'plus' and t[1][0] == 'import':  # the address of the slot is that of the symbol
            expected = ('DA', ('blend', t[1], VALUE_DIVERSITY))
        if mark != expected or is_joined(m):
            return None, 'typeNotProven'
        came_type = came.get(register, frozenset())
        self.answers = {}  # of one call: what is passed in counts differs between the phases
        origin, sized = self.origin(m, calls_of(came_type), function, place, signed)
        if origin is None:
            return None, 'typeNotProven'
        held = regs.get(register)
        if held is None or is_joined(held) or mark_of(held) is not None or (held != m and not (
                m[0] == 'load' and self.shape_in(held, function) == self.shape_in(m, function)
                and (self.captured(m, function) or self.self_argument(m, function) or all(self.once(p, function) for p in words_of(m)))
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
                value = ('target' if reaches(term, v) else 'table' if reaches(term, t)
                         else 'type' if term == m else None)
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
        while root[0] in ('load', 'isa'):  # `isa(u)` is the masked load of the word at u
            offsets.append(root[2] if root[0] == 'load' else 0)
            root = root[1]
        offsets.reverse()
        symbol = self.imported_metadata(m)
        if symbol:
            return {'root': 'import', 'symbol': symbol, 'loads': []}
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

    def source_of(self, term):
        """§8: the root of a term and the offsets of the loads from it, or None when it has no root."""
        offsets = []
        while term[0] in ('load', 'isa'):
            offsets.append(term[2] if term[0] == 'load' else 0)
            term = term[1]
        offsets.reverse()
        if term[0] == 'arg':
            return {'root': 'argument', 'register': term[1], 'loads': offsets}
        if term[0] == 'stackArg':
            return {'root': 'stackArgument', 'slot': term[1], 'loads': offsets}
        if term[0] == 'word':
            return {'root': 'word', 'address': hexadecimal(term[1]), 'index': term[2], 'loads': offsets}
        if term[0] == 'a':
            return {'root': 'address', 'address': hexadecimal(term[1]), 'loads': offsets}
        if term[0] == 'metadata':
            address = self.metadata_addresses.get(term[1])
            if address is not None:
                return {'root': 'address', 'address': hexadecimal(address), 'loads': offsets}
        return None

    def context_source(self, flow, x):
        """§5.4: where the second word of a loaded pair comes from."""
        if x[0] not in ('load', 'word'):
            return {'contextSourceReason': 'twoSources'}
        if x[0] == 'load':
            place, offset, source = x[3], x[2], self.source_of(x[1])
        else:
            place, source = x[1], None
            what, effect, _, _ = flow.ops[(place - flow.base) // 4]
            offset = effect.offset + 8 * x[2] if effect.offset is not None else None
        found = {'at': hexadecimal(place), 'offset': offset, **(source or {})}
        return ({'contextSource': found} if source
                else {'contextSource': found, 'contextSourceReason': 'baseUnknown'})

    def left_in_x0(self, flow, index, number, regs):
        """§4, in the words alone: (offset, call) of a value witness call, read in the words of the block of the branch, on the
        metadata that the last call left in `x0`; or None."""
        first = flow.starts[number]
        block = index
        while block > first and block not in self.leaders and flow.ops[block - 1][0] not in (D.B, D.COND, D.RET):
            block -= 1

        def back(register, before):
            """The word that last wrote what `register` holds before the word `before`: (index, register)
            of a load or of a call for `x0`, moves followed; else None."""
            for i in range(before - 1, block - 1, -1):
                what, effect, writes, numbers = flow.ops[i]
                word = flow.words[i]
                if what in (D.BL, D.BLR):
                    return (i, 'call') if register == 0 else None
                if what in (D.REFUSED, D.DATA) or i in flow.data:
                    return None
                if register not in writes:
                    continue
                if what == D.MOVE and W.moved_register_x(word) not in (None, 31):
                    register = W.moved_register_x(word)
                    continue
                if what == PAC:
                    continue
                return (i, register)
            return None

        form, register, _ = branch_form(flow.words[index])
        if register == 31:
            return None
        target = back(register, index)
        if target is None or target[1] == 'call':
            return None
        load = W.x_load(flow.words[target[0]])
        if load is None:
            load = W.ldr_x_pre_indexed(flow.words[target[0]])
            if load is None:
                return None
        if load[0] != target[1] or load[2] not in VALUE_ROLES:
            return None
        table = back(load[1], target[0])
        if table is None or table[1] == 'call':
            return None
        front = W.x_load(flow.words[table[0]])
        if front is None or front[0] != table[1] or front[2] != -8:
            return None
        role = OWN_REGISTERS.get(VALUE_ROLES[load[2]])
        if role is None:
            return None
        # What the flow knows of the value stands against the form: a witness table or an object is no metadata.
        value = regs.get(role)
        if value is not None and not is_joined(value) and value[0] != 'returned':
            return None
        came, held = back(front[1], table[0]), back(role, index)
        if came is None or came[1] != 'call' or held != came:
            return None
        return load[2], came[0]

    def result_source(self, flow, call):
        """§8: `metadataFrom` of a row of `left_in_x0`."""
        place = flow.base + 4 * call
        found, callee = {'root': 'result', 'at': hexadecimal(place), 'loads': []}, None
        what, _, _, number = flow.ops[call]
        if what == D.BL:
            symbol = flow.symbol_of(number)
            callee = ('symbol', symbol) if symbol else ('function', hexadecimal(number))
        else:
            _, register, _ = branch_form(flow.words[call])
            term = flow.sites.get(place, {}).get(register)
            if term is not None and term[0] == 'import':
                callee = ('symbol', term[1])
            elif term is not None and term[0] == 'a':
                callee = ('function', hexadecimal(term[1]))
        if callee:
            found[callee[0]] = callee[1]
            return {'metadataFrom': found}
        return {'metadataFrom': found, 'metadataFromReason': 'calleeUnknown'}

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
        if table != 'class' or x20 is None or is_joined(t):  # §3: a joined source of the isa is none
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
            if what == D.COND and W.is_compare_and_branch_x(word) and W.rd(word) == 21:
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

    # §5.4 Function values --------------------------------------------------------

    def two_register_load(self, flow, place):
        what, effect, _, _ = flow.ops[(place - flow.base) // 4]
        return (what == D.MEMORY and effect.kind == 'load' and not effect.vector and effect.width == 8
                and len(effect.registers) == 2)

    def two_loads(self, flow, one, two):
        """§5.4: whether the loads at `one` (the target) and `two` (`x20`) are a pair of loads of §3,
        the second word 8 behind the first."""
        low, high = sorted((one, two))
        if low == high or flow.second_load(low) != high or one in flow.framed or two in flow.framed:
            return False
        return (W.x_load(flow.words[(two - flow.base) // 4])[2]
                - W.x_load(flow.words[(one - flow.base) // 4])[2]) == 8

    def sibling_line(self, flow, v, x):
        """§5.4: the `pair` by which two terms other than `either`s are siblings, or None."""
        tag = v[0]
        if tag != x[0]:
            return None
        if tag == 'arg':
            return 'arguments' if 0 <= v[1] <= 6 and x[1] == v[1] + 1 else None
        if tag == 'stackArg':
            return 'stackArguments' if x[1] == v[1] + 8 else None
        if tag == 'load':
            if x[1] != v[1] or x[2] != v[2] + 8:
                return None
            if x[3] != v[3]:
                return 'loaded' if self.two_loads(flow, v[3], x[3]) else None
            return 'loaded' if self.two_register_load(flow, v[3]) else None
        if tag == 'word':
            p = v[1]
            if x[1] != p:
                return 'loaded' if v[2] == 0 == x[2] and self.two_loads(flow, p, x[1]) else None
            if v[2] != 0 or x[2] != 1 or p in flow.framed or not self.two_register_load(flow, p):
                return None
            return 'loaded' if W.rn(flow.words[(p - flow.base) // 4]) not in (29, 31) else None
        if tag == 'returned':
            return 'returned' if x[1] == v[1] and v[2] == 0 and x[2] == 1 else None
        return None

    def pair_loads(self, flow, v, x):
        """§5.4: the loads of the `loaded` pairs that `v` and `x`, which are siblings, are, each as (its address, the
        term of its base); the term is absent for a word, which does not state it."""
        if v[0] == 'either':
            if x[0] == 'either':
                for one, two in zip(v[3:], x[3:]):
                    yield from self.pair_loads(flow, one, two)
        elif self.sibling_line(flow, v, x) == 'loaded':
            for term in (v, x):
                if term[0] == 'load':
                    yield from ((place, term[1]) for place in places(term[3]))
                else:
                    yield from ((place,) for place in places(term[1]))

    def kept_functions(self, flow, starts, rests):
        """§5.4, kept memory, clauses 1 and 3: the starts of the functions that keep an async context and of those
        that can be the rest of a coroutine, `rests` and what a branch from one of them leads to."""
        jumps: dict = {}  # number of a function: [(a start that a B of it leads to, whether x0 holds arg(x0))]
        for place, regs in flow.calls.items():
            index = (place - flow.base) // 4
            if flow.ops[index][0] not in (D.B, D.COND):
                continue
            number = bisect_right(flow.starts, index) - 1
            if number >= 0:
                x0 = regs.get(0)
                jumps.setdefault(number, []).append((flow.ops[index][3], x0 is not None and x0[:2] == ('arg', 0)))

        def least(found, carried):
            pending = list(found)
            while pending:
                for target, x0 in jumps.get(flow.function[pending.pop()], ()):
                    self.m.work(1)
                    if target not in found and (x0 or not carried):
                        found.add(target)
                        pending.append(target)
            return found

        keepers = {f for number, f in enumerate(starts) if f in flow.extended or self.is_async(flow, number)}
        return least(keepers, False), least(rests, True)

    def ways_back(self, flow, number, index, register):
        """The ways back from the word at `index` to the last write of `register`: the words that write it, and
        whether a way reaches the start of the function without one."""
        first, before = flow.starts[number], self.before(number)
        writes, from_start = [], index == first
        seen, pending = set(), list(before.get(index, ()))
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            seen.add(i)
            self.m.work(1)
            if self.writes(flow, i, register):
                writes.append(i)
                continue
            from_start = from_start or i == first
            pending += before.get(i, ())
        return writes, from_start

    def kept_clause(self, flow, number, index, v, x):
        """§5.4, kept memory: the number of the first clause by which the `loaded` pair `v`, `x` is out of it,
        else None."""
        start = flow.base + 4 * flow.starts[number]
        if start in self.async_keepers:
            return 1
        own = flow.bases.get(start, {})
        walked = flow.site_bases.get(flow.base + 4 * index, {})
        first, end = flow.base + 4 * flow.starts[number], flow.base + 4 * flow.ends[number]
        places_of, bases = [], []
        for place, *base in sorted(set(self.pair_loads(flow, v, x)), key=repr):
            places_of.append(place)
            bases.append(base[0] if base else (own if first <= place < end else walked).get(place))
        if any(base is not None and any(t[:2] == ('arg', 22) for t in innermosts(base)) for base in bases):
            return 2
        unknown = [base is None or is_joined(base) or base[0] in ('c', 'zero') for base in bases]
        if start in self.coroutine_rests and any(
                nothing or any(t[0] == 'word' or t[:2] == ('arg', 0) for t in innermosts(base))
                for base, nothing in zip(bases, unknown)):
            return 3
        if any(base is not None and any(arm[0] == D.MAYBE[0] for arm in arms(base)) for base in bases):
            return 4
        # The rest of clause 4 and clause 5 go back from each load of `g` to the writes of its base register.
        ways = []
        for place, base, nothing in zip(places_of, bases, unknown):
            load = (place - flow.base) // 4
            if not flow.starts[number] <= load < flow.ends[number]:
                continue  # a load of a callee that the flow walks through
            register = W.rn(flow.words[load])
            ways.append((base, nothing, register, self.ways_back(flow, number, load, register)))
        for _, nothing, _, (writes, _) in ways:
            # A pointer that is reloaded from the frame is no address of the frame.
            if nothing and any(flow.ops[i][1].kind not in ('load', 'update')
                               and reads_frame(flow.words[i], flow.ops[i][1]) for i in writes):
                return 4
        if any(from_start and register > 8 and register not in (20, 22)
               for _, _, register, (_, from_start) in ways):
            return 5
        return None

    def siblings(self, flow, v, x):
        """(True, `pair` or None) when the two terms are siblings, else None."""
        def marks(one, two):
            found = mark_of(one)
            return (found is None or found[0] == 'IA') and mark_of(two) is None

        if v is None or x is None or is_joined(v) or is_joined(x) or not marks(v, x):
            return None
        if v[0] != 'either':
            found = self.sibling_line(flow, v, x)
            return None if found is None else (True, found)
        if x[0] != 'either' or v[1:3] != x[1:3]:
            return None
        pair = None
        for one, two in zip(v[3:], x[3:]):
            if not marks(one, two):
                return None
            line = None if one[0] == 'either' else self.sibling_line(flow, one, two)
            if line is None and not (one[0] == 'a' and two[0] in ('zero', 's', 'returned')):
                return None
            pair = pair or line
        return True, pair

    def before(self, number):
        """The words of a function that lead to each of its words."""
        after, _ = self.graph(number)
        before = self.predecessors.get(number)
        if before is None:
            before = self.predecessors[number] = {}
            for i, following in after.items():
                for j in following:
                    if j is not None:
                        before.setdefault(j, []).append(i)
        return before

    @staticmethod
    def writes(flow, i, register):
        _, effect, written, _ = flow.ops[i]
        return effect is not None and register in written and not (effect.vector and effect.rn != register)

    def x20_set(self, flow, index, number, v, x):
        """§5.4: whether x20 is set for this call."""
        return self.x20_unset(flow, index, number, v, x) is None

    def x20_unset(self, flow, index, number, v, x):
        """§5.4: None when x20 is set for this call. Else (the lowest write of x20 with a user that is neither
        a pair call nor transparent,), or () when a way from the start of the function has no write."""
        first, before = flow.starts[number], self.before(number)
        if index == first or index not in before:
            return ()
        sources, seen, pending = [], set(), list(before[index])
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            seen.add(i)
            self.m.work(1)
            if self.writes(flow, i, 20):
                sources.append(i)
            elif i == first or i not in before:
                return ()
            else:
                pending += before[i]
        for source in sorted(sources):
            found = self.users(flow, number, source)
            if found is None or any(key != (v, x) and not all(self.transparent(flow, i) for i in users)
                                    for key, users in found.items()):
                return (source,)
        return None if sources else ()

    def users(self, flow, number, source):
        """§5.4: the users of the write of x20 at `source`, found once per write: by the target and the context of
        the pair call that a user is, under None those that are none. None when a way reaches a data word."""
        if source in self.users_memo:
            return self.users_memo[source]
        after, _ = self.graph(number)
        first, end = flow.starts[number], flow.ends[number]

        def key(i):
            form = branch_form(flow.words[i])
            if form is None or not (form[0].startswith('blr') or i in self.tails):
                return None
            if form[1] in (20, 31) or form[2] == 20:
                return None
            regs = flow.sites.get(flow.base + 4 * i, {})
            target, held = regs.get(form[1]), regs.get(20)
            if mark_of(held) is not None or mark_of(target) is not None and mark_of(target)[0] != 'IA':
                return None
            return target, held

        def user(i):
            what, effect, _, _ = flow.ops[i]
            if effect is None or what == D.REFUSED or 20 in D.source_registers(flow.words[i], effect):
                return True
            if what in (D.BL, D.BLR, D.RET):
                return True
            if what == D.BR:
                return i not in self.jumps and i not in self.open_switches
            if what in (D.B, D.COND):
                return not first < (flow.ops[i][3] - flow.base) // 4 < end
            return False

        found: dict | None = {}
        seen, pending = set(), list(after[source])
        while pending:
            i = pending.pop()
            if i is None:
                continue  # an end: the word that ends there was looked at
            if i in seen:
                continue
            seen.add(i)
            self.m.work(1)
            what, effect, written, _ = flow.ops[i]
            if what == D.DATA:
                found = None
                break
            if user(i):
                found.setdefault(key(i), []).append(i)
            if effect is not None and 20 in written and not (effect.vector and effect.rn != 20):
                continue
            pending += after[i]  # a path ends at the last word of the function
        self.users_memo[source] = found
        return found

    def transparent(self, flow, index, needed=None):
        """§5.4: whether the call at `index` is a transparent call. With `needed`, a call of a function of F is
        one as far as that function takes no context, and its number is put there."""
        what = flow.ops[index][0]
        if what == D.BL:
            return self.takes_nothing(flow, flow.ops[index][3], needed)
        if what != D.BLR:
            return False
        register = branch_form(flow.words[index])[1]
        term = flow.sites.get(flow.base + 4 * index, {}).get(register)
        if term is not None and term[0] == 'import':
            return term[1] in C_FUNCTIONS
        if not witness_form(term):
            return False
        found = self.transparent_memo.get(index)
        if found is None:
            number = bisect_right(flow.starts, index) - 1
            found = self.transparent_memo[index] = 'convention' in self.row(flow, index, number, self.other)
        return found

    def takes_nothing(self, flow, target, needed=None):
        """A call or jump to `target` that takes nothing in x20 by form 1 or 2."""
        symbol = flow.symbol_of(target)
        if symbol is not None:
            return symbol in C_FUNCTIONS or symbol.startswith('$s') and symbol.endswith('Ma')
        number = flow.function.get(target)
        if number is None:
            return False
        if needed is None:
            return self.no_context(flow, number)
        needed.add(number)
        return True

    def no_context(self, flow, number):
        """§5.4: whether a function takes no context. Those that lead to one another are solved together."""
        known = self.context_memo
        if number not in known:
            found, pending = {}, [number]
            while pending:
                h = pending.pop()
                if h not in known and h not in found:
                    found[h] = self.context_reads(flow, h)
                    pending += found[h] or ()
            reads = {h for h, needed in found.items() if needed is None}
            callers: dict = {}
            for h, needed in found.items():
                for other in needed or ():
                    callers.setdefault(other, []).append(h)
            pending = list(reads) + [h for h in callers if known.get(h) is False]
            while pending:
                for h in callers.get(pending.pop(), ()):
                    if h not in reads:
                        reads.add(h)
                        pending.append(h)
            for h in found:
                known[h] = h not in reads
        return known[number]

    def context_reads(self, flow, number):
        """None when a way from the start of the function reaches a context read; else the functions of F
        that must take no context for that."""
        first, end = flow.starts[number], flow.ends[number]
        after, _ = self.graph(number)
        self.m.work(end - first)
        needed, seen, pending = set(), set(), [first] if first < end else []
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            seen.add(i)
            self.m.work(1)
            what, effect, written, _ = flow.ops[i]
            if i in flow.data or what in (D.DATA, D.REFUSED) or effect is None or i in self.open_switches:
                return None
            if what in (D.RET, D.TRAP):
                continue
            if what in (D.BL, D.BLR):
                if not self.transparent(flow, i, needed):
                    return None
            elif what == D.BR:
                if i not in self.jumps:
                    return None
            elif what in (D.B, D.COND):
                target = flow.ops[i][3]
                if what == D.COND and 20 in D.source_registers(flow.words[i], effect):
                    return None  # CBZ, CBNZ, TBZ and TBNZ of x20 read it
                if not first <= (target - flow.base) // 4 < end and not self.takes_nothing(flow, target, needed):
                    return None
            elif 20 in D.source_registers(flow.words[i], effect):
                return None
            elif effect.kind in ('load', 'update') and not effect.vector and 20 in written \
                    and W.rn(flow.words[i]) in (29, 31):
                return None  # a frame can give back what x20 held at the start
            if i == end - 1 and what not in (D.B, D.BL, D.BR, D.RET, D.TRAP):
                return None  # a way runs past the last word; a call there does not return
            pending += [j for j in after[i] if j is not None]
        return needed

    def takes_context(self, flow, number):
        """§5.4: whether a way from the start of the function reaches a context use."""
        found = self.takes_memo.get(number)
        if found is None:
            found = self.takes_memo[number] = self.context_use(flow, number)
        return found

    def context_use(self, flow, number):
        if flow.base + 4 * flow.starts[number] in self.async_parts:
            return False
        seen, entered, pending = set(), {number}, [(flow.starts[number], number)]
        while pending:
            i, h = pending.pop()
            if i in seen or i >= flow.ends[h]:
                continue
            seen.add(i)
            self.m.work(1)
            what, effect, written, _ = flow.ops[i]
            if i in flow.data or what in (D.DATA, D.REFUSED) or effect is None:
                continue
            word = flow.words[i]
            # In a store to the frame the stored registers do not count: read as a load, it has none.
            framed = effect.kind == 'store' and W.rn(word) in (29, 31)
            if 20 in D.source_registers(word, effect._replace(kind='load') if framed else effect):
                return True
            if 20 in written:
                continue
            if what in (D.BL, D.BLR):
                # A way ends at a call of another function, and at one that does not return.
                name = self.c_function(flow, i)
                if name is None or name == '__stack_chk_fail':
                    continue
            if what == D.B:
                target = flow.ops[i][3]
                other = flow.function.get(target)
                if other is not None and other != h:
                    if target not in self.async_parts and other not in entered:
                        entered.add(other)
                        pending.append((flow.starts[other], other))
                    continue
            pending += [(j, h) for j in self.graph(h)[0][i] if j is not None]
        return False

    def c_function(self, flow, index):
        """§5.4: the C function of a transparent call of form 1 at `index`, else None."""
        if flow.ops[index][0] == D.BL:
            name = flow.symbol_of(flow.ops[index][3])
        else:
            term = flow.sites.get(flow.base + 4 * index, {}).get(branch_form(flow.words[index])[1])
            name = term[1] if term is not None and term[0] == 'import' else None
        return name if name in C_FUNCTIONS else None

    @staticmethod
    def context_from(flow, x):
        """§5.4: where the function had the word in x20 from, or None."""
        if x is None or is_joined(x):
            return None
        if x[0] == 'word':  # a word that is reloaded from the frame is no loaded one
            base = flow.ops[(x[1] - flow.base) // 4][1].rn
            return None if base in (29, 31) or x[1] in flow.framed else 'loaded'
        if x[0] == 'arg':
            return 'ownContext' if x[1] == 20 else 'argument' if 0 <= x[1] <= 7 else None
        return {'stackArg': 'argument', 'load': 'loaded', 'object': 'new'}.get(x[0])

    def block_value(self, flow, v, regs):
        """§5.4, `block`."""
        if v is None or v[0] != 'load' or v[2] != 16 or v[1][0] != 'returned' or v[1][2] != 0:
            return False
        target = flow.ops[(v[1][1] - flow.base) // 4][3]
        return flow.symbol_of(target) == BLOCK_COPY and regs.get(0) == v[1]

    def closed_set(self, flow, v, function):
        """§5.4, the site: the keys `targets`, `closed`, `openReason`, `openDetail` and `basis`."""
        term = tuple(v)  # the IA mark of the site is left out
        value = self.value_of(self.function_set(flow, term, function), final=True)
        leaves = self.leaves(term)
        if value is not None and value[0] == 'functions':
            found = {'targets': [hexadecimal(a) for a in sorted(value[1])], 'closed': True}
            found['basis'] = 'arguments' if any(leaf[0] == 'arg' for leaf in leaves) else 'returned'
            return found
        found = {'targets': [], 'closed': False, 'openReason': 'candidateUnknown'}
        for leaf in leaves:
            own = self.value_of(self.function_set(flow, leaf, function))
            if own is not None and own[0] == 'functions' or leaf[0] not in ('arg', 'returned'):
                if own is not None and own[0] == 'functions':
                    continue
                break
            if marked_within(leaf):
                break
            if leaf[0] == 'returned':
                found.update(openReason='resultUnknown', openDetail=hexadecimal(leaf[1]))
            elif function not in self.internal:
                found.update(openReason='notInternal', openDetail=self.not_internal[function])
            else:
                found['openReason'] = 'callerUnknown'
                wrong = []
                for source, caller in self.internal[function]:
                    given = self.value_of(self.passed_term(
                        flow, flow.calls[source].get(leaf[1]), flow.base + 4 * flow.starts[caller]))
                    if given is None or given[0] != 'functions':  # no answer at the end is nothing known
                        wrong.append(source)
                if wrong and leaf[1] in PASSED_REGISTERS:
                    found['openDetail'] = hexadecimal(min(wrong))
            break
        return found

    def stated_by_callers(self, flow, function, register):
        """§5.4, a pointer that every caller states: the keys `targets`, `symbols` and `complete` when the values
        of `register` at every entry of `function` are imported symbols and functions, one symbol at
        least; else None."""
        targets, symbols = set(), set()
        seen, pending = set(), [(function, register)]
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            f, r = node
            if f not in self.internal or r not in PASSED_REGISTERS:
                return None
            for source, caller in self.internal[f]:
                terms = [flow.calls[source].get(r)]
                while terms:
                    self.m.work(1)
                    term = terms.pop()
                    if term is None or marked_within(term) or is_joined(term) or any(True for _ in words_of(term)):
                        return None
                    if term[0] == 'either':
                        terms += term[3:]
                    elif term[0] == 'import' and self.fixed(term[1]):
                        symbols.add(term[1])
                    elif term[0] == 'a' and self.is_function(flow, term[1]):
                        targets.add(term[1])
                    elif term[0] == 'arg':
                        pending.append((flow.base + 4 * flow.starts[caller], term[1]))
                    else:
                        return None
        if not symbols or len(targets) + len(symbols) > 64:
            return None
        return {'targets': [hexadecimal(a) for a in sorted(targets)], 'symbols': sorted(symbols), 'complete': True,
                'basis': 'arguments'}

    def function_row(self, flow, index, number, regs, raw, form):
        """§5.4: the keys of a `function` row at the site, or None."""
        function = flow.base + 4 * flow.starts[number]
        if raw is None:
            return None
        found = None
        if self.block_value(flow, raw, regs):
            found = {'call': 'block', 'context': 'x0'}
        elif not witness_form(raw):
            x = regs.get(20)
            pair = self.siblings(flow, raw, x)
            if pair and (form.startswith('blr') or index in self.tails):
                # §5.4: out of memory that keeps no values of a function, the second word of a loaded pair is
                # where a context belongs, whatever else reads it. Every other pair asks that x20 is set.
                alone = self.x20_set(flow, index, number, raw, x)
                if alone or pair[1] == 'loaded' and self.kept_clause(flow, number, index, raw, x) is None:
                    found = {'call': 'swift', 'context': 'x20', 'pair': pair[1]}
                    if not alone:
                        found['contextAlsoRead'] = True
        mark = mark_of(raw)
        if found is None and raw[0] == 'arg' and mark is None and form in ('blr', 'br') \
                and not self.closed_set(flow, raw, function)['closed']:
            stated = self.stated_by_callers(flow, function, raw[1])
            if stated is not None:
                return {'call': 'unstated', **stated}
        if raw[0] in ('arg', 'returned', 'either') and (mark is None or mark[0] == 'IA'):
            held = self.closed_set(flow, raw, function)
            if found is not None:
                found.update(held)
            elif held['closed']:
                found = {'call': 'unstated', **held}
                numbers = [flow.function[int(a, 16)] for a in held['targets']]
                if all(self.no_context(flow, h) for h in numbers):
                    found['context'] = 'none'
                elif form not in ('blraaz', 'blrabz', 'braaz', 'brabz') \
                        and any(self.takes_context(flow, h) for h in numbers):
                    found.update(call='swift', context='x20', contextBy='targets')
                    x = regs.get(20)
                    source = None if self.siblings(flow, raw, x) else self.context_from(flow, x)
                    if source:
                        found['contextFrom'] = source
        return found

    def refusal(self, flow, index, number, regs, v):
        """§5.4: the first condition that leaves this call without a pair or a closed set, and where it fails."""
        function = flow.base + 4 * flow.starts[number]
        if v is None:
            return {'by': 'targetUnknown'}
        x, mark = regs.get(20), mark_of(v)
        siblings = self.siblings(flow, v, x)
        if siblings and not witness_form(v) \
                and (siblings[1] != 'loaded' or self.kept_clause(flow, number, index, v, x) is not None):
            unset = self.x20_unset(flow, index, number, v, x)
            if unset is not None:
                return compact({'by': 'contextNotSet',
                                'at': hexadecimal(flow.base + 4 * unset[0]) if unset else None}, ('by',))
        if v[0] in ('arg', 'returned', 'either') and (mark is None or mark[0] == 'IA'):
            held = self.closed_set(flow, v, function)
            found = {'by': held['openReason']}
            if found['by'] == 'notInternal':
                found['condition'] = held['openDetail']
                at = self.way_in(flow, function) if held['openDetail'] == 1 else self.failing.get(function)
                found['at'] = None if at is None else hexadecimal(at)
            else:
                found['at'] = held.get('openDetail')
            return compact(found, ('by',))
        if v[0] in ('load', 'word', 'stackArg') and not siblings:
            at = {'load': 3, 'word': 1}.get(v[0])  # a stack argument does not say which word loaded it
            return compact({'by': 'noSibling', 'at': at and hexadecimal(min(places(v[at])))}, ('by',))
        return {'by': 'noRule'}

    def way_in(self, flow, function):
        """§5.2 condition 1: the lowest pointer slot that leads to the function or to a record of it; else the
        lowest `ADR` that does; else None."""
        if self.ways is None:
            slots, words = {}, {}
            for place, value, found in itertools.chain(
                    ((slot, found[1], slots) for slot, found in self.entry_pointers() if found[0] == 'local'),
                    ((address, A.decode_effect(word, address).value, words) for address, word in self.code_words()
                     if W.is_adr(word))):
                self.m.work(1)
                led = [value]
                if self.image.mapped(value, 4):
                    led.append(value + self.image.i32(value))
                for target in led:
                    found[target] = min(place, found.get(target, place))
            self.ways = {**words, **slots}
        return self.ways.get(function)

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

    def address_from(self, term):
        """§8.2: `addressFrom` of the term of an address, or None."""
        offset = 0
        if term[0] == 'plus':
            offset, term = term[2], term[1]
        source = None if is_joined(term) else self.source_of(term)
        return None if source is None else {'offset': offset, **source}

    def row(self, flow, index, number, other):
        found = self.stated_row(flow, index, number, other)
        form, _, register = branch_form(flow.words[index])
        if number in other:  # the word alone
            signed = None
            if form not in ('blr', 'br'):
                signed = says(branch_key(form), 0, False, None) if register is None else \
                    says(branch_key(form), None, None, 'otherEntry')
        else:
            signed = flow.signed.get(flow.base + 4 * index)
        if signed is not None:
            found['signed'] = signed
        return found

    def stated_row(self, flow, index, number, other):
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
        if v is not None and v[0] == 'amount':  # §3: the rounded size is no term, and names no load
            v = None
        raw = v
        if v is not None:  # §3: a `word`, or a table that is one, is nothing known to a call
            given = v[1] if v[0] == 'code' else v
            if given[0] == 'word' or given[0] == 'load' and given[1][0] == 'word':
                v = None
        coded = v is not None and v[0] == 'code'
        given = v[1] if coded else v
        t = given[1] if given is not None and given[0] == 'load' else None
        # §3, elsewhere: a `v` or a `t` that is a result or a select is as one with nothing known.
        if any(term is not None and term[0] in ('returned', 'either') for term in (given, t)):
            v, given, t, coded = None, None, None, False

        held = None if modifier is None else regs.get(modifier)
        k = held[2] if held is not None and held[0] == 'blend' else None
        row['discriminator'] = k

        proven, basis = None, None
        jumped = index in self.async_returns or index in self.direct
        if index in self.async_returns:
            row.update(state='notSlot', reason='asyncReturn')
        elif index in self.direct:
            row.update(state='notSlot', reason='constantTarget', target=hexadecimal(self.direct[index]))
        elif switch:
            row.update(state='unknown', reason='tableExtent')
        elif v is None:
            row.update(state='unknown', reason='untracked')
        elif v[0] == 'import':
            row.update(state='notSlot', reason='importPointer', symbol=v[1])
        elif v[0] == 'resume':  # §4: the call that ends an access through an imported coroutine accessor
            row.update(state='notSlot', reason='accessorResume', symbol=v[1])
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
                    row.update(state='indicated', table='valueWitness', basis='metadataPassed', offset=offset,
                               role=VALUE_ROLES[offset])
                    source = self.source_of(v[1][1])
                    row.update({'metadataFrom': source} if source else {'metadataFromReason': 'baseUnknown'})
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

        if not switch and not jumped and proven is None and (
                row['state'] == 'indicated'
                or row.get('reason') in ('untracked', 'noTable', 'untypedTable', 'receiverNotProven')):
            found = self.function_row(flow, index, number, regs, raw, form)
            if found:
                for key in ('reason', 'table', 'basis', 'offset'):
                    row.pop(key, None)
                row.update(state='function', **found)

        if not switch and not jumped and row['state'] != 'function' \
                and row.get('table') in (None, 'valueWitness'):
            refused = row['state'] == 'unknown' and row.get('reason') in (
                'otherEntry', 'tableExtent', 'noTable', 'noSlot', 'recordDisagrees', 'discriminatorDisagrees')
            found = None if refused else self.convention(
                None if unsettled(v) else v, regs, flow.reached.get(place, {}), form, target_register, held, function, place)
            if found:
                convention, why = found
                if convention is None:
                    row['conventionReason'] = why
                else:
                    row['convention'] = convention
                    if row.get('state') != 'proven':
                        for key in ('reason', 'basis', 'role', 'metadataFrom', 'metadataFromReason'):
                            row.pop(key, None)
                        row.update(state='convention', table='valueWitness', offset=v[2])

        # §4, in the words alone: after every other rule, the form that is read in the words alone.
        if not switch and not jumped and row['state'] == 'unknown' \
                and row.get('reason') in ('untracked', 'noTable', 'untypedTable'):
            found = self.left_in_x0(flow, index, number, regs)
            if found:
                row.pop('reason')
                row.update(state='indicated', table='valueWitness', basis='metadataPassed', offset=found[0],
                           role=VALUE_ROLES[found[0]], **self.result_source(flow, found[1]))

        if row['state'] == 'function' and row.get('pair') == 'loaded':
            row.update(self.context_source(flow, regs[20]))

        if row.get('reason') in ('untracked', 'noTable') or row['state'] == 'function' and row.get('closed') is False:
            row['refusal'] = self.refusal(flow, index, number, regs, raw)

        if row['state'] == 'function' and v is None and raw[0] == 'load' and raw[1][0] == 'returned':
            v = given = raw  # §3: the rule of §5.4 explains it, so its load is listed
        if v is None and index in self.async_returns:
            v = given = raw  # §3: an async return lists its loads also when the context is a `word`
        chain = self.loads(v)
        if chain:
            last = len(chain) - 1 if given is not None and given[0] in ('load', 'isa') else None
            of_table = None
            if proven in ('class', 'valueWitness') and t[0] in ('load', 'isa'):
                of_table = len(self.loads(t)) - 1
            listed = []
            for i, (place_of, offset) in enumerate(chain):
                at, *also = places(place_of)
                kind = ('slot' if i == last else
                        ('isa' if proven == 'class' else 'valueWitnessTable') if i == of_table else 'load')
                listed.append({'address': hexadecimal(at), 'kind': kind, 'offset': offset,
                               **({'also': [hexadecimal(a) for a in also]} if also else {})})
            row['loads'] = listed

        row['record'] = 'async' if index in self.direct else self.rule_record(v, form)
        row['self'] = self.rule_self(proven, basis, t, regs.get(20))
        row['errorCleared'] = self.rule_error_cleared(regs.get(21))
        row['errorTested'] = self.rule_error_tested(flow, index, number, form)
        keep = tuple(key for key in ('exact', 'closed', 'complete', 'targets', 'symbols', 'bases', 'convention',
                                     'metadataFrom', 'contextSource') if key in row)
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
                   if W.is_branch_register_group(word) and not start <= address < end and branch_form(word) is not None)

    def settle(self, flow, sites):
        """What the rows need of the flow of the whole code: other entries, §5.2 and §5.3."""
        self.other = self.other_entries(flow, sites)
        self.passed = {}  # empty while the terms of the calls are read
        self.passed = self.passes(flow, sites)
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
                self.passed = self.passes(flow, sites)
                self.evidence(flow)
                continue
            again = [number for number, places in sorted(flow.spared_by.items())
                     if number not in flow.strict and any(
                         'convention' not in self.row(flow, (place - flow.base) // 4, number, self.other)
                         for place in places)]
            if not again:
                break
            for number in again:
                flow.strict.add(number)
                flow.run(number)
            self.passed = {}
            self.passed = self.passes(flow, sites)
            self.evidence(flow)

    # §5.5 Ways into a shared call
    def place_of_ways(self, flow, number, chain, before, reached):
        """(`chain` with the blocks from `M` put in front, the ways into `M`), or None."""
        first, chain = flow.starts[number], list(chain)
        if len(chain) > CHAIN_LIMIT or chain[0] in chain[1:]:
            return None
        while len(before.get(chain[0], ())) == 1:
            block = next(iter(before[chain[0]]))
            if block in chain or len(chain) == CHAIN_LIMIT:
                return None
            chain.insert(0, block)
        ways = sorted(before.get(chain[0], ()))
        if not ways or len(ways) > WAY_LIMIT or first in chain or not reached.issuperset(chain + ways):
            return None
        return chain, ways

    @staticmethod
    def joined_target(flow, index, regs):
        """§5.5: whether the `v` of the site at `index` is joined, in the registers `regs`."""
        register = branch_form(flow.words[index])[1]
        return register != 31 and is_joined(regs.get(register))

    def rows_of_ways(self, flow, number, index, place, limits, before, reached):
        """§5.5: [(at, then, row of the way)] for the ways into `place`, a way that is `untracked` replaced by
        those behind it; None when a place is refused or a way is not proven."""
        given, count, pending = [], len(place[1]), [(*place, ())]
        while pending:
            chain, ways, then = pending.pop()
            for way in ways:
                at = flow.base + 4 * (limits[way] - 1)
                found = self.way_row(flow, number, index, chain, way, self.other)
                # A way whose `v` is joined counts as `untracked`, whatever else its row says.
                if not self.way_joined:
                    if found['state'] == 'proven':
                        given.append((at, then, found))
                        continue
                    if found['state'] != 'unknown' or found['reason'] != 'untracked':
                        return None
                behind = self.place_of_ways(flow, number, [way, *chain], before, reached)
                if behind is None:
                    return None
                # Every way that remains ends in one row or more: the limit holds for all together.
                count += len(behind[1]) - 1
                if count > WAY_LIMIT:
                    return None
                pending.append((*behind, (at, *then)))
        return sorted(given, key=lambda way: way[:2])

    def way_row(self, flow, number, index, chain, way, other):
        """The row of the site when it is reached through `chain` from the way `way`."""
        state = flow.entering[way, chain[0]].copy()
        # The facts of the words that run now are thrown away: the row is worked out over those of the final run.
        names = ('sites', 'reached', 'calls', 'exits', 'accessed', 'used', 'stacked', 'walked', 'framed', 'taken',
                 'crossed', 'spared', 'bases', 'site_bases')
        kept = {name: getattr(flow, name) for name in names}
        for name, held in kept.items():
            setattr(flow, name, type(held)())
        try:
            _, limits, cases = flow.blocks(number)
            for block in chain:
                limit = limits[block]
                flow.block_first, flow.limit = block, limit
                self.m.work(limit - block + len(state.regs) + len(state.slots))
                flow.walk(number, state, block, index if block == chain[-1] else limit, D.Facts())
        finally:
            for name, held in kept.items():
                setattr(flow, name, held)
        place = flow.base + 4 * index
        held = flow.sites.get(place), flow.reached.get(place), flow.site_bases.get(place)
        flow.sites[place] = {r: t for r, t in state.regs.items() if t != D.MAYBE}
        flow.reached[place] = dict(state.via)
        flow.site_bases[place] = dict(state.bases)
        self.way_joined = self.joined_target(flow, index, flow.sites[place])
        try:
            return self.row(flow, index, number, other)
        finally:
            flow.sites[place], flow.reached[place], flow.site_bases[place] = (found or {} for found in held)

    @staticmethod
    def joined(row, ways, was_joined):
        """§5.5: the row that [(at, then, row of the way)] prove together, or None. `was_joined`: the row had a
        joined `v`."""
        given = [found for _, _, found in ways]
        absent = object()

        def same(key):
            return all(g.get(key, absent) == given[0].get(key, absent) for g in given)

        if any(g['state'] != 'proven' for g in given) \
                or not all(map(same, ('table', 'offset', 'discriminator', 'record'))):
            return None
        new = {key: row[key] for key in ('address', 'function', 'form', 'self', 'errorCleared', 'errorTested',
                                         'tailCall', 'signed') if key in row}
        new.update({key: given[0][key] for key in ('state', 'table', 'offset', 'discriminator', 'record')
                    if key in given[0]})
        # Functions of the image by address, then imports by name.
        new['targets'] = sorted({target for g in given for target in g['targets']},
                                key=lambda t: (0, int(t, 16), '') if t.startswith('0x') else (1, 0, t))
        new['closed'] = all(g['closed'] for g in given)
        if not new['closed']:
            reasons = {g['openReason'] for g in given if not g['closed']}
            new['openReason'] = reasons.pop() if len(reasons) == 1 else 'waysDiffer'
        new['basis'] = given[0]['basis'] if same('basis') else 'ways'
        if all(map(same, BASE_KEYS)):
            new.update({key: given[0][key] for key in BASE_KEYS if key in given[0]})
        else:
            new['baseReason'] = 'waysDiffer'
        if 'convention' in given[0] and same('convention'):
            new['convention'] = given[0]['convention']
        elif was_joined and 'convention' in row:
            new['convention'] = row['convention']
        elif 'conventionReason' in given[0] and same('conventionReason'):
            new['conventionReason'] = given[0]['conventionReason']
        elif any('convention' in g or 'conventionReason' in g for g in given):
            new['conventionReason'] = 'waysDiffer'
        if new.get('conventionReason') == 'waysDiffer' and all('convention' in g for g in given):
            roles = {g['convention']['role'] for g in given}
            if len(roles) == 1:
                new['role'] = roles.pop()
        if 'loads' in given[0] and same('loads'):
            new['loads'] = given[0]['loads']
        differing = [key for group in WAY_KEYS if not all(map(same, group)) for key in group]
        new['ways'] = [{'at': hexadecimal(at),
                        **({'then': [hexadecimal(word) for word in then]} if then else {}),
                        **{key: g[key] for key in differing if key in g}} for at, then, g in ways]
        return new

    def shared_calls(self, flow, sites, calls):
        """§5.5: [(row that is `untracked` or has a joined `v`, the row that its ways prove)]. Only the functions with such a row behind
        a meeting place are read again, by copies of this reader and its flow: neither is changed."""
        rows: dict = {}
        for (index, number), row in zip(sites, calls):
            if number not in self.other and (
                    row['state'] == 'unknown' and row['reason'] == 'untracked'
                    or self.joined_target(flow, index, flow.sites.get(flow.base + 4 * index, {}))):
                rows.setdefault(number, []).append((index, row))
        if not rows or self.unread:
            return []
        other, again = copied(self), copied(flow)
        for name in ('context_memo', 'transparent_memo', 'users_memo', 'takes_memo', 'predecessors'):
            setattr(other, name, type(getattr(self, name))())
        again.reader, again.signing = other, False
        other.m.worked = 0
        found = []
        try:
            inside = other.slots_inside(again) | other.led_inside(again, True)
            for number, places in sorted(rows.items()):
                if number in inside:
                    continue
                first, end = again.starts[number], again.ends[number]
                other.m.work(end - first)
                order, limits, cases = again.blocks(number)
                after = {block: set(again.successors(number, block, limits[block], cases)) for block in order}
                before: dict = {}
                for block, successors in after.items():
                    for successor in successors:
                        before.setdefault(successor, set()).add(block)
                reached, pending = {first}, [first]
                while pending:
                    for successor in after[pending.pop()] - reached:
                        reached.add(successor)
                        pending.append(successor)
                placed = []
                for index, row in places:
                    site = [order[bisect_right(order, index) - 1]]
                    place = other.place_of_ways(again, number, site, before, reached)
                    if place:
                        placed.append((index, row, place))
                if not placed:
                    continue
                # Every meeting place is watched: a way can lead back to any of them.
                again.watch = frozenset(block for block, into in before.items() if len(into) > 1)
                again.entering = {}
                again.run(number)
                again.watch = frozenset()
                for index, row, place in placed:
                    given = other.rows_of_ways(again, number, index, place, limits, before, reached)
                    new = given and other.joined(row, given, self.joined_target(
                        flow, index, flow.sites.get(flow.base + 4 * index, {})))
                    if new:
                        found.append((row, new))
        except Refusal:
            return []
        return found

    # §8.1 Likely
    def likely(self, flow, sites, calls, spills=False, stores=False):
        """§8.1: [(row that is unknown, its `likely`)], under `calleeKeepsFrame`, or with `spills` under
        `calleeKeepsSpills`, and with `stores` too under `storesKeepSpills`. Only the functions are read again that
        ask for a call or a store to which the assumption matters,
        by copies of this reader and its flow: neither is changed. None when the reading meets a limit."""
        numbers = flow.differing | flow.spilling if spills else flow.differing
        if stores:
            numbers = numbers | flow.storing
        if not numbers or not any(row['state'] == 'unknown' and row['reason'] not in ('pointersNotRead', 'otherEntry')
                                  for row in calls):
            return []
        other, again = copied(self), copied(flow)
        for name in ('context_memo', 'transparent_memo', 'users_memo', 'takes_memo', 'tails', 'predecessors'):
            setattr(other, name, type(getattr(self, name))())
        again.reader, again.keeps, again.spills, again.losses = other, True, spills, {}
        again.stores, again.signing = stores, False
        other.m.worked = 0
        found = []
        try:
            for number in sorted(numbers):
                again.strict.discard(number)
                again.run(number)
            other.settle(again, sites)
            for (index, number), row in zip(sites, calls):
                if row['state'] != 'unknown' or row['reason'] in ('pointersNotRead', 'otherEntry'):
                    continue
                given = other.row(again, index, number, other.other)
                if given['state'] == 'unknown':
                    continue
                more = D.likely(row, given, ('state', 'reason', 'refusal', 'conventionReason'))
                if more:
                    if spills:
                        more['assumption'] = STORE_ASSUMPTION if stores else SPILL_ASSUMPTION
                    found.append((row, more))
        except Refusal:
            return None  # a limit: nothing of this assumption
        return found

    def frame_back(self, flow, number, exits):
        """§8.1: whether every BR at a word of `exits` stands after the function gave its frame back: on every
        way to it, x29 and x30 were stored and are loaded again from where they were stored, and SP holds
        what it held at the start. A word that no way reaches, but padding and traps, refuses all of them, and so
        does a BR whose address the function computed."""
        first, end = flow.starts[number], flow.ends[number]
        self.m.work(end - first)
        # (SP, x29 as an address of the frame, x29, x30, the places of the saved x29, those of x30).
        # Offsets are from SP at the start. x29 and x30 are 0 as at the start, 1 loaded back, else None. Last,
        # the other registers that hold an address of the frame: {register: its offset, None when not known}.
        states = {first: (0, None, 0, 0, frozenset(), frozenset(), {})}
        pending = [first]
        before: dict = {}  # word: the words from which a way leads to it
        while pending:
            i = pending.pop()
            what, effect, written, writeback = flow.ops[i]
            word = flow.words[i]
            sp, fp, x29, x30, saved29, saved30, copies = states[i]
            self.m.work(1 + len(saved29) + len(saved30) + len(copies))
            places = {**copies, 31: sp, 29: fp}
            copies = {} if what == D.REFUSED else {
                r: d for r, d in copies.items()
                if r not in written and not (what in (D.BL, D.BLR) and (r <= 18 or r == 30))}
            if what == D.REFUSED:
                sp = fp = x29 = x30 = None
            elif what == D.MEMORY and effect.rn is not None:
                base = sp if effect.rn == 31 else fp if effect.rn == 29 else None
                at = None if base is None or effect.offset is None else base + effect.offset
                loaded = {}
                if effect.kind != 'load':
                    if effect.rn in places:
                        # Any other address is taken to lie outside the frame (§10).
                        low = places[effect.rn]
                        if low is None or effect.offset is None:
                            saved29 = saved30 = frozenset()
                        else:
                            low += effect.offset
                            high = low + effect.size
                            saved29 = frozenset(d for d in saved29 if not (d < high and d + 8 > low))
                            saved30 = frozenset(d for d in saved30 if not (d < high and d + 8 > low))
                    if at is not None:
                        if not effect.vector and effect.width == 8:
                            for n, r in enumerate(effect.registers):
                                if r == 29 and x29 == 0:
                                    saved29 = saved29 | {at + 8 * n}
                                if r == 30 and x30 == 0:
                                    saved30 = saved30 | {at + 8 * n}
                elif at is not None and not effect.vector and effect.width == 8:
                    for n, r in enumerate(effect.registers):
                        if r == 29 and at + 8 * n in saved29 or r == 30 and at + 8 * n in saved30:
                            loaded[r] = 1
                moved = None
                if writeback and base is not None and effect.step is not None:
                    moved = base + effect.step
                if 29 in written:
                    x29, fp = loaded.get(29), None
                if 30 in written:
                    x30 = loaded.get(30)
                if writeback and effect.rn == 31:
                    sp = moved
                if writeback and effect.rn == 29:
                    fp, x29 = moved, None
                if writeback and effect.rn in places and effect.rn not in (29, 31) and effect.step is not None \
                        and not (effect.kind == 'load' and not effect.vector and effect.rn in effect.registers):
                    place = places[effect.rn]
                    copies[effect.rn] = None if place is None else place + effect.step
            elif what in (D.ADD, D.MOVE) and not {29, 31}.intersection(written):
                source = effect.rn if what == D.ADD else effect.rm if effect.rm != 31 else None
                if source in places and effect.rd != 31:
                    place = places[source]
                    copies[effect.rd] = None if place is None else place + (effect.value if what == D.ADD else 0)
                if 30 in written:
                    x30 = None
            elif what == D.ADD and (31 in written or 29 in written):
                base = sp if effect.rn == 31 else fp if effect.rn == 29 else None
                moved = None if base is None else base + effect.value
                if 31 in written:
                    sp = moved
                if 29 in written:
                    fp, x29 = moved, None
            else:
                if what in (D.BL, D.BLR):
                    x30 = None
                if 31 in written:
                    sp = None
                if 29 in written and not (word in (FRAME_MARK, 0xAA1D03FD) or W.is_and_x29(word)):
                    x29, fp = None, None
                if 30 in written and what not in (D.BL, D.BLR) and word not in LINK_SIGNS:
                    x30 = None
            after = []
            if what not in (D.B, D.BR, D.RET, D.TRAP, D.DATA) and i + 1 < end:
                after.append(i + 1)
            if what in (D.B, D.COND):
                target = (flow.ops[i][3] - flow.base) // 4
                if first <= target < end:
                    after.append(target)
            if i in self.edges:
                after += [(a - flow.base) // 4 for a in self.edges[i][1]
                          if first <= (a - flow.base) // 4 < end]
            out = sp, fp, x29, x30, saved29, saved30, copies
            for j in after:
                before.setdefault(j, set()).add(i)
                held = states.get(j)
                if held is None:
                    states[j] = out
                else:
                    met = tuple(a if a == b else None for a, b in zip(held[:4], out[:4])) \
                        + (held[4] & out[4], held[5] & out[5],
                           {r: held[6][r] if r in held[6] and r in out[6] and held[6][r] == out[6][r] else None
                            for r in {**held[6], **out[6]}})
                    if met == held:
                        continue
                    states[j] = met
                pending.append(j)
        for i in range(first, end):
            if i not in states and i not in flow.data and flow.ops[i][0] not in (D.DATA, D.TRAP) \
                    and flow.words[i] != NOP:
                return False
        return (all(i in states and states[i][0] == 0 and states[i][2] == 1 and states[i][3] == 1 for i in exits)
                and all(flow.taken_whole(i, number, before) for i in exits))

    def slots_inside(self, flow):
        """§8.1: the functions that a pointer slot leads into behind their start."""
        starts = [flow.base + 4 * start for start in flow.starts]
        found = set()
        for _, (kind, target, *_) in self.entry_pointers():
            self.m.work(1)
            number = bisect_right(starts, target) - 1 if kind == 'local' else -1
            if number >= 0 and starts[number] < target < flow.base + 4 * flow.ends[number]:
                found.add(number)
        return found

    def likely_tail(self, flow, sites, calls):
        """§8.1: [(row that is `unknown` for `otherEntry`, its `likely`)], under `brIsTailCall`. Each function
        is read by itself, with nothing that another gave under the assumption, and all is put back."""
        candidates = {number: {cause[1] for cause in causes} for number, causes in self.other.items()
                      if all(cause[0] == 'br' for cause in causes)}
        if not candidates or self.unread:  # a pointer that is not read can lead to any word
            return []
        rows: dict = {}
        for (index, number), row in zip(sites, calls):
            if number in candidates and row['state'] == 'unknown' and row['reason'] == 'otherEntry':
                rows.setdefault(number, []).append((index, row))
        witnesses: dict = {}
        for index, number in self.witness_jumps:
            witnesses.setdefault(number, []).append(index)
        # `context_memo` and `takes_memo` stay: a function with such a `BR` reads its context either way.
        names = ('transparent_memo', 'users_memo', 'tails', 'other')
        kept = {name: getattr(self, name) for name in names}
        self.m.worked = 0
        found = []
        try:
            inside = self.slots_inside(flow)
            for number, places in sorted(rows.items()):
                if number in inside:
                    continue
                self.other = {n: c for n, c in kept['other'].items() if n != number}
                self.tails = kept['tails'] | candidates[number]
                self.transparent_memo, self.users_memo = {}, {}
                exits = set(candidates[number])
                for index in witnesses.get(number, ()):
                    # A witness jump that its own row does not prove is one of these BRs too.
                    self.passed_counts = False
                    if 'convention' not in self.row(flow, index, number, self.other):
                        exits.add(index)
                    self.passed_counts = True
                exits = sorted(exits)
                if not self.frame_back(flow, number, exits):
                    continue
                at = [hexadecimal(flow.base + 4 * i) for i in exits]
                for index, row in places:
                    given = self.row(flow, index, number, self.other)
                    more = {key: value for key, value in given.items()
                            if key in ('state', 'reason', 'refusal', 'conventionReason') or key not in row}
                    # A row that stays unknown is given only where it states something of the call.
                    if given['state'] == 'unknown' and not set(more) - {'state', 'reason', 'refusal',
                                                                        'conventionReason'}:
                        continue
                    found.append((row, {'assumption': TAIL_ASSUMPTION, **more, 'at': at}))
        except Refusal:
            return []
        finally:
            self.passed_counts = True
            for name, value in kept.items():
                setattr(self, name, value)
        return found

    def async_parts_of(self, flow):
        """§8.1: {number: kind} of the parts; empty when a function is in two of the lists."""
        found: dict = {}
        for key, kind in PART_LISTS:
            listed = {int(e['function'], 16) for e in self.s.map.get(key, ()) if 'function' in e}
            for address in listed:
                number = flow.function.get(address)
                if number is None:
                    continue
                if number in found:
                    return {}
                found[number] = kind
        return found

    def part_ways(self, flow, parts):
        """§8.1: {part: the parts that it leads to} and the parts whose ways in are not known."""
        starts = {flow.base + 4 * flow.starts[n]: n for n in parts}
        leads: dict = {n: set() for n in parts}
        unknown = {n for n in parts if n in self.other}
        unknown.update(starts[found[1]] for _, found in self.entry_pointers()
                       if found[0] == 'local' and found[1] in starts)
        if self.unread:  # a pointer that is not read can lead to any part
            unknown = set(parts)
        words = self.code_words()
        self.m.work(len(flow.words) + len(words) + sum(map(len, self.states)))
        for a, given in enumerate(self.states):
            for value in given:
                b = starts.get(value)
                if b is None or parts[b] == 'entry':
                    continue
                if a in parts:
                    leads[a].add(b)
                else:
                    unknown.add(b)
        pages, immediates = set(), set()
        for address, word in words:  # code of no function
            index = (address - flow.base) // 4
            number = bisect_right(flow.starts, index) - 1
            if number >= 0 and index < flow.ends[number]:
                continue
            if W.is_adr(word):
                value = A.decode_effect(word, address).value
            elif W.is_adrp(word):
                pages.add(A.decode_effect(word, address).value)
                continue
            elif W.add_x_immediate(word) is not None:
                immediates.add(W.add_x_immediate(word)[2])
                continue
            else:
                kind = D.classify(word, address)
                if kind[0] not in (D.B, D.COND):
                    continue
                value = kind[3]
            if value in starts:
                unknown.add(starts[value])
        self.m.work(len(pages) * len(starts))
        unknown.update(n for start, n in starts.items() if any((start - page) & MASK in immediates for page in pages))
        for number, first in enumerate(flow.starts):
            for index in range(first, flow.ends[number]):
                op = flow.ops[index]
                if op[0] not in (D.B, D.BL, D.COND) or op[3] not in starts:
                    continue
                b = starts[op[3]]
                if op[0] == D.BL or number not in parts:
                    unknown.add(b)
                elif number != b or op[0] == D.B:
                    leads[number].add(b)
        return leads, unknown

    def read_context(self, flow, component, parts, leads, unknown):
        """§8.1: reads the parts of one component until nothing changes; {address of a site: its loads
        from slots}, or None when the component gives no row."""
        preds = {b: sorted(a for a in component if b in leads[a]) for b in component}
        roots = {n for n in component if parts[n] == 'entry' or n in unknown or not preds[n]}
        reached, todo = set(roots), list(roots)
        while todo:
            for b in leads[todo.pop()]:
                if b not in reached:
                    reached.add(b)
                    todo.append(b)
        roots |= set(component) - reached  # never reached: no slot
        excluded: set = set()
        while True:
            outs: dict = {}
            starts: dict = {}
            handed: dict = {}
            came: dict = {}
            queue, queued = sorted(roots), set(roots)
            heapq.heapify(queue)
            while queue:
                number = heapq.heappop(queue)
                queued.discard(number)
                context = None
                if number not in roots:
                    for a in preds[number]:
                        for out in outs.get(a, ()):
                            self.m.work(1 + len(out))
                            if context is None:
                                context = State(dict(out))
                            else:
                                context.meet(State(dict(out)))
                context = {} if context is None else context.regs
                shown = {k: exactly(term) for k, term in context.items()}
                if starts.get(number) == shown:
                    continue
                starts[number] = shown
                flow.read_part(number, context, excluded)
                if flow.over or len(context) > CONTEXT_LIMIT:
                    return None
                outs[number] = [out for _, out in sorted(flow.ways_out.items())]
                handed[number] = set().union(*flow.handed.values())
                came.update(flow.came_at)
                for b in sorted(leads[number]):
                    if b not in roots and b not in queued:
                        queued.add(b)
                        heapq.heappush(queue, b)
            found = set().union(*handed.values())
            if found <= excluded:
                return came
            excluded = excluded | found

    def likely_context(self, flow, sites, calls, given):
        """§8.1: [(row that is unknown, its `likely`)], under `contextKeepsTables`: the rows of the parts
        that no other assumption gives a `likely`, read again by copies of this reader and its flow. None when
        the reading meets a limit."""
        parts = self.async_parts_of(flow)
        wanted = {}  # number of a part: its rows
        for (index, number), row in zip(sites, calls):
            if (number in parts and row['state'] == 'unknown' and id(row) not in given
                    and row['reason'] in ('untracked', 'untypedTable')):
                wanted.setdefault(number, []).append((index, row))
        if not wanted:
            return []
        other, again = copied(self), copied(flow)
        for name in ('context_memo', 'transparent_memo', 'users_memo', 'takes_memo', 'predecessors'):
            setattr(other, name, type(getattr(self, name))())
        again.__class__ = ContextFlow
        again.reader, again.part_kinds, again.signing = other, parts, False
        other.m.worked = 0
        found = []
        try:
            leads, unknown = other.part_ways(again, parts)
            # A way into an entry part starts a context of its own: it joins no parts.
            leads = {a: {b for b in targets if parts[b] != 'entry'} for a, targets in leads.items()}
            joined: dict = {n: {n} for n in parts}
            for a, targets in leads.items():
                for b in targets:
                    if joined[a] is not joined[b]:
                        one, two = sorted((joined[a], joined[b]), key=len, reverse=True)
                        other.m.work(len(two))
                        one |= two
                        for n in two:
                            joined[n] = one
            read: dict = {}  # the least part of a component: its loads from slots, or None
            for number in sorted(wanted):
                component = joined[number]
                least = min(component)
                if least not in read:
                    read[least] = (None if len(component) > PARTS_LIMIT
                                   else other.read_context(again, component, parts, leads, unknown))
                came = read[least]
                if came is None:
                    continue
                for index, row in wanted[number]:
                    new = other.row(again, index, number, other.other)
                    if new['state'] != 'proven' or new.get('table') != 'valueWitness':
                        continue
                    # The chain of loads of the row goes through a slot: `likely` states its own.
                    known = {k: v for k, v in row.items() if k != 'loads' or v == new.get('loads')}
                    more = D.likely(known, new, ('state', 'reason', 'refusal', 'conventionReason'))
                    if not more:
                        continue
                    for key in ('convention', 'conventionReason'):
                        more.pop(key, None)
                    more['assumption'] = CONTEXT_ASSUMPTION
                    more['asyncContext'] = [
                        {'load': hexadecimal(load), 'slot': k, 'value': value}
                        for load, k, value in sorted(came.get(flow.base + 4 * index, ()))]
                    if not more['asyncContext']:
                        continue  # the value came by x22 alone
                    if 'baseSymbol' in new:
                        more['importedAccessor'] = True
                    found.append((row, more))
        except Refusal:
            return None  # a limit: nothing of this assumption
        return found

    def state_likely(self, document, kinds):
        """§8.1: puts the `likely` of each assumption on its rows, in the order given. The rows of one whose keys
        take the document over a limit lose them again; those already there stay."""
        counts = document['counts']
        for beside in kinds:
            if not beside:
                continue
            before = counts.get('likely', 0)
            for call, more in beside:
                call['likely'] = more
            counts['likely'] = before + len(beside)
            try:
                S.limits(document)
            except Refusal:
                for call, _ in beside:
                    del call['likely']
                counts['likely'] = before
                if not before:
                    del counts['likely']

    @staticmethod
    def counted(calls, outside):
        """§8: `counts`, without `likely`."""
        counts = {'sites': len(calls), 'outsideFunctions': outside,
                  'state': {}, 'reason': {}, 'table': {}, 'closed': 0, 'open': 0,
                  'function': {}, 'functionClosed': 0, 'functionOpen': 0, 'functionComplete': 0}
        for call in calls:
            for key in ('state', 'reason', 'table'):
                if key in call and (key != 'table' or call['state'] == 'proven'):
                    counts[key][call[key]] = counts[key].get(call[key], 0) + 1
            if call['state'] == 'function':
                named = 'swiftContext' if 'contextBy' in call else call['call']
                counts['function'][named] = counts['function'].get(named, 0) + 1
                if 'closed' in call:
                    counts['functionClosed' if call['closed'] else 'functionOpen'] += 1
                elif 'complete' in call:  # it can reach outside the image, so it is neither
                    counts['functionComplete'] += 1
            elif 'closed' in call and call['state'] == 'proven':
                counts['closed' if call['closed'] else 'open'] += 1
        ways = sum('ways' in call for call in calls)
        if ways:
            counts['ways'] = ways
        signed: dict = {}
        for call in calls:
            if 'signed' in call:
                forms = signed.setdefault(call['signed']['key'], {})
                forms[call['form']] = forms.get(call['form'], 0) + 1
        if signed:
            counts['signed'] = signed
        return counts

    def state_ways(self, document, found):
        """§5.5: puts the rows that the ways prove in their places, unless the document is then over a limit."""
        if not found:
            return
        counts, held = document['counts'], [(row, dict(row)) for row, _ in found]
        for row, new in found:
            row.clear()
            row.update(new)
        again = self.counted(document['calls'], counts['outsideFunctions'])
        likely = sum('likely' in call for call in document['calls'])
        if likely:
            again['likely'] = likely
        document['counts'] = again
        try:
            S.limits(document)
        except Refusal:
            for row, old in held:
                row.clear()
                row.update(old)
            document['counts'] = counts

    def document(self) -> dict:
        declined, words, starts, data = self.stubs.functions()
        base = self.stubs.code[0] if self.stubs.code else 0
        self.m.work(len(words))
        self.jumps = self.table_jumps(base)
        flow = Flow(self, base, words, starts, data)
        flow.signing = True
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
        self.settle(flow, sites)
        self.second_runs = [base + 4 * flow.starts[number] for number in sorted(flow.strict)]
        calls, items = [], 0
        unread = 'declined' in self.slot_document['image']['pointers']
        for index, number in sites:
            row = self.row(flow, index, number, self.other)
            # No pointer was read: the call was not looked at with the tables of the image.
            if unread and row['state'] not in ('proven', 'indicated', 'jumpTable', 'convention', 'function'):
                row['reason'] = 'pointersNotRead'
            items += 1 + sum(len(row.get(key, ())) for key in ('loads', 'targets', 'symbols', 'bases')) \
                + sum(len(load.get('also', ())) for load in row.get('loads', ()))
            if items > M.ITEM_LIMIT:
                raise Refusal('documentLimit')
            calls.append(row)

        low = base + 4 * flow.starts[0] if flow.starts else 0
        high = base + 4 * len(words) if flow.starts else 0
        counts = self.counted(calls, self.outside_functions(low, high))
        slots = self.slot_document
        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL, 'flowModel': FLOW_MODEL,
                    'slotModel': S.MODEL, 'metadataModel': slots['metadataModel'],
                    'functionModel': slots['functionModel'], 'image': slots['image'],
                    'counts': counts, 'calls': calls}
        S.limits(document)
        # Every reading is of the rows as they are now; their keys are put on in this order (§8.1).
        frame, tail = self.likely(flow, sites, calls), self.likely_tail(flow, sites, calls)
        shared = self.shared_calls(flow, sites, calls)
        # §8.1: `calleeKeepsSpills` gives nothing where `calleeKeepsFrame` gave, and `storesKeepSpills` nothing
        # where either gave, whether or not those keys stay; nor anything when such a reading met a limit.
        spills = None if frame is None else self.likely(flow, sites, calls, spills=True)
        stores = None if spills is None else self.likely(flow, sites, calls, spills=True, stores=True)
        given = {id(row) for row, _ in frame or ()}
        # §8.1: `contextKeepsTables` comes last, and gives nothing where another gave.
        others = {id(row) for found in (frame, tail, spills, stores) for row, _ in found or ()}
        context = self.likely_context(flow, sites, calls, others)
        self.state_likely(document, (frame or [], tail))
        self.state_ways(document, shared)
        for found in (spills, stores):
            self.state_likely(document, ([(row, more) for row, more in found or ()
                                          if id(row) not in given and 'ways' not in row],))
            given.update(id(row) for row, _ in found or ())
        self.state_likely(document, ([(row, more) for row, more in context or () if 'ways' not in row],))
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
