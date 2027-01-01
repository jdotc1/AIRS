"""Words of witness table patterns whose protocol is in another image (dispatch slots contract §4).

The truth beside the images was taken from the unstripped twins: nm, dyld_info and the compiler's IR.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-dispatch-slots-imported'
spec = importlib.util.spec_from_file_location('swift_dispatch_slots_imported_under_test',
                                              ROOT / 'scripts/swift_dispatch_slots_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
NAMES = ('o', 'onone', 'o-arm64e', 'onone-arm64e')
RESILIENT = tuple('resilient-' + name for name in NAMES) + ('resilient-local',)
DATA = ('baseProtocol', 'associatedType', 'associatedConformance')


def image(name):
    return (FIXTURES / 'images' / (name + '.macho')).read_bytes()


def patterns(document):
    return {t['address']: t for t in document['tables'] if t['kind'] == 'protocolWitness'}


def restated(name, table, words):
    """The image with another word count in the descriptor of one pattern."""
    data = bytearray(image(name))
    conformance = int(patterns(R.read_dispatch_slots(bytes(data)))[table]['conformance'], 16)
    reader = R.M.Reader(bytes(data))
    segment = reader.image.segment_of(conformance, 16)
    at = segment.offset + conformance - segment.address
    conditions = data[at + 13]
    struct.pack_into('<H', data, at + 16 + 12 * conditions, words)
    return patterns(R.read_dispatch_slots(bytes(data)))


class ImportedPatternTests(unittest.TestCase):
    def test_committed_documents(self):
        for name in NAMES:
            with self.subTest(name):
                committed = (FIXTURES / 'expected' / (name + '.json')).read_bytes()
                self.assertEqual(R.canonical(R.read_dispatch_slots(image(name))), committed)

    def test_words_against_the_twin(self):
        for name in NAMES:
            with self.subTest(name):
                tables = patterns(R.read_dispatch_slots(image(name)))
                truth = json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())
                self.assertEqual(sorted(tables), sorted(p['address'] for p in truth))
                for pattern in truth:
                    table = tables[pattern['address']]
                    self.assertEqual((table['state'], table['reason'], table['privateWords']),
                                     ('unknown', 'importedProtocol', 1))
                    found = [[w['index'], w.get('function'), w['content']] for w in table['words']]
                    self.assertEqual(found, [[index, target, 'null' if target is None else 'function']
                                             for index, target, _ in pattern['held']])
                    self.assertFalse(any('role' in w for w in table['words']))

    def test_resilient_witnesses_that_are_data(self):
        for name in RESILIENT:
            with self.subTest(name):
                document = R.read_dispatch_slots(image(name))
                self.assertEqual(R.canonical(document), (FIXTURES / 'expected' / (name + '.json')).read_bytes())
                rows = [s for s in document['slots'] if s['tableKind'] == 'runtimeWitness' and s.get('role') in DATA]
                self.assertEqual(sorted(s['role'] for s in rows),
                                 ['associatedConformance', 'associatedType', 'baseProtocol'])
                truth = json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())
                self.assertEqual(sorted(s['accessor'] for s in rows if 'accessor' in s), sorted(truth['accessors']))
                if name == 'resilient-local':
                    self.assertEqual(sorted(s['declaration'] for s in rows), sorted(truth['requirements']))
                    self.assertTrue(all(s['state'] == 'proven' for s in rows))
                else:
                    self.assertEqual(sorted(s['declarationSymbol'][-2:] for s in rows), ['Tb', 'Tl', 'Tn'])
                    self.assertTrue(all(s['reason'] == 'importedProtocol' and 'offset' not in s for s in rows))

    def test_a_count_that_can_be_proven_wrong(self):
        for name in NAMES:
            first, second = sorted(patterns(R.read_dispatch_slots(image(name))))
            for table, words, reason in ((second, 64, 'outsideSection'), (first, 3, 'tableOverlap'),
                                         (second, 0, 'extent'), (second, 0xFFFF, 'unmappedAddress')):
                with self.subTest((name, words)):
                    found = restated(name, table, words)[table]
                    self.assertNotIn('words', found)
                    self.assertEqual(found['wordsReason'], reason)
                    self.assertEqual(found['reason'], 'importedProtocol')

class PairsThatFListsTests(unittest.TestCase):
    """A stored pair that F does not read as data stays F's, with a reason: nothing else reaches the data pairs."""

    def test_changed_pairs(self):
        for case in json.loads((FIXTURES / 'resilient-cases.json').read_text()):
            with self.subTest(case['name']):
                data = bytearray(image(case['image']))
                for at, written in case['edits']:
                    data[at:at + len(written) // 2] = bytes.fromhex(written)
                document = R.read_dispatch_slots(bytes(data))
                row = next(s for s in document['slots'] if s['from'] == case['from'])
                self.assertEqual({k: row[k] for k in case['slot']}, case['slot'])
                self.assertEqual(row.get('role'), case['slot'].get('role'))
                self.assertEqual(hashlib.sha256(R.canonical(document)).hexdigest(), case['sha256'])

    def test_bounds_of_what_version_4_adds(self):
        names = {'wordLimit': 'WORD_LIMIT', 'nameTextLimit': 'NAME_TEXT_LIMIT'}
        reasons = {'wordLimit': ('tables', 'wordsReason'), 'nameTextLimit': ('types', 'runtimeNameReason')}
        for case in json.loads((FIXTURES / 'limit-cases.json').read_text()):
            with self.subTest(case['limit']):
                name, (rows, key) = names[case['limit']], reasons[case['limit']]
                kept = getattr(R, name)
                setattr(R, name, case['value'])
                try:
                    document = R.read_dispatch_slots(image(case['image']))
                finally:
                    setattr(R, name, kept)
                self.assertEqual(sum(row.get(key) == case['limit'].replace('TextLimit', 'Limit')
                                     for row in document[rows]), case['left'])
                self.assertEqual(hashlib.sha256(R.canonical(document)).hexdigest(), case['sha256'])
        # The words count against no limit of the document.
        R.limits({'tables': [{'words': [{}] * 2_000_000}]})


if __name__ == '__main__':
    unittest.main()
