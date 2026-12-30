#!/usr/bin/env python3
"""Write the images and cases for contract sections 2 to 6. Maintainer script; needs no tool.

The cases cover what no compiler output shows: the image, sections, limits, pointers, text,
contexts, extensions and the imported names of types. Every expected value is worked out by
hand from docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md. This script reads no metadata. It
assembles the base images and finds the fields that a case changes, through its own labels and
the load commands and fixup header of the images it has just built.

It writes images/synthetic-image*.macho and cases-image.json beside itself.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True  # importing the builder must leave no cache beside it
from image_builder import BASE, Image, Section  # noqa: E402

HERE = Path(__file__).resolve().parent
MAIN, E, P64, BARE, LONG = (f"synthetic-image{suffix}" for suffix in ("", "-arm64e", "-64", "-commands", "-long"))
END = 1 << 64
TEXT_END = 0x4000  # file offset and size of __TEXT in the images that have slots
# Where __DATA_CONST ends and __LINKEDIT, which is never mapped, begins.
DATA_END = 0xC000
IMPORT_INFO = 0x40000
CASES: list[dict] = []


def le(form: str, *values: int) -> bytes:
    return struct.pack("<" + form, *values)


def u16(value: int) -> bytes:
    return le("H", value)


def u32(value: int) -> bytes:
    return le("I", value & 0xFFFFFFFF)


def u64(value: int) -> bytes:
    return le("Q", value & (END - 1))


def put(offset: int, data: bytes) -> list:
    return [offset, data.hex()]


def address(value: int) -> str:
    return f"0x{value:x}"


def case(name: str, image: str, rule: str, why: str, edits=(), *, length: int | None = None,
         refusal: str | None = None, values=()) -> None:
    entry = {"name": name, "image": image, "rule": rule, "why": why}
    if edits:
        entry["edits"] = list(edits)
    if length is not None:
        entry["length"] = length
    if refusal is None:
        entry["values"] = [list(value) for value in values]
    else:
        entry["refusal"] = refusal
    CASES.append(entry)


# ------------------------------------------------------------ a built image and its fields

class Base:
    def __init__(self, data: bytes, offsets: dict[str, int], addresses: dict[str, int]) -> None:
        self.data, self.offsets, self.addresses = bytearray(data), offsets, addresses
        self.commands: list[tuple[int, int, int]] = []  # offset, command, size
        self.segments: dict[str, int] = {}
        self.sections: dict[tuple[str, str], int] = {}
        position = 32
        for _ in range(self.word(16)):
            number, size = self.word(position), self.word(position + 4)
            self.commands.append((position, number, size))
            if number == 0x19:
                segment = self.data[position + 8:position + 24].rstrip(b"\0").decode()
                self.segments[segment] = position
                for index in range(self.word(position + 64)):
                    header = position + 72 + 80 * index
                    name = self.data[header:header + 16].rstrip(b"\0").decode()
                    self.sections.setdefault((segment, name), header)
                    if (segment, name) != ("__TEXT", name) or self.sections[segment, name] == header:
                        continue
                    self.sections[segment, name + "#2"] = header
            position += size

    def word(self, offset: int) -> int:
        return struct.unpack_from("<I", self.data, offset)[0]

    def long(self, offset: int) -> int:
        return struct.unpack_from("<Q", self.data, offset)[0]

    def command(self, number: int) -> int:
        return next(offset for offset, found, _ in self.commands if found == number)

    def at(self, label: str) -> int:
        return self.offsets[label]

    def va(self, label: str) -> int:
        return self.addresses[label]

    def rel(self, field: int | str, target: int | str, add: int = 0, plus: int = 0) -> list:
        """An edit that points the word at file offset `field` (or a label, plus `plus`) to `target`."""
        offset = (self.at(field) if isinstance(field, str) else field) + plus
        home = self.address_of(offset)
        goal = self.va(target) if isinstance(target, str) else target
        return put(offset, le("i", goal + add - home))

    def address_of(self, offset: int) -> int:
        for header in self.segments.values():
            start, size = self.long(header + 40), self.long(header + 48)
            if start <= offset < start + size:
                return self.long(header + 24) + offset - start
        raise ValueError(f"offset outside every segment: {offset:#x}")

    def new_command(self, *commands: bytes) -> list:
        """Append load commands in the free space after the command area."""
        count, size = self.word(16), self.word(20)
        joined = b"".join(commands)
        return [put(16, u32(count + len(commands))), put(20, u32(size + len(joined))), put(32 + size, joined)]

    def image_values(self) -> list:
        return [["/image/bytes", len(self.data)], ["/image/sha256", hashlib.sha256(self.data).hexdigest()]]


def locate_uuid(base: Base) -> str:
    start = base.command(0x1B) + 8
    text = base.data[start:start + 16].hex().upper()
    return "-".join((text[:8], text[8:12], text[12:16], text[16:20], text[20:]))


# ------------------------------------------------------------ descriptors

def text_at(section: Section, label: str, value: str | bytes) -> None:
    section.label(label).text(value)


def module(section: Section, label: str, name: str) -> None:
    section.align(4).label(label).u32(0).rel(None).rel(label + ".name")
    section.label(label + ".name").text(name)


def context(section: Section, label: str, flags: int, parent: str | None, *, slot: bool = False) -> Section:
    """The two words every context starts with; `slot` makes the parent indirect."""
    return section.align(4).label(label).u32(flags).rel(parent, 1 if slot else 0)


def struct_(section: Section, label: str, parent: str | None, name: str, *, flags: int = 0x51,
            slot: bool = False, fields: str | None = None, count: int = 0) -> None:
    context(section, label, flags, parent, slot=slot).rel(label + ".name").rel(None).rel(fields).u32(count, count)
    section.label(label + ".name").text(name)


def enum_(section: Section, label: str, parent: str, name: str, *, flags: int = 0x52) -> None:
    context(section, label, flags, parent).rel(label + ".name").rel(None).rel(None).u32(0, 0)
    section.label(label + ".name").text(name)


def class_(section: Section, label: str, parent: str, name: str, *, flags: int = 0x50) -> None:
    context(section, label, flags, parent).rel(label + ".name").rel(None).rel(None).rel(None).u32(0, 0, 0, 0, 0)
    section.label(label + ".name").text(name)


def protocol(section: Section, label: str, parent: str, name: str) -> None:
    context(section, label, 0x10043, parent).rel(label + ".name").u32(0, 0).rel(None)
    section.label(label + ".name").text(name)


def extension(section: Section, label: str, parent: str, extended: str) -> None:
    context(section, label, 0x41, parent).rel(extended)


def generic_extension(section: Section, label: str, parent: str, protocol_label: str, *, slot: bool = False) -> None:
    """An extension of `x` with one conformance requirement and one layout requirement."""
    context(section, label, 0xC1, parent).rel("m.x")
    section.u16(1, 2, 2, 0).u8(0x80, 0, 0, 0)
    section.label(label + ".first").u32(0x80).rel("m.x").rel(protocol_label, 1 if slot else 0)
    section.label(label + ".second").u32(0x1F).rel("m.x").u32(0)


# ------------------------------------------------------------ the images with slots

# key, stored symbol, expected full name of a type "Kid" whose parent is that symbol, module, private
SYMBOLS = (
    ("mn-standard", "_$sSiMn", "Swift.Int.Kid", "Swift", None),
    ("mp-standard", "_$sSHMp", "Swift.Hashable.Kid", "Swift", None),
    ("mp-named", "_$s4Host5ProtoMp", "Host.Proto.Kid", "Host", None),
    ("mp-with-p", "_$s4Host5ProtoPMp", "\u00ab$s4Host5ProtoPMp\u00bb.Kid", None, None),
    ("module", "_$s5OtherMXM", "Other.Kid", "Other", None),
    ("opaque", "_$s4Host5thingQrvpQOMQ", "<<opaque return type of $s4Host5thingQrvpQOMQ>>.Kid", None, None),
    ("extension", "_$s4Host5OuterVAASiRszlE0MXE", "\u00ab$s4Host5OuterVAASiRszlE0MXE\u00bb.Kid", None, None),
    ("anonymous", "_$s4Host5InnerMXX", "\u00ab$s4Host5InnerMXX\u00bb.Kid", None, True),
    ("mn-in-extension", "_$sSi5OtherE5InnerVMn", "(extension in Other):Swift.Int.Inner.Kid", "Other", None),
    ("mn-arguments", "_$s4Host5OuterVySiGMn", "\u00ab$s4Host5OuterVySiGMn\u00bb.Kid", None, None),
    ("mn-metatype", "_$sSimMn", "\u00ab$sSimMn\u00bb.Kid", None, None),
    ("mn-empty", "_$sMn", "\u00ab$sMn\u00bb.Kid", None, None),
    ("mn-module-only", "_$s4HostMn", "\u00ab$s4HostMn\u00bb.Kid", None, None),
    ("mp-nominal", "_$sSiMp", "\u00ab$sSiMp\u00bb.Kid", None, None),
)
BAD_SYMBOLS = (
    ("no-prefix", "_OBJC_CLASS_$_Thing"),
    ("metadata-suffix", "_$s4Host5OuterVN"),
    ("no-suffix", "_$sSi"),
    ("two-underscores", "__$sSiMn"),
    ("old-prefix", "_$SSiMn"),
)
# mangled names for the field `x` of Demo.Point
MANGLED = {
    "Si": b"Si", "SS": b"SS", "padded": b"S\xffi", "prefixed": b"$sSi", "bang": b"!", "tilde": b"~",
    "control-17": b"\x17\x10\0\0\0", "control-18": b"\x18", "control-1f": b"\x1f", "space": b" ", "del": b"\x7f",
    "high-80": b"\x80", "high-fe": b"\xfe", "invalid-first": b"\x7f\x18", "absolute-first": b"\x18\x7f",
    "null-word": b"\x01\0\0\0\0",
}


def make_main(pointer_format: int, imports_format: int, subtype: int = 0) -> Base:
    image = Image(subtype=subtype, pointer_format=pointer_format, imports_format=imports_format)
    const = image.section("__TEXT", "__const", 0x1000)
    types2 = image.section("__TEXT", "__swift5_types2", 4)
    types = image.section("__TEXT", "__swift5_types", 4)
    protos = image.section("__TEXT", "__swift5_protos", 4)
    proto = image.section("__TEXT", "__swift5_proto", 4)
    fieldmd = image.section("__TEXT", "__swift5_fieldmd", 4)
    assocty = image.section("__TEXT", "__swift5_assocty", 4)
    builtin = image.section("__TEXT", "__swift5_builtin", 4)
    typeref = image.section("__TEXT", "__swift5_typeref", 1)
    reflstr = image.section("__TEXT", "__swift5_reflstr", 1)
    other = image.section("__TEXT", "__swift5_mpenum", 4)
    again = image.section("__TEXT", "__swift5_types", 4)
    spare = image.section("__TEXT", "__spare", 8)

    module(const, "demo", "Demo")
    struct_(const, "point", "demo", "Point", fields="fields.point", count=2)
    struct_(const, "size", "demo", "Size")
    struct_(const, "inner", "slot.outer", "Inner", slot=True)
    struct_(const, "far", "demo", "Far")
    struct_(const, "late", "demo", "Late")
    struct_(const, "probe", "demo", "Probe")
    protocol(const, "p", "demo", "P")
    const.align(4).label("conformance").rel("p").rel("point").rel(None).u32(0)

    # One parent of each kind, each with a type "Kid" in it.
    module(const, "other", "Other")
    struct_(const, "hall", "demo", "Hall")
    struct_(const, "kid.hall", "hall", "Kid")
    struct_(const, "kid.module", "other", "Kid")
    context(const, "anon", 0x42, "demo")
    struct_(const, "kid.anonymous", "anon", "Kid")
    protocol(const, "q", "demo", "Q")
    struct_(const, "kid.protocol", "q", "Kid")
    context(const, "opaque", 0x44, "demo")
    struct_(const, "kid.opaque", "opaque", "Kid")
    class_(const, "cls", "demo", "Klass")
    struct_(const, "kid.class", "cls", "Kid")
    enum_(const, "enm", "demo", "Choice")
    struct_(const, "kid.enum", "enm", "Kid")
    extension(const, "ext", "demo", "m.Si")
    struct_(const, "kid.extension", "ext", "Kid")
    generic_extension(const, "gext", "demo", "p")
    struct_(const, "kid.generic", "gext", "Kid")
    generic_extension(const, "hext", "demo", "slot.hash", slot=True)
    struct_(const, "kid.hashable", "hext", "Kid")

    # Types in extensions of types in extensions: S0 in E0, which extends S1, and so on to S5.
    struct_(const, "s5", "demo", "S5")
    for level in range(5):
        extension(const, f"e{level}", "demo", f"m.s{level + 1}")
        struct_(const, f"s{level}", f"e{level}", f"S{level}")
    # Loops through an extended type and through a requirement's protocol.
    extension(const, "selftype", "demo", "m.selftype")
    struct_(const, "kid.selftype", "selftype", "Kid")
    generic_extension(const, "selfproto", "demo", "proto.selfproto")
    protocol(const, "proto.selfproto", "selfproto", "Own")
    struct_(const, "kid.selfproto", "selfproto", "Kid")
    protocol(const, "proto.nested", "ext", "Nested")
    generic_extension(const, "nested", "demo", "proto.nested")
    struct_(const, "kid.nested", "nested", "Kid")

    # 64 and 65 contexts: the type, the anonymous contexts and the module.
    for level in range(1, 64):
        context(const, f"a{level}", 2, "demo" if level == 1 else f"a{level - 1}")
    struct_(const, "walk64", "a62", "Deep")
    struct_(const, "walk65", "a63", "Deeper")
    for level in range(1, 64):
        context(const, f"b{level}", 2, "slot.outer" if level == 1 else f"b{level - 1}", slot=level == 1)
    struct_(const, "walk64.symbol", "b63", "Deep")
    context(const, "loop.self", 2, "loop.self")
    context(const, "loop.a", 2, "loop.b")
    context(const, "loop.b", 2, "loop.a")
    struct_(const, "kid.loop", "loop.a", "Kid")
    struct_(const, "kid.self", "loop.self", "Kid")

    for key, *_ in SYMBOLS:
        struct_(const, f"kid.sym.{key}", f"slot.sym.{key}", "Kid", slot=True)
    for key, _ in BAD_SYMBOLS:
        struct_(const, f"kid.sym.{key}", f"slot.sym.{key}", "Kid", slot=True)

    # Imported names of types (section 6.1).
    struct_(const, "imp", "demo", "Plain", flags=0x40051)
    class_(const, "imp.class", "demo", "Plain", flags=0x40050)
    enum_(const, "imp.enum", "demo", "Plain", flags=0x40052)
    struct_(const, "kid.imp", "imp", "Kid")
    blocks = {
        "none": ["First"],
        "n": ["First", "NRenamed"],
        "n-twice": ["First", "Nearlier", "Nlater"],
        "r": ["First", "RError"],
        "r-n": ["First", "RError", "NRenamed"],
        "n-r": ["First", "NRenamed", "RError"],
        "r-twice": ["First", "Rearlier", "Rlater"],
        "other": ["First", "Sswift", "Zz"],
        "key": ["Key", "NNSAttributedStringKey", "St"],
        "16": ["First"] + ["Sx"] * 15 + ["NLast"],
        "17": ["First"] + ["Sx"] * 17,
        "17-n": ["First"] + ["Sx"] * 16 + ["NLast"],
        "n-empty": ["First", "N"],
        "first-empty-n": ["", "NRenamed"],
        "raw": ["`a\u00a0b`", "Sx"],
    }
    for key, strings in blocks.items():
        label = f"tags.{key}"
        const.label(label)
        for value in strings:
            const.text(value)
        const.u8(0)
    const.label("tags.bad-utf8").text("First").raw(b"S\xff\0\0")

    # C strings for names (section 5).
    for key, value in {
        "empty": b"", "byte-ff": b"a\xff", "overlong": b"\xc0\x80", "surrogate": b"\xed\xa0\x80",
        "cut": b"a\xc3", "continuation": b"\x80", "beyond": b"\xf4\x90\x80\x80",
        "control": b"a\x01\x1b\"\\\n", "astral": "\U0010ffff\u00e9".encode(), "raw": "`a\u00a0b`".encode(),
    }.items():
        text_at(const, f"str.{key}", value)
    for key, value in MANGLED.items():
        const.label(f"m.{key}").raw(value + b"\0")
    const.label("m.x").mangled("x")
    const.label("m.q_").mangled("q_")
    for level in range(1, 6):
        const.label(f"m.s{level}").mangled((1, f"s{level}"))
    const.label("m.selftype").mangled((1, "kid.selftype"))
    for key, parts in {
        "point": [(1, "point")], "point-args": [(1, "point"), "ySiG"], "array": ["SaySiG"], "optional": ["xSg"],
        "foundation": ["10Foundation4DataV"], "string-slot": [(2, "slot.string")], "object": ["So8NSObjectC"],
        "tuple": ["yt"], "metatype": ["Sim"], "other-parameter": ["q_"], "protocol": [(1, "p")],
        "absolute": [b"\x18"], "function": [(9, "point")],
    }.items():
        const.label(f"m.{key}").mangled(*parts)

    types2.label("record.late").rel("late")
    types.label("types").rel("point")
    types.label("record.size").rel("slot.size", 1)
    types.label("record.inner").rel("inner")
    types.label("record.far").rel("slot.far", 1)
    types.label("record.probe").rel("probe")
    types.label("record.spare").u32(0).u32(0)
    protos.label("protos").rel("p")
    proto.label("proto").rel("conformance")

    fieldmd.label("fields.point")
    fieldmd.rel("m.point").rel(None).u16(0, 12).u32(2)
    fieldmd.u32(2).rel("m.Si").rel("name.x").u32(2).rel("m.Si").rel("name.y")
    for index in (1, 2):
        fieldmd.label(f"fields.spare{index}").rel("m.Si").rel(None).u16(0, 12).u32(0)
    assocty.label("assoc").rel("m.point").rel("m.protocol").u32(1, 8).rel("name.element").rel("m.Si")
    assocty.label("assoc.spare").rel("m.point").rel("m.protocol").u32(0, 8)
    builtin.label("builtin").rel("m.int64").u32(8, 0x10008, 8, 0)
    typeref.label("m.int64").mangled("Bi64_")
    for name, value in (("x", "x"), ("y", "y"), ("element", "Element")):
        text_at(reflstr, f"name.{name}", value)
    other.label("mpenum").u32(0)
    again.label("types.again").u32(0)
    spare.label("spare").u32(0, 0x05020300)

    slots = image.section("__DATA_CONST", "__const")
    slots.label("slot.size").rebase("size")
    slots.label("slot.outer").bind("_$s4Host5OuterVMn")
    slots.label("slot.string").bind("_$sSSMn")
    slots.label("slot.hash").bind("_$sSHMp")
    slots.label("slot.point").rebase("point")
    slots.label("slot.demo").rebase("demo")
    for key, symbol, *_ in SYMBOLS:
        slots.label(f"slot.sym.{key}").bind(symbol)
    for key, symbol in BAD_SYMBOLS:
        slots.label(f"slot.sym.{key}").bind(symbol)
    slots.label("slot.last").rebase("point")
    slots.raw(bytes(0x1000 - len(slots.data))).label("slot.none").u64(0)
    slots.raw(bytes(0x3FF8 - len(slots.data))).label("slot.edge").u32(0).label("slot.cross").u32(0).u32(0, 0)
    slots.label("slot.far").rebase("far")
    slots.label("slot.far.bind").bind("_$sSiMn")
    if pointer_format != 12:
        slots.u32(0)
    slots.label("slot.odd").rebase("late")
    slots.align(16)
    info = image.section("__DATA_CONST", "__objc_imageinfo", 4)
    info.label("imageinfo").u32(0, 0x06040740)
    image.section("__DATA_CONST", "__swift5_types", 4).label("types.data").u32(0)

    built = image.build()
    base = Base(built.data, built.offsets, built.addresses)
    # The record sections stop before their spare records; a case grows them again.
    for name, size in (("__swift5_types", 20), ("__swift5_fieldmd", 40), ("__swift5_assocty", 24)):
        struct.pack_into("<Q", base.data, base.sections["__TEXT", name] + 40, size)
    return base


def make_long() -> Base:
    image = Image(pointer_format=6)
    const = image.section("__TEXT", "__const", 0x1000)
    types = image.section("__TEXT", "__swift5_types", 4)
    fieldmd = image.section("__TEXT", "__swift5_fieldmd", 4)
    module(const, "demo", "Demo")
    struct_(const, "probe", "demo", "Probe")
    for index in range(1, 5):
        struct_(const, f"t{index}", "demo" if index == 1 else f"t{index - 1}", "T")
    const.label("m.Si").mangled("Si")
    const.label("m.t4").mangled((1, "t4"))
    text_at(const, "name.x", "x")
    const.label("long").text("a" * 65537)
    types.label("record.probe").rel("probe")
    fieldmd.label("unattached").rel("m.Si").rel(None).u16(2, 12).u32(2048)
    fieldmd.label("case.0").u32(0).rel(None).rel("name.x")
    for index in range(1, 2048):
        fieldmd.label(f"case.{index}").u32(0).rel(None).rel("long", 1)
    slots = image.section("__DATA_CONST", "__const")
    slots.label("slot.long").bind("_" + "b" * 65536)
    built = image.build()
    base = Base(built.data, built.offsets, built.addresses)
    for name in ("t1", "t2", "t3"):
        struct.pack_into("<i", base.data, base.at(name) + 8, base.va("long") + 1 - base.va(name) - 8)
    struct.pack_into("<i", base.data, base.at("t4") + 8, base.va("long") + 9 - base.va("t4") - 8)
    struct.pack_into("<I", base.data, base.at("unattached") + 12, 1)
    struct.pack_into("<Q", base.data, base.sections["__TEXT", "__swift5_fieldmd"] + 40, 28)
    return base


FILLER = le("II", 0x7FFFFFF0, 8)  # a load command the contract does not list


def make_bare() -> Base:
    """One segment, 16,384 load commands, one type and no chained fixups."""
    text, types_at, size = 0x21000, 0x22000, 0x24000
    body = bytearray(size)

    def section(name: bytes, at: int, length: int) -> bytes:
        return le("16s16sQQIIIIIIII", name, b"__TEXT", BASE + at, length, at, 2, 0, 0, 0, 0, 0, 0)

    segment = le("II16sQQQQiiII", 0x19, 232, b"__TEXT", BASE, size, 0, size, 5, 5, 2, 0)
    segment += section(b"__const", text, 0x100) + section(b"__swift5_types", types_at, 4)
    commands = segment + FILLER * 16383
    body[0:32] = le("IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, 6, 16384, len(commands), 0, 0)
    body[32:32 + len(commands)] = commands
    body[text:text + 12] = le("IiI", 0, 0, 0x40 - 8)
    body[text + 0x40:text + 0x45] = b"Demo\0"
    body[text + 0x10:text + 0x2C] = le("IiiiiII", 0x51, -0x14, 0x50 - 0x18, 0, 0, 0, 0)
    body[text + 0x50:text + 0x56] = b"Probe\0"
    body[types_at:types_at + 4] = le("i", text + 0x10 - types_at)
    offsets = {"demo": text, "probe": text + 0x10, "record.probe": types_at}
    return Base(bytes(body), offsets, {key: BASE + value for key, value in offsets.items()})


# ------------------------------------------------------------ expected values

def section_values(index: int, name: str, records: int, read: int, declined: dict | None = None) -> list:
    return [[f"/sections/{index}/name", name], [f"/sections/{index}/records", records],
            [f"/sections/{index}/read", read], [f"/sections/{index}/declined", declined]]


def types_values(records: int, read: int, declined: dict | None = None) -> list:
    return section_values(0, "__swift5_types", records, read, declined)


def names(*expected: str | None) -> list:
    found = [[f"/types/{index}/name", name] for index, name in enumerate(expected)]
    return found + [[f"/types/{len(expected)}", None]]


BASE_NAMES = ("Demo.Point", "Demo.Size", "Host.Outer.Inner", "Demo.Far", "Demo.Late", "Demo.Probe")


def probe_refused(reason: str) -> list:
    """The record that a case repoints is declined; the other five types stay."""
    return types_values(5, 4, {reason: 1}) + [["/types/0/name", "Demo.Point"], ["/types/4/name", "Demo.Late"],
                                              ["/types/5", None]]


def probe_read(name: str, module_name: str | None = "Demo", private: bool | None = None) -> list:
    return types_values(5, 5) + [["/types/5/name", name], ["/types/5/module", module_name],
                                 ["/types/5/private", private], ["/types/0/name", "Demo.Point"]]


def slots_refused(reason: str) -> list:
    """Every slot fails: the two indirect records and the type with an indirect parent."""
    return (types_values(5, 2, {reason: 3}) + names("Demo.Point", "Demo.Late", "Demo.Probe")
            + [["/sections/1/read", 1]])


def size_refused(reason: str) -> list:
    return types_values(5, 4, {reason: 1}) + names("Demo.Point", "Host.Outer.Inner", "Demo.Far", "Demo.Late",
                                                   "Demo.Probe")


def far_refused(reason: str) -> list:
    return types_values(5, 4, {reason: 1}) + names("Demo.Point", "Demo.Size", "Host.Outer.Inner", "Demo.Late",
                                                   "Demo.Probe")


ALL_READ = types_values(5, 5) + names(*BASE_NAMES)
NO_HEADER = [["/image/pointers/encoding", "chained"], ["/image/pointers/formats", None],
             ["/image/pointers/importsFormat", None], ["/image/pointers/importCount", None]]


def int_type(mangled: str = "Si") -> dict:
    return {"mangled": mangled, "text": "Swift.Int"}


def document_values(base: Base, architecture: str, pointer_format: int, imports_format: int) -> list:
    imports = {symbol for _, symbol, *_ in SYMBOLS} | {symbol for _, symbol in BAD_SYMBOLS}
    imports |= {"_$s4Host5OuterVMn", "_$sSSMn", "_$sSHMp", "_$sSiMn"}

    def reference(kind: str, label: str, name: str) -> dict:
        return {"form": "direct", "kind": kind, "address": address(base.va(label)), "name": name}

    def named(kind: str, label: str, name: str) -> dict:
        return {"mangled": "_____", "references": [reference(kind, label, name)], "text": name}

    values = base.image_values() + [
        ["/kind", "airs.swift-metadata"], ["/schemaVersion", 1], ["/model", "swift-runtime-metadata-v1"],
        ["/pointerModel", "swift-metadata-pointer-v1"],
        ["/image/architecture", architecture], ["/image/fileType", "dylib"], ["/image/imageBase", "0x100000000"],
        ["/image/uuid", locate_uuid(base)], ["/image/platform", 1], ["/image/minimumOS", "27.0.0"],
        ["/image/sdk", "27.0.0"], ["/image/swiftABI", 7], ["/image/swiftLanguage", "6.4"],
        ["/image/pointers", {"encoding": "chained", "formats": [pointer_format], "importsFormat": imports_format,
                             "importCount": len(imports)}],
    ]
    for index, (name, records) in enumerate((("__swift5_types", 5), ("__swift5_types2", 1), ("__swift5_protos", 1),
                                             ("__swift5_proto", 1), ("__swift5_fieldmd", 1),
                                             ("__swift5_assocty", 1), ("__swift5_builtin", 1))):
        header = base.sections["__TEXT", name]
        values += section_values(index, name, records, records)
        values += [[f"/sections/{index}/address", address(base.long(header + 32))],
                   [f"/sections/{index}/bytes", base.long(header + 40)]]
    values += [["/sections/7", None],
               ["/uninterpretedSections", ["__DATA_CONST,__swift5_types", "__TEXT,__swift5_mpenum",
                                           "__TEXT,__swift5_types"]]]
    values += names(*BASE_NAMES)
    for index, label in enumerate(("point", "size", "inner", "far", "late", "probe")):
        values += [[f"/types/{index}/address", address(base.va(label))], [f"/types/{index}/kind", "struct"],
                   [f"/types/{index}/flags", 81], [f"/types/{index}/declined", None]]
    values += [
        ["/types/0/module", "Demo"], ["/types/0/section", "__swift5_types"], ["/types/0/fieldMetadata", "read"],
        ["/types/0/fields", [{"name": "x", "type": int_type(), "mutable": True},
                             {"name": "y", "type": int_type(), "mutable": True}]],
        ["/types/0/fieldOffsetVector", 2], ["/types/0/accessor", None], ["/types/0/private", None],
        ["/types/1/fieldMetadata", "absent"], ["/types/1/fields", None], ["/types/1/fieldOffsetVector", 0],
        ["/types/2/module", "Host"], ["/types/4/section", "__swift5_types2"],
        ["/protocols", [{"address": address(base.va("p")), "name": "Demo.P", "module": "Demo", "flags": 65603}]],
        ["/conformances", [{"address": address(base.va("conformance")), "flags": 0,
                            "type": reference("struct", "point", "Demo.Point"),
                            "protocol": reference("protocol", "p", "Demo.P")}]],
        ["/associatedTypes", [{"address": address(base.va("assoc")),
                               "conforming": named("struct", "point", "Demo.Point"),
                               "protocol": named("protocol", "p", "Demo.P"),
                               "types": [{"name": "Element", "type": int_type()}]}]],
        ["/builtinLayouts", [{"address": address(base.va("builtin")),
                              "type": {"mangled": "Bi64_", "text": "Builtin.Int64"}, "size": 8, "alignment": 8,
                              "stride": 8, "extraInhabitants": 0, "bitwiseTakable": True}]],
        ["/unattachedFields", []], ["/typeReferences", {"total": 6, "read": 6}],
    ]
    return values


# ------------------------------------------------------------ section 2: the image

def image_cases(base: Base, arm: Base, old: Base) -> None:
    case("unchanged", MAIN, "§2, §3, §4.1, §6", "The base image is read whole.",
         values=document_values(base, "arm64", 6, 1))
    case("unchanged-arm64e", E, "§2, §4.1", "The same records with authenticated-capable pointers and import format 3.",
         values=document_values(arm, "arm64e", 12, 3))
    case("unchanged-format-2", P64, "§2, §4.1", "The same records with pointer format 2 and import format 2.",
         values=document_values(old, "arm64", 2, 2))

    size = len(base.data)
    command_end = 32 + base.word(20)
    last, last_command, last_size = base.commands[-1]
    assert last_command == 0x80000034 and last_size == 16
    linkedit, data_const, text = (base.segments[name] for name in ("__LINKEDIT", "__DATA_CONST", "__TEXT"))

    case("length-31", MAIN, "§2 step 2", "31 bytes are not a Mach-O header.", length=31, refusal="notMachO64")
    case("length-32-no-commands", MAIN, "§2 steps 2 and 6",
         "A bare header of 32 bytes passes the first checks and has no segment.",
         [put(16, u32(0)), put(20, u32(0))], length=32, refusal="malformedSegment")
    for name, magic in (("32-bit", 0xFEEDFACE), ("big-endian", 0xCFFAEDFE), ("fat", 0xBEBAFECA)):
        case(f"magic-{name}", MAIN, "§2 step 2", "Only the little-endian 64-bit magic is accepted.",
             [put(0, u32(magic))], refusal="notMachO64")
    case("magic-before-cpu", MAIN, "§2 steps 2 and 3", "A wrong magic and a wrong CPU: the magic is checked first.",
         [put(0, u32(0xFEEDFACE)), put(4, u32(0x01000007))], refusal="notMachO64")
    for name, cpu in (("x86-64", 0x01000007), ("arm64-32", 0x0200000C)):
        case(f"cpu-{name}", MAIN, "§2 step 3", "Another CPU type.", [put(4, u32(cpu))], refusal="unsupportedCPU")
    case("cpu-before-file-type", MAIN, "§2 steps 3 and 4", "A wrong CPU and a wrong file type.",
         [put(4, u32(0x01000007)), put(12, u32(1))], refusal="unsupportedCPU")
    for number in (1, 3, 7, 9, 11):
        case(f"file-type-{number}", MAIN, "§2 step 4", "Only executables, dylibs and bundles are read.",
             [put(12, u32(number))], refusal="unsupportedFileType")
    for number, label in ((2, "execute"), (8, "bundle")):
        case(f"file-type-{label}", MAIN, "§2 step 4", "An accepted file type is named in the document.",
             [put(12, u32(number))], values=[["/image/fileType", label]] + ALL_READ)
    case("file-type-before-commands", MAIN, "§2 steps 4 and 5", "A wrong file type and a command of size 0.",
         [put(12, u32(1)), put(36, u32(0))], refusal="unsupportedFileType")
    for name, subtype, architecture in (("2", 2, "arm64e"), ("2-with-top-byte", 0x80000002, "arm64e"),
                                        ("1", 1, "arm64"), ("0x102", 0x102, "arm64")):
        case(f"cpu-subtype-{name}", MAIN, "§2", "arm64e is subtype 2 once the top byte is removed.",
             [put(8, u32(subtype))], values=[["/image/architecture", architecture]] + ALL_READ)

    # step 5: load commands
    case("commands-end-at-image-end", MAIN, "§2 steps 5 and 6",
         "The command area may end at the image end; the segments' file ranges are then past it.",
         length=command_end, refusal="malformedSegment")
    case("commands-past-image", MAIN, "§2 step 5", "The command area is one byte longer than the image.",
         length=command_end - 1, refusal="malformedLoadCommands")
    for number in (0, 4, 12):
        case(f"command-size-{number}", MAIN, "§2 step 5",
             "A command is at least 8 bytes and a multiple of 8.",
             [put(last + 4, u32(number))], refusal="malformedLoadCommands")
    case("command-past-area", MAIN, "§2 step 5", "The last command ends 8 bytes past the command area.",
         [put(last + 4, u32(24))], refusal="malformedLoadCommands")
    case("command-count-past-area", MAIN, "§2 step 5", "One command more than the area holds.",
         [put(16, u32(base.word(16) + 1))], refusal="malformedLoadCommands")
    case("command-area-slack", MAIN, "§2 step 5", "Bytes after the last command do not matter.",
         [put(20, u32(base.word(20) + 8))], values=ALL_READ)
    for number, label, short in ((0x19, "segment", 16), (0x1B, "uuid", 16), (0x2C, "encryption", 16),
                                 (0x32, "build-version", 16)):
        case(f"short-{label}-command", MAIN, "§2 step 5",
             "The last command takes a listed number with less than its fixed part.",
             [put(last, le("II", number, short))], refusal="malformedLoadCommands")
    case("short-fixups-command", MAIN, "§2 step 5", "A chained-fixups command of 8 bytes.",
         [put(last + 4, u32(8)), put(20, u32(base.word(20) - 8))], refusal="malformedLoadCommands")
    for delta, label in ((1, "one-more"), (-1, "one-less")):
        case(f"segment-section-count-{label}", MAIN, "§2 step 5",
             "A segment command is 72 bytes and 80 for each section.",
             [put(data_const + 64, u32(base.word(data_const + 64) + delta))], refusal="malformedLoadCommands")
    case("commands-before-segments", MAIN, "§2 steps 5 and 6",
         "A bad segment comes before a bad command in the file; the commands are checked first.",
         [put(text + 48, u64(0x100000)), put(last + 4, u32(12))], refusal="malformedLoadCommands")

    # step 6: segments
    end_of_linkedit = base.long(linkedit + 40) + base.long(linkedit + 48)
    assert end_of_linkedit == size
    case("file-range-one-past", MAIN, "§2 step 6", "The last segment's file range ends one byte past the image.",
         [put(linkedit + 48, u64(base.long(linkedit + 48) + 1))], refusal="malformedSegment")
    case("image-cut-by-one", MAIN, "§2 step 6", "The image is one byte short of its last segment.",
         length=size - 1, refusal="malformedSegment")
    case("image-with-tail", MAIN, "§2", "Bytes after the last segment belong to the slice and nothing else.",
         length=size + 8,
         values=[["/image/bytes", size + 8],
                 ["/image/sha256", hashlib.sha256(bytes(base.data) + bytes(8)).hexdigest()]] + ALL_READ)
    case("file-range-wraps", MAIN, "§1, §2 step 6", "File offset plus size is above 2^64 and does not wrap.",
         [put(linkedit + 40, u64(END - 8))], refusal="malformedSegment")
    case("empty-file-range-past-image", MAIN, "§2 step 6",
         "A segment without file bytes whose file offset is past the image.",
         [put(linkedit + 40, u64(size + 1)), put(linkedit + 48, u64(0))], refusal="malformedSegment")
    link_size = base.long(linkedit + 32)
    case("address-range-ends-at-2-64", MAIN, "§2 step 6", "An address range may end exactly at 2^64.",
         [put(linkedit + 24, u64(END - link_size))], values=ALL_READ)
    case("address-range-above-2-64", MAIN, "§2 step 6", "An address range that ends one byte above 2^64.",
         [put(linkedit + 24, u64(END - link_size + 1))], refusal="malformedSegment")
    case("file-size-equals-memory-size", MAIN, "§2 step 6", "The two sizes may be equal.",
         [put(linkedit + 32, u64(base.long(linkedit + 48)))], values=ALL_READ)
    case("file-size-above-memory-size", MAIN, "§2 step 6", "A file size one above the memory size.",
         [put(linkedit + 32, u64(base.long(linkedit + 48) - 1))], refusal="malformedSegment")
    case("segments-overlap", MAIN, "§2 step 6", "Two segments share their last and first 8 bytes of addresses.",
         [put(linkedit + 24, u64(base.long(linkedit + 24) - 8))], refusal="malformedSegment")
    case("empty-segment-inside-another", MAIN, "§2 step 6", "A segment of no memory size overlaps nothing.",
         [put(linkedit + 24, u64(BASE + 0x100)), put(linkedit + 32, u64(0)), put(linkedit + 48, u64(0))],
         values=[["/image/imageBase", "0x100000000"]] + [["/sections/0/name", "__swift5_types"]],)
    case("no-segment-at-file-offset-0", MAIN, "§2 step 6", "No segment starts at file offset 0.",
         [put(text + 40, u64(16))], refusal="malformedSegment")
    case("two-segments-at-file-offset-0", MAIN, "§2 step 6", "Two segments start at file offset 0.",
         [put(data_const + 40, u64(0))], refusal="malformedSegment")
    case("empty-segment-at-file-offset-0", MAIN, "§2 step 6",
         "A segment of no file size at offset 0 is not the image base.",
         [put(linkedit + 40, u64(0)), put(linkedit + 48, u64(0))],
         values=[["/image/imageBase", "0x100000000"], ["/sections/0/name", "__swift5_types"]])

    header = base.sections
    types_header = header["__TEXT", "__swift5_types"]
    for name in ("types", "types2", "protos", "proto", "fieldmd", "assocty", "builtin"):
        field = header["__TEXT", f"__swift5_{name}"]
        case(f"section-{name}-outside", MAIN, "§2 step 6",
             "The last four bytes of a record section lie past the file-backed part of its segment.",
             [put(field + 32, u64(BASE + TEXT_END - base.long(field + 40) + 4))], refusal="malformedSegment")
    case("section-ends-at-segment-end", MAIN, "§2 step 6, §3",
         "A section may end where the file-backed part of its segment ends.",
         [put(header["__TEXT", "__swift5_types2"] + 32, u64(BASE + TEXT_END - 4))],
         values=types_values(5, 5) + section_values(1, "__swift5_types2", 1, 0, {"nullReference": 1}))
    case("section-empty-at-segment-end", MAIN, "§2 step 6, §3",
         "An empty section at the very end of the file-backed part is inside it.",
         [put(types_header + 32, u64(BASE + TEXT_END)), put(types_header + 40, u64(0))],
         values=types_values(0, 0) + [["/sections/0/bytes", 0], ["/sections/1/read", 1]])
    case("section-empty-past-segment", MAIN, "§2 step 6", "An empty section is checked too.",
         [put(types_header + 32, u64(BASE + TEXT_END + 4)), put(types_header + 40, u64(0))],
         refusal="malformedSegment")
    info_header = header["__DATA_CONST", "__objc_imageinfo"]
    case("imageinfo-outside", MAIN, "§2 step 6", "The image info lies outside its segment.",
         [put(info_header + 32, u64(BASE))], refusal="malformedSegment")
    case("imageinfo-in-zero-fill", MAIN, "§2 step 6",
         "The image info is past the file bytes but within the memory of its segment.",
         [put(data_const + 48, u64(0x4020))], refusal="malformedSegment")
    for key, label in (("__swift5_typeref", "typeref"), ("__swift5_mpenum", "uninterpreted")):
        case(f"section-{label}-outside", MAIN, "§2 step 6", "Only the sections of the table are checked.",
             [put(header["__TEXT", key] + 32, u64(BASE - 0x1000))], values=ALL_READ)
    case("section-second-types-outside", MAIN, "§2 step 6, §3",
         "A second section of a name is not read, so its range is not checked.",
         [put(header["__TEXT", "__swift5_types#2"] + 32, u64(BASE - 0x1000))], values=ALL_READ)
    case("section-data-types-outside", MAIN, "§2 step 6, §3", "A section of another segment is not checked.",
         [put(header["__DATA_CONST", "__swift5_types"] + 32, u64(BASE - 0x1000))], values=ALL_READ)

    # step 7: encryption
    def encryption(identifier: int) -> bytes:
        return le("IIIIII", 0x2C, 24, 0x4000, 0, identifier, 0)

    case("encryption-identifier-zero", MAIN, "§2 step 7", "An encryption command that says not encrypted.",
         base.new_command(encryption(0)), values=ALL_READ)
    case("encrypted", MAIN, "§2 step 7", "A nonzero encryption identifier.", base.new_command(encryption(1)),
         refusal="encryptedImage")
    case("second-encryption-command", MAIN, "§2 step 7", "Any encryption command may refuse the image.",
         base.new_command(encryption(0), encryption(1)), refusal="encryptedImage")
    case("segment-before-encryption", MAIN, "§2 steps 6 and 7", "A bad segment and an encrypted image.",
         base.new_command(encryption(1)) + [put(linkedit + 48, u64(base.long(linkedit + 48) + 1))],
         refusal="malformedSegment")
    case("commands-before-encryption", MAIN, "§2 steps 5 and 7", "An encrypted image with a bad later command.",
         base.new_command(encryption(1), le("II", 0x1B, 16) + bytes(8)), refusal="malformedLoadCommands")

    # identifier, build version, image info, image base
    uuid_at, build_at = base.command(0x1B), base.command(0x32)
    case("uuid-first-wins", MAIN, "§2", "Only the first identifier is reported.",
         base.new_command(le("II", 0x1B, 24) + bytes(range(16))), values=[["/image/uuid", locate_uuid(base)]])
    case("uuid-upper-case-groups", MAIN, "§2", "The identifier is written in upper-case groups.",
         [put(uuid_at + 8, bytes(range(0xA0, 0xB0)))],
         values=[["/image/uuid", "A0A1A2A3-A4A5-A6A7-A8A9-AAABACADAEAF"]])
    case("uuid-missing", MAIN, "§2", "Without an identifier command there is no uuid.",
         [put(uuid_at, u32(0x7FFFFFF0))], values=[["/image/uuid", None], ["/image/platform", 1]] + ALL_READ)
    case("build-version-values", MAIN, "§2, §12.2", "Versions are written with three numbers.",
         [put(build_at + 8, le("III", 6, 0x000D0201, 0xFFFFFFFF))],
         values=[["/image/platform", 6], ["/image/minimumOS", "13.2.1"], ["/image/sdk", "65535.255.255"]])
    case("build-version-zero", MAIN, "§2, §12.1", "Zero is a value and is written.",
         [put(build_at + 8, le("III", 0, 0, 0))],
         values=[["/image/platform", 0], ["/image/minimumOS", "0.0.0"], ["/image/sdk", "0.0.0"]])
    case("build-version-missing", MAIN, "§2", "Without the command there is no platform or version.",
         [put(build_at, u32(0x7FFFFFF0))],
         values=[["/image/platform", None], ["/image/minimumOS", None], ["/image/sdk", None],
                 ["/image/uuid", locate_uuid(base)]])
    case("build-version-first-wins", MAIN, "§2", "Only the first build version is reported.",
         base.new_command(le("IIIIII", 0x32, 24, 2, 0x000E0000, 0x000E0000, 0)),
         values=[["/image/platform", 1], ["/image/minimumOS", "27.0.0"]])
    word = base.at("imageinfo") + 4
    none = [["/image/swiftABI", None], ["/image/swiftLanguage", None], ["/image/platform", 1]]
    case("imageinfo-short", MAIN, "§2", "An image info under 8 bytes says nothing.",
         [put(info_header + 40, u64(7))], values=none)
    case("imageinfo-abi-zero", MAIN, "§2", "ABI 0 means both keys are absent.",
         [put(word, u32(0x06040040))], values=none)
    case("imageinfo-language-zero", MAIN, "§2", "A language of 0.0 with an ABI is written.",
         [put(word, u32(0x0000FF00))], values=[["/image/swiftABI", 255], ["/image/swiftLanguage", "0.0"]])
    case("imageinfo-first-in-any-segment", MAIN, "§2", "The first section of that name in load order counts.",
         [put(header["__TEXT", "__spare"], b"__objc_imageinfo")],
         values=[["/image/swiftABI", 3], ["/image/swiftLanguage", "5.2"]])
    case("imageinfo-missing", MAIN, "§2", "Without the section both keys are absent.",
         [put(info_header, b"__objc_imagenfo\0")], values=none)
    case("text-segment-renamed", MAIN, "§2, §3",
         "The image base is the segment at file offset 0 whatever its name; records come only from __TEXT.",
         [put(text + 8, b"__TEXU\0")],
         values=[["/image/imageBase", "0x100000000"], ["/sections", []], ["/types", []], ["/protocols", []],
                 ["/conformances", []], ["/typeReferences", {"total": 0, "read": 0}],
                 ["/uninterpretedSections",
                  ["__DATA_CONST,__swift5_types"] + [f"__TEXU,__swift5_{name}" for name in (
                      "assocty", "builtin", "fieldmd", "mpenum", "proto", "protos", "reflstr", "typeref", "types",
                      "types2")]]])

    # mapping
    pool = base.data.index(b"_$s4Host5OuterVMn\0", base.long(linkedit + 40))
    in_linkedit = base.long(linkedit + 24) + pool - base.long(linkedit + 40)
    name_in_linkedit = [base.rel("record.probe", "probe"), base.rel("probe", in_linkedit, plus=8)]
    case("name-in-linkedit", MAIN, "§2", "__LINKEDIT is never mapped.", name_in_linkedit,
         values=probe_refused("unmappedAddress"))
    case("name-in-renamed-linkedit", MAIN, "§2", "The same bytes are mapped in a segment of another name.",
         name_in_linkedit + [put(linkedit + 8, b"__OTHER\0\0\0")],
         values=probe_read("Demo._$s4Host5OuterVMn"))
    # The low bits of a type record are a kind, so a conformance record shows these two.
    misaligned = section_values(3, "__swift5_proto", 1, 0, {"misalignedAddress": 1}) + [["/conformances", []]]
    case("descriptor-misaligned", MAIN, "§2", "A descriptor address must be a multiple of 4.",
         [base.rel("proto", "conformance", add=2)], values=misaligned)
    case("descriptor-misaligned-and-unmapped", MAIN, "§2", "Alignment is checked before the mapping.",
         [base.rel("proto", BASE + 0x100002)], values=misaligned)
    case("descriptor-unmapped", MAIN, "§2", "An address past the last segment.",
         [base.rel("record.probe", BASE + 0x100000)], values=probe_refused("unmappedAddress"))
    case("descriptor-below-image-base", MAIN, "§2", "An address before the first segment.",
         [base.rel("record.probe", BASE - 0x100)], values=probe_refused("unmappedAddress"))


# ------------------------------------------------------------ section 3: sections

def section_cases(base: Base) -> None:
    types_header = base.sections["__TEXT", "__swift5_types"]
    size_of = types_header + 40

    def grow(name: str, size: int) -> list:
        return put(base.sections["__TEXT", name] + 40, u64(size))

    mpenum = base.sections["__TEXT", "__swift5_mpenum"]

    def listed(*extra: str) -> list:
        found = {"__DATA_CONST,__swift5_types", "__TEXT,__swift5_types", *extra}
        return [["/uninterpretedSections", sorted(found, key=str.encode)]]

    for label, raw, written in (
        ("comma", b"__swift5_a,b", "__swift5_a%2cb"), ("percent", b"__swift5_a%b", "__swift5_a%25b"),
        ("space", b"__swift5_a b", "__swift5_a%20b"), ("delete", b"__swift\x7f", "__swift%7f"),
        ("high", b"__swift\xc3\xa9", "__swift%c3%a9"), ("control", b"__swift\x01", "__swift%01"),
        ("sixteen", b"__swift5_abcdefg", "__swift5_abcdefg"), ("prefix-only", b"__swift", "__swift"),
        ("after-zero", b"__swift5_a\0junk", "__swift5_a"), ("printable-ends", b"__swift!~", "__swift!~"),
    ):
        case(f"section-name-{label}", MAIN, "§3", "How an uninterpreted section is named.",
             [put(mpenum, raw.ljust(16, b"\0"))], values=listed("__TEXT," + written) + ALL_READ)
    case("section-name-not-swift", MAIN, "§3", "Only names that begin with __swift are listed.",
         [put(mpenum, b"__swif\0".ljust(16, b"\0"))], values=listed())
    data_const = base.segments["__DATA_CONST"]
    case("segment-name-escaped", MAIN, "§3", "Segment names are escaped the same way.",
         [put(data_const + 8, b"__D,%\0".ljust(16, b"\0"))],
         values=[["/uninterpretedSections", ["__D%2c%25,__swift5_types", "__TEXT,__swift5_mpenum",
                                             "__TEXT,__swift5_types"]]])
    case("uninterpreted-listed-once", MAIN, "§3", "Two sections that give the same string are listed once.",
         [put(data_const + 8, b"__TEXT\0".ljust(16, b"\0"))],
         values=[["/uninterpretedSections", ["__TEXT,__swift5_mpenum", "__TEXT,__swift5_types"]]] + ALL_READ)
    case("uninterpreted-byte-order", MAIN, "§3", "The strings are listed in byte order as written.",
         [put(mpenum, b"__swift\x80".ljust(16, b"\0")),
          put(base.sections["__TEXT", "__spare"], b"__swift~".ljust(16, b"\0"))],
         values=listed("__TEXT,__swift%80", "__TEXT,__swift~"))
    case("second-typeref-listed", MAIN, "§3", "Only the first __swift5_typeref is left out of the list.",
         [put(mpenum, b"__swift5_typeref")], values=listed("__TEXT,__swift5_typeref"))
    case("section-own-fields-ignored", MAIN, "§2",
         "A section's own segment name and file offset are not used.",
         [put(types_header + 16, b"__DATA\0".ljust(16, b"\0")), put(types_header + 48, u32(0))],
         values=ALL_READ + listed("__TEXT,__swift5_mpenum"))
    case("section-renamed-away", MAIN, "§3, §12.1", "The sections list names only sections that are there.",
         [put(base.sections["__TEXT", "__swift5_types2"], b"__swift5_typos\0".ljust(16, b"\0"))],
         values=[["/sections/0/name", "__swift5_types"], ["/sections/1/name", "__swift5_protos"], ["/sections/6", None]]
         + names(*(name for name in BASE_NAMES if name != "Demo.Late"))
         + listed("__TEXT,__swift5_mpenum", "__TEXT,__swift5_typos"))
    case("section-second-takes-over", MAIN, "§3", "Renaming the first section makes the second one the records.",
         [put(types_header, b"__swift5_typos\0".ljust(16, b"\0"))]
         + [base.rel("types.again", "probe")],
         values=types_values(1, 1) + [["/types/0/name", "Demo.Late"], ["/types/1/name", "Demo.Probe"],
                                      ["/types/2", None]])

    case("records-remainder", MAIN, "§3", "Two bytes after the last record are one more record.",
         [put(size_of, u64(22))], values=types_values(6, 5, {"partialRecord": 1}) + names(*BASE_NAMES))
    case("records-remainder-only", MAIN, "§3", "A section shorter than one record.",
         [put(size_of, u64(2))], values=types_values(1, 0, {"partialRecord": 1}))
    case("records-empty-section", MAIN, "§3, §12.1", "An empty section is listed with zeros.",
         [put(size_of, u64(0))], values=types_values(0, 0) + [["/sections/0/bytes", 0]])
    case("records-null", MAIN, "§3, §7", "A record of zero is a null reference.", [put(size_of, u64(24))],
         values=types_values(6, 5, {"nullReference": 1}))
    builtin_header = base.sections["__TEXT", "__swift5_builtin"]
    case("builtin-remainder", MAIN, "§3", "A builtin section has records of 20 bytes.",
         [put(builtin_header + 40, u64(22))],
         values=section_values(6, "__swift5_builtin", 2, 1, {"partialRecord": 1}))
    case("section-misaligned", MAIN, "§3", "A misaligned section is one declined record.",
         [put(types_header + 32, u64(base.long(types_header + 32) + 2)), put(size_of, u64(16))],
         values=types_values(1, 0, {"misalignedAddress": 1}) + [["/sections/1/read", 1], ["/types/0/name",
                                                                                          "Demo.Late"]])
    case("section-misaligned-empty", MAIN, "§3", "A misaligned section is one record even when empty.",
         [put(types_header + 32, u64(base.long(types_header + 32) + 2)), put(size_of, u64(0))],
         values=types_values(1, 0, {"misalignedAddress": 1}))
    fields_header = base.sections["__TEXT", "__swift5_fieldmd"]
    case("walked-section-misaligned", MAIN, "§3, §7.5",
         "A misaligned field section is declined; the type still reads its own descriptor.",
         [put(fields_header + 32, u64(base.long(fields_header + 32) + 1)), put(fields_header + 40, u64(32))],
         values=section_values(4, "__swift5_fieldmd", 1, 0, {"misalignedAddress": 1})
         + [["/types/0/fieldMetadata", "read"], ["/unattachedFields", []]])

    case("duplicate-record", MAIN, "§3", "A second record for the same descriptor.",
         [base.rel("record.probe", "point")], values=types_values(5, 4, {"duplicateRecord": 1})
         + names("Demo.Point", "Demo.Size", "Host.Outer.Inner", "Demo.Far", "Demo.Late"))
    case("duplicate-across-type-sections", MAIN, "§3",
         "__swift5_types comes before __swift5_types2, whatever the load order.",
         [base.rel("record.late", "point")],
         values=types_values(5, 5) + section_values(1, "__swift5_types2", 1, 0, {"duplicateRecord": 1})
         + [["/types/0/section", "__swift5_types"], ["/types/4/name", "Demo.Probe"], ["/types/5", None]])
    case("duplicate-through-slot", MAIN, "§3, §7", "A direct record repeats what a slot record named.",
         [base.rel("record.probe", "size")], values=types_values(5, 4, {"duplicateRecord": 1})
         + names("Demo.Point", "Demo.Size", "Host.Outer.Inner", "Demo.Far", "Demo.Late"))
    two = [put(size_of, u64(24))]
    case("duplicate-of-declined", MAIN, "§3, §7", "A declined record still names its descriptor.",
         two + [base.rel("record.probe", "a1"), base.rel("record.spare", "a1")],
         values=types_values(6, 4, {"contextKind:2": 1, "duplicateRecord": 1}))
    case("duplicate-of-unmapped", MAIN, "§3, §7", "A second record for an address that is not mapped.",
         two + [base.rel("record.probe", BASE + 0x100000), base.rel("record.spare", BASE + 0x100000)],
         values=types_values(6, 4, {"unmappedAddress": 1, "duplicateRecord": 1}))
    case("two-imported-records", MAIN, "§3, §7", "Imported records have no address and do not repeat each other.",
         two + [base.rel("record.probe", "slot.string", add=1), base.rel("record.spare", "slot.string", add=1)],
         values=types_values(6, 4, {"importedTypeRecord": 2}))
    case("same-address-other-kind", MAIN, "§3, §9", "A protocol record and a type record are different kinds.",
         [base.rel("protos", "point")],
         values=types_values(5, 5) + section_values(2, "__swift5_protos", 1, 0, {"contextKind:17": 1})
         + [["/protocols", []]])

    # walked records
    extra = lambda label: {"address": address(base.va(label)), "kind": "struct", "type": int_type()}
    both = section_values(4, "__swift5_fieldmd", 2, 2)
    case("walked-two-records", MAIN, "§3, §11", "A field descriptor that no type names is read too.",
         [grow("__swift5_fieldmd", 56)],
         values=both + [["/unattachedFields", [extra("fields.spare1")]],
                        ["/typeReferences", {"total": 7, "read": 7}]])
    stop = lambda reason: section_values(4, "__swift5_fieldmd", 2, 1, {reason: 1}) + [["/unattachedFields", []]]
    spare = base.at("fields.spare1")
    case("walked-head-partial", MAIN, "§3", "Fifteen bytes are not a head.", [grow("__swift5_fieldmd", 55)],
         values=stop("partialRecord"))
    case("walked-head-before-record-size", MAIN, "§3",
         "A partial head with a wrong record size is a partial record.",
         [grow("__swift5_fieldmd", 52), put(spare + 10, u16(8))], values=stop("partialRecord"))
    for wrong in (0, 8, 16):
        case(f"walked-record-size-{wrong}", MAIN, "§3", "Field records are 12 bytes.",
             [grow("__swift5_fieldmd", 72), put(spare + 10, u16(wrong))], values=stop("recordSize"))
    case("walked-record-size-before-entries", MAIN, "§3", "A wrong size and entries that do not fit.",
         [grow("__swift5_fieldmd", 72), put(spare + 10, u16(8)), put(spare + 12, u32(1000))],
         values=stop("recordSize"))
    case("walked-entries-do-not-fit", MAIN, "§3", "One entry more than the section holds; the rest is one record.",
         [grow("__swift5_fieldmd", 72), put(spare + 12, u32(2))], values=stop("partialRecord"))
    case("walked-entries-count-huge", MAIN, "§3", "A count of 2^32 - 1.",
         [grow("__swift5_fieldmd", 72), put(spare + 12, u32(0xFFFFFFFF))], values=stop("partialRecord"))
    case("walked-first-record-wrong", MAIN, "§3, §7.5", "Nothing after a wrong record is walked.",
         [grow("__swift5_fieldmd", 72), put(base.at("fields.point") + 10, u16(8))],
         values=section_values(4, "__swift5_fieldmd", 1, 0, {"recordSize": 1})
         + [["/unattachedFields", []], ["/types/0/fieldMetadata", "declined:fieldRecordSize"],
            ["/types/0/fields", None]])
    assoc = base.at("assoc.spare")
    case("walked-associated-two", MAIN, "§3, §11", "A record with no entries is read and has an empty list.",
         [grow("__swift5_assocty", 40)],
         values=section_values(5, "__swift5_assocty", 2, 2)
         + [["/associatedTypes/1/address", address(base.va("assoc.spare"))], ["/associatedTypes/1/types", []]])
    stop_assoc = lambda reason: section_values(5, "__swift5_assocty", 2, 1, {reason: 1}) + [["/associatedTypes/1",
                                                                                             None]]
    case("walked-associated-record-size", MAIN, "§3, §11", "Associated type records are 8 bytes.",
         [grow("__swift5_assocty", 40), put(assoc + 12, u32(12))], values=stop_assoc("recordSize"))
    case("walked-associated-entries", MAIN, "§3", "Entries that run past the section.",
         [grow("__swift5_assocty", 40), put(assoc + 8, u32(1))], values=stop_assoc("partialRecord"))


# ------------------------------------------------------------ section 4: pointers

def pointer_cases(base: Base, arm: Base, old: Base) -> None:
    linkedit, data_const = base.segments["__LINKEDIT"], base.segments["__DATA_CONST"]
    fixups = base.command(0x80000034)
    data, data_size = base.word(fixups + 8), base.word(fixups + 12)
    starts = data + base.word(data + 4)
    imports = data + base.word(data + 8)
    symbols = data + base.word(data + 12)
    count = base.word(data + 16)
    record = starts + base.word(starts + 8)
    page0, page1 = record + 22, record + 24
    size_slot, far_slot = base.at("slot.size"), base.at("slot.far")

    def slot(label: str, value: int, on: Base = base) -> list:
        return put(on.at(label), u64(value))

    def value(label: str, on: Base = base) -> int:
        return on.long(on.at(label))

    def probe_slot(target: int | str, on: Base = base) -> list:
        """The probe record becomes an indirect record through this slot."""
        return on.rel("record.probe", target, add=1)

    def probe_parent(target: str, add: int = 0) -> list:
        """The probe record names kid.hall, whose parent becomes this slot."""
        return [base.rel("record.probe", "kid.hall"), base.rel("kid.hall", target, add=1 + add, plus=4)]

    case("parent-through-rebase", MAIN, "§4, §6", "An indirect parent through a slot that holds a local address.",
         probe_parent("slot.demo"), values=probe_read("Demo.Kid"))
    case("parent-direct-misaligned", MAIN, "§4, §6", "A direct parent pointer two bytes past a context.",
         [base.rel("record.probe", "kid.hall"), base.rel("kid.hall", "hall", add=2, plus=4)],
         values=probe_refused("misalignedAddress"))
    case("slot-misaligned", MAIN, "§4.1", "A slot address that is not a multiple of 4.",
         probe_parent("slot.demo", 2), values=probe_refused("misalignedAddress"))
    case("slot-misaligned-and-unmapped", MAIN, "§4.1", "Alignment comes before the mapping.",
         probe_parent("slot.demo", 0x100002), values=probe_refused("misalignedAddress"))
    case("slot-unmapped", MAIN, "§4.1", "A slot past the last segment.",
         [probe_slot(BASE + 0x100000)], values=probe_refused("unmappedAddress"))
    case("slot-in-linkedit", MAIN, "§2, §4.1", "A slot in __LINKEDIT is not mapped.",
         [probe_slot(base.long(linkedit + 24))], values=probe_refused("unmappedAddress"))
    case("slot-half-mapped", MAIN, "§4.1", "Four of the eight bytes of a slot are mapped.",
         [probe_slot(base.long(linkedit + 24) - 4)], values=probe_refused("unmappedAddress"))
    case("slot-last-eight-bytes", MAIN, "§4.1", "The last eight mapped bytes hold no fixup.",
         [probe_slot(base.long(linkedit + 24) - 8)], values=probe_refused("slotNotAFixup"))

    nothing = [put(fixups, u32(0x7FFFFFF0))]
    none = [["/image/pointers", {"encoding": "none"}]]
    case("no-chained-fixups", MAIN, "§4.1", "Without the command no slot resolves.", nothing,
         values=slots_refused("noChainedFixups") + none)
    case("unmapped-before-fixups", MAIN, "§4.1", "An unmapped slot in an image without fixups.",
         nothing + [probe_slot(BASE + 0x100000)],
         values=types_values(5, 1, {"noChainedFixups": 3, "unmappedAddress": 1}))
    tail = data_size
    for name, why, edits in (
        ("two-fixups-commands", "Two commands.", base.new_command(le("IIII", 0x80000034, 16, data, data_size))),
        ("fixups-data-past-file", "The data ends one byte past the file.",
         [put(fixups + 12, u32(len(base.data) - data + 1))]),
        ("fixups-data-offset-past-file", "The data starts past the file.", [put(fixups + 8, u32(0xFFFFFF00))]),
        ("fixups-data-27-bytes", "Too short for a header.", [put(fixups + 12, u32(27))]),
        ("fixups-version-1", "Only version 0.", [put(data, u32(1))]),
        ("imports-format-0", "Import formats are 1, 2 and 3.", [put(data + 20, u32(0))]),
        ("imports-format-4", "Import formats are 1, 2 and 3.", [put(data + 20, u32(4))]),
        ("symbols-format-1", "Only uncompressed symbols.", [put(data + 24, u32(1))]),
        ("starts-offset-outside", "The starts offset is outside the data.", [put(data + 4, u32(tail + 4))]),
        ("starts-offset-at-end", "The starts offset is the end of the data.", [put(data + 4, u32(tail))]),
        ("symbols-offset-outside", "The symbols offset is outside the data.", [put(data + 12, u32(tail + 4))]),
        ("imports-offset-outside", "The import table is outside the data.", [put(data + 8, u32(tail + 4))]),
        ("import-count-huge", "The import table does not fit.", [put(data + 16, u32(0xFFFFFFFF))]),
    ):
        case(name, MAIN, "§4.1", why, edits, values=slots_refused("fixupHeader") + NO_HEADER)
    fits = (data_size - base.word(data + 8)) // 4
    case("import-table-ends-at-data", MAIN, "§4.1", "The largest import table that still lies inside the data.",
         [put(data + 16, u32(fits))], values=ALL_READ + [["/image/pointers/importCount", fits]])
    case("import-table-one-past", MAIN, "§4.1", "One import entry more than the data holds.",
         [put(data + 16, u32(fits + 1))], values=slots_refused("fixupHeader") + NO_HEADER)

    segment = lambda name, why, edits, extra=(): case(name, MAIN, "§4.1", why, edits,
                                                      values=slots_refused("fixupSegment") + list(extra))
    segment("starts-table-cut", "The segment count does not lie inside the data.",
            [put(data + 4, u32(data_size - 2))], NO_HEADER)
    segment("starts-table-too-long", "More entries than there are segments.", [put(starts, u32(4))], NO_HEADER)
    segment("starts-table-past-data", "Entries that run past the data.", [put(starts, u32(0x10000000))], NO_HEADER)
    segment("starts-entry-outside", "The segment's entry leads outside the data.",
            [put(starts + 8, u32(data_size))], [["/image/pointers/formats", None],
                                                ["/image/pointers/importsFormat", 1]])
    segment("starts-pages-outside", "The page starts do not lie inside the data.", [put(record + 20, u16(0xFFFF))],
            [["/image/pointers/importsFormat", 1]])
    formats = [["/image/pointers/formats", [6]]]
    segment("starts-segment-offset", "The record is for another segment offset.",
            [put(record + 8, u64(0x8000))], formats)
    segment("starts-page-size", "Pages are 0x4000 bytes.", [put(record + 4, u16(0x1000))], formats)
    case("header-before-segment", MAIN, "§4.1", "A bad header and a bad table.",
         [put(data, u32(1)), put(starts, u32(4))], values=slots_refused("fixupHeader") + NO_HEADER)
    case("other-segment-entry-bad", MAIN, "§4.1", "A bad record for __TEXT does not touch the other segment.",
         [put(starts + 4, u32(data_size))], values=ALL_READ + formats)
    case("segment-before-slot", MAIN, "§4.1", "A table that is too long and no entry for the segment.",
         [put(starts, u32(4)), put(starts + 8, u32(0))], values=slots_refused("fixupSegment"))

    not_fixup = lambda name, why, edits, expected, extra=(): case(name, MAIN, "§4.1", why, edits,
                                                                  values=expected + list(extra))
    not_fixup("segment-without-entry", "The segment's entry is zero.", [put(starts + 8, u32(0))],
              slots_refused("slotNotAFixup"), [["/image/pointers/formats", None],
                                              ["/image/pointers/importsFormat", 1]])
    not_fixup("starts-table-too-short", "The table ends before the segment.", [put(starts, u32(1))],
              slots_refused("slotNotAFixup"), [["/image/pointers/formats", None]])
    for number in (0, 1, 3, 9):
        case(f"pointer-format-{number}", MAIN, "§4.1", "A pointer format the contract does not read.",
             [put(record + 6, u16(number))],
             values=slots_refused(f"fixupFormat:{number}") + [["/image/pointers/formats", [number]]])
    case("segment-before-format", MAIN, "§4.1", "A wrong segment offset and a wrong format.",
         [put(record + 8, u64(0)), put(record + 6, u16(9))], values=slots_refused("fixupSegment"))
    case("format-before-chain", MAIN, "§4.1", "A wrong format and a slot that no chain reaches.",
         [put(record + 6, u16(9)), probe_slot("slot.none")],
         values=types_values(5, 1, {"fixupFormat:9": 4}))
    not_fixup("slot-not-in-chain", "Eight zero bytes after the last fixup of the page.", [probe_slot("slot.none")],
              probe_refused("slotNotAFixup"))
    not_fixup("slot-in-segment-without-fixups", "A slot in __TEXT.", [probe_slot("point")],
              probe_refused("slotNotAFixup"))
    not_fixup("slot-past-page-count", "The record has one page only.", [put(record + 20, u16(1))],
              far_refused("slotNotAFixup"))
    for name, start in (("none", 0xFFFF), ("high-bit", 0x8008)):
        not_fixup(f"page-start-{name}", "A start with the high bit.", [put(page1, u16(start))],
                  far_refused("slotNotAFixup"))
    not_fixup("page-start-skips-slot", "The chain starts after the first slot.", [put(page0, u16(8))],
              size_refused("slotNotAFixup"))

    case("slot-at-4-mod-8", MAIN, "§4.1", "A slot need only be a multiple of 4; types2 then repeats its type.",
         [probe_slot("slot.odd")],
         values=types_values(5, 5) + section_values(1, "__swift5_types2", 1, 0, {"duplicateRecord": 1})
         + [["/types/4/name", "Demo.Late"], ["/types/4/section", "__swift5_types"], ["/types/5", None]])

    nexts = 0xFFF << 51
    after = lambda label, units, on=base: put(on.at(label), u64(value(label, on) & ~nexts | units << 51))
    not_fixup("chain-jumps-over-slot", "The next fixup is past the slot that is wanted.", [after("slot.size", 4)],
              types_values(5, 4, {"slotNotAFixup": 1}))
    case("chain-ends-early", MAIN, "§4.1", "A next of 0 ends the chain.", [after("slot.size", 0)],
         values=types_values(5, 4, {"slotNotAFixup": 1})
         + names("Demo.Point", "Demo.Size", "Demo.Far", "Demo.Late", "Demo.Probe"))

    last = base.at("slot.last")
    for name, label, expected in (("chain-to-page-end", "slot.edge", probe_read("Demo.Probe")),
                                  ("chain-leaves-page", "slot.cross", probe_refused("slotNotAFixup"))):
        target = base.at(label)
        edits = [after("slot.last", (target - last) // 4), slot(label, base.va("probe") - BASE),
                 probe_slot(label)]
        case(name, MAIN, "§4.1", "A slot at the end of a page: inside it, or crossing into the next.", edits,
             values=expected)

    tagged = lambda bit: slot("slot.size", value("slot.size") | 1 << bit)
    for bit in (36, 43):
        case(f"rebase-tag-bit-{bit}", MAIN, "§4.1", "A rebase with a tag bit.", [tagged(bit)],
             values=size_refused("taggedPointer"))
    for bit in (44, 50):
        case(f"rebase-reserved-bit-{bit}", MAIN, "§4.1", "A bit the table does not name is not a tag.",
             [tagged(bit)], values=ALL_READ)
    case("rebase-target-bit-35", MAIN, "§4.1", "Bit 35 belongs to the target.", [tagged(35)],
         values=size_refused("unmappedAddress"))
    target = lambda where: slot("slot.size", value("slot.size") & nexts | where)
    case("rebase-target-last-byte", MAIN, "§4.1", "The last mapped byte: the slot resolves, the descriptor is misaligned.",
         [target(base.long(linkedit + 24) - 1 - BASE)], values=size_refused("misalignedAddress"))
    case("rebase-target-unmapped", MAIN, "§4.1", "The first byte of __LINKEDIT.",
         [target(base.long(linkedit + 24) - BASE)], values=size_refused("unmappedAddress"))
    case("tag-before-target", MAIN, "§4.1", "A tagged pointer to an unmapped address.",
         [target(1 << 35 | 1 << 36)], values=size_refused("taggedPointer"))
    case("chain-before-tag", MAIN, "§4.1", "A tagged value that no chain reaches.",
         [slot("slot.none", 1 << 36), probe_slot("slot.none")], values=probe_refused("slotNotAFixup"))

    # binds
    through = probe_slot("slot.string")
    ordinal = value("slot.string") & 0xFFFFFF
    entry = imports + 4 * ordinal
    name_at = symbols + (base.word(entry) >> 9)
    imported = probe_refused("importedTypeRecord")
    case("bind-record", MAIN, "§4.1, §7", "A type record through a bound slot is imported.", [through],
         values=imported)
    bound = lambda bits: slot("slot.string", value("slot.string") | bits)
    ordinal_is = lambda number: slot("slot.string", value("slot.string") & ~0xFFFFFF | number)
    case("bind-ordinal-last", MAIN, "§4.1", "The last import.", [through, ordinal_is(count - 1)], values=imported)
    case("bind-ordinal-count", MAIN, "§4.1", "One past the last import.", [through, ordinal_is(count)],
         values=probe_refused("importIndex"))
    name_offset = lambda offset: put(entry, u32(1 | offset << 9))
    for name, why, edit in (
        ("empty", "An empty name.", name_offset(0)),
        ("outside", "A name past the data.", name_offset(data_size - (symbols - data))),
        ("not-utf8", "A name that is not UTF-8.", put(name_at + 3, b"\xff")),
    ):
        case(f"bind-name-{name}", MAIN, "§4.1", why, [through, edit], values=probe_refused("importName"))
    final = max(base.word(imports + 4 * index) >> 9 for index in range(count))
    cut = base.data.index(0, symbols + final) - data
    last_ordinal = next(index for index in range(count) if base.word(imports + 4 * index) >> 9 == final)
    case("bind-name-unterminated", MAIN, "§4.1", "The data ends where the last name's zero byte would be.",
         [put(fixups + 12, u32(cut)), through, ordinal_is(last_ordinal)],
         values=types_values(5, 4, {"importName": 1}))
    case("bind-name-ends-at-data", MAIN, "§4.1", "The last name's zero byte is the last byte of the data.",
         [put(fixups + 12, u32(cut + 1)), through, ordinal_is(last_ordinal)], values=imported)
    case("bind-addend", MAIN, "§4.1", "A bound slot with an addend.", [through, bound(1 << 24)],
         values=probe_refused("boundAddend"))
    case("bind-addend-high-bit", MAIN, "§4.1", "The addend byte is unsigned.", [through, bound(0x80 << 24)],
         values=probe_refused("boundAddend"))
    for bit in (32, 50):
        case(f"bind-reserved-bit-{bit}", MAIN, "§4.1", "A bit the table does not name is not an addend.",
             [through, bound(1 << bit)], values=imported)
    case("bind-weak", MAIN, "§4.1", "The weak flag of an import changes nothing.",
         [through, put(entry, u32(base.word(entry) | 1 << 8))], values=imported)
    case("bind-index-before-addend", MAIN, "§4.1", "A bad ordinal and an addend.",
         [through, slot("slot.string", value("slot.string") & ~0xFFFFFF | count | 1 << 24)],
         values=probe_refused("importIndex"))
    case("bind-name-before-addend", MAIN, "§4.1", "A bad name and an addend.",
         [through, bound(1 << 24), name_offset(0)], values=probe_refused("importName"))
    outer = imports + 4 * (value("slot.outer") & 0xFFFFFF)
    outer_name = base.word(outer) >> 9
    case("bind-name-without-underscore", MAIN, "§4.1, §8.6", "A symbol without the leading underscore.",
         [put(outer, u32(1 | (outer_name + 1) << 9))], values=ALL_READ)

    # pointer format 2 with import format 2
    imports2 = old.word(old.command(0x80000034) + 8)
    imports2 += old.word(imports2 + 8)
    string2 = imports2 + 8 * (value("slot.string", old) & 0xFFFFFF)
    through2 = probe_slot("slot.string", old)
    addend2 = lambda slot_addend, table: [
        through2, slot("slot.string", value("slot.string", old) | slot_addend << 24, old), put(string2 + 4, le("i", table))]
    for name, why, edits, expected in (
        ("addends-cancel", "A slot addend of 8 and a table addend of -8.", addend2(8, -8), imported),
        ("slot-addend", "A slot addend alone.", addend2(8, 0), probe_refused("boundAddend")),
        ("table-addend", "A table addend alone.", addend2(0, -8), probe_refused("boundAddend")),
        ("addends-same-sign", "The addends are added.", addend2(8, 8), probe_refused("boundAddend")),
    ):
        case(f"format-2-{name}", P64, "§4.1", why, edits, values=expected)
    size2 = value("slot.size", old)
    for bit in (36, 43):
        case(f"format-2-tag-bit-{bit}", P64, "§4.1", "A rebase with a tag bit.",
             [slot("slot.size", size2 | 1 << bit, old)], values=size_refused("taggedPointer"))
    case("format-2-offset-as-target", P64, "§4.1", "In format 2 the target is an address, not an offset.",
         [slot("slot.size", size2 - BASE, old)], values=size_refused("unmappedAddress"))
    record2 = old.command(0x80000034)
    record2 = old.word(record2 + 8) + old.word(old.word(record2 + 8) + 4)
    record2 += old.word(record2 + 8)
    case("format-6-reads-address-as-offset", P64, "§4.1",
         "The same slots read as format 6 give targets that are not mapped.", [put(record2 + 6, u16(6))],
         values=types_values(5, 3, {"unmappedAddress": 2})
         + [["/types/1/name", "Host.Outer.Inner"], ["/image/pointers/formats", [6]]])

    # pointer format 12 with import format 3
    data3 = arm.word(arm.command(0x80000034) + 8)
    imports3 = data3 + arm.word(data3 + 8)
    string3 = imports3 + 16 * (value("slot.string", arm) & 0xFFFFFF)
    through3 = probe_slot("slot.string", arm)
    bind3 = value("slot.string", arm)
    addend3 = lambda slot_addend, table, high=0: [
        through3, slot("slot.string", bind3 | (slot_addend & 0x7FFFF) << 32 | high, arm), put(string3 + 8, u64(table))]
    auth = 1 << 63
    for name, why, edits, expected in (
        ("addends-cancel", "A slot addend of 8 and a table addend of -8.", addend3(8, -8), imported),
        ("negative-slot-addend", "The slot addend is signed.", addend3(-1, 1), imported),
        ("addends-cancel-at-2-64", "The sum is taken modulo 2^64.", addend3(8, 0xFFFFFFFFFFFFFFF8), imported),
        ("slot-addend", "A slot addend alone.", addend3(1, 0), probe_refused("boundAddend")),
        ("table-addend", "A table addend of 2^32.", addend3(0, 1 << 32), probe_refused("boundAddend")),
        ("auth-bind", "An authenticated bind has no slot addend in those bits.",
         addend3(0x7FFFF, 0, auth), imported),
        ("auth-bind-table-addend", "An authenticated bind still adds the table's addend.",
         addend3(0, 8, auth), probe_refused("boundAddend")),
    ):
        case(f"format-12-{name}", E, "§4.1", why, edits, values=expected)
    size3 = value("slot.size", arm)
    follow = size3 & 0x7FF << 51
    offset = arm.va("size") - BASE
    for bit in (43, 50):
        case(f"format-12-tag-bit-{bit}", E, "§4.1", "A rebase that is not authenticated, with a tag bit.",
             [slot("slot.size", size3 | 1 << bit, arm)], values=size_refused("taggedPointer"))
    for bit in (32, 42):
        case(f"format-12-target-bit-{bit}", E, "§4.1", "The target of a plain rebase is 43 bits.",
             [slot("slot.size", size3 | 1 << bit, arm)], values=size_refused("unmappedAddress"))
    for name, bits in (("diversity", 0xFFFF << 32), ("address-diversity", 1 << 48), ("key", 3 << 49)):
        case(f"format-12-auth-rebase-{name}", E, "§4.1", "An authenticated rebase has a 32-bit target and no tags.",
             [slot("slot.size", auth | follow | bits | offset, arm)], values=ALL_READ)
    case("format-12-auth-target-unmapped", E, "§4.1", "Bit 31 of an authenticated target.",
         [slot("slot.size", auth | follow | 1 << 31 | offset, arm)], values=size_refused("unmappedAddress"))


# ------------------------------------------------------------ section 5: text

def text_cases(base: Base) -> None:
    def named(target: int | str) -> list:
        return [base.rel("record.probe", "kid.hall"), base.rel("kid.hall", target, plus=8)]

    for key, why in (("byte-ff", "0xff is not UTF-8."), ("overlong", "An overlong zero."),
                     ("surrogate", "An encoded surrogate."), ("cut", "A sequence cut by the zero byte."),
                     ("continuation", "A lone continuation byte."), ("beyond", "Above U+10FFFF.")):
        case(f"name-{key}", MAIN, "§5", why, named(f"str.{key}"), values=probe_refused("invalidText"))
    for key, value in (("control", "a\x01\x1b\"\\\n"), ("astral", "\U0010ffff\u00e9"), ("raw", "`a\u00a0b`")):
        case(f"name-{key}-characters", MAIN, "§5, §6.1", "Valid UTF-8 is kept as stored.", named(f"str.{key}"),
             values=probe_read("Demo.Hall." + value))
    case("name-empty", MAIN, "§6 step 5", "A context's own name may not be empty.", named("str.empty"),
         values=probe_refused("emptyName"))
    case("name-null", MAIN, "§4, §6", "A null name pointer.",
         [base.rel("record.probe", "kid.hall"), put(base.at("kid.hall") + 8, u32(0))],
         values=probe_refused("nullReference"))
    case("name-unmapped", MAIN, "§5", "A name past the last segment.", named(BASE + 0x100000),
         values=probe_refused("unmappedAddress"))
    end = BASE + TEXT_END
    case("name-ends-at-mapped-end", MAIN, "§5", "The zero byte is the last byte of the segment.",
         named(end - 3) + [put(TEXT_END - 3, b"ab\0")], values=probe_read("Demo.Hall.ab"))
    case("name-unterminated-in-segment", MAIN, "§5", "The zero byte would be in the next segment.",
         named(end - 2) + [put(TEXT_END - 2, b"ab")], values=probe_refused("invalidText"))

    x = base.at("fields.point") + 16 + 4

    def field(target: int | str) -> list:
        return [base.rel(x, target)]

    def typed(expected: dict, read: bool) -> list:
        counts = {"total": 6, "read": 6} if read else {"total": 6, "read": 5, "declined": {expected["declined"]: 1}}
        return [["/types/0/fields/0/type", expected], ["/types/0/fields/0/name", "x"],
                ["/types/0/fields/1/type", int_type()], ["/types/0/fieldMetadata", "read"],
                ["/typeReferences", counts]] + types_values(5, 5)

    def fails(mangled: str | None, reason: str, references: list | None = None) -> list:
        expected: dict = {"declined": reason}
        if mangled is not None:
            expected["mangled"] = mangled
        if references is not None:
            expected["references"] = references
        return typed(expected, False)

    case("mangled-null", MAIN, "§5, §7.5", "A null type of a struct's field.", [put(x, u32(0))],
         values=fails(None, "nullReference"))
    case("mangled-unmapped", MAIN, "§5", "A mangled name past the last segment.", field(BASE + 0x100000),
         values=fails(None, "unmappedAddress"))
    case("mangled-padding", MAIN, "§5", "0xff is dropped.", field("m.padded"), values=typed(int_type(), True))
    case("mangled-prefix-kept", MAIN, "§5", "A leading $s stays in the spelling.", field("m.prefixed"),
         values=typed(int_type("$sSi"), True))
    case("mangled-control-17", MAIN, "§5, §8.2", "0x17 is the last reference with four bytes.",
         field("m.control-17"),
         values=fails("_____", "reference:symbolicReference:23", [{"declined": "symbolicReference:23"}]))
    for key, reason in (("control-18", "absoluteSymbolicReference"), ("control-1f", "absoluteSymbolicReference"),
                        ("space", "invalidMangledByte"), ("del", "invalidMangledByte"),
                        ("high-80", "invalidMangledByte"), ("high-fe", "invalidMangledByte"),
                        ("invalid-first", "invalidMangledByte"), ("absolute-first", "absoluteSymbolicReference")):
        case(f"mangled-{key}", MAIN, "§5", "The first byte that fails the scan gives the reason.", field(f"m.{key}"),
             values=fails(None, reason))
    for key, character in (("bang", "!"), ("tilde", "~")):
        case(f"mangled-{key}", MAIN, "§5, §8.3", "The first and last printable bytes are characters.",
             field(f"m.{key}"), values=fails(character, f"unsupportedOperator:{character}"))
    case("mangled-null-word", MAIN, "§8.2", "Zero bytes inside a reference do not end the name.",
         field("m.null-word"),
         values=fails("_____", "reference:nullReference", [{"declined": "nullReference"}]))
    edge = BASE + DATA_END
    case("mangled-unterminated", MAIN, "§5", "The name runs into __LINKEDIT.",
         field(edge - 2) + [put(DATA_END - 2, b"Si")], values=fails(None, "unmappedAddress"))
    case("mangled-ends-at-mapped-end", MAIN, "§5", "The zero byte is the last mapped byte.",
         field(edge - 3) + [put(DATA_END - 3, b"Si\0")], values=typed(int_type(), True))
    case("mangled-reference-cut", MAIN, "§5", "The four bytes of a reference cross the mapped end.",
         field(edge - 3) + [put(DATA_END - 3, b"\x01\x10\x10")], values=fails(None, "unmappedAddress"))
    case("mangled-across-segments", MAIN, "§5",
         "A name may go on in the next segment. Its end overwrites the slot there, which then names no descriptor.",
         field(BASE + TEXT_END - 1) + [put(TEXT_END - 1, b"Si\0")],
         values=[["/types/0/fields/0/type", int_type()]] + types_values(5, 4, {"misalignedAddress": 1}))
    case("mangled-reference-across-segments", MAIN, "§5", "The four bytes of a reference lie in one segment.",
         field(BASE + TEXT_END - 3) + [put(TEXT_END - 3, b"\x01\x10\x10")], values=fails(None, "unmappedAddress"))
    case("mangled-invalid-before-end", MAIN, "§5", "The first failure from the left wins.",
         field(edge - 2) + [put(DATA_END - 2, b"\x7fi")], values=fails(None, "invalidMangledByte"))


# ------------------------------------------------------------ section 6: contexts

def context_cases(base: Base) -> None:
    def probe(label: str) -> list:
        return [base.rel("record.probe", label)]

    def flags(label: str, value: int) -> list:
        return put(base.at(label), u32(value))

    def parent(label: str, target: str, add: int = 0) -> list:
        return base.rel(label, target, add=add, plus=4)

    def check(name: str, rule: str, why: str, label: str, edits, expected: list) -> None:
        case(name, MAIN, rule, why, probe(label) + list(edits), values=expected)

    for key, name, module_name, private in (
        ("hall", "Demo.Hall.Kid", "Demo", None), ("module", "Other.Kid", "Other", None),
        ("anonymous", "Demo.Kid", "Demo", True), ("protocol", "Demo.Q.Kid", "Demo", None),
        ("opaque", "<<opaque return type in Demo>>.Kid", "Demo", None), ("class", "Demo.Klass.Kid", "Demo", None),
        ("enum", "Demo.Choice.Kid", "Demo", None), ("extension", "(extension in Demo):Swift.Int.Kid", "Demo", None),
    ):
        check(f"parent-{key}", "§6", "A type in a parent of this kind.", f"kid.{key}", [],
              probe_read(name, module_name, private))

    for number in (5, 15, 19, 31):
        check(f"context-kind-{number}", "§6 step 2", "A kind that is not in the table.", "kid.hall",
              [flags("hall", number)], probe_refused(f"contextKind:{number}"))
    for bit in range(8, 16):
        check(f"context-flag-bit-{bit}", "§6 step 3", "Bits 8 to 15 are zero.", "kid.hall",
              [flags("hall", 0x51 | 1 << bit)], probe_refused("contextFlags"))
    for bit in (5, 6, 7):
        check(f"context-flag-bit-{bit}-struct", "§6", "These bits are allowed on a struct parent.", "kid.hall",
              [flags("hall", 0x11 | 1 << bit)], probe_read("Demo.Hall.Kid"))
    check("context-kind-bits-parent", "§6", "Kind-specific bits of a parent are not interpreted.", "kid.hall",
          [flags("hall", 0xFFFB0051)], probe_read("Demo.Hall.Kid"))
    for label, kid, base_flags, name, module_name in (("other", "kid.module", 0, "Other.Kid", "Other"),
                                                      ("q", "kid.protocol", 0x10043, "Demo.Q.Kid", "Demo")):
        title = "module" if label == "other" else "protocol"
        for bit in (5, 7):
            check(f"{title}-flag-bit-{bit}", "§6 step 3", "A module or protocol has neither bit 5 nor bit 7.", kid,
                  [flags(label, base_flags | 1 << bit)], probe_refused("contextFlags"))
        check(f"{title}-flag-bit-6", "§6", "Bit 6 is not interpreted.", kid, [flags(label, base_flags ^ 0x40)],
              probe_read(name, module_name))

    # Fixed parts against the end of the mapped bytes. The context is written at the end of __TEXT.
    for title, value, total, words, name in (
        ("module", 0x40, 12, ("null", "name"), "Tail.Kid"),
        ("extension", 0x41, 12, ("demo", "extended"), "(extension in Demo):Swift.Int.Kid"),
        ("anonymous", 0x42, 8, ("demo",), "Demo.Kid"),
        ("protocol", 0x10043, 24, ("demo", "name", 0, 0, 0), "Demo.Tail.Kid"),
        ("opaque", 0x44, 8, ("demo",), "<<opaque return type in Demo>>.Kid"),
        ("class", 0x50, 44, ("demo", "name", 0, 0, 0, 0, 0, 0, 0, 0), "Demo.Tail.Kid"),
        ("struct", 0x51, 28, ("demo", "name", 0, 0, 0, 0), "Demo.Tail.Kid"),
        ("enum", 0x52, 28, ("demo", "name", 0, 0, 0, 0), "Demo.Tail.Kid"),
    ):
        for short in (0, 4):
            start = TEXT_END - total + short
            where = BASE + start
            written = bytearray(u32(value))
            for index, word in enumerate(words):
                home = where + 4 + 4 * index
                goal = {"demo": base.va("demo"), "name": BASE + 0x3000, "extended": base.va("m.Si")}.get(word)
                written += le("i", goal - home) if goal is not None else u32(0)
            edits = [put(start, bytes(written[:TEXT_END - start])), put(0x3000, b"Tail\0"),
                     parent("kid.hall", where)]
            if short:
                check(f"fixed-part-{title}-short", "§6 steps 1 and 4",
                      "The fixed part ends four bytes past the segment.", "kid.hall", edits,
                      probe_refused("unmappedAddress"))
            else:
                private = True if title == "anonymous" else None
                check(f"fixed-part-{title}-fits", "§6 step 4", "The fixed part ends with the segment.", "kid.hall",
                      edits, probe_read(name, "Tail" if title == "module" else "Demo", private))

    # order of the checks
    check("order-alignment-before-kind", "§6 steps 1 and 2", "A misaligned context of an unknown kind.",
          "kid.hall", [parent("kid.hall", "hall", 2), put(base.at("hall") + 2, u32(19))],
          probe_refused("misalignedAddress"))
    check("order-kind-before-flags", "§6 steps 2 and 3", "An unknown kind with a bit of 8 to 15.", "kid.hall",
          [flags("hall", 0x113)], probe_refused("contextKind:19"))
    check("order-flags-before-fixed-part", "§6 steps 3 and 4", "A generic module whose name word is not mapped.",
          "kid.hall", [put(TEXT_END - 8, u32(0x80) + u32(0)), parent("kid.hall", BASE + TEXT_END - 8)],
          probe_refused("contextFlags"))
    check("order-fixed-part-before-name", "§6 steps 4 and 5", "A struct with an empty name and no room.",
          "kid.hall", [put(TEXT_END - 12, u32(0x51) + u32(0) + le("i", 0x3000 - (TEXT_END - 4))),
                       parent("kid.hall", BASE + TEXT_END - 12)], probe_refused("unmappedAddress"))
    check("order-name-before-parent", "§6 steps 5 and 7", "An empty name and no parent.", "kid.hall",
          [base.rel("hall", "str.empty", plus=8), put(base.at("hall") + 4, u32(0))], probe_refused("emptyName"))
    for label, kid in (("other", "kid.module"), ("q", "kid.protocol")):
        title = "module" if label == "other" else "protocol"
        check(f"{title}-name-empty", "§6 step 5", "A parent's own name may not be empty.", kid,
              [base.rel(label, "str.empty", plus=8)], probe_refused("emptyName"))
    check("order-inner-context-first", "§6", "The inner context fails before its parent is looked at.",
          "kid.hall", [base.rel("kid.hall", "str.empty", plus=8), flags("hall", 19)], probe_refused("emptyName"))
    check("order-flags-before-extended-type", "§6 steps 3 and 6", "A bad bit and an extended type that fails.",
          "kid.extension", [flags("ext", 0x141), base.rel("ext", "m.tuple", plus=8)], probe_refused("contextFlags"))
    check("order-extended-type-before-parent", "§6 steps 6 and 7", "A bad extended type and no parent.",
          "kid.extension", [base.rel("ext", "m.tuple", plus=8), put(base.at("ext") + 4, u32(0))],
          probe_refused("extendedType"))
    check("order-extended-type-before-parent-kind", "§6 steps 6 and 8", "A bad extended type in a struct.",
          "kid.extension", [base.rel("ext", "m.tuple", plus=8), parent("ext", "hall")],
          probe_refused("extendedType"))

    check("parent-missing", "§6 step 7", "Only a module has no parent.", "kid.hall",
          [put(base.at("hall") + 4, u32(0))], probe_refused("contextChain"))
    check("record-without-parent", "§6 step 7", "The type itself without a parent.", "kid.hall",
          [put(base.at("kid.hall") + 4, u32(0))], probe_refused("contextChain"))
    check("module-with-parent", "§6 step 7", "A module has none.", "kid.module", [parent("other", "demo")],
          probe_refused("contextChain"))
    check("parent-pointer-unmapped", "§6 step 7", "The parent's own reason is kept.", "kid.hall",
          [parent("hall", BASE + 0x100000)], probe_refused("unmappedAddress"))
    check("parent-pointer-slot-fails", "§6 step 7", "A parent slot gives the slot's reason.", "kid.hall",
          [parent("kid.hall", "slot.none", 1)], probe_refused("slotNotAFixup"))
    check("extension-parent-missing", "§6 step 7", "An extension has a parent.", "kid.extension",
          [put(base.at("ext") + 4, u32(0))], probe_refused("contextChain"))
    check("extension-parent-struct", "§6 step 8", "An extension is declared in a module.", "kid.extension",
          [parent("ext", "hall")], probe_refused("contextChain"))
    check("extension-parent-anonymous", "§6 step 8", "An extension is declared in a module.", "kid.extension",
          [parent("ext", "anon")], probe_refused("contextChain"))
    for key, target in (("unmapped", BASE + 0x100000), ("misaligned", BASE + 0x1002)):
        check(f"extension-parent-{key}", "§6 step 8", "A parent that cannot be read is not a module.",
              "kid.extension", [parent("ext", target)], probe_refused("contextChain"))
    check("extension-parent-module-symbol", "§6 step 8", "An imported module may declare an extension.",
          "kid.extension", [parent("ext", "slot.sym.module", 1)],
          probe_read("(extension in Other):Swift.Int.Kid", "Other"))
    check("extension-parent-type-symbol", "§6 step 8", "An imported type may not.", "kid.extension",
          [parent("ext", "slot.sym.mn-standard", 1)], probe_refused("contextChain"))
    check("extension-parent-local-slot", "§6 step 8", "A local module through a slot.", "kid.extension",
          [parent("ext", "slot.demo", 1)], probe_read("(extension in Demo):Swift.Int.Kid"))

    # length of the walk
    case("walk-64-contexts", MAIN, "§6", "A type, 62 anonymous contexts and the module.", probe("walk64"),
         values=probe_read("Demo.Deep", "Demo", True))
    case("walk-65-contexts", MAIN, "§6", "One context more.", probe("walk65"), values=probe_refused("contextChain"))
    case("walk-65-before-kind", MAIN, "§6", "The 65th context is past the limit before its kind matters.",
         probe("walk65") + [flags("demo", 19)],
         values=types_values(5, 1, {"contextKind:19": 3, "contextChain": 1}))
    case("walk-64-with-symbol", MAIN, "§6", "64 contexts and then an imported parent, which is not one.",
         probe("walk64.symbol"), values=probe_read("Host.Outer.Deep", "Host", True))
    spare = [put(base.sections["__TEXT", "__swift5_types"] + 40, u64(24))]
    for name, first, second in (("walk-64-then-65", "walk64", "walk65"), ("walk-65-then-64", "walk65", "walk64")):
        case(name, MAIN, "§6", "The limit holds whatever was walked before.",
             spare + [base.rel("record.probe", first), base.rel("record.spare", second)],
             values=types_values(6, 5, {"contextChain": 1}) + [["/types/5/name", "Demo.Deep"], ["/types/6", None]])
    for name, label in (("walk-loop-self", "kid.self"), ("walk-loop-two", "kid.loop")):
        case(name, MAIN, "§6", "A loop of parents ends at the limit.", probe(label),
             values=probe_refused("contextChain"))

    # imported parents
    for key, _, name, module_name, private in SYMBOLS:
        case(f"symbol-parent-{key}", MAIN, "§6, §8.6", "A type whose parent is an imported symbol.",
             probe(f"kid.sym.{key}"), values=probe_read(name, module_name, private))
    for key, _ in BAD_SYMBOLS:
        case(f"symbol-parent-{key}", MAIN, "§8.6", "A symbol that is not a context.", probe(f"kid.sym.{key}"),
             values=probe_refused("importedSymbolKind"))

    # section 6.1
    def tags(name: str, why: str, block: str, expected: list, label: str = "imp", edits=()) -> None:
        case(f"import-name-{name}", MAIN, "§6.1", why,
             probe(label) + [base.rel(label, f"tags.{block}", plus=8)] + list(edits), values=expected)

    def imported(name: str) -> list:
        return probe_read(name) + [["/types/5/traits", ["importInfo"]]]

    for block, name, why in (
        ("none", "First", "No tagged string."), ("n", "Renamed", "Tag N is the type's name."),
        ("n-twice", "later", "The last tag N counts."), ("r", "related decl 'Error' for First", "Tag R."),
        ("r-n", "related decl 'Error' for Renamed", "R before N."),
        ("n-r", "related decl 'Error' for Renamed", "N before R."),
        ("r-twice", "related decl 'later' for First", "The last tag R counts."),
        ("other", "First", "Other tags are ignored."),
        ("key", "NSAttributedStringKey", "The example of the contract."),
        ("16", "Last", "Sixteen tagged strings."),
        ("raw", "`a\u00a0b`", "A raw identifier is kept."),
    ):
        tags(block, why, block, imported("Demo." + name))
    tags("17", "Seventeen tagged strings.", "17", probe_refused("invalidText"))
    tags("17th-is-n", "The seventeenth is refused even when it is the name.", "17-n", probe_refused("invalidText"))
    tags("n-empty", "Tag N with no value leaves no name.", "n-empty", probe_refused("emptyName"))
    tags("first-empty-n", "An empty first string is no name, whatever follows it.", "first-empty-n",
         probe_refused("emptyName"))
    tags("bad-utf8", "An ignored tag must still be text.", "bad-utf8", probe_refused("invalidText"))
    tags("bit-clear", "Without the flag the strings after the name are not read.", "n",
         probe_read("Demo.First") + [["/types/5/traits", None]], edits=[put(base.at("imp"), u32(0x51))])
    tags("bit-clear-17", "Without the flag nothing is counted.", "17", probe_read("Demo.First"),
         edits=[put(base.at("imp"), u32(0x51))])
    tags("class", "A class has imported names too.", "n", imported("Demo.Renamed"), "imp.class")
    tags("enum", "An enum has imported names too.", "n", imported("Demo.Renamed"), "imp.enum")
    case("import-name-parent", MAIN, "§6.1", "The imported name is used in a full name.",
         probe("kid.imp") + [base.rel("imp", "tags.n", plus=8)], values=probe_read("Demo.Renamed.Kid"))
    case("import-name-module-bit", MAIN, "§6.1", "The bit means nothing on a module.",
         probe("kid.module") + [put(base.at("other"), u32(IMPORT_INFO))], values=probe_read("Other.Kid", "Other"))
    start = DATA_END - 8
    tail = [base.rel("imp", BASE + start, plus=8)]
    case("import-name-ends-at-segment", MAIN, "§6.1", "The empty string is the last mapped byte.",
         probe("imp") + tail + [put(start, b"ab\0Ncd\0\0")], values=imported("Demo.cd"))
    case("import-name-no-empty-string", MAIN, "§5, §6.1", "The list runs past the mapped bytes.",
         probe("imp") + tail + [put(start, b"abc\0Ncd\0")], values=probe_refused("unmappedAddress"))
    case("import-name-tag-unterminated", MAIN, "§5, §6.1", "A tagged string without its zero byte.",
         probe("imp") + tail + [put(start, b"abc\0Ncde")], values=probe_refused("invalidText"))


# ------------------------------------------------------------ section 6.2: extensions

def extension_cases(base: Base) -> None:
    def extends(name: str, why: str, mangled: str | None, expected: list, edits=(), rule: str = "§6.2") -> None:
        change = [] if mangled is None else [base.rel("ext", mangled, plus=8)]
        case(f"extension-{name}", MAIN, rule, why,
             [base.rel("record.probe", "kid.extension")] + change + list(edits), values=expected)

    def named(extended: str) -> list:
        return probe_read(f"(extension in Demo):{extended}.Kid")

    refused = probe_refused("extendedType")
    for key, value, why in (
        ("point", "Demo.Point", "A local nominal type."), ("point-args", "Demo.Point", "Without its arguments."),
        ("array", "Swift.Array", "A standard type without its arguments."), ("optional", "Swift.Optional", "xSg."),
        ("foundation", "Foundation.Data", "A name and a context."), ("string-slot", "Swift.String", "An imported type."),
        ("object", "__C.NSObject", "An Objective-C class."), ("SS", "Swift.String", "A standard type."),
    ):
        extends(f"of-{key}", why, f"m.{key}", named(value))
    for key, why in (
        ("tuple", "A tuple has no name."), ("metatype", "A metatype has no name."),
        ("other-parameter", "Only x stands for a protocol."), ("protocol", "A protocol is not a nominal type."),
        ("bang", "An extended type with an unsupported operator."), ("absolute", "A scan that fails."),
        ("function", "An accessor reference."), ("null-word", "A null reference."),
        ("x", "x without a generic context."),
    ):
        extends(f"of-{key}", why, f"m.{key}", refused)
    extends("of-null", "A null extended type.", None, refused, [put(base.at("ext") + 8, u32(0))])
    extends("of-unmapped", "An extended type that is not mapped.", None, refused,
            [base.rel("ext", BASE + 0x100000, plus=8)])

    generic = lambda name, why, expected, edits=(), label="kid.generic": case(
        f"extension-protocol-{name}", MAIN, "§6.2", why, [base.rel("record.probe", label)] + list(edits),
        values=expected)
    of_p = probe_read("(extension in Demo):Demo.P.Kid")
    header = base.at("gext") + 12
    first, second = base.at("gext.first"), base.at("gext.second")
    generic("one-requirement", "The protocol of the only conformance requirement on x.", of_p)
    generic("through-slot", "A protocol through a slot.", probe_read("(extension in Demo):Swift.Hashable.Kid"),
            label="kid.hashable")
    generic("two-conformances", "Two conformance requirements on x.", refused,
            [put(second, u32(0x80)), base.rel(second + 8, "p")])
    generic("other-subject", "The requirement is on another parameter.", refused,
            [base.rel(first + 4, "m.q_")])
    generic("second-on-other-subject", "A second conformance on another subject does not count.", of_p,
            [put(second, u32(0x80)), base.rel(second + 4, "m.q_"), base.rel(second + 8, "q")])
    generic("same-type-only", "A same-type requirement is not a conformance.", refused,
            [put(first, u32(1)), base.rel(first + 8, "m.Si")])
    generic("no-requirements", "No requirement at all.", refused, [put(header + 2, u16(0))])
    generic("objc", "An Objective-C protocol reference gives no name.", refused,
            [put(first + 8, le("i", base.va("p") - base.address_of(first + 8) + 2))])
    generic("generic-flags", "A declined generic context.", refused, [put(header + 6, u16(8))])
    generic("parameter-byte", "A declined generic context.", refused, [put(header + 8, b"\xc0")])
    generic("requirement-flags", "Its only conformance requirement is declined.", refused, [put(first, u32(0x40080))])
    generic("other-requirement-declined", "A declined requirement elsewhere leaves the protocol.", of_p,
            [put(second, u32(0x4001F))])
    generic("nested-in-extension", "A protocol that is itself in an extension.",
            probe_read("(extension in Demo):(extension in Demo):Swift.Int.Nested.Kid"), label="kid.nested")
    generic("contains-protocol", "The protocol is inside the extension that requires it.", refused,
            label="kid.selfproto")
    case("extension-contains-extended-type", MAIN, "§6.2", "The extended type is inside its own extension.",
         [base.rel("record.probe", "kid.selftype")], values=refused)
    case("extension-nominal-with-bad-generic-context", MAIN, "§6.2",
         "An extension of Int whose generic context is declined.",
         [base.rel("record.probe", "kid.generic"), base.rel("gext", "m.Si", plus=8), put(header + 6, u16(8))],
         values=refused)
    case("extension-nominal-with-generic-context", MAIN, "§6.2",
         "The same extension with a readable generic context.",
         [base.rel("record.probe", "kid.generic"), base.rel("gext", "m.Si", plus=8)],
         values=probe_read("(extension in Demo):Swift.Int.Kid"))

    # levels
    ext = "(extension in Demo):"
    four = ext * 4 + "Demo.S5.S4.S3.S2.S1"
    case("extension-levels-0-to-3", MAIN, "§6.2", "Extensions met at levels 0 to 3.",
         [base.rel("record.probe", "s1")], values=probe_read(four))
    case("extension-level-4", MAIN, "§6.2", "A fifth extension, met at level 4, declines the chain above it.",
         [base.rel("record.probe", "s0")], values=refused)
    for key, value in (("Si", "Swift.Int"), ("optional", "Swift.Optional"), ("point", "Demo.Point")):
        change = [base.rel("e4", f"m.{key}", plus=8)]
        case(f"extension-level-3-of-{key.lower()}", MAIN, "§6.2", "The fourth extension extends another type.",
             [base.rel("record.probe", "s1")] + change, values=probe_read(ext * 4 + value + ".S4.S3.S2.S1"))
        case(f"extension-level-4-of-{key.lower()}", MAIN, "§6.2",
             "An extension met at level 4 is refused even when its type needs no further walk.",
             [base.rel("record.probe", "s0")] + change, values=refused)
    change = [base.rel("s4", "gext", plus=4)]
    case("extension-level-3-of-x", MAIN, "§6.2", "The fourth extension is an extension of a protocol.",
         [base.rel("record.probe", "s1")] + change, values=probe_read(ext * 4 + "Demo.P.S4.S3.S2.S1"))
    case("extension-level-4-of-x", MAIN, "§6.2", "An extension of a protocol met at level 4.",
         [base.rel("record.probe", "s0")] + change, values=refused)
    case("extension-level-independent-of-order", MAIN, "§6.2", "The limit holds after a shorter walk was made.",
         [put(base.sections["__TEXT", "__swift5_types"] + 40, u64(24)), base.rel("record.probe", "s1"),
          base.rel("record.spare", "s0")],
         values=types_values(6, 5, {"extendedType": 1}) + [["/types/5/name", four], ["/types/6", None]])
    case("extension-of-private-type", MAIN, "§6", "The extended type's walk is not the walk of the record.",
         [base.rel("record.probe", "kid.extension"), base.rel("ext", "m.s1", plus=8),
          base.rel("s1", "anon", plus=4)],
         values=probe_read("(extension in Demo):Demo.S1.Kid"))


# ------------------------------------------------------------ limits

def bare_cases(base: Base) -> None:
    probe = types_values(1, 1) + names("Demo.Probe")
    case("commands-16384", BARE, "§2 step 5", "The largest number of load commands.",
         values=base.image_values() + probe + [["/image/pointers", {"encoding": "none"}], ["/image/uuid", None],
                                               ["/image/platform", None], ["/uninterpretedSections", []]])
    case("commands-16385", BARE, "§2 step 5", "One load command more, well formed.",
         base.new_command(FILLER), refusal="malformedLoadCommands")

    header = base.sections["__TEXT", "__swift5_types"]
    segment = base.segments["__TEXT"]
    length = 0x800000
    grown = [put(segment + 32, u64(length)), put(segment + 48, u64(length)), put(base.at("record.probe"), u32(0))]
    most = 1_999_999
    case("items-2000000", BARE, "§3.1",
         "1,999,999 section records and the one entry of the sections list.",
         grown + [put(header + 40, u64(4 * most))], length=length,
         values=types_values(most, 0, {"nullReference": most}) + [["/types", []]])
    case("items-2000001", BARE, "§3.1", "One record more.", grown + [put(header + 40, u64(4 * most + 4))],
         length=length, refusal="documentLimit")

    # Addresses near 2^64: a second segment at address 0 takes the room of nine filler commands.
    top = END - 0x100000
    first = 32 + 232
    low = le("II16sQQQQiiII", 0x19, 72, b"__LOW", 0, 0x1000, 0x23000, 0x1000, 3, 3, 0, 0)
    content = bytearray(0x100)
    content[0x40:0x4C] = le("Iii", 0x51, 0x80 - 0x44, 0xA0 - 0x48)
    content[0x80:0x8C] = le("Iii", 0, 0, 0x90 - 0x88)
    content[0x90:0x92] = b"W\0"
    content[0xA0:0xA2] = b"X\0"
    moved = [put(segment + 24, u64(top)), put(segment + 48, u64(0x23000)), put(segment + 72 + 32, u64(top + 0x21000)),
             put(header + 32, u64(top + 0x22000)), put(16, u32(16376)), put(first, low), put(0x23000, bytes(content))]
    case("addresses-near-2-64", BARE, "§1, §2", "An image that ends just below 2^64 is read.",
         moved, values=probe + [["/image/imageBase", address(top)], ["/types/0/address", address(top + 0x21010)]])
    case("address-does-not-wrap", BARE, "§1",
         "A record that points past 2^64 is not mapped, although address 0x40 holds a descriptor.",
         moved + [put(0x22000, le("i", END + 0x40 - (top + 0x22000)))],
         values=types_values(1, 0, {"unmappedAddress": 1}) + [["/types", []]])
    case("second-segment-descriptor", BARE, "§2",
         "The second segment placed within reach of the record: its descriptor is well formed.",
         moved + [put(segment + 24, u64(BASE)), put(segment + 72 + 32, u64(BASE + 0x21000)),
                  put(header + 32, u64(BASE + 0x22000)), put(first + 24, u64(BASE + 0x100000)),
                  put(0x22000, le("i", 0x100040 - 0x22000))],
         values=types_values(1, 1) + names("W.X"))
    generic_end_cases(base)
    end_cases(base)


def generic_end_cases(base: Base) -> None:
    """A generic context at the end of the segment, after which nothing is mapped."""
    size, record = 0x24000, base.at("record.probe")
    demo, name, text = base.at("demo"), 0x21060, 0x21068  # free bytes of __const

    def generic(label: str, why: str, tail: list, flags: int, declined: str | None = None) -> None:
        """A struct whose generic context, without parameters, ends the segment with the words of `tail`."""
        start = size - 44 - 4 * len(tail)
        words = le("IiiiiII", 0xD1, demo - start - 4, name - start - 8, 0, 0, 0, 0) + bytes(8) + le("HHHH", 0, 0, 0, flags)
        case(f"generic-{label}", BARE, "§7.1", why,
             [put(record, le("i", start - record)), put(name, b"A\0"), put(start, words + b"".join(map(u32, tail)))],
             values=types_values(1, 1) + names("Demo.A") + [["/types/0/traits", ["generic"]], ["/types/0/generic", None],
                                                            ["/types/0/declined", declined and [declined]]])

    lost = "generic:unmappedAddress"
    generic("pack-count-unmapped", "The pack count must be mapped.", [], 1, lost)
    generic("pack-count-at-end", "The packs that it announces need not be.", [0xFFFF], 1)
    generic("value-count-unmapped", "The value count must be mapped.", [], 4, lost)
    generic("value-count-at-end", "The values that it announces need not be.", [0x7FFFFFFF], 4)
    generic("value-count-after-packs-unmapped", "The value count stands after the packs.", [0], 5, lost)
    generic("value-count-after-unmapped-packs", "The packs reach past the end, so the value count is not mapped.", [1], 5, lost)
    generic("set-after-packs-unmapped", "The set stands after the packs.", [0], 3, lost)

    for flag, part in ((1, "pack"), (4, "value")):
        for tail, why, reason in (([], "is not mapped, so the extended type is not known", "extendedType"),
                                  ([0], "is the last word: the extension has a full name and is no type", "contextKind:1")):
            start = size - 20 - 4 * len(tail)
            case(f"generic-extension-{part}-count-{'at-end' if tail else 'unmapped'}", BARE, "§6.2, §7.1",
                 f"The {part} count of an extension's context {why}.",
                 [put(record, le("i", start - record)), put(text, b"Si\0"),
                  put(start, le("Iii", 0x81, demo - start - 4, text - start - 8) + le("HHHH", 0, 0, 0, flag)
                      + b"".join(map(u32, tail)))],
                 values=types_values(1, 0, {reason: 1}) + [["/types", []]])


def end_cases(base: Base) -> None:
    """The segment ends exactly at 2^64. Its last byte, at 2^64 - 1, is never mapped (§1)."""
    size = 0x24000
    segment, header = base.segments["__TEXT"], base.sections["__TEXT", "__swift5_types"]
    record, probe, text = base.at("record.probe"), base.at("probe"), 0x21060  # free bytes of __const
    top = END - size
    moved = [put(segment + 24, u64(top)), put(segment + 72 + 32, u64(top + 0x21000)), put(header + 32, u64(top + record))]
    one = types_values(1, 1)

    def to(field: int, target: int, add: int = 0) -> list:
        """The self-relative word at one file offset, pointed to another."""
        return put(field, le("i", target + add - field))

    def lost(reason: str) -> list:
        return types_values(1, 0, {reason: 1}) + [["/types", []]]

    def word(name: str, rule: str, why: str, edits: list, values: list) -> None:
        case(f"end-{name}", BARE, rule, why, moved + edits, values=values)

    word("segment", "§1, §2", "The rest of the image is read.", [],
         one + names("Demo.Probe") + [["/image/imageBase", address(top)], ["/types/0/address", address(top + probe)]])
    word("record-section", "§2 step 6", "A record section may end 4 bytes before 2^64.",
         [put(header + 32, u64(END - 8)), to(size - 8, probe)], one + names("Demo.Probe"))
    case("end-record-section-at-2-64", BARE, "§2 step 6", "A record section that ends at 2^64.",
         moved + [put(header + 32, u64(END - 4)), to(size - 4, probe)], refusal="malformedSegment")
    word("empty-section", "§2 step 6, §3", "An empty section at the last byte ends at 2^64 - 1, so it is only misaligned.",
         [put(header + 32, u64(END - 1)), put(header + 40, u64(0))], lost("misalignedAddress"))

    # contexts: 12 bytes for an extension, then the 8 bytes of its generic context
    def context_at(offset: int, flags: int) -> list:
        return [to(record, offset), put(offset, le("I", flags)), to(offset + 4, base.at("demo")), put(text, b"Si\0")]

    for flags, kind in ((0x01, "extension"), (0x81, "generic-extension")):
        word(f"{kind}-at-2-64", "§1, §6 step 4", "The 12 bytes of an extension end at 2^64.",
             context_at(size - 12, flags), lost("unmappedAddress"))
    word("extension", "§6", "The same extension 4 bytes earlier has a full name and is no type.",
         context_at(size - 16, 0x01) + [to(size - 8, text)], lost("contextKind:1"))
    word("generic-context-past-2-64", "§1, §6.2", "The generic context would start 4 bytes before 2^64 and end past it.",
         context_at(size - 16, 0x81) + [to(size - 8, text)], lost("extendedType"))
    word("context-past-2-64", "§1, §6 step 1", "The first 8 bytes of a context would end past 2^64.",
         [to(record, size - 4)], lost("unmappedAddress"))

    # a type's name, accessor and superclass
    def named(offset: int) -> list:
        return [to(probe + 8, offset), put(offset, b"A\0")]

    word("name", "§5", "The zero byte of a C string is the last mapped byte.", named(size - 3), one + names("Demo.A"))
    word("name-zero-at-last-byte", "§1, §5", "The zero byte of a C string is not mapped.", named(size - 2),
         lost("invalidText"))
    word("accessor", "§7", "An accessor at the last mapped byte.", [to(probe + 12, size - 2)],
         one + [["/types/0/accessor", address(END - 2)], ["/types/0/declined", None]])
    word("accessor-at-last-byte", "§1, §7", "One byte further it is not mapped.", [to(probe + 12, size - 1)],
         one + [["/types/0/accessor", None], ["/types/0/declined", ["accessor:unmappedAddress"]]])

    def superclass(offset: int) -> list:
        return [put(probe, le("I", 0x50)), to(probe + 20, offset), put(offset, b"Si\0")]

    word("mangled-name", "§5", "The zero byte of a mangled name is the last mapped byte.", superclass(size - 4),
         one + [["/types/0/kind", "class"], ["/types/0/superclass", int_type()], ["/typeReferences", {"total": 1, "read": 1}]])
    unmapped = {"declined": "unmappedAddress"}
    word("mangled-name-zero-at-last-byte", "§1, §5", "The zero byte of a mangled name is not mapped.",
         superclass(size - 3), one + [["/types/0/superclass", unmapped],
                                      ["/typeReferences", {"total": 1, "read": 0, "declined": {"unmappedAddress": 1}}]])
    word("reference-past-2-64", "§1, §5", "Four bytes of a reference would end past 2^64.",
         [put(probe, le("I", 0x50)), to(probe + 20, size - 4), put(size - 4, b"\x01\x10\x10\x10")],
         one + [["/types/0/superclass", unmapped]])

    # pointer slots; this image has no chained fixups
    word("slot", "§1, §4.1", "The 8 bytes of a slot end 4 bytes before 2^64.", [to(record, size - 12, 1)],
         lost("noChainedFixups"))
    word("slot-at-2-64", "§1, §4.1", "The 8 bytes of a slot end at 2^64.", [to(record, size - 8, 1)],
         lost("unmappedAddress"))


def long_cases(base: Base) -> None:
    probe_struct = types_values(1, 1)
    types_header = base.sections["__TEXT", "__swift5_types"]
    fields_header = base.sections["__TEXT", "__swift5_fieldmd"]
    unattached = base.at("unattached")
    long = base.va("long")
    case("long-unchanged", LONG, "§3", "The base image of the long names is read whole.",
         values=base.image_values() + probe_struct + names("Demo.Probe")
         + section_values(1, "__swift5_fieldmd", 1, 1)
         + [["/unattachedFields", [{"address": address(base.va("unattached")), "kind": "enum", "type": int_type(),
                                    "fields": [{"name": "x"}]}]]])

    def probe(offset: int) -> list:
        return [base.rel("probe", long + offset, plus=8)]

    case("name-65536-bytes", LONG, "§5", "The longest C string.", probe(1),
         values=probe_struct + [["/types/0/name", "Demo." + "a" * 65536]])
    case("name-65537-bytes", LONG, "§5", "One byte more.", probe(0),
         values=types_values(1, 0, {"invalidText": 1}) + [["/types", []]])

    def type_name(target: int | str) -> list:
        return [base.rel("unattached", target)]

    def shown(expected: dict) -> list:
        return [["/unattachedFields/0/type", expected], ["/unattachedFields/0/fields", [{"name": "x"}]]]

    case("mangled-65536-bytes", LONG, "§5", "The longest mangled name is scanned; its grammar then fails.",
         type_name(long + 1), values=shown({"mangled": "a" * 65536, "declined": "malformedMangling"}))
    case("mangled-65537-bytes", LONG, "§5", "One byte more.", type_name(long),
         values=shown({"declined": "mangledNameLimit"}))
    padded = [put(base.at("long"), b"\xff\xff")]
    case("mangled-padding-counts", LONG, "§5", "Padding counts toward the limit although it is dropped.",
         type_name(long) + padded, values=shown({"declined": "mangledNameLimit"}))
    case("mangled-padding-at-limit", LONG, "§5", "65,536 bytes of which one is padding.",
         type_name(long + 1) + padded, values=shown({"mangled": "a" * 65535, "declined": "malformedMangling"}))

    # The byte with number 65,536 stands after as many bytes as a name may have.
    def limit(name: str, why: str, offset: int, data: bytes, expected: dict, start: int = 0) -> None:
        case(f"mangled-limit-{name}", LONG, "§5", why, type_name(long + start) + [put(base.at("long") + start + offset, data)],
             values=shown(expected))

    for key, byte, reason in (("control-18", 0x18, "absoluteSymbolicReference"), ("high-80", 0x80, "invalidMangledByte"),
                              ("padding", 0xFF, None)):
        limit(f"{key}-past", "After 65,536 bytes any byte but zero is past the limit.", 65536, bytes([byte]),
              {"declined": "mangledNameLimit"})
        if reason:
            limit(f"{key}-before", "One byte earlier it has its own reason.", 65535, bytes([byte]), {"declined": reason})
    limit("zero", "The zero byte may follow 65,536 bytes.", 65536, b"\0",
          {"mangled": "a" * 65536, "declined": "malformedMangling"})
    limit("reference-past", "A reference whose last byte would be byte 65,536.", 65532, b"\x01",
          {"declined": "mangledNameLimit"})
    word = base.va("long") + 1 + 65532  # of a reference that is the last five of 65,536 bytes
    limit("reference-before", "A reference may end the longest name.", 65531,
          b"\x01" + le("i", base.va("probe") - word),
          {"mangled": "a" * 65531 + "_____", "declined": "malformedMangling",
           "references": [{"form": "direct", "kind": "struct", "address": address(base.va("probe")), "name": "Demo.Probe"}]},
          start=1)

    nested = [base.rel("record.probe", "t4")]
    case("full-name-262144", LONG, "§5", "Demo and four names give exactly 262,144 bytes.", nested,
         values=probe_struct + [["/types/0/address", address(base.va("t4"))], ["/types/0/module", "Demo"],
                                ["/types/0/declined", None]])
    over = [base.rel("t4", long + 8, plus=8)]
    case("full-name-262145", LONG, "§5, §6", "One byte more.", nested + over,
         values=types_values(1, 0, {"textLimit": 1}) + [["/types", []]])
    reference = {"form": "direct", "kind": "struct", "address": address(base.va("t4")), "declined": "textLimit"}
    case("reference-name-262145", LONG, "§5, §8.2", "A reference to a context with too long a name.",
         type_name("m.t4") + over,
         values=shown({"mangled": "_____", "references": [reference], "declined": "reference:textLimit"}))

    # The records of the section behind the first 28 bytes are free: an extension context stands there.
    free = base.at("case.1")
    home = base.va("case.1")
    case("extension-of-long-name", LONG, "§6.2", "The extended type is 65,536 bytes that give no type.",
         [base.rel("record.probe", home), put(free, le("I", 0x41)), base.rel("case.1", "demo", plus=4),
          base.rel("case.1", long + 1, plus=8)],
         values=types_values(1, 0, {"extendedType": 1}) + [["/types", []]])

    # the symbol of a bind
    entry = base.command(0x80000034)
    entry = base.word(entry + 8) + base.word(base.word(entry + 8) + 8)
    through = [base.rel("record.probe", "slot.long", add=1)]
    case("symbol-65537-bytes", LONG, "§4.1", "A stored symbol of 65,537 bytes, the underscore included.", through,
         values=types_values(1, 0, {"importName": 1}))
    case("symbol-65536-bytes", LONG, "§4.1", "The same symbol without its underscore.",
         through + [put(entry, u32(base.word(entry) + (1 << 9)))],
         values=types_values(1, 0, {"importedTypeRecord": 1}))

    # 134,217,728 bytes of strings. Every string of the expected document, keys not included.
    total = 2048
    at = base.sections["__TEXT", "__swift5_fieldmd"]
    size = 16 + 12 * total
    many = [put(types_header + 40, u64(0)), put(fields_header + 40, u64(size)), put(unattached + 12, u32(total))]
    fixed = ["airs.swift-metadata", "swift-runtime-metadata-v1", "swift-metadata-pointer-v1",
             "arm64", "dylib", hashlib.sha256(base.data).hexdigest(), locate_uuid(base), "0x100000000",
             "27.0.0", "27.0.0", "chained",
             "__swift5_types", address(base.long(types_header + 32)),
             "__swift5_fieldmd", address(base.long(at + 32)),
             address(base.va("unattached")), "enum", "Si", "Swift.Int"]
    others = sum(len(value.encode()) for value in fixed) + 65536 * (total - 1)
    first = (1 << 27) - others  # the length of the first case name that reaches the limit exactly
    assert 0 < first < 65536
    case_name = base.at("case.0") + 8
    for name, length, expected in (("strings-134217728", first, None), ("strings-134217729", first + 1,
                                                                        "documentLimit")):
        edits = many + [base.rel(case_name, long + 65537 - length)]
        if expected:
            case(name, LONG, "§3.1", "One byte of strings more.", edits, refusal=expected)
        else:
            case(name, LONG, "§3.1", "Exactly 134,217,728 bytes of strings.", edits,
                 values=section_values(0, "__swift5_types", 0, 0) + section_values(1, "__swift5_fieldmd", 1, 1)
                 + [["/unattachedFields/0/fields/2047/declined", None], ["/unattachedFields/0/fields/2048", None],
                    ["/typeReferences", {"total": 1, "read": 1}]])


def main() -> None:
    bases = {
        MAIN: make_main(6, 1), E: make_main(12, 3, subtype=0x80000002), P64: make_main(2, 2),
        BARE: make_bare(), LONG: make_long(),
    }
    image_cases(bases[MAIN], bases[E], bases[P64])
    section_cases(bases[MAIN])
    pointer_cases(bases[MAIN], bases[E], bases[P64])
    text_cases(bases[MAIN])
    context_cases(bases[MAIN])
    extension_cases(bases[MAIN])
    bare_cases(bases[BARE])
    long_cases(bases[LONG])

    assert len({entry["name"] for entry in CASES}) == len(CASES), "a case name is used twice"
    for entry in CASES:
        size = entry.get("length", len(bases[entry["image"]].data))
        for offset, text in entry.get("edits", ()):
            assert 0 <= offset and offset + len(text) // 2 <= size, entry["name"]
    for name, base in bases.items():
        (HERE / "images" / f"{name}.macho").write_bytes(base.data)
    lines = [json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True) for entry in CASES]
    (HERE / "cases-image.json").write_text(
        '{"kind":"airs.swift-metadata-cases","schemaVersion":1,"cases":[\n' + ",\n".join(lines) + "\n]}\n",
        encoding="ascii")
    print(f"{len(CASES)} cases, {len(bases)} images")


if __name__ == "__main__":
    main()
