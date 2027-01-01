#!/usr/bin/env python3
"""Build library images from open-source Swift packages for truth_at_scale.py. Maintainer script; needs Xcode.

    python3 -I -B package_images.py SOURCES --output IMAGES [--package NAME...] [--variant VARIANT...]
            [--wrapper COMMAND]

SOURCES holds one folder for each package, which the maintainer puts there; this script downloads nothing:

    RevenueCat 5.98.0, GRDB 7.11.1, SwiftSoup 2.14.3, RxSwift 6.10.2, Nuke 13.2.0,
    swift-collections 1.7.8, swift-async-algorithms 1.1.7

A VARIANT is arm64-O, arm64e-O, arm64-Osize or arm64-O-evolution; without --variant it is arm64-O. Each module is
compiled with whole-module optimization, so that it has one IR module and one object, and linked as a dynamic library.
Nothing built is loaded or run. IMAGES/NAME-VARIANT receives the linked twin (NAME.full) with its debug symbols
(NAME.dSYM), the stripped copy (NAME.macho), the compiler's IR (NAME.ll) and SIL (NAME.sil) and image.json. An image
that has its image.json is not built again. `--wrapper COMMAND` sends each compiler run through a command, such as one
that queues them.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

OS = "macos27.0"
VARIANTS = {"arm64-O": ("arm64", "O", False), "arm64e-O": ("arm64e", "O", False),
            "arm64-Osize": ("arm64", "Osize", False), "arm64-O-evolution": ("arm64", "O", True)}


def features(kind: str, names: list) -> list:
    return [item for name in names for item in (f"-enable-{kind}-feature", name)]


def module(package: str, name: str, root: str, mode: str, flags=(), deps=(), exclude=(), link=(), out=None) -> dict:
    return {"package": package, "module": name, "root": root, "mode": mode, "flags": list(flags), "deps": list(deps),
            "exclude": list(exclude), "link": list(link), "out": out or package}


SQLITE = "GRDB/Sources/GRDBSQLite"
COLLECTION_RELEASES = [
    ("5.0", "macOS 10.14.4, iOS 12.2, watchOS 5.2, tvOS 12.2"),
    ("5.1", "macOS 10.15, iOS 13.0, watchOS 6.0, tvOS 13.0"),
    ("5.6", "macOS 12.3, iOS 15.4, watchOS 8.5, tvOS 15.4"), ("5.7", "macOS 13.0, iOS 16.0, watchOS 9.0, tvOS 16.0"),
    ("5.8", "macOS 13.3, iOS 16.4, watchOS 9.4, tvOS 16.4"), ("5.9", "macOS 14.0, iOS 17.0, watchOS 10.0, tvOS 17.0"),
    ("5.10", "macOS 14.4, iOS 17.4, watchOS 10.4, tvOS 17.4, visionOS 1.1"),
    ("6.0", "macOS 15.0, iOS 18.0, watchOS 11.0, tvOS 18.0, visionOS 2.0"),
    ("6.1", "macOS 15.4, iOS 18.4, watchOS 11.4, tvOS 18.4, visionOS 2.4"),
    ("6.2", "macOS 26.0, iOS 26.0, watchOS 26.0, tvOS 26.0, visionOS 26.0"),
    ("6.3", "macOS 26.4, iOS 26.4, watchOS 26.4, tvOS 26.4, visionOS 26.4"),
    ("6.4", "macOS 27.0, iOS 27.0, watchOS 27.0, tvOS 27.0, visionOS 27.0"),
    ("6.5", "macOS 9999, iOS 9999, watchOS 9999, tvOS 9999, visionOS 9999")]
COLLECTION_FLAGS = [
    "-D", "COLLECTIONS_RANDOMIZED_TESTING", "-strict-memory-safety", "-package-name", "swift_collections",
    *features("upcoming", ["MemberImportVisibility"]),
    *features("experimental", [f"AvailabilityMacro=SwiftStdlib {v}: {p}" for v, p in COLLECTION_RELEASES]
              + ["BuiltinModule", "Lifetimes", "InoutLifetimeDependence", "SuppressedAssociatedTypesWithDefaults"])]
ASYNC_FLAGS = ["-package-name", "swift_async_algorithms", *features("experimental", [
    "AvailabilityMacro=AsyncAlgorithms 1.0:macOS 10.15, iOS 13.0, tvOS 13.0, watchOS 6.0",
    *[f"AvailabilityMacro=AsyncAlgorithms {v}:macOS 15.0, iOS 18.0, tvOS 18.0, watchOS 11.0, visionOS 2.0"
      for v in ("1.1", "1.2", "1.3")], "StrictConcurrency=complete"])]


def collection(name: str, deps=()) -> dict:
    return module("swift-collections", name, f"swift-collections/Sources/{name}", "6", COLLECTION_FLAGS, deps,
                  out=f"swift-collections-{name}")


# Each chain is built in order; chains run side by side.
CHAINS = [
    [module("RevenueCat", "RevenueCat", "RevenueCat/Sources", "5",
            exclude=["LocalReceiptParsing/ReceiptParser-only-files/"])],
    [module("GRDB", "GRDB", "GRDB/GRDB", "6",
            ["-D", "SQLITE_ENABLE_FTS5", "-D", "SQLITE_ENABLE_SNAPSHOT", "-I", SQLITE,
             *features("upcoming", ["MemberImportVisibility"])], link=["-lsqlite3"])],
    [module("SwiftSoup", "SwiftSoup", "SwiftSoup/Sources", "6")],
    [module("RxSwift", "RxSwift", "RxSwift/RxSwift", "5")],
    [module("Nuke", "Nuke", "Nuke/Sources/Nuke", "6")],
    [collection("InternalCollectionsUtilities"), collection("SpanPreview", ["InternalCollectionsUtilities"]),
     collection("DequeModule", ["InternalCollectionsUtilities", "SpanPreview"]),
     collection("OrderedCollections", ["InternalCollectionsUtilities"]),
     module("swift-async-algorithms", "AsyncAlgorithms", "swift-async-algorithms/Sources/AsyncAlgorithms", "6",
            ASYNC_FLAGS, ["InternalCollectionsUtilities", "SpanPreview", "DequeModule", "OrderedCollections"])],
]
DEPENDED = {name for chain in CHAINS for item in chain for name in item["deps"]}


def run(command: list, folder: Path) -> None:
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace", timeout=1800)
    if result.returncode != 0:
        errors = [line for line in result.stderr.splitlines() if "error:" in line]
        raise RuntimeError(f"exit {result.returncode}: " + (" | ".join(errors[:4]) or result.stderr[-1500:]))


def build(options, item: dict, variant: str) -> None:
    arch, level, evolution = VARIANTS[variant]
    sources, output = options.sources.resolve(), options.output.resolve()
    name = f"{item['out']}-{variant}"
    folder, work = output / name, output / name / "work"
    shutil.rmtree(folder, ignore_errors=True)
    work.mkdir(parents=True)
    files = sorted(str(path.relative_to(sources)) for path in (sources / item["root"]).rglob("*.swift")
                   if not any(left_out in str(path.relative_to(sources)) for left_out in item["exclude"]))
    if not files:
        raise RuntimeError(f"no Swift file under {item['root']} of the sources")
    by_name = {other["module"]: other for chain in CHAINS for other in chain}
    deps = [output / f"{by_name[dep]['out']}-{variant}" / "work" for dep in item["deps"]]
    target = f"{arch}-apple-{OS}"
    flags = ["-swift-version", item["mode"], "-target", target, "-parse-as-library", "-module-name", item["module"],
             "-g", f"-{level}", "-whole-module-optimization", *(["-enable-library-evolution"] if evolution else []),
             "-module-cache-path", str(output / "cache"), "-file-prefix-map", f"{sources}=.", *item["flags"],
             *[word for dep in deps for word in ("-I", str(dep))]]
    swiftc = [*options.wrapper, "xcrun", "swiftc", *flags]
    member, linked = work / f"{item['module']}.o", work / name
    emits = ["-emit-module", "-emit-module-path", str(work / f"{item['module']}.swiftmodule")] \
        if item["module"] in DEPENDED else []
    libraries = [word for dep, path in zip(item["deps"], deps) for word in ("-L", str(path), f"-l{dep}")]
    run([*swiftc, *emits, "-c", *files, "-o", str(member)], sources)
    run([*swiftc, "-emit-library", str(member), "-Xlinker", "-reproducible", "-Xlinker", "-install_name", "-Xlinker",
         f"@rpath/{name}", *libraries, *item["link"], "-o", str(linked)], sources)
    full, stripped = folder / f"{name}.full", folder / f"{name}.macho"
    shutil.copyfile(linked, full)
    run(["xcrun", "dsymutil", str(full), "-o", str(folder / f"{name}.dSYM")], sources)
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    run(["xcrun", "strip", "-S", "-x", str(stripped)], sources)
    for option, suffix in (("-emit-ir", "ll"), ("-emit-sil", "sil")):
        run([*swiftc, option, *files, "-o", str(folder / f"{name}.{suffix}")], sources)
    member.unlink()
    linked.unlink()
    if item["module"] in DEPENDED:
        (work / f"lib{item['module']}.dylib").symlink_to(f"../{name}.full")
    record = {"name": name, "package": item["package"], "modules": [item["module"]], "target": target,
              "opt": f"-{level}", "libraryEvolution": evolution,
              "paths": {suffix: f"{name}.{suffix}" for suffix in ("full", "macho", "dSYM", "ll", "sil")}}
    (folder / "image.json").write_text(json.dumps(record, indent=1) + "\n")


def build_chain(options, chain: list, variant: str) -> list:
    """Build the modules of a chain that were asked for, and those that they need. Returns what failed."""
    wanted = {item["module"] for item in chain if not options.package or item["package"] in options.package}
    for item in reversed(chain):
        if item["module"] in wanted:
            wanted.update(item["deps"])
    done, failed = set(), []
    for item in chain:
        name = f"{item['out']}-{variant}"
        if item["module"] not in wanted:
            continue
        if not set(item["deps"]) <= done:
            failed.append(name)
            print("skipped", name, "because a module that it needs failed", flush=True)
            continue
        try:
            if not (options.output / name / "image.json").exists():
                build(options, item, variant)
            done.add(item["module"])
            print("built", name, flush=True)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            failed.append(name)
            print("failed", name, str(error)[:600], flush=True)
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", type=Path, help="the folder that holds one folder for each package")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--package", nargs="+", choices=sorted({item["package"] for chain in CHAINS for item in chain}))
    parser.add_argument("--variant", nargs="+", default=["arm64-O"], choices=sorted(VARIANTS))
    parser.add_argument("--wrapper", default=[], type=shlex.split, help="a command that each compiler run goes through")
    options = parser.parse_args()
    failed = []
    for variant in options.variant:
        with ThreadPoolExecutor(len(CHAINS)) as pool:
            for found in pool.map(lambda chain: build_chain(options, chain, variant), CHAINS):
                failed += found
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
