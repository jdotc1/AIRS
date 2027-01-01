#!/usr/bin/env python3
"""The slot flow of the view tree reader: docs/swift/SWIFT_VIEW_TREES_CONTRACT.md, section 8.10.

One flow over the control-flow graph of one function says where the value of an initializer's
result goes: into an element of a tuple, or out as the function's whole result. Inspected bytes are
data: nothing is loaded or executed.
"""
from __future__ import annotations

from bisect import bisect_right
import collections
import copy
import json
from pathlib import Path
import re
import struct

import swift_static_data_reference as D
import swift_view_trees_code as C
import swift_view_trees_literals as L

A = D.A

# What a callee may receive (§8.10): x0 to x8 and x20.
ARGUMENTS = frozenset((0, 1, 2, 3, 4, 5, 6, 7, 8, 20))
CALLEE_WORDS = 4_096
UNBOUNDED = 1 << 30  # a callee can read any number of bytes above its entry SP
REACH_LIMIT = 4_096
CHKSTK = 'chkstk_darwin'
SIZED = {'memcpy': 2, 'memmove': 2, 'memset': 2, 'bzero': 1}  # the register that holds the length
MOVES_FILE = Path(__file__).resolve().parents[1] / 'docs' / 'swift' / 'swift_view_trees_moves.json'
WORD_LIMIT, VISIT_LIMIT, VALUE_LIMIT, REGION_LIMIT = 16_384, 16, 1_024, 1_024
STACK_ARGUMENTS = 8
RECEIVED = (0, 1, 2, 3, 4, 5, 6, 7, 8, 20)
REASONS = ('functionNotRead', 'flowLimit', 'resultNotFollowed', 'usedByCall', 'writtenOver',
           'severalElements', 'unlikeOnPaths', 'notATupleElement')
LOSSES = REASONS[2:]  # a row says `notProven` for these
# Callees on a list: runtime functions of a fixed C signature and one initializer of SwiftUI, with the number
# of registers they take.
RUNTIME = {
    'swift_getTupleTypeMetadata': 6, 'swift_getTupleTypeMetadata2': 5, 'swift_getTupleTypeMetadata3': 6,
    'swift_getOpaqueTypeMetadata2': 4, 'swift_getOpaqueTypeConformance2': 3, 'swift_getWitnessTable': 3,
    'swift_getForeignTypeMetadata': 2, 'swift_getSingletonMetadata': 2, 'swift_getAssociatedTypeWitness': 5,
    'swift_getTypeByMangledNameInContext2': 4, 'swift_getTypeByMangledNameInContextInMetadataState2': 5,
    'swift_getKeyPath': 2, 'swift_getObjectType': 1, 'swift_getEnumCaseMultiPayload': 2,
    'swift_storeEnumTagMultiPayload': 3, 'swift_allocObject': 3, 'swift_deallocObject': 3,
    'swift_setDeallocating': 1, 'swift_initStackObject': 2, 'swift_allocBox': 1, 'swift_projectBox': 1,
    'swift_beginAccess': 4, 'swift_endAccess': 1, 'swift_once': 3, 'swift_slowAlloc': 2,
    'swift_slowDealloc': 3, 'memcpy': 3, 'memmove': 3, 'memset': 3, 'bzero': 2,
    # `LocalizedStringKey(stringLiteral:)`: its `String` in x0 and x1, its result in x0 to x3.
    '$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC': 2,
}
RETAINS = ('swift_retain', 'objc_retain', 'swift_unknownObjectRetain', 'swift_bridgeObjectRetain')
RELEASES = ('swift_release', 'objc_release', 'swift_unknownObjectRelease', 'swift_bridgeObjectRelease')
METADATA_CALLS = re.compile(r'swift_get(TupleTypeMetadata[23]?|OpaqueTypeMetadata2|ForeignTypeMetadata|'
                            r'SingletonMetadata|GenericMetadata|TypeByMangledNameInContext(InMetadataState)?2)$|\$s.*Ma$')
# Value witnesses beside copy, take and destroy, by their offset: the registers they take.
WITNESSES = {0x30: (0, 1, 2), 0x38: (0, 1, 2, 3)}
# `__swift_instantiateConcreteTypeFromMangledName` with a {name, length} reference, word for word;
# None is its one call, of the runtime's lookup by mangled name.
MANGLED_HELPERS = tuple(tuple(None if w == 'BL' else int(w, 16) for w in text.split()) for text in (
    # -Onone
    'd100c3ff a9027bfd 910083fd f90007e0 f9000be1 f9400008 f81f83a8 92400108 f1000508 54000160 '
    '14000001 f85f83a8 aa0803e0 f90003e0 b40000c8 14000001 f94003e0 a9427bfd 9100c3ff d65f03c0 '
    'f9400be8 f9400109 9360fd21 8b29c100 d2800003 aa0303e2 BL f94007e9 aa0003e8 f9000128 f90003e0 '
    '17fffff1',
    # -O
    'a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029 '
    '9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0',
    # -Osize
    'a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 b4000040 36000120 f9400029 9360fd28 8b29c020 '
    'aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0',
    # arm64e
    'd503237f a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 '
    'f9400029 9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f0fff',
))


def sources(word, kind):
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


def address(region, constant=0, loaded=()):
    """('a', region, constant, loaded offsets): `region` is 'res', 'frame' or ('dynamic', word)."""
    return ('a', region, constant, loaded)


def shift(value, amount):
    return address(value[1], value[2] + amount, value[3])


LOWEST = -1 << 63


def lost_address(*values):
    """('l', addresses): what is left of these values when it is not known which one stands somewhere:
    one of their addresses, or something else. Of a region with more than one of them it is the lowest
    address, which stands for the whole region. None when none of them is an address."""
    held: dict = {}
    for value in values:
        for at in named(value):
            held.setdefault(at[1], set()).add(at)
    return ('l', frozenset(found.pop() if len(found) == 1 else address(region, LOWEST)
                           for region, found in held.items())) if held else None


def named(value) -> list:
    """The address of a value, or every one that a lost address may be."""
    if value and value[0] == 'a':
        return [value]
    return sorted(value[1], key=repr) if value and value[0] == 'l' else []


def lost_shift(value, amount):
    return 'l', frozenset(at if at[2] == LOWEST else shift(at, amount) for at in value[1])


def whole_tuple(tuple_, moved):
    """Is the type that the metadata `moved` names the whole of the tuple `tuple_`: N itself, `TupleView<N>`,
    or `TupleContent` of exactly the elements of N, in order, also as an `Optional`?"""
    if moved[1] == tuple_[1]:
        return True
    name = tuple_[1][1] if tuple_[1][0] == 'type' else None
    text = moved[4]
    if not (name and text):
        return False
    for module in ('SwiftUI.', 'SwiftUICore.'):
        if text == module + 'TupleView<%s>' % name:
            return True
        head = module + 'TupleContent<'
        parts = tuple_[5]
        inside = text[:-1] if text.endswith('>?') else text  # `?`: the payload of an Optional, at offset 0
        if parts and len(parts) > 1 and inside.startswith(head) and inside.endswith('>'):
            listed = inside[len(head):-1]
            if listed.startswith('Pack{') and listed.endswith('}'):
                listed = listed[5:-1]
            if listed == ', '.join(parts):
                return True
    return False


def first_argument(text):
    """The first of a list of generic arguments, at its top level."""
    depth = 0
    for i, c in enumerate(text):
        depth += (c in '<([{') - (c in ')]}' or c == '>' and text[i - 1] != '-')
        if c == ',' and not depth or depth < 0:
            return text[:i]
    return text


def accessor_import(name):
    """An imported type metadata accessor: its request and at most three arguments, or a pointer to them."""
    return bool(name) and name.startswith('$s') and name.endswith('Ma')


def is_tuple(text):
    """Whether a spelled name is one bracket from its first character to its last."""
    depth = 0
    for i, c in enumerate(text):
        depth += (c == '(') - (c == ')')
        if not depth:
            return c == ')' and i == len(text) - 1
    return False


A=D.A


def proven_function(words, base, first, end, pointed):
    """§8.10, from the words alone: does every `BR` of the function [first, end) leave it as a tail call
    does, with the frame closed, and does no address inside the function stand anywhere? (proven, why not)."""
    low, high = base + 4*first, base + 4*end
    if any(low < a < high for a in pointed): return False, 'an address inside is held by data'
    pages = {}
    ins = {}
    for i in range(first, end):
        w = words[i]; at = base + 4*i
        e = A.decode_effect(w, at)
        ins[i] = w, e
        if e is not None and e.kind == 'constant' and e.value is not None:
            if low < e.value < high: return False, 'an address inside is formed'
            pages[e.rd] = e.value
        elif e is not None and e.kind == 'add' and e.rn in pages and e.value is not None:
            if low < pages[e.rn] + A._signed(e.value & ((1 << 64) - 1), 64) < high: return False, 'an address inside is formed'
    leaders = {first}
    for i, (w, e) in ins.items():
        if e is not None and e.kind in ('branch', 'branch_if') and low <= e.target < high:
            leaders.add((e.target - base)//4)
            leaders.add(i + 1)
        if e is not None and e.kind == 'branch_if': leaders.add(i + 1)
    entry = (0, {r: ('e', r) for r in range(19, 31)}, {}, False, False, False)  # sp, regs, cells, lowered, called, restored
    states, work, seen_br = {first: entry}, [first], {}
    rounds = 0
    while work:
        rounds += 1
        if rounds > 20000: return False, 'no fixed point'
        i = work.pop()
        sp, regs, cells, lowered, called, restored = states[i]
        regs, cells = dict(regs), dict(cells)
        succ = []
        while i < end:
            w, e = ins[i]
            if w & 0xFFFFFC1F == 0xD65F0000 or w in (0xD65F0FFF, 0xD65F0BFF): break
            if w & 0xFFFFFC1F == 0xD61F0000 or w & 0xFEFFF800 == 0xD61F0800:   # BR, BRAA..
                target = w >> 5 & 31
                why = None
                if sp != 0: why = 'sp is not that of the entry'
                elif any(regs.get(r) != ('e', r) for r in range(19, 31)): why = 'a saved register is not restored'
                elif not (lowered and called and restored): why = 'no frame torn down (a leaf)'
                elif regs.get(target) != 'loaded': why = 'the target is not a plain load'
                seen_br[i] = why
                break
            if w & 0xFFFFF01F == 0xD503201F or w >> 16 == 0xDAC1:
                i += 1
            elif w & 0xFFE0001F == 0xD4200000 or (e is not None and e.kind == 'trap') or w == 0: break
            elif w & 0xFC000000 == 0x94000000 or w & 0xFFFFFC1F == 0xD63F0000 or w & 0xFEFFF800 == 0xD63F0800:
                for r in range(19): regs.pop(r, None)
                regs[30] = 'return'; called = True; i += 1
            elif e is None:
                return False, 'a word that is not modelled'
            elif e.kind == 'branch':
                if low <= e.target < high: succ = [(e.target - base)//4]
                break
            elif e.kind == 'branch_if':
                succ = [t for t in ((e.target - base)//4, i + 1) if first <= t < end]
                break
            elif e.kind == 'return': break
            elif e.kind in ('load', 'store', 'update'):
                rn = e.rn
                held = regs.get(rn) if rn is not None and rn != 31 else None
                origin = sp if rn == 31 else held[1] if isinstance(held, tuple) and held[0] == 'sp' else None
                at = None if origin is None or e.offset is None else origin + e.offset
                indexed = w & 0x3B200C00 == 0x38200800
                loads = []
                if e.kind == 'load':
                    for n, r in enumerate(e.registers):
                        plain = e.width == 8 and not e.vector and not indexed
                        if at is not None: v = cells.get(at + 8*n) if plain else None
                        else: v = 'loaded' if plain else None
                        loads.append((r, v))
                elif at is not None:
                    size = len(e.registers)*e.width if e.kind == 'store' else max(e.size, 1)
                    for c in [c for c in cells if c < at + size and at < c + 8]: del cells[c]
                    if e.kind == 'store' and e.width == 8 and not e.vector:
                        for n, r in enumerate(e.registers):
                            if r != 31 and regs.get(r) is not None: cells[at + 8*n] = regs[r]
                for r in e.writes: regs.pop(r, None)
                for r, v in loads:
                    if r != 31 and v is not None and not e.vector:
                        regs[r] = v
                        if r == 30 and v == ('e', 30): restored = True
                if rn is not None and e.step != 0:
                    if rn == 31: sp = None if sp is None or e.step is None else sp + e.step
                    elif isinstance(held, tuple) and held[0] == 'sp' and e.step is not None: regs[rn] = ('sp', held[1] + e.step)
                    else: regs.pop(rn, None)
                if sp is not None and sp < 0: lowered = True
                i += 1
            else:
                new = None
                if e.kind == 'add' and w >> 31 and e.value is not None:
                    src = sp if e.rn == 31 else regs.get(e.rn)
                    if e.rn != 31: src = src[1] if isinstance(src, tuple) and src[0] == 'sp' else None
                    if src is not None: new = ('sp', src + A._signed(e.value & ((1 << 64) - 1), 64))
                elif e.kind == 'move' and w >> 31 and e.rm != 31: new = regs.get(e.rm)
                for r in e.writes: regs.pop(r, None)
                if e.writes_sp:
                    sp = new[1] if new and e.rd == 31 else None
                    if sp is None or sp < 0: lowered = True
                elif new is not None and e.rd is not None and e.rd != 31: regs[e.rd] = new
                i += 1
            if i in leaders:
                succ = [i]; break
        for s in succ:
            state = (sp, regs, cells, lowered, called, restored)
            old = states.get(s)
            if old is None: merged = state
            else:
                merged = (old[0] if old[0] == sp else None,
                          {r: v for r, v in old[1].items() if regs.get(r) == v},
                          {c: v for c, v in old[2].items() if cells.get(c) == v},
                          old[3] and lowered, old[4] and called, old[5] and restored)
            if merged != old:
                states[s] = merged
                if s not in work: work.append(s)
    brs = [i for i in range(first, end) if words[i] & 0xFFFFFC1F == 0xD61F0000 or words[i] & 0xFEFFF800 == 0xD61F0800]
    for i in brs:
        if seen_br.get(i, 'the BR is not reached by direct branches') is not None:
            return False, seen_br.get(i, 'not reached')
    return True, None

class Image:
    """What the flow reads from the image beside the function's own words."""

    calls = None  # the static data contract's flow over these words, made when a call first asks it

    def __init__(self, data: bytes, reader, types: list, modifiers=None):
        self.types_reader = reader  # M's reader, for mangled names
        self.code = D.Reader(data)
        declined, self.words, starts, self.data = self.code.functions()
        if declined:
            raise D.Declined(declined)
        self.base, self.starts = self.code.code[0], list(starts)
        self.startset = set(starts)
        moves = json.loads(MOVES_FILE.read_text())
        if modifiers is None:
            modifiers = moves['modifiers']
        self.thin = frozenset(p + rest for p, rests in moves.get('thinSelf', {}).items() for rest in rests)  # imports of a struct's or enum's init or static member
        self.pointed = list(self.code.code_pointers().values())
        self.links = D.Flow(self.code.code[0], self.words, starts, self.data, self.code.stub_symbol,
                            self.code.bound_symbol)
        self.tails: dict = {}
        self.arguments: dict = {}
        self.modifiers = frozenset(modifiers)
        self.initializers = frozenset(C.initializers())  # §8.2: these write their result at `x8`
        self.accessors = {}  # address of a metadata accessor: the registers it takes
        for entry in types:
            registers = self.accessor_registers(entry)
            if registers:
                self.accessors[int(entry['accessor'], 16)] = registers
        self.kinds: dict = {}
        self.texts: dict = {}

    def accessor_registers(self, entry):
        """The registers that a type's metadata accessor takes, from its descriptor: the request, then
        the key arguments, or one pointer to them when there are more than three. None when not read."""
        if 'accessor' not in entry:
            return None
        if not entry.get('flags', 0) & 0x80:
            return (0,)
        header = int(entry['address'], 16) + 36  # the generic header of a struct or an enum
        if entry.get('kind') not in ('struct', 'enum') or not self.code.image.mapped(header, 8):
            return None
        keys = struct.unpack('<HHHH', self.code.image.read(header, 8))[2]
        return tuple(range(1 + keys)) if keys <= 3 else (0, 1)

    def end(self, function):
        i = bisect_right(self.starts, function)
        return self.starts[i] if i < len(self.starts) else self.base + 4 * len(self.words)

    def lost_by_call(self, target):
        """§8.5: (the registers of x19 to x28 that a call of a function of the image loses, whether it
        can write the frame of its caller, the registers of x19 to x29 that it receives)."""
        if self.calls is None:
            self.calls = D.Flow(self.base, self.words, self.starts, self.data)
        lost, frame, _, received = L.lost_by_call(self.calls, target)
        return lost, frame, received

    def word(self, place):
        return self.words[(place - self.base) // 4]

    def decode(self, place):
        if (place - self.base) // 4 in self.data:
            return D.DATA, None
        what, effect, _, _ = D.classify(self.word(place), place)
        return what, effect

    def symbol(self, target):
        if isinstance(target, tuple):  # ('import', symbol): a call through a bound slot
            return target[1].lstrip('_')
        name = self.code.stub_symbol(target)
        return name.lstrip('_') if name else None

    def imported(self, slot):
        """The symbol of a bound import slot that nothing writes after binding, or None."""
        name = self.code.bound_symbol(slot)
        segment = name and self.code.image.segment_of(slot, 8)
        return name if segment is not None and segment.name in (b'__DATA_CONST', b'__AUTH_CONST') else None

    def closed_tail(self, function):
        """Every `BR` of the function leaves it with a closed frame, and the function is closed inside."""
        if function not in self.tails:
            n = bisect_right(self.starts, function)
            first = (function - self.base) // 4
            end = (self.end(function) - self.base) // 4
            ok = proven_function(self.words, self.base, first, end, self.pointed)[0]
            self.tails[function] = ok and self.links.own_return(bisect_right(self.links.starts, first) - 1) is None
        return self.tails[function]

    def receives(self, target):
        """§8.11: (the registers of x0 to x8 and x20 that the function at `target` can receive, how many bytes
        above its entry SP it can read): the least fixpoint over the calls of the image. Every function starts
        with nothing and is read again when what one of its callees receives has grown."""
        if target in self.arguments:
            return self.arguments[target]
        if target not in self.startset:
            return ARGUMENTS, UNBOUNDED
        found, users, pending = {target: (frozenset(), 0)}, collections.defaultdict(set), {target: None}

        def of(callee, user):
            if callee in self.arguments:
                return self.arguments[callee]
            if callee not in self.startset:
                return ARGUMENTS, UNBOUNDED
            users[callee].add(user)
            if callee not in found:
                found[callee], pending[callee] = (frozenset(), 0), None
            return found[callee]

        while pending:
            function = pending.popitem()[0]
            got, reach = self.received_by(function, lambda to: of(to, function))
            old = found[function]
            new = old[0] | got, max(old[1], reach)
            if new != old:
                found[function] = new
                pending.update(dict.fromkeys(users[function]))
        self.arguments.update(found)
        return found[target]

    def received_by(self, target, of):
        """One reading of the function at `target`, with `of` for what a function of the image receives.
        In `frame`, None stands for an address of the frame that is not known."""
        end = self.end(target)
        if (end - target) // 4 > CALLEE_WORDS:
            return ARGUMENTS, UNBOUNDED
        got, reach = set(), 0
        states, work, steps = {target: (ARGUMENTS, 0, {}, None, None)}, [target], 0
        while work:
            place = work.pop()
            alive, sp, frame, save, low = states[place]
            alive, frame = set(alive), dict(frame)
            successors = []

            def reaches(count):  # bytes above the entry SP that can be read
                nonlocal reach
                if count > reach:
                    reach = count if count <= REACH_LIMIT else UNBOUNDED

            def unplaced():  # an address of the frame that is not known is used
                nonlocal low
                low = -1 << 63
                reaches(UNBOUNDED)
                spoiled()

            def handed(registers):  # a callee may be given one
                if any(r <= 28 and r in registers and at is None for r, at in frame.items()):
                    unplaced()

            def came_back(changed):  # what a callee leaves in them: no known distance from the entry SP
                given = low == -1 << 63 or any(r in frame for r in (*range(9), 20))
                for r in changed:
                    if given:
                        frame[r] = None
                    else:
                        frame.pop(r, None)

            def returned(to):  # after a `BL`
                name = self.symbol(to)
                if name == CHKSTK:
                    came_back((9, 16, 17, 30))
                elif name in RETAINS:
                    came_back((*range(1, 19), 30))
                else:
                    lost = self.lost_by_call(to)[0] if name is None and to in self.startset else ()
                    came_back((*range(19), *lost, 30))

            def callee(to):
                nonlocal got
                name = self.symbol(to)
                if name == CHKSTK or name in RELEASES or name in RETAINS:
                    takes, above = (set() if name == CHKSTK else {0}), 0
                elif name is not None:
                    count = RUNTIME.get(name)
                    count = 4 if accessor_import(name) else count
                    takes = set(range(count)) if count is not None else \
                        ARGUMENTS - {20} if name in self.thin else ARGUMENTS
                    above = UNBOUNDED if count is None else 0
                else:
                    takes, above = of(to)
                    if above and sp != 0:  # a helper can read a saved x20 through its own SP
                        spoiled()
                listed = name in (CHKSTK, *RELEASES, *RETAINS) or name in RUNTIME or accessor_import(name)
                handed(takes if name is not None and listed else range(29))
                got |= alive & set(takes)
                if above:
                    if sp is None:
                        reaches(UNBOUNDED)
                    elif name is None:  # what lies above this body's entry SP, and no more
                        reaches(above if above == UNBOUNDED else above + sp)
                    elif sp == 0:  # an import reads arguments of its own, which are this body's cells
                        reaches(UNBOUNDED)

            def spoiled():  # the saved x20 is no longer certain to come back: it counts as read
                nonlocal save
                if save is not None:
                    got.add(20)
                    save = None

            def everything():
                nonlocal got
                spoiled()
                got |= alive
                reaches(UNBOUNDED)

            while target <= place < end:
                steps += 1
                if steps > 4 * CALLEE_WORDS:
                    return ARGUMENTS, UNBOUNDED
                what, effect = self.decode(place)
                word = self.word(place)
                kind = effect.kind if effect is not None else None
                if what == D.RET or kind == 'return' or what == D.TRAP or kind == 'trap':
                    break
                if what == D.DATA:
                    everything()
                    break
                if what in (D.BR, D.BLR):  # the callee is not known: it gets every value, and the stack
                    if low is not None:    # a register has been given an address of the frame
                        spoiled()
                    handed(range(29))
                    got |= alive
                    reaches(UNBOUNDED)
                    if what == D.BR:
                        break
                    came_back((*range(19), 30))
                    place += 4
                    continue
                if kind == 'call':
                    callee(effect.target)
                    returned(effect.target)
                    place += 4
                    continue
                if kind == 'branch':
                    if target <= effect.target < end:
                        successors = [effect.target]
                    else:
                        callee(effect.target)
                    break
                if kind == 'branch_if':  # a test gives no address away: the register is not read
                    for to in (effect.target, place + 4):
                        if target <= to < end:
                            successors.append(to)
                        elif to == end == place + 4:  # it runs on
                            everything()
                        else:
                            callee(to)
                    break
                if effect is None:
                    if not (word & 0xFFFFF01F == 0xD503201F or word >> 16 == 0xDAC1):
                        everything()  # on this path nothing can be added to that
                        break
                elif kind in ('load', 'store', 'update'):
                    if word & 0xFFFFFC00 == 0xC89FFC00 and effect.rn != 31 and effect.rn not in frame:
                        # `STLR Xt, [Xn]`, as lazy witness table accessors have it: a store of 8 bytes
                        rt = word & 31
                        got |= alive & {effect.rn, rt}
                        if rt in frame:
                            unplaced()
                        place += 4
                        continue
                    if not modelled_access(word):
                        everything()
                        break
                    rn = effect.rn
                    base = sp if rn == 31 else frame.get(rn)
                    if rn is not None and rn != 31:
                        got |= alive & {rn}
                    indexed = word & 0x3B200C00 == 0x38200800
                    if indexed:
                        got |= alive & {word >> 16 & 31}
                    stored = () if kind == 'load' or effect.vector else effect.registers
                    if rn in frame and base is None or indexed and word >> 16 & 31 in frame \
                            or any(r in frame for r in stored):  # a frame address is used or stored
                        unplaced()
                    at = base + effect.offset if base is not None and effect.offset is not None else None
                    size = max(effect.size, 1) if kind == 'update' else len(effect.registers) * effect.width
                    framed = rn == 31 or base is not None
                    hits = save is not None and at is not None and at < save + 8 and save < at + size
                    if kind != 'load':
                        if hits or save is not None and framed and at is None:
                            spoiled()
                        for i, register in enumerate(effect.registers):
                            if register not in alive:
                                continue
                            if (register == 20 and kind == 'store' and effect.width == 8 and not effect.vector
                                    and at is not None and save is None and (low is None or low > at + 8 * i)):
                                save = at + 8 * i
                            else:
                                got.add(register)
                        alive -= set(effect.writes) - set(effect.registers)
                    else:
                        restored = set()
                        if save is not None and framed and at is None:
                            spoiled()
                        elif hits:
                            for i, register in enumerate(effect.registers):
                                if register == 20 and effect.width == 8 and not effect.vector and at + 8 * i == save:
                                    restored.add(20)
                                elif at + i * effect.width < save + 8 and save < at + (i + 1) * effect.width:
                                    got.add(20)
                        alive -= set(effect.writes) - restored
                        alive |= restored
                    if base is not None:  # a load or store at or above the entry SP
                        reaches(UNBOUNDED if effect.offset is None else base + effect.offset + max(size, 1))
                    if rn == 31 and effect.step:
                        sp = None if sp is None else sp + effect.step
                        if sp is None:
                            reaches(UNBOUNDED)
                            spoiled()
                    for register in effect.writes:
                        frame.pop(register, None)
                    if rn is not None and rn != 31 and effect.step != 0 and base is not None \
                            and not (kind == 'load' and rn in effect.registers):  # write-back
                        moved = None if effect.step is None else base + effect.step
                        frame[rn] = moved
                        if moved is not None:
                            if moved >= 0:
                                reaches(UNBOUNDED)
                            if rn != 29:
                                low = moved if low is None else min(low, moved)
                                if save is not None and moved <= save:
                                    spoiled()
                else:
                    got |= alive & set(sources(word, kind))
                    new = None
                    read = sources(word, kind)
                    framed = any(r in frame or r == 31 for r in read)
                    if any(r in frame and frame[r] is None for r in read) or framed and (
                            not effect.writes and not effect.writes_sp
                            or kind not in ('add', 'move') or kind == 'add' and effect.value is None):
                        unplaced()
                    if kind in ('add', 'move') and word >> 31:
                        if kind == 'add' and effect.value is not None:
                            source = sp if effect.rn == 31 else frame.get(effect.rn)
                            if source is not None:
                                new = source + A._signed(effect.value & ((1 << 64) - 1), 64)
                        elif kind == 'move' and effect.rm != 31:
                            new = frame.get(effect.rm)
                    alive -= set(effect.writes)
                    for register in effect.writes:
                        frame.pop(register, None)
                    if effect.writes_sp:
                        sp = new if new is not None and effect.rd == 31 else None
                        if sp is None:
                            reaches(UNBOUNDED)
                            spoiled()
                    elif new is None:
                        if framed:
                            frame.update(dict.fromkeys(effect.writes))
                    elif effect.rd is not None:
                        frame[effect.rd] = new
                        if new >= 0:
                            reaches(UNBOUNDED)
                        if effect.rd != 29:  # an address that can be handed on
                            low = new if low is None else min(low, new)
                            if save is not None and new <= save:
                                spoiled()
                place += 4
            else:
                everything()  # it runs past its last word
            for successor in successors:
                old = states.get(successor)
                lowest = low
                if old is None:
                    new = frozenset(alive), sp, frame, save, low
                else:
                    if old[4] is not None:
                        lowest = old[4] if low is None else min(low, old[4])
                    held = save if save == old[3] else None
                    if save != old[3]:  # saved on one path only, or in two places
                        got.add(20)
                    new = (frozenset(old[0] | alive), old[1] if old[1] == sp else None,
                           {k: v if k in old[2] and k in frame and old[2][k] == v else None
                            for k, v in {**old[2], **frame}.items()}, held, lowest)
                if old is not None and old[1] != sp:
                    reaches(UNBOUNDED)
                if new != old:
                    states[successor] = new
                    work.append(successor)
        return frozenset(got & ARGUMENTS), reach

    def is_mangled_helper(self, function):
        if function not in self.kinds:
            first, end = (function - self.base) // 4, (self.end(function) - self.base) // 4
            found = False
            for template in MANGLED_HELPERS:
                if end - first < len(template):
                    continue
                words = self.words[first:first + len(template)]
                if all(word == want for word, want in zip(words, template) if want is not None):
                    place = function + 4 * template.index(None)
                    what, effect = self.decode(place)
                    name = effect is not None and effect.kind == 'call' and self.symbol(effect.target)
                    found = found or bool(name and name.startswith('swift_getTypeByMangledNameInContext'))
            self.kinds[function] = found
        return self.kinds[function]

    def type_at(self, reference):
        """(spelled name, element names) of the mangled name that a cache reference gives, or None.
        Element names are None for a type that is no tuple."""
        if reference not in self.texts:
            found = None
            if self.code.image.mapped(reference, 8):
                relative = struct.unpack('<ii', self.code.image.read(reference, 8))[0]
                record, node = self.types_reader.type_ref(reference + relative)
                if node is not None:
                    try:
                        text = node.text()
                        parts = None
                        if is_tuple(text):
                            parts = [part.text() for part in node.parts if not isinstance(part, str)]
                        found = (text, parts)
                    except Exception:  # M declines a name it cannot spell
                        found = None
            self.texts[reference] = found
        return self.texts[reference]


class State:
    """What holds at one place on every path to it."""

    def __init__(self):
        self.regs: dict = {}
        self.cells: dict = {}   # address: the value that a store of a register left there
        self.live: dict = {}    # address: (place of the initializer, path, word that moved it there)
        self.tuples: dict = {}  # tuple base: metadata
        self.spent = self.written = frozenset()
        self.unsafe: frozenset = frozenset()  # regions that a word outside the model reached
        self.dirty = False      # something else was written into the result region

    def copy(self):
        other = type(self)()
        other.regs, other.cells = dict(self.regs), dict(self.cells)
        other.live, other.tuples = dict(self.live), dict(self.tuples)
        other.spent, other.written, other.dirty = self.spent, self.written, self.dirty
        other.unsafe = self.unsafe
        return other

    def meet(self, other, lost) -> bool:
        changed = False
        for mine, theirs in ((self.regs, other.regs), (self.cells, other.cells)):
            for key in {*mine, *theirs}:
                value = mine.get(key)
                if value != theirs.get(key):
                    left = lost_address(value, theirs.get(key))
                    if left != value:
                        changed = True
                        mine.pop(key, None)
                        if left:
                            mine[key] = left
        for key, value in list(self.live.items()):
            theirs = other.live.get(key)
            if theirs is None or theirs[:2] != value[:2]:
                lost(value[0], 'unlikeOnPaths')
                del self.live[key]
                changed = True
            elif theirs[2] < value[2]:
                self.live[key] = theirs
                changed = True
        for key, value in other.live.items():
            if key not in self.live:
                lost(value[0], 'unlikeOnPaths')
        for key, value in other.tuples.items():  # a base is a fact of the addresses formed
            if key not in self.tuples:
                self.tuples[key] = value
                changed = True
            elif self.tuples[key][1] != value[1] and key not in self.spent:
                self.spent |= {key}
                changed = True
        if not other.unsafe <= self.unsafe:
            self.unsafe |= other.unsafe
            changed = True
        if not (other.spent <= self.spent and other.written <= self.written and other.dirty <= self.dirty):
            self.spent |= other.spent
            self.written |= other.written
            self.dirty |= other.dirty
            changed = True
        return changed


class Declined(Exception):
    pass


def outside(at, loaded_to, start, size):
    """§8.10: are the 8 bytes at `at` certainly outside [to, to + size), `to` being (loaded_to, start)?"""
    ours, theirs = collections.Counter(loaded_to), collections.Counter(at[3])
    if ours == theirs:
        return at[2] + 8 <= start or at[2] >= start + size
    if not ours - theirs:
        return at[2] >= start + size
    return not theirs - ours and at[2] + 8 <= start



def only_payload_cases(enum) -> bool:
    """§8.10: is the enum whose metadata this is `_ConditionalContent<...>.Storage`, which has no case without a
    payload? Every tag that can be stored in it is then a payload case."""
    head = 'SwiftUI._ConditionalContent<'
    name = enum[4] if enum and enum[0] == 'meta' else None
    if not (name and name.startswith(head)):
        return False
    depth = 1
    for i in range(len(head), len(name)):
        if name[i] == '<':
            depth += 1
        elif name[i] == '>' and name[i - 1] != '-':  # not the arrow of a function type
            depth -= 1
            if not depth:
                return name[i:] == '>.Storage'
    return False


class FunctionFlow:
    """The flow of one function, and what it says about the places in it."""

    def __init__(self, image: Image, function: int, places):
        self.image, self.function, self.places = image, function, frozenset(places)
        self.end = image.end(function)
        self.entries: tuple = ()  # SP at the entry of each body being read through
        self.saves: dict = {}     # cell below it: the saved address that stands there
        self.reasons = collections.defaultdict(set)    # place: reasons
        self.consumed = collections.defaultdict(set)   # place: {(point, metadata, element, path, moved)}
        self.results: dict = {}                        # exit: {place: (path, moved)}
        self.exits: set = set()                        # exits; the end of F stands for running off it
        self.loads: dict = {}                          # (metadata key, k): lowest load of that offset
        self.regions: set = set()
        self.at = function
        self.declined = None
        self.direct = False  # a function of the image is called by its address
        self.takes = None  # what the callee at hand receives: (registers, reach), or None for all
        try:
            self.run()
        except Declined as error:
            self.declined = str(error)

    def lost(self, place, reason):
        self.reasons[place].add(reason)

    # What a reading notes beside its state. A reading that is given up happened on no path, so all of it
    # is put back with the state.
    NOTES = ('reasons', 'consumed', 'results', 'exits', 'loads', 'regions', 'read_through', 'moving', 'at')

    def noted(self):
        held = {name: copy.copy(vars(self)[name]) for name in self.NOTES if name in vars(self)}
        for value in held.values():
            if isinstance(value, dict):
                for key, inner in value.items():
                    value[key] = copy.copy(inner)
        return held

    # ---- the graph (§8.4.1)
    def blocks(self):
        image, start, end = self.image, self.function, self.end
        if (end - start) // 4 > WORD_LIMIT:
            raise Declined('flowLimit')
        reached, pending, leaders = set(), [start], {start}
        tails = any(image.decode(p)[0] == D.BR for p in range(start, end, 4)) and image.closed_tail(start)
        while pending:
            place = pending.pop()
            while start <= place < end and place not in reached:
                reached.add(place)
                what, effect = image.decode(place)
                kind = effect.kind if effect is not None else None
                if what == D.BR:
                    if not tails:
                        raise Declined('functionNotRead')
                    break
                if kind in ('branch', 'branch_if'):
                    leaders.add(place + 4)
                    if start <= effect.target < end:
                        leaders.add(effect.target)
                        pending.append(effect.target)
                if kind in ('branch', 'return', 'trap') or what in (D.RET, D.TRAP, D.DATA):
                    break
                place += 4
        for place in range(start, end, 4):  # what is not reached only traps or does nothing
            if place not in reached and image.word(place) != 0xD503201F:
                what, effect = image.decode(place)
                if what not in (D.TRAP, D.DATA) and not (effect is not None and effect.kind == 'trap'):
                    raise Declined('functionNotRead')
        self.reached, self.leaders = reached, leaders & reached

    def entry(self) -> State:
        entry = State()
        entry.regs.update({31: address('frame'), 8: address('res')})
        return entry

    def run(self):
        self.blocks()
        entry = self.entry()
        states, work, visits = {self.function: entry}, [self.function], collections.Counter()
        while work:
            leader = work.pop(0)
            visits[leader] += 1
            if visits[leader] > VISIT_LIMIT:
                raise Declined('flowLimit')
            state = states[leader].copy()
            for successor in self.block(leader, state):
                if successor not in self.reached:
                    continue
                if successor not in states:
                    states[successor] = state.copy()
                    work.append(successor)
                elif states[successor].meet(state, self.lost) and successor not in work:
                    work.append(successor)
        # What is stated is read from the states that no longer change.
        self.consumed.clear()
        self.results.clear()
        self.exits.clear()
        for leader, state in sorted(states.items()):
            self.block(leader, state.copy())

    def block(self, leader, state):
        image, place = self.image, leader
        while True:
            self.at = place
            what, effect = image.decode(place)
            kind = effect.kind if effect is not None else None
            if what in (D.TRAP, D.DATA) or kind == 'trap':
                return []
            if what == D.RET or kind == 'return':
                self.leave(state, place, True)
                return []
            if what == D.BR:  # a tail call
                given = state.regs.get(8) == address('res')
                self.indirect(state, effect.rn)
                self.close(state)
                self.leave(state, place, given)
                return []
            if kind == 'branch':
                if self.function <= effect.target < self.end:
                    return [effect.target]
                given = state.regs.get(8) == address('res')
                self.call(state, effect.target, place, 0)
                self.leave(state, place, given)
                return []
            if kind == 'branch_if':
                if not self.function <= effect.target < self.end:  # that side is a final `B`
                    side, given = state.copy(), state.regs.get(8) == address('res')
                    self.call(side, effect.target, place, 0)
                    self.leave(side, place, given)
                if place + 4 >= self.end:
                    self.run_off(state)
                return [t for t in (effect.target, place + 4) if self.function <= t < self.end]
            self.word(state, what, effect, place, 0)
            place += 4
            if place in self.leaders:
                return [place]
            if place >= self.end:
                if kind != 'call' and what != D.BLR:  # it runs on into the next function
                    self.run_off(state)
                return []

    def run_off(self, state):
        """F runs into the next function: a way out with no result."""
        self.exits.add(self.end)

    def close(self, state):
        """An unsafe region makes unsafe every region that an address in one of its cells points to."""
        while state.unsafe:
            more = [held for cell, held in state.cells.items() if cell[1] in state.unsafe
                    and any(at[1] not in state.unsafe for at in named(held))]
            if not more:
                break
            for held in more:
                self.escapes(state, held)

    def word(self, state, what, effect, place, depth):
        self.one_word(state, what, effect, place, depth)
        self.close(state)

    def call(self, state, target, place, depth):
        self.one_call(state, target, place, depth)
        self.close(state)

    def one_word(self, state, what, effect, place, depth):
        self.moving = place  # the word that moves a value, in F or in a body read through
        if effect is not None and effect.kind in ('load', 'store', 'update') \
                and not modelled_access(self.image.word(place)):
            if effect.writes_sp:
                state.regs.pop(31, None)
            effect = None
        kind = effect.kind if effect is not None else None
        if kind == 'call':
            self.call(state, effect.target, place, depth)
        elif what == D.BLR:
            self.indirect(state, effect.rn)
        elif effect is not None:
            self.step(state, effect, place)
        else:
            word = self.image.word(place)
            if word & 0xFFFFF01F == 0xD503201F:  # a hint
                return
            if word >> 16 == 0xDAC1:  # §8.4.2: signing and authentication keep an address
                return
            self.reaches_outside(state, range(32))  # any of them may be used by it
            for register in range(31):  # a word that is not modelled
                state.regs.pop(register, None)

    # ---- tuples
    def element(self, state, at):
        """(base, element) when `at` is exactly an element of a tuple."""
        if at in state.tuples:
            return at, 0
        _, region, constant, loaded = at
        for index, term in enumerate(loaded):
            metadata, k = term
            if k < 0x30 or (k - 0x20) % 16:
                continue
            base = address(region, constant, loaded[:index] + loaded[index + 1:])
            if base in state.tuples and state.tuples[base][1] == metadata:
                count = state.tuples[base][6]
                if count is None or (k - 0x20) // 16 < count:
                    return base, (k - 0x20) // 16
        return None

    def within(self, state, at, base):
        found = self.element(state, at)
        return bool(found) and found[0] == base

    def consume(self, state, base):
        metadata = state.tuples[base]
        for at in list(state.live):  # at the place of another tuple that was not consumed: built into it
            if at != base and at in state.tuples and at not in state.spent and self.within(state, at, base):
                self.drop(state, at, 'notATupleElement')
        for at, value in list(state.live.items()):
            if self.within(state, at, base):
                if base not in state.spent:
                    element = self.element(state, at)[1]
                    self.consumed[value[0]].add((self.at, metadata, element, value[1], value[2]))
                del state.live[at]
        state.spent |= {base}

    def leave(self, state, place, given):
        self.exits.add(place)
        self.at = place
        if given:
            for base in list(state.tuples):
                if base[1] == 'res':
                    self.consume(state, base)
        value = state.live.get(address('res'))
        if value and not state.dirty and address('res') not in state.tuples:
            self.results.setdefault(place, {})[value[0]] = (value[1], value[2])

    # ---- values
    def drop(self, state, at, reason):
        value = state.live.pop(at, None)
        if value:
            self.lost(value[0], reason)

    def covered(self, state, at, copied=None):
        """A whole value, of the type `copied` when that is known, is written at `at`: every other value
        that may lie inside it is gone. The first element of a tuple does not reach the others."""
        tuple_ = state.tuples.get(at)
        first = bool(tuple_ and tuple_[5] and copied and copied[0] == 'meta' and copied[4] == tuple_[5][0])
        for place in list(state.live):
            if place == at or place[1] != at[1] or place[3] == at[3] and place[2] < at[2]:
                continue
            more = list(place[3])
            for term in at[3]:
                if term not in more:
                    break
                more.remove(term)
            else:
                if not (first and any(m == tuple_[1] and k >= 0x30 and not (k - 0x20) % 16 for m, k in more)):
                    self.drop(state, place, 'writtenOver')

    def put(self, state, at, value, copied=None):
        """A value arrives at an address."""
        old = state.live.get(at)
        if old and old[0] != value[0]:
            self.lost(old[0], 'writtenOver')
        self.covered(state, at, copied)
        self.write(state, at)
        if at[1] in state.unsafe:
            state.live.pop(at, None)
            self.lost(value[0], 'usedByCall')
            return
        state.live[at] = value
        if len(state.live) > VALUE_LIMIT:
            raise Declined('flowLimit')

    def write_bytes(self, state, at, size):
        """Bytes are written: every element base among them is. An element has the constant of its tuple base."""
        for constant in sorted({base[2] for base in state.tuples if base[1] == at[1]}):
            if at[2] <= constant < at[2] + size:
                self.write_element(state, address(at[1], constant, at[3]))

    def write_element(self, state, at):
        found = self.element(state, at)
        if found:
            if at in state.written:
                state.spent |= {found[0]}
            state.written |= {at}

    def write(self, state, at):
        """Something is written at an address."""
        self.write_element(state, at)
        if at[1] == 'res' and at != address('res') and not self.beside(state, at):
            state.dirty = True

    def beside(self, state, at):
        """§8.10: is `at` in the modifier of a `ModifiedContent<X, ...>` whose content X is the value that
        stands at offset 0 of the result region, by its initializer or by its last modifier?"""
        if not (at[1] == 'res' and at[2] >= 0 and len(at[3]) == 1 and at[3][0][1] == 0x24):
            return False
        identity, value = at[3][0][0], state.live.get(address('res'))
        head = 'SwiftUI.ModifiedContent<'
        if not (value and identity[0] == 'type' and identity[1].startswith(head)):
            return False
        content = first_argument(identity[1][len(head):])
        place, path = value[0], value[1]
        if path:
            return content.startswith('<<opaque return type of %s' % path[-1].split(':', 1)[1].removesuffix('F'))
        effect = self.image.decode(place)[1]
        name = effect is not None and effect.kind in ('call', 'branch') and self.image.symbol(effect.target) or ''
        match = re.match(r'\$s7SwiftUI(\d+)', name)
        if not match:
            return False
        end = match.end() + int(match.group(1))
        return name[end:end + 1] == 'V' and (content + '<').startswith('SwiftUI.%s<' % name[match.end():end])

    def reaches_outside(self, state, registers):
        """A word with a result the model does not follow read these registers."""
        for register in registers:
            self.escapes(state, state.regs.get(register))

    def escapes(self, state, value):
        """An address is where the flow does not follow it: its region is unsafe until it is made again."""
        for at in self.given_away(state, value):
            state.unsafe |= {at[1]}

    def overwrite(self, state, at, size):
        """Bytes are stored: every value whose first word they touch is gone."""
        for start in list(state.live):
            if start[1] == at[1] and start[3] == at[3] and at[2] < start[2] + 8 and start[2] < at[2] + size:
                self.drop(state, start, 'writtenOver')

    def forget_region(self, state, region):
        for at in list(state.live):
            if at[1] == region:
                self.drop(state, at, 'usedByCall')

    def clobber(self, state):
        for register in (*range(19), 30):
            state.regs.pop(register, None)
        if state.regs.get(21) == ('c', 0):  # a caller passes null in it to a callee that can throw
            del state.regs[21]

    def not_read_through(self, state, target):
        """What a function of the image that is not read through receives and loses beside that (§8.5). One
        that can write its caller's frame receives the address in `sp`."""
        if target in self.image.startset:
            registers, frame, received = self.image.lost_by_call(target)
            if frame or received:
                self.taken(state, (*received, 31) if frame else received, listed=False)
            for register in registers:
                state.regs.pop(register, None)

    # ---- calls
    def received(self, state, registers):
        takes, reach = ARGUMENTS, UNBOUNDED
        if registers is RECEIVED and self.takes:
            takes, reach = self.takes
        given = [at for r in registers if registers is not RECEIVED or r in takes for at in named(state.regs.get(r))]
        top = state.regs.get(31) if registers is RECEIVED else None
        for n in range(STACK_ARGUMENTS) if top else ():
            if top[0] == 'a' and not self.direct and shift(top, 8 * n) in self.saves:
                continue  # the body loads it back: no callee owns it as an argument
            if 8 * n < reach:
                given += named(self.held_in(state, top, 8 * n))
        return given

    def held_in(self, state, value, offset):
        """What a load of 8 bytes through an address or a lost one finds."""
        if value[0] == 'a':
            return state.cells.get(shift(value, offset))
        return lost_address(*(held for at in value[1] for held in (
            [one for cell, one in state.cells.items() if cell[1] == at[1]] if at[2] == LOWEST
            else [state.cells.get(shift(at, offset))])))

    def written_by_call(self, state, at):
        """Whoever is given an address may write there: no cell of its region at or above it is
        known afterwards. An address that stood in one is a lost address."""
        for cell in [c for c in state.cells if c[1] == at[1] and not (c[3] == at[3] and c[2] < at[2])]:
            self.wipe(state, cell)

    def wipe(self, state, cell):
        left = lost_address(state.cells.pop(cell, None))
        if left:
            state.cells[cell] = left

    def through_lost(self, state, value):
        """Something is stored through a lost address: anywhere in its regions."""
        for at in named(value):
            at = address(at[1], LOWEST)
            self.given_away(state, at)
            self.written_by_call(state, at)
            if at[1] == 'res':
                state.dirty = True

    def taken(self, state, registers, own=False, listed=True):
        """A callee reads or writes what these registers point to. One on a list takes a tuple that it is
        given with its metadata. With `own`, the address in `x8` is where it makes its result: that one write
        leaves the result region clean."""
        metadata = [v[1] for v in (state.regs.get(r) for r in registers) if v and v[0] == 'meta']
        result = state.regs.pop(8) if own else None
        queue = self.received(state, registers)
        made = len(queue) if own else None
        if own:
            state.regs[8] = result
            queue.append(result)
        if listed and registers is not RECEIVED:
            for value in [state.regs.get(r) for r in registers]:
                if value in state.tuples and state.tuples[value][1] in metadata:
                    self.consume(state, value)
        seen = set()
        for i, value in enumerate(queue):  # grows: what a received address leads to is received too
            if value in seen:
                continue
            seen.add(value)
            queue += self.exposed(value)
            self.forget_region(state, value[1])
            if value[1] == 'res' and i != made:
                state.dirty = True
            if value[1] == 'frame':  # an address in a frame cell that the callee can read
                for cell, held in state.cells.items():
                    if cell[1] == 'frame' and cell[2] >= value[2]:
                        queue += named(held)
        for value in queue:
            self.written_by_call(state, value)

    def metadata(self, place, proof, name=None):
        """('meta', identity, proof, call, spelled name, element names)."""
        text, parts = name if name else (None, None)
        identity = ('type', text) if text else ('call', place)
        return ('meta', identity, proof, place, text, tuple(parts) if parts else None,
                len(parts) if parts else None)

    def one_call(self, state, target, place, depth):
        image, regs = self.image, state.regs
        self.moving = place
        name = image.symbol(target)
        if name == CHKSTK:  # it keeps every other register and writes nothing at or above SP
            for register in (9, 16, 17, 30):
                regs.pop(register, None)
            return
        own = name is None and target in image.startset
        takes = image.receives(target) if own else \
            (frozenset(range(4)), 0) if accessor_import(name) else \
            (ARGUMENTS - {20}, UNBOUNDED) if name in image.thin and name not in RUNTIME else None
        if name in SIZED and place not in self.places and self.sized(state, name):
            return
        kept = {r: v for r, v in regs.items() if own and r < 8 and r not in takes[0] and named(v)}
        outer, self.takes = self.takes, takes
        direct, self.direct = self.direct, own
        try:
            read = self.called(state, target, place, depth, name)
        finally:
            self.takes, self.direct = outer, direct
        if not read:  # what the callee does not receive can come back: `pass(p) -> p`
            for register, value in kept.items():
                state.regs.setdefault(register, lost_address(value))

    def sized(self, state, name):
        """`memcpy`, `memmove`, `memset` and `bzero` with a constant length write and read that much."""
        regs = state.regs
        length, to = regs.get(SIZED[name]), regs.get(0)
        origin = regs.get(1) if name in ('memcpy', 'memmove') else None
        if not (length and length[0] == 'c' and 0 <= length[1] < 1 << 31 and to and to[0] == 'a'):
            return False
        if name in ('memcpy', 'memmove') and not (origin and origin[0] == 'a'):
            return False
        n = length[1]

        def inside(at, start):
            return at[1] == start[1] and not outside(at, start[3], start[2], n)

        if origin:
            for cell in {*state.cells, *self.saves}:
                if inside(cell, origin):
                    for held in (state.cells.get(cell), self.saves.get(cell)):
                        self.given_away(state, held)
        for start in list(state.live):
            if inside(start, to):
                self.drop(state, start, 'writtenOver')
        for cell in [c for c in {*state.cells, *self.saves} if inside(c, to)]:
            state.cells.pop(cell, None)
            if cell in self.saves:
                self.given_away(state, self.saves.pop(cell))
        self.write_bytes(state, to, n)
        if to[1] == 'res':
            state.dirty = True
        self.clobber(state)
        regs[0] = to
        return True

    def called(self, state, target, place, depth, name):
        image, regs = self.image, state.regs
        if place in self.places and name not in self.image.initializers:
            # Nobody knows that its result goes to `x8`, which may hold a left-over address.
            self.taken(state, RECEIVED)
            self.clobber(state)
        elif place in self.places:
            for at, value in list(state.live.items()):
                if value[0] == place:
                    del state.live[at]
            result = regs.get(8)
            own = result == address('res')
            if own:  # what the initializer writes there is the value: a fresh region
                state.dirty = False
            self.taken(state, RECEIVED, own)
            self.clobber(state)
            if result and result[0] == 'a':
                self.put(state, result, (place, (), place))
            else:
                self.lost(place, 'resultNotFollowed')
        elif name in image.modifiers:
            x20, x8 = regs.get(20), regs.get(8)
            if x20 in state.tuples:  # an inner tuple under a modifier: no element of it leaves
                self.modified_tuple(state, x20)
            value = state.live.get(x20) if x20 else None
            if value and x8 and x8[0] == 'a':
                del state.live[x20]  # the value moves; x20 keeps the address, as through any call
                del regs[8], regs[20]  # neither is received
                for given in (x8, x20):
                    for held in self.exposed(given) if given[0] == 'a' else ():
                        self.given_away(state, held)
                self.written_by_call(state, x8)
                if x20[0] == 'a':
                    self.written_by_call(state, x20)
                self.taken(state, RECEIVED)
                self.clobber(state)
                regs[20] = x20
                self.put(state, x8, (value[0], value[1] + ('modifier:' + name,), self.moving))
            else:
                self.taken(state, RECEIVED)
                self.clobber(state)
        elif name == 'swift_storeEnumTagMultiPayload' and only_payload_cases(regs.get(1)):
            # a payload case: only the tag is stored, behind the payload of the value at x0
            value = regs.get(0)
            if not (value and value[0] == 'a'):
                self.taken(state, (0, 1, 2))
            elif value[1] == 'res' and value != address('res'):
                state.dirty = True
            self.clobber(state)
        elif name in RELEASES:
            self.clobber(state)
        elif name in RETAINS:
            x0 = regs.get(0)
            self.clobber(state)
            if x0:
                regs[0] = x0
        elif name is not None:
            count = RUNTIME.get(name)
            self.taken(state, RECEIVED if count is None else tuple(range(count)))
            made = None
            if name.startswith('swift_getTupleTypeMetadata'):
                elements = None
                if name[-1] in '23':  # the element metadata is in x1 and on
                    given = [regs.get(1 + n) for n in range(int(name[-1]))]
                    if all(v and v[0] == 'meta' and v[4] for v in given):
                        elements = [v[4] for v in given]
                text = '(%s)' % ', '.join(elements) if elements else None
                count = int(name[-1]) if name[-1] in '23' else None
                flags = regs.get(1)
                if count is None and flags and flags[0] == 'c':
                    count = flags[1] & 0xFFFF
                made = ('meta', ('type', text) if text else ('call', place), 'tupleCall', place,
                        text, tuple(elements or ()), count)
            elif METADATA_CALLS.match(name):
                made = self.metadata(place, 'call')
            self.clobber(state)
            if made:
                regs[0] = made
        elif target in image.startset and image.is_mangled_helper(target):
            reference = regs.get(1)
            found = image.type_at(reference[1]) if reference and reference[0] == 'c' else None
            self.taken(state, (0, 1))
            self.clobber(state)
            regs[0] = self.metadata(place, 'mangledName', found)
            self.not_read_through(state, target)
        elif target in image.accessors:
            self.taken(state, image.accessors[target])
            self.clobber(state)
            regs[0] = self.metadata(place, 'call')
            self.not_read_through(state, target)
        elif target in image.startset and depth < 3 and self.through(state, target, depth + 1):
            return True
        else:
            self.taken(state, RECEIVED)
            self.clobber(state)
            self.not_read_through(state, target)
        return False

    def loaded_back(self, place, effect):
        """Is every register of the store at `place` loaded from where it was put, before the body
        ends, with nothing stored there in between and SP moved only in ways that are followed?"""
        pending = {effect.offset + 8 * i: r for i, r in enumerate(effect.registers)}  # from the SP before
        moved = effect.step  # SP now, from the SP before the store
        if moved is None:
            return False
        for at in range(place + 4, self.image.end(place), 4):
            what, later = self.image.decode(at)
            if what == D.RET or later is not None and later.kind in ('return', 'branch'):
                break
            if later is None or later.kind in ('load', 'store', 'update') \
                    and not modelled_access(self.image.word(at)):
                word = self.image.word(at)
                if not (word & 0xFFFFF01F == 0xD503201F or word >> 16 == 0xDAC1):
                    return False
                continue
            if later.kind in ('load', 'store', 'update') and later.rn == 31:
                if later.offset is None or later.step is None:
                    return False
                start = moved + later.offset
                if later.kind == 'load':
                    for i, register in enumerate(later.registers):
                        if later.width == 8 and not later.vector and pending.get(start + 8 * i) == register:
                            del pending[start + 8 * i]
                else:
                    size = len(later.registers) * later.width if later.kind == 'store' else max(later.size, 1)
                    if any(start < slot + 8 and slot < start + size for slot in pending):
                        return False
                moved += later.step
            elif later.writes_sp:
                if not (later.kind == 'add' and later.rd == 31 and later.rn == 31):
                    return False
                moved += A._signed(later.value & ((1 << 64) - 1), 64)
        return not pending

    def exposed(self, at):
        """The addresses saved at or above `at` in its region, which whoever has `at` can read."""
        return [one for cell, held in self.saves.items()
                if cell[1] == at[1] and (not set(cell[3]) <= set(at[3]) or at[2] <= cell[2]) for one in named(held)]

    def given_away(self, state, value):
        """An address leaves what the flow follows: its region's values are lost, and those of the saved
        addresses that whoever has it can read. Gives all these addresses."""
        queue, seen = named(value), set()
        for one in queue:
            if one not in seen:
                seen.add(one)
                self.forget_region(state, one[1])
                queue += self.exposed(one)
        return seen

    def sp_of_a_straight_run(self, function):
        """(does the run at `function` move `sp` by an amount that is not known, is `sp` proven to be back at
        its entry value at its end). Back means by way of `x29`: set from `sp` after the caller's was stored."""
        sp, fp, kept, written, unknown = 0, None, False, False, False  # from the SP at the entry
        for place in range(function, self.image.end(function), 4):
            what, effect = self.image.decode(place)
            kind = effect.kind if effect is not None else None
            if what == D.RET or kind in ('return', 'branch'):
                break
            if effect is None:
                continue
            value = A._signed(effect.value & ((1 << 64) - 1), 64) \
                if kind == 'add' and effect.value is not None else None
            if kind in ('load', 'store', 'update'):
                if kind == 'store' and effect.rn == 31 and effect.width == 8 and not effect.vector \
                        and 29 in effect.registers and not written:
                    kept = True
                if effect.rn == 31 and effect.step != 0:
                    sp = None if sp is None or effect.step is None else sp + effect.step
            elif effect.writes_sp:
                if value is not None and effect.rd == 31 and effect.rn in (29, 31):
                    base = sp if effect.rn == 31 else fp
                    sp = None if base is None else base + value
                else:
                    sp, unknown = None, True
                continue
            if 29 in effect.writes:
                written = True
                fp = sp + value if value is not None and effect.rn == 31 and kept and sp is not None else None
        return unknown, unknown and sp == 0

    def through(self, state, function, depth):
        """§8.4.2: outlined code, one straight run to its `RET` or final `B`."""
        unknown, back = self.sp_of_a_straight_run(function)
        if back:  # nothing that it does to `sp` is seen from outside: it is a callee on no list
            return False
        if not self.straight(function):
            return False
        trial, held = state.copy(), self.noted()
        outer = self.entries, self.saves
        direct, self.direct = self.direct, False
        takes, self.takes = self.takes, None  # a call in the body gets what stands in its registers
        self.entries, self.saves = self.entries + (state.regs.get(31),), dict(self.saves)
        try:
            followed = self.run_through(state, trial, function, depth)
            if not followed:
                vars(self).update(held)
            if followed and unknown:  # it can leave `sp` moved
                state.regs.pop(31, None)
            return followed
        finally:
            self.entries, self.saves = outer
            self.takes, self.direct = takes, direct

    def straight(self, function):
        """Is the body at `function` one straight run to its `RET` or to a final `B` that leaves it?"""
        end = self.image.end(function)
        for place in range(function, end, 4):
            what, effect = self.image.decode(place)
            kind = effect.kind if effect is not None else None
            if what == D.RET or kind == 'return':
                return True
            if kind == 'branch':
                return not function <= effect.target < end
            if kind in ('trap', 'branch_if') or what in (D.TRAP, D.DATA, D.BR):
                return False
        return False

    def run_through(self, state, trial, function, depth):
        for place in range(function, self.image.end(function), 4):
            what, effect = self.image.decode(place)
            kind = effect.kind if effect is not None else None
            if what == D.RET or kind == 'return':
                break
            if kind == 'branch':
                self.call(trial, effect.target, place, depth)
                break
            try:
                self.word(trial, what, effect, place, depth)
            except Declined as error:
                if str(error) == 'flowLimit':
                    raise
                return False
        state.__dict__.update(trial.__dict__)
        return True

    def indirect(self, state, register):
        regs = state.regs
        target = regs.get(register)
        if target and (target[0] == 'c' and target[1] in self.image.startset or target[0] == 'import'):
            to = target[1] if target[0] == 'c' else target
            return self.call(state, to, self.at, len(self.entries))
        if not (target and target[0] == 'witness'):
            self.taken(state, RECEIVED)
            self.clobber(state)
            return
        slot, x0, x1, x2 = target[2], regs.get(0), regs.get(1), regs.get(2)
        if slot == 0x8 and x0 and x0[0] == 'l':
            self.taken(state, (0,))
        if slot in (0x10, 0x18, 0x20, 0x28) and x1 and x1[0] == 'l':
            self.taken(state, (1,))
        if slot == 0x8 or slot in (0x10, 0x18, 0x20, 0x28):  # these read or write what they are given
            for given in (x0, x1):
                for held in self.exposed(given) if given and given[0] == 'a' else ():
                    self.given_away(state, held)
        if slot == 0x8:  # destroy: never a consumption
            if x0 and x0[0] == 'a':
                self.written_by_call(state, x0)
                state.live.pop(x0, None)
                if x0 in state.tuples and x1 and x1[0] == 'meta' and state.tuples[x0][1] == x1[1]:
                    for at in list(state.live):
                        if self.within(state, at, x0):
                            del state.live[at]
                    state.spent |= {x0}
            self.clobber(state)
        elif slot in (0x10, 0x18, 0x20, 0x28) and x0 and x0[0] == 'a':
            value, whole = None, False
            if x1 and x1[0] == 'a':
                if x1 in state.tuples:
                    self.inner_tuple(state, x1, x2)
                if x1 in state.tuples and x2 and x2[0] == 'meta':
                    tuple_ = state.tuples[x1]
                    whole = whole_tuple(tuple_, x2)
                if whole:
                    self.consume(state, x1)
                else:
                    value = state.live.get(x1)
                    if slot >= 0x20:
                        state.live.pop(x1, None)
                        if x1 in state.tuples:
                            state.spent |= {x1}
            if x0 and x0[0] == 'a':
                self.written_by_call(state, x0)
                if value:
                    self.put(state, x0, (value[0], value[1], self.moving), x2)
                else:
                    self.drop(state, x0, 'writtenOver')
                    self.covered(state, x0, x2)
                    self.write(state, x0)
                    if x0 == address('res'):
                        state.dirty = True
            self.clobber(state)
            if x0:
                regs[0] = x0
        elif slot == 0x38 and regs.get(1) == ('c', 0):  # storeEnumTagSinglePayload of the payload case
            self.clobber(state)
        elif slot in WITNESSES:
            self.taken(state, WITNESSES[slot])
            self.clobber(state)
        else:
            self.taken(state, RECEIVED)
            self.clobber(state)
            if slot in (0x10, 0x18, 0x20, 0x28) and x0 and x0[0] == 'l':
                regs[0] = x0

    def lose_elements(self, state, base):
        for at in list(state.live):
            if self.within(state, at, base):
                self.drop(state, at, 'notATupleElement')
        state.spent |= {base}

    def modified_tuple(self, state, base):
        self.lose_elements(state, base)
        state.live.pop(base, None)

    def inner_tuple(self, state, base, moved):
        """A tuple that is copied or taken whole as another type does not lend its first element."""
        tuple_ = state.tuples[base]
        name = tuple_[1][1] if tuple_[1][0] == 'type' else None
        moved = moved if moved and moved[0] == 'meta' else None
        if moved and whole_tuple(tuple_, moved):
            return
        if moved and moved[4] and tuple_[5] and moved[4] == tuple_[5][0]:  # element 0 itself
            return
        self.lose_elements(state, base)
        state.live.pop(base, None)

    # ---- words
    def dynamic(self, state, place):
        region = ('dynamic', place)
        self.regions.add(region)
        if len(self.regions) > REGION_LIMIT:
            raise Declined('flowLimit')
        for table in (state.live, state.cells, state.tuples):
            for key in [k for k in table if k[1] == region]:
                del table[key]
        state.spent = frozenset(k for k in state.spent if k[1] != region)
        state.unsafe = state.unsafe - {region}
        state.written = frozenset(k for k in state.written if k[1] != region)
        return address(region)

    def step(self, state, effect, place):
        regs, kind = state.regs, effect.kind
        if kind in ('load', 'store', 'update'):
            return self.memory(state, effect, place)
        word, value, rd = self.image.word(place), None, effect.rd
        plain = word & 0xDFE0FC00 == 0xCB000000 and rd != 31
        # The only form that takes `sp` is the extended one; it may shift.
        if plain or word & 0xDFE0E3E0 == 0xCB2063E0 and word >> 10 & 7 <= 4 and (rd != 31 or not word >> 29 & 1):
            one = regs.get(word >> 5 & 31)  # SUB or SUBS of two registers
            if one and one[0] == 'a' and one[1] != 'res':
                regs[word & 31] = self.dynamic(state, place)  # the effect of SUBS has no `rd`
                return
        if kind == 'constant':
            value = ('c', effect.value)
        elif kind == 'move':
            value = None if effect.rm == 31 or not word >> 31 else regs.get(effect.rm)
        elif kind == 'add' and word >> 31:
            source = regs.get(effect.rn)
            if source and source[0] == 'a':
                value = shift(source, A._signed(effect.value & ((1 << 64) - 1), 64))
            elif source and source[0] == 'c':
                value = ('c', (source[1] + effect.value) & ((1 << 64) - 1))
        elif kind in ('add_shifted', 'add_extended') and effect.operation == 'add' and not effect.value and word >> 31:
            one = regs.get(effect.rn)
            two = regs.get(effect.rm)
            for base, offset in ((one, two), (two, one)):
                if base and base[0] == 'a' and offset and offset[0] == 'offset':
                    metadata, k = offset[1], offset[2]
                    term = metadata[1], k
                    value = address(base[1], base[2], tuple(sorted(base[3] + (term,), key=repr)))
                    if metadata[5] is not None and k >= 0x30 and not (k - 0x20) % 16:
                        other = state.tuples.get(base)
                        beyond = metadata[6] is not None and (k - 0x20) // 16 >= metadata[6]
                        if beyond or (other and other[1] != metadata[1]):
                            state.spent |= {base}  # no element of it counts
                        state.tuples[base] = metadata
        if kind in ('add', 'add_shifted', 'add_extended') and word >> 31 and (rd != 31 or effect.writes_sp):
            given = [regs.get(r) for r in sources(word, kind)]
            if any(one and one[0] == 'l' for one in given):  # still an address there, or something else
                value = lost_address(*given)
                if kind == 'add':
                    value = lost_shift(value, A._signed(effect.value & ((1 << 64) - 1), 64))
                else:  # by an amount that is not known
                    value = 'l', frozenset(address(at[1], LOWEST) for at in value[1])
        if value is None:
            self.reaches_outside(state, sources(word, kind))
        for register in effect.writes:
            regs.pop(register, None)
        if effect.writes_sp:
            regs.pop(31, None)
        if value is not None and rd is not None and (rd != 31 or kind in ('add', 'add_extended', 'logical')):
            regs[rd] = value

    def indexed(self, state, word, kind):
        """The address of a load or store at `[Xn, Xm]`: that of `ADD Xd, Xn, Xm` when one is an
        address and the other a loaded offset and nothing shifts or extends; else one that is lost in its
        region for a load and none for a store."""
        rn, rm = word >> 5 & 31, word >> 16 & 31
        one, two = state.regs.get(rn), state.regs.get(rm) if rm != 31 else None
        if word >> 13 & 7 == 3 and not word >> 12 & 1:
            for base, offset in ((one, two), (two, one)):
                if base and base[0] == 'a' and offset and offset[0] == 'offset':
                    term = offset[1][1], offset[2]
                    return address(base[1], base[2], tuple(sorted(base[3] + (term,), key=repr)))
        if kind == 'store':  # it can write anywhere in the region
            self.reaches_outside(state, (rn,) if rm == 31 else (rn, rm))
            return None
        found = lost_address(one, two)
        return found and ('l', frozenset(address(at[1], LOWEST) for at in found[1]))

    def read_unseen(self, state, value, effect):
        """A load from an address or a lost one takes an address out of a cell and gives a register that
        does not hold it: a vector register, one of another width, or only a part of the cell."""
        size, plain = len(effect.registers) * effect.width, effect.width == 8 and not effect.vector
        for at in named(value):
            for cell, held in list(state.cells.items()):
                if cell[1] != at[1] or not named(held):
                    continue
                if at[2] == LOWEST:
                    touched, followed = True, plain
                else:
                    touched = cell[3] == at[3] and cell[2] < at[2] + size and at[2] < cell[2] + 8
                    followed = plain and not (cell[2] - at[2]) % 8
                if touched and not followed:
                    self.escapes(state, held)

    def memory(self, state, effect, place):
        regs = state.regs
        base = regs.get(effect.rn) if effect.rn is not None else None
        at = shift(base, effect.offset) if base and base[0] == 'a' and effect.offset is not None else None
        lost = base if base and base[0] == 'l' else None
        word = self.image.word(place)
        if word & 0x3B200C00 == 0x38200800 and effect.kind in ('load', 'store'):
            at, lost = self.indexed(state, word, effect.kind), None
            if at and at[0] == 'l':
                at, lost = None, at
        loaded = {}
        if effect.kind == 'load':
            self.read_unseen(state, at or lost and lost_shift(lost, effect.offset or 0), effect)
            for i, register in enumerate(effect.registers):
                value = None
                if at is not None:
                    if effect.width == 8 and not effect.vector:
                        value = self.held_in(state, at, i * effect.width)
                        if at[1] in state.unsafe:  # a store that nobody saw may have changed it
                            value = lost_address(value)
                elif lost:
                    if effect.width == 8 and not effect.vector:
                        value = lost_address(self.held_in(state, lost, (effect.offset or 0) + 8 * i))
                elif base is not None and effect.offset is not None and not effect.vector:
                    offset = effect.offset + i * effect.width
                    if base[0] == 'c' and effect.width == 8 and self.image.imported(base[1] + offset):
                        value = ('import', self.image.imported(base[1] + offset))
                    if base[0] == 'meta' and offset == -8 and effect.width == 8:
                        value = ('table', base)
                    elif base[0] == 'meta' and effect.width == 4 and offset > 0:
                        value = ('offset', base, offset)
                        key = base[1], offset
                        self.loads[key] = min(place, self.loads.get(key, place))
                    elif base[0] == 'table' and effect.width == 8:
                        value = ('witness', base[1], offset)
                loaded[register] = value
        elif at is not None:
            size = len(effect.registers) * effect.width if effect.kind == 'store' else max(effect.size, 1)
            self.overwrite(state, at, size)
            for cell in [c for c in (*state.cells, *self.saves)
                         if c[1] == at[1] and c[3] == at[3] and c[2] < at[2] + size and at[2] < c[2] + 8]:
                if at[2] <= cell[2] and cell[2] + 8 <= at[2] + size:
                    state.cells.pop(cell, None)
                else:  # a cell that is only partly written
                    self.wipe(state, cell)
                if cell in self.saves:  # another write to the place of a saved address
                    self.given_away(state, self.saves.pop(cell))
            self.write_bytes(state, at, size)
            if at[1] == 'res' and not self.beside(state, at):
                state.dirty = True
            top = self.entries[-1] if self.entries else None  # SP at the entry of the body read through
            saving = bool(effect.kind == 'store' and not effect.vector and effect.width == 8 and effect.rn == 31
                          and top and top[0] == 'a' and at[1] == top[1] and at[3] == top[3]
                          and at[2] + 8 * len(effect.registers) <= top[2]
                          and all(19 <= r <= 30 for r in effect.registers) and self.loaded_back(place, effect))
            if effect.kind == 'store' and not effect.vector and effect.width == 8:
                for i, register in enumerate(effect.registers):
                    value = regs.get(register) if register != 31 else None
                    if value is not None:
                        cell = shift(at, 8 * i)
                        state.cells[cell] = value
                        if named(value) and cell[1] != 'frame':  # stored outside the frame
                            if saving:
                                self.saves[cell] = value
                            else:
                                self.escapes(state, value)
        elif effect.kind == 'store':
            if not effect.vector:
                for register in effect.registers:
                    self.escapes(state, regs.get(register) if register != 31 else None)
            self.through_lost(state, lost)
        for register in effect.writes:
            regs.pop(register, None)
        if effect.rn is not None and effect.step != 0 and base is not None:
            if base[0] == 'l':
                regs[effect.rn] = lost_shift(base, effect.step or 0)
            elif effect.step is not None and base[0] == 'a':
                regs[effect.rn] = shift(base, effect.step)
            else:
                regs.pop(effect.rn, None)
        for register, value in loaded.items():
            if value is not None and register != 31:
                regs[register] = value

    # ---- what a row states
    def slot_of(self, consumed) -> tuple[dict, list]:
        """`slot` and its evidence, from consumptions that give one M, element and path."""
        points = sorted({point for point, *_ in consumed})
        _, metadata, element, path, moved = min(consumed, key=lambda one: (one[0], one[4], one[1][3]))
        slot = {'function': '0x%x' % self.function, 'element': element,
                'tuple': {'proof': metadata[2], 'metadata': '0x%x' % metadata[3]},
                'instance': ['0x%x' % p for p in points], 'path': list(path)}
        if metadata[4] and metadata[5] and element < len(metadata[5]):
            slot['tuple']['type'] = metadata[4]
            slot['elementType'] = metadata[5][element]
        evidence = ['slot:0x%x' % moved]
        if element:
            evidence.append('offset:0x%x' % self.loads[metadata[1], 0x20 + 16 * element])
        return {'slot': slot}, evidence

    def outcome(self, place) -> tuple[dict, list]:
        """(the key of the row, the entries added to its evidence)."""
        if self.declined:
            return {'slotUnknown': self.declined}, []
        consumed = self.consumed.get(place)
        if consumed:
            if len({(m[1], e, path) for _, m, e, path, _ in consumed}) != 1:
                return {'slotUnknown': 'severalElements'}, []
            return self.slot_of(consumed)
        if self.exits and all(place in self.results.get(x, {}) for x in self.exits):
            found = [self.results[x][place] for x in sorted(self.exits)]
            if len({path for path, _ in found}) == 1:
                return ({'result': {'function': '0x%x' % self.function, 'path': list(found[0][0])}},
                        ['slot:0x%x' % min(moved for _, moved in found)])
        for reason in REASONS:
            if reason in self.reasons.get(place, ()):
                return {'slotUnknown': reason}, []
        return {'slotUnknown': 'notATupleElement'}, []


def add_slots(data: bytes, rows: list, reader, types: list) -> None:
    """Add `slot`, `result` or `slotUnknown` to every `action` and `closure` row. `reader` is M's
    reader of the image and `types` the types of its document."""
    targets = []  # (row, place of the initializer, function, reached through a shared tail)
    for row in rows:
        if row['kind'] not in ('action', 'closure'):
            continue
        entries = dict(e.split(':', 1) for e in row.get('evidence', ()) if ':' in e)
        if 'call' in entries and 'function' in entries:
            targets.append((row, int(entries['call'], 16), int(entries['function'], 16), 'through' in entries))
    if not targets:
        return
    image = Image(data, reader, types)
    places = collections.defaultdict(set)
    for _, place, function, through in targets:
        if not through:
            places[function].add(place)
    import swift_view_trees_paths as paths  # it builds on FunctionFlow
    flows, by_path = {}, {}
    for row, place, function, through in targets:
        if through:
            row['slotUnknown'] = 'sharedTail'
            continue
        if function not in flows:
            flows[function] = FunctionFlow(image, function, places[function])
        keys, evidence = flows[function].outcome(place)
        if keys.get('slotUnknown') in LOSSES:  # which loss comes first is for the reader itself
            keys = {'slotUnknown': 'notProven'}
            if function not in by_path:  # §8.12 reads again what §8.10 leaves unproven
                by_path[function] = paths.PathFlow(image, function, places[function])
            found = by_path[function].claim(place)
            if found:
                keys, evidence = found
        row.update(keys)
        if evidence:
            entries = row['evidence']
            at = len(entries) - 1 if entries and entries[-1] == 'sharedFunction' else len(entries)
            entries[at:at] = evidence
