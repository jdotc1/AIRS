"""The committed static data documents agree with the compiler, and the scorer notices what does not."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-static-data'
spec = importlib.util.spec_from_file_location('swift_static_data_truth', ROOT / 'tests/swift_static_data_truth.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def document(name):
    return json.loads((FIXTURES / 'expected' / f'{name}.json').read_text())


def not_covered(record, truth):
    """Whether the truth of the image does not list the records of this kind."""
    return record.get('kind') in T.COVERED and record['kind'] not in truth.get('covers', ())


class StaticDataTruthTests(unittest.TestCase):
    def test_no_answer_is_wrong(self):
        for name in T.image_names():
            with self.subTest(image=name):
                self.assertEqual(T.load_truth(name)['gaps'], [])
                self.assertEqual(T.score(document(name), T.load_truth(name))['wrong'], [])

    def test_the_readme_states_the_answers(self):
        self.assertIn(T.table(T.image_names()), (FIXTURES / 'README.md').read_text())

    def test_ranges_place_the_metadata_that_the_compiler_wrote(self):
        kinds = {'typeDescriptor': 'nominal type descriptor', 'protocolDescriptor': 'protocol descriptor',
                 'conformanceDescriptor': 'protocol conformance descriptor', 'witnessTable': 'protocol witness table'}
        for name in T.image_names():
            with self.subTest(image=name):
                found = {(start['address'], kinds[start['kind']]) for item in document(name)['unclaimed']
                         for start in item.get('metadata', [])}
                # Pointer slots and the runtime's zero-filled caches are named after what they stand for.
                truth = {(symbol['address'], symbol['kind']) for symbol in T.load_truth(name)['symbols']
                         if symbol['kind'] in kinds.values() and symbol['section'] not in ('__DATA_CONST,__got', '__DATA,__bss')}
                # A proven descriptor is a record, and in no range.
                truth -= {(record['address'], kinds['conformanceDescriptor']) for record in document(name)['records']
                          if record.get('kind') == 'conformanceDescriptor'}
                self.assertEqual(found, truth)

    def test_the_readme_states_what_is_unknown(self):
        self.assertIn(T.unknown_table(T.image_names()), (FIXTURES / 'README.md').read_text())

    def test_a_changed_record_is_wrong(self):
        for name in ('closures-onone', 'typenames-osize'):
            truth, original = T.load_truth(name), document(name)
            for index, record in enumerate(original['records']):
                if record['state'] != 'proven' or not_covered(record, truth):
                    continue
                for key, value in (('address', hex(int(record['address'], 16) + 4)), ('end', hex(int(record['end'], 16) + 4)),
                                   ('kind', 'other'), ('section', '__TEXT,__text')):
                    changed = copy.deepcopy(original)
                    changed['records'][index][key] = value
                    self.assertTrue(T.score(changed, truth)['wrong'], (name, record['address'], key))

    def test_a_changed_reference_is_wrong(self):
        for name in ('closures-onone', 'typenames-osize'):
            truth, original = T.load_truth(name), document(name)
            left_out = {r['address'] for r in original['records'] if not_covered(r, truth)}
            for index, item in enumerate(original['references']):
                if item['record'] in left_out:
                    continue
                for key in ('offset', 'address', 'symbol', 'slot'):
                    if key not in item:
                        continue
                    changed = copy.deepcopy(original)
                    value = item[key]
                    changed['references'][index][key] = (value + 1 if isinstance(value, int) else value + 'x' if key == 'symbol'
                                                         else hex(int(value, 16) + 8))
                    self.assertTrue(T.score(changed, truth)['wrong'], (name, item, key))
                changed = copy.deepcopy(original)
                del changed['references'][index]
                self.assertTrue(T.score(changed, truth)['wrong'], (name, item))


if __name__ == '__main__':
    unittest.main()
