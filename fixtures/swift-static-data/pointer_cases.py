"""The hand-made image that states its pointers as opcodes, and its cases (M §4.2).

As in shape_cases.py, the image is assembled word by word, what the contracts say about it is written
out here, and each case states what a change of the image changes. No reader is run. The image has an
`LC_DYLD_INFO_ONLY` command and no chained fixups. A case writes other opcode streams into
`__LINKEDIT`, or changes a command or a slot, and states which slots then have which fixup:

    p0 to p7    a rebase shows as a `pointer` use of the data cell that the slot holds
    q0 to q3    a type name refers to each one, so its row shows what the slot resolves to
    slot.get, slot.back
                two stubs name them; a helper behind a stub looks a type up only when its slot
                resolves to the lookup function

cases.py writes what this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_pointer_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

NAME = "synthetic-opcodes"
DYLD_INFO, DYLD_INFO_ONLY, CHAINED = 0x22, 0x80000022, 0x80000034
UNKNOWN = 0x7F          # a load command that no reader knows
AREA = 0x1000           # room in __LINKEDIT for the streams of a case
STREAMS = ("rebase", "bind", "weak", "lazy")      # the order of their fields in the command
P, Q = range(8), range(4)
SYMBOLS = ("$sSiMn", "$sSSMn", "$sSdMn", "$sSbMn")
TYPES = {"$sSiMn": "Swift.Int", "$sSSMn": "Swift.String", "$sSdMn": "Swift.Double", "$sSbMn": "Swift.Bool"}
GET = H.GET


# ------------------------------------------------------------------ opcodes


def uleb(value, width=0):
    """ULEB128; `width` pads it to so many bytes."""
    out = bytearray()
    while True:
        out.append(value & 0x7F)
        value >>= 7
        if not value and len(out) >= width:
            return bytes(out)
        out[-1] |= 0x80


def sleb(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if (value == 0 and not byte & 0x40) or (value == -1 and byte & 0x40):
            return bytes(out + bytes([byte]))
        out.append(byte | 0x80)


def op(code, immediate=0, *numbers):
    return bytes([code | immediate]) + b"".join(numbers)


DONE = op(0x00)


class R:
    """The rebase opcodes."""
    type = staticmethod(lambda n=1: op(0x10, n))
    segment = staticmethod(lambda index, offset, width=0: op(0x20, index, uleb(offset, width)))
    grow = staticmethod(lambda value: op(0x30, 0, uleb(value)))
    grow_words = staticmethod(lambda n: op(0x40, n))
    times = staticmethod(lambda n: op(0x50, n))
    times_number = staticmethod(lambda n: op(0x60, 0, uleb(n)))
    once_and_grow = staticmethod(lambda value: op(0x70, 0, uleb(value)))
    times_skipping = staticmethod(lambda n, skip: op(0x80, 0, uleb(n), uleb(skip)))


class Bd:
    """The bind opcodes."""
    library = staticmethod(lambda n: op(0x10, n))
    library_number = staticmethod(lambda n: op(0x20, 0, uleb(n)))
    library_special = staticmethod(lambda n: op(0x30, n))
    symbol = staticmethod(lambda name, flags=0: op(0x40, flags, name.encode() + b"\0"))
    type = staticmethod(lambda n=1: op(0x50, n))
    addend = staticmethod(lambda value: op(0x60, 0, sleb(value)))
    segment = staticmethod(lambda index, offset: op(0x70, index, uleb(offset)))
    grow = staticmethod(lambda value: op(0x80, 0, uleb(value)))
    do = staticmethod(lambda n=0: op(0x90, n))
    do_and_grow = staticmethod(lambda value: op(0xA0, 0, uleb(value)))
    do_and_grow_words = staticmethod(lambda n: op(0xB0, n))
    do_times_skipping = staticmethod(lambda n, skip: op(0xC0, 0, uleb(n), uleb(skip)))


# ------------------------------------------------------------------ the code and the image


def call(tag, helper, cell):
    return [(f"{tag}.cell", H.address(0, cell)), (f"{tag}.ref", H.address(1, "refA")), (f"{tag}.call", H.bl(helper))]


FUNCTIONS = {
    "main": call("a", "helper", "cellA") + call("b", "helperBack", "cellB")
    + [(f"n{i}.use", H.address(8, f"ref.n{i}")) for i in Q] + [H.RET],
    "helper": H.lookup_helper("stub.get"),
    "helperBack": H.lookup_helper("stub.back"),
}


class Image(H.Image):
    """No chained fixups; a command for the opcodes and one that no reader knows, 48 bytes each."""

    def __init__(self):
        super().__init__(pointer_format=None)

    def _commands_size(self, used):
        return super()._commands_size(used) + 96

    def _header(self, used, extent, placed, commands_size, fixups_size):
        header = bytearray(super()._header(used, extent, placed, commands_size - 96, fixups_size))
        count, size = struct.unpack_from("<II", header, 16)
        struct.pack_into("<II", header, 16, count + 2, size + 96)
        for number in (DYLD_INFO_ONLY, UNKNOWN):
            header += struct.pack("<II40x", number, 48)
        return bytes(header)


def literal_load(target, pc):
    """`LDR X16` of the literal at `target`."""
    return 0x58000000 | ((target - pc) // 4 & 0x7FFFF) << 5 | 16


def layout(at):
    image = Image()
    text = image.section("__TEXT", "__text", 4)
    for name, words in FUNCTIONS.items():
        text.label(name)
        for labels, word_ in H.walk(words):
            for label in labels:
                if label != name:
                    text.label(label)
            pc = at.get("main", 0) + len(text.data)
            text.u32(word_ if isinstance(word_, int) else word_(pc, at) if at else 0)
    text.label("code.end")

    const = image.section("__TEXT", "__const")
    const.label("slot.back").u64(0)          # in front of its stub, so that the literal lies behind
    const.label("refA").rel("si").u32(2)
    for i in Q:
        const.label(f"ref.n{i}").rel(f"n{i}").u32(5)
    const.label("module").u32(0).rel(None).rel("module.name")
    const.label("module.name").text("Demo").align(4)
    const.label("point").u32(0x51).rel("module").rel("point.name").rel(None).rel(None).u32(0, 0)
    const.label("point.name").text("Point").align(8)

    stubs = image.section("__TEXT", "__stubs", 4)
    for label, slot in (("stub.get", "slot.get"), ("stub.back", "slot.back")):
        stubs.label(label)
        if at:
            stubs.u32(H.NOP, literal_load(at[slot], at[label] + 4), H.BR16)
        else:
            stubs.raw(bytes(12))

    names = image.section("__TEXT", "__swift5_typeref", 2)
    names.label("si").text("Si")
    for i in Q:
        names.label(f"n{i}").mangled((2, f"q{i}"))

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.get").u64(0)
    for i in P:
        got.label(f"p{i}").u64(at.get(f"t{i}", 0))
    for i in Q:
        got.label(f"q{i}").u64(at.get("point", 0))
    got.label("slot.spare").u64(0, 0)

    data = image.section("__DATA", "__data")
    for i in P:
        data.label(f"t{i}").u64(7)
    data.label("cellA").u64(0)
    data.label("cellB").u64(0)
    image.section("__DATA", "__bss", H.B.PAGE).label("zero").u64(0)
    return image


def build():
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data = built.addresses, bytearray(built.data)
    header = H.header_of(data, "__TEXT", "__stubs")
    struct.pack_into("<I", data, header + 64, 8)
    struct.pack_into("<I", data, header + 72, 12)
    header = H.header_of(data, "__DATA", "__bss")
    struct.pack_into("<I", data, header + 48, 0)
    struct.pack_into("<I", data, header + 64, 1)
    struct.pack_into("<Q", data, H.segment(data, "__DATA") + 48, H.B.PAGE)
    starts, previous = bytearray(), H.B.BASE
    for name in FUNCTIONS:
        starts += H.uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    for number, blob in ((0x26, bytes(starts)), (0x29, b"")):
        struct.pack_into("<II", data, H.command(data, number) + 8, len(data), len(blob))
        data += blob
    area = len(data)
    data += bytes(AREA)
    linkedit = H.segment(data, "__LINKEDIT")
    size = len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0]
    struct.pack_into("<Q", data, linkedit + 32, max(struct.unpack_from("<Q", data, linkedit + 32)[0],
                                                    -(-size // H.B.PAGE) * H.B.PAGE))
    struct.pack_into("<Q", data, linkedit + 48, size)
    return data, area, at, dict(built.offsets)


MADE, AREA_AT, AT, OFFSET = build()
SEGMENTS = [(MADE[where + 8:where + 24].rstrip(b"\0").decode(), *struct.unpack_from("<QQ", MADE, where + 24))
            for where, number in H.commands(MADE) if number == 0x19]
INFO = H.command(MADE, DYLD_INFO_ONLY)
SPARE = H.command(MADE, UNKNOWN)


def where(label, more=0):
    """The segment index and the offset in it of a label, as the opcodes state an address."""
    value = AT[label] + more
    index = next(i for i, (_, start, size) in enumerate(SEGMENTS) if start <= value < start + size)
    return index, value - SEGMENTS[index][1]


def rebase(*labels):
    """A rebase stream with one fixup at each label."""
    return R.type() + b"".join(R.segment(*where(label)) + R.times(1) for label in labels) + DONE


def bound(symbol, label, *before):
    """The opcodes of one fixup of a bind stream, with type 1."""
    return b"".join(before) + Bd.symbol("_" + symbol) + Bd.type() + Bd.segment(*where(label)) + Bd.do()


def stubs():
    """Both stub slots, bound to the lookup function."""
    return Bd.symbol(GET) + Bd.type() + Bd.segment(*where("slot.get")) + Bd.do() \
        + Bd.symbol(GET) + Bd.segment(*where("slot.back")) + Bd.do()


def binds(*entries):
    """The bind stream: both stubs, then the entries."""
    return stubs() + b"".join(entries) + DONE


ALL_P = tuple(f"p{i}" for i in P)
ALL_Q = tuple(f"q{i}" for i in Q)
BASE_STREAMS = {"rebase": rebase(*ALL_P, *ALL_Q), "bind": binds(), "weak": b"", "lazy": b""}


def stream_edits(changed):
    """The command fields and the bytes of the area for the base streams with some of them replaced."""
    fields, blob = [], bytearray()
    for name in STREAMS:
        code = {**BASE_STREAMS, **changed}[name]
        fields += [AREA_AT + len(blob) if code else 0, len(code)]
        blob += code
    assert len(blob) <= AREA
    return struct.pack("<8I", *fields), bytes(blob)


def assemble():
    data = bytearray(MADE)
    fields, blob = stream_edits({})
    data[INFO + 8:INFO + 40] = fields
    data[AREA_AT:AREA_AT + len(blob)] = blob
    return bytes(data)


DATA = assemble()
# One fixup for every 4 bytes of the image.
LIMIT = len(DATA) // 4


def places():
    found = []
    for segment, section, writable in (("__TEXT", "__const", False), ("__TEXT", "__swift5_typeref", False),
                                       ("__DATA", "__data", True), ("__DATA", "__bss", True)):
        header = H.header_of(DATA, segment, section)
        start, size = struct.unpack_from("<QQ", DATA, header + 32)
        found.append((f"{segment},{section}", start, start + size, writable))
    return found


# From here the helpers of cases.py speak of this image.
H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, NAME
H.PLACES, H.CODE = places(), (AT["main"], AT["code.end"])


# ------------------------------------------------------------------ what the contracts say


REBASE = ("rebase",)


def state():
    """As built: which slot has which fixup."""
    return {"p": set(P), "q": {i: REBASE for i in Q}, "get": True, "back": True, "declined": None,
            "written": ()}


def symbolic_name(i, found):
    """The reference row of the type name n<i> and its name, for what its slot resolves to."""
    slot = hex(AT[f"q{i}"])
    if found == REBASE:
        row = H.symbolic(2, "point", address=hex(AT["point"]), targetKind="typeDescriptor", slot=slot, indirect=True)
        return row, H.type_name("_____", "Demo.Point", [{**H.POINT, "address": hex(AT["point"]), "form": "indirect"}])
    kind, value = found
    if kind == "bind":
        text = TYPES[value]
        row = H.symbolic(2, slot=slot, indirect=True, symbol=value, targetKind="typeDescriptor")
        return row, H.type_name("_____", text, [{"form": "indirect", "kind": "nominal", "symbol": value,
                                                  "name": text}])
    row = H.symbolic(2, slot=slot, indirect=True, declined=value)
    return row, H.type_name("_____", references=[{"form": "indirect", "declined": value}],
                            declined=f"reference:{value}")


def model_of(now):
    point = hex(AT["point"])
    H.POINT = {"address": point, "form": "direct", "kind": "struct", "name": "Demo.Point"}
    proven = {"refA": H.record("typeNameReference", 8, [H.name_of("si")], ["si"]),
              "si": H.record("typeName", 3, name=H.type_name("Si", "Swift.Int"))}
    facts, reasons = [], {}
    for i in Q:
        found = ("no", now["declined"]) if now["declined"] else now["q"].get(i, ("no", "slotNotAFixup"))
        row, name = symbolic_name(i, found)
        proven[f"ref.n{i}"] = H.record("typeNameReference", 8, [H.name_of(f"n{i}")], [f"n{i}"])
        proven[f"n{i}"] = H.record("typeName", 6, [row], name=name)
        facts.append((f"ref.n{i}", "formed", f"n{i}.use", 8))
        if found == REBASE:
            facts.append(("point", "pointer", f"q{i}", None))
    if not now["declined"]:
        facts += [(f"t{i}", "pointer", f"p{i}", None) for i in sorted(now["p"])]
    lookups = 0
    cells = []
    for tag, cell, leads in (("a", "cellA", now["get"]), ("b", "cellB", now["back"])):
        facts += [(cell, "formed", f"{tag}.cell", 0), ("refA", "formed", f"{tag}.ref", 1)]
        if leads and not now["declined"]:
            facts += [(cell, "cell", f"{tag}.call", 0), ("refA", "reference", f"{tag}.call", 1)]
            if cell in now["written"]:
                reasons[cell] = "cellNotZero"
            else:
                proven[cell] = H.record("typeNameCell", 8, proof=[f"{tag}.call", "refA"], lookup=hex(AT["refA"]))
            lookups += 1
        cells.append(cell)
    if now["declined"]:
        reasons = {cell: "pointersNotRead" for cell in cells}
    return {"proven": proven, "facts": facts, "reasons": reasons,
            "code": {"functions": len(FUNCTIONS), "words": sum(map(len, FUNCTIONS.values())), "data": 0,
                     "refused": 0, "lookupFunctions": lookups},
            "captures": {"records": 0}}


H.BASE, H.CASES = model_of(state()), []


def document():
    return H.document(H.BASE)


def case(name, rule, streams=None, edits=(), p=None, q=None, get=True, back=True, declined=None,
         written=()):
    """`p` is the set of rebased p slots; `q` changes what the q slots have, None for no fixup; the loader writes
    to the cells in `written`."""
    now = state()
    now.update(get=get, back=back, declined=declined, written=written)
    if p is not None:
        now["p"] = set(p)
    for i, found in (q or {}).items():
        if found is None:
            del now["q"][i]
        else:
            now["q"][i] = found
    made = []
    if streams:
        fields, blob = stream_edits(streams)
        made = [[INFO + 8, fields.hex()], [AREA_AT, blob.hex()]]
    expected = model_of(now)

    def change(model):
        model.clear()
        model.update(expected)

    H.case("opcodes-" + name, rule, made + list(edits), change)


def word(at, form, *values):
    return [at, struct.pack("<" + form, *values).hex()]


def value(label, number):
    """The eight bytes of a slot."""
    return word(OFFSET[label], "Q", number)


def bind(symbol):
    return ("bind", symbol)


def no(reason):
    return ("no", reason)


def lost(*indices):
    return {i: None for i in indices}


DECLINES = "fixupOpcodes"


def declines(name, rule, streams=None, edits=()):
    case(name, rule, streams, edits, declined=DECLINES)


case("image-as-built", "M 4.2 rebases, binds and stubs of NOP and a literal")

# ------------------------------------------------------------------ rebase opcodes

Q_REBASED = b"".join(R.segment(*where(label)) + R.times(1) for label in ALL_Q) + DONE


def rebases(name, rule, code, p):
    """`code` states the p slots; the q slots follow it, unless the case is about its end."""
    case(name, rule, {"rebase": code + Q_REBASED}, p=p)


START = R.type() + R.segment(*where("p0"))
rebases("rebase-type-and-segment", "M 4.2 0x10 and 0x20", START + R.times(1), [0])
rebases("rebase-grow-by-a-number", "M 4.2 0x30", START + R.grow(16) + R.times(1), [2])
rebases("rebase-grow-by-words", "M 4.2 0x40", START + R.grow_words(3) + R.times(1), [3])
rebases("rebase-times-the-immediate", "M 4.2 0x50", START + R.times(3), [0, 1, 2])
rebases("rebase-times-a-number", "M 4.2 0x60", START + R.times_number(5), [0, 1, 2, 3, 4])
rebases("rebase-once-and-grow", "M 4.2 0x70: eight bytes, then the number", START + R.once_and_grow(8) + R.times(1),
        [0, 2])
rebases("rebase-times-skipping", "M 4.2 0x80: a number apart and eight", START + R.times_skipping(3, 16), [0, 3, 6])
rebases("rebase-sums-wrap", "M 4.2 sums are modulo 2^64",
        R.type() + R.segment(*where("p2")) + R.grow(2 ** 64 - 16) + R.times(1), [0])
rebases("rebase-count-of-zero-needs-nothing", "M 4.2 the needs are those of a fixup",
        R.times(0) + START + R.times(1), [0])
case("rebase-ends-at-zero", "M 4.2 nothing after 0x00 is read",
     {"rebase": rebase("p0") + op(0xF0) + R.segment(*where("p1")) + R.times(1)}, p=[0], q=lost(*Q))
case("rebase-ends-with-its-last-byte", "M 4.2 a stream needs no 0x00", {"rebase": BASE_STREAMS["rebase"][:-1]})
case("stream-of-size-zero", "M 4.2 an empty stream", edits=[word(INFO + 8, "2I", 0xFFFFFFF0, 0)], p=[], q=lost(*Q))

# ------------------------------------------------------------------ bind opcodes

case("bind-symbol-type-segment-do", "M 4.2 0x40, 0x50, 0x70 and 0x90; a bind holds over a rebase",
     {"bind": binds(bound(SYMBOLS[0], "q0"), bound(SYMBOLS[1], "q1"))},
     q={0: bind(SYMBOLS[0]), 1: bind(SYMBOLS[1])})
for name, rule, before in (("bind-library-immediate", "M 4.2 0x10 is not looked at", Bd.library(3)),
                           ("bind-library-number", "M 4.2 0x20 has a number", Bd.library_number(0x90)),
                           ("bind-library-special", "M 4.2 0x30 is not looked at", Bd.library_special(14))):
    case(name, rule, {"bind": binds(bound(SYMBOLS[0], "q0", before))}, q={0: bind(SYMBOLS[0])})
case("bind-immediates-not-looked-at", "M 4.2 the rest of the immediate",
     {"bind": binds(Bd.symbol("_" + SYMBOLS[0], 9), Bd.type(), Bd.segment(*where("q0")), Bd.do(5))},
     q={0: bind(SYMBOLS[0])})

AT_Q0 = Bd.symbol("_" + SYMBOLS[0]) + Bd.type() + Bd.segment(*where("q0"))


def bind_two(name, rule, code, first, second):
    """Binds of one symbol at the q slots `first` and `second`."""
    case(name, rule, {"bind": binds(AT_Q0 + code)}, q={first: bind(SYMBOLS[0]), second: bind(SYMBOLS[0])})


bind_two("bind-moves-by-eight", "M 4.2 each fixup moves the address", Bd.do() + Bd.do(), 0, 1)
bind_two("bind-grow", "M 4.2 0x80", Bd.do() + Bd.grow(8) + Bd.do(), 0, 2)
bind_two("bind-do-and-grow", "M 4.2 0xa0", Bd.do_and_grow(16) + Bd.do(), 0, 3)
bind_two("bind-do-and-grow-words", "M 4.2 0xb0: eight bytes and the immediate times 8",
         Bd.do_and_grow_words(1) + Bd.do(), 0, 2)
bind_two("bind-times-skipping", "M 4.2 0xc0: a number apart and eight", Bd.do_times_skipping(2, 16), 0, 3)
case("bind-ends-at-zero", "M 4.2 nothing after 0x00 is read",
     {"bind": binds() + op(0xD0) + bound(SYMBOLS[0], "q0")})
case("bind-ends-with-its-last-byte", "M 4.2 a stream needs no 0x00",
     {"bind": binds(bound(SYMBOLS[0], "q0"))[:-1]}, q={0: bind(SYMBOLS[0])})

# ------------------------------------------------------------------ which fixup holds

LAZY = Bd.symbol("_" + SYMBOLS[1]) + Bd.segment(*where("q0")) + Bd.do() + DONE
case("lazy-bind-beside-a-rebase", "M 4.2 a lazy bind gives the symbol; its type is 1",
     {"lazy": LAZY}, q={0: bind(SYMBOLS[1])})
case("lazy-entries-apart", "M 4.2 0x00 only ends an entry of the lazy binds",
     {"lazy": LAZY + Bd.symbol("_" + SYMBOLS[2]) + Bd.segment(*where("q1")) + Bd.do() + DONE},
     q={0: bind(SYMBOLS[1]), 1: bind(SYMBOLS[2])})
case("weak-bind-over-a-rebase", "M 4.2 a weak bind alone", {"weak": bound(SYMBOLS[2], "q0") + DONE},
     q={0: bind(SYMBOLS[2])})
case("lazy-over-bind", "M 4.2 lazy bind over bind", {"bind": binds(bound(SYMBOLS[0], "q0")), "lazy": LAZY},
     q={0: bind(SYMBOLS[1])})
case("weak-over-bind", "M 4.2 weak bind over bind",
     {"bind": binds(bound(SYMBOLS[0], "q0")), "weak": bound(SYMBOLS[2], "q0") + DONE}, q={0: bind(SYMBOLS[2])})
case("weak-over-lazy", "M 4.2 weak bind over lazy bind", {"lazy": LAZY, "weak": bound(SYMBOLS[2], "q0") + DONE},
     q={0: bind(SYMBOLS[2])})
case("two-at-one-address", "M 4.2 in one stream the last one holds",
     {"bind": binds(bound(SYMBOLS[0], "q0"), bound(SYMBOLS[3], "q0"))}, q={0: bind(SYMBOLS[3])})
case("overlap-by-four-bytes", "M 4.2 no other fixup less than 8 bytes away, in front of it or behind",
     {"rebase": rebase(*ALL_P, *ALL_Q)[:-1] + R.segment(*where("q2", 4)) + R.times(1) + DONE},
     q={2: no("slotNotAFixup"), 3: no("slotNotAFixup")})
case("overlap-across-streams", "M 4.2 the streams count together",
     {"bind": binds(Bd.symbol("_" + SYMBOLS[0]), Bd.type(), Bd.segment(*where("q3", 4)), Bd.do())},
     q={3: no("slotNotAFixup")})

# ------------------------------------------------------------------ what a fixup needs

BASE_REBASE = rebase(*ALL_P, *ALL_Q)
declines("type-two", "M 4.2 a fixup needs type 1", {"rebase": R.type(2) + BASE_REBASE[1:]})
declines("rebase-without-a-type", "M 4.2 a rebase stream starts with no type", {"rebase": BASE_REBASE[1:]})
declines("bind-without-a-type", "M 4.2 only lazy binds start with type 1",
         {"bind": Bd.symbol(GET) + Bd.segment(*where("slot.get")) + Bd.do() + DONE})
declines("no-segment", "M 4.2 a fixup needs a segment", {"rebase": R.type() + R.times(1) + DONE})
declines("segment-index-too-large", "M 4.2 below the number of segments",
         {"rebase": R.type() + R.segment(len(SEGMENTS), 0) + R.times(1) + DONE})
declines("outside-its-segment", "M 4.2 all eight bytes in the segment",
         {"rebase": R.type() + R.segment(1, SEGMENTS[1][2] - 4) + R.times(1) + DONE})
case("last-eight-bytes-of-a-segment", "M 4.2 the whole memory of the segment",
     {"rebase": BASE_REBASE[:-1] + R.segment(1, SEGMENTS[1][2] - 8) + R.times(1) + DONE})
case("in-the-zero-fill", "M 4.2 the zero-fill part is memory of the segment",
     {"rebase": rebase(*ALL_P, *ALL_Q, "zero")})
declines("symbol-without-its-zero-byte", "M 4.2 the zero byte lies in the stream",
         {"bind": binds()[:-1] + op(0x40, 0, b"_" + SYMBOLS[0].encode())})
declines("bind-without-a-symbol", "M 4.2 a bind needs a symbol",
         {"weak": Bd.type() + Bd.segment(*where("q0")) + Bd.do() + DONE})
declines("opcode-d0", "M 4.2 any other opcode", {"bind": binds()[:-1] + op(0xD0) + DONE})
declines("unused-rebase-opcode", "M 4.2 0x90 is no rebase opcode", {"rebase": BASE_REBASE[:-1] + op(0x90) + DONE})

# ------------------------------------------------------------------ numbers


def with_offset(width, extra=b""):
    """The base rebases, with the offset of p0 written in `width` bytes."""
    index, offset = where("p0")
    number = uleb(offset, width)
    if extra:
        number = number[:-1] + extra
    return R.type() + op(0x20, index, number) + R.times(1) + BASE_REBASE[1:]


case("uleb-of-ten-bytes", "M 4.2 at most 10 bytes", {"rebase": with_offset(10)})
case("uleb-bits-above-64", "M 4.2 they are dropped", {"rebase": with_offset(10, b"\x02")})
declines("uleb-of-eleven-bytes", "M 4.2 at most 10 bytes", {"rebase": with_offset(11)})

# ------------------------------------------------------------------ addends and names

for name, rule, addend in (("addend-negative", "M 4.2 an SLEB128 addend that is not zero", -8),
                           ("addend-positive", "M 4.2 an addend that is not zero", 0x1234)):
    case(name, rule, {"bind": binds(bound(SYMBOLS[0], "q0", Bd.addend(addend)))}, q={0: no("boundAddend")})
case("addend-set-back-to-zero", "M 4.2 the addend of the fixup",
     {"bind": binds(bound(SYMBOLS[0], "q0", Bd.addend(8), Bd.addend(0)))}, q={0: bind(SYMBOLS[0])})
case("addend-bits-above-64", "M 4.2 they are dropped",
     {"bind": binds(bound(SYMBOLS[0], "q0", op(0x60, 0, b"\x80" * 9 + b"\x02")))}, q={0: bind(SYMBOLS[0])})
case("tag-in-the-high-byte", "M 4.2 bits 56 to 63 of a rebase",
     edits=[value("q0", AT["point"] | 1 << 56)], q={0: no("taggedPointer")})
case("tag-under-a-bind", "M 4.2 the value of a bound slot is not read", {"bind": binds(bound(SYMBOLS[0], "q0"))},
     [value("q0", AT["point"] | 1 << 56)], q={0: bind(SYMBOLS[0])})
case("target-not-mapped", "M 4.2 the target is mapped for one byte",
     edits=[value("q0", H.B.BASE + 0x10000000)], q={0: no("unmappedAddress")})
case("name-without-an-underscore", "M 4.1 one leading underscore, if there is one",
     {"bind": binds(Bd.symbol(SYMBOLS[0]), Bd.type(), Bd.segment(*where("q0")), Bd.do())},
     q={0: bind(SYMBOLS[0])})
case("name-empty", "M 4.1 not empty once the underscore is taken away",
     {"bind": binds(Bd.symbol(""), Bd.type(), Bd.segment(*where("q0")), Bd.do(),
                    Bd.symbol("_"), Bd.segment(*where("q1")), Bd.do())},
     q={0: no("importName"), 1: no("importName")})

# ------------------------------------------------------------------ the limit


def many(count):
    """The base rebases, then more of them over the same slots up to `count` fixups in all streams."""
    stated = len(ALL_P) + len(ALL_Q) + 2      # the two binds of the stubs
    slots = SEGMENTS[1][2] // 16
    code, left = BASE_REBASE[:-1], count - stated
    while left:
        run = min(left, slots)
        # Behind the named slots, where every value is zero.
        code += R.segment(1, SEGMENTS[1][2] // 2) + R.times_number(run)
        left -= run
    return code + DONE


assert where("slot.spare", 16)[1] < SEGMENTS[1][2] // 2
case("as-many-fixups-as-the-limit", "M 4.2 one fixup for every 4 bytes of the image", {"rebase": many(LIMIT)})
declines("more-fixups-than-the-limit", "M 4.2 one more declines", {"rebase": many(LIMIT + 1)})
declines("count-of-2^64", "M 4.2 the limit, before any fixup", {"rebase": START + R.times_number(2 ** 64 - 1) + DONE})

# ------------------------------------------------------------------ the command

declines("stream-outside-the-file", "M 4.2 a stream lies inside the file",
         edits=[word(INFO + 8, "2I", len(DATA) - 1, 2)])
case("command-without-only", "M 4.2 LC_DYLD_INFO, too", edits=[word(INFO, "I", DYLD_INFO)])
declines("two-commands", "M 4.2 exactly one", edits=[word(SPARE, "I", DYLD_INFO)])
count, = struct.unpack_from("<I", DATA, 16)
declines("command-of-40-bytes", "M 4.2 at least 48 bytes",
         edits=[word(16, "I", count + 1), word(INFO + 4, "I", 40), word(INFO + 40, "2I", UNKNOWN, 8)])
case("no-command", "M 4.2 noFixups; 6.1 pointersNotRead", edits=[word(INFO, "I", UNKNOWN)], declined="noFixups")


def chains():
    """The spare command names chained fixups without any segment."""
    at = AREA_AT + AREA - 40
    assert len(stream_edits({})[1]) <= AREA - 40
    return [word(SPARE, "4I", CHAINED, 48, at, 40), word(at, "10I", 0, 28, 32, 32, 0, 1, 0, 0, 0, 0)]


case("chained-fixups-beside-the-opcodes", "M 4.2 the chains hold; 7", edits=chains(),
     p=[], q={i: no("slotNotAFixup") for i in Q}, get=False, back=False)

# ------------------------------------------------------------------ zero bytes that the loader replaces (2)

case("cell-that-is-bound", "2 a slot that the image binds is not zero, though the file holds zeros",
     {"bind": binds(bound(SYMBOLS[0], "cellA"))}, written=("cellA",))
case("cell-that-is-bound-weakly", "2 nor is one of a weak bind", {"weak": bound(SYMBOLS[2], "cellB") + DONE},
     written=("cellB",))
case("fixup-across-two-cells", "2 a fixup less than 8 bytes away writes to both",
     {"rebase": R.type() + b"".join(R.segment(*where(label)) + R.times(1) for label in ALL_P + ALL_Q)
      + R.segment(*where("cellA", 4)) + R.times(1) + DONE}, written=("cellA", "cellB"))
case("fixup-next-to-a-cell", "2 one 8 bytes away does not", {"bind": binds(bound(SYMBOLS[0], "cellB"))},
     written=("cellB",))

# ------------------------------------------------------------------ stubs (3.2)

case("stub-slot-only-rebased", "3.2 a slot that does not resolve to a symbol leads to nothing",
     {"bind": Bd.symbol(GET) + Bd.type() + Bd.segment(*where("slot.back")) + Bd.do() + DONE,
      "rebase": rebase(*ALL_P, *ALL_Q, "slot.get")}, get=False)
case("stub-literal-behind-it", "3.2 the distance of the literal is signed",
     {"bind": Bd.symbol(GET) + Bd.type() + Bd.segment(*where("slot.back")) + Bd.do() + DONE},
     [word(OFFSET["stub.get"] + 4, "I", literal_load(AT["slot.back"], AT["stub.get"] + 4))])
case("stub-without-the-nop", "3.2 any other entry", edits=[word(OFFSET["stub.back"], "I", H.RET)], back=False)


def slot_of_get(symbol):
    """The opcodes of one fixup of a bind stream at the slot of the first stub."""
    return Bd.symbol(symbol) + Bd.type() + Bd.segment(*where("slot.get")) + Bd.do()


OTHER = "_" + SYMBOLS[0]
BACK = Bd.symbol(GET) + Bd.type() + Bd.segment(*where("slot.back")) + Bd.do()
case("stub-slot-bound-lazily", "3.2, M 4.2 a linker rebases a lazy pointer to a helper and binds it lazily",
     {"bind": BACK + DONE, "rebase": rebase(*ALL_P, *ALL_Q, "slot.get"), "lazy": slot_of_get(GET) + DONE})
case("stub-slot-bound-lazily-to-another", "3.2, M 4.2 the lazy bind holds over the bind",
     {"bind": BACK + slot_of_get(GET) + DONE, "lazy": slot_of_get(OTHER) + DONE}, get=False)
case("stub-slot-bound-weakly", "3.2, M 4.2 the weak bind holds over the lazy bind",
     {"bind": BACK + DONE, "lazy": slot_of_get(OTHER) + DONE, "weak": slot_of_get(GET) + DONE})
case("stub-slot-bound-weakly-to-another", "3.2, M 4.2 the weak bind holds over the bind",
     {"bind": BACK + slot_of_get(GET) + DONE, "weak": slot_of_get(OTHER) + DONE}, get=False)
