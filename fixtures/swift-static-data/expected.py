"""Write expected/ with the reference reader of the static data.

expected/NAME.json is the reference reader's document for each image of this folder. The documents
pin the native reader and the reference reader to each other, byte for byte. They are not evidence
that a value is right: truth/ says that.

    python3 expected.py            # write
    python3 expected.py --check    # compare, change nothing
"""
from __future__ import annotations

import importlib.util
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
    for path in sorted((HERE / "images").glob("*.macho")):
        written[f"expected/{path.stem}.json"] = reader.canonical(reader.read_static_data(path.read_bytes()))
    return written


if __name__ == "__main__":
    # main() of the metadata script, for the files of this folder.
    M.HERE, M.files, M.__doc__ = HERE, files, __doc__
    sys.exit(M.main(sys.argv[1:]))
