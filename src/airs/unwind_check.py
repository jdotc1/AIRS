"""Compare each function's unwind rule with what its instructions do.

unwind_flow.py follows one function. This module gives it what lies outside the
function (calls that never return, jump tables, and which registers a function of
the same image does not give back), chooses the points to check from the
instructions alone, and applies the rule of unwind_rules.py at each of them.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable, Iterable, NamedTuple, Optional, Sequence

from .arm64_effects import Effect
from .macho_stubs import StubTable
from .no_return import never_returns
from .types import FunctionRange, MachOImage, UnwindEntry
from .unwind_flow import (CONVENTION, UNSEEN, FP, LR, MARK, MARKED, PRESERVED, SLOTS_KEPT, SP, Callee, Exit, Flow, FlowRefusal,
                          Function, State, Value, decode_body, entry_value, is_stack, moved, span)
from .unwind_rules import FrameTable, Rule, RuleRefusal, compact_rule, dwarf_offset, rule_at

SWIFT_ERROR = 'swift_error_register'
POINT_REACHED = 'point_is_reached'
CALL_SITES, BODY = 'synchronous_call_sites', 'modeled_leaf_body'
TABLE_WINDOW = 32           # instructions before a branch that can form its table
MAX_TABLE = 1024            # entries
STUB_LENGTH = 8             # instructions
ENDS = ('branch', 'branch_if', 'branch_register', 'return', 'trap')


# ------------------------------------------------------------------ jump tables

class TableUse(NamedTuple):
    """A branch to anchor + (entry << shift), where the entry is read from a table of the image."""

    index: int
    anchor: int
    table: int
    width: int
    signed: bool
    shift: int
    count: Optional[int]     # entries, where the code checks the index
    straight: int = 0        # no other path may enter after this index and up to the branch
    called: bool = False     # a call between `straight` and the branch may change the entry read
    holds: tuple[tuple[int, int, int], ...] = ()  # (index, register, value) that must hold on every path


def _definition(effects: Sequence[Optional[Effect]], before: int, register: int, first: int) -> Optional[int]:
    for i in range(before - 1, first - 1, -1):
        if effects[i] is not None and register in effects[i].writes:
            return i
    return None


def _constant(effects: Sequence[Optional[Effect]], before: int, register: int, first: int) -> Optional[tuple[int, int]]:
    """(value, index of its first instruction) of adr, or adrp and add, or None."""
    amount = 0
    while (i := _definition(effects, before, register, first)) is not None:
        effect = effects[i]
        if effect.kind == 'constant':
            return effect.value + amount, i
        if effect.kind != 'add' or effect.rn == SP:
            return None
        amount, register, before = amount + effect.value, effect.rn, i
    return None


def find_table(effects: Sequence[Optional[Effect]], words: Sequence[int], index: int) -> Optional[TableUse]:
    """Recognize the instructions of a table branch, all in the straight line before it."""
    first = max(0, index - TABLE_WINDOW)
    add = _definition(effects, index, effects[index].rn, first)
    if add is None or effects[add].kind != 'add_shifted' or effects[add].operation == 'sub':
        return None
    sides = [(effects[add].rn, effects[add].rm, effects[add].value)]
    if effects[add].value == 0:
        sides.append((effects[add].rm, effects[add].rn, 0))
    for anchor_register, entry_register, shift in sides:
        load = _definition(effects, add, entry_register, first)
        if load is None:
            continue
        effect, word = effects[load], words[load]
        opc = word >> 22 & 3
        if effect.kind != 'load' or effect.vector or effect.offset is not None or effect.rn in (None, SP) \
                or effect.width not in (1, 2, 4) or opc not in (1, 2) or effect.width > 1 and not word >> 12 & 1:
            continue
        table = _constant(effects, load, effect.rn, first)
        anchor = _constant(effects, add, anchor_register, first)
        if table is None or anchor is None:
            continue
        begin = min(table[1], anchor[1])
        if any(e is None or e.kind in ('branch', 'branch_register', 'return', 'trap') for e in effects[begin:index]):
            continue
        count, compare = _index_count(effects, words, load, word >> 16 & 31, first)
        straight = load if count is None else compare
        return TableUse(index, anchor[0], table[0], effect.width, opc == 2, shift, count, straight,
                        any(e is None or e.kind in ('call', 'call_register') for e in effects[straight:index]),
                        ((load, effect.rn, table[0]), (add, anchor_register, anchor[0])))
    return None


def _index_count(effects: Sequence[Optional[Effect]], words: Sequence[int], load: int, register: int,
                 first: int) -> tuple[Optional[int], int]:
    """How many values an index can have, from `cmp index, #n` and `b.hi` or `b.hs` just before its use, and where."""
    defined = _definition(effects, load, register, first)
    for i in range(load - 1, max(first, defined + 1 if defined is not None else first), -1):
        compare, branch = words[i - 1], words[i]
        if branch & 0xff00000e == 0x54000008 or branch & 0xff00000f == 0x54000002:
            narrow = not compare >> 31
            if compare & 0x7fc0001f == 0x7100001f and compare >> 5 & 31 == register \
                    and not (narrow and (defined is None or words[defined] >> 31)):
                return (compare >> 10 & 0xfff) + (branch & 15 == 8), i - 1
            break
    return None, load


def table_entries(use: TableUse, objects: Sequence[int],
                  read: Callable[[int, int], bytes]) -> Optional[tuple[int, list[int]]]:
    """How many entries a table may have, and where each that could be read leads. None for a table that is too large.

    Without a bounds check (a switch over a Swift enum has none) the table ends at
    the next address that code of the image refers to, at the latest.
    """
    size = MAX_TABLE if use.count is None else use.count
    if size > MAX_TABLE:
        return None
    if use.count is None:
        following = bisect_right(objects, use.table)
        if following < len(objects):
            size = min(size, (objects[following] - use.table + use.width - 1) // use.width)
    data = read(use.table, size * use.width)
    return size, [use.anchor + (int.from_bytes(data[i:i + use.width], 'little', signed=use.signed) << use.shift)
                  for i in range(0, len(data) - use.width + 1, use.width)]


def table_places(use: TableUse, entries: Optional[tuple[int, list[int]]], function: FunctionRange,
                 set_up_end: int) -> Optional[tuple[int, ...]]:
    """The different targets of a table, or None when not all of them are known or one is outside the function.

    Without a bounds check, entries that lead nowhere in the function are passed
    over: they are data after the table, or stand for a case that cannot occur.
    An entry too many can only add a path, which can make facts unknown. One that
    leads into the set-up is not understood.
    """
    if entries is None:
        return None
    size, targets = entries
    inside = [target for target in targets if target % 4 == 0 and function.start <= target < function.end]
    if len(inside) < size and use.count is not None or len(inside) == MAX_TABLE and use.count is None:
        return None
    found = tuple(dict.fromkeys(inside))
    return found if found and min(found) >= function.start + 4 * set_up_end else None


def formed_addresses(effects: Sequence[Optional[Effect]], words: Sequence[int]) -> Iterable[tuple[int, int]]:
    """(index, address) for each address that adr, or adrp with a later add, puts into a register within straight code."""
    pages: dict[int, int] = {}
    for i, effect in enumerate(effects):
        if effect is None or effect.kind in ('branch', 'branch_register', 'return', 'trap'):
            pages.clear()
            continue
        value, page = None, False
        if effect.kind == 'constant' and words[i] >> 24 & 31 == 16:
            value, page = effect.value, bool(words[i] >> 31)
        elif effect.kind == 'add' and effect.rn in pages:
            value = pages[effect.rn] + effect.value
        elif effect.kind in ('call', 'call_register'):
            pages.clear()
        for register in effect.writes:
            pages.pop(register, None)
        if value is not None:
            pages[effect.rd] = value
            if not page:
                yield i, value


# ------------------------------------------------------------------ points to check

def _saves(effect: Effect, state: State) -> bool:
    """Whether an instruction stores a register of the caller in the frame, which ends where SP was on entry."""
    if effect.kind != 'store' or effect.offset is None:
        return False
    base, sp = state.registers[effect.rn], state.registers[SP]
    if sp is None or base is None or base[0] != 'stack' and base != sp:
        return False
    start, bottom = base[1] + effect.offset, sp[1] + (effect.step or 0 if effect.writes_sp else 0)
    return bottom <= start < 0 and any(
        (state.registers[n + 24] == entry_value(n + 64) if 8 <= n < 16 else False) if effect.vector
        else 19 <= n < 31 and state.registers[n] in (entry_value(n), MARKED) for n in effect.registers)


def _sets_up(effect: Effect, state: State, framed: bool) -> bool:
    """Whether an instruction makes the frame or saves a register of the caller. `framed`: x29 has been set."""
    if _saves(effect, state):
        return True
    if FP in effect.writes and effect.kind in ('add', 'move', 'logical'):
        return not framed and not (effect.kind == 'logical' and state.registers[FP] == MARKED)
    if effect.writes_sp:
        moved = effect.value if effect.kind == 'add' and effect.rn == SP else effect.step
        return moved is None or moved < 0 or effect.kind not in ('add', 'load', 'store')
    return False


def _set_up_end(effects: Sequence[Optional[Effect]]) -> int:
    """Index after the last instruction of the entry block that changes SP or x29."""
    end = 0
    for i, effect in enumerate(effects):
        if effect is None or effect.kind in ENDS:
            break
        if effect.writes_sp or FP in effect.writes:
            end = i + 1
    return end


class Points(NamedTuple):
    scope: str
    indices: frozenset[int]


def points_to_check(flow: Flow) -> Points:
    """Every reached call; without calls, the instructions between set-up and tear-down.

    Tear-down is the code that has given x29 back or raised the stack pointer above
    the frame and from which control only leaves the function. Code that changes
    them for a while, puts something else into x29, or never leaves, is part of the
    body. In a function with x29 as its frame pointer, the frame begins where x29
    was set or the last register saved; what is pushed later may go again.
    """
    calls, frames, last_set_up, last_save, prefix = set(), {}, -1, -1, True
    later_set_up = framed = False
    for i, effect, state in flow.states():
        if effect.kind in ('call', 'call_register'):
            calls.add(i)
        prefix = prefix and i == len(frames)
        frames[i] = state.registers[SP], state.registers[FP]
        if _sets_up(effect, state, framed):
            framed = framed or FP in effect.writes and effect.kind in ('add', 'move')
            if prefix:
                last_set_up = i
                last_save = last_save if effect.writes_sp and not _saves(effect, state) else i
            else:
                later_set_up = True
        if effect.kind in ENDS:
            prefix = False
    if calls:
        return Points(CALL_SITES, frozenset(calls))
    if later_set_up and last_set_up < 0:  # the instructions before it have another frame
        raise FlowRefusal('set_up_after_branch', 'The frame is made after a branch', flow.function.start)
    body = frames.get(last_set_up + 1)
    if body is None or body[0] is None:
        return Points(BODY, frozenset())

    framed = is_stack(body[1])
    top = (frames[last_save + 1][0] if framed else None) or body[0]
    given_back = {i for i, (_, fp) in frames.items() if framed and fp == entry_value(FP)}
    raised = {i for i, (sp, _) in frames.items() if sp is not None and sp[1] > top[1]}
    function = flow.function
    placed = frames.keys() - given_back - raised - set(range(last_set_up + 1))
    last_placed = {first: max((i for i in range(first, block.end) if i in placed), default=-1)
                   for first, block in function.blocks.items()}
    before_body = function.leading_to(first for first, last in last_placed.items() if last >= 0)
    before_exit = function.leading_to(first for first, block in function.blocks.items() if block.exits)
    points = frozenset(
        i for first, block in function.blocks.items() for i in range(max(first, last_set_up + 1), block.end)
        if i in frames and (i <= last_placed[first] or first not in before_exit
                            or any(successor in before_body for successor in block.successors)))
    for i in sorted(raised - given_back - points):
        effect = function.effects[i]
        if i > last_set_up and frames[i][0][1] < 0 and not (
                effect.kind == 'none' or effect.kind in ENDS or effect.writes_sp
                or effect.kind == 'load' and effect.rn == SP):
            raise FlowRefusal('release_not_clear', 'Part of the frame is released before the function goes on',
                              function.start + 4 * i)
    return Points(BODY, points)


# ------------------------------------------------------------------ registers Swift does not preserve

def sets_async_mark(effects: Sequence[Optional[Effect]]) -> bool:
    """Whether the entry block sets bit 60 of the caller's x29, as a Swift async function with a frame does."""
    for effect in effects:
        if effect is None or effect.kind in ENDS or FP in effect.writes:
            return (effect is not None and effect.kind == 'logical' and effect.operation == 'orr'
                    and effect.rn == effect.rd == FP and effect.value == MARK)
    return False


def resumes_parent(effects: Sequence[Optional[Effect]]) -> bool:
    """Whether the whole function loads the resume function of its async context, x22 + 8, and jumps to it."""
    last = len(effects) - 1
    if last < 1 or any(e is None or e.kind in ENDS or e.kind in ('call', 'call_register') for e in effects[:last]) \
            or effects[last] is None or effects[last].kind != 'branch_register':
        return False
    load = _definition(effects, last, effects[last].rn, 0)
    if load is None or _definition(effects, load, 22, 0) is not None:
        return False
    effect = effects[load]
    return (effect.kind == 'load' and not effect.vector and effect.width == 8 and effect.rn == 22
            and effect.offset is not None and effects[last].rn in effect.registers
            and effect.offset + 8 * effect.registers.index(effects[last].rn) == 8)


def tests_error(words: Sequence[int], effects: Sequence[Optional[Effect]], call: int) -> bool:
    """Whether the code after a call branches on x21 being zero before anything changes it."""
    for i in range(call + 1, min(len(words), call + 9)):
        effect = effects[i]
        if words[i] & 0xfe00001f == 0xb4000015:  # cbz or cbnz x21
            return True
        if effect is None or 21 in effect.writes or effect.kind in ENDS or effect.kind in ('call', 'call_register'):
            return False
    return False


def saved_in_set_up(flow: Flow, register: int) -> bool:
    """Whether the function saves the caller's register the way it saves those its rule restores.

    That is: before the frame is complete, or together with another of them, or in a
    function that makes no frame. The compiler puts a copy it needs for itself
    elsewhere. x22 alone, in the slot below the frame record, is the async context.
    """
    function = flow.function
    completes = [effect is not None and (
        effect.kind == 'add' and effect.rn == SP and (effect.rd == FP or effect.rd == SP and effect.value < 0)
        or effect.kind == 'store' and effect.rn == SP and effect.step is not None and effect.step < 0)
        for effect in function.effects]
    frame = any(effect is not None and effect.kind == 'add' and effect.rn == SP and effect.rd == FP
                for effect in function.effects)
    before_complete = set()  # indices from which the rest of the block completes the frame
    for first, block in function.blocks.items():
        last = max((i for i in range(first, block.end) if completes[i]), default=-1)
        before_complete.update(range(first, last + 1))
    for i, effect, state in flow.states():
        if effect.kind == 'store' and not effect.vector and register in effect.registers \
                and state.registers[register] == entry_value(register) and is_stack(state.registers[effect.rn]):
            together = any(n != register and 19 <= n < 31 and state.registers[n] in (entry_value(n), MARKED)
                           for n in effect.registers)
            if together or not (register == 22 and frame) and (not frame or i in before_complete):
                return True
    return False


# ------------------------------------------------------------------ one function against its rule

class Mismatch(NamedTuple):
    address: int
    register: int
    value: Value
    assumed: frozenset[str]     # what the value rests on


class Conclusion(NamedTuple):
    verdict: str                # agreement, inconsistency or unresolved
    reason: str                 # why unresolved, or ''
    assumed: frozenset[str]     # what the verdict rests on, by name
    mismatch: Optional[Mismatch] = None


@dataclass
class Check:
    """What the comparison found; `refusal` says why there was none."""

    scope: str = 'metadata_only'
    addresses: tuple[int, ...] = ()
    certain: int = 0                                           # the last instruction every call executes
    given_back: frozenset[int] = frozenset()                   # registers the function restores at every exit
    given_back_assumed: frozenset[str] = frozenset()           # what that rests on
    different: list[Mismatch] = field(default_factory=list)   # a known value that is not the caller's
    unknown: list[Mismatch] = field(default_factory=list)
    left_out: dict[int, str] = field(default_factory=dict)     # registers Swift does not preserve here, and why
    assumed: frozenset[str] = frozenset()
    marked_frame: bool = False
    refusal: str = ''
    refused_at: Optional[int] = None
    steps: int = 0

    def conclude(self) -> Conclusion:
        """A known wrong value is an inconsistency; an unknown one never becomes a verdict.

        The function must itself restore the register before it returns. One that
        does not (code with its own convention, or code that never returns) does
        not promise its caller the value, so the rule cannot be blamed for it.
        """
        if self.refusal:
            return Conclusion('unresolved', self.refusal, frozenset())
        different = [m for m in self.different if m.register in self.given_back]
        if different:
            def assumed(mismatch: Mismatch) -> frozenset[str]:
                return mismatch.assumed | self.given_back_assumed | (
                    {POINT_REACHED} if mismatch.address > self.certain else frozenset())

            shown = min(different, key=lambda m: (len(assumed(m)), m.address, m.register))
            return Conclusion('inconsistency', '', assumed(shown), shown)
        if self.unknown:
            return Conclusion('unresolved', 'unknown_recovery_value', frozenset(), self.unknown[0])
        if self.different:
            return Conclusion('unresolved', 'register_not_given_back', frozenset(), self.different[0])
        return Conclusion('agreement', '', self.assumed)


def recover(rule: Rule, state: State) -> dict[int, tuple[Value, bool]]:
    """What the rule gives the caller: per register, the value and whether it rests on SLOTS_KEPT."""
    base = state.registers[rule.cfa_register]
    exact = base[1] + rule.cfa_offset if base is not None and base[0] == 'stack' else None
    found: dict[int, tuple[Value, bool]] = {n: (state[n], False) for n in PRESERVED}
    found[SP] = (None if exact is None else ('stack', exact)), False
    for number, offset in rule.saved:
        value = None if exact is None else state.slot(exact + offset)
        found[number] = value, value is not None and state.exposed(exact + offset)
    for number in rule.undefined:
        found[number] = None, False
    return found


# ------------------------------------------------------------------ the image

class _WorkLimit(Exception):
    pass


class ImageCheck:
    """All functions of one ARM64 image, followed together.

    `checks` has one Check per function. `work_limit` bounds the instructions
    followed in total; above it `exhausted` is set and no function has a result, because what one
    function gives back is known only once all have been followed.
    """

    def __init__(self, image: MachOImage, entries: Sequence[UnwindEntry], stubs: StubTable,
                 frames: FrameTable | RuleRefusal | None, work_limit: int = 1 << 24):
        self.image, self.entries, self.frames = image, entries, frames
        self._work = work_limit
        self._entry_starts = [entry.start for entry in entries]
        self.functions = {function.start: function for function in image.functions}
        self._stubs = {address: stub.symbol for address, stub in stubs.attributed.items()} if stubs.complete else {}
        self._code = [s for s in image.sections if s.segment == '__TEXT' and s.flags & 0x80000400]
        self._code_range = min((s.address for s in self._code), default=0), max((s.end for s in self._code), default=0)
        self._constants = [s for s in image.sections if s.segment == '__TEXT']
        self._entered_inside: set[int] = set()  # functions with a place in their middle that other code goes to or names
        self._own_places: dict[int, int] = {}   # index of an instruction that forms such an address in its own function
        self._thunks: dict[int, Optional[Callee | int]] = {}
        self._bodies: dict[int, tuple[Sequence[int], list[Optional[Effect]]]] = {}
        self._graphs: dict[int, Function] = {}
        self._halting = {address for address, symbol in self._stubs.items() if never_returns(symbol)}
        self._summaries: dict[int, Callee] = {}
        self.checks: dict[int, Check] = {}
        self.exits: dict[int, tuple[Exit, ...]] = {}
        self.refused: dict[int, FlowRefusal] = {}
        self.exhausted = False
        self._rows: tuple = (), ()  # the DWARF record read last and the function it was read for; its rows
        self._following = 0  # the function being followed
        self._pending: deque[int] = deque()  # functions to follow
        self._queued: set[int] = set()
        if image.architecture != 'arm64':  # arm64e signs return addresses, which is not modeled
            self.checks = {start: Check(refusal='unsupported_architecture') for start in self.functions}
            return
        self._swift = any(s.segment == '__TEXT' and s.name.startswith('__swift5_') for s in image.sections)
        try:
            self._read_bodies()
            self._find_halting()
            self._follow_all()
            self._leave_out_swift_registers()
        except _WorkLimit:
            self.exhausted = True
            self.checks = {start: Check(refusal='cfg_work_limit') for start in self._bodies}
        for start in self.functions:
            self.checks.setdefault(start, Check(refusal='no_code'))

    def _charge(self, amount: int) -> None:
        self._work -= amount
        if self._work < 0:
            raise _WorkLimit

    # The instructions of every function

    def _read_bodies(self) -> None:
        uses: dict[int, tuple[list[TableUse], set[int]]] = {}
        for start, function in self.functions.items():
            if function.size % 4 or not any(s.address <= start and function.end <= s.end for s in self._code):
                continue
            data = self.image.bytes_at(start, function.size)
            words = [int.from_bytes(data[i:i + 4], 'little') for i in range(0, len(data), 4)]
            effects = decode_body(words, start)
            self._bodies[start] = words, effects
            found = [find_table(effects, words, i) for i, effect in enumerate(effects)
                     if effect is not None and effect.kind == 'branch_register']
            entered = {(effect.target - start) // 4 for effect in effects
                       if effect is not None and effect.kind in ('branch', 'branch_if')}
            uses[start] = [use for use in found if use is not None], entered
        formed = {start: list(formed_addresses(effects, words)) for start, (words, effects) in self._bodies.items()}
        objects = sorted({address for found in formed.values() for _, address in found})
        self._tables: dict[int, dict[int, tuple[int, ...]]] = {}
        self._table_uses: dict[int, list[TableUse]] = {}
        self._lost_tables: dict[int, set[int]] = {}  # branches by a table of which not all places are known
        leading_out: set[int] = set()
        for start, (group, entered) in uses.items():
            if not group:
                continue
            words, effects = self._bodies[start]
            set_up_end, places, read = _set_up_end(effects), len(words), {}
            for use in group:
                self._charge(MAX_TABLE if use.count is None else min(use.count, MAX_TABLE))
                function, entries = self.functions[start], table_entries(use, objects, self._constant_bytes)
                targets = table_places(use, entries, function, set_up_end)
                if entries:
                    leading_out.update(place for place in entries[1] if not function.start <= place < function.end)
                places -= len(targets or ())
                read[use] = None if places < 0 else targets  # together no more places than the function has instructions
            entered |= {(target - start) // 4 for targets in read.values() for target in targets or ()}
            for use, targets in read.items():
                if targets is None or use.called or not entered.isdisjoint(range(use.straight + 1, use.index + 1)):
                    self._lost_tables.setdefault(start, set()).add(use.index)
                else:
                    self._tables.setdefault(start, {})[use.index] = targets
                    self._table_uses.setdefault(start, []).append(use)
        for start, found in formed.items():
            parts = {address for use in uses[start][0] for address in (use.anchor, use.table)}
            for i, address in found:
                if address not in parts:
                    self._name_place(start, i, address)
        for address in leading_out:
            self._name_place(-1, 0, address)

    def _name_place(self, start: int, index: int, address: int) -> Optional[int]:
        """Note an address that code forms, if it lies in the middle of a function. The function, if it is another."""
        function = self._function_at(address)
        if function is None or function.start == address or address % 4 or function.start not in self._bodies:
            return None
        if function.start == start:
            self._own_places.setdefault(start, index)
            return None
        self._entered_inside.add(function.start)
        return function.start

    def _constant_bytes(self, address: int, size: int) -> bytes:
        """The bytes at an address, as many of them as its section has."""
        section = next((s for s in self._constants if s.address <= address < s.end), None)
        return (section and self.image.bytes_at(address, min(size, section.end - address))) or b''

    # Functions that never return

    def _graph(self, start: int) -> Function:
        words, effects = self._bodies[start]
        return Function(words, start, self._halting.__contains__, self._tables.get(start, {}), effects)

    def _find_halting(self) -> None:
        callers = defaultdict(set)
        for start, (_, effects) in self._bodies.items():
            for effect in effects:
                if effect is not None and effect.target is not None \
                        and not start < effect.target < self.functions[start].end:
                    callers[effect.target].add(start)
        self._callers = callers
        self._entered_inside |= {function.start for target in callers if target not in self.functions
                                 and (function := self._function_at(target)) is not None}
        pending, queued = deque(self._bodies), set(self._bodies)
        while pending:
            start = pending.popleft()
            queued.discard(start)
            self._charge(len(self._bodies[start][0]))
            self._graphs[start] = graph = self._graph(start)
            if start not in self._halting and graph.always_halts():
                self._halting.add(start)
                for caller in callers[start]:
                    if caller not in queued:
                        queued.add(caller)
                        pending.append(caller)

    # What a call may change

    def _thunk(self, address: int) -> Optional[Callee | int]:
        """Code outside every function that only forms or loads an address and jumps to it.

        The address where it is known, CONVENTION where it is loaded, None for any other code.
        """
        if address not in self._thunks:
            self._thunks[address] = self._read_thunk(address)
        return self._thunks[address]

    def _read_thunk(self, address: int) -> Optional[Callee | int]:
        section = next((s for s in self._code if s.address <= address < s.end), None)
        if section is None or address % 4 or self._function_at(address) is not None:
            return None
        count = min(STUB_LENGTH, (section.end - address) // 4)
        data = self.image.bytes_at(address, 4 * count)
        effects = decode_body([int.from_bytes(data[4 * i:4 * i + 4], 'little') for i in range(count)], address)
        for i, effect in enumerate(effects):
            if effect is None:
                return None
            if effect.kind == 'branch_register':
                formed = _definition(effects, i, effect.rn, 0)
                if formed is not None and effects[formed].kind == 'load':
                    return CONVENTION
                constant = _constant(effects, i, effect.rn, 0)
                return constant and constant[0]
            if effect.kind not in ('none', 'constant', 'add', 'load', 'move') or effect.writes_sp or effect.vector \
                    or any(n > 17 for n in effect.writes):
                return None
        return None

    def _function_at(self, address: int) -> Optional[FunctionRange]:
        starts = self.image.functions
        i = bisect_right(starts, address, key=lambda function: function.start) - 1
        return starts[i] if i >= 0 and address < starts[i].end else None

    def _callee(self, target: int) -> Optional[Callee]:
        """What a call of the function being followed may change; None if it goes into the middle of a function."""
        if target not in self.functions and target not in self._stubs:
            thunk = self._thunk(target)
            if isinstance(thunk, Callee):
                return thunk
            target = target if thunk is None else thunk
        if target in self._bodies:
            self._callers[target].add(self._following)
            return self._summaries.get(target, CONVENTION)
        if target in self._stubs:
            return CONVENTION
        function = self._function_at(target)
        if function is None or function.start == target:
            return UNSEEN
        if function.start not in self._entered_inside and function.start != self._following:
            self._entered_inside.add(function.start)
            self._queue(function.start)
        return None

    # The fixed point over all functions

    def _follow_all(self) -> None:
        """Start from the calling convention and take back what a callee is seen to break, until nothing changes."""
        for start in self._bodies:
            self._queue(start)
        while self._pending:
            start = self._following = self._pending.popleft()
            self._queued.discard(start)
            flow, summary = self._follow(start)
            old = self._summaries.get(start, CONVENTION)
            summary = Callee(old.changes | summary.changes, span(old.reach, summary.reach),
                             old.shown and summary.shown, span(old.frame, summary.frame),
                             old.gives or summary.gives, old.names_code or summary.names_code)
            if flow is not None:
                self.checks[start] = self._check(self.functions[start], flow)
            if summary != old:
                self._summaries[start] = summary
                for caller in self._callers[start]:
                    self._queue(caller)

    def _queue(self, start: int) -> None:
        if start in self._bodies and start not in self._queued:
            self._queued.add(start)
            self._pending.append(start)

    def _flow(self, start: int) -> Flow:
        self._following = start
        flow = Flow(self._graphs[start], self._callee, min(self._work, 1 << 20), self._code_range)
        self._charge(flow.steps)
        return flow

    def _follow(self, start: int) -> tuple[Optional[Flow], Callee]:
        try:
            if start in self._entered_inside:
                raise FlowRefusal('entered_inside', 'Other code branches into the middle of the function', start)
            flow = self._flow(start)
            exits = tuple(flow.exits())
            self._admit_branches(flow, exits)
        except FlowRefusal as refusal:
            self._charge(refusal.steps)
            self.refused[start] = refusal
            self.checks[start] = Check(refusal=refusal.code, refused_at=refusal.address)
            return None, UNSEEN
        for address in flow.formed:
            if (other := self._name_place(start, 0, address)) is not None and other not in self.refused:
                self._queue(other)
        self.exits[start] = exits
        changes, reach, frame = set(), flow.reach, flow.frame
        shown, gives = not flow.loose and not flow.rests_on, flow.given
        for leaving in exits:
            changes |= leaving.changes
            shown = shown and not leaving.assumed and not leaving.gives and not leaving.lost
            if leaving.target is not None:
                callee = self._callee(leaving.target)
                if callee is None:
                    shown = False
                else:
                    changes |= callee.changes
                    shown, gives = shown and callee.shown, gives or callee.gives
                    if callee.frame is not None:
                        frame = span(frame, callee.frame)
                        shown = shown and FP not in leaving.changes
                    if callee.reach is not None:
                        low, high = moved(callee.reach, leaving.sp)
                        reach = span(reach, (max(low, 0), high)) if high > 0 else reach
        return flow, Callee(frozenset(changes - {LR}), reach, shown and LR not in changes, frame, gives,
                            any(leaving.names_code for leaving in exits))

    def _admit_branches(self, flow: Flow, exits: Sequence[Exit]) -> None:
        """Refuse a branch that may lead to code of the function that was not followed.

        A branch through a register is a tail call only where the function has given
        back every register, its address does not lie inside and is not made from the
        address of code in a way not followed, and no code is left over that it could
        lead to. In Swift, x20 and x22 may differ, and an async function may leave
        arguments below its entry stack pointer. A table whose end is not in the
        instructions must account for all the code too, and the addresses it was read
        with must hold on every path. A function that forms an address in its own
        middle for anything but such a table may go there in a way not seen.
        """
        function = flow.function
        left_over = any(function.effects[i] is None or function.effects[i].kind != 'trap' for i in function.left_over())
        free = {20, 22, SP} if self._swift else set()
        doubtful = [leaving.index for leaving in exits if leaving.jumps
                    and (left_over or leaving.lost or leaving.changes - free
                         or leaving.sp is None or leaving.sp[0] != 'stack'
                         or leaving.target is not None and function.inside(leaving.target)
                         or leaving.index in self._lost_tables.get(function.start, ()))]
        if function.start in self._own_places:
            doubtful.append(self._own_places[function.start])
        tables = self._table_uses.get(function.start, ())
        if left_over:
            doubtful += [use.index for use in tables if use.count is None]
        if tables:
            needed = defaultdict(list)
            for use in tables:
                for i, register, value in use.holds:
                    needed[i].append((use.index, register, value))
            for i, _, state in flow.states():
                for index, register, value in needed.get(i, ()):
                    flow.rests_on |= state.assumed
                    if state.registers[register] != ('number', value):
                        doubtful.append(index)
        if doubtful:
            raise FlowRefusal('branch_target_not_known', 'A branch through a register was not resolved',
                              function.start + 4 * min(doubtful))

    # The comparison

    def _check(self, function: FunctionRange, flow: Flow) -> Check:
        check = Check(steps=flow.steps)
        effects = flow.function.effects
        exits = self.exits[function.start]
        if exits:
            check.given_back = frozenset(PRESERVED).difference(*(leaving.changes for leaving in exits))
            check.given_back_assumed = flow.rests_on.union(*(leaving.assumed for leaving in exits))
        check.certain = function.start + 4 * next(
            i for i, effect in enumerate(effects) if effect.kind in ENDS or effect.kind in ('call', 'call_register'))
        try:
            points = points_to_check(flow)
            check.scope = points.scope
            if not points.indices:
                raise FlowRefusal('no_supported_observation', 'No instruction to check', function.start)
            self.rule(function, function.start)  # a finding is described by it, also where nothing is compared with it
            assumed: set[str] = set()
            for i, effect, state in flow.states():
                if i in points.indices:
                    if effect.kind in ('call', 'call_register'):
                        flow.enter_call(i, state)
                    self._compare(function, function.start + 4 * i, state, check, assumed)
            check.addresses = tuple(function.start + 4 * i for i in sorted(points.indices))
            check.assumed = frozenset(assumed)
        except FlowRefusal as refusal:
            check.refusal, check.refused_at = refusal.code, refusal.address
        except RuleRefusal as refusal:
            check.refusal, check.refused_at = refusal.code, function.start
        return check

    def rule(self, function: FunctionRange, address: int) -> Rule:
        i = bisect_right(self._entry_starts, address) - 1
        if i < 0 or address >= self.entries[i].end:
            raise RuleRefusal('no_rule', 'No unwind entry covers the instruction')
        encoding = self.entries[i].encoding
        offset = dwarf_offset(encoding)
        if offset is None:
            return compact_rule(encoding)
        if not isinstance(self.frames, FrameTable):
            raise self.frames or RuleRefusal('no_record', 'The image has no __eh_frame section')
        wanted = offset, function.start, function.end
        if self._rows[0] != wanted:
            self._charge(self.frames.length(offset))
            self._rows = wanted, self.frames.rows(*wanted)
        found = rule_at(self._rows[1], address)
        if found is None:
            raise RuleRefusal('no_record', 'The record has no row for the instruction')
        return found

    def _compare(self, function: FunctionRange, address: int, state: State, check: Check, assumed: set[str]) -> None:
        found = recover(self.rule(function, address), state)
        assumed |= state.assumed
        for number in PRESERVED:
            value, exposed = found[number]
            rests_on = state.assumed | {SLOTS_KEPT} if exposed else state.assumed
            assumed |= rests_on
            if value == entry_value(number):
                continue
            if number == FP and value == MARKED:
                check.marked_frame = True
            elif value is None or value[0] not in ('entry', 'stack', 'number', 'marked'):
                check.unknown.append(Mismatch(address, number, value, rests_on))
            else:
                check.different.append(Mismatch(address, number, value, rests_on))

    # Registers that Swift does not preserve

    def _leave_out_swift_registers(self) -> None:
        """Set aside x20 and x22 of async functions and x21 of functions that can throw, only with evidence."""
        open_checks = {start: registers for start, check in self.checks.items() if not check.refusal
                       and (registers := {m.register for m in (*check.different, *check.unknown)})
                       and registers <= {20, 21, 22}}
        if not self._swift or not open_checks:
            return
        shown = self._shown_errors({start for start, registers in open_checks.items() if registers == {21}})
        for start, registers in open_checks.items():
            effects, check = self._bodies[start][1], self.checks[start]
            if registers == {21}:
                reason = 'swift_error_shown' if start in shown else 'swift_error_assumed'
            elif 21 not in registers and (sets_async_mark(effects) or resumes_parent(effects)):
                reason = 'swift_async'
            else:
                continue
            flow = self._flow(start)
            if any(saved_in_set_up(flow, register) for register in registers):
                continue
            check.left_out = {register: reason for register in sorted(registers)}
            check.different.clear()
            check.unknown.clear()
            if reason == 'swift_error_assumed':
                check.assumed |= {SWIFT_ERROR}

    def _shown_errors(self, functions: set[int]) -> set[int]:
        """Those of the functions of which a caller is seen to expect a Swift error in x21.

        It tests x21 right after the call, and before it x21 held zero, for no error,
        or what the caller itself got in it. A variable of its own shows nothing.
        """
        shown: set[int] = set()
        for start, (words, effects) in self._bodies.items() if functions else ():
            calls = {i for i, effect in enumerate(effects) if effect is not None and effect.kind == 'call'
                     and effect.target in functions and tests_error(words, effects, i)}
            if not calls or start in self.refused:
                continue
            shown |= {effect.target for i, effect, state in self._flow(start).states()
                      if i in calls and state.registers[21] in (('number', 0), entry_value(21))}
        return shown
