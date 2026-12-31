"""Instruction effects: fixed words, refusals, and the comparison itself."""
import importlib.util
from pathlib import Path
import unittest

from airs.arm64_effects import KINDS, decode_effect, logical_mask

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('effects_check', ROOT / 'scripts/arm64-effects-check.py')
CHECK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CHECK)

ROWS = [(0, int(fields[0], 16), fields[1], fields[2]) for fields in (
    line.rstrip('\n').split('\t')
    for line in (ROOT / 'tests/fixtures/arm64-effect-words.tsv').read_text(encoding='utf-8').splitlines()
    if not line.startswith('#'))]


class EffectTests(unittest.TestCase):
    def check(self, word, kind, address=0x1000, **fields):
        effect = decode_effect(word, address)
        self.assertIsNotNone(effect, hex(word))
        self.assertEqual(effect.kind, kind)
        for name, value in fields.items():
            self.assertEqual(getattr(effect, name), value, name)
        return effect

    def test_frame_setup_and_teardown(self):
        self.check(0xa9bf7bfd, 'store', registers=(29, 30), rn=31, offset=-16, step=-16, writes_sp=True, writes=())
        self.check(0xa8c17bfd, 'load', registers=(29, 30), rn=31, offset=0, step=16, writes_sp=True, writes=(29, 30))
        self.check(0x910003fd, 'add', rd=29, rn=31, value=0, writes=(29,), writes_sp=False)
        self.check(0xd10083ff, 'add', rd=31, rn=31, value=-32, writes=(), writes_sp=True)
        self.check(0x6dbb3bef, 'store', registers=(15, 14), vector=True, width=8, size=16, offset=-80, step=-80)
        self.check(0x6cc53bef, 'load', registers=(15, 14), vector_writes=(14, 15), writes=(), offset=0, step=80)
        self.check(0xcb2063ff, 'add_extended', rd=31, rn=31, rm=0, operation='sub', writes_sp=True)

    def test_swift_async_frame_mark(self):
        self.check(0xb24403bd, 'logical', rd=29, rn=29, operation='orr', value=1 << 60)
        self.check(0x9243fbbd, 'logical', rd=29, rn=29, operation='and', value=(1 << 64) - 1 - (1 << 60))

    def test_control_flow(self):
        self.check(0x94000040, 'call', target=0x1100, writes=(30,))
        self.check(0x17ffffff, 'branch', target=0xffc, writes=())
        self.check(0x54ffffe0, 'branch_if', target=0xffc)
        self.check(0xb7ffffe1, 'branch_if', target=0xffc)
        self.check(0xd63f0100, 'call_register', rn=8, writes=(30,))
        self.check(0xd61f0100, 'branch_register', rn=8)
        self.check(0xd65f03c0, 'return', rn=30)
        self.check(0xd4200020, 'trap')
        self.check(0x00000010, 'trap')

    def test_register_31_is_never_a_general_write(self):
        self.check(0xaa0103ff, 'move', writes=())       # mov xzr, x1
        self.check(0xf94003ff, 'load', writes=())       # ldr xzr, [sp]
        self.check(0xeb01001f, 'none')                  # cmp x0, x1
        self.check(0x5280001f, 'constant', writes=())   # mov wzr, #0

    def test_memory_that_is_also_written_by_atomics(self):
        self.check(0x48247d00, 'update', writes=(4, 5), rn=8, size=16)     # casp
        self.check(0xc85f7c20, 'load', writes=(0,), size=8)                # ldxr
        self.check(0xc8027c20, 'update', writes=(2,), size=8)              # stxr
        self.check(0xf8210002, 'update', writes=(2,), rn=0, size=8)        # ldadd
        self.check(0xc89ffc20, 'store', writes=(), registers=(0,), size=8)  # stlr

    def test_unknown_addresses_are_not_offsets(self):
        self.check(0xf8226820, 'store', rn=1, offset=None)
        self.check(0x4c9f7000, 'store', rn=0, step=16, writes=(0,))
        self.check(0x4c827000, 'store', rn=0, step=None, writes=(0,))

    def test_reserved_and_unlisted_words_are_refused(self):
        for word in (
                0x12400000,  # 32-bit logical immediate with N set
                0x9240fc00,  # logical immediate of all ones
                0x8b2017e0,  # extended register shifted by five
                0x8bc00000,  # add with rotate
                0x0b008000,  # 32-bit shift above 31
                0xd2000000 | 0x3 << 29 | 1 << 23 | 1 << 24 | 1 << 26,
                0xd65f0bff,  # retaa
                0xd71f0800,  # braa
                0xf8200400,  # ldraa
                0x48217c20,  # casp with an odd register
                0xd4000001,  # svc
                0xd50b7420,  # dc zva
                0x04000000, 0x80000000,
                -1, 1 << 32, True, None):
            self.assertIsNone(decode_effect(word), word)

    def test_logical_masks(self):
        self.assertEqual(logical_mask(True, 0, 0, 0b111100), 0x5555555555555555)
        self.assertEqual(logical_mask(True, 0, 1, 0b111100), 0xaaaaaaaaaaaaaaaa)
        self.assertEqual(logical_mask(False, 0, 0, 7), 0xff)
        self.assertIsNone(logical_mask(True, 0, 0, 0b111101))


class ComparisonTests(unittest.TestCase):
    def test_assembler_words_agree(self):
        summary, failures = CHECK.compare(ROWS)
        self.assertEqual(failures, [])
        self.assertEqual(summary['counts'], {'agree': len(ROWS), 'failures': 0, 'words': len(ROWS)})

    def compare_changed(self, row, **change):
        summary, failures = CHECK.compare(
            [row], lambda word, address: decode_effect(word, address)._replace(**change))
        self.assertEqual(len(failures), 1, change)
        return failures[0][4]

    def test_each_wrong_field_is_reported(self):
        pair = (0, 0xa9bf7bfd, 'stp', 'x29, x30, [sp, #-0x10]!')
        self.assertEqual(self.compare_changed(pair, writes_sp=False), 'writes_sp')
        self.assertEqual(self.compare_changed(pair, offset=0), 'address')
        self.assertEqual(self.compare_changed(pair, step=0), 'address')
        self.assertEqual(self.compare_changed(pair, size=8), 'size')
        self.assertEqual(self.compare_changed(pair, kind='load'), 'direction')
        self.assertEqual(self.compare_changed(pair, kind='compute'), 'memory')
        load = (0, 0x6cc53bef, 'ldp', 'd15, d14, [sp], #0x50')
        self.assertEqual(self.compare_changed(load, vector_writes=(15,)), 'vector_writes')
        self.assertEqual(self.compare_changed((0, 0x910003fd, 'mov', 'x29, sp'), writes=()), 'writes')
        self.assertEqual(self.compare_changed((0, 0xd10083ff, 'sub', 'sp, sp, #0x20'), value=32), 'operands')
        self.assertEqual(self.compare_changed((0, 0x94000040, 'bl', '0x100'), target=0x104), 'target')
        self.assertEqual(self.compare_changed((0, 0xd2800020, 'mov', 'x0, #0x1'), value=2), 'value')
        self.assertEqual(self.compare_changed((0, 0xd65f03c0, 'ret', ''), kind='trap'), 'kind')

    def test_a_word_the_disassembler_rejects_must_be_refused(self):
        _, failures = CHECK.compare([(0, 0xa9bf7bfd, '<unknown>', '')])
        self.assertEqual(failures[0][4], 'not_an_instruction')
        summary, failures = CHECK.compare([(0, 0x4e200000, '<unknown>', '')])
        self.assertEqual((failures, summary['counts']['vector_group_unallocated']), ([], 1))

    def test_unread_text_is_a_failure(self):
        _, failures = CHECK.compare([(0, 0x910003fd, 'mov', 'x29, somewhere')])
        self.assertTrue(failures[0][4].startswith('unread text'))

    def test_every_kind_must_agree_once(self):
        summary, _ = CHECK.compare(ROWS[:1])
        self.assertTrue(set(summary['kinds_without_agreement']) < KINDS)
        self.assertIn('call', summary['kinds_without_agreement'])

    def test_the_word_list_is_fixed(self):
        words = CHECK.generate_words()
        self.assertEqual(len(words), 868840)
        self.assertEqual(words, sorted(set(words)))


if __name__ == '__main__':
    unittest.main()
