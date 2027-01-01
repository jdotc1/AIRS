"""§8.9, the stored property an action is read from: hand-made words for each condition, and the
fixture's `Stored` images against their truth."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import swift_view_trees_code as C  # noqa: E402
import swift_view_trees_reference as V  # noqa: E402
from test_swift_view_trees_reference import compare_code  # noqa: E402
import swift_view_trees_sources as S  # noqa: E402

HERE = ROOT / "fixtures" / "swift-view-trees"
BASE, RET, OUTSIDE = 0x1000, 0xD65F03C0, 0x94000400
FIELD = {"a": 4, "run": 5, "maybe": 6, "held": 7, "bound": 8}  # k / 4 of each field: the vector stands at word 2 of 8 bytes
LDP = 0xA9400000 | 5 << 10 | 8 << 5 | 4           # LDP x4, x5, [x8]
ADD = 0x8B000000 | 8 << 16 | 20 << 5 | 8          # ADD x8, x20, x8


def ldrsw(register, base, field):
    return 0xB9800000 | field << 10 | base << 5 | register


def entry(number, kind="struct"):
    function = {"mangled": "yyc", "text": "() -> ()"}
    return {"address": hex(0x9000 + number), "kind": kind, "name": f"M.T{number}", "fieldOffsetVector": 2,
            "fields": [{"name": "a", "type": {"mangled": "Si", "text": "Swift.Int"}},
                       {"name": "run", "type": function},
                       {"name": "maybe", "type": {"mangled": "yycSg", "text": "(() -> ())?"}},
                       {"name": "_held", "type": {"mangled": "7SwiftUI5StateVyyycG", "text": "SwiftUI.State<() -> ()>"}},
                       {"name": "_bound", "type": {"mangled": "7SwiftUI7BindingVyyycG",
                                                   "text": "SwiftUI.Binding<() -> ()>"}}]}


def read(body, kinds=("struct", "struct"), at=None):
    """The record for x4 and x5 at the call of `body`, words that call `a(0)` and `a(1)`, the accessors
    of two types, and end in the call that is asked about."""
    main = []
    for word in body:
        if isinstance(word, tuple):  # ('a', number): BL to an accessor
            word = 0x94000000 | (len(body) + 2 + word[1] - len(main))
        main.append(word)
    call = len(main)
    words = main + [OUTSIDE, RET, RET, RET]
    accessors = [BASE + 4 * (len(body) + 2 + n) for n in range(2)]
    types = [{**entry(n, kind), "accessor": hex(accessors[n])} for n, kind in enumerate(kinds)]
    reader = S.Sources(BASE, words, [BASE, *accessors], types=types)
    return reader.of(BASE + 4 * call, BASE + 4 * call, 4, 5)


def plain(field, accessor=0):
    return [("a", accessor), ldrsw(8, 0, FIELD[field]), ADD, LDP]


class WordTests(unittest.TestCase):
    def assert_source(self, found, type_, field, optional=False):
        source = found.get("source", {})
        self.assertEqual((source.get("type"), source.get("field"), source.get("optional")),
                         (type_, field, optional), found)

    def assert_unknown(self, found, reason):
        self.assertEqual(found, {"sourceUnknown": reason})

    def test_a_field_of_a_struct(self):
        found = read(plain("run"))
        self.assert_source(found, "M.T0", "run")
        self.assertEqual([item.split(":")[0] for item in found["evidence"]], ["metadata", "offset", "field"])
        self.assert_source(read(plain("maybe")), "M.T0", "maybe", True)
        self.assert_source(read(plain("run", 1)), "M.T1", "run")

    def test_a_zero_in_the_error_register(self):
        # MOVZ x21; a call; ADD x9 to the metadata; LDRSW x8, [x9, x21].
        def over(index, constant):
            return read([0xD2800015 | index << 5, OUTSIDE, ("a", 0), 0x91000009 | constant << 10, 0xB8B56928, ADD, LDP])

        offset = 4 * FIELD["run"]
        self.assert_unknown(over(0, offset), "metadataNotProven")
        self.assert_source(over(offset, 0), "M.T0", "run")

    def test_a_tail_of_outlined_code_writes_the_frame(self):
        # The address is kept at sp+16 over a call of a function that ends into one that stores there.
        def over(last):
            main = [0x94000000 | 10, ldrsw(8, 0, FIELD["run"]), ADD, 0xF9000BE8, 0x94000000 | 7, 0xF9400BE8, LDP,
                    OUTSIDE, RET, RET]
            words = main + [RET] + [0xD503201F] * 16 + [0x14000001] + last
            words[4] = 0x94000000 | 11 - 4
            reader = S.Sources(BASE, words, [BASE, BASE + 40, BASE + 44, BASE + 44 + 68],
                               types=[{**entry(0), "accessor": hex(BASE + 40)}])
            return reader.of(BASE + 28, BASE + 28, 4, 5)

        nops = [0xD503201F] * 16
        self.assert_unknown(over([0xF9000BE0, *nops, RET]), "offsetNotFromMetadata")
        self.assert_source(over([0xD10083FF, 0xF9000BE0, 0x910083FF, *nops, RET]), "M.T0", "run")

    def two_paths(self, first, second):
        # CBZ x19 to the second; the first ends with a branch over it to the call.
        return [0xB4000000 | (len(first) + 2) << 5 | 19, *first, 0x14000000 | len(second) + 1, *second]

    def test_paths(self):
        def body(one, two):
            first, second = plain(one[0], one[1]), plain(two[0], two[1])
            words = self.two_paths(first, second)
            return words

        # One field on both paths, by two calls of its accessor: the evidence would name two words.
        self.assert_unknown(read(body(("run", 0), ("run", 0))), "unlikeOnPaths")
        self.assert_unknown(read(body(("run", 0), ("maybe", 0))), "unlikeOnPaths")  # another field
        self.assert_unknown(read(body(("run", 0), ("run", 1))), "unlikeOnPaths")    # another type
        self.assert_unknown(read(self.two_paths(plain("run"), [0xD503201F])), "unlikeOnPaths")

    def test_what_is_not_proven(self):
        self.assert_unknown(read([ldrsw(8, 1, FIELD["run"]), ADD, LDP]), "metadataNotProven")
        self.assert_unknown(read([0xA9400000 | 2 << 15 | 5 << 10 | 20 << 5 | 4]), "offsetNotFromMetadata")
        self.assert_unknown(read([0xD2800004, 0xD2800005]), "notALoad")
        self.assert_unknown(read([("a", 0), ldrsw(8, 0, 9), ADD, LDP]), "notAFunctionField")  # outside
        self.assert_unknown(read(plain("a")), "notAFunctionField")
        self.assert_unknown(read(plain("run"), kinds=("class", "struct")), "notAFunctionField")
        # The context from another place than the eight bytes behind the function.
        self.assert_unknown(read([("a", 0), ldrsw(8, 0, FIELD["run"]), ADD,
                                  0xA9400000 | 1 << 15 | 5 << 10 | 8 << 5 | 4]), "notALoad")

    def test_the_same_facts_on_every_path(self):
        offset = ldrsw(8, 0, FIELD["run"])
        # The paths meet after all is loaded, and change none of it.
        self.assert_source(read([*plain("run"), 0xB4000000 | 2 << 5 | 19, 0xD503201F]), "M.T0", "run")
        # One metadata call, and then two loads of one field.
        shared = [("a", 0), *self.two_paths([offset, ADD, LDP], [offset, ADD, LDP])]
        self.assert_unknown(read(shared), "unlikeOnPaths")
        # One offset load, and another B on the second path.
        other = 0x8B000000 | 8 << 16 | 19 << 5 | 8
        self.assert_unknown(read([("a", 0), offset, *self.two_paths([ADD], [other]), LDP]), "unlikeOnPaths")

    def test_two_bases_in_one_addition(self):
        run, other = ldrsw(8, 0, FIELD["run"]), ldrsw(9, 0, FIELD["maybe"])
        given, inner = 0xAA0103F4, 0x8B000000 | 9 << 16 | 19 << 5 | 20  # MOV x20, x1; ADD x20, x19, x9
        # A nested struct on one path, and an argument on the other: the property is the same.
        self.assert_source(read([("a", 0), *self.two_paths([given], [other, inner]), run, ADD, LDP]), "M.T0", "run")
        # On one path the base is itself an offset, and then neither operand is taken there.
        self.assert_unknown(read([("a", 0), *self.two_paths([given], [ldrsw(20, 0, FIELD["maybe"])]), run, ADD,
                                  LDP]), "unlikeOnPaths")

    def test_an_addition_that_runs_again_names_another_address(self):
        # A loop: the first round loads the function, a later one only the context, of another base.
        words = [("a", 0), ldrsw(10, 0, FIELD["run"]),
                 0x8B000000 | 10 << 16 | 20 << 5 | 8,  # ADD x8, x20, x10
                 0xB5000000 | 2 << 5 | 22,             # CBNZ x22 over the load of the function
                 0xF9400000 | 8 << 5 | 4, 0xF9400000 | 1 << 10 | 8 << 5 | 5,
                 0xAA1503F4,                           # MOV x20, x21
                 0xB5000000 | (-5 & 0x7FFFF) << 5 | 23]
        self.assert_unknown(read(words), "unlikeOnPaths")

    def test_the_operands_of_the_last_addition(self):
        head = [("a", 0), ldrsw(8, 0, FIELD["run"])]
        self.assert_source(read(head + [0x8B000000 | 20 << 16 | 8 << 5 | 8, LDP]), "M.T0", "run")  # o + B
        both = [ldrsw(9, 0, FIELD["maybe"]), 0x8B000000 | 9 << 16 | 8 << 5 | 8, LDP]
        self.assert_unknown(read(head + both), "offsetNotFromMetadata")
        # ADD x8, x8, w20, SXTW widens B and not the offset.
        self.assert_unknown(read(head + [0x8B200000 | 20 << 16 | 6 << 13 | 8 << 5 | 8, LDP]),
                            "offsetNotFromMetadata")

    def test_what_is_not_read(self):
        # An indirect branch anywhere in the function; a call that no path reaches.
        self.assert_unknown(read([0xB4000000 | 2 << 5 | 19, 0xD61F0100, *plain("run")]), "functionNotRead")
        self.assert_unknown(read([RET, *plain("run")]), "functionNotRead")
        # Words that no path reaches, and that do not lead to the call, take nothing from it.
        self.assert_source(read([0x14000003, 0xAA0203E1, RET, *plain("run")]), "M.T0", "run")

    def test_shapes_that_look_like_a_stored_closure(self):
        rest = [ldrsw(8, 0, FIELD["run"]), ADD, LDP]
        # The metadata of another instance of a generic type: a constant address, or a call that is
        # not the accessor of a descriptor. Neither says which type the offset is of.
        self.assert_unknown(read([0x90000000, *rest]), "metadataNotProven")
        self.assert_unknown(read([OUTSIDE, *rest]), "metadataNotProven")
        # A class: its field offset is a word of its own in the image, not in the metadata.
        self.assert_unknown(read([0x90000008, 0xF9400108, ADD, LDP]), "offsetNotFromMetadata")
        self.assert_unknown(read(plain("run"), kinds=("enum", "struct")), "notAFunctionField")
        # A wrapper around a closure: its type names a function type and is none.
        self.assert_unknown(read(plain("held")), "notAFunctionField")
        self.assert_unknown(read(plain("bound")), "notAFunctionField")

    def test_metadata_in_a_frame_cell(self):
        store, load = 0xF90007E0, 0xF94007E0  # STR, LDR x0, [sp, #8]
        head, tail = [0xD10083FF, ("a", 0), store], [load, ldrsw(8, 0, FIELD["run"]), ADD, LDP]
        self.assert_source(read(head + tail), "M.T0", "run")
        # A store into the cell, and a call that is given its address.
        self.assert_unknown(read(head + [0xF90007E1] + tail), "metadataNotProven")
        self.assert_unknown(read(head + [0x910023E0, OUTSIDE] + tail), "metadataNotProven")


class ImageTests(unittest.TestCase):
    # Of the twelve stored actions of the truth, in each build: (rows right by their title, rows
    # with a source and no title). No statement may be wrong. At -Onone the words are spilled to
    # frame cells whose addresses the code forms, and a call forgets those.
    COUNTS = {"onone": (0, 0), "o": (6, 0), "osize": (1, 5), "arm64e": (5, 0)}

    def test_the_stored_images_against_their_truth(self):
        for level in ("onone", "o", "osize", "arm64e"):
            data = (HERE / "images" / f"stored-{level}.macho").read_bytes()
            truth = json.loads((HERE / "truth" / f"stored-{level}.json").read_text())
            stated = {}
            for view in truth["views"]:
                for group in view["groups"]:
                    for element in group["elements"]:
                        action = element.get("action", {})
                        if action.get("form") == "stored":
                            stated[view["type"], element["literals"][0]] = action["type"], action["field"]
            every = {(t, f) for t, f in stated.values()}
            document = V.read_image(data)
            rows = {row["id"]: row for row in document["rows"]}
            right, untitled = set(), 0
            for row in document["rows"]:
                if "source" not in row:
                    continue
                found = row["source"]["type"], row["source"]["field"]
                root = row
                while "parent" in root:
                    root = rows[root["parent"]]
                titles = [one["value"] for one in rows.values()
                          if one.get("parent") == row["id"] and one["kind"] == "literal"]
                if titles:
                    self.assertEqual(found, stated.get((root["type"], titles[0])), (level, row))
                    right.add((root["type"], titles[0]))
                else:  # without its title, it must be a property that this view reads
                    self.assertIn(found, {stated[key] for key in stated if key[0] == root["type"]}, (level, row))
                    untitled += 1
            self.assertEqual((len(right), untitled), self.COUNTS[level], level)


class UnknownWordInACalledFunctionTests(unittest.TestCase):
    def test_no_source_is_followed_across_a_call_of_a_function_that_holds_one(self):
        data = (ROOT / "fixtures" / "swift-view-trees" / "images" / "stored-o.macho").read_bytes()

        def stated(image):
            return {row["id"]: row.get("source") for row in V.read_image(bytes(image))["rows"]}[279]

        made = bytearray(data)
        made[0x17D0:0x17D4] = bytes.fromhex("80fdff97")  # `bl swift_retain` to the 29-word function at 0x100000dd0
        self.assertEqual(stated(made)["field"], "cancel")
        made[0xDF0:0xDF4] = bytes.fromhex("8a0520f8")    # a `bl` of that function to `ldraa x10, [x12]`
        self.assertIsNone(stated(made))


class PlaceTests(unittest.TestCase):
    """§8.8, one row for each place that reaches a shared tail."""

    def only_tails(self, more):
        # Two places branch to a tail block at 4; the block moves x22 to x5 and branches to outside.
        words = [0x94000004, 0x94000003, *more, *[0xD503201F] * (2 - len(more)), 0xAA1603E5, 0x14000400]
        code = C.Code.__new__(C.Code)
        code.flow = C.D.Flow(BASE, words, [BASE, BASE + 16])
        code.starts = [BASE, BASE + 16]
        code.known = set(code.starts)
        tail, call = BASE + 16, BASE + 20
        code.chains = {(BASE + 4 * place, call): [(tail, call)] for place in (0, 1)}
        return code, code.only_tails(), call

    def test_the_tail_of_recorded_places_only(self):
        code, tails, call = self.only_tails([])
        self.assertEqual(tails, {call})
        self.assertEqual(code.moved(code.chains[BASE, call]), {5: 22})

    def test_a_tail_that_writes_memory(self):
        for word, stores in ((0xAA1603E5, False), (0xF9000825, True), (0xA9010825, True), (0xF9400825, False)):
            code, _, call = self.only_tails([])  # MOV x5, x22; STR x5, [x1, #16]; STP; LDR
            code.flow = C.D.Flow(BASE, [0x94000004, 0x94000003, 0xD503201F, 0xD503201F, word, 0x14000400],
                                 [BASE, BASE + 16])
            self.assertEqual(code.stores(code.chains[BASE, call]), stores, hex(word))

    def test_another_reference_keeps_the_row_of_the_tail(self):
        self.assertEqual(self.only_tails([0xB4000000 | 2 << 5])[1], set())  # CBZ x0 to the tail
        self.assertEqual(self.only_tails([0x10000000 | 2 << 5])[1], set())  # ADR x0 of the tail

    def test_the_images_with_shared_tails(self):
        # (rows, rows with a function, actions of the source found)
        for name, expected in {"kept-osize": (12, 12, 10), "paths-osize": (10, 8, 7)}.items():
            data = (HERE / "images" / f"{name}.macho").read_bytes()
            document = V.read_image(data)
            rows = [row for row in document["rows"] if row["kind"] in ("action", "closure")]
            compared = compare_code(name, document)
            self.assertEqual(compared["wrong"], [], name)
            self.assertEqual((len(rows), sum("function" in row for row in rows), compared["found"]), expected, name)


class AddressesThatMoveTests(unittest.TestCase):
    """§8.5: these flows keep no address of the frame without its number."""

    def test_a_meet_of_two_that_differ_goes_below_every_slot(self):
        D, seen = S.L.D, []
        follow = D.Flow.follow
        D.Flow.follow = lambda *args, **options: seen.append(D.KEEPS)
        try:
            S.L.ConstantFlow.follow(object.__new__(S.SourceFlow), 0)
            D.KEEPS = False
            for mine in ({9: ('s', 32)}, {9: ('x?', False)}):
                held = S.State(dict(mine), {}, 32)
                held.meet(S.State({9: ('s', 48)}, {}, 48))
                self.assertEqual(held.low, D.BELOW)
                self.assertNotIn(D.MAYBE, held.regs.values())
        finally:
            D.Flow.follow, D.KEEPS = follow, True
        self.assertEqual(seen, [False])


if __name__ == "__main__":
    unittest.main()
