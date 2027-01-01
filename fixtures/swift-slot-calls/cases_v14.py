"""Hand-made cases of version 14 of the slot calls: whether a callee writes its caller's frame is followed word by word,
and what a call loses only because of that is `likely` (§8.1), which can be wrong. The image is that of version 12.

cases.py loads this file and passes its own names to `build`."""

IMAGE = "synthetic-records"
PUSH, POP = 0xF81F0FFE, 0xF84107FE  # STR x30, [sp, #-16]! and LDR x30, [sp], #16
OVER, RET_X9 = 0xB4000020, 0xD65F0120  # CBZ x0 to the next word, so that the flow does not walk through; RET x9
STORE_AT_X1 = 0xF8216BE0  # STR x0, [sp, x1]


def build(G):
    At, site, adr, bl, blr, ldr, str_, subi, addi, mov, movz, cbz = (
        G[n] for n in ("At", "site", "adr", "bl", "blr", "ldr", "str_", "subi", "addi", "mov", "movz", "cbz"))
    RET, NOP, SP = G["RET"], G["NOP"], G["SP"]
    Full = G["load"]("swift_slot_calls_full", G["HERE"] / "cases_v13.py").Full
    KNOWN = {"state": "notSlot", "reason": "constantTarget", "target": "r12target"}

    def lost(by, verdict, at=None):
        row = {"state": "unknown", "reason": "untracked", "refusal": {"by": by, **({} if at is None else {"at": at})}}
        return {**row, "likely": {"assumption": "calleeKeepsFrame", **KNOWN}} if verdict else row

    def case(name, why, verdict, bodies, *words):
        """r12conf is the callee."""
        rest = {"r12early": [NOP, NOP, RET], "r12type": [NOP, NOP, NOP, RET]}
        bodies = {**{f: words for f, words in rest.items() if f in bodies}, **bodies}
        G["case"](name, "D 4.3 calls, 8.1", why, {**{f: Full(body) for f, body in bodies.items()},
                                                  "r12probe": [*words, RET]}, image=IMAGE)
        if verdict:
            G["CASES"][-1]["likely"] = verdict

    def register(verdict):
        return adr(19, "r12target"), bl("r12conf"), site(blr(19), "blr", lost("targetUnknown", verdict) if verdict else KNOWN)

    def slot(verdict, *before):
        return (subi(SP, SP, 32), adr(9, "r12target"), str_(9, SP, 8), *before, bl("r12conf"), At("t", ldr(8, SP, 8)),
                site(blr(8), "blr", lost("noSibling", verdict, "t") if verdict else KNOWN), addi(SP, SP, 32))

    case("v14-callee-that-calls-one-that-stores-above-it", "neither of the two moves the stack pointer", "wrong",
         {"r12conf": [OVER, mov(9, 30), bl("r12early"), RET_X9], "r12early": [OVER, str_(0, SP, 8), RET]}, *slot("wrong"))
    case("v14-callee-that-stores-above-its-own-push", "24 above its stack pointer, which the push put 16 lower", "wrong",
         {"r12conf": [PUSH, str_(0, SP, 24), OVER, G["b"]("r12early")], "r12early": [NOP, POP, RET]}, *slot("wrong"))
    case("v14-callee-that-stores-in-its-own-push", "8 above its stack pointer is its own word", None,
         {"r12conf": [PUSH, str_(0, SP, 8), OVER, G["b"]("r12early")], "r12early": [NOP, POP, RET]}, *slot(None))
    case("v14-callee-that-stores-at-an-index-in-its-own-frame", "x1 is 8, which the callee does not say", "right",
         {"r12conf": [subi(SP, SP, 32), STORE_AT_X1, OVER, G["b"]("r12early")],
          "r12early": [NOP, addi(SP, SP, 32), RET]}, *slot("right", movz(1, 8)))
    case("v14-callee-that-takes-its-push-back-into-no-register", "LDR xzr, [sp], #16 moves the stack pointer", "wrong",
         {"r12conf": [OVER, mov(10, 30), bl("r12type"), 0xD65F0140], "r12type": [PUSH, 0xF84107FF, str_(0, SP, 8), RET]},
         *slot("wrong"))
    case("v14-callee-that-hands-on-the-address-of-its-entry-in-x9", "x0 to x18 and x20 where it goes to another function",
         "wrong", {"r12conf": [addi(9, SP, 0), OVER, NOP, G["b"]("r12early")], "r12early": [str_(0, 9, 8), NOP, RET]},
         *slot("wrong"))
    case("v14-callee-that-swaps-the-address-of-its-entry-into-memory", "SWP x9, x10, [x1] stores x9", "wrong",
         {"r12conf": [addi(9, SP, 0), OVER, 0xF829802A, G["b"]("r12early")], "r12early": [ldr(11, 1), str_(0, 11, 8), RET]},
         *slot("wrong", addi(1, SP, 16)))
    case("v14-callee-that-leaves-by-a-conditional-branch-to-one-that-writes-x19", "a way out that is not the last word",
         "wrong", {"r12conf": [cbz(0, "r12early"), NOP, NOP, RET], "r12early": [NOP, mov(19, 1), RET]}, *register("wrong"))
    case("v14-callee-that-leaves-by-a-conditional-branch-to-one-that-writes-x21", "x19 stays as it was", None,
         {"r12conf": [cbz(0, "r12early"), NOP, NOP, RET], "r12early": [NOP, mov(21, 1), RET]}, *register(None))
