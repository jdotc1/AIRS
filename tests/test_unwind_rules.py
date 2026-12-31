"""The shared unwind register rules, against vectors from the assembler and linker."""
import importlib.util
import json
from pathlib import Path
import types
import unittest

from airs import unwind_rules

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('unwind_rule_vectors', ROOT / 'scripts/unwind-rule-vectors.py')
VECTORS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(VECTORS)
DATA = json.loads(VECTORS.VECTORS.read_text(encoding='utf-8'))


class UnwindRuleTests(unittest.TestCase):
    def differences(self, compact=None, table=None):
        reader = types.SimpleNamespace(RuleRefusal=unwind_rules.RuleRefusal,
                                       compact_rule=compact or unwind_rules.compact_rule,
                                       FrameTable=table or unwind_rules.FrameTable)
        return VECTORS.differences(reader, DATA['compact'], DATA['tables'])

    def test_every_vector(self):
        self.assertEqual(DATA['format'], VECTORS.FORMAT)
        self.assertGreater(len(DATA['compact']), 512)
        self.assertGreater(len(DATA['tables']), 60)
        self.assertEqual(self.differences(), [])

    def test_written_vectors_are_the_ones_in_the_file(self):
        self.assertEqual(json.loads(json.dumps(VECTORS.written_tables())), DATA['tables'][1:])

    def test_every_refusal_has_a_vector(self):
        codes = {entry['refusal'] for entry in DATA['compact'] if 'refusal' in entry}
        for table in DATA['tables']:
            codes |= {entry['refusal'] for entry in (table, *table.get('records', ())) if 'refusal' in entry}
        source = (ROOT / 'src/airs/unwind_rules.py').read_text(encoding='utf-8')
        self.assertEqual({code for code in VECTORS.re.findall(r"RuleRefusal\('(\w+)'", source)} - codes,
                         {'invalid_encoding', 'table_limit'})

    def test_a_wrong_pair_order_is_found(self):
        def swapped(encoding):
            rule = unwind_rules.compact_rule(encoding)
            saved = dict(rule.saved)
            if 72 in saved:
                saved[72], saved[73] = saved[73], saved[72]
            return unwind_rules.Rule(rule.cfa_register, rule.cfa_offset, tuple(sorted(saved.items())))
        self.assertEqual(len(self.differences(compact=swapped)), 257)

    def test_a_dropped_register_is_found(self):
        class Dropped(unwind_rules.FrameTable):
            def rows(self, *arguments):
                return tuple((pc, unwind_rules.Rule(rule.cfa_register, rule.cfa_offset,
                                                    tuple(item for item in rule.saved if item[0] < 72), rule.undefined))
                             for pc, rule in super().rows(*arguments))
        self.assertIn('assembled/pairs_below_the_frame_record', {item[0] for item in self.differences(table=Dropped)})

    def test_encoding_must_be_a_32_bit_number(self):
        for value in (-1, 1 << 32, True, None, '0'):
            with self.assertRaises(unwind_rules.RuleRefusal) as caught:
                unwind_rules.compact_rule(value)
            self.assertEqual(caught.exception.code, 'invalid_encoding')

    def test_dwarf_offset_and_selection(self):
        self.assertEqual(unwind_rules.dwarf_offset(0x43000014), 0x14)
        self.assertIsNone(unwind_rules.dwarf_offset(0x04000014))
        first, second = unwind_rules.Rule(31, 0, ()), unwind_rules.Rule(31, 16, ())
        rows = ((8, first), (12, second))
        self.assertEqual([unwind_rules.rule_at(rows, pc) for pc in (4, 8, 11, 12, 400)],
                         [None, first, first, second, second])

    def test_a_long_common_program_is_read_once(self):
        head = VECTORS.record(bytes(4) + bytes.fromhex('017a520001781e0110' '0c1f00') + bytes(1 << 16))
        table = unwind_rules.FrameTable(head + VECTORS.fde(b'', at=len(head)), VECTORS.SECTION)
        reads = []
        original = table._run
        table._run = lambda span, *rest: reads.append(span[1] - span[0]) or original(span, *rest)
        table.rows(len(head), VECTORS.FUNCTION, VECTORS.FUNCTION + 64)
        self.assertEqual(reads, [0])


if __name__ == '__main__':
    unittest.main()
