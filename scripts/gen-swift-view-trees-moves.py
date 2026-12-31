#!/usr/bin/env python3
"""Write docs/swift/swift_view_trees_moves.json: the modifiers of `View` that a slot goes through (§8.10).

A modifier is listed when the compiler, given a call of it, passes the view it is called on in x20
and the place of the result in x8. One function is written for each public method of `View` in the
SDK's interfaces, with the method's own parameters, into a library that is compiled at -Onone and -O
and never run; the registers are read from it. A declaration that does not compile, or whose call is
inlined, is not listed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess

import swift_metadata_reference as M
import swift_view_trees_slots as S

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "swift" / "swift_view_trees_moves.json"
SYMBOL = re.compile(r"\$s7SwiftUI4ViewPAAE(\d+)(.*)")
EXTENSION = re.compile(r"^(?:@[\w.]+(?:\([^)]*\))? )*(?:public )?extension (?:SwiftUI(?:Core)?\.)?View\b")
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


def declarations(interface: str) -> list[str]:
    """The public methods in the extensions of `View`, each one line of the interface."""
    found, inside = [], False
    for line in interface.splitlines():
        if not inside:
            inside = bool(EXTENSION.match(line)) and line.rstrip().endswith("{")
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
        build = subprocess.run(["agent-compile", "xcrun", "swiftc", "-parse-as-library", "-emit-library", level,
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
    """The slot flow of a sample, which notes what each modifier's call is given."""

    def __init__(self, image, function):
        self.seen: dict[str, bool] = {}
        super().__init__(image, function, ())

    def entry(self):
        state = super().entry()
        state.regs[0] = S.address("self")
        return state

    def call(self, state, target, place, depth):
        name = self.image.symbol(target) or ""
        if SYMBOL.match(name):
            right = state.regs.get(20) == S.address("self") and state.regs.get(8) == S.address("res")
            self.seen[name] = right and self.seen.get(name, True)
        super().call(state, target, place, depth)


def read(library: Path, samples: dict[int, str]) -> dict[str, bool]:
    """symbol → whether every call of it in its sample had the view in x20 and the result in x8."""
    data = library.read_bytes()
    image = S.Image(data, M.Reader(data), [], ())
    listing = subprocess.run(["xcrun", "nm", str(library)], capture_output=True, text=True, check=True).stdout
    found: dict[str, bool] = {}
    for row in (line.split() for line in listing.splitlines()):
        match = len(row) == 3 and row[1] in "tT" and re.match(r"_\$s5Moves\d+s(\d+)", row[2])
        if not match or int(match.group(1)) not in samples:
            continue
        method = re.search(r"\{ v\.`?(\w+)`?\(", samples[int(match.group(1))]).group(1)
        probe = Probe(image, int(row[0], 16))
        for name, right in probe.seen.items():
            symbol = SYMBOL.match(name)
            if symbol.group(2)[:int(symbol.group(1))] == method:
                found[name] = right and found.get(name, True)
    return found


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scratch", required=True, type=Path)
    options = parser.parse_args(argv)
    options.scratch.mkdir(parents=True, exist_ok=True)
    xcrun = lambda *a: subprocess.run(["xcrun", "--sdk", "macosx", *a], capture_output=True, text=True,
                                      check=True).stdout.strip()
    sdk, version = xcrun("--show-sdk-path"), xcrun("--show-sdk-version")
    lines: dict[str, None] = {}
    for module in ("SwiftUI", "SwiftUICore"):
        interface = Path(sdk, "System/Library/Frameworks", module + ".framework/Modules", module + ".swiftmodule",
                         "arm64e-apple-macos.swiftinterface")
        lines.update(dict.fromkeys(declarations(interface.read_text())))
    samples = {number: text for number, line in enumerate(lines) if (text := sample(number, line))}
    written = len(samples)
    found: dict[str, bool] = {}
    for level in ("-Onone", "-O"):
        for name, right in read(compile_samples(samples, options.scratch, level), samples).items():
            found[name] = right and found.get(name, True)
    document = {"sdk": version, "declarations": len(lines), "samples": written, "compiled": len(samples),
                "modifiers": sorted(name for name, right in found.items() if right)}
    OUTPUT.write_text(json.dumps(document, indent=1) + "\n")
    print({k: v for k, v in document.items() if k != "modifiers"}, "listed", len(document["modifiers"]),
          "seen with other registers", sorted(name for name, right in found.items() if not right))


if __name__ == "__main__":
    main()
