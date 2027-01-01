"""What a witness table instantiator stores (static data contract §5.9).

The truth beside the images is what nm says of each unstripped twin. The refusals are hand-assembled words.
"""
import importlib.util
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-static-data-instantiator'
spec = importlib.util.spec_from_file_location('swift_static_data_instantiator_under_test',
                                              ROOT / 'scripts/swift_static_data_reference.py')
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)
NAMES = ('o', 'onone', 'osize', 'o-arm64e', 'onone-arm64e')

BASE, GETTER = 0x288, 'swift_getWitnessTable'
# Each case: its words, assembled for address BASE and behind; the first two are the getter and another function.
CASES = [
    ('getter', 'd65f03c0'), ('other', 'd65f03c0'),
    ('ok', 'aa0003f3 90000000 91040000 910023e2 97fffffa f9000660 d65f03c0'),
    ('storedValue', 'f9000401 d65f03c0'), ('unknownStore', 'f9000441 d65f03c0'), ('pair', 'a9008801 d65f03c0'),
    ('wordZero', 'f9000001 d65f03c0'), ('privateWord', 'f81f8001 d65f03c0'), ('behind', 'f9000c01 d65f03c0'),
    ('otherCall', '97ffffec d65f03c0'), ('leaves', '17ffffea'), ('indirect', 'd61f0100'),
    ('asArgument', '97ffffe7 d65f03c0'), ('intoItself', 'f9000400 d65f03c0'),
    ('ways', 'b4000062 f9000401 14000002 f9000402 d65f03c0'), ('oneWay', 'b4000042 f9000401 d65f03c0'),
    ('unread', 'ffffffff d65f03c0'), ('noReturn', 'd4200020'),
]


def follow(name):
    words, starts = [], {}
    for label, text in CASES:
        starts[label] = BASE + 4 * len(words)
        words += [int(word, 16) for word in text.split()]
    flow = D.Flow(BASE, words, list(starts.values()), symbol_of=lambda target: GETTER if target == BASE else None)
    return D.filled_words(flow, starts.get(name, BASE + 2), 3, {0x100}, lambda slot: None)


CACHE = 0x8000


def branch(opcode, place, target):
    return opcode | ((target - place) // 4 & 0x3FFFFFF)


def adr(register, place, target):
    offset = target - place
    return 0x10000000 | (offset & 3) << 29 | (offset >> 2 & 0x7FFFF) << 5 | register


def helper_case(body, instantiator=()):
    """An instantiator that stores what `body` returns. In `body`, 'get' and 'meta' are calls of the getter
    and of the accessor."""
    accessor, helper = BASE + 4, BASE + 8
    words = [0xD65F03C0, 0xD65F03C0]
    for item in body:
        place = BASE + 4 * len(words)
        words.append(branch(0x94000000, place, {'get': BASE, 'meta': accessor}[item]) if item in ('get', 'meta')
                     else item)
    start = BASE + 4 * len(words)
    setup = {'x0': lambda place: adr(0, place, CACHE), 'x1': lambda place: adr(1, place, accessor),
             'x2': lambda place: adr(2, place, 0x100), 'call': lambda place: branch(0x94000000, place, helper)}
    for item in instantiator or ('save', 'x0', 'x1', 'x2', 'call', 'store', 'ret'):
        place = BASE + 4 * len(words)
        words.append(setup[item](place) if item in setup else
                     {'save': 0xAA0003F3, 'store': 0xF9000660, 'ret': 0xD65F03C0}.get(item, item))
    flow = D.Flow(BASE, words, [BASE, accessor, helper, start],
                  symbol_of=lambda target: GETTER if target == BASE else None)
    return D.filled_words(flow, start, 2, {0x100}, lambda slot: None, conditions_of=lambda address: 0,
                          cache_zero=lambda address: True)


def merged(test=0xB5000100, call=(0xD63F0020,), before=(), after=()):
    """The merged accessor: x0 the cache, x1 the metadata accessor, x2 the descriptor."""
    head = [0xAA0003F3, 0xF9400000] + ([test] if test else [])
    return head + [0xAA0203F4, 0x52801FE0, *before, *call, 0xAA0003E1, 0xAA1403E0, 'get', *after,
                   0xC89FFE60, 0xD65F03C0]


class HelperTests(unittest.TestCase):
    def test_a_cached_witness_table(self):
        reason, [row] = helper_case(merged())
        self.assertIsNone(reason)
        self.assertEqual((row['form'], row['cache'], row['conformance'], row['conditions'], row['metadata'],
                          row['argumentsReason']),
                         ('cachedWitnessTable', '0x8000', '0x100', 0,
                          {'from': 'accessor', 'address': hex(BASE + 4), 'request': 255}, 'leftByCall'))

    def test_an_argument_that_is_not_proven_leaves_its_key_out(self):
        reason, [row] = helper_case(merged(), ('save', 'x0', 'x1', 'call', 'store', 'ret'))
        self.assertIsNone(reason)
        self.assertNotIn('conformance', row)

    def test_helpers_that_are_not_summarized(self):
        twice = merged(call=('meta', 'meta'))
        twice[2] = 0xB5000120
        moved = merged(after=(0xAA1403F3,))  # MOV X19, X20
        moved[2] = 0xB5000120
        for reason, case in (('helperCacheDiffers', helper_case(moved)),
                             ('helperNoTest', helper_case(merged(test=None))),
                             ('helperOtherCall', helper_case(twice)),
                             ('helperIndirectCall', helper_case(merged(call=(0xD63F0060,)))),
                             ('helperIndirectCall', helper_case(merged(), ('save', 'x0', 'x2', 'call', 'store', 'ret'))),
                             ('helperCacheAddress', helper_case(merged(), ('save', 0xF9400A60, 'x1', 'x2', 'call', 'store', 'ret')))):
            with self.subTest(reason):
                self.assertEqual(case, (reason, []))

    def test_compiled_helpers_against_the_twin(self):
        for name in ('cached-o', 'cached-onone', 'cached-o-arm64e', 'cached-onone-arm64e'):
            with self.subTest(name):
                document = D.read_static_data((FIXTURES / 'images' / (name + '.macho')).read_bytes())
                truth = json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())
                descriptors = {v for k, v in truth.items() if k.endswith('Mc')}
                rows = [row for r in document['records'] for row in r.get('instantiation', {}).get('filled', ())]
                self.assertEqual(len(rows), 6)
                for row in rows:
                    self.assertEqual(row['form'], 'cachedWitnessTable')
                    self.assertIn(row['cache'], [v for k, v in truth.items() if k.endswith('WL')])
                    self.assertIn(row['conformance'], descriptors)
                    self.assertIn(row['metadata']['address'], [v for k, v in truth.items() if k.endswith('VMa')])


class InstantiatorTests(unittest.TestCase):
    def test_a_stored_witness_table(self):
        self.assertEqual(follow('ok'), (None, [{'index': 1, 'from': '0x2a4', 'conformance': '0x100',
                                                'form': 'witnessTable', 'call': '0x2a0', 'metadata': 'entry(x1)'}]))

    def test_rows_that_say_less(self):
        for name, reason in (('storedValue', 'storedValue'), ('ways', 'notOnEveryWay'), ('oneWay', 'notOnEveryWay')):
            with self.subTest(name):
                found, rows = follow(name)
                self.assertIsNone(found)
                self.assertEqual([(row['index'], row['reason']) for row in rows], [(1, reason)])

    def test_the_whole_list_unknown(self):
        for name, reason in (('unknownStore', 'unknownStore'), ('pair', 'unknownStore'),
                             ('wordZero', 'outsidePattern'), ('privateWord', 'outsidePattern'),
                             ('behind', 'outsidePattern'), ('otherCall', 'helperResult'), ('leaves', 'leaves'),
                             ('indirect', 'indirectBranch'), ('asArgument', 'tableLeaves'),
                             ('intoItself', 'tableLeaves'), ('unread', 'unreadWord'), ('noReturn', 'noReturn'),
                             ('noSuchStart', 'notAFunction')):
            with self.subTest(name):
                self.assertEqual(follow(name), (reason, []))

    def test_compiled_instantiators_against_the_twin(self):
        for name in NAMES:
            with self.subTest(name):
                document = D.read_static_data((FIXTURES / 'images' / (name + '.macho')).read_bytes())
                truth = json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())
                found = [r for r in document['records'] if 'filled' in r.get('instantiation', {})
                         or 'filledReason' in r.get('instantiation', {})]
                # One instantiator: W: Q1, whose base conformance is conditional.
                self.assertEqual([k for k in truth if k.endswith('WI')], ['_$s6Client1WVyxG4Base2Q1AaeFRzlWI'])
                self.assertEqual([r['address'] for r in found], [truth['_$s6Client1WVyxG4Base2Q1AaeFRzlMc']])
                [row] = found[0]['instantiation']['filled']
                self.assertEqual((row['index'], row['conformance'], row['form'], row['metadata']),
                                 (1, truth['_$s6Client1WVyxG4Base2Q0AaeFRzlMc'], 'witnessTable', 'entry(x1)'))


if __name__ == '__main__':
    unittest.main()
