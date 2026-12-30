"""Write expected/ and digests.json with the reference reader.

expected/NAME.json is the reference reader's document for each image of manifest.json.
digests.json holds the SHA-256 of the document, or the refusal code, for every image, for
every case of the cases-*.json files, and for a table of changed copies of the images.

They pin the native reader and the reference reader to each other, byte for byte. They are
not evidence that a value is right: truth/, names.json and the cases say that.

    python3 expected.py            # write
    python3 expected.py --check    # compare, change nothing
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
CASES = ("cases-image", "cases-records")
TOO_LARGE = ("names", "synthetic-image-commands", "synthetic-image-long")  # no changed copies
ROWS, REFUSED, TRIES = 40, 8, 4000  # changed copies for each image, refusals among them, attempts


def load_reader():
    path = HERE.parents[1] / "scripts/swift_metadata_reference.py"
    spec = importlib.util.spec_from_file_location("swift_reference", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def image(name: str) -> bytes:
    return (HERE / "images" / f"{name}.macho").read_bytes()


def changed(data: bytes, edits: list, length: int | None = None) -> bytes:
    """A copy cut to a length, or filled up to it with zero bytes, with bytes written at file offsets."""
    copy = bytearray(data if length is None else data[:length].ljust(length, b"\0"))
    for offset, written in edits:
        written = bytes.fromhex(written)
        if offset < 0 or offset + len(written) > len(copy):
            raise ValueError(f"edit outside the image: {offset}")
        copy[offset:offset + len(written)] = written
    return bytes(copy)


def outcome(reader, data: bytes) -> tuple[str, bytes | None]:
    """The digest of the canonical document and the document, or the refusal code."""
    try:
        document = reader.canonical(reader.read_image(data))
    except reader.Refusal as refusal:
        return refusal.code, None
    return hashlib.sha256(document).hexdigest(), document


def interesting(data: bytes, more: tuple[str, ...] = ()) -> list[list[int]]:
    """File offsets of 4-byte words: load commands, chained fixups, and what Swift records use.
    `more` names further section prefixes that count as records."""
    commands, fixups, records = [], [], []
    commands += range(0, 32 + struct.unpack_from("<I", data, 20)[0], 4)
    at = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, at)
        if command == 0x80000034:
            start, length = struct.unpack_from("<II", data, at + 8)
            fixups += range(start, start + length - 3, 4)
        if command == 0x19:
            for index in range(struct.unpack_from("<I", data, at + 64)[0]):
                section = at + 72 + 80 * index
                name = data[section:section + 16].rstrip(b"\0").decode()
                length, = struct.unpack_from("<Q", data, section + 40)
                start, = struct.unpack_from("<I", data, section + 48)
                if start and (name.startswith(("__swift5", "__constg_swiftt", *more))
                              or name in ("__const", "__data", "__got", "__objc_imageinfo")):
                    records += range(start, start + length - 3, 4)
        at += size
    return [words for words in (commands, fixups, records, records, records, records, records, records) if words]


def changed_copies(reader, name: str, data: bytes | None = None, groups: list | None = None,
                   count: int = ROWS, refusals: int = REFUSED) -> list[list]:
    """Rows [image, offset, bytes, outcome] whose document differs in more than the image's digest.
    Without `data` and `groups`: the image of this folder with that name, and its interesting words."""
    data = image(name) if data is None else data
    state = int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "little") | 1
    base = reader.read_image(data)
    groups, rows, refused, seen = groups or interesting(data), [], 0, set()

    def draw(bound: int) -> int:
        nonlocal state
        state ^= state << 13 & (1 << 64) - 1
        state ^= state >> 7
        state ^= state << 17 & (1 << 64) - 1
        return state % bound

    for _ in range(TRIES):
        words = groups[draw(len(groups))]
        offset = words[draw(len(words))]
        old, = struct.unpack_from("<I", data, offset)
        new = (0, old + 1, old + 2, old + 4, old - 4, 0x7FFFFFF0, 0xFFFFFFFF, old ^ 1 << 31, old | 1 << 16,
               old ^ 1 << 8, old ^ 1 << draw(32))[draw(11)] & 0xFFFFFFFF
        if new == old or (offset, new) in seen:
            continue
        seen.add((offset, new))
        written = struct.pack("<I", new).hex()
        copy = changed(data, [[offset, written]])
        result, document = outcome(reader, copy)
        if document is None:
            refused += 1
            if refused > refusals:
                continue
        else:
            found = json.loads(document)
            found["image"]["sha256"] = base["image"]["sha256"]
            if found == base:
                continue
        rows.append([name, offset, written, result])
        if len(rows) == count:
            break
    return rows


def files() -> dict[str, bytes]:
    reader, written, images = load_reader(), {}, {}
    compiled = {entry["name"] for entry in json.loads((HERE / "manifest.json").read_text())["images"]}
    names = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    for name in names:
        images[name], document = outcome(reader, image(name))
        if name in compiled:
            written[f"expected/{name}.json"] = document
    lines = ['{"kind":"airs.swift-metadata-digests","schemaVersion":1,', '"images":{']
    lines += [f"{json.dumps(name)}:{json.dumps(images[name])}," for name in names]
    lines[-1] = lines[-1][:-1] + "},"
    for table in CASES:
        lines.append(f'"{table}":{{')
        for case in json.loads((HERE / f"{table}.json").read_text())["cases"]:
            data = changed(image(case["image"]), case.get("edits", []), case.get("length"))
            lines.append(f"{json.dumps(case['name'])}:{json.dumps(outcome(reader, data)[0])},")
        lines[-1] = lines[-1][:-1] + "},"
    lines.append('"changed":[')
    for name in names:
        if name not in TOO_LARGE:
            lines += [json.dumps(row, separators=(",", ":")) + "," for row in changed_copies(reader, name)]
    lines[-1] = lines[-1][:-1] + "]}"
    written["digests.json"] = ("\n".join(lines) + "\n").encode()
    return written


def main(arguments: list[str]) -> int:
    if arguments not in ([], ["--check"]):
        print(__doc__, file=sys.stderr)
        return 2
    different = 0
    for name, data in files().items():
        path = HERE / name
        if path.is_file() and path.read_bytes() == data:
            continue
        different += 1
        print(("differs: " if arguments else "wrote: ") + name)
        if not arguments:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
    return 1 if arguments and different else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
