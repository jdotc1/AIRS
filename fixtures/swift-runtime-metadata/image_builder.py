"""Assemble small ARM64 Mach-O images that hold chosen Swift metadata records.

`names.py` and `cases.py` use it for what no compiler output shows. An image has load commands,
the sections it is given and chained fixups. It has no code, and nothing here is ever run.

Parts are placed by label, so a record can point to one that comes later, and `Built.offsets` gives
the file offset of every label, so a case can name the field it changes.

    image = Image()
    names, types = image.section("__TEXT", "__const"), image.section("__TEXT", "__swift5_types")
    names.label("module").u32(0x40).rel(None).rel("module.name")
    names.label("module.name").text("Demo")
    types.rel("point")
    slots = image.section("__DATA_CONST", "__got")
    slots.label("slot.int").bind("_$sSiMn")
    built = image.build()
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

PAGE = 0x4000
BASE = 0x100000000
SEGMENTS = ("__TEXT", "__DATA_CONST", "__DATA", "__LINKEDIT")


def _round(value: int, unit: int) -> int:
    return -(-value // unit) * unit


@dataclass
class Section:
    segment: str
    name: str
    alignment: int = 8
    data: bytearray = field(default_factory=bytearray)
    labels: dict[str, int] = field(default_factory=dict)
    # (offset, label, added value) for self-relative words
    relatives: list[tuple[int, str, int]] = field(default_factory=list)
    # (offset, symbol, addend) and (offset, label, added value) for eight-byte pointer slots
    binds: list[tuple[int, str, int]] = field(default_factory=list)
    rebases: list[tuple[int, str, int]] = field(default_factory=list)

    def label(self, name: str) -> Section:
        if name in self.labels:
            raise ValueError(f"label used twice: {name}")
        self.labels[name] = len(self.data)
        return self

    def raw(self, value: bytes) -> Section:
        self.data += value
        return self

    def u8(self, *values: int) -> Section:
        return self.raw(bytes(values))

    def u16(self, *values: int) -> Section:
        return self.raw(struct.pack(f"<{len(values)}H", *values))

    def u32(self, *values: int) -> Section:
        return self.raw(struct.pack(f"<{len(values)}I", *values))

    def u64(self, *values: int) -> Section:
        return self.raw(struct.pack(f"<{len(values)}Q", *values))

    def align(self, unit: int) -> Section:
        return self.raw(bytes(_round(len(self.data), unit) - len(self.data)))

    def text(self, value: str | bytes) -> Section:
        """A C string."""
        return self.raw((value.encode() if isinstance(value, str) else value) + b"\0")

    def rel(self, target: str | None, add: int = 0) -> Section:
        """A signed 32-bit word relative to itself; None is null."""
        if target is not None:
            self.relatives.append((len(self.data), target, add))
        return self.u32(0)

    def mangled(self, *parts: str | bytes | tuple[int, str]) -> Section:
        """A mangled name: characters, and references as (control byte, label)."""
        for part in parts:
            if isinstance(part, tuple):
                self.u8(part[0]).rel(part[1])
            else:
                self.raw(part.encode() if isinstance(part, str) else part)
        return self.u8(0)

    def bind(self, symbol: str, addend: int = 0) -> Section:
        """A pointer slot that the loader fills with an imported symbol's address."""
        self.binds.append((len(self.data), symbol, addend))
        return self.u64(0)

    def rebase(self, target: str, add: int = 0) -> Section:
        """A pointer slot that holds an address in this image."""
        self.rebases.append((len(self.data), target, add))
        return self.u64(0)


@dataclass(frozen=True)
class Built:
    data: bytes
    offsets: dict[str, int]      # label -> file offset
    addresses: dict[str, int]    # label -> address


class Image:
    """`pointer_format` is 2, 6 or 12 and `imports_format` 1, 2 or 3; None leaves the fixups out."""

    def __init__(self, *, subtype: int = 0, file_type: int = 6, pointer_format: int | None = 6, imports_format: int = 1) -> None:
        self.subtype, self.file_type = subtype, file_type
        self.pointer_format, self.imports_format = pointer_format, imports_format
        self.sections: list[Section] = []

    def section(self, segment: str, name: str, alignment: int = 8) -> Section:
        made = Section(segment, name, alignment)
        self.sections.append(made)
        return made

    def build(self) -> Built:
        used = [name for name in SEGMENTS if name in ("__TEXT", "__LINKEDIT") or any(s.segment == name for s in self.sections)]
        commands_size = self._commands_size(used)
        placed: dict[int, tuple[int, int]] = {}     # section index -> (file offset, address)
        extent: dict[str, tuple[int, int, int]] = {}    # segment -> (file offset, address, size)
        offset = address = 0
        for name in used[:-1]:
            position = 32 + commands_size if name == "__TEXT" else 0
            for index, section in enumerate(self.sections):
                if section.segment == name:
                    position = _round(position, section.alignment)
                    placed[index] = (offset + position, BASE + address + position)
                    position += len(section.data)
            size = _round(max(position, 1), PAGE)
            extent[name] = (offset, BASE + address, size)
            offset, address = offset + size, address + size

        offsets, addresses = {}, {}
        for index, section in enumerate(self.sections):
            for label, position in section.labels.items():
                if label in offsets:
                    raise ValueError(f"label used twice: {label}")
                offsets[label], addresses[label] = placed[index][0] + position, placed[index][1] + position

        body = bytearray(offset)
        for index, section in enumerate(self.sections):
            start, home = placed[index]
            body[start:start + len(section.data)] = section.data
            for position, target, add in section.relatives:
                struct.pack_into("<i", body, start + position, addresses[target] + add - (home + position))
        fixups = self._fixups(used, extent, placed, addresses, body)
        extent["__LINKEDIT"] = (offset, BASE + address, len(fixups))
        body += fixups
        header = self._header(used, extent, placed, commands_size, len(fixups))
        body[:len(header)] = header
        # The identifier depends on the content, so that two images never share one.
        identifier = hashlib.sha256(bytes(body)).digest()[:16]
        struct.pack_into("16s", body, self._uuid_offset(used), identifier)
        return Built(bytes(body), offsets, addresses)

    # Load commands, in this order: the segments, install name, library, identifier, build version, fixups.

    def _commands_size(self, used: list[str]) -> int:
        sections = sum(section.segment != "__LINKEDIT" for section in self.sections)
        return len(used) * 72 + sections * 80 + 2 * 56 + 24 + 24 + (16 if self.pointer_format else 0)

    def _uuid_offset(self, used: list[str]) -> int:
        sections = sum(section.segment != "__LINKEDIT" for section in self.sections)
        return 32 + len(used) * 72 + sections * 80 + 2 * 56 + 8

    def _header(self, used, extent, placed, commands_size: int, fixups_size: int) -> bytes:
        commands = []
        for name in used:
            offset, address, size = extent[name]
            members = [(i, s) for i, s in enumerate(self.sections) if s.segment == name]
            protection = 5 if name == "__TEXT" else 1 if name == "__LINKEDIT" else 3
            command = struct.pack("<II16sQQQQiiII", 0x19, 72 + 80 * len(members), name.encode(), address, _round(size, PAGE), offset, size,
                                  protection, protection, len(members), 0x10 if name == "__DATA_CONST" else 0)
            for index, section in members:
                start, home = placed[index]
                command += struct.pack("<16s16sQQIIIIIIII", section.name.encode(), name.encode(), home, len(section.data), start,
                                       section.alignment.bit_length() - 1, 0, 0, 0, 0, 0, 0)
            commands.append(command)
        for number, path in ((0x0D, b"@rpath/libFixture.dylib"), (0x0C, b"/usr/lib/libSystem.B.dylib")):
            commands.append(struct.pack("<IIIIII", number, 56, 24, 0, 0x10000, 0x10000) + path.ljust(32, b"\0"))
        commands.append(struct.pack("<II16s", 0x1B, 24, b""))
        commands.append(struct.pack("<IIIIII", 0x32, 24, 1, 0x1B0000, 0x1B0000, 0))
        if self.pointer_format:
            commands.append(struct.pack("<IIII", 0x80000034, 16, extent["__LINKEDIT"][0], fixups_size))
        joined = b"".join(commands)
        assert len(joined) == commands_size
        return struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, self.subtype, self.file_type, len(commands), len(joined), 0x85, 0) + joined

    def _fixups(self, used, extent, placed, addresses, body: bytearray) -> bytes:
        """The chained-fixups data; also writes the slots of every chain into `body`."""
        if not self.pointer_format:
            return bytes(8)
        symbols = sorted({(symbol, addend) for s in self.sections for _, symbol, addend in s.binds})
        # Formats 2 and 3 can hold an addend beside the symbol; format 1 leaves it to the slot.
        imports = symbols if self.imports_format > 1 else sorted({(symbol, 0) for symbol, _ in symbols})
        pool, positions = bytearray(b"\0"), []
        for symbol, _ in imports:
            positions.append(len(pool))
            pool += symbol.encode() + b"\0"
        table = b""
        for (_, addend), position in zip(imports, positions):
            if self.imports_format == 1:
                table += struct.pack("<I", 1 | position << 9)
            elif self.imports_format == 2:
                table += struct.pack("<Ii", 1 | position << 9, addend)
            else:
                table += struct.pack("<QQ", 1 | position << 32, addend & (1 << 64) - 1)

        records, offsets = b"", []
        first_record = _round(4 + 4 * len(used), 8)
        for name in used:
            slots = {}
            for index, section in enumerate(self.sections):
                if section.segment != name:
                    continue
                start = placed[index][0]
                for position, symbol, addend in section.binds:
                    entry = (symbol, addend) if self.imports_format > 1 else (symbol, 0)
                    slots[start + position] = ("bind", imports.index(entry), 0 if self.imports_format > 1 else addend)
                for position, target, add in section.rebases:
                    slots[start + position] = ("rebase", addresses[target] + add, 0)
            if not slots:
                offsets.append(0)
                continue
            offset, address, size = extent[name]
            pages = [0xFFFF] * (size // PAGE)
            for slot in sorted(slots, reverse=True):
                page = (slot - offset) // PAGE
                following = pages[page]
                distance = 0 if following == 0xFFFF else offset + page * PAGE + following - slot
                struct.pack_into("<Q", body, slot, self._slot(slots[slot], distance))
                pages[page] = (slot - offset) % PAGE
            offsets.append(first_record + len(records))
            record = struct.pack("<IHHQIH", 22 + 2 * len(pages), PAGE, self.pointer_format, address - BASE, 0, len(pages))
            record += struct.pack(f"<{len(pages)}H", *pages)
            records += record + bytes(-len(record) % 8)
        starts = (struct.pack(f"<I{len(used)}I", len(used), *offsets)).ljust(first_record, b"\0") + records
        starts_offset = 32
        imports_offset = _round(starts_offset + len(starts), 8)
        symbols_offset = imports_offset + len(table)
        blob = struct.pack("<IIIIIII", 0, starts_offset, imports_offset, symbols_offset, len(imports), self.imports_format, 0).ljust(starts_offset, b"\0")
        blob = (blob + starts).ljust(imports_offset, b"\0") + table + bytes(pool)
        return blob + bytes(-len(blob) % 8)

    def _slot(self, content: tuple[str, int, int], distance: int) -> int:
        kind, value, addend = content
        if self.pointer_format == 12:
            if distance % 8:
                raise ValueError("arm64e slots must be multiples of eight bytes apart")
            following = distance // 8 << 51
            if kind == "bind":
                return 1 << 62 | following | (addend & 0x7FFFF) << 32 | value
            return following | value - BASE
        following = distance // 4 << 51
        if kind == "bind":
            return 1 << 63 | following | addend << 24 | value
        return following | (value if self.pointer_format == 2 else value - BASE)
