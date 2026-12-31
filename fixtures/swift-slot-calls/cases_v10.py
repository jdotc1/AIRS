"""Hand-made cases of version 10 of the slot calls: the generic arguments that a method reads from the class metadata of
its receiver. The negative cases stand first: in each nothing proves that the word is a type.

cases.py loads this file and passes its own names to `build`, which adds cases for the images that are there."""
import struct


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, ldur, blr, RET = (G[n] for n in ("ldr", "ldur", "blr", "RET"))

    def indicated(loads):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                "conventionReason": "typeNotProven", "loads": loads}

    # ------------------------------------------------------------------ the generic arguments of self

    # `grecv` is the method that the vtable of the generic class Gen names: 3 and 12 words in front of and behind the
    # address point, 2 immediate members. Its one type argument stands at 8 * (12 - 2) = 80.
    calls = G["IMAGES"][G["PLAIN"]]
    PARAMETER, FLAGS, METHOD = ("Gen", 60), ("Gen", 0), ("Gen.m0", 0)
    flags = struct.unpack_from("<I", calls.data, calls.offset(FLAGS))[0]

    def self_loads(offset):
        return [("isa", "load", 0), ("m", "load", offset), ("v", "load", -8), ("s", "slot", 8)]

    def argument(name, why, row=None, offset=80, edits=(), rows=None):
        case(name, "5.3 the arguments of self", why, {"grecv": [
            At("isa", ldr(8, 20)), At("m", ldr(1, 8, offset)), At("v", ldur(9, 1, -8)), At("s", ldr(10, 9, 8)),
            site(blr(10), "blr", row or indicated(self_loads(offset))), RET]}, edits, rows)

    argument("v10-self-integer-parameter", "the word is an integer", edits=[calls.write(PARAMETER, b"\x82")])
    argument("v10-self-pack-parameter", "a class with a pack has no readable arguments",
             edits=[calls.write(PARAMETER, b"\x81")])
    argument("v10-self-word-behind-the-arguments", "the word belongs to no key parameter", offset=88)
    argument("v10-self-word-in-front-of-the-arguments", "the word belongs to no key parameter", offset=72)
    # The method tables are then read wrongly from here on, so the next class of the image loses its receiver too.
    LOST_NEXT = {"state": "unknown", "reason": "receiverNotProven", "loads": [("isa", "load", 0), ("slot", "slot", 80)]}
    argument("v10-self-resilient-superclass", "the offsets are computed at run time",
             edits=[calls.u32(FLAGS, flags | 0x20000000)], rows={"mrecv": LOST_NEXT})
    argument("v10-self-negative-immediate-members", "the offsets are not those of the sizes",
             edits=[calls.u32(FLAGS, flags | 0x10000000)])
    argument("v10-self-method-that-a-relative-word-leads-to", "it can be called through the word with another x20",
             edits=[calls.rel("plain.word", "grecv")])
    argument("v10-self-own-argument", "the method releases a value of the class's own argument", {
        "state": "convention", "table": "valueWitness", "offset": 8, "loads": self_loads(80),
        "convention": {"role": "destroy", "origin": "selfArgument", "register": 1, "kept": [],
                       "metadataFrom": {"root": "argument", "register": 20, "loads": [0, 80]}}})

    # The class of self comes masked and plain in one method: the word at 80 of both is one argument.
    masked = [G["adrp"](13, "slot.mask"), G["ldr_lo"](13, 13, "slot.mask"), ldr(13, 13)]

    def mixed(name, why, table, passed):
        """The table is read from the type in `table`, and the witness gets the one read from `passed`."""
        row = {"state": "convention", "table": "valueWitness", "offset": 8,
               "loads": self_loads(80),
               "convention": {"role": "destroy", "origin": "selfArgument", "register": 1, "kept": [],
                              "metadataFrom": {"root": "argument", "register": 20, "loads": [0, 80]}}}
        case(name, "5.3 the arguments of self", why, {"grecv": [
            At("isa", ldr(8, 20)), *masked, G["and_"](9, 8, 13), At("m", ldr(10, table, 80)), At("v", ldur(10, 10, -8)),
            At("s", ldr(10, 10, 8)), ldr(1, passed, 80), site(blr(10), "blr", row), RET]})

    mixed("v10-self-masked-table-plain-type", "the table from the masked class, the type from the plain one", 9, 8)
    mixed("v10-self-plain-table-masked-type", "the table from the plain class, the type from the masked one", 8, 9)
    case("v10-self-masked-on-one-path", "5.3 the arguments of self",
         "where a masked and a plain class meet in one register, nothing is known of it", {"grecv": Full([
             ldr(8, 20), *masked, G["mov"](9, 8), G["cbz"](2, "meet"), G["and_"](9, 8, 13), At("meet", ldr(1, 9, 80)),
             At("v", ldur(10, 1, -8)), At("s", ldr(10, 10, 8)),
             site(blr(10), "blr", indicated([("v", "load", -8), ("s", "slot", 8)])), RET])})

    # ------------------------------------------------------------------ a generic class and its subclass

    # `Mid<A, B>` has 14 words behind its address point and 4 immediate members: A stands at 80 and B at 88. `Sub` is a
    # subclass with one method of its own. Each class has one method in its vtable.
    encoded, uleb, B, NOP = (G[n] for n in ("encoded", "uleb", "B", "NOP"))
    ORDER = ["v10mid", "v10sub", "v10res", "v10kid", "v10object"]
    SIZES = dict.fromkeys(ORDER, 8)
    G["SIZES"].update(SIZES)

    def layout(at):
        image = G["Image"]()
        section = image.section
        text = section("__TEXT", "__text", 4)
        const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
        typeref, types = section("__TEXT", "__swift5_typeref", 2), section("__TEXT", "__swift5_types", 4)
        section("__DATA", "__data", 8).label("plain.word").u64(0)
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, [RET], at.get(name, 0), at))
        strings.label("name.demo").text("Demo")
        const.label("module").u32(0).rel(None).rel("name.demo")

        def klass(label, sizes, method, superclass=None, generic=False, resilient=False):
            flags = 0x80000050 | (0x80 if generic else 0) | (0x20000000 if resilient else 0)
            if superclass:
                typeref.label(f"super.{label}").mangled(*superclass)
            strings.label(f"name.{label}").text(label)
            const.align(4).label(label).u32(flags).rel("module").rel(f"name.{label}")
            const.rel(None).rel(None).rel(f"super.{label}" if superclass else None)
            const.u32(sizes[0], sizes[1], sizes[2], 0, 0)
            if generic:
                const.u32(0, 0).u16(2, 0, 2, 0).u8(0x80, 0x80).align(4)
            if resilient:
                const.rel("Mid")  # the record of the resilient superclass stands in front of the vtable
            const.u32(sizes[1] - 1, 1).label(f"{label}.m0").u32(0x10).rel(method)
            types.label(f"rec.{label}").rel(label)

        klass("Mid", (3, 14, 4), "v10mid", generic=True)
        klass("Sub", (3, 15, 1), "v10sub", superclass=[(1, "Mid"), "ySiSSG"])
        # A generic class with the flag of a resilient superclass, and its subclass.
        klass("Res", (3, 14, 4), "v10res", generic=True, resilient=True)
        klass("Kid", (3, 15, 1), "v10kid", superclass=[(1, "Res"), "ySiSSG"])
        # A generic subclass of a class of another module: the chain ends in front of it.
        klass("Object", (3, 14, 4), "v10object", superclass=["So8NSObjectC"], generic=True)
        return image

    class Family(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, {}

        def __init__(self):
            first = layout({}).build()
            built = layout(first.addresses).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G["PURE"])
            starts, previous = bytearray(), B.BASE
            for name in ORDER:
                starts += uleb(self.at[name] - previous)
                previous = self.at[name]
            starts += b"\0"
            starts += bytes(-len(starts) % 8)
            self.trie_at = len(data) + len(starts)
            for number, blob in ((0x26, bytes(starts)), (0x29, b""), (0x80000033, b"")):
                struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
                data += blob
            data += bytes(G["TRIE_ROOM"])
            linkedit = self.segment("__LINKEDIT")
            struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    IMAGE = "synthetic-family"
    G["IMAGES"][IMAGE] = family = Family()
    PROVEN = {"state": "convention", "table": "valueWitness", "offset": 8,
              "convention": {"role": "destroy", "origin": "selfArgument", "register": 1, "kept": []}}

    def member(name, why, function, offset, proven=False, edits=()):
        loads = self_loads(offset)
        row = ({**PROVEN, "loads": loads, "convention": {**PROVEN["convention"], "metadataFrom":
                {"root": "argument", "register": 20, "loads": [0, offset]}}} if proven else indicated(loads))
        case(name, "5.3 the arguments of self", why, {function: [
            At("isa", ldr(8, 20)), At("m", ldr(1, 8, offset)), At("v", ldur(9, 1, -8)), At("s", ldr(10, 9, 8)),
            site(blr(10), "blr", row), RET]}, edits, image=IMAGE)

    mid = struct.unpack_from("<I", family.data, family.offset(("Mid", 0)))[0]
    member("v10-superclass-with-a-resilient-superclass", "its offsets are computed at run time", "v10kid", 80)
    member("v10-superclass-with-negative-immediate-members", "its offsets are not those of the sizes", "v10sub", 80,
           edits=[family.u32(("Mid", 0), mid | 0x10000000)])
    member("v10-superclass-word-behind-its-arguments", "the word belongs to no key parameter", "v10sub", 96)
    member("v10-superclass-argument-in-a-subclass-method", "the word of the superclass holds its argument", "v10sub",
           80, proven=True)
    member("v10-second-parameter-of-the-superclass", "B stands 8 bytes behind A", "v10sub", 88, proven=True)
    member("v10-second-parameter-of-self", "B stands 8 bytes behind A", "v10mid", 88, proven=True)
    member("v10-argument-of-a-subclass-of-a-class-outside-the-image", "its own descriptor states the offset",
           "v10object", 80, proven=True)
