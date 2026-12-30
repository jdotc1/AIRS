#!/usr/bin/env python3
"""Write the toolchain truth for the owned Swift runtime metadata images. Maintainer script; needs Xcode.

Every value comes from the linked twin through nm, otool, dyld_info and
swift-demangle, from the compiler IR, or from the syntax tree. No descriptor is
decoded from image bytes. A field's type is the string that its record in the IR
points to; the syntax tree only supplies what the source declared.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # importing the build script must leave no cache beside it
from build import IMAGES, Image  # noqa: E402

SUFFIXES = ("Mn", "Mp", "Mc", "MF", "MA", "MB", "MQ", "MXM", "MXE", "MXX")
REQUIREMENTS = ("Tq", "Tl", "Tn", "Tb")
PLATFORMS = {"1": "macOS"}
REFERENCE = "_____"
DESCRIBED = ("nominal type descriptor for ", "protocol descriptor for ")
LETTERS = "abcdefghijklmnopqrstuvwxyz"
# Standard types for the second kind of stand-in; one that a string already spells is not used.
INNER = ("SV", "Sv", "SW", "Sw", "Sf", "Su", "Sd", "Sb")
# A reference to an Objective-C protocol points at this local record, not at a Swift descriptor.
OBJC_PROTOCOL = "l_OBJC_PROTOCOL_SYMREF_$_"
PROTOCOL_KINDS = (4, 5, 6)  # field descriptors of protocols hold no records
ENUM_KINDS = (2, 3)
ACCESSOR_REFERENCE = ["i8", 9]
ESCAPE = ["i8", -1]  # 0xFF
DEFAULT_TYPE = "default assoc type "
JOBS = 4


class TruthError(RuntimeError):
    pass


def run(*arguments: str) -> str:
    result = subprocess.run(["xcrun", *arguments], capture_output=True, text=True)
    if result.returncode != 0:
        raise TruthError(f"{arguments[0]} failed: {result.stderr[-2000:]}")
    return result.stdout


def demangle(names) -> dict[str, str | None]:
    """Official text for each name, or None when the demangler gives the name back."""
    ordered = sorted(set(names))
    found: dict[str, str | None] = {}
    for start in range(0, len(ordered), 200):
        chunk = ordered[start:start + 200]
        lines = run("swift-demangle", "-compact", *chunk).split("\n")[:-1]
        if len(lines) != len(chunk):
            raise TruthError("swift-demangle returned a different number of lines")
        found.update((name, None if line == name else line) for name, line in zip(chunk, lines))
    return found


# ---------------------------------------------------------------- compiler IR

TOKEN = re.compile(r'\s*(c"[^"]*"|[@%]"[^"]*"|[@%][-\w$.]+|<\{|\}>|[{}\[\]()<>,=]|-?\d+|[A-Za-z_][\w.]*)')
DEFINITION = re.compile(r'^(@"[^"]*"|@[-\w$.]+) = ([a-z_ ()]*?)\b(constant|global|alias) (.*)$')
TYPE_DEFINITION = re.compile(r'^(%"[^"]*"|%[-\w$.]+) = type (.*)$')


def unescape(text: str) -> bytes:
    return re.sub(rb"\\([0-9A-Fa-f]{2}|\\)",
                  lambda match: b"\\" if match[1] == b"\\" else bytes([int(match[1], 16)]),
                  text.encode())


def symbol_name(token: str) -> str:
    name = token[1:]
    if name.startswith('"'):
        name = unescape(name[1:-1]).decode()
    return name.removeprefix("\x01")


class Tokens:
    def __init__(self, text: str) -> None:
        self.text, self.position = text, 0

    def peek(self) -> str:
        match = TOKEN.match(self.text, self.position)
        return match[1] if match else ""

    def take(self, expected: str | None = None) -> str:
        match = TOKEN.match(self.text, self.position)
        if not match or (expected is not None and match[1] != expected):
            raise TruthError(f"IR syntax near: {self.text[self.position:self.position + 120]}")
        self.position = match.end()
        return match[1]

    def items(self, close: str, item) -> list:
        found = []
        while self.peek() != close:
            found.append(item())
            if self.peek() == ",":
                self.take()
        self.take(close)
        return found


def parse_type(tokens: Tokens):
    """A type as ("int", bits), ("ptr",), ("named", name), ("struct", packed, members) or ("array", n, member)."""
    token = tokens.take()
    if token == "ptr":
        return ("ptr",)
    if re.fullmatch(r"i\d+", token):
        return ("int", int(token[1:]))
    if token.startswith("%"):
        return ("named", token)
    if token in ("{", "<{"):
        return ("struct", token == "<{", tokens.items("}" if token == "{" else "}>", lambda: parse_type(tokens)))
    if token == "[":
        count = int(tokens.take())
        tokens.take("x")
        member = parse_type(tokens)
        tokens.take("]")
        return ("array", count, member)
    raise TruthError(f"IR type not understood: {token}")


def parse_typed(tokens: Tokens):
    kind = parse_type(tokens)
    return kind, parse_value(tokens)


def parse_value(tokens: Tokens):
    token = tokens.take()
    if token.startswith("@"):
        return ("symbol", symbol_name(token))
    if token.startswith('c"'):
        return ("bytes", unescape(token[2:-1]))
    if re.fullmatch(r"-?\d+", token):
        return ("number", int(token))
    if token in ("{", "<{", "["):
        return ("list", tokens.items({"{": "}", "<{": "}>", "[": "]"}[token], lambda: parse_typed(tokens)))
    if token in ("null", "zeroinitializer"):
        return (token,)
    if token in ("trunc", "ptrtoint"):
        tokens.take("(")
        _, value = parse_typed(tokens)
        tokens.take("to")
        parse_type(tokens)
        tokens.take(")")
        return value
    if token in ("add", "sub"):
        while tokens.peek() in ("nuw", "nsw"):
            tokens.take()
        tokens.take("(")
        _, left = parse_typed(tokens)
        tokens.take(",")
        _, right = parse_typed(tokens)
        tokens.take(")")
        return (token, left, right)
    if token == "getelementptr":
        while tokens.peek() in ("inbounds", "nuw", "nusw"):
            tokens.take()
        tokens.take("(")
        kind = parse_type(tokens)
        tokens.take(",")
        _, base = parse_typed(tokens)
        tokens.take(",")
        path = tokens.items(")", lambda: parse_typed(tokens)[1][1])
        return ("element", base, kind, path)
    if token == "ptrauth":
        tokens.take("(")
        parts = tokens.items(")", lambda: parse_typed(tokens)[1])
        return ("auth", parts[0])
    raise TruthError(f"IR value not understood: {token}")


class Module:
    def __init__(self, text: str) -> None:
        self.types: dict[str, str] = {}
        self.definitions: dict[str, str] = {}
        self.aliases: dict[str, str] = {}
        self.cache: dict[str, tuple] = {}
        for line in text.splitlines():
            if match := TYPE_DEFINITION.match(line):
                self.types[match[1]] = match[2]
            elif match := DEFINITION.match(line):
                if "external" in match[2].split():
                    continue
                (self.aliases if match[3] == "alias" else self.definitions)[symbol_name(match[1])] = match[4]

    def constant(self, name: str) -> tuple:
        """(type, value, trailing attribute text) of a defined constant."""
        if name not in self.cache:
            tokens = Tokens(self.definitions[name])
            kind = parse_type(tokens)
            value = parse_value(tokens)
            self.cache[name] = (kind, value, tokens.text[tokens.position:])
        return self.cache[name]

    def resolve(self, kind):
        if kind[0] == "named":
            text = self.types.get(kind[1])
            if text is None:
                raise TruthError(f"IR type without a definition: {kind[1]}")
            return parse_type(Tokens(text))
        return kind

    def layout(self, kind) -> tuple[int, int]:
        """(size, alignment) on arm64."""
        kind = self.resolve(kind)
        if kind[0] == "int":
            size = max(1, kind[1] // 8)
            return size, size
        if kind[0] == "ptr":
            return 8, 8
        if kind[0] == "array":
            size, align = self.layout(kind[2])
            return size * kind[1], align
        offsets, end, align = self.members(kind)
        return end, align

    def members(self, kind) -> tuple[list[int], int, int]:
        offsets, position, widest = [], 0, 1
        for member in kind[2]:
            size, align = self.layout(member)
            if not kind[1]:
                position = (position + align - 1) // align * align
                widest = max(widest, align)
            offsets.append(position)
            position += size
        return offsets, (position + widest - 1) // widest * widest, widest

    def offset(self, kind, path: list[int]) -> int:
        total = path[0] * self.layout(kind)[0]
        for index in path[1:]:
            kind = self.resolve(kind)
            if kind[0] == "struct":
                total += self.members(kind)[0][index]
                kind = kind[2][index]
            else:
                total += index * self.layout(kind[2])[0]
                kind = kind[2]
        return total

    def text_of(self, name: str) -> str | None:
        """The string held by a constant that is only a NUL-terminated byte array."""
        if name not in self.definitions or not (name.startswith(".str") or name.isdigit()):
            return None
        _, value, _ = self.constant(name)
        if value[0] == "bytes" and value[1].endswith(b"\0"):
            return value[1][:-1].decode()
        return "" if value[0] == "zeroinitializer" else None

    def slot_of(self, name: str) -> str | None:
        """The symbol a constant that is one pointer holds."""
        if name in self.definitions and self.definitions[name].startswith("ptr "):
            _, value, _ = self.constant(name)
            value = self.unsigned(value[1] if value[0] == "auth" else value)
            if value[0] == "symbol":
                return value[1]
        return None

    def unsigned(self, value):
        """What an arm64e signing constant wraps: a symbol, or a place inside one."""
        if value[0] == "symbol" and value[1].endswith(".ptrauth") and value[1] in self.definitions:
            return self.constant(value[1])[1][1][0][1]
        return value

    def target(self, value) -> tuple[str, int]:
        """(symbol, string or pointer slot; bytes past it) of a reference."""
        value, past = self.unsigned(value), 0
        if value[0] == "element":
            past = self.offset(value[2], value[3])
            value = value[1]
        if value[0] != "symbol":
            raise TruthError(f"IR reference target not understood: {value[0]}")
        name = value[1]
        if (held := self.slot_of(name)) is not None:
            text = f"*{held}"
        elif (string := self.text_of(name)) is not None:
            text = f"'{string}"
        else:
            text = f"&{name}"
        return text, past

    def words(self, name: str) -> list:
        """The constant, flattened in order. References name their target."""
        found: list = []

        def walk(kind, value, offset: int) -> None:
            resolved = self.resolve(kind)
            if value[0] == "list":
                if resolved[0] == "struct":
                    offsets = self.members(resolved)[0]
                else:
                    step = self.layout(resolved[2])[0]
                    offsets = [index * step for index in range(len(value[1]))]
                for (member, inner), at in zip(value[1], offsets):
                    walk(member, inner, offset + at)
            elif value[0] == "zeroinitializer":
                if resolved[0] == "struct":
                    for member, at in zip(resolved[2], self.members(resolved)[0]):
                        walk(member, value, offset + at)
                elif resolved[0] == "array":
                    step = self.layout(resolved[2])[0]
                    for index in range(resolved[1]):
                        walk(resolved[2], value, offset + index * step)
                else:
                    walk(kind, ("number", 0), offset)
            elif value[0] == "bytes":
                found.append(["i8", list(value[1])])
            elif value[0] == "number":
                found.append(value[1] if resolved == ("int", 32) else [f"i{resolved[1]}", value[1]])
            elif value[0] == "null":
                found.append(None)
            else:
                found.append(reference(value, offset))

        def reference(value, offset: int) -> str:
            added = 0
            while value[0] == "add" and value[2][0] == "number":
                added += value[2][1]
                value = value[1]
            if value[0] == "sub":
                base = value[2]
                own = base == ("symbol", name) and offset == 0
                if base[0] == "element" and base[1] == ("symbol", name):
                    own = self.offset(base[2], base[3]) == offset
                if not own:
                    raise TruthError(f"a relative reference is not relative to its own slot: {name}")
                text, past = self.target(value[1])
            else:
                text, past = self.target(value[1] if value[0] == "auth" else value)
                text = f"={text}"
            # Tag bits added by the compiler and an offset into the target are one displacement.
            return f"{text}+{added + past}" if added + past else text

        kind, value, _ = self.constant(name)
        walk(kind, value, 0)
        return found

    def placed(self, section: str) -> list[str]:
        """Names of the constants the IR places in one section, in order."""
        wanted = re.compile(rf'section "__TEXT, *{section}[,"]')
        return [name for name, text in self.definitions.items() if wanted.search(text)]

    def records(self, section: str) -> list[str]:
        """Targets of the record constants the IR places in one section, in order."""
        return [word for name in self.placed(section) for word in self.words(name) if isinstance(word, str)]

    def symbolic(self, name: str) -> tuple[list[str], list[str]] | None:
        """(text between the references, form of each reference) of a type reference string."""
        if name not in self.definitions:
            return None
        _, value, _ = self.constant(name)
        parts = value[1] if value[0] == "list" else [(None, value)]
        text, forms, index = b"", [], 0
        while index < len(parts):
            item = parts[index][1]
            if item[0] == "bytes":
                text += item[1]
            elif item[0] == "number" and 1 <= item[1] <= 0x17:
                forms.append({1: "direct", 2: "indirect"}.get(item[1], f"kind{item[1]}"))
                text += b"\x01"
                index += 1
            elif item[0] == "number":
                text += bytes([item[1] & 0xFF])
            else:
                return None
            index += 1
        return text.rstrip(b"\0").decode("latin-1").split("\x01"), forms


# ------------------------------------------------------------ type references

def operators(text: str) -> set[str]:
    """Which of substitution (A) and word substitution (0) a mangled fragment uses."""
    found: set[str] = set()
    position, previous = 0, ""
    while position < len(text):
        character = text[position]
        if character.isdigit():
            if punycode := re.compile(r"00(\d+)_?").match(text, position):
                position = punycode.end() + int(punycode[1])
            elif character == "0" and text[position + 1:position + 2].isalpha():
                found.add("0")
                position += 1
            else:
                number = re.compile(r"\d+").match(text, position)
                position = number.end()
                # Digits before "_" are an index, after "S" a repeat count, otherwise an identifier length.
                if previous != "S" and text[position:position + 1] != "_":
                    position += int(number[0])
            previous = ""
        else:
            if character == "A":
                found.add("A")
            previous = character
            position += 1
    return found


def candidate(segments: list[str], referents: list[str]) -> str | None:
    """The complete mangling to demangle, or None when it would need a guess.

    Without referents the string is already complete. With them, a substitution
    anywhere, or a word substitution after the first reference, would change meaning.
    """
    whole = segments[0]
    if referents:
        if "A" in operators(whole):
            return None
        for referent, segment in zip(referents, segments[1:]):
            if (whole and operators(referent)) or operators(segment):
                return None
            whole += referent + segment
    return whole if whole.startswith("$s") else f"$s{whole}D"


def referent_symbol(target: str) -> str:
    return re.sub(r"\+\d+$", "", target[1:])


def stand_ins(segments: list[str], forms: list[str], targets: list[str]) -> list[tuple[str, list[str]]]:
    """Manglings with a stand-in at each reference, each with the stand-ins' own manglings.

    A symbolic reference adds one substitution and no words. Two stand-ins are
    used, and neither is formed where it could change what follows:

    - a type named by one letter in the standard library module. It adds two
      substitutions (the letter and the type), so no substitution may follow it;
    - a bound standard type such as an array of raw pointers. It adds one, so
      every later index keeps its meaning, but it cannot stand for a protocol or
      take generic arguments.

    Neither has a parent context: where the arguments bind a parent too, the
    demangler refuses the string instead of misplacing them.
    """
    if not targets or set(forms) - {"direct", "indirect", "kind12"}:  # 0x0C: Objective-C protocol
        return []
    kinds = []
    for symbol in map(referent_symbol, targets):
        if symbol.startswith(OBJC_PROTOCOL) or symbol.endswith("Mp"):
            kinds.append("P")
        elif symbol.endswith(("VMn", "OMn", "CMn")):
            kinds.append(symbol[-3])
        else:
            return []
    ways = []
    if len(targets) <= len(LETTERS) and not any("A" in operators(segment) for segment in segments[1:]):
        ways.append([f"s1{letter}{kind}" for letter, kind in zip(LETTERS, kinds)])
    bound = [f"S{outer}y{inner}G" for outer in "aPpRr" for inner in INNER
             if not any(inner in segment for segment in segments)]
    if len(targets) <= len(bound) and "P" not in kinds:
        ways.append(bound[:len(targets)])
    return [(f"$s{segments[0]}{''.join(map(str.__add__, way, segments[1:]))}D", way) for way in ways]


def type_strings(module: Module, strings: dict[str, tuple[str, list[str]]]) -> dict[str, dict]:
    """For each symbolic string: its forms, its official text, or why there is none.

    `strings` maps the local symbol's name to (mangled, referents).
    """
    parsed, referenced = {}, set()
    for name, (mangled, referents) in strings.items():
        held = module.symbolic(name)
        if held is not None and name.startswith(DEFAULT_TYPE):
            if not held[0][0].startswith("\xff"):
                raise TruthError(f"a default associated type does not begin with 0xFF: {name}")
            held = ([held[0][0][1:], *held[0][1:]], held[1])
        if held is None or REFERENCE.join(held[0]) != mangled or len(held[1]) != len(referents):
            raise TruthError(f"IR bytes do not match the symbol: {name}")
        targets = [word for word in module.words(name) if isinstance(word, str)]
        if len(targets) != len(referents):
            raise TruthError(f"IR references do not match the symbol: {name}")
        parsed[name] = (held, referents, targets)
        referenced.update(referent_symbol(target) for target in targets)
    described = demangle(symbol for symbol in referenced if symbol.endswith(("Mn", "Mp")))
    # An Objective-C protocol has its runtime name; one declared in Swift has a mangled one.
    runtime = {symbol: symbol.removeprefix(OBJC_PROTOCOL) for symbol in referenced if symbol.startswith(OBJC_PROTOCOL)}
    swift_named = demangle(name for name in runtime.values() if name.startswith("_Tt"))

    candidates = {name: (candidate(held[0], referents), stand_ins(held[0], held[1], targets))
                  for name, (held, referents, targets) in parsed.items()}
    wanted = [whole for complete, ways in candidates.values() for whole in [complete, *(w for w, _ in ways)] if whole]
    alone = [f"$s{mangled}D" for _, ways in candidates.values() for _, way in ways for mangled in way]
    official = demangle(wanted + alone)

    found = {}
    for name, (held, referents, targets) in parsed.items():
        complete, ways = candidates[name]
        readings = {official[complete]} if complete and official[complete] is not None else set()
        names = []
        for target in targets:
            symbol = referent_symbol(target)
            line = described.get(symbol) or ""
            if symbol in runtime:
                objc = runtime[symbol]
                names.append(swift_named[objc] if objc.startswith("_Tt") else f"__C.{objc}")
                continue
            names.append(next((line.removeprefix(prefix) for prefix in DESCRIBED if line.startswith(prefix)), None))
        for whole, way in ways:
            if official[whole] is None or None in names:
                continue
            shown = [official[f"$s{mangled}D"] for mangled in way]
            replaced = dict(zip(shown, names))
            pattern = "|".join(re.escape(text) + r"(?!\w)" for text in sorted(replaced, key=len, reverse=True))
            used = set(re.findall(pattern, official[whole]))
            if used == set(replaced):
                readings.add(re.sub(pattern, lambda match: replaced[match[0]], official[whole]))
        if len(readings) > 1:
            raise TruthError(f"two ways to read {name} disagree: {sorted(readings)}")
        text = next(iter(readings), None)
        entry = {"forms": held[1], "text": text}
        if text is None:
            entry["reason"] = "demangler" if complete or ways else "substitution"
        found[name] = entry
    return found


# ----------------------------------------------------------------- the image

def read_symbols(path: Path) -> list[tuple[int, str]]:
    found = []
    for line in run("nm", str(path)).splitlines():
        if match := re.match(r"([0-9a-f]{16}) \S (.*)$", line):
            found.append((int(match[1], 16), match[2].removeprefix("_")))
    return sorted(found)


def read_load_commands(path: Path) -> tuple[list[dict], dict]:
    sections, image, current, command = [], {}, None, None
    for line in run("otool", "-l", str(path)).splitlines():
        words = line.split()
        if not words:
            continue
        if words[0] == "cmd":
            command = words[1]
        if words[0] in ("Section", "Load"):
            current = {} if words[0] == "Section" else None
        elif current is not None and words[0] in ("sectname", "segname", "addr", "size"):
            current[words[0]] = words[1]
            if words[0] == "size":
                name = current["sectname"]
                if name.startswith("__swift") or name == "__constg_swiftt":
                    sections.append({"name": f"{current['segname']},{name}",
                                     "address": hex(int(current["addr"], 16)), "size": int(words[1], 16)})
                current = None
        elif command == "LC_UUID" and words[0] == "uuid":
            image["uuid"] = words[1]
        elif command == "LC_BUILD_VERSION" and words[0] in ("platform", "minos", "sdk"):
            image[words[0]] = PLATFORMS.get(words[1], words[1]) if words[0] == "platform" else words[1]
    return sections, image


def read_pointers(path: Path) -> list[list[str]]:
    found = []
    line_form = re.compile(r"\s+(__\w+)\s+(__\w+)\s+(0x[0-9A-F]+)\s+((?:auth-|lazy-|weak-)?(?:rebase|bind))\s+(.*)$")
    for line in run("dyld_info", "-fixups", str(path)).splitlines():
        match = line_form.match(line)
        if not match:
            if re.search(r"\b(rebase|bind)\b", line):
                raise TruthError(f"fixup line not understood: {line}")
            continue
        address, kind, target = int(match[3], 16), match[4], match[5].strip()
        target = re.sub(r"\s*\(div=[^)]*\)", "", target)
        if kind.endswith("rebase"):
            if not re.fullmatch(r"0x[0-9A-F]+", target):
                raise TruthError(f"rebase target not understood: {target}")
            target = hex(int(target, 16))
        else:
            target = target.split("/", 1)[-1].removeprefix("_")
        found.append([hex(address), target])
    return sorted(found, key=lambda item: int(item[0], 16))


# ---------------------------------------------------------------- syntax tree

def syntax_fields(tree: dict) -> list[dict]:
    """Stored properties and enum cases of every struct, class, actor and enum."""
    found: list[dict] = []

    def attributes(node: dict) -> set[str]:
        return {attribute["_kind"] for attribute in node.get("attrs", [])}

    def walk(node) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        if node.get("_kind") in ("struct_decl", "class_decl", "enum_decl"):
            order = 0
            # Function-local types have no usr and @objc classes a C one; the metatype names them too.
            usr = node.get("usr", "")
            entity = f"$s{usr[2:]}" if usr.startswith("s:") else node["interface_type"].removesuffix("mD")
            for member in node.get("members", []):
                kind = member.get("_kind")
                stored = (kind == "var_decl" and member.get("readImpl") == "stored"
                          and not member.get("static"))
                if not stored and kind != "enum_element_decl":
                    continue
                record = {
                    "entity": entity,
                    "name": member["name"]["base_name"]["name"],
                    "order": order,
                    "kind": "case" if kind == "enum_element_decl" else "let" if member.get("let") else "var",
                    "mangled": member["interface_type"],
                }
                if "indirect_attr" in attributes(member):
                    record["indirect"] = True
                if "indirect_attr" in attributes(node):
                    record["enumIndirect"] = True
                found.append(record)
                order += 1
        for value in node.values():
            walk(value)

    walk(tree)
    return found


def split_case(text: str) -> tuple[str, str | None] | None:
    """(enum type, payload) from the text of a case's type, "(E.Type) -> P -> E"."""
    if text.startswith("<"):
        return None
    depth = 0
    for index, character in enumerate(text):
        depth += character == "("
        depth -= character == ")"
        if depth == 0:
            break
    else:
        return None
    head, rest = text[1:index], text[index + 1:]
    if not head.endswith(".Type") or not rest.startswith(" -> "):
        return None
    enum, rest = head[:-len(".Type")], rest[len(" -> "):]
    if rest == enum:
        return enum, None
    if rest.endswith(f" -> {enum}"):
        return enum, rest[:-len(f" -> {enum}")]
    return None


# ------------------------------------------------------------------- one image

def field_descriptors(module: Module, addresses: dict[str, int], size: int) -> list[tuple[str, list]]:
    """(symbol, words) of every field descriptor the IR places in the section, in address order."""
    names = module.placed("__swift5_fieldmd")
    if unlisted := [name for name in names if name not in addresses]:
        raise TruthError(f"field descriptor without a listed symbol: {unlisted[0]}")
    found = [(name, module.words(name)) for name in sorted(names, key=addresses.__getitem__)]
    if sum(16 + 12 * words[4] for _, words in found) != size:
        raise TruthError(f"__swift5_fieldmd holds {size} bytes, which the IR records do not fill")
    return found


def declared_type(field: dict, text: str | None, gaps: Counter) -> str | None:
    """The type the syntax tree declares: the payload of a case, else the property's type."""
    if field["kind"] != "case":
        return text
    parts = split_case(text) if text else None
    if parts is None:
        gaps["casesWhosePayloadTextWasNotSeparated"] += 1
        return None
    return parts[1]


def stored_name(name: str) -> str:
    """A raw identifier with a space is stored in backticks, each space as a no-break space."""
    return "`" + name.replace(" ", "\u00a0") + "`" if " " in name else name


def match_declarations(owner: str, words: list, names: list, declared: list[dict], gaps: Counter,
                       different: dict) -> list[dict | None]:
    """The syntax tree declaration behind each record, or None; raise on an unexplained difference."""
    kind = words[2][1]
    hidden = names[:1] == ["$defaultActor"] or (bool(names) and names[0] is None
                                                and len(names) == len(declared) + 1 and owner.endswith("C"))
    imported = owner.startswith(("$sSo", "$sSC")) and not declared  # C, and types made for it
    if names and all(name is None for name in names):
        gaps["fieldNameWordsThatAreZero"] += len(names)
        if not imported and len(names) != len(declared) + hidden:
            raise TruthError(f"field count differs from the syntax tree: {owner}")
        if kind in ENUM_KINDS or imported:
            return [None] * len(names)
        return [None] * hidden + declared
    own = [stored_name(field["name"]) for field in declared]
    stored = names[hidden:]
    if names != own:
        different[f"{owner}MF"] = {"descriptor": names, "syntaxTree": own}
    if imported:
        return [None] * len(names)
    if (sorted(stored, key=str) != sorted(own) if kind in ENUM_KINDS else stored != own):
        raise TruthError(f"field names differ from the syntax tree: {owner}: {names} and {own}")
    by_name = {stored_name(field["name"]): field for field in declared}
    if len(by_name) != len(declared):  # cases may share a base name
        gaps["declarationsSharingAName"] += len(declared) - len(by_name)
        return [None] * len(names)
    return [None] * hidden + [by_name[name] for name in stored]


def field_records(module: Module, symbols: list[tuple[int, str]], size: int, tree: list[dict],
                  gaps: Counter, different: dict) -> list[dict]:
    """One record for each field record of the image, in section order."""
    addresses = {name: address for address, name in symbols}
    descriptors = field_descriptors(module, addresses, size)
    by_entity: dict[str, list[dict]] = {}
    for field in tree:
        by_entity.setdefault(field["entity"], []).append(field)

    strings, described = {}, set()
    for symbol, words in descriptors:
        described.add(symbol[:-2])
        for held in words[6::3][:words[4]]:
            if held == 0:
                continue
            target = held[1:]
            if not held.startswith("&") or target not in addresses:
                raise TruthError(f"field type without a listed symbol: {symbol}: {held}")
            if target.startswith("symbolic "):
                _, mangled, *referents = target.split(" ")
                strings[target] = (mangled, referents)
    gaps["typesWithFieldsButNoFieldDescriptor"] += len(set(by_entity) - described)
    stored = type_strings(module, strings)
    declared_texts = demangle(field["mangled"] for field in tree)

    records = []
    for symbol, words in descriptors:
        kind, count = words[2][1], words[4]
        if kind in PROTOCOL_KINDS:
            continue
        entity = symbol[:-2]
        owner = f"{entity}Mn"
        if owner not in addresses:
            raise TruthError(f"type descriptor symbol not listed: {owner}")
        names = []
        for word in words[7::3][:count]:
            if word != 0 and not (isinstance(word, str) and word.startswith("'")):
                raise TruthError(f"field name not understood: {symbol}: {word}")
            names.append(word[1:] if word else None)
        matched = match_declarations(entity, words, names, by_entity.get(entity, []), gaps, different)
        key = "payload" if kind in ENUM_KINDS else "text"
        for index, (name, field) in enumerate(zip(names, matched)):
            flags, held = words[5 + 3 * index], words[6 + 3 * index]
            record = {"owner": owner, "index": index, "name": name, "flags": flags}
            text = None
            if held != 0:
                target = held[1:]
                record["type"] = hex(addresses[target])
                if target.startswith("symbolic "):
                    mangled, referents = strings[target]
                    record["mangled"] = mangled
                    if referents:
                        record["referents"] = referents
                    text, reason = stored[target]["text"], stored[target].get("reason")
                else:
                    record["accessor"] = target
                    reason = "accessor"
                if text is None:
                    gaps[f"fieldRecordsWithoutText:{reason}"] += 1
                else:
                    record[key] = text
            if field is None:
                gaps["fieldRecordsNotInTheSyntaxTree"] += 1
            else:
                record["kind"] = field["kind"]
                if name is not None and name != field["name"]:
                    record["declaredName"] = field["name"]
                record.update((mark, True) for mark in ("indirect", "enumIndirect") if field.get(mark))
                declared = declared_type(field, declared_texts[field["mangled"]], gaps)
                if field["kind"] == "case" and text is not None and declared == f"({text})":
                    declared = text  # a case with one unlabelled value: its parameter list, not a tuple
                if declared is None and field["kind"] != "case":
                    gaps["fieldsWithoutDemangledText"] += 1
                if declared is not None and (held == 0 or (text is not None and declared != text)):
                    record["declared"] = declared
                    gaps["fieldRecordsWhoseDeclarationDiffers"] += 1
                elif declared is not None and text is None:
                    record["declared"] = declared
            records.append(record)
    return records


def accessor_strings(module: Module, symbols: list[tuple[int, str]]) -> list[dict]:
    """Strings that are a 0x09 reference to an accessor function, plain or after 0xFF.

    The function is private in the IR, so the image lists no symbol for it.
    """
    in_section = set(module.placed("__swift5_typeref"))
    found = []
    for address, name in symbols:
        if name not in in_section or name.startswith(("symbolic ", DEFAULT_TYPE)):
            continue
        words = module.words(name)
        if words[:1] == [ESCAPE]:
            words = words[1:]
        if words[:1] == [ACCESSOR_REFERENCE]:
            found.append({"address": hex(address), "name": name, "accessor": words[1][1:]})
    return found


def truth(image: Image, build: Path) -> str:
    full = build / f"{image.name}.full"
    swift = not image.source.endswith(".c")
    module = Module((build / f"{image.name}.ll").read_text()) if swift else Module("")
    symbols = read_symbols(full)
    sections, header = read_load_commands(full)
    pointers = read_pointers(full)
    gaps: Counter = Counter()
    lists: dict[str, object] = {}

    # descriptors and requirement symbols
    wanted = [(address, name) for address, name in symbols
              if name.startswith("$s") and name.endswith(SUFFIXES + REQUIREMENTS)]
    names = [name for _, name in wanted]
    texts = demangle(names)
    records = []
    for address, name in wanted:
        record = {"address": hex(address), "name": name, "text": texts[name]}
        if texts[name] is None:
            gaps["symbolsWithoutDemangledText"] += 1
        if name.endswith(REQUIREMENTS) and name in module.aliases:
            tokens = Tokens(module.aliases[name])
            parse_type(tokens)
            tokens.take(",")
            value = parse_value(tokens)
            if value[0] == "element":
                record["aliasOf"] = [value[1][1], value[3][1:]]
        records.append(record)

    defined = [name for name in dict.fromkeys(names) if name.endswith(SUFFIXES)]
    words = {}
    for name in defined:
        if name in module.definitions:
            words[name] = module.words(name)
        else:
            gaps["descriptorSymbolsNotDefinedInTheIR"] += 1
    absent = [name for name in module.definitions
              if name.startswith("$s") and name.endswith(SUFFIXES) and name not in words]
    if absent:
        gaps["descriptorsInTheIRWithoutASymbol"] = len(absent)

    # type, protocol and conformance records
    sizes = {entry["name"].split(",")[1]: entry["size"] for entry in sections}
    listings = {}
    for label, suffix, wanted_sections in (("types", "Mn", ("__swift5_types", "__swift5_types2")),
                                           ("protocols", "Mp", ("__swift5_protos",)),
                                           ("conformances", "Mc", ("__swift5_proto",))):
        listed: list[str] = []
        for section in wanted_sections:
            targets = module.records(section)
            if len(targets) != sizes.get(section, 0) // 4 or sizes.get(section, 0) % 4:
                raise TruthError(f"{image.name}: {section} holds {sizes.get(section, 0)} bytes "
                                 f"but the IR has {len(targets)} records")
            listed += targets
        present = {name for name in defined if name.endswith(suffix)}
        direct = {target[1:] for target in listed if target.startswith("&")}
        listings[label] = {
            "records": len(listed), "symbols": len(present),
            "recordsWithoutALocalSymbol": sorted(set(listed) - {f"&{name}" for name in present}),
            "symbolsNotListed": sorted(present - direct),
        }

    # type reference strings
    references, strings = [], {}
    for address, name in symbols:
        if not name.startswith("symbolic "):
            continue
        _, mangled, *referents = name.split(" ")
        entry = {"address": hex(address), "mangled": mangled}
        if referents:
            entry["referents"] = referents
        strings[name] = (mangled, referents)
        references.append((name, entry))
    read = type_strings(module, strings)
    for name, entry in references:
        if entry.get("referents"):
            entry["forms"] = read[name]["forms"]
        if read[name]["text"] is None:
            gaps["typeReferencesWithoutReferenceText:" + read[name]["reason"]] += 1
        else:
            entry["referenceText"] = read[name]["text"]
    # default associated types: 0xFF and a type string
    defaults, strings = [], {}
    for address, name in symbols:
        if not name.startswith(DEFAULT_TYPE):
            continue
        mangled, *referents = name.removeprefix(DEFAULT_TYPE).split(" ")
        entry = {"address": hex(address), "name": name, "mangled": mangled}
        if referents:
            entry["referents"] = referents
        strings[name] = (mangled, referents)
        defaults.append(entry)
    read = type_strings(module, strings)
    for entry in defaults:
        held = read[entry["name"]]
        if entry.get("referents"):
            entry["forms"] = held["forms"]
        if held["text"] is None:
            gaps["defaultAssociatedTypesWithoutReferenceText:" + held["reason"]] += 1
        else:
            entry["referenceText"] = held["text"]

    accessors = accessor_strings(module, symbols)
    listed = {entry["name"] for entry in accessors + defaults}
    other = Counter(name.split(" ")[0] for _, name in symbols
                    if " " in name and not name.startswith("symbolic ") and name not in listed)

    # field records
    different: dict = {}
    tree = syntax_fields(json.loads((build / f"{image.name}.ast.json").read_text())) if swift else []
    fields = field_records(module, symbols, sizes.get("__swift5_fieldmd", 0), tree, gaps, different)

    reported = {key: value for key, value in sorted(gaps.items()) if value}
    reported["records"] = listings
    if different:
        reported["fieldNamesThatDifferFromTheIR"] = different
    if other:
        reported["otherLocalStringSymbolsNotListed"] = dict(sorted(other.items()))

    lists.update(accessorStrings=accessors, defaultAssociatedTypes=defaults, fields=fields, gaps=reported, image=header, pointers=pointers, sections=sections,
                 symbols=records, typeReferences=[entry for _, entry in references],
                 types2=[word[1:] for word in module.records("__swift5_types2")], words=words)
    return render(lists)


def compact(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def render(document: dict) -> str:
    """Sorted keys; each list element or map entry on its own line."""
    parts = []
    for key in sorted(document):
        value = document[key]
        if isinstance(value, list) and value:
            body = "[\n" + ",\n".join(compact(item) for item in value) + "\n]"
        elif isinstance(value, dict) and value:
            body = "{\n" + ",\n".join(f"{compact(name)}:{compact(value[name])}" for name in sorted(value)) + "\n}"
        else:
            body = compact(value)
        parts.append(f"{compact(key)}:{body}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", required=True, type=Path, help="output folder of build.py")
    parser.add_argument("--output", required=True, type=Path, help="folder that receives NAME.json")
    parser.add_argument("--only", action="append", choices=[image.name for image in IMAGES],
                        help="write the truth of this image (repeatable)")
    options = parser.parse_args()
    build = options.build.resolve()
    images = [image for image in IMAGES if not options.only or image.name in options.only]
    try:
        with ThreadPoolExecutor(max_workers=JOBS) as pool:
            documents = list(pool.map(lambda image: truth(image, build), images))
    except TruthError as error:
        print(error, file=sys.stderr)
        return 1
    options.output.mkdir(parents=True, exist_ok=True)
    total = 0
    for image, document in zip(images, documents):
        data = document.encode()
        (options.output / f"{image.name}.json").write_bytes(data)
        total += len(data)
        print(f"{image.name:18} {len(data):8}")
    print(f"total {total} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
