import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('lumen_admission', ROOT / 'scripts/lumen_checkout_admission.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class LumenCheckoutAdmissionTests(unittest.TestCase):
    def test_every_place_names_the_same_release(self):
        pin, = [p for p in json.loads((ROOT / 'native/Package.resolved').read_text())['pins'] if p['identity'] == 'lumen']
        self.assertEqual(pin['state'], {'version': module.VERSION, 'revision': module.REVISION})
        for path, text in (('native/Package.swift', f'exact: "{module.VERSION}"'),
                           ('THIRD_PARTY_NOTICES.md', f'Lumen/blob/v{module.VERSION}/LICENSE'),
                           ('README.md', f'Lumen {module.VERSION} release'),
                           ('docs/LUMEN_ADOPTION.md', f'`v{module.VERSION}`, resolved to `{module.REVISION}`')):
            self.assertIn(text, (ROOT / path).read_text(), path)

    def test_ignored_compiler_inputs_are_rejected(self):
        with patch.object(subprocess, 'check_output', side_effect=['a' * 40 + '\n', '', 'Sources/LumenUI/extra.swift\n']):
            with self.assertRaisesRegex(ValueError, 'Ignored Lumen'):
                module.check_checkout('/fixture', 'a' * 40)

    def test_clean_exact_checkout_is_accepted(self):
        with patch.object(subprocess, 'check_output', side_effect=['a' * 40 + '\n', '', '']):
            module.check_checkout('/fixture', 'a' * 40)

    def test_changed_checkout_is_rejected(self):
        with patch.object(subprocess, 'check_output', side_effect=['b' * 40 + '\n']):
            with self.assertRaisesRegex(ValueError, 'differs'):
                module.check_checkout('/fixture', 'a' * 40)
