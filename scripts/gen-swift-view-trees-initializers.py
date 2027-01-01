#!/usr/bin/env python3
"""Write docs/swift/swift_view_trees_initializers.json. Maintainer script; needs Xcode.

For every initializer of `Button` and of a scene in the SDK's SwiftUI interface that takes a closure
of the caller's, one call is compiled into a library of our own, which is never loaded or run. The
symbol of the initializer that the call imports, and the registers that hold the closure and its
context, are read from that library, at -Onone and -O. An initializer is listed only when one
register holds the forwarder of the sample's own closure, by the library's symbols, and the next one
the box that the sample allocated for it or a place on the stack. `--scratch` names an empty folder for the build.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import swift_view_trees_code as C  # noqa: E402

OUTPUT = ROOT / "docs" / "swift" / "swift_view_trees_initializers.json"
PLAIN = 1000  # the number of a declaration's second sample
TYPES = ("Button", "WindowGroup", "Window", "Settings", "MenuBarExtra", "DocumentGroup")
SYMBOL = re.compile(r"\$s7SwiftUI(6Button|11WindowGroup|6Window|8Settings|12MenuBarExtra|13DocumentGroup)V.*fC")
PREAMBLE = """import SwiftUI
import UniformTypeIdentifiers
@inline(never) func mark(_ value: Int) { print(value) }
struct Doc: FileDocument {
    static var readableContentTypes: [UTType] { [.plainText] }
    init() {}
    init(configuration: ReadConfiguration) throws {}
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper() }
}
final class Ref: ReferenceFileDocument {
    static var readableContentTypes: [UTType] { [.plainText] }
    init() {}
    init(configuration: ReadConfiguration) throws {}
    func snapshot(contentType: UTType) throws -> Int { 0 }
    func fileWrapper(snapshot: Int, configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper() }
}
"""


def split(text: str) -> list[str]:
    """The parts of a parameter list at its top level."""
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


def parameters(line: str) -> list[str]:
    start = line.index("(", line.index("init"))
    depth = 0
    for i in range(start, len(line)):
        depth += (line[i] == "(") - (line[i] == ")")
        if not depth:
            return split(line[start + 1:i])
    raise ValueError(line)


def declarations(interface: str) -> list[tuple[str, str]]:
    """(type, declaration) of every public initializer of the types, once each."""
    found, owner = {}, None
    for line in interface.splitlines():
        if not line.startswith((" ", "}", "@", "#")) or " extension " in line or line.startswith("extension"):
            match = re.search(r"\b(?:extension (?:SwiftUI\.)?|public (?:struct|final class) )(\w+)", line)
            if match:
                owner = match.group(1)
        if owner in TYPES and re.search(r"public init\??(<[^(]*>)?\(", line):
            found[owner, re.sub(r"\s+", " ", line.strip().rstrip("{").strip())] = None
    return list(found)


def argument(text: str, number: int) -> str | None:
    """A call argument for one parameter, or None where this script knows none."""
    automatic = "@autoclosure" in text
    text = re.sub(r"^(?:@[\w.]+(?:\([^)]*\))? )+", "", text)  # a builder's attribute
    name, _, kind = text.partition(":")
    words = name.split()
    label = "" if words[0] == "_" else words[0] + ": "
    kind = kind.strip().split(" = ")[0]
    plain = re.sub(r"\b(?:SwiftUI|SwiftUICore|Swift|Foundation|_Concurrency|DeveloperToolsSupport)\.", "", kind)
    plain = re.sub(r"@\w+(\([^)]*\))? ", "", plain).strip()
    value = {"LocalizedStringKey": '"t%d" as LocalizedStringKey' % number, "LocalizedStringResource": 'LocalizedStringResource("t")',
             "S": "text", "String": '"%s%d"' % (words[0] if words[0] != "_" else words[-1], number), "Text": 'Text("t")', "ButtonRole?": "ButtonRole.destructive",
             "ButtonRole": "ButtonRole.cancel", "ImageResource": 'ImageResource(name: "i", bundle: .main)',
             "Binding<Bool>": ".constant(true)", "D.Type": "Int.self", "Document.Type": None,
             "() -> Document": "{ Ref() }" if "newDocument" in label else None}.get(plain)
    if value is None and "->" in plain:
        inputs, _, output = plain.rpartition("->")
        output = output.strip()
        inputs = inputs.strip()
        if name.split()[-1] in ("action",):
            value = "{ [a, b] in mark(a &+ b &+ %d) }" % number  # its own, so no two are merged
        elif words[-1] == "label" or words[0] == "label":
            value = '{ Text("l") }'
        elif output in ("Content", "C"):
            value = '{ [a, b] %sin Text("\\(a) %d \\(b)") }' % ("" if inputs == "()" else "_ ", number)
        elif output == "D":
            value = "{ 0 }"
    if automatic and words[0] == "newDocument":
        value = "Doc()"
    if value is None and words[0] == "viewing":
        value = "Doc.self"
    return None if value is None else label + value


def sample(number: int, owner: str, declaration: str, plain: bool = False) -> str | None:
    try:
        values = [argument(p, number) for p in parameters(declaration)]
    except (ValueError, IndexError):
        return None
    if None in values:
        return None
    if plain:  # closures that capture nothing, so that no call comes between a title and the initializer
        values = [v.replace("[a, b] in ", "").replace("a &+ b &+ ", "").replace("\\(a) ", "").replace(" \\(b)", "")
                  .replace("[a, b] _ in ", "_ in ") for v in values]
        number += PLAIN
    call = "%s(%s)" % (owner, ", ".join(values))
    return ("@available(macOS 27.0, *)\n@MainActor @inline(never) func s%d(_ a: Int, _ b: Int) -> Any "
            "{ let text = String(a); _ = text; return %s }\n" % (number, call))


def compile_samples(samples: dict[int, str], scratch: Path, level: str) -> Path:
    """Build the samples that compile; the others are dropped."""
    source, library = scratch / "Samples.swift", scratch / f"samples{level}.dylib"
    while True:
        text, lines = PREAMBLE, {}
        for number, body in samples.items():
            start = text.count("\n") + 1
            text += body
            lines.update({line: number for line in range(start, text.count("\n") + 1)})
        source.write_text(text)
        build = subprocess.run([*shlex.split(os.environ.get("AIRS_COMPILE_PREFIX", "")), "xcrun", "swiftc", "-parse-as-library", "-emit-library", level,
                                "-target", "arm64-apple-macos15.0", "-module-name", "Samples",
                                "-o", str(library), str(source)], capture_output=True, text=True)
        if not build.returncode:
            return library
        bad = {lines.get(int(n)) for n in re.findall(r"Samples\.swift:(\d+):\d+: error", build.stderr)} - {None}
        if not bad:
            raise SystemExit(build.stderr[-3000:])
        for number in bad:
            del samples[number]


def read(library: Path) -> tuple[dict, dict]:
    """symbol → [kind, function register, context register], and the sample of each symbol."""
    listing = subprocess.run(["xcrun", "nm", str(library)], capture_output=True, text=True, check=True).stdout
    rows = [line.split() for line in listing.splitlines()]
    rows = [(int(r[0], 16), r[2]) for r in rows if len(r) == 3 and r[1] in "tT"]
    names = subprocess.run(["xcrun", "swift-demangle", "--simplified"], input="\n".join(n for _, n in rows),
                           capture_output=True, text=True, check=True).stdout.splitlines()
    symbol = {address: name for (address, _), name in zip(rows, names)}
    code = C.Code(library.read_bytes())
    reader = C.L.Literals.from_image(library.read_bytes())
    found, samples, titles = {}, {}, set()
    for place, (imported, regs) in sorted(code.calls.items()):
        name = C.symbol_name(imported)
        match = re.search(r"\bs(\d+)\(", symbol.get(code.containing(place), ""))
        if not SYMBOL.fullmatch(name) or not match:
            continue
        number = match.group(1)
        key = code.key_before(place)
        if key is not None and reader.text(key, 0).get("text") == "t%d" % (int(number) % PLAIN):
            titles.add(name)
        if int(number) >= PLAIN:
            continue
        own = "s%s(" % match.group(1)
        functions = [r for r, t in regs.items() if t and t[0] == "a"
                     and symbol.get(t[1], "").startswith("partial apply") and own in symbol[t[1]]]
        if len(functions) != 1:
            continue
        context = regs.get(functions[0] + 1)
        # An escaping closure's context is the box; another's can be a place on the stack.
        if not (context and (context[0] == "s" or context[0] == "r"
                and (code.flow.symbol_of(context[1]) or "").lstrip("_") == C.ALLOCATION)):
            continue
        kind = "action" if name.startswith("$s7SwiftUI6Button") else "closure"
        row = {"kind": kind, "function": functions[0], "context": functions[0] + 1}
        for register in range(7):
            if reader.text(place, register).get("text") == "id" + number:
                row["id"] = register
        merge(found, name, row)
    return found, titles


def merge(found: dict, name: str, row: dict) -> None:
    """One level may confirm a title or an id that another does not; nothing may differ."""
    before = found.setdefault(name, row)
    if any(before[key] != value for key, value in row.items() if key in before):
        raise SystemExit("two readings of " + name)
    before.update(row)


def from_fixtures() -> dict:
    """An initializer that only an inlined initializer calls has no sample of its own: it is listed
    when, in an image of fixtures/swift-view-trees, one register holds exactly the content closure
    that the image's truth gives a scene, and the next one the constant 0."""
    found = {}
    for truth in sorted((ROOT / "fixtures/swift-view-trees/truth").glob("*.json")):
        image = ROOT / "fixtures/swift-view-trees/images" / (truth.stem + ".macho")
        scenes = json.loads(truth.read_text())["app"]["scenes"]
        closures = {int(s["closure"], 16): s.get("id") for s in scenes if s.get("closure")}
        reader = C.L.Literals.from_image(image.read_bytes())
        for place, (imported, regs) in C.Code(image.read_bytes()).calls.items():
            name = C.symbol_name(imported)
            if "11lazyContent" not in name:
                continue
            where = [r for r, t in regs.items() if t and t[0] == "a" and t[1] in closures]
            if len(where) == 1 and regs.get(where[0] + 1) == ("c", 0):
                row = {"kind": "closure", "function": where[0], "context": where[0] + 1}
                identifier = closures[regs[where[0]][1]]
                if identifier and reader.text(place, 0).get("text") == identifier:
                    row["id"] = 0
                merge(found, name, row)
    return found


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scratch", required=True, type=Path)
    options = parser.parse_args(argv)
    options.scratch.mkdir(parents=True, exist_ok=True)
    xcrun = lambda *a: subprocess.run(["xcrun", "--sdk", "macosx", *a], capture_output=True, text=True,
                                      check=True).stdout.strip()
    sdk, version = xcrun("--show-sdk-path"), xcrun("--show-sdk-version")
    interface = Path(sdk, "System/Library/Frameworks/SwiftUI.framework/Modules/SwiftUI.swiftmodule",
                     "arm64e-apple-macos.swiftinterface").read_text()
    all_of_them = declarations(interface)
    samples = {}
    for number, (owner, declaration) in enumerate(all_of_them):
        text = sample(number, owner, declaration)
        if text:
            samples[number] = text
            samples[number + PLAIN] = sample(number, owner, declaration, plain=True)
    written = len(samples)
    found: dict = {}
    titles: set = set()
    for level in ("-Onone", "-O"):
        rows, titled = read(compile_samples(samples, options.scratch, level))
        titles |= titled
        for name, row in rows.items():
            merge(found, name, row)
    for name, row in from_fixtures().items():
        merge(found, name, row)
    for name in titles & set(found):
        found[name]["title"] = True
    document = {"sdk": version, "declarations": len(all_of_them), "samples": written, "compiled": len(samples),
                "initializers": dict(sorted(found.items()))}
    OUTPUT.write_text(json.dumps(document, indent=1) + "\n")
    print({k: v for k, v in document.items() if k != "initializers"}, "listed", len(found))


if __name__ == "__main__":
    main()
