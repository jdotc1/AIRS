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
    reader, cases = load_reader(), load("swift_static_data_cases", HERE / "cases.py")

    def document(name):
        return reader.read_static_data((HERE / "images" / f"{name}.macho").read_bytes())

    names = [entry["name"] for entry in json.loads((HERE / "manifest.json").read_text())["images"]]
    samples = ("closures-o", "keypaths-o", "shapes-o", "conformances-o", "arrays-macos14", "layouts-o",
               "closures-macos11", "jumps-o")
    made = cases.side_by_side([lambda name=name: reader.canonical(document(name)) for name in names]
                              + [lambda name=name: reader.lines(document(name)) for name in samples])
    written = dict(zip([f"expected/{name}.json" for name in names] + [f"lines/{name}.jsonl" for name in samples], made))
    written["digests.json"] = cases.digests()
    return written


if __name__ == "__main__":
    # main() of the metadata script, for the files of this folder.
    M.HERE, M.files, M.__doc__ = HERE, files, __doc__
    sys.exit(M.main(sys.argv[1:]))
