#!/usr/bin/env python3
"""Owned instruction cases, with the answers beside them. No register reader is used.

Print the assembly source with --assembly. For each group put the self-contained words
in a small Mach-O image and write the worked answers as JSON. See README.md.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


B = load('register_image', HERE.parent / 'swift-runtime-metadata/image_builder.py')
M = load('register_identity', HERE.parents[1] / 'scripts/swift_metadata_reference.py')
PRESERVED = [f'x{i}' for i in range(19, 30)] + [f'd{i}' for i in range(8, 16)]
CASES = {}


def answer(registers, reason=None):
    return {'state': 'unknown' if reason else 'complete', 'registers': registers,
            **({'reason': reason} if reason else {})}


def expected(inputs='', lost='', stop=None, reason=None, incomplete=None):
    kept = [r for r in PRESERVED if r not in lost.split()] if not stop and not reason else []
    return {'preservation': answer(kept, stop or reason or ('notRestored' if lost else None)),
            'inputs': answer(inputs.split(), incomplete or stop)}


def case(name, body, inputs='', lost='', **options):
    if name in CASES:
        raise ValueError(name)
    CASES[name] = (body, expected(inputs, lost, **options))


# Entry D registers across all four ABI groups. The neighboring example first writes that register.
for i in range(32):
    case(f'entry_d{i}', f'fmov x0,d{i}; ret', f'v{i}')
    case(f'replaced_d{i}', f'fmov d{i},xzr; fmov x0,d{i}; ret', lost=f'd{i}' if 8 <= i < 16 else '')
for i in range(8, 16, 2):
    case(f'save_d{i}', f'stp d{i},d{i + 1},[sp,#-16]!; fmov d{i},xzr; fmov d{i + 1},xzr; '
                       f'ldp d{i},d{i + 1},[sp],#16; ret')
case('restored_then_read', 'str d8,[sp,#-16]!; fmov d8,xzr; ldr d8,[sp],#16; fmov x0,d8; ret', 'v8')
case('scalar_single', 'fmov w0,s7; ret', 'v7')
case('set_single', 'fmov s7,w0; fmov w1,s7; ret', 'x0')
case('vector_unknown', 'add.16b v1,v2,v3; ret', incomplete='vectorRead')
case('vector_unknown_written', 'add.16b v8,v2,v3; ret', lost='d8', incomplete='vectorRead')
case('store_vector', 'str q8,[x0]; ret', 'x0 v8')
case('plain', 'ret')
case('general', 'eor x9,x2,x3; add x0,x9,x8; ret', 'x2 x3 x8')
case('frame_pair', 'stp x29,x30,[sp,#-16]!; mov x29,sp; ldp x29,x30,[sp],#16; ret')
case('frame_loss', 'mov x29,x0; ret', 'x0', lost='x29')
case('narrow_loss', 'mov w19,w1; ret', 'x1', lost='x19')
case('read_x29', 'mov x0,x29; ret', 'x29')
case('one_bad_exit', 'cbz x2,1f; mov x21,x1; 1: ret', 'x1 x2', lost='x21')
case('ignored_spill', 'stp x19,x20,[sp,#-16]!; ldp x19,x20,[sp],#16; ret')
case('direct_load', 'stp x19,x20,[sp,#-16]!; ldr x0,[sp,#8]; ldp x19,x20,[sp],#16; ret', 'x20')
case('consume_half', 'str x19,[sp,#-16]!; ldr w0,[sp,#4]; ldr x19,[sp],#16; ret', 'x19')
case('object_store', 'str x19,[x0]; ret', 'x0 x19')
case('load_first', 'ldr x0,[x0]; ret', 'x0')
case('load_second', 'ldr x0,[x0,#8]; ret', 'x0')
case('refuse_borrow', 'add x0,x0,#8; ret', 'x0')
for register in [19, *range(21, 29)]:
    case(f'borrow_x{register}', 'stp x29,x30,[sp,#-32]!; '
         f'stp x{register},x20,[sp,#16]; add x0,sp,#16; bl Lload_first; '
         f'ldp x{register},x20,[sp,#16]; ldp x29,x30,[sp],#32; ret', f'x{register}')
case('borrow_second', 'stp x29,x30,[sp,#-32]!; stp x19,x20,[sp,#16]; add x0,sp,#16; '
     'bl Lload_second; ldp x19,x20,[sp,#16]; ldp x29,x30,[sp],#32; ret', 'x20')
case('borrow_readonly', 'stp x19,x30,[sp,#-16]!; mov x0,sp; bl Lplain; ldp x19,x30,[sp],#16; ret')
case('unknown_consumer', 'stp x19,x30,[sp,#-16]!; mov x0,sp; bl Lrefuse_borrow; '
     'ldp x19,x30,[sp],#16; ret', stop='frameEscape')
case('frame_index', 'add x9,sp,x1; ldr x0,[x9]; ret', 'x1', stop='frameAddress')
case('index_access', 'ldr x0,[sp,x1]; ret', 'x1', stop='frameAddress')
case('index_is_frame', 'mov x1,sp; ldr x0,[x2,x1]; ret', 'x2', stop='frameAddress')
case('constant_frame', 'sub sp,sp,#16; mov x9,sp; str x21,[x9]; ldr x0,[x9]; add sp,sp,#16; ret', 'x21')
case('ordinary_index', 'ldr x0,[x1,x2,lsl #3]; ret', 'x1 x2')
case('caller_stack', 'ldr x0,[sp]; ret', stop='callerStack')
case('misaligned', 'sub sp,sp,#8; ret', stop='frameAddress')
case('writeback', 'sub sp,sp,#16; str x19,[sp,#8]; mov x9,sp; str xzr,[x9],#8; str xzr,[x9]; '
     'ldr x19,[sp,#8]; add sp,sp,#16; ret', lost='x19')
case('partial_release', 'sub sp,sp,#32; stur x19,[sp,#12]; add sp,sp,#16; ldr w0,[sp]; '
     'add sp,sp,#16; ret', stop='partialSave')
case('partial_write', 'str x19,[sp,#-16]!; str wzr,[sp,#4]; ldr x19,[sp],#16; ret', stop='partialSave')
case('reuse', 'sub sp,sp,#16; str x19,[sp]; add sp,sp,#16; sub sp,sp,#16; ldr x0,[sp]; '
     'add sp,sp,#16; ret', stop='uninitializedFrame')
case('uninitialized_borrow', 'stp x29,x30,[sp,#-32]!; add x0,sp,#16; bl Lload_first; '
     'ldp x29,x30,[sp],#32; ret', stop='uninitializedFrame')
case('escape', 'mov x9,sp; str x9,[x0]; ret', 'x0', stop='frameEscape')
case('propagate', 'stp x29,x30,[sp,#-16]!; bl Lentry_d18; ldp x29,x30,[sp],#16; ret', 'v18')
case('tail', 'b Lentry_d19', 'v19')
case('direct_return', 'str x30,[sp,#-16]!; bl Lplain; add x0,x0,#1; ldr x30,[sp],#16; ret', 'x0')
case('no_link_save', 'bl Lplain; ret', stop='returnState')
case('bad_return', 'ret x10', stop='returnState')
case('bad_stack_return', 'sub sp,sp,#16; ret', stop='returnState')
case('unknown_callee', 'bl Lframe_loss; ret', stop='calleeUnknown')
case('indirect', 'blr x9; ret', 'x9', stop='indirectCall')
case('unresolved_jump', 'br x10', 'x10', stop='indirectBranch')
case('cycle_a', 'bl Lcycle_b; ret', stop='dependencyCycle')
case('cycle_b', 'b Lcycle_a', stop='dependencyCycle')
case('depends_on_cycle', 'b Lcycle_a', stop='dependencyCycle')
case('self_call', 'bl Lself_call; ret', stop='dependencyCycle')
case('ignored_dead_code', 'ret; bl Lcycle_a')
case('local_loop', 'cbnz x0,Llocal_loop; ret', 'x0')
case('trap', 'brk #0', reason='noReturn')
case('data', 'ret', stop='dataInCode')
case('refused_word', '.long 0xffffffff; ret', stop='instruction')
case('no_fallthrough', 'nop', stop='outsideFunction')


def assembly():
    lines = ['.text', '.p2align 2']
    for label, (source, _) in CASES.items():
        lines += [f'.globl _{label}', f'_{label}:', f'L{label}:']
        lines += [f'    {op}' for op in source.split('; ')]
    return '\n'.join(lines) + '\n'


if __name__ == '__main__' and sys.argv[1:] == ['--assembly']:
    print(assembly(), end='')


class Image(B.Image):
    """Two extra commands after the regular fixture header."""

    def _commands_size(self, used):
        return super()._commands_size(used) + 32

    def _header(self, used, extent, placed, commands_size, fixups_size):
        data = bytearray(super()._header(used, extent, placed, commands_size - 32, fixups_size))
        count, size = struct.unpack_from('<II', data, 16)
        struct.pack_into('<II', data, 16, count + 2, size + 32)
        struct.pack_into('<I', data, 32 + 72 + 64, 0x80000400)  # __TEXT,__text instructions
        return data + struct.pack('<8I', 0x26, 16, 0, 0, 0x29, 16, 0, 0)


def uleb(number):
    while number >= 128:
        yield (number & 127) | 128
        number >>= 7
    yield number


def image(functions):
    made = Image(pointer_format=None)
    text = made.section('__TEXT', '__text', 4)
    for name, words in functions.items():
        text.label(name).u32(*words)
    built = made.build()
    data = bytearray(built.data)
    position = struct.unpack_from('<I', data, 20)[0]
    previous, starts = B.BASE, bytearray()
    for name in functions:
        start = built.addresses[name]
        starts.extend(uleb(start - previous))
        previous = start
    starts.append(0)
    entries = struct.pack('<IHH', built.offsets['data'], 4, 1) if 'data' in functions else b''
    for blob in [starts, entries]:
        struct.pack_into('<II', data, position + 8, len(data), len(blob))
        data += blob
        data += bytes(-len(data) % 8)
        position += 16
    linkedit = 32 + 72 + 80
    start = struct.unpack_from('<Q', data, linkedit + 40)[0]
    struct.pack_into('<Q', data, linkedit + 48, len(data) - start)
    return bytes(data), built.addresses


def document(data, addresses, answers):
    if list(addresses) != list(answers):
        raise ValueError('Functions and worked answers must agree in order')
    rows = [dict(address=M.hexadecimal(address), **answers[name]) for name, address in addresses.items()]
    return {'kind': 'airs.swift-function-registers', 'model': 'swift-function-registers-v1',
            'schemaVersion': 1, 'image': M.Reader(data, pointers=2).document()['image'],
            'counts': {'functions': len(rows),
                       **{k + 'Complete': sum(r[k]['state'] == 'complete' for r in rows)
                          for k in ('preservation', 'inputs')}},
            'functions': rows}


def write_group(stem, functions, answers):
    data, addresses = image(functions)
    wanted = document(data, addresses, answers)
    print(stem, wanted['counts'])
    (HERE / 'images' / (stem + '.macho')).write_bytes(data)
    (HERE / 'expected' / (stem + '.json')).write_bytes(M.canonical(wanted))


def write(work):
    compiler = load('register_compiler', HERE / 'compiler.py')
    samples = json.loads((HERE / 'compiler.json').read_text())
    code = compiler.bodies((work / 'hand.nm').read_text(), (work / 'hand.txt').read_text())
    for stem, functions, answers in [
        ('compiled-registers', {n: row['words'] for n, row in samples.items()},
         {n: expected(' '.join(row['liveIns'])) for n, row in samples.items()}),
        ('synthetic-registers', code, {n: row for n, (_, row) in CASES.items()})
    ]:
        write_group(stem, functions, answers)


if __name__ == '__main__' and sys.argv[1:2] == ['--write']:
    write(Path(sys.argv[2]))
if __name__ == '__main__' and sys.argv[1:] == ['--frames']:
    records = json.loads((HERE / 'frames.json').read_text())
    write_group('frame-registers', {n: row['words'] for n, row in records.items()},
                {n: expected(' '.join(row['liveIns'])) for n, row in records.items()})
