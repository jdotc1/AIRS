#!/usr/bin/env python3
"""Write cases.json and the hand-made image of the static data reader. Needs no tool.

The image is assembled word by word, and what the contract says about it is written out here:
the proven records, the facts by which addresses are reached and the reasons of the rest.
Each case changes the image and states the same for the changed one. From these statements
the rows of a document follow by arithmetic alone (order, the uses that fall into a record,
unclaimed ranges, counts). No reader is run.

    python3 cases.py
"""
from __future__ import annotations

import copy
import importlib.util
import json
import multiprocessing
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


B = load("swift_metadata_image_builder", HERE.parent / "swift-runtime-metadata" / "image_builder.py")
NAME = "synthetic-static"
GET = "_swift_getTypeByMangledNameInContext2"
GET_STATE = "_swift_getTypeByMangledNameInContextInMetadataState"


# ------------------------------------------------------------------ instruction words


def adr(d, target, pc):
    delta = target - pc
    return 0x10000000 | (delta & 3) << 29 | (delta >> 2 & 0x7FFFF) << 5 | d


def adrp(d, target, pc):
    delta = (target >> 12) - (pc >> 12)
    return 0x90000000 | (delta & 3) << 29 | (delta >> 2 & 0x7FFFF) << 5 | d


def add(d, n, immediate):
    return 0x91000000 | immediate << 10 | n << 5 | d


def mov(d, m):
    return 0xAA0003E0 | m << 16 | d


def ldr(t, n, offset=0):
    return 0xF9400000 | offset // 8 << 10 | n << 5 | t


def str_(t, n, offset=0):
    return 0xF9000000 | offset // 8 << 10 | n << 5 | t


def add_sxtw(d, n, m):
    return 0x8B20C000 | m << 16 | n << 5 | d


def asr32(d, n):
    return 0x9360FC00 | n << 5 | d


def jump(base, target, pc):
    return base | (target - pc) // 4 & 0x3FFFFFF


def when(base, t, target, pc):
    return base | ((target - pc) // 4 & 0x7FFFF) << 5 | t


def bl(target):
    return lambda pc, at: jump(0x94000000, at[target], pc)


def b(target):
    return lambda pc, at: jump(0x14000000, at[target], pc)


def cbz(t, target):
    return lambda pc, at: when(0xB4000000, t, at[target], pc)


def cbnz(t, target):
    return lambda pc, at: when(0xB5000000, t, at[target], pc)


def address(d, target):
    return lambda pc, at: adr(d, at[target], pc)


NOP, RET, BR16, REFUSED = 0xD503201F, 0xD65F03C0, 0xD61F0200, 0xFFFFFFFF
SUB_SP32, ADD_SP32 = 0xD10083FF, 0x910083FF
# The frame of the optimised helper: x29 and x30, then x20 and x19.
ENTER = [0xA9BE7BFD, 0xA9014FF4]
LEAVE = [0xA9414FF4, 0xA8C27BFD, RET]


def lookup_helper(stub):
    """The optimised form: cell in x0, reference in x1; longer than a short function."""
    return ENTER + [mov(19, 0), ldr(8, 1), add_sxtw(0, 1, 8), asr32(1, 8), bl(stub), str_(0, 19)] + [NOP] * 6 + LEAVE


def unoptimised_helper(stub):
    """The -Onone form: both arguments go through stack slots; the metadata state is the first argument."""
    return ([SUB_SP32, str_(0, 31, 8), str_(1, 31, 16), ldr(8, 31, 16), ldr(9, 8), ldr(8, 31, 16), add_sxtw(1, 8, 9),
             asr32(2, 9), bl(stub), ldr(8, 31, 8), str_(0, 8)] + [NOP] * 4 + [ADD_SP32, RET])


def call(helper, cell, reference, x=0, y=1):
    return [address(x, cell), address(y, reference), (f"{helper}@{cell}", bl(helper))]


# Each function: a list of words. A word is a number, a function of (address, labels), or (label, word).
FUNCTIONS = {
    "main": [lambda pc, at: adrp(0, at["cellA"], pc), ("main.a", lambda pc, at: add(0, 0, at["cellA"] & 0xFFF)),
             lambda pc, at: adrp(1, at["refA"], pc), ("main.b", lambda pc, at: add(1, 1, at["refA"] & 0xFFF)),
             ("main.c", bl("helper")),
             ("main.d", address(0, "cellB")), ("main.e", address(1, "refB")), ("main.f", bl("helper")), RET],
    "helper": lookup_helper("stub.get"),
    "plain": unoptimised_helper("stub.state"),
    "usePlain": [("usePlain.a", address(0, "cellO")), ("usePlain.b", address(1, "refA")), ("usePlain.c", bl("plain")), RET],
    "pass": [mov(0, 2), mov(1, 3), ("pass.b", b("helper"))],
    "passTwice": [mov(2, 5), mov(3, 6), ("passTwice.b", b("pass"))],
    "usePass": [("usePass.a", address(5, "cellQ")), ("usePass.b", address(6, "refA")), ("usePass.c", bl("passTwice")), RET],
    "give": [("give.a", address(1, "refA")), RET],
    "useGive": [bl("give"), ("useGive.a", address(0, "cellS")), ("useGive.b", bl("helper")), RET],
    "leaf": [RET],
    "outlined": [mov(19, 0), bl("leaf"), ("outlined.b", bl("leaf")), RET],
    "useOutlined": [("useOutlined.a", address(19, "cellE")), ("useOutlined.b", address(0, "cellE")), bl("outlined"),
                    mov(0, 19), ("useOutlined.c", address(1, "refA")), ("useOutlined.d", bl("helper")), RET],
    "agree": [cbz(3, "agree.L"), ("agree.a", address(1, "refA")), b("agree.M"),
              ("agree.L", ("agree.b", address(1, "refA"))), ("agree.M", ("agree.c", address(0, "cellJ"))),
              ("agree.d", bl("helper")), RET],
    "differ": [cbz(3, "differ.L"), ("differ.a", address(1, "refA")), b("differ.M"),
               ("differ.L", ("differ.b", address(1, "refB"))), ("differ.M", ("differ.c", address(0, "cellK"))),
               ("differ.d", bl("helper")), RET],
    "table": [BR16, ("table.a", address(0, "cellN")), ("table.b", address(1, "refA")), ("table.c", bl("helper")), RET],
    "loop": [("loop.a", address(20, "refA")), ("loop.L", mov(1, 20)), ("loop.b", address(0, "cellL")),
             ("loop.c", bl("helper")), ("loop.n", NOP), cbnz(0, "loop.L"), RET],
    "spill": [SUB_SP32, ("spill.a", address(8, "refA")), str_(8, 31, 8), ("spill.n", NOP), ldr(1, 31, 8),
              ("spill.b", address(0, "cellT")), ("spill.c", bl("helper")), ADD_SP32, RET],
    "data": [("data.a", address(0, "cellD")), ("data.b", address(1, "refA")), ("data.w", NOP),
             ("data.c", bl("helper")), RET],
    "refused": [("refused.a", address(0, "cellR")), ("refused.b", address(1, "refA")), ("refused.w", NOP),
                ("refused.c", bl("helper")), RET],
    "twice": [("twice.a", address(0, "cellX")), ("twice.b", address(1, "refA")), ("twice.c", bl("helper")),
              ("twice.d", address(0, "cellX")), ("twice.e", address(1, "refB")), ("twice.f", bl("helper")), RET],
    "nonzero": call("helper", "cellY", "refA") + [RET],
    "short": call("helper", "cellZ", "refBad") + [RET],
    "constant": call("helper", "cellRO", "refA") + [RET],
    "nothing": lookup_helper("stub.nothing"),
    "useNothing": call("nothing", "cellM", "refA") + [RET],
    "tour": [("tour.unterminated", address(8, "refUnterminated")), ("tour.outside", address(8, "refOutside")),
             ("tour.indirect", address(8, "refIndirect")), ("tour.null", address(8, "refNull")),
             ("tour.control", address(8, "refControl")), ("tour.import", address(8, "refImport")),
             ("tour.self", address(8, "self")), ("tour.wrong", address(8, "selfWrong")),
             address(10, "refA"), ("tour.moved", add(10, 10, 4)),
             lambda pc, at: adrp(9, at["slot.int"], pc), ("tour.slot", lambda pc, at: ldr(9, 9, at["slot.int"] & 0xFFF)),
             ("tour.code", address(11, "main")), RET],
}
# The facts of a call whose label is made by `call`.
for name, entry in (("nonzero", "nonzero"), ("short", "short"), ("constant", "constant"), ("useNothing", "useNothing")):
    FUNCTIONS[name][0] = (f"{entry}.a", FUNCTIONS[name][0])
    FUNCTIONS[name][1] = (f"{entry}.b", FUNCTIONS[name][1])
    FUNCTIONS[name][2] = (f"{entry}.c", FUNCTIONS[name][2][1])
# tour.a10 is the ADR in front of the move.
FUNCTIONS["tour"][8] = ("tour.a10", FUNCTIONS["tour"][8])


# ------------------------------------------------------------------ the image


class Image(B.Image):
    """With room for two more load commands."""

    def _commands_size(self, used):
        return super()._commands_size(used) + 32

    def _header(self, used, extent, placed, commands_size, fixups_size):
        header = bytearray(super()._header(used, extent, placed, commands_size - 32, fixups_size))
        count, size = struct.unpack_from("<II", header, 16)
        struct.pack_into("<II", header, 16, count + 2, size + 32)
        for command in (0x26, 0x29):
            header += struct.pack("<IIII", command, 16, 0, 0)
        return bytes(header)


def uleb(value):
    out = bytearray()
    while True:
        out.append(value & 0x7F | (0x80 if value > 0x7F else 0))
        value >>= 7
        if not value:
            return bytes(out)


def walk(words):
    """The words of one function as (labels, word)."""
    for item in words:
        labels = []
        while isinstance(item, tuple):
            labels.append(item[0])
            item = item[1]
        yield labels, item


def layout(at):
    """The image with every word encoded against the addresses `at`, which are all zero on the first pass."""
    image = Image()
    text = image.section("__TEXT", "__text", 4)
    for name, words in FUNCTIONS.items():
        text.label(name)
        for labels, word in walk(words):
            for label in labels:
                if label != name:
                    text.label(label)
            pc = at.get("main", 0) + len(text.data)
            text.u32(word if isinstance(word, int) else word(pc, at) if at else 0)
    text.label("code.end")

    def stub(section, label, slot, authenticated):
        section.label(label)
        if not at:
            section.raw(bytes(16 if authenticated else 12))
            return
        here = at[label]
        low = at[slot] & 0xFFF
        if authenticated:
            section.u32(adrp(17, at[slot], here), add(17, 17, low), ldr(16, 17), 0xD71F0A11)
        else:
            section.u32(adrp(16, at[slot], here), ldr(16, 16, low), 0xD61F0200)

    plain = image.section("__TEXT", "__stubs", 4)
    stub(plain, "stub.get", "slot.get", False)
    stub(plain, "stub.nothing", "slot.empty", False)
    stub(image.section("__TEXT", "__auth_stubs", 16), "stub.state", "slot.state", True)

    const = image.section("__TEXT", "__const")
    const.label("module").u32(0).rel(None).rel("module.name")
    const.label("module.name").text("Demo").align(4)
    const.label("point").u32(0x51).rel("module").rel("point.name").rel(None).rel(None).u32(0, 0)
    const.label("point.name").text("Point").align(8)
    for label, target, add_, length in (
            ("refA", "si", 0, 2), ("refB", "symbolic", 0, 5), ("refBad", "ss", 0, 3), ("refPointer", "sd", 0, 2),
            ("refUnterminated", "tail", 0, 2), ("refOutside", "module.name", 0, 4), ("refIndirect", "indirect", 0, 5),
            ("refNull", "null", 0, 5), ("refControl", "control", 0, 5), ("refImport", "import", 0, 5)):
        const.label(label).rel(target, add_).u32(length)

    names = image.section("__TEXT", "__swift5_typeref", 2)
    names.label("si").text("Si")
    names.label("ss").text("SS")
    names.label("sd").text("Sd")
    names.label("source").text("AB")
    names.label("symbolic").mangled((1, "point"))
    names.label("indirect").mangled((2, "slot.point"))
    names.label("null").u8(1).u32(0).u8(0)
    names.label("control").mangled((3, "point"))
    names.label("import").mangled((2, "slot.int"))
    names.label("tail").raw(b"Sb\0\0")   # the section ends before the zero

    captures = image.section("__TEXT", "__swift5_capture", 4)
    captures.label("captures").u32(1, 1, 0).rel("ss").rel("sd").rel("source")
    captures.label("second").u32(0, 1, 3).rel("ss").rel(None)
    captures.label("third").u32(1, 0, 0).rel("module.name")
    captures.label("fourth").u32(100, 0, 0)

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.get").bind(GET)
    got.label("slot.state").bind(GET_STATE)
    got.label("slot.point").rebase("point")
    got.label("slot.int").bind("_$sSiMn")
    got.label("slot.pointer").rebase("refPointer")
    constant = image.section("__DATA_CONST", "__const")
    constant.label("cellRO").u64(0)

    data = image.section("__DATA", "__data")
    for label in ("cellB", "cellO", "cellQ", "cellS", "cellE", "cellJ", "cellK", "cellN", "cellL", "cellT", "cellD",
                  "cellR", "cellX", "cellZ", "cellM"):
        data.label(label).u64(0)
    data.label("cellY").u64(5)
    data.label("slot.empty").u64(0)
    data.label("self").rel("sd").u32(-2 & 0xFFFFFFFF)
    data.label("selfWrong").rel("sd").u32(2)
    bss = image.section("__DATA", "__bss", B.PAGE)
    bss.label("cellA").u64(0)
    return image


def commands(data):
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        number, size = struct.unpack_from("<II", data, at)
        yield at, number
        at += size


def command(data, number):
    return next(at for at, found in commands(data) if found == number)


def segment(data, name):
    return next(at for at, number in commands(data) if number == 0x19 and data[at + 8:at + 24].rstrip(b"\0") == name.encode())


def header_of(data, segment_name, section):
    start = segment(data, segment_name)
    for index in range(struct.unpack_from("<I", data, start + 64)[0]):
        at = start + 72 + 80 * index
        if data[at:at + 16].rstrip(b"\0") == section.encode():
            return at
    raise KeyError(section)


def assemble():
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data = built.addresses, bytearray(built.data)
    for section, stride in (("__stubs", 12), ("__auth_stubs", 16)):
        header = header_of(data, "__TEXT", section)
        struct.pack_into("<I", data, header + 64, 8)
        struct.pack_into("<I", data, header + 72, stride)
    header = header_of(data, "__TEXT", "__swift5_typeref")
    struct.pack_into("<Q", data, header + 40, struct.unpack_from("<Q", data, header + 40)[0] - 2)
    # __bss: no file bytes, past the file-backed part of its segment.
    header = header_of(data, "__DATA", "__bss")
    struct.pack_into("<I", data, header + 48, 0)
    struct.pack_into("<I", data, header + 64, 1)
    struct.pack_into("<Q", data, segment(data, "__DATA") + 48, B.PAGE)

    starts, previous = bytearray(), B.BASE
    for name in FUNCTIONS:
        starts += uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    entry = struct.pack("<IHH", at["data.w"] - B.BASE, 4, 1)
    for number, blob in ((0x26, bytes(starts)), (0x29, entry)):
        struct.pack_into("<II", data, command(data, number) + 8, len(data), len(blob))
        data += blob
    linkedit = segment(data, "__LINKEDIT")
    size = len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0]
    struct.pack_into("<Q", data, linkedit + 48, size)
    offsets = {label: value for label, value in built.offsets.items()}
    return bytes(data), at, offsets


DATA, AT, OFFSET = assemble()


# ------------------------------------------------------------------ what the contract says


def place(label):
    """An address: a label, or (label, offset)."""
    return AT[label[0]] + label[1] if isinstance(label, tuple) else AT[label]


TEXT_NAMES = {"mangled": "_____"}
POINT = {"address": hex(AT["point"]), "form": "direct", "kind": "struct", "name": "Demo.Point"}


def type_name(mangled, text=None, references=None, declined=None):
    made = {"mangled": mangled}
    for key, value in (("text", text), ("references", references), ("declined", declined)):
        if value:
            made[key] = value
    return made


def reference(offset, role, target=None, **more):
    """A reference of a record: (offset, keys, the label that it reaches)."""
    keys = {"offset": offset, "width": 4, "form": "relative", "role": role, **more}
    return (offset, keys, target)


def name_of(target, role="name", offset=0):
    return reference(offset, role, target, address=hex(AT[target]), targetKind="data")


def symbolic(control, target=None, **more):
    return reference(1, "symbolic", target, control=control, **more)


def record(kind, size, references=(), proof=(), **more):
    return {"kind": kind, "size": size, "references": list(references), "proof": list(proof), "more": more}


def base_model():
    point = hex(AT["point"])
    proven = {
        "refA": record("typeNameReference", 8, [name_of("si")], ["si"]),
        "refB": record("typeNameReference", 8, [name_of("symbolic")], ["symbolic"]),
        "refPointer": record("typeNameReference", 8, [name_of("sd")], ["sd"]),
        "refIndirect": record("typeNameReference", 8, [name_of("indirect")], ["indirect"]),
        "refNull": record("typeNameReference", 8, [name_of("null")], ["null"]),
        "refControl": record("typeNameReference", 8, [name_of("control")], ["control"]),
        "refImport": record("typeNameReference", 8, [name_of("import")], ["import"]),
        "si": record("typeName", 3, name=type_name("Si", "Swift.Int")),
        "ss": record("typeName", 3, name=type_name("SS", "Swift.String")),
        "sd": record("typeName", 3, name=type_name("Sd", "Swift.Double")),
        "source": record("metadataSource", 3, text="AB"),
        "symbolic": record("typeName", 6, [symbolic(1, "point", address=point, targetKind="typeDescriptor")],
                           name=type_name("_____", "Demo.Point", [POINT])),
        "indirect": record("typeName", 6, [symbolic(2, "point", address=point, targetKind="typeDescriptor",
                                                    slot=hex(AT["slot.point"]), indirect=True)],
                           name=type_name("_____", "Demo.Point", [{**POINT, "form": "indirect"}])),
        "null": record("typeName", 6, [symbolic(1, declined="nullReference")],
                       name=type_name("_____", references=[{"declined": "nullReference"}], declined="reference:nullReference")),
        "control": record("typeName", 6, [symbolic(3, declined="symbolicReference:3")],
                          name=type_name("_____", references=[{"declined": "symbolicReference:3"}],
                                         declined="reference:symbolicReference:3")),
        "import": record("typeName", 6, [symbolic(2, slot=hex(AT["slot.int"]), indirect=True, symbol="$sSiMn",
                                                  targetKind="typeDescriptor")],
                         name=type_name("_____", "Swift.Int", [{"form": "indirect", "kind": "nominal",
                                                                "symbol": "$sSiMn", "name": "Swift.Int"}])),
        "captures": record("captureDescriptor", 24,
                           [name_of("ss", "captureType", 12), name_of("sd", "sourceType", 16),
                            name_of("source", "metadataSource", 20)], ["captures"], captures=1, sources=1, bindings=0),
        "second": record("captureDescriptor", 20, [name_of("ss", "sourceType", 12)], ["captures"],
                         captures=0, sources=1, bindings=3),
        "self": record("selfNamedTypeCell", 8, [name_of("sd")], ["sd"]),
    }
    facts = [("captures", "section", "captures", None), ("second", "section", "captures", None),
             ("third", "section", "captures", None),
             ("point", "pointer", "slot.point", None), ("refPointer", "pointer", "slot.pointer", None)]

    def formed(label, target, register):
        facts.append((target, "formed", label, register))

    def looked(call_label, cell, ref, registers=(0, 1)):
        facts.append((cell, "cell", call_label, registers[0]))
        facts.append((ref, "reference", call_label, registers[1]))

    def cell(label, ref, calls):
        proven[label] = record("typeNameCell", 8, proof=[*calls, ref], lookup=hex(AT[ref]))

    def plain(label_a, label_b, label_c, cell_, ref, registers=(0, 1)):
        formed(label_a, cell_, registers[0])
        formed(label_b, ref, registers[1])
        looked(label_c, cell_, ref, registers)

    plain("main.a", "main.b", "main.c", "cellA", "refA")
    cell("cellA", "refA", ["main.c"])
    plain("main.d", "main.e", "main.f", "cellB", "refB")
    cell("cellB", "refB", ["main.f"])
    plain("usePlain.a", "usePlain.b", "usePlain.c", "cellO", "refA")
    cell("cellO", "refA", ["usePlain.c"])
    plain("usePass.a", "usePass.b", "usePass.c", "cellQ", "refA", (5, 6))
    looked("passTwice.b", "cellQ", "refA", (2, 3))
    looked("pass.b", "cellQ", "refA")
    cell("cellQ", "refA", ["pass.b", "passTwice.b", "usePass.c"])
    formed("give.a", "refA", 1)
    formed("useGive.a", "cellS", 0)
    looked("useGive.b", "cellS", "refA")
    cell("cellS", "refA", ["useGive.b"])
    formed("useOutlined.a", "cellE", 19)
    formed("useOutlined.b", "cellE", 0)
    formed("useOutlined.c", "refA", 1)
    formed("agree.a", "refA", 1)
    formed("agree.b", "refA", 1)
    formed("agree.c", "cellJ", 0)
    looked("agree.d", "cellJ", "refA")
    cell("cellJ", "refA", ["agree.d"])
    formed("differ.a", "refA", 1)
    formed("differ.b", "refB", 1)
    formed("differ.c", "cellK", 0)
    # §4.5: each path into the one call of `differ` is a lookup, and the two have different references.
    looked("differ.d", "cellK", "refA")
    looked("differ.d", "cellK", "refB")
    plain("table.a", "table.b", "table.c", "cellN", "refA")
    cell("cellN", "refA", ["table.c"])
    formed("loop.a", "refA", 20)
    formed("loop.b", "cellL", 0)
    looked("loop.c", "cellL", "refA")
    cell("cellL", "refA", ["loop.c"])
    formed("spill.a", "refA", 8)
    formed("spill.b", "cellT", 0)
    looked("spill.c", "cellT", "refA")
    cell("cellT", "refA", ["spill.c"])
    formed("data.a", "cellD", 0)
    formed("data.b", "refA", 1)
    plain("refused.a", "refused.b", "refused.c", "cellR", "refA")
    cell("cellR", "refA", ["refused.c"])
    plain("twice.a", "twice.b", "twice.c", "cellX", "refA")
    plain("twice.d", "twice.e", "twice.f", "cellX", "refB")
    plain("nonzero.a", "nonzero.b", "nonzero.c", "cellY", "refA")
    plain("short.a", "short.b", "short.c", "cellZ", "refBad")
    plain("constant.a", "constant.b", "constant.c", "cellRO", "refA")
    cell("cellRO", "refA", ["constant.c"])
    formed("useNothing.a", "cellM", 0)
    formed("useNothing.b", "refA", 1)
    for label, target in (("unterminated", "refUnterminated"), ("outside", "refOutside"), ("indirect", "refIndirect"),
                          ("null", "refNull"), ("control", "refControl"), ("import", "refImport"), ("self", "self"),
                          ("wrong", "selfWrong")):
        formed(f"tour.{label}", target, 8)
    formed("tour.a10", "refA", 10)
    facts.append((("refA", 4), "moved", "tour.moved", 10))
    facts.append(("slot.int", "accessed", "tour.slot", 9))
    formed("tour.code", "main", 11)

    words = sum(len(words) for words in FUNCTIONS.values())
    return {"proven": proven, "facts": facts,
            "reasons": {"cellK": "lookupsDisagree", "cellX": "lookupsDisagree", "cellY": "cellNotZero", "cellZ": "lookupReference"},
            "code": {"functions": len(FUNCTIONS), "words": words, "data": 1, "refused": 0,
                     "lookupFunctions": 4},
            "captures": {"records": 3, "stopped": hex(AT["fourth"])}}


# Data places in load-command order: segment, section, first label, size, writable.
def places():
    found = []
    for segment_name, section, writable in (("__TEXT", "__const", False), ("__TEXT", "__swift5_typeref", False),
                                            ("__TEXT", "__swift5_capture", False), ("__DATA_CONST", "__const", False),
                                            ("__DATA", "__data", True), ("__DATA", "__bss", True)):
        header = header_of(DATA, segment_name, section)
        start, size = struct.unpack_from("<QQ", DATA, header + 32)
        found.append((f"{segment_name},{section}", start, start + size, writable))
    return found


PLACES = places()
CODE = (AT["main"], AT["code.end"])


def rows(model):
    """The lists and counts that the statements of a model amount to."""
    proven = model["proven"]
    places = model.get("places", PLACES)
    spans = sorted((AT[label], AT[label] + entry["size"], label) for label, entry in proven.items())
    facts = [(place(target), by, AT[source], register) for target, by, source, register in model["facts"]]
    references = []
    for label, entry in proven.items():
        for offset, keys, target in entry["references"]:
            references.append({"record": hex(AT[label]), **{k: v for k, v in keys.items() if v is not False}})
            if target:
                facts.append((AT[target], "record", AT[label], None))
    references.sort(key=lambda row: (int(row["record"], 16), row["offset"]))

    def holder(value):
        return next((found for found in spans if found[0] <= value < found[1]), None)

    def data_place(value):
        return next((found for found in places if found[1] <= value < found[2]), None)

    reached = {}
    elsewhere = {"code": set(), "other": set()}
    for value, by, source, register in facts:
        found = holder(value)
        if found:
            reached.setdefault(found[0], set()).add((value - found[0], by, source, register))
        elif data_place(value):
            reached.setdefault(value, set()).add((0, by, source, register))
        else:
            elsewhere["code" if CODE[0] <= value < CODE[1] else "other"].add(value)
    records = []
    labels = {AT[label]: label for label in AT}
    reasons = {AT[label]: reason for label, reason in model["reasons"].items()}
    for start in sorted(set(reached) | {span[0] for span in spans}):
        where = data_place(start)
        found = holder(start)
        row = {"address": hex(start), "section": where[0]}
        if where[3]:
            row["writable"] = True
        uses = []
        for offset, by, source, register in sorted(reached.get(start, ()), key=lambda u: (u[0], u[1], u[2], u[3] or 0)):
            use = {"by": by, "from": hex(source)}
            if register is not None:
                use["register"] = register
            if offset:
                use["offset"] = offset
            uses.append(use)
        # A complete array is tried at its slot, so it stands also when nothing reaches it.
        if uses or found and proven[found[2]]["kind"] == "staticArrayHeader":
            row["uses"] = uses
        if found:
            entry = proven[found[2]]
            row.update(state="proven", kind=entry["kind"], end=hex(found[1]), **entry["more"])
            proof = [AT[label] for label in entry["proof"]]
            if entry["kind"] in ("typeName", "metadataSource"):
                proof = [int(r["record"], 16) for r in references if r.get("address") == hex(start)]
            if proof:
                row["provenBy"] = [hex(value) for value in sorted(set(proof))]
        else:
            row.update(state="unknown", reason=reasons.get(start, "notRecognized"))
        records.append(row)

    unclaimed = []
    for section, start, end, writable in places:
        at = start
        for first, last, _ in [s for s in spans if start <= s[0] < end] + [(end, end, None)]:
            if first > at:
                row = {"address": hex(at), "end": hex(first), "section": section}
                if writable:
                    row["writable"] = True
                unclaimed.append(row)
            at = max(at, last)
    for row in records:
        if row["state"] == "proven":
            assert row.get("uses") or row["kind"] == "staticArrayHeader", row
            if row["kind"] in ("typeName", "metadataSource"):
                assert row.get("provenBy"), row
    captured = {**model["captures"], "proven": sum(e["kind"] == "captureDescriptor" for e in proven.values())}
    counts = {"proven": {}, "unknown": {}, "references": len(references), "unclaimed": len(unclaimed),
              "unclaimedBytes": sum(int(r["end"], 16) - int(r["address"], 16) for r in unclaimed)}
    for row in records:
        key = row["kind"] if row["state"] == "proven" else row["reason"]
        counts[row["state"]][key] = counts[row["state"]].get(key, 0) + 1
    code = {key: value for key, value in model["code"].items() if key == "declined" or "declined" not in model["code"]}
    return {"code": code, "captures": captured,
            "elsewhere": {key: len(value) for key, value in elsewhere.items()},
            "counts": counts, "records": records, "references": references, "unclaimed": unclaimed}


def document(model):
    return {"kind": "airs.swift-static-data", "schemaVersion": 1, "model": "swift-static-data-v12",
            "flowModel": "swift-address-flow-v10", "metadataModel": "swift-runtime-metadata-v1",
            "pointerModel": "swift-metadata-pointer-v2", **rows(model)}


# ------------------------------------------------------------------ the cases


def put(label, value, delta=0):
    """An edit of one word; `value` is a number or a function of (address, labels)."""
    word = value if isinstance(value, int) else value(AT[label] + delta, AT)
    return [OFFSET[label] + delta, struct.pack("<I", word & 0xFFFFFFFF).hex()]


def relative(label, target, delta=0, more=0):
    return put(label, AT[target] + more - (AT[label] + delta), delta)


def header(segment_name, section, field, value):
    offset, form = {"address": (32, "<Q"), "size": (40, "<Q"), "flags": (64, "<I")}[field]
    return [header_of(DATA, segment_name, section) + offset, struct.pack(form, value).hex()]


def drop(model, *labels, calls=()):
    """Without the records `labels`, and without the lookups of the calls `calls`."""
    for label in labels:
        model["proven"].pop(label)
    model["facts"] = [f for f in model["facts"] if not (f[2] in calls and f[1] in ("cell", "reference"))]


def without(model, *sources):
    model["facts"] = [f for f in model["facts"] if f[2] not in sources]


BASE = base_model()
CASES = []


def add_likely(after, given):
    """§7.1: `given` is the document with the assumption."""
    rows = {row["address"]: row for row in after["records"]}
    beside, alone = 0, []
    for row in given["records"]:
        here = rows.get(row["address"])
        if row["state"] != "proven" or here and here["state"] == "proven":
            continue
        if here is None:
            alone.append({"assumption": "calleeKeepsFrame", **row})
            continue
        uses = [use for use in row["uses"] if use not in here["uses"]]
        here["likely"] = {"assumption": "calleeKeepsFrame", "state": "proven", **({"uses": uses} if uses else {}),
                          **{key: value for key, value in row.items() if key not in here}}
        beside += 1
    if alone:
        after["likely"] = alone
    after["counts"]["likely"] = beside + len(alone)


def case(name, rule, edits=(), change=None, assumed=None, verdict=None):
    """`assumed` is the change with the assumption of §7.1, and `verdict` whether what is likely then is right."""
    model = copy.deepcopy(BASE)
    if change:
        change(model)
    before, after = document(BASE), document(model)
    if assumed:
        model = copy.deepcopy(BASE)
        assumed(model)
        add_likely(after, document(model))
    difference = {}
    for key in ("code", "captures", "elsewhere", "counts", "unclaimed"):
        if before[key] != after[key]:
            difference[key] = after[key]
    # §6.4: the whole list, or null for a document that has none.
    if before.get("importedLayouts") != after.get("importedLayouts"):
        difference["importedLayouts"] = after.get("importedLayouts")
    if "likely" in after:
        difference["likely"] = after["likely"]
    for key, of in (("records", lambda r: r["address"]), ("references", lambda r: f"{r['record']}+{r['offset']}")):
        old, new = {of(r): r for r in before[key]}, {of(r): r for r in after[key]}
        changed = {k: new.get(k) for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)}
        if changed:
            difference[key] = changed
    CASES.append({"name": name, "image": NAME, "rule": rule, "edits": [list(e) for e in edits], "differs": difference,
                  **({"likely": verdict} if verdict else {})})


def no_lookup(cell, *calls, reason=None):
    def change(model):
        drop(model, cell, calls=calls)
        if reason:
            model["reasons"][cell] = reason
    return change


def declined(reason):
    def change(model):
        model["code"] = {"declined": reason}
        model["facts"] = [f for f in model["facts"] if f[1] in ("section", "pointer")]
        keep = {"captures", "second", "refPointer", "ss", "sd", "source"}
        model["proven"] = {k: v for k, v in model["proven"].items() if k in keep}
        model["reasons"] = {}
    return change


case("image-as-built", "all")

# §5.1 references and names
def not_a_reference(label, name):
    """`label` is no longer recognized, nor `name`, which only it refers to; its cells have a bad lookup."""
    def change(model):
        drop(model, label, name)
    return change


case("name-length-one-more", "5.1 the length is exact", [put("refImport", 6, 4)], not_a_reference("refImport", "import"))
case("name-length-one-less", "5.1 the length is exact", [put("refNull", 4, 4)], not_a_reference("refNull", "null"))


def tail_is_a_name(model):
    model["proven"]["refUnterminated"] = record("typeNameReference", 8, [name_of("tail")], ["tail"])
    model["proven"]["tail"] = record("typeName", 3, name=type_name("Sb", "Swift.Bool"))
    header_ = model.get("places", PLACES)
    model["places"] = [*header_[:1], (header_[1][0], header_[1][1], header_[1][2] + 1, False), *header_[2:]]


assert DATA[OFFSET["tail"] + 2] == 0
case("name-gets-its-zero-byte", "5 a name has its zero byte in the names",
     [header("__TEXT", "__swift5_typeref", "size", PLACES[1][2] - PLACES[1][1] + 1)], tail_is_a_name)
case("name-starts-at-a-zero-byte", "5 a name has at least one byte",
     [relative("refImport", "si", more=2), put("refImport", 0, 4)], not_a_reference("refImport", "import"))


def overlap(model):
    drop(model, "si")
    model["proven"]["refPointer"] = record("typeNameReference", 8, [name_of("inner")], ["inner"])
    model["reasons"].update({"si": "overlap", "inner": "overlap"})


AT["inner"] = AT["si"] + 1
case("names-that-overlap", "5.4", [relative("refPointer", "si", more=1), put("refPointer", 1, 4)], overlap)

# §5.1 selfNamedTypeCell
case("self-named-length-not-negated", "5.1 selfNamedTypeCell", [put("self", 2, 4)],
     lambda m: drop(m, "self"))


def second_self(model):
    model["proven"]["selfWrong"] = record("selfNamedTypeCell", 8, [name_of("sd")], ["sd"])


case("self-named-made-right", "5.1 selfNamedTypeCell", [put("selfWrong", -2, 4)], second_self)

# §5.2 captures


def third_does_not_fit(model):
    model["facts"] = [f for f in model["facts"] if f[0] != "third"]
    model["captures"] = {"records": 2, "stopped": hex(AT["third"])}


case("capture-that-fits-no-more", "5.2 the walk stops", [put("third", 100)], third_does_not_fit)


def third_is_right(model):
    model["proven"]["third"] = record("captureDescriptor", 16, [name_of("ss", "captureType", 12)], ["captures"],
                                      captures=1, sources=0, bindings=0)


case("capture-reference-made-right", "5.2", [relative("third", "ss", 12)], third_is_right)


def source_refused(model):
    drop(model, "captures", "source")


case("metadata-source-with-a-space", "5.2 bytes 0x21 to 0x7e", [put("source", 0x01002041)], source_refused)
case("capture-type-null", "5.2 only a metadata source may be null", [put("captures", 0, 12)], source_refused)


def unaligned(model):
    drop(model, "captures", "second", "source", "ss")
    model["facts"] = [f for f in model["facts"] if f[1] != "section"]
    model["captures"] = {"records": 0, "stopped": hex(AT["captures"] + 2)}
    model["places"] = [*PLACES[:2], (PLACES[2][0], PLACES[2][1] + 2, PLACES[2][2] + 2, False), *PLACES[3:]]


case("captures-not-aligned", "5.2 no walk",
     [header("__TEXT", "__swift5_capture", "address", AT["captures"] + 2)], unaligned)


# §3.1 functions
for name, edits, reason in (
        ("function-starts-missing", [[command(DATA, 0x26), struct.pack("<I", 0x99).hex()]], "noFunctionStarts"),
        ("function-starts-truncated", [[command(DATA, 0x26) + 12, struct.pack("<I", 1).hex()]], "functionStarts"),
        ("function-start-misaligned",
         [[struct.unpack_from("<I", DATA, command(DATA, 0x26) + 8)[0], uleb(AT["main"] + 2 - B.BASE).hex()]],
         "functionStarts")):
    case(name, "3.1", edits, declined(reason))


def no_data_words(model):
    model["code"].update(data=0)
    looked = [("cellD", "cell", "data.c", 0), ("refA", "reference", "data.c", 1)]
    model["facts"] += looked
    model["proven"]["cellD"] = record("typeNameCell", 8, proof=["data.c", "refA"], lookup=hex(AT["refA"]))


case("data-word-is-an-instruction", "3.1 and 4.4 a data word passes no state on",
     [[command(DATA, 0x29) + 12, struct.pack("<I", 0).hex()]], no_data_words)


def refused(model):
    drop(model, "cellR", calls=("refused.c",))
    model["code"]["refused"] = 1


case("refused-word-forgets", "4.2 a refused word", [put("refused.w", REFUSED)], refused)

# §4.3 and §4.4
case("slot-overwritten", "4.2 a store forgets the slot", [put("spill.n", str_(31, 31, 8))],
     no_lookup("cellT", "spill.c"))
def agree_disagrees(model):
    model["proven"].pop("cellJ")
    without(model, "agree.b")
    model["facts"] += [("refB", "formed", "agree.b", 1), ("refB", "reference", "agree.d", 1)]
    model["reasons"]["cellJ"] = "lookupsDisagree"


case("join-made-to-disagree", "4.4 and 4.5 a value stays only if both agree, and each path is a lookup",
     [put("agree.L", address(1, "refB"))], agree_disagrees)


def join_agrees(model):
    drop(model, calls=("differ.d",))
    without(model, "differ.b")
    del model["reasons"]["cellK"]
    model["facts"] += [("refA", "formed", "differ.b", 1), ("cellK", "cell", "differ.d", 0),
                       ("refA", "reference", "differ.d", 1)]
    model["proven"]["cellK"] = record("typeNameCell", 8, proof=["differ.d", "refA"], lookup=hex(AT["refA"]))


case("join-made-to-agree", "4.4", [put("differ.L", address(1, "refA"))], join_agrees)


def loop_changes_it(model):
    model["proven"].pop("cellL")
    model["facts"] += [("refB", "formed", "loop.n", 20), ("refB", "reference", "loop.c", 1)]
    model["reasons"]["cellL"] = "lookupsDisagree"


case("loop-that-changes-the-register", "4.4 and 4.5 the states of a loop are met, and each path into the call is a lookup", [put("loop.n", address(20, "refB"))],
     loop_changes_it)


def outlined_is_short(model):
    model["facts"] += [("cellE", "cell", "useOutlined.d", 0), ("refA", "reference", "useOutlined.d", 1)]
    model["proven"]["cellE"] = record("typeNameCell", 8, proof=["useOutlined.d", "refA"], lookup=hex(AT["refA"]))


case("outlined-with-one-call-is-gone-through", "4.3 at most one BL", [put("outlined.b", NOP)], outlined_is_short)


# A refused word in a callee: ADDG x19, x0 writes a register and STGP x0, x1, [sp] a slot of the caller.
ADDG, STGP = 0x91800013, 0x690007E0


def callee_refuses(*others):
    def change(model):
        for other in others:
            other(model)
        model["code"]["refused"] = 1
    return change


def outlined_words(*words):
    return [put("outlined", word, 4 * index) for index, word in enumerate(words)]


case("callee-whose-refused-word-writes-a-register", "4.3 a refused word writes x19 to x28",
     outlined_words(ADDG, NOP, NOP), callee_refuses())
case("callee-whose-refused-word-writes-a-slot", "4.3 a refused word makes every slot forgotten",
     [*outlined_words(STGP, NOP, NOP), put("spill.n", bl("outlined"))],
     callee_refuses(no_lookup("cellT", "spill.c")))
case("callee-with-a-frame-and-a-refused-word", "4.3 also when a word writes the stack pointer",
     [*outlined_words(SUB_SP32, STGP, ADD_SP32), put("spill.n", bl("outlined"))],
     callee_refuses(no_lookup("cellT", "spill.c")))
case("callee-that-stores-the-register-and-has-a-refused-word", "4.3 a register that the callee stores is kept",
     outlined_words(0xA9BF4FF4, ADDG, 0xA8C14FF4), callee_refuses(outlined_is_short))

# §7.1: what is lost only because of what version 11 did not see is `likely`, and that can be wrong.
def whole(name, *words):
    """The function with these words; NOPs fill its room, and a return ends it."""
    room = len(FUNCTIONS[name])
    return [put(name, word, 4 * index) for index, word in enumerate([*words, *[NOP] * (room - 1 - len(words)), RET])]


def over_one(pc, at):
    return when(0xB4000000, 0, pc + 4, pc)


def spills_over(*words):
    return [*whole("nothing", *words), put("spill.n", bl("nothing"))]


def each(*changes):
    def change(model):
        for one in changes:
            one(model)
    return change


PUSH, POP = 0xF81F0FFE, 0xF84107FE
SPILLED = no_lookup("cellT", "spill.c")
case("callee-that-stores-above-its-own-push", "4.3 the frame of the caller is written",
     spills_over(PUSH, str_(0, 31, 24), over_one, POP, RET), SPILLED, lambda model: None, "wrong")
case("callee-that-stores-in-its-own-push", "4.3 the frame of the caller is not written",
     spills_over(PUSH, str_(0, 31, 8), over_one, POP, RET))
case("callee-that-calls-one-that-stores-above-it", "4.3 neither of the two moves the stack pointer",
     [*outlined_words(over_one, str_(0, 31, 8), NOP), *spills_over(mov(9, 30), bl("outlined"), mov(30, 9), over_one, RET)],
     each(outlined_is_short, SPILLED), outlined_is_short, "wrong")
case("callee-that-stores-at-an-index-in-its-own-frame", "4.3 the bound is not known: 0 to 24 above its stack pointer",
     spills_over(SUB_SP32, 0x927D0421, 0xF8216BE0, over_one, ADD_SP32, RET), SPILLED, lambda model: None, "right")
case("callee-that-goes-to-a-computed-address-at-the-head-of-a-loop", "4.3 a BR x9 can lead to a word to which CBNZ x2 does",
     spills_over(PUSH, add(9, 1, 4), 0xD61F0120, RET, str_(0, 31, 24), 0xB5FFFFE2, POP, RET), SPILLED, lambda model: None,
     "wrong")
case("callee-that-takes-its-push-back-into-no-register", "4.3 LDR xzr, [sp], #16 moves the stack pointer",
     spills_over(PUSH, 0xF84107FF, str_(0, 31, 8), over_one, RET), SPILLED, lambda model: None, "wrong")
case("callee-that-gives-the-address-of-its-entry-in-x9", "4.3 x0 to x18 and x20 at a call",
     [*outlined_words(str_(0, 9, 8), NOP, NOP),
      *spills_over(over_one, mov(10, 30), add(9, 31, 0), bl("outlined"), mov(30, 10), RET)],
     each(outlined_is_short, SPILLED), outlined_is_short, "wrong")
case("callee-that-swaps-the-address-of-its-entry-into-memory", "4.3 an update stores a register, too: SWP x9, x10, [x1]",
     spills_over(add(9, 31, 0), over_one, 0xF829802A, ldr(11, 1), str_(0, 11, 8), RET), SPILLED, lambda model: None, "wrong")
case("callee-that-calls-one-with-a-refused-word", "4.3 DC ZVA is refused, and can write anywhere",
     [*outlined_words(add(9, 31, 16), 0xD50B7429, NOP),
      *spills_over(over_one, 0xA9BF7BFD, bl("outlined"), 0xA8C17BFD, RET)],  # STP and LDP of x29, x30
     callee_refuses(SPILLED), callee_refuses(), "wrong")
case("callee-that-leaves-by-a-conditional-branch-to-one-that-writes-x19", "4.3 on any way out",
     [*outlined_words(cbnz(0, "nothing"), NOP, NOP), *whole("nothing", mov(19, 1))], None, outlined_is_short, "wrong")
case("callee-that-leaves-by-a-conditional-branch-to-one-that-writes-nothing", "4.3 on any way out",
     outlined_words(cbz(0, "leaf"), NOP, NOP), outlined_is_short)

# §6.1 reasons
def zero_now(model):
    del model["reasons"]["cellY"]
    model["proven"]["cellY"] = record("typeNameCell", 8, proof=["nonzero.c", "refA"], lookup=hex(AT["refA"]))


case("cell-made-zero", "5.1 eight zero bytes", [put("cellY", 0)], zero_now)


def no_longer_zero(model):
    drop(model, "cellB")
    model["reasons"]["cellB"] = "cellNotZero"


case("cell-made-not-zero", "6.1 cellNotZero", [put("cellB", 1, 4)], no_longer_zero)

# §3.2 stubs


def stub_leads(model):
    model["code"]["lookupFunctions"] = 5
    model["facts"] += [("cellM", "cell", "useNothing.c", 0), ("refA", "reference", "useNothing.c", 1)]
    model["proven"]["cellM"] = record("typeNameCell", 8, proof=["useNothing.c", "refA"], lookup=hex(AT["refA"]))


case("stub-made-to-lead-to-the-lookup", "3.2",
     [put("stub.nothing", lambda pc, at: adrp(16, at["slot.get"], pc)),
      put("stub.nothing", lambda pc, at: ldr(16, 16, at["slot.get"] & 0xFFF), 4)], stub_leads)


def stub_breaks(model):
    for label in ("cellA", "cellB", "cellQ", "cellS", "cellJ", "cellN", "cellL", "cellT", "cellR", "cellRO"):
        model["proven"].pop(label)
    calls = {"main.c", "main.f", "usePass.c", "passTwice.b", "pass.b", "useGive.b", "agree.d", "table.c", "loop.c",
             "spill.c", "refused.c", "twice.c", "twice.f", "nonzero.c", "short.c", "constant.c", "differ.d"}
    drop(model, calls=calls)
    model["reasons"] = {}
    model["code"]["lookupFunctions"] = 1


case("stub-of-another-form-leads-nowhere", "3.2 any other entry", [put("stub.get", NOP, 8)], stub_breaks)



def stub_is_a_function():
    """One more function: the entry of `__stubs` that leads to the lookup is the end of the code."""
    text = header_of(DATA, "__TEXT", "__text")
    names, previous = bytearray(), B.BASE
    for name in [*FUNCTIONS, "stub.get"]:
        names += uleb(AT[name] - previous)
        previous = AT[name]
    names += b"\0"
    room = 0x4000 - len(names)
    assert not any(DATA[room - 8:0x4000]) and AT["stub.get"] == AT["code.end"]
    return [[text + 40, struct.pack("<Q", AT["stub.get"] + 12 - AT["main"]).hex()], [room, bytes(names).hex()],
            [command(DATA, 0x26) + 8, struct.pack("<II", room, len(names)).hex()]]


def one_more_function(model):
    model["code"].update(functions=model["code"]["functions"] + 1, words=model["code"]["words"] + 3)
    model["facts"].append(("slot.get", "accessed", "stub.get.load", 16))


AT["stub.get.load"] = AT["stub.get"] + 4
case("stub-that-is-a-function", "4.3 also when a function starts at the stub", stub_is_a_function(), one_more_function)
case("stub-section-that-starts-unmapped", "3.2 mapped by the segment of the first byte",
     [header("__TEXT", "__stubs", "address", AT["stub.get"] - 12000), header("__TEXT", "__stubs", "size", 12024)],
     stub_breaks)

# §4.5 literals


def literal(form):
    return [put("loop.n", lambda pc, at: form | (at["slot.empty"] - pc >> 2 & 0x7FFFF) << 5 | 9)]


case("literal-of-LDR", "4.5 accessed", literal(0x58000000),
     lambda m: m["facts"].append(("slot.empty", "accessed", "loop.n", None)))
case("literal-of-LDRSW", "4.5 no use", literal(0x98000000))

# §2 and §6 places


def no_empty_chain():
    """`__LINKEDIT` as a segment without bytes in front of `__DATA_CONST`, at its address and with its chains."""
    first, last = segment(DATA, "__DATA_CONST"), segment(DATA, "__LINKEDIT")
    moved = bytearray(DATA[last:last + 72])
    struct.pack_into("<4Q", moved, 24, struct.unpack_from("<Q", DATA, first + 24)[0], 0, 0, 0)
    fixups = struct.unpack_from("<I", DATA, command(DATA, 0x80000034) + 8)[0]
    table = fixups + struct.unpack_from("<I", DATA, fixups + 4)[0]
    count, text, constant, data, linkedit = struct.unpack_from("<5I", DATA, table)
    assert count == 4 and constant and not linkedit
    return [[first, (bytes(moved) + DATA[first:last]).hex()],
            [table, struct.pack("<5I", count, text, constant, constant, data).hex()]]


case("empty-segment-with-the-chains-of-the-next", "5 pointer slots", no_empty_chain())


def cut(model):
    drop(model, "self")
    model["reasons"]["cellZ"] = "cellNotZero"
    model["places"] = [*PLACES[:4], (*PLACES[4][:2], AT["cellZ"] + 4, True), PLACES[5]]


case("cell-that-its-section-cuts", "6.1 eight bytes in one data place",
     [header("__DATA", "__data", "size", AT["cellZ"] + 4 - PLACES[4][1])], cut)


def vast(model):
    model["places"] = [*PLACES[:5], (*PLACES[5][:2], PLACES[5][1] + (0xE << 60), True)]


case("section-of-more-than-2^63-bytes", "7 unclaimedBytes",
     [[segment(DATA, "__LINKEDIT") + 24, struct.pack("<Q", 0x1000).hex()],
      [segment(DATA, "__DATA") + 32, struct.pack("<Q", 0xF << 60).hex()],
      header("__DATA", "__bss", "size", 0xE << 60)], vast)


def constant_is_writable(model):
    model["places"] = [*PLACES[:3], (*PLACES[3][:3], True), *PLACES[4:]]


case("constant-segment-without-the-read-only-flag", "7 writable",
     [[segment(DATA, "__DATA_CONST") + 68, struct.pack("<I", 0).hex()]], constant_is_writable)


def patterns():
    """The second image and its cases; pattern_cases.py takes its helpers from a copy of this file."""
    return load("swift_static_pattern_cases", HERE / "pattern_cases.py")


def shapes():
    """The images and cases of shape_cases.py, which takes its helpers the same way."""
    return load("swift_static_shape_cases", HERE / "shape_cases.py")


def objects():
    """The image and cases of object_cases.py, which takes its helpers the same way."""
    return load("swift_static_object_case_table", HERE / "object_cases.py")


def pointers():
    """The image with opcodes and its cases, of pointer_cases.py, which takes its helpers the same way."""
    return load("swift_static_opcode_cases", HERE / "pointer_cases.py")


def tables():
    """The image and cases of table_cases.py, which takes its helpers the same way."""
    return load("swift_static_jump_table_cases", HERE / "table_cases.py")


def strings():
    """The images and cases of string_cases.py, which takes its helpers the same way."""
    return load("swift_static_string_case_table", HERE / "string_cases.py")


def references():
    """The images and cases of objc_cases.py, which takes its helpers the same way."""
    return load("swift_static_objc_case_table", HERE / "objc_cases.py")


def moved_addresses():
    """The image and cases of moved_cases.py, which takes its helpers the same way."""
    return load("swift_static_moved_address_cases", HERE / "moved_cases.py")


def signed_forms():
    """The image and cases of signed_cases.py, which takes its helpers the same way."""
    return load("swift_static_signed_cases", HERE / "signed_cases.py")


def shared_calls():
    """The image and cases of path_cases.py, which takes its helpers the same way."""
    return load("swift_static_path_cases", HERE / "path_cases.py")


def computed_jumps():
    """The image and cases of computed_cases.py, which takes its helpers the same way."""
    return load("swift_static_computed_cases", HERE / "computed_cases.py")


def files():
    second, others, third, fourth, fifth, sixth = patterns(), shapes(), objects(), pointers(), tables(), strings()
    seventh, eighth, ninth, tenth = references(), moved_addresses(), signed_forms(), shared_calls()
    eleventh = computed_jumps()
    images = {NAME: document(BASE), second.NAME: second.document(),
              **{name: made() for name, _, made in [*others.IMAGES, *third.IMAGES, *fifth.IMAGES, *sixth.IMAGES, *seventh.IMAGES]},
              fourth.NAME: fourth.document(), eighth.NAME: eighth.document(), ninth.NAME: ninth.document(), tenth.NAME: tenth.document(),
              eleventh.NAME: eleventh.document()}
    lines = ['{"kind":"airs.swift-static-data-cases","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(made, sort_keys=True, separators=(',', ':'))}," for name, made in images.items()]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":[')
    lines += [json.dumps(case_, sort_keys=True, separators=(",", ":")) + ","
              for case_ in CASES + second.CASES + others.CASES + third.CASES + fourth.H.CASES + fifth.CASES
              + sixth.H.CASES + seventh.H.CASES + eighth.H.CASES + ninth.H.CASES + tenth.H.CASES + eleventh.H.CASES]
    lines[-1] = lines[-1][:-1] + "]}"
    return {f"images/{NAME}.macho": DATA, f"images/{second.NAME}.macho": second.DATA,
            **{f"images/{name}.macho": data for name, data, _ in [*others.IMAGES, *third.IMAGES, *fifth.IMAGES]},
            **{f"images/{name}.macho": built[0] for name, built in [*sixth.BUILT.items(), *seventh.BUILT.items()]},
            f"images/{fourth.NAME}.macho": fourth.DATA, f"images/{eighth.NAME}.macho": eighth.DATA, f"images/{ninth.NAME}.macho": ninth.DATA, f"images/{tenth.NAME}.macho": tenth.DATA, f"images/{eleventh.NAME}.macho": eleventh.DATA,
            "cases.json": ("\n".join(lines) + "\n").encode()}


# ------------------------------------------------------------------ digests (needs the reference reader)

ROWS = 36  # changed copies for each image


def reader_of_the_static_data():
    """The reference reader, under the names that the metadata script calls."""
    found = load("swift_static_data_reference", HERE.parents[1] / "scripts/swift_static_data_reference.py")
    found.read_image = found.read_static_data
    return found


def code_words(data):
    """File offsets of the words of the code, the stubs, the function starts and the data in code."""
    groups = []
    for name in ("__text", "__stubs", "__auth_stubs"):
        try:
            at = header_of(data, "__TEXT", name)
        except KeyError:
            continue
        size, start = struct.unpack_from("<Q", data, at + 40)[0], struct.unpack_from("<I", data, at + 48)[0]
        groups.append(list(range(start, start + size - 3, 4)))
    for number in (0x26, 0x29):
        for at, found in commands(data):
            if found == number:
                start, size = struct.unpack_from("<II", data, at + 8)
                groups.append(list(range(start, start + size - 3, 4)))
    return [group for group in groups if group]


def side_by_side(calls: list, workers: int = 8) -> list:
    """The results of the calls, in order. The reader takes seconds for one image, so processes share them."""
    context, pipes = multiprocessing.get_context("fork"), []
    for first in range(workers):
        ours, theirs = context.Pipe(False)
        context.Process(target=lambda: theirs.send([call() for call in calls[first::workers]])).start()
        theirs.close()
        pipes.append(ours)
    parts = [pipe.recv() for pipe in pipes]
    return [parts[index % workers][index // workers] for index in range(len(calls))]


def digests():
    M = load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")
    reader = reader_of_the_static_data()
    names = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    images = {name: (HERE / "images" / f"{name}.macho").read_bytes() for name in names}
    cases = (CASES + patterns().CASES + shapes().CASES + objects().CASES + pointers().H.CASES + tables().CASES
             + strings().H.CASES + references().H.CASES + moved_addresses().H.CASES + signed_forms().H.CASES + shared_calls().H.CASES
             + computed_jumps().H.CASES)

    def outcome(data):
        return lambda: M.outcome(reader, data)[0]

    def copies(name):
        groups = M.interesting(images[name]) + code_words(images[name]) * 2
        return lambda: M.changed_copies(reader, name, images[name], groups, ROWS)

    moved = []
    # A weak bind moved to eight bytes that the file holds as zeros: the value witnesses of a box, and the first of
    # the argument witnesses of a key path.
    for name, offset in (("closures-macos11", 0x48), ("keypaths-macos11", 0x40)):
        opcodes = b"@__ZdlPv\0Qq"
        moved.append((name, images[name].index(opcodes) + len(opcodes), bytes((offset | 0x80, 0))))
    # Code that covers the names and the data, so that direct references lead to code.
    moved.append(("synthetic-shapes", header_of(images["synthetic-shapes"], "__TEXT", "__text") + 40,
                  (0x40000).to_bytes(8, "little")))

    found = iter(side_by_side(
        [copies(name) for name in names] + [outcome(images[name]) for name in names]
        + [outcome(M.changed(images[case_["image"]], case_["edits"])) for case_ in cases]
        + [outcome(M.changed(images[name], [[at, written.hex()]])) for name, at, written in moved]))
    rows = [row for _ in names for row in next(found)]
    lines = ['{"kind":"airs.swift-static-data-digests","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(next(found))}," for name in names]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":{')
    lines += [f"{json.dumps(case_['name'])}:{json.dumps(next(found))}," for case_ in cases]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"changed":[')
    rows += [[name, at, written.hex(), next(found)] for name, at, written in moved]
    lines += [json.dumps(row, separators=(",", ":")) + "," for row in rows]
    lines[-1] = lines[-1][:-1] + "]}"
    return ("\n".join(lines) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--digests"]:
        (HERE / "digests.json").write_bytes(digests())
    else:
        for name, data in files().items():
            (HERE / name).parent.mkdir(exist_ok=True)
            (HERE / name).write_bytes(data)
        print(f"{len(json.loads(files()['cases.json'])['cases'])} cases")
