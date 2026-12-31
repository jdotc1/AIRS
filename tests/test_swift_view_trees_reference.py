"""The rows of the view tree reader against the truth the compiler gives for the same images.

Every row must stand in the truth: a row that does not is wrong. What the truth has and no row states
is missing, and is counted apart. Contract: docs/swift/SWIFT_VIEW_TREES_CONTRACT.md.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import swift_view_trees_reference as V  # noqa: E402

FIXTURES = ROOT / "fixtures" / "swift-view-trees"
NAMES = [f"{stem}-{level}" for stem in ("views", "shelf") for level in ("onone", "o", "osize", "arm64e")]
# The type that stands in a `Body` for a modifier of the sources.
MODIFIERS = {"_PaddingLayout": {"padding"}, "_BackgroundStyleModifier": {"background"},
             "_BackgroundModifier": {"background"}, "_FrameLayout": {"frame"}, "_OpacityEffect": {"opacity"},
             "_OverlayModifier": {"border", "overlay"}, "_AppearanceActionModifier": {"onAppear", "onDisappear"}}
# Children that an initializer of the sources makes without their being written.
IMPLIED = {("Button", "label"), ("Toggle", "label"), ("Label", "label"), ("Label", "icon")}


def base(text: str) -> str:
    return text.partition("<")[0].rpartition(".")[2]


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

    def under(self, row: dict, *roles: str) -> list[dict]:
        return [child for child in self.children.get(row["id"], []) if child["role"] in roles
                and child["kind"] != "unknown"]

    def opened(self, row: dict) -> bool:
        """Whether an unknown edge says that the row may hold more."""
        return any(child["kind"] == "unknown" and child["role"] == "content"
                   for child in self.children.get(row["id"], []))

    def sequence(self, rows: list[dict], nodes: list[dict], where: str) -> None:
        for i, row in enumerate(rows):
            if i < len(nodes):
                self.node(row, nodes[i], f"{where}/{i}")
            else:
                self.wrong.append(f"{where}/{i}: {row['kind']} {row['type']} has no node")
        self.missing.extend(f"{where}: {n.get('name', n['kind'])}" for n in nodes[len(rows):])

    def node(self, row: dict, node: dict, where: str) -> None:
        kind = node["kind"]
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
        matches = (row["kind"] == "foreach" if name == "ForEach" else
                   row["kind"] == "view" and (kind == "call" or base(row["type"]) == name))
        if not matches:
            self.wrong.append(f"{where}: {row['kind']} {row['type']} stands for {name}")
            return
        stated = self.under(row, "modifier")
        written = [m["name"] for m in node.get("modifiers", [])]
        for modifier in stated:
            allowed = MODIFIERS.get(base(modifier["type"]), set())
            found = next((m for m in written if m in allowed), None)
            if found is None:
                self.wrong.append(f"{where}: modifier {modifier['type']} is not written")
            else:
                written = written[written.index(found) + 1:]
        self.missing.extend(f"{where}: modifier {m['name']}" for m in node.get("modifiers", [])
                            if not any(m["name"] in MODIFIERS.get(base(r["type"]), set()) for r in stated))
        inner = self.under(row, "content", "label", "icon", "generic")
        children = node.get("children", [])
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


def compare_code(name: str) -> dict:
    """§8: the action and closure rows against the truth; wrong rows, and found of all."""
    document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
    truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_text())
    actions = [b["action"] for b in buttons(truth)]
    scenes = [s["closure"] for s in truth["app"]["scenes"] if s.get("closure")]
    result = {"wrong": [], "actions": len(actions), "found": 0, "address": 0, "forwarder": 0,
              "captures": 0, "scenes": len(truth["app"]["scenes"]), "closures": 0}
    for row in document["rows"]:
        if row["kind"] == "closure" and "function" in row:
            if row["function"] in scenes and row.get("address", row["function"]) == row["function"]:
                result["closures"] += 1
            else:
                result["wrong"].append(f"closure {row['function']}")
        if row["kind"] != "action" or "function" not in row:
            continue
        match = [a for a in actions if row["function"] in (a.get("address"), a.get("forwarder"))]
        if len(match) != 1:
            result["wrong"].append(f"action {row['function']}")
            continue
        action = match[0]
        result["found"] += 1
        for key in ("address", "forwarder"):
            if key in row:
                if row[key] == action.get(key):
                    result[key] += 1
                else:
                    result["wrong"].append(f"{key} {row[key]} for {action.get(key)}")
        stated = row["captures"]
        if stated != "unknown":
            if (0 if stated == "none" else len(stated)) == len(action.get("captures", [])):
                result["captures"] += 1
            else:
                result["wrong"].append(f"captures of {row['function']}")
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
        if row.get("address") not in (None, view["witness"]):
            compared.wrong.append(f"{row['type']} witness {row['address']}")
        compared.sequence(compared.under(row, "body"), view["content"], row["type"])
    compared.missing.extend(f"body {name}" for name in sorted(set(views) - seen))
    return compared


class ViewTreeReaderTests(unittest.TestCase):
    def test_no_row_is_wrong(self):
        for name in NAMES:
            self.assertEqual(compare(name).wrong, [], name)

    def test_no_action_or_closure_row_is_wrong(self):
        for name in NAMES:
            self.assertEqual(compare_code(name)["wrong"], [], name)

    def test_every_node_has_its_unknown_edges(self):
        for name in NAMES:
            document = V.read_image((FIXTURES / "images" / f"{name}.macho").read_bytes())
            edges = {(r["parent"], r["role"]) for r in document["rows"] if r["kind"] == "unknown"}
            need = {"view": ("arguments", "modifiers"), "scene": ("arguments", "modifiers", "closure"),
                    "modifier": ("arguments",), "choice": ("condition",), "action": ("node",), "closure": ("scene",), "foreach": ("count",)}
            for row in document["rows"]:
                for role in need.get(row["kind"], ()):
                    self.assertIn((row["id"], role), edges, (name, row))
            self.assertEqual(document["declined"], [], name)


if __name__ == "__main__":
    unittest.main()
