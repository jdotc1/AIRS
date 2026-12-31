"""The hand-made image of the `BR`s that stay in their function (contract §4.4).

As in path_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. `main` has a block that only a `BR`
leads to and that runs on into a call; `swi` has a switch without a check, one block of which does.
No reader is run. cases.py writes what this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_computed_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

NAME = "synthetic-computed"
RET, NOP = H.RET, H.NOP
BR_X9, BR_X10 = 0xD61F0120, 0xD61F0140
LDRB_W11, ADD_X10 = 0x3868692B, 0x8B0B094A  # ldrb w11, [x9, x8]; add x10, x10, x11, lsl #2

H.FUNCTIONS = {
    # The words p1 to p4 are those that the cases change. The first function of an image is called
    # `main`: cases.py counts the addresses of the code from it.
    "main": [("p3", NOP), ("main.a", H.address(1, "refA")), H.cbz(3, "main.L"), ("p1", BR_X9),
             ("main.b", H.address(1, "refPointer")), ("p2", NOP), ("main.L", ("main.c", H.address(0, "cellK"))),
             ("main.d", H.bl("helper")), RET],
    "helper": H.lookup_helper("stub.get"),
    "swi": [("swi.a", H.address(1, "refA")), ("swi.z", H.cbz(3, "swi.L")), ("swi.base", H.address(10, "swi.c")),
            ("swi.t", H.address(9, "symbolic")), ("p4", NOP), ("swi.load", LDRB_W11), ADD_X10, ("swi.br", BR_X10),
            ("swi.c", H.address(1, "refPointer")), ("swi.L", ("swi.d", H.address(0, "cellL"))),
            ("swi.e", H.bl("helper")), RET],
    "data": [("data.w", NOP), RET],
}
H.DATA, H.AT, H.OFFSET = H.assemble()
H.PLACES = H.places()
H.CODE = (H.AT["main"], H.AT["code.end"])
H.NAME = NAME
DATA = H.DATA

# (the function, the cell, its ADR, the call)
JOINS = (("main", "cellK", "main.c", "main.d"), ("swi", "cellL", "swi.d", "swi.e"))


def base_model():
    """Both calls are reached with two references: from before the `BR` and from behind it."""
    whole = H.base_model()
    keep = {"captures", "second", "refPointer", "ss", "sd", "source", "refA", "si"}
    model = {"proven": {label: entry for label, entry in whole["proven"].items() if label in keep},
             "facts": [f for f in whole["facts"] if f[1] in ("section", "pointer")], "reasons": {},
             "code": {"functions": len(H.FUNCTIONS), "words": sum(len(words) for words in H.FUNCTIONS.values()),
                      "data": 1, "refused": 0, "lookupFunctions": 1},
             "captures": whole["captures"]}
    model["facts"] += [("refA", "formed", "main.a", 1), ("refPointer", "formed", "main.b", 1),
                       ("refA", "formed", "swi.a", 1), ("swi.c", "formed", "swi.base", 10),
                       ("symbolic", "formed", "swi.t", 9), ("symbolic", "table", "swi.load", 9),
                       ("refPointer", "formed", "swi.c", 1)]
    model["reasons"]["symbolic"] = "tableExtent"  # the switch is not checked
    for _, cell, formed, call in JOINS:
        model["facts"] += [(cell, "formed", formed, 0), (cell, "cell", call, 0),
                           ("refA", "reference", call, 1), ("refPointer", "reference", call, 1)]
        model["reasons"][cell] = "lookupsDisagree"
    return model


H.CASES = []
H.BASE = base_model()


def document():
    return H.document(H.BASE)


def case(name, why, edits, change=None):
    H.case(f"computed-{name}", f"4.4 a BR that stays: {why}", edits, change)


def only_the_first(model):
    """The block behind the `BR` passes nothing on: the reference from before arrives alone."""
    model["facts"].remove(("refPointer", "reference", "main.d", 1))
    del model["reasons"]["cellK"]
    model["proven"]["cellK"] = H.record("typeNameCell", 8, proof=["main.d", "refA"], lookup=hex(H.AT["refA"]))


def carries_nothing(cell, call, *more):
    def change(model):
        model["facts"] = [f for f in model["facts"] if not (f[2] == call and f[1] in ("cell", "reference"))]
        del model["reasons"][cell]
        model["facts"] += list(more)
    return change


case("goto", "a block that only the BR leads to is passed on from, also into a block reached before", [])
case("block-that-nothing-reaches", "so it is without a BR", [H.put("p1", RET)])
case("tail-call", "a BR that leaves costs nothing", [H.put("p2", BR_X9)], only_the_first)
case("an-address-inside-is-formed", "the BR can go to it, and nothing is carried",
     [H.put("p3", H.address(12, "main.L"))], carries_nothing("cellK", "main.d", ("main.L", "formed", "p3", 12)))
case("unchecked-switch", "its entries are followed, and its block passes on", [])
case("anchor-read-before-the-add", "the anchor serves something else", [H.put("p4", H.mov(12, 10))],
     carries_nothing("cellL", "swi.e"))


def slot_states_the_anchor(model):
    carries_nothing("cellL", "swi.e")(model)
    model["facts"] = [("swi.c", "pointer", f[2], f[3]) if f[2] == "slot.point" else f for f in model["facts"]]


old = struct.unpack_from("<Q", DATA, H.OFFSET["slot.point"])[0]
case("anchor-of-a-switch-that-a-pointer-slot-also-states", "the address counts, only the word is left out",
     [[H.OFFSET["slot.point"], struct.pack("<Q", old - H.AT["point"] + H.AT["swi.c"]).hex()]], slot_states_the_anchor)

# The start of a function: nothing strictly inside is named, and a sum can still lead there.
case("the-own-start-is-formed", "the BR can go on from it, and nothing is carried",
     [H.put("p3", H.address(12, "main"))], carries_nothing("cellK", "main.d", ("main", "formed", "p3", 12)))


def start_from_a_slot(model):
    carries_nothing("cellK", "main.d")(model)
    model["facts"] = [("main", "pointer", f[2], f[3]) if f[2] == "slot.point" else f for f in model["facts"]]
    model["facts"].append(("slot.point", "accessed", "p3", None))


case("the-own-start-is-loaded-from-a-slot", "ldr x12, slot gives it as forming it does",
     [[H.OFFSET["slot.point"], struct.pack("<Q", old - H.AT["point"] + H.AT["main"]).hex()],
      H.put("p3", 0x58000000 | ((H.AT["slot.point"] - H.AT["p3"]) // 4 & 0x7FFFF) << 5 | 12)], start_from_a_slot)

# Without the data entry the flow goes through `data`, whose words then count like those of `main`.
CALL_DATA = [H.put("p3", H.bl("data")), [H.command(DATA, 0x29) + 12, struct.pack("<I", 0).hex()]]


def in_the_callee(change):
    def changed(model):
        change(model)
        model["code"] = {**model["code"], "data": 0}
    return changed


case("an-address-inside-is-formed-in-a-walked-callee", "the callee hands it back, and nothing is carried",
     [*CALL_DATA, H.put("data.w", H.address(12, "main.L"))],
     in_the_callee(carries_nothing("cellK", "main.d", ("main.L", "formed", "data.w", 12))))


def start_from_a_slot_of_the_callee(model):
    start_from_a_slot(model)
    model["facts"][-1] = ("slot.point", "accessed", "data.w", None)


case("the-own-start-is-loaded-in-a-walked-callee", "the callee hands it back, and nothing is carried",
     [[H.OFFSET["slot.point"], struct.pack("<Q", old - H.AT["point"] + H.AT["main"]).hex()], *CALL_DATA,
      H.put("data.w", 0x58000000 | ((H.AT["slot.point"] - H.AT["data.w"]) // 4 & 0x7FFFF) << 5 | 12)],
     in_the_callee(start_from_a_slot_of_the_callee))


def no_reference_at_all(model):
    """The entry leads to the block behind the BR, which starts with nothing known: neither
    reference arrives, although the state of the BR holds the first one."""
    model["facts"] = [f for f in model["facts"] if f[2] not in ("swi.c", "swi.e")
                      or f[1] not in ("formed", "cell", "reference") or f[:2] == ("cellL", "formed")]
    model["facts"] = [("swi.br", "formed", "swi.base", 10) if f[2] == "swi.base" else f for f in model["facts"]]
    del model["reasons"]["cellL"]


case("an-entry-of-a-table-without-a-count", "its block takes no state from the BR",
     [H.put("swi.z", NOP), H.put("swi.c", NOP), H.put("swi.base", H.address(10, "swi.br"))], no_reference_at_all)
