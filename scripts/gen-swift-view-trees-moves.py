#!/usr/bin/env python3
"""Write docs/swift/swift_view_trees_moves.json: what §8.10 reads of SwiftUI: the modifiers of `View` that a
slot goes through, and the constructors and static members whose metatype is thin.

A modifier is listed when the compiler, given a call of it, passes the view or scene it is called on in x20
and the place of the result in x8. One function is written for each public method of `View`, of `Scene` and
of `ModifiedContent where Modifier == AccessibilityAttachmentModifier` in the SDK's interfaces, with the
method's own parameters, into a library that is compiled at -Onone and -O and never run; the registers are
read from it. A declaration that does not compile, or whose call is inlined, is not listed. `popoverCore` is
internal: it is read in the compiler's own copy of `popover`'s exported implementation, a method whose view
is already in x20.

`thinSelf` names the constructors, static functions and static getters of structs and enums that
SwiftUI and SwiftUICore export, read from their `.tbd` files and demangled: a call of one has no
context register. They stand by context, the shared beginning of the symbol once. Above 400 KB the
types whose name begins with `_` are left out.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import os
import re
import shlex
import subprocess
from typing import NamedTuple

import swift_metadata_reference as M
import swift_view_trees_slots as S

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "swift" / "swift_view_trees_moves.json"
SYMBOL = re.compile(r"\$s7SwiftUI4ViewPAAE(\d+)(.*)")
EXTENSION = re.compile(r"^(?:@[\w.]+(?:\([^)]*\))? )*(?:public )?extension (?:SwiftUI(?:Core)?\.)?View\b")
ACCESSIBLE = re.compile(r"extension (?:SwiftUI(?:Core)?\.)?ModifiedContent where Modifier == "
                        r"(?:SwiftUI\.)?AccessibilityAttachmentModifier \{")
SCENE = re.compile(r"extension (?:SwiftUI(?:Core)?\.)?Scene \{")
BUILDER = re.compile(r"@(?:\w+\.)?ContentBuilder ")  # an attribute that a sample cannot repeat
WRAPPER = re.compile(r"_\$s7SwiftUI4ViewPAAE7popover")
FUNCTION = re.compile(r"\bfunc\s+(`?\w+`?)\s*")


def closing(text: str, start: int) -> int:
    """The index of the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] in "(<[":
            depth += 1
        elif text[i] in ")]" or text[i] == ">" and text[i - 1] != "-":
            depth -= 1
            if not depth:
                return i
    raise ValueError(text)


def split(text: str) -> list[str]:
    """The parts of a list at its top level."""
    parts, depth, start = [], 0, 0
    for i, c in enumerate(text):
        if c in "(<[":
            depth += 1
        elif c in ")]" or c == ">" and text[i - 1] != "-":
            depth -= 1
        elif c == "," and not depth:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def declarations(interface: str, extension: re.Pattern = EXTENSION) -> list[str]:
    """The public methods in the extensions of `View`, or of what `extension` names, each one line of the interface."""
    found, inside = [], False
    for line in interface.splitlines():
        if not inside:
            inside = bool(extension.search(line)) and line.rstrip().endswith("{")
        elif line.startswith("}"):
            inside = False
        elif re.match(r"  (?! )", line) and FUNCTION.search(line) and "static " not in line:
            found.append(line.strip().removesuffix("{").strip())
    return found


def without_default(kind: str) -> str:
    depth = 0
    for i, c in enumerate(kind):
        if c in "(<[":
            depth += 1
        elif c in ")]" or c == ">" and kind[i - 1] != "-":
            depth -= 1
        elif c == "=" and not depth and kind[i + 1:i + 2] != "=" and kind[i - 1] != "=":
            return kind[:i].strip()
    return kind


def sample(number: int, line: str) -> str | None:
    """A function that calls the declared method on its first argument, with its others."""
    line = re.sub(r"\b(?:SwiftUICore|SwiftUI)\.", "", line)
    match = FUNCTION.search(line)
    name, at = match.group(1), match.end()
    try:
        generics = ""
        if line[at] == "<":
            end = closing(line, at)
            generics, at = line[at + 1:end], end + 1
        end = closing(line, at)
        parameters, tail = split(line[at + 1:end]), line[end + 1:]
    except (ValueError, IndexError):
        return None
    if " async" in tail.split("->")[0] or " throws" in tail.split("->")[0] or "->" not in tail:
        return None
    clause = re.search(r" where (.*)$", tail)
    values, passed = [], []
    for index, parameter in enumerate(parameters):
        head, _, kind = parameter.partition(":")
        words = head.split()
        label = "" if words[0] == "_" else words[0] + ": "
        kind = re.sub(r"\bSelf\b", "VV", without_default(kind.strip()))
        if "..." in kind:
            return None
        values.append("_ p%d: %s" % (index, kind))
        passed.append("%sp%d%s" % (label, index, "()" if "@autoclosure" in kind else ""))
    head = ", ".join(["VV: View", *split(re.sub(r"\bSelf\b", "VV", generics))])
    where = " where " + re.sub(r"\bSelf\b", "VV", clause.group(1)) if clause else ""
    return ("@available(macOS 27.0, *)\n@MainActor @inline(never) func s%d<%s>(%s) -> some View%s "
            "{ v.%s(%s) }\n" % (number, head, ", ".join(["_ v: VV", *values]), where, name, ", ".join(passed)))


def compile_samples(samples: dict[int, str], scratch: Path, level: str) -> Path:
    """Build the samples that compile; the others are dropped."""
    source, library = scratch / "Moves.swift", scratch / f"moves{level}.dylib"
    while True:
        text, lines = "import SwiftUI\n", {}
        for number, body in samples.items():
            start = text.count("\n") + 1
            text += body
            lines.update({line: number for line in range(start, text.count("\n") + 1)})
        source.write_text(text)
        build = subprocess.run([*shlex.split(os.environ.get("AIRS_COMPILE_PREFIX", "")), "xcrun", "swiftc", "-parse-as-library", "-emit-library", level,
                                "-target", "arm64-apple-macos15.0", "-module-name", "Moves",
                                "-o", str(library), str(source)], capture_output=True, text=True)
        if not build.returncode:
            return library
        bad = {lines.get(int(n)) for n in re.findall(r"Moves\.swift:(\d+):\d+: error", build.stderr)} - {None}
        if not bad:
            raise SystemExit(build.stderr[-3000:])
        for number in bad:
            del samples[number]


class Probe(S.FunctionFlow):
    """The slot flow of one function of a sample, which notes what each modifier's call is given."""

    def __init__(self, image, function, prefix, receiver):
        self.prefix, self.receiver = prefix, receiver  # the register that holds the view at entry
        self.seen: dict[str, bool] = {}
        super().__init__(image, function, ())

    def entry(self):
        state = super().entry()
        state.regs[self.receiver] = S.address("self")
        return state

    def call(self, state, target, place, depth):
        name = self.image.symbol(target) or ""
        if name.startswith(self.prefix):
            right = state.regs.get(20) == S.address("self") and state.regs.get(8) == S.address("res")
            self.seen[name] = right and self.seen.get(name, True)
        super().call(state, target, place, depth)


def read(library: Path, samples: dict[int, str], context: "Context") -> dict[str, bool]:
    """symbol → whether every call of it in its sample had the view in x20 and the result in x8."""
    data = library.read_bytes()
    image = S.Image(data, M.Reader(data), [], ())
    listing = subprocess.run(["xcrun", "nm", str(library)], capture_output=True, text=True, check=True).stdout
    found: dict[str, bool] = {}
    for row in (line.split() for line in listing.splitlines()):
        if len(row) != 3 or row[1] not in "tT":
            continue
        if context.inlined and WRAPPER.match(row[2]):
            for name, right in Probe(image, int(row[0], 16), context.prefix, 20).seen.items():
                if name.startswith(context.prefix + "11popoverCore"):
                    found[name] = right and found.get(name, True)
        match = re.match(r"_\$s5Moves\d+s(\d+)", row[2])
        if not match or int(match.group(1)) not in samples:
            continue
        method = re.search(r"\{ v\.`?(\w+)`?\(", samples[int(match.group(1))]).group(1)
        for name, right in Probe(image, int(row[0], 16), context.prefix, 0).seen.items():
            symbol = re.match(r"(\d+)(.*)", name[len(context.prefix):])
            if symbol and symbol.group(2)[:int(symbol.group(1))] == method:
                found[name] = right and found.get(name, True)
    return found


class Context(NamedTuple):
    """One kind of receiver: which declarations, how a sample takes it, and how its symbols begin."""
    extension: re.Pattern
    prefix: str
    generic: str = "VV: View"
    receiver: str = "_ v: VV"
    result: str = "some View"
    inlined: bool = False  # only `popover`, whose exported implementation calls an internal method


CONTEXTS = (
    Context(EXTENSION, "$s7SwiftUI4ViewPAAE"),
    Context(ACCESSIBLE, "$s7SwiftUI15ModifiedContentVA2A31AccessibilityAttachmentModifierVRs_rlE",
            receiver="_ v: ModifiedContent<VV, AccessibilityAttachmentModifier>"),
    Context(SCENE, "$s7SwiftUI5ScenePAAE", generic="VV: Scene", result="some Scene"),
    Context(EXTENSION, "$s7SwiftUI4ViewPAAE", inlined=True),
)


def samples_of(context: Context, interfaces: list[str]) -> tuple[int, dict[int, str]]:
    """(the number of declarations, their samples)."""
    lines: dict[str, None] = {}
    for text in interfaces:
        lines.update(dict.fromkeys(declarations(text, context.extension)))
    if context.inlined:
        lines = {line: None for line in lines if re.search(r"func popover\b", line)}
    samples = {}
    for number, line in enumerate(lines):
        text = sample(number, BUILDER.sub("", line) if context.inlined else line)
        if text:
            samples[number] = (text.replace("<VV: View", "<" + context.generic, 1)
                               .replace("_ v: VV", context.receiver, 1)
                               .replace("-> some View", "-> " + context.result, 1))
    return len(lines), samples


NOMINAL = {"Structure", "Enum", "BoundGenericStructure", "BoundGenericEnum"}
DOUBTFUL = {"ThrowsAnnotation", "AsyncAnnotation", "TypedThrowsAnnotation", "ProtocolWitness", "DispatchThunk",
            "MergedFunction", "PartialApplyForwarder", "CurryThunk", "Suffix"}


def thin(tree: str) -> bool:
    """§8.10: a constructor, static function or static getter of a struct or an enum, whose metatype is thin, so that
    a call of it has no context register. `tree` is what `swift-demangle --tree-only` prints for the symbol."""
    nodes = [(len(m.group(1)) // 2, m.group(2)) for m in re.finditer(r"^( *)kind=(\w+)", tree, re.M)]
    if not nodes or DOUBTFUL & {kind for _, kind in nodes}:
        return False

    def kids(i):
        depth, found = nodes[i][0], []
        for j in range(i + 1, len(nodes)):
            if nodes[j][0] <= depth:
                break
            if nodes[j][0] == depth + 1:
                found.append(j)
        return found

    top = [i for i, (depth, _) in enumerate(nodes) if depth == 1]
    if len(top) != 1:
        return False
    member, i = None, top[0]
    if nodes[i][1] == "Allocator":
        member = i
    elif nodes[i][1] == "Static" and kids(i):
        i = kids(i)[0]
        if nodes[i][1] == "Function":
            member = i
        elif nodes[i][1] == "Getter" and kids(i):
            member = kids(i)[0]
    if member is None or not kids(member):
        return False
    context = kids(member)[0]
    if nodes[context][1] == "Extension" and len(kids(context)) > 1:
        context = kids(context)[1]
    return nodes[context][1] in NOMINAL


def thin_self(sdk: str) -> list[str]:
    """The exported symbols of SwiftUI and SwiftUICore that `thin` accepts."""
    symbols: set[str] = set()
    for module in ("SwiftUI", "SwiftUICore"):
        stubs = Path(sdk, "System/Library/Frameworks", module + ".framework", module + ".tbd").read_text()
        symbols.update(s for s in re.findall(r"_(\$s[A-Za-z0-9_$]+)", stubs) if s.endswith(("fC", "FZ", "vgZ")))
    ordered, found = sorted(symbols), []
    for start in range(0, len(ordered), 400):
        batch = ordered[start:start + 400]
        printed = subprocess.run(["xcrun", "swift-demangle", "--tree-only", *batch], capture_output=True,
                                 text=True, check=True).stdout
        trees = re.split(r"^Demangling for .*$\n", printed, flags=re.M)[1:]
        if len(trees) != len(batch):
            raise SystemExit("swift-demangle: %d trees for %d symbols" % (len(trees), len(batch)))
        found.extend(symbol for symbol, tree in zip(batch, trees) if thin(tree))
    return found


def context(symbol: str) -> str:
    """The symbol up to the end of its nominal type, or of its module."""
    at = 2
    end = at
    while True:
        if symbol.startswith(("So", "s", "S"), at) and at == 2:
            at += 2 if symbol.startswith("So", at) else 1
            end = at
            if symbol[2] == "S" and symbol[3:4] != "o":
                return symbol[:4]
            continue
        match = re.compile(r"\d+").match(symbol, at)
        if not match:
            return symbol[:end]
        after = match.end() + int(match.group())
        if symbol[after:after + 1] in ("V", "O", "C"):
            at = end = after + 1
        elif at == 2:
            at = end = after
        else:
            return symbol[:end]


def grouped(symbols: list[str]) -> dict[str, list[str]]:
    """{context: [the rest of each symbol]}; above 400 KB without the types whose name begins with `_`."""
    found: dict[str, list[str]] = {}
    for symbol in symbols:
        prefix = context(symbol)
        found.setdefault(prefix, []).append(symbol[len(prefix):])
    if len(json.dumps(found, separators=(",", ":"))) > 400_000:
        found = {p: r for p, r in found.items() if not re.search(r"\d+_\w*[VOC]$", p)}
    return found


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scratch", required=True, type=Path)
    options = parser.parse_args(argv)
    options.scratch.mkdir(parents=True, exist_ok=True)
    xcrun = lambda *a: subprocess.run(["xcrun", "--sdk", "macosx", *a], capture_output=True, text=True,
                                      check=True).stdout.strip()
    sdk, version = xcrun("--show-sdk-path"), xcrun("--show-sdk-version")
    interfaces = [Path(sdk, "System/Library/Frameworks", module + ".framework/Modules", module + ".swiftmodule",
                       "arm64e-apple-macos.swiftinterface").read_text() for module in ("SwiftUI", "SwiftUICore")]
    counts = [0, 0, 0]  # declarations, samples, compiled
    found: dict[str, bool] = {}
    for context in CONTEXTS:
        declared, samples = samples_of(context, interfaces)
        written = len(samples)
        for level in ("-Onone", "-O"):
            if not samples:
                break
            library = compile_samples(samples, options.scratch, level)
            for name, right in read(library, samples, context).items():
                found[name] = right and found.get(name, True)
        if not context.inlined:  # its declarations are among the first context's
            counts = [a + b for a, b in zip(counts, (declared, written, len(samples)))]
    document = {"sdk": version, "declarations": counts[0], "samples": counts[1], "compiled": counts[2],
                "modifiers": sorted(name for name, right in found.items() if right),
                "thinSelf": grouped(thin_self(sdk))}
    listed = json.dumps(document.pop("thinSelf"), separators=(",", ":"))
    OUTPUT.write_text(json.dumps(document, indent=1)[:-2] + ',\n "thinSelf": ' + listed + "\n}\n")
    document["thinSelf"] = json.loads(listed)
    print({k: v for k, v in document.items() if k not in ("modifiers", "thinSelf")}, "listed",
          len(document["modifiers"]), "thin", len(document["thinSelf"]),
          "seen with other registers", sorted(name for name, right in found.items() if not right))


if __name__ == "__main__":
    main()
