"""The hand-made image of the addresses of the stack frame that move (contract §4.2).

As in string_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. One function stores the address of a
reference in a slot, takes an address above that slot, and hands what the slot holds to a lookup. The
cases change the words in between. No reader is run. cases.py writes what this file makes; it is not run
by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_moved_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

NAME = "synthetic-moved"
RET, NOP = H.RET, H.NOP
SUB_SP64, ADD_SP64, ADD_X9 = 0xD10103FF, 0x910103FF, 0x910083E9  # x9 is sp + 32
THROUGH = H.str_(2, 9)  # a store at x9, which the flow cannot place when x9 is unknown

H.FUNCTIONS = {
    # The slot is sp + 8. The words p1, p2 and p3 are those that the cases change. The first function of
    # an image is called `main`: cases.py counts the addresses of the code from it.
    "main": [SUB_SP64, ("probe.a", H.address(8, "refA")), H.str_(8, 31, 8), ADD_X9, ("p1", NOP), ("p2", THROUGH),
              ("p3", NOP), H.ldr(1, 31, 8), ("probe.c", H.address(0, "cellB")), ("probe.d", H.bl("helper")), ADD_SP64,
              RET],
    "helper": H.lookup_helper("stub.get"),
    "far": [NOP] * 16 + [RET],  # too long for the flow to go through
    "data": [("data.w", NOP), RET],
}
H.DATA, H.AT, H.OFFSET = H.assemble()
H.PLACES = H.places()
H.CODE = (H.AT["main"], H.AT["code.end"])
H.NAME = NAME
DATA = H.DATA


def base_model():
    """The slot keeps the address: the lookup has its reference."""
    whole = H.base_model()
    keep = {"captures", "second", "refPointer", "ss", "sd", "source", "refA", "si"}
    proven = {label: entry for label, entry in whole["proven"].items() if label in keep}
    proven["cellB"] = H.record("typeNameCell", 8, proof=["probe.d", "refA"], lookup=hex(H.AT["refA"]))
    facts = [f for f in whole["facts"] if f[1] in ("section", "pointer")]
    facts += [("refA", "formed", "probe.a", 8), ("cellB", "formed", "probe.c", 0),
              ("cellB", "cell", "probe.d", 0), ("refA", "reference", "probe.d", 1)]
    return {"proven": proven, "facts": facts, "reasons": {},
            "code": {"functions": len(H.FUNCTIONS), "words": sum(len(words) for words in H.FUNCTIONS.values()),
                     "data": 1, "refused": 0, "lookupFunctions": 1},
            "captures": whole["captures"]}


H.CASES = []
H.BASE = base_model()


def document():
    return H.document(H.BASE)


def forgotten(model):
    """The slot is forgotten: there is no lookup. The reference itself is recognized where it is formed."""
    H.drop(model, "cellB", calls=("probe.d",))


def case(name, why, *words, change=forgotten):
    H.case(f"moved-{name}", f"4.2 addresses that move: {why}", [H.put(label, word) for label, word in words], change)


case("by-sub-of-a-register", "it can go back", ("p1", 0xCB010129))  # sub x9, x9, x1
case("by-a-mask", "AND of an immediate goes down", ("p1", 0x927CED29))  # and x9, x9, #~15
case("store-with-a-register-offset", "the store itself can go back", ("p2", 0xF8216922))  # str x2, [x9, x1]
case("by-a-bfc", "BFM keeps the other bits of x9, also with XZR as its source", ("p1", 0xB37C0FE9))  # bfc x9, #4, #4
case("by-a-bfxil", "BFM keeps the upper bits of x9", ("p1", 0xB3401C29))  # bfxil x9, x1, #0, #8
case("by-a-movk", "MOVK keeps the other bits of x9", ("p1", 0xF2800029))  # movk x9, #1
# movk x9, #1, lsl #48: the high 16 bits that it replaces say nothing of where x9 points.
case("by-a-movk-of-the-high-bits", "MOVK of the high 16 bits moves nothing", ("p1", 0xF2E00029), ("p3", H.bl("far")),
     change=None)
# str x2, [x1, x9]
case("store-with-the-address-as-the-index", "the address is the register offset of the store", ("p2", 0xF8296822))
case("by-a-post-index-register", "a load moves its base by a register", ("p1", 0x4CC17D20))  # ld1, [x9], x1
case("in-a-loop-that-goes-down", "x9 holds two addresses where the paths meet",
     ("p1", THROUGH), ("p2", 0xD1002129), ("p3", H.cbnz(1, "p1")))  # sub x9, x9, #8
# The paths meet in the block of the call, which each of them is gone through for (§4.5): on each, the slot is below `low`.
case("on-one-path-then-a-call", "x9 is an address of the frame on one path only",
     ("p1", H.cbz(1, "p3")), ("p2", H.mov(9, 3)), ("p3", H.bl("far")), change=None)
# x9 is sp + 32 on the way in and unknown from the word behind: an address without a number at p1.
for name, why, word in (("signed", "PACIZA writes x9 from x9", 0xDAC123E9), ("stripped", "XPACI does", 0xDAC143E9),
                        ("authenticated", "AUTDA does", 0xDAC11949)):
    case(f"an-address-without-a-number-is-{name}", why, ("p1", word), ("p2", H.cbnz(1, "p1")), ("p3", H.bl("far")))
# cmp x9, x1: it writes no register.
case("compared-only", "nothing moves, so a call keeps the slot", ("p1", 0xEB01013F), ("p3", H.bl("far")), change=None)
