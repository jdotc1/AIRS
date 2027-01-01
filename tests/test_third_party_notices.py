"""Every project whose code this repository holds is acknowledged, with its license, here and in the packaged app."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def reused():
    """The folders that hold code of other projects."""
    return sorted(folder for parent in ('third_party', 'native/Vendor')
                  for folder in (ROOT / parent).iterdir() if folder.is_dir())


def in_app(folder):
    """Whether something of it goes into the packaged app. A folder whose files are only test input says
    so in its UPSTREAM.md; every other one is taken to go in."""
    note = folder / 'UPSTREAM.md'
    return not (note.is_file() and '\n- In the packaged app: no.' in note.read_text())


class ThirdPartyNoticesTests(unittest.TestCase):
    def test_each_folder_has_a_license_and_says_where_it_comes_from(self):
        self.assertTrue(reused())
        for folder in reused():
            with self.subTest(folder=folder.name):
                self.assertTrue(any(folder.glob('LICENSE*')))
                self.assertTrue(any((folder / name).is_file() for name in ('UPSTREAM.md', 'PROVENANCE.md', 'README.md')))

    def test_the_notices_name_each_project(self):
        headings = {line[3:].strip().lower() for line in
                    (ROOT / 'THIRD_PARTY_NOTICES.md').read_text().splitlines() if line.startswith('## ')}
        for folder in reused():
            with self.subTest(folder=folder.name):
                self.assertIn(folder.name.lower(), headings)

    def test_the_packaged_app_carries_each_license(self):
        script = (ROOT / 'scripts/package-app.sh').read_text()
        packaged = {name.lower() for name in re.findall(r'^cp .*/ThirdPartyNotices/([A-Za-z0-9_]+)-LICENSE', script, re.M)}
        self.assertIn('/Resources/THIRD_PARTY_NOTICES.md"', script)
        for folder in filter(in_app, reused()):
            with self.subTest(folder=folder.name):
                self.assertIn(folder.name.lower(), packaged)
        # What is said not to go in must not be copied from there.
        for folder in reused():
            if not in_app(folder):
                with self.subTest(folder=folder.name):
                    self.assertNotIn(folder.relative_to(ROOT).as_posix(), script)


if __name__ == '__main__':
    unittest.main()
