"""Hand-made cases of version 24 of the slot calls: the page of an `ADRP` goes only to the `ADD`s that it reaches,
in every rule; the two runtime functions of an opaque type give metadata; and the row `accessorResume` of the call
that ends an access through an imported coroutine accessor. Contract §3, §4 and §5.2.

cases.py loads this file and passes its own names to `build`. The cases of the pages write over the callers of
`take` of the function images and over `other` of the value images. The accessors and the metadata functions have an
image of their own, `synthetic-accessors`, whose functions only return until a case writes over one."""
import struct

IMAGE = "synthetic-accessors"
VALUES, FUNCTIONS = "synthetic-values", "synthetic-functions"
# The endings of a coroutine accessor, bare, of a static member, of a dispatch thunk, and of both.
ACCESSORS = {"modify": "_$s3Lib1TV1aSivM", "read": "_$s3Lib1TV1bSivr", "indexModify": "_$s3Lib1TVyS2iciM",
             "indexRead": "_$s3Lib1TVyS2icir", "static": "_$s3Lib1TV1cSivMZ", "staticRead": "_$s3Lib1TVyS2icirZ",
             "thunk": "_$s3Lib1TC1dSivMTj", "thunkRead": "_$s3Lib1TC1eSivrTj", "both": "_$s3Lib1TC1fSivMZTj",
             "indexBoth": "_$s3Lib1TCyS2iciMZTj", "digits": "_$s7SwiftUI24ToggleStyleConfigurationV4isOnSbvM"}
OTHERS = {"getter": "_$s3Lib1TV1aSivg", "setter": "_$s3Lib1TV1aSivs", "descriptor": "_$s3Lib1TC1dSivMTq",
          "order": "_$s3Lib1TC1dSivMTjZ", "plain": "_lib_vM", "retain": "_swift_retain",
          "opaque": "_swift_getOpaqueTypeMetadata", "opaque2": "_swift_getOpaqueTypeMetadata2",
          "conformance": "_swift_getOpaqueTypeConformance2",
          # The letters are part of an identifier, of a suffix or of a run of substitutions.
          "identifier": "_$s4main3ivM", "identifierZ": "_$s4main4ivMZ", "suffix": "_$s4main1SV3fooyyF.vM",
          "substitutions": "_$s4main1SVAAivM"}
STUBS = {**ACCESSORS, **OTHERS}


class Full(list):
    """A function that fills its room: the padding adds no RET."""

    full = True


def build(G):
    At, site, case, unknown, proven = (G[n] for n in ("At", "site", "case", "unknown", "proven"))
    adrp, lo, mov, add, addi, subi, str_, ldr, ldur, bl, blr, br, b, cbz = (
        G[n] for n in ("adrp", "lo", "mov", "add", "addi", "subi", "str_", "ldr", "ldur", "bl", "blr", "br", "b",
                       "cbz"))
    RET, XZR, SP, encoded, uleb, B = (G[n] for n in ("RET", "XZR", "SP", "encoded", "uleb", "B"))
    images = G["IMAGES"]
    ORDER = ["av", "lf"]
    G["SIZES"].update(av=72, lf=2)

    def layout(at):
        image = G["Image"]()
        section = image.section
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        got = section("__DATA_CONST", "__got", 8)
        data = section("__DATA", "__data", 8)
        data.label("word").u64(0)
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, [RET], at.get(name, 0), at))
        for name in STUBS:
            stubs.label(f"stub.{name}")
            if at:
                here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
                stubs.u32(adrp(16, "s")(here, {"s": slot}), ldr(16, 16, slot & 0xFFF), br(16))
            else:
                stubs.u32(0, 0, 0)
        for name, symbol in STUBS.items():
            got.label(f"slot.{name}").bind(symbol)
        return image

    class Accessors(G["Assembled"]):
        order, bodies, outside = ORDER, {}, 0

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
            self.trie_at = len(data) + len(starts)
            for number, blob in ((0x26, bytes(starts)), (0x29, b""), (0x80000033, b"")):
                struct.pack_into("<II", data, self.command(number) + 8, len(data), len(blob))
                data += blob
            data += bytes(G["TRIE_ROOM"])
            linkedit = self.segment("__LINKEDIT")
            struct.pack_into("<Q", data, linkedit + 48, len(data) - struct.unpack_from("<Q", data, linkedit + 40)[0])

    images[IMAGE] = Accessors()

    # ------------------------------------------------------------------ §3 and §5.2, where a page goes

    def taken(condition=None, at=None):
        """The row of `take`, whose callers pass `g1`: closed, or open at a condition of *internal*."""
        row = {"state": "function", "call": "swift", "context": "x20", "pair": "arguments", "loads": []}
        if condition is None:
            return {"take": {**row, "closed": True, "targets": ["g1"], "basis": "arguments"}}
        refusal = {"by": "notInternal", "condition": condition, **({"at": at} if at else {"at": None})}
        return {"take": {**row, "closed": False, "targets": [], "openReason": "notInternal",
                         "openDetail": condition, "refusal": {k: v for k, v in refusal.items() if v is not None}}}

    passes = [G["adr"](0, "g1"), b("take")]

    def page(name, why, row, words, edits=(), **callees):
        case(f"v24-{name}", "3 where a page goes, 5.2", why, {"c1": passes, "c2": words, **callees}, edits, row,
             image=FUNCTIONS)

    stranger = lo(6, 7, "take")  # the immediate of `take` on a register that never had the page
    page("page-that-reaches-no-add", "the page and the immediate only stand in the same function", taken(),
         [adrp(5, "take"), mov(5, XZR), stranger])
    page("page-that-reaches-an-add", "the ADD of the page's register: code gives the address", taken(1),
         [adrp(5, "take"), lo(6, 5, "take")])
    page("page-moved-to-the-add", "a 64-bit move carries the page", taken(1),
         [adrp(5, "take"), mov(6, 5), mov(5, XZR), lo(6, 6, "take")])
    page("page-in-x0-at-a-call", "sight of the page is lost, so each ADD counts", taken(1),
         [adrp(0, "take"), bl("stub.ext"), stranger])
    page("page-in-x19-at-a-call", "a callee leaves x19: the page is not lost and is written over", taken(),
         [adrp(19, "take"), bl("stub.ext"), mov(19, XZR), stranger])
    page("page-spilled", "a store of the register: sight is lost", taken(1),
         [subi(SP, SP, 16), adrp(9, "take"), str_(9, SP, 8), mov(9, XZR), stranger, addi(SP, SP, 16)])
    page("page-read-by-another-word", "an ADD of registers reads it: sight is lost", taken(1),
         [adrp(9, "take"), add(6, 9, 10), mov(9, XZR), stranger])
    page("page-as-the-base-of-a-load", "a load by the base register and an offset loses nothing", taken(),
         [adrp(9, "take"), ldr(6, 9), mov(9, XZR), stranger])

    page("page-read-by-a-shifted-add", "an ADD of a shifted immediate is another word", taken(1),
         [adrp(9, "take"), 0x91400000 | 9 << 5 | 6, mov(9, XZR), stranger])
    page("page-in-x9-at-a-return", "no code behind the return reads x9", taken(), [adrp(9, "take"), RET, stranger])
    goto = site(br(8), "br", G["other_entry"]())
    page("page-in-x9-at-a-computed-goto", "its targets can be words of the function: sight is lost",
         {**taken(1), "c2": goto.row}, [adrp(9, "take"), add(8, 1, 2), goto, mov(9, XZR), stranger])
    handled = images[FUNCTIONS].u32("handled", images[FUNCTIONS].offset("c2"))
    page("page-in-x19-at-a-call-with-a-handler-table", "a landing pad is entered with x19 as it was", taken(1),
         [adrp(19, "take"), bl("stub.ext"), mov(19, XZR), stranger], [handled])

    # A page in a register that a callee takes as it is: an outlined function can finish the address.
    finish = lo(0, 9, "take")
    save, restore = 0xA9BF4FF4, 0xA8C14FF4  # STP x20, x19, [sp, #-16]! and LDP x20, x19, [sp], #16

    def outlined(name, why, row, register, **callees):
        words = [adrp(register, "take"), bl("maker"), mov(register, XZR), stranger]
        case(f"v24-{name}", "3 where a page goes, 5.2", why, {"c1": passes, "c2": words, **callees}, rows=row,
             image=FUNCTIONS)

    outlined("page-that-a-callee-finishes", "the callee reads x9 as it is: sight is lost", taken(1), 9,
             maker=[finish, RET])
    outlined("page-that-a-callee-of-the-callee-finishes", "the walk goes through a BL", taken(1), 9,
             maker=[bl("other"), RET], other=[finish, RET])
    outlined("page-that-a-jump-out-of-the-callee-carries", "the walk goes through a B", taken(1), 9,
             maker=[b("other")], other=[finish, RET])
    outlined("page-in-x19-that-a-callee-saves", "a store into the frame reads no stored register", taken(), 19,
             maker=[save, mov(19, XZR), restore, RET])
    outlined("page-in-x19-that-a-callee-saves-under-x29", "x29 is a base of the frame too", taken(), 19,
             maker=[0xF81F83B3, mov(19, XZR), RET])  # STUR x19, [x29, #-8]
    outlined("page-in-x29-that-a-callee-stores-by", "the base of a store is read", taken(1), 29,
             maker=[0xF81F03B3, RET])  # STUR x19, [x29, #-16]
    outlined("page-in-x19-that-a-callee-stores-exclusively", "a store exclusive is no save", taken(1), 19,
             maker=[0xC8017FF3, mov(19, XZR), RET])  # STXR w1, x19, [sp]
    outlined("page-in-x19-that-a-callee-reads-behind-its-save", "the move reads x19", taken(1), 19,
             maker=[save, mov(0, 19), restore, RET])
    outlined("page-in-x9-that-a-callee-writes-first", "the callee has a value of its own in x9", taken(), 9,
             maker=[mov(9, XZR), finish, RET])
    page("page-in-x9-at-a-branch-out-of-the-function", "the code behind the B takes x9", taken(1),
         [adrp(9, "take"), b("maker"), stranger], maker=[finish, RET])

    # The same callee behind the end of the caller: `c2` has no RET and falls into `maker`.
    room = (images[FUNCTIONS].at["maker"] - images[FUNCTIONS].at["c2"]) // 4
    through = Full([adrp(9, "take"), stranger, *[G["NOP"]] * (room - 2)])
    for name, why, row, maker in (
            ("page-that-falls-into-code-that-finishes-it", "the path leaves by falling through", taken(1),
             [finish, RET]),
            ("page-that-falls-into-code-that-writes-it", "the code there has a value of its own in x9", taken(),
             [mov(9, XZR), finish, RET])):
        case(f"v24-{name}", "3 where a page goes, 5.2", why, {"c1": passes, "c2": through, "maker": maker},
             rows=row, image=FUNCTIONS)

    # §5.2 condition 3: a table that counts from where it starts, stated by an ADRP and an ADD.
    from_start = [images[FUNCTIONS].u32(("relative", 4), images[FUNCTIONS].va("take")
                                        - images[FUNCTIONS].va("relative"))]
    page("word-behind-an-address-that-no-page-reaches", "only the old pairing states the table", taken(),
         [adrp(5, "relative"), mov(5, XZR), lo(6, 7, "relative")], from_start)
    page("word-behind-an-address-that-a-page-reaches", "the table is stated and its word leads to take",
         taken(3, ("relative", 4)), [adrp(5, "relative"), lo(6, 5, "relative")], from_start)

    # §5.1, the witness tables: code that gives a value witness leaves it without a role.
    indicated = {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                 "role": "destroy", "metadataFrom": {"root": "argument", "register": 1, "loads": []},
                 "loads": [("v", "load", -8), ("s", "slot", 8)]}
    for name, why, words, rows in (
            ("value-witness-whose-page-reaches-no-add", "the role stays",
             [adrp(8, "w1"), mov(8, XZR), lo(9, 10, "w1"), RET], None),
            ("value-witness-whose-page-reaches-an-add", "condition 3 of a receiver",
             [adrp(8, "w1"), lo(9, 8, "w1"), RET], {"w1": indicated})):
        case(f"v24-{name}", "3 where a page goes, 5.1", why, {"other": words}, rows=rows, image=VALUES)

    # ------------------------------------------------------------------ §3 and §4, the end of an access

    def resumed(name):
        return {"state": "notSlot", "reason": "accessorResume", "symbol": STUBS[name][1:]}

    nothing = unknown("untracked", refusal={"by": "targetUnknown"})

    def made(name, why, words, rule="3 callees, 4"):
        case(f"v24-{name}", rule, why, {"av": words}, image=IMAGE)

    def each(names, row):
        return [word for name in names for word in (bl(f"stub.{name}"), site(blr(0), "blr", row(name)))]

    made("every-accessor", "each ending, bare, with Z, with Tj and with both", each(ACCESSORS, resumed))
    made("symbols-that-are-no-coroutine-accessor",
         "a getter, a setter, a method descriptor, Tj before Z, and a symbol without $s",
         each(("getter", "setter", "descriptor", "order", "plain"), lambda name: nothing))
    made("letters-that-are-no-accessor",
         "an identifier counts to the end or behind the letters, a suffix of the compiler, a run of substitutions",
         each(("identifier", "identifierZ", "suffix", "substitutions"), lambda name: nothing))
    made("resume-after-a-branch-and-calls", "x19 and x20 keep the function over other calls and both ways",
         [bl("stub.modify"), mov(19, 0), bl("stub.read"), mov(20, 0), cbz(1, "on"), bl("stub.retain"),
          At("on", bl("stub.retain")), site(blr(19), "blr", resumed("modify")), bl("stub.retain"),
          site(blr(20), "blr", resumed("read"))])
    made("second-result-of-an-accessor", "x1 of the accessor is no resume",
         [bl("stub.modify"), mov(19, 1), site(blr(19), "blr", nothing)])

    made("jump-to-a-resume-function", "no whole target of a tail call: the function can be entered anywhere",
         [bl("stub.modify"), site(br(0), "br", G["other_entry"]())])
    made("sum-on-a-resume-function", "an ADD on it is nothing known, and so is one of zero",
         [bl("stub.modify"), addi(8, 0, 8), site(blr(8), "blr", nothing), bl("stub.read"), addi(8, 0, 0),
          site(blr(8), "blr", nothing)])
    made("signed-resume-function", "PACIZA, AUTIZA and XPACI leave the term",
         [bl("stub.modify"), 0xDAC123E0, site(blr(0), "blr", resumed("modify")), bl("stub.modify"), 0xDAC133E0,
          site(blr(0), "blr", resumed("modify")), bl("stub.read"), 0xDAC143E0,
          site(blr(0), "blr", resumed("read"))])
    made("load-from-a-resume-function", "a load from it is nothing known",
         [bl("stub.modify"), At("from", ldr(8, 0)),
          site(blr(8), "blr", unknown("untracked", refusal={"by": "noSibling", "at": "from"}))])

    def metadata(name, why, call, row):
        made(name, why, [*call, At("vwt", ldur(8, 0, -8)), At("slot", ldr(9, 8, 8)), site(blr(9), "blr", row)],
             "3 callees, 4")

    witness = proven("valueWitness", "metadata", 8, [], [("vwt", "valueWitnessTable", -8), ("slot", "slot", 8)],
                     why="baseUnknown", conventionReason="typeNotPassed")
    for stub in ("opaque", "opaque2"):
        metadata(f"metadata-of-an-opaque-type-{stub}", "metadata of no type: a value witness call without base",
                 [bl(f"stub.{stub}")], witness)
    metadata("conformance-of-an-opaque-type-is-no-metadata", "the witness table of an opaque type",
             [bl("stub.conformance")], unknown("untracked", refusal={"by": "noSibling", "at": "slot"}))
