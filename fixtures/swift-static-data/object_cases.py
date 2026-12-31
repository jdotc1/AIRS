"""The fifth hand-made image of the static data reader: static arrays and objects, type layouts and the flow
that they need.

As in pattern_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. No reader is run. cases.py writes what
this file makes; it is not run by itself.

The model states calls and records; cells and the facts of lookups follow from the lookups it lists.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_object_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

B = H.B
NAME = "synthetic-objects"
RET, NOP = H.RET, H.NOP

COMPLETE = "$ss20__StaticArrayStorageCN"
IMMORTAL = "_swiftImmortalRefCount"
CLASS_SYMBOL = "$ss23_ContiguousArrayStorageCMn"
CLASS_NAME = "Swift._ContiguousArrayStorage"
# symbol of each stub
STUBS = {"get": H.GET, "init": "_swift_initStaticObject", "tuple2": "_swift_getTupleTypeLayout2",
         "tuple3": "_swift_getTupleTypeLayout3", "enum": "_swift_initEnumMetadataSingleCase",
         "struct": "_swift_initStructMetadata", "tuple": "_swift_getTupleTypeLayout"}
# name in __got: symbol, without the underscore of the image
SLOTS = {"wv": "$sSiWV", "mn": "$sSiMn", "int32": "$ss5Int32VMn", "class": CLASS_SYMBOL}

# §5.10: element type: (its text in the name, stride, how M spells it)
ELEMENTS = {
    "Si": ("Si", 8, "Swift.Int"), "Su": ("Su", 8, "Swift.UInt"), "Sd": ("Sd", 8, "Swift.Double"),
    "Int64": ("s5Int64V", 8, "Swift.Int64"), "UInt64": ("s6UInt64V", 8, "Swift.UInt64"),
    "Sf": ("Sf", 4, "Swift.Float"), "Int32": ("s5Int32V", 4, "Swift.Int32"),
    "UInt32": ("s6UInt32V", 4, "Swift.UInt32"), "Int16": ("s5Int16V", 2, "Swift.Int16"),
    "UInt16": ("s6UInt16V", 2, "Swift.UInt16"), "Sb": ("Sb", 1, "Swift.Bool"), "Int8": ("s4Int8V", 1, "Swift.Int8"),
    "UInt8": ("s5UInt8V", 1, "Swift.UInt8"), "SS": ("SS", 16, "Swift.String"),
    "Static": ("s12StaticStringV", 24, "Swift.StaticString"),
}
HEAD, TAIL = "s23_ContiguousArrayStorageCy", "G"
# name of a type: (the parts of the mangled name, text). A part (2, slot) is a symbolic reference.
TYPES = {key: ([HEAD + text + TAIL], f"{CLASS_NAME}<{spelled}>") for key, (text, _, spelled) in ELEMENTS.items()}
TYPES["byDescriptor"] = ([HEAD, (2, "int32"), TAIL], f"{CLASS_NAME}<Swift.Int32>")
TYPES["classByDescriptor"] = ([(2, "class"), "ySi" + TAIL], f"{CLASS_NAME}<Swift.Int>")
TYPES["unknown"] = ([HEAD + "4Demo1PV" + TAIL], f"{CLASS_NAME}<Demo.P>")
STRIDE = {key: stride for key, (_, stride, _) in ELEMENTS.items()}
STRIDE.update(byDescriptor=4, classByDescriptor=8)
TEXT_OF = {key: text for key, (text, _, _) in ELEMENTS.items()}
TEXT_OF.update(byDescriptor="s5Int32V", classByDescriptor="Si")

# object: the type whose elements it has, and its count
OBJECTS = {key: (key, 2 if key == "SS" else 1) for key in TYPES}
OBJECTS.update({key: ("Si", 1) for key in ("low", "high", "call", "fwd", "meet", "over")})
# type layouts: size, stride, flags, extra inhabitants
LAYOUTS = {name: (8, 8, 7, 0) for name in "acdefghi"}
LAYOUTS["b"] = (1, 1, 0, 254)


# ------------------------------------------------------------------ the code


FUNCTIONS: dict = {}
FORMED = []      # (target, label of the instruction, register)
LOOKUPS = {}     # label of the call: (cell, reference, register of the cell, register of the reference)
INITS = {}       # object: labels of the calls that initialize it
LAYOUT_USES = []  # (layout, label of the call, register)
ACCESSED = []    # (slot, label of the load, register)
IMPORTED = []    # (label of the call, register, slot, symbol)


def adr(label, register, target):
    FORMED.append((target, label, register))
    return (label, H.address(register, target))


def call(label, target):
    return (label, H.bl(target))


def lookup(label, cell, reference, helper="fn.helper", registers=(0, 1)):
    c, r = registers
    LOOKUPS[label] = (cell, reference, c, r)
    return [adr(f"{label}.c", c, cell), adr(f"{label}.r", r, reference), call(label, helper)]


def typed(label, key, **more):
    return lookup(label, f"cell.{key}", f"ref.{key}", **more)


def initialize(label, name):
    INITS.setdefault(name, []).append(label)
    return [adr(f"{label}.o", 1, f"{name}.v"), call(label, "stub.init")]


def initializer(name):
    """A short function that only initializes one object; its call is a tail call."""
    label = f"init.{name}"
    INITS.setdefault(name, []).append(label)
    return [adr(f"{label}.o", 1, f"{name}.v"), (label, H.b("stub.init"))]


def functions():
    FUNCTIONS["main"] = [RET]
    FUNCTIONS["fn.helper"] = H.lookup_helper("stub.get")
    # Longer than a short function: the cell arrives in x2 and the reference in x3.
    FUNCTIONS["fn.forward"] = [H.mov(0, 2), H.mov(1, 3)] + [NOP] * 15 + [("forward.b", H.b("fn.helper"))]
    FUNCTIONS["fn.low"] = initializer("low")
    FUNCTIONS["fn.useLow"] = typed("useLow", "Si") + [call("useLow.i", "fn.low"), RET]
    FUNCTIONS["fn.objects"] = [word for key in TYPES for word in typed(f"of.{key}", key) + initialize(f"init.{key}", key)]
    FUNCTIONS["fn.objects"].append(RET)
    FUNCTIONS["fn.useCall"] = typed("useCall", "Si") + [("useCall.n", NOP)] + initialize("init.call", "call") + [RET]
    FUNCTIONS["fn.useForward"] = (typed("useForward", "Si", helper="fn.forward", registers=(2, 3))
                               + initialize("init.fwd", "fwd") + [RET])
    FUNCTIONS["fn.useHigh"] = typed("useHigh", "Si") + [call("useHigh.i", "fn.high"), RET]
    FUNCTIONS["fn.useHighToo"] = typed("useHighToo", "Si") + [call("useHighToo.i", "fn.high"), RET]
    FUNCTIONS["fn.meet"] = ([("meet.z", H.cbz(3, "meet.L"))] + typed("meet.first", "Si") + [H.b("meet.M")]
                         + [("meet.L", adr("meet.second.c", 0, "cell.Si")), adr("meet.second.r", 1, "ref.Si"),
                            ("meet.n", NOP), call("meet.second", "fn.helper")]
                         + [("meet.M", adr("init.meet.o", 1, "meet.v")), call("init.meet", "stub.init"), RET])
    LOOKUPS["meet.second"] = ("cell.Si", "ref.Si", 0, 1)
    INITS["meet"] = ["init.meet"]
    FUNCTIONS["fn.useOver"] = typed("useOver", "Si") + initialize("init.over", "over") + [RET]
    FUNCTIONS["fn.useCell"] = lookup("useCell", "cell.over", "ref.Si") + [RET]
    FUNCTIONS["fn.usePlain"] = initialize("init.plain", "plain") + [RET]
    # 0xDAC143E8: XPACI X8.
    FUNCTIONS["fn.signed"] = ([adr("signed.c", 0, "cell.signed"), adr("signed.r", 1, "ref.Si"), ("signed.w", 0xDAC143E8),
                            call("signed", "fn.helper"), RET])
    LOOKUPS["signed"] = ("cell.signed", "ref.Si", 0, 1)
    # 0xDAC10128: PACIA X8, X9.
    FUNCTIONS["fn.signer"] = [("signer.w", 0xDAC10128), RET]
    FUNCTIONS["fn.useSigner"] = [adr("useSigner.c", 0, "cell.signer"), adr("useSigner.r", 1, "ref.Si"),
                              call("useSigner.s", "fn.signer"), call("useSigner", "fn.helper"), RET]
    LOOKUPS["useSigner"] = ("cell.signer", "ref.Si", 0, 1)

    FUNCTIONS["fn.complete"] = [adr("complete.a", 0, "comp.used"), RET]

    def layouts(label, stub, *held):
        words = []
        for register, name in held:
            words.append(adr(f"{label}.x{register}", register, name))
            LAYOUT_USES.append((name, label, register))
        return words + [call(label, stub)]

    FUNCTIONS["fn.tuple2"] = layouts("tuple2", "stub.tuple2", (1, "layout.a"), (2, "layout.b")) + [RET]
    FUNCTIONS["fn.tuple3"] = layouts("tuple3", "stub.tuple3", (1, "layout.c"), (2, "layout.d"), (3, "layout.e")) + [RET]
    FUNCTIONS["fn.enum"] = layouts("enum", "stub.enum", (2, "layout.a")) + [RET]
    for label, first, second in (("struct", "layout.f", "layout.g"), ("tuple", "layout.h", "layout.i")):
        FUNCTIONS[f"fn.of.{label}"] = [
            H.SUB_SP32, adr(f"{label}.first", 8, first), H.str_(8, 31, 0), adr(f"{label}.second", 9, second),
            H.str_(9, 31, 8), (f"{label}.n", 0x52800042), (f"{label}.a", H.add(3, 31, 0)),
            call(label, f"stub.{label}"), H.ADD_SP32, RET]
        LAYOUT_USES.extend([(first, label, 3), (second, label, 3)])
    for label, slot, offset in (("imported", "slot.wv", 64), ("other", "slot.mn", 64), ("moved", "slot.wv", 72)):
        ACCESSED.append((slot, f"{label}.load", 8))
        FUNCTIONS[f"fn.{label}"] = [
            (f"{label}.page", lambda pc, at, slot=slot: H.adrp(8, at[slot], pc)),
            (f"{label}.load", lambda pc, at, slot=slot: H.ldr(8, 8, at[slot] & 0xFFF)),
            (f"{label}.add", H.add(2, 8, offset)), call(label, "stub.enum"), RET]
    IMPORTED.append(("imported", 2, "slot.wv", "$sSiWV"))
    FUNCTIONS["fn.high"] = initializer("high")


functions()


# ------------------------------------------------------------------ the image


def emit_object(data, name, kind, count):
    data.align(8).label(name).u64(0).label(f"{name}.v").u64(0, 0)
    data.label(f"{name}.count").u64(count, 2 * count)
    if kind == "SS":
        # Data, code, a symbol, and a tagged word: the address of a long string less 32, with bit 63 set.
        data.rebase("target.data").rebase("main").bind("_$sSSN").rebase("target.string", (0x80 << 36) - 32)
    elif kind == "unknown":
        data.u64(0)
    elif name == "Int32":
        data.bind("_$sSSN")  # starts at the first element and ends four bytes after the array
    else:
        data.raw(bytes(range(1, 1 + STRIDE[kind] * count))).align(8)
    if name == "Si":
        data.label("Si.after").bind("_$sSSN")  # starts where the array ends


def layout(at):
    image = H.Image()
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
    for name in STUBS:
        stubs.label(f"stub.{name}")
        if not at:
            stubs.raw(bytes(12))
            continue
        here, slot = at[f"stub.{name}"], at[f"slot.stub.{name}"]
        stubs.u32(H.adrp(16, slot, here), H.ldr(16, 16, slot & 0xFFF), 0xD61F0200)

    const = image.section("__TEXT", "__const")
    for name, (size, stride, flags, inhabitants) in LAYOUTS.items():
        const.align(8).label(f"layout.{name}").u64(size, stride).u32(flags, inhabitants)
    # A layout that starts four bytes past a multiple of eight.
    const.align(8).label("odd").u32(0).u64(1, 1).u32(0, 0)
    for key, (parts, _) in TYPES.items():
        length = sum(5 if isinstance(part, tuple) else len(part) for part in parts)
        const.align(8).label(f"ref.{key}").rel(f"name.{key}").u32(length)

    names = image.section("__TEXT", "__swift5_typeref", 2)
    for key, (parts, _) in TYPES.items():
        names.label(f"name.{key}").mangled(*[(part[0], f"slot.{part[1]}") if isinstance(part, tuple) else part
                                              for part in parts])

    got = image.section("__DATA_CONST", "__got")
    for name, symbol in STUBS.items():
        got.label(f"slot.stub.{name}").bind(symbol)
    for name, symbol in SLOTS.items():
        got.label(f"slot.{name}").bind("_" + symbol)

    data = image.section("__DATA", "__data")
    for key in [*TYPES, "signed", "signer"]:
        data.label(f"cell.{key}").u64(0)
    for name, (kind, count) in OBJECTS.items():
        emit_object(data, name, kind, count)
        if name == "over":
            data.label("cell.over").u64(0)  # directly after the elements of `over`
    data.align(8).label("plain").u64(0).label("plain.v").u64(0, 0, 0, 0)
    for name, capacity in (("comp.one", 2), ("comp.used", 3), ("comp.odd", 2)):
        data.align(8)
        if name == "comp.odd":
            data.u32(0)
        data.label(name).bind("_" + COMPLETE).label(f"{name}.immortal").bind("_" + IMMORTAL)
        data.label(f"{name}.count").u64(1, capacity, 7)
    data.align(8).label("target.data").u64(0)
    data.label("target.string").u64(0)
    return image


def assemble():
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data = built.addresses, bytearray(built.data)
    header = H.header_of(data, "__TEXT", "__stubs")
    struct.pack_into("<I", data, header + 64, 8)
    struct.pack_into("<I", data, header + 72, 12)
    starts, previous = bytearray(), B.BASE
    for name in FUNCTIONS:
        starts += H.uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    for number, blob in ((0x26, bytes(starts)), (0x29, b"")):
        struct.pack_into("<II", data, H.command(data, number) + 8, len(data), len(blob))
        data += blob
    linkedit = H.segment(data, "__LINKEDIT")
    size = len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0]
    struct.pack_into("<Q", data, linkedit + 48, size)
    return bytes(data), at, dict(built.offsets)


DATA, AT, OFFSET = assemble()
assert AT["layout.a"] % 8 == 0 and AT["comp.odd"] % 8 == 4
assert AT["cell.over"] == AT["over.v"] + 40
assert AT["fn.low"] < AT["fn.useLow"] and AT["fn.high"] > AT["fn.useHighToo"]


# ------------------------------------------------------------------ what the contract says


def adopt():
    places = []
    for segment, section, writable in (("__TEXT", "__const", False), ("__TEXT", "__swift5_typeref", False),
                                       ("__DATA", "__data", True)):
        first, size = struct.unpack_from("<QQ", DATA, H.header_of(DATA, segment, section) + 32)
        places.append((f"{segment},{section}", first, first + size, writable))
    H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, NAME
    H.PLACES, H.CODE = places, (AT["main"], AT["code.end"])


adopt()


def pointer(label, name, role, offset, target=None, symbol=None, declined=None):
    """A reference of an object: a pointer slot."""
    keys = {"offset": offset, "width": 8, "form": "bind" if symbol else "absolute", "role": role}
    if target:
        keys["address"] = hex(AT[target])
        keys["targetKind"] = "code" if target == "main" else "data"
    if symbol:
        keys["symbol"] = symbol
    if declined:
        keys["declined"] = declined
    return (offset, keys, target)


def type_record(key):
    """The typeName and the typeNameReference of one type."""
    parts, spelled = TYPES[key]
    mangled, references, made, at = "", [], [], 0
    for part in parts:
        if isinstance(part, tuple):
            slot = hex(AT[f"slot.{part[1]}"])
            symbol = SLOTS[part[1]]
            references.append(H.reference(at + 1, "symbolic", None, control=2, slot=slot, indirect=True,
                                          symbol=symbol, targetKind="typeDescriptor"))
            made.append({"form": "indirect", "kind": "nominal", "symbol": symbol,
                         "name": CLASS_NAME if part[1] == "class" else "Swift.Int32"})
            mangled, at = mangled + "_____", at + 5
        else:
            mangled, at = mangled + part, at + len(part)
    name = H.record("typeName", at + 1, references, name=H.type_name(mangled, spelled, made))
    return name, H.record("typeNameReference", 8, [H.name_of(f"name.{key}")], [f"name.{key}"])


def array(name, kind, count, calls, references=()):
    stride = STRIDE[kind]
    return H.record("staticArray", 40 + count * stride, references, [*calls, f"ref.{OBJECTS[name][0]}"],
                    addressPoint=hex(AT[f"{name}.v"]), count=count, stride=stride, element=TEXT_OF[kind])


def array_header(name, key, calls, count=1):
    return H.record("staticArrayHeader", 40, proof=[*calls, f"ref.{key}"], addressPoint=hex(AT[f"{name}.v"]),
                    count=count)


def object_header(name, calls):
    return H.record("staticObjectHeader", 24, proof=calls, addressPoint=hex(AT[f"{name}.v"]))


def complete(name, count=1):
    return H.record("staticArrayHeader", 32,
                    [pointer(name, name, "metadata", 0, symbol=COMPLETE),
                     pointer(name, name, "referenceCount", 8, symbol=IMMORTAL)],
                    [name, f"{name}.immortal"], count=count)


def type_layout(name):
    size, stride, flags, inhabitants = LAYOUTS[name]
    calls = [label for target, label, _ in LAYOUT_USES if target == f"layout.{name}"]
    made = H.record("typeLayout", 24, proof=calls, stride=stride, flags=hex(flags), extraInhabitants=inhabitants)
    made["more"]["size"] = size  # not the 24 bytes of the record
    return made


def string_elements():
    return [pointer("SS", "SS", "element", 40, "target.data"), pointer("SS", "SS", "element", 48, "main"),
            pointer("SS", "SS", "element", 56, symbol="$sSSN"),
            pointer("SS", "SS", "element", 64, declined="taggedPointer")]


def base_model():
    proven = {}
    for key in TYPES:
        proven[f"name.{key}"], proven[f"ref.{key}"] = type_record(key)
    for name, (kind, count) in OBJECTS.items():
        references = ()
        if name == "SS":
            references = string_elements()
        if name == "Int32":
            references = [pointer(name, name, "element", 40, symbol="$sSSN")]
        if kind == "unknown":
            proven[name] = array_header(name, kind, INITS[name])
        else:
            proven[name] = array(name, kind, count, INITS[name], references)
    proven["plain"] = object_header("plain", INITS["plain"])
    proven["comp.one"], proven["comp.used"] = complete("comp.one"), complete("comp.used")
    for name in LAYOUTS:
        proven[f"layout.{name}"] = type_layout(name)
    facts = [("target.data", "pointer", ("SS.v", 32), None), ("main", "pointer", ("SS.v", 40), None)]
    facts += [(f"{name}.v", "initialized", label, 1) for name, labels in INITS.items() for label in labels]
    facts += [(target, "layout", label, register) for target, label, register in LAYOUT_USES]
    facts += [(slot, "accessed", label, register) for slot, label, register in ACCESSED]
    return {"proven": proven, "facts": facts, "formed": list(FORMED), "lookups": dict(LOOKUPS),
            "imported": list(IMPORTED), "reasons": {}, "captures": {"records": 0},
            "code": {"functions": len(FUNCTIONS), "words": sum(len(words) for words in FUNCTIONS.values()),
                     "data": 0, "refused": 0, "lookupFunctions": 2}}


def derived(model):
    """The model with the cells and the facts that follow from its lookups and its formed addresses."""
    proven, facts = dict(model["proven"]), list(model["facts"])
    facts += [(target, "formed", label, register) for target, label, register in model["formed"]]
    cells: dict = {}
    for label, (cell, reference, c, r) in model["lookups"].items():
        facts += [(cell, "cell", label, c), (reference, "reference", label, r)]
        cells.setdefault(cell, []).append((label, reference))
    for cell, found in cells.items():
        if cell not in model["reasons"]:
            reference = found[0][1]
            proven[cell] = H.record("typeNameCell", 8, proof=[*[label for label, _ in found], reference],
                                    lookup=hex(AT[reference]))
    return {**model, "proven": proven, "facts": facts}


# A fact of a slot in the elements of an array names it by its offset from `v`.
AT.update({("SS.v", 32): AT["SS.v"] + 32, ("SS.v", 40): AT["SS.v"] + 40})
plain_document = H.document


def document(model):
    made = plain_document(derived(model))
    if model["imported"]:  # §6.4
        rows = sorted((AT[label], register, AT[slot], symbol) for label, register, slot, symbol in model["imported"])
        made["importedLayouts"] = [{"from": hex(source), "register": register, "slot": hex(slot), "symbol": symbol,
                                    "offset": 64} for source, register, slot, symbol in rows]
    return made


H.document = document
H.BASE, H.CASES = base_model(), []


def case(name, rule, edits=(), change=None):
    H.case(name, rule, edits, change)


def word(label, value):
    """An edit of the instruction at `label`."""
    return H.put(label, value)


def quad(label, value, delta=0):
    return [OFFSET[label] + delta, struct.pack("<Q", value).hex()]


def half(label, value, delta=0):
    return [OFFSET[label] + delta, struct.pack("<I", value).hex()]


def symbol_of_slot(slot, other):
    """The bind at `slot` with the import of the bind at `other`."""
    ordinal = struct.unpack_from("<I", DATA, OFFSET[other])[0]
    return [OFFSET[slot], struct.pack("<I", ordinal).hex()]


def without_facts(model, *labels):
    model["facts"] = [f for f in model["facts"] if f[2] not in labels]
    model["formed"] = [f for f in model["formed"] if f[1] not in labels]


def lose_layouts(model, *names):
    for name in names:
        del model["proven"][f"layout.{name}"]


def lose_lookup(model, call_label):
    del model["lookups"][call_label]


def header_instead(name, calls=None):
    """`name` has no reference any more."""
    def change(model):
        model["proven"][name] = object_header(name, calls or INITS[name])
    return change


def chain(*changes):
    def change(model):
        for one in changes:
            one(model)
    return change


case("objects-image-as-built", "all")

# ---- §4.2 constants, seen as the number of layouts in an array


def first_only(model):
    lose_layouts(model, "g")
    model["facts"] = [f for f in model["facts"] if not (f[1] == "layout" and f[0] == "layout.g")]


def neither(model):
    lose_layouts(model, "f", "g")
    model["facts"] = [f for f in model["facts"] if not (f[1] == "layout" and f[0] in ("layout.f", "layout.g"))]


for name, value in (("movz-32", 0x52800022), ("movz-64", 0xD2800022), ("orr-32", 0x320003E2), ("orr-64", 0xB24003E2)):
    case(f"flow-constant-{name}", "4.2 constant, 5.11 the array has that many", [word("struct.n", value)], first_only)
case("flow-constant-movz-with-a-shift", "4.2 MOVZ without a shift", [word("struct.n", 0xD2A00022)], neither)

# ---- §4.1 bound, §6.4

case("flow-bound-offset-72", "4.5 bound(s, 64)", [word("imported.add", H.add(2, 8, 72))],
     lambda m: m["imported"].clear())


def another_import(model):
    model["imported"].append(("other", 2, "slot.wv", "$sSiWV"))
    model["facts"] = [f for f in model["facts"] if f[2] != "other.load"] + [("slot.wv", "accessed", "other.load", 8)]


case("layouts-imported-by-two-calls", "6.4 one row for each call",
     [word("other.page", H.adrp(8, AT["slot.wv"], AT["other.page"])),
      word("other.load", H.ldr(8, 8, AT["slot.wv"] & 0xFFF))], another_import)


def moved_is_imported(model):
    model["imported"].append(("moved", 2, "slot.wv", "$sSiWV"))


case("layouts-imported-offset-made-64", "6.4 the offset is 64", [word("moved.add", H.add(2, 8, 64))],
     moved_is_imported)
case("layouts-imported-table-without-WV", "4.5 a symbol that ends in WV", [symbol_of_slot("slot.wv", "slot.mn")],
     lambda m: m["imported"].clear())

# ---- §4.2 signing words

case("flow-signing-word-of-the-cell", "4.2 the signed register becomes unknown", [word("signed.w", 0xDAC10100)],
     lambda m: lose_lookup(m, "signed"))
case("flow-signing-word-of-the-reference", "4.2 the signed register becomes unknown",
     [word("signed.w", 0xDAC143E1)], lambda m: lose_lookup(m, "signed"))


def refused_word(model):
    lose_lookup(model, "signed")
    model["code"]["refused"] = 1


case("flow-signing-word-past-17", "4.2 bits 10-15 are at most 17", [word("signed.w", 0xDAC14808)], refused_word)
case("flow-signing-word-in-a-short-function", "4.2 and 4.3 the table accepts it everywhere",
     [word("signer.w", 0xDAC10121)], lambda m: lose_lookup(m, "useSigner"))

# ---- §4.3 result, §4.5 initialization


def other_argument(model):
    model["formed"].append(("main", "meet.n", 2))
    header_instead("meet")(model)


case("flow-result-at-a-meet-with-other-arguments", "4.3 and 4.4 result(f, a) holds x0 to x7",
     [word("meet.n", H.adr(2, AT["main"], AT["meet.n"]))], other_argument)
case("initialization-x0-after-a-call-without-a-target", "4.3 x0 unknown, 4.5 no reference",
     [word("useCall.n", 0xD63F0100)], header_instead("call"))


def no_lookup_before(name, label):
    def change(model):
        lose_lookup(model, label)
        header_instead(name)(model)
    return change


case("initialization-helper-below-without-a-lookup", "4.5 the walk of each caller through the short function",
     [word("useLow", NOP)], no_lookup_before("low", "useLow"))


def one_walk_less(model):
    lose_lookup(model, "useHigh")


case("initialization-one-walk-without-a-reference", "4.5 a walk without a reference beside one with it",
     [word("useHigh", NOP)], one_walk_less)


def no_walk(model):
    lose_lookup(model, "useHigh")
    lose_lookup(model, "useHighToo")
    header_instead("high")(model)


case("initialization-helper-above-without-a-lookup", "4.5 no walk has a reference",
     [word("useHigh", NOP), word("useHighToo", NOP)], no_walk)


def two_references(model):
    without_facts(model, "useHighToo.c", "useHighToo.r")
    model["formed"] += [("cell.Sd", "useHighToo.c", 0), ("ref.Sd", "useHighToo.r", 1)]
    model["lookups"]["useHighToo"] = ("cell.Sd", "ref.Sd", 0, 1)
    header_instead("high")(model)


case("initialization-walks-that-disagree", "4.5 each walk that has a reference has the same",
     [word("useHighToo.c", H.adr(0, AT["cell.Sd"], AT["useHighToo.c"])),
      word("useHighToo.r", H.adr(1, AT["ref.Sd"], AT["useHighToo.r"]))], two_references)


def no_role(model):
    lose_lookup(model, "useForward")
    model["code"]["lookupFunctions"] = 1
    header_instead("fwd")(model)


case("initialization-call-of-a-function-without-a-role", "4.5 the reference comes through a role",
     [word("forward.b", RET)], no_role)

# ---- §5.10 complete arrays


def lose(*labels):
    def change(model):
        for label in labels:
            del model["proven"][label]
    return change


case("objects-complete-array-of-count-0", "5.10 the count is at least 1", [quad("comp.one.count", 0),
     quad("comp.one.count", 0, 8)], lose("comp.one"))
case("objects-complete-array-of-another-capacity", "5.10 twice the count or that plus 1",
     [quad("comp.one.count", 4, 8)], lose("comp.one"))
case("objects-complete-array-with-another-second-symbol", "5.10 _swiftImmortalRefCount",
     [symbol_of_slot("comp.one.immortal", "slot.mn")], lose("comp.one"))
case("objects-complete-array-not-at-eight", "5.10 at a multiple of 8, comp.odd has no record")
case("objects-complete-array-that-nothing-reaches", "5.10 tried at every slot of the first symbol",
     [word("complete.a", NOP)], lambda m: without_facts(m, "complete.a"))

# ---- §5.10 initialized objects


def renamed(key, text, spelled):
    """The name of `key` with other text."""
    def change(model):
        entry = model["proven"][f"name.{key}"]
        entry["more"]["name"] = H.type_name(text, spelled)
    return change


def byte_of_name(key, at, value):
    return [OFFSET[f"name.{key}"] + at, bytes([ord(value)]).hex()]


def unknown_element(name, key):
    def change(model):
        model["proven"][name] = array_header(name, key, INITS[name])
    return change


case("objects-element-not-in-the-table", "5.10 any other T gives a header of 40 bytes",
     [byte_of_name("Int16", len(HEAD) + 6, "7")],
     chain(renamed("Int16", HEAD + "s5Int17VG", f"{CLASS_NAME}<Swift.Int17>"), unknown_element("Int16", "Int16")))
case("objects-name-of-another-class", "5.10 a name that is not the array class",
     [byte_of_name("Su", len("s23_ContiguousArrayStorag"), "f")],
     chain(renamed("Su", "s23_ContiguousArrayStoragfCySuG", "Swift._ContiguousArrayStoragf<Swift.UInt>"),
           header_instead("Su")))


def element_of_another_descriptor(model):
    entry = model["proven"]["name.byDescriptor"]
    offset, keys, target = entry["references"][0]
    entry["references"] = [(offset, {**keys, "symbol": "$sSiMn"}, target)]
    entry["more"]["name"] = H.type_name(HEAD + "_____G", f"{CLASS_NAME}<Swift.Int>", [
        {"form": "indirect", "kind": "nominal", "symbol": "$sSiMn", "name": "Swift.Int"}])
    model["proven"]["byDescriptor"] = array_header("byDescriptor", "byDescriptor", INITS["byDescriptor"])


case("objects-element-descriptor-not-of-the-table", "5.10 only a text that begins with s is named by symbol",
     [symbol_of_slot("slot.int32", "slot.mn")], element_of_another_descriptor)
case("objects-word-before-v-not-zero", "5.10 the 24 bytes from v - 8 are zero", [half("Sb", 1, 4)],
     lose("Sb"))
case("objects-count-past-the-place", "5.10 the whole record lies in one data place",
     [quad("Sd.count", 100000), quad("Sd.count", 200000, 8)], lose("Sd"))


def odd_object(model):
    del model["proven"]["plain"]
    AT["plain.odd"] = AT["plain.v"] + 4
    without_facts(model, "init.plain.o", "init.plain")
    model["formed"].append(("plain.odd", "init.plain.o", 1))
    model["facts"].append(("plain.odd", "initialized", "init.plain", 1))


case("objects-v-not-at-eight", "5.10 v is a multiple of 8",
     [word("init.plain.o", H.adr(1, AT["plain.v"] + 4, AT["init.plain.o"]))], odd_object)


def one_string(model):
    model["proven"]["SS"] = array("SS", "SS", 1, INITS["SS"], string_elements()[:2])


case("objects-elements-end-with-the-array", "5.10 slots from v + 32 and before the end",
     [quad("SS.count", 1), quad("SS.count", 2, 8)], one_string)


def slot_inside(model):
    model["proven"]["Si"] = array("Si", "Si", 2, INITS["Si"],
                                  [pointer("Si", "Si", "element", 48, symbol="$sSSN")])


case("objects-slot-at-the-end-made-inside", "5.10 a slot that starts before the end",
     [quad("Si.count", 2), quad("Si.count", 4, 8)], slot_inside)

# ---- §5.11


# 0x320083E2: ORR W2, WZR, #0x00010001. Bits 0-15 say 1.
case("layouts-tuple-counts-bits-0-to-15", "4.5 swift_getTupleTypeLayout", [word("tuple.n", 0x320083E2)],
     chain(lose("layout.i"), lambda m: m["facts"].remove(("layout.i", "layout", "tuple", 3))))
case("layouts-struct-counts-the-whole-constant", "4.5 the other arrays have x2 elements",
     [word("struct.n", 0x320083E2)])


def not_on_the_stack(model):
    neither(model)
    model["formed"].append(("layout.f", "struct.a", 3))


case("layouts-array-that-is-not-on-the-stack", "4.5 only a stack address",
     [word("struct.a", H.adr(3, AT["layout.f"], AT["struct.a"]))], not_on_the_stack)

for name, rule, edit in (
        ("stride-that-does-not-fit", "5.11 stride is the size rounded up", quad("layout.b", 2, 8)),
        ("forbidden-flag", "5.11 flags", half("layout.b", 0x00040000, 16)),
        ("0x00100000-without-0x00020000", "5.11 flags", half("layout.b", 0x00100000, 16)),
        ("too-many-extra-inhabitants", "5.11 at most 0x7FFFFFFF", half("layout.b", 0x80000000, 20))):
    case(f"layouts-{name}", rule, [edit], lose("layout.b"))


def odd_layout(model):
    lose_layouts(model, "b")
    AT["odd.layout"] = AT["odd"] + 4
    without_facts(model, "tuple2.x2")
    model["facts"].remove(("layout.b", "layout", "tuple2", 2))
    model["formed"].append(("odd.layout", "tuple2.x2", 2))
    model["facts"].append(("odd.layout", "layout", "tuple2", 2))


case("layouts-address-not-at-eight", "5.11 at a multiple of 8",
     [word("tuple2.x2", H.adr(2, AT["odd"] + 4, AT["tuple2.x2"]))], odd_layout)

# ---- §5.12


def covered_cell(model):
    del model["proven"]["over"]
    model["reasons"]["cell.over"] = "overlap"


case("overlap-array-that-covers-a-cell", "5.12 neither is proven",
     [quad("over.count", 2), quad("over.count", 4, 8)], covered_cell)

assert len({made["name"] for made in H.CASES}) == len(H.CASES)
CASES = H.CASES
IMAGES = ((NAME, DATA, lambda: H.document(H.BASE)),)
