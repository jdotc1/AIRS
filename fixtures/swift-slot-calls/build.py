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
    linker: tuple[str, ...] = ()
    # A twin that differs from another image in its fixups only takes that image's name inside the file.
    base: str = ""
    # A module of ours, built for each image with library evolution, whose types are those of another module.
    beside: str = ""
    beside_source: str = ""
    # An assembly file that is linked in, for words that the compiler does not write.
    assembly: str = ""

    @property
    def dependency(self) -> str:
        return self.beside_source or f"{self.beside}.swift"

    @property
    def leaf(self) -> str:
        return self.base or self.name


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
    # A frame address that paths meet with: kept without its number (D §4.2).
    Image(f"moved-{suffix}", "Moved.swift", "Moved", OPTIMIZED, target)
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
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
    # The same sources for an older target: the pointers are opcodes, and the code can differ.
    Image(f"{stem}-o-macos11", f"{module}.swift", module,
          (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"), OLDER)
    for stem, module in SOURCES
) + (
    Image("callers-onone-macos11", "Callers.swift", "Callers", (*ONONE, "-Xfrontend", "-disable-availability-checking"),
          OLDER, executable=True),
) + tuple(
    # The image of the present target with opcodes in place of chains, and nothing else changed.
    Image(f"{stem}-o-opcodes", f"{module}.swift", module, OPTIMIZED, executable=stem == "callers",
          linker=("-no_fixup_chains",), base=f"{stem}-o")
    for stem, module in (("classes", "Classes"), ("protocols", "Protocols"), ("callers", "Callers"))
)
# Values of generic types in stack blocks of run-time size, and types imported from C through the
# module map in sources/Imported.
IMPORTS = ("-I", "sources/Imported")
IMAGES += tuple(
    Image(f"stacks-{suffix}", "Stacks.swift", "Stacks", (*options, *IMPORTS), target, linker=linker, base=base)
    for suffix, options, target, linker, base in (
        ("onone", ONONE, TARGET, (), ""),
        ("o", OPTIMIZED, TARGET, (), ""),
        ("osize", SIZE, TARGET, (), ""),
        ("arm64e", OPTIMIZED, ARM64E, (), ""),
        ("macos11", (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"), OLDER, (), ""),
        ("o-opcodes", OPTIMIZED, TARGET, ("-no_fixup_chains",), "stacks-o"),
    )
) + tuple(
    # Types from C, through a module map beside the source.
    Image(f"callers-c-{suffix}", "CallersFromC.swift", "CallersFromC", (*options, "-I", "sources/Plain"), executable=True)
    for suffix, options in (("onone", ONONE), ("o", OPTIMIZED))
)
# Value witness calls whose metadata is an argument, a capture, a global, a result or is kept in a context.
IMAGES += tuple(
    Image(f"origins-{suffix}", "Origins.swift", "Origins", options, target)
    for suffix, options, target in (
        ("o", OPTIMIZED, TARGET),
        ("arm64e", OPTIMIZED, ARM64E),
        ("macos11", (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"), OLDER),
        ("library", LIBRARY, TARGET),
        ("osize", SIZE, TARGET),
    )
)
# Tail calls that only an assumption states. The compiler is told to emit no linker hints, by which ld would join the
# page and the offset of an address into one word.
IMAGES += tuple(
    Image(f"tails-{suffix}", "TailCalls.swift", "TailCalls", (*OPTIMIZED, "-Xllvm", "-aarch64-enable-collect-loh=false"),
          target, executable=True)
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
)
# Calls through function values, async returns and direct async calls. `nowmo` keeps the functions that
# were specialized away.
IMAGES += tuple(
    Image(f"closures-{suffix}", "Closures.swift", "Closures", options, target)
    for suffix, options, target in (
        ("o", OPTIMIZED, TARGET),
        ("osize", SIZE, TARGET),
        ("onone", ONONE, TARGET),
        ("arm64e", OPTIMIZED, ARM64E),
        ("o-macos11", (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"), OLDER),
        ("o-nowmo", ("-O",), TARGET),
    )
)
# Function values that are received and called. No pass is turned off: each closure comes from a function that
# makes it, which leaves closure specialization nothing to specialize.
# Value witness calls behind a short function that the flow goes through and that saves registers.
IMAGES += tuple(
    Image(f"kept-{suffix}", "Kept.swift", "Kept", options, target)
    for suffix, options, target in (("o", OPTIMIZED, TARGET), ("osize", SIZE, TARGET), ("arm64e", OPTIMIZED, ARM64E))
)
IMAGES += tuple(
    Image(f"passing-{suffix}", "Passing.swift", "Passing", options, target)
    for suffix, options, target in (("o", OPTIMIZED, TARGET), ("osize", SIZE, TARGET), ("arm64e", OPTIMIZED, ARM64E))
)
# Value witnesses that the async context keeps beside an object, in the shape of a function value. The older target
# reads the async flags, with which §5.4 knows an async context without the word of §3.
IMAGES += tuple(
    Image(f"passing-beside-{suffix}", "Beside.swift", "Beside", options, target)
    for suffix, options, target in (("o", OPTIMIZED, TARGET), ("arm64e", OPTIMIZED, ARM64E),
        ("o-macos11", (*OPTIMIZED, "-Xfrontend", "-disable-availability-checking"), OLDER))
)
# Calls behind functions that restore the context register.
IMAGES += tuple(
    Image(f"restored-{suffix}", "Restored.swift", "Restored", OPTIMIZED, target)
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
)
# Value witness calls where nothing in the function shows that the term in hand is type metadata. Some types come
# from the module Resil.
IMAGES += tuple(
    Image(f"types-{suffix}", "Types.swift", "Types", options, target, beside="Resil")
    for suffix, options, target in (("o", OPTIMIZED, TARGET), ("osize", SIZE, TARGET), ("arm64e", OPTIMIZED, ARM64E))
)
# Targets and contexts read by two single loads, and witness calls read in the words.
IMAGES += tuple(
    Image(f"pairs-{suffix}", "Pairs.swift", "Pairs", options, target)
    for suffix, options, target in (("o", OPTIMIZED, TARGET), ("osize", SIZE, TARGET), ("arm64e", OPTIMIZED, ARM64E))
)
# Value witnesses that two paths load each at its own place, and one call behind them uses.
IMAGES += tuple(
    Image(f"joined-{suffix}", "Joined.swift", "Joined", OPTIMIZED, target)
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
)
# Value witness calls behind a suspension, through a table that the async context kept.
IMAGES += tuple(
    Image(f"suspended-{suffix}", "Suspended.swift", "Suspended", OPTIMIZED, target)
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
)
# The same value witnesses where a 32-bit word leads into the function, so that §5.5 does not read it.
IMAGES += tuple(
    Image(f"meeting-{suffix}", "Meeting.swift", "Meeting", OPTIMIZED, target, assembly="Meeting.S")
    for suffix, target in (("o", TARGET), ("arm64e", ARM64E))
)
# Two modules. The drawing library and the older single-module fixture both build as Protocols.
IMAGES += (
    Image("drawing-o", "DrawingProtocols.swift", "Protocols", LIBRARY, base="libProtocols.dylib"),
    Image("drawing-arm64e", "DrawingProtocols.swift", "Protocols", LIBRARY, ARM64E, base="libProtocols.dylib"),
    Image("client-o", "Client.swift", "Client", OPTIMIZED, beside="Protocols", beside_source="DrawingProtocols.swift"),
    Image("client-onone", "Client.swift", "Client", ONONE, beside="Protocols", beside_source="DrawingProtocols.swift"),
)
BY_NAME = {image.name: image for image in IMAGES}


def run(arguments: list[str]) -> str:
    result = subprocess.run(arguments, cwd=HERE, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{result.stderr[-6000:]}")
    return result.stdout


def beside_folder(image: Image, cache: Path) -> Path:
    return cache / f"{image.beside}-{image.name}"


def compile_arguments(image: Image, cache: Path) -> list[str]:
    return ["xcrun", "swiftc", "-swift-version", "6", "-target", image.target,
            "-parse-as-library", "-module-name", image.module, "-g", *image.options,
            "-module-cache-path", str(cache), "-file-prefix-map", f"{HERE}=.",
            *(["-I", str(beside_folder(image, cache))] if image.beside else [])]


def output_kind(image: Image) -> str:
    return "-emit-executable" if image.executable else "-emit-library"


def link_arguments(image: Image, cache: Path) -> list[str]:
    linker = ["-reproducible"] if image.executable else ["-reproducible", "-install_name", f"@rpath/{image.leaf}"]
    linker += image.linker
    libraries = ["-L", str(beside_folder(image, cache)), f"-l{image.beside}"] if image.beside else []
    return [*(item for value in linker for item in ("-Xlinker", value)), *libraries]


def published_flags(image: Image) -> list[str]:
    flags = [value.replace(str(HERE), "@FIXTURES@")
             for value in compile_arguments(image, Path("@CACHE@"))[1:]]
    return [*flags, output_kind(image), *link_arguments(image, Path("@CACHE@"))]


def build_beside(image: Image, cache: Path) -> None:
    """The module whose types the image takes from another module. It is linked against and not published."""
    folder, module = beside_folder(image, cache), image.beside
    folder.mkdir(parents=True, exist_ok=True)
    options = image.options if image.beside_source else OPTIMIZED
    run(["xcrun", "swiftc", "-swift-version", "6", "-target", image.target, *options, "-enable-library-evolution",
         "-module-name", module, "-module-cache-path", str(cache), "-emit-library", "-emit-module",
         "-emit-module-path", str(folder / f"{module}.swiftmodule"), "-Xlinker", "-install_name",
         "-Xlinker", f"@rpath/lib{module}.dylib", f"sources/{image.dependency}", "-o", str(folder / f"lib{module}.dylib")])


def build_one(image: Image, output: Path, cache: Path) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    if image.beside:
        build_beside(image, cache)
    common = compile_arguments(image, cache)
    source = f"sources/{image.source}"
    # Through an object file, so that dsymutil can read the debug records. The leaf name of
    # the link is the identifier of the linker's ad-hoc signature.
    member = work / f"{image.module}.o"
    linked = work / image.leaf
    full = output / f"{image.name}.full"
    run([*common, "-c", source, "-o", str(member)])
    members = [str(member)]
    if image.assembly:
        words = work / f"{image.assembly}.o"
        run(["xcrun", "clang", "-target", image.target, "-c", f"sources/{image.assembly}", "-o", str(words)])
        members.append(str(words))
    run([*common, output_kind(image), *members, *link_arguments(image, cache),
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
        records.append({"name": image.name, "sources": [f"sources/{image.source}"]
                        + ([f"sources/{image.dependency}"] if image.beside else [])
                        + ([f"sources/{image.assembly}"] if image.assembly else []),
                        "flags": published_flags(image),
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
