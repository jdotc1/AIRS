"""The reference comparison against the committed cases, the hand-written differences and digests."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-metadata-comparison'
spec = importlib.util.spec_from_file_location('swift_comparison_expected', FIXTURES / 'expected.py')
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
C = E.load_comparison()
DOCUMENTS = E.documents()
DIGESTS = json.loads((FIXTURES / 'digests.json').read_text(encoding='utf-8'))
CASES = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))['cases']
OTHER = {'before': 'after', 'after': 'before', 'added': 'removed', 'removed': 'added'}


def compared(before, after):
    return json.loads(E.outcome(C, DOCUMENTS[before], DOCUMENTS[after])[1])


def value_at(document, pointer):
    """The value at a JSON pointer, or None when it is not there."""
    for part in pointer.split('/')[1:]:
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(document, list):
            document = document[int(part)] if int(part) < len(document) else None
        else:
            document = document.get(part) if isinstance(document, dict) else None
    return document


def exchanged(value):
    """A comparison with its sides exchanged (contract 8.4)."""
    if isinstance(value, list):
        return [exchanged(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key.endswith('Before'):
            key = key[:-6] + 'After'
        elif key.endswith('After'):
            key = key[:-5] + 'Before'
        result[OTHER.get(key, key)] = OTHER.get(item, item) if key == 'disposition' else exchanged(item)
    return result


class TableTests(unittest.TestCase):
    def exact(self, found, wanted):
        """Equal, with true told apart from 1."""
        self.assertEqual(json.dumps(found, sort_keys=True), json.dumps(wanted, sort_keys=True))

    def test_the_owned_pair_differs_as_its_sources_do(self):
        listed = json.loads((FIXTURES / 'differences.json').read_text(encoding='utf-8'))['rows']
        self.assertEqual(len(listed), 60)
        self.exact(compared('before', 'after')['rows'],
                   [{key: value for key, value in row.items() if key != 'because'} for row in listed])

    def test_cases_worked_out_by_hand(self):
        self.assertEqual([case['name'] for case in CASES], list(DIGESTS['cases']))
        for case in CASES:
            with self.subTest(case['name'], rule=case['rule']):
                before, after = E.side(case['before']), E.side(case['after'])
                result, document = E.outcome(C, before, after)
                back, reverse = E.outcome(C, after, before)
                self.assertEqual([result, back], DIGESTS['cases'][case['name']])
                if 'refusal' in case:
                    self.assertEqual(result, case['refusal'])
                    self.assertIsNone(reverse)
                    continue
                found = json.loads(document)
                self.exact(json.loads(reverse), exchanged(found))
                for pointer, wanted in case['values']:
                    self.exact(value_at(found, pointer), wanted)

    def test_every_pair_of_documents(self):
        self.assertEqual(len(DOCUMENTS), 24)
        found = {(before, after): E.outcome(C, DOCUMENTS[before], DOCUMENTS[after])
                 for before in DOCUMENTS for after in DOCUMENTS}
        self.assertEqual({' '.join(pair): result for pair, (result, _) in found.items()}, DIGESTS['pairs'])
        for (before, after), (_, data) in found.items():
            with self.subTest(before=before, after=after):
                document = json.loads(data)
                self.exact(json.loads(found[after, before][1]), exchanged(document))
                if before == after:
                    self.assertLessEqual({row['disposition'] for row in document['rows']},
                                         {'notCompared', 'ambiguous'})
                for total in document['totals'].values():
                    paired = total['unchanged'] + total['changed'] + total['notCompared']
                    self.assertEqual(total['before'], paired + total['removed'] + total['unobservedBefore']
                                     + total['ambiguousBefore'] + total['unkeyedBefore'])
                    self.assertEqual(total['after'], paired + total['added'] + total['unobservedAfter']
                                     + total['ambiguousAfter'] + total['unkeyedAfter'])

    def test_one_source_built_differently_has_no_difference(self):
        for other in ('before-o', 'before-names-off', 'before-reflection-off'):
            with self.subTest(other):
                self.assertLessEqual({row['disposition'] for row in compared('before', other)['rows']},
                                     {'notCompared', 'ambiguous', 'unobserved'})

    def test_saved_v1_documents_compare_as_v2_do(self):
        newer = compared('before', 'after')
        older = compared('before-v1', 'after-v1')
        mixed = compared('before-v1', 'after')
        for found in (older, mixed):
            self.assertEqual((found['rows'], found['totals']), (newer['rows'], newer['totals']))
        self.assertEqual(older['metadataModel'], 'swift-runtime-metadata-v1')
        self.assertNotIn('metadataModel', older['before'])
        self.assertEqual(mixed['metadataModel'], 'swift-runtime-metadata-v2')
        self.assertEqual([mixed[side]['metadataModel'] for side in ('before', 'after')],
                         ['swift-runtime-metadata-v1', 'swift-runtime-metadata-v2'])

    def test_the_committed_example_is_the_comparison(self):
        self.assertEqual((FIXTURES / 'expected/before-after.json').read_bytes(),
                         E.outcome(C, DOCUMENTS['before'], DOCUMENTS['after'])[1])


if __name__ == '__main__':
    unittest.main()
