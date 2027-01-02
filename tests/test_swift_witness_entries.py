"""Protocol witness entries against the owned compiler tables and LLVM parameter roles."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-witness-entries'
IMAGES = FIXTURES.parent / 'swift-slot-calls/images'
SCRIPT = ROOT / 'scripts/swift_witness_entries_reference.py'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


R = module('witness_entries_under_test', SCRIPT)
SOURCES = module('owned_declarations', FIXTURES / 'declarations.py')
CASES = {'drawing-o': (10, 46, 35, 42, 39), 'drawing-arm64e': (10, 46, 35, 42, 39),
         'client-o': (14, 45, 2, 43, 39), 'client-onone': (16, 53, 6, 53, 45)}


def saved(name, folder='expected'):
    return (FIXTURES / folder / (name + '.json')).read_bytes()


class WitnessCompilerTests(unittest.TestCase):
    def test_evidence(self):
        total, named, unspecified = 0, 0, 0
        for name, (groups, entries, bare, complete, incoming) in CASES.items():
            with self.subTest(name=name):
                truth = json.loads(saved(name, 'truth'))
                default = json.loads(saved(name))
                doc = json.loads(saved(name + '-supplied'))
                self.assertEqual(default['counts']['complete'], bare)
                self.assertEqual(doc['counts']['complete'], complete)
                self.assertEqual(doc['counts']['incoming'], incoming)
                self.assertEqual(doc['conformances'], default['conformances'])
                self.assertEqual(len(truth['conformances']), groups)
                self.assertEqual(len(doc['conformances']), groups)
                self.assertEqual(len(doc['entries']), entries)
                self.assertEqual(len(default['entries']), entries)
                by_address = {row['address']: row for row in doc['conformances']}
                by_word = {(row['conformance'], row['witnessWord']): row for row in doc['entries']}
                self.assertEqual(len(by_word), entries)
                for table in truth['conformances']:
                    address = hex(table['conformanceAddress'])
                    record = by_address.pop(address)
                    self.assertEqual(record['type']['name'].split('.')[-1], table['type'].split('<')[0])
                    self.assertEqual(record['protocol']['name'].split('.')[-1], table['protocol'])
                    if table['protocolAddress'] is None:
                        self.assertEqual(record['protocol']['symbol'], table['protocolSymbol'])
                    else:
                        self.assertEqual(record['protocol']['address'], hex(table['protocolAddress']))
                    resilient = table['storage'] == 'resilient'
                    for slot in table['entries']:
                        row = by_word.pop((address, hex(slot['entryAddress'])))
                        self.assertEqual(int(row['from'], 16), slot['entryAddress'] - (4 if resilient else 0))
                        self.assertEqual(row['tableKind'], 'runtimeWitness' if resilient else 'protocolWitness')
                        self.assertEqual(row['table'], address if resilient else hex(table['tableAddress']))
                        if resilient:
                            self.assertEqual(row['declarationSymbol'], slot['requirementSymbol'])
                        else:
                            self.assertEqual(row['declaration'], hex(slot['requirementAddress']))
                        self.assertEqual(row.get('index'), slot['index'])
                        if slot['functionAddress'] is None:
                            self.check_data_or_deleted(row, slot)
                            continue
                        total += 1
                        self.assertEqual(row['function'], hex(slot['functionAddress']))
                        if slot['targetKind'] == 'asyncDescriptor':
                            self.assertEqual(row['asyncRecord'], hex(slot['targetAddress']))
                        else:
                            self.assertNotIn('asyncRecord', row)
                        if slot['index'] is None:
                            self.assertEqual(table['protocol'], 'Error')
                            self.assertEqual(row['reason'], 'requirementKind')
                            self.assertNotIn('incoming', row)
                            continue
                        self.check_function(row, slot)
                        if 'SelfWitnessTable' in slot['llvm']['parameters']:
                            named += 1
                        else:
                            unspecified += 1
                self.assertFalse(by_address)
                self.assertFalse(by_word)
                for first, second in zip(default['entries'], doc['entries']):
                    self.assertEqual(first['witnessWord'], second['witnessWord'])
                    for key in ('function', 'accessor', 'typeName', 'witnessTable', 'declarationSymbol', 'symbol'):
                        self.assertEqual(first.get(key), second.get(key))
                    for key in ('kind', 'index', 'incoming', 'signature'):
                        if key in first:
                            self.assertEqual(first[key], second[key])
                    if first['state'] == 'complete':
                        self.assertEqual(second['state'], 'complete')
        # Eight additional named LLVM pairs belong to Error, which has no owned descriptor.
        self.assertEqual((total, named, unspecified), (170, 145, 17))

    def check_data_or_deleted(self, row, slot):
        self.assertNotIn('function', row)
        self.assertNotIn('incoming', row)
        if slot['targetKind'] == 'deletedMethod':
            self.assertEqual(row['symbol'], slot['targetSymbol'])
            self.assertEqual(row['kind'], 'setter')
            self.assertEqual(row['reason'], 'functionAddress')
            return
        self.assertEqual(row['state'], 'complete')
        self.assertEqual(row['target'], hex(slot['targetAddress']))
        if slot['targetKind'] == 'baseTable':
            self.assertEqual(row['kind'], 'baseProtocol')
            self.assertEqual(row['witnessTable'], row['target'])
        else:
            self.assertEqual(row['typeName'], hex(slot['targetAddress'] - 1))
            self.assertEqual('accessor' in row, slot['role'] == 'associated_conformance')
            self.assertEqual(row['kind'], {'associated_type': 'associatedType',
                                          'associated_conformance': 'associatedConformance'}[slot['role']])

    def check_function(self, row, slot):
        role = slot['requirement'].partition('!')[2]
        kind = {'': 'method', 'allocator': 'init', 'modify': 'modifyCoroutine',
                'getter': 'getter', 'setter': 'setter'}[role]
        self.assertEqual(row['kind'], kind)
        self.assertEqual(row['state'], 'complete')
        self.assertEqual(row['signature']['receiver'], 'metatype' if slot['isTypeMember'] else 'instance')
        self.assertEqual(row['signature']['effects'], {(False, False): 'sync', (True, False): 'async',
                                                      (False, True): 'throws', (True, True): 'asyncThrows'}
                         [slot['isAsync'], slot['isThrowing']])
        args = slot['llvm']['parameters']
        incoming = row['incoming']
        for role, field in [('swiftself', 'self'), ('swifterror', 'error'),
                            ('swiftasync', 'asyncContext'), ('sret', 'indirectResult')]:
            self.assertEqual(incoming.get(field), slot['llvm']['derivedRegisters'].get(role))
        self.assertEqual(incoming['parameters'], [f'x{n}' for n in range(args.count('i64'))])
        ordinary = [x for x in args if x in ('i64', 'ptr', 'Self', 'SelfWitnessTable')]
        self.assertIn(ordinary[-2:], (['Self', 'SelfWitnessTable'], ['ptr', 'ptr']))
        self.assertEqual(ordinary[:-2], ['ptr'] if kind == 'modifyCoroutine' else ['i64'] * args.count('i64'))
        self.assertEqual(incoming.get('coroutineBuffer'), 'x0' if kind == 'modifyCoroutine' else None)
        for key, position, label in [('metadata', -2, 'Self'), ('witnessTable', -1, 'SelfWitnessTable')]:
            self.assertEqual(incoming[key], 'x' + str(len(ordinary) + position))
            if label in args:
                self.assertEqual(incoming[key], slot['llvm']['derivedRegisters'][label])


class WitnessReferenceTests(unittest.TestCase):
    def test_documents(self):
        for name in CASES:
            source = saved(name, 'declarations')
            self.assertEqual(source, R.canonical(SOURCES.declarations(name)))
            data = (IMAGES / (name + '.macho')).read_bytes()
            for suffix, supplied in [('', None), ('-supplied', source)]:
                with self.subTest(name=name + suffix):
                    doc = R.read_witness_entries(data, supplied)
                    self.assertEqual(R.canonical(doc), saved(name + suffix))

    def test_command_lines(self):
        name = 'client-onone'
        proc = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), str(IMAGES / (name + '.macho')),
                               '--declarations', str(FIXTURES / 'declarations' / (name + '.json')),
                               '--arch', 'arm64', '--lines'], capture_output=True, check=True)
        reference = json.loads(saved(name + '-supplied'))
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        expected = []
        for key, kind in [('conformances', 'conformance'), ('entries', 'entry')]:
            expected += [dict(row, row=kind, image=reference['image']['uuid']) for row in reference.pop(key)]
        self.assertEqual(rows, [dict(reference, row='image'), *expected])
        self.assertFalse(proc.stderr)


class WitnessRefusalTests(unittest.TestCase):
    digest = 'e' * 64
    sample = dict(protocol='0x1000', declaration='0x1018', index=0, kind='method',
                  receiver='instance', parameters=['Int'], result='Int', effects='sync')
    owner = {'address': '0x300', 'protocol': {'address': '0x1000', 'name': 'Demo.Shape'}}
    slot = {'tableKind': 'protocolWitness', 'table': '0x400', 'from': '0x408', 'content': 'function',
            'declaration': '0x1018', 'declaring': '0x1000', 'role': 'method', 'index': 0, 'instance': True,
            'function': '0x2000'}

    def data(self, items):
        return R.canonical(dict(kind='airs.swift-witness-declarations', schemaVersion=1,
                                sha256=self.digest, requirements=items))

    def test_bound_canonical_input(self):
        good = self.data([self.sample])
        self.assertEqual(R.declarations(good, self.digest), {('0x1000', '0x1018'): self.sample})
        with self.assertRaisesRegex(R.Refusal, 'declarationImage'):
            R.declarations(good, 'a' * 64)
        bad = [good[:-1], good + b'\n', b'[' * 20000, b' ' * (R.BOUND + 1),
               good.replace(b'"index":0', b'"index":0,"index":0'), good.replace(b'Int', b'\\u0049nt'),
               self.data([self.sample, self.sample]), self.data([self.sample, dict(self.sample, declaration='0x1020')]),
               self.data([self.sample] * 4097), self.data([{}]), self.data([None])]
        for change in [dict(kind='node'), dict(index=True), dict(index=-1), dict(index=65536), dict(effects='other'),
                       dict(kind='associatedType'), dict(declaration='0x01018'), dict(protocol='0xF'),
                       dict(declaration='0x10000000000000000'), dict(protocol='$s4Demo5ShapeMp'),
                       dict(parameters=['Int'] * 7), dict(parameters=[None]), dict(kind=[]),
                       dict(result='Untyped'), dict(function='0x100'), dict(receiver='Self')]:
            bad.append(self.data([dict(self.sample, **change)]))
        for data in bad:
            with self.assertRaisesRegex(R.Refusal, 'invalidDeclarations'):
                R.declarations(data, self.digest)

    def test_one_gap_and_retained_fields(self):
        exports = {'0x1000': '$s4Demo5ShapeMp', '0x1018': '$s4Demo5ShapeP4areaSiyFTq'}
        supplied = R.declarations(self.data([self.sample]), self.digest)
        for fields, names, given, why in [
            ({}, {}, {}, 'declarationMissing'), ({}, exports, supplied, 'declarationMismatch'),
            ({'index': 1}, {}, supplied, 'declarationMismatch'),
            ({'instance': False}, {}, supplied, 'declarationMismatch'),
            ({'asyncRecord': '0x100'}, {}, supplied, 'declarationMismatch'),
            ({'role': 'getter'}, {}, supplied, 'declarationMismatch'),
            ({'reason': 'unrecognizedFlags'}, exports, supplied, 'unrecognizedFlags')]:
            row = R.entry(dict(self.slot, **fields), self.owner, names, given)
            self.assertEqual(row['state'], 'unknown')
            self.assertEqual(row['reason'], why)
            self.assertEqual(row['function'], '0x2000')
            self.assertNotIn('incoming', row)
        row = R.entry(self.slot, self.owner, exports, {})
        self.assertEqual(row['basis'], 'export')
        self.assertEqual(row['incoming']['metadata'], 'x0')
        suffix = '$s4Demo5ShapeP4areaSiyFTq'
        imported = {'address': '0x300', 'protocol': {'symbol': '$s4Demo5ShapeMp'}}
        slot = {'tableKind': 'runtimeWitness', 'table': '0x300', 'from': '0x314', 'content': 'function',
                'function': '0x1800', 'declarationSymbol': suffix, 'reason': 'importedProtocol'}
        partial = R.entry(slot, imported, {}, {})
        self.assertEqual(partial['witnessWord'], '0x318')
        self.assertEqual(partial['reason'], 'requirementIndex')
        self.assertEqual(partial['incoming']['metadata'], 'x0')
        self.assertNotIn('index', partial)
        mismatched = R.entry(dict(slot, asyncRecord='0x228'), imported, {}, {})
        self.assertEqual(mismatched['reason'], 'declarationMismatch')
        self.assertNotIn('incoming', mismatched)

    def test_conflicting_protocol_cannot_be_supplied(self):
        owner = dict(self.owner, protocol={'address': '0x1000', 'name': 'Demo.Other'})
        given = R.declarations(self.data([dict(self.sample, parameters=[])]), self.digest)
        for exports in [{'0x1000': '$s4Demo5ShapeMp', '0x1018': '$s4Demo5ShapeP4areaSiyFTq'},
                        {'0x1000': '$s4Demo5OtherMp', '0x1018': '$s4Demo5ShapeP4areaSiyFTq'},
                        {'0x1000': '$s4Demo5ShapeMp'}]:
            row = R.entry(self.slot, owner, exports, given)
            self.assertEqual(row['reason'], 'declarationMismatch')
            self.assertEqual(row['function'], '0x2000')
            self.assertNotIn('incoming', row)
            self.assertNotIn('signature', row)

    def test_untyped_words_and_ambiguous_tables(self):
        record = dict(self.owner, type={'address': '0x80'})
        word = {'index': 1, 'address': '0x408', 'content': 'local', 'target': '0x1020'}
        table = {'kind': 'protocolWitness', 'conformance': '0x300', 'address': '0x400',
                 'words': [word], 'state': 'unknown', 'reason': 'importedProtocol'}
        metadata = {'conformances': [record, dict(record, address='0xc00', declined=['trailing:extent'])]}
        dispatch = {'model': R.D.MODEL, 'tables': [table], 'slots': []}
        doc = R.inventory(metadata, dispatch, {}, {})
        row, = doc['entries']
        self.assertEqual(row['reason'], 'untypedPattern')
        self.assertEqual(row['wordIndex'], 1)
        self.assertNotIn('index', row)
        self.assertNotIn('function', row)
        self.assertEqual(doc['conformances'][1]['reason'], 'trailing:extent')
        self.assertEqual(doc['counts']['unknown'], {'untypedPattern': 1})
        table.pop('words')
        table.update(state='proven')
        dispatch['tables'].append(dict(table, conformance='0xc00'))
        with self.assertRaisesRegex(R.Refusal, 'ambiguousWitnessTable'):
            R.inventory(metadata, dispatch, {}, {})

    def test_supported_placement_is_narrow(self):
        signature = dict(receiver='instance', parameters=[], result='Void', effects='sync')
        self.assertIsNone(R.placement('readCoroutine', signature))
        self.assertIsNone(R.placement('modifyCoroutine', signature, callee_allocated=True))
        self.assertIsNone(R.placement('setter', signature))
        self.assertIsNone(R.placement('getter', signature))
        self.assertIsNone(R.placement('method', dict(signature, effects='async', result='opaqueSelf')))
        self.assertIsNone(R.placement('init', dict(signature, result='opaqueSelf')))
        wide = R.placement('method', dict(signature, parameters=['Int'] * 6, result='opaqueAssociated',
                                          effects='throws'))
        self.assertEqual((wide['indirectResult'], wide['metadata'], wide['witnessTable'], wide['error']),
                         ('x8', 'x6', 'x7', 'x21'))
        for suffix, effect in [('F', 'sync'), ('KF', 'throws'), ('YaF', 'async'), ('YaKF', 'asyncThrows')]:
            found = R.spelled('$s4Demo5ShapeMp', '$s4Demo5ShapeP3runyS2i' + suffix + 'Tq')
            self.assertEqual(found[1]['effects'], effect)
        for bad in ['$s4Demo5ShapeP4areaSiyFTqX', '$s4Demo5ShapeP4areaxyFTq',
                    '$s4Demo5ShapeP04areaSiyFTq', '$s4Demo5OtherP4areaSiyFTq']:
            self.assertIsNone(R.spelled('$s4Demo5ShapeMp', bad))

    def test_bounded_trie(self):
        edge = b'_$s4Demo5ShapeMp'
        trie = bytes([0, 1]) + edge + bytes([0, len(edge) + 4, 2, 0, 32, 0])
        self.assertEqual(R.trie(trie, 0x1000), {0x1020: '$s4Demo5ShapeMp'})
        with self.assertRaises(ValueError):
            R.trie(trie, (1 << 64) - 1)
        for bad in [trie[:-1], b'\x80' * 11, b'\x00\x01A\x00\x00', b'\x00\x01A\x00\x03\x00\x00',
                    b'\x00\x01\x00\x04\x00\x00', b'\x00\x01A\x00\x08', b'\x00\x01' + b'A' * 1025 + b'\0\0']:
            with self.assertRaises(ValueError):
                R.trie(bad, 0)
        # Two regular exports of the same address.
        alias = b'\0\2_$sA\0\x0e_$sB\0\x12\2\0\x30\0\2\0\x30\0'
        self.assertEqual(R.trie(alias, 0), {})
        self.assertEqual(R.trie(alias.replace(b'$sB', b'$sA').replace(b'\x30', b'\x31', 1), 0), {})


if __name__ == '__main__':
    unittest.main()
