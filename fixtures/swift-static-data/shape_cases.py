"""The third and fourth hand-made images of the static data reader: shapes and conformances.

As in pattern_cases.py, each image is assembled word by word, what the contract says about it is
written out here, and each case states what a change of the image changes. No reader is run.
cases.py writes what this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
SHAPE_KINDS = ("existentialShape", "nonUniqueExistentialShape", "objcProtocolReference")


def helpers(name):
    """A copy of cases.py of its own, so that its helpers speak of one image."""
    spec = importlib.util.spec_from_file_location(name, HERE / "cases.py")
    made = importlib.util.module_from_spec(spec)
    sys.modules[name] = made
    spec.loader.exec_module(made)
    return made


# ------------------------------------------------------------------ what both images share


def assemble(H, layout):
    """As in pattern_cases.py, without stubs; `__bss` only where the layout has one."""
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data = built.addresses, bytearray(built.data)
    try:
        header = H.header_of(data, "__DATA", "__bss")
    except KeyError:
        pass
    else:
        struct.pack_into("<I", data, header + 48, 0)
        struct.pack_into("<I", data, header + 64, 1)
        struct.pack_into("<Q", data, H.segment(data, "__DATA") + 48, H.B.PAGE)
    starts, previous = bytearray(), H.B.BASE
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


FUNCTIONS = {name: [0xD65F03C0] for name in ("main", "inst", "witfn")}


def start(H):
    image = H.Image()
    text = image.section("__TEXT", "__text", 4)
    for name, words in FUNCTIONS.items():
        text.label(name)
        text.u32(*words)
    text.label("code.end")
    return image


def adopt(H, image_name, data, at, offsets):
    """From here the helpers of `H` speak of this image."""
    found = []
    for segment, section, writable in (("__TEXT", "__const", False), ("__TEXT", "__swift5_typeref", False),
                                       ("__DATA_CONST", "__const", False), ("__DATA", "__data", True),
                                       ("__DATA", "__bss", True)):
        try:
            header = H.header_of(data, segment, section)
        except KeyError:
            continue
        first, size = struct.unpack_from("<QQ", data, header + 32)
        found.append((f"{segment},{section}", first, first + size, writable))
    H.DATA, H.AT, H.OFFSET, H.NAME = data, at, offsets, image_name
    H.PLACES, H.CODE = found, (at["main"], at["code.end"])

    plain = H.document

    def document(model):
        """With what rows() of cases.py does not know: dropped records as proof, and `metadata`."""
        made = plain(model)
        made["model"] = "swift-static-data-v3"
        for row in made["records"]:
            extra = [at[source] for target, sources in model.get("dropped", {}).items()
                     if int(row["address"], 16) == at[target] for source in sources]
            if extra and row["state"] == "proven":
                row["provenBy"] = [hex(v) for v in sorted({int(v, 16) for v in row.get("provenBy", ())} | set(extra))]
        for row in made["unclaimed"]:
            low, high = int(row["address"], 16), int(row["end"], 16)
            inside = sorted({(at[label], kind) for label, kind in model.get("metadata", ()) if low <= at[label] < high})
            if inside:
                row["metadata"] = [{"address": hex(address), "kind": kind} for address, kind in inside]
        return made

    H.document = document


def word(H, label, delta, value):
    return [H.OFFSET[label] + delta, struct.pack("<I", value & 0xFFFFFFFF).hex()]


def aim(H, label, target, more=0, delta=0):
    """The self-relative word at `label` + `delta`, led to `target` + `more`."""
    return word(H, label, delta, H.AT[target] + more - (H.AT[label] + delta))


def base_of(proven, facts, metadata=()):
    return {"proven": proven, "facts": facts, "reasons": {}, "metadata": list(metadata), "dropped": {},
            "code": {"functions": len(FUNCTIONS), "words": len(FUNCTIONS), "data": 0, "refused": 0,
                     "lookupFunctions": 0},
            "captures": {"records": 0}}


def finish(model, referred):
    """Drop what nothing refers to any more; say who refers to the rest and what a name leads to."""
    proven = model["proven"]
    while True:
        referrers = {}
        for label, entry in proven.items():
            for _, _, target in entry["references"]:
                if target:
                    referrers.setdefault(target, set()).add(label)
        for target, sources in model["dropped"].items():
            referrers.setdefault(target, set()).update(sources)
        orphans = [label for label, entry in proven.items() if entry["kind"] in referred and label not in referrers]
        if not orphans:
            break
        for label in orphans:
            del proven[label]
    for label, entry in proven.items():
        if entry["kind"] in referred:
            entry["proof"] = sorted(referrers[label])
        for _, keys, target in entry["references"]:
            if keys["role"] == "symbolic" and target:
                found = proven.get(target, {}).get("kind")
                keys["targetKind"] = found if found in SHAPE_KINDS else "data"
    return model


def lose(*labels):
    def change(model):
        for label in labels:
            del model["proven"][label]
    return change


# ------------------------------------------------------------------ shapes


S = helpers("swift_static_shape_helpers")
CONTROLS = {"A": 0x0A, "B": 0x0B, "C": 0x0A, "D": 0x0A, "O": 0x0C}
TARGETS = {"A": "shapeA", "B": "shapeB", "C": "shapeC", "D": "shapeD", "O": "objcRef"}


def shape_layout(at):
    image = start(S)
    const = image.section("__TEXT", "__const")

    c = const.align(8).label("shapeA")
    c.u32(0).label("A.type").rel("si").label("A.header").u16(1, 2, 3, 0).label("A.descriptors").u8(0x80).align(4)
    c.label("A.first").u32(0x80).rel("ss").label("A.first.protocol").rel("protocol")
    c.label("A.second").u32(0x80).rel("sd").label("A.second.protocol").rel("slot.protocol", 1)
    c.label("shapeA.end")

    c = const.align(8).label("shapeB")
    c.label("B.cache").rel("cache").label("B.flags").u32(0x100).rel("si")
    c.label("B.header").u16(2, 1, 2, 0).label("B.general").u16(1, 0, 1, 0).u8(0x80, 0x80, 0x80).align(4)
    c.label("B.first").u32(1).rel("ss").rel("sd")
    c.label("shapeB.end")

    c = const.align(8).label("shapeC")
    c.label("C.flags").u32(0x202).rel("si").u16(1, 1, 0, 0).label("C.expression").rel("xm").u8(0).align(4)
    c.label("C.first").u32(0).rel("ss").label("C.first.protocol").rel("protocol.objc", 2)
    c.label("shapeC.end")

    c = const.align(8).label("shapeD")
    c.u32(0x1900).rel("si").u16(2, 3, 2, 0).u16(1, 1, 1, 0)
    c.label("D.class").u32(2).rel("ss").rel("sd")
    c.label("D.inverted").u32(5).rel("ss").label("D.inverted.set").u16(1, 3)
    c.label("D.layout").u32(0x1F).rel("sd").label("D.layout.word").u32(0)
    c.label("D.marker").u32(5).rel("ss").u16(0xFFFF, 0xFFFE)
    c.label("shapeD.end")

    c = const.align(8).label("objcRef")
    c.rel("slot.objc").rel("objcName")
    const.align(8).label("protocol").u64(0)
    const.label("protocol.objc").u64(0)
    const.label("protocol.indirect").u64(0)
    const.label("blob").u64(0x0101010101010101)
    for name in CONTROLS:
        const.align(8).label(f"ref.{name}").rel(f"name.{name}").u32(7 if name == "O" else 5)

    names = image.section("__TEXT", "__swift5_typeref", 4)
    for label, mangled in (("si", "Si"), ("ss", "SS"), ("sd", "Sd"), ("xm", "xm"),
                           ("objcName", "So16NSWindowDelegate_p")):
        names.align(2).label(label).text(mangled)
    for name, control in CONTROLS.items():
        tail = ("_p",) if name == "O" else ()
        names.label(f"name.{name}").mangled((control, TARGETS[name]), *tail)

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.objc").rebase("objcStruct")
    got.label("slot.protocol").rebase("protocol.indirect")
    got.label("slot.empty").u64(0)

    pointers = image.section("__DATA_CONST", "__const")
    for name in CONTROLS:
        pointers.label(f"pointer.{name}").rebase(f"ref.{name}")

    data = image.section("__DATA", "__data")
    data.label("cache").u64(0).label("cache.after").u64(0)
    data.label("objcStruct").u64(0)
    image.section("__DATA", "__bss", S.B.PAGE).label("cache.zero").u64(0)
    return image


adopt(S, "synthetic-shapes", *assemble(S, shape_layout))


def signature(parameters, requirements, keys):
    return {"parameters": parameters, "requirements": requirements, "keyArguments": keys}


def shape_base():
    at = S.AT
    off = lambda label, record, delta=0: at[label] + delta - at[record]

    def requirement(label, record, subject, second=None):
        rows = [S.name_of(subject, "requirementSubject", off(label, record, 4))]
        if second:
            rows.append(S.name_of(second, "requirementType", off(label, record, 8)))
        return rows

    def protocol(label, record, target, **more):
        return S.reference(off(label, record), "requirementProtocol", target, address=hex(at[target]), **more)

    def shape(label, kind, references, flags, *signatures):
        return S.record(kind, at[f"{label}.end"] - at[label], references, flags=hex(flags),
                        signatures=list(signatures))

    proven = {
        "shapeA": shape("shapeA", "existentialShape", [
            S.name_of("si", "existentialType", 4),
            *requirement("A.first", "shapeA", "ss"),
            protocol("A.first.protocol", "shapeA", "protocol", targetKind="protocolDescriptor"),
            *requirement("A.second", "shapeA", "sd"),
            protocol("A.second.protocol", "shapeA", "protocol.indirect", targetKind="protocolDescriptor",
                     slot=hex(at["slot.protocol"]), indirect=True)], 0, signature(1, 2, 3)),
        "shapeB": shape("shapeB", "nonUniqueExistentialShape", [
            S.name_of("cache", "uniqueCache", 0), S.name_of("si", "existentialType", 8),
            *requirement("B.first", "shapeB", "ss", "sd")], 0x100, signature(2, 1, 2), signature(1, 0, 1)),
        "shapeC": shape("shapeC", "existentialShape", [
            S.name_of("si", "existentialType", 4), S.name_of("xm", "typeExpression", off("C.expression", "shapeC")),
            *requirement("C.first", "shapeC", "ss"),
            protocol("C.first.protocol", "shapeC", "protocol.objc", targetKind="data", tag=2)],
            0x202, signature(1, 1, 0)),
        "shapeD": shape("shapeD", "existentialShape", [
            S.name_of("si", "existentialType", 4), *requirement("D.class", "shapeD", "ss", "sd"),
            *requirement("D.inverted", "shapeD", "ss"), *requirement("D.layout", "shapeD", "sd"),
            *requirement("D.marker", "shapeD", "ss")], 0x1900, signature(2, 3, 2), signature(1, 1, 1)),
        "objcRef": S.record("objcProtocolReference", 8, [
            S.name_of("slot.objc", "protocolSlot", 0), S.name_of("objcName", "protocolName", 4)]),
        "cache": S.record("existentialShapeCache", 8),
    }
    for label, mangled, text in (("si", "Si", "Swift.Int"), ("ss", "SS", "Swift.String"), ("sd", "Sd", "Swift.Double"),
                                 ("xm", "xm", "A.Type"),
                                 ("objcName", "So16NSWindowDelegate_p", "__C.NSWindowDelegate")):
        proven[label] = S.record("typeName", len(mangled) + 1, name=S.type_name(mangled, text))
    facts = [("objcStruct", "pointer", "slot.objc", None), ("protocol.indirect", "pointer", "slot.protocol", None)]
    for name, control in CONTROLS.items():
        target = TARGETS[name]
        proven[f"ref.{name}"] = S.record("typeNameReference", 8, [S.name_of(f"name.{name}")], [f"name.{name}"])
        facts.append((f"ref.{name}", "pointer", f"pointer.{name}", None))
        address = hex(at[target])
        if control == 0x0C:
            made = {"form": "direct", "kind": "objcProtocol", "address": address, "name": "__C.NSWindowDelegate"}
            proven[f"name.{name}"] = S.record("typeName", 8, [S.symbolic(control, target, address=address)],
                                              name=S.type_name("______p", "__C.NSWindowDelegate", [made]))
        else:
            made = {"form": "direct", "kind": "existentialShape", "address": address, "declined": "existentialShape"}
            more = {"declined": "existentialShape"} if control == 0x0B else {}
            proven[f"name.{name}"] = S.record(
                "typeName", 6, [S.symbolic(control, target, address=address, **more)],
                name=S.type_name("_____", references=[made], declined="reference:existentialShape"))
    return base_of(proven, facts)


SHAPE_REFERRED = ("typeName", "existentialShapeCache") + SHAPE_KINDS
S.BASE, S.CASES = finish(shape_base(), SHAPE_REFERRED), []


def shape_case(name, rule, edits=(), change=None):
    def both(model):
        if change:
            change(model)
        finish(model, SHAPE_REFERRED)
    S.case("shapes-" + name, rule, edits, both)


def sw(label, delta, value):
    return word(S, label, delta, value)


def byte(label, delta, value):
    return [S.OFFSET[label] + delta, bytes([value]).hex()]


def halves(label, delta, first, second):
    return sw(label, delta, first | second << 16)


shape_case("image-as-built", "all")

shape_case("parameters-not-one-more-than-generalized", "5.7 p = g + 1", [halves("A.header", 0, 2, 2)], lose("shapeA"))
shape_case("generalization-of-no-parameter", "5.7 with 0x100, g is at least 1",
           [halves("B.header", 0, 1, 1), halves("B.header", 4, 1, 0), halves("B.general", 0, 0, 0),
            halves("B.general", 4, 0, 0)], lose("shapeB"))
shape_case("key-arguments-one-too-many", "5.7 counts of k", [halves("A.header", 4, 4, 0)], lose("shapeA"))
shape_case("key-arguments-with-a-plain-parameter", "5.7 k counts the bytes 0x80", [byte("A.descriptors", 0, 0)],
           lose("shapeA"))


def fewer_keys(model):
    model["proven"]["shapeA"]["more"]["signatures"] = [signature(1, 2, 2)]


shape_case("plain-parameter-that-is-not-counted", "5.7 a descriptor byte may be 0",
           [byte("A.descriptors", 0, 0), halves("A.header", 4, 2, 0)], fewer_keys)
shape_case("descriptor-byte-other", "5.7 each is 0x80 or 0", [byte("A.descriptors", 0, 0x81)], lose("shapeA"))
shape_case("padding-not-zero", "5.7 zero bytes to a multiple of 4", [byte("A.descriptors", 1, 1)], lose("shapeA"))
shape_case("header-flags-not-zero", "5.7 header flags 0", [halves("A.header", 4, 3, 1)], lose("shapeA"))
shape_case("special-kind-three", "5.7 flags", [sw("shapeA", 0, 3)], lose("shapeA"))
shape_case("flag-suggested-witnesses", "5.7 0x400 is not read", [sw("shapeA", 0, 0x400)], lose("shapeA"))
shape_case("flag-type-packs", "5.7 0x2000 is not read", [sw("shapeA", 0, 0x2000)], lose("shapeA"))
shape_case("flag-no-meaning", "5.7 no other bit", [sw("shapeA", 0, 0x4000)], lose("shapeA"))
shape_case("type-expression-without-metatype-kind", "5.7 0x200 exactly with kind 2", [sw("C.flags", 0, 0x200)],
           lose("shapeC"))
shape_case("metatype-kind-without-expression", "5.7 0x200 exactly with kind 2", [sw("shapeA", 0, 2)], lose("shapeA"))
shape_case("implicit-generalization-without-signature", "5.7 0x1000 only with 0x100", [sw("shapeA", 0, 0x1000)],
           lose("shapeA"))
shape_case("metatype-text-without-m", "5.7 x followed by m", [byte("xm", 1, ord("x"))], lose("shapeC"))
shape_case("existential-type-null", "5.7 not null", [sw("A.type", 0, 0)], lose("shapeA"))
shape_case("existential-type-with-a-reference", "5.7 a name without symbolic references",
           [aim(S, "A.type", "name.A")], lose("shapeA"))
shape_case("requirement-flags-three", "5.7 requirement flags", [sw("A.first", 0, 3)], lose("shapeA"))
shape_case("requirement-subject-null", "5.7 subject not null", [sw("A.first", 4, 0)], lose("shapeA"))
shape_case("protocol-with-the-objc-tag", "5.7 flags 0x80, bit 1 clear",
           [aim(S, "A.first.protocol", "protocol", 2)], lose("shapeA"))
shape_case("objc-protocol-without-the-tag", "5.7 flags 0, bit 1 set",
           [aim(S, "C.first.protocol", "protocol.objc")], lose("shapeC"))
shape_case("protocol-null", "5.7 offset 0 is null", [sw("A.first.protocol", 0, 0)], lose("shapeA"))
shape_case("inverted-set-zero", "5.7 set 1, 2 or 3", [halves("D.inverted.set", 0, 1, 0)], lose("shapeD"))
shape_case("inverted-set-four", "5.7 set 1, 2 or 3", [halves("D.inverted.set", 0, 1, 4)], lose("shapeD"))
shape_case("inverted-index-past-the-parameters", "5.7 index below the parameter count",
           [halves("D.inverted.set", 0, 2, 1)], lose("shapeD"))
shape_case("layout-word-not-zero", "5.7 u32 0", [sw("D.layout.word", 0, 1)], lose("shapeD"))


def cache_elsewhere(target):
    def change(model):
        entry = model["proven"]["shapeB"]
        entry["references"][0] = S.name_of(target, "uniqueCache", 0)
        model["proven"][target] = S.record("existentialShapeCache", 8)
    return change


shape_case("cache-in-zero-fill", "5.7 a cache may be zero-fill", [aim(S, "B.cache", "cache.zero")],
           cache_elsewhere("cache.zero"))
shape_case("cache-null", "5.7 cache not null", [sw("B.cache", 0, 0)], lose("shapeB"))
shape_case("cache-not-zero", "5.7 a cache is eight zero bytes", [sw("cache", 4, 1)], lose("shapeB"))
shape_case("cache-not-at-eight", "5.7 a cache is at a multiple of 8", [aim(S, "B.cache", "cache", 4)],
           lose("shapeB"))


def lead(model, name, target, **keys):
    """The symbolic reference of name.`name`, led elsewhere; `keys` are those of the row."""
    control = CONTROLS[name]
    entry = model["proven"][f"name.{name}"]
    entry["references"] = [S.symbolic(control, target, **keys)]
    made = entry["more"]["name"]["references"][0]
    made.pop("address")
    if "address" in keys:
        made["address"] = keys["address"]


def two_kinds(model):
    lead(model, "A", "shapeB", address=hex(S.AT["shapeB"]))
    del model["proven"]["shapeA"]
    entry = model["proven"].pop("shapeB")
    for _, _, target in entry["references"]:
        model["facts"].append((target, "record", "shapeB", None))
        model["dropped"].setdefault(target, []).append("shapeB")
    model["reasons"]["shapeB"] = "overlap"


shape_case("one-target-of-both-forms", "5.7, 5.10 two kinds at one address",
           [aim(S, "name.A", "shapeB", delta=1)], two_kinds)


def unaligned_target(model):
    S.AT["blob.byte"] = S.AT["blob"] + 1
    made = model["proven"]["name.A"]["more"]["name"]["references"][0]
    model["proven"]["name.A"]["references"] = [S.symbolic(0x0A, "blob.byte", address=hex(S.AT["blob.byte"]))]
    made.pop("address")
    del model["proven"]["shapeA"]


shape_case("accessor-form-to-an-unaligned-byte", "6.2 the target of 0x0a needs no alignment",
           [aim(S, "name.A", "blob", 1, delta=1)], unaligned_target)


def unmapped_target(model):
    lead(model, "A", None, declined="existentialShape")
    del model["proven"]["shapeA"]
    model["proven"]["name.A"]["references"][0][1]["targetKind"] = "data"


shape_case("accessor-form-to-no-mapped-byte", "6.2 an unmapped target has no address",
           [sw("name.A", 1, 0x7FFFFF00)], unmapped_target)


def no_protocol_record(model):
    del model["proven"]["objcRef"]


shape_case("objc-slot-that-does-not-resolve", "5.8 a pointer slot that resolves",
           [aim(S, "objcRef", "slot.empty")], no_protocol_record)


def declined_protocol(model):
    no_protocol_record(model)
    entry = model["proven"]["name.O"]
    offset, keys, target = entry["references"][0]
    keys["declined"] = "objcProtocolReference"
    made = {"form": "direct", "kind": "objcProtocol", "address": hex(S.AT["objcRef"]),
            "declined": "objcProtocolReference"}
    entry["more"]["name"] = S.type_name("______p", references=[made], declined="reference:objcProtocolReference")


shape_case("objc-name-with-a-reference", "5.8 a name without symbolic references; M declines",
           [aim(S, "objcRef", "name.A", delta=4)], declined_protocol)


# ------------------------------------------------------------------ conformances


C = helpers("swift_static_conformance_helpers")
TRAITS = {0x40: "retroactive", 0x10000: "resilientWitnesses", 0x20000: "genericWitnessTable",
          0x80000: "globalActorIsolation"}
FLAGS = {
    "static": 0, "indirect": 1 << 3, "objc": 2 << 3, "pattern": 0x20000, "resilient": 0x10000, "retro": 0x40,
    "conditions": 9 << 8, "packs": 2 << 24, "actor": 0x80000,
    "all": 0x40 | 1 << 8 | 1 << 24 | 0x10000 | 0x20000 | 0x80000,
}


def conformance_layout(at):
    image = start(C)
    c = image.section("__TEXT", "__const")
    c.label("protocol").u64(0).label("protocol.objc").u64(0).label("protocol.indirect").u64(0)
    c.label("type").u64(0).label("type.indirect").u64(0).label("module").u64(0).label("actorConformance").u64(0)
    c.label("requirement").u64(0)
    for name, flags in FLAGS.items():
        c.align(8).label(name)
        if name == "indirect":
            c.rel("slot.protocol", 1).rel("slot.type")
        else:
            c.rel("protocol").rel("className" if name == "objc" else "type")
        c.label(f"{name}.table").rel(f"table.{name}").label(f"{name}.flags").u32(flags)
        if flags & 0x40:
            c.label(f"{name}.module").rel("module")
        if name == "conditions":
            c.label("q.protocol").u32(0xA0).rel("si").rel("protocol")
            c.label("q.objc").u32(0).rel("ss").rel("protocol.objc", 2)
            c.label("q.indirect").u32(0x80).rel("sd").rel("slot.protocol", 1)
            c.label("q.same").u32(0x101).rel("ss").rel("sd")
            c.label("q.class").u32(2).rel("si").rel("sd")
            c.label("q.shape").u32(4).rel("ss").rel("sd")
            c.label("q.inverted").u32(5).rel("ss").label("q.inverted.set").u16(9, 2)
            c.label("q.marker").u32(0x25).rel("ss").u16(0xFFFF, 0xFFFD)
            c.label("q.layout").u32(0x3F).rel("ss").label("q.layout.word").u32(0)
        if name == "all":
            c.label("all.condition").u32(1).rel("ss").rel("sd")
        if name == "packs":
            c.label("packs.first").u16(0, 0, 0, 0).label("packs.second").u16(1, 1, 0, 0)
        if name == "all":
            c.label("all.pack").u16(1, 0, 0, 0)
        if name == "resilient":
            c.label("resilient.count").u32(3)
            c.rel("requirement").label("w.function").rel("witfn")
            c.rel("requirement").label("w.name").rel("ss", 1)
            c.rel("requirement").label("w.other").rel("private", 1)
        if name == "all":
            c.u32(1).rel("requirement").rel("witfn")
        if flags & 0x20000:
            c.label(f"{name}.sizes").u16(3, 5).label(f"{name}.instantiator").rel("inst")
            c.label(f"{name}.private").rel("private")
        if flags & 0x80000:
            c.label(f"{name}.actor").rel("sd").label(f"{name}.actorConformance").rel("actorConformance")
        c.label(f"{name}.end")

    names = image.section("__TEXT", "__swift5_typeref", 4)
    for label, mangled in (("si", "Si"), ("ss", "SS"), ("sd", "Sd")):
        names.align(2).label(label).text(mangled)
    strings = image.section("__TEXT", "__cstring", 1)
    strings.label("className").text("NSThing")
    strings.label("emptyName").text("")
    proto = image.section("__TEXT", "__swift5_proto", 4)
    for name in FLAGS:
        proto.label(f"proto.{name}").rel(name)

    got = image.section("__DATA_CONST", "__got")
    got.label("slot.protocol").rebase("protocol.indirect")
    got.label("slot.type").rebase("type.indirect")
    tables = image.section("__DATA_CONST", "__const")
    for name in FLAGS:
        tables.label(f"table.{name}").u64(0)
    image.section("__DATA", "__data").label("private").u64(0)
    return image


adopt(C, "synthetic-conformances", *assemble(C, conformance_layout))


def conformance_base():
    at = C.AT

    def row(record, where, role, target, kind=None, **more):
        keys = {"address": hex(at[target]), **more}
        if kind:
            keys["targetKind"] = kind
        return C.reference(where - at[record], role, target, **keys)

    def name_row(record, where, role, target):
        return row(record, where, role, target, "data")

    proven = {}
    for name, flags in FLAGS.items():
        refs, start_ = [], at[name]
        if name == "indirect":
            refs.append(row(name, start_, "protocol", "protocol.indirect", "protocolDescriptor",
                            slot=hex(at["slot.protocol"]), indirect=True))
            refs.append(row(name, start_ + 4, "conformingType", "type.indirect", "typeDescriptor",
                            slot=hex(at["slot.type"]), indirect=True))
        else:
            refs.append(row(name, start_, "protocol", "protocol", "protocolDescriptor"))
            refs.append(row(name, start_ + 4, "conformingType", "className" if name == "objc" else "type",
                            "data" if name == "objc" else "typeDescriptor"))
        refs.append(row(name, start_ + 8, "witnessTable", f"table.{name}", "witnessTable"))
        if flags & 0x40:
            refs.append(row(name, at[f"{name}.module"], "retroactiveContext", "module", "contextDescriptor"))
        more = {}
        if name == "conditions":
            for label, subject, second in (
                    ("q.protocol", "si", "protocol"), ("q.objc", "ss", "objc"), ("q.indirect", "sd", "indirect"),
                    ("q.same", "ss", "type"), ("q.class", "si", "type"), ("q.shape", "ss", "type"),
                    ("q.inverted", "ss", None), ("q.marker", "ss", None), ("q.layout", "ss", None)):
                refs.append(name_row(name, at[label] + 4, "requirementSubject", subject))
                where = at[label] + 8
                if second == "type":
                    refs.append(name_row(name, where, "requirementType", "sd"))
                elif second == "protocol":
                    refs.append(row(name, where, "requirementProtocol", "protocol", "protocolDescriptor"))
                elif second == "objc":
                    refs.append(row(name, where, "requirementProtocol", "protocol.objc", "data", tag=2))
                elif second == "indirect":
                    refs.append(row(name, where, "requirementProtocol", "protocol.indirect", "protocolDescriptor",
                                    slot=hex(at["slot.protocol"]), indirect=True))
            more["requirements"] = 9
        if name == "all":
            refs.append(name_row(name, at["all.condition"] + 4, "requirementSubject", "ss"))
            refs.append(name_row(name, at["all.condition"] + 8, "requirementType", "sd"))
            more.update(requirements=1, packs=1)
        if name == "packs":
            more["packs"] = 2
        if flags & 0x10000:
            if name == "resilient":
                witnesses = [(at["w.function"], "witfn", "code", {}), (at["w.name"], "ss", "data", {"tag": 1}),
                             (at["w.other"], "private", "data", {"tag": 1})]
            else:
                witnesses = [(at["all.pack"] + 8 + 8, "witfn", "code", {})]
            for where, target, kind, tag in witnesses:
                refs.append(row(name, where - 4, "witnessRequirement", "requirement", "protocolRequirement"))
                refs.append(row(name, where, "witness", target, kind, **tag))
            more["witnesses"] = len(witnesses)
        if flags & 0x20000:
            refs.append(row(name, at[f"{name}.instantiator"], "instantiator", "inst", "code"))
            refs.append(row(name, at[f"{name}.private"], "privateData", "private", "data"))
            more["instantiation"] = {"words": 3, "privateWords": 2}
        if flags & 0x80000:
            refs.append(name_row(name, at[f"{name}.actor"], "globalActor", "sd"))
            refs.append(row(name, at[f"{name}.actorConformance"], "globalActorConformance", "actorConformance",
                            "conformanceDescriptor"))
        traits = sorted(text for bit, text in TRAITS.items() if flags & bit)
        if traits:
            more["traits"] = traits
        proven[name] = C.record("conformanceDescriptor", at[f"{name}.end"] - start_, refs, [f"proto.{name}"], **more)
    for label, mangled, text in (("si", "Si", "Swift.Int"), ("ss", "SS", "Swift.String"), ("sd", "Sd", "Swift.Double")):
        proven[label] = C.record("typeName", 3, name=C.type_name(mangled, text))
    facts = [(name, "metadata", f"proto.{name}", None) for name in FLAGS]
    facts += [("protocol.indirect", "pointer", "slot.protocol", None),
              ("type.indirect", "pointer", "slot.type", None)]
    metadata = [(name, "conformanceDescriptor") for name in FLAGS]
    metadata += [(f"table.{name}", "witnessTable") for name in FLAGS]
    return base_of(proven, facts, metadata)


C.BASE, C.CASES = finish(conformance_base(), ("typeName",)), []


def conformance_case(name, rule, edits=(), change=None):
    def both(model):
        if change:
            change(model)
        finish(model, ("typeName",))
    C.case("conformances-" + name, rule, edits, both)


def cw(label, delta, value):
    return word(C, label, delta, value)


def fails(name, rule, record, edits, change=None):
    def both(model):
        lose(record)(model)
        if change:
            change(model)
    conformance_case(name, rule, edits, both)


def no_table(record):
    def change(model):
        model["metadata"].remove((f"table.{record}", "witnessTable"))
    return change


def without_row(record, role):
    def change(model):
        entry = model["proven"][record]
        entry["references"] = [r for r in entry["references"] if r[1]["role"] != role]
    return change


conformance_case("image-as-built", "all")



def of_a_protocol(record):
    def change(model):
        entry = model["proven"][record]
        entry["more"]["traits"] = sorted([*entry["more"].get("traits", ()), "conformanceOfProtocol"])
        for reference in entry["references"]:
            if reference[1]["role"] == "conformingType":
                reference[1]["targetKind"] = "contextDescriptor"
    return change


for record in ("static", "indirect"):
    conformance_case(f"of-a-protocol-{record}", "6.2 with conformanceOfProtocol the type is an extension",
                     [cw(f"{record}.flags", 0, FLAGS[record] | 0x40000)], of_a_protocol(record))
fails("protocol-null", "5.9 protocol not null", "static", [cw("static", 0, 0)])
fails("type-null", "5.9 conforming type not null", "static", [cw("static", 4, 0)])
fails("table-null-without-generic-table", "5.9 null only with genericWitnessTable", "static",
      [cw("static.table", 0, 0)], no_table("static"))


def pattern_without_table(model):
    without_row("pattern", "witnessTable")(model)
    no_table("pattern")(model)


conformance_case("table-null-with-generic-table", "5.9 null with genericWitnessTable", [cw("pattern.table", 0, 0)],
                 pattern_without_table)
fails("private-size-even", "5.9 an even number does not fit", "pattern", [cw("pattern.sizes", 0, 3 | 4 << 16)])
fails("instantiator-not-code", "5.9 null or a code reference", "pattern",
      [aim(C, "pattern.instantiator", "private")])
conformance_case("instantiator-null", "5.9 instantiator may be null", [cw("pattern.instantiator", 0, 0)],
                 without_row("pattern", "instantiator"))
conformance_case("private-data-null", "5.9 private data may be null", [cw("pattern.private", 0, 0)],
                 without_row("pattern", "privateData"))
fails("resilient-count-zero", "5.9 count at least 1", "resilient", [cw("resilient.count", 0, 0)])
fails("count-past-the-section", "5 inside one data place", "resilient", [cw("resilient.count", 0, 100000)])
fails("witness-null", "5.9 witness not null", "resilient", [cw("w.function", 0, 0)])
fails("witness-null-with-the-tag", "5.9 witness not null once bit 0 is cleared", "resilient", [cw("w.name", 0, 1)])
fails("unrecognized-flag", "5.9 no unrecognized bit", "static", [cw("static.flags", 0, 1 << 20)])
fails("type-kind-three", "5.9 another kind stays unknown", "static", [cw("static.flags", 0, 3 << 3)])
fails("requirement-flag-unknown", "5.9 requirement flags", "conditions", [cw("q.same", 0, 0x41)])
fails("requirement-0x100-on-a-protocol", "5.9 all but the first two may have 0x100", "conditions",
      [cw("q.protocol", 0, 0x180)])
fails("inverted-set-zero", "5.9 set of kind 5", "conditions", [cw("q.inverted.set", 0, 9)])
fails("inverted-set-four", "5.9 set of kind 5", "conditions", [cw("q.inverted.set", 0, 9 | 4 << 16)])
fails("inverted-no-parameter-with-a-small-set", "5.9 index 0xffff", "conditions", [cw("q.inverted.set", 0, 0xFFFF | 1 << 16)])
fails("layout-word-not-zero", "5.9 u32 0", "conditions", [cw("q.layout.word", 0, 1)])
fails("pack-kind-two", "5.9 first u16 is 0 or 1", "packs", [cw("packs.second", 0, 2 | 1 << 16)])
fails("pack-last-not-zero", "5.9 last u16 is 0", "packs", [cw("packs.second", 4, 1 << 16)])


def no_class_name(model):
    model["facts"] = [f for f in model["facts"] if f[0] != "className"]


fails("class-name-empty", "5.9 a C string that is not empty", "objc", [aim(C, "objc", "emptyName", delta=4)],
      no_class_name)


def not_read(record):
    """No word of __swift5_proto reads a descriptor at this address."""
    def change(model):
        model["facts"] = [f for f in model["facts"] if f[2] != f"proto.{record}"]
        model["metadata"] = [m for m in model["metadata"] if m[0] not in (record, f"table.{record}")]
    return change


fails("descriptor-not-at-four", "5.9 M reads none at an unaligned address", "static",
      [aim(C, "proto.static", "static", 2)], not_read("static"))
fails("two-words-for-one-descriptor", "5.9 a later word reads none", "indirect",
      [aim(C, "proto.indirect", "static")], not_read("indirect"))


def conformance_in_the_image(model):
    entry = model["proven"]["actor"]
    entry["references"] = [r for r in entry["references"] if r[1]["role"] != "globalActorConformance"]
    entry["references"].append(C.reference(C.AT["actor.actorConformance"] - C.AT["actor"], "globalActorConformance",
                                           "static", address=hex(C.AT["static"]), targetKind="conformanceDescriptor"))


conformance_case("actor-conformance-in-the-image", "6.1 only the word of the section proves a descriptor",
                 [aim(C, "actor.actorConformance", "static")], conformance_in_the_image)


class Both:
    """Both images and their cases, as cases.py writes them."""

    IMAGES = tuple((H.NAME, H.DATA, lambda H=H: H.document(H.BASE)) for H in (S, C))
    CASES = S.CASES + C.CASES


IMAGES, CASES = Both.IMAGES, Both.CASES
