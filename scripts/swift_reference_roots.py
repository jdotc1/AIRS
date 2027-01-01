#!/usr/bin/env python3
"""Make a roots file for scripts/swift_references_reference.py (--roots) from a static data document: the
mangled names, key path patterns, generic environments and async function pointers that the static data reader
proved, and the opaque type descriptors that code passes to the runtime, most of
which only code refers to. The document has to be
of the same image. Both are read as data."""

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location('swift_references_reference', _HERE / 'swift_references_reference.py')
R = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = R
_SPEC.loader.exec_module(R)
# W, the decoder module: every field of an instruction word is taken there.
_DECODER = importlib.util.spec_from_file_location('swift_arm64_fields', _HERE / 'swift_arm64_fields.py')
W = importlib.util.module_from_spec(_DECODER)
_DECODER.loader.exec_module(W)

STATIC_KIND = 'airs.swift-static-data'
# The static data reader's record kind, and the root's kind.
KINDS = {'typeName': 'mangledName', 'keyPathPattern': 'keyPathPattern', 'genericEnvironment': 'genericEnvironment',
         'asyncFunctionPointer': 'asyncFunctionPointer'}


# The runtime's functions that take an opaque type descriptor, and the register it is passed in.
OPAQUE_ARGUMENT = {'swift_getOpaqueTypeConformance': 1, 'swift_getOpaqueTypeConformance2': 1,
                   'swift_getOpaqueTypeMetadata': 2, 'swift_getOpaqueTypeMetadata2': 2}
# Instructions from the one that forms the argument to the call.
CALL_DISTANCE = 16


def called_symbol(reader, at: int):
    """The import that the first branch from `at` on leads to through a stub, or None."""
    image = reader.image
    for at in range(at, at + 4 * CALL_DISTANCE, 4):
        distance = W.branch_displacement(image.u32(at))
        if distance is None:  # neither B nor BL
            continue
        stub = at + distance
        first, second = image.u32(stub), image.u32(stub + 4)
        if not W.is_adrp(first):
            return None
        page = (stub & ~0xFFF) + (W.pc_relative(first)[0] << 12)
        loaded, added = W.ldr_x_unsigned(second), W.add_x_immediate(second)
        if loaded is not None:  # LDR of the slot
            slot = page + 8 * loaded[2]
        elif added is not None:  # arm64e: ADD, then the LDR is through that register
            slot = page + added[2]
        else:
            return None
        found = reader.slot(slot)
        return None if found is None else found.get('symbol')
    return None


def is_opaque_argument(reader, address: int, uses) -> bool:
    """Whether code forms the address of an opaque type descriptor as the argument of a runtime function that
    takes one. The static data model states no such record; it states the use."""
    try:
        if reader.image.u32(address) & 0x1F != 4:
            return False
        for use in uses:
            if use.get('by') == 'formed' and use.get('register') in (1, 2):
                if OPAQUE_ARGUMENT.get(called_symbol(reader, int(use['from'], 16) + 4)) == use['register']:
                    return True
    except R.Declined:
        pass
    return False


def roots(image: bytes, lines) -> dict:
    """The roots file of one thin image and the lines of its static data document."""
    try:
        head = json.loads(next(iter(lines)))
        if head['kind'] != STATIC_KIND or head['image']['sha256'] != hashlib.sha256(image).hexdigest():
            raise R.Refusal('anotherImage')
        found, reader = {}, R.References(image)
        for line in lines:
            entry = json.loads(line)
            if (entry.get('table') == 'record' and entry.get('kind') in KINDS
                    and entry.get('state') == 'proven' and 'end' in entry):
                found[int(entry['address'], 16)] = KINDS[entry['kind']]
            elif (entry.get('table') == 'record' and entry.get('state') == 'unknown'
                    and is_opaque_argument(reader, int(entry['address'], 16), entry.get('uses', ()))):
                found[int(entry['address'], 16)] = 'opaqueTypeDescriptor'
        return {'source': '%s %s' % (STATIC_KIND, head['model']),
                'roots': [{'address': R.hexadecimal(address), 'kind': kind} for address, kind in sorted(found.items())]}
    except (ValueError, KeyError, TypeError, StopIteration, AttributeError):
        raise R.Refusal('staticDataRefused') from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('image')
    parser.add_argument('static_data', help='the static data document in lines (--lines)')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            image = R.M.select_slice(handle.read(4 * R.M.IMAGE_LIMIT + 1), options.arch)
        with open(options.static_data, encoding='utf-8') as lines:
            output = R.M.canonical(roots(image, lines))
    except R.Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
