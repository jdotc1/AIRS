#!/usr/bin/env python3
"""Write cases.json and the hand-made image of the reader of calls through parameters. Needs no tool.

The image is assembled word by word with the helpers of the slot call cases. Each case writes other words into a
few functions, or changes a pointer, a word or the export trie, and states what
docs/swift/SWIFT_PARAMETER_CALLS_CONTRACT.md says about the result: every function with a parameter, every
parameter with its calls, callers, pairs and state, and how the other branches are counted. From these statements a
document follows by ordering and counting alone. No reader is run.

    python3 cases.py              # images/synthetic-parameter-calls.macho and cases.json
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


G = load("swift_slot_calls_cases", HERE.parent / "swift-slot-calls" / "cases.py")
At, RET, NOP, SP, XZR, B = G.At, G.RET, G.NOP, G.SP, G.XZR, G.B
adr, adrp, ldr, ldr_lo, mov, movz, blr, br, blraaz, bl, b, cbz, signing = (
    G.adr, G.adrp, G.ldr, G.ldr_lo, G.mov, G.movz, G.blr, G.br, G.blraaz, G.bl, G.b, G.cbz, G.signing)
add = G.add

IMAGE = "synthetic-parameter-calls"

# The committed images of the slot calls whose document of this kind the two readers must agree on, too. In them
# function values are passed, handed on and called.
SLOT_CALL_IMAGES = (
    *(f"closures-{name}" for name in ("arm64e", "o", "o-macos11", "o-nowmo", "onone", "osize")),
    *(f"passing-{name}" for name in ("arm64e", "o", "osize")),
    *(f"pairs-{name}" for name in ("arm64e", "o", "osize")),
    *(f"functions-{name}" for name in ("o", "o-macos11", "onone", "osize")),
    "synthetic-functions", "synthetic-functions-arm64e",
)


class Full(list):
    """Words that fill the room of a function: no `RET` is added behind them."""
    full = True


TRAP = 0xD4200000  # brk #0

# STP and LDP of x29, x30 and of x20, x30 around a call.
SAVE, LOAD, SAVE20, LOAD20 = 0xA9BF7BFD, 0xA8C17BFD, 0xA9BF7BF4, 0xA8C17BF4


class Full(list):
    """A function that fills its room: the padding adds no RET."""

    full = True


def cmp0(n):
    """CMP Xn, #0."""
    return 0xF100001F | n << 5


def csel(d, n, m, condition=0):
    return 0x9A800000 | m << 16 | condition << 12 | n << 5 | d


# ------------------------------------------------------------------ the image

ROOMS = {"f": 16, "g": 16, "h": 16, "k": 16, "m": 16, "n": 16, "decl": 16, "acc": 16, "fan": 140, "wide": 264}
LEAVES = [f"l{i:02}" for i in range(65)]
ORDER = ["f", "g", "h", "k", "m", "n", "decl", "acc", "fan", "wide", "t1", "t2", "t3", *LEAVES]
# `t3` reads x20: it takes a context. Every other target only returns.
BASE_BODIES = {"t3": [ldr(0, 20), RET]}
G.SIZES.update(ROOMS)


def layout(at):
    image = G.Image()
    section = image.section
    types, strings = section("__TEXT", "__swift5_types", 4), section("__TEXT", "__swift5_reflstr", 1)
    text, const = section("__TEXT", "__text", 4), section("__TEXT", "__const", 8)
    got, data = section("__DATA_CONST", "__got", 8), section("__DATA", "__data", 8)
    for name in ORDER:
        text.label(name)
        words = BASE_BODIES.get(name, [] if name in ROOMS else [RET])
        text.raw(G.encoded(name, words, at.get(name, 0), at))
    strings.label("name.demo").text("Demo")
    const.label("module").u32(0).rel(None).rel("name.demo")
    # A class with two methods whose one implementation is `decl`, as after the linker folded them.
    strings.label("name.Pair").text("Pair")
    const.align(4).label("Pair").u32(0x80000050).rel("module").rel("name.Pair")
    const.rel(None).rel(None).rel(None).u32(3, 12, 2, 0, 0)
    const.u32(10, 2).u32(0x10).rel("decl").u32(0x10).rel("decl")
    types.label("rec.Pair").rel("Pair")
    # A struct whose accessor is `acc`: only this record gives the address.
    strings.label("name.Lone").text("Lone")
    const.align(4).label("Lone").u32(0x51).rel("module").rel("name.Lone")
    const.rel("acc").rel(None).u32(0, 0)
    types.label("rec.Lone").rel("Lone")
    const.label("spare").u32(0)
    got.label("slot.free").bind("_lib_free")
    data.label("ptr").rebase("t1")
    return image


class Assembled(G.Assembled):
    order, bodies, outside = ORDER, BASE_BODIES, 0

    def __init__(self):
        first = layout({}).build()
        built = layout(first.addresses).build()
        assert built.addresses == first.addresses
        self.at, data = built.addresses, bytearray(built.data)
        self.data = data
        struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G.PURE)
        starts, previous = bytearray(), B.BASE
        for name in ORDER:
            starts += G.uleb(self.at[name] - previous)
            previous = self.at[name]
        starts += b"\0"
        starts += bytes(-len(starts) % 8)
        self.trie_at = len(data) + len(starts)
        for number, blob in ((0x26, bytes(starts)), (0x29, b""), (0x80000033, b"")):
            struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
            data += blob
        data += bytes(G.TRIE_ROOM)
        linkedit = self.segment("__LINKEDIT")
        struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])


A = Assembled()


# ------------------------------------------------------------------ what a case states
# A place is "function.label" for a named word, or the name of a function or of a label of the image.
# A value is (kind, what, from, register). `from` is None where the parameter has no context register.


def _value(kind, what, context):
    if isinstance(context, tuple):
        return kind, what, context[0], context[1]
    return kind, what, context, None


def F(name, context=None):
    return _value("function", name, context)


def I(symbol, context=None):
    return _value("import", symbol, context)


def NULL(context=None):
    return _value("null", None, context)


def PAR(register, context=None):
    return _value("parameter", register, context)


def U(reason, context=None):
    return _value("unknown", reason, context)


def caller(at, form, *values):
    return at, form, values


def call(at, form="br", **observed):
    return at, form, observed


def P(register, state="closed", reason=None, calls=(), handed=(), callers=(), functions=(), symbols=(), null=False,
      context=None, ambiguous=False, pairs=(), unknown_at=(), limit=False, pairs_over=False):
    """`context`: the context register; `pairs`: (value, place of the call where the context word was taken)."""
    return dict(register=register, state=state, reason=reason, calls=calls, handed=handed, callers=callers,
                functions=functions, symbols=symbols, null=null, context=context, ambiguous=ambiguous, pairs=pairs,
                unknown_at=unknown_at, limit=limit, pairs_over=pairs_over)


def function(name, *parameters, condition=None, at=None):
    return dict(name=name, parameters=parameters, condition=condition, at=at)


# ------------------------------------------------------------------ a document

KINDS = ("function", "import", "null", "parameter", "unknown")
FROM = (None, "null", "new", "loaded", "ownContext", "argument", "unpaired", "unknown")
KEY = {"function": "address", "import": "symbol", "parameter": "register", "unknown": "reason"}


def value_order(value):
    kind, what, context, register = value
    return KINDS.index(kind), what, FROM.index(context), -1 if register is None else register


def document(stated, places, not_covered=(), elsewhere=()):
    def address(place):
        return hex(places[place])

    def written(value):
        kind, what, _, _ = value
        what = places[what] if kind == "function" else what
        return {"kind": kind, **({} if kind == "null" else {KEY[kind]: hex(what) if kind == "function" else what})}

    def resolved(value):
        kind, what, context, register = value
        return kind, places[what] if kind == "function" else what, context, register

    counts = {"sites": 0, "outsideFunctions": 0, "calls": 0, "callsComplete": 0, "callsOpen": {},
              "notCovered": dict(not_covered), "elsewhere": dict(elsewhere), "functions": 0, "internal": 0,
              "parameters": 0, "state": {}, "callers": 0, "passes": {}}
    functions = []
    for item in sorted(stated, key=lambda item: places[item["name"]]):
        internal = item["condition"] is None
        made = {"address": address(item["name"]), "internal": internal, "parameters": []}
        if not internal:
            made["condition"] = item["condition"]
            if item["at"]:
                made["at"] = address(item["at"])
        counts["functions"] += 1
        counts["internal"] += internal
        for p in sorted(item["parameters"], key=lambda p: p["register"]):
            complete = p["state"] in ("closed", "closedButForImports")
            assert complete == (p["reason"] is None), (item["name"], p["register"])
            assert internal != (p["state"] == "notInternal")
            targets = len(p["functions"]) + len(p["symbols"])
            summary = {"functions": [hex(v) for v in sorted(places[n] for n in p["functions"])],
                       "symbols": sorted(p["symbols"])}
            if p["null"]:
                summary["null"] = True
            reason = {} if complete else {"openReason": p["reason"]}
            parameter = {"register": p["register"], "state": p["state"], "complete": complete, **reason,
                         "summary": summary}
            if p["limit"]:
                parameter["limit"] = True
            if p["pairs_over"]:
                parameter["pairsOverLimit"] = True
            if p["context"] is not None:
                parameter["contextRegister"] = p["context"]
            if p["ambiguous"]:
                parameter["contextAmbiguous"] = True
            if not internal:
                parameter["moreCallers"] = True
            if p["unknown_at"]:
                parameter["unknownAt"] = [hex(v) for v in sorted(places[n] for n in p["unknown_at"])]
            if p["context"] is not None and not p["limit"] and not p["pairs_over"]:
                found = {(resolved(v), places[at] if at else -1) for v, at in p["pairs"]}
                parameter["pairs"] = [
                    {**({"kind": k} if k == "null" else {"kind": k, KEY[k]: hex(w) if k == "function" else w}),
                     "from": c, **({} if r is None else {"register": r}), **({} if at < 0 else {"at": hex(at)})}
                    for (k, w, c, r), at in sorted(found, key=lambda x: (
                        KINDS.index(x[0][0]), x[0][1] or 0, FROM.index(x[0][2]),
                        -1 if x[0][3] is None else x[0][3], x[1]))]
            parameter["calls"] = []
            for at, form, observed in sorted(p["calls"], key=lambda c: places[c[0]]):
                row = {"address": address(at), "form": form, "targetCount": targets, "complete": complete, **reason}
                observed = dict(observed)
                signed = observed.pop("authenticated", False)
                if signed or form.startswith(("blraa", "blrab", "braa", "brab")):
                    row["authenticated"] = True
                if observed.get("x20") == "pair":
                    row["contextRegister"] = p["register"] + 1
                if observed:
                    row["observed"] = {"basis": "proven", **observed}
                parameter["calls"].append(row)
                counts["calls"] += 1
                if complete:
                    counts["callsComplete"] += 1
                else:
                    counts["callsOpen"][p["reason"]] = counts["callsOpen"].get(p["reason"], 0) + 1
            parameter["handedOn"] = [
                {"at": hex(at), "function": hex(to), "register": register} for at, to, register in
                sorted({(places[at], places[to], register) for at, to, register in p["handed"]})]
            parameter["callers"] = []
            for at, form, values in sorted(p["callers"], key=lambda c: places[c[0]]):
                passes = []
                for value in sorted({resolved(v) for v in values}, key=value_order):
                    kind, what, context, register = value
                    row = {"kind": kind}
                    if kind != "null":
                        row[KEY[kind]] = hex(what) if kind == "function" else what
                    if context is not None:
                        row["context"] = {"from": context, **({} if register is None else {"register": register})}
                    passes.append(row)
                    counts["passes"][kind] = counts["passes"].get(kind, 0) + 1
                holder = at.split(".")[0]
                parameter["callers"].append({"at": address(at), "function": address(holder), "form": form,
                                             "passes": passes})
                counts["callers"] += 1
            counts["parameters"] += 1
            counts["state"][p["state"]] = counts["state"].get(p["state"], 0) + 1
            made["parameters"].append(parameter)
        functions.append(made)
    counts["sites"] = counts["calls"] + sum(counts["notCovered"].values()) + sum(counts["elsewhere"].values())
    return {"kind": "airs.swift-parameter-calls", "schemaVersion": 1, "model": "swift-parameter-calls-v1",
            "slotCallModel": "swift-slot-calls-v26", "flowModel": "swift-slot-flow-v14",
            "slotModel": "swift-dispatch-slots-v4", "metadataModel": "swift-runtime-metadata-v2",
            "functionModel": "swift-function-map-v1", "counts": counts, "functions": functions}


CASES: list[dict] = []


def case(name, rule, why, bodies, functions=(), edits=(), not_covered=(), elsewhere=()):
    assert all(made["name"] != name for made in CASES), f"two cases are named {name}"
    flat = []
    for edit in edits:
        flat += edit if edit and isinstance(edit[0], list) else [edit]
    places = dict(A.at)
    for where, items in bodies.items():
        flat.append(A.code(where, items))
        for index, (label, _, _) in enumerate(G.walk(G.padded(where, items))):
            if label:
                places[f"{where}.{label}"] = A.at[where] + 4 * index
    CASES.append({"name": name, "image": IMAGE, "rule": rule, "why": why, "edits": flat,
                  "document": document(functions, places, not_covered, elsewhere)})


# ------------------------------------------------------------------ the words that many cases use

CALLS_X0 = [At("s", br(0))]                                             # calls x0 by a jump
PAIR = [SAVE20, mov(20, 1), At("s", blr(0)), LOAD20, RET]               # calls x0 with x1 as context


def passes_to(target, *words):
    """The words, then a jump to `target` named `j`."""
    return [*words, At("j", b(target))]


def plain_call(where="f.s", form="br"):
    return call(where, form)


def pair_call(where="f.s"):
    return call(where, "blr", x20="pair")


def closed_f(*values, functions=("t1",), **keys):
    """`f` calls x0; `m.j` is its only caller."""
    return function("f", P(0, calls=[plain_call()], callers=[caller("m.j", "b", *values)], functions=functions,
                           **keys))


def open_f(condition, reason, at=None, name="f"):
    """`name` calls x0, is passed t1 by `m.j`, and is not internal."""
    return function(name, P(0, "notInternal", reason, calls=[plain_call(f"{name}.s")],
                            callers=[caller("m.j", "b", F("t1"))], functions=["t1"]), condition=condition, at=at)


TO_F = passes_to("f", adr(0, "t1"))


# ------------------------------------------------------------------ callers and values

case("one-caller", "2 3 5", "an internal function with one caller that passes one function: closed",
     {"f": CALLS_X0, "m": TO_F}, [closed_f(F("t1"))])

case("two-callers-and-a-conditional-branch", "2 3", "a BL and a CBZ to the start are both direct calls",
     {"f": CALLS_X0, "m": [adr(0, "t1"), At("a", bl("f")), adr(0, "t2"), At("c", cbz(1, "f")), RET]},
     [function("f", P(0, calls=[plain_call()], functions=["t1", "t2"],
                      callers=[caller("m.a", "bl", F("t1")), caller("m.c", "conditional", F("t2"))]))])

case("a-function-and-null", "3 5", "null arrives beside a function: closed, and the summary says null",
     {"f": CALLS_X0, "m": [adr(0, "t1"), At("a", bl("f")), movz(0), At("j", b("f"))]},
     [function("f", P(0, calls=[plain_call()], functions=["t1"], null=True,
                      callers=[caller("m.a", "bl", F("t1")), caller("m.j", "b", NULL())]))])

case("an-imported-function", "3 5", "a fixed import arrives: complete, and not all of it is in the image",
     {"f": CALLS_X0, "m": [adr(0, "t1"), At("a", bl("f")), adrp(8, "slot.free"), ldr_lo(0, 8, "slot.free"),
                           At("j", b("f"))]},
     [function("f", P(0, "closedButForImports", calls=[plain_call()], functions=["t1"], symbols=["lib_free"],
                      callers=[caller("m.a", "bl", F("t1")), caller("m.j", "b", I("lib_free"))]))])

case("a-parameter-overwritten-before-the-call", "2 3 5",
     "`g` writes x0 before it calls `f`: it hands nothing on, and its value is not followed",
     {"f": CALLS_X0, "g": passes_to("f", ldr(0, 1)), "h": passes_to("f", adr(0, "t1")),
      "m": passes_to("g", adr(0, "t2"))},
     [function("f", P(0, "unknownCaller", "notFollowed", calls=[plain_call()], functions=["t1"],
                      callers=[caller("g.j", "b", U("loaded")), caller("h.j", "b", F("t1"))], unknown_at=["g.j"]))])

case("a-parameter-overwritten-on-one-way", "2 6", "one way writes x0 before the call: the origin is lost",
     {"f": [SAVE, cbz(1, "s"), ldr(0, 2), At("s", blr(0)), LOAD, RET], "m": TO_F},
     not_covered={"lost": 1})

case("a-select-of-two-parameters", "6", "the target is x0 or x1: no plain parameter",
     {"f": [SAVE, cmp0(2), csel(8, 0, 1), At("s", blr(8)), LOAD, RET],
      "m": passes_to("f", adr(0, "t1"), adr(1, "t2"))},
     not_covered={"select": 1})

case("handed-on", "2 3 5", "`g` only hands x0 on; both have the parameter",
     {"f": CALLS_X0, "g": passes_to("f"), "m": passes_to("g", adr(0, "t1"))},
     [function("f", P(0, calls=[plain_call()], callers=[caller("g.j", "b", PAR(0))], functions=["t1"])),
      function("g", P(0, handed=[("g.j", "f", 0)], callers=[caller("m.j", "b", F("t1"))], functions=["t1"]))])

case("a-thunk-that-swaps-registers", "2 3 5", "x1 of the thunk is x0 of `f`; x0 of the thunk is no parameter",
     {"f": CALLS_X0, "g": passes_to("f", mov(8, 0), mov(0, 1), mov(1, 8)),
      "m": passes_to("g", adr(0, "t2"), adr(1, "t1"))},
     [function("f", P(0, calls=[plain_call()], callers=[caller("g.j", "b", PAR(1))], functions=["t1"])),
      function("g", P(1, handed=[("g.j", "f", 0)], callers=[caller("m.j", "b", F("t1"))], functions=["t1"]))])

WAYS = [cbz(2, "else"), adr(0, "t1"), b("join"), At("else", adr(0, "t2")), At("join", bl("f"))]
case("two-ways-in-one-caller", "3 way by way", "two ways bring two functions to one BL: both arrive",
     {"f": CALLS_X0, "m": WAYS},
     [function("f", P(0, calls=[plain_call()], functions=["t1", "t2"],
                      callers=[caller("m.join", "bl", F("t1"), F("t2"))]))])

# ------------------------------------------------------------------ pointer and context

case("two-ways-two-pairs", "3 4", "each way keeps its function with its context: (t1, null) and (t2, loaded) only",
     {"f": PAIR, "m": [cbz(2, "else"), adr(0, "t1"), movz(1), b("join"), At("else", adr(0, "t2")), ldr(1, 3),
                       At("join", bl("f"))]},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("m.join", "bl", F("t1", "null"), F("t2", "loaded"))],
                      pairs=[(F("t1", "null"), "m.join"), (F("t2", "loaded"), "m.join")]))])

case("two-callers-two-pairs", "4", "one caller's function never goes with the other's context",
     {"f": PAIR, "m": passes_to("f", adr(0, "t1"), movz(1)), "n": passes_to("f", adr(0, "t2"), mov(1, 20))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("m.j", "b", F("t1", "null")), caller("n.j", "b", F("t2", "ownContext"))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "ownContext"), "n.j")]))])

case("pairs-through-handing-on", "4", "the context goes with the function through a function that hands both on",
     {"f": PAIR, "g": passes_to("f"), "m": passes_to("g", adr(0, "t1"), movz(1)),
      "n": passes_to("g", adr(0, "t2"), ldr(1, 5))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("g.j", "b", PAR(0, ("argument", 1)))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "loaded"), "n.j")])),
      function("g", P(0, handed=[("g.j", "f", 0)], functions=["t1", "t2"], context=1,
                      callers=[caller("m.j", "b", F("t1", "null")), caller("n.j", "b", F("t2", "loaded"))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "loaded"), "n.j")]))])

case("pairs-through-a-thunk-that-swaps", "4", "the thunk takes the context in x0 and the function in x1",
     {"f": PAIR, "g": passes_to("f", mov(8, 0), mov(0, 1), mov(1, 8)), "m": passes_to("g", adr(1, "t1"), movz(0)),
      "n": passes_to("g", adr(1, "t2"), ldr(0, 5))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("g.j", "b", PAR(1, ("argument", 0)))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "loaded"), "n.j")])),
      function("g", P(1, handed=[("g.j", "f", 0)], functions=["t1", "t2"], context=0,
                      callers=[caller("m.j", "b", F("t1", "null")), caller("n.j", "b", F("t2", "loaded"))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "loaded"), "n.j")]))])

case("a-context-from-the-caller-of-the-caller", "4", "`m` passes on as context what `k` gave it in x2",
     {"f": PAIR, "m": passes_to("f", adr(0, "t1"), mov(1, 2)), "k": passes_to("m", movz(2))},
     [function("f", P(0, calls=[pair_call()], functions=["t1"], context=1,
                      callers=[caller("m.j", "b", F("t1", ("argument", 2)))],
                      pairs=[(F("t1", "null"), "k.j")]))])

case("two-contexts-registers", "4", "one function hands x0 on with x1 and with x2: its pairing is not one register",
     {"f": PAIR, "k": PAIR,
      "g": [cbz(3, "other"), At("j", b("f")), At("other", mov(1, 2)), At("i", b("k"))],
      "m": passes_to("g", adr(0, "t1"), movz(1), ldr(2, 5))},
     [function("f", P(0, calls=[pair_call()], functions=["t1"], context=1,
                      callers=[caller("g.j", "b", PAR(0, ("argument", 1)))], pairs=[(F("t1", "null"), "m.j")])),
      function("k", P(0, calls=[pair_call("k.s")], functions=["t1"], context=1,
                      callers=[caller("g.i", "b", PAR(0, ("argument", 2)))], pairs=[(F("t1", "loaded"), "m.j")])),
      function("g", P(0, handed=[("g.j", "f", 0), ("g.i", "k", 0)], functions=["t1"], ambiguous=True,
                      callers=[caller("m.j", "b", F("t1"))]))])

case("two-selects-of-one-condition", "4", "both registers are selects of one condition: arm by arm",
     {"f": PAIR, "m": passes_to("f", cmp0(2), adr(8, "t1"), adr(9, "t2"), ldr(10, 3), csel(0, 8, 9),
                                csel(1, XZR, 10))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("m.j", "b", F("t1", "null"), F("t2", "loaded"))],
                      pairs=[(F("t1", "null"), "m.j"), (F("t2", "loaded"), "m.j")]))])

case("two-selects-of-two-conditions", "4", "two joined words and no pairing: unpaired, never the four products",
     {"f": PAIR, "m": passes_to("f", cmp0(2), adr(8, "t1"), adr(9, "t2"), mov(10, 4), csel(0, 8, 9), cmp0(3),
                                csel(1, XZR, 10))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("m.j", "b", F("t1", "unpaired"), F("t2", "unpaired"))],
                      pairs=[(F("t1", "unpaired"), "m.j"), (F("t2", "unpaired"), "m.j")]))])

case("a-way-that-cannot-be-followed-back", "3 way by way",
     "one way lacks the context and its place further back is refused: it keeps its function",
     {"f": PAIR, "m": [cbz(2, "else"), adr(0, "t1"), mov(1, XZR), b("join"), At("else", adr(0, "t2")), add(1, 3, 4),
                       At("join", bl("f"))]},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("m.join", "bl", F("t1", "null"), F("t2", "unknown"))],
                      pairs=[(F("t1", "null"), "m.join"), (F("t2", "unknown"), "m.join")]))])

case("one-way-hands-on-and-one-passes", "4 the order", "the context register of `g` comes from the way that hands on",
     {"f": PAIR, "g": [cbz(2, "join"), adr(0, "t1"), movz(1), At("join", b("f"))],
      "m": passes_to("g", adr(0, "t2"), mov(1, 20))},
     [function("f", P(0, calls=[pair_call()], functions=["t1", "t2"], context=1,
                      callers=[caller("g.join", "b", F("t1", "null"), PAR(0, ("argument", 1)))],
                      pairs=[(F("t1", "null"), "g.join"), (F("t2", "ownContext"), "m.j")])),
      function("g", P(0, handed=[("g.join", "f", 0)], functions=["t2"], context=1,
                      callers=[caller("m.j", "b", F("t2", "ownContext"))],
                      pairs=[(F("t2", "ownContext"), "m.j")]))])


def many(count):
    """`wide` passes t1 with no context to `h` by `count` conditional branches, which change no register."""
    return [adr(0, "t1"), movz(1), *[At(f"c{i}", cbz(9, "h")) for i in range(count)], RET]


case("more-pairs-than-a-row-holds", "5 limits of the pairs",
     "257 calls of a helper that hands on: 257 pairs, which are dropped; the targets stay complete",
     {"f": PAIR, "h": passes_to("f"), "wide": many(257)},
     [function("f", P(0, calls=[pair_call()], functions=["t1"], context=1, pairs_over=True,
                      callers=[caller("h.j", "b", PAR(0, ("argument", 1)))])),
      function("h", P(0, handed=[("h.j", "f", 0)], functions=["t1"], context=1, pairs_over=True,
                      callers=[caller(f"wide.c{i}", "conditional", F("t1", "null")) for i in range(257)]))])

# ------------------------------------------------------------------ circles

CIRCLE = {"g": [cbz(1, "s"), At("j", b("h")), At("s", br(0))], "h": passes_to("g")}

case("a-circle-with-an-entry", "5 the walk", "two functions hand x0 to each other; what enters one is in both",
     {**CIRCLE, "m": passes_to("g", adr(0, "t1"))},
     [function("g", P(0, calls=[plain_call("g.s")], handed=[("g.j", "h", 0)], functions=["t1"],
                      callers=[caller("h.j", "b", PAR(0)), caller("m.j", "b", F("t1"))])),
      function("h", P(0, handed=[("h.j", "g", 0)], functions=["t1"], callers=[caller("g.j", "b", PAR(0))]))])

case("a-circle-that-nothing-enters", "5 condition 6", "the two only call each other: neither is internal",
     CIRCLE,
     [function("g", P(0, "notInternal", "noCaller", calls=[plain_call("g.s")], handed=[("g.j", "h", 0)],
                      callers=[caller("h.j", "b", PAR(0))], unknown_at=["h.j"]), condition=6),
      function("h", P(0, "notInternal", "noCaller", handed=[("h.j", "g", 0)],
                      callers=[caller("g.j", "b", PAR(0))], unknown_at=["g.j"]), condition=6)])

case("a-loop-to-its-own-start", "5 condition 6", "only its own conditional branch leads to `g`",
     {"f": CALLS_X0, "m": passes_to("f", adr(0, "t1")),
      "g": [ldr(1, 1), At("l", cbz(1, "g")), At("j", b("f"))]},
     [function("f", P(0, "unknownCaller", "noCaller", calls=[plain_call()], functions=["t1"], unknown_at=["g.j"],
                      callers=[caller("m.j", "b", F("t1")), caller("g.j", "b", PAR(0))])),
      function("g", P(0, "notInternal", "noCaller", handed=[("g.l", "g", 0), ("g.j", "f", 0)], unknown_at=["g.l"],
                      callers=[caller("g.l", "conditional", PAR(0))]), condition=6)])

case("a-loop-that-passes-null", "5 condition 6", "what `g` passes to itself is listed, and it does not close the row",
     {"f": CALLS_X0, "m": passes_to("f", adr(0, "t1")),
      "g": [cbz(2, "x"), movz(0), At("s", b("g")), At("x", b("f"))]},
     [function("f", P(0, "unknownCaller", "noCaller", calls=[plain_call()], functions=["t1"], null=True,
                      unknown_at=["g.x"], callers=[caller("m.j", "b", F("t1")), caller("g.x", "b", PAR(0))])),
      function("g", P(0, "notInternal", "noCaller", handed=[("g.x", "f", 0)], null=True,
                      callers=[caller("g.s", "b", NULL())]), condition=6)])

case("a-return-or-an-address", "3", "x0 is what `g` returns on one way and an address on the other, then called and passed",
     {"f": CALLS_X0, "g": Full([adr(0, "t1"), RET, *[TRAP] * 14]),
      "m": [SAVE20, cbz(1, "e"), bl("g"), b("j"), At("e", adr(0, "t2")), At("j", mov(20, 0)), blr(0),
            mov(0, 20), LOAD20, At("k", b("f"))]},
     [function("f", P(0, calls=[plain_call()], functions=["t1", "t2"],
                      callers=[caller("m.k", "b", F("t1"), F("t2"))]))],
     not_covered={"lost": 1})

case("a-recursion-that-permutes", "2 5", "`f` calls itself with x0 and x1 swapped: each holds both",
     {"f": [SAVE, cbz(2, "s"), mov(8, 0), mov(0, 1), mov(1, 8), At("r", bl("f")), LOAD, RET,
            At("s", blr(0)), LOAD, RET],
      "m": passes_to("f", adr(0, "t1"), adr(1, "t2"))},
     [function("f",
               P(0, calls=[plain_call(form="blr")], handed=[("f.r", "f", 1)], functions=["t1", "t2"],
                 callers=[caller("f.r", "bl", PAR(1)), caller("m.j", "b", F("t1"))]),
               P(1, handed=[("f.r", "f", 0)], functions=["t1", "t2"],
                 callers=[caller("f.r", "bl", PAR(0)), caller("m.j", "b", F("t2"))]))])

# ------------------------------------------------------------------ callers that are not all known

case("a-caller-that-is-never-called", "5", "`g` hands its x0 on and nothing calls `g`",
     {"f": CALLS_X0, "g": passes_to("f")},
     [function("f", P(0, "unknownCaller", "noCaller", calls=[plain_call()], callers=[caller("g.j", "b", PAR(0))],
                      unknown_at=["g.j"])),
      function("g", P(0, "notInternal", "noCaller", handed=[("g.j", "f", 0)]), condition=5)])

case("a-caller-that-is-exported", "5", "what is seen to arrive through `g` is listed, and others can call `g`",
     {"f": CALLS_X0, "g": passes_to("f"), "m": passes_to("g", adr(0, "t1"))},
     [function("f", P(0, "unknownCaller", "exported", calls=[plain_call()], callers=[caller("g.j", "b", PAR(0))],
                      functions=["t1"], unknown_at=["g.j"])),
      function("g", P(0, "notInternal", "exported", handed=[("g.j", "f", 0)], functions=["t1"],
                      callers=[caller("m.j", "b", F("t1"))]), condition=2)],
     edits=[A.trie(G.trie([("_g", G.export(A.offset("g")))]))])

case("a-pointer-to-the-function", "5 condition 1", "a pointer slot holds the function",
     {"f": CALLS_X0, "m": TO_F}, [open_f(1, "addressTaken", "ptr")], edits=[A.rebase("ptr", "f")])

case("the-address-in-code", "5 condition 1", "a dead end of code takes the address",
     {"f": CALLS_X0, "m": TO_F, "n": [At("a", adr(0, "f")), RET]}, [open_f(1, "addressTaken", "n.a")])

case("a-relative-word", "5 condition 3", "a word outside the code leads to the function",
     {"f": CALLS_X0, "m": TO_F}, [open_f(3, "addressTaken", "spare")], edits=[A.rel("spare", "f")])

case("two-declarations-at-one-address", "5 condition 1", "a function that the linker folded out of two methods",
     {"decl": CALLS_X0, "m": passes_to("decl", adr(0, "t1"))}, [open_f(1, "addressTaken", name="decl")])

case("an-address-in-a-proven-record", "5 condition 1", "only the record of a struct gives the address",
     {"acc": CALLS_X0, "m": passes_to("acc", adr(0, "t1"))}, [open_f(1, "addressTaken", name="acc")])

case("no-caller-at-all", "2 5", "the function calls x0 and nothing branches to it",
     {"f": CALLS_X0}, [function("f", P(0, "notInternal", "noCaller", calls=[plain_call()]), condition=5)])

case("a-branch-into-the-middle", "2 6", "a function with another entry is not read and has no parameter",
     {"f": [NOP, At("s", br(0))], "m": [adr(0, "t1"), At("a", bl("f")), b("f", 4)]},
     not_covered={"otherEntry": 1})

case("a-caller-with-another-entry", "3 5", "a caller that is not read passes an unknown value",
     {"f": CALLS_X0, "g": [NOP, At("j", b("f"))], "h": passes_to("f", adr(0, "t1")), "m": [b("g", 4)]},
     [function("f", P(0, "notInternal", "callerNotRead", calls=[plain_call()], functions=["t1"],
                      callers=[caller("g.j", "b", U("otherEntry")), caller("h.j", "b", F("t1"))],
                      unknown_at=["g.j"]), condition=5, at="g.j")])

case("a-caller-in-dead-code", "3", "a BL behind a RET knows nothing of x0",
     {"f": CALLS_X0, "m": [adr(0, "t1"), At("j", bl("f")), RET, At("d", bl("f"))]},
     [function("f", P(0, "unknownCaller", "unknownCaller", calls=[plain_call()], functions=["t1"],
                      callers=[caller("m.j", "bl", F("t1")), caller("m.d", "bl", U("notTracked"))],
                      unknown_at=["m.d"]))])

case("from-the-async-context-and-from-the-stack", "3 5",
     "a later part of an async caller loads the word from its context; another caller from its stack arguments",
     {"f": CALLS_X0, "m": passes_to("f", ldr(0, 22, 16)), "n": passes_to("f", ldr(0, SP))},
     [function("f", P(0, "unknownCaller", "notFollowed", calls=[plain_call()],
                      callers=[caller("m.j", "b", U("context")), caller("n.j", "b", U("stackArgument"))],
                      unknown_at=["m.j", "n.j"]))])

case("signed-and-authenticated", "3", "a PAC word keeps the term; an AUT word leaves a mark that states nothing",
     {"f": [SAVE, At("s", blraaz(0)), LOAD, RET],
      "m": [adr(0, "t1"), signing(0, 0), At("a", bl("f")), adr(0, "t2"), signing(4, 0), At("j", b("f"))]},
     [function("f", P(0, "unknownCaller", "unknownCaller", calls=[plain_call(form="blraaz")], functions=["t1"],
                      callers=[caller("m.a", "bl", F("t1")), caller("m.j", "b", U("authenticated"))],
                      unknown_at=["m.j"]))])

case("an-authentication-before-the-call", "1 8", "the branch does not authenticate, the word before it does",
     {"f": [SAVE, signing(4, 0), At("s", blr(0)), LOAD, RET], "m": TO_F},
     [function("f", P(0, calls=[call("f.s", "blr", authenticated=True)], functions=["t1"],
                      callers=[caller("m.j", "b", F("t1"))]))])

case("the-result-of-a-call", "3", "what a function returns is followed as P follows it",
     # The factory has one RET: a RET that nothing reaches would be an exit with nothing known.
     {"f": CALLS_X0, "n": Full([adr(0, "t1"), *[NOP] * 14, RET]), "m": [bl("n"), At("j", b("f"))]},
     [closed_f(F("t1"))])

# ------------------------------------------------------------------ observed, not covered and limits

case("what-is-observed", "7", "the target reads x20, x21 is cleared before the call and tested behind it",
     {"f": [SAVE, mov(21, XZR), At("s", blr(0)), cbz(21, "out"), At("out", LOAD), RET],
      "m": passes_to("f", adr(0, "t3"))},
     [function("f", P(0, calls=[call("f.s", "blr", x20="targets", **{"from": "ownContext"}, errorCleared=True,
                                     errorTested=True)],
                      functions=["t3"], callers=[caller("m.j", "b", F("t3"))]))])


def framed(*words, target=8):
    return [SAVE, *words, At("s", blr(target)), LOAD, RET]


case("branches-that-are-counted-only", "6", "one branch of each kind that has no parameter",
     {"f": framed(ldr(8, 0, 16)),                              # a field of what x0 held
      "g": framed(ldr(8, 20, 16)),                             # out of a capture box or self
      "h": framed(ldr(8, 22, 16)),                             # out of the async context
      "k": framed(ldr(8, SP, 16)),                             # the first stack argument
      "m": framed(cmp0(2), csel(8, 0, 1)),
      "n": framed(ldr(8, 9)),                                  # out of a register that nothing is known of
      "decl": framed(adrp(8, "ptr"), ldr_lo(8, 8, "ptr")),     # a word out of a global: its origin is not kept
      "fan": framed(movz(8)),                                   # a constant
      "acc": framed(adrp(8, "slot.free"), ldr_lo(8, 8, "slot.free"))},
     not_covered={"field": 1, "captureBox": 1, "asyncContext": 1, "stackArgument": 1, "select": 1, "lost": 2},
     elsewhere={"notReceived": 1, "notPointer": 1})


def fan(count):
    """`fan` passes `count` leaves to `f`, one BL each."""
    words = [SAVE]
    for i in range(count):
        words += [adr(0, LEAVES[i]), At(f"c{i}", bl("f"))]
    return [*words, LOAD, RET]


def from_fan(count):
    return [caller(f"fan.c{i}", "bl", F(LEAVES[i])) for i in range(count)]


case("64-targets", "5 limits", "the most targets that a row holds",
     {"f": CALLS_X0, "fan": fan(64)},
     [function("f", P(0, calls=[plain_call()], callers=from_fan(64), functions=LEAVES[:64]))])

case("65-targets", "5 limits", "one more: no list, not complete",
     {"f": CALLS_X0, "fan": fan(65)},
     [function("f", P(0, "overLimit", "limit", calls=[plain_call()], callers=from_fan(65), limit=True))])


# ------------------------------------------------------------------ the files


def files():
    def line(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    lines = ['{"kind":"airs.swift-parameter-calls-cases","schemaVersion":1,',
             f'"slotCallImages":{line(list(SLOT_CALL_IMAGES))},',
             f'"images":{{{json.dumps(IMAGE)}:{line(document([], dict(A.at)))}}},',
             '"cases":[']
    lines += [line(made) + "," for made in CASES]
    lines[-1] = lines[-1][:-1] + "]}"
    return {f"images/{IMAGE}.macho": bytes(A.data), "cases.json": ("\n".join(lines) + "\n").encode()}


if __name__ == "__main__":
    for name, data in files().items():
        (HERE / name).parent.mkdir(parents=True, exist_ok=True)
        (HERE / name).write_bytes(data)
    print(f"{len(CASES)} cases")
