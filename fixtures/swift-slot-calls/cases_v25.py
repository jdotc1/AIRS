"""Hand-made cases of version 25 of the slot calls: how every authenticated call is signed, the key `signed`.
Contract §8.2.

cases.py is to load this file and pass its own names to `build`, with the reader of version 25, which also gives
`document` the count `signed`: by `key` and then by `form`, over the rows that have the key. The cases have an arm64e
image of their own, `synthetic-signed`, whose functions only return until a case writes over one. Apart from `signed`
every row here is the row of version 24.

The target of most branches is `x9`, which no function receives: the row is `unknown`, and `signed` is all that
the words say."""
import struct

IMAGE = "synthetic-signed"
BOUND = "_lib_signed"
STUBS = {"retain": "_swift_retain"}


def build(G):
    At, site, case, unknown = (G[n] for n in ("At", "site", "case", "unknown"))
    adrp, lo, mov, movz, movk48, addi, subi, str_, ldr, ldr_pre, ldp, bl, blr, br, b, cbz = (
        G[n] for n in ("adrp", "lo", "mov", "movz", "movk48", "addi", "subi", "str_", "ldr", "ldr_pre", "ldp", "bl",
                       "blr", "br", "b", "cbz"))
    blraa, blrab, blraaz, blrabz, braa, braaz, signing = (
        G[n] for n in ("blraa", "blrab", "blraaz", "blrabz", "braa", "braaz", "signing"))
    RET, XZR, SP, encoded, uleb, B = (G[n] for n in ("RET", "XZR", "SP", "encoded", "uleb", "B"))
    images = G["IMAGES"]
    ORDER = ["sg", "sh"]
    G["SIZES"].update(sg=72, sh=2)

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
        for name, symbol in {**STUBS, "bound": BOUND}.items():
            got.label(f"slot.{name}").bind(symbol)
        return image

    class Signed(G["Assembled"]):
        order, bodies, outside = ORDER, {}, 0

        def __init__(self):
            first = layout({}).build()
            built = layout(first.addresses).build()
            assert built.addresses == first.addresses
            self.at, data = built.addresses, bytearray(built.data)
            self.data = data
            struct.pack_into("<I", data, 8, 2)  # arm64e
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

    images[IMAGE] = Signed()
    here = images[IMAGE].at

    # ------------------------------------------------------------------ what a row says

    def said(key="IA", constant=None, address=None, why=None, root=None, offset=0, loads=(), **source):
        """`signed`. `root` and `source` are the address of `addressFrom`."""
        found = {"key": key, "constant": constant, "address": address}
        if why:
            found["constantReason"] = why
        if root:
            found["addressFrom"] = {"offset": offset, "root": root, **source, "loads": list(loads)}
        return found

    zero = said(constant=0, address=False)
    untracked = said(why="untracked")

    def nothing(signed=None, **keys):
        """The row of a branch to x9 and its like: nothing is known of the target."""
        if signed:
            keys["signed"] = signed
        return unknown("untracked", refusal={"by": "targetUnknown"}, **keys)

    def call(signed, register=17, **keys):
        return site(blraa(9, register), "blraa", nothing(signed, **keys))

    def made(name, why, words, rule="8.2"):
        case(f"v25-{name}", rule, why, {"sg": words}, image=IMAGE)

    def movk16(d, k):
        return 0xF2A00000 | k << 5 | d  # MOVK Xd, #k, LSL #16

    def pacga(d, n, m):
        return 0x9AC03000 | m << 16 | n << 5 | d

    def xpaci(d):
        return 0xDAC143E0 | d

    K, OTHER = 0x489B, 0x2E3F  # constants as the compiler writes them
    constant = said(constant=K, address=False)
    frame = (subi(SP, SP, 16), addi(SP, SP, 16))

    # ------------------------------------------------------------------ zero and a constant alone

    made("zero-modifier", "the Z words of both keys: the word says all",
         [site(blraaz(9), "blraaz", nothing(zero)),
          site(blrabz(9), "blrabz", nothing(said("IB", 0, False)))])
    made("register-that-holds-zero", "MOVZ of 0 and a move from XZR: the same modifier as the Z words",
         [movz(17), call(zero), mov(10, XZR), site(blrab(9, 10), "blrab", nothing(said("IB", 0, False)))])
    made("constant-alone", "the modifier of a function value", [movz(17, K), call(constant)])
    made("constant-over-a-call", "x19 keeps it, x10 does not",
         [movz(19, K), movz(10, K), bl("stub.retain"), call(constant, 19), call(untracked, 10)])
    made("constant-loaded-back-from-the-frame", "a store of the register carries the stamp",
         [frame[0], movz(17, K), str_(17, SP, 8), mov(17, XZR), bl("stub.retain"), ldr(17, SP, 8), call(constant),
          frame[1]])
    made("equal-constants-meet", "two paths, one constant",
         [cbz(1, "other"), movz(17, K), b("join"), At("other", movz(17, K)), At("join", call(constant))])
    made("different-constants-meet", "each path has a constant and no address",
         [cbz(1, "other"), movz(17, K), b("join"), At("other", movz(17, OTHER)),
          At("join", call(said(address=False, why="differs")))])
    made("constant-and-nothing-meet", "one path leaves x17 as the function got it",
         [cbz(1, "join"), movz(17, K), At("join", call(untracked))])

    # ------------------------------------------------------------------ an address alone

    slot = here["slot.bound"]
    bound = {"key": "IA", "constant": 0, "address": True,
             "addressFrom": {"offset": 0, "root": "address", "address": hex(slot), "loads": []}}
    symbol = BOUND[1:]
    taken = [adrp(17, "slot.bound"), lo(17, 17, "slot.bound"), ldr(16, 17)]
    made("address-of-a-bound-slot", "a signed import pointer: the address of its slot and no constant",
         [*taken, site(blraa(16, 17), "blraa",
                       {"state": "notSlot", "reason": "importPointer", "symbol": symbol, "signed": bound})])

    def untyped(signed, loads, **keys):
        return {"state": "unknown", "reason": "untypedTable", "loads": loads, "signed": signed, **keys}

    def at_argument(offset, loads=()):
        return said(constant=0, address=True, root="argument", register=0, offset=offset, loads=loads)

    made("place-that-the-target-was-loaded-from", "an argument as the modifier of the word it points at",
         [At("from", ldr(8, 0)),
          site(blraa(8, 0), "blraa", untyped(at_argument(0), [("from", "slot", 0)]))])
    made("address-that-a-load-writes-back", "the base of a pre-indexed load is the address of what was loaded",
         [At("from", ldr_pre(8, 0, 16)),
          site(blraa(8, 0), "blraa", untyped(at_argument(16), [("from", "slot", 16)]))])

    # ------------------------------------------------------------------ an address with a constant

    def blended(offset, loads=()):
        return said(constant=K, address=True, root="argument", register=0, offset=offset, loads=loads)

    made("constant-blended-into-an-address", "the form of a vtable call; `discriminator` stays beside it",
         [At("isa", ldr(9, 0)), At("slot", ldr(8, 9, 88)), addi(17, 9, 88), movk48(17, K),
          site(blraa(8, 17), "blraa",
               untyped(blended(88, [0]), [("isa", "load", 0), ("slot", "slot", 88)], discriminator=K))])
    made("constant-blended-into-what-is-not-known", "MOVK of the high bits over a register with no term",
         [mov(17, 10), movk48(17, K), call(said(constant=K, address=True))])
    made("blends-on-two-addresses-meet", "the constant is one, the address is not",
         [cbz(1, "other"), addi(17, 0, 8), movk48(17, K), b("join"), At("other", addi(17, 0, 16)), movk48(17, K),
          At("join", call(said(constant=K, address=True)))])
    made("two-constants-blended-meet", "an address on each path, two constants",
         [cbz(1, "other"), addi(17, 0, 8), movk48(17, K), b("join"), At("other", addi(17, 0, 8)), movk48(17, OTHER),
          At("join", call(said(address=True, why="differs")))])

    # ------------------------------------------------------------------ what is no modifier

    made("movk-of-lower-bits", "no blend, and no constant alone either",
         [movz(17, 1), movk16(17, 2), call(untracked)])
    made("constant-in-the-high-bits-of-a-constant", "nothing is blended with an address",
         [movz(17, 7), movk48(17, K), call(untracked)])
    made("pacga-makes-no-modifier", "its result is a code of a pointer, no address and no constant",
         [movz(17, K), pacga(17, 1, 2), call(untracked)])
    made("argument-and-loaded-word", "either can be an address or a finished modifier",
         [site(blraa(9, 1), "blraa", nothing(untracked)), ldr(17, 0, 8), call(untracked)])

    # ------------------------------------------------------------------ §5.4, a function value

    load = here["sg"]
    made("function-value-with-a-constant", "a pair from a context, called with the constant of its kind",
         [At("pair", ldp(8, 20, 0)), movz(17, K),
          site(blraa(8, 17), "blraa",
               {"state": "function", "pair": "loaded", "call": "swift", "context": "x20",
                "contextSource": {"at": hex(load), "offset": 8, "root": "argument", "register": 0, "loads": []},
                "loads": [("pair", "slot", 0)], "signed": constant})], rule="5.4, 8.2")

    # ------------------------------------------------------------------ plain branches: signatures

    def plain(word, signed=None):
        return site(word, "blr", nothing(signed))

    made("authenticated-in-front-of-a-blr", "AUTIA with a constant, and AUTIZB moved to another register",
         [movz(17, K), signing(4, 9, 17), plain(blr(9), constant),
          signing(5, 11), mov(19, 11), plain(blr(19), said("IB", 0, False))])
    made("authenticated-in-front-of-a-br", "a tail call to a bound slot: the mark states the address",
         [*taken, signing(4, 16, 17),
          site(br(16), "br", {"state": "notSlot", "reason": "importPointer", "symbol": symbol, "tailCall": True,
                              "signed": bound})])
    made("no-signature", "no AUT, XPACI behind one, a data key, and PAC behind one",
         [plain(blr(9)),
          movz(17, K), signing(4, 10, 17), xpaci(10), plain(blr(10)),
          movz(17, K), signing(6, 11, 17), plain(blr(11)),
          movz(17, K), signing(4, 12, 17), signing(0, 12, 17), plain(blr(12))])
    made("signatures-that-meet", "one key and two constants, then two keys",
         [cbz(1, "other"), movz(17, K), signing(4, 9, 17), b("join"), At("other", movz(17, OTHER)),
          signing(4, 9, 17), At("join", plain(blr(9), said(address=False, why="differs"))),
          cbz(2, "second"), signing(4, 10), b("end"), At("second", signing(5, 10)), At("end", plain(blr(10)))])

    # ------------------------------------------------------------------ a function with another entry

    def entered(signed):
        return {"state": "unknown", "reason": "otherEntry", "signed": signed}

    made("other-entry", "a jump that nothing proves: only the Z word still states its modifier",
         [movz(17, K), site(braa(9, 17), "braa", entered(said(why="otherEntry"))),
          site(braaz(9), "braaz", entered(zero))], rule="3, 8.2")
