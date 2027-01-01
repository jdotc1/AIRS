"""The fields that the Swift reference readers take out of instruction words, against llvm-objdump's.

The expected fields are in tests/fixtures/swift_instruction_fields.txt, written by
scripts/gen-swift-instruction-fields.py; its docstring states the format. No toolchain is needed here.
A reader may refuse a word. What it does name must be right, and it must leave out no register.
"""
from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
PLACE = 0x100000000


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


SLOTS = _load('swift_slot_calls_reference')
STATIC = SLOTS.D
VIEWS = _load('swift_view_trees_slots')


def registers(mask):
    return {r for r in range(31) if mask >> r & 1}


def vectors():
    name = ''
    for text in (ROOT / 'tests/fixtures/swift_instruction_fields.txt').read_text().splitlines():
        if text.startswith('#'):
            name = text[2:]
            continue
        word, category, reads, writes, *rest = text.split()
        keys = dict(item.partition('=')[::2] for item in rest)
        yield int(word, 16), name, category, registers(int(reads, 16)), registers(int(writes, 16)), keys


class SwiftInstructionFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = {}  # check: [count, first example]
        for row in vectors():
            cls.compare(*row)

    @classmethod
    def expect(cls, check, holds, word, name, ours, wanted):
        if not holds:
            entry = cls.found.setdefault(check, [0, f'{word:08x} {name}: read {ours}, expected {wanted}'])
            entry[0] += 1

    @classmethod
    def compare(cls, word, name, category, reads, writes, keys):
        def named(found):
            return {r for r in found if r < 31}

        def expect(check, holds, ours, wanted):
            cls.expect(check, holds, word, name, ours, wanted)

        plain = STATIC.classify(word, PLACE)
        added = SLOTS.added(word)
        what, effect = (added or plain)[:2]
        for check, result in (('classify writes', plain), ('added writes', added)):
            if result is not None and result[0] != STATIC.REFUSED:
                expect(check, named(result[2]) == writes, sorted(named(result[2])), sorted(writes))

        taken = SLOTS.writes_flags(word)
        if 'sys' not in keys:
            expect('writes_flags', taken == ('f' in keys), taken, 'f' in keys)
        computed = named(STATIC.computes(word))
        moved = reads if 'c' in keys else set()
        expect('computes', computed <= reads and moved <= computed,
               sorted(computed), sorted(reads))
        expect('clears_high_half', not STATIC.clears_high_half(word, word & 31) or 'ww' in keys
               or keys.get('known') == 'high', 'high half cleared', 'no W register written')
        expect('loads_word', not STATIC.loads_word(word) or 'lw' in keys, True, False)
        expect('loads_word_pair', STATIC.loads_word_pair(word) == ('lp' in keys),
               STATIC.loads_word_pair(word), 'lp' in keys)
        if what == STATIC.REFUSED:
            return

        # Calls and jumps name their registers elsewhere than in these two.
        if category != 'i' and name != 'bl':
            every = named(SLOTS.read_registers(word, effect))
            expect('read_registers leaves out', reads <= every, sorted(every), sorted(reads))
            if effect is not None:
                source = named(STATIC.source_registers(word, effect))
                expect('source_registers', source == reads, sorted(source), sorted(reads))
        if effect is None:
            return

        vector = {r for r in range(32) if int(keys.get('v', '0'), 16) >> r & 1}
        expect('vector writes', set(effect.vector_writes) == vector, sorted(effect.vector_writes), sorted(vector))
        if category == 'j':
            target = (PLACE + int(keys['t'])) & (2 ** 64 - 1)
            expect('branch target', effect.target == target, effect.target, target)
        if 'l' in keys and what == STATIC.MEMORY and plain[3] is not None:
            target = (PLACE + int(keys['l'])) & (2 ** 64 - 1)
            expect('literal address', plain[3] == target, plain[3], target)
        if effect.kind in ('load', 'store', 'update') and 'b' in keys:
            expect('base', effect.rn is None or effect.rn == int(keys['b']), effect.rn, keys['b'])
            expect('writeback', bool(plain[3]) == ('wb' in keys), bool(plain[3]), 'wb' in keys)
            if keys.get('wb', 'x') != 'x':
                expect('writeback step', effect.step == int(keys['wb']), effect.step, keys['wb'])
            if 'o' in keys and effect.offset is not None:
                expect('offset', effect.offset == int(keys['o']), effect.offset, keys['o'])
            if 's' in keys and effect.kind != 'load' and not effect.vector:
                # Either reader names its stored registers with a function of this name, where it has one.
                if hasattr(STATIC, 'stored_registers'):
                    stored = registers(int(keys['s'], 16))
                    ours = named(STATIC.stored_registers(word, effect))
                    expect('static stored_registers', ours == stored, sorted(ours), sorted(stored))
                if hasattr(SLOTS, 'stored_registers'):
                    ours = named(SLOTS.stored_registers(word, effect))
                    expect('slot calls stored_registers', ours == reads, sorted(ours), sorted(reads))
        # The view trees ask only for words of data processing, and pass signing by. A test of a register
        # (CBZ, TBZ) names nothing there, as CMP does.
        if category == 'd' and word >> 16 != 0xDAC1 and effect.kind not in ('load', 'store', 'update'):
            ours = named(VIEWS.sources(word, effect.kind))
            wanted = set() if 'fo' in keys or 'nil' in keys else reads
            expect('view trees sources', wanted <= ours <= reads, sorted(ours), sorted(wanted))

    def check(self, *names):
        for name in names:
            with self.subTest(name):
                count, example = self.found.get(name, (0, ''))
                self.assertEqual(count, 0, f'{count} words, first {example}')

    def test_registers_written(self):
        self.check('classify writes', 'added writes', 'vector writes')

    def test_registers_read(self):
        self.check('read_registers leaves out', 'source_registers', 'computes', 'view trees sources',
                   'static stored_registers', 'slot calls stored_registers')

    def test_memory_and_branch_fields(self):
        self.check('base', 'writeback', 'writeback step', 'offset', 'literal address', 'branch target')

    def test_forms(self):
        self.check('writes_flags', 'clears_high_half', 'loads_word', 'loads_word_pair')


class SwiftInstructionFieldCases(unittest.TestCase):
    """One word for each fault found, with the rule that it misled."""

    @classmethod
    def setUpClass(cls):
        cls.rows = {row[0]: row for row in vectors()}

    def only_a_base(self, register, word):
        """§3: `base_register` for `MOV Xr, SP; <word>; RET`."""
        words = [0x910003E0 | register, word, 0xD65F03C0]
        flow = types.SimpleNamespace(
            words=words, starts=[0], ends=[len(words)], base_memo={},
            ops=[SLOTS.added(w) or STATIC.classify(w, PLACE + 4 * i) for i, w in enumerate(words)])
        return SLOTS.Flow.base_register(flow, register, 0)

    def test_a_call_through_the_register_is_no_base_use(self):
        self.assertTrue(self.only_a_base(23, 0xD63F0100))  # blr x8
        self.assertFalse(self.only_a_base(23, 0xD63F02E0))  # blr x23

    def test_the_modifier_of_an_authenticated_call_is_read(self):
        for word in (0xD73F0917, 0xD73F0D17):  # blraa x8, x23 and blrab x8, x23
            with self.subTest(hex(word)):
                self.assertFalse(self.only_a_base(23, word))

    def test_the_step_register_of_a_structure_load_is_read(self):
        word = 0x4CD770A3  # ld1.16b { v3 }, [x5], x23
        effect = STATIC.classify(word, PLACE)[1]
        self.assertLessEqual(self.rows[word][3], set(SLOTS.read_registers(word, effect)))

    def test_view_trees_read_system_and_fixed_point_sources(self):
        for word in (0xD51BD05E, 0x9E42FFDE, 0x9E432D40):  # msr, scvtf and ucvtf with a fixed point
            with self.subTest(hex(word)):
                effect = STATIC.classify(word, PLACE)[1]
                self.assertEqual(set(VIEWS.sources(word, effect.kind)), self.rows[word][3])


if __name__ == '__main__':
    unittest.main()
