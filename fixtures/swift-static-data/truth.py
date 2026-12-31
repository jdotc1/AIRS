#!/usr/bin/env python3
"""Write what the compiler and linker say about the static data of the owned images. Maintainer script; needs Xcode.

Every value comes from the compiler IR, the linker map, nm on the linked twin
and swift-demangle. No image byte is decoded and no reader of the metadata is
used. For an image whose globals the backend merged, the merged constant of the
printed module gives the offset of each record inside it. The uniquing cache of a
shape has no name in the IR; the compiler's assembly (NAME.s) says which symbol
of the map it is.

A reference is [offset in the record, target]: the address of the symbol named
by the IR, plus the addend the IR gives it (so a flag in the low bits of a
relative word stays visible), or the symbol's name when the image only imports
it. The script stops when the IR and the map disagree: a record larger than the
space the map gives it, more than 15 bytes of padding, another section, or a
relative word whose base is not the word itself.

    python3 truth.py --build BUILD [--only NAME ...]

BUILD is the output folder of build.py beside this script.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CODE_SECTIONS = {"__text", "__stubs", "__auth_stubs", "__objc_stubs", "__stub_helper"}
NAME = r'@(?:"((?:[^"\\]|\\.)*)"|([-\w.$]+))'
GLOBAL = re.compile(rf"^{NAME} = ((?:[a-z_]+(?:\([^)]*\))? )*?)(global|constant) (.*)$")
TOKEN = re.compile(r'\s*(c"(?:[^"]*)"|@"(?:[^"\\]|\\.)*"|@[-\w.$]+|%"(?:[^"\\]|\\.)*"|%[-\w.$]+|<\{|\}>|-?\d+|[\w.]+|[{}\[\](),<>*])')


class TruthError(RuntimeError):
    pass


def unescape(text: str) -> str:
    raw = re.sub(rb"\\([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), text.encode())
    return raw.decode("utf-8", "replace")


class Tokens:
    def __init__(self, text: str) -> None:
        self.items = TOKEN.findall(text)
        self.at = 0

    def peek(self) -> str:
        return self.items[self.at] if self.at < len(self.items) else ""

    def next(self, expected: str | None = None) -> str:
        token = self.peek()
        if expected is not None and token != expected:
            raise TruthError(f"IR constant: expected {expected}, found {token}")
        self.at += 1
        return token


class Module:
    """The named types, global constants and aliases of one IR module."""

    def __init__(self, text: str) -> None:
        self.types: dict[str, str] = {}
        self.globals: dict[str, dict] = {}
        self.aliases: dict[str, str] = {}
        for line in text.splitlines():
            if line.startswith("%"):
                if match := re.match(r'^(%(?:"[^"]*"|[-\w.$]+)) = type (.*)$', line):
                    self.types[match[1]] = match[2]
            elif line.startswith("@"):
                if match := re.match(rf"^{NAME} = [a-z_ ]*alias [^,]*(?:\}}>?)?, ptr {NAME}", line):
                    self.aliases[unescape(match[1] or match[2])] = unescape(match[3] or match[4])
                elif match := GLOBAL.match(line):
                    words = match[3].split()
                    # A weak import is a declaration as well; an older target imports newer symbols so.
                    if "external" in words or "extern_weak" in words:
                        continue
                    name = unescape(match[1] or match[2])
                    section = re.search(r'", section "([^"]*)"|, section "([^"]*)"', match[5])
                    self.globals[name] = {"name": name, "linkage": words, "body": match[5],
                                          "section": (section[1] or section[2]) if section else None}

    def type(self, tokens: Tokens):
        token = tokens.next()
        if token in ("<{", "{"):
            close, members = "}>" if token == "<{" else "}", []
            while tokens.peek() != close:
                members.append(self.type(tokens))
                if tokens.peek() == ",":
                    tokens.next()
            tokens.next()
            return ("struct", members, token == "<{")
        if token == "[":
            count = int(tokens.next())
            tokens.next("x")
            element = self.type(tokens)
            tokens.next("]")
            return ("array", element, count)
        if token.startswith("%"):
            if token not in self.types:
                raise TruthError(f"IR type without a definition: {token}")
            return self.type(Tokens(self.types[token]))
        if token == "ptr":
            return ("int", 8)
        if match := re.fullmatch(r"i(\d+)", token):
            return ("int", (int(match[1]) + 7) // 8)
        raise TruthError(f"IR type not understood: {token}")

    def layout(self, kind) -> tuple[int, int]:
        """(size, alignment) of a type."""
        if kind[0] == "int":
            return kind[1], kind[1]
        if kind[0] == "array":
            size, align = self.layout(kind[1])
            return size * kind[2], align
        offset, widest = 0, 1
        for member in kind[1]:
            size, align = self.layout(member)
            if not kind[2]:
                offset = -(-offset // align) * align
                widest = max(widest, align)
            offset += size
        return -(-offset // widest) * widest, widest

    def member_offset(self, kind, index: int):
        if kind[0] == "array":
            return self.layout(kind[1])[0] * index, kind[1]
        offset = 0
        for position, member in enumerate(kind[1]):
            size, align = self.layout(member)
            if not kind[2]:
                offset = -(-offset // align) * align
            if position == index:
                return offset, member
            offset += size
        raise TruthError("IR getelementptr past the end of a struct")

    def value(self, tokens: Tokens):
        """A constant scalar: an int, ("sym", name, addend) or ("diff", a, b, addend)."""
        token = tokens.next()
        if token.startswith("@"):
            return ("sym", unescape(token[2:-1] if token[1] == '"' else token[1:]), 0)
        if re.fullmatch(r"-?\d+", token):
            return int(token)
        if token in ("null", "zeroinitializer", "undef", "poison", "false"):
            return 0
        while tokens.peek() in ("inbounds", "nuw", "nsw", "nusw", "disjoint"):
            tokens.next()
        tokens.next("(")
        if token in ("trunc", "ptrtoint", "inttoptr", "bitcast"):
            self.type(tokens)
            result = self.value(tokens)
            tokens.next("to")
            self.type(tokens)
        elif token in ("sub", "add"):
            self.type(tokens)
            left = self.value(tokens)
            tokens.next(",")
            self.type(tokens)
            right = self.value(tokens)
            if isinstance(right, int):
                right = right if token == "add" else -right
                if isinstance(left, int):
                    result = left + right
                else:
                    result = (*left[:-1], left[-1] + right)
            elif token == "sub" and not isinstance(left, int) and left[0] == right[0] == "sym":
                result = ("diff", left, right, 0)
            else:
                raise TruthError("IR arithmetic not understood")
        elif token == "getelementptr":
            kind = self.type(tokens)
            tokens.next(",")
            self.type(tokens)
            base = self.value(tokens)
            offset, position = 0, 0
            while tokens.peek() == ",":
                tokens.next()
                if tokens.peek() == "inrange":
                    raise TruthError("IR inrange not understood")
                self.type(tokens)
                index = self.value(tokens)
                if position == 0:
                    offset += index * self.layout(kind)[0]
                else:
                    step, kind = self.member_offset(kind, index)
                    offset += step
                position += 1
            result = ("sym", base[1], base[2] + offset)
        else:
            raise TruthError(f"IR expression not understood: {token}")
        tokens.next(")")
        return result

    def fields(self, kind, tokens: Tokens, offset: int, out: list) -> None:
        """Walk one initializer: append (offset, size, value) of each scalar."""
        head = tokens.peek()
        if kind[0] == "int":
            out.append((offset, kind[1], self.value(tokens)))
        elif head == "zeroinitializer":
            tokens.next()
            out.append((offset, self.layout(kind)[0], 0))
        elif head.startswith('c"'):
            tokens.next()
            out.append((offset, self.layout(kind)[0], head[2:-1]))
        else:
            tokens.next({"array": "["}.get(kind[0], "<{" if kind[0] == "struct" and kind[2] else "{"))
            count = kind[2] if kind[0] == "array" else len(kind[1])
            for index in range(count):
                if index:
                    tokens.next(",")
                step, member = self.member_offset(kind, index)
                self.type(tokens)
                self.fields(member, tokens, offset + step, out)
            tokens.next({"array": "]"}.get(kind[0], "}>" if kind[0] == "struct" and kind[2] else "}"))

    def constant(self, name: str):
        """(type, scalar fields) of a global's initializer."""
        tokens = Tokens(self.globals[name]["body"])
        kind = self.type(tokens)
        out: list = []
        self.fields(kind, tokens, 0, out)
        return kind, out


def tool(*arguments: str, stdin: str | None = None) -> str:
    result = subprocess.run(["xcrun", *arguments], input=stdin, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise TruthError(f"{arguments[0]} failed: {result.stderr[-2000:]}")
    return result.stdout


class Linked:
    """What the linker map and nm say about the linked twin."""

    def __init__(self, map_path: Path, twin: Path) -> None:
        self.sections: list[tuple[int, int, str, str]] = []
        self.names: dict[str, int] = {}
        self.symbols: set[tuple[int, str]] = set()
        self.size: dict[int, int] = defaultdict(int)
        mode = None
        # An image for an older target links back-deployment libraries. What a member of an archive
        # brings in is not from the owned source and is left out of the symbols.
        archived: set[int] = set()
        foreign: list[tuple[int, int, str]] = []
        for line in map_path.read_text(errors="replace").split("\n"):
            if line.startswith("# "):
                if line.startswith("# Sections"):
                    mode = "sections"
                elif line.startswith("# Symbols"):
                    mode = "symbols"
                elif line.startswith("# Dead"):
                    mode = None
                continue
            if m := re.match(r"\[ *(\d+)\] .*\.a\([^)]*\)$", line):
                archived.add(int(m[1]))
            if mode == "sections" and (m := re.match(r"0x([0-9A-F]+)\t0x([0-9A-F]+)\t(\S+)\t(\S+)", line)):
                self.sections.append((int(m[1], 16), int(m[2], 16), m[3], m[4]))
            elif mode == "symbols" and (m := re.match(r"0x([0-9A-F]+)\t0x([0-9A-F]+)\t\[ *(\d+)\] (.*)$", line)):
                address, size, name = int(m[1], 16), int(m[2], 16), m[4]
                if int(m[3]) in archived:
                    foreign.append((address, size, name))
                    continue
                self.names.setdefault(name, address)
                self.symbols.add((address, name))
                self.size[address] = max(self.size[address], size)
        for line in tool("nm", str(twin)).splitlines():
            if (m := re.match(r"([0-9a-f]{16}) (\S) (.*)$", line)) and m[2] not in "Uu-":
                address, name = int(m[1], 16), m[3]
                if any(start <= address < start + max(size, 1) for start, size, _ in foreign):
                    continue
                if self.names.setdefault(name, address) != address and name.startswith("_$s"):
                    raise TruthError(f"nm and the map place {name} differently")
                self.symbols.add((address, name))
        # A reference to a library's symbol still has its address; the owned names come first.
        for address, _, name in foreign:
            self.names.setdefault(name, address)
        # The slots of the global offset table have no names in the map; the fixups name their targets.
        self.slots: dict[str, set[int]] = defaultdict(set)
        # What the loader writes at each address: the hex address or the imported symbol.
        self.targets: dict[int, str] = {}
        # An image with rebase and bind opcodes lists a lazy pointer twice: rebased, because it first
        # points into the stub helper, and bound. The bind says what the slot holds. A slot with a
        # weak bind is listed again after all binds, and dyld_info can print another symbol's name
        # there (the weak stream itself names the symbol of the first bind), so the first bind stands.
        bound: set[int] = set()
        pointer_slots: set[int] = set()
        for line in tool("dyld_info", "-fixups", str(twin)).splitlines():
            words = line.split()
            if len(words) < 5 or not words[2].startswith("0x") or not words[3].endswith(("bind", "rebase")):
                continue
            address = int(words[2], 16)
            if words[1] in ("__got", "__auth_got", "__auth_ptr"):
                pointer_slots.add(address)
            if words[3].endswith("bind"):
                if address not in bound:
                    self.targets[address] = words[4].split("/", 1)[-1]
                bound.add(address)
            elif address not in bound:
                self.targets[address] = hex(int(words[4], 16))
        for address in pointer_slots:
            self.slots[self.targets[address]].add(address)
        if not self.sections or not self.size:
            raise TruthError(f"{map_path.name}: map not read")

    def section(self, address: int) -> str | None:
        for start, size, segment, name in self.sections:
            if start <= address < start + size:
                return f"{segment},{name}"
        return None

    def find(self, entry_name: str, private: bool) -> str | None:
        """The map's name for an IR global."""
        if entry_name.startswith("\x01"):
            candidates = [entry_name[1:]]
        else:
            candidates = ["_" + entry_name, "l_" + entry_name]
            if private:
                candidates.reverse()
        return next((name for name in candidates if name in self.names), None)


def record_kind(name: str, section: str | None, body: str) -> str | None:
    bare = name.removeprefix("\x01")
    if re.fullmatch(r"\$s.*MR", bare):
        return "typeNameReference"
    if re.fullmatch(r"\$s.*M[dD]", bare):
        return "typeNameCell"
    if bare.startswith("generic environment "):
        return "genericEnvironment"
    if re.fullmatch(r"\$s.*Mc", bare):
        return "conformanceDescriptor"
    if section and "__swift5_typeref" in section:
        return "typeName"
    if re.fullmatch(r"\$s.*X[Gg]Mq", bare):
        return "nonUniqueExistentialShape"
    if re.fullmatch(r"\$s.*X[Gg]", bare):
        return "existentialShape"
    if bare.startswith("l_OBJC_PROTOCOL_SYMREF_$"):
        return "objcProtocolReference"
    if section and "__swift5_capture" in section:
        return "captureDescriptor"
    if body.startswith("%swift.full_boxmetadata "):
        return "boxMetadata"
    for kind, pattern in (("keyPathPattern", r"keypath(\.\d+)?"), ("keyPathOnce", r"keypath_once(\.\d+)?"),
                          ("keyPathArgumentWitnesses", r"keypath_witnesses(\.\d+)?")):
        if re.fullmatch(pattern, bare):
            return kind
    return None


MAP_RECORDS = re.compile(r"l_keypath(_once|_witnesses)?(\.\d+)?|l__swift5_reflection_descriptor(\.\d+)?|"
                         r"l_metadata(\.\d+)?|_\$s.*M[RdD]|_?_generic environment .*|_symbolic .*|_get_witness_table .*|"
                         r"_\$s.*X[Gg](Mq)?|l_OBJC_PROTOCOL_SYMREF_\$.*|_\$s.*Mc")
DEMANGLED = ("value witness table", "nominal type descriptor", "protocol conformance descriptor",
             "protocol descriptor", "lazy protocol witness table", "protocol witness table", "full type metadata",
             "type metadata accessor", "type metadata", "metaclass", "reflection metadata", "async function pointer",
             "coroutine function pointer", "property descriptor", "method descriptor", "module descriptor",
             "associated type descriptor", "associated conformance", "base conformance descriptor",
             "demangling cache variable", "field offset")


def symbol_table(linked: Linked, records: dict[int, str]) -> list[dict]:
    rows = sorted((address, name) for address, name in linked.symbols
                  if (section := linked.section(address)) and section.split(",")[1] not in CODE_SECTIONS)
    mangled = sorted({name for _, name in rows if name.startswith("_$s")})
    plain = dict(zip(mangled, tool("swift-demangle", stdin="\n".join(mangled) + "\n").splitlines()))
    table = []
    for address, name in rows:
        section = linked.section(address)
        if address in records:
            kind = records[address]
        elif name in plain:
            kind = next((phrase for phrase in DEMANGLED if phrase in plain[name]), "other swift symbol")
        elif name.startswith("literal string"):
            kind = "literal"
        elif name.startswith(("l_got.", "slot for ", "non-lazy-pointer")) or section.endswith(("__got", "__auth_got", "__auth_ptr")):
            kind = "pointer slot"
        else:
            kind = "other"
        table.append({"address": hex(address), "symbol": name, "kind": kind, "section": section})
    return table


def unnamed_caches(assembly: Path) -> dict[str, str]:
    """The symbol that the first word of each non-unique shape refers to, when the IR left it unnamed."""
    if not assembly.exists():
        return {}
    pattern = r'^"?_(\$s[^\s"]*X[Gg]Mq)"?:[^\n]*\n\s+\.long\s+(l___unnamed_\d+)-'
    return dict(re.findall(pattern, assembly.read_text(errors="replace"), re.MULTILINE))


def image_truth(build: Path, name: str) -> dict:
    linked = Linked(build / f"{name}.map", build / f"{name}.full")
    plain = Module((build / f"{name}.ll").read_text(errors="replace"))
    merged_text = (build / f"{name}.merged.txt").read_text(errors="replace")
    merged = Module(merged_text) if merged_text else None
    gaps: dict[tuple[str, str], list[str]] = defaultdict(list)
    caches = unnamed_caches(build / f"{name}.s")
    renamed: dict[str, str] = {}  # an unnamed global of the IR to its symbol in the map

    def resolve(module: Module, symbol: str, addend: int):
        symbol = renamed.get(symbol, symbol)
        entry = module.globals.get(symbol) or plain.globals.get(symbol)
        if symbol.endswith(".ptrauth") and entry:
            _, fields = module.constant(symbol) if symbol in module.globals else plain.constant(symbol)
            target = fields[0][2]
            return resolve(module, target[1], target[2] + addend)
        found = linked.find(symbol, bool(entry and "private" in entry["linkage"]))
        if found is None and symbol.startswith("got.") and entry:
            target = symbol[4:]
            inner = linked.find(target, False)
            slots = linked.slots.get("_" + target, set()) | (linked.slots.get(hex(linked.names[inner]), set()) if inner else set())
            if len(slots) == 1:
                slot = min(slots)
                linked.symbols.add((slot, "slot for _" + target))
                return hex(slot + addend)
        if found is None:
            if entry:
                gaps[("reference to a local symbol the map lacks", "reference")].append(symbol)
            text = symbol.removeprefix("\x01") if symbol.startswith("\x01") else "_" + symbol
            return f"{text}+{addend}" if addend else text
        return hex(linked.names[found] + addend)

    def describe(module: Module, kind_name: str, fields, address: int, self_symbol: str, base: int, size: int):
        """The references of the record at `base` bytes into the IR global `self_symbol`."""
        references = []
        for offset, width, value in fields:
            if not base <= offset < base + size or isinstance(value, (int, str)):
                continue
            here = offset - base
            if value[0] == "diff":
                _, target, origin, addend = value
                if linked_address(module, origin[1], origin[2]) != address + here:
                    raise TruthError(f"{name}: a relative word of {self_symbol}+{offset} is based elsewhere")
                references.append([here, resolve(module, target[1], target[2] + addend)])
            elif width == 8:
                references.append([here, resolve(module, value[1], value[2])])
            else:
                raise TruthError(f"{name}: a narrow reference that is not relative in {self_symbol}")
        return references

    def linked_address(module: Module, symbol: str, addend: int) -> int | None:
        entry = module.globals.get(symbol)
        found = linked.find(symbol, bool(entry and "private" in entry["linkage"]))
        return None if found is None else linked.names[found] + addend

    records: dict[tuple[int, str], dict] = {}

    def agree(symbol: str, address: int, size: int, section: str | None) -> None:
        room = linked.size.get(address, 0)
        if size > room or room - size > 15:
            raise TruthError(f"{name}: {symbol} is {size} bytes in the IR and {room} in the map")
        if section:
            wanted = ",".join(section.split(",")[:2]).replace(" ", "")
            if linked.section(address) != wanted and not (
                    wanted == "__TEXT,__const" and linked.section(address) == "__DATA_CONST,__const"):
                raise TruthError(f"{name}: {symbol} is in {wanted} in the IR and {linked.section(address)} in the map")

    def add(module, kind_name, address, size, self_symbol, base, fields):
        record = {"address": hex(address), "kind": kind_name, "size": size,
                  "references": describe(module, kind_name, fields, address, self_symbol, base, size)}
        if kind_name == "typeName":
            last = [value for offset, _, value in fields if base <= offset < base + size][-1]
            if not (last == 0 or isinstance(last, str) and last.endswith("\\00")):
                raise TruthError(f"{name}: {self_symbol} does not end in zero")
            record["length"] = size - 1
        if kind_name == "captureDescriptor":
            words = {offset - base: value for offset, _, value in fields if base <= offset < base + 12}
            record["counts"] = [words[0], words[4], words[8]]
        records[(address, kind_name)] = record

    in_merged: set[str] = set()
    merged_names = [n for n in merged.globals if n.startswith("_MergedGlobals")] if merged else []
    # Records that the backend moved into a merged constant, matched by their contents.
    gone: dict[str, tuple] = {}
    if merged_names:
        for symbol in plain.globals:
            if symbol not in merged.globals and symbol not in merged.aliases:
                gone[symbol] = plain.constant(symbol)

    def shape(fields, base: int, size: int):
        out = []
        for offset, width, value in fields:
            if base <= offset < base + size:
                if isinstance(value, tuple):
                    target = value[1] if value[0] == "sym" else value[1][1]
                    addend = value[2] if value[0] == "sym" else value[1][2]
                    moved = target in gone or target.startswith("_MergedGlobals")
                    value = (value[0], "moved") if moved else (value[0], target, addend)
                out.append((offset - base, width, value))
        return tuple(out)

    for whole in merged_names:
        kind, fields = merged.constant(whole)
        start = linked.find(whole, True)
        if start is None:
            raise TruthError(f"{name}: {whole} is not in the map")
        start_address = linked.names[start]
        agree(whole, start_address, merged.layout(kind)[0], None)
        unmatched = dict(gone)
        for index in range(len(kind[1])):
            offset, member = merged.member_offset(kind, index)
            size = merged.layout(member)[0]
            if member[0] == "array":
                continue  # padding between the merged constants
            here = shape(fields, offset, size)
            match = next((symbol for symbol, (other, other_fields) in unmatched.items()
                          if plain.layout(other)[0] == size and shape(other_fields, 0, size) == here), None)
            if match is None:
                gaps[("merged constant that matches no IR global", "merged")].append(f"{whole}+{offset}")
                continue
            del unmatched[match]
            in_merged.add(match)
            entry = plain.globals[match]
            kind_name = record_kind(match, entry["section"], entry["body"])
            address = start_address + offset
            linked.size[address] = max(linked.size.get(address, 0), size)
            if kind_name:
                add(merged, kind_name, address, size, whole, offset, fields)
            else:
                linked.symbols.add((address, f"{whole}+{offset} (IR {match})"))

    for symbol, entry in plain.globals.items():
        kind_name = record_kind(symbol, entry["section"], entry["body"])
        if not kind_name or symbol in in_merged:
            continue
        found = linked.find(symbol, "private" in entry["linkage"])
        if found is None:
            gaps[("IR record not in the linked image", kind_name)].append(symbol)
            continue
        kind, fields = plain.constant(symbol)
        size, address = plain.layout(kind)[0], linked.names[found]
        agree(symbol, address, size, entry["section"])
        if kind_name == "nonUniqueExistentialShape":
            word = fields[0][2]
            cache = word[1][1] if isinstance(word, tuple) and word[0] == "diff" else None
            label = caches.get(symbol)
            if cache is None or label not in linked.names:
                gaps[("shape whose cache the map does not name", "existentialShapeCache")].append(symbol)
            elif not re.fullmatch(r"\d+", cache) or plain.layout(plain.constant(cache)[0])[0] != 8 \
                    or any(value != 0 for _, _, value in plain.constant(cache)[1]):
                raise TruthError(f"{name}: the cache of {symbol} is not eight unnamed zero bytes")
            else:
                if renamed.setdefault(cache, "\x01" + label) != "\x01" + label:
                    raise TruthError(f"{name}: two symbols for the cache {cache}")
                agree(label, linked.names[label], 8, None)
                records[(linked.names[label], "existentialShapeCache")] = {
                    "address": hex(linked.names[label]), "kind": "existentialShapeCache", "size": 8, "references": []}
        add(plain, kind_name, address, size, symbol, 0, fields)

    # A cell belongs to the reference that an instruction passes with it.
    pairs: dict[str, set[str]] = defaultdict(set)
    for line in (build / f"{name}.ll").read_text(errors="replace").splitlines():
        if not line.startswith("@"):
            found = [unescape(a or b) for a, b in re.findall(NAME, line)]
            cells = [n for n in found if re.fullmatch(r"\$s.*M[dD]", n)]
            references = [n for n in found if re.fullmatch(r"\$s.*MR", n)]
            if len(cells) == 1 and len(references) == 1:
                pairs[cells[0]].add(references[0])
            elif len(cells) == len(references) and [c[:-2] for c in cells] == [r[:-2] for r in references]:
                # A call of a function for several types passes a cell and a reference of each, in turn.
                for cell, reference in zip(cells, references):
                    pairs[cell].add(reference)
    for symbol, entry in plain.globals.items():
        if record_kind(symbol, entry["section"], entry["body"]) != "typeNameCell":
            continue
        address = linked_address(plain, symbol, 0)
        if address is None:
            continue
        if len(pairs[symbol]) != 1:
            gaps[("cell without exactly one reference in an instruction", "typeNameCell")].append(symbol)
            continue
        records[(address, "typeNameCell")]["reference"] = resolve(plain, next(iter(pairs[symbol])), 0)

    listed = {address for address, _ in records}
    for address, symbol in sorted(linked.symbols):
        if MAP_RECORDS.fullmatch(symbol) and address not in listed:
            gaps[("map symbol named like a record without one", "symbol")].append(symbol)

    kinds: dict[int, str] = {}
    for address, kind_name in records:
        kinds[address] = kind_name
    return {
        "image": name,
        "records": [records[key] for key in sorted(records)],
        "symbols": symbol_table(linked, kinds),
        "slots": [[hex(address), linked.targets[address]] for address in sorted(linked.targets)],
        "gaps": [{"what": what, "kind": kind, "count": len(names), "symbols": sorted(names)}
                 for (what, kind), names in sorted(gaps.items())],
    }


def render(document: dict) -> str:
    """JSON with sorted keys and one record per line."""
    parts = []
    for key in sorted(document):
        value = document[key]
        if isinstance(value, list) and value:
            body = ",\n".join("  " + json.dumps(item, sort_keys=True) for item in value)
            parts.append(f' {json.dumps(key)}: [\n{body}\n ]')
        else:
            parts.append(f" {json.dumps(key)}: {json.dumps(value)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", required=True, type=Path, help="output folder of build.py")
    parser.add_argument("--output", type=Path, default=HERE / "truth", help="folder that receives the truth files")
    parser.add_argument("--only", action="append", help="write the truth of this image (repeatable)")
    options = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_text())
    options.output.mkdir(parents=True, exist_ok=True)
    try:
        for image in manifest["images"]:
            name = image["name"]
            if options.only and name not in options.only:
                continue
            document = image_truth(options.build.resolve(), name)
            text = render(document)
            if any(marker in text for marker in ("/Users", "/private", "/Volumes", "/var/folders")):
                raise TruthError(f"{name}: a local path marker is inside the truth")
            (options.output / f"{name}.json").write_text(text)
            counts = Counter(record["kind"] for record in document["records"])
            print(name, "symbols", len(document["symbols"]), " ".join(f"{k}={v}" for k, v in sorted(counts.items())),
                  "gaps", {f"{g['what']} [{g['kind']}]": g["count"] for g in document["gaps"]})
    except TruthError as error:
        print(f"{name}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
