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

    def test_a_tail_of_outlined_code_loses_what_it_writes(self):
        def bl(source, target, word=0x94000000):
            return word | (target - source) & 0x3FFFFFF

        first = small(b"abc")
        # The string is kept in x19 and x20 over a call, then handed over.
        main = [w | 19 if w & 31 == 0 else w & ~31 | 20 for w in first]
        call = len(main)
        main += [0, 0xAA1303E0, 0xAA1403E1, 0x94000100, RET]
        outlined = len(main)
        tail = outlined + 17
        for written, expected in ((0xAA0303F3, None), (0xAA0303F5, "abc")):  # MOV x19, x3; MOV x21, x3
            words = list(main) + [0xD503201F] * 16 + [bl(outlined + 16, tail, 0x14000000), written, RET]
            words[call] = bl(call, outlined)
            reader = L.Literals(BASE, words, [BASE, BASE + 4 * outlined, BASE + 4 * tail])
            found = reader.text(BASE + 4 * (call + 3), 0)
            if expected:
                self.check(found, expected)
            else:
                self.check(found, reason="notConstant")

    def over(self, main, *others):
        """What the last call but one word of `main` is given; a (number, word) goes to one of `others`."""
        starts = [0]
        for body in (main, *others):
            starts.append(starts[-1] + len(body))
        words = [word for body in (main, *others) for word in body]
        words = [word[1] | (starts[1 + word[0]] - at) & 0x3FFFFFF if isinstance(word, tuple) else word
                 for at, word in enumerate(words)]
        reader = L.Literals(BASE, words, [BASE + 4 * start for start in starts[:-1]])
        return reader.text(BASE + 4 * (len(main) - 2), 0)

    def test_a_zero_in_the_error_register(self):
        # The first word is in x21 over a call of a function of another image, which can leave an error there.
        def over(text):
            words = small(text)
            first = [word | 21 for word in words[:4]]
            return answer(first + [0x94000200, 0xAA1503E0] + words[4:])

        self.check(over(b""), reason="notConstant")
        self.check(over(b"code"), "code")

    def test_a_frame_word_whose_address_a_call_is_given(self):
        # The string is at sp+16 over a call that is given sp+16, or sp+32, which is above it.
        for address, expected in ((0x910043E0, None), (0x910083E0, "abc")):
            found = answer(small(b"abc") + [0xA90107E0, address, 0x94000200, 0xA94107E0])
            self.check(found, expected) if expected else self.check(found, reason="notConstant")

    def test_a_tail_of_outlined_code_writes_the_frame(self):
        # The string is kept at sp+16 over a call of a function that ends into one that stores there.
        main = small(b"abc") + [0xA90107E0, (0, 0x94000000), 0xA94107E0, 0x94000100, RET]
        first = [0xD503201F] * 16 + [(1, 0x14000000)]
        self.check(self.over(main, first, [0xF9000BE0, *[0xD503201F] * 16, RET]), reason="notConstant")
        moves = [0xD10083FF, 0xF9000BE0, 0x910083FF, *[0xD503201F] * 16, RET]  # with a frame of its own
        self.check(self.over(main, first, moves), "abc")

    def test_what_follows_a_function_that_loads_its_registers_back(self):
        # The string is in x19 and x20; the called function saves both, loads them and branches on.
        main = [w | 19 if w & 31 == 0 else w & ~31 | 20 for w in small(b"abc")]
        main += [(0, 0x94000000), 0xAA1303E0, 0xAA1403E1, 0x94000100, RET]
        first = [0xA9BE4FF4, 0xAA0003F3, 0xA8C24FF4, (1, 0x14000000)]
        for written, expected in ((0xAA0303F3, None), (0xAA0303F5, "abc")):  # MOV x19, x3; MOV x21, x3
            found = self.over(main, first, [0xD503201F] * 16 + [written, RET])
            self.check(found, expected) if expected else self.check(found, reason="notConstant")

    def test_a_register_that_a_called_function_saves_and_loads_back(self):
        def bl(source, target):
            return 0x94000000 | (target - source) & 0x3FFFFFF

        first = small(b"abc")
        main = [w | 19 if w & 31 == 0 else w & ~31 | 20 for w in first]
        main += [0x9100011F]  # MOV sp, x8: a frame of a size made at run time, so no slot is known
        call = len(main)
        main += [0, 0xAA1303E0, 0xAA1403E1, 0x94000100, RET]
        callee = len(main)
        saves, loads = 0xA9BE4FF4, 0xA8C24FF4  # STP x20, x19, [sp, #-32]!; LDP x20, x19, [sp], #32
        write = [0xAA0003F3, 0xAA0103F4, 0xD63F0100]  # MOV x19, x0; MOV x20, x1; BLR x8
        # Short enough to be read through: one that loads the two back, and one that does not.
        for body, expected in (([saves, *write, loads, RET], "abc"), ([saves, *write, RET], None)):
            words = main + body
            words[call] = bl(call, callee)
            reader = L.Literals(BASE, words, [BASE, BASE + 4 * callee])
            found = reader.text(BASE + 4 * (call + 3), 0)
            self.check(found, expected) if expected else self.check(found, reason="notConstant")

    def test_only_a_64_bit_move_carries_a_word_of_a_made_string(self):
        stored = b"abcdefghijklmnopqrst\0"
        make = formed(0, DATA) + formed(1, 20) + [0x52800022]  # the address, the count, ASCII
        target = BASE + 4 * (len(make) + 0x200)

        def made(moves):
            words = make + [0x94000200, *moves, 0x94000100, RET]
            reader = L.Literals(BASE, words, [BASE], symbol_of=lambda at: L.D.STRING_LITERAL if at == target else None,
                                section=lambda at, length: stored[at - DATA:at - DATA + length])
            return reader.text(BASE + 4 * (len(words) - 2), 0)

        to_x8, back, back_low = 0xAA0103E8, 0xAA0803E1, 0x2A0803E1  # MOV x8, x1; MOV x1, x8; MOV w1, w8
        self.check(made([]), "abcdefghijklmnopqrst")
        self.check(made([to_x8, back]), "abcdefghijklmnopqrst")
        for moves in ([0x2A0103E1], [0x2A0003E0], [to_x8, back_low]):  # MOV w1, w1; MOV w0, w0
            self.check(made(moves), reason="notConstant")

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

    def test_a_word_that_many_instructions_form(self):
        add = 0x91000000  # ADD x0, x0, #0
        self.check(answer(small(b"abc") + [add] * 60), "abc")
        self.check(answer(small(b"abc") + [add] * 61), reason="notConstant")
        self.check(answer([0xD2800000] + [add] * 90 + small(b"abc")), "abc")  # formed anew


# A callee whose String arguments the truth can name: {first register: the parameter}. `key` is a title
# (a LocalizedStringKey), `id` a scene's; any other parameter is `label:Type`, as the truth names it.
TAKES = {
    "LocalizedStringKey.init(stringLiteral:)": {0: "key"},
    "Image.init(systemName:)": {0: "systemName:Image"},
    "Label<>.init(_:systemImage:)": {4: "systemImage:Label"},
    "WindowGroup.init(id:title:lazyContent:)": {0: "id"},
    "WindowGroup.init(_:id:content:)": {4: "id"},
    "WindowGroup.init(_:id:makeContent:)": {4: "id"},
    "Window.init(_:id:content:)": {4: "id"},
    "Child.init(label:)": {0: "label:Child"},
    "LanternBadge.init(colour:)": {0: "colour:LanternBadge"},
}
PRINT = {1: " ", 3: "\n"}  # separator and terminator of `print(_:separator:terminator:)`
TITLED = ("Text", "Button", "Toggle", "Label")


def expected(document: dict) -> dict:
    """{function: {parameter: the literals of the source, in its order}} from a truth file."""
    found: dict = {}

    def passes(n, where):
        for type_name, label, text in n.get("passes", []):
            if label:
                parameter = "id" if label == "id" else f"{label}:{type_name}"
            elif type_name in TITLED or type_name in ("WindowGroup", "Window", "navigationTitle"):
                parameter = "key"
            else:
                continue
            for function in where:
                found.setdefault(function, {}).setdefault(parameter, []).append(text)

    def node(n, where):
        if n["kind"] in ("if", "switch"):
            for branch in [n.get("then"), n.get("else")] if n["kind"] == "if" else n["cases"]:
                for child in branch:
                    node(child, where)
            return
        if n["kind"] == "either":  # one of two values that the body swaps or assigns
            for child in n["of"]:
                node(child, where)
            return
        passes(n, where)
        inner = n.get("closure") or n.get("labelClosure")
        for child in n.get("children", []):  # a closure with no function of its own is inside its caller
            node(child, (inner,) if inner else where)
        for modifier in n["modifiers"]:
            for child in modifier.get("children", []):
                node(child, (modifier["closure"],) if modifier.get("closure") else where)

    found["unplaced"] = [("id" if l == "id" else f"{l}:{t}" if l else "key", text)
                         for t, l, text in document["unplaced"]]
    for view in document["views"]:
        for n in view["content"]:
            node(n, (view["body"] or view["witness"],))
    app = document["app"]
    root = (app["body"] or app["witness"],)
    for scene in app["scenes"] + app["dropped"]:
        if "holder" not in scene:
            passes(scene, root)
        inner = scene.get("closure")
        for n in scene.get("content", scene.get("children", [])):
            node(n, (inner,) if inner else root)
    return found


def judge(stated: list, wanted: dict) -> dict:
    """`stated` holds (function, call, callee, register, text), in the order of the calls. A text is right
    when its callee takes that parameter in these registers and the function has it there, later than
    the one before; wrong when the callee is known and that is not so; else it is not checked."""
    result: dict = {"right": [], "wrong": [], "not checked": []}
    reached: dict = {}
    for row in stated:
        function, _, callee, register, text = row
        if callee == "print(_:separator:terminator:)":
            result["right" if PRINT.get(register) == text else "wrong"].append(row)
        elif callee not in TAKES or function not in wanted:
            result["not checked"].append(row)
        else:
            parameter = TAKES[callee].get(register)
            texts = wanted[function].get(parameter, [])
            start = reached.get((function, parameter), 0)
            if text in texts[start:]:
                reached[function, parameter] = texts.index(text, start) + 1
                result["right"].append(row)
            elif (parameter, text) in wanted.get("unplaced", []):  # a helper's, put into this function
                result["not checked"].append(row)
            else:
                result["wrong"].append(row)
    return result


def stated(name: str, reader) -> list:
    """Every text that the reader gives at a call of an image, with the callee's name."""
    symbols = json.loads((HERE / "truth" / "symbols" / f"{name}.json").read_text())
    rows = []
    for start in reader.starts:
        for call in reader.calls(start):
            target = reader.flow.ops[(call - reader.base) // 4][3]
            imported = None if target is None else reader.flow.symbol_of(target)
            callee = IMPORTS.get(imported) if imported else symbols.get(hex(target)) if target is not None else None
            for register in range(8):
                found = reader.text(call, register)
                if found["state"] == "text":
                    rows.append((hex(start), call, callee, register, found["text"]))
    return rows


# The imported callees of TAKES and `print`, by symbol, as `swift-demangle --simplified` names them.
IMPORTS = {
    "$s7SwiftUI11WindowGroupV2id5title11lazyContentACyxGSSSg_AA4TextVSgxyctcfC":
        "WindowGroup.init(id:title:lazyContent:)",
    "$s7SwiftUI11WindowGroupV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC":
        "WindowGroup.init(_:id:content:)",
    "$s7SwiftUI11WindowGroupV_2id7contentACyxGAA4TextV_SSxyXEtcfC":
        "WindowGroup.init(_:id:content:)",
    "$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC":
        "LocalizedStringKey.init(stringLiteral:)",
    "$s7SwiftUI5ImageV10systemNameACSS_tcfC":
        "Image.init(systemName:)",
    "$s7SwiftUI5LabelVA2A4TextVRszAA5ImageVRs_rlE_06systemE0ACyAeGGAA18LocalizedStringKeyV_SStcfC":
        "Label<>.init(_:systemImage:)",
    "$s7SwiftUI6WindowV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC":
        "Window.init(_:id:content:)",
    "$ss5print_9separator10terminatoryypd_S2StF":
        "print(_:separator:terminator:)",
}


class CallTests(unittest.TestCase):
    # (right, wrong, not checked) of each build.
    COUNTS = {
        "forms-arm64e": (14, 0, 9),
        "forms-o": (14, 0, 9),
        "forms-onone": (15, 0, 5),
        "forms-osize": (9, 0, 8),
        "shelf-arm64e": (14, 0, 0),
        "shelf-o": (14, 0, 0),
        "shelf-onone": (13, 0, 2),
        "shelf-osize": (12, 0, 0),
        "views-arm64e": (12, 0, 1),
        "views-o": (12, 0, 1),
        "views-onone": (15, 0, 3),
        "views-osize": (11, 0, 1),
        "words-arm64e": (8, 0, 0),
        "words-o": (8, 0, 0),
        "words-onone": (9, 0, 0),
        "words-osize": (8, 0, 0),
    }

    def test_each_text_is_an_argument_of_its_call(self):
        for name, counts in self.COUNTS.items():
            reader = L.Literals.from_image((HERE / "images" / f"{name}.macho").read_bytes())
            result = judge(stated(name, reader), expected(json.loads((HERE / "truth" / f"{name}.json").read_text())))
            self.assertEqual(result["wrong"], [], name)
            self.assertEqual(tuple(len(result[k]) for k in ("right", "wrong", "not checked")), counts, name)

    def two_calls(self, registers):
        """Two calls in a function at BASE; `registers` are the first registers of each call's Strings."""
        words = []
        for held in registers:
            for first, text in held:
                value = small(text)
                words += [w & ~31 | first + (w & 31) for w in value]
            words.append(0x94000100)
        return L.Literals(BASE, words + [RET], [BASE])

    def test_two_calls_whose_texts_are_swapped_fail(self):
        reader = self.two_calls([[(0, b"one")], [(0, b"two")]])
        rows = [("f", call, "LocalizedStringKey.init(stringLiteral:)", 0, reader.text(call, 0)["text"])
                for call in reader.calls(BASE)]
        self.assertEqual([len(judge(rows, {"f": {"key": ["one", "two"]}})[k]) for k in ("right", "wrong")], [2, 0])
        self.assertEqual([len(judge(rows, {"f": {"key": ["two", "one"]}})[k]) for k in ("right", "wrong")], [1, 1])

    def test_one_call_with_two_strings(self):
        reader = self.two_calls([[(0, b"id-text"), (4, b"glyph")]])
        call = reader.calls(BASE)[0]
        rows = [("f", call, callee, register, reader.text(call, register)["text"])
                for callee, register in (("Window.init(_:id:content:)", 4), ("Image.init(systemName:)", 0))]
        right = {"f": {"id": ["glyph"], "systemName:Image": ["id-text"]}}
        self.assertEqual(len(judge(rows, right)["right"]), 2)
        swapped = {"f": {"id": ["id-text"], "systemName:Image": ["glyph"]}}
        self.assertEqual(len(judge(rows, swapped)["wrong"]), 2)


if __name__ == "__main__":
    unittest.main()
