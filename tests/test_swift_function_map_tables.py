"""The reference reader of the function map against every committed table; no external tools."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-function-map'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


E = load('swift_map_expected', 'fixtures/swift-function-map/expected.py')
T = load('swift_map_truth', 'tests/swift_function_map_truth.py')
R = E.load_reader()
DIGESTS = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))
COMPILED = E.compiled(FIXTURES)


def of_compiler(name):
    """The key in the tables of an image that has a truth file."""
    return name if name in COMPILED else 'metadata/' + name


def value_at(document, pointer):
    """The value at a JSON pointer, or None when it is not there."""
    for part in pointer.split('/')[1:]:
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(document, list):
            document = document[int(part)] if int(part) < len(document) else None
        else:
            document = document.get(part) if isinstance(document, dict) else None
    return document


class TableTests(unittest.TestCase):
    def test_every_image_gives_the_committed_digest(self):
        self.assertEqual(len(DIGESTS['images']), 41)
        for name, expected in DIGESTS['images'].items():
            with self.subTest(name):
                self.assertEqual(E.M.outcome(R, E.image(name))[0], expected)

    def test_compiled_images_give_the_committed_documents(self):
        self.assertEqual(len(COMPILED), 9)
        self.assertEqual(sorted(path.stem for path in (FIXTURES / 'expected').glob('*.json')), COMPILED)
        for name in COMPILED:
            with self.subTest(name):
                self.assertEqual(E.M.outcome(R, E.image(name))[1],
                                 (FIXTURES / 'expected' / (name + '.json')).read_bytes())

    def test_every_compiled_swift_image_matches_the_compiler(self):
        self.assertEqual(len(T.image_names()), 25)
        for name in T.image_names():
            with self.subTest(name):
                document = R.read_image(E.image(of_compiler(name)))
                self.assertEqual(T.compare(document, T.load_truth(name), name), [])

    def test_cases_worked_out_by_hand(self):
        cases = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))['cases']
        self.assertEqual(len(cases), 386)
        self.assertEqual([case['name'] for case in cases], list(DIGESTS['cases']))
        for case in cases:
            with self.subTest(case['name'], rule=case['rule']):
                data = E.M.changed(E.image(case['image']), case.get('edits', []), case.get('length'))
                result, document = E.M.outcome(R, data)
                self.assertEqual(result, DIGESTS['cases'][case['name']])
                if 'refusal' in case:
                    self.assertEqual(result, case['refusal'])
                    continue
                found = json.loads(document)
                for pointer, value in case['values']:
                    self.assertEqual(value_at(found, pointer), value, pointer)

    def test_the_case_generator_gives_the_committed_files(self):
        """cases.py needs no tool: it runs in a folder that holds only what it reads."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / 'swift-function-map'
            metadata = Path(temporary) / 'swift-runtime-metadata'
            folder.mkdir()
            metadata.mkdir()
            shutil.copy(FIXTURES / 'cases.py', folder)
            shutil.copy(E.METADATA / 'image_builder.py', metadata)
            subprocess.run([sys.executable, '-B', 'cases.py'], cwd=folder, check=True, capture_output=True)
            images = sorted(path.name for path in (folder / 'images').iterdir())
            self.assertEqual(images, sorted(path.name for path in (FIXTURES / 'images').glob('synthetic-*.macho')))
            for path in ['cases.json', *('images/' + name for name in images)]:
                with self.subTest(path):
                    self.assertEqual((folder / path).read_bytes(), (FIXTURES / path).read_bytes())

    def test_changed_copies(self):
        self.assertEqual(len(DIGESTS['changed']), 520)
        for name, offset, written, expected in DIGESTS['changed']:
            with self.subTest(name, offset=offset, written=written):
                data = E.M.changed(E.image(name), [[offset, written]])
                self.assertEqual(E.M.outcome(R, data)[0], expected)

    def test_symbols_are_not_read(self):
        """Symbol, string and indirect symbol tables can hold anything without changing a value."""
        swift = {of_compiler(name) for name in T.image_names()}
        for name in DIGESTS['images']:
            data, at, tables = bytearray(E.image(name)), 32, 0
            for _ in range(struct.unpack_from('<I', data, 16)[0]):
                command, size = struct.unpack_from('<II', data, at)
                if command == 2:
                    symbols, count, strings, length = struct.unpack_from('<IIII', data, at + 8)
                    data[symbols:symbols + 16 * count] = b'\xa5' * (16 * count)
                    data[strings:strings + length] = b'Z' * length
                    tables += count
                if command == 0xB:
                    start, count = struct.unpack_from('<II', data, at + 56)
                    data[start:start + 4 * count] = b'\x5a' * (4 * count)
                at += size
            with self.subTest(name):
                self.assertTrue(tables or name not in swift)
                before, after = R.read_image(E.image(name)), R.read_image(bytes(data))
                self.assertTrue(before['image'].pop('sha256') != after['image'].pop('sha256') or not tables)
                self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()
