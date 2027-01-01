"""The reference reader of the static data against every committed table; no external tools."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-static-data'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CASES = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))
LISTS = {'records': lambda row: row['address'], 'references': lambda row: f"{row['record']}+{row['offset']}"}


def order(key):
    return [int(part, 0) for part in key.split('+')]


def stated(case):
    """The document that a case states, without `image`: that of its image with what differs."""
    document = dict(CASES['images'][case['image']])
    for key, value in case['differs'].items():
        if key in LISTS:
            rows = {LISTS[key](row): row for row in document[key]}
            rows.update(value)
            document[key] = [rows[name] for name in sorted(rows, key=order) if rows[name] is not None]
        elif key == 'importedLayouts' and value is None:
            del document[key]
        else:
            document[key] = value
    return document


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = load('swift_static_cases', 'fixtures/swift-static-data/cases.py')
        cls.M = load('swift_metadata_expected', 'fixtures/swift-runtime-metadata/expected.py')
        cls.R = cases.reader_of_the_static_data()
        cls.digests = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))

    def image(self, name):
        return (FIXTURES / 'images' / f'{name}.macho').read_bytes()

    def test_every_image_gives_the_committed_digest(self):
        for name, expected in self.digests['images'].items():
            with self.subTest(name):
                self.assertEqual(self.M.outcome(self.R, self.image(name))[0], expected)

    def test_cases_worked_out_by_hand(self):
        self.assertEqual([case['name'] for case in CASES['cases']], list(self.digests['cases']))
        for case in CASES['cases']:
            with self.subTest(case['name'], rule=case['rule']):
                data = self.M.changed(self.image(case['image']), case['edits'])
                result, written = self.M.outcome(self.R, data)
                self.assertIsNotNone(written, result)
                found, expected = json.loads(written), stated(case)
                found.pop('image')
                for key in sorted(set(found) | set(expected)):
                    self.assertEqual(found.get(key), expected.get(key), key)
                self.assertEqual(result, self.digests['cases'][case['name']])

    def test_likely_counts_apart(self):
        """§7.1: a case says whether what is likely in it is right; no compiled image has any."""
        found = {}
        for case in CASES['cases']:
            counts = case.get('differs', {}).get('counts', {})
            self.assertEqual('likely' in case, 'likely' in counts, case['name'])
            if 'likely' in case:
                found[case['likely']] = found.get(case['likely'], 0) + counts['likely']
        self.assertEqual(found, {'right': 1, 'wrong': 4})
        for path in (FIXTURES / 'expected').glob('*.json'):
            self.assertNotIn('likely', json.loads(path.read_text(encoding='utf-8'))['counts'], path.name)

    def test_changed_copies(self):
        self.assertGreaterEqual(len(self.digests['changed']), 400)
        for name, offset, written, expected in self.digests['changed']:
            with self.subTest(name, offset=offset, written=written):
                data = self.M.changed(self.image(name), [[offset, written]])
                self.assertEqual(self.M.outcome(self.R, data)[0], expected)


class CaseTests(unittest.TestCase):
    def test_the_case_generator_gives_the_committed_files(self):
        """cases.py needs no tool: it runs in a folder that holds only what it reads."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / 'swift-static-data'
            metadata = Path(temporary) / 'swift-runtime-metadata'
            folder.mkdir()
            metadata.mkdir()
            for path in FIXTURES.glob('*cases.py'):
                shutil.copy(path, folder)
            shutil.copy(ROOT / 'fixtures/swift-runtime-metadata/image_builder.py', metadata)
            subprocess.run([sys.executable, '-B', 'cases.py'], cwd=folder, check=True, capture_output=True)
            images = sorted(path.name for path in (folder / 'images').iterdir())
            self.assertEqual(images, sorted(path.name for path in (FIXTURES / 'images').glob('synthetic-*.macho')))
            for path in ['cases.json', *('images/' + name for name in images)]:
                with self.subTest(path):
                    self.assertEqual((folder / path).read_bytes(), (FIXTURES / path).read_bytes())


if __name__ == '__main__':
    unittest.main()
