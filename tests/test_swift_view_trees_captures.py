"""What is stored into a capture box: hand-made words for each condition, and the fixture's `Kept` images."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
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

    HELPER = BASE + 0x200  # a function of the image, after the one that is read

    def __init__(self, size, body, helper=(), allocate=ALLOCATE, constant=b""):
        self.words = [movz(1, size)]
        self.branch(allocate)
        self.words += [mov(19, 0)]
        for one in body:
            self.branch(one[1]) if isinstance(one, tuple) else self.words.append(one)
        self.words += [mov(5, 19)]
        self.call = BASE + 4 * len(self.words)
        self.branch(OTHER)
        self.words.append(RET)
        self.starts, self.constant = [BASE], constant
        if helper:
            self.words += [0xD503201F] * ((self.HELPER - BASE) // 4 - len(self.words))
            self.starts.append(self.HELPER)
            for one in helper:
                self.branch(one[1], tail=True) if isinstance(one, tuple) else self.words.append(one)

    def branch(self, target, tail=False):
        place = BASE + 4 * len(self.words)
        self.words.append((0x14000000 if tail else 0x94000000) | (target - place) // 4 & 0x3FFFFFF)

    def values(self, *types):
        literals = L.Literals(BASE, self.words, self.starts, symbol_of=SYMBOLS.get)
        captures = P.Captures(literals, lambda address, length: self.constant[:length]
                              if address == 0x8000 and self.constant else None)
        box = captures.box(self.call, 5)
        if box["state"] != "box":
            return box["reason"]
        return [v["value"].get("bytes") or v["value"].get("reason") or v["value"]["kind"]
                for v in captures.values(box, list(types))]


SEVEN = [movz(8, 7), store(8, 19, 16)]


class ConditionTests(unittest.TestCase):
    def test_a_function_with_branches_keeps_what_it_does_not_write_or_saves(self):
        call, skip = ("bl", Code.HELPER), 0xB4000040  # CBZ x0 over one word
        push, pop = 0xF81F0FF3, 0xF84107F3            # STR x19, [sp, #-16]!; LDR x19, [sp], #16
        self.assertEqual(Code(24, SEVEN + [mov(0, 31), call], [skip, mov(19, 3), RET]).values("Swift.Int"),
                         "notABoxAllocatedInThisBlock")
        self.assertEqual(Code(24, SEVEN + [mov(0, 31), call], [push, skip, mov(19, 3), pop, RET]).values("Swift.Int"),
                         ["0700000000000000"])
        # 7 is kept at sp+16 over a call that stores there, without and with a frame of its own.
        kept = [movz(8, 7), store(8, 31, 16), mov(0, 31), call, 0xF9400BE8, store(8, 19, 16)]
        self.assertEqual(Code(24, kept, [skip, store(0, 31, 16), RET]).values("Swift.Int"), ["valueNotKnown"])
        self.assertEqual(Code(24, kept, [0xD10083FF, skip, store(0, 31, 16), 0x910083FF, RET]).values("Swift.Int"),
                         ["0700000000000000"])

    def test_a_box_pointer_that_a_load_from_the_frame_takes_along(self):
        # The pointer at sp+16 goes into memory that is not followed through q0, d0 or w9; x9 is followed.
        kept = SEVEN + [store(19, 31, 16)]
        for load, out in ((0x3DC007E0, 0x3D800040), (0xFD400BE0, 0xFD000040), (0xB94013E9, 0xB9000049)):
            self.assertEqual(Code(24, kept + [load, out]).values("Swift.Int"), "computedWith")
        self.assertEqual(Code(24, kept + [0xF86A6BE9]).values("Swift.Int"), "computedWith")  # ldr x9, [sp, x10]
        self.assertEqual(Code(24, kept + [0xF9400BE9, store(9, 2, 0)]).values("Swift.Int"), "storedElsewhere")
        self.assertEqual(Code(24, kept + [0x3DC00BE0, 0x3D800040]).values("Swift.Int"), ["0700000000000000"])

    def test_a_box_pointer_in_a_frame_whose_address_has_left(self):
        # The pointer is at sp+16, before or after x9 = sp+16 goes outside; then a call that is given nothing.
        keep, out, call = [store(19, 31, 16)], [0x910043E9, store(9, 2, 0)], [mov(0, 31), ("bl", OTHER)]
        for body in (keep + out + call, out + keep + call):
            self.assertEqual(Code(24, SEVEN + body).values("Swift.Int"), "givenToACall")
        for body in (keep + call, keep + out):
            self.assertEqual(Code(24, SEVEN + body).values("Swift.Int"), ["0700000000000000"])
        self.assertEqual(Code(24, SEVEN + keep + [0xF82A6BE9] + call).values("Swift.Int"), "computedWith")  # a store

    def test_a_callee_that_keeps_no_convention(self):
        # The box is in x19, or its pointer at sp+16 with x29 = sp; the callee reads x19 or x29 on one path.
        call, skip, frame = [mov(0, 31), ("bl", Code.HELPER)], 0xB4000040, [0x910003FD, store(19, 31, 16)]
        seven, lost = ["0700000000000000"], "givenToACall"
        save, back, push, pop = 0xF81F0FF3, 0xF84107F3, 0xA9BF7BFD, 0xA8C17BFD  # x19; x29 and x30
        for body, helper, expected in (
                (call, [skip, store(8, 19, 16), RET], lost), (call, [save, skip, store(8, 19, 16), back, RET], seven),
                (call, [skip, store(8, 20, 16), RET], seven), (frame + call, [skip, store(8, 20, 16), RET], seven),
                (frame + call, [skip, store(8, 29, 64), RET], lost),
                (frame + call, [push, skip, store(8, 29, 64), pop, RET], seven)):
            self.assertEqual(Code(24, SEVEN + body, helper).values("Swift.Int"), expected, helper)

    def test_a_load_at_an_offset_that_is_not_known(self):
        # 7 at sp+32 over ldr x10, [sp, x11], which changes nothing but can take the address at sp along.
        seven, load, last = [movz(8, 7), store(8, 31, 32)], [0xF86B6BEA], [0xF94013E8, store(8, 19, 16)]
        self.assertEqual(Code(24, seven + load + last).values("Swift.Int"), ["0700000000000000"])
        call = [mov(0, 31), ("bl", OTHER)]
        self.assertEqual(Code(24, seven + load + call + last).values("Swift.Int"), ["0700000000000000"])
        address = [0x910083E9, store(9, 31, 0)]  # add x9, sp, #32; str x9, [sp]
        self.assertEqual(Code(24, address + seven + load + seven + call + last).values("Swift.Int"), ["valueNotKnown"])

    def test_a_zero_in_the_error_register(self):
        for value, expected in ((0, "valueNotKnown"), (7, "0700000000000000")):
            body = [movz(21, value), mov(0, 31), ("bl", OTHER), store(21, 19, 16)]
            self.assertEqual(Code(24, body).values("Swift.Int"), [expected])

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

    def test_an_outlined_allocation_is_read_through(self):
        helper = [movz(2, 7), ("b", ALLOCATE)]
        self.assertEqual(Code(24, SEVEN, helper, allocate=Code.HELPER).values("Swift.Int"),
                         ["0700000000000000"])

    def test_an_outlined_store_and_one_that_cannot_be_read(self):
        stores = [movz(8, 9), store(8, 0, 16), RET]
        body = [mov(0, 19), ("bl", Code.HELPER)]
        self.assertEqual(Code(24, body, stores).values("Swift.Int"), ["0900000000000000"])
        self.assertEqual(Code(24, body, [0x9AC10800, RET]).values("Swift.Int"), "calleeNotRead")

    def test_a_store_of_two_words_is_split(self):
        wide = [0xF0000028, 0x3DC00100, 0x3D800660]  # ADRP, LDR q0, STR q0 to the box
        constant = (42).to_bytes(8, "little") + (7).to_bytes(8, "little")
        self.assertEqual(Code(32, wide, constant=constant).values("Swift.Int", "Swift.Int"),
                         ["2a00000000000000", "0700000000000000"])
        self.assertEqual(Code(32, wide).values("Swift.Int", "Swift.Int"), ["valueNotKnown"] * 2)


class FixtureTests(unittest.TestCase):
    # Of the captures that the truth holds: (all, right, wrong, not checked), and the others by reason.
    COUNTS = {
        "onone": ((15, 1, 0, 0), {'valueNotKnown': 7, 'notABoxAllocatedInThisBlock': 3, 'sizeNotKnown': 3, 'typeOfUnknownSizeAtOrBefore': 1}),
        "o": ((15, 6, 0, 0), {'noContext': 2, 'storedElsewhere': 1, 'notABoxAllocatedInThisBlock': 2, 'typeOfUnknownSizeAtOrBefore': 1, 'valueNotKnown': 3}),
        "osize": ((15, 7, 0, 0), {'callNotMatched': 3, 'valueNotKnown': 4, 'typeOfUnknownSizeAtOrBefore': 1}),
        "arm64e": ((15, 5, 0, 0), {'noContext': 2, 'storedElsewhere': 1, 'notABoxAllocatedInThisBlock': 2, 'valueNotKnown': 4, 'typeOfUnknownSizeAtOrBefore': 1}),
    }

    def test_each_capture_of_each_action(self):
        for level, (counts, reasons) in self.COUNTS.items():
            found = judge(f"kept-{level}")
            self.assertEqual(found["failures"], [], level)
            self.assertEqual((found["all"], found["right"], found["wrong"], found["notChecked"]), counts, level)
            self.assertEqual(dict(found["reasons"]), reasons, level)


def field_places(metadata: dict, view: str) -> dict:
    """{field: (offset, size)} of a struct from its field records, up to the first of unknown size."""
    record = next(t for t in metadata["types"] if t.get("name") == view)
    offset, places = 0, {}
    for field in record["fields"]:
        kind = field["type"]
        references = kind.get("references", [])
        known = (8, 8) if [r.get("kind") for r in references] == ["class"] else P.FIXED.get(kind.get("text"))
        if known is None:
            break
        offset = (offset + known[1] - 1) // known[1] * known[1]
        places[field["name"]] = offset, known[0]
        offset += known[0]
    return places


def judge(name: str) -> dict:
    """Every capture of every action of the truth: the box at the `Button` call with the action's title,
    matched by position. A stated value is right or wrong when the source (a literal, or a property
    whose offset the field records give) settles it."""
    data = (HERE / "images" / f"{name}.macho").read_bytes()
    truth = json.loads((HERE / "truth" / f"{name}.json").read_text())
    actions: list = []

    def walk(node, view):
        if isinstance(node, dict):
            if isinstance(node.get("action"), dict):
                actions.append((view, node["literals"][0], node["action"]["captured"]))
            node = list(node.values())
        if isinstance(node, list):
            for one in node:
                walk(one, view)

    for view in truth["views"]:
        walk(view["content"], view["type"])
    types = R.Bodies(data)
    metadata = types.document()
    reader, captures = C.Code(data), P.Captures.from_image(data)
    literals, initializers = captures.literals, C.initializers()
    symbols = json.loads((HERE / "truth" / "symbols" / f"{name}.json").read_text())
    calls: dict = {}  # number of the closure in its body: the box at the `Button` call that is given it
    for start in literals.starts:
        unnamed = None  # -Osize: a forwarder that the twin names twice; the call just before is its number
        for call in literals.calls(start):
            target = literals.flow.ops[(call - literals.base) // 4][3]
            symbol = C.symbol_name(literals.flow.symbol_of(target)) if target else ""
            if initializers.get(symbol, {}).get("kind") != "action":
                continue
            box = captures.box(call, 5)
            function = box["addresses"].get(4)  # the action, by the twin's name of it
            found = re.search(r"closure #(\d+) in closure #1 in ", symbols.get(hex(function or 0), ""))
            if found:
                number = int(found.group(1))
                calls[number] = box
                if unnamed is not None:
                    calls.setdefault(number - 1, unnamed)
                unnamed = None
            else:
                unnamed = box
    out = {"all": 0, "right": 0, "wrong": 0, "notChecked": 0, "reasons": Counter(), "failures": []}
    for number, (view, title, expected) in enumerate(actions, 1):
        out["all"] += len(expected)
        box = calls.get(number, {"state": "unknown", "reason": "callNotMatched"})
        names = None
        if box["state"] == "box" and box["metadata"] is not None:
            names = reader.captured(box["metadata"], types)
        if names is None or len(names) != len(expected):
            out["reasons"][box.get("reason", "typesNotRead")] += len(expected)
            continue
        fields = field_places(metadata, view)
        layout = lambda type_name: (8, 8) if type_name == "Kept.Tally" else None  # a class
        for found, source in zip(captures.values(box, names, layout), expected):
            value = found["value"]
            if value["kind"] == "unknown":
                out["reasons"][value["reason"]] += 1
                continue
            verdict = None
            if source["type"] == found["type"].rsplit(".", 1)[-1]:
                verdict = settled(value, source, fields)
            out["notChecked" if verdict is None else "right" if verdict else "wrong"] += 1
            if verdict is False:
                out["failures"].append((title, value, source))
    return out


def settled(value: dict, source: dict, fields: dict):
    """Whether a stated value is what the source gives, or None when the source does not settle it."""
    if value["kind"] in ("constant", "string"):
        if "literal" not in source:
            return False if "field" in source else None
        literal = source["literal"]
        if value["kind"] == "string":
            return value["text"] == literal
        number = literal == "true" if literal in ("true", "false") else int(literal)
        return int.from_bytes(bytes.fromhex(value["bytes"]), "little") == number
    if value["kind"] == "argument" and source.get("field") in fields:
        parts = value["parts"]
        if any(part["register"] != 20 or "offset" not in part for part in parts):
            return None  # not loaded through `self`
        offset, size = fields[source["field"]]
        return [part["offset"] - part["at"] for part in parts] == [offset] * len(parts) \
            and sum(part["width"] for part in parts) == size
    return None


if __name__ == "__main__":
    unittest.main()
