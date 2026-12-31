"""The committed table of instruction effects matches the module."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('effects_expected', ROOT / 'fixtures/arm64-effects/expected.py')
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


class EffectTableTests(unittest.TestCase):
    def test_committed_table_matches_the_module(self):
        self.assertEqual(E.table(), json.loads(E.TABLE.read_text(encoding='ascii')))


if __name__ == '__main__':
    unittest.main()
