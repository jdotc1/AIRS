"""What a whole ARM64 function does to the stack and to the registers it must preserve.

Unwinding needs few facts: where the stack pointer and x29 point, and where the
caller's x19 to x30 and d8 to d15 are at each instruction. This module follows
exactly those through every path of a function at once. Each block has one state;
where paths meet, equal facts stay and different ones become unknown; the blocks
are repeated until nothing changes. No instruction is executed.

A register or an 8-byte stack slot holds one of these values, or None (unknown):

    ('entry', n)    what register n held on entry (DWARF numbers: 0-30, 72-79)
    ('stack', k)    the address k bytes from the stack pointer on entry
    ('below', k)    a stack address at most k
    ('recalled', k) the address k, read from a slot that may have been written since
    ('frame', k)    the address k bytes from the caller's x29; k is not 0
    SOMEWHERE       a value made from a stack address in a way not followed
    ('number', v)   the 64-bit constant v
    CODE            a value made from the address of code in a way not followed
    BEHIND          a value made from x30, the address behind a call, in a way not followed
    MARKED          the caller's x29 with bit 60 set, the mark of a Swift async frame

What cannot be shown is not hidden. A state carries the assumptions its facts
rest on, by name:

    saved_slots_not_overwritten   a saved register was read back from a slot after
        a write whose address is not known, or during or after a call that could
        reach the frame through a stack address the function gave away. Only saved
        registers, and the stack pointer, are taken to be unchanged there; a number
        or a pointer is not. (A slot that a callee is seen to reach from its own
        stack pointer or from the caller's x29 is not read back at all.)
    run_time_stack_space          the stack pointer was moved by an amount that is
        not known; it is taken to make room, not to release it
    callee_keeps_registers        code of the same image was called that could not be
        followed to its exits, or only under one of these assumptions, or that
        writes at an address that is not known; it is taken to follow the calling
        convention

That code of other images, and code called through a pointer that was passed in or
read from memory, follows the calling convention (x19 to x29, SP and d8 to d15
survive a call, and it writes to the caller's frame only through an address it was
given) is the basis of the whole analysis.
"""
from __future__ import annotations

import heapq
from functools import cached_property, lru_cache
from typing import Callable, Iterable, Iterator, Mapping, NamedTuple, Optional, Sequence

from .arm64 import ModelError, Value as Known
from .arm64_effects import Effect, decode_effect
from .cfg import PathState, decode_instruction

SP, FP, LR = 31, 29, 30
SAVED_VECTORS = tuple(range(72, 80))                         # d8 to d15
PRESERVED = (*range(19, 31), SP, *SAVED_VECTORS)             # what a caller gets back
SLOTS_KEPT = 'saved_slots_not_overwritten'
RUN_TIME_SPACE = 'run_time_stack_space'
CALLEE_KEEPS = 'callee_keeps_registers'
ASSUMPTIONS = (CALLEE_KEEPS, RUN_TIME_SPACE, SLOTS_KEPT)

Value = Optional[tuple]
Range = Optional[tuple[int, int]]                           # the first byte and the one after the last
SOMEWHERE = ('somewhere',)
CODE, BEHIND = ('code',), ('behind',)
MARKED = ('marked',)
MARK = 1 << 60
_MASK64 = (1 << 64) - 1
_STACK_KINDS = ('stack', 'below', 'recalled', 'frame', 'somewhere')


class FlowRefusal(Exception):
    """The function is not described. The code is stable; the message is for people."""

    def __init__(self, code: str, message: str, address: int, steps: int = 0):
        super().__init__(message)
        self.code, self.address, self.steps = code, address, steps


class Callee(NamedTuple):
    """What a call may do beyond what the calling convention allows."""

    changes: frozenset[int] = frozenset()  # registers of PRESERVED it may not give back
    reach: Range = None                    # the bytes it may write above its own entry stack pointer, from there
    shown: bool = True                     # False: it could not be followed, or only under an assumption,
    #                                        or it writes at an address that is not known
    frame: Range = None                    # the bytes it may write, from its caller's x29
    gives: bool = False                    # other code may get an address in its caller's frame from it
    names_code: bool = False               # its caller may get an address of its own code from it


FAR = 1 << 64                              # a reach that is not bounded
MAX_REACH = 1 << 12
COPY_STEPS = 4                             # what copying a state without slots counts for
CONVENTION = Callee()
UNSEEN = Callee(shown=False, gives=True, names_code=True)


def is_stack(value: Value) -> bool:
    return value is not None and value[0] in _STACK_KINDS


def leads_to_stack(value: Value) -> bool:
    """Whether a value is a stack address or the caller's x29, which is one too."""
    return value is not None and (value[0] in _STACK_KINDS or value == ('entry', FP))


def is_outside(value: Value) -> bool:
    """Whether a value may be an address in the frame of the caller."""
    return leads_to_stack(value) and (value[0] in ('frame', 'entry', 'somewhere') or value[1] >= 0)


def span(first: Range, second: Range) -> Range:
    """The smallest range of bytes with both, or unbounded at an end that is far away."""
    if first is None or second is None:
        return first or second
    low, high = min(first[0], second[0]), max(first[1], second[1])
    return low if low >= -MAX_REACH else -FAR, high if high <= MAX_REACH else FAR


def cell(number: int) -> int:
    """Index of a register, by DWARF number, in State.registers."""
    return number if number < 32 else number - 40


def entry_value(number: int) -> Value:
    return ('stack', 0) if number == SP else ('entry', number)


class State:
    """Facts before one instruction.

    `slots`: 8-byte stack slots by offset, none of them below the stack pointer.
    `fresh`: those written after the last write whose place is not known.
    `escaped`: a stack address was stored or passed to a call.
    `given`: so was one that may lie in the frame of the caller.
    `hidden`: an address made from x30 was put where it is not followed.
    `reach`: which bytes above the stack pointer on entry may have been written, from there.
    `frame`: which bytes may have been written, counted from the caller's x29.
    `loose`: something was written, or may have been, at a place that is not known.
    `code`: the first address of the image's code and the one after its last.
    """

    __slots__ = ('registers', 'slots', 'fresh', 'escaped', 'given', 'hidden', 'reach', 'frame', 'loose', 'assumed', 'code')

    def __init__(self, registers: list[Value], slots: dict[int, tuple], fresh: set[int],
                 escaped: bool, given: bool, hidden: bool,
                 reach: Range, frame: Range, loose: bool, assumed: frozenset[str], code: tuple[int, int]):
        self.registers, self.slots, self.fresh = registers, slots, fresh
        self.escaped, self.given, self.hidden = escaped, given, hidden
        self.reach, self.frame, self.loose = reach, frame, loose
        self.assumed, self.code = assumed, code

    @classmethod
    def at_entry(cls, code: tuple[int, int] = (0, 0)) -> State:
        return cls([entry_value(n) for n in (*range(32), *SAVED_VECTORS)], {}, set(), False, False, False, None, None, False,
                   frozenset(), code)

    def copy(self) -> State:
        return State(self.registers[:], dict(self.slots), set(self.fresh), self.escaped, self.given, self.hidden,
                     self.reach, self.frame, self.loose, self.assumed, self.code)

    def __getitem__(self, number: int) -> Value:
        return self.registers[cell(number)]

    def slot(self, offset: int) -> Value:
        """The eight bytes at an offset, unless they may lie below the stack pointer.

        After a write whose place is not known only a saved register is still
        there, by assumption. A number or a pointer may have been changed.
        """
        value = self.slots.get(offset) if self.holds(offset) else None
        if value is None or offset in self.fresh or value[0] in ('entry', 'marked'):
            return value
        return ('recalled', value[1]) if value[0] == 'stack' else self.made_from(value)

    def made_from(self, *values: Value) -> Value:
        """What is known of a value that is one of these, or was made from them in a way not followed."""
        if any(map(leads_to_stack, values)):
            return SOMEWHERE
        if any(v in (BEHIND, ('entry', LR)) for v in values):
            return BEHIND
        first, last = self.code
        return CODE if any(v is not None and (v == CODE or v[0] == 'number' and first <= v[1] < last)
                           for v in values) else None

    def holds(self, offset: int) -> bool:
        """Whether an offset is certainly not below the stack pointer."""
        limit = self.registers[SP]
        return limit is not None and offset >= limit[1]

    def exposed(self, offset: int) -> bool:
        """Whether a slot was there at a write whose place is not known."""
        return offset in self.slots and offset not in self.fresh

    def share(self, *values: Value) -> None:
        """Note that other code gets these values, or may find them."""
        self.escaped = self.escaped or any(map(leads_to_stack, values))
        self.given = self.given or any(map(is_outside, values))
        self.hidden = self.hidden or any(value in (BEHIND, ('entry', LR)) for value in values)

    def expose(self) -> None:
        """Note a write whose place is not known."""
        self.fresh, self.loose = set(), True

    def reached(self, start: int, end: int) -> None:
        """Note a write between two offsets from the stack pointer on entry."""
        if end > 0:
            self.reach = span(self.reach, (max(start, 0), end))

    def forget(self, start: int, end: int) -> None:
        """Note a write of unknown bytes between two offsets."""
        self.reached(start, end)
        for offset in [k for k in self.slots if start - 8 < k < end]:
            del self.slots[offset]
            self.fresh.discard(offset)

    def assume(self, name: str) -> None:
        if name not in self.assumed:
            self.assumed |= {name}


def join(old: State, new: State) -> State:
    """What holds in both; `old` itself when `new` adds nothing."""
    registers = old.registers
    if registers != new.registers:
        registers = [a if a == b else old.made_from(a, b) for a, b in zip(registers, new.registers)]
        a, b = old.registers[SP], new.registers[SP]
        if a != b:
            registers[SP] = None if a is None or b is None else ('below', max(a[1], b[1]))
        if registers == old.registers:
            registers = old.registers
    slots = old.slots
    if registers[SP] is None:
        slots = {}
    elif slots != new.slots:
        slots = {k: v for k, v in slots.items() if new.slots.get(k) == v}
    fresh = {k for k in old.fresh & new.fresh if k in slots}
    flags = (old.escaped or new.escaped, old.given or new.given, old.hidden or new.hidden,
             span(old.reach, new.reach), span(old.frame, new.frame),
             old.loose or new.loose, old.assumed | new.assumed)
    if registers is old.registers and slots == old.slots and fresh == old.fresh \
            and flags == (old.escaped, old.given, old.hidden, old.reach, old.frame, old.loose, old.assumed):
        return old
    return State(registers, slots, fresh, *flags, old.code)


# ------------------------------------------------------------------ one instruction

def _set(state: State, number: int, value: Value) -> None:
    """Write a general register; 31 is the zero register."""
    if number != 31:
        state.registers[number] = value


def _set_sp(state: State, value: Value) -> None:
    old = state.registers[SP]
    if value == SOMEWHERE and old is not None:
        value = 'below', old[1]
    elif value is not None and value[0] == 'recalled':  # like a saved register
        value = 'stack', value[1]
        state.assume(SLOTS_KEPT)
    if value is None or value[0] not in ('stack', 'below') or value[0] == 'below' and (old is None or value[1] > 0):
        value = None
    elif value[0] == 'below':
        state.assume(RUN_TIME_SPACE)
    state.registers[SP] = value
    if value is None or old is None:
        state.slots, state.fresh = {}, set()
    elif value[1] > old[1]:
        _release(state, value[1])


def _release(state: State, limit: int) -> None:
    """Forget the slots below an offset: anything may use that memory."""
    for offset in [k for k in state.slots if k < limit]:
        del state.slots[offset]
        state.fresh.discard(offset)


def _plus(value: Value, amount: int) -> Value:
    if value is None or amount == 0:
        return value
    if value[0] in ('stack', 'below', 'recalled'):
        return value[0], value[1] + amount
    if value[0] == 'number':
        return 'number', (value[1] + amount) & _MASK64
    if value[0] == 'frame' or value == ('entry', FP):
        amount += value[1] if value[0] == 'frame' else 0
        return ('frame', amount) if amount else ('entry', FP)
    if value == ('entry', LR):
        return BEHIND
    return value if value in (SOMEWHERE, CODE, BEHIND) else None


def _sources(word: int) -> tuple[int, ...]:
    """The general registers a data-processing word may read; 31 only where it is the stack pointer."""
    rn, rm, ra = word >> 5 & 31, word >> 16 & 31, word >> 10 & 31
    if word >> 26 & 7 == 4:  # immediate
        family = word >> 23 & 7
        if family == 2:  # add, sub
            return (rn,)
        fields = (rn, rm) if family == 7 else (word & 31,) if family == 5 else (rn,)  # extr; movk
    elif word >> 25 & 7 == 5:
        fields = (rn, rm, ra) if word >> 24 & 31 == 27 else (rn, rm)
        if word >> 21 & 0xff == 0x59:  # add, sub with an extended register
            return tuple(n for n in fields if n != 31 or n == rn)
    else:  # from a system or vector register
        return ()
    return tuple(n for n in fields if n != 31)


def _stored(word: int) -> tuple[int, ...]:
    """The general registers an atomic or exclusive word may store."""
    rs, rt, rt2 = word >> 16 & 31, word & 31, word >> 10 & 31
    fields = (rs, rt, rt | 1, rt2) if word >> 24 & 63 == 8 else (rs,)
    return tuple(n for n in fields if n != 31)


def _moves_general_to_vector(word: int) -> bool:
    return (word & 0x5f20fc00 == 0x1e200000        # fmov, scvtf, ucvtf from a general register
            or word & 0xbfe0fc00 == 0x0e000c00     # dup from a general register
            or word & 0xffe0fc00 == 0x4e001c00)    # ins from a general register


def _write(state: State, base: Value, offset: Optional[int], size: int, value: Value) -> None:
    known = base[0] if base is not None and offset is not None else None
    if is_stack(value) or known != 'stack':
        state.share(value)
    if known == 'number':
        return  # an address of the image, never the stack
    if known == 'frame' or known == 'entry' and base[1] == FP:
        start = offset + (base[1] if known == 'frame' else 0)
        state.frame = span(state.frame, (start, start + size))
        state.fresh = set()  # whether that is far enough above is not known
        return
    if known != 'stack':
        state.expose()
        return
    start = base[1] + offset
    state.reached(start, start + size)
    for k in range(start - 7, start + size):
        if k in state.slots:
            del state.slots[k]
            state.fresh.discard(k)
    if size == 8 and value is not None and state.holds(start):
        state.slots[start] = value
        state.fresh.add(start)


def _read(state: State, base: Value, offset: Optional[int]) -> Value:
    if base is None or base[0] != 'stack' or offset is None:
        return None
    start = base[1] + offset
    value = state.slot(start)
    if value is not None and value[0] in ('entry', 'marked') and state.exposed(start):
        state.assume(SLOTS_KEPT)
    return value


def _place(state: State, effect: Effect, word: int) -> tuple[Value, Optional[int]]:
    """The base and the offset of a load or store. A known number in an index register is an offset."""
    base = state.registers[effect.rn] if effect.rn is not None else None
    if effect.offset is not None or effect.rn is None:
        return base, effect.offset
    register, extend, shift = word >> 16 & 31, word >> 13 & 7, (effect.width.bit_length() - 1) * (word >> 12 & 1)
    index = state.registers[register] if register != 31 else ('number', 0)
    if extend & 3 == 3 and not shift and base is not None and base[0] == 'number':
        base, index = index, base
    if index is None or index[0] != 'number':
        return base, None
    amount = index[1] & (_MASK64 if extend & 1 else _MASK64 >> 32)
    if extend == 6 and amount >> 31:
        amount -= 1 << 32
    amount = amount << shift & _MASK64
    return base, amount - (1 << 64) if amount >> 63 else amount


def _step_base(state: State, effect: Effect, base: Value) -> None:
    if effect.step == 0:
        return
    moved = _plus(base, effect.step) if effect.step is not None else SOMEWHERE if is_stack(base) else None
    if effect.rn == SP:
        _set_sp(state, moved)
    else:
        _set(state, effect.rn, moved)


def _clear(state: State, effect: Effect, value: Value = None) -> None:
    for n in effect.writes:
        state.registers[n] = value
    for n in effect.vector_writes:
        if 8 <= n < 16:
            state.registers[n + 24] = None


def step(state: State, effect: Effect, word: int) -> None:
    """Apply one instruction that neither calls nor ends a path."""
    kind = effect.kind
    if kind == 'none':
        return
    registers = state.registers
    if kind in ('load', 'store'):
        base, place = _place(state, effect, word)
        width = effect.width
        whole = width == 8 and effect.operation != 'structure'  # a register holds these eight bytes in order
        if kind == 'store':
            if effect.vector:
                values = [registers[n + 24] if 8 <= n < 16 else None for n in effect.registers]
            else:
                values = [registers[n] if n != 31 else ('number', 0) for n in effect.registers]
            _step_base(state, effect, base)  # first, so that a push stores above the stack pointer
            for i, value in enumerate(values):
                offset = None if place is None else place + i * width
                if not whole:
                    state.share(value)
                _write(state, base, offset, width, value if whole else None)
            return
        values = [_read(state, base, None if place is None else place + i * width)
                  if whole else None for i in range(len(effect.registers))]
        _clear(state, effect)
        _step_base(state, effect, base)
        for n, value in zip(effect.registers, values):
            if not effect.vector:
                _set(state, n, value)
            elif 8 <= n < 16:
                registers[n + 24] = value
        return
    if kind == 'add':
        value = _plus(registers[effect.rn], effect.value)
        if effect.rd == SP:
            _set_sp(state, value)
        else:
            registers[effect.rd] = value
    elif kind == 'move':
        _set(state, effect.rd, registers[effect.rm] if effect.rm != 31 else ('number', 0))
    elif kind == 'constant':
        _set(state, effect.rd, ('number', effect.value))
    elif kind in ('add_shifted', 'add_extended'):
        _add(state, effect)
    elif kind == 'logical':
        _logical(state, effect)
    elif kind == 'vector':
        if _moves_general_to_vector(word) and word >> 5 & 31 != 31:
            state.share(registers[word >> 5 & 31])
        _clear(state, effect)
    elif kind == 'compute':
        _clear(state, effect, _computed(state, effect, word))
        if effect.writes_sp:
            _set_sp(state, None)
    elif kind == 'update':
        state.share(*(registers[n] for n in _stored(word)))
        _write(state, registers[effect.rn], effect.offset, effect.size, None)
        _clear(state, effect)
    else:
        raise AssertionError(kind)


def _computed(state: State, effect: Effect, word: int) -> Value:
    """What an instruction makes of its operands: a number from known numbers, else what those leave to say."""
    if word & 0xffe00c00 == 0x9a800000:  # csel gives one of two registers
        first, second = (state.registers[n] if n != 31 else ('number', 0) for n in (word >> 5 & 31, word >> 16 & 31))
        return first if first == second else state.made_from(first, second)
    return _calculated(state, effect, word) or state.made_from(*(state.registers[n] for n in _sources(word)))


def _calculated(state: State, effect: Effect, word: int) -> Value:
    """The result of arithmetic on known numbers, from the interpreter of single instructions."""
    known = [value is not None and value[0] == 'number' for value in state.registers[:31]]
    operands = _sources(word)
    if len(effect.writes) != 1 or not operands or not all(n < 31 and known[n] for n in operands):
        return None
    machine = PathState([Known('constant', value[1]) if known[n] else Known('unknown', '')
                         for n, value in enumerate(state.registers[:31])])
    try:
        machine.apply(decode_instruction(word))
    except ModelError:
        return None
    result = machine.registers[effect.writes[0]]
    return ('number', result.value) if result.kind == 'constant' else None


def _only_way(state: State, word: int) -> Optional[bool]:
    """Whether cbz, cbnz, tbz or tbnz on a known number is taken; None where that is not known."""
    value = state.registers[word & 31] if word & 31 != 31 else ('number', 0)
    if value is None or value[0] != 'number' or word >> 25 & 63 not in (26, 27):
        return None
    if word >> 25 & 1:
        zero = not value[1] >> (word >> 31 << 5 | word >> 19 & 31) & 1
    else:
        zero = not value[1] & (_MASK64 if word >> 31 else _MASK64 >> 32)
    return zero != bool(word >> 24 & 1)


def _add(state: State, effect: Effect) -> None:
    extended = effect.kind == 'add_extended'
    left = state.registers[effect.rn] if extended or effect.rn != 31 else ('number', 0)
    right = state.registers[effect.rm] if effect.rm != 31 else ('number', 0)
    subtract = effect.operation == 'sub'
    if not extended and not subtract and not effect.value and left is not None and left[0] == 'number':
        left, right = right, left
    if not extended and right is not None and right[0] == 'number' and left is not None \
            and (left[0] == 'number' or leads_to_stack(left)):
        amount = right[1] << effect.value & _MASK64
        amount = amount - (1 << 64) if amount >> 63 else amount
        value = _plus(left, -amount if subtract else amount)
    elif subtract and left is not None and left[0] in ('stack', 'below') and not leads_to_stack(right):
        value = 'below', left[1]
    else:
        value = state.made_from(left, right)
    if effect.rd != 31:
        state.registers[effect.rd] = value
    elif extended:
        _set_sp(state, value)


def _logical(state: State, effect: Effect) -> None:
    source = state.registers[effect.rn] if effect.rn != 31 else ('number', 0)
    mask, operation = effect.value, effect.operation
    value = state.made_from(source)
    if source is not None:
        if source[0] == 'number':
            value = 'number', {'and': source[1] & mask, 'orr': source[1] | mask, 'eor': source[1] ^ mask}[operation]
        elif operation == 'and' and source[0] in ('stack', 'below'):
            value = 'below', source[1]
        elif operation == 'orr' and mask == MARK and source == ('entry', FP):
            value = MARKED
        elif operation == 'and' and mask == _MASK64 ^ MARK and source == MARKED:
            value = 'entry', FP
    if effect.rd == 31:
        _set_sp(state, value)
    else:
        state.registers[effect.rd] = value


def enter(state: State, callee: Callee) -> None:
    """Apply what a call may do to memory. This holds while the callee runs, and after it."""
    # Arguments, Swift's context registers and what else a callee may read.
    state.share(*(value for value in state.registers[:FP] if leads_to_stack(value)))
    if state.escaped:
        state.expose()
    if callee.frame is not None:
        _write_from_frame(state, *callee.frame)
    if callee.reach is not None:  # the arguments on the stack are the callee's to change
        state.forget(*moved(callee.reach, state.registers[SP]))
    if not callee.shown:
        state.assume(CALLEE_KEEPS)
        state.loose = True


def moved(reach: tuple[int, int], sp: Value) -> tuple[int, int]:
    """A range counted from a stack pointer, counted from the one on entry."""
    if sp is None:
        return -FAR, FAR
    return reach[0] + sp[1] if sp[0] == 'stack' else -FAR, reach[1] + sp[1]


def _write_from_frame(state: State, low: int, high: int) -> None:
    """Forget what a callee may write from `low` to `high` bytes from x29."""
    pointer = state.registers[FP]
    if pointer is not None and pointer[0] == 'stack':
        state.forget(low + pointer[1], high + pointer[1])
    elif pointer is not None and (pointer[0] == 'frame' or pointer == ('entry', FP)):
        base = pointer[1] if pointer[0] == 'frame' else 0
        state.frame = span(state.frame, (low + base, high + base))
        state.fresh = set()
    else:
        state.expose()


def call(state: State, callee: Callee) -> None:
    """Apply a call that returns."""
    enter(state, callee)
    if SP in callee.changes:
        _set_sp(state, None)
    state.escaped, state.given = state.escaped or callee.gives, state.given or callee.gives
    state.hidden = state.hidden or callee.names_code
    state.registers[:19] = [BEHIND if callee.names_code else None] * 19
    state.registers[LR] = BEHIND  # where the call returned to, unless the callee changed it
    for n in callee.changes:
        if n != SP:
            state.registers[cell(n)] = None


# ------------------------------------------------------------------ the whole function

@lru_cache(maxsize=1 << 17)
def _decode_fixed(word: int) -> Optional[Effect]:
    return decode_effect(word)


def decode_body(words: Sequence[int], start: int) -> list[Optional[Effect]]:
    """Describe every word; only branches and adr depend on their address."""
    return [decode_effect(w, start + 4 * i) if w >> 26 & 7 == 5 or w >> 24 & 31 == 16 else _decode_fixed(w)
            for i, w in enumerate(words)]


class Block(NamedTuple):
    end: int                      # index after the last instruction
    successors: tuple[int, ...]   # indices of blocks
    exits: bool                   # control can leave the function at the last instruction
    problem: str                  # why the end cannot be followed, or ''


class Function:
    """One function's instructions, split into blocks.

    `halts` says whether a call to an address never returns. `tables` gives the
    targets of each branch through a register that was resolved to a jump table.
    """

    def __init__(self, words: Sequence[int], start: int, halts: Callable[[int], bool] = lambda target: False,
                 tables: Mapping[int, Sequence[int]] = {}, effects: Optional[list[Optional[Effect]]] = None):
        self.words, self.start, self.end = words, start, start + 4 * len(words)
        self.effects = decode_body(words, start) if effects is None else effects
        self.tables = {index: tuple(sorted({(t - start) // 4 for t in targets})) for index, targets in tables.items()}
        self._halts = halts
        leaders = {0}
        for i, effect in enumerate(self.effects):
            if self._ends_block(effect):
                leaders.add(i + 1)
                if effect is not None and effect.kind in ('branch', 'branch_if') and self.inside(effect.target):
                    leaders.add((effect.target - start) // 4)
                leaders.update(self.tables.get(i, ()))
        ordered = sorted(leaders - {len(words)})
        self.blocks = {first: self._block(first, last)
                       for first, last in zip(ordered, [*ordered[1:], len(words)])}

    @cached_property
    def _predecessors(self) -> dict[int, list[int]]:
        found: dict[int, list[int]] = {first: [] for first in self.blocks}
        for first, block in self.blocks.items():
            for successor in block.successors:
                found[successor].append(first)
        return found

    def inside(self, address: int) -> bool:
        return self.start <= address < self.end

    def _ends_block(self, effect: Optional[Effect]) -> bool:
        return (effect is None or effect.kind in ('branch', 'branch_if', 'branch_register', 'return', 'trap')
                or effect.kind == 'call' and self._halts(effect.target))

    def _block(self, first: int, last: int) -> Block:
        effect = self.effects[last - 1]
        following = (last,) if last < len(self.words) else ()
        lost = '' if following else 'runs_past_end'
        if effect is None:
            return Block(last, (), False, 'unsupported_instruction')
        kind = effect.kind
        if kind == 'trap' or kind == 'call' and self._halts(effect.target):
            return Block(last, (), False, '')
        if kind == 'return':
            return Block(last, (), True, '')
        if kind == 'branch_register':
            return Block(last, self.tables[last - 1], False, '') if last - 1 in self.tables else Block(last, (), True, '')
        if kind in ('branch', 'branch_if'):
            inside = self.inside(effect.target)
            targets = ((effect.target - self.start) // 4,) if inside else ()
            if kind == 'branch':
                return Block(last, targets, not inside, '')
            return Block(last, targets + following, not inside, lost)
        return Block(last, following, False, lost)

    def leading_to(self, blocks: Iterable[int]) -> set[int]:
        """These blocks and all from which control can get to one of them."""
        found = set(blocks)
        pending = list(found)
        while pending:
            for before in self._predecessors[pending.pop()]:
                if before not in found:
                    found.add(before)
                    pending.append(before)
        return found

    def left_over(self) -> list[int]:
        """Indices of the instructions that no branch, table or preceding instruction leads to."""
        pending, seen = [0], {0}
        while pending:
            for successor in self.blocks[pending.pop()].successors:
                if successor not in seen:
                    seen.add(successor)
                    pending.append(successor)
        return [i for first, block in self.blocks.items() if first not in seen for i in range(first, block.end)]

    def always_halts(self) -> bool:
        """Every path ends in a trap or in a call or branch to code that never returns, and one does."""
        pending, seen, halted = [0], {0}, False
        while pending:
            block = self.blocks[pending.pop()]
            effect = self.effects[block.end - 1]
            if block.problem or effect.kind in ('return', 'branch_register'):
                return False
            if block.exits:
                if not self._halts(effect.target):
                    return False
                halted = True
            elif not block.successors:
                halted = True
            for successor in block.successors:
                if successor not in seen:
                    seen.add(successor)
                    pending.append(successor)
        return halted


class Exit(NamedTuple):
    index: int
    sp: Value
    changes: frozenset[int]          # registers of PRESERVED that do not hold the caller's value
    target: Optional[int]            # of a branch, where it is known
    assumed: frozenset[str]          # what these facts rest on
    jumps: bool = False              # through a register, and not back to the caller
    lost: bool = False               # such a jump to an address made from others in a way not followed
    gives: bool = False              # a stack address to the code it goes to
    names_code: bool = False         # its caller may get an address of its own code


class Flow:
    """The state before every instruction that some path reaches.

    `rests_on`: assumptions under which a path was left out, so that every state rests on them.
    Steps count instructions, and also the slots of each state that is copied or
    joined, so that the limit bounds memory and time.
    """

    def __init__(self, function: Function, calls: Callable[[int], Optional[Callee]], step_limit: int = 1 << 20,
                 code: tuple[int, int] = (0, 0)):
        self.function, self._calls = function, calls
        self.steps, self._step_limit = 0, step_limit
        self.rests_on: frozenset[str] = frozenset()
        # What it may write outside its own frame, known once exits() has run: see State.
        self.reach, self.frame, self.loose, self.given = None, None, False, False
        self.formed: set[int] = set()  # addresses of code made from a page and an offset
        self.entries: dict[int, State] = {0: State.at_entry(code)}
        try:
            self._follow()
        except FlowRefusal as refusal:
            refusal.steps = self.steps
            raise

    def _spend(self, steps: int) -> None:
        self.steps += steps
        if self.steps > self._step_limit:
            raise FlowRefusal('cfg_work_limit', 'The function needs too many steps', self.function.start)

    def _follow(self) -> None:
        function = self.function
        pending, queued = [0], {0}
        while pending:
            first = heapq.heappop(pending)
            queued.discard(first)
            block = function.blocks[first]
            self._spend(block.end - first)
            if block.problem:
                raise FlowRefusal(block.problem, 'An instruction is not modeled' if function.effects[block.end - 1] is None
                                  else 'Control runs past the end of the function', function.start + 4 * (block.end - 1))
            self._spend(COPY_STEPS + (len(self.entries[first].slots) >> 1))
            state = self.entries[first].copy()
            for i in self._run(first, block.end, state):
                effect = function.effects[i]
                if effect.writes_sp or effect.kind == 'call':
                    self._spend(len(state.slots) >> 3)  # looking through the slots
            successors = block.successors
            if len(successors) == 2 and function.effects[block.end - 1].kind == 'branch_if':
                taken = _only_way(state, function.words[block.end - 1])
                if taken is not None:
                    successors = successors[:1] if taken else successors[1:]
                    self.rests_on |= state.assumed
            for successor in successors:
                old = self.entries.get(successor)
                if old is None:
                    merged = state  # shared: a state is copied before it is changed
                else:
                    self._spend(1 + (len(old.slots) + len(state.slots) >> 2))
                    merged = join(old, state)
                if merged is not old:
                    self.entries[successor] = merged
                    if successor not in queued:
                        queued.add(successor)
                        heapq.heappush(pending, successor)

    def _run(self, first: int, last: int, state: State) -> Iterator[int]:
        """Yield each index with `state` as it is before that instruction."""
        function = self.function
        for i in range(first, last):
            yield i
            effect = function.effects[i]
            kind = effect.kind
            if kind in ('call', 'call_register'):
                call(state, self._callee(i, state))
            elif kind not in ('branch', 'branch_if', 'branch_register', 'return', 'trap'):
                if kind == 'add' and (page := state.registers[effect.rn]) is not None and page[0] == 'number' \
                        and page[1] and not page[1] & 4095 and state.code[0] <= page[1] + effect.value < state.code[1]:
                    self.formed.add(page[1] + effect.value)
                step(state, effect, function.words[i])

    def _callee(self, index: int, state: State) -> Callee:
        """What the call at an index may do."""
        effect = self.function.effects[index]
        pointer = ('number', effect.target) if effect.kind == 'call' else state.registers[effect.rn]
        if pointer is None or pointer[0] != 'number':
            return UNSEEN if pointer in (CODE, BEHIND) or leads_to_stack(pointer) else CONVENTION
        callee = self._calls(pointer[1])
        if callee is None:
            raise FlowRefusal('cfg_call_target_not_modeled', 'A call goes to no known function or stub',
                              self.function.start + 4 * index)
        return callee

    def enter_call(self, index: int, state: State) -> None:
        """Change the state before a call into the one while the callee runs."""
        enter(state, self._callee(index, state))
        state.registers[LR] = 'number', self.function.start + 4 * index + 4

    def states(self) -> Iterator[tuple[int, Effect, State]]:
        """Every reached instruction with the state before it, which the next step changes."""
        for first in sorted(self.entries):
            state = self.entries[first].copy()
            state.assumed |= self.rests_on
            for i in self._run(first, self.function.blocks[first].end, state):
                yield i, self.function.effects[i], state

    def exits(self) -> Iterator[Exit]:
        function = self.function
        self.reach, self.frame, self.loose, self.given = None, None, False, False
        for first in sorted(self.entries):
            block = function.blocks[first]
            state = self.entries[first].copy()
            state.assumed |= self.rests_on
            for i in self._run(first, block.end, state):
                if block.exits and i == block.end - 1:
                    yield self._exit(i, state)
            self.reach, self.frame = span(self.reach, state.reach), span(self.frame, state.frame)
            self.loose, self.given = self.loose or state.loose, self.given or state.given

    def _exit(self, index: int, state: State) -> Exit:
        effect, held = self.function.effects[index], state.registers[:FP]
        state.given = state.given or any(map(is_outside, held))
        changes = {n for n in PRESERVED if state[n] != entry_value(n)}
        target, jumps, lost, returns = effect.target, False, False, False
        if effect.kind in ('branch_register', 'return'):
            pointer = state.registers[effect.rn]
            returns = pointer == ('entry', LR)
            lost = pointer in (CODE, BEHIND) or leads_to_stack(pointer) or pointer is None and state.hidden
            if pointer is not None and pointer[0] == 'number':
                target = pointer[1]
            jumps = effect.kind == 'branch_register' and not returns or target is not None or lost
            if returns:
                changes.discard(LR)
            elif not jumps:  # a return to an address that is not known
                changes.add(LR)
                returns = True
        return Exit(index, state.registers[SP], frozenset(changes), target, state.assumed, jumps, lost,
                    not returns and (state.escaped or any(map(leads_to_stack, held))),
                    state.hidden or any(v in (BEHIND, ('entry', LR)) for v in held))
