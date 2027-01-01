"""The four requirement sentences are part of the handoff format.

A program that imports a bound review request compares the whole list word for word.
These literals change only together with that program."""
import json
from pathlib import Path
import re
import unittest

from airs.bridge import make_handoff

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = [
    "Verify architecture and selected-slice SHA-256 before applying an address to an open image.",
    "Use UUID as additional image identity when present; a matching filename is insufficient.",
    "Addresses are preferred unslid VM addresses; apply a verified runtime slide only in a runtime-aware adapter.",
    "This export defines a proposed adapter contract. It does not assume an existing MacScope GUI deep link or import command.",
]


class HandoffRequirementTests(unittest.TestCase):
    def test_python_export_states_them(self):
        report = json.loads((ROOT / 'examples/mixed.audit.json').read_text())
        handoff = make_handoff(report, report['findings'][0]['id'])
        self.assertEqual(handoff['requirements'], REQUIREMENTS)

    def test_native_projection_states_them(self):
        source = (ROOT / 'native/Sources/AIRSEntitlements/BoundReviewRequest.swift').read_text()
        body = re.search(r'private static let requirements = \[(.*?)\]\n', source, re.S)
        self.assertIsNotNone(body)
        self.assertEqual([json.loads(item) for item in re.findall(r'"(?:\\.|[^"\\])*"', body[1])], REQUIREMENTS)

    def test_published_example_states_them(self):
        example = json.loads((ROOT / 'examples/selected.macscope-handoff.json').read_text())
        self.assertEqual(example['requirements'], REQUIREMENTS)


if __name__ == '__main__':
    unittest.main()
