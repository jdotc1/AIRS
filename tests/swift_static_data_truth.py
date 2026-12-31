"""Score a Swift static data document against the compiler's truth for one owned image.

The contract is docs/swift/SWIFT_STATIC_DATA_CONTRACT.md. The truth is
fixtures/swift-static-data/truth/NAME.json, which truth.py beside those files
writes from the compiler IR and the linker map of the unstripped twin. No image
bytes are read, no reader is imported and Xcode is not needed.

    python3 tests/swift_static_data_truth.py [NAME ...]    the table of the committed documents

Each record of the truth whose kind the model recognizes gets one answer:

- right: a proven record with the same start, end, kind, section and references;
- wrong: a proven record that differs in one of them;
- unknown: an unknown record at that address;
- unreached: no record at all, so the bytes are in an unclaimed range.

A proven record that starts where the truth has no record of a recognized kind
is wrong, too. An unknown record at any other address is right to be unknown:
`elsewhere` counts those.

Not checked, because the truth does not say it: the ways in which a record is
reached, what a symbolic reference is when the document only gives its kind, and
that a range nobody claims holds nothing of interest.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "swift-static-data"
TRUTH = FIXTURES / "truth"
EXPECTED = FIXTURES / "expected"
KINDS = ("typeNameReference", "typeNameCell", "captureDescriptor", "typeName", "metadataSource")
ANSWERS = ("right", "wrong", "unknown", "unreached")


def image_names() -> list[str]:
    return sorted(path.stem for path in TRUTH.glob("*.json"))


def load_truth(name: str) -> dict:
    return json.loads((TRUTH / f"{name}.json").read_text())


def wanted(truth: dict) -> dict[int, dict]:
    """The records of the truth that the model recognizes, by address."""
    sections = {symbol["address"]: symbol.get("section") for symbol in truth["symbols"]}
    found = {}
    sources = set()
    for entry in truth["records"]:
        if entry["kind"] == "captureDescriptor":
            targets = dict(entry["references"])
            sources |= {targets[offset] for offset in source_offsets(entry) if offset in targets}
    for entry in truth["records"]:
        kind = entry["kind"]
        if kind == "typeName" and entry["address"] in sources:
            kind = "metadataSource"
        if kind not in KINDS:
            continue
        address = int(entry["address"], 16)
        found[address] = {"kind": kind, "end": address + entry["size"], "section": sections[entry["address"]],
                          "references": {offset: target for offset, target in entry["references"]},
                          "lookup": entry.get("reference"), "counts": entry.get("counts")}
    return found


def source_offsets(entry: dict) -> list[int]:
    """Offsets of the metadata sources of a capture descriptor, from its counts."""
    captures, sources, _ = entry["counts"]
    return [12 + 4 * captures + 8 * index + 4 for index in range(sources)]


def differences(record: dict, references: dict[int, dict], want: dict, slots: dict[str, str]) -> list[str]:
    """`slots` says what each pointer slot leads to. The linker can use another slot of the same symbol than
    the one the compiler wrote, so a reference through a slot is compared by what the slot leads to."""
    found = []
    for key, value in (("kind", want["kind"]), ("end", hex(want["end"])), ("section", want["section"]),
                       ("lookup", want["lookup"])):
        if record.get(key) != value:
            found.append(f"{key} is {record.get(key)}, not {value}")
    if want["counts"] and [record.get(key, 0) for key in ("captures", "sources", "bindings")] != want["counts"]:
        found.append(f"the counts are not {want['counts']}")
    given = {offset: item.get("slot") or item.get("address") or item.get("symbol") for offset, item in references.items()}
    if {k: slots.get(v, v) for k, v in given.items()} != {k: slots.get(v, v) for k, v in want["references"].items()}:
        found.append(f"references are {given}, not {want['references']}")
    for offset, item in references.items():
        if "slot" in item and "_" + item.get("symbol", "") != slots.get(item["slot"]) != item.get("address"):
            found.append(f"the slot {item['slot']} of the reference at {offset} leads to {slots.get(item['slot'])}")
        if ("slot" in item) != (want["references"].get(offset) in slots):
            found.append(f"the reference at {offset} is {'' if 'slot' in item else 'not '}through a slot")
    return found


def score(document: dict, truth: dict) -> dict:
    """Counts of answers for each kind, what is wrong, and where the unknown records are."""
    want = wanted(truth)
    symbols = {int(symbol["address"], 16): symbol for symbol in truth["symbols"]}
    slots = dict(truth["slots"])
    references: dict[str, dict[int, dict]] = {}
    for item in document["references"]:
        references.setdefault(item["record"], {})[item["offset"]] = item
    counts = {kind: Counter() for kind in KINDS}
    wrong, elsewhere = [], Counter()
    seen = set()
    for record in document["records"]:
        address = int(record["address"], 16)
        entry = want.get(address)
        if record["state"] == "unknown":
            if entry is None:
                symbol = symbols.get(address)
                elsewhere[symbol["kind"] if symbol else "inside another symbol"] += 1
            else:
                counts[entry["kind"]]["unknown"] += 1
                seen.add(address)
            continue
        found = differences(record, references.get(record["address"], {}), entry, slots) if entry else ["the truth has no such record"]
        kind = entry["kind"] if entry else record["kind"]
        counts.setdefault(kind, Counter())["wrong" if found else "right"] += 1
        wrong += [f"{record['address']} {record['kind']}: {text}" for text in found]
        seen.add(address)
    for address, entry in want.items():
        if address not in seen:
            counts[entry["kind"]]["unreached"] += 1
    return {"counts": counts, "wrong": wrong, "elsewhere": elsewhere}


def table(names: list[str]) -> str:
    """The table of the fixtures' README."""
    lines = ["| Image | Kind | Right | Wrong | Unknown | Unreached |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for name in names:
        counts = score(json.loads((EXPECTED / f"{name}.json").read_text()), load_truth(name))["counts"]
        for kind, answers in counts.items():
            if answers:
                lines.append(f"| `{name}` | `{kind}` | " + " | ".join(str(answers[answer]) for answer in ANSWERS) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    chosen = sys.argv[1:] or image_names()
    print(table(chosen), end="")
    for chosen_name in chosen:
        result = score(json.loads((EXPECTED / f"{chosen_name}.json").read_text()), load_truth(chosen_name))
        for text in result["wrong"]:
            print(chosen_name, text)
        print(chosen_name, "unknown elsewhere:", dict(result["elsewhere"].most_common()))
