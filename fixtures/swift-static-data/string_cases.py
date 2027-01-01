"""The hand-made images of the string literals (contract §4.5 and §5.15).

As in object_cases.py, an image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. No reader is run. cases.py writes what
this file makes; it is not run by itself.

Each case states which texts are literals, which are tried and fail, and which are no longer tried. The
uses follow from the addresses that the words and the slot of the image are given.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_string_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

B = H.B
NAME, NAME_2, NAME_12, NAME_OPCODES = ("synthetic-strings", "synthetic-strings-2", "synthetic-strings-arm64e",
                                       "synthetic-strings-opcodes")
RET, NOP, BR16 = H.RET, H.NOP, H.BR16
LITERAL = "_$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC"
ASCII, OTHER_TEXT = 0xD000, 0x1000  # bits 48 to 63 of a count word
DYLD_INFO_ONLY = 0x80000022

# The texts of __cstring, in this order, each followed by its zero byte.
TEXTS = {
    "first": b"a text at the start of the section",
    "t16": b"sixteen bytes!!!",
    "t15": b"fifteen bytes!!",
    "one": b"x",
    "empty": b"",
    "utf": "cr\u00e8me br\u00fbl\u00e9e in a copper pan".encode(),
    "bad": b"a byte that is \xff no UTF-8",
    "long": b"a long text about kettles and the lamps of harbours",
    "o16": b"another sixteen!",
    "o15": b"another fifteen",
    "p": b"the first of two chosen texts",
    "q": b"the other of two chosen texts",
    **{f"m{i}": b"one of nine texts, number %d" % i for i in range(9)},
    "twin": b"sixteen or more, twice chosen",
    "sl16": b"sixteen in data!",
    "sl15": b"fifteen in data",
    "oth": b"a text that nothing takes as a literal",
    "last": b"the last text of the section",
}


# ------------------------------------------------------------------ instruction words


def sub(d, n, immediate):
    return 0xD1000000 | immediate << 10 | n << 5 | d


def top(d, n):
    """ORR Xd, Xn, #0x8000000000000000."""
    return 0xB2410000 | n << 5 | d


def csel(d, n, m, form=0x9A800000):
    """CSEL Xd, Xn, Xm, NE."""
    return form | m << 16 | 1 << 12 | n << 5 | d


CSEL_W, CSINC, CSINV = 0x1A800000, 0x9A800400, 0xDA800000


def mov_x(d, number):
    return 0xD2800000 | number << 5 | d


def mov_w(d, number):
    return 0x52800000 | number << 5 | d


def taken(tag, register, text):
    """The address of `text` in a register, and 32 taken from it."""
    return [(f"{tag}", H.address(register, text)), (f"{tag}.sub", sub(register, register, 32))]


FUNCTIONS = {
    "main": [("call.adr", H.address(0, "t16")), ("call.x1", mov_x(1, 16)), ("call.w2", mov_w(2, 1)),
             ("call.bl", H.bl("stub.literal")), RET],
    "orr": taken("orr.adr", 8, "long") + [("orr.orr", top(1, 8)), RET],
    "sel": taken("sel.a", 8, "p") + taken("sel.b", 9, "q") + [("sel.csel", csel(10, 8, 9)), ("sel.orr", top(1, 10)),
                                                              RET],
    # Eight addresses by seven CSELs, each of the one before; a ninth is left to a case.
    "many": [word for i in range(9) for word in taken(f"many.{i}", i, f"m{i}")]
    + [(f"many.csel{i}", csel(10, 10 if i > 1 else 0, i)) for i in range(1, 8)]
    + [("many.ninth", NOP), ("many.orr", top(1, 10)), RET],
    "same": [("same.a", H.address(8, "twin")), ("same.b", H.address(9, "twin")), ("same.csel", csel(0, 8, 9)),
             ("same.x1", mov_x(1, len(TEXTS["twin"]))), ("same.w2", mov_w(2, 1)), ("same.bl", H.bl("stub.literal")),
             RET],
    "other": [("other.a", H.address(8, "oth")), ("other.b", H.address(9, "inside")), RET],
    # A table branch that is neither checked nor clamped; the NOPs are room for a clamp.
    "table": [("table.cmp", NOP), ("table.csel", NOP), ("table.t", H.address(9, "oth")),
              ("table.base", H.address(10, "table.c")), ("table.load", 0x38600800 | 8 << 16 | 3 << 13 | 9 << 5 | 11),
              ("table.add", 0x8B000000 | 11 << 16 | 2 << 10 | 10 << 5 | 10), ("table.br", 0xD61F0000 | 10 << 5),
              ("table.c", RET)],
}


# ------------------------------------------------------------------ the images


class Opcodes(H.Image):
    """No chained fixups; a command for the rebase opcodes."""

    def __init__(self):
        super().__init__(pointer_format=None)

    def _commands_size(self, used):
        return super()._commands_size(used) + 48

    def _header(self, used, extent, placed, commands_size, fixups_size):
        header = bytearray(super()._header(used, extent, placed, commands_size - 48, fixups_size))
        count, size = struct.unpack_from("<II", header, 16)
        struct.pack_into("<II", header, 16, count + 1, size + 48)
        return bytes(header + struct.pack("<II40x", DYLD_INFO_ONLY, 48))


def layout(at, form):
    """The image with chained fixups of a format, or with opcodes when `form` is None."""
    at = {**at, "inside": at["long"] + 4} if at else at
    image = Opcodes() if form is None else H.Image(pointer_format=form, subtype=2 if form == 12 else 0)
    text = image.section("__TEXT", "__text", 4)
    for name, words in FUNCTIONS.items():
        text.label(name)
        for labels, word in H.walk(words):
            for label in labels:
                if label != name:
                    text.label(label)
            pc = at.get("main", 0) + len(text.data)
            text.u32(word if isinstance(word, int) else word(pc, at) if at else 0)
    text.label("code.end")

    stubs = image.section("__TEXT", "__stubs", 4)
    stubs.label("stub.literal")
    if at:
        here, slot = at["stub.literal"], at["slot.literal"]
        stubs.u32(H.adrp(16, slot, here), H.ldr(16, 16, slot & 0xFFF), BR16)
    else:
        stubs.raw(bytes(12))

    const = image.section("__TEXT", "__const")
    const.label("kv").raw(b"\x01" * 40).label("kc").raw(b"\x01" * 24)

    strings = image.section("__TEXT", "__cstring", 1)
    for name, value in TEXTS.items():
        strings.label(name).raw(value + b"\0")
    strings.label("strings.end")

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.literal").bind(LITERAL)

    data = image.section("__DATA", "__data")
    data.u64(0, 0)
    data.label("count").u64(ASCII << 48 | len(TEXTS["sl16"]))
    data.label("slot")
    if form is None:
        data.u64(0x80 << 56 | at.get("sl16", 32) - 32)
    else:
        data.rebase("sl16", -32)
    return image


def rebases(*offsets):
    """The rebase opcodes of pointers at these offsets of `__DATA`, the third segment."""
    out = bytearray([0x11])  # the type is a pointer
    for offset in offsets:
        out.append(0x22)
        while True:
            out.append(offset & 0x7F | (0x80 if offset > 0x7F else 0))
            offset >>= 7
            if not offset:
                break
        out.append(0x51)  # once
    return bytes(out) + b"\0"


ROOM = 32  # bytes of __LINKEDIT for the rebase opcodes of a case


def high_at(form):
    """The first bit of the field for the high byte."""
    return 56 if form is None else 43 if form == 12 else 36


def assemble(form):
    first = layout({}, form).build()
    built = layout(first.addresses, form).build()
    assert built.addresses == first.addresses
    at, offset, data = dict(built.addresses), dict(built.offsets), bytearray(built.data)
    for section, flags, stride in (("__stubs", 8, 12), ("__cstring", 2, 0)):
        header = H.header_of(data, "__TEXT", section)
        struct.pack_into("<I", data, header + 64, flags)
        struct.pack_into("<I", data, header + 72, stride)
    starts, previous = bytearray(), B.BASE
    for name in FUNCTIONS:
        starts += H.uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    struct.pack_into("<II", data, H.command(data, 0x26) + 8, len(data), len(starts))
    data += starts
    if form is None:
        stream = rebases(offset["slot"] - struct.unpack_from("<Q", data, H.segment(data, "__DATA") + 40)[0])
        offset["rebases"] = len(data)
        struct.pack_into("<II", data, H.command(data, DYLD_INFO_ONLY) + 8, len(data), ROOM)
        data += stream.ljust(ROOM, b"\0")
    else:  # the builder writes no high byte
        value, = struct.unpack_from("<Q", data, offset["slot"])
        struct.pack_into("<Q", data, offset["slot"], value | 0x80 << high_at(form))
    linkedit = H.segment(data, "__LINKEDIT")
    size = len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0]
    struct.pack_into("<Q", data, linkedit + 48, size)
    at["inside"] = at["long"] + 4
    return bytes(data), at, offset


BUILT = {name: assemble(form) for name, form in ((NAME, 6), (NAME_2, 2), (NAME_12, 12), (NAME_OPCODES, None))}


def adopt(name):
    """From here the helpers of cases.py speak of the image `name`."""
    global DATA, AT, OFFSET
    DATA, AT, OFFSET = BUILT[name]
    places = []
    for segment, section, writable in (("__TEXT", "__const", False), ("__DATA", "__data", True)):
        first, size = struct.unpack_from("<QQ", DATA, H.header_of(DATA, segment, section) + 32)
        places.append((f"{segment},{section}", first, first + size, writable))
    H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, name
    H.PLACES, H.CODE = places, (AT["main"], AT["code.end"])


# ------------------------------------------------------------------ what the contract says


def label(text, more=0):
    """The label of an address `more` bytes from a label."""
    if not more:
        return text
    name = f"{text}{more:+d}"
    AT[name] = AT[text] + more
    return name


# Which address each use has, in the image as built.
AS_BUILT = {"call": "t16", "orr": "long", "taken": 32, "into": True, "sel": ("p", "q"), "selects": True,
            "many": 8, "same": ("twin", "twin"), "slot": "sl16", "pointer": None, "strings": True, "table": "oth", "bound": True}


def facts(uses):
    """(address, by, the word or slot, register) of every use."""
    found = [(label("oth"), "formed", "other.a", 8), (label("inside"), "formed", "other.b", 9),
             (uses["table"], "formed", "table.t", 9), ("table.c", "formed", "table.base", 10),
             (uses["table"], "table", "table.load", 9)]
    moved = []  # (address, word, register) of a `SUB` that is a use: §4.5, when the address is in no strings

    def lowered(text, more, word, register):
        in_strings = uses["strings"] and AT["first"] <= AT[text] < AT["strings.end"]
        if more and not (more == 32 and in_strings):
            moved.append((label(text, -more), "moved", word, register))

    if uses["call"]:
        found.append((uses["call"], "formed", "call.adr", 0))
        if uses["bound"]:  # otherwise the stub leads to nothing that is known
            found.append((uses["call"], "literalCall", "call.bl", 0))
    orr, more = uses["orr"], uses["taken"]
    found.append((orr, "formed", "orr.adr", 8))
    lowered(orr, more, "orr.adr.sub", 8)
    if uses["into"]:  # the ORR gives large(v), and a = v + 32
        found.append((label(orr, 32 - more), "largeString", "orr.orr", 1))
    for register, word, text in ((8, "sel.a", uses["sel"][0]), (9, "sel.b", uses["sel"][1])):
        found.append((text, "formed", word, register))
        lowered(text, 32, word + ".sub", register)
        if uses["selects"]:
            found.append((text, "largeString", "sel.orr", 1))
    for i in range(9):
        found.append((f"m{i}", "formed", f"many.{i}", i))
        lowered(f"m{i}", 32, f"many.{i}.sub", i)
        if uses["many"] == 8 and i < 8:
            found.append((f"m{i}", "largeString", "many.orr", 1))
    first, second = uses["same"]
    found += [(first, "formed", "same.a", 8), (second, "formed", "same.b", 9)]
    if first == second and uses["bound"]:  # one address, so `address` and no `either`
        found.append((first, "literalCall", "same.bl", 0))
    if uses["slot"]:
        found.append((uses["slot"], "literalSlot", "slot", None))
    if uses["pointer"]:
        found.append((uses["pointer"], "pointer", "slot", None))
    return list(dict.fromkeys(found + moved))


def literal(text, more=0):
    """(the bytes without the zero, whether all are ASCII) of a text."""
    value = TEXTS[text][more:]
    return len(value), all(byte < 0x80 for byte in value)


PROVEN = ["t16", "long", "p", "q", *(f"m{i}" for i in range(8)), "twin", "sl16"]


def model_of(uses, proven, failed, code, reasons=()):
    return {"reasons": dict(reasons), "facts": facts(uses), "literals": {name: literal(name) for name in proven}, "failed": list(failed),
            "strings": uses["strings"], "code": code, "end": uses.get("end")}


plain_document = H.document


def document(model):
    def in_strings(name):
        return model["strings"] and AT["first"] <= AT[name] < AT["strings.end"]

    places = H.PLACES
    if model["end"]:  # `__data` ends so many bytes after its start
        first, second = H.PLACES
        places = [first, (second[0], second[1], second[1] + model["end"], second[3])]
    made = plain_document({"places": places, "proven": {}, "facts": [f for f in model["facts"] if not in_strings(f[0])], "reasons": {},
                           "code": model["code"], "captures": {"records": 0}})
    held: dict = {}
    for target, by, source, register in model["facts"]:
        if in_strings(target):
            held.setdefault(AT[target], []).append((by, AT[source], register))
    literals = {AT[name]: found for name, found in model["literals"].items()}
    failed = {AT[name] for name in model["failed"]}
    labels = {AT[name]: name for name in model["failed"]}
    assert literals.keys() <= held.keys() and failed <= held.keys()
    for address in sorted(literals.keys() | failed):
        uses = [{"by": by, "from": hex(source), **({} if register is None else {"register": register})}
                for by, source, register in sorted(held[address], key=lambda u: (u[0], u[1], u[2] or 0))]
        row = {"address": hex(address), "section": "__TEXT,__cstring", "uses": uses}
        if address in literals:
            size, ascii_ = literals[address]
            proof = sorted({source for by, source, _ in held[address] if by in ("largeString", "literalCall",
                                                                                 "literalSlot")})
            row.update(state="proven", kind="stringLiteral", end=hex(address + size + 1),
                       provenBy=[hex(value) for value in proof], size=size)
            if ascii_:
                row["ascii"] = True
            made["counts"]["proven"]["stringLiteral"] = made["counts"]["proven"].get("stringLiteral", 0) + 1
        else:
            reason = model["reasons"].get(labels[address], "literalText")
            row.update(state="unknown", reason=reason)
            made["counts"]["unknown"][reason] = made["counts"]["unknown"].get(reason, 0) + 1
        made["records"].append(row)
    made["records"].sort(key=lambda row: int(row["address"], 16))
    # §2: every other reached address of the strings.
    made["elsewhere"]["other"] += len(held.keys() - literals.keys() - failed)
    return made


H.document, H.CASES = document, []


def code_of(name):
    return {"functions": len(FUNCTIONS), "words": sum(len(words) for words in FUNCTIONS.values()), "data": 0,
            "refused": 0, "lookupFunctions": 0}


def use(name):
    """The helpers and the base of the image `name`."""
    adopt(name)
    H.BASE = model_of(AS_BUILT, PROVEN, [], code_of(name))


def case(name, rule, edits=(), proves=(), fails=(), gone=(), image=NAME, reasons=(), **uses):
    """`proves` are literals that the image as built has not, `fails` texts that are tried and fail, and
    `gone` literals of the image as built that are not proven any more; `uses` is what differs in AS_BUILT."""
    proven = [text for text in PROVEN if text not in (*gone, *fails)]
    expected = model_of({**AS_BUILT, **uses}, [*proven, *(t for t in proves if t not in proven)], fails,
                        code_of(image), reasons)

    def change(model):
        model.clear()
        model.update(expected)

    prefix = image.replace("synthetic-", "")
    H.case(f"{prefix}-{name}", rule, edits, change)


def word(at, value):
    return H.put(at, value)


def adr_at(at, register, text, more=0):
    return word(at, H.adr(register, AT[text] + more, AT[at]))


def quad(offset, value):
    return [offset, struct.pack("<Q", value).hex()]


def calls(text, more=0, count=None, ascii_=1):
    """The call of main, given this text, its length and `ascii_`."""
    return [adr_at("call.adr", 0, text, more), word("call.x1", mov_x(1, len(TEXTS[text][more:]) if count is None
                                                                     else count)), word("call.w2", mov_w(2, ascii_))]


def count_word(text, form=ASCII, count=None):
    return quad(OFFSET["count"], form << 48 | (len(TEXTS[text]) if count is None else count))


def slot_word(text_address, high=0x80, form=6):
    """The chained rebase of the literal slot, which is the last of its chain, to 32 before an address."""
    target = text_address - 32
    if form != 2:
        target -= B.BASE
    return quad(OFFSET["slot"], high << high_at(form) | target)


# ---- the image as built, and texts of 1, 15 and 16 bytes
use(NAME)


def behind_a_call(with_assumption):
    """The text of `same` stands in x19 over a call of `other`, which goes on to `table` by CBNZ, and that writes x19."""
    def change(model):
        expected = model_of(AS_BUILT, [text for text in PROVEN if with_assumption or text != "twin"], [], code_of(NAME))
        expected["facts"] = [fact for fact in expected["facts"] if fact[2] not in ("other.a", "other.b", "same.a", "same.b", "same.bl")]
        expected["facts"] += [("twin", "formed", "same.a", 19)] + [("twin", "literalCall", "same.bl", 0)] * with_assumption
        model.clear()
        model.update(expected)
    return change


# §7.1: without the assumption there is no record of the text.
H.case("strings-text-in-a-register-over-a-call", "7.1 a record that the document does not have",
       [adr_at("same.a", 19, "twin"), word("same.b", H.bl("other")), word("same.csel", H.mov(0, 19)),
        word("other.a", H.cbnz(0, "table")), word("other.b", NOP), word("table.cmp", H.mov(19, 1))],
       behind_a_call(False), behind_a_call(True), "wrong")
case("image-as-built", "all")
case("call-of-15-bytes", "5.15 at least 1 byte for a literalCall", calls("t15"), ["t15"], gone=["t16"], call="t15")
case("call-of-1-byte", "5.15 at least 1 byte", calls("one"), ["one"], gone=["t16"], call="one")
case("call-of-0-bytes", "5.15 at least 1 byte", calls("empty"), fails=["empty"], gone=["t16"], call="empty")
case("orr-of-16-bytes", "5.15 more than 15 bytes for a largeString", [adr_at("orr.adr", 8, "o16")], ["o16"],
     gone=["long"], orr="o16")
case("orr-of-15-bytes", "5.15 more than 15 bytes for a largeString", [adr_at("orr.adr", 8, "o15")], fails=["o15"],
     gone=["long"], orr="o15")
case("call-and-orr-of-15-bytes", "5.15 more than 15 bytes if any use is a largeString",
     calls("o15") + [adr_at("orr.adr", 8, "o15")], fails=["o15"], gone=["t16", "long"], call="o15", orr="o15")
case("slot-of-15-bytes", "5.15 more than 15 bytes for a literalSlot",
     [slot_word(AT["sl15"]), count_word("sl15")], fails=["sl15"], gone=["sl16"], slot="sl15")

# ---- the text
case("call-at-the-start-of-the-strings", "5.15 the start is that of the strings", calls("first"), ["first"],
     gone=["t16"], call="first")
AT["t16+1"] = AT["t16"] + 1
TAIL = calls("t16", 1)
case("call-inside-a-text", "5.15 the byte before the start is zero", TAIL, fails=["t16+1"], gone=["t16"],
     call="t16+1")
case("call-of-the-last-text", "5.15 the zero byte lies in the strings", calls("last"), ["last"], gone=["t16"],
     call="last")
STRINGS = H.header_of(DATA, "__TEXT", "__cstring")
SIZE, = struct.unpack_from("<Q", DATA, STRINGS + 40)
case("strings-end-before-the-zero-byte", "5.15 the zero byte lies in the strings",
     calls("last") + [[STRINGS + 40, struct.pack("<Q", SIZE - 1).hex()]], fails=["last"], gone=["t16"], call="last")
case("call-of-malformed-utf-8", "5.15 the text is well-formed UTF-8", calls("bad"), fails=["bad"], gone=["t16"],
     call="bad")

# ---- what a call states
case("call-without-constants", "4.5 the call states neither", [word("call.x1", NOP), word("call.w2", NOP)])
case("call-with-2-as-ascii", "4.5 whether the text is ASCII when x2 holds 0 or 1", [word("call.w2", mov_w(2, 2))])
case("call-with-a-wrong-count", "5.15 the count is the length", [word("call.x1", mov_x(1, 17))], fails=["t16"])
case("call-says-not-ascii", "5.15 whether it is ASCII is right", [word("call.w2", mov_w(2, 0))], fails=["t16"])
case("call-of-a-text-that-is-not-ascii", "5.15 whether it is ASCII is right", calls("utf", ascii_=0), ["utf"],
     gone=["t16"], call="utf")
case("call-says-ascii-of-another-text", "5.15 whether it is ASCII is right", calls("utf"), fails=["utf"],
     gone=["t16"], call="utf")

# ---- the literal slot
case("count-of-another-length", "5.15 the count is the length", [count_word("sl16", count=17)], fails=["sl16"])
case("count-word-0x1000-of-an-ascii-text", "5.15 0x1000 says not ASCII", [count_word("sl16", OTHER_TEXT)],
     fails=["sl16"])
case("count-word-0x1000", "5.15 0x1000, not ASCII", [slot_word(AT["utf"]), count_word("utf", OTHER_TEXT)], ["utf"],
     gone=["sl16"], slot="utf")
case("count-word-0xd000-of-a-text-that-is-not-ascii", "5.15 0xD000 says ASCII",
     [slot_word(AT["utf"]), count_word("utf")], fails=["utf"], gone=["sl16"], slot="utf")
case("count-word-of-another-form", "5.15 the bits 48 to 63 are 0xD000 or 0x1000", [count_word("sl16", 0xC000)],
     gone=["sl16"], slot=None)
case("high-byte-0x81", "5.15 the high byte is 0x80", [slot_word(AT["sl16"], 0x81)], gone=["sl16"], slot=None)
AT["sl16-32"] = AT["sl16"] - 32
case("high-byte-0", "5.15 the high byte is 0x80: an ordinary pointer", [slot_word(AT["sl16"], 0)], gone=["sl16"],
     slot=None, pointer="sl16-32")
case("slot-that-leads-outside-the-strings", "5.15 the target plus 32 is in the strings",
     [slot_word(AT["kc"])], gone=["sl16"], slot=None)
case("slot-and-call-agree", "5.15 each use that states a count states the length",
     [slot_word(AT["t16"]), count_word("t16")], gone=["sl16"], slot="t16")
case("slot-and-call-disagree", "5.15 two uses that disagree", [slot_word(AT["t16"]), count_word("t16", count=17)],
     fails=["t16"], gone=["sl16"], slot="t16")

# ---- either
case("csel-of-the-same-address", "4.1 CSEL: address when that is all", [adr_at("sel.b", 9, "p")], gone=["q"],
     sel=("p", "p"))
for name, form in (("32-bits", CSEL_W), ("csinc", CSINC), ("csinv", CSINV)):
    case(f"csel-of-{name}" if name == "32-bits" else name, "4.1 a 64-bit CSEL",
         [word("sel.csel", csel(10, 8, 9, form))], gone=["p", "q"], selects=False)
case("csel-with-register-31", "4.1 each of Xn and Xm holds an address", [word("sel.csel", csel(10, 8, 31))],
     gone=["p", "q"], selects=False)
case("csel-of-9-addresses", "4.1 nothing for more than 8", [word("many.ninth", csel(10, 10, 8))],
     gone=[f"m{i}" for i in range(8)], many=9)
case("csel-of-two-as-x0-of-a-call", "4.5 no other rule looks at either", [adr_at("same.b", 9, "o16")],
     gone=["twin"], same=("twin", "o16"))

# ---- ORR and SUB
case("orr-into-register-31", "4.1 Xd not register 31", [word("orr.orr", top(31, 8))], gone=["long"], into=False)
AT["long+16"] = AT["long"] + 16
case("sub-of-16", "4.5 only a SUB of 32 is no use", [word("orr.adr.sub", sub(8, 8, 16))], fails=["long+16"],
     gone=["long"], taken=16)
AT["kv+32"] = AT["kv"] + 32
case("orr-outside-the-strings", "4.5 a is used; 5.15 tried only in the strings",
     [adr_at("orr.adr", 8, "kv"), word("orr.adr.sub", NOP)], gone=["long"], orr="kv", taken=0)
case("sub-of-32-outside-the-strings", "4.5 no use only for an address in the strings", [adr_at("orr.adr", 8, "kc")],
     gone=["long"], orr="kc")

# ---- §6.1: a text that fails and is used as a table, too
WRONG = [adr_at("table.t", 9, "t16"), word("call.x1", mov_x(1, 17))]
case("text-that-is-an-unchecked-table", "6.1 tableExtent before literalText", WRONG, fails=["t16"],
     reasons={"t16": "tableExtent"}, table="t16")
case("text-that-is-a-clamped-table", "6.1 tableUse before literalText",
     WRONG + [word("table.cmp", 0xF100001F | 3 << 10 | 8 << 5), word("table.csel", 0x9A800000 | 31 << 16 | 9 << 12 | 8 << 5 | 8)],
     fails=["t16"], reasons={"t16": "tableUse"}, table="t16")
case("literal-that-is-also-a-table", "5.15 records do not depend on other uses", [adr_at("table.t", 9, "t16")],
     table="t16")

# ---- §5.15: the eight bytes of the slot lie in its data place
DATA_HEADER = H.header_of(DATA, "__DATA", "__data")


def short_data(model_edit=True):
    return [[DATA_HEADER + 40, struct.pack("<Q", OFFSET["slot"] - ORIGIN + 4).hex()]]


ORIGIN, = struct.unpack_from("<I", DATA, DATA_HEADER + 48)
case("slot-that-its-section-cuts", "5.15 the literal slot lies in a data place", short_data(), gone=["sl16"],
     slot=None, end=OFFSET["slot"] - ORIGIN + 4)

# ---- §2: the strings
case("cstring-of-another-type", "2 the type is 2", [[STRINGS + 64, struct.pack("<I", 0).hex()]],
     gone=PROVEN, strings=False, slot=None)  # without strings, no slot is a literal slot

# ---- the other forms of pointers
for image, form in ((NAME_2, 2), (NAME_12, 12)):
    use(image)
    case("image-as-built", f"5.15 the high byte in the format {form}", image=image)
    case("high-byte-0x81", f"5.15 the high byte in the format {form}", [slot_word(AT["sl16"], 0x81, form)],
         gone=["sl16"], image=image, slot=None)

# The image with opcodes has no bind opcodes: the slot of its stub has no fixup, so no call is a literal call.
UNBOUND = {**AS_BUILT, "bound": False}
CALLED = ("t16", "twin")
OPCODE_PROVEN = [text for text in PROVEN if text not in CALLED]
adopt(NAME_OPCODES)
H.BASE = model_of(UNBOUND, OPCODE_PROVEN, [], code_of(NAME_OPCODES))


def opcode_case(name, rule, edits=(), gone=(), **uses):
    case(name, rule, edits, gone=(*CALLED, *gone), image=NAME_OPCODES, bound=False, **uses)




def stream(*offsets):
    return [OFFSET["rebases"], rebases(*offsets).hex()]


AT_SLOT = OFFSET["slot"] - struct.unpack_from("<Q", DATA, H.segment(DATA, "__DATA") + 40)[0]
opcode_case("image-as-built", "5.15 with opcodes the bits 56 to 63")
opcode_case("high-byte-0x81", "5.15 with opcodes the bits 56 to 63",
     [quad(OFFSET["slot"], 0x81 << 56 | AT["sl16"] - 32)], gone=["sl16"], slot=None)
opcode_case("slot-over-the-count-word", "5.15 no slot holds any of the eight bytes before",
     [stream(AT_SLOT, AT_SLOT - 12)], gone=["sl16"], slot=None)
opcode_case("slot-before-the-count-word", "5.15 no slot holds any of the eight bytes before",
     [stream(AT_SLOT, AT_SLOT - 16)])



def built_document(name):
    adopt(name)
    if name == NAME_OPCODES:
        return H.document(model_of(UNBOUND, OPCODE_PROVEN, [], code_of(name)))
    return H.document(model_of(AS_BUILT, PROVEN, [], code_of(name)))


IMAGES = [(name, "strings", lambda name=name: built_document(name)) for name in BUILT]
