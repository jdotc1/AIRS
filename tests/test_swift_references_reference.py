"""docs/swift/SWIFT_REFERENCES_CONTRACT.md §5: the checks of the reference reader."""

import bisect
import collections
import hashlib
import importlib.util
import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


R = load('swift_references_reference', 'scripts/swift_references_reference.py')


def images():
    return sorted(FIXTURES.glob('swift-*/images/*'))


def hand_made(path):
    """An image that was assembled and not compiled."""
    return 'synthetic' in path.name or path.name == 'names.macho'


def read(path):
    reader = R.References(path.read_bytes())
    return reader, reader.document()


def offset_of(image, address):
    segment = image.segment_of(address, 1)
    return segment.offset + address - segment.address


class ReferencesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = {path: read(path) for path in images()}

    def test_every_image_gives_the_committed_digest(self):
        expected = json.loads((FIXTURES / 'swift-references/digests.json').read_text(encoding='utf-8'))
        actual = {path.relative_to(FIXTURES).as_posix(): hashlib.sha256(R.M.canonical(document)).hexdigest()
                  for path, (_, document) in self.found.items()}
        self.assertEqual(actual, expected)

    def test_the_rows_give_back_the_bytes_of_every_complete_record(self):
        """§5.1."""
        words = 0
        for path, (reader, document) in self.found.items():
            complete = {entry['address'] for entry in document['records'] if entry['complete']}
            for row in document['references']:
                if row['record'] not in complete:
                    continue
                place = int(row['record'], 16) + row['offset']
                with self.subTest(path.name, place=hex(place)):
                    if row['form'] in ('relative', 'relativeSlot'):
                        target = int(row['slot' if row['form'] == 'relativeSlot' else 'address'], 16)
                        word = (target + row.get('tag', 0) - place).to_bytes(4, 'little', signed=True)
                        self.assertEqual(word, reader.image.read(place, 4))
                        words += 1
                    else:
                        found = reader.slot(place)
                        # An address is stated without its tag and without what the layout adds to it.
                        keys = ('symbol', 'high8', 'auth') + (('addend',) if row['form'] == 'bind' else ())
                        self.assertEqual({key: row.get(key) or None for key in keys},
                                         {key: found.get(key) or None for key in keys})
                        if row['form'] == 'absolute':
                            self.assertEqual(int(row['address'], 16) + row.get('tag', 0) + row.get('addend', 0),
                                             int(found['address'], 16))
        self.assertGreater(words, 10_000)

    def test_alignments_hold_and_tags_fit_their_targets(self):
        """§5.1: what a copy may rely on when it places a record somewhere else."""
        checked = 0
        for path, (_, document) in self.found.items():
            records = {int(e['address'], 16): e for e in document['records'] if 'end' in e}
            starts = sorted(records)
            for address, entry in records.items():
                # Only a hand-made image breaks an alignment, and then the record is not complete.
                if not hand_made(path) or entry['complete']:
                    with self.subTest(path.name, record=hex(address), kind=entry['kind']):
                        self.assertEqual(address % entry['alignment'], 0)
            for row in document['references']:
                if row['form'] == 'relativeSlot':  # the tag is on the way to a slot of eight bytes
                    record = records.get(int(row['record'], 16))
                    if hand_made(path) and not (record and record['complete']):
                        continue
                    with self.subTest(path.name, slot=row['slot']):
                        self.assertEqual(int(row['slot'], 16) % 8, 0)
                        self.assertLess(row.get('tag', 0), 8)
                    continue
                if 'address' not in row:
                    continue
                target = int(row['address'], 16)
                position = bisect.bisect_right(starts, target) - 1
                if position < 0 or target >= int(records[starts[position]]['end'], 16):
                    continue
                entry = records[starts[position]]
                if not entry['complete']:
                    continue
                offset = target - starts[position]
                self.assertEqual(row.get('targetOffset', 0), offset if 'targetRecord' in row else 0)
                tag = row.get('tag', 0)
                with self.subTest(path.name, row=(row['record'], row['offset']), kind=entry['kind']):
                    self.assertLess(tag, entry['alignment'])
                    if tag:
                        self.assertEqual(offset % entry['alignment'], 0)
                checked += 1
        self.assertGreater(checked, 10_000)

    def test_the_slot_decoder_agrees_with_the_metadata_reader(self):
        """§5.2."""
        slots = 0
        for path, (reader, _) in self.found.items():
            for address in reader.fixed:
                try:
                    form, value = reader.fixups.resolve(address)
                except R.Declined:
                    continue
                found = reader.slot(address)
                key = int(found['address'], 16) if form == 'local' else found['symbol']
                self.assertEqual(key, value, (path.name, hex(address)))
                slots += 1
        self.assertGreater(slots, 10_000)

    def test_no_large_value_word_leads_to_a_record(self):
        """§5.3: small numbers (flags and counts) can do so by chance; a distance of 4 KiB or more cannot."""
        for path, (reader, _) in self.found.items():
            for record in reader.records.values():
                for offset, width, class_ in record.claimed:
                    if class_ != 'value':
                        continue
                    for at in range((offset + 3) & ~3, offset + width - 3, 4):
                        value = reader.image.i32(record.address + at)
                        target = record.address + at + value
                        if abs(value) >= 0x1000 and target != record.address:
                            self.assertNotIn(target, reader.records, (path.name, hex(record.address), at))

    def test_two_links_of_one_source_differ_only_in_references(self):
        """§5.1 by a second way: the same code, linked with chained fixups and with opcodes."""
        folder = FIXTURES / 'swift-runtime-metadata/images'
        (one, first), (two, second) = self.found[folder / 'kinds-onone.macho'], self.found[folder / 'kinds-no-chained.macho']
        kinds = ('conformanceDescriptor', 'classDescriptor', 'structDescriptor', 'enumDescriptor', 'protocolDescriptor')
        left, right = ([entry for entry in sorted(document['records'], key=lambda e: e['kind']) if entry['kind'] in kinds]
                       for document in (first, second))
        self.assertEqual([entry['kind'] for entry in left], [entry['kind'] for entry in right])
        self.assertEqual({entry['kind'] for entry in left}, set(kinds))
        for a, b in zip(left, right):
            self.assertTrue(a['complete'] and b['complete'])
            start, other = int(a['address'], 16), int(b['address'], 16)
            size = int(a['end'], 16) - start
            self.assertEqual(size, int(b['end'], 16) - other)
            rows = {row['offset'] + i for row in first['references'] if row['record'] == a['address']
                    for i in range(row['width'])}
            differ = {i for i, (x, y) in enumerate(zip(one.image.read(start, size), two.image.read(other, size)))
                      if x != y}
            self.assertLessEqual(differ, rows, a['address'])


    def test_the_order_of_the_roots_and_of_reading_changes_nothing(self):
        class Last(list):
            def pop(self):
                return list.pop(self, 0)

        class Reversed(R.References):
            def class_roots(self):
                R.References.table_roots(self)
                R.References.class_roots(self)

            def table_roots(self):
                pass

        for path, (_, document) in self.found.items():
            with self.subTest(path.name):
                reader = Reversed(path.read_bytes())
                reader.queue = Last()
                self.assertEqual(R.M.canonical(reader.document()), R.M.canonical(document))

    def test_every_fixup_inside_a_record_has_a_row(self):
        for path, (_, document) in self.found.items():
            if 'synthetic' in path.name:  # hand-made records share bytes on purpose
                continue
            with self.subTest(path.name):
                self.assertEqual([e for e in document['records'] if 'unclaimedFixup' in e.get('reasons', [])], [])

    def test_code_that_moved_changes_only_references(self):
        """§5.1: one object linked twice, the second time with other distances between code and data."""
        for pair in ('relink', 'classes'):
            with self.subTest(pair):
                folder = FIXTURES / 'swift-references/images'
                (one, first), (two, second) = self.found[folder / (pair + '-near.macho')], self.found[folder / (pair + '-far.macho')]
                left, right = (sorted(document['records'], key=lambda e: (e['kind'], int(e['address'], 16)))
                               for document in (first, second))
                self.assertEqual([entry['kind'] for entry in left], [entry['kind'] for entry in right])
                changed = {}
                for a, b in zip(left, right):
                    start, other = int(a['address'], 16), int(b['address'], 16)
                    size = int(a['end'], 16) - start
                    self.assertEqual(size, int(b['end'], 16) - other)
                    rows = {row['offset'] + i for row in first['references'] if row['record'] == a['address']
                            for i in range(row['width'])}
                    differ = {i for i, (x, y) in enumerate(zip(one.image.read(start, size), two.image.read(other, size)))
                              if x != y}
                    self.assertLessEqual(differ, rows, (a['kind'], a['address']))
                    changed[a['kind']] = changed.get(a['kind'], 0) + len(differ)
                # The method and override tables of the classes are among what moved.
                self.assertGreater(changed['classDescriptor'], 8)


    def test_type_metadata_and_what_initializes_it_moves_by_its_rows(self):
        """§2.10 to §2.12, on two links of types that the runtime completes: a consumer writes every complete
        record again. A slot is written by the loader's format, so it is compared as what it decodes to."""
        folder = FIXTURES / 'swift-references/images'
        seen, incomplete = set(), 0
        for name in ('initialization', 'relink', 'classes'):
            (one, first), (two, second) = (self.found[folder / f'{name}-{end}.macho'] for end in ('near', 'far'))
            kinds, points = self.move_by_rows(one, first, two, second)
            seen |= kinds
            incomplete += points if name == 'initialization' else 0
        self.assertLessEqual({'metadataCache', 'structMetadata', 'enumMetadata', 'valueWitnessTable',
                              'genericValuePattern'}, seen)
        self.assertGreaterEqual(incomplete, 3)  # the two enums and the struct with a resilient part

    def move_by_rows(self, one, first, two, second):
        """The kinds written, and the references to address points of metadata."""
        def records(document):
            rows = {}
            for row in document['references']:
                rows.setdefault(row['record'], []).append(row)
            return [(entry, rows.get(entry['address'], []))
                    for entry in sorted(document['records'], key=lambda e: (e['kind'], int(e['address'], 16)))]

        pairs = list(zip(records(first), records(second), strict=True))
        labels = {}
        for (a, rows), (b, others) in pairs:
            self.assertEqual((a['kind'], [row['offset'] for row in rows]), (b['kind'], [row['offset'] for row in others]))
            self.assertTrue(a['complete'] and b['complete'], a)
            labels[int(a['address'], 16)] = int(b['address'], 16)
        for (_, rows), (_, others) in pairs:
            for row, other in zip(rows, others):
                key = 'slot' if row['form'] == 'relativeSlot' else 'address'
                if key in row:
                    old, new = int(row[key], 16), int(other[key], 16)
                    self.assertEqual(labels.setdefault(old, new), new, hex(old))
        seen = set()
        for (a, rows), (b, others) in pairs:
            start, moved = int(a['address'], 16), int(b['address'], 16)
            size = int(a['end'], 16) - start
            self.assertEqual(size, int(b['end'], 16) - moved)
            data, real = bytearray(one.image.read(start, size)), bytearray(two.image.read(moved, size))
            for row, other in zip(rows, others):
                at, width = row['offset'], row['width']
                if width == 8:
                    found = two.slot(moved + at)
                    if 'symbol' in row:
                        self.assertEqual(found['symbol'], row['symbol'])
                    else:
                        value = labels[int(row['address'], 16)] + row.get('tag', 0) + row.get('addend', 0)
                        self.assertEqual(int(found['address'], 16), value, (a['kind'], at))
                    data[at:at + 8] = real[at:at + 8] = bytes(8)
                else:
                    key = 'slot' if row['form'] == 'relativeSlot' else 'address'
                    word = labels[int(row[key], 16)] + row.get('tag', 0) - (moved + at)
                    data[at:at + 4] = word.to_bytes(4, 'little', signed=True)
            self.assertEqual(data, real, (a['kind'], a['address']))
            seen.add(a['kind'])
        metadata = {int(e['address'], 16) for e in first['records'] if e['kind'].endswith('Metadata')}
        return seen, sum(row.get('targetOffset') == 16 and int(row['targetRecord'], 16) in metadata
                         for row in first['references'])

    def test_a_consumer_writes_a_moved_record_from_its_bytes_and_rows(self):
        """The use of the document: the bytes with the references taken out, each written again against the
        new address of its target. The two links give the new addresses."""
        folder = FIXTURES / 'swift-references/images'
        (one, first), (two, second) = self.found[folder / 'relink-near.macho'], self.found[folder / 'relink-far.macho']

        def records(document):
            rows = {}
            for row in document['references']:
                rows.setdefault(row['record'], []).append(row)
            return [(entry, rows.get(entry['address'], []))
                    for entry in sorted(document['records'], key=lambda e: (e['kind'], int(e['address'], 16)))]

        pairs = list(zip(records(first), records(second), strict=True))
        labels = {}  # the consumer's labels: where a target of the first link stands in the second
        for (a, rows), (b, others) in pairs:
            self.assertEqual((a['kind'], [row['offset'] for row in rows]), (b['kind'], [row['offset'] for row in others]))
            labels[int(a['address'], 16)] = int(b['address'], 16)
        for (_, rows), (_, others) in pairs:
            for row, other in zip(rows, others):
                key = 'slot' if row['form'] == 'relativeSlot' else 'address'
                if key not in row:  # an imported symbol
                    self.assertEqual(row['symbol'], other['symbol'])
                    continue
                old, new = int(row[key], 16), int(other[key], 16)
                self.assertEqual(labels.setdefault(old, new), new, hex(old))
        written = 0
        for (a, rows), (b, _) in pairs:
            if not a['complete'] or not rows or any(row['width'] == 8 for row in rows):  # slots: the test above
                continue
            start, moved = int(a['address'], 16), int(b['address'], 16)
            data = bytearray(one.image.read(start, int(a['end'], 16) - start))
            expected = bytearray(two.image.read(moved, len(data)))
            for row in rows:
                data[row['offset']:row['offset'] + row['width']] = bytes(row['width'])
            for row in rows:
                key = 'slot' if row['form'] == 'relativeSlot' else 'address'
                target = labels[int(row[key], 16)] if key in row else None
                if row['width'] == 4:
                    word = target + row.get('tag', 0) - (moved + row['offset'])
                    data[row['offset']:row['offset'] + 4] = word.to_bytes(4, 'little', signed=True)
                    continue
                # An 8-byte slot is written by the linker from the expression; its chain is not the consumer's.
                found = two.slot(moved + row['offset'])
                if target is not None:
                    self.assertEqual(int(found['address'], 16),
                                     target + row.get('tag', 0) + row.get('addend', 0))
                else:
                    self.assertEqual(found['symbol'], row['symbol'])
                expected[row['offset']:row['offset'] + 8] = bytes(8)
            self.assertEqual(bytes(data), bytes(expected), (a['kind'], a['address']))
            written += 1
        self.assertGreater(written, 10)


    def test_the_uncovered_ranges_and_the_records_make_up_each_section(self):
        """§4."""
        for path, (reader, document) in self.found.items():
            spans = sorted((int(e['address'], 16), int(e.get('end', e['address']), 16)) for e in document['records'])
            for section in document['sections']:
                start = int(section['address'], 16)
                if any('end' not in e for e in document['records']):
                    continue
                inside = {at for low, top in spans for at in range(max(low, start), min(top, start + section['size']))}
                gaps = {at for gap in section.get('uncovered', [])
                        for at in range(int(gap['address'], 16), int(gap['address'], 16) + gap['size'])}
                with self.subTest(path.name, section=section['section']):
                    self.assertFalse(inside & gaps)
                    self.assertEqual(len(inside) + len(gaps), section['size'])
                    for gap in section.get('uncovered', []):
                        if gap.get('zero'):
                            self.assertEqual(reader.image.read(int(gap['address'], 16), gap['size']), bytes(gap['size']))


class ObjectiveCDataTests(unittest.TestCase):
    def test_what_goes_along_with_a_subclass_of_an_objective_c_class(self):
        """§2.13: Panel is an NSObject subclass with three stored properties. Its class data and offset
        variables are records, and the sizes and offsets are their values."""
        for path in sorted((FIXTURES / 'swift-references/images').glob('classes-*.macho')):
            with self.subTest(path.name):
                reader, document = read(path)
                records = {e['address']: e for e in document['records']}
                rows = {}
                for row in document['references']:
                    rows.setdefault(row['record'], []).append(row)
                panel = [e for e in document['records'] if e['kind'] == 'classMetadata' and e.get('relies')]
                self.assertEqual(len(panel), 1)
                data = records[next(r for r in rows[panel[0]['address']] if r.get('tag') == 2)['address']]
                self.assertEqual((data['kind'], data['complete'], data['relies']),
                                 ('classData', True, ['superclassOfOtherImage']))
                start = int(data['address'], 16)
                self.assertEqual(reader.image.u32(start + 4), 8)  # NSObject's size, a value of the record
                ivars = records[next(r for r in rows[data['address']] if r['offset'] == 48)['address']]
                variables = [records[r['address']] for r in rows[ivars['address']] if (r['offset'] - 8) % 32 == 0]
                self.assertEqual([(v['kind'], v['complete']) for v in variables], [('objcIvarOffset', True)] * 3)
                # Swift code loads these variables with 8 bytes.
                self.assertEqual([(int(v['end'], 16) - int(v['address'], 16), v['alignment']) for v in variables],
                                 [(8, 8)] * 3)
                offsets = [int.from_bytes(reader.image.read(int(v['address'], 16), 8), 'little')
                           for v in variables]
                self.assertEqual((offsets[0], offsets), (8, sorted(offsets)))
                self.assertLess(offsets[-1], reader.image.u32(start + 8))


class ResilientClassTests(unittest.TestCase):
    """§2.12: classes of Resilient.swift, whose superclass stands in a library built with library evolution."""

    def test_the_pattern_leads_to_the_class_data_the_metaclass_and_the_lists(self):
        for path in sorted((FIXTURES / 'swift-references/images').glob('resilient-*.macho')):
            with self.subTest(path.name):
                reader, document = read(path)
                self.assertEqual([e for e in document['records'] if not e['complete']], [])
                records = {e['address']: e for e in document['records']}
                rows = {}
                for row in document['references']:
                    rows.setdefault(row['record'], {})[row['offset']] = row

                def size(entry):
                    return int(entry['end'], 16) - int(entry['address'], 16)

                found = []
                for pattern in (e for e in document['records'] if e['kind'] == 'resilientClassPattern'):
                    data, meta = (records[rows[pattern['address']][at]['address']] for at in (16, 20))
                    self.assertEqual((size(pattern), data['kind'], size(data), meta['kind'], size(meta)),
                                     (24, 'classData', 72, 'metaclass', 40))
                    self.assertNotIn('relies', data)
                    ivars = rows[data['address']].get(48)
                    offsets = []
                    if ivars:
                        listed = records[ivars['address']]
                        count = reader.image.u32(int(listed['address'], 16) + 4)
                        self.assertEqual(size(listed), 8 + 32 * count)
                        offsets = [records[rows[listed['address']][8 + 32 * i]['address']] for i in range(count)]
                        self.assertEqual({(e['kind'], size(e), e['alignment']) for e in offsets},
                                         {('objcIvarOffset', 8, 8)})
                    found.append(len(offsets))
                # Stored has two properties, Plain none and Grandchild one.
                self.assertEqual(sorted(found), [0, 1, 2])


class RootTests(unittest.TestCase):
    """§1.1."""

    def setUp(self):
        self.data = (FIXTURES / 'swift-references/images/relink-near.macho').read_bytes()
        self.document = R.read_image(self.data)

    def test_a_root_the_image_leads_to_changes_nothing(self):
        entry = next(e for e in self.document['records'] if e['kind'] == 'classDescriptor')
        roots = [(int(entry['address'], 16), entry['kind'])]
        self.assertEqual(R.read_image(self.data, roots), self.document)

    def test_a_given_root_is_marked(self):
        gap = next(gap for section in self.document['sections'] for gap in section.get('uncovered', [])
                   if not gap.get('zero'))
        address = int(gap['address'], 16)
        document = R.read_image(self.data, [(address, 'cString')])
        entry = next(e for e in document['records'] if e['address'] == gap['address'])
        self.assertEqual(entry['root'], 'given')
        self.assertEqual([e for e in document['records'] if e.get('root') != 'given'], self.document['records'])

    def test_a_file_that_is_no_roots_file_is_refused(self):
        for text in (b'{"x": 1}', b'[{"address": "0x1"}]', b'[{"address": "0x1", "kind": 1}]', b'[1]', b'\xff'):
            with self.subTest(text=text), self.assertRaisesRegex(R.Refusal, 'rootsRefused'):
                R.read_roots(text)
        self.assertEqual(R.read_roots(b'{"roots": []}'), ([], None))

    def test_a_root_past_the_limit_is_taken_back(self):
        gap = next(gap for section in self.document['sections'] for gap in section.get('uncovered', [])
                   if not gap.get('zero') and gap['size'] > 1)
        reader = R.References(self.data, [(int(gap['address'], 16), 'cString')])
        reader.roots()
        reader.drain()
        before, count = list(reader.records), reader.count
        # The record of the root is allowed, and no claim of it.
        limit, R.M.ITEM_LIMIT = R.M.ITEM_LIMIT, count + 1
        try:
            reader.add_given()
            self.assertEqual(reader.level, {})
        finally:
            R.M.ITEM_LIMIT = limit
        self.assertEqual([root['reason'] for root in reader.declined], ['limit'])
        self.assertEqual((list(reader.records), reader.count), (before, count + 1))

    def stated(self, document):
        given = {e['address'] for e in document['records'] if e.get('root') == 'given'}
        return ([e for e in document['records'] if e['address'] not in given],
                [row for row in document['references'] if row['record'] not in given], given)

    def test_a_bad_root_is_declined_and_changes_nothing_else(self):
        record = next(e for e in self.document['records'] if e['kind'] == 'classDescriptor')
        address = int(record['address'], 16)
        roots = [(address, 'thing'), (1 << 40, 'cString'), (1, 'cString'), (address, 'cString')]
        document = R.read_image(self.data, roots)
        self.assertEqual([root['reason'] for root in document['rootsDeclined']],
                         ['unknownKind', 'unmapped', 'outsideSections', 'duplicateKind'])
        self.assertEqual({k: v for k, v in document.items() if k != 'rootsDeclined'}, self.document)

    def test_a_wrong_root_does_not_spoil_what_the_image_states(self):
        """Roots inside every record, as records of every kind: each is wrong."""
        kinds = list(R.STATED)
        roots = [(int(e['address'], 16) + offset, kinds[(number + offset) % len(kinds)])
                 for number, e in enumerate(self.document['records']) for offset in (1, 4, 8)]
        document = R.read_image(self.data, roots)
        records, rows, given = self.stated(document)
        self.assertEqual(records, self.document['records'])
        self.assertEqual(rows, self.document['references'])
        self.assertGreater(len(given), 100)
        spans = [(int(e['address'], 16), int(e['end'], 16)) for e in records]
        for entry in document['records']:
            start = int(entry['address'], 16)
            if entry['address'] in given and any(low <= start < top for low, top in spans):
                self.assertFalse(entry['complete'], entry)


class ImportTests(unittest.TestCase):
    """§3.1, with the rows that a record writes for the slots of imports.c."""

    def rows(self, data):
        reader = R.References(data)
        found = {}
        for address in reader.fixed:
            record = R.Record(reader, address, 'cString')
            record.pointer(0)
            row = record.rows[0]
            if row['symbol'] in ('table', 'optional_value'):
                found[row['symbol'], row.get('addend', 0)] = row
        return found

    def test_addends_and_weak_imports_name_their_library(self):
        for name in ('imports-chained', 'imports-opcodes'):
            with self.subTest(name):
                rows = self.rows((FIXTURES / 'swift-references/images' / (name + '.macho')).read_bytes())
                self.assertEqual(sorted(rows), [('optional_value', 0), ('table', 0), ('table', 12), ('table', 400)])
                for (symbol, _), row in rows.items():
                    self.assertEqual((row['form'], row['ordinal'], row['library'], row.get('weak', False)),
                                     ('bind', 1, '@rpath/libprovider.dylib', symbol == 'optional_value'))
                    self.assertNotIn('ordinalOutOfRange', row)

    def test_an_ordinal_past_the_load_commands_refuses_nothing(self):
        data = bytearray((FIXTURES / 'swift-references/images/imports-chained.macho').read_bytes())
        image = R.M.Image(bytes(data))
        fixups = R.M.Fixups(image)
        form, count, width = fixups.header
        for number in range(count):
            data[image.fixup_commands[0][0] + fixups.imports + number * width] = 9
        for row in self.rows(bytes(data)).values():
            self.assertEqual((row['ordinal'], row['ordinalOutOfRange']), (9, True))
            self.assertNotIn('library', row)


class RootsFromStaticDataTests(unittest.TestCase):
    """§1.1: scripts/swift_reference_roots.py."""

    def test_the_proven_names_of_the_same_image_become_roots(self):
        data = (FIXTURES / 'swift-static-data/images/keypaths-o.macho').read_bytes()
        static = load('swift_static_data_reference', 'scripts/swift_static_data_reference.py')
        maker = load('swift_reference_roots', 'scripts/swift_reference_roots.py')
        lines = static.lines(static.read_static_data(data)).decode('utf-8').splitlines()
        made = maker.roots(data, iter(lines))
        roots, source = R.read_roots(R.M.canonical(made))
        self.assertTrue(source.startswith('airs.swift-static-data swift-static-data-v'))
        plain, document = R.read_image(data), R.read_image(data, roots, source)
        self.assertEqual(document['rootsSource'], source)
        self.assertNotIn('rootsDeclined', document)
        self.assertGreater(len(document['records']), len(plain['records']))
        self.assertTrue(all(e['complete'] for e in document['records']))
        with self.assertRaisesRegex(maker.R.Refusal, 'anotherImage'):
            maker.roots(data + b'\0', iter(lines))


class KeyPathTests(unittest.TestCase):
    """§2.18 to §2.20, against what the static data reader proves."""

    def test_the_patterns_as_roots_end_where_the_static_data_reader_says(self):
        static = load('swift_static_data_reference', 'scripts/swift_static_data_reference.py')
        kinds = ('keyPathPattern', 'genericEnvironment', 'keyPathArgumentWitnesses')
        seen = collections.Counter()
        for path in sorted((FIXTURES / 'swift-static-data/images').glob('keypaths-*.macho')):
            data = path.read_bytes()
            proven = [r for r in static.read_static_data(data)['records'] if r.get('kind') in kinds]
            document = R.read_image(data, [(int(r['address'], 16), r['kind']) for r in proven
                                           if r['kind'] == 'keyPathPattern'])
            records = {entry['address']: entry for entry in document['records']}
            for record in proven:
                with self.subTest(path.name, address=record['address'], kind=record['kind']):
                    entry = records[record['address']]
                    self.assertEqual((entry['kind'], entry.get('end'), entry['complete']),
                                     (record['kind'], record['end'], True))
                    seen[record['kind']] += 1
        self.assertEqual(set(seen), set(kinds))


class AsyncFunctionPointerTests(unittest.TestCase):
    """§2.21, against what the static data reader proves."""

    def test_the_proven_pointers_as_roots_are_a_function_and_a_size(self):
        static = load('swift_static_data_reference', 'scripts/swift_static_data_reference.py')
        seen = 0
        for path in sorted((FIXTURES / 'swift-static-data/images').glob('*-o.macho')):
            data = path.read_bytes()
            proven = [r for r in static.read_static_data(data)['records'] if r.get('kind') == 'asyncFunctionPointer']
            document = R.read_image(data, [(int(r['address'], 16), r['kind']) for r in proven])
            records = {entry['address']: entry for entry in document['records']}
            rows = {row['record']: row for row in document['references']
                    if records[row['record']]['kind'] == 'asyncFunctionPointer'}
            for record in proven:
                with self.subTest(path.name, address=record['address']):
                    entry = records[record['address']]
                    self.assertEqual((entry['end'], entry['complete']), (record['end'], True))
                    self.assertEqual(rows[record['address']]['offset'], 0)
                    if 'references' in record:  # a record that is only declared states none there
                        self.assertEqual(rows[record['address']]['address'], record['references'][0]['address'])
                    seen += 1
        self.assertGreater(seen, 0)

    def test_without_roots_the_descriptors_lead_to_proven_pointers_only(self):
        static = load('swift_static_data_reference', 'scripts/swift_static_data_reference.py')
        seen = 0
        for path in sorted((FIXTURES / 'swift-static-data/images').glob('*-o.macho')):
            data = path.read_bytes()
            found = {e['address'] for e in R.read_image(data)['records'] if e['kind'] == 'asyncFunctionPointer'}
            if not found:
                continue
            proven = {r['address'] for r in static.read_static_data(data)['records']
                      if r.get('kind') == 'asyncFunctionPointer'}
            with self.subTest(path.name):
                self.assertLessEqual(found, proven)
                seen += len(found)
        self.assertGreater(seen, 0)


class LateRecordTests(unittest.TestCase):
    """§2.10 to §2.12: records whose length is stated by what leads to them, and damaged targets."""

    def setUp(self):
        self.data = (FIXTURES / 'swift-references/images/initialization-near.macho').read_bytes()
        self.reader = R.References(self.data)
        self.document = self.reader.document()

    def records(self, kind):
        return [int(e['address'], 16) for e in self.document['records'] if e['kind'] == kind]

    def test_no_record_is_reached_below_zero(self):
        image = self.reader.image
        descriptor = next(a for kind in ('structDescriptor', 'enumDescriptor') for a in self.records(kind)
                          if image.u32(a) >> 16 & 3 == 1 and not image.u32(a) & 0x80)
        data = bytearray(self.data)
        struct.pack_into('<i', data, offset_of(image, descriptor + 32), 4 - (descriptor + 32))
        found = R.read_image(bytes(data))
        self.assertEqual([e for e in found['records'] if e['address'].startswith('-')], [])
        row = next(r for r in found['references'] if r['record'] == hex(descriptor) and r['offset'] == 32)
        self.assertEqual(row['address'], '0x4')

    def test_a_table_or_extra_data_that_nothing_leads_to_is_not_taken_as_whole(self):
        image = self.reader.image
        reader = R.References(self.data)
        reader.document()
        table = next(a for a, r in reader.records.items()
                     if r.kind == 'valueWitnessTable' and r.enums == {True} and r.runtime)
        metadata = next(a for a in self.records('enumMetadata')
                        if any(row['record'] == hex(a) and row.get('address') == hex(table)
                               for row in self.document['references']))
        # Without the sections nothing is stated, and only the roots lead to anything.
        data = bytearray(self.data)
        struct.pack_into('<I', data, offset_of(image, table + 80), 0)  # the flags do not tell the length
        for name in (b'__swift5_types', b'__swift5_proto', b'__swift5_protos', b'__swift5_fieldmd',
                     b'__swift5_assocty'):
            at = data.find(name.ljust(16, b'\0'))
            if at >= 0:
                struct.pack_into('<Q', data, at + 40, 0)
        for order, whole in (((metadata, table), True), ((table, metadata), False)):
            kinds = {metadata: 'enumMetadata', table: 'valueWitnessTable'}
            found = R.References(bytes(data), [(a, kinds[a]) for a in order]).document()
            entry = next(e for e in found['records'] if e['address'] == hex(table))
            self.assertEqual((entry['complete'], 'enumWitnesses' in entry.get('reasons', ())),
                             (whole, not whole))
        found = R.References(bytes(data), [(table, 'metadataExtraData')]).document()
        self.assertEqual([d['reason'] for d in found['rootsDeclined']], ['noLength'])
        self.assertNotIn(hex(table), [e['address'] for e in found['records']])


class UnreadFixupTests(unittest.TestCase):
    """§3.2."""

    def unread(self, data):
        document = R.read_image(bytes(data))
        self.assertEqual(document.get('fixups'), 'notRead')
        self.assertTrue(document['records'])
        for entry in document['records']:
            self.assertIn('fixupsNotRead', entry['reasons'], entry)
        self.assertEqual(document['counts']['complete'], 0)

    def test_an_image_of_the_old_format(self):
        data = (FIXTURES / 'swift-references/images/old-pointers.macho').read_bytes()
        self.assertEqual(struct.unpack_from('<H', *self.entry(data, 0, 6))[0], 1)
        self.unread(data)

    def entry(self, data, number, offset):
        """The file's bytes and the offset of a field of the `number`th segment that has chains."""
        image = R.M.Image(bytes(data))
        fixups = R.M.Fixups(image)
        at = [at for at in fixups.table if at][number]
        return data, image.fixup_commands[0][0] + at + offset

    def test_one_segment_that_is_not_followed_spoils_every_record(self):
        original = (FIXTURES / 'swift-runtime-metadata/images/kinds-onone.macho').read_bytes()
        self.assertNotIn('fixups', R.read_image(original))
        self.assertGreater(len([at for at in R.M.Fixups(R.M.Image(original)).table if at]), 1)
        # In the last segment: an unknown format, a first fixup past the page, several chains in a page.
        for offset, value in ((6, 1), (6, 9), (22, 0x7000), (22, 0x8001)):
            with self.subTest(offset=offset, value=value):
                data = bytearray(original)
                struct.pack_into('<H', *self.entry(data, -1, offset), value)
                self.unread(data)


class ContextsWithoutAListTests(unittest.TestCase):
    """§2.22, against where the unstripped builds of Opaque.swift put the descriptors."""

    SUFFIXES = {'MQ': 'opaqueTypeDescriptor', 'MXX': 'anonymousDescriptor', 'MXE': 'extensionDescriptor'}

    def test_the_records_end_where_the_unstripped_build_says(self):
        truth = json.loads((FIXTURES / 'swift-references/opaque.json').read_text())
        self.assertEqual(len(truth), 4)
        for name, symbols in sorted(truth.items()):
            data = (FIXTURES / f'swift-references/images/{name}.macho').read_bytes()
            kinds = {int(s['address'], 16): next(k for suffix, k in self.SUFFIXES.items() if s['symbol'].endswith(suffix))
                     for s in symbols}
            # Parents lead to some of them; no name of this module leads to an opaque type of its own.
            reached = {int(e['address'], 16) for e in R.read_image(data)['records']} & set(kinds)
            self.assertIn('extensionDescriptor', {kinds[a] for a in reached})
            document = R.read_image(data, [(a, k) for a, k in sorted(kinds.items()) if k == 'opaqueTypeDescriptor'])
            records = {int(e['address'], 16): e for e in document['records']}
            for symbol in symbols:
                address = int(symbol['address'], 16)
                with self.subTest(name, symbol=symbol['symbol']):
                    entry = records[address]
                    self.assertEqual((entry['kind'], entry['complete']), (kinds[address], True), entry)
                    # The last one of a section has no symbol behind it there.
                    limit = next(start + length for segment in R.M.Image(data).segments
                                 for _, start, length in segment.sections if start <= address < start + length)
                    end, after = int(entry['end'], 16), min(int(symbol['next'], 16), limit)
                    self.assertTrue(after - 3 <= end <= after, (hex(end), hex(after)))

    def test_the_roots_script_finds_the_descriptors_that_code_passes_to_the_runtime(self):
        static = load('swift_static_data_reference', 'scripts/swift_static_data_reference.py')
        maker = load('swift_reference_roots', 'scripts/swift_reference_roots.py')
        truth = json.loads((FIXTURES / 'swift-references/opaque.json').read_text())
        found = 0
        for name, symbols in sorted(truth.items()):
            data = (FIXTURES / f'swift-references/images/{name}.macho').read_bytes()
            lines = static.lines(static.read_static_data(data)).decode('utf-8').splitlines()
            opaque = {int(s['address'], 16) for s in symbols if s['symbol'].endswith('MQ')}
            made = {int(r['address'], 16) for r in maker.roots(data, iter(lines))['roots']
                    if r['kind'] == 'opaqueTypeDescriptor'}
            with self.subTest(name):
                self.assertLessEqual(made, opaque)
            found += len(made)
        self.assertGreater(found, 0)


class GapTests(unittest.TestCase):
    """§2.23, against where the unstripped builds of Gaps.swift and GapsAlone.swift put the descriptors."""

    SUFFIXES = {**ContextsWithoutAListTests.SUFFIXES, 'MXM': 'moduleDescriptor'}

    @classmethod
    def setUpClass(cls):
        cls.truth = json.loads((FIXTURES / 'swift-references/gaps.json').read_text())
        cls.data = {name: (FIXTURES / f'swift-references/images/{name}.macho').read_bytes() for name in cls.truth}
        # Two gaps, with names that lead to types of the section.
        cls.data['generics'] = (FIXTURES / 'swift-runtime-metadata/images/generics.macho').read_bytes()

    def kinds(self, name):
        return {int(s['address'], 16): next(kind for suffix, kind in self.SUFFIXES.items() if s['symbol'].endswith(suffix))
                for s in self.truth[name]}

    def changed(self, name, *changes):
        """A copy with words changed, each (address, word), and its document."""
        data, image = bytearray(self.data[name]), R.M.Image(self.data[name])
        for address, word in changes:
            struct.pack_into('<I', data, offset_of(image, address), word & 0xFFFFFFFF)
        return R.read_image(bytes(data))

    def gap(self, document):
        return {int(e['address'], 16): e for e in document['records'] if e.get('root') == 'gap'}

    def reasons(self, document):
        return [gap['reason'] for gap in document.get('gapsDeclined', [])]

    def test_every_descriptor_of_the_unstripped_builds_is_listed_and_no_other(self):
        self.assertEqual(len(self.truth), 8)
        tally = collections.Counter()
        for name, symbols in sorted(self.truth.items()):
            kinds, document = self.kinds(name), R.read_image(self.data[name])
            records = {int(e['address'], 16): e for e in document['records']}
            for symbol in symbols:
                address = int(symbol['address'], 16)
                with self.subTest(name, symbol=symbol['symbol']):
                    entry = records[address]
                    self.assertEqual((entry['kind'], entry['complete']), (kinds[address], True), entry)
                    limit = next(start + length for segment in R.M.Image(self.data[name]).segments
                                 for _, start, length in segment.sections if start <= address < start + length)
                    after = min(int(symbol['next'], 16), limit) if symbol['next'] else limit
                    self.assertTrue(after - 3 <= int(entry['end'], 16) <= after, entry)
            found = {address: entry['kind'] for address, entry in self.gap(document).items()
                     if entry['kind'] in self.SUFFIXES.values()}
            self.assertLessEqual(found.items(), kinds.items())
            self.assertNotIn('gapsDeclined', document)
            tally.update(found.values())
        self.assertEqual(sorted(tally), sorted(self.SUFFIXES.values()))

    def test_no_gap_of_a_compiled_image_is_declined_and_the_rest_of_the_document_stays(self):
        gaps = 0
        for path in images():
            reader = R.References(path.read_bytes())
            document = reader.document()
            without = R.References(path.read_bytes(), read_gaps=False).document()
            listed = {address: entry['address'] for address, entry in self.gap(document).items()}
            with self.subTest(path.name):
                if not hand_made(path) and path.name != 'changed.macho':
                    self.assertNotIn('gapsDeclined', document)
                self.assertEqual([e for e in document['records'] if e.get('root') != 'gap'], without['records'])
                self.assertEqual([row for row in document['references'] if row['record'] not in listed.values()],
                                 without['references'])
                self.assertEqual(without['gaps'], 'notRead')
            gaps += bool(listed)
        self.assertGreater(gaps, 40)

    def test_the_inverted_protocols_of_an_opaque_type_are_two_bytes_and_padding(self):
        """Made by hand: the installed compiler states them as conditions. The last name makes room."""
        name = 'gaps-arm64-o'
        image, document = R.M.Image(self.data[name]), R.read_image(self.data[name])
        address, entry = next((a, e) for a, e in self.gap(document).items()
                              if e['kind'] == 'opaqueTypeDescriptor' and image.u32(a) >> 16 > 1)
        flags, end = image.u32(address), int(entry['end'], 16)
        found = self.changed(name, (address, flags - 0x10000 | 0x20), (end - 4, 1))
        self.assertEqual(self.reasons(found), [])
        changed = self.gap(found)[address]
        self.assertEqual((int(changed['end'], 16), changed['complete']), (end - 2, True))
        self.assertEqual(set(self.gap(found)) - set(self.gap(document)), set())
        found = self.changed(name, (address, flags - 0x10000 | 0x20), (end - 4, 1 << 16))
        self.assertEqual(self.reasons(found), ['padding'])

    def test_a_gap_with_one_wrong_descriptor_is_declined_as_a_whole(self):
        name = 'gaps-alone-arm64-o'  # one gap, the whole section
        image, document = R.M.Image(self.data[name]), R.read_image(self.data[name])
        listed = self.gap(document)
        first = lambda kind: next(a for a, e in sorted(listed.items()) if e['kind'] == kind)
        last = lambda kind: next(a for a, e in sorted(listed.items(), reverse=True) if e['kind'] == kind)
        module, extension = first('moduleDescriptor'), first('extensionDescriptor')
        anonymous, opaque, final = first('anonymousDescriptor'), first('opaqueTypeDescriptor'), last('opaqueTypeDescriptor')
        name_of = int(next(row['address'] for row in document['references']
                           if int(row['record'], 16) == final and row['offset'] == int(listed[final]['end'], 16) - final - 4), 16)
        other = last('anonymousDescriptor')
        imported = next(int(row['slot'], 16) for row in document['references'] if 'slot' in row and 'symbol' in row)
        cases = {
            'a type, which has a list': ([(opaque, image.u32(opaque) & ~0x1F | 17)], 'kind'),
            'a flag that is not read': ([(extension, image.u32(extension) | 0x10000)], 'flags'),
            'flags of a module': ([(module, 0x40)], 'flags'),
            'one name too many': ([(final, image.u32(final) + 0x10000)], 'overshoot'),
            'more names than bytes': ([(opaque, image.u32(opaque) | 0xFFFF0000)], 'layout'),
            'a generic flag that is not read': ([(anonymous + 12, image.u32(anonymous + 12) | 1 << 19)], 'layout'),
            'a name outside its section': ([(int(listed[final]['end'], 16) - 4, module + 8 - (int(listed[final]['end'], 16) - 4))],
                                           'name'),
            'a name of a module inside the section': ([(module + 8, opaque + 4 - module - 8)], 'name'),
            'an empty name': ([(name_of & ~3, 0), ((name_of & ~3) + 4, 0)], 'name'),
            'a module with a parent': ([(module + 4, extension - module - 4)], 'context'),
            'a module with a parent in another image': ([(module + 4, imported + 1 - module - 4)], 'context'),
            'a parent in another image': ([(anonymous + 4, imported + 1 - anonymous - 4)], 'context'),
            'a parent that is no context': ([(anonymous + 4, 8 - 4)], 'context'),
            'a parent outside the image': ([(anonymous + 4, -1 << 30)], 'layout'),
            'an extension in an extension': ([(extension + 4, -4)], 'context'),
            'parents in a circle': ([(anonymous + 4, other - anonymous - 4), (other + 4, anonymous - other - 4)], 'context'),
        }
        for case, (changes, reason) in cases.items():
            with self.subTest(case):
                found = self.changed(name, *changes)
                self.assertEqual(self.reasons(found), [reason])
                self.assertEqual(self.gap(found), {})
                spans = [gap for section in found['sections'] if section['section'] == '__TEXT,__constg_swiftt'
                         for gap in section.get('uncovered', [])]
                self.assertEqual(spans, [])  # no record starts in it

    def test_a_section_that_ends_inside_a_descriptor_or_with_more_than_padding(self):
        name = 'gaps-alone-arm64-o'
        data = self.data[name]
        at = data.index(b'__constg_swiftt\0') + 40
        size = struct.unpack_from('<Q', data, at)[0]
        for change, reason in ((-4, 'overshoot'), (4, None), (8, None)):
            copy = bytearray(data)
            struct.pack_into('<Q', copy, at, size + change)
            with self.subTest(change):
                found = R.read_image(bytes(copy))
                self.assertEqual(self.gap(found), {})
                self.assertEqual(len(self.reasons(found)), 1)
                if reason:
                    self.assertEqual(self.reasons(found), [reason])

    def test_a_reference_into_the_middle_of_a_descriptor_declines(self):
        document = R.read_image(self.data['generics'])
        gap, records = self.gap(document), {e['address']: e for e in document['records']}
        row = next(row for row in document['references'] if int(row['record'], 16) in gap
                   and gap[int(row['record'], 16)]['kind'] == 'mangledName'
                   and records.get(row.get('address'), {}).get('section') == '__TEXT,__constg_swiftt')
        place, target = int(row['record'], 16) + row['offset'], int(row['address'], 16)
        for distance in (0, 2, 4):
            with self.subTest(distance):
                found = self.changed('generics', (place, target + distance - place))
                self.assertEqual('context' in self.reasons(found), distance != 0)
                self.assertEqual(int(row['record'], 16) in self.gap(found), distance == 0)

    def test_a_gap_falls_with_the_gap_that_holds_its_parent(self):
        gap = self.gap(R.read_image(self.data['generics']))
        image, runs, end = R.M.Image(self.data['generics']), [], None
        for address, entry in sorted(gap.items()):
            if entry['kind'] in self.SUFFIXES.values():
                if end is None or address - end > 3:
                    runs.append([])
                runs[-1].append(address)
                end = int(entry['end'], 16)
        self.assertEqual(len(runs), 2)
        parent = next(a for a in runs[0] if gap[a]['kind'] == 'anonymousDescriptor')
        child = runs[1][0]
        moved = (child + 4, parent - child - 4)
        wrong = lambda address: (address, image.u32(address) | 0x100)
        self.assertEqual(self.reasons(self.changed('generics', moved)), [])
        self.assertEqual(self.reasons(self.changed('generics', wrong(parent))), ['flags'])
        self.assertEqual(self.reasons(self.changed('generics', moved, wrong(parent))), ['flags', 'context'])
        self.assertEqual(self.reasons(self.changed('generics', moved, wrong(runs[1][-1]))), ['flags'])

    def test_a_gap_behind_a_record_without_an_end_is_declined(self):
        document = R.read_image(self.data['generics'])
        image, gap = R.M.Image(self.data['generics']), self.gap(document)
        start = min(a for a, e in gap.items() if e['kind'] in self.SUFFIXES.values())
        front = max(int(e['address'], 16) for e in document['records']
                    if e.get('root') != 'gap' and e.get('section') == '__TEXT,__constg_swiftt' and int(e['address'], 16) < start)
        found = self.changed('generics', (front, image.u32(front) | 0x100))
        self.assertIn('boundary', self.reasons(found))
        self.assertNotIn(start, self.gap(found))

    def test_roots_come_first_and_a_wrong_one_declines_the_gaps(self):
        name = 'gaps-arm64-o'
        document = R.read_image(self.data[name])
        gap = self.gap(document)
        address = next(a for a, e in gap.items() if e['kind'] == 'opaqueTypeDescriptor')
        found = R.read_image(self.data[name], [(address, 'opaqueTypeDescriptor')])
        entry = next(e for e in found['records'] if int(e['address'], 16) == address)
        self.assertEqual(entry['root'], 'given')
        self.assertEqual({e['address'] for e in found['records']}, {e['address'] for e in document['records']})
        found = R.read_image(self.data[name], [(address + 4, 'cString')])
        self.assertEqual(set(self.reasons(found)), {'otherRecord'})
        self.assertEqual(self.gap(found), {})

    def test_the_limit_leaves_out_all_gaps_and_refuses_nothing(self):
        for name in ('gaps-arm64-o', 'gaps-alone-arm64-o'):
            data, limit = self.data[name], R.M.ITEM_LIMIT
            reader = R.References(data, read_gaps=False)
            without = reader.document()
            try:
                R.M.ITEM_LIMIT = reader.count
                with self.subTest(name):
                    self.assertEqual(R.read_image(data), without)
                R.M.ITEM_LIMIT = reader.count - 1
                with self.subTest(name), self.assertRaisesRegex(R.Refusal, 'documentLimit'):
                    R.read_image(data)
            finally:
                R.M.ITEM_LIMIT = limit


class CoroutinePointerTests(unittest.TestCase):
    """§2.21, against where the unstripped builds of Coro.swift put the function pointers."""

    def test_a_coroutine_pointer_is_sixteen_bytes_and_an_async_one_eight(self):
        truth = json.loads((FIXTURES / 'swift-references/coro.json').read_text())
        self.assertEqual(len(truth), 8)
        for name, symbols in sorted(truth.items()):
            data = (FIXTURES / f'swift-references/images/{name}.macho').read_bytes()
            at = {int(s['address'], 16): s['symbol'] for s in symbols}
            document = R.read_image(data)
            found = {'coroFunctionPointer': 0, 'asyncFunctionPointer': 0}
            for entry in document['records']:
                if entry['kind'] not in found:
                    continue
                address = int(entry['address'], 16)
                suffix, size = ('Twc', 16) if entry['kind'] == 'coroFunctionPointer' else ('Tu', 8)
                with self.subTest(name, address=entry['address']):
                    self.assertTrue(at[address].endswith(suffix), at[address])
                    self.assertEqual((int(entry['end'], 16) - address, entry['complete']), (size, True), entry)
                    self.assertFalse(any(address < other < address + size for other in at))
                found[entry['kind']] += 1
            with self.subTest(name):
                self.assertGreater(found['coroFunctionPointer'], 0)
                self.assertGreater(found['asyncFunctionPointer'], 0)
                # A root cannot say that one of them is an async function pointer.
                coroutine = next(e['address'] for e in document['records'] if e['kind'] == 'coroFunctionPointer')
                given = R.read_image(data, [(int(coroutine, 16), 'asyncFunctionPointer')])
                self.assertEqual([d['reason'] for d in given['rootsDeclined']], ['duplicateKind'])


class SuperclassChainTests(unittest.TestCase):
    """§2.13: many classes at the head of one chain, and a loop. Each point is one step."""

    def test_each_point_is_walked_once(self):
        # Points 0 to 999 lead into a chain of 1,000 more, which ends at an import; 5000 to 5002 are a loop.
        words = {head: {'address': '0x%x' % 100000} for head in range(0, 16000, 16)}
        words.update({point: {'address': '0x%x' % (point + 16)} for point in range(100000, 116000, 16)})
        words[116000] = {'symbol': 'OBJC_CLASS_$_NSObject'}
        words.update({point: {'address': '0x%x' % (200000 + (point - 199984) % 48)}
                      for point in (200000, 200016, 200032)})
        words[199000] = {'address': '0x%x' % 200016}
        reader = R.References((FIXTURES / 'swift-references/images/relink-near.macho').read_bytes())
        reader.slot = lambda address: words.get(address - 8)
        reader.image.mapped = lambda address, size: True
        before = reader.metadata.worked
        for head in range(0, 16000, 16):
            self.assertTrue(reader.other_image_superclass(head))
        self.assertFalse(reader.other_image_superclass(199000))
        self.assertFalse(reader.other_image_superclass(200000))
        self.assertEqual(reader.metadata.worked - before, 1000 + 1001 + 4)


class SettlingTests(unittest.TestCase):
    """§1: a chain in which each settled clash uncovers the next."""

    def chain(self, length):
        data = (FIXTURES / 'swift-references/images/relink-near.macho').read_bytes()
        names = [int(e['address'], 16) for e in R.read_image(data)['records'] if e['kind'] == 'cString'][:length]
        self.assertEqual(len(names), length)

        class Chain(R.References):
            def roots(self):
                settled = set(self.clashes)  # what the readings before this one found
                for number, address in enumerate(names):
                    if number and names[number - 1] not in settled:
                        break
                    self.reach(address, 'importedName')
                    self.reach(address, 'cString')

        return names, Chain(data)

    def test_eight_readings_are_made_and_no_more(self):
        names, reader = self.chain(7)
        records = {e['address']: e for e in reader.document()['records']}
        for address in names:
            entry = records[R.hexadecimal(address)]
            self.assertEqual((entry['kind'], entry['reasons']), ('cString', ['twoKinds:cString,importedName']))
        with self.assertRaisesRegex(R.Refusal, 'documentLimit'):
            self.chain(8)[1].document()


class ChainThatRaisesTests(unittest.TestCase):
    """§3.2: a chain that cannot be read does not count as followed, however often it is asked."""

    def test_a_chain_in_the_link_data(self):
        data = bytearray((FIXTURES / 'swift-runtime-metadata/images/kinds-onone.macho').read_bytes())
        image = R.M.Image(bytes(data))
        fixups = R.M.Fixups(image)
        names = [segment.name for segment in image.segments]
        linkedit = names.index(b'__LINKEDIT')
        last = max(number for number, at in enumerate(fixups.table) if at)
        command = image.fixup_commands[0][0]
        starts = struct.unpack_from('<I', data, command + 4)[0]
        # The chains of the last segment that has them are said to be those of __LINKEDIT.
        entry = fixups.table[last] - starts
        struct.pack_into('<I', data, command + starts + 4 + 4 * last, 0)
        struct.pack_into('<I', data, command + starts + 4 + 4 * linkedit, entry)
        struct.pack_into('<Q', data, command + fixups.table[last] + 8, image.segments[linkedit].address - image.base)
        fixups = R.M.Fixups(R.M.Image(bytes(data)))
        for _ in range(2):
            self.assertEqual(list(fixups.not_followed()), [image.segments[linkedit].name])
            self.assertNotIn(True, [slot >= image.segments[linkedit].address for slot in fixups.all()])
        document = R.read_image(bytes(data))
        self.assertEqual((document.get('fixups'), document['counts']['complete']), ('notRead', 0))


class CompiledImageTests(unittest.TestCase):
    def test_every_record_of_a_compiled_image_is_complete(self):
        """The other incomplete records are in hand-made images, but for the two tables in each `Client` image of the
        instantiators: their protocol is in another image, so their length is not known (§2.5)."""
        imported = []
        for path in images():
            if not hand_made(path) and path.name != 'old-pointers.macho':
                open_ended = [e for e in read(path)[1]['records'] if not e['complete']]
                if path.parts[-3] == 'swift-static-data-instantiator' and open_ended:
                    imported.append(path.stem)
                    self.assertEqual([(e['kind'], e['reasons']) for e in open_ended],
                                     [('witnessTable', ['noEnd:importedProtocol'])] * 2, path.name)
                    continue
                with self.subTest(path.name):
                    self.assertEqual(open_ended, [])
        self.assertEqual(imported, ['o-arm64e', 'o', 'onone-arm64e', 'onone', 'osize'])


class ChangedCopyTests(unittest.TestCase):
    """§5.4."""

    def setUp(self):
        self.data = (FIXTURES / 'swift-runtime-metadata/images/kinds-o.macho').read_bytes()
        reader = R.References(self.data)
        document = reader.document()
        self.conformances = [int(e['address'], 16) for e in document['records'] if e['kind'] == 'conformanceDescriptor']
        self.image = reader.image

    def changed(self, address, word):
        data = bytearray(self.data)
        struct.pack_into('<I', data, offset_of(self.image, address), word & 0xFFFFFFFF)
        return R.read_image(bytes(data))

    def entry(self, document, address):
        return next(e for e in document['records'] if e['address'] == hex(address))

    def test_an_unknown_flag_takes_the_end_away(self):
        address = self.conformances[0]
        flags = self.image.u32(address + 12)
        entry = self.entry(self.changed(address + 12, flags | 1 << 20), address)
        self.assertEqual((entry['complete'], 'end' in entry), (False, False))
        self.assertIn('noEnd:unrecognizedFlags', entry['reasons'])

    def test_a_count_past_the_image_takes_the_end_away(self):
        address = self.conformances[-1]
        flags = self.image.u32(address + 12)
        data = bytearray(self.data)
        struct.pack_into('<2I', data, offset_of(self.image, address + 12), flags & ~0xFF00FF00 | 0x10000, 0x0FFFFFFF)
        entry = self.entry(R.read_image(bytes(data)), address)
        self.assertEqual((entry['complete'], 'end' in entry), (False, False))
        self.assertIn('noEnd:unmapped', entry['reasons'])

    def test_records_that_share_bytes_are_both_incomplete(self):
        first, second = self.conformances[:2]
        # Announce conditional requirements until the first record reaches the second.
        flags = self.image.u32(first + 12) & ~0xFF00
        document = self.changed(first + 12, flags | ((second - first) // 12 + 1) << 8)
        for address in (first, second):
            entry = self.entry(document, address)
            self.assertFalse(entry['complete'])
            self.assertIn('overlap', entry['reasons'])


if __name__ == '__main__':
    unittest.main()
