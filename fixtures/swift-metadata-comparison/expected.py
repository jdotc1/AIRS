#!/usr/bin/env python3
"""Write or check digests.json and expected/before-after.json with the reference comparison.

    python3 expected.py            # write them
    python3 expected.py --check    # exit 1 when one is not up to date

digests.json holds, for each pair of the committed metadata documents of this folder and of
fixtures/swift-runtime-metadata, the SHA-256 of the comparison, and for each case of cases.json the
outcome of the pair as given and with its sides exchanged: a SHA-256 or a refusal code. These files
only tie the two implementations to the same bytes. What a comparison has to say is in cases.json and
differences.json.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
METADATA = HERE.parent / "swift-runtime-metadata"


def load_comparison():
    path = HERE.parents[1] / "scripts/swift_metadata_comparison_reference.py"
    spec = importlib.util.spec_from_file_location("swift_metadata_comparison_reference", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def documents() -> dict[str, bytes]:
    """The committed metadata documents; those of the other folder are called metadata/NAME."""
    own = {path.stem: path.read_bytes() for path in sorted((HERE / "documents").glob("*.json"))}
    return own | {"metadata/" + path.stem: path.read_bytes() for path in sorted((METADATA / "expected").glob("*.json"))}


def side(value) -> bytes:
    """One side of a case: a document, or `text` that stands for the bytes themselves."""
    if set(value) == {"text"}:
        return value["text"].encode()
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def outcome(comparison, before: bytes, after: bytes) -> tuple[str, bytes | None]:
    try:
        document = comparison.canonical(comparison.compare(before, after))
    except comparison.Refusal as refusal:
        return refusal.code, None
    return hashlib.sha256(document).hexdigest(), document


def files() -> dict[str, bytes]:
    comparison, inputs = load_comparison(), documents()
    lines = ['{"kind":"airs.swift-metadata-comparison-digests","schemaVersion":1,', '"pairs":{']
    for before in inputs:
        for after in inputs:
            result, document = outcome(comparison, inputs[before], inputs[after])
            lines.append(f"{json.dumps(before + ' ' + after)}:{json.dumps(result)},")
            if (before, after) == ("before", "after"):
                example = document
    lines[-1] = lines[-1][:-1] + "},"
    lines.append('"cases":{')
    for case in json.loads((HERE / "cases.json").read_text())["cases"]:
        before, after = side(case["before"]), side(case["after"])
        both = [outcome(comparison, before, after)[0], outcome(comparison, after, before)[0]]
        lines.append(f"{json.dumps(case['name'])}:{json.dumps(both, separators=(',', ':'))},")
    lines[-1] = lines[-1][:-1] + "}}"
    return {"digests.json": ("\n".join(lines) + "\n").encode(), "expected/before-after.json": example}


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
