"""The hand-made images of the Objective-C references (contract §2 and §5.16).

As in string_cases.py, an image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. No reader is run. cases.py writes what
this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_objc_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

B = H.B
NAME, NAME_12, NAME_OPCODES = "synthetic-objc", "synthetic-objc-arm64e", "synthetic-objc-opcodes"
RET, NOP = H.RET, H.NOP
DYLD_INFO_ONLY = 0x80000022
ROOM = 128  # bytes of __LINKEDIT for the rebase opcodes

# The method names, in this order, each followed by its zero byte.
TEXTS = {"first": b"pour:", "wide": "\u00fcben:".encode(), "empty": b"", "bad": b"a\xff:",
         "a": b"stubA:", "b": b"stubB:", "c": b"stubC:", "d": b"stubD:", "last": b"last:"}

CLASS, META, BARE, OTHER = ("_OBJC_CLASS_$_NSKettle", "_OBJC_METACLASS_$_NSKettle", "_OBJC_CLASS_$_",
                            "_objc_msgSend")

# (segment, section) of the reference places and lists, and what each word of them holds: a label of the
# image for a rebase, a symbol for a bind, None for a word of zeros that only pads.
SECTIONS = (
    ("__DATA_CONST", "__got", (("got.class", CLASS), ("got.other", OTHER), ("got.local", "klass"),
                               ("got.bare", BARE), ("got.meta", META))),
    ("__DATA_CONST", "__objc_classlist", (("list.class", "klass"),)),
    ("__DATA_CONST", "__objc_nlclslist", (("list.nl", "lazy"),)),
    ("__DATA_CONST", "__objc_protolist", (("list.protocol", "protocol"),)),
    ("__DATA_CONST", "__objc_superrefs", (("super.meta", META), ("super.local", "klass"),
                                        ("super.metalocal", "metaklass"))),
    ("__DATA_CONST", "__objc_protorefs", (("protoref", "protocol"),)),
    ("__DATA", "__objc_selrefs", (("pad.before", None), ("sel", "first"), ("pad.after", None), ("sel.wide", "wide"),
                                  ("stubsel.a", "a"), ("stubsel.b", "b"), ("stubsel.c", "c"), ("stubsel.d", "d"))),
    ("__DATA", "__objc_classrefs", (("ref.class", CLASS), ("ref.local", "klass"), ("ref.lazy", "lazy"))),
)

# The words of the code that take an address: (label of the word, label of the address).
TAKEN = ("got.class", "got.other", "got.local", "super.meta", "super.local", "protoref", "sel", "sel.wide",
         "ref.class", "ref.local", "ref.lazy", "sel+4", "got.other+4", "text.selrefs", "super.metalocal")
# The calls of the code: (label of the word, the stub that it calls, whether it is a `B` and no `BL`). The
# stub of stubsel.d is not called.
CALLS = (("call.a", "stub.a", False), ("call.b", "stub.b", False), ("call.c", "stub.c", False),
         ("call.tail", "stub.a", True))
# The selector stubs: the slot that each loads.
STUBS = {"stub.a": "stubsel.a", "stub.b": "stubsel.b", "stub.c": "stubsel.c", "stub.d": "stubsel.d"}
ADRP_LDR = 0xF9400000
BR_X16, BRAA, BRK = 0xD61F0200, 0xD71F0A11, 0xD4200020


def load(register, base, slot, here):
    """`ADRP` and `LDR` of the pointer in a slot."""
    return [H.adrp(base, slot, here), ADRP_LDR | (slot & 0xFFF) // 8 << 10 | base << 5 | register]


def jump(word, target, here):
    return word | ((target - here) >> 2) & 0x3FFFFFF


def stub_words(name, at):
    """The words of the selector stub at a label."""
    here, selector, send = at[name], at[STUBS[name]], at["got.other"]
    words = load(1, 1, selector, here)
    if name == "stub.b":  # authenticated
        return words + [H.adrp(17, send, here + 8), 0x91000000 | (send & 0xFFF) << 10 | 17 << 5 | 17, 0xF9400230,
                        BRAA, BRK, BRK]
    if name == "stub.c":  # 12 bytes
        return words + [jump(0x14000000, at["stub.send"], here + 8)]
    return words + load(16, 16, send, here + 8) + [BR_X16, BRK, BRK, BRK]


STUB_OFFSETS = {"stub.a": 0, "stub.b": 32, "stub.c": 72, "stub.d": 96}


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
    image = Opcodes() if form is None else H.Image(pointer_format=form, subtype=2 if form == 12 else 0)
    text = image.section("__TEXT", "__text", 4)
    text.label("main")
    for register, target in enumerate(TAKEN):
        text.label(f"use.{target}")
        address = at.get(target.split("+")[0], 0) + (4 if "+" in target else 0)
        text.u32(H.adr(register, address, at[f"use.{target}"]) if at else 0)
    for label, stub, tail in CALLS:
        text.label(label)
        here = at.get(label, 0)
        text.u32(jump(0x14000000 if tail else 0x94000000, at[stub], here) if at else 0)
    text.u32(RET)
    # A second function: a table branch that is neither checked nor clamped, its table in a reference place.
    text.label("table")
    for label, word_ in (("t.cmp", NOP), ("t.csel", NOP)):
        text.label(label).u32(word_)
    text.label("t.t")
    text.u32(H.adr(9, at["pad.after"], at["t.t"]) if at else 0)
    text.label("t.base")
    text.u32(H.adr(10, at["t.c"], at["t.base"]) if at else 0)
    text.label("t.load")
    text.u32(0x38600800 | 8 << 16 | 3 << 13 | 9 << 5 | 11, 0x8B000000 | 11 << 16 | 2 << 10 | 10 << 5 | 10,
             0xD61F0000 | 10 << 5)
    text.label("t.c")
    text.u32(RET)
    text.label("code.end")

    stubs = image.section("__TEXT", "__stubs", 4)
    stubs.label("stub.send")
    stubs.u32(*load(16, 16, at["got.other"], at["stub.send"]), BR_X16) if at else stubs.raw(bytes(12))
    selectors = image.section("__TEXT", "__objc_stubs", 32)
    start = 0
    for name, offset in STUB_OFFSETS.items():
        selectors.raw(bytes(offset - start)).label(name)
        words = stub_words(name, at) if at else [0] * (3 if name == "stub.c" else 8)
        selectors.u32(*words)
        start = offset + 4 * len(words)

    names = image.section("__TEXT", "__objc_methname", 1)
    for name, value in TEXTS.items():
        names.label(name).raw(value + b"\0")
    image.section("__TEXT", "__other", 1).label("elsewhere").raw(b"\0pour:\0")
    # A section of __TEXT is no reference place, whatever its name.
    image.section("__TEXT", "__objc_selrefs").label("text.selrefs").u64(0)

    for segment, name, words in SECTIONS:
        section = image.section(segment, name)
        for label, held in words:
            section.label(label)
            if held is None:
                section.u64(0)
            elif form is None:
                section.u64(at.get(held, 0) if not held.startswith("_") else 0)
            elif held.startswith("_"):
                section.bind(held)
            else:
                section.rebase(held, 0)

    objects = image.section("__DATA", "__objc_data")
    objects.label("klass")
    if form is None:
        objects.u64(at.get("metaklass", 0))
    else:
        objects.rebase("metaklass", 0)
    for name in ("lazy", "unlisted", "metaklass"):
        objects.label(name).u64(0)
    data = image.section("__DATA", "__data")
    data.label("protocol").u64(0)
    data.label("other.protocol").u64(0)
    return image


def rebases(data, addresses):
    """The rebase opcodes of pointers at these addresses of `__DATA_CONST` and `__DATA`."""
    out = bytearray([0x11])  # the type is a pointer
    for address in addresses:
        number, name = 1, "__DATA_CONST"
        if address >= struct.unpack_from("<Q", data, H.segment(data, "__DATA") + 24)[0]:
            number, name = 2, "__DATA"
        offset = address - struct.unpack_from("<Q", data, H.segment(data, name) + 24)[0]
        out.append(0x20 | number)
        out += H.uleb(offset)
        out.append(0x51)  # once
    assert len(out) < ROOM
    return bytes(out) + b"\0"


def assemble(form):
    first = layout({}, form).build()
    built = layout(first.addresses, form).build()
    assert built.addresses == first.addresses
    at, offset, data = dict(built.addresses), dict(built.offsets), bytearray(built.data)
    struct.pack_into("<I", data, H.header_of(data, "__TEXT", "__objc_methname") + 64, 2)
    header = H.header_of(data, "__TEXT", "__stubs")
    struct.pack_into("<I", data, header + 64, 8)
    struct.pack_into("<I", data, header + 72, 12)
    starts = H.uleb(at["main"] - B.BASE) + H.uleb(at["table"] - at["main"]) + b"\0"
    starts += bytes(-len(starts) % 8)
    struct.pack_into("<II", data, H.command(data, 0x26) + 8, len(data), len(starts))
    data += starts
    local = {label: held for _, _, words in SECTIONS for label, held in words
             if held is not None and not held.startswith("_")}
    local["klass"] = "metaklass"
    if form is None:
        stream = rebases(data, [at[label] for label in local])
        offset["rebases"] = len(data)
        struct.pack_into("<II", data, H.command(data, DYLD_INFO_ONLY) + 8, len(data), ROOM)
        data += stream.ljust(ROOM, b"\0")
    linkedit = H.segment(data, "__LINKEDIT")
    struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])
    return bytes(data), at, offset


BUILT = {name: assemble(form) for name, form in ((NAME, 6), (NAME_12, 12), (NAME_OPCODES, None))}


def adopt(name):
    """From here the helpers of cases.py speak of the image `name`."""
    global DATA, AT, OFFSET
    DATA, at, OFFSET = BUILT[name]
    AT = dict(at)
    for target in TAKEN:
        if "+" in target:
            AT[target] = AT[target.split("+")[0]] + 4
    AT["first+1"] = AT["first"] + 1
    first, size = struct.unpack_from("<QQ", DATA, H.header_of(DATA, "__DATA", "__data") + 32)
    H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, name
    H.PLACES, H.CODE = [("__DATA,__data", first, first + size, True)], (AT["main"], AT["code.end"])


# ------------------------------------------------------------------ what the contract says

ROLES = {"selectorReference": "selector", "classReference": "class", "protocolReference": "protocol"}
# The records of the image as built: slot -> (kind, what it leads to, the slot of the list that names that).
RECORDS = {
    "sel": ("selectorReference", "first", None), "sel.wide": ("selectorReference", "wide", None),
    "got.class": ("classReference", CLASS, None), "ref.class": ("classReference", CLASS, None),
    "ref.local": ("classReference", "klass", "list.class"), "ref.lazy": ("classReference", "lazy", "list.nl"),
    "super.meta": ("classReference", META, None), "super.local": ("classReference", "klass", "list.class"),
    "protoref": ("protocolReference", "protocol", "list.protocol"),
    "super.metalocal": ("classReference", "metaklass", "list.class"),
    "stubsel.a": ("selectorReference", "a", None), "stubsel.b": ("selectorReference", "b", None),
    "stubsel.c": ("selectorReference", "c", None),
}
CALLED = [("stubsel.a", "call.a"), ("stubsel.b", "call.b"), ("stubsel.c", "call.c"), ("stubsel.a", "call.tail")]
SELECTORS = {"first": "pour:", "wide": "\u00fcben:", "last": "last:", "a": "stubA:", "b": "stubB:", "c": "stubC:"}
WORDS = {label: (segment, section, held) for segment, section, words in SECTIONS for label, held in words}


def reference_place(label):
    """(segment, section) when the address of a label lies in a reference place."""
    base = label.split("+")[0]
    if base not in WORDS or WORDS[base][1] in ("__objc_classlist", "__objc_nlclslist", "__objc_protolist"):
        return None
    return WORDS[base][:2]


def as_built(name):
    adopt(name)
    records, slots = dict(RECORDS), {label: held for label, (_, _, held) in WORDS.items() if held is not None}
    slots["klass"] = "metaklass"
    calls = list(CALLED)
    if name == NAME_OPCODES:  # the slot of objc_msgSend holds no fixup, so no entry is a selector stub
        calls = []
        records = {label: record for label, record in records.items() if not label.startswith("stubsel")}  # no bind opcodes: a slot that would be bound holds no fixup
        records = {label: record for label, record in records.items() if not record[1].startswith("_")}
        slots = {label: held for label, held in slots.items() if not held.startswith("_")}
    return {"records": records, "slots": slots, "taken": list(TAKEN), "calls": calls}


plain_document = H.document


def document(model):
    records, slots = model["records"], model["slots"]
    facts = [(target, "formed", f"use.{target}", register) for register, target in enumerate(TAKEN)
             if target in model["taken"]]
    facts += [(slot, "selectorStub", call, 1) for slot, call in model["calls"]]
    # Every pointer slot of the image reaches what it leads to; a record that refers to it does, too.
    facts += [(held, "pointer", slot, None) for slot, held in slots.items() if not held.startswith("_")]
    facts += [(target, "record", slot, None) for slot, (_, target, *_) in records.items()
              if not target.startswith("_")]
    # What the second function does: its table branch, unless a case puts something else there.
    facts += model.get("second", [("pad.after", "formed", "t.t", 9), ("t.c", "formed", "t.base", 10),
                                  ("pad.after", "table", "t.load", 9)])
    made = plain_document({"proven": {}, "facts": [f for f in facts if not reference_place(f[0])], "reasons": {},
                           "code": {"functions": 2, "words": model.get("words", len(TAKEN) + len(CALLS) + 1 + 8), "data": 0, "refused": 0,
                                    "lookupFunctions": 0}, "captures": {"records": 0}})
    held: dict = {}
    for target, by, source, register in facts:
        if reference_place(target):
            held.setdefault(target, []).append((by, AT[source], register))
    rows: dict = {}
    for target in sorted(held, key=AT.get):
        start = target.split("+")[0]
        start = start if start in records else target
        segment, section = reference_place(target)
        if start not in records and section == "__got":
            made["elsewhere"]["other"] += 1
            continue
        rows.setdefault(start, []).extend((AT[target] - AT[start], by, source, register)
                                          for by, source, register in held[target])
    for start, uses in rows.items():
        segment, section = reference_place(start)
        row = {"address": hex(AT[start]), "section": f"{segment},{section}", "uses": [
            {"by": by, "from": hex(source), **({} if register is None else {"register": register}),
             **({"offset": offset} if offset else {})}
            for offset, by, source, register in sorted(uses, key=lambda u: (u[0], u[1], u[2]))]}
        if segment == "__DATA":
            row["writable"] = True
        if start not in records:
            reason = model.get("table", "tableExtent") if start == "pad.after" else "notRecognized"
            row.update(state="unknown", reason=reason)
            made["counts"]["unknown"][reason] = made["counts"]["unknown"].get(reason, 0) + 1
            made["records"].append(row)
            continue
        kind, target, listed, *said = records[start]
        row.update(state="proven", kind=kind, end=hex(AT[start] + 8))
        if listed:
            row["provenBy"] = [hex(AT[listed])]
        if kind == "selectorReference":
            row["selector"] = SELECTORS[target]
        made["counts"]["proven"][kind] = made["counts"]["proven"].get(kind, 0) + 1
        made["records"].append(row)
        found = {"form": "bind", "symbol": target[1:]} if target.startswith("_") else \
            {"form": "absolute", "address": hex(AT[target]), "targetKind": "data"}
        role = said[0] if said else \
            "metaclass" if kind == "classReference" and target in (META, "metaklass") else ROLES[kind]
        made["references"].append({"record": hex(AT[start]), "offset": 0, "width": 8, "role": role, **found})
    made["records"].sort(key=lambda row: int(row["address"], 16))
    made["references"].sort(key=lambda row: int(row["record"], 16))
    made["counts"]["references"] = len(made["references"])
    return made


H.document, H.CASES = document, []


def case(name, rule, edits=(), proves=None, gone=(), image=NAME, slots=None, taken=None, calls=None, table=None, second=None,
         words=None):
    """`proves` are records that the image as built has not or has otherwise, `gone` slots whose record is not
    proven any more, `slots` what a slot leads to instead (None: it holds no fixup)."""
    expected = as_built(image)
    for label in gone:
        del expected["records"][label]
    expected["records"].update(proves or {})
    for label, held in (slots or {}).items():
        expected["slots"].pop(label, None)
        if held is not None:
            expected["slots"][label] = held
    if taken is not None:
        expected["taken"] = taken
    if table:
        expected["table"] = table
    if calls is not None:
        expected["calls"] = calls
    if second is not None:
        expected["second"] = second
    if words is not None:
        expected["words"] = words

    def change(model):
        model.clear()
        model.update(expected)

    H.case(f"{image.replace('synthetic-', '')}-{name}", rule, edits, change)


def value_of(label):
    return struct.unpack_from("<Q", DATA, OFFSET[label])[0]


def put(label, value):
    return [OFFSET[label], struct.pack("<Q", value).hex()]


def lead(label, target, form=6):
    """The rebase of a slot, led to another label."""
    width = 43 if form == 12 else 36
    address = AT[target] - (0 if form == 2 else B.BASE)
    return put(label, value_of(label) >> width << width | address)


def bind_as(label, other):
    """The bind of a slot, with the import of the bind of another."""
    return put(label, value_of(label) & ~0xFFFFFF | value_of(other) & 0xFFFFFF)


def binds(label, other):
    """The bind of another slot in place of the rebase of this one; the chain goes on as before."""
    return put(label, value_of(other) & ~(0xFFF << 51) | value_of(label) & (0xFFF << 51))


adopt(NAME)
H.BASE = as_built(NAME)
case("image-as-built", "2, 5.16, and (4) an unchecked table in a reference place")
case("selector-outside-the-method-names", "5.16 a lies in __objc_methname", [lead("sel", "elsewhere")],
     gone=["sel"], slots={"sel": "elsewhere"})
case("selector-inside-a-text", "5.16 the byte before a is zero", [lead("sel", "first+1")], gone=["sel"],
     slots={"sel": "first+1"})
case("selector-of-no-byte", "5.16 at least one byte", [lead("sel", "empty")], gone=["sel"], slots={"sel": "empty"})
case("selector-of-malformed-utf-8", "5.16 well-formed UTF-8", [lead("sel", "bad")], gone=["sel"],
     slots={"sel": "bad"})
case("selector-of-the-last-text", "5.16 the zero byte lies in the section", [lead("sel", "last")],
     proves={"sel": ("selectorReference", "last", None)}, slots={"sel": "last"})
NAMES = H.header_of(DATA, "__TEXT", "__objc_methname")
SIZE, = struct.unpack_from("<Q", DATA, NAMES + 40)
case("method-names-end-before-the-zero-byte", "5.16 the zero byte lies in the section",
     [lead("sel", "last"), [NAMES + 40, struct.pack("<Q", SIZE - 1).hex()]], gone=["sel"], slots={"sel": "last"})
case("method-names-of-another-type", "5.16 the type of __objc_methname is 2",
     [[NAMES + 64, struct.pack("<I", 0).hex()]], gone=["sel", "sel.wide", "stubsel.a", "stubsel.b", "stubsel.c"])
case("selector-slot-that-binds", "5.16 a selectorReference resolves to an address", [binds("sel", "ref.class")],
     gone=["sel"], slots={"sel": CLASS})
case("slot-that-is-declined", "5.16 M does not decline the slot", [put("sel", value_of("sel") | 0x80 << 36)],
     gone=["sel"], slots={"sel": None})
case("slot-that-nothing-reaches", "5 tried only at a reached address", [H.put("use.sel", NOP),
     H.put("use.sel+4", NOP)], gone=["sel"], taken=[t for t in TAKEN if t not in ("sel", "sel+4")])
case("class-symbol-with-no-name", "5.16 begins with OBJC_CLASS_$_ and goes on", [bind_as("ref.class", "got.bare")],
     gone=["ref.class"], slots={"ref.class": BARE})
case("class-slot-of-another-symbol", "5.16 the symbol of a class", [bind_as("ref.class", "got.other")],
     gone=["ref.class"], slots={"ref.class": OTHER})
case("metaclass-in-classrefs", "5.16 a metaclass only in __objc_superrefs", [bind_as("ref.class", "got.meta")],
     gone=["ref.class"], slots={"ref.class": META})
case("metaclass-in-the-got", "5.16 a metaclass only in __objc_superrefs", [bind_as("got.class", "got.meta")],
     gone=["got.class"], slots={"got.class": META})
case("class-in-superrefs", "5.16 one of the two", [bind_as("super.meta", "got.class")],
     proves={"super.meta": ("classReference", CLASS, None)}, slots={"super.meta": CLASS})
case("class-bound-with-an-addend", "5.16 with the addend 0", [put("ref.class", value_of("ref.class") | 1 << 24)],
     gone=["ref.class"], slots={"ref.class": None})
case("class-that-no-list-names", "5.16 a listed class", [lead("ref.local", "unlisted")], gone=["ref.local"],
     slots={"ref.local": "unlisted"})
case("superclass-that-no-list-names", "5.16 a listed class", [lead("super.local", "unlisted")],
     gone=["super.local"], slots={"super.local": "unlisted"})
case("class-that-both-lists-name", "6.1 the lowest slot of a list", [lead("list.nl", "klass")], gone=["ref.lazy"],
     slots={"list.nl": "klass"})
case("protocol-that-no-list-names", "5.16 a listed protocol", [lead("protoref", "other.protocol")],
     gone=["protoref"], slots={"protoref": "other.protocol"})
case("protocol-slot-that-binds", "5.16 a protocolReference resolves to an address", [binds("protoref", "ref.class")],
     gone=["protoref"], slots={"protoref": CLASS})
case("class-as-a-protocol", "5.16 a listed protocol, not a class", [lead("protoref", "klass")], gone=["protoref"],
     slots={"protoref": "klass"})
case("protocol-as-a-class", "5.16 a listed class, not a protocol", [lead("ref.local", "protocol")],
     gone=["ref.local"], slots={"ref.local": "protocol"})

# ---- metaclasses and lists
case("superclass-that-is-no-listed-metaclass", "5.16 a listed metaclass", [lead("super.metalocal", "unlisted")],
     gone=["super.metalocal"], slots={"super.metalocal": "unlisted"})
case("class-whose-first-word-leads-elsewhere", "5.16 the slot at a listed class", [lead("klass", "unlisted")],
     gone=["super.metalocal"], slots={"klass": "unlisted"})
case("metaclass-of-the-image-in-classrefs", "5.16 a metaclass only in __objc_superrefs",
     [lead("ref.local", "metaklass")], gone=["ref.local"], slots={"ref.local": "metaklass"})
case("list-slot-that-binds", "5.16 one that does not resolve to an address is left out",
     [binds("list.class", "got.class")], gone=["ref.local", "super.local", "super.metalocal"],
     slots={"list.class": None})
PROTOLIST = H.header_of(DATA, "__DATA_CONST", "__objc_protolist")
case("list-slot-that-its-section-cuts", "5.16 the slots lie wholly inside the list",
     [[PROTOLIST + 40, struct.pack("<Q", 4).hex()]], gone=["protoref"])

# ---- the last readings of §5.16
case("target-of-a-proven-record", "5.16 (1) the target is reached, with the use record",
     [lead("sel.wide", "last")], proves={"sel.wide": ("selectorReference", "last", None)}, slots={"sel.wide": "last"})
# `lazy` is listed by __objc_nlclslist; as the first word of `klass` it is a metaclass of it, too.
case("superclass-that-is-a-class-and-a-metaclass", "5.16 (2) in __objc_superrefs it counts as the metaclass",
     [lead("klass", "lazy"), lead("super.local", "lazy")], gone=["super.metalocal"],
     proves={"super.local": ("classReference", "lazy", "list.class", "metaclass")},
     slots={"klass": "lazy", "super.local": "lazy"})
case("class-that-is-a-metaclass-elsewhere", "5.16 (2) elsewhere only listed classes count",
     [lead("klass", "lazy")], gone=["super.metalocal"], slots={"klass": "lazy"})

# ---- selector stubs
WITHOUT = {name: [call for call in CALLED if call[0] != name] for name in ("stubsel.a", "stubsel.b", "stubsel.c")}


def stub_case(name, rule, edits, gone, calls, **more):
    case(name, rule, edits, gone=gone, calls=calls, **more)


def word(label, value, more=0):
    return [OFFSET[label] + more, struct.pack("<I", value).hex()]


case("stub-that-no-call-reaches", "5.16 an address that only stubs without a call use is not reached",
     [H.put("call.b", NOP)], gone=["stubsel.b"], calls=WITHOUT["stubsel.b"])
stub_case("stub-with-another-break", "5.16 the words are those of one of these", [word("stub.a", BRK & ~0x20, 20)],
          ["stubsel.a"], WITHOUT["stubsel.a"])
stub_case("stub-that-sends-through-another-slot", "5.16 the slot resolves to objc_msgSend",
          [word("stub.a", load(16, 16, AT["got.class"], AT["stub.a"] + 8)[1], 12)], ["stubsel.a"],
          WITHOUT["stubsel.a"])
stub_case("authenticated-stub-that-branches-otherwise", "5.16 BRAA X16, X17", [word("stub.b", BRAA - 1, 20)],
          ["stubsel.b"], WITHOUT["stubsel.b"])
stub_case("short-stub-that-leads-to-no-import-stub", "5.16 t is an import stub that leads to objc_msgSend",
          [word("stub.c", jump(0x14000000, AT["stub.send"] + 4, AT["stub.c"] + 8), 8)], ["stubsel.c"],
          WITHOUT["stubsel.c"])
SEND = AT["got.other"]
stub_case("stub-with-a-shifted-add", "5.16 (3) no ADD is shifted",
          [word("stub.b", 0x91400000 | (SEND & 0xFFF) << 10 | 17 << 5 | 17, 12)], ["stubsel.b"], WITHOUT["stubsel.b"])
case("clamped-table-in-a-reference-place", "5.16 (4) the reason that it would have in the strings",
     [H.put("t.cmp", 0xF100001F | 3 << 10 | 8 << 5), H.put("t.csel", 0x9A800000 | 31 << 16 | 9 << 12 | 8 << 5 | 8)],
     table="tableUse")
INSIDE = jump(0x94000000, AT["stub.a"] + 4, AT["call.a"])
case("call-into-a-stub", "5.16 the target is the start of a selector stub", [H.put("call.a", INSIDE)],
     calls=[call for call in CALLED if call[1] != "call.a"])

# The second function becomes a stub of 12 bytes that stands inside the code: __text ends after it and
# __objc_stubs is those three words. It is called, so its slot has the use selectorStub from the call; and its own
# LDR is a word of the code like any other, a use `accessed`. No other entry is a selector stub any more, and what
# followed in the second function is outside the code.
TEXT = H.header_of(DATA, "__TEXT", "__text")
SELECTOR_STUBS = H.header_of(DATA, "__TEXT", "__objc_stubs")
INNER = load(1, 1, AT["stubsel.c"], AT["table"]) + [jump(0x14000000, AT["stub.send"], AT["table"] + 8)]
case("stub-inside-the-code-that-is-a-short-function", "5.16 a stub inside the code: the call and its own LDR",
     [word("table", INNER[0]), word("table", INNER[1], 4), word("table", INNER[2], 8),
      H.put("call.b", jump(0x94000000, AT["table"], AT["call.b"])),
      [TEXT + 40, struct.pack("<Q", AT["table"] + 12 - AT["main"]).hex()],
      [SELECTOR_STUBS + 32, struct.pack("<2QI", AT["table"], 12, OFFSET["table"]).hex()]],
     gone=["stubsel.a", "stubsel.b"], calls=[("stubsel.c", "call.b")],
     second=[("stubsel.c", "accessed", "t.csel", 1)], words=len(TAKEN) + len(CALLS) + 1 + 3)

adopt(NAME_12)
H.BASE = as_built(NAME_12)
case("image-as-built", "5.16 the format 12", image=NAME_12)
case("slot-with-authentication", "5.16 no authentication",
     [put("sel", 1 << 63 | value_of("sel") & (0x7FF << 51) | (AT["first"] - B.BASE))], gone=["sel"], image=NAME_12)

adopt(NAME_OPCODES)
H.BASE = as_built(NAME_OPCODES)
LOCAL = [label for label, held in as_built(NAME_OPCODES)["slots"].items()]


def stream(moved=(), added=()):
    """The rebase opcodes with some slots moved by so many bytes, and some added."""
    moved = dict(moved)
    return [OFFSET["rebases"], rebases(DATA, [AT[label] + moved.get(label, 0) for label in LOCAL]
                                       + [AT[label] + more for label, more in added]).hex()]


case("image-as-built", "5.16 with opcodes", image=NAME_OPCODES)
case("slot-not-at-a-multiple-of-8", "5.16 at a multiple of 8", [stream(moved={"sel": 4})], gone=["sel"],
     image=NAME_OPCODES, slots={"sel": None})
case("slot-4-bytes-before", "5.16 no other slot starts less than 8 bytes from its start",
     [stream(added=[("sel", -4)])], gone=["sel"], image=NAME_OPCODES, slots={"sel": None})
case("slot-4-bytes-after", "5.16 no other slot starts less than 8 bytes from its start",
     [stream(added=[("sel", 4)])], gone=["sel"], image=NAME_OPCODES, slots={"sel": None})
case("slot-8-bytes-before", "5.16 no other slot starts less than 8 bytes from its start",
     [stream(added=[("sel", -8)])], image=NAME_OPCODES)
case("list-slot-not-at-a-multiple-of-8", "5.16 at a multiple of 8 from the start of the list",
     [stream(moved={"list.protocol": 4})], gone=["protoref"], image=NAME_OPCODES, slots={"list.protocol": None})


def built_document(name):
    return H.document(as_built(name))


IMAGES = [(name, "references", lambda name=name: built_document(name)) for name in BUILT]
