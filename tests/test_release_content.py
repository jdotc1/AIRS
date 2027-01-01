"""Release checks must reject private content without exposing matched bytes."""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'release_content', Path(__file__).resolve().parents[1] / 'scripts/check-release-content.py')
release_content = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_content)


class ReleaseContentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name) / 'AIRS.app'
        self.contents = self.app / 'Contents'
        (self.contents / 'MacOS').mkdir(parents=True)
        (self.contents / 'Info.plist').write_text('fixture')
        self.executable = self.contents / 'MacOS/AIRSApp'

    def test_stable_source_path_is_allowed(self):
        self.executable.write_bytes(b'/AIRS/native/Sources/AIRSApp/main.swift')
        with contextlib.redirect_stdout(io.StringIO()):
            release_content.check(self.app)

    def test_private_path_and_credential_rejected_without_echo(self):
        for payload in (b'/Users/' b'person/Developer/private', b'ghp_' + b'x' * 36,
                        b'-----BEGIN ' b'PRIVATE KEY-----'):
            with self.subTest(payload_type=payload[:4]):
                self.executable.write_bytes(payload)
                with self.assertRaises(ValueError) as caught:
                    release_content.check(self.app)
                self.assertNotIn(payload.decode(), str(caught.exception))

    def test_project_credential_in_owned_code_is_rejected(self):
        self.executable.write_bytes(b'sk-proj-' + b'x' * 30)
        with self.assertRaisesRegex(ValueError, 'credential marker'):
            release_content.check(self.app)

    def test_local_verification_receipt_rejected_in_bundle(self):
        self.executable.write_bytes(b'owned code')
        notice = self.contents / 'Resources/RuntimeNotices'
        notice.mkdir(parents=True)
        (notice / 'runtime-receipt.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Unshippable development file'):
            release_content.check(self.app)


class AppCoverageTests(unittest.TestCase):
    setUp = ReleaseContentTests.setUp

    def run_check(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            release_content.check(self.app)
        return output.getvalue()

    def refused(self, path, payload, message):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        with self.assertRaisesRegex(ValueError, message):
            self.run_check()
        path.unlink()

    def test_all_of_contents_but_frameworks_is_read(self):
        path = '/' + 'Users/' + 'person'
        for name in ('Resources/note.txt', 'Resources/ThirdPartyNotices/x.txt', 'Helpers/tool'):
            with self.subTest(name=name):
                self.refused(self.contents / name, path.encode(), 'Private path')
        self.refused(self.executable, path.encode('utf-16-le'), 'Private path')
        framework = self.contents / 'Frameworks/Python.framework/lib.py'
        framework.parent.mkdir(parents=True)
        framework.write_text(path)
        self.run_check()

    def test_debug_only_switches_refuse(self):
        for name in release_content.DEBUG_ONLY_SWITCHES:
            with self.subTest(name=name):
                self.refused(self.executable, name, 'Debug-only switch')

    def test_embedded_signature_is_not_read(self):
        secret = ('/' + 'Users/' + 'person').encode()
        header = b'\xcf\xfa\xed\xfe' + bytes(12) + (1).to_bytes(4, 'little') + bytes(12)
        command = b''.join(value.to_bytes(4, 'little') for value in (0x1d, 16, 48, len(secret)))
        self.executable.write_bytes(header + command + secret)
        self.run_check()
        self.executable.write_bytes(header + command + secret + b' ' + secret)
        with self.assertRaisesRegex(ValueError, 'Private path'):
            self.run_check()

    def test_private_list_covers_content_and_names(self):
        listing = Path(self.temp.name) / 'names.txt'
        listing.write_text('zebraworks\n')
        with patch.dict('os.environ', {'AIRS_PRIVATE_PATTERNS': str(listing)}):
            self.refused(self.contents / 'Resources/a.txt', b'ZebraWorks', 'Private name')
            self.refused(self.contents / 'Resources/zebraworks.txt', b'ok', 'in a file name')
            self.assertIn('checked against 1', self.run_check())

    def test_absent_list_is_reported(self):
        missing = release_content.gate
        with patch.object(missing, 'use_private_list', return_value=0):
            self.executable.write_bytes(b'owned')
            self.assertIn('NOT checked', self.run_check())


class LumenSourceTests(unittest.TestCase):
    def test_public_package_gate_checks_only_compiled_lumen_products(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'Package.swift').write_text('package')
            (root / 'LICENSE').write_text('MIT')
            for name in ('LumenTokens', 'LumenUI'):
                (root / 'Sources' / name).mkdir(parents=True)
                (root / 'Sources' / name / 'Owned.swift').write_text('safe')
            (root / '.git').mkdir()
            (root / 'Docs').mkdir(); (root / 'Docs' / 'note').write_text('/Users/' 'private')
            release_content.check_public_lumen_source(root)
            (root / 'Sources/LumenUI/Owned.swift').write_text('/Users/' 'private/project')
            with self.assertRaisesRegex(ValueError, 'Publication marker'):
                release_content.check_public_lumen_source(root)

    def package(self, directory):
        root = Path(directory)
        (root / 'Package.swift').write_text('package')
        (root / 'LICENSE').write_text('MIT')
        for name in ('LumenTokens', 'LumenUI'):
            (root / 'Sources' / name).mkdir(parents=True)
            (root / 'Sources' / name / 'Owned.swift').write_text('owned code')
        return root

    def test_private_and_authorship_markers_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.package(directory)
            source = root / 'Sources/LumenUI/Two.swift'
            for marker in ('/Users/' 'person/project', 'Generated with ' + 'Codex',
                           'sk-proj-' + 'x' * 30):
                source.write_text(marker)
                with self.assertRaisesRegex(ValueError, 'Publication marker'):
                    release_content.check_public_lumen_source(root)

    def test_hidden_development_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.package(directory)
            (root / 'Sources/LumenUI/.env').write_text('fixture')
            with self.assertRaisesRegex(ValueError, 'Unexpected hidden'):
                release_content.check_public_lumen_source(root)

    def test_missing_package_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.package(directory)
            (root / 'LICENSE').unlink()
            with self.assertRaisesRegex(ValueError, 'Missing or linked'):
                release_content.check_public_lumen_source(root)
