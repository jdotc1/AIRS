#!/usr/bin/env python3
"""Reference reader of docs/swift/SWIFT_REFERENCES_CONTRACT.md: every place of a record that a copy has to
replace, and whether that list is all of them. The image is read as data and is never run."""

import argparse
import bisect
import importlib.util
import json
import struct
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


M = _load('swift_metadata_reference', _HERE / 'swift_metadata_reference.py')
Refusal, Declined = M.Refusal, M.Declined
compact, hexadecimal = M.compact, M.hexadecimal

KIND = 'airs.swift-references'
MODEL = 'swift-references-v2'  # registry/models.json
# §2: the kinds, and whether the layout is stated. A record of an observed layout is never complete.
STATED = dict.fromkeys(('conformanceDescriptor', 'classDescriptor', 'structDescriptor', 'enumDescriptor',
                        'protocolDescriptor', 'moduleDescriptor', 'extensionDescriptor', 'anonymousDescriptor',
                        'opaqueTypeDescriptor', 'fieldDescriptor', 'associatedTypeDescriptor', 'mangledName',
                        'cString', 'importedName', 'typeList', 'protocolList', 'conformanceList',
                        'witnessTable', 'metadataCache', 'structMetadata', 'enumMetadata', 'valueWitnessTable',
                        'resilientClassPattern', 'genericValuePattern', 'genericClassPattern',
                        'metadataExtraData', 'captureDescriptor', 'builtinDescriptor',
                        'multiPayloadDescriptor', 'keyPathPattern', 'keyPathArgumentWitnesses', 'genericEnvironment',
                        'asyncFunctionPointer', 'coroFunctionPointer'), True)
# The metadata kind of a struct and of an enum, by the kind of the descriptor.
VALUE_METADATA = {17: (0x200, 'structMetadata'), 18: (0x201, 'enumMetadata')}
# Kinds whose length or classes depend on what leads to them: read after every record that can.
LATE_KINDS = ('valueWitnessTable', 'metadataExtraData')
# objcIvarOffset is read after those: its length is what all the ivar lists that lead to it say.
LIST_SECTIONS = ((b'__swift5_types', 'typeList'), (b'__swift5_types2', 'typeList'),
                 (b'__swift5_protos', 'protocolList'), (b'__swift5_proto', 'conformanceList'))
# The kind field of a context descriptor, for the kinds that are records.
CONTEXT_KINDS = {0: 'moduleDescriptor', 1: 'extensionDescriptor', 2: 'anonymousDescriptor', 3: 'protocolDescriptor',
                 4: 'opaqueTypeDescriptor', 16: 'classDescriptor', 17: 'structDescriptor', 18: 'enumDescriptor'}
# §2.2: the type flags, bits 16 to 31 of the word, that this model reads.
VALUE_TYPE_FLAGS, CLASS_TYPE_FLAGS = 0x001F, 0xFFDF
KNOWN_FLAGS = 0xFF0FFFF8  # §2.1: bits 3–19 and 24–31
STRING_SECTIONS = ('__cstring', '__objc_methname', '__objc_classname', '__objc_methtype', '__swift5_reflstr')
DIRECT_CONTROLS = (0x01, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C)
KEYS = ('IA', 'IB', 'DA', 'DB')
# The load commands that a library ordinal counts, in their order.
# ProtocolRequirementFlags: the associated type and the associated conformance.
ASSOCIATED_KINDS = (7, 8)
# §2.23: the section whose gaps are read, the kinds that may stand in a gap and the flags that they may have,
# and the contexts that can be a parent.
GAP_SECTION = b'__constg_swiftt'
GAP_FLAGS = {'moduleDescriptor': 0, 'extensionDescriptor': 0xC0, 'anonymousDescriptor': 0x100C0,
             'opaqueTypeDescriptor': 0xFFFF00E0}
GAP_PARENTS = ('moduleDescriptor', 'extensionDescriptor', 'anonymousDescriptor', 'classDescriptor',
               'structDescriptor', 'enumDescriptor')
# §1: how often the image is read to settle addresses that two kinds lead to.
CLASH_PASSES = 8
# MethodDescriptorFlags and ProtocolRequirementFlags: IsAsyncMask, and the kinds of the coroutines, for which the
# same bit means a callee-allocated coroutine.
METHOD, REQUIREMENT = (0x40, (4, 5)), (0x20, (5, 6))
LIBRARY_COMMANDS = (0x0C, 0x80000018, 0x8000001F, 0x20, 0x80000023)


def libraries(data):
    """The install names that library ordinals count, from 1. None for a name that cannot be read."""
    found, position = [], 32
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        command, size = struct.unpack_from('<2I', data, position)
        if command in LIBRARY_COMMANDS:
            start = struct.unpack_from('<I', data, position + 8)[0] if size >= 24 else size
            name = data[position + start:position + size].split(b'\0')[0] if 24 <= start < size else b''
            found.append(name.decode('utf-8', 'replace') or None)
        position += size
    return found


class Record:
    """§1: one record while it is read. The layout claims its bytes; what nobody claims is not read."""

    def __init__(self, reader, address, kind):
        self.reader, self.address, self.kind = reader, address, kind
        self.end = None
        self.done = False  # read() has run
        self.alignment = 4
        self.length = 0  # the bytes claimed so far end here, from `address`
        self.claimed: list = []  # (offset, width, class)
        self.rows: dict = {}
        self.reasons: set = set()
        self.conformances: set = set()  # of a witness table: the descriptors that name it
        self.relies: set = set()  # §2.13: what its values hold for

    def claim(self, offset, width, class_='value'):
        self.claimed.append((offset, width, class_))
        self.length = max(self.length, offset + width)
        self.reader.items(1)

    def value(self, offset, width=4):
        self.claim(offset, width)

    def zero(self, offset, width):
        self.claim(offset, width, 'zero')

    def not_read(self, offset, width):
        self.claim(offset, width, 'notRead')

    def no_end(self, why):
        self.reasons.add('noEnd:' + why)

    def word(self, offset):
        return self.reader.image.u32(self.address + offset)

    def row(self, offset, width, form, **facts):
        self.claim(offset, width, 'reference')
        # §4: zero is left out of what is not marked.
        facts = {key: value for key, value in facts.items() if key not in ('tag', 'addend', 'high8') or value}
        self.rows[offset] = compact({'record': hexadecimal(self.address), 'offset': offset, 'width': width,
                                     'form': form, **facts}, ('record', 'offset', 'width', 'form'))

    def relative(self, offset, mask=0, slot=False, nullable=False):
        """A 4-byte reference relative to its place. `mask` is the tag bits; with `slot` given as a function of
        the word it says whether the reference goes through a pointer slot. The target, or None."""
        value = self.reader.image.i32(self.address + offset)
        if not value & ~mask:
            if not nullable:
                self.reasons.add('unresolved')
            self.value(offset)
            return None
        tag = value & mask
        target = self.address + offset + value - tag
        through = slot(value) if callable(slot) else slot
        if not 0 <= target < 1 << 64:  # no address at all
            self.reasons.add('unresolved')
            self.not_read(offset, 4)
            return None
        if not through:
            if not self.reader.in_memory(target):
                self.reasons.add('unresolved')
            self.row(offset, 4, 'relative', tag=tag, address=hexadecimal(target))
            return target
        found = self.reader.slot(target)
        if found is None or 'address' not in found and 'symbol' not in found:
            self.reasons.add('unresolved')
            found = {}
        self.row(offset, 4, 'relativeSlot', tag=tag, slot=hexadecimal(target),
                 **{key: found.get(key) for key in ('address', 'symbol', 'addend', 'ordinal', 'library', 'weak',
                                                    'ordinalOutOfRange')})
        return None

    def pointer(self, offset, mask=0, addend=0):
        """An 8-byte fixup slot of the record. `mask` is the tag bits of the layout, `addend` what the layout
        adds to the target. The target's address when it is local."""
        found = self.reader.slot(self.address + offset)
        if found is None:
            self.not_read(offset, 8)
            return None
        target = None
        if 'address' in found:
            value = int(found['address'], 16)
            target = (value & ~mask) - addend
            if not 0 <= target < 1 << 64:  # no address at all
                self.reasons.add('unresolved')
                self.not_read(offset, 8)
                return None
            found = {**found, 'address': hexadecimal(target), 'tag': value & mask, 'addend': addend}
            if not self.reader.in_memory(target):
                self.reasons.add('unresolved')
        form = 'bind' if 'symbol' in found else 'absolute'
        self.row(offset, 8, form, **found)
        return target

    def indirectable(self, offset, mask=1, **options):
        """A reference whose bit 0 says that it goes through a slot."""
        return self.relative(offset, mask=mask, slot=lambda word: word & 1, **options)

    def pad(self, offset, alignment=4):
        """The zero bytes in front of the next aligned part. Bytes that are not zero are not read."""
        end = offset + (-(self.address + offset) % alignment)
        if end > offset:
            if any(self.reader.image.read(self.address + offset, end - offset)):
                self.not_read(offset, end - offset)
            else:
                self.value(offset, end - offset)
        return end

    def requirement(self, at):
        """§2.3: one generic requirement of 12 bytes."""
        kind = self.word(at) & 0x1F
        self.value(at)
        self.name(at + 4)
        if kind == 0:
            if self.word(at + 8) & 2:  # an Objective-C protocol, not a context
                self.relative(at + 8, mask=3, slot=lambda word: word & 1)
            else:
                self.context(at + 8, mask=3)
        elif kind in (1, 2, 4):
            self.name(at + 8)
        elif kind in (5, 31):
            self.value(at + 8)
        else:
            self.not_read(at + 8, 4)
        return at + 12

    def context(self, offset, mask=1, slot=None, **options):
        """A reference to a context descriptor, which becomes a record when it is in the image."""
        target = self.relative(offset, mask=mask, slot=(lambda word: word & 1) if slot is None else slot, **options)
        address = self.rows.get(offset, {}).get('address')
        if address is not None and self.reader.trial is not None:
            self.reader.trial.append((int(address, 16), None))  # §2.23: a context, whatever its bytes say
        elif address is not None:
            self.reader.reach_context(int(address, 16))
        return target

    def name(self, offset, **options):
        """A relative reference to a mangled name."""
        target = self.relative(offset, **options)
        if target is not None:
            self.reader.reach(target, 'mangledName')
        return target


class References:
    def __init__(self, data: bytes, roots=(), source=None, read_gaps=True):
        self.given, self.source = roots, source
        self.read_gaps, self.found_gaps = read_gaps, False
        self.declined: list = []
        self.stated: set = set()  # the records that exist before the phase that is read
        self.rooted = False  # the records that the image states are read
        self.level: dict = {}  # address: 1 of a record that only a given root leads to, 2 of one from a gap
        self.gaps_declined: list = []
        self.trial = None  # §2.23: while a descriptor of a gap is tried, what it leads to
        self.tried = 0
        self.reading = None
        self.metadata = M.Reader(data, 2)
        self.image, self.fixups = self.metadata.image, self.metadata.fixups
        self.records: dict = {}
        self.queue: list = []
        self.late: list = []  # records of LATE_KINDS, read when the queue is empty
        self.last: list = []  # ivar offset variables, read when nothing else is left
        self.count = 0
        self.slots: dict = {}
        self.clashes: dict = {}  # address: the kinds that lead there
        self.clashed = False
        self.foreign: dict = {}  # point: other_image_superclass
        self.users = None  # table_users
        self.fixed = sorted(self.fixups.all())
        # §1: where not every fixup is known, no word of any record is known to be no pointer.
        if isinstance(self.fixups, M.OpcodeFixups):
            self.fixups_read = not self.fixups.failure
        else:
            self.fixups_read = not self.fixups.not_followed()
        self.libraries = libraries(self.image.data)
        self.fixed_places = None

    def items(self, amount):
        if self.trial is not None:  # §4: what a trial claims is no part of the document
            self.tried += amount
            if self.tried > M.ITEM_LIMIT:
                raise Refusal('documentLimit')
            return
        self.count += amount
        if self.count > M.ITEM_LIMIT:
            raise Refusal('documentLimit')

    def in_memory(self, address):
        return any(s.address <= address < s.address + s.size for s in self.image.segments)

    def section(self, address):
        for segment in self.image.segments:
            for name, start, length in segment.sections:
                if start <= address < start + length:
                    return '%s,%s' % (segment.name.decode('ascii', 'replace'), name.decode('ascii', 'replace'))
        return None

    # §3: fixup slots ---------------------------------------------------------

    def provider(self, ordinal, weak):
        """§3.1: who an import is taken from."""
        found = {'ordinal': ordinal, 'weak': weak}
        if ordinal is not None and ordinal > 0:
            if ordinal <= len(self.libraries):
                found['library'] = self.libraries[ordinal - 1]
            else:
                found['ordinalOutOfRange'] = True
        return compact(found)

    def slot(self, address):
        """What the fixup slot at `address` holds, tags and signature included, or None when it is none."""
        if address not in self.slots:
            try:
                self.slots[address] = self._slot(address)
            except Declined:
                self.slots[address] = None
        return self.slots[address]

    def _slot(self, address):
        image, fixups = self.image, self.fixups
        image.record(address, 8)
        word = int.from_bytes(image.read(address, 8), 'little')
        if isinstance(fixups, M.OpcodeFixups):
            if fixups.failure or address not in fixups.found or address in fixups.crowded:
                return None
            entry = fixups.found[address]
            if entry is None:
                return {'address': hexadecimal(word & (1 << 56) - 1), 'high8': word >> 56}
            name, addend = entry
            name = name.decode('utf-8', 'replace')
            return {'symbol': name[1:] if name.startswith('_') else name, 'addend': addend,
                    **self.provider(*fixups.sources.get(address, (None, False)))}
        position = bisect.bisect_left(self.fixed, address)
        if fixups.failure or position == len(self.fixed) or self.fixed[position] != address:
            return None
        segment = image.segment_of(address, 8)
        at = fixups.table[image.segments.index(segment)]
        form = struct.unpack_from('<H', fixups.blob, at + 6)[0]
        arm64e = form == 12
        signed = arm64e and word >> 63
        found = {}
        if signed:
            found['auth'] = compact({'key': KEYS[word >> 49 & 3], 'diversity': word >> 32 & 0xFFFF,
                                     'addressDiversity': bool(word >> 48 & 1)}, ('key', 'diversity', 'addressDiversity'))
        if word >> (62 if arm64e else 63) & 1:
            ordinal = word & 0xFFFFFF
            addend = 0 if signed else word >> 32 & 0x7FFFF if arm64e else word >> 24 & 0xFF
            if arm64e and addend & 0x40000:
                addend -= 0x80000
            # M's name of the import with no addend, and the addends of the slot and of the import table.
            width = fixups.header[2]
            entry = fixups.imports + ordinal * width
            if ordinal >= fixups.header[1]:
                return None
            if fixups.header[0] == 3:
                addend += struct.unpack_from('<Q', fixups.blob, entry + 8)[0]
            elif fixups.header[0] == 2:
                addend += struct.unpack_from('<i', fixups.blob, entry + 4)[0]
            offset = struct.unpack_from('<Q' if fixups.header[0] == 3 else '<I', fixups.blob, entry)[0]
            start = fixups.symbols + (offset >> (32 if fixups.header[0] == 3 else 9))
            end = fixups.blob.find(b'\0', start, start + M.C_STRING_LIMIT + 1)
            if end <= start:
                return None
            name = fixups.blob[start:end].decode('utf-8', 'replace')
            # The first word of the import holds the ordinal, 8 or 16 bits wide, and the weak flag.
            wide = fixups.header[0] == 3
            raw = struct.unpack_from('<Q' if wide else '<I', fixups.blob, entry)[0]
            bits = 16 if wide else 8
            library = raw & (1 << bits) - 1
            if library > (1 << bits) - 16:  # the special ordinals, as dyld reads them
                library -= 1 << bits
            found.update(symbol=name[1:] if name.startswith('_') else name, addend=addend,
                         **self.provider(library, bool(raw >> bits & 1)))
            return found
        if signed:
            found['address'] = hexadecimal(image.base + (word & 0xFFFFFFFF))
            return found
        bits = 43 if arm64e else 36
        target = word & (1 << bits) - 1
        found.update(address=hexadecimal(target if form == 2 else target + image.base), high8=word >> bits & 0xFF)
        return found

    # §2: records -------------------------------------------------------------

    def flags(self, r, offset):
        """The flags of the descriptor that the row at `offset` names, 0 when it is not in the image."""
        address = r.rows.get(offset, {}).get('address')
        if address is None:
            return 0
        try:
            return self.image.u32(int(address, 16))
        except Declined:
            return 0

    def reach_pointer(self, target, flags, layout):
        """§2.21: where the flags say so, the implementation is a function pointer and not code. One bit says it,
        and the kind of the method or requirement says which pointer."""
        bit, coroutines = layout
        if flags & bit and target is not None and self.in_memory(target):
            self.reach(target, 'coroFunctionPointer' if flags & 0xF in coroutines else 'asyncFunctionPointer')

    def associated(self, requirement):
        """Whether the protocol requirement at this address, given in hexadecimal, is an associated type or
        conformance, whose implementation is tagged by bit 0. None when it is not in the image."""
        if requirement is None:
            return None
        try:
            return self.image.u32(int(requirement, 16)) & 0xF in ASSOCIATED_KINDS
        except Declined:
            return None

    def reach(self, address, kind):
        if self.trial is not None:
            self.trial.append((address, kind))
            return None
        found = self.records.get(address)
        if found is None:
            self.items(1)
            kinds = self.clashes.get(address)  # §1: of two kinds the lower name stands, whatever comes first
            if kinds:
                kind = min(kinds)
            found = self.records[address] = Record(self, address, kind)
            if kinds:
                found.reasons.add('twoKinds:' + ','.join(sorted(kinds)))
            (self.last if kind == 'objcIvarOffset' else self.late if kind in LATE_KINDS else self.queue).append(found)
        elif found.kind != kind:
            if self.rooted:
                # A given root must not spoil what the image states: the record that asked takes the reason.
                (self.reading if address in self.stated else found).reasons.add('twoKinds')
            elif kind not in self.clashes.get(address, ()):
                self.clashes.setdefault(address, {found.kind}).add(kind)
                self.clashed = True
        return found

    def read(self, record):
        self.reading = record
        record.done = True
        try:
            getattr(self, 'read_' + record.kind)(record)
        except Declined:
            record.no_end('unmapped')
        if not any(reason.startswith('noEnd:') for reason in record.reasons):
            record.end = record.address + record.length

    def read_conformanceDescriptor(self, r):
        if r.address % 4:
            r.no_end('misaligned')
            return
        self.image.require(r.address, 16)
        flags = r.word(12)
        r.context(0)
        kind = flags >> 3 & 7
        if kind in (0, 1, 3):
            if kind == 3:
                r.relative(4, slot=True)
            else:
                r.context(4, mask=0, slot=kind == 1)
        elif kind == 2:
            target = r.relative(4)
            if target is not None:
                self.reach(target, 'cString')
        else:
            r.not_read(4, 4)
            r.no_end('typeReferenceKind')
        table = r.relative(8, nullable=True)
        if table is not None:
            self.reach(table, 'witnessTable').conformances.add(r.address)
        r.value(12)
        if flags & ~KNOWN_FLAGS & 0xFFFFFFFF:
            r.no_end('unrecognizedFlags')
            return
        at = 16
        if flags & 0x40:
            r.context(at)
            at += 4
        for _ in range(flags >> 8 & 0xFF):
            at = r.requirement(at)
        for _ in range(flags >> 24):
            r.word(at + 4)
            r.value(at, 8)
            at += 8
        if flags & 0x10000:
            count = r.word(at)
            r.value(at)
            at += 4
            self.image.require(r.address + at, 8 * count)
            for _ in range(count):
                r.relative(at, mask=1, slot=lambda word: word & 1)
                witness = self.image.i32(r.address + at + 4)
                tagged = self.associated(r.rows.get(at, {}).get('address'))
                if tagged is None:  # an imported requirement: the word itself has to say it
                    name = r.address + at + 4 + witness - 1
                    tagged = witness & 1 and self.section(name) == '__TEXT,__swift5_typeref'
                target = r.relative(at + 4, mask=1 if tagged else 0, nullable=True)
                if tagged and witness & 1 and target is not None and self.section(target) == '__TEXT,__swift5_typeref':
                    self.reach(target, 'mangledName')
                elif not tagged:
                    self.reach_pointer(target, self.flags(r, at), REQUIREMENT)
                at += 8
        if flags & 0x20000:
            r.word(at)
            r.value(at)
            r.relative(at + 4, nullable=True)
            r.relative(at + 8, nullable=True)
            at += 12
        if flags & 0x80000:
            r.name(at)
            r.relative(at + 4, mask=1, slot=lambda word: word & 1)

    def reach_context(self, address):
        """A context descriptor of a kind that is read is a record; another one is a target only."""
        try:
            kind = CONTEXT_KINDS.get(self.image.u32(address) & 0x1F)
        except Declined:
            return
        if kind and not address % 4:
            self.reach(address, kind)

    def read_classDescriptor(self, r):
        self.read_type(r)
        self.reach_initialization(r)

    def read_structDescriptor(self, r):
        self.read_type(r)
        self.reach_initialization(r)

    def read_enumDescriptor(self, r):
        self.read_type(r)
        self.reach_initialization(r)

    def read_type(self, r):
        """§2.2."""
        image = self.image
        is_class = r.kind == 'classDescriptor'
        size = 44 if is_class else 28
        image.require(r.address, size)
        flags = r.word(0)
        traits, generic, inverted = flags >> 16, flags & 0x80, flags & 0x20
        resilient = is_class and traits & 0x2000
        r.value(0)
        r.context(4)
        name = r.relative(8)
        if name is not None:
            self.reach(name, 'importedName' if traits & 4 else 'cString')
        r.relative(12, nullable=True)
        fields = r.relative(16, nullable=True)
        if fields is not None:
            self.reach(fields, 'fieldDescriptor')
        if is_class:
            r.name(20, nullable=True)
            if resilient:
                r.relative(24)
            else:
                r.value(24)
            for at in range(28, 44, 4):
                r.value(at)
        else:
            r.value(20)
            r.value(24)
        initialization = traits & 3
        if (traits & ~(CLASS_TYPE_FLAGS if is_class else VALUE_TYPE_FLAGS) or flags & 0xFF00
                or initialization == 3 or (inverted and is_class)):
            r.no_end('unrecognizedFlags')
            return
        at = size
        if generic:
            at = self.generic_context(r, at)
            if at is None:
                return
        if resilient:
            r.relative(at, nullable=True, slot=(traits >> 9 & 7) in (1, 3))
            at += 4
        if initialization == 2:
            r.relative(at, nullable=True)
            at += 4
        elif initialization == 1:
            r.relative(at)
            r.relative(at + 4)
            r.relative(at + 8, nullable=True)
            at += 12
        if is_class and traits & 0x8000:
            r.value(at)
            count = r.word(at + 4)
            r.value(at + 4)
            at += 8
            image.require(r.address + at, 8 * count)
            for _ in range(count):
                flags = r.word(at)
                r.value(at)
                self.reach_pointer(r.relative(at + 4, nullable=True), flags, METHOD)
                at += 8
        if is_class and traits & 0x4000:
            count = r.word(at)
            r.value(at)
            at += 4
            image.require(r.address + at, 12 * count)
            for _ in range(count):
                r.indirectable(at, nullable=True)
                r.indirectable(at + 4, nullable=True)
                implementation = r.relative(at + 8, nullable=True)
                self.reach_pointer(implementation, self.flags(r, at + 4), METHOD)
                at += 12
        if resilient and r.word(28) & 1:
            r.relative(at)
            at += 4
        if traits & 8 and generic:
            r.no_end('prespecialized')
            return
        if inverted:
            image.require(r.address + at, 2)
            r.value(at, 2)
            at += 2
        if traits & 8:
            at = r.pad(at)
            r.relative(at)
            at += 4
        if is_class and traits & 0x40:
            at = r.pad(at)
            count = r.word(at)
            r.value(at)
            at += 4
            image.require(r.address + at, 12 * count)
            for _ in range(count):
                r.indirectable(at, nullable=True)
                r.indirectable(at + 4, nullable=True)
                implementation = r.relative(at + 8, nullable=True)
                self.reach_pointer(implementation, self.flags(r, at), METHOD)
                at += 12

    def generic_context(self, r, at, of_type=True):
        """§2.3: a generic context from `at`. The offset behind it, or None."""
        image = self.image
        if of_type:
            r.relative(at)  # the instantiation cache
            r.relative(at + 4, nullable=True)  # the default instantiation pattern
            at += 8
        parameters, requirements, _, flags = struct.unpack('<4H', image.read(r.address + at, 8))
        r.value(at, 8)
        at += 8
        if flags & ~7:
            r.no_end('genericFlags')
            return None
        image.require(r.address + at, parameters + 12 * requirements)
        if parameters:
            r.value(at, parameters)
        at = r.pad(at + parameters)
        for _ in range(requirements):
            at = r.requirement(at)
        if flags & 1:
            packs = struct.unpack('<H', image.read(r.address + at, 2))[0]
            r.value(at, 4)
            at += 4
            if packs:
                image.require(r.address + at, 8 * packs)
                r.value(at, 8 * packs)
                at += 8 * packs
        if flags & 2:
            protocols = struct.unpack('<H', image.read(r.address + at, 2))[0]
            if not protocols or protocols & ~3:
                r.no_end('invertedProtocols')
                return None
            r.value(at, 2)
            at += 2
            last = 0
            for _ in range(bin(protocols).count('1')):
                last = struct.unpack('<H', image.read(r.address + at, 2))[0]
                r.value(at, 2)
                at += 2
            at = r.pad(at)
            image.require(r.address + at, 12 * last)
            for _ in range(last):
                at = r.requirement(at)
        if flags & 4:
            at = r.pad(at)
            count = r.word(at)
            image.require(r.address + at, 4 + 4 * count)
            r.value(at, 4 + 4 * count)
            at += 4 + 4 * count
        return at

    def read_protocolDescriptor(self, r):
        """§2.5."""
        image = self.image
        image.require(r.address, 24)
        flags = r.word(0)
        r.value(0)
        r.context(4)
        name = r.relative(8)
        if name is not None:
            self.reach(name, 'cString')
        signature, requirements = r.word(12), r.word(16)
        r.value(12, 8)
        associated = r.relative(20, nullable=True)
        if associated is not None:
            self.reach(associated, 'cString')
        if flags & 0xFF00FFA0 & 0xFFFFFFFF or flags >> 16 & 0xFF00:
            r.no_end('unrecognizedFlags')
            return
        at = 24
        image.require(r.address + at, 12 * signature + 8 * requirements)
        for _ in range(signature):
            at = r.requirement(at)
        for _ in range(requirements):
            tagged = r.word(at) & 0xF in ASSOCIATED_KINDS
            r.value(at)
            default = image.i32(r.address + at + 4)
            target = r.relative(at + 4, mask=1 if tagged else 0, nullable=True)
            if tagged and default & 1 and target is not None and self.section(target) == '__TEXT,__swift5_typeref':
                self.reach(target, 'mangledName')
            elif not tagged:
                self.reach_pointer(target, r.word(at), REQUIREMENT)
            at += 8

    def read_context(self, r, size, allowed):
        """§2.6: flags and parent, and what flags are read. The flags, or None."""
        self.image.require(r.address, size)
        flags = r.word(0)
        r.value(0)
        r.context(4, nullable=True)
        if flags & ~allowed & 0xFFFFFFFF:
            r.no_end('unrecognizedFlags')
            return None
        return flags

    def read_moduleDescriptor(self, r):
        flags = self.read_context(r, 12, 0x5F)
        name = r.relative(8)
        if name is not None:
            self.reach(name, 'cString')

    def read_extensionDescriptor(self, r):
        flags = self.read_context(r, 12, 0xDF)
        r.name(8)
        if flags is not None and flags & 0x80:
            self.generic_context(r, 12, of_type=False)

    def read_anonymousDescriptor(self, r):
        flags = self.read_context(r, 8, 0x100DF)
        if flags is None:
            return
        at = 8
        if flags & 0x80:
            at = self.generic_context(r, at, of_type=False)
        if at is not None and flags & 0x10000:
            r.name(at)

    def read_opaqueTypeDescriptor(self, r):
        flags = self.read_context(r, 8, 0xFFFF00FF)
        if flags is None:
            return
        at = 8
        if flags & 0x80:
            at = self.generic_context(r, at, of_type=False)
        if at is None:
            return
        self.image.require(r.address + at, 4 * (flags >> 16))
        for _ in range(flags >> 16):
            r.name(at)
            at += 4
        if flags & 0x20:
            self.image.require(r.address + at, 2)
            r.value(at, 2)

    def read_fieldDescriptor(self, r):
        """§2.7."""
        image = self.image
        image.require(r.address, 16)
        r.name(0, nullable=True)
        r.name(4, nullable=True)
        size = struct.unpack('<H', image.read(r.address + 10, 2))[0]
        count = r.word(12)
        r.value(8, 8)
        if size != 12:
            r.no_end('recordSize')
            return
        image.require(r.address + 16, 12 * count)
        for at in range(16, 16 + 12 * count, 12):
            r.value(at)
            r.name(at + 4, nullable=True)
            field = r.relative(at + 8, nullable=True)
            if field is not None:
                self.reach(field, 'cString')

    def read_associatedTypeDescriptor(self, r):
        """§2.7."""
        image = self.image
        image.require(r.address, 16)
        r.name(0)
        r.name(4)
        count, size = r.word(8), r.word(12)
        r.value(8, 8)
        if size != 8:
            r.no_end('recordSize')
            return
        image.require(r.address + 16, 8 * count)
        for at in range(16, 16 + 8 * count, 8):
            name = r.relative(at)
            if name is not None:
                self.reach(name, 'cString')
            r.name(at + 4)

    def list_entries(self, r):
        """§2.8: the offsets of the entries of a section list; bytes behind the last whole entry are not read."""
        for name, kind in LIST_SECTIONS:
            for start, end in self.text_sections(name):
                if start == r.address and kind == r.kind:
                    size = end - start
                    self.image.require(start, size)
                    if size % 4:
                        r.not_read(size - size % 4, size % 4)
                    return range(0, size - size % 4, 4)
        r.no_end('section')
        return range(0)

    def read_typeList(self, r):
        for at in self.list_entries(r):
            if r.word(at) & 2:
                r.not_read(at, 4)
            else:
                r.context(at)

    def read_protocolList(self, r):
        for at in self.list_entries(r):
            r.context(at)

    def read_conformanceList(self, r):
        for at in self.list_entries(r):
            target = r.relative(at)
            if target is not None:
                self.reach(target, 'conformanceDescriptor')

    def read_captureDescriptor(self, r):
        """§2.15."""
        image = self.image
        image.require(r.address, 12)
        captures, sources = r.word(0), r.word(4)
        for at in (0, 4, 8):
            r.value(at)
        image.require(r.address + 12, 4 * captures + 8 * sources)
        at = 12
        for _ in range(captures):
            r.name(at, nullable=True)
            at += 4
        for _ in range(sources):
            r.name(at, nullable=True)
            source = r.relative(at + 4, nullable=True)
            if source is not None:
                self.reach(source, 'cString')
            at += 8

    def read_builtinDescriptor(self, r):
        """§2.16."""
        self.image.require(r.address, 20)
        r.name(0, nullable=True)
        r.value(4)
        if r.word(8) & ~0x1FFFF:
            r.not_read(8, 4)
        else:
            r.value(8)
        r.value(12)
        r.value(16)

    def read_multiPayloadDescriptor(self, r):
        """§2.17."""
        self.image.require(r.address, 8)
        r.name(0, nullable=True)
        word = r.word(4)
        size, flags = word >> 16, word & 0xFFFF
        if not size:
            r.value(4)
            r.no_end('size')
            return
        self.image.require(r.address + 4, 4 * size)
        if flags & ~1:
            r.not_read(4, 4)
        else:
            r.value(4)
        for at in range(8, 4 + 4 * size, 4):
            r.value(at)

    def tagged_name(self, r, at):
        """A reference to a mangled name whose bit 0 is set."""
        if not self.image.i32(r.address + at) & 1:
            r.not_read(at, 4)
            return
        r.name(at, mask=1)

    def read_keyPathPattern(self, r):
        """§2.18."""
        image = self.image
        r.alignment = 8
        image.require(r.address, 24)
        header = r.word(20)
        size = header & 0xFFFFFF
        r.relative(0, nullable=True)
        environment = r.relative(4, nullable=True)
        if environment is not None:
            self.reach(environment, 'genericEnvironment')
        self.tagged_name(r, 8)
        self.tagged_name(r, 12)
        text = r.relative(16, nullable=True)
        if text is not None:
            self.reach(text, 'cString')
        r.value(20)
        if header & 0x7F000000 or size % 4:
            r.no_end('patternHeader')
            return
        image.require(r.address + 24, size)
        at, end = 24, 24 + size
        external = False
        while at < end:
            at = self.component(r, at, end, external)
            if at is None:
                return
            external = at < 0
            at = abs(at)
            if external or at >= end:
                continue
            self.tagged_name(r, at)
            at += 4
            if at >= end:  # a name with no component behind it
                r.reasons.add('patternComponents')

    def component(self, r, at, end, after_external):
        """One component from `at`: the offset behind it, negative behind an external one, or None when the
        rest of the pattern, whose end the header states, cannot be read."""
        image = self.image
        header = r.word(at)
        kind, payload, start = header >> 24, header & 0xFFFFFF, at

        def rest():
            r.not_read(start, end - start)

        if after_external and kind not in (1, 2, 3):
            return rest()
        if kind in (1, 3):  # a stored property of a struct or a class
            offset = payload & 0x7FFFFF
            length = 8 if offset >= 0x7FFFFD else 4
            if at + length > end:
                return rest()
            r.value(at)
            if offset == 0x7FFFFD:
                r.indirectable(at + 4)
            elif offset >= 0x7FFFFD:
                r.value(at + 4)
            return at + length
        if kind == 4:  # optional chaining, wrapping or forcing
            if payload > 2:
                return rest()
            r.value(at)
            return at + 4
        if kind == 2:  # computed
            how, numeric = payload & 15, payload & 0x300000
            setter, arguments = payload & 0x400000, payload & 0x80000
            if payload & 0x07FFF0 or how > 2 or numeric == 0x300000 or numeric and how:
                return rest()
            length = 4 * (3 + bool(setter) + 3 * bool(arguments))
            if at + length > end:
                return rest()
            r.value(at)
            if numeric:
                r.value(at + 4)
            else:
                r.relative(at + 4, slot=how == 2)
            r.relative(at + 8)
            at += 12
            if setter:
                r.relative(at)
                at += 4
            if arguments:
                r.relative(at)
                table = r.relative(at + 4, nullable=True)
                if table is not None:
                    self.reach(table, 'keyPathArgumentWitnesses')
                r.relative(at + 8)
                at += 12
            return at
        if kind == 0:  # an external property: its descriptor and arguments, then a component
            length = 8 + 4 * payload
            if at + length >= end:
                return rest()
            r.value(at)
            if image.u32(r.address + at + 4):
                r.indirectable(at + 4)
            else:
                r.value(at + 4)
            for i in range(payload):
                self.tagged_name(r, at + 8 + 4 * i)
            return -(at + length)
        return rest()

    def read_keyPathArgumentWitnesses(self, r):
        """§2.19."""
        r.alignment = 8
        self.image.require(r.address, 32)
        for at in range(0, 32, 8):
            if self.slot(r.address + at) is None and not any(self.image.read(r.address + at, 8)):
                r.value(at, 8)
            else:
                r.pointer(at)

    def read_genericEnvironment(self, r):
        """§2.20."""
        image = self.image
        image.require(r.address, 4)
        flags = r.word(0)
        levels, count = flags & 0xFFF, flags >> 12 & 0xFFFF
        r.value(0)
        if flags >> 28 or not levels:
            r.no_end('environmentFlags')
            return
        counts = struct.unpack('<%dH' % levels, image.read(r.address + 4, 2 * levels))
        for i in range(levels):
            r.value(4 + 2 * i, 2)
        if list(counts) != sorted(counts):
            r.no_end('environmentCounts')
            return
        parameters = counts[-1]
        at = 4 + 2 * levels
        image.require(r.address + at, parameters)
        if parameters:
            r.value(at, parameters)
        at = r.pad(at + parameters)
        image.require(r.address + at, 12 * count)
        last = -1  # the highest parameter of a requirement of kind 5

        def requirement(at):
            nonlocal last
            if r.word(at) & 31 == 5:
                index = image.u16(r.address + at + 8)
                if index != 0xFFFF:
                    last = max(last, index)
            return r.requirement(at)

        for _ in range(count):
            at = requirement(at)
        # Behind the counted requirements the compiler writes one for each parameter that suppresses.
        while image.mapped(r.address + at, 12):
            flags, subject, index, suppressed = struct.unpack('<IiHH', image.read(r.address + at, 12))
            name = r.address + at + 4 + subject
            if (flags not in (5, 0x25) or not last < index < parameters or not 1 <= suppressed <= 3
                    or self.section(name) != '__TEXT,__swift5_typeref'):
                break
            at = requirement(at)
            r.reasons.add('observedLayout')  # nothing states how many of these there are

    def read_asyncFunctionPointer(self, r):
        """§2.21."""
        r.alignment = 8
        self.image.require(r.address, 8)
        r.relative(0)
        r.value(4)

    def read_coroFunctionPointer(self, r):
        """§2.21."""
        r.alignment = 8
        self.image.require(r.address, 16)
        r.relative(0)
        r.value(4)
        r.value(8, 8)

    def read_importedName(self, r):
        """§2.4: strings up to an empty one."""
        r.alignment = 1
        start = 0
        for at in range(M.C_STRING_LIMIT + 1):
            byte = self.image.read(r.address + at, 1)[0]
            r.value(at, 1)
            if byte == 0:
                if at == start:
                    return
                start = at + 1
        r.no_end('stringLimit')

    def read_mangledName(self, r):
        r.alignment = 2  # §2: a pointer to a name says by bit 0 what it leads to
        at = 0
        while True:
            byte = self.image.read(r.address + at, 1)[0]
            if byte == 0:
                r.value(at, 1)
                return
            if 0x01 <= byte <= 0x17:
                r.value(at, 1)
                if byte in (1, 2):
                    r.context(at + 1, mask=0, slot=byte == 2)
                elif byte in DIRECT_CONTROLS:
                    r.relative(at + 1)
                else:
                    self.image.require(r.address + at + 1, 4)
                    r.not_read(at + 1, 4)
                at += 5
            elif 0x18 <= byte <= 0x1F:
                self.image.require(r.address + at + 1, 8)
                r.value(at, 1)
                r.not_read(at + 1, 8)
                at += 9
            else:
                r.value(at, 1)
                at += 1
            if at > M.MANGLED_LIMIT:
                r.no_end('mangledNameLimit')
                return

    def read_cString(self, r):
        r.alignment = 1
        for at in range(M.C_STRING_LIMIT + 1):
            byte = self.image.read(r.address + at, 1)[0]
            r.value(at, 1)
            if byte == 0:
                return
        r.no_end('stringLimit')

    # Tables in writable data -------------------------------------------------

    def table_roots(self):
        """Records that no reference of another record reaches."""

    def table_users(self, table):
        """The descriptors of __swift5_proto that name `table`. Read from the section, so that the shape of a
        table does not depend on the order in which records are read."""
        if self.users is None:
            self.users = {}
            found = self.image.record_sections.get('__swift5_proto')
            if found:
                address, size = found
                for at in range(address, address + size - size % 4, 4):
                    try:
                        conformance = self.image.direct(at)
                        if conformance is None:
                            continue
                        value = self.image.i32(conformance + 8)
                    except Declined:
                        continue
                    if value:
                        self.users.setdefault(conformance + 8 + value, set()).add(conformance)
        return self.users.get(table, set())

    def protocol_of(self, conformance):
        """The protocol descriptor of a conformance when it stands in this image, else the reason."""
        value = self.image.i32(conformance)
        if not value & 1:
            target = conformance + value
        else:
            found = self.slot(conformance + (value & ~1))
            if found is None:
                return None, 'protocolUnresolved'
            if 'address' not in found:
                return None, 'importedProtocol'
            target = int(found['address'], 16)
        if not self.image.mapped(target, 24) or self.image.u32(target) & 0x1F != 3:
            return None, 'protocolUnresolved'
        return target, None

    def table_shape(self, conformance):
        """(words, protocol or None) of the table that a conformance names, or the reason it has no length."""
        flags = self.image.u32(conformance + 12)
        protocol, why = self.protocol_of(conformance)
        if not flags & 0x20000:
            if protocol is None:
                return why
            return 1 + self.image.u32(protocol + 16), protocol
        if flags & ~KNOWN_FLAGS & 0xFFFFFFFF:
            return 'unrecognizedFlags'
        at = conformance + 16 + (4 if flags & 0x40 else 0) + 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24)
        if flags & 0x10000:
            at += 4 + 8 * self.image.u32(at)
        words = self.image.u16(at)
        return (words, protocol) if words else 'noWordCount'

    def table_word(self, r, offset, kind):
        """One word of a witness table. `kind` is the requirement's, None when the protocol is elsewhere."""
        found = self.slot(r.address + offset)
        if found is None:
            if any(self.image.read(r.address + offset, 8)):
                r.not_read(offset, 8)
            else:
                r.value(offset, 8)
            return
        target = int(found['address'], 16) if 'address' in found else None
        # Of an associated type or conformance, bit 0 marks a mangled name. Without the protocol the
        # place of the names tells: nothing else that a witness word leads to is odd.
        tagged = target is not None and target & 1 and (
            kind in (7, 8) or kind is None and self.section(target) == '__TEXT,__swift5_typeref')
        target = r.pointer(offset, mask=1 if tagged else 0)
        if tagged and target is not None:
            self.reach(target, 'mangledName')

    def read_witnessTable(self, r):
        r.alignment = 8
        if r.address % 8:
            r.no_end('misaligned')
            return
        shapes = {self.table_shape(conformance) for conformance in r.conformances | self.table_users(r.address)}
        shape = shapes.pop() if len(shapes) == 1 else 'twoShapes' if shapes else 'noConformance'
        if isinstance(shape, str):
            r.no_end(shape)
            self.table_word(r, 0, None)  # the conformance descriptor
            return
        words, protocol = shape
        self.image.require(r.address, 8 * words)
        kinds = []
        if protocol is not None:
            signature, count = self.image.u32(protocol + 12), self.image.u32(protocol + 16)
            first = protocol + 24 + 12 * signature
            self.image.require(first, 8 * count)
            kinds = [self.image.u32(first + 8 * i) & 0xF for i in range(min(count, words - 1))]
            if words > 1 + count:
                r.no_end('wordsBeyondRequirements')
        for index in range(words):
            self.table_word(r, 8 * index, kinds[index - 1] if 0 < index <= len(kinds) else None)

    # §2.10 to §2.12: metadata, its initialization, value witness tables --------

    def reach_initialization(self, r):
        """What the type descriptor `r`, read before, leads to at run time."""
        def target(at):
            found = r.rows.get(at, {}).get('address')
            return None if found is None else int(found, 16)

        flags = r.word(0)
        traits, kind = flags >> 16, flags & 0x1F
        size = 44 if kind == 16 else 28
        if flags & 0x80:  # §2.3: the cache, then the default pattern
            pattern = target(size + 4)
            if pattern is not None:
                self.reach(pattern, 'genericClassPattern' if kind == 16 else 'genericValuePattern')
            return
        if kind in VALUE_METADATA:
            for point in self.metadata_of(r.address):
                if point >= 16:
                    self.reach(point - 16, VALUE_METADATA[kind][1])
        if traits & 3 != 1:
            return
        resilient = kind == 16 and traits & 0x2000
        at = size + (4 if resilient else 0)
        cache, second = target(at), target(at + 4)
        if cache is not None:
            self.reach(cache, 'metadataCache')
        if second is not None:
            if resilient:
                self.reach(second, 'resilientClassPattern')
            elif kind in VALUE_METADATA and second >= 16:  # no record starts below 0
                self.reach(second - 16, VALUE_METADATA[kind][1])

    def metadata_of(self, descriptor):
        """The address points of the struct and enum metadata that refer to `descriptor`: a word with the
        metadata kind and behind it a slot with the descriptor."""
        if not hasattr(self, 'described'):
            self.described: dict = {}
            kinds = {kind.to_bytes(8, 'little') for kind, _ in VALUE_METADATA.values()}
            for address in self.fixed:
                try:
                    if self.image.read(address - 8, 8) not in kinds:
                        continue
                except Declined:
                    continue
                found = self.slot(address)
                if found is not None and 'address' in found:
                    self.described.setdefault(int(found['address'], 16), []).append(address - 8)
        return self.described.get(descriptor, ())

    def word_or_slot(self, r, at, runtime=False):
        """An 8-byte place that holds a pointer or nothing. With `runtime` the runtime writes there when
        the file holds zero. The target's address when it is local."""
        if self.slot(r.address + at) is not None:
            return r.pointer(at)
        if any(self.image.read(r.address + at, 8)):
            r.not_read(at, 8)
        elif runtime:
            r.zero(at, 8)
        else:
            r.value(at, 8)
        return None

    def witnesses(self, address, of_enum, runtime):
        """A value witness table of this image, with what leads to it."""
        found = self.reach(address, 'valueWitnessTable')
        if found.done and found.end is not None and of_enum not in getattr(found, 'enums', ()) \
                and not self.image.u32(address + 80):
            # Read already, so its length stays. A record that the image states is not spoiled by a root.
            (self.reading if address in self.stated else found).reasons.add('enumWitnesses')
        found.enums = getattr(found, 'enums', set()) | {of_enum}
        found.runtime = runtime or getattr(found, 'runtime', False)

    def read_metadataCache(self, r):
        r.alignment = 8
        for at in (0, 8):
            if any(self.image.read(r.address + at, 8)):
                r.value(at, 8)
            else:
                r.zero(at, 8)

    def read_structMetadata(self, r):
        self.read_value_metadata(r)

    def read_enumMetadata(self, r):
        self.read_value_metadata(r)

    def read_value_metadata(self, r):
        """§2.10. The record starts at the layout string word, 16 bytes in front of the address point."""
        r.alignment = 8
        image = self.image
        image.require(r.address, 32)
        found = self.slot(r.address + 24)
        descriptor = int(found['address'], 16) if found and 'address' in found else None
        flags = None if descriptor is None else image.u32(descriptor)
        expected = None if flags is None else VALUE_METADATA.get(flags & 0x1F)
        word = int.from_bytes(image.read(r.address + 16, 8), 'little')
        if expected is None or expected != (word, r.kind) or flags & 0x80:
            r.no_end('metadataKind')
            return
        runtime = flags >> 16 & 3 == 1
        self.word_or_slot(r, 0, runtime)  # the layout string
        table = self.word_or_slot(r, 8, runtime)
        if table is not None:
            self.witnesses(table, r.kind == 'enumMetadata', runtime)
        r.value(16, 8)
        r.pointer(24)
        self.reach_context(descriptor)

        def filled(at, width):
            if runtime and not any(image.read(r.address + at, width)):
                r.zero(at, width)
            else:
                r.value(at, width)

        if r.kind == 'enumMetadata':
            size = image.u32(descriptor + 20) >> 24  # the payload size word, in words from the address point
            if size:
                if size < 2:
                    r.no_end('payloadSizeOffset')
                    return
                filled(16 + 8 * size, 8)
            return
        fields, vector = image.u32(descriptor + 20), image.u32(descriptor + 24)
        if not vector:
            return
        if vector < 2:
            r.no_end('fieldOffsetVector')
            return
        at = 16 + 8 * vector
        image.require(r.address + at, 4 * fields)
        for _ in range(fields):
            filled(at, 4)
            at += 4
        r.pad(at, 8)

    def read_valueWitnessTable(self, r):
        """§2.11."""
        r.alignment = 8
        image = self.image
        image.require(r.address, 88)
        runtime = getattr(r, 'runtime', False)
        for at in range(0, 64, 8):
            self.word_or_slot(r, at)
        for at, width in ((64, 8), (72, 8), (80, 4), (84, 4)):
            if runtime and not any(image.read(r.address + at, width)):
                r.zero(at, width)
            else:
                r.value(at, width)
        flags = r.word(80)
        enums = getattr(r, 'enums', set())
        if not flags and len(enums) != 1:
            r.reasons.add('enumWitnesses')  # what leads to it does not settle its length
        if flags & 0x200000 if flags else True in enums:
            for at in (88, 96, 104):
                self.word_or_slot(r, at)

    def read_resilientClassPattern(self, r):
        """§2.12."""
        self.image.require(r.address, 24)
        r.relative(0, nullable=True)
        r.relative(4)
        r.relative(8, nullable=True)
        r.value(12)
        data = r.relative(16, nullable=True)
        metaclass = r.relative(20, nullable=True)
        # swift_relocateClassMetadata uses both where they stand: the data word of the metadata it makes leads to
        # this class_ro_t with the Swift bit, the isa to this object.
        if data is not None and not data % 8:
            self.class_data(data, False, True, True)
        if metaclass is not None and not metaclass % 8 and self.image.mapped(metaclass, 40) \
                and not (self.section(metaclass) or '__TEXT,').startswith('__TEXT,'):
            self.reach(metaclass, 'metaclass').filled = True

    def partial_pattern(self, r, at):
        """§2.12: a reference to words that are copied into the metadata, their place and their number."""
        words = self.image.u16(r.address + at + 6)
        target = r.relative(at, nullable=not words)
        r.value(at + 4, 2)
        r.value(at + 6, 2)
        if target is not None and words:
            found = self.reach(target, 'metadataExtraData')
            if found.done and words not in getattr(found, 'words', ()):
                (self.reading if target in self.stated else found).reasons.add('twoLengths')
            found.words = getattr(found, 'words', set()) | {words}
        return at + 8

    def read_genericValuePattern(self, r):
        """§2.12."""
        self.image.require(r.address, 16)
        r.relative(0)
        r.relative(4, nullable=True)
        flags = r.word(8)
        r.value(8)
        table = r.indirectable(12)
        if table is not None:
            self.witnesses(table, flags >> 21 in (0x201, 0x202), False)  # the pattern's metadata kind
        if flags & ~0xFFE00003 & 0xFFFFFFFF:
            r.no_end('unrecognizedFlags')
        elif flags & 1:
            self.partial_pattern(r, 16)

    def read_genericClassPattern(self, r):
        """§2.12."""
        self.image.require(r.address, 32)
        r.relative(0)
        r.relative(4, nullable=True)
        flags = r.word(8)
        r.value(8)
        r.relative(12)
        r.relative(16, nullable=True)
        r.value(20)
        for at in (24, 26, 28, 30):
            r.value(at, 2)
        if flags & ~0x80000003 & 0xFFFFFFFF:
            r.no_end('unrecognizedFlags')
            return
        at = 32
        for bit in (1, 0x80000000):
            if flags & bit:
                at = self.partial_pattern(r, at)
        if flags & 1:
            self.pattern_class_data(r)

    def read_metadataExtraData(self, r):
        """§2.12. The runtime copies these words, so a reference among them is a pointer."""
        r.alignment = 8
        found = getattr(r, 'words', {0})
        if len(found) > 1:
            r.reasons.add('twoLengths')
        words = max(found)
        self.image.require(r.address, 8 * words)
        for at in range(0, 8 * words, 8):
            if self.slot(r.address + at) is not None:
                r.pointer(at)
            else:
                r.value(at, 8)
        for data in sorted(getattr(r, 'class_data', ())):
            if data + 9 <= words:
                self.class_data_lists(r, 8 * data)

    # §2.13 Class metadata ------------------------------------------------------

    def class_roots(self):
        """§2.13: static metadata of the non-generic classes whose descriptors were read. A pointer slot that
        leads to such a descriptor from 64 bytes behind an address point gives a candidate."""
        self.drain()
        descriptors = set()
        for address, record in self.records.items():
            if record.kind == 'classDescriptor' and record.end is not None:
                flags = self.image.u32(address)
                if not flags & 0x80 and not flags >> 16 & 0x2000:  # generic, resilientSuperclass
                    descriptors.add(address)
        candidates: dict = {}
        for place in self.fixed:
            found = self.slot(place)
            if found is None or 'address' not in found:
                continue
            descriptor = int(found['address'], 16)
            if descriptor in descriptors and self.class_point(place - 64):
                candidates.setdefault(descriptor, []).append(place - 64)
        for descriptor, points in candidates.items():
            if len(points) != 1:  # severalMetadata: none is taken
                continue
            point = points[0]
            before, after = self.image.u32(descriptor + 24), self.image.u32(descriptor + 28)
            if before < 2 or after < 10 or not self.image.mapped(point - 8 * before, 8 * (before + after)):
                continue
            record = self.reach(point - 8 * before, 'classMetadata')
            record.point, record.before, record.size = point, 8 * before, 8 * (before + after)

    def class_point(self, point):
        """Whether the bytes at `point` have the shape of a Swift class's address point."""
        if point % 8 or not self.image.mapped(point, 80) or (self.section(point) or '__TEXT,').startswith('__TEXT,'):
            return False
        data = self.slot(point + 32)
        # Bit 1 marks a Swift class; before iOS 12.2, whose pointers are opcodes, bit 0.
        marks = (1, 2) if isinstance(self.fixups, M.OpcodeFixups) else (2,)
        return self.slot(point) is not None and data is not None and 'address' in data \
            and int(data['address'], 16) & 3 in marks

    def other_image_superclass(self, point):
        """Whether a superclass of the class at `point` stands in another image. SwiftObject does not count:
        the header that it adds to an object is part of the ABI. Each point is walked once."""
        passed: set = set()
        answer = False  # a chain that ends or loops
        while point not in passed:
            if point in self.foreign:
                answer = self.foreign[point]
                break
            self.metadata.work(1)
            passed.add(point)
            found = self.slot(point + 8)
            if found is None:
                break
            if 'symbol' in found:
                answer = found['symbol'] != 'OBJC_CLASS_$__TtCs12_SwiftObject'
                break
            point = int(found['address'], 16)
            if not self.image.mapped(point, 16):
                answer = True
                break
        self.foreign.update(dict.fromkeys(passed, answer))
        return answer

    def held(self, r, offset, width, filled):
        """A value. With `filled` the runtime writes there when the file holds zero."""
        if filled and not any(self.image.read(r.address + offset, width)):
            r.zero(offset, width)
        else:
            r.value(offset, width)

    def word_slot(self, r, offset, mask=0, filled=False):
        """A word of 8 bytes that is a reference when the linker states a fixup, else a value. The target."""
        if self.slot(r.address + offset) is not None:
            return r.pointer(offset, mask=mask)
        if r.address + offset in self.fixups_set():
            r.not_read(offset, 8)
        else:
            self.held(r, offset, 8, filled)
        return None

    def fixups_set(self):
        if self.fixed_places is None:
            self.fixed_places = set(self.fixed)
        return self.fixed_places

    def read_classMetadata(self, r):
        """§2.13."""
        r.alignment = 8
        if not hasattr(r, 'point'):
            r.no_end('noAddressPoint')  # a given root: only a descriptor slot says where the address point is
            return
        image, point = self.image, r.point
        # Singleton initialization: swift_initClassMetadata2 and swift_updateClassMetadata2 fill words.
        found = self.slot(point + 64)
        descriptor = int(found['address'], 16) if found and 'address' in found else None
        filled = descriptor is not None and image.u32(descriptor) >> 16 & 3 == 1
        start = point - r.address
        image.require(r.address, r.size)
        if image.u32(point + 60) != r.before or image.u32(point + 56) != r.size:
            r.no_end('sizesDisagree')
        for offset in range(0, start, 8):  # layout string, destroyer and value witness table
            self.word_slot(r, offset)
        isa = self.word_slot(r, start)
        if isa is not None and image.mapped(isa, 40):
            self.reach(isa, 'metaclass')
        self.word_slot(r, start + 8, filled=filled)  # superclass
        for offset in (16, 24):  # cache
            self.word_slot(r, start + offset)
        data = self.word_slot(r, start + 32, mask=3)
        foreign = self.other_image_superclass(point)
        if foreign:
            r.relies.add('superclassOfOtherImage')
        if data is not None:
            self.class_data(data, foreign, bool(r.rows[start + 32].get('tag', 0) & 3), filled)
        for offset in (40, 44):  # flags and instance address point
            r.value(start + offset)
        self.held(r, start + 48, 4, filled)  # instance size
        self.held(r, start + 52, 2, filled)  # instance alignment mask
        r.value(start + 54, 2)
        r.value(start + 56)
        r.value(start + 60)
        for offset in range(start + 64, r.size, 8):  # descriptor, ivar destroyer, members
            self.word_slot(r, offset, filled=filled and offset >= start + 80)

    def read_metaclass(self, r):
        """§2.13: an Objective-C class object of five words."""
        r.alignment = 8
        self.image.require(r.address, 40)
        for offset in (0, 8, 16, 24):  # the runtime can set the superclass of a metaclass it relocates
            self.word_slot(r, offset, filled=offset == 8 and getattr(r, 'filled', False))
        data = self.word_slot(r, 32, mask=3)
        if data is not None:
            self.class_data(data, False, bool(r.rows[32].get('tag', 0) & 3))

    # §2.14 Objective-C class data ------------------------------------------------

    def pattern_class_data(self, r):
        """§2.14: a generic class pattern states where in its extra data pattern the class_ro_t of the class
        and of the metaclass stand, in words of the extra data."""
        target = r.rows.get(32, {}).get('address')
        found = None if target is None else self.records.get(int(target, 16))
        if found is None or found.kind != 'metadataExtraData':
            return
        first = self.image.u16(r.address + 36)
        places = {self.image.u16(r.address + at) - first for at in (24, 28)}
        found.class_data = getattr(found, 'class_data', set()) | {at for at in places if at >= 0}

    def class_data_lists(self, r, at):
        """What the class_ro_t at `at` of the extra data `r` leads to. Its bytes are claimed by `r`."""
        def target(offset):
            found = r.rows.get(at + offset, {}).get('address')
            return None if found is None else int(found, 16)

        for offset in (16, 24, 56):
            if target(offset) is not None:
                self.text(target(offset))
        for offset, kind in ((32, 'objcMethodList'), (40, 'objcProtocolList'), (48, 'objcIvarList'),
                             (64, 'objcPropertyList')):
            if target(offset) is not None:
                found = self.data_record(target(offset), kind)
                if found is not None:
                    found.swift = True

    def data_record(self, address, kind):
        """A record of the Objective-C data of a class, where 8 bytes are mapped and aligned."""
        if address % (4 if kind == 'objcMethodList' else 8) or not self.image.mapped(address, 8):
            return None
        # A list that holds pointers needs fixups, so it is not in __TEXT; a list of relative methods can be.
        if kind != 'objcMethodList' and (self.section(address) or '__TEXT,').startswith('__TEXT,'):
            return None
        return self.reach(address, kind)

    def class_data(self, address, foreign, swift, filled=False):
        """class_ro_t of a class or a metaclass. What it relies on is set where it is reached, so that it does
        not depend on which record is read first."""
        record = self.data_record(address, 'classData')
        if record is None:
            return
        record.swift = swift or getattr(record, 'swift', False)
        record.filled = filled or getattr(record, 'filled', False)
        if foreign:
            record.relies.add('superclassOfOtherImage')

    def text_pointer(self, r, offset):
        """A pointer to a C string, or null."""
        target = self.word_slot(r, offset)
        if target is not None:
            self.text(target)

    def text(self, address):
        """A C string that the Objective-C data leads to. An empty one outside the sections of strings is a zero
        byte that the linker found elsewhere, as at the start of a module descriptor: a target, no record."""
        if not self.image.mapped(address, 1):
            return
        section = (self.section(address) or ',').split(',')[1]
        if self.image.read(address, 1)[0] or section in STRING_SECTIONS:
            self.reach(address, 'cString')

    def list_pointer(self, r, offset, kind):
        """A pointer to a list, or null. The low bit marks a list of lists, which is not read."""
        target = self.word_slot(r, offset)
        return None if target is None else self.data_record(target, kind)

    def read_classData(self, r):
        r.alignment = 8
        self.image.require(r.address, 72)
        flags = r.word(0)
        for offset in (0, 4, 8, 12):  # flags, instance start and size, reserved
            self.held(r, offset, 4, offset in (4, 8) and getattr(r, 'filled', False))
        self.text_pointer(r, 16)  # ivar layout: bytes up to a zero byte
        self.text_pointer(r, 24)  # name
        self.list_pointer(r, 32, 'objcMethodList')
        self.list_pointer(r, 40, 'objcProtocolList')
        ivars = self.list_pointer(r, 48, 'objcIvarList')
        if ivars is not None:
            ivars.swift, ivars.filled = getattr(r, 'swift', False), getattr(r, 'filled', False)
        self.text_pointer(r, 56)  # weak ivar layout
        self.list_pointer(r, 64, 'objcPropertyList')
        if flags & ~0x7FF:
            r.no_end('unrecognizedFlags')
        elif flags & 0x40:  # a Swift metadata initializer behind the properties
            self.word_slot(r, 72)

    def entries(self, r, mask, sizes):
        """The header of a list with an entry size and a count: (flags, entry size, offsets) or None."""
        word, count = r.word(0), r.word(4)
        r.alignment = 4 if word & mask & 0x80000000 else 8
        if r.address % r.alignment:
            r.no_end('misaligned')
            return None
        r.value(0)
        r.value(4)
        flags, size = word & mask, word & ~mask & 0xFFFFFFFF
        if size != sizes(flags):
            r.no_end('entrySize')
            return None
        self.image.require(r.address + 8, size * count)
        return flags, range(8, 8 + size * count, size)

    def read_objcMethodList(self, r):
        """Of the flags, bit 31 says that the entries are three relative references. The others (selectors
        given directly, and the runtime's two marks) are not written by a linker and are not read."""
        found = self.entries(r, 0xFFFF0003, lambda flags: 12 if flags == 0x80000000 else 24 if not flags else None)
        if found is None:
            return
        flags, offsets = found
        for at in offsets:
            if not flags:
                self.text_pointer(r, at)
                self.text_pointer(r, at + 8)
                self.word_slot(r, at + 16)
                continue
            r.relative(at, slot=True)  # the selector reference
            selector = r.rows.get(at, {}).get('address')
            if selector is not None:
                self.text(int(selector, 16))
            types = r.relative(at + 4, nullable=True)
            if types is not None:
                self.text(types)
            r.relative(at + 8, nullable=True)

    def read_objcIvarList(self, r):
        found = self.entries(r, 0, lambda flags: 32)
        for at in found[1] if found else ():
            variable = self.word_slot(r, at)  # the ivar offset variable, or null
            if variable is not None and not variable % 4 and self.image.mapped(variable, 4):
                found = self.reach(variable, 'objcIvarOffset')
                found.widths = getattr(found, 'widths', set()) | {8 if getattr(r, 'swift', False) else 4}
                found.filled = getattr(r, 'filled', False) or getattr(found, 'filled', False)
            self.text_pointer(r, at + 8)
            self.text_pointer(r, at + 16)
            r.value(at + 24)
            r.value(at + 28)

    def read_objcIvarOffset(self, r):
        """The variable that ivar_t points to. The Objective-C runtime slides its low 32 bits; of a class with
        the Swift bit it is 8 bytes, which Swift code loads whole."""
        widths = getattr(r, 'widths', set())
        if len(widths) > 1:
            r.reasons.add('twoLengths')
        elif not widths:
            r.no_end('ivarOffsetWidth')  # no ivar list says whose it is
        width = max(widths, default=4)
        r.alignment = 8 if width == 8 and not r.address % 8 else 4
        self.image.require(r.address, width)
        self.held(r, 0, 4, getattr(r, 'filled', False))
        if width == 8:
            r.value(4)
            if r.address % 8:
                r.reasons.add('misaligned')
            if self.image.u32(r.address + 4):
                r.reasons.add('upperHalfNotZero')

    def read_objcPropertyList(self, r):
        found = self.entries(r, 0, lambda flags: 16)
        for at in found[1] if found else ():
            self.text_pointer(r, at)
            self.text_pointer(r, at + 8)

    def read_objcProtocolList(self, r):
        r.alignment = 8
        count = int.from_bytes(self.image.read(r.address, 8), 'little')
        r.value(0, 8)
        self.image.require(r.address + 8, 8 * count)
        for at in range(8, 8 + 8 * count, 8):
            target = self.word_slot(r, at)
            if target is not None:
                self.data_record(target, 'objcProtocol')

    def read_objcProtocol(self, r):
        """protocol_t: the fields behind the flags are there as far as its size says."""
        r.alignment = 8
        self.image.require(r.address, 72)
        size = r.word(64)
        self.word_slot(r, 0)  # isa
        self.text_pointer(r, 8)
        self.list_pointer(r, 16, 'objcProtocolList')
        for offset in (24, 32, 40, 48):
            self.list_pointer(r, offset, 'objcMethodList')
        self.list_pointer(r, 56, 'objcPropertyList')
        r.value(64)
        r.value(68)
        if size not in (72, 80, 88, 96):
            r.no_end('protocolSize')
            return
        self.image.require(r.address, size)
        if size >= 80:
            self.word_slot(r, 72)  # the extended method types
        if size >= 88:
            self.text_pointer(r, 80)  # the demangled name
        if size >= 96:
            self.list_pointer(r, 88, 'objcPropertyList')  # class properties

    # §1, §4 ------------------------------------------------------------------

    def drain(self):
        while self.queue:
            self.read(self.queue.pop())

    def settle(self):
        """Reads what is queued, then the records whose reading depends on all that leads to them."""
        while True:
            self.drain()
            if self.late:
                self.read(self.late.pop())
            elif self.last:
                self.read(self.last.pop())
            else:
                return

    def text_sections(self, name):
        return [(start, start + length) for segment in self.image.segments if segment.name == b'__TEXT'
                for found, start, length in segment.sections if found == name]

    def walk(self, section, kind, padded=False):
        """The records of one kind that stand one behind another in a section. With `padded`, zero bytes lie
        between them and belong to none."""
        for at, end in self.text_sections(section):
            while at < end:
                try:
                    if padded and not self.image.read(at, 1)[0]:
                        at += 1
                        continue
                except Declined:
                    break
                found = self.reach(at, kind)
                self.drain()
                if found.end is None or found.end <= at:
                    break
                at = found.end

    def roots(self):
        """The section lists and what they lead to, and the sections that are read through."""
        for name, kind in LIST_SECTIONS:
            for start, end in self.text_sections(name):
                if start < end:
                    self.reach(start, kind)
        self.walk(b'__swift5_fieldmd', 'fieldDescriptor')
        self.walk(b'__swift5_assocty', 'associatedTypeDescriptor')
        self.walk(b'__swift5_capture', 'captureDescriptor')
        self.walk(b'__swift5_builtin', 'builtinDescriptor')
        self.walk(b'__swift5_mpenum', 'multiPayloadDescriptor')
        self.walk(b'__swift5_reflstr', 'cString', padded=True)
        self.class_roots()
        self.table_roots()

    def add_given(self):
        """§1.1: the consumer's roots, read after everything the image leads to. A root that cannot be a record
        is listed in `declined`."""
        self.stated, self.rooted = set(self.records), True
        for address, kind in self.given:
            if kind not in STATED:
                why = 'unknownKind'
            elif not self.image.mapped(address, 1):
                why = 'unmapped'
            elif self.section(address) is None:
                why = 'outsideSections'
            elif address in self.records and self.records[address].kind != kind:
                why = 'duplicateKind'
            elif kind == 'metadataExtraData' and address not in self.records:
                why = 'noLength'  # only a pattern states how long it is
            else:
                known, count = len(self.records), self.count
                try:
                    self.reach(address, kind)
                    self.settle()
                    continue
                except Refusal:  # what this root leads to is larger than a document may be
                    while len(self.records) > known:  # a dictionary gives back its last additions first
                        self.records.popitem()
                    self.queue.clear()
                    self.late.clear()
                    self.last.clear()
                    self.count, why = count, 'limit'
            self.items(1)
            self.declined.append({'address': hexadecimal(address), 'kind': kind, 'reason': why})
        self.level.update(dict.fromkeys(set(self.records) - self.stated, 1))

    # §2.23: the gaps between context descriptors -----------------------------

    def gap_sections(self):
        """The ranges of the section of the context descriptors, those that share bytes joined."""
        found = []
        for start, end in sorted(self.text_sections(GAP_SECTION)):
            if found and start < found[-1][1]:
                found[-1] = (found[-1][0], max(found[-1][1], end))
            elif start < end:
                found.append((start, end))
        return found

    def add_gaps(self):
        """Reads the gaps of the section of the context descriptors as descriptors, after all other records. A gap
        counts as a whole: it is accepted, or declined with one reason."""
        runs, reasons = [], {}
        known = sorted(self.records)
        for start, end in self.gap_sections():
            inside = known[bisect.bisect_left(known, start):bisect.bisect_left(known, end)]
            for low, top, why in self.gaps(start, end, inside):
                self.found_gaps = True
                found, why = ([], why) if why else self.run(low, top)
                runs.append((low, top, found))
                if why:
                    reasons[low] = why
        self.ground(runs, reasons)
        self.stated = set(self.records)
        for low, _, found in runs:
            if low not in reasons:
                for address, kind, *_ in found:
                    self.reach(address, kind)
        self.settle()
        self.level.update(dict.fromkeys(set(self.records) - self.stated, 2))
        self.items(len(reasons))
        self.gaps_declined = [{'address': hexadecimal(low), 'size': top - low, 'reason': reasons[low]}
                              for low, top, _ in runs if low in reasons]

    def gaps(self, start, end, inside):
        """(start, end, reason or None) of each gap of a section: what stands between two context descriptors, or
        between one and an edge of the section. Zero bytes up to a multiple of 4 are padding and no gap."""
        other = any(self.records[address].kind not in CONTEXT_KINDS.values() for address in inside)
        at, why, found = start, None, []
        for address in inside + [end]:
            if address > at:
                low = min(at + -at % 4, address)
                try:
                    padded = low == at or not any(self.image.read(at, low - at))
                except Declined:
                    padded = False
                if not padded:
                    low = at
                if address > low:
                    found.append((low, address, 'otherRecord' if other else why or (None if padded else 'padding')))
            if address == end:
                break
            r = self.records[address]
            top = address + max(r.length, 1) if r.end is None else r.end
            if address < at or r.end is None:
                why = 'boundary'  # nothing says where it ends: no end, or bytes shared with another record
            elif top > at:
                why = None
            at = max(at, top)
        return found

    def try_record(self, address, kind):
        """A record read by itself, and what it leads to, without listing anything."""
        self.trial = []
        try:
            r = Record(self, address, kind)
            self.read(r)
            return r, self.trial
        finally:
            self.trial = None

    @staticmethod
    def doubtful(r):
        return r.reasons or any(class_ == 'notRead' for _, _, class_ in r.claimed)

    def run(self, low, top):
        """The descriptors from `low` to `top`, one behind another, as (address, kind, parent, other contexts), and
        why the gap is declined or None."""
        found, at, bounds = [], low, self.gap_sections()
        while at < top:
            if top - at < 8:
                return found, 'overshoot'
            try:
                flags = self.image.u32(at)
            except Declined:
                return found, 'layout'
            kind = CONTEXT_KINDS.get(flags & 0x1F)
            if kind not in GAP_FLAGS:
                return found, 'kind'
            if flags & ~(0x1F | GAP_FLAGS[kind]) & 0xFFFFFFFF:
                return found, 'flags'
            r, reached = self.try_record(at, kind)
            if r.end is None:
                return found, 'layout'
            if r.end > top:
                return found, 'overshoot'
            position = bisect.bisect_left(self.fixed, at - 7)
            if self.doubtful(r) or \
                    position < len(self.fixed) and self.fixed[position] < r.end:
                return found, 'layout'
            # None: the word is null. -1: in another image.
            parent = int(r.rows[4].get('address', '-1'), 16) if 4 in r.rows else None
            # The name of an anonymous context itself, behind its generic context, is an ordinary string.
            own = r.length - 4 if kind == 'anonymousDescriptor' and flags & 0x10000 else None
            own = None if own is None else int(r.rows[own]['address'], 16)
            contexts = [target for target, one in reached if one is None]
            for target, one in reached:
                if one is None:
                    continue
                name, leads = self.try_record(target, one)
                if name.length < 2 or self.doubtful(name) or one == 'mangledName' and target != own and \
                        self.section(target) != '__TEXT,__swift5_typeref' or \
                        any(target < end and start < target + name.length for start, end in bounds):
                    return found, 'name'
                contexts += [context for context, _ in leads]
            found.append((at, kind, parent, contexts))
            at = min(r.end + -r.end % 4, top)
            try:
                if at > r.end and any(self.image.read(r.end, at - r.end)):
                    return found, 'padding'
            except Declined:
                return found, 'layout'
        return found, None

    def ground(self, runs, reasons):
        """Declines each gap with a descriptor whose parent is no listed context and none of an accepted gap, or that
        leads into the section to anything else than the start of such a context."""
        owner, parents, users = {}, {}, {}
        for low, _, found in runs:
            if low not in reasons:
                for address, kind, parent, _ in found:
                    owner[address], parents[address] = (low, kind), parent
        bounds = self.gap_sections()

        def kind_of(address):
            return owner[address][1] if address in owner else \
                self.records[address].kind if address in self.records else None

        bad = []
        for low, _, found in runs:
            if low in reasons:
                continue
            for address, kind, parent, contexts in found:
                wanted = () if kind == 'moduleDescriptor' else \
                    ('moduleDescriptor',) if kind == 'extensionDescriptor' else GAP_PARENTS
                fits = parent is None if not wanted else kind_of(parent) in wanted
                for target in contexts:
                    if any(start <= target < end for start, end in bounds) and \
                            kind_of(target) not in CONTEXT_KINDS.values():
                        fits = False
                    if target in owner:
                        users.setdefault(owner[target][0], set()).add(low)
                if not fits:
                    bad.append(low)
        # A chain of parents has to leave the gaps: one that comes back to itself is nobody's.
        state = {}
        for address in parents:
            path = []
            while address in parents and address not in state:
                state[address] = 1
                path.append(address)
                address = parents[address]
            if address in parents and state[address] == 1:
                bad += [owner[one][0] for one in path[path.index(address):]]
            for one in path:
                state[one] = 2
        while bad:
            low = bad.pop()
            if low not in reasons:
                reasons[low] = 'context'
                bad += users.get(low, ())

    def sections(self, records):
        """§4: for each section in which a record starts, what belongs to no record."""
        spans = [(r.address, r.address + r.length if r.end is None else r.end) for r in records]
        starts = [start for start, _ in spans]
        found = []
        for segment in self.image.segments:
            for _, start, length in segment.sections:
                end = start + length
                first = bisect.bisect_left(starts, start)
                if first == len(starts) or starts[first] >= end:
                    continue
                # A record that starts before the section can reach into it.
                at, gaps = max([start] + [top for _, top in spans[max(first - 1, 0):first]]), []
                for low, top in spans[first:]:
                    if low >= end:
                        break
                    if low > at:
                        gaps.append((at, low))
                    at = max(at, top)
                if at < end:
                    gaps.append((at, end))
                uncovered = []
                for low, top in gaps:
                    zero = self.image.mapped(low, top - low) and not any(self.image.read(low, top - low))
                    uncovered.append(compact({'address': hexadecimal(low), 'size': top - low, 'zero': zero},
                                             ('address', 'size')))
                self.items(1 + len(uncovered))
                found.append(compact({'section': self.section(start), 'address': hexadecimal(start), 'size': length,
                                      'uncovered': uncovered}, ('section', 'address', 'size')))
        return sorted(found, key=lambda entry: int(entry['address'], 16))

    def finish(self, records):
        """§1: what no claim covers, the fixups and the overlaps. Of two records of
        different levels (stated, given, from a gap) only the later one takes the overlap."""
        for r in records:
            if r.end is None:
                continue
            if not self.image.mapped(r.address, r.end - r.address):
                r.reasons.add('unmapped')
            covered = 0
            for offset, width, _ in sorted(r.claimed):
                if offset > covered:
                    r.claim(covered, offset - covered, 'notRead')
                covered = max(covered, offset + width)
        for r in records:
            if any(class_ == 'notRead' for _, _, class_ in r.claimed):
                r.reasons.add('notRead')
            if not self.fixups_read:
                r.reasons.add('fixupsNotRead')
            if r.address % r.alignment:  # §1: a copy is placed by the alignment
                r.reasons.add('misaligned')
            if not STATED[r.kind]:
                r.reasons.add('observedLayout')
            top = r.address + (r.length if r.end is None else r.end - r.address)
            position = bisect.bisect_left(self.fixed, r.address - 7)
            while position < len(self.fixed) and self.fixed[position] < top:
                row = r.rows.get(self.fixed[position] - r.address)
                if row is None or row['width'] != 8:
                    r.reasons.add('unclaimedFixup')
                position += 1
        reach = [(0, None)] * 3  # the furthest end so far of each level
        for r in records:
            top = r.address + max(r.length, 1)
            own = self.level.get(r.address, 0)
            for level, (end, other) in enumerate(reach):
                if r.address < end:
                    if own >= level:
                        r.reasons.add('overlap')
                    if own <= level:
                        other.reasons.add('overlap')
            if top > reach[own][0]:
                reach[own] = (top, r)

    def merged(self, record, class_):
        """The ranges of one class, adjacent ones joined."""
        found: list = []
        for offset, width, one in sorted(record.claimed):
            if one != class_:
                continue
            if found and found[-1]['offset'] + found[-1]['width'] == offset:
                found[-1]['width'] += width
            else:
                found.append({'offset': offset, 'width': width})
        return found

    def document(self):
        for _ in range(CLASH_PASSES):
            self.clashed = False
            self.roots()
            self.settle()
            if not self.clashed:
                break
            # Read again with the kinds settled, so that nothing of the reading of the other kind remains.
            self.records.clear()
            self.count = 0
        else:
            raise Refusal('documentLimit')
        self.add_given()
        if self.read_gaps:
            self.add_gaps()
        records = [self.records[address] for address in sorted(self.records)]
        self.finish(records)
        # A row names no record of a later level, so that no root changes what the image states, and no gap the rest.
        targets = {own: [r for r in records if self.level.get(r.address, 0) <= own] for own in range(3)}
        starts = {own: [r.address for r in found] for own, found in targets.items()}
        entries, references, kinds = [], [], {}
        for r in records:
            entry = {'address': hexadecimal(r.address), 'end': None if r.end is None else hexadecimal(r.end),
                     'alignment': r.alignment, 'section': self.section(r.address), 'kind': r.kind,
                     'complete': not r.reasons, 'reasons': sorted(r.reasons),
                     'notRead': self.merged(r, 'notRead'), 'zero': self.merged(r, 'zero'),
                     'relies': sorted(r.relies),
                     'root': (None, 'given', 'gap')[self.level.get(r.address, 0)]}
            entries.append(compact(entry, ('address', 'alignment', 'kind', 'complete')))
            tally = kinds.setdefault(r.kind, {'records': 0, 'complete': 0})
            tally['records'] += 1
            tally['complete'] += not r.reasons
            for offset in sorted(r.rows):
                row = r.rows[offset]
                if 'address' in row:
                    target = int(row['address'], 16)
                    own = self.level.get(r.address, 0)
                    position = bisect.bisect_right(starts[own], target) - 1
                    if position >= 0:
                        other = targets[own][position]
                        if other.end is not None and other.address < target < other.end:
                            row['targetRecord'] = hexadecimal(other.address)
                            row['targetOffset'] = target - other.address
                references.append(row)
        self.items(len(entries) + len(references))
        entry = self.metadata.image_entry()
        found = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL, 'metadataModel': 'swift-runtime-metadata-v2',
                 'pointerModel': 'swift-metadata-pointer-v2', 'image': entry, 'records': entries,
                 'references': references, 'sections': self.sections(records),
                 'counts': {'records': len(entries), 'complete': sum(e['complete'] for e in entries),
                            'references': len(references), 'kinds': kinds}}
        if not self.fixups_read:
            found['fixups'] = 'notRead'
        if self.gaps_declined:
            found['gapsDeclined'] = self.gaps_declined
        if self.declined:
            found['rootsDeclined'] = self.declined
        if self.given and self.source:
            found['rootsSource'] = self.source
        if strings(found) > M.STRING_LIMIT:
            raise Refusal('documentLimit')
        if not self.read_gaps:
            found['gaps'] = 'notRead'
        return found


STATED.update(dict.fromkeys(('classMetadata', 'metaclass', 'classData', 'objcMethodList', 'objcIvarList',
                             'objcPropertyList', 'objcProtocolList', 'objcProtocol', 'objcIvarOffset'), True))  # §2.13, §2.14


def strings(value):
    """The bytes of the strings of a document, keys not included."""
    if isinstance(value, str):
        return len(value.encode('utf-8'))
    if isinstance(value, dict):
        return sum(map(strings, value.values()))
    if isinstance(value, list):
        return sum(map(strings, value))
    return 0


def read_roots(data: bytes) -> tuple:
    """§1.1: the file of --roots, a list of {"address": "0x…", "kind": …}, or an object with that list as
    `roots` and a `source`. The list and the source or None."""
    try:
        found = json.loads(data.decode('utf-8'))
        source = None
        if isinstance(found, dict) and set(found) <= {'roots', 'source'}:
            found, source = found.get('roots'), found.get('source')
            if source is not None and not (isinstance(source, str) and 0 < len(source) <= 256):
                raise ValueError
        if not isinstance(found, list) or any(set(entry) != {'address', 'kind'} for entry in found):
            raise ValueError
        roots = [(int(entry['address'], 16), entry['kind']) for entry in found]
        if not all(0 <= address < 1 << 64 and isinstance(kind, str) and len(kind) <= 64 for address, kind in roots):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise Refusal('rootsRefused') from None
    return roots, source


def read_image(data: bytes, roots=(), source=None) -> dict:
    reader = References(data, roots, source)
    try:
        return reader.document()
    except Refusal:
        if not reader.found_gaps:
            raise
    # §2.23: the gaps refuse nothing that is read without them.
    return References(data, roots, source, read_gaps=False).document()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='List the references of the Swift records of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--roots', metavar='FILE', help='more records, known from an analysis of the code')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        roots, source = [], None
        if options.roots:
            with open(options.roots, 'rb') as handle:
                roots, source = read_roots(handle.read(M.IMAGE_LIMIT + 1))
        output = M.canonical(read_image(M.select_slice(data, options.arch), roots, source))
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
