"""Hand-made cases of version 5 of the slot calls: loaded words, the uses that prove metadata on every
path, uses in a callee that is walked through, the mangled name helper and witness jumps.

cases.py loads this file and passes its own names to `build`, which adds one image and its cases. Each case
is beside the nearest one that must give the other answer. The rows are worked out from the contract."""
import struct

PACIBSP, BRK, ENTER, LEAVE = 0xD503237F, 0xD4200020, 0xA9BF7BFD, 0xA8C17BFD


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, ldur, mov, add, addi, blr, br, str_, SP, subi = (G[n] for n in (
        "ldr", "ldur", "mov", "add", "addi", "blr", "br", "str_", "SP", "subi"))
    adr, adrp, lo, bl, b, cbz, cbnz = (G[n] for n in ("adr", "adrp", "lo", "bl", "b", "cbz", "cbnz"))
    RET, NOP, XZR, other_entry, unknown = (G[n] for n in ("RET", "NOP", "XZR", "other_entry", "unknown"))
    encoded, uleb, B = G["encoded"], G["uleb"], G["B"]

    IMAGE = "synthetic-uses"
    SYMBOLS = {"box": "_swift_allocBox", "lookup": "_swift_getTypeByMangledNameInContext", "ext": "_other",
               "dyn": "_swift_getDynamicType", "array": "_$sSaMa"}

    def ldrb(t, n, offset):
        return 0x39400000 | offset << 10 | n << 5 | t

    def bic(d, n, m):
        return 0x8A200000 | m << 16 | n << 5 | d

    def ldar(t, n):
        return 0xC8DFFC00 | n << 5 | t

    def swp(s, t, n):
        return 0xF8208000 | s << 16 | n << 5 | t

    # The mangled name helper, word for word, and the same behind PACIBSP, which only arm64e may have.
    HELPER = [0xA9BE4FF4, 0xA9017BFD, 0x910043FD, 0xAA0003F3, 0xF9400000, 0x92400008, 0xF100001F, 0xFA401900,
              0x54000120, 0xF9400029, 0x9360FD28, 0x8B29C020, 0xAA0803E1, 0xD2800002, 0xD2800003,
              bl("stub.lookup"), 0xF9000260, 0xA9417BFD, 0xA8C24FF4, RET]
    # The words of each function but its last RET, which the padding writes. The flow walks through a
    # function of at most 16 words that ends in its only RET and has one call at most.
    ENTER_BLOCK = [ldur(9, 19, -8), ldr(9, 9, 64), addi(9, 9, 15), 0x927CED29,  # the size, in whole 16 bytes
                   0x910003EA, 0xCB09014A, 0x9100015F]  # mov x10,sp; sub x10,x10,x9; mov sp,x10
    BODIES = {
        "get": [At("g", ldr(0, 0, 8))],  # a short callee that loads from its argument
        "getw": [ldr(0, 8)],  # one that loads a word: nothing is known of x8
        "boxes": [mov(0, 19), bl("stub.box")],
        "latesize": [bl("stub.ext"), *ENTER_BLOCK],  # a call, and then the block word
        "maker": [bl("stub.dyn")],  # gives the metadata of x1's dynamic type
        "named": HELPER[:-1],
        "signed": [PACIBSP, *HELPER[:-1]],
    }
    SIZES = {"opener": 2, **{name: len(words) + 1 for name, words in BODIES.items()}}
    ORDER = ["probe", "jumper", "opener", *BODIES]
    G["SIZES"].update(SIZES)

    def layout(at):
        image = G["Image"]()
        section = image.section
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        section("__TEXT", "__constg_swiftt", 4).label("jt").u32(*[0] * 8)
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

    class Uses(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, BODIES

        def __init__(self):
            first = layout({}).build()
            built = layout(first.addresses).build()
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
            entry = struct.pack("<IHH", 0, 0, 1)
            self.trie_at = len(data) + len(starts) + len(entry)
            for number, blob in ((0x26, bytes(starts)), (0x29, entry), (0x80000033, b"")):
                if number == 0x29:
                    self.data_entry = len(data)
                struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
                data += blob
            data += bytes(G["TRIE_ROOM"])
            linkedit = self.segment("__LINKEDIT")
            struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    a = Uses()
    G["IMAGES"][IMAGE] = a

    def uses(name, why, probe=None, jumper=None, opener=None, edits=(), rule="5.3"):
        bodies = {key: words for key, words in (("probe", probe), ("jumper", jumper), ("opener", opener))
                  if words is not None}
        case(name, rule, why, bodies, edits, image=IMAGE)

    # -------------------------------------------------------------- the rows

    TABLE_LOADS = [("v", "load", -8), ("s", "slot", 8)]
    OF_LOAD = [("m", "load", 8), *TABLE_LOADS]

    def proven(origin, source, loads=TABLE_LOADS, **keys):
        return {"state": "convention", "table": "valueWitness", "offset": 8, "loads": loads, **keys,
                "convention": {"role": "destroy", "origin": origin, "register": 1, "kept": [],
                               "metadataFrom": source}}

    def not_proven(loads=TABLE_LOADS, **keys):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                "conventionReason": "typeNotProven", "loads": loads, **keys}

    UNTRACKED = unknown("untracked")

    def argument(register, *loads):
        return {"root": "argument", "register": register, "loads": list(loads)}

    def destroy(m, row, tag=""):
        """A destroy of the value witness table in front of the metadata in x`m`."""
        return [At("v" + tag, ldur(8, m, -8)), At("s" + tag, ldr(9, 8, 8)), mov(1, m), site(blr(9), "blr", row)]

    def box(m):
        return [mov(0, m), bl("stub.box")]

    def word_row(words, label):
        """The source of a convention whose metadata is the word at `label` of probe."""
        index = next(i for i, item in enumerate(words) if isinstance(item, At) and item.name == label)
        return {"root": "word", "address": hex(a.at["probe"] + 4 * index), "index": 0, "loads": []}

    # -------------------------------------------------------------- uses on every path

    # One load, the metadata on one path and a plain pointer on the other.
    for name, why, before, one_path, row in (
            ("use-on-one-path", "the other path takes the word for something else", [], box(19), not_proven(OF_LOAD)),
            ("use-before-the-paths-part", "every path to the site goes through the use", box(19), [],
             proven("typeParameter", argument(0, 8), OF_LOAD))):
        uses(name, why, [At("m", ldr(19, 0, 8)), *before, cbz(1, "other"), *one_path, bl("stub.ext"), RET,
                         At("other", NOP), *destroy(19, row), RET])
    for name, why, one_path, row in (
            ("argument-used-on-one-path", "a use on one path says nothing of a word on another", box(19),
             not_proven()),
            ("argument-not-used-on-that-path", "without a use nothing is proven", [], not_proven()),
            ):
        uses(name, why, [mov(19, 1), cbz(0, "other"), *one_path, bl("stub.ext"), RET,
                         At("other", NOP), *destroy(19, row), RET])
    typed = proven("typeParameter", argument(1))
    uses("argument-used-before-the-site", "the use is on every path", [mov(19, 1), *box(19), *destroy(19, typed), RET])
    uses("v17-convention-row-has-no-indicated-keys",
         "the words make the row indicated and the use then makes it a convention row: only `convention` says role and source",
         [mov(19, 2), *box(19), *destroy(19, proven("typeParameter", argument(2))), RET])
    uses("use-on-every-path-behind", "every path from the site to the end uses it, before any other call",
         [mov(19, 1), *destroy(19, typed), *box(19), RET])
    uses("use-behind-another-call", "another call stands between the site and the use",
         [mov(19, 1), *destroy(19, not_proven()), bl("stub.ext"), *box(19), RET])
    uses("use-at-a-tail-b", "a B takes the term and is no BL: it is no use",
         [mov(19, 1), *destroy(19, not_proven()), mov(0, 19), b("stub.box")])
    uses("trap-is-an-end", "one path from the site ends in a trap with no use",
         [mov(19, 1), *destroy(19, not_proven()), cbz(0, "trap"), *box(19), RET, At("trap", BRK)])
    uses("both-paths-behind-use-it", "a use on each path from the site",
         [mov(19, 1), *destroy(19, typed), cbz(0, "second"), *box(19), RET, At("second", NOP), *box(19), RET])
    mask = [ldur(8, 1, -8), ldrb(10, 8, 80), add(11, 0, 10), bic(11, 11, 10)]
    uses("alignment-mask-is-no-proof", "a byte at 80 that rounds an address proves no metadata",
         [*mask, At("v", ldur(8, 1, -8)), At("s", ldr(9, 8, 8)), mov(0, 11),
          site(blr(9), "blr", not_proven()), RET])

    # -------------------------------------------------------------- once

    uses("load-in-a-walked-callee", "the callee's load runs twice and gives one term: it is never once",
         [mov(20, 0), bl("get"), bl("stub.box"), bl("stub.ext"), mov(0, 20), bl("get"), mov(19, 0),
          *destroy(19, not_proven([("get", "load", 8), *TABLE_LOADS])), RET])
    uses("load-in-the-function", "the same load once, kept in x19: one value",
         [At("m", ldr(19, 0, 8)), *box(19), bl("stub.ext"),
          *destroy(19, proven("typeParameter", argument(0, 8), OF_LOAD)), RET])
    uses("table-and-type-from-two-runs", "the table is of the first run of the callee's load, x1 of the second",
         [mov(20, 0), bl("get"), At("v", ldur(21, 0, -8)), bl("stub.ext"), mov(0, 20), bl("get"), mov(1, 0),
          At("s", ldr(9, 21, 8)), site(blr(9), "blr", not_proven([("get", "load", 8), *TABLE_LOADS])), RET])
    uses("load-in-a-loop", "the load is on a cycle",
         [mov(20, 0), At("m", ldr(19, 20, 8)), *box(19), *destroy(19, not_proven(OF_LOAD)), cbnz(0, "m"), RET])
    uses("load-before-a-loop", "the load runs once, the loop only uses what it gave",
         [At("m", ldr(19, 0, 8)), At("top", NOP), *box(19),
          *destroy(19, proven("typeParameter", argument(0, 8), OF_LOAD)), cbnz(0, "top"), RET])
    uses("two-loads-of-one-place", "a store between them: two values",
         [At("first", ldr(19, 0, 8)), str_(2, 0, 8), At("m", ldr(20, 0, 8)), *box(19),
          *destroy(20, not_proven(OF_LOAD)), RET])

    # -------------------------------------------------------------- loaded words

    for name, why, back, proves in (
            ("word-in-a-loop", "the word is on a cycle", cbnz(0, "m"), False),
            ("word-that-runs-once", "the word is on no cycle", NOP, True)):
        words = [At("m", ldr(19, 8)), *box(19)]
        words += [*destroy(19, None), back, RET]
        row = proven("typeParameter", word_row(words, "m")) if proves else not_proven()
        words[-3] = site(blr(9), "blr", row)
        uses(name, why, words)

    def switch(second, row, words_before):
        """The word, its use and the site, then a switch of two cases; `second` is the last word."""
        words = [*words_before, 0xF100041F, 0x9A800000 | XZR << 16 | 9 << 12, adr(9, "anchor"), adrp(8, "jt"),
                 lo(8, 8, "jt"), 0xB8A07800 | 8 << 5 | 10, add(9, 9, 10),
                 site(br(9), "br", {"state": "jumpTable", "jumpTable": "jt", "targets": ["anchor", "c1"]}),
                 At("anchor", RET), At("c1", second)]
        labels = {item.name: i for i, item in enumerate(words) if isinstance(item, At)}
        table = a.write("jt", b"".join(struct.pack("<i", 4 * (labels[t] - labels["anchor"]))
                                       for t in ("anchor", "c1")))
        return words, table

    for name, why, second, proves in (
            ("word-over-a-table-back-edge", "a case of the switch leads back to the word", b("m"), False),
            ("word-before-a-switch", "no case leads back", RET, True)):
        words = [NOP, At("m", ldr(19, 8)), *box(19), *destroy(19, None)]
        row = proven("typeParameter", word_row(words, "m")) if proves else not_proven()
        words[-1] = site(blr(9), "blr", row)
        words, table = switch(second, row, words)
        uses(name, why, words, edits=[table])

    uses("word-of-a-walked-callee", "a word of a callee that is walked through is never once",
         [bl("getw"), mov(19, 0), *box(19), *destroy(19, not_proven()), RET])
    for name, why, second in (
            ("older-word-in-a-slot", "the same word runs again, the slot loses it and the reload is a new word",
             [bl("getw")]),
            ("word-in-a-slot", "the word runs one time, the slot keeps it, and it is never once", [NOP])):
        words = [subi(SP, SP, 32), bl("getw"), str_(0, SP, 8), *second, At("m", ldr(19, SP, 8)), *box(19),
                 *destroy(19, None), RET]
        words[-2] = site(blr(9), "blr", proven("typeParameter", word_row(words, "m"))
                         if second != [NOP] else not_proven())
        uses(name, why, words)
    for name, why, load, ordered in (
            ("acquiring-load-gives-a-word", "LDAR is a load", ldar(19, 8), True),
            ("swap-gives-no-word", "a swap reads and writes memory", swp(1, 19, 8), False)):
        words = [At("m", load), *box(19), *destroy(19, None), RET]
        words[-2] = site(blr(9), "blr", proven("typeParameter", word_row(words, "m")) if ordered else UNTRACKED)
        uses(name, why, words, rule="3")

    # -------------------------------------------------------------- uses in a callee that is walked through

    uses("use-in-a-walked-callee", "it is a use at the BL that begins the walk",
         [mov(19, 1), bl("boxes"), *destroy(19, typed), RET])
    uses("walked-callee-behind", "no call stands before the use in the walk: it counts towards the ends",
         [mov(19, 1), *destroy(19, typed), bl("boxes"), RET])
    sized = proven("stackSize", argument(1))
    sized["convention"]["stackSize"] = True
    uses("walked-callee-behind-with-a-call-first", "another call stands before the block word in the walk",
         [mov(19, 1), *destroy(19, not_proven()), bl("latesize"), RET])
    uses("walked-callee-before-with-a-call-first", "towards the site the order in the walk says nothing",
         [mov(19, 1), bl("latesize"), *destroy(19, sized), RET])

    # -------------------------------------------------------------- what counts as metadata at the site

    def destroy_with(table, passed, row):
        """A destroy by the table in front of x`table` that takes x`passed` as the type."""
        return [At("v", ldur(8, table, -8)), At("s", ldr(9, 8, 8)), mov(1, passed), site(blr(9), "blr", row), RET]

    def refused(reason, loads):
        return {"state": "unknown", "reason": "untypedTable", "conventionReason": reason, "loads": loads}

    def two_loads(before, row, table, passed):
        """x19 is used as metadata on the other path, or before the paths part; two loads at 8 of it."""
        return [mov(19, 0), *before, cbz(1, "o"), *([] if before else box(19)), RET,
                At("o", NOP), At("m", ldr(20, 19, 8)), *box(20), bl("stub.ext"), At("n", ldr(21, 19, 8)),
                *destroy_with(table, passed, row)]

    of_second = [("n", "load", 8), *TABLE_LOADS]
    uses("load-out-of-a-term-used-on-another-path",
         "x19 is no metadata here: the two loads are two values and nothing proves the second",
         two_loads([], not_proven(of_second), 21, 21))
    uses("table-of-one-load-and-type-of-another", "x19 is no metadata here: the type is not the same value",
         two_loads([], refused("typeNotPassed", OF_LOAD), 20, 21))
    uses("load-out-of-a-term-used-on-every-path", "x19 is metadata at the site: the two loads are one value",
         two_loads(box(19), proven("typeParameter", argument(0, 8), OF_LOAD), 20, 21))

    def size_block(m):
        return [ldur(9, m, -8), ldr(9, 9, 64), addi(9, 9, 15), 0x927CED29, 0x910003EA, 0xCB09014A, 0x9100015F]

    def of_runtime(symbol, *loads):
        return {"root": "result", "symbol": symbol, "loads": list(loads)}

    def of_metadata(source, sized, **keys):
        """A row of the basis `metadata`, and whether the function sizes a block by it."""
        row = proven("metadata", source, [("v", "valueWitnessTable", -8), ("s", "slot", 8)])
        row.update(state="proven", basis="metadata", targets=[], closed=False, **keys)
        if sized:
            row["convention"]["stackSize"] = True
        return row

    def two_calls(stub, sized_by, destroyed, row):
        return [mov(19, 0), mov(20, 1), mov(1, 19), bl(stub), mov(21, 0), mov(1, 20), bl(stub), mov(22, 0),
                *size_block(sized_by), *destroy(destroyed, row), RET]

    dynamic = {"baseReason": "notStated", "openReason": "baseUnknown"}
    array = {"baseSymbol": "$sSaMa", "exact": True, "openReason": "outsideImage"}
    for name, stub, symbol, keys in (("dynamic-types", "stub.dyn", "swift_getDynamicType", dynamic),
                                     ("array-metadata", "stub.array", "$sSaMa", array)):
        uses(f"block-of-one-of-two-{name}", "two calls give two values: the block of one sizes nothing of the other",
             two_calls(stub, 21, 22, of_metadata(of_runtime(symbol), False, **keys)))
        uses(f"block-of-the-same-of-two-{name}", "the block is sized by the value that is destroyed",
             two_calls(stub, 22, 22, of_metadata(of_runtime(symbol), True, **keys)))

    for name, sized_by, sized, why in (
            ("two-walks-of-one-helper", 21, False, "two BLs walk to one call word: two places, two values"),
            ("one-walk-of-a-helper", 22, True, "the block is sized by the result of the walk that is destroyed")):
        uses(name, why, two_calls("maker", sized_by, 22,
                                  of_metadata(of_runtime("swift_getDynamicType"), sized, **dynamic)))

    loaded = of_runtime("swift_getDynamicType", 16)
    at_16 = [("n", "load", 16), *TABLE_LOADS]
    uses("field-of-one-of-two-dynamic-types", "the word at 16 of another call's result is another value",
         [mov(19, 0), mov(20, 1), mov(1, 19), bl("stub.dyn"), ldr(21, 0, 16), *box(21), mov(1, 20), bl("stub.dyn"),
          At("n", ldr(22, 0, 16)), *destroy(22, not_proven(at_16)), RET])
    uses("field-of-one-dynamic-type-twice", "two loads at 16 of one call's result are one value",
         [mov(1, 0), bl("stub.dyn"), mov(23, 0), ldr(21, 23, 16), *box(21), At("n", ldr(22, 23, 16)),
          *destroy(22, proven("typeParameter", loaded, at_16)), RET])
    uses("marked-register-shows-no-use", "the register's own term has a mark of a signature",
         [At("m", ldr(19, 0, 8)), 0xDAC13BE0 | 19, *box(19), *destroy(19, not_proven(OF_LOAD)), RET])

    # -------------------------------------------------------------- the mangled name helper

    def of_result(function):
        return {"root": "result", "function": hex(a.at[function]), "loads": []}

    stated = proven("metadata", of_result("named"), [("v", "valueWitnessTable", -8), ("s", "slot", 8)])
    stated.update(state="proven", basis="metadata", baseReason="notStated", targets=[], closed=False,
                  openReason="baseUnknown")
    uses("name-helper", "the result of the helper is metadata",
         [bl("named"), mov(19, 0), *destroy(19, stated), RET], rule="3 helper")
    words_alone = {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                   "role": "destroy", "metadataFrom": {"root": "result", "at": hex(a.at["probe"]),
                                                       "function": hex(a.at["signed"]), "loads": []}}
    uses("name-helper-with-pacibsp-in-arm64",
         "in an arm64 image PACIBSP makes it another function: nothing is known of its result but the form of the call",
         [bl("signed"), mov(19, 0),
          *destroy(19, words_alone), RET], rule="3 helper")

    # -------------------------------------------------------------- witness jumps

    opened = [adr(9, "jumper", 4)]

    def jump(row, first=(), last=()):
        return [*first, At("v", ldur(8, 19, -8)), At("s", ldr(3, 8, 8)), mov(1, 19), *last,
                site(br(3), "br", row)]

    plain = not_proven(tailCall=True)
    uses("witness-jump-without-proof", "the argument is proven by nothing: the function has another entry",
         jumper=jump(other_entry(), [mov(19, 1)]), opener=opened, rule="3 witness jumps")
    uses("closed-inside-needs-no-proof", "closed inside, the jump is a tail call by its load: no witness jump",
         jumper=jump(plain, [mov(19, 1)]), rule="3 witness jumps")
    used = [ENTER, mov(19, 0), bl("stub.box")]
    uses("witness-jump-with-proof", "the argument is used as metadata and the frame is loaded again",
         jumper=jump(proven("typeParameter", argument(0), tailCall=True), used, [LEAVE]), opener=opened,
         rule="3 witness jumps")
    uses("witness-jump-with-its-frame", "the frame is not released: no witness jump, and no tail call",
         jumper=jump(other_entry(), used), opener=opened, rule="3 witness jumps")
