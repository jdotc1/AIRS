"""docs/swift/SWIFT_REFERENCES_CONTRACT.md §2.5: witness tables and patterns."""

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


R = load('swift_references_reference', 'scripts/swift_references_reference.py')


class WitnessTableTests(unittest.TestCase):
    def test_every_table_of_a_compiled_image_is_complete(self):
        """The images made by hand hold the cases that are not, and the instantiators ten tables of a protocol in
        another image, whose length is not known (§2.5)."""
        found = imported = 0
        for path in sorted((ROOT / 'fixtures').glob('swift-*/images/*')):
            if path.name.startswith('synthetic-'):
                continue
            for entry in R.read_image(path.read_bytes())['records']:
                if entry['kind'] == 'witnessTable':
                    found += 1
                    if path.parts[-3] == 'swift-static-data-instantiator' and not entry['complete']:
                        self.assertEqual(entry['reasons'], ['noEnd:importedProtocol'], (path.name, entry))
                        imported += 1
                        continue
                    self.assertTrue(entry['complete'], (path.name, entry))
        self.assertGreater(found, 500)
        self.assertEqual(imported, 10)


if __name__ == '__main__':
    unittest.main()
