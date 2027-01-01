"""Hand-made cases of version 19 of the slot calls: ways behind a way (`then`), and a value table that is kept in
the frame over a store through an address that is not known (`likely` under `storesKeepSpills`). Contract §5.5 and
§8.1.

`build` takes the names of cases.py, as the other files do. It returns what version 18 gives instead:
{case: {(function, index): row}}, for the rows that differ. A case that it leaves out reads the same in both
versions. The cases write over `probe` of the calls images.

The metadata of `Box` comes from its accessor and that of `Point` from its address point. The word at offset 48 of
either value table is `fn.x6` (getEnumTagSinglePayload, which takes the metadata in x2), and that at 56 is `fn.x7`
(storeEnumTagSinglePayload, x3)."""


def build(G):
    mov, lo = G["mov"], G["lo"]
    At, site, adrp, bl, blr, b, cbz, cbnz, add, addi, subi, str_, ldr, ldur = (
        G[n] for n in ("At", "site", "adrp", "bl", "blr", "b", "cbz", "cbnz", "add", "addi", "subi", "str_", "ldr",
                       "ldur"))
    RET, SP, PLAIN = G["RET"], G["SP"], G["PLAIN"]
    image = G["IMAGES"][PLAIN]
    start = image.at["probe"]
    today: dict = {}

    def place(index):
        return hex(start + 4 * index)

    def at(name):
        return hex(image.at[name])

    def case(name, rule, why, words, was=None, likely=None):
        """`was`: {index in probe: the row of version 18}."""
        G["case"](name, rule, why, {"probe": words}, [], image=PLAIN)
        if likely:
            G["CASES"][-1]["likely"] = likely
        if was:
            today[name] = {("probe", index): row for index, row in was.items()}

    def apart(by="noSibling", load="t"):
        """A row that stays unknown because the ways differ."""
        return {"state": "unknown", "reason": "untracked",
                "refusal": {"by": by, **({} if load is None else {"at": load})}}

    # -------------------------------------------------------------- what a value witness row states

    FROM_BOX = {"root": "result", "function": at("acc.Box"), "loads": []}
    FROM_POINT = {"root": "address", "address": at("Point.a"), "loads": []}
    ROLE = "getEnumTagSinglePayload"
    LOADS = [("vwt", "valueWitnessTable", -8), ("t", "slot", 48)]

    def convention(source):
        return {"role": ROLE, "origin": "metadata", "register": 2, "kept": [], "metadataFrom": source}

    def way(index, kind, then=()):
        """The way whose block ends at `index` and that brings the metadata of `Box` or of `Point`. `then`: the last
        words of the ways that it took the place of."""
        own = ({"base": at("Box"), "exact": True, "closed": False, "openReason": "runtimeTable",
                "convention": convention(FROM_BOX)} if kind == "Box" else
               {"base": at("Point"), "exact": True, "closed": True, "convention": convention(FROM_POINT)})
        return {"at": place(index), **own, **({"then": [place(i) for i in then]} if then else {})}

    def two_types(*ways):
        """The proven row of ways of which some bring `Box` and some `Point`. `ways`: in the order of the document."""
        return {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": ["fn.x6"],
                "loads": LOADS, "closed": False, "openReason": "runtimeTable", "baseReason": "waysDiffer",
                "conventionReason": "waysDiffer", "role": ROLE, "ways": [way(*w) for w in ways]}

    box = [bl("acc.Box"), mov(19, 0)]  # x19: the metadata of Box
    point = [adrp(19, "Point.a"), lo(19, 19, "Point.a")]  # x19: that of Point

    def labelled(name, words):
        return [At(name, words[0]), *words[1:]]

    def shared(row):
        """The words that all ways run: the table of the metadata in x19, its witness, and the call."""
        return [At("vwt", ldur(8, 19, -8)), At("t", ldr(9, 8, 48)), mov(2, 19), site(blr(9), "blr", row), RET]

    def behind(name, why, head, ways):
        """A case that version 19 proves: `head` are the words in front of the shared ones."""
        index = len(head) + 3
        case(name, "A", why, [*head, *shared(two_types(*ways))], was={index: apart()})

    # -------------------------------------------------------------- §5.5, ways behind a way

    # Runs: Box by the first way, or Box or Point through `mid`; each calls the witness of its own type.
    behind("v19-ways-behind-a-way", "one way is proven by itself, the other is a block with two ways that are proven",
           [cbz(0, "b"), *box, b("vwt"), At("b", cbz(1, "c")), *box, b("mid"), *labelled("c", point),
            At("mid", b("vwt"))],
           [(3, "Box"), (7, "Box", [10]), (9, "Point", [10])])

    # Runs: one of four paths, Point on that through D and Box on the others.
    behind("v19-ways-behind-ways-behind-a-way", "three levels: a way behind a way behind the shared block",
           [cbz(0, "b"), *box, b("vwt"), At("b", cbz(1, "d")), *box, b("mid1"), At("d", cbz(2, "e")), *point,
            b("mid2"), *labelled("e", box), b("mid2"), At("mid2", b("mid1")), At("mid1", b("vwt"))],
           [(3, "Box"), (7, "Box", [16]), (11, "Point", [15, 16]), (14, "Box", [15, 16])])

    # Runs: the block that sets Box goes to `m1` or `m2` as x2 says; the other two paths bring Point.
    behind("v19-one-block-into-two-ways", "one block branches to two ways: two entries with one `at`, by `then`",
           [cbz(0, "y"), cbz(1, "z"), *box, cbz(2, "m2"), At("m1", b("vwt")), *labelled("y", point), b("m1"),
            *labelled("z", point), b("m2"), At("m2", b("vwt"))],
           [(4, "Box", [5]), (4, "Box", [12]), (8, "Point", [5]), (11, "Point", [12])])

    # Runs: Box goes straight into the shared block or by way of `w`, as x1 says; Point always goes by way of `w`.
    head = [cbz(0, "y"), *box, cbz(1, "w")]
    row = two_types((3, "Box"), (3, "Box", [9]), (12, "Point", [9]))
    case("v19-one-block-into-a-way-and-past-it", "A",
         "one block falls into the shared block and branches to a way of it: the entry without `then` stands first",
         [*head, *shared(row), At("w", b("vwt")), *labelled("y", point), b("w")], was={7: apart()})

    # Runs: the block that sets Box goes to `w1` at once, or by `v` and `w2`, as x2 says. The entry through `v`
    # stands first although it is the longer one: its first word is the lower address.
    behind("v19-one-block-into-ways-of-two-depths",
           "two entries with one `at` and lists of different length: the words decide, not the length",
           [cbz(0, "y"), cbz(1, "z"), cbz(3, "u"), *box, cbz(2, "w1"), At("v", b("w2")), *labelled("y", point),
            b("v"), *labelled("z", point), b("w2"), *labelled("u", point), b("w1"), At("w2", b("vwt")),
            At("w1", b("vwt"))],
           [(5, "Box", [6, 16]), (5, "Box", [17]), (9, "Point", [6, 16]), (12, "Point", [16]), (15, "Point", [17])])

    # Runs: on the last path x19 is a sum of two arguments, and the code calls through whatever stands there.
    case("v19-way-behind-a-way-loses-the-table", "A", "a way behind a way has no table: the row stays",
         [cbz(0, "b"), *box, b("vwt"), At("b", cbz(1, "c")), *box, b("mid"), At("c", add(19, 0, 1)),
          At("mid", b("vwt")), *shared(apart())])

    def own(offset, kind):
        """A way that loads its witness itself, at `offset`, from the metadata of `Box`."""
        return [bl("acc.Box"), mov(2 if offset == 48 else 3, 0), ldur(8, 0, -8), ldr(9, 8, offset), b(kind)]

    # Runs: getEnumTagSinglePayload on two paths and storeEnumTagSinglePayload on the third.
    case("v19-way-behind-a-way-with-another-offset", "A",
         "a way behind a way calls the witness at 56 where the others call that at 48: the row stays",
         [cbz(0, "b"), *own(48, "go"), At("b", cbz(1, "c")), *own(48, "mid"), *labelled("c", own(56, "mid")),
          At("mid", b("go")), At("go", site(blr(9), "blr", apart("targetUnknown", None))), RET])

    # Runs: `w` is entered with Box or Point and may go round; the value in x19 stays what it was.
    case("v19-loop-behind-a-way", "A",
         "a way is a block that branches to itself: going back from it comes to a block of the chain, the row stays",
         [cbz(0, "b"), *box, b("vwt"), At("b", cbz(1, "c")), *box, b("w"), *labelled("c", point), b("w"),
          At("w", cbnz(2, "w")), *shared(apart())])

    # Runs: on the second path x19 is a sum of two arguments.
    case("v19-way-goes-back-to-the-first-block", "A",
         "going back from a way passes blocks with one way in up to the first block: the row stays",
         [cbz(0, "other"), *box, b("vwt"), At("other", add(19, 0, 1)), cbz(3, "out"), b("vwt"), *shared(apart()),
          At("out", RET)])

    def many(name, direct, inner, why):
        """`direct` ways with Box into the shared block, and one into it from `mid`, which has `inner` ways: all
        bring Point but the last."""
        head = [*box, *[cbz(1 + i, "vwt") for i in range(direct)], *point,
                *[cbz(10 + i, "mid") for i in range(inner - 1)], *box, At("mid", b("vwt"))]
        mid = len(head) - 1
        if direct + inner > 16:
            case(name, "A", why, [*head, *shared(apart())])
            return
        behind(name, why, head,
               [*[(2 + i, "Box") for i in range(direct)],
                *[(i, "Point", [mid]) for i in range(direct + 4, direct + inner + 3)],
                (mid - 1, "Box", [mid])])

    # Runs: any of the paths, each with the type that it set last.
    many("v19-sixteen-ways-in-all", 8, 8, "9 ways at one meeting place and 8 at the other: 16 in all are read")
    many("v19-seventeen-ways-in-all", 8, 9, "9 ways at each meeting place, 17 in all: the row stays")

    def chain(name, front, why):
        """A way of the shared block that stands `front` blocks behind the meeting place `mid`."""
        head = [cbz(0, "b"), *box, b("vwt"), At("b", cbz(1, "c")), *box, b("mid"), *labelled("c", point), b("mid"),
                At("mid", cbz(2, "out")), *[cbz(3 + i, "out") for i in range(front - 2)], b("vwt")]
        last = len(head) - 1
        tail = [At("out", RET)]
        if front + 1 > 12:
            case(name, "A", why, [*head, *shared(apart()), *tail])
            return
        row = two_types((3, "Box"), (7, "Box", [last]), (10, "Point", [last]))
        case(name, "A", why, [*head, *shared(row), *tail], was={len(head) + 3: apart()})

    # Runs: Box or Point through `mid` and the tests, or Box by the first way; a test that holds leaves.
    chain("v19-chain-of-twelve-blocks", 11, "the longer chain has 12 blocks; `then` names the replaced way alone")
    chain("v19-chain-of-thirteen-blocks", 12, "the longer chain has 13 blocks: the row stays")

    # Runs: on the last path the witness is the first word of what x1 points to.
    case("v19-way-with-an-untyped-table", "A",
         "a way behind a way calls a word of an argument, which is no reason to go further back: the row stays",
         [cbz(0, "b"), *own(48, "go"), At("b", cbz(1, "c")), *own(48, "mid"), At("c", ldr(9, 1, 0)),
          At("mid", b("go")), At("go", site(blr(9), "blr", apart("targetUnknown", None))), RET])

    # Runs: Point by the first way, Box through `w`, which sets it whatever came in.
    case("v19-proven-way-is-not-split", "A",
         "a way that is proven by itself is a meeting place too: it stays one way",
         [cbz(0, "b"), *point, b("vwt"), At("b", cbz(1, "c")), *point, b("w"), *labelled("c", box), b("w"),
          At("w", box[0]), box[1], b("vwt"), *shared(two_types((3, "Point"), (13, "Box")))])

    # -------------------------------------------------------------- §8.1, storesKeepSpills

    down, up = subi(SP, SP, 96), addi(SP, SP, 96)
    # The address of a buffer at sp+8 goes out. The spilled table at sp+64 is 56 bytes above it.
    out = [addi(0, SP, 8), bl("stub.retain")]
    table = [bl("acc.Box"), At("vwt", ldur(8, 0, -8)), str_(8, SP, 64)]
    again = [ldr(8, SP, 64), At("t", ldr(9, 8, 48))]

    def kept(words, assumption="storesKeepSpills"):
        """The unknown row of `words`, with the `likely` of the table of Box that was loaded at `vwt`."""
        found = {label: i for i, (label, _, _) in enumerate(G["walk"](words)) if label}
        loads = [{"address": place(found["vwt"]), "kind": "valueWitnessTable", "offset": -8},
                 {"address": place(found["t"]), "kind": "slot", "offset": 48}]
        return {**apart(), "likely": {
            "assumption": assumption, "state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48,
            "targets": [at("fn.x6")], "base": at("Box"), "exact": True, "closed": False,
            "openReason": "runtimeTable", "loads": loads, "conventionReason": "typeNotPassed"}}

    def stored(name, why, front, likely=None, rule="C", assumption="storesKeepSpills", differs=True):
        """`front`: the words from the entry to the reload of the table. Without `likely` the row stays bare."""
        def words(row):
            return [*front, *again, site(blr(9), "blr", row), up, RET]
        row = kept(words(apart()), assumption) if likely else apart()
        index = len(front) + len(again)
        case(name, rule, why, words(row), likely=likely, was={index: apart()} if likely and differs else None)

    def over(*words):
        """The buffer goes out, the table is spilled, and `words` stand between that and its reload."""
        return [down, *out, *table, *words]

    # Runs: the store writes into self, which is no part of this frame; the table of Box is called.
    stored("v19-kept-table-over-a-store", "STR through x20, an argument", over(str_(1, 20, 8)), "right")
    stored("v19-kept-table-over-a-store-of-a-pair", "STP through x20", over(0xA9010A81),  # stp x1, x2, [x20, #16]
           "right")
    stored("v19-kept-table-over-a-store-of-a-vector", "STR of a Q register through x20",
           over(0x3D800A80), "right")  # str q0, [x20, #32]
    stored("v19-kept-table-over-a-store-that-writes-its-base-back", "pre-indexed STR through x20",
           over(0xF8008E81), "right")  # str x1, [x20, #8]!
    stored("v19-kept-table-over-an-atomic", "LDADD through x20 loads and stores: it is a store here",
           over(0xF8210282), "right")  # ldadd x1, x2, [x20]

    # Runs: x20 is not known to be small, so the store may reach the slot; with an offset in bounds it does not.
    stored("v19-store-through-sp-at-a-register", "the base is SP: the slot is forgotten",
           over(0xF8346BE1))  # str x1, [sp, x20]
    stored("v19-store-through-x29-at-a-register", "the base is x29: the slot is forgotten",
           over(0xF8346BA1))  # str x1, [x29, x20]

    # Runs: x0 is sp+32 on one path and self on the other; neither store reaches sp+64, so the table of Box is called.
    stored("v19-store-through-an-address-without-its-number",
           "x0 holds a frame address on one way and an argument on the other: the slot is forgotten",
           over(addi(0, SP, 32), cbz(1, "in"), mov(0, 20), At("in", str_(1, 0, 0))))

    # Runs: x9 is whatever the accessor left and x10 is sp+8; the store goes where their sum says.
    stored("v19-store-at-a-register-that-holds-a-frame-address",
           "the offset register holds an address of the frame: the slot is forgotten",
           over(addi(10, SP, 8), 0xF82A6920))  # str x0, [x9, x10]

    # Runs: x10 is the address of the slot, read back from self, and the table of Point is stored through it. The
    # code then calls the witness of Point: the `likely` names that of Box, which is wrong.
    stored("v19-store-through-an-address-read-back",
           "the address of the slot goes into an object, comes back and is stored through",
           over(addi(9, SP, 64), str_(9, 20, 0), ldr(10, 20, 0), adrp(11, "Point.a"), lo(11, 11, "Point.a"),
                ldur(12, 11, -8), str_(12, 10, 0)), "wrong", rule="C wrong")

    # Runs: neither the callee nor the store into self touches the slot; the table of Box is called.
    stored("v19-kept-table-over-a-store-and-a-call", "a call and then a store stand between: one `likely`",
           [down, *table, *out, str_(1, 20, 0)], "right")
    # Runs: as above, but the store stands before the table is spilled and loses nothing of it.
    stored("v19-kept-table-over-a-call-alone", "only a call stands between: the `likely` is of the calls alone",
           [down, str_(1, 20, 0), *table, *out], "right", assumption="calleeKeepsSpills", differs=False)

    return today
