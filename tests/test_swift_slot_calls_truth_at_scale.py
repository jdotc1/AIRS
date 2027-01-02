"""The at-scale comparison of Swift slot calls, on made-up inputs: tying by call, dispatch and line, the target check
and the verdict table. Nothing is built; the disassembly and the line table of the compiles are stated here."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('swift_slot_calls_truth_at_scale',
                                              ROOT / 'fixtures/swift-slot-calls/truth_at_scale.py')
S = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = S
spec.loader.exec_module(S)

IR = '''define swiftcc void @f(ptr %0) !dbg !1 {
  call swiftcc void %a(ptr swiftself %0), !dbg !2
  call swiftcc void %b(ptr swiftself %0), !dbg !3
}
!1 = distinct !DISubprogram(name: "f")
!2 = !DILocation(line: 7, column: 3, scope: !1)
!3 = !DILocation(line: 9, column: 5, scope: !1)'''

SIL = '''public class Outer {
  public class Base {
  }
  public class Middle : Outer.Base {
  }
  final class Leaf : Outer.Middle {
  }
}
sil_vtable Base {
  #Outer.Base.put: (Outer.Base) -> (Int) -> () : @$sBaseInt // Base.put(_:)
  #Outer.Base.put: (Outer.Base) -> (String) -> () : @$sBaseString // Base.put(_:)
}
sil_vtable Middle {
  #Outer.Base.put: (Outer.Base) -> (Int) -> () : @$sMiddleInt [override]
  #Outer.Base.put: (Outer.Base) -> (String) -> () : @$sBaseString [inherited]
}
sil_vtable Leaf {
  #Outer.Base.put: (Outer.Base) -> (Int) -> () : @$sLeafInt [override]
  #Outer.Base.put: (Outer.Base) -> (String) -> () : @$sBaseString [inherited]
}
sil_witness_table hidden Box: Shown module m {
  method #Shown.show: <Self where Self : Shown> (Self) -> () -> () : @$sBoxShow // witness
}
sil_witness_table Crate: Shown module m {
  method #Shown.show: <Self where Self : Shown> (Self) -> () -> () : @$sCrateShow // witness
}'''


def slot(**more):
    return {'kind': 'slot', 'table': 'class', 'offset': 88, 'async': False,
            'declaration': 'Outer.Base.put', 'base': None, **more}


def class_apply(static='Outer.Base', exact=False, kind='(Outer.Base) -> (Int) -> ()'):
    return {'form': 'class', 'named': 'Outer', 'member': 'Base.put', 'static': static, 'exact': exact,
            'signature': kind}


class TyingTests(unittest.TestCase):
    def test_each_call_gets_its_own_line(self):
        calls = {'f': [{'id': 1, 'text': 1, 'truth': slot()}, {'id': 2, 'text': 2, 'truth': slot(offset=96)}]}
        changed, truths = S.by_call(IR.split('\n'), IR, calls)
        self.assertEqual(sorted(truths), [1, 2])
        self.assertIn('!dbg !4', changed[1])
        self.assertIn('!dbg !5', changed[2])
        self.assertIn(f'!4 = !DILocation(line: {S.T.LABEL + 1}, column: 1, scope: !1)', changed)

    def test_calls_of_one_dispatch_share_a_line(self):
        calls = {'f': [{'text': 1, 'truth': slot(base='A', _sets=[['x']])},
                       {'text': 2, 'truth': slot(base='B', _sets=[['y']])}]}
        changed, truths = S.by_dispatch(IR.split('\n'), calls)
        self.assertEqual(list(truths), [1])
        self.assertIsNone(truths[1]['base'])
        self.assertEqual(truths[1]['_sets'], [['x'], ['y']])
        self.assertIn('!dbg !4', changed[1])
        self.assertIn('!dbg !4', changed[2])

    def test_only_reproduced_code_ties_a_branch(self):
        code = [(0x100, 'ldr', ''), (0x104, 'blr', 'x8')]
        spans = [(0, 4, 'f', 0, 0), (4, 8, 'f', S.T.LABEL + 1, 1)]
        twin = {'_f': code, '_g': [(0x200, 'blr', 'x8')]}
        again = {'_f': [(0, 'ldr', ''), (4, 'blr', 'x8')], '_g': [(8, 'blr', 'x9')]}
        with mock.patch.dict(S.CODE, twin, clear=True), \
                mock.patch.object(S.T, 'line_table', lambda member: spans), \
                mock.patch.object(S.T, 'disassembly', lambda member: again):
            self.assertEqual(S.tied(Path('o'), {1: slot()}), ({0x104: slot()}, ['_f']))

    def test_call_then_dispatch_then_exact_line(self):
        where = ('a.swift', 7, 3)
        by_function = {'f': [[{'where': list(where), 'truth': slot(offset=64)}]]}

        def tie(exact=(), merged=(), at=where, symbols=('f',)):
            return S.tie(list(symbols), list(exact), list(merged), at, by_function, set())

        self.assertEqual(tie([slot(_sets=[['x']])], [slot(offset=1)]), (slot(), 'call', [['x']]))
        self.assertEqual(tie(merged=[slot(offset=72)])[:2], (slot(offset=72), 'dispatch'))
        self.assertEqual(tie()[:2], (slot(offset=64), 'line'))
        self.assertIsNone(tie(at=('a.swift', 7, 0))[0])
        self.assertIsNone(tie(at=('a.swift', 7, 4))[0])
        self.assertEqual(tie([slot(), slot(offset=96)])[1], 'different IR calls or folded functions at one place')
        self.assertEqual(tie([{'gap': 'not explained'}])[:2], (None, 'not explained'))
        self.assertEqual(tie(at=(None, 0, 0), symbols=('g',))[1], 'function has no IR (not Swift of these modules)')

    def test_arm64e_stack_probe(self):
        code = [(0, 'adrp', 'x17, 0x6000 <_a+0x6000>'), (4, 'add', 'x17, x17, #0x10'), (8, 'ldr', 'x16, [x17]'),
                (12, 'blraa', 'x16, x17')]
        self.assertEqual(S.signed_probes(code, {0x6010: '___chkstk_darwin'}), {12})
        self.assertEqual(S.signed_probes(code, {0x6010: '_swift_retain'}), set())


class WitnessOffsetTests(unittest.TestCase):
    @staticmethod
    def call(offset, base=None):
        return {'where': (None, 0, 0), 'truth': {'kind': 'slot', 'table': 'valueWitness',
                'offset': offset, 'async': False, 'declaration': S.T.VALUE_WITNESSES[offset], 'baseSymbol': base}}

    def test_compiler_offsets_disambiguate_two_slots_and_expose_a_wrong_answer(self):
        listing = [(0x1000, 'ldur', 'x8, [x0, #-0x8]'), (0x1004, 'ldr', 'x9, [x8, #0x10]'),
                   (0x1008, 'mov', 'x10, x9'), (0x100c, 'blr', 'x10')]
        offset = S.witness_offsets(listing, {0x1000})[0x100c]
        self.assertEqual(offset, (16, True))
        copies = {'fTm': [[self.call(8), self.call(16, 'A')], [self.call(16, 'B')]]}
        key = S.witness_key(0x1000, ['_fTm'], offset, copies, {0x1000: {'fTm'}}, set(), {})
        result = S.tie(['fTm'], [], [], (None, 0, 0), copies, {'fTm'}, key)
        self.assertEqual(result, (self.call(16)['truth'], 'witness offset', []))
        rows = {0x100c: {'state': 'proven', 'table': 'valueWitness', 'offset': 8}}
        report = S.score(rows, {0x100c: result}, {}, {}, [0x1000], lambda _: (None, 0, 0), {})
        self.assertEqual(report['wrong'][0]['faults'], ['offset 8 not 16'])

    def test_an_unread_definition_blocks_the_symbol(self):
        lines = ['define void @f() {', '  call void %fn()', '  call void @direct()', '}']
        self.assertEqual(S.incomplete_definitions(lines, {'f': [{'text': 1}]}), set())
        self.assertEqual(S.incomplete_definitions(lines, {}), {'f'})
        for other in ('invoke void %fn()', 'callbr void asm "x"', 'call void %missing()'):
            self.assertEqual(S.incomplete_definitions(lines[:-1] + [other, '}'], {'f': [{'text': 1}]}), {'f'})
        self.assertEqual(S.incomplete_definitions(['define void @g() {', 'ret void', '}'], {}), {'g'})

    def test_no_join_clobber_or_stack_reload(self):
        for middle in [('b', '0x108'), ('mov', 'w8, w0'), ('bl', '0x200'), ('mystery', ''),
                       ('ldr', 'x8, [sp, #0x10]'), ('ldp', 'x7, x8, [sp], #0x10'), ('ldr', 'x8, [x29]')]:
            code = [(0x100, 'ldr', 'x8, [x9, #8]'), (0x104, *middle), (0x108, 'blr', 'x8')]
            self.assertEqual(S.witness_offsets(code, set()), {}, middle)
        code = [(0x100, 'ldr', 'x8, [x9, #8]'), (0x104, 'br', 'x8')]
        self.assertEqual(S.witness_offsets(code, {0x104}), {})
        self.assertEqual(S.witness_offsets(code + [(0x108, 'cbnz', 'x0, 0x104 <f+4>')], set()), {})

    def test_local_prefix_is_removed_once(self):
        self.assertEqual(S.bare('___swift_get_extra_inhabitant_index.4'), '__swift_get_extra_inhabitant_index.4')
        self.assertEqual(S.bare('l_$s3Foo'), '$s3Foo')
        code = [(0x100, 'ldr', 'x3, [x8, #0x30]'), (0x104, 'ldp', 'x29, x30, [sp], #0x10'),
                (0x108, 'br', 'x3')]
        offset = S.witness_offsets(code, set())[0x108]
        self.assertEqual(offset, (48, False))
        by_name = {'__f': [[self.call(48)]]}
        single = S.single_locals(code, [0x100], [(0x100, 'l___f'), (0x200, 'l___f')])
        self.assertEqual(single, {0x100: {'l___f'}})
        self.assertFalse(S.single_locals(code + [(0x10c, 'blr', 'x7')], [0x100], [(0x100, 'l___f')]))
        self.assertIsNone(S.witness_key(0x100, ['l___f'], (16, True), by_name, {}, set(), single))
        self.assertIsNone(S.witness_key(0x100, ['l___g'], offset, by_name, {}, set(), single))
        key = S.witness_key(0x100, ['l___f'], None, by_name, {}, set(), single)
        self.assertEqual(S.tie(['__f'], [], [], (None, 0, 0), by_name, set(), key)[:2],
                         (self.call(48)['truth'], 'local name'))
        self.assertIsNone(S.witness_key(0x200, ['l___f'], None, by_name, {}, set(), single))
        by_name['__f'].append([self.call(56)])
        key = S.witness_key(0x100, ['l___f'], None, by_name, {}, set(), single)
        self.assertIsNone(S.tie(['__f'], [], [], (None, 0, 0), by_name, set(), key)[0])

    def test_a_late_name_is_scoped_to_the_object(self):
        at = {0x100: ['_f']}
        pieces = {0x100: [(0x100, 'ret', '')], 0x104: [(0x104, 'br', 'x3')]}
        obj = {'l___fn': [(4, 'br', 'x3')]}
        labels = '0000000000000000 T _f\n0000000000000004 t l___fn'
        recovered = []
        with mock.patch.dict(S.CODE, {}, clear=True), mock.patch.dict(S.PIECES, pieces, clear=True), \
                mock.patch.object(S, 'tool', return_value=labels), mock.patch.object(S.T, 'disassembly', return_value=obj):
            S.name_locals([Path('o')], at, recovered, attach=False)
            self.assertEqual(recovered, [(0x104, 'l___fn')])
            self.assertEqual(at, {0x100: ['_f']})
            self.assertEqual(S.CODE, {})

    def test_reproduction_stays_at_its_address(self):
        by_name = {'f': [[self.call(8)]]}
        for address, unread in [(0x200, set()), (0x100, {'f'})]:
            self.assertIsNone(S.witness_key(0x100, ['_f'], (8, True), by_name, {address: {'f'}}, unread, {}))

    def test_mixed_unknown_conflicting_and_unreproduced_copies_stay_untied(self):
        a, b = self.call(8), self.call(16)
        for copies, load, reproduced in [([[a, b]], (8, False), {'f'}), ([[a], [b]], (8, True), {'f'}),
                                         ([[a, {'truth': slot()}]], (8, True), {'f'}),
                                         ([[a, {'truth': {'gap': 'unknown'}}]], (8, True), {'f'}),
                                         ([[a]], (8, True), set()), ([[a]], (16, True), {'f'})]:
            self.assertIsNone(S.witness_key(0x100, ['_f'], load, {'f': copies}, {0x100: reproduced}, set(), {}))
        self.assertIsNone(S.witness_key(0x100, ['_f', '_g'], (8, True), {'f': [[a]]},
                                        {0x100: {'f', 'g'}}, set(), {}))
        # A conflict or an explicit gap from the primary keys cannot be replaced.
        for exact in [[a['truth'], b['truth']], [{'gap': 'unknown'}]]:
            key = ('witness offset', [a['truth']])
            self.assertIsNone(S.tie(['f'], exact, [], (None, 0, 0), {'f': [[a]]}, {'f'}, key)[0])


class TargetTests(unittest.TestCase):
    def test_overloads_and_nested_classes(self):
        tables = S.Tables(SIL)
        self.assertEqual(tables.targets(class_apply()),
                         {'Base': '$sBaseInt', 'Middle': '$sMiddleInt', 'Leaf': '$sLeafInt'})
        self.assertEqual(set(tables.targets(class_apply(kind='(Outer.Base) -> (String) -> ()')).values()),
                         {'$sBaseString'})
        self.assertEqual(set(tables.targets(class_apply('Outer.Middle'))), {'Middle', 'Leaf'})
        self.assertEqual(tables.targets(class_apply('Outer.Leaf', exact=True)), {'Leaf': '$sLeafInt'})
        witness = {'form': 'witness', 'named': 'Shown', 'member': 'show', 'static': None, 'exact': False,
                   'signature': '<Self where Self : Shown> (Self) -> () -> ()'}
        self.assertEqual(tables.targets(witness), {'Box': '$sBoxShow', 'Crate': '$sCrateShow'})

    def test_each_apply_gets_its_type(self):
        body = ['  %2 = class_method %0, #Outer.Base.put : (Outer.Base) -> (Int) -> (), $@convention(method) () -> ()',
                '  %3 = apply %2(%1, %0) : $@convention(method) () -> ()']
        applies = [{'form': 'class'}]
        S.signatures(body, applies)
        self.assertEqual(applies[0]['signature'], '(Outer.Base) -> (Int) -> ()')


class VerdictTests(unittest.TestCase):
    AT = {0x1000: ['_$sCaller'], 0x2000: ['_$sBaseInt'], 0x3000: ['_$sMiddleInt'], 0x4000: ['_$sMiddleMn'],
          0x5000: ['_$sBaseMn']}
    PARENTS = {'Middle': 'Base', 'Leaf': 'Middle'}
    NAMES = {'$sBaseInt': 'm.Outer.Base.put(Swift.Int) -> ()', '$sMiddleInt': 'm.Outer.Middle.put(Swift.Int) -> ()',
             '$sCaller': 'm.caller() -> ()', '$sMiddleMn': 'nominal type descriptor for m.Outer.Middle',
             '$sBaseMn': 'nominal type descriptor for m.Outer.Base'}

    def score(self, rows, truths):
        return S.score(rows, truths, self.AT, self.NAMES, [0x1000, 0x2000, 0x3000], lambda address: (None, 0, 0),
                       self.PARENTS)

    def proven(self, **more):
        return {'state': 'proven', 'table': 'class', 'offset': 88, **more}

    def test_verdicts_by_state(self):
        function = {'kind': 'function', 'call': 'swift'}
        rows = {0x1004: self.proven(), 0x1008: self.proven(offset=96), 0x100c: self.proven(),
                0x1010: {'state': 'function', 'pair': 'loaded', 'call': 'swift'},
                0x1014: {'state': 'notSlot', 'reason': 'importPointer'},
                0x1018: {'state': 'unknown', 'reason': 'untracked',
                         'likely': {'assumption': 'calleeKeepsFrame', **self.proven()}},
                0x101c: {'state': 'unknown', 'reason': 'untracked',
                         'likely': {'assumption': 'calleeKeepsFrame', **self.proven(table='valueWitness')}},
                0x1020: {'state': 'jumpTable'}, 0x1024: {'state': 'function', 'pair': 'arguments'}}
        truths = {address: (slot(), 'call', []) for address in (0x1004, 0x1008, 0x1010, 0x1018, 0x101c)}
        truths.update({0x100c: (None, 'no source line', []), 0x1014: ({'kind': 'stackProbe'}, 'code', []),
                       0x1024: (function, 'line', [])})
        report = self.score(rows, truths)
        self.assertEqual(report['rows'], {
            'proven class': {'agree': 1, 'wrong': 1, 'noTruth': 1}, 'function loaded': {'wrong': 1},
            'function arguments': {'agree': 1}, 'notSlot importPointer': {'agree': 1},
            'jumpTable': {'not compared': 1}})
        self.assertEqual(report['likely'], {'calleeKeepsFrame proven class': {'agree': 1},
                                            'calleeKeepsFrame proven valueWitness': {'wrong': 1}})
        self.assertEqual([row['address'] for row in report['wrong']], ['0x1008', '0x1010', '0x101c'])
        self.assertEqual(report['noTruthReasons'], {'proven class': {'no source line': 1}})

    def test_a_nested_type_names_its_member(self):
        report = self.score({0x1004: self.proven(targets=['0x2000'])}, {0x1004: (slot(), 'call', [])})
        self.assertEqual(report['rows'], {'proven class': {'agree': 1}})

    def test_target_sets(self):
        both = ['$sBaseInt', '$sMiddleInt']

        def one(targets, closed, sets, how='call'):
            row = self.proven(targets=targets, closed=closed)
            sets = [{str(number): symbol for number, symbol in enumerate(found)} for found in sets]
            report = self.score({0x1004: row}, {0x1004: (slot(), how, sets)})
            self.assertEqual(report['rows'], {'proven class': {'agree': 1}})
            return report['targetSets'], [entry['missing'] for entry in report['closedLacking']]

        self.assertEqual(one(['0x2000', '0x3000'], True, [both]), ({'row closed: holds the set': 1}, []))
        self.assertEqual(one(['0x2000'], True, [both]), ({'row closed: lacks one': 1}, [['$sMiddleInt']]))
        self.assertEqual(one(['0x2000'], False, [both]), ({'row open: lacks one': 1}, []))
        self.assertEqual(one(['0x2000'], True, []), ({'row closed: the tables state no set': 1}, []))
        # Merged calls can all be at the branch; at a line only one of them is.
        apart = [['$sBaseInt'], both]
        self.assertEqual(one(['0x2000'], True, apart, 'line')[0], {'row closed: holds the set': 1})
        self.assertEqual(one(['0x2000'], True, apart, 'dispatch')[0], {'row closed: lacks one': 1})

    def test_an_exact_subclass_agrees(self):
        tables = {'Base': '$sBaseInt', 'Middle': '$sMiddleInt'}

        def one(base, exact, static):
            row = self.proven(base=base, exact=exact, closed=True, targets=['0x3000'])
            return self.score({0x1004: row}, {0x1004: (slot(base=static), 'call', [tables])})

        report = one('0x4000', True, 'Base')  # a fresh Middle where the compiler has a Base
        self.assertEqual(report['rows'], {'proven class': {'agree': 1}})
        self.assertEqual(report['narrowerExact'], [{'address': '0x1004', 'exact': 'Middle', 'compiler': 'Base'}])
        self.assertEqual((report['targetSets'], report['closedLacking']), ({'row closed: holds the set': 1}, []))
        # Without `exact` the narrower class is not explained, and a wider one never is.
        self.assertEqual(one('0x4000', False, 'Base')['rows'], {'proven class': {'wrong': 1}})
        self.assertEqual(one('0x5000', True, 'Middle')['rows'], {'proven class': {'wrong': 1}})

    def test_reports_add_up(self):
        report = self.score({0x1004: self.proven()}, {0x1004: (slot(), 'call', [])})
        added = S.total([report, report])
        self.assertEqual((added['images'], added['rows']['proven class'], added['wrong']), (2, {'agree': 2}, 0))


if __name__ == '__main__':
    unittest.main()
