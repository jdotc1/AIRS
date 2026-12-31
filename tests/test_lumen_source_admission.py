import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('lumen_admission', ROOT / 'scripts/lumen_source_admission.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class LumenSourceAdmissionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / 'Lumen'
        (self.root / 'Sources').mkdir(parents=True)
        (self.root / 'Sources/a.swift').write_text('let a = 1\n')
        self.expected = module.digest(self.root)

    def test_the_vendored_copy_is_the_admitted_one(self):
        module.main(ROOT / 'native/Vendor/Lumen-1.3.0')

    def test_an_unchanged_directory_is_accepted(self):
        module.main(self.root, self.expected)

    def test_a_changed_an_added_and_a_renamed_file_are_rejected(self):
        source = self.root / 'Sources/a.swift'
        source.write_text('let a = 2\n')
        with self.assertRaisesRegex(ValueError, 'differ'):
            module.main(self.root, self.expected)
        source.write_text('let a = 1\n')
        (self.root / 'Sources/b.swift').write_text('')
        with self.assertRaisesRegex(ValueError, 'differ'):
            module.main(self.root, self.expected)
        (self.root / 'Sources/b.swift').unlink()
        source.rename(self.root / 'Sources/c.swift')
        with self.assertRaisesRegex(ValueError, 'differ'):
            module.main(self.root, self.expected)

    def test_a_link_is_rejected(self):
        (self.root / 'Sources/link.swift').symlink_to(self.root / 'Sources/a.swift')
        with self.assertRaisesRegex(ValueError, 'ordinary'):
            module.main(self.root, self.expected)
