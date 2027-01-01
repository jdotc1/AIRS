"""The rows of the view tree reader against the truth the compiler gives for the same images.

Every row must stand in the truth: a row that does not is wrong. What the truth has and no row states
is missing, and is counted apart. Contract: docs/swift/SWIFT_VIEW_TREES_CONTRACT.md.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import swift_view_trees_reference as V  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
import test_swift_view_trees_captures as CAPTURES  # noqa: E402
import test_swift_view_trees_literals as LITERALS  # noqa: E402

FIXTURES = ROOT / "fixtures" / "swift-view-trees"
NAMES = [f"{stem}-{level}" for stem in ("views", "shelf", "words", "forms", "paths", "kept") for level in ("onone", "o", "osize", "arm64e")]
# The type that stands in a `Body` for a modifier of the sources.
MODIFIERS = {"_PaddingLayout": {"padding"}, "_BackgroundStyleModifier": {"background"},
             "_BackgroundModifier": {"background"}, "_FrameLayout": {"frame"}, "_OpacityEffect": {"opacity"},
             "_OverlayModifier": {"border", "overlay"}, "_AppearanceActionModifier": {"onAppear", "onDisappear"},
             "_EnvironmentKeyTransformModifier": {"disabled"}, "AccessibilityAttachmentModifier": {"accessibilityLabel"}}
# A node that the truth names by the expression that reads or computes the value: its initializer is not here.
VALUES = {"opaque_value_expr", "subscript"}
# Children that an initializer of the sources makes without their being written.
IMPLIED = {("Button", "label"), ("Toggle", "label"), ("Label", "label"), ("Label", "icon")}


# (right, not checked) of the `literal` rows of each build, at -Onone, -O, -Osize and arm64e.
COUNTS = {"views": [(10, 1), (10, 1), (9, 2), (9, 2)], "shelf": [(7, 0), (10, 0), (10, 0), (6, 4)],
          "words": [(9, 0), (8, 0), (8, 0), (8, 0)], "forms": [(15, 2), (18, 2), (13, 1), (13, 7)],
          "paths": [(6, 4), (7, 3), (5, 2), (5, 5)],
          "kept": [(3, 0), (11, 0), (1, 0), (0, 11)]}


def base(text: str) -> str:
    return text.partition("<")[0].rpartition(".")[2]


def method(text: str) -> str | None:
    """The method whose opaque result a type is, from the length-prefixed name in its symbol."""
    found = re.match(r"<<opaque return type of \$s7SwiftUI4ViewPAAE(\d+)", text)
    if not found:
        return None
    return text[found.end():found.end() + int(found.group(1))]


def makes(row: dict, modifier: dict) -> bool:
    """Whether a `modifier` row is what a modifier of the sources puts into the type."""
    name = base(row["type"])
    return (modifier["name"] in MODIFIERS.get(name, set()) or name in modifier.get("types", [])
            or method(row["type"]) == modifier["name"])


def branches(node: dict) -> list[list[dict]]:
    """The leaves of nested conditions, from left to right; an absent `else` is an empty case."""
    lists = [node["then"], node["else"]] if node["kind"] == "if" else node["cases"]
    found = []
    for case in lists:
        if len(case) == 1 and case[0]["kind"] in ("if", "switch"):
            found.extend(branches(case[0]))
        else:
            found.append(case)
    return found


class Compared:
    def __init__(self, document: dict):
        self.children: dict[int, list[dict]] = {}
        for row in document["rows"]:
            if "parent" in row:
                self.children.setdefault(row["parent"], []).append(row)
        self.wrong: list[str] = []
        self.missing: list[str] = []
        self.implied = 0
        self.parameters: dict[str, str] = {}  # a generic parameter of the view: its name in a type

    def under(self, row: dict, *roles: str) -> list[dict]:
        return [child for child in self.children.get(row["id"], []) if child["role"] in roles
                and child["kind"] != "unknown"]

    def opened(self, row: dict) -> bool:
        """Whether an unknown edge says that the row may hold more."""
        return any(child["kind"] == "unknown" and child["role"] == "content"
                   for child in self.children.get(row["id"], []))

    def sequence(self, rows: list[dict], nodes: list[dict], where: str) -> None:
        i = 0
        nodes = list(nodes)
        while i < min(len(rows), len(nodes)):  # a tuple that the source writes: its elements stand in its place
            if nodes[i].get("name") == "TupleView" and base(rows[i]["type"]) not in ("TupleView", "TupleContent"):
                nodes[i:i + 1] = nodes[i].get("children", [])
            else:
                i += 1
        for i, row in enumerate(rows):
            if i < len(nodes):
                self.node(row, nodes[i], f"{where}/{i}")
            else:
                self.wrong.append(f"{where}/{i}: {row['kind']} {row['type']} has no node")
        self.missing.extend(f"{where}: {n.get('name', n['kind'])}" for n in nodes[len(rows):])

    def node(self, row: dict, node: dict, where: str) -> None:
        kind = node["kind"]
        if kind == "either":  # one of two values that the body swaps or assigns
            for one in node["of"]:
                trial = Compared({"rows": []})
                trial.children, trial.parameters = self.children, self.parameters
                trial.node(row, one, where)
                if not trial.wrong:
                    self.missing.extend(trial.missing)
                    return
            self.wrong.append(f"{where}: {row['kind']} {row['type']} stands for neither value")
            return
        if kind in ("if", "switch"):
            if row["kind"] != "choice":
                self.wrong.append(f"{where}: {row['kind']} {row['type']} stands for a condition")
                return
            cases = branches(node)
            if any(not case for case in cases) != row.get("mayBeEmpty", False):
                self.wrong.append(f"{where}: mayBeEmpty")
            cases = [case for case in cases if case]
            stated = self.under(row, "case")
            if len(stated) != len(cases):
                self.wrong.append(f"{where}: {len(stated)} cases for {len(cases)}")
            for i, (case, expected) in enumerate(zip(stated, cases)):
                if base(case["type"]) in ("TupleContent", "TupleView"):
                    self.sequence(self.under(case, "content"), expected, f"{where}/case{i}")
                else:
                    self.sequence([case], expected, f"{where}/case{i}")
            return
        name = node["name"]
        if name in VALUES:
            kind = "call"
        types = {name, node.get("type")}
        if node.get("type") in self.parameters:  # a generic parameter of the view
            types.add(self.parameters[node["type"]])
        matches = (row["kind"] == "foreach" if name == "ForEach" else
                   row["kind"] == "view" and (kind == "call" or base(row["type"]) in types))
        if not matches:
            self.wrong.append(f"{where}: {row['kind']} {row['type']} stands for {name}")
            return
        stated = self.under(row, "modifier")
        written = node.get("modifiers", [])
        at = 0
        for modifier in stated:
            found = next((i for i in range(at, len(written)) if makes(modifier, written[i])), None)
            if found is None:
                self.wrong.append(f"{where}: modifier {modifier['type']} is not written")
            else:
                # `.modifier(a.concat(b))` is one modifier of the sources and two rows.
                at = found if len(written[found].get("types", [])) > 1 else found + 1
        self.missing.extend(f"{where}: modifier {m['name']}" for m in written
                            if not any(makes(r, m) for r in stated))
        given = self.under(row, "generic")
        children = node.get("children", [])
        if given and node.get("generics") == ["TupleContent"]:
            self.sequence(given, children, where)  # the tuple's elements are what the closure builds
            children = []
        elif given and [base(child["type"]) for child in given] != [self.parameters.get(g, g)
                                                                    for g in node.get("generics", [])]:
            self.wrong.append(f"{where}: generic arguments {[child['type'] for child in given]}")
        inner = self.under(row, "content", "label", "icon")
        if not children and all((name, child["role"]) in IMPLIED for child in inner):
            self.implied += len(inner)
        elif kind != "call":
            self.sequence(inner, children, where)


def buttons(node) -> list[dict]:
    """The `Button` nodes of a part of the truth, in order."""
    if isinstance(node, dict):
        found = [node] if node.get("name") == "Button" and node.get("action") else []
        return found + [b for value in node.values() for b in buttons(value)]
    if isinstance(node, list):
        return [b for value in node for b in buttons(value)]
    return []


def strings(node) -> set[str]:
    """Every literal that a part of the truth writes or passes."""
    if isinstance(node, dict):
        found = set(node.get("literals", [])) | {text for _, _, text in node.get("passes", [])}
        for value in node.values():
            found |= strings(value)
        return found
    if isinstance(node, list):
        return set().union(*(strings(value) for value in node)) if node else set()
    return set()


def root_of(rows: list[dict], row: dict) -> str:
    """The type of the root under which a row stands."""
    while "parent" in row:
        row = rows[row["parent"]]
    return row["type"]


def contents(truth: dict) -> dict:
    """The part of the truth that each root owns, by the root's type."""
    every = {v["type"]: v["content"] for v in truth["views"]}
    # A call that a body throws away or makes in a loop stands in no block, and its row is right (§8).
    for view in truth["views"]:
        apart = view.get("discarded", []) + view.get("looped", [])
        if apart:
            every[view["type"]] = [*view["content"], *apart]
    return {**every, truth["app"]["type"]: truth["app"]}


def merged_away(part) -> bool:
    """Whether a button of a part has no function of its own in the twin: the optimizer merged it."""
    return any(b["action"].get("address") is None and b["action"].get("forwarder") is None for b in buttons(part))


def symbols(name: str) -> dict:
    """The functions that the twin names."""
    return json.loads((FIXTURES / "truth" / "symbols" / f"{name}.json").read_text())


def compare_literals(name: str, document: dict | None = None) -> dict:
    """§8.5 and §8.6: `literal` rows as right, not checked or wrong.

    A title or an id is right when the call that makes its parent row has that text in the truth, and not
    checked when the parent has no function to find the call by. A row under a root is judged at its call by
    `judge` of the literal reader's tests: not checked for a function or a callee that the truth cannot name,
    and for a text that only a helper is given. Such a text must still stand in the sources of its root or in
    a helper's call."""
    document = document or V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
    truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_text())
    helpers = {text for _, _, text in truth["unplaced"]}
    of = {v["type"]: strings(v) for v in truth["views"]}
    of[truth["app"]["type"]] = strings(truth["app"])
    result = {"right": 0, "not checked": 0, "wrong": []}
    content, named = contents(truth), symbols(name)
    built = truth["app"]["scenes"] + truth["app"].get("dropped", [])
    stated = []
    for row in document["rows"]:
        if row["kind"] != "literal":
            continue
        parent = document["rows"][row["parent"]]
        if row["role"] == "literal":
            said = dict(entry.split(":", 1) for entry in row["evidence"] if ":" in entry and not entry.startswith("word:"))
            stated.append(((said["function"], int(row["address"], 16), LITERALS.IMPORTS.get(said["symbol"]),
                            int(said["register"][1:]), row["value"]), parent["type"]))
            continue
        function = parent.get("function")
        if function is None or function not in named:  # no function, or one that the linker folded away
            result["not checked"] += 1
            continue
        if parent["kind"] == "closure":
            given = [s.get(row["role"]) for s in built if function in (s.get("closure"), s.get("forwarder"))]
        else:
            def titles(part):
                return [text for b in buttons(part) if function in (b["action"].get("address"),
                        b["action"].get("forwarder")) for text in b["literals"][:1]]
            own = content.get(root_of(document["rows"], parent), [])
            given = titles(own)
            if not given and merged_away(own) and titles(truth):  # its function is another button's
                result["not checked"] += 1
                continue
        if set(given) == {row["value"]}:  # one value may stand in two places, with one function
            result["right"] += 1
        else:
            result["wrong"].append((parent["kind"], row["role"], row["value"], given))
    stated.sort(key=lambda pair: pair[0][:2])
    roots: dict = {}  # a call of a function that two roots reach is judged once and counted under each
    for row, root in stated:
        roots.setdefault(row, []).append(root)
    for verdict, rows in LITERALS.judge(list(roots), LITERALS.expected(truth)).items():
        for row in rows:
            for root in roots[row]:
                if verdict == "wrong" or row[4] not in of.get(root, set()) | helpers:
                    result["wrong"].append((root, row[2], row[4]))
                else:
                    result[verdict] += 1
    return result


def compare_code(name: str, document: dict | None = None) -> dict:
    """§8: the action and closure rows against the truth; wrong rows, and found of all.

    An action is right when a button of its own root has its function, or when its root has a button whose
    function the optimizer merged into another one (then not checked). A function that the twin does not name
    is not checked either. A captured value is compared with what the source gives to that capture."""
    data = (FIXTURES / "images" / f"{name}.macho").read_bytes()
    document = document or V.read_image(data)
    truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_text())
    content, named = contents(truth), symbols(name)
    built = truth["app"]["scenes"] + truth["app"].get("dropped", [])
    scenes = [s["closure"] for s in built if s.get("closure")]
    forwarders = [s["forwarder"] for s in built if s.get("forwarder")]
    result = {"wrong": [], "actions": len(buttons(truth)), "found": 0, "address": 0, "forwarder": 0,
              "captures": 0, "values": 0, "not checked": 0, "scenes": len(built), "closures": 0, "source": 0}
    metadata = None
    for row in document["rows"]:
        if "source" in row:  # §8.9: a stored action that a button of this root reads, by its title if it has one
            root = root_of(document["rows"], row)
            titles = {one["value"] for one in document["rows"]
                      if one.get("parent") == row["id"] and one["kind"] == "literal"}
            read = [b["action"] for b in buttons(content.get(root, []))
                    if not titles or titles & set(b.get("literals", [])[:1])]
            said = row["source"]
            if any(a.get("form") == "stored" and (a["type"], a["field"], bool(a.get("optional")))
                   == (said["type"], said["field"], said["optional"]) for a in read):
                result["source"] += 1
            else:
                result["wrong"].append(f"source {said['type']}.{said['field']} under {root}")
        if row["kind"] not in ("action", "closure") or "function" not in row:
            continue
        if row["function"] not in named:
            result["not checked"] += 1
            continue
        if row["kind"] == "closure":
            # A stored closure is given as its forwarder, which is never its `address`.
            if row["function"] in forwarders and "address" not in row:
                result["closures"] += 1
            elif row["function"] in scenes and row.get("address", row["function"]) == row["function"]:
                result["closures"] += 1
            else:
                result["wrong"].append(f"closure {row['function']}")
            continue
        root = root_of(document["rows"], row)
        own = content.get(root, [])

        def having(part):
            return [b["action"] for b in buttons(part)
                    if row["function"] in (b["action"].get("address"), b["action"].get("forwarder"))]
        match = having(own)
        if not match and merged_away(own) and having(truth):
            result["not checked"] += 1
            continue
        # The optimizer makes one function of closures that do the same: then several buttons have it.
        if len({(a.get("address"), a.get("forwarder"), len(a.get("captures", []))) for a in match}) != 1:
            result["wrong"].append(f"action {row['function']} under {root}")
            continue
        action = match[0]
        result["found"] += 1
        for key in ("address", "forwarder"):
            if key in row:
                if row[key] == action.get(key):
                    result[key] += 1
                else:
                    result["wrong"].append(f"{key} {row[key]} for {action.get(key)}")
        if row["captures"] == "none" and named[row["function"]].startswith("specialized "):
            continue  # the optimizer made the captured constants part of the function
        stated = [] if row["captures"] == "none" else row["captures"]
        if stated == "unknown":
            continue
        if len(stated) != len(action.get("captures", [])):
            result["wrong"].append(f"captures of {row['function']}")
            continue
        result["captures"] += 1
        given = action.get("captured", [])
        known = [(c, source) for c, source in zip(stated, given)
                 if c["value"] != "unknown" and c["value"]["kind"] != "unknown"]
        if not known or any(a.get("captured", []) != given for a in match):
            continue  # merged buttons that are given different things say nothing about one row
        if metadata is None:
            metadata = V.Bodies(data).document()
        fields = CAPTURES.field_places(metadata, root)
        for capture, source in known:
            verdict = None
            if source["type"] == capture["type"].rsplit(".", 1)[-1]:
                verdict = CAPTURES.settled(capture["value"], source, fields)
            if verdict is False:
                result["wrong"].append(f"{source['name']} of {row['function']}: {capture['value']}")
            result["values"] += verdict is True
    return result


def compare(name: str) -> Compared:
    document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
    truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_text())
    compared = Compared(document)
    rows = document["rows"]
    apps = [r for r in rows if r["kind"] == "app"]
    if [r["type"] for r in apps] != [truth["app"]["type"]]:
        compared.wrong.append("app")
    for app in apps:
        if app.get("address") not in (None, truth["app"]["witness"]):
            compared.wrong.append(f"app witness {app['address']}")
        scenes = compared.under(app, "body")
        if [base(r["type"]) for r in scenes] != [s["kind"] for s in truth["app"]["scenes"]]:
            compared.wrong.append("scenes")
        for scene, expected in zip(scenes, truth["app"]["scenes"]):
            compared.sequence(compared.under(scene, "content"), expected["content"], scene["type"])
    views = {v["type"]: v for v in truth["views"]}
    seen = set()
    for row in rows:
        if row["kind"] != "body":
            continue
        view = views.get(row["type"])
        if view is None:
            compared.wrong.append(f"body {row['type']}")
            continue
        seen.add(row["type"])
        compared.parameters = view.get("letters") or {name: chr(65 + i)
                                                      for i, name in enumerate(view.get("parameters", []))}
        if row.get("address") not in (None, view["witness"]):
            compared.wrong.append(f"{row['type']} witness {row['address']}")
        compared.sequence(compared.under(row, "body"), view["content"], row["type"])
    compared.missing.extend(f"body {name}" for name in sorted(set(views) - seen))
    return compared


# The images of version 2, at -Onone, -O, -Osize and arm64e: the actions of the source found and all of them, the rows
# with a right `source`, the reasons for the others, and (right, not checked) of the `literal` rows.
VERSION_2 = {
    "slots-onone": (36, 81, 0, {"notProven": 2}, (37, 1)),
    "slots-o": (32, 81, 0, {"notProven": 2}, (40, 1)),
    "slots-osize": (32, 81, 0, {"notProven": 2}, (8, 2)),
    "slots-arm64e": (0, 81, 0, {"notProven": 35}, (9, 32)),
    "stored-onone": (10, 45, 0, {"notProven": 15}, (18, 3)),
    "stored-o": (10, 45, 6, {"notProven": 7}, (12, 12)),
    "stored-osize": (10, 45, 6, {"notProven": 7}, (12, 2)),
    "stored-arm64e": (0, 45, 5, {"notProven": 18, "notAFunctionField": 1}, (3, 21)),
}
# Images in which two rows that a tail reaches differ in this key.
PLACED_SOURCE, PLACED_FUNCTION = ("stored-osize", "source", True), ("stored-osize", "function", True)


# The images of version 4. Their stack probe is called through a slot, their own functions read only some of what
# they are handed, and a modifier is written beside a result. The rows with a `slot` and with a `result`, and the
# slots whose title stands at that place in the source.
VERSION_4 = {"orchard-o": (45, 2, 15), "orchard-arm64e": (14, 2, 11)}
# Where the comparison with the source does not know what the type says: the modifiers that `controlSize`,
# `disabled` and `font` leave, and the title of a section, which is a `Text` of its own.
NOT_COMPARED = ("_EnvironmentKeyWritingModifier", "_EnvironmentKeyTransformModifier", "Orchard.FormShelf/0/0/")


class VersionFourTests(unittest.TestCase):
    def test_slots_are_where_the_source_puts_them(self):
        for name, placed in VERSION_4.items():
            document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
            self.assertEqual(document["declined"], [], name)
            self.assertEqual([one for one in compare(name).wrong if not any(k in one for k in NOT_COMPARED)], [], name)
            rows = document["rows"]
            truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_text())
            groups = [group for view in truth["views"] for group in view.get("groups", [])]
            titles = {row["parent"]: row["value"] for row in rows if row["kind"] == "literal" and "parent" in row}
            checked = 0
            for row in rows:
                if "slot" not in row:
                    continue
                title, function = titles.get(row["id"]), int(row["slot"]["function"], 16)
                indexes = set()
                for group in groups:
                    for one in group["elements"]:
                        if title not in (one.get("literals") or ()) or not group["function"] \
                                or int(group["function"], 16) != function:
                            continue
                        # §8.12: the only child of an `if` is placed as the `if` in the block around it
                        parts = group["group"].split("/")
                        alone = (row["slot"].get("conditional") and parts[-1] in ("then", "else")
                                 and len(group["elements"]) == 1 and row["slot"]["elementType"].startswith(
                                     ("SwiftUI._ConditionalContent<", "Swift.Optional<")))
                        indexes.add(int(parts[-2]) if alone else one["index"])
                if indexes:
                    checked += 1
                    self.assertIn(row["slot"]["element"], indexes, (name, title))
            self.assertEqual((sum("slot" in row for row in rows), sum("result" in row for row in rows), checked),
                             placed, name)


class VersionTwoTests(unittest.TestCase):
    def test_no_row_of_the_new_images_is_wrong(self):
        for name in VERSION_2:
            document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
            self.assertEqual(document["declined"], [], name)
            self.assertEqual(compare(name).wrong, [], name)
            code, literals = compare_code(name, document), compare_literals(name, document=document)
            self.assertEqual((code["wrong"], literals["wrong"]), ([], []), name)
            unknown = Counter(row["sourceUnknown"] for row in document["rows"] if "sourceUnknown" in row)
            self.assertEqual((code["found"], code["actions"], code["source"], dict(unknown),
                              (literals["right"], literals["not checked"])), VERSION_2[name], name)

    def twisted(self, name: str, key: str, placed: bool):
        """The document of an image, and two action rows with different `key`; if `placed`, of rows
        that a tail reaches."""
        data = (FIXTURES / "images" / f"{name}.macho").read_bytes()
        document = V.read_image(data)
        rows = [row for row in document["rows"] if row["kind"] == "action" and key in row
                and (not placed or any(one.startswith("through:") for one in row["evidence"]))]
        other = next(row for row in rows if row[key] != rows[0][key])
        return document, rows[0], other

    def test_a_source_of_another_property_is_wrong(self):
        for twist in ({"field": "nothing"}, {"type": "Stored.Other"}, {"optional": True}):
            with self.subTest(**twist):
                document, row, _ = self.twisted("stored-o", "source", False)
                row["source"] = {**row["source"], "optional": False, **twist}
                self.assertNotEqual(compare_code("stored-o", document)["wrong"], [])

    def test_the_values_of_two_places_exchanged_are_wrong(self):
        for name, key, placed in (PLACED_SOURCE, PLACED_FUNCTION):
            with self.subTest(name=name, key=key):
                document, row, other = self.twisted(name, key, placed)
                row[key], other[key] = other[key], row[key]
                wrong = (compare_code(name, document)["wrong"]
                         + compare_literals(name, document=document)["wrong"])
                self.assertNotEqual(wrong, [])


class UnknownWordTests(unittest.TestCase):
    def test_no_key_is_followed_across_a_word_of_unknown_effect(self):
        data = (FIXTURES / "images" / "stored-o.macho").read_bytes()

        def tied(image):
            return [row["value"] for row in V.read_image(bytes(image))["rows"]
                    if row["kind"] == "literal" and "call:0x10000114c" in row["evidence"]]

        self.assertEqual(tied(data), ["Uses first"])
        for word in (0xF820058A, 0x69002D8A, 0xD50B742C):  # LDRAA, STGP, DC ZVA
            made = bytearray(data)
            made[0x1128:0x112C] = word.to_bytes(4, "little")  # over the retain between the two calls
            self.assertEqual(tied(made), [], hex(word))

    def test_no_box_is_kept_over_a_function_that_holds_one(self):
        """LDRAA x10, [x12] in a called function, over which the caller holds the address of a box. Version 2 stated
        the box 0x10000c2c8 of this action, its one capture of the type Stored.Row and the forwarder 0x1000065b8."""
        data = (FIXTURES / "images" / "stored-o.macho").read_bytes()

        def action(image):
            return [{key: row.get(key) for key in ("function", "box", "captures", "forwarder")}
                    for row in V.read_image(bytes(image))["rows"]
                    if row["kind"] == "action" and "call:0x1000012f0" in row["evidence"]]

        self.assertEqual([row["box"] for row in action(data)], ["0x10000c2c8"])
        made = bytearray(data)
        made[16908:16912] = (0xF820058A).to_bytes(4, "little")
        self.assertEqual(action(made), [{"function": "0x1000065b8", "box": None, "captures": "unknown", "forwarder": None}])


class ViewTreeReaderTests(unittest.TestCase):
    def test_the_model_is_the_registered_one(self):
        registry = json.loads((ROOT / "registry" / "models.json").read_text())
        self.assertEqual(V.MODEL, registry["swift_view_trees_model"])

    def test_no_row_is_wrong(self):
        for name in NAMES:
            self.assertEqual(compare(name).wrong, [], name)

    def test_no_action_or_closure_row_is_wrong(self):
        for name in NAMES:
            self.assertEqual(compare_code(name)["wrong"], [], name)

    def test_the_limits_of_a_name_and_of_the_rows_decline_a_body(self):
        data = (FIXTURES / "images" / "views-o.macho").read_bytes()
        for constant, value, reason in (("TYPE_TEXT_LIMIT", 8, "typeText"), ("ROW_LIMIT", 3, "rowLimit")):
            with self.subTest(constant), mock.patch.object(V, constant, value):
                self.assertIn(reason, [one["reason"] for one in V.read_image(data)["declined"]])

    def test_the_rows_of_code_are_declined_as_a_whole(self):
        data = (FIXTURES / "images" / "views-o.macho").read_bytes()
        whole = V.read_image(data)
        rows = whole["rows"]
        trees = next(row["id"] for row in rows if row["kind"] in ("action", "closure", "literal"))
        self.assertEqual(whole["declined"], [])
        for limit in (trees, trees + 1, len(rows) - 1, len(rows)):
            with self.subTest(limit), mock.patch.object(V, "ROW_LIMIT", limit):
                document = V.read_image(data)
                complete = limit == len(rows)
                self.assertEqual(document["rows"], rows if complete else rows[:trees])
                self.assertEqual(document["declined"], [] if complete else [{"reason": "code:rowLimit"}])

    def test_the_app_that_is_left_is_not_the_only_one(self):
        data = (FIXTURES / "images" / "views-o.macho").read_bytes()
        app = next(row for row in V.read_image(data)["rows"] if row["kind"] == "app")
        read = V.Bodies.document

        def edges(change):
            def document(reader):
                found = read(reader)
                record, node = next(pair for pair in reader.bodies
                                    if pair[0].get("protocol", {}).get("text", "").endswith(".App"))
                reader.bodies.append((change(json.loads(json.dumps(record))), None))
                return found
            with mock.patch.object(V.Bodies, "document", document):
                return [r["parent"] for r in V.read_image(data)["rows"] if r.get("role") == "entryPoint"]

        def other(record):
            record["conforming"]["references"][0]["address"] = "0x10"
            return record

        self.assertEqual(edges(other), [app["id"]])  # another type, declined
        self.assertEqual(edges(lambda record: record), [])  # the same type again

    def test_what_a_forwarder_may_do(self):
        load, pair, move, go = 0xF9400A80, 0xA9410680, 0xAA0003E2, 0x14000040  # x0 and x0, x1 from x20; to x2; B

        def goes(*words, data=()):
            code = object.__new__(V.C.Code)
            code.words, code.known = lambda _: ((0x1000 + 4 * i, word) for i, word in enumerate(words)), set()
            code.known = {0x1000, 0x1000 + 4 * (len(words) - 1) + 0x100}
            code.is_data = lambda at: (at - 0x1000) // 4 in data
            return code.forwards(0x1000) is not None

        self.assertTrue(goes(go))
        self.assertTrue(goes(load, move, pair, go))
        self.assertTrue(goes(*[move] * 31, go))
        self.assertFalse(goes(*[move] * 32, go))
        self.assertFalse(goes(0xF9400800, go))  # from x0
        self.assertFalse(goes(0xAA0003F4, load, go))  # x20 is written before
        self.assertFalse(goes(0xB9400A80, go))  # 32 bits
        self.assertFalse(goes(0x2A0003E2, go))
        self.assertFalse(goes(load, 0x17FFFFFF))  # to itself
        self.assertFalse(goes(load, move, go, data=(1,)))

    def test_a_row_under_a_wrong_root_is_wrong(self):
        document = V.read_image((FIXTURES / "images" / "shelf-o.macho").read_bytes())
        rows = document["rows"]
        row = next(r for r in rows if r["kind"] == "action" and "function" in r)
        other = next(r for r in rows if r["kind"] == "body" and r["id"] != row["parent"]
                     and not any(c.get("parent") == r["id"] and c["kind"] == "action" for c in rows))
        row["parent"] = other["id"]
        self.assertTrue(compare_code("shelf-o", document)["wrong"])

    def test_no_literal_row_is_wrong(self):
        expected = [pair for stem in ("views", "shelf", "words", "forms", "paths", "kept") for pair in COUNTS[stem]]
        for name, counts in zip(NAMES, expected):
            result = compare_literals(name)
            self.assertEqual(result["wrong"], [], name)
            self.assertEqual((result["right"], result["not checked"]), counts, name)

    def test_every_node_has_its_unknown_edges(self):
        for name in NAMES:
            document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
            edges = {(r["parent"], r["role"]) for r in document["rows"] if r["kind"] == "unknown"}
            need = {"view": ("arguments", "modifiers"), "scene": ("arguments", "modifiers", "closure"),
                    "modifier": ("arguments",), "choice": ("condition",), "action": ("node",), "closure": ("scene",), "literal": ("node",), "foreach": ("count",)}
            for row in document["rows"]:
                if row["kind"] == "literal" and row["role"] != "literal":
                    continue  # tied to its initializer call
                for role in need.get(row["kind"], ()):
                    self.assertIn((row["id"], role), edges, (name, row))
            self.assertEqual(document["declined"], [], name)


if __name__ == "__main__":
    unittest.main()
