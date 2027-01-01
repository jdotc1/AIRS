#!/usr/bin/env python3
"""What the code stores into the box that a closure takes as its context, read from a stripped image.

`Captures.box(call, register)` follows the straight run of code that allocates the box held in
`register` at the call at `call`; `Captures.values(box, types)` states for each capture what is
stored into it. A value is stated only when all of this holds, and is otherwise unknown:

- The allocation and the call are in one straight run: no branch, and no branch target, stands
  between, so every path to the call ran this `swift_allocObject` and the same stores. A conditional
  branch to a trap (an overflow check) does not end the run: nothing comes back from it.
- Every instruction between the two is one that this module models. Another one ends the reading.
- Each byte of the field is stored exactly once between allocation and call.
- The pointer to the box does not leave the function's registers and frame before the call: it is
  not stored into other memory, and no other call takes it, or takes an address in the frame while
  the frame holds it. Retains and releases may stand between: they change the counts in the header
  of the object, not the captures. Any other call that is given neither cannot write the box.
- Offsets follow from types of proven size and alignment, and end at the first other type; with all
  sizes known, they must add up to the size that the code allocates.

A call to a function of the image that is one straight block, which is what the compiler's outliner
makes at -Osize (a shared allocation, a shared run of moves or stores, under no calling convention),
is read through with the same registers. Such a function that cannot be read ends the reading.
A function with branches keeps what the literal reader says that it keeps (§8.5).
A constant of 16 bytes that is loaded from the text segment is split into its words.

A value says what the code stores. It does not say that the closure runs, or what a capture holds
later. A closure whose context is a single reference has no box and is not stated here.
Nothing is loaded or run.
"""
from __future__ import annotations

from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import swift_view_trees_literals as L  # noqa: E402

D = L.D
WIDE = (1 << 64) - 1
ALLOCATION = 'swift_allocObject'
# These change reference counts only. The first four give their argument back.
RETAINS = ('swift_retain', 'objc_retain', 'swift_unknownObjectRetain', 'swift_bridgeObjectRetain',
           'swift_release', 'objc_release', 'swift_unknownObjectRelease', 'swift_bridgeObjectRelease')
ARGUMENTS = (*range(9), 20)
# Size and alignment of the fixed standard types.
FIXED = {**{f'Swift.{n}': (8, 8) for n in ('Int', 'UInt', 'Int64', 'UInt64', 'Double')},
         **{f'Swift.{n}': (4, 4) for n in ('Int32', 'UInt32', 'Float')},
         **{f'Swift.{n}': (2, 2) for n in ('Int16', 'UInt16')},
         **{f'Swift.{n}': (1, 1) for n in ('Int8', 'UInt8', 'Bool')},
         'CoreGraphics.CGFloat': (8, 8), 'CoreFoundation.CGFloat': (8, 8), 'Swift.String': (16, 8),
         'Builtin.NativeObject': (8, 8)}
# (mask, bits) of the data processing that only writes its first register: ADD and SUB of registers,
# logical operations on registers, AND and EOR of an immediate, bit fields, selects.
COMPUTES = ((0x1F000000, 0x0B000000), (0x1F000000, 0x0A000000), (0x1F800000, 0x12000000),
            (0x1F800000, 0x13000000), (0x1FE00000, 0x1A800000), (0x1F800000, 0x11000000))


def text_segment(image: bytes) -> tuple:
    """(start, end) of `__TEXT` of a thin 64-bit image; (0, 0) when it is not found."""
    try:
        at = 32
        for _ in range(struct.unpack_from('<I', image, 16)[0]):
            command, size = struct.unpack_from('<2I', image, at)
            if command == 0x19 and image[at + 8:at + 24].rstrip(b'\0') == b'__TEXT':
                start, length = struct.unpack_from('<2Q', image, at + 24)
                return start, start + length
            at += size
    except struct.error:
        pass
    return 0, 0


def signed(value, bits):
    return value - ((value >> bits - 1 & 1) << bits)


class Lost(Exception):
    """An instruction that is not modelled."""


class Run:
    """Registers, frame and new objects along one straight run of instructions."""

    def __init__(self, entry: bool, constant=lambda address, length: None):
        self.constant = constant  # the bytes at an address of a section that nothing writes
        self.vector: dict = {}    # SIMD registers whose bytes are known
        self.regs = {r: ('arg', r) for r in ARGUMENTS} if entry else {}
        self.regs[31] = ('sp', 0)
        self.frame: dict = {}     # offset: (width, value)
        self.boxes: dict = {}     # place of the allocation: its record
        self.frame_address_out = False

    def get(self, register, zero=True):
        if register == 31 and zero:
            return ('k', 0)
        return self.regs.get(register)

    def set(self, register, value, wide=1, sp=False):
        if register == 31 and not sp:
            return
        if value and value[0] in ('k', 'a') and not wide:
            value = (value[0], value[1] & 0xFFFFFFFF)
        elif value and value[0] in ('box', 'sp') and not wide:
            value = None
        self.regs.pop(register, None)
        if value is not None:
            self.regs[register] = value

    def held(self, value, reason):
        """A pointer to a new object leaves what is followed."""
        if value and value[0] == 'box':
            self.boxes[value[1]].setdefault('escaped', reason)
        if value and value[0] == 'sp':
            self.frame_address_out = True

    def store(self, base, offset, width, value, place):
        if base and base[0] == 'box':
            box, at = self.boxes[base[1]], base[2] + offset
            box['writes'].append((at, width, value, place))
            self.held(value, 'storedInAnObject')
        elif base and base[0] == 'sp':
            at = base[1] + offset
            for other in [o for o, (w, _) in self.frame.items() if o < at + width and at < o + w]:
                del self.frame[other]
            self.frame[at] = (width, value)
        else:
            self.held(value, 'storedElsewhere')

    def load(self, base, offset, width):
        if base and base[0] == 'sp':
            found = self.frame.get(base[1] + offset)
            return found[1] if found and found[0] == width else None
        if base and base[0] == 'arg':
            return ('field', base[1], offset, width)
        return None

    def unseen(self, base, offset, width, simd):
        """A load takes a pointer out of the frame, and its register is not followed."""
        for at, (size, value) in list(self.frame.items()):
            if at < base[1] + offset + width and base[1] + offset < at + size \
                    and (simd or (at, size) != (base[1] + offset, width)):
                self.held(value, 'computedWith')

    def memory(self, load, base, offset, width, register, simd, place):
        if load:
            if base and base[0] == 'sp':
                self.unseen(base, offset, width, simd)
            if not simd:
                self.set(register, self.load(base, offset, width))
                return
            self.vector.pop(register, None)
            if base and base[0] in ('a', 'k'):
                held = self.constant(base[1] + offset, width)
                if held is not None:
                    self.vector[register] = held
        elif simd and register in self.vector:
            raw = self.vector[register][:width].ljust(width, b'\0')
            for at in range(0, width, 8):
                part = raw[at:at + 8]
                self.store(base, offset + at, len(part), ('k', int.from_bytes(part, 'little')), place)
        else:
            value = None if simd else self.get(register)
            if value and value[0] in ('box', 'sp') and width != 8:
                value = None
            self.store(base, offset, width, value, place)

    def step(self, word, place):
        rd, rn, rm, wide = word & 31, word >> 5 & 31, word >> 16 & 31, word >> 31
        if word & 0xFFFFF01F == 0xD503201F:  # hints: NOP, PACIBSP, BTI
            return
        if word & 0x1F800000 == 0x12800000 and word >> 29 & 3 != 1:  # MOVN, MOVZ, MOVK
            kind, shift = word >> 29 & 3, 16 * (word >> 21 & 3)
            part, old = (word >> 5 & 0xFFFF) << shift, self.regs.get(rd)
            if kind == 3:
                value = ('k', old[1] & ~(0xFFFF << shift) | part) if old and old[0] == 'k' else None
            else:
                value = ('k', (~part if kind == 0 else part) & WIDE)
            self.set(rd, value, wide)
        elif word & 0x1F000000 == 0x10000000:  # ADR, ADRP
            offset = signed((word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3, 21)
            self.set(rd, ('a', (place & ~0xFFF) + (offset << 12) if word >> 31 else place + offset))
        elif word & 0x3F800000 == 0x11000000:  # ADD, SUB of an immediate
            source = self.get(rn, zero=False)
            number = (word >> 10 & 0xFFF) << (12 if word >> 22 & 1 else 0)
            number = -number if word >> 30 & 1 else number
            value = None
            if source and source[0] in ('k', 'a', 'sp'):
                value = (source[0], source[1] + number if source[0] == 'sp' else source[1] + number & WIDE)
            elif source and source[0] == 'box':
                value = ('box', source[1], source[2] + number)
            elif source and number == 0:
                value = source
            self.held(None if value else source, 'computedWith')
            self.set(rd, value, wide, sp=True)
        elif word & 0x7F800000 == 0x32000000:  # ORR of an immediate
            number, source = L.bit_mask(word), self.get(rn)
            known = number is not None and source and source[0] in ('k', 'a')
            self.held(None if known else source, 'computedWith')
            self.set(rd, ('k', source[1] | number) if known else None, wide, sp=True)
        elif word & 0x7FE0FC00 == 0x2A000000:  # ORR of two registers
            first, second = self.get(rn), self.get(rm)
            value = second if rn == 31 else first if rm == 31 else None
            if value is None and first and second and first[0] in 'ka' and second[0] in 'ka':
                value = ('k', first[1] | second[1])
            if value is None:
                self.held(first, 'computedWith')
                self.held(second, 'computedWith')
            self.set(rd, value, wide)
        elif word & 0x3B000000 == 0x39000000 or word & 0x3B200000 == 0x38000000:  # one register
            size, opc, simd = word >> 30, word >> 22 & 3, word >> 26 & 1
            width = 16 if simd and opc & 2 else 1 << size
            load = opc & 1 if simd else opc != 0
            base, mode = self.get(rn, zero=False), None
            if word & 0x01000000:
                offset = (word >> 10 & 0xFFF) * width
            else:
                mode, offset = word >> 10 & 3, signed(word >> 12 & 0x1FF, 9)
                if mode == 2:
                    raise Lost
            self.memory(load, base, 0 if mode == 1 else offset, width, rd, simd, place)
            if mode in (1, 3):
                self.set(rn, (base[0], base[1] + offset) if base and base[0] == 'sp' else None, sp=True)
        elif word & 0x3B200C00 == 0x38200800:  # one register, at a register offset
            opc, simd = word >> 22 & 3, word >> 26 & 1
            for register in (rn, rm):
                value = self.regs.get(register)
                self.held(value if register != 31 else None, 'computedWith')
            framed = any(v and v[0] == 'sp' for v in (self.regs.get(rn), self.regs.get(rm)))
            for _, kept in list(self.frame.values()) if framed else ():  # it can be any of them
                self.held(kept, 'computedWith')
            if not (opc & 1 if simd else opc):  # a store to a place that is not followed
                if not simd:
                    self.held(self.get(rd), 'storedElsewhere')
                if framed:
                    self.frame.clear()
            else:
                if simd:
                    self.vector.pop(rd, None)
                else:
                    self.set(rd, None)
        elif word & 0x7F36FC00 == 0x1E260000:  # FMOV to a general register
            self.set(rd, None)
        elif word & 0x3A000000 == 0x28000000 and word >> 23 & 7 in (1, 2, 3):  # a pair
            opc, simd, mode, load = word >> 30, word >> 26 & 1, word >> 23 & 7, word >> 22 & 1
            if opc == 3 or not simd and opc == 1:
                raise Lost
            width = 4 << opc if simd else 4 << (opc >> 1)
            offset, base = signed(word >> 15 & 0x7F, 7) * width, self.get(rn, zero=False)
            at = 0 if mode == 1 else offset
            for i, register in enumerate((rd, word >> 10 & 31)):
                self.memory(load, base, at + i * width, width, register, simd, place)
            if mode in (1, 3):
                self.set(rn, (base[0], base[1] + offset) if base and base[0] == 'sp' else None, sp=True)
        elif word & 0x9FF80400 == 0x0F000400:  # MOVI, MVNI and their like: only zero is followed
            self.vector.pop(rd, None)
            if word & 0x000703E0 == 0 and word >> 12 & 15 == 14:
                self.vector[rd] = bytes(16)
        elif any(word & mask == bits for mask, bits in COMPUTES):
            # Arithmetic, a mask, a shift, a select: the result is not followed.
            for register in (rn, rm) if word & 0x0E000000 == 0x0A000000 else (rn,):
                self.held(self.regs.get(register) if register != 31 else None, 'computedWith')
            self.set(rd, None)
        elif word & 0xFFFFC000 == 0xDAC10000:  # PACIA and its like: a signed address stays that address
            value = self.regs.get(rd)
            if not value or value[0] != 'a':
                self.held(value, 'computedWith')
                self.set(rd, None)
        else:
            raise Lost

    def call(self, name, target, place, literal, site=None, lost=(), frame=False, received=()):
        """`lost` and `frame`: what a function of the image does not keep (§8.5). One that can write its
        caller's frame is given the address in `sp`, and each what it receives in x19 to x29."""
        bare = name.lstrip('_') if name else None
        given = [self.regs.get(r) for r in (*ARGUMENTS, *received, *((31,) if frame else ()))]
        if bare in RETAINS:
            returned = self.regs.get(0) if 'etain' in bare else None
        else:
            framed = any(v and v[0] == 'box' for _, v in self.frame.values())
            for value in given:
                self.held(value, 'givenToACall')
                if value and value[0] == 'sp' and framed:
                    for _, kept in self.frame.values():
                        self.held(kept, 'givenToACall')
            returned = ('result', place, bare, target)
        self.vector.clear()
        frame_given = self.frame_address_out or any(v and v[0] == 'sp' for v in given)
        for register in (*range(19), 30, *lost):  # the callee's to keep: the others of x19 to x29
            self.regs.pop(register, None)
        if self.regs.get(21) == ('k', 0):  # a caller passes null in it to a callee that can throw
            del self.regs[21]
        if self.frame_address_out:  # whoever is called may have found a box there
            for _, kept in list(self.frame.values()):
                self.held(kept, 'givenToACall')
        if frame_given:
            self.frame.clear()
        if bare == ALLOCATION:
            site = place if site is None else site
            if site in self.boxes:
                raise Lost  # one call that allocates twice
            self.boxes[site] = {'writes': [], 'metadata': given[0], 'size': given[1]}
            returned = ('box', site, 0)
        if name == D.STRING_LITERAL and all(v and v[0] in ('k', 'a') for v in literal):
            flag = literal[2][1] if len(literal) > 2 else None
            for half in (0, 1):
                self.set(half, ('string', half, literal[0][1], literal[1][1], flag))
        else:
            self.set(0, returned)


class Unread(Exception):
    """A function of the image that is one block, and that cannot be followed."""


class Captures:
    def __init__(self, literals: L.Literals, constant=lambda address, length: None):
        self.literals, self.flow, self.base = literals, literals.flow, literals.base
        self.constant = constant
        self.numbers = {start: number for number, start in enumerate(self.flow.starts)}

    @classmethod
    def from_image(cls, image: bytes, literals: L.Literals | None = None):
        """`literals` is the reading of this image that the caller already has: making one decodes
        every word of the code."""
        literals = literals or L.Literals.from_image(image)
        text = text_segment(image)

        def constant(address, length):  # the text segment holds no pointer that the loader changes
            if not text[0] <= address <= text[1] - length:
                return None
            return literals.section(address, length)

        return cls(literals, constant)

    def box(self, call: int, register: int) -> dict:
        """The box in `register` at the call at `call`, with the stores into it. `addresses` are the
        registers that hold an address at the call, stated also when the box is not."""
        def unknown(reason, run=None):
            held = {r: v[1] for r, v in run.regs.items() if v[0] == 'a'} if run else {}
            return {'state': 'unknown', 'reason': reason, 'addresses': held}

        flow, index = self.flow, (call - self.base) // 4
        number = self.literals._number(call)
        if number is None or flow.ops[index][0] not in (D.BL, D.BLR):
            return unknown('noCall')
        if self.literals.done[number][0]:
            return unknown(self.literals.done[number][0])
        first, end = flow.starts[number], flow.ends[number]
        leaders = {first}
        traps = set()  # conditional branches that only leave the run for a trap
        for i in range(first, end):
            op = flow.ops[i]
            if op[0] == D.COND and self.base + 4 * first <= op[3] < self.base + 4 * end \
                    and flow.ops[(op[3] - self.base) // 4][0] == D.TRAP:
                traps.add(i)
            elif op[0] in (D.B, D.COND, D.RET, D.TRAP, D.DATA):
                leaders.add(i + 1)
                if op[0] in (D.B, D.COND) and self.base + 4 * first <= op[3] < self.base + 4 * end:
                    leaders.add((op[3] - self.base) // 4)
        leader = max(i for i in leaders if i <= index)
        run, lost = Run(leader == first, self.constant), None
        for i in range(leader, index):
            if i in traps:
                continue
            try:
                self._instruction(run, i, None, 0)
            except (Lost, Unread) as error:
                reason = 'calleeNotRead' if isinstance(error, Unread) else 'instructionNotModelled'
                if run.boxes:
                    lost = reason
                    break
                run = Run(False, self.constant)  # nothing before it is followed
        if lost:
            return unknown(lost)
        found = run.regs.get(register)
        if not found or found[0] != 'box' or found[2]:
            kind = found[0] if found else None
            return unknown('noContext' if found == ('k', 0) else
                           {'result': 'resultOfACall', 'arg': 'referenceNotABox',
                            'field': 'referenceNotABox'}.get(kind, 'notABoxAllocatedInThisBlock'), run)
        record = run.boxes[found[1]]
        if 'escaped' in record:
            return unknown(record['escaped'], run)
        metadata, size = record['metadata'], record['size']
        return {'state': 'box', 'allocation': found[1], 'writes': record['writes'],
                'addresses': {r: v[1] for r, v in run.regs.items() if v[0] == 'a'},
                'metadata': metadata[1] if metadata and metadata[0] in ('a', 'k') else None,
                'size': size[1] if size and size[0] == 'k' else None}

    def _instruction(self, run, index, site, depth):
        """One instruction; `site` is the call that led into a function that is read through."""
        flow = self.flow
        place, op = self.base + 4 * index, flow.ops[index]
        if op[0] in (D.BL, D.BLR):
            self._call(run, op[3] if op[0] == D.BL else None, place, site, depth)
        elif op[0] in (D.B, D.COND, D.BR, D.RET, D.TRAP, D.DATA):
            raise Lost
        else:
            run.step(flow.words[index], place)

    def _call(self, run, target, place, site, depth):
        flow = self.flow
        name = flow.symbol_of(target) if target else None
        number = self.numbers.get((target - self.base) // 4) if target and not name else None
        if number is not None:
            first, end = flow.starts[number], flow.ends[number]
            inside = range(self.base + 4 * first, self.base + 4 * end)
            ordinary = any(flow.ops[i][0] == D.COND or flow.ops[i][0] == D.B and flow.ops[i][3] in inside
                           for i in range(first, end))
            if not ordinary:
                try:
                    if depth > 2:
                        raise Lost
                    for i in range(first, end):
                        op = flow.ops[i]
                        if op[0] == D.RET:
                            return
                        if op[0] == D.B:  # a tail call
                            self._call(run, op[3], self.base + 4 * i, site or place, depth + 1)
                            return
                        self._instruction(run, i, site or place, depth + 1)
                    raise Lost  # it runs off its end
                except Lost:
                    raise Unread from None
        lost, frame, _, received = ((), False, False, ()) if number is None else L.lost_by_call(flow, target)
        run.call(name, target, place, [run.regs.get(r) for r in range(3)], site, lost, frame, received)

    def values(self, box: dict, types: list, layout=lambda name: None) -> list:
        """One record for each capture type of a box. `layout(name)` gives (size, alignment) of a type
        that is not a fixed standard one (a class reference, a struct of proven layout), or None."""
        offset, places = 16, []
        for name in types:
            known = FIXED.get(name) or layout(name) if offset is not None else None
            if known is None:
                offset = None
                places.append(None)
                continue
            offset = (offset + known[1] - 1) // known[1] * known[1]
            places.append((offset, known[0]))
            offset += known[0]
        refused = 'sizeNotKnown' if box['size'] is None else None
        if refused is None and offset is not None and box['size'] != offset:
            refused = 'sizeMismatch'
        records = []
        for name, field in zip(types, places):
            value = {'kind': 'unknown', 'reason': refused or 'typeOfUnknownSizeAtOrBefore'} \
                if refused or field is None else self._field(box['writes'], name, *field)
            records.append({'type': name, 'value': value})
        return records

    def _field(self, writes, name, offset, size):
        def unknown(reason):
            return {'kind': 'unknown', 'reason': reason}

        stored = sorted((w for w in writes if w[0] < offset + size and offset < w[0] + w[1]),
                        key=lambda w: w[0])
        covered = [at for w in stored for at in range(w[0], w[0] + w[1]) if offset <= at < offset + size]
        if len(covered) != len(set(covered)):
            return unknown('writtenTwice')
        if len(covered) != size:
            return unknown('partlyWritten' if covered else 'notWritten')
        evidence = [hex(w[3]) for w in stored]

        def stated(kind, **more):
            return {'kind': kind, **more, 'evidence': evidence}

        inside = all(w[0] >= offset and w[0] + w[1] <= offset + size for w in stored)
        values = [w[2] for w in stored]
        if all(v and v[0] == 'k' for v in values):
            whole = bytearray(size)
            for at, width, value, _ in stored:
                raw = (value[1] & (1 << 8 * width) - 1).to_bytes(width, 'little')
                for i, byte in enumerate(raw):
                    if offset <= at + i < offset + size:
                        whole[at + i - offset] = byte
            if name != 'Swift.String':
                return stated('constant', bytes=whole.hex(), width=size)
        if any(v is None for v in values):
            return unknown('valueNotKnown')
        if not inside:
            return unknown('storeSpansFields')
        if name == 'Swift.String':
            return self._string(stored, offset, stated, unknown)
        if all(v[0] in ('arg', 'field') for v in values):
            if any(v[0] == 'field' and v[3] != w[1] or v[0] == 'arg' and w[1] > 8
                   for v, w in zip(values, stored)):
                return unknown('valueNotKnown')
            return stated('argument', parts=[{'register': v[1], **({'offset': v[2]} if v[0] == 'field' else {}),
                                              'at': w[0] - offset, 'width': w[1]}
                                             for v, w in zip(values, stored)])
        if len(stored) != 1 or size != 8:
            return unknown('valueNotKnown')
        value = values[0]
        if value[0] == 'a':
            return stated('address', address=hex(value[1]),
                          function=(value[1] - self.base) // 4 in set(self.flow.starts))
        if value[0] == 'box':
            return stated('box', allocation=hex(value[1]))
        if value[0] == 'result' and (value[2] or value[3]):
            return stated('result', call=hex(value[1]),
                          **({'symbol': value[2]} if value[2] else {'target': hex(value[3])}))
        return unknown('valueNotKnown')

    def _string(self, stored, offset, stated, unknown):
        if [(w[0] - offset, w[1]) for w in stored] != [(0, 8), (8, 8)]:
            return unknown('valueNotKnown')
        low, high = stored[0][2], stored[1][2]
        # The two words go to the literal decoder through a flow that holds just them.
        probe = L.Literals(0x1000, [0x94000000, 0xD65F03C0], [0x1000], section=self.literals.section)
        if low[0] in 'ka' and high[0] in 'ka':
            pair = {0: ('k', low[1], ()), 1: ('k', high[1], ())}
        elif low[0] == high[0] == 'string' and (low[1], high[1]) == (0, 1) and low[2:] == high[2:]:
            pair = {0: ('s0', low[2:], ()), 1: ('s1', low[2:], ())}
        elif all(v[0] in ('arg', 'field') for v in (low, high)):
            return stated('argument', parts=[{'register': v[1], **({'offset': v[2]} if v[0] == 'field' else {}),
                                              'at': at, 'width': 8} for at, v in ((0, low), (8, high))])
        else:
            return unknown('valueNotKnown')
        probe.done[0], probe.flow.seen = (None, {0x1000: pair}), {}
        found = probe.text(0x1000, 0)
        if found['state'] != 'text':
            return unknown(found['reason'])
        return stated('string', text=found['text'])
