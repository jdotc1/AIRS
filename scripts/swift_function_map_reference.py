#!/usr/bin/env python3
"""Reference reader for the function map of one ARM64 Mach-O Swift image.

This is the check on the native reader. It follows
docs/swift/SWIFT_FUNCTION_MAP_CONTRACT.md, and the parts below name its
sections, in order. "M" is the contract it builds on, read by
swift_metadata_reference.py. Inspected bytes are data: nothing is loaded or
executed.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
import heapq
import importlib.util
from pathlib import Path
import struct
import sys

# M's reader stands beside this file. It is loaded by path because an isolated
# interpreter does not have this folder on its module path.
_spec = importlib.util.spec_from_file_location(
    'swift_metadata_reference', Path(__file__).resolve().parent / 'swift_metadata_reference.py')
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal, align4 = M.compact, M.hexadecimal, M.align4

KIND = 'airs.swift-function-map'
MODEL = 'swift-function-map-v1'

# §3.2: the flags word of a section.
INSTRUCTIONS = 0x80000000 | 0x400
SYMBOL_STUBS = 8
# §4
METHOD_KINDS = ('method', 'init', 'getter', 'setter', 'modifyCoroutine', 'readCoroutine')
METHOD_UNRECOGNIZED = 0xFFA0
# Every trait that moves the parts after the generic context is in M's `traits`.
FIXED_SIZE = {'class': 44, 'struct': 28, 'enum': 28}
# §5: requirement kinds that are not functions.
NOT_FUNCTIONS = ('baseProtocol', 'associatedType', 'associatedConformance')
# §7
ASYNC_LISTS = (('__swift_as_entry', 'asyncEntries'), ('__swift_as_ret', 'asyncReturns'),
               ('__swift_as_cont', 'asyncContinuations'))
TYPE_SECTIONS = ('__swift5_types', '__swift5_types2', '__swift5_protos', '__swift5_proto')


# §1 What an entry means: the reader states what a table holds and nothing more.

# §2 Tables. `types`, `protocols` and `conformances` follow M's lists one for one.


# §3 Functions -----------------------------------------------------------------

class Declaration:
    """§3.1: what an entry's word or slot must lead to.

    form is 'code', 'async', 'coroutine' (callee-allocated) or 'open'; a reason
    means that the declaration is declined.
    """

    def __init__(self, form='code', reason=None):
        self.form, self.reason = form, reason


PLAIN = Declaration()


def imported_declaration(symbol: str) -> Declaration:
    """§3.1: a method or requirement of another image."""
    if not (symbol.startswith('$s') and symbol.endswith('Tq')):
        return Declaration(reason='importedSymbolKind')
    stem = symbol[:-2]
    if stem.endswith('Z'):
        stem = stem[:-1]
    return Declaration('coroutine' if stem.endswith(('vx', 'vy', 'ix', 'iy')) else 'open')


def flagged_declaration(keys: dict) -> Declaration:
    """The declaration that the flags of a method or requirement describe."""
    if keys.get('calleeAllocated'):
        return Declaration('coroutine')
    return Declaration('async') if keys.get('async') else PLAIN


class Sections:
    """§3.2: the section of an address, by its flags word.

    M keeps no section flags, so the load commands, which M has checked, are
    walked again. A segment can have a great many sections, and there can be
    millions of entries: each segment gets a sorted table of the address ranges
    with the flags of the first section, in command order, that holds 4 bytes.
    """

    def __init__(self, image):
        self.image = image
        self.tables: dict = {}
        data = image.data
        count = struct.unpack_from('<I', data, 16)[0]
        position, segments = 32, iter(image.segments)
        self.raw: dict = {}
        for _ in range(count):
            command, size = struct.unpack_from('<2I', data, position)
            if command == M.LC_SEGMENT_64:
                self.raw[id(next(segments))] = [
                    (*struct.unpack_from('<2Q', data, at + 32), struct.unpack_from('<I', data, at + 64)[0])
                    for at in range(position + 72, position + size, 80)]
            position += size

    def _table(self, segment):
        # A section holds [a, a + 4) when a lies in [start, start + length - 3).
        ranges = sorted((start, start + length - 3, order, flags)
                        for order, (start, length, flags) in enumerate(self.raw[id(segment)])
                        if length >= 4)
        points = sorted({point for start, end, _, _ in ranges for point in (start, end)})
        found, open_ranges, following = [], [], 0
        for point in points:
            while following < len(ranges) and ranges[following][0] <= point:
                _, end, order, flags = ranges[following]
                heapq.heappush(open_ranges, (order, end, flags))
                following += 1
            while open_ranges and open_ranges[0][1] <= point:
                heapq.heappop(open_ranges)
            found.append(open_ranges[0][2] if open_ranges else None)
        return points, found

    def flags(self, address: int):
        """The flags of the section of 4 mapped bytes, or None."""
        segment = self.image.segment_of(address, 4)
        table = self.tables.get(id(segment))
        if table is None:
            table = self.tables[id(segment)] = self._table(segment)
        at = bisect_right(table[0], address) - 1
        return table[1][at] if at >= 0 else None


def empty(image, fixups, at: int) -> bool:
    """A slot is eight mapped zero bytes and, with version 2 of the pointers on an image with opcodes,
    one that no fixup less than 8 bytes away writes: such an image keeps zeros where the loader binds."""
    if not image.mapped(at, 8) or image.read(at, 8) != bytes(8):
        return False
    return not (isinstance(fixups, M.OpcodeFixups) and fixup_near(fixups, at))


def fixup_near(fixups, at: int) -> bool:
    """Whether the opcodes state a fixup less than 8 bytes from `at`."""
    return any(address in fixups.found for address in range(at - 7, at + 8))


class Targets:
    """§3 and §3.2: the function object of a word or a slot."""

    def __init__(self, image, fixups):
        self.image, self.fixups = image, fixups
        self.sections = Sections(image)

    def code_address(self, address: int) -> None:
        self.image.record(address, 4)
        flags = self.sections.flags(address)
        if flags is None or not flags & INSTRUCTIONS:
            raise Declined('notCode')
        if flags & 0xFF == SYMBOL_STUBS:
            raise Declined('stub')

    def code(self, address: int) -> dict:
        self.code_address(address)
        return {'function': hexadecimal(address)}

    def async_record(self, address: int) -> dict:
        image = self.image
        image.record(address, 8)
        function = image.direct(address)
        if function is None:
            raise Declined('nullReference')
        self.code_address(function)
        return {'function': hexadecimal(function), 'asyncRecord': hexadecimal(address),
                'contextSize': image.u32(address + 4)}

    def local(self, form: str, address: int) -> dict:
        try:
            if form == 'async':
                return self.async_record(address)
            if form == 'code':
                return self.code(address)
            # Open: a symbol does not always say that a function is async.
            try:
                return self.code(address)
            except Declined as error:
                if error.reason != 'notCode':
                    raise
            try:
                return self.async_record(address)
            except Declined:
                raise Declined('notCode') from None
        except Declined as error:
            return {'declined': error.reason}

    def word(self, at: int, declaration: Declaration = PLAIN) -> dict:
        """The entry of a direct word at a mapped address."""
        if declaration.reason:
            return {'declined': declaration.reason}
        target = self.image.direct(at)
        if target is None:
            return {}
        if declaration.form == 'coroutine':
            return {'declined': 'calleeAllocated'}
        return self.local(declaration.form, target)

    def slot(self, at: int, declaration: Declaration) -> dict:
        """The entry of a pointer slot."""
        if declaration.reason:
            return {'declined': declaration.reason}
        image = self.image
        if not at % 4 and empty(image, self.fixups, at):
            return {}
        if declaration.form == 'coroutine':
            return {'declined': 'calleeAllocated'}
        try:
            kind, target = self.fixups.resolve(at)
        except Declined as error:
            return {'declined': error.reason}
        if kind == 'import':
            return {'symbol': target}
        return self.local(declaration.form, target)


# The reader -------------------------------------------------------------------

class Protocol:
    """What §5 and §6 need of one protocol of M's list."""

    def __init__(self, entry):
        self.address = int(entry['address'], 16)
        declined = entry.get('declined', ())
        self.located = not any(item.startswith(('requirementSignature:', 'requirements:'))
                               for item in declined)
        self.requirements = entry.get('requirements', []) if self.located else []
        self.first = None  # the address of the first requirement

    def keys(self, index):
        """§5: (the keys an entry takes from requirement `index`, its declaration)."""
        requirement = self.requirements[index]
        if 'declined' in requirement:
            return ({'kind': requirement.get('kind')},
                    Declaration(reason=requirement['declined']))
        keys = {name: requirement.get(name) for name in ('kind', 'instance', 'async', 'calleeAllocated')}
        return keys, flagged_declaration(keys)


class Reader:
    def __init__(self, data: bytes, pointers=1):
        # M reads first: an image that it refuses is refused here with the same code.
        # A document that builds on this one can name version 2 of the pointers; this one reads version 1.
        self.m = M.Reader(data, pointers=pointers)
        self.metadata = self.m.document()
        self.image, self.fixups = self.m.image, self.m.fixups
        self.targets = Targets(self.image, self.fixups)
        self.items = self.strings = 0
        self.lengths: dict[str, int] = {}
        self.entries = {'total': 0, 'functions': 0, 'imported': 0, 'empty': 0, 'declined': 0}
        self.declined_parts: dict[str, int] = {}
        self.method_tables: dict = {}  # class address: (first entry, [(keys, declaration)])
        self.protocols: dict[int, Protocol] = {}

    # M §3.1 Limits, counted for this document by itself. Items are counted from
    # stored counts, before the slots are read; strings as each object is made.
    def add_items(self, count: int) -> None:
        self.items += count
        if self.items > M.ITEM_LIMIT:
            raise Refusal('documentLimit')

    def account(self, value) -> None:
        if isinstance(value, str):
            length = self.lengths.get(value)
            if length is None:
                length = self.lengths[value] = M.utf8_length(value)
            self.strings += length
            if self.strings > M.STRING_LIMIT:
                raise Refusal('documentLimit')
        elif isinstance(value, dict):
            for item in value.values():
                self.account(item)
        elif isinstance(value, list):
            for item in value:
                self.account(item)

    def count(self, function: dict) -> None:
        """§8 `entries`: each element counts once, by its own keys."""
        key = ('functions' if 'function' in function else 'imported' if 'symbol' in function
               else 'declined' if 'declined' in function else 'empty')
        self.entries[key] += 1
        self.entries['total'] += 1

    def entry(self, keys: dict, function: dict) -> dict:
        self.count(function)
        made = compact({**keys, **function}, ('index', 'address', 'class', 'contextSize'))
        self.account(made)
        return made

    def declined(self, entry: dict, parts: list) -> None:
        if parts:
            entry['declined'] = sorted(set(parts))
            self.add_items(len(entry['declined']))
            for part in entry['declined']:
                self.declined_parts[part] = self.declined_parts.get(part, 0) + 1

    # §4 Types -----------------------------------------------------------------

    def type_object(self, known: dict):
        """(the type's object, where its overrides stand or None)."""
        address, kind = int(known['address'], 16), known['kind']
        entry = {'address': known['address'], 'kind': kind, 'name': known['name']}
        parts: list[str] = []
        overrides = None
        self.completion_or_accessor(entry, 'accessor', address + 12)
        missing = known.get('declined', ())
        if any(item.startswith('generic:') or item == 'trailing:unrecognizedFlags' for item in missing):
            parts.append('tables:notLocated')
        else:
            traits = known.get('traits', ())
            position = address + FIXED_SIZE[kind]
            if 'generic' in traits:
                # A class, struct or enum has two pointers before the header.
                position = self.m.generic_context(position + 8).end
            position = align4(position)
            part = None
            try:
                if 'resilientSuperclass' in traits:
                    part = 'resilientSuperclass'
                    self.image.require(position, 4)
                    position += 4
                size = (4 if 'foreignInitialization' in traits
                        else 12 if 'singletonInitialization' in traits else 0)
                if size:
                    part = 'completion'
                    self.image.require(position, size)
                    position += size
                    self.completion_or_accessor(entry, 'completion', position - 4)
                if 'vtable' in traits:
                    part = 'methods'
                    position = self.methods(address, position, entry)
                if 'overrideTable' in traits:
                    part = 'overrides'
                    count = self.image.u32(position)
                    self.image.require(position, 4 + 12 * count)
                    self.add_items(count)
                    overrides = (position + 4, count)
            except Declined as error:
                parts.append('%s:%s' % (part, error.reason))
        self.declined(entry, parts)
        self.account({key: entry[key] for key in ('address', 'kind', 'name')})
        self.account(entry.get('declined', []))
        return entry, overrides

    def completion_or_accessor(self, entry, key, at):
        function = self.targets.word(at)
        if function:
            self.count(function)
            self.account(function)
            entry[key] = function

    # §4 Methods
    def methods(self, class_address, position, entry) -> int:
        image = self.image
        image.require(position, 8)
        offset, count = image.u32(position), image.u32(position + 4)
        image.require(position, 8 + 8 * count)
        self.add_items(count)
        entry['methodTableOffset'] = offset
        first = position + 8
        infos, methods = [], []
        for index in range(count):
            at = first + 8 * index
            flags = image.u32(at)
            number = flags & 15
            if number >= len(METHOD_KINDS):
                keys, declaration = {}, Declaration(reason='methodKind:%d' % number)
            elif flags & METHOD_UNRECOGNIZED:
                keys = {'kind': METHOD_KINDS[number], 'unrecognizedFlags': flags & METHOD_UNRECOGNIZED}
                declaration = Declaration(reason='unrecognizedFlags')
            else:
                coroutine = number >= 4
                keys = {'kind': METHOD_KINDS[number], 'instance': bool(flags & 0x10),
                        'async': not coroutine and bool(flags & 0x40),
                        'calleeAllocated': coroutine and bool(flags & 0x40)}
                declaration = flagged_declaration(keys)
            infos.append((keys, declaration))
            methods.append(self.entry({'index': index, 'address': hexadecimal(at), **keys},
                                      self.targets.word(at + 4, declaration)))
        if methods:
            entry['methods'] = methods
        self.method_tables[class_address] = (first, infos)
        return first + 8 * count

    # §4 Overrides. They wait until every method table is known, because the
    # class of an override may stand later in the list.
    def overrides(self, first: int, count: int) -> list:
        found = []
        for index in range(count):
            at = first + 12 * index
            record = self.class_reference(at)
            method, keys, declaration = self.overridden(at + 4, record)
            keys = {key: value for key, value in keys.items() if key != 'unrecognizedFlags'}
            found.append(self.entry(
                {'index': index, 'address': hexadecimal(at), 'class': record, 'method': method, **keys},
                self.targets.word(at + 8, declaration)))
        return found

    def class_reference(self, at: int) -> dict:
        value = self.image.i32(at)
        if not value:
            return {'declined': 'nullReference'}
        return self.m.indirectable_reference(at, value, 0, ('class',)).record

    def overridden(self, at: int, class_record: dict):
        """(the `method` object, the method's keys, the entry's declaration)."""
        value = self.image.i32(at)
        if not value:
            return {}, {}, Declaration(reason='nullReference')
        if value & 1:
            try:
                kind, target = self.fixups.resolve(at + (value & ~1))
            except Declined as error:
                return {}, {}, Declaration(reason=error.reason)
            if kind == 'import':
                return {'symbol': target}, {}, imported_declaration(target)
        else:
            target = at + value
            if not 0 <= target < M.U64_END:  # M §1: no address is below 0 or wraps
                return {}, {}, Declaration(reason='unmappedAddress')
        method = {'address': hexadecimal(target)}
        # A local class: its record has an address and no symbol.
        if 'address' in class_record and 'symbol' not in class_record:
            table = self.method_tables.get(int(class_record['address'], 16))
            if table is not None:
                first, infos = table
                index, rest = divmod(target - first, 8)
                if not rest and 0 <= index < len(infos):
                    method['index'] = index
                    keys, declaration = infos[index]
                    return method, keys, declaration
        return method, {}, Declaration(reason='methodDescriptor')

    # §5 Protocols -------------------------------------------------------------

    def protocol_object(self, known: dict) -> dict:
        protocol = self.protocols[int(known['address'], 16)]
        entry = {'address': known['address'], 'name': known['name']}
        self.account(entry)
        parts = []
        if not protocol.located:
            parts.append('defaults:notLocated')
        else:
            defaults = []
            for index, requirement in enumerate(protocol.requirements):
                if requirement.get('kind') in NOT_FUNCTIONS:
                    continue
                at = protocol.first + 8 * index
                if not self.image.i32(at + 4):
                    continue
                self.add_items(1)
                keys, declaration = protocol.keys(index)
                defaults.append(self.entry({'index': index, 'address': hexadecimal(at), **keys},
                                           self.targets.word(at + 4, declaration)))
            if defaults:
                entry['defaults'] = defaults
        self.declined(entry, parts)
        self.account(entry.get('declined', []))
        return entry

    def index_protocols(self):
        for known in self.metadata['protocols']:
            protocol = Protocol(known)
            if protocol.located:
                # M read the signature and the requirements, so both counts stand.
                protocol.first = protocol.address + 24 + 12 * self.image.u32(protocol.address + 12)
            self.protocols[protocol.address] = protocol

    # §6 Conformances ----------------------------------------------------------

    def conformance_object(self, known: dict) -> dict:
        address = int(known['address'], 16)
        entry = compact({'address': known['address'], 'type': known['type'].get('name'),
                         'protocol': known['protocol'].get('name')}, ('address',))
        self.account(entry)
        parts: list[str] = []
        missing = known.get('declined', ())
        parts.extend('witnesses:' + item.partition(':')[2]
                     for item in missing if item.startswith('witnessTable:'))
        if 'witnessTable' in known:
            try:
                witnesses = self.witness_table(int(known['witnessTable'], 16), address, known['protocol'])
                if witnesses:
                    entry['witnesses'] = witnesses
            except Declined as error:
                parts.append('witnesses:' + error.reason)
        if 'resilientWitnesses' in known.get('traits', ()):
            if any(item.startswith(('trailing:', 'conditions:')) for item in missing):
                parts.append('resilientWitnesses:notLocated')
            else:
                try:
                    witnesses = self.resilient_witnesses(address, known['flags'], known['protocol'])
                    if witnesses:
                        entry['resilientWitnesses'] = witnesses
                except Declined as error:
                    parts.append('resilientWitnesses:' + error.reason)
        self.declined(entry, parts)
        self.account(entry.get('declined', []))
        return entry

    def located_protocol(self, reference: dict):
        """Check 3 of the witness table: the protocol's requirements were read."""
        if 'address' not in reference:
            return None
        protocol = self.protocols.get(int(reference['address'], 16))
        return protocol if protocol is not None and protocol.located else None

    def witness_table(self, table: int, conformance: int, reference: dict) -> list:
        image = self.image
        cleared = not table % 4 and empty(image, self.fixups, table)
        if cleared or self.fixups.resolve(table) != ('local', conformance):
            raise Declined('witnessTableHeader')
        if 'symbol' in reference:
            raise Declined('importedProtocol')
        protocol = self.located_protocol(reference)
        if protocol is None:
            raise Declined('notLocated')
        count = len(protocol.requirements)
        image.require(table, 8 * (count + 1))
        self.add_items(count)  # every slot after the first, listed or not
        found = []
        for index, requirement in enumerate(protocol.requirements):
            if requirement.get('kind') in NOT_FUNCTIONS:
                continue
            at = table + 8 * (index + 1)
            keys, declaration = protocol.keys(index)
            found.append(self.entry({'index': index, 'address': hexadecimal(at), **keys},
                                    self.targets.slot(at, declaration)))
        return found

    # §6 Resilient witnesses
    def resilient_witnesses(self, address: int, flags: int, reference: dict) -> list:
        image = self.image
        # Parts 1 to 3 of M §10 stand before the count.
        position = address + 16 + (4 if flags & 0x40 else 0)
        position += 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24)
        count = image.u32(position)
        image.require(position, 4 + 8 * count)
        self.add_items(count)  # every stored witness, listed or not
        protocol = self.located_protocol(reference)
        found = []
        for index in range(count):
            at = position + 4 + 8 * index
            made = self.requirement_of(at, protocol)
            if made is None:
                continue
            requirement, keys, declaration = made
            found.append(self.entry(
                {'index': index, 'address': hexadecimal(at), 'requirement': requirement, **keys},
                self.targets.word(at + 4, declaration)))
        return found

    def requirement_of(self, at: int, protocol):
        """(the `requirement` object, its keys, the declaration), or None when not listed."""
        value = self.image.i32(at)
        if not value:
            return {}, {}, Declaration(reason='nullReference')
        if value & 1:
            try:
                kind, target = self.fixups.resolve(at + (value & ~1))
            except Declined as error:
                return {}, {}, Declaration(reason=error.reason)
            if kind == 'import':
                if target.startswith('$s') and target.endswith(('Tl', 'Tn', 'Tb')):
                    return None
                return {'symbol': target}, {}, imported_declaration(target)
        else:
            target = at + value
            if not 0 <= target < M.U64_END:
                return {}, {}, Declaration(reason='unmappedAddress')
        requirement = {'address': hexadecimal(target)}
        if protocol is not None:
            index, rest = divmod(target - protocol.first, 8)
            if not rest and 0 <= index < len(protocol.requirements):
                if protocol.requirements[index].get('kind') in NOT_FUNCTIONS:
                    return None
                requirement['index'] = index
                return (requirement, *protocol.keys(index))
        return requirement, {}, Declaration(reason='requirementDescriptor')

    # §7 Parts of async functions ----------------------------------------------

    def async_section(self, name: str):
        """The first section of this name in __TEXT, as (address, size)."""
        wanted = name.encode()
        for segment in self.image.segments:
            if segment.name == b'__TEXT':
                for found, address, size in segment.sections:
                    if found == wanted:
                        return address, size
        return None

    def parts(self, name: str):
        """(the section object or None, the elements)."""
        where = self.async_section(name)
        if where is None:
            return None, []
        address, size = where
        records, read, declined, found = 0, 0, {}, []
        if address % 4:
            records, declined = 1, {'misalignedAddress': 1}
            self.add_items(1)
        elif not self.image.mapped(address, size):
            records, declined = 1, {'unmappedAddress': 1}
            self.add_items(1)
        else:
            read, rest = divmod(size, 4)
            records = read + bool(rest)
            self.add_items(records + read)  # the records and the elements they give
            for index in range(read):
                at = address + 4 * index
                found.append(self.entry({'index': index, 'address': hexadecimal(at)},
                                        self.targets.word(at)))
            if rest:
                declined = {'partialRecord': 1}
        section = compact({'name': name, 'address': hexadecimal(address), 'bytes': size,
                           'records': records, 'read': read, 'declined': declined},
                          ('name', 'address', 'bytes', 'records', 'read'))
        self.account(section)
        return section, found

    # §8 Document --------------------------------------------------------------

    def document(self) -> dict:
        metadata = self.metadata
        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL,
                    'metadataModel': metadata['model'], 'pointerModel': metadata['pointerModel'],
                    'image': metadata['image']}
        self.account(document)
        self.add_items(len(metadata['image']['pointers'].get('formats', ())))
        # The keys of a section row that this document's contract lists, by name.
        listed = ('name', 'address', 'bytes', 'records', 'read', 'declined')
        sections = [{key: s[key] for key in listed if key in s}
                    for s in metadata['sections'] if s['name'] in TYPE_SECTIONS]
        self.add_items(sum(s['records'] for s in sections))
        self.account(sections)

        for key in ('types', 'protocols', 'conformances'):
            self.add_items(len(metadata[key]))
        self.index_protocols()
        types = [self.type_object(known) for known in metadata['types']]
        for entry, where in types:
            if where is not None:
                found = self.overrides(*where)
                if found:
                    entry['overrides'] = found
        document['types'] = [entry for entry, _ in types]
        document['protocols'] = [self.protocol_object(known) for known in metadata['protocols']]
        document['conformances'] = [self.conformance_object(known)
                                    for known in metadata['conformances']]
        for name, key in ASYNC_LISTS:
            section, document[key] = self.parts(name)
            if section is not None:
                sections.append(section)
        self.add_items(len(sections))
        document.update(sections=sections, entries=self.entries, declinedParts=self.declined_parts)
        return document


# §9 Beside an audit: the join is made by the audit, not by this reader.

# §10 Checks: tests/test_swift_function_map_{reference,tables}.py.


def read_image(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Reader(bytes(data)).document()


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift function map of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            # A universal file may be larger than the limit of one slice; read a bounded amount.
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        output = canonical(read_image(M.select_slice(data, options.arch)))
    except Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
