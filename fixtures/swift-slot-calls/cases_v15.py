"""Hand-made cases of version 15 of the slot calls: `brIsTailCall` (§8.1). A function with a `BR` that no rule takes
stays unknown; beside each of its rows is what that row would say if every such `BR` left the function, when each
stands after the frame was given back.

cases.py loads this file and passes its own names to `build`. The cases write over `probe` of the calls images; the
words behind the code are `NOP`, which no way has to reach."""

STP, LDP = 0xA9BF7BFD, 0xA8C17BFD  # STP X29, X30, [SP, #-16]! and LDP X29, X30, [SP], #16
STP32, LDP32 = 0xA9BE7BFD, 0xA8C27BFD  # the same with 32 bytes
FRAME = 0x910003FD  # MOV X29, SP
PACIBSP, AUTIBSP = 0xD503237F, 0xD50323FF
MARK = 0xB24403BD  # ORR X29, X29, #0x1000000000000000: the mark of an async frame


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    mov = G["mov"]
    At, site, adr, blr, br, braa, cbz, b, add, addi, str_, ldp, ldr, ldur = (
        G[n] for n in ("At", "site", "adr", "blr", "br", "braa", "cbz", "b", "add", "addi", "str_", "ldp", "ldr", "ldur"))
    RET, NOP, SP, PLAIN, SIGNED = G["RET"], G["NOP"], G["SP"], G["PLAIN"], G["SIGNED"]
    unmark = 0x920003BD | 0x0044F000  # AND X29, X29, #0xefffffffffffffff

    def case(name, why, words, likely=(), image=PLAIN, verdict="right", of_jump=None, edits=()):
        """`words`: those of `probe`. `likely`: the indexes of the rows that have one; of each the kind: a call of
        `jumper`, or a jump whose target stays unknown, as `of_jump` states it where it is not a loaded word."""
        a = G["IMAGES"][image]
        start, kinds = a.at["probe"], dict(likely)
        exits = [hex(start + 4 * i) for i, kind in likely if kind == "jump"]
        body = list(words)
        walked = list(G["walk"](words))
        for i, (label, _, found) in enumerate(walked):
            if i not in kinds:
                continue
            # The target of a jump that was loaded is refused at its load, the word before it (§5.4).
            loaded = i > 0 and words[i - 1] in loads
            refusal = {"by": "noSibling", "at": hex(start + 4 * (i - 1))} if loaded else {"by": "targetUnknown"}
            said = ({"state": "notSlot", "reason": "constantTarget", "target": hex(a.at["jumper"])}
                    if kinds[i] == "call" else
                    {"state": "unknown", **(of_jump or {"reason": "untracked", "refusal": refusal}), "tailCall": True})
            body[i] = site(found.word, found.form,
                           {**found.row, "likely": {"assumption": "brIsTailCall", **said, "at": exits}})
            if label:
                body[i] = At(label, body[i])
        body = Full(body + [NOP] * (G["size_of"]("probe") - len(body)))
        G["case"](name, "8.1 likely", why, {"probe": body}, list(edits), image=image)
        if likely:
            G["CASES"][-1]["likely"] = verdict

    loads = [ldur(9, SP, -24), ldr(9, 0)]

    def call():
        return adr(9, "jumper"), site(blr(9), "blr", G["other_entry"]())

    def jump(word=None, form="br"):
        # A word of the frame that nothing stored: no rule of §3 takes a jump to it.
        return loads[0], site(br(9) if word is None else word, form, G["other_entry"]())

    case("v15-jump-after-the-frame", "x29 and x30 are loaded from where they were stored and SP is back",
         [STP, FRAME, *call(), LDP, *jump()], [(3, "call"), (6, "jump")])
    case("v15-jump-of-a-function-without-a-frame", "x29 and x30 were never stored: nothing is given back",
         [*jump()])
    case("v15-frame-loaded-from-another-place", "the two words are not those that were stored",
         [STP32, FRAME, *call(), ldp(29, 30, SP, 16), addi(SP, SP, 32), *jump()])
    case("v15-stack-pointer-not-back", "the frame is loaded and half of it is still held",
         [STP32, FRAME, *call(), ldp(29, 30, SP), addi(SP, SP, 16), *jump()])
    case("v15-frame-loaded-on-one-way-only", "a way passes by the load",
         [STP, FRAME, cbz(0, "on"), ldp(29, 30, SP), At("on", addi(SP, SP, 16)), *jump()])
    case("v15-frame-loaded-on-both-ways", "each way loads the frame itself",
         [STP, FRAME, cbz(0, "on"), ldp(29, 30, SP), b("out"), At("on", ldp(29, 30, SP)),
          At("out", addi(SP, SP, 16)), *jump()], [(8, "jump")])
    case("v15-one-jump-of-two-does-not-qualify", "the other way keeps its frame: no row of the function has one",
         [STP, FRAME, cbz(0, "on"), LDP, *jump(), At("on", NOP), *jump()])
    case("v15-two-jumps-that-qualify", "both give the frame back",
         [STP, FRAME, cbz(0, "on"), LDP, *jump(), At("on", LDP), *jump()], [(5, "jump"), (8, "jump")])
    case("v15-jump-to-an-address-inside", "a constant target behind the start is another entry",
         [STP, FRAME, LDP, adr(9, "inside"), site(br(9), "br", G["other_entry"]()), At("inside", RET)])
    case("v15-switch-behind-a-given-frame", "the cases are reached by no way but the jump, which can go to them",
         [STP, FRAME, LDP, *jump(), *call(), RET])
    case("v15-cases-that-a-branch-reaches", "every word has another way to it, but the jump is to a sum",
         [STP, FRAME, cbz(0, "on"), LDP, add(9, 0, 1), site(br(9), "br", G["other_entry"]()), At("on", NOP), *call(),
          LDP, RET])
    case("v15-jump-to-a-word-loaded-over-its-own-base", "LDR x10, [x10], #0 writes x10 as its base as well",
         [STP, FRAME, LDP, ldr(10, 0), 0xF840054A, site(br(10), "br", G["other_entry"]())])
    case("v15-jump-to-an-argument-moved", "a MOV keeps what an argument register held at the start",
         [STP, FRAME, LDP, adr(10, "on"), cbz(1, "on"), mov(9, 2), site(br(9), "br", G["other_entry"]()),
          At("on", RET)], [(6, "jump")],
         of_jump={"reason": "noTable", "refusal": {"by": "notInternal", "condition": 5}})
    case("v15-jump-through-memory-back-into-the-function",
         "the memory holds an address behind the jump, which the jump takes: the assumption is false here",
         [STP, FRAME, LDP, adr(10, "in"), str_(10, 0), cbz(1, "in"), loads[1], site(br(9), "br", G["other_entry"]()),
          At("in", RET)], [(7, "jump")], verdict="wrong",
         of_jump={"reason": "untypedTable", "loads": [{"address": hex(G["IMAGES"][PLAIN].at["probe"] + 4 * 6),
                                                       "kind": "slot", "offset": 0}]})

    # A loop around the jump, whose target is loaded whole from a table in the data: `spare` is its one word. The
    # page of x11 and the offset of x12, which belong to nothing, are the sum probe+8: not closed inside (§3).
    def low(d, n, name, plus=0):
        return lambda pc, at: addi(d, n, at[name] + plus & 0xFFF)

    plain = G["IMAGES"][PLAIN]
    looped = [STP, G["adrp"](11, "probe"), low(12, 12, "probe", 8), *call(), LDP, At("loop", cbz(0, "label")),
              G["adrp"](9, "spare"), low(9, 9, "spare"), 0xF8605928, site(br(8), "br", G["other_entry"]()),
              At("label", 0x52800000), b("loop")]
    case("v15-jump-through-a-table-of-labels", "a pointer slot leads into the function, where the jump can land",
         looped, edits=[plain.rebase("spare", ("probe", 4 * 11))])
    case("v15-jump-through-a-table-of-functions", "the same words, and the slot leads to another function",
         looped, [(4, "call"), (10, "jump")], edits=[plain.rebase("spare", "jumper")],
         of_jump={"reason": "untracked", "refusal": {"by": "noSibling", "at": hex(plain.at["probe"] + 4 * 9)}})
    case("v15-jump-of-an-async-function", "the mark of the frame is set in x29 and taken out again",
         [MARK, STP32, FRAME, str_(22, SP, 16), LDP32, unmark, *jump()], [(7, "jump")])
    case("v15-jump-of-an-async-function-with-its-frame", "the frame is held",
         [MARK, STP32, FRAME, str_(22, SP, 16), addi(SP, SP, 32), unmark, *jump()])
    case("v15-signed-jump-after-the-frame", "signing and checking x30 leave it what it was",
         [PACIBSP, STP, FRAME, LDP, AUTIBSP, *jump(braa(9, 17), "braa")], [(6, "jump")], image=SIGNED)
    case("v15-signed-jump-with-its-frame", "the frame is held",
         [PACIBSP, STP, FRAME, *jump(braa(9, 17), "braa")], image=SIGNED)
