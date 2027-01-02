#!/usr/bin/env python3
"""The fields that the Swift reference readers take out of ARM64 instruction words.

No reader takes a field from an instruction word outside this module. Each function answers one field or one
question for the encoding group its first line names. A function that tells a form gives that form's fields, or
None. `effect` is what arm64_effects says of the same word. Nothing here decides what a reader does with it.

Known difference, kept as it is: `clears_high_half` also says yes when bits 0 to 4 equal the register and name
none that is written (WZR, WSP, the flags of CCMP, CCMN, SETF8, SETF16 and RMIF). No reader reaches that.
"""
from __future__ import annotations

# Register fields -------------------------------------------------------------------------------------------


def rd(word):
    """Every group with a register in bits 0-4: Rd or Rt."""
    return word & 31


def rn(word):
    """Every group with a register in bits 5-9: Rn, the base of a load or store."""
    return word >> 5 & 31


def ra(word):
    """Multiply with three sources, pairs, exclusive pairs, bits 10-14: Ra or Rt2."""
    return word >> 10 & 31


def rm(word):
    """Register forms, register offsets and atomics, bits 16-20: Rm or Rs."""
    return word >> 16 & 31


def is_x_form(word):
    """Data processing, bit 31: the word works on X registers."""
    return word >> 31


def names_register(word, register):
    """A refused or unmodelled word: one of the four register fields holds `register`."""
    return register in (word & 31, word >> 5 & 31, word >> 10 & 31, word >> 16 & 31)


# Constants and addresses -----------------------------------------------------------------------------------


def is_adrp(word):
    """PC-relative addressing: ADRP."""
    return word & 0x9F000000 == 0x90000000


def is_adr(word):
    """PC-relative addressing: ADR."""
    return word & 0x9F000000 == 0x10000000


def is_adr_of_itself(word):
    """PC-relative addressing: `ADR Xd, .`"""
    return word & 0xFFFFFFE0 == 0x10000000


def is_movz_unshifted(word):
    """Move wide: MOVZ of a W or X register without a shift."""
    return word & 0x7FE00000 == 0x52800000


def orr_w_zero_immediate(word):
    """Logical immediate: the (N, immr, imms) of a 32-bit ORR with the zero register, else None."""
    if word & 0xFF8003E0 != 0x320003E0:
        return None
    return word >> 22 & 1, word >> 16 & 63, word >> 10 & 63


def is_logical_immediate(word):
    """Logical immediate: AND, ORR, EOR or ANDS with an immediate, of either width."""
    return word >> 23 & 63 == 0x24


def adds_x_immediate(word):
    """Add and subtract immediate, 64 bits without flags: (Rn, the signed number added), else None."""
    if word & 0xBF800000 != 0x91000000:
        return None
    number = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
    return word >> 5 & 31, -number if word >> 30 & 1 else number


def is_sub_32(word):
    """Add and subtract immediate: `SUB Xd, Xn, #32`."""
    return word & 0xFFFFFC00 == 0xD1008000


def add_x_immediate_any_shift(word):
    """Add and subtract immediate: (Rd, Rn) of `ADD Xd, Xn, #imm` with either shift, else None."""
    if word & 0xFF800000 != 0x91000000:
        return None
    return word & 31, word >> 5 & 31


def add_x_immediate(word):
    """Add and subtract immediate: (Rd, Rn, imm12) of `ADD Xd, Xn, #imm` without a shift, else None."""
    if word & 0xFFC00000 != 0x91000000:
        return None
    return word & 31, word >> 5 & 31, word >> 10 & 0xFFF


def subs_x_immediate(word):
    """Add and subtract immediate: (Rd, Rn, imm12) of `SUBS Xd, Xn, #imm` without a shift, else None."""
    if word & 0xFFC00000 != 0xF1000000:
        return None
    return word & 31, word >> 5 & 31, word >> 10 & 0xFFF


def subs_immediate(word):
    """Add and subtract immediate: (Rd, Rn, imm12) of a 32- or 64-bit SUBS without a shift, else None."""
    if word & 0x7FC00000 != 0x71000000:
        return None
    return word & 31, word >> 5 & 31, word >> 10 & 0xFFF


# Moves, selections and register forms ----------------------------------------------------------------------


def moved_register_x(word):
    """Logical shifted register: Xm of `MOV Xd, Xm`, else None."""
    return word >> 16 & 31 if word & 0xFFE0FFE0 == 0xAA0003E0 else None


def moved_register_w(word):
    """Logical shifted register: (Wd, Wm, whether 32 bits) of `MOV` of either width, else None."""
    if word & 0x7FE0FFE0 != 0x2A0003E0:
        return None
    return word & 31, word >> 16 & 31, not word >> 31


def is_csel_x(word):
    """Conditional select: CSEL of X registers."""
    return word & 0xFFE00C00 == 0x9A800000


def is_asr_x_32(word):
    """Bitfield: `ASR Xd, Xn, #32`."""
    return word & 0xFFFFFC00 == 0x9360FC00


def is_add_x_sxtw(word):
    """Add extended register: `ADD Xd, Xn, Wm, SXTW`."""
    return word & 0xFFE0FC00 == 0x8B20C000


def add_x_shifted_left(word):
    """Add shifted register: (Rd, Rn, Rm, amount) of `ADD Xd, Xn, Xm{, LSL}`, else None."""
    if word & 0xFFE00000 != 0x8B000000:
        return None
    return word & 31, word >> 5 & 31, word >> 16 & 31, word >> 10 & 63


def is_sub_x_shifted_right_or_left(word):
    """Add shifted register: SUB or SUBS of X registers with LSL or LSR."""
    return word & 0xDF200000 == 0xCB000000 and word >> 22 & 3 < 2


def is_sub_x_zero_extended(word):
    """Add extended register: SUB or SUBS of X registers with an extension by zeros."""
    return word & 0xDFE00000 == 0xCB200000 and not word >> 15 & 1


def clamped_register(word):
    """Conditional select: Xn of `CSEL Xn, Xn, XZR, LS`, else None."""
    register = word >> 5 & 31
    return register if word == 0x9A9F9000 | register << 5 | register else None


def braa_x16_modifier(word):
    """Branch to register: Xm of `BRAA X16, Xm`, else None."""
    return word & 31 if word & 0xFFFFFFE0 == 0xD71F0A00 else None


def condition(word):
    """Conditional branch: (condition) of B.cond, else None."""
    return word & 15 if word & 0xFF000010 == 0x54000000 else None


# Branches, signing and hints -------------------------------------------------------------------------------


def br_register(word):
    """Branch to register: Rn of `BR Xn`, else None."""
    return word >> 5 & 31 if word & 0xFFFFFC1F == 0xD61F0000 else None


def authenticated_branch(word):
    """Branch to register: 'blr' or 'br' for BRAA to BLRABZ, else None."""
    if word & 0xFFDFF800 == 0xD71F0800 or word & 0xFFDFF81F == 0xD61F081F:
        return 'blr' if word >> 21 & 1 else 'br'
    return None


def is_authenticated_return(word):
    """Branch to register: RETAA or RETAB."""
    return word in (0xD65F0BFF, 0xD65F0FFF)


def has_modifier_register(word):
    """Branch to register, bit 24: an authenticated form whose bits 0-4 name the modifier."""
    return word >> 24 & 1


def b_displacement(word):
    """Unconditional branch: the signed byte distance of `B`, else None."""
    if word & 0xFC000000 != 0x14000000:
        return None
    distance = word & 0x3FFFFFF
    return 4 * (distance - (distance >> 25 << 26))


def is_pointer_signing(word):
    """Data processing with one source: PAC, AUT and XPAC, which change Rd only."""
    return word >> 16 == 0xDAC1 and word >> 10 & 63 <= 17


def is_pacda(word):
    """Data processing with one source: `PACDA Xd, Xn`."""
    return word & 0xFFFFFC00 == 0xDAC10800


def is_authentication(word):
    """Data processing with one source: AUTIA to AUTDZB."""
    return word >> 16 == 0xDAC1 and word >> 10 & 63 in (4, 5, 6, 7, 12, 13, 14, 15)


def keeps_address(word):
    """One source and hints: a word of PAC, AUT or XPAC, or any hint."""
    return word >> 16 == 0xDAC1 or word & 0xFFFFF01F == 0xD503201F


# Loads and stores ------------------------------------------------------------------------------------------


def changes_base(word, effect):
    """Loads and stores, writeback: whether the base register is changed, by zero too."""
    family = (word >> 27) & 7
    return bool(effect.step != 0
                or family == 5 and word >> 23 & 1
                or family == 7 and not word >> 24 & 1 and not word >> 21 & 1 and word >> 10 & 1)


def is_register_offset(word):
    """Loads and stores of one register: the form with a register offset."""
    return word & 0x3B200C00 == 0x38200800


def literal_distance(word):
    """Load literal: the signed byte distance."""
    immediate = (word >> 5) & 0x7FFFF
    return 4 * (immediate - ((immediate & 0x40000) << 1))


def is_literal_sign_extended(word):
    """Load literal: LDRSW (and PRFM)."""
    return word >> 30 > (2 if word >> 26 & 1 else 1)


def loads_word(word):
    """Loads of one register: `LDR` of a W register with a constant offset, before or after; not `LDUR`."""
    return word & 0xFFC00000 == 0xB9400000 or word & 0xFFE00400 == 0xB8400400


def loads_word_pair(word):
    """Load and store pair: `LDP` of two W registers, with an offset, before or after."""
    return word & 0xFFC00000 in (0x29400000, 0x29C00000, 0x28C00000)


def table_load(word):
    """Load with a register offset: LDRB, LDRH, LDR W, and LDRSB, LDRSH, LDRSW into X.
    (width, signed, Rt, Rn, Rm, option, scaled), else None."""
    form = _TABLE_LOADS.get(word & 0xFFE00C00)
    if form is None:
        return None
    return form[0], form[1], word & 31, word >> 5 & 31, word >> 16 & 31, word >> 13 & 7, word >> 12 & 1


_TABLE_LOADS = {0x38600800: (1, False), 0x78600800: (2, False), 0xB8600800: (4, False),
                0x38A00800: (1, True), 0x78A00800: (2, True), 0xB8A00800: (4, True)}


def offset_option(word):
    """Loads and stores with a register offset: the option field, bits 13-15."""
    return word >> 13 & 7


def ldr_x_unsigned(word):
    """Load of one register: (Rt, Rn, imm12) of `LDR Xt, [Xn, #imm]`, else None."""
    if word & 0xFFC00000 != 0xF9400000:
        return None
    return word & 31, word >> 5 & 31, word >> 10 & 0xFFF


def stub_ldr_literal_distance(word):
    """Load literal: the distance in words of `LDR X16, label`, unsigned, else None."""
    return word >> 5 & 0x7FFFF if word & 0xFF00001F == 0x58000010 else None


def clears_high_half(word, register):
    """Data processing and loads: a word of 32 bits, or an unsigned load of at most a W register, whose
    destination is `register`. See the known difference above."""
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


# Which registers a word uses -------------------------------------------------------------------------------


def computes(word):
    """Data processing: the sources of a 64-bit word that computes another value, else nothing."""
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


def hint_reads(word):
    """Hints: the registers that XPACLRI and the PAC and AUT words without register fields read, of X16, X17 and X30.
    `source_registers` says none for them."""
    if word & 0xFFFFF01F != 0xD503201F:
        return ()
    hint = word >> 5 & 127
    if hint == 7 or 24 <= hint <= 31:
        return (30,)
    return (16, 17) if hint in (8, 10, 12, 14) else ()


def source_registers(word, effect):
    """Every group: the general registers that the architecture gives a word as source operands, 31 for SP and the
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
    """Stores and updates: the general registers, 31 for none, that a word puts into memory."""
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


# Slot calls ------------------------------------------------------------------------------------------------


def branch_form(word: int):
    """Branch to register: (form, target register, modifier register or None) of BR, BLR and their signed
    forms, else None."""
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


def writes_flags(word):
    """General and floating point sets, MSR and MRS: whether the word writes N, Z, C or V."""
    return bool(
        word & 0x1F800000 == 0x11000000 and word & 1 << 29  # ADDS, SUBS with an immediate
        or word & 0x1F000000 == 0x0B000000 and word & 1 << 29  # with a register
        or word & 0x7F800000 == 0x72000000  # ANDS with an immediate
        or word & 0x7F000000 == 0x6A000000  # ANDS, BICS with a register
        or word & 0x1FE00000 == 0x1A000000 and word & 1 << 29  # ADCS, SBCS
        or word & 0x3FE00000 == 0x3A400000  # CCMN, CCMP
        or word & 0xFF20FC07 == 0x1E202000  # FCMP
        or word & 0xFF200C00 == 0x1E200400  # FCCMP
        or word & 0xFFF00000 == 0xD5100000 or word & 0xFFF8F01F == 0xD500401F  # every MSR
        or word & 0xFFFFFFE0 in (0xD53B2400, 0xD53B2420)  # MRS of RNDR and RNDRRS
        or word & 0xFFFFFC00 == 0x1E7E0000  # FJCVTZS
        or word & 0xFFFFFC1F in (0x3A00080D, 0x3A00480D) or word & 0xFFE07C10 == 0xBA000400)  # SETF, RMIF


def pac_form(word):
    """Data processing with one source: (key or None, Rd, Rn or None for a zero modifier) of PAC, AUT and XPAC
    of a key the reader names, else None."""
    d, n = word & 31, (word >> 5) & 31
    for index, key in enumerate((None, None, None, None, 'IA', 'IB', 'DA', 'DB')):
        base = 0xDAC10000 + 0x400 * index
        if word & 0xFFFFFC00 == base:
            return key, d, n
        if word & 0xFFFFFFE0 == base + 0x23E0:
            return key, d, None
    if word & 0xFFFFFFE0 in (0xDAC143E0, 0xDAC147E0):
        return None, d, None
    return None


def is_movz_x_zero(word):
    """Move wide: `MOVZ Xd, #0`."""
    return word & 0xFFFFFFE0 == 0xD2800000


def is_pacga(word):
    """Data processing with two sources: PACGA."""
    return word & 0xFFE0FC00 == 0x9AC03000


def is_xpac(word):
    """Data processing with one source: XPACI or XPACD, not the hint XPACLRI."""
    return word & 0xFFFFFBE0 == 0xDAC143E0


def is_add_sub_immediate(word):
    """Add and subtract immediate: ADD, ADDS, SUB or SUBS of either width."""
    return word & 0x1F800000 == 0x11000000


def movk_x_48(word):
    """Move wide: (Xd, the 16 bits) of `MOVK Xd, #imm, LSL #48`, else None."""
    return (word & 31, (word >> 5) & 0xFFFF) if word & 0xFFE00000 == 0xF2E00000 else None


def sxtw_x(word):
    """Bitfield: (Xd, Wn) of `SXTW Xd, Wn`, else None."""
    return (word & 31, word >> 5 & 31) if word & 0xFFFFFC00 == 0x93407C00 else None


def and_x_registers(word):
    """Logical shifted register: (Xd, Xn, Xm) of `AND Xd, Xn, Xm` without a shift, else None."""
    return (word & 31, word >> 5 & 31, word >> 16 & 31) if word & 0xFFE0FC00 == 0x8A000000 else None


def rounds_down_16(word):
    """Logical immediate: (Xd, Xn) of `AND Xd, Xn, #~15`, else None."""
    return (word & 31, word >> 5 & 31) if word & 0xFFFFFC00 == 0x927CEC00 else None


def subtracts_x_register(word):
    """Add shifted and extended register: SUB or SUBS of X registers, (Rd, Rn, Rm), else None. Xn of 31 with a
    shift is XZR, which makes a negation and is none."""
    n = word >> 5 & 31
    if word & 0xDF200000 == 0xCB000000 and n != 31 or word & 0xDFE00000 == 0xCB200000:
        return word & 31, n, word >> 16 & 31
    return None


def sets_flags_bit(word):
    """Add and subtract, bit 29: the S of ADDS and SUBS."""
    return word >> 29 & 1


def csel_condition(word):
    """Conditional select, bits 12-15: the condition."""
    return word >> 12 & 15


def sign_extending_load(word):
    """A load of 32 bits: (whether it is LDRSW or LDURSW, whether it extends a sign at all). Asked of a load
    only: the atomic words of the same bits also answer yes."""
    named = word & 0xFF800000 in (0xB9800000, 0xB8800000) and word & 0xFFE00C00 != 0xB8800800
    return named, (named or word & 0xFFE00C00 in (0xB8800800, 0x99800000) or word & 0xFE400000 == 0x68400000)


def is_exclusive(word):
    """Loads and stores, bits 24-29: the exclusive and ordered group."""
    return word & 0x3F000000 == 0x08000000


def is_authenticated_load(word):
    """Loads of one register: LDRAA or LDRAB."""
    return word & 0xFF200400 == 0xF8200400


def mov_from_sp(word):
    """Add and subtract immediate: Xd of `MOV Xd, SP`, else None."""
    return word & 31 if word & 0xFFFFFFE0 == 0x910003E0 else None


def mov_to_sp(word):
    """Add and subtract immediate: Xn of `MOV SP, Xn`, else None."""
    return word >> 5 & 31 if word & 0xFFFFFC1F == 0x9100001F else None


def is_add_x29_sp(word):
    """Add and subtract immediate: `ADD X29, SP, #k`."""
    return word & 0xFF8003FF == 0x910003FD


def is_and_x29(word):
    """Logical immediate: `AND X29, X29, #imm`."""
    return word & 0xFF8003FF == 0x920003BD


def ret_register(word):
    """Branch to register: Xn of `RET Xn`, else None."""
    return word >> 5 & 31 if word & 0xFFFFFC1F == 0xD65F0000 else None


def is_branch_register_group(word):
    """Branch to register, bits 25-31: BR, BLR, RET and their signed forms."""
    return word >> 25 == 0x6B


def adds_or_subtracts_from_sp(word):
    """Add and subtract with an immediate or an extended register: whether SP (or, as a number, 31) is Rn."""
    return ((word & 0x1F000000 == 0x11000000 or word & 0x1FE00000 == 0x0B200000)
            and word >> 5 & 31 == 31)


def from_stack(word):
    """Those, and PAC or AUT with SP as modifier: whether the word makes a value from SP."""
    return adds_or_subtracts_from_sp(word) or (word >> 5 & 31 == 31 and word & 0xFFFF0000 == 0xDAC10000
                                               and word >> 10 & 63 < 8)


def source_fields(word):
    """Bits 5-9, 10-14 and 16-20: the three fields that can name a source register."""
    return word >> 5 & 31, word >> 10 & 31, word >> 16 & 31


def is_ldr_x_pre_8(word):
    """Load of one register: `LDR Xt, [Xn, #8]!`."""
    return word & 0xFFFFFC00 == 0xF8408C00


def is_compare_and_branch(word):
    """Compare and branch: CBZ or CBNZ of either width."""
    return word & 0x7E000000 == 0x34000000


def x_load(word):
    """Loads of one register: (Rt, Rn, the byte offset) of `LDR Xt, [Xn{, #imm}]` or `LDUR Xt`, else None."""
    found = ldr_x_unsigned(word)
    if found is not None:
        return found[0], found[1], found[2] * 8
    found = ldur_x(word)
    if found is not None and found[0] == 0:
        return rd(word), rn(word), found[1]
    return None


def ldr_x_pre_indexed(word):
    """Loads of one register: (Rt, Rn, the step) of `LDR Xt, [Xn, #imm]!`, else None."""
    found = ldur_x(word)
    if found is None or found[0] != 3:
        return None
    return rd(word), rn(word), found[1]


def ldp_x_offset(word):
    """Load pair with a signed offset: which register of `LDP` of X registers holds the word at 8: 'first' for
    `[Xn, #8]`, 'second' for `[Xn]`, else None."""
    return {0xA9408000: 'first', 0xA9400000: 'second'}.get(word & 0xFFFF8000)


def is_compare_and_branch_x(word):
    """Compare and branch: CBZ or CBNZ of an X register."""
    return word & 0xFE000000 == 0xB4000000


# View trees -----------------------------------------------------------------------------------------------


def _signed(value, bits):
    return value - ((value >> bits - 1 & 1) << bits)


def is_hint(word):
    """Hints: NOP, PACIBSP, BTI and their like."""
    return word & 0xFFFFF01F == 0xD503201F


def is_signing_group(word):
    """Data processing with one source, bits 16-31: the group of PAC, AUT and XPAC."""
    return word >> 16 == 0xDAC1


def is_pac_or_aut(word):
    """Data processing with one source, bits 14-31: PACIA to AUTDZB, without XPAC."""
    return word & 0xFFFFC000 == 0xDAC10000


def move_wide(word):
    """Move wide: (opc: 0 MOVN, 2 MOVZ, 3 MOVK, the shift, the 16 bits), else None."""
    if word & 0x1F800000 != 0x12800000 or word >> 29 & 3 == 1:
        return None
    return word >> 29 & 3, 16 * (word >> 21 & 3), word >> 5 & 0xFFFF


def pc_relative(word):
    """PC-relative addressing: (the signed immediate, whether ADRP, which counts pages), else None."""
    if word & 0x1F000000 != 0x10000000:
        return None
    return _signed((word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3, 21), word >> 31


def adds_immediate(word):
    """Add and subtract immediate of either width, without flags: the signed number added, else None."""
    if word & 0x3F800000 != 0x11000000:
        return None
    number = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
    return -number if word >> 30 & 1 else number


def add_x_value(word):
    """Add and subtract immediate: the number of `ADD Xd, Xn, #imm` with either shift, else None."""
    if word & 0xFF800000 != 0x91000000:
        return None
    return (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)


def is_orr_immediate(word):
    """Logical immediate: ORR of either width."""
    return word & 0x7F800000 == 0x32000000


def bit_mask(word):
    """Logical immediate: the value of the bitmask immediate, or None where it is reserved."""
    wide, n = word >> 31, word >> 22 & 1
    rotate, ones = word >> 16 & 63, word >> 10 & 63
    length = (n << 6 | ~ones & 63).bit_length() - 1
    if length < 1 or n > wide:
        return None
    size = 1 << length
    rotate, ones = rotate & size - 1, ones & size - 1
    if ones == size - 1:
        return None
    element = (1 << ones + 1) - 1
    element = (element >> rotate | element << size - rotate) & (1 << size) - 1
    for width in (2, 4, 8, 16, 32):
        if width >= size:
            element |= element << width
    return element & ((1 << 64) - 1 if wide else 0xFFFFFFFF)


def is_orr_unshifted(word):
    """Logical shifted register: ORR of either width without a shift."""
    return word & 0x7FE0FC00 == 0x2A000000


def is_and_w2_bit_0(word):
    """Logical immediate: `AND W2, Wn, #1`."""
    return word & 0xFFFFFC1F == 0x12000002


def one_register_access(word):
    """Load or store of one register with an immediate: (width, whether a load, whether a vector register, the
    mode: None unsigned offset, 0 unscaled, 1 post-index, 2 unprivileged, 3 pre-index, and the offset in bytes),
    else None."""
    if word & 0x3B000000 != 0x39000000 and word & 0x3B200000 != 0x38000000:
        return None
    size, opc, simd = word >> 30, word >> 22 & 3, word >> 26 & 1
    width = 16 if simd and opc & 2 else 1 << size
    load = opc & 1 if simd else opc != 0
    if word & 0x01000000:
        return width, load, simd, None, (word >> 10 & 0xFFF) * width
    return width, load, simd, word >> 10 & 3, _signed(word >> 12 & 0x1FF, 9)


def register_offset_kind(word):
    """Load or store with a register offset: (whether a load, whether a vector register)."""
    opc, simd = word >> 22 & 3, word >> 26 & 1
    return bool(opc & 1 if simd else opc), simd


def is_scaled(word):
    """Load or store with a register offset, bit 12: the offset is shifted by the size."""
    return word >> 12 & 1


def pair_access(word):
    """Load and store pair, post-index (1), offset (2) or pre-index (3): (opc, whether vector registers, the
    mode, whether a load, the signed imm7), else None."""
    if word & 0x3A000000 != 0x28000000 or word >> 23 & 7 not in (1, 2, 3):
        return None
    return word >> 30, word >> 26 & 1, word >> 23 & 7, word >> 22 & 1, _signed(word >> 15 & 0x7F, 7)


def is_fmov(word):
    """Conversion between floating point and integer: FMOV between a general and a vector register, in either
    direction. The view trees take `rd` as written for both."""
    return word & 0x7F36FC00 == 0x1E260000


def is_vector_immediate(word):
    """Advanced SIMD modified immediate: MOVI, MVNI and their like."""
    return word & 0x9FF80400 == 0x0F000400


def is_vector_zero(word):
    """Advanced SIMD modified immediate: the eight bits are zero and cmode is 1110."""
    return word & 0x000703E0 == 0 and word >> 12 & 15 == 14


_COMPUTES = ((0x1F000000, 0x0B000000), (0x1F000000, 0x0A000000), (0x1F800000, 0x12000000),
             (0x1F800000, 0x13000000), (0x1FE00000, 0x1A800000), (0x1F800000, 0x11000000))


def is_arithmetic(word):
    """Data processing: arithmetic, a logical operation, a bit field or a conditional selection."""
    return any(word & mask == bits for mask, bits in _COMPUTES)


def is_register_operation(word):
    """Add, subtract and logical with a register: the group that reads Rm."""
    return word & 0x0E000000 == 0x0A000000


def frame_access(word):
    """Load and store of X registers, a pair or one: (the registers, the base, whether a load), else None."""
    pair = word & 0xFC000000 == 0xA8000000  # STP, LDP of two X registers
    single = word & 0xFFC00000 in (0xF9000000, 0xF9400000) or word & 0xFFA00000 == 0xF8000000
    if not (pair or single):
        return None
    registers = (word & 31, word >> 10 & 31) if pair else (word & 31,)
    return registers, word >> 5 & 31, word >> 22 & 1


def branch_displacement(word):
    """Unconditional branch: the signed byte distance of `B` or `BL`, else None."""
    if word & 0x7C000000 != 0x14000000:
        return None
    offset = word & 0x3FFFFFF
    return 4 * (offset - (offset >> 25 << 26))


def is_ldp_x(word):
    """Load pair with a signed offset: `LDP` of X registers."""
    return word & 0xFFC00000 == 0xA9400000


def is_ldr_x(word):
    """Load of one register with an unsigned offset: `LDR` of an X register."""
    return word & 0xFFC00000 == 0xF9400000


def data_sources(word, kind):
    """The general registers that a word of data processing reads; 31 stands for `sp` only where the
    word takes `sp`. A word that only sets flags has none."""
    rd, rn, rm, ra = word & 31, word >> 5 & 31, word >> 16 & 31, word >> 10 & 31
    def general(*registers):
        return tuple(r for r in registers if r != 31)
    if kind == 'vector' or word >> 25 & 7 == 7:  # a general register moved into a vector one
        moved = word & 0x7F3FFC00 == 0x1E270000 or word & 0x7F3EFC00 == 0x1E220000 \
            or word & 0xBFE0FC00 == 0x0E000C00 or word & 0xFFE0FC00 == 0x4E001C00 or word & 0xFFFFFC00 == 0x9EAF0000 \
            or word & 0x7F3E0000 == 0x1E020000  # the last one: SCVTF and UCVTF with a number of fraction bits
        return general(rn) if moved else ()
    if word & 0xFFF00000 == 0xD5100000:  # MSR of a register
        return general(rd)
    group = word >> 25 & 15
    if group in (8, 9):
        family = word >> 23 & 7
        if family == 2:  # add, sub: `sp` as rn; CMP and CMN write flags only
            return () if word >> 29 & 1 and rd == 31 else (rn,)
        if family == 4:
            return () if word >> 29 & 3 == 3 and rd == 31 else general(rn)
        if family == 5:
            return general(rd) if word >> 29 & 3 == 3 else ()
        if family == 6:
            return general(rn, rd) if word >> 29 & 3 == 1 else general(rn)
        return general(rn, rm) if family == 7 else ()
    if group not in (5, 13):
        return ()
    if not word >> 28 & 1:
        if word >> 29 & 1 and rd == 31:  # TST, CMP, CMN
            return ()
        if word >> 24 & 1 and word >> 21 & 1:  # extended: `sp` as rn
            return (rn, *general(rm))
        return general(rn, rm)
    if word >> 24 & 1:
        return general(rn, rm, ra)
    family = word >> 21 & 7
    if family == 2:  # CCMN, CCMP
        return ()
    if family == 6 and word >> 30 & 1:
        return general(rn)
    return general(rn, rm)


def modelled_access(word):
    """Is this load or store one of the listed ones: `LDR`, `LDUR`, `LDP`, `LDPSW`, `LDRS*`, the literal
    forms, `STR`, `STUR` and `STP`, of general or vector registers, with any addressing form?"""
    if word & 0x3B000000 == 0x18000000:  # literal
        return True
    if word & 0x3A000000 == 0x28000000:  # pair; not the non-temporal LDNP and STNP
        return word >> 23 & 3 != 0
    if word & 0x3A000000 != 0x38000000:  # exclusives, ordered forms, vector structures
        return False
    if word >> 24 & 1:  # unsigned offset
        return True
    if word >> 21 & 1:  # register offset; not atomics
        return word >> 10 & 3 == 2
    return word >> 10 & 3 != 2  # not the unprivileged LDTR and STTR


def is_br(word):
    """Branch to register: `BR` and its signed forms, without a look at bits 0-4 of the signed ones."""
    return word & 0xFFFFFC1F == 0xD61F0000 or word & 0xFEFFF800 == 0xD61F0800


def is_blr(word):
    """Branch to register: `BLR` and its signed forms, in the same way."""
    return word & 0xFFFFFC1F == 0xD63F0000 or word & 0xFEFFF800 == 0xD63F0800


def is_bl(word):
    """Unconditional branch: `BL`."""
    return word & 0xFC000000 == 0x94000000


def is_brk(word):
    """Exception generation: `BRK`."""
    return word & 0xFFE0001F == 0xD4200000


def is_stlr_x(word):
    """Ordered store: `STLR Xt, [Xn]`."""
    return word & 0xFFFFFC00 == 0xC89FFC00


def subtracts_x_unshifted(word):
    """Add shifted register: SUB or SUBS of X registers without a shift."""
    return word & 0xDFE0FC00 == 0xCB000000


def subtracts_x_from_sp(word):
    """Add extended register: SUB or SUBS of `SP` and an X register, shifted by at most 4."""
    return word & 0xDFE0E3E0 == 0xCB2063E0 and word >> 10 & 7 <= 4


def ldrsw_unsigned_offset(word):
    """Load with an unsigned offset: the byte offset of `LDRSW`, else None."""
    return (word >> 10 & 0xFFF) * 4 if word & 0xFFC00000 == 0xB9800000 else None


def ldursw_offset(word):
    """Load unscaled: the byte offset of `LDURSW`, else None."""
    return _signed(word >> 12 & 0x1FF, 9) if word & 0xFFE00C00 == 0xB8800000 else None


def is_ldrsw_register_offset(word):
    """Load with a register offset: `LDRSW`."""
    return word & 0xFFE00C00 == 0xB8A00800


def adds_x_registers_unshifted(word):
    """Add shifted register: `ADD Xd, Xn, Xm` with an amount of zero, of any shift type."""
    return word & 0xFF20FC00 == 0x8B000000


def adds_x_extended_unshifted(word):
    """Add extended register: `ADD Xd, Xn, m` with no left shift and UXTX, SXTW or SXTX."""
    return word & 0xFFE01C00 == 0x8B200000 and word >> 13 & 7 in (3, 6, 7)


def ldr_x_indexed_step(word):
    """Load of one register: the step of `LDR Xt, [Xn], #imm` or `[Xn, #imm]!`, else None."""
    return _signed(word >> 12 & 0x1FF, 9) if word & 0xFFE00400 == 0xF8400400 else None


def ldur_x(word):
    """Load of one register: (the mode: 0 unscaled, 1 post-index, 3 pre-index, the signed imm9) of `LDR` of an
    X register, else None."""
    if word & 0xFFE00000 != 0xF8400000 or word >> 10 & 3 == 2:
        return None
    return word >> 10 & 3, _signed(word >> 12 & 0x1FF, 9)


def is_ldr_x_register_offset(word):
    """Load with a register offset: `LDR` of an X register."""
    return word & 0xFFE00C00 == 0xF8600800


def ldp_x(word):
    """Load pair: (the mode: 1 post-index, 2 offset, 3 pre-index, the offset in bytes) of `LDP` of X registers,
    else None."""
    if word & 0xFE400000 != 0xA8400000 or word >> 30 != 2 or word >> 23 & 7 not in (1, 2, 3):
        return None
    return word >> 23 & 7, _signed(word >> 15 & 0x7F, 7) * 8


def signs_with_key(word):
    """Data processing with one source: (Xd, Xn, whether the modifier is zero, the key's number) of PACIA to PACDB
    and PACIZA to PACDZB, else None."""
    if word & 0xFFFFF000 != 0xDAC10000 and word & 0xFFFFF3E0 != 0xDAC123E0:
        return None
    return word & 31, word >> 5 & 31, word >> 13 & 1, word >> 10 & 3


def branches_if_not_zero(word):
    """Compare and branch, bit 24: CBNZ rather than CBZ."""
    return word >> 24 & 1


def word_access_x(word):
    """One X register loaded or stored: (whether LDAR or STLR, which take no offset, whether a load, the offset in
    bytes) of LDAR, STLR, and LDR and STR with an unsigned offset, else None."""
    if word & 0xFFFFFC00 in (0xC8DFFC00, 0xC89FFC00):
        return True, word >> 22 & 1, 0
    if word & 0xFFC00000 in (0xF9400000, 0xF9000000):
        return False, word >> 22 & 1, (word >> 10 & 0xFFF) * 8
    return None


def register_fp_sources(word):
    """Vector source indices for the register contract's scalar FP and vector moves.

    None means another instruction group. 'unknown' is a SIMD or FP operation
    outside that subset. An empty tuple is a transfer from a general register.
    """
    if word >> 25 & 7 != 7:
        return None
    if word & 0xFFE0FC00 == 0x4EA01C00 and rn(word) == rm(word):
        return (rn(word),)  # MOV.16B is ORR.16B with identical sources
    transfer = word & 0xFFFFFC00
    if transfer in (0x1E260000, 0x9E660000):  # FMOV Wd, Sn or Xd, Dn
        return (rn(word),)
    if transfer in (0x1E270000, 0x9E670000):  # FMOV Sd, Wn or Dd, Xn
        return ()
    if word & 0xFFA0FC00 in (0x1E200800, 0x1E201800, 0x1E202800, 0x1E203800):
        return rn(word), rm(word)  # two sources, S or D: FMUL, FDIV, FADD, FSUB
    return 'unknown'


def register_result_widths(word, effect):
    """Final destinations of a word admitted by the register walk, in x0, x1, d0 order.

    Return None for no write. A post-index base and the transferred value have
    distinct widths. An opaque SIMD destination leaves only that width unknown.
    """
    result = [None, None, None]
    if effect.kind in ('load', 'store'):
        if effect.kind == 'load':
            full = effect.width >= 8
            if not effect.vector:
                if effect.rn is None:
                    full |= word >> 30 == 2  # LDRSW literal
                elif len(effect.registers) == 2:
                    full |= word >> 30 == 1  # LDPSW
                else:
                    full |= word >> 22 & 3 == 2  # LDRSB, LDRSH or LDRSW into X
            for r in effect.registers:
                if r == 0 or (r == 1 and not effect.vector):
                    result[2 if effect.vector else r] = 'full' if full else 'narrow'
        if effect.rn in (0, 1) and changes_base(word, effect):
            result[effect.rn] = 'full'
    else:
        # ADR and ADRP always write X. CRC32 writes W even with an X source.
        full = (word >> 31 or is_adr(word)) and word & 0x7FE0E000 != 0x1AC04000
        for r in effect.writes:
            if r < 2:
                result[r] = 'full' if full else 'narrow'
        if 0 in effect.vector_writes:
            if register_fp_sources(word) == 'unknown':
                result[2] = 'unknownWidth'
            else:
                result[2] = 'full' if word & (1 << 22) or word & 0xFFE0FC00 == 0x4EA01C00 else 'narrow'
    return tuple(result)
