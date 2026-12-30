"""The comparer of function map documents with the compiler's truth notices every changed value."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / 'fixtures/swift-function-map/expected'
spec = importlib.util.spec_from_file_location('swift_function_map_truth', ROOT / 'tests/swift_function_map_truth.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

# What the top of the comparer says it cannot check, as far as a document holds it.
UNCHECKED = {
    'image.swiftABI', 'image.swiftLanguage', 'image.pointers.formats', 'image.pointers.importCount',
    'image.pointers.importsFormat',
}


def other(value):
    """A different value of the same form."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, str):
        return hex(int(value, 16) + 4) if value.startswith('0x') else value + 'x'
    return {'x': 'x'} if isinstance(value, dict) else ['x']


def changes(holder, where=''):
    """Makes each single change below `holder` in turn, yields its place, then undoes it."""
    listed = isinstance(holder, list)
    for key, value in list(enumerate(holder) if listed else holder.items()):
        place = where if listed else f'{where}.{key}'.lstrip('.')
        if isinstance(value, (dict, list)) and value:
            yield from changes(value, place)
        else:
            holder[key] = other(value)
            yield place
            holder[key] = value
        del holder[key]
        yield place
        if listed:
            holder.insert(key, value)
            holder.insert(key, copy.deepcopy(value))
            yield place
            del holder[key]
        else:
            holder[key] = value


def parts(want, document):
    """Both documents cut to one record of one list, so that thousands of comparisons stay quick."""
    for key, value in document.items():
        if isinstance(value, list) and value:
            for wanted, record in zip(want[key], value, strict=True):
                yield {key: [wanted]}, {key: [record]}
        else:
            yield {key: want[key]}, {key: value}


class ComparerTests(unittest.TestCase):
    def test_every_value_counts(self):
        names = [name for name in T.image_names() if (EXPECTED / (name + '.json')).exists()]
        self.assertEqual(len(names), 9)
        missed = set()
        for name in names:
            document = json.loads((EXPECTED / (name + '.json')).read_text(encoding='utf-8'))
            truth = T.load_truth(name)
            self.assertEqual(T.compare(document, truth, name), [], name)
            for want, part in parts(T.expected(truth), document):
                with mock.patch.object(T, 'expected', new=lambda _: want):
                    missed.update(place for place in changes(part) if not T.compare(part, truth, name))
        self.assertEqual(missed, UNCHECKED)


if __name__ == '__main__':
    unittest.main()
