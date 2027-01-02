#!/usr/bin/env python3
"""Cases for types, generic contexts, fields, references, protocols, conformances and tables.

Writes `images/synthetic-records*.macho` and `cases-records.json`, which cover §7 to §11 of
docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md where no compiler output does. Every expected value
is worked out from the contract; no reader is used. Two cases read `images/kinds-onone.macho`.
The script needs no tool:

    python3 cases_records.py
"""
from __future__ import annotations

import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True  # importing the builder must leave no cache beside it
from image_builder import BASE, PAGE, Built, Image  # noqa: E402

HERE = Path(__file__).resolve().parent
# The synthetic images are __TEXT, then __DATA_CONST, one page each. What follows is __LINKEDIT,
# which no record may point into, so END is the first address that is not mapped.
END = BASE + 2 * PAGE
END_OFFSET = 2 * PAGE
CASES: list[dict] = []
BASES: dict[str, "Base"] = {}


def hexa(address: int) -> str:
    return f"0x{address:x}"


def u16(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}H", *values)


def u32(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *[value & 0xFFFFFFFF for value in values])


def rel(at: int, target: int | None, add: int = 0) -> bytes:
    """The self-relative word that stands at address `at`."""
    return u32(0 if target is None else target + add - at)


class Base:
    def __init__(self, name: str, built: Built) -> None:
        self.name, self.built = name, built
        BASES[name] = self

    def addr(self, label: str, delta: int = 0) -> int:
        return self.built.addresses[label] + delta

    def hex(self, label: str, delta: int = 0) -> str:
        return hexa(self.addr(label, delta))

    def offset(self, address: int) -> int:
        """The file offset of an address: __TEXT and __DATA_CONST are mapped as they lie."""
        return address - BASE

    def put(self, label: str, delta: int, data: bytes) -> tuple[int, str]:
        return (self.offset(self.addr(label, delta)), data.hex())

    def at(self, address: int, data: bytes) -> tuple[int, str]:
        return (self.offset(address), data.hex())

    def word(self, label: str, delta: int, value: int) -> tuple[int, str]:
        return self.put(label, delta, u32(value))

    def point(self, label: str, delta: int, target: int | None, add: int = 0) -> tuple[int, str]:
        """An edit that writes a self-relative word."""
        return self.put(label, delta, rel(self.addr(label, delta), target, add))

    def commands(self):
        data, position = self.built.data, 32
        for _ in range(struct.unpack_from("<I", data, 16)[0]):
            command, size = struct.unpack_from("<II", data, position)
            yield position, command, size
            position += size

    def section_size_offset(self, name: str) -> int:
        for position, command, _ in self.commands():
            if command == 0x19:
                for index in range(struct.unpack_from("<I", self.built.data, position + 64)[0]):
                    header = position + 72 + 80 * index
                    if self.built.data[header:header + 16].rstrip(b"\0") == name.encode():
                        return header + 40
        raise KeyError(name)

    def without_fixups(self) -> tuple[int, str]:
        """An edit that turns the chained-fixups command into one that no rule reads."""
        position = next(p for p, command, _ in self.commands() if command == 0x80000034)
        return (position, u32(0x7F).hex())


def case(name: str, base: Base | str, rule: str, why: str, values: list, edits: list | tuple = ()) -> None:
    entry = {"name": name, "image": base if isinstance(base, str) else base.name, "rule": rule, "why": why,
             "values": [[pointer, value] for pointer, value in values]}
    if edits:
        # An edit that would leave the bytes as they are says nothing, so it is not written.
        image, changed = bytearray(BASES[entry["image"]].built.data), []
        for offset, data in edits:
            raw = bytes.fromhex(data)
            if image[offset:offset + len(raw)] != raw:
                image[offset:offset + len(raw)] = raw
                changed.append([offset, data])
        if not changed:
            raise ValueError(f"{name}: no edit changes the image")
        entry["edits"] = changed
    CASES.append(entry)


def under(prefix: str, **keys) -> list:
    """Values below one JSON pointer."""
    return [(f"{prefix}/{key}", value) for key, value in keys.items()]


# ---------------------------------------------------------------- the parts of an image


class Parts:
    """An image with the sections every base has: descriptors, mangled names, C strings and slots."""

    def __init__(self, *tables: str) -> None:
        self.image = Image()
        self.const = self.image.section("__TEXT", "__const")
        self.typeref = self.image.section("__TEXT", "__swift5_typeref")
        self.strings = self.image.section("__TEXT", "__swift5_reflstr")
        self.tables = {name: self.image.section("__TEXT", f"__swift5_{name}", 4) for name in tables}
        self.got = self.image.section("__DATA_CONST", "__got")
        self.string("name.demo", "Demo")
        self.string("name.empty", "")
        self.const.label("module").u32(0).rel(None).rel("name.demo")
        self.const.label("code").u32(0)

    def string(self, label: str, value: str | bytes, spare: int = 1) -> None:
        """A C string with `spare` more zeros: an empty string ends a list of imported names."""
        data = value.encode() if isinstance(value, str) else value
        self.strings.label(label).raw(data + bytes(1 + spare))

    def mangled(self, label: str, *parts, spare: int = 0) -> None:
        self.typeref.label(label).mangled(*parts).raw(bytes(spare))

    def context(self, label: str, flags: int, parent: str | None, spare: int = 0, parent_add: int = 0):
        self.const.align(4).label(label).u32(flags).rel(parent, parent_add)
        return self.const

    def struct(self, label: str, name: str, *, flags: int = 0x51, parent: str = "module", parent_add: int = 0,
               accessor: str | None = None, fields: str | None = None, count: int = 0, vector: int = 0, spare: int = 40) -> None:
        self.string(f"name.{label}", name)
        const = self.context(label, flags, parent, parent_add=parent_add)
        const.rel(f"name.{label}").rel(accessor).rel(fields).u32(count, vector).raw(bytes(spare))

    def enum(self, label: str, name: str, *, flags: int = 0x52, fields: str | None = None, payload: int = 0,
             empty: int = 0, spare: int = 40) -> None:
        self.struct(label, name, flags=flags, fields=fields, count=payload, vector=empty, spare=spare)

    def klass(self, label: str, name: str, *, flags: int = 0x50, fields: str | None = None, superclass: str | None = None,
              words=(2, 10, 1, 1, 10), spare: int = 40) -> None:
        self.string(f"name.{label}", name)
        const = self.context(label, flags, "module")
        const.rel(f"name.{label}").rel(None).rel(fields).rel(superclass).u32(*words).raw(bytes(spare))

    def protocol(self, label: str, name: str, *, flags: int = 0x10043, signature: int = 0, requirements: int = 0,
                 names: str | None = None):
        self.string(f"name.{label}", name)
        const = self.context(label, flags, "module")
        return const.rel(f"name.{label}").u32(signature, requirements).rel(names)

    def descriptor(self, label: str, kind: int, fields: list, *, type: str | None, superclass: str | None = None,
                   record: int = 12) -> None:
        """A field descriptor; each field is (flags, type label, name label)."""
        out = self.tables["fieldmd"]
        out.label(label).rel(type).rel(superclass).u16(kind, record).u32(len(fields))
        for flags, stored, name in fields:
            out.u32(flags).rel(stored).rel(name)

    def build(self, name: str) -> Base:
        built = self.image.build()
        if len(built.data) <= END_OFFSET or built.addresses["module"] >= BASE + PAGE:
            raise ValueError(f"{name}: __TEXT and __DATA_CONST must be one page each")
        return Base(name, built)


def struct_bytes(at: int, base: Base, flags: int, *, name: str, parent: str = "module") -> bytes:
    """The 28 bytes of a struct descriptor written at address `at` by an edit."""
    return (u32(flags) + rel(at + 4, base.addr(parent)) + rel(at + 8, base.addr(name)) + u32(0, 0, 0, 0))


# ---------------------------------------------------------------- expected objects


def plain(mangled: str, text: str) -> dict:
    return {"mangled": mangled, "text": text}


SI = plain("Si", "Swift.Int")
SS = plain("SS", "Swift.String")
SUBJECT = plain("x", "A")
NULL_NAME = {"declined": "nullReference"}


def local(base: Base, label: str, kind: str, name: str, form: str = "direct") -> dict:
    return {"form": form, "kind": kind, "address": base.hex(label), "name": name}


def imported(symbol: str, kind: str, name: str) -> dict:
    return {"form": "indirect", "kind": kind, "symbol": symbol, "name": name}


def one_reference(reference: dict, text: str, mangled: str = "_____") -> dict:
    return {"mangled": mangled, "references": [reference], "text": text}


# ================================================================ types, records, trailing parts and fields


def types_base() -> Base:
    parts = Parts("types2", "types", "fieldmd")
    for label, value in (("field.x", "x"), ("field.label", "label"), ("field.a", "a"), ("field.b", "b"),
                         ("field.count", "count")):
        parts.string(label, value)
    parts.mangled("si", "Si")
    parts.mangled("ss", "SS")
    parts.mangled("nsobject", "So8NSObjectC")
    for label in ("point", "choice", "node"):
        parts.mangled(f"to.{label}", (1, label))
    parts.struct("point", "Point", accessor="code", fields="fd.point", count=2, vector=2)
    parts.enum("choice", "Choice", fields="fd.choice", payload=1, empty=1)
    parts.klass("node", "Node", fields="fd.node", superclass="nsobject")
    parts.struct("late", "Late")
    parts.context("unnamed", 0, None).rel("name.empty")
    parts.protocol("shape", "Shape")
    parts.context("anonymous", 2, "module")
    parts.context("opaque", 4, "module")
    parts.descriptor("fd.point", 0, [(2, "si", "field.x"), (0, "ss", "field.label")], type="to.point")
    parts.descriptor("fd.choice", 2, [(1, "si", "field.a"), (0, None, "field.b")], type="to.choice")
    parts.descriptor("fd.node", 1, [(2, "si", "field.count")], type="to.node")
    # __swift5_types2 comes first in the image, and __swift5_types is still walked first.
    parts.tables["types2"].label("rec.late").rel("late")
    for label in ("point", "choice", "node"):
        parts.tables["types"].label(f"rec.{label}").rel(label)
    got = parts.got
    got.label("slot.point").rebase("point")
    got.label("slot.import").bind("_$sSiMn")
    got.label("slot.outside").rebase("point", 0x100000)
    got.label("slot.odd").rebase("point", 2)
    got.label("slot.raw").u64(0)
    return parts.build("synthetic-records-types")


def type_cases() -> None:
    base = types_base()
    a = base.addr
    point = {"address": base.hex("point"), "kind": "struct", "name": "Demo.Point", "module": "Demo",
             "section": "__swift5_types", "flags": 0x51, "accessor": base.hex("code"), "fieldMetadata": "read",
             "fields": [{"name": "x", "type": SI, "mutable": True}, {"name": "label", "type": SS}], "fieldOffsetVector": 2}
    choice = {"address": base.hex("choice"), "kind": "enum", "name": "Demo.Choice", "module": "Demo",
              "section": "__swift5_types", "flags": 0x52, "fieldMetadata": "read",
              "fields": [{"name": "a", "type": SI, "indirect": True}, {"name": "b"}], "payloadCases": 1, "emptyCases": 1}
    node = {"address": base.hex("node"), "kind": "class", "name": "Demo.Node", "module": "Demo",
            "section": "__swift5_types", "flags": 0x50, "superclass": plain("So8NSObjectC", "__C.NSObject"),
            "fieldMetadata": "read", "fields": [{"name": "count", "type": SI, "mutable": True}], "fieldOffsetVector": 10}
    late = {"address": base.hex("late"), "kind": "struct", "name": "Demo.Late", "module": "Demo",
            "section": "__swift5_types2", "flags": 0x51, "fieldMetadata": "absent", "fieldOffsetVector": 0}

    def section(index: int, records: int, read: int, declined: dict | None = None) -> list:
        return under(f"/sections/{index}", records=records, read=read, declined=declined)

    case("types-base", base, "§7", "Three types of __swift5_types and one of __swift5_types2 are read as stored.",
         [("/types/0", point), ("/types/1", choice), ("/types/2", node), ("/types/3", late), ("/types/4", None),
          ("/sections/0", {"address": base.hex("rec.point"), "bytes": 12, "name": "__swift5_types", "read": 3, "records": 3}),
          ("/sections/1", {"address": base.hex("rec.late"), "bytes": 4, "name": "__swift5_types2", "read": 1, "records": 1}),
          ("/sections/2", {"address": base.hex("fd.point"), "bytes": 108, "name": "__swift5_fieldmd", "read": 3, "records": 3}),
          ("/typeReferences", {"read": 5, "total": 5}), ("/unattachedFields", [])])

    # -- record checks -------------------------------------------------------------------

    def record(label: str, target: int | None, kind: int = 0) -> tuple[int, str]:
        return base.point(label, 0, target, kind)

    def lost_choice(name: str, rule: str, why: str, edits: list, reason: str) -> None:
        case(name, base, rule, why,
             section(0, 3, 2, {reason: 1}) + [("/types/0/name", "Demo.Point"), ("/types/1/name", "Demo.Node"),
                                              ("/types/2/name", "Demo.Late"), ("/types/3", None),
                                              ("/unattachedFields/0/kind", "enum")], edits)

    lost_choice("type-record-null", "§7 step 1", "A record word of zero is null.", [record("rec.choice", None)], "nullReference")
    for kind in (2, 3):
        lost_choice(f"type-record-kind-{kind}", "§7 step 2", "Only record kinds 0 and 1 exist.",
                    [record("rec.choice", a("choice"), kind)], "typeRecordKind")
    lost_choice("type-record-kind-before-duplicate", "§7 steps 2 and 4",
                "A record of kind 2 that names an address already listed is declined for its kind.",
                [record("rec.choice", a("point"), 2)], "typeRecordKind")
    lost_choice("type-record-kind-before-slot", "§7 steps 2 and 3", "A kind 2 record is declined before any slot is read.",
                [record("rec.choice", a("slot.import"), 2)], "typeRecordKind")
    case("type-record-slot", base, "§7 step 3", "Kind 1 goes through a pointer slot to a local descriptor.",
         [("/types/0", point), ("/types/3", late)] + section(0, 3, 3), [record("rec.point", a("slot.point"), 1)])
    lost_choice("type-record-imported", "§7 step 3", "A slot bound to a symbol is not a local descriptor.",
                [record("rec.choice", a("slot.import"), 1)], "importedTypeRecord")
    lost_choice("type-record-slot-not-a-fixup", "§7 step 3", "A slot that no chain reaches gives the pointer rule's reason.",
                [record("rec.choice", a("slot.raw"), 1)], "slotNotAFixup")
    lost_choice("type-record-slot-unmapped", "§4.1, §7 step 3", "The slot would lie past the mapped bytes.",
                [record("rec.choice", END, 1)], "unmappedAddress")
    lost_choice("type-record-slot-target-outside", "§4.1, §7 step 3", "The slot rebases to an address that is not mapped.",
                [record("rec.choice", a("slot.outside"), 1)], "unmappedAddress")
    lost_choice("type-record-slot-target-odd", "§6 step 1", "The slot gives a descriptor address that is not a multiple of 4.",
                [record("rec.choice", a("slot.odd"), 1)], "misalignedAddress")
    case("type-record-slot-without-fixups", base, "§4.1, §7 step 3", "Without the chained-fixups command no slot resolves.",
         section(0, 3, 2, {"noChainedFixups": 1}) + [("/types/0/name", "Demo.Choice"), ("/types/1/name", "Demo.Node")],
         [record("rec.point", a("slot.point"), 1), base.without_fixups()])
    lost_choice("type-record-unmapped", "§6 step 1", "The descriptor address is not mapped.",
                [record("rec.choice", END)], "unmappedAddress")
    lost_choice("type-record-duplicate", "§3, §7 step 4", "A second record for one descriptor is a duplicate.",
                [record("rec.choice", a("point"))], "duplicateRecord")
    lost_choice("type-record-duplicate-through-slot", "§3, §7 step 4",
                "A slot and a direct record that name one descriptor are duplicates.",
                [record("rec.choice", a("slot.point"), 1)], "duplicateRecord")
    case("type-record-duplicate-across-sections", base, "§3",
         "__swift5_types is walked before __swift5_types2 although it lies after it.",
         section(1, 1, 0, {"duplicateRecord": 1}) + section(0, 3, 3)
         + [("/types/0/section", "__swift5_types"), ("/types/3", None)], [record("rec.late", a("point"))])
    for name, target, reason, why in (
            ("module", a("module"), "contextKind:0", "A record names a module."),
            ("protocol", a("shape"), "contextKind:3", "A type record names a protocol."),
            ("anonymous", a("anonymous"), "contextKind:2", "A record names an anonymous context."),
            ("opaque", a("opaque"), "contextKind:4", "A record names an opaque type.")):
        lost_choice(f"type-record-to-{name}", "§7 step 6", why, [record("rec.choice", target)], reason)
    lost_choice("type-record-name-before-kind", "§7 steps 5 and 6",
                "A module with an empty name fails its full name before its kind is judged.",
                [record("rec.choice", a("unnamed"))], "emptyName")
    for kind in (5, 31):
        case(f"type-record-context-kind-{kind}", base, "§6 step 2", "The context kind is not in the table.",
             section(0, 3, 2, {f"contextKind:{kind}": 1}) + [("/types/0/name", "Demo.Choice")],
             [base.word("point", 0, 0x40 | kind)])
    for name, edits, first in (
            ("declined", [record("rec.choice", a("module")), record("rec.node", a("module"))], "contextKind:0"),
            ("unmapped", [record("rec.choice", END), record("rec.node", END)], "unmappedAddress")):
        case(f"type-record-duplicate-of-{name}", base, "§3",
             "A later record for an address that was declined is still a duplicate.",
             section(0, 3, 1, {first: 1, "duplicateRecord": 1}) + [("/types/0/name", "Demo.Point"), ("/types/1/name", "Demo.Late")], edits)
    case("type-record-imported-twice", base, "§7 steps 3 and 4", "Two imported records name no descriptor, so neither is a duplicate.",
         section(0, 3, 1, {"importedTypeRecord": 2}),
         [record("rec.choice", a("slot.import"), 1), record("rec.node", a("slot.import"), 1)])

    # -- accessor, superclass and numbers ------------------------------------------------

    case("type-accessor-unmapped", base, "§7 accessor", "The accessor address is the first one that is not mapped.",
         under("/types/0", accessor=None, declined=["accessor:unmappedAddress"], fieldMetadata="read", name="Demo.Point")
         + section(0, 3, 3) + [("/types/1/declined", None)], [base.point("point", 12, END)])
    case("type-accessor-last-byte", base, "§7 accessor", "The accessor needs to be mapped for one byte only.",
         under("/types/0", accessor=hexa(END - 1), declined=None), [base.point("point", 12, END - 1)])
    case("type-accessor-null", base, "§7 accessor", "A null accessor is left out and is no failure.",
         under("/types/0", accessor=None, declined=None, name="Demo.Point"), [base.word("point", 12, 0)])
    case("type-superclass-null", base, "§7 superclass", "A null superclass is left out.",
         under("/types/2", superclass=None, declined=None, fieldMetadata="read") + [("/typeReferences/total", 4)],
         [base.word("node", 20, 0)])
    case("type-payload-cases-low-bits", base, "§7 payloadCases", "Only bits 0 to 23 of the payload word count the cases.",
         under("/types/1", payloadCases=1, emptyCases=1, fieldMetadata="read"), [base.word("choice", 20, 0x05000001)])
    case("type-field-offset-vector-zero", base, "§12 fieldOffsetVector", "Zero is a value and is written.",
         under("/types/0", fieldOffsetVector=0, fieldMetadata="read"), [base.word("point", 24, 0)])

    # -- kind-specific flags -------------------------------------------------------------

    INDEX = {"point": 0, "choice": 1, "node": 2}
    WORD = {"point": 0x51, "choice": 0x52, "node": 0x50}

    def flags(name: str, label: str, bits: int, rule: str, why: str, traits: list | None, unknown: int = 0, extra: list = (),
              edits: list = ()) -> None:
        word = WORD[label] | bits << 16
        values = under(f"/types/{INDEX[label]}", flags=word, traits=traits,
                       unrecognizedFlags=unknown << 16 or None,
                       declined=["trailing:unrecognizedFlags"] if unknown else None, fieldMetadata="read")
        case(name, base, rule, why, values + section(0, 3, 3) + list(extra), [base.word(label, 0, word), *edits])

    flags("type-flag-singleton-initialization", "point", 0x1, "§7 bits 0-1", "Value 1 is singleton initialization.",
          ["singletonInitialization"])
    flags("type-flag-foreign-initialization", "point", 0x2, "§7 bits 0-1", "Value 2 is foreign initialization.",
          ["foreignInitialization"])
    flags("type-flag-both-initializations", "point", 0x3, "§7 unrecognized", "Bits 0 and 1 together are not recognized.",
          None, 0x3, [("/types/0/fields/0/name", "x"), ("/types/0/accessor", base.hex("code"))])
    flags("type-flag-import-info", "point", 0x4, "§6.1, §7 bit 2", "Import information with an empty list keeps the name.",
          ["importInfo"], extra=[("/types/0/name", "Demo.Point")])
    flags("type-flag-singleton-metadata-pointer", "point", 0x8, "§7 bit 3",
          "Bit 3 of a type that is not generic is the singleton metadata pointer.", ["singletonMetadataPointer"])
    flags("type-flag-layout-string", "point", 0x10, "§7 bit 4", "Bit 4 is the layout string.", ["layoutString"])
    for bit, label, kind in (*((bit, "point", "struct") for bit in range(5, 16)),
                             *((bit, "choice", "enum") for bit in range(5, 16)), (5, "node", "class")):
        flags(f"type-flag-{kind}-bit-{bit}", label, 1 << bit, "§7 unrecognized", f"Bit {bit} has no meaning for a {kind}.",
              None, 1 << bit)
    for bit, trait in ((6, "defaultOverrideTable"), (7, "actor"), (8, "defaultActor"), (12, "negativeImmediateMembers"),
                       (13, "resilientSuperclass"), (14, "overrideTable"), (15, "vtable")):
        flags(f"type-flag-class-bit-{bit}", "node", 1 << bit, f"§7 bit {bit}", f"A class with bit {bit} has this trait.",
              [trait], extra=[("/types/2/fieldOffsetVector", 10)])
    for bit in (9, 10, 11):
        flags(f"type-flag-class-bit-{bit}-not-resilient", "node", 1 << bit, "§7 bits 9-11",
              "Bits 9 to 11 apply only to a class with a resilient superclass.", None, 1 << bit)
    flags("type-flag-class-superclass-reference", "node", 0x2E00, "§7 bits 9-11",
          "With bit 13 the reference kind of bits 9 to 11 is accepted and not reported.", ["resilientSuperclass"])
    flags("type-flag-known-beside-unknown", "point", 0x30, "§7 unrecognized",
          "A recognized bit keeps its trait when another bit is unrecognized.", ["layoutString"], 0x20)
    case("type-flag-unknown-stops-trailing", base, "§7 unrecognized", "Nothing after the fixed part is read, so no set is read.",
         under("/types/0", traits=None, unrecognizedFlags=0x200000, declined=["trailing:unrecognizedFlags"]),
         [base.word("point", 0, 0x200071), base.put("point", 28, u16(1))])

    # -- parts after the fixed part of a type that is not generic ------------------------

    def after(name: str, rule: str, why: str, bits: int, at: int, value: int, traits: list | None, reason: str | None = None) -> None:
        word = 0x71 | bits << 16
        case(name, base, rule, why,
             under("/types/0", flags=word, traits=traits, declined=[reason] if reason else None, fieldMetadata="read",
                   generic=None, unrecognizedFlags=None) + [("/types/1/traits", None)],
             [base.word("point", 0, word), base.put("point", at, u16(value))])

    after("type-set-noncopyable", "§7.4 step 3", "Bit 0 of the set is noncopyable.", 0, 28, 1, ["noncopyable"])
    after("type-set-nonescapable", "§7.4 step 3", "Bit 1 of the set is nonescapable.", 0, 28, 2, ["nonescapable"])
    after("type-set-both", "§7.4 step 3", "Both bits give both traits, in byte order.", 0, 28, 3, ["noncopyable", "nonescapable"])
    for value, label in ((0, "zero"), (4, "bit-2"), (0x8001, "bit-15")):
        after(f"type-set-{label}", "§7.4 step 3", "A set of zero or with another bit is declined.", 0, 28, value, None,
              "trailing:invertedProtocols")
    after("type-set-after-foreign-initialization", "§7.4 step 1", "Four bytes of foreign initialization are stepped over.",
          0x2, 32, 1, ["foreignInitialization", "noncopyable"])
    after("type-set-after-singleton-initialization", "§7.4 step 1", "Twelve bytes of singleton initialization are stepped over.",
          0x1, 40, 2, ["nonescapable", "singletonInitialization"])
    after("type-set-before-singleton-metadata-pointer", "§7.4 steps 1 and 2",
          "A singleton metadata pointer is not stepped over.", 0x8, 28, 1, ["noncopyable", "singletonMetadataPointer"])
    case("type-set-without-flag", base, "§7.4", "Without the context flag the bytes after the fixed part are not read.",
         under("/types/0", traits=None, declined=None, flags=0x51), [base.put("point", 28, u16(1))])
    case("type-set-enum", base, "§7.4", "An enum has the set too.",
         under("/types/1", flags=0x72, traits=["noncopyable"], declined=None, payloadCases=1),
         [base.word("choice", 0, 0x72), base.put("choice", 28, u16(1))])
    case("type-set-class", base, "§7.4", "A class with the context flag is declined whatever follows.",
         under("/types/2", flags=0x70, traits=None, declined=["trailing:invertedProtocols"], fieldMetadata="read",
               superclass=plain("So8NSObjectC", "__C.NSObject")) + section(0, 3, 3),
         [base.word("node", 0, 0x70), base.put("node", 44, u16(1))])
    case("type-declined-parts-sorted", base, "§12.1", "A list of declined parts is in byte order.",
         under("/types/0", declined=["accessor:unmappedAddress", "trailing:invertedProtocols"], accessor=None),
         [base.word("point", 0, 0x71), base.point("point", 12, END)])
    end = END - 28
    case("type-set-unmapped", base, "§7.4 step 3", "The set would lie past the mapped bytes.",
         [("/types/3/address", hexa(end)), ("/types/3/declined", ["trailing:unmappedAddress"]), ("/types/3/traits", None),
          ("/types/3/fieldMetadata", "absent"), ("/types/2/name", "Demo.Late")],
         [base.at(end, struct_bytes(end, base, 0x71, name="name.point")), record("rec.node", end)])

    # -- the field descriptor of a type --------------------------------------------------

    def fd(name: str, label: str, state: str, why: str, edits: list, extra: list = (), rule: str = "§7.5") -> None:
        values = under(f"/types/{INDEX[label]}", fieldMetadata=state, declined=None)
        if state != "read":
            values.append((f"/types/{INDEX[label]}/fields", None))
        other = "/types/1/fieldMetadata" if label != "choice" else "/types/0/fieldMetadata"
        case(name, base, rule, why, values + [(other, "read")] + list(extra), edits)

    fd("fields-pointer-null", "point", "absent", "A null pointer: the descriptor is then attached to no type.",
       [base.word("point", 16, 0)], [("/unattachedFields/0/address", base.hex("fd.point")),
                                     ("/unattachedFields/0/kind", "struct"), ("/typeReferences/total", 6)])
    fd("fields-pointer-misaligned", "point", "declined:misalignedAddress", "The descriptor address is not a multiple of 4.",
       [base.point("point", 16, a("fd.point"), 2)])
    fd("fields-pointer-unmapped", "point", "declined:unmappedAddress", "The descriptor address is not mapped.",
       [base.point("point", 16, END)])
    for label, kind, what in (("point", 1, "class"), ("point", 2, "enum"), ("point", 7, "objc-class"), ("node", 0, "struct"),
                              ("node", 2, "enum"), ("choice", 0, "struct"), ("choice", 4, "protocol")):
        at = {"point": "fd.point", "node": "fd.node", "choice": "fd.choice"}[label]
        owner = {"point": "struct", "node": "class", "choice": "enum"}[label]
        fd(f"fields-kind-{owner}-as-{what}", label, "declined:fieldKind", "The descriptor kind does not fit the type.",
           [base.put(at, 8, u16(kind))], section(2, 3, 3))
    fd("fields-kind-class-as-objc-class", "node", "read", "A class also accepts kind 7.", [base.put("fd.node", 8, u16(7))],
       [("/types/2/fields/0/name", "count")])
    fd("fields-kind-enum-multi-payload", "choice", "read", "An enum also accepts kind 3.", [base.put("fd.choice", 8, u16(3))],
       [("/types/1/fields/1/name", "b")])
    fd("fields-kind-past-the-last", "node", "declined:fieldKind", "Kind 8 does not exist, also when a type points to it.",
       [base.put("fd.node", 8, u16(8))], section(2, 3, 2, {"fieldKind": 1}), rule="§11")
    for size in (16, 11, 0):
        fd(f"fields-record-size-{size}", "node", "declined:fieldRecordSize",
           "The record size is not 12, and the walk stops at the descriptor.",
           [base.put("fd.node", 10, u16(size))], section(2, 3, 2, {"recordSize": 1}))
    fd("fields-kind-before-record-size", "node", "declined:fieldKind", "The kind is checked before the record size.",
       [base.put("fd.node", 8, u16(2, 16))])
    fd("fields-record-size-before-count", "node", "declined:fieldRecordSize", "The record size is checked before the count.",
       [base.put("fd.node", 10, u16(16)), base.word("fd.node", 12, 2)])
    fd("fields-count-too-small", "point", "declined:fieldCount", "The type says 2 fields and the descriptor 1.",
       [base.word("fd.point", 12, 1)])
    fd("fields-count-of-type", "point", "declined:fieldCount", "The type says 3 fields and the descriptor 2.",
       [base.word("point", 20, 3)])
    fd("fields-count-enum-sum", "choice", "declined:fieldCount", "An enum needs payload plus empty cases.",
       [base.word("choice", 24, 2)])
    fd("fields-count-before-mapped", "node", "declined:fieldCount", "A wrong count is reported before unmapped records.",
       [base.word("fd.node", 12, 0x10000)])
    fd("fields-records-unmapped", "node", "declined:unmappedAddress", "The counts agree and the records do not fit.",
       [base.word("node", 36, 0x10000), base.word("fd.node", 12, 0x10000)])
    case("fields-none", base, "§7.5, §12.1", "A descriptor without records is read, and the empty list is left out.",
         under("/types/2", fieldMetadata="read", fields=None, declined=None),
         [base.word("node", 36, 0), base.word("fd.node", 12, 0)])

    # -- field records -------------------------------------------------------------------

    def entry(name: str, why: str, edits: list, expected: dict, label: str = "point", index: int = 0) -> None:
        case(name, base, "§7.5 field record", why,
             [(f"/types/{INDEX[label]}/fields/{index}", expected), (f"/types/{INDEX[label]}/fieldMetadata", "read"),
              (f"/types/{INDEX[label]}/declined", None)] + section(2, 3, 3), edits)

    for bits, keys, label in ((0, {}, "none"), (1, {"indirect": True}, "indirect"), (4, {"artificial": True}, "artificial"),
                              (7, {"indirect": True, "mutable": True, "artificial": True}, "all")):
        entry(f"field-flags-{label}", "Each named bit of a field record gives its key.",
              [base.word("fd.point", 16, bits)], {"name": "x", "type": SI, **keys})
    for bits, keys, label in ((8, {}, "bit-3"), *((1 << bit, {}, f"bit-{bit}") for bit in range(4, 31)),
                              (0x80000002, {"mutable": True}, "bit-31")):
        entry(f"field-flags-{label}", "Another bit declines the entry, which keeps what can be read.",
              [base.word("fd.point", 16, bits)], {"name": "x", "type": SI, "declined": "fieldFlags", **keys})
    bare = {"type": SI, "mutable": True}
    entry("field-name-null", "A null name is left out without a reason.", [base.word("fd.point", 24, 0)], bare)
    entry("field-name-empty", "An empty name is left out.", [base.point("fd.point", 24, a("name.empty"))], bare)
    entry("field-name-unmapped", "The name is not mapped.", [base.point("fd.point", 24, END)],
          {**bare, "declined": "unmappedAddress"})
    entry("field-name-not-utf8", "The name is not UTF-8.", [base.at(END - 4, b"\xff\0"), base.point("fd.point", 24, END - 4)],
          {**bare, "declined": "invalidText"})
    entry("field-name-unterminated", "No zero byte follows inside the mapped range.",
          [base.at(END - 2, b"ab"), base.point("fd.point", 24, END - 2)], {**bare, "declined": "invalidText"})
    entry("field-flags-before-name", "The flag is the first reason of an entry.",
          [base.word("fd.point", 16, 10), base.point("fd.point", 24, END)],
          {"type": SI, "mutable": True, "declined": "fieldFlags"})
    entry("field-type-null-struct", "A struct field needs a type.", [base.word("fd.point", 20, 0)],
          {"name": "x", "type": NULL_NAME, "mutable": True})
    entry("field-type-null-class", "A class field needs a type.", [base.word("fd.node", 20, 0)],
          {"name": "count", "type": NULL_NAME, "mutable": True}, "node")
    entry("field-type-null-case", "A case without a type has no payload.", [base.word("fd.choice", 20, 0)],
          {"name": "a", "indirect": True}, "choice")
    case("field-type-null-counted", base, "§12 typeReferences", "A missing struct field type is a declined type reference.",
         [("/typeReferences", {"declined": {"nullReference": 1}, "read": 4, "total": 5})], [base.word("fd.point", 20, 0)])


# ================================================================ generic contexts


def requirement(at: int, flags: int, subject: int | None, word: int | tuple) -> bytes:
    """A requirement at address `at`; a tuple is a self-relative third word: (address, added bits)."""
    third = rel(at + 8, *word) if isinstance(word, tuple) else u32(word)
    return u32(flags) + rel(at + 4, subject) + third


def context(at: int, params: list, requirements: list = (), *, flags: int = 0, counts: tuple = (None, None),
            packs: tuple | None = None, conditions: tuple | None = None, values: int | None = None) -> bytes:
    """A generic context whose header stands at `at`. `counts` overrides the parameter and requirement counts."""
    parameter_count = len(params) if counts[0] is None else counts[0]
    requirement_count = len(requirements) if counts[1] is None else counts[1]
    out = u16(parameter_count, requirement_count, sum(p >> 7 for p in params), flags) + bytes(params)
    out += bytes(-len(out) % 4)
    for item in requirements:
        out += requirement(at + len(out), *item)
    if packs is not None:  # (pack count, records written)
        out += u16(packs[0], 1) + bytes(8 * packs[1])
    if conditions is not None:  # (set, cumulative counts, requirements written)
        out += u16(conditions[0], *conditions[1])
        out += bytes(-len(out) % 4) + bytes(12 * conditions[2])
    if values is not None:
        out += bytes(-len(out) % 4) + u32(values) + bytes(4 * min(values, 8))
    return out


def generics_base() -> Base:
    parts = Parts("types")
    parts.mangled("x", "x", spare=2)
    parts.mangled("q", "q_")
    parts.mangled("si", "Si")
    parts.mangled("nsobject", "So8NSObjectC")
    parts.mangled("extended", (1, "box"), "yxq_G", spare=24)
    for label in ("box", "inner", "flat", "shape"):
        parts.mangled(f"to.{label}", (1, label))
    parts.protocol("shape", "Shape")
    parts.struct("flat", "Flat", spare=0)

    def body(size: int) -> None:
        parts.const.raw(bytes(size))

    parts.struct("box", "Box", flags=0xD1, spare=240)
    parts.struct("inner", "Inner", flags=0xD1, parent="box", spare=64)
    parts.klass("cls", "Cls", flags=0xD0, spare=64)
    parts.enum("choice", "Choice", flags=0xD2, spare=64)
    parts.context("anonymous", 0x82, "box")
    body(64)
    parts.struct("local", "Local", flags=0xD1, parent="anonymous", spare=64)
    parts.context("ext", 0x81, "module").rel("extended")
    body(64)
    parts.struct("inext", "InExt", flags=0xD1, parent="ext", spare=64)
    parts.struct("imp", "Imp", flags=0xD1, parent="slot.outer", parent_add=1, spare=64)
    parts.struct("impmod", "ImpMod", flags=0xD1, parent="slot.module", parent_add=1, spare=64)
    for label in ("box", "inner", "cls", "choice", "local", "inext", "imp", "impmod"):
        parts.tables["types"].label(f"rec.{label}").rel(label)
    got = parts.got
    got.label("slot.outer").bind("_$s4Demo5OuterVMn")
    got.label("slot.module").bind("_$s4DemoMXM")
    got.label("slot.shape").rebase("shape")
    got.label("slot.hashable").bind("_$sSHMp")
    got.label("slot.int").bind("_$sSiMn")

    # The contexts are written into the built image, where every address is known.
    built = parts.image.build()
    a = built.addresses
    data = bytearray(built.data)
    shape_requirement = (0x80, a["x"], (a["shape"], 0))
    for label, at, params, requirements in (
            ("box", a["box"] + 36, [0x80, 0x80], [shape_requirement]),
            ("inner", a["inner"] + 36, [0x80] * 3, []),
            ("cls", a["cls"] + 52, [0x80], []),
            ("choice", a["choice"] + 36, [0x80], []),
            ("anonymous", a["anonymous"] + 8, [0x80] * 3, []),
            ("local", a["local"] + 36, [0x80] * 4, []),
            ("ext", a["ext"] + 12, [0x80] * 2, []),
            ("inext", a["inext"] + 36, [0x80] * 3, []),
            ("imp", a["imp"] + 36, [0x80], [shape_requirement]),
            ("impmod", a["impmod"] + 36, [0x80], [])):
        written = context(at, params, requirements)
        data[at - BASE:at - BASE + len(written)] = written
    if len(data) <= END_OFFSET or a["impmod"] >= BASE + PAGE:
        raise ValueError("synthetic-records-generics: __TEXT and __DATA_CONST must be one page each")
    return Base("synthetic-records-generics", Built(bytes(data), built.offsets, built.addresses))


def parameter(name: str | None, kind: str = "type", key: bool = True) -> dict:
    out = {"kind": kind}
    if name:
        out["name"] = name
    if key:
        out["key"] = True
    return out


def parameters(*names) -> list:
    return [parameter(name) for name in names]


def generic_cases() -> None:
    base = generics_base()
    a = base.addr
    B, INNER, CLS, CHOICE, LOCAL, INEXT, IMP, IMPMOD = range(8)
    shape = local(base, "shape", "protocol", "Demo.Shape")
    shaped = {"kind": "conformance", "subject": SUBJECT, "protocol": shape, "key": True, "text": "A: Demo.Shape"}
    ab = parameters("A", "B")
    box_generic = {"parameters": ab, "requirements": [shaped]}
    usual = (0x80, a("x"), (a("shape"), 0))
    BOX_AT = a("box") + 36

    case("generic-base", base, "§7.1, §7.2", "Names run through the contexts around each type.",
         [(f"/types/{B}/generic", box_generic), (f"/types/{B}/traits", ["generic"]), (f"/types/{B}/name", "Demo.Box"),
          (f"/types/{INNER}/generic", {"parameters": parameters("A", "B", "A1")}), (f"/types/{INNER}/name", "Demo.Box.Inner"),
          (f"/types/{CLS}/generic", {"parameters": parameters("A")}), (f"/types/{CLS}/name", "Demo.Cls"),
          (f"/types/{CHOICE}/generic", {"parameters": parameters("A")}), (f"/types/{CHOICE}/kind", "enum"),
          (f"/types/{LOCAL}/generic", {"parameters": parameters("A", "B", "A1", "A2")}), (f"/types/{LOCAL}/private", True),
          (f"/types/{LOCAL}/name", "Demo.Box.Local"), (f"/types/{INEXT}/generic", {"parameters": parameters("A", "B", "A1")}),
          (f"/types/{INEXT}/name", "(extension in Demo):Demo.Box.InExt"),
          (f"/types/{IMP}/name", "Demo.Outer.Imp"), (f"/types/{IMP}/module", "Demo"),
          (f"/types/{IMP}/generic/parameters", [parameter(None)]), (f"/types/{IMPMOD}/name", "Demo.ImpMod"),
          (f"/types/{IMPMOD}/generic", {"parameters": parameters("A")}), ("/sections/0/read", 8), ("/sections/0/records", 8)])

    def box(name: str, rule: str, why: str, written: bytes, generic: dict | None = None, reason: str | None = None,
            extra: list = (), flags: int = 0xD1) -> None:
        values = under(f"/types/{B}", generic=generic, flags=flags, declined=[reason] if reason else None,
                       name="Demo.Box", fieldMetadata="absent")
        case(name, base, rule, why, values + [("/sections/0/read", 8)] + list(extra),
             [base.put("box", 0, u32(flags)), base.at(BOX_AT, written)])

    # -- header and parameters ------------------------------------------------------------

    def params(name: str, why: str, bytes_: list, generic: list | None = None, reason: str | None = None) -> None:
        box(name, "§7.1 step 2", why, context(BOX_AT, bytes_, []), {"parameters": generic} if generic else None, reason)

    params("generic-parameter-without-key", "A parameter without bit 7 has no key.", [0, 0x80],
           [parameter("A", key=False), parameter("B")])
    params("generic-parameter-pack", "Kind 1 is a pack.", [0x81], [parameter("A", "pack")])
    params("generic-parameter-value", "Kind 2 is a value.", [0x82], [parameter("A", "value")])
    for byte, label in ((0x83, "kind-3"), (0xBF, "kind-63"), (0xC0, "bit-6")):
        params(f"generic-parameter-{label}", "The parameter byte is not one the table allows.", [0x80, byte],
               reason="generic:genericParameter")
    box("generic-empty", "§7.1, §12.1", "A context without parameters or requirements leaves the object out.",
        context(BOX_AT, []), None, extra=[(f"/types/{B}/traits", ["generic"])])
    for flag in (1 << bit for bit in range(3, 16)):
        box(f"generic-header-flag-{flag:x}", "§7.1", "A header flag outside 1, 2 and 4 is unknown.",
            context(BOX_AT, [0x80], flags=flag), reason="generic:genericFlags")
    box("generic-flags-before-parameters", "§7.1", "The header flags are checked before the parameters.",
        context(BOX_AT, [0xC0], flags=8), reason="generic:genericFlags")
    box("generic-flags-before-unmapped", "§7.1", "The header flags are checked before the parameters are read.",
        context(BOX_AT, [0x80], flags=8, counts=(0xFFFF, None)), reason="generic:genericFlags")
    box("generic-parameters-unmapped", "§3.1, §7.1", "A parameter count that does not fit is unmapped.",
        context(BOX_AT, [0x80], counts=(0xFFFF, None)), reason="generic:unmappedAddress")
    box("generic-unmapped-before-parameter-kind", "§3.1", "No parameter is read when the count does not fit.",
        context(BOX_AT, [0xC0], counts=(0xFFFF, None)), reason="generic:unmappedAddress")
    box("generic-requirements-unmapped", "§3.1, §7.1", "A requirement count that does not fit is unmapped.",
        context(BOX_AT, [0x80], counts=(None, 0xFFFF)), reason="generic:unmappedAddress")
    box("generic-parameter-before-requirements", "§7.1 steps 2 and 3", "A bad parameter is found before the requirements.",
        context(BOX_AT, [0xC0], counts=(None, 0xFFFF)), reason="generic:genericParameter")

    # -- requirements --------------------------------------------------------------------

    def one(name: str, rule: str, why: str, item: tuple, expected: dict, extra: list = ()) -> None:
        box(name, rule, why, context(BOX_AT, [0x80, 0x80], [item]), {"parameters": ab, "requirements": [expected]},
            extra=extra)

    x, q = a("x"), a("q")

    def kept(kind: str, reason: str, **keys) -> dict:
        return {"kind": kind, "subject": SUBJECT, "declined": reason, **keys}

    def conformance(reference: dict, text: str | None = None) -> dict:
        out = {"kind": "conformance", "subject": SUBJECT, "protocol": reference}
        if text:
            out["text"] = text
        return out

    one("requirement-protocol-through-slot", "§7.3 kind 0", "Bit 0 of the protocol word goes through a slot.",
        (0, x, (a("slot.shape"), 1)), conformance({**shape, "form": "indirect"}, "A: Demo.Shape"))
    one("requirement-protocol-imported", "§7.3 kind 0, §8.6", "The protocol is an imported symbol.",
        (0, x, (a("slot.hashable"), 1)), conformance(imported("$sSHMp", "protocol", "Swift.Hashable"), "A: Swift.Hashable"))
    one("requirement-protocol-is-a-struct", "§8.2 protocol position", "The context in a protocol position is not a protocol.",
        (0, x, (a("flat"), 0)),
        conformance({"form": "direct", "kind": "struct", "address": base.hex("flat"), "declined": "contextKind:17"}))
    one("requirement-protocol-imported-nominal", "§8.2 protocol position", "A nominal type symbol is no protocol.",
        (0, x, (a("slot.int"), 1)),
        conformance({"form": "indirect", "symbol": "$sSiMn", "declined": "importedSymbolKind", "kind": "nominal"}))
    one("requirement-protocol-null", "§4, §7.3 kind 0", "A null protocol word.", (0, x, 0),
        conformance({"declined": "nullReference"}))
    one("requirement-protocol-objc", "§7.3 kind 0", "Bit 1 marks an Objective-C protocol; no reference is kept.",
        (0x80, x, (a("shape"), 2)), kept("conformance", "objcProtocolReference", key=True),
        [(f"/types/{B}/generic/requirements/0/protocol", None)])
    one("requirement-same-type", "§7.3 kind 1", "The word points to the other type.", (1, x, (a("si"), 0)),
        {"kind": "sameType", "subject": SUBJECT, "type": SI, "text": "A == Swift.Int"})
    one("requirement-same-type-parameter", "§7.3 kind 1", "Both sides can be parameters.", (1, x, (a("q"), 0)),
        {"kind": "sameType", "subject": SUBJECT, "type": plain("q_", "B"), "text": "A == B"})
    one("requirement-same-type-null", "§5, §7.3", "A null type leaves the text out.", (1, x, 0),
        {"kind": "sameType", "subject": SUBJECT, "type": NULL_NAME})
    one("requirement-subject-null", "§5, §7.3", "A null subject leaves the text out.", (1, None, (a("si"), 0)),
        {"kind": "sameType", "subject": NULL_NAME, "type": SI})
    one("requirement-superclass", "§7.3 kind 2", "A superclass requirement.", (2, x, (a("nsobject"), 0)),
        {"kind": "superclass", "subject": SUBJECT, "type": plain("So8NSObjectC", "__C.NSObject"), "text": "A: __C.NSObject"})
    one("requirement-same-conformance", "§7.3 kind 3", "Kind 3 is named and declined.", (3, x, 0),
        kept("sameConformance", "sameConformance"))
    one("requirement-same-shape", "§7.3 kind 4", "A same-shape requirement.", (0x24, x, (q, 0)),
        {"kind": "sameShape", "subject": SUBJECT, "type": plain("q_", "B"), "pack": True, "text": "A.shape == B.shape"})
    for value, names, text in ((1, ["Copyable"], "A: ~Swift.Copyable"), (2, ["Escapable"], "A: ~Swift.Escapable"),
                               (3, ["Copyable", "Escapable"], "A: ~Swift.Copyable, A: ~Swift.Escapable")):
        one(f"requirement-inverted-set-{value}", "§7.3 kind 5", "The set names the protocols the subject need not conform to.",
            (5, x, value << 16), {"kind": "invertedProtocols", "subject": SUBJECT, "protocols": names, "text": text})
    for word, label in ((0x0001FFFF, "index-ffff"), (0, "set-0"), (4 << 16, "set-4"), (0x8001 << 16, "set-bit-15")):
        one(f"requirement-inverted-{label}", "§7.3 kind 5", "The index or the set is not allowed.", (5, x, word),
            kept("invertedProtocols", "invertedProtocols"))
    one("requirement-layout-class", "§7.3 kind 31", "Layout 0 is a class.", (31, x, 0),
        {"kind": "layout", "subject": SUBJECT, "layout": "AnyObject", "text": "A: AnyObject"})
    one("requirement-layout-other", "§7.3 kind 31", "Another layout is not named.", (31, x, 1), kept("layout", "layoutKind"))
    for bits, key in ((0x20, "pack"), (0x80, "key"), (0x100, "value")):
        one(f"requirement-flag-{key}", "§7.3 flags", "Each named bit gives its key.", (1 | bits, x, (a("si"), 0)),
            {"kind": "sameType", "subject": SUBJECT, "type": SI, key: True, "text": "A == Swift.Int"})
    for bits in (0x40, *(1 << bit for bit in range(9, 32))):
        one(f"requirement-flag-{bits:x}", "§7.3 flags", "Another bit leaves only the reason.", (bits, x, (a("shape"), 0)),
            {"declined": "requirementFlags"})
    for kind in (6, 30):
        one(f"requirement-kind-{kind}", "§7.3", "A kind that is not in the table leaves only the reason.", (0x80 | kind, x, 0),
            {"declined": f"requirementKind:{kind}"})
    one("requirement-flags-before-kind", "§7.3", "An unknown bit is reported before an unknown kind.", (0x46, x, 0),
        {"declined": "requirementFlags"})
    box("requirement-declined-stays-in-list", "§7.1", "A declined requirement stays, and the next one is read.",
        context(BOX_AT, [0x80, 0x80], [(3, x, 0), usual]),
        {"parameters": ab, "requirements": [kept("sameConformance", "sameConformance"), shaped]})

    # -- packs, conditional protocols and values ----------------------------------------

    def cond(name: str, why: str, conditions: tuple, protocols: list | None) -> None:
        written = context(BOX_AT, [0x80, 0x80], [usual], flags=2, conditions=conditions)
        expected = {**box_generic, "conditionalProtocols": protocols} if protocols else None
        box(name, "§7.1 step 5", why, written, expected, None if protocols else "generic:invertedProtocols")

    cond("generic-conditional-no-requirement", "A set with one bit and no requirement.", (1, [0], 0), ["Copyable"])
    cond("generic-conditional-one-requirement", "A set with one requirement.", (2, [1], 1), ["Escapable"])
    cond("generic-conditional-two-requirements", "Two bits and two cumulative counts.", (3, [1, 2], 2), ["Copyable", "Escapable"])
    cond("generic-conditional-counts-equal", "An equal count adds nothing and is allowed.", (3, [1, 1], 1),
         ["Copyable", "Escapable"])
    cond("generic-conditional-counts-fall", "A count below the one before it.", (3, [2, 1], 2), None)
    cond("generic-conditional-set-0", "An empty set is declined.", (0, [], 0), None)
    cond("generic-conditional-set-4", "A bit above 1 is declined.", (4, [0], 0), None)
    cond("generic-conditional-set-bit-15", "The highest bit is declined too.", (0x8001, [0, 0], 0), None)
    cond("generic-conditional-stepped-over", "Its requirements are only stepped over and need not be mapped.",
         (1, [0xFFFF], 0), ["Copyable"])
    box("generic-pack-records-stepped-over", "§7.1 step 4", "Pack records are stepped over and need not be mapped.",
        context(BOX_AT, [0x81], flags=1, packs=(0xFFFF, 0)), {"parameters": [parameter("A", "pack")]})
    box("generic-values-stepped-over", "§7.1 step 6", "Value records are stepped over and need not be mapped.",
        context(BOX_AT, [0x82], flags=4, values=0x7FFFFFFF), {"parameters": [parameter("A", "value")]})

    full = context(BOX_AT, [0x81, 0x82], [usual], flags=7, packs=(2, 2), conditions=(3, [1, 2], 2), values=3)
    full_generic = {"parameters": [parameter("A", "pack"), parameter("B", "value")], "requirements": [shaped],
                    "conditionalProtocols": ["Copyable", "Escapable"]}
    box("generic-all-parts-then-set", "§7.1, §7.4", "Every part is stepped over exactly, so the set after them is found.",
        full + bytes(-len(full) % 4) + u16(1), full_generic, flags=0xF1,
        extra=[(f"/types/{B}/traits", ["generic", "noncopyable"])])
    for name, written in (("conditions", context(BOX_AT, [0x80], flags=2, conditions=(1, [0xFFFF], 0))),
                          ("packs", context(BOX_AT, [0x80], flags=1, packs=(0xFFFF, 0))),
                          ("values", context(BOX_AT, [0x80], flags=4, values=0x7FFFFFFF))):
        expected = {"parameters": parameters("A")}
        if name == "conditions":
            expected["conditionalProtocols"] = ["Copyable"]
        box(f"generic-set-after-unmapped-{name}", "§3.1, §7.4", "The set after a part that does not fit is not mapped.",
            written, expected, "trailing:unmappedAddress", flags=0xF1, extra=[(f"/types/{B}/traits", ["generic"])])

    # -- what follows the generic context ------------------------------------------------

    normal = context(BOX_AT, [0x80, 0x80], [usual])  # 24 bytes, so the set is at +60
    short = context(BOX_AT, [0x80] * 3)  # 8 + 3 and padding, no requirement: 12 bytes

    def tail(name: str, rule: str, why: str, bits: int, at: int, value: int, traits: list, reason: str | None = None,
             written: bytes = normal, generic: dict = box_generic) -> None:
        word = 0xF1 | bits << 16
        data = written + bytes(at - len(written)) + u16(value)
        box(name, rule, why, data, generic, reason, [(f"/types/{B}/traits", traits)], word)

    tail("generic-set", "§7.4", "The set follows the generic context.", 0, 24, 3, ["generic", "noncopyable", "nonescapable"])
    tail("generic-set-without-requirements", "§7.1 step 3, §7.4", "The requirements start at a multiple of 4 even when none.",
         0, 12, 1, ["generic", "noncopyable"], written=short, generic={"parameters": parameters("A", "B", "C")})
    tail("generic-set-bad", "§7.4 step 3", "A set of zero is declined, and the generic context stays.", 0, 24, 0, ["generic"],
         "trailing:invertedProtocols")
    tail("generic-set-after-foreign-initialization", "§7.4 step 1", "Four bytes are stepped over after the context.", 0x2, 28, 1,
         ["foreignInitialization", "generic", "noncopyable"])
    tail("generic-set-after-singleton-initialization", "§7.4 step 1", "Twelve bytes are stepped over after the context.", 0x1,
         36, 2, ["generic", "nonescapable", "singletonInitialization"])
    tail("generic-prespecialized", "§7.4 step 2", "A prespecialized type is read no further.", 0x8, 24, 1,
         ["generic", "prespecialized"], "trailing:prespecialized")
    tail("generic-prespecialized-before-set", "§7.4 steps 2 and 3", "Prespecialization is reported before a bad set.", 0x8, 24, 0,
         ["generic", "prespecialized"], "trailing:prespecialized")
    box("generic-prespecialized-without-set", "§7 bit 3", "Without the context flag bit 3 is only a trait.", normal, box_generic,
        extra=[(f"/types/{B}/traits", ["generic", "prespecialized"])], flags=0x800D1)
    box("generic-failure-stops-trailing", "§7.1", "After a failed generic context nothing more is read.",
        context(BOX_AT, [0xC0]) + u16(1), reason="generic:genericParameter", flags=0xF1,
        extra=[(f"/types/{B}/traits", ["generic"])])
    box("generic-unrecognized-type-flag", "§7", "With an unknown kind-specific bit the generic context is not read.",
        normal, reason="trailing:unrecognizedFlags", flags=0x2000D1,
        extra=[(f"/types/{B}/traits", ["generic"]), (f"/types/{B}/unrecognizedFlags", 0x200000)])

    # -- names of parameters --------------------------------------------------------------

    many = context(BOX_AT, [0x80] * 53)
    box("generic-parameter-letters", "§7.2", "Index 25 is Z, 26 AB, 27 BB and 52 AC.", many,
        {"parameters": parameters(*[letters(index) for index in range(53)])})

    def counted(label: str, params_at: int, count: int) -> tuple[int, str]:
        return base.at(a(label) + params_at, context(a(label) + params_at, [0x80] * count))

    def names(label: str, index: int, expected: list | None) -> list:
        return under(f"/types/{index}", generic={"parameters": parameters(*expected)} if expected else None,
                     declined=None if expected else ["generic:genericParameter"])

    def chain(name: str, why: str, edits: list, values: list, rule: str = "§7.2") -> None:
        case(name, base, rule, why, values + [("/sections/0/read", 8)], edits)

    chain("generic-names-count-equal", "A count equal to the total adds no parameter.", [counted("inner", 36, 2)],
          names("inner", INNER, ["A", "B"]))
    chain("generic-names-count-below", "A count below the total is declined.", [counted("inner", 36, 1)],
          names("inner", INNER, None) + [(f"/types/{B}/generic", box_generic), (f"/types/{INNER}/name", "Demo.Box.Inner")])
    chain("generic-names-two-new", "The new parameters of a depth start at index 0.", [counted("inner", 36, 4)],
          names("inner", INNER, ["A", "B", "A1", "B1"]))
    chain("generic-names-third-depth", "Index 1 at depth 2 is B2.", [counted("local", 36, 5)],
          names("local", LOCAL, ["A", "B", "A1", "A2", "B2"]))
    chain("generic-names-outer-not-generic", "A context that is not generic starts no depth.", [base.word("box", 0, 0x51)],
          names("inner", INNER, ["A", "B", "C"]) + names("local", LOCAL, ["A", "B", "C", "A1"]) + [(f"/types/{B}/generic", None)])
    chain("generic-names-anonymous-not-generic", "A plain anonymous context starts no depth.", [base.word("anonymous", 0, 2)],
          names("local", LOCAL, ["A", "B", "A1", "B1"]))
    chain("generic-names-anonymous-below", "An anonymous context with fewer parameters than the total.",
          [counted("anonymous", 8, 1)], names("local", LOCAL, None) + [(f"/types/{INNER}/declined", None)])
    chain("generic-own-failure-before-names", "The type's own header is checked before its names.",
          [base.at(a("inner") + 36, context(a("inner") + 36, [0x80], flags=8))],
          [(f"/types/{INNER}/declined", ["generic:genericFlags"]), (f"/types/{B}/generic", box_generic)], "§7.1, §7.2")
    end = END - 8
    chain("generic-outer-header-unmapped", "The header of an outer generic context is not mapped.",
          [base.at(end, u32(0x82) + rel(end + 4, a("module"))), base.point("inner", 4, end)],
          under(f"/types/{INNER}", declined=["generic:unmappedAddress"], generic=None, name="Demo.Inner", private=True)
          + [(f"/types/{B}/generic", box_generic)])

    # An extended type that is imported as a module, or not, decides whether names are formed.
    chain("generic-names-imported-type-parent", "Below an imported type no count is checked and no name is given.",
          [counted("imp", 36, 3)], [(f"/types/{IMP}/generic/parameters", [parameter(None)] * 3), (f"/types/{IMP}/declined", None)])
    chain("generic-names-imported-module-parent", "An imported module hides nothing.", [counted("impmod", 36, 3)],
          names("impmod", IMPMOD, ["A", "B", "C"]))

    def extension(name: str, why: str, mangled: tuple, ext_params: int, inner_params: int, expected: list | None,
                  type_name: str, requirements: list = ()) -> None:
        at = a("extended")
        written = b""
        for part in mangled:
            if isinstance(part, str):
                written += part.encode()
            else:
                written += b"\x01" + rel(at + len(written) + 1, a(part[0]))
        chain(name, why,
              [base.at(at, written + b"\0"), base.at(a("ext") + 12, context(a("ext") + 12, [0x80] * ext_params, requirements)),
               counted("inext", 36, inner_params)],
              names("inext", INEXT, expected) + [(f"/types/{INEXT}/name", type_name)])

    plain_name = "(extension in Demo):Demo.Box.InExt"
    nested_name = "(extension in Demo):Demo.Box.Inner.InExt"
    extension("generic-extension-two-lists", "Two lists of one are two depths.", (("inner",), "yx_qd__G"), 2, 3,
              ["A", "A1", "A2"], nested_name)
    extension("generic-extension-empty-list", "An empty list starts no depth.", (("inner",), "yxq__G"), 2, 3, ["A", "B", "A1"],
              nested_name)
    extension("generic-extension-optional", "Optional is one list of one.", ("xSg",), 1, 2, ["A", "A1"],
              "(extension in Demo):Swift.Optional.InExt")
    extension("generic-extension-protocol", "For x all parameters are one depth.", ("x",), 1, 2, ["A", "A1"],
              "(extension in Demo):Demo.Shape.InExt", [usual])
    extension("generic-extension-protocol-two", "For x the parameters are one depth however many they are.", ("x",), 2, 3,
              ["A", "B", "A1"], "(extension in Demo):Demo.Shape.InExt", [usual])
    extension("generic-extension-sum-below", "The lists hold more parameters than the extension.", (("box",), "yxq_G"), 1, 3,
              None, plain_name)
    extension("generic-extension-sum-above", "The lists hold fewer parameters than the extension.", (("box",), "yxq_G"), 3, 4,
              None, plain_name)
    extension("generic-extension-no-arguments", "A type without arguments gives no depth for the parameters.", (("flat",),), 2, 3,
              None, "(extension in Demo):Demo.Flat.InExt")

    # -- the end of the mapped bytes -------------------------------------------------------

    def last(name: str, rule: str, why: str, size: int, written_of, generic: dict | None, reason: str | None) -> None:
        start = END - size
        header = start + 36
        case(name, base, rule, why,
             [("/types/7/address", hexa(start)), ("/types/7/generic", generic),
              ("/types/7/declined", [reason] if reason else None), ("/types/7/name", "Demo.Box")],
             [base.at(start, struct_bytes(start, base, 0xD1, name="name.box") + bytes(8) + written_of(header)),
              base.point("rec.impmod", 0, start)])

    last("generic-header-unmapped", "§7.1", "The header starts where the mapped bytes end.", 36,
         lambda at: b"", None, "generic:unmappedAddress")
    last("generic-parameters-end-the-mapping", "§7.1", "Four parameters end exactly where the mapped bytes end.", 48,
         lambda at: context(at, [0x80] * 4), {"parameters": parameters("A", "B", "C", "D")}, None)
    last("generic-one-parameter-too-many", "§7.1", "The fifth parameter is not mapped.", 48,
         lambda at: context(at, [0x80] * 4, counts=(5, None)), None, "generic:unmappedAddress")
    last("generic-set-of-conditions-unmapped", "§7.1 step 5", "The set of conditional protocols is not mapped.", 48,
         lambda at: context(at, [0x80] * 4, flags=2), None, "generic:unmappedAddress")
    last("generic-conditional-count-ends-the-mapping", "§7.1 step 5", "The set and its one count are the last four bytes.", 48,
         lambda at: context(at, [], flags=2, conditions=(1, [0], 0)), {"conditionalProtocols": ["Copyable"]}, None)
    last("generic-conditional-count-unmapped", "§7.1 step 5", "The second count is not mapped.", 48,
         lambda at: context(at, [], flags=2, conditions=(3, [0], 0)), None, "generic:unmappedAddress")


def letters(index: int) -> str:
    """The name of a parameter at depth 0, as §7.2 spells it."""
    out = chr(65 + index % 26)
    while index // 26:
        index //= 26
        out += chr(65 + index % 26)
    return out


# ================================================================ type references


def references_base() -> Base:
    parts = Parts("types", "fieldmd")
    parts.string("field.value", "value")
    parts.string("name.objcclass", "NSString")
    parts.mangled("extended", (1, "point"))
    parts.mangled("to.holder", (1, "holder"))
    parts.mangled("field.type", (1, "point"), spare=40)
    parts.mangled("objc.one", "So9NSCopying_p", spare=24)
    parts.mangled("existential", "4Demo6Source_pSi7ElementRts_XP", spare=8)
    parts.mangled("existential.general", "4Demo6Source_px7ElementRts_XP")
    parts.struct("holder", "Holder", fields="fd.holder", count=1)
    parts.struct("point", "Point", spare=0)
    parts.enum("choice", "Choice", spare=0)
    parts.klass("node", "Node", spare=0)
    parts.protocol("shape", "Shape")
    parts.context("anonymous", 2, "module")
    parts.context("ext", 1, "module").rel("extended")
    parts.context("opaque", 4, "module")
    parts.context("kind5", 5, "module")
    parts.context("flagged", 0x151, "module").rel("name.point").rel(None).rel(None).u32(0, 0)
    parts.struct("unnamed", "", spare=0)
    parts.const.align(4).label("objc").u32(0).rel("objc.one")
    parts.const.align(4).label("existential.shape").u32(0, 0).rel("existential").u16(0, 0, 0, 0)
    parts.const.align(4).label("general.shape").u32(0, 0x100).rel("existential.general").u16(0, 0, 0, 0).u16(1, 0, 0, 0)
    parts.descriptor("fd.holder", 0, [(2, "field.type", "field.value")], type="to.holder")
    parts.tables["types"].label("rec.holder").rel("holder")
    got = parts.got
    got.label("slot.point").rebase("point")
    got.label("slot.module").rebase("module")
    got.label("slot.int").bind("_$sSiMn")
    got.label("slot.hashable").bind("_$sSHMp")
    got.label("slot.opaque").bind("_$s4Demo4makeQryFQOMQ")
    got.label("slot.imported.module").bind("_$s4DemoMXM")
    got.label("slot.objc").bind("_OBJC_CLASS_$_NSObject")
    got.label("slot.raw").u64(0)
    return parts.build("synthetic-records-refs")


def reference_cases() -> None:
    base = references_base()
    a = base.addr
    FIELD = "/types/0/fields/0/type"
    START = a("field.type")

    def name_bytes(parts: tuple, at: int = START) -> bytes:
        """A mangled name; a tuple is (control byte, target address or None for a zero word)."""
        out = b""
        for part in parts:
            if isinstance(part, str):
                out += part.encode("latin-1")
            else:
                out += bytes([part[0]]) + rel(at + len(out) + 1, part[1])
        return out + b"\0"

    def field(name: str, rule: str, why: str, parts: tuple, expected: dict, edits: list = ()) -> None:
        case(name, base, rule, why,
             [(FIELD, expected), ("/types/0/fields/0/name", "value"), ("/types/0/fieldMetadata", "read"),
              ("/types/0/declined", None),
              ("/typeReferences/total", 1), ("/typeReferences/read", 1 if "text" in expected else 0)],
             [base.at(START, name_bytes(parts)), *edits])

    def good(name: str, why: str, byte: int, target: int, reference: dict, text: str, tail: str = "", edits: list = ()) -> None:
        field(name, "§8.2", why, ((byte, target), tail), one_reference(reference, text, "_____" + tail), edits)

    def bad(name: str, why: str, byte: int, target: int | None, reason: str, keys: dict, rule: str = "§8.2",
            edits: list = (), tail: str = "") -> None:
        field(name, rule, why, ((byte, target), tail),
              {"mangled": "_____" + tail, "references": [{**keys, "declined": reason}], "declined": f"reference:{reason}"}, edits)

    point = local(base, "point", "struct", "Demo.Point")

    def seen(label: str, kind: str | None = None, form: str = "direct") -> dict:
        out = {"form": form, "address": base.hex(label)}
        if kind:
            out["kind"] = kind
        return out

    case("reference-base", base, "§8.2", "A direct reference to a struct.",
         [(FIELD, one_reference(point, "Demo.Point")), ("/typeReferences", {"read": 1, "total": 1})])
    good("reference-enum", "A reference to an enum.", 1, a("choice"), local(base, "choice", "enum", "Demo.Choice"), "Demo.Choice")
    good("reference-class", "A reference to a class.", 1, a("node"), local(base, "node", "class", "Demo.Node"), "Demo.Node")
    good("reference-protocol", "A protocol as the one member of an existential.", 1, a("shape"),
         local(base, "shape", "protocol", "Demo.Shape"), "Demo.Shape", "_p")
    field("reference-opaque", "§8.2", "An opaque type with no argument.", ((1, a("opaque")), "yQo_"),
          one_reference(local(base, "opaque", "opaqueType", "<<opaque return type in Demo>>"),
                        "<<opaque return type in Demo>>.0", "_____yQo_"))
    bad("reference-null", "A reference word of zero.", 1, None, "nullReference", {})
    for label, kind, number in (("module", "module", 0), ("ext", "extension", 1), ("anonymous", "anonymous", 2)):
        bad(f"reference-to-{kind}", "The context has a full name but is no type.", 1, a(label), f"contextKind:{number}",
            seen(label, kind))
    bad("reference-context-kind-5", "The context kind is not in the table, so none is recorded.", 1, a("kind5"), "contextKind:5",
        seen("kind5"))
    bad("reference-context-flags", "Bits 8 to 15 of the context flags are set.", 1, a("flagged"), "contextFlags",
        seen("flagged", "struct"), "§6 step 3")
    bad("reference-empty-name", "The context has an empty name.", 1, a("unnamed"), "emptyName", seen("unnamed", "struct"),
        "§6 step 5")
    bad("reference-misaligned", "A misaligned context has no address and no kind.", 1, a("point") + 2, "misalignedAddress",
        {"form": "direct"})
    bad("reference-unmapped", "A context that is not mapped has no address and no kind.", 1, END, "unmappedAddress",
        {"form": "direct"})
    end = END - 8
    bad("reference-fixed-part-unmapped", "The first 8 bytes are mapped and the fixed part is not.", 1, end, "unmappedAddress",
        {"form": "direct", "kind": "struct", "address": hexa(end)}, "§6 step 4",
        [base.at(end, u32(0x51) + rel(end + 4, a("module")))])
    for byte in (3, 8, 0x0D, 0x17):
        field(f"reference-control-{byte}", "§8.2", "A control byte that is not in the table.", ((byte, a("point")),),
              {"mangled": "_____", "references": [{"declined": f"symbolicReference:{byte}"}],
               "declined": f"reference:symbolicReference:{byte}"})
    bad("reference-control-and-null", "A zero word is reported before the control byte.", 3, None, "nullReference", {})

    # -- through a pointer slot -----------------------------------------------------------

    good("reference-indirect", "A slot that holds a local address.", 2, a("slot.point"),
         local(base, "point", "struct", "Demo.Point", "indirect"), "Demo.Point")
    good("reference-imported-nominal", "An imported nominal type.", 2, a("slot.int"),
         imported("$sSiMn", "nominal", "Swift.Int"), "Swift.Int")
    good("reference-imported-protocol", "An imported protocol.", 2, a("slot.hashable"),
         imported("$sSHMp", "protocol", "Swift.Hashable"), "Swift.Hashable", "_p")
    good("reference-imported-opaque", "An imported opaque type.", 2, a("slot.opaque"),
         imported("$s4Demo4makeQryFQOMQ", "opaqueType", "<<opaque return type of $s4Demo4makeQryFQOMQ>>"),
         "<<opaque return type of $s4Demo4makeQryFQOMQ>>.0", "yQo_")
    field("reference-imported-objc-class", "§8.6", "A symbol that is not a Swift context.", ((2, a("slot.objc")),),
          {"mangled": "_____",
           "references": [{"form": "indirect", "symbol": "OBJC_CLASS_$_NSObject", "declined": "importedSymbolKind"}],
           "declined": "reference:importedSymbolKind"})
    case("reference-imported-module", base, "§8.6", "A module symbol cannot stand in a mangled name.",
         [(f"{FIELD}/declined", "reference:importedSymbolKind"), (f"{FIELD}/references/0/declined", "importedSymbolKind"),
          (f"{FIELD}/references/0/symbol", "$s4DemoMXM"), (f"{FIELD}/references/0/form", "indirect"),
          (f"{FIELD}/references/0/name", None), (f"{FIELD}/references/0/address", None)],
         [base.at(START, name_bytes(((2, a("slot.imported.module")),)))])
    bad("reference-indirect-to-module", "A slot that leads to a module.", 2, a("slot.module"), "contextKind:0",
        seen("module", "module", "indirect"))
    bad("reference-slot-not-a-fixup", "A slot that no chain reaches.", 2, a("slot.raw"), "slotNotAFixup", {"form": "indirect"})
    bad("reference-slot-misaligned", "A slot that is not at a multiple of 4.", 2, a("slot.point") + 2, "misalignedAddress",
        {"form": "indirect"}, "§4.1")
    bad("reference-slot-unmapped", "A slot that is not mapped.", 2, END, "unmappedAddress", {"form": "indirect"}, "§4.1")
    bad("reference-slot-without-fixups", "No chained fixups.", 2, a("slot.point"), "noChainedFixups", {"form": "indirect"},
        "§4.1", [base.without_fixups()])
    bad("reference-slot-null", "A zero word of an indirect reference.", 2, None, "nullReference", {})

    # -- accessor functions ----------------------------------------------------------------

    field("reference-accessor", "§8.2 0x09", "The function is recorded and the program fails there.", ((9, a("code")),),
          {"mangled": "_____", "references": [{"form": "direct", "kind": "accessor", "address": base.hex("code")}],
           "declined": "accessorReference"})
    field("reference-accessor-unmapped", "§8.2 0x09", "The function address is not mapped.", ((9, END),),
          {"mangled": "_____", "references": [{"form": "direct", "kind": "accessor", "declined": "unmappedAddress"}],
           "declined": "reference:unmappedAddress"})

    # -- Objective-C protocol records ------------------------------------------------------

    objc = {"form": "direct", "kind": "objcProtocol", "address": base.hex("objc"), "name": "__C.NSCopying"}
    good("reference-objc-protocol", "The record names one protocol.", 0x0C, a("objc"), objc, "__C.NSCopying", "_p")

    def objc_bad(name: str, why: str, edits: list) -> None:
        bad(name, why, 0x0C, a("objc"), "objcProtocolReference", {"form": "direct", "kind": "objcProtocol", "address": base.hex("objc")},
            edits=edits, tail="_p")

    def inner(label: str, parts: tuple) -> list:
        return [base.at(a(label), name_bytes(parts, a(label)))]

    objc_bad("reference-objc-two-protocols", "The value is an existential of two protocols.",
             inner("objc.one", ("So9NSCopying_So8NSCodingp",)))
    objc_bad("reference-objc-no-protocol", "The value is Any.", inner("objc.one", ("yp",)))
    objc_bad("reference-objc-not-existential", "The value is no existential.", inner("objc.one", ("Si",)))
    objc_bad("reference-objc-with-reference", "The name may hold no reference.", inner("objc.one", ((1, a("shape")), "_p")))
    objc_bad("reference-objc-name-null", "The second word is null.", [base.word("objc", 4, 0)])
    bad("reference-objc-misaligned", "The record is not at a multiple of 4.", 0x0C, a("objc") + 2, "misalignedAddress",
        {"form": "direct", "kind": "objcProtocol"})
    bad("reference-objc-unmapped", "The record is not mapped.", 0x0C, END, "unmappedAddress",
        {"form": "direct", "kind": "objcProtocol"})

    # -- existential shapes ----------------------------------------------------------------

    def shape_keys(label: str = "existential.shape") -> dict:
        return {"form": "direct", "kind": "existentialShape", "address": base.hex(label)}

    bad("reference-shape-simple", "The non-unique shape 0x0a is not read.", 0x0A, a("existential.shape"), "existentialShape",
        shape_keys())

    def shape(name: str, why: str, edits: list, accepted: bool, reason: str = "existentialShape", label: str = "existential.shape",
              tail: str = "Xj", arguments: str = "") -> None:
        mangled = "_____" + arguments + tail
        values = [(f"{FIELD}/mangled", mangled), (f"{FIELD}/references/0/kind", "existentialShape"),
                  (f"{FIELD}/references/0/form", "direct"), (f"{FIELD}/references/0/address", base.hex(label)),
                  (f"{FIELD}/references/0/declined", None if accepted else reason),
                  (f"{FIELD}/declined", None if accepted else f"reference:{reason}")]
        case(name, base, "§8.2 existential shape", why, values,
             [base.at(START, name_bytes(((0x0B, a(label)), arguments + tail))), *edits])

    shape("reference-shape-accepted", "A shape without a generalization signature takes no argument.", [], True)
    for value in (1, 2, 0x200, 0x800, 0x1000):
        shape(f"reference-shape-flags-{value:x}", "These flags are allowed.", [base.word("existential.shape", 4, value)], True)
    for value in (3, 0xFF, 0x400, 0x2000, 0x80000000):
        shape(f"reference-shape-flags-{value:x}", "These flags are not allowed.", [base.word("existential.shape", 4, value)], False)
    shape("reference-shape-metatype", "An existential metatype of a constrained existential is allowed.",
          [base.at(a("existential"), b"4Demo6Source_pSi7ElementRts_XPXp\0")], True)
    for label, value, why in (("plain-metatype", b"4Demo6Source_pSi7ElementRts_XPm\0", "A plain metatype is not allowed."),
                              ("not-constrained", b"Si\0", "The type is no constrained existential."),
                              ("parameter-past-count", b"4Demo6Source_px7ElementRts_XP\0", "Parameter 0 with a count of 0."),
                              ("deeper-parameter", b"4Demo6Source_pqd__7ElementRts_XP\0", "A parameter of depth 1.")):
        shape(f"reference-shape-{label}", why, [base.at(a("existential"), value)], False)
    shape("reference-shape-with-reference", "The existential type may hold no reference.",
          [base.at(a("existential"), name_bytes(((1, a("shape")), "_pSi7ElementRts_XP"), a("existential")))], False)
    shape("reference-shape-generalized", "One generalization parameter takes one argument.", [], True, label="general.shape",
          arguments="Si")
    for label, arguments in (("too-few", ""), ("too-many", "SiSi")):
        mangled = "_____" + arguments + "Xj"
        case(f"reference-shape-arguments-{label}", base, "§8.4 Xj", "The number of arguments is not the parameter count.",
             [(f"{FIELD}/mangled", mangled), (f"{FIELD}/declined", "existentialShape"),
              (f"{FIELD}/references/0/declined", None), (f"{FIELD}/references/0/kind", "existentialShape")],
             [base.at(START, name_bytes(((0x0B, a("general.shape")), arguments + "Xj")))])
    bad("reference-shape-misaligned", "The record is not at a multiple of 4.", 0x0B, a("existential.shape") + 2,
        "misalignedAddress", {"form": "direct", "kind": "existentialShape"})
    bad("reference-shape-unmapped", "The first 12 bytes are not mapped.", 0x0B, END - 8, "unmappedAddress",
        {"form": "direct", "kind": "existentialShape"})
    end = END - 12
    bad("reference-shape-header-unmapped", "The signature header after the first 12 bytes is not mapped.", 0x0B, end,
        "unmappedAddress", {"form": "direct", "kind": "existentialShape", "address": hexa(end)},
        edits=[base.at(end, u32(0, 0) + rel(end + 8, a("existential")))], tail="Xj")

    # -- order --------------------------------------------------------------------------------

    dead = {"form": "direct", "address": base.hex("module"), "kind": "module", "declined": "contextKind:0"}
    field("reference-order-program-first", "§8.1", "An unknown operator before the reference is the first failure.",
          ("w", (1, a("module"))), {"mangled": "w_____", "references": [dead], "declined": "unsupportedOperator:w"})
    field("reference-order-reference-first", "§8.1", "A declined reference before an unknown operator is the first failure.",
          ((1, a("module")), "w"), {"mangled": "_____w", "references": [dead], "declined": "reference:contextKind:0"})
    field("reference-order-all-resolved", "§8.1", "Every reference is resolved, also after the one that fails.",
          ((1, a("module")), (1, a("point")), "t"),
          {"mangled": "__________t", "references": [dead, point], "declined": "reference:contextKind:0"})
    field("reference-order-scan-first", "§5, §8.1", "The name is scanned before any reference is resolved.",
          ((1, a("module")), " "), {"declined": "invalidMangledByte"})


# ================================================================ protocols and conformances


def protocols_base() -> Base:
    parts = Parts("protos", "proto", "types")
    parts.string("name.objcclass", "NSString")
    parts.string("names", "Element", spare=24)
    parts.mangled("x", "x")
    parts.mangled("si", "Si")
    parts.mangled("actor", "ScM")
    parts.typeref.align(2)  # bit 0 of a default's target says that it is a type name
    parts.mangled("default", "Si")
    parts.const.align(4).label("witness").u32(0)
    parts.struct("point", "Point", spare=0)
    parts.protocol("base", "Base")
    const = parts.protocol("shape", "Shape", signature=1, requirements=4, names="names")
    const.u32(0x80).rel("x").rel("base")
    const.u32(0).rel(None)
    const.u32(7).rel(None)
    const.u32(0x11).rel("code")
    const.u32(0x13).rel(None)
    const.raw(bytes(64))
    const.align(4).label("main").rel("shape").rel("point").rel("witness").u32(0).raw(bytes(96))
    const.align(4).label("other").rel("slot.hashable", 1).rel("slot.int").rel(None).u32(8)
    for label in ("base", "shape"):
        parts.tables["protos"].label(f"rec.{label}").rel(label)
    for label in ("main", "other"):
        parts.tables["proto"].label(f"rec.{label}").rel(label)
    parts.tables["types"].label("rec.point").rel("point")
    got = parts.got
    got.label("slot.shape").rebase("shape")
    got.label("slot.point").rebase("point")
    got.label("slot.module").rebase("module")
    got.label("slot.hashable").bind("_$sSHMp")
    got.label("slot.int").bind("_$sSiMn")
    got.label("slot.mxm").bind("_$s5OtherMXM")
    got.label("slot.mxe").bind("_$s5OtherMXE")
    got.label("slot.mxx").bind("_$s5OtherMXX")
    got.label("slot.raw").u64(0)
    base = parts.build("synthetic-records-protocols")
    if base.addr("default") % 2 or base.addr("code") % 2:
        raise ValueError("synthetic-records-protocols: default targets must be even")
    return base


def protocol_cases() -> None:
    base = protocols_base()
    a = base.addr
    shape_at = a("shape")
    REQUIREMENTS = shape_at + 24 + 12  # after the fixed part and one signature entry
    base_reference = local(base, "base", "protocol", "Demo.Base")
    signature = [{"kind": "conformance", "subject": SUBJECT, "protocol": base_reference, "key": True, "text": "A: Demo.Base"}]
    requirements = [{"index": 0, "kind": "baseProtocol"}, {"index": 1, "kind": "associatedType", "associatedType": "Element"},
                    {"index": 2, "kind": "method", "instance": True, "default": base.hex("code")},
                    {"index": 3, "kind": "getter", "instance": True}]
    shape = {"address": base.hex("shape"), "name": "Demo.Shape", "module": "Demo", "flags": 0x10043,
             "associatedTypes": ["Element"], "requirementSignature": signature, "requirements": requirements}
    plain_protocol = {"address": base.hex("base"), "name": "Demo.Base", "module": "Demo", "flags": 0x10043}

    case("protocol-base", base, "§9", "Two protocols, one without requirements.",
         [("/protocols/0", plain_protocol), ("/protocols/1", shape), ("/protocols/2", None),
          ("/sections/1", {"address": base.hex("rec.base"), "bytes": 8, "name": "__swift5_protos", "read": 2, "records": 2}),
          ("/typeReferences", {"read": 1, "total": 1})])

    # -- records ---------------------------------------------------------------------------

    def record(name: str, rule: str, why: str, target: int | None, bits: int, reason: str, edits: list = ()) -> None:
        case(name, base, rule, why,
             under("/sections/1", records=2, read=1, declined={reason: 1})
             + [("/protocols/0/name", "Demo.Shape"), ("/protocols/1", None)],
             [base.point("rec.base", 0, target, bits), *edits])

    record("protocol-record-null", "§9 step 1", "A record word of zero.", None, 0, "nullReference")
    record("protocol-record-bit-1", "§9 step 2", "Bit 1 of a protocol record is not used.", a("base"), 2, "protocolRecordBit")
    record("protocol-record-bit-before-slot", "§9 steps 2 and 3", "Bit 1 is reported before the slot is read.",
           a("slot.hashable"), 3, "protocolRecordBit")
    record("protocol-record-imported", "§9 step 3", "A slot bound to a symbol.", a("slot.hashable"), 1, "importedProtocolRecord")
    record("protocol-record-slot-not-a-fixup", "§9 step 3", "A slot that no chain reaches.", a("slot.raw"), 1, "slotNotAFixup")
    record("protocol-record-slot-unmapped", "§9 step 3", "A slot that is not mapped.", END, 1, "unmappedAddress")
    record("protocol-record-unmapped", "§9 step 5", "A descriptor that is not mapped.", END, 0, "unmappedAddress")
    record("protocol-record-to-module", "§9 step 6", "A record that names a module.", a("module"), 0, "contextKind:0")
    record("protocol-record-to-struct", "§9 step 6", "A record that names a struct.", a("point"), 0, "contextKind:17")
    record("protocol-record-name-before-kind", "§9 steps 5 and 6", "The full name is formed before the kind is judged.",
           a("point"), 0, "emptyName", [base.point("point", 8, a("name.point") + 5)])
    case("protocol-record-slot", base, "§9 step 3", "A slot that holds a local descriptor's address.",
         [("/protocols/1", shape), ("/protocols/2", None), ("/sections/1/read", 2)],
         [base.point("rec.shape", 0, a("slot.shape"), 1)])
    case("protocol-record-duplicate", base, "§9 step 4", "Two records for one protocol, one of them through a slot.",
         under("/sections/1", records=2, read=1, declined={"duplicateRecord": 1})
         + [("/protocols/0/name", "Demo.Shape"), ("/protocols/1", None)],
         [base.point("rec.base", 0, a("shape")), base.point("rec.shape", 0, a("slot.shape"), 1)])
    case("protocol-record-duplicate-of-declined", base, "§3, §9 steps 4 and 6",
         "A descriptor that was declined is still named once.",
         under("/sections/1", records=2, read=0, declined={"contextKind:0": 1, "duplicateRecord": 1}) + [("/protocols", [])],
         [base.point("rec.base", 0, a("module")), base.point("rec.shape", 0, a("module"))])
    case("protocol-and-type-records-are-separate", base, "§3", "A type record and a protocol record are not one kind.",
         under("/sections/0", records=1, read=0, declined={"contextKind:3": 1})
         + under("/sections/1", records=2, read=2, declined=None) + [("/protocols/1/name", "Demo.Shape")],
         [base.point("rec.point", 0, a("shape"))])

    # -- protocol flags --------------------------------------------------------------------

    def flags(name: str, why: str, bits: int, keys: dict) -> None:
        word = 0x43 | bits << 16
        values = under("/protocols/1", flags=word, classConstrained=None, resilient=None, special=None,
                       unrecognizedFlags=None, declined=None, requirements=requirements)
        values = [(p, keys.get(p.rsplit("/", 1)[1], v)) for p, v in values]
        case(name, base, "§9 kind-specific bits", why, values + [("/protocols/0/name", "Demo.Base")],
             [base.word("shape", 0, word)])

    flags("protocol-class-constrained", "Bit 0 is clear when only classes can conform.", 0, {"classConstrained": True})
    flags("protocol-resilient", "Bit 1 is resilient.", 3, {"resilient": True})
    flags("protocol-special-error", "Special protocol 1 is Error.", 5, {"special": "error"})
    for bits, unknown in ((0x9, 0x8), (0xD, 0xC), (0x81, 0x80), (0x101, 0x100), (0x8001, 0x8000),
                          *((1 << bit | 1, 1 << bit) for bit in (4, 5, 6, 9, 10, 11, 12, 13, 14))):
        case(f"protocol-flag-bits-{bits:x}", base, "§9 kind-specific bits",
             "An unknown special value or bit stops everything after the fixed part.",
             under("/protocols/1", flags=0x43 | bits << 16, unrecognizedFlags=unknown << 16, special=None,
                   classConstrained=None, declined=["requirementSignature:unrecognizedFlags"], requirementSignature=None,
                   requirements=None, associatedTypes=None, name="Demo.Shape") + [("/sections/1/read", 2)],
             [base.word("shape", 0, 0x43 | bits << 16)])

    # -- parts after the fixed part --------------------------------------------------------

    def part(name: str, why: str, edits: list, declined: list, sig=None, reqs=None, types=None, rule: str = "§9") -> None:
        case(name, base, rule, why,
             under("/protocols/1", declined=declined, requirementSignature=sig, requirements=reqs, associatedTypes=types,
                   name="Demo.Shape") + [("/protocols/0/declined", None), ("/sections/1/read", 2)], edits)

    part("protocol-signature-unmapped", "A signature count that does not fit.", [base.word("shape", 12, 0x10000)],
         ["requirementSignature:unmappedAddress"])
    part("protocol-signature-before-requirements", "Only the first part that fails is named.",
         [base.word("shape", 12, 0x10000), base.word("shape", 16, 0x10000)], ["requirementSignature:unmappedAddress"])
    part("protocol-requirements-unmapped", "A requirement count that does not fit.", [base.word("shape", 16, 0x10000)],
         ["requirements:unmappedAddress"], signature)
    unnamed = [{k: v for k, v in item.items() if k != "associatedType"} for item in requirements]
    for label, value, why in (("too-many", "Element Index", "Two names for one associated type."),
                              ("trailing-space", "Element ", "A space at the end makes a second, empty name.")):
        part(f"protocol-names-{label}", why, [base.put("names", 0, value.encode() + b"\0")],
             ["associatedTypes:associatedTypeNames"], signature, unnamed)
    part("protocol-names-null", "No names for one associated type.", [base.word("shape", 20, 0)],
         ["associatedTypes:associatedTypeNames"], signature, unnamed)
    part("protocol-names-unmapped", "The name string is not mapped.", [base.point("shape", 20, END)],
         ["associatedTypes:unmappedAddress"], signature, unnamed)
    part("protocol-names-not-utf8", "The name string is not UTF-8.", [base.put("names", 0, b"\xff\0")],
         ["associatedTypes:invalidText"], signature, unnamed)

    for label, target, declined in (("empty-string", a("name.empty"), None),
                                    ("none-wanted", a("names"), ["associatedTypes:associatedTypeNames"])):
        case(f"protocol-names-{label}", base, "§9", "A protocol without associated types has no names.",
             under("/protocols/0", name="Demo.Base", associatedTypes=None, declined=declined),
             [base.point("base", 20, target)])

    def requirement_at(index: int, flags: int, target: int | None, add: int = 0) -> tuple[int, str]:
        at = REQUIREMENTS + 8 * index
        return base.at(at, u32(flags) + rel(at + 4, target, add))

    def two(name: str, why: str, value: bytes, names: list | None) -> None:
        reqs = [dict(item) for item in unnamed]
        reqs[0] = {"index": 0, "kind": "associatedType"}
        if names:
            reqs[0]["associatedType"], reqs[1]["associatedType"] = names
        part(name, why, [requirement_at(0, 7, None), base.put("names", 0, value + b"\0")],
             None if names else ["associatedTypes:associatedTypeNames"], signature, reqs, names)

    two("protocol-names-two", "The n-th name is the n-th associated type.", b"Element Index", ["Element", "Index"])
    two("protocol-names-empty-between", "Two spaces make an empty name.", b"Element  Index", None)
    two("protocol-names-empty-last", "The number is right and one name is empty.", b"Element ", None)

    # -- protocol requirements -------------------------------------------------------------

    def req(name: str, why: str, flags: int, expected: dict, target: int | None = None, add: int = 0, edits: list = (),
            types: list | None = ("Element",)) -> None:
        case(name, base, "§9 requirement flags", why,
             [("/protocols/1/requirements/2", {"index": 2, **expected}), ("/protocols/1/requirements/3", requirements[3]),
              ("/protocols/1/declined", None), ("/protocols/1/associatedTypes", list(types))],
             [requirement_at(2, flags, target, add), *edits])

    req("requirement-base-protocol", "Kind 0.", 0, {"kind": "baseProtocol"})
    for kind, label in ((1, "method"), (2, "init"), (3, "getter"), (4, "setter")):
        req(f"protocol-requirement-{label}-async", "Bit 0x20 of kinds 1 to 4 is async.", 0x20 | kind,
            {"kind": label, "async": True})
    for kind, label in ((5, "readCoroutine"), (6, "modifyCoroutine")):
        req(f"protocol-requirement-{label.lower()}", "Bit 0x20 of kinds 5 and 6 is calleeAllocated.", 0x20 | kind,
            {"kind": label, "calleeAllocated": True})
    req("protocol-requirement-conformance", "Kind 8; bit 0 of the default target is cleared.", 8,
        {"kind": "associatedConformance", "default": base.hex("code")}, a("code"), 1)
    req("protocol-requirement-discriminator", "Bits 16 to 31 are a discriminator and are not reported.", 0xFFFF0011,
        {"kind": "method", "instance": True})
    for flags_, kind in ((0x10, "baseProtocol"), (0x12, "init"), (0x14, "setter"), (0x15, "readCoroutine"),
                         (0x16, "modifyCoroutine"), (0x18, "associatedConformance")):
        req(f"protocol-requirement-{kind.lower()}-instance", "Bit 0x10 is instance, whatever the kind.", flags_,
            {"kind": kind, "instance": True})
    case("protocol-requirement-associatedtype-instance", base, "§9 requirement flags",
         "Bit 0x10 is instance on an associated type too.",
         [("/protocols/1/requirements/1",
           {"index": 1, "kind": "associatedType", "instance": True, "associatedType": "Element"}),
          ("/protocols/1/requirements/2", requirements[2]), ("/protocols/1/declined", None),
          ("/protocols/1/associatedTypes", ["Element"])],
         [requirement_at(1, 0x17, None)])
    for flags_, kind, bits in ((0x20, "baseProtocol", 0x20), (0x28, "associatedConformance", 0x20), (0x41, "method", 0x40),
                               *((1 << bit | 1, "method", 1 << bit) for bit in range(7, 15)), (0x8001, "method", 0x8000)):
        req(f"protocol-requirement-unknown-{flags_:x}", "An unknown bit: the default is not read.", flags_,
            {"kind": kind, "unrecognizedFlags": bits, "declined": "unrecognizedFlags"}, END)
    for kind in (9, 15):
        req(f"protocol-requirement-kind-{kind}", "A kind past the last leaves index and reason.", kind,
            {"declined": f"requirementKind:{kind}"}, a("code"))
    req("protocol-requirement-kind-before-unknown-bit", "The kind is judged before an unknown bit.", 0x49,
        {"declined": "requirementKind:9"}, a("code"))
    req("protocol-requirement-default-unmapped", "The default address is not mapped.", 1,
        {"kind": "method", "declined": "unmappedAddress"}, END)
    req("protocol-requirement-default-last-byte", "The default needs one mapped byte.", 1,
        {"kind": "method", "default": hexa(END - 1)}, END - 1)

    def associated(name: str, why: str, target: int | None, add: int, expected: dict) -> None:
        part(name, why, [requirement_at(1, 7, target, add)], None, signature,
             [requirements[0], {"index": 1, "kind": "associatedType", "associatedType": "Element", **expected},
              requirements[2], requirements[3]], ["Element"])

    associated("protocol-default-type", "Bit 0 of the target marks a default type name.", a("default"), 1,
               {"defaultType": SI})
    associated("protocol-default-address", "Without bit 0 the default of an associated type is an address.", a("code"), 0,
               {"default": base.hex("code")})
    unknown = [{"index": 0, "kind": "baseProtocol"},
               {"index": 1, "kind": "associatedType", "unrecognizedFlags": 0x20, "declined": "unrecognizedFlags",
                "associatedType": "Element"}, requirements[2], requirements[3]]
    part("protocol-associated-type-unknown-bit", "A declined associated type still takes its name.",
         [requirement_at(1, 0x27, None)], None, signature, unknown, ["Element"])
    case("protocol-signature-declined-entry", base, "§7.3, §12.3", "A declined requirement is not named by the protocol.",
         [("/protocols/1/requirementSignature/0", {"kind": "sameConformance", "subject": SUBJECT, "declined": "sameConformance"}),
          ("/protocols/1/declined", None), ("/protocols/1/requirements", requirements)],
         [base.put("shape", 24, u32(3))])


def conformance_cases() -> None:
    base = BASES["synthetic-records-protocols"]
    a = base.addr
    shape = local(base, "shape", "protocol", "Demo.Shape")
    point = local(base, "point", "struct", "Demo.Point")
    hashable = imported("$sSHMp", "protocol", "Swift.Hashable")
    main = {"address": base.hex("main"), "protocol": shape, "type": point, "flags": 0, "witnessTable": base.hex("witness")}
    other = {"address": base.hex("other"), "protocol": hashable, "type": imported("$sSiMn", "nominal", "Swift.Int"), "flags": 8}

    case("conformance-base", base, "§10", "A local conformance and one of an imported type to an imported protocol.",
         [("/conformances/0", main), ("/conformances/1", other), ("/conformances/2", None),
          ("/sections/2", {"address": base.hex("rec.main"), "bytes": 8, "name": "__swift5_proto", "read": 2, "records": 2})])

    def record(name: str, rule: str, why: str, target: int | None, add: int, reason: str, edits: list = ()) -> None:
        case(name, base, rule, why,
             under("/sections/2", records=2, read=1, declined={reason: 1})
             + [("/conformances/0", other), ("/conformances/1", None)], [base.point("rec.main", 0, target, add), *edits])

    record("conformance-record-null", "§10 step 1", "A record word of zero.", None, 0, "nullReference")
    record("conformance-record-misaligned", "§10 step 3", "A record word with low bits is a misaligned address.", a("main"), 2,
           "misalignedAddress")
    record("conformance-record-unmapped", "§10 step 3", "The descriptor is not mapped.", END, 0, "unmappedAddress")
    record("conformance-record-12-bytes", "§10 step 3", "Only 12 of the 16 bytes are mapped.", END - 12, 0, "unmappedAddress")
    for name, target, first in (("misaligned", a("main") + 2, "misalignedAddress"), ("unmapped", END, "unmappedAddress")):
        case(f"conformance-record-duplicate-{name}", base, "§10 steps 2 and 3",
             "The second record for a bad address is a duplicate before it is bad.",
             under("/sections/2", records=2, read=0, declined={first: 1, "duplicateRecord": 1}) + [("/conformances", [])],
             [base.point("rec.main", 0, target), base.point("rec.other", 0, target)])
    case("conformance-record-duplicate", base, "§10 step 2", "Two records for one descriptor.",
         under("/sections/2", records=2, read=1, declined={"duplicateRecord": 1})
         + [("/conformances/0", main), ("/conformances/1", None)], [base.point("rec.other", 0, a("main"))])

    def one(name: str, rule: str, why: str, edits: list, **changed) -> None:
        expected = {**main, **changed}
        expected = {key: value for key, value in expected.items() if value is not None}
        case(name, base, rule, why, [("/conformances/0", expected), ("/conformances/1", other), ("/sections/2/read", 2)], edits)

    def protocol_word(target: int | None, add: int = 0) -> tuple[int, str]:
        return base.point("main", 0, target, add)

    one("conformance-protocol-through-slot", "§10 protocol", "Bit 0 goes through a slot.", [protocol_word(a("slot.shape"), 1)],
        protocol={**shape, "form": "indirect"})
    one("conformance-protocol-null", "§4, §10 protocol", "A null protocol word.", [protocol_word(None)],
        protocol={"declined": "nullReference"})
    one("conformance-protocol-is-a-struct", "§8.2 protocol position", "A struct where a protocol must be.",
        [protocol_word(a("point"))],
        protocol={"form": "direct", "kind": "struct", "address": base.hex("point"), "declined": "contextKind:17"})
    one("conformance-protocol-imported-nominal", "§8.2 protocol position", "A nominal type symbol as the protocol.",
        [protocol_word(a("slot.int"), 1)],
        protocol={"form": "indirect", "kind": "nominal", "symbol": "$sSiMn", "declined": "importedSymbolKind"})

    def type_word(target: int | None, kind: int = 0) -> list:
        return [base.point("main", 4, target), base.word("main", 12, kind << 3)]

    one("conformance-type-through-slot", "§10 type", "Kind 1 is a slot that holds a descriptor's address.",
        type_word(a("slot.point"), 1), type={**point, "form": "indirect"}, flags=8)
    one("conformance-type-objc-class", "§10 type", "Kind 2 is the name of an Objective-C class.",
        type_word(a("name.objcclass"), 2),
        type={"form": "direct", "kind": "objcClass", "address": base.hex("name.objcclass"), "name": "__C.NSString"}, flags=16)
    one("conformance-type-objc-class-empty", "§10 type", "An empty class name.", type_word(a("name.empty"), 2),
        type={"form": "direct", "kind": "objcClass", "address": base.hex("name.empty"), "declined": "emptyName"}, flags=16)
    for kind in (3, 7):
        one(f"conformance-type-kind-{kind}", "§10 type", "A reference kind that does not exist.", type_word(a("point"), kind),
            type={"declined": f"typeReferenceKind:{kind}"}, flags=kind << 3)
    one("conformance-type-null", "§4, §10 type", "A null type word.", type_word(None), type={"declined": "nullReference"})
    for kind, reason in ((1, "nullReference"), (2, "nullReference"), (3, "typeReferenceKind:3")):
        one(f"conformance-type-null-kind-{kind}", "§4, §10 type", "A null type word. Past kind 2 it is not looked at.",
            type_word(None, kind), type={"declined": reason}, flags=kind << 3)
    one("conformance-type-is-a-protocol", "§10 type", "The type must be a class, struct or enum.", type_word(a("shape")),
        type={"form": "direct", "kind": "protocol", "address": base.hex("shape"), "declined": "contextKind:3"})
    one("conformance-type-imported-protocol", "§10 type", "An imported protocol as the type.", type_word(a("slot.hashable"), 1),
        type={"form": "indirect", "kind": "protocol", "symbol": "$sSHMp", "declined": "importedSymbolKind"}, flags=8)

    one("conformance-witness-null", "§10 witnessTable", "A null witness table.", [base.word("main", 8, 0)], witnessTable=None)
    one("conformance-witness-unmapped", "§10 witnessTable", "The witness table is not mapped.", [base.point("main", 8, END)],
        witnessTable=None, declined=["witnessTable:unmappedAddress"])

    # -- flags -----------------------------------------------------------------------------

    module_reference = local(base, "module", "module", "Demo")
    retro = base.point("main", 16, a("module"))
    for bit, trait in ((7, "synthesizedNonunique"), (16, "resilientWitnesses"), (17, "genericWitnessTable"),
                       (18, "conformanceOfProtocol")):
        one(f"conformance-flag-{bit}", "§10 flag bits", "A named bit is a trait.", [base.word("main", 12, 1 << bit)],
            flags=1 << bit, traits=[trait])
    one("conformance-flag-retroactive", "§10 step 1 of the trailing parts", "A retroactive conformance names its context.",
        [base.word("main", 12, 0x40), retro], flags=0x40, traits=["retroactive"], retroactiveContext=module_reference)
    one("conformance-flag-global-actor", "§10 trailing parts", "The first of two words is the actor type.",
        [base.word("main", 12, 1 << 19), base.point("main", 16, a("actor")), base.word("main", 20, 0xFFFFFFFF)],
        flags=1 << 19, traits=["globalActorIsolation"], globalActor=plain("ScM", "Swift.MainActor"))
    one("conformance-global-actor-null", "§5, §10", "A null actor type is a declined type reference.",
        [base.word("main", 12, 1 << 19)], flags=1 << 19, traits=["globalActorIsolation"], globalActor=NULL_NAME)
    for bit in (0, 1, 2, 20, 21, 22, 23):
        one(f"conformance-flag-unknown-{bit}", "§10 flag bits", "An unknown bit: no trailing part is read.",
            [base.word("main", 12, 1 << bit)], flags=1 << bit, unrecognizedFlags=1 << bit,
            declined=["trailing:unrecognizedFlags"])
    for kind in (4, 5, 6):
        one(f"conformance-type-kind-{kind}", "§10 type", "A type reference kind past 2 is only a reason.",
            [base.word("main", 12, kind << 3)], type={"declined": f"typeReferenceKind:{kind}"}, flags=kind << 3)
    one("conformance-unknown-flag-stops-trailing", "§10", "Announced parts are not read beside an unknown bit.",
        [base.word("main", 12, 0x100141), retro, base.point("main", 8, END)], flags=0x100141, unrecognizedFlags=0x100001,
        traits=["retroactive"], witnessTable=None, declined=["trailing:unrecognizedFlags", "witnessTable:unmappedAddress"])

    # -- conditions, and every part at once ------------------------------------------------

    def condition(at: int, flags: int, word: int | tuple) -> bytes:
        return requirement(at, flags, a("x"), word)

    at = a("main") + 16
    conditions = [{"kind": "conformance", "subject": SUBJECT, "protocol": shape, "text": "A: Demo.Shape"},
                  {"kind": "sameType", "subject": SUBJECT, "type": SI, "text": "A == Swift.Int"}]
    one("conformance-conditions", "§10 step 2 of the trailing parts", "Two conditional requirements.",
        [base.word("main", 12, 0x200),
         base.at(at, condition(at, 0, (a("shape"), 0)) + condition(at + 12, 1, (a("si"), 0)))],
        flags=0x200, conditions=conditions)
    one("conformance-condition-declined-entry", "§12.3", "A declined requirement is not named by the conformance.",
        [base.word("main", 12, 0x100), base.at(at, condition(at, 3, 0))], flags=0x100,
        conditions=[{"kind": "sameConformance", "subject": SUBJECT, "declined": "sameConformance"}])
    every = 0x40 | 0x100 | 1 << 16 | 1 << 17 | 1 << 19 | 1 << 24

    def full(start: int) -> bytes:
        """Retroactive context, one condition, one pack, two witnesses, generic table, actor: 64 bytes."""
        out = rel(start, a("module"))
        out += condition(start + len(out), 0, (a("shape"), 0))
        out += u32(0, 0) + u32(2) + bytes(16) + bytes(12)
        out += rel(start + len(out), a("actor")) + u32(0)
        return out

    parts = {"retroactiveContext": module_reference, "conditions": conditions[:1], "globalActor": plain("ScM", "Swift.MainActor")}
    traits = ["genericWitnessTable", "globalActorIsolation", "resilientWitnesses", "retroactive"]
    one("conformance-every-part", "§10 trailing parts", "All six parts in order, so each is found after the one before it.",
        [base.word("main", 12, every), base.at(at, full(at))], flags=every, traits=traits, **parts)

    # The same conformance written so that the mapped bytes end inside it.
    def cut(name: str, why: str, mapped: int, reason: str | None, present: tuple, word: int = every, named: list = traits) -> None:
        start = END - mapped
        body = rel(start, a("shape")) + rel(start + 4, a("point")) + u32(0, word) + full(start + 16)
        expected = {"address": hexa(start), "protocol": shape, "type": point, "flags": word, "traits": named,
                    **{key: parts[key] for key in present}}
        if reason:
            expected["declined"] = [reason]
        case(name, base, "§10 unmapped items", why,
             [("/conformances/1", expected), ("/conformances/0", other), ("/sections/2/read", 2)],
             [base.at(start, body[:mapped]), base.point("rec.main", 0, start)])

    before = ("retroactiveContext", "conditions")
    cut("conformance-cut-before-retroactive", "The 4 bytes of the retroactive context are not mapped.", 16,
        "trailing:unmappedAddress", ())
    cut("conformance-cut-before-conditions", "The condition is not mapped.", 20, "conditions:unmappedAddress",
        ("retroactiveContext",))
    cut("conformance-cut-inside-condition", "8 of the 12 bytes of the condition are mapped.", 28, "conditions:unmappedAddress",
        ("retroactiveContext",))
    cut("conformance-cut-before-pack", "The pack record is stepped over; the witness count after it is not mapped.", 32,
        "witnesses:unmappedAddress", before)
    cut("conformance-cut-before-witness-count", "The witness count is not mapped.", 40, "witnesses:unmappedAddress", before)
    cut("conformance-cut-before-witnesses", "Witnesses and the generic table are stepped over; the actor is not mapped.", 44,
        "globalActor:unmappedAddress", before)
    cut("conformance-cut-before-actor", "The actor words are not mapped.", 72, "globalActor:unmappedAddress", before)
    cut("conformance-cut-inside-actor", "The first actor word is mapped and the second is not.", 76,
        "globalActor:unmappedAddress", before)
    cut("conformance-cut-nothing", "All 80 bytes are the last mapped ones.", 80, None, (*before, "globalActor"))
    short = 0x40 | 0x100 | 1 << 17 | 1 << 24
    cut("conformance-cut-only-stepped-over", "Nothing is read after the parts that are not mapped.", 32, None, before, short,
        ["genericWitnessTable", "retroactive"])

    # -- retroactive contexts ---------------------------------------------------------------

    def context_of(name: str, why: str, target: int | None, add: int, reference: dict) -> None:
        one(f"conformance-retroactive-{name}", "§10 retroactiveContext, §8.6", why,
            [base.word("main", 12, 0x40), base.point("main", 16, target, add)], flags=0x40, traits=["retroactive"],
            retroactiveContext=reference)

    context_of("struct", "A context of any kind: a struct.", a("point"), 0, point)
    context_of("protocol", "A context of any kind: a protocol.", a("shape"), 0, shape)
    context_of("slot", "Through a slot to a local module.", a("slot.module"), 1, {**module_reference, "form": "indirect"})
    context_of("imported-module", "An imported module.", a("slot.mxm"), 1, imported("$s5OtherMXM", "module", "Other"))
    context_of("imported-extension", "An imported extension is named by its symbol.", a("slot.mxe"), 1,
               imported("$s5OtherMXE", "extension", "«$s5OtherMXE»"))
    context_of("imported-anonymous", "An imported anonymous context is named by its symbol.", a("slot.mxx"), 1,
               imported("$s5OtherMXX", "anonymous", "«$s5OtherMXX»"))
    context_of("imported-nominal", "A nominal type symbol.", a("slot.int"), 1, imported("$sSiMn", "nominal", "Swift.Int"))
    context_of("null", "A null context word.", None, 0, {"declined": "nullReference"})


# ================================================================ associated types, built-in layouts, field descriptors


KINDS = ("struct", "class", "enum", "multiPayloadEnum", "protocol", "classProtocol", "objcProtocol", "objcClass")


def tables_base() -> Base:
    parts = Parts("types", "fieldmd", "assocty", "builtin")
    for label, value in (("field.x", "x"), ("field.y", "y"), ("field.c", "c"), ("field.e", "e"),
                         ("name.element", "Element"), ("name.index", "Index")):
        parts.string(label, value)
    parts.mangled("si", "Si")
    parts.mangled("ss", "SS")
    parts.mangled("nsobject", "So8NSObjectC")
    parts.mangled("to.point", (1, "point"))
    parts.mangled("to.shape", (1, "shape"))
    parts.struct("point", "Point", fields="fd.point", count=1)
    parts.protocol("shape", "Shape")
    parts.descriptor("fd.point", 0, [(2, "si", "field.x")], type="to.point")
    parts.descriptor("fd.struct", 0, [(2, None, "field.y")], type="si")
    parts.descriptor("fd.class", 1, [(2, "si", "field.c")], type="nsobject", superclass="nsobject")
    parts.descriptor("fd.enum", 2, [(0, None, "field.e")], type="si")
    parts.descriptor("fd.multi", 3, [], type="si")
    parts.descriptor("fd.protocol", 4, [], type="to.shape")
    parts.descriptor("fd.classprotocol", 5, [], type="si")
    parts.descriptor("fd.objcprotocol", 6, [], type="si")
    parts.descriptor("fd.objcclass", 7, [], type="nsobject")
    first = parts.tables["assocty"]
    first.label("assoc.one").rel("to.point").rel("to.shape").u32(2, 8)
    first.rel("name.element").rel("si").rel("name.index").rel("ss")
    first.label("assoc.two").rel("to.point").rel("to.shape").u32(1, 8).rel("name.element").rel("si")
    layouts = parts.tables["builtin"]
    layouts.label("layout.one").rel("to.point").u32(8, 0x10008, 8, 0x7FFFFFFF)
    layouts.label("layout.two").rel("si").u32(1, 1, 1, 0)
    parts.tables["types"].label("rec.point").rel("point")
    # Names that only the cases point to.
    parts.got.label("slot.int").bind("_$sSiMn")
    parts.mangled("imported", (2, "slot.int"))
    parts.typeref.label("no.referent").u8(1).u32(0).u8(0)
    return parts.build("synthetic-records-tables")


def table_cases() -> None:
    base = tables_base()
    a = base.addr
    point = one_reference(local(base, "point", "struct", "Demo.Point"), "Demo.Point")
    shape = one_reference(local(base, "shape", "protocol", "Demo.Shape"), "Demo.Shape")
    nsobject = plain("So8NSObjectC", "__C.NSObject")
    one = {"address": base.hex("assoc.one"), "conforming": point, "protocol": shape,
           "types": [{"name": "Element", "type": SI}, {"name": "Index", "type": SS}]}
    two = {"address": base.hex("assoc.two"), "conforming": point, "protocol": shape, "types": [{"name": "Element", "type": SI}]}
    layout = {"address": base.hex("layout.one"), "type": point, "size": 8, "alignment": 8, "stride": 8,
              "extraInhabitants": 0x7FFFFFFF, "bitwiseTakable": True}
    second = {"address": base.hex("layout.two"), "type": SI, "size": 1, "alignment": 1, "stride": 1, "extraInhabitants": 0}

    def unattached(label: str, type_: dict, fields: list | None = None, superclass: dict | None = None) -> dict:
        out = {"address": base.hex(label), "kind": KINDS[["fd.struct", "fd.class", "fd.enum", "fd.multi", "fd.protocol",
                                                        "fd.classprotocol", "fd.objcprotocol", "fd.objcclass"].index(label)],
               "type": type_}
        if fields:
            out["fields"] = fields
        if superclass:
            out["superclass"] = superclass
        return out

    lone = [unattached("fd.struct", SI, [{"name": "y", "mutable": True}]),
            unattached("fd.class", nsobject, [{"name": "c", "type": SI, "mutable": True}], nsobject),
            unattached("fd.enum", SI, [{"name": "e"}]), unattached("fd.multi", SI), unattached("fd.protocol", shape),
            unattached("fd.classprotocol", SI), unattached("fd.objcprotocol", SI), unattached("fd.objcclass", nsobject)]
    sizes = {"fd.point": 28, "fd.struct": 28, "fd.class": 28, "fd.enum": 28, "fd.multi": 16, "fd.protocol": 16,
             "fd.classprotocol": 16, "fd.objcprotocol": 16, "fd.objcclass": 16}
    field_bytes = sum(sizes.values())

    case("tables-base", base, "§11", "Associated types, built-in layouts and a field descriptor of every kind.",
         [("/associatedTypes", [one, two]), ("/builtinLayouts", [layout, second]), ("/unattachedFields", lone),
          ("/types/0/fields", [{"name": "x", "type": SI, "mutable": True}]),
          ("/sections/1", {"address": base.hex("fd.point"), "bytes": field_bytes, "name": "__swift5_fieldmd", "read": 9, "records": 9}),
          ("/sections/2", {"address": base.hex("assoc.one"), "bytes": 56, "name": "__swift5_assocty", "read": 2, "records": 2}),
          ("/sections/3", {"address": base.hex("layout.one"), "bytes": 40, "name": "__swift5_builtin", "read": 2, "records": 2}),
          ("/typeReferences", {"read": 20, "total": 20})])

    def resize(section: str, size: int) -> tuple[int, str]:
        return (base.section_size_offset(section), struct.pack("<Q", size).hex())

    # -- associated types ------------------------------------------------------------------

    def walk(name: str, rule: str, why: str, index: int, records: int, read: int, declined: dict, key: str, entries: list,
             edits: list) -> None:
        case(name, base, rule, why,
             under(f"/sections/{index}", records=records, read=read, declined=declined) + [(f"/{key}", entries)], edits)

    for size, label in ((12, "larger"), (0, "zero")):
        walk(f"associated-record-size-{label}", "§3, §11", "A wrong record size ends the walk.", 2, 1, 0, {"recordSize": 1},
             "associatedTypes", [], [base.word("assoc.one", 12, size)])
    walk("associated-record-size-second", "§3", "The records before the wrong one are kept.", 2, 2, 1, {"recordSize": 1},
         "associatedTypes", [one], [base.word("assoc.two", 12, 9)])
    walk("associated-entries-do-not-fit", "§3", "A count that does not fit the section.", 2, 2, 1, {"partialRecord": 1},
         "associatedTypes", [one], [base.word("assoc.two", 8, 2)])
    walk("associated-huge-count", "§3", "A huge count ends the walk at its record.", 2, 1, 0, {"partialRecord": 1},
         "associatedTypes", [], [base.word("assoc.one", 8, 0xFFFFFFFF)])
    walk("associated-head-does-not-fit", "§3", "15 bytes are left, one less than a head.", 2, 3, 2, {"partialRecord": 1},
         "associatedTypes", [one, two], [resize("__swift5_assocty", 71)])
    walk("associated-size-before-entries", "§3", "The record size is checked before the entries.", 2, 1, 0, {"recordSize": 1},
         "associatedTypes", [], [base.put("assoc.one", 8, u32(0xFFFF, 12))])
    case("associated-no-entries", base, "§12.2", "The list of a record is written even when empty.",
         [("/associatedTypes/0/types", []), ("/associatedTypes/0/conforming", point), ("/sections/2/read", 1),
          ("/sections/2/records", 1)], [base.word("assoc.one", 8, 0), resize("__swift5_assocty", 16)])

    def entry(name: str, why: str, edits: list, expected: dict) -> None:
        case(name, base, "§11 associated types", why,
             [("/associatedTypes/0/types/0", expected), ("/associatedTypes/0/types/1", one["types"][1]),
              ("/sections/2/read", 2)], edits)

    entry("associated-name-null", "A null name.", [base.word("assoc.one", 16, 0)], {"type": SI, "declined": "nullReference"})
    entry("associated-name-empty", "An empty name.", [base.point("assoc.one", 16, a("name.empty"))],
          {"type": SI, "declined": "emptyName"})
    entry("associated-name-unmapped", "A name that is not mapped.", [base.point("assoc.one", 16, END)],
          {"type": SI, "declined": "unmappedAddress"})
    entry("associated-name-not-utf8", "A name that is not UTF-8.",
          [base.at(END - 4, b"\xc0\0"), base.point("assoc.one", 16, END - 4)], {"type": SI, "declined": "invalidText"})
    entry("associated-type-null", "A null type is a declined type reference, not a declined entry.",
          [base.word("assoc.one", 20, 0)], {"name": "Element", "type": NULL_NAME})
    # Give the last entry its own key so that the comparison can match all three.
    distinct = [base.point("assoc.two", 16, a("field.x"))]
    last = dict(two, types=[{"name": "x", "type": SI}])
    case("associated-limit-before", base, "§11", "Three associated types with readable names.",
         [("/associatedTypes", [one, last]), ("/typeReferences", {"read": 20, "total": 20})], distinct)
    # 2,048 copies of a 126-byte type, 2,047 separators, two parentheses and one question mark.
    spelling = "4Main121" + "a" * 121 + "V_A2047CtSg"
    address = END - len(spelling) - 1
    unread = {"name": "Element", "type": {"mangled": spelling, "declined": "textLimit"}}
    case("associated-limit-after", base, "§5, §11", "One 262,145-byte type, an intact sibling and a later change.",
         [("/associatedTypes", [dict(one, types=[unread, one["types"][1]]),
                                dict(two, types=[{"name": "x", "type": SS}])]),
          ("/typeReferences", {"read": 19, "total": 20, "declined": {"textLimit": 1}}),
          ("/sections/2/read", 2), ("/sections/2/records", 2), ("/sections/2/declined", None),
          ("/builtinLayouts", [layout, second])],
         distinct + [base.at(address, spelling.encode() + b"\0"), base.point("assoc.one", 20, address),
                     base.point("assoc.two", 20, a("ss"))])
    case("associated-conforming-null", base, "§5, §11", "A null conforming type.",
         [("/associatedTypes/0/conforming", NULL_NAME), ("/associatedTypes/0/protocol", shape), ("/sections/2/read", 2)],
         [base.word("assoc.one", 0, 0)])
    case("associated-protocol-null", base, "§5, §11", "A null protocol name.",
         [("/associatedTypes/0/protocol", NULL_NAME), ("/associatedTypes/0/conforming", point), ("/sections/2/read", 2)],
         [base.word("assoc.one", 4, 0)])
    case("associated-protocol-is-a-type", base, "§8.3, §11", "The protocol name evaluates to a type.",
         [("/associatedTypes/0/protocol", {"mangled": "Si", "declined": "malformedMangling"}), ("/sections/2/read", 2)],
         [base.point("assoc.one", 4, a("si"))])

    no_referent = {"mangled": "_____", "references": [NULL_NAME], "declined": "reference:nullReference"}
    imported_int = one_reference(imported("$sSiMn", "nominal", "Swift.Int"), "Swift.Int")
    for word, (key, other, value) in enumerate((("conforming", "protocol", shape), ("protocol", "conforming", point))):
        case(f"associated-{key}-reference-null", base, "§8.2, §11", "The name is read and its one reference is not.",
             [(f"/associatedTypes/0/{key}", no_referent), (f"/associatedTypes/0/{other}", value), ("/sections/2/read", 2),
              ("/typeReferences", {"declined": {"reference:nullReference": 1}, "read": 19, "total": 20})],
             [base.point("assoc.one", 4 * word, a("no.referent"))])
    case("associated-conforming-imported", base, "§8.2, §11", "The conforming type is an imported one.",
         [("/associatedTypes/0/conforming", imported_int), ("/sections/2/read", 2)],
         [base.point("assoc.one", 0, a("imported"))])

    # -- built-in layouts ------------------------------------------------------------------

    def built(name: str, why: str, word: int, changed: dict) -> None:
        expected = {key: value for key, value in {**layout, **changed}.items() if value is not None}
        case(name, base, "§11 built-in layouts", why, [("/builtinLayouts/0", expected), ("/sections/3/read", 2)],
             [base.word("layout.one", 8, word)])

    built("builtin-not-bitwise-takable", "Bit 16 clear.", 8, {"bitwiseTakable": None})
    built("builtin-alignment-largest", "Bits 0 to 15 are the alignment.", 0x1FFFF, {"alignment": 0xFFFF})
    built("builtin-alignment-zero", "Zero is a value and is written.", 0x10000, {"alignment": 0})
    for bit in range(17, 32):
        case(f"builtin-flag-{bit}", base, "§11 built-in layouts", "Another bit declines the whole record.",
             under("/sections/3", records=2, read=1, declined={"builtinFlags": 1}) + [("/builtinLayouts", [second])],
             [base.word("layout.one", 8, 0x10008 | 1 << bit)])
    case("builtin-type-null", base, "§5, §11", "A null type leaves the record read.",
         [("/builtinLayouts/0/type", NULL_NAME), ("/builtinLayouts/0/size", 8), ("/sections/3/read", 2)],
         [base.word("layout.one", 0, 0)])
    case("builtin-type-reference-null", base, "§8.2, §11", "The name is read and its one reference is not.",
         [("/builtinLayouts/0", {**layout, "type": no_referent}), ("/sections/3/read", 2)],
         [base.point("layout.one", 0, a("no.referent"))])
    case("builtin-type-imported", base, "§8.2, §11", "The type is an imported one.",
         [("/builtinLayouts/0", {**layout, "type": imported_int}), ("/typeReferences", {"read": 20, "total": 20})],
         [base.point("layout.one", 0, a("imported"))])
    case("builtin-partial-record", base, "§3", "A remainder is one more record.",
         under("/sections/3", records=3, read=2, declined={"partialRecord": 1}, bytes=44) + [("/builtinLayouts", [layout, second])],
         [resize("__swift5_builtin", 44)])
    case("builtin-shorter-than-one", base, "§3", "19 bytes are no record and one partial one.",
         under("/sections/3", records=1, read=0, declined={"partialRecord": 1}) + [("/builtinLayouts", [])],
         [resize("__swift5_builtin", 19)])

    # -- field descriptors -----------------------------------------------------------------

    def fields(name: str, why: str, records: int, read: int, declined: dict | None, entries: list, edits: list,
               rule: str = "§3, §11") -> None:
        case(name, base, rule, why,
             under("/sections/1", records=records, read=read, declined=declined)
             + [("/unattachedFields", entries), ("/types/0/fieldMetadata", "read")], edits)

    for kind in (8, 0xFFFF):
        fields(f"unattached-kind-{kind}", "A kind above 7 declines one record; the walk goes on.", 9, 8, {"fieldKind": 1},
               lone[1:], [base.put("fd.struct", 8, u16(kind))])
    fields("unattached-record-size", "A wrong record size ends the walk.", 3, 2, {"recordSize": 1}, lone[:1],
           [base.put("fd.class", 10, u16(16))])
    fields("unattached-record-size-first", "The rest of the section counts as that one record.", 2, 1, {"recordSize": 1}, [],
           [base.put("fd.struct", 10, u16(0))])
    fields("unattached-count-does-not-fit", "Entries that do not fit end the walk.", 9, 8, {"partialRecord": 1}, lone[:-1],
           [base.word("fd.objcclass", 12, 1)])
    fields("unattached-head-does-not-fit", "8 bytes are left after the last record.", 10, 9, {"partialRecord": 1}, lone,
           [resize("__swift5_fieldmd", field_bytes + 8)])

    def lonely(name: str, why: str, index: int, edits: list, expected: dict) -> None:
        case(name, base, "§11 field descriptors", why, [(f"/unattachedFields/{index}", expected), ("/sections/1/read", 9)], edits)

    lonely("unattached-null-field-type-class", "A null field type is allowed and left out.", 1, [base.word("fd.class", 20, 0)],
           unattached("fd.class", nsobject, [{"name": "c", "mutable": True}], nsobject))
    lonely("unattached-null-superclass", "A null superclass is left out.", 1, [base.word("fd.class", 4, 0)],
           unattached("fd.class", nsobject, [{"name": "c", "type": SI, "mutable": True}]))
    lonely("unattached-null-type", "The descriptor's own type is required.", 3, [base.word("fd.multi", 0, 0)],
           unattached("fd.multi", NULL_NAME))
    for bits, keys, label in ((1, {"indirect": True}, "indirect"), (4, {"artificial": True}, "artificial")):
        lonely(f"unattached-field-{label}", "Each named bit of a field record gives its key.", 2,
               [base.word("fd.enum", 16, bits)], unattached("fd.enum", SI, [{"name": "e", **keys}]))
    lonely("unattached-field-flags", "A field of an unattached descriptor is judged like any other.", 1,
           [base.word("fd.class", 16, 10)],
           unattached("fd.class", nsobject, [{"name": "c", "type": SI, "mutable": True, "declined": "fieldFlags"}], nsobject))


# ================================================================ compiler images as bases


def compiler_cases() -> None:
    # /types is in descriptor order; 34 and 38 are the places of these two among the 59
    # nominal type descriptors that truth/kinds-onone.json lists.
    existentials, holder = "/types/34", "/types/38"
    case("compiler-existential-shapes", "kinds-onone", "§8.2, §8.5", "The compiler's constrained existential is read.",
         [(f"{existentials}/name", "Kinds.Existentials"), (f"{existentials}/fields/6/name", "onePrimary"),
          (f"{existentials}/fields/6/type/text", "any Kinds.Source<Self.Kinds.Source.Element == Swift.Int>"),
          (f"{existentials}/fields/6/type/references/0/kind", "existentialShape"),
          (f"{existentials}/fields/6/type/references/0/declined", None)])
    case("compiler-objc-protocol-reference", "kinds-onone", "§8.2 0x0c", "The compiler's Objective-C protocol records are read.",
         [(f"{holder}/name", "Kinds.ObjectiveHolder"), (f"{holder}/fields/0/type/text", "Kinds.Listener"),
          (f"{holder}/fields/0/type/references/0/kind", "objcProtocol"),
          (f"{holder}/fields/0/type/references/0/name", "Kinds.Listener"),
          (f"{holder}/fields/6/type/text", "__C.NSCopying"), (f"{holder}/fields/6/type/references/0/name", "__C.NSCopying")])


def main() -> None:
    type_cases()
    generic_cases()
    reference_cases()
    protocol_cases()
    conformance_cases()
    table_cases()
    compiler_cases()
    names = [entry["name"] for entry in CASES]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"case names used twice: {repeated}")
    for name, base in BASES.items():
        (HERE / "images" / f"{name}.macho").write_bytes(base.built.data)
    lines = ",\n".join(json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in CASES)
    (HERE / "cases-records.json").write_text(
        '{"cases":[\n' + lines + '\n],"kind":"airs.swift-metadata-cases","schemaVersion":1}\n', encoding="ascii")
    print(f"{len(CASES)} cases, {len(BASES)} images")


if __name__ == "__main__":
    main()
