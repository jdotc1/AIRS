"""The committed dispatch slot documents agree with the compiler, and the scorer notices what does not."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('swift_dispatch_slots_truth', ROOT / 'tests/swift_dispatch_slots_truth.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
OLDER_GAPS = {'conformance descriptor not linked', 'merged globals, which this script does not take apart'}


class DispatchSlotTruthTests(unittest.TestCase):
    def test_no_answer_is_wrong(self):
        for name in T.image_names():
            with self.subTest(image=name):
                gaps = T.load_truth(name)['gaps']
                if name.endswith('-macos11'):
                    # What the older target links and the truth script does not take apart; every row of the
                    # chained build is in the truth all the same.
                    self.assertLessEqual({gap['what'] for gap in gaps}, OLDER_GAPS)
                else:
                    self.assertEqual(gaps, [])
                result = T.score(T.document_of(name), T.load_truth(name))
                self.assertEqual(result['wrong'], [])
                self.assertEqual(sum(counts['missing'] for counts in result['counts'].values()), 0)

    def test_the_readme_states_the_answers(self):
        self.assertIn(T.table(T.image_names()), (T.FIXTURES / 'README.md').read_text())

    def test_a_changed_slot_or_extent_is_wrong(self):
        for name in ('classes-onone', 'protocols-o'):
            truth, original = T.load_truth(name), T.document_of(name)
            seen = set()
            for index, slot in enumerate(original['slots']):
                key = slot['tableKind'], slot.get('role'), slot['content']
                if slot['state'] != 'proven' or key in seen:
                    continue
                seen.add(key)
                for changed_key, value in (('offset', slot['offset'] + 4096), ('content', 'other'), ('role', 'other')):
                    changed = copy.deepcopy(original)
                    changed['slots'][index][changed_key] = value
                    self.assertTrue(T.score(changed, truth)['wrong'], (name, slot, changed_key))
                changed = copy.deepcopy(original)
                del changed['slots'][index]
                self.assertTrue(T.score(changed, truth)['wrong'], (name, slot))
            for index, table in enumerate(original['tables']):
                for key in ('address', 'start', 'end'):
                    if key in table:
                        changed = copy.deepcopy(original)
                        changed['tables'][index][key] = hex(int(table[key], 16) + 8)
                        self.assertTrue(T.score(changed, truth)['wrong'], (name, table, key))


if __name__ == '__main__':
    unittest.main()
