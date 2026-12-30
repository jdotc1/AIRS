"""The reference reader of Swift runtime metadata over the committed images; no external tools."""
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
spec = importlib.util.spec_from_file_location('swift_reference', ROOT / 'scripts/swift_metadata_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

# The compiler's images are those with a truth file.
IMAGES = {path.stem: (FIXTURES / 'images' / (path.stem + '.macho')).read_bytes()
          for path in sorted((FIXTURES / 'truth').glob('*.json'))}
DOCUMENTS = {}


def document(name):
    if name not in DOCUMENTS:
        DOCUMENTS[name] = R.read_image(IMAGES[name])
    return DOCUMENTS[name]


def truth(name):
    return json.loads((FIXTURES / 'truth' / (name + '.json')).read_text(encoding='utf-8'))


def symbols(name, prefix):
    """Address and subject of the truth symbols whose demangled text starts with prefix."""
    return {int(s['address'], 16): s['text'][len(prefix):]
            for s in truth(name)['symbols'] if s.get('text', '').startswith(prefix)}


def by_address(entries):
    return {int(entry['address'], 16): entry for entry in entries}


def swift_ranges(data):
    """File ranges of the sections that hold Swift records and strings."""
    image = R.Image(data)
    return [(segment.offset + address - segment.address, size)
            for segment in image.segments for name, address, size in segment.sections
            if size and name.startswith((b'__swift', b'__constg_swiftt'))]


class FixtureTests(unittest.TestCase):
    def test_every_image_reads_and_lists_each_descriptor(self):
        self.assertGreaterEqual(len(IMAGES), 17)
        for name in IMAGES:
            with self.subTest(name):
                found = document(name)
                for key, prefix in (('types', 'nominal type descriptor for '),
                                    ('protocols', 'protocol descriptor for '),
                                    ('conformances', 'protocol conformance descriptor for ')):
                    self.assertEqual(sorted(by_address(found[key])), sorted(symbols(name, prefix)))
                self.assertEqual(found['image']['uuid'], truth(name)['image']['uuid'])
                for section in found['sections']:
                    self.assertEqual(section['records'],
                                     section['read'] + sum(section.get('declined', {}).values()))
                self.assertEqual(json.loads(R.canonical(found)), found)

    def test_types_and_fields(self):
        found = document('corners')
        names = symbols('corners', 'nominal type descriptor for ')
        types = by_address(found['types'])
        for address, entry in types.items():
            if ' where ' not in names[address]:
                self.assertEqual(entry['name'], names[address])
        owners = {s['name']: int(s['address'], 16) for s in truth('corners')['symbols']}
        checked = 0
        for row in truth('corners')['fields']:
            entry = types.get(owners[row['owner']])
            if entry is None or entry['fieldMetadata'] != 'read':
                continue
            field = entry['fields'][row['index']]
            self.assertEqual(field.get('name'), row.get('name'))
            expected = row.get('text', row.get('payload'))
            if expected is not None and 'opaque' not in expected:
                self.assertEqual(field['type']['text'], expected)
                checked += 1
        self.assertGreater(checked, 20)

    def test_protocols_conformances_and_associated_types(self):
        found = document('defaults')
        protocols = {p['name']: p for p in found['protocols']}
        producer = protocols['Defaults.Producer']
        self.assertIn('Item', producer['associatedTypes'])
        self.assertEqual([r['associatedType'] for r in producer['requirements']
                          if r['kind'] == 'associatedType'], producer['associatedTypes'])
        self.assertTrue(any('defaultType' in r for r in producer['requirements']))
        self.assertEqual(sorted(by_address(found['associatedTypes'])),
                         sorted(int(s['address'], 16) for s in truth('defaults')['symbols']
                                if s['name'].endswith('MA')))
        minimal = next(a for a in found['associatedTypes'] if a['conforming']['text'] == 'Defaults.Minimal')
        self.assertIn(('Item', 'Swift.Int'), [(t['name'], t['type']['text']) for t in minimal['types']])
        for entry in found['conformances']:
            self.assertEqual(entry['protocol']['kind'], 'protocol')

    def test_generics_layouts_and_imports(self):
        generics = document('generics')
        last = next(t for t in generics['types'] if t['name'] == 'Generics.Level.Next.Last')
        self.assertEqual([p['name'] for p in last['generic']['parameters']], ['A', 'A1', 'A2'])
        unique = next(t for t in generics['types'] if t['name'] == 'Generics.Unique')
        self.assertEqual(unique['generic']['conditionalProtocols'], ['Copyable'])
        self.assertIn('noncopyable', unique['traits'])
        imports = document('imports')
        self.assertEqual(sorted(by_address(imports['builtinLayouts'])),
                         sorted(int(s['address'], 16) for s in truth('imports')['symbols']
                                if s['name'].endswith('MB')))
        self.assertTrue(document('functions')['unattachedFields'])
        corners = [r.get('text') for t in document('corners')['types']
                   for r in t.get('generic', {}).get('requirements', ())]
        self.assertIn('A: ~Swift.Copyable, A: ~Swift.Escapable', corners)

    def test_what_the_image_leaves_out(self):
        self.assertEqual({t['fieldMetadata'] for t in document('reflection-off')['types']}, {'absent'})
        self.assertFalse(any('name' in f for t in document('names-off')['types'] for f in t.get('fields', ())))
        plain = document('plain-c')
        self.assertEqual((plain['sections'], plain['types']), ([], []))
        older = document('older')['typeReferences']
        self.assertEqual(older['declined'], {'accessorReference': 2})
        unchained = document('kinds-no-chained')
        self.assertEqual(unchained['image']['pointers'], {'encoding': 'none'})
        self.assertIn('reference:noChainedFixups', unchained['typeReferences']['declined'])
        self.assertEqual(document('kinds-arm64e')['image']['pointers']['formats'], [12])


class FormTests(unittest.TestCase):
    def test_canonical_form(self):
        self.assertEqual(R.canonical({'b': 0, 'a': '"\\\n\x1b\x7f\u00e9\U0001f600', 'A': []}),
                         b'{"A":[],"a":"\\"\\\\\\n\\u001b\\u007f\\u00e9\\ud83d\\ude00","b":0}\n')
        self.assertEqual(R.compact({'z': 0, 'f': False, 'n': None, 'e': [], 's': '', 'o': {}, 'k': []}, ('k',)),
                         {'z': 0, 'k': []})

    def test_program_texts_and_refusals(self):
        for code, text in (('SiSg', 'Swift.Int?'), ('SDySSSaySiGG', '[Swift.String : [Swift.Int]]'),
                           ('Si1a_SSdtSg', '(a: Swift.Int, Swift.String...)?'),
                           ('yycSg', '(() -> ())?'), ('SH_SQpXp', 'Swift.Hashable & Swift.Equatable.Type'),
                           ('4Main5OuterV5InnerVy_SiG', 'Main.Outer.Inner<Swift.Int>'),
                           ('4Main9SomeThingV0bC0V', 'Main.SomeThing.SomeThing')):
            with self.subTest(code):
                self.assertEqual(R.Machine(code).run().text(), text)
        for code, reason in (('Si_SS', 'malformedMangling'), ('SiXz', 'unsupportedOperator:Xz'),
                             ('Si' + 'Sg' * 600, 'depthLimit'), ('4Main1SVySi_SiG', 'genericArguments'),
                             ('Si' + '_SitSg' * 2 + 'A2048a', 'malformedMangling')):
            with self.subTest(code[:20]):
                with self.assertRaises(R.Declined) as raised:
                    R.Machine(code).run()
                self.assertEqual(raised.exception.reason, reason)
        # Twenty doublings of a shared pair are known to be too long without being built.
        code = 'Si_Sit' + ''.join('A%s_A%st' % (c, c) for c in 'abcdefghijklmnopqrst')
        try:
            node = R.Machine(code).run()
        except R.Declined:
            return
        with self.assertRaises(R.Declined):
            node.text()

    def test_image_refusals(self):
        image = IMAGES['plain-c']
        for code, data in (('imageTooLarge', bytes(536_870_913)), ('notMachO64', bytes(536_870_912)),
                           ('notMachO64', image[:31]), ('notMachO64', b'\0' * 64),
                           ('unsupportedCPU', image[:4] + b'\x07\0\0\x01' + image[8:]),
                           ('unsupportedFileType', image[:12] + b'\x01\0\0\0' + image[16:]),
                           ('malformedLoadCommands', image[:16] + b'\xff\xff\0\0' + image[20:]),
                           ('malformedLoadCommands', image[:200])):
            with self.subTest(code):
                with self.assertRaises(R.Refusal) as raised:
                    R.read_image(data)
                self.assertEqual(raised.exception.code, code)


class HostileTests(unittest.TestCase):
    def read(self, data):
        try:
            R.canonical(R.read_image(data))
        except R.Refusal:
            pass

    def test_cut_images(self):
        for name, data in IMAGES.items():
            for i in range(40):
                with self.subTest(name, cut=len(data) * i // 40):
                    self.read(data[:len(data) * i // 40])

    def test_changed_bytes_in_swift_sections(self):
        source = random.Random(20261230)
        for name, data in IMAGES.items():
            ranges = swift_ranges(data)
            positions = [p for start, size in ranges for p in range(start, start + size)]
            self.assertTrue(positions or name == 'plain-c')
            for _ in range(200 if positions else 0):
                position = source.choice(positions)
                changed = bytearray(data)
                changed[position] ^= source.randrange(1, 256)
                with self.subTest(name, position=position, value=changed[position]):
                    self.read(bytes(changed))


class CommandLineTests(unittest.TestCase):
    def run_main(self, data, *arguments):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'image'
            path.write_bytes(data)
            output, errors = io.TextIOWrapper(io.BytesIO()), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                status = R.main([str(path), *arguments])
            output.flush()
            return status, output.buffer.getvalue(), errors.getvalue()

    def test_document_and_refusal(self):
        status, output, errors = self.run_main(IMAGES['library'])
        self.assertEqual((status, output, errors), (0, R.canonical(document('library')), ''))
        self.assertEqual(self.run_main(b'not an image' * 4), (2, b'', 'notMachO64\n'))

    def test_universal_file(self):
        thin, other = IMAGES['library'], b'\0' * 64
        for magic, row in ((0xCAFEBABE, '>5I'), (0xCAFEBABF, '>2I2Q2I')):
            start = 4096
            rows = [(0x01000007, 3, start, len(other)), (0x0100000C, 0, start + len(other), len(thin))]
            header = struct.pack('>2I', magic, len(rows))
            for values in rows:
                header += struct.pack(row, *values, *(0,) * (1 if row == '>5I' else 2))
            data = header.ljust(start, b'\0') + other + thin
            self.assertEqual(R.select_slice(data, None), thin)
            self.assertEqual(R.select_slice(data, 'arm64'), thin)
            self.assertEqual(self.run_main(data, '--arch', 'arm64')[1], R.canonical(document('library')))
            self.assertEqual(self.run_main(data, '--arch', 'arm64e'), (2, b'', 'architectureNotFound\n'))


if __name__ == '__main__':
    unittest.main()
