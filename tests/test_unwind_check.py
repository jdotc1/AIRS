"""The whole-function unwind check, on small owned functions with stated conclusions."""
import base64
import importlib.util
import json
import unittest
import zlib
from dataclasses import replace
from pathlib import Path

from airs.compact import parse_compact_unwind
from airs.macho import parse_macho
from airs.macho_stubs import attribute_import_stubs
from airs.no_return import NAMES, never_returns
from airs.types import FunctionRange, Limits
from airs.unwind_check import BODY, CALL_SITES, MAX_TABLE, ImageCheck, TableUse, table_entries, table_places
from airs.unwind_flow import BEHIND, CONVENTION, Callee, Flow, FlowRefusal, Function, State, call, join
from airs.unwind_rules import FrameTable, RuleRefusal

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('unwind_flow_cases', ROOT / 'scripts/unwind-flow-cases.py')
CASES = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CASES)
DATA = zlib.decompress(base64.b64decode(''.join(json.loads((CASES.FOLDER / 'cases.json').read_text())['image'])))
STATED = CASES.stated((CASES.FOLDER / 'cases.s').read_text())
NOP, RET, BRK = 0xd503201f, 0xd65f03c0, 0xd4200020


class ImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = parse_macho(DATA, 'cases', Limits(), 'arm64')
        cls.entries = parse_compact_unwind(cls.image, Limits()).entries
        cls.stubs = attribute_import_stubs(cls.image)
        section = cls.image.section('__TEXT', '__eh_frame')
        cls.frames = FrameTable(cls.image.bytes_at(section.address, section.size), section.address)
        cls.starts = {function.name: function.start for function in cls.image.functions}

    def check(self, image=None, entries=None, frames=None, **options):
        return ImageCheck(image or self.image, entries or self.entries, self.stubs, frames or self.frames, **options)

    def test_every_stated_conclusion(self):
        found = CASES.concluded(DATA)
        self.assertGreater(len(STATED), 30)
        self.assertEqual(found, STATED)
        self.assertEqual({words[0] for words in found.values()}, {'agreement', 'inconsistency', 'unresolved'})

    def test_points_are_calls_or_the_body_between_set_up_and_tear_down(self):
        checks = self.check().checks
        start = self.starts['_leaf_with_room']
        self.assertEqual((checks[start].scope, checks[start].addresses),
                         (BODY, tuple(range(start + 4, start + 24, 4))))
        start = self.starts['_two_ways_out']
        self.assertEqual((checks[start].scope, checks[start].addresses), (CALL_SITES, (start + 16, start + 36)))
        start = self.starts['_leaf_with_more_room_on_one_path']
        self.assertEqual(checks[start].addresses, tuple(start + 4 * i for i in (1, 2, 3, 4, 5, 6)))
        start = self.starts['_stack_deeper_for_a_while']  # not after the last release
        self.assertEqual(checks[start].addresses, tuple(start + 4 * i for i in range(2, 9)))

    def test_a_damaged_rule_is_not_accepted(self):
        def damaged(name, encoding):
            entries = [replace(entry, encoding=encoding) if entry.start == self.starts[name] else entry
                       for entry in self.entries]
            result = self.check(entries=entries).checks[self.starts[name]].conclude()
            return result.verdict, result.mismatch.register

        self.assertEqual(damaged('_loop_with_calls', 0x04000000), ('inconsistency', 19))
        self.assertEqual(damaged('_loop_with_calls', 0x04000002), ('inconsistency', 19))
        self.assertEqual(damaged('_loop_with_calls', 0x02002000), ('inconsistency', 19))
        self.assertEqual(damaged('_leaf_with_room', 0x02001000), ('inconsistency', 31))
        self.assertEqual(damaged('_leaf_with_room', 0x04000000), ('unresolved', 29))
        self.assertEqual(damaged('_floating_point_saves', 0x04000001), ('unresolved', 72))

    def test_a_missing_or_refused_frame_section_leaves_only_its_functions_open(self):
        for frames, reason in ((RuleRefusal('table_limit', 'too many'), 'table_limit'),):
            checks = self.check(frames=frames).checks
            self.assertEqual(checks[self.starts['_dwarf_rule']].conclude().reason, reason)
            self.assertEqual(checks[self.starts['_loop_with_calls']].conclude().verdict, 'agreement')
        checks = ImageCheck(self.image, self.entries, self.stubs, None).checks
        self.assertEqual(checks[self.starts['_dwarf_rule']].conclude().reason, 'no_record')

    def test_unknown_stubs_are_not_trusted(self):
        checks = ImageCheck(self.image, self.entries, replace(self.stubs, complete=False), self.frames).checks
        # A stub that only loads and jumps keeps the convention even without its name.
        self.assertEqual(checks[self.starts['_two_ways_out']].conclude().verdict, 'agreement')
        # Without the name, nothing says that abort does not return.
        self.assertEqual(checks[self.starts['_ends_in_abort']].conclude().reason, 'runs_past_end')

    def test_code_between_functions_that_jumps_to_one(self):
        names = {'_jumps_to_the_one_that_loses_x23', '_jumps_to_a_known_function'}
        image = replace(self.image, functions=tuple(f for f in self.image.functions if f.name not in names))
        checks = self.check(image=image).checks
        self.assertEqual(checks[self.starts['_calls_the_one_that_jumps_there']].conclude()[:2],
                         ('unresolved', 'unknown_recovery_value'))
        self.assertEqual(checks[self.starts['_loop_with_calls']].conclude()[:3], ('agreement', '', frozenset()))

    def test_a_record_is_read_for_each_function_that_names_it(self):
        names = ['_dwarf_rule', '_loop_with_calls', '_two_ways_out']
        record = next(e for e in self.entries if e.start == self.starts['_dwarf_rule']).encoding
        entries = [replace(e, encoding=record) if e.start in {self.starts[n] for n in names} else e for e in self.entries]
        checks = self.check(entries=entries).checks
        self.assertEqual([checks[self.starts[name]].conclude()[:2] for name in names],
                         [('agreement', ''), *[('unresolved', 'extent_mismatch')] * 2])

    def test_limits_and_other_architectures_give_no_result(self):
        for options, reason in (({'work_limit': 100}, 'cfg_work_limit'),
                                ({'image': replace(self.image, architecture='arm64e')}, 'unsupported_architecture')):
            checks = self.check(**options).checks
            self.assertEqual(set(checks), set(self.starts.values()))
            self.assertEqual({check.conclude()[:2] for check in checks.values()}, {('unresolved', reason)})


class TableTests(unittest.TestCase):
    FUNCTION = FunctionRange(0x1000, 0x1100, 'f', 'function_starts')

    def read(self, data, count=None, objects=()):
        use = TableUse(9, 0x1040, 0x2000, 1, False, 2, count)

        entries = table_entries(use, sorted(objects), lambda address, size: data[address - 0x2000:address - 0x2000 + size])
        return table_places(use, entries, self.FUNCTION, 4)

    def test_where_a_table_ends(self):
        data = bytes([0, 1, 2, 200])
        self.assertEqual(self.read(data), (0x1040, 0x1044, 0x1048))
        self.assertEqual(self.read(data, objects=[0x1ff0, 0x2000, 0x2002]), (0x1040, 0x1044))
        self.assertEqual(self.read(data, count=2), (0x1040, 0x1044))
        self.assertEqual(self.read(data, count=3, objects=[0x2002]), (0x1040, 0x1044, 0x1048))
        self.assertEqual(self.read(bytes([1, 0, 1])), (0x1044, 0x1040))
        self.assertEqual(self.read(bytes([0, 200, 1])), (0x1040, 0x1044))  # a case that cannot occur
        self.assertEqual(self.read(bytes(MAX_TABLE - 1)), (0x1040,))
        self.assertEqual(self.read(bytes(MAX_TABLE), count=MAX_TABLE), (0x1040,))

    def test_a_table_not_read_completely_is_not_one_that_leads_out(self):
        self.assertIsNone(self.read(bytes([0, 1, 200]), count=3))      # one entry leads out
        self.assertIsNone(self.read(bytes([0, 1, 2]), count=4))        # the section ends
        self.assertIsNone(self.read(bytes(MAX_TABLE)))                 # no end in sight
        self.assertIsNone(self.read(bytes(MAX_TABLE + 1), count=MAX_TABLE + 1))
        self.assertIsNone(self.read(bytes([200, 201]), count=2))       # all of them lead out
        self.assertIsNone(self.read(bytes([200, 201])))


class FlowTests(unittest.TestCase):
    def flow(self, *words, **options):
        return Flow(Function(words, 0x1000), lambda target: CONVENTION, **options)

    def refusal(self, *words, **options):
        with self.assertRaises(FlowRefusal) as caught:
            self.flow(*words, **options)
        return caught.exception.code, caught.exception.address

    def test_what_is_not_described(self):
        self.assertEqual(self.refusal(NOP, NOP), ('runs_past_end', 0x1004))
        self.assertEqual(self.refusal(NOP, 0x2518e3e0, RET), ('unsupported_instruction', 0x1004))
        self.assertEqual(self.refusal(NOP, NOP, RET, step_limit=2), ('cfg_work_limit', 0x1000))

    def test_code_after_a_trap_is_not_reached(self):
        flow = self.flow(NOP, BRK, NOP, RET)
        self.assertEqual((flow.function.left_over(), list(flow.exits())), ([2, 3], []))

    def test_joining_states(self):
        entry = State.at_entry()
        self.assertIs(join(entry, State.at_entry()), entry)
        lower = State.at_entry()
        lower.registers[31], lower.registers[19] = ('stack', -32), None
        lower.slots = {-16: ('entry', 20)}
        both = join(entry, lower)
        self.assertEqual((both[31], both[19], both.slots), (('below', 0), None, {}))
        self.assertIs(join(both, lower), both)

    def test_a_call_keeps_what_the_convention_keeps(self):
        state = State.at_entry()
        state.registers[31] = 'stack', -32
        state.slots, state.fresh = {-16: ('entry', 19), -32: ('entry', 20)}, {-16, -32}
        call(state, CONVENTION)
        self.assertEqual([state[n] for n in (0, 18, 30)], [None, None, BEHIND])
        self.assertEqual([state[n] for n in (19, 29, 72, 79)], [('entry', n) for n in (19, 29, 72, 79)])
        self.assertEqual((state.slot(-16), state.exposed(-16), state.assumed), (('entry', 19), False, frozenset()))
        call(state, Callee(reach=(0, 16)))  # the slot at the stack pointer is within its reach
        self.assertEqual((state.slots, state.reach), ({-16: ('entry', 19)}, None))
        state.registers[0] = 'stack', -32
        call(state, CONVENTION)
        self.assertTrue(state.exposed(-16))
        call(state, Callee(reach=(0, 40)))
        self.assertEqual((state.slots, state.reach), ({}, (0, 8)))

    def test_large_frames_with_many_calls_meet_the_limit(self):
        push, bl = 0xf81f0fe0, 0x94000000  # str x0, [sp, #-16]!
        self.assertEqual(self.refusal(*[push] * 4000, *[bl] * 4000, RET), ('cfg_work_limit', 0x1000))

    def test_each_place_a_large_frame_is_taken_to_counts(self):
        push, places = 0xf81f0fe0, 1024  # str x0, [sp, #-16]!
        words = [*[push] * 2000, 0xd61f0000, *[RET] * places]  # br x0

        def steps(size, places):
            body = words[2000 - size:]
            table = {size: [0x1000 + 4 * (size + 1 + i) for i in range(places)]}
            return Flow(Function(body, 0x1000, tables=table), lambda target: CONVENTION).steps

        self.assertGreater(steps(200, places) - steps(200, 1), 100 * (places - 1))
        with self.assertRaises(FlowRefusal) as caught:
            steps(2000, places)
        self.assertEqual(caught.exception.code, 'cfg_work_limit')
        self.assertLess(caught.exception.steps, (1 << 20) + 2000)


class NameTests(unittest.TestCase):
    def test_only_whole_symbols_match(self):
        self.assertTrue(never_returns('_abort') and never_returns('___stack_chk_fail'))
        self.assertTrue(never_returns('_$ss25_conditionallyUnreachables5NeverOyF'))
        for symbol in ('abort', '__abort', '_abort_report_np', '_exit_group', '_swift_release', ''):
            self.assertFalse(never_returns(symbol), symbol)
        self.assertFalse(any(name.startswith('_$') for name in NAMES))


if __name__ == '__main__':
    unittest.main()
