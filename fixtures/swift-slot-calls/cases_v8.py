"""Hand-made cases of version 8 of the slot calls: a register that a walked callee restores holds after the call what
it held before. The negative cases stand first: in each the register is not given back.

cases.py loads this file and passes its own names to `build`, which adds two images and their cases."""
import struct

BRK = 0xD4200020
PACIBSP = 0xD503237F
RETAB = 0xD65F0FFF


class Full(list):
    """A function that fills its room."""

    full = True


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, mov, blr, str_, SP, adrp, bl, b = (G[n] for n in ("ldr", "mov", "blr", "str_", "SP", "adrp", "bl", "b"))
    RET, NOP, encoded, uleb, B = (G[n] for n in ("RET", "NOP", "encoded", "uleb", "B"))
    addi, subi = G["addi"], G["subi"]

    SYMBOLS = {"ext": "_other"}
    # `v8probe` is the caller, the others are what the flow walks through: at most 16 words each.
    SIZES = {"v8probe": 32, "v8helper": 16, "v8inner": 16, "v8quiet": 4}
    ORDER = list(SIZES)
    G["SIZES"].update(SIZES)

    def stp(t, u, n, offset=0):
        return 0xA9000000 | (offset // 8 & 0x7F) << 15 | u << 10 | n << 5 | t

    def ldp(t, u, n, offset=0):
        return stp(t, u, n, offset) | 1 << 22

    def ldur(t, n, offset):
        return 0xF8400000 | (offset & 0x1FF) << 12 | n << 5 | t

    def stur(t, n, offset):
        return 0xF8000000 | (offset & 0x1FF) << 12 | n << 5 | t

    PUSH = 0xA9BE7BFD  # stp x29, x30, [sp, #-32]!
    POP = 0xA8C27BFD  # ldp x29, x30, [sp], #32
    SAVE, RELOAD = stp(20, 19, SP, 16), ldp(20, 19, SP, 16)

    def layout(at, signed):
        image = G["Image"](subtype=2, pointer_format=12) if signed else G["Image"]()
        section = image.section
        text, stubs = section("__TEXT", "__text", 4), section("__TEXT", "__stubs", 4)
        got = section("__DATA_CONST", "__got", 8)
        section("__DATA", "__data", 8).label("plain.word").u64(0)
        for name in ORDER:
            text.label(name)
            text.raw(encoded(name, [RET], at.get(name, 0), at))
        for name in SYMBOLS:
            stubs.label(f"stub.{name}")
            if at:
                here, slot = at[f"stub.{name}"], at[f"slot.{name}"]
                stubs.u32(adrp(16, "s")(here, {"s": slot}), ldr(16, 16, slot & 0xFFF), G["br"](16))
            else:
                stubs.u32(0, 0, 0)
        for name, symbol in SYMBOLS.items():
            got.label(f"slot.{name}").bind(symbol)
        return image

    class Restoring(G["Assembled"]):
        outside = 0
        order, bodies = ORDER, {}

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

    IMAGE, SIGNED = "synthetic-restored", "synthetic-restored-arm64e"
    G["IMAGES"].update({IMAGE: Restoring(False), SIGNED: Restoring(True)})

    # ------------------------------------------------------------------ the callers

    def size_block(m):
        """A stack block as large as the type in x`m` says: SP is a block afterwards."""
        return [ldur(9, m, -8), ldr(9, 9, 64), addi(9, 9, 15), 0x927CED29, 0x910003EA, 0xCB09014A, 0x9100015F]

    LOADS = [("v", "load", -8), ("s", "slot", 8)]
    KEPT = {"state": "convention", "table": "valueWitness", "offset": 8, "loads": LOADS,
            "convention": {"role": "destroy", "origin": "stackSize", "register": 1, "kept": [], "stackSize": True,
                           "metadataFrom": {"root": "argument", "register": 1, "loads": []}}}
    LOST = {"state": "unknown", "reason": "untypedTable", "conventionReason": "typeNotPassed", "loads": LOADS}

    def caller(row, *between):
        """The table of the type in x19 is read into x21 before the call, the type is passed after it."""
        return [mov(19, 1), *size_block(19), At("v", ldur(21, 19, -8)), bl("v8helper"), *between,
                At("s", ldr(9, 21, 8)), mov(1, 19), site(blr(9), "blr", row), RET]

    def leaf(*words, last=RET):
        """A walked function of 16 words: NOPs stand in front of its last word."""
        return Full([*words, *[NOP] * (15 - len(words)), last])

    def made(name, why, helper, inner=None, row=LOST, image=IMAGE, probe=None, more=None):
        bodies = {"v8helper": helper, "v8probe": probe or caller(row)}
        if inner is not None:
            bodies["v8inner"] = inner
        bodies.update(more or {})
        case(name, "3 restored registers", why, bodies, image=image)

    def framed(*words):
        return leaf(PUSH, SAVE, *words, RELOAD, POP)

    # ------------------------------------------------------------------ negative

    made("v8-pair-reloaded-crosswise", "x19 is reloaded from where x20 was saved",
         leaf(PUSH, SAVE, ldp(19, 20, SP, 16), POP))
    made("v8-written-before-the-save", "the register holds another value when it is saved",
         leaf(PUSH, mov(19, 0), SAVE, RELOAD, POP))
    made("v8-saved-below-sp", "the save stands below SP, where the frame of a callee is",
         leaf(PUSH, stur(19, SP, -16), bl("stub.ext"), ldur(19, SP, -16), POP))
    made("v8-saved-bytes-written-again", "a store of another register overlaps the save",
         framed(stp(0, 1, SP, 16)))
    made("v8-address-of-the-frame-passed", "a value made from SP lets a callee write the save",
         framed(addi(0, SP, 8), bl("stub.ext")))
    made("v8-fragment-stores-into-the-frame", "the called function stores at its entry SP",
         framed(bl("v8inner")), inner=leaf(str_(9, SP)))
    made("v8-fragment-stores-through-a-copy-of-x29", "x29 can hold an address in the frame: the store hits the save",
         framed(0x910003FD, bl("v8inner")), inner=leaf(mov(0, 29), str_(9, 0, 24)))
    made("v8-fragment-adds-to-x29", "the same through an ADD of x29",
         framed(0x910003FD, bl("v8inner")), inner=leaf(addi(0, 29, 24), str_(9, 0)))
    made("v8-fragment-takes-x29-out-of-its-frame", "x29 is stored in the pair that is allowed and loaded to x0",
         framed(0x910003FD, bl("v8inner")), inner=leaf(PUSH, ldr(0, SP), str_(9, 0, 24), POP))
    made("v8-helper-takes-x29-out-of-its-frame", "the same in the walked function itself",
         framed(ldr(0, SP), bl("stub.ext")))
    made("v8-x29-stored-after-it-was-set", "the called function loads the address of the frame from there",
         framed(0x910003FD, 0xA9007BFD, bl("v8inner")), inner=leaf(ldr(0, SP), str_(9, 0, 24)))
    made("v8-fragment-calls-above-its-entry", "the frame of the last call lies over the save",
         framed(bl("v8inner")), inner=leaf(addi(SP, SP, 32), bl("stub.ext"), subi(SP, SP, 32)))
    made("v8-fragment-writes-after-the-reload", "a call stands behind the reload",
         leaf(PUSH, SAVE, RELOAD, bl("v8inner"), POP), inner=leaf(mov(19, 0)))
    made("v8-call-before-the-save", "the register that is saved is not the one of the caller",
         leaf(PUSH, bl("v8inner"), SAVE, RELOAD, POP), inner=leaf(mov(19, 0)))
    made("v8-called-function-returns-with-sp-moved", "the distances behind the call are wrong",
         framed(bl("v8inner")), inner=leaf(subi(SP, SP, 16)))
    made("v8-spilled-into-the-frame-of-the-caller", "the save is at a distance of 0 or higher",
         leaf(str_(19, SP, 8), ldr(19, SP, 8)))
    made("v8-ends-in-a-branch", "a function that ends in a B restores nothing",
         leaf(PUSH, SAVE, RELOAD, POP, last=b("v8quiet")), more={"v8quiet": Full([RET, RET, RET, RET])})
    made("v8-sp-moved-by-a-register", "the distances are not known",
         leaf(PUSH, 0xCB2963FF, SAVE, RELOAD, 0x8B2963FF, POP))  # sub sp, sp, x9 ; add sp, sp, x9
    # The helper loads a pair. Its second walk gives the same label to two new values, so the x19 that holds what the
    # first walk loaded is not given back: it would be the sibling of the second walk's x1.
    made("v8-word-of-the-walk-is-not-given-back", "x1 of the second walk and x19 of the first are no pair",
         leaf(PUSH, SAVE, ldp(0, 1, 0), RELOAD, POP),
         probe=[mov(22, 0), bl("v8helper"), mov(19, 0), mov(0, 22), bl("v8helper"), mov(20, 1),
                site(blr(19), "blr", {"state": "unknown", "reason": "untracked"}), RET])

    # ------------------------------------------------------------------ positive

    made("v8-pair-saved-and-reloaded", "x19 holds the type again", framed(bl("stub.ext")), row=KEPT)
    # In arm64e the plain BLR of the caller proves no table. The reason still says that the type is held.
    for image, tag, row in ((IMAGE, "", KEPT), (SIGNED, "-arm64e", {
            "state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
            "conventionReason": "slotNotAFunction", "loads": LOADS})):
        made(f"v8-signed-return-address{tag}", "PACIBSP and RETAB change nothing",
             leaf(PACIBSP, PUSH, SAVE, bl("stub.ext"), RELOAD, POP, last=RETAB), image=image, row=row)
    made("v8-fragment-that-leaves-the-frame-alone", "the called function moves SP and moves it back",
         framed(bl("v8inner")), inner=leaf(subi(SP, SP, 16), str_(9, SP), addi(SP, SP, 16)), row=KEPT)
    # x29 names the frame in which the table is kept: the helper sets x29 and restores it.
    restored = G["IMAGES"][IMAGE]
    start = restored.at["v8probe"]
    KEPT_IN_FRAME = {**KEPT, "convention": {**KEPT["convention"], "kept": [
        {"value": "table", "slot": -16, "load": hex(start + 4 * 13), "stores": [hex(start + 4 * 4)]}]}}
    frame = [PUSH, addi(29, SP, 0), mov(19, 1), At("v", ldur(8, 19, -8)), str_(8, 29, 16), *size_block(19),
             bl("v8helper"), ldr(21, 29, 16), At("s", ldr(9, 21, 8)), mov(1, 19), site(blr(9), "blr", KEPT_IN_FRAME), RET]
    made("v8-frame-pointer-given-back", "the table is read from the frame again",
         leaf(PUSH, addi(29, SP, 16), bl("stub.ext"), POP), probe=frame)
    # §5.3 (d): a reload is listed on any path, and also when a constant is added to what was reloaded.
    def through_the_frame(name, why, *behind, load):
        kept = {**KEPT["convention"], "kept": [
            {"value": "table", "slot": -16, "load": hex(start + 4 * load), "stores": [hex(start + 4 * 4)]}]}
        case(name, "5.3 kept", why, {"v8helper": leaf(PUSH, addi(29, SP, 16), bl("stub.ext"), POP), "v8probe": [
            PUSH, addi(29, SP, 0), mov(19, 1), At("v", ldur(21, 19, -8)), str_(21, 29, 16), *size_block(19),
            bl("v8helper"), *behind, mov(1, 19), site(blr(9), "blr", {**KEPT, "convention": kept}), RET]}, image=IMAGE)

    through_the_frame("v8-kept-table-with-a-constant-added", "ADD of 8, then a load at 0", ldr(22, 29, 16),
                      addi(22, 22, 8), At("s", ldr(9, 22)), load=13)
    through_the_frame("v8-kept-table-on-one-of-two-paths", "one path reloads the table and one has it in x21",
                      G["cbz"](0, "join"), ldr(21, 29, 16), At("join", NOP), At("s", ldr(9, 21, 8)), load=14)

    # §3, frame addresses that only serve as a base: the stack probe reads x9, also behind a block word.
    def before_a_probe(name, why, row, *words):
        case(name, "3 base", why, {"probe": [
            PUSH, addi(29, SP, 0), At("t", ldr(8, 0)), str_(8, 29, 16), 0x910003E9, 0xCB010135, 0x910002BF, *words,
            adrp(16, "slot.chkstk"), G["ldr_lo"](16, 16, "slot.chkstk"),
            site(G["blr"](16), "blr", {"state": "notSlot", "reason": "importPointer", "symbol": "__chkstk_darwin"}),
            bl("stub.ext"), ldr(23, 29, 16), site(blr(23), "blr", row), RET]}, image="synthetic-functions")

    before_a_probe("v8-probe-reads-a-frame-address-in-x9", "x9 still holds SP at the call: nothing in the frame is safe",
                   G["unknown"]("untracked"))
    before_a_probe("v8-probe-with-its-size-in-x9", "x9 was written again before the call",
                   G["unknown"]("untypedTable", [("t", "slot", 0)]), mov(9, 1))
