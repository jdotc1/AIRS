"""The literal strings at calls: hand-made words for each condition, and the fixture's images."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
import swift_view_trees_literals as L  # noqa: E402

BASE, DATA = 0x1000, 0x8000
RET = 0xD65F03C0
HERE = ROOT / "fixtures" / "swift-view-trees"


def formed(register, value):
    """MOVZ and three MOVK: a 64-bit constant."""
    return [0xD2800000 | (value & 0xFFFF) << 5 | register] + [
        0xF2800000 | shift << 21 | (value >> 16 * shift & 0xFFFF) << 5 | register for shift in (1, 2, 3)]


def small(data: bytes, ascii_=True, count=None, dirty=0):
    raw = data.ljust(15, b"\0")
    count = len(data) if count is None else count
    high = int.from_bytes(raw[8:], "little") | (0xE0 if ascii_ else 0xA0 | 0) << 56 | count << 56 | dirty << 48
    return formed(0, int.from_bytes(raw[:8], "little")) + formed(1, high)


def large(count, flags=0xD000, address=DATA):
    return formed(0, flags << 48 | count) + formed(1, 1 << 63 | address - 32)


def answer(words, stored=b"", call=None):
    """The answer for x0 and x1 at the BL that follows `words`."""
    words = list(words) + [0x94000100, RET]

    def section(address, length):
        return stored[address - DATA:address - DATA + length] if 0 <= address - DATA <= len(stored) - length else None

    reader = L.Literals(BASE, words, [BASE], section=section)
    return reader.text(BASE + 4 * (len(words) - 2) if call is None else call, 0)


class LiteralTests(unittest.TestCase):
    def check(self, found, text=None, reason=None):
        if reason:
            self.assertEqual((found["state"], found.get("reason")), ("unknown", reason), found)
        else:
            self.assertEqual((found["state"], found.get("text")), ("text", text), found)
            self.assertTrue(found["evidence"])

    def test_small_strings(self):
        self.check(answer(small(b"")), "")
        self.check(answer(small(b"fifteen bytes!!")), "fifteen bytes!!")
        self.check(answer(small("né".encode(), ascii_=False)), "né")
        self.check(answer(small(b"abc", count=2)), reason="unusedBytesNotZero")
        self.check(answer(small(b"abc", dirty=0)[:-4] + formed(1, 0xE3 << 56 | 7 << 40)), reason="unusedBytesNotZero")
        self.check(answer(small("né".encode(), ascii_=True)), reason="asciiFlag")
        self.check(answer(small(b"abc", ascii_=False)), reason="asciiFlag")
        self.check(answer(small(b"\xff\xfe", ascii_=False)), reason="notUtf8")

    def test_large_strings(self):
        text = b"sixteen bytes!!!"
        self.check(answer(large(16), text + b"\0"), "sixteen bytes!!!")
        other = "naïve façade über".encode()
        self.check(answer(large(len(other), 0x1000), other + b"\0"), "naïve façade über")
        self.check(answer(large(17), text + b"\0\0"), reason="notTerminatedAtCount")
        self.check(answer(large(15), text + b"\0"), reason="count")
        self.check(answer(large(16), text), reason="notInAConstantSection")
        self.check(answer(large(16, 0xF000), text + b"\0"), reason="flags")
        self.check(answer(large(16, 0x1000), text + b"\0"), reason="asciiFlag")

    def test_what_is_not_known(self):
        self.check(answer(small(b"abc")[:4]), reason="notConstant")
        self.check(answer(formed(0, 1) + formed(1, 2)), reason="notAString")
        # Two paths that form different text: CBZ x2 over the first of them.
        first, second = small(b"left"), small(b"right")
        words = [0xB4000000 | (len(first) + 2) << 5 | 2] + first + [0x14000000 | len(second) + 1] + second
        self.check(answer(words), reason="notConstant")
        self.check(answer(small(b"abc") + [0xD61F0200]), reason="indirectBranch")
        self.check(answer([RET] + small(b"abc")), reason="unreachedCode")
        self.check(answer(small(b"abc"), call=BASE), reason="noCall")


class FixtureTests(unittest.TestCase):
    # Level: literals found of all the literals that the truth and the source both hold.
    FOUND = {"views": {"onone": 13, "o": 10, "osize": 10, "arm64e": 10},
             "shelf": {"onone": 8, "o": 10, "osize": 10, "arm64e": 10},
             "words": {"onone": 9, "o": 8, "osize": 8, "arm64e": 8}}

    def test_no_text_is_wrong_and_the_counts_hold(self):
        for stem, levels in self.FOUND.items():
            source = (HERE / "sources" / f"{stem.title()}.swift").read_text(encoding="utf-8")
            written = set(re.findall(r'"([^"\n]*)"', source))
            for level, count in levels.items():
                name = f"{stem}-{level}"
                reader = L.Literals.from_image((HERE / "images" / f"{name}.macho").read_bytes())
                found = {t["text"] for start in reader.starts for call in reader.calls(start)
                         for t in (reader.text(call, r) for r in range(7)) if t["state"] == "text"}
                truth: set = set()
                self.collect(json.loads((HERE / "truth" / f"{name}.json").read_text()), truth)
                # A space and a line feed are the defaults of `print`, which the compiler writes in.
                self.assertEqual(found - written - {" ", "\n"}, set(), name)
                self.assertEqual(len(found & truth & written), count, name)

    def collect(self, node, found):
        if isinstance(node, dict):
            found.update(node.get("literals", []))
            found.update(node[k] for k in ("title", "id") if node.get(k))
            for value in node.values():
                self.collect(value, found)
        elif isinstance(node, list):
            for value in node:
                self.collect(value, found)


if __name__ == "__main__":
    unittest.main()
