"""Hand-made cases of version 6 of the slot calls: async returns, direct async calls, the two words of a
function value, `_Block_copy`, what callers pass and what functions return.

cases.py loads this file and passes its own names to `build`, which adds two images and their cases. Each case
is beside the nearest one that must give the other answer. The rows are worked out from the contract."""
import struct

FRAME_MARK = 0xB24403BD  # ORR X29, X29, #0x1000000000000000
BRK, ENTER, LEAVE = 0xD4200020, 0xA9BF7BFD, 0xA8C17BFD
MANY = 65


class Full(list):
    """A function that fills its room: the padding adds no RET, so no return stands where nothing leads."""

    full = True


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, mov, add, ldur, autda, subi, blr, br, str_, SP, movk48, adr, adrp, lo, bl, b, cbz = (G[n] for n in (
        "ldr", "mov", "add", "ldur", "autda", "subi", "blr", "br", "str_", "SP", "movk48", "adr", "adrp", "lo", "bl", "b", "cbz"))
    RET, NOP, XZR, other_entry, unknown = (G[n] for n in ("RET", "NOP", "XZR", "other_entry", "unknown"))
    encoded, uleb, B, trie, export = G["encoded"], G["uleb"], G["B"], G["trie"], G["export"]

    SYMBOLS = {"retain": "_swift_retain", "errRelease": "_swift_errorRelease", "block": "__Block_copy",
               "ext": "_other", "dyn": "_swift_getDynamicType", "create": "_swift_task_create",
               "chkstk": "___chkstk_darwin", "willThrow": "_swift_willThrow", "releaseX20": "_swift_release_x20",
               "accessor": "_$s4Main5ThingVMa",
               "tuple": "_swift_getTupleTypeMetadata2", "stackFail": "___stack_chk_fail"}

    def ldp(t, u, n, offset=0):
        return 0xA9400000 | offset // 8 << 15 | u << 10 | n << 5 | t

    def ldrsw(t, n):
        return 0xB9800000 | n << 5 | t

    def csel(d, n, m, condition=1):
        return 0x9A800000 | m << 16 | condition << 12 | n << 5 | d

    def braa(n, m):
        return 0xD71F0800 | n << 5 | m

    CMP = 0xF100001F  # cmp x0, #0
    RESTORE = ldr(20, SP, 0)  # the epilogue that gives x20 back

    # The words of each function but its last RET, which the padding writes.
    BODIES = {
        "leaf": [add(0, 0, 0)],
        "stores": [str_(20, 0)],
        "pick": [0xF10000BF, csel(0, 1, 3), csel(6, 2, 4)],  # cmp x5, #0 and a select of each word
        "both": [At("p", ldp(0, 6, 1))],  # both words at x1
        "creator": [adr(3, "record"), bl("stub.create")],
    }
    FILLERS = [f"f{i}" for i in range(MANY)]
    SIZES = {"take": 8, "c1": 12, "c2": 12, "maker": 24, "other": 24, "many": 2 * MANY + 4, "body": 2,
             "g1": 2, "g2": 2, **dict.fromkeys(FILLERS, 2),
             **{name: len(words) + 1 for name, words in BODIES.items()}}
    ORDER = ["probe", *SIZES]
    G["SIZES"].update(SIZES)

    def layout(at, signed):
        image = G["Image"](subtype=2, pointer_format=12) if signed else G["Image"]()
        section = image.section
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        const = section("__TEXT", "__const", 8)
        const.label("record").u32((at["body"] - at["record"]) & 0xFFFFFFFF if at else 0, 32)
        const.label("relative").u32(0, 0)
        # The unwind index of one first-level page and one handler entry, which names no function here.
        unwind = section("__TEXT", "__unwind_info", 4)
        unwind.label("unwind").u32(1, 28, 0, 28, 0, 28, 2)
        unwind.u32(0, 0, 52, 0x100000, 0, 60)
        unwind.label("handled").u32(0, 0)
        got = section("__DATA_CONST", "__got", 8)
        data = section("__DATA", "__data", 8)
        data.label("plain.word").u64(0)
        data.label("writable").bind("_swift_getDynamicType")
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, BODIES.get(name, TAKE if name == "take" else [RET]), at.get(name, 0), at))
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

    def function(call="swift", pair="arguments", closed=None, targets=(), basis=None, loads=(), **keys):
        row = {"state": "function", "call": call, "loads": list(loads), **keys}
        if call == "swift":
            row["context"] = "x20"
            if pair:
                row["pair"] = pair
        elif call == "block":
            row["context"] = "x0"
        if closed is not None:
            row.update(closed=closed, targets=list(targets))
            if basis:
                row["basis"] = basis
        return row

    def opened(reason, detail=None, **keys):
        found = function(closed=False, openReason=reason, **keys)
        if detail is not None:
            found["openDetail"] = detail
        return found

    def closed(*targets, basis="arguments", **keys):
        return function(closed=True, targets=targets, basis=basis, **keys)

    # The function that takes a pair of arguments and calls it: what its callers pass shows in its row.
    # It is not exported and, as the image is, nothing calls it.
    TAKE = [mov(20, 1), site(blr(0), "blr", opened("notInternal", 5)), RESTORE]

    class Functions(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, {**BODIES, "take": TAKE}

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

    IMAGE, SIGNED = "synthetic-functions", "synthetic-functions-arm64e"
    a, e = Functions(False), Functions(True)
    G["IMAGES"].update({IMAGE: a, SIGNED: e})

    def at(name, index=0, image=a):
        return hex(image.at[name] + 4 * index)

    def full(name, words, fill=BRK):
        """The words of a function that is not to end in RET: the rest of its room traps."""
        return Full(list(words) + [fill] * (SIZES.get(name, 72) - len(words)))

    def made(name, why, rule="5.4", rows=None, image=IMAGE, edits=(), **bodies):
        case(name, rule, why, bodies, edits, rows, image=image)

    # ------------------------------------------------------------------ async returns

    returned = {"state": "notSlot", "reason": "asyncReturn", "tailCall": True, "loads": []}
    of_x22 = [("l", "slot", 8)]
    plain_jump = unknown("untypedTable", of_x22, tailCall=True)

    def jump(row, *words, mark=True, form="br", word=br(1)):
        return [*([FRAME_MARK] if mark else []), *words, site(word, form, row)]

    load = At("l", ldr(1, 22, 8))
    made("async-return-of-a-leaf", "the word at 8 of x22", "3 async returns",
         probe=jump({**returned, "loads": of_x22}, load))
    made("async-return-after-a-call", "the context is loaded after the call and stays in x22", "3 async returns",
         probe=jump({**returned, "loads": [("c", "load", 0), *of_x22]}, At("c", ldr(22, 22)), bl("stub.ext"),
                    At("l", ldr(1, 22, 8))))
    made("async-return-with-a-copy-of-x22", "MOV Xb, X22 before a pre-indexed load", "3 async returns",
         probe=jump({**returned, "loads": of_x22}, mov(3, 22), At("l", 0xF8408C00 | 3 << 5 | 1)))
    made("async-return-that-gives-x22-later", "MOV X22, Xb after the load", "3 async returns",
         probe=jump({**returned, "loads": of_x22}, At("l", ldr(1, 4, 8)), mov(22, 4)))
    for name, why, pair_word, taken in (
            ("async-return-by-the-first-of-a-pair", "LDP Xt, Xo, [Xb, #8]", ldp(1, 9, 22, 8), True),
            ("async-return-by-the-second-of-a-pair", "LDP Xo, Xt, [Xb]", ldp(9, 1, 22), True),
            ("no-async-return-by-the-first-half-at-0", "LDP Xt, Xo, [Xb] takes the word at 0", ldp(1, 9, 22), False),
            ("no-async-return-by-the-second-half-at-16", "LDP Xo, Xt, [Xb, #8] takes the word at 16",
             ldp(9, 1, 22, 8), False),
            ("no-async-return-by-a-pair-over-its-base", "Xo is Xb", ldp(1, 22, 22, 8), False)):
        loads = [("l", "slot", 8 if pair_word in (ldp(1, 9, 22, 8), ldp(9, 1, 22), ldp(1, 22, 22, 8))
                  else 0 if pair_word == ldp(1, 9, 22) else 16)]
        made(name, why, "3 async returns", probe=jump(
            {**returned, "loads": loads} if taken else unknown("untypedTable", loads, tailCall=True),
            At("l", pair_word)))
    made("no-async-return-without-an-async-function", "no record, no list and no frame mark", "3 async returns",
         probe=jump(plain_jump, load, mark=False))
    made("no-async-return-with-x22-written-behind-the-load", "the context is another then", "3 async returns",
         probe=jump(plain_jump, load, mov(22, 0)))
    made("no-async-return-at-offset-16", "the resume address is at 8", "3 async returns",
         probe=jump(unknown("untypedTable", [("l", "slot", 16)], tailCall=True), At("l", ldr(1, 22, 16))))
    made("no-async-return-over-a-call", "a call stands between the load and the branch", "3 async returns",
         probe=jump(unknown("untypedTable", [("c", "load", 0), *of_x22], tailCall=True), At("c", ldr(22, 22)),
                    At("l", ldr(19, 22, 8)), bl("stub.ext"), word=br(19)))
    signed = {**returned, "loads": of_x22}
    made("async-return-in-arm64e", "braa with the constant of a resume address", "3 async returns", image=SIGNED,
         probe=jump(signed, load, movk48(16, 0xD707), form="braa", word=braa(1, 16)))
    made("no-async-return-with-another-constant", "another discriminator", "3 async returns", image=SIGNED,
         probe=jump(plain_jump, load, movk48(16, 0xD708), form="braa", word=braa(1, 16)))

    # ------------------------------------------------------------------ the check of the return address

    checked = [0xD50323FF, 0xCA1E07D0, 0xB6F00050, 0xD4388E20]  # AUTIBSP, EOR, TBZ, BRK #0xC471
    resume = [mov(16, 0), movk48(16, 0xD707)]
    through = {"discriminator": 0xD707, "loads": of_x22}
    over = {**returned, **through}
    kept_jump = unknown("untypedTable", of_x22, tailCall=True, discriminator=0xD707)

    def signed_jump(row, *words, check=checked, word=braa(1, 16)):
        return [FRAME_MARK, *words, *check, *resume, site(word, "braa", row)]

    made("check-before-an-async-return", "the four words are passed over", "3 the return address", image=SIGNED,
         probe=signed_jump(over, load))
    made("check-with-another-word", "BRK #1 is not the word of the check", "3 the return address", image=SIGNED,
         probe=signed_jump(over, load, check=[*checked[:3], BRK]))  # v23: the stretch goes back over the TBZ
    made("check-with-a-second-way-in", "another branch leads to the word behind the four", "3 the return address",
         image=SIGNED, probe=[FRAME_MARK, load, cbz(5, "behind"), *checked, At("behind", resume[0]), resume[1],
                              site(braa(1, 16), "braa", over)])  # v23: both ways have the load
    made("check-and-a-target-in-x16", "EOR writes X16: a search for its write ends at the check",
         "3 the return address", image=SIGNED,
         probe=[FRAME_MARK, ldr(16, 22, 8), *checked, site(braa(16, 17), "braa", other_entry())])
    made("check-in-an-arm64-image", "nothing is passed over", "3 the return address",
         probe=jump({**returned, "loads": of_x22}, load, *checked))  # v23: the stretch goes back over the TBZ
    loose = unknown("untracked", tailCall=True)
    made("check-before-a-pointer-jump", "the load is in the block behind the four words", "3 the return address",
         image=SIGNED, probe=[ldr(1, 9), *checked, site(br(1), "br", loose)])
    made("no-pointer-jump-over-four-words-in-arm64", "the block starts behind the BRK", "3 the return address",
         probe=[G["subi"](31, 31, 16), ldr(1, 9), *checked, site(br(1), "br", other_entry())])

    witnessed = {
        "state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 8, "targets": [],
        "closed": False, "openReason": "baseUnknown", "baseReason": "notStated", "tailCall": True,
        "discriminator": 0x04F8, "loads": [("v", "valueWitnessTable", -8), ("s", "slot", 8)],
        "convention": {"role": "destroy", "origin": "metadata", "register": 1, "kept": [],
                       "metadataFrom": {"root": "result", "symbol": "swift_getDynamicType", "loads": []}}}

    def witness_jump(row, check):
        return [ENTER, bl("stub.dyn"), mov(19, 0), subi(17, 19, 8), movk48(17, 0x2E3F), At("v", ldur(8, 19, -8)),
                autda(8, 17), At("s", 0xF8408C00 | 8 << 12 | 8 << 5 | 10), movk48(8, 0x04F8), mov(1, 19), LEAVE,
                *check, site(braa(10, 8), "braa", row)]

    opener = [adr(9, "probe", 4)]
    made("check-before-a-witness-jump", "the frame is loaded again before the four words", "3 the return address",
         image=SIGNED, probe=witness_jump(witnessed, checked), c1=opener)
    made("no-witness-jump-behind-another-word", "a branch stands between the load of the frame and the jump",
         "3 the return address", image=SIGNED, probe=witness_jump(other_entry(), [*checked[:3], BRK]), c1=opener)

    # ------------------------------------------------------------------ direct async calls

    def direct(record, row):
        return [adr(8, record), ldrsw(9, 8), add(9, 8, 9), site(br(9), "br", row)]

    made("direct-async-call", "code(address(r)) of a record that another call takes as one", "3 direct async calls",
         probe=direct("record", {"state": "notSlot", "reason": "constantTarget", "target": at("body"),
                                 "record": "async", "tailCall": True, "loads": []}))
    made("no-direct-async-call-without-a-record", "nothing proves a record there", "3 direct async calls",
         probe=direct("plain.word", other_entry()))

    # ------------------------------------------------------------------ the two words of a function value

    def pair(row, *words, before=(mov(20, 1),), target=0, after=(RESTORE,)):
        return [*before, *words, site(blr(target), "blr", row), *after, RET]

    no = unknown("noTable")
    arguments = opened("notInternal", 5)
    made("function-value-of-two-arguments", "x20 holds the argument behind the target", probe=pair(arguments))
    made("function-value-alive-at-the-return", "x20 is not given back: the return is a user",
         probe=pair(no, after=()))
    made("function-value-and-another-call", "cb(); o.poke(): the later call takes x20", probe=pair(
        no, after=(bl("stub.ext"), RESTORE)))
    kept = (mov(19, 0), mov(20, 1))
    made("another-call-before-the-function-value", "o.poke(); cb()", probe=pair(
        no, bl("stub.ext"), before=kept, target=19))
    made("function-value-beside-another-path", "a user on a path that does not pass the site", probe=[
        mov(20, 1), cbz(2, "other"), site(blr(0), "blr", no), RESTORE, RET, At("other", NOP), bl("stub.ext"),
        RESTORE, RET])
    two = [mov(19, 0), mov(21, 1), mov(20, 1), site(blr(19), "blr", arguments), mov(20, 21),
           site(blr(19), "blr", arguments), RESTORE, RET]
    made("two-calls-of-one-function-value", "both calls are pair calls", probe=two)
    made("two-calls-and-then-another", "cb(1); cb(2); o.poke(): the second write has the later call as its user",
         probe=[mov(19, 0), mov(21, 1), mov(20, 1), site(blr(19), "blr", arguments), mov(20, 21),
                site(blr(19), "blr", no),
        bl("stub.ext"), RESTORE, RET])
    made("transparent-runtime-calls", "a retain before and a release behind", probe=pair(
        arguments, bl("stub.retain"), before=kept, target=19, after=(bl("stub.errRelease"), RESTORE)))
    made("transparent-leaf-of-the-image", "it neither reads nor writes x20", probe=pair(
        arguments, bl("leaf"), before=kept, target=19))
    made("leaf-that-stores-x20", "it reads x20", probe=pair(no, bl("stores"), before=kept, target=19))
    made("x20-stored-behind-the-call", "a word reads it", probe=pair(no, after=(str_(20, 2), RESTORE)))
    made("x20-passed-in-x0", "userdata for a C callback, kept and passed again", probe=pair(
        no, after=(mov(0, 20), bl("stub.ext"), RESTORE)))
    made("method-beside-a-function-pointer", "x20 holds self, and nothing has written it", probe=[
        site(blr(0), "blr", no), RET])

    of_load = [("p", "slot", 0)]
    loaded = function(pair="loaded", loads=of_load)
    made("function-value-of-a-field", "one load of two registers at 0 and 8", probe=pair(
        loaded, At("p", ldp(8, 20, 0)), before=(), target=8))
    second = hex(G["IMAGES"][IMAGE].at["probe"] + 4)  # the load of x20
    made("two-single-loads", "two single loads of neighbouring words from one base are a pair", probe=pair(
        function(pair="loaded", loads=of_load, contextSource={
            "at": second, "offset": 8, "root": "argument", "register": 0, "loads": []}),
        At("p", ldr(8, 0)), ldr(20, 0, 8), before=(), target=8))
    made("function-value-of-two-words", "the base is nothing known", probe=pair(
        function(pair="loaded"), ldp(8, 20, 9), before=(), target=8))
    made("two-words-of-the-frame", "two values that were spilled apart", probe=[
        G["subi"](SP, SP, 32), ldp(8, 20, SP), site(blr(8), "blr", unknown("untracked")), RESTORE, RET])
    made("function-value-of-two-stack-arguments", "adjacent words that the caller left", probe=pair(
        function(pair="stackArguments"), ldr(8, SP, 0), ldr(20, SP, 8), before=(), target=8))
    selected = [CMP, csel(8, 1, 3), csel(20, 2, 4)]
    made("function-value-of-two-selects", "both arms are pairs of arguments", probe=pair(
        arguments, *selected, before=(), target=8))
    made("selects-of-two-flag-words", "the second compare makes another choice", probe=pair(
        unknown("untracked"), CMP, csel(8, 1, 3), CMP, csel(20, 2, 4), before=(), target=8))

    # ------------------------------------------------------------------ blocks

    of_block = [("l", "slot", 16)]
    made("block-copied-and-called", "the invoke pointer of the block that x0 still holds", probe=[
        bl("stub.block"), At("l", ldr(8, 0, 16)), site(blr(8), "blr", function("block", loads=of_block)), RET])
    made("block-no-longer-in-x0", "another value is passed", probe=[
        bl("stub.block"), ldr(8, 0, 16), mov(0, 1), site(blr(8), "blr", unknown("untracked")), RET])
    made("c-object-with-a-function-at-16", "obj->fn(obj) is no block", probe=[
        At("l", ldr(8, 0, 16)), site(blr(8), "blr", unknown("untypedTable", of_block)), RET])

    # ------------------------------------------------------------------ what the callers pass

    def takes(row):
        return {("take", 1): row}

    def passes(*words, target="g1"):
        return [*words, adr(0, target), b("take")]

    made("one-function-passed", "a caller passes one function", rows=takes(closed("g1")), c1=passes())
    made("two-functions-passed", "two callers", rows=takes(closed("g1", "g2")), c1=passes(),
         c2=passes(target="g2"))
    made("function-handed-on", "through a second internal function", rows=takes(closed("g1")),
         c1=[adr(0, "g1"), b("c2")], c2=[b("take")])
    made("either-of-two-functions", "a select of two addresses", rows=takes(closed("g1", "g2")),
         c1=[adr(8, "g1"), adr(9, "g2"), CMP, csel(0, 8, 9), b("take")])
    made("functions-that-hand-on-to-themselves", "with a caller from outside", rows=takes(closed("g1")),
         c1=[adr(0, "g1"), b("c2")], c2=[cbz(5, "out"), b("c2"), At("out", b("take"))])
    made("functions-that-only-hand-on", "only itself calls the caller: nothing leads in, so neither is internal",
         rows=takes(opened("notInternal", 6)), c2=[cbz(5, "out"), b("c2"), At("out", b("take"))])
    made("taker-that-is-exported", "condition 2", rows=takes(opened("notInternal", 2)), c1=passes(),
         edits=a.trie(trie([("_take", export(a.offset("take")))])))
    made("taker-whose-address-is-made", "condition 1", rows=takes(opened("notInternal", 1)), c1=passes(),
         c2=[adr(5, "take")])
    made("taker-named-by-a-relative-word", "condition 3", rows=takes(opened("notInternal", 3)), c1=passes(),
         edits=[a.rel("relative", "take")])
    made("v11-taker-named-from-a-stated-address", "a table read relative to where it starts, as a C++ vtable",
         rows=takes(opened("notInternal", 3)), c1=passes(), c2=[adr(5, "relative")],
         edits=[a.u32(("relative", 4), a.va("take") - a.va("relative"))])
    made("v11-word-behind-no-stated-address", "the same word where nothing states the table", rows=takes(closed("g1")),
         c1=passes(), edits=[a.u32(("relative", 4), a.va("take") - a.va("relative"))])
    made("function-value-caller-with-another-entry", "condition 5", rows={**takes(opened("notInternal", 5)),
                                                         "c2": other_entry()},
         c1=passes(), c2=[b("take"), site(br(3), "br", other_entry())])
    for name, why, words, index in (
            ("caller-that-passes-nil", "one caller passes zero", [mov(0, XZR), b("take")], 1),
            ("caller-that-passes-a-field", "one caller passes a loaded word", [ldr(0, 1, 8), b("take")], 1),
            ("caller-that-passes-an-import", "one caller passes a bound word",
             [adrp(8, "slot.ext"), lo(8, 0, "slot.ext"), b("take")], 2),
            ("callers-of-two-kinds", "metadata and a function", [bl("stub.dyn"), b("take")], 1)):
        made(name, why, rows=takes(opened("callerUnknown", at("c2", index))), c1=passes(), c2=words)

    def many(count):
        words = []
        for i in range(count):
            words += [adr(0, f"f{i}"), bl("take")]
        return words

    made("sixty-four-functions", "the limit holds them", rows=takes(closed(*FILLERS[:64])), many=many(64))
    made("sixty-five-functions", "over the limit nothing is known", rows=takes(opened("callerUnknown")),
         many=many(65))

    # ------------------------------------------------------------------ version 11: every caller states the pointer

    def taken(row):
        """A taker with no second argument in x20, so that no convention of §3.4 applies."""
        return {"rows": {}, "take": [site(blr(0), "blr", row), RET]}

    def stated(*targets, symbols=("other",)):
        return taken({"state": "function", "call": "unstated", "complete": True, "targets": list(targets),
                      "symbols": list(symbols), "basis": "arguments", "loads": []})

    def word(register, name="ext"):
        return [adrp(8, f"slot.{name}"), G["ldr_lo"](register, 8, f"slot.{name}")]

    importing = [*word(0), b("take")]
    made("v11-callers-that-pass-an-import-and-a-function", "both are stated", c1=passes(), c2=importing,
         **stated("g1"))
    made("v11-import-handed-on", "through a second internal function", c1=[*word(0), b("c2")], c2=[b("take")],
         **stated())
    made("v11-import-and-either-of-two-functions", "a select of two addresses is stated", c1=importing,
         c2=[adr(8, "g1"), adr(9, "g2"), CMP, csel(0, 8, 9), b("take")], **stated("g1", "g2"))
    made("v11-import-that-the-caller-signs", "PACIZA drops the mark: the word states the import",
         c1=[*word(16), 0xDAC123F0, mov(0, 16), b("take")], **stated())
    open_row = taken(unknown("noTable"))
    made("v11-one-caller-passes-a-field", "a loaded word is not stated", c1=importing, c2=[ldr(0, 1, 8), b("take")],
         **open_row)
    made("v11-import-that-a-writable-slot-binds", "the word that was read can have been written",
         c1=[*word(0, "dyn"), b("take")], **open_row)
    made("v11-stated-over-the-limit", "64 functions and one symbol", c1=importing, many=many(64), **open_row)

    # ------------------------------------------------------------------ landing pads

    handled = a.u32("handled", a.offset("c2"))
    for name, why, pad in (
            ("caller-with-a-landing-pad-to-the-call", "the pad passes another value to the taker",
             [mov(0, 5), b("take")]),
            ("caller-with-a-landing-pad-elsewhere", "no way from the pad to the call: the flow cannot know that",
             [RET])):
        made(name, why, rows=takes(opened("notInternal", 5)), c2=[adr(0, "g1"), b("take"), *pad], edits=[handled])

    # ------------------------------------------------------------------ a value of an earlier run

    both_selects = [mov(19, 0), bl("pick")]
    made("selects-of-a-walked-callee", "one run of the flag word gives both words", probe=[
        bl("pick"), mov(20, 6), site(blr(0), "blr", arguments), RESTORE, RET])
    made("flag-word-run-again", "the callee compares again: the target of the first run is nothing", probe=[
        *both_selects, mov(19, 0), bl("pick"), mov(20, 6), site(blr(19), "blr", unknown("untracked")), RESTORE,
        RET])
    of_both = [("both", "slot", 0)]
    made("two-words-of-a-walked-callee", "one run of the load gives both words", probe=[
        bl("both"), mov(20, 6), site(blr(0), "blr", function(pair="loaded", loads=of_both)), RESTORE, RET])
    made("word-of-an-earlier-run", "the load runs again: the context of the first run is nothing", probe=[
        mov(19, 1), bl("both"), mov(20, 6), mov(1, 19), bl("both"),
        site(blr(0), "blr", unknown("untypedTable", of_both)), RESTORE, RET])
    made("loop-with-a-call-behind-the-function-value", "a later round meets the other call", probe=[
        mov(19, 0), mov(20, 1), At("top", site(blr(19), "blr", no)), bl("stub.ext"), cbz(5, "top"), RESTORE, RET])
    made("loop-of-two-calls-of-one-function-value", "every round passes the same pair", probe=[
        mov(19, 0), mov(20, 1), At("top", site(blr(19), "blr", arguments)), cbz(5, "top"), RESTORE, RET])

    # ------------------------------------------------------------------ what functions return

    call = [bl("maker"), mov(20, 1)]

    def makes(row, *words, before=()):
        return [*before, *words, *call, site(blr(0), "blr", row), RESTORE, RET]

    def got(*targets):
        return closed(*targets, basis="returned", pair="returned")

    def unmade(index=0):
        return opened("resultUnknown", at("probe", index), pair="returned")

    two_returns = full("maker", [cbz(0, "second"), adr(0, "g1"), RET, At("second", adr(0, "g2")), RET])
    one = full("maker", [adr(0, "g1"), RET])
    made("function-returned", "one return", probe=makes(got("g1")), maker=one)
    made("two-returns", "the union of both", probe=makes(got("g1", "g2")), maker=two_returns)
    made("select-returned", "a select of two addresses", probe=makes(got("g1", "g2")),
         maker=full("maker", [adr(8, "g1"), adr(9, "g2"), CMP, csel(0, 8, 9), RET]))
    made("tail-call-of-another-maker", "what the other returns", probe=makes(got("g2")),
         maker=full("maker", [b("other")]), other=full("other", [adr(0, "g2"), RET]))
    made("returned-function-passed-on", "a result as an argument", rows=takes(closed("g1")),
         c1=[bl("maker"), b("take")], maker=one)
    made("maker-that-returns-its-argument", "what its callers pass", probe=makes(got("g1"), before=(adr(0, "g1"),)),
         maker=full("maker", [RET]))
    made("merge-before-one-return", "two addresses meet: nothing known", probe=makes(unmade()),
         maker=full("maker", [cbz(0, "second"), adr(0, "g1"), b("done"), At("second", adr(0, "g2")),
                              At("done", RET)]))
    made("maker-with-a-br", "a BR form", probe=makes(unmade()),
         maker=full("maker", [adr(0, "g1"), cbz(1, "out"), NOP,
                              site(br(3), "br", {"state": "unknown", "reason": "noTable", "tailCall": True}), At("out", RET)]))
    made("maker-that-tail-calls-an-import", "one exit leaves for a stub", probe=makes(unmade()),
         maker=full("maker", [adr(0, "g1"), cbz(1, "out"), b("stub.ext"), At("out", RET)]))
    made("maker-that-returns-nil-on-one-path", "zero is no function", probe=makes(unmade()),
         maker=full("maker", [cbz(0, "nil"), adr(0, "g1"), RET, At("nil", mov(0, XZR)), RET]))
    made("maker-that-runs-past-its-last-word", "a call is its last word", probe=makes(unmade()),
         maker=Full([adr(0, "g1"), cbz(1, "on"), RET, At("on", NOP), *[NOP] * 19, bl("stub.ext")]))
    made("maker-with-a-landing-pad", "it can be entered at any word", probe=makes(unmade()), maker=one,
         edits=[a.u32("handled", a.offset("maker"))])
    made("maker-that-only-calls-itself", "no exit gives anything", probe=makes(unmade()),
         maker=full("maker", [b("maker")]))

    # ------------------------------------------------------------------ transparent calls

    def between(row, *words, first=()):
        """A call of the word at x0 with x1 in x20, and `words` between the write and the call."""
        return [mov(19, 0), *first, mov(20, 1), *words, site(blr(19), "blr", row), RESTORE, RET]

    kept = opened("notInternal", 5)
    lost = unknown("noTable")
    through_slot = [adrp(16, "slot.chkstk"), At("t", G["ldr_lo"](16, 16, "slot.chkstk"))]
    for name, why, words, row in (
            ("blr-of-a-listed-import-between", "a BLR whose term is the import of ___chkstk_darwin",
             [*through_slot, site(blr(16), "blr", {"state": "notSlot", "reason": "importPointer",
                                                    "symbol": "__chkstk_darwin"})], kept),
            ("listed-stub-between", "___chkstk_darwin by its stub", [bl("stub.chkstk")], kept),
            ("type-metadata-accessor-between", "a stub of $s…Ma", [bl("stub.accessor")], kept),
            ("swift-willthrow-between", "swift_willThrow takes x20", [bl("stub.willThrow")], lost),
            ("release-named-after-x20-between", "not in the list", [bl("stub.releaseX20")], lost),
            ("unlisted-import-between", "an import that is not in the list", [bl("stub.ext")], lost),
            ("another-runtime-function-between", "gives metadata, but is no accessor and is not listed",
             [bl("stub.dyn")], lost)):
        made(name, why, probe=between(row, *words))

    def witness(metadata, row):
        """A call of the word at 8 of the value witness table of the metadata in x22."""
        first = [mov(21, 1), *metadata]
        return [mov(19, 0), *first, mov(20, 21), At("v", ldur(8, 22, -8)), At("s", ldr(9, 8, 8)), mov(1, 22),
                site(blr(9), "blr", row[0]), site(blr(19), "blr", row[1]), RESTORE, RET]

    of_table = [("v", "valueWitnessTable", -8), ("s", "slot", 8)]
    proven_witness = {
        "state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 8, "targets": [], "closed": False,
        "openReason": "baseUnknown", "baseReason": "notStated", "loads": of_table,
        "convention": {"role": "destroy", "origin": "metadata", "register": 1, "kept": [],
                       "metadataFrom": {"root": "result", "symbol": "swift_getDynamicType", "loads": []}}}
    indicated_witness = {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                         "conventionReason": "typeNotProven", "loads": [("v", "load", -8), ("s", "slot", 8)]}
    made("value-witness-call-between", "a BLR whose row has a convention",
         probe=witness([bl("stub.dyn"), mov(22, 0)], (proven_witness, kept)))
    made("indicated-witness-call-between", "its row has no convention", probe=witness(
        [mov(22, 2)], (indicated_witness, lost)))

    # ------------------------------------------------------------------ functions that take no context

    def around(row):
        return [mov(19, 0), mov(20, 1), bl("maker"), site(blr(19), "blr", row), RESTORE, RET]

    SAVE, BACK = str_(20, SP), ldr(20, SP, 0)
    for name, why, callee, other, row in (
            ("callee-that-saves-x20", "stored: a read, though it is loaded back", [SAVE, mov(20, 5), BACK, RET], None, lost),
            ("callee-that-reads-its-save", "the slot is loaded into x0 too", [SAVE, mov(20, 5), ldr(0, SP, 0), BACK, RET],
             None, lost),
            ("callee-that-stores-x20-only", "stored: a read", [SAVE, RET], None, lost),
            ("callee-that-reads-on-one-way", "one way of two", [cbz(0, "read"), RET, At("read", mov(0, 20)), RET],
             None, lost),
            ("callee-that-reads-what-it-wrote", "the way goes on behind the write of x20",
             [mov(20, 5), mov(0, 20), RET], None, lost),
            ("callees-that-call-each-other", "solved together", [cbz(0, "out"), bl("other"), At("out", RET)],
             [cbz(0, "back"), bl("maker"), At("back", RET)], kept),
            ("callees-of-a-circle-that-reads", "the other one reads x20", [cbz(0, "out"), bl("other"), At("out", RET)],
             [cbz(0, "back"), bl("maker"), At("back", mov(0, 20)), RET], lost),
            ("callee-that-jumps-to-a-reader", "a tail branch", [b("other")], [mov(0, 20), RET], lost),
            ("callee-that-jumps-to-no-reader", "a tail branch", [b("other")], [RET], kept),
            ("callee-that-ends-in-a-stack-check", "a BL as the last word is judged as the call that it is",
             Full([cbz(0, "last"), RET, *[NOP] * 21, At("last", bl("stub.stackFail"))]), None, kept),
            ("callee-that-ends-in-a-throw", "swift_willThrow takes x20",
             Full([cbz(0, "last"), RET, *[NOP] * 21, At("last", bl("stub.willThrow"))]), None, lost),
            ("callee-that-ends-in-an-unknown-stub", "an import that is not in the list",
             Full([cbz(0, "last"), RET, *[NOP] * 21, At("last", bl("stub.ext"))]), None, lost)):
        bodies = {"probe": around(row), "maker": callee}
        if other is not None:
            bodies["other"] = other
        made(name, why, **bodies)

    def value_of(target):
        return [bl("maker"), site(blr(0), "blr", function(
            "unstated", None, closed=True, targets=[target[0]], basis="returned",
            **target[1])), RESTORE, RET]

    made("unstated-target-without-context", "no target reads x20: context none", probe=value_of(("g1", {"context": "none"})),
         maker=full("maker", [adr(0, "g1"), RET]))
    # Version 7: a target that reads x20 makes this a context row, with the caller's own context.
    made("unstated-target-with-context", "the target reads x20", probe=[
        bl("maker"), site(blr(0), "blr", {"state": "function", "call": "swift", "context": "x20",
                                          "contextBy": "targets", "contextFrom": "ownContext", "closed": True,
                                          "targets": ["c2"],
                                          "basis": "returned", "loads": []}), RESTORE, RET],
         maker=full("maker", [adr(0, "c2"), RET]), c2=[mov(0, 20)])

    # ------------------------------------------------------------------ loads out of a result

    field_loads = [("v", "load", -8), ("s", "slot", 8)]
    of_field = {
        "state": "convention", "table": "valueWitness", "offset": 8, "loads": field_loads,
        "convention": {"role": "destroy", "origin": "typeParameter", "register": 1, "kept": [],
                       "metadataFrom": {"root": "word", "address": at("probe", 1), "index": 0, "loads": []}}}
    made("field-of-a-returned-object-as-metadata", "a load out of a result is a word, which a use proves",
         "3 loads out of a result", maker=full("maker", [adr(0, "g1"), RET]),
         probe=[bl("maker"), ldr(19, 0, 16), mov(1, 19), mov(2, 19), bl("stub.tuple"), At("v", ldur(8, 19, -8)),
                At("s", ldr(9, 8, 8)), mov(1, 19), site(blr(9), "blr", of_field), RET])
