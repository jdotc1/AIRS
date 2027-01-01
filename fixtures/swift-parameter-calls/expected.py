"""Write expected/, lines/ and digests.json with the reference reader of the calls through parameters.

expected/NAME.json is the reference reader's document of each image: the images of the slot calls that cases.py
names, and the hand-made image of this folder. digests.json holds what the reader gives for each of them, for each
case of cases.json and for a table of changed copies. They pin the native reader and the reference reader to each
other, byte for byte. They are not evidence that a value is right: the cases say that.

    python3 expected.py                   # write
    python3 expected.py --check           # compare, change nothing
    python3 expected.py --only cases      # one part: images (documents and lines, too), cases or changed

What is written does not depend on --processes. With --only the other parts of digests.json stay as they are.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SLOT_CALLS = HERE.parent / "swift-slot-calls"
PARTS = ("images", "cases", "changed")
LINES = ("closures-o", "synthetic-parameter-calls")
ROWS = 12  # changed copies for each image


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metadata_script():
    """The script of the metadata fixtures: outcomes, edits and the choice of the changed copies."""
    return load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")


def reader():
    """The reference reader, under the name that the metadata script calls."""
    found = load("swift_parameter_calls_reference", ROOT / "scripts/swift_parameter_calls_reference.py")
    found.read_image = found.read_parameter_calls
    return found


def names() -> list[str]:
    cases = json.loads((HERE / "cases.json").read_text())
    own = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    return sorted([*cases["slotCallImages"], *own])


def image(name: str) -> bytes:
    own = HERE / "images" / f"{name}.macho"
    return (own if own.is_file() else SLOT_CALLS / "images" / f"{name}.macho").read_bytes()


def read(name: str, edits: list) -> tuple:
    """(digest or refusal, document or None) of an image with bytes written into it."""
    M = metadata_script()
    return M.outcome(reader(), M.changed(image(name), edits))


def code_words(data: bytes, document: dict) -> list[int]:
    """File offsets of each call through a parameter and each call of such a function, and of the eight words in
    front of it: the words that decide what the document says of them."""
    position = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, position)
        if command == 0x19 and data[position + 8:position + 24].rstrip(b"\0") == b"__TEXT":
            base = struct.unpack_from("<Q", data, position + 24)[0]
            break
        position += size
    places = set()
    for function in document["functions"]:
        for parameter in function["parameters"]:
            places.update(int(call["address"], 16) for call in parameter["calls"])
            places.update(int(caller["at"], 16) for caller in parameter["callers"])
    return sorted({place - base - 4 * back for place in places for back in range(9) if place - base - 4 * back >= 0})


def changed_rows(name: str) -> list:
    """The changed copies of one image: of its load commands, fixups, records and the code at its calls."""
    M, READER = metadata_script(), reader()
    data = image(name)
    sites = code_words(data, READER.read_image(data))
    return M.changed_copies(READER, name, data, M.interesting(data) + ([sites] * 6 if sites else []), ROWS)


def rendered(parts: dict) -> bytes:
    """digests.json: one line for each entry."""
    text = ['{"kind":"airs.swift-parameter-calls-digests","schemaVersion":1,']
    for part in ("images", "cases"):
        text.append(f'"{part}":{{')
        text += [f"{json.dumps(name)}:{json.dumps(result)}," for name, result in parts[part].items()]
        text[-1] = text[-1][:-1] + "},"
    text.append('"changed":[')
    text += [json.dumps(row, separators=(",", ":")) + "," for row in parts["changed"]]
    text[-1] = text[-1][:-1] + "]}"
    return ("\n".join(text) + "\n").encode()


def files(only: str | None, processes: int) -> dict[str, bytes]:
    written = {}
    digests = HERE / "digests.json"
    pinned = json.loads(digests.read_text()) if digests.is_file() else {"images": {}, "cases": {}, "changed": []}
    parts = {part: pinned[part] for part in PARTS}
    wanted = (only,) if only else PARTS
    with ProcessPoolExecutor(processes) as pool:
        if "images" in wanted:
            answers = {name: pool.submit(read, name, []) for name in names()}
            parts["images"] = {}
            for name, answer in answers.items():
                result, document = answer.result()
                parts["images"][name] = result
                written[f"expected/{name}.json"] = document
                if name in LINES:
                    written[f"lines/{name}.jsonl"] = reader().lines(json.loads(document))
        if "cases" in wanted:
            cases = json.loads((HERE / "cases.json").read_text())["cases"]
            if len({case["name"] for case in cases}) != len(cases):
                raise SystemExit("two cases have one name")
            answers = [(case["name"], pool.submit(read, case["image"], case["edits"])) for case in cases]
            parts["cases"] = {name: answer.result()[0] for name, answer in answers}
        if "changed" in wanted:
            parts["changed"] = [row for rows in pool.map(changed_rows, names()) for row in rows]
    written["digests.json"] = rendered(parts)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare, change nothing")
    parser.add_argument("--only", choices=PARTS, help="one part")
    parser.add_argument("--processes", type=int, choices=range(1, 7), default=3, metavar="1-6")
    options = parser.parse_args()
    different = 0
    for name, data in files(options.only, options.processes).items():
        path = HERE / name
        if path.is_file() and path.read_bytes() == data:
            continue
        different += 1
        print(("differs: " if options.check else "wrote: ") + name)
        if not options.check:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
    return 1 if options.check and different else 0


if __name__ == "__main__":
    sys.exit(main())
