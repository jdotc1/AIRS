#!/usr/bin/env python3
"""Write cases.json and the hand-made images of the dispatch slot reader. Needs no tool.

Two images are assembled word by word, and what docs/swift/SWIFT_DISPATCH_SLOTS_CONTRACT.md says
about them is written out here: the types, the tables and every slot. Each case changes an image
and states the same for the changed one. From these statements a document follows by ordering and
counting alone. No reader is run.

    python3 cases.py              # images/synthetic-*.macho and cases.json
    python3 cases.py --digests    # digests.json, from the reference reader
"""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


B = load("swift_metadata_image_builder", HERE.parent / "swift-runtime-metadata" / "image_builder.py")

RET = 0xD65F03C0  # the word every code label holds; nothing here is ever run
PURE = 0x80000400
LISTS = ("types", "tables", "slots")

FIXED = {-24: "layoutString", -16: "destroy", -8: "valueWitnessTable", 0: "isa", 8: "superclass", 16: "cache", 24: "cache",
         32: "data", 40: "flagsAndInstanceAddressPoint", 48: "instanceSizeAndAlignMask", 56: "classSizeAndAddressPoint",
         64: "descriptor", 72: "ivarDestroyer"}
OPERATIONS = ("initializeBufferWithCopyOfBuffer", "destroy", "initializeWithCopy", "assignWithCopy", "initializeWithTake",
              "assignWithTake", "getEnumTagSinglePayload", "storeEnumTagSinglePayload")
ENUM_OPERATIONS = ("getEnumTag", "destructiveProjectEnumData", "destructiveInjectEnumTag")
CACHE, BOXWV, UNITWV, INTWV = "__objc_empty_cache", "_$sBoWV", "_$sytWV", "_$sBi64_WV"
ROOT_OBJECT, INT, NSOBJECT = "_OBJC_CLASS_$__TtCs12_SwiftObject", "_$sSiN", "_OBJC_CLASS_$_NSObject"
BASE_NOMINAL, BASE_META, FOO, RETAIN = "_$s3Lib4BaseCMn", "_$s3Lib4BaseCN", "_$s3Lib4BaseC3fooyyFTq", "_swift_retain"
LIB_PROTO, LIB_REQUIREMENT, BAR = "_$s3Lib5ProtoMp", "_$s3Lib5ProtoP3fooyyFTq", "_$s3Lib4BaseC3baryyFTq"


def plain(symbol: str) -> str:
    """A symbol as a document writes it: without one leading underscore."""
    return symbol[1:]


# ------------------------------------------------------------------ an assembled image and its edits


class Assembled:
    def __init__(self, image, flags: dict) -> None:
        built = image.build()
        self.built, self.data = built, bytearray(built.data)
        self.at = built.addresses
        self.imports = sorted({symbol for section in image.sections for _, symbol, _ in section.binds})
        for (segment, name), value in flags.items():
            struct.pack_into("<I", self.data, self.section_header(segment, name) + 64, value)

    def section_header(self, segment: str, name: str) -> int:
        position = 32
        for _ in range(struct.unpack_from("<I", self.data, 16)[0]):
            number, size = struct.unpack_from("<II", self.data, position)
            if number == 0x19 and self.data[position + 8:position + 24].rstrip(b"\0") == segment.encode():
                for index in range(struct.unpack_from("<I", self.data, position + 64)[0]):
                    header = position + 72 + 80 * index
                    if self.data[header:header + 16].rstrip(b"\0") == name.encode():
                        return header
            position += size
        raise KeyError((segment, name))

    def va(self, place) -> int:
        """An address: a number, a label, or (label, added)."""
        if isinstance(place, int):
            return place
        if isinstance(place, tuple):
            return self.at[place[0]] + place[1]
        return self.at[place]

    def h(self, place) -> str:
        return f"0x{self.va(place):x}"

    def offset(self, place) -> int:
        return self.va(place) - B.BASE

    def write(self, place, data: bytes) -> list:
        return [self.offset(place), data.hex()]

    def u32(self, place, value: int) -> list:
        return self.write(place, struct.pack("<I", value & 0xFFFFFFFF))

    def rel(self, place, target, indirect: bool = False) -> list:
        return self.u32(place, 0 if target is None else self.va(target) - self.va(place) + indirect)

    def old(self, place) -> int:
        return struct.unpack_from("<Q", self.data, self.offset(place))[0]

    # Chained slots: an edit of one keeps its `next` bits, so that the chain goes on.

    def rebase(self, place, target, tag: int = 0) -> list:
        return self.write(place, struct.pack("<Q", self.old(place) & 0xFFF << 51 | (self.va(target) - B.BASE) | tag << 36))

    def bind(self, place, symbol: str) -> list:
        return self.write(place, struct.pack("<Q", 1 << 63 | self.old(place) & 0xFFF << 51 | self.imports.index(symbol)))

    def plain_word(self, place, value: int) -> list[list]:
        """Takes a slot out of its chain and writes a number over it."""
        position = 32
        fixups = None
        for _ in range(struct.unpack_from("<I", self.data, 16)[0]):
            number, size = struct.unpack_from("<II", self.data, position)
            if number == 0x80000034:
                fixups = struct.unpack_from("<I", self.data, position + 8)[0]
            position += size
        table = fixups + struct.unpack_from("<I", self.data, fixups + 4)[0]
        slot = self.offset(place)
        after = (self.old(place) >> 51 & 0xFFF) * 4
        for index in range(struct.unpack_from("<I", self.data, table)[0]):
            record = struct.unpack_from("<I", self.data, table + 4 + 4 * index)[0]
            if not record:
                continue
            record += table
            segment = struct.unpack_from("<Q", self.data, record + 8)[0]
            for page in range(struct.unpack_from("<H", self.data, record + 20)[0]):
                start = struct.unpack_from("<H", self.data, record + 22 + 2 * page)[0]
                if start == 0xFFFF:
                    continue
                here, front = segment + page * B.PAGE + start, None
                while True:
                    if here == slot:
                        edits = [self.write(place, struct.pack("<Q", value))]
                        if front is None:
                            first = start + after if after else 0xFFFF
                            edits.append([record + 22 + 2 * page, struct.pack("<H", first).hex()])
                        else:
                            old = struct.unpack_from("<Q", self.data, front)[0]
                            step = (old >> 51 & 0xFFF) * 4
                            linked = old & ~(0xFFF << 51) | ((step + after) // 4 if after else 0) << 51
                            edits.append([front, struct.pack("<Q", linked).hex()])
                        return edits
                    following = (struct.unpack_from("<Q", self.data, here)[0] >> 51 & 0xFFF) * 4
                    if not following:
                        break
                    front, here = here, here + following
        raise KeyError(f"not a slot of a chain: {place}")


ROOM = 0x1000  # bytes of __LINKEDIT for each stream of opcodes


def uleb(value: int) -> bytes:
    made = bytearray()
    while value >= 0x80:
        made.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes([*made, value])


class Opcodes(B.Image):
    """The same sections for a linker that states its pointers as opcodes (M 4.2): a bound slot holds zeros."""

    def __init__(self) -> None:
        super().__init__(pointer_format=None)
        self.stated: dict = {}  # address: None for a rebase, or the bound symbol

    def _commands_size(self, used):
        return super()._commands_size(used) + 48

    def _header(self, used, extent, placed, commands_size, fixups_size):
        header = bytearray(super()._header(used, extent, placed, commands_size - 48, fixups_size))
        count, size = struct.unpack_from("<II", header, 16)
        struct.pack_into("<II", header, 16, count + 1, size + 48)
        return bytes(header + struct.pack("<II40x", 0x80000022, 48))

    def build(self):
        for index, section in enumerate(self.sections):
            section.labels[f"section.{index}"] = 0
        built = super().build()
        data = bytearray(built.data)
        for index, section in enumerate(self.sections):
            home = built.addresses[f"section.{index}"]
            for position, target, add in section.rebases:
                struct.pack_into("<Q", data, home + position - B.BASE, built.addresses[target] + add)
                self.stated[home + position] = None
            for position, symbol, _ in section.binds:
                self.stated[home + position] = symbol
        position, self.segments = 32, []
        for _ in range(struct.unpack_from("<I", data, 16)[0]):
            command, size = struct.unpack_from("<II", data, position)
            if command == 0x19:
                self.segments.append(struct.unpack_from("<Q", data, position + 24)[0])
                if data[position + 8:position + 24].rstrip(b"\0") == b"__LINKEDIT":
                    linkedit = position
            elif command == 0x80000022:
                self.command = position
            position += size
        self.where = len(data)
        data += bytes(2 * ROOM)
        struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])
        for offset, written in self.streams(self.stated):
            data[offset:offset + len(written)] = written
        return B.Built(bytes(data), built.offsets, built.addresses)

    def streams(self, stated: dict) -> list:
        """(file offset, bytes) of the two streams and of their fields in the command."""
        rebases, binds = bytearray([0x11]), bytearray()
        for address, symbol in sorted(stated.items()):
            index = max(i for i, start in enumerate(self.segments) if start <= address)
            place = uleb(address - self.segments[index])
            if symbol is None:
                rebases += bytes([0x20 | index]) + place + b"\x51"
            else:
                binds += bytes([0x40]) + symbol.encode() + b"\0\x51" + bytes([0x70 | index]) + place + b"\x90"
        assert len(rebases) < ROOM and len(binds) < ROOM
        fields = struct.pack("<IIII", self.where, len(rebases) + 1, self.where + ROOM, len(binds) + 1)
        return [(self.command + 8, fields), (self.where, bytes(rebases).ljust(ROOM, b"\0")),
                (self.where + ROOM, bytes(binds).ljust(ROOM, b"\0"))]


def refix(a, image, binds: dict) -> list:
    """Edits that make the opcodes bind a symbol at each place; the slot there holds zeros, as a linker leaves it."""
    stated = dict(image.stated)
    edits = []
    for place, symbol in binds.items():
        address = a.va(place)
        if not address % 8:
            edits.append(a.write(place, bytes(8)))
        stated[address] = symbol
    return edits + [[offset, written.hex()] for offset, written in image.streams(stated)]


def new_parts(image=None):
    image = image or B.Image()
    sections = {
        "const": image.section("__TEXT", "__const", 8),
        "strings": image.section("__TEXT", "__swift5_reflstr", 1),
        "typeref": image.section("__TEXT", "__swift5_typeref", 2),
        "text": image.section("__TEXT", "__text", 4),
        "types": image.section("__TEXT", "__swift5_types", 4),
        "protos": image.section("__TEXT", "__swift5_protos", 4),
        "proto": image.section("__TEXT", "__swift5_proto", 4),
        "got": image.section("__DATA_CONST", "__got", 8),
        "meta": image.section("__DATA_CONST", "__const", 8),
        "data": image.section("__DATA", "__data", 8),
    }
    for name in ("types", "protos", "proto"):
        sections[name].label(f"{name}.start")
    sections["strings"].label("name.demo").text("Demo")
    sections["const"].label("module").u32(0).rel(None).rel("name.demo")
    return image, sections


def context(parts, label: str, flags: int) -> None:
    parts["strings"].label(f"name.{label}").text(label)
    parts["const"].align(4).label(label).u32(flags).rel("module").rel(f"name.{label}")


def code(parts, *labels: str) -> None:
    for label in labels:
        parts["text"].label(label).u32(RET)


# ------------------------------------------------------------------ what a slot holds


def function(a, label):
    return {"content": "function", "function": a.h(label)}


def asynchronous(a, record, label, size):
    return {"content": "function", "function": a.h(label), "asyncRecord": a.h(record), "contextSize": size}


def imported(symbol):
    return {"content": "import", "symbol": plain(symbol)}


def local(a, place):
    return {"content": "local", "target": a.h(place)}


NULL = {"content": "null", "empty": True}


def integer(value):
    return {"content": "integer", "value": value} if value else dict(NULL)


def unknown(reason):
    return {"content": "unknown", "reason": reason}


# ------------------------------------------------------------------ rows of a document


class Model:
    def __init__(self) -> None:
        self.types, self.tables, self.slots = {}, {}, {}
        self.sections = []

    def type(self, a, label, kind, **keys):
        self.types[a.h(label)] = {"address": a.h(label), "kind": kind, **keys}

    def table(self, a, place, kind, state="proven", **keys):
        row = {"address": a.h(place), "kind": kind, "state": state, **keys}
        self.tables[table_key(row)] = row

    def slot(self, a, table, kind, source, content, offset=None, **keys):
        row = {"table": a.h(table), "tableKind": kind, "from": a.h(source), **content, **keys}
        if any(t["address"] == row["table"] and t["kind"] == kind and "provisional" in t for t in self.tables.values()):
            row["provisional"] = True
        if offset is not None:
            row["offset"] = offset
        row["state"] = "proven" if offset is not None and row["content"] != "unknown" else "unknown"
        self.slots[slot_key(row)] = row

    def change(self, a, table, kind, source, content=None, **keys):
        """Another content, or other keys (None takes one away), for one slot."""
        row = self.slots[f"{a.h(table)}|{kind}|{a.h(source)}"]
        if content is not None:
            for key in ("content", "function", "asyncRecord", "contextSize", "symbol", "target", "value", "empty",
                        "witnessTable", "typeName", "accessor", "reason"):
                row.pop(key, None)
            row.update(content)
        for key, value in keys.items():
            if value is None:
                row.pop(key, None)
            else:
                row[key] = value
        row["state"] = "proven" if "offset" in row and row["content"] != "unknown" else "unknown"

    def remove_table(self, a, place, kind, conformance=None):
        del self.tables[f"{a.h(place)}|{kind}|{a.h(conformance) if conformance else ''}"]
        for key in [k for k, row in self.slots.items() if row["table"] == a.h(place) and row["tableKind"] == kind]:
            del self.slots[key]

    def decline(self, a, place, kind, reason, conformance=None, **more):
        """A table becomes unknown: it keeps its identity and loses its slots."""
        row = self.tables[f"{a.h(place)}|{kind}|{a.h(conformance) if conformance else ''}"]
        identity = ("address", "kind", "type", "typeSymbol", "typeName", "conformance", "protocol", "protocolSymbol",
                    "chain", "chainBroken", "outside")
        kept = {key: value for key, value in {**row, **more}.items() if key in identity and value}
        kept.update(state="unknown", reason=reason)
        row.clear()
        row.update(kept)
        for key in [k for k, slot in self.slots.items() if slot["table"] == a.h(place) and slot["tableKind"] == kind]:
            del self.slots[key]


def sections(a, types, protos, proto):
    """The rows of `sections`, by the number of records of each section."""
    return [{"name": f"__swift5_{name}", "address": a.h(f"{name}.start"), "bytes": 4 * count, "records": count, "read": count}
            for name, count in (("types", types), ("protos", protos), ("proto", proto))]


def table_key(row):
    return f"{row['address']}|{row['kind']}|{row.get('conformance', '')}"


def slot_key(row):
    return f"{row['table']}|{row['tableKind']}|{row['from']}"


ORDER = {
    "types": lambda row: int(row["address"], 16),
    "tables": lambda row: (int(row["address"], 16), row["kind"], int(row.get("conformance", "0x0"), 16)),
    "slots": lambda row: (int(row["table"], 16), row["tableKind"], "offset" not in row, row.get("offset", 0), int(row["from"], 16)),
}


def document(model):
    lists = {name: sorted(getattr(model, name).values(), key=ORDER[name]) for name in LISTS}
    # §3.5: no hand-made image has a section that holds a class_ro_t, so a class with metadata has no name there.
    lists["types"] = [dict(row, runtimeNameReason="classDataNotInSection" if "metadata" in row else row["reason"])
                      if row["kind"] == "class" else row for row in lists["types"]]
    types: dict = {}
    for row in lists["types"]:
        name = "metadata" if "metadata" in row else row["reason"]
        types[name] = types.get(name, 0) + 1
    counts = {"types": types}
    for name, key in (("tables", "kind"), ("slots", "tableKind")):
        found: dict = {}
        for row in lists[name]:
            found.setdefault(row[key], {"proven": 0, "unknown": 0})[row["state"]] += 1
        counts[name] = found
    return {"kind": "airs.swift-dispatch-slots", "schemaVersion": 1, "model": "swift-dispatch-slots-v4",
            "metadataModel": "swift-runtime-metadata-v2", "functionModel": "swift-function-map-v1",
            "pointerModel": "swift-metadata-pointer-v2", "sections": model.sections, "counts": counts, **lists}


CASES: list[dict] = []
IMAGES: dict[str, tuple] = {}


def case(image: str, name: str, rule: str, why: str, edits=(), change=None):
    a, base = IMAGES[image]
    flat = []
    for edit in edits:
        flat += edit if edit and isinstance(edit[0], list) else [edit]
    model = copy.deepcopy(base)
    if change:
        change(a, model)
    before, after = document(base), document(model)
    difference = {}
    if before["counts"] != after["counts"]:
        difference["counts"] = after["counts"]
    if before["sections"] != after["sections"]:
        difference["sections"] = after["sections"]
    for key, of in (("types", lambda r: r["address"]), ("tables", table_key), ("slots", slot_key)):
        old, new = {of(r): r for r in before[key]}, {of(r): r for r in after[key]}
        changed = {k: new.get(k) for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)}
        if changed:
            difference[key] = changed
    CASES.append({"name": name, "image": image, "rule": rule, "why": why, "edits": flat, "differs": difference})


# ================================================================== image 1: classes and values

CLASSES = "synthetic-classes"
P = 24  # bytes of class metadata in front of the address point


def classes_image(made=None):
    image, parts = new_parts(made)
    const, typeref, got, meta, data = (parts[k] for k in ("const", "typeref", "got", "meta", "data"))
    code(parts, *[f"fn.{name}" for name in (
        "destroy", "done", "r0", "r1", "c0", "c1", "g0", "s0", "s1", "once", "gen", "res", "res0", "foo", "out", "x0",
        "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9", "xa")])
    data.label("rodata").u64(0, 0)
    data.label("rec.r1").rel("fn.r1").u32(32)
    typeref.label("bad.name").u8(0x80, 0)

    for label, symbol in (("slot.base", BASE_NOMINAL), ("slot.foo", FOO), ("slot.bar", BAR)):
        got.label(label).bind(symbol)
    for symbol in (CACHE, BOXWV, UNITWV, INTWV, ROOT_OBJECT, INT, NSOBJECT, BASE_META, RETAIN):
        got.label(f"slot.{plain(symbol)}").bind(symbol)

    def klass(label, *, superclass=None, sizes=(3, 10, 0), fields=(0, 0), methods=None, overrides=(), flags=0,
              resilient=False, singleton=False, generic=False, listed=True):
        flags |= 0x50 | (0x80 if generic else 0) | (0x20000000 if resilient else 0) | (0x10000 if singleton else 0)
        flags |= (0x80000000 if methods is not None else 0) | (0x40000000 if overrides else 0)
        if superclass is not None:
            typeref.label(f"super.{label}").mangled(*superclass)
        context(parts, label, flags)
        const.rel(None).rel(None).rel(None if superclass is None else f"super.{label}")
        const.u32(sizes[0], sizes[1], sizes[2], fields[0], fields[1])
        if generic:
            const.u32(0, 0).u16(1, 0, 1, 0).label(f"{label}.params").u8(0x80).align(4)
        if resilient:
            const.u32(0)
        if singleton:
            const.rel("rodata").rel("rodata").rel("fn.done")
        if methods is not None:
            offset, entries = methods
            const.label(f"{label}.vtable").u32(offset, len(entries))
            for index, (word, target) in enumerate(entries):
                const.label(f"{label}.m{index}").u32(word).rel(target)
        if overrides:
            const.label(f"{label}.otable").u32(len(overrides))
            for index, (owner, method, target) in enumerate(overrides):
                const.label(f"{label}.o{index}")
                for reference in (owner, method):
                    const.rel(reference, 1 if reference.startswith("slot.") else 0)
                const.rel(target)
        if listed:
            parts["types"].label(f"rec.{label}").rel(label)

    METHOD, INIT, ASYNC_GETTER = 0x10, 0x01, 0x52
    klass("Root", sizes=(3, 13, 3), fields=(1, 12), methods=(10, [(METHOD, "fn.r0"), (ASYNC_GETTER, "rec.r1")]))
    klass("Child", superclass=[(1, "Root")], sizes=(3, 16, 3), fields=(1, 15), methods=(13, [(METHOD, "fn.c0"), (INIT, None)]),
          overrides=[("Root", "Root.m0", "fn.c1")])
    klass("Grandchild", superclass=[(1, "Child")], sizes=(3, 16, 0), overrides=[("Root", "Root.m0", "fn.g0")])
    klass("Solo", sizes=(3, 14, 4), fields=(1, 12), methods=(10, [(METHOD, "fn.s0"), (INIT, "fn.s1")]))
    klass("OutSym", superclass=[(2, "slot.base")], sizes=(3, 12, 1), methods=(11, [(METHOD, "fn.out")]),
          overrides=[("slot.base", "slot.foo", "fn.foo"), ("slot.base", "slot.bar", "fn.x0")])
    klass("OutName", superclass=["So8NSObjectC"])
    klass("Loop", superclass=[(1, "Loop")])
    klass("Once", sizes=(3, 11, 1), methods=(10, [(METHOD, "fn.once")]), singleton=True)
    klass("Gen", sizes=(3, 13, 3), fields=(1, 12), methods=(11, [(METHOD, "fn.gen")]), generic=True)
    klass("Res", superclass=[(1, "Root")], sizes=(3, 1, 1), methods=(0, [(METHOD, "fn.res")]), resilient=True,
          overrides=[("Root", "Root.m0", "fn.res0")])
    klass("Lost")
    klass("Under", superclass=[(1, "Res")], sizes=(3, 12, 0))
    klass("Twice")
    klass("Odd")
    klass("Texted")

    # -- value types
    def value(label, kind, *, pattern=None, listed=True):
        flags = (0x51 if kind == "struct" else 0x52) | (0x80 if pattern else 0)
        context(parts, label, flags)
        const.rel(None).rel(None).u32(0, 0)
        if pattern:
            const.label(f"{label}.refs").rel("rodata").rel(pattern)
            const.u16(1, 0, 1, 0).u8(0x80).align(4)
        if listed:
            parts["types"].label(f"rec.{label}").rel(label)

    value("Point", "struct")
    value("Alias", "struct")
    value("Choice", "enum")
    value("Unit", "struct")
    value("Box", "struct", pattern="pattern.Box")
    value("Raw", "struct", pattern="pattern.Raw")
    value("Later", "struct", pattern="pattern.Later")
    value("Bare", "struct")
    value("Skew", "struct")
    for label, target in (("Box", "vwt.box"), ("Raw", "slot." + plain(INTWV)), ("Later", "vwt.later")):
        const.align(4).label(f"pattern.{label}").u32(0, 0, 0)
        const.label(f"pattern.{label}.vwt").rel(target, 1 if target.startswith("slot.") else 0)

    # -- class metadata
    def record(label, superclass, size, extra, *, descriptor=None, name=None, section=meta):
        name = name or label
        section.label(f"{name}.start").u64(0)
        section.rebase("fn.destroy").bind(BOXWV)
        section.label(f"{name}.a").bind(ROOT_OBJECT)
        if superclass is None:
            section.u64(0)
        elif isinstance(superclass, tuple):
            section.rebase(*superclass)
        else:
            section.bind(superclass)
        section.bind(CACHE).u64(0).rebase("rodata", 2).u64(2).u64(0x700000010)
        section.u32(P + 8 * size, P)
        section.rebase(descriptor or label).u64(0)
        for word in extra:
            if isinstance(word, int):
                section.u64(word)
            elif word.startswith("slot:"):
                section.bind(word[5:])
            else:
                section.rebase(word)
        section.label(f"{name}.end")

    record("Root", ROOT_OBJECT, 13, ["fn.r0", "rec.r1", 16])
    record("Child", ("Root.a",), 16, ["fn.c1", "rec.r1", 16, "fn.c0", 0, 24])
    record("Grandchild", ("Child.a",), 16, ["fn.g0", "rec.r1", 16, "fn.c0", 0, 24])
    record("Solo", ROOT_OBJECT, 14, ["fn.s0", "fn.s1", 16, 0x200000001])
    record("OutSym", BASE_META, 12, ["fn.x1", "fn.out"])
    record("OutName", ("rodata",), 10, [])
    record("Loop", ("Loop.a",), 10, [])
    record("Once", ROOT_OBJECT, 11, ["fn.once"])
    record("Gen", ROOT_OBJECT, 13, ["slot:" + INT, "fn.gen", 16])
    record("Under", None, 12, ["fn.x0", "rec.r1"])
    record("Twice", ROOT_OBJECT, 10, [])
    record("Twice", ROOT_OBJECT, 10, [], name="Twice2")
    # An address point at 4 modulo 8: chains step by four bytes, so the slots still resolve.
    meta.u32(0)
    record("Odd", ROOT_OBJECT, 10, [])
    meta.align(8)

    # -- value metadata: the table, the kind, the descriptor
    def values(label, table, kind, *, name=None):
        name = name or label
        if table.startswith("slot:"):
            meta.label(f"{name}.vwt").bind(table[5:])
        else:
            meta.label(f"{name}.vwt").rebase(table)
        meta.label(f"{name}.a").u64(kind).rebase(label)

    values("Point", "vwt.point", 0x200)
    values("Alias", "vwt.point", 0x200)
    values("Choice", "vwt.choice", 0x201)
    values("Unit", "slot:" + UNITWV, 0x200)
    meta.u32(0)
    values("Skew", "vwt.point", 0x200)
    meta.align(8)

    # -- value witness tables
    def witnesses(label, functions, size, stride, flags, extra, spare=0):
        meta.label(label)
        for target in functions:
            if target.startswith("slot:"):
                meta.bind(target[5:])
            else:
                meta.rebase(target)
        meta.u64(size, stride).u32(flags, extra)

    eight = [f"fn.x{i}" for i in range(2, 10)]
    witnesses("vwt.point", ["slot:" + RETAIN, *eight[1:]], 8, 8, 7, 0)
    witnesses("vwt.choice", eight, 1, 1, 0x200000, 254)
    for target in ("fn.x2", "fn.x3", "fn.x4"):
        meta.rebase(target)
    witnesses("vwt.box", eight, 0, 1, 0, 0)
    meta.u64(0, 0, 0)
    witnesses("vwt.later", eight, 8, 0, 0x400007, 0)
    witnesses("vwt.spare", eight, 8, 8, 7, 0)
    # the last 88 bytes of a page of __DATA_CONST are not all mapped from here on
    meta.label("meta.end")

    # -- metadata in __TEXT
    record("Texted", ROOT_OBJECT, 10, [], section=const.align(8))

    a = Assembled(image, {("__TEXT", "__text"): PURE})
    return a, classes_model(a)


def method_slot(a, m, table, kind, source, content, offset, owner, index, role, **keys):
    flags = {"method": {"instance": True}, "init": {}, "getter": {"instance": True, "async": True}}[role]
    if offset is None:
        keys.setdefault("reason", "resilientSuperclass")
    m.slot(a, table, kind, source, content, offset=offset, role=role, **flags, declaring=a.h(owner),
           declaration=a.h(f"{owner}.m{index}"), index=index, **keys)


def fixed_words(a, m, name, size, superclass):
    """The slots of the thirteen words of §3.4 that have a role."""
    table = f"{name}.a"
    words = {-24: NULL, -16: function(a, "fn.destroy"), -8: imported(BOXWV), 0: imported(ROOT_OBJECT), 8: superclass,
             16: imported(CACHE), 24: NULL, 32: local(a, ("rodata", 2)), 40: integer(2), 48: integer(0x700000010),
             56: integer(P + 8 * size | P << 32), 64: local(a, name.rstrip("2")), 72: NULL}
    for offset, content in words.items():
        m.slot(a, table, "class", (table, offset), content, offset=offset, role=FIXED[offset])


def field(a, m, name, offset, owner, content):
    m.slot(a, f"{name}.a", "class", (f"{name}.a", offset), content, offset=offset, role="fieldOffset", declaring=a.h(owner), index=0)


def word(a, m, name, offset, content, **keys):
    m.slot(a, f"{name}.a", "class", (f"{name}.a", offset), content, offset=offset, **keys)


def class_table(a, m, name, size, **keys):
    m.table(a, f"{name}.a", "class", start=a.h((f"{name}.a", -P)), end=a.h((f"{name}.a", 8 * size)), type=a.h(name), **keys)


def value_table(a, m, label, types, size, stride, flags, extra, functions, **keys):
    enum = bool(flags & 0x200000)
    names = OPERATIONS + (ENUM_OPERATIONS if enum else ())
    length = 112 if enum else 88
    m.table(a, label, "valueWitness", end=a.h((label, length)), types=sorted((a.h(t) for t in types), key=lambda x: int(x, 16)),
            size=size, stride=stride, flags=flags, extraInhabitants=extra, **keys)
    offsets = [8 * i for i in range(8)] + ([0x58, 0x60, 0x68] if enum else [])
    for offset, role, content in zip(offsets, names, functions):
        m.slot(a, label, "valueWitness", (label, offset), content, offset=offset, role=role)
    for offset, role, value in ((0x40, "size", size), (0x48, "stride", stride), (0x50, "flagsAndExtraInhabitantCount", flags | extra << 32)):
        m.slot(a, label, "valueWitness", (label, offset), integer(value), offset=offset, role=role)


def classes_model(a):
    m = Model()
    m.sections = sections(a, 24, 0, 0)
    for name in ("Root", "Child", "Grandchild", "Solo", "OutSym", "OutName", "Loop", "Once", "Gen"):
        m.type(a, name, "class", metadata=[a.h(f"{name}.a")])
    m.type(a, "Res", "class", reason="resilientSuperclass")
    m.type(a, "Under", "class", metadata=[a.h("Under.a")])
    m.type(a, "Lost", "class", reason="notFound")
    m.type(a, "Twice", "class", reason="severalMetadata")
    m.type(a, "Odd", "class", reason="notFound")
    m.type(a, "Texted", "class", reason="notFound")
    m.table(a, "Lost", "class", "unknown", reason="notFound", type=a.h("Lost"))
    m.table(a, "Twice", "class", "unknown", reason="severalMetadata", type=a.h("Twice"))
    m.table(a, "Odd", "class", "unknown", reason="notFound", type=a.h("Odd"))
    m.table(a, "Texted", "class", "unknown", reason="notFound", type=a.h("Texted"))
    m.table(a, "Loop.a", "class", "unknown", reason="chain", type=a.h("Loop"), chainBroken=True)

    root_object = imported(ROOT_OBJECT)
    class_table(a, m, "Root", 13)
    fixed_words(a, m, "Root", 13, root_object)
    method_slot(a, m, "Root.a", "class", ("Root.a", 80), function(a, "fn.r0"), 80, "Root", 0, "method")
    method_slot(a, m, "Root.a", "class", ("Root.a", 88), asynchronous(a, "rec.r1", "fn.r1", 32), 88, "Root", 1, "getter")
    field(a, m, "Root", 96, "Root", integer(16))

    def inherited(name, first, implementing):
        fixed_words(a, m, name, 16, local(a, "Root.a" if name == "Child" else "Child.a"))
        method_slot(a, m, f"{name}.a", "class", (f"{name}.a", 80), function(a, first), 80, "Root", 0, "method",
                    implementing=a.h(implementing))
        method_slot(a, m, f"{name}.a", "class", (f"{name}.a", 88), asynchronous(a, "rec.r1", "fn.r1", 32), 88, "Root", 1, "getter")
        field(a, m, name, 96, "Root", integer(16))
        method_slot(a, m, f"{name}.a", "class", (f"{name}.a", 104), function(a, "fn.c0"), 104, "Child", 0, "method")
        method_slot(a, m, f"{name}.a", "class", (f"{name}.a", 112), NULL, 112, "Child", 1, "init")
        field(a, m, name, 120, "Child", integer(24))

    class_table(a, m, "Child", 16, chain=[a.h("Root")])
    inherited("Child", "fn.c1", "Child")
    class_table(a, m, "Grandchild", 16, chain=[a.h("Child"), a.h("Root")])
    inherited("Grandchild", "fn.g0", "Grandchild")

    class_table(a, m, "Solo", 14)
    fixed_words(a, m, "Solo", 14, root_object)
    method_slot(a, m, "Solo.a", "class", ("Solo.a", 80), function(a, "fn.s0"), 80, "Solo", 0, "method")
    method_slot(a, m, "Solo.a", "class", ("Solo.a", 88), function(a, "fn.s1"), 88, "Solo", 1, "init")
    field(a, m, "Solo", 96, "Solo", integer(16))
    word(a, m, "Solo", 104, integer(0x200000001))

    class_table(a, m, "OutSym", 12, outside=plain(BASE_NOMINAL), unread=["outsideMethods"])
    fixed_words(a, m, "OutSym", 12, imported(BASE_META))
    word(a, m, "OutSym", 80, function(a, "fn.x1"))
    method_slot(a, m, "OutSym.a", "class", ("OutSym.a", 88), function(a, "fn.out"), 88, "OutSym", 0, "method")
    m.slot(a, "OutSym.a", "class", "OutSym.o0", function(a, "fn.foo"), reason="outsideImage",
           declaringSymbol=plain(BASE_NOMINAL), declarationSymbol=plain(FOO))
    m.slot(a, "OutSym.a", "class", "OutSym.o1", function(a, "fn.x0"), reason="outsideImage",
           declaringSymbol=plain(BASE_NOMINAL), declarationSymbol=plain(BAR))

    class_table(a, m, "OutName", 10, outside="So8NSObjectC")
    fixed_words(a, m, "OutName", 10, local(a, "rodata"))

    class_table(a, m, "Once", 11, provisional=True, dynamic=["incompleteMetadata"])
    fixed_words(a, m, "Once", 11, root_object)
    method_slot(a, m, "Once.a", "class", ("Once.a", 80), function(a, "fn.once"), 80, "Once", 0, "method")

    class_table(a, m, "Gen", 13, provisional=True, dynamic=["genericClass"])
    fixed_words(a, m, "Gen", 13, root_object)
    word(a, m, "Gen", 80, imported(INT), role="genericArgument", declaring=a.h("Gen"), index=0)
    method_slot(a, m, "Gen.a", "class", ("Gen.a", 88), function(a, "fn.gen"), 88, "Gen", 0, "method")
    field(a, m, "Gen", 96, "Gen", integer(16))
    m.table(a, "Gen", "runtimeClass", dynamic=["genericClass"], type=a.h("Gen"))
    method_slot(a, m, "Gen", "runtimeClass", "Gen.m0", function(a, "fn.gen"), 88, "Gen", 0, "method")

    m.table(a, "Res", "runtimeClass", dynamic=["resilientSuperclass"], type=a.h("Res"), chain=[a.h("Root")])
    method_slot(a, m, "Res", "runtimeClass", "Res.o0", function(a, "fn.res0"), 80, "Root", 0, "method", implementing=a.h("Res"))
    method_slot(a, m, "Res", "runtimeClass", "Root.m1", asynchronous(a, "rec.r1", "fn.r1", 32), 88, "Root", 1, "getter")
    method_slot(a, m, "Res", "runtimeClass", "Res.m0", function(a, "fn.res"), None, "Res", 0, "method")

    class_table(a, m, "Under", 12, chain=[a.h("Res"), a.h("Root")], dynamic=["resilientSuperclass"])
    fixed_words(a, m, "Under", 12, NULL)
    method_slot(a, m, "Under.a", "class", ("Under.a", 80), function(a, "fn.x0"), 80, "Root", 0, "method", implementing=a.h("Res"))
    method_slot(a, m, "Under.a", "class", ("Under.a", 88), asynchronous(a, "rec.r1", "fn.r1", 32), 88, "Root", 1, "getter")
    method_slot(a, m, "Under.a", "class", "Res.m0", function(a, "fn.res"), None, "Res", 0, "method")

    m.type(a, "Point", "struct", metadata=[a.h("Point.a")], valueWitnessTable=a.h("vwt.point"))
    m.type(a, "Alias", "struct", metadata=[a.h("Alias.a")], valueWitnessTable=a.h("vwt.point"))
    m.type(a, "Choice", "enum", metadata=[a.h("Choice.a")], valueWitnessTable=a.h("vwt.choice"))
    m.type(a, "Unit", "struct", metadata=[a.h("Unit.a")], valueWitnessSymbol=plain(UNITWV))
    m.type(a, "Box", "struct", reason="generic", valueWitnessTable=a.h("vwt.box"))
    m.type(a, "Raw", "struct", reason="generic", valueWitnessSymbol=plain(INTWV))
    m.type(a, "Later", "struct", reason="generic", valueWitnessTable=a.h("vwt.later"))
    m.type(a, "Bare", "struct", reason="notFound")
    m.type(a, "Skew", "struct", reason="notFound")
    eight = [function(a, f"fn.x{i}") for i in range(2, 10)]
    value_table(a, m, "vwt.point", ["Point", "Alias"], 8, 8, 7, 0, [imported(RETAIN), *eight[1:]])
    value_table(a, m, "vwt.choice", ["Choice"], 1, 1, 0x200000, 254, eight + eight[:3])
    value_table(a, m, "vwt.box", ["Box"], 0, 1, 0, 0, eight)
    value_table(a, m, "vwt.later", ["Later"], 8, 0, 0x400007, 0, eight, provisional=True, dynamic=["incompleteValue"])
    return m


# ------------------------------------------------------------------ the cases of image 1


def classes_cases():
    a, _ = IMAGES[CLASSES]

    def add(name, rule, why, edits=(), change=None):
        case(CLASSES, name, rule, why, edits, change)

    def lose(name, reason="notFound"):
        """The class has no metadata: its table is unknown, at the descriptor."""
        def change(a, m):
            m.remove_table(a, f"{name}.a", "class")
            del m.types[a.h(name)]["metadata"]
            m.types[a.h(name)]["reason"] = reason
            m.table(a, name, "class", "unknown", reason=reason, type=a.h(name))
        return change

    add("base-classes", "2-7", "the image as it is")

    # §2 classes, on Solo, which no other class leads to
    size = ("Solo.a", 56)
    add("isa-unresolved", "2", "the pointer slot at a does not resolve", [a.rebase("Solo.a", 0x200000000)], lose("Solo"))
    add("data-bit1-clear", "2", "bit 1 of the data word", [a.rebase(("Solo.a", 32), "rodata")], lose("Solo"))
    add("data-bit0-set", "2", "bit 0 of the data word", [a.rebase(("Solo.a", 32), ("rodata", 3))], lose("Solo"))
    add("data-imported", "2", "the data word is not a local address", [a.bind(("Solo.a", 32), RETAIN)], lose("Solo"))
    add("address-point-below-24", "2", "p is 16", [a.write(size, struct.pack("<II", 16 + 112, 16)), a.u32(("Solo", 24), 2)], lose("Solo"))
    add("address-point-odd", "2", "p is 28", [a.write(size, struct.pack("<II", 28 + 112, 28))], lose("Solo"))
    add("size-below-80", "2", "z - p is 72", [a.write(size, struct.pack("<II", P + 72, P)), a.u32(("Solo", 28), 9)], lose("Solo"))
    add("size-odd", "2", "z - p is no multiple of 8", [a.write(size, struct.pack("<II", P + 116, P))], lose("Solo"))
    add("metadata-unmapped", "2", "z bytes are not mapped",
        [a.write(size, struct.pack("<II", P + 8 * 0x10000, P)), a.u32(("Solo", 28), 0x10000)], lose("Solo"))
    add("descriptor-negative-size", "2", "p is not 8 times the u32 at 24", [a.u32(("Solo", 24), 4)], lose("Solo"))
    add("descriptor-positive-size", "2", "z - p is not 8 times the u32 at 28", [a.u32(("Solo", 28), 15)], lose("Solo"))

    def bare_generic(a, m):
        m.remove_table(a, "Gen.a", "class")
        del m.types[a.h("Gen")]["metadata"]
        m.types[a.h("Gen")]["reason"] = "generic"
    add("generic-class-without-metadata", "2 3.2", "only the runtime table is left", [a.rebase(("Gen.a", 32), "rodata")], bare_generic)

    # §2 structs and enums
    def valueless(name, table, others):
        def change(a, m):
            row = m.types[a.h(name)]
            del row["metadata"]
            row.pop("valueWitnessTable", None)
            row.pop("valueWitnessSymbol", None)
            row["reason"] = "notFound"
            if table:
                if others:
                    m.tables[f"{a.h(table)}|valueWitness|"]["types"] = sorted((a.h(o) for o in others), key=lambda x: int(x, 16))
                else:
                    m.remove_table(a, table, "valueWitness")
        return change

    add("struct-kind-of-an-enum", "2", "0x201 in front of a struct", [a.write("Point.a", struct.pack("<Q", 0x201))],
        valueless("Point", "vwt.point", ["Alias"]))
    add("enum-kind-of-a-struct", "2", "0x200 in front of an enum", [a.write("Choice.a", struct.pack("<Q", 0x200))],
        valueless("Choice", "vwt.choice", []))
    add("vwt-symbol-not-wv", "2", "the imported symbol does not end in WV", [a.bind("Unit.vwt", RETAIN)], valueless("Unit", None, []))
    add("vwt-is-no-table", "2 5", "the local address is no value witness table", [a.rebase("Point.vwt", "rodata")],
        valueless("Point", "vwt.point", ["Alias"]))
    add("vwt-of-a-shared-table-fails", "2 5", "a failing check removes it for every type", [a.u32(("vwt.point", 0x50), 0x107)],
        lambda a, m: (valueless("Point", "vwt.point", ["Alias"])(a, m), valueless("Alias", "vwt.point", [])(a, m)))

    def second(a, m):
        row = m.types[a.h("Point")]
        del row["metadata"], row["valueWitnessTable"]
        row["reason"] = "severalMetadata"
        m.tables[f"{a.h('vwt.point')}|valueWitness|"]["types"] = [a.h("Alias")]
    add("struct-several-metadata", "2", "a second record of a type that is not generic",
        [a.rebase(("Alias.a", 8), "Point")],
        lambda a, m: (second(a, m), valueless("Alias", None, [])(a, m), m.remove_table(a, "vwt.point", "valueWitness")))

    def generic_two(a, m):
        m.types[a.h("Box")].pop("reason")
        m.types[a.h("Box")]["metadata"] = [a.h("Point.a"), a.h("Alias.a")]
        for name in ("Point", "Alias"):
            row = m.types[a.h(name)]
            del row["metadata"], row["valueWitnessTable"]
            row["reason"] = "notFound"
        m.tables[f"{a.h('vwt.point')}|valueWitness|"]["types"] = [a.h("Box")]
    add("generic-struct-two-metadata", "2 5", "a generic type can have several; their table is no key of the type",
        [a.rebase(("Point.a", 8), "Box"), a.rebase(("Alias.a", 8), "Box")], generic_two)

    # §3.1 chain
    add("superclass-declined", "3.2 chain", "M declines the superclass name", [a.write("super.OutName", b"\x80")],
        lambda a, m: m.decline(a, "OutName.a", "class", "chain", chainBroken=True, outside=None))

    def ends_early(a, m):
        m.decline(a, "Child.a", "class", "chain", chainBroken=True, chain=None)
        m.decline(a, "Grandchild.a", "class", "chain", chainBroken=True, chain=[a.h("Child")])
    add("superclass-declined-further-back", "3.2 chain", "the classes in front of the break are kept",
        [a.rel(("Child", 20), "bad.name")], ends_early)

    def lost_child(a, m):
        lose("Child")(a, m)
        m.tables[f"{a.h('Child')}|class|"]["chain"] = [a.h("Root")]
        m.decline(a, "Grandchild.a", "class", "superclassDisagrees")
    add("subclass-without-metadata", "3.2", "an unknown table keeps its chain", [a.rebase(("Child.a", 32), "rodata")], lost_child)

    def lost_and_broken(a, m):
        m.tables[f"{a.h('Lost')}|class|"]["chainBroken"] = True
    add("broken-chain-without-metadata", "3.2", "chainBroken under another reason", [a.rel(("Lost", 20), "bad.name")], lost_and_broken)

    def undeclared(a, m):
        del m.types[a.h("Lost")]
        m.remove_table(a, "Lost", "class")
        for section in m.sections:
            if section["name"] == "__swift5_types":
                section["read"] -= 1
                section["declined"] = {"nullReference": 1}
    add("type-record-declined", "7 sections", "a type that M declines is in no list but is counted", [a.u32("rec.Lost", 0)], undeclared)

    # §3.2 reasons in their order
    def decline(tables, reason):
        def change(a, m):
            for place, kind in tables:
                m.decline(a, place, kind, reason)
        return change

    roots = [("Root.a", "class"), ("Child.a", "class"), ("Grandchild.a", "class"), ("Res", "runtimeClass"), ("Under.a", "class")]
    add("methods-unmapped", "3.2 notLocated", "F declines the method table of a class of the chain",
        [a.u32(("Solo.vtable", 4), 0x100000)], decline([("Solo.a", "class")], "notLocated"))
    add("root-methods-unmapped", "3.2 notLocated", "every class behind it", [a.u32(("Root.vtable", 4), 0x100000)], decline(roots, "notLocated"))
    add("overrides-unmapped", "3.2 notLocated", "F declines the override table", [a.u32("Grandchild.otable", 0x100000)],
        decline([("Grandchild.a", "class")], "notLocated"))

    # §3.2 overrides that do not say which slot they fill
    add("override-method-unknown", "3.2 overrideUnresolved", "the method leads to a local address that is no method",
        [a.rel(("OutSym.o0", 4), "rodata")], decline([("OutSym.a", "class")], "overrideUnresolved"))
    behind = [("Res", "runtimeClass"), ("Under.a", "class")]
    add("override-method-unknown-at-run-time", "3.2 overrideUnresolved",
        "the method of the base class would stand in the slot that the runtime overrides",
        [a.rel(("Res.o0", 4), "rodata")], decline(behind, "overrideUnresolved"))
    add("override-method-missing", "3.2 overrideUnresolved", "the method is a null reference", [a.u32(("Res.o0", 4), 0)],
        decline(behind, "overrideUnresolved"))
    add("override-class-missing", "3.2 overrideUnresolved", "the class is a null reference", [a.u32("Res.o0", 0)],
        decline(behind, "overrideUnresolved"))
    add("override-of-another-class", "3.2 overrideUnresolved", "a method of a class that is not behind it",
        [a.rel("Grandchild.o0", "Solo"), a.rel(("Grandchild.o0", 4), "Solo.m0")],
        decline([("Grandchild.a", "class")], "overrideUnresolved"))
    add("override-of-its-own-method", "3.2 overrideUnresolved", "the class itself is not behind it",
        [a.rel("Child.o0", "Child"), a.rel(("Child.o0", 4), "Child.m0")],
        decline([("Child.a", "class"), ("Grandchild.a", "class")], "overrideUnresolved"))
    add("override-repeated", "3.2 overrideUnresolved", "two overrides of one method",
        [a.rel(("OutSym.o1", 4), "slot.foo", indirect=True)], decline([("OutSym.a", "class")], "overrideUnresolved"))

    def generic_child(a, m):
        m.decline(a, "Gen.a", "class", "superclassDisagrees", chain=[a.h("Root")])
        m.decline(a, "Gen", "runtimeClass", "methodsOverlap", chain=[a.h("Root")])
    add("methods-overlap-at-run-time", "3.2 methodsOverlap", "a table that the runtime builds",
        [a.rel(("Gen", 20), "super.Child"), a.u32("Gen.vtable", 10)], generic_child)

    def overrides_gone(a, m):
        m.decline(a, "Gen", "runtimeClass", "defaultOverrides")
    add("default-overrides", "3.2 defaultOverrides", "only the runtime table", [a.u32("Gen", 0x804000D0)], overrides_gone)
    add("root-word-local", "3.2 superclassDisagrees", "no superclass, but a local address", [a.rebase(("Solo.a", 8), "rodata")],
        decline([("Solo.a", "class")], "superclassDisagrees"))
    add("superclass-wrong-metadata", "3.2 superclassDisagrees", "metadata of another class", [a.rebase(("Child.a", 8), "Solo.a")],
        decline([("Child.a", "class")], "superclassDisagrees"))
    add("superclass-imported", "3.2 superclassDisagrees", "an import where the chain has a class", [a.bind(("Child.a", 8), ROOT_OBJECT)],
        decline([("Child.a", "class")], "superclassDisagrees"))
    add("superclass-empty", "3.2", "an empty superclass word disagrees with nothing", [a.plain_word(("Child.a", 8), 0)],
        lambda a, m: m.change(a, "Child.a", "class", ("Child.a", 8), NULL))
    add("objc-superclass-imported", "3.2", "So: an imported symbol agrees", [a.bind(("OutName.a", 8), NSOBJECT)],
        lambda a, m: m.change(a, "OutName.a", "class", ("OutName.a", 8), imported(NSOBJECT)))
    add("method-outside-metadata", "3.2 methodOutsideMetadata", "a method at offset 72", [a.u32("Solo.vtable", 9)],
        decline([("Solo.a", "class")], "methodOutsideMetadata"))
    add("methods-overlap", "3.2 methodsOverlap", "two methods at one offset", [a.u32("Child.vtable", 10)],
        decline([("Child.a", "class"), ("Grandchild.a", "class")], "methodsOverlap"))

    # §3.3 method slots
    def held(content):
        return lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 80), content(a))

    at = ("Solo.a", 80)
    add("method-integer", "3.3 6", "an integer in a method slot", [a.plain_word(at, 5)], held(lambda a: unknown("slotNotAFixup")))
    add("method-empty", "3.3", "an empty method slot", [a.plain_word(at, 0)], held(lambda a: NULL))
    add("method-imported", "3.3", "an imported function", [a.bind(at, RETAIN)], held(lambda a: imported(RETAIN)))
    add("method-not-code", "3.3", "a local address that is no code", [a.rebase(at, "rodata")], held(lambda a: unknown("notCode")))
    add("method-misaligned", "3.3", "code at 2 modulo 4", [a.rebase(at, ("fn.s0", 2))], held(lambda a: unknown("misalignedAddress")))
    add("async-method-record-empty", "3.3 6", "the async record holds no function", [a.u32("rec.r1", 0)],
        lambda a, m: [m.change(a, t, k, s, unknown("nullReference")) for t, k, s in (
            ("Root.a", "class", ("Root.a", 88)), ("Child.a", "class", ("Child.a", 88)),
            ("Grandchild.a", "class", ("Grandchild.a", 88)), ("Res", "runtimeClass", "Root.m1"),
            ("Under.a", "class", ("Under.a", 88)))])

    # §3.4 roles
    add("field-offset-on-method", "3.4", "a method slot comes before fieldOffset", [a.u32(("Solo", 40), 10)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 96), role=None, declaring=None, index=None))
    add("field-offset-on-fixed", "3.4", "a fixed role comes before fieldOffset", [a.u32(("Solo", 40), 7)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 96), role=None, declaring=None, index=None))
    add("field-offsets-past-the-end", "3.4", "a role outside the extent gives no slot", [a.u32(("Solo", 36), 9)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 104), role="fieldOffset", declaring=a.h("Solo"), index=1))
    def two_classes(a, m):
        for name in ("Child.a", "Grandchild.a"):
            for offset in (96, 120):
                m.change(a, name, "class", (name, offset), role=None, declaring=None, index=None)
    add("field-offsets-of-two-classes", "3.4", "one rule gives a word to two classes", [a.u32(("Child", 40), 12)], two_classes)
    add("field-offset-vector-zero", "3.4", "o is 0", [a.u32(("Solo", 40), 0)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 96), role=None, declaring=None, index=None))
    add("field-offset-on-generic-argument", "3.4", "fieldOffset comes before genericArgument", [a.u32(("Gen", 40), 10)],
        lambda a, m: (m.change(a, "Gen.a", "class", ("Gen.a", 80), role="fieldOffset"),
                      m.change(a, "Gen.a", "class", ("Gen.a", 96), role=None, declaring=None, index=None)))

    def no_generic(a, m):
        m.decline(a, "Gen.a", "class", "notLocated")
        m.decline(a, "Gen", "runtimeClass", "notLocated")
    add("generic-context-declined", "3.2 notLocated 3.4", "M declines generic", [a.write("Gen.params", b"\x40")], no_generic)

    # §6 content, in a word without a role
    spare = ("Solo.a", 104)

    def rest(content):
        return lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", 104), content(a))

    add("word-import", "6", "import", [a.bind(("Solo.a", -8), RETAIN)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", -8), imported(RETAIN)))
    add("word-code", "6", "a function entry", [a.rebase(("Solo.a", -8), "fn.x0")],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", -8), function(a, "fn.x0")))
    add("word-inside-code", "6", "not a function entry", [a.rebase(("Solo.a", -8), ("fn.x0", 2))],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", -8), local(a, ("fn.x0", 2))))
    add("word-tagged", "6", "another reason than slotNotAFixup", [a.rebase(("Solo.a", -8), "rodata", tag=1)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", -8), unknown("taggedPointer")))
    add("word-unmapped-target", "6", "a rebase that leads nowhere", [a.rebase(("Solo.a", -8), 0x200000000)],
        lambda a, m: m.change(a, "Solo.a", "class", ("Solo.a", -8), unknown("unmappedAddress")))
    add("word-zero", "6", "null", [a.write(spare, bytes(8))], rest(lambda a: NULL))

    # §5 value witness tables, behind the pattern of a generic type
    def box(reason=None, table=None):
        def change(a, m):
            row = m.types[a.h("Box")]
            del row["valueWitnessTable"]
            if reason:
                row["valueWitnessReason"] = reason
            m.remove_table(a, "vwt.box", "valueWitness")
        return change

    pattern, refs = "pattern.Box.vwt", ("Box.refs", 4)
    add("pattern-behind-unknown-flags", "5", "M declines trailing, so no pattern is read", [a.u32("Box", 0x2000D1)], box())
    add("pattern-reference-zero", "5", "the second reference is zero", [a.u32(refs, 0)], box())
    add("pattern-word-zero", "5", "the fourth word is zero", [a.u32(pattern, 0)], box())
    add("pattern-misaligned", "5", "the pattern at 2 modulo 4", [a.rel(refs, ("pattern.Box", 2))], box("misalignedAddress"))
    add("pattern-unmapped", "5", "the pattern is not mapped", [a.rel(refs, B.BASE + 0x1000000)], box("unmappedAddress"))
    add("pattern-word-unresolved", "5", "the fourth word leads to a slot that does not resolve",
        [a.rel(pattern, "rodata", indirect=True)], box("slotNotAFixup"))
    add("vwt-misaligned", "5 misalignedAddress", "the table at 4 modulo 8", [a.rel(pattern, ("vwt.box", 4))], box("misalignedAddress"))
    add("vwt-unmapped", "5 unmappedAddress", "88 bytes are not mapped", [a.rel(pattern, B.BASE + 0x1000000)], box("unmappedAddress"))
    add("vwt-unknown-flag", "5 valueWitnessFlags", "a flag outside 0x03fb00ff", [a.u32(("vwt.box", 0x50), 0x100)], box("valueWitnessFlags"))
    add("vwt-alignment", "5 valueWitnessFlags", "the low byte is 5", [a.u32(("vwt.box", 0x50), 5)], box("valueWitnessFlags"))
    add("vwt-stride", "5 valueWitnessStride", "a stride of 2 for no bytes", [a.write(("vwt.box", 0x48), struct.pack("<Q", 2))],
        box("valueWitnessStride"))
    add("vwt-integer-function", "5 valueWitnessFunction", "a number for a function", [a.plain_word(("vwt.box", 8), 7)],
        box("valueWitnessFunction"))
    add("vwt-empty-function", "5 valueWitnessFunction", "an empty slot holds nothing", [a.plain_word(("vwt.box", 8), 0)],
        box("valueWitnessFunction"))
    add("vwt-async-record", "5 valueWitnessFunction", "an async record is data", [a.rebase(("vwt.box", 8), "rec.r1")],
        box("valueWitnessFunction"))
    add("vwt-enum-words-empty", "5 valueWitnessFunction", "with the enum flag three more slots are read",
        [a.u32(("vwt.box", 0x50), 0x200000)], box("valueWitnessFunction"))

    def moved(a, m):
        m.types[a.h("Box")]["valueWitnessTable"] = a.h("vwt.point")
        m.remove_table(a, "vwt.box", "valueWitness")
        m.tables[f"{a.h('vwt.point')}|valueWitness|"]["types"] = sorted((a.h(t) for t in ("Point", "Alias", "Box")),
                                                                         key=lambda x: int(x, 16))
    add("vwt-shared-with-a-pattern", "5", "one table, three types", [a.rel(pattern, "vwt.point")], moved)


# ================================================================== image 2: protocols and conformances

PROTOCOLS = "synthetic-protocols"
# index: (flags, role, keys)
REQUIREMENTS = (
    (0x00, "baseProtocol", {}), (0x11, "method", {"instance": True}), (0x02, "init", {}), (0x33, "getter", {"instance": True, "async": True}),
    (0x14, "setter", {"instance": True}), (0x15, "readCoroutine", {"instance": True}), (0x16, "modifyCoroutine", {"instance": True}),
    (0x07, "associatedType", {}), (0x08, "associatedConformance", {}))


def protocols_image(made=None):
    image, parts = new_parts(made)
    const, strings, typeref, got, meta, data = (parts[k] for k in ("const", "strings", "typeref", "got", "meta", "data"))
    code(parts, *[f"fn.{name}" for name in ("m", "i", "g", "s", "r", "y", "access", "w0", "w1", "w2", "w3", "x0")])
    strings.label("names.one").text("Element")
    data.label("rec.g").rel("fn.g").u32(48)
    typeref.label("assoc.name").mangled("x")
    typeref.label("assoc.empty").u8(0)
    typeref.align(2).label("assoc.conformance").u8(0xFF, 0x07).rel("fn.access")

    def protocol(label, flags, names=None):
        context(parts, label, 0x10043)
        const.u32(0, len(flags)).rel(names)
        for index, word in enumerate(flags):
            const.label(f"{label}.r{index}").u32(word).rel(None)
        parts["protos"].label(f"rec.{label}").rel(label)

    protocol("Every", [flags for flags, _, _ in REQUIREMENTS], "names.one")
    protocol("Two", [0x11, 0x11])
    context(parts, "Point", 0x51)
    const.rel(None).rel(None).u32(0, 0)
    parts["types"].label("rec.Point").rel("Point")

    def conformance(label, protocol_label, *, table=None, slot=None, witnesses=None, generic=None):
        flags = (0x10000 if witnesses is not None else 0) | (0x20000 if generic else 0)
        const.align(4).label(label)
        if slot:
            const.rel(slot, 1)
        else:
            const.rel(protocol_label)
        const.rel("Point").rel(table).label(f"{label}.flags").u32(flags)
        if witnesses is not None:
            const.u32(len(witnesses))
            for index, (requirement, target) in enumerate(witnesses):
                const.label(f"{label}.w{index}")
                if requirement is None:
                    const.u32(0)
                else:
                    const.rel(requirement, 1 if requirement.startswith("slot.") else 0)
                const.rel(target)
        if generic:
            const.label(f"{label}.generic").u16(generic[0], generic[1]).u32(0, 0)
        parts["proto"].label(f"rec.{label}").rel(label)

    conformance("full", "Every", table="table.full")
    conformance("few", "Every", table="table.few", generic=(3, 2 << 1 | 1))
    conformance("none", "Two")
    conformance("res", "Two", witnesses=[("Two.r1", "fn.w1"), ("Two.r0", None), (None, "fn.w2"), ("Every.r1", "fn.w3")])
    conformance("both", "Two", table="table.both", witnesses=[("Two.r0", "fn.w0")], generic=(2, 0))
    conformance("fixed", "Two", table="table.fixed", witnesses=[("Two.r0", "fn.w0")])
    conformance("lib", None, slot="slot.lib", table="table.lib", witnesses=[("slot.req", "fn.w0")])

    got.label("slot.lib").bind(LIB_PROTO)
    got.label("slot.req").bind(LIB_REQUIREMENT)
    got.label("slot.retain").bind(RETAIN)

    meta.label("table.full").rebase("full")
    meta.rebase("table.few").rebase("fn.m").rebase("fn.i").rebase("rec.g").bind(RETAIN).rebase("fn.r").rebase("fn.y")
    meta.rebase("assoc.name", 1).rebase("assoc.conformance", 1)
    meta.label("table.few").rebase("few").rebase("table.full").rebase("fn.m")
    meta.label("table.both").rebase("both").rebase("fn.w0")
    meta.label("table.fixed").rebase("fixed").rebase("fn.w0").rebase("fn.w1")
    meta.label("table.lib").rebase("lib").rebase("fn.w0")

    a = Assembled(image, {("__TEXT", "__text"): PURE})
    return a, protocols_model(a)


def witness_slot(a, m, table, offset, protocol, index, content, **keys):
    _, role, flags = REQUIREMENTS[index] if protocol == "Every" else (0x11, "method", {"instance": True})
    m.slot(a, table, "protocolWitness", (table, offset), content, offset=offset, role=role, **flags, declaring=a.h(protocol),
           declaration=a.h(f"{protocol}.r{index}"), index=index, **keys)


def runtime_slot(a, m, conformance, element, index, content):
    m.slot(a, conformance, "runtimeWitness", f"{conformance}.w{element}", content, offset=8 * (index + 1), role="method",
           instance=True, declaring=a.h("Two"), declaration=a.h(f"Two.r{index}"), index=index)


def protocols_model(a):
    m = Model()
    m.sections = sections(a, 1, 2, 7)
    m.type(a, "Point", "struct", reason="notFound")

    def identity(conformance, protocol):
        keys = {"conformance": a.h(conformance), "type": a.h("Point")}
        if protocol:
            keys["protocol"] = a.h(protocol)
        else:
            keys["protocolSymbol"] = plain(LIB_PROTO)
        return keys

    def witness_table(conformance, protocol, words, **keys):
        table = f"table.{conformance}"
        m.table(a, table, "protocolWitness", end=a.h((table, 8 * words)), **identity(conformance, protocol), **keys)
        m.slot(a, table, "protocolWitness", table, local(a, conformance), offset=0, role="conformanceDescriptor")

    witness_table("full", "Every", 10)
    contents = [
        {**local(a, "table.few"), "witnessTable": a.h("table.few")},
        function(a, "fn.m"), function(a, "fn.i"), asynchronous(a, "rec.g", "fn.g", 48), imported(RETAIN), function(a, "fn.r"),
        function(a, "fn.y"),
        {**local(a, ("assoc.name", 1)), "typeName": a.h("assoc.name")},
        {**local(a, ("assoc.conformance", 1)), "typeName": a.h("assoc.conformance"), "accessor": a.h("fn.access")}]
    for index, content in enumerate(contents):
        witness_slot(a, m, "table.full", 8 * (index + 1), "Every", index, content)

    witness_table("few", "Every", 3, provisional=True, dynamic=["genericWitnessTable"], privateWords=2,
                  unread=["requirementsBeyondEnd"])
    witness_slot(a, m, "table.few", 8, "Every", 0, {**local(a, "table.full"), "witnessTable": a.h("table.full")})
    witness_slot(a, m, "table.few", 16, "Every", 1, function(a, "fn.m"))

    both = ["genericWitnessTable", "resilientWitnesses"]
    witness_table("both", "Two", 2, provisional=True, dynamic=both, privateWords=0, unread=["requirementsBeyondEnd"])
    defaults = ["requirementDefaults"]
    witness_slot(a, m, "table.both", 8, "Two", 0, function(a, "fn.w0"))
    m.table(a, "both", "runtimeWitness", dynamic=both, unread=defaults, **identity("both", "Two"))
    runtime_slot(a, m, "both", 0, 0, function(a, "fn.w0"))

    m.table(a, "res", "runtimeWitness", dynamic=["resilientWitnesses"], **identity("res", "Two"))
    runtime_slot(a, m, "res", 0, 1, function(a, "fn.w1"))
    runtime_slot(a, m, "res", 1, 0, NULL)
    m.slot(a, "res", "runtimeWitness", "res.w2", unknown("nullReference"))
    m.slot(a, "res", "runtimeWitness", "res.w3", unknown("requirementDescriptor"))

    m.table(a, "table.fixed", "protocolWitness", "unknown", reason="extent", **identity("fixed", "Two"))
    m.table(a, "fixed", "runtimeWitness", dynamic=["resilientWitnesses"], unread=defaults, **identity("fixed", "Two"))
    runtime_slot(a, m, "fixed", 0, 0, function(a, "fn.w0"))

    m.table(a, "table.lib", "protocolWitness", "unknown", reason="importedProtocol", **identity("lib", None))
    m.table(a, "lib", "runtimeWitness", dynamic=["resilientWitnesses"], unread=defaults, **identity("lib", None))
    content = function(a, "fn.w0")
    content["reason"] = "importedProtocol"
    m.slot(a, "lib", "runtimeWitness", "lib.w0", content, declarationSymbol=plain(LIB_REQUIREMENT))
    return m


# ------------------------------------------------------------------ the cases of image 2


def protocols_cases():
    a, _ = IMAGES[PROTOCOLS]

    def add(name, rule, why, edits=(), change=None):
        case(PROTOCOLS, name, rule, why, edits, change)

    add("base-protocols", "4 7", "the image as it is")

    def unknown_table(name, reason):
        return lambda a, m: m.decline(a, f"table.{name}", "protocolWitness", reason, conformance=name)

    add("table-header", "4 F", "the first word is not the descriptor", [a.rebase("table.full", "few")],
        unknown_table("full", "witnessTableHeader"))
    add("table-header-empty", "4 F", "an empty first word", [a.plain_word("table.full", 0)], unknown_table("full", "witnessTableHeader"))

    add("extent-generic-zero", "4 extent", "a pattern of no words", [a.write("few.generic", struct.pack("<H", 0))],
        unknown_table("few", "extent"))
    add("extent-generic-too-long", "4 extent", "more than 1 + r words", [a.write("few.generic", struct.pack("<H", 11))],
        unknown_table("few", "extent"))

    def one_word(a, m):
        m.tables[f"{a.h('table.few')}|protocolWitness|{a.h('few')}"]["end"] = a.h(("table.few", 8))
        for offset in (8, 16):
            del m.slots[f"{a.h('table.few')}|protocolWitness|{a.h(('table.few', offset))}"]
    add("pattern-of-one-word", "4", "only the descriptor", [a.write("few.generic", struct.pack("<H", 1))], one_word)

    def private(a, m):
        m.tables[f"{a.h('table.few')}|protocolWitness|{a.h('few')}"]["privateWords"] = 5
    add("private-words", "4", "the low bit is not counted", [a.write(("few.generic", 2), struct.pack("<H", 10))], private)

    # roles: every refused form
    def held(index, content):
        return lambda a, m: m.change(a, "table.full", "protocolWitness", ("table.full", 8 * (index + 1)), content(a))

    def at(index):
        return ("table.full", 8 * (index + 1))

    reason = lambda text: (lambda a: unknown(text))
    add("base-misaligned", "4 baseProtocol", "not a multiple of 8", [a.rebase(at(0), ("table.few", 4))],
        held(0, reason("misalignedAddress")))
    add("base-imported", "4 baseProtocol", "a symbol", [a.bind(at(0), RETAIN)], held(0, lambda a: imported(RETAIN)))
    add("base-empty", "4 baseProtocol", "empty", [a.plain_word(at(0), 0)], held(0, lambda a: NULL))
    add("base-integer", "4 6", "a number", [a.plain_word(at(0), 8)], held(0, reason("slotNotAFixup")))
    add("method-to-data", "4 method", "no code", [a.rebase(at(1), "rec.g")], held(1, reason("notCode")))
    add("async-getter-record-empty", "4 getter", "a record without function", [a.u32("rec.g", 0)], held(3, reason("nullReference")))
    add("setter-integer", "4 setter", "a number", [a.plain_word(at(4), 1)], held(4, reason("slotNotAFixup")))
    add("read-coroutine-tagged", "4 readCoroutine", "M 4.1 declines", [a.rebase(at(5), "fn.r", tag=1)], held(5, reason("taggedPointer")))
    form = reason("associatedTypeForm")
    add("type-without-bit", "4 associatedType", "bit 0 clear", [a.rebase(at(7), "assoc.name")], held(7, form))
    add("type-name-empty", "4 associatedType", "no character", [a.rebase(at(7), ("assoc.empty", 1))], held(7, form))
    add("type-empty", "4 associatedType", "an empty slot is settled first", [a.plain_word(at(7), 0)], held(7, lambda a: NULL))
    add("type-unmapped", "4 associatedType", "M 4.1 comes first", [a.rebase(at(7), 0x200000001)], held(7, reason("unmappedAddress")))
    form = reason("associatedConformanceForm")
    add("conformance-without-bit", "4 associatedConformance", "bit 0 clear", [a.rebase(at(8), "assoc.conformance")], held(8, form))
    add("conformance-other-kind", "4 associatedConformance", "the second byte is 9", [a.write(("assoc.conformance", 1), b"\x09")], held(8, form))
    add("conformance-no-reference", "4 associatedConformance", "a zero reference", [a.u32(("assoc.conformance", 2), 0)], held(8, form))
    add("conformance-accessor-data", "4 associatedConformance", "the accessor is no code",
        [a.rel(("assoc.conformance", 2), "rec.g")], held(8, form))

    # a requirement that M declines
    def declined(a, m):
        m.change(a, "table.both", "protocolWitness", ("table.both", 8), unknown("requirementKind:9"), role=None, instance=None)
        for conformance, element in (("both", 0), ("res", 1), ("fixed", 0)):
            row = m.slots[f"{a.h(conformance)}|runtimeWitness|{a.h(f'{conformance}.w{element}')}"]
            row.update(content="unknown", reason="requirementKind:9", state="unknown")
            for key in ("role", "instance", "function", "empty"):
                row.pop(key, None)
    add("requirement-declined", "4", "a kind that M does not know", [a.u32("Two.r0", 0x19)], declined)

    # runtime witnesses
    def declined_list(name):
        return lambda a, m: m.decline(a, name, "runtimeWitness", "unmappedAddress", conformance=name)
    add("runtime-list-unmapped", "4", "F declines the resilient witnesses", [a.u32(("res.flags", 4), 0x100000)], declined_list("res"))
    add("extent-behind-unread-witnesses", "4 extent", "M declines witnesses in front of the size",
        [a.u32(("both.flags", 4), 0x100000)],
        lambda a, m: (declined_list("both")(a, m), m.decline(a, "table.both", "protocolWitness", "extent", conformance="both")))

    add("runtime-witnesses-for-one-requirement", "4 repeatedRequirement", "two elements with one index",
        [a.rel("res.w1", "Two.r1")],
        lambda a, m: m.decline(a, "res", "runtimeWitness", "repeatedRequirement", conformance="res"))

    def left_to_the_default(a, m):
        m.tables[f"{a.h('res')}|runtimeWitness|{a.h('res')}"]["unread"] = ["requirementDefaults"]
        m.change(a, "res", "runtimeWitness", "res.w1", unknown("nullReference"), offset=None, role=None, instance=None,
                 declaring=None, declaration=None, index=None)
    add("runtime-witness-missing", "4 unread", "a requirement without an element", [a.u32("res.w1", 0)], left_to_the_default)

    def symbol_kind(a, m):
        m.change(a, "res", "runtimeWitness", "res.w1", function(a, "fn.x0"))
    add("runtime-witness-word", "4", "what the element holds", [a.rel(("res.w1", 4), "fn.x0")], symbol_kind)

    def nowhere(a, m):
        m.change(a, "res", "runtimeWitness", "res.w0", unknown("notCode"))
    add("runtime-witness-not-code", "4", "declined with an index: the offset stays", [a.rel(("res.w0", 4), "rec.g")], nowhere)


# ================================================================== image 3: image 1 with opcodes

OPCODES = "synthetic-opcode-classes"
OPCODE_IMAGE = Opcodes()


def opcode_cases():
    a, _ = IMAGES[OPCODES]

    def add(name, rule, why, edits=(), change=None):
        case(OPCODES, name, rule, why, edits, change)

    def bound(places):
        return refix(a, OPCODE_IMAGE, places)

    add("opcodes-as-chained", "1 2", "the same rows as with chained fixups: bound superclasses and a bound value "
        "witness hold zeros and are imports")

    def method(a, m):
        for table in ("Root.a",):
            m.change(a, table, "class", (table, 80), imported(RETAIN))
    add("opcodes-bound-method", "6", "a bound method slot holds zeros and is not empty",
        bound({("Root.a", 80): RETAIN}), method)

    def superclass(a, m):
        m.decline(a, "Child.a", "class", "superclassDisagrees")
    add("opcodes-bound-superclass", "3 superclass", "the superclass slot of a subclass binds a symbol: it is not "
        "empty, and its superclass is in the image", bound({("Child.a", 8): ROOT_OBJECT}), superclass)

    def witness(a, m):
        m.change(a, "vwt.point", "valueWitness", ("vwt.point", 8), imported(RETAIN))
    add("opcodes-bound-witness", "5 6", "a bound value witness holds zeros", bound({("vwt.point", 8): RETAIN}), witness)

    def half(a, m):
        for offset in (112, 120):
            m.change(a, "Child.a", "class", ("Child.a", offset), unknown("slotNotAFixup"))
    add("opcodes-word-half-covered", "6", "a fixup 4 bytes into an empty word: neither that word nor the next one "
        "is read", bound({("Child.a", 116): RETAIN}), half)

    def marked(value):
        def change(a, m):
            m.change(a, "Solo.a", "class", ("Solo.a", 32), local(a, ("rodata", value)))
        return change

    def data_word(value):
        return [a.write(("Solo.a", 32), struct.pack("<Q", a.va(("rodata", value))))]
    add("opcodes-data-marked-with-bit-0", "2", "a class for iOS before 12.2", data_word(1), marked(1))

    def unmarked(a, m):
        m.types[a.h("Solo")] = {"address": a.h("Solo"), "kind": "class", "reason": "notFound"}
        m.remove_table(a, "Solo.a", "class")
        m.table(a, "Solo", "class", "unknown", reason="notFound", type=a.h("Solo"))
    add("opcodes-data-marked-with-both-bits", "2", "exactly one of the two bits", data_word(3), unmarked)


OPCODE_PROTOCOLS = "synthetic-opcode-protocols"


def opcode_protocol_cases():
    case(OPCODE_PROTOCOLS, "opcodes-bound-protocol-witness", "4 6", "the same rows as with chained fixups: a bound "
         "witness holds zeros and is an import")


# ================================================================== writing

for _name, _make, _cases in ((CLASSES, classes_image, classes_cases), (PROTOCOLS, protocols_image, protocols_cases)):
    IMAGES[_name] = _make()
    _cases()
IMAGES[OPCODES] = classes_image(OPCODE_IMAGE)
opcode_cases()
IMAGES[OPCODE_PROTOCOLS] = protocols_image(Opcodes())
opcode_protocol_cases()


def files():
    lines = ['{"kind":"airs.swift-dispatch-slots-cases","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(document(model), sort_keys=True, separators=(',', ':'))},"
              for name, (_, model) in IMAGES.items()]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":[')
    lines += [json.dumps(made, sort_keys=True, separators=(",", ":")) + "," for made in CASES]
    lines[-1] = lines[-1][:-1] + "]}"
    made = {f"images/{name}.macho": bytes(a.data) for name, (a, _) in IMAGES.items()}
    made["cases.json"] = ("\n".join(lines) + "\n").encode()
    return made


# ------------------------------------------------------------------ digests (needs the reference reader)

ROWS = 36  # changed copies for each image


def reader_of_the_dispatch_slots():
    """The reference reader, under the name that the metadata script calls."""
    found = load("swift_dispatch_slots_reference", HERE.parents[1] / "scripts/swift_dispatch_slots_reference.py")
    if not hasattr(found, "read_image"):
        found.read_image = found.read_dispatch_slots
    return found


def pattern_below_zero(M, reader, name, data):
    """§5: a pattern at -2 is misaligned before it is unmapped. The hand-made images begin at 4 GiB, so a 32-bit
    reference leads below 0 only in a compiled image, which begins at 0: there an address is a file offset."""
    types = reader.read_dispatch_slots(data)["types"]
    at = 32 + next(int(t["address"], 16) for t in types if t["kind"] == "struct" and t.get("reason") == "generic")
    written = struct.pack("<i", -2 - at).hex()
    result, document = M.outcome(reader, M.changed(data, [[at, written]]))
    assert b'"valueWitnessReason":"misalignedAddress"' in document
    return [name, at, written, result]


def digests():
    M = load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")
    reader = reader_of_the_dispatch_slots()
    names = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    lines = ['{"kind":"airs.swift-dispatch-slots-digests","schemaVersion":1,', '"images":{']
    images = {name: (HERE / "images" / f"{name}.macho").read_bytes() for name in names}
    lines += [f"{json.dumps(name)}:{json.dumps(M.outcome(reader, images[name])[0])}," for name in names]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":{')
    for made in CASES:
        result = M.outcome(reader, M.changed(images[made["image"]], made["edits"]))[0]
        lines.append(f"{json.dumps(made['name'])}:{json.dumps(result)},")
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"changed":[')
    for name in names:
        data = images[name]
        lines += [json.dumps(row, separators=(",", ":")) + ","
                  for row in M.changed_copies(reader, name, data, M.interesting(data), ROWS)]
        if name == "values-o":
            lines.append(json.dumps(pattern_below_zero(M, reader, name, data), separators=(",", ":")) + ",")
    lines[-1] = lines[-1][:-1] + "]}"
    return ("\n".join(lines) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--digests"]:
        (HERE / "digests.json").write_bytes(digests())
    else:
        for name, data in files().items():
            (HERE / name).parent.mkdir(exist_ok=True)
            (HERE / name).write_bytes(data)
        print(f"{len(CASES)} cases")
