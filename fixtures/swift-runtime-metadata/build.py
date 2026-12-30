#!/usr/bin/env python3
"""Build the owned Swift runtime metadata images. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded.
For each image the output folder receives the linked twin (NAME.full), the
stripped copy (NAME.macho), the compiler IR (NAME.ll), the syntax tree
(NAME.ast.json) and one manifest.json. With --install the stripped copies and
the manifest replace the committed ones beside this script.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NEWEST = "arm64-apple-macos27.0"
OLDEST = "arm64-apple-macos11.0"
BEFORE_CONSTRAINED = "arm64-apple-macos12.0"
FORBIDDEN = (b"/Users", b"/private", b"/Volumes", b"/var/folders")
JOBS = 4
# strip itself adds this placeholder entry to some images; it names nothing in the sources.
STRIP_MARKER = "radr://5614542"


@dataclass(frozen=True)
class Image:
    name: str
    source: str
    module: str
    output: str = "dylib"
    target: str = NEWEST
    options: tuple[str, ...] = ("-Onone",)
    linker: tuple[str, ...] = ()
    needs: str | None = None


IMAGES = (
    Image("kinds-onone", "Kinds.swift", "Kinds"),
    Image("kinds-o", "Kinds.swift", "Kinds", options=("-O", "-whole-module-optimization")),
    Image("kinds-arm64e", "Kinds.swift", "Kinds", target="arm64e-apple-macos27.0"),
    Image("kinds-no-chained", "Kinds.swift", "Kinds", linker=("-no_fixup_chains",)),
    Image("generics", "Generics.swift", "Generics"),
    Image("library", "Library.swift", "Library", options=("-Onone", "-enable-library-evolution")),
    Image("client", "Client.swift", "Client", needs="library"),
    Image("views", "Views.swift", "Views", output="executable", options=("-O",)),
    Image("legacy", "Legacy.swift", "Legacy", output="executable", target=OLDEST, linker=("-fixup_chains",)),
    Image("reflection-off", "Kinds.swift", "Kinds",
          options=("-Onone", "-Xfrontend", "-disable-reflection-metadata")),
    Image("names-off", "Kinds.swift", "Kinds",
          options=("-Onone", "-Xfrontend", "-disable-reflection-names")),
    Image("plain-c", "plain.c", "plain", options=("-O1",)),
    Image("corners", "Corners.swift", "Corners"),
    Image("imports", "Imports.swift", "Imports"),
    Image("functions", "Functions.swift", "Functions"),
    Image("defaults", "Defaults.swift", "Defaults", options=("-Onone", "-enable-library-evolution")),
    Image("older", "Older.swift", "Older", target=BEFORE_CONSTRAINED),
)
BY_NAME = {image.name: image for image in IMAGES}


class BuildError(RuntimeError):
    pass


def run(arguments: list[str]) -> str:
    result = subprocess.run(arguments, cwd=HERE, capture_output=True, text=True)
    if result.returncode != 0:
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{result.stderr[-6000:]}")
    return result.stdout


def compile_arguments(image: Image, output: Path) -> list[str]:
    """Flags shared by the link, IR and syntax tree runs of one image."""
    if image.source.endswith(".c"):
        return ["xcrun", "clang", "-target", image.target, *image.options,
                f"-ffile-prefix-map={HERE}=."]
    arguments = ["xcrun", "swiftc", "-swift-version", "6", "-target", image.target,
                 "-parse-as-library", "-module-name", image.module, *image.options,
                 "-module-cache-path", str(output / "module-cache"),
                 "-file-prefix-map", f"{HERE}=."]
    if image.needs:
        arguments += ["-I", str(output / "work" / image.needs)]
    return arguments


def link_arguments(image: Image) -> list[str]:
    linker = ["-reproducible", *image.linker]
    if image.output == "dylib":
        linker += ["-install_name", f"@rpath/{image.name}"]
    return [item for value in linker for item in ("-Xlinker", value)]


def published_flags(image: Image) -> list[str]:
    """The same command with placeholders where a local folder would appear."""
    output = Path("@OUTPUT@")
    flags = [value.replace(str(HERE), "@FIXTURES@")
             for value in compile_arguments(image, output)[1:]]
    if image.output == "executable":
        flags.append("-emit-executable")
    elif image.source.endswith(".c"):
        flags.append("-dynamiclib")
    else:
        flags.append("-emit-library")
    if image.name == "library":
        flags.append("-emit-module")
    flags += link_arguments(image)
    if image.needs:
        flags.append(f"@OUTPUT@/work/{image.needs}/{image.needs}")
    return flags


def build_one(image: Image, output: Path) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    source = f"sources/{image.source}"
    # The leaf name is the identifier of the linker's ad-hoc signature.
    linked = work / image.name
    common = compile_arguments(image, output)
    full = output / f"{image.name}.full"
    stripped = output / f"{image.name}.macho"
    ir = output / f"{image.name}.ll"
    tree = output / f"{image.name}.ast.json"

    if image.source.endswith(".c"):
        run([*common, "-dynamiclib", source, *link_arguments(image), "-o", str(linked)])
        run([*common, "-S", "-emit-llvm", source, "-o", str(ir)])
        tree.write_text(run([*common, "-fsyntax-only", "-Xclang", "-ast-dump=json", source]))
    else:
        link = [*common, "-emit-executable" if image.output == "executable" else "-emit-library"]
        if image.name == "library":
            link += ["-emit-module", "-emit-module-path", str(work / f"{image.module}.swiftmodule")]
        link += [source, *link_arguments(image)]
        if image.needs:
            link.append(str(output / "work" / image.needs / image.needs))
        run([*link, "-o", str(linked)])
        run([*common, "-emit-ir", source, "-o", str(ir)])
        run([*common, "-dump-ast", "-dump-ast-format", "json", source, "-o", str(tree)])

    shutil.copyfile(linked, full)
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    run(["xcrun", "strip", "-S", "-x", str(stripped)])
    check_stripped(image, full, stripped)


def load_commands(data: bytes):
    if struct.unpack_from("<I", data)[0] != 0xFEEDFACF:
        raise BuildError("expected a thin 64-bit image")
    count = struct.unpack_from("<I", data, 16)[0]
    offset = 32
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, offset)
        yield command, offset
        offset += size


def sections(data: bytes) -> list[tuple[str, str, int, int, bytes]]:
    found = []
    for command, offset in load_commands(data):
        if command != 0x19:  # LC_SEGMENT_64
            continue
        for index in range(struct.unpack_from("<I", data, offset + 64)[0]):
            entry = offset + 72 + index * 80
            name, segment, address, size, start = struct.unpack_from("<16s16sQQI", data, entry)
            kind = data[entry + 64]
            body = b"" if kind in (0x01, 0x0C, 0x12) else data[start:start + size]
            found.append((segment.rstrip(b"\0").decode(), name.rstrip(b"\0").decode(), address, size, body))
    return found


def local_symbols(data: bytes) -> list[str]:
    """Names of symbol table entries that are debugging records or not external."""
    for command, offset in load_commands(data):
        if command != 0x2:  # LC_SYMTAB
            continue
        start, count, strings = struct.unpack_from("<III", data, offset + 8)
        found = []
        for index in range(count):
            name, kind = struct.unpack_from("<IB", data, start + index * 16)
            if kind & 0xE0 or not kind & 0x01:
                found.append(data[strings + name:data.index(0, strings + name)].decode(errors="replace"))
        return found
    return []


def check_stripped(image: Image, full: Path, stripped: Path) -> None:
    before, after = full.read_bytes(), stripped.read_bytes()
    if sections(before) != sections(after):
        raise BuildError(f"{image.name}: stripping changed a section")
    if remaining := [name for name in local_symbols(after) if name != STRIP_MARKER]:
        raise BuildError(f"{image.name}: {len(remaining)} local symbols remain")
    for marker in FORBIDDEN:
        if marker in after:
            raise BuildError(f"{image.name}: a local path marker is inside the stripped image")


def describe(image: Image, output: Path, toolchain: str, sdk: str) -> dict:
    data = (output / f"{image.name}.macho").read_bytes()
    return {
        "name": image.name,
        "sources": [f"sources/{image.source}"],
        "flags": published_flags(image),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "toolchain": toolchain,
        "sdk": sdk,
    }


def toolchain_line(tool: str) -> str:
    text = run(["xcrun", tool, "--version"])
    for line in text.splitlines():
        if "version" in line:
            return line[line.find("Apple"):] if "Apple" in line else line
    raise BuildError(f"no version line from {tool}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path, help="folder that receives the build")
    parser.add_argument("--only", action="append", choices=sorted(BY_NAME), help="build this image (repeatable)")
    parser.add_argument("--install", action="store_true", help="replace images/ and manifest.json beside this script")
    options = parser.parse_args()
    if options.install and options.only:
        parser.error("--install needs a build of every image")
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    wanted = [BY_NAME[name] for name in dict.fromkeys(options.only)] if options.only else list(IMAGES)
    needed = {image.needs for image in wanted if image.needs}
    first = [image for image in IMAGES
             if image.name in needed or (image in wanted and not image.needs)]
    second = [image for image in wanted if image.needs]
    try:
        with ThreadPoolExecutor(max_workers=JOBS) as pool:
            for stage in (first, second):
                list(pool.map(lambda image: build_one(image, output), stage))
        swift, clang = toolchain_line("swiftc"), toolchain_line("clang")
        sdk = run(["xcrun", "--show-sdk-version"]).strip()
        records = [describe(image, output, clang if image.source.endswith(".c") else swift, sdk)
                   for image in wanted]
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1

    manifest = output / "manifest.json"
    manifest.write_text(json.dumps({"images": records}, indent=1, sort_keys=True) + "\n")
    if options.install:
        (HERE / "images").mkdir(exist_ok=True)
        for image in wanted:
            shutil.copyfile(output / f"{image.name}.macho", HERE / "images" / f"{image.name}.macho")
        shutil.copyfile(manifest, HERE / "manifest.json")
    for record in records:
        print(f"{record['name']:18} {record['bytes']:8} {record['sha256']}")
    print(f"total {sum(record['bytes'] for record in records)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
