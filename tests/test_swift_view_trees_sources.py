"""§8.9, the stored property an action is read from: hand-made words for each condition, and the
fixture's `Stored` images against their truth."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import swift_view_trees_reference as V  # noqa: E402
import swift_view_trees_sources as S  # noqa: E402

HERE = ROOT / "fixtures" / "swift-view-trees"
BASE, RET, OUTSIDE = 0x1000, 0xD65F03C0, 0x94000400
FIELD = {"a": 4, "run": 5, "maybe": 6}  # k / 4 of each field: the vector stands at word 2 of 8 bytes
LDP = 0xA9400000 | 5 << 10 | 8 << 5 | 4           # LDP x4, x5, [x8]
ADD = 0x8B000000 | 8 << 16 | 20 << 5 | 8          # ADD x8, x20, x8


def ldrsw(register, base, field):
    return 0xB9800000 | field << 10 | base << 5 | register


def entry(number, kind="struct"):
    function = {"mangled": "yyc", "text": "() -> ()"}
    return {"address": hex(0x9000 + number), "kind": kind, "name": f"M.T{number}", "fieldOffsetVector": 2,
            "fields": [{"name": "a", "type": {"mangled": "Si", "text": "Swift.Int"}},
                       {"name": "run", "type": function},
                       {"name": "maybe", "type": {"mangled": "yycSg", "text": "(() -> ())?"}}]}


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
    return reader.of(BASE + 4 * call, 4, 5)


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

    def two_paths(self, first, second):
        # CBZ x19 to the second; the first ends with a branch over it to the call.
        return [0xB4000000 | (len(first) + 2) << 5 | 19, *first, 0x14000000 | len(second) + 1, *second]

    def test_paths(self):
        def body(one, two):
            first, second = plain(one[0], one[1]), plain(two[0], two[1])
            words = self.two_paths(first, second)
            return words

        self.assert_source(read(body(("run", 0), ("run", 0))), "M.T0", "run")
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
    COUNTS = {"onone": (0, 0), "o": (6, 0), "osize": (1, 2), "arm64e": (5, 0)}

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
            document = V.read_image(data, sources=True)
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
            self.assertNotIn("source", json.dumps(V.read_image(data)["rows"]), level)  # the switch


if __name__ == "__main__":
    unittest.main()
