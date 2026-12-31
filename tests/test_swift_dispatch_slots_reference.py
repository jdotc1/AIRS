"""The reference reader of the dispatch slots: committed documents, accounting and the refusals.

The compiler's truth and the hand-made cases check the values; no external tools are needed here.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-dispatch-slots'
spec = importlib.util.spec_from_file_location('swift_dispatch_slots_under_test',
                                              ROOT / 'scripts/swift_dispatch_slots_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

IMAGES = {path.stem: path.read_bytes() for path in sorted((FIXTURES / 'images').glob('*.macho'))}
COMPILED = [entry['name'] for entry in json.loads((FIXTURES / 'manifest.json').read_text())['images']]
READ = {}


def read(name):
    if name not in READ:
        READ[name] = R.read_dispatch_slots(IMAGES[name])
    return READ[name]


class FixtureTests(unittest.TestCase):
    def test_committed_documents(self):
        for name in COMPILED:
            with self.subTest(name):
                committed = (FIXTURES / 'expected' / (name + '.json')).read_bytes()
                self.assertEqual(R.canonical(read(name)), committed)

    def test_accounting(self):
        """§8.5: the counts agree with the lists, and every word of an extent has exactly one slot."""
        for name in IMAGES:
            with self.subTest(name):
                document = read(name)
                counts, slots = document['counts'], {}
                for slot in document['slots']:
                    if 'offset' in slot:
                        slots.setdefault((slot['table'], slot['tableKind']), []).append(slot['offset'])
                types = {}
                for entry in document['types']:
                    label = entry.get('reason', 'metadata')
                    types[label] = types.get(label, 0) + 1
                self.assertEqual(counts['types'], types)
                for key, listed, kind in (('tables', document['tables'], 'kind'),
                                          ('slots', document['slots'], 'tableKind')):
                    found = {}
                    for entry in listed:
                        found.setdefault(entry[kind], {'proven': 0, 'unknown': 0})[entry['state']] += 1
                    self.assertEqual(counts[key], found)
                for table in document['tables']:
                    if 'end' not in table:
                        continue
                    address = int(table['address'], 16)
                    start = int(table.get('start', table['address']), 16)
                    words = range(start - address, int(table['end'], 16) - address, 8)
                    self.assertEqual(sorted(slots[table['address'], table['kind']]), list(words))

    def test_lines_hold_the_document(self):
        for name in COMPILED:
            with self.subTest(name):
                document = read(name)
                head, *rest = [json.loads(line) for line in R.lines(document).splitlines()]
                self.assertEqual(head.pop('row'), 'image')
                rebuilt = dict(head, types=[], tables=[], slots=[])
                for row in rest:
                    kind = row.pop('row')
                    self.assertEqual(row.pop('image', None), document['image'].get('uuid'))
                    rebuilt[kind + 's'].append(row)
                self.assertEqual(rebuilt, document)

    def run_main(self, arguments):
        output, errors = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = R.main(arguments)
        output.flush()
        return code, output.buffer.getvalue(), errors.getvalue()

    def test_command_line_and_refusals(self):
        path = str(FIXTURES / 'images/classes-o.macho')
        self.assertEqual(self.run_main([path, '--lines']), (0, R.lines(read('classes-o')), ''))
        self.assertEqual(self.run_main([path, '--arch', 'arm64e']), (2, b'', 'architectureNotFound\n'))
        self.assertEqual(self.run_main([str(FIXTURES / 'manifest.json')]), (2, b'', 'notMachO64\n'))
        for data, code in ((b'', 'notMachO64'), (IMAGES['classes-o'][:64], 'malformedLoadCommands')):
            with self.assertRaises(R.Refusal) as refused:
                R.read_dispatch_slots(data)
            self.assertEqual(refused.exception.code, code)


if __name__ == '__main__':
    unittest.main()
