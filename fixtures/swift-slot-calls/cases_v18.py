"""Hand-made cases of version 18 of the slot calls: a row that is read for each way into a shared block (`ways`),
and a value table that is kept in the frame over a call (`likely` under `calleeKeepsSpills`). Contract §5.5 and
§8.1.

cases.py does not load this file yet: the rows stated here are those of version 18. `build` takes the names of
cases.py, as the other files do. It returns what version 17 gives instead: {case: {(function, index): row}}, for the
rows that differ. A case that it leaves out reads the same in both versions. The cases write over `probe` of the
calls images.

The metadata of `Box` comes from its accessor and that of `Point` from its address point. The word at offset 48 of
either value table is `fn.x6` (getEnumTagSinglePayload, which takes the metadata in x2), and that at 56 is `fn.x7`
(storeEnumTagSinglePayload, x3)."""


def build(G):
    mov, lo = G["mov"], G["lo"]
    At, site, adr, adrp, bl, blr, br, b, cbz, cbnz, add, addi, subi, str_, ldr, ldur = (
        G[n] for n in ("At", "site", "adr", "adrp", "bl", "blr", "br", "b", "cbz", "cbnz", "add", "addi", "subi",
                       "str_", "ldr", "ldur"))
    RET, SP, PLAIN = G["RET"], G["SP"], G["PLAIN"]
    constant, other_entry = G["constant"], G["other_entry"]
    image = G["IMAGES"][PLAIN]
    start = image.at["probe"]
    today: dict = {}

    def place(index):
        return hex(start + 4 * index)

    def at(name):
        return hex(image.at[name])

    def case(name, rule, why, words, was=None, edits=(), likely=None, **other):
        """`was`: {index in probe: the row of version 17}. `other`: words written over further functions."""
        G["case"](name, rule, why, {"probe": words, **other}, list(edits), image=PLAIN)
        if likely:
            G["CASES"][-1]["likely"] = likely
        if was:
            today[name] = {("probe", index): row for index, row in was.items()}

    def apart(by="noSibling", load="t"):
        """A row of version 17 where the ways differ."""
        return {"state": "unknown", "reason": "untracked",
                "refusal": {"by": by, **({} if load is None else {"at": load})}}

    # -------------------------------------------------------------- what a value witness row states

    BOX = {"base": "Box", "closed": False, "openReason": "runtimeTable"}
    FROM_BOX = {"root": "result", "function": at("acc.Box"), "loads": []}
    FROM_POINT = {"root": "address", "address": at("Point.a"), "loads": []}
    ROLE = "getEnumTagSinglePayload"

    def witness(**keys):
        """The proven row of a call through offset 48 of a value table."""
        return {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48,
                "targets": ["fn.x6"], **keys}

    def loads(table, slot, first="valueWitnessTable"):
        """The two loads by index, for a key whose labels `row_of` does not read."""
        return [{"address": place(table), "kind": first, "offset": -8},
                {"address": place(slot), "kind": "slot", "offset": 48}]

    LOADS = [("vwt", "valueWitnessTable", -8), ("t", "slot", 48)]

    def convention(source):
        return {"role": ROLE, "origin": "metadata", "register": 2, "kept": [], "metadataFrom": source}

    def way(index, kind):
        """The way whose block ends at `index` and that brings the metadata of `Box` or of `Point`: what is not the
        same for every way. The base keys count as one, so `exact` stands beside `base`."""
        own = ({"base": at("Box"), "exact": True, "closed": False, "openReason": "runtimeTable",
                "convention": convention(FROM_BOX)} if kind == "Box" else
               {"base": at("Point"), "exact": True, "closed": True, "convention": convention(FROM_POINT)})
        return {"at": place(index), **own}

    box = [bl("acc.Box"), mov(19, 0)]  # x19: the metadata of Box
    point = [adrp(19, "Point.a"), lo(19, 19, "Point.a")]  # x19: that of Point

    def shared(row, *between):
        """The words that both ways run: the table of the metadata in x19, its witness, and the call."""
        return [At("vwt", ldur(8, 19, -8)), At("t", ldr(9, 8, 48)), mov(2, 19), *between, site(blr(9), "blr", row), RET]

    def two_types(*sources):
        return witness(loads=LOADS, closed=False, openReason="runtimeTable", baseReason="waysDiffer",
                       conventionReason="waysDiffer", role=ROLE, ways=[way(i, kind) for i, kind in sources])

    # -------------------------------------------------------------- rule A: ways

    # One type: each way loads the table itself, so the two tables are two values although both are that of Box.
    # The loads differ and stand in the ways; everything else is the same and stands in the row.
    each = [bl("acc.Box"), mov(2, 0)]
    one = witness(**BOX, exact=True, convention=convention(FROM_BOX),
                  ways=[{"at": place(4), "loads": loads(3, 8)}, {"at": place(7), "loads": loads(7, 8)}])
    case("v18-two-ways-with-one-type", "A", "each way loads the value table of Box from its own call of the accessor",
         [cbz(0, "other"), *each, ldur(8, 0, -8), b("t"), At("other", each[0]), each[1], ldur(8, 0, -8),
          At("t", ldr(9, 8, 48)), site(blr(9), "blr", one), RET], was={9: apart()})

    case("v18-two-ways-with-two-types", "A", "the metadata is that of Box on one way and that of Point on the other",
         [cbz(0, "other"), *box, b("vwt"), At("other", point[0]), point[1],
          *shared(two_types((3, "Box"), (5, "Point")))], was={9: apart()})

    def class_row(loads_at=None, **keys):
        """The proven row of a call through offset 80 of the metadata of a class."""
        row = {"state": "proven", "table": "class", "offset": 80, "closed": True, **keys}
        return row if loads_at is None else {**row, "loads": [("t", "slot", 80)]}

    unions = class_row(True, basis="address", baseReason="waysDiffer", targets=["lrecv", "fn.r0"],
                       ways=[{"at": place(3), "targets": [at("fn.r0")], "base": at("Root"), "exact": True},
                             {"at": place(5), "targets": [at("lrecv")], "base": at("Leaf"), "exact": True}])
    case("v18-two-ways-with-two-targets", "A",
         "the metadata of Root on one way and that of Leaf on the other: both sets are closed, and the row has both",
         [cbz(0, "other"), bl("acc.Root"), mov(8, 0), b("t"), At("other", bl("acc.Leaf")), mov(8, 0),
          At("t", ldr(9, 8, 80)), site(blr(9), "blr", unions), RET], was={7: apart()})

    slot_load = {"address": place(7), "kind": "slot", "offset": 80}
    bases = class_row(basis="ways", base=at("Root"), exact=True, targets=["fn.r0"],
                      ways=[{"at": place(3), "basis": "address", "loads": [slot_load]},
                            {"at": place(6), "basis": "allocation",
                             "loads": [{"address": place(6), "kind": "isa", "offset": 0}, slot_load]}])
    case("v18-two-ways-with-two-bases", "A",
         "the metadata of Root from its accessor on one way, the isa of an allocated Root on the other",
         [cbz(0, "other"), bl("acc.Root"), mov(8, 0), b("t"), At("other", bl("acc.Root")), bl("stub.alloc"),
          ldr(8, 0), At("t", ldr(9, 8, 80)), site(blr(9), "blr", bases), RET], was={8: apart()})

    case("v18-call-between-the-meet-and-the-site", "A",
         "the block where the ways meet calls, then tests; the site is in the block behind it, which has one way in",
         [cbz(0, "other"), *box, b("meet"), At("other", point[0]), point[1],
          At("meet", bl("stub.retain")), At("vwt", ldur(8, 19, -8)), At("t", ldr(9, 8, 48)), mov(2, 19),
          cbz(1, "out"), site(blr(9), "blr", two_types((3, "Box"), (5, "Point"))), At("out", RET)], was={11: apart()})

    case("v18-one-way-loses-the-table", "A", "on the other way x19 is a sum of two arguments: the row stays",
         [cbz(0, "other"), *box, b("vwt"), At("other", add(19, 0, 1)), *shared(apart())])

    case("v18-ways-with-two-offsets", "A", "one way calls the witness at 48 and the other that at 56: the row stays",
         [cbz(0, "other"), bl("acc.Box"), mov(2, 0), ldur(8, 0, -8), ldr(9, 8, 48), b("go"),
          At("other", bl("acc.Box")), mov(3, 0), ldur(8, 0, -8), ldr(9, 8, 56),
          At("go", site(blr(9), "blr", apart("targetUnknown", None))), RET])

    # The words of `v18-two-ways-with-two-types`, and a way in that the flow does not read.
    meet = [cbz(0, "other"), *box, b("vwt"), At("other", point[0]), point[1]]
    case("v18-meet-entered-by-a-pointer", "A refused",
         "a pointer in data leads to the first word of the shared block: the row stays",
         [*meet, *shared(apart())], edits=[image.rebase("spare", ("probe", 4 * len(meet)))])

    case("v18-meet-entered-by-an-indirect-branch", "A refused",
         "another function branches to the address of the shared block: the function has another entry",
         [*meet, *shared(other_entry())],
         jumper=[adr(9, "probe", 4 * len(meet)), site(br(9), "br", constant(hex(start + 4 * len(meet)), tailCall=True)),
                 RET])

    case("v18-meet-in-a-loop-that-sets-the-table", "A",
         "the loop is entered with the metadata of Box and goes round with that of Point",
         [*box, At("vwt", ldur(8, 19, -8)), At("t", ldr(9, 8, 48)), mov(2, 19),
          site(blr(9), "blr", two_types((1, "Box"), (8, "Point"))), *point, cbnz(0, "vwt"), RET], was={5: apart()})

    case("v18-meet-in-a-loop-that-keeps-the-table", "A",
         "two ways enter and the loop brings back what the shared block had: that way is unknown, the row stays",
         [cbz(0, "other"), *box, b("vwt"), At("other", point[0]), point[1], At("vwt", ldur(8, 19, -8)),
          At("t", ldr(9, 8, 48)), mov(2, 19), site(blr(9), "blr", apart()), cbnz(0, "vwt"), RET])

    def many(count):
        """`count` ways: `count - 1` branches that bring Box, and the words behind them, which bring Point."""
        tests = [cbz(1 + i, "vwt") for i in range(count - 1)]
        row = (two_types(*[(2 + i, "Box") for i in range(count - 1)], (count + 2, "Point"))
               if count <= 16 else apart())
        return [*box, *tests, *point, *shared(row)]

    case("v18-sixteen-ways", "A", "the most ways that are read", many(16), was={len(many(16)) - 2: apart()})
    case("v18-seventeen-ways", "A", "one way too many: the row stays", many(17))

    # -------------------------------------------------------------- rule B: spilled tables

    down, up = subi(SP, SP, 96), addi(SP, SP, 96)
    # The address of a buffer at sp+8 goes out with a call. A spilled table at sp+64 is 56 bytes above it: the call is
    # not handed its bytes.
    out = [addi(0, SP, 8), bl("stub.retain")]
    table = [bl("acc.Box"), At("vwt", ldur(8, 0, -8))]

    def kept(**keys):
        """A row of version 17 with its `likely` of `calleeKeepsSpills`."""
        row = {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48,
               "targets": [at("fn.x6")], "base": at("Box"), "exact": True, "closed": False,
               "openReason": "runtimeTable", **keys}
        return {"assumption": "calleeKeepsSpills", **row}

    def spilled(likely, load="t"):
        return {**apart(load=load), "likely": likely}

    case("v18-table-kept-above-a-buffer-that-goes-out", "B", "the table is stored at sp+64, above the buffer",
         [down, *table, str_(8, SP, 64), *out, ldr(8, SP, 64), At("t", ldr(9, 8, 48)),
          site(blr(9), "blr", spilled(kept(loads=loads(2, 7), conventionReason="typeNotPassed"))), up, RET],
         was={8: apart()}, likely="right")

    # The table at sp+64 is a spilled table and stays. The metadata at sp+72 is none and is lost, so x2 passes no type.
    case("v18-table-and-metadata-kept-above-a-buffer", "B",
         "the metadata is stored at sp+72 and reloaded into x2: metadata is no spilled table",
         [down, table[0], str_(0, SP, 72), table[1], str_(8, SP, 64), *out, ldr(8, SP, 64), At("t", ldr(9, 8, 48)),
          ldr(2, SP, 72), site(blr(9), "blr", spilled(kept(loads=loads(3, 8), conventionReason="typeNotPassed"))),
          up, RET],
         was={10: apart()}, likely="right")

    case("v18-function-kept-above-a-buffer", "B", "the witness is loaded before the call and kept at sp+64",
         [down, *table, At("t", ldr(9, 8, 48)), str_(9, SP, 64), *out, At("re", ldr(9, SP, 64)),
          site(blr(9), "blr", spilled(kept(loads=loads(2, 3), conventionReason="typeNotPassed"), "re")), up, RET],
         was={8: apart(load="re")}, likely="right")

    # An existential container at sp+8: three words of the value, then its metadata at sp+32. Its address goes to a
    # callee that takes it inout. The stub stands for that callee: swift_retain itself replaces nothing.
    #
    # What runs: the callee may store a value of another type into the container, and with it that type's metadata at
    # +24. The words behind the call then read the value table of the new type and call its witness at 48, not that of
    # Box.
    # No `likely`: metadata is no spilled table (§8.1), so `calleeKeepsSpills` loses the word at sp+32 as version 17
    # does. Had it kept the word, it would claim a proven getEnumTagSinglePayload of Box, which is wrong.
    inout = {"state": "unknown", "reason": "untypedTable", "loads": [("vwt", "load", -8), ("t", "slot", 48)],
             "conventionReason": "typeNotProven"}
    case("v18-existential-handed-out-inout", "B",
         "the callee can replace the metadata through which the value table is read afterwards",
         [down, bl("acc.Box"), str_(0, SP, 32), *out, ldr(8, SP, 32), At("vwt", ldur(8, 8, -8)),
          At("t", ldr(9, 8, 48)), ldr(2, SP, 32), site(blr(9), "blr", inout), up, RET])

    case("v18-kept-table-overwritten-by-no-table", "B", "x1, of which nothing is known, is stored over the table",
         [down, *table, str_(8, SP, 64), str_(1, SP, 64), *out, ldr(8, SP, 64), At("t", ldr(9, 8, 48)),
          site(blr(9), "blr", apart()), up, RET])

    other = {"base": at("Point"), "closed": True}
    newer = kept(loads=loads(6, 11), conventionReason="typeNotPassed", **other)
    del newer["openReason"]
    case("v18-kept-table-overwritten-by-another-table", "B",
         "the table of Point replaces that of Box in the slot: only the newer one can be stated",
         [down, *table, str_(8, SP, 64), adrp(9, "Point.a"), lo(9, 9, "Point.a"), ldur(10, 9, -8), str_(10, SP, 64),
          *out, ldr(8, SP, 64), At("t", ldr(9, 8, 48)), site(blr(9), "blr", spilled(newer)), up, RET],
         was={12: apart()}, likely="right")

    # The address of sp+64 goes out first, and the callee keeps it in a global. The slot is then used for the value
    # table. The second call is handed nothing of the frame.
    #
    # What runs: the second callee finds the address in the global and stores another table into the slot, so the call
    # behind it goes through that table. `calleeKeepsSpills` claims the table of Box, which is wrong. The two stubs
    # stand for these callees: swift_retain itself keeps and writes nothing.
    case("v18-table-written-through-an-address-kept-earlier", "B wrong",
         "an address of the slot went out at an earlier call: the later callee can write the slot through it",
         [down, addi(0, SP, 64), bl("stub.retain"), *table, str_(8, SP, 64), bl("stub.retain"), ldr(8, SP, 64),
          At("t", ldr(9, 8, 48)),
          site(blr(9), "blr", spilled(kept(loads=loads(4, 8), conventionReason="typeNotPassed"))), up, RET],
         was={9: apart()}, likely="wrong")

    def handed(name, why, register, distance):
        """The table at sp+64 with an address of sp+`distance` in x`register` at the call: no `likely`."""
        case(name, "B handed", why,
             [down, bl("acc.Box"), ldur(9, 0, -8), str_(9, SP, 64), addi(register, SP, distance), bl("stub.retain"),
              ldr(9, SP, 64), At("t", ldr(10, 9, 48)), site(blr(10), "blr", apart()), up, RET])

    handed("v18-table-handed-to-the-call-in-x0", "x0 holds an address 32 bytes below the slot, within 40", 0, 32)

    def not_handed(name, why, words):
        """As `handed`, but the address that `words` make does not count (§8.1). `words` end with the call."""
        end = 4 + len(words)
        case(name, "B wrong", why,
             [down, bl("acc.Box"), ldur(9, 0, -8), str_(9, SP, 64), *words, ldr(9, SP, 64), At("t", ldr(10, 9, 48)),
              site(blr(10), "blr", spilled(kept(loads=loads(2, end + 1), conventionReason="typeNotPassed"))), up, RET],
             was={end + 2: apart()}, likely="wrong")

    # What runs: the callee returns a value of 64 bytes through x8 and with it writes the slot at sp+64. The code then
    # calls through what the callee wrote. `calleeKeepsSpills` claims the table of Box, which is wrong.
    not_handed("v18-table-under-a-result-through-x8",
               "x8 holds an address 56 bytes below the slot, and the callee's result reaches it",
               [addi(8, SP, 8), bl("stub.retain")])
    # A value that is kept in the frame on one way and on the heap on the other. Where the ways meet, x0 holds a frame
    # address without its number. What runs: on the first way the callee writes 40 bytes at sp+32 and with them the slot.
    not_handed("v18-table-under-a-buffer-of-one-of-two-ways",
               "x0 holds sp+32 on one way and a pointer on the other: the address has lost its number",
               [addi(0, SP, 32), cbz(20, "in"), mov(0, 19), At("in", bl("stub.retain"))])

    # §5.5, refusals. Each way that is reached, and the one that is not, would be proven by itself.
    case("v18-a-way-that-nothing-reaches", "A refused",
         "a block that no edge reaches from the first block leads into the shared block: the row stays",
         [cbz(0, "other"), *box, b("vwt"), At("other", point[0]), point[1], b("vwt"), *point, *shared(apart())])

    # x19 is an argument where the function is entered, which no way brings: the two ways alone would give a wrong set.
    case("v18-meet-at-the-first-block", "A refused",
         "the block where the ways meet is the first of the function: the row stays",
         [At("top", ldur(8, 19, -8)), At("t", ldr(9, 8, 48)), mov(2, 19), site(blr(9), "blr", apart()), *box,
          cbnz(0, "top"), *point, b("top")])

    return today
