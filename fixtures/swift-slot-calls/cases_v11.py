"""Hand-made cases of version 11 of the slot calls: a BR with a whole target is a tail call. Each case is one function
with a BLR in a block of its own, whose row says whether the function has another entry. The negative cases stand first.

cases.py loads this file and passes its own names to `build`."""

# AUTIBSP, EOR X16, X30, X30, LSL #1, TBZ X16, #62 and BRK #0xC471
CHECK = (0xD50323FF, 0xCA1E07D0, 0xB6F00050, 0xD4388E20)
FRAME_MARK = 0xB24403BD


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, ldrsw, str_, br, blr, mov, adr, adrp, addi, subi, add, cbz, b, RET = (G[n] for n in (
        "ldr", "ldrsw", "str_", "br", "blr", "mov", "adr", "adrp", "addi", "subi", "add", "cbz", "b", "RET"))
    PLAIN, SIGNED = G["PLAIN"], G["SIGNED"]
    calls = G["IMAGES"][PLAIN]
    SP = 31
    OPEN = {"state": "unknown", "reason": "otherEntry"}
    READ = {"state": "unknown", "reason": "noTable"}
    TAIL = {**READ, "tailCall": True}
    LOADED = {"state": "unknown", "reason": "untracked", "tailCall": True}
    enter, leave = subi(SP, SP, 16), addi(SP, SP, 16)

    def probe(name, why, words, taken=False, rows=(TAIL,), edits=(), image=PLAIN):
        """`words`, where each BR is written as ("br", register), and behind them a block with a BLR, which a
        branch at the start leads to and no path to a BR passes."""
        given = iter(rows if taken else [OPEN] * len(rows))
        body = [cbz(7, "call")]
        for word in words:
            named = isinstance(word, At)
            item = word.item if named else word
            if isinstance(item, tuple):
                item = site(br(item[1]), "br", next(given))
                word = At(word.name, item) if named else item
            body.append(word)
        body += [At("call", site(blr(0), "blr", READ if taken else OPEN))]
        case(name, "3 jumps with a whole target", why, {"probe": body + [RET]}, list(edits), image=image)

    BR1 = ("br", 1)

    # ------------------------------------------------------------------ (2) an address inside the function

    probe("v11-adr-of-an-address-inside", "a computed goto can go there", [adr(9, "probe", 8), BR1])
    probe("v11-adrp-and-add-of-an-address-inside", "a computed goto can go there",
          [adrp(9, "probe"), lambda pc, at: 0x91000000 | ((at["probe"] + 8) & 0xFFF) << 10 | 9 << 5 | 9, BR1])
    probe("v11-pointer-slot-that-leads-inside", "a table of labels", [BR1],
          edits=[calls.rebase("spare", ("probe", 8))])
    probe("v11-relative-word-that-leads-inside", "a table of relative labels", [BR1],
          edits=[calls.rel("plain.word", ("probe", 8))])

    # ------------------------------------------------------------------ (1) the target was not taken whole

    probe("v11-sum", "an anchor and an offset", [add(1, 1, 2), BR1])
    probe("v11-sum-on-one-of-two-paths", "one path computes the target",
          [ldr(3, 0, 8), cbz(2, "go"), add(3, 3, 4), At("go", ("br", 3))])
    probe("v11-sum-spilled-to-the-frame", "a word of the frame can be a sum",
          [enter, add(3, 1, 2), str_(3, SP, 0), ldr(3, SP, 0), leave, ("br", 3)])
    probe("v11-word-of-the-frame", "what was stored there is not known", [enter, ldr(3, SP, 8), leave, ("br", 3)])
    probe("v11-register-that-holds-no-argument", "nothing says what x9 holds", [("br", 9)])
    probe("v11-one-of-two-br-words", "the one that fails gives the function another entry",
          [cbz(2, "second"), BR1, At("second", add(3, 3, 4)), ("br", 3)], rows=(TAIL, TAIL))

    # ------------------------------------------------------------------ a base that can hold a frame address

    indexed = lambda t, n: 0xF8627800 | n << 5 | t  # LDR Xt, [Xn, X2, LSL #3]
    probe("v11-indexed-load-from-an-address-in-the-frame", "a table of computed labels on the stack",
          [enter, addi(11, SP, 8), indexed(3, 11), leave, ("br", 3)])
    probe("v11-load-through-a-sum-with-an-address-in-the-frame", "the base is such an address plus an index",
          [enter, addi(9, SP, 0), add(9, 9, 2), ldr(3, 9, 0), leave, ("br", 3)])
    probe("v11-load-through-a-frame-address-that-was-stored", "the base was spilled and reloaded",
          [enter, addi(9, SP, 8), str_(9, SP, 0), ldr(10, SP, 0), indexed(3, 10), leave, ("br", 3)])
    probe("v11-loaded-target-with-the-frame-standing", "a pointer jump needs the stack pointer back",
          [enter, ldr(3, 0, 8), ("br", 3)])
    probe("v11-indexed-load-from-an-argument", "no address of the frame", [indexed(3, 0), ("br", 3)], True,
          rows=(LOADED,))

    # ------------------------------------------------------------------ (3) it does not leave as a tail call does

    probe("v11-stack-pointer-not-restored", "the frame still stands", [enter, BR1])
    probe("v11-saved-register-not-restored", "x19 is stored and written",
          [enter, str_(19, SP, 0), mov(19, 0), leave, BR1])
    probe("v11-link-register-not-restored", "a call has written x30",
          [enter, str_(30, SP, 0), site(blr(1), "blr", OPEN), leave, ("br", 0)])
    probe("v11-x22-not-restored", "the function is not async", [enter, str_(22, SP, 0), mov(22, 0), leave, BR1])

    # ------------------------------------------------------------------ tail calls

    probe("v11-argument", "a function that the caller gave", [BR1], True)
    probe("v11-argument-on-the-stack", "the term is stackArg", [ldr(1, SP, 0), BR1], True)
    probe("v11-saved-register-restored", "x19 is loaded again",
          [enter, str_(19, SP, 0), mov(19, 0), ldr(19, SP, 0), leave, BR1], True)
    probe("v11-x22-in-an-async-function", "x22 is the async context",
          [enter, str_(29, SP, 0), FRAME_MARK, str_(22, SP, 8), mov(22, 0), ldr(29, SP, 0), 0x9240F3BD, leave, BR1], True)
    probe("v11-record-that-the-caller-gave", "the term is code of an argument",
          [ldrsw(9, 1), add(1, 1, 9), BR1], True,
          rows=({**TAIL, "record": "async"},))
    probe("v11-loads-on-two-paths", "nothing is known of the term; each path loads the word",
          [ldr(3, 0, 8), cbz(2, "go"), ldr(3, 1, 8), At("go", ("br", 3))], True, rows=(LOADED,))
    probe("v11-result-of-a-call", "what a call returned",
          [enter, str_(30, SP, 0), site(blr(1), "blr", READ), ldr(30, SP, 0), leave, ("br", 0)], True,
          rows=(LOADED,))
    probe("v11-check-of-the-return-address", "AUTIBSP writes x30", [*CHECK, BR1], True, image=SIGNED)
