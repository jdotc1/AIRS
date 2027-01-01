"""The reference reader of the calls through parameters: the hand-made cases, the committed documents, the
accounting and what it has in common with the slot call document.

The hand-made cases and the compiler's truth check the values; no external tools are needed here.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-parameter-calls'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


R = load('swift_parameter_calls_under_test', ROOT / 'scripts/swift_parameter_calls_reference.py')
SCRIPT = load('swift_parameter_calls_expected_under_test', FIXTURES / 'expected.py')
CASES = load('swift_parameter_calls_cases_under_test', FIXTURES / 'cases.py')
TRUTH = load('swift_parameter_calls_truth_under_test', FIXTURES / 'truth.py')
M = SCRIPT.metadata_script()
COMMITTED = json.loads((FIXTURES / 'cases.json').read_text())
DIGESTS = json.loads((FIXTURES / 'digests.json').read_text())
IMAGES = {name: SCRIPT.image(name) for name in SCRIPT.names()}
READ = {}


def read(name):
    if name not in READ:
        READ[name] = R.read_parameter_calls(IMAGES[name])
    return READ[name]


class FixtureTests(unittest.TestCase):
    def test_cases(self):
        """§9.1: each case gives the whole document that was worked out by hand."""
        for case in COMMITTED['cases']:
            with self.subTest(case['name']):
                document = R.read_parameter_calls(M.changed(IMAGES[case['image']], case['edits']))
                self.assertEqual({key: value for key, value in document.items() if key != 'image'}, case['document'])
                self.assertEqual(hashlib.sha256(R.canonical(document)).hexdigest(), DIGESTS['cases'][case['name']])
        self.assertEqual(sorted(DIGESTS['cases']), sorted(case['name'] for case in COMMITTED['cases']))

    def test_cases_are_what_cases_py_writes(self):
        for name, data in CASES.files().items():
            with self.subTest(name):
                self.assertEqual((FIXTURES / name).read_bytes(), data)

    def test_committed_documents(self):
        self.assertEqual(sorted(DIGESTS['images']), sorted(IMAGES))
        for name in IMAGES:
            with self.subTest(name):
                written = R.canonical(read(name))
                self.assertEqual(written, (FIXTURES / 'expected' / (name + '.json')).read_bytes())
                self.assertEqual(hashlib.sha256(written).hexdigest(), DIGESTS['images'][name])

    def test_changed_copies(self):
        for name, offset, edit, result in DIGESTS['changed']:
            with self.subTest(image=name, offset=offset, edit=edit):
                R.read_image = R.read_parameter_calls
                self.assertEqual(M.outcome(R, M.changed(IMAGES[name], [[offset, edit]]))[0], result)

    def test_accounting(self):
        """§9.3, and the counts agree with what is listed."""
        for name in IMAGES:
            with self.subTest(name):
                document = read(name)
                counts, functions = document['counts'], document['functions']
                parameters = [p for f in functions for p in f['parameters']]
                calls = [call for p in parameters for call in p['calls']]
                self.assertEqual(counts['sites'], counts['calls'] + sum(counts['notCovered'].values())
                                 + sum(counts['elsewhere'].values()))
                self.assertEqual(counts['parameters'], sum(counts['state'].values()))
                self.assertEqual(counts['calls'], counts['callsComplete'] + sum(counts['callsOpen'].values()))
                self.assertEqual((counts['functions'], counts['parameters'], counts['calls']),
                                 (len(functions), len(parameters), len(calls)))
                self.assertEqual(counts['internal'], sum(f['internal'] for f in functions))
                self.assertEqual(counts['callers'], sum(len(p['callers']) for p in parameters))
                addresses = [int(f['address'], 16) for f in functions]
                self.assertEqual(addresses, sorted(set(addresses)))
                for function in functions:
                    self.assertEqual(function['internal'], 'condition' not in function)
                    for parameter in function['parameters']:
                        self.assertEqual(parameter['complete'],
                                         parameter['state'] in ('closed', 'closedButForImports'))
                        self.assertEqual(parameter['complete'], 'openReason' not in parameter)
                        if parameter['complete'] and 'pairs' not in parameter \
                                and ('contextRegister' in parameter or 'contextAmbiguous' in parameter):
                            self.assertTrue(parameter.get('pairsOverLimit') or parameter.get('contextAmbiguous'))

    def test_against_slot_calls(self):
        """§9.4, and the sites are those of the slot call document."""
        for name in IMAGES:
            with self.subTest(name):
                document, slots = read(name), R.P.read_slot_calls(IMAGES[name])
                for key in ('sites', 'outsideFunctions'):
                    self.assertEqual(document['counts'][key], slots['counts'][key])
                rows = {row['address']: row for row in slots['calls']}
                for function in document['functions']:
                    for parameter in function['parameters']:
                        mine = parameter['summary']['functions'] + parameter['summary']['symbols']
                        for call in parameter['calls']:
                            row = rows[call['address']]
                            if row.get('closed') is True and call['complete']:
                                self.assertEqual(sorted(mine), sorted(row['targets']), call['address'])

    def test_against_the_compiler(self):
        """§9.5: no complete row lacks a function that the compiler passes, and the comparison is not empty."""
        compared = 0
        for name in TRUTH.IMAGES:
            with self.subTest(name):
                counts, wrong = TRUTH.compare(name)
                self.assertEqual(wrong, [])
                compared += counts['passed']
        self.assertGreater(compared, 200)

    def test_lines_hold_the_document(self):
        for name in SCRIPT.LINES:
            with self.subTest(name):
                output = R.lines(read(name))
                self.assertEqual(output, (FIXTURES / 'lines' / (name + '.jsonl')).read_bytes())
                head, *rows = [json.loads(line) for line in output.splitlines()]
                self.assertEqual(head.pop('row'), 'image')
                for row in rows:
                    self.assertEqual(row.pop('row'), 'function')
                    row.pop('image', None)
                self.assertEqual(dict(head, functions=rows), read(name))

    def test_command_line_and_refusals(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(R.main([str(FIXTURES / 'cases.json')]), 2)
        self.assertTrue(errors.getvalue().strip())


if __name__ == '__main__':
    unittest.main()
