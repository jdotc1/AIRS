"""Hand-made cases of version 13 of the slot calls: after a call of a function with a refused word nothing is known of
x19 to x28 that this function does not store, nor of the frame. The image is that of version 12.

cases.py loads this file and passes its own names to `build`."""

IMAGE = "synthetic-records"
ADDG, STGP = 0x91800013, 0x690007E0  # ADDG x19, x0, #0, #0 and STGP x0, x1, [sp]: refused


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    At, site, adr, bl, blr, ldr, str_, subi, addi = (
        G[n] for n in ("At", "site", "adr", "bl", "blr", "ldr", "str_", "subi", "addi"))
    RET, SP = G["RET"], G["SP"]

    def lost(by, at=None):
        return {"state": "unknown", "reason": "untracked", "refusal": {"by": by, **({} if at is None else {"at": at})}}

    def case(name, why, callee, *words):
        G["case"](name, "D 4.3 calls", why, {"r12acc": Full([callee, RET]), "r12probe": [*words, RET]}, image=IMAGE)

    def register(r):
        return adr(r, "r12target"), bl("r12acc"), site(blr(r), "blr", lost("targetUnknown"))

    def slot(first, last):
        return (first, adr(9, "r12target"), str_(9, SP, 8), bl("r12acc"), At("t", ldr(8, SP, 8)),
                site(blr(8), "blr", lost("noSibling", "t")), last)

    case("v13-callee-whose-refused-word-writes-a-register", "x19 held the address of a function", ADDG, *register(19))
    case("v13-callee-with-a-refused-word-and-the-error-register", "x21 has no rule of its own then", ADDG, *register(21))
    case("v13-callee-whose-refused-word-writes-a-slot", "the slot held the address of a function", STGP,
         *slot(subi(SP, SP, 32), addi(SP, SP, 32)))
