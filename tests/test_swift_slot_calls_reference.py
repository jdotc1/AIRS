"""The reference reader of the calls through dispatch slots: committed documents, accounting and the refusals.

The compiler's truth and the hand-made cases check the values; no external tools are needed here.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-slot-calls'
spec = importlib.util.spec_from_file_location('swift_slot_calls_under_test',
                                              ROOT / 'scripts/swift_slot_calls_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

IMAGES = {path.stem: path.read_bytes() for path in sorted((FIXTURES / 'images').glob('*.macho'))}
COMPILED = [entry['name'] for entry in json.loads((FIXTURES / 'manifest.json').read_text())['images']]
READ = {}


def read(name):
    if name not in READ:
        READ[name] = R.read_slot_calls(IMAGES[name])
    return READ[name]


class FixtureTests(unittest.TestCase):
    def test_committed_documents(self):
        for name in COMPILED:
            with self.subTest(name):
                committed = (FIXTURES / 'expected' / (name + '.json')).read_bytes()
                self.assertEqual(R.canonical(read(name)), committed)

    def test_accounting(self):
        """§1.1, §8: one row for each site, ascending, and the counts agree with the rows."""
        for name in IMAGES:
            with self.subTest(name):
                document = read(name)
                counts, calls = document['counts'], document['calls']
                addresses = [int(call['address'], 16) for call in calls]
                self.assertEqual(addresses, sorted(set(addresses)))
                self.assertEqual(counts['sites'], len(calls))
                for key in ('state', 'reason', 'table'):
                    found = {}
                    for call in calls:
                        # §8: counts.table is of the proven rows only.
                        if key in call and (key != 'table' or call['state'] == 'proven'):
                            found[call[key]] = found.get(call[key], 0) + 1
                    self.assertEqual(counts.get(key, {}), found)
                closed = [call['closed'] for call in calls if call['state'] == 'proven']
                self.assertEqual((counts['closed'], counts['open']), (closed.count(True), closed.count(False)))
                values = [call for call in calls if call['state'] == 'function']
                kinds = {}
                for call in values:
                    kind = 'swiftContext' if 'contextBy' in call else call['call']
                    kinds[kind] = kinds.get(kind, 0) + 1
                    self.assertFalse('contextBy' in call and ('pair' in call or call['closed'] is not True))
                    self.assertTrue('contextBy' in call or 'contextFrom' not in call)
                self.assertEqual(counts.get('function', {}), kinds)
                self.assertEqual((counts['functionClosed'], counts['functionOpen']),
                                 tuple(sum(call.get('closed') is state for call in values) for state in (True, False)))
                self.assertEqual(counts['functionComplete'], sum('complete' in call for call in values))
                for call in calls:
                    known = call['state'] == 'function' and 'closed' in call  # §5.4: the site is known
                    stated = known or 'complete' in call
                    self.assertFalse('complete' in call and ('closed' in call or not call.get('symbols')))
                    self.assertEqual('closed' in call, call['state'] == 'proven' or known)
                    self.assertEqual('targets' in call, call['state'] in ('proven', 'jumpTable') or stated)
                    self.assertEqual('jumpTable' in call, call['state'] == 'jumpTable')
                    self.assertEqual('openReason' in call, call.get('closed') is False)

    def test_likely_stands_beside_its_row(self):
        """§8.1: which rows can have `likely` under which assumption, and how it is counted."""
        for name in IMAGES:
            with self.subTest(name):
                document = read(name)
                given = [call for call in document['calls'] if 'likely' in call]
                self.assertEqual(document['counts'].get('likely', 0), len(given))
                for call in given:
                    likely = call['likely']
                    self.assertEqual(call['state'], 'unknown')
                    # An `otherEntry` row states nothing under any assumption but that about its `BR`s.
                    self.assertEqual(call['reason'] == 'otherEntry', likely['assumption'] == 'brIsTailCall')
                    if likely['assumption'] == 'brIsTailCall':
                        # The word itself says how it checks its pointer, whatever the entries are (§8.2).
                        self.assertEqual('signed' in call, call['form'] not in ('blr', 'br'))
                        self.assertEqual(sorted(set(call) - {'signed'}),
                                         ['address', 'form', 'function', 'likely', 'reason', 'state'])
                        self.assertTrue(likely['at'])

    def test_every_refusal_agrees_with_its_row(self):
        """§5.4: which rows have `refusal`, and that it says nothing else than `openReason`."""
        keys = {'targetUnknown': set(), 'noRule': set(), 'noSibling': {'at'}, 'contextNotSet': {'at'},
                'notInternal': {'condition', 'at'}}
        for name in IMAGES:
            for call in read(name)['calls']:
                with self.subTest(name, address=call['address']):
                    said = call.get('refusal')
                    refused = call.get('reason') in ('untracked', 'noTable')
                    unclosed = call['state'] == 'function' and call.get('closed') is False
                    self.assertEqual(said is not None, refused or unclosed)
                    if said is None:
                        continue
                    by = said['by']
                    self.assertLessEqual(set(said) - {'by'}, keys.get(by, {'at'}))
                    self.assertEqual('condition' in said, by == 'notInternal')
                    self.assertFalse('at' in said and said.get('condition') in (2, 4, 6))
                    if unclosed and by != 'contextNotSet':
                        self.assertEqual(by, call['openReason'])
                        place = said.get('condition') if by == 'notInternal' else said.get('at')
                        self.assertEqual(place, call.get('openDetail'))

    def test_lines_hold_the_document(self):
        for name in COMPILED:
            with self.subTest(name):
                document = read(name)
                head, *rest = [json.loads(line) for line in R.lines(document).splitlines()]
                self.assertEqual(head.pop('row'), 'image')
                for row in rest:
                    self.assertEqual(row.pop('row'), 'call')
                    self.assertEqual(row.pop('image', None), document['image'].get('uuid'))
                self.assertEqual(dict(head, calls=rest), document)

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
                R.read_slot_calls(data)
            self.assertEqual(refused.exception.code, code)

    def test_work_limit(self):
        """M §3.1: no small image reaches the limit, so the limit is lowered."""
        limit = R.M.WORK_LIMIT
        try:
            R.M.WORK_LIMIT = 100
            with self.assertRaises(R.Refusal) as refused:
                R.read_slot_calls(IMAGES['synthetic-calls'])
            self.assertEqual(refused.exception.code, 'workLimit')
        finally:
            R.M.WORK_LIMIT = limit


if __name__ == '__main__':
    unittest.main()
