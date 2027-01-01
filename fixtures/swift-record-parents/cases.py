"""Hand-made images for what no compiled source of this folder shows. Needs no tool; nothing here is ever run.

Writes images/synthetic-contexts.macho and cases.json. Every expected row is written here, from the layout
of each record and the rules of the contract, and not taken from a reader."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("image_builder", HERE.parent / "swift-runtime-metadata" / "image_builder.py")
B = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = B
spec.loader.exec_module(B)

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

    struct_("edge", "last")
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

    # A generic anonymous context in the last eight bytes of the last segment: its header is not there.
    data.raw(bytes(PAGE - 8)).label("last").u32(ANONYMOUS_GENERIC).rel("demo")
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
        row("last", "anonymous", ANONYMOUS_GENERIC, parametersReason="unmappedAddress",
            discriminatorReason="noMangledName"),
        type_("edge", "last"),
        row("symbolic", "anonymous", ANONYMOUS_NAMED, discriminatorReason="symbolicReference"),
        type_("insymbolic", "symbolic"),
        row("public", "anonymous", ANONYMOUS_NAMED, mangledName="Si", discriminatorReason="noPrivateName"),
        type_("inpublic", "public"),
        row("gone", "anonymous", ANONYMOUS_NAMED, discriminatorReason="unmappedAddress"),
        type_("ingone", "gone"),
        type_("lost", None, parentSymbol="$s5Other6HiddenV33_0123456789ABCDEF0123456789ABCDEFLLVMXX",
              discriminatorReason="importedContext"),
    ]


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
    (HERE / "cases.json").write_text(json.dumps({"image": "synthetic-contexts", "contexts": rows,
                                                 "limits": limits()}, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
