"""Hand-made cases of version 20 of the slot calls: an async return behind a conditional branch, and the sum of an
`ADRP` and an `ADD` only where the page reaches the `ADD`; with them a word that leads into a function, which is read
as before. Contract §3.

`build` takes the names of cases.py, as the other files do. It returns what version 19 gives instead:
{case: {(function, index): row}}, for the rows that differ. A case that it leaves out reads the same in both
versions. The cases write over `probe` of the calls images.

Each function has a `BR` whose row is the matter, and a `BLR` in a block of its own that no path to the `BR` passes:
its row says whether the function has another entry."""

FRAME_MARK = 0xB24403BD  # ORR X29, X29, #0x1000000000000000
CMP = 0xF100005F  # CMP X2, #0
BRK = 0xD4200000


def build(G):
    At, site, adrp, bl, blr, br, braa, b, cbz, cbnz, mov, add, addi, subi, str_, ldr, ldp, lo, movk48 = (
        G[n] for n in ("At", "site", "adrp", "bl", "blr", "br", "braa", "b", "cbz", "cbnz", "mov", "add", "addi",
                       "subi", "str_", "ldr", "ldp", "lo", "movk48"))
    ldr_post, conditional = G["ldr_post"], G["conditional"]
    RET, SP, PLAIN, SIGNED = G["RET"], G["SP"], G["PLAIN"], G["SIGNED"]
    unknown, other_entry = G["unknown"], G["other_entry"]
    images = G["IMAGES"]
    calls = images[PLAIN]
    today: dict = {}

    def bne(target):
        return lambda pc, at: conditional(0x54000000, 1, at[target], pc)

    def case(name, rule, why, words, was=None, edits=(), image=PLAIN, **other):
        """`was`: {index in probe: the row of version 19}. `other`: words written over further functions."""
        G["case"](name, rule, why, {"probe": words, **other}, list(edits), image=image)
        if was:
            today[name] = {("probe", index): row for index, row in was.items()}

    def sites(words):
        return [i for i, (_, _, found) in enumerate(G["walk"](words)) if found]

    def every_open(words):
        return {i: other_entry() for i in sites(words)}

    NOT_READ = {"state": "unknown", "reason": "noTable",  # the BLR of x0, an argument: nothing calls `probe`
                "refusal": {"by": "notInternal", "condition": 5}}

    # -------------------------------------------------------------- §3, async returns

    RETURNED = {"state": "notSlot", "reason": "asyncReturn", "tailCall": True, "loads": [("l", "slot", 8)]}
    JUMP = unknown("untypedTable", [("l", "slot", 8)], tailCall=True)  # a tail call by its load
    load = At("l", ldr(1, 22, 8))

    def returning(name, why, middle, row, opened=False, image=PLAIN, word=br(1), form="br", was=None, edits=(),
                  rule="3 async returns", **other):
        """`middle`: the words from the load of the return address to the jump. `opened`: the function has another
        entry, so no row is read."""
        jump = other_entry() if opened else row
        words = [FRAME_MARK, cbz(7, "call"), *middle, site(word, form, jump),
                 At("call", site(blr(0), "blr", other_entry() if opened else NOT_READ)), RET, At("fail", BRK)]
        if was is True:
            was = every_open(words)
        elif was:
            was = {sites(words)[0]: was}
        case(name, rule, why, words, was=was, edits=edits, image=image, **other)

    def leads(index):
        return [calls.rebase("spare", ("probe", 4 * index))]

    # Runs: x22+8 is loaded, x2 is tested, and the function returns through the loaded address. A slot of data leads
    # to the BRK, so only the async return keeps the function without another entry.
    returning("v20-async-return-behind-a-test", "a CMP and a B.NE stand between the load and the jump",
              [load, CMP, bne("fail")], RETURNED, was=True, edits=leads(8))
    # Runs: as above, with a second test of x3 behind the first.
    returning("v20-async-return-behind-two-tests", "two conditional branches in a row",
              [load, CMP, bne("fail"), cbnz(3, "fail")], RETURNED, was=True, edits=leads(9))

    # Runs: as the first, but when x3 is 0 the jump is reached at once; both ways jump through the loaded address.
    # Version 23 follows both.
    returning("v20-async-return-with-a-second-branch-to-the-jump",
              "the block of the jump is also the target of another branch: there are two stretches",
              [load, cbz(3, "later"), CMP, bne("fail"), At("later", CMP)], RETURNED, was=JUMP)

    # Runs: as the first; a slot of data holds the address of the word behind the B.NE, where a jump can then land.
    returning("v20-no-async-return-with-a-slot-of-the-later-block",
              "a pointer slot states the first word of the block behind the B.NE",
              [load, CMP, bne("fail")], JUMP, opened=True, edits=leads(5))
    # Runs: as above; another function forms that address.
    returning("v20-no-async-return-with-an-address-of-the-later-block",
              "ADRP with ADD states the first word of the block behind the B.NE",
              [load, CMP, bne("fail")], JUMP, opened=True,
              jumper=[adrp(9, "probe"), lo(9, 9, "probe", 4 * 5), RET])

    # Runs: x22 is replaced by x0 behind the load, in front of the test: the context is another at the jump.
    returning("v20-no-async-return-with-x22-written-in-front-of-the-test",
              "x22 is written between the load and the B.NE", [load, mov(22, 0), CMP, bne("fail")], JUMP)

    # Runs: as the first, signed: the modifier with the constant of a resume address is made in front of the test.
    returning("v20-async-return-in-arm64e-signed-in-front-of-the-test",
              "MOVK of the modifier stands in the block in front of the jump", [load, movk48(16, 0xD707), CMP,
                                                                              bne("fail")],
              RETURNED, image=SIGNED, word=braa(1, 16), form="braa", was=JUMP)

    # Runs: as the first; the load takes x9 with it.
    returning("v20-async-return-by-a-pair-behind-a-test", "the load is one half of an LDP",
              [At("l", ldp(1, 9, 22, 8)), CMP, bne("fail")], RETURNED, was=JUMP)
    # Runs: the B.NE goes to the next word either way, so every run reaches the jump from it.
    returning("v20-async-return-behind-a-branch-to-the-next-word",
              "a conditional branch whose target is the next word: one word with an edge, the stretch goes on",
              [load, CMP, bne("next"), At("next", CMP)], RETURNED, was=JUMP)

    # -------------------------------------------------------------- §3, where a page goes

    # The offset into the page of `probe` that gives the word at index 1, and that which gives its start.
    INSIDE, START = 4, 0

    def sum_of(d, n, plus=INSIDE):
        """ADD Xd, Xn, #imm: with the page of `probe` in Xn, the address `probe` + `plus`."""
        return lo(d, n, "probe", plus)

    unrelated = sum_of(12, 11)  # x11 belongs to nothing here

    def page(name, why, words, stated, tail=(), base=2, call=NOT_READ):
        """`words`: in front of a jump through the word at 8 of x`base`. It is a tail call only in a function that is
        closed inside. `stated`: the sum is an address, so no row is read; else version 19 gave `other_entry`, which
        paired any ADRP with any ADD. `tail`: words behind the BLR's block. `call`: the row of the BLR."""
        opened = other_entry()
        all_words = [cbz(7, "call"), *words, At("l", ldr(1, base, 8)),
                     site(br(1), "br", opened if stated else JUMP),
                     At("call", tail[0] if tail and not isinstance(tail[0], At) else 0xD503201F),
                     site(blr(0), "blr", opened if stated else call), RET, *tail[1:]]
        case(name, "3 closed inside", why, all_words, was=None if stated else every_open(all_words))

    # Since v24 a register that holds a page at the BR loses it (§3), so the cases whose page is to stay known write
    # it over in front of the jump.
    gone = mov(9, 31)

    # Runs: x9 holds the page and is not used; x12 is the sum of x11 and a number.
    page("v20-page-and-an-unrelated-add", "the page does not reach the ADD whose sum with it lies inside",
         [adrp(9, "probe"), unrelated, gone], False)
    # Runs: the page is copied to x10, and x12 becomes the address of the second word of the function.
    page("v20-page-through-a-register-move", "MOV X10, X9 hands the page to the ADD",
         [adrp(9, "probe"), mov(10, 9), sum_of(12, 10)], True)
    # Runs: the page goes along the B into x19, the call keeps x19, and the ADD makes the address inside.
    page("v20-page-over-a-branch-and-a-call", "a B and then a BL keep the page in x19",
         [mov(21, 2), adrp(19, "probe"), b("on"), At("on", bl("stub.retain")), sum_of(12, 19), mov(19, 0)], True,
         base=21)
    # Runs: the page is stored to the frame, from where anything can take it.
    page("v20-page-stored-to-the-frame", "STR of the page: every ADD of the function counts",
         [subi(SP, SP, 16), adrp(9, "probe"), str_(9, SP), addi(SP, SP, 16), unrelated], True)
    # Runs: the callee gets the page as its first argument.
    page("v20-page-in-x0-at-a-call", "a BL gets the page: every ADD counts",
         [mov(19, 2), adrp(0, "probe"), bl("stub.retain"), unrelated], True, base=19)
    # Runs: x9 is replaced by x3 before the ADD, which adds to x3.
    page("v20-page-overwritten-before-the-add", "the register holds the page no more at the ADD",
         [adrp(9, "probe"), mov(9, 3), sum_of(10, 9)], False)

    # Runs: x9 is the page of `probe` on one path and that of `spare` on the other; one ADD adds to either.
    spare_page = adrp(9, "spare")
    page("v20-two-pages-into-one-add-first-inside", "both sums count: that of the first path lies inside",
         [cbz(3, "second"), adrp(9, "probe"), b("meet"), At("second", spare_page), At("meet", sum_of(10, 9))], True)
    page("v20-two-pages-into-one-add-second-inside", "both sums count: that of the second path lies inside",
         [cbz(3, "second"), spare_page, b("meet"), At("second", adrp(9, "probe")), At("meet", sum_of(10, 9))], True)

    # Runs: x10 is the page plus 4096; x12 is a sum of x11.
    page("v20-page-read-by-a-shifted-add", "ADD with LSL #12 reads the page: it is lost sight of",
         [adrp(9, "probe"), 0x91400000 | 1 << 10 | 9 << 5 | 10, unrelated], True)
    # Runs: x10 is the page plus x3.
    page("v20-page-read-by-an-add-of-a-register", "ADD X10, X9, X3 reads the page: it is lost sight of",
         [adrp(9, "probe"), add(10, 9, 3), unrelated], True)
    # Runs: x10 is the word at the page, and x9 moves on by 8.
    page("v20-page-as-a-base-with-writeback", "LDR X10, [X9], #8 moves the page: it is lost sight of",
         [adrp(9, "probe"), ldr_post(10, 9, 8), unrelated], True)
    # Runs: an outlined function leaves x9 as it was, and the ADD makes the address inside.
    page("v20-page-in-x9-over-a-call", "a BL writes x30 alone here: the page reaches the ADD behind it",
         [mov(19, 2), adrp(9, "probe"), bl("stub.retain"), sum_of(10, 9)], True, base=19)
    # Runs: the top 16 bits of the page are replaced in x9; the rest of it stays.
    page("v20-page-kept-in-part-by-movk", "MOVK keeps bits of the register, so it reads it: the page is lost sight of",
         [adrp(9, "probe"), movk48(9, 0x1234), unrelated], True)
    # Runs: x8 still holds the page where the function jumps away; the ADD in the other block adds to x11.
    page("v20-page-in-x8-at-the-jump", "a BR that is no table jump leaves with the page in x8",
         [adrp(8, "probe")], True, tail=(unrelated,))
    # Runs: when x5 is 0 the function returns the page in x8.
    page("v20-page-in-x8-at-a-return", "a RET leaves with the page in x8",
         [cbz(5, "out")], True, tail=(unrelated, At("out", adrp(8, "probe")), RET))

    # Runs: x10 is the address of the function itself, which a computed jump can add to.
    page("v20-add-gives-the-own-start", "the page reaches an ADD that gives the start: not closed inside",
         [adrp(9, "probe"), sum_of(10, 9, START)], True)
    # Runs: x9 holds the page and is not used; x12 is a sum of x11. Since v24 the conditions of §5.2, too, take a page
    # only to the ADDs that it reaches: no code gives the start.
    page("v20-unrelated-add-whose-sum-is-the-start", "the page does not reach the ADD: no value of the start",
         [adrp(9, "probe"), sum_of(12, 11, START), gone], False)

    # Runs: a hint to the cache, which changes no register; it is no load.
    page("v20-page-under-a-prefetch", "PRFM PLDL1KEEP, [X9] is no load: the page is lost sight of",
         [adrp(9, "probe"), 0xF9800120, unrelated], True)
    # Runs: x17 is signed with x16 and holds the page no more.
    page("v20-page-in-x17-at-a-signing-hint", "PACIA1716 reads x17: the page is lost sight of",
         [adrp(17, "probe"), 0xD503211F, unrelated], True)
    # Runs: x10 is the word at the page, loaded in order.
    page("v20-page-under-an-ordered-load", "LDAR X10, [X9] has the page only as its base, with the offset 0",
         [adrp(9, "probe"), 0xC8DFFD2A, unrelated, gone], False)
    # Runs: the cache line of the page is cleaned.
    page("v20-page-in-a-cache-word", "DC CVAU, X9 reads the page: it is lost sight of",
         [adrp(9, "probe"), 0xD50B7B29, unrelated], True)

    # -------------------------------------------------------------- §3, words that lead in

    # Runs: a function that the caller gave in x1. The word of data is a distance from the start of the image, and no
    # distance from its own place leads into `probe`.
    words = [cbz(7, "call"), site(br(1), "br", other_entry()), At("call", site(blr(0), "blr", other_entry())), RET]
    case("v20-word-that-leads-in-from-the-image-base", "3 jumps with a whole target",
         "a word that leads inside only from imageBase is still another entry", words,
         edits=[calls.u32("plain.word", calls.offset(("probe", 8)))])

    return today
