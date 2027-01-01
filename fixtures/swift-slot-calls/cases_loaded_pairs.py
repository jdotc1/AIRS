"""Hand-made cases of two words that stand side by side and need not be one value: §5.4, *Kept memory*.

In an async function the compiler keeps values that have nothing to do with one another in neighbouring slots of the
async context: the destroy witness of a value type, and behind it an object. Loaded side by side, the two look like
the function and the context of a function value. A coroutine does the same in its frame, and any function in its
stack frame. There a loaded pair counts only when x20 is set for the call; out of other memory it counts as before,
and `contextAlsoRead` says when x20 is not set.

cases.py loads this file and passes its own names to `build`. Every case writes over `probe`."""

# ORR X29, X29, #0x1000000000000000: a function that holds it is async (§3).
MARK = 0xB24403BD


def build(G):
    At, site, case = (G[n] for n in ("At", "site", "case"))
    ldr, ldp, mov, movz, add, addi, subi, str_, bl, blr, b, cbz, adr, adrp, lo = (
        G[n] for n in ("ldr", "ldp", "mov", "movz", "add", "addi", "subi", "str_", "bl", "blr", "b", "cbz", "adr",
                       "adrp", "lo"))
    RET, SP = G["RET"], G["SP"]
    start = G["IMAGES"][G["PLAIN"]].at["probe"]

    def place(index):
        return hex(start + 4 * index)

    def made(name, why, words, edits=(), **others):
        case(f"loaded-pairs-{name}", "5.4 kept memory", why, {"probe": words, **others}, edits, image=G["PLAIN"])

    def no_pair(at, offset):
        """The two words are no function value: §4 then finds a slot of a table that no type names, as it does today
        when the two offsets are 16 apart."""
        return {"state": "unknown", "reason": "untypedTable", "loads": [(at, "slot", offset)]}

    def pair(words, x20, offset=8, target=None, register=None, behind=(), also=False):
        """The two words are a function value. `x20`: the name of the load of x20; `offset`: that of its word;
        `target`: the name and offset of the load of the target, when the base has a source; `register`: the
        argument that the base comes from; `behind`: the loads between that argument and the base; `also`: the
        function reads x20 otherwise."""
        at = next(i for i, item in enumerate(words) if isinstance(item, At) and item.name == x20)
        row = {"state": "function", "call": "swift", "context": "x20", "pair": "loaded", "loads": [],
               "contextSource": {"at": place(at), "offset": offset}}
        if also:
            row["contextAlsoRead"] = True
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

    # ------------------------------------------------------------------ the same words in the context, one value

    # A function value that the context keeps is one only where nothing but the call reads x20.
    def value(name, why, loads, offset=0x288, target=("p", 0x280), base=()):
        words = [MARK, *base, *loads, None, movz(20), RET]
        at = words.index(None)
        words[at] = RET
        words[at] = site(blr(21), "blr", pair(words, "q", offset, target, 22))
        made(name, why, words)

    # With another reader of x20 the row is as open as it was before v17.
    def open_(name, why, loads, offset=0x280, base=(), before=(), after=(movz(20),), **others):
        words = [MARK, *base, *loads, *before, site(blr(21), "blr", no_pair("p", offset)), *after, RET]
        made(name, why, words, **others)

    p, q = two(22)
    value("context-two-single-loads-unused", "x20 is read by nothing but the call and is written again", [q, p])
    value("context-one-load-of-two-unused", "the same by an LDP", [At("q", ldp(21, 20, 22, 0x100))], 0x108,
          ("q", 0x100))
    p, q = two(19)
    value("context-copy-unused", "the base is a copy of x22", [q, p], base=[mov(19, 22)])
    p, q = two(22)
    open_("context-closure-retained", "a retain before and a release behind: both read x20 by a move", [q, p],
          before=[mov(19, 20), mov(0, 20), bl("stub.retain")], after=[mov(0, 19), bl("stub.retain"), movz(20)])
    open_("context-closure-and-a-later-call", "a later call takes x20 as it is", [q, p], after=[bl("jumper")],
          jumper=[mov(0, 20), RET])
    open_("context-object-one-load-of-two", "a function value kept in the context, retained and released",
          [At("p", ldp(21, 20, 22, 0x1F0))], 0x1F0, before=[mov(0, 20), bl("stub.retain")],
          after=[mov(0, 20), bl("stub.retain"), movz(20)])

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


    # ------------------------------------------------------------------ contextAlsoRead

    # Out of other memory the pair needs no more, and the row says that the function reads x20 otherwise.
    p, q = At("p", ldr(21, 0, 0x10)), At("q", ldr(20, 0, 0x18))
    words = [p, q, mov(0, 20), bl("stub.retain"), None, RET]
    words[4] = RET
    row = pair(words, "q", 0x18, ("p", 0x10), 0, also=True)
    words[4] = site(blr(21), "blr", row)
    made("field-that-is-also-read", "a stored closure of an instance, retained before the call", words)

    # ------------------------------------------------------------------ clause 2

    p, q = At("p", ldr(21, 22, 0x280)), At("q", ldr(20, 22, 0x288))
    made("witness-through-x22-in-no-async-function", "clause 2: the base is built on arg(x22)",
         [q, p, mov(0, 20), bl("stub.retain"), site(blr(21), "blr", no_pair("p", 0x280)), RET])

    # ------------------------------------------------------------------ clause 3, the rest of a coroutine

    # `jumper` gives the address of `probe`, or only calls it.
    given, called = {"jumper": [adr(0, "probe"), RET]}, {"jumper": [bl("probe"), RET]}

    def frame(name, why, head, others, row):
        """`ldp x21, x20, [x19, #16]` behind `head`, and x20 read by a retain; `row`: of the words."""
        words = [*head, At("p", ldp(21, 20, 19, 0x10)), mov(0, 20), bl("stub.retain"), None, RET]
        at = words.index(None)
        words[at] = RET
        stated = row(words) if callable(row) else row
        words[at] = site(blr(21), "blr", stated)
        made(name, why, words, **others)

    def slot(*behind):
        """No pair: a slot of a table that no type names."""
        return {"state": "unknown", "reason": "untypedTable",
                "loads": [*((name, "load", o) for name, o in behind), ("p", "slot", 0x10)]}

    # No pair of two words out of kept memory that a row states a refusal for: x20 is not set, by the load at p.
    words_apart = {"state": "unknown", "reason": "untracked", "refusal": {"by": "contextNotSet", "at": "p"}}

    def stated(register, behind=()):
        return lambda words: pair(words, "p", 0x18, ("p", 0x10), register, behind, also=True)

    through_x0 = [At("frame", ldr(19, 0))]
    frame("coroutine-frame-through-x0", "code gives the address of the function; the frame is what [x0] leads to",
          through_x0, given, slot(("frame", 0)))
    frame("frame-through-x0-where-only-calls-lead", "the same words in a function that a direct call reaches",
          through_x0, called, stated(0, [("frame", 0)]))
    frame("coroutine-frame-in-x0", "x0 is the buffer itself", [mov(19, 0)], given, slot())
    frame("coroutine-base-nothing-known", "the base is a sum of two arguments", [add(19, 0, 1)], given,
          words_apart)
    # The innermost term of the base is a word: load(word(p, 0), 0).
    frame("coroutine-base-behind-a-word", "a load out of a word that a sum of arguments leads to",
          [add(9, 0, 1), At("word", ldr(10, 9)), At("frame", ldr(19, 10))], given, slot(("frame", 0)))
    frame("coroutine-base-from-another-argument", "a frame through x1 is none that a coroutine is given",
          [At("frame", ldr(19, 1))], given, stated(1, [("frame", 0)]))

    # ------------------------------------------------------------------ clause 4

    # Two ways come with two addresses of the frame: the flow keeps that x19 holds one and loses its number.
    head = [subi(SP, SP, 64), cbz(2, "low"), addi(19, SP, 16), b("join"), At("low", addi(19, SP, 32))]
    made("frame-address-without-its-number", "x19 is one of two addresses of the frame",
         [*head, At("join", mov(9, 9)), At("p", ldp(21, 20, 19)), mov(0, 20), bl("stub.retain"),
          site(blr(21), "blr", words_apart), addi(SP, SP, 64), RET])

    # ------------------------------------------------------------------ an `either` with a loaded arm

    # x21 and x20 are selected together from two loaded pairs. CMP x2, #0 and two CSEL of one condition.
    compare, choose = 0xF100005F, [0x9A8A0115, 0x9A8B0134]  # csel x21, x8, x10; csel x20, x9, x11
    open_set = {"state": "function", "call": "swift", "context": "x20", "pair": "loaded", "loads": [],
                "contextSourceReason": "twoSources", "closed": False, "targets": [],
                "openReason": "candidateUnknown", "refusal": {"by": "candidateUnknown"}}
    objects = [At("a", ldp(8, 9, 0, 0x10)), At("c", ldp(10, 11, 1, 0x10))]
    made("either-of-two-loaded-pairs", "both arms are out of objects: x20 read otherwise is said in the row",
         [*objects, compare, *choose, mov(0, 20), bl("stub.retain"),
          site(blr(21), "blr", {**open_set, "contextAlsoRead": True}), RET])
    kept = [At("a", ldp(8, 9, 0, 0x10)), At("c", ldp(10, 11, 22, 0x100))]
    made("either-with-an-arm-out-of-the-context", "one arm is out of kept memory and x20 is read: no pair",
         [*kept, compare, choose[0], At("choose", choose[1]), mov(0, 20), bl("stub.retain"),
          site(blr(21), "blr", {"state": "unknown", "reason": "untracked",
                                "refusal": {"by": "contextNotSet", "at": "choose"}}), RET])
    made("either-with-an-arm-out-of-the-context-unused", "the same, and only the call reads x20",
         [*kept, compare, *choose, site(blr(21), "blr", open_set), movz(20), RET])

    # ------------------------------------------------------------------ the other ways into kept memory

    # ADD x19, SP, and the like are not among the words of cases.py.
    and_x29, and_x3 = 0x8A0203B3, 0x8A020073  # AND X19, X29, X2 and AND X19, X3, X2
    csel_x22, csel_x2 = 0x9A960033, 0x9A820033  # CSEL X19, X1, X22, EQ and CSEL X19, X1, X2, EQ

    def read_twice(name, why, head, rn, others, row, offset=0x10, edits=()):
        """`head`, then `ldp x21, x20, [x<rn>, #offset]`, a retain that reads x20, and the call through x21."""
        words = [*head, At("p", ldp(21, 20, rn, offset)), mov(0, 20), bl("stub.retain"), None, RET]
        at = words.index(None)
        words[at] = RET
        stated = row(words) if callable(row) else row
        words[at] = site(blr(21), "blr", stated)
        made(name, why, words, edits, **others)

    def unsourced(words):
        """A function whose base no source is stated for."""
        return pair(words, "p", 0x18, ("p", 0x10), also=True)

    def kept(register=None, behind=()):
        """A function: out of memory that keeps no values of a function."""
        return lambda words: pair(words, "p", 0x18, ("p", 0x10), register, behind, also=True)

    # clause 1: a B from a function that keeps an async context.
    read_twice("branched-to-from-an-async-function", "clause 1: the function goes on in an async one",
               [], 1, {"jumper": [MARK, b("probe")]}, slot())
    read_twice("branched-to-from-a-plain-function", "the same words behind a function that is not async",
               [], 1, {"jumper": [b("probe")]}, kept(1))

    # clause 2: the innermost term.
    read_twice("object-kept-behind-x22", "clause 2: the base is a load out of memory that x22 leads to",
               [At("o", ldr(19, 22, 0x20))], 19, {}, slot(("o", 0x20)))
    read_twice("object-behind-an-argument", "the same behind x1", [At("o", ldr(19, 1, 0x20))], 19, {},
               kept(1, [("o", 0x20)]))
    read_twice("either-with-an-arm-on-x22", "one arm of the base is arg(x22)", [compare, csel_x22], 19, {},
               words_apart)
    read_twice("either-of-two-arguments", "neither arm is x22", [compare, csel_x2], 19, {}, unsourced)

    # clause 3: a B carries the rest on, with the buffer still in x0.
    gives = {"recv": [adr(0, "jumper"), RET]}
    read_twice("rest-that-others-branch-to", "clause 3: a rest branches here with its buffer in x0",
               through_x0, 19, {**gives, "jumper": [b("probe")]}, slot(("frame", 0)))
    read_twice("branch-with-another-x0", "the branch holds another word in x0: no rest goes on here",
               through_x0, 19, {**gives, "jumper": [mov(0, 1), b("probe")]}, kept(0, [("frame", 0)]))

    # clause 3: only code gives the address of a rest. A table names a first part, never a rest.
    image = G["IMAGES"][G["PLAIN"]]
    read_twice("named-by-data-only", "clause 3: a pointer slot names the function, no code gives its address",
               [], 0, {}, kept(0), edits=[image.rebase("spare", "probe")])
    read_twice("named-by-data-and-given-by-code", "the same, and a third function gives its address",
               [], 0, {"recv": [adr(0, "probe"), RET]}, slot(), edits=[image.rebase("spare", "probe")])
    read_twice("branched-to-from-a-function-that-data-names", "a B from a function that is no rest carries none on",
               [], 0, {"jumper": [b("probe")]}, kept(0), edits=[image.rebase("spare", "jumper")])

    # clause 4: nothing is known of a base that a word made from x29, and that word is no load.
    read_twice("base-made-from-x29", "clause 4: nothing is known of x19, which AND made from x29",
               [addi(29, SP, 0), and_x29], 19, {}, words_apart)
    read_twice("base-made-from-no-frame", "the same from x3", [addi(29, SP, 0), and_x3], 19, {}, unsourced)
    def out_of_a_word(words):
        """The base is the word that the frame kept."""
        at = {item.name: i for i, item in enumerate(words) if isinstance(item, At)}
        return {"state": "function", "call": "swift", "context": "x20", "pair": "loaded", "contextAlsoRead": True,
                "contextSource": {"at": place(at["p"]), "offset": 24, "root": "word", "address": place(at["spilled"]),
                                  "index": 0, "loads": []}}

    read_twice("base-reloaded-from-the-frame", "a pointer that a load brings back is no address of the frame",
               [subi(SP, SP, 64), add(9, 1, 2), str_(9, SP, 8), At("spilled", ldr(19, SP, 8))], 19, {},
               out_of_a_word)

    # clause 5: a register that no word wrote.
    read_twice("register-that-no-word-writes", "clause 5: x19 is what the caller left", [], 19, {}, words_apart)
    read_twice("register-behind-a-call", "a BL writes x30 only", [bl("stub.retain")], 19, {}, words_apart)
    read_twice("register-written-first", "a MOV writes x19 on every way", [mov(19, 1)], 19, {}, kept(1))
    read_twice("register-of-the-arguments", "x8 is none that an outlined function works on", [], 8, {}, unsourced)

    read_twice("constant-as-base", "clause 4: nothing is known of a constant, which MOV made from x29",
               [movz(29, 5), mov(23, 29)], 23, {}, words_apart)
    zero_base = [ldr(20, 23, 0x10), At("p", ldr(21, 23, 8)), site(blr(21), "blr", no_pair("p", 8)), RET]
    made("zero-as-base", "clause 4: zero is a number, of which nothing is known", [movz(29), mov(23, 29), *zero_base])
    made("coroutine-base-is-zero", "clause 3: the same of a function that can be the rest of a coroutine",
         [movz(23), *zero_base], recv=[adr(0, "probe"), RET])

    # ------------------------------------------------------------------ the base belongs to the walk

    # probe calls a function that it walks through, and that loads both words through x0, twice.
    moved = hex(G["IMAGES"][G["PLAIN"]].at["sh.move"])

    def walked(name, why, first, second, row):
        """`first` and `second`: what stands before each of the two calls; the site is behind the first."""
        made(f"walked-{name}", why,
             [*first, bl("sh.move"), mov(21, 8), mov(0, 20), bl("stub.retain"), site(blr(21), "blr", row),
              *second, bl("sh.move"), RET],
             **{"sh.move": [ldp(8, 20, 0, 0x10), RET]})

    of_word = {"state": "function", "call": "swift", "context": "x20", "pair": "loaded", "contextAlsoRead": True,
               "contextSource": {"at": moved, "offset": 24}, "contextSourceReason": "baseUnknown", "loads": []}
    of_argument = {"state": "function", "call": "swift", "context": "x20", "pair": "loaded",
                   "contextAlsoRead": True,
                   "contextSource": {"at": moved, "offset": 24, "root": "argument", "register": 1, "loads": []},
                   "loads": [("sh.move", "slot", 0x10)]}
    walked("over-x22-then-another", "clause 2 holds for the walk that leads to the site",
           [mov(0, 22)], [mov(0, 26)], no_pair("sh.move", 0x10))
    walked("over-x1-then-x22", "the later walk over x22 says nothing of the site", [mov(0, 1)], [mov(0, 22)],
           of_argument)
    walked("over-x22-elsewhere", "words: the walk over x22 leads elsewhere, the one to the site over a sum",
           [mov(0, 22), bl("sh.move"), add(0, 1, 2)], [], of_word)
    walked("over-a-sum-then-x22", "words: the base of the walk to the site is nothing known", [add(0, 1, 2)],
           [mov(0, 22)], of_word)
    # The walk's base is one of two addresses of the frame, and a branch stands between the walk and the site.
    made("walked-over-a-frame-address-without-its-number", "clause 4, of the base on the walk",
         [subi(SP, SP, 64), cbz(2, "low"), addi(0, SP, 16), b("join"), At("low", addi(0, SP, 32)),
          At("join", bl("sh.move")), mov(21, 8), cbz(3, "on"), At("on", mov(0, 20)), bl("stub.retain"),
          site(blr(21), "blr", {"state": "unknown", "reason": "untracked",
                                "refusal": {"by": "contextNotSet"}}),
          addi(SP, SP, 64), RET],
         **{"sh.move": [ldp(8, 20, 0, 0x10), RET]})
