#!/usr/bin/env python3
"""Stored Swift protocol witness entries of one ARM64 Mach-O slice.

The sections refer to docs/swift/SWIFT_WITNESS_ENTRIES_CONTRACT.md.
The image is data. No program in it is loaded or executed.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys


def _load():
    path = Path(__file__).resolve().with_name('swift_dispatch_slots_reference.py')
    spec = importlib.util.spec_from_file_location('swift_dispatch_slots_reference', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


D = _load()
M = D.M
Refusal, canonical = M.Refusal, M.canonical
KIND = 'airs.swift-witness-entries'
MODEL = 'swift-witness-entries-v1'
TABLES = ('protocolWitness', 'runtimeWitness')
DATA = {'baseProtocol': 'Tb', 'associatedType': 'Tl', 'associatedConformance': 'Tn'}
FIELDS = ('receiver', 'parameters', 'result', 'effects')
BOUND = 1_048_576


def selected(source, keys):
    return {key: source[key] for key in keys if key in source}


# §3. Only regular exports can name descriptors. A malformed trie supplies nothing.
def trie(blob, base):
    def number(at, limit):
        total = 0
        for shift in range(0, 70, 7):
            if at >= limit:
                raise ValueError
            byte = blob[at]
            at += 1
            total |= (byte & 127) << shift
            if byte < 128 and total < 1 << 64:
                return total, at
        raise ValueError

    names, counts = {}, Counter()
    pending, seen = [(0, b'')], {0}
    used = bytearray(len(blob))
    text = 0
    while pending:
        start, prefix = pending.pop()
        if used[start]:
            raise ValueError
        size, at = number(start, len(blob))
        end = at + size
        if end >= len(blob):
            raise ValueError
        if size:
            flags, pos = number(at, end)
            value, pos = number(pos, end)
            if flags in (0, 4):
                address = base + value
                if address >= 1 << 64:
                    raise ValueError
                counts[prefix] += 1
                names[address] = None if address in names else prefix
            elif flags in (8, 12):
                pos = blob.index(0, pos, min(end, pos + 1025)) + 1
            elif flags in (16, 20):
                _, pos = number(pos, end)
            elif flags not in (1, 2, 5, 6):
                raise ValueError
            if pos != end:
                raise ValueError
        at = end + 1
        for _ in range(blob[end]):
            stop = blob.index(0, at, at + 1025 - len(prefix))
            if stop == at:
                raise ValueError
            text += len(prefix) + stop - at
            child_at = at
            offset, at = number(stop + 1, len(blob))
            if offset >= len(blob) or offset in seen or len(seen) >= 65_536 or text > 16_777_216:
                raise ValueError
            seen.add(offset)
            pending.append((offset, prefix + blob[child_at:stop]))
        if used.find(1, start, at) >= 0:
            raise ValueError
        used[start:at] = b'\x01' * (at - start)
    return {address: raw[1:].decode('ascii') for address, raw in names.items()
            if raw and counts[raw] == 1 and raw.startswith(b'_$s') and raw.isascii()}


def exports(image):
    data = image.data
    at, command = 32, None
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        kind, size = struct.unpack_from('<2I', data, at)
        if kind in (0x80000033, *M.LC_DYLD_INFO):
            delta = 8 if kind == 0x80000033 else 40
            if command or size < delta + 8:
                return {}
            command = struct.unpack_from('<2I', data, at + delta)
        at += size
    if command:
        offset, length = command
        if 0 < length <= 8_388_608 and offset + length <= len(data):
            try:
                return {hex(k): v for k, v in trie(data[offset:offset + length], image.base).items()}
            except ValueError:
                pass
    return {}


def identifier(text):
    match = re.match(r'[1-9][0-9]{0,3}', text)
    if not match:
        return '', ''
    start = match.end()
    end = start + int(match[0])
    if end > len(text) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', text[start:end]):
        return '', ''
    return text[start:end], text[end:]


def protocol_name(symbol, member=False):
    """An independently known owner, even when the member's signature is unsupported."""
    if not symbol or len(symbol) > 1024 or not symbol.startswith('$s'):
        return None
    module, rest = identifier(symbol[2:])
    owner, end = identifier(rest)
    if member:
        if not end.startswith('P') or not end.endswith('Tq'):
            return None
    elif end != 'Mp':
        return None
    return module + '.' + owner


def spelled(protocol, requirement):
    """Match all bytes of an exported or imported pair. Returns (kind, signature)."""
    if not protocol_name(protocol) or not requirement or len(requirement) > 1024:
        return None
    if not requirement.startswith(protocol[:-2] + 'P'):
        return None
    _, tail = identifier(requirement[len(protocol) - 1:])
    if not tail.endswith('Tq'):
        return None
    suffix = tail[:-2]
    access = {'Sivg': 'getter', 'SivgZ': 'getter', 'Sivs': 'setter', 'SivM': 'modifyCoroutine'}
    if suffix in access:
        kind = access[suffix]
        return kind, dict(receiver='metatype' if suffix.endswith('Z') else 'instance',
                          parameters=['Int'] if kind == 'setter' else [],
                          result='Int' if kind == 'getter' else 'Void', effects='sync')
    method = re.fullmatch(r'(Siy|yS2i|yySi)(YaK|Ya|K|)F', suffix)
    if not method:
        return None
    effects = {'': 'sync', 'K': 'throws', 'Ya': 'async', 'YaK': 'asyncThrows'}
    return 'method', dict(receiver='instance', parameters=[] if method[1] == 'Siy' else ['Int'],
                          result='Void' if method[1] == 'yySi' else 'Int', effects=effects[method[2]])


# §4. Only declarations in the supported scalar subset reach this lowering.
def placement(kind, signature, callee_allocated=False):
    effect, result = signature['effects'], signature['result']
    count = len(signature['parameters'])
    asynchronous = effect in ('async', 'asyncThrows')
    indirect = result in ('opaqueSelf', 'opaqueAssociated')
    if callee_allocated or (kind != 'method' and effect != 'sync') or (indirect and asynchronous):
        return None
    if kind == 'init':
        if result != 'opaqueSelf' or signature['receiver'] != 'metatype':
            return None
    elif kind == 'getter':
        if count or result not in ('Int', 'opaqueAssociated'):
            return None
    elif kind in ('setter', 'modifyCoroutine'):
        if count != int(kind == 'setter') or result != 'Void':
            return None
    elif kind != 'method':
        return None
    incoming = {'self': 'x20', 'parameters': ['x' + str(n) for n in range(count)]}
    if kind == 'modifyCoroutine':
        incoming['coroutineBuffer'] = 'x0'
        count = 1
    incoming.update(metadata='x' + str(count), witnessTable='x' + str(count + 1))
    if indirect:
        incoming['indirectResult'] = 'x8'
    if effect == 'throws':
        incoming['error'] = 'x21'
    if asynchronous:
        incoming['asyncContext'] = 'x22'
    return incoming


# §5. An exact, bounded, canonical document. Never take an address of code or a register from it.
def declarations(data, digest):
    if data is None:
        return {}
    invalid = Refusal('invalidDeclarations')
    if len(data) > BOUND:
        raise invalid
    depth, quoted, escaped = 0, False, False
    for byte in data:
        if escaped:
            escaped = False
        elif byte == 34:
            quoted = not quoted
        elif quoted:
            escaped = byte == 92
        elif byte in (91, 123):
            depth += 1
            if depth > 4:
                raise invalid
        elif byte in (93, 125):
            depth -= 1
            if depth < 0:
                raise invalid
    try:
        document = json.loads(data.decode('ascii'))
        if canonical(document) != data:
            raise invalid
    except (ValueError, RecursionError):
        raise invalid from None
    if (not isinstance(document, dict) or set(document) != {'kind', 'schemaVersion', 'sha256', 'requirements'}
            or document['kind'] != 'airs.swift-witness-declarations' or type(document['schemaVersion']) is not int
            or document['schemaVersion'] != 1 or not isinstance(document['sha256'], str)
            or not re.fullmatch('[a-f0-9]{64}', document['sha256'])
            or not isinstance(document['requirements'], list) or len(document['requirements']) > 4096):
        raise invalid
    result, seen = {}, set()
    for item in document['requirements']:
        if not isinstance(item, dict) or not isinstance(item.get('kind'), str):
            raise invalid
        kind = item['kind']
        keys = {'protocol', 'declaration', 'kind', 'index'}
        if kind in D.FUNCTION_REQUIREMENTS:
            keys.update(FIELDS)
            if (item.get('receiver') not in ('instance', 'metatype')
                    or item.get('result') not in ('Int', 'Void', 'opaqueSelf', 'opaqueAssociated')
                    or item.get('effects') not in ('sync', 'throws', 'async', 'asyncThrows')
                    or not isinstance(item.get('parameters'), list) or len(item['parameters']) > 6
                    or any(p != 'Int' for p in item['parameters'])):
                raise invalid
        elif kind not in DATA:
            raise invalid
        if set(item) != keys or type(item['index']) is not int or not 0 <= item['index'] < 65536:
            raise invalid
        pair = item['protocol'], item['declaration']
        if not all(isinstance(key, str) and re.fullmatch('[!-~]{1,1024}', key) for key in pair):
            raise invalid
        if pair[0].startswith('0x'):
            if not all(re.fullmatch('0x(?:0|[1-9a-f][a-f0-9]{0,15})', key) for key in pair):
                raise invalid
        elif not all(key.startswith('$s') and key.endswith(end) and len(key) > 4
                     for key, end in zip(pair, ('Mp', DATA.get(kind, 'Tq')))):
            raise invalid
        index = pair[0], item['index']
        if pair in result or index in seen:
            raise invalid
        result[pair] = item
        seen.add(index)
    if document['sha256'] != digest:
        raise Refusal('declarationImage')
    return result


# §§2 and 6. Keep the stored evidence even when a declaration or placement is missing.
STORED = ('content', 'function', 'asyncRecord', 'contextSize', 'symbol', 'target',
          'value', 'empty', 'witnessTable', 'typeName', 'accessor')
TABLE_KEYS = ('address', 'kind', 'reason', 'unread', 'provisional', 'dynamic', 'wordsReason')


def entry(slot, owner, names, supplied):
    row = selected(slot, STORED + ('table', 'tableKind', 'from', 'declaration', 'declarationSymbol', 'index'))
    row.update(conformance=owner['address'], basis='image')
    delta = 4 if slot['tableKind'] == 'runtimeWitness' else 0
    row['witnessWord'] = hex(int(slot['from'], 16) + delta)
    if 'role' in slot:
        row['kind'] = slot['role']

    def finish(reason=None):
        if reason:
            row.update(state='unknown', reason=reason)
        else:
            row['state'] = 'complete'
        return row

    if slot.get('reason') not in (None, 'importedProtocol'):
        return finish(slot['reason'])
    proto = owner['protocol']
    key = proto.get('address') or proto.get('symbol')
    decl = slot.get('declaration') or slot.get('declarationSymbol')
    if not key:
        return finish('protocol')
    if not decl:
        return finish('requirement')
    local = 'address' in proto
    if local != ('declaration' in slot) or ('declaring' in slot and slot['declaring'] != key):
        return finish('declarationMismatch')
    owner_symbol, member_symbol = (names.get(key), names.get(decl)) if local else (key, decl)
    known = [n for n in (protocol_name(owner_symbol), protocol_name(member_symbol, True),
                         proto.get('name')) if n is not None]
    if any(n != known[0] for n in known[1:]):
        return finish('declarationMismatch')
    image = spelled(owner_symbol, member_symbol)
    given = supplied.get((key, decl)) if len(key) <= 1024 and len(decl) <= 1024 else None
    kind, signature = row.get('kind'), None
    if given:
        proposed = given['kind']
        signature = selected(given, FIELDS) or None
        if (image and image != (proposed, signature)) or ('index' in row and given['index'] != row['index']):
            return finish('declarationMismatch')
    elif image:
        proposed, signature = image
    else:
        proposed = kind
    if kind and proposed != kind:
        return finish('declarationMismatch')
    if signature:
        asynchronous = signature['effects'] in ('async', 'asyncThrows')
        if (local and (bool(slot.get('instance')) != (signature['receiver'] == 'instance')
                       or bool(slot.get('async')) != asynchronous)
                or 'function' in row and ('asyncRecord' in row) != asynchronous):
            return finish('declarationMismatch')
    if not proposed:
        return finish('requirementKind')
    row['kind'] = proposed
    if given:
        row.update(basis='supplied', index=given['index'])
    elif image:
        row['basis'] = 'export' if local else 'import'
    if signature:
        row['signature'] = signature
        if 'function' in row:
            incoming = placement(proposed, signature, slot.get('calleeAllocated', False))
            if incoming:
                row['incoming'] = incoming
    if 'index' not in row:
        return finish('requirementIndex')
    if proposed in DATA:
        target = {'baseProtocol': 'witnessTable', 'associatedType': 'typeName',
                  'associatedConformance': 'accessor'}[proposed]
        return finish(None if target in row else 'dataTarget')
    if 'function' not in row:
        return finish('functionAddress')
    if not signature:
        return finish('declarationMissing')
    return finish(None if 'incoming' in row else 'unsupportedConvention')


def inventory(metadata, dispatch, names, supplied):
    groups, owners, patterns = defaultdict(list), {}, []
    records = {c['address']: c for c in metadata['conformances']}
    for table in dispatch['tables']:
        if table['kind'] not in TABLES:
            continue
        who = table['conformance']
        groups[who].append(selected(table, TABLE_KEYS))
        pair = table['kind'], table['address']
        if table['state'] == 'proven':
            if pair in owners:
                raise Refusal('ambiguousWitnessTable')
            owners[pair] = records[who]
        for item in table.get('words', ()):
            patterns.append(dict(selected(item, STORED), conformance=who, table=table['address'],
                                 tableKind=table['kind'], wordIndex=item['index'], witnessWord=item['address'],
                                 state='unknown', reason='untypedPattern', basis='image', **{'from': item['address']}))
    conformances = []
    for record in metadata['conformances']:
        item = selected(record, ('address', 'type', 'protocol'))
        item['tables'] = groups[record['address']]
        if not item['tables']:
            item['reason'] = (record.get('declined') or ['noTable'])[0]
        conformances.append(item)
    rows = []
    for slot in dispatch['slots']:
        if slot['tableKind'] in TABLES and slot.get('role') != 'conformanceDescriptor':
            owner = owners.get((slot['tableKind'], slot['table']))
            if not owner:
                raise Refusal('ambiguousWitnessTable')
            rows.append(entry(slot, owner, names, supplied))
    rows.extend(patterns)
    counts = dict(conformances=len(conformances), entries=len(rows),
                  complete=sum(row['state'] == 'complete' for row in rows),
                  incoming=sum('incoming' in row for row in rows),
                  unknown=dict(Counter(row['reason'] for row in rows if 'reason' in row)))
    document = selected(dispatch, ('image', 'sections', 'metadataModel', 'functionModel', 'pointerModel'))
    document.update(kind=KIND, schemaVersion=1, model=MODEL, dispatchModel=dispatch['model'],
                    conformances=conformances, entries=rows, counts=counts)
    # None of D's separately bounded name or pattern fields occur in this document.
    D.limits(document)
    return document


def read_witness_entries(data: bytes, declaration_data: bytes | None = None) -> dict:
    reader = D.Reader(bytes(data))
    dispatch = reader.document()
    supplied = declarations(declaration_data, dispatch['image']['sha256'])
    return inventory(reader.metadata, dispatch, exports(reader.image), supplied)


def lines(document: dict) -> bytes:
    header = {k: v for k, v in document.items() if k not in ('entries', 'conformances')}
    records = [canonical(dict(header, row='image'))]
    image = {'image': document['image']['uuid']} if 'uuid' in document['image'] else {}
    for key, kind in (('conformances', 'conformance'), ('entries', 'entry')):
        records.extend(canonical(dict(row, row=kind, **image)) for row in document[key])
    return b''.join(records)


def read_declarations(path):
    if path is None:
        return None
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode) or status.st_size > BOUND:
            raise Refusal('invalidDeclarations')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            result = stream.read(BOUND + 1)
        after = os.fstat(descriptor)
        if (len(result) != status.st_size or after.st_mtime_ns != status.st_mtime_ns
                or after.st_ctime_ns != status.st_ctime_ns):
            raise Refusal('invalidDeclarations')
        return result
    finally:
        os.close(descriptor)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read the stored Swift protocol witnesses of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--declarations')
    parser.add_argument('--lines', action='store_true')
    args = parser.parse_args(argv)
    try:
        supplied = read_declarations(args.declarations)
        with open(args.image, 'rb') as stream:
            data = M.select_slice(stream.read(4 * M.IMAGE_LIMIT + 1), args.arch)
        document = read_witness_entries(data, supplied)
        sys.stdout.buffer.write(lines(document) if args.lines else canonical(document))
    except Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
