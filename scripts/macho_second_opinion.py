#!/usr/bin/env python3
"""Compare the Mach-O and fixup reading of the Swift references with LIEF over the committed images.

--write records the answers of LIEF (https://github.com/lief-project/LIEF, Apache-2.0); --diff prints every difference; both need LIEF. The recorded file
holds, for each image and kind, a digest of LIEF's answers, and each key on which the two differ
with both values. tests/test_macho_second_opinion.py checks our reader against it without LIEF.

The kind `signedSlots` (tags, high8, signature, addend) is read by swift_references_reference.py
and is checked only where that script exists. Function starts and exports are not compared: the
reader does not read them. Nothing is loaded or executed; images are read as data.
"""

import argparse
import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDED = ROOT / 'tests' / 'fixtures' / 'macho-second-opinion' / 'lief.json'
KEY_NAMES = ('IA', 'IB', 'DA', 'DB')
# Sections without file bytes. Our reader does not read the section type, so their names stand for it.
ZERO_FILL = (b'__bss', b'__common', b'__thread_bss')


def load(name):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / 'scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def references_present():
    return (ROOT / 'scripts' / 'swift_references_reference.py').is_file()


def images():
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'fixtures').rglob('*.macho'))


def digest(answers):
    text = json.dumps(answers, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def text(raw):
    return raw.decode('utf-8', 'backslashreplace')


def plain(name):
    return name[1:] if name.startswith('_') else name


# Our reader ------------------------------------------------------------------

def ours(data):
    """{kind: {key: value}} as our reader reads the image, or the code with which it refuses it."""
    M = load('swift_metadata_reference')
    try:
        image = M.Image(data)
    except M.Refusal as refusal:
        return refusal.code
    segments, sections = {}, {}
    for index, s in enumerate(image.segments):
        segments['%d %s' % (index, text(s.name))] = [s.address, s.size, s.offset, s.filesize]
        for name, address, size in s.sections:
            # The section's own offset field is not read; the offset follows from the segment.
            inside = s.address <= address and address + size <= s.address + s.filesize
            sections['%d %s' % (index, text(name))] = [
                address, size, s.offset + address - s.address
                if inside and size and name not in ZERO_FILL else None]
    chained = bool(image.fixup_commands)
    fixups = M.Fixups(image) if chained else M.OpcodeFixups(image)
    imports, slots = {}, {}
    if fixups.failure:
        imports['declined'] = slots['declined'] = fixups.failure
    elif chained:
        for ordinal in range(fixups.import_count):
            try:
                imports[fixups._import(ordinal, 0)] = 1
            except M.Declined as error:
                imports['declined %d' % ordinal] = error.reason
    else:
        imports = {plain(text(entry[0])): 1 for entry in fixups.found.values() if entry}
    addresses = [] if fixups.failure else list(fixups.all())
    for address in addresses:
        try:
            kind, value = fixups.resolve(address)
            slots['0x%x' % address] = 'rebase 0x%x' % value if kind == 'local' else 'bind ' + value
        except M.Declined as error:
            slots['0x%x' % address] = 'declined ' + error.reason
    answers = {'segments': segments, 'sections': sections, 'imports': imports, 'slots': slots}
    if references_present():
        answers['signedSlots'] = signed_slots(image, fixups, addresses)
    return answers


def signed_slots(image, fixups, addresses):
    references = load('swift_references_reference')
    reader = object.__new__(references.References)
    reader.image, reader.fixups, reader.slots, reader.libraries = image, fixups, {}, ()
    reader.fixed = sorted(addresses)
    found = {}
    for address in addresses:
        value = reader.slot(address)
        # Who an import is taken from is not compared.
        found['0x%x' % address] = 'declined' if value is None else {
            key: value[key] for key in ('address', 'high8', 'symbol', 'addend', 'auth') if key in value}
    return found


# LIEF ------------------------------------------------------------------------

def second(path):
    """The same answers from LIEF, in its own decoding, or None when it opens no single image."""
    import lief
    lief.logging.disable()
    fat = lief.MachO.parse(str(path))
    if fat is None or len(fat) != 1:
        return None
    binary = fat.at(0)
    segments, sections, ranges = {}, {}, []
    for index, s in enumerate(binary.segments):
        segments['%d %s' % (index, s.name)] = [s.virtual_address, s.virtual_size, s.file_offset, s.file_size]
        ranges.append((s.virtual_address, s.virtual_size, s.name))
        for x in s.sections:
            filled = x.offset and x.size
            sections['%d %s' % (index, x.name)] = [x.virtual_address, x.size, x.offset if filled else None]

    def word(address):
        return int.from_bytes(bytes(binary.get_content_from_virtual_address(address, 8)), 'little')

    formats = {}
    if binary.has_dyld_chained_fixups:
        for starts in binary.dyld_chained_fixups.chained_starts_in_segments:
            if len(starts.page_start):
                formats[starts.segment.name] = starts.pointer_format

    def decoded(address):
        name = next(n for a, size, n in ranges if a <= address < a + size)
        raw = lief.MachO.ChainedPointerAnalysis.from_value(word(address), 8)
        return raw.get_as(formats[name])

    slots, signed, imports = {}, {}, {}
    for r in binary.relocations:
        if binary.has_dyld_chained_fixups:
            pointer, target = decoded(r.address), r.target
            if getattr(pointer, 'auth', False):
                entry = {'address': '0x%x' % target, 'auth': auth(pointer)}
            else:
                entry = {'address': '0x%x' % (target & (1 << 56) - 1), 'high8': pointer.high8}
        else:
            value = word(r.address)
            entry = {'address': '0x%x' % (value & (1 << 56) - 1), 'high8': value >> 56}
        signed['0x%x' % r.address] = entry
        slots['0x%x' % r.address] = 'rebase ' + entry['address']
    order = {'STANDARD': 0, 'THREADED': 0, 'LAZY': 1, 'WEAK': 2}
    bindings = list(binary.bindings)
    if not binary.has_dyld_chained_fixups:
        bindings.sort(key=lambda b: order.get(str(b.binding_class).split('.')[-1], 0))
    for b in bindings:
        if not b.has_symbol:
            continue
        name = plain(str(b.symbol.name))
        imports[name] = 1
        entry = {'symbol': name, 'addend': b.addend}
        if binary.has_dyld_chained_fixups:
            pointer = decoded(b.address)
            entry['addend'] = b.addend + b.sign_extended_addend
            if getattr(pointer, 'auth', False):
                entry['auth'] = auth(pointer)
        signed['0x%x' % b.address] = entry
        slots['0x%x' % b.address] = 'bind ' + name
    return {'segments': segments, 'sections': sections, 'imports': imports, 'slots': slots,
            'signedSlots': signed}


def auth(pointer):
    return {'key': KEY_NAMES[int(pointer.key)], 'diversity': int(pointer.diversity),
            'addressDiversity': bool(pointer.addr_div)}


# Both ------------------------------------------------------------------------

def differences(mine, theirs):
    return {key: [mine.get(key), theirs.get(key)] for key in sorted(set(mine) | set(theirs))
            if mine.get(key) != theirs.get(key)}


def compare():
    entries, counts = {}, {}
    for name in images():
        data = (ROOT / name).read_bytes()
        entry = entries[name] = {'sha256': hashlib.sha256(data).hexdigest()[:32]}
        mine = ours(data)
        if isinstance(mine, str):
            entry['refused'] = mine
            continue
        theirs = second(ROOT / name)
        if theirs is None:
            entry['lief'] = 'not opened'
            continue
        for kind, answer in theirs.items():
            if kind not in mine:
                continue
            counts.setdefault(kind, [0, 0, 0])
            found = differences(mine[kind], answer)
            counts[kind][0] += len(mine[kind])
            counts[kind][1] += len(answer)
            counts[kind][2] += len(found)
            entry[kind] = {'digest': digest(answer)}
            if found:
                entry[kind]['differs'] = found
    return entries, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--write', action='store_true', help="record LIEF's answers")
    action.add_argument('--diff', action='store_true', help='print every difference')
    args = parser.parse_args()
    import lief
    entries, counts = compare()
    if args.diff:
        for name, entry in entries.items():
            for kind, value in entry.items():
                if isinstance(value, dict):
                    for key, (mine, theirs) in value.get('differs', {}).items():
                        print(name, kind, key, 'ours=%s' % json.dumps(mine), 'lief=%s' % json.dumps(theirs))
    else:
        head = json.dumps(lief.__version__)
        if not references_present():
            print('warning: no swift_references_reference.py, so signedSlots is not recorded', file=sys.stderr)
        body = ',\n'.join('%s:%s' % (json.dumps(n), json.dumps(e, sort_keys=True, separators=(',', ':')))
                          for n, e in entries.items())
        RECORDED.write_text('{"lief":%s,\n"count":%d,\n"images":{\n%s\n}}\n' % (head, len(entries), body))
    print('LIEF %s, %d images; kind: ours, LIEF, differing %s' % (lief.__version__, len(entries), counts),
          file=sys.stderr)


if __name__ == '__main__':
    main()
