"""Hand-made cases of version 3 of the slot calls: what callers pass, open switches, indicated calls and
addresses of the frame that move.

cases.py loads this file and passes its own names to `build`, which adds one image and its cases. The image is
the plain one with nine classes of one method each, nine more witness tables and a data place for switch
tables. The callees are `sh.site` (three words) and `jumper`, which nothing else names. The rows are worked out
from the contract."""
import struct


def build(G):
    At, site, unknown, case = G["At"], G["site"], G["unknown"], G["case"]
    ldr, ldur, add, subi, mov, movk48, blr, br, autda, autdza = (G[n] for n in (
        "ldr", "ldur", "add", "subi", "mov", "movk48", "blr", "br", "autda", "autdza"))
    str_, addi, SP = G["str_"], G["addi"], G["SP"]
    adr, adrp, lo, bl, b, cbz, cbnz = (G[n] for n in ("adr", "adrp", "lo", "bl", "b", "cbz", "cbnz"))
    RET, NOP, trie, export = G["RET"], G["NOP"], G["trie"], G["export"]

    CLASSES = [f"C{i}" for i in range(9)]
    ACCESSORS = [*[f"fn.x{i}" for i in range(8)], "fn.destroy"]  # the metadata accessor of each C
    TABLES = [f"table{i}" for i in range(9)]  # the witness table of C{i}: Two
    ENTRIES = 4097  # one more than the most possible entries
    IMAGE = "synthetic-passed"
    plain_layout = G["layout"]

    def layout(at, signed):
        image = plain_layout(at, signed)

        def section(segment, name):
            return next(s for s in image.sections if (s.segment, s.name) == (segment, name))

        const, strings = section("__TEXT", "__const"), section("__TEXT", "__swift5_reflstr")
        types, proto = section("__TEXT", "__swift5_types"), section("__TEXT", "__swift5_proto")
        meta, typeref = section("__DATA_CONST", "__const"), section("__TEXT", "__swift5_typeref")
        for name, accessor, table in zip(CLASSES, ACCESSORS, TABLES):
            strings.label(f"name.{name}").text(name)
            const.align(4).label(name).u32(0x80000050).rel("module").rel(f"name.{name}")
            const.rel(accessor).rel(None).rel(None).u32(3, 11, 1, 0, 0)
            const.u32(10, 1).u32(0x10).rel("fn.w0")
            # The metadata of the class, its one method at 80.
            meta.u64(0)
            meta.rebase("fn.destroy").bind(G["BOXWV"])
            meta.label(f"{name}.a").bind(G["ROOT_OBJECT"])
            meta.bind(G["ROOT_OBJECT"])
            meta.bind(G["CACHE"]).u64(0).rebase("rodata", 2).u64(2).u64(0x700000010)
            meta.u32(24 + 8 * 11, 24)
            meta.rebase(name).u64(0).rebase("fn.w0")
            types.label(f"rec.{name}").rel(name)
            const.align(4).label(f"full.{name}").rel("Two").rel(name).rel(table).u32(0)
            proto.label(f"rec.full.{name}").rel(f"full.{name}")
            meta.label(table).rebase(f"full.{name}").rebase("fn.w0").rebase("rec.wa")
        # A stated address inside the descriptor of Root: read from the descriptor's start, its method entry
        # would happen to lead to a function (contract, §5.2 condition 3).
        const.labels["mid.Root"] = const.labels["Root"] + 12
        meta.rebase("mid.Root")
        typeref.label("spare.typeref").text("zzzzzzzzz")
        # A free word in the unwind table, and one in a section of that name outside __TEXT.
        section("__TEXT", "__unwind_info").label("unwind.spare").u32(0)
        image.section("__DATA", "__unwind_info", 4).label("unwind.data").u32(0)
        image.section("__TEXT", "__spare", 4).label("spare.code").u32(0)
        # One data place for the switch tables: 4097, 4096 and 8 words are left from its three labels.
        place = image.section("__TEXT", "__constg_swiftt", 4)
        place.label("jt").u32(0).label("jt1").u32(*[0] * (ENTRIES - 9)).label("tail").u32(*[0] * 8)
        return image

    G["layout"] = layout
    a = G["Assembled"](False)
    G["layout"] = plain_layout
    G["IMAGES"][IMAGE] = a

    def made(name, rule, why, bodies=None, edits=(), rows=None):
        case(name, rule, why, bodies, edits, rows, image=IMAGE)

    def descriptor(name):
        return hex(a.at[name])

    # -------------------------------------------------------------- the rows of the callees

    def kept(table, basis, offset, targets, loads, why=None, bases=(), exact=None, stated=True):
        """A proven row of a basis of 5.2: `bases` are labels of descriptors; `stated` False is `notStated`."""
        row = {"state": "proven", "table": table, "basis": basis, "offset": offset, "targets": list(targets),
               "loads": loads, "closed": why is None}
        if why:
            row["openReason"] = why
        if not stated:
            row["baseReason"] = "notStated"
        if len(bases) == 1:
            row.update(base=bases[0], exact=exact)
        elif bases:
            row.update(bases=[hex(v) for v in sorted(a.at[n] for n in bases)], exact=exact)
        return row

    ONE = [("s", "slot", 8)]
    NOTHING_8 = unknown("untypedTable", ONE)
    NOTHING_80 = unknown("untypedTable", [("s", "slot", 80)])
    WITNESS = kept("protocolWitness", "passedTable", 8, [], ONE, why="runtimeTable", stated=False)
    TABLE = kept("protocolWitness", "passedTable", 8, ["fn.w0"], ONE)

    def table_callee(row):
        """A witness method at 8 of x0: the three words of `sh.site`."""
        return [At("s", ldr(9, 0, 8)), site(blr(9), "blr", row), RET]

    def type_callee(row):
        """A class method at 80 of the metadata in x0."""
        return [At("s", ldr(9, 0, 80)), site(blr(9), "blr", row), RET]

    def value_callee(row):
        return [At("v", ldur(8, 0, -8)), At("s", ldr(9, 8, 8)), site(blr(9), "blr", row), RET]

    def object_callee(row):
        return [At("isa", ldr(8, 0)), At("s", ldr(9, 8, 80)), site(blr(9), "blr", row), RET]

    OBJECT_LOADS = [("isa", "isa", 0), ("s", "slot", 80)]
    NO_OBJECT = unknown("untypedTable", [("isa", "load", 0), ("s", "slot", 80)])
    VALUE_LOADS = [("v", "valueWitnessTable", -8), ("s", "slot", 8)]
    NO_VALUE = unknown("untypedTable", [("v", "load", -8), ("s", "slot", 8)])

    # -------------------------------------------------------------- what a caller puts in x0

    def address(table):
        return [adrp(0, table), lo(0, 0, table)]

    def metadata(accessor):
        return [bl(accessor)]

    def obj(accessor):
        return [bl(accessor), bl("stub.alloc")]

    WIT = [bl("stub.witness")]
    OTHER = [bl("stub.structMa")]
    UNKNOWN_X0 = [ldr(0, 1)]

    def calls(target, *values):
        return [*[word for value in values for word in (*value, bl(target))], RET]

    def passing(name, why, callee, row, values, rule="5.2 4", edits=()):
        where = "sh.site" if callee in (table_callee, type_callee) else "jumper"
        made(name, rule, why, {where: callee(row), "probe": calls(where, *values)}, edits, {where: row})

    full = address("table.full")

    # -------------------------------------------------------------- terms and union rules

    made("passed-base-image", "5.2", "the image as it is: the callees have no call and are not internal")
    passing("table-passed", "one table: no base keys, closed", table_callee, TABLE, [full])
    passing("two-tables", "the union of two tables", table_callee, TABLE, [full, address("table0")])
    passing("eight-tables", "eight addresses stay tables", table_callee, TABLE, [address(t) for t in TABLES[:8]])
    passing("nine-tables", "nine addresses stay tables, the limit is 64", table_callee, TABLE,
            [address(t) for t in TABLES])
    passing("witness-passed", "the result of swift_getWitnessTable", table_callee, WITNESS, [WIT])
    passing("table-and-witness", "they give witness", table_callee, WITNESS, [full, WIT])
    passing("table-and-nothing", "nothing known absorbs", table_callee, NOTHING_8, [full, UNKNOWN_X0])
    passing("address-of-no-table", "any other term is nothing known", table_callee, NOTHING_8,
            [address("plain.word")])
    passing("table-and-types", "two other kinds give nothing known", table_callee, NOTHING_8,
            [full, metadata("acc.Root")])

    root_type = kept("class", "passedType", 80, ["fn.r0"], [("s", "slot", 80)], bases=("Root",), exact=True)
    root_type["base"] = descriptor("Root")
    passing("class-metadata-passed", "metadata of Root: the base alone", type_callee, root_type,
            [metadata("acc.Root")], rule="4 passedType 6")
    passing("class-metadata-and-other", "types(other) absorbs: not all are known classes", type_callee, NOTHING_80,
            [metadata("acc.Root"), OTHER])
    passing("struct-metadata-is-no-class", "Box is a struct", type_callee, NOTHING_80, [metadata("acc.Box")])
    eight = kept("class", "passedType", 80, ["fn.w0"], [("s", "slot", 80)], bases=CLASSES[:8],
                 exact=True)
    passing("eight-types", "eight types stay", type_callee, eight,
            [metadata(f) for f in ACCESSORS[:8]])
    nine = kept("class", "passedType", 80, ["fn.w0"], [("s", "slot", 80)], bases=CLASSES, exact=True)
    passing("nine-types", "nine types stay, the limit is 64", type_callee, nine,
            [metadata(f) for f in ACCESSORS])

    def value(targets, why, bases, stated=True):
        row = kept("valueWitness", "passedType", 8, targets, VALUE_LOADS, why=why, bases=bases,
                   exact=True if bases else None, stated=stated)
        if len(bases) == 1:
            row["base"] = descriptor(bases[0])
        return row

    passing("value-of-a-generic-struct", "Box gives its slot, its table is made at run time", value_callee,
            value(["fn.x1"], "runtimeTable", ("Box",)), [metadata("acc.Box")], rule="6 runtimeTable")
    # A class term is proven class metadata by the row above, so the basis is `metadata`, without a base.
    passing("value-of-a-class", "passedType proves class metadata: valueWitness metadata", value_callee,
            {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 8, "targets": [],
             "loads": VALUE_LOADS, "closed": False, "openReason": "baseUnknown", "baseReason": "notStated"},
            [metadata("acc.Root")], rule="4 metadata 5")
    # `handled` is the accessor of Point here.
    accessor = a.rel(("Point", 12), "handled")
    passing("value-of-a-struct", "Point is exact and its table has the slot: closed", value_callee,
            value(["fn.x1"], None, ("Point",)), [metadata("handled")], rule="6", edits=[accessor])
    passing("value-of-a-struct-from-c", "Point has foreignInitialization: the runtime may use another image's record",
            value_callee, value(["fn.x1"], "runtimeTable", ("Point",)), [metadata("handled")], rule="6 runtimeTable",
            edits=[accessor, a.u32("Point", 0x20051)])
    passing("value-of-a-struct-and-a-class", "the class gives no candidate: open, not noSlot", value_callee,
            value(["fn.x1"], "candidateUnknown", ("Point", "Root")), [metadata("handled"), metadata("acc.Root")],
            rule="4 noSlot 6", edits=[accessor])
    passing("value-of-other", "types(other): passedType without a base", value_callee,
            value([], "baseUnknown", (), stated=False), [OTHER], rule="6 baseUnknown")
    passing("value-of-a-struct-and-other", "other absorbs the struct", value_callee,
            value([], "baseUnknown", (), stated=False), [metadata("acc.Box"), OTHER])

    def objects(targets, why, bases, exact=True):
        row = kept("class", "passedObject", 80, targets, OBJECT_LOADS, why=why, bases=bases, exact=exact)
        if len(bases) == 1:
            row["base"] = descriptor(bases[0])
        return row

    passing("object-passed", "a fresh Root", object_callee, objects(["fn.r0"], None, ("Root",)), [obj("acc.Root")])
    passing("element-that-gives-no-candidate", "the slot of C0 at 80 is a number: the set is open", object_callee,
            objects(["fn.r0"], "candidateUnknown", ("Root", "C0")), [obj("acc.Root"), obj("fn.x0")],
            rule="6 candidateUnknown", edits=a.number(("C0.a", 80), 8))
    lacking = unknown("noSlot", [("isa", "load", 0), ("s", "slot", 96)])
    made("no-slot-in-one-element", "4 noSlot 5.2", "Root has a method at 96, Leaf has none",
         {"jumper": [At("isa", ldr(8, 0)), At("s", ldr(9, 8, 96)), site(blr(9), "blr", lacking), RET],
          "probe": calls("jumper", obj("acc.Root"), obj("acc.Leaf"))}, rows={"jumper": lacking})
    passing("eight-classes", "eight classes of objects stay", object_callee,
            objects(["fn.w0"], None, CLASSES[:8]), [obj(f) for f in ACCESSORS[:8]])
    passing("nine-classes", "nine classes of objects stay, the limit is 64", object_callee,
            objects(["fn.w0"], None, CLASSES),
            [obj(f) for f in ACCESSORS])
    passing("objects-and-types", "two other kinds give nothing known", object_callee, NO_OBJECT,
            [obj("acc.Root"), metadata("acc.Root")])

    # The receiver of `recv` is an object of Root or below it; `trecv` has the metadata of one.
    inexact = objects(["fn.r0", "fn.c0"], None, ("Root",), exact=False)
    receiver = [At("t", ldr(9, 20, 88)), mov(0, 20), bl("jumper"), RET]
    made("exact-and-not-exact", "5.2", "the receiver of recv and a fresh Root: Root not exact",
         {"jumper": object_callee(inexact), "probe": calls("jumper", obj("acc.Root")),
          "recv": [mov(0, 20), bl("jumper"), RET]}, rows={"jumper": inexact})
    family = kept("class", "passedType", 80, ["fn.r0", "fn.c0"], [("s", "slot", 80)], bases=("Root",), exact=False)
    family["base"] = descriptor("Root")
    made("receiver-type-passed-on", "5.2", "the receiver type of trecv: the family",
         {"sh.site": type_callee(family), "trecv": [mov(0, 20), bl("sh.site"), RET]}, rows={"sh.site": family})

    # -------------------------------------------------------------- the least solution

    def rows_table(row):
        return {"sh.site": row}

    hand = [b("sh.site")]
    made("handed-on", "5.2", "jumper hands x0 on by a tail B",
         {"sh.site": table_callee(TABLE), "jumper": hand, "probe": calls("jumper", full)}, rows=rows_table(TABLE))
    made("handed-on-from-a-method", "5.2", "x0 of a function that is not internal is nothing known",
         {"sh.site": table_callee(NOTHING_8), "arecv": [b("sh.site")], "probe": calls("sh.site", full)},
         rows=rows_table(NOTHING_8))
    loop = [cbnz(1, "jumper", 8), b("sh.site"), b("jumper")]
    made("cycle-with-an-answer", "5.2", "jumper calls itself and hands on",
         {"sh.site": table_callee(TABLE), "jumper": loop, "probe": calls("jumper", full)}, rows=rows_table(TABLE))
    made("a-caller-that-nothing-enters", "5.2 internal", "jumper only calls itself: what it passes proves nothing",
         {"sh.site": table_callee(NOTHING_8), "jumper": loop, "probe": calls("sh.site", full)},
         rows=rows_table(NOTHING_8))
    made("only-a-cycle-without-an-answer", "5.2 internal", "nothing leads into jumper, so nothing into the callee",
         {"sh.site": table_callee(NOTHING_8), "jumper": loop}, rows=rows_table(NOTHING_8))
    def open_branch(**refusal):
        return {"state": "unknown", "reason": "noTable", "tailCall": True, "refusal": refusal}

    UNFED = open_branch(by="callerUnknown", at=("jumper", 8))
    made("branch-on-what-a-self-caller-hands-on", "5.2 internal",
         "the one address that is passed does not close it: jumper, which nothing enters, calls as well",
         {"sh.site": [site(br(0), "br", UNFED)], "probe": [adr(0, "fn.x0"), b("sh.site")],
          "jumper": [ldr(1, 1), cbz(1, "jumper"), b("sh.site")]}, rows={"sh.site": UNFED})
    UNLED = open_branch(by="notInternal", condition=6)
    made("branch-that-only-a-self-caller-reaches", "5.2 internal", "nothing leads into jumper, so nothing into here",
         {"sh.site": [site(br(0), "br", UNLED)], "jumper": [ldr(1, 1), cbz(1, "jumper"), b("sh.site")]},
         rows={"sh.site": UNLED})
    circle = {"jumper": [cbz(1, "sh.move"), b("sh.site")], "sh.move": [b("jumper")]}
    made("circle-that-nothing-enters", "5.2 internal", "two functions that only each other call are not internal",
         {"sh.site": table_callee(NOTHING_8), **circle, "probe": calls("sh.site", full)}, rows=rows_table(NOTHING_8))
    made("circle-that-an-export-enters", "5.2 internal", "probe is exported and calls into the circle: all internal",
         {"sh.site": table_callee(TABLE), **circle, "probe": calls("jumper", full)},
         a.trie(trie([("_$s4Demo4OpenCMn", export(a.offset("Open"))), ("_e", export(a.offset("probe")))])),
         rows_table(TABLE))

    # -------------------------------------------------------------- each condition of `internal`

    base = {"sh.site": table_callee(NOTHING_8), "probe": calls("sh.site", full)}

    def broken(name, why, edits=(), bodies=None, rule="5.2 internal"):
        made(name, rule, why, {**base, **(bodies or {})}, edits, rows_table(NOTHING_8))

    start = a.offset("sh.site")
    broken("declaration-of-f", "a method descriptor of Imp names the callee", [a.rel(("Imp.m0", 4), "sh.site")])
    broken("pointer-slot-to-f", "a slot resolves to the callee", [a.rebase("spare", "sh.site")])
    broken("pointer-slot-to-a-record-of-f", "a slot resolves to a word that leads to the callee",
           [a.rebase("spare", "rec.recv"), a.rel("rec.recv", "sh.site")])
    broken("code-gives-the-address", "an ADR of the callee",
           bodies={"probe": [adr(8, "sh.site"), *calls("sh.site", full)]})
    broken("name-at-f", "the export trie has a name at the callee",
           a.trie(trie([("_$s4Demo4OpenCMn", export(a.offset("Open"))), ("_f", export(start))])))
    command = a.command(0x29)
    broken("lc-main-at-f", "the entry of LC_MAIN",
           [a.raw(command, struct.pack("<I", 0x80000028)), a.raw(command + 8, struct.pack("<Q", start))])
    broken("lc-unixthread", "an image with LC_UNIXTHREAD", [a.raw(command, struct.pack("<I", 0x5))])
    broken("lc-routines", "an image with LC_ROUTINES_64", [a.raw(command, struct.pack("<I", 0x1A))])
    broken("lc-function-variants", "a table of function variants names further entries",
           [a.raw(command, struct.pack("<I", 0x37))])
    broken("relative-word-to-f", "a signed word leads to the callee from its own address",
           [a.rel("rec.recv", "sh.site")])
    broken("image-offset-of-f", "a signed word leads to the callee from imageBase", [a.u32("plain.word", start)])
    passing("word-in-unwind-info-to-f", "the unwind table of __TEXT says where functions start: f stays internal",
            table_callee, TABLE, [full], rule="5.2 internal", edits=[a.rel("unwind.spare", "sh.site")])
    broken("word-in-unwind-info-of-another-segment", "a section of that name outside __TEXT counts",
           [a.rel("unwind.data", "sh.site")])
    where = a.va("spare.typeref") | 1
    broken("unaligned-word-in-typeref", "in __swift5_typeref every address counts",
           [a.write(where, struct.pack("<i", a.va("sh.site") - where))])
    broken("caller-with-another-entry", "one call is in the function with a handler table",
           bodies={"handled": [adr(0, "table.full"), bl("sh.site")]})

    # -------------------------------------------------------------- after the review of version 3

    code = struct.pack("<I", 0x80000400)  # the flags of a section with instructions
    broken("adr-of-f-outside-every-function", "an ADR in a code section that no function holds",
           [a.raw(a.section_header("__TEXT", "__spare") + 64, code),
            a.u32("spare.code", adr(8, "sh.site")(a.at["spare.code"], a.at))])
    broken("word-in-a-typeref-section-with-instructions", "__swift5_typeref counts even with instruction flags",
           [a.raw(a.section_header("__TEXT", "__swift5_typeref") + 64, code),
            a.write(where, struct.pack("<i", a.va("sh.site") - where))])

    # `probe` is here the destroy of Point or of Box, too: x1 holds its own metadata.
    def witness_of(table):
        return a.rebase((table, 8), "probe")

    own = value(["probe"], None, ("Point",))
    made("own-metadata-passed", "5.2", "the own metadata of a value witness of Point is types of Point",
         {"jumper": value_callee(own), "probe": [mov(0, 1), bl("jumper"), RET]}, [witness_of("vwt.point")],
         {"jumper": own})
    unnamed = value([], "baseUnknown", (), stated=False)
    for name, why, mark, row in (
            ("generic-argument-passed", "the first generic argument of Box is some type", [], unnamed),
            ("mark-below-the-load", "the metadata has a mark: the load built on it gives nothing", [autdza(1)],
             NO_VALUE)):
        made(name, "5.2 marks", why,
             {"jumper": value_callee(row), "probe": [*mark, ldr(0, 1, 16), bl("jumper"), RET]},
             [witness_of("vwt.box")], {"jumper": row})
    passing("mark-on-the-passed-term", "a signed register gives nothing known", table_callee, NOTHING_8,
            [[*full, autdza(0)]], rule="5.2 marks")

    # -------------------------------------------------------------- condition 4 and the trie of condition 2

    def no_receivers():
        """Without a trie or without all pointers there is no receiver at all."""
        def lost(offset):
            return unknown("receiverNotProven", [("isa", "load", 0), ("slot", "slot", offset)])
        rows = {key: lost(80) for key in ("recv", "arecv", "orecv", "mrecv", "srecv")}
        rows.update(lrecv=lost(88), grecv=lost(88), trecv=unknown("receiverNotProven", [("slot", "slot", 80)]))
        return rows

    command = a.command(0x80000033)
    made("no-export-trie", "5.2 internal", "without a trie command nothing is internal", base,
         [a.raw(command, struct.pack("<I", 0x2A))], {**no_receivers(), "sh.site": NOTHING_8})
    made("declined-export-trie", "5.2 internal", "a label without end", base,
         a.trie(b"\0\x01abc"), {**no_receivers(), "sh.site": NOTHING_8})

    fixups = struct.unpack_from("<I", a.data, a.command(0x80000034) + 8)[0]
    starts = fixups + struct.unpack_from("<I", a.data, fixups + 4)[0]
    records = [struct.unpack_from("<I", a.data, starts + 4 + 4 * i)[0]
               for i in range(struct.unpack_from("<I", a.data, starts)[0])]
    last = starts + [r for r in records if r][-1]  # that of the last segment with a chain
    made("chain-declined-nothing-internal", "5.2 internal", "a page start with the high bit: a pointer can be unread",
         base, [a.raw(last + 22, struct.pack("<H", 0x8000))], {**no_receivers(), "sh.site": NOTHING_8})

    # -------------------------------------------------------------- the order of the bases, with marks

    def isa_marked(k, row):
        return [mov(17, 0), movk48(17, k), At("isa", ldr(16, 0)), autda(16, 17), At("s", ldr(9, 16, 80)),
                site(blr(9), "blr", row), RET]

    def table_marked(k, row):
        return [subi(17, 0, 8), movk48(17, k), At("v", ldur(8, 0, -8)), autda(8, 17), At("s", ldr(9, 8, 8)),
                site(blr(9), "blr", row), RET]

    def marked(name, why, body, k, row, value):
        made(name, "4 order", why, {"jumper": body(k, row), "probe": calls("jumper", value)}, rows={"jumper": row})

    marked("isa-mark-with-objects", "passedObject before isaAuth", isa_marked, 0x6AE1,
           objects(["fn.r0"], None, ("Root",)), obj("acc.Root"))
    marked("isa-mark-without-objects", "nothing known: isaAuth", isa_marked, 0x6AE1,
           {"state": "proven", "table": "class", "basis": "isaAuth", "offset": 80, "targets": [],
            "loads": OBJECT_LOADS, "closed": False, "openReason": "baseUnknown", "baseReason": "notStated"},
           UNKNOWN_X0)
    marked("other-mark-on-the-isa", "a mark that is no isa mark: no basis", isa_marked, 0x1111, NO_OBJECT,
           obj("acc.Root"))
    marked("signed-table-with-types", "passedType before pointerAuth", table_marked, 0x2E3F,
           value(["fn.x1"], "runtimeTable", ("Box",)), metadata("acc.Box"))
    marked("signed-table-without-types", "nothing known: pointerAuth", table_marked, 0x2E3F,
           {"state": "proven", "table": "valueWitness", "basis": "pointerAuth", "offset": 8, "targets": [],
            "loads": VALUE_LOADS, "closed": False, "openReason": "baseUnknown", "baseReason": "notStated"},
           UNKNOWN_X0)

    # -------------------------------------------------------------- §3, open switches

    def switch(first, rest, row, table="tail", plus=0):
        """No check in front of the table; the anchor is the word behind the BR."""
        return [first, adr(9, "anchor"), adrp(8, table), lo(8, 8, table, plus), 0xB8A07800 | 8 << 5 | 10,
                add(10, 9, 10), site(br(10), "br", row), At("anchor", NOP), *rest]

    def through(body):
        """No block behind the body that nothing reaches: its last word runs on to the end of `probe`."""
        return [*body, *[NOP] * (71 - len(body))]

    def entries(body, targets, table="tail", plus=0):
        labels = {item.name: i for i, item in enumerate(body) if isinstance(item, At)}
        words = [4 * (labels[t] - labels["anchor"]) if t in labels else t for t in targets]
        return a.write(a.va(table) + plus, b"".join(struct.pack("<i", w) for w in words))

    EXTENT = unknown("tableExtent")
    AFTER = unknown("untypedTable", [("l", "slot", 0)])
    closed = {"state": "unknown", "reason": "otherEntry"}

    def cases_of(row):
        return [site(blr(19), "blr", row), RET, At("c1", site(blr(19), "blr", row))]

    def opened(name, why, body, targets, table="tail", plus=0):
        made(name, "3 open switches", why, {"probe": through(body)}, [entries(body, targets, table, plus)])

    body = switch(At("l", ldr(19, 1)), cases_of(AFTER), EXTENT)
    opened("open-switch", "the cases take the state at the BR; the table ends with its data place", body,
           ["anchor", "c1"])
    body = switch(At("l", ldr(19, 1)), cases_of(AFTER), EXTENT, "jt1")
    opened("open-switch-with-4096-entries", "4096 possible entries are not too many", body, ["anchor", "c1"],
           "jt1")
    body = switch(At("l", ldr(19, 1)), cases_of(closed), closed, "jt")
    opened("open-switch-with-4097-entries", "more than 4096 make it no open switch", body, ["anchor", "c1"], "jt")
    body = switch(At("l", ldr(19, 1)), cases_of(closed), closed)
    opened("first-entry-is-no-case", "the first entry leads out of the function", body, [0x1000, "c1"])
    body = switch(At("l", ldr(19, 1)), [site(blr(19), "blr", closed), RET, At("c1", RET),
                                        site(blr(19), "blr", closed)], closed)
    opened("block-that-no-path-reaches", "the path condition fails: no open switch", body, ["anchor", "c1"])
    # The second table starts two words behind the first, and D's document has a record for it: the first
    # switch has two possible entries. The second table's first entry, 9 words, would lead the first switch to
    # `w`, where its x19 and that of the second switch would meet.
    second = unknown("untypedTable", [("m", "slot", 0)])
    body = [At("l", ldr(19, 1)), adr(9, "anchor"), adrp(8, "tail"), lo(8, 8, "tail"), 0xB8A07800 | 8 << 5 | 10,
            add(10, 9, 10), site(br(10), "br", EXTENT), At("anchor", RET),
            At("m", ldr(19, 2)), adr(9, "anchor2"), adrp(8, "tail"), lo(8, 8, "tail", 8), 0xB8A07800 | 8 << 5 | 10,
            add(10, 9, 10), site(br(10), "br", EXTENT), At("anchor2", RET),
            At("w", site(blr(19), "blr", second)), *[NOP] * 7, At("far", NOP)]
    made("table-ends-at-the-next-record", "3 open switches", "the record of D at the second table",
         {"probe": through(body)}, [a.write("tail", struct.pack("<4i", 0, 4, 36, 4))])

    # -------------------------------------------------------------- §4, indicated

    def indicated(offset):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": offset,
                "loads": [("v", "load", -8), ("s", "slot", offset)]}

    def no(offset=8, first=-8):
        return unknown("untypedTable", [("v", "load", first), ("s", "slot", offset)])

    def call(register, offset, row, first=-8, before=()):
        return [*before, At("v", ldur(8, register, first)), At("s", ldr(9, 8, offset)), site(blr(9), "blr", row), RET]

    def plain(name, why, body):
        made(name, "4 indicated", why, {"probe": body})

    plain("indicated-metadata-in-its-register", "destroy takes the metadata in x1", call(1, 8, indicated(8)))
    plain("indicated-metadata-in-x2", "offset 0 takes it in x2", call(2, 0, indicated(0)))
    plain("indicated-metadata-in-x3", "offset 56 takes it in x3", call(3, 56, indicated(56)))
    loaded = indicated(8)
    loaded["loads"] = [("l", "load", 0), *loaded["loads"]]
    plain("indicated-metadata-that-is-a-load", "m is a load",
          call(19, 8, loaded, before=[At("l", ldr(19, 0)), mov(1, 19)]))
    plain("indicated-register-does-not-hold-it", "x1 holds another term", call(2, 8, no()))
    plain("indicated-no-role-at-the-offset", "64 is no function of a value witness table", call(1, 64, no(64)))
    plain("indicated-table-not-in-front", "t is load(m, -16)", call(1, 8, no(first=-16), first=-16))
    plain("indicated-m-is-a-witness-table", "m is neither an argument nor a load",
          call(1, 8, no(), before=[bl("stub.witness"), mov(1, 0)]))

    def signed(k, row):
        return [subi(17, 1, 8), movk48(17, k), At("v", ldur(8, 1, -8)), autda(8, 17), At("s", ldr(9, 8, 8)),
                site(blr(9), "blr", row), RET]

    plain("indicated-has-its-own-mark", "a signed table is proven by pointerAuth instead", signed(
        0x2E3F, {"state": "proven", "table": "valueWitness", "basis": "pointerAuth", "offset": 8, "targets": [],
                 "loads": VALUE_LOADS, "closed": False, "openReason": "baseUnknown", "baseReason": "notStated"}))
    plain("indicated-other-mark", "another modifier: not indicated", signed(0x1111, no()))

    # ------------------------------------------------------------------ §3, addresses that move
    # The slot at sp + 8 holds a load; an address made at sp + 32 may go back to it.

    def moved(name, why, *words, kept=False, before=()):
        row = unknown("untypedTable", [("t", "slot", 0)]) if kept else unknown("untracked")
        made(f"moved-{name}", "3 addresses that move", why, {"probe": [
            subi(SP, SP, 64), At("t", ldr(8, 0)), str_(8, SP, 8), addi(9, SP, 32), *before, *words,
            ldr(19, SP, 8), site(blr(19), "blr", row), RET]})

    through = str_(2, 9)  # a store at x9, which the flow cannot place when x9 is unknown
    moved("by-nothing", "the store is at sp + 32", through, kept=True)
    moved("compared-only", "SUBS that writes no register moves nothing", 0xEB01013F, ldr(9, 3), through, kept=True)
    moved("by-sub-of-a-register", "it can go back", 0xCB010129, through)
    moved("by-sub-of-a-shifted-register", "it can go back", 0xCB010D29, through)
    moved("by-add-of-a-register", "the number can be negative", 0x8B010129, through)
    moved("by-add-of-an-extended-register", "the number can be negative", 0x8B21CD29, through)
    moved("by-madd", "an index times a size, added to it", 0x9B0A2429, through)
    moved("by-a-mask", "AND of an immediate goes down", 0x927CED29, through)
    moved("by-subs-of-an-immediate", "a SUB that sets flags is not followed", 0xF1008129, through)
    moved("by-a-post-index-register", "a vector load moves its base by a register", 0x4CC17D20, through)
    moved("by-a-bit-field-clear", "BFC keeps a part of x9, so x9 is a source of it", 0xB37C0FE9, through)
    moved("by-a-bit-field-insert", "BFXIL keeps a part of x9", 0xB3400C29, through)
    moved("by-movk-of-the-low-16-bits", "MOVK with LSL #0 keeps the rest of x9", 0xF2800209, through)
    moved("not-by-movk-of-the-high-16-bits", "MOVK with LSL #48 moves nothing", movk48(9, 16), through, kept=True)
    moved("store-with-the-frame-as-index", "x9 is the index of the store, not its base", 0xF8296822)
    moved("then-a-call", "the callee can write below the address", 0xCB010120, bl("fn.x0"))
    moved("store-with-a-register-offset", "the store itself can go back", 0xF8216922)
    moved("in-a-loop", "x9 holds two addresses where the paths meet", through, subi(9, 9, 8),
          cbnz(1, "probe", 16))
    made("moved-by-a-mask-into-sp", "3 addresses that move", "an aligned SP lies at an unknown place below", {"probe": [
        subi(SP, SP, 64), At("t", ldr(8, 0)), str_(8, SP, 8), addi(29, SP, 0), addi(9, SP, 32), 0x927CED3F,
        addi(10, SP, 0), str_(2, 10), ldr(19, 29, 8), site(blr(19), "blr", unknown("untracked")), RET]})
    made("moved-by-a-sum-into-sp", "3 addresses that move", "SP moves by an amount that the flow does not know", {"probe": [
        subi(SP, SP, 64), At("t", ldr(8, 0)), str_(8, SP, 8), addi(29, SP, 0), addi(9, SP, 32), 0x8B21C13F,
        addi(10, SP, 0), str_(2, 10), ldr(19, 29, 8), site(blr(19), "blr", unknown("untracked")), RET]})
    moved("on-one-path", "x9 is an address of the frame on one path: kept without its number, at or above 32",
          cbz(1, "probe", 24), mov(9, 3), through, kept=True)
    moved("in-a-slot", "a slot holds two addresses where the paths meet", ldr(9, SP, 16), through, subi(9, 9, 8),
          str_(9, SP, 16), cbnz(1, "probe", 20), before=[str_(9, SP, 16)])
