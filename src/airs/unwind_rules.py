"""Where a caller's registers are, from a compact encoding or a DWARF record.

Both formats give the same result: a frame address (a register plus an offset)
and, for each register saved in the frame, its offset from that address. A
register without an entry still holds the caller's value; that is what Apple's
unwinder assumes, not the generic DWARF default. Registers use DWARF numbers:
x19 to x30 are 19 to 30, SP is 31, and d8 to d15 are 72 to 79.

The Swift counterpart is native/Sources/AIRSCore/UnwindRules.swift. Both must
give the results in native/Tests/AIRSCoreTests/Fixtures/unwind-rules.json.
Reads bytes only; does not evaluate DWARF expressions.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

FP, SP = 29, 31
SAVED = frozenset(range(19, 31)) | frozenset(range(72, 80))

MAX_SECTION = 1 << 26
MAX_RECORDS = 1 << 18
MAX_ROWS = 4096         # per record
MAX_STATES = 64         # remembered states per record
MAX_OFFSET = 1 << 31    # bytes, for any one offset


class RuleRefusal(Exception):
    """No rule is given. The code is stable; the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Rule:
    cfa_register: int                     # 29 or 31
    cfa_offset: int
    saved: tuple[tuple[int, int], ...]    # (register, offset from the frame address), by register
    undefined: tuple[int, ...] = ()       # registers the record declares lost


# Compact encodings. Each pair takes the next sixteen bytes below the frame
# record, with the lower-numbered register at the higher address.
_PAIRS = ((0x001, 19), (0x002, 21), (0x004, 23), (0x008, 25), (0x010, 27),
          (0x100, 72), (0x200, 74), (0x400, 76), (0x800, 78))
_COMMON = 0xf0000000    # function start, language data and personality, not recovery


def compact_rule(encoding: int) -> Rule:
    """The rule of a frame or frameless encoding."""
    if type(encoding) is not int or not 0 <= encoding < 1 << 32:
        raise RuleRefusal('invalid_encoding', 'A compact encoding has 32 bits')
    body = encoding & ~_COMMON
    if body == 0:
        raise RuleRefusal('no_rule', 'The encoding gives no rule')
    mode = body & 0x0f000000
    if mode == 0x02000000:
        if body & 0xfff:
            raise RuleRefusal('unsupported_bits', 'A frameless encoding has bits outside its stack size')
        return Rule(SP, (body >> 12 & 0xfff) * 16, ())
    if mode == 0x04000000:
        if body & 0x00fff0e0:
            raise RuleRefusal('unsupported_bits', 'A frame encoding has bits outside its register pairs')
        saved = {FP: -16, 30: -8}
        offset = -24
        for bit, register in _PAIRS:
            if body & bit:
                saved[register], saved[register + 1] = offset, offset - 8
                offset -= 16
        return Rule(FP, 16, tuple(sorted(saved.items())))
    if mode == 0x03000000:
        raise RuleRefusal('dwarf_reference', 'The rule is in a DWARF record')
    raise RuleRefusal('unsupported_mode', 'The encoding mode is not supported')


def dwarf_offset(encoding: int) -> int | None:
    """The __eh_frame offset that a DWARF-mode encoding names, or None."""
    return encoding & 0xffffff if encoding & 0x0f000000 == 0x03000000 else None


def rule_at(rows: tuple[tuple[int, Rule], ...], pc: int) -> Rule | None:
    """The rule in force at an address inside the selected record; None before its first row."""
    index = bisect_right(rows, pc, key=lambda row: row[0])
    return rows[index - 1][1] if index else None


class _Reader:
    def __init__(self, data: bytes, position: int, end: int, code: str):
        self.data, self.position, self.end, self.code = data, position, end, code

    def take(self, size: int) -> bytes:
        if size > self.end - self.position:
            raise RuleRefusal(self.code, 'The bytes end inside a value')
        self.position += size
        return self.data[self.position - size:self.position]

    def fixed(self, size: int) -> int:
        return int.from_bytes(self.take(size), 'little')

    def uleb(self) -> int:
        result = 0
        for shift in range(0, 70, 7):
            byte = self.take(1)[0]
            result |= (byte & 0x7f) << shift
            if byte < 0x80:
                if result >= 1 << 64:
                    break
                return result
        raise RuleRefusal(self.code, 'A variable-length number exceeds 64 bits')


@dataclass(frozen=True)
class _Record:
    cie: int
    start: int
    end: int
    program: int
    limit: int


@dataclass
class _State:
    cfa: tuple[int, int] | None
    saved: dict[int, int]
    undefined: set[int]

    def copy(self) -> _State:
        return _State(self.cfa, dict(self.saved), set(self.undefined))


# Version 1, "zR", code alignment 1, data alignment -8, return address in x30,
# one augmentation byte: 64-bit pointers relative to their own address.
_CIE = b'\x01zR\0\x01\x78\x1e\x01\x10'


class FrameTable:
    """The records of one __eh_frame section.

    Record headers are read at once, because an unreadable one hides the extent
    of the others: any defect there refuses the whole table. A record's program
    is read when it is selected, so one that is not supported refuses only its
    record. A common record's program is read once, whatever its length.
    """

    def __init__(self, section: bytes, address: int):
        code = 'malformed_table'
        if len(section) > MAX_SECTION:
            raise RuleRefusal('table_limit', 'The section is too large')
        if not 0 <= address <= (1 << 64) - 1 - len(section):
            raise RuleRefusal(code, 'The section leaves the address space')
        self._data = bytes(section)
        self._cies: dict[int, _State | RuleRefusal] = {}
        self._records: dict[int, _Record] = {}
        reader = _Reader(self._data, 0, len(section), code)
        count = 0
        while reader.position < reader.end:
            offset = reader.position
            length = reader.fixed(4)
            if length == 0:
                if any(self._data[reader.position:]):
                    raise RuleRefusal(code, 'Bytes follow the end marker')
                break
            count += 1
            if count > MAX_RECORDS:
                raise RuleRefusal('table_limit', 'The section has too many records')
            if length < 4 or length > reader.end - reader.position:
                raise RuleRefusal(code, 'A record leaves the section or uses 64-bit DWARF')
            end = reader.position + length
            body = _Reader(self._data, reader.position, end, code)
            reader.position = end
            pointer = body.fixed(4)
            if pointer == 0:
                if body.take(min(len(_CIE), end - body.position)) != _CIE:
                    raise RuleRefusal('unsupported_table', 'A common record has another layout')
                self._cies[offset] = self._common((body.position, end))
                continue
            cie = offset + 4 - pointer
            if cie not in self._cies:
                raise RuleRefusal(code, 'A record names no earlier common record')
            field = address + body.position
            displacement = int.from_bytes(body.take(8), 'little', signed=True)
            start, size = field + displacement, body.fixed(8)
            if start < 0 or size == 0 or start + size >= 1 << 64 or start % 4 or size % 4:
                raise RuleRefusal(code, 'A record has an invalid address range')
            if body.uleb():
                raise RuleRefusal('unsupported_table', 'A record has augmentation data')
            self._records[offset] = _Record(cie, start, start + size, body.position, end)
        self._overlapping = self._find_overlaps()

    def _common(self, span: tuple[int, int]) -> _State | RuleRefusal:
        state = _State(None, {}, set())
        try:
            self._run(span, state, None, 0, 0)
        except RuleRefusal as refusal:
            return RuleRefusal(refusal.code, str(refusal))  # without the traceback
        return state

    def _find_overlaps(self) -> set[int]:
        # A linker can leave copies of a record. One with the same range, the same common
        # state and the same program but for its padding says nothing new and is no overlap.
        common = {offset: state.code if isinstance(state, RuleRefusal) else
                  (state.cfa, tuple(sorted(state.saved.items())), tuple(sorted(state.undefined)))
                  for offset, state in self._cies.items()}
        repeats: dict[tuple, list[int]] = {}
        for offset, record in self._records.items():
            program = self._data[record.program:record.limit].rstrip(b'\0')
            repeats.setdefault((record.start, record.end, common[record.cie], program), []).append(offset)
        found: set[int] = set()
        furthest = None
        for (start, end, _, _), offsets in sorted(repeats.items(), key=lambda item: (*item[0][:2], item[1][0])):
            if furthest is not None and start < furthest[0]:
                found.update(furthest[1])
                found.update(offsets)
            if furthest is None or end > furthest[0]:
                furthest = end, offsets
        return found

    def length(self, offset: int) -> int:
        """Bytes of the program of the record at offset; 0 where there is none."""
        record = self._records.get(offset)
        return 0 if record is None else record.limit - record.program

    def rows(self, offset: int, start: int, end: int) -> tuple[tuple[int, Rule], ...]:
        """Rules by first address, for the record at offset covering exactly [start, end)."""
        record = self._records.get(offset)
        if record is None:
            raise RuleRefusal('no_record', 'No function record starts at this offset')
        if offset in self._overlapping:
            raise RuleRefusal('overlapping_records', 'Another record covers part of the same range')
        if (record.start, record.end) != (start, end):
            raise RuleRefusal('extent_mismatch', 'The record does not cover exactly this function')
        initial = self._cies[record.cie]
        if isinstance(initial, RuleRefusal):
            raise RuleRefusal(initial.code, str(initial))
        return self._run((record.program, record.limit), initial.copy(), initial, start, end)

    def _run(self, span: tuple[int, int], state: _State, initial: _State | None,
             pc: int, end: int) -> tuple[tuple[int, Rule], ...]:
        """Run a whole program. initial is None for a common record's own program."""
        code = 'malformed_program'
        reader = _Reader(self._data, *span, code)
        rows: list[tuple[int, Rule]] = []
        remembered: list[_State] = []

        def finish() -> None:
            if state.cfa is None:
                raise RuleRefusal('no_frame_address', 'No frame address is defined')
            if len(rows) == MAX_ROWS:
                raise RuleRefusal('program_limit', 'The record has too many rows')
            rows.append((pc, Rule(*state.cfa, tuple(sorted(state.saved.items())), tuple(sorted(state.undefined)))))

        def register(number: int) -> int:
            if number not in SAVED:
                raise RuleRefusal('unsupported_register', f'Register {number} is not x19 to x30 or d8 to d15')
            state.saved.pop(number, None)
            state.undefined.discard(number)
            return number

        def base(number: int) -> int:
            if number not in (FP, SP):
                raise RuleRefusal('unsupported_register', f'Register {number} cannot hold the frame address')
            return number

        def bounded(value: int) -> int:
            if value > MAX_OFFSET:
                raise RuleRefusal('offset_limit', 'An offset is too large')
            return value

        while reader.position < reader.end:
            opcode = reader.take(1)[0]
            family, low = opcode & 0xc0, opcode & 0x3f
            if initial is None and (family in (0x40, 0xc0) or opcode in (2, 3, 4, 6, 10, 11)):
                raise RuleRefusal(code, 'A common record cannot move or restore')
            if family == 0x40 or opcode in (2, 3, 4):
                delta = low if family else reader.fixed(1 << (opcode - 2))
                if delta == 0 or delta % 4 or delta > end - pc:
                    raise RuleRefusal(code, 'An advance is empty, unaligned or outside the function')
                finish()
                pc += delta
            elif family == 0x80 or opcode == 5:
                number = low if family else reader.uleb()
                offset = reader.uleb()
                number = register(number)
                state.saved[number] = -bounded(8 * offset)
            elif family == 0xc0 or opcode == 6:
                assert initial is not None
                number = register(low if family else reader.uleb())
                if number in initial.saved:
                    state.saved[number] = initial.saved[number]
                if number in initial.undefined:
                    state.undefined.add(number)
            elif opcode == 0:
                pass
            elif opcode == 7:
                state.undefined.add(register(reader.uleb()))
            elif opcode == 8:
                register(reader.uleb())
            elif opcode == 10:
                if len(remembered) == MAX_STATES:
                    raise RuleRefusal('program_limit', 'Too many states are remembered')
                remembered.append(state.copy())
            elif opcode == 11:
                if not remembered:
                    raise RuleRefusal(code, 'No state is remembered')
                state = remembered.pop()
            elif opcode == 12:
                number, offset = reader.uleb(), reader.uleb()
                state.cfa = base(number), bounded(offset)
            elif opcode in (13, 14):
                value = reader.uleb()
                if state.cfa is None:
                    raise RuleRefusal('no_frame_address', 'No frame address is defined')
                state.cfa = (base(value), state.cfa[1]) if opcode == 13 else (state.cfa[0], bounded(value))
            else:
                raise RuleRefusal('unsupported_opcode', f'Opcode {opcode:#x} is not supported')
        if initial is not None:
            finish()
        return tuple(rows)
