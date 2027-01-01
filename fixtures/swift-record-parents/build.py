#!/usr/bin/env python3
"""Build the owned images of the context table, the toolchain truth and the expected documents.

Maintainer script; needs Xcode. The sources are compiled, linked and stripped, and are never executed or
loaded. images/ receives the stripped copies and one copy with a changed type record, truth/ the symbols
of each unstripped twin as nm and swift-demangle give them, expected/ the reference reader's documents.

    python3 build.py --output FOLDER
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import sys

HERE = Path(__file__).resolve().parent
READER = HERE.parents[1] / "scripts/swift_metadata_reference.py"
SOURCES = ("sources/Parents.swift", "sources/ParentsOther.swift")
IMAGES = {
    "optimized": ("-O", "-whole-module-optimization"),
    "unoptimized": ("-Onone",),
    "debug": ("-Onone", "-g"),
    "evolution": ("-O", "-whole-module-optimization", "-enable-library-evolution"),
}
# The forms of sources/Forms.swift, built for a runtime that needs accessor functions for some types.
FORMS = {"forms": ("-O", "-whole-module-optimization"), "forms-debug": ("-Onone", "-g")}
SCOPES = {"scopes": ("-O", "-whole-module-optimization"), "scopes-onone": ("-Onone",)}
# The type whose descriptor's kind is changed in the changed copy: Outer.Inner.
ACCESSOR_IN = "nominal type descriptor for Parents.Mixed"
CHANGED = ("optimized", "nominal type descriptor for Parents.Outer.Inner")
SUFFIXES = ("Mn", "MXX", "MXE", "MXM")

sys.dont_write_bytecode = True


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def with_accessor(data: bytes, descriptor: int, accessor: int) -> bytes:
    """The second symbolic reference of the third field's type name becomes one to an accessor function.

    __TEXT starts at address 0 and file offset 0 in a dylib, so addresses are offsets."""
    def direct(at: int) -> int:
        return at + struct.unpack_from("<i", data, at)[0]
    at = direct(direct(descriptor + 16) + 16 + 2 * 12 + 4)
    seen = 0
    while data[at]:
        if data[at] <= 0x17:
            seen += 1
            if seen == 2:
                changed = bytearray(data)
                changed[at] = 9
                struct.pack_into("<i", changed, at + 1, accessor - at - 1)
                return bytes(changed)
            at += 5
        else:
            at += 1
    raise SystemExit("the name has fewer than two references")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output.resolve()
    shared = load("swift_metadata_build", HERE.parent / "swift-runtime-metadata" / "build.py")
    reader = load("swift_metadata_reference", READER)
    for folder in ("images", "truth", "expected"):
        (HERE / folder).mkdir(exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    built = {}
    plan = [(name, options, shared.NEWEST, SOURCES) for name, options in IMAGES.items()]
    plan += [(name, options, shared.BEFORE_CONSTRAINED, ("sources/Forms.swift",)) for name, options in FORMS.items()]
    plan += [(name, options, shared.NEWEST, ("sources/Scopes.swift",)) for name, options in SCOPES.items()]
    for name, options, target, files in plan:
        sources = [str(HERE / file) for file in files]
        full, stripped = output / name, output / f"{name}.macho"
        shared.run(["xcrun", "swiftc", "-swift-version", "6", "-target", target, "-parse-as-library",
                    "-module-name", "Parents", *options, "-module-cache-path", str(output / "module-cache"),
                    "-file-prefix-map", f"{HERE}=.", "-debug-prefix-map", f"{output}=.", "-emit-library",
                    *sources, "-Xlinker", "-reproducible", "-Xlinker", "-install_name", "-Xlinker",
                    f"@rpath/{name}", "-o", str(full)])
        shutil.copyfile(full, stripped)
        shared.run(["xcrun", "strip", "-S", "-x", str(stripped)])
        shared.check_stripped(shared.Image(name, files[0], "Parents"), full, stripped)
        found = []
        for line in shared.run(["xcrun", "nm", "-n", str(full)]).splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[2].startswith("_$s") and parts[2].endswith(SUFFIXES):
                found.append((int(parts[0], 16), parts[2][1:]))
        texts = shared.run(["xcrun", "swift-demangle", "-compact", *(s for _, s in found)]).splitlines()
        built[name] = stripped.read_bytes()
        if name == "forms":
            accessor = int(next(line for line in shared.run(["xcrun", "nm", str(full)]).splitlines()
                                if line.endswith("_$s7Parents4PairVMa")).split()[0], 16)
            mixed = next(at for (at, _), text in zip(found, texts) if text == ACCESSOR_IN)
            built["forms-accessor"] = with_accessor(built[name], mixed, accessor)
        (HERE / "truth" / f"{name}.json").write_text(json.dumps(
            [{"address": "0x%x" % at, "symbol": symbol, "text": text}
             for (at, symbol), text in zip(found, texts)], indent=1) + "\n")
        if name == CHANGED[0]:
            at = next(at for (at, _), text in zip(found, texts) if text == CHANGED[1])
            data = bytearray(built[name])
            offset = at  # __TEXT starts at address 0 and file offset 0 in a dylib
            flags, = struct.unpack_from("<I", data, offset)
            struct.pack_into("<I", data, offset, flags & ~31 | 9)
            built["changed"] = bytes(data)
    for name, data in built.items():
        (HERE / "images" / f"{name}.macho").write_bytes(data)
        (HERE / "expected" / f"{name}.json").write_bytes(reader.canonical(reader.read_image(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
