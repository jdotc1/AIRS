"""The second hand-made image of the static data reader: boxes, key path patterns, environments.

As in cases.py, whose helpers it takes, the image is assembled word by word, what the contract says
about it is written out here, and each case states what a change of the image changes. No reader is
run. cases.py writes what this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_case_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

B = H.B
NAME = "synthetic-patterns"
STRUCT, COMPUTED, CLASS, OPTIONAL, EXTERNAL = 1, 2, 3, 4, 0
KINDS = {STRUCT: "struct", CLASS: "class", COMPUTED: "computed", EXTERNAL: "external"}
OPTIONALS = ("optionalChain", "optionalWrap", "optionalForce")
SETTER, ARGUMENTS, MUTATING = 0x400000, 0x80000, 0x800000


# ------------------------------------------------------------------ patterns, as words with their meaning


def tagged(role, name, tag=None):
    return ("tagged", role, name, tag)


def code(role, label, tag=None):
    return ("direct", role, label, tag)


def data(role, label, tag=None):
    return ("direct", role, label, tag)


def indirect(role, slot, target=None, symbol=None, tag=None):
    return ("indirect", role, slot, target, symbol, tag)


def number(value, tag=None):
    return ("number", value, tag)


def component(kind, payload, tag=None):
    return ("component", kind, payload, tag)


def between(name, tag=None):
    return tagged("componentType", name, tag)


# name: (once token, environment, root, value, Objective-C string, what follows the header)
PATTERNS = {
    "kpIdentity": ("token", None, "si", "si", "objc", []),
    "kpStruct": ("tokenZero", None, "ss", "si", None, [
        component(STRUCT, 0x800010, "inline"), between("sd", "between"),
        component(STRUCT, 0x7FFFFE), number(3), between("sd"),
        component(STRUCT, 0x7FFFFF), number(4), between("sd"),
        component(STRUCT, 0x7FFFFD), data("fieldOffset", "fieldGlobal", "field")]),
    "kpClass": (None, None, "ss", "sd", None, [
        component(CLASS, 0x18), between("si"),
        component(CLASS, 0xFFFFFD), indirect("fieldOffset", "slot.field", "fieldGlobal2", tag="fieldSlot")]),
    "kpComputed": (None, None, "si", "ss", None, [
        component(COMPUTED, 0x200000, "c.number"), number(7), code("getter", "getter", "getter"), between("sd"),
        component(COMPUTED, 0x100000 | SETTER | MUTATING, "c.settable"), number(8), code("getter", "getter"),
        code("setter", "setter", "setter"), between("sd"),
        component(COMPUTED, 0, "c.plain"), data("identifier", "idData", "identifier"), code("getter", "getter")]),
    "kpArguments": (None, None, "si", "sd", None, [
        component(COMPUTED, 1 | SETTER | ARGUMENTS, "c.function"), code("identifier", "leafId", "idFunction"),
        code("getter", "getter"), code("setter", "setter"), code("argumentLayout", "layoutFn", "layout"),
        data("argumentWitnesses", "witnesses", "witnesses"), code("argumentInitializer", "initFn", "initializer"),
        between("ss"),
        component(COMPUTED, 2 | ARGUMENTS), indirect("identifier", "slot.id", "idData2", tag="idSlot"),
        code("getter", "getter"), code("argumentLayout", "layoutFn"), number(0, "noWitnesses"),
        code("argumentInitializer", "initFn"), between("ss"),
        component(COMPUTED, 2), indirect("identifier", "slot.idSymbol", symbol="$s4Demo4sizeSivg"),
        code("getter", "getter")]),
    "kpOptional": (None, "environment", "sd", "ss", None, [
        component(OPTIONAL, 0, "chain"), between("si"), component(OPTIONAL, 1), between("si"),
        component(OPTIONAL, 2, "force")]),
    "kpExternal": (None, None, "ss", "ss", None, [
        component(EXTERNAL, 0, "external"), number(0, "noDescriptor"),
        component(STRUCT, 8, "external.next"), between("si"),
        component(EXTERNAL, 2), data("propertyDescriptor", "descriptor", "descriptor"),
        tagged("externalArgument", "si", "argument"), tagged("externalArgument", "sd"),
        component(COMPUTED, 0x200000), number(1), code("getter", "getter"), between("si"),
        component(EXTERNAL, 1),
        indirect("propertyDescriptor", "slot.descriptor", symbol="$s4Demo5PointV1xSivpMV", tag="descriptorSlot"),
        tagged("externalArgument", "si"), component(STRUCT, 12)]),
}
FIELD = {}       # (pattern, tag) -> offset of the word in the record
LAYOUT = {}      # pattern -> (size, references as written, components)


def emit_pattern(const, name):
    once, environment, root, value, objc, body = PATTERNS[name]
    const.align(8).label(name)
    start = len(const.data)
    references, components = [], []

    def word(item):
        offset = len(const.data) - start
        form = item[0]
        if item[-1] and form != "header":
            FIELD[name, item[-1]] = offset
        if form == "tagged":
            references.append((offset, "tagged", item[1], item[2]))
            const.rel(item[2], 1)
        elif form == "direct":
            references.append((offset, "direct", item[1], item[2]))
            const.rel(item[2])
        elif form == "indirect":
            references.append((offset, "indirect", item[1], item[2:5]))
            # An identifier by way of a slot is a direct reference to it; bit 0 marks the others.
            const.rel(item[2], int(item[1] != "identifier"))
        elif form == "number":
            const.u32(item[1])
        else:
            kind, payload = item[1], item[2]
            header = kind << 24 | payload
            components.append({"offset": offset, "kind": OPTIONALS[payload] if kind == OPTIONAL else KINDS[kind],
                               "header": hex(header)})
            const.u32(header)

    for role, target, form in (("onceToken", once, data), ("genericEnvironment", environment, data)):
        word(form(role, target, role) if target else number(0, role))
    word(tagged("rootType", root, "rootType"))
    word(tagged("valueType", value, "valueType"))
    word(data("objcKeyPath", objc, "objcKeyPath") if objc else number(0, "objcKeyPath"))
    header_at = len(const.data)
    FIELD[name, "header"] = 20
    const.u32(0)
    for item in body:
        word(item)
    struct.pack_into("<I", const.data, header_at, len(const.data) - header_at - 4)
    LAYOUT[name] = (len(const.data) - start, references, components)


# ------------------------------------------------------------------ the code


def stub_call(label, stub):
    return (label, H.bl(stub))


def allocator(move, target):
    """Too long for the flow to go through it."""
    return H.ENTER + [move, H.bl(target)] + [H.NOP] * 12 + H.LEAVE


# (box, capture descriptor or None, word at 24, register, the call that allocates)
BOXES = {
    "boxCaptured": ("capture", 16, 8, None),
    "boxDirect": (None, 0, 0, "make.direct"),
    "boxThrough": (None, 16, 3, "make.through"),
    "boxTwice": (None, 24, 5, "make.twice"),
    "boxStack": (None, 16, 0, "make.stack"),
}
CALLS = {"boxDirect": "stub.alloc", "boxThrough": "allocator", "boxTwice": "outer", "boxStack": "stub.stack"}

FUNCTIONS = {
    "main": [(f"main.{name}", H.address(0, name)) for name in PATTERNS] + [H.RET],
    "make": [],
    "allocator": allocator(H.mov(0, 3), "stub.alloc"),
    "outer": allocator(H.mov(3, 5), "allocator"),
}
for box, (capture, first, register, call) in BOXES.items():
    point = (lambda b, d: lambda pc, at: H.adr(d, at[b] + 16, pc))(box, register)
    FUNCTIONS["make"].append((f"form.{box}", point))
    if call:
        FUNCTIONS["make"].append(stub_call(call, CALLS[box]))
FUNCTIONS["make"].append(H.RET)
for leaf in ("getter", "setter", "leafId", "layoutFn", "initFn", "destroy", "copy", "hash", "destructor"):
    FUNCTIONS[leaf] = [H.RET]


# ------------------------------------------------------------------ the image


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
    for label, slot in (("stub.alloc", "slot.alloc"), ("stub.stack", "slot.stack")):
        stubs.label(label)
        if at:
            stubs.u32(H.adrp(16, at[slot], at[label]), H.ldr(16, 16, at[slot] & 0xFFF), H.BR16)
        else:
            stubs.raw(bytes(12))

    const = image.section("__TEXT", "__const")
    for name in PATTERNS:
        emit_pattern(const, name)
    const.align(8).label("descriptor").u64(0)
    const.label("protocol").u64(0)

    names = image.section("__TEXT", "__swift5_typeref", 4)
    for label, mangled in (("si", "Si"), ("ss", "SS"), ("sd", "Sd")):
        names.align(2).label(label).text(mangled)
    # Two levels with 1 and 2 parameters; conformance, same type, layout, and one that is not counted.
    names.align(4).label("environment").u32(2 | 3 << 12).u16(1, 2).u8(0x80, 0x80).align(4)
    names.label("environment.conformance").u32(0x80).rel("si").rel("protocol")
    names.label("environment.same").u32(1).rel("ss").rel("sd")
    names.label("environment.layout").u32(0x1F).rel("sd").u32(0)
    names.label("environment.inverted").u32(5).rel("ss").u16(1, 1)
    names.label("environment.end")

    captures = image.section("__TEXT", "__swift5_capture", 4)
    captures.label("capture").u32(1, 0, 0).rel("ss")

    image.section("__TEXT", "__cstring", 1).label("objc").text("name")

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.alloc").bind("_swift_allocObject")
    got.label("slot.stack").bind("_swift_initStackObject")
    got.label("slot.field").rebase("fieldGlobal2")
    got.label("slot.id").rebase("idData2")
    got.label("slot.idSymbol").bind("_$s4Demo4sizeSivg")
    got.label("slot.descriptor").bind("_$s4Demo5PointV1xSivpMV")
    got.label("slot.empty").u64(0)

    boxes = image.section("__DATA_CONST", "__const")
    for box, (capture, first, register, call) in BOXES.items():
        boxes.label(box).label(f"{box}.destructor").rebase("destructor").u64(0, 0x400).u32(first, 0)
        boxes.label(f"{box}.capture")
        if capture:
            boxes.rebase(capture)
        else:
            boxes.u64(0)

    data_ = image.section("__DATA", "__data")
    data_.label("token").u64(0)
    data_.label("witnesses").label("witnesses.destroy").u64(0)
    data_.label("witnesses.copy").rebase("copy")
    data_.label("witnesses.equals").bind("_swift_equals")
    data_.label("witnesses.hash").rebase("hash")
    for label in ("fieldGlobal", "fieldGlobal2", "idData", "idData2"):
        data_.label(label).u64(16)
    image.section("__DATA", "__bss", B.PAGE).label("tokenZero").u64(0)
    return image


def assemble():
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data_ = built.addresses, bytearray(built.data)
    header = H.header_of(data_, "__TEXT", "__stubs")
    struct.pack_into("<I", data_, header + 64, 8)
    struct.pack_into("<I", data_, header + 72, 12)
    header = H.header_of(data_, "__DATA", "__bss")
    struct.pack_into("<I", data_, header + 48, 0)
    struct.pack_into("<I", data_, header + 64, 1)
    struct.pack_into("<Q", data_, H.segment(data_, "__DATA") + 48, B.PAGE)

    starts, previous = bytearray(), B.BASE
    for name in FUNCTIONS:
        starts += H.uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    for number_, blob in ((0x26, bytes(starts)), (0x29, b"")):
        struct.pack_into("<II", data_, H.command(data_, number_) + 8, len(data_), len(blob))
        data_ += blob
    linkedit = H.segment(data_, "__LINKEDIT")
    size = len(data_) - struct.unpack_from("<Q", data_, linkedit + 40)[0]
    struct.pack_into("<Q", data_, linkedit + 48, size)
    return bytes(data_), at, dict(built.offsets)


DATA, AT, OFFSET = assemble()


def places():
    found = []
    for segment, section, writable in (("__TEXT", "__const", False), ("__TEXT", "__swift5_typeref", False),
                                       ("__TEXT", "__swift5_capture", False), ("__DATA_CONST", "__const", False),
                                       ("__DATA", "__data", True), ("__DATA", "__bss", True)):
        header = H.header_of(DATA, segment, section)
        start, size = struct.unpack_from("<QQ", DATA, header + 32)
        found.append((f"{segment},{section}", start, start + size, writable))
    return found


# From here the helpers of cases.py speak of this image.
H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, NAME
H.PLACES, H.CODE = places(), (AT["main"], AT["code.end"])


# ------------------------------------------------------------------ what the contract says


def code_label(label):
    return label in FUNCTIONS


def pattern_record(name):
    size, written, components = LAYOUT[name]
    references = []
    for offset, form, role, target in written:
        keys = {}
        if form == "indirect":
            slot, resolved, symbol = target
            keys = {"slot": hex(AT[slot]), "indirect": True}
            if symbol:
                keys["symbol"] = symbol
            target = resolved
        if target:
            keys["address"] = hex(AT[target])
            keys["targetKind"] = ("propertyDescriptor" if role == "propertyDescriptor"
                                  else "code" if code_label(target) else "data")
        if form == "tagged":
            keys["tag"] = 1
        references.append(H.reference(offset, role, target, **keys))
    root, value = PATTERNS[name][2], PATTERNS[name][3]
    more = {"components": components} if components else {}
    return H.record("keyPathPattern", size, references, [root, value], **more)


def slot_reference(offset, role, target=None, symbol=None):
    keys = {"offset": offset, "width": 8, "role": role}
    if symbol:
        keys.update(form="bind", symbol=symbol)
    else:
        keys.update(form="absolute", address=hex(AT[target]))
    if role != "captureDescriptor":
        keys["targetKind"] = "code"
    else:
        keys["targetKind"] = "data"
    return (offset, keys, target)


def box_record(box):
    capture, first, register, call = BOXES[box]
    references = [slot_reference(0, "destructor", "destructor")]
    if capture:
        references.append(slot_reference(32, "captureDescriptor", capture))
    return H.record("boxMetadata", 40, references, [capture] if capture else [call],
                    addressPoint=hex(AT[box] + 16), firstCapture=first)


def base_model():
    proven = {name: pattern_record(name) for name in PATTERNS}
    proven.update({box: box_record(box) for box in BOXES})
    for label, mangled, text in (("si", "Si", "Swift.Int"), ("ss", "SS", "Swift.String"), ("sd", "Sd", "Swift.Double")):
        proven[label] = H.record("typeName", 3, name=H.type_name(mangled, text))
    proven["token"] = H.record("keyPathOnceToken", 8)
    proven["tokenZero"] = H.record("keyPathOnceToken", 8)
    proven["witnesses"] = H.record("keyPathArgumentWitnesses", 32, [
        slot_reference(8, "copy", "copy"), slot_reference(16, "equals", symbol="swift_equals"),
        slot_reference(24, "hash", "hash")])
    proven["environment"] = H.record("genericEnvironment", AT["environment.end"] - AT["environment"], [
        H.name_of("si", "requirementSubject", AT["environment.conformance"] + 4 - AT["environment"]),
        H.name_of("ss", "requirementSubject", AT["environment.same"] + 4 - AT["environment"]),
        H.name_of("sd", "requirementType", AT["environment.same"] + 8 - AT["environment"]),
        H.reference(AT["environment.conformance"] + 8 - AT["environment"], "requirementProtocol", "protocol",
                    address=hex(AT["protocol"]), targetKind="protocolDescriptor"),
        H.name_of("sd", "requirementSubject", AT["environment.layout"] + 4 - AT["environment"]),
        H.name_of("ss", "requirementSubject", AT["environment.inverted"] + 4 - AT["environment"])],
        parameters=2, requirements=4)
    proven["capture"] = H.record("captureDescriptor", 16, [H.name_of("ss", "captureType", 12)], ["capture"],
                                 captures=1, sources=0, bindings=0)

    facts = [("capture", "section", "capture", None)]
    facts += [(name, "formed", f"main.{name}", 0) for name in PATTERNS]
    for box, (capture, first, register, call) in BOXES.items():
        facts.append(((box, 16), "formed", f"form.{box}", register))
        if call:
            facts.append(((box, 16), "allocated", call, register))
        facts.append(("destructor", "pointer", f"{box}.destructor", None))
        if capture:
            facts.append((capture, "pointer", f"{box}.capture", None))
    facts += [("fieldGlobal2", "pointer", "slot.field", None), ("idData2", "pointer", "slot.id", None),
              ("copy", "pointer", "witnesses.copy", None), ("hash", "pointer", "witnesses.hash", None)]
    return {"proven": proven, "facts": facts, "reasons": {},
            "code": {"functions": len(FUNCTIONS), "words": sum(map(len, FUNCTIONS.values())), "data": 0,
                     "refused": 0, "lookupFunctions": 0},
            "captures": {"records": 1}}


# These are tried only where a recognized record refers to them (5, 5.1, 5.4).
REFERRED = ("typeName", "keyPathOnceToken", "keyPathArgumentWitnesses", "genericEnvironment")


def finish(model):
    """Drop what nothing refers to any more, and say who refers to the rest."""
    proven = model["proven"]
    while True:
        referrers = {}
        for label, entry in proven.items():
            for _, _, target in entry["references"]:
                if target:
                    referrers.setdefault(target, set()).add(label)
        orphans = [label for label, entry in proven.items() if entry["kind"] in REFERRED and label not in referrers]
        if not orphans:
            break
        for label in orphans:
            del proven[label]
    for label, entry in proven.items():
        if entry["kind"] in REFERRED:
            entry["proof"] = sorted(referrers[label])
    return model


H.BASE, H.CASES = finish(base_model()), []


# ------------------------------------------------------------------ the cases


def case(name, rule, edits=(), change=None):
    def both(model):
        if change:
            change(model)
        finish(model)
    H.case("patterns-" + name, rule, edits, both)


def lose(*labels):
    def change(model):
        for label in labels:
            del model["proven"][label]
    return change


def word(label, delta, value):
    return [OFFSET[label] + delta, struct.pack("<I", value & 0xFFFFFFFF).hex()]


def at_field(pattern, tag, value):
    return word(pattern, FIELD[pattern, tag], value)


def aim(pattern, tag, target, more=0):
    return at_field(pattern, tag, AT[target] + more - (AT[pattern] + FIELD[pattern, tag]))


def slot_aim(label, target):
    """The rebase of a chain, led elsewhere; the rest of the slot stays."""
    old = struct.unpack_from("<Q", DATA, OFFSET[label])[0]
    return [OFFSET[label], struct.pack("<Q", old & ~((1 << 36) - 1) | (AT[target] - B.BASE)).hex()]


def header_of_component(pattern, tag, kind, payload):
    return at_field(pattern, tag, kind << 24 | payload)


def size_of(pattern):
    return LAYOUT[pattern][0] - 24


case("image-as-built", "all")

# 5.4: the fixed words
case("token-not-zero", "5.4 a pattern is recognized only when its token is", [word("token", 0, 1)], lose("kpIdentity"))
case("token-not-at-eight", "5.4 a token is at a multiple of 8", [aim("kpIdentity", "onceToken", "token", 4)],
     lose("kpIdentity"))


def environment_stays_unknown(model):
    del model["proven"]["environment"]


case("environment-not-at-four", "5.4 the environment is at a multiple of 4",
     [aim("kpOptional", "genericEnvironment", "environment", 2)], lose("kpOptional"))
case("environment-outside-the-names", "5.4 the environment is in the names",
     [aim("kpOptional", "genericEnvironment", "descriptor")], lose("kpOptional"))
case("root-type-without-the-tag", "5.4 a tagged name", [aim("kpClass", "rootType", "ss")], lose("kpClass"))
case("value-type-null", "5.4 a tagged name", [at_field("kpClass", "valueType", 0)], lose("kpClass"))
case("objc-string-outside-the-image", "5.4 a C string", [at_field("kpIdentity", "objcKeyPath", 0x7FFFFF00)],
     lose("kpIdentity"))


def string_in_code(model):
    model["proven"]["kpIdentity"]["references"] = [
        H.reference(offset, "objcKeyPath", "allocator.empty", address=hex(AT["allocator.empty"]), targetKind="code")
        if keys["role"] == "objcKeyPath" else (offset, keys, target)
        for offset, keys, target in model["proven"]["kpIdentity"]["references"]]


AT["allocator.empty"] = AT["allocator"] + 4 * (len(H.ENTER) + 2)
case("objc-string-in-the-code", "6.2 targetKind of a code address",
     [H.put("allocator", H.add(0, 0, 0), 4 * (len(H.ENTER) + 2)), aim("kpIdentity", "objcKeyPath", "allocator.empty")],
     string_in_code)
case("size-not-a-multiple-of-four", "5.4 header", [at_field("kpClass", "header", size_of("kpClass") + 2)],
     lose("kpClass"))
case("header-bit-24", "5.4 only bit 31 may be set", [at_field("kpClass", "header", size_of("kpClass") | 1 << 24)],
     lose("kpClass"))
case("header-bit-31", "5.4 bit 31 may be set", [at_field("kpClass", "header", size_of("kpClass") | 1 << 31)])
case("size-one-word-more", "5.4 the last component ends at 24 + n",
     [at_field("kpClass", "header", size_of("kpClass") + 4)], lose("kpClass"))
case("size-one-word-less", "5.4 the last component ends at 24 + n",
     [at_field("kpClass", "header", size_of("kpClass") - 4)], lose("kpClass"))

# 5.4: components
case("component-bit-31", "5.4 bit 31 of a component is clear", [at_field("kpStruct", "inline", 0x81800010)],
     lose("kpStruct"))
case("component-kind-unknown", "5.4 kinds", [header_of_component("kpOptional", "chain", 5, 0)], lose("kpOptional"))
case("optional-payload-three", "5.4 no other optional", [header_of_component("kpOptional", "force", OPTIONAL, 3)],
     lose("kpOptional"))
case("name-between-without-the-tag", "5.4 a tagged name between components", [aim("kpStruct", "between", "sd")],
     lose("kpStruct"))
case("computed-bit-that-has-no-meaning", "5.4 flags", [header_of_component("kpComputed", "c.plain", COMPUTED, 0x10)],
     lose("kpComputed"))
case("computed-identifier-form-three", "5.4 bits 0-3", [header_of_component("kpComputed", "c.plain", COMPUTED, 3)],
     lose("kpComputed"))
case("computed-both-number-flags", "5.4 not both identifier flags",
     [header_of_component("kpComputed", "c.number", COMPUTED, 0x300000)], lose("kpComputed"))
case("computed-number-with-a-form", "5.4 a number has 0 in bits 0-3",
     [header_of_component("kpComputed", "c.number", COMPUTED, 0x200001)], lose("kpComputed"))
case("identifier-null", "5.4 identifier is not null", [at_field("kpComputed", "identifier", 0)], lose("kpComputed"))
case("identifier-outside-the-segments", "5.4 identifier leads into a segment",
     [at_field("kpComputed", "identifier", 0x7FFFFF00)], lose("kpComputed"))
case("function-identifier-not-code", "5.4 with 1 a code reference", [aim("kpArguments", "idFunction", "idData")],
     lose("kpArguments"))
case("identifier-slot-that-does-not-resolve", "5.4 with 2 a pointer slot that resolves",
     [aim("kpArguments", "idSlot", "slot.empty")], lose("kpArguments"))
case("getter-not-code", "5.4 code references", [aim("kpComputed", "getter", "idData")], lose("kpComputed"))
case("setter-not-code", "5.4 code references", [aim("kpComputed", "setter", "idData")], lose("kpComputed"))
case("argument-layout-null", "5.4 code references", [at_field("kpArguments", "layout", 0)], lose("kpArguments"))
case("argument-initializer-not-code", "5.4 code references", [aim("kpArguments", "initializer", "idData")],
     lose("kpArguments"))
case("descriptor-slot-that-does-not-resolve", "5.4 a word with bit 0 set leads to a slot that resolves",
     [aim("kpExternal", "descriptorSlot", "slot.empty", 1)], lose("kpExternal"))
case("external-before-an-optional", "5.4 kind 1, 2 or 3 follows an external",
     [header_of_component("kpExternal", "external.next", OPTIONAL, 0)], lose("kpExternal"))
case("external-argument-without-the-tag", "5.4 tagged names", [aim("kpExternal", "argument", "si")],
     lose("kpExternal"))


def no_witnesses(model):
    references = model["proven"]["kpArguments"]["references"]
    references[:] = [r for r in references if r[1]["role"] != "argumentWitnesses"]


case("witnesses-null", "5.4 argument witnesses may be null", [at_field("kpArguments", "witnesses", 0)], no_witnesses)
case("witnesses-second-slot-led-to-data", "5.4 each slot resolves to code or a symbol",
     [slot_aim("witnesses.copy", "idData")],
     lambda m: (lose("kpArguments")(m), m["facts"].remove(("copy", "pointer", "witnesses.copy", None)),
                m["facts"].append(("idData", "pointer", "witnesses.copy", None))))

# 5.5: the pattern stays; the environment is reached by it and is unknown.
case("environment-without-levels", "5.5 at least one level", [word("environment", 0, 3 << 12)],
     environment_stays_unknown)
case("environment-flag-bit-28", "5.5 no other bit", [word("environment", 0, 2 | 3 << 12 | 1 << 28)],
     environment_stays_unknown)
case("environment-counts-that-decrease", "5.5 counts do not decrease", [word("environment", 4, 3 | 2 << 16)],
     environment_stays_unknown)
case("environment-padding-not-zero", "5.5 zero bytes to a multiple of 4", [word("environment", 8, 0x00018080)],
     environment_stays_unknown)
case("requirement-flag-unknown", "5.5 flags that M knows", [word("environment.conformance", 0, 0x40)],
     environment_stays_unknown)
case("requirement-kind-unknown", "5.5 a kind that M knows", [word("environment.layout", 0, 6)],
     environment_stays_unknown)
case("requirement-subject-null", "5.5 a name as subject", [word("environment.layout", 4, 0)],
     environment_stays_unknown)
case("requirement-type-null", "5.5 for kind 1 the second word is a name", [word("environment.same", 8, 0)],
     environment_stays_unknown)
case("requirements-that-do-not-fit", "5.5 it lies inside one data place", [word("environment", 0, 2 | 200 << 12)],
     environment_stays_unknown)

case("requirement-protocol-null", "5.5 for kind 0 the protocol is not null",
     [word("environment.conformance", 8, 0)], environment_stays_unknown)
case("requirement-protocol-with-bit-one", "5.5 for kind 0 bit 1 is clear",
     [word("environment.conformance", 8, AT["protocol"] + 2 - (AT["environment.conformance"] + 8))],
     environment_stays_unknown)


def only_the_counted(model):
    entry = model["proven"]["environment"]
    entry["size"] -= 12
    entry["references"].pop()
    entry["more"]["requirements"] = 3


case("uncounted-requirement-of-a-parameter-that-is-not-there", "5.5 a parameter index below the number",
     [word("environment.inverted", 8, 2 | 1 << 16)], only_the_counted)
case("uncounted-requirement-with-an-empty-set", "5.5 a set of 1, 2 or 3", [word("environment.inverted", 8, 1)],
     only_the_counted)
case("field-offset-null", "5.4 a field offset is not null", [at_field("kpStruct", "field", 0)], lose("kpStruct"))
case("field-offset-outside-the-segments", "5.4 with bit 0 clear it leads into a segment",
     [at_field("kpStruct", "field", 0x7FFFFF00)], lose("kpStruct"))

# 5.6: the address point stays reached.
case("destructor-not-code", "5.6 destructor", [slot_aim("boxDirect.destructor", "idData")],
     lambda m: (lose("boxDirect")(m), m["facts"].remove(("destructor", "pointer", "boxDirect.destructor", None)),
                m["facts"].append(("idData", "pointer", "boxDirect.destructor", None))))
case("value-witnesses-not-zero", "5.6 zero", [word("boxDirect", 8, 1)], lose("boxDirect"))
case("box-kind-other", "5.6 kind is 0x400", [word("boxDirect", 16, 0x401)], lose("boxDirect"))
case("box-kind-high-half", "5.6 kind is eight bytes", [word("boxDirect", 20, 1)], lose("boxDirect"))
case("first-capture-eight", "5.6 0 or at least 16", [word("boxThrough", 24, 8)], lose("boxThrough"))
case("box-word-28-not-zero", "5.6 zero", [word("boxThrough", 28, 1)], lose("boxThrough"))
case("capture-word-that-is-no-slot", "5.6 a slot or eight zero bytes", [word("boxDirect.capture", 0, 5)],
     lose("boxDirect"))
case("capture-slot-to-no-descriptor", "5.6 a recognized captureDescriptor",
     [slot_aim("boxCaptured.capture", "idData")],
     lambda m: (lose("boxCaptured")(m), m["facts"].remove(("capture", "pointer", "boxCaptured.capture", None)),
                m["facts"].append(("idData", "pointer", "boxCaptured.capture", None))))


def not_allocated(*boxes):
    def change(model):
        calls = {BOXES[box][3] for box in boxes}
        model["facts"] = [f for f in model["facts"] if not (f[1] == "allocated" and f[2] in calls)]
        lose(*boxes)(model)
    return change


case("box-without-capture-not-allocated", "5.6 with zero at 32 the address point must be allocated",
     [H.put("make.direct", H.NOP)], not_allocated("boxDirect"))
case("allocation-function-passes-another-register", "4.5 allocation function",
     [H.put("allocator", H.mov(0, 19), 4 * len(H.ENTER))], not_allocated("boxThrough", "boxTwice"))

assert H.CASES
BASE, CASES = H.BASE, H.CASES


def document():
    return H.document(BASE)
