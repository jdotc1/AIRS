#!/usr/bin/env python3
"""Build the owned images for calls through Swift dispatch slots. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded.
The output folder receives a folder comparison-fixtures/slot-calls. For each
image that folder receives the stripped copy (NAME.macho), the linked twin
(NAME.full) with its linker map (NAME.map) and debug symbols (NAME.dSYM), the
compiler IR (NAME.ll), SIL (NAME.sil) and assembly (NAME.s), and one manifest.json. With --install
the stripped copies and the manifest replace the committed ones beside this
script; with --only as well, the other committed images and their records stay.

Every image is compiled with -g and then stripped, so the published image has
the code bytes of the twin that the line table describes. At -Onone and -Osize
-g changes the code, so an image built without it could not be tied to sources.

Dynamic calls survive optimization because every image is a dynamic library with
public or open entry points marked @inline(never): the compiler cannot know the
arguments, and open classes and public protocols can be extended elsewhere.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
METADATA = HERE.parent / "swift-runtime-metadata"
TARGET = "arm64-apple-macos27.0"
ARM64E = "arm64e-apple-macos27.0"
OLDER = "arm64-apple-macos11.0"
sys.dont_write_bytecode = True


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


shared = load("swift_metadata_build", METADATA / "build.py")
BuildError = shared.BuildError


@dataclass(frozen=True)
class Image:
    name: str
    source: str
    module: str
    options: tuple[str, ...]
    target: str = TARGET
    executable: bool = False


ONONE = ("-Onone",)
OPTIMIZED = ("-O", "-whole-module-optimization")
SIZE = ("-Osize", "-whole-module-optimization")
LIBRARY = (*OPTIMIZED, "-enable-library-evolution")
SOURCES = (("classes", "Classes"), ("protocols", "Protocols"), ("receivers", "Receivers"), ("values", "Values"),
           ("functions", "Functions"))
IMAGES = tuple(
    Image(f"{stem}-{suffix}", f"{module}.swift", module, options)
    for suffix, options in (("onone", ONONE), ("o", OPTIMIZED), ("osize", SIZE))
    for stem, module in SOURCES
) + (
    Image("classes-arm64e", "Classes.swift", "Classes", OPTIMIZED, ARM64E),
    Image("protocols-arm64e", "Protocols.swift", "Protocols", OPTIMIZED, ARM64E),
    Image("receivers-arm64e", "Receivers.swift", "Receivers", OPTIMIZED, ARM64E),
    Image("classes-library", "Classes.swift", "Classes", LIBRARY),
    Image("protocols-library", "Protocols.swift", "Protocols", LIBRARY),
) + tuple(
    # The case of an app: an executable whose functions are entered only from inside.
    Image(f"callers-{suffix}", "Callers.swift", "Callers", options, target, executable=True)
    for suffix, options, target in (("onone", ONONE, TARGET), ("o", OPTIMIZED, TARGET), ("osize", SIZE, TARGET),
                                    ("arm64e", OPTIMIZED, ARM64E))
) + (
    # An older target states pointers as rebase and bind opcodes. Concurrency is newer than it.
    Image("callers-macos11", "Callers.swift", "Callers", (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"),
          OLDER, executable=True),
) + tuple(
    # Types from C, through a module map beside the source.
    Image(f"callers-c-{suffix}", "CallersFromC.swift", "CallersFromC", (*options, "-I", "sources/Plain"), executable=True)
    for suffix, options in (("onone", ONONE), ("o", OPTIMIZED))
)
BY_NAME = {image.name: image for image in IMAGES}


def run(arguments: list[str]) -> str:
    result = subprocess.run(arguments, cwd=HERE, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{result.stderr[-6000:]}")
    return result.stdout


def compile_arguments(image: Image, cache: Path) -> list[str]:
    return ["xcrun", "swiftc", "-swift-version", "6", "-target", image.target,
            "-parse-as-library", "-module-name", image.module, "-g", *image.options,
            "-module-cache-path", str(cache), "-file-prefix-map", f"{HERE}=."]


def output_kind(image: Image) -> str:
    return "-emit-executable" if image.executable else "-emit-library"


def link_arguments(image: Image) -> list[str]:
    linker = ["-reproducible"] if image.executable else ["-reproducible", "-install_name", f"@rpath/{image.name}"]
    return [item for value in linker for item in ("-Xlinker", value)]


def published_flags(image: Image) -> list[str]:
    flags = [value.replace(str(HERE), "@FIXTURES@")
             for value in compile_arguments(image, Path("@CACHE@"))[1:]]
    return [*flags, output_kind(image), *link_arguments(image)]


def build_one(image: Image, output: Path, cache: Path) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    common = compile_arguments(image, cache)
    source = f"sources/{image.source}"
    # Through an object file, so that dsymutil can read the debug records. The leaf name of
    # the link is the identifier of the linker's ad-hoc signature.
    member = work / f"{image.module}.o"
    linked = work / image.name
    full = output / f"{image.name}.full"
    run([*common, "-c", source, "-o", str(member)])
    run([*common, output_kind(image), str(member), *link_arguments(image),
         "-Xlinker", "-map", "-Xlinker", str(output / f"{image.name}.map"), "-o", str(linked)])
    shutil.copyfile(linked, full)
    run(["xcrun", "dsymutil", str(full), "-o", str(output / f"{image.name}.dSYM")])
    run([*common, "-emit-ir", source, "-o", str(output / f"{image.name}.ll")])
    run([*common, "-emit-sil", source, "-o", str(output / f"{image.name}.sil")])
    # The assembly states the entries of the tables of jumps.
    run([*common, "-emit-assembly", source, "-o", str(output / f"{image.name}.s")])

    stripped = output / f"{image.name}.macho"
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    run(["xcrun", "strip", "-S", "-x", str(stripped)])
    shared.check_stripped(image, full, stripped)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path,
                        help="build folder; comparison-fixtures/slot-calls is made inside it")
    parser.add_argument("--only", action="append", choices=sorted(BY_NAME), help="build this image (repeatable)")
    parser.add_argument("--install", action="store_true", help="replace images/ and manifest.json beside this script")
    options = parser.parse_args()
    output = options.output.resolve() / "comparison-fixtures" / "slot-calls"
    cache = options.output.resolve() / "module-cache"
    output.mkdir(parents=True, exist_ok=True)
    wanted = [BY_NAME[name] for name in dict.fromkeys(options.only)] if options.only else list(IMAGES)
    records, failed = [], []
    toolchain = shared.toolchain_line("swiftc")
    sdk = run(["xcrun", "--show-sdk-version"]).strip()
    for image in wanted:
        try:
            build_one(image, output, cache)
        except BuildError as error:
            print(f"{image.name}: {error}", file=sys.stderr)
            failed.append(image.name)
            continue
        data = (output / f"{image.name}.macho").read_bytes()
        records.append({"name": image.name, "sources": [f"sources/{image.source}"], "flags": published_flags(image),
                        "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                        "toolchain": toolchain, "sdk": sdk})
        print(f"{image.name:18} {len(data):8}", flush=True)
    manifest = output / "manifest.json"
    manifest.write_text(json.dumps({"images": records}, indent=1, sort_keys=True) + "\n")
    if options.install and not failed:
        (HERE / "images").mkdir(exist_ok=True)
        for image in wanted:
            shutil.copyfile(output / f"{image.name}.macho", HERE / "images" / f"{image.name}.macho")
        # With --only, the other committed images and their records stay.
        committed = HERE / "manifest.json"
        kept = {record["name"]: record for record in json.loads(committed.read_text())["images"]} if options.only else {}
        kept.update((record["name"], record) for record in records)
        merged = [kept[image.name] for image in IMAGES if image.name in kept]
        committed.write_text(json.dumps({"images": merged}, indent=1, sort_keys=True) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
