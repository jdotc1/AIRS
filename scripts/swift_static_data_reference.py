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
from bisect import bisect_left, bisect_right, insort
import copy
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
# F, the function map contract: the async records of declarations (§5.13).
F = _load('swift_function_map_reference', _ROOT / 'scripts/swift_function_map_reference.py')

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal
MASK = (1 << 64) - 1

KIND = 'airs.swift-static-data'
MODEL = 'swift-static-data-v13'
FLOW_MODEL = 'swift-address-flow-v10'

LC_FUNCTION_STARTS, LC_DATA_IN_CODE = 0x26, 0x29
CSTRING_LITERALS, SYMBOL_STUBS = 2, 8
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
PATH_LIMIT = 8  # §4.5: the blocks before a call that are evaluated one by one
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
# §4.5: what takes an async function pointer in x3, and what takes its context size in x0.
TASK_STARTS = ('swift_task_create', 'swift_asyncLet_begin')
TASK_ALLOCATION = 'swift_task_alloc'
# §4.5: what makes a String of a literal: x0 the bytes, x1 their number, x2 whether all are ASCII.
STRING_LITERAL = '$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC'
# §5.15: the high byte of an object word, bits 48-63 of a count word, and the uses that need a large text.
LARGE_HIGH, COUNT_FORMS = 0x80, {0xD000: True, 0x1000: False}
EITHER_LIMIT = 8  # §4.1: the addresses of `either`
# §4.5: `SUB Xd, Xn, #32`, the first step of an object word.
SUB_32 = 0xD1008000
# §2 and §5.16: the reference places and the lists of classes and protocols.
REFERENCE_SECTIONS = (b'__objc_selrefs', b'__objc_classrefs', b'__objc_superrefs', b'__objc_protorefs', b'__got')
LIST_SECTIONS = {b'__objc_classlist': 'class', b'__objc_nlclslist': 'class', b'__objc_protolist': 'protocol'}
CLASS_SYMBOL, METACLASS_SYMBOL = 'OBJC_CLASS_$_', 'OBJC_METACLASS_$_'
# §5.16: the words of a selector stub that do not vary.
BR_X16, BRAA_X16_X17, BRK_1, LDR_X16_X17 = 0xD61F0200, 0xD71F0A11, 0xD4200020, 0xF9400230
LARGE_USES = ('largeString', 'literalSlot')
LITERAL_USES = (*LARGE_USES, 'literalCall')
# §4.6: the loads with a register offset that read a table, by their fixed bits:
# (width, signed).
TABLE_LOADS = {0x38600800: (1, False), 0x78600800: (2, False), 0xB8600800: (4, False),
               0x38A00800: (1, True), 0x78A00800: (2, True), 0xB8A00800: (4, True)}
UXTW, LSL, SXTW = 2, 3, 6
CSEL_LS_ZERO = 0x9A9F9000  # `CSEL X, X, XZR, LS`, without its two registers
TABLE_ENTRIES = 4096  # §5.12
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
 B, COND, BR, RET, TRAP, BL, BLR, REFUSED, DATA, CONSTANT, LARGE, SELECT) = range(21)
ENDS = frozenset((B, COND, BR, RET, TRAP, DATA))
NO_PASS = frozenset((B, BR, RET, TRAP, DATA))
BRANCHES = frozenset((B, COND, BR, RET, TRAP, BL, BLR))

# A value is (tag, number): 'p' page, 'a' address, 's' stack, 'e' entry, 'w' word,
# 'n' name, 'l' length, 't' type, 'c' constant; bound(s, a) is ('b', s, a) and
# result(f, a) is ('r', f, a); size(v) is ('z', v); signed(v) is ('g', v); large(v) is
# ('o', v); either(V) is ('u', V). None, or no entry, is nothing known. Only the walk of §5.9 holds
# ('P', address, key, discriminator), an address that an instruction signed.
ENTRY = tuple(('e', r) for r in range(8))
# §5.9: the registers in which a function that a helper calls can receive the table.
GIVEN = (*range(9), 20)
KEYS = ('IA', 'IB', 'DA', 'DB')
HELPER_STEPS = 256  # §5.9: instructions of all ways through a helper


def classify(word: int, address: int):
    """(what, effect, registers written, number) of one word that is not data."""
    effect = A.decode_effect(word, address)
    if effect is None:
        # §4.2: signing, authenticating and stripping write one register only.
        if word >> 16 == 0xDAC1 and word >> 10 & 63 <= 17:
            # The number says `PACDA`, which keeps an address as a signed one.
            return (OTHER, None, (word & 31,) if word & 31 != 31 else (),
                    int(word & 0xFFFFFC00 == 0xDAC10800))
        # §4.2: the signed forms of `BLR`, `BR` and `RET` are those three words.
        if word & 0xFFDFF800 == 0xD71F0800:  # BRAA, BRAB, BLRAA, BLRAB
            what = BLR if word >> 21 & 1 else BR
        elif word & 0xFFDFF81F == 0xD61F081F:  # BRAAZ, BRABZ, BLRAAZ, BLRABZ
            what = BLR if word >> 21 & 1 else BR
        elif word in (0xD65F0BFF, 0xD65F0FFF):  # RETAA, RETAB
            return RET, A.Effect('return', rn=30), (), 0
        else:
            return REFUSED, None, (), 0
        rn = word >> 5 & 31
        if what == BR:
            return BR, A.Effect('branch_register', rn=rn), (), 0
        return BLR, A.Effect('call_register', (30,), rn=rn), (30,), None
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
        elif effect.operation == 'orr' and effect.value == 1 << 63 and word >> 31:
            what = LARGE
    elif kind == 'compute':
        if word & 0xFFE00C00 == 0x9A800000:  # 64-bit CSEL
            what, number = SELECT, (word >> 5 & 31, word >> 16 & 31, word & 31)
        elif word & 0xFFFFFC00 == 0x9360FC00:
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


def loads_word(word: int) -> bool:
    """§4.2: `LDR` of a `W` register from a base register with a constant offset."""
    return word & 0xFFC00000 == 0xB9400000 or word & 0xFFE00400 == 0xB8400400


def loads_word_pair(word: int) -> bool:
    """§4.2: `LDP` of two `W` registers: with an offset, before or after."""
    return word & 0xFFC00000 in (0x29400000, 0x29C00000, 0x28C00000)


def clears_high_half(word: int, register: int) -> bool:
    """§4.6 point 7: a data-processing word of 32 bits, or an unsigned load of at most a
    `W` register, whose destination is `register`."""
    if word & 31 != register:
        return False
    group = word >> 25 & 15
    if group in (8, 9):
        return not word >> 31 and word >> 24 & 31 != 16  # ADR writes 64 bits
    if group in (5, 13):
        return not word >> 31
    return (word >> 30 < 3 and (word & 0x3FC00000 == 0x39400000  # unsigned offset
                                or word & 0x3FE00C00 == 0x38600800  # register offset
                                or word & 0x3FE00400 == 0x38400400  # before or after
                                and word >> 5 & 31 != register)
            or word & 0xFF000000 == 0x18000000)  # literal


def computes(word):
    """§4.2, addresses that move: the sources of a 64-bit word that computes another value, else nothing."""
    if not word >> 31:
        return ()
    if word >> 26 & 7 == 4:  # with an immediate
        form, flags = word >> 23 & 7, word >> 29 & 3
        if form == 5 and flags == 3 and word >> 21 & 3 != 3 and word & 31 != 31:
            return [word & 31]  # MOVK keeps a part of Xd, unless it writes the high 16 bits
        if form in (0, 1, 5) or form == 2 and not flags & 1:  # ADR, MOVZ and their like, ADD, SUB
            return ()
        zero = form in (6, 7) or form == 2 or form == 4 and flags == 3  # 31 is not SP as the result
        if zero and word & 31 == 31:
            return ()
        sources = [word >> 5 & 31] if form in (2, 3) or word >> 5 & 31 != 31 else []
        if form == 7 and word >> 16 & 31 != 31:  # EXTR
            sources.append(word >> 16 & 31)
        if form == 6 and flags == 1:  # BFM and its aliases keep a part of Xd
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


def source_registers(word, effect):
    """§4.4: the general registers that the architecture gives a word as source operands, 31 for SP and the
    zero register alike. The registers of a call or a jump are none: such a word does not count as a read."""
    d, n, a, m = word & 31, word >> 5 & 31, word >> 10 & 31, word >> 16 & 31
    group = word >> 25 & 15
    if effect.kind == 'trap':  # UDF
        return ()
    if group in (8, 9):  # an immediate
        family = word >> 23 & 7
        if family in (0, 1):  # ADR, ADRP
            return ()
        if family == 5:  # MOVK keeps bits of Rd; MOVN and MOVZ read nothing
            return (d,) if word >> 29 & 3 == 3 else ()
        if family == 6:  # BFM keeps bits of Rd
            return (n, d) if word >> 29 & 3 == 1 else (n,)
        return (n, m) if family == 7 else (n,)  # EXTR
    if group in (5, 13):  # registers
        if word >> 28 & 1 == 0:
            return (n, m)
        if word >> 24 & 1:  # Ra of SMULH and UMULH is no operand
            return (n, m) if word >> 21 & 3 == 2 else (n, m, a)
        family = word >> 21 & 7
        if family == 2 and word >> 11 & 1:  # CCMP and CCMN of an immediate
            return (n,)
        if family == 6 and word >> 30 & 1:  # one source; the PAC, AUT and XPAC words change Rd
            return (n, d) if m == 1 else (n,)
        return (n, m)
    if group in (7, 15):  # a vector register, or from a general one: SCVTF, UCVTF, FMOV, DUP, INS
        if word & 0x5F000000 == 0x1E000000:
            if not word >> 21 & 1:
                return (n,) if word >> 16 & 31 in (2, 3) else ()
            return (n,) if word >> 10 & 63 == 0 and word >> 16 & 31 in (2, 3, 7, 15) else ()
        lane = m & 15
        if word & 0xBFE0FC00 == 0x0E000C00:
            return (n,) if lane and (lane != 8 or word >> 30 & 1) else ()
        return (n,) if word & 0xFFE0FC00 == 0x4E001C00 and lane else ()
    if group in (10, 11):  # CBZ, CBNZ, TBZ, TBNZ and MSR
        return (d,) if word & 0x7C000000 == 0x34000000 or word >> 20 == 0xD51 else ()
    family, vector = word >> 27 & 7, word >> 26 & 1
    if family == 3 and not word >> 24 & 1:  # a literal
        return ()
    given = () if vector or effect.kind != 'store' else effect.registers
    if family == 7 and word >> 21 & 1 and not word >> 24 & 1:
        if word >> 10 & 3 == 2:  # a register offset
            return (n, m, *given)
        return (n, m) if effect.kind == 'update' else (n,)  # an atomic memory operation
    if family == 1 and vector:  # a structure, after which the base is changed by a register
        return (n, m) if word >> 23 & 1 else (n,)
    if effect.kind == 'update':
        if word >> 23 & 1:  # CAS
            return (n, m, d)
        if word >> 21 & 1 and word >> 31 == 0:  # CASP
            return (n, m, m + 1, d, d + 1)
        return (n, d, a) if word >> 21 & 1 else (n, d)  # STXP and STXR; Rs is the status
    return (n, *given)


def stored_registers(word, effect):
    """§4.3, rule 2: the general registers, 31 for none, that a word puts into memory."""
    d, a, m = word & 31, word >> 10 & 31, word >> 16 & 31
    if effect.vector or effect.kind not in ('store', 'update'):
        return ()
    if effect.kind == 'store':
        given = effect.registers
    elif word >> 27 & 7 == 7:  # an atomic memory operation
        given = (m,)
    elif word >> 23 & 1:  # CAS
        given = (d,)
    elif word >> 21 & 1:  # CASP, or STXP
        given = (d, d + 1) if word >> 31 == 0 else (d, a)
    else:  # STXR
        given = (d,)
    return [r for r in given if r != 31]


KEPT = 0x3FF80000  # x19 to x29
LOST = 0x1FF80000 << 32  # x19 to x28 in the upper half of what `Flow.reaches` gives
REPLACED = LOST << 32  # and above it
FAR = 1 << 16  # §4.3, rule 2: a frame written this far above SP, or at a distance that is not known
HANDED = (*range(9), 20)  # the registers in which a callee can be given an address
BETWEEN = range(9, 19)  # and those in which only a function of the image itself can
AUTHENTICATIONS = frozenset((4, 5, 6, 7, 12, 13, 14, 15))  # of `AUTIA` to `AUTDZB`, the bits 10 to 15
NOTHING = (), False, False, (), False  # what the call of no function of the image loses and receives


def kept_reads(word, what, effect):
    """§4.3, rule 2: the registers of x19 to x29 that a word reads, where an 8-byte store into the frame
    reads its base only, and 30 when x29 is one of them and not as the base of a load."""
    if what == DATA:
        return ()
    if what == REFUSED:
        return range(19, 31)
    if what in (BR, BLR) or (effect is not None and effect.kind == 'store' and not effect.vector
                             and effect.width == 8 and effect.rn in (29, 31)):
        read = (word >> 5 & 31,)
    elif effect is None:  # PAC, AUT and XPAC change Rd
        read = (word & 31, word >> 5 & 31)
    else:
        read = source_registers(word, effect)
    found = [r for r in read if 19 <= r <= 29]
    if 29 in found and not (effect is not None and effect.kind == 'load' and effect.rn == 29 and read.count(29) == 1):
        found.append(30)
    return found


def moved_by(word, op):
    """The constant by which a word moves an address: of ADD and SUB, or the step of a load or store."""
    what, effect = op[:2]
    if effect is None:
        return None
    if effect.kind == 'add' and effect.value is not None and word >> 31:
        return A._signed(effect.value & MASK, 64)
    return effect.step if what == MEMORY else None


CHECK_WORD = 0xCA1E07D0  # EOR X16, X30, X30, LSL #1 of a check of the return address


BELOW = -(1 << 62)  # §4.2: `low` below every slot


def moved_by_register(word, effect, number, regs):
    """§4.2, addresses that move: a store whose offset is a register, or a load or store that changes its
    base by a register, when the base or that register holds a `stack(d)`."""
    changed = bool(number) and effect.step is None
    offset = effect.kind != 'load' and effect.offset is None
    if not (changed or offset):
        return False
    base, index = regs.get(effect.rn), word >> 16 & 31
    if base is not None and base[0] == 's':
        return True
    # A register offset, or the post-index register of a structure; 31 is no register there.
    indexed = changed or word & 0x3B200C00 == 0x38200800
    return indexed and index != 31 and index in regs and regs[index][0] == 's'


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
        # §4.2, addresses that move: an address of the frame on one path and not the same on the other.
        moved = self.low != BELOW and any(
            term[0] == 's' and (key not in (29, 31) or mine is self.slots or mine is other.slots)
            and theirs.get(key) != term
            for one, two in ((self.regs, other.regs), (self.slots, other.slots))
            for mine, theirs in ((one, two), (two, one)) for key, term in mine.items())
        changed = False
        for mine, theirs in ((self.regs, other.regs), (self.slots, other.slots)):
            lost = [k for k, v in mine.items() if theirs.get(k) != v]
            for k in lost:
                del mine[k]
            changed = changed or bool(lost)
        if other.low is not None and (self.low is None or other.low < self.low):
            self.low, changed = other.low, True
        if moved:
            self.low, changed = BELOW, True
        return changed


class Facts:
    """§4.5, of one block: uses (address, by, from, register), roles, calls,
    initializations (object, from, result in x0 or None), type layouts (address,
    from, register), imported layouts (from, register, slot, symbol), of §4.6,
    table branches (table, branch, entries or None, clamped, width, signed, shift,
    anchor) and uses as string literals (address, by, from, register, count or
    None, ASCII or None)."""
    __slots__ = ('uses', 'roles', 'calls', 'initializations', 'layouts', 'imported', 'tables', 'literals', 'stubbed', 'paths', 'anchors')

    def __init__(self):
        self.uses, self.roles, self.calls, self.paths, self.anchors = [], [], [], [], []
        self.initializations, self.layouts, self.imported = [], [], []
        self.tables, self.literals, self.stubbed = [], [], []


def plain(results):
    """The facts of the blocks of a function as something to compare."""
    return [[getattr(facts, name) for name in Facts.__slots__] for facts in results]


class Flow:
    """The flow over the words of the code. `symbol_of` names what a stub leads to,
    `bound_of` the symbol that a pointer slot resolves to."""

    pointed, read = {}, staticmethod(lambda address, width: None)

    def __init__(self, base: int, words, starts, data=frozenset(), symbol_of=lambda target: None,
                 bound_of=lambda slot: None):
        self.base, self.words, self.data, self.symbol_of = base, words, data, symbol_of
        self.bound_of = bound_of
        # Filled by facts(): {object: (calls, references)}, {address: calls
        # that take a layout there}, {(from, register, slot, symbol)}.
        self.initializations, self.layouts, self.imported = {}, {}, set()
        # And {table: {(branch, entries or None, clamped, width, signed, shift, anchor,
        # function)}}.
        self.tables = {}
        # §4.4: the addresses of all tables read, what bounded a table without a count in each
        # function, and the tables of functions that carry nothing.
        self.known_tables, self.bounded_by, self.lost = set(), {}, set()
        self.literals: set = set()  # as Facts holds them
        self.stubbed: set = set()  # (selector slot, call) of §5.16
        self.selector_stub = lambda target: None  # the slot that the selector stub at a target loads
        self.strings = None  # (start, end, ...) of the strings, when the reader has them
        self.starts = [(start - base) // 4 for start in starts]
        self.ends = self.starts[1:] + [len(words)]
        self.function = {start: index for index, start in enumerate(starts)}
        self.ops: list = [None] * len(words)
        self.memo: dict = {}
        self.shorts: dict = {}
        self.summaries: dict = {}
        self.losses: dict = {}  # by target
        # §7.1: whether calls lose what version 11 says; the targets whose calls lose more without the
        # assumption; the functions whose flow asked for such a call; the one whose flow runs.
        self.keeps, self.unlike, self.differing, self.running = False, set(), set(), None
        self.kept_memo: dict = {}  # as `reach_memo`, with the assumption
        self.reach_memo: dict = {}  # number: what the function reads and writes, with all that it reaches
        self.frame_words: dict = {}  # number: what the words write above SP, and the calls with SP's distance
        self.above_memo: dict = {}  # number: how far the function writes above SP, with all that it reaches
        self.endings: dict = {}  # number: (target of its final `B`, whether it has no other branch)
        self.givers = None  # §4.4: the functions that hand out their return address
        self.entries = None  # §4.4: {number of a function: the words that are entered another way}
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
        if what != REFUSED:  # a refused word leaves `low` as it is
            for r in computes(self.words[(place - self.base) // 4]):
                if r in regs and regs[r][0] == 's':
                    state.low = BELOW
        if what == OTHER:
            signing = regs.get(writes[0]) if number and writes else None
            for r in writes:
                regs.pop(r, None)
            if signing and signing[0] == 'a':
                state.set(writes[0], ('g', signing[1]))
        elif what == MEMORY:
            self.memory(state, effect, writes, number, place, facts)
        elif what == ADD:
            source = regs.get(effect.rn)
            for r in writes:
                regs.pop(r, None)
            if source is not None and writes:
                if source[0] in 'pa':
                    value = (source[1] + effect.value) & MASK
                    if not (source[0] == 'a' and self.object_word(source[1], place)):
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
        elif what == LARGE:
            source = None if effect.rn == 31 else regs.get(effect.rn)
            for r in writes:
                regs.pop(r, None)
            if source and source[0] in ('a', 'u') and writes and effect.rd != 31:
                for value in ((source[1],) if source[0] == 'a' else source[1]):
                    facts.literals.append(((value + 32) & MASK, 'largeString', place, effect.rd, None, None))
                if source[0] == 'a':
                    state.set(effect.rd, ('o', source[1]))
        elif what == SELECT:
            first, second, result = number
            found = set()
            for register in (first, second):
                value = None if register == 31 else regs.get(register)
                if not value or value[0] not in ('a', 'u'):
                    found = None
                    break
                found.update((value[1],) if value[0] == 'a' else value[1])
            for r in writes:
                regs.pop(r, None)
            if found and len(found) <= EITHER_LIMIT and result != 31:
                state.set(result, ('a', min(found)) if len(found) == 1 else ('u', frozenset(found)))
        elif what == CONSTANT:
            for r in writes:
                regs.pop(r, None)
            if writes:
                state.set(writes[0], ('c', number))
        elif what == REFUSED:
            regs.clear()
            state.slots.clear()

    def object_word(self, address: int, place: int) -> bool:
        """Whether the word at `place` takes 32 from an address in the strings."""
        return (bool(self.strings) and self.strings[0] <= address < self.strings[1]
                and self.words[(place - self.base) // 4] & 0xFFFFFC00 == SUB_32)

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
        if moved_by_register(self.words[(place - self.base) // 4], effect, number, regs):
            state.low = BELOW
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
        if kind == 'load' and (tag == 'p' or tag == 'a') and offset is not None:
            word = self.words[(place - self.base) // 4]
            if loads_word(word) or loads_word_pair(word):
                results = [(r, ('z', (base[1] + offset + 4 * i) & MASK))
                           for i, r in enumerate(effect.registers)]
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

    def charge(self, words):
        """Called before so many words are read for a call; a reader with a limit counts them."""

    def summary(self, number):
        """(registers of x19-x28 that are lost, whether a word is refused, the registers that are stored,
        those of the lost ones that are only loaded back from the frame, the registers that are read, as
        `kept_reads` has them, the functions that `B` and conditional branches lead to, those that `BL` calls, whether it
        stores with the stack pointer and never writes it)."""
        found = self.summaries.get(number)
        if found is None:
            start, end = self.starts[number], self.ends[number]
            self.charge(end - start)
            written, saved, refused = set(), set(), False
            other = set()  # written by another word than such a load
            read, leads, calls = set(), set(), set()
            stores = moves = False
            for index in range(start, end):
                what, effect, writes, target = self.ops[index]
                read.update(kept_reads(self.words[index], what, effect))
                if what in (B, BL, COND) and target in self.function:
                    (calls if what == BL else leads).add(self.function[target])
                if what == REFUSED:  # it can write every register and every slot
                    refused = True
                    written.update(range(19, 29))
                    other.update(range(19, 29))
                written.update(writes)
                if not (effect and effect.kind == 'load' and not effect.vector and effect.width == 8
                        and effect.rn in (29, 31)):
                    other.update(writes)
                moves = moves or bool(effect and effect.writes_sp)
                stores = stores or bool(effect and effect.kind in ('store', 'update') and effect.rn == 31)
                if (effect and effect.kind == 'store' and not effect.vector and effect.width == 8
                        and effect.rn in (29, 31)):
                    saved.update(effect.registers)
            found = self.summaries[number] = (
                tuple(r for r in range(19, 29) if r in written and r not in saved),
                refused, saved, written - other, read, leads, calls, stores and not moves)
        return found

    def reaches(self, number, keeps=False):
        """§4.3, rule 2, a bit each: what the function and all that it calls or goes on to read of x19 to
        x29; bit 30, whether that is x29 and not as the base of a load; 32 bits higher what the function
        and those that it calls lose of x19 to x28; and 32 bits higher what of it is lost by another word than
        a load from the frame, on any way. What a function before on the way, or the one itself, has stored is
        left out, but not what one behind a `B` or a conditional branch replaces. The least solution over the
        functions that are reached. With `keeps`, the assumption of §7.1 leaves the last part out."""
        memo = self.kept_memo if keeps else self.reach_memo
        if number in memo:
            return memo[number]
        open_, pending = {}, [number]  # number: (its own part, its ways: what they let through, whether by a branch)
        while pending:
            one = pending.pop()
            if one in open_ or one in memo:
                continue
            registers, _, saved, loaded, read, leads, calls, _ = self.summary(one)
            stored = sum(1 << r for r in saved if 19 <= r <= 29)
            through = ~(stored | (stored & 1 << 29) << 1 | stored << 32 | stored << 64)
            lost = self.lost_to_the_end(self.base + 4 * self.starts[one])[0]
            own = (sum(1 << r for r in read) | sum(1 << r + 32 for r in lost)) & (through | LOST)
            if not keeps:
                own |= sum(1 << r + 64 for r in registers if r not in loaded)
            final, alone = self.endings[one]
            goes_on = {self.function.get(final)} if alone else set()
            ways = [(other, through & (-1 if other in goes_on else ~LOST), True) for other in leads]
            if stored != KEPT:
                ways += [(other, through, False) for other in calls]
            open_[one] = own, ways
            pending += [other for other, _, _ in open_[one][1]]
        found, changed = {one: own for one, (own, _) in open_.items()}, True
        while changed:
            self.charge(len(open_))
            changed = False
            for one, (_, ways) in reversed(open_.items()):
                value = found[one]
                for other, bits, branches in ways:
                    behind = found[other] if other in found else memo[other]
                    value |= behind & bits
                    if branches:
                        value |= behind & REPLACED | (behind & REPLACED) >> 32
                if value != found[one]:
                    found[one], changed = value, True
        memo.update(found)
        return found[number]

    def frame_written(self, number):
        """§4.3, rule 2: (how far above SP at the start the words of a function write, 0 when they do not,
        FAR when that is not known, the calls and ways out to functions, each with the distance of SP, None
        when it is not known, and the registers of x19 to x28 that hold such an address). Each address made
        from SP is followed path by path: it lies at most so far above SP at the start."""
        found = self.frame_words.get(number)
        if found is not None:
            return found
        first, end = self.starts[number], self.ends[number]
        self.charge(end - first)
        ways, above, calls = self.jump_ways(number), 0, set()
        # What no path reaches without a loop that moves an address up.
        limit = min(FAR, sum(max(0, moved_by(self.words[i], self.ops[i]) or 0) for i in range(first, end)))
        states, pending = {first: {31: 0}}, [first]  # word: {register: distance at most, None when not known}
        while pending:
            index = pending.pop()
            self.charge(1 + len(ways[index]))
            # The place behind the last word, to which `BR`s lead, passes on what they hold.
            what, effect, writes, target = self.ops[index] if index < end else (OTHER, None, (), 0)
            word, held = self.words[index] if index < end else 0, dict(states[index])
            far = {r for r, at in held.items() if at is None or at >= 0}  # at the caller's frame, or may be
            leaves = what in (BL, BLR, BR)
            if what == DATA:  # a path into words that are no code
                above = FAR
            elif what in (B, COND):
                leaves = not first <= (target - self.base) // 4 < end
            if leaves:
                if far.intersection(HANDED):
                    above = FAR
                if what not in (BLR, BR):
                    other = self.function.get(target)
                    if other is not None:
                        if far.intersection(BETWEEN):
                            above = FAR
                        calls.add((other, held[31], tuple(r for r in range(19, 29) if r in far)))
                    elif what != BL and self.number_of(target) is not None:  # behind the start of a function
                        above = FAR
                if what in (BL, BLR):
                    held = {r: at for r, at in held.items() if 18 < r != 30}
            elif what == REFUSED:  # it can write anywhere
                above, held = FAR, {31: None}
            elif what == MEMORY and effect.rn is not None:
                base = held.get(effect.rn, 'none')
                if effect.kind != 'load':
                    other = word >> 16 & 31
                    if base != 'none':
                        placed = base is not None and effect.offset is not None
                        above = max(above, min(base + effect.offset + effect.size, FAR) if placed else FAR)
                    elif effect.offset is None and word & 0x3B200C00 == 0x38200800 and other in held and other != 31:
                        above = FAR
                    if far.intersection(stored_registers(word, effect)):
                        above = FAR  # the address can be read back
                for r in writes:
                    held.pop(r, None)
                if target and base != 'none' and not (effect.kind == 'load' and not effect.vector and effect.rn != 31
                                                      and effect.rn in effect.registers):  # the base is changed
                    held[effect.rn] = None if base is None or effect.step is None else base + effect.step
            elif effect is not None and writes:
                value = self.formed(word, effect, held)
                for r in writes:
                    held.pop(r, None)
                    if value != 'none':
                        held[r] = value
                held.setdefault(31, None)
            held = {r: None if at is None or at > limit else at for r, at in held.items()}
            if index + 1 == end and what not in NO_PASS:  # on into the next function
                if number + 1 == len(self.starts) or any(at is None or at >= 0 for r, at in held.items() if r != 31):
                    above = FAR
                else:
                    calls.add((number + 1, held[31], ()))
            for after in ways[index]:
                before = states.get(after)
                if before is None:
                    states[after] = held
                    pending.append(after)
                    continue
                joined = dict(before)
                for r, at in held.items():
                    joined[r] = at if r not in before else None if at is None or before[r] is None else max(at, before[r])
                if joined != before:
                    states[after] = joined
                    pending.append(after)
        found = self.frame_words[number] = max(above, 0), calls
        return found

    def formed(self, word, effect, held):
        """What a word that computes makes of the addresses in `held`: at most how far above SP at the start the
        result lies, None when that is not known, 'none' when it has no such address as a source."""
        if effect.kind == 'move':
            return held.get(effect.rm, 'none') if word >> 31 and effect.rm != 31 else 'none'
        if effect.kind == 'add' and effect.value is not None and word >> 31 and effect.rn in held:
            at = held[effect.rn]
            return None if at is None else at + moved_by(word, (OTHER, effect, (), 0))
        sources = {r for r in computes(word) if r in held}
        if not sources:
            return 'none'
        ats = [held[r] for r in sources]
        first, second = word >> 5 & 31, word >> 16 & 31
        shifted = word & 0xDF200000 == 0xCB000000 and word >> 22 & 3 < 2  # SUB, SUBS with LSL or LSR
        extended = word & 0xDFE00000 == 0xCB200000 and not word >> 15 & 1  # with an extension by zeros
        down = (shifted or extended) and sources == {first} and first != second
        if effect.kind == 'logical' and effect.operation == 'and' and word >> 23 & 63 == 0x24:
            over = ~effect.value & MASK
            down = not over & over + 1  # the mask clears low bits only
        if None in ats or not (down or word & 0xFFE00C00 == 0x9A800000):  # CSEL gives one of the two
            return None
        return max(ats)

    def written_above(self, number):
        """§4.3, rule 2: how far above its own SP at the start a function writes, with the functions that it calls
        or goes on to: the least solution over the functions that are reached."""
        if number in self.above_memo:
            return self.above_memo[number]
        open_, pending = {}, [number]
        while pending:
            one = pending.pop()
            if one not in open_ and one not in self.above_memo:
                open_[one] = self.frame_written(one)
                pending += [other for other, _, _ in open_[one][1]]
        found, changed = {one: above for one, (above, _) in open_.items()}, True
        while changed:
            self.charge(len(open_))
            changed = False
            for one, (_, calls) in reversed(open_.items()):
                value = found[one]
                for other, at, held in calls:
                    beyond = found[other] if other in found else self.above_memo[other]
                    if beyond:
                        value = max(value, FAR if at is None or beyond == FAR else min(at + beyond, FAR))
                    if held and value < FAR and any(self.reaches(other) >> r & 1 for r in held):
                        value = FAR
                if value != found[one]:
                    found[one], changed = value, True
        self.above_memo.update(found)
        return found[number]

    def ended_into(self, target, straight=False):
        """The number of the function at `target` and of each one that it ends into by `B`; with
        `straight`, only as long as the function has no other branch, return or trap."""
        seen = set()
        while (number := self.function.get(target)) is not None and number not in seen:
            seen.add(number)
            yield number
            if number not in self.endings:
                ops = self.ops[self.starts[number]:self.ends[number]]
                self.endings[number] = (ops[-1][3] if ops and ops[-1][0] == B else None,
                                        not any(op[0] in (B, COND, BR, RET, TRAP) for op in ops[:-1]))
            target, alone = self.endings[number]
            if target is None or straight and not alone:
                break

    def lost_to_the_end(self, target):
        """(registers, whether a word is refused) as `lost_by_call` has them, of the function at `target`
        and its final `B`s alone, and whether one of them stores with the stack pointer and never writes it."""
        lost, refused, stored, spills = set(), False, set(), False
        straight = set(self.ended_into(target, straight=True))
        for number in self.ended_into(target):
            registers, unknown, saved, loaded, *_, spilled = self.summary(number)
            refused = refused or unknown
            if number not in straight and not unknown:
                continue
            lost.update(r for r in registers if not (r in stored and r in loaded))
            stored, spills = stored | saved, spills or spilled
        return lost, refused, spills

    def lost_by_call(self, target):
        """§4.3, rule 2: (registers of x19 to x28 that a call of the function at `target` loses, whether
        it loses every slot, whether a word of it or along its final `B`s is refused, the registers of
        x19 to x29 that it receives, whether it can write through x29)."""
        found = self.losses.get(target)
        if found is None:
            number = self.function.get(target)
            _, refused, spills = self.lost_to_the_end(target)

            def losses(reached, every):
                return (tuple(r for r in range(19, 29) if reached >> r + 32 & 1), refused or every, refused,
                        tuple(r for r in range(19, 30) if reached >> r & 1), bool(reached >> 30 & 1))

            strict = kept = losses(0, False)
            if number is not None:
                above = self.written_above(number) > 0
                strict, kept = losses(self.reaches(number), above), losses(self.reaches(number, True), above and spills)
            if strict != kept:
                self.unlike.add(target)
            found = self.losses[target] = kept if self.keeps else strict
        if target in self.unlike:
            self.differing.add(self.running)
        return found

    def is_zero(self, value) -> bool:
        return value == ('c', 0)

    def call(self, state: State, target, place: int, facts: Facts, depth=0):
        regs = state.regs
        if target is not None:
            slot = self.selector_stub(target)
            if slot is not None:
                facts.stubbed.append((slot, place))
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
            if symbol == STRING_LITERAL:
                self.string_literal(regs, place, facts)
            if symbol in TASK_STARTS:
                pointer = regs.get(3)
                if pointer and pointer[0] in ('a', 'g'):
                    facts.uses.append((pointer[1], 'asyncFunction', place, 3))
            elif symbol == TASK_ALLOCATION:
                size = regs.get(0)
                if size and size[0] == 'z':
                    facts.uses.append(((size[1] - 4) & MASK, 'asyncFunction', place, 0))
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
        if self.is_zero(regs.get(21)):  # a caller passes null in it to a callee that can throw
            del regs[21]
        lost, every, _, _, through = NOTHING if number is None else self.lost_by_call(target)
        if through:  # the frame lies below x29 and above it
            state.low = BELOW
        state.forget_above()
        if number is not None:
            for r in lost:
                regs.pop(r, None)
            if every:
                state.slots.clear()
        if found is None and target is not None:
            found = ('r', target, tuple(v[1] if v is not None and v[0] == 'a' else None for v in held))
        if found is not None:
            state.set(0, found)

    def string_literal(self, regs, place, facts):
        """§4.5: a call of String's initializer for literals, from the state before it."""
        address, count, ascii = (regs.get(r) for r in range(3))
        if address and address[0] == 'a':
            count = count[1] if count and count[0] == 'c' else None
            ascii = bool(ascii[1]) if ascii and ascii[0] == 'c' and ascii[1] in (0, 1) else None
            facts.literals.append((address[1], 'literalCall', place, 0, count, ascii))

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

    # §4.6 Table branches
    def last_write(self, register, before, block):
        """The index of the nearest word of the block before `before` that writes the register,
        or None. A call, a refused word and a data word write every register."""
        for index in range(before - 1, block - 1, -1):
            op = self.ops[index]
            if op[0] in (BL, BLR, REFUSED, DATA) or register in op[2]:
                return index
        return None

    def table_shapes(self, block, limit):
        """Points 1, 3 and 4: the ways in which the block can end in a table branch, as
        (add, load, anchor register), the order given first."""
        branch = limit - 1
        word = self.words[branch]
        target = word >> 5 & 31
        if word & 0xFFFFFC1F != 0xD61F0000 or target == 31:
            return []
        add = self.last_write(target, branch, block)
        if add is None or self.ops[add][0] == DATA:  # a data word is no ADD
            return []
        word = self.words[add]
        shift = word >> 10 & 63
        if word & 0xFFE00000 != 0x8B000000 or word & 31 != target or shift > 3:
            return []
        first, second = word >> 5 & 31, word >> 16 & 31
        if first == 31 or second == 31:  # the zero register, not the stack pointer
            return []
        found = []
        for anchor, entry in ((first, second), (second, first))[:1 if shift else 2]:
            load = self.last_write(entry, add, block)
            if load is None:
                continue
            word = self.words[load]
            form = TABLE_LOADS.get(word & 0xFFE00C00)
            if form is None or self.ops[load][0] == DATA or word & 31 != entry:
                continue
            if word >> 5 & 31 == 31 or word >> 16 & 31 == 31:  # base and index
                continue
            option, scaled = word >> 13 & 7, word >> 12 & 1
            if option not in (UXTW, LSL, SXTW) or form[0] > 1 and not scaled:
                continue
            found.append((add, load, anchor))
        return found

    def clamped(self, block, load):
        """The number of entries of a clamped table, or None."""
        words = self.words
        word = words[load]
        index = word >> 16 & 31
        if word >> 13 & 7 != LSL:  # the load takes all of the register
            return None
        select = self.last_write(index, load, block)
        if select is None or select - 1 < block or words[select] != CSEL_LS_ZERO | index << 5 | index:
            return None
        compare = words[select - 1]
        if select - 1 in self.data or compare & 0xFFC003FF != 0xF100001F | index << 5:
            return None
        return (compare >> 10 & 0xFFF) + 1

    def checked(self, block, load, first, leaders, order, targets):
        """Points 5 to 7: the number of entries, or None."""
        words = self.words
        branch = block - 1
        # The comparison stands in the block of the branch: the branch does not begin one.
        if (branch - 1 < first or branch in self.data or branch - 1 in self.data or branch in leaders
                or block in targets):
            return None
        condition = words[branch]
        if condition & 0xFF000010 != 0x54000000 or condition & 15 not in (2, 8):
            return None
        compare = words[branch - 1]
        register = compare >> 5 & 31
        if compare & 0x7FC0001F != 0x7100001F or register == 31:
            return None
        limit = compare >> 10 & 0xFFF
        word = words[load]
        index, option = word >> 16 & 31, word >> 13 & 7
        narrow_move = False
        written = self.last_write(index, load, block)
        if written is None:
            if index != register:
                return None
        else:
            move = words[written]
            if (move & 0x7FE0FFE0 != 0x2A0003E0 or move & 31 != index or move >> 16 & 31 != register
                    or written in self.data or self.last_write(register, written, block) is not None):
                return None
            narrow_move = not move >> 31
        if not (compare >> 31 or option == UXTW or narrow_move):
            head = order[bisect_right(order, branch) - 1]
            written = self.last_write(register, branch - 1, head)
            if (written is None or self.ops[written][0] in (BL, BLR, REFUSED, DATA)  # writes all
                    or not clears_high_half(words[written], register)):
                return None
        return limit + 1 if condition & 15 == 8 else limit

    def table_branch(self, block, limit, shapes, held, first, leaders, order, targets, found):
        """Point 2 and the base of point 3, from the states of the walk; then the facts."""
        for add, load, anchor_register in shapes:
            word = self.words[load]
            register = word >> 5 & 31
            anchor, table = held.get((add, anchor_register)), held.get((load, register))
            if not (anchor and anchor[0] == 'a' and table and table[0] == 'a'):
                continue
            width, signed = TABLE_LOADS[word & 0xFFE00C00]
            count = self.clamped(block, load)
            clamp = count is not None
            if not clamp:
                count = self.checked(block, load, first, leaders, order, targets)
            found.anchors.append((add, anchor_register, block))
            found.uses.append((table[1], 'table', self.base + 4 * load, register))
            found.tables.append((table[1], self.base + 4 * (limit - 1), count, clamp, width, signed,
                                 self.words[add] >> 10 & 63, anchor[1]))
            return

    # §4.4 Order
    def walk(self, state, block, limit, bounds, found, watched=None, held=None):
        """The words of one block, from `state`; the kind of the last one."""
        low_address, high_address = bounds
        what = OTHER
        for index in range(block, limit):
            op = self.ops[index]
            what = op[0]
            for register in watched.get(index, ()) if watched else ():
                # 31 holds the stack pointer, which is never `address`.
                held[index, register] = state.regs.get(register)
            if what in BRANCHES or what == DATA:
                place = self.base + 4 * index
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
                self.step(state, op, self.base + 4 * index, found)
        return what

    def calls_out(self, block, limit, low_address, high_address):
        """Whether a `BL`, or a `B` that is a call, stands in the block."""
        return any(op[0] == BL or op[0] == B and (not low_address <= op[3] < high_address or op[3] == low_address)
                   for op in self.ops[block:limit])

    def run(self, number: int) -> list[Facts]:
        """The facts of each block of one function. With a `BR`, a table that is read leads to
        its entries, and a function into which a `BR` can go by another way carries nothing."""
        self.running = number
        first, end = self.starts[number], self.ends[number]
        if not any(self.ops[index][0] == BR for index in range(first, end)):
            return self.follow(number)
        low, high = self.base + 4 * first, self.base + 4 * end
        edges: dict = {}  # the index of a `BR`: the indexes to which the entries of its table lead
        loose: set = set()  # the `BR`s of tables without a count: they pass no state on
        seen: dict = {}  # (table, `BR`): the table and its use, from any reading
        bounds = self.bounded_by[number] = {}
        # The tables are first looked for while a block that nothing reaches leaves the others
        # alone, then read again with all that such blocks pass on. Only the second answer is used.
        for first_look in (True, False):
            while True:
                found = self.follow(number, edges, first_look=first_look, loose=loose)
                grown = False
                for facts in found:
                    for table in facts.tables:
                        use = next(u for u in facts.uses if u[1] == 'table' and u[0] == table[0])
                        seen[table[:2]] = table, use
                        self.known_tables.add(table[0])
                for table, _ in list(seen.values()):
                    branch = (table[1] - self.base) // 4
                    after = None
                    if table[2] is None:
                        after = bounds[table[0]] = self.table_after(table[0])
                        if branch not in loose:
                            loose.add(branch)
                            grown = True
                    targets = self.table_targets(table, low, high, after)
                    if not targets <= edges.get(branch, set()):
                        edges[branch] = edges.get(branch, set()) | targets
                        grown = True
                if not grown:
                    break
        # §4.4: an address inside the function that a slot holds, or that code forms and does not
        # use up as the anchor of a table that was read, says that a `BR` can go to unknown words.
        # So does a word of the function that gives its own start: a sum can lead on from there.
        # And so does the return address of one of its calls that becomes a value.
        used_up = {self.base + 4 * word for facts in found for anchor in facts.anchors
                   if (word := self.anchor_word(*anchor)) is not None}
        # A table in the code holds no instruction, so its own address is none to go to.
        tables = {table[0] for facts in found for table in facts.tables}
        if (any(low < address < high for address in self.pointed.values())
                or self.own_return(number) is not None
                or any(self.gives(use, low) and use[2] not in used_up for facts in found for use in facts.uses)
                or any(low < use[0] < high and use[1] in ('formed', 'moved') and use[2] not in used_up
                       and use[0] not in tables
                       for facts in found for use in facts.uses)):
            # The tables that were seen stay rows, with no count.
            kept = Facts()
            for table, use in seen.values():
                self.lost.add(table[0])
                kept.uses.append(use)
                kept.tables.append((*table[:2], None, False, *table[4:]))
            return self.follow(number, alone=True) + [kept]
        return found

    # §4.4 The return address.
    def link_read(self, index):
        """How a word reads x30: 0 not, or for a use that hands it to nobody, 1 to store it in the frame, 2 otherwise."""
        what, effect = self.ops[index][:2]
        word = self.words[index]
        if what in (DATA, RET, B, BL, TRAP) or word == CHECK_WORD:
            return 0
        if what in (BR, BLR):  # the target, and the modifier of the signed forms
            return 2 if word >> 5 & 31 == 30 or word >> 24 & 1 and word & 31 == 30 else 0
        if word >> 16 == 0xDAC1 and word >> 10 & 63 <= 17:  # PAC, AUT and XPAC change Rd
            return 2 if word >> 5 & 31 == 30 else 0
        if effect is None:
            return 2 if 30 in (word & 31, word >> 5 & 31, word >> 10 & 31, word >> 16 & 31) else 0
        if 30 not in source_registers(word, effect):
            return 0
        return 1 if (effect.kind == 'store' and not effect.vector and effect.rn in (29, 31)
                     and effect.offset is not None) else 2

    def link_ways(self, number, calls):
        """{word: the words of the function that run next}. A `BR` leads to every word that nothing else leads to;
        with `calls` a `BL` into the function leads there, too."""
        first, end = self.starts[number], self.ends[number]
        ways: dict = {i: [] for i in range(first, end)}
        for i in range(first, end):
            op = self.ops[i]
            if i + 1 < end and op[0] not in NO_PASS:
                ways[i].append(i + 1)
            if op[0] in (B, COND) or calls and op[0] == BL:
                target = (op[3] - self.base) // 4
                if first <= target < end:
                    ways[i].append(target)
        led = {j for several in ways.values() for j in several}
        free = [i for i in range(first + 1, end) if i not in led and self.ops[i][0] != DATA]
        for i in range(first, end):
            if self.ops[i][0] == BR:
                ways[i] = free
        return ways

    def jump_ways(self, number):
        """§4.3, rule 2: `link_ways`, but a `BR` whose address the function computed leads to every word that is no
        data. The `BR`s of each kind lead there through one place behind the last word, which is no word: the ways are
        as many as the words, not as the words times the `BR`s."""
        first, end = self.starts[number], self.ends[number]
        ways = self.link_ways(number, False)
        whole = [i for i in range(first, end) if self.ops[i][0] == BR]
        if not whole:
            return ways
        ways[end], ways[end + 1] = ways[whole[0]], [i for i in range(first, end) if self.ops[i][0] != DATA]
        ways.update((i, [end]) for i in whole)
        low, high = self.base + 4 * first, self.base + 4 * end
        inside = any(self.ops[i][0] == ADDRESS and low < self.ops[i][1].value < high for i in range(first, end))
        before: dict = {}
        for i, several in ways.items():
            for j in several:
                before.setdefault(j, []).append(i)
        self.charge(2 * (end - first))
        while True:  # a `BR` that leads to more words is a way to the others
            computed = {i for i in whole if inside or not self.taken_whole(i, number, before)}
            if not computed:
                return ways
            ways.update((i, [end + 1]) for i in computed)
            before.setdefault(end + 1, []).extend(sorted(computed))
            whole = [i for i in whole if i not in computed]
            before[end] = whole

    def taken_whole(self, index, number, before):
        """§4.3, rule 2: whether the function did not compute the address of the `BR` at `index`: on every way to it the
        register was last written by an 8-byte load, by a `MOV` from such a register or by an authentication, or it is
        an argument or context register as at the start."""
        first, end = self.starts[number], self.ends[number]
        pending, seen = [(index, self.words[index] >> 5 & 31)], set()
        while pending:
            at, register = pending.pop()
            if register == 31 or at == first and not (register <= 8 or register in (20, 22)):
                return False
            for i in before.get(at, ()):
                if (i, register) in seen:
                    continue
                seen.add((i, register))
                self.charge(1)
                if i >= end:  # the place behind the last word
                    pending.append((i, register))
                    continue
                what, effect, writes, target = self.ops[i]
                word = self.words[i]
                if what in (BL, BLR):
                    if register <= 18 or register == 30:
                        return False
                    pending.append((i, register))
                elif what == REFUSED:
                    return False
                elif register not in writes or (word >> 16 == 0xDAC1 and word >> 10 & 63 in AUTHENTICATIONS
                                                and word & 31 == register):
                    pending.append((i, register))
                elif word & 0xFFE0FFE0 == 0xAA0003E0:
                    pending.append((i, word >> 16 & 31))
                elif not (what == MEMORY and effect.kind == 'load' and not effect.vector and effect.width == 8
                          and register in effect.registers and not (target and register == effect.rn)):
                    return False
        return True

    def frame_places(self, number):
        """{word: (what SP holds before it, what x29 holds)}, each as its distance from SP at the start, None when it
        is not known, or for x29 'other' when it holds the frame register of a caller."""
        first = self.starts[number]
        ways, entered = self.link_ways(number, False), self.entered_words(number)
        places = {first: (0, 'other'), **{i: (None, None) for i in entered}}
        pending = [first, *entered]
        while pending:
            i = pending.pop()
            sp, fp = places[i]
            what, effect, writes, _ = self.ops[i]
            word = self.words[i]
            if effect is not None and what not in BRANCHES and what != DATA:
                formed = None
                if word & 0xBF800000 == 0x91000000 and word >> 5 & 31 in (29, 31):  # ADD, SUB of an immediate
                    by = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
                    from_ = sp if word >> 5 & 31 == 31 else fp
                    if type(from_) is int:
                        formed = from_ - by if word >> 30 & 1 else from_ + by
                moves = effect.kind in ('load', 'store') and effect.step != 0
                based = {31: sp, 29: fp}.get(effect.rn) if moves else None
                stepped = based + effect.step if type(based) is int and effect.step is not None else None
                if effect.writes_sp:
                    sp = stepped if moves and effect.rn == 31 else formed
                if effect.kind == 'load' and not effect.vector and 29 in effect.registers:
                    fp = 'other'
                elif moves and effect.rn == 29:
                    fp = stepped
                elif 29 in writes:
                    fp = formed
            for j in ways[i]:
                before = places.get(j)
                joined = (sp, fp) if before is None else tuple(a if a == b else None for a, b in zip(before, (sp, fp)))
                if joined != before:
                    places[j] = joined
                    pending.append(j)
        return places

    def link_given(self, number):
        """§4.4: whether the words of a function hand out its return address."""
        words = range(self.starts[number], self.ends[number])
        reads = {i: self.link_read(i) for i in words}
        if 2 in reads.values():
            return True
        stores = [i for i in words if reads[i]]
        loads = [i for i in words if self.ops[i][0] == MEMORY and self.ops[i][1].kind in ('load', 'update')
                 and self.ops[i][1].rn in (29, 31)] if stores else []
        if not loads:
            return False
        places = self.frame_places(number)

        def held(i):
            return places.get(i, (None, None))[self.ops[i][1].rn == 29]

        kept = set()  # where x30 stands
        for i in stores:
            effect, at = self.ops[i][1], held(i)
            for n, r in enumerate(effect.registers):
                if r == 30:
                    kept.add(at + effect.offset + effect.width * n if type(at) is int else None)
        for i in loads:
            effect, at = self.ops[i][1], held(i)
            if at == 'other':
                continue
            if effect.vector or effect.kind == 'update':
                parts = [(0, effect.size)]
            else:
                parts = [(effect.width * n, effect.width) for n, r in enumerate(effect.registers) if r not in (30, 31)]
            if not parts:
                continue
            if at is None or effect.offset is None or None in kept:
                return True
            for part, size in parts:
                low = at + effect.offset + part
                if any(low < place + 8 and place < low + size for place in kept):
                    return True
        return False

    def entered_words(self, number):
        """§4.4: the words behind the start of a function to which a `BL` of any function or a `B` or conditional branch of
        another leads."""
        if self.entries is None:
            self.entries = {}
            for source, first in enumerate(self.starts):
                for op in self.ops[first:self.ends[source]]:
                    if op[0] in (B, BL, COND):
                        into, target = self.number_of(op[3]), (op[3] - self.base) // 4
                        if into is not None and (into != source or op[0] == BL) and target != self.starts[into]:
                            self.entries.setdefault(into, set()).add(target)
        return self.entries.get(number, frozenset())

    def number_of(self, address):
        """The number of the function in which an address of code stands, or None."""
        index = (address - self.base) // 4
        if not self.starts or not self.starts[0] <= index < len(self.words):
            return None
        return bisect_right(self.starts, index) - 1

    def link_givers(self):
        """§4.4: the functions that hand out their return address, by their words or by a branch to such a one."""
        if self.givers is None:
            found = self.givers = {n for n in range(len(self.starts)) if self.link_given(n)}
            into: dict = {}
            for number, first in enumerate(self.starts):
                for op in self.ops[first:self.ends[number]]:
                    if op[0] in (B, COND):
                        into.setdefault(self.number_of(op[3]), set()).add(number)
            pending = list(found)
            while pending:
                for number in into.get(pending.pop(), ()):
                    if number not in found:
                        found.add(number)
                        pending.append(number)
        return self.givers

    def own_return(self, number):
        """§4.4: the address of a word by which a return address inside the function can become a value in it: a `BL`
        to a function that hands it out, or a word that reads x30 behind one of the function's own calls. Or None."""
        for i in range(self.starts[number], self.ends[number]):
            if self.ops[i][0] == BL and self.number_of(self.ops[i][3]) in self.link_givers():
                return self.base + 4 * i
        return next((self.base + 4 * i for i in sorted(self.behind_calls(number)) if self.link_read(i)), None)

    def behind_calls(self, number):
        """§4.4: the words of a function before which x30 can hold what one of its own calls put there. Where it is
        entered another way, nothing is known of x30."""
        calls = [i for i in range(self.starts[number], self.ends[number]) if self.ops[i][0] in (BL, BLR)]
        entered = self.entered_words(number)
        ways = self.link_ways(number, True) if calls or entered else {}
        pending, seen = [*(j for i in calls for j in ways[i]), *entered], set()
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            seen.add(i)
            # PAC, AUT and XPAC leave the address; a hint does one of these or nothing.
            signs = self.words[i] >> 16 == 0xDAC1 or self.words[i] & 0xFFFFF01F == 0xD503201F
            if self.ops[i][0] not in (BL, BLR) and (signs or 30 not in self.ops[i][2]):
                pending.extend(ways[i])
        return seen

    def table_after(self, address):
        """The address of the next table that any function reads, or None."""
        return min((other for other in self.known_tables if other > address), default=None)

    def anchor_word(self, add, register, block):
        """§4.4: the index of the word that forms the anchor of the `ADD` of a table jump, when
        that address serves nothing else: no word up to the `ADD` reads it, and the `ADD` writes
        its register, or it is an `ADR` of its own place."""
        word = self.last_write(register, add, block)
        if word is None:
            return None
        for index in range(word + 1, add):
            between = self.words[index]
            if (self.ops[index][0] == REFUSED or self.ops[index][0] in BRANCHES or self.ops[index][0] == DATA
                    or any(between >> shift & 31 == register for shift in (0, 5, 10, 16))):
                return None
        own = self.words[word] & 0xFFFFFFE0 == 0x10000000  # `ADR Xd, .`
        return word if own or self.words[add] & 31 == register else None

    def table_targets(self, table, low, high, after):
        """The word indexes to which the entries of a table that was read lead, inside the function.
        Without a count, the entries end before `after`, where another table that is read begins,
        and before the first that leads out of the function."""
        address, _, count, _, width, signed, shift, anchor = table[:8]
        found = set()
        most = (high - low) // 4
        if count is None and after is not None:
            most = min(most, (after - address) // width)
        for number in range(count if count is not None else most):
            entry = self.read(address + number * width, width)
            if entry is None:
                break
            target = (anchor + (int.from_bytes(entry, 'little', signed=signed) << shift)) & MASK
            if low <= target < high and not target % 4:
                found.add((target - self.base) // 4)
            elif count is None:  # an entry that leads out of the function ends an unbounded table
                break
        return found

    def gives(self, use, address):
        """§4.4: whether the word of a use gives `address` as a value."""
        value, how, place = use[:3]
        if how in ('formed', 'moved'):
            return value == address
        effect = self.ops[(place - self.base) // 4][1]
        return how == 'accessed' and effect.kind == 'load' and self.pointed.get(value) == address

    def follow(self, number: int, edges=None, alone=False, first_look=False, loose=()) -> list[Facts]:
        """The facts from the states that stand at the end. `edges` lead from a `BR` to words,
        where blocks begin, too; from a `BR` in `loose` they are entries with nothing known, as the words are
        that a `BL` or another function enters; `alone` says that nothing passes from one word to the next.
        `first_look` keeps what a block that nothing reaches passes on from those reached before."""
        edges = edges or {}
        first, end = self.starts[number], self.ends[number]
        if first == end:
            return []
        ops, base = self.ops, self.base
        low_address, high_address = base + 4 * first, base + 4 * end
        leaders, targets = {first}, set()  # targets: where a direct branch of the function leads
        for index in range(first, end):
            what = ops[index][0]
            if what in ENDS:
                leaders.add(index + 1)
                if (what == B or what == COND) and low_address <= ops[index][3] < high_address:
                    leaders.add((ops[index][3] - base) // 4)
                    targets.add((ops[index][3] - base) // 4)
        entered = self.entered_words(number)
        leaders |= entered
        targets |= entered
        leaders.update(range(first, end) if alone else set().union(*edges.values()))
        leaders.discard(end)
        order = sorted(leaders)
        limits = dict(zip(order, order[1:] + [end]))
        states: dict = {first: State({**dict(enumerate(ENTRY)), 31: ('s', 0)})}
        facts: dict = {}
        pending, queued, closed, fresh = [first], {first}, set(), [first]
        unreached = 0
        # §4.5: for a block with a call, the state that each block before it passes on.
        shared = {block for block in order if self.calls_out(block, limits[block], low_address, high_address)}
        incoming: dict = {}
        if not alone:
            nothing = set().union(*(edges.get(branch, ()) for branch in loose)) if not first_look else set()
            for entry in sorted(nothing | entered):
                if entry < end:
                    if entry in states:
                        states[entry].meet(State())
                    else:
                        states[entry] = State()
                        pending.append(entry)
                        queued.add(entry)
                        fresh.append(entry)
            heapq.heapify(pending)
        while True:
            while pending:
                block = heapq.heappop(pending)
                queued.discard(block)
                state, found = states[block].copy(), Facts()
                facts[block] = found
                limit = limits[block]
                what = OTHER
                shapes = self.table_shapes(block, limit) if ops[limit - 1][0] == BR else ()
                watched, held = {}, {}
                for add, load, anchor in shapes:
                    watched.setdefault(add, set()).add(anchor)
                    watched.setdefault(load, set()).add(self.words[load] >> 5 & 31)
                what = self.walk(state, block, limit, (low_address, high_address), found, watched, held)
                if shapes:
                    self.table_branch(block, limit, shapes, held, first, leaders, order, targets, found)
                passed = []
                if what == B or what == COND:
                    target = ops[limit - 1][3]
                    if low_address <= target < high_address and not (what == B and target == low_address):
                        passed.append((target - base) // 4)
                if what not in NO_PASS and limit < end:
                    passed.append(limit)
                if what == BR:
                    passed = () if limit - 1 in loose else sorted(edges.get(limit - 1, ()))
                if alone:
                    passed = []
                for successor in passed:
                    if successor in shared:
                        incoming.setdefault(successor, {})[block] = state.copy()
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
                for block, edges in incoming.items():
                    if 2 <= len(edges) <= PATH_LIMIT:
                        for state in edges.values():
                            found = Facts()
                            self.walk(state.copy(), block, limits[block], (low_address, high_address), found)
                            facts[block].paths.extend(found.calls)
                return [facts[block] for block in order]
            if first_look:
                closed.update(fresh)
            block = order[unreached]
            states[block] = State()
            pending, queued, fresh = [block], {block}, [block]

    def facts(self):
        """(uses as a set, {function: roles}, {(cell, reference): calls}, {metadata: calls that
        allocate with it}) of the whole code."""
        self.results = [self.run(number) for number in range(len(self.starts))]
        return self.gathered()

    def assuming(self):
        """§7.1: (this flow with the assumption, its facts), where only the functions are read again that ask for
        a call to which it matters; None when that changes no fact. This flow stays as it is."""
        other = copy.copy(self)
        other.keeps, other.losses, other.differing = True, {}, set()
        other.known_tables, other.bounded_by, other.lost = set(self.known_tables), dict(self.bounded_by), set(self.lost)
        other.initializations, other.layouts, other.imported, other.tables = {}, {}, set(), {}
        other.literals, other.stubbed, other.results = set(), set(), list(self.results)
        for number in sorted(self.differing):
            other.results[number] = other.run(number)
        if all(plain(self.results[number]) == plain(other.results[number]) for number in self.differing):
            return None
        return other, other.gathered()

    def gathered(self):
        uses, roles, sites, paths = set(), {}, {}, {}
        initializations, results = [], self.results
        # A table that a later function reads can end one of an earlier one: read those again.
        while True:
            stale = [number for number, bounds in self.bounded_by.items()
                     if any(self.table_after(table) != after for table, after in bounds.items())]
            if not stale:
                break
            for number in stale:
                results[number] = self.run(number)
        for number, start in enumerate(self.starts):
            address = self.base + 4 * start
            for found in results[number]:
                uses.update(found.uses)
                initializations.extend(found.initializations)
                for value, place, _ in found.layouts:
                    self.layouts.setdefault(value, set()).add(place)
                self.imported.update(found.imported)
                self.literals.update(found.literals)
                self.stubbed.update(found.stubbed)
                for table, *branch in found.tables:
                    self.tables.setdefault(table, set()).add((*branch, number))
                if found.roles:
                    roles.setdefault(address, set()).update(found.roles)
                for place, target, held in found.calls:
                    sites.setdefault(target, set()).add((address, place, held))
                for place, target, held in found.paths:
                    paths.setdefault(target, set()).add((address, place, held))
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
            for _, place, held in [*sites.get(function, ()), *paths.get(function, ())]:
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


WITNESS_TABLE_GETTER = 'swift_getWitnessTable'


def signed_value(state, word: int) -> bool:
    """§5.9: `PACIA` to `PACDB` with a register, and their forms with zero, keep the address that is signed.
    The value becomes ('P', address, key, discriminator or None)."""
    if not (word & 0xFFFFF000 == 0xDAC10000 or word & 0xFFFFF3E0 == 0xDAC123E0):
        return False
    register = word & 31
    held = state.regs.get(register)
    if held is None or held[0] not in ('a', 'g'):
        return False
    modifier = word >> 5 & 31
    if word & 0x2000:
        discriminator = 0
    else:
        known = state.regs.get(modifier)
        discriminator = known[1] if modifier != 31 and known and known[0] == 'c' else None
    state.regs[register] = ('P', held[1], KEYS[word >> 10 & 3], discriminator)
    return True


def address_of(value):
    """The address that a value of the walk of §5.9 is, signed or not; None for every other value, such as the
    word that was read at an address."""
    return value[1] if value is not None and value[0] in ('a', 'g', 'P') else None


def helper_summary(flow, start, caller, getter_conformances, bound_of, conditions_of, cache_zero, work):
    """§5.9: what the local helper at `start` returns, when every way to a return gives either the content of
    one word C that is not zero, or the result of `swift_getWitnessTable` which it stored to C. `caller` holds
    the values of x0 to x8 and x20 at the call. (reason or None, keys of the row)."""
    number = flow.function[start]
    first, end = flow.starts[number], flow.ends[number]
    entry = State({**dict(enumerate(ENTRY)), 8: ('e', 8), 20: ('e', 20), 31: ('s', 0)})
    # (word index, state, whether C was found zero, what the getter was given, whether its result is in C,
    # the calls made before the getter, each described)
    pending, steps = [(first, entry, None, None, False, ())], 0
    caches, getters = set(), []

    def passed(value):
        """A value of the helper in terms of the instantiator's."""
        if value is not None and value[0] == 'e':
            return caller.get(value[1])
        return value

    def as_given(value):
        """A value that the getter is given. What an earlier helper returned says nothing here."""
        return None if value is not None and value[0] == 'k' else value

    def stated(value):
        """A value as a description states it, or None when it is not proven."""
        value = passed(value)
        if value is None:
            return None
        if value[0] == 'c':
            return value[1]
        if address_of(value) is not None:
            return hexadecimal(address_of(value))
        if value[0] == 'R':
            return ('resultOf', dict(value[1])['call'])
        if value[0] == 'e' and value[1] < 3:
            return 'entry(x%d)' % value[1]
        return None

    def loaded_from(base, offset):
        value = passed(base)
        # A signed address is not one that a load can go through.
        at = value[1] if value is not None and value[0] == 'p' else address_of(value)
        return None if at is None or value[0] == 'P' else (at + offset) & MASK

    while pending:
        index, state, tested, given, stored, calls = pending.pop()
        while True:
            steps += 1
            if steps > HELPER_STEPS:
                return 'helperTooLong', None
            if not first <= index < end:
                return 'helperLeaves', None
            work(8)
            op = flow.ops[index]
            what, effect, place = op[0], op[1], flow.base + 4 * index
            word, regs = flow.words[index], state.regs
            rt, rn = word & 31, word >> 5 & 31
            index += 1
            if what == RET:
                value = regs.get(0)
                if not (value == ('H', 'cached') and tested is False or value == ('W',) and stored):
                    return 'helperResult', None
                break
            if what == TRAP:
                break
            if what in (DATA, REFUSED):
                return 'helperUnreadWord', None
            if what == BR:
                return 'helperIndirectBranch', None
            if what == B:
                index = (op[3] - flow.base) // 4
                if not first < index < end:
                    return 'helperLeaves', None
            elif what == COND:
                target = (op[3] - flow.base) // 4
                # Only `CBZ` and `CBNZ` of the word that was loaded from C.
                if word & 0xFE000000 != 0xB4000000 or regs.get(rt) != ('H', 'cached') or tested is not None:
                    return 'helperBranch', None
                if not first < target < end:
                    return 'helperLeaves', None
                nonzero = target if word >> 24 & 1 else index
                zero = index if word >> 24 & 1 else target
                empty = state.copy()
                del empty.regs[rt]
                pending.append((zero, empty, True, given, stored, calls))
                index, tested = nonzero, False
            elif what in (BL, BLR):
                # A function that gets the table is a reason: no call of the helper may receive it.
                handed = any(passed(regs.get(r)) == ('T',) for r in GIVEN)
                if what == BL and flow.symbol_of(op[3]) == WITNESS_TABLE_GETTER:
                    if tested is not True or given is not None:
                        return 'helperNoTest' if tested is None else 'helperGetterPlace', None
                    if calls and (regs.get(1) or ('',))[0] != 'R':
                        return 'helperMetadata', None
                    array, stack = as_given(regs.get(2)), []
                    if handed or (array is not None and array[0] == 's' and any(
                            d >= array[1] and passed(value) == ('T',) for d, value in state.slots.items())):
                        return 'helperTablePassed', None
                    if array is not None and array[0] == 's':
                        # As many words as the descriptor states conditions, as far as the frame holds them.
                        known = address_of(passed(regs.get(0)))
                        if known in getter_conformances:
                            for i in range(conditions_of(known)):
                                stack.append(stated(state.slots.get(array[1] + 8 * i)))
                    given = (as_given(passed(regs.get(0))), as_given(regs.get(1)), array, place, calls, tuple(stack))
                    result = ('W',)
                else:
                    if what == BL:
                        target = ('a', op[3])
                    else:
                        target = passed(regs.get(effect.rn))
                    at = address_of(target)
                    symbol = flow.symbol_of(at) if at is not None else None
                    if at is None or not (symbol or at in flow.function):
                        return 'helperIndirectCall' if what == BLR else 'helperOtherCall', None
                    if tested is not True or given is not None:
                        return 'helperNoTest' if tested is None else 'helperOtherCall', None
                    if handed:
                        return 'helperTablePassed', None
                    # No call gets an address of the frame: nothing may write the array before it is filled,
                    # and no call is known to fill it.
                    if any((regs.get(r) or ('',))[0] == 's' for r in range(8)):
                        return 'helperFrameGiven', None
                    call = [('call', hexadecimal(place)),
                            ('symbol', symbol) if symbol else ('address', hexadecimal(at))]
                    proven = tuple((name, value) for name, value in
                                   (('x%d' % r, stated(regs.get(r))) for r in range(4)) if value is not None)
                    call.append(('arguments', proven))
                    calls += (tuple(call),)
                    result = ('R', tuple(call))
                for register in [r for r in regs if r <= 18 or r == 30]:
                    del regs[register]
                state.forget_above()
                regs[0] = result
            elif word & 0xFFFFFC00 in (0xC8DFFC00, 0xC89FFC00) or (
                    word & 0xFFC00000 in (0xF9400000, 0xF9000000) and (regs.get(rn) or ('',))[0] != 's'):
                load = word & 0x00400000 != 0
                offset = (word >> 10 & 0xFFF) * 8 if word & 0x01000000 else 0
                address = loaded_from(regs.get(rn), offset)
                if address is None:
                    return 'helperCacheAddress', None
                caches.add(address)
                if len(caches) > 1:
                    return 'helperCacheDiffers', None
                if load:
                    if tested is not None:
                        return 'helperLoad', None
                    regs[rt] = ('H', 'cached')
                else:
                    if regs.get(rt) != ('W',):
                        return 'helperStore', None
                    stored = True
            elif what == MEMORY and (effect.rn is None or (regs.get(effect.rn) or ('',))[0] != 's'):
                return 'helperStore' if effect.kind != 'load' else 'helperLoad', None
            elif word & 0xFFFFFFE0 == 0xAA1F03E0:
                regs[rt] = ('c', 0)
            elif not signed_value(state, word):
                flow.step(state, op, place, Facts())
        if given is not None:
            getters.append(given)
    if not getters or not caches:
        return 'helperNoGetter', None
    # Compared and not hashed: a value can be what an earlier helper returned, which holds lists.
    if any(other != getters[0] for other in getters):
        return 'helperGetterDiffers', None
    conformance, metadata, arguments, getter, calls, stack = getters[0]
    cache = caches.pop()
    keys = [('form', 'cachedWitnessTable'), ('helper', hexadecimal(start)), ('cache', hexadecimal(cache))]
    zero = cache_zero(cache)
    if zero is None:
        return 'helperCacheAddress', None
    keys += [('cacheZero', zero), ('getter', hexadecimal(getter))]
    if address_of(conformance) in getter_conformances:
        at = address_of(conformance)
        keys += [('conformance', hexadecimal(at)), ('conditions', conditions_of(at))]
    elif conformance is not None and conformance[0] == 'b' and not conformance[2]:
        symbol = bound_of(conformance[1])
        if symbol and symbol.endswith('Mc'):
            keys.append(('conformanceSymbol', symbol))
    def spelled_out(value):
        if isinstance(value, tuple) and value[0] == 'resultOf':
            return {'resultOf': value[1]}
        return value

    def described(call):
        found = dict(call)
        found['arguments'] = {name: spelled_out(value) for name, value in found['arguments']}
        return found

    if len(calls) > 1:
        keys.append(('calls', [described(call) for call in calls]))
    if metadata is not None and metadata[0] == 'R':
        found = {'from': 'accessor', **described(metadata[1])}
        request = found['arguments'].get('x0')
        if isinstance(request, int):
            found['request'] = request
        keys.append(('metadata', found))
    elif passed(metadata) == ENTRY[1]:
        keys.append(('metadata', {'from': 'entry(x1)'}))
    else:
        return 'helperMetadata', None
    after_call = metadata[0] == 'R'
    given_arguments = passed(arguments)
    if given_arguments == ('c', 0):
        keys.append(('arguments', 'none'))
    elif given_arguments == ENTRY[2]:
        keys.append(('arguments', 'entry(x2)'))
    elif stack:
        keys.append(('arguments', 'stackArray'))
        keys.append(('argumentWords', [spelled_out(value) for value in stack]))
    else:
        keys.append(('argumentsReason', 'leftByCall' if arguments is None and after_call else 'notStated'))
    return None, tuple(keys)


def filled_words(flow, start, words: int, conformances, bound_of, work=lambda amount: None,
                 conditions_of=lambda address: 0, cache_zero=lambda address: None):
    """§5.9: (reason or None, rows) of what the instantiator at `start` stores in the words 1 to `words` - 1
    of the table that it receives in x0. Every store goes to the frame or to such a word, and the only call is
    `swift_getWitnessTable`; else the reason, and no rows. A row says nothing that one way to a return does
    not say like every other."""
    number = flow.function.get(start)
    if number is None:
        return 'notAFunction', []
    first, end = flow.starts[number], flow.ends[number]
    table, metadata = ENTRY[0], ENTRY[1]
    # States are kept where a block starts only; inside a block one state runs on.
    leaders, looped = {first}, False
    for i in range(first, end):
        what = flow.ops[i][0]
        if what in (B, COND):
            target = (flow.ops[i][3] - flow.base) // 4
            leaders.add(target)
            looped = looped or target <= i
            if what == COND:
                leaders.add(i + 1)
    incoming = {first: (State({**dict(enumerate(ENTRY)), 31: ('s', 0)}), {})}
    pending, queued, returned = [first], {first}, None
    facts = Facts()

    def joined(one, other):
        """The words that two ways store: a row stands when both have it."""
        return {key: one[key] if one.get(key) == other.get(key) else {'index': key, 'reason': 'notOnEveryWay'}
                for key in one.keys() | other.keys()}

    while pending:
        index = heapq.heappop(pending)
        queued.discard(index)
        if index >= end:
            return 'leaves', []
        if looped:
            state, stored = incoming[index]
            work(len(state.slots) + len(stored))
            state = state.copy()
        else:  # every block that leads here was read
            state, stored = incoming.pop(index)
        owned = False  # `stored` is copied before its first change
        while True:
            if index >= end:
                return 'leaves', []
            work(8)
            op = flow.ops[index]
            what, effect, place = op[0], op[1], flow.base + 4 * index
            regs = state.regs
            successors = None
            if what == RET:
                if returned is not None:
                    work(len(returned) + len(stored))
                returned = stored if returned is None else joined(returned, stored)
                successors = []
                break
            if what == TRAP:
                successors = []
                break
            if what in (DATA, REFUSED):
                return 'unreadWord', []
            if what in (BR, BLR):
                return 'indirectBranch', []
            if what in (B, COND):
                target = (op[3] - flow.base) // 4
                if not first < target < end:
                    return 'leaves', []
                successors = [target] if what == B else [index + 1, target]
            elif what == BL and flow.symbol_of(op[3]) != WITNESS_TABLE_GETTER:
                if op[3] not in flow.function:
                    return 'otherCall', []
                given = [regs.get(r) for r in range(8)]
                if any(v is not None and v[0] == 's' and any(
                        d >= v[1] and value == table for d, value in state.slots.items()) for v in given):
                    return 'otherCall', []  # the callee gets the table
                # A register may still hold the table. The summary refuses a helper that hands it on.
                caller = {r: ('T',) if regs[r] == table else regs[r] for r in GIVEN if r in regs}
                why, keys = helper_summary(flow, op[3], caller, conformances, bound_of, conditions_of, cache_zero, work)
                if why:
                    return why, []
                for register in [r for r in regs if r <= 18 or r == 30]:
                    del regs[register]
                state.forget_above()
                regs[0] = ('k', keys + (('call', hexadecimal(place)),))
            elif what == BL:
                array = regs.get(2)
                if table in (regs.get(0), regs.get(1), array) or (array is not None and array[0] == 's' and any(
                        d >= array[1] and value == table for d, value in state.slots.items())):
                    return 'tableLeaves', []
                conformance, found = regs.get(0), []
                if address_of(conformance) in conformances:
                    found.append(('conformance', hexadecimal(address_of(conformance))))
                elif conformance is not None and conformance[0] == 'b' and not conformance[2]:
                    symbol = bound_of(conformance[1])
                    if symbol and symbol.endswith('Mc'):
                        found.append(('conformanceSymbol', symbol))
                if found:
                    found += [('form', 'witnessTable'), ('call', hexadecimal(place))]
                    if regs.get(1) == metadata:
                        found.append(('metadata', 'entry(x1)'))
                for register in [r for r in regs if r <= 18 or r == 30]:
                    del regs[register]
                state.forget_above()
                if found:
                    regs[0] = ('k', tuple(found))
            elif what == MEMORY and effect.kind != 'load' and (regs.get(effect.rn) or ('',))[0] != 's':
                # A sum with an entry value is not kept, so the table is reached from `entry(x0)` alone.
                if (regs.get(effect.rn) != table or effect.kind != 'store' or effect.vector or effect.width != 8
                        or len(effect.registers) != 1 or effect.step != 0 or effect.offset is None):
                    return 'unknownStore', []
                offset = effect.offset
                if offset % 8 or not 8 <= offset < 8 * words:
                    return 'outsidePattern', []
                value = regs.get(effect.registers[0])
                if value == table:
                    return 'tableLeaves', []
                row = {'index': offset // 8, 'from': hexadecimal(place)}
                if value is not None and value[0] == 'k':
                    row.update(value[1])
                else:
                    row['reason'] = 'storedValue'
                if not owned:
                    work(len(stored))
                    stored, owned = dict(stored), True
                stored[offset // 8] = row
            elif not signed_value(state, flow.words[index]):
                flow.step(state, op, place, facts)
            if successors is not None:
                break
            index += 1
            if index in leaders:
                successors = [index]
                break
        for n, successor in enumerate(successors):
            passing = state
            if n + 1 < len(successors):
                work(len(state.slots) + len(stored))
                passing = state.copy()
            held = incoming.get(successor)
            if held is None:
                incoming[successor] = (passing, stored)
            else:
                work(len(held[0].slots) + len(held[1]))
                merged = held[1] if held[1] is stored else joined(held[1], stored)
                changed = held[0].meet(passing)
                if not changed and merged == held[1]:
                    continue
                incoming[successor] = (held[0], merged)
            if successor not in queued:
                heapq.heappush(pending, successor)
                queued.add(successor)
    if returned is None:
        return 'noReturn', []
    return None, [returned[key] for key in sorted(returned)]


class Place:
    def __init__(self, segment, name, address, size, writable):
        self.segment, self.name, self.address, self.end = segment, name, address, address + size
        self.text = '%s,%s' % (spelled(segment), spelled(name))
        self.writable = writable


class Reader:
    def __init__(self, data: bytes):
        # M reads first: an image that it refuses is refused here with the same code.
        self.m = M.Reader(data, pointers=2)
        self.data = data
        self.metadata = self.m.document()
        self.image, self.fixups = self.m.image, self.m.fixups
        self.commands()
        self.uses: dict[int, set] = {}
        self.queue: list[int] = []
        self.walked: dict = {}  # (instantiator, words): what its walk found (§5.9)
        self.candidates: dict = {}  # (address, kind): entry
        self.tried_environments: set[int] = set()  # tried as one
        self.tries: list = []  # (control byte, target, name) of the symbolic references to try
        self.shape_forms: dict = {}  # target: the control bytes of shapes that lead to it
        self.linked = 0  # the rows of conformance descriptors and arrays: those of overlapping ones count each time
        self.misfits: set = set()  # (address, kind) of a shape or reference that does not fit
        self.pointer_slots = None  # every address with a fixup, ascending, once asked for
        self.bound: dict = {}  # slot: the symbol it resolves to, or None
        self.initializations: dict = {}  # object: (calls, references)
        self.layouts: dict = {}  # address: the calls that take a layout there
        self.tables: dict = {}  # address: the table branches that use it
        self.unbounded: set = set()  # tables whose end nothing states or confirms
        self.function_starts: dict = {}  # address of the start of each function: its number
        self.function_ends: list = []  # (word index of the start, of the end) of each
        self.asynchronous: set = set()  # where an async function pointer is tried
        self.function_map = None  # §5.13: what the document says when F refuses
        self.ops: list = []  # the decoded words of the code
        self.branched = None  # where a direct branch or call of the code leads, ascending
        self.stated: dict = {}  # address used as a literal: (count or None, ASCII or None) of each use
        self.tried_literals: set = set()  # where a stringLiteral is tried
        self.listings = None  # §5.16, once asked for
        self.method_bytes = None
        self.selectors_read = {}

    # §2 Places, and what §3 needs of the load commands.
    def commands(self):
        data, image = self.image.data, self.image
        self.linkedit: dict = {}
        self.ordered: list[Place] = []
        self.place_starts: list[int] = []
        self.sections: list[tuple[int, int]] = []
        self.stubs: list[tuple[int, int, int]] = []
        self.code = self.names = self.captures = None
        self.strings = None  # (start, end, writable) of the strings
        self.method_names = None  # (start, end) of the selectors
        self.selector_stubs = None  # (start, end) of __objc_stubs
        self.reference_sections: list[Place] = []  # in load-command order, before §2 drops any
        self.lists: list[tuple[str, int, int]] = []  # (class or protocol, start, end) of each list
        position, segments = 32, iter(image.segments)
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<2I', data, position)
            if command == M.LC_SEGMENT_64:
                self.segment(next(segments), position, size)
            elif command in (LC_FUNCTION_STARTS, LC_DATA_IN_CODE):
                self.linkedit.setdefault(command, (position, size))
            position += size
        self.reference_places()

    def reference_places(self):
        """§2: the reference places, after the data places."""
        self.references_at: list[Place] = []  # ascending
        for found in self.reference_sections:
            if (not any(place.address < found.end and found.address < place.end
                        for place in (*self.ordered, *self.references_at))):
                insort(self.references_at, found, key=lambda place: place.address)

    def reference_place(self, address: int, size: int = 1):
        index = bisect_right(self.references_at, address, key=lambda place: place.address) - 1
        if index >= 0 and address + size <= self.references_at[index].end:
            return self.references_at[index]
        return None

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
                    self.code, self.code_writable = (address, length), writable
                if flags & 0xFF == SYMBOL_STUBS:
                    self.stubs.append((address, length, stride))
            if text and name == b'__cstring' and not hasattr(self, 'seen_strings'):
                self.seen_strings = True
                if flags & 0xFF == CSTRING_LITERALS and length and self.image.mapped(address, length):
                    self.strings = (address, address + length, writable)
            if text and name == b'__objc_methname' and not hasattr(self, 'seen_method_names'):
                self.seen_method_names = True
                if flags & 0xFF == CSTRING_LITERALS and length and self.image.mapped(address, length):
                    self.method_names = (address, address + length)
            if text and name == b'__objc_stubs' and not hasattr(self, 'seen_selector_stubs'):
                self.seen_selector_stubs = True
                if length and self.image.mapped(address, length):
                    self.selector_stubs = (address, address + length)
            if not text and length and inside and address + length <= MASK:
                if name in REFERENCE_SECTIONS:
                    self.reference_sections.append(Place(segment.name, name, address, length, writable))
                if name in LIST_SECTIONS:
                    self.lists.append((LIST_SECTIONS[name], address, address + length))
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

    def every_slot(self) -> list:
        """Every address with a fixup, ascending."""
        if self.pointer_slots is None:
            self.pointer_slots = sorted(self.fixups.all())
        return self.pointer_slots

    def zero(self, address: int) -> bool:
        """§2: eight bytes are zero, and the loader writes to none of them."""
        slots = self.every_slot()
        if bisect_right(slots, address + 7) > bisect_right(slots, address - 8):
            return False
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
        if words[0] == 0xD503201F and len(words) == 3 and words[1] & 0xFF00001F == 0x58000010 \
                and words[2] == 0xD61F0200:
            distance = words[1] >> 5 & 0x7FFFF
            return (address + 4 + 4 * (distance - (distance >> 18 << 19))) & MASK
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
        """§5: every pointer slot that the image states."""
        for slot in self.every_slot():
            try:
                kind, target = self.fixups.resolve(slot)
            except Declined as error:
                if error.reason == 'taggedPointer':  # a rebase without authentication
                    self.literal_slot(slot)
                continue
            if kind == 'local':
                self.reach(target, 'pointer', slot)
            elif target == STATIC_ARRAY:  # §5.10: whether or not anything reaches it
                self.complete_array(slot)

    # §5.15
    def in_strings(self, address: int) -> bool:
        return bool(self.strings) and self.strings[0] <= address < self.strings[1]

    def literal_slot(self, slot: int):
        """Reaches the text of a literal slot; `slot` is a rebase that has a high byte."""
        place = self.place(slot - 8, 16)  # the count word stands in the place of the slot
        if slot % 8 or place is None or place.segment == b'__TEXT' or not self.image.mapped(slot - 8, 16):
            return
        slots = self.every_slot()
        index = bisect_right(slots, slot - 16)
        if index < len(slots) and slots[index] < slot:  # a slot holds a part of the count word
            return
        value = int.from_bytes(self.image.read(slot, 8), 'little')
        if self.fixups.table is None:  # opcodes: the word is what the loader leaves
            high, target = value >> 56, value & ((1 << 56) - 1)
        else:
            number = self.image.segments.index(self.image.segment_of(slot, 8))
            form = struct.unpack_from('<H', self.fixups.blob, self.fixups.table[number] + 6)[0]
            width = 43 if form == 12 else 36
            high, target = value >> width & 0xFF, value & ((1 << width) - 1)
            if form != 2:
                target += self.image.base
        word = int.from_bytes(self.image.read(slot - 8, 8), 'little')
        address = target + 32
        if high != LARGE_HIGH or not self.in_strings(address) or word >> 48 not in COUNT_FORMS:
            return
        self.reach(address, 'literalSlot', slot)
        self.stated.setdefault(address, []).append((word & ((1 << 48) - 1), COUNT_FORMS[word >> 48]))

    def string_literals(self):
        """Tries a stringLiteral at each address in the strings that has one of its uses."""
        if not self.strings:
            return
        start, end, _ = self.strings
        held = self.image.read(start, end - start)
        for address in sorted(self.stated):
            if not self.in_strings(address):
                continue
            self.tried_literals.add(address)
            at = address - start
            if at and held[at - 1]:
                continue
            stop = held.find(0, at)
            if stop < 0:
                continue
            size = stop - at
            uses = [(by, source) for by, source, _ in self.uses[address] if by in LITERAL_USES]
            if size < (16 if any(by in LARGE_USES for by, _ in uses) else 1):
                continue
            try:
                text = held[at:stop].decode('utf-8')
            except UnicodeDecodeError:
                continue
            ascii = text.isascii()
            if any(count not in (None, size) or said not in (None, ascii) for count, said in self.stated[address]):
                continue
            record, _ = self.candidate(address, 'stringLiteral', start + stop + 1, size=size,
                                       **({'ascii': True} if ascii else {}))
            record['provenBy'].update(source for _, source in uses)

    # §5.16
    def authenticated(self, slot: int) -> bool:
        """Whether a pointer slot that M resolves is one with authentication."""
        if self.fixups.table is None:  # opcodes state none
            return False
        number = self.image.segments.index(self.image.segment_of(slot, 8))
        form = struct.unpack_from('<H', self.fixups.blob, self.fixups.table[number] + 6)[0]
        return form == 12 and bool(int.from_bytes(self.image.read(slot, 8), 'little') >> 63)

    def selector_stub(self, target: int):
        """The address that the `LDR X1` of the selector stub at `target` loads from, or None."""
        if not self.selector_stubs or not self.selector_stubs[0] <= target < self.selector_stubs[1]:
            return None
        start, end = self.selector_stubs
        for size in (32, 12):
            if (target - start) % size or target + size > end:
                continue
            words = struct.unpack('<%dI' % (size // 4), self.image.read(target, size))

            def adrp(index, register):
                if words[index] & 0x9F00001F != 0x90000000 | register:
                    return None
                return A.decode_effect(words[index], target + 4 * index).value

            def ldr(index, page, register, base):
                if page is None or words[index] & 0xFFC003FF != 0xF9400000 | base << 5 | register:
                    return None
                return (page + 8 * (words[index] >> 10 & 0xFFF)) & MASK

            selector = ldr(1, adrp(0, 1), 1, 1)
            if selector is None:
                continue
            if size == 12:
                if words[2] & 0xFC000000 == 0x14000000:
                    distance = words[2] & 0x3FFFFFF
                    branch = (target + 8 + 4 * (distance - (distance >> 25 << 26))) & MASK
                    if self.stub_symbol(branch) == 'objc_msgSend':
                        return selector
                continue
            slot = None
            if words[4] == BR_X16 and words[5:] == (BRK_1,) * 3:
                slot = ldr(3, adrp(2, 16), 16, 16)
            elif words[4:] == (LDR_X16_X17, BRAA_X16_X17, BRK_1, BRK_1):
                page = adrp(2, 17)
                if page is not None and words[3] & 0xFFC003FF == 0x91000000 | 17 << 5 | 17:
                    slot = (page + (words[3] >> 10 & 0xFFF)) & MASK
            if slot is not None and self.bound_symbol(slot) == 'objc_msgSend':
                return selector
        return None

    def listed(self, kind: str) -> dict:
        """The classes or protocols that a list names: address, then the lowest slot of a list that does."""
        if self.listings is None:
            self.listings = {'class': {}, 'protocol': {}}
            slots = self.every_slot()
            for listed, start, end in self.lists:
                for slot in slots[bisect_left(slots, start):bisect_right(slots, end - 8)]:
                    if (slot - start) % 8:
                        continue
                    try:
                        form, target = self.fixups.resolve(slot)
                    except Declined:
                        continue
                    if form == 'local':
                        held = self.listings[listed]
                        held[target] = min(slot, held.get(target, slot))
            metaclasses = self.listings['metaclass'] = {}
            for address, slot in self.listings['class'].items():
                try:
                    form, target = self.fixups.resolve(address)
                except Declined:
                    continue
                if form == 'local':
                    metaclasses[target] = min(slot, metaclasses.get(target, slot))
        return self.listings[kind]

    def selector(self, address: int):
        """(the text, the address after its zero byte) of the selector at an address, or None."""
        # Many slots can lead to one long name, so each is read once.
        if address not in self.selectors_read:
            self.selectors_read[address] = self.selector_at(address)
        return self.selectors_read[address]

    def selector_at(self, address: int):
        if not self.method_names or not self.method_names[0] <= address < self.method_names[1]:
            return None
        start, end = self.method_names
        if self.method_bytes is None:
            self.method_bytes = self.image.read(start, end - start)
        held, at = self.method_bytes, address - start
        stop = held.find(0, at)
        if (at and held[at - 1]) or stop <= at:
            return None
        try:
            return held[at:stop].decode('utf-8'), start + stop + 1
        except UnicodeDecodeError:
            return None

    def objc_reference(self, address: int, place):
        """§5.16: the record of the one pointer slot at a reached address in a reference place."""
        if address % 8 or address + 8 > place.end:
            return
        slots = self.every_slot()
        index = bisect_right(slots, address - 8)
        if index >= len(slots) or slots[index] != address or index + 1 < len(slots) and slots[index + 1] < address + 8:
            return
        try:
            form, target = self.fixups.resolve(address)
        except Declined:
            return
        if self.authenticated(address):
            return
        listed_by, more = None, {}
        if place.name == b'__objc_selrefs':
            found = self.selector(target) if form == 'local' else None
            if found is None:
                return
            kind, role, more = 'selectorReference', 'selector', {'selector': found[0]}
        elif place.name == b'__objc_protorefs':
            listed_by = self.listed('protocol').get(target) if form == 'local' else None
            if listed_by is None:
                return
            kind, role = 'protocolReference', 'protocol'
        else:
            if form == 'local':
                if place.name == b'__got':
                    return
                meta = self.listed('metaclass').get(target)
                if place.name == b'__objc_superrefs' and meta is not None:
                    listed_by, role = meta, 'metaclass'
                else:
                    listed_by, role = self.listed('class').get(target), 'class'
                    if listed_by is None:
                        return
            else:
                prefixes = (CLASS_SYMBOL, METACLASS_SYMBOL) if place.name == b'__objc_superrefs' else (CLASS_SYMBOL,)
                if not any(target.startswith(prefix) and len(target) > len(prefix) for prefix in prefixes):
                    return
                role = 'metaclass' if target.startswith(METACLASS_SYMBOL) else 'class'
            kind = 'classReference'
        record, new = self.candidate(address, kind, address + 8, **more)
        if not new:
            return
        if listed_by is not None:
            record['provenBy'].add(listed_by)
        found = {'symbol': target} if form != 'local' else {'address': hexadecimal(target), 'targetKind': 'data'}
        record['references'].append(self.pointer_row(address, 0, role, found))
        self.follow(record)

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

    def link(self, rows: int):
        """Counts reference rows that are held until the overlaps are known, of records that are dropped, too."""
        self.linked += rows
        if self.linked > M.ITEM_LIMIT:
            raise Refusal('workLimit')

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
        kind, first, rest = struct.unpack('<Q2I', self.image.read(address + 16, 16))
        if not self.zero(address + 8) or kind != 0x400 or rest or 0 < first < 16:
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
        self.link(len(rows))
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
            if image.u32(at):
                self.filled(more['instantiation'], int(row['address'], 16))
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

    def filled(self, instantiation: dict, start: int):
        """`filled` or `filledReason` of an instantiation with an instantiator."""
        # Descriptors can share an instantiator: one walk for each instantiator and number of words.
        key = (start, instantiation['words'])
        if key not in self.walked:
            known = {int(found['address'], 16) for found in self.metadata['conformances']}
            self.walked[key] = filled_words(
                self.flow, start, instantiation['words'], known, self.bound_symbol, self.m.work,
                lambda address: self.image.u32(address + 12) >> 8 & 0xFF, self.zero_word)
        reason, rows = self.walked[key]
        if reason:
            instantiation['filledReason'] = reason
        elif rows:
            instantiation['filled'] = rows

    def zero_word(self, address: int):
        """Whether the file holds zero in the writable 8 bytes at `address`; None when they are none."""
        if not self.writable_record(address, 8):
            return None
        return not int.from_bytes(self.image.read(address, 8), 'little')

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
        if not self.writable_record(start, 24) or not all(self.zero(start + at) for at in (0, 8, 16)):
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
            slots = self.every_slot()
            slots = slots[bisect_left(slots, address + 32):bisect_left(slots, end)]
            self.link(len(slots))
            for slot in slots:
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

    # §5.12 Jump tables, once no more addresses are reached
    def jump_tables(self):
        reached = sorted(self.uses)
        self.tried: list = []  # (address, end, targets, the record's fields)
        for address in sorted(self.tables):
            self.jump_table(address, reached)
        ranges: list = []  # the tables in the code, those that overlap joined
        for address, end, _, _ in self.tried:
            if self.place(address) is None:
                if ranges and address < ranges[-1][1]:
                    ranges[-1][1] = max(ranges[-1][1], end)
                else:
                    ranges.append([address, end])
        entered, leading = set(), set()
        for address, _, targets, _ in self.tried:
            for target in targets:
                index = bisect_right(ranges, [target, MASK]) - 1
                if index >= 0 and target < ranges[index][1]:
                    entered.add(index)
                    leading.add(address)
        for address, end, targets, (branches, width, more) in self.tried:
            index = bisect_right(ranges, [address, MASK]) - 1
            within = self.place(address) is None and index in entered
            if not within and address not in leading:
                self.table_record(address, end, targets, branches, width, more)

    def end_confirmed(self, place, address: int, size: int, width: int, reached) -> bool:
        """§5.12: the last entry is not 0, and less than 16 bytes, all 0, lie between the
        end and what is reached next."""
        end = address + size
        if not any(self.image.read(end - width, width)):
            return False
        index = bisect_left(reached, end)
        following = min(reached[index], place.end) if index < len(reached) else place.end
        gap = following - end
        return gap < 16 and (not gap or self.image.mapped(end, gap) and not any(self.image.read(end, gap)))

    def jump_table(self, address: int, reached):
        """A table in a data place; one in the code is `code_table`."""
        branches = self.tables[address]
        place = self.place(address)
        if place is None:
            if self.code and self.code[0] <= address < self.code[0] + self.code[1]:
                self.code_table(address, branches, reached)
            # A string that is also a literal gets the reason of §6.1; no table stands in the strings.
            elif ((address in self.stated and self.in_strings(address) or self.reference_place(address) is not None)
                    and any(branch[1] is None for branch in branches)):
                self.unbounded.add(address)
            return
        if any(branch[1] is None for branch in branches):
            self.unbounded.add(address)
            return
        clamped = any(branch[2] for branch in branches)
        forms = {(branch[1], *branch[3:]) for branch in branches}
        # Uses that disagree and a table outside __TEXT: no end is looked at.
        if len(forms) != 1 or place.segment != b'__TEXT':
            return
        count, width, signed, shift, anchor, function = next(iter(forms))
        size = count * width
        # The extent is looked at first: it decides the reason, whatever else fails.
        if (self.reached_inside(reached, address, address + size)
                or not clamped and not (count and address + size <= place.end
                                        and self.image.mapped(address + size - width, width)
                                        and self.end_confirmed(place, address, size, width, reached))):
            self.unbounded.add(address)
            return
        place = self.place(address, size)
        if place is None or place.segment != b'__TEXT':
            return
        more = {'clamped': True} if clamped else {}
        self.try_table(address, count, width, signed, shift, anchor, function, branches, more)

    def code_table(self, address: int, branches, reached):
        """§5.12: a table in the code. Its end is the next function start, when it is a
        start itself, and otherwise what a clamp says, inside the function that uses it."""
        forms = {branch[3:] for branch in branches}
        if len(forms) != 1 or address in self.lost_tables:
            return
        width, signed, shift, anchor, function = next(iter(forms))
        start = self.code[0]
        clamps = {branch[1] for branch in branches if branch[2]}
        more = {'clamped': True} if clamps else {}
        number = self.function_starts.get(address)
        if number is not None and number != function:
            count = (start + 4 * self.function_ends[number][1] - address) // 4
            if width != 4 or clamps - {count} or any(branch[1] is not None and branch[1] < count for branch in branches):
                return
            # Without a clamp, a last entry that is 0 may be what fills the space up to the next start.
            if not clamps and count and self.image.mapped(address, 4 * count) \
                    and not any(self.image.read(address + 4 * count - 4, 4)):
                return
            more['bounded'] = True
        elif all(branch[2] for branch in branches) and len(clamps) == 1:
            count = next(iter(clamps))
            first, end = self.function_ends[function]
            if address < start + 4 * first or address + count * width > start + 4 * end:
                return
        else:
            return
        end = address + count * width
        if self.reached_inside(reached, address, end) or self.branches_into(address, end):
            return
        self.try_table(address, count, width, signed, shift, anchor, function, branches, more)

    @staticmethod
    def reached_inside(reached, address: int, end: int) -> bool:
        index = bisect_right(reached, address)
        return index < len(reached) and reached[index] < end

    def try_table(self, address, count, width, signed, shift, anchor, function, branches, more):
        """Keeps the table when the number of entries, its place and every entry fit."""
        size = count * width
        if not 1 <= count <= TABLE_ENTRIES or address % width or not self.image.mapped(address, size):
            return
        first, end = self.function_ends[function]
        table = self.image.read(address, size)
        targets = []
        for at in range(0, size, width):
            self.m.work(1)
            entry = int.from_bytes(table[at:at + width], 'little', signed=signed)
            target = (anchor + (entry << shift)) & MASK
            index = (target - self.code[0]) // 4
            if (target % 4 or not first <= index < end or index in self.data_words
                    or address <= target < address + size):
                return
            targets.append(target)
        self.link(count)
        if signed:
            more['signed'] = True
        more.update(count=count, stride=width, anchor=hexadecimal(anchor), shift=shift)
        self.tried.append((address, address + size, targets, (branches, width, more)))

    def table_record(self, address, end, targets, branches, width, more):
        record, _ = self.candidate(address, 'jumpTable', end, **more)
        record['provenBy'].update(branch[0] for branch in branches)
        record['references'].extend(
            dict(offset=i * width, role='case', address=hexadecimal(target), targetKind='code',
                 width=width, form='scaled') for i, target in enumerate(targets))
        self.follow(record)

    def branches_into(self, address: int, end: int) -> bool:
        """Whether a `B`, `BL` or conditional branch in a word outside the range leads into
        it or to its start."""
        if self.branched is None:
            start = self.code[0]
            self.branched = []
            for index, op in enumerate(self.ops):
                if op is None and index not in self.data_words:  # before the first function
                    op = classify(self.words[index], start + 4 * index)
                if op and op[0] in (B, COND, BL):
                    self.branched.append((op[3], start + 4 * index))
            self.branched.sort()
        for index in range(bisect_left(self.branched, (address,)), len(self.branched)):
            target, source = self.branched[index]
            if target >= end:
                return False
            if not address <= source < end:
                return True
        return False

    # §5.13 Async function pointers
    def declarations(self):
        """Reaches each async record that F gives a declaration that is `async`."""
        try:
            document = F.read_image(self.data)
        except F.Refusal as refusal:
            self.function_map = {'declined': refusal.code}
            return
        # (the list, the distance from an entry to the word or slot that leads to the record)
        held = [(entry.get(key, ()), distance)
                for table, keys in (('types', (('methods', 4), ('overrides', 8))),
                                    ('protocols', (('defaults', 4),)),
                                    ('conformances', (('witnesses', 0), ('resilientWitnesses', 4))))
                for entry in document[table] for key, distance in keys]
        for entries, distance in held:
            for entry in entries:
                if entry.get('async') and not entry.get('calleeAllocated') and 'asyncRecord' in entry:
                    address = int(entry['asyncRecord'], 16)
                    self.asynchronous.add(address)
                    self.reach(address, 'declaration', int(entry['address'], 16) + distance)

    def async_function_pointer(self, address: int):
        if not self.constant(address, 8):
            return
        function = self.image.direct(address)
        size = self.image.u32(address + 4)
        if function is None or function not in self.function_starts or size % 16 or not 16 <= size < 1 << 31:
            return
        record, _ = self.candidate(address, 'asyncFunctionPointer', address + 8, contextSize=size)
        record['provenBy'].update(source for by, source, _ in self.uses[address]
                                  if by in ('asyncFunction', 'declaration'))
        record['references'].append(dict(offset=0, role='function', address=hexadecimal(function),
                                         targetKind='code'))
        self.follow(record)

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
                place = self.reference_place(address)
                if place is not None:
                    self.objc_reference(address, place)
                continue
            if address in self.initializations:
                self.static_object(address, *self.initializations[address])
            if address in self.layouts:
                self.type_layout(address, self.layouts[address])
            if address in self.asynchronous:
                self.async_function_pointer(address)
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
        """§5.14: (the proven records by address, addresses of those dropped)."""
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

    def code_pointers(self):
        """§4.4: {pointer slot: the address in the code that it holds}."""
        found = {}
        if not self.code:
            return found
        start, end = self.code[0], self.code[0] + self.code[1]
        for slot in self.every_slot():
            try:
                _, target = self.fixups.resolve(slot)
            except Declined:
                continue
            if isinstance(target, int) and start <= target < end:
                found[slot] = target
        return found

    def read_mapped(self, address: int, width: int):
        return self.image.read(address, width) if self.image.mapped(address, width) else None

    # §6, §7 Document
    def document(self, flow=None, facts=None) -> dict:
        """The document without §7.1; with a flow and its facts, what these give."""
        declined, words, starts, data = self.functions()
        if flow is None:
            flow = Flow(self.code[0] if self.code else 0, words, starts, data, self.stub_symbol, self.bound_symbol)
            flow.strings = self.strings
            flow.pointed, flow.read = self.code_pointers(), self.read_mapped
            flow.selector_stub = self.selector_stub
            facts = flow.facts()
        self.flow = flow
        used, roles, lookups, self.allocated = facts
        self.initializations, self.layouts = flow.initializations, flow.layouts
        self.tables, self.data_words, self.ops, self.words = flow.tables, data, flow.ops, flow.words
        self.lost_tables = flow.lost
        self.function_starts, self.function_ends = flow.function, list(zip(flow.starts, flow.ends))
        if declined:
            code = {'declined': declined}
        else:
            first = flow.starts[0]
            code = {'functions': len(starts), 'words': len(words) - first,
                    'data': sum(1 for index in data if index >= first), 'refused': flow.refused,
                    'lookupFunctions': len(roles)}
        for address, by, source, register in used:
            self.reach(address, by, source, register)
            if by == 'asyncFunction':
                self.asynchronous.add(address)
        for address, by, source, register, count, ascii in flow.literals:
            self.reach(address, by, source, register)
            self.stated.setdefault(address, []).append((count, ascii))
        for slot, place in flow.stubbed:
            self.reach(slot, 'selectorStub', place, 1)
        self.declarations()
        lookups_of: dict = {}
        for (cell, reference), places in lookups.items():
            lookups_of.setdefault(cell, {})[reference] = places
        self.slots()
        captured, stopped = self.walk()
        self.metadata_names()
        self.conformances()
        self.recognize(lookups_of)
        self.jump_tables()
        self.string_literals()
        kept, dropped = self.proven()

        uses_of: dict[int, list] = {}
        elsewhere = {'code': 0, 'other': 0}
        kept_starts = sorted(kept)
        for address, held in self.uses.items():
            # kept: a table in the code, or a string literal.
            referring = self.reference_place(address)
            if (self.place(address) is None and referring is None and address not in kept
                    and address not in self.tried_literals):
                inside = self.code and self.code[0] <= address < self.code[0] + self.code[1]
                elsewhere['code' if inside else 'other'] += 1
                continue
            index = bisect_right(kept_starts, address) - 1
            start = address
            # A tried address inside another string literal keeps its own row.
            if (index >= 0 and address < kept[kept_starts[index]]['end']
                    and address not in self.tried_literals):
                start = kept_starts[index]
            # §2: in `__got` only a proven record has a row.
            if referring is not None and referring.name == b'__got' and start not in kept:
                elsewhere['other'] += 1
                continue
            uses_of.setdefault(start, []).extend((address - start, by, source, register)
                                                 for by, source, register in held)

        records, references = [], []
        counts = {'proven': {}, 'unknown': {}}
        for address in sorted(set(uses_of) | set(kept)):
            place, found = self.place(address) or self.reference_place(address), kept.get(address)
            uses = [compact({'by': by, 'from': hexadecimal(source), 'register': register,
                             'offset': offset or None}, ('register',) if register is not None else ())
                    for offset, by, source, register in
                    sorted(uses_of.get(address, ()), key=lambda u: (u[0], u[1], u[2], -1 if u[3] is None else u[3]))]
            if place:
                section, writable = place.text, place.writable
            elif self.in_strings(address):
                section, writable = '__TEXT,__cstring', self.strings[2]
            else:
                section, writable = '__TEXT,__text', self.code_writable
            entry = {'address': hexadecimal(address), 'section': section, 'uses': uses}
            if writable:
                entry['writable'] = True
            if found is None:
                looked = lookups_of.get(address)
                if address in dropped:
                    reason = 'overlap'
                elif looked and not self.cell_place(address):
                    reason = 'cellNotZero'
                elif looked and len(looked) > 1:
                    reason = 'lookupsDisagree'
                elif address in self.unbounded:
                    reason = 'tableExtent'
                elif address in self.tables:
                    reason = 'tableUse'
                elif address in self.tried_literals:
                    reason = 'literalText'
                elif looked and kept.get(next(iter(looked)), {}).get('kind') != 'typeNameReference':
                    reason = 'lookupReference'
                elif self.fixups.failure:
                    reason = 'pointersNotRead'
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
                            'instantiation', 'count', 'stride', 'element', 'size', 'extraInhabitants', 'anchor',
                            'shift', 'signed', 'clamped',
                            'bounded', 'contextSize', 'ascii', 'name', 'text', 'selector'):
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
            records.append(compact(entry, tuple(key for key in entry if key != 'traits' and (key != 'provenBy' or entry[key]))))

        unclaimed, unclaimed_bytes = [], 0
        index = 0
        # A table in the code stands in no data place.
        kept_starts = [address for address in kept_starts if self.place(address) is not None]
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
        if self.function_map is not None:  # §5.13
            document['functionMap'] = self.function_map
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
    data = bytes(data)
    reader = Reader(data)
    document = reader.document()
    add_likely(data, document, reader.flow)
    return document


# §7.1 Likely
ASSUMPTION = 'calleeKeepsFrame'


def add_likely(data, document, flow) -> None:
    """§7.1: beside what the document does not state, what it would state with the assumption."""
    if not flow.differing:
        return
    try:
        found = flow.assuming()
        if found is None:
            return
        given = Reader(data).document(*found)
    except Refusal:
        return
    rows = {row['address']: row for row in document['records']}
    beside, alone = [], []  # [(row, its `likely`)], [a row that the document does not have]
    for row in given['records']:
        if row['state'] != 'proven':
            continue
        here = rows.get(row['address'])
        if here is None:
            alone.append({'assumption': ASSUMPTION, **row})
        elif here['state'] == 'unknown':
            more = likely(here, {**row, 'uses': [use for use in row['uses'] if use not in here['uses']] or None})
            if more:
                beside.append((here, more))
    if not beside and not alone:
        return
    for row, more in beside:
        row['likely'] = more
    if alone:
        document['likely'] = alone
    document['counts']['likely'] = len(beside) + len(alone)
    try:
        limits(document)
    except Refusal:
        for row, _ in beside:
            del row['likely']
        document.pop('likely', None)
        del document['counts']['likely']


def likely(row, given, apart=('state', 'reason', 'uses')):
    """§7.1: the keys of `given` that `row`, which is unknown, does not state; None when both state one differently."""
    if any(key in row and row[key] != value for key, value in given.items() if key not in apart):
        return None
    return {'assumption': ASSUMPTION, **{key: value for key, value in given.items()
                                         if value is not None and (key not in row or key in apart)}}


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def lines(document: dict) -> bytes:
    """§7: the document as JSON lines."""
    tables = (('records', 'record'), ('references', 'reference'), ('unclaimed', 'range'),
              ('importedLayouts', 'importedLayout'), ('likely', 'likely'))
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
