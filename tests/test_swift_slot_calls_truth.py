"""The committed slot call documents agree with the compiler, and the scorer notices what does not."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('swift_slot_calls_truth', ROOT / 'tests/swift_slot_calls_truth.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


class SlotCallTruthTests(unittest.TestCase):
    def test_no_answer_is_wrong(self):
        for name in T.image_names():
            with self.subTest(image=name):
                result = T.score(T.document_of(name), T.load_truth(name))
                self.assertEqual(result['twice'], [])
                self.assertEqual(result['wrong'], [])
                self.assertEqual(sum(counts['notFound'] for counts in result['counts'].values()), 0)

    def test_kept_tables_against_the_compiler(self):
        """§8.1 `calleeKeepsFrame`, `calleeKeepsSpills`, `storesKeepSpills` and `contextKeepsTables`: the compiler has the
        same table and slot at every row of the images, and under `contextKeepsTables` the same type where it states one."""
        found = {'calleeKeepsFrame': 0, 'calleeKeepsSpills': 0, 'storesKeepSpills': 0, 'contextKeepsTables': 0}
        for name in T.image_names():
            truth = T.load_truth(name)
            records = {record['address']: record for record in truth['records']}
            gaps = {gap['address'] for gap in truth['gaps']}
            for row in T.document_of(name)['calls']:
                likely = row.get('likely', {})
                if likely.get('assumption') in found:
                    # In the beside images the compiler keeps value witnesses itself and calls them as pointers, so
                    # its IR names no table there.
                    if name.startswith('passing-beside-') and (
                            row['address'] in gaps or records[row['address']].get('kind') == 'function'):
                        self.assertEqual(likely['table'], 'valueWitness', (name, row['address']))
                        continue
                    record = records[row['address']]
                    found[likely['assumption']] += 1
                    self.assertEqual((likely['table'], likely['offset']), (record['table'], record['slotOffset']),
                                     (name, row['address']))
                    if likely['assumption'] == 'contextKeepsTables':
                        stated = T.faults({**row, **likely}, record, T.type_names(name))
                        self.assertEqual([kind for kind, _ in stated if kind in ('noSlot', 'table', 'offset', 'base')], [],
                                         (name, row['address'], stated))
        self.assertEqual(found, {'calleeKeepsFrame': 13, 'calleeKeepsSpills': 5, 'storesKeepSpills': 9,
                                 'contextKeepsTables': 123})

    def test_the_readme_states_the_answers(self):
        names, readme = T.image_names(), (T.FIXTURES / 'README.md').read_text()
        results = {name: T.score(T.document_of(name), T.load_truth(name)) for name in names}
        for made in (T.table, T.function_table, T.context_table):
            self.assertIn(made(names, results), readme)

    def test_extension_calls_use_the_conformances_actually_passed(self):
        rows = {row['address']: row for row in T.document_of('client-onone')['calls']}
        records = {r['address']: r for r in T.load_truth('client-onone')['records']}
        for address, types in [('0xef8', ['Chalk', 'Ink']), ('0x1044', ['Down', 'Up'])]:
            record, row = records[address], rows[address]
            self.assertFalse(record['closed'])
            self.assertEqual([item['type'] for item in record['passed']['list']], types)
            self.assertTrue(record['passed']['complete'])
            self.assertEqual((row['basis'], row['closed']), ('passedTable', True))
            self.assertEqual(T.faults(row, record, {}), [])
            self.assertTrue(T.faults(dict(row, targets=row['targets'][:1]), record, {}))
        # Stack conforms to Step too, but no caller passes it to thrice.
        extra = dict(rows['0x1044'], targets=rows['0x1044']['targets'] + ['0x2a3c'])
        self.assertEqual([kind for kind, _ in T.faults(extra, records['0x1044'], {})], ['closed'])

    def test_function_value_alone_does_not_confirm_a_context(self):
        document, truth = T.document_of('client-onone'), T.load_truth('client-onone')
        contexts = {row['address'] for row in document['calls'] if 'contextBy' in row}
        self.assertEqual(contexts, {'0x3d78', '0x6128'})
        for row in truth['records']:
            if row['address'] in contexts:
                self.assertEqual(row['kind'], 'functionValue')
                self.assertNotIn('set', row)
        counts, faults = T.score_contexts(document, truth, {'wrong': [], 'wider': []})
        self.assertEqual((counts, faults), ({'right': 0, 'wider': 0, 'wrong': 0, 'untied': 2}, []))

    def test_a_changed_row_is_wrong(self):
        for name in ('classes-onone', 'classes-arm64e', 'protocols-onone'):
            truth, original = T.load_truth(name), T.document_of(name)
            records = {record['address'] for record in truth['records'] if record.get('throughSlot')}
            seen = set()
            for index, row in enumerate(original['calls']):
                key = row.get('table'), row.get('basis'), row.get('closed')
                if row['state'] != 'proven' or row['address'] not in records or key in seen:
                    continue
                seen.add(key)
                changes = [('offset', row['offset'] + 4096),
                           ('table', 'valueWitness' if row['table'] == 'class' else 'class'),
                           ('targets', row['targets'] + ['0x4']), ('record', 'coroutine')]
                if 'base' in row:
                    changes.append(('base', '0x4'))
                for changed_key, value in changes:
                    changed = copy.deepcopy(original)
                    changed['calls'][index][changed_key] = value
                    self.assertTrue(T.score(changed, truth)['wrong'], (name, row, changed_key))
                changed = copy.deepcopy(original)
                changed['calls'][index] = {'address': row['address'], 'state': 'notSlot'}
                self.assertTrue(T.score(changed, truth)['wrong'], (name, row))
            self.assertTrue(seen, name)

    def test_a_size_that_is_not_there_is_wrong(self):
        truth, original = T.load_truth('origins-o'), T.document_of('origins-o')
        unsized = {record['address'] for record in truth['records'] if record.get('sizedBlock') is False}
        changed = copy.deepcopy(original)
        row = next(row for row in changed['calls'] if row['address'] in unsized and 'convention' in row)
        row['convention']['stackSize'] = True
        self.assertTrue(T.score(changed, truth)['wrong'])

    def test_a_changed_context_row_is_wrong(self):
        truth = T.load_truth('passing-o')
        original = T.R.read_slot_calls((T.FIXTURES / 'images/passing-o.macho').read_bytes())
        result = T.score(original, truth)
        self.assertEqual(result['wrong'], [])
        self.assertEqual(result['contexts'], {'right': 14, 'wider': 0, 'wrong': 0, 'untied': 0})
        index = {row.get('contextFrom'): i for i, row in enumerate(original['calls'])}
        for source, other in (('argument', 'loaded'), ('ownContext', 'argument'), ('loaded', 'new'), ('new', 'loaded')):
            for key, value in (('contextFrom', other), ('context', 'x0'), ('targets', [])):
                changed = copy.deepcopy(original)
                changed['calls'][index[source]][key] = value
                result = T.score(changed, truth)
                self.assertTrue(result['wrong'], (source, key))
                self.assertEqual(result['contexts']['wrong'], 1, (source, key))
        for row in (row for row in copy.deepcopy(original)['calls'] if 'contextFrom' in row):
            del row['contextFrom']  # a row may leave it out
            self.assertEqual(T.score(dict(original, calls=[row]), truth)['wrong'], [])


if __name__ == '__main__':
    unittest.main()
