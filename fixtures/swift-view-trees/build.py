#!/usr/bin/env python3
"""Build the owned SwiftUI images for the view trees of stripped images. Needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded. For each image the
output folder receives the linked twin (NAME.full), the stripped copy (NAME.macho), the typed syntax
tree of the source (NAME.ast.json) and the symbols of the twin (NAME.symbols). With --install the stripped
copies and manifest.json replace the committed ones beside this script.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
JOBS = 3
PROGRAMS = {"views": "Views", "shelf": "Shelf", "words": "Words", "forms": "Forms", "kept": "Kept", "paths": "Paths",
            "slots": "Slots", "stored": "Stored", "orchard": "Orchard"}
LEVELS = {"onone": ("arm64", "-Onone"), "o": ("arm64", "-O"), "osize": ("arm64", "-Osize"),
          "arm64e": ("arm64e", "-O")}
# A program that is built at some of the levels only.
BUILT = {"orchard": ("o", "arm64e")}


def run(*command: str, cwd: Path) -> str:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{' '.join(command)}\n{done.stderr[-4000:]}")
    return done.stdout


def compiler() -> str:
    return subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True, text=True, check=True).stdout.strip()


def build(stem: str, level: str, output: Path) -> dict:
    module, name = PROGRAMS[stem], f"{stem}-{level}"
    arch, optimize = LEVELS[level]
    target = f"{arch}-apple-macos27.0"
    sdk = run("xcrun", "--sdk", "macosx", "--show-sdk-path", cwd=output).strip()
    source = f"{module}.swift"
    common = (compiler(), "-target", target, "-sdk", sdk, "-parse-as-library", "-module-name", module)
    options = (optimize, *(("-whole-module-optimization",) if optimize != "-Onone" else ()))
    full = output / f"{name}.full"
    run(*common, *options, "-emit-executable", "-o", full.name, source, cwd=output)
    tree = run(*common, "-dump-ast", "-dump-ast-format", "json", source, cwd=output)
    (output / f"{name}.ast.json").write_text(tree)
    (output / f"{name}.symbols").write_text(run("xcrun", "nm", "-n", full.name, cwd=output))
    stripped = output / f"{name}.macho"
    run("xcrun", "strip", "-o", stripped.name, full.name, cwd=output)
    data = stripped.read_bytes()
    return {"name": name, "source": f"sources/{source}", "module": module, "target": target, "options": list(options),
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--programs", nargs="+", choices=PROGRAMS, default=list(PROGRAMS),
                        help="build only these; --install then keeps the other records of the manifest")
    arguments = parser.parse_args()
    output = arguments.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for module in (PROGRAMS[stem] for stem in arguments.programs):  # compiled from here, so that no local path is in an image
        shutil.copyfile(HERE / "sources" / f"{module}.swift", output / f"{module}.swift")
    with ThreadPoolExecutor(JOBS) as pool:
        records = list(pool.map(lambda one: build(*one, output),
                                [(stem, level) for stem in arguments.programs for level in BUILT.get(stem, LEVELS)]))
    version = run(compiler(), "--version", cwd=output).splitlines()[0]
    if arguments.install:
        for record in records:
            shutil.copyfile(output / f"{record['name']}.macho", HERE / "images" / f"{record['name']}.macho")
        manifest = HERE / "manifest.json"
        made = {record["name"]: record for record in records}
        if len(arguments.programs) < len(PROGRAMS):
            before = json.loads(manifest.read_text())
            if before["toolchain"] != version:
                raise SystemExit("another compiler than the manifest's: build every program")
            made = {**{record["name"]: record for record in before["images"]}, **made}
        order = [f"{stem}-{level}" for stem in PROGRAMS for level in BUILT.get(stem, LEVELS)]
        manifest.write_text(json.dumps({"toolchain": version, "images": [made[name] for name in order]},
                                       indent=2) + "\n")
    print(f"{len(records)} images")


if __name__ == "__main__":
    main()
