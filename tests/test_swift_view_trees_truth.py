"""The committed truth of the view tree images says what the sources say, as stated here by hand."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1] / "fixtures" / "swift-view-trees"
LEVELS = ("onone", "o", "osize", "arm64e")


def truth(name: str) -> dict:
    return json.loads((HERE / "truth" / f"{name}.json").read_text())


def shape(node: dict):
    """A node without its addresses: (name, literals, modifiers, children)."""
    if node["kind"] == "if":
        return ("if", [shape(n) for n in node["then"]], [shape(n) for n in node["else"]])
    modifiers = [(m["name"], *m["literals"]) for m in node["modifiers"]]
    return (node["name"], node["literals"], modifiers, [shape(n) for n in node.get("children", [])])


def leaf(name, *literals, modifiers=()):
    return (name, list(literals), list(modifiers), [])


SHELF = {
    "Shelf.LanternBadge": [leaf("Text", modifiers=[("padding", "3"), ("border",)])],
    "Shelf.LanternList": [("VStack", [], [], [
        leaf("Text", "Lantern shelf", modifiers=[("font",), ("padding", "6"), ("background",), ("opacity", "0.8")]),
        leaf("Button", "Trim the wick"),
        leaf("Button", "Refill the oil"),
        ("HStack", [], [], [leaf("LanternBadge", "amber"), leaf("LanternBadge", "amber")]),
        ("if", [leaf("Text", "The shelf is crowded")], [leaf("Image", "lamp.table")]),
        ("ForEach", ["copper", "brass", "pewter"], [], [leaf("Text")]),
    ])],
    "Shelf.LedgerView": [leaf("Text", "Nothing owed", modifiers=[("frame", "220"), ("padding",)])],
}


class ViewTreeTruthTests(unittest.TestCase):
    def test_images_are_those_of_the_manifest(self):
        records = json.loads((HERE / "manifest.json").read_text())["images"]
        self.assertEqual(sorted(r["name"] for r in records),
                         sorted(f"{stem}-{level}" for stem in ("views", "shelf", "words", "forms", "kept", "paths") for level in LEVELS))
        for record in records:
            data = (HERE / "images" / f"{record['name']}.macho").read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"], record["name"])

    def test_the_shelf_is_as_its_source(self):
        for level in LEVELS:
            document = truth(f"shelf-{level}")
            app = document["app"]
            self.assertEqual(app["type"], "Shelf.ShelfApp")
            self.assertEqual([(s["kind"], s["title"], s["id"], [n["name"] for n in s["content"]])
                              for s in app["scenes"]],
                             [("WindowGroup", "Lanterns", "lanterns", ["LanternList"]),
                              ("Window", "Ledger", "ledger", ["LedgerView"])])
            self.assertTrue(all(s["closure"] for s in app["scenes"]), level)
            views = {v["type"]: v for v in document["views"]}
            self.assertEqual({name: [shape(n) for n in v["content"]] for name, v in views.items()}, SHELF)
            self.assertTrue(all(v["witness"] for v in views.values()), level)
            buttons = [n for n in views["Shelf.LanternList"]["content"][0]["children"] if n.get("name") == "Button"]
            self.assertEqual([(b["action"]["form"], b["captures"]) for b in buttons],
                             [("closure", ["height"]), ("function", [])])
            self.assertEqual(buttons[1]["action"]["function"], "refillOil")
            self.assertTrue(buttons[0]["action"]["address"] or buttons[0]["action"]["forwarder"], level)

    def test_the_small_views_are_the_same_at_every_level(self):
        names = ["Stack", "Cond", "Listing", "Chain", "Child", "Parent", "Action", "Erased", "Wrapper", "Uses"]
        first = None
        for level in LEVELS:
            document = truth(f"views-{level}")
            self.assertEqual([v["type"] for v in document["views"]], [f"Views.{n}" for n in names])
            self.assertEqual([n["name"] for n in document["app"]["scenes"][0]["content"]],
                             ["Stack", "Cond", "Listing", "Chain", "Parent", "Action", "Erased", "Uses"])
            self.assertTrue(all(v["witness"] for v in document["views"]), level)
            trees = [[shape(n) for n in v["content"]] for v in document["views"]]
            first = first or trees
            self.assertEqual(trees, first, level)
        self.assertEqual(first[3], [leaf("Text", "chain", modifiers=[("font",), ("padding", "12"), ("background",),
                                                                     ("frame", "40"), ("onAppear",)])])

    def test_the_forms_are_as_their_source(self):
        for level in LEVELS:
            document = truth(f"forms-{level}")
            scenes = document["app"]["scenes"]
            self.assertEqual([(s["kind"], s["id"], s.get("holder"), s.get("reference")) for s in scenes],
                             [("WindowGroup", "held", "Stored.scene", None),
                              ("WindowGroup", "forms", None, "Stored.line"), ("WindowGroup", "parts", None, None)])
            views = {v["type"]: v["content"] for v in document["views"]}
            self.assertEqual(len(views["Forms.Five"][0]["cases"]), 5, level)
            joined = views["Forms.Joined"][0]["modifiers"]
            self.assertEqual([(m["name"], m["types"]) for m in joined], [("modifier", ["Plain", "Swapped"])])
            held = views["Forms.Presented"][0]["modifiers"]
            self.assertEqual([(m["name"], [n["name"] for n in m.get("children", [])]) for m in held],
                             [("sheet", ["Image"]), ("toolbar", ["Button"]), ("navigationTitle", [])])


if __name__ == "__main__":
    unittest.main()
