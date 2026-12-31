"""Write expected/ and digests.json with the reference reader of the static data.

expected/NAME.json is the reference reader's document for each compiled image of manifest.json, and
lines/NAME.jsonl is that of one optimized image of each source but TypeNames.swift, and of one image
with pointers in opcodes, as JSON lines.
digests.json is what cases.py makes of the reader: for every image of this folder, every case and a
table of changed copies. Both pin the native reader and the reference reader to each other, byte for
byte. They are not evidence that a value is right: truth/ and the cases say that.

    python3 expected.py            # write
    python3 expected.py --check    # compare, change nothing
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The script of the metadata fixtures: outcomes and the command line.
M = load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")


def load_reader():
    return load("swift_static_data_reference", HERE.parents[1] / "scripts/swift_static_data_reference.py")


def files() -> dict[str, bytes]:
    reader, written = load_reader(), {}
    for entry in json.loads((HERE / "manifest.json").read_text())["images"]:
        data = (HERE / "images" / f"{entry['name']}.macho").read_bytes()
        written[f"expected/{entry['name']}.json"] = reader.canonical(reader.read_static_data(data))
    for name in ("closures-o", "keypaths-o", "shapes-o", "conformances-o", "closures-macos11"):
        data = (HERE / f"images/{name}.macho").read_bytes()
        written[f"lines/{name}.jsonl"] = reader.lines(reader.read_static_data(data))
    written["digests.json"] = load("swift_static_data_cases", HERE / "cases.py").digests()
    return written


if __name__ == "__main__":
    # main() of the metadata script, for the files of this folder.
    M.HERE, M.files, M.__doc__ = HERE, files, __doc__
    sys.exit(M.main(sys.argv[1:]))
