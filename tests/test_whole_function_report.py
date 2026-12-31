"""Reports of the whole-function model: what the audit writes and what the validator refuses."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from airs import ANALYSIS_MODEL_VERSION
from airs.analysis_models import WHOLE_FUNCTION_MODELS
from airs.compact import parse_compact_unwind
from airs.engine import audit_path
from airs.report import dumps, render_html, validate_report
from airs.report_summary import summarize_report
from airs.report_summary_text import render_summary_text
from airs.types import InputError
from airs.unwind_flow import BEHIND, CODE, MARKED, SOMEWHERE
from airs.whole_function import ASSUMPTIONS, REASONS, value_text
from test_unwind_check import DATA, STATED

ROOT = Path(__file__).resolve().parents[1]
# The app's tests read the same file.
CONTROLS = json.loads((ROOT / 'native/Tests/AIRSCoreTests/Fixtures/whole-function-report-controls-v1.json').read_text())


def changed(report, path, value):
    report = deepcopy(report)
    place = report
    for key in path[:-1]:
        place = place[key]
    if value is None:
        del place[path[-1]]
    else:
        place[path[-1]] = value
    return report


class WholeFunctionReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = cls.audit()
        cls.findings = {finding['function']['name']: finding for finding in cls.report['findings']}

    @staticmethod
    def audit(data=DATA):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'cases.dylib'
            path.write_bytes(data)
            return validate_report(audit_path(path))

    def test_values_in_words(self):
        for value in (None, SOMEWHERE, CODE, BEHIND, ('below', 0), ('recalled', -16), ('frame', 8)):
            self.assertEqual(value_text(value), 'unknown', value)
        self.assertEqual([value_text(value) for value in (('entry', 19), ('entry', 72), MARKED)],
                         ['original x19', 'original d8', 'original x29 with bit 60 set'])

    def test_the_audit_reports_every_stated_conclusion(self):
        self.assertEqual(self.report['generator']['analysis_model_version'], ANALYSIS_MODEL_VERSION)
        self.assertEqual(set(self.findings), set(STATED))
        for name, words in STATED.items():
            finding = self.findings[name]
            self.assertEqual(finding['verdict'], words[0], name)
            if words[0] == 'unresolved':
                self.assertEqual((finding['assumptions'], finding['checked_pcs']), ([], []), name)
            else:
                self.assertEqual(finding['assumptions'], [word for word in words[1:] if word in ASSUMPTIONS], name)
                self.assertTrue(finding['checked_pcs'], name)

    def test_the_counts_add_up(self):
        assumed = [words[0] for words in STATED.values() if words[0] != 'unresolved' and ASSUMPTIONS.keys() & set(words)]
        summary = self.report['summary']
        self.assertEqual(summary['assumed_agreement_count'], assumed.count('agreement'))
        self.assertEqual(summary['assumed_inconsistency_count'], assumed.count('inconsistency'))
        self.assertEqual(summary['no_rule_count'], sum(words[1:2] == ['no_rule'] for words in STATED.values()))
        self.assertGreater(min(summary[key] for key in summary if key.startswith(('assumed', 'no_rule'))), 0)

    def test_every_name_is_explained_and_registered(self):
        self.assertEqual(sorted(ASSUMPTIONS), sorted(WHOLE_FUNCTION_MODELS[ANALYSIS_MODEL_VERSION]))
        codes = {code for finding in self.findings.values() if finding['verdict'] == 'unresolved'
                 for code in finding['reason_codes']}
        self.assertLessEqual(codes, REASONS.keys())
        page = render_html(self.report)
        self.assertIn('Agreements that rest on a named assumption', page)
        for name in {name for finding in self.findings.values() for name in finding['assumptions']}:
            self.assertIn(name, page)

    def test_a_report_always_fits_its_size_limit(self):
        whole = len(dumps(self.report))
        with patch('airs.engine.RESERVED_BYTES', 8192):
            for part in (0.95, 0.8):
                maximum = int(whole * part)
                with patch('airs.engine.MAX_REPORT_BYTES', maximum):
                    report = self.audit()
                self.assertLessEqual(len(dumps(report)), maximum)
                self.assertGreater(len(dumps(report)), maximum - 12_000)  # no more is given up than needed
                lost = [f['reason_codes'] == ['report_evidence_budget'] for f in report['findings']]
                self.assertEqual((len(lost), lost[0], lost[-1]), (len(STATED), False, True))
                self.assertEqual(report['issues'][:-1], self.report['issues'])
                self.assertEqual(report['issues'][-1]['code'], 'report_evidence_budget_reached')
                for finding, original, taken in zip(report['findings'], self.report['findings'], lost):
                    self.assertEqual(finding if not taken else finding['verdict'], original if not taken else 'unresolved')

    def test_a_saved_summary_says_what_each_verdict_rests_on(self):
        summary = summarize_report(self.report)
        self.assertEqual([row['assumptions'] for row in summary['findings']],
                         [finding['assumptions'] for finding in self.report['findings']])
        self.assertIn('"assumptions": []', render_summary_text(summary))
        page = render_html(self.report)
        self.assertIn('>Agreement within scope, on a named assumption<', page)
        self.assertIn('>Agreement within scope<', page)
        self.assertNotIn('Unresolved, on', page)

    def test_the_validator_refuses_what_contradicts_the_model(self):
        validate_report(deepcopy(CONTROLS['report']))
        self.assertGreater(len(CONTROLS['refused']), 15)
        for control in CONTROLS['refused']:
            with self.subTest(control['name']), self.assertRaises(InputError):
                validate_report(changed(CONTROLS['report'], control['path'], control['value']))

    def test_counts_that_an_older_model_does_not_have_must_still_be_right(self):
        report = deepcopy(CONTROLS['report'])
        report['generator']['analysis_model_version'] = 'arm64-bounded-extract-class-v51'
        validate_report(report)
        for key in ('assumed_agreement_count', 'assumed_inconsistency_count', 'no_rule_count'):
            validate_report(changed(report, ['summary', key], None))
            with self.subTest(key), self.assertRaises(InputError):
                validate_report(changed(report, ['summary', key], 0))

    def test_a_section_without_bytes_leaves_its_functions_without_a_conclusion(self):
        at = DATA.index(b'__eh_frame'.ljust(16, b'\0') + b'__TEXT')
        data = DATA[:at + 64] + b'\1\0\0\0' + DATA[at + 68:]  # S_ZEROFILL
        findings = {f['function']['name']: f for f in self.audit(data)['findings']}
        self.assertEqual(findings.keys(), self.findings.keys())
        for name, finding in findings.items():
            if finding['mode'] == 'dwarf' and finding['verdict'] != self.findings[name]['verdict']:
                self.assertEqual(finding['reason_codes'], ['no_record'], name)
        self.assertIn('dwarf_evaluated', {f['coverage'] for f in self.findings.values()})
        self.assertNotIn('dwarf_evaluated', {f['coverage'] for f in findings.values()})

    def test_the_rule_that_describes_a_finding_was_read(self):
        original = self.findings['_loop_with_calls']
        start, checked = (int(text, 16) for text in (original['function']['address'], original['checked_pcs'][0]))

        def split(encoding):
            def parse(image, limits):
                table = parse_compact_unwind(image, limits)
                return replace(table, entries=tuple(part for e in table.entries for part in (
                    (replace(e, end=checked, encoding=encoding), replace(e, start=checked)) if e.start == start else (e,))))
            with patch('airs.engine.parse_compact_unwind', parse):
                return next(f for f in self.audit()['findings'] if f['function']['name'] == '_loop_with_calls')
        self.assertEqual(split(int(original['encoding'], 16))['verdict'], original['verdict'])
        for encoding in (0x03000000, 0x04000021):
            finding = split(encoding)
            self.assertEqual((finding['verdict'], finding['checked_pcs']), ('unresolved', []), hex(encoding))


if __name__ == '__main__':
    unittest.main()
