"""The comparer of Swift metadata documents with the compiler's truth notices every changed value."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / 'fixtures/swift-runtime-metadata/expected'
spec = importlib.util.spec_from_file_location('swift_truth', ROOT / 'tests/swift_metadata_truth.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

# Values that the truth cannot give (listed at the top of the comparer): changing one to another
# value of the same form is not noticed. Removing one is, except where the key is optional.
UNCHECKED = {
    'conformances.witnessTable', 'image.pointers.importCount', 'image.pointers.importsFormat',
    'protocols.requirements.default', 'types.accessor',
}
SHAPE = 'any Older.One<Self.Older.One.A == '
UNCHECKED_VALUES = {
    # The place of a function and of a shape without a symbol, and the shape's name.
    ('older', 'types.fields.type.references.address', '0x5850'),
    ('older', 'types.fields.type.references.address', '0x58f0'),
    ('older', 'types.fields.type.references.address', '0x620c'),
    ('older', 'types.fields.type.references.name', SHAPE + 'A>'),
    # Texts that the official tool could not be asked for.
    ('older', 'types.fields.type.text', SHAPE + 'Swift.Int>'),
    ('older', 'types.fields.type.text', '(' + SHAPE + 'Swift.String>)?'),
    ('older', 'types.fields.type.text', '[' + SHAPE + 'Swift.Int>]'),
    ('client', 'types.fields.type.text', 'Library.Crate<Library.Crate<Swift.Int>>'),
}
OPTIONAL = {'image.pointers.importsFormat'}


def leaves(value, where=()):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from leaves(inner, (*where, key))
    elif isinstance(value, list) and value:
        for index, inner in enumerate(value):
            yield from leaves(inner, (*where, index))
    else:
        yield where, value


def other(value):
    """A different value of the same form."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, str):
        return hex(int(value, 16) + 4) if value.startswith('0x') else value + 'x'
    return ['x']


def place(where):
    return '.'.join(part for part in where if isinstance(part, str))


class ComparerTests(unittest.TestCase):
    def check(self, name):
        document = T.stated_by_v1(json.loads((EXPECTED / (name + '.json')).read_text(encoding='utf-8')))
        truth = T.load_truth(name)
        self.assertEqual(T.compare(document, truth), [])
        missed, kept = set(), set()
        for where, value in list(leaves(document)):
            holder = document
            for part in where[:-1]:
                holder = holder[part]
            key = where[-1]
            holder[key] = other(value)
            if not T.compare(document, truth) and place(where) not in UNCHECKED:
                missed.add((name, place(where), value))
            if isinstance(holder, dict):
                del holder[key]
                if not T.compare(document, truth):
                    kept.add(place(where))
            holder[key] = value
        return missed, kept

    def test_every_value_counts(self):
        missed, kept = set(), set()
        for name in ('library', 'client', 'older', 'legacy'):
            for total, found in zip((missed, kept), self.check(name)):
                total |= found
        self.assertEqual(missed, UNCHECKED_VALUES)
        self.assertLessEqual(kept, OPTIONAL)

    def test_lists_count(self):
        document = T.stated_by_v1(json.loads((EXPECTED / 'library.json').read_text(encoding='utf-8')))
        truth = T.load_truth('library')
        for key, value in document.items():
            if not isinstance(value, list) or not value:
                continue
            for label, change in (('dropped', lambda rows: rows.pop()), ('reversed', lambda rows: rows.reverse()),
                                  ('twice', lambda rows: rows.insert(0, copy.deepcopy(rows[0])))):
                if label == 'reversed' and len(value) == 1:
                    continue
                changed = copy.deepcopy(document)
                change(changed[key])
                with self.subTest(key, change=label):
                    self.assertTrue(T.compare(changed, truth))
        added = copy.deepcopy(document)
        added['types'][0]['note'] = 'x'
        self.assertTrue(T.compare(added, truth))
        same = copy.deepcopy(document)
        same['types'][1]['private'] = False
        self.assertTrue(T.compare(same, truth))

    def test_command_line(self):
        def run(*arguments):
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                status = T.main(list(arguments))
            return status, bool(output.getvalue()), bool(errors.getvalue())

        good = str(EXPECTED / 'library.json')
        self.assertEqual(run(good, 'library'), (0, False, False))
        self.assertEqual(run(good, 'legacy'), (1, True, False))
        self.assertEqual(run(good), (2, False, True))
        with tempfile.TemporaryDirectory() as directory:
            broken = Path(directory) / 'broken.json'
            broken.write_text('{')
            self.assertEqual(run(str(broken), 'library'), (2, False, True))


if __name__ == '__main__':
    unittest.main()
