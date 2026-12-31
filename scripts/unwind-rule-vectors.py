#!/usr/bin/env python3
"""Shared vectors for the unwind register rules.

`write` assembles owned directives and takes every expected rule from the
assembler, the linker and llvm-dwarfdump, never from AIRS's own readers.
Malformed records are literal bytes with a stated refusal. `check` builds the
assembled vectors again and compares the Python reader with them.
Nothing that is assembled is run.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / 'native/Tests/AIRSCoreTests/Fixtures/unwind-rules.json'
FORMAT = 'airs-unwind-rules-v1'
TARGET = 'arm64-apple-macos27'

# In the order the compact format stores them.
PAIRS = (('w19', 'w20'), ('w21', 'w22'), ('w23', 'w24'), ('w25', 'w26'), ('w27', 'w28'),
         ('b8', 'b9'), ('b10', 'b11'), ('b12', 'b13'), ('b14', 'b15'))


def dwarf_number(name):
    """DWARF for the Arm 64-bit Architecture: x0 to x30 are 0 to 30, SP is 31, v0 is 64."""
    if name.lower() == 'wsp':
        return 31
    return int(name[1:]) + (64 if name[0] in 'bB' else 0)


def run(*command):
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise SystemExit(f'{command[1] if command[0] == "xcrun" else command[0]} failed: {result.stderr.strip()}')
    return result.stdout


def function(name, directives, size=4):
    return '\n'.join((f'_{name}:', '.cfi_startproc', *directives, f'.space {size}', '.cfi_endproc', ''))


def compact_vectors(directory):
    """Every pair combination: the assembler gives a compact encoding only when the
    stated offsets are the ones the format implies, and a DWARF reference otherwise."""
    expected, source = [], ['.text', '.p2align 2']
    for selection in range(1 << len(PAIRS)):
        directives = ['.cfi_def_cfa w29, 16', '.cfi_offset w30, -8', '.cfi_offset w29, -16']
        saved, offset = {29: -16, 30: -8}, -24
        for index, pair in enumerate(PAIRS):
            if selection >> index & 1:
                for register in pair:
                    directives.append(f'.cfi_offset {register}, {offset}')
                    saved[dwarf_number(register)] = offset
                    offset -= 8
        expected.append(([29, 16], saved))
        source.append(function(f'frame{selection}', directives))
    for size in (16, 32, 48, 4096, 65520):
        expected.append(([31, size], {}))
        source.append(function(f'frameless{size}', [f'.cfi_def_cfa_offset {size}']))
    (directory / 'compact.s').write_text('\n'.join(source) + '\n.subsections_via_symbols\n')
    run('xcrun', 'clang', '-target', TARGET, '-c', str(directory / 'compact.s'), '-o', str(directory / 'compact.o'))
    text = run('xcrun', 'llvm-objdump', '--unwind-info', str(directory / 'compact.o'))
    encodings = [int(value, 16) for value in re.findall(r'compact encoding:\s+0x([0-9a-f]{8})', text)]
    if len(encodings) != len(expected) or len(set(encodings)) != len(expected):
        raise SystemExit('The assembler did not give one distinct encoding per function')
    if any(encoding >> 24 not in (2, 4) for encoding in encodings):
        raise SystemExit('The assembler did not accept a stated layout as compact')
    return [{'encoding': encoding, 'frame': frame, 'saved': {str(k): v for k, v in sorted(saved.items())}}
            for encoding, (frame, saved) in zip(encodings, expected)]


# Programs the readers support. Each `.space` in a program is owned filler text.
PROGRAMS = {
    'pairs_below_the_frame_record': (
        '.space 4', '.cfi_def_cfa_offset 96', '.space 16', '.cfi_def_cfa w29, 16',
        '.cfi_offset w30, -8', '.cfi_offset w29, -16', '.cfi_offset b8, -24', '.cfi_offset b9, -32',
        '.cfi_offset w19, -40', '.cfi_offset w20, -48', '.space 64',
        '.cfi_def_cfa wsp, 96', '.space 12', '.cfi_def_cfa_offset 0',
        '.cfi_restore w30', '.cfi_restore w29', '.cfi_restore b8', '.cfi_restore b9',
        '.cfi_restore w19', '.cfi_restore w20'),
    'single_registers': (
        '.space 4', '.cfi_def_cfa_offset 64', '.cfi_offset w30, -16', '.cfi_offset w28, -40', '.cfi_offset b15, -64'),
    'every_register': (
        '.space 4', '.cfi_def_cfa_offset 160',
        *(f'.cfi_offset {register}, {-8 * (index + 1)}' for index, register in
          enumerate([f'b{n}' for n in range(8, 16)] + [f'w{n}' for n in range(19, 31)]))),
    'remembered_states': (
        '.space 4', '.cfi_def_cfa_offset 32', '.cfi_offset b10, -8', '.cfi_remember_state',
        '.space 4', '.cfi_def_cfa_offset 48', '.cfi_offset b11, -24', '.cfi_remember_state',
        '.space 4', '.cfi_restore b10', '.cfi_def_cfa_offset 0', '.space 4', '.cfi_restore_state',
        '.space 4', '.cfi_restore_state'),
    'undefined_and_same_value': (
        '.space 4', '.cfi_def_cfa_offset 16', '.cfi_offset b12, -8', '.cfi_offset w21, -16', '.space 4',
        '.cfi_undefined b12', '.cfi_undefined w21', '.cfi_undefined w22', '.space 4',
        '.cfi_same_value b12', '.cfi_same_value w21', '.space 4', '.cfi_offset w22, -16'),
    'frame_register_changes': (
        '.space 4', '.cfi_def_cfa_offset 32', '.space 4', '.cfi_def_cfa_register w29', '.space 4',
        '.cfi_def_cfa_offset 16', '.space 4', '.cfi_def_cfa_register wsp'),
    'long_advances': (
        '.space 60', '.cfi_def_cfa_offset 16', '.space 64', '.cfi_def_cfa_offset 32', '.space 252',
        '.cfi_def_cfa_offset 48', '.space 256', '.cfi_def_cfa_offset 64', '.space 65532',
        '.cfi_def_cfa_offset 80', '.space 65536', '.cfi_def_cfa_offset 524272'),
    'after_the_refusals': ('.space 4', '.cfi_def_cfa_offset 16', '.cfi_offset b9, -16'),
}

# Programs they do not support, in the same table as the ones above.
REFUSED = {
    'saved_x8': (('.space 4', '.cfi_def_cfa_offset 16', '.cfi_offset w8, -8'), 'unsupported_register'),
    'saved_v16': (('.space 4', '.cfi_def_cfa_offset 16', '.cfi_offset b16, -8'), 'unsupported_register'),
    'frame_in_x19': (('.space 4', '.cfi_def_cfa w19, 16'), 'unsupported_register'),
    'signed_return_address': (('.space 4', '.cfi_negate_ra_state'), 'unsupported_opcode'),
    'register_in_register': (('.space 4', '.cfi_register w19, w20'), 'unsupported_opcode'),
}


def parse_rows(text):
    """The function records of llvm-dwarfdump --eh-frame, by record offset."""
    records, current = {}, None
    for line in text.splitlines():
        header = re.match(r'([0-9a-f]{8}) [0-9a-f]{8} [0-9a-f]{8} (CIE|FDE)(?:.*pc=([0-9a-f]+)\.\.\.([0-9a-f]+))?', line)
        if header:
            current = None
            if header[2] == 'FDE':
                current = {'offset': int(header[1], 16), 'start': int(header[3], 16), 'end': int(header[4], 16), 'rows': []}
                records[current['offset']] = current
            continue
        row = re.fullmatch(r'\s+0x([0-9a-f]+): CFA=(\w+?)(?:\+(\d+))?(?:: (.*))?', line)
        if not row or current is None:
            continue
        if row[2] not in ('WSP', 'W29'):    # an expression or register the readers refuse
            continue
        saved, undefined = {}, []
        for rule in (row[4] or '').split(', ') if row[4] else ():
            slot = re.fullmatch(r'(\w+)=\[CFA-(\d+)\]', rule)
            name, _, other = rule.partition('=')
            if slot:
                saved[dwarf_number(slot[1])] = -int(slot[2])
            elif other == 'undefined':
                undefined.append(dwarf_number(name))
            elif other != 'same':
                break
        current['rows'].append([int(row[1], 16), [dwarf_number(row[2]), int(row[3] or 0)],
                                {str(k): v for k, v in sorted(saved.items())}, sorted(undefined)])
    return records


def assembled_table(directory):
    names = [*list(PROGRAMS)[:-1], *REFUSED, 'after_the_refusals']
    source = ['.text', '.p2align 2']
    for name in names:
        directives = PROGRAMS.get(name) or REFUSED[name][0]
        source.append(function(name, directives))
    path = directory / 'table'
    path.with_suffix('.s').write_text('\n'.join(source) + '\n.subsections_via_symbols\n')
    run('xcrun', '--sdk', 'macosx', 'clang', '-target', TARGET, '-dynamiclib', '-femit-dwarf-unwind=always',
        '-Wl,-exported_symbols_list,/dev/null', str(path.with_suffix('.s')), '-o', str(path))
    records = parse_rows(run('xcrun', 'llvm-dwarfdump', '--eh-frame', str(path)))
    headers = run('xcrun', 'llvm-objdump', '--section-headers', str(path))
    address = int(re.search(r'__eh_frame\s+[0-9a-f]+\s+([0-9a-f]+)', headers)[1], 16)
    dump = run('xcrun', 'llvm-objdump', '-s', '--section=__eh_frame', str(path))
    section = bytes.fromhex(''.join(line[1 + len(line.split()[0]) + 1:][:35].replace(' ', '')
                                    for line in dump.splitlines() if re.match(r' [0-9a-f]+ [0-9a-f]{8}', line)))
    symbols = {name: int(value, 16) for value, name in
               re.findall(r'^([0-9a-f]+) \w _(\w+)$', run('xcrun', 'nm', str(path)), re.M)}
    by_start = {record['start']: record for record in records.values()}
    result = []
    for name in names:
        record = by_start.get(symbols[name])
        if record is None:
            raise SystemExit(f'The linker kept no DWARF record for {name}')
        if name in REFUSED:
            record = {key: record[key] for key in ('offset', 'start', 'end')} | {'refusal': REFUSED[name][1]}
        result.append({'name': name} | record)
    if len(result) != len(records):
        raise SystemExit('The table holds an unexpected record')
    return {'name': 'assembled', 'address': address, 'section': section.hex(), 'records': result}


# Hand-written records. The section is at 0x10000 and the function at 0x20000.
CIE = bytes.fromhex('10000000' '00000000' '017a5200' '01781e01' '100c1f00')
SECTION, FUNCTION = 0x10000, 0x20000


def record(body):
    return len(body).to_bytes(4, 'little') + body


def fde(program, at=len(CIE), start=FUNCTION, size=64, augmentation=b'\0'):
    return record((at + 4).to_bytes(4, 'little')
                  + ((start - (SECTION + at + 8)) % (1 << 64)).to_bytes(8, 'little')
                  + size.to_bytes(8, 'little') + augmentation + program)


def written_tables():
    tables = []

    def table(name, section, *records, refusal=None, address=SECTION):
        entry = {'name': name, 'address': address, 'section': section.hex()}
        tables.append(entry | ({'refusal': refusal} if refusal else {'records': list(records)}))

    def one(name, program, refusal=None, rows=None, size=64):
        entry = {'name': name, 'offset': len(CIE), 'start': FUNCTION, 'end': FUNCTION + size}
        table(name, CIE + fde(program, size=size), entry | ({'refusal': refusal} if refusal else {'rows': rows}))

    entry_row = [FUNCTION, [31, 0], {}, []]
    one('empty_program', b'', rows=[entry_row])
    one('fixed_width_advances', bytes.fromhex('0204' '0e10' '030400' '0e20' '0404000000' '0e30'),
        rows=[entry_row, [FUNCTION + 4, [31, 16], {}, []], [FUNCTION + 8, [31, 32], {}, []],
              [FUNCTION + 12, [31, 48], {}, []]])
    one('extended_opcodes_name_general_registers_too', bytes.fromhex('05' '13' '02' '44' '06' '13'),
        rows=[[FUNCTION, [31, 0], {'19': -16}, []], [FUNCTION + 4, [31, 0], {}, []]])
    one('padded_number', bytes.fromhex('0e' '90808000'), rows=[[FUNCTION, [31, 16], {}, []]])
    one('advance_to_the_end', bytes.fromhex('02' '40'), rows=[entry_row, [FUNCTION + 64, [31, 0], {}, []]])
    one('largest_offset', bytes.fromhex('0e' '8080808008'), rows=[[FUNCTION, [31, 1 << 31], {}, []]])
    one('offset_above_the_limit', bytes.fromhex('0e' '8180808008'), 'offset_limit')
    one('largest_saved_offset', bytes.fromhex('93' '8080808001'), rows=[[FUNCTION, [31, 0], {'19': -(1 << 31)}, []]])
    one('saved_offset_above_the_limit', bytes.fromhex('93' '8180808001'), 'offset_limit')
    one('saved_offset_of_64_bits', bytes.fromhex('93' 'ffffffffffffffffff01'), 'offset_limit')
    one('number_above_64_bits', bytes.fromhex('0e' '80808080808080808002'), 'malformed_program')
    one('number_without_end', bytes.fromhex('0e' '80808080808080808080' '00'), 'malformed_program')
    one('truncated_number', bytes.fromhex('0e80'), 'malformed_program')
    one('truncated_advance', bytes.fromhex('0304'), 'malformed_program')
    one('missing_offset', bytes.fromhex('0548'), 'malformed_program')
    one('empty_advance', b'\x40', 'malformed_program')
    one('unaligned_advance', b'\x42', 'malformed_program')
    one('advance_past_the_end', bytes.fromhex('02' '44'), 'malformed_program')
    one('restore_without_state', b'\x0b', 'malformed_program')
    one('restore_state_twice', bytes.fromhex('0a0b0b'), 'malformed_program')
    one('states_at_the_limit', b'\x0a' * 64, rows=[entry_row])
    one('states_above_the_limit', b'\x0a' * 65, 'program_limit')
    one('rows_at_the_limit', b'\x44' * 4095, size=16384,
        rows=[[FUNCTION + 4 * index, [31, 0], {}, []] for index in range(4096)])
    one('rows_above_the_limit', b'\x44' * 4096, 'program_limit', size=16384)
    one('refusal_after_valid_rows', bytes.fromhex('44' '0e10' '44' '2d'), 'unsupported_opcode')
    one('frame_expression', bytes.fromhex('0f' '02' '8f00'), 'unsupported_opcode')
    one('register_expression', bytes.fromhex('10' '13' '02' '8f00'), 'unsupported_opcode')
    one('vendor_opcode', b'\x3f', 'unsupported_opcode')
    one('saved_stack_pointer', bytes.fromhex('9f' '01'), 'unsupported_register')
    one('saved_d7', bytes.fromhex('05' '47' '01'), 'unsupported_register')
    one('saved_v16', bytes.fromhex('05' '50' '01'), 'unsupported_register')
    one('restored_x18', b'\xd2', 'unsupported_register')
    one('frame_in_x30', bytes.fromhex('0d' '1e'), 'unsupported_register')

    good = {'name': 'good', 'offset': len(CIE), 'start': FUNCTION, 'end': FUNCTION + 64, 'rows': [entry_row]}
    whole = CIE + fde(b'')
    table('selection', whole, good,
          {'name': 'common_record', 'offset': 0, 'start': FUNCTION, 'end': FUNCTION + 64, 'refusal': 'no_record'},
          {'name': 'inside_a_record', 'offset': len(CIE) + 4, 'start': FUNCTION, 'end': FUNCTION + 64, 'refusal': 'no_record'},
          {'name': 'shorter_function', 'offset': len(CIE), 'start': FUNCTION, 'end': FUNCTION + 60, 'refusal': 'extent_mismatch'},
          {'name': 'later_function', 'offset': len(CIE), 'start': FUNCTION + 4, 'end': FUNCTION + 64, 'refusal': 'extent_mismatch'})
    second = len(whole)
    third = second + len(fde(b''))
    table('overlap', whole + fde(b'', at=second, start=FUNCTION + 60, size=8) + fde(b'', at=third, start=FUNCTION + 68),
          {key: good[key] for key in ('name', 'offset', 'start', 'end')} | {'refusal': 'overlapping_records'},
          {'name': 'second', 'offset': second, 'start': FUNCTION + 60, 'end': FUNCTION + 68, 'refusal': 'overlapping_records'},
          {'name': 'third', 'offset': third, 'start': FUNCTION + 68, 'end': FUNCTION + 132,
           'rows': [[FUNCTION + 68, [31, 0], {}, []]]})
    copy = fde(bytes(4), at=second)
    first = {key: good[key] for key in ('name', 'offset', 'start', 'end')}
    again = {'name': 'again', 'offset': second, 'start': good['start'], 'end': good['end']}
    table('exact_repeat', whole + copy, good, again | {'rows': good['rows']})
    head = whole + CIE
    table('repeat_with_a_copied_common_record', head + fde(b'', at=len(head)).replace(
          (len(head) + 4).to_bytes(4, 'little'), (len(head) + 4 - second).to_bytes(4, 'little'), 1),
          good, again | {'offset': len(head), 'rows': good['rows']})
    other = fde(bytes.fromhex('0e10'), at=second)
    table('repeat_with_another_program', whole + other, first | {'refusal': 'overlapping_records'},
          again | {'refusal': 'overlapping_records'})
    table('repeat_beside_another_program', whole + copy + fde(bytes.fromhex('0e10'), at=second + len(copy)),
          first | {'refusal': 'overlapping_records'}, again | {'refusal': 'overlapping_records'},
          {'name': 'other', 'offset': second + len(copy), 'start': good['start'], 'end': good['end'],
           'refusal': 'overlapping_records'})
    table('end_marker', whole + bytes(8), good)
    table('empty_section', b'', {'name': 'none', 'offset': 0, 'start': FUNCTION, 'end': FUNCTION + 64, 'refusal': 'no_record'})

    def common(program):
        return record(bytes(4) + bytes.fromhex('017a520001781e0110') + program)

    def with_common(name, program, own, result):
        head = common(program)
        table(name, head + fde(own, at=len(head)),
              {'name': name, 'offset': len(head), 'start': FUNCTION, 'end': FUNCTION + 64} | result)

    with_common('common_rules_are_restored', bytes.fromhex('0c1f00' '9301' '0748'),
                bytes.fromhex('9302' '054803' '44' 'd3' '0648'),
                {'rows': [[FUNCTION, [31, 0], {'19': -16, '72': -24}, []], [FUNCTION + 4, [31, 0], {'19': -8}, [72]]]})
    with_common('frame_address_from_the_function', b'', bytes.fromhex('0c1d10'), {'rows': [[FUNCTION, [29, 16], {}, []]]})
    with_common('no_frame_address', b'', b'', {'refusal': 'no_frame_address'})
    with_common('offset_without_frame_address', b'', bytes.fromhex('0e10'), {'refusal': 'no_frame_address'})
    with_common('unsupported_common_program', bytes.fromhex('0c1f00' '2d'), b'', {'refusal': 'unsupported_opcode'})
    for name, program in (('advance', '44'), ('fixed_advance', '0204'), ('restore', 'd3'),
                          ('extended_restore', '0613'), ('remember', '0a'), ('restore_state', '0b')):
        with_common(f'common_{name}', bytes.fromhex('0c1f00' + program), b'', {'refusal': 'malformed_program'})

    malformed, unsupported = 'malformed_table', 'unsupported_table'
    table('truncated_length', whole + b'\1', refusal=malformed)
    table('length_past_the_section', whole + bytes.fromhex('08000000' '00000000'), refusal=malformed)
    table('length_without_identifier', whole + bytes.fromhex('02000000' '0000'), refusal=malformed)
    table('dwarf64', whole + bytes.fromhex('ffffffff' '0400000000000000' '00000000'), refusal=malformed)
    table('bytes_after_the_end_marker', whole + bytes.fromhex('0000000001'), refusal=malformed)
    table('no_common_record', fde(b'', at=0), refusal=malformed)
    table('common_record_is_a_function_record', whole + record((len(fde(b'')) + 4).to_bytes(4, 'little') + bytes(17)),
          refusal=malformed)
    table('empty_range', CIE + fde(b'', size=0), refusal=malformed)
    table('unaligned_start', CIE + fde(b'', start=FUNCTION + 2), refusal=malformed)
    table('unaligned_size', CIE + fde(b'', size=6), refusal=malformed)
    table('range_past_the_address_space', CIE + fde(b'', size=(1 << 64) - FUNCTION), refusal=malformed)
    table('start_below_zero', CIE + fde(b'', start=-4), refusal=malformed)
    table('header_cut_short', CIE + record((len(CIE) + 4).to_bytes(4, 'little') + bytes(12)), refusal=malformed)
    table('section_past_the_address_space', whole, refusal=malformed, address=(1 << 64) - 8)
    table('function_language_data', CIE + fde(b'', augmentation=b'\1\0'), refusal=unsupported)
    for name, layout in (('version_3', '037a520001781e0110'), ('personality', '017a504c5200017800'),
                         ('code_alignment', '017a520004781e0110'), ('data_alignment', '017a5200017c1e0110'),
                         ('return_register', '017a520001781d0110'), ('pointer_encoding', '017a520001781e011b'),
                         ('short_layout', '017a5200')):
        table(f'common_{name}', record(bytes(4) + bytes.fromhex(layout)), refusal=unsupported)
    return tables


REFUSED_ENCODINGS = (
    (0, 'no_rule'), (0x80000000, 'no_rule'), (0x00000001, 'unsupported_mode'), (0x01000000, 'unsupported_mode'), (0x05000000, 'unsupported_mode'),
    (0x0f000000, 'unsupported_mode'), (0x03000014, 'dwarf_reference'), (0x02001001, 'unsupported_bits'),
    (0x02001100, 'unsupported_bits'), (0x04000020, 'unsupported_bits'), (0x04001000, 'unsupported_bits'),
    (0x04800000, 'unsupported_bits'))


def line(entry):
    return '  ' + json.dumps(entry, separators=(',', ':'))


def write():
    with tempfile.TemporaryDirectory() as directory:
        compact = compact_vectors(Path(directory))
        tables = [assembled_table(Path(directory)), *written_tables()]
    compact.append({'encoding': 0xf4000101, 'frame': [29, 16],
                    'saved': {'19': -24, '20': -32, '29': -16, '30': -8, '72': -40, '73': -48}})
    compact += [{'encoding': encoding, 'refusal': code} for encoding, code in REFUSED_ENCODINGS]
    VECTORS.write_text(f'{{"format":"{FORMAT}",\n"compact":[\n' + ',\n'.join(map(line, compact))
                       + '\n],\n"tables":[\n' + ',\n'.join(map(line, tables)) + '\n]}\n', encoding='utf-8')
    print(f'{len(compact)} encodings, {len(tables)} tables')


def differences(rules, compact, tables):
    """What a reader with this module's interface does differently from the vectors."""
    found = []

    def given(rule):
        return [rule.cfa_register, rule.cfa_offset], {str(k): v for k, v in rule.saved}, list(rule.undefined)

    def outcome(action):
        try:
            return action()
        except rules.RuleRefusal as refusal:
            return refusal.code

    for entry in compact:
        expected = entry.get('refusal') or (entry['frame'], entry['saved'], [])
        actual = outcome(lambda: given(rules.compact_rule(entry['encoding'])))
        if actual != expected:
            found.append((hex(entry['encoding']), expected, actual))
    for entry in tables:
        table = outcome(lambda: rules.FrameTable(bytes.fromhex(entry['section']), entry['address']))
        if isinstance(table, str) or 'refusal' in entry:
            if table != entry.get('refusal'):
                found.append((entry['name'], entry.get('refusal'), table))
            continue
        for item in entry['records']:
            expected = item.get('refusal') or item['rows']
            actual = outcome(lambda: [[pc, *given(rule)] for pc, rule in
                                      table.rows(item['offset'], item['start'], item['end'])])
            if actual != expected:
                found.append((f'{entry["name"]}/{item["name"]}', expected, actual))
    return found


def check():
    sys.path.insert(0, str(ROOT / 'src'))
    from airs import unwind_rules
    with tempfile.TemporaryDirectory() as directory:
        compact, table = compact_vectors(Path(directory)), assembled_table(Path(directory))
    found = differences(unwind_rules, compact, [table])
    committed = json.loads(VECTORS.read_text(encoding='utf-8'))['compact']
    found += [(hex(entry['encoding']), 'an entry in the file', 'another or none') for entry in compact
              if entry not in committed]
    for item in found[:20]:
        print(*item, sep='\n  ')
    print(f'{len(compact)} encodings and {len(table["records"])} records, {len(found)} differences')
    return 1 if found else 0


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('write', 'check'))
    return write() if parser.parse_args(arguments).command == 'write' else check()


if __name__ == '__main__':
    sys.exit(main())
