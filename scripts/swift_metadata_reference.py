#!/usr/bin/env python3
"""Reference reader for the Swift runtime metadata of one ARM64 Mach-O image.

This is the check on the native reader. It follows
docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md, and the parts below name its
sections, in order. Inspected bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys

U64_END = 1 << 64
IMAGE_LIMIT = 536_870_912
COMMAND_LIMIT = 16_384
C_STRING_LIMIT = 65_536
MANGLED_LIMIT = 65_536
TEXT_LIMIT = 262_144
DEPTH_LIMIT = 512
ITEM_LIMIT = 2_000_000
STRING_LIMIT = 134_217_728
WORK_LIMIT = 1 << 30
ADDITION_WORK = 1 << 24  # §12.4: the context table's own bound
NUMBER_LIMIT = (1 << 31) - 1
COPY_LIMIT = 2048
CONTEXT_LIMIT = 64
EXTENSION_LEVEL_LIMIT = 4

LC_SEGMENT_64 = 0x19
LC_UUID = 0x1B
LC_ENCRYPTION_INFO_64 = 0x2C
LC_BUILD_VERSION = 0x32
LC_DYLD_CHAINED_FIXUPS = 0x80000034
LC_DYLD_INFO = (0x22, 0x80000022)  # and LC_DYLD_INFO_ONLY
FIXED_PARTS = {LC_SEGMENT_64: 72, LC_UUID: 24, LC_ENCRYPTION_INFO_64: 24,
               LC_BUILD_VERSION: 24, LC_DYLD_CHAINED_FIXUPS: 16}
FILE_TYPES = {2: 'execute', 6: 'dylib', 8: 'bundle'}
# §3: section name, fixed record size (None for a walked section).
RECORD_SECTIONS = (('__swift5_types', 4), ('__swift5_types2', 4), ('__swift5_protos', 4),
                   ('__swift5_proto', 4), ('__swift5_fieldmd', None), ('__swift5_assocty', None),
                   ('__swift5_builtin', 20))


class Refusal(Exception):
    """The whole image is refused; no document exists."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class OverBudget(Exception):
    """The additions of §12.4 passed their own bound."""


class Declined(Exception):
    """One part of the image is declined; the caller records the reason."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TypeRef(dict):
    """A typeRef object of the document, so that each writing of it can be counted."""


def compact(values: dict, required: tuple = ()) -> dict:
    """§12.2: leave out what does not apply, false and empty. Zero stays."""
    return {key: value for key, value in values.items()
            if key in required or not (value is None or value is False
                                       or (isinstance(value, (str, list, dict)) and not value))}


def hexadecimal(address: int) -> str:
    return '0x%x' % address


def align4(value: int) -> int:
    return (value + 3) & ~3


# §2 Image ---------------------------------------------------------------------

class Segment:
    def __init__(self, name, address, size, offset, filesize):
        self.name, self.address, self.size = name, address, size
        self.offset, self.filesize = offset, filesize
        # The bytes that an address can reach: a range that ends above 2^64 - 1 is not mapped.
        self.mapped = min(filesize, max(0, U64_END - 1 - address))
        self.sections: list[tuple[bytes, int, int]] = []


class Image:
    """The parsed load commands and the one place where image bytes are read by address."""

    def __init__(self, data: bytes):
        if len(data) > IMAGE_LIMIT:
            raise Refusal('imageTooLarge')
        if len(data) < 32 or data[:4] != b'\xcf\xfa\xed\xfe':
            raise Refusal('notMachO64')
        _, cpu, subtype, filetype, count, area, _, _ = struct.unpack_from('<8I', data, 0)
        if cpu != 0x0100000C:
            raise Refusal('unsupportedCPU')
        if filetype not in FILE_TYPES:
            raise Refusal('unsupportedFileType')
        self.data = data
        self.architecture = 'arm64e' if subtype & 0x00FFFFFF == 2 else 'arm64'
        self.file_type = FILE_TYPES[filetype]
        self.segments: list[Segment] = []
        self.fixup_commands: list[tuple[int, int]] = []
        self.opcode_commands: list[tuple[int, int]] = []
        self.uuid = self.build = None
        encrypted = False
        for command, position, size in self._commands(count, area):
            if command == LC_SEGMENT_64:
                self._segment(position, size)
            elif command == LC_UUID and self.uuid is None:
                text = data[position + 8:position + 24].hex().upper()
                self.uuid = '-'.join((text[:8], text[8:12], text[12:16], text[16:20], text[20:]))
            elif command == LC_ENCRYPTION_INFO_64:
                encrypted = encrypted or struct.unpack_from('<I', data, position + 16)[0] != 0
            elif command == LC_BUILD_VERSION and self.build is None:
                self.build = struct.unpack_from('<3I', data, position + 8)
            elif command == LC_DYLD_CHAINED_FIXUPS:
                self.fixup_commands.append(struct.unpack_from('<2I', data, position + 8))
            elif command in LC_DYLD_INFO:
                self.opcode_commands.append((position, size))
        self._check_segments()
        if encrypted:
            raise Refusal('encryptedImage')

    def _commands(self, count, area):
        if 32 + area > len(self.data) or count > COMMAND_LIMIT:
            raise Refusal('malformedLoadCommands')
        found, position, end = [], 32, 32 + area
        for _ in range(count):
            if position + 8 > end:
                raise Refusal('malformedLoadCommands')
            command, size = struct.unpack_from('<2I', self.data, position)
            if size < 8 or size % 8 or position + size > end or size < FIXED_PARTS.get(command, 8):
                raise Refusal('malformedLoadCommands')
            if command == LC_SEGMENT_64:
                sections = struct.unpack_from('<I', self.data, position + 64)[0]
                if size != 72 + 80 * sections:
                    raise Refusal('malformedLoadCommands')
            found.append((command, position, size))
            position += size
        return found

    def _segment(self, position, size):
        def name(at):
            return self.data[at:at + 16].split(b'\0', 1)[0]
        address, vmsize, offset, filesize = struct.unpack_from('<4Q', self.data, position + 24)
        segment = Segment(name(position + 8), address, vmsize, offset, filesize)
        for at in range(position + 72, position + size, 80):
            start, length = struct.unpack_from('<2Q', self.data, at + 32)
            segment.sections.append((name(at), start, length))
        self.segments.append(segment)

    def _check_segments(self):
        for segment in self.segments:
            if (segment.offset + segment.filesize > len(self.data)
                    or segment.address + segment.size > U64_END
                    or segment.filesize > segment.size):
                raise Refusal('malformedSegment')
        end = 0
        for segment in sorted((s for s in self.segments if s.size), key=lambda s: s.address):
            if segment.address < end:
                raise Refusal('malformedSegment')
            end = segment.address + segment.size
        bases = [s for s in self.segments if s.offset == 0 and s.filesize]
        if len(bases) != 1:
            raise Refusal('malformedSegment')
        self.base = bases[0].address
        # The first section of each name that records or versions are read from.
        self.record_sections: dict[str, tuple[int, int]] = {}
        self.image_info = None
        wanted = {name.encode(): name for name, _ in RECORD_SECTIONS}
        for segment in self.segments:
            for name, address, size in segment.sections:
                used = False
                if segment.name == b'__TEXT' and name in wanted and wanted[name] not in self.record_sections:
                    self.record_sections[wanted[name]] = (address, size)
                    used = True
                if name == b'__objc_imageinfo' and self.image_info is None:
                    self.image_info = (address, size)
                    used = True
                if used and not (segment.address <= address and address + size < U64_END
                                 and address + size <= segment.address + segment.filesize):
                    raise Refusal('malformedSegment')

    def segment_of(self, address: int, size: int):
        """The segment whose file-backed part holds the range, or None."""
        for segment in self.segments:
            end = segment.address + segment.mapped
            if segment.address <= address < end and address + size <= end:
                return None if segment.name == b'__LINKEDIT' else segment
        return None

    def mapped(self, address: int, size: int) -> bool:
        return size == 0 or self.segment_of(address, size) is not None

    def read(self, address: int, size: int) -> bytes:
        if size == 0:
            return b''
        segment = self.segment_of(address, size)
        if segment is None:
            raise Declined('unmappedAddress')
        start = segment.offset + address - segment.address
        return self.data[start:start + size]

    def require(self, address: int, size: int) -> None:
        if not self.mapped(address, size):
            raise Declined('unmappedAddress')

    def record(self, address: int, size: int) -> None:
        """A record, descriptor or slot: in range, then aligned, then mapped."""
        if not 0 <= address < U64_END:
            raise Declined('unmappedAddress')
        if address % 4:
            raise Declined('misalignedAddress')
        self.require(address, size)

    def u16(self, address):
        return int.from_bytes(self.read(address, 2), 'little')

    def u32(self, address):
        return int.from_bytes(self.read(address, 4), 'little')

    def i32(self, address):
        return int.from_bytes(self.read(address, 4), 'little', signed=True)

    def direct(self, address):
        """§4: the target of a direct pointer, or None when it is null."""
        value = self.i32(address)
        return address + value if value else None


# §4 Pointers ------------------------------------------------------------------

class Fixups:
    """§4.1: what the loader would write into an eight-byte slot."""

    def __init__(self, image: Image):
        self.image = image
        self.formats: list[int] = []
        self.imports_format = self.import_count = None
        self.failure = None
        self.table = None
        self.chains: dict = {}
        self.broken: set = set()  # chains that did not end at their own last fixup
        self.slots: dict = {}
        try:
            self._load()
        except Declined as error:
            self.failure = error.reason

    def _load(self):
        image = self.image
        if not image.fixup_commands:
            raise Declined('noChainedFixups')
        if len(image.fixup_commands) != 1:
            raise Declined('fixupHeader')
        offset, size = image.fixup_commands[0]
        if offset + size > len(image.data) or size < 28:
            raise Declined('fixupHeader')
        self.blob = blob = image.data[offset:offset + size]
        version, starts, imports, symbols, count, form, symbol_form = struct.unpack_from('<7I', blob, 0)
        width = {1: 4, 2: 8, 3: 16}.get(form)
        if (version or width is None or symbol_form or starts >= size or symbols >= size
                or imports + count * (width or 0) > size):
            raise Declined('fixupHeader')
        self.imports, self.symbols, self.header = imports, symbols, (form, count, width)
        if starts + 4 > size:
            raise Declined('fixupSegment')
        entries = struct.unpack_from('<I', blob, starts)[0]
        if entries > len(image.segments) or starts + 4 + 4 * entries > size:
            raise Declined('fixupSegment')
        self.table = [starts + entry if entry else 0
                      for entry in struct.unpack_from('<%dI' % entries, blob, starts + 4)]
        self.imports_format, self.import_count = form, count
        self.formats = sorted({struct.unpack_from('<H', blob, at + 6)[0]
                               for at in self.table if at and at + 22 <= size})

    def resolve(self, slot: int):
        """('local', address) or ('import', symbol)."""
        found = self.slots.get(slot)
        if found is None:
            try:
                found = self._resolve(slot)
            except Declined as error:
                found = ('declined', error.reason)
            self.slots[slot] = found
        if found[0] == 'declined':
            raise Declined(found[1])
        return found

    def _resolve(self, slot):
        image = self.image
        image.record(slot, 8)
        if self.failure:
            raise Declined(self.failure)
        segment = image.segment_of(slot, 8)
        index = image.segments.index(segment)
        at = self.table[index] if index < len(self.table) else 0
        if not at:
            raise Declined('slotNotAFixup')
        blob = self.blob
        if at + 22 > len(blob):
            raise Declined('fixupSegment')
        _, page_size, pointer_format, segment_offset, _, pages = struct.unpack_from('<IHHQIH', blob, at)
        if (at + 22 + 2 * pages > len(blob) or segment_offset != segment.address - image.base
                or page_size != 0x4000):
            raise Declined('fixupSegment')
        if pointer_format not in (2, 6, 12):
            raise Declined('fixupFormat:%d' % pointer_format)
        offset = slot - segment.address
        page = offset // 0x4000
        if page >= pages:
            raise Declined('slotNotAFixup')
        start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
        if start & 0x8000 or offset not in self._chain(segment, page, start, pointer_format):
            raise Declined('slotNotAFixup')
        return self._decode(int.from_bytes(image.read(slot, 8), 'little'), pointer_format)

    def _chain(self, segment, page, start, pointer_format):
        key = (segment.address, page)
        reached = self.chains.get(key)
        if reached.__class__ is Declined:
            raise reached
        if reached is None:
            reached = set()
            try:  # what raises leaves no part of the chain behind, and raises again
                position, end = page * 0x4000 + start, min((page + 1) * 0x4000, segment.mapped)
                while position + 8 <= end:
                    reached.add(position)
                    value = int.from_bytes(self.image.read(segment.address + position, 8), 'little')
                    if pointer_format == 12:
                        step = ((value >> 51) & 0x7FF) * 8
                    else:
                        step = ((value >> 51) & 0xFFF) * 4
                    if not step:
                        break
                    if step < 8:  # the next fixup would lie in this one
                        self.broken.add(key)
                    position += step
                else:
                    self.broken.add(key)  # it left its page, or began outside
            except Declined as error:
                self.chains[key] = Declined(error.reason)
                raise
            self.chains[key] = reached
        return reached

    def not_followed(self) -> list:
        """The names of the segments whose fixups are not all known: `all` leaves such slots out without a
        word, or `resolve` declines them. For the reference reader; nothing here uses it."""
        image = self.image
        if self.failure or self.table is None:
            return [segment.name for segment in image.segments]
        blob, found = self.blob, []
        for segment, at in zip(image.segments, self.table):
            if at and not self._followed(segment, at, blob):
                found.append(segment.name)
        return found

    def _followed(self, segment, at, blob):
        if at + 22 > len(blob):
            return False
        _, page_size, form, segment_offset, _, pages = struct.unpack_from('<IHHQIH', blob, at)
        if (at + 22 + 2 * pages > len(blob) or form not in (2, 6, 12) or page_size != 0x4000
                or segment_offset != segment.address - self.image.base):
            return False
        for page in range(pages):
            start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
            if start == 0xFFFF:  # a page without fixups
                continue
            if start & 0x8000 or page * 0x4000 >= segment.mapped:
                return False
            try:
                self._chain(segment, page, start, form)
            except Declined:
                return False
            if (segment.address, page) in self.broken:
                return False
        return True

    def _decode(self, value, pointer_format):
        arm64e = pointer_format == 12
        authenticated = arm64e and value >> 63
        if (value >> (62 if arm64e else 63)) & 1:
            ordinal = value & 0xFFFFFF
            if authenticated:
                addend = 0
            elif arm64e:
                addend = (value >> 32) & 0x7FFFF
                if addend & 0x40000:
                    addend -= 0x80000
            else:
                addend = (value >> 24) & 0xFF
            return ('import', self._import(ordinal, addend))
        if authenticated:
            target = self.image.base + (value & 0xFFFFFFFF)
        else:
            if (value >> (43 if arm64e else 36)) & 0xFF:
                raise Declined('taggedPointer')
            target = value & ((1 << (43 if arm64e else 36)) - 1)
            if pointer_format != 2:
                target += self.image.base
        self.image.require(target, 1)
        return ('local', target)

    def _import(self, ordinal, addend):
        form, count, width = self.header
        if ordinal >= count:
            raise Declined('importIndex')
        at, blob = self.imports + ordinal * width, self.blob
        if form == 3:
            word, extra = struct.unpack_from('<2Q', blob, at)
            name_offset = word >> 32
        else:
            name_offset = struct.unpack_from('<I', blob, at)[0] >> 9
            extra = struct.unpack_from('<i', blob, at + 4)[0] if form == 2 else 0
        start = self.symbols + name_offset
        end = blob.find(b'\0', start, start + C_STRING_LIMIT + 1) if start < len(blob) else -1
        if end <= start:
            raise Declined('importName')
        try:
            name = blob[start:end].decode('utf-8')
        except UnicodeDecodeError:
            raise Declined('importName') from None
        name = name[1:] if name.startswith('_') else name
        if not name:
            raise Declined('importName')
        if (addend + extra) % U64_END:
            raise Declined('boundAddend')
        return name

    def all(self):
        """The slots of every chain that can be followed."""
        image = self.image
        if self.failure or self.table is None:
            return
        blob = self.blob
        for segment, at in zip(image.segments, self.table):
            if not at or at + 22 > len(blob):
                continue
            form, pages = struct.unpack_from('<H', blob, at + 6)[0], struct.unpack_from('<H', blob, at + 20)[0]
            if at + 22 + 2 * pages > len(blob) or form not in (2, 6, 12):
                continue
            for page in range(min(pages, (segment.mapped + 0x3FFF) // 0x4000)):
                start = struct.unpack_from('<H', blob, at + 22 + 2 * page)[0]
                if start & 0x8000:
                    continue
                try:
                    positions = self._chain(segment, page, start, form)
                except Declined:
                    continue
                for position in sorted(positions):
                    yield segment.address + position


class OpcodeFixups:
    """§4.2: the same for an image that states its pointers as rebase and bind opcodes."""
    table = None

    def __init__(self, image: Image):
        self.image = image
        self.failure = None
        self.found: dict = {}  # address: None for a rebase, or (name, addend)
        self.crowded: set[int] = set()  # fixups with another one less than 8 bytes away
        # Of a bind: (library ordinal, weak import). For the reference reader; nothing here uses it.
        self.sources: dict = {}
        try:
            self._load()
        except Declined as error:
            self.failure = error.reason
            self.found = {}

    def _load(self):
        image = self.image
        if not image.opcode_commands:
            raise Declined('noFixups')
        if len(image.opcode_commands) != 1 or image.opcode_commands[0][1] < 48:
            raise Declined('fixupOpcodes')
        fields = struct.unpack_from('<8I', image.data, image.opcode_commands[0][0] + 8)
        self.left = min(len(image.data) // 4, 1 << 24)
        # In the order in which the loader applies them: a later one replaces an earlier one.
        for index, kind in ((0, 'rebase'), (1, 'bind'), (3, 'lazy'), (2, 'weak')):
            offset, size = fields[2 * index:2 * index + 2]
            if size and offset + size > len(image.data):
                raise Declined('fixupOpcodes')
            if size:
                self._stream(image.data[offset:offset + size], kind)
        before = None
        for address in sorted(self.found):
            if before is not None and address - before < 8:
                self.crowded.update((before, address))
            before = address

    def _stream(self, code: bytes, kind: str):
        segments, found = self.image.segments, self.found
        at, end = 0, len(code)
        type_, segment, name, addend, address = int(kind == 'lazy'), None, None, 0, 0
        ordinal, weak = 0, False

        def number(signed=False):
            nonlocal at
            value = shift = 0
            while True:
                if at >= end or shift == 70:
                    raise Declined('fixupOpcodes')
                byte = code[at]
                at += 1
                value |= (byte & 0x7F) << shift
                shift += 7
                if byte < 0x80:
                    break
            if signed and byte & 0x40 and shift < 64:
                value -= 1 << shift
            return value % U64_END

        def fix(count, step):
            nonlocal address
            if count > self.left:
                raise Declined('fixupOpcodes')
            self.left -= count
            if count and (type_ != 1 or segment is None or kind != 'rebase' and name is None):
                raise Declined('fixupOpcodes')
            entry = None if kind == 'rebase' else (name, addend)
            for _ in range(count):
                if not segment.address <= address <= segment.address + segment.size - 8:
                    raise Declined('fixupOpcodes')
                if kind == 'rebase':
                    self.sources.pop(address, None)
                elif kind == 'weak':
                    # A weak bind states no library: what an earlier bind of the same name said stays.
                    before = found.get(address)
                    if not before or before[0] != name:
                        self.sources.pop(address, None)
                else:
                    self.sources[address] = (ordinal, weak)
                found[address] = entry
                address = (address + step) % U64_END

        def place(index):
            nonlocal segment, address
            if index >= len(segments):
                raise Declined('fixupOpcodes')
            segment = segments[index]
            address = (segment.address + number()) % U64_END

        while at < end:
            opcode, immediate = code[at] & 0xF0, code[at] & 0x0F
            at += 1
            if not opcode:
                if kind == 'lazy':
                    continue
                return
            if kind != 'rebase':
                # The binds have five opcodes before the one that sets the address.
                if opcode == 0x10:
                    ordinal = immediate
                    continue
                if opcode == 0x30:
                    ordinal = (immediate | 0xF0) - 0x100 if immediate else 0
                    continue
                if opcode == 0x20:
                    ordinal = number()
                    continue
                if opcode == 0x40:
                    stop = code.find(b'\0', at)
                    if stop < 0:
                        raise Declined('fixupOpcodes')
                    name, at = code[at:stop], stop + 1
                    weak = bool(immediate & 1)
                    continue
                if opcode == 0x60:
                    addend = number(signed=True)
                    continue
                opcode = {0x50: 0x10, 0x70: 0x20, 0x80: 0x30, 0x90: 0x90, 0xA0: 0x70, 0xB0: 0xB0,
                          0xC0: 0x80}.get(opcode)
            if opcode == 0x10:
                type_ = immediate
            elif opcode == 0x20:
                place(immediate)
            elif opcode == 0x30:
                address = (address + number()) % U64_END
            elif opcode == 0x40:
                address = (address + 8 * immediate) % U64_END
            elif opcode == 0x50:
                fix(immediate, 8)
            elif opcode == 0x60:
                fix(number(), 8)
            elif opcode == 0x70:
                fix(1, 8)
                address = (address + number()) % U64_END
            elif opcode == 0x80:
                count = number()
                fix(count, 8 + number())
            elif opcode == 0x90 and kind != 'rebase':
                fix(1, 8)
            elif opcode == 0xB0 and kind != 'rebase':
                fix(1, 8 + 8 * immediate)
            else:
                raise Declined('fixupOpcodes')

    def resolve(self, slot: int):
        """('local', address) or ('import', symbol)."""
        image = self.image
        image.record(slot, 8)
        if self.failure:
            raise Declined(self.failure)
        if slot not in self.found or slot in self.crowded:
            raise Declined('slotNotAFixup')
        entry = self.found[slot]
        if entry is None:
            target = int.from_bytes(image.read(slot, 8), 'little')
            if target >> 56:
                raise Declined('taggedPointer')
            image.require(target, 1)
            return ('local', target)
        name, addend = entry
        if len(name) > C_STRING_LIMIT:
            raise Declined('importName')
        try:
            name = name.decode('utf-8')
        except UnicodeDecodeError:
            raise Declined('importName') from None
        name = name[1:] if name.startswith('_') else name
        if not name:
            raise Declined('importName')
        if addend:
            raise Declined('boundAddend')
        return ('import', name)

    def all(self):
        """Every address with a fixup."""
        return sorted(self.found)


# §8 Items ---------------------------------------------------------------------

def utf8_length(text: str) -> int:
    return len(text) if text.isascii() else len(text.encode('utf-8', 'surrogatepass'))


class Node:
    """An item of the program. Its text is its parts, strings and other nodes.

    The length is known when the node is made, so that shared parts can never
    make an oversized text be built.
    """
    __slots__ = ('cat', 'parts', 'length', 'depth', 'simple', 'proto', 'data', 'args',
                 'has_args', 'cached')

    def __init__(self, cat, parts=(), simple=True, proto=False, data=None, depth=1):
        self.cat, self.parts, self.simple, self.proto, self.data = cat, parts, simple, proto, data
        self.depth, self.args, self.has_args, self.cached = depth, None, False, None
        length = 0
        for part in parts:
            length += utf8_length(part) if part.__class__ is str else part.length
        self.length = min(length, TEXT_LIMIT + 1)

    def text(self) -> str:
        if self.length > TEXT_LIMIT:
            raise Declined('textLimit')
        if self.cached is None:
            out, stack = [], [self]
            while stack:
                part = stack.pop()
                if part.__class__ is str:
                    out.append(part)
                elif part.cached is not None:
                    out.append(part.cached)
                else:
                    stack.extend(reversed(part.parts))
            self.cached = ''.join(out)
        return self.cached

    def is_type(self):
        return self.cat in ('type', 'nominal')


def joined(items, separator=', '):
    parts = []
    for item in items:
        if parts:
            parts.append(separator)
        parts.append(item)
    return parts


# A nominal or protocol name is a linked chain. data is (form, up, name, takes):
# form 'root' (a module or a finished name), 'level' or 'ext'.

def root_name(parts, cat='nominal', guillemet=False, args=None):
    shown = (*parts, '<', *joined(args), '>') if args else tuple(parts)
    node = Node(cat, shown, data=('root', None, tuple(parts), guillemet))
    node.args, node.has_args = args, bool(args)
    return node


def level_name(up, name, takes, args=None, cat='nominal'):
    parts = None
    if args and up.data[0] == 'root' and not up.data[3] and up.length == 5 and up.text() == 'Swift' \
            and name.length <= 31:
        word = name.text()
        if word in ('Optional', 'ImplicitlyUnwrappedOptional') and len(args) == 1:
            mark = '?' if word == 'Optional' else '!'
            parts = (args[0], mark) if args[0].simple else ('(', args[0], ')' + mark)
        elif word == 'Array' and len(args) == 1:
            parts = ('[', args[0], ']')
        elif word == 'Dictionary' and len(args) == 2:
            parts = ('[', args[0], ' : ', args[1], ']')
    if parts is None:
        parts = (up, '.', name, '<', *joined(args), '>') if args else (up, '.', name)
    node = Node(cat, parts, data=('level', up, name, takes))
    node.args, node.has_args = args, bool(args) or up.has_args
    return node


def extension_name(inner, module, cat='nominal'):
    node = Node(cat, ('(extension in ', module, '):', inner), data=('ext', inner, module, False))
    node.has_args = inner.has_args
    return node


def chain_of(node):
    """The levels from the innermost outwards, and the root under them."""
    links = []
    while node.data[0] != 'root':
        links.append(node)
        node = node.data[1]
    return links, node


def rebuild(links, base, assigned):
    node = base
    for link in reversed(links):
        form, _, name, takes = link.data
        if form == 'ext':
            node = extension_name(node, name, link.cat)
        else:
            node = level_name(node, name, takes, assigned.get(id(link)), link.cat)
    return node


def without_arguments(node):
    links, base = chain_of(node)
    if base.args:
        base = root_name(base.data[2], base.cat, base.data[3])
    return rebuild(links, base, {})


def apply_arguments(node, lists):
    """§8.4 Levels: lists are innermost first."""
    links, base = chain_of(node)
    if base.data[3] and not links:
        args = tuple(a for group in reversed(lists) for a in group)
        return root_name(base.data[2], base.cat, True, args or None)
    assigned, used = {}, 0
    for link in links:
        if link.data[0] == 'level' and link.data[3] and used < len(lists):
            assigned[id(link)] = tuple(lists[used]) or None
            used += 1
    if used < len(lists):
        raise Declined('genericArguments')
    return rebuild(links, base, assigned)


def argument_counts(node):
    """§7.2: the sizes of the argument lists of an extended type, outermost first."""
    links, base = chain_of(node)
    return [len(n.args) for n in reversed(links + [base]) if n.args]


def parameter_name(depth: int, index: int) -> str:
    name = ''
    while True:
        name += chr(65 + index % 26)
        index //= 26
        if not index:
            break
    return name + (str(depth) if depth else '')


def punycode(text: str) -> str:
    """RFC 3492 with the digits a-z and A-J and the delimiter '_'."""
    basic, delimiter, rest = text.rpartition('_')
    output = list(basic) if delimiter else []
    if not delimiter:
        rest = text
    code, index, bias, position = 128, 0, 72, 0
    while position < len(rest):
        old, weight, k = index, 1, 36
        while True:
            if position >= len(rest):
                raise Declined('malformedMangling')
            c = rest[position]
            position += 1
            if 'a' <= c <= 'z':
                digit = ord(c) - 97
            elif 'A' <= c <= 'J':
                digit = ord(c) - 65 + 26
            else:
                raise Declined('malformedMangling')
            index += digit * weight
            if index > NUMBER_LIMIT:
                raise Declined('malformedMangling')
            threshold = 1 if k <= bias else 26 if k >= bias + 26 else k - bias
            if digit < threshold:
                break
            weight *= 36 - threshold
            if weight > NUMBER_LIMIT:
                raise Declined('malformedMangling')
            k += 36
        points = len(output) + 1
        delta = (index - old) // (700 if old == 0 else 2)
        delta += delta // points
        k = 0
        while delta > (35 * 26) // 2:
            delta //= 35
            k += 36
        bias = k + (36 * delta) // (delta + 38)
        code += index // points
        index %= points
        if code > 0x10FFFF:
            raise Declined('malformedMangling')
        output.insert(index, chr(code))
        index += 1
    result = []
    for c in output:
        value = ord(c)
        if 0xD800 <= value <= 0xD87F:
            c = chr(value - 0xD800)
        elif 0xD800 <= value <= 0xDFFF:
            raise Declined('malformedMangling')
        result.append(c)
    return ''.join(result)


# §8.7 Standard names
STANDARD_TYPES = dict(zip('ADIJNOPRSVWabdfhinpqrsuvw', (
    'AutoreleasingUnsafeMutablePointer Dictionary DefaultIndices Character ClosedRange '
    'ObjectIdentifier UnsafePointer UnsafeBufferPointer String UnsafeRawPointer '
    'UnsafeRawBufferPointer Array Bool Double Float Set Int Range UnsafeMutablePointer Optional '
    'UnsafeMutableBufferPointer Substring UInt UnsafeMutableRawPointer '
    'UnsafeMutableRawBufferPointer').split()))
STANDARD_PROTOCOLS = dict(zip('BEFGHKLMQTUXYZejklmtxyz', (
    'BinaryFloatingPoint Encodable FloatingPoint RandomNumberGenerator Hashable '
    'BidirectionalCollection Comparable MutableCollection Equatable Sequence UnsignedInteger '
    'RangeExpression RawRepresentable SignedInteger Decodable Numeric RandomAccessCollection '
    'Collection RangeReplaceableCollection IteratorProtocol Strideable StringProtocol '
    'BinaryInteger').split()))
CONCURRENCY_TYPES = dict(zip('CEGJMPSTcegst', (
    'CheckedContinuation CancellationError TaskGroup UnownedJob MainActor TaskPriority '
    'AsyncStream Task UnsafeContinuation UnownedSerialExecutor ThrowingTaskGroup '
    'AsyncThrowingStream UnsafeCurrentTask').split()))
CONCURRENCY_PROTOCOLS = dict(zip('AFIfhi', (
    'Actor Executor AsyncIteratorProtocol SerialExecutor TaskExecutor AsyncSequence').split()))
STANDARD_PROTOCOL_CODES = {'S' + c for c in STANDARD_PROTOCOLS} | {'Sc' + c for c in CONCURRENCY_PROTOCOLS}
BUILTINS = dict(zip('AbBcDdeIjoOpPtw', (
    'ImplicitActor BridgeObject UnsafeValueBuffer RawUnsafeContinuation DefaultActorStorage '
    'NonDefaultDistributedActorStorage Executor IntLiteral Job NativeObject UnknownObject '
    'RawPointer PackIndex SILToken Word').split()))
MODIFIERS = {'z': 'inout ', 'h': '__shared ', 'n': '__owned ', 'Yi': 'isolated ', 'Yu': 'sending ',
             'Xo': 'unowned ', 'Xu': 'unowned(unsafe) ', 'Xw': 'weak '}
FUNCTIONS = {'c': '', 'XE': '', 'XB': '@convention(block) ', 'XL': '@escaping @convention(block) ',
             'XC': '@convention(c) ', 'XK': '@autoclosure ', 'XA': '@autoclosure '}
MARKS = {'Ya': ' async', 'Yb': '@Sendable ', 'K': ' throws', 'YA': '@isolated(any) ',
         'YC': 'nonisolated(nonsending) ', 'YT': 'sending '}


# §8.3, §8.4 Program -----------------------------------------------------------

class Machine:
    """One mangled name run as a stack program. '\\0' in the code is a reference."""

    def __init__(self, code: str, references=(), work=None, shape=None):
        self.code, self.references, self.shape = code, references, shape
        self.position = 2 if code.startswith('$s') else 0
        self.reference_index = 0
        self.stack: list[Node] = []
        self.substitutions: list[Node] = []
        self.discriminators: dict = {}  # a private name, or a nominal type so named: what `LL` dropped
        self.words: list[str] = []
        self.deepest = 0
        self.work = work

    # Characters and numbers
    def peek(self):
        return self.code[self.position] if self.position < len(self.code) else ''

    def take(self):
        c = self.peek()
        if c in ('', '\0'):
            raise Declined('malformedMangling')
        self.position += 1
        return c

    def take_if(self, c):
        if self.peek() == c:
            self.position += 1
            return True
        return False

    def natural(self):
        value, start = 0, self.position
        while '0' <= self.peek() <= '9':
            value = value * 10 + ord(self.take()) - 48
            if value > NUMBER_LIMIT:
                raise Declined('malformedMangling')
        if start == self.position:
            raise Declined('malformedMangling')
        return value

    def index(self):
        if self.take_if('_'):
            return 0
        value = self.natural()
        if not self.take_if('_'):
            raise Declined('malformedMangling')
        return value + 1

    def param(self):
        """PARAM as (depth, index), or None for Self."""
        if self.take_if('z'):
            return (0, 0)
        if self.take_if('s'):
            return None
        depth = self.index() + 1 if self.take_if('d') else 0
        index = self.index() + (0 if depth else 1)
        if max(depth, index) > NUMBER_LIMIT:
            raise Declined('malformedMangling')
        return (depth, index)

    # Stack
    def top(self):
        return self.stack[-1] if self.stack else None

    def top_mark(self, *marks):
        top = self.top()
        return top is not None and top.cat == 'mark' and top.data in marks

    def pop(self, *cats):
        top = self.top()
        if top is None or (cats and top.cat not in cats):
            raise Declined('malformedMangling')
        self.stack.pop()
        if top.depth > self.deepest:
            self.deepest = top.depth
        return top

    def pop_mark(self, *marks):
        return self.pop('mark') if self.top_mark(*marks) else None

    def pop_type(self):
        return self.pop('type', 'nominal')

    def made(self, node, depth=None):
        node.depth = 1 + self.deepest if depth is None else depth
        if node.depth > DEPTH_LIMIT:
            raise Declined('depthLimit')
        return node

    def push(self, node, substitution=False):
        if self.work:
            self.work(1)
        self.stack.append(node)
        if substitution:
            self.substitutions.append(node)

    def emit(self, node, substitution=False):
        self.push(self.made(node), substitution)

    def pop_list(self, element):
        """A list of X, in program order."""
        if self.pop_mark('y'):
            return []
        items = []
        while True:
            first = self.pop_mark('_')
            items.append(element())
            if first:
                items.reverse()
                return items

    def pop_elements(self, element):
        """A list without the empty form."""
        items = []
        while True:
            first = self.pop_mark('_')
            items.append(element())
            if first:
                items.reverse()
                return items

    def pop_name(self):
        return self.pop('identifier', 'private')

    def pop_context(self):
        node = self.pop('identifier', 'module', 'nominal', 'extension')
        if node.cat in ('identifier', 'module'):
            return root_name((node,))
        if node.cat == 'nominal':
            if node.has_args:
                raise Declined('malformedMangling')
            return node
        return node.data

    def pop_protocol(self):
        top = self.top()
        if top is not None and top.cat == 'protocol':
            return self.pop()
        name = self.pop_name()
        context = self.pop_context()
        return level_name(context, name, False, cat='protocol')

    def pop_argument_lists(self):
        lists = []
        while True:
            group = []
            while self.top() is not None and self.top().is_type():
                group.append(self.pop())
            group.reverse()
            lists.append(group)
            mark = self.pop('mark')
            if mark.data == 'y':
                return lists
            if mark.data != '_':
                raise Declined('malformedMangling')

    def pop_retroactive(self):
        while self.top() is not None and self.top().cat == 'retroactive':
            self.pop()

    def pop_any_conformance(self):
        return self.pop('conformance', 'dependent')

    def pop_member(self):
        """(parts after the base, depth) of one member."""
        protocol = self.pop() if self.top() is not None and self.top().cat == 'protocol' else None
        name = self.pop('identifier')
        parts = ('.', protocol, '.', name) if protocol else ('.', name)
        return parts, 1 + max(name.depth, protocol.depth if protocol else 0)

    def member(self, base, members):
        for parts, _ in members:
            base = Node('type', (base, *parts))
        return base

    def generic(self, param):
        if param is None:
            return Node('type', ('Self',))
        depth, index = param
        if self.shape is None:
            return Node('type', (parameter_name(depth, index),), data=('param', depth, index))
        count, arguments = self.shape
        if depth or index >= count:
            raise Declined('existentialShape')
        if arguments is None:
            return Node('type', (parameter_name(depth, index),))
        value = arguments[index]
        return Node('type', (value,), value.simple, value.proto,
                    data='tuple' if value.data == 'tuple' else None)

    # Operators
    def run(self, want='type') -> Node:
        self.execute()
        if want == 'entityProtocol':
            # A standard protocol, or a name and a context that no operator has joined.
            if self.top() is not None and self.top().cat == 'protocol' and self.code not in STANDARD_PROTOCOL_CODES:
                raise Declined('malformedMangling')
            result = self.pop_protocol()
            if self.stack:
                raise Declined('malformedMangling')
            return result
        if len(self.stack) != 1:
            raise Declined('malformedMangling')
        result = self.stack[0]
        allowed = {'type': ('type', 'nominal'), 'protocol': ('protocol',),
                   'any': ('type', 'nominal', 'protocol')}[want]
        if result.cat not in allowed:
            raise Declined('malformedMangling')
        return result

    def execute(self):
        while self.position < len(self.code):
            self.deepest = 0
            c = self.code[self.position]
            if c == '\0':
                self.position += 1
                self.reference()
                continue
            if '0' <= c <= '9':
                self.identifier()
                continue
            self.position += 1
            if c in 'BHQRXY':
                c += self.take()
            self.operator(c)

    def reference(self):
        found = self.references[self.reference_index]
        self.reference_index += 1
        reason = found.record.get('declined')
        if reason:
            raise Declined('reference:' + reason)
        if found.record.get('kind') == 'accessor':
            raise Declined('accessorReference')
        value = found.value
        # Context and Objective-C protocol references are substitutions; opaque types are not.
        self.push(value, value.cat in ('nominal', 'protocol'))

    def identifier(self):
        pieces = []
        encoded = substituting = False
        if self.take_if('0'):
            if self.take_if('0'):
                encoded = True
            else:
                substituting = True
        while True:
            while substituting and self.peek().isalpha():
                c = self.take()
                if c.isupper():
                    substituting = False
                word = ord(c.lower()) - 97
                if word >= len(self.words):
                    raise Declined('malformedMangling')
                pieces.append(self.words[word])
            if self.take_if('0'):
                break
            count = self.natural()
            if encoded:
                self.take_if('_')
            run = self.code[self.position:self.position + count]
            if not count or len(run) != count or '\0' in run:
                raise Declined('malformedMangling')
            self.position += count
            if encoded:
                pieces.append(punycode(run))
            else:
                pieces.append(run)
                self.add_words(run)
            if not substituting:
                break
        node = Node('identifier', tuple(pieces))
        if not node.length:
            raise Declined('malformedMangling')
        self.emit(node, True)

    def add_words(self, run):
        start = None
        for i in range(len(run) + 1):
            if len(self.words) >= 26:
                return
            c = run[i] if i < len(run) else ''
            if start is not None and (c in ('', '_') or ('A' <= c <= 'Z' and not 'A' <= run[i - 1] <= 'Z')):
                if i - start >= 2:
                    self.words.append(run[start:i])
                start = None
            if start is None and c and c != '_' and not '0' <= c <= '9':
                start = i

    def substitution(self):
        count = None
        while True:
            c = self.take()
            if 'a' <= c <= 'z' or 'A' <= c <= 'Z':
                entry = ord(c.lower()) - 97
                copies = 1 if count is None else max(count, 1)
                if copies > COPY_LIMIT or entry >= len(self.substitutions):
                    raise Declined('malformedMangling')
                if self.work:
                    self.work(copies - 1)
                for _ in range(copies):
                    self.push(self.substitutions[entry])
                if c.isupper():
                    return
                count = None
            elif c == '_':
                entry = 26 if count is None else count + 27
                if entry >= len(self.substitutions):
                    raise Declined('malformedMangling')
                self.push(self.substitutions[entry])
                return
            elif '0' <= c <= '9' and count is None:
                self.position -= 1
                count = self.natural()
            else:
                raise Declined('malformedMangling')

    def standard(self):
        if self.take_if('o'):
            return self.emit(Node('module', ('__C',)))
        if self.take_if('C'):
            return self.emit(Node('module', ('__C_Synthesized',)))
        if self.take_if('g'):
            value = self.pop_type()
            optional = level_name(root_name(('Swift',)), Node('identifier', ('Optional',)), True, (value,))
            return self.emit(optional, True)
        copies = 1
        if '0' <= self.peek() <= '9':
            copies = max(self.natural(), 1)
            if copies > COPY_LIMIT:
                raise Declined('malformedMangling')
        types, protocols = STANDARD_TYPES, STANDARD_PROTOCOLS
        if self.take_if('c'):
            types, protocols = CONCURRENCY_TYPES, CONCURRENCY_PROTOCOLS
        c = self.take()
        name = types.get(c) or protocols.get(c)
        if name is None:
            raise Declined('malformedMangling')
        cat = 'nominal' if c in types else 'protocol'
        node = level_name(root_name(('Swift',)), Node('identifier', (name,)), c in types, cat=cat)
        if self.work:
            self.work(copies - 1)
        for _ in range(copies):
            self.push(node)

    def function(self, operator):
        sending = self.pop_mark('YT')
        isolation = self.pop_mark('YA', 'YC', 'Yc')
        throws = self.pop_mark('K', 'YK')
        sendable = self.pop_mark('Yb')
        asynchronous = self.pop_mark('Ya')

        def side():
            return None if self.pop_mark('y') else self.pop_type()
        parameters = side()
        result = side()
        parts = [FUNCTIONS[operator]]
        if isolation:
            parts.extend(isolation.parts)
        if sendable:
            parts.extend(sendable.parts)
        if parameters is None:
            parts.append('()')
        elif parameters.data == 'tuple':
            parts.append(parameters)
        else:
            parts.extend(('(', parameters, ')'))
        if asynchronous:
            parts.extend(asynchronous.parts)
        if throws:
            parts.extend(throws.parts)
        parts.append(' -> ')
        if sending:
            parts.extend(sending.parts)
        parts.append('()' if result is None else result)
        self.emit(Node('type', tuple(parts), simple=False))

    def tuple_element(self):
        variadic = self.pop_mark('d')
        label = self.pop() if self.top() is not None and self.top().cat == 'identifier' else None
        value = self.pop_type()
        if not label and not variadic:
            return value
        parts = (label, ': ', value) if label else (value,)
        return Node('element', (*parts, '...') if variadic else parts)

    def builtin(self, operator):
        kind = operator[1]
        if kind in BUILTINS:
            return self.emit(Node('type', ('Builtin.', BUILTINS[kind]), data=('builtin', (BUILTINS[kind],))))
        if kind in 'fiv':
            size = self.natural()
            if not self.take_if('_'):
                raise Declined('malformedMangling')
            if kind == 'v':
                element = self.pop_type()
                if not isinstance(element.data, tuple) or element.data[0] != 'builtin':
                    raise Declined('malformedMangling')
                name = ('Vec', str(size), 'x', *element.data[1])
            else:
                name = ('FPIEEE' if kind == 'f' else 'Int', str(size))
            if not 1 <= size <= 4096:
                raise Declined('malformedMangling')
            return self.emit(Node('type', ('Builtin.', *name), data=('builtin', name)))
        if kind == 'V':
            element = self.pop_type()
            count = self.pop_type()
            return self.emit(Node('type', ('Builtin.FixedArray<', count, ', ', element, '>')))
        raise Declined('unsupportedOperator:' + operator)

    def requirement(self, subject_parts, value):
        self.emit(Node('requirement', (*subject_parts, ' == ', value)))

    def operator(self, op):
        if op == 'L':
            if not self.take_if('L'):
                raise Declined('unsupportedOperator:L')
            discriminator = self.pop('identifier')
            name = self.pop('identifier')
            node = Node('private', name.parts)
            self.discriminators[node] = discriminator
            self.emit(node)
        elif op == 's':
            self.emit(Node('module', ('Swift',)))
        elif op == 'S':
            self.standard()
        elif op == 'A':
            self.substitution()
        elif op in ('C', 'O', 'V', 'a', 'P'):
            name = self.pop_name()
            context = self.pop_context()
            cat = 'protocol' if op == 'P' else 'nominal'
            node = level_name(context, name, op != 'P', cat=cat)
            if name in self.discriminators:
                self.discriminators[node] = self.discriminators[name]
            self.emit(node, True)
        elif op == 'E':
            module = self.pop('identifier', 'module')
            inner = self.pop('nominal')
            if inner.has_args:
                raise Declined('malformedMangling')
            self.emit(Node('extension', data=extension_name(inner, module)))
        elif op == 'G':
            self.pop_retroactive()
            lists = self.pop_argument_lists()
            nominal = self.pop('nominal')
            if nominal.has_args:
                raise Declined('malformedMangling')
            self.emit(apply_arguments(nominal, lists), True)
        elif op == 'x':
            self.emit(self.generic((0, 0)))
        elif op == 'q':
            self.emit(self.generic(self.param()))
        elif op in ('Qz', 'Qy', 'Qx'):
            param = self.param() if op == 'Qy' else (0, 0)
            member = self.pop_member()
            base = self.pop_type() if op == 'Qx' else self.generic(param)
            self.emit(self.member(base, [member]), True)
        elif op in ('QZ', 'QY', 'QX'):
            param = self.param() if op == 'QY' else (0, 0)
            members = self.pop_elements(self.pop_member)
            base = self.pop_type() if op == 'QX' else self.generic(param)
            self.emit(self.member(base, members), True)
        elif op == 't':
            elements = self.pop_list(self.tuple_element)
            self.emit(Node('type', ('(', *joined(elements), ')'), data='tuple'))
        elif op == 'QP':
            types = self.pop_list(self.pop_type)
            self.emit(Node('type', ('Pack{', *joined(types), '}')))
        elif op == 'Qp':
            self.pop_type()
            pattern = self.pop_type()
            self.emit(Node('type', ('repeat ', pattern), simple=False))
        elif op == '$':
            negative = self.take_if('n')
            value = self.index()
            self.emit(Node('type', (('-' if negative and value else '') + str(value),)))
        elif op[0] == 'B':
            self.builtin(op)
        elif op in ('p', 'Xl', 'Xc'):
            superclass = self.pop_type() if op == 'Xc' else None
            protocols = self.pop_list(lambda: self.pop_protocol())
            if op == 'Xc' and not protocols:
                raise Declined('malformedMangling')
            names = list(protocols)
            if op == 'Xl':
                names.append('Swift.AnyObject')
            elif op == 'Xc':
                names.insert(0, superclass)
            simple = len(protocols) <= 1 if op == 'p' else op == 'Xl' and not protocols
            self.emit(Node('type', tuple(joined(names, ' & ')) or ('Any',), simple, True))
        elif op == 'XP':
            requirements = self.pop_elements(lambda: self.pop('requirement'))
            base = self.pop_type()
            self.emit(Node('type', ('any ', base, '<', *joined(requirements), '>'), simple=False,
                           data='constrained'))
        elif op == 'Xj':
            self.shape_arguments()
        elif op == 'm':
            value = self.pop_type()
            shown = (value,) if value.simple else ('(', value, ')')
            self.emit(Node('type', (*shown, '.Protocol' if value.proto else '.Type')))
        elif op == 'Xp':
            value = self.pop_type()
            # A shape takes one metatype of a constrained existential, and no metatype of that.
            data = 'constrainedMetatype' if value.data == 'constrained' else None
            self.emit(Node('type', (value, '.Type'), proto=True, data=data))
        elif op in ('Rs', 'Rt', 'RT'):
            self.requirement_on_parameter(op)
        elif op == 'RS':
            subject = self.pop_type()
            value = self.pop_type()
            self.requirement((subject,), value)
        elif op == 'Ri':
            which = self.index()
            param = self.param()
            subject = self.generic(param)
            if which > 1:
                raise Declined('invertedProtocols')
            name = ('Copyable', 'Escapable')[which]
            self.emit(Node('requirement', (subject, ': ~Swift.' + name)))
        elif op in ('Ya', 'Yb', 'K', 'YA', 'YC', 'YT'):
            self.emit(Node('mark', (MARKS[op],), data=op))
        elif op == 'YK':
            value = self.pop_type()
            self.emit(Node('mark', (' throws(', value, ')'), data=op))
        elif op == 'Yc':
            value = self.pop_type()
            self.emit(Node('mark', ('@', value, ' '), data=op))
        elif op in FUNCTIONS:
            self.function(op)
        elif op in MODIFIERS:
            value = self.pop_type()
            self.emit(Node('type', (MODIFIERS[op], value), simple=False))
        elif op == 'Qo':
            number = self.index()
            self.pop_retroactive()
            lists = self.pop_argument_lists()
            opaque = self.pop('opaque')
            parts = [opaque, '.', str(number)]
            arguments = [a for group in reversed(lists) for a in group]
            if arguments:
                parts.extend(('<', *joined(arguments), '>'))
            self.emit(Node('type', tuple(parts), simple=False), True)
        elif op in ('y', '_', 'd'):
            self.emit(Node('mark', data=op))
        elif op in ('HP', 'Hp'):
            self.pop_protocol()
            self.emit(Node('reference'))
        elif op == 'HC':
            self.pop_list(self.pop_any_conformance)
            if self.top() is not None and self.top().cat == 'reference':
                self.pop()
            else:
                self.pop('identifier', 'module')
                self.pop_protocol()
            self.pop_type()
            self.emit(Node('conformance'))
        elif op == 'HX':
            self.pop_list(self.pop_any_conformance)
            self.emit(Node('conformance'))
        elif op in ('HD', 'HI', 'HA'):
            number = self.index()
            self.pop_protocol()
            if op != 'HI':
                self.pop_type()
            if op != 'HD':
                self.pop('dependent')
            if not number:
                raise Declined('malformedMangling')
            self.emit(Node('dependent'))
        elif op == 'HO':
            self.pop_type()
            self.pop('dependent')
            self.emit(Node('conformance'))
        elif op == 'g':
            self.index()
            self.pop_any_conformance()
            self.emit(Node('retroactive'))
        else:
            raise Declined('unsupportedOperator:' + op)

    def requirement_on_parameter(self, op):
        param = self.param()
        if op == 'Rs':
            value = self.pop_type()
            return self.requirement((self.generic(param),), value)
        if op == 'Rt':
            members = [self.pop_member()]
        else:
            members = self.pop_elements(self.pop_member)
        value = self.pop_type()
        subject = self.member(self.generic(param), members)
        subject.depth = max(depth for _, depth in members)
        self.substitutions.append(subject)
        self.requirement((subject,), value)

    def shape_arguments(self):
        before = self.deepest
        self.pop_retroactive()
        arguments = []
        while self.top() is not None and self.top().is_type():
            arguments.append(self.pop())
        arguments.reverse()
        below = max(before, self.deepest)
        shape = self.pop('shape').data
        if len(arguments) != shape.count:
            raise Declined('existentialShape')
        value = Machine(shape.code, work=self.work, shape=(shape.count, arguments)).run()
        self.push(self.made(value, shape.depth + below))


class Reference:
    """One resolved reference: its record in the document and what it stands for."""

    def __init__(self, record, value=None):
        self.record, self.value = record, value


class Shape:
    def __init__(self, code, count, depth):
        self.code, self.count, self.depth = code, count, depth


class Walk:
    """§6: a context with all of its parents. contexts is innermost first."""

    def __init__(self, kind, flags, chain, module, private, contexts, imported):
        self.kind, self.flags, self.chain, self.module = kind, flags, chain, module
        self.private, self.contexts, self.imported = private, contexts, imported


CONTEXT_KINDS = {0: ('module', 12), 1: ('extension', 12), 2: ('anonymous', 8), 3: ('protocol', 24),
                 4: ('opaqueType', 8), 16: ('class', 44), 17: ('struct', 28), 18: ('enum', 28)}
NOMINAL = ('class', 'struct', 'enum')
SUFFIXES = (('MXM', 'module'), ('MXE', 'extension'), ('MXX', 'anonymous'), ('Mn', 'nominal'),
            ('Mp', 'protocol'), ('MQ', 'opaqueType'))
REQUIREMENT_KINDS = {0: 'conformance', 1: 'sameType', 2: 'superclass', 3: 'sameConformance',
                     4: 'sameShape', 5: 'invertedProtocols', 31: 'layout'}
PROTOCOL_REQUIREMENTS = ('baseProtocol', 'method', 'init', 'getter', 'setter', 'readCoroutine',
                         'modifyCoroutine', 'associatedType', 'associatedConformance')
INVERTIBLE = ('Copyable', 'Escapable')


class Generic:
    """§7.1: the extent of a generic context."""

    def __init__(self, parameters, requirements, count, conditional, end):
        self.parameters, self.requirements, self.count = parameters, requirements, count
        self.conditional, self.end = conditional, end


class Reader:
    def __init__(self, data: bytes, pointers=1):
        self.image = Image(data)
        self.pointers = pointers  # the version of the pointer model
        opcodes = pointers == 2 and not self.image.fixup_commands
        self.fixups = (OpcodeFixups if opcodes else Fixups)(self.image)
        self.worked = 0
        self.items = self.strings = self.refs_read = 0
        self.refs_declined: dict[str, int] = {}
        self.lengths: dict[str, int] = {}
        self.cache: dict = {}
        self.context_parts: dict = {}  # what §6.3 states of each context walked

    def work(self, amount):
        self.worked += amount
        if self.worked > WORK_LIMIT:
            raise Refusal('workLimit')

    def cached(self, key, make):
        """The result or the declined reason of a part that depends only on its key."""
        found = self.cache.get(key)
        if found is None:
            try:
                found = (True, make())
            except Declined as error:
                found = (False, error.reason)
            self.cache[key] = found
        if not found[0]:
            raise Declined(found[1])
        return found[1]

    def text(self, node: Node) -> str:
        if node.cached is None:
            self.work(min(node.length, TEXT_LIMIT))
        return node.text()

    # §3.1 Limits
    def add_items(self, count):
        self.items += count
        if self.items > ITEM_LIMIT:
            raise Refusal('documentLimit')

    def reserve(self, count):
        if self.items + count > ITEM_LIMIT:
            raise Refusal('documentLimit')

    def account(self, value):
        """Count the items, strings and typeRefs of a part of the document."""
        stack = [value]
        while stack:
            value = stack.pop()
            if isinstance(value, str):
                length = self.lengths.get(value)
                if length is None:
                    length = self.lengths[value] = utf8_length(value)
                self.strings += length
                if self.strings > STRING_LIMIT:
                    raise Refusal('documentLimit')
            elif isinstance(value, dict):
                if isinstance(value, TypeRef):
                    if 'text' in value:
                        self.refs_read += 1
                    else:
                        reason = value['declined']
                        self.refs_declined[reason] = self.refs_declined.get(reason, 0) + 1
                stack.extend(value.values())
            elif isinstance(value, list):
                self.add_items(len(value))
                stack.extend(value)

    # §5 Text
    def c_string(self, address: int) -> str:
        return self.cached(('string', address), lambda: self._c_string(address))

    def _c_string(self, address):
        image = self.image
        segment = image.segment_of(address, 1)
        if segment is None:
            raise Declined('unmappedAddress')
        start = segment.offset + address - segment.address
        limit = min(start + C_STRING_LIMIT + 1, segment.offset + segment.mapped)
        end = image.data.find(b'\0', start, limit)
        self.work((end if end >= 0 else limit) - start + 1)
        if end < 0:
            raise Declined('invalidText')
        try:
            return image.data[start:end].decode('utf-8')
        except UnicodeDecodeError:
            raise Declined('invalidText') from None

    def scan(self, address: int):
        """A mangled name as (code, [(control byte, address of the word)])."""
        return self.cached(('scan', address), lambda: self._scan(address))

    def _scan(self, address):
        image = self.image
        code, references = [], []
        segment, at = None, address
        while True:
            if segment is None or not segment.address <= at < segment.address + segment.mapped:
                segment = image.segment_of(at, 1)
                if segment is None:
                    raise Declined('unmappedAddress')
            byte = image.data[segment.offset + at - segment.address]
            if not byte:
                self.work(at - address + 1)
                return ''.join(code), references
            if at - address >= MANGLED_LIMIT:
                raise Declined('mangledNameLimit')
            if 0x21 <= byte <= 0x7E:
                code.append(chr(byte))
                at += 1
            elif byte <= 0x17:
                if at + 5 - address > MANGLED_LIMIT:
                    raise Declined('mangledNameLimit')
                image.require(at + 1, 4)
                code.append('\0')
                references.append((byte, at + 1))
                at += 5
            elif byte <= 0x1F:
                raise Declined('absoluteSymbolicReference')
            elif byte == 0xFF:
                at += 1
            else:
                raise Declined('invalidMangledByte')

    def type_ref(self, address, level=0, want='type'):
        """(typeRef, value node or None) for the mangled name at an address; None is null."""
        if address is None:
            return TypeRef(declined='nullReference'), None
        key = ('typeRef', address, level, want)
        found = self.cache.get(key)
        if found is None:
            found = self.cache[key] = self._type_ref(address, level, want)
        return found

    def _type_ref(self, address, level, want):
        try:
            code, positions = self.scan(address)
        except Declined as error:
            return TypeRef(declined=error.reason), None
        references = [self.reference(byte, at, level) for byte, at in positions]
        record = TypeRef(compact({'mangled': code.replace('\0', '_____'),
                                  'references': [r.record for r in references]}))
        node = None
        try:
            node = Machine(code, references, self.work).run(want)
        except Declined as error:
            record['declined'] = error.reason
        return record, node

    def named(self, record, node):
        """Add the text to a typeRef, which some callers need only as a value."""
        if node is not None and 'text' not in record and 'declined' not in record:
            try:
                record['text'] = self.text(node)
            except Declined as error:
                record['declined'] = error.reason
        return record

    def written(self, address, level=0, want='type'):
        record, node = self.type_ref(address, level, want)
        return self.named(record, node), node

    # §6 Contexts
    def walk(self, address: int, level: int) -> Walk:
        return self.cached(('walk', address, level), lambda: self._walk(address, level))

    def context_flags(self, address):
        self.image.record(address, 8)
        return self.image.u32(address)

    def _walk(self, address, level):
        image = self.image
        entries = []  # (kind, flags, address, name, extension parts)
        parents = []  # the resolved parent of each entry; None for a module
        base = None
        while True:
            if len(entries) == CONTEXT_LIMIT:
                raise Declined('contextChain')
            flags = self.context_flags(address)
            number = flags & 31
            if number not in CONTEXT_KINDS:
                raise Declined('contextKind:%d' % number)
            kind, size = CONTEXT_KINDS[number]
            if flags & 0xFF00 or (kind in ('module', 'protocol') and flags & 0xA0):
                raise Declined('contextFlags')
            image.require(address, size)
            self.work(size)
            name = extension = None
            if kind in ('module', 'protocol') or kind in NOMINAL:
                name = self.context_name(address, kind, flags)
            if kind == 'extension':
                extension = self.extension(address, flags, level)
            parent = address + 4
            word = image.i32(parent)
            target = None
            if kind == 'module':
                if word:
                    raise Declined('contextChain')
            elif not word:
                raise Declined('contextChain')
            elif word & 1:
                target = self.fixups.resolve(parent + (word & ~1))
            else:
                target = ('local', parent + word)
            if kind == 'extension':
                if target[0] == 'import':
                    if not (target[1].startswith('$s') and target[1].endswith('MXM')):
                        raise Declined('contextChain')
                elif target[1] % 4 or not image.mapped(target[1], 8) or image.u32(target[1]) & 31:
                    raise Declined('contextChain')
            entries.append((kind, flags, address, name, extension))
            parents.append(target)
            if kind == 'module':
                break
            if target[0] == 'import':
                base = self.symbol(target[1])
                if base is None:
                    raise Declined('importedSymbolKind')
                break
            address = target[1]

        contexts = []
        private = False
        imported = None
        if base is None:
            chain = root_name((entries[-1][3],))
            module = entries[-1][3]
            inner = entries[:-1]
        else:
            suffix, chain, module = base
            private = suffix == 'anonymous'
            imported = suffix
            inner = entries
        for kind, flags, at, name, extension in reversed(inner):
            counts = None
            if kind == 'extension':
                value, counts = extension
                chain = extension_name(value, chain, value.cat)
            elif kind == 'anonymous':
                private = True
            elif kind == 'opaqueType':
                chain = root_name(('<<opaque return type in ', chain, '>>'))
            elif kind != 'module':
                chain = level_name(chain, Node('identifier', (name,)), kind != 'protocol',
                                   cat='protocol' if kind == 'protocol' else 'nominal')
            contexts.insert(0, (kind, flags, at, counts))
        if chain.length > TEXT_LIMIT:
            raise Declined('textLimit')
        for (kind, flags, at, name, extension), target in zip(entries, parents):
            self.context_parts[at] = (kind, flags, name, target, extension)
        return Walk(entries[0][0], entries[0][1], chain, module, private, contexts, imported)

    def context_name(self, address, kind, flags):
        at = self.image.direct(address + 8)
        if at is None:
            raise Declined('nullReference')
        name = self.c_string(at)
        if not name:
            raise Declined('emptyName')
        # §6.1 Imported names of types
        if kind not in NOMINAL or not flags & (4 << 16):
            return name
        related = None
        own = name
        tagged = 0
        while True:
            at += len(name.encode('utf-8')) + 1
            name = self.c_string(at)
            if not name:
                break
            tagged += 1
            if tagged > 16:
                raise Declined('invalidText')
            if name[0] == 'N':
                own = name[1:]
            elif name[0] == 'R':
                related = name[1:]
        if not own:
            raise Declined('emptyName')
        return own if related is None else "related decl '%s' for %s" % (related, own)

    def extension(self, address, flags, level):
        """§6.2: (the chain of the extended type, its argument counts or 'x')."""
        if level >= EXTENSION_LEVEL_LIMIT:
            raise Declined('contextChain')
        generic = None
        if flags & 0x80:
            try:
                generic = self.generic_context(address + 12)
            except Declined:
                raise Declined('extendedType') from None
        _, node = self.type_ref(self.image.direct(address + 8), level + 1)
        if node is not None and node.cat == 'nominal':
            return without_arguments(node), argument_counts(node)
        if node is None or node.data != ('param', 0, 0) or generic is None:
            raise Declined('extendedType')
        found = []
        for at in generic.requirements:
            word = self.image.u32(at)
            if word & ~0x1BF or word & 31:
                continue
            subject = self.image.direct(at + 4)
            if subject is None:
                continue
            try:
                code, _ = self.scan(subject)
            except Declined:
                continue
            if code == 'x':
                found.append(at)
        if len(found) != 1:
            raise Declined('extendedType')
        flags_word = self.image.u32(found[0])
        pointer = found[0] + 8
        value = self.image.i32(pointer)
        if not value or value & 2 or flags_word & 31:
            raise Declined('extendedType')
        reference = self.indirectable_reference(pointer, value & ~3 | value & 1, level + 1, ('protocol',))
        if reference.value is None:
            raise Declined('extendedType')
        return reference.value, 'x'

    # §8.6 Imported names
    def symbol(self, symbol: str):
        """(context kind, chain, module or None) of a symbol, or None for another symbol."""
        key = ('symbol', symbol)
        if key not in self.cache:
            self.cache[key] = self._symbol(symbol)
        return self.cache[key]

    def _symbol(self, symbol):
        if not symbol.startswith('$s'):
            return None
        for suffix, kind in SUFFIXES:
            if symbol.endswith(suffix) and len(symbol) >= 2 + len(suffix):
                break
        else:
            return None
        entity = symbol[2:-len(suffix)]
        if suffix == 'MQ':
            return kind, root_name(('<<opaque return type of ', symbol, '>>'), 'opaque'), None
        chain = None
        if suffix in ('Mn', 'Mp', 'MXM') and entity.isascii() and '\0' not in entity \
                and not entity.startswith('$s'):
            self.work(len(entity))
            try:
                machine = Machine(entity, work=self.work)
                if suffix == 'MXM':
                    machine.execute()
                    if len(machine.stack) == 1 and machine.stack[0].cat == 'identifier' \
                            and entity[:1].isdigit():
                        chain = root_name((machine.stack[0],))
                elif suffix == 'Mp':
                    chain = machine.run('entityProtocol')
                else:
                    node = machine.run('type')
                    if node.cat == 'nominal' and not node.has_args:
                        chain = node
                if chain is not None:
                    chain.text()
            except Declined:
                chain = None
        if chain is None:
            cat = 'protocol' if suffix == 'Mp' else 'nominal'
            return kind, root_name(('«', symbol, '»'), cat, True), None
        if suffix == 'MXM':
            return kind, chain, chain.text()
        links, base = chain_of(chain)
        module = next((link.data[2] for link in links if link.data[0] == 'ext'), None)
        if module is None:
            module = base
        return kind, chain, module.text() if not base.data[3] else None

    # §8.2 References
    def reference(self, byte: int, at: int, level: int) -> Reference:
        key = ('reference', byte, at, level)
        found = self.cache.get(key)
        if found is None:
            found = self.cache[key] = self._reference(byte, at, level)
        return found

    def _reference(self, byte, at, level):
        value = self.image.i32(at)
        if byte not in (1, 2, 9, 10, 11, 12):
            reason = 'nullReference' if not value else 'symbolicReference:%d' % byte
            return Reference({'declined': reason})
        if not value:
            return Reference({'declined': 'nullReference'})
        target = at + value
        everything = ('class', 'struct', 'enum', 'protocol', 'opaqueType')
        if byte == 1:
            return self.context_reference('direct', ('local', target), level, everything)
        if byte == 2:
            try:
                resolved = self.fixups.resolve(target)
            except Declined as error:
                return Reference({'form': 'indirect', 'declined': error.reason})
            return self.context_reference('indirect', resolved, level, everything)
        if byte == 9:
            record = {'form': 'direct', 'kind': 'accessor'}
            if self.image.mapped(target, 1):
                record['address'] = hexadecimal(target)
            else:
                record['declined'] = 'unmappedAddress'
            return Reference(record)
        if byte == 12:
            return self.objc_protocol(target)
        return self.existential_shape(byte, target)

    def context_reference(self, form, target, level, allowed) -> Reference:
        record = {'form': form}
        chain = None
        if target[0] == 'import':
            symbol = target[1]
            record['symbol'] = symbol
            found = self.symbol(symbol)
            if found is None:
                record['declined'] = 'importedSymbolKind'
            else:
                record['kind'] = found[0]
                wanted = 'nominal' if found[0] == 'nominal' else found[0]
                if wanted not in allowed and not (wanted == 'nominal' and 'class' in allowed):
                    record['declined'] = 'importedSymbolKind'
                else:
                    try:
                        record['name'] = self.text(found[1])
                        chain = found[1]
                    except Declined as error:
                        record['declined'] = error.reason
        else:
            address = target[1]
            if 0 <= address < U64_END and not address % 4 and self.image.mapped(address, 8):
                record['address'] = hexadecimal(address)
                number = self.image.u32(address) & 31
                if number in CONTEXT_KINDS:
                    record['kind'] = CONTEXT_KINDS[number][0]
            try:
                walk = self.walk(address, level)
                if walk.kind not in allowed:
                    raise Declined('contextKind:%d' % (self.image.u32(address) & 31))
                record['name'] = self.text(walk.chain)
                chain = walk.chain
            except Declined as error:
                record['declined'] = error.reason
        if chain is not None and record.get('kind') == 'opaqueType':
            chain = Node('opaque', (chain,))
        return Reference(record, chain)

    def objc_protocol(self, target):
        record = {'form': 'direct', 'kind': 'objcProtocol'}
        value = None
        try:
            self.image.record(target, 8)
            record['address'] = hexadecimal(target)
            name = self.image.direct(target + 4)
            if name is None:
                raise Declined('objcProtocolReference')
            try:
                code, references = self.scan(name)
                if references:
                    raise Declined('objcProtocolReference')
                machine = Machine(code, work=self.work)
                machine.execute()
                # Exactly one existential of exactly one protocol.
                if not code.endswith('p') or len(machine.stack) != 1:
                    raise Declined('objcProtocolReference')
                node = machine.stack[0]
                if not (node.cat == 'type' and node.proto and len(node.parts) == 1
                        and isinstance(node.parts[0], Node) and node.parts[0].cat == 'protocol'):
                    raise Declined('objcProtocolReference')
                value = node.parts[0]
                value.depth = 1
                record['name'] = self.text(value)
            except Declined as error:
                value = None
                raise Declined(error.reason if error.reason == 'textLimit' else 'objcProtocolReference')
        except Declined as error:
            record['declined'] = error.reason
        return Reference(record, value)

    def existential_shape(self, byte, target):
        record = {'form': 'direct', 'kind': 'existentialShape'}
        value = None
        image = self.image
        try:
            try:
                image.record(target, 12)
                record['address'] = hexadecimal(target)
            except Declined:
                if byte == 11:
                    raise
            if byte == 10:
                raise Declined('existentialShape')
            flags = image.u32(target + 4)
            image.require(target + 12, 16 if flags & 0x100 else 8)
            if flags & 0xFF > 2 or flags & ~0x1BFF:
                raise Declined('existentialShape')
            count = image.u16(target + 20) if flags & 0x100 else 0
            name = image.direct(target + 8)
            if name is None:
                raise Declined('existentialShape')
            try:
                code, references = self.scan(name)
                if references:
                    raise Declined('existentialShape')
                node = Machine(code, work=self.work, shape=(count, None)).run()
                if node.data not in ('constrained', 'constrainedMetatype'):
                    raise Declined('existentialShape')
            except Declined as error:
                raise Declined('existentialShape') from error
            record['name'] = self.text(node)
            value = Node('shape', data=Shape(code, count, node.depth))
        except Declined as error:
            record['declined'] = error.reason
        return Reference(record, value)

    def indirectable_reference(self, address, offset, level, allowed) -> Reference:
        """A context reference in an indirectable pointer whose offset is already stripped."""
        key = ('indirectable', address, offset, level, allowed)
        found = self.cache.get(key)
        if found is None:
            if offset & 1:
                try:
                    target = self.fixups.resolve(address + (offset & ~1))
                except Declined as error:
                    found = Reference({'form': 'indirect', 'declined': error.reason})
                else:
                    found = self.context_reference('indirect', target, level, allowed)
            else:
                found = self.context_reference('direct', ('local', address + offset), level, allowed)
            self.cache[key] = found
        return found

    # §6.3 The context table
    def context_table(self, lists):
        wanted = [int(entry['address'], 16) for key in ('types', 'protocols') for entry in lists[key]]
        stack = [lists[key] for key in lists]
        kinds = {name for name, _ in CONTEXT_KINDS.values()}
        while stack:
            value = stack.pop()
            if isinstance(value, list):
                stack.extend(value)
            elif isinstance(value, dict):
                if 'form' in value and 'name' in value and 'address' in value and value.get('kind') in kinds:
                    wanted.append(int(value['address'], 16))
                stack.extend(value.values())
        rows = {}
        self.added, self.addition_texts = 0, {}
        for address in wanted:
            path = []
            while address is not None and address not in rows and address not in path:
                path.append(address)
                target = self.context_parts[address][3]
                address = target[1] if target is not None and target[0] == 'local' else None
            for at in reversed(path):
                rows[at] = self.context_row(at, rows)
        return [rows[address][0] for address in sorted(rows)]

    def spend(self, amount):
        self.added += amount
        if self.added > ADDITION_WORK:
            raise OverBudget()

    def requirement_text(self, address):
        """The text of a requirement of an extension, or None; each address is read and paid for once."""
        if address not in self.addition_texts:
            self.spend(12)
            try:
                text = self.requirement(address).get('text')
            except Declined:
                text = None
            if text is not None:
                self.spend(len(text.encode()))
            self.addition_texts[address] = text
        return self.addition_texts[address]

    def context_row(self, address, rows):
        """(the row, the parameter count around what it holds or None when it is not known, whether a generic
        anonymous context stands between that count and here)."""
        kind, flags, name, target, extension = self.context_parts[address]
        self.spend(64)
        row = {'address': hexadecimal(address), 'kind': kind, 'flags': flags}
        if name is not None:
            row['name'] = name
        total, scoped = 0, False
        if target is not None and target[0] == 'local':
            row['parent'] = hexadecimal(target[1])
            total, scoped = rows[target[1]][1:]
        elif target is not None:
            row['parentSymbol'] = target[1]
            if not target[1].endswith('MXM'):
                total = None
        if kind == 'anonymous':
            # Its header counts the signature of what it stands for, which is no level of its own.
            scoped = scoped or bool(flags & 0x80)
        else:
            if flags & 0x80 and (kind in NOMINAL or kind == 'extension'):
                header = address + CONTEXT_KINDS[flags & 31][1] + (8 if kind in NOMINAL else 0)
                try:
                    if total is None:
                        raise Declined('outerCount')
                    self.image.require(header, 8)
                    count = self.image.u16(header)
                    if count < total:
                        raise Declined('genericParameter')
                    if count > total and scoped:
                        row['parametersReason'], row['scopeParameters'] = 'anonymousScope', count - total
                    else:
                        row['parameters'] = count - total
                    total = count
                except Declined as error:
                    row['parametersReason'] = error.reason
                    total = None
            scoped = False
        if kind == 'extension':
            value, counts = extension
            row['extends'] = self.text(value)
            if counts == 'x':
                row['protocolExtension'] = True
            if flags & 0x80:
                # §6.2 has read this generic context, so it is there.
                texts = [self.requirement_text(at) for at in self.generic_context(address + 12).requirements]
                if texts:
                    row['requirements'] = len(texts)
                    if None not in texts:
                        row['constraints'] = texts
        if kind == 'anonymous':
            row.update(self.private_name(address, flags))
        elif target is not None and target[0] == 'import' and target[1].endswith('MXX'):
            row['discriminatorReason'] = 'importedContext'
        return row, total, scoped

    def private_name(self, address, flags):
        """§6.4: the mangled name of an anonymous context, and the discriminator it holds."""
        if not flags & 0x10000:
            return {'discriminatorReason': 'noMangledName'}
        found = {}
        try:
            position = address + 8
            if flags & 0x80:
                position = align4(self.generic_context(position).end)
            name = self.image.direct(position)
            if name is None:
                raise Declined('nullReference')
            code, references = self.scan(name)
            if references:
                raise Declined('symbolicReference')
            self.spend(len(code.encode()))
            found['mangledName'] = code
            machine = Machine(code, work=self.work)
            try:
                node = machine.run('type')
            except Declined:
                raise Declined('nameNotRead') from None
            discriminator = machine.discriminators.get(node)
            if discriminator is None:
                raise Declined('noPrivateName')
            found['discriminator'] = self.text(discriminator)
        except Declined as error:
            found['discriminatorReason'] = error.reason
        return found

    # §7.1 Generic context
    def generic_context(self, position: int) -> Generic:
        return self.cached(('generic', position), lambda: self._generic_context(position))

    def _generic_context(self, position):
        image = self.image
        image.require(position, 8)
        count, requirements, _, flags = struct.unpack('<4H', image.read(position, 8))
        if flags & ~7:
            raise Declined('genericFlags')
        position += 8
        image.require(position, count)
        self.work(count + 12 * requirements)
        parameters = []
        for byte in image.read(position, count):
            if byte & 0x3F > 2 or byte & 0x40:
                raise Declined('genericParameter')
            parameters.append(byte)
        position = align4(position + count)
        image.require(position, 12 * requirements)
        entries = [position + 12 * i for i in range(requirements)]
        position += 12 * requirements
        if flags & 1:
            position += 4 + 8 * image.u16(position)
        conditional = []
        if flags & 2:
            protocols = image.u16(position)
            position += 2
            if not protocols or protocols & ~3:
                raise Declined('invertedProtocols')
            last = 0
            for bit, name in enumerate(INVERTIBLE):
                if protocols >> bit & 1:
                    total = image.u16(position)
                    position += 2
                    if total < last:
                        raise Declined('invertedProtocols')
                    last = total
                    conditional.append(name)
            position = align4(position) + 12 * last
        if flags & 4:
            position = align4(position)
            position += 4 + 4 * image.u32(position)
        return Generic(parameters, entries, count, conditional, position)

    # §7.2 Names of parameters
    def parameter_names(self, walk: Walk):
        if walk.imported not in (None, 'module'):
            return None
        depths, total = [], 0
        for kind, flags, address, counts in reversed(walk.contexts):
            if not flags & 0x80 or not (kind in NOMINAL or kind in ('anonymous', 'extension')):
                continue
            size = CONTEXT_KINDS[flags & 31][1]
            header = address + size + (8 if kind in NOMINAL else 0)
            self.image.require(header, 8)
            count = self.image.u16(header)
            if kind == 'extension':
                lists = [count] if counts == 'x' else counts
                if total + sum(lists) != count:
                    raise Declined('genericParameter')
                depths.extend(n for n in lists if n)
                total = count
            elif count > total:
                depths.append(count - total)
                total = count
            elif count < total:
                raise Declined('genericParameter')
        self.work(total)
        return [parameter_name(depth, index) for depth, size in enumerate(depths) for index in range(size)]

    # §7.3 Requirements
    def requirement(self, address: int) -> dict:
        key = ('requirement', address)
        if key not in self.cache:
            self.cache[key] = self._requirement(address)
        return self.cache[key]

    def _requirement(self, address):
        image = self.image
        self.work(12)  # each requirement costs something, read or declined
        flags = image.u32(address)
        if flags & ~0x1BF:
            return {'declined': 'requirementFlags'}
        number = flags & 31
        if number not in REQUIREMENT_KINDS:
            return {'declined': 'requirementKind:%d' % number}
        kind = REQUIREMENT_KINDS[number]
        subject, _ = self.written(image.direct(address + 4))
        entry = {'kind': kind, 'subject': subject, 'pack': bool(flags & 0x20), 'key': bool(flags & 0x80),
                 'value': bool(flags & 0x100)}
        spelled = 'text' in subject  # a requirement has text only when all its parts do
        pointer = address + 8
        text = None
        try:
            if kind == 'sameConformance':
                raise Declined('sameConformance')
            if kind == 'conformance':
                value = image.i32(pointer)
                if value & 2:
                    raise Declined('objcProtocolReference')
                if not value:
                    entry['protocol'] = {'declined': 'nullReference'}
                else:
                    reference = self.indirectable_reference(pointer, value, 0, ('protocol',))
                    entry['protocol'] = reference.record
                    if spelled and reference.value is not None:
                        text = (subject['text'], ': ', reference.record['name'])
            elif kind in ('sameType', 'superclass', 'sameShape'):
                other, _ = self.written(image.direct(pointer))
                entry['type'] = other
                if spelled and 'text' in other:
                    if kind == 'sameShape':
                        text = (subject['text'], '.shape == ', other['text'], '.shape')
                    else:
                        text = (subject['text'], ' == ' if kind == 'sameType' else ': ', other['text'])
            elif kind == 'invertedProtocols':
                index, protocols = struct.unpack('<2H', image.read(pointer, 4))
                if index == 0xFFFF or not protocols or protocols & ~3:
                    raise Declined('invertedProtocols')
                entry['protocols'] = [n for bit, n in enumerate(INVERTIBLE) if protocols >> bit & 1]
                if spelled:  # with both protocols, each gets its own 'S: ...'
                    text = tuple(joined([subject['text'] + ': ~Swift.' + n for n in entry['protocols']]))
            else:
                if image.u32(pointer):
                    raise Declined('layoutKind')
                entry['layout'] = 'AnyObject'
                if spelled:
                    text = (subject['text'], ': AnyObject')
            if text is not None:
                if sum(utf8_length(part) for part in text) > TEXT_LIMIT:
                    raise Declined('textLimit')
                entry['text'] = ''.join(text)
                self.work(len(entry['text']))
        except Declined as error:
            entry['declined'] = error.reason
        return compact(entry)

    def requirements(self, addresses):
        self.reserve(len(addresses))
        return [self.requirement(at) for at in addresses]

    # §7 Types
    def type_entry(self, address: int, walk: Walk, section: str, pointed: set) -> dict:
        image = self.image
        flags, kind = walk.flags, walk.kind
        bits = flags >> 16
        traits, unrecognized = [], 0
        if bits & 3 == 3:
            unrecognized |= 3
        elif bits & 3:
            traits.append('singletonInitialization' if bits & 1 else 'foreignInitialization')
        names = {2: 'importInfo', 3: 'prespecialized' if flags & 0x80 else 'singletonMetadataPointer',
                 4: 'layoutString'}
        if kind == 'class':
            names.update({6: 'defaultOverrideTable', 7: 'actor', 8: 'defaultActor',
                          12: 'negativeImmediateMembers', 13: 'resilientSuperclass',
                          14: 'overrideTable', 15: 'vtable'})
        for bit in range(2, 16):
            if not bits >> bit & 1:
                continue
            if bit in names:
                traits.append(names[bit])
            elif not (kind == 'class' and 9 <= bit <= 11 and bits >> 13 & 1):
                unrecognized |= 1 << bit
        if flags & 0x80:
            traits.append('generic')
        declined = []
        entry = {'address': hexadecimal(address), 'kind': kind, 'name': self.text(walk.chain),
                 'module': walk.module, 'private': walk.private, 'section': section, 'flags': flags,
                 'unrecognizedFlags': unrecognized << 16 or None}
        accessor = image.direct(address + 12)
        if accessor is not None:
            if image.mapped(accessor, 1):
                entry['accessor'] = hexadecimal(accessor)
            else:
                declined.append('accessor:unmappedAddress')
        superclass = None
        if kind == 'class':
            superclass = image.direct(address + 20)
            count = image.u32(address + 36)
            entry['fieldOffsetVector'] = image.u32(address + 40)
        elif kind == 'struct':
            count = image.u32(address + 20)
            entry['fieldOffsetVector'] = image.u32(address + 24)
        else:
            word = image.u32(address + 20)
            entry['payloadCases'] = word & 0xFFFFFF
            if word >> 24:
                entry['payloadSizeOffset'] = word >> 24
            entry['emptyCases'] = image.u32(address + 24)
            count = entry['payloadCases'] + entry['emptyCases']
        if superclass is not None:
            entry['superclass'] = self.written(superclass)[0]

        if unrecognized:
            declined.append('trailing:unrecognizedFlags')
        else:
            position = address + CONTEXT_KINDS[flags & 31][1]
            failed = False
            if flags & 0x80:
                try:
                    generic = self.generic_context(position + 8)
                    entry['generic'] = self.generic_entry(walk, generic)
                    position = generic.end
                except Declined as error:
                    declined.append('generic:' + error.reason)
                    failed = True
            if flags & 0x20 and not failed:
                try:
                    self.after_generic(align4(position), kind, flags, traits)
                except Declined as error:
                    declined.append('trailing:' + error.reason)

        entry['fieldMetadata'] = self.fields_of(address, kind, count, entry, pointed)
        entry['traits'] = sorted(set(traits))
        entry['declined'] = sorted(set(declined))
        return compact(entry, ('address', 'kind', 'name', 'fieldMetadata'))

    def generic_entry(self, walk, generic):
        names = self.parameter_names(walk)
        self.reserve(len(generic.parameters) + len(generic.requirements))
        parameters = []
        for i, byte in enumerate(generic.parameters):
            parameter = {'kind': ('type', 'pack', 'value')[byte & 0x3F]}
            if names is not None:
                parameter['name'] = names[i]
            if byte & 0x80:
                parameter['key'] = True
            parameters.append(parameter)
        return compact({'parameters': parameters,
                        'requirements': self.requirements(generic.requirements),
                        'conditionalProtocols': generic.conditional})

    # §7.4 After the generic context
    def after_generic(self, position, kind, flags, traits):
        if kind == 'class':
            raise Declined('invertedProtocols')
        bits = flags >> 16
        if bits & 2:
            position += 4
        if bits & 1:
            position += 12
        if flags & 0x80 and bits & 8:
            raise Declined('prespecialized')
        value = self.image.u16(position)
        if not value or value & ~3:
            raise Declined('invertedProtocols')
        traits.extend(n for bit, n in enumerate(('noncopyable', 'nonescapable')) if value >> bit & 1)

    # §7.5 Fields
    def fields_of(self, address, kind, count, entry, pointed):
        image = self.image
        try:
            descriptor = image.direct(address + 16)
            if descriptor is None:
                return 'absent'
            pointed.add(descriptor)
            image.record(descriptor, 16)
            field_kind, size, stored = struct.unpack('<HHI', image.read(descriptor + 8, 8))
            if field_kind not in {'struct': (0,), 'class': (1, 7), 'enum': (2, 3)}[kind]:
                raise Declined('fieldKind')
            if size != 12:
                raise Declined('fieldRecordSize')
            if stored != count:
                raise Declined('fieldCount')
            image.require(descriptor + 16, 12 * stored)
        except Declined as error:
            return 'declined:' + error.reason
        entry['fields'] = self.field_list(descriptor + 16, stored, kind == 'enum')
        return 'read'

    def field_list(self, position, count, optional_type):
        self.reserve(count)
        self.work(12 * count)
        return [self.field(position + 12 * i, optional_type) for i in range(count)]

    def field(self, address, optional_type):
        image = self.image
        flags = image.u32(address)
        entry = {'indirect': bool(flags & 1), 'mutable': bool(flags & 2), 'artificial': bool(flags & 4)}
        if flags & ~7:
            entry['declined'] = 'fieldFlags'
        name = image.direct(address + 8)
        if name is not None:
            try:
                entry['name'] = self.c_string(name)
            except Declined as error:
                entry.setdefault('declined', error.reason)
        mangled = image.direct(address + 4)
        if mangled is not None or not optional_type:
            entry['type'] = self.written(mangled)[0]
        return compact(entry)

    # §9 Protocols
    def protocol_entry(self, address: int, walk: Walk) -> dict:
        image = self.image
        bits = walk.flags >> 16
        unrecognized = bits & 0xFF00
        special = bits >> 2 & 0x3F
        if special > 1:
            unrecognized |= bits & 0xFC
        entry = {'address': hexadecimal(address), 'name': self.text(walk.chain), 'module': walk.module,
                 'private': walk.private, 'flags': walk.flags,
                 'unrecognizedFlags': unrecognized << 16 or None, 'classConstrained': not bits & 1,
                 'resilient': bool(bits & 2), 'special': 'error' if special == 1 else None}
        declined = []
        part = 'requirementSignature'
        try:
            if unrecognized:
                raise Declined('unrecognizedFlags')
            signature, count = image.u32(address + 12), image.u32(address + 16)
            position = address + 24
            image.require(position, 12 * signature)
            self.work(12 * signature)
            entry['requirementSignature'] = self.requirements(
                range(position, position + 12 * signature, 12))
            position += 12 * signature
            part = 'requirements'
            image.require(position, 8 * count)
            self.work(8 * count)
            self.reserve(count)
            requirements = [self.protocol_requirement(position + 8 * i, i) for i in range(count)]
            entry['requirements'] = requirements
            part = 'associatedTypes'
            at = image.direct(address + 20)
            names = [] if at is None else self.c_string(at)
            names = names.split(' ') if names else []
            associated = [i for i in range(count) if image.u32(position + 8 * i) & 15 == 7]
            if len(names) != len(associated) or not all(names):
                raise Declined('associatedTypeNames')
            entry['associatedTypes'] = names
            for i, name in zip(associated, names):
                requirements[i]['associatedType'] = name
        except Declined as error:
            declined.append('%s:%s' % (part, error.reason))
        entry['declined'] = declined
        return compact(entry, ('address', 'name'))

    def protocol_requirement(self, address, index):
        image = self.image
        flags = image.u32(address)
        number = flags & 15
        if number >= len(PROTOCOL_REQUIREMENTS):
            return {'index': index, 'declined': 'requirementKind:%d' % number}
        entry = {'index': index, 'kind': PROTOCOL_REQUIREMENTS[number], 'instance': bool(flags & 0x10)}
        unrecognized = flags & 0xFFC0
        if flags & 0x20:
            if number in (1, 2, 3, 4):
                entry['async'] = True
            elif number in (5, 6):
                entry['calleeAllocated'] = True
            else:
                unrecognized |= 0x20
        if unrecognized:
            entry['unrecognizedFlags'] = unrecognized
            entry['declined'] = 'unrecognizedFlags'
        else:
            target = image.direct(address + 4)
            if target is not None:
                if number == 7 and target & 1:
                    entry['defaultType'] = self.written(target & ~1)[0]
                else:
                    if number == 8:
                        target &= ~1
                    if image.mapped(target, 1):
                        entry['default'] = hexadecimal(target)
                    else:
                        entry['declined'] = 'unmappedAddress'
        return compact(entry, ('index',))

    # §10 Conformances
    def conformance_entry(self, address: int) -> dict:
        image = self.image
        flags = image.u32(address + 12)
        unrecognized = flags & 0x00F00007
        traits = [name for bit, name in ((6, 'retroactive'), (7, 'synthesizedNonunique'),
                                         (16, 'resilientWitnesses'), (17, 'genericWitnessTable'),
                                         (18, 'conformanceOfProtocol'), (19, 'globalActorIsolation'))
                  if flags >> bit & 1]
        value = image.i32(address)
        if value:
            protocol = self.indirectable_reference(address, value, 0, ('protocol',)).record
        else:
            protocol = {'declined': 'nullReference'}
        entry = {'address': hexadecimal(address), 'protocol': protocol,
                 'type': self.conforming_reference(address + 4, flags >> 3 & 7), 'flags': flags,
                 'unrecognizedFlags': unrecognized or None, 'traits': sorted(traits)}
        declined = []
        witness = image.direct(address + 8)
        if witness is not None:
            if image.mapped(witness, 1):
                entry['witnessTable'] = hexadecimal(witness)
            else:
                declined.append('witnessTable:unmappedAddress')
        if unrecognized:
            declined.append('trailing:unrecognizedFlags')
        else:
            self.conformance_trailing(address + 16, flags, entry, declined)
        entry['declined'] = sorted(declined)
        return compact(entry, ('address', 'type', 'protocol', 'flags'))

    def conforming_reference(self, address, kind) -> dict:
        image = self.image
        value = image.i32(address)
        if kind > 2:
            return {'declined': 'typeReferenceKind:%d' % kind}
        if not value:
            return {'declined': 'nullReference'}
        target = address + value
        if kind == 0:
            return self.context_reference('direct', ('local', target), 0, NOMINAL).record
        if kind == 1:
            try:
                resolved = self.fixups.resolve(target)
            except Declined as error:
                return {'form': 'indirect', 'declined': error.reason}
            return self.context_reference('indirect', resolved, 0, NOMINAL).record
        record = {'form': 'direct', 'kind': 'objcClass'}
        if image.mapped(target, 1):
            record['address'] = hexadecimal(target)
        try:
            name = self.c_string(target)
            if not name:
                raise Declined('emptyName')
            if utf8_length(name) + 4 > TEXT_LIMIT:
                raise Declined('textLimit')
            record['name'] = '__C.' + name
        except Declined as error:
            record['declined'] = error.reason
        return record

    def conformance_trailing(self, position, flags, entry, declined):
        image = self.image
        part = 'trailing'
        try:
            if flags & 0x40:
                value = image.i32(position)
                if value:
                    everything = tuple(name for name, _ in CONTEXT_KINDS.values()) + ('nominal',)
                    entry['retroactiveContext'] = self.indirectable_reference(
                        position, value, 0, everything).record
                else:
                    entry['retroactiveContext'] = {'declined': 'nullReference'}
                position += 4
            part = 'conditions'
            count = flags >> 8 & 0xFF
            image.require(position, 12 * count)
            entry['conditions'] = self.requirements(range(position, position + 12 * count, 12))
            position += 12 * count + 8 * (flags >> 24)
            if flags & 0x10000:
                part = 'witnesses'
                position += 4 + 8 * image.u32(position)
            if flags & 0x20000:
                position += 12
            if flags & 0x80000:
                part = 'globalActor'
                image.require(position, 8)
                entry['globalActor'] = self.written(image.direct(position))[0]
        except Declined as error:
            declined.append('%s:%s' % (part, error.reason))

    # §11 Associated types and built-in layouts
    def associated_record(self, address: int, count: int) -> dict:
        image = self.image
        types = []
        self.reserve(count)
        for i in range(count):
            at = address + 16 + 8 * i
            item = {}
            try:
                name = image.direct(at)
                if name is None:
                    raise Declined('nullReference')
                item['name'] = self.c_string(name)
                if not item['name']:
                    raise Declined('emptyName')
            except Declined as error:
                item['declined'] = error.reason
            item['type'] = self.written(image.direct(at + 4))[0]
            types.append(compact(item, ('type',)))
        return {'address': hexadecimal(address), 'conforming': self.written(image.direct(address))[0],
                'protocol': self.written(image.direct(address + 4), 0, 'protocol')[0], 'types': types}

    def builtin_record(self, address: int) -> dict:
        size, word, stride, inhabitants = struct.unpack('<4I', self.image.read(address + 4, 16))
        if word & ~0x1FFFF:
            raise Declined('builtinFlags')
        return compact({'address': hexadecimal(address), 'type': self.written(self.image.direct(address))[0],
                        'size': size, 'alignment': word & 0xFFFF, 'stride': stride,
                        'extraInhabitants': inhabitants, 'bitwiseTakable': bool(word >> 16 & 1)},
                       ('address', 'type'))

    def unattached_record(self, address: int, kind: int, count: int) -> dict:
        image = self.image
        superclass = image.direct(address + 4)
        entry = {'address': hexadecimal(address),
                 'kind': ('struct', 'class', 'enum', 'multiPayloadEnum', 'protocol', 'classProtocol',
                          'objcProtocol', 'objcClass')[kind],
                 'type': self.written(image.direct(address), 0, 'any')[0]}
        if superclass is not None:
            entry['superclass'] = self.written(superclass)[0]
        entry['fields'] = self.field_list(address + 16, count, True)
        return compact(entry, ('address', 'kind', 'type'))

    # §3 Sections
    def record_pointer(self, address, tag_mask):
        """The word of a section record and its low bits."""
        value = self.image.i32(address)
        if not value:
            raise Declined('nullReference')
        return address + (value & ~tag_mask), value & tag_mask

    def type_record(self, address, section, seen, pointed):
        target, kind = self.record_pointer(address, 3)
        if kind > 1:
            raise Declined('typeRecordKind')
        if kind == 1:
            resolved = self.fixups.resolve(target)
            if resolved[0] != 'local':
                raise Declined('importedTypeRecord')
            target = resolved[1]
        if target in seen:
            raise Declined('duplicateRecord')
        seen.add(target)
        walk = self.walk(target, 0)
        if walk.kind not in NOMINAL:
            raise Declined('contextKind:%d' % (walk.flags & 31))
        return self.type_entry(target, walk, section, pointed)

    def protocol_record(self, address, seen):
        target, tag = self.record_pointer(address, 3)
        if tag & 2:
            raise Declined('protocolRecordBit')
        if tag & 1:
            resolved = self.fixups.resolve(target)
            if resolved[0] != 'local':
                raise Declined('importedProtocolRecord')
            target = resolved[1]
        if target in seen:
            raise Declined('duplicateRecord')
        seen.add(target)
        walk = self.walk(target, 0)
        if walk.kind != 'protocol':
            raise Declined('contextKind:%d' % (walk.flags & 31))
        return self.protocol_entry(target, walk)

    def conformance_record(self, address, seen):
        target, _ = self.record_pointer(address, 0)
        if target in seen:
            raise Declined('duplicateRecord')
        seen.add(target)
        self.image.record(target, 16)
        return self.conformance_entry(target)

    def sections(self, lists):
        image = self.image
        out = []
        self.declined_at = []  # for each entry of `out`, {reason: addresses}
        seen = {'types': set(), 'protocols': set(), 'conformances': set()}
        pointed: set[int] = set()
        for name, size_of_record in RECORD_SECTIONS:
            if name not in image.record_sections:
                continue
            address, size = image.record_sections[name]
            declined: dict[str, int] = {}
            declined_at: dict[str, list] = {}
            records = read = 0

            def decline(reason, record):
                declined[reason] = declined.get(reason, 0) + 1
                declined_at.setdefault(reason, []).append(hexadecimal(record))

            def keep(destination, entry):
                self.account(entry)
                self.add_items(1)
                lists[destination].append(entry)

            if address % 4:
                records = 1
                self.add_items(1)
                decline('misalignedAddress', address)
            elif size_of_record:
                whole, rest = divmod(size, size_of_record)
                records = whole + bool(rest)
                self.add_items(records)
                for at in range(address, address + whole * size_of_record, size_of_record):
                    self.work(size_of_record)
                    try:
                        if name.startswith('__swift5_types'):
                            keep('types', self.type_record(at, name, seen['types'], pointed))
                        elif name == '__swift5_protos':
                            keep('protocols', self.protocol_record(at, seen['protocols']))
                        elif name == '__swift5_proto':
                            keep('conformances', self.conformance_record(at, seen['conformances']))
                        else:
                            keep('builtinLayouts', self.builtin_record(at))
                        read += 1
                    except Declined as error:
                        decline(error.reason, at)
                if rest:
                    decline('partialRecord', address + whole * size_of_record)
            else:
                at, end = address, address + size
                fields = name == '__swift5_fieldmd'
                width = 12 if fields else 8
                while at < end:
                    records += 1
                    self.add_items(1)
                    if end - at < 16:
                        decline('partialRecord', at)
                        break
                    if not image.mapped(at, end - at):
                        decline('unmappedAddress', at)
                        break
                    if fields:
                        kind, stored, count = struct.unpack('<HHI', image.read(at + 8, 8))
                    else:
                        count, stored = struct.unpack('<2I', image.read(at + 8, 8))
                    if stored != width:
                        decline('recordSize', at)
                        break
                    if 16 + width * count > end - at:
                        decline('partialRecord', at)
                        break
                    self.work(16 + width * count)
                    if not fields:
                        keep('associatedTypes', self.associated_record(at, count))
                        read += 1
                    elif kind > 7:
                        decline('fieldKind', at)
                    else:
                        if at not in pointed:
                            keep('unattachedFields', self.unattached_record(at, kind, count))
                        read += 1
                    at += 16 + width * count
            out.append(compact({'name': name, 'address': hexadecimal(address), 'bytes': size,
                                'records': records, 'read': read, 'declined': declined},
                               ('name', 'address', 'bytes', 'records', 'read')))
            self.declined_at.append(declined_at)
        return out

    def uninterpreted(self):
        interpreted = {name.encode() for name, _ in RECORD_SECTIONS} | {b'__swift5_typeref',
                                                                       b'__swift5_reflstr'}

        def spelled(name):
            return ''.join(chr(b) if 0x21 <= b <= 0x7E and b not in b',%' else '%%%02x' % b for b in name)
        seen, found = set(), set()
        for segment in self.image.segments:
            for name, _, _ in segment.sections:
                if not name.startswith(b'__swift'):
                    continue
                if segment.name == b'__TEXT' and name in interpreted and name not in seen:
                    seen.add(name)
                    continue
                found.add('%s,%s' % (spelled(segment.name), spelled(name)))
        return sorted(found)

    # §12 Document
    def image_entry(self):
        image, fixups = self.image, self.fixups
        entry = {'architecture': image.architecture, 'fileType': image.file_type,
                 'bytes': len(image.data), 'sha256': hashlib.sha256(image.data).hexdigest(),
                 'uuid': image.uuid, 'imageBase': hexadecimal(image.base)}
        if image.build:
            platform, minimum, sdk = image.build
            entry['platform'] = platform
            entry['minimumOS'], entry['sdk'] = ('%d.%d.%d' % (v >> 16, v >> 8 & 255, v & 255)
                                                for v in (minimum, sdk))
        if image.image_info and image.image_info[1] >= 8 and image.mapped(image.image_info[0], 8):
            word = image.u32(image.image_info[0] + 4)
            if word >> 8 & 255:
                entry['swiftABI'] = word >> 8 & 255
                entry['swiftLanguage'] = '%d.%d' % (word >> 24, word >> 16 & 255)
        pointers = {'encoding': 'chained' if image.fixup_commands else 'none'}
        if fixups.table is not None:
            pointers.update(formats=fixups.formats, importsFormat=fixups.imports_format,
                            importCount=fixups.import_count)
        if self.pointers == 2:
            if not image.fixup_commands and image.opcode_commands:
                pointers['encoding'] = 'opcodes'
            pointers['declined'] = fixups.failure
        entry['pointers'] = compact(pointers, ('encoding',))
        return compact(entry, ('architecture', 'fileType', 'bytes', 'sha256', 'imageBase', 'pointers'))

    def document(self) -> dict:
        lists: dict[str, list] = {name: [] for name in (
            'types', 'protocols', 'conformances', 'associatedTypes', 'builtinLayouts', 'unattachedFields')}
        document = {'kind': 'airs.swift-metadata', 'schemaVersion': 1, 'model': 'swift-runtime-metadata-v2',
                    'pointerModel': 'swift-metadata-pointer-v%d' % self.pointers, 'image': self.image_entry(),
                    'uninterpretedSections': self.uninterpreted()}
        self.account(document)
        document['sections'] = self.sections(lists)
        for section in document['sections']:
            self.account(section)
        # The section records were counted as they were met; these are the list elements.
        self.add_items(len(document['sections']))
        for entries in lists.values():
            entries.sort(key=lambda entry: int(entry['address'], 16))
        document.update(lists)
        declined = self.refs_declined
        document['typeReferences'] = compact(
            {'total': self.refs_read + sum(declined.values()), 'read': self.refs_read,
             'declined': declined}, ('total', 'read'))
        self.account(document['typeReferences'])
        self.locations(document)
        return document

    def fits(self, value):
        """Counts a part that the document may do without; False, and nothing counted, when it does not fit."""
        items, strings, stack = 0, 0, [value]
        while stack:
            value = stack.pop()
            if isinstance(value, str):
                strings += utf8_length(value)
            elif isinstance(value, dict):
                stack.extend(value.values())
            elif isinstance(value, list):
                items += len(value)
                stack.extend(value)
        if self.items + items > ITEM_LIMIT or self.strings + strings > STRING_LIMIT:
            return False
        self.items += items
        self.strings += strings
        return True

    # §12.4 The facts that never refuse an image
    def locations(self, document):
        if self.fits(dict(enumerate(self.declined_at))):
            for section, found in zip(document['sections'], self.declined_at):
                if found:
                    section['declinedAt'] = found
        else:
            document['declinedAtDeclined'] = 'documentLimit'
        # The table has its own meters, so that building it never refuses the image.
        worked, self.worked = self.worked, 0
        reason, rows = None, []
        try:
            rows = self.context_table({key: document[key] for key in (
                'types', 'protocols', 'conformances', 'associatedTypes', 'builtinLayouts', 'unattachedFields')})
        except OverBudget:
            reason = 'workLimit'
        except Refusal as refusal:
            if str(refusal) != 'workLimit':
                raise
            reason = 'workLimit'
        finally:
            self.worked = worked
        if reason is None and not self.fits(rows):
            reason = 'documentLimit'
        if reason is not None:
            rows, document['contextsDeclined'] = [], reason
        document['contexts'] = rows


def read_image(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Reader(bytes(data)).document()


def canonical(document: dict) -> bytes:
    """§12.1."""
    return (json.dumps(document, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


def select_slice(data: bytes, architecture: str | None) -> bytes:
    """The bytes of one ARM64 slice of a thin or universal file."""
    def matches(cpu, subtype):
        return cpu == 0x0100000C and (architecture is None
                                      or architecture == ('arm64e' if subtype & 0xFFFFFF == 2 else 'arm64'))
    if data[:4] not in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        if architecture and data[:4] == b'\xcf\xfa\xed\xfe' and len(data) >= 12 \
                and not matches(*struct.unpack_from('<2I', data, 4)):
            raise Refusal('architectureNotFound')
        return data
    wide = data[3] == 0xBF
    row = '>2I2Q2I' if wide else '>5I'
    width = struct.calcsize(row)
    if len(data) < 8:
        raise Refusal('malformedUniversal')
    count = struct.unpack_from('>I', data, 4)[0]
    if 8 + count * width > len(data):
        raise Refusal('malformedUniversal')
    found = []
    for i in range(count):
        cpu, subtype, offset, size = struct.unpack_from(row, data, 8 + i * width)[:4]
        if matches(cpu, subtype):
            if offset + size > len(data):
                raise Refusal('malformedUniversal')
            found.append((offset, size))
    if not found:
        raise Refusal('architectureNotFound')
    if len(found) > 1:
        raise Refusal('architectureAmbiguous')
    offset, size = found[0]
    return data[offset:offset + size]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift runtime metadata of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            # A universal file may be larger than the limit of one slice; read a bounded amount.
            data = handle.read(4 * IMAGE_LIMIT + 1)
        output = canonical(read_image(select_slice(data, options.arch)))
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
