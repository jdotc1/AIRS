#!/usr/bin/env python3
"""Build the owned pair of images for the Swift metadata comparison. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded.
For each image the build folder receives the linked twin (NAME.full), the
stripped copy (NAME.macho), the compiler IR (NAME.ll) and one manifest.json.
With --install the stripped copies are copied into images/, the manifest beside
this script is replaced and documents/ receives the document that the reference
reader makes of each image. differences.json is written by hand and is not
touched. With --twice every image is built a second time, in another folder, and
the script fails unless both builds give the same bytes.

The steps that are not particular to these images come from the build script of
the function map fixtures, which is loaded by path and not changed.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
READER = HERE.parent.parent / "scripts" / "swift_metadata_reference.py"
TARGET = "arm64-apple-macos27.0"
MODULE = "Atlas"
JOBS = 3

sys.dont_write_bytecode = True  # loading the other scripts must leave no cache beside them


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


function_map = load("swift_function_map_build", HERE.parent / "swift-function-map" / "build.py")
shared = function_map.shared  # the build script of the metadata fixtures
BuildError = shared.BuildError


@dataclass(frozen=True)
class Image:
    name: str
    version: str
    options: tuple[str, ...] = ("-Onone",)

    def sources(self) -> list[str]:
        """Every file of one version, in a fixed order."""
        return sorted(f"sources/{self.version}/{path.name}"
                      for path in (HERE / "sources" / self.version).glob("*.swift"))


IMAGES = (
    Image("before", "before"),
    Image("after", "after"),
    Image("before-o", "before", ("-O",)),
    Image("before-names-off", "before", ("-Onone", "-Xfrontend", "-disable-reflection-names")),
    Image("before-reflection-off", "before", ("-Onone", "-Xfrontend", "-disable-reflection-metadata")),
)
BY_NAME = {image.name: image for image in IMAGES}


def run(arguments: list[str]) -> bytes:
    result = subprocess.run(arguments, cwd=HERE, capture_output=True)
    if result.returncode != 0:
        message = result.stderr[-6000:].decode(errors="replace")
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{message}")
    return result.stdout


def compile_arguments(image: Image, output: Path) -> list[str]:
    """Flags shared by the link and IR runs of one image. One module, so whole-module mode."""
    return ["xcrun", "swiftc", "-swift-version", "6", "-target", TARGET,
            "-parse-as-library", "-module-name", MODULE, *image.options, "-whole-module-optimization",
            "-module-cache-path", str(output / "module-cache"),
            "-file-prefix-map", f"{HERE}=."]


def link_arguments(image: Image) -> list[str]:
    linker = ["-reproducible", "-install_name", f"@rpath/{image.name}"]
    return [item for value in linker for item in ("-Xlinker", value)]


def published_flags(image: Image) -> list[str]:
    """The link command with placeholders where a local folder would appear."""
    flags = [value.replace(str(HERE), "@FIXTURES@")
             for value in compile_arguments(image, Path("@OUTPUT@"))[1:]]
    return [*flags, "-emit-library", *link_arguments(image)]


def build_one(image: Image, output: Path) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    # The leaf name is the identifier of the linker's ad-hoc signature.
    linked = work / image.name
    common = compile_arguments(image, output)
    run([*common, "-emit-library", *image.sources(), *link_arguments(image), "-o", str(linked)])
    run([*common, "-emit-ir", *image.sources(), "-o", str(output / f"{image.name}.ll")])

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
        "sources": image.sources(),
        "flags": published_flags(image),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "toolchain": toolchain,
        "sdk": sdk,
    }


def install(output: Path, manifest: Path) -> None:
    (HERE / "images").mkdir(exist_ok=True)
    (HERE / "documents").mkdir(exist_ok=True)
    for image in IMAGES:
        shutil.copyfile(output / f"{image.name}.macho", HERE / "images" / f"{image.name}.macho")
        # The reader takes the image as data; -I keeps this folder off its import path.
        document = run([sys.executable, "-I", "-B", str(READER), f"images/{image.name}.macho"])
        (HERE / "documents" / f"{image.name}.json").write_bytes(document)
    shutil.copyfile(manifest, HERE / "manifest.json")


def build_all(wanted: list[Image], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        list(pool.map(lambda image: build_one(image, output), wanted))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build-dir", required=True, type=Path, help="folder that receives the build")
    parser.add_argument("--twice", action="store_true", help="build again elsewhere and compare the bytes")
    parser.add_argument("--only", action="append", choices=sorted(BY_NAME), help="build this image (repeatable)")
    parser.add_argument("--install", action="store_true",
                        help="replace images/, documents/ and manifest.json beside this script")
    options = parser.parse_args()
    if options.install and options.only:
        parser.error("--install needs a build of every image")
    build_dir = options.build_dir.resolve()
    output = build_dir / "first" if options.twice else build_dir

    wanted = [BY_NAME[name] for name in dict.fromkeys(options.only)] if options.only else list(IMAGES)
    try:
        build_all(wanted, output)
        if options.twice:
            build_all(wanted, build_dir / "second")
            for image in wanted:
                leaf = f"{image.name}.macho"
                if (output / leaf).read_bytes() != (build_dir / "second" / leaf).read_bytes():
                    raise BuildError(f"{image.name}: two builds differ")
        toolchain = shared.toolchain_line("swiftc")
        sdk = shared.run(["xcrun", "--show-sdk-version"]).strip()
        records = [describe(image, output, toolchain, sdk) for image in wanted]
        manifest = output / "manifest.json"
        manifest.write_text(json.dumps({"images": records}, indent=1, sort_keys=True) + "\n")
        if options.install:
            install(output, manifest)
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1

    for record in records:
        print(f"{record['name']:22} {record['bytes']:8} {record['sha256']}")
    print(f"total {sum(record['bytes'] for record in records)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
