"""Signing order, options and refusal for the staged runtime, without Apple tools."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('sign_runtime_staging', ROOT / 'scripts/sign_runtime_staging.py')
TOOL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TOOL)


class RuntimeStagingSigningTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.framework = Path(temporary.name).resolve() / 'Python.framework'
        version = self.framework / 'Versions/3.15'
        self.helper = version / 'Resources/Python.app'
        self.images = [version / 'Python', version / 'lib/python3.15/lib-dynload/module.so',
                       self.helper / 'Contents/MacOS/Python']
        for path in self.images:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'\xcf\xfa\xed\xfe' + bytes(12))
        (version / 'lib/python3.15/os.py').write_text('pass\n')
        (self.framework / 'Python').symlink_to('Versions/3.15/Python')
        self.alias = version / 'bin/idle3'
        self.alias.parent.mkdir()
        self.alias.symlink_to('idle3.15')

    def run_tool(self, refuse=None):
        calls = []
        def run(command, **kwargs):
            calls.append((command[1:-1], Path(command[-1])))
            failed = refuse is not None and command[1] == '--verify' and Path(command[-1]) == refuse
            return subprocess.CompletedProcess(command, int(failed), '', 'invalid signature' if failed else '')
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(TOOL.subprocess, 'run', side_effect=run), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = TOOL.main(['--framework', str(self.framework)])
        return status, calls, errors.getvalue()

    def test_signs_inside_out_then_verifies_every_item(self):
        status, calls, _ = self.run_tool()
        self.assertEqual(status, 0)
        self.assertFalse(self.alias.is_symlink())
        signed = [path for options, path in calls if options == ['--force', '--sign', '-']]
        verified = [path for options, path in calls if options == ['--verify', '--strict']]
        self.assertEqual(len(calls), len(signed) + len(verified))
        self.assertEqual(verified, signed)
        self.assertEqual(set(signed[:3]), set(self.images))
        self.assertEqual(signed[3:], [self.helper, self.framework])
        depths = [len(path.parts) for path in signed[:3]]
        self.assertEqual(depths, sorted(depths, reverse=True))

    def test_failed_verification_stops_with_the_reason(self):
        status, _, errors = self.run_tool(refuse=self.images[1])
        self.assertEqual(status, 1)
        self.assertIn('module.so', errors)
        self.assertIn('invalid signature', errors)

    def test_packaging_signs_after_sanitizing_and_resolves_links(self):
        source = (ROOT / 'scripts/package-app.sh').read_text()
        order = [source.index(text) for text in (
            'sanitize_runtime_staging.py', 'sign_runtime_staging.py',
            'check-release-content.py" "$STAGED_APP"', '--sign - "$STAGED_APP"')]
        self.assertEqual(order, sorted(order))
        self.assertIn('PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd -P)"', source)
        self.assertIn('OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd -P)"', source)


if __name__ == '__main__':
    unittest.main()
