"""The hand-made image of the signed forms of `BLR`, `BR` and `RET` (contract §4.2).

As in moved_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. One function hands one reference to a
lookup in a register that a call keeps and another in a register that it does not; one has two paths that
disagree unless the second one ends; one takes an address from a short function; one keeps an address
in a slot across a call. The cases change the words in between. No reader is run. cases.py writes what
this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_signed_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

NAME = "synthetic-signed"
RET, NOP = H.RET, H.NOP
ADD_X0_SP = 0x910003E0  # add x0, sp, #0

H.FUNCTIONS = {
    # The words p1 to p7 are those that the cases change. The first function of an image is called `main`:
    # cases.py counts the addresses of the code from it.
    "main": [("kept.a", H.address(19, "refA")), ("lost.a", H.address(1, "refPointer")), ("p1", NOP),
             ("lost.b", H.address(0, "cellB")), ("lost.c", H.bl("helper")), H.mov(1, 19),
             ("kept.b", H.address(0, "cellJ")), ("kept.c", H.bl("helper")), RET],
    "helper": H.lookup_helper("stub.get")[:-1] + [("p7", RET)],
    "join": [("join.a", H.address(19, "refA")), H.cbnz(3, "join.M"), ("join.b", H.address(19, "refPointer")), ("p2", NOP),
             ("join.M", H.mov(1, 19)), ("join.c", H.address(0, "cellK")), ("join.d", H.bl("helper")), RET],
    "give": [("give.a", H.address(1, "refA")), ("p3", NOP), ("p4", RET)],
    "useGive": [H.bl("give"), ("useGive.a", H.address(0, "cellS")), ("useGive.b", H.bl("helper")), RET],
    "spill": [H.SUB_SP32, ("spill.a", H.address(8, "refA")), H.str_(8, 31, 8), ("p5", NOP), ("p6", NOP), H.ldr(1, 31, 8),
              ("spill.b", H.address(0, "cellT")), ("spill.c", H.bl("helper")), H.ADD_SP32, RET],
    "data": [("data.w", NOP), RET],
}
H.DATA, H.AT, H.OFFSET = H.assemble()
H.PLACES = H.places()
H.CODE = (H.AT["main"], H.AT["code.end"])
H.NAME = NAME
DATA = H.DATA


def proven(model, cell, call, ref):
    model["proven"][cell] = H.record("typeNameCell", 8, proof=[call, ref], lookup=hex(H.AT[ref]))


def base_model():
    """Without a change the two paths of `join` disagree, each with its own lookup, and every other lookup is one."""
    whole = H.base_model()
    keep = {"captures", "second", "refPointer", "ss", "sd", "source", "refA", "si"}
    model = {"proven": {label: entry for label, entry in whole["proven"].items() if label in keep},
             "facts": [f for f in whole["facts"] if f[1] in ("section", "pointer")], "reasons": {},
             "code": {"functions": len(H.FUNCTIONS), "words": sum(len(words) for words in H.FUNCTIONS.values()),
                      "data": 1, "refused": 0, "lookupFunctions": 1},
             "captures": whole["captures"]}
    facts = model["facts"]
    facts += [(target, "formed", label, register) for label, target, register in (
        ("kept.a", "refA", 19), ("lost.a", "refPointer", 1), ("lost.b", "cellB", 0), ("kept.b", "cellJ", 0),
        ("join.a", "refA", 19), ("join.b", "refPointer", 19), ("join.c", "cellK", 0), ("give.a", "refA", 1),
        ("useGive.a", "cellS", 0), ("spill.a", "refA", 8), ("spill.b", "cellT", 0))]
    for cell, call, ref in (("cellB", "lost.c", "refPointer"), ("cellJ", "kept.c", "refA"),
                            ("cellS", "useGive.b", "refA"), ("cellT", "spill.c", "refA")):
        facts += [(cell, "cell", call, 0), (ref, "reference", call, 1)]
        proven(model, cell, call, ref)
    facts += [("cellK", "cell", "join.d", 0), ("refA", "reference", "join.d", 1),
              ("refPointer", "reference", "join.d", 1)]
    model["reasons"]["cellK"] = "lookupsDisagree"
    return model


H.CASES = []
H.BASE = base_model()


def document():
    return H.document(H.BASE)


def case(name, why, words, change=None):
    H.case(f"signed-{name}", f"4.2 signed forms: {why}", [H.put(label, word) for label, word in words], change)


def lost(cell, call):
    return lambda model: H.drop(model, cell, calls=(call,))


def joined(model):
    """The second path ends before the join, so the first reference arrives alone."""
    model["facts"].remove(("refPointer", "reference", "join.d", 1))
    del model["reasons"]["cellK"]
    proven(model, "cellK", "join.d", "refA")


def refused(model):
    lost("cellB", "lost.c")(model)
    lost("cellJ", "kept.c")(model)
    model["code"]["refused"] = 1


# x8 and x9 for the calls, x16 and x17 for the branches.
for name, word in (("blraa", 0xD73F0909), ("blrab", 0xD73F0D09), ("blraaz", 0xD63F091F), ("blrabz", 0xD63F0D1F)):
    case(name, "a call: x19 is kept and x1 is not", [("p1", word)], lost("cellB", "lost.c"))
for name, word in (("braa", 0xD71F0A11), ("brab", 0xD71F0E11), ("braaz", 0xD61F0A1F), ("brabz", 0xD61F0E1F),
                   ("retaa", 0xD65F0BFF), ("retab", 0xD65F0FFF)):
    case(name, "a block ends and passes nothing to the next word", [("p2", word)], joined)
case("call-on-one-path", "a signed call does not end its block and keeps x19", [("p2", 0xD73F0909)])
for name, word in (("retaa", 0xD65F0BFF), ("retab", 0xD65F0FFF)):
    case(f"short-ends-in-{name}", "a short function is walked", [("p4", word)])
case("short-ends-in-braa", "a branch of the register kind ends no short function", [("p4", 0xD71F0A11)],
     lost("cellS", "useGive.b"))
case("short-with-blraa", "the walk makes the call", [("p3", 0xD73F0909)], lost("cellS", "useGive.b"))
case("lookup-function-returns-with-retab", "it is the same lookup function", [("p7", 0xD65F0FFF)])
case("call-keeps-a-slot", "the call keeps what is below low", [("p6", 0xD73F0909)])
case("call-forgets-a-slot-above-low", "the call forgets what ends above low", [("p5", ADD_X0_SP), ("p6", 0xD73F0909)],
     lost("cellT", "spill.c"))
for name, word in (("eretaa", 0xD69F0BFF), ("eretab", 0xD69F0FFF), ("ldraa", 0xF8200462), ("ldrab", 0xF8A00462),
                   ("retaasppcr", 0xD65F0BE3), ("retaasppc", 0x5500001F), ("paciasppc", 0xDAC1A3FE)):
    case(f"{name}-is-refused", "it is no word of the table", [("p1", word)], refused)
