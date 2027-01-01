"""§8.10 of the view tree contract: the slot flow, on hand-written words and on the compiled fixtures."""
import json
from pathlib import Path
import sys
import types
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'src')]

import swift_view_trees_reference as R
import swift_view_trees_paths as P
import swift_view_trees_slots as S

FIXTURES = ROOT / 'fixtures' / 'swift-view-trees'
BASE = 0x1000
BUTTON, TUPLE, OWN, MODIFIER, KEY, COUNTED = 0x9000, 0x9100, 0x9200, 0x9300, 0x9400, 0x9500
MEMSET, FOREIGN = 0x9600, 0x9700
NAMES = {BUTTON: '$s7SwiftUI6ButtonVfC', TUPLE: 'swift_getTupleTypeMetadata2',
         MODIFIER: '$s7SwiftUI4ViewPAAE5modelyQrF', COUNTED: 'swift_getTupleTypeMetadata',
         KEY: '$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC',
         MEMSET: 'memset', FOREIGN: 'swift_getForeignTypeMetadata'}


class Words(S.Image):
    """An image of one function, written by hand."""

    def __init__(self, items):
        self.base, self.data = BASE, set()
        self.words = [item[0](BASE + 4 * i) if isinstance(item, tuple) else item for i, item in enumerate(items)]
        self.starts, self.startset = [BASE], {BASE}
        self.modifiers = frozenset({NAMES[MODIFIER]})
        self.initializers = frozenset({NAMES[BUTTON]})
        self.accessors = {}
        self.kinds, self.texts = {}, {}
        self.thin, self.arguments, self.pointed, self.links, self.tails = frozenset(), {}, [], None, {}

    def symbol(self, target):
        return NAMES.get(target)


def bl(target):
    return (lambda pc: 0x94000000 | ((target - pc) >> 2) & 0x3FFFFFF,)


def mov(d, m):
    return 0xAA0003E0 | m << 16 | d


def add(d, n, m):
    return 0x8B000000 | m << 16 | n << 5 | d


def add_imm(d, n, value):
    return 0x91000000 | value << 10 | n << 5 | d


def ldrsw(t, n, offset):
    return 0xB9800000 | offset // 4 << 10 | n << 5 | t


def ldr(t, n, offset):
    return 0xF9400000 | offset // 8 << 10 | n << 5 | t


def ldur(t, n, offset):
    return 0xF8400000 | (offset & 0x1FF) << 12 | n << 5 | t


def cbz(t, words):
    return 0xB4000000 | (words & 0x7FFFF) << 5 | t


def b(words):
    return 0x14000000 | words & 0x3FFFFFF


NOP = 0xD503201F
STR_ZR_X19 = 0xF900027F                  # str xzr, [x19]
BLR_X10, RET = 0xD63F0140, 0xD65F03C0
FRAME = [0xA9BD7BFD]                     # stp x29, x30, [sp, #-0x30]!
END = [0xA8C37BFD, RET]                  # ldp x29, x30, [sp], #0x30 ; ret
# x19 the result region, x20 the metadata of a pair
PAIR = [mov(19, 8), bl(TUPLE), mov(20, 0)]
SECOND = [ldrsw(9, 20, 0x30), add(21, 19, 9)]    # x21: element 1


def flow(body):
    items = FRAME + body + END
    calls = [BASE + 4 * i for i, item in enumerate(items)
             if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
    one = S.FunctionFlow(Words(items), BASE, calls)
    return [one.outcome(place)[0] for place in calls]


def element(outcome):
    return outcome['slot']['element'] if 'slot' in outcome else outcome.get('slotUnknown', 'result')


def witness(offset, destination, source):
    """x0, x1, x2 and the call of the value witness of the pair's metadata at `offset`."""
    return [mov(0, destination), mov(1, source), mov(2, 20), ldur(9, 20, -8), ldr(10, 9, offset), BLR_X10]


def buffer(register=22):
    return add_imm(register, 31, 16)     # a buffer in the frame


def built(destination):
    """An initializer's result made in the buffer and taken into `destination`."""
    return [buffer(), mov(8, 22), mov(0, 31), bl(BUTTON)] + witness(0x20, destination, 22)    # x0: its argument


class HandWritten(unittest.TestCase):
    def test_two_elements(self):
        found = flow(PAIR + SECOND + built(19) + built(21))
        self.assertEqual([element(o) for o in found], [0, 1])

    def test_made_in_place_beside_another(self):
        # the second initializer is given an address in the region that holds the first value
        found = flow(PAIR + [mov(8, 19), bl(BUTTON)] + SECOND + [mov(8, 21), bl(BUTTON)])
        self.assertEqual([element(o) for o in found], ['usedByCall', 1])

    def test_alone_is_a_result(self):
        self.assertEqual(flow([bl(BUTTON)]), [{'result': {'function': '0x%x' % BASE, 'path': []}}])

    def test_written_over(self):
        found = flow(PAIR + SECOND + built(19) + built(21) + [STR_ZR_X19])
        self.assertEqual([element(o) for o in found], ['writtenOver', 'notATupleElement'])  # the pair is spent

    def test_given_to_own_code(self):
        found = flow(PAIR + SECOND + [buffer(), mov(8, 22), bl(BUTTON), mov(0, 22), bl(OWN)]
                     + witness(0x20, 19, 22) + built(21))
        self.assertEqual([element(o) for o in found], ['usedByCall', 1])

    def test_modifier_is_on_the_path(self):
        found = flow(PAIR + SECOND + [buffer(), mov(8, 22), bl(BUTTON), mov(20, 22), mov(8, 19), bl(MODIFIER)])
        self.assertEqual(found[0]['slot']['path'], ['modifier:' + NAMES[MODIFIER]])

    def test_two_places_of_one_value(self):
        body = PAIR + SECOND + [buffer(), mov(8, 22), bl(BUTTON)]
        found = flow(body + witness(0x10, 19, 22) + witness(0x20, 21, 22))
        self.assertEqual([element(o) for o in found], ['severalElements'])

    def test_either_of_two_in_one_element(self):
        one, other = built(21), built(21)
        body = PAIR + SECOND + built(19) + [cbz(1, len(one) + 2)] + one + [b(len(other) + 1)] + other
        self.assertEqual([element(o) for o in flow(body)], [0, 'unlikeOnPaths', 'unlikeOnPaths'])

    def test_a_loop_writes_an_element_twice(self):
        again = built(21)
        body = PAIR + SECOND + again + [cbz(1, 2), b(-len(again) - 1)]
        self.assertNotIn('slot', flow(body)[0])

    def test_a_consumed_buffer_that_is_used_again(self):
        # element 1 is built in the frame, the pair is copied away, and the buffer is filled again
        body = PAIR + [buffer(), ldrsw(9, 20, 0x30), add(21, 22, 9), mov(8, 21), bl(BUTTON)]
        body += witness(0x10, 19, 22) + [mov(8, 21), bl(BUTTON)]
        found = flow(body)
        self.assertEqual(element(found[0]), 1)
        self.assertNotIn('slot', found[1])


def paths(body):
    """(element, conditional) that §8.12 states of each button, or None."""
    items = FRAME + body + END
    calls = [BASE + 4 * i for i, item in enumerate(items)
             if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
    one = P.PathFlow(Words(items), BASE, calls)
    claims = [one.claim(place) for place in calls]
    return [c and (c[0]['slot']['element'], c[0]['slot'].get('conditional', False)) for c in claims]


def ran_off(items):
    """§8.12: as `paths`, of words that are the whole function."""
    calls = [BASE + 4 * i for i, item in enumerate(items)
             if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
    one = P.PathFlow(Words(items), BASE, calls)
    claims = [one.claim(place) for place in calls]
    return [c and (c[0]['slot']['element'], c[0]['slot'].get('conditional', False)) for c in claims]


class TheEnumWithoutACaseWithoutAPayload(unittest.TestCase):
    """§8.10: which types' tag store keeps every value."""

    def test_the_storage_of_a_conditional_content(self):
        yes = ('SwiftUI._ConditionalContent<A, B>.Storage',
               'SwiftUI._ConditionalContent<SwiftUI._ConditionalContent<A, B>.Storage, (C) -> D>.Storage')
        no = ('SwiftUI._ConditionalContent<A, B>', 'Module.Enum<SwiftUI._ConditionalContent<A, B>.Storage>',
              'SwiftUI._ConditionalContent<A, B>.Other<C>.Storage', 'SwiftUI._ConditionalContent<A, B>?')
        named = lambda text: ('meta', ('type', text), 'mangledName', 0, text, None, None)
        self.assertEqual([S.only_payload_cases(named(text)) for text in yes + no], [True, True] + [False] * 4)
        self.assertFalse(S.only_payload_cases(None))


def skipped(words):
    """`words` on one path, nothing on the other."""
    return [cbz(1, len(words) + 1)] + words


def either(one, other):
    return [cbz(1, len(one) + 2)] + one + [b(len(other) + 1)] + other


class OneStateForEachKindOfPath(unittest.TestCase):
    """§8.12. The loops, the second run and the two positions are the cases that must state nothing."""

    def test_a_button_of_one_branch(self):
        self.assertEqual(paths(PAIR + SECOND + built(19) + skipped(built(21))), [(0, False), (1, True)])

    def test_the_two_halves_of_a_branch(self):
        found = paths(PAIR + SECOND + built(19) + either(built(21), built(21)))
        self.assertEqual(found, [(0, False), (1, True), (1, True)])

    def test_dropped_on_one_path(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        self.assertEqual(paths(PAIR + SECOND + build + skipped(witness(0x20, 21, 22))), [None])

    def test_one_position_or_the_other(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        body = PAIR + SECOND + build + either(witness(0x20, 19, 22), witness(0x20, 21, 22))
        self.assertEqual(paths(body), [None])

    def test_written_over_on_one_path(self):
        self.assertEqual(paths(PAIR + SECOND + built(19) + built(21) + skipped([STR_ZR_X19]))[0], None)

    def test_given_to_own_code_on_one_path(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        body = PAIR + SECOND + build + skipped([mov(0, 22), bl(OWN)]) + witness(0x20, 21, 22)
        self.assertEqual(paths(body), [None])

    def test_a_place_that_runs_twice(self):
        again = built(21)
        self.assertEqual(paths(PAIR + SECOND + again + [cbz(1, 2), b(-len(again) - 1)]), [None])

    def test_destroyed_after_a_second_run(self):
        # made, taken, made again and destroyed on the same path: the first run speaks for nothing
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        again = build + witness(0x10, 21, 22) + witness(0x8, 22, 22)
        self.assertEqual(paths(PAIR + SECOND + again + [cbz(1, 2), b(-len(again) - 1)]), [None])

    def test_destroyed_after_a_copy_was_taken(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        body = PAIR + SECOND + build + witness(0x10, 21, 22) + witness(0x8, 22, 22)
        self.assertEqual(paths(body), [(1, False)])

    def test_destroyed_before_any_copy(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        body = PAIR + SECOND + build + skipped(witness(0x8, 22, 22)) + witness(0x20, 21, 22)
        self.assertEqual(paths(body), [None])

    def test_a_way_into_the_next_function_without_a_tuple(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        pair = PAIR + SECOND + build + witness(0x20, 21, 22)
        # one way returns the pair; the other runs on with the value still in it
        self.assertEqual(ran_off(FRAME + pair + [cbz(1, len(END) + 1)] + END + [NOP]), [None])
        # the neighbour: on the way that runs on, the place did not run
        self.assertEqual(ran_off(FRAME + PAIR + SECOND + [cbz(1, len(build) + len(witness(0x20, 21, 22)) + len(END) + 1)]
                                 + build + witness(0x20, 21, 22) + END + [NOP]), [(1, True)])

    def test_in_no_tuple_on_either_way(self):
        build = [buffer(), mov(8, 22), bl(BUTTON)]
        self.assertEqual(paths(PAIR + SECOND + skipped(build)), [None])


def key(x0=31, x1=31):
    """`LocalizedStringKey(stringLiteral:)` while x8 still points to the result region."""
    return [mov(0, x0), mov(1, x1), mov(8, 19), bl(KEY)]


class LocalizedStringKey(unittest.TestCase):
    """It reads x0 and x1 and returns in registers."""

    def test_what_x8_still_points_to_is_kept(self):
        found = flow(PAIR + SECOND + built(19) + key() + built(21))
        self.assertEqual([element(o) for o in found], [0, 1])

    def test_a_result_is_kept(self):
        found = flow([mov(19, 8), bl(BUTTON)] + key())
        self.assertIn('result', found[0])

    def test_what_x0_or_x1_points_to_is_lost(self):
        for argument in ({'x0': 19}, {'x1': 19}):
            with self.subTest(argument):
                found = flow(PAIR + SECOND + built(19) + key(**argument) + built(21))
                self.assertEqual([element(o) for o in found], ['usedByCall', 1])


class CellsACallCanWrite(unittest.TestCase):
    def test_a_cell_above_a_given_address_is_not_read(self):
        # the callee is given sp+32 and may write the cell at sp+40, which held the buffer's address
        body = PAIR + SECOND + [buffer(), 0xF90017F6, add_imm(0, 31, 32), bl(OWN), ldr(8, 31, 40), mov(0, 31),
                                bl(BUTTON)] + witness(0x20, 21, 22)
        self.assertEqual([element(o) for o in flow(body)], ['resultNotFollowed'])


class PointersOutsideTheModel(unittest.TestCase):
    def test_a_region_that_such_a_pointer_reaches_is_unsafe(self):
        # x9 is element 1 plus an unknown register: what it writes can be either element
        body = PAIR + SECOND + built(19) + built(21) + [add(9, 21, 10), 0xF900013F]    # str xzr, [x9]
        self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'])


class CopyToNoAddress(unittest.TestCase):
    def test_it_is_a_call_on_no_list(self):
        # the source is given away with an unknown destination
        body = PAIR + SECOND + built(19) + built(21) + witness(0x10, 10, 19)
        self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'])


class ElementsThatAreNone(unittest.TestCase):
    def test_beyond_the_number_of_elements(self):
        body = PAIR + [ldrsw(9, 20, 0x40), add(23, 19, 9)] + built(23)    # element 2 of a pair
        self.assertEqual([element(o) for o in flow(body)], ['notATupleElement'])

    def test_one_base_of_two_tuples(self):
        other = [bl(TUPLE), mov(24, 0), ldrsw(9, 24, 0x30), add(25, 19, 9)]
        body = PAIR + SECOND + other + built(25)
        self.assertEqual([element(o) for o in flow(body)], ['notATupleElement'])


class WhatAnAddressLeadsTo(unittest.TestCase):
    def test_an_address_behind_two_cells_is_received(self):
        # sp+80 holds the address of sp+64, below it, and only that cell holds element 0's address
        body = PAIR + SECOND + built(19) + built(21) + [0xF90023F3, add_imm(9, 31, 64), 0xF9002BE9,    # str x19, [sp,#64]; str x9, [sp,#80]
                                                        add_imm(0, 31, 80), bl(OWN)]
        self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'])


class CellsOfAnUnsafeRegion(unittest.TestCase):
    def test_they_read_as_nothing(self):
        # sp+64 holds element 1's address; then a pointer into the frame leaves the model
        body = PAIR + SECOND + [0xF90023F5, buffer(), add(9, 22, 10), ldr(8, 31, 64), mov(0, 31), bl(BUTTON)]
        self.assertEqual([element(o) for o in flow(body)], ['resultNotFollowed'])


class UnsafeRegions(unittest.TestCase):
    def test_what_a_cell_of_an_unsafe_region_points_to(self):
        # The buffer at x22 is a region of its own and its address is at sp+72. The address of the frame
        # goes outside or not; then comes the value, then a call that is given nothing.
        made = PAIR + SECOND + [add_imm(9, 31, 0), 0xCB0A0136, 0xF90027F6]  # sub x22, x9, x10; str x22, [sp, #72]
        rest = [mov(8, 22), mov(0, 31), bl(BUTTON), mov(8, 31), mov(0, 31), bl(OWN)] + witness(0x20, 19, 22)
        outside = [add_imm(9, 31, 0), 0xF9000329]  # str x9, [x25]
        self.assertEqual(flow_with(made + outside + rest), ['usedByCall'])
        self.assertEqual(flow_with(made + rest), [0])
        # The same when the address is stored there afterwards.
        late = made[:-1] + outside + [0xF90027F6]
        self.assertEqual(flow_with(late + rest), ['usedByCall'])

    def test_a_buffer_made_from_sp(self):
        # sub x22, sp, x8, uxtx and the same with a shift of 3; uxtw gives no buffer.
        rest = [mov(8, 22), mov(0, 31), bl(BUTTON)] + witness(0x20, 21, 22)
        for word, expected in ((0xCB2863F6, 1), (0xCB286FF6, 1), (0xCB2843F6, 'resultNotFollowed')):
            self.assertEqual(flow_with(PAIR + SECOND + [word] + rest), [expected], hex(word))

    def test_a_sub_from_sp_moves_sp(self):
        # x23 is the old sp; sub sp, sp, x8, uxtx; x22 is the new one. Two values stand at two places.
        made = PAIR + SECOND + [add_imm(23, 31, 0), 0xCB2863FF, add_imm(22, 31, 0)]
        for register in (22, 23):
            made += [mov(8, register), mov(0, 31), bl(BUTTON)]
        self.assertEqual(flow_with(made + witness(0x20, 19, 22) + witness(0x20, 21, 23)), [0, 1])

    def test_subs_writes_its_register(self):
        # x22 and x23 are sp, then subs x22, sp, x8, uxtx or, with sp in x9 too, subs x22, x9, x10.
        for word in (0xEB2863F6, 0xEB0A0136):
            made = PAIR + SECOND + [add_imm(register, 31, 0) for register in (9, 22, 23)] + [word]
            for register in (22, 23):
                made += [mov(8, register), mov(0, 31), bl(BUTTON)]
            self.assertEqual(flow_with(made + witness(0x20, 19, 22) + witness(0x20, 21, 23)), [0, 1], hex(word))


class ResultRegion(unittest.TestCase):
    def test_a_second_value_in_it(self):
        first = PAIR + [mov(8, 19), bl(BUTTON)]
        self.assertEqual(flow_with(first + [add_imm(21, 19, 16)] + built(21)), ['notATupleElement'] * 2)
        self.assertEqual(flow_with(first), ['result'])


class WordsNotModelled(unittest.TestCase):
    def test_every_region_a_register_points_into_is_unsafe(self):
        body = PAIR + SECOND + built(19) + built(21) + [mov(0, 31), 0x04000000]    # a word outside the list; x0 cleared
        self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'])


class SavedByABodyReadThrough(unittest.TestCase):
    PUSH, POP, DROP = 0xA9BE4FF4, 0xA8C24FF4, 0x910083FF  # stp/ldp x20, x19 at [sp, #-32]!; add sp, sp, #32

    def flow_into(self, body):
        """F makes its stack dynamic with both elements built, then calls `body`, which is read through."""
        dynamic = [add_imm(9, 31, 0), 0xCB0A0129, add_imm(31, 9, 0)]    # mov x9,sp; sub x9,x9,x10; mov sp,x9
        main = PAIR + SECOND + built(19) + built(21) + dynamic
        entry = BASE + 4 * (len(FRAME) + len(main) + 1 + len(END))
        items = FRAME + main + [bl(entry)] + END + body + [RET]
        image = Words(items)
        image.starts, image.startset = [BASE, entry], {BASE, entry}
        calls = [BASE + 4 * i for i, item in enumerate(items)
                 if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
        one = S.FunctionFlow(image, BASE, calls)
        return [element(one.outcome(place)[0]) for place in calls]

    def test_a_call_inside_the_body_receives_what_it_saved(self):
        self.assertEqual(self.flow_into([self.PUSH, self.POP]), [0, 1])
        self.assertEqual(self.flow_into([self.PUSH, bl(OWN), self.POP]), ['usedByCall', 'usedByCall'])

    def test_what_is_not_loaded_again_from_its_place_is_lost(self):
        self.assertEqual(self.flow_into([self.PUSH, self.POP]), [0, 1])
        for after in ([self.DROP],
                      [ldr(19, 31, 16), ldr(20, 31, 0), self.DROP],    # x19 from another place
                      [add_imm(31, 9, 0), self.POP]):                  # SP moved in a way not followed
            self.assertEqual(self.flow_into([self.PUSH] + after), ['usedByCall', 'usedByCall'], after)

    def test_a_body_that_brings_sp_back_from_an_unknown_amount_is_not_read_through(self):
        frame = [self.PUSH, 0xA9017BFD, 0x910043FD]          # stp x29, x30, [sp, #16]; add x29, sp, #16
        probe = [0xCB2963FF]                                 # sub sp, sp, x9
        close = [0xD10043BF]                                 # sub sp, x29, #16
        loads = [0xA9417BFD, self.POP]
        # read through, the frame address in x19 could not be shown to come back
        self.assertEqual(self.flow_into(frame + probe + close + loads), [0, 1])
        self.assertEqual(self.flow_into(frame + probe + loads), ['usedByCall', 'usedByCall'])


def strh(t, n, m):
    return 0x78206800 | m << 16 | n << 5 | t      # strh wt, [xn, xm]


class AModifierAndARegisterOffset(unittest.TestCase):
    def test_a_modifier_moves_the_value_and_not_the_register(self):
        # x20 still holds the buffer's address after the call, and x8 is taken from it
        pair = [mov(19, 8), bl(TUPLE), mov(24, 0)]
        take = lambda destination, source: [mov(0, destination), mov(1, source), mov(2, 24), ldur(9, 24, -8),
                                            ldr(10, 9, 0x20), BLR_X10]
        body = (pair + [ldrsw(9, 24, 0x30), add(21, 19, 9), buffer(), mov(8, 22), mov(0, 31), bl(BUTTON),
                        mov(20, 22), add_imm(8, 31, 64), bl(MODIFIER), add_imm(23, 31, 64)] + take(19, 23)
                + [mov(8, 20), mov(20, 24), mov(0, 31), bl(BUTTON)] + take(21, 22))
        self.assertEqual([element(o) for o in flow(body)], [0, 1])

    def test_a_store_at_a_register_that_is_no_loaded_offset_makes_the_region_unsafe(self):
        body = PAIR + SECOND + built(19) + built(21) + [strh(31, 21, 10)]
        self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'])

    def test_a_store_at_a_loaded_offset_is_one_at_that_address(self):
        elsewhere = [ldrsw(10, 20, 0x40), strh(31, 19, 10)]
        self.assertEqual([element(o) for o in flow(PAIR + SECOND + built(19) + built(21) + elsewhere)], [0, 1])
        there = [ldrsw(10, 20, 0x30), strh(31, 19, 10)]
        self.assertEqual([element(o) for o in flow(PAIR + SECOND + built(19) + built(21) + there)],
                         ['notATupleElement', 'writtenOver'])


class ListedLoadsAndStores(unittest.TestCase):
    def test_another_word_on_memory_is_not_modelled(self):
        for word in (0xC8DFFC41, 0xC85F7C41, 0xF8210041, 0xA8000440):    # ldar, ldxr, ldadd, stnp
            body = PAIR + SECOND + built(19) + built(21) + [mov(0, 31), word]
            self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'], hex(word))
        body = PAIR + SECOND + built(19) + built(21) + [mov(0, 31), 0xF9800040]    # prfm, a hint
        self.assertEqual([element(o) for o in flow(body)], [0, 1])


def to(number, word=0x94000000):
    """A `BL` to the function `number` after F; with another word, a `B` or a `CBZ`."""
    return number, word


def flow_with(body, *others, end=END, accessors=(), whole=False):
    """The flow of F, whose body can go to the functions `others`; `accessors` are the numbers of those
    that are metadata accessors."""
    items = FRAME + body + end
    entries, at = [], BASE + 4 * len(items)
    for other in others:
        entries.append(at)
        at += 4 * len(other)
    items += [word for other in others for word in other]

    def placed(number, word):
        return lambda pc: word | (((entries[number] - pc) >> 2 & 0x7FFFF) << 5 if word >> 24 == 0xB4
                                  else (entries[number] - pc) >> 2 & 0x3FFFFFF)

    items = [(placed(*item),) if isinstance(item, tuple) and len(item) == 2 else item for item in items]
    image = Words(items)
    image.starts, image.startset = [BASE, *entries], {BASE, *entries}
    image.accessors = {entries[number]: (0,) for number in accessors}
    calls = [BASE + 4 * i for i, item in enumerate(items)
             if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
    one = S.FunctionFlow(image, BASE, calls)
    return [one.outcome(place)[0] if whole else element(one.outcome(place)[0]) for place in calls]


class WhatABodySavesIsNoArgument(unittest.TestCase):
    PUSH = [0xA9BE4FF4, 0xA9017BFD]                          # stp x20, x19, [sp, #-32]!; stp x29, x30, [sp, #16]
    POP = [0xA9417BFD, 0xA8C24FF4, RET]                      # ldp x29, x30, [sp, #16]; ldp x20, x19, [sp], #32
    BLR_X8 = 0xD63F0100

    def flow_into(self, body, *others):
        """F makes its stack dynamic with both elements built, then calls `body`, which is read through."""
        dynamic = [add_imm(9, 31, 0), 0xCB0A0129, add_imm(31, 9, 0)]    # mov x9,sp; sub x9,x9,x10; mov sp,x9
        return flow_with(PAIR + SECOND + built(19) + built(21) + dynamic + [mov(0, 31), to(0)], body, *others)

    def test_a_saved_register_is_no_argument_of_a_blr(self):
        self.assertEqual(self.flow_into(self.PUSH + [self.BLR_X8] + self.POP), [0, 1])

    def test_a_function_called_by_its_address_reads_what_it_reaches(self):
        helper = [ldr(0, 31, 8), 0xF900001F, RET]            # ldr x0, [sp, #8]; str xzr, [x0]
        self.assertNotEqual(self.flow_into(self.PUSH + [to(1)] + self.POP, helper), [0, 1])

    def test_a_cell_that_is_stored_again_is_not_saved(self):
        again = 0xF90007F3                                   # str x19, [sp, #8]
        self.assertNotEqual(self.flow_into(self.PUSH + [again, self.BLR_X8] + self.POP), [0, 1])

    def test_an_outgoing_argument_is_received(self):
        down, store, up = 0xD10043FF, 0xF90003F3, 0x910043FF     # sub sp; str x19, [sp]; add sp
        self.assertNotEqual(self.flow_into([down, store, self.BLR_X8, up, RET]), [0, 1])


class CalleesThatAreNotReadThrough(unittest.TestCase):
    """§8.5 in the slot flow: what such a function of the image writes and does not save is lost."""
    WRITES = [cbz(0, 2), mov(21, 0), RET]                                    # x21, on one of its paths
    SAVES = [0xF81F0FF5, cbz(0, 2), mov(21, 0), 0xF84107F5, RET]             # and str, ldr x21 around it
    STORES = [cbz(0, 2), 0xF9000BE0, RET]                                    # str x0, [sp, #16]
    MOVES = [0xD10083FF, cbz(0, 2), 0xF9000BE0, 0x910083FF, RET]             # with a frame of its own

    def test_a_register_that_it_writes_is_lost(self):
        # Before this rule the second button was stated as element 1, though x21 was another address.
        body = PAIR + SECOND + built(19) + [mov(0, 31), to(0)] + built(21)
        self.assertEqual(flow_with(body, self.WRITES), [0, 'usedByCall'])
        self.assertEqual(flow_with(body, self.WRITES, accessors=[0]), [0, 'usedByCall'])
        self.assertEqual(flow_with(body, [to(1, 0x14000000)], self.WRITES), [0, 'usedByCall'])
        self.assertEqual(flow_with(body, self.SAVES), [0, 1])

    def test_a_register_that_it_reads_is_received(self):
        # Before this rule both buttons were stated as elements, though element 0 was written over through x19.
        body, lost = PAIR + SECOND + built(19) + built(21) + [mov(0, 31), to(0)], ['usedByCall'] * 2
        save, back, skip = 0xF81F0FF3, 0xF84107F3, cbz(0, 2)  # str x19, [sp, #-16]!; ldr x19, [sp], #16
        self.assertEqual(flow_with(body, [skip, STR_ZR_X19, RET]), lost)
        self.assertEqual(flow_with(body, [save, skip, STR_ZR_X19, back, RET]), [0, 1])
        self.assertEqual(flow_with(body, [skip, 0xF9000273, RET]), lost)    # str x19, [x19]
        self.assertEqual(flow_with(body, [skip, 0xF90002D5, RET]), lost)    # str x21, [x22]
        self.assertEqual(flow_with(body, [skip, 0xD61F0260, RET]), lost)    # br x19
        # Four short functions deep, where the last one is no longer read through.
        chain = [[to(n, 0x14000000)] for n in (1, 2, 3)]
        self.assertEqual(flow_with(body, *chain, [STR_ZR_X19, RET]), lost)
        self.assertEqual(flow_with(body, *chain, [save, STR_ZR_X19, back, RET]), [0, 1])
        # In a function that it calls.
        self.assertEqual(flow_with(body, [skip, to(1), RET], [STR_ZR_X19, RET]), lost)
        self.assertEqual(flow_with(body, [save, skip, to(1), back, RET], [STR_ZR_X19, RET]), [0, 1])
        # With the tuple's base in x19 and its metadata in x20: received, not consumed.
        self.assertEqual(flow_with(body, [skip, STR_ZR_X19, mov(9, 20), RET]), lost)

    def test_what_8_11_does_not_hand_over_x19_still_does(self):
        # The callee reads no argument; the code that it calls writes through x19, which holds the only address.
        callee, outlined = [cbz(9, 2), to(1), RET], [STR_ZR_X19, RET]
        words = image_of([cbz(9, 2), ['bl', 1], RET], outlined)
        self.assertEqual(words.receives(BASE), (frozenset(), False))
        body = PAIR + SECOND + built(19) + built(21) + [mov(0, 31), to(0)]
        self.assertEqual(flow_with(body, callee, outlined), ['usedByCall', 'usedByCall'])

    def test_a_register_that_a_function_which_it_calls_writes_is_lost(self):
        body = PAIR + SECOND + built(19) + [mov(0, 31), to(0)] + built(21)
        self.assertEqual(flow_with(body, [cbz(0, 2), to(1), RET], self.WRITES), [0, 'usedByCall'])
        self.assertEqual(flow_with(body, [cbz(0, 2), to(1), RET], self.SAVES), [0, 1])

    def test_a_register_that_a_function_behind_another_branch_replaces_is_lost(self):
        # Before this rule the second button was stated as element 1 in the first two.
        body, lost = PAIR + SECOND + built(19) + [mov(0, 31), to(0)] + built(21), [0, 'usedByCall']
        self.assertEqual(flow_with(body, [cbz(0, 2), RET, to(1, 0x14000000)], [mov(21, 0), RET]), lost)
        self.assertEqual(flow_with(body, [to(1, 0xB4000000), RET], [mov(21, 0), RET]), lost)
        self.assertEqual(flow_with(body, [to(1, 0xB4000000), RET], self.SAVES), [0, 1])

    def test_a_store_through_x29_writes_the_callers_frame(self):
        # Element 1's address is at sp+32, where the call receives it; the callee puts element 0's there.
        body = PAIR + SECOND + [add_imm(29, 31, 0)] + built(19) + [0xF90013F5, mov(0, 31), mov(1, 31), to(0),
                                                                    ldr(23, 31, 0x20)] + built(23)
        store, push, pop = 0xF90013B3, 0xA9BF7BFD, 0xA8C17BFD  # str x19, [x29, #0x20]; stp, ldp of x29 and x30
        self.assertNotIn(1, flow_with(body, [cbz(1, 2), store, RET]))
        self.assertNotIn(1, flow_with(body, [cbz(1, 2), 0xF81F03BF, RET]))    # stur xzr, [x29, #-16]
        self.assertEqual(flow_with(body, [push, cbz(1, 2), store, pop, RET]), ['usedByCall', 1])
        self.assertEqual(flow_with(body, [cbz(1, 2), mov(9, 9), RET]), ['usedByCall', 1])

    def test_a_store_at_sp_without_a_frame_of_its_own_writes_the_callers(self):
        # Before this rule the first button was stated as element 0, though its buffer was written over.
        body = PAIR + SECOND + [buffer(), mov(8, 22), mov(0, 31), bl(BUTTON), mov(0, 31), to(0)] \
            + witness(0x20, 19, 22) + built(21)
        self.assertEqual(flow_with(body, self.STORES), ['usedByCall', 1])
        self.assertEqual(flow_with(body, [to(1, 0x14000000)], self.STORES), ['usedByCall', 1])
        self.assertEqual(flow_with(body, self.MOVES), [0, 1])
        # Two functions that keep x30 in a register, and code that stores above its own push.
        self.assertEqual(flow_with(body, [cbz(0, 2), to(1), RET], self.STORES), ['usedByCall', 1])
        self.assertEqual(flow_with(body, [cbz(0, 2), to(1), RET], self.MOVES), [0, 1])
        push, pop, skip = 0xF81F0FFE, 0xF84107FE, cbz(0, 2)  # str x30, [sp, #-16]!; ldr x30, [sp], #16
        self.assertEqual(flow_with(body, [push, skip, 0xF90013E0, pop, RET]), ['usedByCall', 1])  # str x0, [sp, #32]
        self.assertEqual(flow_with(body, [push, skip, 0xF90007E0, pop, RET]), [0, 1])             # str x0, [sp, #8]


class TheErrorRegister(unittest.TestCase):
    def test_a_zero_in_it_is_not_known_after_a_call(self):
        # The number of elements is in x21 over a call: with 1 the second element is none; a zero is no number.
        for count, expected in ((0, 1), (1, 'notATupleElement'), (2, 1)):
            body = [mov(23, 8), 0xD2800015 | count << 5, bl(OWN), mov(19, 23), mov(1, 21), bl(COUNTED), mov(20, 0)]
            self.assertEqual(flow_with(body + SECOND + built(21)), [expected], count)


class WaysOutOfTheFunction(unittest.TestCase):
    def test_a_conditional_branch_out_of_it_is_an_exit(self):
        # Before this rule the button was stated as the result, though one path leaves without it.
        self.assertEqual(flow_with([to(0, 0xB4000001), bl(BUTTON)], [RET]), ['notATupleElement'])
        self.assertEqual(flow_with([cbz(1, 2), mov(9, 9), bl(BUTTON)], [RET]), ['result'])

    def test_running_on_into_the_next_function_is_an_exit(self):
        self.assertEqual(flow_with([bl(BUTTON), cbz(0, 3)], [RET], end=END + [mov(9, 9)]), ['notATupleElement'])
        # A call at the end does not come back.
        self.assertEqual(flow_with([bl(BUTTON), cbz(0, 3)], [RET], end=END + [bl(OWN)]), ['result'])


class LostAddresses(unittest.TestCase):
    STORE = 0xF90002FF    # str xzr, [x23]

    def test_two_paths_leave_one_of_two_addresses(self):
        # Before this rule both were stated, though each path wrote over one of them.
        body = PAIR + SECOND + built(19) + built(21)
        self.assertEqual(flow_with(body + [cbz(1, 3), mov(23, 19), b(2), mov(23, 21), self.STORE]),
                         ['usedByCall', 'usedByCall'])
        elsewhere = [cbz(1, 3), buffer(23), b(2), add_imm(23, 31, 32), self.STORE]
        self.assertEqual(flow_with(body + elsewhere), [0, 1])

    def test_a_cell_that_a_call_may_have_written_can_still_hold_its_address(self):
        # x22 is stored at sp+72 and points to sp+16, which the button's call is given; x23 is loaded from sp+72.
        # Before this rule the first button was stated, though the store through x23 writes over it.
        body = PAIR + SECOND + [buffer(), 0xF90027F6, mov(8, 22), mov(0, 31), bl(BUTTON), ldr(23, 31, 72),
                                self.STORE] + witness(0x20, 19, 22) + built(21)
        self.assertEqual(flow_with(body), ['usedByCall', 1])
        body.remove(self.STORE)
        self.assertEqual(flow_with(body), [0, 1])

    def test_an_added_amount_leaves_it_in_its_region(self):
        # x23 is lost in the frame; `add x23, x23, x9` does not make the frame unsafe.
        body = PAIR + SECOND + [cbz(1, 3), buffer(23), b(2), add_imm(23, 31, 32), add(23, 23, 9)]
        self.assertEqual(flow_with(body + built(19) + built(21)), [0, 1])

    def test_a_loop_that_moves_an_address_comes_to_an_end(self):
        body = PAIR + SECOND + [buffer(23), add_imm(23, 23, 8), cbz(1, -1)] + built(19) + built(21)
        self.assertEqual(flow_with(body), [0, 1])


class WholeValues(unittest.TestCase):
    def test_a_whole_value_ends_what_lies_inside_it(self):
        # Before this rule the button was stated as element 1 of a pair that is written as a whole after it.
        body = PAIR + SECOND + built(21) + witness(0x28, 19, 24)
        self.assertEqual(flow_with(body), ['writtenOver'])

    def test_the_first_element_does_not_reach_the_second(self):
        image = Words([])
        helper = BASE + 0x800
        pair = [mov(19, 8), 0xD280E001, bl(helper), mov(24, 0), mov(1, 24), mov(2, 24), bl(TUPLE), mov(20, 0)]
        take = witness(0x28, 19, 25)
        for metadata, expected in ((24, 1), (20, 'writtenOver')):    # of the element's type; of the pair's
            take[2] = mov(2, metadata)
            items = FRAME + pair + SECOND + built(21) + take + END
            image = Words(items)
            image.startset, image.starts = {BASE, helper}, [BASE, helper]
            image.words += [0xD503201F] * (0x200 - len(image.words)) + [RET]
            image.kinds, image.texts = {helper: True}, {0x700: ('T', None)}
            place = next(BASE + 4 * i for i, item in enumerate(items)
                         if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i))
            self.assertEqual(element(S.FunctionFlow(image, BASE, [place]).outcome(place)[0]), expected)


class AddressesStoredOutside(unittest.TestCase):
    def test_a_value_that_comes_later_is_reached_too(self):
        # Before this rule the first button was stated: the address of its buffer had been stored before it was made.
        def body(store):
            return PAIR + SECOND + [buffer(), store, mov(8, 22), mov(0, 31), bl(BUTTON), mov(0, 25), bl(OWN)] \
                + witness(0x20, 19, 22) + built(21)

        self.assertEqual(flow_with(body(0xF9000336)), ['usedByCall', 'usedByCall'])    # str x22, [x25]
        self.assertEqual(flow_with(body(0xF90027F6)), [0, 1])                          # str x22, [sp, #72]
        self.assertEqual(flow_with(body(0x3D800336)), [0, 1])                          # str q22, [x25]


class LoadsThatAreNotFollowed(unittest.TestCase):
    def test_an_address_in_a_cell_that_such_a_load_reads(self):
        # stp x19, x21, [sp, #0x100]; a copy to sp+0x200; a call that is given sp+0x200.
        keep, q, stored = 0xA91057F3, 0x3DC043E0, 0x3D8083E0                 # ldr, str q0
        halves = [0xB94103E9, 0xB94107EA, 0xB90203E9, 0xB90207EA]            # w9 and w10
        give = [add_imm(0, 31, 0x200), bl(OWN)]
        body = PAIR + SECOND + built(19) + built(21)
        both = ['usedByCall', 'usedByCall']
        self.assertEqual(flow_with(body + [keep, q, stored] + give), both)
        self.assertEqual(flow_with(body + [keep] + halves + give), both)
        self.assertEqual(flow_with(body + [keep, 0xF94083E9, 0xF90103E9] + give), both)   # x9
        self.assertEqual(flow_with(body + [0x3DC0C3E0, stored] + give), [0, 1])  # q0 from sp+0x300


class UnlistedInitializers(unittest.TestCase):
    def test_a_callee_outside_the_table_is_given_no_value(self):
        # `Button(action:label:)` of views-o under a name that the table does not have
        data = (FIXTURES / 'images' / 'views-o.macho').read_bytes()
        name = b'ButtonV6action5label'
        self.assertEqual(data.count(name), 2)
        changed = data.replace(name, name[:13] + b'N' + name[14:])

        def placed(image):
            return {key: row[key] for row in R.read_image(image)['rows'] if row.get('id') == 153
                    for key in ('slot', 'slotUnknown') if key in row}

        self.assertEqual(placed(data)['slot']['element'], 1)
        self.assertEqual(placed(changed), {'slotUnknown': 'notProven'})


class AReadingThatIsGivenUp(unittest.TestCase):
    """§8.4.2: a body that cannot be followed is a callee on no list, and what was noted while it was
    tried is put back with the state."""

    def flows(self, main, body):
        entry = BASE + 4 * (len(FRAME) + len(main) + 1 + len(END))
        items = FRAME + main + [bl(entry)] + END + body
        image = Words(items)
        image.starts, image.startset = [BASE, entry], {BASE, entry}
        calls = [BASE + 4 * i for i, item in enumerate(items)
                 if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
        first, by_path = S.FunctionFlow(image, BASE, calls), P.PathFlow(image, BASE, calls)
        claims = [by_path.claim(place) for place in calls]
        return [element(first.outcome(place)[0]) for place in calls], [c and c[0]['slot']['element'] for c in claims]

    def test_what_it_lost_is_not_lost(self):
        # The stack is dynamic and unsafe; the body's prologue puts x19 into it, then a branch ends the reading.
        dynamic = [0xCB2863E9, add_imm(31, 9, 0), add_imm(11, 31, 0), 0x8B0A016C]  # sub x9,sp,x8; mov sp,x9
        main = PAIR + SECOND + built(19) + built(21) + dynamic
        push, pop = 0xA9BE4FF4, 0xA8C24FF4    # stp/ldp x20, x19 at [sp, #-32]!
        self.assertEqual(self.flows(main, [push, cbz(0, 2), pop, RET]), ([0, 1], [0, 1]))

    def test_what_it_consumed_is_not_consumed(self):
        # The tuple is a buffer of the frame. The body copies it whole to another place.
        main = [add_imm(19, 31, 64), bl(TUPLE), mov(20, 0)] + SECOND + built(19) + built(21)
        take = [add_imm(0, 31, 128), mov(1, 19), mov(2, 20), ldur(9, 20, -8), ldr(10, 9, 0x20), BLR_X10]
        self.assertEqual(self.flows(main, take + [RET])[0][1], 1)
        first, by_path = self.flows(main, take + [cbz(0, 2), NOP, RET])
        self.assertNotEqual(first[1], 1)
        self.assertEqual(by_path[1], None)


FIRST_TYPE, SECOND_TYPE = 'SwiftUI.Button<SwiftUI.Text>', 'SwiftUI.Button<SwiftUI.Image>'
CONTENT = 'SwiftUI.TupleContent<Pack{%s, %s}>' % (FIRST_TYPE, SECOND_TYPE)
NAMER = 0x9800    # the concrete type helper


class Named(Words):
    """`Words` with a helper that names the metadata: 1 and 2 the elements, 3 the `Optional` of their content."""
    TYPES = {1: FIRST_TYPE, 2: SECOND_TYPE, 3: CONTENT + '?', 4: CONTENT}

    def __init__(self, items):
        super().__init__(items)
        self.startset = {BASE, NAMER}

    def is_mangled_helper(self, target):
        return target == NAMER

    def type_at(self, address):
        name = self.TYPES.get(address)
        return name and (name, None)


def constant(register, value):
    return 0xD2800000 | value << 5 | register


def named(key, register):
    return [constant(1, key), bl(NAMER), mov(register, 0)]


# x19 the result region, x20 the metadata of the pair, x25 of its `Optional`, x26 of the content itself
NAMED_PAIR = [mov(19, 8)] + named(1, 23) + named(2, 24) + named(3, 25) + named(4, 26) \
    + [constant(0, 0), mov(1, 23), mov(2, 24), bl(TUPLE), mov(20, 0)]


def tag(case):
    """storeEnumTagSinglePayload of the content at x19: 0 the payload, 1 `nil`."""
    return [mov(0, 19), constant(1, case), constant(2, 1), mov(3, 26), ldur(9, 26, -8), ldr(10, 9, 0x38), BLR_X10]


TAKE_AS_OPTIONAL = [add_imm(27, 31, 96), mov(0, 27), mov(1, 19), mov(2, 25), ldur(9, 25, -8), ldr(10, 9, 0x20), BLR_X10]


class TheContentMovedIntoAnOptional(unittest.TestCase):
    """The whole tuple's type: also the `Optional` of the `TupleContent`, whose payload is at offset 0."""

    def flows(self, body):
        items = FRAME + body + END
        calls = [BASE + 4 * i for i, item in enumerate(items)
                 if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
        with unittest.mock.patch.object(S.FunctionFlow, 'not_read_through', lambda *arguments: None):
            first, by_path = S.FunctionFlow(Named(items), BASE, calls), P.PathFlow(Named(items), BASE, calls)
        claims = [by_path.claim(place) for place in calls]
        return ([element(first.outcome(place)[0]) for place in calls],
                [c and (c[0]['slot']['element'], c[0]['slot'].get('conditional', False)) for c in claims])

    def test_one_question_mark_of_the_content_only(self):
        names = ('(%s, %s)' % (FIRST_TYPE, SECOND_TYPE))
        tuple_ = ('meta', ('type', names), 'tupleCall', 0, names, (FIRST_TYPE, SECOND_TYPE), 2)

        def whole(text):
            return S.whole_tuple(tuple_, ('meta', ('type', text), 'mangledName', 0, text, None, None))

        self.assertTrue(whole(CONTENT + '?'))
        for other in (CONTENT + '??', 'SwiftUI.TupleView<%s>?' % names, names + '?', 'SwiftUI.Group<%s>?' % CONTENT):
            self.assertFalse(whole(other), other)

    def test_a_take_under_the_optional_places_the_elements(self):
        body = NAMED_PAIR + SECOND + built(19) + built(21) + TAKE_AS_OPTIONAL
        self.assertEqual(self.flows(body), ([0, 1], [(0, False), (1, False)]))

    def test_nil_stored_before_the_take(self):
        body = NAMED_PAIR + SECOND + built(19) + built(21) + tag(1) + TAKE_AS_OPTIONAL
        self.assertEqual(self.flows(body)[1], [None, None])

    def test_the_arm_that_stores_nil(self):
        made = SECOND + built(19) + built(21) + tag(0)
        body = NAMED_PAIR + either(made, tag(1)) + TAKE_AS_OPTIONAL
        self.assertEqual(self.flows(body)[1], [(0, True), (1, True)])


def image_of(*functions):
    """Several hand-written functions; `['bl' or 'b', n]` goes to the function `n`."""
    starts, at = [], BASE
    for body in functions:
        starts.append(at)
        at += 4 * len(body)
    items = []
    for body in functions:
        for one in body:
            if isinstance(one, list):
                word, target = 0x94000000 if one[0] == 'bl' else 0x14000000, starts[one[1]]
                one = (lambda pc, word=word, target=target: word | (target - pc) >> 2 & 0x3FFFFFF,)
            items.append(one)
    words = Words(items)
    words.starts, words.startset = starts, set(starts)
    return words


def buttons(items, words=None):
    calls = [BASE + 4 * i for i, item in enumerate(items)
             if isinstance(item, tuple) and item[0](BASE + 4 * i) == bl(BUTTON)[0](BASE + 4 * i)]
    one = S.FunctionFlow(words or Words(items), BASE, calls)
    return [element(one.outcome(place)[0]) for place in calls]


class NothingIsForgottenAboutACall(unittest.TestCase):
    """Each with words that were read wrongly and words beside them that were not."""
    BLR_X9, DOWN, UP = 0xD63F0120, 0xD10043FF, 0x910043FF    # blr x9 ; sub, add sp, sp, #16
    SP9 = 0x910003E9                                          # mov x9, sp

    def received(self, *functions, at=0):
        image = image_of(*functions)
        return image.receives(image.starts[at])

    def test_a_call_that_is_read_through_speaks_for_itself_only(self):
        # The second body is not read through, whatever the body in it was: its result does not come back.
        given = (PAIR + SECOND + [buffer(), mov(8, 22), mov(0, 31), bl(BUTTON), mov(0, 22), to(0), 0xF900001F]
                 + witness(0x20, 19, 22) + built(21))                               # str xzr, [x0]
        plain = flow_with(given, [cbz(9, 1), to(1), RET], [RET])
        self.assertEqual(flow_with(given, [to(1), cbz(9, 1), RET], [RET]), plain)

    def test_a_write_back_keeps_the_address(self):
        frame = [self.DOWN, self.SP9]
        tail = [ldr(0, 9, 0), 0xF9000001, self.UP, RET]                             # str x1, [x0]
        past, before, inside = 0xF842052A, 0xF8410D2A, 0xF840852A   # ldr x10, [x9], #32 ; [x9, #16]! ; [x9], #8
        self.assertTrue(self.received(frame + [past] + tail)[1])
        self.assertTrue(self.received(frame + [before] + tail)[1])
        self.assertFalse(self.received(frame + [inside] + tail)[1])

    def test_a_helper_without_a_frame_reads_past_the_frame_of_its_caller(self):
        # G makes 16 bytes and calls H, which loads at sp + 24, the second cell above G's entry, or sp + 8.
        caller = [self.DOWN, ['bl', 1], self.UP, cbz(9, 1), RET]
        past, own = ([ldr(0, 31, at), 0xF900001F, cbz(9, 1), RET] for at in (24, 8))
        self.assertEqual(self.received(caller, past)[1], 16)
        self.assertEqual(self.received(caller, own)[1], 0)
        self.assertEqual(self.received(caller, past, at=1)[1], 32)
        # F has the address of element 0 in its second cell.
        body = (PAIR + SECOND + [buffer(), mov(8, 22), mov(0, 31), bl(BUTTON), 0xF90007F6, mov(0, 31), to(0)]
                + witness(0x20, 19, 22) + built(21))                               # str x22, [sp, #8]
        for load, expected in ((ldr(0, 31, 24), 'usedByCall'), (ldr(0, 31, 8), 0)):
            callee = [self.DOWN, to(1), self.UP, cbz(9, 1), RET]
            helper = [load, 0xF900001F, cbz(9, 1), RET]
            self.assertEqual(flow_with(body, callee, helper)[0], expected)

    def test_a_word_that_is_not_modelled_ends_its_path(self):
        # The word 0x04000000 after x0 is written: x0 is not received, x1 is, and so is every cell.
        found = self.received([mov(0, 31), 0x04000000, RET])
        self.assertNotIn(0, found[0])
        self.assertIn(1, found[0])
        self.assertTrue(found[1])

    # msr tpidr_el0, x0 ; scvtf and ucvtf with one fraction bit, from x0 and w0, to d0, s0 and h0
    INTO_ELSEWHERE = (0xD51BD040, 0x9E42FC00, 0x9E43FC00, 0x1E42FC00, 0x1E43FC00, 0x9E02FC00, 0x1E03FC00, 0x9EC2FC00,
                      0x1EC3FC00)

    def test_a_register_that_goes_into_a_system_or_a_vector_register_is_read(self):
        for word in self.INTO_ELSEWHERE:
            self.assertEqual(self.received([word, RET]), (frozenset({0}), 0), hex(word))
            self.assertEqual(self.received([mov(0, 1), word, RET]), (frozenset({1}), 0), hex(word))
            self.assertEqual(self.received([mov(0, 31), word, RET])[0], frozenset(), hex(word))
            # add x0, sp, #0: an address of the frame is given away with the cells.
            self.assertTrue(self.received([0x910003E0, word, RET])[1], hex(word))
        # mrs x0, tpidr_el0 ; fcvtzs x0, d0, #1 ; msr tpidr_el0, xzr ; cbz x0 read none.
        for word in (0xD53BD040, 0x9E58FC00, 0xD51BD05F, cbz(0, 1)):
            self.assertEqual(self.received([word, RET]), (frozenset(), 0))

    def test_an_address_that_goes_into_a_system_or_a_vector_register_makes_its_region_unsafe(self):
        for word in self.INTO_ELSEWHERE:
            word |= 21 if word >> 20 == 0xD51 else 21 << 5
            body = PAIR + SECOND + built(19) + built(21) + [word]
            self.assertEqual([element(o) for o in flow(body)], ['usedByCall', 'usedByCall'], hex(word))

    def test_a_64_bit_store_release_is_a_store(self):
        # stlr x0, [x19] reads both and the walk goes on; the 32-bit form ends the path.
        stlr, narrow = 0xC89FFE60, 0x889FFE60
        self.assertEqual(self.received([mov(19, 31), stlr, RET]), (frozenset({0}), 0))
        found = self.received([mov(19, 31), narrow, RET])
        self.assertIn(1, found[0])
        self.assertTrue(found[1])

    def test_a_call_leaves_no_known_distance_from_sp(self):
        # H can give back x0 moved: what is then loaded through it is not known to be a cell of the body.
        def body(register):
            return [self.DOWN, add_imm(register, 31, 8), ['bl', 1], ldr(1, register, 0), 0xF900003F, self.UP, RET]

        for h in ([add_imm(0, 0, 8), RET], [mov(9, 10), RET]):
            self.assertTrue(self.received(body(0), h)[1])
            self.assertFalse(self.received(body(19), h)[1])

    def test_unlike_addresses_of_the_frame_are_one_that_is_not_known(self):
        # Two branches reach one place, with x9 = sp from one and sp + 8 from the other.
        ways = [self.DOWN, cbz(11, 3), add_imm(9, 31, 0), b(3), add_imm(9, 31, 8), b(1)]
        self.assertFalse(self.received([self.DOWN, self.SP9, ldr(0, 9, 0), self.UP, RET])[1])
        self.assertTrue(self.received(ways + [ldr(0, 9, 0), self.UP, RET])[1])
        self.assertFalse(self.received(ways + [mov(9, 10), self.UP, RET])[1])

    def test_a_saved_x20_that_a_helper_can_read_is_read(self):
        body = [self.DOWN, 0xF90007F4, ['bl', 1], self.UP, RET]                      # str x20, [sp, #8]
        self.assertIn(20, self.received(body, [ldr(0, 31, 8), RET])[0])
        self.assertNotIn(20, self.received(body, [mov(9, 10), RET])[0])

    def test_running_past_the_last_word(self):
        self.assertIn(0, self.received([mov(9, 10)], [RET])[0])
        self.assertIn(0, self.received([['bl', 1]], [RET])[0])
        self.assertIn(0, self.received([cbz(9, 0)], [RET])[0])
        self.assertEqual(self.received([mov(9, 10), RET], [RET]), (frozenset(), False))

    def test_every_function_is_read_to_the_least_fixpoint(self):
        # Eight calls in each of nine functions: every depth of them is read, and each function a few times.
        chain = [[['bl', n + 1]] * 8 + [RET] for n in range(12)]
        self.assertEqual(self.received(*chain, [RET])[0], frozenset())
        self.assertEqual(self.received(*chain, [ldr(0, 3, 0), RET])[0], {3})
        # Two that call each other, asked for in either order.
        pair = [['bl', 1], RET], [cbz(9, 2), ['bl', 0], ldr(8, 3, 0), RET]
        image = image_of(*pair)
        later, first = image.receives(image.starts[1]), image.receives(image.starts[0])
        self.assertEqual((first, later), (self.received(*pair), self.received(*pair, at=1)))
        self.assertEqual(first[0], {3})

    def test_the_register_that_a_test_reads_is_not_received(self):
        self.assertNotIn(0, self.received([cbz(0, 1), RET])[0])
        self.assertIn(0, self.received([ldr(8, 0, 0), RET])[0])

    def test_a_call_inside_a_body_gets_what_stands_in_its_registers(self):
        # The body reads no x0 of its caller, and hands the result's address to a callee that is not known.
        body = [mov(19, 8), bl(BUTTON), to(0)]
        self.assertEqual(flow_with(body, [mov(0, 19), self.BLR_X9, RET]), ['usedByCall'])
        self.assertEqual(flow_with(body, [mov(0, 31), self.BLR_X9, RET]), ['result'])

    def test_a_body_that_is_not_read_through_has_consumed_nothing(self):
        body = PAIR + [buffer(), ldrsw(9, 20, 0x30), add(21, 22, 9), mov(8, 22), bl(BUTTON), mov(0, 22), mov(1, 20),
                       to(0)]
        self.assertEqual(flow_with(body, [bl(FOREIGN), RET]), [0])
        self.assertEqual(flow_with(body, [bl(FOREIGN), cbz(0, 1), RET]), ['usedByCall'])

    def test_a_write_covers_the_element_bases_in_its_bytes(self):
        before, after = 0xF81FC2BF, 0xF80042BF            # stur xzr, [x21, #-4] ; [x21, #4]
        body = PAIR + SECOND + built(19)
        self.assertEqual(flow_with(body + [after] + built(21)), [0, 1])
        self.assertNotEqual(flow_with(body + [before] + built(21)), [0, 1])

    def test_sums_of_constants_wrap(self):
        movn = 0x92800002                                 # movn x2, #0
        for added, expected in ((1, [0, 1]), (9, ['writtenOver', 1])):
            body = (PAIR + SECOND + [buffer(), mov(8, 22), mov(0, 31), bl(BUTTON), mov(0, 22), mov(1, 31), movn,
                                     add_imm(2, 2, added), bl(MEMSET)] + witness(0x20, 19, 22) + built(21))
            self.assertEqual(flow_with(body), expected, added)

    def test_a_sized_write_goes_over_what_is_held(self):
        body = PAIR + [add_imm(0, 31, 16), mov(1, 31), 0xD2AFFFE2, bl(MEMSET)]    # movz x2, #0x7fff, lsl #16
        self.assertEqual(flow_with(body), [])

    def test_an_accessor_gives_no_element_names(self):
        body = ([mov(19, 8), to(0), mov(23, 0), to(1), mov(2, 0), mov(1, 23), bl(TUPLE), mov(20, 0)]
                + SECOND + built(19) + built(21))
        found = flow_with(body, [RET], [RET], accessors=[0, 1], whole=True)
        self.assertEqual([o['slot']['element'] for o in found], [0, 1])
        for row in found:
            self.assertNotIn('type', row['slot']['tuple'])
            self.assertNotIn('elementType', row['slot'])


class WhatACallReads(unittest.TestCase):
    """§8.11, each with words that hand a register or the stack cells over and words that do not."""
    SAVE_20, LOAD_20 = 0xA9BF4FF4, 0xA8C14FF4          # stp x20, x19, [sp, #-16]! ; ldp
    SAVE, LOAD, SET_FP = 0xA9BF7BFD, 0xA8C17BFD, 0x910003FD
    DOWN, UP, STR_20 = 0xD10083FF, 0x910083FF, 0xF90003F4     # sub, add sp ; str x20, [sp]
    READS_20 = [ldr(0, 20, 0), RET]

    def received(self, *functions):
        return image_of(*functions).receives(BASE)

    def test_x20_saved_used_and_restored_is_still_the_incoming_one(self):
        body = [self.SAVE_20, self.SAVE, mov(20, 0), ['bl', 1], self.LOAD, self.LOAD_20, ['b', 2]]
        self.assertIn(20, self.received(body, [RET], self.READS_20)[0])

    def test_a_saved_x20_that_does_not_come_back_is_read(self):
        one_path = [self.DOWN, cbz(0, 2), self.STR_20, mov(20, 0), ldr(20, 31, 0), self.UP, ['b', 1]]
        stored_over = [self.DOWN, self.STR_20, 0xF90003E1, mov(20, 0), ldr(20, 31, 0), self.UP, ['b', 1]]
        kept = [self.DOWN, self.STR_20, mov(20, 1), mov(20, 0), ldr(20, 31, 0), self.UP, RET]
        self.assertIn(20, self.received(one_path, self.READS_20)[0])
        self.assertIn(20, self.received(stored_over, self.READS_20)[0])
        self.assertNotIn(20, self.received(kept, self.READS_20)[0])

    def test_a_call_writes_no_argument(self):
        body = [self.SAVE, ['bl', 1], self.LOAD, ['b', 2]]
        self.assertIn(0, self.received(body, [RET], [ldr(1, 0, 0), RET])[0])

    def test_ways_to_the_stack_cells(self):
        above = [self.SAVE, self.SET_FP, ldr(8, 29, 16), self.LOAD, RET]
        handed_on = [self.DOWN, 0x910083E8, 0xD63F0120, self.UP, RET]                   # add x8, sp, #32 ; blr
        spilled = [0x910003E8, 0xF81F0FE8, ldr(9, 31, 0), ldr(10, 9, 0), 0x910043FF, RET]
        moved = [self.SAVE, self.SET_FP, 0xCB2963FF, ldr(8, 31, 0), 0x910003BF, self.LOAD, RET]  # sub sp, sp, x9
        indexed = [0x8B2A63E9, ldr(0, 9, 0), RET]                                       # add x9, sp, x10
        for body in (above, handed_on, spilled, moved, indexed):
            self.assertTrue(self.received(body)[1], body)
        self.assertFalse(self.received([self.DOWN, ldr(8, 31, 0), self.UP, RET])[1])

    def test_an_address_that_is_not_received_can_come_back(self):
        main = FRAME + PAIR + SECOND + built(19) + built(21) \
            + [mov(0, 21), ['bl', 1], (lambda pc: 0x94000000 | (BASE + 0x40000 - pc) >> 2 & 0x3FFFFFF,)] + END
        words = image_of(main, [cbz(1, 1), RET])          # `pass(p) -> p`, not read through
        self.assertEqual(buttons(main, words), ['usedByCall', 'usedByCall'])

    def test_a_bound_slot_counts_only_where_nothing_writes_after_binding(self):
        for segment, want in ((b'__DATA', None), (b'__DATA_CONST', '_f'), (b'__AUTH_CONST', '_f')):
            where = types.SimpleNamespace(segment_of=lambda a, n, name=segment: types.SimpleNamespace(name=name))
            image = types.SimpleNamespace(code=types.SimpleNamespace(bound_symbol=lambda slot: '_f', image=where))
            self.assertEqual(S.Image.imported(image, 0x1000), want, segment)

    def test_a_jump_through_a_register_before_the_frame_is_no_tail_call(self):
        early = image_of([ldr(8, 0, 0), 0xD61F0100, self.SAVE, ['bl', 1], self.LOAD, 0xD61F0100], [RET])
        tail = image_of([self.SAVE, ['bl', 1], ldr(8, 0, 0), self.LOAD, 0xD61F0100], [RET])
        self.assertFalse(S.proven_function(early.words, BASE, 0, 6, [])[0])
        self.assertTrue(S.proven_function(tail.words, BASE, 0, 5, [])[0])


class WhatIsWritten(unittest.TestCase):
    """§8.10: how far a copy of bytes writes, which type takes a tuple whole, and what leaves a result."""

    def test_bzero_of_a_known_length_reaches_the_next_element(self):
        zero = BASE + 0x50000
        with unittest.mock.patch.dict(NAMES, {zero: 'bzero'}):
            body = PAIR + SECOND + built(19) + built(21)
            cleared = FRAME + body + [mov(0, 19), 0xD2800401, bl(zero)] + END          # mov x1, #32
            self.assertTrue(all(isinstance(one, str) for one in buttons(cleared)))
            self.assertEqual(buttons(FRAME + body + END), [0, 1])

    def test_tuple_content_of_the_elements_in_order_takes_the_tuple(self):
        pair = ('meta', ('type', '(A, B)'), 'mangledName', BASE, '(A, B)', ('A', 'B'), 2)
        for listed, consumed in (('A, B', 2), ('B, A', 0), ('A', 0)):
            one = S.FunctionFlow(image_of([RET]), BASE, [])
            state, base = one.entry(), S.address('frame', -64)
            state.tuples[base] = pair
            state.live = {base: (1, (), 0), S.address('frame', -64, ((pair[1], 0x30),)): (2, (), 0)}
            moved = ('meta', ('type', 'x'), 'mangledName', BASE, 'SwiftUI.TupleContent<Pack{%s}>' % listed, None, None)
            state.regs.update({0: S.address('frame', -128), 1: base, 2: moved, 9: ('witness', moved, 0x20)})
            one.consumed.clear()
            one.indirect(state, 9)
            self.assertEqual(sum(len(points) for points in one.consumed.values()), consumed, listed)

    def test_a_store_into_the_modifier_beside_the_value_leaves_the_result_clean(self):
        words = image_of([bl(BUTTON), RET])
        for content, dirty in (('SwiftUI.Button<SwiftUI.Text>', False), ('SwiftUI.Text', True)):
            one = S.FunctionFlow(words, BASE, [])
            state = one.entry()
            state.live[S.address('res')] = (BASE, (), BASE)
            kind = ('type', 'SwiftUI.ModifiedContent<%s, SwiftUI._PaddingLayout>' % content)
            one.write(state, S.address('res', 0, ((kind, 0x24),)))
            self.assertEqual(state.dirty, dirty, content)


class TheResultRegionAtThePlacesOwnCall(unittest.TestCase):
    def test_only_its_own_write_at_offset_0_leaves_it_clean(self):
        def stated(*before):
            return 'result' in flow([*before, bl(BUTTON)])[0]

        self.assertTrue(stated())
        self.assertTrue(stated(0xF900011F))                    # str xzr, [x8]: an earlier write
        self.assertFalse(stated(mov(0, 8)))                    # the region in x0 too
        self.assertFalse(stated(0xF90003E8))                   # str x8, [sp]
        self.assertFalse(stated(0xF900011F, mov(0, 8)))


class Fixtures(unittest.TestCase):
    """Where a slot is stated, the element index and the shared instances agree with the source."""

    def test_truth(self):
        checked = 0
        for image in sorted([*(FIXTURES / 'images').glob('slots-*.macho'), *(FIXTURES / 'images').glob('orchard-*.macho')]):
            rows = R.read_image(image.read_bytes())['rows']
            truth = json.loads((FIXTURES / 'truth' / (image.stem + '.json')).read_text())
            groups = [(view['type'], group) for view in truth['views'] for group in view.get('groups', [])]
            titles = {row['parent']: row['value'] for row in rows if row['kind'] == 'literal' and 'parent' in row}
            shared: dict = {}
            for row in rows:
                slot, title = row.get('slot'), titles.get(row['id'])
                if not slot:
                    continue
                function = int(slot['function'], 16)
                hits = set()
                for view, group in groups:
                    for one in group['elements']:
                        if title not in (one.get('literals') or ()) or not group['function'] \
                                or int(group['function'], 16) != function:
                            continue
                        path, index = group['group'], one['index']
                        # §8.12: the only child of an `if` is placed as the `if` in the block around it
                        parts = path.split('/')
                        if slot.get('conditional') and slot['elementType'].startswith(
                                ('SwiftUI._ConditionalContent<', 'Swift.Optional<')) \
                                and parts[-1] in ('then', 'else') and len(group['elements']) == 1:
                            path, index = '/'.join(parts[:-2]), int(parts[-2])
                        hits.add((view, path, index))
                if not hits:
                    continue
                checked += 1
                with self.subTest(image=image.stem, title=title):
                    self.assertIn(slot['element'], {index for _, _, index in hits})
                for instance in slot['instance']:
                    shared.setdefault((function, slot['tuple']['metadata'], instance), []).append(
                        {(view, group) for view, group, _ in hits})
            for key, found in shared.items():
                with self.subTest(image=image.stem, instance=key):
                    self.assertTrue(set.intersection(*found))
        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()
