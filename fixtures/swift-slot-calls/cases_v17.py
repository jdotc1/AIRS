"""Hand-made cases of version 17 of the slot calls: a target and `x20` from two single loads (§5.4), and a value
witness call that is read in the words alone, on what the last call left in `x0` (§4).

cases.py loads this file and passes its own names to `build`. The cases write over `probe` of the calls images."""


def build(G):
    mov = G["mov"]
    At, site, bl, blr, cbz, cbnz, add, str_, ldr, ldur = (
        G[n] for n in ("At", "site", "bl", "blr", "cbz", "cbnz", "add", "str_", "ldr", "ldur"))
    RET, PLAIN, SP = G["RET"], G["PLAIN"], G["SP"]
    restore = ldr(20, SP, 0)  # the epilogue that gives x20 back
    start = G["IMAGES"][PLAIN].at["probe"]

    def case(name, rule, why, words):
        G["case"](name, rule, why, {"probe": words}, image=PLAIN)

    def place(index):
        return hex(start + 4 * index)

    # -------------------------------------------------------------- two single loads

    def pair(at):
        """The row of a loaded pair whose base nothing is known of; `at`: the index of the load of `x20`."""
        return {"state": "function", "call": "swift", "context": "x20", "pair": "loaded",
                "contextSource": {"at": place(at), "offset": 8}, "contextSourceReason": "baseUnknown"}

    def apart(by="noSibling", at="p"):
        return {"state": "unknown", "reason": "untracked", "refusal": {"by": by, "at": at}}

    base = add(9, 0, 1)  # a sum of two arguments: nothing is known of it
    p, q = At("p", ldr(19, 9)), At("q", ldr(20, 9, 8))
    case("v17-two-loads-of-a-pair", "5.4 loaded", "the target and then x20, side by side from one base",
         [base, p, q, site(blr(19), "blr", pair(2)), restore, RET])
    case("v17-two-loads-context-first", "5.4 loaded", "x20 is loaded before the target",
         [base, q, p, site(blr(19), "blr", pair(1)), restore, RET])
    case("v17-two-loads-behind-a-test", "5.4 loaded", "a CBZ of the target stands between",
         [base, p, cbz(19, "out"), q, site(blr(19), "blr", pair(3)), restore, At("out", RET)])
    case("v17-test-that-leads-round-the-second-load", "5.4 loaded",
         "the CBZ tests a third register and its way comes to the same call with x20 from elsewhere",
         [mov(20, 3), base, p, cbz(2, "go"), q, At("go", site(blr(19), "blr", apart())), RET])
    case("v17-store-between-the-loads", "5.4 loaded", "the store can be to the second word",
         [base, p, str_(1, 2), q, site(blr(19), "blr", apart()), RET])
    case("v17-call-between-the-loads", "5.4 loaded", "the call can write the second word",
         [add(22, 0, 1), At("p", ldr(19, 22)), bl("stub.retain"), ldr(20, 22, 8), site(blr(19), "blr", apart()), RET])
    case("v17-base-written-between-the-loads", "5.4 loaded", "the second word is of another base",
         [base, p, add(9, 9, 2), q, site(blr(19), "blr", apart()), RET])
    case("v17-second-load-entered-another-way", "5.4 loaded", "a way comes to the load of x20 without the first load",
         [add(22, 0, 1), At("p", ldr(19, 22)), At("q", ldr(20, 22, 8)), site(blr(19), "blr", apart()),
          cbnz(0, "q"), RET])
    case("v17-words-16-apart", "5.4 loaded", "the second word is not the next one",
         [base, p, ldr(20, 9, 16), site(blr(19), "blr", apart()), RET])
    case("v17-x20-written-behind-the-pair", "5.4 loaded", "x20 holds an argument at the call",
         [base, p, q, mov(20, 3), site(blr(19), "blr", apart()), RET])
    # -------------------------------------------------------------- a loaded pair whose context is used again

    ldp = G["ldp"]
    retain = [mov(0, 20), bl("stub.retain")]
    case("v17-pair-with-x20-used-again", "5.4 loaded", "the word in x20 is also passed in x0: it is still the second word",
         [base, p, q, site(blr(19), "blr", {**pair(2), "contextAlsoRead": True}), mov(0, 20), restore, RET])
    case("v17-pair-retained-before-the-call", "5.4 loaded", "x19 and x20 keep the two words over the call",
         [base, p, q, *retain, site(blr(19), "blr", {**pair(2), "contextAlsoRead": True}), restore, RET])
    case("v17-ldp-pair-retained-before-the-call", "5.4 loaded", "one load of two registers, the same line",
         [base, At("p", ldp(19, 20, 9)), *retain, site(blr(19), "blr", {**pair(1), "contextAlsoRead": True}), restore, RET])
    case("v17-first-word-in-a-register-that-a-call-forgets", "5.4 loaded", "x8 is nothing known behind the call",
         [base, ldr(8, 9), ldr(20, 9, 8), *retain, site(blr(8), "blr", {
             "state": "unknown", "reason": "untracked", "refusal": {"by": "targetUnknown"}}), restore, RET])
    case("v17-retained-word-16-apart", "5.4 loaded", "x20 holds the word 16 behind the target",
         [base, p, ldr(20, 9, 16), *retain, site(blr(19), "blr", apart()), restore, RET])
    case("v17-words-of-two-bases", "5.4 loaded", "the same offsets from another base",
         [add(22, 0, 1), add(23, 0, 2), At("p", ldr(19, 22)), ldr(20, 23, 8), *retain,
          site(blr(19), "blr", apart()), restore, RET])
    case("v17-receiver-from-the-word-in-front", "5.4 loaded", "x20 is the word in front of the target, not behind it",
         [add(22, 0, 1), At("p", ldr(19, 22, 8)), ldr(20, 22, 0), site(blr(19), "blr", apart()), restore, RET])
    case("v17-two-second-words-at-a-join", "5.4 loaded", "one way loads the next word, the other the one behind",
         [base, p, cbz(2, "other"), q, G["b"]("go"), At("other", ldr(20, 9, 16)),
          At("go", site(blr(19), "blr", apart())), restore, RET])

    # -------------------------------------------------------------- the words of a witness call

    def witness(offset, role, source, **reason):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": offset,
                "role": role, "metadataFrom": {"root": "result", "loads": [], **source}, **reason}

    def retained(at):
        return {"at": place(at), "symbol": "swift_retain"}

    alone = {"state": "unknown", "reason": "untracked", "refusal": {"by": "noSibling", "at": "t"}}

    def destroy(register, row, offset=8, back=-8):
        """The call of the word at `offset` of the table in front of x0, with x0 in x`register` too."""
        return [mov(register, 0), ldur(8, 0, back), At("t", ldr(9, 8, offset)), site(blr(9), "blr", row)]

    call = bl("stub.retain")  # a call of which nothing is said of x0
    for offset, role, register in ((8, "destroy", 1), (16, "initializeWithCopy", 2),
                                   (48, "getEnumTagSinglePayload", 2), (56, "storeEnumTagSinglePayload", 3)):
        case(f"v17-words-witness-at-{offset}", "4 words", "the result is in the register of the role",
             [call, *destroy(register, witness(offset, role, retained(0)), offset), RET])
    case("v17-words-witness-after-a-blr", "4 words", "nothing says what was called",
         [site(blr(19), "blr", {"state": "unknown", "reason": "untracked", "refusal": {"by": "targetUnknown"}}),
          *destroy(1, witness(8, "destroy", {"at": place(0)}, metadataFromReason="calleeUnknown")), RET])
    case("v17-words-result-in-another-register", "4 words", "x2 takes no metadata of a destroy",
         [call, *destroy(2, alone), RET])
    case("v17-words-copy-made-before-the-call", "4 words", "x1 holds what x0 held before the call",
         [mov(1, 0), call, ldur(8, 0, -8), At("t", ldr(9, 8, 8)), site(blr(9), "blr", alone), RET])
    case("v17-words-call-between", "4 words", "the word at -8 is of the result of an older call",
         [call, mov(19, 0), call, ldur(8, 19, -8), At("t", ldr(9, 8, 8)), mov(1, 19), site(blr(9), "blr", alone), RET])
    case("v17-words-another-offset-in-front", "4 words", "the word at -16 is no table",
         [call, *destroy(1, alone, back=-16), RET])
    case("v17-words-way-into-the-middle", "4 words", "a branch leads behind the copy of the result",
         [call, cbz(2, "mid"), mov(1, 0), At("mid", ldur(8, 0, -8)), At("t", ldr(9, 8, 8)),
          site(blr(9), "blr", alone), RET])
