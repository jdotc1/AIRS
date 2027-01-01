#!/usr/bin/env python3
"""Write cases.json and the hand-made images of the reader of calls through dispatch slots. Needs no tool.

Two images of the same words, one arm64 and one arm64e, are assembled word by word. What
docs/swift/SWIFT_SLOT_CALLS_CONTRACT.md says about their branches is written beside the branch.
Each case writes other words into a function, or changes a table, a descriptor or the export
trie, and states the rows that differ. From these statements a document follows by ordering and
counting alone. No reader is run.

    python3 cases.py              # images/synthetic-*.macho and cases.json
    python3 cases.py --digests    # digests.json, from the reference reader
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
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

PURE = 0x80000400
PLAIN, SIGNED = "synthetic-calls", "synthetic-calls-arm64e"
CACHE, BOXWV, ROOT_OBJECT, INT = "__objc_empty_cache", "_$sBoWV", "_OBJC_CLASS_$__TtCs12_SwiftObject", "_$sSiN"
BASE_NOMINAL, IMPL, MASK_SYMBOL, RETAIN = "_$s3Lib4BaseCMn", "_$s3Lib4implyyF", "_swift_isaMask", "_swift_retain"
STUBS = {
    "alloc": "_swift_allocObject", "objtype": "_swift_getObjectType", "assoc": "_swift_getAssociatedTypeWitness",
    "witness": "_swift_getWitnessTable", "conform": "_swift_getAssociatedConformanceWitness",
    "classMa": "_$s3Lib4BaseCMa", "structMa": "_$s3Lib5ThingVMa", "retain": RETAIN,
}


# ------------------------------------------------------------------ instruction words
# A word is a number, or a function of (address, labels).

RET, NOP, RETAA, RETAB = 0xD65F03C0, 0xD503201F, 0xD65F0BFF, 0xD65F0FFF
SP, XZR = 31, 31


def ldr(t, n, offset=0):
    return 0xF9400000 | offset // 8 << 10 | n << 5 | t


def str_(t, n, offset=0):
    return 0xF9000000 | offset // 8 << 10 | n << 5 | t


def ldur(t, n, offset):
    return 0xF8400000 | (offset & 0x1FF) << 12 | n << 5 | t


def ldr_pre(t, n, offset):
    return 0xF8400C00 | (offset & 0x1FF) << 12 | n << 5 | t


def ldr_post(t, n, offset):
    return 0xF8400400 | (offset & 0x1FF) << 12 | n << 5 | t


def ldp(t1, t2, n, offset=0):
    return 0xA9400000 | (offset // 8 & 0x7F) << 15 | t2 << 10 | n << 5 | t1


def ldr_w(t, n, offset=0):
    return 0xB9400000 | offset // 4 << 10 | n << 5 | t


def ldp_w(t1, t2, n):
    return 0x29400000 | t2 << 10 | n << 5 | t1


def ldrsw(t, n, offset=0):
    return 0xB9800000 | offset // 4 << 10 | n << 5 | t


def ldr_register(t, n, m):
    return 0xF8606800 | m << 16 | n << 5 | t


def sxtw(d, n):
    return 0x93407C00 | n << 5 | d


def add(d, n, m):
    return 0x8B000000 | m << 16 | n << 5 | d


def add_sxtw(d, n, m):
    return 0x8B20C000 | m << 16 | n << 5 | d


def and_(d, n, m):
    return 0x8A000000 | m << 16 | n << 5 | d


def addi(d, n, immediate):
    return 0x91000000 | immediate << 10 | n << 5 | d


def subi(d, n, immediate):
    return 0xD1000000 | immediate << 10 | n << 5 | d


def mov(d, m):
    return 0xAA0003E0 | m << 16 | d


def movz(d, k=0):
    return 0xD2800000 | k << 5 | d


def movk48(d, k):
    return 0xF2E00000 | k << 5 | d


# §2: PACIA, PACIB, PACDA, PACDB, AUTIA, AUTIB, AUTDA, AUTDB, their Z forms, XPACI and XPACD.
def signing(index, d, n=None):
    base = 0xDAC10000 + 0x400 * index
    return base + 0x23E0 | d if n is None else base | n << 5 | d


def autda(d, n):
    return signing(6, d, n)


def autdza(d):
    return signing(6, d)


def pacdza(d):
    return signing(2, d)


def xpacd(d):
    return 0xDAC147E0 | d


def blr(n):
    return 0xD63F0000 | n << 5


def br(n):
    return 0xD61F0000 | n << 5


def blraa(n, m):
    return 0xD73F0800 | n << 5 | m


def blrab(n, m):
    return 0xD73F0C00 | n << 5 | m


def braa(n, m):
    return 0xD71F0800 | n << 5 | m


def brab(n, m):
    return 0xD71F0C00 | n << 5 | m


def blraaz(n):
    return 0xD63F081F | n << 5


def blrabz(n):
    return 0xD63F0C1F | n << 5


def braaz(n):
    return 0xD61F081F | n << 5


def brabz(n):
    return 0xD61F0C1F | n << 5


def relative(base, target, pc):
    return base | (target - pc) // 4 & 0x3FFFFFF


def conditional(base, t, target, pc):
    return base | ((target - pc) // 4 & 0x7FFFF) << 5 | t


def bl(target, plus=0):
    return lambda pc, at: relative(0x94000000, at[target] + plus, pc)


def b(target, plus=0):
    return lambda pc, at: relative(0x14000000, at[target] + plus, pc)


def cbz(t, target, plus=0):
    return lambda pc, at: conditional(0xB4000000, t, at[target] + plus, pc)


def cbnz(t, target, plus=0):
    return lambda pc, at: conditional(0xB5000000, t, at[target] + plus, pc)


def cbnz_w(t, target):
    return lambda pc, at: conditional(0x35000000, t, at[target], pc)


def adr(d, target, plus=0):
    def word(pc, at):
        delta = at[target] + plus - pc
        return 0x10000000 | (delta & 3) << 29 | (delta >> 2 & 0x7FFFF) << 5 | d
    return word


def adrp(d, target):
    def word(pc, at):
        delta = (at[target] >> 12) - (pc >> 12)
        return 0x90000000 | (delta & 3) << 29 | (delta >> 2 & 0x7FFFF) << 5 | d
    return word


def lo(d, n, target, plus=0):
    return lambda pc, at: addi(d, n, (at[target] & 0xFFF) + plus)


def ldr_lo(t, n, target, plus=0):
    return lambda pc, at: ldr(t, n, (at[target] & 0xFFF) + plus)


def ldr_w_lo(t, n, target):
    return lambda pc, at: ldr_w(t, n, at[target] & 0xFFF)


def ldr_literal(t, target):
    return lambda pc, at: conditional(0x58000000, t, at[target], pc)


# ------------------------------------------------------------------ the rows that are stated beside the words


class Site:
    """A branch word and what the contract says of it."""

    def __init__(self, word, form, row):
        self.word, self.form, self.row = word, form, row


class At:
    """A word with a name of its own: a target inside its function, or a load that a row lists."""

    def __init__(self, name, item):
        self.name, self.item = name, item


def site(word, form, row):
    return Site(word, form, row)


def unknown(reason, loads=(), **keys):
    return {"state": "unknown", "reason": reason, "loads": list(loads), **keys}


def other_entry():
    return {"state": "unknown", "reason": "otherEntry"}


def imported(symbol, **keys):
    return {"state": "notSlot", "reason": "importPointer", "symbol": symbol[1:], **keys}


def constant(target, **keys):
    return {"state": "notSlot", "reason": "constantTarget", "target": target, **keys}


def proven(table, basis, offset, targets, loads=(), base=None, exact=None, symbol=None, why=None, **keys):
    """`base` is the label of a descriptor, `symbol` the accessor of a type of another image; `why` is openReason."""
    row = {"state": "proven", "table": table, "basis": basis, "offset": offset, "targets": list(targets),
           "loads": list(loads), "closed": why is None, **keys}
    if why:
        row["openReason"] = why
    if base:
        row.update(base=base, exact=exact)
    elif symbol:
        row.update(baseSymbol=symbol[1:], exact=exact)
    else:
        row["baseReason"] = "notStated"
    return row


def walk(items):
    """(name or None, word, site or None) of each word."""
    for item in items:
        name = None
        if isinstance(item, At):
            name, item = item.name, item.item
        found = None
        if isinstance(item, Site):
            found, item = item, item.word
        yield name, item, found


# ------------------------------------------------------------------ the functions

# The words that a case can write over, and how many words there are room for.
SIZES = {"probe": 72, "handled": 4, "jumper": 16, "recv": 24, "trecv": 12, "irecv": 8, "arecv": 8,
         "lrecv": 8, "orecv": 8, "grecv": 12, "mrecv": 8, "srecv": 8}
TARGETS = ["fn.destroy", "fn.r0", "fn.c0", "fn.co", "fn.l1", "fn.imp", "fn.s2", "fn.gh", "fn.w0", "fn.wa",
           *[f"fn.x{i}" for i in range(8)], "acc.Root", "acc.Box", "acc.Leaf"]


def isa_call(offset, table_row, register=20):
    """`ldr x8,[x20]; ldr x9,[x8,#offset]; blr x9`: the isa of self and a slot of it."""
    return [At("isa", ldr(8, register)), At("slot", ldr(9, 8, offset)), site(blr(9), "blr", table_row)]


def receiver_row(base, offset, targets, why=None):
    return proven("class", "receiver", offset, targets, [("isa", "isa", 0), ("slot", "slot", offset)],
                  base=base, exact=False, why=why, self=True)


ROOT_R0 = receiver_row("Root", 80, ["fn.r0", "fn.c0"])
NOT_PROVEN = unknown("receiverNotProven", [("isa", "load", 0), ("slot", "slot", 80)])

BODIES = {
    "probe": [],
    "handled": [site(blr(0), "blr", other_entry())],
    "jumper": [],
    "recv": isa_call(80, ROOT_R0),
    "trecv": [At("slot", ldr(8, 20, 80)),
              site(blr(8), "blr", proven("class", "receiverType", 80, ["fn.r0", "fn.c0"], [("slot", "slot", 80)],
                                         base="Root", exact=False, self=True))],
    # Condition 1: the kind of the element of this function is `init`.
    "irecv": isa_call(80, NOT_PROVEN),
    "arecv": isa_call(80, ROOT_R0),
    "lrecv": isa_call(88, receiver_row("Leaf", 88, ["fn.l1"])),
    "orecv": isa_call(80, receiver_row("Open", 80, ["orecv"], why="exportedClass")),
    "grecv": isa_call(88, receiver_row("Gen", 88, ["grecv"], why="runtimeTable")),
    "mrecv": isa_call(80, receiver_row("Imp", 80, [IMPL[1:]], why="outsideImage")),
    "srecv": isa_call(80, receiver_row("Stray", 80, ["srecv", "fn.gh"])),
    "sh.move": [mov(8, 0), RET],
    "sh.site": [At("slot", ldr(9, 0)), site(blr(9), "blr", unknown("untypedTable", [("slot", "slot", 0)])), RET],
}
ORDER = ["fn.destroy", "probe", "handled", "jumper", "recv", "trecv", "irecv", "arecv", "lrecv", "orecv", "grecv",
         "mrecv", "srecv", "sh.move", "sh.site", *TARGETS[1:]]


def size_of(name):
    return SIZES.get(name) or len(BODIES.get(name, [RET]))


def padded(name, items):
    words = list(items)
    assert len(words) < size_of(name) or name not in SIZES or getattr(items, "full", False), (name, len(words))
    return words + [RET] * (size_of(name) - len(words))


def encoded(name, items, start, at):
    """The words of one function at `start`."""
    words = padded(name, items)
    local = dict(at)
    for index, (label, _, _) in enumerate(walk(words)):
        if label:
            local[label] = start + 4 * index
    return b"".join(struct.pack("<I", word if isinstance(word, int) else word(start + 4 * index, local) if at else 0)
                    for index, (_, word, _) in enumerate(walk(words)))


# ------------------------------------------------------------------ the images


class Image(B.Image):
    """With the commands for the function starts, the data in code and the export trie."""

    def _commands_size(self, used):
        return super()._commands_size(used) + 16 + 16 + 48

    def _header(self, used, extent, placed, commands_size, fixups_size):
        header = bytearray(super()._header(used, extent, placed, commands_size - 80, fixups_size))
        count, size = struct.unpack_from("<II", header, 16)
        struct.pack_into("<II", header, 16, count + 3, size + 80)
        header += struct.pack("<IIII", 0x26, 16, 0, 0) + struct.pack("<IIII", 0x29, 16, 0, 0)
        return bytes(header + struct.pack("<II40x", 0x80000033, 48))


def uleb(value):
    out = bytearray()
    while True:
        out.append(value & 0x7F | (0x80 if value > 0x7F else 0))
        value >>= 7
        if not value:
            return bytes(out)


def layout(at, signed):
    image = Image(subtype=2, pointer_format=12) if signed else Image()
    section = image.section
    const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
    typeref, text = section("__TEXT", "__swift5_typeref", 2), section("__TEXT", "__text", 4)
    stubs, unwind = section("__TEXT", "__stubs", 4), section("__TEXT", "__unwind_info", 4)
    excepts = section("__TEXT", "__gcc_except_tab", 4)
    types, protos = section("__TEXT", "__swift5_types", 4), section("__TEXT", "__swift5_protos", 4)
    proto = section("__TEXT", "__swift5_proto", 4)
    got, meta = section("__DATA_CONST", "__got", 8), section("__DATA_CONST", "__const", 8)
    data = section("__DATA", "__data", 8)

    # A word in front of the first function start: it is in no function.
    text.label("preamble").u32(blr(0))
    for name in ORDER:
        text.label(name)
        start = at.get(name, 0)
        text.raw(encoded(name, BODIES.get(name, [RET]), start, at))
    text.label("text.end")

    for name, symbol in STUBS.items():
        stubs.label(f"stub.{name}")
        if at:
            here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
            stubs.u32(adrp(16, "s")(here, {"s": slot}), ldr(16, 16, slot & 0xFFF), br(16))
        else:
            stubs.u32(0, 0, 0)
    for name, symbol in (*STUBS.items(), ("mask", MASK_SYMBOL), ("base", BASE_NOMINAL), ("impl", IMPL), ("int", INT),
                         ("cache", CACHE), ("boxwv", BOXWV), ("rootobject", ROOT_OBJECT)):
        got.label(f"slot.{name}").bind(symbol)

    # One function has a handler table. The index: header, two entries, one pair of the handler index.
    unwind.label("unwind").u32(1, 28, 0, 28, 0, 28, 2)
    unwind.u32(0, 0, 52, 0x100000, 0, 60)
    unwind.label("unwind.handled").u32(at["handled"] - B.BASE if at else 0, 0)
    excepts.label("excepts").u32(0)

    strings.label("name.demo").text("Demo")
    const.label("module").u32(0).rel(None).rel("name.demo")
    data.label("rodata").u64(0, 0)
    data.label("rec.ra").rel("arecv").u32(32)
    data.label("rec.wa").rel("fn.wa").u32(32)
    data.label("rec.recv").rel("recv").u32(32)
    data.label("plain.word").u64(0)
    data.label("spare").rebase("module")

    def context(label, flags):
        strings.label(f"name.{label}").text(label)
        const.align(4).label(label).u32(flags).rel("module").rel(f"name.{label}")

    def klass(label, *, sizes, methods=(), superclass=None, override=None, accessor=None, generic=False):
        flags = 0x50 | (0x80 if generic else 0) | (0x80000000 if methods else 0) | (0x40000000 if override else 0)
        if superclass:
            typeref.label(f"super.{label}").mangled(*superclass)
        context(label, flags)
        const.label(f"{label}.accessor").rel(accessor).rel(None).rel(f"super.{label}" if superclass else None)
        const.u32(sizes[0], sizes[1], sizes[2], 0, 0)
        if generic:
            const.u32(0, 0).u16(1, 0, 1, 0).u8(0x80).align(4)
        if methods:
            const.u32(11 if generic else 10, len(methods))
            for index, (word, target) in enumerate(methods):
                const.label(f"{label}.m{index}").u32(word).rel(target)
        if override:
            owner, method, target = override
            const.u32(1).label(f"{label}.o0").rel(owner).rel(method).rel(target)
        types.label(f"rec.{label}").rel(label)

    METHOD, TYPE_METHOD, INIT, ASYNC, COROUTINE = 0x10, 0x00, 0x01, 0x50, 0x54
    klass("Root", sizes=(3, 16, 6), accessor="acc.Root",
          methods=[(METHOD, "fn.r0"), (METHOD, "recv"), (TYPE_METHOD, "trecv"), (INIT, "irecv"), (ASYNC, "rec.ra"),
                   (COROUTINE, "fn.co")])
    klass("Child", sizes=(3, 16, 0), superclass=[(1, "Root")], override=("Root", "Root.m0", "fn.c0"))
    klass("Leaf", sizes=(3, 12, 2), accessor="acc.Leaf", methods=[(METHOD, "lrecv"), (METHOD, "fn.l1")])
    klass("Open", sizes=(3, 11, 1), methods=[(METHOD, "orecv")])
    klass("Gen", sizes=(3, 12, 2), methods=[(METHOD, "grecv")], generic=True)
    klass("Imp", sizes=(3, 12, 2), methods=[(METHOD, "fn.imp"), (METHOD, "mrecv")])
    klass("Stray", sizes=(3, 11, 1), methods=[(METHOD, "srecv")])
    klass("Ghost", sizes=(3, 11, 0), superclass=[(1, "Stray")], override=("Stray", "Stray.m0", "fn.gh"))
    klass("Lone", sizes=(3, 11, 1), methods=[(METHOD, "fn.s2")], superclass=["So8NSObjectC"])

    context("Point", 0x51)
    const.rel(None).rel(None).u32(0, 0)
    types.label("rec.Point").rel("Point")
    context("Box", 0x51 | 0x80)
    const.label("Box.accessor").rel("acc.Box").rel(None).u32(0, 0)
    const.rel("rodata").rel("pattern.Box").u16(1, 0, 1, 0).u8(0x80).align(4)
    types.label("rec.Box").rel("Box")
    const.align(4).label("pattern.Box").u32(0, 0, 0).rel("vwt.box")

    context("Two", 0x10043)
    const.u32(0, 2).rel(None)
    for index, flags in enumerate((0x11, 0x31)):
        const.label(f"Two.r{index}").u32(flags).rel(None)
    protos.label("rec.Two").rel("Two")
    const.align(4).label("full").rel("Two").rel("Point").rel("table.full").u32(0)
    proto.label("rec.full").rel("full")
    meta.label("table.full").rebase("full").rebase("fn.w0").rebase("rec.wa")

    def record(label, superclass, size, extra):
        meta.u64(0)
        meta.rebase("fn.destroy").bind(BOXWV)
        meta.label(f"{label}.a").bind(ROOT_OBJECT)
        if isinstance(superclass, tuple):
            meta.rebase(*superclass)
        else:
            meta.bind(superclass)
        meta.bind(CACHE).u64(0).rebase("rodata", 2).u64(2).u64(0x700000010)
        meta.u32(24 + 8 * size, 24)
        meta.rebase(label).u64(0)
        for word in extra:
            if isinstance(word, int):
                meta.u64(word)
            elif word.startswith("slot:"):
                meta.bind(word[5:])
            else:
                meta.rebase(word)

    record("Root", ROOT_OBJECT, 16, ["fn.r0", "recv", "trecv", "irecv", "rec.ra", "fn.co"])
    record("Child", ("Root.a",), 16, ["fn.c0", "recv", "trecv", "irecv", "rec.ra", "fn.co"])
    record("Leaf", ROOT_OBJECT, 12, ["lrecv", "fn.l1"])
    record("Open", ROOT_OBJECT, 11, ["orecv"])
    record("Gen", ROOT_OBJECT, 12, ["slot:" + INT, "grecv"])
    record("Imp", ROOT_OBJECT, 12, ["slot:" + IMPL, "mrecv"])
    record("Stray", ROOT_OBJECT, 11, ["srecv"])
    record("Ghost", ("Stray.a",), 11, ["fn.gh"])
    record("Lone", ROOT_OBJECT, 11, ["fn.s2"])

    for label, table in (("Point", "vwt.point"), ("Box", "vwt.box")):
        meta.label(f"{label}.vwt").rebase(table)
        meta.label(f"{label}.a").u64(0x200).rebase(label)
    for table in ("vwt.point", "vwt.box"):
        meta.label(table)
        for index in range(8):
            meta.rebase(f"fn.x{index}")
        meta.u64(8, 8).u32(7, 0)
    return image


class Assembled:
    """One image, the addresses of its labels, and edits of it."""

    order, bodies, outside = ORDER, BODIES, 1

    def __init__(self, signed):
        first = layout({}, signed).build()
        built = layout(first.addresses, signed).build()
        assert built.addresses == first.addresses
        self.at, data = built.addresses, bytearray(built.data)
        self.imports = sorted({*STUBS.values(), MASK_SYMBOL, BASE_NOMINAL, IMPL, INT, CACHE, BOXWV, ROOT_OBJECT})
        self.data = data
        struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, PURE)
        header = self.section_header("__TEXT", "__stubs")
        struct.pack_into("<I", data, header + 64, 8)
        struct.pack_into("<I", data, header + 72, 12)

        starts, previous = bytearray(), B.BASE
        for name in ORDER:
            starts += uleb(self.at[name] - previous)
            previous = self.at[name]
        starts += b"\0"
        starts += bytes(-len(starts) % 8)
        # One data-in-code entry of no length, for a case to fill in; room for an export trie.
        entry = struct.pack("<IHH", 0, 0, 1)
        self.trie_at = len(data) + len(starts) + len(entry)
        exports = trie([("_$s4Demo4OpenCMn", export(self.offset("Open")))])
        for number, blob in ((0x26, bytes(starts)), (0x29, entry), (0x80000033, exports)):
            if number == 0x29:
                self.data_entry = len(data)
            struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
            data += blob
        data += bytes(TRIE_ROOM - len(exports))
        linkedit = self.segment("__LINKEDIT")
        struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    def commands(self):
        position = 32
        for _ in range(struct.unpack_from("<I", self.data, 16)[0]):
            number, size = struct.unpack_from("<II", self.data, position)
            yield position, number
            position += size

    def command(self, number):
        return next(at for at, found in self.commands() if found == number)

    def segment(self, name):
        return next(at for at, number in self.commands()
                    if number == 0x19 and self.data[at + 8:at + 24].rstrip(b"\0") == name.encode())

    def section_header(self, segment, name):
        start = self.segment(segment)
        for index in range(struct.unpack_from("<I", self.data, start + 64)[0]):
            header = start + 72 + 80 * index
            if self.data[header:header + 16].rstrip(b"\0") == name.encode():
                return header
        raise KeyError((segment, name))

    def va(self, place) -> int:
        if isinstance(place, int):
            return place
        if isinstance(place, tuple):
            return self.at[place[0]] + place[1]
        return self.at[place]

    def offset(self, place) -> int:
        return self.va(place) - B.BASE

    # Edits, as (file offset, hexadecimal bytes).

    def raw(self, position, data: bytes) -> list:
        return [position, data.hex()]

    def write(self, place, data: bytes) -> list:
        return self.raw(self.offset(place), data)

    def u32(self, place, value: int) -> list:
        return self.write(place, struct.pack("<I", value & 0xFFFFFFFF))

    def rel(self, place, target) -> list:
        return self.u32(place, self.va(target) - self.va(place))

    def old(self, place) -> int:
        return struct.unpack_from("<Q", self.data, self.offset(place))[0]

    def rebase(self, place, target) -> list:
        return self.write(place, struct.pack("<Q", self.old(place) & 0xFFF << 51 | self.offset(target)))

    def signed_rebase(self, place, target, diversity: int, address: int = 1) -> list:
        """An authenticated rebase of the arm64e chains, key IA; the chain goes on."""
        value = 1 << 63 | self.old(place) & 0x7FF << 51 | address << 48 | diversity << 32 | self.offset(target)
        return self.write(place, struct.pack("<Q", value))

    def number(self, place, value: int) -> list:
        """A slot that the loader does not write: a number in a word that the chain skips."""
        position = self.command(0x80000034)
        fixups = struct.unpack_from("<I", self.data, position + 8)[0]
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
                        assert front is not None
                        old = struct.unpack_from("<Q", self.data, front)[0]
                        step = (old >> 51 & 0xFFF) * 4
                        linked = old & ~(0xFFF << 51) | ((step + after) // 4 if after else 0) << 51
                        return [self.write(place, struct.pack("<Q", value)), [front, struct.pack("<Q", linked).hex()]]
                    following = (struct.unpack_from("<Q", self.data, here)[0] >> 51 & 0xFFF) * 4
                    if not following:
                        break
                    front, here = here, here + following
        raise KeyError(f"not a slot of a chain: {place}")

    def code(self, name, items) -> list:
        return self.write(name, encoded(name, items, self.at[name], self.at))

    def trie(self, blob: bytes, size=None) -> list:
        assert len(blob) <= TRIE_ROOM
        command = self.command(0x80000033)
        return [self.raw(self.trie_at, blob), self.raw(command + 12, struct.pack("<I", len(blob) if size is None else size))]


# ------------------------------------------------------------------ the export trie

TRIE_ROOM = 160


def export(offset, flags=0, resolver=None):
    return uleb(flags) + uleb(offset) + (b"" if resolver is None else uleb(resolver))


def trie(names):
    """A root with one child for each name; a child has an export and no children."""
    nodes = [uleb(len(found)) + found + b"\0" for _, found in names]
    labels = [name.encode() + b"\0" for name, _ in names]
    offset = 2 + sum(len(label) + 2 for label in labels)  # children offsets of two ULEB bytes
    root = bytearray(b"\0" + bytes([len(names)]))
    for label, node in zip(labels, nodes):
        root += label + bytes([offset & 0x7F | 0x80, offset >> 7])
        offset += len(node)
    return bytes(root) + b"".join(nodes)


# ------------------------------------------------------------------ a document


def row_of(a, name, index, form, stated, words):
    """The row of the branch at `index` of the function `name`, from what is stated beside it."""
    start = a.at[name]
    loads = {label: start + 4 * i for i, (label, _, _) in enumerate(walk(words)) if label}
    row = {"address": hex(start + 4 * index), "function": hex(start), "form": form}

    known = {**a.at, **loads}

    def target(value):
        return hex(known[value]) if value in known else value

    for key, value in stated.items():
        if key == "loads":
            if value:
                # A load of another function is named by that function.
                # A fourth part names the other addresses of a joined load (`also`, contract §3).
                row[key] = [{"address": hex(loads[label] if label in loads else a.at[label]), "kind": kind,
                             "offset": offset, **({"also": [hex(loads[x]) for x in also[0]]} if also else {})}
                            for label, kind, offset, *also in value]
        elif key == "targets":
            found = sorted(known[v] for v in value if v in known)
            row[key] = [hex(v) for v in found] + sorted(v for v in value if v not in known)
        elif key in ("base", "target", "jumpTable"):
            row[key] = target(value)
        elif key == "likely":  # §8.1: of its keys only `target` names a place
            row[key] = {k: target(v) if k == "target" else v for k, v in value.items()}
        elif key == "refusal":
            row[key] = {k: hex(known[v] if v in known else a.va(v)) if k == "at" else v for k, v in value.items()}
        elif value is not False or key in ("exact", "closed"):
            row[key] = value
    return row


def rows_of(a, name, items):
    words = padded(name, items)
    return {a.at[name] + 4 * i: row_of(a, name, i, found.form, found.row, words)
            for i, (_, _, found) in enumerate(walk(words)) if found}


def base_rows(a):
    rows = {}
    for name in a.order:
        rows.update(rows_of(a, name, a.bodies.get(name, [RET])))
    return rows


def document(rows, outside=1):
    calls = [rows[address] for address in sorted(rows)]
    counts = {"sites": len(calls), "outsideFunctions": outside, "state": {}, "reason": {}, "table": {},
              "closed": 0, "open": 0, "function": {}, "functionClosed": 0, "functionOpen": 0,
              "functionComplete": 0}
    for call in calls:
        for key in ("state", "reason", "table"):
            # counts.table is of the proven rows only.
            if key in call and (key != "table" or call["state"] == "proven"):
                counts[key][call[key]] = counts[key].get(call[key], 0) + 1
        if call["state"] == "function":
            # §8: a context row counts apart.
            kind = "swiftContext" if "contextBy" in call else call["call"]
            counts["function"][kind] = counts["function"].get(kind, 0) + 1
            if "closed" in call:
                counts["functionClosed" if call["closed"] else "functionOpen"] += 1
            elif "complete" in call:
                counts["functionComplete"] += 1
        elif "closed" in call and call["state"] == "proven":
            counts["closed" if call["closed"] else "open"] += 1
    likely = sum("likely" in call for call in calls)
    if likely:
        counts["likely"] = likely
    ways = sum("ways" in call for call in calls)
    if ways:
        counts["ways"] = ways
    signed: dict = {}
    for call in calls:
        if "signed" in call:
            forms = signed.setdefault(call["signed"]["key"], {})
            forms[call["form"]] = forms.get(call["form"], 0) + 1
    if signed:
        counts["signed"] = signed
    return {"kind": "airs.swift-slot-calls", "schemaVersion": 1, "model": "swift-slot-calls-v26",
            "flowModel": "swift-slot-flow-v14", "slotModel": "swift-dispatch-slots-v4",
            "metadataModel": "swift-runtime-metadata-v2", "functionModel": "swift-function-map-v1",
            "counts": counts, "calls": calls}


IMAGES = {PLAIN: Assembled(False), SIGNED: Assembled(True)}
CASES: list[dict] = []


# §5.3: what the value witness rows of the cases say beside their rows: {case: {address: keys}}.
CV_NOT_PASSED, CV_NOT_PROVEN = {"conventionReason": "typeNotPassed"}, {"conventionReason": "typeNotProven"}
CV_NO_SLOT = {"conventionReason": "slotNotAFunction"}
# The own metadata of a value witness, which `destroy` takes in x1 as it got it.
CV_OWN = {"convention": {"role": "destroy", "origin": "ownMetadata", "register": 1, "kept": [],
                      "metadataFrom": {"root": "argument", "register": 1, "loads": []}}}
CONVENTIONS = {
    'value-witness-of-another-image': {0x1000009c8: CV_NOT_PASSED},
    'value-witness-of-a-struct': {0x1000009cc: CV_NOT_PASSED},
    'value-witness-of-a-generic-struct': {0x1000009c8: CV_NOT_PASSED},
    'metadata-of-no-type-object-type': {0x1000009c8: CV_NOT_PASSED},
    'metadata-of-no-type-associated-type-witness': {0x1000009c8: CV_NOT_PASSED},
    'value-witness-of-a-generic-struct-without-proven-table': {0x1000009c8: CV_NOT_PASSED},
    'pointer-auth': {0x1000009d0: CV_NOT_PROVEN},
    'metadata-of-a-proven-class': {0x1000009d4: CV_NOT_PROVEN},
    'value-witness-of-a-new-object': {0x1000009d0: CV_NOT_PROVEN},
    'value-witness-of-a-receiver-type': {0x100000b94: CV_NOT_PROVEN},
}


# §5.3 in the witness functions of `synthetic-values`: a site passes the own metadata of its function on in the
# register of its role, or it does not.
OWN_METADATA_PASSED = (0x10000081c, 0x1000008a8, 0x1000008bc, 0x1000008e4, 0x1000008f8)
OWN_METADATA_HELD_BACK = (0x100000808, 0x100000830, 0x100000844, 0x100000858, 0x10000086c, 0x100000880,
                          0x100000894, 0x1000008d0, 0x100000914, 0x10000092c)
# The sites of the generic arguments, whose register holds no metadata either.
ARGUMENT_SITES = (0x100000960, 0x100000970, 0x10000097c, 0x10000098c, 0x10000099c, 0x1000009ac)


# §5.4: `refusal` in the rows of the cases that are older than it: {case: {address: keys}}, and in those of
# the image before a case changes it: {image: {address: keys}}. The cases of version 12 state it beside the row.
REFUSALS = load("swift_slot_calls_cases_refusals", HERE / "cases_refusals.py").REFUSALS
FACTS = load("swift_slot_calls_cases_facts", HERE / "cases_facts.py").FACTS


# §8.2: the `signed` of the authenticating branches in the cases before v26: {case: {address: signed}}.
def how(key, constant, address, why=None, source=None):
    found = {"key": key, "constant": constant, "address": address}
    if constant is None:
        found["constantReason"] = why
    if source:
        found["addressFrom"] = source
    return found


SIGNED_CALLS = {
    'branch-forms': {
        0x1000009cc: how("IA", 0x1234, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []}),
        0x1000009d0: how("IB", 0x1234, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []}),
        0x1000009d4: how("IA", 0, False), 0x1000009d8: how("IB", 0, False),
        0x1000009ec: how("IA", 0x1234, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []}),
        0x1000009f8: how("IB", 0x1234, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []}),
        0x100000a04: how("IA", 0, False), 0x100000a10: how("IB", 0, False)},
    'authentication-words': {0x100000a08: how("IA", None, None, "untracked"), 0x100000a10: how("IA", 0, False),
        0x100000a18: how("IB", None, None, "untracked"), 0x100000a20: how("IB", 0, False)},
    'authenticated-blr-is-a-call': {0x1000009c0: how("IA", 0, False)},
    'authenticated-br-ends-its-block': {0x1000009c0: how("IA", None, None, "untracked")},
    'frame-base-as-a-modifier-before': {0x1000009c8: how("IA", None, None, "untracked")},
    'discriminator-agrees': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-other': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-without-address-diversity': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-of-an-unsigned-pointer': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-on-arm64': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-of-a-runtime-table': {
        0x100000c4c: how("IA", 0x3333, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []})},
    'error-tested': {0x100000a08: how("IA", 0, False)},
    'discriminator-in-a-chain-of-another-format': {0x1000009cc: how("IA", 0x1111, True)},
    'discriminator-bits-in-a-chain-of-another-format': {0x1000009cc: how("IA", 0x1111, True)},
    'every-tail-call': {0x1000004a8: how("IA", 0, False)},
    'async-return-in-arm64e': {0x10000042c: how("IA", 0xd707, True)},
    'no-async-return-with-another-constant': {0x10000042c: how("IA", 0xd708, True)},
    'check-before-an-async-return': {
        0x100000440: how("IA", 0xd707, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []})},
    'check-with-another-word': {
        0x100000440: how("IA", 0xd707, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []})},
    'check-with-a-second-way-in': {
        0x100000444: how("IA", 0xd707, True, source={"offset": 0, "root": "argument", "register": 0, "loads": []})},
    'check-and-a-target-in-x16': {0x100000438: how("IA", None, None, "otherEntry")},
    'check-before-a-witness-jump': {0x10000045c: how("IA", 0x4f8, True)},
    'no-witness-jump-behind-another-word': {0x10000045c: how("IA", None, None, "otherEntry")},
    'v7-blraaz-at-a-reader': {0x100000478: how("IA", 0, False)},
    'v7-blraa-at-a-reader': {0x100000478: how("IA", None, None, "untracked")},
    'v7-c-function-that-reads-x20-by-blraaz': {0x100000478: how("IA", 0, False)},
    'v7-autiaz-before-the-call-of-a-result': {0x10000047c: how("IA", 0, False)},
    'v7-modifier-out-of-a-block': {0x100000488: how("IA", 0x1234, True)},
    'v9-full-record-arm64e': {0x100000448: how("IA", 0x4f8, True)},
    'v12-witness-table-in-the-place-of-a-type': {0x1000009e0: how("IA", 0x4f8, True)},
    'v12-witness-tables-of-two-calls': {0x1000009e8: how("IA", 0x4f8, True)},
    'v12-modifier-built-on-the-function': {
        0x1000009d8: how("IA", 0x4f8, True, source={"offset": 8, "root": "argument", "register": 1, "loads": [-8, 8]})},
    'v12-modifier-of-another-witness': {
        0x1000009d8: how("IA", 0xe3ba, True, source={"offset": 8, "root": "argument", "register": 1, "loads": [-8]})},
    'v12-modifier-of-the-slot': {
        0x1000009d8: how("IA", 0x4f8, True, source={"offset": 8, "root": "argument", "register": 1, "loads": [-8]})},
    'v12-authenticated-before-the-call-on-the-function': {
        0x1000009dc: how("IA", 0x4f8, True, source={"offset": 8, "root": "argument", "register": 1, "loads": [-8, 8]})},
    'v12-authenticated-before-the-call': {
        0x1000009dc: how("IA", 0x4f8, True, source={"offset": 8, "root": "argument", "register": 1, "loads": [-8]})},
    'v12-type-loaded-out-of-a-word-of-a-walked-callee': {
        0x1000003a8: how("IA", 0x4f8, True, source={"offset": 8, "root": "word", "address": "0x100000400", "index": 0, "loads": [24, -8]})},
    'v12-type-loaded-out-of-a-load-of-a-walked-callee': {
        0x1000003a8: how("IA", 0x4f8, True, source={"offset": 8, "root": "argument", "register": 0, "loads": [0, 24, -8]})},
    'v15-signed-jump-after-the-frame': {0x1000009d4: how("IA", None, None, "otherEntry")},
    'v15-signed-jump-with-its-frame': {0x1000009cc: how("IA", None, None, "otherEntry")},
    'v20-async-return-in-arm64e-signed-in-front-of-the-test': {0x1000009d4: how("IA", 0xd707, True)},
    'v21-marks-on-both-paths-in-arm64e': {0x100000a00: how("IA", 0x60f0, True)},
    'v21-a-mark-on-one-path-in-arm64e': {0x1000009f4: how("IA", 0x60f0, True)},
    'v23-a-modifier-on-each-way': {0x1000009dc: how("IA", 0xd707, True)},
    'v23-another-modifier-on-one-way': {0x1000009dc: how("IA", None, None, "otherEntry")},
    'v24-signed-resume-function': {0x100000394: how("IA", 0, False)},
}


def said(image, rows):
    """The rows with what §5.3 says at those sites and at the value witness sites of `synthetic-passed`, and with the
    `refusal` that a row of the image has."""
    rows = dict(rows)
    for address, keys in REFUSALS.get(image, {}).items():
        row = rows.get(int(address, 16))
        if row and "refusal" not in row and (row.get("reason") in ("untracked", "noTable")
                                             or row["state"] == "function" and row.get("closed") is False):
            rows[int(address, 16)] = {**row, "refusal": dict(keys)}
    if image.startswith("synthetic-parts"):  # the addresses below are of other images
        return rows
    if image != "synthetic-values":
        rows = dict(rows)
        for address in (0x100000d84, 0x100000d8c, 0x100000d90, 0x100000eb4, 0x100000ec0):
            row = rows.get(address)
            loads = [] if row is None else row.get("loads", [])
            if len(loads) < 2 or int(loads[-2].get("offset", 0)) != -8:
                continue
            if loads[-1]["offset"] == 64:
                keys = CV_NO_SLOT
            elif address == 0x100000eb4 and "basis" in row:
                keys = CV_NOT_PASSED
            else:
                keys = CV_NOT_PROVEN
            rows[address] = {**row, **copy.deepcopy(keys)}
        return rows
    rows = dict(rows)
    for address in OWN_METADATA_PASSED + OWN_METADATA_HELD_BACK + ARGUMENT_SITES:
        row = rows.get(address)
        if row is None or row.get("table") == "protocolWitness" \
                or row.get("reason") in ("noSlot", "recordDisagrees", "discriminatorDisagrees", "otherEntry"):
            continue
        if row.get("basis") == "ownMetadata":
            keys = CV_OWN if address in OWN_METADATA_PASSED else CV_NOT_PASSED
        elif row.get("basis") == "genericArgument":
            keys = CV_NOT_PASSED
        elif row.get("basis") == "metadataPassed" or "basis" not in row and row["state"] == "unknown":
            keys = CV_NOT_PROVEN
        else:
            continue
        rows[address] = {**row, **copy.deepcopy(keys)}
    return rows


def case(name: str, rule: str, why: str, bodies=None, edits=(), rows=None, outside=None, image=PLAIN, refusal=None,
         length=None):
    """`bodies`: {function: words} written over the function; `rows`: {function: row} for the one site of a
    function whose words stay, or {(function, index): row}."""
    assert all(made["name"] != name for made in CASES), f"two cases are named {name}"
    a = IMAGES[image]
    flat = []
    for edit in edits:
        flat += edit if edit and isinstance(edit[0], list) else [edit]
    before = base_rows(a)
    after = copy.deepcopy(before)
    words = {}
    for function, items in (bodies or {}).items():
        words[function] = items
        flat.append(a.code(function, items))
        for address in [x for x in after if 0 <= x - a.at[function] < 4 * size_of(function)]:
            del after[address]
        after.update(rows_of(a, function, items))
    for key, stated in (rows or {}).items():
        function = key if isinstance(key, str) else key[0]
        items = padded(function, words.get(function, a.bodies.get(function, [RET])))
        sites = [(i, found) for i, (_, _, found) in enumerate(walk(items)) if found]
        index, found = sites[0] if isinstance(key, str) else next(s for s in sites if s[0] == key[1])
        assert not isinstance(key, str) or len(sites) == 1, key
        after[a.at[function] + 4 * index] = row_of(a, function, index, found.form, stated, items)
    for address, signed in SIGNED_CALLS.get(name, {}).items():
        after[address] = {**after[address], "signed": signed}
    made = {"name": name, "image": image, "rule": rule, "why": why, "edits": flat}
    if refusal:
        made["refusal"] = refusal
    else:
        old, new = document(said(image, before), a.outside), document(said(image, after), a.outside if outside is None else outside)
        difference = {}
        if old["counts"] != new["counts"]:
            difference["counts"] = new["counts"]
        first, second = ({r["address"]: r for r in d["calls"]} for d in (old, new))
        for address, keys in CONVENTIONS.get(name, {}).items():
            second[hex(address)] = {**second[hex(address)], **copy.deepcopy(keys)}  # rows share objects
        for address, keys in REFUSALS.get(name, {}).items():
            second[address] = {**second[address], "refusal": dict(keys)}
        for address, keys in FACTS.get(name, {}).items():
            second[address] = {**second[address], **copy.deepcopy(keys)}
        changed = {k: second.get(k) for k in sorted(set(first) | set(second)) if first.get(k) != second.get(k)}
        if changed:
            difference["calls"] = changed
        made["differs"] = difference
    CASES.append(made)


def build_cases():
    a, e = IMAGES[PLAIN], IMAGES[SIGNED]

    case("base-image", "1 4 5 6", "the image as it is: receivers, their reasons to be open, a short function, a handler table")
    case("base-image-arm64e", "1 4", "the same words in an arm64e image", image=SIGNED)

    # ---------------------------------------------------------- §2
    def untyped(load, offset=0, **keys):
        return unknown("untypedTable", [(load, "slot", offset)], **keys)

    forms = [mov(23, 0), movk48(23, 0x1234), At("kept", ldr(19, 0)),
             site(blr(19), "blr", untyped("kept")),
             site(blraa(19, 23), "blraa", untyped("kept", discriminator=0x1234)),
             site(blrab(19, 23), "blrab", untyped("kept", discriminator=0x1234)),
             site(blraaz(19), "blraaz", untyped("kept")),
             site(blrabz(19), "blrabz", untyped("kept"))]
    for number, (form, word, keys) in enumerate((
            ("br", br(19), {}), ("braa", braa(19, 23), {"discriminator": 0x1234}),
            ("brab", brab(19, 23), {"discriminator": 0x1234}), ("braaz", braaz(19), {}), ("brabz", brabz(19), {}))):
        forms += [cbz(1, f"next{number}"), site(word, form, untyped("kept", tailCall=True, **keys))]
        forms.append(At(f"next{number}", NOP))
    case("branch-forms", "2", "every branch form is a site with its name; a modifier that is a blend is stated",
         {"probe": forms + [RET]})

    words = [At("kept", ldr(19, 0)), At("modifier", ldr(24, 1))]
    for index in range(8):
        words += [signing(index, 19, 24), site(blr(19), "blr", untyped("kept"))]
        words += [signing(index, 19), site(blr(19), "blr", untyped("kept"))]
    words += [0xDAC143E0 | 19, site(blr(19), "blr", untyped("kept")), xpacd(19), site(blr(19), "blr", untyped("kept"))]
    words += [site(blr(24), "blr", untyped("modifier")), RET]
    case("authentication-words", "2 3", "each PAC, AUT and XPAC word keeps the term of Xd and writes nothing else",
         {"probe": words})

    case("authenticated-blr-is-a-call", "2 3", "x8 is lost after BLRAAZ",
         {"probe": [At("t", ldr(8, 0)), site(blraaz(8), "blraaz", untyped("t")),
                    site(blr(8), "blr", unknown("untracked")), RET]})
    case("authenticated-br-ends-its-block", "2", "nothing passes BRAA: the next word starts with nothing known",
         {"probe": [At("t", ldr(8, 0)), site(braa(8, 9), "braa", untyped("t", tailCall=True)),
                    site(blr(8), "blr", unknown("untracked")), RET]})
    for name, word in (("retaa", RETAA), ("retab", RETAB)):
        case(f"{name}-is-a-return", "2", "no site, and nothing passes it",
             {"probe": [ldr(19, 0), word, site(blr(19), "blr", unknown("untracked")), RET]})
    neighbours = []
    for word in (0xDAC14BE0 | 19, 0xD63F0800 | 8 << 5, 0xD71F0400 | 8 << 5, 0xD65F0BFE):
        neighbours += [ldr(19, 0), word, site(blr(19), "blr", unknown("untracked"))]
    case("words-beside-them-stay-refused", "2",
         "an unnamed opcode, BLRAAZ and BRAA without their fixed fields: all is unknown, and they are no sites",
         {"probe": neighbours + [RET]})

    # ---------------------------------------------------------- §3, the instruction table
    case("entry-values", "3", "x0-x7, x20 and x22 are arguments, x8 is nothing",
         {"probe": [At("a", ldr(19, 7)), At("b", ldr(23, 22)), At("c", ldr(24, 20)), ldr(25, 8),
                    site(blr(19), "blr", untyped("a")), site(blr(23), "blr", untyped("b")),
                    site(blr(24), "blr", unknown("receiverNotProven", [("c", "slot", 0)])),
                    site(blr(25), "blr", unknown("untracked")), RET]})
    case("adr-and-adrp", "3 4", "ADR, and ADRP with ADD, give an address: a constant target",
         {"probe": [adr(19, "fn.r0"), adrp(23, "fn.c0"), lo(23, 23, "fn.c0"),
                    site(blr(19), "blr", constant("fn.r0")), site(blr(23), "blr", constant("fn.c0")), RET]})
    case("frame-slots-and-moves", "3", "a term goes through a store to the frame, a load, a pair and a move",
         {"probe": [subi(SP, SP, 64), At("t", ldr(8, 0)), str_(8, SP, 8), addi(9, SP, 16), str_(8, 9), ldr(19, SP, 8),
                    ldr(23, SP, 16), mov(24, 23), site(blr(19), "blr", untyped("t")),
                    site(blr(24), "blr", untyped("t")), RET]})
    def kept_slot(name, why, *between, kept=False, reload=SP, stated=(), callee="probe"):
        """A term stored at [sp, #8], the words between, a call, and the site of the loaded value."""
        row = untyped("t") if kept else unknown("untracked")
        case(name, "3 frame", why, {"probe": [
            subi(SP, SP, 64), *stated, At("t", ldr(8, 0)), str_(8, SP, 8), *between,
            bl(callee), ldr(23, reload, 8), site(blr(23), "blr", row), RET]})

    def sub_register(d, n, m):
        return 0xCB000000 | m << 16 | n << 5 | d

    kept_slot("frame-base-in-x19", "x19 takes no argument: a copy of SP in it does not lower low",
              addi(19, SP, 0), kept=True)
    kept_slot("frame-base-in-x20", "x20 is self of a method that changes its struct: it is no base register",
              addi(20, SP, 0))
    kept_slot("frame-base-stored-behind-the-copy", "only the save before the copy of SP may store the register",
              addi(19, SP, 0), str_(19, SP, 16))
    kept_slot("frame-base-beside-a-store-with-an-immediate",
              "in STR x0, [x1, #152] bits 10 to 14 hold 19 and name no register: x19 stays a base register",
              addi(19, SP, 0), str_(0, 1, 152), kept=True)
    kept_slot("frame-base-as-the-index-of-a-store", "STR x0, [x1, x19] reads x19 as its index: it is no base register",
              addi(19, SP, 0), 0xF8206800 | 19 << 16 | 1 << 5)
    kept_slot("frame-base-added-by-a-multiply-before", "MADD X0, X1, X2, X19 reads x19: it is no base register",
              0x9B024C20, addi(19, SP, 0))
    kept_slot("frame-base-branched-through-before", "BLR X19 reads x19: it is no base register",
              site(blr(19), "blr", unknown("untracked")), addi(19, SP, 0))
    kept_slot("frame-base-as-a-modifier-before", "BLRAA X3, X19 reads x19 as its modifier: it is no base register",
              site(blraa(3, 19), "blraa", unknown("noTable")), addi(19, SP, 0))
    kept_slot("frame-base-as-a-step-before", "LD1 {v3}, [x5], x19 reads x19: it is no base register",
              0x4CD370A3, addi(19, SP, 0))
    # A vector register of the number of the base is no transfer of it: Q19 is not X19.
    kept_slot("frame-base-beside-a-load-of-q19", "LDR Q19, [X19, #32] transfers no general register: x19 stays a base",
              addi(19, SP, 0), 0x3DC00A73, kept=True)
    kept_slot("frame-base-beside-a-store-of-q19", "STR Q19, [X19, #32] transfers no general register: x19 stays a base",
              addi(19, SP, 0), 0x3D800A73, kept=True)
    for name, last, kept in (("x8", 0xD65F0100, False), ("x30", RET, True)):
        case(f"frame-address-in-x8-at-a-callee-that-returns-through-{name}", "3 frame",
             f"on one way the callee's only word is RET {name.upper()}", {
                 "probe": [subi(SP, SP, 64), At("t", ldr(8, 0)), str_(8, SP, 8), addi(8, SP, 0), bl("jumper"),
                           ldr(23, SP, 8), site(blr(23), "blr", untyped("t") if kept else unknown("untracked")), RET],
                 "jumper": [cbz(0, "on"), movz(8, 0), RET, At("on", last)]})
    kept_slot("stack-block", "a SUB that is written to SP makes a block below the frame: the slot stays",
              addi(9, SP, 0), sub_register(9, 9, 10), addi(SP, 9, 0), kept=True, reload=29,
              stated=(addi(29, SP, 0),))
    kept_slot("sub-that-is-no-block", "a SUB that is not written to SP counts back in an array: it moves the address",
              addi(9, SP, 32), sub_register(9, 9, 10))
    def one_path(*words):
        """The words on the path that a CBZ does not jump over; the other path knows nothing of x1."""
        return (cbz(0, "probe", 4 * (4 + len(words))), *words)

    def stur(t, n, offset):
        return 0xF8000000 | (offset & 0x1FF) << 12 | n << 5 | t

    above = addi(1, SP, 32)
    kept_slot("frame-address-on-one-path", "x1 holds sp + 32 on one path: it is some address at or above 32",
              *one_path(above), kept=True)
    kept_slot("frame-address-of-the-slot-on-one-path", "the address that one path had is at the slot",
              *one_path(addi(1, SP, 0)))
    kept_slot("two-frame-addresses", "x1 holds sp + 32 or sp + 48: it is some address at or above 32",
              cbz(0, "probe", 24), above, b("probe", 28), addi(1, SP, 48), kept=True)
    kept_slot("frame-address-of-some-kind-counts-back", "SUB of 32 may move it down to sp", *one_path(above),
              subi(2, 1, 32))
    kept_slot("frame-address-of-some-kind-counts-on", "ADD of 8 moves it up", *one_path(above), addi(2, 1, 8),
              kept=True)
    kept_slot("frame-address-of-some-kind-in-a-sum", "ADD of a register moves it by an unknown amount",
              *one_path(above), 0x8B030022)
    kept_slot("frame-address-of-some-kind-moved-over", "a MOV keeps it, and SUB of 32 moves the copy down",
              *one_path(above), mov(19, 1), subi(0, 19, 32))
    kept_slot("frame-address-of-some-kind-in-a-w-register", "a 32-bit MOV takes a part of it",
              *one_path(above), 0x2A0103E2)
    kept_slot("frame-address-of-some-kind-signed", "PACIA X1, X2 changes it: it is not followed",
              *one_path(above), 0xDAC10041)
    kept_slot("frame-address-of-some-kind-stripped", "XPACI X1 writes it from itself", *one_path(above), 0xDAC143E1)
    kept_slot("frame-address-of-some-kind-as-a-modifier", "AUTDA X2, X1 writes a register from it",
              *one_path(above), 0xDAC11822)
    kept_slot("frame-address-of-some-kind-as-the-index-of-a-load", "LDR X3, [X4, X1] writes nothing of it",
              *one_path(above), 0xF8616883, kept=True)
    kept_slot("frame-address-of-some-kind-as-the-index-of-a-store", "STR X3, [X4, X1] may write the slot",
              *one_path(above), 0xF8216883)
    kept_slot("frame-address-of-some-kind-as-the-step-of-a-load", "LD1 {V3}, [X5], X1 moves its base by it",
              *one_path(above), 0x4CC170A3)
    kept_slot("store-below-a-frame-address-of-some-kind", "STUR x9, [x1, #-24] may write the slot",
              *one_path(above), stur(9, 1, -24))
    kept_slot("store-at-a-frame-address-of-some-kind", "STR x9, [x1] writes at or above 32",
              *one_path(above), str_(9, 1), kept=True)
    kept_slot("frame-address-of-some-kind-steps-back", "LDR x2, [x1, #-32]! leaves an address as low as sp",
              *one_path(above), ldr_pre(2, 1, -32))
    kept_slot("frame-address-of-some-kind-steps-on", "LDR x2, [x1], #8 moves it up", *one_path(above),
              ldr_post(2, 1, 8), kept=True)
    kept_slot("frame-address-of-some-kind-through-a-slot", "a slot holds it, and what is reloaded counts back",
              *one_path(above), str_(1, SP, 40), ldr(2, SP, 40), subi(2, 2, 32))
    kept_slot("frame-address-counts-on-round-a-loop", "a walk up an array keeps what lies below it",
              above, cbz(0, "probe", 28), addi(1, 1, 1), b("probe", 16), kept=True, callee="stub.retain")
    kept_slot("frame-address-counts-back-round-a-loop", "a walk down has no lower end: `low` goes below every slot "
              "at its third fall", above, cbz(0, "probe", 28), subi(1, 1, 1), b("probe", 16), callee="stub.retain")
    case("add-and-sub-of-an-immediate", "3",
         "plus(t, a) grows and shrinks, a load of plus(t, c) is at c + a, and ADD #0 keeps t",
         {"probe": [At("t", ldr(19, 0)), addi(8, 19, 8), addi(8, 8, 16), subi(8, 8, 8), At("u", ldr(23, 8, 16)),
                    addi(24, 0, 0), At("w", ldr(24, 24, 8)), addi(25, 19, 8),
                    site(blr(23), "blr", unknown("untypedTable", [("t", "load", 0), ("u", "slot", 32)])),
                    site(blr(24), "blr", untyped("w", 8)),
                    site(blr(25), "blr", unknown("noTable", [("t", "load", 0)])), RET]})
    case("function-value-of-a-loaded-word", "3 5.4",
         "a pointer and its context loaded side by side from a word: a function row, and a word lists no load",
         {"probe": [ldr(9, 8), ldp(10, 20, 9, 16), site(blr(10), "blr", {"state": "function", "call": "swift",
                                                                        "context": "x20", "pair": "loaded"}), ldr(20, SP, 0), RET]})
    case("load-of-two-registers", "3", "a load per register",
         {"probe": [At("p", ldp(19, 23, 0, 16)), site(blr(19), "blr", untyped("p", 16)),
                    site(blr(23), "blr", untyped("p", 24)), RET]})
    case("pre-and-post-indexed", "3", "the base register moves as for ADD",
         {"probe": [At("t", ldr(19, 0)), At("pre", ldr_pre(23, 19, 16)), At("after", ldr(24, 19, 8)),
                    At("post", ldr_post(25, 19, 8)), At("last", ldr(26, 19)),
                    site(blr(23), "blr", unknown("untypedTable", [("t", "load", 0), ("pre", "slot", 16)])),
                    site(blr(24), "blr", unknown("untypedTable", [("t", "load", 0), ("after", "slot", 24)])),
                    site(blr(25), "blr", unknown("untypedTable", [("t", "load", 0), ("post", "slot", 16)])),
                    site(blr(26), "blr", unknown("untypedTable", [("t", "load", 0), ("last", "slot", 24)])), RET]})
    case("loads-that-give-nothing", "3 4", "a literal load, a load of an address and a register offset",
         {"probe": [ldr_literal(19, "plain.word"), adrp(8, "plain.word"), ldr_lo(23, 8, "plain.word"),
                    ldr_register(24, 0, 1), site(blr(19), "blr", unknown("untracked")),
                    site(blr(23), "blr", unknown("untracked")), site(blr(24), "blr", unknown("untracked")), RET]})
    case("bound-pointer-slot", "3 4", "a load of a pointer slot that binds a symbol is that import",
         {"probe": [adrp(8, "slot.retain"), ldr_lo(19, 8, "slot.retain"), site(blr(19), "blr", imported(RETAIN)), RET]})

    def record_row(load, offset, record, **keys):
        return unknown("untypedTable", [(load, "slot", offset)], record=record, **keys)

    halves = [
        mov(23, 0),
        At("a", ldr(19, 23, 8)), ldrsw(9, 19), add(9, 19, 9), site(blr(9), "blr", record_row("a", 8, "coroutine")),
        At("b", ldr(19, 23, 16)), ldrsw(9, 19), add(9, 9, 19), site(blr(9), "blr", record_row("b", 16, "coroutine")),
        At("c", ldr(19, 23, 24)), ldr_w(10, 19), sxtw(11, 10), add(9, 19, 11),
        site(blr(9), "blr", record_row("c", 24, "coroutine")),
        At("d", ldr(19, 23, 32)), ldp_w(10, 12, 19), add_sxtw(9, 19, 10),
        site(blr(9), "blr", record_row("d", 32, "coroutine")),
        ldr(19, 23, 40), ldp_w(10, 12, 19), add_sxtw(9, 19, 12), site(blr(9), "blr", unknown("untracked")),
        ldr(19, 23, 48), ldr_w(10, 19, 4), add_sxtw(9, 19, 10), site(blr(9), "blr", unknown("untracked")), RET]
    case("relative-words", "3 4 7", "LDRSW, LDR and LDP of 32 bits, SXTW and the two ADDs make code(t); "
         "the second register of a pair and a load at 4 do not", {"probe": halves})

    MASKED = [adrp(8, "slot.mask"), ldr_lo(8, 8, "slot.mask"), ldr(8, 8)]

    def mask_row(load, offset, slot, basis="isaMask", why="baseUnknown", **keys):
        return proven("class", basis, offset, [], [(load, "isa", 0), (slot, "slot", offset)], why=why, **keys)

    case("and-with-the-isa-mask", "3 4 6", "isa(t) of load(t, 0) and mask, in either order; no base",
         {"probe": [*MASKED, mov(23, 8), At("i", ldr(9, 0)), and_(9, 9, 8), At("s", ldr(19, 9, 80)), At("j", ldr(10, 1)),
                    and_(10, 23, 10), At("u", ldr(24, 10, 88)), site(blr(19), "blr", mask_row("i", 80, "s")),
                    site(blr(24), "blr", mask_row("j", 88, "u")), RET]})

    def chain(count):
        words = [At("l0", ldr(19, 0, 8))]
        words += [At(f"l{i}", ldr(19, 19, 8)) for i in range(1, count)]
        return words

    case("eight-steps", "3", "seven loads of an argument are eight steps",
         {"probe": [*chain(7), site(blr(19), "blr", unknown(
             "untypedTable", [(f"l{i}", "load" if i < 6 else "slot", 8) for i in range(7)])), RET]})
    case("nine-steps", "3", "a term of more than eight steps is nothing known",
         {"probe": [*chain(8), site(blr(19), "blr", unknown("untracked")), RET]})

    # ---------------------------------------------------------- §3, marks: self is in x20 of Root's recv
    SELF = [("isa", "isa", 0), ("slot", "slot", 80)]

    def method(*between, row):
        return [At("isa", ldr(8, 20)), *between, At("slot", ldr(9, 8, 80)), site(blr(9), "blr", row), RET]

    ISA_MODIFIER = [mov(17, 20), movk48(17, 0x6AE1)]

    def marked(name, why, *between, row=NOT_PROVEN):
        case(name, "3 marks", why, {"recv": method(*between, row=row)})

    marked("mark-of-zero", "a Z form marks the isa: the receiver row does not apply", autdza(8))
    marked("mark-of-isa", "the isa mark does not hinder the receiver row", *ISA_MODIFIER, autda(8, 17), row=ROOT_R0)
    marked("mark-replaced", "a later AUT replaces the isa mark", *ISA_MODIFIER, autda(8, 17), autdza(8))
    marked("mark-replaced-by-isa", "a later AUT replaces the zero mark", autdza(8), *ISA_MODIFIER, autda(8, 17), row=ROOT_R0)
    marked("mark-dropped-by-xpac", "XPAC drops the mark", autdza(8), xpacd(8), row=ROOT_R0)
    marked("mark-dropped-by-pac", "PAC drops the mark", autdza(8), pacdza(8), row=ROOT_R0)
    marked("mark-dropped-by-add", "a word that gives a term drops it", autdza(8), addi(8, 8, 0), row=ROOT_R0)
    marked("mark-kept-in-the-frame", "a store to the frame, a load and a move keep it",
           autdza(8), str_(8, SP, 8), ldr(10, SP, 8), mov(8, 10))
    marked("mark-unknown-modifier", "a modifier that is nothing known fits no rule", autda(8, 15))
    marked("mark-loads-not-listed", "the loads of a modifier are not among the loads", ldr(17, 0), autda(8, 17))
    marked("mark-lost-at-a-meet", "only one side has the mark", cbz(0, "join"), autdza(8), At("join", NOP), row=ROOT_R0)
    marked("mark-kept-at-a-meet", "both sides have the same mark",
           cbz(0, "other"), autdza(8), b("join"), At("other", autdza(8)), At("join", NOP))
    case("mark-under-the-mask", "3 marks", "the outer mark of the loaded word is not a mark of isa(u): a receiver row",
         {"recv": [*MASKED, At("isa", ldr(9, 20)), autdza(9), and_(9, 9, 8), At("slot", ldr(10, 9, 80)),
                   site(blr(10), "blr", ROOT_R0), RET]})
    case("mark-inside-code", "3 marks", "code(t) keeps the marks inside t",
         {"recv": [At("isa", ldr(8, 20)), autdza(8), At("record", ldr(9, 8, 112)), ldrsw(10, 9), add(9, 9, 10),
                   site(blr(9), "blr", unknown("receiverNotProven", [("isa", "load", 0), ("record", "slot", 112)],
                                               record="coroutine")), RET]})
    case("mark-before-and-after-the-mask", "3 marks 4", "AUT in front of AND is dropped, AUT behind it marks isa(u)",
         {"probe": [*MASKED, At("a", ldr(16, 0)), mov(17, 0), movk48(17, 0x6AE1), autda(16, 17), and_(16, 16, 8),
                    At("s", ldr(19, 16, 80)), At("b", ldr(10, 1)), and_(10, 10, 8), mov(17, 1), movk48(17, 0x6AE1),
                    autda(10, 17), At("u", ldr(24, 10, 88)), site(blr(19), "blr", mask_row("a", 80, "s")),
                    site(blr(24), "blr", mask_row("b", 88, "u", "isaAuth")), RET]})

    # ---------------------------------------------------------- §3, other entries
    jumps = [site(blr(0), "blr", other_entry()), site(br(1), "br", other_entry()), RET]
    case("computed-jump", "3 entries", "BR of an argument: every site of the function", {"probe": jumps})
    case("jump-of-nothing-known", "3 entries", "BR of nothing known",
         {"probe": [site(blr(0), "blr", other_entry()), site(br(9), "br", other_entry()), RET]})
    case("jump-into-itself", "3 entries", "BR of an address inside the function",
         {"probe": [site(blr(0), "blr", other_entry()), adr(9, "probe", 16), site(br(9), "br", other_entry()), RET, RET]})
    case("jumps-that-enter-nothing", "3 entries 4", "BR of an import, of an outside address, of a load, of code of a load",
         {"probe": [adrp(8, "slot.retain"), ldr_lo(19, 8, "slot.retain"), adr(23, "fn.r0"), At("t", ldr(24, 0)),
                    ldrsw(25, 24), add(25, 24, 25), cbz(1, "n1"), site(br(19), "br", imported(RETAIN, tailCall=True)),
                    At("n1", cbz(2, "n2")), site(br(23), "br", constant("fn.r0", tailCall=True)),
                    At("n2", cbz(3, "n3")), site(br(24), "br", untyped("t", tailCall=True)),
                    At("n3", NOP), site(br(25), "br", untyped("t", record="async", tailCall=True)), RET]})
    case("branches-into-the-middle", "3 entries", "a B, a BL and a conditional branch of another function",
         {"jumper": [cbz(0, "trecv", 4), bl("lrecv", 4), b("recv", 4)]},
         rows={"recv": other_entry(), "lrecv": other_entry(), "trecv": other_entry()})
    case("branch-to-a-start", "3 entries", "a branch to the start of a function is no other entry",
         {"probe": [site(blr(0), "blr", unknown("noTable")), RET], "jumper": [cbz(0, "probe"), b("probe")]})
    case("handler-index-names-another", "3 entries", "the function of the handler index is the other one now",
         {"probe": [site(blr(0), "blr", other_entry()), site(blr(1), "blr", other_entry()), RET]},
         [a.u32("unwind.handled", a.offset("probe") + 8)], {"handled": unknown("noTable")})
    every = {key: other_entry() for key in ("recv", "trecv", "irecv", "arecv", "lrecv", "orecv", "grecv", "mrecv",
                                            "srecv", "sh.site")}
    case("unreadable-index-with-except-table", "3 entries", "version 2 and a __gcc_except_tab: every function",
         edits=[a.u32("unwind", 2)], rows=every)
    size = a.section_header("__TEXT", "__gcc_except_tab") + 40
    case("unreadable-index-without-except-table", "3 entries", "no size in __gcc_except_tab: no function",
         edits=[a.u32("unwind", 2), a.raw(size, bytes(8))], rows={"handled": unknown("noTable")})

    # ---------------------------------------------------------- §3, order and calls
    case("block-that-nothing-reaches", "3 order", "it passes its state on, to a block that had one, too",
         {"recv": [ldr(8, 20), b("join"), mov(8, 0), At("join", ldr(9, 8, 80)),
                   site(blr(9), "blr", unknown("untracked")), RET]})
    case("x22-and-x21-without-a-call", "3 calls 7", "both are kept",
         {"probe": [mov(21, XZR), At("t", ldr(19, 22)), site(blr(19), "blr", untyped("t", errorCleared=True)), RET]})
    case("x22-and-x21-after-a-call", "3 calls", "x21 held zero and is lost; x22 and x19 are kept",
         {"probe": [mov(21, XZR), At("k", ldr(19, 0)), bl("stub.retain"), At("j", ldr(8, 22)),
                    site(blr(8), "blr", untyped("j")), site(blr(19), "blr", untyped("k")), RET]})
    case("flow-through-a-short-function", "3 calls", "the state goes through it, x21 and x22 hold what it left",
         {"probe": [mov(21, XZR), mov(22, 1), bl("sh.move"), At("t", ldr(19, 8)), At("u", ldr(23, 22)),
                    site(blr(19), "blr", untyped("t", errorCleared=True)), site(blr(23), "blr", untyped("u")), RET]})

    # ---------------------------------------------------------- §3, the callee table; §4 bases
    def of(basis, targets, offset=80, base="Root", exact=True, loads=None, why=None, **keys):
        loads = [("isa", "isa", 0), ("slot", "slot", offset)] if loads is None else loads
        return proven("class", basis, offset, targets, loads, base=base, exact=exact, why=why, **keys)

    def allocated(*metadata, row):
        return {"probe": [*metadata, bl("stub.alloc"), At("isa", ldr(8, 0)), At("slot", ldr(9, 8, 80)),
                          site(blr(9), "blr", row), RET]}

    case("allocation", "3 callees 4 6", "swift_allocObject of metadata: a new instance of exactly that class",
         allocated(bl("acc.Root"), row=of("allocation", ["fn.r0"])))
    case("allocation-of-an-address", "3 callees 4", "an address point of a class table is metadata from the start",
         allocated(adrp(0, "Root.a"), lo(0, 0, "Root.a"), row=of("allocation", ["fn.r0"])))
    case("allocation-of-nothing-known", "3 callees", "no term", allocated(mov(0, 9), row=unknown("untracked")))
    case("closed-on-an-exported-class", "6", "an exact base needs no family: exported or not",
         allocated(adrp(0, "Open.a"), lo(0, 0, "Open.a"), row=of("allocation", ["orecv"], base="Open")))
    direct = [("slot", "slot", 80)]

    def after(call, row, *load):
        return {"probe": [*call, At("slot", load[0] if load else ldr(8, 0, 80)), site(blr(8), "blr", row), RET]}

    case("accessor", "3 callees 4", "the accessor of the descriptor gives metadata(T), short as it is",
         after([bl("acc.Root")], of("address", ["fn.r0"], loads=direct)))
    case("address-of-metadata", "3 callees 4", "an address point is metadata(T)",
         after([adrp(0, "Root.a"), lo(0, 0, "Root.a")], of("address", ["fn.r0"], loads=direct)))
    CLASS_MA, STRUCT_MA = STUBS["classMa"], STUBS["structMa"]
    outside = proven("class", "address", 80, [], direct, symbol=CLASS_MA, exact=True, why="outsideImage")
    case("class-accessor-of-another-image", "3 callees 4 6", "$s...CMa: metadata of a class of another image",
         after([bl("stub.classMa")], outside))
    case("noslot-without-a-stated-table", "4", "offset 64 is not asked about without a stated table",
         after([bl("stub.classMa")], proven("class", "address", 64, [], [("slot", "slot", 64)], symbol=CLASS_MA,
                                            exact=True, why="outsideImage"), ldr(8, 0, 64)))
    case("struct-accessor-of-another-image", "3 callees 4", "$s...Ma without C is no class",
         after([bl("stub.structMa")], unknown("untypedTable", direct)))

    def witnessed(call, row):
        return {"probe": [*call, At("vwt", ldur(8, 0, -8)), At("slot", ldr(9, 8, 8)), site(blr(9), "blr", row), RET]}

    WITNESS = [("vwt", "valueWitnessTable", -8), ("slot", "slot", 8)]

    def value(basis, targets, loads=WITNESS, offset=8, **keys):
        return proven("valueWitness", basis, offset, targets, loads, **keys)

    case("value-witness-of-another-image", "3 callees 4 6", "a T of another image gives baseSymbol",
         witnessed([bl("stub.structMa")], value("metadata", [], symbol=STRUCT_MA, exact=True, why="outsideImage")))
    case("value-witness-of-a-struct", "4 6", "metadata(T) of a struct: the table that its key names",
         witnessed([adrp(0, "Point.a"), lo(0, 0, "Point.a")], value("metadata", ["fn.x1"], base="Point", exact=True)))
    case("value-witness-of-a-generic-struct", "4 6", "the table of a generic struct is made at run time",
         witnessed([bl("acc.Box")], value("metadata", ["fn.x1"], base="Box", exact=True, why="runtimeTable")))
    for name, stub in (("object-type", "objtype"), ("associated-type-witness", "assoc")):
        case(f"metadata-of-no-type-{name}", "3 callees 4 6", "metadata of no type: a value witness call without base",
             witnessed([bl(f"stub.{stub}")], value("metadata", [], why="baseUnknown")))
    case("metadata-of-no-type-is-no-class", "3 callees 4", "no class row for metadata of no type",
         after([bl("stub.objtype")], unknown("untypedTable", direct)))
    for name, stub in (("witness-table", "witness"), ("associated-conformance", "conform")):
        case(f"runtime-{name}", "3 callees 4 6", "a witness table from the runtime",
             after([bl(f"stub.{stub}")], proven("protocolWitness", "runtime", 8, [], [("slot", "slot", 8)],
                                                why="runtimeTable"), ldr(8, 0, 8)))
    case("other-callee", "3 callees", "after any other call x0 is nothing known",
         after([bl("stub.retain")], unknown("untracked")))

    isa_auth = [At("isa", ldr(16, 0)), mov(17, 0), movk48(17, 0x6AE1), autda(16, 17), At("slot", ldr(9, 16, 80))]
    case("isa-auth", "3 4 6", "an isa authenticated with its own diversity proves a class table, without base",
         {"probe": [*isa_auth, site(blr(9), "blr", mask_row("isa", 80, "slot", "isaAuth")), RET]})
    value_auth = [At("vwt", ldur(16, 0, -8)), subi(17, 0, 8), movk48(17, 0x2E3F), autda(16, 17), At("slot", ldr(9, 16, 8))]
    case("pointer-auth", "3 4 6", "the value witness table diversity",
         {"probe": [*value_auth, site(blr(9), "blr", value("pointerAuth", [], why="baseUnknown")), RET]})
    case("metadata-of-a-proven-class", "4 6", "the value witness table in front of a term that a rule proves a class",
         {"probe": [*isa_auth[:-1], At("vwt", ldur(8, 16, -8)), At("slot", ldr(9, 8, 8)), site(blr(9), "blr", value(
             "metadata", [], [("isa", "load", 0), ("vwt", "valueWitnessTable", -8), ("slot", "slot", 8)],
             why="baseUnknown")), RET]})

    def full(targets, offset, **keys):
        return proven("protocolWitness", "address", offset, targets, [("slot", "slot", offset)], **keys)

    case("witness-address", "3 4 6", "a proven witness table of the image",
         {"probe": [adrp(8, "table.full"), lo(8, 8, "table.full"), At("slot", ldr(19, 8, 8)),
                    site(blr(19), "blr", full(["fn.w0"], 8)), RET]})
    case("witness-load-from-a-page", "3", "a page counts as the address v, and v itself is in no table",
         {"probe": [adrp(8, "table.full"), ldr_lo(19, 8, "table.full", 8),
                    site(blr(19), "blr", unknown("untracked")), RET]})
    case("async-witness", "4 7", "BR of code of the loaded word is an async call",
         {"probe": [adrp(8, "table.full"), lo(8, 8, "table.full"), At("slot", ldr(9, 8, 16)), ldrsw(10, 9), add(9, 9, 10),
                    site(br(9), "br", full(["fn.wa"], 16, record="async", tailCall=True)), RET]})

    # ---------------------------------------------------------- §4, order of the rows
    case("receiver-before-isa-mask", "4 order", "a masked isa of self is a receiver row",
         {"recv": [*MASKED, At("isa", ldr(9, 20)), and_(9, 9, 8), At("slot", ldr(10, 9, 80)),
                   site(blr(10), "blr", ROOT_R0), RET]})
    case("receiver-before-isa-auth", "4 order", "an authenticated isa of self is a receiver row",
         {"recv": method(*ISA_MODIFIER, autda(8, 17), row=ROOT_R0)})
    case("allocation-before-isa-mask", "4 order", "a masked isa of a new object is an allocation row",
         {"probe": [bl("acc.Root"), bl("stub.alloc"), mov(19, 0), *MASKED, At("isa", ldr(9, 19)), and_(9, 9, 8),
                    At("slot", ldr(10, 9, 80)), site(blr(10), "blr", of("allocation", ["fn.r0"])), RET]})

    # ---------------------------------------------------------- §4, the reasons of a row
    case("untyped-table", "4", "two loads from an argument prove nothing",
         {"probe": [At("a", ldr(8, 0)), At("b", ldr(9, 8, 80)),
                    site(blr(9), "blr", unknown("untypedTable", [("a", "load", 0), ("b", "slot", 80)])), RET]})
    case("receiver-object-in-a-type-method", "4 5", "an isa of x20 where x20 is a type",
         {"trecv": [At("isa", ldr(8, 20)), At("slot", ldr(9, 8, 80)), site(blr(9), "blr", unknown(
             "receiverNotProven", [("isa", "load", 0), ("slot", "slot", 80)])), RET]})
    case("no-table", "4", "an argument is no table",
         {"probe": [site(blr(0), "blr", unknown("noTable")), RET]})
    AT_ROOT = [bl("acc.Root")]
    case("offset-not-a-multiple", "4 noSlot", "84", after(AT_ROOT, unknown("noSlot", [("slot", "slot", 84)]),
                                                          ldur(8, 0, 84)))
    case("offset-without-a-method", "4 noSlot", "the descriptor word of the table",
         after(AT_ROOT, unknown("noSlot", [("slot", "slot", 64)]), ldr(8, 0, 64)))
    case("offset-that-is-no-operation", "4 noSlot", "0x40 of a value witness table is its size",
         {"probe": [bl("stub.objtype"), At("vwt", ldur(8, 0, -8)), At("slot", ldr(9, 8, 0x40)), site(blr(9), "blr", unknown(
             "noSlot", [("vwt", "load", -8), ("slot", "slot", 0x40)])), RET]})
    case("async-slot-called-as-plain", "4 recordDisagrees", "the slot has an async record",
         after(AT_ROOT, unknown("recordDisagrees", [("slot", "slot", 112)]), ldr(8, 0, 112)))

    def through_record(offset, row, call=AT_ROOT, register=0):
        return {"probe": [*call, At("slot", ldr(9, register, offset)), ldrsw(10, 9), add(9, 9, 10),
                          site(blr(9), "blr", row), RET]}

    case("plain-slot-called-as-record", "4 recordDisagrees", "the slot has none",
         through_record(80, unknown("recordDisagrees", [("slot", "slot", 80)], record="coroutine")))
    case("no-slot-before-record", "4 order", "offset 64 as a record is noSlot",
         through_record(64, unknown("noSlot", [("slot", "slot", 64)], record="coroutine")))

    # ---------------------------------------------------------- §4, discriminators (arm64e)
    def signed_call(k):
        return {"probe": [bl("acc.Leaf"), At("slot", ldr(9, 0, 88)), addi(17, 0, 88), movk48(17, k),
                          site(blraa(9, 17), "blraa", proven("class", "address", 88, ["fn.l1"], [("slot", "slot", 88)],
                                                              base="Leaf", exact=True, discriminator=k)), RET]}

    disagrees = unknown("discriminatorDisagrees", [("slot", "slot", 88)], discriminator=0x1111)
    place = ("Leaf.a", 88)
    signed_edit = e.signed_rebase(place, "fn.l1", 0x1111)

    def on_e(name, why, k, edits, row=None):
        body = signed_call(k)
        if row:
            body["probe"][-2] = site(blraa(9, 17), "blraa", row)
        case(name, "4 discriminatorDisagrees", why, body, edits, image=SIGNED)

    on_e("discriminator-agrees", "the slot is signed with the branch's diversity and its address", 0x1111, [signed_edit])
    on_e("discriminator-other", "another diversity", 0x1111, [e.signed_rebase(place, "fn.l1", 0x2222)], disagrees)
    on_e("discriminator-without-address-diversity", "no address diversity", 0x1111,
         [e.signed_rebase(place, "fn.l1", 0x1111, address=0)], disagrees)
    on_e("discriminator-of-an-unsigned-pointer", "a pointer that is not authenticated", 0x1111, [], disagrees)
    case("discriminator-on-arm64", "4 discriminatorDisagrees", "arm64 is not checked", signed_call(0x1111))
    grecv = [At("isa", ldr(8, 20)), At("slot", ldr(9, 8, 88)), mov(17, 0), movk48(17, 0x3333),
             site(blraa(9, 17), "blraa", dict(receiver_row("Gen", 88, ["grecv"], why="runtimeTable"),
                                              discriminator=0x3333)), RET]
    case("discriminator-of-a-runtime-table", "4 discriminatorDisagrees",
         "Gen without metadata: the stated table is the runtimeClass one, which is not asked",
         {"grecv": grecv}, [e.rebase(("Gen.a", 32), "rodata"), e.rebase(("Gen.a", 88), "fn.s2")], image=SIGNED)

    # ---------------------------------------------------------- §5, each condition broken
    lost = {"recv": NOT_PROVEN}
    case("two-elements-have-the-function", "5.1", "Child's override leads to recv, too",
         edits=[a.rel(("Child.o0", 8), "recv")],
         rows={**lost, "trecv": proven("class", "receiverType", 80, ["fn.r0", "fn.c0"], [("slot", "slot", 80)],
                                       base="Root", exact=False, self=True)})
    case("function-is-an-accessor", "5.2", "another declaration of F", edits=[a.rel("Leaf.accessor", "recv")], rows=lost)
    case("function-is-a-value-witness", "5.2", "another declaration of F", edits=[a.rebase("vwt.point", "recv")], rows=lost)
    case("function-is-a-witness", "5.2", "a witness of a conformance", edits=[a.rebase(("table.full", 8), "recv")],
         rows=lost)
    case("pointer-slot-to-the-function", "5.2", "a pointer slot outside every class table", edits=[a.rebase("spare", "recv")],
         rows=lost)
    case("pointer-slot-to-a-record", "5.2", "a record of f: a mapped word that leads to it",
         edits=[a.rebase("spare", "rec.recv")], rows=lost)
    for name, why, words in (
            ("branch-from-outside", "a B of another function", [b("recv")]),
            ("call-from-outside", "a BL of another function", [bl("recv")]),
            ("conditional-branch-from-outside", "a CBZ of another function", [cbz(0, "recv")]),
            ("adr-of-the-function", "code gives the address", [adr(0, "recv")]),
            ("adr-of-a-record", "code gives the address of a record", [adr(0, "rec.recv")]),
            ("add-in-front-of-adrp", "ADD of a mod 4096 and ADRP of its page, in any order",
             [lo(1, 1, "recv"), adrp(0, "recv")]),
            ("use-of-the-function", "a use of D: a load from the address",
             [adrp(8, "recv"), ldr_w_lo(9, 8, "recv")])):
        case(name, "5.3", why, {"jumper": words}, rows=lost)
    OPEN = ("_$s4Demo4OpenCMn", export(a.offset("Open")))
    two = trie([OPEN, ("_one", export(a.offset("recv"))), ("_two", export(a.offset("recv")))])
    case("two-export-names", "5.4", "the trie has two names at recv", edits=a.trie(two), rows=lost)
    case("one-export-name", "5.4", "one name is allowed", edits=a.trie(trie([OPEN, ("_one", export(a.offset("recv")))])))

    # ---------------------------------------------------------- §6, open reasons
    case("coroutine-slot", "6 7", "a slot that holds no function: record check passes, no candidate is proven",
         {"recv": [At("isa", ldr(8, 20)), At("slot", ldr(9, 8, 120)), ldrsw(10, 9), add(9, 9, 10),
                   site(blr(9), "blr", receiver_row("Root", 120, [], why="candidateUnknown") | {"record": "coroutine"}), RET]})

    def open_root(targets, why):
        return {"recv": receiver_row("Root", 80, targets, why=why), "arecv": receiver_row("Root", 80, targets, why=why),
                "trecv": proven("class", "receiverType", 80, targets, [("slot", "slot", 80)], base="Root", exact=False,
                                why=why, self=True)}

    case("subclass-slot-without-function", "6 candidateUnknown", "Child has a number in the slot",
         edits=a.number(("Child.a", 80), 8), rows=open_root(["fn.r0"], "candidateUnknown"))

    def unsure(srecv):
        """Every base that is not exact, when the hierarchy is not known; earlier reasons stay."""
        return {**open_root(["fn.r0", "fn.c0"], "hierarchyUnknown"),
                "lrecv": receiver_row("Leaf", 88, ["fn.l1"], why="hierarchyUnknown"),
                "orecv": receiver_row("Open", 80, ["orecv"], why="hierarchyUnknown"),
                "srecv": srecv}

    case("table-of-the-family-unknown", "6 candidateUnknown hierarchyUnknown", "Ghost has no metadata",
         edits=[a.rebase(("Ghost.a", 32), "rodata")],
         rows=unsure(receiver_row("Stray", 80, ["srecv"], why="candidateUnknown")))
    STRAY = receiver_row("Stray", 80, ["srecv", "fn.gh"], why="hierarchyUnknown")
    case("broken-chain", "6 hierarchyUnknown", "a class table has chainBroken",
         edits=[a.write("super.Lone", b"\x80")], rows=unsure(STRAY))
    case("outside-superclass-that-is-not-imported", "6 hierarchyUnknown", "a name that is neither imported nor of So",
         edits=[a.write("super.Lone", b"Sx")], rows=unsure(STRAY))
    reference = b"\x02" + struct.pack("<i", a.at["slot.base"] - (a.at["super.Lone"] + 1)) + b"\0"
    case("outside-superclass-that-is-imported", "6", "an imported symbol leaves the hierarchy known",
         edits=[a.write("super.Lone", reference)])
    case("type-record-declined", "6 hierarchyUnknown", "__swift5_types has a declined record", edits=[a.u32("rec.Lone", 0)],
         rows=unsure(STRAY))

    # ---------------------------------------------------------- §6, the export trie
    def names(*found):
        return a.trie(trie([OPEN, *found]))

    ROOT_AT, META_AT = a.offset("Root"), a.offset("Ghost.a")
    exported_root = open_root(["fn.r0", "fn.c0"], "exportedClass")
    exported_stray = {"srecv": receiver_row("Stray", 80, ["srecv", "fn.gh"], why="exportedClass")}
    case("exported-descriptor", "6", "a name at the descriptor of the base", edits=names(("_d", export(ROOT_AT))),
         rows=exported_root)
    case("exported-metadata-of-a-subclass", "6", "a name at the metadata of a class of the family",
         edits=names(("_m", export(META_AT))), rows=exported_stray)
    case("exported-accessor", "6", "a name at the accessor", edits=names(("_a", export(a.offset("acc.Root")))),
         rows=exported_root)
    case("stub-and-resolver", "6", "both offsets are addresses", edits=names(("_s", export(ROOT_AT, 16, 4))),
         rows=exported_root)
    case("resolver-only", "6", "the resolver is an address, too", edits=names(("_s", export(4, 16, ROOT_AT))),
         rows=exported_root)
    case("re-export", "6", "a re-export has no address here",
         edits=names(("_r", uleb(8) + uleb(ROOT_AT) + b"\0")))
    case("absolute-symbol", "6", "kind 2 is no address of the image", edits=names(("_x", export(ROOT_AT, 2))))

    command = a.command(0x80000033)
    where = struct.unpack_from("<II", a.data, command + 8)
    for name, number in (("dyld-info-only", 0x80000022), ("dyld-info", 0x22)):
        case(name, "6", "the trie that this command names at 40 and 44",
             edits=[a.raw(command, struct.pack("<I", number)), a.raw(command + 8, bytes(8)),
                    a.raw(command + 40, struct.pack("<II", *where))])
    open_orecv = {"orecv": receiver_row("Open", 80, ["orecv"])}
    case("empty-trie", "6", "size 0 is a trie without names", edits=[a.raw(command + 12, bytes(4))], rows=open_orecv)

    def declined():
        """Every class is exported and condition 4 fails: no receiver at all."""
        def not_proven(offset):
            return unknown("receiverNotProven", [("isa", "load", 0), ("slot", "slot", offset)])
        rows = {key: not_proven(80) for key in ("recv", "arecv", "orecv", "mrecv", "srecv")}
        rows.update({"lrecv": not_proven(88), "grecv": not_proven(88),
                     "trecv": unknown("receiverNotProven", [("slot", "slot", 80)])})
        return rows

    def bad(name, why, blob, size=None):
        case(name, "6 declined", why, edits=a.trie(blob, size), rows=declined())

    # A root with two children that are one node.
    bad("node-reached-twice", "two edges to one node", b"\0\x02a\0\x08b\0\x08" + b"\0\0")
    bad("uleb-past-the-end", "the number of a child's offset runs past the trie", b"\0\x01a\0\x80")
    bad("label-without-end", "no zero byte", b"\0\x01abc")
    bad("export-past-its-size", "the offset is longer than the stated size", b"\x02\x00\x80\x01\x00")
    bad("trie-outside-the-file", "the size passes the file", b"\0\0", 0x100000)
    case("command-shorter-than-its-fields", "6 declined", "the first trie command has 16 bytes, LC_DYLD_INFO needs 48",
         edits=[a.raw(a.command(0x29), struct.pack("<I", 0x22))], rows=declined())
    case("no-trie-command", "6 declined", "without a command every class is exported",
         edits=[a.raw(command, struct.pack("<I", 0x2A))], rows=declined())

    # ---------------------------------------------------------- §7
    case("self-after-a-move", "7", "x20 holds the object that the table was taken from",
         {"probe": [bl("acc.Root"), bl("stub.alloc"), mov(20, 0), At("isa", ldr(8, 0)), At("slot", ldr(9, 8, 80)),
                    site(blr(9), "blr", of("allocation", ["fn.r0"], self=True)), RET]})
    PLAIN_CALL = unknown("noTable")
    TESTED = unknown("noTable", errorTested=True)

    def each(row, form="blr"):
        return site(blr(19), form, row)

    case("error-cleared", "7", "x21 holds zero, by a move and by MOVZ; a call loses it",
         {"probe": [mov(19, 1), mov(21, XZR), each(unknown("noTable", errorCleared=True)), each(PLAIN_CALL), movz(21),
                    each(unknown("noTable", errorCleared=True)), RET]})
    case("error-tested", "7", "CBZ or CBNZ of x21 behind the call in its block, with no call or write of x21 between",
         {"probe": [mov(19, 1),
                    each(TESTED), cbnz(21, "a"), At("a", each(TESTED)), NOP, cbz(21, "b"),
                    At("b", each(PLAIN_CALL)), cbnz_w(21, "c"),
                    At("c", each(PLAIN_CALL)), cbnz(22, "d"),
                    At("d", each(PLAIN_CALL)), mov(21, 1), cbnz(21, "e"),
                    At("e", each(PLAIN_CALL)), bl("stub.retain"), cbnz(21, "f"),
                    At("f", cbz(0, "g")), each(PLAIN_CALL), At("g", cbnz(21, "h")),
                    At("h", site(blraaz(19), "blraaz", TESTED)), cbnz(21, "i"), At("i", RET)]})
    case("error-of-a-jump", "7", "a BR form is never errorTested",
         {"probe": [At("t", ldr(19, 0)), site(br(19), "br", unknown("untypedTable", [("t", "slot", 0)], tailCall=True)),
                    cbnz(21, "next"), At("next", RET)]})
    case("async-method", "7", "a jump through the record of an async slot",
         {"recv": [At("isa", ldr(8, 20)), At("slot", ldr(9, 8, 112)), ldrsw(10, 9), add(9, 9, 10),
                   site(br(9), "br", receiver_row("Root", 112, ["arecv"]) | {"record": "async", "tailCall": True}), RET]})

    # ---------------------------------------------------------- readings at the edges
    def pair_signed(base, t1, t2, n):
        return base | t2 << 10 | n << 5 | t1

    edges, index = [mov(23, 0)], 0

    def relative_form(*words, gives=True, offset_word=False):
        nonlocal index
        name = f"e{index}"
        index += 1
        row = record_row(name, 8 * index, "coroutine") if gives else unknown("untracked")
        edges.extend([At(name, ldr(19, 23, 8 * index)), *words,
                      add(9, 19, 10) if offset_word else add_sxtw(9, 19, 10), site(blr(9), "blr", row)])

    relative_form(0xB8400000 | 19 << 5 | 10)  # LDUR W10
    relative_form(0x88DFFC00 | 19 << 5 | 10)  # LDAR W10
    relative_form(0xB8400800 | 19 << 5 | 10)  # LDTR W10
    relative_form(0xB8800000 | 19 << 5 | 10, offset_word=True)  # LDURSW X10
    relative_form(pair_signed(0x69400000, 10, 12, 19), gives=False)  # LDPSW
    relative_form(pair_signed(0x68C00000, 10, 12, 19), gives=False)  # LDPSW, post-indexed by 0
    relative_form(0xB8800800 | 19 << 5 | 10, gives=False, offset_word=True)  # LDTRSW
    relative_form(0x99800000 | 19 << 5 | 10, gives=False, offset_word=True)  # LDAPURSW
    case("loads-of-32-bits", "3 4", "LDUR, LDAR, LDTR give half(t), LDURSW offset(t); the other sign-extending loads nothing",
         {"probe": edges + [RET]})

    cleared, kept = unknown("noTable", errorCleared=True), unknown("noTable")
    words = [mov(19, 1)]
    for word, row in ((movz(21), cleared), (0x52800015, kept), (mov(21, XZR), cleared), (0x2A1F03F5, kept),
                      (0xD2A00015, kept)):
        words += [word, site(blr(19), "blr", row), mov(21, 2)]
    case("zero-is-of-64-bits", "3 7", "MOVZ X21 and the move from XZR; not their 32-bit forms, not a shifted MOVZ",
         {"probe": words + [RET]})

    words = [mov(23, 0)]
    for number, (first, second) in enumerate((
            (ldrsw(10, 19), add(9, 19, 10) | 1 << 10), (ldrsw(10, 19), add(9, 19, 10) | 1 << 22),
            (ldr_w(10, 19), add_sxtw(9, 19, 10) | 1 << 10))):
        words += [ldr(19, 23, 8), first, second, site(blr(9), "blr", unknown("untracked"))]
    words += [*MASKED, ldr(9, 23), and_(9, 9, 8) | 1 << 22, ldr(10, 9, 80), site(blr(10), "blr", unknown("untracked"))]
    case("shifted-operands", "3", "LSL #1 and LSR #0 are not the unshifted form", {"probe": words + [RET]})

    case("branch-on-a-page", "4", "page(v) alone is no table and no constant target",
         {"probe": [adrp(19, "fn.r0"), site(blr(19), "blr", unknown("noTable")), RET]})

    refused = [mov(19, 1), site(blr(19), "blr", kept), 0xDAC14BE0 | 9, cbnz(21, "next"), At("next", RET)]
    case("error-test-behind-a-refused-word", "7", "a refused word ends the search", {"probe": refused})
    case("error-test-behind-data", "7", "a data word ends the search",
         {"probe": [mov(19, 1), site(blr(19), "blr", kept), NOP, cbnz(21, "next"), At("next", RET)]},
         [a.raw(a.data_entry, struct.pack("<IHH", a.offset("probe") + 8, 4, 1))])

    def of_self(rows):
        return {"probe": [*rows, RET]}

    case("allocation-of-a-struct", "3 callees", "swift_allocObject of a struct gives nothing",
         of_self([bl("acc.Box"), bl("stub.alloc"), ldr(8, 0), site(blr(8), "blr", unknown("untracked"))]))
    case("allocation-of-a-struct-of-another-image", "3 callees", "a symbol that ends in VMa",
         of_self([bl("stub.structMa"), bl("stub.alloc"), ldr(8, 0), site(blr(8), "blr", unknown("untracked"))]))
    case("allocation-of-a-class-of-another-image", "3 callees 4 6", "a symbol that ends in CMa",
         allocated(bl("stub.classMa"), row=proven(
             "class", "allocation", 80, [], [("isa", "isa", 0), ("slot", "slot", 80)], symbol=CLASS_MA, exact=True,
             why="outsideImage")))
    case("accessor-of-two-types", "3 callees", "Leaf's descriptor names Root's accessor: it gives no term",
         after([bl("acc.Root")], unknown("untracked")), [a.rel("Leaf.accessor", "acc.Root")])

    for name, why, words in (
            ("value-witness-of-a-receiver-type", "the type is known to the rule of the class, not to this one",
             [At("vwt", ldur(8, 20, -8))]),):
        case(name, "4 5", why, {"trecv": [*words, At("slot", ldr(9, 8, 8)), site(blr(9), "blr", value(
            "metadata", [], why="baseUnknown")), RET]})
    case("value-witness-of-a-new-object", "4 5", "an isa that allocation proves is no metadata(T): notStated",
         {"probe": [bl("acc.Root"), bl("stub.alloc"), At("isa", ldr(8, 0)), At("vwt", ldur(8, 8, -8)),
                    At("slot", ldr(9, 8, 8)), site(blr(9), "blr", value(
                        "metadata", [], [("isa", "load", 0), ("vwt", "valueWitnessTable", -8), ("slot", "slot", 8)],
                        why="baseUnknown")), RET]})

    arm64e = a.raw(8, struct.pack("<I", 2))
    unsigned = unknown("discriminatorDisagrees", [("slot", "slot", 88)], discriminator=0x1111)
    call = signed_call(0x1111)
    call["probe"][-2] = site(blraa(9, 17), "blraa", unsigned)
    case("discriminator-in-a-chain-of-another-format", "4 discriminatorDisagrees",
         "an arm64e image with format 6 chains: no word is authenticated", call, [arm64e])
    bind = 1 << 63 | a.old(("Leaf.a", 88)) & 0xFFF << 51 | 1 << 48 | 0x1111 << 32 | a.imports.index(IMPL)
    case("discriminator-bits-in-a-chain-of-another-format", "4 discriminatorDisagrees",
         "a bind of format 6 with the bits of an authenticated word; Leaf's slot is an import now",
         call, [arm64e, a.write(("Leaf.a", 88), struct.pack("<Q", bind))],
         rows={"lrecv": receiver_row("Leaf", 88, [IMPL[1:]], why="outsideImage")})

    # ---------------------------------------------------------- accounting
    offset = a.offset("probe")
    case("data-is-no-site", "1", "a data word is no instruction; the word in front of the functions is counted",
         {"probe": [NOP, RET]}, [a.raw(a.data_entry, struct.pack("<IHH", offset, 4, 1))])
    case("data-outside-functions", "1 8", "the word in front of the first function is data",
         edits=[a.raw(a.data_entry, struct.pack("<IHH", a.offset("preamble"), 4, 1))], outside=0)

    # ---------------------------------------------------------- refusals of the image
    build = a.command(0x32)
    for name, edit, code in (
            ("not-mach-o", [a.raw(0, bytes(4))], "notMachO64"),
            ("another-cpu", [a.raw(4, struct.pack("<I", 0x01000007))], "unsupportedCPU"),
            ("another-file-type", [a.raw(12, struct.pack("<I", 1))], "unsupportedFileType"),
            ("too-many-commands", [a.raw(16, struct.pack("<I", 1000))], "malformedLoadCommands"),
            ("segment-past-the-file", [a.raw(a.segment("__DATA") + 48, struct.pack("<Q", 1 << 32))], "malformedSegment"),
            ("encrypted", [a.raw(build, struct.pack("<IIIII", 0x2C, 24, 0, 0, 1))], "encryptedImage")):
        case(name, "0 refusal", "as the metadata reader refuses it", edits=edit, refusal=code)

    # ---------------------------------------------------------- §5, condition 3 and 4; §3 and §6
    case("address-kept-over-a-call", "5.3",
         "the uses of D's own flow: D keeps x22 over the call, so the 32-bit load from it names recv",
         {"jumper": [adrp(22, "recv"), site(blr(1), "blr", unknown("noTable")), ldr_w_lo(0, 22, "recv"), RET]},
         rows={"recv": NOT_PROVEN})

    # __stubs as a plain code section: its words are code words, and the br of each of the 8 stubs is in no function.
    plain_code = [a.raw(a.section_header("__TEXT", "__stubs") + 64, struct.pack("<I", PURE))]
    jump = b("recv")(a.at["stub.retain"], a.at)
    case("branch-in-a-code-section-outside-text", "5.3", "a B to recv in a code section that is not __text",
         edits=[*plain_code, a.u32("stub.retain", jump)], rows={"recv": NOT_PROVEN}, outside=9)
    other = a.section_header("__TEXT", "__gcc_except_tab")
    stubs_range = bytes(a.data[a.section_header("__TEXT", "__stubs") + 32:][:20])  # address, size, offset
    case("code-words-once-in-overlapping-sections", "5 8", "two code sections with one range: each word counts once",
         edits=[*plain_code, a.raw(other + 32, stubs_range), a.raw(other + 64, struct.pack("<I", PURE))], outside=9)
    case("code-section-past-its-segment", "5 8", "a section longer than the mapped segment: its mapped words count",
         edits=[*plain_code, a.raw(a.section_header("__TEXT", "__stubs") + 40, struct.pack("<Q", 1 << 24))], outside=9)

    case("call-through-a-relative-address", "3 4 7", "code of an address is no load: noTable, and still a record",
         {"probe": [adr(8, "plain.word"), ldrsw(9, 8), add(8, 8, 9),
                    site(blr(8), "blr", unknown("noTable", record="coroutine")), RET]})

    case("value-witness-with-the-type-of-a-second-call", "4 6 5.3",
         "two calls of acc.Box give one term: the table is from the first, x1 from the second",
         witnessed([bl("acc.Box"), mov(19, 0), bl("acc.Box"), mov(1, 0), mov(0, 19)],
                   value("metadata", ["fn.x1"], base="Box", exact=True, why="runtimeTable",
                         conventionReason="typeNotPassed")))
    case("value-witness-of-a-generic-struct-without-proven-table", "4 6 candidateUnknown",
         "no stated table, so no candidate and no table that is made at run time",
         witnessed([bl("acc.Box")], value("metadata", [], base="Box", exact=True, why="candidateUnknown")),
         [a.number(("vwt.box", 8), 8)])

    recv = a.offset("recv")
    case("stub-and-resolver-at-one-address", "5.4", "one name whose stub and resolver are recv is one name",
         edits=a.trie(trie([OPEN, ("_one", export(recv, 16, recv))])))
    command = a.command(0x80000033)
    case("empty-trie-outside-the-file", "6 declined", "size 0, but the offset is past the file",
         edits=[a.raw(command + 8, struct.pack("<II", 1 << 24, 0))], rows=declined())

    case("accessor-that-is-a-runtime-stub", "3 callees", "a stub is no accessor, whatever a descriptor names",
         after([bl("stub.witness")], proven("protocolWitness", "runtime", 80, [], [("slot", "slot", 80)],
                                            why="runtimeTable")),
         [a.rel("Root.accessor", "stub.witness")])


build_cases()
# The cases of version 2: table jumps, tail calls, value witnesses and generic arguments.
load("swift_slot_calls_cases_v2", HERE / "cases_v2.py").build(globals())
load("swift_slot_calls_cases_v3", HERE / "cases_v3.py").build(globals())
load("swift_slot_calls_cases_v5", HERE / "cases_v5.py").build(globals())
load("swift_slot_calls_cases_v6", HERE / "cases_v6.py").build(globals())
load("swift_slot_calls_cases_v7", HERE / "cases_v7.py").build(globals())
load("swift_slot_calls_cases_v8", HERE / "cases_v8.py").build(globals())
load("swift_slot_calls_cases_v9", HERE / "cases_v9.py").build(globals())
load("swift_slot_calls_cases_v10", HERE / "cases_v10.py").build(globals())
load("swift_slot_calls_cases_v11", HERE / "cases_v11.py").build(globals())
load("swift_slot_calls_cases_v12", HERE / "cases_v12.py").build(globals())
load("swift_slot_calls_cases_v13", HERE / "cases_v13.py").build(globals())
load("swift_slot_calls_cases_v14", HERE / "cases_v14.py").build(globals())
load("swift_slot_calls_cases_v15", HERE / "cases_v15.py").build(globals())
load("swift_slot_calls_cases_v17", HERE / "cases_v17.py").build(globals())
load("swift_slot_calls_cases_v18", HERE / "cases_v18.py").build(globals())
load("swift_slot_calls_cases_v19", HERE / "cases_v19.py").build(globals())
load("swift_slot_calls_cases_v20", HERE / "cases_v20.py").build(globals())
load("swift_slot_calls_cases_v21", HERE / "cases_v21.py").build(globals())
load("swift_slot_calls_cases_v22", HERE / "cases_v22.py").build(globals())
load("swift_slot_calls_cases_v23", HERE / "cases_v23.py").build(globals())
load("swift_slot_calls_cases_v24", HERE / "cases_v24.py").build(globals())
load("swift_slot_calls_cases_loaded_pairs", HERE / "cases_loaded_pairs.py").build(globals())
load("swift_slot_calls_cases_v26", HERE / "cases_v26.py").build(globals())


def files():
    lines = ['{"kind":"airs.swift-slot-calls-cases","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(document(said(name, base_rows(a)), a.outside), sort_keys=True, separators=(',', ':'))},"
              for name, a in IMAGES.items()]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":[')
    lines += [json.dumps(made, sort_keys=True, separators=(",", ":")) + "," for made in CASES]
    lines[-1] = lines[-1][:-1] + "]}"
    made = {f"images/{name}.macho": bytes(a.data) for name, a in IMAGES.items()}
    made["cases.json"] = ("\n".join(lines) + "\n").encode()
    return made


# ------------------------------------------------------------------ digests (needs the reference reader)

ROWS = 24  # changed copies for each image


def reader_of_the_slot_calls():
    """The reference reader, under the name that the metadata script calls."""
    found = load("swift_slot_calls_reference", HERE.parents[1] / "scripts/swift_slot_calls_reference.py")
    if not hasattr(found, "read_image"):
        found.read_image = found.read_slot_calls
    return found


def metadata_script():
    return load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")


def code_words(data: bytes, document: dict) -> list[int]:
    """File offsets of each site and of the eight words in front of it: the words that decide its row."""
    position = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, position)
        if command == 0x19 and data[position + 8:position + 24].rstrip(b"\0") == b"__TEXT":
            base = struct.unpack_from("<Q", data, position + 24)[0]
            break
        position += size
    return sorted({int(call["address"], 16) - base - 4 * back for call in document["calls"] for back in range(9)})


def changed_rows(name: str) -> list:
    """The changed copies of one image: of its load commands, fixups, records and the code at its sites."""
    M, reader = metadata_script(), reader_of_the_slot_calls()
    data = (HERE / "images" / f"{name}.macho").read_bytes()
    sites = code_words(data, reader.read_image(data))
    # An image whose functions only return has no site.
    return M.changed_copies(reader, name, data, M.interesting(data) + ([sites] * 6 if sites else []), ROWS)


def digests():
    M = metadata_script()
    reader = reader_of_the_slot_calls()
    names = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    lines = ['{"kind":"airs.swift-slot-calls-digests","schemaVersion":1,', '"images":{']
    images = {name: (HERE / "images" / f"{name}.macho").read_bytes() for name in names}
    lines += [f"{json.dumps(name)}:{json.dumps(M.outcome(reader, images[name])[0])}," for name in names]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":{')
    for made in CASES:
        result = M.outcome(reader, M.changed(images[made["image"]], made["edits"]))[0]
        lines.append(f"{json.dumps(made['name'])}:{json.dumps(result)},")
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"changed":[')

    # One process for each image: the copies of an image do not depend on those of another.
    def rows(name):
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--changed", name]
        return json.loads(subprocess.run(command, check=True, capture_output=True).stdout)

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for found in pool.map(rows, names):
            lines += [json.dumps(row, separators=(",", ":")) + "," for row in found]
    lines[-1] = lines[-1][:-1] + "]}"
    return ("\n".join(lines) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--changed"]:
        json.dump(changed_rows(sys.argv[2]), sys.stdout)
    elif sys.argv[1:] == ["--digests"]:
        (HERE / "digests.json").write_bytes(digests())
    else:
        for name, data in files().items():
            (HERE / name).parent.mkdir(exist_ok=True)
            (HERE / name).write_bytes(data)
        print(f"{len(CASES)} cases")
