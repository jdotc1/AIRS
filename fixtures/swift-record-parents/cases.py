"""Hand-made images for what no compiled source of this folder shows. Needs no tool; nothing here is ever run.

Writes images/synthetic-contexts.macho and cases.json. Every expected row is written here, from the layout
of each record and the rules of the contract, and not taken from a reader."""
from __future__ import annotations

import importlib.util
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "swift-runtime-metadata"))
import cases_image as C  # noqa: E402  (the image helpers of the metadata cases)
import image_builder as B  # noqa: E402

PAGE = B.PAGE
STRUCT, GENERIC_STRUCT = 0x51, 0xD1
ANONYMOUS, ANONYMOUS_NAMED, ANONYMOUS_GENERIC = 0x02, 0x10002, 0x82


def build():
    image = B.Image()
    text = image.section("__TEXT", "__const", 4)
    types = image.section("__TEXT", "__swift5_types", 4)
    protocols = image.section("__TEXT", "__swift5_protos", 4)
    slots = image.section("__DATA_CONST", "__got")
    data = image.section("__DATA", "__const", 4)
    slots.label("slot.outer").bind("_$s5Other5OuterVMn")
    slots.label("slot.anonymous").bind("_$s5Other6HiddenV33_0123456789ABCDEF0123456789ABCDEFLLVMXX")

    def named(label):
        text.label(label + ".name").text(label.title())

    def context(label, flags, parent, indirect=0):
        text.align(4).label(label).u32(flags).rel(parent, indirect)

    def struct_(label, parent, indirect=0, parameters=None):
        context(label, STRUCT if parameters is None else GENERIC_STRUCT, parent, indirect)
        text.rel(label + ".name").rel(None).rel(None).u32(0, 0)
        if parameters is not None:
            text.u32(0, 0).u16(parameters, 0, parameters, 0).u8(*[0x80] * parameters).align(4)
        named(label)
        types.rel(label)

    context("demo", 0, None)
    text.rel("demo.name")
    text.label("demo.name").text("Demo")

    context("proto", 0x10003, "demo")
    text.rel("proto.name").u32(0, 0).rel(None)
    text.label("proto.name").text("P")
    protocols.rel("proto")

    # extension P: the extended type is `x`, and its one requirement is `x: P`.
    context("ext", 0x81, "demo")
    text.rel("x").u16(1, 1, 1, 0).u8(0x80).align(4)
    text.u32(0x80).rel("x").rel("proto")
    text.label("x").text("x")
    struct_("inside", "ext")

    struct_("outer", "demo", parameters=2)
    struct_("fewer", "outer", parameters=1)          # fewer parameters than the context around it
    struct_("below", "fewer", parameters=3)          # the count around it is not known
    struct_("foreign", "slot.outer", 1, parameters=1)

    # A generic anonymous context repeats the signature of what it stands for.
    context("function", ANONYMOUS_GENERIC, "demo")   # as around the types local to a generic function
    struct_("local", "function", parameters=1)
    struct_("pair", "function", parameters=2)
    struct_("deeper", "local", parameters=2)         # its parent's count is known
    context("scope", ANONYMOUS_GENERIC, "outer")
    struct_("level", "scope", parameters=2)          # no parameter of its own
    struct_("more", "scope", parameters=3)
    struct_("short", "scope", parameters=1)
    context("open", ANONYMOUS, "outer")              # not generic: the count is the type's own
    struct_("direct", "open", parameters=3)
    for label, name in (("symbolic", "symbolic.mangled"), ("public", "public.mangled"), ("gone", None)):
        context(label, ANONYMOUS_NAMED, "demo")
        if name:
            text.rel(name)
        else:
            text.u32(0x7000000)                      # a direct pointer to an address the image does not map
        struct_("in" + label, label)
    text.label("symbolic.mangled").mangled((1, "demo"))
    text.label("public.mangled").text("Si")
    struct_("lost", "slot.anonymous", 1)

    # A generic struct whose header would start where the last segment ends.
    data.raw(bytes(PAGE - 36)).label("far").u32(GENERIC_STRUCT).rel("demo").rel("far.name").rel(None).rel(None)
    data.u32(0, 0, 0, 0)
    named("far")
    types.rel("far")
    return image.build()


def expected(address):
    """The rows, each by the label of its context."""
    def row(label, kind, flags, parent="demo", **more):
        entry = {"address": address(label), "kind": kind, "flags": flags, **more}
        if parent is not None:
            entry["parent"] = address(parent)
        return entry

    def type_(label, parent="demo", flags=STRUCT, **more):
        return row(label, "struct", flags, parent, name=label.title(), **more)

    return [
        row("demo", "module", 0, None, name="Demo"),
        row("proto", "protocol", 0x10003, name="P"),
        row("ext", "extension", 0x81, parameters=1, extends="Demo.P", protocolExtension=True, requirements=1,
            constraints=["A: Demo.P"]),
        type_("inside", "ext"),
        type_("outer", flags=GENERIC_STRUCT, parameters=2),
        type_("fewer", "outer", GENERIC_STRUCT, parametersReason="genericParameter"),
        type_("below", "fewer", GENERIC_STRUCT, parametersReason="outerCount"),
        type_("foreign", None, GENERIC_STRUCT, parentSymbol="$s5Other5OuterVMn", parametersReason="outerCount"),
        type_("far", flags=GENERIC_STRUCT, parametersReason="unmappedAddress"),
        row("function", "anonymous", ANONYMOUS_GENERIC, discriminatorReason="noMangledName"),
        type_("local", "function", GENERIC_STRUCT, parametersReason="anonymousScope", scopeParameters=1),
        type_("pair", "function", GENERIC_STRUCT, parametersReason="anonymousScope", scopeParameters=2),
        type_("deeper", "local", GENERIC_STRUCT, parameters=1),
        row("scope", "anonymous", ANONYMOUS_GENERIC, "outer", discriminatorReason="noMangledName"),
        type_("level", "scope", GENERIC_STRUCT, parameters=0),
        type_("more", "scope", GENERIC_STRUCT, parametersReason="anonymousScope", scopeParameters=1),
        type_("short", "scope", GENERIC_STRUCT, parametersReason="genericParameter"),
        row("open", "anonymous", ANONYMOUS, "outer", discriminatorReason="noMangledName"),
        type_("direct", "open", GENERIC_STRUCT, parameters=1),
        row("symbolic", "anonymous", ANONYMOUS_NAMED, discriminatorReason="symbolicReference"),
        type_("insymbolic", "symbolic"),
        row("public", "anonymous", ANONYMOUS_NAMED, mangledName="Si", discriminatorReason="noPrivateName"),
        type_("inpublic", "public"),
        row("gone", "anonymous", ANONYMOUS_NAMED, discriminatorReason="unmappedAddress"),
        type_("ingone", "gone"),
        type_("lost", None, parentSymbol="$s5Other6HiddenV33_0123456789ABCDEF0123456789ABCDEFLLVMXX",
              discriminatorReason="importedContext"),
    ]


def top_image() -> tuple[bytes, dict]:
    """One type under a generic anonymous context whose value count runs past the address space: the segment
    lies just under the last address, and the place of the mangled name is past it."""
    built = C.make_bare()
    data, demo, base = bytearray(built.data), built.at("demo"), 0xFFFFFFFFF0000000
    struct.pack_into("<i", data, demo + 0x14, 0x70 - 0x14)                  # Probe's parent
    struct.pack_into("<Ii", data, demo + 0x70, 0x10082, -0x74)              # anonymous, generic, named
    struct.pack_into("<4HI", data, demo + 0x78, 0, 0, 0, 4, 0xFFFFFFFF)     # values, and their count
    struct.pack_into("<Q", data, 32 + 24, base)
    for number in range(2):
        at = 32 + 72 + 80 * number + 32
        struct.pack_into("<Q", data, at, struct.unpack_from("<Q", data, at)[0] - C.BASE + base)

    def address(offset):
        return "0x%x" % (base + offset)
    rows = [{"address": address(demo), "kind": "module", "flags": 0, "name": "Demo"},
            {"address": address(demo + 0x10), "kind": "struct", "flags": STRUCT, "name": "Probe",
             "parent": address(demo + 0x70)},
            {"address": address(demo + 0x70), "kind": "anonymous", "flags": 0x10082, "parent": address(demo),
             "discriminatorReason": "unmappedAddress"}]
    return bytes(data), rows


def work_image(count: int = 5000) -> bytes:
    """`count` extensions, each with its own requirement that names one protocol of 60,000 bytes: little
    to read, and a long text for each row of the table."""
    image = C.Image(pointer_format=6)
    const = image.section("__TEXT", "__const", 0x1000)
    types = image.section("__TEXT", "__swift5_types", 4)
    C.module(const, "demo", "Demo")
    const.label("m.Si").mangled("Si")
    const.label("m.x").mangled("x")
    const.label("m.long").mangled("4Demo60000" + "a" * 60000 + "V")
    for number in range(count):
        C.context(const, f"e{number}", 0x81, "demo").rel("m.Si")
        const.u16(1, 1, 1, 0).u8(0x80, 0, 0, 0)
        const.u32(1).rel("m.x").rel("m.long")
        C.struct_(const, f"s{number}", f"e{number}", "S")
        types.label(f"r{number}").rel(f"s{number}")
    return image.build().data


def work_limits() -> list:
    """`changed` under lowered bounds for the table's own work (§12.4): 64 for each row, and for the one
    requirement of its extension of Array 12 and the bytes of `A: Swift.Equatable`. It names no scope."""
    rows = json.loads((HERE / "expected" / "changed.json").read_text())["contexts"]
    assert not any("mangledName" in row for row in rows)
    assert [row["constraints"] for row in rows if "constraints" in row] == [["A: Swift.Equatable"]]
    work = 64 * len(rows) + 12 + len("A: Swift.Equatable")
    return [{"work": work - 1, "contexts": False}, {"work": work, "contexts": True}]


def limits() -> list:
    """`changed` under lowered item limits (§3.1): what is left out at each.

    The base is the items of the document without the later facts: its records and every element of a list.
    Its two declined records add two addresses; the rows add one each, and one for each constraint text."""
    document = json.loads((HERE / "expected" / "changed.json").read_text())

    def elements(value):
        if isinstance(value, dict):
            return sum(elements(each) for each in value.values())
        if isinstance(value, list):
            return len(value) + sum(elements(each) for each in value)
        return 0

    rows = document.pop("contexts")
    added = len(rows) + sum(len(row.get("constraints", ())) for row in rows)
    assert sum(len(a) for s in document["sections"] for a in s.pop("declinedAt", {}).values()) == 2
    base = elements(document) + sum(section["records"] for section in document["sections"])
    return [{"items": items, "declinedAt": places, "contexts": table} for items, places, table in (
        (base, False, False), (base + 1, False, False), (base + 2, True, False),
        (base + 1 + added, True, False), (base + 2 + added, True, True))]


def main() -> None:
    built = build()
    (HERE / "images" / "synthetic-contexts.macho").write_bytes(built.data)
    rows = sorted(expected(lambda label: "0x%x" % built.addresses[label]), key=lambda r: int(r["address"], 16))
    top, top_rows = top_image()
    (HERE / "images" / "synthetic-top.macho").write_bytes(top)
    (HERE / "images" / "synthetic-work.macho").write_bytes(work_image())
    (HERE / "cases.json").write_text(json.dumps({"image": "synthetic-contexts", "contexts": rows,
                                                 "limits": limits(),
                                                 "topContexts": top_rows, "workLimits": work_limits()}, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
