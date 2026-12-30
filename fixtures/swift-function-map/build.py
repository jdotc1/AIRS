#!/usr/bin/env python3
"""Build the owned images for the Swift function map. Maintainer script; needs Xcode.

The sources are compiled, linked and stripped, and are never executed or loaded.
For each image the output folder receives the linked twin (NAME.full), the
stripped copy (NAME.macho), the compiler IR (NAME.ll, or NAME.MODULE.ll for each
module of an image made of two, in link order) and one manifest.json. Module
interfaces and object files stay in the output folder. With --install the
stripped copies are copied into images/ and the manifest beside this script is
replaced; no other file in images/ is touched.

The steps that are not particular to these images come from the build script of
the metadata fixtures, which is loaded by path and not changed.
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
METADATA = HERE.parent / "swift-runtime-metadata"
TARGET = "arm64-apple-macos27.0"
ARM64E = "arm64e-apple-macos27.0"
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
class Module:
    source: str
    name: str
    options: tuple[str, ...] = ("-Onone",)


@dataclass(frozen=True)
class Image:
    name: str
    modules: tuple[Module, ...]
    target: str = TARGET
    needs: str | None = None

    def ir_names(self) -> list[str]:
        """The IR files of this image, in link order."""
        if len(self.modules) == 1:
            return [f"{self.name}.ll"]
        return [f"{self.name}.{module.name}.ll" for module in self.modules]


EVOLUTION = ("-Onone", "-enable-library-evolution")
COROUTINES = ("-Onone", "-enable-experimental-feature", "CoroutineAccessors", "-enable-library-evolution")
OPTIMIZED = ("-O", "-whole-module-optimization")

IMAGES = (
    Image("tables", (Module("Tables.swift", "Tables"),)),
    Image("tables-o", (Module("Tables.swift", "Tables", OPTIMIZED),)),
    Image("tables-arm64e", (Module("Tables.swift", "Tables"),), target=ARM64E),
    Image("resilient", (Module("Resilient.swift", "Resilient", EVOLUTION),)),
    Image("resilient-client", (Module("ResilientClient.swift", "ResilientClient"),), needs="resilient"),
    Image("linked", (Module("LinkA.swift", "LinkA", EVOLUTION), Module("LinkB.swift", "LinkB"))),
    Image("coroutines", (Module("Coroutines.swift", "Coroutines", COROUTINES),)),
    Image("coroutines-client", (Module("CoroutinesClient.swift", "CoroutinesClient", COROUTINES),),
          needs="coroutines"),
    Image("concurrency", (Module("Concurrency.swift", "Concurrency", ("-O",)),)),
)
BY_NAME = {image.name: image for image in IMAGES}


def run(arguments: list[str]) -> str:
    result = subprocess.run(arguments, cwd=HERE, capture_output=True, text=True)
    if result.returncode != 0:
        raise BuildError(f"{' '.join(arguments[:3])} failed:\n{result.stderr[-6000:]}")
    return result.stdout


def compile_arguments(image: Image, module: Module, output: Path) -> list[str]:
    """Flags shared by the compile, link and IR runs of one module."""
    arguments = ["xcrun", "swiftc", "-swift-version", "6", "-target", image.target,
                 "-parse-as-library", "-module-name", module.name, *module.options,
                 "-module-cache-path", str(output / "module-cache"),
                 "-file-prefix-map", f"{HERE}=."]
    if image.needs:
        arguments += ["-I", str(output / "work" / image.needs)]
    if len(image.modules) > 1:
        arguments += ["-I", str(output / "work" / image.name)]
    return arguments


def link_arguments(image: Image) -> list[str]:
    linker = ["-reproducible", "-install_name", f"@rpath/{image.name}"]
    return [item for value in linker for item in ("-Xlinker", value)]


def is_imported(image: Image, module: Module) -> bool:
    """Whether another module or image imports this one."""
    return (any(other.needs == image.name for other in IMAGES)
            or len(image.modules) > 1 and module is not image.modules[-1])


def published_flags(image: Image) -> list[str]:
    """The commands with placeholders where a local folder would appear."""
    output = Path("@OUTPUT@")
    flags: list[str] = []
    for module in image.modules:
        flags += [value.replace(str(HERE), "@FIXTURES@")
                  for value in compile_arguments(image, module, output)[1:]]
        if len(image.modules) > 1:
            flags += ["-c", f"sources/{module.source}"]
        if is_imported(image, module):
            flags.append("-emit-module")
    flags.append("-emit-library")
    flags += link_arguments(image)
    if image.needs:
        flags.append(f"@OUTPUT@/work/{image.needs}/{image.needs}")
    return flags


def build_one(image: Image, output: Path) -> None:
    work = output / "work" / image.name
    work.mkdir(parents=True, exist_ok=True)
    # The leaf name is the identifier of the linker's ad-hoc signature.
    linked = work / image.name
    inputs: list[str] = []
    for module, ir in zip(image.modules, image.ir_names()):
        common = compile_arguments(image, module, output)
        source = f"sources/{module.source}"
        interface = ["-emit-module", "-emit-module-path", str(work / f"{module.name}.swiftmodule")]
        if len(image.modules) > 1:
            compiled = str(work / f"{module.name}.o")
            run([*common, *(interface if is_imported(image, module) else []), "-c", source, "-o", compiled])
            inputs.append(compiled)
        else:
            inputs.append(source)
        run([*common, "-emit-ir", source, "-o", str(output / ir)])
    last = image.modules[-1]
    link = [*compile_arguments(image, last, output), "-emit-library"]
    if len(image.modules) == 1 and is_imported(image, last):
        link += ["-emit-module", "-emit-module-path", str(work / f"{last.name}.swiftmodule")]
    link += [*inputs, *link_arguments(image)]
    if image.needs:
        link.append(str(output / "work" / image.needs / image.needs))
    run([*link, "-o", str(linked)])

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
        "sources": [f"sources/{module.source}" for module in image.modules],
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
    parser.add_argument("--install", action="store_true", help="copy into images/ and replace manifest.json")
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
        toolchain = shared.toolchain_line("swiftc")
        sdk = run(["xcrun", "--show-sdk-version"]).strip()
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
        shutil.copyfile(manifest, HERE / "manifest.json")
    for record in records:
        print(f"{record['name']:18} {record['bytes']:8} {record['sha256']}")
    print(f"total {sum(record['bytes'] for record in records)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
