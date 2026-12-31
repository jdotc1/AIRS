"""§8.10 of the view tree contract: the slot flow, on hand-written words and on the compiled fixtures."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'src')]

import swift_view_trees_reference as R
import swift_view_trees_slots as S

FIXTURES = ROOT / 'fixtures' / 'swift-view-trees'
BASE = 0x1000
BUTTON, TUPLE, OWN, MODIFIER, KEY = 0x9000, 0x9100, 0x9200, 0x9300, 0x9400
NAMES = {BUTTON: '$s7SwiftUI6ButtonVfC', TUPLE: 'swift_getTupleTypeMetadata2',
         MODIFIER: '$s7SwiftUI4ViewPAAE5modelyQrF',
         KEY: '$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC'}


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


class UnlistedInitializers(unittest.TestCase):
    def test_a_callee_outside_the_table_is_given_no_value(self):
        # `Button(action:label:)` of views-o under a name that the table does not have
        data = (FIXTURES / 'images' / 'views-o.macho').read_bytes()
        name = b'ButtonV6action5label'
        self.assertEqual(data.count(name), 2)
        changed = data.replace(name, name[:13] + b'N' + name[14:])

        def placed(image):
            return {key: row[key] for row in R.read_image(image, True)['rows'] if row.get('id') == 153
                    for key in ('slot', 'slotUnknown') if key in row}

        self.assertEqual(placed(data)['slot']['element'], 1)
        self.assertEqual(placed(changed), {'slotUnknown': 'notProven'})


class Fixtures(unittest.TestCase):
    """Where a slot is stated, the element index and the shared instances agree with the source."""

    def test_truth(self):
        checked = 0
        for image in sorted((FIXTURES / 'images').glob('slots-*.macho')):
            rows = R.read_image(image.read_bytes(), True)['rows']
            truth = json.loads((FIXTURES / 'truth' / (image.stem + '.json')).read_text())
            groups = [(view['type'], group) for view in truth['views'] for group in view.get('groups', [])]
            titles = {row['parent']: row['value'] for row in rows if row['kind'] == 'literal' and 'parent' in row}
            shared: dict = {}
            for row in rows:
                slot, title = row.get('slot'), titles.get(row['id'])
                if not slot:
                    continue
                function = int(slot['function'], 16)
                hits = {(view, group['group'], one['index']) for view, group in groups for one in group['elements']
                        if title in (one.get('literals') or ()) and group['function']
                        and int(group['function'], 16) == function}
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
