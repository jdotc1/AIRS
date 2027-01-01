"""Runtime names of classes (dispatch slots contract §3.5) against the symbols of the twins; no external tools."""
import importlib.util
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-class-names'
spec = importlib.util.spec_from_file_location('swift_class_names_under_test',
                                              ROOT / 'scripts/swift_dispatch_slots_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
KEYS = ('runtimeName', 'runtimeNameReason', 'runtimeNameDetailReason', 'privateDiscriminator',
        'enclosingPrivateDiscriminator', 'enclosing')
NAMES = ('names-arm64e', 'names-o', 'names-o-macos11', 'names-onone')


def image(name):
    return (FIXTURES / 'images' / f'{name}.macho').read_bytes()


class ClassNameTests(unittest.TestCase):
    def test_committed_documents(self):
        self.assertEqual(sorted(p.stem for p in (FIXTURES / 'images').glob('*.macho')), list(NAMES))
        for name in NAMES:
            with self.subTest(name):
                committed = (FIXTURES / 'expected' / f'{name}.json').read_bytes()
                self.assertEqual(R.canonical(R.read_dispatch_slots(image(name))), committed)

    def test_names_agree_with_the_symbols_of_the_twin(self):
        for name in NAMES:
            with self.subTest(name):
                truth = json.loads((FIXTURES / 'truth' / f'{name}.json').read_text())
                document = R.read_dispatch_slots(image(name))
                rows = {a: t for t in document['types'] if t['kind'] == 'class' for a in t.get('metadata', ())}
                self.assertEqual(sorted(rows), sorted(truth['classes']))
                for address, text in truth['classes'].items():
                    row = rows[address]
                    self.assertIn(row['runtimeName'], truth['classData'])
                    if not row['runtimeName'].startswith('_Tt') or '(extension in ' in text:
                        self.assertNotIn('privateDiscriminator', row)
                        self.assertNotIn('enclosingPrivateDiscriminator', row)
                        self.assertNotIn('enclosing', row)
                        continue
                    self.assertNotIn('runtimeNameDetailReason', row, text)
                    found = re.findall(r' in (_[0-9A-F]{32})\)', text)
                    own = re.search(r'\(\w+ in (_[0-9A-F]{32})\)$', text)
                    self.assertEqual(row.get('privateDiscriminator'), own[1] if own else None, text)
                    self.assertEqual(row.get('enclosingPrivateDiscriminator'),
                                     found[-1] if found and not own else None, text)
                    self.assertEqual('enclosing' in row, re.search(r' #\d+ in ', text) is not None, text)
                    if 'enclosing' in row:
                        self.assertIn('_TtC', row['runtimeName'])
                        self.assertIn(row['enclosing'], row['runtimeName'])
                by_name = {truth['classes'][a].split('.')[-1]: r for a, r in rows.items()}
                # A public and a private class in one private struct: the names mark the struct only, in both.
                shown, kept = by_name['Shown'], by_name['Kept']
                self.assertNotIn('privateDiscriminator', shown)
                self.assertNotIn('privateDiscriminator', kept)
                self.assertEqual(shown['enclosingPrivateDiscriminator'], kept['enclosingPrivateDiscriminator'])
                twins = {r['privateDiscriminator'] for r in rows.values() if r['runtimeName'].endswith('4Twin')}
                self.assertEqual(len(twins), 2)
                generic = [t for t in document['types'] if t.get('runtimeNameReason') == 'generic']
                self.assertEqual(len(generic), 1)

    def test_changed_copies(self):
        for case in json.loads((FIXTURES / 'cases.json').read_text()):
            with self.subTest(case['name']):
                data = bytearray(image(case['image']))
                for at, written in case['edits']:
                    data[at:at + len(written) // 2] = bytes.fromhex(written)
                row = next(t for t in R.read_dispatch_slots(bytes(data))['types'] if t['address'] == case['type'])
                self.assertEqual({k: row[k] for k in KEYS if k in row}, case['keys'])

    def test_grammar_refuses(self):
        good = '_TtCF5Names5plainFSiPs9AnyObject_L_10InFunction'
        self.assertEqual(R.name_detail(good, 'Names.InFunction')['enclosing'], 'F5Names5plainFSiPs9AnyObject_')
        for name in (good[:-1], good + 'x', '_TtC5Names03abc', '_TtC9999999Names1A', '_TtC5Names1\u00e9',
                     '_TtCF5Names1f' + 'M' * 80 + 'SiL_1A'):
            with self.subTest(name):
                self.assertEqual(R.name_detail(name, 'Names.InFunction'), {'runtimeNameDetailReason': 'nameGrammar'})
        self.assertEqual(R.name_detail('ChosenName', 'Names.Renamed'), {})
        self.assertEqual(R.name_detail('_TtGC5Names3BoxSi_', 'Names.Box'),
                         {'enclosingPrivateDiscriminator': None, 'enclosing': None})


if __name__ == '__main__':
    unittest.main()
