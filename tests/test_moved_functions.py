"""A function that only moved is not changed: table and owned-image controls."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from airs.diff import OBSERVATION_RULE, _signature_v1, _signature_v2, compare_reports
from airs.engine import audit_path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'fixtures' / 'moved-functions'
MOVED = tuple('_airs_' + name for name in (
    'dwarf_branch', 'dwarf_call', 'far', 'frame_branch', 'frame_call', 'frameless',
    'refused_branch', 'refused_call', 'refused_page', 'refused_word', 'sink', 'split'))
ADDED = ('_airs_added_between', '_airs_added_dwarf', '_airs_added_frame')
# Their recorded text or encoding holds something the move itself rewrites.
CHANGED_BY_OLD_RULE = tuple('_airs_' + name for name in (
    'dwarf_branch', 'dwarf_call', 'frame_branch', 'refused_branch', 'refused_call', 'refused_page', 'split'))


def by_name(report):
    return {finding['function']['name']: finding for finding in report['findings']}


def labels(comparison):
    return {row['function_name']: row['change'] for row in comparison['changes']}


class ObservationTableTests(unittest.TestCase):
    def test_both_rules_give_the_tabled_answers(self):
        table = json.loads((FIXTURE / 'observation-rule.json').read_text(encoding='utf-8'))
        self.assertEqual(len({case['name'] for case in table['cases']}), len(table['cases']))
        self.assertGreater(len(table['cases']), 140)
        for case in table['cases']:
            before = {**table['base'], **case['before']}
            after = {**table['base'], **case['after']}
            for key, signature in (('equal_v1', _signature_v1), ('equal_v2', _signature_v2)):
                with self.subTest(case=case['name'], answer=key):
                    self.assertIs(signature(before) == signature(after), case[key])
                    self.assertIs(signature(after) == signature(before), case[key])


class MovedFunctionImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = audit_path(FIXTURE / 'before.macho')
        cls.after = audit_path(FIXTURE / 'after.macho')

    def test_every_moved_function_is_unchanged(self):
        comparison = compare_reports(self.before, self.after)
        self.assertFalse(comparison['comparison']['same_image'])
        self.assertEqual(comparison['comparison']['observation_rule'], 'finding-observation-v2')
        self.assertEqual(labels(comparison), {**dict.fromkeys(MOVED, 'unchanged'), **dict.fromkeys(ADDED, 'added')})
        self.assertEqual(comparison['summary'], {
            'matched_count': 12, 'changed_count': 0, 'unchanged_count': 12,
            'added_count': 3, 'removed_count': 0, 'ambiguous_count': 0})

    def test_the_images_move_every_function_and_the_old_rule_reports_it(self):
        before, after = by_name(self.before), by_name(self.after)
        for name in MOVED:
            self.assertNotEqual(before[name]['function']['address'], after[name]['function']['address'], name)
        self.assertEqual(tuple(name for name in MOVED
                               if _signature_v1(before[name]) != _signature_v1(after[name])),
                         CHANGED_BY_OLD_RULE)

    def test_the_findings_carry_each_kind_of_rewritten_text(self):
        before, after = by_name(self.before), by_name(self.after)

        def observed(findings, name, code):
            return [e['observed'] for e in findings[name]['evidence'] if e['code'] == code]

        for findings in (before, after):
            self.assertTrue(observed(findings, '_airs_frame_branch', 'cfg_call_site')[0].startswith('constant 0x'))
            for name, code in (('_airs_refused_branch', 'cfg_edge_not_modeled'),
                               ('_airs_refused_call', 'cfg_call_target_not_modeled')):
                self.assertIn('; preferred VM target 0x', observed(findings, name, code)[0])
            ranges = observed(findings, '_airs_split', 'metadata_range')
            self.assertEqual([text.rsplit(' mode=', 1)[1] for text in ranges], ['frame', 'dwarf'])
            self.assertEqual(findings['_airs_dwarf_call']['mode'], 'dwarf')
        # Displacements and a table offset differ, so both masks are exercised.
        for name, code in (('_airs_refused_branch', 'cfg_edge_not_modeled'),
                           ('_airs_refused_call', 'cfg_call_target_not_modeled')):
            words = [observed(findings, name, code)[0].split(';')[0] for findings in (before, after)]
            self.assertNotEqual(*words)
        pages = [observed(findings, '_airs_refused_page', 'unsupported_instruction')[0] for findings in (before, after)]
        self.assertEqual(pages, ['ARM64 instruction word 0x90000040', 'ARM64 instruction word 0xb0000040'])
        self.assertNotEqual(before['_airs_dwarf_call']['encoding'], after['_airs_dwarf_call']['encoding'])

    def test_real_differences_are_still_changed(self):
        data = bytearray((FIXTURE / 'after.macho').read_bytes())
        findings = by_name(self.after)
        # This dylib's __TEXT starts at address and file offset zero.
        self.assertEqual(self.after['image']['preferred_base'], '0x0')
        self.assertEqual(self.after['image']['slice_offset'], 0)
        # Call one instruction earlier, keeping the same callee.
        nop_at = int(findings['_airs_frame_call']['function']['address'], 16) + 8
        nop, call = struct.unpack_from('<II', data, nop_at)
        self.assertEqual((nop, call & 0xfc000000), (0xd503201f, 0x94000000))
        struct.pack_into('<II', data, nop_at, call + 1, nop)
        # Read another system register in the refused instruction.
        refused = findings['_airs_refused_word']['evidence'][0]
        word_at = int(refused['address'], 16)
        word, = struct.unpack_from('<I', data, word_at)
        struct.pack_into('<I', data, word_at, word ^ 0x20)
        with tempfile.TemporaryDirectory() as directory:
            edited = Path(directory) / 'edited.macho'
            edited.write_bytes(data)
            comparison = compare_reports(self.before, audit_path(edited))
        expected = dict.fromkeys(MOVED, 'unchanged')
        expected.update(dict.fromkeys(('_airs_frame_call', '_airs_refused_word'), 'changed'))
        self.assertEqual(labels(comparison), {**expected, **dict.fromkeys(ADDED, 'added')})


class ObservationRuleContractTests(unittest.TestCase):
    def test_the_schema_admits_only_the_recorded_rule(self):
        schema = json.loads((ROOT / 'schemas' / 'baseline-diff-v1.schema.json').read_text(encoding='utf-8'))
        comparison = schema['properties']['comparison']
        self.assertEqual(comparison['properties']['observation_rule'], {'enum': [OBSERVATION_RULE]})
        self.assertNotIn('observation_rule', comparison['required'])


if __name__ == '__main__':
    unittest.main()
