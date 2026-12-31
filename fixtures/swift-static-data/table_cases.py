"""The sixth hand-made image of the static data reader: jump tables, async function pointers and what the
flow needs for them.

As in object_cases.py, the image is assembled word by word, what the contract says about it is written
out here, and each case states what a change of the image changes. No reader is run. cases.py writes what
this file makes; it is not run by itself.

A table branch of the image is stated by its function and the labels of its words. The records and the
facts follow from what is stated for each table.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("swift_static_table_helpers", HERE / "cases.py")
H = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = H
spec.loader.exec_module(H)

B = H.B
NAME = "synthetic-tables"
RET, NOP, REFUSED = H.RET, H.NOP, H.REFUSED
STUBS = {"create": "_swift_task_create", "let": "_swift_asyncLet_begin", "alloc": "_swift_task_alloc"}
WIDE, BIG = 4096, 4097


# ------------------------------------------------------------------ instruction words


def cmp_w(n, immediate, shifted=0):
    return 0x7100001F | shifted << 22 | immediate << 10 | n << 5


def cmp_x(n, immediate):
    return 0xF100001F | immediate << 10 | n << 5


def b_if(condition, target):
    return lambda pc, at: 0x54000000 | ((at[target] - pc) // 4 & 0x7FFFF) << 5 | condition


EQ, HS, HI, GT, LO, LS = 0, 2, 8, 12, 3, 9


def csel(m, condition):
    """CSEL Xm, Xm, XZR, condition."""
    return 0x9A800000 | 31 << 16 | condition << 12 | m << 5 | m


UXTW, LSL, SXTW = 2, 3, 6
LOADS = {"B": 0x38600800, "H": 0x78600800, "W": 0xB8600800, "SB": 0x38A00800, "SH": 0x78A00800, "SW": 0xB8A00800}


def load(kind, t, n, m, option=LSL, scaled=0):
    return LOADS[kind] | m << 16 | option << 13 | scaled << 12 | n << 5 | t


def add_lsl(d, n, m, shift):
    return 0x8B000000 | m << 16 | shift << 10 | n << 5 | d


def br(n):
    return 0xD61F0000 | n << 5


def mov_w(d, m):
    return 0x2A0003E0 | m << 16 | d


def add_one(r):
    return H.add(r, r, 1)


def pacda(d, n):
    return 0xDAC10800 | n << 5 | d


def pacia(d, n):
    return 0xDAC10000 | n << 5 | d


def ldr_w(t, n, offset=0):
    return 0xB9400000 | offset // 4 << 10 | n << 5 | t


def ldp_w(t, u, n, offset=0):
    return 0x29400000 | offset // 4 << 15 | u << 10 | n << 5 | t


# ------------------------------------------------------------------ the code


FUNCTIONS: dict = {}


def switch(prefix, table, anchor, cases, index=0):
    """A checked switch of four cases: the block of the branch starts after the B.HI. The NOPs are room."""
    return [(f"{prefix}.p", NOP), (f"{prefix}.cmp", cmp_w(index, 3)), (f"{prefix}.bhi", b_if(HI, cases)),
            (f"{prefix}.a", NOP), (f"{prefix}.mov", mov_w(8, index)), (f"{prefix}.x", NOP), (f"{prefix}.y", NOP),
            (f"{prefix}.t", H.address(9, table)), (f"{prefix}.base", H.address(10, anchor)),
            (f"{prefix}.load", load("B", 11, 9, 8)), (f"{prefix}.m", NOP), (f"{prefix}.add", add_lsl(10, 10, 11, 2)),
            (f"{prefix}.k", NOP), (f"{prefix}.br", br(10))]


def landing(prefix):
    return [(f"{prefix}.c{i}", RET) for i in range(4)] + [(f"{prefix}.out", RET)]


def functions():
    FUNCTIONS["main"] = [RET]
    FUNCTIONS["leaf"] = [RET]
    FUNCTIONS["sw"] = switch("sw", "tbl", "sw.c0", "sw.out") + landing("sw")
    FUNCTIONS["two"] = (switch("one", "tbl2", "two.c0", "two.out") + switch("second", "tbl2", "two.c0", "two.out", 1)
                        + landing("two"))
    FUNCTIONS["other"] = switch("oth", "tbl3", "oth.c0", "oth.out") + landing("oth")
    FUNCTIONS["fn.create"] = [("create.a", H.address(3, "ap.create")), ("create.s", NOP),
                              ("create.call", H.bl("stub.create")), RET]
    FUNCTIONS["fn.let"] = [("let.a", H.address(3, "ap.let")), ("let.s", pacda(3, 17)),
                           ("let.call", H.bl("stub.let")), RET]
    FUNCTIONS["fn.alloc"] = [("alloc.a", H.address(8, "ap.alloc")), ("alloc.load", ldr_w(0, 8, 4)),
                             ("alloc.call", H.bl("stub.alloc")), RET]
    FUNCTIONS["fn.pair"] = [("pair.a", H.address(8, "ap.pair")), ("pair.load", ldp_w(9, 0, 8)),
                            ("pair.call", H.bl("stub.alloc")), RET]
    FUNCTIONS["fn.body"] = [RET, RET]
    FUNCTIONS["reach"] = [("reach.a", NOP), ("reach.b", NOP), RET]
    FUNCTIONS["spare"] = [("spare.w", NOP), RET]
    # A table in the code that is listed among the function starts: four words, one a case.
    FUNCTIONS["ct"] = [("ct.cmp", cmp_w(0, 3)), ("ct.bhi", b_if(HI, "ct.out")), ("ct.mov", mov_w(8, 0)),
                       ("ct.x", NOP), ("ct.y", NOP), ("ct.t", H.address(9, "ctab")), ("ct.base", H.address(10, "ct.c0")),
                       ("ct.load", load("W", 11, 9, 8, LSL, 1)), ("ct.add", add_lsl(10, 10, 11, 2)),
                       ("ct.br", br(10))] + landing("ct")
    FUNCTIONS["ctab"] = [0, 1, 2, ("ctab.3", 3)]
    FUNCTIONS["ctab.after"] = [("after.w", RET)]
    # A clamped table inside the function that uses it: its four bytes are the word after the last RET.
    FUNCTIONS["ins"] = [("ins.mov", mov_w(8, 0)), ("ins.cmp", cmp_x(8, 3)), ("ins.csel", csel(8, LS)),
                        ("ins.t", H.address(9, "ins.tab")), ("ins.base", H.address(10, "ins.c0")),
                        ("ins.load", load("B", 11, 9, 8)), ("ins.add", add_lsl(10, 10, 11, 2)),
                        ("ins.br", br(10))] + landing("ins") + [("ins.tab", 0x03020100)]
    # Two clamped switches in one function, their tables behind the code: four entries and then eight.
    first = [("lead.mov", mov_w(8, 0)), ("lead.cmp", cmp_x(8, 3)), ("lead.csel", csel(8, LS)),
             ("lead.t", H.address(9, "lead.tab")), ("lead.base", H.address(10, "lead.c0")),
             ("lead.load", load("B", 11, 9, 8)), ("lead.add", add_lsl(10, 10, 11, 2)), ("lead.br", br(10))]
    second = [("into.mov", mov_w(8, 1)), ("into.cmp", cmp_x(8, 7)), ("into.csel", csel(8, LS)),
              ("into.t", H.address(9, "into.tab")), ("into.base", H.address(10, "lead.c0")),
              ("into.load", load("B", 11, 9, 8)), ("into.add", add_lsl(10, 10, 11, 2)), ("into.br", br(10))]
    FUNCTIONS["lead"] = (first + second + landing("lead")
                         + [("lead.tab", 0x03020100), ("into.tab", 0x03020100), ("into.4", 0x03020100)])
    FUNCTIONS["big"] = [0] * BIG
    FUNCTIONS["big.after"] = [RET]


functions()


# ------------------------------------------------------------------ the image


def layout(at):
    image = H.Image()
    text = image.section("__TEXT", "__text", 4)
    for name, words in FUNCTIONS.items():
        text.label(name)
        for labels, word in H.walk(words):
            for label in labels:
                if label != name:
                    text.label(label)
            pc = at.get("main", 0) + len(text.data)
            text.u32(word if isinstance(word, int) else word(pc, at) if at else 0)
    text.label("code.end")

    stubs = image.section("__TEXT", "__stubs", 4)
    for name in STUBS:
        stubs.label(f"stub.{name}")
        if not at:
            stubs.raw(bytes(12))
            continue
        here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
        stubs.u32(H.adrp(16, slot, here), H.ldr(16, 16, slot & 0xFFF), 0xD61F0200)

    image.section("__TEXT", "__swift5_types", 4).rel("class")
    context = image.section("__TEXT", "__constg_swiftt", 4)
    context.label("module").u32(0).rel(None).rel("module.name")
    context.label("module.name").text("Demo").align(4)
    # A class with a method table (0x80000000) of two methods: an async instance method and a coroutine
    # that the callee allocates.
    context.label("class").u32(0x80000050).rel("module").rel("class.name").rel(None).rel(None).rel(None)
    context.u32(3, 7, 0, 0, 0)
    context.u32(0, 2)
    context.label("m0.flags").u32(0x50).label("m0.word").rel("ap.method")
    context.label("m1.flags").u32(0x54).label("m1.word").rel("ap.coro")
    context.label("class.name").text("Worker").align(4)

    const = image.section("__TEXT", "__const")
    for name in ("create", "let", "alloc", "pair", "method", "coro"):
        const.align(8).label(f"ap.{name}").rel("fn.body").u32(32)
    # One that starts at a multiple of 4 and not of 8, and the same bytes two further.
    const.align(8).u32(0).label("ap.four").rel("fn.body").u32(32)
    const.align(8).raw(bytes(2)).label("ap.two").rel("fn.body").u32(32).raw(bytes(2))
    const.align(8).label("wide").raw(bytes(WIDE))
    for name in ("tbl2", "tbl3", "tbl"):
        const.align(8).label(name).raw(bytes((0, 1, 2, 3))).raw(bytes(12))

    got = image.section("__DATA_CONST", "__got")
    for name, symbol in STUBS.items():
        got.label(f"slot.{name}").bind(symbol)

    data = image.section("__DATA", "__data")
    data.label("dtab").raw(bytes((0, 1, 2, 3))).raw(bytes(12))
    data.align(8).label("dap").rel("fn.body").u32(32)
    return image


def assemble():
    first = layout({}).build()
    built = layout(first.addresses).build()
    assert built.addresses == first.addresses
    at, data = built.addresses, bytearray(built.data)
    header = H.header_of(data, "__TEXT", "__text")
    struct.pack_into("<I", data, header + 64, 0x80000400)
    header = H.header_of(data, "__TEXT", "__stubs")
    struct.pack_into("<I", data, header + 64, 8)
    struct.pack_into("<I", data, header + 72, 12)
    starts, previous = bytearray(), B.BASE
    for name in FUNCTIONS:
        starts += H.uleb(at[name] - previous)
        previous = at[name]
    starts += b"\0"
    starts += bytes(-len(starts) % 8)
    entry = struct.pack("<IHH", at["spare.w"] - B.BASE, 4, 1)
    for number, blob in ((0x26, bytes(starts)), (0x29, entry)):
        struct.pack_into("<II", data, H.command(data, number) + 8, len(data), len(blob))
        data += blob
    linkedit = H.segment(data, "__LINKEDIT")
    size = len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0]
    struct.pack_into("<Q", data, linkedit + 48, size)
    return bytes(data), at, dict(built.offsets)


DATA, AT, OFFSET = assemble()
DATA_ENTRY = struct.unpack_from("<I", DATA, H.command(DATA, 0x29) + 8)[0]
CONST = H.header_of(DATA, "__TEXT", "__const")
assert AT["ap.four"] % 8 == 4 and AT["ap.two"] % 4 == 2
assert AT["tbl3"] == AT["tbl2"] + 16 and AT["tbl"] == AT["tbl3"] + 16
assert struct.unpack_from("<Q", DATA, CONST + 32)[0] + struct.unpack_from("<Q", DATA, CONST + 40)[0] == AT["tbl"] + 16


# ------------------------------------------------------------------ what the contract says


def adopt():
    places = []
    for segment, section, writable in (("__TEXT", "__constg_swiftt", False), ("__TEXT", "__const", False),
                                       ("__DATA", "__data", True)):
        first, size = struct.unpack_from("<QQ", DATA, H.header_of(DATA, segment, section) + 32)
        places.append((f"{segment},{section}", first, first + size, writable))
    H.DATA, H.AT, H.OFFSET, H.NAME = DATA, AT, OFFSET, NAME
    H.PLACES, H.CODE = places, (AT["main"], AT["code.end"])


adopt()


def table(load_, branches, targets, width=1, shift=2, anchor="sw.c0", **more):
    """A proven table: the labels of its loads and of its `BR`s, and where each entry leads."""
    return {"loads": load_, "branches": branches, "targets": targets, "width": width, "shift": shift,
            "anchor": anchor, "more": more}


def cases_of(prefix, order=(0, 1, 2, 3)):
    return [f"{prefix}.c{i}" for i in order]


def base_model():
    tables = {"tbl": table(["sw.load"], ["sw.br"], cases_of("sw")),
              "tbl2": table(["one.load", "second.load"], ["one.br", "second.br"], cases_of("two"), anchor="two.c0"),
              "tbl3": table(["oth.load"], ["oth.br"], cases_of("oth"), anchor="oth.c0"),
              "ctab": table(["ct.load"], ["ct.br"], cases_of("ct"), width=4, anchor="ct.c0", bounded=True),
              "ins.tab": table(["ins.load"], ["ins.br"], cases_of("ins"), anchor="ins.c0", clamped=True),
              "lead.tab": table(["lead.load"], ["lead.br"], cases_of("lead"), anchor="lead.c0", clamped=True),
              "into.tab": table(["into.load"], ["into.br"], cases_of("lead") * 2, anchor="lead.c0", clamped=True)}
    # (address, by, the instruction or word, register)
    facts = []
    for prefix, where, anchor in (("sw", "tbl", "sw.c0"), ("one", "tbl2", "two.c0"), ("second", "tbl2", "two.c0"),
                                  ("oth", "tbl3", "oth.c0"), ("ct", "ctab", "ct.c0"), ("ins", "ins.tab", "ins.c0"),
                                  ("lead", "lead.tab", "lead.c0"), ("into", "into.tab", "lead.c0")):
        facts += [(where, "formed", f"{prefix}.t", 9), (anchor, "formed", f"{prefix}.base", 10),
                  (where, "table", f"{prefix}.load", 9)]
    facts += [("ap.create", "formed", "create.a", 3), ("ap.create", "asyncFunction", "create.call", 3),
              ("ap.let", "formed", "let.a", 3), ("ap.let", "asyncFunction", "let.call", 3),
              ("ap.alloc", "formed", "alloc.a", 8), (("ap.alloc", 4), "accessed", "alloc.load", 8),
              ("ap.alloc", "asyncFunction", "alloc.call", 0),
              ("ap.pair", "formed", "pair.a", 8), ("ap.pair", "accessed", "pair.load", 8),
              ("ap.pair", "asyncFunction", "pair.call", 0),
              ("ap.method", "declaration", "m0.word", None)]
    pointers = {name: {"function": "fn.body", "size": 32, "proof": [proof]} for name, proof in
                (("ap.create", "create.call"), ("ap.let", "let.call"), ("ap.alloc", "alloc.call"),
                 ("ap.pair", "pair.call"), ("ap.method", "m0.word"))}
    words = sum(len(words) for words in FUNCTIONS.values())
    # The words of the tables in the code are read as instructions: 0 to 3 are traps (UDF), and the four words
    # 0x03020100 are refused.
    return {"tables": tables, "pointers": pointers, "facts": facts, "reasons": {}, "dropped": [],
            "captures": {"records": 0},
            "code": {"functions": len(FUNCTIONS), "words": words, "data": 1, "refused": 4, "lookupFunctions": 0}}


IN_CODE = ("ctab", "ins.tab", "lead.tab", "into.tab")


def jump_record(where, stated):
    width, targets = stated["width"], stated["targets"]
    rows = [H.reference(i * width, "case", target, width=width, form="scaled", address=hex(AT[target]),
                        targetKind="code") for i, target in enumerate(targets)]
    return H.record("jumpTable", len(targets) * width, rows, stated["branches"], count=len(targets), stride=width,
                    anchor=hex(AT[stated["anchor"]]), shift=stated["shift"], **stated["more"])


def pointer_record(stated):
    function = stated["function"]
    row = H.reference(0, "function", function, address=hex(AT[function]), targetKind="code")
    return H.record("asyncFunctionPointer", 8, [row], stated["proof"], contextSize=stated["size"])


plain_document = H.document


def document(model):
    proven = {where: jump_record(where, stated) for where, stated in model["tables"].items()}
    proven.update({where: pointer_record(stated) for where, stated in model["pointers"].items()})
    # A proven table in the code is in no data place; it gets a place of its own, which leaves nothing over.
    places = list(model.get("places", H.PLACES))
    text = model.get("textWritable", False)
    places = [(name, first, end, writable or text and name.startswith("__TEXT,"))
              for name, first, end, writable in places]
    places += [("__TEXT,__text", AT[where], AT[where] + proven[where]["size"], text)
               for where in model["tables"] if where in IN_CODE]
    made = plain_document({**model, "proven": proven, "places": places})
    for row in made["unclaimed"]:  # §6.3
        if int(row["address"], 16) <= AT["class"] < int(row["end"], 16):
            row["metadata"] = [{"address": hex(AT["class"]), "kind": "typeDescriptor"}]
    return made


H.document = document
H.BASE, H.CASES = base_model(), []


def case(name, rule, edits=(), *changes):
    def change(model):
        for one in changes:
            one(model)
    H.case(f"tables-{name}", rule, edits, change if changes else None)


def word(label, value):
    return H.put(label, value)


def nop(label):
    return word(label, NOP)


def adr_at(label, register, target, more=0):
    """An edit that makes the word at `label` an ADR of `target` plus `more`."""
    return word(label, H.adr(register, AT[target] + more, AT[label]))


def bytes_at(label, value, delta=0):
    return [OFFSET[label] + delta, bytes(value).hex()]


def entries(label, values, width=1):
    return bytes_at(label, b"".join((v & (1 << 8 * width) - 1).to_bytes(width, "little") for v in values))


def data_word(label):
    """The data-in-code entry, moved to the word at `label`."""
    return [DATA_ENTRY, struct.pack("<I", AT[label] - B.BASE).hex()]


def call_leaf(label):
    return word(label, H.jump(0x94000000, AT["leaf"], AT[label]))


def keep(target):
    """An edit and what follows from it: `reach.b` forms `target`, which something else no longer does."""
    return adr_at("reach.b", 0, target), lambda m: m["facts"].append((target, "formed", "reach.b", 0))


def const_size(end):
    """`__const` ends at `end`."""
    first = struct.unpack_from("<Q", DATA, CONST + 32)[0]
    return [CONST + 40, struct.pack("<Q", end - first).hex()]


def stated(where, **changes):
    """The table at `where` with what differs."""
    def change(model):
        model["tables"][where] = {**model["tables"][where], **changes}
    return change


def lost(where, reason=None):
    """The table at `where` is used and not proven."""
    def change(model):
        del model["tables"][where]
        if reason:
            model["reasons"][where] = reason
    return change


def extent(where="tbl"):
    return lost(where, "tableExtent")


def misuse(where="tbl"):
    return lost(where, "tableUse")


def no_use(where, load_):
    """The word at `load_` is in no table branch any more: no `table` use."""
    def change(model):
        model["facts"] = [f for f in model["facts"] if not (f[1] == "table" and f[2] == load_)]
    return change


def no_table(where="tbl", load_="sw.load"):
    return lambda model: (lost(where)(model), no_use(where, load_)(model))


def fact(target, by, source, register):
    return lambda model: model["facts"].append((target, by, source, register))


def less(source, by=None):
    def change(model):
        model["facts"] = [f for f in model["facts"] if not (f[2] == source and by in (None, f[1]))]
    return change


def moved(where, label, more):
    """The table at `where` is formed and used `more` bytes further."""
    def change(model):
        AT[label] = AT[where] + more
        model["facts"] = [(label, *f[1:]) if f[0] == where else f for f in model["facts"]]
    return change


def code_count(name, value):
    def change(model):
        model["code"] = {**model["code"], name: value}
    return change


case("image-as-built", "all")

# ---- §4.6 point 1: the ADD
case("behind-a-signed-branch", "4.6: the BR has no signature; a sum of anchor and entry is not signed",
     [word("sw.br", 0xD61F081F | 10 << 5)], no_table())
case("operands-swapped-at-shift-0", "4.6 point 1: with s 0 the operands stand in either order",
     [word("sw.add", add_lsl(10, 11, 10, 0)), entries("tbl", (0, 4, 8, 12))], stated("tbl", shift=0))
case("operands-given-at-shift-0", "5.12 shift 0",
     [word("sw.add", add_lsl(10, 10, 11, 0)), entries("tbl", (0, 4, 8, 12))], stated("tbl", shift=0))
case("operands-swapped-at-shift-2", "4.6 point 1: only with s 0", [word("sw.add", add_lsl(10, 11, 10, 2))], no_table())
case("shift-1", "4.6 point 1", [word("sw.add", add_lsl(10, 10, 11, 1)), entries("tbl", (0, 2, 4, 6))],
     stated("tbl", shift=1))
case("shift-3", "4.6 point 1: s is at most 3", [word("sw.add", add_lsl(10, 10, 11, 3)), entries("tbl", (0, 0, 1, 1))],
     stated("tbl", shift=3, targets=cases_of("sw", (0, 0, 2, 2))))
case("shift-4", "4.6 point 1: s is at most 3", [word("sw.add", add_lsl(10, 10, 11, 4))], no_table())
case("anchor-unknown", "4.6 point 2", [nop("sw.base")], no_table(), less("sw.base"))

# ---- point 3: widths, signs, extensions
MIDDLE = [adr_at("sw.base", 10, "sw.c2")]
SIGNED = (-2, -1, 0, 1)


def middle(model):
    model["facts"] = [("sw.c2", *f[1:]) if f[2] == "sw.base" else f for f in model["facts"]]


case("width-1-signed", "4.6 LDRSB", MIDDLE + [word("sw.load", load("SB", 11, 9, 8)), entries("tbl", SIGNED)],
     middle, stated("tbl", anchor="sw.c2", more={"signed": True}))
case("width-1-unsigned-of-the-same-bytes", "5.12 an entry is sign-extended only when the load is",
     MIDDLE + [entries("tbl", SIGNED)], middle, misuse())
for name, kind, width, more in (("2", "H", 2, {}), ("2-signed", "SH", 2, {"signed": True}), ("4", "W", 4, {}),
                                ("4-signed", "SW", 4, {"signed": True})):
    values = SIGNED if more else (0, 1, 2, 3)
    case(f"width-{name}", "4.6 point 3",
         (MIDDLE if more else []) + [word("sw.load", load(kind, 11, 9, 8, LSL, 1)), entries("tbl", values, width)],
         *([middle] if more else []), stated("tbl", width=width, more=more, anchor="sw.c2" if more else "sw.c0"))
case("width-2-index-not-scaled", "4.6 point 3: a shift of log2 w", [word("sw.load", load("H", 11, 9, 8))], no_table())
case("index-uxtw", "4.6 point 3", [word("sw.load", load("B", 11, 9, 8, UXTW))])
case("index-sxtw-after-a-move-of-w", "4.6 point 7: the move is one of W registers",
     [word("sw.load", load("B", 11, 9, 8, SXTW))])


def direct(option):
    """No move: the load takes the register that is compared."""
    return [nop("sw.mov"), word("sw.load", load("B", 11, 9, 0, option))]


case("checked-32-index-uxtw", "4.6 point 7: the load takes Wm with UXTW", direct(UXTW))
case("checked-32-index-lsl", "4.6 point 7: nothing clears the high half", direct(LSL), extent())
case("checked-32-index-sxtw", "4.6 point 7: SXTW is not UXTW", direct(SXTW), extent())
for option, name in ((LSL, "lsl"), (SXTW, "sxtw")):
    case(f"checked-64-index-{name}", "4.6 point 7: the CMP is a 64-bit one",
         direct(option) + [word("sw.cmp", cmp_x(0, 3))])
# Each of the words that clear the high half, before the CMP. None has a base that the flow knows.
for name, value in (("ldrb", 0x39400020), ("ldrh", 0x79400020), ("ldr-w", ldr_w(0, 1)), ("and-w", 0x12001C00)):
    case(f"checked-32-cleared-by-{name}", "4.6 point 7", direct(LSL) + [word("sw.p", value)])
case("checked-32-after-adr", "4.6 point 7: a data-processing word that is no ADR",
     direct(LSL) + [adr_at("sw.p", 0, "leaf")], extent(), fact("leaf", "formed", "sw.p", 0))
case("checked-32-after-ldr-x", "4.6 point 7: an LDR of an X register clears nothing",
     direct(LSL) + [word("sw.p", H.ldr(0, 1))], extent())
case("checked-32-after-a-64-bit-add", "4.6 point 7: bit 31 is set", direct(LSL) + [word("sw.p", add_one(0))], extent())
case("checked-32-after-ldrsb-w", "4.6 point 7: LDRSB is not named", direct(LSL) + [word("sw.p", 0x39C00020)], extent())
case("checked-32-move-of-x", "4.6 point 7: a move of X registers clears nothing", [word("sw.mov", H.mov(8, 0))],
     extent())
case("checked-64-move-of-x", "4.6 point 6: a move is 32 or 64 bits wide",
     [word("sw.mov", H.mov(8, 0)), word("sw.cmp", cmp_x(0, 3))])

# ---- points 5 and 6
case("register-written-between", "4.6 point 6: Ri is not written before the move", [word("sw.a", add_one(0))], extent())
case("index-written-between", "4.6 point 6: the last write is no move",
     direct(LSL) + [word("sw.cmp", cmp_x(0, 3)), word("sw.a", add_one(0))], extent())
case("entry-behind-the-check-from-a-walked-callee", "4.4: the callee gives the BR an address behind the check",
     [word("sw.p", H.bl("reach")), adr_at("reach.a", 12, "sw.t"), word("sw.out", br(12))], extent(),
     fact("sw.t", "formed", "reach.a", 12))
# The return address of a call is an address inside the function, too.
PUSH_LINK, POP_LINK = 0xA9BF7BFD, 0xA8C17BFD  # stp x29, x30, [sp, #-16]!; ldp x29, x30, [sp], #16
BACK = [word("sw.p", H.bl("reach")), word("sw.out", br(12))]
case("return-address-from-a-walked-callee", "4.4: the callee copies x30", [*BACK, word("reach.a", H.mov(12, 30))],
     extent())
case("return-address-from-a-callee-not-walked", "4.4: a branch in the callee: the flow does not go through it",
     [*BACK, word("reach.a", H.mov(12, 30)), word("reach.b", b_if(EQ, "reach.b"))], extent())
case("return-address-stored-and-loaded-by-a-callee", "4.4: the callee loads the frame word that holds x30",
     [*BACK, word("reach.a", 0xF81F0FFE), word("reach.b", 0xF84107EC)], extent())  # str x30, [sp, #-16]!; ldr x12, [sp], #16
case("return-address-of-an-own-call", "4.4: the function reads x30 behind its call",
     [word("sw.p", H.bl("leaf")), word("sw.c3", H.mov(12, 30)), word("sw.out", br(12))], extent())
case("return-address-kept-by-a-callee", "4.4: a prologue and an epilogue hand x30 to nobody",
     [*BACK, word("reach.a", PUSH_LINK), word("reach.b", POP_LINK)])
case("second-table-behind-a-return-address", "4.4: the BR comes back behind the call with another table in x19",
     [adr_at("sw.p", 19, "tbl"), word("sw.cmp", H.bl("reach")), word("reach.a", H.mov(12, 30)),
      word("sw.bhi", cmp_w(0, 3)), word("sw.a", b_if(HI, "sw.out")), word("sw.t", NOP),
      word("sw.load", load("B", 11, 19, 8)), adr_at("sw.c0", 19, "tbl2"), word("sw.c1", br(12))], extent(),
     less("sw.t"), less("sw.load"), fact("tbl", "formed", "sw.p", 19), fact("tbl", "table", "sw.load", 19),
     fact("tbl2", "formed", "sw.c0", 19))
TEST_LINK = 0xB400003E  # cbz x30 to the next word
case("return-address-tested-behind-an-own-call", "4.4: CBZ reads x30",
     [word("sw.p", H.bl("leaf")), word("sw.c3", TEST_LINK), word("sw.out", br(12))], extent())
case("condition-behind-an-own-call", "4.4: B.cond reads no register",
     [word("sw.p", H.bl("leaf")), word("sw.c3", b_if(EQ, "sw.out")), word("sw.out", br(12))])
# A branch of another function to a word behind the start of `sw`.
for name, target, opcode, change in (
        ("b-behind-the-check", "sw.t", 0x14000000, [extent()]), ("bl-behind-the-check", "sw.t", 0x94000000, [extent()]),
        ("b-to-the-word-behind-the-check", "sw.a", 0x14000000, [extent()]),
        ("b-to-the-b-hi", "sw.bhi", 0x14000000, [extent()]), ("b-before-the-check", "sw.cmp", 0x14000000, [])):
    case(f"another-function-enters-by-{name}", "4.4: a block begins there, with nothing known",
         [word("reach.a", H.jump(opcode, AT[target], AT["reach.a"]))], *change)
# PAC, AUT, XPAC and hints leave the address in x30: a path goes on behind them.
case("another-function-enters-at-a-pacibsp", "4.4: the STP behind it reads x30, of which nothing is known",
     [word("reach.a", H.jump(0x14000000, AT["sw.c1"], AT["reach.a"])), word("sw.c1", 0xD503237F),
      word("sw.c2", PUSH_LINK)], extent())
for name, hint in (("an-unnamed-hint", 0xD503201F | 127 << 5), ("xpaclri", 0xD50320FF)):
    case(f"return-address-read-behind-{name}", "4.4: the word leaves the address of the own call in x30",
         [word("sw.p", H.bl("leaf")), word("sw.c2", hint), word("sw.c3", H.mov(12, 30)), word("sw.out", br(12))], extent())
case("own-bl-behind-the-check", "4.4: a BL of the function itself enters it there, with nothing known",
     [word("sw.p", H.bl("sw.t"))], extent())
case("another-function-enters-by-b-cond-behind-the-check", "4.4: a block begins there, with nothing known",
     [word("reach.a", b_if(EQ, "sw.t"))], extent())
case("call-between-check-and-move", "4.6: a BL writes every register", [call_leaf("sw.a")], extent())
case("refused-word-between-check-and-move", "4.6: a refused word writes every register", [word("sw.a", REFUSED)],
     extent(), code_count("refused", 5))
case("data-word-between-check-and-move", "4.6: a data word writes every register, and ends the block",
     [data_word("sw.a")], extent())
case("call-between-load-and-add", "4.6 point 3: the BL is the last write of Xe",
     [call_leaf("sw.m")], no_table())
case("call-between-add-and-br", "4.6 point 4: the BL is the last write of Xt",
     [call_leaf("sw.k")], no_table())
case("branch-into-the-block", "4.6 point 5: no direct branch of the function leads to its start",
     [word("sw.out", H.jump(0x14000000, AT["sw.a"], AT["sw.out"]))], extent())
case("branch-to-the-b-hi", "4.6 point 5: the CMP is in the block of the branch",
     [word("sw.out", H.jump(0x14000000, AT["sw.bhi"], AT["sw.out"]))], extent())
case("b-hs", "4.6: n entries after a B.HS",
     [word("sw.cmp", cmp_w(0, 4)), word("sw.bhi", b_if(HS, "sw.out")(AT["sw.bhi"], AT))])
case("b-hs-of-one-entry-less", "5.12 the end of a checked table is confirmed: a byte that is not zero follows",
     [word("sw.bhi", b_if(HS, "sw.out")(AT["sw.bhi"], AT))], extent())
case("b-gt", "4.6 point 5: B.HI or B.HS", [word("sw.bhi", b_if(GT, "sw.out")(AT["sw.bhi"], AT))], extent())
case("cmp-with-a-shifted-immediate", "4.6 point 5: an unshifted immediate", [word("sw.cmp", cmp_w(0, 3, 1))], extent())

# ---- clamps


def clamp(immediate=3, condition=LS, compare=cmp_x):
    return [word("sw.x", compare(8, immediate)), word("sw.y", csel(8, condition))]


NO_CHECK = [nop("sw.bhi")]
case("clamp-and-check", "4.6 clamped", clamp(), stated("tbl", more={"clamped": True}))
case("clamp-without-check", "4.6 clamped", clamp() + NO_CHECK, stated("tbl", more={"clamped": True}))
case("clamp-narrower-than-the-check", "4.6 a clamped table is not a checked one", clamp(2),
     stated("tbl", targets=cases_of("sw", (0, 1, 2)), more={"clamped": True}))
case("clamp-of-another-condition", "4.6 LS", clamp(condition=LO) + NO_CHECK, extent())
case("clamp-of-another-condition-and-check", "4.6 point 6: the last write of the index is a CSEL, no move",
     clamp(2, LO), extent())
case("clamp-after-a-32-bit-cmp", "4.6 a 64-bit CMP", clamp(compare=cmp_w) + NO_CHECK, extent())
case("clamp-with-uxtw", "4.6 the load takes Xm with LSL",
     clamp() + NO_CHECK + [word("sw.load", load("B", 11, 9, 8, UXTW))], extent())
case("neither-clamp-nor-check", "5.12 every use is clamped or checked", NO_CHECK, extent())

# ---- §5.12: two uses, two functions
case("two-uses-that-disagree-in-signedness", "5.12 all have the same signed",
     [word("second.load", load("SB", 11, 9, 8))], misuse("tbl2"))
case("two-uses-that-disagree-in-shift", "5.12 all have the same shift",
     [word("second.add", add_lsl(10, 10, 11, 3))], misuse("tbl2"))
case("two-uses-that-disagree-in-anchor", "5.12 all have the same anchor", [adr_at("second.base", 10, "two.c1")],
     misuse("tbl2"), lambda m: m["facts"].__setitem__(
         m["facts"].index(("two.c0", "formed", "second.base", 10)), ("two.c1", "formed", "second.base", 10)))
case("two-uses-that-disagree-in-count", "5.12 all have the same number of entries; one use is clamped",
     [word("second.x", cmp_x(8, 2)), word("second.y", csel(8, LS))], misuse("tbl2"))
case("one-use-checked-one-neither", "5.12 every use is clamped or checked", [nop("second.bhi")], extent("tbl2"))
case("used-by-two-functions", "5.12 the uses belong to one function",
     [adr_at("oth.t", 9, "tbl2"), adr_at("oth.base", 10, "two.c0"), keep("tbl3")[0]], misuse("tbl2"), lost("tbl3"),
     lambda m: m["facts"].__setitem__(
         slice(None), [("tbl2" if f[0] == "tbl3" else "two.c0" if f[2] == "oth.base" else f[0], *f[1:])
                       for f in m["facts"]]), keep("tbl3")[1])

# ---- §5.12: entries, count, place
case("entry-that-leads-outside-the-function", "5.12 inside that function", [entries("tbl", (0, 1, 2, 200))], misuse())
case("entry-that-leads-to-no-multiple-of-4", "5.12 a multiple of 4",
     [word("sw.add", add_lsl(10, 10, 11, 0)), entries("tbl", (0, 4, 8, 13))], misuse())
case("entry-that-leads-to-a-data-word", "5.12 not a data word", [data_word("sw.c1")], misuse())
case("entry-0-is-a-case", "5.12 each entry, also one that is 0, is a case", [entries("tbl", (0, 0, 0, 3))],
     stated("tbl", targets=cases_of("sw", (0, 0, 0, 3))))


case("no-entry", "5.12 from 1 to 4096 entries: B.HS of 0",
     [word("sw.cmp", cmp_w(0, 0)), word("sw.bhi", b_if(HS, "sw.out")(AT["sw.bhi"], AT))], extent())
case("4096-entries", "5.12 at most 4096; a clamped table needs no confirmation",
     [adr_at("sw.t", 9, "wide"), keep("tbl")[0]] + clamp(WIDE - 1) + NO_CHECK, keep("tbl")[1], lost("tbl"),
     lambda m: m["tables"].update({"wide": table(["sw.load"], ["sw.br"], ["sw.c0"] * WIDE, clamped=True)}),
     lambda m: m["facts"].__setitem__(slice(None), [("wide" if f[2] in ("sw.t", "sw.load") else f[0], *f[1:])
                                                    for f in m["facts"]]))
case("misaligned-table", "5.12 t is a multiple of the width",
     [adr_at("sw.t", 9, "tbl", 1), word("sw.load", load("H", 11, 9, 8, LSL, 1)),
      bytes_at("tbl", bytes((0, 1, 0, 1, 0, 1, 0, 1, 0, 0)))], moved("tbl", "tbl+1", 1), lost("tbl"),
     lambda m: m["reasons"].update({"tbl+1": "tableUse"}))
case("table-in-a-writable-segment", "5 a jumpTable stands in __TEXT or in the code", [adr_at("sw.t", 9, "dtab"), keep("tbl")[0], adr_at("reach.a", 0, "dap")],
     keep("tbl")[1], fact("dap", "formed", "reach.a", 0), lost("tbl"), lambda m: m["facts"].__setitem__(
         slice(None), [("dtab" if f[2] in ("sw.t", "sw.load") else f[0], *f[1:]) for f in m["facts"]]),
     lambda m: m["reasons"].update({"dtab": "tableUse"}))

# ---- §5.12: the extent
case("address-reached-inside", "5.12 no address after t and before its end is reached",
     [adr_at("reach.a", 0, "tbl", 2)], extent(), lambda m: AT.__setitem__("tbl+2", AT["tbl"] + 2),
     fact("tbl+2", "formed", "reach.a", 0))
case("last-entry-0", "5.12 confirmed: the last entry is not 0", [entries("tbl", (0, 1, 2, 0))], extent())
case("last-entry-0-of-a-clamped-table", "5.12 a clamped table needs no confirmation",
     [entries("tbl", (0, 1, 2, 0))] + clamp(), stated("tbl", targets=cases_of("sw", (0, 1, 2, 0)),
                                                      more={"clamped": True}))
case("byte-after-the-end-not-zero", "5.12 the bytes up to the next reached address are 0", [bytes_at("tbl", (1,), 8)],
     extent())


def longer(end):
    """`__const` ends `end` bytes after `tbl` begins."""
    def change(model):
        places = list(model.get("places", H.PLACES))
        places[1] = (*places[1][:2], AT["tbl"] + end, False)
        model["places"] = places
    return change


for gap, result in ((15, ()), (16, (extent(),))):
    case(f"{gap}-zero-bytes-to-the-end-of-the-place", "5.12 fewer than 16 bytes",
         [const_size(AT["tbl"] + 4 + gap)], longer(4 + gap), *result)

    def next_reached(model, gap=gap):
        AT[f"tbl+{4 + gap}"] = AT["tbl"] + 4 + gap
        model["facts"].append((f"tbl+{4 + gap}", "formed", "reach.a", 0))

    case(f"{gap}-zero-bytes-to-the-next-reached-address", "5.12 fewer than 16 bytes",
         [const_size(AT["tbl"] + 32), adr_at("reach.a", 0, "tbl", 4 + gap)], longer(32), next_reached, *result)


def overlapped(model):
    """A clamped table over the second word of an async function pointer."""
    del model["pointers"]["ap.create"], model["tables"]["tbl"]
    AT["ap.create+4"] = AT["ap.create"] + 4
    model["facts"] = [("ap.create+4" if f[2] in ("sw.t", "sw.load") else f[0], *f[1:]) for f in model["facts"]]
    model["reasons"].update({"ap.create": "overlap", "ap.create+4": "overlap"})
    # What the references of both reached stays reached: the function, and the cases.
    model["facts"] += [(target, "record", "ap.create", None) for target in ("fn.body", "sw.out", "sw.c0")]


case("overlap-with-an-async-function-pointer", "5.14 neither is proven",
     [adr_at("sw.t", 9, "ap.create", 4), word("sw.add", add_lsl(10, 10, 11, 0)), keep("tbl")[0],
      bytes_at("ap.create", struct.pack("<I", 16), 4)] + clamp() + NO_CHECK, keep("tbl")[1], overlapped)

# ---- §5.12: tables in the code


def not_in_code(where):
    """Not proven: no row; the start counts in elsewhere.code."""
    return lost(where)


def ct_clamp(immediate):
    return [word("ct.x", cmp_x(8, immediate)), word("ct.y", csel(8, LS))]


case("code-clamp-that-agrees", "5.12 the clamp gives the same number", ct_clamp(3),
     stated("ctab", more={"bounded": True, "clamped": True}))
case("code-clamp-that-disagrees", "5.12 the clamp must give the same number", ct_clamp(2), not_in_code("ctab"))
case("code-check-that-is-wider", "5.12 a check need not agree", [word("ct.cmp", cmp_w(0, 7))])
case("code-neither-clamp-nor-check", "5.12 the number at a function start is from the starts", [nop("ct.bhi")])
case("code-width-1", "5.12 the width must be 4", [word("ct.load", load("B", 11, 9, 8))], not_in_code("ctab"))
for name, at, value in (("b-into-it", "sw.out", lambda: H.jump(0x14000000, AT["ctab"], AT["sw.out"])),
                        ("bl-to-its-start", "sw.out", lambda: H.jump(0x94000000, AT["ctab"], AT["sw.out"])),
                        ("conditional-branch-into-it", "sw.out",
                         lambda: H.when(0xB4000000, 0, AT["ctab.3"], AT["sw.out"]))):
    case(f"code-{name}", "5.12 no branch in a word outside it leads into it", [word(at, value())], not_in_code("ctab"))
case("code-address-reached-inside", "5.12 the rule about addresses inside", [adr_at("reach.a", 0, "ctab", 4)],
     not_in_code("ctab"), lambda m: AT.__setitem__("ctab+4", AT["ctab"] + 4),
     fact("ctab+4", "formed", "reach.a", 0))
case("code-entry-outside-the-function", "5.12 inside that function", [word("ctab.3", 11)], not_in_code("ctab"))
case("code-4097-entries", "5.12 at most 4096", [adr_at("ct.t", 9, "big")], not_in_code("ctab"),
     lambda m: m["facts"].__setitem__(slice(None), [("big" if f[2] in ("ct.t", "ct.load") else f[0], *f[1:])
                                                    for f in m["facts"]]))
case("code-inside-without-clamp", "5.12 otherwise every use must be clamped", [word("ins.csel", csel(8, LO))],
     not_in_code("ins.tab"))
case("code-inside-clamp-past-the-function", "5.12 the table lies inside the function",
     [word("ins.cmp", cmp_x(8, 4))], not_in_code("ins.tab"))
case("code-inside-entry-into-the-table", "5.12 not in the table", [bytes_at("ins.tab", (5,), 3)],
     not_in_code("ins.tab"))

# ---- §4.6: register 31
def stack_anchor(model):
    no_table()(model)
    less("sw.base")(model)
    model["facts"] += [("sw.c0", "formed", "sw.x", 10), ("sw.c0", "moved", "sw.y", 31)]


# ADR X10, sw.c0; MOV SP, X10; ADD X10, XZR, X11, LSL #2.
case("add-of-register-31", "4.6 no register named here is register 31",
     [adr_at("sw.x", 10, "sw.c0"), word("sw.y", H.add(31, 10, 0)), nop("sw.base"),
      word("sw.add", add_lsl(10, 31, 11, 2))], stack_anchor)

# ---- §5.12: a check and the range of a table listed among the function starts
BOUNDED = {"bounded": True}


def ct_hs(immediate):
    return [word("ct.cmp", cmp_w(0, immediate)), word("ct.bhi", b_if(HS, "ct.out")(AT["ct.bhi"], AT))]


case("code-check-narrower", "5.12 a check can be wider, not narrower", [word("ct.cmp", cmp_w(0, 1))],
     not_in_code("ctab"))
case("code-check-narrower-by-one", "5.12 not narrower: B.HS of 3", ct_hs(3), not_in_code("ctab"))
case("code-check-exactly-as-wide", "5.12 a check as wide as the range: B.HS of 4", ct_hs(4))
LAST_0 = [word("ctab.3", 0)]
ZERO_LAST = cases_of("ct", (0, 1, 2, 0))
case("code-last-entry-0-checked", "5.12 when no use is clamped the last entry is not 0", LAST_0, not_in_code("ctab"))
case("code-last-entry-0-wider-check", "5.12 when no use is clamped the last entry is not 0",
     LAST_0 + [word("ct.cmp", cmp_w(0, 7))], not_in_code("ctab"))
case("code-last-entry-0-neither", "5.12 when no use is clamped the last entry is not 0",
     LAST_0 + [nop("ct.bhi")], not_in_code("ctab"))
case("code-last-entry-0-clamped", "5.12 a clamped table may end in 0", LAST_0 + ct_clamp(3),
     stated("ctab", targets=ZERO_LAST, more={"bounded": True, "clamped": True}))

# ---- §5.12: an entry of one table that leads into a table in the code. `into.4` is 7 words after `lead.c0`.
assert (AT["into.4"] - AT["lead.c0"]) // 4 == 7
case("code-entry-leads-into-a-table-in-the-code", "5.12 neither of the two is proven",
     [bytes_at("lead.tab", (7,), 3)], not_in_code("lead.tab"), not_in_code("into.tab"))


def led_from_data(model):
    """The first switch reads a table in `__const`: the zeros of `wide`, with 7 as the last entry."""
    del model["tables"]["lead.tab"], model["tables"]["into.tab"]
    model["facts"] = [("wide" if f[2] in ("lead.t", "lead.load") else f[0], *f[1:]) for f in model["facts"]]
    model["reasons"]["wide"] = "tableUse"


case("data-entry-leads-into-a-table-in-the-code", "5.12 neither is proven; the reason in data is tableUse",
     [adr_at("lead.t", 9, "wide"), bytes_at("wide", (7,), 3)], led_from_data)

# ---- §5.12: a branch in a word before the first function start
STARTS = struct.unpack_from("<II", DATA, H.command(DATA, 0x26) + 8)


def starts_without_main():
    """The function starts without that of `main`, in as many bytes."""
    blob, previous = bytearray(), B.BASE
    for name in list(FUNCTIONS)[1:]:
        blob += H.uleb(AT[name] - previous)
        previous = AT[name]
    return [STARTS[0], (bytes(blob) + bytes(STARTS[1] - len(blob))).hex()]


def before_the_first_start(model):
    model["code"] = {**model["code"], "functions": len(FUNCTIONS) - 1, "words": model["code"]["words"] - 1}


def main_branches_to(target):
    return word("main", H.jump(0x14000000, AT[target], AT["main"]))


case("code-b-before-the-first-start-into-it", "5.12 no branch in a word outside it leads into it",
     [starts_without_main(), main_branches_to("ctab")], before_the_first_start, not_in_code("ctab"))
case("code-b-before-the-first-start-elsewhere", "3.1 the words before the first start are not read",
     [starts_without_main(), main_branches_to("leaf")], before_the_first_start)

# ---- §4.6 point 7: LDR W0, [Xn], #4
case("checked-32-cleared-by-a-post-indexed-ldr", "4.6 point 7", direct(LSL) + [word("sw.p", 0xB8404420)])
case("checked-32-after-a-post-indexed-ldr-that-writes-its-base", "4.6 point 7: not one that writes the same register back",
     direct(LSL) + [word("sw.p", 0xB8404400)], extent())

# ---- §7 writable
case("writable-text", "7 writable, also of a table in the code",
     [[H.segment(bytearray(DATA), "__TEXT") + 60, struct.pack("<I", 7).hex()]],
     lambda m: m.update(textWritable=True))

# ---- §4.5 async function pointers


def no_pointer(name):
    def change(model):
        del model["pointers"][name]
    return change


def unreached(name, *sources):
    def change(model):
        del model["pointers"][name]
        for source in sources:
            less(source)(model)
    return change


case("async-signed-by-pacia", "4.1 only PACDA keeps the address", [word("let.s", pacia(3, 17))],
     less("let.call"), no_pointer("ap.let"))
case("async-create-signed", "4.5 signed(v) in x3", [word("create.s", pacda(3, 17))])
case("async-let-unsigned", "4.5 address(v) in x3", [nop("let.s")])
case("async-alloc-of-the-first-word", "4.5 size(v + 4)", [word("alloc.load", ldr_w(1, 8, 4))],
     less("alloc.call"), no_pointer("ap.alloc"))

# ---- §5.13
for value in (16, 0x7FFFFFF0):
    case(f"async-context-size-{value}", "5.13 a multiple of 16, at least 16 and below 2^31",
         [bytes_at("ap.create", struct.pack("<I", value), 4)],
         lambda m, value=value: m["pointers"].update({"ap.create": {**m["pointers"]["ap.create"], "size": value}}))
for value in (15, 24, 0, 0x80000000):
    case(f"async-context-size-{value}", "5.13 a multiple of 16, at least 16 and below 2^31",
         [bytes_at("ap.create", struct.pack("<I", value), 4)], no_pointer("ap.create"))


def function_word(label, target, more=0):
    return bytes_at(label, struct.pack("<i", AT[target] + more - AT[label]))


case("async-target-that-is-no-function-start", "5.13 the start of a function",
     [function_word("ap.create", "fn.body", 4)], no_pointer("ap.create"))
case("another-function-enters-one-without-a-br", "4.4: x3 is not known behind the entry",
     [word("reach.a", H.jump(0x14000000, AT["create.s"], AT["reach.a"]))], no_pointer("ap.create"), less("create.call"))
case("async-target-outside-the-code", "5.13 a code reference", [function_word("ap.create", "tbl")],
     no_pointer("ap.create"))
case("async-null-target", "5.13 not null", [bytes_at("ap.create", bytes(4))], no_pointer("ap.create"))


def at_another(label):
    """fn.create holds `label` instead of ap.create."""
    def change(model):
        del model["pointers"]["ap.create"]
        model["facts"] = [(label, *f[1:]) if f[0] == "ap.create" else f for f in model["facts"]]
    return change


def proven_at(label):
    return lambda m: m["pointers"].update({label: {"function": "fn.body", "size": 32, "proof": ["create.call"]}})


case("async-at-a-multiple-of-4", "5.13 at a multiple of 4", [adr_at("create.a", 3, "ap.four")],
     at_another("ap.four"), proven_at("ap.four"))
case("async-at-no-multiple-of-4", "5.13 at a multiple of 4", [adr_at("create.a", 3, "ap.two")], at_another("ap.two"))
case("async-in-a-writable-segment", "5 an asyncFunctionPointer is in __TEXT,__const", [adr_at("create.a", 3, "dap")],
     at_another("dap"))

# ---- §5.13: what F gives


def declared(name, source):
    return lambda m: (m["pointers"].update({name: {"function": "fn.body", "size": 32, "proof": [source]}}),
                      m["facts"].append((name, "declaration", source, None)))


def undeclared(name, source):
    return lambda m: (m["pointers"].pop(name), less(source)(m))


case("async-declaration-without-calleeAllocated", "5.13 a method that is async",
     [bytes_at("m1.flags", struct.pack("<I", 0x50))], declared("ap.coro", "m1.word"))
case("async-declaration-with-calleeAllocated", "5.13 not one with calleeAllocated",
     [bytes_at("m0.flags", struct.pack("<I", 0x54))], undeclared("ap.method", "m0.word"))
case("async-declaration-not-async", "5.13 whose declaration is async",
     [bytes_at("m0.flags", struct.pack("<I", 0x10))], undeclared("ap.method", "m0.word"))
case("async-declaration-of-a-wrong-size", "5.13 tried there, and the second word decides",
     [bytes_at("ap.method", struct.pack("<I", 24), 4)], no_pointer("ap.method"))

assert len({made["name"] for made in H.CASES}) == len(H.CASES)
CASES = H.CASES
IMAGES = ((NAME, DATA, lambda: H.document(H.BASE)),)
