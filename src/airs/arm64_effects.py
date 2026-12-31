"""What one ARM64 instruction word changes; no execution and no value model.

The whole-function unwind analysis needs less than a full decoder and more words
than the exact one in arm64.py: for any word, which general and vector registers
and which memory it may write, and where control goes next. This module answers
exactly that from a closed list of encodings.

`decode_effect` returns None for every word outside the list. That is a refusal,
never a claim that the word is invalid. Register 31 never appears in `writes`:
a write to the zero register changes nothing, and a write to the stack pointer
sets `writes_sp`.

One family is admitted by group, not by encoding: vector and scalar SIMD data
processing always writes vector register Rd and nothing else, so an unallocated
word of that family is described as if it did. Such a word would trap when run,
so describing it as an ordinary instruction adds a path and never hides one.

Encodings follow the Arm Architecture Reference Manual for A-profile. The
comparison in scripts/arm64-effects-check.py checks them against a disassembler.
"""
from __future__ import annotations

from typing import NamedTuple, Optional

MASK64 = (1 << 64) - 1
KINDS = frozenset((
    'none', 'compute', 'constant', 'move', 'add', 'add_shifted', 'add_extended',
    'logical', 'vector', 'load', 'store', 'update', 'branch', 'branch_if', 'call',
    'call_register', 'branch_register', 'return', 'trap'))


class Effect(NamedTuple):
    """The effect of one word. Fields that do not apply to a kind keep their defaults.

    none             no register or memory change this analysis needs
    compute          `writes` receive values that are not described
    constant         rd = value
    move             rd = rm (64-bit; 31 is the zero register)
    add              rd = rn + value (64-bit; 31 is the stack pointer in both)
    add_shifted      rd = rn +/- (rm shifted by value) (31 is the zero register)
    add_extended     rd = rn +/- extended rm (31 is the stack pointer in rd and rn)
    logical          rd = rn `operation` value (64-bit; rd 31 is the stack pointer,
                     rn 31 the zero register)
    vector           only `vector_writes` change
    load, store      `registers`, each `width` bytes, at rn + offset; with `operation`
                     'structure' the same bytes in all, but in other lanes or order
    update           `size` bytes at rn + offset are written; loaded or status
                     values go to `writes`
    branch, call     to `target`; branch_if may also fall through
    *_register       to the address in rn; return goes to the address in rn
    trap             raises an exception; the next instruction is not reached
    """

    kind: str
    writes: tuple[int, ...] = ()
    vector_writes: tuple[int, ...] = ()
    writes_sp: bool = False
    rd: Optional[int] = None
    rn: Optional[int] = None
    rm: Optional[int] = None
    value: Optional[int] = None
    operation: str = ''
    target: Optional[int] = None
    registers: tuple[int, ...] = ()
    vector: bool = False
    width: int = 0
    size: int = 0
    offset: Optional[int] = None  # None: the address is not rn plus a constant
    step: Optional[int] = 0       # change of rn; None: changed by an unknown amount


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def _general(*registers: int) -> tuple[int, ...]:
    return tuple(sorted({r for r in registers if r != 31}))


def _compute(rd: int) -> Effect:
    return Effect('compute', (rd,)) if rd != 31 else Effect('none')


def logical_mask(wide: bool, n: int, immr: int, imms: int) -> Optional[int]:
    """The value of a logical immediate, or None for a reserved encoding."""
    combined = (n << 6) | (~imms & 63)
    if combined < 2 or (n and not wide):
        return None
    length = combined.bit_length() - 1
    size = 1 << length
    ones, rotate = imms & (size - 1), immr & (size - 1)
    if ones == size - 1:
        return None
    element = (1 << (ones + 1)) - 1
    element = ((element >> rotate) | (element << (size - rotate))) & ((1 << size) - 1)
    value = 0
    for position in range(0, 64 if wide else 32, size):
        value |= element << position
    return value


def decode_effect(word: int, address: int = 0) -> Optional[Effect]:
    """Describe one word at `address`, or None when it is outside the closed list."""
    if type(word) is not int or not 0 <= word <= 0xffffffff:
        return None
    if word >> 16 == 0:
        return Effect('trap')
    group = (word >> 25) & 15
    if group in (8, 9):
        return _immediate(word, address)
    if group in (5, 13):
        return _register(word)
    if group in (7, 15):
        return _vector(word)
    if group in (10, 11):
        return _control(word, address)
    if group in (4, 6, 12, 14):
        return _memory(word)
    return None


# ------------------------------------------------------------------ data processing

def _immediate(w: int, address: int) -> Optional[Effect]:
    rd, rn, wide = w & 31, (w >> 5) & 31, bool(w >> 31)
    family, opc = (w >> 23) & 7, (w >> 29) & 3
    if family in (0, 1):  # adr, adrp
        displacement = _signed(((w >> 5) & 0x7ffff) << 2 | opc, 21)
        value = (address & ~0xfff) + displacement * 4096 if wide else address + displacement
        return Effect('constant', _general(rd), rd=rd, value=value & MASK64)
    if family == 2:  # add, sub
        value = ((w >> 10) & 0xfff) << (12 if w >> 22 & 1 else 0)
        if opc & 1:  # flag-setting: register 31 is the zero register as a destination
            return _compute(rd)
        if not wide:
            return Effect('compute', _general(rd), writes_sp=rd == 31)
        return Effect('add', _general(rd), writes_sp=rd == 31, rd=rd, rn=rn,
                      value=-value if opc & 2 else value)
    if family == 4:  # and, orr, eor, ands
        mask = logical_mask(wide, w >> 22 & 1, w >> 16 & 63, w >> 10 & 63)
        if mask is None:
            return None
        if opc == 3:
            return _compute(rd)
        if not wide:
            return Effect('compute', _general(rd), writes_sp=rd == 31)
        return Effect('logical', _general(rd), writes_sp=rd == 31, rd=rd, rn=rn, value=mask,
                      operation=('and', 'orr', 'eor')[opc])
    if family == 5:  # movn, movz, movk
        shift = ((w >> 21) & 3) * 16
        if opc == 1 or (not wide and shift > 16):
            return None
        value = ((w >> 5) & 0xffff) << shift
        if opc == 3:
            return _compute(rd)
        if opc == 0:
            value = ~value & (MASK64 if wide else 0xffffffff)
        return Effect('constant', _general(rd), rd=rd, value=value)
    if family == 6:  # sbfm, bfm, ubfm
        if opc == 3 or (w >> 22 & 1) != wide or (not wide and w & 0x208000):
            return None
        return _compute(rd)
    if family == 7:  # extr
        if opc or w >> 21 & 1 or (w >> 22 & 1) != wide or (not wide and w & 0x8000):
            return None
        return _compute(rd)
    return None


def _register(w: int) -> Optional[Effect]:
    rd, rn, rm, wide = w & 31, (w >> 5) & 31, (w >> 16) & 31, bool(w >> 31)
    amount, shift = (w >> 10) & 63, (w >> 22) & 3
    if not w >> 28 & 1:
        if not w >> 24 & 1:  # logical, shifted register
            if not wide and amount > 31:
                return None
            if w & 0xffe0ffe0 == 0xaa0003e0:
                return Effect('move', _general(rd), rd=rd, rm=rm)
            return _compute(rd)
        operation = 'sub' if w >> 30 & 1 else 'add'
        if w >> 21 & 1:  # add, sub, extended register
            if shift or amount & 7 > 4:
                return None
            if w >> 29 & 1:
                return _compute(rd)
            if not wide:
                return Effect('compute', _general(rd), writes_sp=rd == 31)
            return Effect('add_extended', _general(rd), writes_sp=rd == 31, rd=rd, rn=rn, rm=rm,
                          operation=operation)
        if shift == 3 or (not wide and amount > 31):
            return None
        if w >> 29 & 1 or not wide or shift:
            return _compute(rd)
        return Effect('add_shifted', _general(rd), rd=rd, rn=rn, rm=rm, value=amount,
                      operation=operation)
    if w >> 24 & 1:  # multiply-add
        form, negate = (w >> 21) & 7, w >> 15 & 1
        if w >> 29 & 3 or not (form == 0 or wide and (form in (1, 5) or form in (2, 6) and not negate)):
            return None
        return _compute(rd)
    family = (w >> 21) & 7
    flags = w >> 29 & 1
    if family == 0:  # adc, sbc
        return _compute(rd) if not amount else None
    if family == 2:  # ccmn, ccmp
        return Effect('none') if flags and not w & 0x410 else None
    if family == 4:  # csel, csinc, csinv, csneg
        return _compute(rd) if not flags and not w & 0x800 else None
    if family == 6 and not flags:
        if w >> 30 & 1:  # one source
            return _compute(rd) if rm == 0 and (amount in (0, 1, 2, 4, 5, 6, 7, 8) or amount == 3 and wide) else None
        if amount in (2, 3, 8, 9, 10, 11, 24, 25, 26, 27):  # divide, shift, minimum, maximum
            return _compute(rd)
        if 16 <= amount < 24 and (amount & 3 == 3) == wide:  # crc32
            return _compute(rd)
    return None


# ------------------------------------------------------------------ scalar and vector FP

def _vector(w: int) -> Optional[Effect]:
    rd = w & 31
    written = Effect('vector', vector_writes=(rd,))
    if w & 0x5e000000 == 0x1e000000:  # scalar floating point
        kind, wide = (w >> 22) & 3, bool(w >> 31)
        if w >> 29 & 1:
            return None
        if w >> 24 & 1:  # three sources
            return written if not wide and kind != 2 else None
        mode, opcode, low = (w >> 19) & 3, (w >> 16) & 7, (w >> 10) & 63
        if not w >> 21 & 1:  # fixed point
            if kind == 2 or (not wide and low < 32):
                return None
            if mode == 0 and opcode in (2, 3):
                return written
            return _compute(rd) if mode == 3 and opcode in (0, 1) else None
        if low == 0:  # integer
            if kind == 2:  # the upper half of a vector register
                if not wide or mode != 1 or opcode not in (6, 7):
                    return None
                return written if opcode == 7 else _compute(rd)
            if opcode in (0, 1) or mode == 0 and opcode in (4, 5):
                return _compute(rd)
            if mode == 0 and opcode in (2, 3):
                return written
            if mode == 0 and opcode in (6, 7) and (kind == 3 or wide == (kind == 1)):
                return written if opcode == 7 else _compute(rd)
            if mode == 3 and opcode == 6 and kind == 1 and not wide:  # fjcvtzs
                return _compute(rd)
            return None
        if wide or kind == 2:
            return None
        if low == 8:  # fcmp
            return Effect('none') if not w & 7 else None
        if low & 3 == 1:  # fccmp
            return Effect('none')
        if low & 3 in (2, 3):  # two sources (nine operations), fcsel
            return written if low & 3 == 3 or low >> 2 <= 8 else None
        if low & 7 == 4:  # immediate
            return written if not w >> 5 & 31 else None
        if low & 31 == 16:  # one source
            return written
        return None
    if w >> 31 and w >> 24 != 0xce:
        return None
    if w & 0xbfe0fc00 in (0x0e003c00, 0x0e002c00):  # umov, smov
        lane, full, signed = (w >> 16) & 31, w >> 30 & 1, w & 0x1000 == 0
        if not lane & 15:
            return None
        size = (lane & -lane).bit_length() - 1
        allowed = size < 2 + full if signed else (size == 3 if full else size < 3)
        return _compute(rd) if allowed else None
    return written


# ------------------------------------------------------------------ branches and system

def _control(w: int, address: int) -> Optional[Effect]:
    rn = (w >> 5) & 31

    def to(bits: int) -> int:
        field = w & ((1 << bits) - 1) if bits == 26 else (w >> 5) & ((1 << bits) - 1)
        return (address + _signed(field, bits) * 4) & MASK64

    if w & 0x7c000000 == 0x14000000:
        return Effect('call', (30,), target=to(26)) if w >> 31 else Effect('branch', target=to(26))
    if w >> 24 == 0x54 or w & 0x7e000000 == 0x34000000:  # b.cond, bc.cond, cbz, cbnz
        return Effect('branch_if', target=to(19))
    if w & 0x7e000000 == 0x36000000:  # tbz, tbnz
        return Effect('branch_if', target=to(14))
    if w & 0xfffffc1f == 0xd65f0000:
        return Effect('return', rn=rn)
    if w & 0xfffffc1f == 0xd61f0000:
        return Effect('branch_register', rn=rn)
    if w & 0xfffffc1f == 0xd63f0000:
        return Effect('call_register', (30,), rn=rn)
    if w & 0xffe0001f in (0xd4200000, 0xd4400000):  # brk, hlt
        return Effect('trap')
    if w & 0xfffff01f == 0xd503201f:  # hints; some change a return address
        hint = (w >> 5) & 127
        if hint <= 6 or 16 <= hint <= 20 or hint in (22, 32, 34, 36, 38, 39):
            return Effect('none')
        if hint == 7 or 24 <= hint <= 31:
            return Effect('compute', (30,))
        if hint in (8, 10, 12, 14):
            return Effect('compute', (17,))
        # A hint without a name changes at most the registers the named ones do.
        return Effect('compute', (16,) if hint == 40 else (17, 30))
    if w & 0xfffff0ff in (0xd503305f, 0xd503309f, 0xd50330bf, 0xd50330df) or w == 0xd50330ff:
        return Effect('none')  # clrex, dsb, dmb, isb, sb
    if w >> 20 == 0xd53:  # mrs
        return _compute(w & 31)
    if w >> 20 == 0xd51:  # msr (register)
        return Effect('none')
    return None


# ------------------------------------------------------------------ loads and stores

def _access(store: bool, registers: tuple[int, ...], vector: bool, width: int, rn: int,
            offset: Optional[int], step: Optional[int] = 0) -> Effect:
    moved = step != 0
    written = () if store or vector else registers
    if moved:
        written += (rn,)
    return Effect('store' if store else 'load', _general(*written),
                  tuple(sorted(set(registers))) if vector and not store else (),
                  moved and rn == 31, rn=rn, registers=registers, vector=vector, width=width,
                  size=width * len(registers), offset=offset, step=step)


def _update(writes: tuple[int, ...], rn: int, size: int) -> Effect:
    return Effect('update', _general(*writes), rn=rn, size=size, offset=0)


def _memory(w: int) -> Optional[Effect]:
    rt, rn, rt2, rs = w & 31, (w >> 5) & 31, (w >> 10) & 31, (w >> 16) & 31
    family, vector, size = (w >> 27) & 7, bool(w >> 26 & 1), w >> 30
    if family == 5:
        return _pair(w, rt, rt2, rn, vector, size)
    if family == 7:
        return _single(w, rt, rn, rs, vector, size)
    if family == 3 and not w >> 24 & 1:  # literal
        if vector:
            return Effect('load', vector_writes=(rt,), registers=(rt,), vector=True, width=4 << size,
                          size=4 << size) if size != 3 else None
        if size == 3:  # prfm
            return Effect('none')
        width = 8 if size == 1 else 4
        return Effect('load', _general(rt), registers=(rt,), width=width, size=width)
    if family == 3 and not vector and not w >> 21 & 1 and not w >> 10 & 3:  # stlur, ldapur
        opc = (w >> 22) & 3
        if opc == 3 and size >= 2 or opc == 2 and size == 3:
            return None
        return _access(opc == 0, (rt,), False, 1 << size, rn, _signed((w >> 12) & 0x1ff, 9))
    if family == 1 and vector:
        return _structure(w, rt, rn, rs)
    if family == 1 and not w >> 24 & 1:
        return _ordered(w, rt, rt2, rn, rs, size)
    return None


def _pair(w: int, rt: int, rt2: int, rn: int, vector: bool, size: int) -> Optional[Effect]:
    mode, load = (w >> 23) & 3, bool(w >> 22 & 1)
    if size == 3 or not vector and size == 1 and (not load or mode == 0):
        return None
    width = 4 << size if vector else (8 if size == 2 else 4)
    displacement = _signed((w >> 15) & 127, 7) * width
    effect = _access(not load, (rt, rt2), vector, width, rn, 0 if mode == 1 else displacement,
                     displacement if mode & 1 else 0)
    return _written_back(effect, rn) if mode & 1 else effect


def _written_back(effect: Effect, rn: int) -> Effect:
    """Name the base as written even when the encoded step is zero."""
    return effect._replace(writes=_general(*effect.writes, rn), writes_sp=rn == 31)


def _single(w: int, rt: int, rn: int, rm: int, vector: bool, size: int) -> Optional[Effect]:
    opc = (w >> 22) & 3
    if vector:
        if opc & 2 and size:
            return None
        scale, store = 4 if opc & 2 else size, not opc & 1
    else:
        scale, store = size, opc == 0
        atomic = (w >> 21 & 1) and not (w >> 24 & 1) and not (w >> 10 & 3)
        if opc == 3 and size >= 2 and not atomic:  # in an atomic these bits are its ordering
            return None
    prefetch = not vector and size == 3 and opc == 2
    width = 1 << scale
    if w >> 24 & 1:  # unsigned offset
        return Effect('none') if prefetch else _access(store, (rt,), vector, width, rn, ((w >> 10) & 0xfff) << scale)
    form = (w >> 10) & 3
    if not w >> 21 & 1:
        displacement = _signed((w >> 12) & 0x1ff, 9)
        if form == 0:
            return Effect('none') if prefetch else _access(store, (rt,), vector, width, rn, displacement)
        if prefetch or form == 2 and vector:
            return None
        if form == 2:  # unprivileged
            return _access(store, (rt,), vector, width, rn, displacement)
        return _written_back(_access(store, (rt,), vector, width, rn, 0 if form == 1 else displacement,
                                     displacement), rn)
    if form == 2:  # register offset
        if not w >> 14 & 1:
            return None
        return Effect('none') if prefetch else _access(store, (rt,), vector, width, rn, None)
    if form == 0 and not vector:  # atomic memory operations
        operation = (w >> 12) & 15
        if operation <= 8:
            return _update((rt,), rn, width)
        if operation == 12 and w >> 22 & 3 == 2 and rm == 31:  # ldapr
            return _access(False, (rt,), False, width, rn, 0)
    return None


def _ordered(w: int, rt: int, rt2: int, rn: int, rs: int, size: int) -> Optional[Effect]:
    ordered, load, pair, width = w >> 23 & 1, bool(w >> 22 & 1), w >> 21 & 1, 1 << size
    if ordered and not pair:  # stlr, stllr, ldar, ldlar
        return _access(not load, (rt,), False, width, rn, 0) if rs == rt2 == 31 else None
    if ordered:  # cas
        return _update((rs,), rn, width) if rt2 == 31 else None
    if pair and size < 2:  # casp
        if rt2 != 31 or rs & 1 or rt & 1:
            return None
        return _update((rs, rs + 1), rn, 8 << size)
    if pair:  # ldxp, stxp
        if load:
            return _access(False, (rt, rt2), False, width, rn, 0) if rs == 31 else None
        return _update((rs,), rn, 2 * width)
    if rt2 != 31 or load and rs != 31:
        return None
    return _access(False, (rt,), False, width, rn, 0) if load else _update((rs,), rn, width)


def _structure(w: int, rt: int, rn: int, rm: int) -> Optional[Effect]:
    if w >> 31:
        return None
    full, single, post, load = w >> 30 & 1, w >> 24 & 1, w >> 23 & 1, bool(w >> 22 & 1)
    size = (w >> 10) & 3
    if not post and rm:
        return None
    if single:
        opcode, part = (w >> 13) & 7, w >> 12 & 1
        count = ((opcode & 1) << 1 | (w >> 21 & 1)) + 1
        scale = opcode >> 1
        if scale == 3:  # one element to every lane
            if not load or part:
                return None
            scale = size
        elif scale == 1 and size & 1 or scale == 2 and (size > 1 or size and part):
            return None
        elif scale == 2 and size:
            scale = 3
        width = 1 << scale
    else:
        count = {0: 4, 2: 4, 4: 3, 6: 3, 7: 1, 8: 2, 10: 2}.get((w >> 12) & 15)
        if count is None or w >> 21 & 1 or size == 3 and not full and not (w >> 12) & 2:
            return None
        width = 16 if full else 8
    registers = tuple((rt + i) & 31 for i in range(count))
    step = 0 if not post else width * count if rm == 31 else None
    return _access(not load, registers, True, width, rn, 0, step)._replace(operation='structure')
