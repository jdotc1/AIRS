"""The reference reader of the calls through dispatch slots against every committed table; no external tools."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-slot-calls'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CASES = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.G = load('swift_slot_calls_cases', 'fixtures/swift-slot-calls/cases.py')
        cls.M = load('swift_metadata_expected', 'fixtures/swift-runtime-metadata/expected.py')
        cls.R = cls.G.reader_of_the_slot_calls()
        cls.digests = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))

    def image(self, name):
        return (FIXTURES / 'images' / f'{name}.macho').read_bytes()

    def stated(self, case):
        """The document that a case states, without `image`: that of its image with what differs."""
        document = dict(CASES['images'][case['image']])
        for key, value in case['differs'].items():
            if key == 'calls':
                rows = {row['address']: row for row in document['calls']}
                rows.update(value)
                document['calls'] = sorted((row for row in rows.values() if row is not None),
                                           key=lambda row: int(row['address'], 16))
            else:
                document[key] = value
        return document

    def check(self, name, data, expected):
        result, written = self.M.outcome(self.R, data)
        self.assertIsNotNone(written, result)
        found = json.loads(written)
        found.pop('image')
        rows, stated = ({row['address']: row for row in document['calls']} for document in (found, expected))
        for address in sorted(set(rows) | set(stated)):
            self.assertEqual(rows.get(address), stated.get(address), f'{name} {address}')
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
        names = [case['name'] for case in CASES['cases']]
        self.assertEqual(sorted(set(names)), sorted(names), 'two cases have one name')
        self.assertEqual([case['name'] for case in CASES['cases']], list(self.digests['cases']))
        for case in CASES['cases']:
            with self.subTest(case['name'], rule=case['rule']):
                data = self.M.changed(self.image(case['image']), case['edits'])
                if 'refusal' in case:
                    result = self.M.outcome(self.R, data)[0]
                    self.assertEqual(result, case['refusal'])
                else:
                    result = self.check(case['name'], data, self.stated(case))
                self.assertEqual(result, self.digests['cases'][case['name']])

    def test_likely_counts_apart(self):
        """§8.1: a case says whether what is likely in it is right."""
        found = {}
        for case in CASES['cases']:
            counts = case.get('differs', {}).get('counts', {})
            self.assertEqual('likely' in case, 'likely' in counts, case['name'])
            if 'likely' in case:
                assumptions = {row['likely']['assumption'] for row in case['differs']['calls'].values()
                               if row and 'likely' in row}
                # The assumptions meet in no row, and each case is about one of them.
                self.assertEqual(len(assumptions), 1, case['name'])
                key = assumptions.pop(), case['likely']
                found[key] = found.get(key, 0) + counts['likely']
        self.assertEqual(found, {('calleeKeepsFrame', 'right'): 1, ('calleeKeepsFrame', 'wrong'): 6,
                                 ('brIsTailCall', 'right'): 16, ('brIsTailCall', 'wrong'): 1,
                                 ('calleeKeepsSpills', 'right'): 5, ('calleeKeepsSpills', 'wrong'): 3,
                                 ('storesKeepSpills', 'right'): 7, ('storesKeepSpills', 'wrong'): 1,
                                 ('contextKeepsTables', 'right'): 25, ('contextKeepsTables', 'wrong'): 1})

    def test_tail_calls_against_the_compiler(self):
        """§8.1, sources/TailCalls.swift. The row of each `BR` behind a frame, and what the compiler put there, as the
        unstripped twin of the build names it: in `Program.main`'s image each of `field`, `Base.run`, `Sink.relay` and
        `move` ends in one. Their functions hold a page and an `ADD` immediate whose sum lies inside them, and the page
        does not reach that `ADD` (§3, *closed inside*), so no row needs `brIsTailCall`."""
        # function: (state, slot offset, targets). `field` calls a C function pointer, which no table holds.
        # `run` calls `Base.step` through the class metadata (offset 80 holds it; its set is open), `relay` the witness
        # of `Taker.take` (the one conformance), and `move` assigns through the value witness table (offset 24).
        stated = {
            'tails-o': {'field': ('unknown', None, None),
                        'run': ('unknown', None, None),
                        'relay': ('proven', 8, ['0x100001a58']),
                        'move': ('proven', 24, [])},
            'tails-arm64e': {'field': ('unknown', None, None),
                             'run': ('proven', 80, []),
                             'relay': ('proven', 8, ['0x100001c18'])},
        }
        starts = {'tails-o': {0x1000013e8: 'field', 0x1000016e4: 'run', 0x100001a60: 'relay', 0x100001cf4: 'move'},
                  'tails-arm64e': {0x100001494: 'field', 0x10000180c: 'run', 0x100001c20: 'relay'}}
        for name, rows in stated.items():
            with self.subTest(name):
                document = json.loads(self.M.outcome(self.R, self.image(name))[1])
                found = {}
                for row in document['calls']:
                    self.assertNotIn('likely', row)
                    function = starts[name].get(int(row['function'], 16))
                    if function is None or not row.get('tailCall'):
                        continue
                    self.assertNotIn(function, found)
                    found[function] = row['state'], row.get('offset'), row.get('targets')
                    if function == 'move':
                        self.assertEqual(row['convention']['role'], 'assignWithCopy')
                self.assertEqual(found, rows)

    def test_changed_copies(self):
        self.assertGreaterEqual(len(self.digests['changed']), 400)
        for name, offset, written, expected in self.digests['changed']:
            with self.subTest(name, offset=offset, written=written):
                data = self.M.changed(self.image(name), [[offset, written]])
                self.assertEqual(self.M.outcome(self.R, data)[0], expected)


class FrameObservationTests(unittest.TestCase):
    def test_store_overlapping_writeback_still_invalidates_slots(self):
        reader = load('swift_slot_calls_reference', 'scripts/swift_slot_calls_reference.py')
        # STP X17, X19, [X17, #0]! and STP X17, X19, [X17], #16.
        for word in (0xA9804E31, 0xA8814E31):
            with self.subTest(word=word):
                flow = object.__new__(reader.Flow)
                flow.base, flow.words = 0x1000, [word]
                old = (('number', 2), None)
                other = (('number', 3), None)
                flow.notes = {17: old, 19: other, ('slot', -16): old, ('slot', -8): old}
                state = reader.State(regs={17: ('s', -16)})
                flow.note_word(state, reader.D.classify(word, flow.base), flow.base)()
                self.assertEqual(flow.notes, {19: other, ('slot', -8): other})


class NameTests(unittest.TestCase):
    def test_a_composed_and_a_decomposed_symbol_are_two_symbols(self):
        # As `SwiftSlotCallsTests` has it: the composed name is bound in a writable slot, the other in `__got`.
        R = load('swift_slot_calls_reference', 'scripts/swift_slot_calls_reference.py')
        composed, decomposed = '$s4Caf\u00e9VN', '$s4Cafe\u0301VN'
        reader = object.__new__(R.Reader)
        reader.unread, reader.unfixed = False, None
        reader.writable_places = lambda: [(0x8000, 0x9000)]
        reader.entry_pointers = lambda: [(0x8000, ('import', composed)), (0x4000, ('import', decomposed))]
        self.assertEqual((reader.fixed(composed), reader.fixed(decomposed)), (False, True))


class CaseTests(unittest.TestCase):
    def test_the_case_generator_gives_the_committed_files(self):
        """cases.py needs no tool: it runs in a folder that holds only what it reads."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / 'swift-slot-calls'
            metadata = Path(temporary) / 'swift-runtime-metadata'
            folder.mkdir()
            metadata.mkdir()
            for source in sorted(FIXTURES.glob('cases*.py')):
                shutil.copy(source, folder)
            shutil.copy(ROOT / 'fixtures/swift-runtime-metadata/image_builder.py', metadata)
            subprocess.run([sys.executable, '-B', 'cases.py'], cwd=folder, check=True, capture_output=True)
            images = sorted(path.name for path in (folder / 'images').iterdir())
            self.assertEqual(images, sorted(path.name for path in (FIXTURES / 'images').glob('synthetic-*.macho')))
            for path in ['cases.json', *('images/' + name for name in images)]:
                with self.subTest(path):
                    self.assertEqual((folder / path).read_bytes(), (FIXTURES / path).read_bytes())


if __name__ == '__main__':
    unittest.main()
