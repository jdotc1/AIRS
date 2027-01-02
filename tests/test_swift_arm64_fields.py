"""The decoder module of the Swift reference readers, and the rule that no reader takes a field itself.

Every function of scripts/swift_arm64_fields.py is held against llvm-objdump: against the operand text in
tests/fixtures/swift_instruction_operands.txt, or, for the questions about registers used, against the
recorded fields in tests/fixtures/swift_instruction_fields.txt. Both are written by
scripts/gen-swift-instruction-fields.py. A function without an expectation here fails the test.
"""
from __future__ import annotations

import ast
import importlib.util
import inspect
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACE = 0x100000000


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


W = _load('swift_arm64_fields', ROOT / 'scripts/swift_arm64_fields.py')
A = _load('arm64_effects', ROOT / 'src/airs/arm64_effects.py')

SKIP = object()  # this row says nothing about the function
CONDITIONS = ('eq', 'ne', 'hs', 'lo', 'mi', 'pl', 'vs', 'vc', 'hi', 'ls', 'ge', 'lt', 'gt', 'le', 'al', 'nv')
PAC = re.compile(r'(pac|aut)[id]z?[ab]$|xpac[id]$')
AUTHENTICATION = re.compile(r'aut[id]z?[ab]$')
HINTS = ('hint', 'nop', 'yield', 'wfe', 'wfi', 'sev', 'sevl', 'bti', 'esb', 'psb', 'tsb', 'csdb', 'dgh', 'clrbhb',
         'chkfeat', 'pacia1716', 'pacib1716', 'autia1716', 'autib1716', 'paciaz', 'paciasp', 'pacibz',
         'pacibsp', 'autiaz', 'autiasp', 'autibz', 'autibsp', 'xpaclri', 'stshh', 'gcsb')


def number(text):
    """The number of a general register, 31 for SP and the zero register, else None."""
    found = re.fullmatch(r'[xw](\d+|zr)|w?sp', text)
    if not found:
        return None
    return 31 if found.group(1) in (None, 'zr') else int(found.group(1))


def wide(text):
    return text == 'sp' or text.startswith('x')


def value(text):
    return int(text.lstrip('#'), 0)


class Row:
    def __init__(self, line):
        word, self.name, *rest = line.split(' ', 2)
        self.word = int(word, 16)
        self.text = rest[0].strip() if rest else ''
        self.ops = [item.strip() for item in re.findall(r'\[[^\]]*\]!?|\{[^}]*\}|[^,\[\{]+', self.text)]

    def reg(self, index):
        return number(self.ops[index]) if index < len(self.ops) else None

    def inside(self):
        """The parts of the address in brackets, or []."""
        found = re.search(r'\[([^\]]*)\]', self.text)
        return [item.strip() for item in found.group(1).split(',')] if found else []

    def distance(self):
        found = re.search(r'\.([+-]\d+)$', self.text)
        return int(found.group(1)) if found else None

    def immediate(self, x=None):
        """(Rd, Rn, the immediate, whether shifted) of an add or subtract with an immediate, else None."""
        if self.name not in ('add', 'adds', 'sub', 'subs') or len(self.ops) < 3 or not self.ops[2].startswith('#'):
            return None
        if x is not None and wide(self.ops[1]) != x:
            return None
        return self.reg(0), self.reg(1), value(self.ops[2]), len(self.ops) > 3 and self.ops[3] != 'lsl #0'

    def register_form(self):
        """(first, second, third operand, the shift or extension or '') of three registers, else None."""
        if len(self.ops) < 3 or None in (self.reg(0), self.reg(1), self.reg(2)):
            return None
        return (*self.ops[:3], self.ops[3] if len(self.ops) > 3 else '')


THREE = ('add', 'adds', 'sub', 'subs', 'and', 'orr', 'eor', 'csel', 'csinc', 'madd', 'msub', 'sdiv', 'udiv', 'extr')
TWO = THREE + ('sbfm', 'ubfm', 'bfm')
SINGLE = ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh', 'ldrsb', 'ldrsh', 'ldrsw', 'ldur', 'stur')
PAIR = ('ldp', 'stp', 'ldpsw', 'ldnp', 'stnp')


def _rd(row):
    first = row.reg(0)
    return first if first is not None and row.name in TWO + SINGLE + PAIR + ('movz', 'movk', 'adr', 'adrp') else SKIP


def _rn(row):
    if row.name in TWO and row.reg(1) is not None:
        return row.reg(1)
    inside = row.inside()
    return number(inside[0]) if row.name in SINGLE + PAIR and inside else SKIP


def _ra(row):
    if row.name in ('madd', 'msub'):
        return row.reg(3)
    return row.reg(1) if row.name in PAIR and row.reg(1) is not None else SKIP


def _rm(row):
    if row.name in THREE and row.reg(2) is not None:
        return row.reg(2)
    inside = row.inside()
    if row.name in SINGLE and len(inside) > 1 and number(inside[1]) is not None:
        return number(inside[1])
    return SKIP


def _is_x_form(row):
    return int(wide(row.ops[0])) if row.name in TWO and row.reg(0) is not None else SKIP


def _pick(row, names, answer):
    return answer() if row.name in names else None


# With `-M no-aliases` the disassembler still prints `mov` for an immediate of MOVZ, MOVN or ORR. It does so for
# ORR only where neither of the other two can give the value.
def _moved_orr(row):
    """The immediate of `mov Wd, #value` that is an ORR, else None."""
    if row.name != 'mov' or not row.ops[1].startswith('#') or wide(row.ops[0]):
        return None
    given = value(row.ops[1]) & 0xFFFFFFFF
    single = any(not given & ~(0xFFFF << shift) or not (given ^ 0xFFFFFFFF) & ~(0xFFFF << shift)
                 for shift in (0, 16))
    return None if single else given


def _orr_w_zero(row):
    if row.name == 'orr' and row.ops[0].startswith('w') and row.ops[1] == 'wzr' and row.ops[2].startswith('#'):
        return value(row.ops[2])
    return _moved_orr(row)


def _movz_unshifted(row):
    if row.name == 'movz':
        return len(row.ops) == 2 or row.ops[2] == 'lsl #0'
    return row.name == 'mov' and row.ops[1].startswith('#') and 0 <= value(row.ops[1]) <= 0xFFFF


def _adds_x(row):
    found = row.immediate(x=True)
    if found is None or row.name not in ('add', 'sub'):
        return None
    by = found[2] << (12 if found[3] else 0)
    return found[1], -by if row.name.startswith('sub') else by


def _immediate(row, name, x, shifted=False):
    found = row.immediate(x=x)
    if row.name != name or found is None or found[3] and not shifted:
        return None
    return found[:3]


def _any_shift(row):
    found = _immediate(row, 'add', True, shifted=True)
    return found and found[:2]


def _moved(row):
    form = row.register_form()
    if row.name != 'orr' or form is None or form[1] not in ('wzr', 'xzr') or form[3] not in ('', 'lsl #0'):
        return None
    return form


def _moved_x(row):
    form = _moved(row)
    return number(form[2]) if form and wide(form[0]) else None


def _moved_w(row):
    form = _moved(row)
    return (number(form[0]), number(form[2]), not wide(form[0])) if form else None


def _extended(form):
    """Whether three registers are the extended form: an extension is named, or SP is."""
    return form[3][:3] in ('uxt', 'sxt') or 'sp' in form[0] + form[1]


def _add_shifted(row):
    form = row.register_form()
    if (row.name != 'add' or form is None or not wide(form[2]) or not wide(form[0]) or _extended(form)
            or form[3] and not form[3].startswith('lsl')):
        return None
    return (*(number(item) for item in form[:3]), value(form[3][4:]) if form[3] else 0)


def _sub_shifted(row):
    form = row.register_form()
    return bool(row.name in ('sub', 'subs') and form and wide(form[2]) and not _extended(form)
                and not form[3].startswith('asr') and (wide(form[0]) or wide(form[1])))


def _sub_extended(row):
    form = row.register_form()
    if row.name not in ('sub', 'subs') or not form or not wide(form[1]) or not _extended(form):
        return False
    return not form[3].startswith('sxt')


def _clamped(row):
    ops = row.ops
    if row.name == 'csel' and ops[0] == ops[1] and ops[2:] == ['xzr', 'ls'] and ops[0].startswith('x'):
        return number(ops[0])
    return None


def _authenticated(row):
    if re.fullmatch(r'blra[ab]z?', row.name):
        return 'blr'
    return 'br' if re.fullmatch(r'bra[ab]z?', row.name) else None


def _modifier(row):
    if row.name in ('braa', 'brab', 'blraa', 'blrab'):
        return 1
    return 0 if row.name in ('br', 'blr', 'ret', 'braaz', 'brabz', 'blraaz', 'blrabz') else SKIP


def _register_offset(row):
    inside = row.inside()
    if row.name == 'rprfm':  # a prefetch of a range, encoded as a PRFM with a register offset
        return SKIP
    return bool(row.name in SINGLE + ('prfm',) and len(inside) > 1 and number(inside[1]) is not None)


def _literal(row):
    return row.distance() if row.name in ('ldr', 'ldrsw', 'prfm') and not row.inside() else SKIP


def _sign_extended(row):
    return SKIP if _literal(row) is SKIP else row.name in ('ldrsw', 'prfm')


def _constant_offset(row):
    """The parts in brackets when the offset is an immediate."""
    inside = row.inside()
    return inside if inside and (len(inside) == 1 or inside[1].startswith('#')) else None


def _loads_word(row):
    if row.name != 'ldr' or not row.ops[0].startswith('w'):
        return False
    return _constant_offset(row) is not None


def _loads_word_pair(row):
    return row.name == 'ldp' and row.ops[0].startswith('w') and row.ops[1].startswith('w')


def _table_load(row):
    inside = row.inside()
    if len(inside) < 2 or number(inside[1]) is None:
        return None
    first = row.ops[0]
    width = {'ldrb': 1, 'ldrh': 2, 'ldr': 4, 'ldrsb': 1, 'ldrsh': 2, 'ldrsw': 4}.get(row.name)
    signed = row.name.startswith('ldrs')
    if width is None or signed and not first.startswith('x') or not signed and not first.startswith('w'):
        return None
    # The disassembler shows the amount of every `lsl`, whether or not it is applied, so the scale is read
    # from the text for the extensions only. ASSEMBLED holds it for the rest.
    option = _option(row)
    scaled = int(len(inside) > 2 and '#' in inside[2]) if option != 3 else None
    return width, signed, number(first), number(inside[0]), number(inside[1]), option, scaled


def _option(row):
    inside = row.inside()
    if row.name not in SINGLE + ('prfm',) or len(inside) < 2 or number(inside[1]) is None:
        return SKIP
    kind = inside[2].split()[0] if len(inside) > 2 else 'lsl'
    return {'uxtw': 2, 'lsl': 3, 'sxtw': 6, 'sxtx': 7}[kind]


def _ldr_x(row):
    inside = _constant_offset(row)
    if row.name != 'ldr' or inside is None or not row.ops[0].startswith('x') or not row.text.endswith(']'):
        return None
    offset = value(inside[1]) if len(inside) > 1 else 0
    return (row.reg(0), number(inside[0]), offset // 8) if offset >= 0 else None


def _stub_literal(row):
    if row.name != 'ldr' or row.inside() or row.ops[0] != 'x16':
        return None
    return row.distance() // 4 % (1 << 19)


KEYS = {'autia': 'IA', 'autib': 'IB', 'autda': 'DA', 'autdb': 'DB'}
EXCLUSIVE = re.compile(r'(ld|st)(a|l|la|ll)?x?[rp][bh]?$|casp?a?l?[bh]?$')


def _branch_form(row):
    if not re.fullmatch(r'(br|blr)(a[ab]z?)?', row.name):
        return None
    return row.name, row.reg(0), row.reg(1) if row.name.endswith(('aa', 'ab')) else None


def _pac_form(row):
    if row.name in ('xpaci', 'xpacd'):
        return None, row.reg(0), None
    if not PAC.match(row.name):
        return None
    zero = row.name[-2] == 'z'
    return KEYS.get(row.name.replace('z', '')), row.reg(0), None if zero else row.reg(1)


def _movk_48(row):
    if row.name == 'movk' and wide(row.ops[0]) and row.ops[-1] == 'lsl #48':
        return row.reg(0), value(row.ops[1])
    return None


def _and_registers(row):
    form = row.register_form()
    if row.name != 'and' or form is None or not wide(form[0]) or form[3] not in ('', 'lsl #0'):
        return None
    return tuple(number(item) for item in form[:3])


def _rounds_down(row):
    if row.name == 'and' and wide(row.ops[0]) and row.ops[2] == '#0xfffffffffffffff0':
        return row.reg(0), row.reg(1)
    return None


def _subtracts(row):
    form = row.register_form()
    if row.name not in ('sub', 'subs') or form is None or not wide(form[0]) or not wide(form[1]):
        return None
    if not _extended(form) and form[1] == 'xzr':
        return None
    return tuple(number(item) for item in form[:3])


def _sign_extending(row):
    if not row.name.startswith(('ldr', 'ldur', 'ldtr', 'ldapur', 'ldp')):  # the reader asks of a load only
        return SKIP
    named = row.name in ('ldrsw', 'ldursw') and bool(row.inside())
    return named, named or row.name in ('ldtrsw', 'ldapursw', 'ldpsw')


def _exclusive(row):
    if EXCLUSIVE.match(row.name) and row.name not in ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh', 'ldp', 'stp'):
        return True
    return False if row.name in SINGLE + PAIR else SKIP


def _mov_from_sp(row):
    if row.name == 'mov' and row.ops[1] == 'sp':
        return row.reg(0)
    return row.reg(0) if _immediate(row, 'add', True) == (row.reg(0), 31, 0) and row.ops[1] == 'sp' else None


def _mov_to_sp(row):
    if row.name == 'mov' and row.ops[0] == 'sp' and number(row.ops[1]) is not None:
        return row.reg(1)
    return row.reg(1) if _immediate(row, 'add', True) == (31, row.reg(1), 0) and row.ops[0] == 'sp' else None


def _add_x29_sp(row):
    if row.name == 'mov':
        return row.ops == ['x29', 'sp']
    return row.name == 'add' and row.ops[:2] == ['x29', 'sp'] and row.ops[2].startswith('#')


def _from_sp(row):
    if row.name == 'mov':
        return row.ops[1] in ('sp', 'wsp')
    if row.name not in ('add', 'adds', 'sub', 'subs', 'addg', 'subg'):
        return False
    return len(row.ops) > 2 and row.ops[1] in ('sp', 'wsp')


def _from_stack(row):
    signed = PAC.match(row.name) and not row.name.startswith('x') and len(row.ops) > 1 and row.ops[1] == 'sp'
    return bool(signed) or _from_sp(row)


def _ldp_offset(row):
    inside = row.inside()
    if row.name != 'ldp' or not row.ops[0].startswith('x') or not row.text.endswith(']'):
        return None
    return {None: 'second', '#0x0': 'second', '#8': 'first', '#0x8': 'first'}.get(inside[1] if len(inside) > 1 else None)


# The view trees' questions.
PAC_ONLY = re.compile(r'(pac|aut)[id]z?[ab]$')
SINGLE_NAMES = re.compile(r'(ld|st)(u|tr)?r?s?[bhw]?$')
LOADS = re.compile(r'ld')


def _offset_of(inside):
    return value(inside[1]) if len(inside) > 1 else 0


def _mode(row):
    """'post', 'pre' or 'offset', as the address is written."""
    if row.text.endswith('!'):
        return 'pre'
    return 'post' if re.search(r'\]\s*,', row.text) else 'offset'


def _vector(row):
    return row.ops[0][:1] in 'bhsdq' and row.ops[0][1:].isdigit()


def _width(row):
    first = row.ops[0]
    if _vector(row):
        return {'b': 1, 'h': 2, 's': 4, 'd': 8, 'q': 16}[first[0]]
    for end, width in (('rb', 1), ('rh', 2), ('sb', 1), ('sh', 2), ('sw', 4)):
        if row.name.endswith(end):
            return width
    return 8 if first.startswith('x') else 4


def _one_register(row):
    if row.name not in ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh', 'ldrsb', 'ldrsh', 'ldrsw', 'ldur', 'stur',
                        'ldurb', 'sturb', 'ldurh', 'sturh', 'ldursb', 'ldursh', 'ldursw') or not row.inside():
        return SKIP
    inside = row.inside()
    if len(inside) > 1 and not inside[1].startswith('#'):
        return None  # a register offset
    after = re.search(r'\],\s*(#\S+)$', row.text)
    offset = value(after.group(1)) if after else _offset_of(inside)
    mode = {'post': 1, 'pre': 3}.get(_mode(row), 0 if 'ur' in row.name else None)
    return _width(row), int(row.name.startswith('ld')), int(_vector(row)), mode, offset


def _register_offset_kind(row):
    inside = row.inside()
    if row.name not in ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh', 'ldrsb', 'ldrsh', 'ldrsw') \
            or len(inside) < 2 or number(inside[1]) is None:
        return SKIP
    return int(row.name.startswith('ld')), int(_vector(row))


def _pair_access(row):
    if row.name not in ('ldp', 'stp', 'ldpsw', 'ldnp', 'stnp', 'ldr', 'str'):
        return SKIP
    if row.name not in ('ldp', 'stp', 'ldpsw'):
        return None
    first = row.ops[0]
    vector, load = int(_vector(row)), int(row.name.startswith('ld'))
    opc = {'s': 0, 'd': 1, 'q': 2}[first[0]] if vector else 1 if row.name == 'ldpsw' else 2 if first[0] == 'x' else 0
    width = 4 << opc if vector else 4 << (opc >> 1)
    after = re.search(r'\],\s*(#\S+)$', row.text)
    offset = value(after.group(1)) if after else _offset_of(row.inside())
    return opc, vector, {'post': 1, 'offset': 2, 'pre': 3}[_mode(row)], load, offset // width


def _move_wide(row):
    if row.name in ('movk', 'movn', 'movz'):
        shift = value(row.ops[2][4:]) if len(row.ops) > 2 else 0
        return {'movn': 0, 'movz': 2, 'movk': 3}[row.name], shift, value(row.ops[1])
    if row.name == 'mov' and row.ops[1].startswith('#'):
        return SKIP  # MOVN, MOVZ or ORR: the text does not say which
    return None


def _pc_relative(row):
    if row.name not in ('adr', 'adrp'):
        return None
    # ADRP prints the distance from the page of the word to the page that it forms.
    return row.distance() >> (12 if row.name == 'adrp' else 0), int(row.name == 'adrp')


def _adds_immediate(row):
    found = row.immediate()
    if found is None or row.name not in ('add', 'sub'):
        return SKIP if row.name == 'mov' else None
    by = found[2] << (12 if found[3] else 0)
    return -by if row.name == 'sub' else by


def _add_x_number(row):
    if row.name == 'mov':
        return SKIP
    found = row.immediate(x=True)
    if row.name != 'add' or found is None:
        return None
    return found[2] << (12 if found[3] else 0)


def _frame_access(row):
    if row.name not in ('stp', 'ldp', 'str', 'ldr', 'stur', 'ldur') or not row.inside():
        return SKIP
    pair = row.name in ('stp', 'ldp')
    if not row.ops[0].startswith('x') or len(row.inside()) > 1 and not row.inside()[1].startswith('#'):
        return None
    registers = (row.reg(0), row.reg(1)) if pair else (row.reg(0),)
    return registers, number(row.inside()[0]), int(row.name.startswith('ld'))


def _x_load(row, names, modes):
    return row.name in names and row.ops[0].startswith('x') and row.inside() and _mode(row) in modes


def _ldr_x_step(row):
    if not _x_load(row, ('ldr',), ('pre', 'post')):
        return None
    after = re.search(r'\],\s*(#\S+)$', row.text)
    return value(after.group(1)) if after else _offset_of(row.inside())


def _ldur_x(row):
    if row.name == 'ldur' and row.ops[0].startswith('x'):
        return 0, _offset_of(row.inside())
    step = _ldr_x_step(row)
    return None if step is None else (1 if _mode(row) == 'post' else 3, step)


def _x_load_offset(row):
    inside = _constant_offset(row)
    if row.name not in ('ldr', 'ldur') or inside is None or not row.ops[0].startswith('x') or not row.text.endswith(']'):
        return None
    return row.reg(0), number(inside[0]), _offset_of(inside)


def _ldr_x_pre(row):
    step = _ldr_x_step(row)
    if step is None or _mode(row) != 'pre':
        return None
    return row.reg(0), number(row.inside()[0]), step


def _ldp_x(row):
    if not (row.name == 'ldp' and row.ops[0].startswith('x')):
        return None
    after = re.search(r'\],\s*(#\S+)$', row.text)
    return {'post': 1, 'offset': 2, 'pre': 3}[_mode(row)], value(after.group(1)) if after else _offset_of(row.inside())


def _register_offset_number(row, name, first):
    inside = _constant_offset(row)
    if row.name != name or inside is None or not row.ops[0].startswith(first) or not row.text.endswith(']'):
        return None
    return _offset_of(inside)


def _adds_registers(row):
    form = row.register_form()
    if row.name != 'add' or form is None or not wide(form[0]) or not wide(form[1]) and 'sp' not in form[1]:
        return False
    return not _extended(form) and (not form[3] or form[3].endswith(' #0'))


def _adds_extended(row):
    form = row.register_form()
    if row.name != 'add' or form is None or not wide(form[0]) or not _extended(form):
        return False
    return form[3] in ('', 'lsl #0', 'uxtx', 'sxtw', 'sxtx', 'uxtx #0', 'sxtw #0', 'sxtx #0')


def _subtracts_unshifted(row):
    form = row.register_form()
    return bool(row.name in ('sub', 'subs') and form and wide(form[0]) and wide(form[2]) and not _extended(form)
                and (not form[3] or form[3] == 'lsl #0'))


def _subtracts_from_sp(row):
    form = row.register_form()
    return bool(row.name in ('sub', 'subs') and form and form[1] == 'sp' and wide(form[2])
                and (not form[3] or re.fullmatch(r'(lsl|uxtx)( #[0-4])?', form[3])))


def _vector_zero(row):
    """MOVI with cmode 1110, of bytes or of doublewords, and the eight bits zero."""
    name, _, arrangement = row.name.partition('.')
    if name not in ('movi', 'mvni'):
        return SKIP
    return name == 'movi' and arrangement in ('8b', '16b', '2d', '') and value(row.ops[1]) == 0


def _vector_immediate(row):
    if row.name.split('.')[0] in ('movi', 'mvni'):
        return True
    return False if row.name in ('add', 'ldr', 'fmov') else SKIP


def _arithmetic(row):
    if row.name in ('add', 'adds', 'sub', 'subs', 'and', 'orr', 'eor', 'ands', 'sbfm', 'ubfm', 'bfm', 'csel'):
        return True
    return False if row.name in SINGLE + PAIR + ('b', 'bl', 'adr', 'adrp', 'movk', 'movz', 'movn') else SKIP


def _register_operation(row):
    if row.register_form() and row.name in ('add', 'adds', 'sub', 'subs', 'and', 'orr', 'eor', 'ands'):
        return True
    return False if row.immediate() else SKIP


def _modelled(row):
    if row.name in ('ldr', 'ldur', 'ldp', 'ldpsw', 'ldrsb', 'ldrsh', 'ldrsw', 'ldursb', 'ldursh', 'ldursw', 'str',
                    'stur', 'stp'):
        return True
    if row.name in ('ldrb', 'ldrh', 'strb', 'strh', 'ldurb', 'ldurh', 'sturb', 'sturh'):
        return True
    if re.match(r'(ld|st)(a|l)?x[rp]|ld[an]?np$|stnp$|ldtr|sttr|cas|swp|ld(add|clr|set|eor)|ld[1-4]|st[1-4]', row.name):
        return False
    return SKIP


def _signs(row):
    if not re.fullmatch(r'pac[id]z?[ab]', row.name):
        return None
    zero = int(row.name[-2] == 'z')
    key = ('ia', 'ib', 'da', 'db').index(row.name[3:].replace('z', ''))
    return row.reg(0), 31 if zero else row.reg(1), zero, key


def _word_access(row):
    if row.name in ('ldar', 'stlr'):
        # A word with other bits in the should-be-one fields prints the same; those are passed by.
        if not row.ops[0].startswith('x') or row.word >> 10 & 31 | (row.word >> 16 & 31) << 5 != 1023:
            return SKIP
        return True, int(row.name == 'ldar'), 0
    inside = _constant_offset(row)
    # An offset that is no multiple of 8, or below zero, is LDUR's, which prints as `ldur`.
    if row.name not in ('ldr', 'str') or inside is None or not row.ops[0].startswith('x') or not row.text.endswith(']'):
        return None
    return False, int(row.name == 'ldr'), _offset_of(inside)


# What the hints without register fields read, by the names of the architecture.
HINT_READS = {
    7: (30,),  # XPACLRI
    8: (16, 17), 10: (16, 17), 12: (16, 17), 14: (16, 17),  # PACIA1716, PACIB1716, AUTIA1716, AUTIB1716
    24: (30,), 25: (30,), 26: (30,), 27: (30,),  # PACIAZ, PACIASP, PACIBZ, PACIBSP
    28: (30,), 29: (30,), 30: (30,), 31: (30,),  # AUTIAZ, AUTIASP, AUTIBZ, AUTIBSP
}


# One expectation for each function of the module that takes a word alone.
EXPECTED = {
    'hint_reads': lambda row: HINT_READS.get(value(row.ops[0]), ()) if row.name == 'hint' else (),
    'rd': _rd, 'rn': _rn, 'ra': _ra, 'rm': _rm, 'is_x_form': _is_x_form,
    'is_adrp': lambda row: row.name == 'adrp',
    'is_adr': lambda row: row.name == 'adr',
    'is_adr_of_itself': lambda row: row.name == 'adr' and row.distance() == 0,
    'is_movz_unshifted': _movz_unshifted,
    'orr_w_zero_immediate': _orr_w_zero,
    'is_logical_immediate': lambda row: (row.name in ('and', 'orr', 'eor', 'ands') and len(row.ops) == 3
                                         and row.ops[2].startswith('#') or _moved_orr(row) is not None),
    'adds_x_immediate': _adds_x,
    'is_sub_32': lambda row: (_immediate(row, 'sub', True) or (0, 0, 0))[2] == 32,
    'add_x_immediate_any_shift': _any_shift,
    'add_x_immediate': lambda row: _immediate(row, 'add', True),
    'subs_x_immediate': lambda row: _immediate(row, 'subs', True),
    'subs_immediate': lambda row: _immediate(row, 'subs', None),
    'moved_register_x': _moved_x,
    'moved_register_w': _moved_w,
    'is_csel_x': lambda row: row.name == 'csel' and wide(row.ops[0]),
    'is_asr_x_32': lambda row: row.name == 'asr' and wide(row.ops[0]) and row.ops[2] == '#32',
    'is_add_x_sxtw': lambda row: (row.name == 'add' and len(row.ops) == 4 and row.ops[3] == 'sxtw'
                                  and wide(row.ops[0])),
    'add_x_shifted_left': _add_shifted,
    'is_sub_x_shifted_right_or_left': _sub_shifted,
    'is_sub_x_zero_extended': _sub_extended,
    'clamped_register': _clamped,
    'braa_x16_modifier': lambda row: row.reg(1) if row.name == 'braa' and row.ops[0] == 'x16' else None,
    'condition': lambda row: (CONDITIONS.index(row.name[2:]) if row.name.startswith('b.') else None),
    'br_register': lambda row: row.reg(0) if row.name == 'br' else None,
    'authenticated_branch': _authenticated,
    'is_authenticated_return': lambda row: row.name in ('retaa', 'retab') and not row.text,
    'has_modifier_register': _modifier,
    'b_displacement': lambda row: row.distance() if row.name == 'b' else None,
    'is_pointer_signing': lambda row: bool(PAC.match(row.name)),
    'is_pacda': lambda row: row.name == 'pacda',
    'is_authentication': lambda row: bool(AUTHENTICATION.match(row.name)),
    'keeps_address': lambda row: bool(PAC.match(row.name)) or row.name in HINTS,
    'is_register_offset': _register_offset,
    'is_scaled': lambda row: (int('#' in row.inside()[2]) if len(row.inside()) > 2 and _option(row) in (2, 6, 7)
                              else 0 if len(row.inside()) == 2 and _option(row) == 3 else SKIP),
    'literal_distance': _literal,
    'is_literal_sign_extended': _sign_extended,
    'loads_word': _loads_word,
    'loads_word_pair': _loads_word_pair,
    'table_load': _table_load,
    'offset_option': _option,
    'ldr_x_unsigned': _ldr_x,
    'stub_ldr_literal_distance': _stub_literal,
    'branch_form': _branch_form,
    'pac_form': _pac_form,
    'is_movz_x_zero': lambda row: row.name in ('mov', 'movz') and row.ops[0].startswith('x') and row.ops[1:] == ['#0x0'],
    'is_pacga': lambda row: row.name == 'pacga',
    'is_xpac': lambda row: row.name in ('xpaci', 'xpacd'),
    'is_add_sub_immediate': lambda row: (row.immediate() is not None  # or `mov` to or from SP, which is an ADD
                                         or row.name == 'mov' and any(item in ('sp', 'wsp') for item in row.ops)),
    'movk_x_48': _movk_48,
    'sxtw_x': lambda row: (row.reg(0), row.reg(1)) if row.name == 'sxtw' else None,
    'and_x_registers': _and_registers,
    'rounds_down_16': _rounds_down,
    'subtracts_x_register': _subtracts,
    'sets_flags_bit': lambda row: (int(row.name[-1] == 's') if row.name in ('add', 'adds', 'sub', 'subs') else SKIP),
    'csel_condition': lambda row: CONDITIONS.index(row.ops[3]) if row.name == 'csel' else SKIP,
    'sign_extending_load': _sign_extending,
    'is_exclusive': _exclusive,
    'is_authenticated_load': lambda row: row.name in ('ldraa', 'ldrab'),
    'mov_from_sp': _mov_from_sp,
    'mov_to_sp': _mov_to_sp,
    'is_add_x29_sp': _add_x29_sp,
    'is_and_x29': lambda row: row.name == 'and' and row.ops[:2] == ['x29', 'x29'] and row.ops[2].startswith('#'),
    'ret_register': lambda row: (row.reg(0) if row.ops else 30) if row.name == 'ret' else None,
    'is_branch_register_group': lambda row: bool(re.match(r'(br|blr)(a[ab]z?)?$|ret|eret|drps$', row.name)),
    'adds_or_subtracts_from_sp': _from_sp,
    'from_stack': _from_stack,
    'source_fields': lambda row: (row.reg(1), row.reg(3), row.reg(2)) if row.name in ('madd', 'msub') else SKIP,
    'is_ldr_x_pre_8': lambda row: row.name == 'ldr' and bool(re.fullmatch(r'x\w+, \[(x\d+|sp), #(0x)?8\]!', row.text)),
    'ldp_x_offset': _ldp_offset,
    'x_load': _x_load_offset,
    'ldr_x_pre_indexed': _ldr_x_pre,
    'is_compare_and_branch': lambda row: row.name in ('cbz', 'cbnz'),
    'is_compare_and_branch_x': lambda row: row.name in ('cbz', 'cbnz') and row.ops[0].startswith('x'),
    'is_hint': lambda row: row.name in HINTS,
    'is_signing_group': lambda row: bool(PAC.match(row.name)),
    'is_pac_or_aut': lambda row: bool(PAC_ONLY.match(row.name)),
    'move_wide': _move_wide,
    'pc_relative': _pc_relative,
    'adds_immediate': _adds_immediate,
    'add_x_value': _add_x_number,
    'is_orr_immediate': lambda row: (row.name == 'orr' and len(row.ops) == 3 and row.ops[2].startswith('#')
                                     or _moved_orr(row) is not None),
    'is_orr_unshifted': lambda row: (row.name == 'orr' and row.register_form() is not None
                                     and row.register_form()[3] in ('', 'lsl #0')),
    'is_and_w2_bit_0': lambda row: row.name == 'and' and row.ops[0] == 'w2' and row.ops[2] == '#0x1',
    'one_register_access': _one_register,
    'register_offset_kind': _register_offset_kind,
    'pair_access': _pair_access,
    'is_fmov': lambda row: (row.name.split('.')[0] == 'fmov'
                            and sum(number(item) is not None for item in row.ops) == 1
                            if row.name.split('.')[0] in ('fmov', 'add', 'ldr') else SKIP),
    'is_vector_immediate': _vector_immediate,
    'is_vector_zero': _vector_zero,
    'is_arithmetic': _arithmetic,
    'is_register_operation': _register_operation,
    'frame_access': _frame_access,
    'branch_displacement': lambda row: row.distance() if row.name in ('b', 'bl') else None,
    'is_ldp_x': lambda row: bool(row.name == 'ldp' and row.ops[0].startswith('x') and row.text.endswith(']')),
    'is_ldr_x': lambda row: _ldr_x(row) is not None,
    'modelled_access': _modelled,
    'is_br': lambda row: bool(re.fullmatch(r'br(a[ab]z?)?', row.name)),
    'is_blr': lambda row: bool(re.fullmatch(r'blr(a[ab]z?)?', row.name)),
    'is_bl': lambda row: row.name == 'bl',
    'is_brk': lambda row: row.name == 'brk',
    # A word with other bits in the should-be-one fields prints the same; those are passed by.
    'is_stlr_x': lambda row: (SKIP if row.name == 'stlr' and row.word >> 10 & 31 | (row.word >> 16 & 31) << 5 != 1023
                              else row.name == 'stlr' and row.ops[0].startswith('x')),
    'subtracts_x_unshifted': _subtracts_unshifted,
    'subtracts_x_from_sp': _subtracts_from_sp,
    'ldrsw_unsigned_offset': lambda row: _register_offset_number(row, 'ldrsw', 'x'),
    'ldursw_offset': lambda row: _register_offset_number(row, 'ldursw', 'x'),
    'is_ldrsw_register_offset': lambda row: (row.name == 'ldrsw' and len(row.inside()) > 1
                                             and number(row.inside()[1]) is not None),
    'adds_x_registers_unshifted': _adds_registers,
    'adds_x_extended_unshifted': _adds_extended,
    'ldr_x_indexed_step': _ldr_x_step,
    'ldur_x': _ldur_x,
    'is_ldr_x_register_offset': lambda row: bool(row.name == 'ldr' and row.ops[0].startswith('x')
                                                 and len(row.inside()) > 1 and number(row.inside()[1]) is not None),
    'ldp_x': _ldp_x,
    'signs_with_key': _signs,
    'branches_if_not_zero': lambda row: int(row.name == 'cbnz') if row.name in ('cbz', 'cbnz') else SKIP,
    'word_access_x': _word_access,
}
# What a function says where the expectation is put another way.
SAID = {'orr_w_zero_immediate': lambda found: None if found is None else A.logical_mask(False, *found),
        'bit_mask': lambda found: found,
        'table_load': lambda found: found if found is None or found[5] != 3 else (*found[:6], None)}
# What the assembler writes for a text that the disassembler prints back with `lsl` either way: word, scaled.
ASSEMBLED = {0x78606800: 0,  # ldrh w0, [x0, x0]
             0x78607800: 1,  # ldrh w0, [x0, x0, lsl #1]
             0xB8606800: 0,  # ldr w0, [x0, x0]
             0xB8607800: 1}  # ldr w0, [x0, x0, lsl #2]
# The questions about registers used, and about a decoded effect, are held against the recorded fields.
RECORDED = ('writes_flags', 'data_sources', 'bit_mask', 'names_register', 'clears_high_half', 'computes', 'source_registers', 'stored_registers', 'changes_base')


def functions():
    return {name for name, item in vars(W).items()
            if inspect.isfunction(item) and item.__module__ == W.__name__ and not name.startswith('_')}


def operand_rows():
    text = (ROOT / 'tests/fixtures/swift_instruction_operands.txt').read_text()
    return [Row(line) for line in text.splitlines() if not line.startswith('#')]


def registers(mask):
    return {r for r in range(31) if mask >> r & 1}


def recorded():
    for text in (ROOT / 'tests/fixtures/swift_instruction_fields.txt').read_text().splitlines():
        if not text.startswith('#'):
            word, category, reads, writes, *rest = text.split()
            keys = dict(item.partition('=')[::2] for item in rest)
            yield int(word, 16), category, registers(int(reads, 16)), registers(int(writes, 16)), keys


class SwiftArm64FieldTests(unittest.TestCase):
    def test_every_function_has_vectors(self):
        self.assertEqual(functions(), set(EXPECTED) | set(RECORDED) | {'register_fp_sources', 'register_result_widths'})

    def test_register_result_destinations(self):
        # Independent assembler operands. Include loads whose memory size differs
        # from their destination and a writeback which differs from the transfer.
        for encoding, destinations in [
            (0xB8404420, 'w0 x1'), (0x69400440, 'x0 x1'), (0x98000021, 'x1'),
            (0x39800040, 'x0'), (0x79C00061, 'w1'), (0x10000020, 'x0'),
            (0x9AC24C20, 'w0'), (0x3CC10420, 'q0 x1'), (0x7D400040, 'h0'),
            (0x1E270020, 's0'), (0x4EA01C00, 'q0'), (0x4E228420, 'unknown'),
        ]:
            expected = [None, None, None]
            for reg in destinations.split():
                if reg == 'unknown':
                    expected[2] = 'unknownWidth'
                else:
                    index = int(reg[1:]) if reg[0] in 'wx' else 2
                    expected[index] = 'full' if reg[0] in 'xdq' else 'narrow'
            self.assertEqual(W.register_result_widths(encoding, A.decode_effect(encoding)), tuple(expected), hex(encoding))

    def test_fields_of_a_word(self):
        rows = operand_rows()
        for name, expected in EXPECTED.items():
            with self.subTest(name):
                found, wrong = set(), []
                for row in rows:
                    wanted = expected(row)
                    if wanted is SKIP:
                        continue
                    said = SAID.get(name, lambda item: item)(getattr(W, name)(row.word))
                    found.add(wanted)
                    if said != wanted:
                        wrong.append(f'{row.word:08x} {row.name} {row.text}: {said!r}, expected {wanted!r}')
                self.assertEqual(len(wrong), 0, f'{len(wrong)} words, first {wrong[:1]}')
                self.assertGreater(len(found), 1, 'the recorded words have no word of this group')

    def test_register_contract_vector_sources(self):
        """Use the assembler operands to distinguish a transfer, a vector read and a refusal."""
        seen = set()
        for row in operand_rows():
            if row.name == 'fmov' and re.fullmatch(r'(?:w(?:\d+|zr), s\d+|x(?:\d+|zr), d\d+)', row.text):
                wanted = (int(row.ops[1][1:]),)
            elif row.name == 'fmov' and re.fullmatch(r'(?:s\d+, w(?:\d+|zr)|d\d+, x(?:\d+|zr))', row.text):
                wanted = ()
            elif row.name in ('fmul', 'fdiv', 'fadd', 'fsub') and re.fullmatch(
                    r'([sd])\d+, \1\d+, \1\d+', row.text):
                wanted = tuple(int(reg[1:]) for reg in row.ops[1:])
            elif row.name in ('fmov', 'fcmp', 'fmadd', 'fcvtzs', 'scvtf', 'umov', 'smov'):
                wanted = 'unknown'
            elif row.name in ('ldr', 'str', 'ldp', 'stp', 'b', 'blr', 'ret', 'sub', 'and', 'add'):
                wanted = None
            else:
                continue
            seen.add(len(wanted) if isinstance(wanted, tuple) else wanted)
            self.assertEqual(W.register_fp_sources(row.word), wanted, f'{row.name} {row.text}')
        self.assertEqual(seen, {None, 'unknown', 0, 1, 2})

    def test_whole_vector_copy_is_the_equal_source_form_only(self):
        found = set()
        for row in operand_rows():
            if row.name != 'orr.16b':
                continue
            same = row.ops[1] == row.ops[2]
            found.add(same)
            wanted = (int(row.ops[1][1:]),) if same else 'unknown'
            self.assertEqual(W.register_fp_sources(row.word), wanted)
        self.assertEqual(found, {True, False})

    def test_every_hint(self):
        for hint in range(128):
            self.assertEqual(W.hint_reads(0xD503201F | hint << 5), HINT_READS.get(hint, ()), hint)

    def test_the_scale_of_a_table_load(self):
        for word, scaled in ASSEMBLED.items():
            with self.subTest(hex(word)):
                self.assertEqual(W.table_load(word)[6], scaled)

    def test_bitmask_immediates(self):
        """The two decoders of a bitmask immediate, the shared one and this module's, over every one."""
        for wide in (False, True):
            for n in range(2 if wide else 1):
                for rotate in range(64):
                    for ones in range(64):
                        word = wide << 31 | n << 22 | rotate << 16 | ones << 10
                        given = W.bit_mask(word)
                        if given is not None:
                            self.assertEqual(given, A.logical_mask(wide, n, rotate, ones))

    def test_registers_used(self):
        counts, wrong = dict.fromkeys(RECORDED, 0), {}

        def check(name, holds, word):
            counts[name] += 1
            if not holds:
                wrong.setdefault(name, []).append(f'{word:08x}')

        def named(found):
            return {r for r in found if r < 31}

        for word, category, reads, writes, keys in recorded():
            computed = named(W.computes(word))
            if computed or 'c' in keys:
                check('computes', computed <= reads and (reads if 'c' in keys else set()) <= computed, word)
            if 'ww' not in keys and keys.get('known') != 'high' and word & 31 in writes:
                check('clears_high_half', not W.clears_high_half(word, word & 31), word)
            if 'sys' not in keys:
                check('writes_flags', W.writes_flags(word) == ('f' in keys), word)
            effect = A.decode_effect(word, PLACE)
            if effect is None:
                continue
            # The view trees ask only for words of data processing, and pass signing by.
            if category == 'd' and word >> 16 != 0xDAC1 and effect.kind not in ('load', 'store', 'update'):
                given = named(W.data_sources(word, effect.kind))
                check('data_sources', (set() if 'fo' in keys or 'nil' in keys else reads) <= given <= reads, word)
            if category != 'i' and effect.kind not in ('call', 'call_register', 'branch_register', 'return'):
                source = named(W.source_registers(word, effect))
                check('source_registers', source == reads, word)
                check('names_register', all(W.names_register(word, r) for r in reads - {r + 1 for r in reads}
                                            if category == 'd'), word)
            if effect.kind in ('load', 'store', 'update') and 'b' in keys:
                check('changes_base', W.changes_base(word, effect) == ('wb' in keys), word)
                if 's' in keys and effect.kind != 'load' and not effect.vector:
                    check('stored_registers', named(W.stored_registers(word, effect)) == registers(int(keys['s'], 16)),
                          word)
        for name in RECORDED:
            with self.subTest(name):
                self.assertEqual(len(wrong.get(name, [])), 0, f'{len(wrong.get(name, []))} words, first '
                                                              f'{wrong.get(name, [])[:3]}')
                if name != 'bit_mask':  # test_bitmask_immediates
                    self.assertGreater(counts[name], 0)


# The rule for readers -------------------------------------------------------------------------------------

# Every Swift reader that reads instructions; the metadata and references readers read none, and their words are
# data.
READERS = tuple(sorted({path.name for path in (ROOT / 'scripts').glob('swift_*_reference.py')}
                       - {'swift_metadata_reference.py', 'swift_references_reference.py'}
                       | {'swift_reference_roots.py'}))
FIELD_OPERATORS = (ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift, ast.Mod, ast.FloorDiv)


def _words(node, held):
    """Whether an expression is an instruction word."""
    if isinstance(node, ast.Name):
        return node.id in held
    if isinstance(node, ast.Subscript):
        value = node.value
        name = value.id if isinstance(value, ast.Name) else value.attr if isinstance(value, ast.Attribute) else None
        return name == 'words' and not isinstance(node.slice, ast.Slice)
    if isinstance(node, ast.Call):  # `image.word(place)`
        return isinstance(node.func, ast.Attribute) and node.func.attr == 'word'
    return False


def _held(function):
    """The names that hold an instruction word in one function: `word`, and what is taken from `words`."""
    held = {'word', 'w'}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                pairs = (zip(target.elts, node.value.elts)
                         if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                         else [(target, node.value)])
                held.update(to.id for to, given in pairs if isinstance(to, ast.Name) and _words(given, held))
    return held


def taken(source):
    """(function, line) of every operator on an instruction word that can take a field from it."""
    found = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        held = _held(function)
        for node in ast.walk(function):
            if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, FIELD_OPERATORS):
                sides = (node.left, node.right) if isinstance(node, ast.BinOp) else (node.target, node.value)
                if any(_words(side, held) for side in sides):
                    found.append((getattr(function, 'name', '<lambda>'), node.lineno))
    return sorted(set(found), key=lambda item: item[1])


class SwiftReaderRuleTests(unittest.TestCase):
    """No reader takes a field from an instruction word outside the decoder module.

    The test sees a mask, a shift, `%` or `//` on a name `word` or `w`, on `words[i]` (or `x.words[i]`), on what
    `x.word(place)` gives and on a name
    assigned from one of these in the same function. It does not see a word under another name that comes in
    as an argument, from a return value, a loop over `words`, a slice or a container; a field cut by
    arithmetic; a comparison of a whole word with a constant; or a word put together to compare with.
    """

    def test_no_reader_takes_a_field(self):
        for name in READERS:
            with self.subTest(name):
                source = (ROOT / 'scripts' / name).read_text()
                lines = source.splitlines()
                found = [f'{line}: {lines[line - 1].strip()}' for _, line in taken(source)]
                self.assertEqual(found, [])

    def test_the_rule_sees_a_field(self):
        source = ('def f(word):\n    return word >> 5 & 31\n'
                  'def g(self):\n    move = self.words[3]\n    return move & 31\n')
        self.assertEqual([item[0] for item in taken(source)], ['f', 'g'])


if __name__ == '__main__':
    unittest.main()
