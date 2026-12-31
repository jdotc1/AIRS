"""Hand-made cases of version 12 of the slot calls: a word of a proven record counts from its own address alone, and
`refusal` says why a call has no pair or no closed set. In the image three words of proven records meet the start of
a function whose callers are known: one of a conformance descriptor and one of a type descriptor by the offset from
`imageBase`, and one of the type descriptor from an address that a pointer slot states. The negative cases stand first.

cases.py loads this file and passes its own names to `build`."""
import struct

IMAGE = "synthetic-records"
PAIR = {"method": 20, "name": 28, "nested": 36}  # the three witnesses of the conformance: requirement, witness


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, mov, movz, adrp, addi, bl, blr, cbz, b = (
        G[n] for n in ("ldr", "mov", "movz", "adrp", "addi", "bl", "blr", "cbz", "b"))
    RET, NOP, encoded, uleb, B = (G[n] for n in ("RET", "NOP", "encoded", "uleb", "B"))
    trie, export = G["trie"], G["export"]

    ORDER = ["r12user", "r12conf", "r12type", "r12early", "r12acc", "r12target", "r12probe"]
    SIZES = {"r12user": 20, "r12conf": 4, "r12type": 4, "r12early": 3, "r12acc": 2, "r12target": 2, "r12probe": 12}
    G["SIZES"].update(SIZES)

    def known(f="r12target"):
        return {"state": "function", "call": "unstated", "context": "none", "basis": "arguments", "closed": True,
                "targets": [f]}

    def rejected(condition, at=None):
        found = {"by": "notInternal", "condition": condition}
        if at is not None:
            found["at"] = at
        return {"state": "unknown", "reason": "noTable", "refusal": found}

    def takes(row):
        return [NOP, site(blr(1), "blr", row), RET]

    def early(row):
        return [site(blr(1), "blr", row), RET]

    def give(*functions, last=RET):
        """Each function is called with the address of r12target in x1."""
        words = [adrp(1, "r12target"), lambda here, at: addi(1, 1, at["r12target"] & 0xFFF)]
        return [w for f in functions for w in (*words, bl(f))] + [last]

    BODIES = {"r12user": give("r12conf", "r12type", "r12early"), "r12conf": takes(known()), "r12type": takes(known()),
              "r12early": early(known())}

    def layout(at):
        image = G["Image"]()
        section = image.section
        text = section("__TEXT", "__text", 4)  # in front of the records, so that they do not move it
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, BODIES.get(name, [RET]), at.get(name, 0), at))
        types, protos = section("__TEXT", "__swift5_types", 4), section("__TEXT", "__swift5_protos", 4)
        proto, names = section("__TEXT", "__swift5_proto", 4), section("__TEXT", "__swift5_typeref", 2)
        const = section("__TEXT", "__const", 8)
        got, data = section("__DATA_CONST", "__const", 8), section("__DATA", "__data", 8)
        types.label("rec.type").rel("type")
        types.label("rec.more").rel("other")
        protos.label("rec.P").rel("P")
        proto.label("rec.conf").rel("conf")
        names.label("name.Si").text("Si")
        names.align(2).label("name.nested").raw(b"\xff\x07").rel("r12acc")
        const.label("module").u32(0).rel(None).rel("s.demo")
        const.label("s.demo").text("Demo")
        const.label("s.P").text("P")
        const.label("s.other").text("Other")
        const.align(4).label("P").u32(0x10043).rel("module").rel("s.P").u32(0, 4).rel(None)
        for label, flags in (("P.base", 0x00), ("P.method", 0x11), ("P.name", 0x07), ("P.nested", 0x08)):
            const.label(label).u32(flags).rel(None)
        const.label("other").u32(0x51).rel("module").rel("s.other").rel(None).rel(None).u32(0, 0)
        const.label("spare.conf").rel("P").rel("other").rel(None).u32(0)
        const.align(8).label("conf").rel("P").rel("type").rel(None).u32(0x10000).u32(3)
        const.rel("P.method").rel("r12target")
        for requirement, name in (("P.name", "name.Si"), ("P.nested", "name.nested")):
            const.rel(requirement).rel(name, 1)
        far = [at.get(name, B.BASE + 0x1000) - B.BASE for name in ("r12conf", "r12type")]
        # The type stands as far behind the word that leads to it as r12conf behind the start of the image, and its
        # name as far behind the word that leads to that as r12type.
        const.raw(bytes(far[0] + 4 - 44))
        const.label("type").u32(0x51).rel("module").rel("s.type").rel("r12acc").rel(None).u32(0, 0)
        const.raw(bytes(far[1] + 8 - 28)).label("s.type").text("Met")
        got.label("states.type").rebase("type")  # r12early stands 12 bytes in front of the accessor
        for index in range(4):
            got.label(f"ref.P.{index}").rebase("P")
        got.label("ref.other").rebase("other")
        data.label("front").rebase("module")  # so that the next slot is not the first of its chain
        data.label("spare").rebase("module")
        data.label("table").rebase("conf")
        data.label("cache").u64(0, 0)
        return image

    class Records(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, BODIES

        def __init__(self):
            first = layout({}).build()
            second = layout(first.addresses).build()
            built = layout(second.addresses).build()
            assert built.addresses == second.addresses
            self.at, data = built.addresses, bytearray(built.data)
            assert self.at["type"] - self.at["conf"] - 4 == self.at["r12conf"] - B.BASE
            assert self.at["s.type"] - self.at["type"] - 8 == self.at["r12type"] - B.BASE
            assert self.at["r12acc"] - 12 == self.at["r12early"]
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

    a = G["IMAGES"][IMAGE] = Records()
    RULE = "5.2 words of proven records"

    def conformance(name, why, *edits, met=True, row=None):
        """The word at 4 of the conformance descriptor meets r12conf, unless the record is proven."""
        case(name, RULE, why, {"r12conf": takes(row or (rejected(3, ("conf", 4)) if met else known()))}, list(edits),
             image=IMAGE)

    def head(name, why, *edits, met=True, more=None):
        """The word at 8 of the type descriptor meets r12type, and the word at 12 meets r12early."""
        bodies = {"r12type": takes(rejected(3, ("type", 8)) if met else known()),
                  "r12early": early(rejected(3, ("type", 12)) if met else known()), **(more or {})}
        case(name, RULE, why, bodies, list(edits), image=IMAGE)

    def witness(name):
        return ("conf", PAIR[name] + 4)

    # ------------------------------------------------------------------ negative: the conformance is not proven

    conformance("v12-conformance-in-no-list", "nothing says that a record stands there",
                a.rel("rec.conf", "spare.conf"))
    # With a pack descriptor the count of the witnesses is the word at 24, and they reach over the type.
    head("v12-conformance-with-an-unknown-flag", "bit 24 counts pack descriptors, which are not read",
         a.u32(("conf", 12), 0x1010000), more={"r12conf": takes(rejected(3, ("conf", 4)))})
    conformance("v12-conformance-with-a-global-actor", "words that are not read stand behind it",
                a.u32(("conf", 12), 0x90000))
    conformance("v12-conformance-without-a-protocol", "M declines it", a.u32("conf", 0))
    conformance("v12-witness-table-that-is-no-slot", "a pattern begins with its descriptor",
                a.rel(("conf", 8), "cache"))
    conformance("v12-witness-table-of-another-conformance", "the slot leads elsewhere", a.rel(("conf", 8), "spare"))
    conformance("v12-method-witness-that-is-data", "a method asks for a function", a.rel(witness("method"), "s.demo"))
    conformance("v12-type-witness-without-the-mark", "a name has its low bit set", a.rel(witness("name"), "name.Si"))
    conformance("v12-nested-witness-that-is-a-name", "a nested conformance asks for FF 07 and a function",
                a.rel(witness("nested"), ("name.Si", 1)))
    conformance("v12-requirement-of-an-unknown-kind", "kind 9 is not known", a.u32("P.nested", 9))
    conformance("v12-requirement-that-is-none", "the word leads between two requirements",
                a.rel(("conf", PAIR["name"]), ("P.name", 4)))
    conformance("v12-conformance-that-another-overlaps", "the bytes at 16 belong to two records",
                a.rel("rec.more", ("conf", 16)))
    slot = next(f"ref.P.{i}" for i in range(4) if (a.at[f"ref.P.{i}"] - a.at["conf"]) % 32 == 16)
    # A conformance without witnesses; the last five bits of its first word are 17, the kind of a struct.
    INDIRECT = [a.u32("conf", a.at[slot] - a.at["conf"] | 1), a.u32(("conf", 12), 0)]
    conformance("v12-type-at-the-start-of-a-conformance", "two records of different kinds", *INDIRECT,
                a.rel("rec.more", "conf"))
    conformance("v12-word-behind-a-conformance", "a word of no record counts from the start of the image as well",
                a.u32(("conf", 44), a.at["r12conf"] - B.BASE), row=rejected(3, ("conf", 44)))

    # ------------------------------------------------------------------ negative: the head of the type is not proven

    FLAGS = 0x51
    SINGLETON = [a.u32("type", FLAGS | 0x10000), a.rel(("type", 28), "cache"), a.rel(("type", 32), "s.demo"),
                 a.rel(("type", 36), "r12acc")]
    head("v12-type-in-no-list", "nothing says that a record stands there", a.rel("rec.type", "other"))
    head("v12-type-without-a-module", "every type stands in a context; so the conformance has a type that M declines",
         a.u32(("type", 4), 0), more={"r12conf": takes(rejected(3, ("conf", 4)))})
    head("v12-fields-that-cannot-be-read", "the word at 16 leads to no field descriptor", a.rel(("type", 16), "s.demo"))
    head("v12-singleton-without-its-function", "the third word leads to a string",
         *SINGLETON[:3], a.rel(("type", 36), "s.demo"))
    head("v12-singleton-whose-cache-is-constant", "the first word leads into __TEXT",
         SINGLETON[0], a.rel(("type", 28), "s.demo"), *SINGLETON[2:])
    head("v12-type-with-a-table-in-its-head", "an entry of the list leads behind its start",
         a.rel("rec.more", ("type", 24)))

    # ------------------------------------------------------------------ the length of a record that is not proven

    def in_front(entry, size, words, over=4):
        """The list entry leads to a record of `size` bytes, whose last `over` bytes the type descriptor begins with."""
        start = over - size
        edits = [a.rel(entry, ("type", start))]
        for offset, value in words.items():
            assert offset < size - over
            write = a.u32 if isinstance(value, int) else a.rel
            edits.append(write(("type", start + offset), value))
        return edits

    UNLISTED = {"r12conf": takes(rejected(3, ("conf", 4)))}  # the entry of the list leads to the other conformance

    def behind_conformance(name, why, size, flags, words={}, met=True, over=4):
        parts = {0: "P", 4: "other", 8: "cache", 12: flags, **words}  # the word at 8 leads to no witness table
        head(f"v12-length-of-a-conformance-{name}", why, *in_front("rec.conf", size, parts, over), met=met,
             more=UNLISTED)

    behind_conformance("with-a-generic-table", "28 bytes that are not proven, and the type at 16", 28, 0x20000, over=12)
    behind_conformance("with-every-part", "4, 24, 8, 4 + 8 and 12 bytes and the global actor", 84, 0x010B0240, {52: 1})
    behind_conformance("with-an-unknown-flag", "what the known flags state counts", 28, 0x120000, over=12)
    behind_conformance("that-ends-there", "no byte belongs to both", 28, 0x20000, met=False, over=0)

    def behind_type(name, why, size, flags, words={}, met=True, over=4, entry="rec.more"):
        head(f"v12-length-of-a-{name}", why,
             *in_front(entry, size, {0: flags, 4: "module", 8: "s.other", **words}, over), met=met)

    CLASS, STRUCT, GENERIC = 0x50, 0x51, 0x80
    behind_type("class-with-methods", "the table behind the head: two words and 8 bytes for each", 68, CLASS | 1 << 31,
                {48: 2})
    behind_type("class-with-countless-methods", "the count reaches far behind the image", 56, CLASS | 1 << 31,
                {48: 0xFFFFFFFF})
    behind_type("class-with-overrides", "a count and 12 bytes for each", 72, CLASS | 1 << 30, {44: 2})
    behind_type("class-with-a-stub", "the superclass, a table and the Objective-C stub", 56, CLASS | 3 << 29,
                {28: 1, 48: 0})
    behind_type("class-with-default-overrides", "a count and 12 bytes for each", 60, CLASS | 1 << 22, {44: 1})
    behind_type("class-with-prespecialized-metadata", "a count, two words for each and a token", 76,
                CLASS | GENERIC | 1 << 19, {60: 1})
    behind_type("struct-with-foreign-metadata", "one word", 32, STRUCT | 1 << 17)
    behind_type("struct-with-a-singleton", "three words", 40, STRUCT | 1 << 16)
    behind_type("struct-with-a-singleton-pointer", "one word", 32, STRUCT | 1 << 19)
    behind_type("struct-with-an-inverted-protocol", "one half word", 30, STRUCT | 0x20, over=2)
    behind_type("struct-with-requirements", "one parameter and two requirements", 72, STRUCT | GENERIC,
                {36: 2 << 16 | 1, 44: 0x80})
    behind_type("struct-with-every-generic-part", "packs, conditions and values", 88, STRUCT | GENERIC,
                {40: 7 << 16, 44: 1, 56: 1 << 16 | 1, 72: 3})
    behind_type("struct-with-an-unknown-flag", "what the known flags state counts", 40, STRUCT | 1 << 16 | 1 << 24)
    behind_type("struct-that-ends-there", "no byte belongs to both", 40, STRUCT | 1 << 16, met=False, over=0)
    behind_type("declined-type", "M declines the entry: the type has no module", 40, STRUCT | 1 << 16, {4: 0})
    behind_type("type-of-another-version", "only the fixed part is known", 28, STRUCT | 1 << 8 | 1 << 16)
    behind_type("type-of-another-version-that-ends-there", "the rest is not known", 28, STRUCT | 1 << 8 | 1 << 16,
                met=False, over=0)
    behind_type("declined-protocol", "M declines the entry: the protocol has no module", 52, 0x10043,
                {4: 0, 12: 1, 16: 2}, entry="rec.P")

    # ------------------------------------------------------------------ negative: its own address stays

    case("v12-accessor-that-leads-to-the-function", RULE, "the word leads to r12type by its own address",
         {"r12type": takes(rejected(1))}, [a.rel(("type", 12), "r12type")], image=IMAGE)

    # ------------------------------------------------------------------ positive

    case("v12-words-of-proven-records", RULE, "no word meets the three functions", image=IMAGE)
    conformance("v12-conformance-with-its-table", "the slot leads back to the descriptor",
                a.rel(("conf", 8), "table"), met=False)
    conformance("v12-conformance-with-an-indirect-protocol", "the slot holds the protocol", *INDIRECT, met=False)
    conformance("v12-witnesses-of-an-indirect-protocol", "whose requirements they are is not read", INDIRECT[0])
    conformance("v12-method-without-a-witness", "the default of the protocol", a.u32(witness("method"), 0), met=False)
    head("v12-type-with-a-singleton", "the three words behind the head are proven too", *SINGLETON, met=False)

    # ------------------------------------------------------------------ refusal

    def probe(name, why, words, edits=(), more=None):
        case(name, "5.4 refusal", why, {"r12probe": words, **(more or {})}, list(edits), image=IMAGE)

    def refused(reason, by, at=None, **keys):
        return {"state": "unknown", "reason": reason, **keys, "refusal": {"by": by, **({} if at is None else {"at": at})}}

    probe("v12-target-of-nothing-known", "nothing is known of x9",
          [site(blr(9), "blr", refused("untracked", "targetUnknown")), RET])
    probe("v12-loaded-target-without-its-context", "x20 holds what the caller left there",
          [bl("r12target"), At("t", ldr(8, 0)), site(blr(8), "blr", refused("untracked", "noSibling", "t")), RET])
    subi, ldp, str_, SP = G["subi"], G["ldp"], G["str_"], G["SP"]
    probe("v12-target-and-context-side-by-side-in-the-frame", "words of the frame are no siblings, whatever x20 holds",
          [subi(SP, SP, 32), At("t", ldp(9, 20, SP)),
           site(blr(9), "blr", refused("untracked", "noSibling", "t")), addi(SP, SP, 32), RET])
    probe("v12-target-on-the-stack-without-its-context", "a stack argument names no load",
          [ldr(9, SP, 0), site(blr(9), "blr", refused("noTable", "noSibling")), RET])
    probe("v12-context-that-is-stored", "x0 and x1 are siblings, but x20 has another user",
          [At("x", mov(20, 1)), site(blr(0), "blr", refused("noTable", "contextNotSet", "x")), str_(20, 2, 0), RET])
    probe("v12-argument-that-nobody-calls", "nothing branches to the function",
          [site(blr(1), "blr", rejected(5)), RET])

    def of_conf(name, why, row, edits=(), more=None):
        case(name, "5.4 refusal", why, {"r12conf": takes(row), **(more or {})}, list(edits), image=IMAGE)

    of_conf("v12-pointer-slot-that-leads-to-the-function", "condition 1 names the slot", rejected(1, "spare"),
            [a.rebase("spare", "r12conf")])
    of_conf("v12-exported-function", "condition 2 has no place", rejected(2),
            a.trie(trie([("_f", export(a.offset("r12conf")))])))
    of_conf("v12-address-that-code-gives", "condition 1 without a slot: the page and the sum are two words", rejected(1),
            more={"r12probe": [adrp(9, "r12conf"), lambda here, at: addi(9, 9, at["r12conf"] & 0xFFF), RET]})
    of_conf("v12-adr-of-the-function", "condition 1 names the word", rejected(1, "r12probe"),
            more={"r12probe": [G["adr"](9, "r12conf"), RET]})

    # ------------------------------------------------------------------ what a signed witness call has to be

    ldur, movk48, autda, blraa = (G[n] for n in ("ldur", "movk48", "autda", "blraa"))
    autia = lambda d, n: G["signing"](4, d, n)
    SIGNED, HELPED = "synthetic-calls-arm64e", "synthetic-restored-arm64e"
    TABLE_AUTH, DESTROY = 0x2E3F, 0x04F8
    LOADS = [("v", "valueWitnessTable", -8), ("s", "slot", 8)]

    def signed(found, form_key=DESTROY, loads=LOADS):
        """The table is authenticated as the ABI says; `found` is the convention, or why there is none."""
        more = {"convention": found} if isinstance(found, dict) else {"conventionReason": found}
        return {"state": "proven", "table": "valueWitness", "basis": "pointerAuth", "offset": 8, "targets": [],
                "loads": loads, "closed": False, "openReason": "baseUnknown", "baseReason": "notStated",
                **({} if form_key is None else {"discriminator": form_key}), **more}

    DESTROYS = {"role": "destroy", "origin": "signedTable", "register": 1, "kept": [],
                "metadataFrom": {"root": "argument", "register": 1, "loads": []}}

    def table_of(m):
        """The authenticated word in front of x`m`, in x16, and the destroy witness of that table, in x9."""
        return [At("v", ldur(16, m, -8)), subi(17, m, 8), movk48(17, TABLE_AUTH), autda(16, 17), At("s", ldr(9, 16, 8))]

    def signed_call(name, rule, why, *words, image=SIGNED):
        case(name, rule, why, {"probe": [*words, RET]}, image=image)

    IS_TYPE, IS_SLOT, NOT_TYPE = "5.3 signedTable", "5.3 (a) slot", "typeNotProven"
    call = [addi(17, 16, 8), movk48(17, DESTROY)]
    signed_call("v12-witness-table-in-the-place-of-a-type", IS_TYPE, "swift_getWitnessTable gives a table and no type",
                bl("stub.witness"), *table_of(0), mov(1, 0), *call, site(blraa(9, 17), "blraa", signed(NOT_TYPE)))
    signed_call("v12-witness-tables-of-two-calls", IS_TYPE, "the table is from one call, what is passed from the other",
                bl("stub.witness"), mov(19, 0), bl("stub.witness"), *table_of(19), mov(1, 0), *call,
                site(blraa(9, 17), "blraa", signed(NOT_TYPE)))
    signed_call("v12-modifier-built-on-the-function", IS_SLOT, "the modifier is not the address of the slot",
                *table_of(1), addi(17, 9, 8), movk48(17, DESTROY), site(blraa(9, 17), "blraa", signed("slotNotAFunction")))
    signed_call("v12-modifier-of-another-witness", IS_SLOT, "the address of the slot with another discriminator",
                *table_of(1), addi(17, 16, 8), movk48(17, 0xE3BA),
                site(blraa(9, 17), "blraa", signed("slotNotAFunction", 0xE3BA)))
    signed_call("v12-modifier-of-the-slot", IS_SLOT, "the address of the slot with the discriminator of destroy",
                *table_of(1), *call, site(blraa(9, 17), "blraa", signed(DESTROYS)))
    signed_call("v12-authenticated-before-the-call-on-the-function", IS_SLOT, "AUTIA with a modifier on the function",
                *table_of(1), addi(17, 9, 8), movk48(17, DESTROY), autia(9, 17),
                site(blr(9), "blr", signed("slotNotAFunction", None)))
    signed_call("v12-authenticated-before-the-call", IS_SLOT, "AUTIA with the modifier of the slot, and then BLR",
                *table_of(1), *call, autia(9, 17), site(blr(9), "blr", signed(DESTROYS, None)))

    # A load that the flow takes from a walked callee is never once.
    def out_of(name, why, base, found, below):
        case(name, IS_TYPE, why,
             {"v8helper": Full([ldr(20, base), *[NOP] * 14, RET]),
              "v8probe": [bl("v8helper"), At("m", ldr(19, 20, 24)), *table_of(19), mov(1, 19), *call,
                          site(blraa(9, 17), "blraa", signed(found, loads=[*below, ("m", "load", 24), *LOADS])), RET]},
             image=HELPED)

    out_of("v12-type-loaded-out-of-a-word-of-a-walked-callee", "the load at 24 is once, the word below it is not", 9,
           NOT_TYPE, [])
    out_of("v12-type-loaded-out-of-a-load-of-a-walked-callee", "the load at 24 is once and below it is no word", 0,
           {**DESTROYS, "metadataFrom": {"root": "argument", "register": 0, "loads": [0, 24]}}, [("v8helper", "load", 0)])

    # ------------------------------------------------------------------ stack blocks, rounded sizes and constants

    sized = [ldur(9, 1, -8), ldr(9, 9, 64), addi(9, 9, 15), 0x927CED29]  # the size of the type in x1, rounded up
    PLAIN_LOADS = [("v", "load", -8), ("s", "slot", 8)]
    lost = {"state": "unknown", "reason": "untypedTable", "conventionReason": NOT_TYPE, "loads": PLAIN_LOADS}
    # x1 holds the type that the table is from, which is the form of a value witness call and no proof.
    formed = {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
              "conventionReason": NOT_TYPE, "loads": PLAIN_LOADS}
    destroyed = [At("v", ldur(8, 1, -8)), At("s", ldr(8, 8, 8)), site(blr(8), "blr", formed)]
    def flow(name, rule, why, words):
        case(name, rule, why, {"probe": words})

    flow("v12-block-below-a-loaded-stack-pointer", "3 stack blocks", "SP holds a loaded value and no address of the frame",
         [ldr(10, 0), addi(SP, 10, 0), *sized, 0xCB09014A, addi(SP, 10, 0), *destroyed, RET])
    flow("v12-target-loaded-out-of-a-rounded-size", "3 loaded words", "a size is no address of a table: what is loaded is a word",
         [*sized, At("t", ldr(8, 9, 160)), site(blr(8), "blr", refused("untracked", "noSibling", "t")), RET])
    flow("v12-rounded-size-as-the-target", "3 loaded words", "a size is no function, and the loads that gave it are not named",
         [*sized, site(blr(9), "blr", refused("untracked", "targetUnknown")), RET])
    flow("v12-constant-kept-in-the-frame", "3 loaded words", "a constant is no term: what is loaded back is a word",
         [subi(SP, SP, 32), movz(10, 4), str_(10, SP, 8), ldr(8, SP, 8), At("v", ldur(8, 8, -8)), At("s", ldr(8, 8, 8)),
          site(blr(8), "blr", lost), addi(SP, SP, 32), RET])

    # ------------------------------------------------------------------ an authenticated base in a select, and the async lists

    LISTS = "synthetic-contexts"
    case("v12-select-of-a-load-through-an-authenticated-base", "3 selects", "the arm is built on a term with a mark",
         {"probe": [ldr(16, 0), autda(16, 1), ldr(8, 16, 8), ldr(9, 2), 0xF100001F, 0x9A890108,  # cmp x0, #0; csel x8, x8, x9, eq
                    site(blr(8), "blr", refused("untracked", "targetUnknown")), RET]}, image=LISTS)
    entry_list = [[G["IMAGES"][LISTS].section_header("__TEXT", "__swift_as_cont"), b"__swift_as_entry".hex()]]
    for name, function, why, edits in (
            ("entry", "listed", "an element of asyncEntries", entry_list),
            ("continuation", "listed", "an element of asyncContinuations", []),
            ("return", "returns", "an element of asyncReturns", [])):
        case(f"v12-function-listed-as-an-async-{name}", "5.2 condition 1", why,
             {function: [site(blr(1), "blr", rejected(1)), RET],
              "probe": [G["adr"](1, "other"), bl(function), RET]}, edits, image=LISTS)
