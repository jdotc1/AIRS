"""The reference reader of Swift runtime metadata against every committed table; no external tools."""
import importlib.util
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-runtime-metadata'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


E = load('swift_expected', 'fixtures/swift-runtime-metadata/expected.py')
T = load('swift_truth', 'tests/swift_metadata_truth.py')
R = E.load_reader()
DIGESTS = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))
COMPILED = T.image_names()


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
    def test_compiled_images_match_the_compiler_and_the_committed_documents(self):
        self.assertEqual(len(COMPILED), 17)
        for name in COMPILED:
            with self.subTest(name):
                result, document = E.outcome(R, E.image(name))
                self.assertEqual(result, DIGESTS['images'][name])
                self.assertEqual(document, (FIXTURES / 'expected' / (name + '.json')).read_bytes())
                self.assertEqual(T.compare(json.loads(document), T.load_truth(name)), [])

    def test_mangled_names(self):
        result, document = E.outcome(R, E.image('names'))
        self.assertEqual(result, DIGESTS['images']['names'])
        names = json.loads((FIXTURES / 'names.json').read_text(encoding='utf-8'))['names']
        layouts = json.loads(document)['builtinLayouts']
        self.assertEqual(len(layouts), len(names))
        for index, (entry, layout) in enumerate(zip(names, layouts)):
            with self.subTest(index, mangled=entry.get('mangled')):
                for key in ('text', 'declined'):
                    self.assertEqual(layout['type'].get(key), entry.get(key))
                if 'mangled' in entry and 'bytes' not in entry:
                    self.assertEqual(layout['type'].get('mangled'), entry['mangled'])

    def test_cases_worked_out_by_hand(self):
        for table in E.CASES:
            cases = json.loads((FIXTURES / (table + '.json')).read_text(encoding='utf-8'))['cases']
            self.assertEqual([case['name'] for case in cases], list(DIGESTS[table]))
            for case in cases:
                with self.subTest(table, case=case['name'], rule=case['rule']):
                    data = E.changed(E.image(case['image']), case.get('edits', []), case.get('length'))
                    result, document = E.outcome(R, data)
                    self.assertEqual(result, DIGESTS[table][case['name']])
                    if 'refusal' in case:
                        self.assertEqual(result, case['refusal'])
                        continue
                    found = json.loads(document)
                    for pointer, value in case['values']:
                        self.assertEqual(value_at(found, pointer), value, pointer)

    def test_changed_copies(self):
        self.assertEqual(len(DIGESTS['changed']), 1000)
        for name, offset, written, expected in DIGESTS['changed']:
            with self.subTest(name, offset=offset, written=written):
                self.assertEqual(E.outcome(R, E.changed(E.image(name), [[offset, written]]))[0], expected)

    def test_symbols_are_not_read(self):
        """Symbol, string and indirect symbol tables can hold anything without changing a value."""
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
                self.assertTrue(tables or name not in COMPILED)
                before, after = R.read_image(E.image(name)), R.read_image(bytes(data))
                self.assertTrue(before['image'].pop('sha256') != after['image'].pop('sha256') or not tables)
                self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()
