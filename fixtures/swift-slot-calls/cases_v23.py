"""Hand-made cases of version 23 of the slot calls: an async return behind a place where paths meet (*stretches*),
the words of the data that lead behind a start, and the convention of a joined row that is read by its ways.
Contract §3 and §5.5.

cases.py loads this file and passes its own names to `build`. The cases of the stretches and of the joined rows write
over `probe` of the calls images. Each function of a case of the stretches has a `BR` whose row is the matter and a
`BLR` in a block of its own, and a pointer slot leads to a `BRK` of it: it is not closed inside, so both rows are
`otherEntry` unless the `BR` is an async return.

The cases of the words have an image of their own, `synthetic-words`. The function `wp` stands last in the code, and
the section `__swift5_typeref` begins behind it with 64 zeros that a case writes over. `wp` starts where the low two
bytes of the distance of its second word from `imageBase` are characters, so that word counted from `imageBase` is
`30 30 00 00`. Counted from its own address in the typeref section it is four bytes that a name can hold."""
import struct

FRAME_MARK = 0xB24403BD  # ORR X29, X29, #0x1000000000000000
CMP = 0xF100005F  # CMP X2, #0
BRK = 0xD4200000
SAVE, RELEASE = 0xA9BF7BFD, 0xA8C17BFD  # STP x29, x30, [sp, #-16]!, LDP x29, x30, [sp], #16
WORDS = "synthetic-words"
# The distance of the second word of `wp` from `imageBase`.
FROM_BASE = 0x3030
SECOND, SIZE = 4, 40  # the offset of that word in `wp`, and the words of `wp`


def build(G):
    B, SIZES, uleb = G["B"], G["SIZES"], G["uleb"]
    At, site, adrp, bl, blr, br, braa, b, cbz, cbnz, mov, add, addi, subi, str_, ldr, ldur, ldp, lo, movk48 = (
        G[n] for n in ("At", "site", "adrp", "bl", "blr", "br", "braa", "b", "cbz", "cbnz", "mov", "add", "addi",
                       "subi", "str_", "ldr", "ldur", "ldp", "lo", "movk48"))
    conditional, unknown, other_entry = G["conditional"], G["unknown"], G["other_entry"]
    RET, NOP, SP, PLAIN, SIGNED = G["RET"], G["NOP"], G["SP"], G["PLAIN"], G["SIGNED"]
    images = G["IMAGES"]
    ORDER = ["acc.Box", *[f"fn.x{i}" for i in range(8)], "wp"]
    SIZES["wp"] = SIZE

    # ------------------------------------------------------------------ the image of the words

    def layout(at, pad):
        image = G["Image"]()
        section = image.section
        const, strings = section("__TEXT", "__const", 8), section("__TEXT", "__swift5_reflstr", 1)
        text, names = section("__TEXT", "__text", 4), section("__TEXT", "__swift5_typeref", 4)
        types = section("__TEXT", "__swift5_types", 4)
        meta, data = section("__DATA_CONST", "__const", 8), section("__DATA", "__data", 8)
        for name in ORDER:
            text.label(name)
            text.raw(G["encoded"](name, [RET], at.get(name, 0), at))
        names.label("names").raw(bytes(64))
        strings.label("name.demo").text("Demo")
        strings.label("name.Box").text("Box")
        const.label("module").u32(0).rel(None).rel("name.demo")
        const.align(4).label("Box").u32(0x51 | 0x80).rel("module").rel("name.Box")
        const.label("Box.accessor").rel("acc.Box").rel(None).u32(0, 0)
        const.rel("rodata").rel("pattern.Box").u16(1, 0, 1, 0).u8(0x80).align(4)
        types.label("rec.Box").rel("Box")
        const.align(4).label("pattern.Box").u32(0, 0, 0).rel("vwt.box")
        const.raw(bytes(pad))
        data.label("rodata").u64(0, 0)
        data.label("word").u64(0)
        meta.label("vwt.box")
        for index in range(8):
            meta.rebase(f"fn.x{index}")
        meta.u64(8, 8).u32(7, 0)
        return image

    class Words(G["Assembled"]):
        order, bodies, outside = ORDER, {}, 0

        def __init__(self):
            pad = 0
            for _ in range(2):
                first = layout({}, pad).build()
                pad += FROM_BASE - SECOND - (first.addresses["wp"] - B.BASE)
            first = layout({}, pad).build()
            built = layout(first.addresses, pad).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            assert self.at["wp"] + SECOND - B.BASE == FROM_BASE
            assert self.at["names"] == self.at["wp"] + 4 * SIZE
            struct.pack_into("<I", data, self.section_header("__TEXT", "__text") + 64, G["PURE"])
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

    images[WORDS] = words_image = Words()

    # ------------------------------------------------------------------ §3, stretches

    RETURNED = {"state": "notSlot", "reason": "asyncReturn", "tailCall": True, "loads": [("l", "slot", 8)]}
    APART = {**RETURNED, "loads": []}  # the ways have loads of their own
    NOT_READ = {"state": "unknown", "reason": "noTable", "refusal": {"by": "notInternal", "condition": 5}}
    RULE = "3 async returns"

    def sites(words):
        return [i for i, (_, _, found) in enumerate(G["walk"](words)) if found]

    def leads(image, index):
        return [images[image].rebase("spare", ("probe", 4 * index))]

    def label_of(words, name):
        return next(i for i, (label, _, _) in enumerate(G["walk"](words)) if label == name)

    def returning(name, why, middle, row, image=PLAIN, form="br", word=br(1), stated=None, unread=()):
        """`row`: that of the `BR` when it is an async return, else None. `stated`: the label to whose word the slot
        leads instead of to the `BRK`."""
        jump = site(word, form, row or other_entry())
        words = [FRAME_MARK, cbz(7, "call"), *middle, jump,
                 At("call", site(blr(0), "blr", NOT_READ if row else other_entry())), RET, At("fail", BRK)]
        G["case"](name, RULE, why, {"probe": words}, leads(image, label_of(words, stated or "fail")), image=image)

    load = At("l", ldr(1, 22, 8))

    def bne(target="fail"):
        return lambda pc, at: conditional(0x54000000, 1, at[target], pc)

    def join(word):
        return At("j", word)

    def two(first, second, shared=()):
        """The words of the two ways into the block that `shared` and the `BR` make: the first by a `B`, the second
        by falling through. The `BR` is labelled `j` when `shared` is empty."""
        head = second[0] if isinstance(second[0], At) else At("two", second[0])
        return [cbz(1, head.name), *first, b("j"), head, *second[1:], *shared]

    def meeting(name, why, first, second, row, shared=(), **kwargs):
        shared = [At("j", shared[0]), *shared[1:]] if shared else []
        words = two(first, second, shared)
        word = kwargs.pop("word", br(1))
        if not shared:
            form = kwargs.get("form", "br")
            full = [FRAME_MARK, cbz(7, "call"), *words, At("j", site(word, form, row or other_entry())),
                    At("call", site(blr(0), "blr", NOT_READ if row else other_entry())), RET, At("fail", BRK)]
            stated = kwargs.pop("stated", None)
            image = kwargs.get("image", PLAIN)
            G["case"](name, RULE, why, {"probe": full}, leads(image, label_of(full, stated or "fail")), image=image)
            return
        returning(name, why, words, row, word=word, **kwargs)

    own = lambda register: ldr(register, 22, 8)

    # Runs: either way loads the word at 8 of the context and comes to the one BR.
    meeting("v23-two-ways-each-with-its-load", "each stretch has its own load", [own(1)], [own(1)], APART)
    meeting("v23-two-ways-with-other-registers", "one way loads x9 and moves it, the other copies x22 and loads by it",
            [own(9), mov(1, 9)], [mov(3, 22), ldr(1, 3, 8)], APART)
    meeting("v23-one-way-without-a-load", "the stretch by the other way goes back to the start of the function",
            [own(1)], [mov(2, 2)], None)
    returning("v23-a-stretch-to-the-start-of-the-function", "a way from the first block passes the load by",
              [cbz(1, "j"), load, At("j", CMP)], None)
    returning("v23-a-load-in-the-first-block", "a stretch meets the rules in the first block and goes no further",
              [load, cbz(1, "j"), At("j", CMP)], RETURNED)
    returning("v23-a-block-that-no-edge-comes-to", "behind a RET: the load cannot be in front",
              [RET, CMP], None)

    # The frame.
    meeting("v23-the-frame-released-in-the-shared-words", "both stretches have the LDP",
            [SAVE, own(1)], [SAVE, own(1)], APART, shared=[RELEASE])
    meeting("v23-a-way-releases-and-branches", "a B stands between the LDP and the BR on one way",
            [SAVE, own(1), RELEASE], [SAVE, own(1), RELEASE], None)
    meeting("v23-one-way-without-the-release", "the way that falls through releases, the other does not",
            [SAVE, own(1)], [SAVE, own(1), RELEASE], None)

    # Runs: the loop stands in front of the load, or between the load and the jump.
    returning("v23-a-loop-in-front-of-the-load", "the stretch meets the rules and does not follow the loop",
              [At("top", cbnz(2, "top")), load, cbnz(3, "fail")], RETURNED)
    returning("v23-a-block-that-comes-round-twice", "the block between has an edge from itself",
              [load, At("top", cbnz(2, "top"))], None)

    # The blocks of a stretch: that of the branch, that of the load, and one for each further test.
    returning("v23-a-stretch-of-twelve-blocks", "the block of the BR and eleven in front",
              [load, *[cbnz(3, "fail") for _ in range(11)]], RETURNED)
    returning("v23-a-stretch-of-thirteen-blocks", "one block more than is read",
              [load, *[cbnz(3, "fail") for _ in range(12)]], None)

    def many(name, why, count, row):
        """`count` stretches: `count` - 1 blocks that load and branch to `j`, and one that loads and falls through."""
        returning(name, why, [*[w for _ in range(count - 1) for w in (own(1), cbz(2, "j"))], own(1), At("j", NOP)], row)

    many("v23-sixteen-stretches", "sixteen ways into the block of the BR", 16, APART)
    many("v23-seventeen-stretches", "one way more than is read", 17, None)

    meeting("v23-a-stated-first-word-of-the-shared-block", "a stretch cannot go back from a stated address",
            [own(1)], [own(1)], None, stated="j")
    meeting("v23-a-stated-first-word-of-a-way-with-its-load", "the stretch does not go back from there",
            [own(1)], [own(1)], APART, stated="two")

    # Condition 3 with words in front.
    returning("v23-the-move-from-x22-in-the-block-in-front", "b: the search for the write of x3 goes on",
              [At("m", mov(3, 22)), cbnz(2, "fail"), At("l", ldr(1, 3, 8))], RETURNED)
    returning("v23-x22-written-behind-the-move-in-front", "x22 is another between the move and the jump",
              [mov(3, 22), mov(22, 0), cbnz(2, "fail"), ldr(1, 3, 8)], None)
    meeting("v23-a-call-on-one-way", "the second stretch has a call behind its load",
            [own(1)], [own(1), bl("stub.retain")], None)

    # Condition 4, by the modifier of each stretch.
    signed = {"image": SIGNED, "form": "braa", "word": braa(1, 16)}
    meeting("v23-a-modifier-on-each-way", "each stretch has its MOVK of the resume address",
            [own(1), movk48(16, 0xD707)], [own(1), movk48(16, 0xD707)], APART, **signed)
    meeting("v23-another-modifier-on-one-way", "one stretch has another constant",
            [own(1), movk48(16, 0xD707)], [own(1), movk48(16, 0x1234)], None, **signed)

    # ------------------------------------------------------------------ §3, words that lead behind a start

    at = words_image.at
    wp, names = at["wp"], at["names"]
    # Runs: wp jumps to its first argument. That is a whole target, so the function gets no other entry when no
    # word of the data can be an address inside it.
    JUMP = {**NOT_READ, "tailCall": True}

    def jumping(name, why, row, edits):
        G["case"](name, "3 words behind a start", why, {"wp": [site(br(0), "br", row)]}, edits, image=WORDS)

    def own_word(place, target):
        return words_image.u32(place, target - place)

    def base_word(place, offset=SECOND):
        return words_image.u32(place, wp + offset - B.BASE)

    def spelled(*parts):
        """The typeref section holds `parts` from its start on."""
        return words_image.write("names", b"".join(parts))

    def inside(offset, word=None):
        """The 4 bytes of the sum of `wp` + 4 and its own place at `names` + `offset`."""
        return struct.pack("<i", wp + SECOND - (names + offset)) if word is None else word

    FAR = struct.pack("<I", FROM_BASE)  # 30 30 00 00

    data = at["word"]
    jumping("v23-a-word-to-an-instruction", "the sum is the second word of wp: another entry", other_entry(),
            [own_word(data, wp + 4)])
    jumping("v23-a-word-between-instructions", "the sum is no multiple of 4", JUMP, [own_word(data, wp + 6)])
    # The word leads to wp itself, so condition 3 of §5.2 fails at it: the jump is as it was.
    jumping("v23-a-word-to-the-start", "the sum is the start of wp",
            {**JUMP, "refusal": {"by": "notInternal", "condition": 3, "at": "word"}}, [own_word(data, wp)])
    jumping("v23-a-word-from-the-image-base", "counted from imageBase it is the second word", other_entry(),
            [base_word(data)])
    jumping("v23-a-word-from-the-image-base-between", "counted from imageBase it is no multiple of 4", JUMP,
            [base_word(data, 6)])

    jumping("v23-a-typeref-word-that-runs-into-padding", "`00`, the zero of that name, and one of the padding",
            other_entry(),
            [words_image.u32("names", 0), base_word(names + 4)])
    jumping("v23-a-typeref-word-at-no-multiple-of-4", "no word of a typeref section", JUMP,
            [base_word(names + 5)])
    # Runs: the name is `abcd`, the 4 bytes and its zero.
    jumping("v23-a-typeref-word-inside-a-name", "all four bytes are characters of one name", JUMP,
            [spelled(b"abcd", inside(4), b"\0")])
    jumping("v23-a-typeref-word-across-the-end-of-a-name", "`ab00`, its zero, and one more zero", other_entry(),
            [spelled(b"abcd", FAR, b"\0")])
    jumping("v23-a-typeref-word-in-a-name-that-never-ends", "the characters run to the end of the section",
            other_entry(), [spelled(b"abcd", inside(4), b"e" * 56)])
    jumping("v23-a-typeref-word-behind-a-byte-that-is-no-name", "0x20 stands where a character would", other_entry(),
            [spelled(b" bcd", inside(4), b"\0")])
    jumping("v23-a-name-behind-the-zero-of-no-name", "the next name begins behind the next zero", JUMP,
            [spelled(b" \0cd", inside(4), b"\0")])
    jumping("v23-a-symbolic-reference-with-zeros", "0x01 takes the 4 bytes behind it, zeros too", JUMP,
            [spelled(b"\0\0\0\x01", FAR, b"\0")])

    # ------------------------------------------------------------------ §5.5

    FROM_BOX = {"root": "result", "function": hex(at["acc.Box"]), "loads": []}
    CONVENTION = {"role": "getEnumTagSinglePayload", "origin": "metadata", "register": 2, "kept": [],
                  "metadataFrom": FROM_BOX}

    def place(index):
        return hex(wp + 4 * index)

    def loads(table, slot):
        return [{"address": place(table), "kind": "valueWitnessTable", "offset": -8},
                {"address": place(slot), "kind": "slot", "offset": 48}]

    ONE = {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": ["fn.x6"],
           "base": "Box", "closed": False, "openReason": "runtimeTable", "exact": True, "convention": CONVENTION,
           "ways": [{"at": place(4), "loads": loads(3, 8)}, {"at": place(7), "loads": loads(7, 8)}]}
    # The row as it stands: the two loads of the table are joined (§3), and the register of the type has two sources.
    JOINED = {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": ["fn.x6"],
              "base": "Box", "closed": False, "openReason": "runtimeTable", "exact": True,
              "conventionReason": "typeNotPassed",
              "loads": [("a", "valueWitnessTable", -8, ["b"]), ("t", "slot", 48)]}

    def shared_call(name, why, row, edits):
        words = [cbz(0, "other"), bl("acc.Box"), mov(2, 0), At("a", ldur(8, 0, -8)), b("t"), At("other", bl("acc.Box")),
                 mov(2, 0), At("b", ldur(8, 0, -8)), At("t", ldr(9, 8, 48)), site(blr(9), "blr", row), RET]
        G["case"](name, "5.5 words behind a start", why, {"wp": words}, edits, image=WORDS)

    shared_call("v23-ways-with-no-word", "two ways with the value table of Box", ONE, [])
    shared_call("v23-ways-and-a-word-to-an-instruction", "something can enter there: no way is read", JOINED,
                [own_word(data, wp + 4)])
    shared_call("v23-ways-and-a-word-between-instructions", "the sum is no multiple of 4", ONE,
                [own_word(data, wp + 6)])
    shared_call("v23-ways-and-a-word-from-the-image-base", "§5.5 counts from the word alone", ONE, [base_word(data)])
    shared_call("v23-ways-and-a-typeref-word-behind-a-byte-that-is-no-name", "its own address counts", JOINED,
                [spelled(b" bcd", inside(4), b"\0")])
    shared_call("v23-ways-and-a-typeref-word-inside-a-name", "the bytes are characters", ONE,
                [spelled(b"abcd", inside(4), b"\0")])
    shared_call("v23-ways-and-a-typeref-word-at-no-multiple-of-4", "no word of the section", ONE,
                [own_word(names + 5, wp + 4)])
    shared_call("v23-ways-and-a-typeref-word-in-a-name-that-never-ends", "no name, so the word counts", JOINED,
                [spelled(b"abcd", inside(4), b"e" * 56)])

    # The pointers of this image are not all read: the header of the fixups has another version.
    command = words_image.command(0x80000034)
    unread = [words_image.raw(struct.unpack_from("<I", words_image.data, command + 8)[0], struct.pack("<I", 1))]

    # No pointer was read, so every row of this kind says so.
    def without_pointers(name, why, body, row):
        words = [FRAME_MARK, *body, site(br(1), "br", {**row, "reason": "pointersNotRead"})]
        G["case"](name, RULE, why, {"wp": words}, unread, image=WORDS)

    without_pointers("v23-pointers-unread-and-one-block", "the stretch goes back nowhere",
                     [At("l", ldr(1, 22, 8))], RETURNED)
    without_pointers("v23-pointers-unread-and-a-block-in-front", "no address is known to be stated by nothing",
                     [At("l", ldr(1, 22, 8)), CMP, lambda pc, at: conditional(0x54000000, 1, pc + 4, pc)],
                     {"state": "unknown"})

    # ------------------------------------------------------------------ §5.5, the convention of a joined row

    calls = images[PLAIN]
    start = calls.at["probe"]

    def here(index):
        return hex(start + 4 * index)

    def held(**more):
        return {"role": "getEnumTagSinglePayload", "origin": "metadata", "register": 2, "kept": [],
                "metadataFrom": {"root": "result", "function": hex(calls.at["acc.Box"]), "loads": []}, **more}

    def kept(*stores):
        return [{"value": "target", "slot": -16, "load": here(11), "stores": [here(i) for i in stores]}]

    def way_loads(table, slot):
        return [{"address": here(table), "kind": "valueWitnessTable", "offset": -8},
                {"address": here(slot), "kind": "slot", "offset": 48}]

    def box(**keys):
        return {"state": "proven", "table": "valueWitness", "basis": "metadata", "offset": 48, "targets": ["fn.x6"],
                "base": "Box", "closed": False, "openReason": "runtimeTable", "exact": True, **keys}

    front = [bl("acc.Box"), mov(19, 0)]
    # Runs: either way loads the table and the witness and spills it; the reload is shared.
    row = box(convention=held(kept=kept(6, 10)),
              ways=[{"at": here(7), "loads": way_loads(4, 5), "convention": held(kept=kept(6))},
                    {"at": here(10), "loads": way_loads(8, 9), "convention": held(kept=kept(10))}])
    G["case"]("v23-a-joined-convention-that-the-ways-do-not-give", "5.5",
              "each way has one store of the two: the row keeps the convention that it had",
              {"probe": [subi(SP, SP, 32), *front, cbz(20, "two"), ldur(8, 19, -8), ldr(9, 8, 48), str_(9, SP, 16),
                         b("go"), At("two", ldur(8, 19, -8)), ldr(9, 8, 48), str_(9, SP, 16),
                         At("go", ldr(9, SP, 16)), mov(2, 19), site(blr(9), "blr", row), addi(SP, SP, 32), RET]},
              [], image=PLAIN)
    row = box(convention=held(), ways=[{"at": here(4), "loads": way_loads(3, 6)},
                                       {"at": here(5), "loads": way_loads(5, 6)}])
    G["case"]("v23-a-joined-convention-that-the-ways-give", "5.5", "the ways agree on the convention",
              {"probe": [*front, cbz(20, "two"), ldur(8, 19, -8), b("go"), At("two", ldur(8, 19, -8)),
                         At("go", ldr(9, 8, 48)), mov(2, 19), site(blr(9), "blr", row), RET]}, [], image=PLAIN)

    # ------------------------------------------------------------------ §8.1, a value that is stored again

    parts_case, one = G["PARTS_CASE"]  # of cases_v22.py: pe1 keeps the table of Box, and pc1 is next
    row = unknown("untypedTable", [("again", "slot", 40)])
    parts_case("v23-a-witness-stored-again-in-the-same-part",
               "what a load takes from a slot came by that load alone: one element, that of the second slot",
               {"pe1": one,
                "pc1": [At("kept", ldr(19, 22, 32)), At("witness", ldr(8, 19, 48)), str_(8, 22, 40),
                        At("again", ldr(10, 22, 40)), site(blr(10), "blr", row), RET]},
               [("pc1", {"of": "box", "slot": ("pc1", "witness"), "context": [("again", 40, "target")]})])
