"""Hand-made cases of version 21 of the slot calls: a word of a value witness table that two paths loaded at two places
(*joined loads*). Contract §3, §5.3 and §5.5.

`build` takes the names of cases.py, as the other files do. It returns what version 20 gives instead:
{case: {(function, index): row}}, for the rows that differ. A case that it leaves out reads the same in both
versions. The cases write over `probe` of the calls images.

The metadata of `Box` comes from its accessor and that of `Point` from its address point. The word at offset 48 of
either value table is `fn.x6` (getEnumTagSinglePayload, which takes the metadata in x2). Where a case is about the
joined value itself, the block where the paths meet loops on itself, so §5.5 refuses the place."""


def build(G):
    mov, lo = G["mov"], G["lo"]
    At, site, adrp, bl, blr, br, b, cbz, cbnz, add, addi, subi, str_, ldr, ldur, movk48, blraa, autda = (
        G[n] for n in ("At", "site", "adrp", "bl", "blr", "br", "b", "cbz", "cbnz", "add", "addi", "subi", "str_",
                       "ldr", "ldur", "movk48", "blraa", "autda"))
    ldr_lo, unknown, other_entry = G["ldr_lo"], G["unknown"], G["other_entry"]
    RET, SP, PLAIN, SIGNED = G["RET"], G["SP"], G["PLAIN"], G["SIGNED"]
    images = G["IMAGES"]
    today: dict = {}
    KEY, SLOT_KEY = 0x2E3F, 0x60F0  # the discriminators of the table and of getEnumTagSinglePayload

    def case(name, rule, why, words, was=None, edits=(), image=PLAIN):
        """`was`: {index in probe: the row of version 20}."""
        G["case"](name, rule, why, {"probe": words}, list(edits), image=image)
        if was:
            today[name] = {("probe", index): row for index, row in was.items()}

    def at(name, image=PLAIN):
        return hex(images[image].at[name])

    def place(index, image=PLAIN):
        return hex(images[image].at["probe"] + 4 * index)

    def apart(by="noSibling", load="s"):
        """A row that stays unknown because nothing is known of the target."""
        return {"state": "unknown", "reason": "untracked",
                "refusal": {"by": by, **({} if load is None else {"at": load})}}

    # -------------------------------------------------------------- what a value witness row states

    ROLE = "getEnumTagSinglePayload"

    def convention(image=PLAIN, **more):
        return {"role": ROLE, "origin": "metadata", "register": 2, "kept": [],
                "metadataFrom": {"root": "result", "function": at("acc.Box", image), "loads": []}, **more}

    def box(loads, image=PLAIN, **keys):
        """The proven row of a call through offset 48 of the value table of `Box`."""
        return {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": ["fn.x6"],
                "base": "Box", "exact": True, "closed": False, "openReason": "runtimeTable", "loads": loads, **keys}

    TABLES = ("t1", "valueWitnessTable", -8, ["t2"])
    WITNESSES = ("s1", "slot", 48, ["s2"])
    SLOT = ("s", "slot", 48)
    TABLE = ("t", "valueWitnessTable", -8)

    ONE = [bl("acc.Box"), mov(19, 0)]  # x19: the metadata of Box, from one call for all paths
    LOOP = At("go", cbnz(3, "go"))

    def table(name, register=19):
        return At(name, ldur(8, register, -8))

    def witness(name, offset=48):
        return At(name, ldr(9, 8, offset))

    def call(row, *front):
        return [*front, mov(2, 19), site(blr(9), "blr", row), RET]

    def two(first, second, shared):
        """Two paths, `first` and `second`, into the block that `shared` begins."""
        head = second[0] if isinstance(second[0], At) else At("other", second[0])
        return [cbz(20, head.name), *first, b("go"), head, *second[1:], *shared]

    # -------------------------------------------------------------- §3, joined loads

    def tables(row, meet=LOOP):
        """Each path loads the table; the witness is loaded behind the meeting place."""
        return [*ONE, *two([table("t1")], [table("t2")], [meet, *call(row, witness("s"))])]

    case("v21-two-loads-of-the-table", "3 joined loads", "each path loads the table of Box: one term of two addresses",
         tables(box([TABLES, SLOT], convention=convention())), was={9: apart()})
    # Runs: as above, and each path loads the witness, too.
    case("v21-two-loads-of-the-witness", "3 joined loads", "one load of the table, two of the witness",
         [*ONE, table("t"), *two([witness("s1")], [witness("s2")],
                                 [LOOP, *call(box([TABLE, WITNESSES], convention=convention()))])],
         was={9: apart("targetUnknown", None)})
    case("v21-two-loads-of-the-table-and-of-the-witness", "3 joined loads", "both loads have two addresses",
         [*ONE, *two([table("t1"), witness("s1")], [table("t2"), witness("s2")],
                     [LOOP, *call(box([TABLES, WITNESSES], convention=convention()))])],
         was={10: apart("targetUnknown", None)})

    def chain(count):
        """`count` blocks of one test each, the first of them the meeting place."""
        return [At("go", cbz(3, "out")), *[cbz(4, "out") for _ in range(count - 1)]]

    def long_chain(count, row):
        return [*ONE, *two([table("t1")], [table("t2")], [*chain(count), *call(row, witness("s")),
                                                         At("out", RET)])]

    case("v21-joined-behind-a-chain-of-thirteen-blocks", "3 5.5",
         "§5.5 refuses the chain, and the joined value decides",
         long_chain(12, box([TABLES, SLOT], convention=convention())), was={20: apart()})

    def way(index, table_at):
        return {"at": place(index), "loads": [
            {"address": place(table_at), "kind": "valueWitnessTable", "offset": -8},
            {"address": place(17), "kind": "slot", "offset": 48}]}

    # The words of the case above with one test less: the place is read, and each way has its own load.
    by_ways = box([], convention=convention(), ways=[way(4, 3), way(5, 5)])
    case("v21-joined-behind-a-chain-of-twelve-blocks", "3 5.5", "§5.5 proves the joined row: it keeps `ways`",
         long_chain(11, by_ways))

    other_type = [adrp(19, "Point.a"), lo(19, 19, "Point.a")]
    case("v21-two-types-are-not-joined", "3 joined loads", "the table of Box on one path and of Point on the other",
         two([*ONE, table("t1")], [*other_type, table("t2")], [LOOP, *call(apart(), witness("s"))]))
    case("v21-two-offsets-are-not-joined", "3 joined loads", "the witness at 48 on one path and at 56 on the other",
         [*ONE, table("t"), *two([witness("s1")], [witness("s2", 56)],
                                 [LOOP, *call(apart("targetUnknown", None))])])

    untyped = {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": [],
               "loads": [TABLES, SLOT], "closed": False, "openReason": "baseUnknown", "baseReason": "notStated",
               "conventionReason": "typeNotPassed"}
    none = [bl("stub.objtype"), mov(19, 0)]
    case("v21-metadata-of-no-type-on-both", "3 joined loads 5.3",
         "two calls give metadata of no type: the loads are joined, and the type of the register has two sources",
         two([*none, table("t1")], [*none, table("t2")], [LOOP, *call(untyped, witness("s"))]), was={11: apart()})

    # Runs: both paths have the metadata of Int from its import.
    imported = [adrp(19, "slot.int"), ldr_lo(19, 19, "slot.int")]
    case("v21-imported-metadata-is-not-joined", "3 joined loads", "the innermost term is an import, no `metadata`",
         [*imported, *two([table("t1")], [table("t2")], [LOOP, *call(apart(), witness("s"))])])
    case("v21-a-sum-on-both-paths-is-not-joined", "3 joined loads", "`plus` of two loads is no term of the two forms",
         [*ONE, *two([table("t1"), addi(8, 8, 16)], [table("t2"), addi(8, 8, 16)],
                     [LOOP, *call(apart(), At("s", ldr(9, 8, 32)))])])

    # Runs: the generic type's accessor on each path; the register of the type is that of the path.
    case("v21-one-accessor-on-each-path", "3 joined loads 5.3",
         "table, offset and type are stated; the register has the metadata of two calls",
         two([*ONE, table("t1")], [*ONE, table("t2")],
             [LOOP, *call(box([TABLES, SLOT], conventionReason="typeNotPassed"), witness("s"))]), was={11: apart()})

    # -------------------------------------------------------------- what is kept of a joined term

    def kept(store, reload):
        return [{"value": "target", "slot": -16, "load": place(reload), "stores": [place(store)]}]

    down, up = subi(SP, SP, 32), addi(SP, SP, 32)
    spill = [str_(9, SP, 16), ldr(9, SP, 16)]
    words = [down, *ONE, *two([table("t1")], [table("t2")],
                              [LOOP, witness("s"), *spill, *call(box([TABLES, SLOT], convention=convention(
                                  kept=kept(9, 10)))), ])]
    words.insert(-1, up)
    case("v21-a-joined-target-through-the-frame", "3 joined loads 5.3 (d)", "the joined target is spilled: `kept`",
         words, was={12: apart()})
    # Runs: one path keeps the target in its frame before the paths meet.
    words = [down, *ONE, *two([table("t1"), witness("s1"), *spill], [table("t2"), witness("s2")],
                              [LOOP, *call(box([TABLES, WITNESSES], convention=convention(kept=kept(6, 7))))])]
    words.insert(-1, up)
    case("v21-a-target-kept-on-one-path-before-the-join", "5.3 (d)",
         "the reload has one address of the two: it is a reload of the pointer on that path", words,
         was={13: apart("targetUnknown", None)})

    # -------------------------------------------------------------- the limit of addresses

    def several(count, row):
        """`count` paths, each with its own load of the table."""
        tests = [cbz(20 + i, f"p{i}") for i in range(count - 1)]
        paths = [word for i in range(count - 1) for word in (At(f"p{i}", ldur(8, 19, -8)), b("go"))]
        return [*ONE, *tests, table("last"), b("go"), *paths, LOOP, *call(row, witness("s"))]

    # The first load is `last`, the lowest address; the others follow it in the order of the words.
    eight = ("last", "valueWitnessTable", -8, [f"p{i}" for i in range(7)])
    case("v21-eight-addresses-of-one-load", "3 joined loads", "the lowest address, and the seven others ascending",
         several(8, box([eight, SLOT], convention=convention())), was={28: apart()})
    case("v21-nine-addresses-of-one-load", "3 joined loads", "a ninth address: nothing is known of the table",
         several(9, apart()))

    # -------------------------------------------------------------- a joined term is nothing to other rules

    def sized(extra, row):
        """The size word of the table is rounded up and taken off SP: a stack block."""
        return [ldr(9, 8, 64), addi(9, 9, 15), 0x927CED29, 0x910003EA, 0xCB09014A, 0x9100015F, *extra,
                *call(row, witness("s"))]

    case("v21-a-block-sized-by-one-load", "5.3 stack size", "the same words with one load of the table: stackSize",
         [*ONE, table("t"), *sized([], box([TABLE, SLOT], convention=convention(stackSize=True)))])
    case("v21-a-block-sized-by-a-joined-load", "3 joined loads 5.3",
         "the size of a joined table is no amount: the convention has no stackSize",
         [*ONE, *two([table("t1")], [table("t2")],
                     [LOOP, *sized([], box([TABLES, SLOT], convention=convention()))])], was={15: apart()})

    # -------------------------------------------------------------- a jump through a joined value

    NOT_READ = {"state": "unknown", "reason": "noTable", "refusal": {"by": "notInternal", "condition": 5}}
    jump = box([TABLES, SLOT], convention=convention(), tailCall=True)
    case("v21-a-jump-through-a-joined-value", "3 joined loads, other entries",
         "a tail call by its loads, as with one address: the BLR in the other block keeps its row",
         [cbz(7, "call"), *ONE, *two([table("t1")], [table("t2")],
                                     [LOOP, witness("s"), mov(2, 19), site(br(9), "br", jump)]),
          At("call", site(blr(0), "blr", NOT_READ)), RET],
         was={10: apart(), 11: None})

    # -------------------------------------------------------------- arm64e

    signed = [images[SIGNED].signed_rebase(("vwt.box", 48), "fn.x6", SLOT_KEY)]
    sign = [subi(17, 19, 8), movk48(17, KEY), autda(8, 17)]

    # The modifier is the slot's address, an ADD of the joined table: no term, so the branch has no `blend` and the
    # pointer is not authenticated as the ABI says (§5.3 (a)), whatever the marks of the tables are.
    def authenticated(name, why, second):
        row = box([TABLES, SLOT], image=SIGNED, conventionReason="slotNotAFunction")
        case(name, "3 joined loads, marks", why,
             [*ONE, *two([table("t1"), *sign], [table("t2"), *second],
                         [LOOP, witness("s"), addi(17, 8, 48), movk48(17, SLOT_KEY), mov(2, 19),
                          site(blraa(9, 17), "blraa", row), RET])],
             edits=signed, image=SIGNED)

    authenticated("v21-marks-on-both-paths-in-arm64e", "an ADD of a joined table gives no modifier", sign)
    authenticated("v21-a-mark-on-one-path-in-arm64e", "one table is not authenticated: the same row", [])

    # -------------------------------------------------------------- no word computes from a joined term

    case("v21-an-offset-added-to-a-joined-table", "3 joined loads", "the ADD gives nothing: the load behind it a word",
         [*ONE, *two([table("t1")], [table("t2")], [LOOP, addi(8, 8, 48), *call(apart(), At("s", ldr(9, 8, 0)))])])
    # LDRSW X10, [X9] ; ADD X10, X9, X10: a relative offset in the joined witness and the place that it leads to.
    case("v21-a-relative-offset-out-of-a-joined-witness", "3 joined loads", "neither the LDRSW nor the ADD gives a term",
         [*ONE, table("t"), *two([witness("s1")], [witness("s2")],
                                 [LOOP, 0xB9800000 | 9 << 5 | 10, 0x8B0A012A, mov(2, 19),
                                  site(blr(10), "blr", apart("targetUnknown", None)), RET])])

    return today
