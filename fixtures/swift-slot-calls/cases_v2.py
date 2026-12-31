"""Hand-made cases of version 2 of the slot calls: table jumps, tail calls, value witnesses and generic arguments.

cases.py loads this file and passes its own names to `build`, which adds two images and their cases. The rows
are worked out from the contract."""
import struct


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    B, At, site, unknown, proven = G["B"], G["At"], G["site"], G["unknown"], G["proven"]
    imported, constant, other_entry, case = G["imported"], G["constant"], G["other_entry"], G["case"]
    ldr, ldur, ldrsw, ldr_post, ldp, ldr_register = (G[n] for n in (
        "ldr", "ldur", "ldrsw", "ldr_post", "ldp", "ldr_register"))
    add, mov, blr, br, braaz, pacdza, autdza, xpacd = (G[n] for n in (
        "add", "mov", "blr", "br", "braaz", "pacdza", "autdza", "xpacd"))
    adr, adrp, lo, ldr_lo, bl, b, cbz = (G[n] for n in ("adr", "adrp", "lo", "ldr_lo", "bl", "b", "cbz"))
    RET, NOP, SP, XZR, RETAIN = G["RET"], G["NOP"], G["SP"], G["XZR"], G["RETAIN"]
    encoded, uleb, trie, export = G["encoded"], G["uleb"], G["trie"], G["export"]

    ROLE_OFFSETS = [0, 8, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x58, 0x60, 0x68]
    REGISTERS = [2, 1, 2, 2, 2, 2, 2, 3, 1, 1, 2]
    VALUE = [f"w{i}" for i in range(11)]
    ACCESSORS = [f"acc.{n}" for n in "GEKVPOXZ"]
    # One word more than the longest body: `padded` fills the rest with RET.
    SIZES = {"probe": 72, "other": 16, "gen.d": 16, "two.d": 5, "none.d": 5, "plain": 2,
             **{n: 5 for n in VALUE}, **{n: 2 for n in ACCESSORS}}
    G["SIZES"].update(SIZES)

    # -------------------------------------------------------------- the rows that the base images state

    def value_row(base, targets, why=None, exact=None):
        return proven("valueWitness", "ownMetadata", 8, targets, [("v", "valueWitnessTable", -8), ("s", "slot", 8)],
                      base=base, exact=exact, why=why)

    def witness_body(register, row):
        return [At("v", ldur(8, register, -8)), At("s", ldr(9, 8, 8)), site(blr(9), "blr", row), RET]

    def argument_value(label, offset):
        return proven("valueWitness", "genericArgument", 8, [],
                      [(label, "load", offset), ("v" + label, "valueWitnessTable", -8), ("s" + label, "slot", 8)],
                      why="baseUnknown")

    def argument_witness(label, offset):
        return proven("protocolWitness", "genericArgument", 8, [], [(label, "load", offset), ("s" + label, "slot", 8)],
                      why="candidateUnknown")

    def not_typed(label, offset):
        return unknown("untypedTable", [(label, "load", offset), ("v" + label, "load", -8), ("s" + label, "slot", 8)])

    def as_value(label, register, offset, row):
        """The value witness at 8 of the table in front of the word at `offset` of the metadata."""
        word = ldr(8, register, offset) if offset % 8 == 0 else ldur(8, register, offset)
        return [At(label, word), At("v" + label, ldur(9, 8, -8)), At("s" + label, ldr(10, 9, 8)),
                site(blr(10), "blr", row)]

    def as_witness(label, register, offset, row):
        return [At(label, ldr(8, register, offset)), At("s" + label, ldr(9, 8, 8)), site(blr(9), "blr", row)]

    GEN = [mov(19, 1), *as_value("a", 19, 16, argument_value("a", 16)),
           *as_witness("w", 19, 32, argument_witness("w", 32)),
           At("v", ldur(8, 19, -8)), At("s", ldr(9, 8, 8)),
           site(blr(9), "blr", value_row("G", ["gen.d"], why="runtimeTable", exact=True)), RET]

    VALUE_BODIES = {name: witness_body(REGISTERS[i], value_row("One", ["w1"], exact=True))
                    for i, name in enumerate(VALUE)}
    VALUE_BODIES["two.d"] = witness_body(1, value_row(None, [], why="baseUnknown"))
    # The table of the static metadata of the generic struct N: N is its one type, but no key of N names it.
    VALUE_BODIES["none.d"] = witness_body(1, value_row("N", [], why="candidateUnknown", exact=True))
    VALUE_BODIES["gen.d"] = GEN

    LOAD_AND_JUMP = [adrp(8, "plain.word"), ldr_lo(16, 8, "plain.word"),
                     site(br(16), "br", unknown("untracked", tailCall=True))]

    FLOW_ORDER = ["probe", "other"]
    VALUE_ORDER = [*VALUE, "two.d", "none.d", "gen.d", "plain", "probe", "other", *ACCESSORS]

    # -------------------------------------------------------------- the images

    def text_of(image, order, bodies, at):
        text = image.section("__TEXT", "__text", 4)
        for name in order:
            text.label(name)
            text.raw(encoded(name, bodies.get(name, [RET]), at.get(name, 0), at))

    def flow_layout(at):
        image = G["Image"]()
        text_of(image, FLOW_ORDER, {"probe": LOAD_AND_JUMP}, at)
        image.section("__TEXT", "__extra", 4).label("extra").u32(RET)
        image.section("__TEXT", "__constg_swiftt", 4).label("jt").u32(*[0] * 8)
        image.section("__DATA_CONST", "__got", 8).label("slot.retain").bind(RETAIN)
        data = image.section("__DATA", "__data", 8)
        data.label("plain.word").u64(0)
        data.label("spare").rebase("plain.word")
        return image

    def value_layout(at):
        image = G["Image"]()
        section = image.section
        const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
        typeref = section("__TEXT", "__swift5_typeref", 2)
        text_of(image, VALUE_ORDER, VALUE_BODIES, at)
        types, protos = section("__TEXT", "__swift5_types", 4), section("__TEXT", "__swift5_protos", 4)
        proto = section("__TEXT", "__swift5_proto", 4)
        meta = section("__DATA_CONST", "__const", 8)
        data = section("__DATA", "__data", 8)
        data.label("rodata").u64(0, 0)

        strings.label("name.demo").text("Demo")
        const.label("module").u32(0).rel(None).rel("name.demo")
        typeref.label("subject").mangled("x")

        def context(label, flags):
            strings.label(f"name.{label}").text(label)
            const.align(4).label(label).u32(flags).rel("module").rel(f"name.{label}")
            types.label(f"rec.{label}").rel(label)

        context("Two", 0x10043)
        types.data.clear()
        types.labels.clear()
        types.relatives.clear()
        const.u32(0, 2).rel(None)
        for index, flags in enumerate((0x11, 0x31)):
            const.label(f"Two.r{index}").u32(flags).rel(None)
        protos.label("rec.Two").rel("Two")

        def generic(params, requirements):
            keys = sum(1 for p in params if p & 0x80) + sum(1 for r in requirements if r[0] & 0x80)
            const.u16(len(params), len(requirements), keys, 0)
            for byte in params:
                const.u8(byte)
            const.align(4)
            for flags, addend in requirements:
                const.u32(flags).rel("subject")
                if addend is None:
                    const.rel(None)
                else:
                    const.rel("Two", addend)

        def value_type(label, flags, params=None, requirements=(), accessor=None, pattern="pattern.none"):
            context(label, flags | (0x80 if params else 0))
            const.rel(accessor).rel(None).u32(0, 0)
            if params:
                const.rel("rodata").rel(pattern)
                generic(params, requirements)

        KEY, CONFORMS = 0x80, 0x80
        value_type("One", 0x51)
        value_type("TwoA", 0x51)
        value_type("TwoB", 0x51)
        value_type("N", 0x51, [KEY])
        value_type("G", 0x51, [KEY, KEY], [(CONFORMS, 0)], "acc.G", "pattern.G")
        value_type("E", 0x52, [KEY], accessor="acc.E")
        value_type("V", 0x51, [KEY | 2], accessor="acc.V")
        value_type("P", 0x51, [KEY | 1], accessor="acc.P")
        # The first requirement is of an Objective-C protocol (bit 1), the second is one to Two.
        value_type("O", 0x51, [KEY], [(0, 2), (CONFORMS, 0)], "acc.O")
        # A requirement of the kind sameConformance, which M declines.
        value_type("X", 0x51, [KEY], [(3, 0)], "acc.X")
        # A conformance requirement whose protocol reference is null.
        value_type("Z", 0x51, [KEY], [(CONFORMS, None)], "acc.Z")
        context("K", 0x50 | 0x80 | 0x80000000)
        const.rel("acc.K").rel(None).rel(None).u32(3, 12, 1, 0, 0)
        const.u32(0, 0)
        const.u16(1, 0, 1, 0).u8(0x80).align(4)
        const.u32(11, 1).label("K.m0").u32(0x10).rel("plain")
        const.align(4).label("pattern.G").u32(0, 0, 0).rel("vwt.g")
        const.label("pattern.none").u32(0, 0, 0, 0)

        const.label("full").rel("Two").rel("One").rel("table.full").u32(0)
        proto.label("rec.full").rel("full")
        meta.label("table.full").rebase("full").rebase("plain").rebase("plain")

        for label, table in (("One", "vwt.one"), ("TwoA", "vwt.two"), ("TwoB", "vwt.two"), ("N", "vwt.none")):
            meta.label(f"{label}.vwt").rebase(table)
            meta.label(f"{label}.a").u64(0x200).rebase(label)

        def table(label, functions, flags=7, more=()):
            meta.label(label)
            for function in functions:
                meta.rebase(function)
            meta.u64(8, 8).u32(flags, 0)
            for function in more:
                meta.rebase(function)

        table("vwt.one", VALUE[:8], 0x200007, VALUE[8:])
        table("vwt.two", ["plain", "two.d", *["plain"] * 6])
        table("vwt.none", ["plain", "none.d", *["plain"] * 6])
        table("vwt.g", ["plain", "gen.d", *["plain"] * 6])
        return image

    class Version2(G["Assembled"]):
        outside = 0

        def __init__(self, layout, order, bodies):
            self.order, self.bodies = order, bodies
            first = layout({}).build()
            built = layout(first.addresses).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G["PURE"])
            starts, previous = bytearray(), B.BASE
            for name in order:
                starts += uleb(self.at[name] - previous)
                previous = self.at[name]
            starts += b"\0"
            starts += bytes(-len(starts) % 8)
            entry = struct.pack("<IHH", 0, 0, 1)
            self.trie_at = len(data) + len(starts) + len(entry)
            for number, blob in ((0x26, bytes(starts)), (0x29, entry), (0x80000033, b"")):
                if number == 0x29:
                    self.data_entry = len(data)
                struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
                data += blob
            data += bytes(G["TRIE_ROOM"])
            linkedit = self.segment("__LINKEDIT")
            struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    FLOW, VALUES = "synthetic-flow", "synthetic-values"
    f = Version2(flow_layout, FLOW_ORDER, {"probe": LOAD_AND_JUMP})
    v = Version2(value_layout, VALUE_ORDER, VALUE_BODIES)
    struct.pack_into("<I", f.data, f.section_header("__TEXT", "__extra") + 64, G["PURE"])
    G["IMAGES"].update({FLOW: f, VALUES: v})

    def flow(name, rule, why, probe=None, rows=None, other=None, edits=()):
        bodies = {}
        if probe is not None:
            bodies["probe"] = probe
        if other is not None:
            bodies["other"] = other
        case(name, rule, why, bodies, edits, rows, image=FLOW)

    def values(name, rule, why, bodies=None, edits=(), rows=None):
        case(name, rule, why, bodies, edits, rows, image=VALUES)

    # -------------------------------------------------------------- §3, table jumps

    flow("tail-call-of-a-pointer-jump", "3 tail calls, 8", "the image as it is: a load of an address, then BR")
    ANCHOR, FIRST = 9, 9

    def dispatch(cases, before=NOP, table="jt", last=1):
        """A clamped switch of `last` + 1 cases; the anchor is the word behind the BR, at index 9."""
        return [before, 0xF100001F | last << 10, 0x9A800000 | XZR << 16 | 9 << 12,  # cmp x0; csel x0,x0,xzr,ls
                adr(9, "anchor"), adrp(8, table), lo(8, 8, table),
                0xB8A07800 | 0 << 16 | 8 << 5 | 10,  # ldrsw x10, [x8, x0, lsl #2]
                add(10, 9, 10), cases[0], *cases[1:]]

    def jumping(targets, table="jt"):
        return site(br(10), "br", {"state": "jumpTable", "jumpTable": table, "targets": targets})

    def over(row):
        """The same jump as clang and swiftc write it: the ADD writes over the anchor."""
        return site(br(9), "br", row.row)

    def onto(words):
        return [add(9, 9, 10) if word == add(10, 9, 10) else word for word in words]

    def switch(before, rest, row, table="jt", last=1):
        words = dispatch([NOP], before, table, last)[:-1]
        return [*words, row, At("anchor", NOP), *rest]

    def entries(probe, targets):
        """The 32-bit offsets from the anchor, as words of the table in the data place."""
        labels = {}
        for index, item in enumerate(probe):
            if isinstance(item, G["At"]):
                labels[item.name] = index
        labels["probe"] = 0
        return f.write("jt", b"".join(struct.pack("<i", 4 * (labels[t] - labels["anchor"]) if t in labels else t)
                                      for t in targets))

    kept = unknown("untypedTable", [("l", "slot", 0)], errorCleared=True)
    probe = [At("l", ldr(19, 1)), 0xF100041F, 0x9A800000 | XZR << 16 | 9 << 12, adr(9, "anchor"), adrp(8, "jt"),
             lo(8, 8, "jt"), 0xB8A07800 | 8 << 5 | 10, add(9, 9, 10), mov(21, XZR), over(jumping(["anchor", "c1"])),
             At("anchor", site(blr(19), "blr", kept)), RET, At("c1", site(blr(19), "blr", kept)), RET]
    rows = {("probe", 9): {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]},
            ("probe", 10): kept, ("probe", 12): kept}
    flow("table-jump-passes-the-state", "3 table jumps, 8", "each case has the term of x19; the row of the BR has no "
         "error keys though x21 is zero", probe, rows, edits=[entries(probe, ["anchor", "c1"])])
    # The same with an ADD that leaves the anchor in x9: the static data flow (§4.4 there) reads no table in it.
    stays = [add(10, 9, 10) if word == add(9, 9, 10) else word for word in probe]
    stays[9:13] = [site(br(10), "br", other_entry()), At("anchor", site(blr(19), "blr", other_entry())), RET,
                   At("c1", site(blr(19), "blr", other_entry()))]
    flow("table-jump-that-keeps-its-anchor", "3 table jumps", "the anchor is still in x9 behind the BR: the table is "
         "not read", stays, {("probe", 9): other_entry(), ("probe", 10): other_entry(), ("probe", 12): other_entry()},
         edits=[entries(stays, ["anchor", "c1"])])

    lost = unknown("untracked")
    probe = onto(switch(NOP, [At("a", ldr(19, 1)), b("join"), At("c1", ldr(19, 2)),
                              At("join", site(blr(19), "blr", lost)), RET], over(jumping(["anchor", "c1"]))))
    flow("cases-that-disagree", "3 meet", "two cases give x19 different terms", probe,
         {("probe", 8): {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]},
          ("probe", 13): lost}, edits=[entries(probe, ["anchor", "c1"])])

    probe = [site(blr(1), "blr", lost), 0xF100041F, 0x9A800000 | XZR << 16 | 9 << 12, adr(9, "anchor"),
             adrp(8, "jt"), lo(8, 8, "jt"), 0xB8A07800 | 8 << 5 | 10, add(9, 9, 10), over(jumping(["probe", "anchor"])),
             At("anchor", RET)]
    flow("case-that-is-the-start", "3 table jumps", "the start block meets the entry with the state at the BR", probe,
         {("probe", 0): lost, ("probe", 8): {"state": "jumpTable", "jumpTable": "jt", "targets": ["probe", "anchor"]}},
         edits=[entries(probe, ["probe", "anchor"])])

    probe = switch(NOP, [site(blr(1), "blr", other_entry()), RET], site(br(10), "br", other_entry()))
    flow("table-that-is-not-proven", "3 other entries", "an entry leads out of the function: no table jump, no tail call",
         probe, {("probe", 8): other_entry(), ("probe", 10): other_entry()}, edits=[entries(probe, ["anchor", 0x1000])])

    probe = switch(NOP, [site(br(17), "br", other_entry()), At("c1", site(blr(1), "blr", other_entry())), RET],
                   site(br(10), "br", other_entry()))
    flow("second-jump-that-nothing-proves", "3 other entries first", "the proven table jump is otherEntry, too", probe,
         {("probe", 8): other_entry(), ("probe", 10): other_entry(), ("probe", 11): other_entry()},
         edits=[entries(probe, ["anchor", "c1"])])

    tail = unknown("untypedTable", [("l", "slot", 0)], tailCall=True)
    probe = onto(switch(NOP, [At("l", ldr(16, 1)), site(br(16), "br", tail), At("c1", RET)],
                        over(jumping(["anchor", "c1"]))))
    flow("anchor-does-not-count", "3 closed inside", "the ADR of the anchor does not open the function", probe,
         {("probe", 8): {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]}, ("probe", 11): tail},
         edits=[entries(probe, ["anchor", "c1"])])

    # The table in the code, behind the BR: ADRP and ADD name an address in the function. The entries are
    # 0 and 8: the cases are the words at the anchor, index 11, and two words behind it.
    after = unknown("untypedTable", [("anchor", "slot", 0)], tailCall=True)
    probe = [NOP, 0xF100041F, 0x9A800000 | XZR << 16 | 9 << 12, adr(9, "anchor"), adrp(8, "table"),
             lo(8, 8, "table"), 0xB8A07800 | 8 << 5 | 8, add(9, 9, 8), over(jumping(["anchor", "c1"], "table")),
             At("table", 0), 8, At("anchor", ldr(16, 1)), site(br(16), "br", after), At("c1", RET)]
    flow("table-in-the-code-does-not-count", "3 closed inside", "neither the anchor nor the table opens the function",
         probe, {("probe", 8): {"state": "jumpTable", "jumpTable": "table", "targets": ["anchor", "c1"]},
                 ("probe", 12): after})

    # A word that only forms an anchor states nothing; every other statement of the same address does.
    switched = {("probe", 8): {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]}}
    shut = unknown("otherEntry")

    def anchored(name, why, *words, edits=(), lost=True):
        probe = onto(switch(NOP, [At("l", ldr(16, 1)), *words, site(br(16), "br", shut if lost else tail),
                                  At("c1", RET)],
                            over(site(br(10), "br", shut) if lost else jumping(["anchor", "c1"]))))
        rows = {("probe", 8): shut, ("probe", len(words) + 11): shut} if lost else \
            {**switched, ("probe", len(words) + 11): tail}
        flow(name, "3 closed inside", why, probe, rows, edits=[entries(probe, ["anchor", "c1"]), *edits])

    anchored("v9-anchor-in-a-pointer-slot", "a slot states the anchor: a computed goto can go there",
             edits=[f.rebase("spare", ("probe", 36))])
    anchored("v9-anchor-from-a-second-adr", "another ADR states the anchor", adr(3, "anchor"))
    anchored("v9-anchor-from-adrp-and-add", "an ADRP and ADD state the anchor", adrp(3, "anchor"), lo(3, 3, "anchor"))
    anchored("v9-anchor-stated-by-its-own-word", "only the word of the jump names it", lost=False)

    def between(name, why, word):
        """`word` stands between the ADR of the anchor and the ADD of the jump."""
        probe = onto(switch(NOP, [At("l", ldr(16, 1)), site(br(16), "br", shut), At("c1", RET)],
                            over(site(br(10), "br", shut))))
        probe.insert(4, word)
        flow(name, "3 closed inside", why, probe, {("probe", 9): shut, ("probe", 12): shut},
             edits=[entries(probe, ["anchor", "c1"])])

    between("v9-anchor-register-read-before-the-add", "the anchor goes to another register", mov(3, 9))
    between("v9-anchor-register-stored-by-stlr", "STLR reads the register that bits 0-4 name", 0xC89FFC29)
    probe = [adr(3, "probe"), At("l", ldr(16, 1)), site(br(16), "br", unknown("otherEntry")), RET]
    flow("v9-own-start-as-a-value", "3 closed inside", "offsets from the start lead inside", probe,
         {("probe", 2): unknown("otherEntry")})
    # x3 is the start of `probe`, x2 a number: BR X16 can lead to the BLR, behind the word that forms its x9.
    push, pop = 0xA9BF7BFD, 0xA8C17BFD  # stp x29, x30, [sp, #-16]!; ldp x29, x30, [sp], #16
    helper = Full([adr(3, "probe"), *[NOP] * 14, RET])
    probe = [push, bl("other"), add(4, 3, 2), G["str_"](4, 1), ldr(16, 1), pop, cbz(5, "L"),
             site(br(16), "br", shut), At("L", adr(9, "other")), site(blr(9), "blr", shut), RET]
    flow("v12-own-start-from-a-walked-callee", "3 closed inside", "the callee hands the start back", probe,
         {("probe", 7): shut, ("probe", 9): shut}, helper)

    def from_callee(name, why, given, middle, rule="3 jumps with a whole target", row=shut):
        """`other` gives x0 for the BR of `probe`; `middle` stands between the prologue and the epilogue."""
        last = shut if row is shut else G["constant"]("other")
        words = [push, *middle, pop, cbz(5, "L"), site(br(0), "br", row), At("L", adr(9, "other")),
                 site(blr(9), "blr", last), RET]
        at = {("probe", len(middle) + 3): row, ("probe", len(middle) + 5): last}
        flow(name, rule, why, words, at, Full([*given, *[NOP] * (15 - len(given)), RET]))

    lower, raise_, spilled = 0xD10043FF, 0x910043FF, [add(0, 20, 1), G["str_"](0, SP)]  # sub, add sp, sp, #16
    from_callee("v12-target-loaded-in-a-walked-callee", "the load is none of the function's own", [ldr(0, 20, 16)],
                [bl("other")])
    from_callee("v12-sum-spilled-for-a-walked-callee", "the callee loads the sum from the frame of its caller",
                [ldr(0, SP)], [lower, *spilled, bl("other"), raise_])
    from_callee("v12-walked-callee-loads-from-the-frame-of-its-caller", "what stands there is not known",
                [ldr(0, SP, 8)], [bl("other")])
    from_callee("v12-walked-callee-loads-through-a-passed-frame-address", "x0 is an address in the frame",
                [ldr(0, 0)], [G["addi"](0, SP, 8), bl("other")])
    from_callee("v12-walked-callee-sets-the-target-on-one-of-two-paths", "no call sets it: the callee loads the sum",
                [ldr(0, SP)], [lower, *spilled, cbz(2, "call"), ldr(0, 20, 16), G["b"]("on"),
                               At("call", bl("other")), At("on", raise_)])
    from_callee("v12-sum-of-a-walked-callee", "no call sets it: the callee adds", [add(0, 20, 1)], [bl("other")])

    # The return address of a call of `probe` is an address inside it. A branch in `other` keeps the flow out of it.
    inner = "3 closed inside"
    branch = [cbz(1, "other", 4)]
    kept = unknown("receiverNotProven", [("l", "slot", 16)], tailCall=True)
    from_callee("v12-return-address-from-a-walked-callee", "the callee stores x30 where a load can find it",
                [G["str_"](30, 1)], [bl("other"), ldr(0, 20, 16)], inner)
    from_callee("v12-return-address-through-x20", "the callee copies x30 to a register that a call keeps", [mov(20, 30)],
                [bl("other"), mov(0, 20)], inner)
    from_callee("v12-return-address-from-a-callee-not-walked", "the words of every callee count", [mov(0, 30), *branch],
                [bl("other")], inner)
    from_callee("v12-return-address-stored-and-loaded-by-a-callee", "the callee loads the frame word that holds x30",
                [0xF81F0FFE, *branch, 0xF84107E0], [bl("other")], inner)  # str x30, [sp, #-16]!; ldr x0, [sp], #16
    from_callee("v12-return-address-of-an-own-call", "x30 is read behind a call", [NOP],
                [bl("other"), G["str_"](30, 1), ldr(0, 20, 16)], inner)
    from_callee("v12-return-address-kept-by-a-callee", "a prologue and an epilogue hand x30 to nobody", [push, pop],
                [mov(9, 30), bl("other"), mov(30, 9), At("l", ldr(0, 20, 16))], inner, kept)
    from_callee("v12-return-address-tested-by-a-callee", "TBZ reads x30", [0x36000020 | 30], [bl("other"), ldr(0, 20, 16)],
                inner)  # tbz w30, #0 to the next word
    from_callee("v12-callee-with-a-condition", "B.cond reads no register", [0x54000020],
                [bl("other"), At("l", ldr(0, 20, 16))], inner, kept)
    from_callee("v12-return-address-from-behind-a-branch", "the callee leaves to a function that copies x30",
                [*branch, NOP, G["b"]("probe")], [bl("other"), mov(9, 30), mov(30, 9), ldr(0, 20, 16)], inner)

    # A constant target behind the start of a function, and a constant jump that leaves with x30 pointing behind a call.
    entry = "3 other entries"
    other = G["constant"]("other")
    flow("v12-blr-to-an-address-inside", entry, "the BLR comes back above itself with another state",
         [push, adr(8, "probe", 8), mov(0, 8), site(blr(8), "blr", shut), pop, RET],
         {("probe", 3): shut})
    inner_word = G["constant"](hex(f.at["other"] + 8))
    flow("v12-blr-to-an-address-inside-another-function", entry, "that function is entered in its middle",
         [push, adr(8, "other", 8), site(blr(8), "blr", inner_word), pop, RET],
         {("probe", 2): inner_word, ("other", 3): shut},
         Full([ldr(8, 0), ldr(8, 8, 8), NOP, site(blr(8), "blr", shut), *[NOP] * 11, RET]))
    flow("v12-bl-to-an-address-inside", entry, "a BL of the function itself enters it in its middle",
         [push, bl("probe", 12), ldr(8, 0), NOP, site(blr(8), "blr", shut), pop, RET], {("probe", 4): shut})
    leaving = {**other, "tailCall": True}
    for name, why, body, row in (
            ("behind-a-call", "x30 still points behind the BL", [bl("other"), adr(9, "other")], shut),
            ("behind-a-call-and-an-autibsp", "AUTIBSP leaves the address in x30",
             [bl("other"), 0xD50323FF, adr(9, "other")], shut),
            ("behind-a-call-with-the-frame-loaded", "x30 is the caller's again",
             [push, bl("other"), pop, adr(9, "other")], leaving),
            ("with-the-frame-standing", "SP does not hold what it held at the start", [push, adr(9, "other")], shut)):
        last = shut if row is shut else other
        flow(f"v12-constant-jump-{name}", "3 tail calls", why,
             [cbz(5, "L"), *body, site(br(9), "br", row), At("L", adr(9, "other")), site(blr(9), "blr", last), RET],
             {("probe", len(body) + 1): row, ("probe", len(body) + 3): last})

    # A pointer slot that resolves to the start of `probe`, which the words of `probe` load.
    own = [f.rebase("spare", "probe")]
    slot = lambda r: [adrp(r, "spare"), G["ldr_lo"](r, r, "spare")]
    flow("v12-own-start-from-a-pointer-slot", "3 closed inside", "a use of a slot gives the start",
         [cbz(5, "L"), *slot(9), site(br(9), "br", shut), At("L", adr(9, "other")), site(blr(9), "blr", shut), RET],
         {("probe", 3): shut, ("probe", 5): shut}, edits=own)
    flow("v12-own-start-from-a-pointer-slot-and-a-walked-callee", "3 closed inside", "the callee adds 8 to the start",
         [push, *slot(0), bl("other"), pop, cbz(5, "L"), site(br(0), "br", shut), At("L", adr(9, "other")),
          site(blr(9), "blr", shut), RET], {("probe", 6): shut, ("probe", 8): shut},
         Full([0xD2800101, add(0, 0, 1), *[NOP] * 13, RET]), edits=own)
    between("v9-anchor-register-stored-by-casp", "CASP x4, x5, x8, x9 stores x9, which no field names", 0x48247C08)

    # The form of arm64e: the anchor is the ADR itself, and the ADD leaves its register.
    probe = [NOP, 0xF100041F, 0x9A800000 | XZR << 16 | 9 << 12, adrp(8, "jt"), lo(8, 8, "jt"),
             0xB8A07800 | 8 << 5 | 10, At("anchor", adr(9, "anchor")), add(10, 9, 10), jumping(["l", "c1"]),
             At("l", ldr(16, 1)), site(br(16), "br", tail), At("c1", RET)]
    flow("v9-anchor-that-is-the-adr-itself", "3 closed inside", "no label of a source stands at the ADR", probe,
         {("probe", 8): {"state": "jumpTable", "jumpTable": "jt", "targets": ["l", "c1"]}, ("probe", 10): tail},
         edits=[entries(probe, ["l", "c1"])])
    probe = switch(NOP, [At("l", ldr(16, 1)), bl("other"), site(br(16), "br", shut), At("c1", RET)],
                   site(br(10), "br", shut))
    flow("v9-anchor-register-read-by-a-called-function", "3 closed inside", "an outlined function reads any register",
         probe, {("probe", 8): shut, ("probe", 12): shut}, [mov(0, 9), RET],
         edits=[entries(probe, ["anchor", "c1"])])
    # The anchor moved to x20 by a case: a call gets it there.
    probe = onto(switch(NOP, [At("l", ldr(16, 1)), mov(20, 9), site(blr(1), "blr", shut),
                              site(br(16), "br", shut), At("c1", RET)], over(site(br(10), "br", shut))))
    flow("v9-anchor-in-x20-at-a-call", "3 closed inside", "a call gets the anchor in the context register", probe,
         {("probe", 8): shut, ("probe", 12): shut, ("probe", 13): shut}, edits=[entries(probe, ["anchor", "c1"])])
    probe = switch(NOP, [At("l", ldr(16, 1)), site(br(16), "br", shut), At("c1", RET)],
                   site(br(10), "br", shut))
    flow("v9-anchor-register-that-the-add-leaves", "3 closed inside", "the anchor is still in its register", probe,
         {("probe", 8): shut, ("probe", 11): shut}, edits=[entries(probe, ["anchor", "c1"])])

    # -------------------------------------------------------------- §3, tail calls

    def part(number, *words):
        return [cbz(1, f"n{number}"), *words, At(f"n{number}", NOP)]

    LOADED = [adrp(8, "plain.word"), ldr_lo(16, 8, "plain.word")]
    jumped = unknown("untracked", tailCall=True)

    def loaded(label, offset, **keys):
        return unknown("untypedTable", [(label, "slot", offset)], tailCall=True, **keys)

    parts = [
        [adrp(8, "slot.retain"), ldr_lo(16, 8, "slot.retain"), site(br(16), "br", imported(RETAIN, tailCall=True))],
        [adr(16, "other"), site(br(16), "br", constant("other", tailCall=True))],
        [At("l", ldr(16, 0)), site(br(16), "br", loaded("l", 0))],
        [At("m", ldr(16, 0, 8)), ldrsw(9, 16), add(16, 16, 9), site(br(16), "br", loaded("m", 8, record="async"))],
        [adrp(8, "plain.word"), ldr_lo(9, 8, "plain.word"), mov(16, 9), site(br(16), "br", jumped)],
        [*LOADED, pacdza(16), site(br(16), "br", jumped)],
        [*LOADED, autdza(16), site(br(16), "br", jumped)],
        [*LOADED, xpacd(16), site(br(16), "br", jumped)],
        [adrp(8, "plain.word"), ldp(16, 17, 8), site(br(16), "br", jumped)],
        [ldr_register(16, 0, 2), site(br(16), "br", jumped)],
        [At("z", ldr(16, 0, 16)), site(braaz(16), "braaz", loaded("z", 16))],
    ]
    probe = [word for number, words in enumerate(parts) for word in part(number, *words)] + [RET]
    found = [(i, item.row) for i, (_, _, item) in enumerate(G["walk"](probe)) if item]
    flow("every-tail-call", "3 tail calls 4 8", "an import, an outside address, a load, code of a load, a pointer jump "
         "through a move, PAC, AUT and XPAC, a pair and a register offset", probe,
         {("probe", i): row for i, row in found})

    def none(name, why, *words):
        probe = [site(blr(1), "blr", other_entry()), *words]
        found = [i for i, (_, _, item) in enumerate(G["walk"](probe)) if item]
        flow(name, "3 tail calls", why, probe, {("probe", i): other_entry() for i in found})

    none("address-inside", "BR of an address of the function itself", adr(16, "in"), site(br(16), "br", other_entry()),
         At("in", RET))
    none("load-from-the-frame", "a base of sp ends the search", ldr(16, SP, 8), site(br(16), "br", other_entry()))
    none("load-from-x29", "a base of x29 ends the search", ldr(16, 29, 16), site(br(16), "br", other_entry()))
    none("written-back-base", "the register is the base that the form writes back", mov(16, 0), ldr_post(8, 16, 8),
         site(br(16), "br", other_entry()))
    none("load-in-an-earlier-block", "the start of the block ends the search", ldr_register(16, 0, 2), cbz(3, "next"),
         At("next", site(br(16), "br", other_entry())))

    # -------------------------------------------------------------- §3, closed inside

    opened = {("probe", 2): other_entry()}

    def inside(pc, at):
        return (at["probe"] + 4) & 0xFFF

    flow("pointer-slot-states-the-start", "3 closed inside", "the start does not count",
         edits=[f.rebase("spare", "probe")])
    flow("pointer-slot-states-an-address-inside", "3 closed inside", "a slot resolves to probe+4",
         rows=opened, edits=[f.rebase("spare", ("probe", 4))])
    flow("adr-states-an-address-inside", "3 closed inside", "ADR in another function",
         other=[adr(8, "probe", 4), RET], rows=opened)
    flow("adrp-and-add-state-an-address-inside", "3 closed inside", "ADD before ADRP, through other registers",
         other=[lambda pc, at: 0x91000000 | inside(pc, at) << 10 | 10 << 5 | 9, adrp(8, "probe"), RET], rows=opened)
    flow("use-names-an-address-inside", "3 closed inside", "a 32-bit load of probe+4 is a use",
         other=[adrp(8, "probe"), lambda pc, at: 0xB9400000 | inside(pc, at) // 4 << 10 | 8 << 5, RET], rows=opened)

    command = f.command(0x80000034)
    fixups = struct.unpack_from("<I", f.data, command + 8)[0]
    starts = fixups + struct.unpack_from("<I", f.data, fixups + 4)[0]
    records = [struct.unpack_from("<I", f.data, starts + 4 + 4 * i)[0]
               for i in range(struct.unpack_from("<I", f.data, starts)[0])]
    last = starts + [r for r in records if r][-1]  # that of __DATA
    flow("pointers-declined", "3 closed inside", "the header of the fixups has another version",
         rows={("probe", 2): unknown("pointersNotRead")},
         edits=[f.raw(fixups, struct.pack("<I", 1))])
    flow("chain-with-a-declined-format", "3 closed inside", "the chain of __DATA has format 9", rows=opened,
         edits=[f.raw(last + 6, struct.pack("<H", 9))])
    flow("chain-with-a-declined-start", "3 closed inside", "a page start with the high bit", rows=opened,
         edits=[f.raw(last + 22, struct.pack("<H", 0x8000))])

    # -------------------------------------------------------------- §5.1, value witnesses

    values("every-role-and-table", "5.1 6 8",
           "the image as it is: each role with its register; tables with one type, with two, and one that no key of its "
           "type names; own metadata of a generic struct and its arguments")

    plain = unknown("untypedTable", [("v", "load", -8), ("s", "slot", 8)])

    # Without the role the register still holds the metadata that the table is loaded from: `indicated`.
    indicated = {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                 "loads": [("v", "load", -8), ("s", "slot", 8)]}

    def lost_witness(name, why, edits=(), bodies=None, more=()):
        # `w2` takes its metadata in x2, which is not the register of the function at 8.
        rows = {"w1": indicated, **{function: plain for function in more}}
        values(name, "5.1", why, bodies, edits, rows)

    values("wrong-register", "5.1", "destroy takes its metadata in x1, not x2",
           {"w1": witness_body(2, plain)})
    lost_witness("function-in-two-roles", "destroy is initializeWithCopy, too; w2 is in no slot now",
                 [v.rebase(("vwt.one", 0x10), "w1")], more=("w2",))
    lost_witness("function-in-an-unproven-slot", "also in a requirement slot whose requirement is declined",
                 [v.rebase(("table.full", 8), "w1"), v.u32("Two.r0", 0x0F)])
    lost_witness("function-that-is-a-method", "a declaration of F", [v.rel(("K.m0", 4), "w1")])
    lost_witness("function-that-is-called", "condition 3 of a receiver", bodies={"other": [bl("w1"), RET]})
    lost_witness("function-whose-address-code-gives", "condition 3 of a receiver",
                 bodies={"other": [adr(8, "w1"), RET]})
    offset = v.offset("w1")
    lost_witness("function-with-two-export-names", "condition 4 of a receiver",
                 v.trie(trie([("_one", export(offset)), ("_two", export(offset))])))

    # -------------------------------------------------------------- §5.1, generic arguments

    def generic(name, accessor, why, *chains):
        probe = [bl(accessor), mov(19, 0), *[word for chain in chains for word in chain], RET]
        found = [(i, item.row) for i, (_, _, item) in enumerate(G["walk"](probe)) if item]
        values(name, "5.1 generic arguments", why, {"probe": probe}, rows={("probe", i): row for i, row in found})

    generic("arguments-of-a-struct", "acc.G", "A, B and the witness table of A: Two; index 3 and 4 are none, and so "
            "is offset 20",
            as_value("a", 19, 16, argument_value("a", 16)), as_value("b", 19, 24, argument_value("b", 24)),
            as_witness("w", 19, 32, argument_witness("w", 32)), as_value("c", 19, 40, not_typed("c", 40)),
            as_value("d", 19, 48, not_typed("d", 48)), as_value("e", 19, 20, not_typed("e", 20)))
    generic("witness-table-is-no-metadata", "acc.G", "the word of the requirement is no metadata, and a parameter is "
            "no witness table",
            as_value("a", 19, 32, not_typed("a", 32)),
            as_witness("w", 19, 16, unknown("untypedTable", [("w", "load", 16), ("sw", "slot", 8)])))
    generic("argument-of-an-enum", "acc.E", "an enum has arguments", as_value("a", 19, 16, argument_value("a", 16)))
    for letter, what in (("K", "a class"), ("V", "a value parameter"), ("P", "a pack parameter"),
                         ("X", "a requirement that is declined for another reason"),
                         ("Z", "a requirement whose protocol reference is null")):
        generic(f"no-argument-{letter}", f"acc.{letter}", f"{what}: no generic argument",
                as_value("a", 19, 16, not_typed("a", 16)))
    generic("requirement-of-an-objective-c-protocol", "acc.O", "it has no argument: the next one is at 24",
            as_value("a", 19, 16, argument_value("a", 16)), as_witness("w", 19, 24, argument_witness("w", 24)),
            as_value("c", 19, 32, not_typed("c", 32)))

    # -------------------------------------------------------------- after the review of version 2

    flow("adr-outside-every-function", "3 closed inside", "an ADR in a code section that no function holds",
         rows=opened, edits=[f.u32("extra", adr(8, "probe", 4)(f.at["extra"], f.at))])
    flow("chain-start-past-its-page", "3 closed inside", "the eight bytes at the start pass the page", rows=opened,
         edits=[f.raw(last + 22, struct.pack("<H", 0x3FFC))])
    header = f.segment("__DATA")
    flow("chain-start-past-the-file-backed-part", "3 closed inside", "the segment has 20 bytes in the file",
         rows=opened, edits=[f.raw(header + 48, struct.pack("<Q", 20)), f.raw(last + 22, struct.pack("<H", 16))])

    # -------------------------------------------------------------- fixup opcodes (M 4.2)

    class Opcodes(G["Image"]):
        """No chained fixups; a command for the opcodes."""

        def __init__(self):
            super().__init__(pointer_format=None)

        def _commands_size(self, used):
            return super()._commands_size(used) + 48

        def _header(self, used, extent, placed, commands_size, fixups_size):
            header = bytearray(super()._header(used, extent, placed, commands_size - 48, fixups_size))
            count, size = struct.unpack_from("<II", header, 16)
            struct.pack_into("<II", header, 16, count + 1, size + 48)
            return bytes(header + struct.pack("<II40x", 0x80000022, 48))

    member = proven("class", "receiver", 80, [], [("isa", "isa", 0), ("slot", "slot", 80)], base="C", exact=False,
                    why="candidateUnknown", self=True)
    CALL = [At("isa", ldr(8, 20)), At("slot", ldr(9, 8, 80)), site(blr(9), "blr", member), RET]
    OPCODE_ORDER = ["probe", "recv"]
    OPCODE_BODIES = {"probe": LOAD_AND_JUMP, "recv": CALL}
    G["SIZES"]["recv"] = max(G["SIZES"]["recv"], len(CALL))

    def opcode_layout(at):
        image = Opcodes()
        section = image.section
        const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
        text_of(image, OPCODE_ORDER, OPCODE_BODIES, at)
        types = section("__TEXT", "__swift5_types", 4)
        data = section("__DATA", "__data", 8)
        strings.label("name.demo").text("Demo")
        strings.label("name.C").text("C")
        const.label("module").u32(0).rel(None).rel("name.demo")
        const.align(4).label("C").u32(0x80000050).rel("module").rel("name.C")
        const.rel(None).rel(None).rel(None).u32(3, 11, 1, 0, 0)
        const.u32(10, 1).u32(0x10).rel("recv")
        types.rel("C")
        data.label("plain.word").u64(0)
        data.label("spare").u64(0)
        return image

    o = Version2(opcode_layout, OPCODE_ORDER, OPCODE_BODIES)
    # One rebase, of `spare`: type pointer, segment 1 (__DATA), one time, done.
    stream = bytes([0x11, 0x21]) + uleb(o.at["spare"] - o.at["plain.word"]) + bytes([0x51, 0x00])
    where = len(o.data)
    o.data += stream + bytes(-len(stream) % 8)
    struct.pack_into("<II", o.data, o.command(0x80000022) + 8, where, len(stream))
    linkedit = o.segment("__LINKEDIT")
    struct.pack_into("<Q", o.data, linkedit + 48, len(o.data) - struct.unpack_from("<Q", o.data, linkedit + 40)[0])
    spare = o.offset("spare")
    struct.pack_into("<Q", o.data, spare, o.at["plain.word"])
    OPCODE = "synthetic-opcode-calls"
    G["IMAGES"][OPCODE] = o

    def opcodes(name, why, rows=None, edits=()):
        case(name, "3 closed inside 5", why, edits=edits, rows=rows, image=OPCODE)

    lost = unknown("receiverNotProven", [("isa", "load", 0), ("slot", "slot", 80)])
    opcodes("opcodes-closed-inside-and-receiver", "the image as it is: the function is closed inside, recv has a "
            "receiver")

    def points(target):
        return [o.raw(spare, struct.pack("<Q", target))]

    opcodes("opcodes-slot-leads-into", "a slot of the opcodes states probe+4", {("probe", 2): other_entry()},
            points(o.at["probe"] + 4))
    opcodes("opcodes-data-pointer-to-the-method", "a data pointer resolves to recv", {"recv": lost},
            points(o.at["recv"]))
    opcodes("opcodes-declined", "a rebase opcode that is not in the table: D declines the pointers",
            {("probe", 2): unknown("pointersNotRead"),
             "recv": unknown("pointersNotRead", [("isa", "load", 0), ("slot", "slot", 80)])}, [o.raw(where, b"\xf0")])
