"""The Swift project's demangling vectors against the metadata reader's decoder: what it states must be what
the Swift demangler prints, and everything else it declines. fixtures/swift-demangle/expected.json says which
lines are which; a change of the decoder that moves one shows up there."""
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'fixtures/swift-demangle'
_SPEC = importlib.util.spec_from_file_location('swift_metadata_reference', ROOT / 'scripts/swift_metadata_reference.py')
M = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = M
_SPEC.loader.exec_module(M)


class Symbols:
    """What the reader needs to name an imported symbol."""

    def __init__(self):
        self.cache = {}

    def work(self, amount):
        pass


def stated(symbol: str):
    """(text, None), or (None, why) where the decoder declines."""
    if not symbol.startswith('$s'):
        return None, 'otherPrefix'
    try:
        found = M.Reader._symbol(Symbols(), symbol)
        if found and found[0] != 'opaqueType' and not (found[1].data[0] == 'root' and found[1].data[3]):
            return found[1].text(), None
        # A symbol that ends in D is the mangling of a type and that letter.
        code = symbol[:-1] if symbol.endswith('D') else symbol
        return M.Machine(code).run('any').text(), None
    except M.Declined as error:
        return None, error.reason


def compared():
    """The accepted, declined and wrong lines of the vectors."""
    found = {'accepted': [], 'declined': {}, 'wrong': []}
    for line in (FOLDER / 'manglings.txt').read_text(encoding='utf-8').splitlines():
        match = None if line.startswith('//') else re.match(r'(\S+)\s+-{1,3}>\s+(.*)', line)
        if not match:
            continue
        symbol, wanted = match[1], match[2].strip()
        text, why = stated(symbol[1:] if symbol.startswith('_$s') else symbol)
        if text is None:
            found['declined'].setdefault(why, []).append(symbol)
        elif text == wanted and text != symbol:
            found['accepted'].append(symbol)
        else:
            found['wrong'].append([symbol, wanted, text])
    return found


class SwiftDemangleVectorTests(unittest.TestCase):
    def test_no_accepted_line_says_something_else(self):
        self.assertEqual(compared()['wrong'], [])

    def test_the_accepted_and_declined_lines_are_the_listed_ones(self):
        found = compared()
        del found['wrong']
        self.assertEqual(found, json.loads((FOLDER / 'expected.json').read_text(encoding='utf-8')))


if __name__ == '__main__':
    unittest.main()
