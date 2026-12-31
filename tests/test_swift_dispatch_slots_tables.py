"""The reference reader of the dispatch slots against every committed table; no external tools."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-dispatch-slots'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CASES = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.G = load('swift_dispatch_cases', 'fixtures/swift-dispatch-slots/cases.py')
        cls.M = load('swift_metadata_expected', 'fixtures/swift-runtime-metadata/expected.py')
        cls.R = cls.G.reader_of_the_dispatch_slots()
        cls.digests = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))

    def image(self, name):
        return (FIXTURES / 'images' / f'{name}.macho').read_bytes()

    def stated(self, case):
        """The document that a case states, without `image`: that of its image with what differs."""
        keys = {'types': lambda row: row['address'], 'tables': self.G.table_key, 'slots': self.G.slot_key}
        document = dict(CASES['images'][case['image']])
        for key, value in case['differs'].items():
            if key in keys:
                rows = {keys[key](row): row for row in document[key]}
                rows.update(value)
                document[key] = sorted((row for row in rows.values() if row is not None), key=self.G.ORDER[key])
            else:
                document[key] = value
        return document

    def check(self, name, data, expected):
        result, written = self.M.outcome(self.R, data)
        self.assertIsNotNone(written, result)
        found = json.loads(written)
        found.pop('image')
        for key in sorted(set(found) | set(expected)):
            self.assertEqual(found.get(key), expected.get(key), f'{name} {key}')
        return result

    def test_every_image_gives_the_committed_digest(self):
        self.assertEqual(sorted(self.digests['images']), sorted(path.stem for path in (FIXTURES / 'images').glob('*.macho')))
        for name, expected in self.digests['images'].items():
            with self.subTest(name):
                self.assertEqual(self.M.outcome(self.R, self.image(name))[0], expected)

    def test_the_hand_made_images(self):
        for name, expected in CASES['images'].items():
            with self.subTest(name):
                self.check(name, self.image(name), expected)

    def test_cases_worked_out_by_hand(self):
        self.assertEqual([case['name'] for case in CASES['cases']], list(self.digests['cases']))
        for case in CASES['cases']:
            with self.subTest(case['name'], rule=case['rule']):
                data = self.M.changed(self.image(case['image']), case['edits'])
                result = self.check(case['name'], data, self.stated(case))
                self.assertEqual(result, self.digests['cases'][case['name']])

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
            folder = Path(temporary) / 'swift-dispatch-slots'
            metadata = Path(temporary) / 'swift-runtime-metadata'
            folder.mkdir()
            metadata.mkdir()
            shutil.copy(FIXTURES / 'cases.py', folder)
            shutil.copy(ROOT / 'fixtures/swift-runtime-metadata/image_builder.py', metadata)
            subprocess.run([sys.executable, '-B', 'cases.py'], cwd=folder, check=True, capture_output=True)
            images = sorted(path.name for path in (folder / 'images').iterdir())
            self.assertEqual(images, sorted(path.name for path in (FIXTURES / 'images').glob('synthetic-*.macho')))
            for path in ['cases.json', *('images/' + name for name in images)]:
                with self.subTest(path):
                    self.assertEqual((folder / path).read_bytes(), (FIXTURES / path).read_bytes())


if __name__ == '__main__':
    unittest.main()
