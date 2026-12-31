#!/usr/bin/env python3
"""Build the owned images for the static data of stripped Swift images. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded.
For each image the output folder receives the linked twin (NAME.full), the
stripped copy (NAME.macho), the compiler IR (NAME.ll), the linker map
(NAME.map), for an optimized image the module as it stands after the backend
merges globals (NAME.merged.txt), for the shapes and the jumps the assembly (NAME.s), for the optimized images the SIL (NAME.sil), and one manifest.json. With --install the
stripped copies and the manifest replace the committed ones beside this script.
With --only as well, the other committed images and their records stay.

The steps that are not particular to these images come from the build script of
the metadata fixtures, which is loaded by path and not changed.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
METADATA = HERE.parent / "swift-runtime-metadata"
TARGET = "arm64-apple-macos27.0"
ARM64E = "arm64e-apple-macos27.0"
# An older target states pointers as rebase and bind opcodes and not as chained fixups.
OLDER = "arm64-apple-macos11.0"
JOBS = 3

sys.dont_write_bytecode = True  # loading the other script must leave no cache beside it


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
    main: str | None = None  # a second source with the entry point; the image is then an executable
    support: str | None = None  # an Objective-C source that Clang compiles and the link takes in


ONONE = ("-Onone",)
OPTIMIZED = ("-O", "-whole-module-optimization")
SIZE = ("-Osize", "-whole-module-optimization")
SOURCES = (("keypaths", "KeyPaths"), ("closures", "Closures"), ("typenames", "TypeNames"), ("shapes", "Shapes"),
           ("conformances", "Conformances"),
           ("jumps", "Jumps"), ("strings", "Strings"), ("references", "References"))
IMAGES = tuple(
    Image(f"{stem}-{suffix}", f"{module}.swift", module, options)
    for stem, module in SOURCES
    for suffix, options in (("onone", ONONE), ("o", OPTIMIZED), ("osize", SIZE))
) + (
    Image("closures-arm64e", "Closures.swift", "Closures", OPTIMIZED, ARM64E),
    Image("keypaths-library", "KeyPaths.swift", "KeyPaths", (*OPTIMIZED, "-enable-library-evolution")),
    Image("shapes-library", "Shapes.swift", "Shapes", (*OPTIMIZED, "-enable-library-evolution")),
    Image("conformances-library", "Conformances.swift", "Conformances", (*OPTIMIZED, "-enable-library-evolution")),
    Image("conformances-arm64e", "Conformances.swift", "Conformances", OPTIMIZED, ARM64E),
    Image("jumps-arm64e", "Jumps.swift", "Jumps", OPTIMIZED, ARM64E),
    Image("strings-arm64e", "Strings.swift", "Strings", OPTIMIZED, ARM64E),
    Image("references-arm64e", "References.swift", "References", OPTIMIZED, ARM64E),
) + tuple(
    image
    for stem, module in (("arrays", "StaticArrays"), ("layouts", "TypeLayouts"))
    for image in (
        *(Image(f"{stem}-{suffix}", f"{module}.swift", module, options)
          for suffix, options in (("onone", ONONE), ("o", OPTIMIZED), ("osize", SIZE))),
        Image(f"{stem}-library", f"{module}.swift", module, (*OPTIMIZED, "-enable-library-evolution")),
        Image(f"{stem}-arm64e", f"{module}.swift", module, OPTIMIZED, ARM64E),
    )
) + (
    # Before macOS 15 an array of constants is initialized at run time.
    Image("arrays-macos14", "StaticArrays.swift", "StaticArrays", OPTIMIZED, "arm64-apple-macos14.0"),
)


def older(stem: str, source: str, module: str, options: tuple[str, ...], main: str | None = None) -> Image:
    """An image for the older target. Newer features are used without an availability check."""
    return Image(stem, source, module, (*options, "-Xfrontend", "-disable-availability-checking"), OLDER, main)


IMAGES += tuple(
    older(f"{stem}-macos11", f"{module}.swift", module, OPTIMIZED)
    for stem, module in (("typenames", "TypeNames"), ("closures", "Closures"), ("keypaths", "KeyPaths"),
                         ("shapes", "Shapes"), ("conformances", "Conformances"), ("arrays", "StaticArrays"),
                         ("layouts", "TypeLayouts"))
) + (
    # Without the async part, which needs a newer system.
    older("strings-macos11", "Strings.swift", "Strings", OPTIMIZED),
    older("references-macos11", "References.swift", "References", OPTIMIZED),
    older("jumps-macos11", "Jumps.swift", "Jumps", (*OPTIMIZED, "-D", "NO_ASYNC")),
    older("closures-macos11-onone", "Closures.swift", "Closures", ONONE),
    older("closures-macos11-osize", "Closures.swift", "Closures", SIZE),
    older("conformances-macos11-onone", "Conformances.swift", "Conformances", ONONE),
    older("closures-macos11-executable", "Closures.swift", "Closures", OPTIMIZED, "ClosuresMain.swift"),
)
# One image holds what only Clang writes. Selector stubs would keep its loads of selectors out of the code.
SUPPORT = ("-O2", "-fobjc-arc", "-fno-objc-msgsend-selector-stubs")
IMAGES = tuple(replace(image, support="ReferencesSupport.m") if image.name == "references-o" else image
               for image in IMAGES)
BY_NAME = {image.name: image for image in IMAGES}


def run(arguments: list[str], log: Path | None = None) -> subprocess.CompletedProcess:
    """Run one command. With log, standard error goes to that file and not to a pipe."""
    if log is None:
        result = subprocess.run(arguments, cwd=HERE, capture_output=True, text=True, errors="replace")
    else:
        with log.open("wb") as stream:
            result = subprocess.run(arguments, cwd=HERE, stdout=subprocess.PIPE, stderr=stream,
                                    text=True, errors="replace")
    if result.returncode != 0:
        errors = result.stderr if log is None else log.read_text(errors="replace")
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{errors[-6000:]}")
    return result


# Coroutine accessors are an experimental feature, and their records end in Twc.
FEATURES = {"Jumps.swift": ("-enable-experimental-feature", "CoroutineAccessors")}


def compile_arguments(image: Image, output: Path) -> list[str]:
    """Flags shared by the link and IR runs of one image."""
    return ["xcrun", "swiftc", "-swift-version", "6", "-target", image.target,
            "-parse-as-library", "-module-name", image.module, *image.options, *FEATURES.get(image.source, ()),
            "-module-cache-path", str(output / "module-cache"),
            "-file-prefix-map", f"{HERE}=."]


def source_paths(image: Image) -> list[str]:
    return [f"sources/{name}" for name in (image.source, image.main, image.support) if name]


def output_kind(image: Image) -> str:
    return "-emit-executable" if image.main else "-emit-library"


def link_arguments(image: Image) -> list[str]:
    linker = ["-reproducible"] if image.main else ["-reproducible", "-install_name", f"@rpath/{image.name}"]
    return [item for value in linker for item in ("-Xlinker", value)]


def published_flags(image: Image) -> list[str]:
    """The same command with placeholders where a local folder would appear."""
    flags = [value.replace(str(HERE), "@FIXTURES@")
             for value in compile_arguments(image, Path("@OUTPUT@"))[1:]]
    if image.support:
        flags += ["clang:", *SUPPORT]
    return [*flags, output_kind(image), *link_arguments(image)]


def first_function(ir: str) -> str:
    """The first function that the module defines, by a name that the backend's filter accepts."""
    for line in ir.splitlines():
        if not line.startswith("define ") or "available_externally" in line:
            continue
        found = re.search(r'@(?:"([^"]*)"|([-$._A-Za-z0-9]+))\(', line)
        if found:
            name = found[1] or found[2]
            # The filter takes a list parted by commas; an escaped name is not spelled as the backend has it.
            if "," not in name and "\\" not in name:
                return name
    raise BuildError("the IR defines no function that can select the dump")


def merged_module(text: str) -> str:
    """The first module that the backend prints after it merged globals."""
    marker = "IR Dump After Merge internal globals"
    start = text.find(marker)
    if start < 0:
        return ""
    end = text.find("IR Dump After", start + len(marker))
    return text[start:end if end >= 0 else len(text)]


def build_one(image: Image, output: Path, toolchain: str) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    # The leaf name is the identifier of the linker's ad-hoc signature.
    linked = work / image.name
    common = compile_arguments(image, output)
    # IR, the printed module and the assembly are those of the first source; the second holds only the entry point.
    source = f"sources/{image.source}"
    linked_sources = source_paths(image)
    if image.support:
        object_file = work / "support.o"
        run(["xcrun", "clang", "-c", "-target", image.target, *SUPPORT, f"-ffile-prefix-map={HERE}=.",
             f"sources/{image.support}", "-o", str(object_file)])
        linked_sources = [*(path for path in linked_sources if not path.endswith(".m")), str(object_file)]
    run([*common, output_kind(image), *linked_sources, *link_arguments(image),
         "-Xlinker", "-map", "-Xlinker", str(output / f"{image.name}.map"), "-o", str(linked)])
    ir, printed, key = output / f"{image.name}.ll", output / f"{image.name}.merged.txt", work / "dump.key"
    run([*common, "-emit-ir", source, "-o", str(ir)])
    if "-Onone" in image.options:
        printed.write_text("")
    else:
        # The whole module is printed for each function that passes the filter, so one name prints it once.
        name = first_function(ir.read_text())
        printing = [*common, "-c", source, "-o", str(work / "dump.o"), "-Xllvm", "-print-after=global-merge",
                    "-Xllvm", "-print-module-scope", "-Xllvm", f"-filter-print-funcs={name}"]
        made_of = hashlib.sha256("\0".join([toolchain, *printing]).encode() + ir.read_bytes()).hexdigest()
        # The same compiler, options and IR print the same module, so an earlier dump of them is read again.
        if not (printed.exists() and key.exists() and key.read_text() == made_of):
            key.unlink(missing_ok=True)
            dump = work / "dump.txt"
            # The compiler skips code generation, and so the dump, when the object already holds the same module.
            (work / "dump.o").unlink(missing_ok=True)
            run(printing, log=dump)
            merged = merged_module(dump.read_text(errors="replace"))
            if not merged:
                raise BuildError(f"{image.name}: the dump filtered to {name} holds no merged module; see {dump}")
            printed.write_text(merged)
            key.write_text(made_of)
    if image.source in ("Shapes.swift", "Jumps.swift", "Strings.swift", "References.swift"):
        # The assembly alone says which symbol of the map an unnamed global of the IR became,
        # and what the tables of jumps hold.
        run([*common, "-emit-assembly", source, "-o", str(output / f"{image.name}.s")])

    if "-Onone" not in image.options or image.source in ("Strings.swift", "References.swift"):
        # The SIL names the type of each object that the compiler lays out, also where the IR does not.
        run([*common, "-emit-sil", source, "-o", str(output / f"{image.name}.sil")])

    full = output / f"{image.name}.full"
    stripped = output / f"{image.name}.macho"
    shutil.copyfile(linked, full)
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    run(["xcrun", "strip", "-S", "-x", str(stripped)])
    shared.check_stripped(image, full, stripped)


def describe(image: Image, output: Path, toolchain: str, sdk: str) -> dict:
    data = (output / f"{image.name}.macho").read_bytes()
    return {
        "name": image.name,
        "sources": source_paths(image),
        "flags": published_flags(image),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "toolchain": toolchain,
        "sdk": sdk,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path, help="folder that receives the build")
    parser.add_argument("--only", action="append", choices=sorted(BY_NAME), help="build this image (repeatable)")
    parser.add_argument("--install", action="store_true", help="replace images/ and manifest.json beside this script")
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    wanted = [BY_NAME[name] for name in dict.fromkeys(options.only)] if options.only else list(IMAGES)
    try:
        toolchain = shared.toolchain_line("swiftc")
        with ThreadPoolExecutor(max_workers=JOBS) as pool:
            list(pool.map(lambda image: build_one(image, output, toolchain), wanted))
        sdk = run(["xcrun", "--show-sdk-version"]).stdout.strip()
        records = [describe(image, output, toolchain, sdk) for image in wanted]
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1

    manifest = output / "manifest.json"
    manifest.write_text(json.dumps({"images": records}, indent=1, sort_keys=True) + "\n")
    if options.install:
        (HERE / "images").mkdir(exist_ok=True)
        for image in wanted:
            shutil.copyfile(output / f"{image.name}.macho", HERE / "images" / f"{image.name}.macho")
        committed = HERE / "manifest.json"
        kept = {record["name"]: record for record in json.loads(committed.read_text())["images"]} if options.only else {}
        kept.update((record["name"], record) for record in records)
        merged = [kept[image.name] for image in IMAGES if image.name in kept]
        committed.write_text(json.dumps({"images": merged}, indent=1, sort_keys=True) + "\n")
    for record in records:
        print(f"{record['name']:18} {record['bytes']:8} {record['sha256']}")
    print(f"total {sum(record['bytes'] for record in records)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
