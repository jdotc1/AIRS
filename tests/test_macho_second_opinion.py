"""Our Mach-O and fixup reading against the recorded answers of a second implementation.

tests/fixtures/macho-second-opinion/lief.json holds the answers of LIEF (https://github.com/lief-project/LIEF,
Apache-2.0), written by scripts/macho_second_opinion.py, which also prints the full difference (--diff). This test
needs no LIEF. Where the two differ, the file states both values, and our reader must still give its one.

An image without a record, or whose bytes have changed since its record, is named and is no failure; the test
fails when a record contradicts our reader, belongs to no image, or the file holds fewer records than the number
it states.
"""

import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('macho_second_opinion', ROOT / 'scripts' / 'macho_second_opinion.py')
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)
FILE = json.loads(S.RECORDED.read_text())
RECORDED = FILE['images']


class MachOSecondOpinionTest(unittest.TestCase):
    def test_recorded_images(self):
        self.assertGreaterEqual(len(RECORDED), FILE['count'], 'records have been removed')
        images = S.images()
        self.assertEqual(sorted(set(RECORDED) - set(images)), [], 'records of no image')
        outdated, compared = [], 0
        for name, entry in RECORDED.items():
            data = (ROOT / name).read_bytes()
            if hashlib.sha256(data).hexdigest()[:32] != entry['sha256']:
                outdated.append(name)
                continue
            compared += 1
            with self.subTest(image=name):
                mine = S.ours(data)
                if 'refused' in entry:
                    self.assertEqual(mine, entry['refused'])
                    continue
                self.assertNotIsInstance(mine, str, 'our reader now refuses the image')
                for kind, answers in mine.items():
                    if kind in entry:
                        self.check(kind, answers, entry[kind])
        new = sorted(set(images) - set(RECORDED))
        print('\n%d images, %d recorded, %d without a record' % (len(images), compared, len(new) + len(outdated)))
        for title, names in (('no record', new), ('record of other bytes', outdated)):
            for name in names:
                print('  %s: %s' % (title, name))
        self.assertGreater(compared, 0)

    def check(self, kind, answers, recorded):
        answers = dict(answers)
        for key, (expected, other) in recorded.get('differs', {}).items():
            self.assertEqual(answers.get(key), expected, '%s %s' % (kind, key))
            if other is None:
                answers.pop(key, None)
            else:
                answers[key] = other
        self.assertEqual(S.digest(answers), recorded['digest'],
                         '%s: run scripts/macho_second_opinion.py --diff' % kind)


if __name__ == '__main__':
    unittest.main()
