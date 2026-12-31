"""The hand-made image of the calls that several paths share (contract §4.5).

As in signed_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. One function calls the lookup once for
two paths that put their own cell and reference in the registers; one has eight blocks before its call;
one reaches its call again from below. The cases change the words in between. No reader is run. cases.py
writes what this file makes; it is not run by itself.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_path_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

NAME = "synthetic-paths"
RET, NOP = H.RET, H.NOP


def pair(prefix, cell, ref):
    return [(f"{prefix}.a", H.address(0, cell)), (f"{prefix}.b", H.address(1, ref))]


H.FUNCTIONS = {
    # The words p1 to p5 are those that the cases change. The first function of an image is called `main`:
    # cases.py counts the addresses of the code from it.
    "main": [H.cbz(3, "main.B"), *pair("two", "cellB", "refA"), H.b("two.call"),
             ("main.B", ("other.a", H.address(0, "cellJ"))), ("other.b", H.address(1, "refPointer")), ("p1", NOP),
             ("two.call", H.bl("helper")), RET],
    "helper": H.lookup_helper("stub.get"),
    # Eight blocks pass on to the call: seven CBNZ and the word before it.
    "many": [*pair("first", "cellK", "refA"), H.cbnz(3, "many.call"), *pair("second", "cellL", "refPointer"),
             *[H.cbnz(n, "many.call") for n in range(4, 10)], ("p2", NOP), ("p3", NOP),
             ("many.call", H.bl("helper")), RET],
    "loop": [*pair("head", "cellS", "refA"), ("loop.call", H.bl("helper")), *pair("tail", "cellT", "refPointer"),
             ("p4", NOP), H.cbnz(3, "loop.call"), RET],
    "data": [("data.w", NOP), RET],
}
H.DATA, H.AT, H.OFFSET = H.assemble()
H.PLACES = H.places()
H.CODE = (H.AT["main"], H.AT["code.end"])
H.NAME = NAME
DATA = H.DATA

# (the labels of the two ADRs, the cell, the reference, the call)
PAIRS = (("two", "cellB", "refA", "two.call"), ("other", "cellJ", "refPointer", "two.call"),
         ("first", "cellK", "refA", "many.call"), ("second", "cellL", "refPointer", "many.call"),
         ("head", "cellS", "refA", "loop.call"), ("tail", "cellT", "refPointer", "loop.call"))


def looked(model, cell, ref, call):
    model["facts"] += [(cell, "cell", call, 0), (ref, "reference", call, 1)]


def proven(model, cell, call, ref):
    model["proven"][cell] = H.record("typeNameCell", 8, proof=[call, ref], lookup=hex(H.AT[ref]))


def base_model():
    """Every path has its own cell and reference, and no cell has the reference of another path."""
    whole = H.base_model()
    keep = {"captures", "second", "refPointer", "ss", "sd", "source", "refA", "si"}
    model = {"proven": {label: entry for label, entry in whole["proven"].items() if label in keep},
             "facts": [f for f in whole["facts"] if f[1] in ("section", "pointer")], "reasons": {},
             "code": {"functions": len(H.FUNCTIONS), "words": sum(len(words) for words in H.FUNCTIONS.values()),
                      "data": 1, "refused": 0, "lookupFunctions": 1},
             "captures": whole["captures"]}
    for prefix, cell, ref, call in PAIRS:
        model["facts"] += [(cell, "formed", f"{prefix}.a", 0), (ref, "formed", f"{prefix}.b", 1)]
        looked(model, cell, ref, call)
        proven(model, cell, call, ref)
    return model


H.CASES = []
H.BASE = base_model()


def document():
    return H.document(H.BASE)


def case(name, why, words, change=None):
    H.case(f"paths-{name}", f"4.5 lookups by path: {why}", [H.put(label, word) for label, word in words], change)


def none_of(model, call, *cells):
    for cell in cells:
        model["proven"].pop(cell)
    model["facts"] = [f for f in model["facts"] if not (f[2] == call and f[1] in ("cell", "reference"))]


def one_path_without_a_cell(model):
    """The second path has no address in x0: the first still has its pair, and the second nothing."""
    model["proven"].pop("cellJ")
    model["facts"] = [f for f in model["facts"]
                      if not (f[2] == "other.a" or f[:3] == ("cellJ", "cell", "two.call")
                              or f[:3] == ("refPointer", "reference", "two.call"))]


def one_cell_two_references(model):
    """Both paths name cellB, each with its own reference: the lookups disagree."""
    none_of(model, "two.call", "cellB", "cellJ")
    model["facts"] = [f for f in model["facts"] if f[2] != "other.a"]
    model["facts"] += [("cellB", "formed", "other.a", 0)]
    looked(model, "cellB", "refA", "two.call")
    looked(model, "cellB", "refPointer", "two.call")
    model["reasons"]["cellB"] = "lookupsDisagree"


def changed_after_the_paths_meet(model):
    none_of(model, "two.call", "cellB", "cellJ")


# mov x0, x5
case("one-path-without-a-cell", "a path without an address has no lookup", [("other.a", H.mov(0, 5))],
     one_path_without_a_cell)
case("one-cell-and-two-references", "each path is a lookup of its own",
     [("other.a", H.address(0, "cellB"))], one_cell_two_references)
# The word at p1 stands on the second path only, mov x0, x5 there, and takes that path's cell alone.
case("cell-lost-on-its-path", "what a path does after it formed the cell counts for that path", [("p1", H.mov(0, 5))],
     lambda model: (model["proven"].pop("cellJ"), model["facts"].remove(("cellJ", "cell", "two.call", 0)),
                    model["facts"].remove(("refPointer", "reference", "two.call", 1))))
case("nine-blocks-before-the-call", "with more than eight none is looked at by itself",
     [("p2", H.cbnz(10, "many.call"))], lambda model: none_of(model, "many.call", "cellK", "cellL"))
# mov x1, x5
case("reference-lost-on-the-back-edge", "the path from below has a cell and no reference", [("p4", H.mov(1, 5))],
     lambda model: (model["proven"].pop("cellT"), model["facts"].remove(("cellT", "cell", "loop.call", 0)),
                    model["facts"].remove(("refPointer", "reference", "loop.call", 1))))
