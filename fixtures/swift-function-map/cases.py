#!/usr/bin/env python3
"""Cases for the Swift function map that no compiler output shows.

Writes `images/synthetic-*.macho` and `cases.json` beside itself. Every expected value is worked
out by hand from docs/swift/SWIFT_FUNCTION_MAP_CONTRACT.md (and, where that points to it,
docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md). No reader is used. The script needs no tool:

    python3 cases.py

Each base image comes with a hand-written model of the document it must give. A case changes a few
bytes, says how the model changes, and the values that are written follow from the two: every
object that changed, one that did not, and the counts.
"""
from __future__ import annotations

import collections
import copy
import importlib.util
import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True  # importing the builder must leave no cache beside it

HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location(
    "swift_metadata_image_builder", HERE.parent / "swift-runtime-metadata" / "image_builder.py")
builder = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = builder
_SPEC.loader.exec_module(builder)
BASE, PAGE, Image = builder.BASE, builder.PAGE, builder.Image

# The two-segment images are __TEXT, then __DATA_CONST, one page each. What follows is __LINKEDIT,
# which no entry may lead into, so END is the first address that is not mapped.
END = BASE + 2 * PAGE
RET = 0xD65F03C0  # the word every code label holds; nothing here is ever run
PURE, SOME, STUBS = 0x80000400, 0x400, 0x80000408
CASES: list[dict] = []
BASES: dict[str, "Base"] = {}
LISTS = ("sections", "types", "protocols", "conformances", "asyncEntries", "asyncReturns", "asyncContinuations")


def hexa(address: int) -> str:
    return f"0x{address:x}"


def u16(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}H", *values)


def u32(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *[value & 0xFFFFFFFF for value in values])


def u64(value: int) -> bytes:
    return struct.pack("<Q", value)


# ------------------------------------------------------------------ a built image


class Base:
    def __init__(self, name: str, built, flags: dict[tuple[str, str], int]) -> None:
        self.name, self.built = name, built
        self.data = bytearray(built.data)
        self.model: dict = {}
        BASES[name] = self
        for key, value in flags.items():
            struct.pack_into("<I", self.data, self.section_header(*key) + 64, value)

    # -- where things are

    def va(self, label: str, delta: int = 0) -> int:
        return self.built.addresses[label] + delta

    def h(self, label: str, delta: int = 0) -> str:
        return hexa(self.va(label, delta))

    def commands(self):
        position = 32
        for _ in range(struct.unpack_from("<I", self.data, 16)[0]):
            number, size = struct.unpack_from("<II", self.data, position)
            yield position, number, size
            position += size

    def segment_command(self, name: str) -> int:
        for position, number, _ in self.commands():
            if number == 0x19 and self.data[position + 8:position + 24].rstrip(b"\0") == name.encode():
                return position
        raise KeyError(name)

    def section_header(self, segment: str, name: str) -> int:
        position = self.segment_command(segment)
        for index in range(struct.unpack_from("<I", self.data, position + 64)[0]):
            header = position + 72 + 80 * index
            if self.data[header:header + 16].rstrip(b"\0") == name.encode():
                return header
        raise KeyError((segment, name))

    def section_range(self, segment: str, name: str) -> tuple[int, int]:
        return struct.unpack_from("<QQ", self.data, self.section_header(segment, name) + 32)

    def section_object(self, name: str, read: int, records: int | None = None, declined: dict | None = None,
                       segment: str = "__TEXT") -> dict:
        address, size = self.section_range(segment, name)
        made = {"name": name, "address": hexa(address), "bytes": size,
                "records": read if records is None else records, "read": read}
        if declined:
            made["declined"] = declined
        return made

    # -- edits: [file offset, hexadecimal bytes]. Both data segments are mapped as they lie.

    def at(self, address: int, data: bytes) -> list:
        return [address - BASE, data.hex()]

    def put(self, label: str, delta: int, data: bytes) -> list:
        return self.at(self.va(label, delta), data)

    def word(self, label: str, delta: int, value: int) -> list:
        return self.put(label, delta, u32(value))

    def point(self, label: str, delta: int, target: int | str | None, add: int = 0) -> list:
        """A self-relative word; `target` is a label or an address."""
        if target is None:
            return self.word(label, delta, 0)
        goal = self.va(target) if isinstance(target, str) else target
        return self.word(label, delta, goal + add - self.va(label, delta))

    def through(self, label: str, delta: int, slot: str) -> list:
        """An indirectable word that goes through a pointer slot."""
        return self.word(label, delta, self.va(slot) - self.va(label, delta) + 1)

    def section_field(self, name: str, field: str, value: int, segment: str = "__TEXT") -> list:
        offset, form = {"address": (32, "<Q"), "size": (40, "<Q"), "flags": (64, "<I")}[field]
        return [self.section_header(segment, name) + offset, struct.pack(form, value).hex()]

    def rename_section(self, name: str, new: str, segment: str = "__TEXT") -> list:
        return [self.section_header(segment, name), new.encode().ljust(16, b"\0").hex()]

    # -- chained slots. An edit keeps the `next` bits, so that the chain goes on.

    def pointer_format(self) -> int:
        return struct.unpack_from("<H", self.data, self.segment_starts() + 6)[0]

    def fixups(self) -> int:
        position = next(p for p, number, _ in self.commands() if number == 0x80000034)
        return struct.unpack_from("<I", self.data, position + 8)[0]

    def segment_starts(self, segment: int | None = None) -> int:
        """The file offset of the 22-byte record of one segment; the first one there is, if None."""
        table = self.fixups() + struct.unpack_from("<I", self.data, self.fixups() + 4)[0]
        count = struct.unpack_from("<I", self.data, table)[0]
        offsets = struct.unpack_from(f"<{count}I", self.data, table + 4)
        chosen = offsets[segment] if segment is not None else next(value for value in offsets if value)
        return table + chosen

    def slot_value(self, label: str, delta: int = 0) -> int:
        return struct.unpack_from("<Q", self.data, self.va(label, delta) - BASE)[0]

    def next_bits(self, label: str, delta: int = 0) -> int:
        mask = 0x7FF if self.pointer_format() == 12 else 0xFFF
        return self.slot_value(label, delta) & mask << 51

    def rebase_slot(self, label: str, delta: int, target: int | str, extra: int = 0) -> list:
        goal = self.va(target) if isinstance(target, str) else target
        return self.put(label, delta, u64(self.next_bits(label, delta) | (goal - BASE) | extra))

    def ordinal(self, label: str) -> int:
        return self.slot_value(label) & 0xFFFFFF

    def bind_slot(self, label: str, delta: int, ordinal: int, addend: int = 0) -> list:
        kind = 62 if self.pointer_format() == 12 else 63
        shift = 32 if self.pointer_format() == 12 else 24
        return self.put(label, delta, u64(1 << kind | self.next_bits(label, delta) | addend << shift | ordinal))

    def zero_slot(self, label: str, delta: int = 0) -> list:
        return self.put(label, delta, bytes(8))

    def leave_out_slot(self, label: str, delta: int) -> list[list]:
        """Zeros over a slot, and the slot in front of it linked to the one after it."""
        front, step = self.slot_value(label, delta - 8), 8 // (8 if self.pointer_format() == 12 else 4)
        if self.next_bits(label, delta - 8) >> 51 != step:
            raise ValueError("the slot does not follow the one in front of it in the chain")
        after = self.next_bits(label, delta) >> 51
        linked = front & ~self.next_bits(label, delta - 8) | (step + after if after else 0) << 51
        return [self.put(label, delta - 8, u64(linked)), self.zero_slot(label, delta)]


# ------------------------------------------------------------------ writing cases


def tally(document: dict) -> tuple[dict, dict]:
    """`entries` and `declinedParts` as §8 counts them over the lists of the model."""
    entries: list[dict] = []
    for item in document["types"]:
        entries += [item[key] for key in ("accessor", "completion") if key in item]
        entries += item.get("methods", []) + item.get("overrides", [])
    for item in document["protocols"]:
        entries += item.get("defaults", [])
    for item in document["conformances"]:
        entries += item.get("witnesses", []) + item.get("resilientWitnesses", [])
    for key in ("asyncEntries", "asyncReturns", "asyncContinuations"):
        entries += document[key]
    counts = {"total": len(entries), "functions": 0, "imported": 0, "empty": 0, "declined": 0}
    for entry in entries:
        key = ("functions" if "function" in entry else "imported" if "symbol" in entry
               else "declined" if "declined" in entry else "empty")
        counts[key] += 1
    parts: collections.Counter = collections.Counter()
    for key in ("types", "protocols", "conformances"):
        for item in document[key]:
            parts.update(item.get("declined", []))
    return counts, dict(parts)


def emit(name: str, base: Base, rule: str, why: str, *, edits=(), values=None, refusal=None, length=None) -> None:
    entry: dict = {"name": name, "image": base.name, "rule": rule, "why": why}
    if length is not None:
        entry["length"] = length
    if edits:
        image = bytearray(base.data)
        if length is not None:
            image += bytes(max(0, length - len(image)))
            del image[length:]
        kept = []
        last = {(offset, len(text)): text for offset, text in edits}   # a word written twice: the last value
        for (offset, _), text in last.items():
            raw = bytes.fromhex(text)
            if offset < 0 or offset + len(raw) > len(image):
                raise ValueError(f"{name}: an edit outside the image")
            if image[offset:offset + len(raw)] != raw:
                image[offset:offset + len(raw)] = raw
                kept.append([offset, text])
        if not kept:
            raise ValueError(f"{name}: no edit changes the image")
        written = bytearray(base.data)
        if length is not None:
            written += bytes(max(0, length - len(written)))
            del written[length:]
        for offset, text in edits:
            written[offset:offset + len(text) // 2] = bytes.fromhex(text)
        if written != image:
            raise ValueError(f"{name}: the kept edits do not give the bytes of all of them")
        entry["edits"] = kept
    if refusal is None:
        entry["values"] = [[pointer, value] for pointer, value in values]
    else:
        entry["refusal"] = refusal
    CASES.append(entry)


def counted(document: dict) -> list:
    entries, parts = tally(document)
    return [("/entries", entries), ("/declinedParts", parts)]


def case(name: str, base: Base, rule: str, why: str, edits=(), change=None, also=(), length=None) -> None:
    """`change` edits a copy of the model; `also` names further pointers of the changed model."""
    model = copy.deepcopy(base.model)
    if change is not None:
        change(model)
    values: list = []
    seen: set[str] = set()

    def add(pointer: str) -> None:
        if pointer in seen:
            return
        seen.add(pointer)
        value = model
        for step in pointer[1:].split("/"):
            if isinstance(value, list):
                value = value[int(step)]
            else:
                value = value.get(step)
            if value is None:
                break
        values.append((pointer, value))

    for key in LISTS:
        before, after = base.model[key], model[key]
        if len(before) != len(after):
            if key != "types":
                add(f"/{key}")
                continue
            # A long list: where it first differs, its last object, and that nothing follows.
            add(f"/{key}/{next(i for i in range(len(after)) if before[i] != after[i])}")
            add(f"/{key}/{len(after) - 1}")
            values.append((f"/{key}/{len(after)}", None))
            continue
        changed = [index for index in range(len(after)) if before[index] != after[index]]
        for index in changed:
            add(f"/{key}/{index}")
        if changed:  # one neighbour that must stay as it was
            for index in range(len(after)):
                if index not in changed:
                    add(f"/{key}/{index}")
                    break
    for key in ("image", "kind"):
        if model[key] != base.model[key]:
            add(f"/{key}")
    for pointer in also:
        add(pointer)
    if not values:
        raise ValueError(f"{name}: no object is stated")
    emit(name, base, rule, why, edits=edits, values=values + counted(model), length=length)


def document(base: Base, architecture: str = "arm64", **lists) -> dict:
    made = {"kind": "airs.swift-function-map", "schemaVersion": 1, "model": "swift-function-map-v1",
            "metadataModel": "swift-runtime-metadata-v2", "pointerModel": "swift-metadata-pointer-v1",
            "image": {"architecture": architecture}}
    for key in LISTS:
        made[key] = lists.get(key, [])
    base.model = made
    return made


def base_values(base: Base) -> list:
    model = base.model
    return ([(f"/{key}", model[key]) for key in ("kind", "schemaVersion", "model", "metadataModel", "pointerModel")]
            + [("/image/architecture", model["image"]["architecture"])] + counted(model))


# -- entries of the model


def fn(base: Base, label: str) -> dict:
    return {"function": base.h(label)}


def rec(base: Base, record: str, target: str, size: int) -> dict:
    return {"function": base.h(target), "asyncRecord": base.h(record), "contextSize": size}


def no(reason: str) -> dict:
    return {"declined": reason}


def sym(symbol: str) -> dict:
    return {"symbol": symbol}


def set_part(item: dict, *parts: str) -> None:
    if parts:
        item["declined"] = sorted(parts)


# ------------------------------------------------------------------ parts of an image


class Parts:
    """The sections of one image and the helpers that write records into them."""

    def __init__(self) -> None:
        self.image = Image()
        self.flags: dict[tuple[str, str], int] = {}
        self.order: dict[str, list[str]] = collections.defaultdict(list)

    def section(self, name: str, *, segment: str = "__TEXT", alignment: int = 4, flags: int = 0):
        made = self.image.section(segment, name, alignment)
        if flags:
            self.flags[segment, name] = flags
        return made

    def build(self, name: str) -> Base:
        built = self.image.build()
        return Base(name, built, self.flags)


def code(section, *labels: str) -> None:
    for label in labels:
        section.label(label).u32(RET)


def patch_rel(base: Base, label: str, delta: int, target: int) -> None:
    """A word of the base image itself that leads to an address with no label."""
    struct.pack_into("<I", base.data, base.va(label, delta) - BASE, (target - base.va(label, delta)) & 0xFFFFFFFF)


# ================================================================== base 1: types


METHOD_KINDS = ("method", "init", "getter", "setter", "modifyCoroutine", "readCoroutine")
# symbol (without the underscore that Mach-O adds), and what §3.1 makes of it
SYMBOLS = {
    "open": ("$s3Lib4BaseC3fooyyFTq", "open"),
    "async": ("$s3Lib4BaseC3baryyYaFTq", "open"),
    "vx": ("$s3Lib4BaseC1aSivxTq", "callee"),
    "vy": ("$s3Lib4BaseC1aSivyTq", "callee"),
    "ix": ("$s3Lib4BaseCyS2icixTq", "callee"),
    "iy": ("$s3Lib4BaseCyS2iciyTq", "callee"),
    "vxz": ("$s3Lib4BaseC1bSivxZTq", "callee"),
    "vyz": ("$s3Lib4BaseC1bSivyZTq", "callee"),
    "ixz": ("$s3Lib4BaseCyS2icixZTq", "callee"),
    "iyz": ("$s3Lib4BaseCyS2iciyZTq", "callee"),
    "vxzz": ("$s3Lib4BaseC1cSivxZZTq", "open"),
    "Vx": ("$s3Lib4BaseC1dSiVxTq", "open"),
    "vg": ("$s3Lib4BaseC1aSivgTq", "open"),
    "vs": ("$s3Lib4BaseC1aSivsTq", "open"),
    "ig": ("$s3Lib4BaseCyS2icigTq", "open"),
    "vxx": ("$s3Lib4BaseC3vxyyFTq", "open"),
    "bare": ("$sTq", "open"),
    "noTq": ("$s3Lib4BaseC3fooyyF", "bad"),
    "TqZ": ("$s3Lib4BaseC1eSivxTqZ", "bad"),
    "under": ("_$s3Lib4BaseC3gyyFTq", "bad"),
    "bigS": ("$S3Lib4BaseC3hyyFTq", "bad"),
    "embedded": ("$e3Lib4BaseC3iyyFTq", "bad"),
    "c": ("objc_msgSend", "bad"),
    "tq": ("$s3Lib4BaseC3jyyFTQ", "bad"),
}


def types_base() -> Base:
    parts = Parts()
    const = parts.section("__const", alignment=8)
    strings = parts.section("__swift5_reflstr", alignment=1)
    typeref = parts.section("__swift5_typeref", alignment=1)
    text = parts.section("__text", flags=PURE)
    some = parts.section("__some", flags=SOME)
    stubs = parts.section("__stubs", flags=STUBS)
    data = parts.section("__data", alignment=8)
    table = parts.section("__swift5_types")
    table2 = parts.section("__swift5_types2")
    dtext = parts.section("__dtext", segment="__DATA_CONST", flags=0x80000000)
    got = parts.section("__got", segment="__DATA_CONST", alignment=8)

    strings.label("name.demo").text("Demo")
    strings.label("name.empty").raw(bytes(2))
    strings.label("name.x").text("x")
    typeref.label("mangled.x").mangled("x")
    const.label("module").u32(0).rel(None).rel("name.demo")

    code(text, *[f"fn.{i}" for i in range(1, 30)], "fn.last")
    code(some, "some.1", "some.2")
    stubs.label("stub.1").u32(RET, RET, RET)
    code(dtext, "dfn.1", "dfn.2")

    # async records: a word that leads to code, and the size of the context
    for name, target, add, size in (("rec.ok", "fn.20", 0, 32), ("rec.zero", "fn.21", 0, 0), ("rec.odd", "fn.20", 2, 16),
                                    ("rec.data", "data.word", 0, 16), ("rec.stub", "stub.1", 0, 16),
                                    ("rec.dtext", "dfn.1", 0, 48), ("rec.some", "some.1", 0, 8),
                                    ("rec.rec", "rec.ok", 0, 16)):
        data.label(name).rel(target, add).u32(size)
    data.label("rec.null").u32(0, 16)
    data.label("rec.far").u32(0, 16)  # patched: its code address is END
    data.label("data.word").u32(1, 1)
    data.label("data.zero").u32(0, 0)

    got.label("slot.base").rebase("Base")
    got.label("slot.entry").rebase("Base.m0")
    got.label("slot.plain").rebase("fn.9")
    for key, (symbol, _) in SYMBOLS.items():
        got.label(f"slot.{key}").bind("_" + symbol if key != "bare" else symbol)
    got.label("slot.class").bind("_$s3Lib4BaseCMn")
    got.label("slot.proto").bind("_$s3Lib5ProtoMp")
    got.label("slot.zero").u64(0)

    types: list[tuple[str, object]] = []   # label, expected object as a function of the base

    def name_string(label: str) -> str:
        strings.label(f"name.{label}").text(label)
        return f"name.{label}"

    def context(label: str, flags: int) -> None:
        const.align(4).label(label).u32(flags).rel("module").rel(name_string(label))

    def shell(label: str, kind: str, base: Base) -> dict:
        return {"address": base.h(label), "kind": kind, "name": f"Demo.{label}"}

    def generic(params=(0x80,), requirements=0, flags=0) -> None:
        const.u32(0, 0)  # the two pointers that are stepped over
        const.u16(len(params), requirements, len(params), flags).u8(*params).align(4)
        for _ in range(requirements):
            const.u32(0x1F).rel("mangled.x").u32(0)
        if flags & 1:
            const.u16(1, 0).u32(0, 0)
        if flags & 2:
            const.u16(1, 0)
        if flags & 4:
            const.align(4).u32(1, 7)

    def value_type(label: str, kind: str, *, accessor: str | None = None, init: str | None = None, done: str | None = None,
                   is_generic: bool = False, extra: int = 0, listed: bool = True, spare: int = 0, out=None) -> None:
        flags = (0x51 if kind == "struct" else 0x52) | (0x80 if is_generic else 0) | extra
        flags |= {None: 0, "singleton": 0x10000, "foreign": 0x20000}[init]
        context(label, flags)
        const.rel(accessor).rel(None).u32(0, 0)
        if is_generic:
            generic()
        if init == "foreign":
            const.rel(done)
        elif init == "singleton":
            const.rel("data.word").rel("data.word").rel(done)
        const.raw(bytes(spare))

        def expected(base: Base) -> dict:
            made = shell(label, kind, base)
            if accessor:
                made["accessor"] = fn(base, accessor)
            if init and done:
                made["completion"] = fn(base, done)
            return made

        if listed:
            (table if out is None else out).label(f"rec.{label}").rel(label)
            types.append((label, expected))

    def klass(label: str, *, resilient: bool = False, init: str | None = None, done: str = "fn.2",
              methods=None, overrides=None, accessor: str | None = None, listed: bool = True,
              generic_with: dict | None = None, extra: int = 0, table_offset: int = 10) -> None:
        flags = 0x50 | extra
        flags |= 0x80 if generic_with is not None else 0
        flags |= 0x20000000 if resilient else 0
        flags |= {None: 0, "singleton": 0x10000, "foreign": 0x20000}[init]
        flags |= 0x80000000 if methods is not None else 0
        flags |= 0x40000000 if overrides is not None else 0
        context(label, flags)
        const.rel(accessor).rel(None).rel(None).u32(2, 10, 1, 1, 10)
        if generic_with is not None:
            generic(**generic_with)
        if resilient:
            const.u32(0xDEADBEEF)
        if init == "foreign":
            const.rel(done)
        elif init == "singleton":
            const.rel("data.word").rel("data.word").rel(done)
        if methods is not None:
            const.label(f"{label}.vtable").u32(table_offset, len(methods))
            for index, (word, target, _) in enumerate(methods):
                const.label(f"{label}.m{index}").u32(word)
                const.rel(None) if target is None else const.rel(target)
        if overrides is not None:
            const.label(f"{label}.otable").u32(len(overrides))
            for index, (owner, method, target, _) in enumerate(overrides):
                const.label(f"{label}.o{index}")
                for reference in (owner, method):
                    if reference.startswith("slot."):
                        const.rel(reference, 1)
                    else:
                        const.rel(reference)
                const.rel(None) if target is None else const.rel(target)

        def expected(base: Base) -> dict:
            made = shell(label, "class", base)
            if accessor:
                made["accessor"] = fn(base, accessor)
            if init:
                made["completion"] = fn(base, done)
            if methods is not None:
                made["methodTableOffset"] = table_offset
                if methods:
                    made["methods"] = [{"index": index, "address": base.h(f"{label}.m{index}"), **outcome(base)}
                                       for index, (_, _, outcome) in enumerate(methods)]
            if overrides:
                made["overrides"] = [{"index": index, "address": base.h(f"{label}.o{index}"), **outcome(base)}
                                     for index, (_, _, _, outcome) in enumerate(overrides)]
            return made

        if listed:
            table.label(f"rec.{label}").rel(label)
            types.append((label, expected))

    # -- what an override entry holds

    def local_class(base: Base, owner: str) -> dict:
        return {"form": "direct", "kind": "class", "address": base.h(owner), "name": f"Demo.{owner}"}

    def imported_class(symbol: str = "$s3Lib4BaseCMn") -> dict:
        return {"form": "indirect", "kind": "nominal", "symbol": symbol, "name": "Lib.Base"}

    def over(owner: str, entry: str, keys: dict, outcome, form: str = "direct"):
        def made(base: Base) -> dict:
            reference = local_class(base, owner)
            reference["form"] = form
            return {"class": reference, "method": {"address": base.h(entry), "index": int(entry.rsplit(".m", 1)[1])},
                    **keys, **outcome(base)}
        return made

    def over_symbol(key: str, outcome):
        def made(base: Base) -> dict:
            return {"class": imported_class(), "method": sym(SYMBOLS[key][0]), **outcome(base)}
        return made

    def method(keys: dict, outcome):
        return lambda base: {**keys, **outcome(base)}

    f = lambda label: (lambda base: fn(base, label))
    r = lambda record, target, size: (lambda base: rec(base, record, target, size))
    declined = lambda reason: (lambda base: no(reason))
    empty = lambda base: {}

    plain_method = {"kind": "method", "instance": True}
    getter_async = {"kind": "getter", "instance": True, "async": True}
    modify_callee = {"kind": "modifyCoroutine", "instance": True, "calleeAllocated": True}
    make = {"kind": "init"}
    read = {"kind": "readCoroutine", "instance": True}
    setter = {"kind": "setter", "instance": True}
    base_methods = [
        (0x12340010, "fn.3", method(plain_method, f("fn.3"))),
        (0x52, "rec.ok", method(getter_async, r("rec.ok", "fn.20", 32))),
        (0x54, "fn.4", method(modify_callee, declined("calleeAllocated"))),
        (0x01, "fn.5", method(make, f("fn.5"))),
        (0x15, "fn.6", method(read, f("fn.6"))),
        (0x13, None, method(setter, empty)),
    ]
    derived_methods = [(0x10, "fn.7", method(plain_method, f("fn.7"))), (0x11, "fn.8", method({"kind": "init", "instance": True}, f("fn.8")))]

    value_type("Point", "struct", accessor="fn.1")
    value_type("Single", "struct", init="singleton", done="fn.2", spare=8)
    value_type("Foreign", "enum", init="foreign", done="dfn.2", spare=8)
    # Base and Derived override methods of each other.
    klass("Base", methods=base_methods, overrides=[
        ("Derived", "Derived.m0", "fn.10", over("Derived", "Derived.m0", plain_method, f("fn.10"))),
        ("Derived", "Derived.m1", None, over("Derived", "Derived.m1", {"kind": "init", "instance": True}, empty)),
    ])
    klass("Derived", methods=derived_methods, overrides=[
        ("Base", "Base.m0", "fn.11", over("Base", "Base.m0", plain_method, f("fn.11"))),
        ("Base", "Base.m1", "rec.zero", over("Base", "Base.m1", getter_async, r("rec.zero", "fn.21", 0))),
        ("Base", "Base.m2", "fn.12", over("Base", "Base.m2", modify_callee, declined("calleeAllocated"))),
        ("Base", "Base.m3", "dfn.1", over("Base", "Base.m3", make, f("dfn.1"))),
        ("Base", "Base.m4", None, over("Base", "Base.m4", read, empty)),
        ("Base", "Base.m5", "fn.13", over("Base", "Base.m5", setter, f("fn.13"))),
        ("slot.base", "slot.entry", "fn.14", over("Base", "Base.m0", plain_method, f("fn.14"), "indirect")),
    ])
    # the two entries that cases change
    klass("Probe", accessor="fn.15", methods=[(0x10, "fn.16", method(plain_method, f("fn.16")))],
          overrides=[("Base", "Base.m0", "fn.17", over("Base", "Base.m0", plain_method, f("fn.17")))],
          table_offset=12)
    klass("Plain")
    klass("Hollow", methods=[], table_offset=0)
    # one override of an imported method for each kind of symbol; the word leads to code or a record
    symbol_entries = []
    for key, (_, what) in SYMBOLS.items():
        if key == "async":
            symbol_entries.append(("slot.class", f"slot.{key}", "rec.ok", over_symbol(key, r("rec.ok", "fn.20", 32))))
        elif what == "open":
            symbol_entries.append(("slot.class", f"slot.{key}", "fn.18", over_symbol(key, f("fn.18"))))
        else:
            reason = "calleeAllocated" if what == "callee" else "importedSymbolKind"
            symbol_entries.append(("slot.class", f"slot.{key}", "fn.18", over_symbol(key, declined(reason))))
    klass("Symbols", overrides=symbol_entries)
    # an imported method with an empty word, by what its symbol says
    klass("Empties", overrides=[
        ("slot.class", "slot.open", None, over_symbol("open", empty)),
        ("slot.class", "slot.vx", None, over_symbol("vx", empty)),
        ("slot.class", "slot.noTq", None, over_symbol("noTq", declined("importedSymbolKind"))),
    ])
    # method flags, all in one table: each kind, static and instance, with and without bit 0x40
    flag_rows = []
    for number, name in enumerate(METHOD_KINDS):
        for instance in (False, True):
            word = number | (0x10 if instance else 0)
            keys = {"kind": name, **({"instance": True} if instance else {})}
            flag_rows.append((word, "fn.19", method(keys, f("fn.19"))))
            if number < 4:
                flag_rows.append((word | 0x40, "rec.ok", method({**keys, "async": True}, r("rec.ok", "fn.20", 32))))
            else:
                flag_rows.append((word | 0x40, "fn.19", method({**keys, "calleeAllocated": True}, declined("calleeAllocated"))))
                flag_rows.append((word | 0x40, None, method({**keys, "calleeAllocated": True}, empty)))
    klass("Kinds", methods=flag_rows)

    value_type("Later", "struct", accessor="fn.1", out=table2)

    # every combination of the four parts, without and with a generic context
    for resilient in (False, True):
        for init in (None, "singleton", "foreign"):
            for vtable in (False, True):
                for override in (False, True):
                    for is_generic in (False, True):
                        label = (f"K{int(resilient)}{ {None: 'n', 'singleton': 's', 'foreign': 'f'}[init]}"
                                 f"{int(vtable)}{int(override)}{'g' if is_generic else 'p'}")
                        klass(label, resilient=resilient, init=init,
                              accessor="fn.22" if is_generic else None,
                              generic_with={} if is_generic else None,
                              methods=[(0x10, "fn.23", method(plain_method, f("fn.23")))] if vtable else None,
                              overrides=[("Derived", "Derived.m1", "fn.24",
                                          over("Derived", "Derived.m1", {"kind": "init", "instance": True}, f("fn.24")))]
                              if override else None)
    for kind in ("struct", "enum"):
        for init in (None, "singleton", "foreign"):
            for is_generic in (False, True):
                label = f"{kind[0].upper()}{ {None: 'n', 'singleton': 's', 'foreign': 'f'}[init]}{'g' if is_generic else 'p'}"
                value_type(label, kind, init=init, done="fn.25" if init else None, is_generic=is_generic)

    # generic contexts of other shapes; the table stands after each
    one_method = [(0x10, "fn.26", method(plain_method, f("fn.26")))]
    for label, shape in (("Params2", {"params": (0x80, 0x80)}), ("Params3", {"params": (0x80,) * 3}),
                         ("Params5", {"params": (0x80,) * 5}), ("Required", {"requirements": 1}),
                         ("Packs", {"params": (0x81,), "flags": 1}), ("Inverted", {"flags": 2}),
                         ("Valued", {"params": (0x82,), "flags": 4}), ("Gen", {"requirements": 0})):
        klass(label, methods=one_method, generic_with=shape)
    value_type("Extra", "struct", accessor="fn.1", init="singleton", done="fn.27", is_generic=True, spare=8)
    # not in any list of types: its methods are not read
    klass("Unlisted", methods=[(0x10, "fn.28", method(plain_method, f("fn.28")))], listed=False)
    value_type("Spare", "struct", accessor="fn.29", spare=8)

    base = parts.build("synthetic-types")
    if base.va("module") >= BASE + PAGE or base.va("slot.zero") >= BASE + PAGE + 0x400:
        raise ValueError("the sections of the types base grew")
    patch_rel(base, "rec.far", 0, END)
    order = sorted(types, key=lambda pair: base.va(pair[0]))
    base.index = {label: index for index, (label, _) in enumerate(order)}
    document(base, types=[expected(base) for _, expected in order],
             sections=[base.section_object("__swift5_types", len(types) - 1), base.section_object("__swift5_types2", 1)])
    return base


def types_cases(base: Base) -> None:
    at = base.index
    va, h = base.va, base.h

    def of(label: str):
        return lambda model: model["types"][at[label]]

    def put_entry(label: str, key: str, value: dict | None):
        def change(model):
            item = model["types"][at[label]]
            if value is None:
                item.pop(key, None)
            else:
                item[key] = value
        return change

    # -- the unchanged image

    emit("types-document", base, "§8", "The unchanged image: the document's own keys, its sections and counts.",
         values=base_values(base) + [("/sections", base.model["sections"]), ("/protocols", []), ("/conformances", []),
                                     ("/asyncEntries", []), ("/asyncReturns", []), ("/asyncContinuations", [])])

    def unchanged(name: str, rule: str, why: str, *labels: str) -> None:
        emit(name, base, rule, why, values=[(f"/types/{at[label]}", base.model["types"][at[label]]) for label in labels])

    unchanged("accessor-and-completion", "§4", "An accessor; the completion word of a singleton and of a foreign initialization, "
              "the second in a code section of another segment.", "Point", "Single", "Foreign", "Later")
    unchanged("classes-override-each-other", "§4 overrides", "Each class overrides methods of the other, which is read "
              "first in one case and second in the other. One override goes through two pointer slots.", "Base", "Derived")
    unchanged("class-without-tables", "§4", "A class with no part, and one whose method table has no method: "
              "methodTableOffset 0 is written, methods is not.", "Plain", "Hollow")
    unchanged("imported-method-symbols", "§3.1", "Each suffix, with and without one Z, and symbols that only look like them.", "Symbols")
    unchanged("imported-method-empty-word", "§3 rules 1 and 2", "An open and a callee-allocated declaration with an empty word "
              "are empty; a declined declaration is declined although the word is zero.", "Empties")
    unchanged("method-flags-every-kind", "§4 methods", "Each kind, static and instance, with and without bit 0x40; "
              "a callee-allocated method with an empty word is empty.", "Kinds")
    for resilient in (0, 1):
        for letter in "nsf":
            unchanged(f"class-parts-r{resilient}-i{letter}", "§4", "Every combination of the two tables after these parts, "
                      "without and with a generic context.",
                      *[f"K{resilient}{letter}{vtable}{override}{g}" for vtable in (0, 1) for override in (0, 1) for g in "pg"])
    for stem, kind in (("S", "struct"), ("E", "enum")):
        unchanged(f"{kind}-parts", "§4", "No, singleton and foreign initialization, without and with a generic context.",
                  *[f"{stem}{letter}{g}" for letter in "nsf" for g in "pg"])
    for label, why in (("Params2", "Two parameter bytes, padded to 4."), ("Params3", "Three parameter bytes."),
                       ("Params5", "Five parameter bytes."), ("Required", "A requirement follows the parameters."),
                       ("Packs", "Pack descriptors are stepped over."), ("Inverted", "The set of conditional protocols."),
                       ("Valued", "Value parameters are stepped over.")):
        unchanged(f"generic-{label.lower()}", "§4, M §7.1", why + " The method table stands after the context.", label)

    # -- §3: code addresses, through the accessor word of Point

    def accessor(name: str, why: str, target, result: dict | None, extra=(), rule: str = "§3.2", add: int = 0) -> None:
        case(name, base, rule, why, [base.point("Point", 12, target, add), *extra], put_entry("Point", "accessor", result))

    accessor("accessor-zero", "An empty accessor word writes no accessor and counts nothing.", None, None, rule="§4, §8")
    accessor("accessor-misaligned", "A code address is a multiple of 4.", "fn.1", no("misalignedAddress"), add=2)
    accessor("accessor-unmapped", "END is not mapped: __LINKEDIT starts there.", END, no("unmappedAddress"))
    accessor("accessor-below-image", "An address below the first segment.", BASE - 0x100, no("unmappedAddress"))
    accessor("accessor-misaligned-before-unmapped", "Both fail: alignment is checked first.", END + 2, no("misalignedAddress"))
    accessor("accessor-not-code", "A section whose flags have neither bit.", "data.word", no("notCode"))
    accessor("accessor-not-in-a-section", "Mapped, after the last section of __TEXT: no section holds it.", BASE + PAGE - 4, no("notCode"))
    accessor("accessor-in-header", "The load commands are mapped and in no section.", BASE + 0x20, no("notCode"))
    accessor("accessor-some-instructions", "0x400 alone makes a code section.", "some.2", fn(base, "some.2"))
    accessor("accessor-pure-instructions", "0x80000000 alone makes a code section, in another segment.", "dfn.1", fn(base, "dfn.1"))
    accessor("accessor-stub", "A section of symbol stubs.", "stub.1", no("stub"))
    accessor("accessor-stub-without-code-flags", "Not a code section, so notCode comes before stub.", "stub.1", no("notCode"),
             [base.section_field("__stubs", "flags", 8)])
    accessor("accessor-type-nine-is-not-stubs", "Only the type 8 is symbol stubs.", "stub.1", fn(base, "stub.1"),
             [base.section_field("__stubs", "flags", 0x80000409)])
    accessor("accessor-type-24-is-not-stubs", "The low 8 bits are 0x18.", "stub.1", fn(base, "stub.1"),
             [base.section_field("__stubs", "flags", 0x80000418)])
    emit("accessor-other-flag-bits", base, "§3.2", "Flags without 0x400 and 0x80000000 do not make code.",
         edits=[base.point("Point", 12, "fn.1"), base.section_field("__text", "flags", 0x40000200)],
         values=[(f"/types/{at['Point']}/accessor", no("notCode")), (f"/types/{at['Single']}/completion", no("notCode")),
                 (f"/types/{at['Foreign']}/completion", fn(base, "dfn.2"))])
    case("accessor-section-name-does-not-matter", base, "§3.2", "The code section has another name.",
         [base.rename_section("__text", "__anything")], also=[f"/types/{at['Point']}"])

    # overlapping sections: the first one in load-command order that holds all four bytes
    const_start = base.section_range("__TEXT", "__const")[0]
    text_start, text_size = base.section_range("__TEXT", "__text")

    def overlap(name: str, why: str, edits: list, result: dict) -> None:
        case(name, base, "§3.2", why, [base.point("Point", 12, "fn.1"), *edits] if edits else edits,
             put_entry("Point", "accessor", result), also=[f"/types/{at['Point']}", f"/types/{at['Single']}"])

    emit("overlap-earlier-section-without-code-wins", base, "§3.2",
         "__const, first in load order, is widened over the code, so no address of __text is code.",
         edits=[base.section_field("__const", "size", text_start + text_size - const_start)],
         values=[(f"/types/{at['Point']}/accessor", no("notCode")), (f"/types/{at['Single']}/completion", no("notCode")),
                 (f"/types/{at['Foreign']}/completion", fn(base, "dfn.2")),
                 (f"/types/{at['Probe']}/methods/0/declined", "notCode"),
                 (f"/types/{at['Probe']}/methods/0/function", None)])
    case("overlap-later-section-without-code-loses", base, "§3.2",
         "__data, after __text in load order, is widened down over the code: nothing changes.",
         [base.section_field("__data", "address", va("fn.1")),
          base.section_field("__data", "size", va("data.zero") + 8 - va("fn.1"))],
         also=[f"/types/{at['Point']}", f"/types/{at['Probe']}"])
    def data_is_code(model):
        put_entry("Point", "accessor", fn(base, "data.word"))(model)
        # The record is in the widened range too: an open declaration now reads it as code, and no record is tried.
        entry = model["types"][8]["overrides"][1]
        del entry["asyncRecord"], entry["contextSize"]
        entry["function"] = h("rec.ok")

    case("overlap-first-code-over-data", base, "§3.2", "__text is widened over data that follows it: that data is now code.",
         [base.point("Point", 12, "data.word"), base.section_field("__text", "size", va("data.zero") + 8 - text_start)],
         data_is_code)
    case("section-holds-two-of-four-bytes", base, "§3.2", "__text ends two bytes into the address.",
         [base.point("Point", 12, "fn.last"), base.section_field("__text", "size", va("fn.last") + 2 - text_start)],
         put_entry("Point", "accessor", no("notCode")), also=[f"/types/{at['Single']}"])
    case("section-holds-all-four-bytes", base, "§3.2", "__text ends right after the address.",
         [base.point("Point", 12, "fn.last"), base.section_field("__text", "size", va("fn.last") + 4 - text_start)],
         put_entry("Point", "accessor", fn(base, "fn.last")))
    case("section-earlier-holds-two-bytes-later-all", base, "§3.2",
         "An earlier section that holds only 2 of the 4 bytes is passed over.",
         [base.point("Point", 12, "fn.1"), base.section_field("__const", "size", va("fn.1") + 2 - const_start)],
         put_entry("Point", "accessor", fn(base, "fn.1")), also=[f"/types/{at['Point']}"])
    emit("section-of-another-segment-does-not-count", base, "§3.2",
         "__text claims an address of __DATA_CONST; only sections of the segment that maps it count.",
         edits=[base.point("Point", 12, "slot.zero"), base.section_field("__text", "address", va("slot.zero"))],
         values=[(f"/types/{at['Point']}/accessor", no("notCode")), (f"/types/{at['Foreign']}/completion", fn(base, "dfn.2"))])

    # -- completion

    def completion(name: str, why: str, target, result: dict | None, label: str = "Single", delta: int = 36, add: int = 0,
                   rule: str = "§3.2, §4") -> None:
        case(name, base, rule, why, [base.point(label, delta, target, add)], put_entry(label, "completion", result))

    completion("completion-zero", "An empty completion word writes nothing.", None, None)
    completion("completion-foreign-zero", "The one word of a foreign initialization is empty.", None, None, "Foreign", 28)
    completion("completion-misaligned", "A completion function is a code address.", "fn.2", no("misalignedAddress"), add=2)
    completion("completion-unmapped", "Not mapped.", END, no("unmappedAddress"))
    completion("completion-not-code", "Data.", "data.word", no("notCode"))
    completion("completion-stub", "A stub.", "stub.1", no("stub"))
    completion("completion-record-is-not-async", "A completion function is not async: a record is not followed.",
               "rec.ok", no("notCode"))
    case("completion-third-word-only", base, "§4", "The first two of the three words are not the completion function.",
         [base.point("Single", 28, "fn.3"), base.point("Single", 32, "fn.4")], also=[f"/types/{at['Single']}"])

    # -- the word of a method that is not async, and of an async one, through Probe.m0

    entry_address = va("Probe.m0")

    def probe(name: str, why: str, flags: int, keys: dict, target, result: dict, add: int = 0, extra=(),
              rule: str = "§3.2") -> None:
        def change(model):
            model["types"][at["Probe"]]["methods"][0] = {"index": 0, "address": h("Probe.m0"), **keys, **result}
        case(name, base, rule, why,
             [base.word("Probe.m0", 0, flags), base.point("Probe.m0", 4, target, add), *extra], change,
             also=[f"/types/{at['Probe']}"])

    plain = {"kind": "method", "instance": True}
    asynchronous = {"kind": "method", "instance": True, "async": True}
    probe("method-misaligned", "A method that is not async leads to code.", 0x10, plain, "fn.1", no("misalignedAddress"), 1)
    probe("method-unmapped", "Not mapped.", 0x10, plain, END + 0x40, no("unmappedAddress"))
    probe("method-not-code", "Data.", 0x10, plain, "data.zero", no("notCode"))
    probe("method-stub", "A stub.", 0x10, plain, "stub.1", no("stub"))
    probe("method-record-not-followed", "A record for a method that is not async.", 0x10, plain, "rec.ok", no("notCode"))
    probe("method-word-empty", "An empty word.", 0x10, plain, None, {})
    probe("async-record", "An async method leads to a record.", 0x50, asynchronous, "rec.dtext", rec(base, "rec.dtext", "dfn.1", 48))
    probe("async-context-size-zero", "A context size of 0 is written.", 0x50, asynchronous, "rec.zero", rec(base, "rec.zero", "fn.21", 0))
    probe("async-record-code-some-instructions", "The record leads into a section with 0x400 only.", 0x50, asynchronous,
          "rec.some", rec(base, "rec.some", "some.1", 8))
    probe("async-word-empty", "An empty word of an async method.", 0x50, asynchronous, None, {})
    probe("async-record-misaligned", "The record is at a multiple of 4.", 0x50, asynchronous, "rec.ok", no("misalignedAddress"), 2)
    probe("async-record-unmapped", "Four of the record's eight bytes are mapped.", 0x50, asynchronous, END - 4, no("unmappedAddress"))
    probe("async-record-misaligned-before-unmapped", "Both fail.", 0x50, asynchronous, END - 2, no("misalignedAddress"))
    probe("async-record-null", "A record whose first word is zero.", 0x50, asynchronous, "rec.null", no("nullReference"))
    probe("async-record-code-misaligned", "The record's code address.", 0x50, asynchronous, "rec.odd", no("misalignedAddress"))
    probe("async-record-code-unmapped", "The record leads to END.", 0x50, asynchronous, "rec.far", no("unmappedAddress"))
    probe("async-record-code-not-code", "The record leads to data.", 0x50, asynchronous, "rec.data", no("notCode"))
    probe("async-record-code-stub", "The record leads to a stub.", 0x50, asynchronous, "rec.stub", no("stub"))
    probe("async-record-leads-to-record", "A record is not followed twice.", 0x50, asynchronous, "rec.rec", no("notCode"))
    probe("async-leads-to-code", "An instruction read as a record: its first word leads far below the image.", 0x50, asynchronous,
          "fn.1", no("unmappedAddress"))

    # -- method flags

    def flags(name: str, why: str, word: int, keys: dict, result: dict, target="fn.16") -> None:
        probe(name, why, word, keys, target, result, rule="§3 rule 1, §4 methods")

    flags("method-discriminator-ignored", "Bits 16 to 31 are not reported.", 0xFFFF0010, plain, fn(base, "fn.16"))
    for kind in (6, 15):
        flags(f"method-kind-{kind}", "A kind after the last one: no key from the flags.", kind | 0x50, {},
              no(f"methodKind:{kind}"))
    flags("method-kind-declined-with-empty-word", "A declined declaration is not empty.", 7, {}, no("methodKind:7"), None)
    flags("method-kind-before-unrecognized-bits", "Both fail: the kind is stated first.", 0x1A9, {}, no("methodKind:9"))
    for bit in (0x20, 0x80, 0x100, 0x8000):
        flags(f"method-unrecognized-0x{bit:x}", "Another bit: kind and the bits only.", 0x10 | bit,
              {"kind": "method", "unrecognizedFlags": bit}, no("unrecognizedFlags"))
    flags("method-unrecognized-two-bits-and-async", "Two bits, kept in their positions; 0x10 and 0x40 give no key.",
          0x80D2, {"kind": "getter", "unrecognizedFlags": 0x8080}, no("unrecognizedFlags"))
    flags("method-unrecognized-empty-word", "A declined declaration with an empty word.", 0x20,
          {"kind": "method", "unrecognizedFlags": 0x20}, no("unrecognizedFlags"), None)
    flags("method-callee-before-target", "A callee-allocated coroutine is declined whatever the word leads to.", 0x54,
          {"kind": "modifyCoroutine", "instance": True, "calleeAllocated": True}, no("calleeAllocated"), "data.word")

    # -- imported methods: the override of Probe

    def probe_override(name: str, why: str, symbol_key: str, target, result: dict, add: int = 0, rule: str = "§3.1, §3.2") -> None:
        def change(model):
            model["types"][at["Probe"]]["overrides"][0] = {
                "index": 0, "address": h("Probe.o0"),
                "class": {"form": "direct", "kind": "class", "address": h("Base"), "name": "Demo.Base"},
                "method": sym(SYMBOLS[symbol_key][0]), **result}
        case(name, base, rule, why,
             [base.through("Probe.o0", 4, f"slot.{symbol_key}"), base.point("Probe.o0", 8, target, add)], change)

    probe_override("open-code", "An open declaration leads to code.", "open", "fn.3", fn(base, "fn.3"))
    probe_override("open-record", "Not code, then a record.", "open", "rec.ok", rec(base, "rec.ok", "fn.20", 32))
    probe_override("open-neither", "Data that is no record either.", "open", "data.word", no("notCode"))
    probe_override("open-record-null", "The record would be nullReference; the reason is notCode.", "open", "data.zero", no("notCode"))
    probe_override("open-record-misaligned-code", "The record would be misalignedAddress.", "open", "rec.odd", no("notCode"))
    probe_override("open-record-far", "The record would be unmappedAddress.", "open", "rec.far", no("notCode"))
    probe_override("open-record-stub", "The record would be a stub.", "open", "rec.stub", no("notCode"))
    probe_override("open-record-not-mapped", "4 bytes are mapped and not code; the 8 of a record are not.", "open", END - 4, no("notCode"))
    probe_override("open-stub-stays-stub", "A code address that fails with stub is not tried as a record.", "open", "stub.1", no("stub"))
    probe_override("open-misaligned", "A code address that fails with alignment is not tried as a record.", "open", "rec.ok",
                   no("misalignedAddress"), 2)
    probe_override("open-unmapped", "Not mapped.", "open", END, no("unmappedAddress"))
    probe_override("open-empty", "An empty word.", "open", None, {})
    probe_override("callee-symbol-before-target", "Declined without looking at the target.", "iy", "stub.1", no("calleeAllocated"))
    probe_override("bad-symbol-before-empty", "The declaration is settled first.", "c", None, no("importedSymbolKind"), rule="§3 rules 1, 2")

    # -- override: class and method

    def override(name: str, why: str, edits: list, reference: dict, method: dict, result: dict, keys: dict | None = None) -> None:
        def change(model):
            item = {"index": 0, "address": h("Probe.o0"), "class": reference, **(keys or {}), **result}
            if method:
                item["method"] = method
            model["types"][at["Probe"]]["overrides"][0] = item
        case(name, base, "§4 overrides", why, edits, change, also=[f"/types/{at['Probe']}"])

    base_class = {"form": "direct", "kind": "class", "address": h("Base"), "name": "Demo.Base"}

    def klass_ref(label: str) -> dict:
        return {"form": "direct", "kind": "class", "address": h(label), "name": f"Demo.{label}"}

    not_entry = no("methodDescriptor")

    def to(address: int) -> dict:
        return {"address": hexa(address)}

    for index, keys, target, result in (
            (1, {"kind": "getter", "instance": True, "async": True}, "rec.ok", rec(base, "rec.ok", "fn.20", 32)),
            (2, {"kind": "modifyCoroutine", "instance": True, "calleeAllocated": True}, "fn.17", no("calleeAllocated")),
            (3, {"kind": "init"}, "fn.17", fn(base, "fn.17"))):
        override(f"override-takes-entry-{index}", "The override takes the kind and traits of the entry it names.",
                 [base.point("Probe.o0", 4, f"Base.m{index}"), base.point("Probe.o0", 8, target)],
                 base_class, {"address": h(f"Base.m{index}"), "index": index}, result, keys)
    for name, address, why in (
            ("inside-entry", va("Base.m0", 4), "An address inside the table that is not at an entry."),
            ("table-header", va("Base.vtable"), "The method table's header is no entry."),
            ("past-table", va("Base.m5", 8), "The address after the last entry."),
            ("other-class-method", va("Derived.m0"), "A method of another class's table."),
            ("code", va("fn.3"), "A local address that is no method descriptor."),
            ("odd-address", va("Base.m0", 2), "Two bytes into an entry: the pointer is direct, its bit 0 clear."),
            ("unmapped", END + 8, "A local address outside the image.")):
        override(f"override-method-{name}", why, [base.point("Probe.o0", 4, address)], base_class, to(address), not_entry)
    for name, label, address, why in (
            ("without-vtable", "Plain", va("Base.m0"), "The class has no method table."),
            ("empty-vtable", "Hollow", va("Hollow.vtable", 8), "The class's table has no method."),
            ("unlisted", "Unlisted", va("Unlisted.m0"), "A local class that no list of types names: its methods were not read.")):
        override(f"override-class-{name}", why, [base.point("Probe.o0", 0, label), base.point("Probe.o0", 4, address)],
                 klass_ref(label), to(address), not_entry)
    override("override-class-struct", "Only a class may stand there.", [base.point("Probe.o0", 0, "Point")],
             {"form": "direct", "kind": "struct", "address": h("Point"), "declined": "contextKind:17"}, to(va("Base.m0")), not_entry)
    override("override-class-module", "A module is no class.", [base.point("Probe.o0", 0, "module")],
             {"form": "direct", "kind": "module", "address": h("module"), "declined": "contextKind:0"}, to(va("Base.m0")), not_entry)
    override("override-class-null", "A null class.", [base.word("Probe.o0", 0, 0)],
             {"declined": "nullReference"}, to(va("Base.m0")), not_entry)
    override("override-class-unmapped", "A class that is not mapped.", [base.point("Probe.o0", 0, END + 16)],
             {"form": "direct", "declined": "unmappedAddress"}, to(va("Base.m0")), not_entry)
    override("override-class-imported", "An imported class: a local method address is not one of its entries.",
             [base.through("Probe.o0", 0, "slot.class")],
             {"form": "indirect", "kind": "nominal", "symbol": "$s3Lib4BaseCMn", "name": "Lib.Base"}, to(va("Base.m0")), not_entry)
    override("override-class-through-slot", "The class word goes through a slot that holds the class's address.",
             [base.through("Probe.o0", 0, "slot.base")], {**base_class, "form": "indirect"},
             {"address": h("Base.m0"), "index": 0}, fn(base, "fn.17"), {"kind": "method", "instance": True})
    for key, why, values in (("slot.proto", "An imported protocol is no class.",
                              [("class/declined", "importedSymbolKind"), ("class/symbol", "$s3Lib5ProtoMp"), ("class/name", None),
                               ("declined", "methodDescriptor"), ("method/address", h("Base.m0"))]),
                             ("slot.zero", "The class word's slot does not resolve.",
                              [("class/declined", "slotNotAFixup"), ("class/name", None), ("class/address", None),
                               ("declined", "methodDescriptor"), ("method/address", h("Base.m0"))])):
        emit(f"override-class-{key.split('.')[1]}-slot", base, "§4 overrides, M §8.2", why,
             edits=[base.through("Probe.o0", 0, key)],
             values=[(f"/types/{at['Probe']}/overrides/0/{pointer}", value) for pointer, value in values]
             + [(f"/types/{at['Probe']}/methods", base.model["types"][at["Probe"]]["methods"])])

    override("override-method-null", "A null method word.", [base.word("Probe.o0", 4, 0)], base_class, {}, no("nullReference"))
    override("override-method-null-empty-word", "The declaration is declined, so the entry is not empty.",
             [base.word("Probe.o0", 4, 0), base.word("Probe.o0", 8, 0)], base_class, {}, no("nullReference"))
    override("override-method-slot-zero", "A method pointer's slot of zeros is not an empty entry: M §4.1 applies to it.",
             [base.through("Probe.o0", 4, "slot.zero")], base_class, {}, no("slotNotAFixup"))
    override("override-method-slot-tagged", "A method pointer's slot with tag bits.",
             [base.through("Probe.o0", 4, "slot.plain"), base.rebase_slot("slot.plain", 0, "fn.9", 1 << 36)],
             base_class, {}, no("taggedPointer"))
    override("override-method-slot-entry", "A method pointer through a slot that holds an entry's address.",
             [base.through("Probe.o0", 4, "slot.entry")], base_class, {"address": h("Base.m0"), "index": 0},
             fn(base, "fn.17"), {"kind": "method", "instance": True})
    override("override-method-slot-not-entry", "A method pointer through a slot that holds another address.",
             [base.through("Probe.o0", 4, "slot.plain")], base_class, to(va("fn.9")), not_entry)
    override("override-word-empty", "An empty word of a good override.", [base.word("Probe.o0", 8, 0)], base_class,
             {"address": h("Base.m0"), "index": 0}, {}, {"kind": "method", "instance": True})
    override("override-word-not-code", "The word is judged by the entry it names.", [base.point("Probe.o0", 8, "data.word")],
             base_class, {"address": h("Base.m0"), "index": 0}, no("notCode"), {"kind": "method", "instance": True})

    # a declined entry of the table that others name
    def base_method(name: str, why: str, word: int, keys: dict, taken: dict, reason: str) -> None:
        def change(model):
            model["types"][at["Base"]]["methods"][0] = {"index": 0, "address": h("Base.m0"), **keys, "declined": reason}
            for item in model["types"]:
                for entry in item.get("overrides", []):
                    if entry.get("method") == {"address": h("Base.m0"), "index": 0}:
                        for key in ("kind", "instance", "function"):
                            entry.pop(key, None)
                        entry.update(taken)
                        entry["declined"] = reason
        case(name, base, "§4 overrides", why, [base.word("Base.m0", 0, word)], change)

    base_method("override-of-unknown-kind", "Every override of a method of unknown kind is declined with its reason.",
                0x16, {}, {}, "methodKind:6")
    base_method("override-of-unrecognized-flags", "An override takes the kind, not the bits.", 0x30,
                {"kind": "method", "unrecognizedFlags": 0x20}, {"kind": "method"}, "unrecognizedFlags")

    # -- the classes' tables cannot be used

    def lose(label: str, *parts_declined: str, keep=()):
        def change(model):
            item = model["types"][at[label]]
            for key in ("completion", "methodTableOffset", "methods", "overrides"):
                if key not in keep:
                    item.pop(key, None)
            set_part(item, *parts_declined)
        return change

    def unfollowed(*labels: str):
        """Overrides that named a method of a class whose methods are no longer read."""
        def change(model):
            tables = [h(label) for label in labels]
            for item in model["types"]:
                for entry in item.get("overrides", []):
                    if entry["class"].get("address") in tables and "index" in entry.get("method", {}):
                        for key in ("kind", "instance", "async", "calleeAllocated", "function", "asyncRecord", "contextSize", "declined"):
                            entry.pop(key, None)
                        del entry["method"]["index"]
                        entry["declined"] = "methodDescriptor"
        return change

    def both(*changes):
        def change(model):
            for one in changes:
                one(model)
        return change

    case("huge-method-count", base, "§4, M §3.1", "4294967295 methods do not fit; the override table is not read either.",
         [base.word("Base.vtable", 4, 0xFFFFFFFF)], both(lose("Base", "methods:unmappedAddress"), unfollowed("Base")))
    case("huge-override-count", base, "§4, M §3.1", "The overrides do not fit; the methods stand.",
         [base.word("Probe.otable", 0, 0xFFFFFFFF)],
         lose("Probe", "overrides:unmappedAddress", keep=("methodTableOffset", "methods")))
    case("large-override-count-that-does-not-fit", base, "§4", "1366 overrides need more than the 16384 bytes of the segment.",
         [base.word("Probe.otable", 0, 1366)], lose("Probe", "overrides:unmappedAddress", keep=("methodTableOffset", "methods")))

    # a descriptor written at the end of the mapped bytes; the record of Spare names it
    spare = at["Spare"]
    last = len(base.model["types"]) - 1
    if spare != last:
        raise ValueError("Spare must be the last type")

    def moved(name: str, why: str, start: int, flags_word: int, words: list, expected: dict, parts_declined: tuple = (),
              rule: str = "§4") -> None:
        address = END - start
        edits = [base.at(address, u32(flags_word, va("module") - (address + 4), va("name.Spare") - (address + 8))),
                 base.point("rec.Spare", 0, address)]
        for offset, value in words:
            edits.append(base.at(address + offset, u32(value)))

        def change(model):
            item = {"address": hexa(address), "kind": "class", "name": "Demo.Spare", **expected}
            set_part(item, *parts_declined)
            model["types"][spare] = item

        case(name, base, rule, why, edits, change, also=[f"/types/{at['Point']}"])

    resilient, singleton, foreign = 0x20000000, 0x10000, 0x20000
    vtable, otable = 0x80000000, 0x40000000
    moved("end-no-parts", "The fixed part ends at the last mapped byte.", 44, 0x50, [], {})
    moved("end-resilient-fits", "The 4 bytes end the segment.", 48, 0x50 | resilient, [], {})
    moved("end-resilient-cut", "The resilient superclass is not mapped.", 44, 0x50 | resilient, [], {},
          ("resilientSuperclass:unmappedAddress",))
    moved("end-resilient-cut-first", "Nothing after the first cut part is read or named.", 44,
          0x50 | resilient | singleton | vtable | otable, [], {}, ("resilientSuperclass:unmappedAddress",))
    moved("end-singleton-fits", "Three empty words.", 56, 0x50 | singleton, [], {})
    moved("end-singleton-cut", "8 of the 12 bytes are mapped.", 52, 0x50 | singleton, [], {}, ("completion:unmappedAddress",))
    moved("end-foreign-cut", "The one word is not mapped; the tables after it are not read.", 44, 0x50 | foreign | vtable, [], {},
          ("completion:unmappedAddress",))
    moved("end-method-header-cut", "4 of the header's 8 bytes: no methodTableOffset.", 48, 0x50 | vtable, [(44, 5)], {},
          ("methods:unmappedAddress",))
    moved("end-method-header-fits", "A header with no method.", 52, 0x50 | vtable, [(44, 5)], {"methodTableOffset": 5})
    empty_method = [{"index": 0, "address": hexa(END - 8), "kind": "method"}]
    moved("end-method-entries-fit", "The last method ends the segment.", 60, 0x50 | vtable, [(44, 5), (48, 1)],
          {"methodTableOffset": 5, "methods": empty_method})
    moved("end-method-entries-cut", "One method more than fits: nothing of the part is written.", 60, 0x50 | vtable,
          [(44, 5), (48, 2)], {}, ("methods:unmappedAddress",))
    moved("end-methods-cut-before-overrides", "Only the first cut part is named.", 48, 0x50 | vtable | otable, [], {},
          ("methods:unmappedAddress",))
    moved("end-override-header-cut", "The methods are written; the override count is not mapped.", 60, 0x50 | vtable | otable,
          [(44, 5), (48, 1)], {"methodTableOffset": 5, "methods": empty_method}, ("overrides:unmappedAddress",))
    moved("end-override-count-zero", "A count of 0 at the last mapped word.", 48, 0x50 | otable, [], {})
    empty_override = [{"index": 0, "address": hexa(END - 12), "class": {"declined": "nullReference"}, "declined": "nullReference"}]
    moved("end-override-entries-fit", "The last override ends the segment.", 60, 0x50 | otable, [(44, 1)],
          {"overrides": empty_override})
    moved("end-override-entries-cut", "One override more than fits.", 60, 0x50 | otable, [(44, 2)], {},
          ("overrides:unmappedAddress",))

    # A generic context without parameters: two pointers, the header, then what is only stepped over.
    for label, bit in (("pack", 0x10000), ("value", 0x40000)):
        moved(f"end-{label}-count-unmapped", "M declines the context, so nothing behind it is located.",
              60, 0xD0 | vtable | otable, [(52, 0), (56, bit)], {}, ("tables:notLocated",), rule="§4, M §7.1")
        moved(f"end-{label}-count-unmapped-without-parts", "Also when no part is announced.", 60, 0xD0,
              [(52, 0), (56, bit)], {}, ("tables:notLocated",), rule="§4, M §7.1")
        moved(f"end-{label}-row-unmapped", "The count is mapped, what it announces is not.", 64, 0xD0 | singleton,
              [(52, 0), (56, bit), (60, 1)], {}, ("completion:unmappedAddress",), rule="§4, M §7.1")
        moved(f"end-{label}-row-empty", "A count of 0: the table's header stands behind it.", 72, 0xD0 | vtable,
              [(52, 0), (56, bit), (60, 0), (64, 7)], {"methodTableOffset": 7}, rule="§4, M §7.1")

    # -- tables:notLocated

    def not_located(name: str, why: str, label: str, edits: list, also_change=None, neighbour: str = "Probe") -> None:
        changes = [lose(label, "tables:notLocated")]
        if also_change:
            changes.append(also_change)
        case(name, base, "§4", why, edits, both(*changes), also=[f"/types/{at[neighbour]}"])

    not_located("unrecognized-class-flag", "An unrecognized flag: the tables are not found, the accessor is read.", "Base",
                [base.word("Base", 0, 0xC0200050)], unfollowed("Base"))
    not_located("unrecognized-struct-flag", "Whether or not the flags announce a part.", "Point",
                [base.word("Point", 0, 0x00200051)])
    not_located("class-flag-on-struct", "vtable is a class flag; on a struct it is unrecognized.", "Single",
                [base.word("Single", 0, 0x80010051)])
    not_located("both-initialization-bits", "Bits 0 and 1 together are unrecognized.", "Single",
                [base.word("Single", 0, 0x00030051)])
    gen = at["Gen"]
    # Gen: the fixed part is 44 bytes, then 8, then the header: counts at 52, flags at 58, the parameter at 60.
    not_located("generic-flags", "M declines generic: genericFlags.", "Gen", [base.put("Gen", 58, u16(8))])
    not_located("generic-parameter-kind", "M declines generic: genericParameter.", "Gen", [base.put("Gen", 60, b"\x83")])
    not_located("generic-parameter-bit-6", "Bit 6 of a parameter byte.", "Gen", [base.put("Gen", 60, b"\xc0")])
    not_located("generic-inverted-empty-set", "M declines generic: invertedProtocols.", "Gen",
                [base.put("Gen", 58, u16(2)), base.word("Gen.vtable", 0, 0)])
    not_located("generic-requirements-unmapped", "M declines generic: unmappedAddress.", "Gen", [base.put("Gen", 54, u16(0xFFFF))])
    not_located("generic-parameters-unmapped", "More parameters than the segment holds.", "Gen", [base.put("Gen", 52, u16(0xFFFF))])

    def read_still(name: str, why: str, edits: list, label: str, change=None) -> None:
        case(name, base, "§4", why, edits, change, also=[f"/types/{at[label]}"])

    read_still("class-inverted-set-flag", "M declines trailing:invertedProtocols, not for unrecognized flags: the tables are read.",
               [base.word("Base", 0, 0xC0000070)], "Base")
    read_still("struct-inverted-set-bad", "M declines trailing:invertedProtocols of a struct: completion is read.",
               [base.word("Single", 0, 0x00010071)], "Single")
    read_still("struct-prespecialized", "M declines trailing:prespecialized: completion is read.",
               [base.word("Extra", 0, 0x000900F1)], "Extra")
    case("accessor-declined-by-both", base, "§4", "M declines accessor; the tables are read as before.",
         [base.point("Probe", 12, END)], put_entry("Probe", "accessor", no("unmappedAddress")))
    case("field-metadata-does-not-matter", base, "§4", "A field descriptor that fails leaves the tables alone.",
         [base.point("Probe", 16, END)], also=[f"/types/{at['Probe']}"])

    # -- records of types

    def without(label: str, extra=None):
        def change(model):
            del model["types"][at[label]]
            if extra:
                extra(model)
        return change

    def record_declined(reason: str):
        def change(model):
            model["sections"][0] = {**model["sections"][0], "read": model["sections"][0]["read"] - 1, "declined": {reason: 1}}
        return change

    for name, why, edits, reason, label in (
            ("record-null", "A record that M declines leaves no type, and no entry of it.", [base.word("rec.Point", 0, 0)],
             "nullReference", "Point"),
            ("record-duplicate", "The second record of one descriptor.", [base.point("rec.Point", 0, "Single")],
             "duplicateRecord", "Point"),
            ("record-name-empty", "A type without a name is not listed.", [base.point("Point", 8, "name.empty")],
             "emptyName", "Point")):
        case(name, base, "§2, M §3", why, edits, without(label, record_declined(reason)), also=["/sections/0"])

    # -- what M refuses

    emit("refused-not-mach-o", base, "§1, M §2", "31 bytes are not a Mach-O header.", length=31, refusal="notMachO64")
    emit("refused-cpu", base, "§1, M §2", "Another CPU type.", edits=[[4, u32(0x01000007).hex()]], refusal="unsupportedCPU")
    emit("refused-section-outside-segment", base, "§1, M §2 step 6", "A section that M reads must lie inside its segment.",
         edits=[base.section_field("__swift5_types", "size", 2 * PAGE)], refusal="malformedSegment")


# ================================================================== base 2: protocols, conformances, parts


REQUIREMENT_KINDS = ("baseProtocol", "method", "init", "getter", "setter", "readCoroutine", "modifyCoroutine",
                     "associatedType", "associatedConformance")
# Every: flags of each requirement and the label its default word leads to (None: zero)
EVERY = ((0x00, None), (0x11, "fn.1"), (0x02, "fn.2"), (0x13, None), (0x14, "fn.4"), (0x15, "fn.5"), (0x16, "fn.6"),
         (0x31, "rec.d"), (0x35, "fn.8"), (0x36, None), (0x07, None), (0x08, None), (0x01, "fn.12"), (0x33, "rec.e"))


def requirement_keys(flags: int) -> dict:
    """`kind`, `instance`, `async` and `calleeAllocated` of a requirement that M reads."""
    kind = flags & 0xF
    made = {"kind": REQUIREMENT_KINDS[kind]}
    if flags & 0x10:
        made["instance"] = True
    if flags & 0x20:
        made["async" if kind in (1, 2, 3, 4) else "calleeAllocated"] = True
    return made


# resilient witnesses of R: (requirement, word, what §6 lists or None)
#   requirement: ("req", protocol, index) a direct pointer; ("sym", key) through a bound slot;
#   ("slot", label) through a rebased slot; ("at", label, delta) another local address; None a null word
WITNESS_SYMBOLS = {
    "Tq": "$s3Lib5ProtoP3fooyyFTq",
    "vxTq": "$s3Lib5ProtoP1aSivxTq",
    "Tl": "$s7Element3Lib5ProtoPTl",
    "Tn": "$s3Lib5ProtoP7ElementAC_SQTn",
    "Tb": "$s3Lib5ProtoPSQTb",
    "upperTL": "$s3Lib5ProtoPTL",
    "TlZ": "$s3Lib5ProtoPTlZ",
    "plainTl": "3Lib5ProtoPTl",
    "TW": "$s3Lib5ProtoP3fooyyFTW",
    "noTq": "$s3Lib5ProtoP3fooyyF",
}


def witness_base() -> Base:
    parts = Parts()
    const = parts.section("__const", alignment=8)
    strings = parts.section("__swift5_reflstr", alignment=1)
    typeref = parts.section("__swift5_typeref", alignment=1)
    text = parts.section("__text", flags=PURE)
    stubs = parts.section("__stubs", flags=STUBS)
    data = parts.section("__data", alignment=8)
    types = parts.section("__swift5_types")
    protos = parts.section("__swift5_protos")
    proto = parts.section("__swift5_proto")
    entry_list = parts.section("__swift_as_entry")
    return_list = parts.section("__swift_as_ret")
    continuation_list = parts.section("__swift_as_cont")
    dtext = parts.section("__dtext", segment="__DATA_CONST", flags=PURE)
    got = parts.section("__got", segment="__DATA_CONST", alignment=8)
    tail = parts.section("__tail", segment="__DATA_CONST", alignment=8)

    strings.label("name.demo").text("Demo")
    strings.label("names.one").text("Element")
    typeref.label("mangled.x").mangled("x")
    typeref.label("mangled.actor").mangled("ScM")
    const.label("module").u32(0).rel(None).rel("name.demo")
    code(text, *[f"fn.{i}" for i in range(1, 30)])
    stubs.label("stub.1").u32(RET, RET)
    code(dtext, "dfn.1")
    for name, target, size in (("rec.d", "fn.20", 24), ("rec.e", "fn.21", 40), ("rec.ok", "fn.22", 64), ("rec.data", "data.word", 8),
                               ("rec.stub", "stub.1", 8)):
        data.label(name).rel(target).u32(size)
    data.label("rec.null").u32(0, 8)
    data.label("data.word").u32(1, 1)

    def context(label: str, flags: int) -> None:
        strings.label(f"name.{label}").text(label)
        const.align(4).label(label).u32(flags).rel("module").rel(f"name.{label}")

    def protocol(label: str, requirements, *, flags: int = 0x30043, listed: bool = True, names: str | None = None,
                 spare: int = 0) -> None:
        context(label, flags)
        const.u32(0, len(requirements)).rel(names)
        for index, (word, target) in enumerate(requirements):
            const.label(f"{label}.r{index}").u32(word)
            const.rel(None) if target is None else const.rel(target)
        const.raw(bytes(spare))
        if listed:
            protos.label(f"rec.{label}").rel(label)

    context("Point", 0x51)
    const.rel("fn.25").rel(None).u32(0, 0)
    types.label("rec.Point").rel("Point")
    context("Widget", 0xC0000050)
    const.rel(None).rel(None).rel(None).u32(2, 10, 1, 1, 10)
    const.u32(8, 1).label("Widget.m0").u32(0x10).rel("fn.26")
    const.u32(1).label("Widget.o0").rel("Widget").rel("Widget.m0").rel("fn.27")
    types.label("rec.Widget").rel("Widget")

    protocol("Every", EVERY, names="names.one")
    protocol("Bare", ())
    protocol("Other", ((0x11, "fn.13"), (0x11, None)), flags=0x10043)
    protocol("Pro", ((0x11, "fn.14"),))
    protocol("Three", ((0x11, None), (0x11, None), (0x11, None)), spare=8)
    protocol("Unlisted", ((0x11, "fn.15"),), listed=False)

    # -- conformances

    def conformance(label: str, *, protocol_label: str = "Every", slot: str | None = None, table: str | None = None,
                    flags: int = 0, retro: bool = False, conditions: int = 0, packs: int = 0,
                    witnesses=None, generic: bool = False, actor: bool = False, spare: int = 0) -> None:
        flags |= (0x40 if retro else 0) | conditions << 8 | packs << 24
        flags |= (0x10000 if witnesses is not None else 0) | (0x20000 if generic else 0) | (0x80000 if actor else 0)
        const.align(4).label(label)
        const.rel(slot, 1) if slot else const.rel(protocol_label)
        const.rel("Point")
        const.rel(table) if table else const.u32(0)
        const.u32(flags)
        if retro:
            const.rel("module")
        for _ in range(conditions):
            const.u32(0x1F).rel("mangled.x").u32(0)
        for _ in range(packs):
            const.u32(0, 0)
        if witnesses is not None:
            const.label(f"{label}.count").u32(len(witnesses))
            for index, (requirement, word) in enumerate(witnesses):
                const.label(f"{label}.w{index}")
                if requirement is None:
                    const.u32(0)
                elif requirement[0] == "sym":
                    const.rel(f"slot.{requirement[1]}", 1)
                elif requirement[0] == "slot":
                    const.rel(requirement[1], 1)
                else:
                    const.rel(requirement[1], requirement[2])
                const.rel(None) if word is None else const.rel(word)
        if generic:
            const.u32(0, 0, 0)
        if actor:
            const.rel("mangled.actor").u32(0)
        const.raw(bytes(spare))
        proto.label(f"rec.{label}").rel(label)

    def requirement(protocol_label: str, index: int):
        return ("at", f"{protocol_label}.r{index}", 0)

    resilient = [
        (requirement("Every", 1), "fn.1"), (requirement("Every", 7), "rec.ok"), (("sym", "Tq"), "fn.2"),
        (("sym", "Tl"), "fn.2"), (("sym", "Tn"), "fn.2"), (("sym", "Tb"), "fn.2"),
        (requirement("Every", 0), "fn.3"), (requirement("Every", 10), "fn.3"), (requirement("Every", 11), "fn.3"),
        (requirement("Every", 3), None), (requirement("Every", 8), "fn.4"), (("sym", "vxTq"), None),
        (("sym", "Tq"), "rec.ok"), (None, "fn.5"), (("at", "Every.r1", 4), "fn.5"), (requirement("Other", 0), "fn.5"),
        (("slot", "slot.req"), "fn.6"), (("sym", "noTq"), "fn.7"),
    ]

    conformance("full", table="table.full")
    conformance("bare", protocol_label="Bare", table="table.bare")
    conformance("imported", slot="slot.lib", table="table.imported")
    conformance("unlisted", protocol_label="Unlisted", table="table.unlisted")
    conformance("none")
    conformance("pattern", protocol_label="Other", table="table.pattern", generic=True)
    conformance("res", witnesses=resilient)
    conformance("pro", protocol_label="Pro", table="table.pro", witnesses=[(requirement("Pro", 0), "fn.9")])
    one = [(requirement("Every", 1), "fn.10")]
    combos = (("retro", dict(retro=True)), ("cond", dict(conditions=1)), ("pack", dict(packs=1)),
              ("retroCond", dict(retro=True, conditions=2)), ("retroPack", dict(retro=True, packs=2)),
              ("condPack", dict(conditions=1, packs=1)), ("three", dict(retro=True, conditions=3, packs=1)),
              ("every", dict(retro=True, conditions=1, packs=1, generic=True, actor=True)))
    for label, shape in combos:
        conformance(label, witnesses=one, **shape)
    conformance("tail", protocol_label="Three", table="table.tail")
    conformance("spare", protocol_label="Bare", spare=16)

    # -- witness tables and other slots

    got.label("slot.lib").bind("_$s3Lib5ProtoMp")
    got.label("slot.class").bind("_$s3Lib4BaseCMn")
    got.label("slot.req").rebase("Every.r2")
    for key, symbol in WITNESS_SYMBOLS.items():
        got.label(f"slot.{key}").bind("_" + symbol)
    got.label("slot.zero").u64(0)
    got.label("slot.junk").u64(0x1234)
    for name, symbol in (("make", "_$s3Lib4makeyyF"), ("other", "_objc_retain")):
        got.label(f"slot.{name}").bind(symbol)
    got.label("zeros").u64(0).u64(0).u64(0)

    got.label("table.bare").rebase("bare")
    got.label("table.imported").rebase("imported").u64(0)
    got.label("table.unlisted").rebase("unlisted").rebase("fn.15")
    got.label("table.pattern").rebase("pattern").rebase("fn.16").u64(0)
    got.label("table.pro").rebase("pro").rebase("fn.17")
    got.label("table.full").rebase("full")
    got.rebase("Point")                     # 0 base protocol
    got.rebase("fn.1")                      # 1 method
    got.bind("_$s3Lib4makeyyF")             # 2 init
    got.u64(0)                              # 3 getter
    got.rebase("fn.4")                      # 4 setter
    got.rebase("dfn.1")                     # 5 readCoroutine
    got.bind("_objc_retain")                # 6 modifyCoroutine
    got.rebase("rec.d")                     # 7 async method
    got.rebase("fn.8")                      # 8 callee-allocated
    got.u64(0)                              # 9 callee-allocated
    got.u64(0x1234)                         # 10 associated type
    got.rebase("fn.11")                     # 11 associated conformance
    got.rebase("fn.12")                     # 12 static method
    got.rebase("rec.e")                     # 13 async getter

    used = len(got.data) + 8                # the word of __dtext, aligned
    tail.raw(bytes(PAGE - 32 - used))
    tail.label("table.tail").rebase("tail").u64(0).u64(0).rebase("fn.18")

    for label, target in (("as.e0", "fn.19"), ("as.e1", "dfn.1"), ("as.e2", None), ("as.e3", "stub.1"), ("as.e4", "data.word"),
                          ("as.e5", "rec.ok"), ("as.e6", "fn.19"), ("as.e7", None)):
        entry_list.label(label)
        if target is None:
            entry_list.u32(0)
        else:
            entry_list.rel(target, 2 if label == "as.e6" else 0)
    return_list.label("ret.e0").rel("fn.23").label("ret.e1").rel("fn.23")
    continuation_list.label("cont.e0").rel("fn.24").label("cont.e1").rel("fn.24").label("cont.e2").u32(0)

    base = parts.build("synthetic-witnesses")
    if base.va("table.tail") != END - 32 or base.va("module") >= BASE + PAGE or base.va("cont.e2") >= BASE + PAGE:
        raise ValueError("the layout of the witness base moved")
    patch_rel(base, "as.e7", 0, END)
    witness_model(base, resilient, combos)
    return base


def witness_outcome(base: Base, flags: int, target: str | None) -> dict:
    """What a word of the base holds for a requirement with these flags (§3)."""
    if target is None:
        return {}
    if flags & 0x20 and flags & 0xF in (5, 6):
        return no("calleeAllocated")
    if target.startswith("rec."):
        sizes = {"rec.d": ("fn.20", 24), "rec.e": ("fn.21", 40), "rec.ok": ("fn.22", 64)}
        return rec(base, target, *sizes[target])
    return fn(base, target)


def witness_model(base: Base, resilient: list, combos: tuple) -> None:
    h = base.h
    widget = {"form": "direct", "kind": "class", "address": h("Widget"), "name": "Demo.Widget"}
    types = [
        {"address": h("Point"), "kind": "struct", "name": "Demo.Point", "accessor": fn(base, "fn.25")},
        {"address": h("Widget"), "kind": "class", "name": "Demo.Widget", "methodTableOffset": 8,
         "methods": [{"index": 0, "address": h("Widget.m0"), "kind": "method", "instance": True, **fn(base, "fn.26")}],
         "overrides": [{"index": 0, "address": h("Widget.o0"), "class": widget,
                        "method": {"address": h("Widget.m0"), "index": 0}, "kind": "method", "instance": True,
                        **fn(base, "fn.27")}]},
    ]

    def protocol(label: str, requirements) -> dict:
        made = {"address": h(label), "name": f"Demo.{label}"}
        defaults = []
        for index, (flags, target) in enumerate(requirements):
            if target is not None and 1 <= flags & 0xF <= 6:
                defaults.append({"index": index, "address": h(f"{label}.r{index}"), **requirement_keys(flags),
                                 **witness_outcome(base, flags, target)})
        if defaults:
            made["defaults"] = defaults
        return made

    protocols = [protocol("Every", EVERY), protocol("Bare", ()), protocol("Other", ((0x11, "fn.13"), (0x11, None))),
                 protocol("Pro", ((0x11, "fn.14"),)), protocol("Three", ((0x11, None),) * 3)]

    def slot(table: str, index: int, flags: int, result: dict) -> dict:
        return {"index": index, "address": h(table, 8 * (index + 1)), **requirement_keys(flags), **result}

    slot_results = {1: fn(base, "fn.1"), 2: sym("$s3Lib4makeyyF"), 3: {}, 4: fn(base, "fn.4"), 5: fn(base, "dfn.1"),
                    6: sym("objc_retain"), 7: rec(base, "rec.d", "fn.20", 24), 8: no("calleeAllocated"), 9: {},
                    12: fn(base, "fn.12"), 13: rec(base, "rec.e", "fn.21", 40)}

    def resilient_entry(owner: str, index: int, item: tuple) -> dict | None:
        requirement, word = item
        made = {"index": index, "address": h(f"{owner}.w{index}")}
        if requirement is None:
            return {**made, **no("nullReference")}
        if requirement[0] == "sym":
            symbol = WITNESS_SYMBOLS[requirement[1]]
            if requirement[1] in ("Tl", "Tn", "Tb"):
                return None
            made["requirement"] = sym(symbol)
            if requirement[1] == "noTq":
                return {**made, **no("importedSymbolKind")}
            if requirement[1] == "vxTq":
                return {**made, **(no("calleeAllocated") if word else {})}
            return {**made, **witness_outcome(base, 0, word)}
        if requirement[0] == "slot":
            made["requirement"] = {"address": h("Every.r2"), "index": 2}
            return {**made, **requirement_keys(0x02), **witness_outcome(base, 0x02, word)}
        label, delta = requirement[1], requirement[2]
        protocol_label, number = label.split(".r")
        if protocol_label != "Every" and owner != "pro" or delta:
            made["requirement"] = {"address": h(label, delta)}
            return {**made, **no("requirementDescriptor")}
        flags = EVERY[int(number)][0] if protocol_label == "Every" else 0x11
        if flags & 0xF in (0, 7, 8):
            return None
        made["requirement"] = {"address": h(label), "index": int(number)}
        return {**made, **requirement_keys(flags), **witness_outcome(base, flags, word)}

    def conformance(label: str, protocol_name: str | None) -> dict:
        made = {"address": h(label), "type": "Demo.Point"}
        if protocol_name:
            made["protocol"] = protocol_name
        return made

    conformances = []
    full = conformance("full", "Demo.Every")
    full["witnesses"] = [slot("table.full", index, EVERY[index][0], slot_results[index]) for index in slot_results]
    conformances.append(full)
    conformances.append(conformance("bare", "Demo.Bare"))
    imported = conformance("imported", "Lib.Proto")
    set_part(imported, "witnesses:importedProtocol")
    conformances.append(imported)
    unlisted = conformance("unlisted", "Demo.Unlisted")
    set_part(unlisted, "witnesses:notLocated")
    conformances.append(unlisted)
    conformances.append(conformance("none", "Demo.Every"))
    pattern = conformance("pattern", "Demo.Other")
    pattern["witnesses"] = [slot("table.pattern", 0, 0x11, fn(base, "fn.16")), slot("table.pattern", 1, 0x11, {})]
    conformances.append(pattern)
    res = conformance("res", "Demo.Every")
    res["resilientWitnesses"] = [entry for entry in (resilient_entry("res", i, item) for i, item in enumerate(resilient)) if entry]
    conformances.append(res)
    pro = conformance("pro", "Demo.Pro")
    pro["witnesses"] = [slot("table.pro", 0, 0x11, fn(base, "fn.17"))]
    pro["resilientWitnesses"] = [{"index": 0, "address": h("pro.w0"), "requirement": {"address": h("Pro.r0"), "index": 0},
                                  **requirement_keys(0x11), **fn(base, "fn.9")}]
    conformances.append(pro)
    for label, _ in combos:
        made = conformance(label, "Demo.Every")
        made["resilientWitnesses"] = [{"index": 0, "address": h(f"{label}.w0"),
                                       "requirement": {"address": h("Every.r1"), "index": 1},
                                       **requirement_keys(0x11), **fn(base, "fn.10")}]
        conformances.append(made)
    last = conformance("tail", "Demo.Three")
    last["witnesses"] = [slot("table.tail", index, 0x11, result)
                         for index, result in enumerate(({}, {}, fn(base, "fn.18")))]
    conformances.append(last)
    conformances.append(conformance("spare", "Demo.Bare"))

    part = lambda label, result: {"address": h(label), **result}
    entries = [part(f"as.e{i}", result) for i, result in enumerate((
        fn(base, "fn.19"), fn(base, "dfn.1"), {}, no("stub"), no("notCode"), no("notCode"), no("misalignedAddress"),
        no("unmappedAddress")))]
    returns = [part("ret.e0", fn(base, "fn.23")), part("ret.e1", fn(base, "fn.23"))]
    continuations = [part("cont.e0", fn(base, "fn.24")), part("cont.e1", fn(base, "fn.24")), part("cont.e2", {})]
    for listed in (entries, returns, continuations):
        for index, item in enumerate(listed):
            item["index"] = index
    base.index = {label: index for index, label in enumerate(
        ["full", "bare", "imported", "unlisted", "none", "pattern", "res", "pro", *[c[0] for c in combos], "tail", "spare"])}
    base.protocols = {label: index for index, label in enumerate(("Every", "Bare", "Other", "Pro", "Three"))}
    sections = [base.section_object("__swift5_types", 2), base.section_object("__swift5_protos", 5),
                base.section_object("__swift5_proto", len(conformances)), base.section_object("__swift_as_entry", 8),
                base.section_object("__swift_as_ret", 2), base.section_object("__swift_as_cont", 3)]
    document(base, types=types, protocols=protocols, conformances=conformances, sections=sections,
             asyncEntries=entries, asyncReturns=returns, asyncContinuations=continuations)


def witness_cases(base: Base) -> None:
    at, protocols = base.index, base.protocols
    va, h = base.va, base.h

    emit("accounting-every-kind", base, "§8", "One image with every kind of entry: the counts, the sections, both types.",
         values=base_values(base) + [("/sections", base.model["sections"]), ("/types", base.model["types"])])

    def unchanged(name: str, rule: str, why: str, key: str, *indices: int) -> None:
        emit(name, base, rule, why, values=[(f"/{key}/{index}", base.model[key][index]) for index in indices])

    unchanged("defaults-of-every-kind", "§5", "Listed: kinds 1 to 6 with a default, async, callee-allocated, static. Not listed: "
              "an empty default and the other kinds.", "protocols", protocols["Every"])
    unchanged("protocol-without-requirements", "§5", "No defaults key, and nothing declined.", "protocols", protocols["Bare"])
    unchanged("default-of-a-protocol-that-is-not-resilient", "§5", "The word is read whatever the resilient bit says.",
              "protocols", protocols["Other"])
    unchanged("witness-slots-of-every-kind", "§6", "Slots 1 to 9, 12 and 13; base protocol, associated type and associated "
              "conformance slots are not listed.", "conformances", at["full"])
    unchanged("witness-table-without-requirements", "§6", "The header passes and there is no slot.", "conformances", at["bare"])
    unchanged("witness-table-of-imported-protocol", "§6 check 2", "The slots of an imported protocol are not listed.",
              "conformances", at["imported"])
    unchanged("witness-table-protocol-in-no-record", "§6 check 3", "A local protocol that is not in `protocols`.",
              "conformances", at["unlisted"])
    unchanged("conformance-without-table", "§6", "Nothing to read.", "conformances", at["none"])
    unchanged("generic-witness-table-pattern", "§6", "The slots of a pattern, one empty; the type is not generic.",
              "conformances", at["pattern"])
    unchanged("resilient-witnesses-of-every-kind", "§6", "Each requirement word of the table in §6; index counts the stored row.",
              "conformances", at["res"])
    for label in ("retro", "cond", "pack", "retroCond", "retroPack", "condPack", "three", "every"):
        unchanged(f"resilient-after-{label}", "§6, M §10", "The count stands after the optional parts before it.",
                  "conformances", at[label])
    unchanged("async-lists", "§7", "Elements of the three sections, with each way an element can fail.", "asyncEntries",
              *range(8))
    unchanged("async-returns-and-continuations", "§7", "Two elements that share a function; one empty element.",
              "asyncContinuations", 0, 1, 2)

    # -- a requirement seen from three places: the default, a witness slot and a resilient witness

    pro, pro_protocol = at["pro"], protocols["Pro"]

    def three(default, witness, resilient_result, keys, listed: bool = True):
        """`default` None: the default word is zero."""
        def change(model):
            item = model["protocols"][pro_protocol]
            item.pop("defaults", None)
            conf = model["conformances"][pro]
            conf.pop("witnesses", None)
            conf.pop("resilientWitnesses", None)
            if not listed:
                return
            if default is not None:
                item["defaults"] = [{"index": 0, "address": h("Pro.r0"), **keys, **default}]
            conf["witnesses"] = [{"index": 0, "address": h("table.pro", 8), **keys, **witness}]
            conf["resilientWitnesses"] = [{"index": 0, "address": h("pro.w0"),
                                           "requirement": {"address": h("Pro.r0"), "index": 0}, **keys, **resilient_result}]
        return change

    def requirement(name: str, why: str, flags: int, edits=(), default=None, witness=None, resilient_result=None,
                    keys=None, listed: bool = True, rule: str = "§3, §5, §6") -> None:
        case(name, base, rule, why, [base.word("Pro.r0", 0, flags), *edits],
             three(default, witness, resilient_result, requirement_keys(flags) if keys is None else keys, listed),
             also=[f"/protocols/{pro_protocol}", f"/conformances/{pro}"])

    default, witness, stored = fn(base, "fn.14"), fn(base, "fn.17"), fn(base, "fn.9")
    for flags, label in ((0x12, "init"), (0x03, "static-getter"), (0x14, "setter"), (0x15, "read-coroutine"),
                         (0x16, "modify-coroutine"), (0xABCD0011, "discriminator")):
        requirement(f"requirement-{label}", "A kind from 1 to 6 is listed in all three places.", flags,
                    default=default, witness=witness, resilient_result=stored)
    for flags, label in ((0x00, "base-protocol"), (0x07, "associated-type"), (0x08, "associated-conformance"),
                         (0x10, "base-protocol-instance")):
        requirement(f"requirement-{label}", "Kinds 0, 7 and 8 are listed nowhere.", flags, listed=False)
    for flags, label in ((0x20, "base-protocol-0x20"), (0x27, "associated-type-0x20"), (0x48, "associated-conformance-0x40")):
        requirement(f"requirement-{label}", "M declines it for unrecognized bits, but its kind is one that is not listed.",
                    flags, listed=False)
    for flags in (0x09, 0x1F, 0x29):
        reason = no(f"requirementKind:{flags & 0xF}")
        requirement(f"requirement-unknown-kind-0x{flags:x}", "A kind M does not know is listed, declined, with no other key.",
                    flags, default=reason, witness=reason, resilient_result=reason, keys={})
    reason = no("requirementKind:10")
    requirement("requirement-unknown-kind-empty-default", "Its default is empty, so only the witnesses are listed; a zero slot "
                "does not make a declined declaration empty.", 0x4A,
                [base.word("Pro.r0", 4, 0), base.word("pro.w0", 4, 0), *base.leave_out_slot("table.pro", 8)],
                None, reason, reason, keys={})
    for flags, kind in ((0x51, "method"), (0x91, "method"), (0x80000111 & 0xFFFF, "method"), (0x8013, "getter")):
        reason = no("unrecognizedFlags")
        requirement(f"requirement-unrecognized-0x{flags:x}", "M declines it: of the four keys only kind is written.", flags,
                    default=reason, witness=reason, resilient_result=reason, keys={"kind": kind})
    reason = no("unrecognizedFlags")
    requirement("requirement-unrecognized-empty-words", "An empty default is not listed; an empty slot or word of a declined "
                "declaration is declined.", 0x51,
                [base.word("Pro.r0", 4, 0), base.word("pro.w0", 4, 0), *base.leave_out_slot("table.pro", 8)],
                None, reason, reason, keys={"kind": "method"})

    record = rec(base, "rec.ok", "fn.22", 64)
    to_records = [base.point("Pro.r0", 4, "rec.ok"), base.point("pro.w0", 4, "rec.ok"), base.rebase_slot("table.pro", 8, "rec.ok")]
    for flags, label in ((0x31, "method"), (0x22, "static-init"), (0x33, "getter"), (0x34, "setter")):
        requirement(f"requirement-async-{label}", "An async requirement leads to a record from a word and from a slot.", flags,
                    to_records, record, record, record)
    reason = no("unmappedAddress")
    requirement("requirement-async-leads-to-code", "An instruction read as a record leads below the image; the slot's and the "
                "word's targets too.", 0x31, default=reason, witness=reason, resilient_result=reason)
    for flags, label in ((0x35, "read"), (0x26, "static-modify")):
        reason = no("calleeAllocated")
        requirement(f"requirement-callee-{label}", "Callee-allocated in all three places.", flags,
                    default=reason, witness=reason, resilient_result=reason)
    requirement("requirement-callee-empty", "Empty words and an empty slot stay empty.", 0x35,
                [base.word("Pro.r0", 4, 0), base.word("pro.w0", 4, 0), *base.leave_out_slot("table.pro", 8)],
                None, {}, {})
    reason = no("calleeAllocated")
    requirement("requirement-callee-before-slot", "The declaration is settled before the slot is resolved.", 0x35,
                [base.rebase_slot("table.pro", 8, "fn.17", 1 << 36)], reason, reason, reason)
    requirement("requirement-callee-before-imported-slot", "A slot bound to a symbol gives calleeAllocated, not the symbol.",
                0x36, [base.bind_slot("table.pro", 8, base.ordinal("slot.make"))], reason, reason, reason)
    reason = no("unmappedAddress")
    requirement("requirement-default-unmapped", "M declines a requirement whose default is not mapped, and that reason is the "
                "declaration's in all three places.", 0x11, [base.point("Pro.r0", 4, END)], reason, reason, reason,
                keys={"kind": "method"}, rule="§5, §6, M §9")

    # -- the default word alone

    def default_word(name: str, why: str, edits: list, result: dict | None) -> None:
        case(name, base, "§3, §5", why, edits,
             three(result, witness, stored, requirement_keys(0x11)))

    default_word("default-empty", "An empty default is not listed; the witnesses stand.", [base.word("Pro.r0", 4, 0)], None)
    default_word("default-misaligned", "A default is a code address.", [base.point("Pro.r0", 4, "fn.14", 2)], no("misalignedAddress"))
    default_word("default-not-code", "Data.", [base.point("Pro.r0", 4, "data.word")], no("notCode"))
    default_word("default-stub", "A stub.", [base.point("Pro.r0", 4, "stub.1")], no("stub"))
    default_word("default-record-not-followed", "A record of a method that is not async.",
                 [base.point("Pro.r0", 4, "rec.ok")], no("notCode"))

    def async_default(name: str, why: str, target, reason: str, add: int = 0) -> None:
        case(name, base, "§3.2, §5", why, [base.word("Pro.r0", 0, 0x31), base.point("Pro.r0", 4, target, add),
                                           base.point("pro.w0", 4, "rec.ok"), base.rebase_slot("table.pro", 8, "rec.ok")],
             three(no(reason), record, record, requirement_keys(0x31)))

    async_default("default-async-record-null", "A null word in the record.", "rec.null", "nullReference")
    async_default("default-async-record-data", "The record leads to data.", "rec.data", "notCode")
    async_default("default-async-record-stub", "The record leads to a stub.", "rec.stub", "stub")
    async_default("default-async-record-misaligned", "A record at an address that is no multiple of 4.", "rec.ok",
                  "misalignedAddress", 2)

    # -- the witness slot alone

    def witness_slot(name: str, why: str, edits: list, result: dict, flags: int = 0x11) -> None:
        case(name, base, "§3, §6", why, edits, three(default, result, stored, requirement_keys(flags)))

    for name, why, edits, result in (
            ("slot-misaligned-target", "The slot's target is a code address.", [base.rebase_slot("table.pro", 8, va("fn.17") + 2)],
             no("misalignedAddress")),
            ("slot-not-code", "Data.", [base.rebase_slot("table.pro", 8, "data.word")], no("notCode")),
            ("slot-stub", "A stub.", [base.rebase_slot("table.pro", 8, "stub.1")], no("stub")),
            ("slot-record-not-followed", "A record for a method that is not async.", [base.rebase_slot("table.pro", 8, "rec.ok")],
             no("notCode")),
            ("slot-target-unmapped", "A rebase to an address that is not mapped.", [base.rebase_slot("table.pro", 8, END + 8)],
             no("unmappedAddress")),
            ("slot-tagged", "A rebase with tag bits.", [base.rebase_slot("table.pro", 8, "fn.17", 1 << 36)], no("taggedPointer")),
            ("slot-import-index", "An ordinal past the imports.", [base.bind_slot("table.pro", 8, 0xFFFF)], no("importIndex")),
            ("slot-bound-addend", "A bind with an addend.", [base.bind_slot("table.pro", 8, base.ordinal("slot.make"), 4)],
             no("boundAddend")),
            ("slot-symbol", "A slot bound to a symbol that is no method descriptor: the symbol.",
             [base.bind_slot("table.pro", 8, base.ordinal("slot.other"))], sym("objc_retain")),
            ("slot-code-in-data-segment", "Code in another segment.", [base.rebase_slot("table.pro", 8, "dfn.1")], fn(base, "dfn.1"))):
        witness_slot(name, why, edits, result)
    imports = base.fixups() + struct.unpack_from("<I", base.data, base.fixups() + 8)[0]
    emit("slot-import-name", base, "§3 rule 4, M §4.1", "The import of one symbol names an empty string.",
         edits=[[imports + 4 * base.ordinal("slot.other"), u32(1).hex()]],
         values=[(f"/conformances/{at['full']}/witnesses/5/declined", "importName"),
                 (f"/conformances/{at['full']}/witnesses/5/symbol", None),
                 (f"/conformances/{at['full']}/witnesses/1/symbol", "$s3Lib4makeyyF")])

    def full_entry(index: int, **change_to):
        """One listed slot of the full table, by requirement index."""
        def change(model):
            for entry in model["conformances"][at["full"]]["witnesses"]:
                if entry["index"] == index:
                    for key in ("function", "symbol", "declined", "asyncRecord", "contextSize"):
                        entry.pop(key, None)
                    entry.update(change_to)
        return change

    case("slot-not-a-fixup", base, "§3 rule 4", "A slot that no chain reaches, with a value.",
         [base.put("table.full", 32, u64(0x1234))], full_entry(3, declined="slotNotAFixup"))
    case("slot-not-a-fixup-zero-is-empty", base, "§3 rule 2", "The same slot holds zeros in the base: empty, not slotNotAFixup.",
         [base.put("table.full", 80, u64(0x1234))], full_entry(9, declined="calleeAllocated"),
         also=[f"/conformances/{at['full']}/witnesses/2"])

    def chain_cut(model, after: int) -> None:
        """The chain ends at the slot of requirement `after`: later fixups are not reached."""
        for entry in model["conformances"][at["full"]]["witnesses"]:
            if entry["index"] > after and ("function" in entry or "symbol" in entry):
                for key in ("function", "symbol", "asyncRecord", "contextSize"):
                    entry.pop(key, None)
                entry["declined"] = "slotNotAFixup"
        tail_item = model["conformances"][at["tail"]]
        tail_item.pop("witnesses", None)
        set_part(tail_item, "witnesses:slotNotAFixup")

    def zero_in_chain(name: str, why: str, index: int) -> None:
        def change(model):
            full_entry(index)(model)
            chain_cut(model, index)
        case(name, base, "§3 rules 2 to 4", why, [base.zero_slot("table.full", 8 * (index + 1))], change)

    zero_in_chain("slot-zero-in-chain", "Zeros written over a slot of a chain: it is empty; the chain ends there, so later "
                  "slots are not fixups, empty ones stay empty and callee-allocated ones stay declined.", 1)
    zero_in_chain("slot-zero-in-chain-async", "A slot of zeros where an async witness stood.", 7)
    zero_in_chain("slot-zero-in-chain-last-of-table", "The last slot of the table, followed in the chain by another table.", 13)
    case("slot-zero-at-chain-end", base, "§3 rule 2", "The last slot of the page's chain holds zeros: empty, and M §4.1 is not "
         "consulted, which for format 6 would give the image base.", [base.zero_slot("table.tail", 24)],
         lambda model: model["conformances"][at["tail"]]["witnesses"][2].pop("function"))

    # -- resilient witness: the word

    def stored_word(name: str, why: str, edits: list, result: dict) -> None:
        case(name, base, "§3, §6", why, edits, three(default, witness, result, requirement_keys(0x11)))

    stored_word("resilient-word-empty", "An empty word.", [base.word("pro.w0", 4, 0)], {})
    stored_word("resilient-word-misaligned", "A code address.", [base.point("pro.w0", 4, "fn.9", 2)], no("misalignedAddress"))
    stored_word("resilient-word-unmapped", "Not mapped.", [base.point("pro.w0", 4, END)], no("unmappedAddress"))
    stored_word("resilient-word-not-code", "Data.", [base.point("pro.w0", 4, "data.word")], no("notCode"))
    stored_word("resilient-word-stub", "A stub.", [base.point("pro.w0", 4, "stub.1")], no("stub"))

    # -- resilient witness: the requirement

    def requirement_word(name: str, why: str, edits: list, requirement_object: dict | None, result: dict, keys=None,
                         listed: bool = True, others=None) -> None:
        def change(model):
            if others:
                others(model)
            conf = model["conformances"][pro]
            if not listed:
                conf.pop("resilientWitnesses")
                return
            item = {"index": 0, "address": h("pro.w0"), **(keys or {}), **result}
            if requirement_object:
                item["requirement"] = requirement_object
            conf["resilientWitnesses"] = [item]
        case(name, base, "§6", why, edits, change, also=[f"/conformances/{pro}"])

    bad = no("requirementDescriptor")
    for name, address, why in (
            ("other-protocol", va("Other.r0"), "A requirement of another protocol."),
            ("default-word", va("Pro.r0", 4), "The default word of a requirement is not the requirement."),
            ("descriptor", va("Pro"), "The protocol's descriptor."),
            ("past-requirements", va("Pro.r0", 8), "The address after the last requirement."),
            ("code", va("fn.1"), "A local address that is no requirement."),
            ("unmapped", END + 8, "A local address outside the image.")):
        requirement_word(f"resilient-requirement-{name}", why, [base.point("pro.w0", 0, address)],
                         {"address": hexa(address)}, bad)
    requirement_word("resilient-requirement-null", "A null requirement.", [base.word("pro.w0", 0, 0)], None, no("nullReference"))
    requirement_word("resilient-requirement-null-empty-word", "A declined declaration is not empty.",
                     [base.word("pro.w0", 0, 0), base.word("pro.w0", 4, 0)], None, no("nullReference"))
    requirement_word("resilient-requirement-slot-zero", "A requirement pointer's slot of zeros does not resolve.",
                     [base.through("pro.w0", 0, "slot.zero")], None, no("slotNotAFixup"))
    requirement_word("resilient-requirement-slot-junk", "A requirement pointer's slot that is no fixup.",
                     [base.through("pro.w0", 0, "slot.junk")], None, no("slotNotAFixup"))
    def res_loses_requirement(model):
        # One witness of `res`, for another protocol, goes through the same slot.
        shared = [item for item in model["conformances"][at["res"]]["resilientWitnesses"]
                  if item.get("requirement", {}).get("index") == 2]
        if len(shared) != 1:
            raise ValueError("one witness of res goes through slot.req")
        kept = {key: shared[0][key] for key in ("index", "address")}
        shared[0].clear()
        shared[0].update(kept, requirement={"address": h("Pro.r0")}, declined="requirementDescriptor")

    requirement_word("resilient-requirement-slot-local", "Through a slot that holds a requirement's address; for another "
                     "protocol the same address is no requirement.",
                     [base.through("pro.w0", 0, "slot.req"), base.rebase_slot("slot.req", 0, "Pro.r0")],
                     {"address": h("Pro.r0"), "index": 0}, stored, requirement_keys(0x11), others=res_loses_requirement)
    for key, why, result in (
            ("Tq", "An imported method: open, and the word leads to code.", stored),
            ("vxTq", "An imported modify coroutine with a yield count: callee-allocated.", no("calleeAllocated")),
            ("upperTL", "Tl in another case stands for nothing.", no("importedSymbolKind")),
            ("TlZ", "Not ending in Tl.", no("importedSymbolKind")),
            ("plainTl", "Ends in Tl and does not begin with $s.", no("importedSymbolKind")),
            ("TW", "Another suffix.", no("importedSymbolKind")),
            ("noTq", "A symbol without a suffix for a requirement.", no("importedSymbolKind"))):
        requirement_word(f"resilient-symbol-{key}", why, [base.through("pro.w0", 0, f"slot.{key}")],
                         sym(WITNESS_SYMBOLS[key]), result)
    for key in ("Tl", "Tn", "Tb"):
        requirement_word(f"resilient-symbol-{key}", "An associated type or conformance: the witness is not listed.",
                         [base.through("pro.w0", 0, f"slot.{key}"), base.word("pro.w0", 4, 0)], None, {}, listed=False)
    tq = sym(WITNESS_SYMBOLS["Tq"])
    for name, why, target, result, add in (
            ("open-record", "An open declaration with a record.", "rec.ok", record, 0),
            ("open-neither", "Data that is no record.", "data.word", no("notCode"), 0),
            ("open-stub", "A stub.", "stub.1", no("stub"), 0),
            ("open-misaligned", "Misaligned: no record is tried.", "rec.ok", no("misalignedAddress"), 2)):
        requirement_word(f"resilient-{name}", why,
                         [base.through("pro.w0", 0, "slot.Tq"), base.point("pro.w0", 4, target, add)], tq, result)

    # -- the witness table's checks

    def table(name: str, why: str, label: str, reason: str, edits: list, rule: str = "§6 check 1") -> None:
        def change(model):
            item = model["conformances"][at[label]]
            item.pop("witnesses", None)
            set_part(item, *[part for part in item.get("declined", []) if not part.startswith("witnesses:")],
                     f"witnesses:{reason}")
        case(name, base, rule, why, edits, change)

    pro_table = lambda target, add=0: [base.point("pro", 8, target, add)]
    table("header-other-conformance", "The first slot leads to another conformance.", "pro", "witnessTableHeader",
          [base.rebase_slot("table.pro", 0, "bare")])
    table("header-inside-descriptor", "4 bytes past the descriptor.", "pro", "witnessTableHeader",
          [base.rebase_slot("table.pro", 0, va("pro") + 4)])
    table("header-symbol", "An imported symbol is not this descriptor.", "pro", "witnessTableHeader",
          [base.bind_slot("table.pro", 0, base.ordinal("slot.make"))])
    table("header-zero", "A table of zeros that no chain reaches.", "pro", "witnessTableHeader", pro_table("zeros"))
    table("header-not-a-fixup", "A slot with a value that no chain reaches.", "pro", "slotNotAFixup", pro_table("slot.junk"))
    table("header-misaligned", "A table that is not at a multiple of 4.", "pro", "misalignedAddress", pro_table("table.pro", 2))
    table("header-misaligned-zeros", "Zeros at a misaligned address are not an empty slot.", "pro", "misalignedAddress",
          pro_table("zeros", 2))
    table("header-tagged", "A rebase with tag bits.", "pro", "taggedPointer", [base.rebase_slot("table.pro", 0, "pro", 1 << 36)])
    table("header-target-unmapped", "A rebase that leads nowhere.", "pro", "unmappedAddress",
          [base.rebase_slot("table.pro", 0, END)])
    table("header-import-index", "A bind with an ordinal past the imports.", "pro", "importIndex",
          [base.bind_slot("table.pro", 0, 0xFFFF)])
    table("header-slot-half-mapped", "4 of the first slot's bytes are mapped.", "pro", "unmappedAddress", pro_table(END - 4),
          "§6 check 1, M §10")
    table("witness-table-declined", "M declines witnessTable: the same reason.", "pro", "unmappedAddress", pro_table(END),
          "§6, M §10")

    def both_parts(model):
        chain_cut(model, -1)
        item = model["conformances"][at["full"]]
        item.pop("witnesses")
        set_part(item, "witnesses:witnessTableHeader")

    case("header-zero-in-chain", base, "§6 check 1, §3 rule 2",
         "An empty first slot is witnessTableHeader; the chain ends there, so the next table's header is no fixup.",
         [base.zero_slot("table.full", 0)], both_parts)

    table("imported-wrong-header", "Check 1 fails before check 2.", "imported", "witnessTableHeader",
          [base.rebase_slot("table.imported", 0, "pro")])
    table("imported-header-tagged", "A slot reason before importedProtocol.", "imported", "taggedPointer",
          [base.rebase_slot("table.imported", 0, "imported", 1 << 36)])
    table("unlisted-wrong-header", "Check 1 fails before check 3.", "unlisted", "witnessTableHeader",
          [base.rebase_slot("table.unlisted", 0, "pro")])
    table("tail-wrong-header-and-unmapped", "Check 1 fails before check 4.", "tail", "witnessTableHeader",
          [base.rebase_slot("table.tail", 0, "pro"), base.word("Three", 16, 4)], "§6 checks 1, 4")

    def protocol_part(model, label: str, *parts_declined: str) -> None:
        item = model["protocols"][protocols[label]]
        item.pop("defaults", None)
        set_part(item, *parts_declined)

    def renamed(label: str, edits: list, name: str, why: str, reason: str, protocol_name: str | None, rule: str) -> None:
        def change(model):
            item = model["conformances"][at[label]]
            item.pop("witnesses", None)
            if protocol_name is None:
                item.pop("protocol", None)
            else:
                item["protocol"] = protocol_name
            set_part(item, f"witnesses:{reason}")
        case(name, base, rule, why, edits, change)

    renamed("bare", [base.word("bare", 0, 0)], "protocol-null", "A conformance with a null protocol reference.", "notLocated",
            None, "§6 check 3")
    renamed("bare", [base.point("bare", 0, "Point")], "protocol-is-a-struct", "A local context that is not a protocol.",
            "notLocated", None, "§6 check 3")
    renamed("bare", [base.through("bare", 0, "slot.class")], "protocol-symbol-declined",
            "M declines the reference, which still has a symbol.", "importedProtocol", None, "§6 check 2")

    def pro_lost(name: str, why: str, edits: list, reason: str, extra_protocol: tuple = ()) -> None:
        def change(model):
            protocol_part(model, "Pro", "defaults:notLocated")
            conf = model["conformances"][pro]
            conf.pop("witnesses")
            set_part(conf, "witnesses:notLocated")
            conf["resilientWitnesses"] = [{"index": 0, "address": h("pro.w0"), "requirement": {"address": h("Pro.r0")},
                                           **no("requirementDescriptor")}]
        case(name, base, "§5, §6 check 3", why, edits, change)

    pro_lost("requirement-signature-flags", "requirementSignature:unrecognizedFlags: no defaults, no witness table, and a local "
             "requirement is not one of a protocol that passed check 3.", [base.word("Pro", 0, 0x01030043)], "unrecognizedFlags")
    pro_lost("requirement-signature-unmapped", "requirementSignature:unmappedAddress.", [base.word("Pro", 12, 0xFFFFFF)],
             "unmappedAddress")
    pro_lost("requirements-unmapped", "requirements:unmappedAddress.", [base.word("Pro", 16, 0xFFFFFF)], "unmappedAddress")
    case("special-protocol-is-read", base, "§5", "The special protocol bits with value 1 are recognized.",
         [base.word("Pro", 0, 0x00070043)], also=[f"/protocols/{protocols['Pro']}", f"/conformances/{pro}"])
    case("associated-types-failure-changes-nothing", base, "§5", "A name count that does not fit: associatedTypes fails.",
         [base.point("Pro", 20, "names.one")], also=[f"/protocols/{protocols['Pro']}", f"/conformances/{pro}"])

    def unlisted_record(model):
        del model["protocols"][protocols["Pro"]]
        model["sections"][1] = {**model["sections"][1], "read": 4, "declined": {"nullReference": 1}}
        conf = model["conformances"][pro]
        conf.pop("witnesses")
        set_part(conf, "witnesses:notLocated")
        conf["resilientWitnesses"] = [{"index": 0, "address": h("pro.w0"), "requirement": {"address": h("Pro.r0")},
                                       **no("requirementDescriptor")}]

    case("protocol-record-removed", base, "§6 check 3", "The same protocol, no longer in a record.",
         [base.word("rec.Pro", 0, 0)], unlisted_record)

    # check 4: the tail table ends with the segment
    emit("table-ends-with-segment", base, "§6 check 4", "Three slots after the header end at the last mapped byte.",
         values=[(f"/conformances/{at['tail']}", base.model["conformances"][at["tail"]])])
    table("table-one-slot-past-segment", "A fourth requirement: one slot is not mapped, and none is listed.", "tail",
          "unmappedAddress", [base.word("Three", 16, 4)], "§6 check 4")

    def three_lost(model):
        protocol_part(model, "Three", "defaults:notLocated")
        conf = model["conformances"][at["tail"]]
        conf.pop("witnesses")
        set_part(conf, "witnesses:notLocated")

    case("not-located-before-unmapped", base, "§6 checks 3, 4", "The protocol is not read and the slots would not fit.",
         [base.word("Three", 16, 4), base.word("Three", 0, 0x01030043)], three_lost)

    # the fixups as a whole: every table, and every pointer through a slot
    def format_level(name: str, why: str, reason: str, edits: list) -> None:
        def change(model):
            for label in ("full", "bare", "imported", "unlisted", "pattern", "pro", "tail"):
                item = model["conformances"][at[label]]
                item.pop("witnesses", None)
                set_part(item, f"witnesses:{reason}")
            model["conformances"][at["imported"]].pop("protocol")
            res = model["conformances"][at["res"]]
            row = []
            for entry in res["resilientWitnesses"]:
                through = entry["index"] in (2, 11, 12, 16, 17)
                row.append({"index": entry["index"], "address": entry["address"], "declined": reason} if through else entry)
            for index in (3, 4, 5):
                row.append({"index": index, "address": h(f"res.w{index}"), "declined": reason})
            res["resilientWitnesses"] = sorted(row, key=lambda entry: entry["index"])
        case(name, base, "§3 rule 4, §6, M §4.1", why, edits, change)

    fixups = base.fixups()
    command = next(position for position, number, _ in base.commands() if number == 0x80000034)
    starts = base.segment_starts(1)
    format_level("no-chained-fixups", "No fixups command: no table is read; a witness whose requirement is a symbol can no "
                 "longer be recognized as Tl and is listed, declined.", "noChainedFixups", [[command, u32(0x7F).hex()]])
    format_level("fixup-header", "A fixups version of 1.", "fixupHeader", [[fixups, u32(1).hex()]])
    format_level("fixup-segment", "The segment offset of __DATA_CONST is wrong.", "fixupSegment",
                 [[starts + 8, u64(0).hex()]])
    format_level("fixup-format", "Pointer format 1.", "fixupFormat:1", [[starts + 6, u16(1).hex()]])

    # -- resilient witnesses: located and mapped

    def resilient_part(label: str, reason: str):
        def change(model):
            item = model["conformances"][at[label]]
            item.pop("resilientWitnesses", None)
            set_part(item, *item.get("declined", []), f"resilientWitnesses:{reason}")
        return change

    case("resilient-unrecognized-flag", base, "§6", "trailing:unrecognizedFlags: the row is not located; the witness table is.",
         [base.word("pro", 12, 0x00010001)], resilient_part("pro", "notLocated"))
    case("unrecognized-flag-without-trait", base, "§6", "Without the trait no resilient witnesses are expected.",
         [base.word("bare", 12, 0x1)], also=[f"/conformances/{at['bare']}"])
    case("resilient-retroactive-context-null", base, "§6, M §12.3", "A reference that is declined is no trailing failure.",
         [base.word("retro", 16, 0)], also=[f"/conformances/{at['retro']}"])
    case("resilient-huge-count", base, "§6, M §3.1", "4294967295 witnesses do not fit.",
         [base.word("pro.count", 0, 0xFFFFFFFF)], resilient_part("pro", "unmappedAddress"))
    case("resilient-count-larger-than-segment", base, "§6", "2048 witnesses need more than the segment holds.",
         [base.word("pro.count", 0, 2048)], resilient_part("pro", "unmappedAddress"))
    case("resilient-count-zero", base, "§6", "No witness: no key and nothing declined.",
         [base.word("pro.count", 0, 0)], lambda model: model["conformances"][pro].pop("resilientWitnesses"))

    spare = at["spare"]
    if spare != len(base.model["conformances"]) - 1:
        raise ValueError("spare must be the last conformance")

    def moved(name: str, why: str, start: int, flags: int, words: list, declined: tuple, row: list | None = None,
              rule: str = "§6, M §10") -> None:
        # These bytes hold the table of `tail`, which is given none here.
        address = END - start
        edits = [base.at(address, u32(va("Bare") - address, va("Point") - (address + 4), 0, flags)),
                 base.point("rec.spare", 0, address), base.word("tail", 8, 0)]
        for offset, value in words:
            edits.append(base.at(address + offset, u32(value)))

        def change(model):
            item = {"address": hexa(address), "type": "Demo.Point", "protocol": "Demo.Bare"}
            set_part(item, *declined)
            if row:
                item["resilientWitnesses"] = row
            model["conformances"][spare] = item
            model["conformances"][at["tail"]].pop("witnesses")

        case(name, base, rule, why, edits, change)

    moved("end-conformance-fits", "The descriptor ends at the last mapped byte.", 16, 0, [], ())
    moved("end-resilient-count-unmapped", "The count is not mapped.", 16, 0x10000, [], ("resilientWitnesses:unmappedAddress",))
    moved("end-resilient-count-zero", "A count of 0 that ends the segment.", 20, 0x10000, [], ())
    moved("end-resilient-row-unmapped", "The count is mapped, the witness is not.", 20, 0x10000, [(16, 1)],
          ("resilientWitnesses:unmappedAddress",))
    moved("end-resilient-row-fits", "One witness of zeros ends the segment.", 28, 0x10000,
          [(16, 1), (20, 0), (24, 0)], (),
          [{"index": 0, "address": hexa(END - 8), "declined": "nullReference"}])
    moved("end-resilient-row-one-too-many", "Two witnesses, one mapped: none is listed.", 28, 0x10000, [(16, 2)],
          ("resilientWitnesses:unmappedAddress",))
    moved("end-packs-stepped-over", "Pack descriptors past the end are stepped over; the count after them is not mapped.", 16,
          0x01010000, [], ("resilientWitnesses:unmappedAddress",))
    moved("end-retroactive-unmapped", "trailing:unmappedAddress: the row is not located.", 16, 0x10040, [],
          ("resilientWitnesses:notLocated",))
    moved("end-conditions-unmapped", "conditions:unmappedAddress: the row is not located.", 16, 0x10100, [],
          ("resilientWitnesses:notLocated",))
    moved("end-global-actor-unmapped", "A part after the row is not mapped: the row is read.", 28, 0x90000,
          [(16, 1), (20, 0), (24, 0)], (),
          [{"index": 0, "address": hexa(END - 8), "declined": "nullReference"}])
    moved("end-retroactive-unmapped-without-trait", "trailing:unmappedAddress without the trait declines nothing here.", 16,
          0x40, [], ())

    def table_and_row(model):
        item = model["conformances"][pro]
        item.pop("witnesses")
        item.pop("resilientWitnesses")
        set_part(item, "witnesses:witnessTableHeader", "resilientWitnesses:notLocated")

    case("both-parts-declined", base, "§6, §8", "Both lists of one conformance are declined; the parts are sorted by bytes.",
         [base.rebase_slot("table.pro", 0, "bare"), base.word("pro", 12, 0x00010001)], table_and_row)

    # -- §7: the sections

    lists = {"__swift_as_entry": "asyncEntries", "__swift_as_ret": "asyncReturns", "__swift_as_cont": "asyncContinuations"}
    order = list(lists)

    def section_index(name: str) -> int:
        return 3 + order.index(name)

    def sections(name: str, why: str, edits: list, change, rule: str = "§7, §8") -> None:
        case(name, base, rule, why, edits, change, also=["/asyncReturns", "/sections"])

    def keep_only(*names: str):
        def change(model):
            model["sections"] = model["sections"][:3] + [model["sections"][section_index(name)] for name in names]
            for name, key in lists.items():
                if name not in names:
                    model[key] = []
        return change

    for kept in order:
        sections(f"only-{lists[kept]}", "One section alone; the others are not of this contract.",
                 [base.rename_section(name, f"__other{order.index(name)}") for name in order if name != kept], keep_only(kept))
    for gone in order:
        sections(f"without-{lists[gone]}", "One section missing.", [base.rename_section(gone, "__other")],
                 keep_only(*[name for name in order if name != gone]))
    sections("no-async-sections", "An image without the sections.",
             [base.rename_section(name, f"__other{index}") for index, name in enumerate(order)], keep_only())

    def repeated(name: str, why: str, second: str, first: str):
        sections(name, why, [base.rename_section(second, first)],
                 keep_only(*[one for one in order if one != second]))

    repeated("repeated-entry-section", "The first of a name is read; a later one of the same name is not.",
             "__swift_as_ret", "__swift_as_entry")
    repeated("repeated-return-section", "The second of two sections named __swift_as_ret is not read.",
             "__swift_as_cont", "__swift_as_ret")

    def first_takes_name(model):
        entry = model["sections"][3]
        model["sections"] = model["sections"][:3] + [model["sections"][4], {**entry, "name": "__swift_as_cont"}]
        model["asyncContinuations"] = model["asyncEntries"]
        model["asyncEntries"] = []

    sections("first-section-of-the-name-wins", "An earlier section takes the name of a later one: load order decides.",
             [base.rename_section("__swift_as_entry", "__swift_as_cont")], first_takes_name)
    case("section-in-another-segment", base, "§7", "A section of that name outside __TEXT is not read.",
         [base.rename_section("__swift_as_entry", "__other"),
          base.rename_section("__dtext", "__swift_as_entry", "__DATA_CONST")],
         keep_only("__swift_as_ret", "__swift_as_cont"), also=["/sections", "/asyncEntries"])
    case("section-in-another-segment-beside-text", base, "§7", "The __TEXT one is read; the other is ignored.",
         [base.rename_section("__dtext", "__swift_as_cont", "__DATA_CONST")],
         also=["/sections", "/asyncContinuations"])

    def replaced(name: str, records: int, read: int, declined: dict | None, items, size=None, address=None):
        def change(model):
            index = section_index(name)
            made = {**model["sections"][index], "records": records, "read": read}
            made.pop("declined", None)
            if declined:
                made["declined"] = declined
            if size is not None:
                made["bytes"] = size
            if address is not None:
                made["address"] = hexa(address)
            model["sections"][index] = made
            model[lists[name]] = items(model[lists[name]])
        return change

    everything = lambda items: items
    nothing = lambda items: []
    ret = "__swift_as_ret"
    start = va("ret.e0")
    for extra in (1, 2, 3):
        # the continuation section follows, so a longer return section still ends inside __TEXT
        sections(f"partial-record-{extra}", f"{extra} bytes over two elements are one more record.",
                 [base.section_field(ret, "size", 8 + extra)],
                 replaced(ret, 3, 2, {"partialRecord": 1}, everything, size=8 + extra))
    sections("partial-record-alone", "3 bytes are no element and one partial record.", [base.section_field(ret, "size", 3)],
             replaced(ret, 1, 0, {"partialRecord": 1}, nothing, size=3))
    sections("section-empty", "A section of no bytes is there, with no record.", [base.section_field(ret, "size", 0)],
             replaced(ret, 0, 0, None, nothing, size=0))
    sections("section-misaligned", "A section that is not at a multiple of 4 is one record.",
             [base.section_field(ret, "address", start + 2)],
             replaced(ret, 1, 0, {"misalignedAddress": 1}, nothing, address=start + 2))
    sections("section-empty-misaligned", "Also when it is empty.",
             [base.section_field(ret, "address", start + 2), base.section_field(ret, "size", 0)],
             replaced(ret, 1, 0, {"misalignedAddress": 1}, nothing, size=0, address=start + 2))
    sections("section-past-segment", "A section that runs past its segment is one record.",
             [base.section_field(ret, "size", PAGE)], replaced(ret, 1, 0, {"unmappedAddress": 1}, nothing, size=PAGE))
    sections("section-not-mapped", "A section at an address that is not mapped.", [base.section_field(ret, "address", END)],
             replaced(ret, 1, 0, {"unmappedAddress": 1}, nothing, address=END))
    sections("section-not-mapped-partial-size", "Not mapped as a whole: one record, no partial one.",
             [base.section_field(ret, "size", PAGE + 1)],
             replaced(ret, 1, 0, {"unmappedAddress": 1}, nothing, size=PAGE + 1))
    sections("section-misaligned-and-not-mapped", "Alignment is checked first.", [base.section_field(ret, "address", END + 2)],
             replaced(ret, 1, 0, {"misalignedAddress": 1}, nothing, address=END + 2))
    sections("section-empty-not-mapped", "An empty range is always mapped.",
             [base.section_field(ret, "address", END), base.section_field(ret, "size", 0)],
             replaced(ret, 0, 0, None, nothing, size=0, address=END))

    def element(name: str, why: str, edits: list, index: int, result: dict) -> None:
        def change(model):
            model["asyncReturns"][index] = {"index": index, "address": h(f"ret.e{index}"), **result}
        case(name, base, "§3, §7", why, edits, change)

    element("part-empty", "A null element is an empty entry and a record that is read.", [base.word("ret.e1", 0, 0)], 1, {})
    element("part-misaligned", "A code address.", [base.point("ret.e1", 0, "fn.23", 2)], 1, no("misalignedAddress"))
    element("part-not-code", "A part is not async: a record is not followed.", [base.point("ret.e1", 0, "rec.ok")], 1, no("notCode"))
    element("part-unmapped", "Not mapped.", [base.point("ret.e1", 0, END + 4)], 1, no("unmappedAddress"))


# ================================================================== base 3: arm64e


def arm64e_base() -> Base:
    parts = Parts()
    parts.image = Image(subtype=2, pointer_format=12)
    const = parts.section("__const", alignment=8)
    strings = parts.section("__swift5_reflstr", alignment=1)
    text = parts.section("__text", flags=PURE)
    protos = parts.section("__swift5_protos")
    proto = parts.section("__swift5_proto")
    got = parts.section("__got", segment="__DATA_CONST", alignment=8)
    strings.label("name.demo").text("Demo")
    strings.label("name.P").text("P")
    strings.label("name.S").text("S")
    const.label("module").u32(0).rel(None).rel("name.demo")
    const.label("S").u32(0x51).rel("module").rel("name.S").rel(None).rel(None).u32(0, 0)
    const.label("P").u32(0x30043).rel("module").rel("name.P").u32(0, 3).rel(None)
    for index, (flags, target) in enumerate(((0x11, "fn.1"), (0x11, "fn.2"), (0x11, None))):
        const.label(f"P.r{index}").u32(flags)
        const.rel(None) if target is None else const.rel(target)
    const.label("C").rel("P").rel("S").rel("table").u32(0)
    code(text, *[f"fn.{i}" for i in range(1, 8)])
    protos.label("rec.P").rel("P")
    proto.label("rec.C").rel("C")
    got.label("slot.symbol").bind("_$s3Lib4makeyyF")
    got.label("slot.zero").u64(0)
    got.label("table").rebase("C").rebase("fn.3").u64(0).rebase("fn.4")
    base = parts.build("synthetic-arm64e")

    conformance = {"address": base.h("C"), "type": "Demo.S", "protocol": "Demo.P", "witnesses": [
        {"index": index, "address": base.h("table", 8 * (index + 1)), "kind": "method", "instance": True, **result}
        for index, result in enumerate((fn(base, "fn.3"), {}, fn(base, "fn.4")))]}
    protocol = {"address": base.h("P"), "name": "Demo.P", "defaults": [
        {"index": index, "address": base.h(f"P.r{index}"), "kind": "method", "instance": True, **fn(base, f"fn.{index + 1}")}
        for index in (0, 1)]}
    document(base, "arm64e", protocols=[protocol], conformances=[conformance],
             sections=[base.section_object("__swift5_protos", 1), base.section_object("__swift5_proto", 1)])
    return base


def arm64e_cases(base: Base) -> None:
    emit("arm64e-document", base, "§8", "Pointer format 12.",
         values=base_values(base) + [("/sections", base.model["sections"]), ("/types", []), ("/protocols", base.model["protocols"]),
                                     ("/conformances", base.model["conformances"])])

    def entry(index: int, **result):
        def change(model):
            item = model["conformances"][0]["witnesses"][index]
            for key in ("function", "symbol", "declined"):
                item.pop(key, None)
            item.update(result)
        return change

    case("arm64e-zero-slot-ends-chain", base, "§3 rule 2", "Zeros in the last slot of a chain are empty, not the image base.",
         [base.zero_slot("table", 24)], entry(2))

    def cut(model):
        entry(0)(model)
        entry(2, declined="slotNotAFixup")(model)

    case("arm64e-zero-slot-cuts-chain", base, "§3 rules 2, 4", "Zeros over the first witness: empty, and the last is not reached.",
         [base.zero_slot("table", 8)], cut)
    case("arm64e-authenticated-rebase", base, "§3, M §4.1", "An authenticated rebase holds an offset in its low 32 bits.",
         [base.put("table", 8, u64(1 << 63 | base.next_bits("table", 8) | 0x1234 << 32 | 1 << 48 | base.va("fn.5") - BASE))],
         entry(0, function=base.h("fn.5")))
    case("arm64e-authenticated-bind", base, "§3 rule 4, M §4.1", "An authenticated bind gives the symbol.",
         [base.put("table", 8, u64(1 << 63 | 1 << 62 | base.next_bits("table", 8) | 0x1234 << 32 | base.ordinal("slot.symbol")))],
         entry(0, symbol="$s3Lib4makeyyF"))
    case("arm64e-bind-addend", base, "§3 rule 4, M §4.1", "A bind that is not authenticated, with an addend of -1.",
         [base.bind_slot("table", 8, base.ordinal("slot.symbol"), 0x7FFFF)], entry(0, declined="boundAddend"))
    case("arm64e-tagged", base, "§3 rule 4, M §4.1", "Tag bits of format 12.",
         [base.rebase_slot("table", 8, "fn.3", 1 << 43)], entry(0, declined="taggedPointer"))

    def lost(model):
        item = model["conformances"][0]
        item.pop("witnesses")
        item["declined"] = ["witnesses:witnessTableHeader"]

    case("arm64e-zero-header", base, "§6 check 1", "A table of one zero slot that no chain reaches.",
         [base.point("C", 8, "slot.zero")], lost)


# ================================================================== base 4: the item limit

CONFORMANCES = 15
REQUIREMENTS = 133_331


def limit_base() -> Base:
    """__TEXT only, so that `length` and two edits of its command give it any number of zeros."""
    parts = Parts()
    text = parts.section("__text", flags=PURE)
    protos = parts.section("__swift5_protos")
    proto = parts.section("__swift5_proto")
    entry_list = parts.section("__swift_as_entry")
    return_list = parts.section("__swift_as_ret")
    const = parts.section("__const", alignment=8)
    slots = parts.section("__slots", alignment=8)
    room = parts.section("__room", alignment=8)
    last = parts.section("__last", alignment=8)
    code(text, "fn.1")
    const.label("name.demo").text("Demo")
    const.label("name.Big").text("Big")
    const.label("name.S").text("S")
    const.align(4).label("module").u32(0).rel(None).rel("name.demo")
    const.label("S").u32(0x51).rel("module").rel("name.S").rel(None).rel(None).u32(0, 0)
    protos.label("rec.Big").rel("Big")
    protos.u32(0)
    for index in range(CONFORMANCES):
        const.label(f"C{index}").rel("Big").rel("S").rel(f"table{index}").u32(0)
        proto.rel(f"C{index}")
    const.raw(bytes(4 + 16 * 8 + 8))   # room after the last one for a count and witnesses
    for index in range(CONFORMANCES):
        slots.label(f"table{index}").rebase(f"C{index}")
    room.label("room").raw(bytes(0x400))
    entry_list.label("entries").u32(0)
    return_list.label("ret.e0").rel("fn.1").u32(0)
    last.label("Big").u32(0x30043).rel("module").rel("name.Big").u32(0, 0, 0)

    built = parts.image.build()
    base = Base("synthetic-limits", built, parts.flags)
    # The two sections of the lists start with one element, the return list with 4 bytes of spare.
    struct.pack_into("<Q", base.data, base.section_header("__TEXT", "__swift5_protos") + 40, 4)
    struct.pack_into("<Q", base.data, base.section_header("__TEXT", "__swift_as_ret") + 40, 4)
    # Move the fixups into __TEXT and leave __LINKEDIT empty, so that zeros can follow the protocol.
    command = next(position for position, number, _ in base.commands() if number == 0x80000034)
    offset, size = struct.unpack_from("<II", base.data, command + 8)
    home = base.va("room") - BASE
    if size > 0x400:
        raise ValueError("the fixups do not fit")
    base.data[home:home + size] = base.data[offset:offset + size]
    struct.pack_into("<I", base.data, command + 8, home)
    linkedit = base.segment_command("__LINKEDIT")
    struct.pack_into("<Q", base.data, linkedit + 32, 0)   # memory size
    struct.pack_into("<Q", base.data, linkedit + 48, 0)   # file size
    del base.data[PAGE:]
    return base


def limit_cases(base: Base) -> None:
    h, va = base.h, base.va
    conformances = [{"address": h(f"C{index}"), "type": "Demo.S", "protocol": "Demo.Big"} for index in range(CONFORMANCES)]
    protocols = [{"address": h("Big"), "name": "Demo.Big"}]
    document(base, protocols=protocols, conformances=conformances,
             asyncEntries=[{"index": 0, "address": h("entries")}],
             asyncReturns=[{"index": 0, "address": h("ret.e0"), **fn(base, "fn.1")}],
             sections=[base.section_object("__swift5_protos", 1), base.section_object("__swift5_proto", CONFORMANCES),
                       base.section_object("__swift_as_entry", 1), base.section_object("__swift_as_ret", 1)])
    emit("limits-base", base, "§8", "The unchanged image: 15 conformances to a protocol with no requirement yet.",
         values=base_values(base) + [("/sections", base.model["sections"]), ("/protocols", protocols),
                                     ("/conformances", conformances), ("/asyncEntries", base.model["asyncEntries"]),
                                     ("/asyncReturns", base.model["asyncReturns"])])

    segment = base.segment_command("__TEXT")

    def grown(length: int) -> list:
        return [[segment + 32, u64(length).hex()], [segment + 48, u64(length).hex()]]

    # -- listed entries: elements of §7

    # Items: 4 sections; records 1 + 15 + N + 2 (one return element and one partial record);
    # 1 protocol, 15 conformances, N entries, 1 return, 1 pointer format. 2N + 40 = 2000000.
    most = 999_980
    zeros = BASE + PAGE
    length = PAGE + 4 * most + 16
    listed = grown(length) + [base.section_field("__swift_as_entry", "address", zeros),
                              base.section_field("__swift_as_entry", "size", 4 * most),
                              base.section_field("__swift_as_ret", "size", 5)]
    counts = {"total": most + 1, "functions": 1, "imported": 0, "empty": most, "declined": 0}
    emit("items-listed-2000000", base, "§8, M §3.1",
         "2000000 items: 4 sections; records 1, 15, 999980 and 2; 1 protocol, 15 conformances, 999980 and 1 elements, 1 format.",
         edits=listed, length=length,
         values=[("/entries", counts), ("/declinedParts", {}), ("/asyncEntries/0", {"index": 0, "address": hexa(zeros)}),
                 (f"/asyncEntries/{most - 1}", {"index": most - 1, "address": hexa(zeros + 4 * (most - 1))}),
                 (f"/asyncEntries/{most}", None),
                 ("/sections/2", {"name": "__swift_as_entry", "address": hexa(zeros), "bytes": 4 * most, "records": most,
                                  "read": most}),
                 ("/sections/3", {"name": "__swift_as_ret", "address": h("ret.e0"), "bytes": 5, "records": 2, "read": 1,
                                  "declined": {"partialRecord": 1}})])
    emit("items-listed-2000001", base, "§8, M §3.1", "One record more: a partial one after the entries.",
         edits=listed + [base.section_field("__swift_as_entry", "size", 4 * most + 1)], length=length, refusal="documentLimit")

    # -- slots that are not listed

    # With the two lists renamed: 2 sections, records 1 + 15, 1 protocol, 15 conformances, 1 format,
    # and 15 tables of REQUIREMENTS slots each: 35 + 15 * 133331 = 2000000.
    hidden = [base.rename_section("__swift_as_entry", "__other0"), base.rename_section("__swift_as_ret", "__other1")]
    length = 0x110000
    if va("Big", 24 + 8 * REQUIREMENTS) > BASE + length or va("table14", 8 * REQUIREMENTS + 8) > BASE + length \
            or va("Big", 24 + 8 * 142_855) > BASE + 0x120000:
        raise ValueError("the limit image is too short")
    big = grown(length) + hidden + [base.word("Big", 16, REQUIREMENTS)]
    plain_sections = base.model["sections"][:2]
    nothing = {"total": 0, "functions": 0, "imported": 0, "empty": 0, "declined": 0}
    emit("items-unlisted-slots-2000000", base, "§8",
         "35 other items and 15 tables of 133331 slots of base protocols, none listed: 2000000.", edits=big, length=length,
         values=[("/entries", nothing), ("/declinedParts", {}), ("/sections", plain_sections), ("/protocols", protocols),
                 ("/conformances", conformances), ("/asyncEntries", []), ("/asyncReturns", [])])
    one_more = [base.section_field("__swift5_protos", "size", 8)]
    emit("items-unlisted-slots-2000001", base, "§8", "One record more, a null protocol record: M's document stays far under "
         "its own limit, this one does not.", edits=big + one_more, length=length, refusal="documentLimit")

    # -- a listed slot is one item, not two

    last = REQUIREMENTS - 1
    listed_slot = big + [base.word("Big", 24 + 8 * last, 0x11)]
    witnessed = [{**item, "witnesses": [{"index": last, "address": h(f"table{index}", 8 * REQUIREMENTS), "kind": "method",
                                         "instance": True}]} for index, item in enumerate(conformances)]
    emit("items-listed-slots-counted-once", base, "§8", "The last requirement is a method, so its 15 slots are listed; each "
         "is still one item: 2000000.", edits=listed_slot, length=length,
         values=[("/entries", {"total": 15, "functions": 0, "imported": 0, "empty": 15, "declined": 0}),
                 ("/conformances/0", witnessed[0]), ("/conformances/14", witnessed[14]), ("/protocols", protocols)])
    emit("items-listed-slots-2000001", base, "§8", "The same with one record more.", edits=listed_slot + one_more,
         length=length, refusal="documentLimit")

    # a table that fails its checks adds no items
    more = 142_855
    length2 = 0x120000
    broken = (grown(length2) + hidden + [base.word("Big", 16, more), base.rebase_slot("table0", 0, "C1")])
    # 35 + one element of a declined list + 14 * 142855 = 2000006: too many; with 142854 it is 1999992.
    failed = [{**conformances[0], "declined": ["witnesses:witnessTableHeader"]}] + conformances[1:]
    emit("items-failed-table-not-counted", base, "§8", "One table fails check 1: its 142854 slots are no items. "
         "36 + 14 * 142854 = 1999992, and with them it would be 2142846.",
         edits=broken + [base.word("Big", 16, more - 1)], length=length2,
         values=[("/entries", nothing), ("/declinedParts", {"witnesses:witnessTableHeader": 1}),
                 ("/conformances", failed)])
    emit("items-failed-table-still-too-many", base, "§8", "36 + 14 * 142855 = 2000006.", edits=broken, length=length2,
         refusal="documentLimit")

    # -- stored resilient witnesses count, listed or not

    fewer = REQUIREMENTS - 1     # 35 + 15 * 133330 = 1999985, and 15 stored witnesses make 2000000
    length = 0x110000
    owner = f"C{CONFORMANCES - 1}"
    row = [base.word("Big", 16, fewer), base.word(owner, 12, 0x10000), base.word(owner, 16, 15)]
    row += [base.point(owner, 20 + 8 * index, "Big", 24) for index in range(16)]
    stored = grown(length) + hidden + row
    emit("items-unlisted-witnesses-2000000", base, "§8", "15 stored resilient witnesses of a base protocol: none listed, all "
         "counted: 1999985 + 15.", edits=stored, length=length,
         values=[("/entries", nothing), ("/declinedParts", {}), ("/conformances", conformances)])
    emit("items-unlisted-witnesses-2000001", base, "§8", "One stored witness more.",
         edits=stored + [base.word(owner, 16, 16)], length=length, refusal="documentLimit")


# ------------------------------------------------------------------ writing


def main() -> None:
    types = types_base()
    types_cases(types)
    witnesses = witness_base()
    witness_cases(witnesses)
    arm = arm64e_base()
    arm64e_cases(arm)
    limit_cases(limit_base())
    names = [entry["name"] for entry in CASES]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"case names used twice: {repeated}")
    (HERE / "images").mkdir(exist_ok=True)
    for name, base in BASES.items():
        if len(base.data) > 48 * 1024:
            raise ValueError(f"{name}: {len(base.data)} bytes")
        (HERE / "images" / f"{name}.macho").write_bytes(bytes(base.data))
    lines = ",\n".join(json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True) for entry in CASES)
    (HERE / "cases.json").write_text(
        '{"cases":[\n' + lines + '\n],"kind":"airs.swift-function-map-cases","schemaVersion":1}\n', encoding="ascii")
    print(f"{len(CASES)} cases, {len(BASES)} images")


if __name__ == "__main__":
    main()
