"""The reference comparison over documents made from the committed expected ones; no binaries, no tools."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/swift_metadata_comparison_reference.py'
EXPECTED = ROOT / 'fixtures/swift-runtime-metadata/expected'
spec = importlib.util.spec_from_file_location('swift_comparison', SCRIPT)
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

FIELD_METADATA = '__swift5_fieldmd'
LISTS = {'types': '__swift5_types', 'protocols': '__swift5_protos', 'conformances': '__swift5_proto',
         'associatedTypes': '__swift5_assocty', 'builtinLayouts': '__swift5_builtin'}


def raw(name):
    return (EXPECTED / (name + '.json')).read_bytes()


def ref(text):
    return {'mangled': 'x', 'text': text}


def field(name, text='Swift.Int', **more):
    entry = {'name': name, **more}
    if name is None:
        del entry['name']
    if text is not None:
        entry['type'] = ref(text)
    return entry


def nominal(name, fields=(), kind='struct', metadata='read', **more):
    entry = {'kind': kind, 'name': name, 'section': '__swift5_types', 'flags': 81, 'fieldMetadata': metadata, **more}
    if fields:
        entry['fields'] = list(fields)
    return entry


def made(field_metadata=True, declined=(), **lists):
    """A valid document around a few entries: addresses, sections and counts are filled in."""
    document = json.loads(raw('plain-c'))
    document.update({name: [] for name in LISTS}, unattachedFields=[], uninterpretedSections=[], sections=[])
    for name, entries in lists.items():
        entries = [copy.deepcopy(entry) for entry in entries]  # one may be given twice
        for position, entry in enumerate(entries):
            entry['address'] = '0x%x' % (4096 + 4 * position)
        document[name] = entries
    present = [(section, len(document[name])) for name, section in LISTS.items()]
    if field_metadata:
        present.append((FIELD_METADATA, 0))
    for section, count in present:
        row = {'name': section, 'address': '0x1000', 'bytes': 4, 'records': count, 'read': count}
        if section in declined:
            row.update(records=count + 1, declined={'nullReference': 1})
        document['sections'].append(row)
    found = []
    C.has_shape(dict(document, typeReferences={'total': 0, 'read': 0}), 'document', found, C.V2_OBJECTS)
    read = sum('text' in each for each in found)
    counts = {}
    for each in found:
        if 'text' not in each:
            counts[each['declined']] = counts.get(each['declined'], 0) + 1
    document['typeReferences'] = {'total': len(found), 'read': read, **({'declined': counts} if counts else {})}
    return C.canonical(document)


def rows(before, after):
    return C.compare(before, after)['rows']


def only(before, after):
    found = rows(before, after)
    assert len(found) == 1, found
    return found[0]


def types(*entries, **options):
    return made(types=entries, **options)


class InputTests(unittest.TestCase):
    def refused(self, data, code, after=None):
        with self.assertRaises(C.Refusal) as caught:
            C.compare(data, raw('plain-c') if after is None else after)
        self.assertEqual(caught.exception.code, code)

    def test_the_strict_form(self):
        good = raw('plain-c')
        for data in (b'', b'{}', b'{"a":1,"a":1}\n', b'[1.0]\n', b'[1e3]\n', b'[NaN]\n', b'[-1]\n', b'[-0]\n',
                     b'[null]\n', b'[18446744073709551616]\n', b'[' + b'9' * 5000 + b']\n', b'["\\ud800"]\n',
                     b'{"b":1,"a":2}\n', b'[1, 2]\n', b'["\\/"]\n', b'["\xc3\xa9"]\n', good[:-1], good + b'\n',
                     b'[' * 13 + b']' * 13 + b'\n', b'[' * 100_000, b'"\\' * 100_000):
            with self.subTest(data[:30]):
                self.refused(data, 'invalidDocument')

    def test_nesting_and_models(self):
        for data in (b'[' * 12 + b']' * 12 + b'\n', b'[18446744073709551615]\n', b'{}\n',
                     good_with(schemaVersion=True), good_with(model='swift-runtime-metadata-v3')):
            with self.subTest(data[:30]):
                self.refused(data, 'modelMismatch')

    def test_limits_of_step_one_and_two(self):
        with mock.patch.object(C, 'DOCUMENT_BYTES', 8):
            self.refused(b'[' * 9, 'documentLimit')
        with mock.patch.object(C, 'VALUE_LIMIT', 3):
            self.refused(b'[1,2]\n', 'modelMismatch')
            self.refused(b'[1,2,3]\n', 'invalidDocument')

    def test_a_document_the_reader_could_have_written(self):
        first, second = nominal('M.A'), nominal('M.B')
        base = json.loads(types(first, second))

        def broken(change):
            document = copy.deepcopy(base)
            change(document)
            return C.canonical(document)

        changes = (
            lambda d: d.pop('types'),
            lambda d: d.update(extra=1),
            lambda d: d['types'][0].update(private=False),
            lambda d: d['types'][0].update(traits=[]),
            lambda d: d['types'][0].update(kind='union'),
            lambda d: d['types'][0].update(flags=1 << 32),
            lambda d: d['types'][0].update(address='0x01000'),
            lambda d: d['types'][1].update(address=d['types'][0]['address']),
            lambda d: d['typeReferences'].update(total=1),
            lambda d: d['sections'].append(d['sections'][0]),
            lambda d: d['sections'][0].update(records=3),
            lambda d: d['sections'][0].update(read=1, records=1),
            lambda d: d['types'][0].update(section='__swift5_protos'),
            lambda d: d.update(unattachedFields=[{'address': '0x1', 'kind': 'struct', 'type': ref('M.C')}],
                               sections=d['sections'][:-1], typeReferences={'total': 1, 'read': 1}),
        )
        for position, change in enumerate(changes):
            with self.subTest(position):
                self.refused(broken(change), 'invalidDocument')

    def test_the_before_document_comes_first(self):
        self.refused(b'[null]\n', 'invalidDocument', after=b'{}\n')
        self.refused(b'{}\n', 'modelMismatch', after=b'[null]\n')
        self.refused(raw('plain-c'), 'modelMismatch', after=b'{}\n')


def good_with(**changes):
    return C.canonical(dict(json.loads(raw('plain-c')), **changes))


class MatchingTests(unittest.TestCase):
    def test_added_removed_and_unobserved(self):
        one, none = types(nominal('M.A')), types()
        self.assertEqual(only(one, none), {'item': 'type', 'key': ['M.A'], 'disposition': 'removed',
                                           'before': 1, 'after': 0})
        self.assertEqual(only(none, one)['disposition'], 'added')
        self.assertEqual(only(one, types(declined=('__swift5_types',)))['disposition'], 'unobserved')
        uninterpreted = json.loads(none)
        uninterpreted['uninterpretedSections'] = ['__DATA,__swift5_types']
        self.assertEqual(only(one, C.canonical(uninterpreted))['disposition'], 'unobserved')

    def test_without_field_metadata(self):
        plain, imported = types(nominal('M.A')), types(nominal('__C.A'))
        bare = types(field_metadata=False)
        self.assertEqual(only(plain, bare)['disposition'], 'removed')
        self.assertEqual(only(imported, bare)['disposition'], 'unobserved')
        self.assertEqual(C.compare(bare, bare)['before']['complete'], ['type', 'protocol', 'conformance'])

    def test_an_unkeyed_item(self):
        bad = {'address': '0x1', 'type': {'declined': 'nullReference'}, 'size': 1, 'alignment': 1, 'stride': 1,
               'extraInhabitants': 0}
        good = dict(bad, type=ref('M.A'))
        result = C.compare(made(builtinLayouts=[good]), made(builtinLayouts=[bad]))
        self.assertEqual(result['totals']['layout']['unkeyedAfter'], 1)
        self.assertEqual(result['rows'][0]['disposition'], 'unobserved')

    def test_an_ambiguous_key(self):
        def hidden(*texts, **more):
            return nominal('M.H', [field('x', text) for text in texts], private=True, **more)

        a, b = hidden('Swift.Int'), hidden('Swift.String')
        same = C.compare(types(a, b), types(b, a))
        self.assertEqual((same['rows'], same['totals']['type']['unchanged']), ([], 2))
        self.assertEqual(only(types(a, a, b), types(a, b, b))['disposition'], 'ambiguous')
        for gap in (hidden('Swift.Int', unrecognizedFlags=1), hidden(metadata='absent'),
                    nominal('M.H', [field(None)], private=True)):
            row = only(types(gap, b), types(gap, b))
            self.assertEqual((row['disposition'], row['before'], row['after']), ('ambiguous', 2, 2))
        imported = nominal('__C.E', kind='enum', metadata='absent')
        self.assertEqual(rows(types(imported, imported), types(imported, imported)), [])


class PairTests(unittest.TestCase):
    def test_changes_and_values_that_are_none(self):
        generic = {'parameters': [{'name': 'A', 'kind': 'pack'}, {'kind': 'value'}]}
        row = only(types(nominal('M.A')), types(nominal('M.A', private=True, generic=generic)))
        self.assertEqual(row['disposition'], 'changed')
        self.assertEqual(row['changes'], [{'facet': 'private', 'before': False, 'after': True},
                                          {'facet': 'parameters', 'after': ['each A', 'let #1']}])
        zero = nominal('M.E', kind='enum', payloadCases=0)
        row = only(types(nominal('M.E')), types(zero))
        self.assertIn({'facet': 'payloadCases', 'after': 0}, row['changes'])

    def test_gaps_and_their_reasons(self):
        unread = {'kind': 'conformance', 'subject': {'mangled': 'x', 'declined': 'textLimit'}}
        entry = nominal('M.A', generic={'requirements': [unread]}, unrecognizedFlags=2)
        row = only(types(entry), types(entry))
        self.assertEqual(row['disposition'], 'notCompared')
        self.assertEqual(row['gaps'], [{'facet': 'flags', 'before': 'unrecognizedFlags', 'after': 'unrecognizedFlags'},
                                       {'facet': 'requirements', 'before': 'textLimit', 'after': 'textLimit'}])
        declined = nominal('M.A', declined=['trailing:prespecialized', 'generic:genericFlags'])
        row = only(types(declined), types(nominal('M.A')))
        self.assertIn({'facet': 'traits', 'before': 'trailing:prespecialized'}, row['gaps'])

    def test_protocol_requirements(self):
        def protocol(**more):
            requirement = {'index': 0, 'kind': 'getter', 'instance': True, **more}
            return made(protocols=[{'name': 'M.P', 'flags': 3, 'requirements': [requirement]}])

        row = only(protocol(), protocol(associatedType='Element', defaultType=ref('Swift.Int'), default='0x4'))
        self.assertEqual(row['changes'], [{'facet': 'requirements', 'before': ['getter instance'],
                                           'after': ['getter instance Element = Swift.Int default']}])
        row = only(protocol(), protocol(unrecognizedFlags=64, declined='unrecognizedFlags'))
        self.assertEqual(row['gaps'], [{'facet': 'requirements', 'after': 'unrecognizedFlags'}])

    def test_a_conformance_and_an_associated_type(self):
        def conformance(**more):
            return made(conformances=[{'type': {'name': 'M.A'}, 'protocol': {'symbol': '$sSHMp'}, 'flags': 0, **more}])

        row = only(conformance(), conformance(retroactiveContext={'kind': 'module'}, globalActor=ref('Swift.MainActor'),
                                              traits=['conformanceOfProtocol', 'resilientWitnesses', 'retroactive']))
        self.assertEqual(row['key'], ['M.A', '$sSHMp'])
        self.assertEqual(row['gaps'], [{'facet': 'retroactiveContext', 'after': 'noName'}])
        self.assertEqual(row['changes'][0], {'facet': 'traits', 'after': ['conformanceOfProtocol', 'retroactive']})

        def associated(text):
            return made(associatedTypes=[{'conforming': ref('M.A'), 'protocol': ref('M.P'),
                                          'types': [{'name': 'E', 'type': ref(text)}]}])

        row = only(associated('Swift.Int'), associated('Swift.Bool'))
        self.assertEqual((row['key'], row['changes'][0]['after']), (['M.A', 'M.P', 'E'], 'Swift.Bool'))


class FieldTests(unittest.TestCase):
    def test_entries_and_order(self):
        before = types(nominal('M.A', [field('b'), field('c'), field('d'), field('e')]))
        after = types(nominal('M.A', [field('e', artificial=True), field('b'), field('c', 'T'),
                                      {'name': 'a', 'type': {'declined': 'textLimit'}}]))
        row = only(before, after)
        self.assertEqual(row['fields'], [
            {'name': 'a', 'disposition': 'added', 'gapAfter': 'textLimit'},
            {'name': 'c', 'disposition': 'changed', 'before': 'let c: Swift.Int', 'after': 'let c: T'},
            {'name': 'd', 'disposition': 'removed', 'before': 'let d: Swift.Int'},
            {'name': 'e', 'disposition': 'changed', 'before': 'let e: Swift.Int',
             'after': 'artificial let e: Swift.Int'}])
        self.assertEqual(row['changes'], [{'facet': 'fieldOrder', 'before': ['b', 'c', 'e'], 'after': ['e', 'b', 'c']}])

    def test_order_of_enum_cases(self):
        def enum(names, payload):
            return types(nominal('M.E', [field(n, 'T' if i < payload else None) for i, n in enumerate(names)],
                                 kind='enum', payloadCases=payload, emptyCases=len(names) - payload))

        row = only(enum('pqrs', 2), enum('rqps', 3))
        order = next(c for c in row['changes'] if c['facet'] == 'fieldOrder')
        # r gained a payload, so it has no place; s is the only case without one on both sides.
        self.assertEqual((order['before'], order['after']), (['p', 'q', 's'], ['q', 'p', 's']))

    def test_by_position(self):
        before = types(nominal('M.A', [field('a'), field('b')]))
        row = only(before, types(nominal('M.A', [field(None), field('b', 'T', mutable=True)])))
        self.assertEqual(row['gaps'], [{'facet': 'fieldNames', 'after': 'noName'}])
        self.assertEqual(row['changes'], [{'facet': 'fieldList', 'before': ['let _: Swift.Int', 'let _: Swift.Int'],
                                           'after': ['let _: Swift.Int', 'var _: T']}])
        row = only(before, types(nominal('M.A', [field('a'), field('a')])))
        self.assertEqual((row['disposition'], [c['facet'] for c in row['changes']]), ('changed', ['fieldList']))
        row = only(before, types(nominal('M.A', [field('a'), field('b', declined='fieldFlags')])))
        self.assertEqual((row['disposition'], row['gaps']),
                         ('notCompared', [{'facet': 'fieldList', 'after': 'fieldFlags'}]))

    def test_field_metadata_and_the_imported_exception(self):
        row = only(types(nominal('M.A')), types(nominal('M.A', metadata='declined:fieldKind')))
        self.assertEqual(row['gaps'], [{'facet': 'fields', 'after': 'declined:fieldKind'}])
        imported = types(nominal('__C.E', kind='enum', metadata='absent'))
        self.assertEqual(rows(imported, imported), [])
        bare = types(nominal('__C.E', kind='enum', metadata='absent'), field_metadata=False)
        self.assertEqual(only(imported, bare)['gaps'][0]['facet'], 'fields')

    def test_two_spellings_of_one_name_are_two(self):
        row = only(types(nominal('M.A', [field('\u00e9')])), types(nominal('M.A', [field('e\u0301')])))
        self.assertEqual([(f['name'], f['disposition']) for f in row['fields']],
                         [('e\u0301', 'added'), ('\u00e9', 'removed')])


class DocumentTests(unittest.TestCase):
    PAIRS = (('kinds-onone', 'kinds-o'), ('kinds-onone', 'names-off'), ('kinds-onone', 'reflection-off'),
             ('kinds-onone', 'kinds-no-chained'), ('generics', 'imports'))
    SWAPPED = {'before': 'after', 'after': 'before', 'added': 'removed', 'removed': 'added',
               'gapBefore': 'gapAfter', 'gapAfter': 'gapBefore', 'unobservedBefore': 'unobservedAfter',
               'unobservedAfter': 'unobservedBefore', 'ambiguousBefore': 'ambiguousAfter',
               'ambiguousAfter': 'ambiguousBefore', 'unkeyedBefore': 'unkeyedAfter', 'unkeyedAfter': 'unkeyedBefore'}

    def swapped(self, value):
        if isinstance(value, dict):
            return {self.SWAPPED.get(key, key): self.SWAPPED.get(item, item) if key == 'disposition'
                    else self.swapped(item) for key, item in value.items()}
        return [self.swapped(item) for item in value] if isinstance(value, list) else value

    def test_accounting_symmetry_and_identity(self):
        for before, after in self.PAIRS:
            with self.subTest((before, after)):
                result = C.compare(raw(before), raw(after))
                for total in result['totals'].values():
                    both = total['unchanged'] + total['changed'] + total['notCompared']
                    for side, other in (('Before', 'removed'), ('After', 'added')):
                        self.assertEqual(total[side.lower()], both + total[other] + total['unobserved' + side]
                                         + total['ambiguous' + side] + total['unkeyed' + side])
                self.assertEqual(self.swapped(result), C.compare(raw(after), raw(before)))
                for row in C.compare(raw(before), raw(before))['rows']:
                    self.assertIn(row['disposition'], ('notCompared', 'ambiguous'))

    def test_one_source_two_builds(self):
        for after in ('kinds-o', 'names-off', 'reflection-off'):
            found = {row['disposition'] for row in rows(raw('kinds-onone'), raw(after))}
            self.assertFalse(found & {'changed', 'added', 'removed'}, after)

    def test_order_of_rows(self):
        names = ['M.\U00010000', 'M.\ufffd', 'M.ab', 'M.a', 'M.Z']
        found = rows(types(*map(nominal, names)), types())
        self.assertEqual([row['key'][0] for row in found], sorted(names, key=str.encode))

    def test_both_limits(self):
        before, after = types(nominal('M.A')), types()
        # One row and one element of its key; 'type', 'M.A' and 'removed' are 14 bytes.
        for name, fits in (('ITEM_LIMIT', 2), ('STRING_LIMIT', 14)):
            with mock.patch.object(C, name, fits):
                self.assertEqual(len(rows(before, after)), 1)
            with mock.patch.object(C, name, fits - 1), self.assertRaises(C.Refusal) as caught:
                C.compare(before, after)
            self.assertEqual(caught.exception.code, 'documentLimit')


class CommandTests(unittest.TestCase):
    def run_command(self, before, after):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('before.json', 'after.json')]
            for path, data in zip(paths, (before, after)):
                path.write_bytes(data)
            return subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), *map(str, paths)], capture_output=True)

    def test_document_and_refusal(self):
        done = self.run_command(raw('kinds-onone'), raw('names-off'))
        self.assertEqual((done.returncode, done.stderr), (0, b''))
        self.assertEqual(done.stdout, C.canonical(C.compare(raw('kinds-onone'), raw('names-off'))))
        done = self.run_command(raw('plain-c'), b'{}\n')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, b'', b'modelMismatch\n'))

    def test_changed_bytes_end_in_a_document_or_a_refusal(self):
        data = raw('legacy')
        chooser = random.Random(1)
        for _ in range(100):
            changed = bytearray(data)
            changed[chooser.randrange(len(changed))] = chooser.choice(b'"\\{}[]:,019aftnux \x00\xff')
            try:
                C.canonical(C.compare(data, bytes(changed)))
            except C.Refusal as refusal:
                self.assertIn(refusal.code, ('invalidDocument', 'modelMismatch'))


if __name__ == '__main__':
    unittest.main()
