"""The census of the slot calls rows without a proof: every such row in one group, and sums that agree."""
from collections import Counter
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / 'fixtures/swift-slot-calls/expected'
spec = importlib.util.spec_from_file_location('swift_slot_calls_census_under_test',
                                              ROOT / 'scripts/swift_slot_calls_census.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def document(rows):
    """A slot calls document with these rows and the counts of §8 that the census reads."""
    calls = [{'address': f'0x{0x1000 + 4 * index:x}', 'function': '0x1000', 'form': 'blr', **row}
             for index, row in enumerate(rows)]
    proven = [row for row in calls if row['state'] == 'proven']
    counts = {'sites': len(calls), 'state': dict(Counter(row['state'] for row in calls)),
              'reason': dict(Counter(row['reason'] for row in calls if 'reason' in row)),
              'closed': sum(bool(row.get('closed')) for row in proven),
              'open': sum(not row.get('closed') for row in proven),
              'likely': sum('likely' in row for row in calls)}
    return {'kind': 'airs.swift-slot-calls', 'model': 'made', 'image': {}, 'counts': counts, 'calls': calls}


def untyped(offset):
    return {'state': 'unknown', 'reason': 'untypedTable',
            'loads': [{'offset': offset, 'kind': 'load'}, {'offset': 16, 'kind': 'slot'}]}


ROWS = [
    {'state': 'proven', 'closed': True, 'convention': {}},
    {'state': 'proven', 'closed': False, 'openReason': 'outsideImage', 'conventionReason': 'typeNotPassed'},
    {'state': 'convention'},
    {'state': 'function'},
    {'state': 'indicated'},
    {'state': 'notSlot', 'reason': 'importPointer'},
    {'state': 'jumpTable'},
    {'state': 'unknown', 'reason': 'untracked', 'refusal': {'by': 'noSibling'}},
    {'state': 'unknown', 'reason': 'untracked', 'refusal': {'by': 'noSibling'},
     'likely': {'assumption': 'calleeKeepsFrame', 'state': 'proven'}},
    {'state': 'unknown', 'reason': 'untracked', 'refusal': {'by': 'targetUnknown'},
     'likely': {'assumption': 'calleeKeepsFrame', 'state': 'function'}},
    {'state': 'unknown', 'reason': 'otherEntry', 'likely': {'assumption': 'brIsTailCall', 'state': 'unknown'}},
    untyped(0),
    untyped(48),
    {'state': 'guessed'},
    {'state': 'unknown', 'reason': 'newReason'},
    {'state': 'notSlot', 'reason': 'otherReason'},
]


class CommittedDocumentTests(unittest.TestCase):
    def test_every_row_without_a_proof_is_counted_once(self):
        for name in ('origins-osize', 'suspended-o'):
            with self.subTest(name):
                read = json.loads((EXPECTED / f'{name}.json').read_text(encoding='utf-8'))
                result = C.census(read)
                unknown = [row for row in read['calls'] if row['state'] == 'unknown']
                answered = [row for row in unknown if row.get('likely', {}).get('state', 'unknown') != 'unknown']
                self.assertTrue(answered)
                self.assertEqual(result['totals']['likely']['rows'], len(answered))
                self.assertEqual(result['totals']['open']['rows'], len(unknown) - len(answered))
                for key in ('open', 'likely'):
                    self.assertEqual(sum(group['rows'] for group in result[key]), result['totals'][key]['rows'])
                    for group in result[key]:
                        self.assertNotIn('no sentence', group['meaning'])
                        self.assertNotIn('does not know', group['meaning'])
                for counted in result['proven'].values():
                    self.assertEqual(sum(counted.values()), read['counts']['state'].get('proven', 0))
                self.assertIn('## Rows without an answer', C.markdown(result))


class MadeDocumentTests(unittest.TestCase):
    def test_groups(self):
        result = C.census(document(ROWS))
        opened = {group['group']: group['rows'] for group in result['open']}
        self.assertEqual(opened, {
            '`untracked`, `noSibling`': 1,
            '`otherEntry`; `brIsTailCall` gives no answer': 1,
            '`untypedTable`, table at 0': 1,
            '`untypedTable`, table at a positive offset': 1,
            'state `guessed`': 1,
            'reason `newReason`': 1,
            'reason `otherReason`': 1,
        })
        likely, = result['likely']
        self.assertEqual((likely['group'], likely['rows'], likely['example']), ('`calleeKeepsFrame`', 2, '0x1020'))
        self.assertEqual(likely['likelyStates'], {'function': 1, 'proven': 1})
        self.assertEqual(result['states']['unknown'], 7)
        self.assertEqual(result['proven'], {'convention': {'convention': 1, 'typeNotPassed': 1},
                                            'openReason': {'closed': 1, 'outsideImage': 1}})

    def test_counts_that_disagree_fail(self):
        for key in ('sites', 'state', 'reason', 'closed', 'likely'):
            with self.subTest(key):
                changed = document(ROWS)
                changed['counts'][key] = {} if key in ('state', 'reason') else 0
                with self.assertRaises(C.CensusError):
                    C.census(changed)
        with self.assertRaises(C.CensusError):
            C.census(document([{'state': 'proven', 'likely': {'assumption': 'brIsTailCall', 'state': 'proven'}}]))

    def test_command(self):
        with tempfile.TemporaryDirectory() as folder:
            path, output = Path(folder, 'made.json'), Path(folder, 'census.json')
            path.write_text(json.dumps(document(ROWS)), encoding='utf-8')
            self.assertEqual(C.main([str(path), '--format', 'json', '--output', str(output)]), 0)
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['sites'], len(ROWS))
            path.write_text('{}', encoding='utf-8')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(C.main([str(path)]), 1)


if __name__ == '__main__':
    unittest.main()
