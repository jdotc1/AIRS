"""Hand-made cases of two words that stand side by side and need not be one value. Contract §3 *Pairs of loads*
and §5.4. Not registered: cases.py does not load this file yet.

In an async function the compiler keeps values that have nothing to do with one another in neighbouring slots of the
async context: the destroy witness of a value type, and behind it an object. Loaded side by side, the two look like
the function and the context of a function value. The opposite cases hold a real function value.

cases.py is to load this file and pass its own names to `build`. Every case writes over `probe`. The rows are the
rows as they should be. `OPEN` names the cases whose row depends on the words of the rule."""

# ORR X29, X29, #0x1000000000000000: a function that holds it is async (§3).
MARK = 0xB24403BD
# Cases whose stated row hangs on how the rule is worded, and on what. The other cases hold for any wording that
# says: a target and an x20 that an async function loads from its context by two loads, or by one LDP, are no
# function value when the function uses x20 as an object of its own.
OPEN = {
    "loaded-pairs-context-two-single-loads-unused": "x20 has no other reader than the call: is that enough for "
                                                    "two words of the context",
    "loaded-pairs-context-copy-unused": "the same, through a copy of x22",
    "loaded-pairs-context-one-load-of-two-unused": "the same, and whether the rule takes an LDP at all",
    "loaded-pairs-context-closure-retained": "a MOV X0, X20 in front of a retain or release reads x20: today's "
                                             "condition fails, the rule has to let it through",
    "loaded-pairs-context-closure-and-a-later-call": "x20 still holds the word at a later call: today's condition "
                                                     "fails. Compiled true closures of an async function look so",
    "loaded-pairs-context-object-one-load-of-two": "whether the rule takes an LDP at all",
}


def build(G):
    At, site, case = (G[n] for n in ("At", "site", "case"))
    ldr, ldp, mov, movz, addi, subi, str_, bl, blr, adrp, lo = (
        G[n] for n in ("ldr", "ldp", "mov", "movz", "addi", "subi", "str_", "bl", "blr", "adrp", "lo"))
    RET, SP = G["RET"], G["SP"]
    start = G["IMAGES"][G["PLAIN"]].at["probe"]

    def place(index):
        return hex(start + 4 * index)

    def made(name, why, words):
        case(f"loaded-pairs-{name}", "5.4 loaded", why, {"probe": words}, image=G["PLAIN"])

    def no_pair(at, offset):
        """The two words are no function value: §4 then finds a slot of a table that no type names, as it does today
        when the two offsets are 16 apart."""
        return {"state": "unknown", "reason": "untypedTable", "loads": [(at, "slot", offset)]}

    def pair(words, x20, offset=8, target=None, register=None, behind=()):
        """The two words are a function value. `x20`: the name of the load of x20; `offset`: that of its word;
        `target`: the name and offset of the load of the target, when the base has a source; `register`: the
        argument that the base comes from; `behind`: the loads between that argument and the base."""
        at = next(i for i, item in enumerate(words) if isinstance(item, At) and item.name == x20)
        row = {"state": "function", "call": "swift", "context": "x20", "pair": "loaded", "loads": [],
               "contextSource": {"at": place(at), "offset": offset}}
        if register is None:
            return {**row, "contextSourceReason": "baseUnknown"}
        row["contextSource"].update(root="argument", register=register, loads=[o for _, o in behind])
        row["loads"] = [*((name, "load", o) for name, o in behind), (target[0], "slot", target[1])]
        return row

    # ------------------------------------------------------------------ the fault: a witness beside an object

    # What a resume part does first: the two arguments of the witness come from the context too.
    resume = [MARK, ldr(27, 22, 0x28), ldr(28, 22, 0x30)]
    arguments = [mov(0, 27), mov(1, 28)]
    release = [mov(0, 20), bl("stub.retain")]  # the stub stands for any retain or release of the object in x20

    def witness(name, why, loads, offset=0x280, base=(), use=release, after=()):
        words = [*resume, *base, *loads, *use, *arguments, site(blr(21), "blr", no_pair("p", offset)), *after, RET]
        made(name, why, words)

    def two(base):
        """The load of the witness at 0x280 and that of the object at 0x288."""
        return At("p", ldr(21, base, 0x280)), At("q", ldr(20, base, 0x288))

    p, q = two(22)
    witness("witness-object-first", "ldr x20, [x22, #0x288]; ldr x21, [x22, #0x280]", [q, p])
    witness("witness-target-first", "the two loads in the other order", [p, q])
    p, q = two(19)
    witness("witness-copy-object-first", "the base is a copy of x22 in x19", [q, p], base=[mov(19, 22)])
    witness("witness-copy-target-first", "the copy, the other order", [p, q], base=[mov(19, 22)])
    # One LDP: 0x100 is inside its reach.
    both = At("p", ldp(21, 20, 22, 0x100))
    witness("witness-one-load-of-two", "ldp x21, x20, [x22, #0x100]", [both], 0x100)
    witness("witness-copy-one-load-of-two", "the LDP with a copy of x22", [At("p", ldp(21, 20, 19, 0x100))], 0x100,
            base=[mov(19, 22)])
    # The object is used only behind the witness call, as the compiled image of sources/Beside.swift does.
    p, q = two(22)
    witness("witness-object-used-behind", "blr x21; mov x0, x20; bl: x20 is read after the call", [q, p], use=[],
            after=[mov(0, 20), bl("stub.retain")])
    witness("witness-object-field-read", "the object's own field is read through x20", [q, p],
            use=[ldr(8, 20, 0x10), str_(8, 22, 0x38)])

    # ------------------------------------------------------------------ the same words, and they are one value

    def value(name, why, loads, offset=0x288, target=("p", 0x280), base=(), before=(), after=(movz(20),)):
        head = [MARK, *base, *loads, *before]
        words = [*head, site(blr(21), "blr", None), *after, RET]
        words[len(head)] = site(blr(21), "blr", pair(words, "q", offset, target, 22))
        made(name, why, words)

    p, q = two(22)
    value("context-two-single-loads-unused", "x20 is read by nothing but the call and is written again", [q, p])
    value("context-one-load-of-two-unused", "the same by an LDP", [At("q", ldp(21, 20, 22, 0x100))], 0x108, ("q", 0x100))
    value("context-closure-retained", "a retain before and a release behind the call", [q, p],
          base=[], before=[mov(19, 20), mov(0, 20), bl("stub.retain")],
          after=[mov(0, 19), bl("stub.retain"), movz(20)])
    value("context-closure-and-a-later-call", "a later call with x20 as it was", [q, p], after=[bl("recv")])
    p, q = two(19)
    value("context-copy-unused", "the base is a copy of x22", [q, p], base=[mov(19, 22)])

    # ------------------------------------------------------------------ function values that must stay

    # Each of these loads two words out of one object. No load of it is a load of the async context.
    def field(name, why, head, base, register=None, marked=False, behind=()):
        first, second = At("p", ldr(8, base, 0x10)), At("q", ldr(20, base, 0x18))
        words = [*([MARK] if marked else []), *head, first, second, None, movz(20), RET]
        at = words.index(None)
        words[at] = RET
        row = pair(words, "q", 0x18, ("p", 0x10), register, behind)
        words[at] = site(blr(8), "blr", row)
        made(name, why, words)

    field("field-of-an-instance", "a stored closure of a class instance in x0", [], 0, 0)
    field("field-of-self", "a stored closure of self", [mov(19, 20)], 19, 20)
    field("field-of-an-object-from-the-context", "an async function loads the object, then the two words of it",
          [At("object", ldr(19, 22, 0x20))], 19, 22, True, [("object", 0x20)])
    field("box", "out of a box that a call returned", [bl("stub.alloc"), mov(19, 0)], 19)
    field("box-in-an-async-function", "out of a box that the context holds", [At("object", ldr(19, 22, 0x20))], 19, 22,
          True, [("object", 0x20)])
    field("capture-context", "out of the capture context that x20 holds at the start", [mov(19, 20)], 19, 20)

    page = At("page", adrp(9, "rodata"))
    words = [page, lo(9, 9, "rodata"), At("p", ldr(8, 9)), At("q", ldr(20, 9, 8)), None, movz(20), RET]
    words[4] = RET
    row = pair(words, "q")
    words[4] = site(blr(8), "blr", row)
    made("global", "a stored closure of a global", words)

    p, q = At("p", ldp(8, 20, 0, 0x10)), None
    words = [p, RET, movz(20), RET]
    row = pair(words, "p", 0x18, ("p", 0x10), 0)
    words[1] = site(blr(8), "blr", row)
    made("field-by-one-load-of-two", "ldp x8, x20, [x0, #0x10]", words)

    # An object beside the object: the function's own context, loaded by an LDP in the async context.
    p = At("q", ldp(21, 20, 22, 0x1F0))
    words = [MARK, p, mov(0, 20), bl("stub.retain"), None, mov(0, 20), bl("stub.retain"), movz(20), RET]
    words[4] = RET
    row = pair(words, "q", 0x1F8, ("q", 0x1F0), 22)
    words[4] = site(blr(21), "blr", row)
    made("context-object-one-load-of-two", "a function value kept in the context, retained and released", words)
