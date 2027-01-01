#!/usr/bin/env python3
"""Build the owned images for the runtime names of Swift classes. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded. BUILD receives the
linked twins. With --install the stripped copies replace images/, and truth/NAME.json is written from
the symbols of each twin: for the address of each class metadata symbol its demangled text, and the
names of the class data symbols. The old-style name of a class data symbol must demangle to the text
of its metadata symbol, so the two kinds of symbol check each other and no reader is used.

    python3 -B build.py --output BUILD --install
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCES = ("sources/Names.swift", "sources/NamesOther.swift")
IMAGES = {  # name: (target, options)
    "names-onone": ("arm64-apple-macos27.0", ("-Onone",)),
    "names-o": ("arm64-apple-macos27.0", ("-O",)),
    "names-arm64e": ("arm64e-apple-macos27.0", ("-O",)),
    # An older target: the linker states pointers as rebase and bind opcodes. Concurrency is newer.
    "names-o-macos11": ("arm64-apple-macos11.0", ("-O", "-Xfrontend", "-disable-availability-checking")),
}


def run(arguments, text=None) -> str:
    return subprocess.run(arguments, cwd=HERE, check=True, capture_output=True, text=True, input=text).stdout


def demangle(names: list) -> list:
    return run(["xcrun", "swift-demangle"], "\n".join(names) + "\n").splitlines()


def truth(full: Path) -> dict:
    metadata, data = {}, []
    for line in run(["xcrun", "nm", str(full)]).splitlines():
        fields = line.split()
        if len(fields) != 3:
            continue
        address, _, symbol = fields
        if symbol.startswith("_$s") and symbol.endswith("CN"):
            metadata[hex(int(address, 16))] = symbol
        elif symbol.startswith("__DATA_"):
            data.append(symbol[len("__DATA_"):])
    texts = dict(zip(metadata, demangle(list(metadata.values()))))
    texts = {address: text.removeprefix("type metadata for ") for address, text in texts.items()}
    for name, text in zip(data, demangle(data)):
        if name.startswith("_Tt") and text not in texts.values():
            raise SystemExit(f"{full.name}: no metadata symbol says {text}")
    return {"classes": texts, "classData": sorted(data)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--install", action="store_true")
    options = parser.parse_args()
    output = options.output.resolve() / "comparison-fixtures" / "class-names"
    for name, (target, flags) in IMAGES.items():
        work = output / name
        work.mkdir(parents=True, exist_ok=True)
        full, stripped = work / f"{name}.full", output / f"{name}.macho"
        linked = work / name  # the leaf is the identifier of the ad-hoc signature
        run(["xcrun", "swiftc", "-swift-version", "6", "-target", target, "-parse-as-library",
             "-module-name", "Names", *flags, "-whole-module-optimization",
             "-module-cache-path", str(output / "module-cache"), "-file-prefix-map", f"{HERE}=.",
             "-emit-library", *SOURCES, "-Xlinker", "-reproducible", "-Xlinker", "-install_name",
             "-Xlinker", f"@rpath/{name}", "-o", str(linked)])
        shutil.copyfile(linked, full)
        shutil.copyfile(linked, stripped)
        stripped.chmod(0o755)
        run(["xcrun", "strip", "-S", "-x", str(stripped)])
        found = truth(full)
        if options.install:
            for folder in ("images", "truth"):
                (HERE / folder).mkdir(exist_ok=True)
            shutil.copyfile(stripped, HERE / "images" / f"{name}.macho")
            (HERE / "truth" / f"{name}.json").write_text(json.dumps(found, indent=1, sort_keys=True) + "\n")
        print(name, stripped.stat().st_size, len(found["classes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
