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
ROWS = {'cached-o': 7, 'cached-onone': 7, 'cached-o-arm64e': 7, 'cached-onone-arm64e': 7}


def branch(opcode, place, target):
    return opcode | ((target - place) // 4 & 0x3FFFFFF)


def adr(register, place, target):
    offset = target - place
    return 0x10000000 | (offset & 3) << 29 | (offset >> 2 & 0x7FFFF) << 5 | register


# The two results of two calls: which goes to x1 of the getter and which into the array in the frame.
KEEP_FIRST, KEEP_SECOND = (21, 22), (22, 21)


def two_calls(order, extra=(), before_second=()):
    """SUB SP; a call, MOV X21, X0; a call, MOV X22, X0; the one into [SP, #8], the other into X1."""
    metadata, stored = order
    head = [0xD10083FF, 0xAA0003F3, 0xF9400000]
    body = [0x52801FE0, 'meta', 0xAA0003F5, *before_second, 'meta', 0xAA0003F6, *extra,
            0xF90007E0 | stored, 0x910023E2, 0xAA0003E1 | metadata << 16, 0x10000000, 'get', 0xC89FFE60]
    tail = [0x910083FF, 0xD65F03C0]
    # CBNZ X0 to the ADD SP that ends both ways.
    return head + [0xB5000000 | (len(body) + 1) << 5] + body + tail


HELPER_STEPS = D.HELPER_STEPS


def helper_case(body, instantiator=(), conditions=0):
    """An instantiator that stores what `body` returns. In `body`, 'get' and 'meta' are calls of the getter
    and of the accessor."""
    accessor, helper = BASE + 4, BASE + 8
    words = [0xD65F03C0, 0xD65F03C0]
    for item in body:
        place = BASE + 4 * len(words)
        if item == 0x10000000:  # ADR X0 of the descriptor
            item = adr(0, place, 0x100)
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
    return D.filled_words(flow, start, 2, {0x100}, lambda slot: None, conditions_of=lambda address: conditions,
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
                          {'from': 'accessor', 'call': row['metadata']['call'], 'address': hex(BASE + 4),
                           'arguments': {'x0': 255, 'x1': hex(BASE + 4), 'x2': '0x100'}, 'request': 255}, 'leftByCall'))

    def test_an_argument_that_is_not_proven_leaves_its_key_out(self):
        reason, [row] = helper_case(merged(), ('save', 'x0', 'x1', 'call', 'store', 'ret'))
        self.assertIsNone(reason)
        self.assertNotIn('conformance', row)

    def test_two_calls_are_named_by_what_they_give(self):
        for order, metadata in ((KEEP_FIRST, 0), (KEEP_SECOND, 1)):
            with self.subTest(metadata=metadata):
                reason, [row] = helper_case(two_calls(order), conditions=1)
                self.assertIsNone(reason)
                one, two = row['calls']
                self.assertEqual(row['metadata']['call'], row['calls'][metadata]['call'])
                self.assertEqual((row['arguments'], row['argumentWords']),
                                 ('stackArray', [{'resultOf': row['calls'][1 - metadata]['call']}]))

    def test_three_calls_are_all_described(self):
        reason, [row] = helper_case(two_calls(KEEP_FIRST, extra=('meta',)), conditions=1)
        self.assertIsNone(reason)
        self.assertEqual(len(row['calls']), 3)

    def test_a_word_read_at_an_address_is_not_the_address(self):
        # ADRP X8; LDR W2, [X8, #0x100]; MOV X20, X2: the helper is given the word at the descriptor.
        reason, [row] = helper_case(merged(), ('save', 'x0', 'x1', 0x90000008, 0xB9410102, 0xAA0203F4, 'call',
                                               'store', 'ret'))
        self.assertIsNone(reason)
        self.assertNotIn('conformance', row)

    def test_what_an_earlier_helper_returned_says_nothing(self):
        # MOV X2, X0 after the first call: the second helper's getter is given what the first one returned.
        reason, [row] = helper_case(merged(), ('save', 'x0', 'x1', 'x2', 'call', 0xAA0003E2, 'x0', 'x1', 'call',
                                               'store', 'ret'))
        self.assertIsNone(reason)
        self.assertNotIn('conformance', row)
        self.assertEqual(row['metadata']['from'], 'accessor')

    def test_no_call_of_a_helper_receives_the_table(self):
        # x20 reaches the accessor only in a helper that does not move the descriptor there first.
        kept = [0xAA0003F3, 0xF9400000, 0xB50000C0, 0x52801FE0, 0xD63F0020, 0xAA0003E1, 'get', 0xC89FFE60, 0xD65F03C0]
        for name, register, helper in (('x3', 0xAA0003E3, merged()), ('x8', 0xAA0003E8, merged()),
                                       ('x20', 0xAA0003F4, kept)):
            with self.subTest(name):
                self.assertEqual(helper_case(helper, ('save', register, 'x0', 'x1', 'x2', 'call', 'store', 'ret')),
                                 ('helperTablePassed', []))
        # STR X3, [SP] and MOV X3, XZR before the accessor; ADD X2, SP, #0 for the getter.
        body = [0xAA0003F3, 0xF9400000, 0xB5000180, 0xAA0203F4, 0xD10043FF, 0xF90003E3, 0xAA1F03E3, 0x52801FE0,
                0xD63F0020, 0xAA0003E1, 0xAA1403E0, 0x910003E2, 'get', 0xC89FFE60, 0xD65F03C0]
        self.assertEqual(helper_case(body, ('save', 0xAA0003E3, 'x0', 'x1', 'x2', 'call', 'store', 'ret')),
                         ('helperTablePassed', []))

    def test_the_work_grows_with_the_rows_that_are_kept(self):
        # 500 stores of X1, then 1000 times B.EQ to the next word: each one copies the rows.
        words = [0xD65F03C0] + [0xF9000001 | i + 1 << 10 for i in range(500)] + [0x54000020] * 1000 + [0xD65F03C0]
        charged = []
        flow = D.Flow(BASE, words, [BASE, BASE + 4])
        reason, rows = D.filled_words(flow, BASE + 4, 501, set(), lambda slot: None, work=charged.append)
        self.assertEqual((reason, len(rows)), (None, 500))
        self.assertGreater(sum(charged), 500 * 1000)

    def test_helpers_that_are_not_summarized(self):
        moved = merged(after=(0xAA1403F3,))  # MOV X19, X20
        moved[2] = 0xB5000120
        for reason, case in (('helperCacheDiffers', helper_case(moved)),
                             ('helperNoTest', helper_case(merged(test=None))),
                             ('helperFrameGiven', helper_case(two_calls(KEEP_FIRST, before_second=(0x910023E0,)),
                                                              conditions=1)),
                             ('helperIndirectCall', helper_case(merged(call=(0xD63F0060,)))),
                             ('helperIndirectCall', helper_case(merged(), ('save', 'x0', 'x2', 'call', 'store', 'ret'))),
                             ('helperCacheAddress', helper_case(merged(), ('save', 0xF9400A60, 'x1', 'x2', 'call', 'store', 'ret')))):
            with self.subTest(reason):
                self.assertEqual(case, (reason, []))

    def test_the_limit_of_a_helper(self):
        # The two ways through the merged accessor are 12 instructions; NOPs before its call add one each.
        for count, reason in ((HELPER_STEPS - 12, None), (HELPER_STEPS - 11, 'helperTooLong')):
            with self.subTest(count=count):
                body = merged(test=0xB5000100 + (count << 5), before=(0xD503201F,) * count)
                self.assertEqual(helper_case(body)[0], reason)

    def test_compiled_helpers_against_the_twin(self):
        for name in ('cached-o', 'cached-onone', 'cached-o-arm64e', 'cached-onone-arm64e'):
            with self.subTest(name):
                document = D.read_static_data((FIXTURES / 'images' / (name + '.macho')).read_bytes())
                truth = json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())
                descriptors = {v for k, v in truth.items() if k.endswith('Mc')}
                rows = [row for r in document['records'] for row in r.get('instantiation', {}).get('filled', ())]
                # Six of the resilient conformances; one of the generic type, whose helper makes two calls.
                self.assertEqual(len([r for r in rows if r.get('form') == 'cachedWitnessTable']), ROWS[name])
                for row in (r for r in rows if r.get('form') == 'cachedWitnessTable'):
                    self.assertIn(row['cache'], [v for k, v in truth.items() if k.endswith('WL')])
                    self.assertIn(row['conformance'], descriptors)
                    if 'calls' not in row:
                        self.assertIn(row['metadata']['address'], [v for k, v in truth.items() if k.endswith('VMa')])
                # The generic type: the helper asks for its metadata and then for the condition's table.
                [row] = [r for r in rows if 'calls' in r]
                metadata, condition = (call['call'] for call in row['calls'])
                self.assertEqual((row['metadata']['call'], row['conditions'], row['arguments'], row['argumentWords']),
                                 (metadata, 1, 'stackArray', [{'resultOf': condition}]))


class InstantiatorTests(unittest.TestCase):
    def test_a_stored_witness_table(self):
        self.assertEqual(follow('ok'), (None, [{'index': 1, 'from': '0x2a4', 'conformance': '0x100',
                                                'form': 'witnessTable', 'call': '0x2a0', 'metadata': 'entry(x1)'}]))

    def test_a_descriptor_that_the_image_binds(self):
        # MOV X19, X0; ADRP X8; LDR X0, [X8, #0x100]; BL the getter; STR X0, [X19, #8].
        words = [0xD65F03C0, 0xAA0003F3, 0x90000008, 0xF9408100, 0x97FFFFFC, 0xF9000660, 0xD65F03C0]
        for symbol, key in (('_$sSiSQsMc', 'conformanceSymbol'), ('_$sSiSQsWP', 'reason')):
            with self.subTest(symbol):
                flow = D.Flow(BASE, words, [BASE, BASE + 4], symbol_of=lambda target: GETTER if target == BASE else None,
                              bound_of={0x100: symbol}.get)
                reason, [row] = D.filled_words(flow, BASE + 4, 2, set(), flow.bound_of)
                self.assertEqual((reason, row.get(key)),
                                 (None, symbol if key == 'conformanceSymbol' else 'storedValue'))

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
