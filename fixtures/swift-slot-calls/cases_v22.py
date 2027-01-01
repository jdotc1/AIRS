"""Hand-made cases of version 22 of the slot calls: `contextKeepsTables` (§8.1), value tables that the async context of a
function keeps for its later parts.

cases.py loads this file and passes its own names to `build`. The images are `synthetic-parts` and
`synthetic-parts-arm64e`, of functions that the async lists name: `pe1` and `pe2` are entry parts, `pc1`, `pc2` and `pc3`
continuation parts, `pr1` is a return part and `pn1` is no part. Every function only returns until a case writes it.
The metadata of `Box` comes from its accessor, that of `Thing` from an accessor of another image. The word at offset 48 of
the value table of `Box` is `fn.x6`."""
import struct

IMAGE, SIGNED_IMAGE = "synthetic-parts", "synthetic-parts-arm64e"
ENTRIES, RETURNS, CONTINUATIONS = ("pe1", "pe2"), ("pr1",), ("pc1", "pc2", "pc3")
PARTS = (*ENTRIES, *CONTINUATIONS, *RETURNS, "pn1")
ORDER = [*PARTS, "acc.Box", *[f"fn.x{i}" for i in range(8)]]
STUBS = {"structMa": "_$s3Lib5ThingVMa", "objtype": "_swift_getObjectType", "retain": "_swift_retain"}
LISTS = (("__swift_as_entry", ENTRIES), ("__swift_as_ret", RETURNS), ("__swift_as_cont", CONTINUATIONS))


def build(G):
    B, SIZES, uleb = G["B"], G["SIZES"], G["uleb"]
    At, site, adr, bl, b, cbz, blr, ldr, ldur, str_, mov, add, addi, autda, unknown, other_entry = (
        G[n] for n in ("At", "site", "adr", "bl", "b", "cbz", "blr", "ldr", "ldur", "str_", "mov", "add", "addi",
                       "autda", "unknown", "other_entry"))
    RET, NOP, SP = G["RET"], G["NOP"], G["SP"]
    SIZES.update({name: 24 for name in PARTS})

    def layout(at, signed):
        image = G["Image"](subtype=2, pointer_format=12) if signed else G["Image"]()
        section = image.section
        const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        lists = [section("__TEXT", name, 4) for name, _ in LISTS]
        types = section("__TEXT", "__swift5_types", 4)
        got, meta = section("__DATA_CONST", "__got", 8), section("__DATA_CONST", "__const", 8)
        data = section("__DATA", "__data", 8)
        text.label("gap")  # code of no function
        text.raw(struct.pack("<2I", NOP, NOP))
        for name in ORDER:
            text.label(name)
            text.raw(G["encoded"](name, [RET], at.get(name, 0), at))
        for name, symbol in STUBS.items():
            stubs.label(f"stub.{name}")
            if at:
                here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
                stubs.u32(G["adrp"](16, "s")(here, {"s": slot}), ldr(16, 16, slot & 0xFFF), G["br"](16))
            else:
                stubs.u32(0, 0, 0)
            got.label(f"slot.{name}").bind(symbol)
        for place, (_, names) in zip(lists, LISTS):
            for name in names:
                place.label(f"list.{name}").rel(name)
        strings.label("name.demo").text("Demo")
        strings.label("name.Box").text("Box")
        const.label("module").u32(0).rel(None).rel("name.demo")
        const.align(4).label("Box").u32(0x51 | 0x80).rel("module").rel("name.Box")
        const.label("Box.accessor").rel("acc.Box").rel(None).u32(0, 0)
        const.rel("rodata").rel("pattern.Box").u16(1, 0, 1, 0).u8(0x80).align(4)
        types.label("rec.Box").rel("Box")
        const.align(4).label("pattern.Box").u32(0, 0, 0).rel("vwt.box")
        data.label("rodata").u64(0, 0)
        data.label("pointer").rebase("module")
        meta.label("vwt.box")
        for index in range(8):
            meta.rebase(f"fn.x{index}")
        meta.u64(8, 8).u32(7, 0)
        return image

    class Parts(G["Assembled"]):
        order, bodies, outside = ORDER, {}, 0

        def __init__(self, signed):
            first = layout({}, signed).build()
            built = layout(first.addresses, signed).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G["PURE"])
            header = self.section_header("__TEXT", "__stubs")
            struct.pack_into("<I", data, header + 64, 8)
            struct.pack_into("<I", data, header + 72, 12)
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

    for name, signed in ((IMAGE, False), (SIGNED_IMAGE, True)):
        G["IMAGES"][name] = Parts(signed)

    # ------------------------------------------------------------------ words

    def box(k=32):
        """The value table of `Box` is kept at `context(k)`."""
        return [bl("acc.Box"), At("table", ldur(8, 0, -8)), str_(8, 22, k)]

    def thing(k=32):
        return [bl("stub.structMa"), At("table", ldur(8, 0, -8)), str_(8, 22, k)]

    def leads(*names):
        """The addresses of the parts are formed."""
        return [adr(9, name) for name in names]

    NOT = unknown("untypedTable", [("kept", "load", 32), ("slot", "slot", 48)])

    def uses(k=32, row=None, base=22):
        """The table at `context(k)` is loaded and the word at its offset 48 is called."""
        row = row or unknown("untypedTable", [("kept", "load", k), ("slot", "slot", 48)])
        return [At("kept", ldr(19, base, k)), At("slot", ldr(10, 19, 48)), site(blr(10), "blr", row), RET]

    # ------------------------------------------------------------------ what is stated

    class Full(list):
        """A function that fills its room."""

        full = True

    def full(body):
        """`NOP` behind the last `RET`: a `RET` that nothing reaches is a way out, too."""
        return Full([*body, *[NOP] * (24 - len(body))])

    def case(name, why, bodies, likely=(), verdict="right", image=IMAGE, edits=(), rule="8.1 contextKeepsTables"):
        """`bodies`: {part: words}. `likely`: (part, what), of the one row of the part that has one: `what` is
        `box`, `thing` or `none` for the metadata, with where the table or the witness was loaded and the loads
        from slots."""
        a = G["IMAGES"][image]

        def address(place):
            """(function, index) or (function, label)."""
            function, word = place
            if isinstance(word, str):
                word = next(i for i, (label, _, _) in enumerate(G["walk"](bodies[function])) if label == word)
            return hex(a.at[function] + 4 * word)

        bodies = dict(bodies)
        for part, what in likely:
            walked = list(G["walk"](bodies[part]))
            index, found = [(i, f) for i, (_, _, f) in enumerate(walked) if f][what.get("nth", 0)]
            tables = [address(place) for place in what.get("table", [("pe1", "table")])]
            loads = [{"address": tables[0], "kind": "valueWitnessTable", "offset": -8,
                      **({"also": tables[1:]} if tables[1:] else {})},
                     {"address": address(what.get("slot", (part, "slot"))), "kind": "slot", "offset": 48}]
            said = {"assumption": "contextKeepsTables", "state": "proven", "table": "valueWitness",
                    "basis": "metadata", "offset": 48, "closed": False, "loads": loads,
                    "asyncContext": [{"load": address((part, word)), "slot": k, "value": value}
                                     for word, k, value in what.get("context", [("kept", 32, "table")])]}
            if what["of"] == "box":
                said.update(targets=[hex(a.at["fn.x6"])], base=hex(a.at["Box"]), exact=True, openReason="runtimeTable")
            elif what["of"] == "thing":
                said.update(targets=[], baseSymbol=STUBS["structMa"][1:], exact=True, openReason="outsideImage",
                            importedAccessor=True)
            else:
                said.update(targets=[], baseReason="notStated", openReason="baseUnknown")
            row = {**found.row, "likely": said}
            word = walked[index][0]
            new = site(found.word, found.form, row)
            body = list(bodies[part])
            body[index] = At(word, new) if word else new
            bodies[part] = body
        G["case"](name, rule, why, {part: full(body) for part, body in bodies.items()}, list(edits), image=image)
        if likely:
            G["CASES"][-1]["likely"] = verdict

    BOX = {"of": "box"}
    one = [*box(), *leads("pc1"), RET]  # pe1: the table is kept, and pc1 is next

    G["PARTS_CASE"] = case, one  # cases_v23.py writes one more case with them

    # ------------------------------------------------------------------ what is kept

    case("v22-a-table-in-a-continuation", "the entry part keeps the table of Box, the next part calls through it",
         {"pe1": one, "pc1": uses()}, [("pc1", BOX)])
    case("v22-a-table-in-a-continuation-in-arm64e", "the same words in an arm64e image",
         {"pe1": one, "pc1": uses()}, [("pc1", BOX)], image=SIGNED_IMAGE)
    case("v22-the-table-of-an-imported-type", "the accessor is of another image: importedAccessor",
         {"pe1": [*thing(), *leads("pc1"), RET], "pc1": uses()}, [("pc1", {"of": "thing"})])
    case("v22-a-table-of-no-type", "metadata of no type is metadata: the slot is a spilled table",
         {"pe1": [bl("stub.objtype"), At("table", ldur(8, 0, -8)), str_(8, 22, 32), *leads("pc1"), RET],
          "pc1": uses()}, [("pc1", {"of": "none"})])
    # The witness is the term of the slot: one load from a slot gives the target.
    kept_witness = unknown("untypedTable", [("kept", "slot", 32)])
    case("v22-a-witness-is-kept", "the witness itself is kept: value target",
         {"pe1": [bl("acc.Box"), At("table", ldur(8, 0, -8)), At("witness", ldr(8, 8, 48)), str_(8, 22, 32),
                  *leads("pc1"), RET],
          "pc1": [At("kept", ldr(10, 22, 32)), site(blr(10), "blr", kept_witness), RET]},
         [("pc1", {"of": "box", "slot": ("pe1", "witness"), "context": [("kept", 32, "target")]})])
    case("v22-a-table-through-the-frame", "the loaded table is spilled and reloaded: one load from a slot",
         {"pe1": one,
          "pc1": [G["subi"](SP, SP, 32), At("kept", ldr(8, 22, 32)), str_(8, SP, 8), ldr(19, SP, 8),
                  At("slot", ldr(10, 19, 48)),
                  site(blr(10), "blr", unknown("untypedTable", [("kept", "load", 32), ("slot", "slot", 48)])),
                  addi(SP, SP, 32), RET]}, [("pc1", BOX)])

    # The two BLR run one behind the other: x22 still holds the witness at the second, in this reading only.
    twice = [At("kept", ldr(19, 22, 32)), At("slot", ldr(22, 19, 48)),
             site(blr(22), "blr", unknown("untypedTable", [("kept", "load", 32), ("slot", "slot", 48)])),
             site(blr(22), "blr", unknown("untracked", refusal={"by": "targetUnknown"})), RET]
    case("v22-a-witness-in-x22-called-twice", "a BLR leaves x22 what it was, whatever term that is",
         {"pe1": one, "pc1": twice}, [("pc1", BOX), ("pc1", {**BOX, "nth": 1})])

    # ------------------------------------------------------------------ the context of a return part

    PARENT = unknown("untypedTable", [("parent", "load", 0), ("kept", "load", 32), ("slot", "slot", 48)])

    def returned(*front):
        return [*front, *uses(row=PARENT, base=21)]

    parent = [At("parent", ldr(21, 22, 0))]
    case("v22-a-return-part-loads-its-context", "the 64-bit load at 0 from x22 of a return part gives context(0)",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": returned(*parent)}, [("pr1", BOX)])
    case("v22-a-return-part-by-a-moved-register", "x22 was moved, and the load is by that register",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": returned(mov(20, 22), At("parent", ldr(21, 20, 0)))}, [("pr1", BOX)])
    case("v22-a-return-part-after-x22-is-written", "x22 is written in front of the load by its copy",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": returned(mov(20, 22), mov(22, 0), At("parent", ldr(21, 20, 0)))})
    case("v22-a-return-part-without-the-load", "x22 of a return part is no own context",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": uses()})
    case("v22-a-signed-parent-in-arm64e", "the load at 0 and an AUT of its register",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": returned(At("parent", ldr(21, 22, 0)), autda(21, 1))}, [("pr1", BOX)],
         image=SIGNED_IMAGE)
    case("v22-a-parent-without-AUT-in-arm64e", "in arm64e the loaded word is no context before it is authenticated",
         {"pe1": [*box(), *leads("pr1"), RET], "pr1": returned(At("parent", ldr(21, 22, 0)))}, image=SIGNED_IMAGE)

    # ------------------------------------------------------------------ parts that meet

    TWO = {"of": "box", "table": [("pe1", "table"), ("pe2", "table")]}
    case("v22-two-parts-store-one-table", "the two loads of the table are joined",
         {"pe1": one, "pe2": [*box(), *leads("pc1"), RET], "pc1": uses()}, [("pc1", TWO)])
    case("v22-two-parts-store-two-tables", "the table of Box on one way and of Thing on the other: no slot",
         {"pe1": one, "pe2": [*thing(), *leads("pc1"), RET], "pc1": uses()})
    case("v22-one-part-stores-nothing", "over every part that leads to it",
         {"pe1": one, "pe2": [*leads("pc1"), RET], "pc1": uses()})
    case("v22-one-way-out-without-the-store", "a RET in front of the store is a way out, too",
         {"pe1": [cbz(0, "out"), *box(), *leads("pc1"), RET, At("out", RET)], "pc1": uses()})
    case("v22-a-branch-from-part-to-part", "a B to the start of a part leads to it",
         {"pe1": [*box(), b("pc1")], "pc1": uses()}, [("pc1", BOX)])
    case("v22-a-branch-and-a-formed-address", "both parts that lead to pc1 store the table",
         {"pe1": one, "pe2": [*box(), b("pc1")], "pc1": uses()}, [("pc1", TWO)])
    case("v22-a-branch-without-the-store", "the part that branches to pc1 stores nothing",
         {"pe1": one, "pe2": [b("pc1")], "pc1": uses()})
    case("v22-a-part-of-one-branch", "a part that only branches passes the slots on",
         {"pe1": [*box(), *leads("pc2"), RET], "pc2": [b("pc1")], "pc1": uses()}, [("pc1", BOX)])
    case("v22-a-loop-of-parts", "pc2 leads back to pc1: the slot stays",
         {"pe1": one, "pc1": [*leads("pc2"), RET], "pc2": [*leads("pc1"), *uses()]}, [("pc2", BOX)])
    case("v22-a-loop-of-parts-that-no-entry-reaches", "a part that is never reached starts with no slot",
         {"pc1": [*leads("pc2"), *box(), RET], "pc2": [*leads("pc1"), *uses()]})

    # ------------------------------------------------------------------ ways in that are not known

    case("v22-an-address-in-a-pointer-slot", "a pointer slot resolves to the start of pc1",
         {"pe1": one, "pc1": uses()}, edits=[G["IMAGES"][IMAGE].rebase("pointer", "pc1")])
    case("v22-an-address-formed-by-no-part", "pn1 is no part and forms the address of pc1",
         {"pe1": one, "pc1": uses(), "pn1": [*leads("pc1"), RET]})
    case("v22-a-branch-of-no-part", "pn1 is no part and branches to pc1",
         {"pe1": one, "pc1": uses(), "pn1": [b("pc1")]})
    case("v22-a-part-with-another-entry", "pc2 is entered behind its start: it starts with no slot",
         {"pe1": [*box(), *leads("pc2"), RET], "pc2": [At("first", mov(0, 0)), *leads("pc1"), RET], "pc1": uses(),
          "pn1": [b("pc2", 4)]})
    case("v22-a-function-in-two-lists", "the element of the continuations names pe1: no row of the image",
         {"pe1": one, "pc1": uses(), "pc2": []},
         edits=[G["IMAGES"][IMAGE].rel("list.pc2", "pe1")])

    case("v22-a-bl-to-a-part", "a BL of any function goes to the start of pc1",
         {"pe1": one, "pc1": uses(), "pn1": [bl("pc1"), RET]})
    parts = G["IMAGES"][IMAGE]
    to_pc1 = struct.pack("<I", 0x14000000 | (parts.at["pc1"] - parts.at["gap"]) // 4 & 0x3FFFFFF)
    case("v22-a-branch-from-code-of-no-function", "a B in front of the first function goes to pc1",
         {"pe1": one, "pc1": uses()}, edits=[parts.write("gap", to_pc1)])

    def in_the_gap(*words):
        return [parts.write("gap", struct.pack("<2I", *words))]

    page = lambda: G["adrp"](9, "pc1")(parts.at["gap"], parts.at)
    low = parts.at["pc1"] & 0xFFF
    case("v22-an-adrp-and-add-in-code-of-no-function", "the two in front of the first function state the start of pc1",
         {"pe1": one, "pc1": uses()}, edits=in_the_gap(page(), 0x91000000 | low << 10 | 9 << 5 | 9))
    case("v22-an-adrp-and-load-in-code-of-no-function", "LDR W9, [X9, #lo] states no address: the ways stay known",
         {"pe1": one, "pc1": uses()}, [("pc1", BOX)], edits=in_the_gap(page(), 0xB9400000 | low // 4 << 10 | 9 << 5 | 9))

    # ------------------------------------------------------------------ a part for which D gives no uses

    # ADR of the own start: a BR of pe1 can enter it in a way that D does not see, so D gives it no uses.
    RETURNED = {"state": "notSlot", "reason": "asyncReturn", "tailCall": True}

    def unseen(there):
        return {"pe1": [*box(48), G["adrp"](9, "pc1"), G["lo"](9, 9, "pc1"), adr(10, "pe1"), cbz(0, "back"), RET,
                        At("back", ldr(0, 22, 8)), site(G["br"](0), "br", RETURNED)],
                "pc1": there}

    KEPT = {"of": "box", "context": [("kept", 48, "table")]}
    case("v22-a-part-without-uses-hands-on", "pe1 states pc1 by ADRP and ADD, and pc1 hands context(16) on",
         unseen([*uses(48)[:-1], addi(0, 22, 16), bl("stub.retain"), RET]))
    case("v22-a-part-without-uses", "the same words without the hand-out", unseen(uses(48)), [("pc1", KEPT)])

    # ------------------------------------------------------------------ x22 alone, and x22 built on a call that runs again

    case("v22-a-value-that-came-by-x22-alone", "the table never stood in a slot: asyncContext would be empty",
         {"pe1": [*leads("pc1"), RET],
          "pc1": [bl("acc.Box"), At("table", ldur(22, 0, -8)), bl("stub.retain"), At("slot", ldr(10, 22, 48)),
                  site(blr(10), "blr", unknown("untracked", refusal={"by": "noSibling", "at": "slot"})), RET]})
    case("v22-x22-built-on-a-call-that-runs-again", "X22 holds the result of the BL that the loop comes back to",
         {"pe1": one,
          "pc1": [At("top", bl("pn1")), site(blr(22), "blr", unknown("untracked", refusal={"by": "targetUnknown"})),
                  mov(22, 0), cbz(1, "top"), RET],
          "pn1": [cbz(0, "out"), At("out", RET)]})

    # ------------------------------------------------------------------ a way into an entry part joins no parts

    def two_chains(there):
        """pc1 and pc2 both jump to `there`, and pc2 hands context(32) to a call."""
        return {"pe1": one, "pc1": [*uses()[:-1], b(there)], "pc2": [addi(0, 22, 32), bl("stub.retain"), b(there)]}

    case("v22-two-parts-jump-to-a-shared-entry-part", "pe2 starts a context of its own: what pc2 hands on stays with pc2",
         two_chains("pe2"), [("pc1", BOX)])
    case("v22-two-parts-jump-to-a-shared-continuation", "pc3 joins them, so what pc2 hands on takes the slot of pc1",
         two_chains("pc3"))

    # ------------------------------------------------------------------ stores in a part

    def storing(*words):
        return {"pe1": one, "pc1": [*words, *uses()]}

    def kept_in(name, why, *words, verdict="right"):
        case(name, why, storing(*words), [("pc1", BOX)], verdict=verdict)

    STR_W, STP = 0xB9000000, 0xA9000000
    case("v22-a-store-of-four-bytes", "STR W0, [X22, #36] covers a byte of the slot",
         storing(STR_W | 9 << 10 | 22 << 5))
    case("v22-a-store-of-a-pair", "STP X0, X1, [X22, #24]: the second word is the slot",
         storing(STP | 3 << 15 | 1 << 10 | 22 << 5))
    kept_in("v22-a-store-beside-the-slot", "STR X0, [X22, #40] covers no byte of it", str_(0, 22, 40))
    kept_in("v22-a-store-through-an-unknown-base", "the assumption: every other store leaves the slots", str_(0, 1))
    case("v22-a-store-through-a-context-without-a-number", "ADD X9, X22, X1 computes another address",
         storing(add(9, 22, 1), str_(0, 9)))

    case("v22-a-context-address-on-one-path", "X9 is context(0) on one path alone: a store through it clears every slot",
         storing(cbz(1, "on"), mov(9, 22), At("on", str_(0, 9))))
    STR_REGISTER = 0xF8206800  # STR Xt, [Xn, Xm]
    case("v22-a-register-offset-from-the-context", "STR X0, [X22, X1]: the place is not known",
         storing(STR_REGISTER | 1 << 16 | 22 << 5))
    case("v22-a-register-offset-in-the-context", "STR X0, [X1, X9] with X9 computed from X22",
         storing(add(9, 22, 1), STR_REGISTER | 9 << 16 | 1 << 5))

    # pn1 branches, so the flow does not walk through it: what it stores in its caller's context is not seen.
    case("v22-an-outlined-function-writes-the-slot", "the assumption is false: the callee replaces the table",
         {"pe1": one, "pc1": [bl("pn1"), *uses(row=unknown("untracked", refusal={"by": "noSibling", "at": "slot"}))],
          "pn1": [cbz(0, "out"), str_(0, 22, 32), At("out", RET)]}, [("pc1", BOX)], verdict="wrong")

    # ------------------------------------------------------------------ slots that go out

    def handed(name, why, d, stays):
        words = {"pe1": [*box(40), *leads("pc1"), RET],
                 "pc1": [*uses(40)[:-1], addi(0, 22, d), bl("stub.retain"), RET]}
        case(name, why, words, [("pc1", {"of": "box", "context": [("kept", 40, "table")]})] if stays else [])

    handed("v22-context-handed-at-the-slot", "context(40) in x0, behind the load in the same part", 40, False)
    handed("v22-context-handed-32-below", "context(8): the slot is 32 bytes above it", 8, False)
    handed("v22-context-handed-40-below", "context(0): the slot is 40 bytes above it, beyond what is taken", 0, True)
    case("v22-context-handed-in-x20-in-a-later-part", "a part that pc1 leads to hands context(32) on",
         {"pe1": one, "pc1": [*leads("pc2"), *uses()], "pc2": [addi(20, 22, 32), bl("stub.retain"), RET]})
    case("v22-x22-itself-handed-on", "the call has the context in x22 alone",
         {"pe1": [*box(0), *leads("pc1"), RET],
          # For §3 the call took x22, so its row is another one.
          "pc1": [bl("stub.retain"), *uses(0, unknown("untracked", refusal={"by": "noSibling", "at": "slot"}))]},
         [("pc1", {"of": "box", "context": [("kept", 0, "table")]})])
    case("v22-x22-itself-stored", "a store of x22 takes no slot",
         {"pe1": [*box(0), *leads("pc1"), RET], "pc1": [str_(22, 1), *uses(0)]},
         [("pc1", {"of": "box", "context": [("kept", 0, "table")]})])
    case("v22-a-copy-of-the-context-stored", "context(0) is stored from another register: the slot at 0 goes",
         {"pe1": [*box(0), *leads("pc1"), RET], "pc1": [mov(9, 22), str_(9, 1), *uses(0)]})

    # ------------------------------------------------------------------ what is no slot

    case("v22-metadata-is-no-slot", "the metadata is kept, and the later part loads the table from it",
         {"pe1": [bl("acc.Box"), str_(0, 22, 32), *leads("pc1"), RET],
          "pc1": [At("kept", ldr(19, 22, 32)), At("table", ldur(8, 19, -8)), At("slot", ldr(10, 8, 48)),
                  site(blr(10), "blr", unknown("untypedTable", [("kept", "load", 32), ("table", "load", -8),
                                                                ("slot", "slot", 48)],
                                               conventionReason="typeNotProven")), RET]})

    # ------------------------------------------------------------------ a row that another assumption answers

    # X8 holds a frame address, so the store through X2 forgets the slot of the frame (storesKeepSpills keeps it).
    spilled = {"state": "unknown", "reason": "untracked", "refusal": {"by": "noSibling"}}
    PROBE = [G["subi"](SP, SP, 32), bl("acc.Box"), At("table", ldur(8, 0, -8)), str_(8, SP, 16), addi(8, SP, 8),
             str_(1, 2), At("back", ldr(19, SP, 16)), At("slot", ldr(10, 19, 48))]
    a = G["IMAGES"][IMAGE]
    at = lambda i: hex(a.at["pc1"] + 4 * i)
    answered = {"assumption": "storesKeepSpills", "state": "proven", "table": "valueWitness", "basis": "metadata",
                "offset": 48, "targets": [hex(a.at["fn.x6"])], "base": hex(a.at["Box"]), "exact": True,
                "closed": False, "openReason": "runtimeTable", "conventionReason": "typeNotPassed",
                "loads": [{"address": at(2), "kind": "valueWitnessTable", "offset": -8},
                          {"address": at(7), "kind": "slot", "offset": 48}]}
    G["case"]("v22-a-row-that-storesKeepSpills-answers", "8.1 contextKeepsTables",
              "a table that the part itself spilled: the likely is of storesKeepSpills alone",
              {"pc1": [*PROBE, site(blr(10), "blr", {**spilled, "refusal": {"by": "noSibling", "at": "slot"},
                                                     "likely": answered}), addi(SP, SP, 32), RET]}, [], image=IMAGE)
    G["CASES"][-1]["likely"] = "right"
