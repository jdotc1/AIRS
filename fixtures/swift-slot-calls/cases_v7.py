"""Hand-made cases of version 7 of the slot calls: a closed set states its context by what its targets read, and
`_swift_dynamicCast` is a C function. The negative cases stand first.

cases.py loads this file and passes its own names to `build`, which adds two images and their cases. The rows are
worked out from the contract text of the version 7 design."""
import struct

BRK = 0xD4200020

# What a design review may still change: what a closed set states by its members. `context` is a context row,
# `unstated` a row with no context, `none` a row with `context` `none`.
REVIEW = {
    "one member reads and one takes no context": "context",
    "one member reads and one does neither": "context",
    "one way of a member reads and one returns": "context",
    "one way of a member reads and one calls": "context",
}


class Full(list):
    """A function that fills its room with traps: the padding adds no RET that nothing leads to."""

    full = True


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, mov, blr, br, str_, SP, adr, adrp, lo, bl, b, cbz = (G[n] for n in (
        "ldr", "mov", "blr", "br", "str_", "SP", "adr", "adrp", "lo", "bl", "b", "cbz"))
    RET, NOP, unknown, other_entry = (G[n] for n in ("RET", "NOP", "unknown", "other_entry"))
    encoded, uleb, B = G["encoded"], G["uleb"], G["B"]

    SYMBOLS = {"retain": "_swift_retain", "cast": "_swift_dynamicCast", "willThrow": "_swift_willThrow",
               "ext": "_other", "alloc": "_swift_allocObject", "accessor": "_$s4Main5ThingVMa",
               "stackFail": "___stack_chk_fail"}

    def csel(d, n, m, condition=1):
        return 0x9A800000 | m << 16 | condition << 12 | n << 5 | d

    def stp(t, u, n, offset=0):
        return 0xA9000000 | offset // 8 << 15 | u << 10 | n << 5 | t

    def blraaz(n):
        return 0xD63F081F | n << 5

    def blraa(n, m):
        return 0xD73F0800 | n << 5 | m

    CMP = 0xF100001F  # cmp x0, #0
    REFUSED = 0xFFFFFFFF  # no instruction

    # The function that takes a pair of arguments and calls it. Nothing calls it and it is not exported.
    TAKEN = {"state": "function", "call": "swift", "context": "x20", "pair": "arguments", "closed": False,
             "openReason": "notInternal", "openDetail": 5, "targets": [], "loads": []}
    BODIES = {"take": [mov(20, 1), site(blr(0), "blr", TAKEN), ldr(20, SP, 0)]}
    # `listed` is an asynchronous continuation and `returns` an asynchronous return: x20 can hold an error.
    SIZES = {"probe": 72, "maker": 12, "take": 8, "c1": 8, "c2": 8, "reads": 12, "quiet": 12, "other": 12,
             "listed": 8, "returns": 8}
    ORDER = list(SIZES)
    G["SIZES"].update(SIZES)

    def layout(at, signed):
        image = G["Image"](subtype=2, pointer_format=12) if signed else G["Image"]()
        section = image.section
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        for label, name in (("__swift_as_cont", "listed"), ("__swift_as_ret", "returns")):
            entry = section("__TEXT", label, 4).label(label)
            entry.u32((at[name] - at[label]) & 0xFFFFFFFF if at else 0)
        section("__TEXT", "__const", 4).label("jt").u32(0, 4)  # the two cases of the switch
        got = section("__DATA_CONST", "__got", 8)
        section("__DATA", "__data", 8).label("plain.word").u64(0)
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, BODIES.get(name, [RET]), at.get(name, 0), at))
        for name in SYMBOLS:
            stubs.label(f"stub.{name}")
            if at:
                here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
                stubs.u32(adrp(16, "s")(here, {"s": slot}), ldr(16, 16, slot & 0xFFF), br(16))
            else:
                stubs.u32(0, 0, 0)
        for name, symbol in SYMBOLS.items():
            got.label(f"slot.{name}").bind(symbol)
        return image

    class Contexts(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, BODIES

        def __init__(self, signed):
            first = layout({}, signed).build()
            built = layout(first.addresses, signed).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G["PURE"])
            header = self.section_header("__TEXT", "__stubs")
            struct.pack_into("<I", data, header + 64, 8)
            struct.pack_into("<I", data, header + 72, 12)
            starts, previous = bytearray(), B.BASE
            for name in ORDER:
                starts += uleb(self.at[name] - previous)
                previous = self.at[name]
            starts += b"\0"
            starts += bytes(-len(starts) % 8)
            self.trie_at = len(data) + len(starts)
            for number, blob in ((0x26, bytes(starts)), (0x29, b""), (0x80000033, b"")):
                struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
                data += blob
            data += bytes(G["TRIE_ROOM"])
            linkedit = self.segment("__LINKEDIT")
            struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    IMAGE, SIGNED = "synthetic-contexts", "synthetic-contexts-arm64e"
    images = {IMAGE: Contexts(False), SIGNED: Contexts(True)}
    G["IMAGES"].update(images)

    def made(name, why, rows=None, image=IMAGE, edits=(), rule="5.4", **bodies):
        case(name, rule, why, bodies, edits, rows, image=image)

    # ------------------------------------------------------------------ the rows

    def members(state, targets, frm=None, basis="returned"):
        """The row of a closed set: `context` is a context row, and `from` belongs to it."""
        row = {"state": "function", "call": "swift" if state == "context" else "unstated", "closed": True,
               "targets": list(targets), "basis": basis, "loads": []}
        if state == "context":
            row.update(context="x20", contextBy="targets")
            if frm:
                row["contextFrom"] = frm
        elif state == "none":
            row["context"] = "none"
        return row

    def returning(*names):
        """A maker that returns one of one or two functions."""
        words = [adr(0, names[0]), RET] if len(names) == 1 else \
            [adr(8, names[0]), adr(9, names[1]), CMP, csel(0, 8, 9), RET]
        return Full(words + [BRK] * (SIZES.get("maker", 0) - len(words)))

    def called(row, *words, word=blr(0), form="blr", behind=()):
        """`words`, a call of the maker, the branch at its result, `behind`."""
        return [*words, bl("maker"), site(word, form, row), *behind, RET]

    RECEIVER = (mov(20, 5),)

    def member(name, why, state, body, also=None, image=IMAGE, frm="argument", **keys):
        """A closed set of `reads`, whose words are `body`, and of `also`, with a receiver in x20."""
        targets = ("reads",) if also is None else ("reads", "other")
        bodies = {"maker": returning(*targets), "reads": body,
                  "probe": called(members(state, targets, frm), *RECEIVER, **keys)}
        if also is not None:
            bodies["other"] = also
        made(name, why, image=image, **bodies)

    READ, QUIET = [mov(0, 20), RET], [RET]
    NEITHER = [str_(20, SP), RET]  # stored and never loaded back: no save, and no use

    # ------------------------------------------------------------------ negative: the targets

    member("v7-targets-take-no-context", "an object in x20, which no target takes: none", "none", QUIET, QUIET)
    member("v7-target-that-saves-and-restores-x20", "no use, but the store is a read", "unstated",
           [str_(20, SP), mov(20, 5), ldr(20, SP, 0), RET])
    member("v7-target-that-stores-x20-to-the-frame", "a spill: no use, but a read",
           "unstated", NEITHER)
    member("v7-target-that-stores-a-pair-to-the-frame", "STP of x20 with base SP is no use", "unstated",
           [stp(19, 20, SP), RET])
    member("v7-target-that-writes-x20-first", "a use ends at the write, a read does not", "unstated",
           [mov(20, 5), mov(0, 20), RET])
    member("v7-target-that-only-writes-x20", "a load from elsewhere is a plain write", "none", [ldr(20, 1), RET])
    member("v7-read-behind-a-call-of-the-image", "the way ends at a BL", "unstated",
           [bl("quiet"), mov(0, 20), RET])
    member("v7-read-behind-a-blr", "the way ends at a BLR", "unstated", [site(blr(1), "blr", unknown("noTable")), mov(0, 20), RET])
    member("v7-read-behind-an-unlisted-stub", "an import that is not a C function", "unstated",
           [bl("stub.ext"), mov(0, 20), RET])
    member("v7-read-behind-willthrow", "swift_willThrow is not in the list", "unstated",
           [bl("stub.willThrow"), mov(0, 20), RET])
    member("v7-read-behind-a-refused-word", "the way ends at the word", "unstated", [REFUSED, mov(0, 20), RET])
    member("v7-read-behind-a-br", "the way ends at a BR form", "unstated", [site(br(1), "br", {"state": "unknown", "reason": "noTable", "tailCall": True}), mov(0, 20),
                                                                        RET])
    member("v7-read-behind-a-trap", "the way ends at a trap", "none", [BRK, mov(0, 20), RET])
    member("v7-read-behind-a-branch-to-a-stub", "a branch that leaves the function ends the way", "unstated",
           [b("stub.ext"), mov(0, 20), RET])
    for name, function, why in (("v7-read-in-a-continuation", "listed", "an element of asyncContinuations"),
                                ("v7-read-in-an-async-return", "returns", "an element of asyncReturns")):
        made(name, why, maker=returning(function), probe=called(
            members("unstated", (function,)), *RECEIVER), **{function: READ})

    # ------------------------------------------------------------------ negative: the set and the site

    reading = {"reads": READ}
    takes = unknown("noTable")
    made("v7-open-set", "one caller passes a reader and one a word of data: no claim",
         rows={("take", 1): takes}, take=[mov(20, 5), site(blr(0), "blr", takes), RET],
         c1=[adr(0, "reads"), b("take")], c2=[ldr(0, 1, 8), b("take")], **reading)
    made("v7-blraaz-at-a-reader", "a C pointer call: no context row", image=SIGNED, maker=returning("reads"),
         probe=called(members("unstated", ("reads",)), *RECEIVER, word=blraaz(0), form="blraaz"), **reading)
    made("v7-blraa-at-a-reader", "a signed call with a discriminator is a context row", image=SIGNED,
         maker=returning("reads"), probe=called(
             members("context", ("reads",), "argument"), *RECEIVER, word=blraa(0, 17),
             form="blraa"), **reading)

    # ------------------------------------------------------------------ swift_dynamicCast

    def pair(row, between):
        return [mov(19, 0), mov(21, 1), mov(20, 1), site(blr(19), "blr", row), bl(between), ldr(20, SP, 0), RET]

    for name, why, between, row in (
            ("v7-willthrow-behind-the-pair-call", "swift_willThrow takes x20: no pair", "stub.willThrow",
             unknown("noTable")),
            ("v7-dynamiccast-behind-the-pair-call", "swift_dynamicCast takes nothing in x20: the pair row stays",
             "stub.cast", TAKEN)):
        made(name, why, probe=pair(row, between))

    # ------------------------------------------------------------------ positive: the targets

    member("v7-target-that-reads", "MOV X0, X20 is a use", "context", READ)
    member("v7-target-that-loads-through-x20", "a base is a read", "context", [ldr(8, 20, 16), RET])
    member("v7-target-that-stores-x20-elsewhere", "a store with another base is a use", "context",
           [str_(20, 2), RET])
    member("v7-read-behind-a-retain", "a C function ends no way", "context", [bl("stub.retain"), mov(0, 20), RET])
    member("v7-read-behind-a-dynamiccast", "swift_dynamicCast is a C function here too", "context",
           [bl("stub.cast"), mov(0, 20), RET])
    member("v7-read-behind-a-blr-of-a-c-function", "a BLR whose term is the import of swift_retain", "context",
           [adrp(16, "slot.retain"), G["ldr_lo"](16, 16, "slot.retain"),
            site(blr(16), "blr", {"state": "notSlot", "reason": "importPointer", "symbol": "swift_retain"}),
            mov(0, 20), RET])
    made("v7-thunk-that-branches-to-a-reader", "a B to the start of a function is followed", maker=returning("reads"),
         reads=[b("other")], other=READ, probe=called(members("context", ("reads",), "argument"), *RECEIVER))
    for name, why, body, other in (
            ("one member reads and one takes no context", "v7-mixed-set", READ, QUIET),
            ("one member reads and one does neither", "v7-mixed-set-with-neither", READ, NEITHER),
            ("one way of a member reads and one returns", "v7-read-on-one-way",
             [cbz(0, "read"), RET, At("read", mov(0, 20)), RET], None),
            ("one way of a member reads and one calls", "v7-read-on-one-way-beside-a-call",
             [cbz(0, "read"), bl("stub.ext"), RET, At("read", mov(0, 20)), RET], None)):
        member(why, name, REVIEW[name], body, other)

    # ------------------------------------------------------------------ where the context comes from

    def context_from(name, why, frm, *words, **bodies):
        made(name, why, maker=returning("reads"),
             probe=called(members("context", ("reads",), frm), *words), **reading, **bodies)

    context_from("v7-from-an-argument", "arg(x5)", "argument", mov(20, 5))
    context_from("v7-from-the-last-argument-register", "arg(x7)", "argument", mov(20, 7))
    context_from("v7-from-a-stack-argument", "a word that the caller left", "argument", ldr(20, SP, 0))
    context_from("v7-from-the-own-context", "x20 is never written", "ownContext")
    context_from("v7-from-the-own-context-given-back", "written back from a copy", "ownContext",
                 mov(19, 20), mov(20, 19))
    context_from("v7-from-a-load", "a field of an argument", "loaded", ldr(20, 1, 16))
    made("v7-from-a-word-of-a-result", "a load out of a result", maker=returning("reads"),
         probe=[bl("quiet"), ldr(20, 0, 16), bl("maker"),
                site(blr(0), "blr", members("context", ("reads",), "loaded")), RET], **reading)
    context_from("v7-from-an-address", "a constant is none of the kinds", None, adr(20, "plain.word", 4))
    context_from("v7-from-a-higher-register", "arg(x21)", None, mov(20, 21))
    made("v7-from-the-sibling-with-another-user", "the pair fails, and a sibling is left out",
         maker=returning("reads"), probe=[
             bl("maker"), mov(20, 1), mov(19, 0),
             site(blr(19), "blr", members("context", ("reads",))), bl("stub.ext"), RET], **reading)
    made("v7-from-the-target-itself", "returned(p, 0) is none of the kinds", maker=returning("reads"),
         probe=[bl("maker"), mov(20, 0), site(blr(0), "blr", members("context", ("reads",))), RET],
         **reading)

    # ------------------------------------------------------------------ two writes

    made("v7-two-writes-on-two-paths", "two different arguments meet: no kind", maker=returning("reads"),
         probe=[cbz(2, "other"), mov(20, 5), b("done"), At("other", mov(20, 6)), At("done", bl("maker")),
                site(blr(0), "blr", members("context", ("reads",))), RET], **reading)
    made("v7-a-path-from-the-start", "x20 is not the same on both paths", maker=returning("reads"),
         probe=[cbz(2, "done"), mov(20, 5), At("done", bl("maker")),
                site(blr(0), "blr", members("context", ("reads",))), RET], **reading)

    # ------------------------------------------------------------------ the arguments, and the counts

    def passed(*words):
        return [*words, adr(0, "reads"), b("take")]

    taken = members("context", ("reads",), "argument", basis="arguments")
    made("v7-context-row-of-a-passed-function", "the set comes from the callers",
         rows={("take", 1): taken}, take=[mov(20, 5), site(blr(0), "blr", taken), RET], c1=passed(), **reading)
    kept = {**TAKEN, "closed": True, "targets": ["reads"], "basis": "arguments"}
    del kept["openReason"], kept["openDetail"]
    made("v7-pair-row-and-context-row", "a pair row counts under swift, a context row under swiftContext",
         rows={("take", 1): kept}, c1=passed(), maker=returning("reads"),
         probe=called(members("context", ("reads",), "argument"), *RECEIVER), **reading)

    # ------------------------------------------------------------------ a new object

    # A new object needs a class, which the image of the calls has. `mrecv` is made the reader there and
    # `jumper` the maker.
    calls = G["PLAIN"]
    new = members("context", ("mrecv",), "new")
    made("v7-from-a-new-object", "object(T) of swift_allocObject", image=calls,
         jumper=Full([adr(0, "mrecv"), RET] + [BRK] * 14),
         mrecv=READ, probe=[bl("acc.Root"), bl("stub.alloc"), mov(20, 0), bl("jumper"), site(blr(0), "blr", new), RET])

    # ------------------------------------------------------------------ how a way goes on

    made("v7-conditional-branch-to-a-reader", "only a B goes on into another function", maker=returning("reads"),
         reads=[cbz(0, "other"), RET], other=READ, probe=called(members("unstated", ("reads",)), *RECEIVER))
    for name, function, why in (("v7-branch-into-a-continuation", "listed", "a B into asyncContinuations ends"),
                                ("v7-branch-into-an-async-return", "returns", "a B into asyncReturns ends")):
        made(name, why, maker=returning("reads"), reads=[b(function)],
             probe=called(members("unstated", ("reads",)), *RECEIVER), **{function: READ})
    # cmp x0, #1; csel x0, x0, xzr, ls; then the entry of `jt` behind the anchor.
    switch = [0xF100001F | 1 << 10, 0x9A800000 | 31 << 16 | 9 << 12, adr(9, "anchor"), adrp(8, "jt"),
              lo(8, 8, "jt"), 0xB8A07800 | 8 << 5 | 10, G["add"](10, 9, 10),
              site(br(10), "br", {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]}),
              At("anchor", RET), At("c1", mov(0, 20)), RET]
    member("v7-read-in-a-case-of-a-table-jump", "the edges of a table jump are followed", "context", switch)
    member("v7-read-behind-the-stack-check-that-fails", "___stack_chk_fail does not return", "unstated",
           [bl("stub.stackFail"), mov(0, 20), RET])
    member("v7-read-behind-a-blr-of-the-stack-check-that-fails", "the same through its import", "unstated",
           [adrp(16, "slot.stackFail"), G["ldr_lo"](16, 16, "slot.stackFail"),
            site(blr(16), "blr", {"state": "notSlot", "reason": "importPointer", "symbol": "__stack_chk_fail"}),
            mov(0, 20), RET])
    member("v7-read-beside-the-stack-check-that-fails", "the way that returns reads", "context",
           [cbz(0, "cold"), mov(0, 20), RET, At("cold", bl("stub.stackFail"))])
    member("v7-read-behind-an-accessor", "a BL to an accessor stub ends the way", "unstated",
           [bl("stub.accessor"), mov(0, 20), RET])
    member("v7-store-of-w20-to-the-frame", "a 32-bit store is no use", "unstated", [0xB9000000 | 31 << 5 | 20, RET])
    member("v7-stur-of-x20-to-the-frame", "STUR with base x29 is no use", "unstated",
           [0xF8000000 | 0x1F8 << 12 | 29 << 5 | 20, RET])
    member("v7-pre-indexed-store-of-x20", "writeback of SP is no use of x20", "unstated",
           [0xF8000C00 | 0x1F0 << 12 | 31 << 5 | 20, RET])
    member("v7-post-indexed-store-of-x20", "writeback of SP is no use of x20", "unstated",
           [0xF8000400 | 16 << 12 | 31 << 5 | 20, RET])
    member("v7-word-that-reads-and-writes-x20", "LDR X20, [X20] is a use", "context", [ldr(20, 20), RET])

    context_from("v7-from-an-object-of-no-known-class", "swift_allocObject of unknown metadata: no new", None,
                 bl("stub.alloc"), mov(20, 0))
    made("v7-x20-changed-by-a-call", "a callee that the flow walks through writes x20 between the write and the "
         "site: what it wrote is no kind", maker=returning("reads"), other=[adr(20, "plain.word", 4), RET],
         probe=called(members("context", ("reads",)), mov(20, 5), bl("other")), **reading)

    # ------------------------------------------------------------------ the cases of the design review

    split = members("context", ("reads",), "argument", basis="arguments")
    made("v7-function-in-x7-and-context-on-the-stack", "a closure's own context as a word of the stack: argument",
         rows={("take", 1): split}, take=[ldr(20, SP, 0), site(blr(7), "blr", split), RET],
         c1=[adr(7, "reads"), b("take")], **reading)
    arms = {"state": "function", "call": "swift", "context": "x20", "closed": True, "targets": ["quiet", "other"],
            "basis": "returned", "loads": []}
    made("v7-either-row-without-pair-beside-a-context-row", "P with arms (address, zero) and (address, stack): "
         "swift, no pair and no contextBy", maker=returning("reads"), probe=[
             CMP, adr(1, "quiet"), adr(2, "other"), csel(8, 1, 2), G["addi"](9, SP, 16), csel(20, 31, 9),
             site(blr(8), "blr", arms), ldr(20, SP, 0), ldr(20, 19, 16), bl("maker"),
             site(blr(0), "blr", members("context", ("reads",), "loaded")), RET], **reading)
    # Limits of §10, declared here: the row names x20 although what runs may take nothing there.
    stale = members("context", ("reads", "quiet"), "argument", basis="arguments")
    made("v7-reader-from-a-register-a-caller-leaves", "one caller passes what it did not set for this call: a "
         "context row (limit)", rows={("take", 1): stale}, take=[mov(20, 5), site(blr(0), "blr", stale), RET],
         c1=[adr(0, "quiet"), b("take")], c2=[adr(0, "reads"), b("take")], **reading)
    member("v7-c-function-that-reads-x20", "a hand-made C function among others: a context row on arm64 (limit)",
           "context", [str_(20, 2), RET], QUIET)
    made("v7-c-function-that-reads-x20-by-blraaz", "the same set called as a C pointer: unstated", image=SIGNED,
         maker=returning("reads", "other"), reads=[str_(20, 2), RET], other=QUIET,
         probe=called(members("unstated", ("reads", "other")), *RECEIVER, word=blraaz(0), form="blraaz"))

    # ------------------------------------------------------------------ behind a reload of x20

    def ldp(t, u, n, offset=0):
        return 0xA9400000 | offset // 8 << 15 | u << 10 | n << 5 | t

    def of_other(name, why, state, body, other):
        made(name, why, maker=returning("reads"), reads=body, other=other,
             probe=called(members(state, ("reads",), "argument" if state == "context" else None), *RECEIVER))

    # x20 is not written between the save and the reload, so a way reaches the reload.
    saved = [str_(20, SP), bl("quiet"), ldr(20, SP, 0)]
    paired = [stp(20, 19, SP), bl("quiet"), ldp(20, 19, SP)]
    of_other("v7-save-reload-and-branch-to-a-reader", "the reload gives x20 back, so the reader reads it: not none",
             "unstated", [*paired, b("other")], READ)
    of_other("v7-spill-reload-and-branch-to-a-reader", "the same with STR and LDR", "unstated",
             [*saved, b("other")], READ)
    of_other("v7-reload-from-an-unknown-address", "LDR X20, [X29] is a reload too", "unstated",
             [ldr(20, 29, 0), b("other")], READ)
    of_other("v7-save-reload-and-branch-to-no-reader", "the save is a read", "unstated",
             [*saved, b("other")], QUIET)

    def beside(row, callee):
        made(callee[0], callee[1], reads=callee[2], other=callee[3], probe=[
            mov(19, 0), mov(21, 1), mov(20, 1), bl("reads"), site(blr(19), "blr", row), ldr(20, SP, 0), RET])

    beside(unknown("noTable"), ("v7-call-of-a-save-reload-branch-to-a-reader", "that BL is not transparent: no pair",
                                [*saved, b("other")], READ))
    beside(unknown("noTable"), ("v7-call-of-a-save-and-reload", "a callee that saves x20 is not transparent",
                   [*saved, RET], QUIET))

    # ------------------------------------------------------------------ what reads x20, word by word

    for name, why, state, words in (
            ("csel-with-le", "the condition is no register", "none", [csel(0, 1, 2, 13)]),
            ("lsl-by-20", "the shift is no register", "none", [0xD3400000 | 44 << 16 | 43 << 10 | 1 << 5]),
            ("str-pre-indexed-by-minus-192", "the offset is no register", "none",
             [0xF8000C00 | 0x140 << 12 | 31 << 5]),
            ("ret-x20", "RET X20 is no read", "none", [0xD65F0000 | 20 << 5]),
            ("stxr-status-in-w20", "the status register is written: no use, but the way goes on to a read", "unstated",
             [0xC8007C00 | 20 << 16 | 1 << 5 | 2, mov(0, 20)]),
            ("stp-x20-x20", "a pair of x20 with itself is no save, and a store to the frame no use", "unstated",
             [stp(20, 20, SP), ldr(20, SP, 0)]),
            ("cbz-within", "CBZ reads", "context", [cbz(20, "end"), At("end", NOP)]),
            ("tbz", "TBZ reads", "context", [0x36000000 | 1 << 5 | 20]),
            ("ld1-post-indexed-by-x20", "the index of LD1 is read", "context",
             [0x4CC07000 | 20 << 16 | 1 << 5]),
            ("vector-load-with-index-x20", "LDR Q0, [X1, X20]", "context", [0x3CE06800 | 20 << 16 | 1 << 5]),
            ("cas", "the compared register of CAS is read", "context", [0xC8A07C00 | 20 << 16 | 1 << 5 | 2]),
            ("swp", "the stored register of SWP is read", "context", [0xF8208000 | 20 << 16 | 1 << 5 | 2]),
            ("ldadd", "the operand of LDADD is read", "context", [0xF8200000 | 20 << 16 | 1 << 5 | 2]),
            ("stxr-data", "the data register of STXR is read", "context", [0xC8007C00 | 2 << 16 | 1 << 5 | 20]),
            ("msr", "MSR NZCV, X20 reads", "context", [0xD51B4200 | 20])):
        member(f"v7-word-{name}", why, state, [*words, RET])
    of_other("v7-word-cbz-that-leaves", "CBZ of x20 reads it, though the way ends there", "context",
             [cbz(20, "other"), RET], QUIET)

    # ------------------------------------------------------------------ an arm without a function

    def chosen(name, why, row, never):
        made(name, why, maker=returning("reads"), other=never, probe=[
            mov(20, 5), bl("maker"), mov(19, 0), bl("other"), CMP, csel(8, 19, 0),
            site(blr(8), "blr", row), RET], **reading)

    chosen("v7-either-with-an-arm-that-never-returns", "the callee of one arm has no exit: open",
           unknown("untracked"), Full([BRK] * SIZES["other"]))
    chosen("v7-either-of-two-results", "both callees return: closed", members("context", ("reads", "quiet"),
           "argument"), Full([adr(0, "quiet"), RET] + [BRK] * (SIZES["other"] - 2)))

    # ------------------------------------------------------------------ marks and flag words

    lost = unknown("untracked")
    made("v7-select-with-a-marked-arm", "an arm with a mark gives no term", image=SIGNED, probe=[
        adr(1, "reads"), 0xDAC133E0 | 1, adr(2, "quiet"), CMP, csel(8, 1, 2), site(blr(8), "blr", lost), RET],
         **reading)
    for name, why, word in (("v7-selects-around-msr-nzcv", "MSR NZCV writes the flags: no pair", 0xD51B4200 | 9),
                            ("v7-selects-around-fjcvtzs", "FJCVTZS writes the flags: no pair",
                             0x1E7E0000 | 9)):
        made(name, why, take=[CMP, csel(8, 1, 3), word, csel(20, 2, 4), site(blr(8), "blr", lost),
                              ldr(20, SP, 0), RET])

    # ------------------------------------------------------------------ marks, words and other entries

    signed = members("context", ("reads",), "argument")
    made("v7-autiaz-before-the-call-of-a-result", "BL maker; AUTIAZ X0; BLR X0: the mark is disregarded",
         image=SIGNED, maker=returning("reads"),
         probe=[*RECEIVER, bl("maker"), 0xDAC133E0, site(blr(0), "blr", signed), RET], **reading)
    made("v7-async-return-out-of-a-word-context", "the context is loaded out of a result: the row has its loads",
         rule="3 async returns", probe=[
             0xB24403BD, bl("quiet"), ldr(22, 0, 16), At("l", ldr(1, 22, 8)),
             site(br(1), "br", {"state": "notSlot", "reason": "asyncReturn", "tailCall": True,
                                "loads": [("l", "slot", 8)]})])
    # The site of the import is in a function that a pointer jump enters anywhere. Its term is still the import,
    # so it stays a transparent call.
    member("v7-listed-import-in-a-function-with-another-entry", "the row is otherEntry; the call ends no way",
           "context", [adrp(16, "slot.retain"), G["ldr_lo"](16, 16, "slot.retain"),
                       site(blr(16), "blr", other_entry()), cbz(0, "jump"), mov(0, 20), RET,
                       At("jump", site(br(3), "br", other_entry()))])

    # A pointer out of a record whose place is a `word`, or a load out of one, is as one with nothing known.
    record = [G["ldp_w"](10, 12, 9), G["add_sxtw"](11, 9, 10)]
    made("v7-code-out-of-a-word", "a code term of a word: no record", rule="4 7",
         probe=[ldr(9, 19), *record, site(blr(11), "blr", lost), RET])
    made("v7-code-out-of-a-load-out-of-a-word", "a code term of a load out of a word: no record", rule="4 7",
         probe=[ldr(9, 19), ldr(9, 9, 8), *record, site(br(11), "br", unknown("untracked", tailCall=True))])
    made("v7-modifier-out-of-a-block", "MOVK of a stack block gives a blend: the row has its discriminator",
         rule="3 8", image=SIGNED, probe=[
             0x910003E9, 0xCB010135, 0x910002BF, mov(17, 21), G["movk48"](17, 0x1234), At("s", ldr(16, 0)),
             site(blraa(16, 17), "blraa", unknown("untypedTable", loads=[("s", "slot", 0)], discriminator=0x1234)),
             RET])

    # ------------------------------------------------------------------ x20 given and replaced

    # The reader is called with the new value of x20, which reads nothing of the caller's.
    renewed = [str_(20, SP), mov(20, 5), bl("other")]
    of_other("v7-replaced-reload-and-branch-to-a-reader", "behind the reload x20 is given again: not none",
             "unstated", [*renewed, ldr(20, SP, 0), b("other")], READ)
    of_other("v7-replaced-reload-and-return", "the save is a read", "unstated",
             [*renewed, ldr(20, SP, 0), RET], READ)
    made("v7-replaced-reload-and-branch-to-no-reader", "the save is a read",
         maker=returning("reads"), reads=[*renewed, ldr(20, SP, 0), b("quiet")], other=READ,
         probe=called(members("unstated", ("reads",)), *RECEIVER))
    of_other("v7-replaced-without-a-save-before-a-reader", "the way goes on behind the write to the reader",
             "unstated", [mov(20, 5), b("other")], READ)
    # The compiler can move the end of a function, its reload of x20 included, into a function of its own.
    TAIL = [ldr(20, SP, 0), b("quiet")]
    of_other("v7-tail-that-restores-x20", "a load of x20 out of a frame is a read", "unstated", [b("other")], TAIL)
    of_other("v7-call-that-restores-x20", "the same through a BL", "unstated", [bl("other"), RET], TAIL)
    of_other("v7-tail-that-loads-x20-elsewhere", "a load with another base is none", "none", [b("other")],
             [ldr(20, 1), b("quiet")])
    beside(unknown("noTable"), ("v7-call-of-a-tail-that-restores-x20", "that BL is not transparent: no pair",
                                [b("other")], TAIL))
    of_other("v7-reload-in-one-of-two-branches", "one way brings the given x20 to the common B: not none",
             "unstated", [str_(20, SP), mov(20, 5), cbz(0, "join"), ldr(20, SP, 0), At("join", b("other"))], READ)
    # A switch over all cases, with no check in front of its table: an open switch is a read, given or not.
    opened = [str_(20, SP), mov(20, 5), adr(9, "anchor"), adrp(8, "jt"), lo(8, 8, "jt"), 0xB8A07800 | 8 << 5 | 10,
              G["add"](10, 9, 10), site(br(10), "br", unknown("tableExtent")), At("anchor", ldr(20, SP, 0)),
              At("c1", NOP)]
    made("v7-open-switch-behind-a-write-of-x20", "the cases are not all known: not none", maker=returning("reads"),
         reads=Full(opened + [NOP] * (SIZES["reads"] - len(opened) - 1) + [RET]),
         probe=called(members("unstated", ("reads",)), *RECEIVER))
