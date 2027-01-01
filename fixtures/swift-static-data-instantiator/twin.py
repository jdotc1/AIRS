#!/usr/bin/env python3
"""Writes twin.json, which the native reader is held to: the SHA-256 of the reference reader's document for every
image and for copies of images with one word of an instantiator or a helper replaced by NOP, and every walk of
the hand cases in the reference reader's tests with its result and its work."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
for folder in ('tests', 'scripts'):
    sys.path.insert(0, str(HERE.parents[1] / folder))
import test_swift_static_data_instantiator as T  # noqa: E402

D = T.D
NOP = 0xD503201F
# The images whose words are replaced: a merged helper and one with two calls, each plain and signed.
CHANGED = ('cached-o', 'cached-onone', 'cached-o-arm64e')


def digest(data):
    return hashlib.sha256(D.M.canonical(D.read_static_data(data))).hexdigest()


def words(data):
    """The file offsets of the words of each instantiator that lists a cached table, and of its helpers."""
    reader = D.Reader(data)
    wanted = set()
    for record in reader.document()['records']:
        for row in record.get('instantiation', {}).get('filled', ()):
            if row.get('form') == 'cachedWitnessTable':
                wanted.add(int(row['helper'], 16))
                place = (int(row['call'], 16) - reader.flow.base) // 4
                wanted.add(next(4 * a + reader.flow.base for a, b in zip(reader.flow.starts, reader.flow.ends)
                                if a <= place < b))
    found = []
    for start in sorted(wanted):
        number = reader.flow.function[start]
        for index in range(reader.flow.starts[number], reader.flow.ends[number]):
            address = reader.flow.base + 4 * index
            segment = reader.image.segment_of(address, 4)
            found.append(segment.offset + address - segment.address)
    return found


def walks():
    """Every walk of the hand cases: what it was given, what it found and the work that it charged."""
    real, found = D.filled_words, []

    def record(flow, start, count, conformances, bound_of, work=lambda amount: None,
               conditions_of=lambda address: 0, cache_zero=lambda address: None):
        charged = []

        def charge(amount):
            charged.append(amount)
            work(amount)

        reason, rows = real(flow, start, count, conformances, bound_of, charge, conditions_of, cache_zero)
        targets = [flow.base + 4 * index for index in flow.starts]
        bound = {str(at): bound_of(at) for at in range(0, 0x200, 8) if bound_of(at)}
        case = {'base': flow.base, 'words': list(flow.words), 'starts': targets, 'start': start, 'count': count,
                'getters': [at for at in targets if flow.symbol_of(at)],
                'conformances': sorted(conformances), 'conditions': [conditions_of(at) for at in sorted(conformances)],
                'symbols': bound, 'zero': cache_zero(T.CACHE), 'work': sum(charged),
                'reason': reason, 'rows': D.M.canonical({'rows': rows}).decode()}
        if case not in found:
            found.append(case)
        return reason, rows

    D.filled_words = record
    suite = unittest.TestSuite()
    for name in ('test_a_cached_witness_table', 'test_an_argument_that_is_not_proven_leaves_its_key_out',
                 'test_two_calls_are_named_by_what_they_give', 'test_three_calls_are_all_described',
                 'test_a_word_read_at_an_address_is_not_the_address',
                 'test_what_an_earlier_helper_returned_says_nothing', 'test_no_call_of_a_helper_receives_the_table',
                 'test_the_work_grows_with_the_rows_that_are_kept', 'test_helpers_that_are_not_summarized',
                 'test_the_limit_of_a_helper'):
        suite.addTest(T.HelperTests(name))
    for name in ('test_a_stored_witness_table', 'test_rows_that_say_less', 'test_the_whole_list_unknown',
                 'test_a_descriptor_that_the_image_binds'):
        suite.addTest(T.InstantiatorTests(name))
    result = unittest.TextTestRunner().run(suite)
    D.filled_words = real
    if not result.wasSuccessful():
        raise SystemExit(1)
    return found


def main():
    images = {path.stem: digest(path.read_bytes()) for path in sorted((HERE / 'images').glob('*.macho'))}
    changed = []
    for name in CHANGED:
        data = (HERE / 'images' / (name + '.macho')).read_bytes()
        for offset in words(data):
            copy = bytearray(data)
            struct.pack_into('<I', copy, offset, NOP)
            changed.append([name, offset, digest(bytes(copy))])
    hand = walks()
    (HERE / 'twin.json').write_text(json.dumps({'images': images, 'changed': changed, 'walks': hand},
                                               separators=(',', ':')) + '\n')
    print(len(images), 'images', len(changed), 'changed copies', len(hand), 'walks')


if __name__ == '__main__':
    main()
