"""Hand-made cases of version 9 of the slot calls: metadata by the name of an imported symbol, and the metadata words
of the context of a box destroyer. The negative cases stand first: in each nothing proves that the term is a type.

cases.py loads this file and passes its own names to `build`, which adds two images and their cases."""
import struct

PTR = ("$sSSN", "$sSiN", "$s5Other4TypeVN", "$sSiMn", "$sSiMf", "$sSiMD", "OBJC_CLASS_$_NSObject", "externN", "$s1M1WVN")
FULL = ("$sytN", "$sBoN")
# §5.3 destroy: the discriminator of the table and of its slot.
VALUE_DIVERSITY, DESTROY = 0x2E3F, 0x04F8


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, ldur, mov, movz, movk48, blr, blraa, adrp, addi, bl, b = (
        G[n] for n in ("ldr", "ldur", "mov", "movz", "movk48", "blr", "blraa", "adrp", "addi", "bl", "b"))
    RET, NOP, encoded, uleb, B, autda = (G[n] for n in ("RET", "NOP", "encoded", "uleb", "B", "autda"))
    trie, export = G["trie"], G["export"]

    ORDER = ["v9imp", "v9box", "v9use", "v9ref"]
    SIZES = {"v9imp": 16, "v9box": 16, "v9use": 8, "v9ref": 8}
    G["SIZES"].update(SIZES)

    LOADS = [("v", "load", -8), ("s", "slot", 8)]
    FULL_LOADS = [("v", "load", 0), ("s", "slot", 8)]  # the table stands at the symbol
    BOX_LOADS = [("m", "load", 16), ("v", "load", -8), ("s", "slot", 8)]

    def proven(origin, register, source, loads):
        return {"state": "convention", "table": "valueWitness", "offset": 8, "loads": loads,
                "convention": {"role": "destroy", "origin": origin, "register": register, "kept": [],
                               "metadataFrom": source}}

    def lost(loads):
        return {"state": "unknown", "reason": "untypedTable", "conventionReason": "typeNotProven", "loads": loads}

    def indicated(loads):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                "conventionReason": "typeNotProven", "loads": loads}

    def of_symbol(symbol, loads=LOADS):
        return proven("importedSymbol", 1, {"root": "import", "symbol": symbol, "loads": []}, loads)

    CAPTURED = proven("captureDescriptor", 1, {"root": "argument", "register": 20, "loads": [16]}, BOX_LOADS)

    def pointer(symbol, row, plus=False, between=()):
        """The pointer in the __got slot of `symbol`, or 8 bytes behind it, is taken as a type and destroyed."""
        slot = f"v9.{symbol}"
        return [adrp(8, slot), lambda here, at: ldr(8, 8, at[slot] & 0xFFF), *between,
                *([addi(8, 8, 8)] if plus else []),
                At("v", ldur(9, 8, -8)), At("s", ldr(10, 9, 8)), mov(1, 8), site(blr(10), "blr", row), RET]

    def destroyer(row=None, offset=16):
        return [At("m", ldr(1, 20, offset)), At("v", ldur(8, 1, -8)), At("s", ldr(9, 8, 8)),
                site(blr(9), "blr", row or indicated(BOX_LOADS)), RET]

    def layout(at, signed):
        image = G["Image"](subtype=2, pointer_format=12) if signed else G["Image"]()
        section = image.section
        text = section("__TEXT", "__text", 4)
        names = section("__TEXT", "__swift5_typeref", 2)
        captures = section("__TEXT", "__swift5_capture", 4)
        got = section("__DATA_CONST", "__got", 8)
        const = section("__DATA_CONST", "__const", 8)
        data = section("__DATA", "__data", 8)
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, [RET], at.get(name, 0), at))
        for label, value in (("Si", "Si"), ("B0", "B0"), ("B1", "B1"), ("B00", "B00"), ("R0", "R0"),
                             ("pack", "xxQp_QP")):
            names.label(f"name.{label}").text(value)
        captures.label("cap.one").u32(0, 1, 1).rel("name.Si").rel("name.B0")
        captures.label("cap.two").u32(0, 2, 2).rel("name.Si").rel("name.B0").rel("name.Si").rel("name.B1")
        for symbol in PTR + FULL:
            got.label(f"v9.{symbol}").bind(f"_{symbol}")
        # Heap metadata of two boxes. The destroyer of the second is not the function under test until a case says so.
        for label, f, offset in (("a", "v9box", 16), ("b", "v9ref", 16)):
            const.label(f"box.{label}.destroy").rebase(f).u64(0)
            const.label(f"box.{label}").u64(0x400).u32(offset, 0)
            const.label(f"box.{label}.descriptor").rebase("cap.one")
        const.label("constant").bind("_$sSSN")
        const.label("spare").rebase("cap.one")
        data.label("front").rebase("cap.one")  # so that the next slot is not the first of its chain
        data.label("writable").bind("_$s1M1WVN")
        return image

    class Proofs(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, {}

        def __init__(self, signed):
            first = layout({}, signed).build()
            built = layout(first.addresses, signed).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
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

    IMAGE, SIGNED = "synthetic-proofs", "synthetic-proofs-arm64e"
    G["IMAGES"].update({IMAGE: Proofs(False), SIGNED: Proofs(True)})
    a = G["IMAGES"][IMAGE]

    def made(name, rule, why, bodies, edits=(), image=IMAGE):
        case(name, rule, why, bodies, edits, image=image)

    def symbol(name, why, sym, plus=False, row=None, edits=(), between=()):
        made(name, "5.3 imported metadata", why, {"v9imp": pointer(sym, row or lost(LOADS), plus, between)}, edits)

    def box(name, why, row=None, offset=16, edits=(), more=None):
        made(name, "5.3 box destroyers", why, {"v9box": destroyer(row, offset), **(more or {})}, edits)

    def source(slot, label):
        """The source string of source `slot` of the descriptor under `cap.one` or `cap.two`."""
        cap, index = slot
        return a.rel((cap, 16 + 8 * index), f"name.{label}")

    def type_name(slot, label):
        cap, index = slot
        return a.rel((cap, 12 + 8 * index), f"name.{label}")

    TWO = a.rebase("box.a.descriptor", "cap.two")

    def word(offset, load):
        """A destroyer that reads the word at `offset` of its context."""
        return [At("m", load(1, 20, offset)), At("v", ldur(8, 1, -8)), At("s", ldr(9, 8, 8)),
                site(blr(9), "blr", indicated([("m", "load", offset), ("v", "load", -8), ("s", "slot", 8)])), RET]

    # ------------------------------------------------------------------ negative: imported symbols

    symbol("v9-full-record-taken-as-the-type", "$sytN names the full record: the type stands behind it", "$sytN")
    # 8 bytes behind the type the loads are those of no table, so no convention is asked about.
    symbol("v9-address-point-moved", "$sSSN names the type itself", "$sSSN", plus=True,
           row={"state": "unknown", "reason": "untypedTable", "loads": FULL_LOADS})
    symbol("v9-descriptor-symbol", "a nominal type descriptor is no metadata", "$sSiMn")
    symbol("v9-full-metadata-symbol", "full metadata has no name of a type", "$sSiMf")
    symbol("v9-demangling-cache-symbol", "a cache variable is no metadata", "$sSiMD")
    symbol("v9-objc-class", "an Objective-C class symbol states no Swift metadata", "OBJC_CLASS_$_NSObject")
    symbol("v9-other-name-that-ends-in-n", "not a Swift name", "externN")
    symbol("v9-symbol-bound-in-a-writable-slot", "a term does not say which of the two slots it came from", "$s1M1WVN")

    # ------------------------------------------------------------------ negative: box destroyers

    made("v9-binding-without-a-source", "5.3 box destroyers",
         "the word at 24 is a binding that no source states, as a witness table", {"v9box": word(24, ldr)})
    box("v9-source-past-the-bindings", "B1 where there is one binding", edits=[source(("cap.one", 0), "B1")])
    box("v9-source-of-a-requirement", "R0 is no binding", edits=[source(("cap.one", 0), "R0")])
    box("v9-source-with-a-leading-zero", "B00 is not the form", edits=[source(("cap.one", 0), "B00")])
    made("v9-pack-source", "5.3 box destroyers", "the word is a tagged pointer to an array of metadata",
         {"v9box": word(24, ldr)}, [TWO, type_name(("cap.two", 1), "pack")])
    box("v9-type-name-that-cannot-be-read", "the descriptor proves nothing",
        edits=[a.u32(("cap.one", 12), 0x40000000)])
    box("v9-two-records-with-different-words", "one of the two boxes has no type at 16",
        edits=[a.rebase("box.b.destroy", "v9box"), a.u32(("box.b", 8), 24)])
    box("v9-record-with-another-word-in-front", "not the kind of a box", edits=[a.u32("box.a", 0x401)])
    box("v9-descriptor-pointer-into-a-record", "not the start of a capture descriptor",
        edits=[a.rebase("box.a.descriptor", ("cap.one", 4))])
    box("v9-destroyer-named-by-another-slot", "another pointer leads to it", edits=[a.rebase("spare", "v9box")])
    box("v9-destroyer-that-code-calls", "BL enters it with another x20", more={"v9ref": [bl("v9box"), RET]})
    box("v9-destroyer-whose-address-code-gives", "it can be called through the address",
        more={"v9ref": [adrp(8, "v9box"), lambda here, at: addi(8, 8, at["v9box"] & 0xFFF), RET]})
    box("v9-destroyer-with-an-exported-name", "another image can call it",
        edits=a.trie(trie([("_destroy", export(a.offset("v9box")))])))

    made("v9-box-offset-inside-the-header", "5.3 box destroyers", "the word at 8 of an object is its header",
         {"v9box": word(8, ldr)}, [a.u32(("box.a", 8), 8)])
    made("v9-box-offset-not-a-multiple-of-8", "5.3 box destroyers", "no binding stands there",
         {"v9box": word(20, ldur)}, [a.u32(("box.a", 8), 20)])
    box("v9-destroyer-that-a-relative-word-leads-to", "it can be called through the word",
        edits=[a.rel(("box.a", 12), "v9box")])
    # A signed import is not the address that the symbol binds, whatever is added to it.
    symbol("v9-full-record-marked-import", "an import with a mark is no imported metadata", "$sytN", plus=True,
           row=lost(FULL_LOADS),
           between=[G["autdza"](8)])

    # ------------------------------------------------------------------ positive

    for name, sym, plus in (("v9-address-point-symbol", "$sSSN", False), ("v9-nominal-type-of-another-module", "$s5Other4TypeVN", False),
                            ("v9-full-record-of-the-empty-tuple", "$sytN", True), ("v9-full-record-of-a-builtin", "$sBoN", True)):
        symbol(name, "the name states the type", sym, plus, of_symbol(sym, FULL_LOADS if plus else LOADS))
    box("v9-one-binding", "the destroyer releases what the box holds", CAPTURED)
    AT_24 = proven("captureDescriptor", 1, {"root": "argument", "register": 20, "loads": [24]},
                   [("m", "load", 24), ("v", "load", -8), ("s", "slot", 8)])
    box("v9-second-of-two-bindings", "B1 stands 8 bytes behind the offset", AT_24, offset=24, edits=[TWO])
    box("v9-first-binding-beside-a-pack", "a pack does not take the word of another source", CAPTURED,
        edits=[TWO, type_name(("cap.two", 1), "pack")])
    box("v9-two-records-with-equal-words", "merged destroyers", CAPTURED, edits=[a.rebase("box.b.destroy", "v9box")])

    symbol("v9-slot-that-is-written-but-not-bound", "the writable word is no pointer slot", "$s1M1WVN",
           row=of_symbol("$s1M1WVN"), edits=a.number("writable", 0))

    TAKEN = {"state": "proven", "table": "valueWitness", "basis": "passedType", "offset": 8,
             "baseReason": "notStated", "targets": [], "closed": False, "openReason": "baseUnknown",
             "convention": {"role": "destroy", "origin": "passed", "register": 1, "kept": [],
                            "metadataFrom": {"root": "argument", "register": 1, "loads": []}},
             "loads": [("v", "valueWitnessTable", -8), ("s", "slot", 8)]}
    # A walked function that destroys a value of the type it gets in x1.
    taken = [At("v", ldur(8, 1, -8)), At("s", ldr(9, 8, 8)), site(blr(9), "blr", TAKEN), RET]

    made("v9-captured-type-passed-on", "5.2 passed", "a called function gets the metadata word in x1",
         {"v9box": [ldr(1, 20, 16), bl("v9use"), RET], "v9use": taken})
    made("v9-imported-type-passed-on", "5.2 passed", "a called function gets the named type in x1",
         {"v9imp": [adrp(8, "v9.$sSSN"), lambda here, at: ldr(1, 8, at["v9.$sSSN"] & 0xFFF), bl("v9use"), RET],
          "v9use": taken})

    # In arm64e the table of a full record is read from the symbol, and its modifier is the address of the symbol.
    # The loads are those of no table of §4, so the row states the convention and no table proof.
    slot = "v9.$sytN"
    signed_row = {**of_symbol("$sytN", FULL_LOADS), "discriminator": DESTROY}
    made("v9-full-record-arm64e", "5.3 imported metadata", "the signed table of the empty tuple", {"v9imp": [
        adrp(8, slot), lambda here, at: ldr(8, 8, at[slot] & 0xFFF), addi(0, 8, 8), At("v", ldur(16, 0, -8)),
        mov(17, 8), movk48(17, VALUE_DIVERSITY), autda(16, 17), At("s", G["ldr_pre"](9, 16, 8)), mov(1, 0),
        movk48(16, DESTROY), site(blraa(9, 16), "blraa", signed_row), RET]}, image=SIGNED)

    # ------------------------------------------------------------------ a stack block sized by a named type

    # The size is read from the table of the type, which for a full record is the pointer at the symbol itself.
    for name, sym, plus in (("v9-block-sized-by-an-address-point", "$sSSN", False),
                            ("v9-block-sized-by-a-full-record", "$sytN", True)):
        slot, loads = f"v9.{sym}", FULL_LOADS if plus else LOADS
        row = of_symbol(sym, loads)
        row["convention"] = {**row["convention"], "origin": "stackSize", "stackSize": True}
        body = [adrp(8, slot), lambda here, at, slot=slot: ldr(8, 8, at[slot] & 0xFFF), addi(19, 8, 8 if plus else 0),
                ldur(9, 19, -8), ldr(9, 9, 64), addi(9, 9, 15), 0x927CED29, 0x910003EA, 0xCB09014A, 0x9100015F,
                At("v", ldur(9, 19, -8)), At("s", ldr(10, 9, 8)), mov(1, 19), site(blr(10), "blr", row), RET]
        made(name, "5.3 imported metadata", "a use of the size is evidence", {"v9imp": body})
