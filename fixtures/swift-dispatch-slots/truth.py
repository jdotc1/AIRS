#!/usr/bin/env python3
"""Write what the compiler and linker say about the dispatch tables of the owned images. Maintainer script; needs Xcode.

Every value comes from the compiler IR, the linker map, and nm, dyld_info and
swift-demangle on the linked twin. No table is decoded from image bytes and no
reader of the metadata is used. A pointer slot is compared with the twin's
fixups; a difference, or a fixup inside a table that the IR does not account
for, is a gap.

    python3 truth.py --build BUILD

BUILD is the folder given to build.py beside this script as --output.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import json
from pathlib import Path
import re
import sys

import subprocess

HERE = Path(__file__).resolve().parent
METADATA = HERE.parent / "swift-runtime-metadata"
sys.dont_write_bytecode = True


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


load("build", METADATA / "build.py")
pointers = load("swift_metadata_truth", METADATA / "truth.py").read_pointers
del sys.modules["build"]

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
                    if "external" in words:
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
        for line in map_path.read_text(errors="replace").split("\n"):
            if line.startswith("# "):
                if line.startswith("# Sections"):
                    mode = "sections"
                elif line.startswith("# Symbols"):
                    mode = "symbols"
                elif line.startswith("# Dead"):
                    mode = None
                continue
            if mode == "sections" and (m := re.match(r"0x([0-9A-F]+)\t0x([0-9A-F]+)\t(\S+)\t(\S+)", line)):
                self.sections.append((int(m[1], 16), int(m[2], 16), m[3], m[4]))
            elif mode == "symbols" and (m := re.match(r"0x([0-9A-F]+)\t0x([0-9A-F]+)\t\[ *\d+\] (.*)$", line)):
                address, size, name = int(m[1], 16), int(m[2], 16), m[3]
                self.names.setdefault(name, address)
                self.symbols.add((address, name))
                self.size[address] = max(self.size[address], size)
        for line in tool("nm", str(twin)).splitlines():
            if (m := re.match(r"([0-9a-f]{16}) (\S) (.*)$", line)) and m[2] not in "Uu-":
                address, name = int(m[1], 16), m[3]
                if self.names.setdefault(name, address) != address and name.startswith("_$s"):
                    raise TruthError(f"nm and the map place {name} differently")
                self.symbols.add((address, name))
        # The slots of the global offset table have no names in the map; the fixups name their targets.
        self.slots: dict[str, set[int]] = defaultdict(set)
        # What the loader writes at each address: the hex address or the imported symbol.
        self.targets: dict[int, str] = {}
        for line in tool("dyld_info", "-fixups", str(twin)).splitlines():
            words = line.split()
            if len(words) >= 5 and words[2].startswith("0x") and words[3].endswith(("bind", "rebase")):
                self.targets[int(words[2], 16)] = (words[4].split("/", 1)[-1] if words[3].endswith("bind")
                                                   else hex(int(words[4], 16)))
            if len(words) >= 5 and words[1] in ("__got", "__auth_got", "__auth_ptr") and words[2].startswith("0x"):
                if words[3].endswith("bind"):
                    self.slots[words[4].split("/", 1)[-1]].add(int(words[2], 16))
                elif words[3].endswith("rebase"):
                    self.slots[hex(int(words[4], 16))].add(int(words[2], 16))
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


def table_kind(symbol: str) -> str | None:
    if re.fullmatch(r"\$s.*CMf", symbol):
        return "classMetadata"
    if re.fullmatch(r"\$s.*[VO](y.*G)?Mf", symbol):
        return "valueMetadata"
    if re.fullmatch(r"\$s.*MP", symbol):
        return "genericMetadataPattern"
    for suffix, kind in (("WP", "witnessTable"), ("Wp", "witnessTablePattern"), ("WV", "valueWitnessTable")):
        if symbol.startswith("$s") and symbol.endswith(suffix):
            return kind
    return None


def image_truth(build: Path, name: str) -> dict:
    linked = Linked(build / f"{name}.map", build / f"{name}.full")
    module = Module((build / f"{name}.ll").read_text(errors="replace"))
    fixups = {int(address, 16): target for address, target in pointers(build / f"{name}.full")}
    gaps: dict[str, list[str]] = defaultdict(list)
    by_address: dict[int, list[str]] = defaultdict(list)
    for address, symbol in linked.symbols:
        by_address[address].append(symbol)

    def locate(symbol: str) -> int | None:
        entry = module.globals.get(symbol)
        found = linked.find(symbol, bool(entry and "private" in entry["linkage"]))
        return None if found is None else linked.names[found]

    def spelled(symbol: str) -> str:
        return symbol[1:] if symbol.startswith("\x01") else "_" + symbol

    def resolve(symbol: str, addend: int):
        """(address or None, symbol) of what the IR names."""
        entry = module.globals.get(symbol)
        if entry and re.search(r"\.ptrauth(\.\d+)?$", symbol):
            target = module.constant(symbol)[1][0][2]
            return resolve(target[1], target[2] + addend)
        if entry and symbol.startswith("got.") and locate(symbol) is None:
            target = symbol[4:]
            inner = locate(target)
            slots = linked.slots.get(spelled(target), set()) | (linked.slots.get(hex(inner), set()) if inner else set())
            if not slots:
                gaps["pointer slot not found"].append(symbol)
                return None, spelled(symbol)
            return min(slots) + addend, "slot for " + spelled(target)
        if symbol in module.aliases:
            found = locate(symbol)
            if found is None:
                return resolve(module.aliases[symbol], addend)
        found = locate(symbol)
        if found is None and entry and symbol.isdigit():
            # The linker renames an unnamed global. It is the one of that size whose fixups
            # are exactly the pointers the IR puts in it.
            ir_type, fields = module.constant(symbol)
            wanted = {}
            for offset, width, value in fields:
                if width == 8 and isinstance(value, tuple) and value[0] == "sym":
                    target, target_symbol = resolve(value[1], value[2])
                    wanted[offset] = hex(target) if target else target_symbol.removeprefix("_")
            size = module.layout(ir_type)[0]
            same = {address for address, other in linked.symbols
                    if other.startswith("___unnamed") and linked.size.get(address) == size
                    and {at - address: fixups[at] for at in range(address, address + size) if at in fixups} == wanted}
            if len(same) == 1:
                found = min(same)
        if found is None:
            if entry:
                gaps["reference to a symbol the map lacks"].append(symbol)
            return None, spelled(symbol) + (f"+{addend}" if addend else "")
        return found + addend, spelled(symbol) + (f"+{addend}" if addend else "")

    def relative(value):
        """(address or None, symbol) of the target of a relative word."""
        _, target, origin, addend = value
        return resolve(target[1], target[2] + addend)

    # ------------------------------------------------- class descriptors
    classes: dict[str, dict] = {}
    for symbol in module.globals:
        if not re.fullmatch(r"\$s.*CMn", symbol):
            continue
        kind, fields = module.constant(symbol)
        address = locate(symbol)
        if address is None:
            gaps["class descriptor not linked"].append(symbol)
            continue
        methods, overrides = [], []
        tokens_of = Tokens(module.globals[symbol]["body"])
        tokens_of.next("<{")
        names = []
        while tokens_of.peek() != "}>":
            names.append(tokens_of.peek())
            module.type(tokens_of)
            if tokens_of.peek() == ",":
                tokens_of.next()
        words = {offset: value for offset, _, value in fields}
        for index, type_name in enumerate(names):
            offset = module.member_offset(kind, index)[0]
            if type_name == "%swift.method_descriptor":
                methods.append(offset)
            elif type_name == "%swift.method_override_descriptor":
                overrides.append(offset)

        def implementation(offset):
            value = words.get(offset, 0)
            return relative(value) if isinstance(value, tuple) else (None, None)

        record = {"address": address, "methods": [], "overrides": [], "start": words[methods[0] - 8] if methods else None,
                  "fields": (words.get(36, 0), words.get(40, 0))}
        if words[0] & 0x80:  # generic: the key arguments, and the word of the first
            record["arguments"] = (words.get(56, 0), words[28] - words[32])
        for position, offset in enumerate(methods):
            record["methods"].append((words[methods[0] - 8] + position, address + offset, implementation(offset + 4),
                                      words.get(offset, 0), position))
        for offset in overrides:
            base = relative(words[offset])
            method = relative(words[offset + 4])
            record["overrides"].append((base, method, implementation(offset + 8)))
        classes[symbol] = record
    descriptor_at = {record["address"]: symbol for symbol, record in classes.items()}

    points: dict[str, int] = {}
    for symbol in module.globals:
        if re.fullmatch(r"\$s.*CMf", symbol):
            point = linked.names.get("_" + symbol[:-2] + "N")
            if point is None:
                gaps["class metadata without an address point symbol"].append(symbol)
            else:
                points[symbol] = point

    def ancestors(descriptor: str, seen: set[str]) -> set[str]:
        if descriptor in seen or descriptor not in classes:
            return seen
        seen.add(descriptor)
        parents = {descriptor_at.get(base[0]) for base, _, _ in classes[descriptor]["overrides"]}
        metadata = descriptor[:-2] + "Mf"
        if metadata in points:
            for offset, width, value in module.constant(metadata)[1]:
                at = locate(metadata) + offset - points[metadata]
                if at == 8 and isinstance(value, tuple) and value[0] == "sym":
                    parent = resolve(value[1], value[2])[0]
                    parents |= {m[:-2] + "Mn" for m, point in points.items() if point == parent}
        for parent in parents - {None, descriptor}:
            ancestors(parent, seen)
        return seen

    def hexed(address: int | None) -> str | None:
        return None if address is None else hex(address)

    def field_vectors(descriptor: str) -> list:
        """[class descriptor, number of fields, words to their offsets] for each class of the chain."""
        return sorted([hex(classes[owner]["address"]), *classes[owner]["fields"]]
                      for owner in ancestors(descriptor, set()))

    def generic_vectors(descriptor: str) -> list:
        """[class descriptor, key arguments, word of the first] for each generic class of the chain."""
        return sorted([hex(classes[owner]["address"]), *classes[owner]["arguments"]]
                      for owner in ancestors(descriptor, set()) if "arguments" in classes[owner])

    def requirements(conformance: str) -> list:
        """[address, flags] of each requirement of the local protocol of a conformance."""
        reference = module.constant(conformance)[1][0][2]
        target = reference[1][1] if isinstance(reference, tuple) and reference[0] == "diff" else None
        if target not in module.globals or not target.endswith("Mp") or locate(target) is None:
            return []
        kind, fields = module.constant(target)
        words = {offset: value for offset, _, value in fields}
        tokens_of = Tokens(module.globals[target]["body"])
        tokens_of.next("<{")
        found, position = [], 0
        while tokens_of.peek() != "}>":
            name = tokens_of.peek()
            module.type(tokens_of)
            if tokens_of.peek() == ",":
                tokens_of.next()
            if name == "%swift.protocol_requirement":
                offset = module.member_offset(kind, position)[0]
                found.append([hex(locate(target) + offset), words.get(offset, 0)])
            position += 1
        return found

    def method_rows(descriptor: str):
        chain = ancestors(descriptor, set())
        rows = {}
        for owner in chain:
            for index, at, implemented, flags, declared in classes[owner]["methods"]:
                rows[at] = {"flags": flags, "index": declared, "implementationAddress": hexed(implemented[0]),
                            "offset": 8 * index, "declaredBy": spelled(owner), "method": hex(at),
                            "methodSymbol": next((s for s in by_address[at] if s.endswith("Tq")), None),
                            "implementedBy": spelled(owner), "implementation": implemented[1]}
        # A nearer class has more ancestors, so this order lets the nearest override win.
        for owner in sorted(chain, key=lambda item: len(ancestors(item, set()))):
            for _, method, implemented in classes[owner]["overrides"]:
                if method[0] in rows:
                    rows[method[0]].update(implementedBy=spelled(owner), implementation=implemented[1],
                                           implementationAddress=hexed(implemented[0]))
                else:
                    gaps["override of a method that was not found"].append(f"{owner} {method[1]}")
        return sorted(rows.values(), key=lambda row: row["offset"])

    # ------------------------------------------------- tables
    tables: list[dict] = []
    imported: dict[str, list] = defaultdict(list)
    referenced_conformances: set[str] = set()

    def owner_of(symbol: str, kind: str, fields) -> str | None:
        if kind in ("witnessTable", "witnessTablePattern"):
            return symbol[:-2] + "Mc"
        return symbol[:-2] + "Mn"

    def add(symbol: str, kind: str) -> None:
        address = locate(symbol)
        if address is None:
            gaps[f"{kind} in the IR and not linked"].append(symbol)
            return
        ir_type, fields = module.constant(symbol)
        size = module.layout(ir_type)[0]
        if linked.size.get(address, size) < size:
            gaps["table larger than the map gives it"].append(symbol)
        point = address
        if kind in ("classMetadata", "valueMetadata"):
            found = linked.names.get("_" + symbol[:-2] + "N")
            if found is None:
                gaps["metadata without an address point symbol"].append(symbol)
            else:
                point = found
        owner = owner_of(symbol, kind, fields)
        if kind in ("witnessTable", "witnessTablePattern"):
            first = fields[0][2]
            if isinstance(first, tuple) and first[0] == "sym":
                owner = resolve(first[1], first[2])[1][1:]
            referenced_conformances.add(owner)
        descriptor = locate(owner)
        slots, pointer_words = [], set()
        # Fields that are narrower than a word, and runs of zero words, give the words of metadata.
        parts: dict[int, int] = {}
        for offset, width, value in fields:
            here = address + offset
            if kind in ("classMetadata", "valueMetadata") and width != 8:
                if isinstance(value, int) and width < 8:
                    word = offset - offset % 8
                    parts[word] = parts.get(word, 0) | (value & (1 << 8 * width) - 1) << 8 * (offset - word)
                elif value == 0 and width % 8 == 0:
                    slots += [[here + at - point, None, None, "zero"] for at in range(0, width, 8)]
                else:
                    gaps["metadata field that gives no word"].append(f"{symbol}+{offset}")
                continue
            if isinstance(value, tuple) and value[0] == "diff":
                target, target_symbol = relative(value)
                slots.append([here - point, hex(target) if target else target_symbol, target_symbol, "relative word"])
            elif width == 8 and isinstance(value, tuple):
                target, target_symbol = resolve(value[1], value[2])
                pointer_words.add(here)
                slots.append([here - point, hex(target) if target else target_symbol.removeprefix("_"),
                              target_symbol, "pointer"])
                found = fixups.get(here)
                wanted = hex(target) if target else target_symbol.removeprefix("_")
                if found != wanted:
                    gaps["slot differs from the twin's fixup"].append(f"{symbol}+{offset}: {found} {wanted}")
            elif width == 8:
                slots.append([here - point, None, None, f"integer {value}" if value else "zero"])
            elif kind == "valueWitnessTable":
                slots.append([here - point, None, None, f"integer {value}"])
            if isinstance(value, tuple) and kind != "valueWitnessTable":
                target_name = value[1][1] if value[0] == "diff" else value[1]
                target_name = re.sub(r"\.ptrauth(\.\d+)?$", "", target_name)
                if target_name.startswith("got."):
                    target_name = target_name[4:]
                if target_name.endswith("WV") and target_name not in module.globals:
                    imported[target_name].append([spelled(symbol), here - point, value[0]])
        for offset, value in parts.items():
            slots.append([address + offset - point, None, None, f"integer {value}" if value else "zero"])
        slots.sort(key=lambda slot: slot[0])
        for here in sorted(set(fixups) & set(range(address, address + size))):
            if here not in pointer_words:
                gaps["fixup inside a table that is no IR pointer"].append(f"{symbol}+{here - address}")
        record = {"address": hex(address), "addressPoint": hex(point), "kind": kind, "symbol": spelled(symbol),
                  "owner": "_" + owner, "descriptor": None if descriptor is None else hex(descriptor),
                  "size": size, "slots": slots}
        if kind in ("witnessTable", "witnessTablePattern"):
            record["requirements"] = requirements(owner)
        if kind == "classMetadata" and owner in classes:
            record["fieldVectors"] = field_vectors(owner)
            record["genericVectors"] = generic_vectors(owner)
            record["methods"] = method_rows(owner)
            held = {slot[0]: slot for slot in slots}
            for row in record["methods"]:
                slot = held.get(row["offset"])
                if slot is None:
                    gaps["method outside the metadata"].append(f"{symbol} {row['offset']}")
                    continue
                row["slotSymbol"] = slot[2]
        tables.append(record)

    for symbol in module.globals:
        if kind := table_kind(symbol):
            add(symbol, kind)

    # Generic classes have no static metadata: the slots exist in each instance the runtime makes.
    for symbol, record in classes.items():
        if symbol[:-2] + "Mf" not in module.globals:
            rows = method_rows(symbol)
            tables.append({"address": hex(record["address"]), "addressPoint": None, "kind": "genericClassMethods",
                           "symbol": spelled(symbol), "owner": spelled(symbol), "descriptor": hex(record["address"]),
                           "size": None, "slots": [], "methods": rows})

    # Conformances for which the module emits no table.
    for symbol, entry in module.globals.items():
        if symbol.endswith("Mc") and symbol.startswith("$s") and symbol not in referenced_conformances:
            address = locate(symbol)
            if address is None:
                gaps["conformance descriptor not linked"].append(symbol)
                continue
            ir_type, fields = module.constant(symbol)
            slots = []
            for offset, _, value in fields:
                if isinstance(value, tuple) and value[0] == "diff":
                    target, target_symbol = relative(value)
                    slots.append([offset, hex(target) if target else target_symbol, target_symbol, "relative word"])
            tables.append({"address": hex(address), "addressPoint": None, "kind": "conformanceWithoutStaticTable",
                           "symbol": spelled(symbol), "owner": spelled(symbol), "descriptor": hex(address),
                           "size": module.layout(ir_type)[0], "slots": slots})

    for symbol, users in imported.items():
        tables.append({"address": None, "addressPoint": None, "kind": "importedValueWitnessTable",
                       "symbol": spelled(symbol), "owner": None, "descriptor": None, "size": None, "slots": [],
                       "users": sorted(users)})

    # What each target is, as the demangler says it.
    names = sorted({slot[2].split("+")[0].removeprefix("slot for ") for table in tables for slot in table["slots"] if slot[2]})
    plain = dict(zip(names, tool("swift-demangle", stdin="\n".join(names) + "\n").splitlines()))
    for table in tables:
        for slot in table["slots"]:
            if slot[2]:
                key = slot[2].split("+")[0].removeprefix("slot for ")
                slot[3] = f"{slot[3]}: {plain[key]}" if plain[key] != key else slot[3]
                if "+" in slot[2]:
                    slot[3] += f" (+{slot[2].split('+')[1]})"

    tables.sort(key=lambda item: (item["address"] is None, int(item["address"] or "0", 16), item["symbol"]))
    kinds = {int(item["address"], 16): item["kind"] for item in tables
             if item["address"] and item["kind"] not in ("genericClassMethods", "conformanceWithoutStaticTable")}
    symbols = symbol_table(linked, kinds)
    listed = {int(item["address"], 16) for item in tables if item["address"]}
    listed_points = {int(item["addressPoint"], 16) for item in tables if item["addressPoint"]}
    for row in symbols:
        if row["kind"] in ("value witness table", "protocol witness table", "full type metadata") and \
                not row["section"].endswith(("__got", "__auth_got")) and \
                int(row["address"], 16) not in listed | listed_points:
            gaps["symbol named like a table that is not listed"].append(row["symbol"])
        if row["symbol"].startswith("__MergedGlobals"):
            gaps["merged globals, which this script does not take apart"].append(row["symbol"])
    # What an async function pointer and the mangled name of an associated conformance lead to.
    records, conformances = [], []
    for symbol, entry in module.globals.items():
        asynchronous = entry["body"].startswith("%swift.async_func_pointer ")
        if not asynchronous and not symbol.startswith("associated conformance "):
            continue
        address = locate(symbol)
        if address is None:
            continue  # The linker dropped it, so no slot of the image can lead to it.
        _, fields = module.constant(symbol)
        if asynchronous:
            records.append([hex(address), hexed(relative(fields[0][2])[0]), fields[1][2]])
        else:
            conformances.append([hex(address), hexed(relative(fields[2][2])[0])])

    code = [[hex(start), hex(start + size)] for start, size, segment, section in linked.sections
            if (segment, section) == ("__TEXT", "__text")]
    return {"image": name, "asyncRecords": sorted(records), "associatedConformances": sorted(conformances), "code": code, "tables": tables, "symbols": symbols,
            "gaps": [{"what": what, "count": len(found), "symbols": sorted(found)} for what, found in sorted(gaps.items())]}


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
    parser.add_argument("--build", required=True, type=Path, help="the folder given to build.py as --output")
    parser.add_argument("--only", action="append", help="write the truth of this image (repeatable)")
    options = parser.parse_args()
    folder = options.build.resolve() / "comparison-fixtures" / "dispatch-slots"
    manifest = json.loads((HERE / "manifest.json").read_text())
    (HERE / "truth").mkdir(exist_ok=True)
    for image in manifest["images"]:
        name = image["name"]
        if options.only and name not in options.only:
            continue
        try:
            document = image_truth(folder, name)
        except TruthError as error:
            print(f"{name}: {error}", file=sys.stderr)
            return 1
        text = render(document)
        if any(marker in text for marker in ("/Users", "/private", "/Volumes", "/var/folders")):
            print(f"{name}: a local path marker is inside the truth", file=sys.stderr)
            return 1
        (HERE / "truth" / f"{name}.json").write_text(text)
        count, slots = Counter(), Counter()
        for table in document["tables"]:
            count[table["kind"]] += 1
            slots[table["kind"]] += len(table["slots"])
        print(name, " ".join(f"{k}={count[k]}/{slots[k]}" for k in sorted(count)), "symbols", len(document["symbols"]),
              "gaps", {g["what"]: g["count"] for g in document["gaps"]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
