#!/usr/bin/env python3
"""Compare arm64_effects.py with disassembler text; never run inspected code.

`words` writes a fixed list of instruction words for arm64-oracle-generate.py.
`compare` reads the resulting table and derives each word's effect from the
disassembler's text alone: registers written, memory operand, constants and
branch target. Any difference is a failure, and so is a word the decoder admits
although the disassembler does not know it, except in the one family that
arm64_effects.py admits by group.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from airs import arm64_effects  # noqa: E402

MASK64 = (1 << 64) - 1
SHOWN = 200
CONDITIONS = frozenset('eq ne hs cs lo cc mi pl vs vc hi ls ge lt gt le al nv'.split())
NO_CHANGE = frozenset((
    'nop yield wfe wfi sev sevl dgh esb psb tsb csdb gcsb bti clrbhb stshh pacm clrex dsb dmb isb sb ssbb '
    'pssbb dfb msr cmp cmn tst ccmp ccmn fcmp fcmpe fccmp fccmpe prfm prfum rprfm').split())
RETURN_ADDRESS = frozenset(('xpaclri paciaz pacibz autiaz autibz paciasp pacibsp autiasp autibsp').split())
# LLVM prints the vector forms of these without operands.
WITHOUT_OPERANDS = frozenset('fmmla smmla ummla usmmla bfmmla'.split())
MODIFIER_17 = frozenset('pacia1716 pacib1716 autia1716 autib1716'.split())


# ------------------------------------------------------------------ the word list

def generate_words() -> list[int]:
    """Every opcode field of the A64 layout crossed with fixed register fields.

    Bits 31..21 and 15..10 hold the opcode in most classes, and bits 20..16 hold
    part of it in the rest; both grids are complete. Register numbers with a
    second meaning (29, 30 and 31) are substituted into a sparser grid.
    """
    words = set()
    for high in range(1 << 11):
        for low in range(1 << 6):
            words.add(high << 21 | 2 << 16 | low << 10 | 1 << 5 | 4)
            words.add(high << 21 | 31 << 16 | low << 10 | 31 << 5 | 31)
        for middle in range(1 << 5):
            for low in (0, 2, 6, 14, 15, 31, 32, 62):
                words.add(high << 21 | middle << 16 | low << 10 | 1 << 5 | 4)
        for low in (0, 1, 2, 3, 6, 7, 31, 63):
            for rd, rn, rm in ((29, 31, 30), (31, 29, 8), (30, 30, 31), (31, 31, 9), (8, 31, 29), (0, 0, 0)):
                words.add(high << 21 | rm << 16 | low << 10 | rn << 5 | rd)
    for index in range(32):
        words.update((0xaa0003e0 | index << 16 | 4, 0xaa0203e0 | index, 0xd65f0000 | index << 5,
                      0xd61f0000 | index << 5, 0xd63f0000 | index << 5))
        words.update(size << 30 | 0x08207c00 | index << 16 | 1 << 5 | 6 for size in (0, 1))
    words.update(0xd503201f | hint << 5 for hint in range(128))
    words.update(0xd503301f | field << 5 for field in range(128))
    for word in (0x14000040, 0x17ffffff, 0x94000040, 0x97ffffff, 0x54ffffe0, 0x34ffffe1, 0xb7ffffe1,
                 0xd65f03c0, 0xd61f0200, 0xd63f0100, 0xd4200020, 0x00000010, 0xb24403bd, 0x9244fbbd):
        words.add(word)
    return sorted(words)


# ------------------------------------------------------------------ disassembler text

class Unread(ValueError):
    """The text names something this reader does not understand."""


def split_operands(text: str) -> list[str]:
    text = re.sub(r'\s*(?:;|//|<[^<>]*>\s*$).*$', '', text).strip()
    parts, depth, current = [], 0, ''
    for character in text:
        depth += (character in '[{') - (character in ']}')
        if character == ',' and not depth:
            parts.append(current.strip())
            current = ''
        else:
            current += character
    return parts + [current.strip()] if current.strip() else parts


def number(text: str) -> int:
    match = re.fullmatch(r'#?(-?)(0x[0-9a-fA-F]+|\d+)', text)
    if not match:
        raise Unread('number ' + text)
    value = int(match[2], 0)
    return -value if match[1] else value


def register(text: str):
    """(bank, number, bytes); bank is general, sp, zero or vector."""
    match = re.fullmatch(r'([xw])(\d+|zr)', text)
    if match:
        width = 8 if match[1] == 'x' else 4
        return ('zero', 31, width) if match[2] == 'zr' else ('general', int(match[2]), width)
    if text in ('sp', 'wsp'):
        return 'sp', 31, 8 if text == 'sp' else 4
    match = re.fullmatch(r'([bhsdqv])(\d+)(?:\..*|\[\d+\])?', text)
    if match:
        return 'vector', int(match[2]), {'b': 1, 'h': 2, 's': 4, 'd': 8, 'q': 16, 'v': 0}[match[1]]
    raise Unread('register ' + text)


class Expected:
    """An effect as the text states it."""

    def __init__(self):
        self.writes, self.vector_writes, self.writes_sp = set(), set(), False
        self.memory = None      # (load, store, base, offset, step, bytes or None)
        self.kind = None        # a kind the text settles by itself
        self.target = self.value = None

    def write(self, text: str):
        bank, index, _ = register(text)
        if bank == 'general':
            self.writes.add(index)
        elif bank == 'sp':
            self.writes_sp = True
        elif bank == 'vector':
            self.vector_writes.add(index)


def memory_operand(operands: list[str]):
    """(base, offset, step, written back) of the bracketed operand and what follows it."""
    place = next((i for i, part in enumerate(operands) if part.startswith('[')), None)
    if place is None:
        return None
    inner, before = operands[place].rstrip('!'), operands[place].endswith('!')
    parts = [part.strip() for part in inner[1:-1].split(',')]
    base = register(parts[0])[1]
    offset = 0
    if len(parts) > 1:
        offset = number(parts[1]) if parts[1].startswith('#') else None
    if before:
        return base, offset, offset, True
    after = operands[place + 1:]
    if not after:
        return base, offset, 0, False
    if after[0].startswith('#'):
        return base, 0, number(after[0]), True
    return base, 0, None, True


def list_registers(text: str) -> list[int]:
    body = text[1:text.index('}')]
    return [int(value) for value in re.findall(r'v(\d+)', body)]


def suffix_bytes(name: str, fallback: int) -> int:
    if re.search(r'(?:sb|b)$', name) and not name.endswith('sub'):
        return 1
    if name.endswith('h'):
        return 2
    if name.endswith('sw'):
        return 4
    return fallback


def expected_memory(name: str, operands: list[str], result: Expected) -> bool:
    """Read loads, stores and atomic memory operations; False for anything else."""
    atomic = re.fullmatch(r'(ld|st)(add|clr|eor|set|smax|smin|umax|umin)(a?l?)([bh]?)|(swp|casp?)(a?l?)([bh]?)', name)
    if atomic:
        operation, narrow = atomic[2] or atomic[5], atomic[4] or atomic[7] or ''
        base = memory_operand(operands)[0]
        width = {'b': 1, 'h': 2}.get(narrow) or register(operands[0])[2]
        count = 1
        if operation == 'casp':
            result.write(operands[0])
            result.write(operands[1])
            count = 2
        elif operation == 'cas':
            result.write(operands[0])
        elif atomic[1] != 'st':
            result.write(operands[1])
        result.memory = (None, True, base, 0, 0, width * count)
        return True
    structure = re.fullmatch(r'(ld|st)[1-4](r?)\.(\d*)([bhsd])', name)
    if structure:
        base, offset, step, moved = memory_operand(operands)
        registers = list_registers(operands[0])
        lane = {'b': 1, 'h': 2, 's': 4, 'd': 8}[structure[4]]
        lanes = 1 if structure[2] or not structure[3] else int(structure[3])
        size = len(registers) * lane * lanes
        if name.startswith('ld'):
            result.vector_writes.update(registers)
        if moved:
            result.write('sp' if base == 31 else 'x%d' % base)
        result.memory = (name.startswith('ld'), name.startswith('st'), base, offset, step, size)
        return True
    if not re.match(r'(ld|st)', name):
        return False
    load, exclusive = name.startswith('ld'), bool(re.fullmatch(r'stl?x[rp][bh]?', name))
    names = [part for part in operands if not part.startswith(('[', '#', '0x'))]
    if exclusive:
        result.write(names[0])
        names = names[1:]
    place = next((i for i, part in enumerate(operands) if part.startswith('[')), None)
    if place is not None:  # a register after the bracket is not transferred
        names = names[:place - (1 if exclusive else 0)]
    if load:
        for value in names:
            result.write(value)
    width = suffix_bytes(name, register(names[0])[2])
    if place is None:
        if not load:
            raise Unread(name)
        result.memory = (True, False, None, None, 0, width * len(names))
        return True
    base, offset, step, moved = memory_operand(operands)
    if moved:
        result.write('sp' if base == 31 else 'x%d' % base)
    result.memory = (load, not load, base, offset, step, width * len(names))
    return True


def expected_effect(mnemonic: str, operand_text: str, address: int) -> Expected:
    name, operands, result = mnemonic.lower(), split_operands(operand_text), Expected()
    if name in ('brk', 'hlt', 'udf'):
        result.kind = 'trap'
    elif name in ('b', 'bl'):
        result.kind, result.target = {'b': 'branch', 'bl': 'call'}[name], number(operands[0])
    elif re.fullmatch(r'bc?\.(\w+)', name) and name.split('.')[1] in CONDITIONS or name in ('cbz', 'cbnz', 'tbz', 'tbnz'):
        result.kind, result.target = 'branch_if', number(operands[-1])
    elif name == 'ret':
        result.kind = 'return'
    elif name in ('br', 'blr'):
        result.kind = {'br': 'branch_register', 'blr': 'call_register'}[name]
    elif name == 'hint':  # a number the disassembler does not name
        result.writes.update((17, 30))
    elif name in NO_CHANGE:
        result.kind = 'none'
    elif name in RETURN_ADDRESS:
        result.writes.add(30)
    elif name in MODIFIER_17:
        result.writes.add(17)
    elif name == 'chkfeat':
        result.writes.add(16)
    elif expected_memory(name, operands, result):
        pass
    else:
        result.write(operands[0])
        if name in ('adr', 'adrp'):
            result.kind, result.value = 'constant', number(operands[1])
        elif name in ('movz', 'movn'):
            result.kind = 'constant'
            value = number(operands[1]) << (int(operands[2].split('#')[1]) if len(operands) > 2 else 0)
            result.value = (value if name == 'movz' else ~value) & (MASK64 if operands[0][0] == 'x' else 0xffffffff)
        elif name == 'mov' and re.match(r'[xw]', operands[0]) and operands[1].startswith('#'):
            result.kind = 'constant'
            result.value = number(operands[1]) & (MASK64 if operands[0][0] == 'x' else 0xffffffff)
    if result.kind in ('call', 'call_register'):
        result.writes.add(30)
    return result


# ------------------------------------------------------------------ the comparison

def arithmetic_problem(effect, name: str, operands: list[str]):
    """Check the operands of the kinds whose result the analysis computes."""
    def index(text):
        return register(text)[1]

    if effect.kind == 'add':
        if name == 'mov':
            source, value = operands[1], 0
        else:
            source, value = operands[1], number(operands[2])
            if len(operands) > 3:
                value <<= int(re.fullmatch(r'lsl #(\d+)', operands[3])[1])
            value = -value if name == 'sub' else value
        same = (index(operands[0]), index(source), value) == (effect.rd, effect.rn, effect.value)
        return None if same else 'operands'
    if effect.kind == 'move':  # also spelled orr xd, xzr, xm
        same = (index(operands[0]), index(operands[2 if name == 'orr' else 1])) == (effect.rd, effect.rm)
        return None if same else 'operands'
    if effect.kind in ('add_shifted', 'add_extended'):
        parts = operands if name != 'neg' else [operands[0], 'xzr'] + operands[1:]
        operation = {'add': 'add', 'sub': 'sub', 'neg': 'sub'}[name]
        if tuple(index(part) for part in parts[:3]) != (effect.rd, effect.rn, effect.rm):
            return 'operands'
        if operation != effect.operation:
            return 'operation'
        if effect.kind == 'add_shifted':
            amount = int(re.fullmatch(r'lsl #(\d+)', parts[3])[1]) if len(parts) > 3 else 0
            return None if amount == effect.value else 'shift'
        return None
    if effect.kind == 'logical':
        parts = operands if name != 'mov' else [operands[0], 'xzr', operands[1]]
        operation = 'orr' if name == 'mov' else name
        same = (index(parts[0]), index(parts[1]), number(parts[2]) & MASK64) == (effect.rd, effect.rn, effect.value)
        return None if same and operation == effect.operation else 'operands'
    if effect.kind in ('return', 'branch_register', 'call_register'):
        return None if (index(operands[0]) if operands else 30) == effect.rn else 'operands'
    return None


def difference(effect, mnemonic: str, operand_text: str, address: int):
    """None when the effect says what the text says, else the first field that differs."""
    want = expected_effect(mnemonic, operand_text, address)
    if set(effect.writes) != want.writes:
        return 'writes'
    if set(effect.vector_writes) != want.vector_writes:
        return 'vector_writes'
    if effect.writes_sp != want.writes_sp:
        return 'writes_sp'
    transfer = effect.kind in ('branch', 'branch_if', 'call', 'call_register', 'branch_register', 'return', 'trap')
    if want.kind == 'constant':
        # The text prints a logical immediate and a wide move alike.
        if effect.kind == 'constant' and effect.value != want.value:
            return 'value'
    elif want.kind and effect.kind != want.kind:
        return 'kind'
    elif not want.kind and (transfer or effect.kind == 'constant'):
        return 'kind'
    if effect.target != want.target:
        return 'target'
    if (effect.kind in ('load', 'store', 'update')) != (want.memory is not None):
        return 'memory'
    if want.memory is not None:
        load, store, base, offset, step, size = want.memory
        if store != (effect.kind in ('store', 'update')) or load is not None and load != (effect.kind == 'load'):
            return 'direction'
        if (effect.rn, effect.offset, effect.step) != (base, offset, step):
            return 'address'
        if effect.size != size:
            return 'size'
    return arithmetic_problem(effect, mnemonic.lower(), split_operands(operand_text))


def compare(rows, decoder=arm64_effects.decode_effect):
    """Return (summary, failures) for (address, word, mnemonic, operands) rows."""
    agreed, declined, failures, counts = Counter(), Counter(), [], Counter()
    for address, word, mnemonic, operands in rows:
        counts['words'] += 1
        effect = decoder(word, address)
        if mnemonic == '<unknown>':
            if effect is None:
                counts['both_refuse'] += 1
            elif effect.kind == 'vector':
                counts['vector_group_unallocated'] += 1
            else:
                failures.append((address, word, mnemonic, operands, 'not_an_instruction'))
            continue
        if effect is None:
            counts['declined'] += 1
            declined[mnemonic] += 1
            continue
        if not operands and mnemonic in WITHOUT_OPERANDS and effect.kind == 'vector':
            counts['text_without_operands'] += 1
            continue
        try:
            problem = difference(effect, mnemonic, operands, address)
        except (Unread, IndexError, KeyError, TypeError, ValueError) as error:
            problem = 'unread text: ' + str(error)
        if problem:
            failures.append((address, word, mnemonic, operands, problem))
        else:
            counts['agree'] += 1
            agreed[effect.kind] += 1
    counts['failures'] = len(failures)
    return {'counts': dict(sorted(counts.items())), 'agreed_by_kind': dict(sorted(agreed.items())),
            'declined_by_mnemonic': dict(sorted(declined.items())),
            'kinds_without_agreement': sorted(arm64_effects.KINDS - agreed.keys())}, failures


def read_rows(path: Path):
    for line_number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if line.startswith('#') or not line:
            continue
        fields = line.split('\t')
        if len(fields) != 4:
            raise ValueError('row %d has %d fields' % (line_number, len(fields)))
        yield int(fields[0], 16), int(fields[1], 16), fields[2], fields[3]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    words = commands.add_parser('words')
    words.add_argument('--out', required=True, type=Path)
    check = commands.add_parser('compare')
    check.add_argument('--generated', required=True, type=Path)
    check.add_argument('--out', required=True, type=Path, help='summary file to create')
    args = parser.parse_args(argv)
    try:
        if args.command == 'words':
            with args.out.open('x', encoding='ascii', newline='\n') as handle:
                handle.writelines('.inst 0x%08x\n' % word for word in generate_words())
            return 0
        summary, failures = compare(read_rows(args.generated))
        summary['failures'] = ['%#x %08x %s %s: %s' % row for row in failures]
        with args.out.open('x', encoding='utf-8') as handle:
            handle.write(json.dumps(summary, indent=1, sort_keys=True) + '\n')
    except Exception as error:
        print('arm64-effects-check: ' + ' '.join(str(error).splitlines()), file=sys.stderr)
        return 2
    print(json.dumps(summary['counts'], sort_keys=True))
    for line in summary['failures'][:SHOWN]:
        print(line)
    if summary['kinds_without_agreement']:
        print('kinds without agreement: ' + ', '.join(summary['kinds_without_agreement']))
    return 1 if failures or summary['kinds_without_agreement'] else 0


if __name__ == '__main__':
    sys.exit(main())
