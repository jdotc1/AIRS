"""The reference reader of the function map beyond the committed tables; no external tools.

test_swift_function_map_tables.py checks the values: the compiler's truth, the hand-made cases and the digests.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import random
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-runtime-metadata'
spec = importlib.util.spec_from_file_location('swift_map_reference',
                                              ROOT / 'scripts/swift_function_map_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

# The compiler's images are those with a truth file.
IMAGES = {path.stem: (FIXTURES / 'images' / (path.stem + '.macho')).read_bytes()
          for path in sorted((FIXTURES / 'truth').glob('*.json'))}
# For the robustness tests, also the images made for the function tables themselves.
EVERY_IMAGE = dict(IMAGES, **{'map/' + path.stem: path.read_bytes() for path in
                              sorted((ROOT / 'fixtures/swift-function-map/images').glob('*.macho'))})
DOCUMENTS = {}
TABLES = ('methods', 'overrides', 'defaults', 'witnesses', 'resilientWitnesses')
ASYNC = ('asyncEntries', 'asyncReturns', 'asyncContinuations')


def document(name):
    if name not in DOCUMENTS:
        DOCUMENTS[name] = R.read_image(IMAGES[name])
    return DOCUMENTS[name]


def listed(found):
    """Every object that `entries` counts."""
    for key in ('types', 'protocols', 'conformances'):
        for owner in found[key]:
            yield from (owner[part] for part in ('accessor', 'completion') if part in owner)
            for table in TABLES:
                yield from owner.get(table, ())
    for key in ASYNC:
        yield from found[key]


class FixtureTests(unittest.TestCase):
    def test_every_image_has_one_object_for_each_record_and_counts_that_add_up(self):
        self.assertGreaterEqual(len(IMAGES), 17)
        for name, data in IMAGES.items():
            with self.subTest(name):
                found, metadata = document(name), R.M.read_image(data)
                for key in ('types', 'protocols', 'conformances'):
                    self.assertEqual([o['address'] for o in found[key]],
                                     [o['address'] for o in metadata[key]])
                self.assertEqual(found['image'], metadata['image'])
                counts = dict.fromkeys(('total', 'functions', 'imported', 'empty', 'declined'), 0)
                for entry in listed(found):
                    held = [k for k in ('function', 'symbol', 'declined') if k in entry]
                    self.assertLessEqual(len(held), 1)
                    counts['total'] += 1
                    counts[{'function': 'functions', 'symbol': 'imported', 'declined': 'declined'}
                           [held[0]] if held else 'empty'] += 1
                self.assertEqual(found['entries'], counts)
                for section in found['sections']:
                    self.assertEqual(section['records'],
                                     section['read'] + sum(section.get('declined', {}).values()))
                parts = {}
                for key in ('types', 'protocols', 'conformances'):
                    for owner in found[key]:
                        for part in owner.get('declined', ()):
                            parts[part] = parts.get(part, 0) + 1
                self.assertEqual(found['declinedParts'], parts)

    def test_canonical_form(self):
        found = document('library')
        text = R.canonical(found)
        self.assertTrue(text.startswith(b'{"asyncContinuations":[],"asyncEntries":[],'))
        self.assertTrue(text.endswith(b'}\n'))
        self.assertEqual(text.count(b'\n'), 1)
        self.assertEqual(json.loads(text), found)
        self.assertEqual(found['kind'], 'airs.swift-function-map')
        self.assertEqual(found['model'], 'swift-function-map-v1')
        self.assertEqual(found['metadataModel'], 'swift-runtime-metadata-v1')

class RobustnessTests(unittest.TestCase):
    def ends_properly(self, data):
        try:
            R.canonical(R.read_image(data))
        except R.Refusal:
            pass

    def test_every_image_cut_at_forty_places(self):
        for name, data in EVERY_IMAGE.items():
            with self.subTest(name):
                for step in range(40):
                    self.ends_properly(data[:len(data) * step // 40])

    def test_every_image_with_a_hundred_changed_bytes(self):
        random_source = random.Random(20260)
        for name, data in EVERY_IMAGE.items():
            image = R.M.Image(data)
            # The load commands, the descriptors and lists, and the slots of the tables.
            ranges = [(32, struct.unpack_from('<I', data, 20)[0])]
            ranges += [(segment.offset + address - segment.address, size)
                       for segment in image.segments for section, address, size in segment.sections
                       if size and (section.startswith((b'__swift', b'__constg_swiftt'))
                                    or section == b'__const')]
            with self.subTest(name):
                for _ in range(100):
                    start, size = random_source.choice(ranges)
                    at = start + random_source.randrange(size)
                    copy = bytearray(data)
                    copy[at] ^= random_source.randrange(1, 256)
                    self.ends_properly(bytes(copy))


class CommandLineTests(unittest.TestCase):
    def run_main(self, arguments):
        output, errors = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = R.main(arguments)
        output.flush()
        return code, output.buffer.getvalue(), errors.getvalue()

    def test_a_document(self):
        path = str(FIXTURES / 'images/library.macho')
        self.assertEqual(self.run_main([path]), (0, R.canonical(document('library')), ''))

    def test_a_refusal(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'text'
            path.write_bytes(b'not an image at all, only some text in a file')
            self.assertEqual(self.run_main([str(path)]), (2, b'', 'notMachO64\n'))
        arm64e = str(FIXTURES / 'images/kinds-arm64e.macho')
        self.assertEqual(self.run_main([arm64e, '--arch', 'arm64']), (2, b'', 'architectureNotFound\n'))


if __name__ == '__main__':
    unittest.main()
