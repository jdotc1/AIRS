"""What is stored into a capture box: hand-made words for each condition, and the fixture's `Kept` images."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
import swift_view_trees_captures as P  # noqa: E402
import swift_view_trees_code as C  # noqa: E402
import swift_view_trees_literals as L  # noqa: E402
import swift_view_trees_reference as R  # noqa: E402

BASE, ALLOCATE, RETAIN, OTHER = 0x1000, 0x2000, 0x2010, 0x2020
RET = 0xD65F03C0
HERE = ROOT / "fixtures" / "swift-view-trees"
SYMBOLS = {ALLOCATE: "_swift_allocObject", RETAIN: "_swift_retain", OTHER: "_other"}


def movz(register, value):
    return 0xD2800000 | value << 5 | register


def mov(to, source):
    return 0xAA0003E0 | source << 16 | to


def store(source, base, offset, width=8):
    size = {1: 0, 2: 1, 4: 2, 8: 3}[width]
    return 0x39000000 | size << 30 | offset // width << 10 | base << 5 | source


class Code:
    """Words at BASE: an allocation of `size` bytes into x19, `body`, then a call with the box in x5."""

    def __init__(self, size, body, before=(), after=()):
        self.words = list(before) + [movz(1, size)]
        self.branch(ALLOCATE)
        self.words += [mov(19, 0)]
        for one in body:
            self.branch(one[1]) if isinstance(one, tuple) else self.words.append(one)
        self.words += [mov(5, 19), *after]
        self.call = BASE + 4 * len(self.words)
        self.branch(OTHER)
        self.words.append(RET)

    def branch(self, target):
        place = BASE + 4 * len(self.words)
        self.words.append(0x94000000 | (target - place) // 4 & 0x3FFFFFF)

    def values(self, *types):
        literals = L.Literals(BASE, self.words, [BASE], symbol_of=SYMBOLS.get)
        captures = P.Captures(literals)
        box = captures.box(self.call, 5)
        if box["state"] != "box":
            return box["reason"]
        return [v["value"].get("bytes") or v["value"].get("reason") or v["value"]["kind"]
                for v in captures.values(box, list(types))]


SEVEN = [movz(8, 7), store(8, 19, 16)]


class ConditionTests(unittest.TestCase):
    def test_a_constant_and_a_retain_between(self):
        self.assertEqual(Code(24, SEVEN + [mov(0, 19), ("bl", RETAIN)]).values("Swift.Int"),
                         ["0700000000000000"])

    def test_a_call_that_is_given_the_box(self):
        self.assertEqual(Code(24, SEVEN + [mov(0, 19), ("bl", OTHER)]).values("Swift.Int"), "givenToACall")

    def test_a_store_after_the_escape(self):
        escape = [store(19, 2, 0)]  # the pointer goes into memory that is not followed
        self.assertEqual(Code(24, escape + SEVEN).values("Swift.Int"), "storedElsewhere")

    def test_two_paths_with_different_values(self):
        paths = [0x34000000 | 3 << 5 | 2, movz(8, 1), 0x14000000 | 2, movz(8, 2), store(8, 19, 16)]
        self.assertEqual(Code(24, paths).values("Swift.Int"), "notABoxAllocatedInThisBlock")

    def test_overlapping_stores(self):
        body = SEVEN + [store(8, 19, 16, 4)]
        self.assertEqual(Code(24, body).values("Swift.Int"), ["writtenTwice"])

    def test_a_partial_store(self):
        self.assertEqual(Code(24, [movz(8, 7), store(8, 19, 16, 4)]).values("Swift.Int"), ["partlyWritten"])

    def test_what_follows_an_unknown_size(self):
        body = SEVEN + [store(8, 19, 24)]
        self.assertEqual(Code(32, body).values("Kept.Unknown", "Swift.Int"),
                         ["typeOfUnknownSizeAtOrBefore"] * 2)
        self.assertEqual(Code(40, SEVEN).values("Swift.Int"), ["sizeMismatch"])

    def test_an_instruction_that_is_not_modelled(self):
        self.assertEqual(Code(24, SEVEN + [0x9AC10800]).values("Swift.Int"), "instructionNotModelled")


class FixtureTests(unittest.TestCase):
    # (right, wrong, not checked) of the values that are stated at the calls of each build.
    COUNTS = {"onone": (1, 0, 0), "o": (3, 0, 1), "osize": (0, 0, 0), "arm64e": (3, 0, 0)}

    def test_each_stated_value(self):
        for level, counts in self.COUNTS.items():
            self.assertEqual(judge(f"kept-{level}")[:3], counts, level)


def judge(name: str):
    """(right, wrong, not checked, the wrong ones): every value stated at a call whose function is an
    action of the truth, matched by position with what the source gives each capture."""
    data = (HERE / "images" / f"{name}.macho").read_bytes()
    truth = json.loads((HERE / "truth" / f"{name}.json").read_text())
    actions: dict = {}

    def walk(node):
        if isinstance(node, dict):
            action = node.get("action")
            if isinstance(action, dict):
                for address in (action.get("forwarder"), action.get("address")):
                    if address:
                        actions[int(address, 16)] = action["captured"]
            node = list(node.values())
        if isinstance(node, list):
            for one in node:
                walk(one)

    walk(truth["views"])
    types = R.Bodies(data)
    types.document()
    reader, captures = C.Code(data), P.Captures.from_image(data)
    right = wrong = unchecked = 0
    failures = []
    layout = lambda name: (8, 8) if name == "Kept.Tally" else None  # a class: one reference
    for start in captures.literals.starts:
        for call in captures.literals.calls(start):
            box = captures.box(call, 5)
            if box["state"] != "box" or box["metadata"] is None:
                continue
            names = reader.captured(box["metadata"], types)
            if names is None:
                continue
            expected = actions.get(box["addresses"].get(3) or box["addresses"].get(4))
            for index, found in enumerate(captures.values(box, names, layout)):
                value = found["value"]
                if value["kind"] == "unknown":
                    continue
                source = expected[index] if expected and len(expected) == len(names) else {}
                if source.get("type") != found["type"].rsplit(".", 1)[-1] or value["kind"] not in ("constant", "string"):
                    unchecked += 1
                elif "literal" in source:
                    literal = source["literal"]
                    same = value.get("text") == literal if value["kind"] == "string" else \
                        int.from_bytes(bytes.fromhex(value["bytes"]), "little") == \
                        (literal == "true" if literal in ("true", "false") else int(literal))
                    right += same
                    wrong += not same
                    if not same:
                        failures.append((hex(call), index, value, source))
                elif "field" in source:
                    wrong += 1
                    failures.append((hex(call), index, value, source))
                else:
                    unchecked += 1
    return right, wrong, unchecked, failures


if __name__ == "__main__":
    unittest.main()
