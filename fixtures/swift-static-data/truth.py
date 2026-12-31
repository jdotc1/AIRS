#!/usr/bin/env python3
"""Write what the compiler and linker say about the static data of the owned images. Maintainer script; needs Xcode.

Every value comes from the compiler IR, the linker map, nm on the linked twin
and swift-demangle. No image byte is decoded and no reader of the metadata is
used. For an image whose globals the backend merged, the merged constant of the
printed module gives the offset of each record inside it. The uniquing cache of a
shape has no name in the IR; the compiler's assembly (NAME.s) says which symbol
of the map it is.

A table of jumps has no IR: the assembly (NAME.s) gives its entries, their width, the function that uses
it and whether a compare and branch bounds the index before it. Each instruction line is one word of the
linked twin, so a label of the assembly is an address of the twin; the references to the table, the
anchor and every entry are compared with the twin's bytes, and a difference stops the script. An async or
a coroutine function pointer is a constant of the IR of its own type, compared with its bytes too.
`covers` names the kinds of these that a truth file states: without NAME.s it cannot state the tables.

A static array or object is a constant of the IR whose symbol ends in `Tv_r` (complete in the image) or
`Tv_` (initialized at run time, behind a once token). The SIL (NAME.sil) names its type, and the IR the
name of the type that each initialization passes: together they say which record the contract calls for.
A record of an initialized object starts 8 bytes before the object. A type layout is a private constant
`type_layout_...`. `importedLayouts` lists, for each function of the IR that hands layouts to the runtime,
the value witness tables of other modules that it passes 64 bytes after their start.

For the images of the references, `selectorReference`, `classReference` and `protocolReference` are the slots of
the sections of contract §5.16, with what the loader writes there as the reference; `functions` of __text load
from them, which the instructions of the linked twin say (ADRP, then LDR or ADD). `stubCalls` of a slot that a
selector stub loads from are the B and BL of __text to such a stub. `methodList` says that a
relative method list names a selector slot. `otherSlots` are the slots of
those sections, `__got` apart, that the contract makes no record of.

For the images of the strings, a `stringLiteral` is a `.str` constant of the IR of at least 1 byte:
where its bytes stand, its length without the terminating zero, whether it is ASCII and what names it
(`users`). `cstrings` accounts for every byte of __TEXT,__cstring.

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
import bisect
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
TOKEN = re.compile(r'\s*(c"(?:[^"]*)"|@"(?:[^"\\]|\\.)*"|@[-\w.$]+|%"(?:[^"\\]|\\.)*"|%[-\w.$]+|<\{|\}>|-?\d+\.\d+(?:e[-+]?\d+)?|0x[0-9A-F]+|-?\d+|[\w.]+|[{}\[\](),<>*])')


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
        if token == "<":
            count = int(tokens.next())
            tokens.next("x")
            element = self.type(tokens)
            tokens.next(">")
            return ("vector", element, count)
        if token in ("float", "double"):
            return ("int", 4 if token == "float" else 8)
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
        if kind[0] == "vector":
            size = self.layout(kind[1])[0] * kind[2]
            return size, size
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
        if re.fullmatch(r"-?\d+\.\d+(e[-+]?\d+)?|0x[0-9A-F]+", token):
            return token  # a floating-point number, which is never an address
        if token in ("null", "zeroinitializer", "undef", "poison", "false"):
            return 0
        if token == "true":
            return 1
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
        elif head in ("zeroinitializer", "undef", "poison"):
            tokens.next()
            out.append((offset, self.layout(kind)[0], 0))
        elif kind[0] == "vector":
            words = [tokens.next()]
            if words[0] == "splat":
                words.append(tokens.next("("))
            close = ")" if words[0] == "splat" else ">"
            while words[-1] != close:
                words.append(tokens.next())
            out.append((offset, self.layout(kind)[0], " ".join(words)))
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


OBJECT = re.compile(r"\$s.*Tv\d*_r?")
TYPE_LAYOUT = re.compile(r"type_layout_(?!string)\d.*")
# The element types whose size is fixed by their name (contract §5.10): the SIL's spelling, the mangled one, the stride.
ELEMENTS = {"Int": ("Si", 8), "UInt": ("Su", 8), "Double": ("Sd", 8), "Int64": ("s5Int64V", 8),
            "UInt64": ("s6UInt64V", 8), "Float": ("Sf", 4), "Int32": ("s5Int32V", 4), "UInt32": ("s6UInt32V", 4),
            "Int16": ("s5Int16V", 2), "UInt16": ("s6UInt16V", 2), "Bool": ("Sb", 1), "Int8": ("s4Int8V", 1),
            "UInt8": ("s5UInt8V", 1), "String": ("SS", 16), "StaticString": ("s12StaticStringV", 24)}
# The functions of the runtime that take type layouts (contract §4.5).
LAYOUT_CALLS = re.compile(r"call [^@]*@(swift_getTupleTypeLayout[23]?|swift_initEnumMetadata(SingleCase|SinglePayload|MultiPayload)|"
                          r"swift_init(RawStructMetadata2?|StructMetadata|ClassMetadata2?)|swift_updateClassMetadata2?)\(")


def functions(text: str):
    """(name, body) of each function of an IR module."""
    for match in re.finditer(rf"^define [^@\n]*{NAME}\(.*?^}}", text, re.MULTILINE | re.DOTALL):
        yield unescape(match[1] or match[2]), match[0]


def initializations(text: str) -> dict[str, set[tuple[int, str | None]]]:
    """For each object, (the offset in its constant, the name of the type passed) of each initialization. The name
    is None when the metadata does not come from a lookup of a mangled name in the same function."""
    found: dict[str, set] = defaultdict(set)
    for _, body in functions(text):
        lookups = {}
        for line in body.split("\n"):
            if match := re.match(r"\s*(%[-\w.]+) = .*call [^@]*@__swift_instantiateConcreteTypeFromMangledName\w*\((.*)\)", line):
                names = [unescape(a or b) for a, b in re.findall(NAME, match[2])]
                lookups[match[1]] = next((n for n in names if n.endswith("MR")), None)
        for line in body.split("\n"):
            if "@swift_initStaticObject(" not in line or "call" not in line:
                continue
            match = re.search(rf"@swift_initStaticObject\(ptr (?:\w+ )*(%[-\w.]+|{NAME}), ptr (?:\w+ )*"
                              rf"getelementptr [a-z ]*\(i8, ptr {NAME}, i64 (\d+)\)", line)
            if not match:
                raise TruthError(f"an initialization is not understood: {line.strip()[:200]}")
            found[unescape(match[4] or match[5])].add((int(match[6]), lookups.get(match[1])))
    return found


def spelled_element(module: Module, reference: str) -> tuple[str | None, str | None]:
    """Of the typeNameReference of `_ContiguousArrayStorage<T>`: (the bytes of T, None), or (None, the symbol)
    when the name spells T by a symbolic reference. A generic T has a symbol for each of its types, and then the
    text around them when it is more than the brackets."""
    _, fields = module.constant(reference)
    name = module.constant(fields[0][2][1][1])[1]
    values = [value for _, _, value in name]
    text = "".join(value.split("\\00")[0] for value in values if isinstance(value, str))
    targets = [value[1][1] for value in values if isinstance(value, tuple)]
    if len(targets) >= 2 and text.startswith("y") and text.endswith("G"):  # the class of the array, then T
        rest = [text] if text.strip("yG") else []
        return None, " ".join([target.removeprefix("got.") for target in targets[1:]] + rest)
    if len(targets) == 1 and text.startswith("y") and text.endswith("G"):
        return text[1:-1], None
    raise TruthError(f"the name of {reference} is not understood: {values}")


def sil_types(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pattern = r"^sil_global (?:[a-z_]+ |\[\w+\] )*@(\$s\S*Tv\d*_) : \$(.*?) = \{"
    return dict(re.findall(pattern, path.read_text(errors="replace"), re.MULTILINE))


def imported_layouts(text: str, module: Module, linked: "Linked") -> list[dict]:
    rows = []
    for name, body in functions(text):
        if not LAYOUT_CALLS.search(body):
            continue
        # 64 bytes, written as bytes or, without optimization, as eight pointers.
        symbols = sorted({found[2] or found[3] for found in re.finditer(
            r'getelementptr [a-z ]*\((i8, ptr @"?(\$[^",)]*WV)"?, i(?:32|64) 64|ptr, ptr @"?(\$[^",)]*WV)"?, i(?:32|64) 8)\)', body)
            if (found[2] or found[3]) not in module.globals})
        if symbols:
            found = linked.find(name, False)
            rows.append({"function": name, "address": hex(linked.names[found]) if found else None, "symbols": symbols})
    return sorted(rows, key=lambda row: row["function"])


FUNCTION_POINTERS = {"%swift.async_func_pointer ": "asyncFunctionPointer",
                     "%swift.coro_func_pointer ": "coroutineFunctionPointer"}
JUMP_LABEL = re.compile(r"lJTI\d+_\d+")
BRANCH = re.compile(r"(?:b|b\.\w+|cbn?z|tbn?z)\s+(?:[^,]+,\s*)*(L\w+)")


class Twin:
    """The bytes of the linked twin, by address."""

    def __init__(self, path: Path) -> None:
        self.data = path.read_bytes()
        self.segments = []
        offset = 32
        for _ in range(int.from_bytes(self.data[16:20], "little")):
            command, size = (int.from_bytes(self.data[offset + at:offset + at + 4], "little") for at in (0, 4))
            if command == 0x19:  # LC_SEGMENT_64
                address, _, start, length = (int.from_bytes(self.data[offset + at:offset + at + 8], "little")
                                             for at in (24, 32, 40, 48))
                self.segments.append((address, length, start))
            offset += size

    def number(self, address: int, width: int, signed: bool = False) -> int:
        for start, length, at in self.segments:
            if start <= address and address + width <= start + length:
                return int.from_bytes(self.data[at + address - start:at + address - start + width], "little", signed=signed)
        raise TruthError(f"{address:#x} is not in the file")


def formed(twin: Twin, address: int, page_at: int | None = None) -> int | None:
    """What the ADR at `address` gives, or the ADD there of the ADRP at `page_at`."""
    def far(word: int) -> int:
        value = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
        return value - (1 << 21) if value >> 20 else value

    word = twin.number(address, 4)
    if word & 0x9F000000 == 0x10000000:
        return address + far(word)
    if page_at is not None and word & 0xFFC00000 == 0x91000000:
        page = twin.number(page_at, 4)
        if page & 0x9F000000 == 0x90000000:
            return (page_at & ~0xFFF) + (far(page) << 12) + (word >> 10 & 0xFFF)
    return None


def assembly(path: Path) -> tuple[list[dict], dict[str, list[str]]]:
    """The functions (instructions and the places of their labels) and the tables of jumps of the assembly."""
    functions_found, tables = [], {}
    current = table = None
    for line in path.read_text(errors="replace").split("\n"):
        if match := re.match(r'^("[^"]*"|[^\s:;"]+):', line):
            label = match[1].strip('"')
            table = None
            if JUMP_LABEL.fullmatch(label):
                table = tables.setdefault(label, [])
            elif current is not None and label.startswith("L"):
                current["labels"][label] = len(current["words"])
            elif current is None and label.startswith("_"):
                current = {"symbol": label, "words": [], "labels": {}, "aligned": False}
        elif line.strip() == "; -- End function":
            # Not every function has call frame information; each has this line.
            if current is not None:
                functions_found.append(current)
                current = None
        elif line.startswith("\t"):
            text = " ".join(line.split(";")[0].split())
            if not text:
                continue
            if table is not None and text.split()[0] in (".byte", ".short", ".long"):
                table.append(text)
            elif text == ".cfi_endproc" and current is not None:
                current["closed"] = True  # what follows aligns the tables
            elif current is not None and current["words"] and not current.get("closed") and text.startswith(".p2align"):
                current["aligned"] = True  # padding would move every later label
            elif current is not None and not text.startswith("."):
                current["words"].append(text)
    return functions_found, tables


def bound_of(function: dict, load: int, index: int, targets: set[int]) -> tuple[int | None, int | None]:
    """(entries that a compare and branch before the load allows, entries that a conditional select allows)."""
    words = function["words"]
    checked = clamped = None
    at = load
    while at > 0 and at not in targets:
        at -= 1
        text = words[at]
        if match := re.fullmatch(r"b\.(hi|hs) \S+", text):
            compare = re.fullmatch(rf"cmp [wx]{index}, #(\d+)", words[at - 1])
            if compare:
                checked = int(compare[1]) + (match[1] == "hi")
            break
        if re.match(r"(b|br\w*|ret\w*|bl\w*|cbn?z|tbn?z|b\.\w+)\b", text):
            break
        if match := re.fullmatch(rf"csel x{index}, x{index}, xzr, ls", text):
            compare = re.fullmatch(rf"cmp x{index}, #(\d+)", words[at - 1])
            if not compare:
                raise TruthError(f"a select of the index without its compare: {function['symbol']}")
            clamped = int(compare[1]) + 1
        elif match := re.fullmatch(rf"mov [wx]{index}, [wx](\d+)", text):
            index = int(match[1])
        elif re.match(rf"(?!cmp |str|stp|stur)\S+ [wx]{index}\b", text):
            break
    return checked, clamped


def jump_tables(build: Path, name: str, linked: "Linked", twin: Twin) -> list[dict]:
    functions_found, tables = assembly(build / f"{name}.s")
    found: dict[str, dict] = {}
    for function in functions_found:
        words, labels = function["words"], function["labels"]
        uses = [(at, match[1], match[2]) for at, text in enumerate(words)
                if (match := re.fullmatch(r"adrp (x\d+), (lJTI\w+)@PAGE", text))]
        if not uses:
            continue
        symbol = function["symbol"]
        start = linked.names.get(symbol)
        if start is None or function["aligned"] or not 0 <= linked.size[start] - 4 * len(words) <= 15:
            raise TruthError(f"{name}: the words of {symbol} are not those of the linked function")
        targets = {labels[match[1]] for text in words if (match := BRANCH.fullmatch(text)) and match[1] in labels}
        targets |= {labels[label] for entries in tables.values() for entry in entries
                    for label in re.findall(r"L\w+", entry)[:1] if label in labels}

        def following(at: int, pattern: str) -> tuple[int, re.Match]:
            for later in range(at + 1, len(words)):
                if match := re.fullmatch(pattern, words[later]):
                    return later, match
            raise TruthError(f"{name}: no {pattern} behind a table of {symbol}")

        for page, register, label in uses:
            add, match = following(page, rf"add (x\d+), {register}, {label}@PAGEOFF")
            base = match[1]
            load, match = following(add, rf"(ldr[bh]?|ldrs[bhw]) [wx](\d+), \[{base}, [wx](\d+)(?:, \w+(?: #\d)?)?\]")
            mnemonic, loaded, index = match[1], match[2], int(match[3])
            signed = mnemonic.startswith("ldrs")
            width = 1 if mnemonic.endswith("b") else 2 if mnemonic.endswith("h") else 4
            jump, match = following(load, rf"add (x\d+), (x\d+), (x\d+)(?:, lsl #(\d))?")
            if f"x{loaded}" not in match.groups()[1:3]:
                raise TruthError(f"{name}: the add behind a table of {symbol} does not use what it loads")
            anchor_register = match[2] if match[3] == f"x{loaded}" else match[3]
            shift = int(match[4] or 0)
            if words[jump + 1] != f"br {match[1]}":
                raise TruthError(f"{name}: no branch behind a table of {symbol}")
            adr = next((at for at in range(jump - 1, -1, -1)
                        if words[at].startswith(f"adr {anchor_register}, ")), None)
            if adr is None:
                raise TruthError(f"{name}: a table of {symbol} has no anchor")
            anchor_label = words[adr].split()[-1]
            anchor = start + 4 * labels[anchor_label]
            address = linked.names.get(label)
            entries = tables.get(label)
            if address is None or not entries:
                raise TruthError(f"{name}: {label} is not in the map or the assembly")
            if formed(twin, start + 4 * adr) != anchor or formed(twin, start + 4 * add, start + 4 * page) != address:
                raise TruthError(f"{name}: the linked words of {symbol} do not form the anchor or {label}")
            references = []
            for number, entry in enumerate(entries):
                directive, expression = entry.split(" ", 1)
                part = re.fullmatch(r"\((L\w+)-(L\w+)\)>>2|(L\w+)-(L\w+)", expression)
                target, origin = (part[1] or part[3], part[2] or part[4]) if part else (None, None)
                if {".byte": 1, ".short": 2, ".long": 4}[directive] != width or origin != anchor_label \
                        or shift != (2 if part[1] else 0):
                    raise TruthError(f"{name}: the entry {entry} of {label} is not understood")
                value = twin.number(address + number * width, width, signed)
                if anchor + (value << shift) != start + 4 * labels[target]:
                    raise TruthError(f"{name}: entry {number} of {label} differs from the image")
                references.append([number * width, hex(start + 4 * labels[target]),
                                   {"form": "scaled", "role": "case", "targetKind": "code", "width": width}])
            count = len(entries)
            if not 0 <= linked.size[address] - count * width <= 15:
                raise TruthError(f"{name}: {label} has another size in the map")
            checked, clamped = bound_of(function, load, index, targets)
            # The number of entries is the table's. A bound can be wider, when the compiler leaves cases out.
            if any(limit is not None and limit < count for limit in (checked, clamped)):
                raise TruthError(f"{name}: {label} has {count} entries and its bound is {checked} or {clamped}")
            record = {"address": hex(address), "kind": "jumpTable", "size": count * width, "count": count,
                      "stride": width, "anchor": hex(anchor), "shift": shift, "function": hex(start),
                      "functionSymbol": symbol, "checked": checked is not None and clamped is None,
                      "references": references}
            if signed:
                record["signed"] = True
            if clamped is not None:
                record["clamped"] = True  # a conditional select forces an index out of range to 0
            if (limit := clamped if clamped is not None else checked) is not None:
                record["bound"] = limit  # the entries that the clamp or the check allows
            if label in found:
                other = found[label]
                if any(other.get(key) != record.get(key) for key in record.keys() - {"checked", "bound", "clamped"}):
                    raise TruthError(f"{name}: two uses of {label} differ")
                record["checked"] = record["checked"] and other["checked"]
                if other.get("clamped"):
                    record["clamped"] = True
            found[label] = record
    stated = {symbol for _, symbol in linked.symbols if JUMP_LABEL.fullmatch(symbol)}
    if stated != set(found) or set(tables) != set(found):
        raise TruthError(f"{name}: tables without a use: {sorted(stated ^ set(found))}")
    return list(found.values())


def record_kind(name: str, section: str | None, body: str) -> str | None:
    bare = name.removeprefix("\x01")
    for start, kind in FUNCTION_POINTERS.items():
        if body.startswith(start):
            return kind
    if OBJECT.fullmatch(bare):
        return "staticObject"  # which of the three kinds is decided from its contents
    if TYPE_LAYOUT.fullmatch(bare):
        return "typeLayout"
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
                         r"_\$s.*X[Gg](Mq)?|l_OBJC_PROTOCOL_SYMREF_\$.*|_\$s.*Mc|"
                         r"_\$s.*Tv\d*_r?|l_type_layout_\d.*|_\$s.*Tu|_\$s.*Twc")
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
    twin = Twin(build / f"{name}.full")
    text = (build / f"{name}.ll").read_text(errors="replace")
    started = initializations(text)
    silTypes = sil_types(build / f"{name}.sil")
    # A string literal that has no symbol in the map but its text.
    literals = {symbol: "literal string: " + found[1] for symbol, entry in plain.globals.items()
                if "private" in entry["linkage"] and (found := re.search(r'c"([^"\\]*)\\00"', entry["body"]))}
    covered: set[int] = set()  # the symbols of the objects, which can stand before their records
    renamed: dict[str, str] = {}  # an unnamed global of the IR to its symbol in the map

    def resolve(module: Module, symbol: str, addend: int):
        symbol = renamed.get(symbol, symbol)
        entry = module.globals.get(symbol) or plain.globals.get(symbol)
        if re.search(r"\.ptrauth(\.\d+)?$", symbol) and entry:
            _, fields = module.constant(symbol) if symbol in module.globals else plain.constant(symbol)
            target = fields[0][2]
            return resolve(module, target[1], target[2] + addend)
        found = linked.find(symbol, bool(entry and "private" in entry["linkage"]))
        if found is None and literals.get(symbol) in linked.names:
            found = literals[symbol]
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
            if value[0] == "sym" and not -(1 << 48) < value[2] < 1 << 48:
                # The text of a long String: its address less 32, with bit 63 set.
                references.append([here, None, {"declined": "taggedPointer"}])
            elif value[0] == "diff":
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
        if kind_name in FUNCTION_POINTERS.values():
            function_pointer(record, fields[:], self_symbol, address, size, base)
        records[(address, kind_name)] = record

    def function_pointer(record, fields, symbol: str, address: int, size: int, base: int) -> None:
        """An async or coroutine function pointer: the function, the context size and, of a coroutine, its type."""
        words = {offset - base: value for offset, _, value in fields if base <= offset < base + size}
        target, context = record["references"][0][1], words[4]
        if twin.number(address, 4, True) != int(target, 16) - address or twin.number(address + 4, 4) != context \
                or (size == 16 and twin.number(address + 8, 8) != words[8] % (1 << 64)):
            raise TruthError(f"{name}: {symbol}+{base} differs from the image")
        record.update(contextSize=context, function=target)
        record["references"][0].append({"form": "relative", "role": "function", "targetKind": "code", "width": 4})

    def static_object(module: Module, symbol: str, kind, fields, address: int, self_symbol: str, base: int) -> None:
        """The record of the constant of type `kind` at `base` bytes into the global `self_symbol`, at `address`."""
        covered.add(address)
        length = module.layout(kind)[0]
        words = {offset - base: value for offset, _, value in fields if base <= offset < base + length}
        complete = symbol.endswith("r")
        offset = 0 if complete else module.member_offset(kind, 1)[0]  # the token area stands before the object
        stated = silTypes.get(symbol.removesuffix("r"))
        if stated is None:
            raise TruthError(f"{name}: the SIL does not give the type of {symbol}")
        array = re.fullmatch(r"_ContiguousArrayStorage<(.*)>", stated)
        element = ELEMENTS.get(array[1]) if array else None
        start = address if complete else address + offset - 8
        record = {"address": hex(start), "objectType": stated, "symbol": symbol}
        if array:
            count, capacity = words.get(offset + 16), words.get(offset + 24)
            if not isinstance(count, int) or count < 1 or capacity not in (2 * count, 2 * count + 1):
                raise TruthError(f"{name}: the count of {symbol} is not understood")
            record.update(elementType=array[1])
        if complete:
            isa = words.get(0)
            if not (array and isinstance(isa, tuple) and isa[1].startswith("$ss20__StaticArrayStorageCN")):
                raise TruthError(f"{name}: {symbol} is not a complete array")
            record.update(kind="staticArrayHeader", size=32, count=count,
                          references=describe(module, "", fields, start, self_symbol, base, 32))
        else:
            if any(words.get(at, 0) != 0 for at in range(0, offset + 16)):
                raise TruthError(f"{name}: the header of {symbol} is not zero")
            calls = started.get(symbol, set())
            if not calls or {at for at, _ in calls} != {offset}:
                raise TruthError(f"{name}: the initializations of {symbol} are not understood: {calls}")
            # §4.5: an initialization without a name of its own does not take the name from another.
            names = {passed for _, passed in calls if passed}
            passed = names.pop() if len(names) == 1 else None
            named = re.fullmatch(r"\$ss23_ContiguousArrayStorageCy(.*)GMR", passed or "")
            record.update(addressPoint=hex(start + 8), passedName=passed)
            if not named:
                record.update(kind="staticObjectHeader", size=24, references=[])
            else:
                if not array:
                    raise TruthError(f"{name}: {symbol} is initialized as an array and is not one")
                text_of, symbol_of = spelled_element(plain, passed)
                record.update(elementSpelling="text " + text_of if symbol_of is None else "symbol " + symbol_of)
                # §5.10: T is a text of the table, or the descriptor of a type of the standard library.
                fixed = next((item for item in ELEMENTS.values() if item[0] == text_of or
                              item[0].startswith("s") and symbol_of == f"$s{item[0]}Mn"), None)
                if fixed is not None and fixed != element:
                    raise TruthError(f"{name}: {symbol} holds {array[1]} and is initialized as {text_of}")
                if element:
                    mangled, stride = element
                    room = length - offset - 32  # the last element has no padding after it
                    if not 0 <= count * stride - room < stride and not 0 <= room - count * stride < 8:
                        raise TruthError(f"{name}: {symbol} has {room} bytes for {count} elements of {stride}")
                    record.update(elementStride=stride)
                if fixed is None:
                    record.update(kind="staticArrayHeader", size=40, count=count, references=[])
                else:
                    mangled, stride = fixed
                    size = 40 + count * stride
                    record.update(kind="staticArray", size=size, count=count, stride=stride, element=mangled,
                                  references=describe(module, "", fields, start, self_symbol, base + offset - 8, size))
        if array:
            # Every word of an element that holds an address, also where the record does not reach it.
            first = 32 if complete else 40
            words_of = describe(module, "", fields, start + first, self_symbol, base + offset + 32, length - offset - 32)
            record["elementWords"] = [[at + first, *rest] for at, *rest in words_of]
        records[(start, record["kind"])] = record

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
        if fields == [(0, merged.layout(kind)[0], 0)]:
            continue  # zero-filled words that the backend merged, such as once tokens: no record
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
            if kind_name == "staticObject":
                static_object(merged, match, member, fields, address, whole, offset)
            elif kind_name:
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
        if kind_name == "staticObject":
            static_object(plain, symbol, kind, fields, address, symbol, 0)
            continue
        if kind_name == "typeLayout":
            if linked.section(address) != "__TEXT,__const" or size != 24 or len(fields) != 4:
                raise TruthError(f"{name}: {symbol} is not a type layout")
            words = [value for _, _, value in fields]
            records[(address, kind_name)] = {
                "address": hex(address), "kind": kind_name, "size": 24, "references": [], "layoutSize": words[0],
                "stride": words[1], "flags": hex(words[2]), "extraInhabitants": words[3]}
            continue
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

    covers = ["asyncFunctionPointer", "coroutineFunctionPointer"]
    if (build / f"{name}.s").exists():
        covers.append("jumpTable")
        for record in jump_tables(build, name, linked, twin):
            records[(int(record["address"], 16), "jumpTable")] = record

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

    listed = {address for address, _ in records} | covered
    for address, symbol in sorted(linked.symbols):
        if MAP_RECORDS.fullmatch(symbol) and address not in listed:
            gaps[("map symbol named like a record without one", "symbol")].append(symbol)

    kinds: dict[int, str] = {}
    for address, kind_name in records:
        kinds[address] = kind_name
    layouts = imported_layouts(text, plain, linked)
    return {
        "image": name,
        "covers": covers,
        **({"importedLayouts": layouts} if layouts else {}),
        "records": [records[key] for key in sorted(records)],
        "symbols": symbol_table(linked, kinds),
        "slots": [[hex(address), linked.targets[address]] for address in sorted(linked.targets)],
        "gaps": [{"what": what, "kind": kind, "count": len(names), "symbols": sorted(names)}
                 for (what, kind), names in sorted(gaps.items())],
    }


# The private constant that the IR writes for a string of the source; a metadata name is not `unnamed_addr`.
STRING_CONSTANT = re.compile(r"\.str(\.\d+\..*)?", re.DOTALL)


def string_bytes(body: str) -> bytes | None:
    """The bytes of `[N x i8] c"..."` or `[N x i8] zeroinitializer`, the terminating zero included."""
    if found := re.match(r'\[(\d+) x i8\] c"([^"]*)"', body):
        data = re.sub(rb"\\([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), found[2].encode())
    elif found := re.match(r"\[(\d+) x i8\] zeroinitializer", body):
        data = bytes(int(found[1]))
    else:
        return None
    if len(data) != int(found[1]):
        raise TruthError(f"a string constant has not the length that its type states: {body[:80]}")
    return data


def literal_use(line: str, symbol: str) -> str:
    """How one line of the IR uses a string constant: `object` (the address minus 32, of a string's object word),
    `chosen` (that, as one of several in a select or phi), `call` (of String's literal initializer), `c` (an argument
    of a C function) or `static` (the plain address, as a StaticString holds it)."""
    if re.search(rf'(sub|add) \(i64 ptrtoint \(ptr @"?{re.escape(symbol)}"? to i64\), i64 (32|9223372036854775776)\)', line):
        return "chosen" if re.search(r"= (select|phi) ", line) else "object"
    if "_builtinStringLiteral" in line:
        return "call"
    return "c" if re.search(r"\bcall (?!swiftcc)", line) else "static"


def add_strings(document: dict, build: Path, name: str) -> None:
    """String literals, and what every byte of __TEXT,__cstring belongs to.

    A literal is a `.str` constant of the IR. One in __cstring is tied to the only string of the map there whose
    bytes in the linked twin are all of its bytes; one that holds a zero byte stands elsewhere, under its own
    name. `users` are the functions and data of the IR that name the constant. The encodings and contents are
    checked against the `string_literal` instructions of the SIL; one of at most 15 bytes is a record only when the
    SIL has it. `notReachedBy` says why the contract's §5.15 has no use that reaches a literal, where the IR says."""
    linked, twin = Linked(build / f"{name}.map", build / f"{name}.full"), Twin(build / f"{name}.full")
    text = (build / f"{name}.ll").read_text(errors="replace")
    module = Module(text)
    sil = (build / f"{name}.sil").read_text(errors="replace")
    # The SIL writes a zero byte as \0 and other bytes as they are or with a backslash.
    escapes = {"0": "\0", "n": "\n", "t": "\t", "r": "\r"}
    in_sil = {re.sub(r"\\(.)", lambda m: escapes.get(m[1], m[1]), found) for found in re.findall(r'string_literal utf8 "((?:[^"\\]|\\.)*)"', sil)}
    start, size = next((start, size) for start, size, segment, part in linked.sections
                       if (segment, part) == ("__TEXT", "__cstring"))

    def content(address: int, length: int) -> bytes:
        return bytes(twin.number(address + at, 1) for at in range(length))

    mapped = {address: linked.size[address] for address, symbol in linked.symbols
              if symbol.startswith("literal string: ") and start <= address < start + size}
    named = lambda body: {unescape(a or b) for a, b in re.findall(NAME, body)}
    users: dict[str, list] = defaultdict(list)
    uses: dict[str, set] = defaultdict(set)
    written = lambda line: {a or b: unescape(a or b) for a, b in re.findall(NAME, line)}
    for function, body in functions(text):
        found = linked.find(function, False)
        for line in body.split("\n")[1:]:
            for spelled, symbol in written(line).items():
                uses[symbol].add(literal_use(line, spelled))
        for symbol in named(body.split("\n", 1)[1]):
            users[symbol].append({"function": function, "address": hex(linked.names[found]) if found else None})
    for symbol, entry in module.globals.items():
        if symbol.startswith("llvm."):
            continue
        found = linked.find(symbol, "private" in entry["linkage"])
        for spelled, target in written(entry["body"]).items():
            uses[target].add(literal_use(entry["body"], spelled))
        for target in named(entry["body"]):
            users[target].append({"data": symbol, "address": hex(linked.names[found]) if found else None})

    claimed: dict[int, tuple[int, str]] = {}
    records, gaps = [], defaultdict(list)
    for symbol, entry in module.globals.items():
        # One with a section of its own is a name of the Objective-C metadata and no literal of the source.
        if not STRING_CONSTANT.fullmatch(symbol) or "unnamed_addr" not in entry["linkage"] or entry["section"]:
            continue
        data = string_bytes(entry["body"])
        if data is None:
            gaps[("string constant not understood", "stringLiteral")].append(symbol)
            continue
        value = data[:-1]
        if b"\0" in value:
            found = linked.find(symbol, True)
            places = [linked.names[found]] if found and content(linked.names[found], len(data)) == data else []
        else:
            places = [address for address, length in mapped.items()
                      if length == len(data) and content(address, length) == data]
        if len(places) != 1:
            # An empty or a short string can be taken from another constant; a large one must have its place.
            if len(value) > 15:
                gaps[("literal without exactly one place", "stringLiteral")].append(symbol)
            continue
        address, = places
        written_by_sil = value.decode() in in_sil
        literal = len(value) > 15 or (len(value) > 0 and written_by_sil)
        if start <= address < start + size:
            claimed[address] = (len(data), "literal" if literal else "empty string" if not value else "other string")
        if literal:
            record = {"address": hex(address), "inSIL": written_by_sil, "kind": "stringLiteral", "references": [],
                      "section": linked.section(address), "size": len(value),
                      "users": sorted(users[symbol], key=lambda user: json.dumps(user, sort_keys=True))}
            if value.isascii():
                record["ascii"] = True
            found = uses[symbol]
            if not start <= address < start + size:
                record["notReachedBy"] = "inConst"
            elif not found & {"object", "call"}:
                if found == {"c"}:
                    record["notReachedBy"] = "cStringOnly"
                elif found == {"static"}:
                    record["notReachedBy"] = "staticStringOnly"
                elif "chosen" in found:
                    record["notReachedBy"] = "chosen"
            records.append(record)

    # What the back-deployment libraries of an older target bring in; the map's other reader leaves it out.
    lines = (build / f"{name}.map").read_text(errors="replace").split("\n")
    archives = {int(m[1]) for line in lines if (m := re.match(r"\[ *(\d+)\] .*\.a\([^)]*\)$", line))}
    for line in lines:
        if (m := re.match(r"0x([0-9A-F]+)\t0x([0-9A-F]+)\t\[ *(\d+)\] ", line)) and int(m[3]) in archives:
            address, length = int(m[1], 16), int(m[2], 16)
            if length and start <= address < start + size and address not in claimed:
                claimed[address] = (length, "string of a linked library")

    cstrings, at = [], start
    for address, (length, what) in sorted(claimed.items()) + [(start + size, (0, ""))]:
        if address < at:
            raise TruthError(f"{address:#x}: two strings overlap")
        if address > at:
            if any(content(at, address - at)):
                gaps[("bytes of __cstring that no string constant of the IR holds", "cstring")].append(hex(at))
            else:
                cstrings.append({"address": hex(at), "size": address - at, "what": "zero padding"})
        if length:
            cstrings.append({"address": hex(address), "size": length, "what": what})
        at = address + length
    document["records"] = sorted(document["records"] + records, key=lambda record: int(record["address"], 16))
    document["cstrings"] = cstrings
    document["covers"] = sorted(document["covers"] + ["stringLiteral"])
    document["gaps"] += [{"what": what, "kind": kind, "count": len(names), "symbols": sorted(names)}
                         for (what, kind), names in sorted(gaps.items())]


# The sections of the Objective-C reference slots and what each kind of slot is (contract §5.16).
REFERENCE_SECTIONS = {"__objc_selrefs": "selectorReference", "__objc_classrefs": "classReference",
                      "__objc_superrefs": "classReference", "__objc_protorefs": "protocolReference",
                      "__got": "classReference"}


def reached_slots(linked: "Linked", twin: "Twin", section: str) -> dict[int, dict[str, set]]:
    """For each address that an instruction of a code section loads from (`loaded`) or forms (`formed`) after an
    ADRP, the functions of the map that do it. Registers are followed through ADRP and ADD alone."""
    start, size = next(((start, size) for start, size, segment, name in linked.sections
                        if (segment, name) == ("__TEXT", section)), (0, 0))
    symbols = sorted((address, symbol) for address, symbol in linked.symbols
                     if start <= address < start + size and not symbol.startswith(("ltmp", "l_anon", "Lloh")))
    starts = [address for address, _ in symbols]
    found: dict[int, dict[str, set]] = defaultdict(lambda: {"loaded": set(), "formed": set()})
    held: dict[int, int] = {}
    pages: set[int] = set()
    function = None
    for at in range(start, start + size, 4):
        index = bisect.bisect_right(starts, at) - 1
        current = symbols[index][1] if index >= 0 else section
        if current != function:
            function, held, pages = current, {}, set()
        word = twin.number(at, 4)
        to, base, immediate = word & 31, word >> 5 & 31, word >> 10 & 0xFFF
        if word & 0x9F000000 == 0x90000000:  # ADRP
            far = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
            held[to] = (at & ~0xFFF) + ((far - (1 << 21) if far >> 20 else far) << 12)
            pages.add(to)
        elif word & 0xFFC00000 == 0xF9400000:  # LDR Xt, [Xn, #imm]
            if base in held:
                found[held[base] + immediate * 8]["loaded"].add(function)
            held.pop(to, None)
        elif word & 0xFFC00000 == 0x91000000:  # ADD Xd, Xn, #imm
            if base in held and base in pages:
                held[to] = held[base] + immediate
                pages.discard(to)
                found[held[to]]["formed"].add(function)
            else:
                held.pop(to, None)
        elif word & 0x7C000000 == 0x14000000 and word >> 31:  # BL
            held = {register: value for register, value in held.items() if register > 18}
    return found


def add_references(document: dict, build: Path, name: str) -> None:
    """The slots of Objective-C selectors, classes and protocols, from the map, the fixups and names of the
    linked twin. `functions` of the text load from a slot, `formedBy` take its address; `stubs` load from it in
    __objc_stubs, which is no code of the contract. A slot of __got is one when it binds a class."""
    linked, twin = Linked(build / f"{name}.map", build / f"{name}.full"), Twin(build / f"{name}.full")

    def text_at(address: int) -> str:
        data = bytearray()
        while byte := twin.number(address + len(data), 1):
            data.append(byte)
        return data.decode("utf-8")

    names: dict[int, list[str]] = defaultdict(list)
    for address, symbol in linked.symbols:
        if not symbol.startswith(("ltmp", "Lloh")):
            names[address].append(symbol)
    listed: dict[str, set[int]] = {"__objc_classlist": set(), "__objc_nlclslist": set(), "__objc_protolist": set()}
    for start, size, segment, section in linked.sections:
        if section in listed and segment != "__TEXT":
            listed[section] |= {int(linked.targets[at], 16) for at in range(start, start + size, 8)}
    classes, protocols = listed["__objc_classlist"] | listed["__objc_nlclslist"], listed["__objc_protolist"]
    code, stubs = reached_slots(linked, twin, "__text"), reached_slots(linked, twin, "__objc_stubs")

    # A relative method list names a selector by the distance from the field to its slot.
    methods = {at + twin.number(at, 4, signed=True) for start, size, _, section in linked.sections
               if section == "__objc_methlist" for at in range(start, start + size, 4)}

    # The calls of selector stubs: each B and BL of the text whose target is the start of a stub that loads from
    # the slot.
    calls: dict[int, list[str]] = defaultdict(list)
    # A stub loads from two slots: that of its selector, and that of objc_msgSend in __got.
    loaded_by = {linked.names[stub]: slot for slot, use in stubs.items() for stub in use["loaded"]
                 if (linked.section(slot) or "").endswith(",__objc_selrefs")}
    for start, size, segment, section in linked.sections:
        if (segment, section) != ("__TEXT", "__text"):
            continue
        for at in range(start, start + size, 4):
            word = twin.number(at, 4)
            if word & 0x7C000000 == 0x14000000:
                offset = word & 0x3FFFFFF
                target = at + ((offset - (1 << 26) if offset >> 25 else offset) << 2)
                if target in loaded_by:
                    calls[loaded_by[target]].append(hex(at))

    records, others, gaps = [], [], defaultdict(list)
    for start, size, segment, section in linked.sections:
        kind = REFERENCE_SECTIONS.get(section)
        if not kind or segment == "__TEXT":
            continue
        for at in range(start, start + size, 8):
            target = linked.targets.get(at)
            if target is None:
                if section != "__got":
                    gaps[("reference slot without a fixup", kind)].append(hex(at))
                continue
            bound = not target.startswith("0x")
            address = None if bound else int(target, 16)
            record = {"address": hex(at), "kind": kind, "size": 8, "section": f"{segment},{section}",
                      "references": [[0, target]]}
            if section == "__objc_selrefs":
                if bound or linked.section(address) != "__TEXT,__objc_methname":
                    gaps[("selector slot that leads to no method name", kind)].append(hex(at))
                    continue
                record["selector"] = text_at(address)
            else:
                known = protocols if section == "__objc_protorefs" else classes
                prefixes = ("_OBJC_CLASS_$_", *(["_OBJC_METACLASS_$_"] if section == "__objc_superrefs" else []))
                if bound and section != "__objc_protorefs" and target.startswith(prefixes):
                    record["symbol"] = target
                elif not bound and address in known:
                    record["symbol"] = sorted(names[address])[0]
                else:
                    # A slot of __got holds any symbol; a metaclass of the image is no listed class.
                    if section != "__got":
                        others.append({"address": hex(at), "section": record["section"],
                                       "symbol": target if bound else sorted(names[address])[0],
                                       "functions": sorted(code.get(at, {}).get("loaded", ()))})
                    continue
            record["functions"] = sorted(code.get(at, {}).get("loaded", ()))
            record["formedBy"] = sorted(code.get(at, {}).get("formed", ()))
            record["stubs"] = at in stubs
            if at in stubs:
                record["stubCalls"] = calls.get(at, [])
            if section == "__objc_selrefs":
                record["methodList"] = at in methods
            records.append(record)
    document["records"] = sorted(document["records"] + records, key=lambda record: int(record["address"], 16))
    document["otherSlots"] = others
    document["covers"] = sorted(document["covers"] + ["classReference", "protocolReference", "selectorReference"])
    document["gaps"] += [{"what": what, "kind": kind, "count": len(found), "symbols": sorted(found)}
                         for (what, kind), found in sorted(gaps.items())]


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
            if name.startswith("strings-"):
                add_strings(document, options.build.resolve(), name)
            if name.startswith("references-"):
                add_references(document, options.build.resolve(), name)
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
