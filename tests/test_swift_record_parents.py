"""The context table, declined addresses and private discriminators of the reference reader.

The images and truth are those of fixtures/swift-record-parents: the symbols of each unstripped twin as
nm and swift-demangle give them. No external tools.
"""
import importlib.util
import json
from pathlib import Path
import re
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-record-parents'
spec = importlib.util.spec_from_file_location('swift_reference_parents', ROOT / 'scripts/swift_metadata_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

BUILDS = ('optimized', 'unoptimized', 'debug', 'evolution')
TYPE = 'nominal type descriptor for '
ANONYMOUS = 'anonymous descriptor '


def image(name):
    return (FIXTURES / 'images' / (name + '.macho')).read_bytes()


def truth(name):
    return {int(s['address'], 16): s for s in json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())}


def contexts(document):
    return {int(row['address'], 16): row for row in document['contexts']}


def chain(rows, address):
    found = []
    while address is not None:
        row = rows[address]
        found.append(row)
        address = int(row['parent'], 16) if 'parent' in row else None
    return found


class ParentTests(unittest.TestCase):
    def test_the_images_give_the_expected_documents(self):
        for name in (*BUILDS, 'changed', 'forms', 'forms-debug', 'forms-accessor', 'scopes', 'scopes-onone'):
            with self.subTest(name):
                self.assertEqual(R.canonical(R.read_image(image(name))),
                                 (FIXTURES / 'expected' / (name + '.json')).read_bytes())

    def test_chains_are_those_of_the_compiler(self):
        for name in BUILDS:
            with self.subTest(name):
                document, symbols = R.read_image(image(name)), truth(name)
                rows = contexts(document)
                types = {a: s['text'][len(TYPE):] for a, s in symbols.items() if s['text'].startswith(TYPE)}
                self.assertEqual(sorted(types), [int(t['address'], 16) for t in document['types']])
                for address, text in types.items():
                    path = chain(rows, address)
                    self.assertEqual(path[-1]['kind'], 'module')
                    if ' #1 in ' in text:  # local to a function: two anonymous contexts
                        self.assertEqual(path[0]['name'], text.split(' #1 in ')[0])
                        self.assertEqual([r['kind'] for r in path[1:]], ['anonymous', 'anonymous', 'module'])
                    elif ' in _' in text:
                        self.assertEqual(path[0]['name'], re.search(r'\((\w+) in _', text)[1])
                        self.assertEqual([r['kind'] for r in path[1:]], ['anonymous', 'module'])
                    else:
                        spelled = path[-1]['name']
                        for row in reversed(path[:-1]):
                            if row['kind'] == 'extension':
                                spelled = '(extension in %s):%s' % (spelled, row['extends'])
                            else:
                                spelled += '.' + row['name']
                        self.assertEqual(spelled, re.sub(r"<.*>", "", text))  # §8.5: no signature
                # Every context that is not a type is one the compiler names.
                for address, row in rows.items():
                    self.assertIn(address, symbols)
                    self.assertTrue(symbols[address]['symbol'].endswith(
                        {'module': 'MXM', 'extension': 'MXE', 'anonymous': 'MXX'}.get(row['kind'], 'Mn')))

    def test_generic_counts_are_per_level(self):
        rows = {row.get('name'): row for row in R.read_image(image('optimized'))['contexts']}
        self.assertEqual([rows[n].get('parameters') for n in ('Outer', 'Box', 'Lid', 'Plain', 'Tail')],
                         [None, 1, 1, 0, 0])
        tail = [row for row in R.read_image(image('optimized'))['contexts'] if row.get('constraints')]
        self.assertEqual([(r['extends'], r['parameters'], r['constraints']) for r in tail],
                         [('Swift.Array', 1, ['A: Swift.Equatable'])])

    def test_discriminators_only_where_the_image_holds_them(self):
        for name in BUILDS:
            with self.subTest(name):
                rows, symbols = contexts(R.read_image(image(name))), truth(name)
                anonymous = {a: r for a, r in rows.items() if r['kind'] == 'anonymous'}
                self.assertEqual(len(anonymous), 6)
                for address, row in anonymous.items():
                    symbol = symbols[address]
                    if name != 'debug':
                        self.assertEqual(row['discriminatorReason'], 'noMangledName')
                        self.assertNotIn('mangledName', row)
                        continue
                    self.assertEqual(row['mangledName'] + 'MXX', symbol['symbol'])
                    found = re.search(r' in (_[0-9A-F]{32})\)$', symbol['text'])
                    if found:
                        self.assertEqual(row['discriminator'], found[1])
                    else:
                        self.assertNotIn('discriminator', row)
                        self.assertEqual(row['discriminatorReason'], 'nameNotRead')

    def test_two_files_give_two_discriminators(self):
        rows = R.read_image(image('debug'))['contexts']
        names = {row['address']: row for row in rows}
        found = [names[row['parent']]['discriminator'] for row in rows if row.get('name') == 'X']
        self.assertEqual(len(set(found)), 2)

    def test_declined_records_have_addresses(self):
        before = R.read_image(image('optimized'))
        after = R.read_image(image('changed'))
        lost = {t['address'] for t in before['types']} - {t['address'] for t in after['types']}
        section = next(s for s in after['sections'] if s['name'] == '__swift5_types')
        self.assertEqual(section['declined'], {'contextKind:9': 2})
        data = R.Image(image('changed'))
        targets = [at + (data.i32(at) & ~3) for at in (int(a, 16) for a in section['declinedAt']['contextKind:9'])]
        self.assertEqual({hex(t) for t in targets}, lost)

    def test_a_private_class_with_methods_joins_by_address(self):
        for name in ('forms', 'forms-debug'):
            with self.subTest(name):
                document = R.read_image(image(name))
                rows = contexts(document)
                types = {t['name']: t for t in document['types']}
                for full, kinds in (('Parents.Direct', ['class', 'anonymous', 'module']),
                                    ('Parents.Shell.Nested', ['class', 'struct', 'anonymous', 'module'])):
                    self.assertIn('vtable', types[full]['traits'])
                    path = chain(rows, int(types[full]['address'], 16))
                    self.assertEqual([row['kind'] for row in path], kinds)
                    scope = path[-2]
                    if name == 'forms':
                        self.assertEqual(scope['discriminatorReason'], 'noMangledName')
                    else:
                        self.assertRegex(scope['discriminator'], '^_[0-9A-F]{32}$')

    def test_every_reference_of_a_name_keeps_its_own_record(self):
        for name in ('forms', 'forms-debug', 'forms-accessor'):
            with self.subTest(name):
                document = R.read_image(image(name))
                rows = contexts(document)
                mixed = next(t for t in document['types'] if t['name'] == 'Parents.Mixed')
                kinds = []
                for field in mixed['fields']:
                    for reference in field['type']['references']:
                        self.assertEqual(reference['form'], 'direct')
                        address = int(reference['address'], 16)
                        # Only a reference of a context kind names a context, and each has its row.
                        if reference['kind'] in ('class', 'struct', 'enum', 'protocol', 'opaqueType'):
                            self.assertEqual(rows[address]['kind'], reference['kind'])
                        else:
                            self.assertNotIn(address, rows)
                        kinds.append(reference['kind'])
                self.assertEqual(len(kinds), 9)
                self.assertEqual(kinds.count('existentialShape'), 1)
                self.assertEqual(kinds.count('accessor'), int(name == 'forms-accessor'))
                if name == 'forms-accessor':
                    self.assertEqual(mixed['fields'][2]['type']['declined'], 'accessorReference')

    def test_the_payload_size_offset_of_a_multi_payload_enum(self):
        for name in ('forms', 'forms-debug', 'forms-accessor'):
            with self.subTest(name):
                types = {t['name']: t for t in R.read_image(image(name))['types']}
                for full, offset in (('Parents.Sized', 2), ('Parents.SizedGeneric', 3)):
                    self.assertEqual((types[full]['payloadCases'], types[full]['payloadSizeOffset']), (2, offset))

    def test_the_hand_made_contexts(self):
        cases = json.loads((FIXTURES / 'cases.json').read_text())
        self.assertEqual(R.read_image(image(cases['image']))['contexts'], cases['contexts'])

    def test_each_later_fact_is_left_out_at_its_item(self):
        for case in json.loads((FIXTURES / 'cases.json').read_text())['limits']:
            with self.subTest(case['items']), mock.patch.object(R, 'ITEM_LIMIT', case['items']):
                document = R.read_image(image('changed'))
                places = any('declinedAt' in section for section in document['sections'])
                self.assertEqual((places, bool(document['contexts'])), (case['declinedAt'], case['contexts']))
                self.assertEqual('declinedAtDeclined' in document, not case['declinedAt'])
                self.assertEqual('contextsDeclined' in document, not case['contexts'])

    def test_the_parameters_of_private_types_in_generic_scopes(self):
        # By hand from sources/Scopes.swift: Solo<T> and In<B> have one parameter under a context that repeats
        # it, so the count is not stated for them; Nested and Plain have none of their own.
        for name in ('scopes', 'scopes-onone'):
            with self.subTest(name):
                rows = R.read_image(image(name))['contexts']
                found = {row['name']: (row.get('parameters'), row.get('parametersReason'), row.get('scopeParameters'))
                         for row in rows if row['kind'] == 'struct'}
                self.assertEqual(found, {'Out': (1, None, None), 'Solo': (None, 'anonymousScope', 1),
                                         'Nested': (0, None, None), 'In': (None, 'anonymousScope', 1),
                                         'Plain': (0, None, None)})
                for row in rows:
                    if row['kind'] == 'anonymous':
                        self.assertNotIn('parameters', row)
                        self.assertNotIn('parametersReason', row)

    def test_a_context_that_runs_past_the_address_space(self):
        cases = json.loads((FIXTURES / 'cases.json').read_text())
        self.assertEqual(R.read_image(image('synthetic-top'))['contexts'], cases['topContexts'])

    def test_a_table_past_its_work_bound_is_left_out(self):
        document = R.read_image(image('synthetic-work'))
        self.assertEqual((len(document['types']), document['contextsDeclined'], document['contexts']),
                         (5000, 'workLimit', []))
        for case in json.loads((FIXTURES / 'cases.json').read_text())['workLimits']:
            with self.subTest(case['work']), mock.patch.object(R, 'ADDITION_WORK', case['work']):
                document = R.read_image(image('changed'))
                self.assertEqual(bool(document['contexts']), case['contexts'])
                self.assertEqual(document.get('contextsDeclined'), None if case['contexts'] else 'workLimit')

    def test_the_new_facts_never_refuse_an_image(self):
        data, limit = image('optimized'), R.ITEM_LIMIT
        full = R.read_image(data)
        try:
            low, high = 0, 100_000
            while low < high:  # the smallest item limit under which the image still reads
                R.ITEM_LIMIT = middle = (low + high) // 2
                try:
                    found = R.read_image(data)
                    high = middle
                except R.Refusal:
                    low = middle + 1
            R.ITEM_LIMIT = low
            found = R.read_image(data)
        finally:
            R.ITEM_LIMIT = limit
        self.assertEqual((found['contexts'], found['contextsDeclined']), ([], 'documentLimit'))
        self.assertEqual(found['types'], full['types'])


if __name__ == '__main__':
    unittest.main()
