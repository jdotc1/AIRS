"""Write expected/ and digests.json with the reference reader of the function map.

expected/NAME.json is the reference reader's document for each compiled image of manifest.json.
digests.json holds the SHA-256 of the document, or the refusal code, for every image of this folder
and of the metadata fixtures (as metadata/NAME), for every case of cases.json, and for a table of
changed copies of the compiled images.

They pin the native reader and the reference reader to each other, byte for byte. They are
not evidence that a value is right: truth/ and the cases say that.

    python3 expected.py            # write
    python3 expected.py --check    # compare, change nothing
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
METADATA = HERE.parent / "swift-runtime-metadata"
ASYNC_SECTIONS = "__swift_as_"
NO_SWIFT = "plain-c"  # a compiled image of the metadata fixtures with nothing to change
ROWS, METADATA_ROWS, METADATA_REFUSED = 40, 10, 2  # changed copies for each image, refusals among them


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The script of the metadata fixtures: changed bytes, outcomes, changed copies and the command line.
M = load("swift_metadata_expected", METADATA / "expected.py")


def load_reader():
    return load("swift_function_map_reference", HERE.parents[1] / "scripts/swift_function_map_reference.py")


def image(name: str) -> bytes:
    """An image of this folder, or metadata/NAME for one of the metadata fixtures."""
    folder, _, stem = name.rpartition("/")
    return ((METADATA if folder else HERE) / "images" / f"{stem}.macho").read_bytes()


def table_words(reader, data: bytes, document: dict) -> list[list[int]]:
    """File offsets of the words of the tables that the document was read from, one list for each kind."""
    mapped = reader.M.Image(data)

    def offset(address: int, size: int) -> int:
        segment = mapped.segment_of(address, size)
        return segment.offset + address - segment.address

    def words(records: list[tuple[int, int]]) -> list[int]:
        return [at for address, size in records if size
                for at in range(offset(address, size), offset(address, size) + size - 3, 4)]

    def entries(owners: str, table: str, size: int) -> list[int]:
        return words([(int(entry["address"], 16), size)
                      for owner in document[owners] for entry in owner.get(table, ())])

    # A protocol descriptor: six words, its signature, then two words for each requirement.
    requirements = []
    for protocol in document["protocols"]:
        address = int(protocol["address"], 16)
        signature, count = struct.unpack_from("<II", data, offset(address, 24) + 12)
        requirements.append((address + 24 + 12 * signature, 8 * count))
    # A witness table starts with its conformance; the slot of requirement `index` is `index` + 1 slots on.
    headers = [(int(first["address"], 16) - 8 * (first["index"] + 1), 8)
               for first in (owner["witnesses"][0] for owner in document["conformances"] if owner.get("witnesses"))]
    tables = [entries("types", "methods", 8), entries("types", "overrides", 12), words(requirements),
              entries("conformances", "witnesses", 8) + words(headers),
              entries("conformances", "resilientWitnesses", 8)]
    tables += [words([(int(section["address"], 16), section["bytes"])])
               for section in document["sections"] if section["name"].startswith(ASYNC_SECTIONS)]
    return [found for found in tables if found]


def changed_copies(reader, name: str) -> list[list]:
    """Rows [image, offset, bytes, outcome] whose function map differs in more than the image's digest."""
    data = image(name)
    groups = M.interesting(data, (ASYNC_SECTIONS,)) + table_words(reader, data, reader.read_image(data))
    if name.startswith("metadata/"):
        return M.changed_copies(reader, name, data, groups, METADATA_ROWS, METADATA_REFUSED)
    return M.changed_copies(reader, name, data, groups, ROWS)


def compiled(folder: Path) -> list[str]:
    return sorted(entry["name"] for entry in json.loads((folder / "manifest.json").read_text())["images"])


def files() -> dict[str, bytes]:
    reader, written, images = load_reader(), {}, {}
    names = sorted([path.stem for path in (HERE / "images").glob("*.macho")]
                   + ["metadata/" + path.stem for path in (METADATA / "images").glob("*.macho")])
    for name in names:
        images[name], document = M.outcome(reader, image(name))
        if name in compiled(HERE):
            written[f"expected/{name}.json"] = document
    lines = ['{"kind":"airs.swift-function-map-digests","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(images[name])}," for name in names]
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":{')
    for case in json.loads((HERE / "cases.json").read_text())["cases"]:
        data = M.changed(image(case["image"]), case.get("edits", []), case.get("length"))
        lines.append(f"{json.dumps(case['name'])}:{json.dumps(M.outcome(reader, data)[0])},")
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"changed":[')
    for name in compiled(HERE) + ["metadata/" + name for name in compiled(METADATA) if name != NO_SWIFT]:
        lines += [json.dumps(row, separators=(",", ":")) + "," for row in changed_copies(reader, name)]
    lines[-1] = lines[-1][:-1] + "]}"
    written["digests.json"] = ("\n".join(lines) + "\n").encode()
    return written


if __name__ == "__main__":
    # main() of the metadata script, for the files of this folder.
    M.HERE, M.files, M.__doc__ = HERE, files, __doc__
    sys.exit(M.main(sys.argv[1:]))
