#!/usr/bin/env python3
"""Version 2 worked answers. Preserve the three earlier images and their original evidence."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('register_examples', HERE / 'cases.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

# Final destination of each register, in x0, x1, d0 order. A dash means that
# at least one returning path leaves it untouched. I and V identify separate gaps.
WIDTHS = {'F': 'full', 'N': 'narrow', 'M': 'mixed'}
GAPS = {'I': 'importedResult', 'V': 'unknownWidth'}


def results(row, marks):
    basis = 'byConvention' if row.get('usesConvention') else 'complete'
    stop = row['preservation'].get('reason')
    answers = {}
    for register, mark in zip(('x0', 'x1', 'd0'), marks, strict=True):
        if stop and stop != 'notRestored':
            answer = dict(state='unknown', reason=stop)
        elif mark in GAPS:
            answer = dict(state='unknown', reason=GAPS[mark])
        elif mark == '-':
            answer = dict(state=basis, written=False)
        else:
            answer = dict(state=basis, written=True, width=WIDTHS[mark])
        answers[register] = answer
    row['results'] = answers


def save(stem, document):
    rows = document['functions']
    counts = document['counts']
    counts['preservationByConvention'] = sum(r['preservation']['state'] == 'byConvention' for r in rows)
    for field, state in [('resultsComplete', 'complete'), ('resultsByConvention', 'byConvention')]:
        counts[field] = sum(all(answer['state'] == state for answer in r['results'].values()) for r in rows)
    document['model'] = 'swift-function-registers-v2'
    (HERE / 'expected-v2' / (stem + '.json')).write_bytes(C.M.canonical(document))
    print(stem, counts)


def earlier():
    # Destinations from the assembly of the ten leaves, the three linked bodies
    # (the second caller moves x19 to x0 before its last call), and cases.py.
    compiled = {'sample_add': 'F--', 'sample_unused': 'F--', 'sample_constant': 'N--',
                'sample_mix': 'F--', 'sample_double': '--F', 'sample_float': '--N',
                'sample_bits': '--F', 'sample_eight': '--F', 'sample_read': 'F--', 'sample_write': '---'}
    frames = {'frame_leaf': '--F', 'frame_one': '--F', 'frame_two': 'F-F'}
    hand = dict.fromkeys(C.CASES, '---')
    for name in hand:
        if name.startswith(('entry_d', 'replaced_d', 'borrow_x')) or name in {
            'restored_then_read', 'general', 'read_x29', 'direct_load', 'load_first', 'load_second',
            'refuse_borrow', 'borrow_second', 'borrow_readonly', 'constant_frame', 'ordinary_index',
            'propagate', 'tail', 'direct_return'
        }:
            hand[name] = 'F--'
    hand.update(replaced_d0='F-F', scalar_single='N--', set_single='-N-', consume_half='N--')
    for stem, marks in [('compiled-registers', compiled), ('frame-registers', frames), ('synthetic-registers', hand)]:
        doc = json.loads((HERE / 'expected' / (stem + '.json')).read_text())
        for row, mark in zip(doc['functions'], marks.values(), strict=True):
            results(row, mark)
        save(stem, doc)


CASES = {}


def case(name, body, marks, inputs='', *, conditional=False, gap=None, stop=None, lost=''):
    row = C.expected(inputs, stop=stop, incomplete=gap or ('importedCall' if conditional else None), lost=lost)
    if conditional:
        row['usesConvention'] = True
        if not row['preservation'].get('reason'):
            row['preservation']['state'] = 'byConvention'
    results(row, marks)
    CASES[name] = body, row


case('literal', 'b Lstub', 'III', conditional=True)
case('page', 'b Lstub_page', 'III', conditional=True)
case('caller', 'str x30,[sp,#-16]!; bl Lstub; ldr x30,[sp],#16; ret', 'III', conditional=True)
case('after', 'stp x29,x30,[sp,#-16]!; mov x29,sp; bl Lstub; mov w0,#3; mov x1,x19; '
     'fmov d0,x1; ldp x29,x30,[sp],#16; ret', 'NFF', 'x19', conditional=True)
case('nested', 'b Lafter', 'NFF', 'x19', conditional=True)
case('partial', 'str x30,[sp,#-16]!; mov x1,x3; bl Lstub; fmov s0,wzr; ldr x30,[sp],#16; ret',
     'IIN', 'x3', conditional=True)
case('lost', 'mov x19,x1; b Lstub', 'III', 'x1', conditional=True, lost='x19')
case('open_frame', 'sub sp,sp,#16; b Lstub', '---', stop='returnState')
case('address', 'sub sp,sp,#16; mov x1,sp; bl Lstub; ret', '---', stop='frameEscape')
case('independent_gap', 'str x30,[sp,#-16]!; bl Lstub; add.16b v2,v5,v6; ldr x30,[sp],#16; ret',
     'III', conditional=True, gap='vectorRead')
case('gap_caller', 'b Lindependent_gap', '---', stop='calleeUnknown')
case('store_parent', 'str x0,[x29]; b Lstub', 'III', 'x0 x29', conditional=True)
case('parent', 'stp x29,x30,[sp,#-16]!; mov x29,sp; bl Lstore_parent; ldp x29,x30,[sp],#16; ret',
     '---', 'x0', conditional=True, stop='frameEscape')
case('either', 'cbz x2,1f; b Lstub; 1: ret', 'III', 'x2', conditional=True)
case('both_gaps', 'cbz x2,1f; b Lstub; 1: add.16b v0,v2,v3; ret', 'III', 'x2',
     conditional=True, gap='vectorRead')
case('self_moves', 'mov x0,x0; add x1,x1,#0; mov.16b v0,v0; ret', 'FFF', 'x0 x1 v0')
case('post_load', 'ldr w0,[x1],#4; ret', 'NF-', 'x1')
case('post_store', 'str s2,[x0],#0; ret', 'F--', 'x0 v2')
case('pair', 'ldpsw x0,x1,[x2]; ret', 'FF-', 'x2')
case('literal_load', 'ldrsw x1,1f; 1: ret', '-F-')
case('signed_load', 'ldrsb x0,[x2]; ldrsh w1,[x3]; ret', 'FN-', 'x2 x3')
case('address_of', 'adr x0,1f; 1: ret', 'F--')
case('crc', 'crc32x w0,w1,x2; ret', 'N--', 'x1 x2')
case('vector_load', 'ldr q0,[x1],#16; ret', '-FF', 'x1')
case('vector_small', 'ldr h0,[x2]; ret', '--N', 'x2')
case('scalar', 'fmov s0,w1; ret', '--N', 'x1')
case('unclassified', 'mov x1,#7; add.16b v0,v1,v2; ret', '-FV', gap='vectorRead')
case('overwritten', 'add.16b v0,v1,v2; fmov d0,xzr; ret', '--F', gap='vectorRead')
case('multiple', 'cbz x2,1f; mov w0,#1; fmov s0,wzr; ret; 1: mov x0,x3; fmov d0,x3; ret',
     'M-M', 'x2 x3')
case('sometimes', 'cbz x1,1f; mov w0,#7; 1: ret', '---', 'x1')
case('join_call', 'str x30,[sp,#-16]!; mov x0,#1; bl Lsometimes; ldr x30,[sp],#16; ret', 'M--', 'x1')
case('join_tail', 'mov x0,x3; b Lsometimes', 'M--', 'x1 x3')
case('loop', 'mov x0,x2; 1: cbz x3,2f; mov w0,#0; b 1b; 2: ret', 'M--', 'x2 x3')
case('trap_path', 'cbz x0,1f; mov w1,#2; ret; 1: brk #0', '-N-', 'x0')
case('bad_link', 'bl Lstub; ret', '---', conditional=True, stop='returnState')


def assembly():
    lines = ['.text', '.p2align 2']
    for name, (body, _) in CASES.items():
        lines.extend([f'.globl _{name}', f'_{name}:', f'L{name}:'])
        lines.extend('    ' + op for op in body.split('; '))
    # Both branch targets immediately follow the final function in the resulting image.
    return '\n'.join(lines + ['Lstub:', '    nop', '    nop', '    nop', 'Lstub_page:']) + '\n'


def make_image(directory):
    compiler = C.load('result_compiler', HERE / 'compiler.py')
    functions = compiler.bodies((directory / 'results.nm').read_text(), (directory / 'results.txt').read_text())
    assert list(functions) == list(CASES) and functions['bad_link'][-3:] == [0xD503201F] * 3
    del functions['bad_link'][-3:]
    made = C.Image(pointer_format=6)
    text = made.section('__TEXT', '__text', 4)
    for name, words in functions.items():
        text.label(name).u32(*words)
    made.section('__TEXT', '__stubs', 4).label('stub').u32(*([0] * 6))
    made.section('__DATA_CONST', '__got', 8).label('slot').bind('_fixture_regular')
    built = made.build()
    data, offsets = bytearray(built.data), built.offsets
    stub, slot = offsets['stub'], offsets['slot']
    assert stub == offsets['bad_link'] + 8 and slot % 4096 == 0 and slot < 1 << 20
    # NOP, LDR X16 at PC+imm19*4, BR X16. The next stub uses ADRP X17 and LDR X16,[X17].
    pages = (slot >> 12) - ((stub + 12) >> 12)
    literal = 0x58000010 | ((slot - stub - 4) // 4) << 5
    page = 0x90000011 | (pages & 3) << 29 | (pages >> 2) << 5
    struct.pack_into('<6I', data, stub, 0xD503201F, literal, 0xD61F0200, page, 0xF9400230, 0xD61F0200)
    struct.pack_into('<III', data, 32 + 72 + 80 + 64, 8, 0, 12)
    previous, starts = C.B.BASE, bytearray()
    for name in functions:
        address = built.addresses[name]
        starts.extend(C.uleb(address - previous))
        previous = address
    starts.append(0)
    command = struct.unpack_from('<I', data, 20)[0]
    struct.pack_into('<II', data, command + 8, len(data), len(starts))
    data += starts
    data += bytes(-len(data) % 8)
    linkedit = 32 + (72 + 2 * 80) + (72 + 80)
    start = struct.unpack_from('<Q', data, linkedit + 40)[0]
    struct.pack_into('<Q', data, linkedit + 48, len(data) - start)
    addresses = {k: built.addresses[k] for k in functions}
    answers = {k: row for k, (_, row) in CASES.items()}
    wanted = C.document(bytes(data), addresses, answers)
    (HERE / 'images/result-registers.macho').write_bytes(data)
    save('result-registers', wanted)


if __name__ == '__main__':
    if sys.argv[1:] == ['--emit']:
        print(assembly(), end='')
    elif sys.argv[1:2] == ['--write']:
        (HERE / 'expected-v2').mkdir(exist_ok=True)
        earlier()
        make_image(Path(sys.argv[2]))
