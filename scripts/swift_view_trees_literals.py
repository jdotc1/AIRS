#!/usr/bin/env python3
"""The literal Swift strings that a function passes to its calls, read from a stripped image.

`Literals.text(call, register)` says which `String` the two registers from `register` hold at the
call at `call`, or why that is not known. A row of text means: the code passes this `String` here.
It does not say that the `String` is shown, nor that the call runs. Whether the callee takes a
`String` or a `LocalizedStringKey` in these registers is for the caller of this module to know.

The control flow and the calls are those of the address flow of the static data reader, which is
not changed: this module only follows the words that form constants. Nothing is loaded or run.
"""
from __future__ import annotations

import bisect
import importlib.util
from pathlib import Path
import sys


def _load():
    name = "swift_static_data_reference"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


D = _load()
WIDE = (1 << 64) - 1
IMMORTAL_LARGE = 0x80  # the high byte of the object word of a string literal
FORMED_LIMIT = 64  # the most instructions that may form one constant


def bit_mask(word: int):
    """The value of the bitmask immediate of a logical instruction, or None where it is reserved."""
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
    return element & (WIDE if wide else 0xFFFFFFFF)


def restored_registers(flow, number) -> set:
    """Of x19 to x28, what a function saves in a frame of its own and loads back: it moves `sp`,
    stores the register from `sp` or `x29` before it writes it, and loads it from one of them."""
    written, stored, loaded, framed = set(), set(), set(), False
    for index in range(flow.starts[number], flow.ends[number]):
        word, effect = flow.words[index], flow.ops[index][1]
        if flow.ops[index][0] == D.REFUSED:  # it could write any of them, or the frame
            return set()
        framed = framed or bool(effect and effect.writes_sp)
        pair = word & 0xFC000000 == 0xA8000000  # STP, LDP of two X registers
        single = word & 0xFFC00000 in (0xF9000000, 0xF9400000) or word & 0xFFA00000 == 0xF8000000
        if (pair or single) and word >> 5 & 31 in (29, 31):
            registers = (word & 31, word >> 10 & 31) if pair else (word & 31,)
            if word >> 22 & 1:
                loaded.update(registers)
            else:
                stored.update(set(registers) - written)
        written.update(flow.ops[index][2])
    return stored & loaded & set(range(19, 29)) if framed else set()


def ended_into(flow, target, straight=False):
    """The number of the function at `target` and of each one that it ends into by `B`; with
    `straight`, only as long as the function has no other branch, return or trap."""
    seen = set()
    while (number := flow.function.get(target)) is not None and number not in seen:
        seen.add(number)
        yield number
        ops = flow.ops[flow.starts[number]:flow.ends[number]]
        if not ops or ops[-1][0] != D.B or straight and any(
                op[0] in (D.B, D.COND, D.BR, D.RET, D.TRAP) for op in ops[:-1]):
            break
        target = ops[-1][3]


def refused_below(flow, target) -> bool:
    """Whether the function at `target`, or one that it ends into by `B`, holds a word of unknown
    effect."""
    return any(flow.summary(number)[2] for number in ended_into(flow, target))


def lost_registers(flow, target) -> set:
    """Of x19 to x28, what a call of a function of the image does not keep. The compiler's outliner
    makes functions under no calling convention at -Osize: what one writes and does not save is lost,
    and so is what a function writes that such a straight one branches to."""
    lost = set(range(19, 29)) if refused_below(flow, target) else set()
    for number in ended_into(flow, target, straight=True):
        lost.update(flow.summary(number)[0])
    return lost


def loses_frame(flow, target) -> bool:
    """Whether a call of a function of the image can write the frame of its caller without being given
    an address in it: the function, or one that it ends into as above, stores at `sp` and never moves
    `sp`, or holds a refused word."""
    return refused_below(flow, target) or any(
        flow.summary(number)[1] for number in ended_into(flow, target, straight=True))


class ConstantFlow(D.Flow):
    """The flow of the static data reader, with a register that a constant is formed in held as
    ('k', value, addresses of the words that form it). Two paths keep a value only when the same
    words form it on both."""

    def step(self, state, op, place, facts):
        word = self.words[(place - self.base) // 4]
        rd, rn, rm, wide = word & 31, word >> 5 & 31, word >> 16 & 31, word >> 31
        regs = state.regs
        formed = None  # ('k', value, places), or 'unknown', for the instructions read here
        if word & 0x1F800000 == 0x12800000 and word >> 29 & 3 != 1:  # MOVN, MOVZ, MOVK
            kind, shift = word >> 29 & 3, 16 * (word >> 21 & 3)
            part = (word >> 5 & 0xFFFF) << shift
            if kind == 0:
                formed = ('k', ~part, ())
            elif kind == 2:
                formed = ('k', part, ())
            else:
                old = regs.get(rd)
                formed = ('k', old[1] & ~(0xFFFF << shift) | part, old[2]) if old and old[0] == 'k' else 'unknown'
        elif word & 0x9F000000 == 0x90000000 or word & 0x9F000000 == 0x10000000:  # ADRP, ADR
            value = (word >> 29 & 3) | (word >> 5 & 0x7FFFF) << 2
            value -= (value & 1 << 20) << 1
            value = (place & ~0xFFF) + (value << 12) if word >> 31 else place + value
            formed, wide = ('k', value, ()), 1
        elif word & 0x3F800000 == 0x11000000:  # ADD, SUB of an immediate, flags not set
            source = regs.get(rn)
            if source and source[0] == 'k' and rn != 31:
                number = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
                formed = ('k', source[1] - number if word >> 30 & 1 else source[1] + number, source[2])
        elif word & 0x7F800000 == 0x32000000:  # ORR of an immediate
            number = bit_mask(word)
            source = ('k', 0, ()) if rn == 31 else regs.get(rn)
            formed = ('k', source[1] | number, source[2]) \
                if number is not None and source and source[0] == 'k' else 'unknown'
        elif word & 0x7FE0FC00 == 0x2A000000:  # ORR of two registers: a copy, when one is zero
            first = ('k', 0, ()) if rn == 31 else regs.get(rn)
            second = ('k', 0, ()) if rm == 31 else regs.get(rm)
            if first and second and first[0] == second[0] == 'k':
                formed = ('k', first[1] | second[1], tuple(sorted(set(first[2]) | set(second[2]))))
        if formed is None:
            return super().step(state, op, place, facts)
        if rd != 31:
            regs.pop(rd, None)
            if formed != 'unknown':
                value = formed[1] & (WIDE if wide else 0xFFFFFFFF)
                places = set(formed[2]) | {place}
                if len(places) <= FORMED_LIMIT:
                    state.set(rd, ('k', value, tuple(sorted(places))))

    def is_zero(self, value) -> bool:
        return super().is_zero(value) or bool(value) and value[:2] == ('k', 0)

    def call(self, state, target, place, facts, depth=0):
        literal = None
        if target is not None and self.symbol_of(target) == D.STRING_LITERAL:
            literal = tuple(state.regs.get(r) for r in range(3))
        if not depth:
            held = {r: v for r, v in state.regs.items() if v[0] in ('k', 's0', 's1')}
            before = self.seen.get(place)
            self.seen[place] = held if before is None else {r: v for r, v in before.items() if held.get(r) == v}
        number = None if target is None else self.function.get(target)
        kept = {} if number is None else {r: state.regs.get(r) for r in restored_registers(self, number)}
        body = None if number is None else self.short(target)
        if body is not None and self.ops[body[-1]][0] == D.B:  # what it goes on to runs after its loads
            for register in lost_registers(self, self.ops[body[-1]][3]):
                kept.pop(register, None)
        super().call(state, target, place, facts, depth)
        for register, value in kept.items():  # reading a short one through does not follow its frame
            state.regs.pop(register, None)
            if value is not None:
                state.set(register, value)
        if number is not None and (body is None or depth >= D.SHORT_DEPTH or refused_below(self, target)):
            for register in lost_registers(self, target):  # a short one has been read through
                state.regs.pop(register, None)
            if self.is_zero(state.regs.get(21)):
                del state.regs[21]
            if loses_frame(self, target):
                state.slots.clear()
        if literal and all(value and value[0] == 'k' for value in literal[:2]):
            # The result is the String: its two words stand for (address, count, isASCII).
            # -Onone reloads the ASCII flag from the frame; the bytes decide it then.
            address, count = literal[0][1], literal[1][1]
            ascii_ = literal[2][1] if literal[2] and literal[2][0] == 'k' else None
            places = tuple(sorted({place}.union(*(value[2] for value in literal if value and value[0] == 'k'))))
            for half, register in (('s0', 0), ('s1', 1)):
                state.set(register, (half, (address, count, ascii_), places))


class Literals:
    """`section(address, length)` gives the bytes of a range that lies in one section that is not
    written, and None for any other range."""

    def __init__(self, base, words, starts, data=frozenset(), section=lambda address, length: None,
                 symbol_of=lambda target: None, bound_of=lambda slot: None):
        self.flow = ConstantFlow(base, words, starts, data, symbol_of, bound_of)
        self.base, self.starts, self.section = base, list(starts), section
        self.done: dict = {}  # number of a function: (reason it is not read, or None)

    @classmethod
    def from_image(cls, image: bytes):
        reader = D.Reader(image)
        declined, words, starts, data = reader.functions()
        if declined:
            raise D.Declined(declined) if hasattr(D, 'Declined') else ValueError(declined)

        def section(address, length):
            strings = reader.strings  # (start, end, writable); the strings are no data place
            if strings and strings[0] <= address and address + length <= strings[1]:
                writable = strings[2]
            else:
                place = reader.place(address, length)
                writable = place is None or place.writable
            if writable or not reader.image.mapped(address, length):
                return None
            return reader.image.read(address, length)

        return cls(reader.code[0], words, starts, data, section, reader.stub_symbol, reader.bound_symbol)

    def _refusal(self, number):
        """Why no constant of a function is stated, or None. A `BR`, or a block that no direct
        branch leads to, could bring other values to a call than the flow sees."""
        flow = self.flow
        first, end = flow.starts[number], flow.ends[number]
        reached, pending = set(), [first]
        while pending:
            index = pending.pop()
            while first <= index < end and index not in reached:
                reached.add(index)
                op = flow.ops[index]
                if op[0] == D.BR:
                    return 'indirectBranch'
                if op[0] in (D.B, D.COND) and self.base + 4 * first <= op[3] < self.base + 4 * end:
                    pending.append((op[3] - self.base) // 4)
                if op[0] in (D.B, D.RET, D.TRAP, D.DATA):
                    break
                index += 1
        # Words behind a return or a trap that nothing branches to are padding only if they trap or do nothing.
        if any(flow.words[i] != 0xD503201F and flow.ops[i][0] not in (D.TRAP, D.DATA)
               for i in range(first, end) if i not in reached):
            return 'unreachedCode'
        return None

    def _number(self, call):
        index = (call - self.base) // 4
        number = bisect.bisect_right(self.flow.starts, index) - 1
        if number < 0 or index >= self.flow.ends[number]:
            number = None
        if number is not None and number not in self.done:
            self.flow.seen = {}
            self.done[number] = self._refusal(number), None
            if self.done[number][0] is None:
                self.flow.follow(number)
                self.done[number] = None, self.flow.seen
        return number

    def calls(self, function: int) -> list:
        """The addresses of the calls of the function that starts at `function` and that are read."""
        number = self._number(function)
        return [] if number is None or self.done[number][1] is None else sorted(self.done[number][1])

    def text(self, call: int, register: int) -> dict:
        """The `String` in the registers `register` and `register` + 1 at the call at `call`."""
        def unknown(reason):
            return {'state': 'unknown', 'reason': reason}

        number = self._number(call)
        if number is None:
            return unknown('noCall')
        refusal, seen = self.done[number]
        if refusal:
            return unknown(refusal)
        if call not in seen:
            return unknown('noCall')
        first, second = seen[call].get(register), seen[call].get(register + 1)
        if first is None or second is None:
            return unknown('notConstant')
        low, high = first[1], second[1]
        evidence = [hex(a) for a in sorted(set(first[2]) | set(second[2]))]
        if first[0] != 'k' or second[0] != 'k':
            if (first[0], second[0]) != ('s0', 's1') or first[1:] != second[1:]:
                return unknown('notConstant')
            address, count, flag = low
            stored = self.section(address, count + 1) if count < 1 << 20 and flag in (None, 0, 1) else None
            if stored is None:
                return unknown('notInAConstantSection')
            if stored[count] or 0 in stored[:count]:
                return unknown('notTerminatedAtCount')
            data = stored[:count]
            ascii_ = all(byte < 128 for byte in data) if flag is None else bool(flag)
            return self._decode(data, ascii_, 'initializer', evidence + [hex(address)])
        top = high >> 56
        if top >> 4 in (0xE, 0xA):  # a small string: immortal and small, with or without ASCII
            count = top & 15
            raw = low.to_bytes(8, 'little') + high.to_bytes(8, 'little')[:7]
            if any(raw[count:]):
                return unknown('unusedBytesNotZero')
            data, form, ascii_ = raw[:count], 'small', top >> 4 == 0xE
        elif top == IMMORTAL_LARGE:
            count, flags = low & (1 << 48) - 1, low >> 48
            # ASCII is bit 15, NFC bit 14, natively stored bit 13, tail allocated bit 12.
            ascii_, normal = bool(flags & 0x8000), bool(flags & 0x4000)
            if flags & 0x2FFF or not flags & 0x1000 or ascii_ and not normal:
                return unknown('flags')
            if count <= 15:
                return unknown('count')
            address = (high & (1 << 56) - 1) + 32
            stored = self.section(address, count + 1)
            if stored is None:
                return unknown('notInAConstantSection')
            if stored[count] or 0 in stored[:count]:
                return unknown('notTerminatedAtCount')
            data, form = stored[:count], 'large'
            evidence.append(hex(address))
        else:
            return unknown('notAString')
        return self._decode(data, ascii_, form, evidence)

    @staticmethod
    def _decode(data, ascii_, form, evidence):
        def unknown(reason):
            return {'state': 'unknown', 'reason': reason}

        if ascii_ != all(byte < 128 for byte in data):
            return unknown('asciiFlag')
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            return unknown('notUtf8')
        return {'state': 'text', 'text': text, 'form': form, 'evidence': evidence}
