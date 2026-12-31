#!/usr/bin/env python3
"""The committed table of instruction effects: a fixed word list, one line per word, hashed in blocks.

Without options the table is written. `--block N` prints the lines of one block and
`--dump FILE` writes every line, so a block that differs can be traced to its word.
The native test builds the same words and lines.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'src'))

from airs import arm64_effects  # noqa: E402

MASK64 = (1 << 64) - 1
BLOCK = 4096
TABLE = HERE / 'blocks.json'
SEED = 0x0123456789abcdef
RANDOM_WORDS = 200000
FORCED_WORDS = 50000
ADDRESSES = (0, 4, 0x1000, 0x100004abc, 0x7ffffffffffffffc, 0xffffffffffff0ffc, 0xfffffffffffffffc)
FIXED = (
    0x00000000, 0x0000ffff, 0x00010000, 0x14000040, 0x17ffffff, 0x94000040, 0x97ffffff, 0x54ffffe0,
    0x34ffffe1, 0xb7ffffe1, 0xd65f03c0, 0xd61f0200, 0xd63f0100, 0xd4200020, 0xd4400000, 0x00000010,
    0xb24403bd, 0x9244fbbd, 0xaa0103e0, 0xd50330ff, 0xd503305f, 0xd503201f, 0xd5300000, 0xd5100000,
    0xa9bf7bfd, 0xa8c17bfd, 0x6dbb3bef, 0x6cc53bef, 0x58000040, 0x98000040, 0x9c000040, 0xd8000040,
    0x0e003c00, 0x0e002c00, 0xce000000, 0x4cdf7000, 0x0d40c000, 0xc87f7c00, 0x08207c00, 0xf8200000,
    0xf8bfc000, 0x8b20c000, 0x9340fc00, 0x1e202000, 0x9eaf0000, 0x1e7e0000, 0xf9800000, 0xd9000000,
    0x4e083c00, 0x4e183c00, 0x4e043c00, 0x4e042c00, 0x4e082c00)


def words():
    """Opcode fields crossed with fixed registers, exact encodings, then generated words."""
    for high in range(1 << 11):
        for low in range(1 << 6):
            yield high << 21 | 2 << 16 | low << 10 | 1 << 5 | 4
            yield high << 21 | 31 << 16 | low << 10 | 31 << 5 | 31
    for high in range(1 << 11):
        for middle in range(1 << 5):
            for low in (0, 31):
                yield high << 21 | middle << 16 | low << 10 | 1 << 5 | 4
    for high in range(1 << 11):
        for low in (1, 3, 7, 63):
            for rd, rn, rm in ((29, 31, 30), (31, 29, 8), (30, 30, 31), (31, 31, 9), (8, 31, 29), (0, 0, 0)):
                yield high << 21 | rm << 16 | low << 10 | rn << 5 | rd
    for high in range(1 << 11):
        for low in range(1 << 6):
            yield high << 21 | low << 10
    for index in range(32):
        yield 0xaa0003e0 | index << 16 | 4
        yield 0xaa0203e0 | index
        yield 0xd65f0000 | index << 5
        yield 0xd61f0000 | index << 5
        yield 0xd63f0000 | index << 5
        for size in (0, 1):
            yield size << 30 | 0x08207c00 | index << 16 | 1 << 5 | 6
    for hint in range(128):
        yield 0xd503201f | hint << 5
    for field in range(128):
        yield 0xd503301f | field << 5
    for word in FIXED:
        yield word
        for bit in range(32):
            yield word ^ 1 << bit
    state = SEED
    for index in range(RANDOM_WORDS):
        state = (state * 6364136223846793005 + 1442695040888963407) & MASK64
        word = state >> 32
        yield word
        if index < FORCED_WORDS:  # Rd, Rn, Rt2 and Rm in turn as register 31
            yield word | 31 << (0, 5, 10, 16)[index & 3]


def describe(word: int, address: int) -> str:
    effect = arm64_effects.decode_effect(word, address)
    if effect is None:
        return '%08x %016x -\n' % (word, address)
    parts = []
    for name, value in zip(effect._fields, effect):
        if value is None:
            parts.append('-')
        elif isinstance(value, tuple):
            parts.append(','.join(map(str, value)))
        elif isinstance(value, bool):
            parts.append('1' if value else '0')
        elif name in ('value', 'target'):
            parts.append('%x' % (value & MASK64))
        else:
            parts.append(str(value))
    return '%08x %016x %s\n' % (word, address, '|'.join(parts))


def lines():
    for index, word in enumerate(words()):
        yield describe(word, ADDRESSES[index % len(ADDRESSES)])


def table() -> dict:
    count, blocks, source = 0, [], lines()
    while True:
        block = list(itertools.islice(source, BLOCK))
        if not block:
            return {'words': count, 'block': BLOCK, 'blocks': blocks}
        count += len(block)
        blocks.append(hashlib.sha256(''.join(block).encode('ascii')).hexdigest())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--block', type=int, help='print the lines of this block')
    parser.add_argument('--dump', type=Path, help='write every line to this new file')
    args = parser.parse_args()
    if args.block is not None:
        sys.stdout.writelines(itertools.islice(lines(), args.block * BLOCK, (args.block + 1) * BLOCK))
    elif args.dump:
        with args.dump.open('x', encoding='ascii', newline='\n') as handle:
            handle.writelines(lines())
    else:
        TABLE.write_text(json.dumps(table(), indent=1) + '\n', encoding='ascii')
    return 0


if __name__ == '__main__':
    sys.exit(main())
