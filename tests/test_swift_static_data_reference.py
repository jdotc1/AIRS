"""The reference reader of the static data: committed documents, accounting and the flow rules.

The compiler's truth and the hand-made cases check the values; no external tools are needed here.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-static-data'
spec = importlib.util.spec_from_file_location('swift_static_data_under_test',
                                              ROOT / 'scripts/swift_static_data_reference.py')
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

IMAGES = {path.stem: path.read_bytes() for path in sorted((FIXTURES / 'images').glob('*.macho'))}
# The compiler's images are those of the manifest; their documents are committed.
COMPILED = [entry['name'] for entry in json.loads((FIXTURES / 'manifest.json').read_text())['images']]
READ = {}


def read(name):
    """(the reader, its document) for one image."""
    if name not in READ:
        reader = R.Reader(IMAGES[name])
        READ[name] = reader, reader.document()
    return READ[name]


class FixtureTests(unittest.TestCase):
    def test_committed_documents(self):
        for name in COMPILED:
            with self.subTest(name):
                committed = (FIXTURES / 'expected' / (name + '.json')).read_bytes()
                self.assertEqual(R.canonical(read(name)[1]), committed)

    def test_accounting(self):
        for name in IMAGES:
            with self.subTest(name):
                reader, document = read(name)
                counts, records = document['counts'], document['records']
                proven = [r for r in records if r['state'] == 'proven']
                for state, key in (('proven', 'kind'), ('unknown', 'reason')):
                    found = {}
                    for record in records:
                        if record['state'] == state:
                            found[record[key]] = found.get(record[key], 0) + 1
                    self.assertEqual(counts[state], found)
                self.assertEqual(counts['references'], len(document['references']))
                self.assertEqual(counts['unclaimed'], len(document['unclaimed']))
                spans = [(int(r['address'], 16), int(r['end'], 16)) for r in proven]
                texts = [span for span in spans if reader.in_strings(span[0])]  # string literals
                self.assertEqual(texts, [(int(r['address'], 16), int(r['end'], 16)) for r in proven
                                         if r['kind'] == 'stringLiteral'])
                slots = [span for span in spans if reader.reference_place(span[0]) is not None]  # §5.16
                self.assertEqual(slots, [(int(r['address'], 16), int(r['end'], 16)) for r in proven
                                         if r['kind'] in ('selectorReference', 'classReference', 'protocolReference')])
                in_code = [span for span in spans
                           if reader.place(span[0]) is None and span not in texts + slots]  # jump tables
                self.assertEqual(in_code, [(int(r['address'], 16), int(r['end'], 16)) for r in proven
                                           if r['section'] == '__TEXT,__text' and r['kind'] == 'jumpTable'])
                gaps = [(int(r['address'], 16), int(r['end'], 16)) for r in document['unclaimed']]
                self.assertEqual(counts['unclaimedBytes'], sum(end - start for start, end in gaps))
                covered = sorted([span for span in spans if span not in in_code + texts + slots] + gaps)
                for place in reader.ordered:
                    inside = [(start, end) for start, end in covered if place.address <= start < place.end]
                    position = place.address
                    for start, end in inside:
                        self.assertEqual(start, position)
                        position = end
                    self.assertEqual(position, place.end)
                    covered = [span for span in covered if span not in inside]
                self.assertEqual(covered, [])
                starts = {int(r['address'], 16) for r in records}
                outside = 0
                for address in reader.uses:
                    if reader.in_strings(address):  # §2: only the start of a row of the strings is not elsewhere
                        outside += address not in starts
                    elif reader.reference_place(address) is not None:  # §2: in `__got` only a record has a row
                        outside += (reader.reference_place(address).name == b'__got'
                                    and not any(start <= address < end for start, end in slots))
                    elif reader.place(address) is None:
                        outside += not any(s <= address < e for s, e in in_code)
                    else:
                        self.assertTrue(address in starts or any(s <= address < e for s, e in spans))
                self.assertEqual(sum(document['elsewhere'].values()), outside)

    def test_symbols_are_not_read(self):
        """Symbol, string and indirect symbol tables can hold anything without changing a value."""
        tables = 0
        for name, image in IMAGES.items():
            data, at = bytearray(image), 32
            for _ in range(struct.unpack_from('<I', data, 16)[0]):
                command, size = struct.unpack_from('<II', data, at)
                if command == 2:
                    symbols, count, strings, length = struct.unpack_from('<IIII', data, at + 8)
                    data[symbols:symbols + 16 * count] = b'\xa5' * (16 * count)
                    data[strings:strings + length] = b'Z' * length
                    tables += count
                if command == 0xB:
                    start, count = struct.unpack_from('<II', data, at + 56)
                    data[start:start + 4 * count] = b'\x5a' * (4 * count)
                at += size
            with self.subTest(name):
                before, after = dict(read(name)[1]), R.read_static_data(bytes(data))
                after['image'] = dict(after['image'], sha256=before['image']['sha256'])
                self.assertEqual(after, before)
        self.assertGreater(tables, 0)

    def test_lines_hold_the_document(self):
        for name in IMAGES:
            with self.subTest(name):
                document = read(name)[1]
                head, *rest = [json.loads(line) for line in R.lines(document).splitlines()]
                self.assertEqual(head.pop('table'), 'image')
                rebuilt = dict(head, records=[], references=[], unclaimed=[])
                key = {'record': 'records', 'reference': 'references', 'range': 'unclaimed',
                       'importedLayout': 'importedLayouts'}
                for row in rest:
                    table = row.pop('table')
                    self.assertEqual(row.pop('image', None), document['image'].get('uuid'))
                    rebuilt.setdefault(key[table], []).append(row)
                self.assertEqual(rebuilt, document)

    def test_command_line(self):
        output, errors = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        path = str(FIXTURES / 'images/closures-o.macho')
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = R.main([path, '--lines'])
        output.flush()
        self.assertEqual((code, errors.getvalue()), (0, ''))
        self.assertEqual(output.buffer.getvalue(), R.lines(read('closures-o')[1]))


# Words, assembled by hand.
BASE, STUB, DATA = 0x1000, 0x9000, 0x1000
RET = 0xD65F03C0
ADRP_X0, ADRP_X1 = 0x90000000, 0x90000001


def add(rd, rn, value):
    return 0x91000000 | value << 10 | rn << 5 | rd


def move(rd, rm):
    return 0xAA0003E0 | rm << 16 | rd


def branch(word_at, target, link=True):
    return (0x94000000 if link else 0x14000000) | ((target - (BASE + 4 * word_at)) >> 2 & 0x3FFFFFF)


def store(rt, rn, offset=0):
    return 0xF9000000 | offset // 8 << 10 | rn << 5 | rt


def load(rt, rn, offset=0):
    return 0xF9400000 | offset // 8 << 10 | rn << 5 | rt


def flow(words, starts=(0,), symbol=None):
    return R.Flow(BASE, words, [BASE + 4 * s for s in starts],
                  symbol_of=lambda target: symbol if target == STUB else None)


def used(words, **more):
    return flow(words, **more).facts()[0]


class FlowTests(unittest.TestCase):
    def test_a_lookup_function_gives_its_role_to_its_caller(self):
        words = [ADRP_X0, add(0, 0, 0x100), ADRP_X1, add(1, 1, 0x200), 0, RET]
        first = len(words)
        words[4] = branch(4, BASE + 4 * first)
        words += [0xA9BE7BFD, 0xA9014FF4, move(19, 0), load(8, 1), 0x8B28C020, 0x9360FD01,
                  0, store(0, 19), 0xA9414FF4, 0xA8C27BFD, RET]
        words[first + 6] = branch(first + 6, STUB)
        _, roles, lookups, _ = flow(words, (0, first), 'swift_getTypeByMangledNameInContext2').facts()
        self.assertEqual(roles, {BASE + 4 * first: {(0, 1)}})
        self.assertEqual(lookups, {(DATA + 0x100, DATA + 0x200): {BASE + 16}})

    def test_formed_moved_and_accessed(self):
        words = [ADRP_X0, add(0, 0, 8), add(2, 0, 8), load(3, 2, 16), RET]
        self.assertEqual(used(words), {(DATA + 8, 'formed', BASE + 4, 0), (DATA + 16, 'moved', BASE + 8, 2),
                                       (DATA + 32, 'accessed', BASE + 12, 2)})

    def test_a_slot_that_is_overwritten(self):
        kept = [ADRP_X0, store(0, 31), load(1, 31), load(2, 1), RET]
        self.assertIn((DATA, 'accessed', BASE + 12, 1), used(kept))
        lost = [ADRP_X0, store(0, 31), store(9, 31), load(1, 31), load(2, 1), RET]
        self.assertNotIn((DATA, 'accessed', BASE + 16, 1), used(lost))

    def test_a_call_keeps_saved_registers_that_the_callee_leaves(self):
        for callee, kept in (([RET], True), ([move(19, 0), RET], False),
                             ([store(19, 31), move(19, 0), RET], True)):
            # Too many words for the flow to go through.
            body = [0xD503201F] * 16 + callee
            words = [ADRP_X0, move(19, 0), 0, load(1, 19), RET] + body
            words[2] = branch(2, BASE + 20)
            found = used(words, starts=(0, 5))
            self.assertEqual((DATA, 'accessed', BASE + 12, 19) in found, kept, callee)

    def test_a_call_loses_what_the_functions_lose_that_the_callee_ends_into(self):
        long, skip, refused = [0xD503201F] * 16, 0xB4000040, 0xFFFFFFFF  # CBZ x0 over one word
        keeps = [ADRP_X0, move(19, 0), 0, load(1, 19), RET], 19
        stores = [ADRP_X0, store(0, 31, 16), 0, load(2, 31, 16), load(1, 2), RET], 2
        for (main, base), first, last, kept in (
                (keeps, long, [move(19, 0), RET], False), (keeps, long, [move(21, 0), RET], True),
                (keeps, long, [store(19, 31), move(19, 0), RET], True),
                # An epilogue that functions share loads back what the first one stored, and nothing else.
                (keeps, [store(19, 31)] + long, [load(19, 31), RET], True), (keeps, long, [load(19, 31), RET], False),
                (keeps, [store(19, 31)] + long, [move(19, 0), RET], False),
                (stores, long, [store(0, 31, 16), RET], False),
                (stores, long, [0xD10083FF, store(0, 31, 16), 0x910083FF, RET], True),
                # Behind a function with another branch a word counts that is no load from the frame.
                (keeps, [skip, 0xD503201F], [move(19, 0), RET], False), (keeps, [skip, 0xD503201F], [load(19, 31), RET], True),
                (keeps, [skip, 0xD503201F], [store(19, 31), move(19, 0), RET], True),
                (keeps, [skip, 0xD503201F], [refused, RET], False)):
            second = len(main) + len(first) + 1
            words = main + first + [0] + long + last
            words[2], words[second - 1] = branch(2, BASE + 4 * len(main)), branch(second - 1, BASE + 4 * second, False)
            found = used(words, starts=(0, len(main), second))
            self.assertEqual((DATA, 'accessed', BASE + 4 * (len(main) - 2), base) in found, kept, (first, last))

    def test_a_call_receives_and_loses_what_the_functions_that_it_reaches_read_and_write(self):
        long, frame, kept = [0xD503201F] * 16, 0x910003FD, 0xA9BF7BFD  # add x29, sp, #0; stp x29, x30, [sp, #-16]!
        writes, through = move(19, 0), store(0, 29, 16)
        x19 = [ADRP_X0, move(19, 0), 0, load(1, 19), RET], 19
        slot = [frame, ADRP_X0, 0, load(2, 31, 16), load(1, 2), RET], 2
        slot[0].insert(2, store(0, 31, 16))
        for (main, base), first, last, expected in (
                (x19, [], [writes], False), (x19, [store(19, 31)], [writes], True), (x19, [], [store(19, 31), writes], True),
                (x19, [], [move(21, 0)], True),
                # A store through x29, or a word that forms another address from it.
                (slot, [], [through], False), (slot, [kept], [through], True), (slot, [], [kept, through], True),
                (slot, [], [0xD10083A0], False), (slot, [through], [], False), (slot, [], [0xFFFFFFFF], False),
                (slot, [], [0xD61F03A0], False), (slot, [], [0xD61F0260], True),  # br x29, br x19
                (slot, [], [load(0, 29, 16)], True)):  # a load writes nothing there
            # BL, B or CBZ x0 leads from the first to the second. A register is lost over a BL only.
            for link in (0x94000000, 0x14000000, 0xB4000000) if base == 2 else (0x94000000,):
                at = main.index(0)
                start = len(main) + len(first)
                second = start + 2 + len(long)
                leads = link | (18 << 5 if link == 0xB4000000 else 18)
                words = main + first + [leads] + long + [RET] + last + long + [RET]
                words[at] = branch(at, BASE + 4 * len(main))
                found = used(words, starts=(0, len(main), second))
                self.assertEqual((DATA, 'accessed', BASE + 4 * (len(main) - 2), base) in found, expected,
                                 (first, last, hex(link)))

    def test_a_conditional_branch_out_loses_what_the_functions_behind_it_replace(self):
        long, over = [0xD503201F] * 16, 0xB4000000  # cbz x0
        for first, last, lost in (
                ([], [move(19, 0), RET], (19,)), ([], [load(19, 31), RET], ()), ([], [store(19, 31), move(19, 0), RET], ()),
                ([], [RET], ()), ([store(19, 31)], [load(19, 31), RET], ()), ([store(19, 31)], [move(19, 0), RET], (19,)),
                # Another function behind it, called or gone on to; the one that calls stores the register.
                ([], [branch(0, BASE + 32), RET], (19,)), ([], [branch(0, BASE + 32, False)], (19,)),
                ([], [store(19, 31), branch(0, BASE + 32), RET], ())):
            second = len(long) + len(first) + 2
            third = second + len(last)
            words = long + first + [over | 2 << 5, RET] + last + [move(19, 0), RET]
            words = [branch(n, BASE + 4 * third, word >> 31 == 1) if word & 0x7C000000 == 0x14000000 else word
                     for n, word in enumerate(words)]
            self.assertEqual(flow(words, (0, second, third)).lost_by_call(BASE)[0], lost, (first, last))

    def test_functions_that_call_each_other(self):
        # The second one writes x19 and calls the first again.
        long = [0xD503201F] * 16
        words = [ADRP_X0, move(19, 0), branch(2, BASE + 20), load(1, 19), RET]
        words += long + [branch(21, BASE + 92), RET] + long + [move(19, 0), branch(40, BASE + 20), RET]
        flowing = flow(words, (0, 5, 23))
        self.assertNotIn((DATA, 'accessed', BASE + 12, 19), flowing.facts()[0])
        self.assertEqual([flowing.lost_by_call(BASE + 4 * at)[0] for at in (5, 23)], [(19,), (19,)])

    def test_how_far_a_function_writes_above_the_stack_pointer_that_it_is_given(self):
        push, pop, pair = 0xF81F0FFE, 0xF84107FE, 0xA9BF7BFD  # str x30, [sp, #-16]!; ldr x30, [sp], #16; stp x29, x30
        down, up, by = 0xD10083FF, 0x910083FF, 0xCB2963FF  # sub sp, sp, #32; add sp, sp, #32; sub sp, sp, x9
        x9, writes, over = add(9, 31, 0), store(0, 9), 0xB4000041  # mov x9, sp; str x0, [x9]; cbz x1 over a word
        long, far, arg = [0xD503201F] * 16, R.FAR, store(0, 31, 16)
        loop = store(0, 31, 8), 0xB5FFFFE1, RET
        for functions, above in (
                ([[arg, RET]], 24), ([[down, arg, up, RET]], 0), ([[down, store(0, 31, 32), up, RET]], 8),
                # Above its own push, and in it.
                ([[push, store(0, 31, 32), pop, RET]], 24), ([[push, store(0, 31, 8), pop, RET]], 0),
                ([[pair, add(29, 31, 0), store(0, 29, 16), RET]], 8), ([[pair, add(29, 31, 0), store(0, 29, 8), RET]], 0),
                # An address that only one way makes, the higher one of two, and one behind a write-back.
                ([[down, over, x9, writes, up, RET]], 0), ([[over, x9, writes, RET]], 8),
                ([[down, x9, over, add(9, 31, 32), writes, up, RET]], 8), ([[down, x9, 0xF842052A, writes, up, RET]], 8),
                # One that moves by a register: up, then down by a size.
                ([[down, x9, 0x4CC27120, writes, up, RET]], far), ([[down, 0x8B2A63E9, writes, up, RET]], far),
                ([[down, 0xF8296BE0, up, RET]], far), ([[down, x9, 0xF8296800, up, RET]], far),
                ([[by, arg, RET]], 24), ([[by, RET]], 0), ([[down, by, arg, RET]], 0),
                ([[down, x9, 0xCB0A1129, writes, up, RET]], 0), ([[down, 0xCB2AC3E9, writes, up, RET]], far),  # sxtw
                ([[down, x9, 0xCB090149, writes, up, RET]], far),  # sub x9, x10, x9
                # AND of ~15 and of 15, CSEL and CSINC.
                ([[down, x9, 0x927CED29, writes, up, RET]], 0), ([[down, x9, 0x92400D29, writes, up, RET]], far),
                ([[down, x9, 0x9A810129, writes, up, RET]], 0), ([[down, x9, 0x9A810529, writes, up, RET]], far),
                # A loop that moves an address up, and one that moves it down.
                ([[down, x9, 0xF8008520, 0xB5FFFFE1, up, RET]], far), ([[down, x9, 0xF81F8D20, 0xB5FFFFE1, up, RET]], 0),
                # An address that a callee is given, or that can be read back.
                ([[add(0, 31, 16), ('bl', 1), RET], [RET]], far), ([[down, add(0, 31, 16), ('bl', 1), up, RET], [RET]], 0),
                ([[add(8, 31, 16), store(8, 1), RET]], far), ([[down, add(8, 31, 16), store(8, 1), up, RET]], 0),
                ([[add(19, 31, 16), ('bl', 1), RET], [store(0, 19), RET]], far),
                ([[add(19, 31, 16), ('bl', 1), RET], [RET]], 0),
                # In x9 to x18 as well at a BL or B to a function, not at a BLR; and stored by SWP, CAS, STLXR and CASP.
                ([[add(9, 31, 16), ('bl', 1), RET], [RET]], far), ([[add(18, 31, 16), ('bl', 1), RET], [RET]], far),
                ([[add(9, 31, 16), 0xD63F0100, RET]], 0), ([[add(8, 31, 16), 0xD63F0100, RET]], far),
                ([[down, add(9, 31, 32), ('b', 1)], [RET]], far), ([[down, x9, ('bl', 1), up, RET], [RET]], 0),
                ([[x9, 0xF829816A, RET]], far), ([[x9, 0xC8AA7D69, RET]], far), ([[x9, 0xC808FD69, RET]], far),
                ([[x9, 0x482A7D68, RET]], far), ([[down, x9, 0xF829816A, up, RET]], 0), ([[x9, 0xF82A8169, RET]], 0),
                # A load into no register moves the stack pointer all the same: LDR xzr and LDP xzr, x19.
                ([[push, 0xF84107FF, store(0, 31, 8), RET]], 16), ([[push, 0xA8C14FFF, store(0, 31, 8), RET]], 16),
                # A BR to an address that the function computed leads to the head of a loop, too: BR x10 after ADD, CSEL,
                # MOV from a sum, and behind a load that changes its base; and every BR when an ADR forms an address inside.
                ([[add(10, 1, 4), 0xD61F0140, RET, *loop]], 16), ([[down, add(10, 1, 4), 0xD61F0140, RET, *loop]], 0),
                ([[0x9A82002A, 0xD61F0140, RET, *loop]], 16), ([[0xD61F0140, RET, *loop]], 16),
                ([[add(9, 1, 4), move(10, 9), 0xD61F0140, RET, *loop]], 16),
                ([[load(10, 0), over, add(10, 10, 4), 0xD61F0140, RET, *loop]], 16),
                ([[0xF840054A, 0xD61F0140, RET, *loop]], 16), ([[0x10000048, load(10, 0), 0xD61F0140, RET, *loop]], 16),
                # A known limit: one that was loaded whole, or is an argument, leads to what nothing else leads to.
                ([[load(10, 0), 0xD61F0140, RET, *loop]], 0), ([[0xD61F0020, RET, *loop]], 0),
                ([[load(9, 0), move(10, 9), 0xDAC1192A, 0xD61F0140, RET, *loop]], 0),
                # A refused word in a callee.
                ([[('bl', 1), RET], [0xD50B7429, RET]], far), ([[RET], [0xD50B7429, RET]], 0),
                # A callee writes above the frame of its caller, too.
                ([[('bl', 1), RET], [arg, RET]], 24), ([[down, ('bl', 1), up, RET], [arg, RET]], 0),
                ([[down, ('bl', 1), up, RET], [store(0, 31, 40), RET]], 16), ([[down, up, ('b', 1)], [arg, RET]], 24),
                ([[down, ('b', 1)], [up, arg, RET]], 24), ([[0xD14083FF, ('bl', 1), RET], [0x8B2A63E9, writes, RET]], far),
                ([[by, ('bl', 1), RET], [arg, RET]], 24), ([[by, ('bl', 1), RET], [down, arg, up, RET]], 0),
                # Functions that call each other, without and with an end to it.
                ([[push, ('bl', 1), pop, RET], [push, ('bl', 0), pop, RET]], 0),
                ([[arg, up, ('bl', 1), RET], [('bl', 0), RET]], far),
                # On into the next function; into a function behind its start; nothing behind the last one.
                ([[move(9, 10)], [arg, RET]], 24), ([[move(9, 10), RET], [arg, RET]], 0), ([[move(9, 10)]], far),
                ([[('b', 1, 1)], [down, arg, up, RET]], far), ([[0xFFFFFFFF, RET]], far)):
            functions = [long + one for one in functions]
            functions[0] += [RET] if functions[0][-1] in (pop, up) else []
            starts = [sum(map(len, functions[:n])) for n in range(len(functions))]
            words = []
            for word in (word for one in functions for word in one):
                if isinstance(word, tuple):
                    to = starts[word[1]] + (16 + word[2] if len(word) > 2 else 0)
                    word = branch(len(words), BASE + 4 * to, word[0] == 'bl')
                words.append(word)
            self.assertEqual(flow(words, starts).written_above(0), above, [hex(w) for w in words if w != long[0]])
            other = flow(words, starts)  # what was asked before does not count
            self.assertEqual([other.written_above(n) for n in reversed(range(len(starts)))][-1], above)

    def test_a_call_forgets_the_slots_when_the_callee_writes_above_its_stack_pointer(self):
        long = [0xD503201F] * 16
        main = [ADRP_X0, store(0, 31, 16), branch(2, BASE + 24), load(2, 31, 16), load(1, 2), RET]
        for first, last, kept in (
                # Functions that keep x30 in a register, and code that stores above its own push.
                ([move(9, 30), None, move(30, 9), RET], [store(0, 31, 16), RET], False),
                ([move(9, 30), None, move(30, 9), RET], [0xD10083FF, store(0, 31, 16), 0x910083FF, RET], True),
                ([0xF81F0FFE, store(0, 31, 32), 0xF84107FE, RET], [RET], False),
                ([0xF81F0FFE, store(0, 31, 8), 0xF84107FE, RET], [RET], True)):
            words = main + long + first
            second = len(words)
            words = [branch(n, BASE + 4 * second) if word is None else word for n, word in enumerate(words)] + long + last
            found = used(words, starts=(0, 6, second))
            self.assertEqual((DATA, 'accessed', BASE + 16, 2) in found, kept, (first, last))

    def test_the_flow_goes_through_a_short_function(self):
        words = [ADRP_X0, 0, load(1, 0), RET, add(0, 0, 8), RET]
        words[1] = branch(1, BASE + 16)
        found = used(words, starts=(0, 4))
        self.assertIn((DATA + 8, 'formed', BASE + 16, 0), found)
        self.assertIn((DATA + 8, 'accessed', BASE + 8, 0), found)

    def test_paths_that_disagree_and_blocks_that_nothing_reaches(self):
        # CBZ over an ADD: the two paths reach the load with different addresses.
        words = [ADRP_X0, add(0, 0, 0), 0xB4000041, add(0, 0, 8), load(2, 0), RET]
        self.assertNotIn('accessed', {by for _, by, _, _ in used(words)})
        # A block after RET starts with nothing known.
        words = [ADRP_X0, RET, load(1, 0), ADRP_X1, load(2, 1), RET]
        self.assertEqual(used(words), {(DATA, 'accessed', BASE + 16, 1)})

    def test_a_zero_in_the_error_register(self):
        # MOVZ x21; a call; the address in x0, x21 as the count: x21 can hold an error when it was zero.
        for value, count in ((0, None), (7, 7)):
            words = [0xD2800015 | value << 5, branch(1, BASE + 0x4000), ADRP_X0, add(0, 0, 8), move(1, 21), 0, RET]
            words[5] = branch(5, STUB)
            one = flow(words, symbol=R.STRING_LITERAL)
            one.facts()
            self.assertEqual({(entry[0], entry[1], entry[4]) for entry in one.literals},
                             {(DATA + 8, 'literalCall', count)})

    def test_a_refused_word_and_a_stub_of_another_symbol(self):
        self.assertEqual(used([ADRP_X0, 0xD65F0FFF, load(1, 0), RET]), set())
        words = [ADRP_X0, 0, load(1, 0), RET]
        words[1] = branch(1, STUB)
        self.assertEqual(used(words, symbol='swift_release'), set())


if __name__ == '__main__':
    unittest.main()
