#!/usr/bin/env python3
"""Match the truth of a twin with opcode fixups to that of the chained build of the same source, row by row.

A table slot is matched by the table's symbol, its kind and the offset of the slot; a call by its function and
its place among the calls of that function. Addresses are not compared: the two builds lay out the image
differently. Reads the truth documents only, and prints what differs.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
SLOTS, CALLS = "swift-dispatch-slots", "swift-slot-calls"
ADDRESS = re.compile(r"^0x[0-9a-f]+$")


def pairs(folder: str) -> list[tuple[str, str]]:
    """(twin, chained build) for each image with opcodes that has one."""
    names = {path.stem for path in (FIXTURES / folder / "truth").glob("*.json")}
    found = []
    for name in sorted(names):
        if name.endswith("-opcodes"):
            found.append((name, name.removesuffix("-opcodes")))
        elif name.endswith("-macos11"):
            base = name.removesuffix("-macos11")
            found.append((name, base if base in names else f"{base}-o"))
    return [(twin, base) for twin, base in found if base in names]


def bare(value):
    """The value without the addresses in it."""
    if isinstance(value, str):
        return "@" if ADDRESS.match(value) else value
    if isinstance(value, list):
        return [bare(item) for item in value]
    if isinstance(value, dict):
        # The truth lists targets in the order of their addresses, which is that of the layout.
        value = {key: sorted(item, key=lambda target: str(target[1:])) if key == "targets" else item
                 for key, item in value.items()}
        return {key: bare(item) for key, item in value.items() if key not in ("address", "start", "line", "tiedBy")}
    return value


def table_rows(document: dict) -> dict:
    rows = {}
    for table in document["tables"]:
        head = (table["symbol"], table["kind"])
        for slot in table["slots"]:
            rows[(*head, "slot", slot[0])] = bare([slot[2], slot[3]])
        for role in ("methods", "overrides"):
            for row in table.get(role, []):
                rows[(*head, role, row.get("offset", row.get("index")))] = bare(
                    {key: value for key, value in row.items() if key not in ("method", "implementationAddress")})
    return rows


def call_rows(document: dict) -> dict:
    rows, place = {}, Counter()
    for record in sorted(document["records"], key=lambda item: int(item["address"], 16)):
        key = record["function"]
        rows[(key, place[key])] = bare(record)
        place[key] += 1
    for gap in document["gaps"]:
        rows[(gap["function"], f"gap {place[gap['function']]}")] = gap["reason"]
        place[gap["function"]] += 1
    for switch in document.get("openSwitches", []):
        key = switch["function"]
        rows[(key, f"open switch {place[key]}")] = [switch["count"], switch["width"], len(switch["cases"])]
        place[key] += 1
    return rows


def compare(folder: str, twin: str, base: str) -> None:
    load = lambda name: json.loads((FIXTURES / folder / "truth" / f"{name}.json").read_text())
    rows = table_rows if folder == SLOTS else call_rows
    new, old = rows(load(twin)), rows(load(base))
    shared = new.keys() & old.keys()
    differ = sorted((key for key in shared if new[key] != old[key]), key=str)
    missing, added = sorted(old.keys() - new.keys(), key=str), sorted(new.keys() - old.keys(), key=str)
    print(f"{folder} {twin} against {base}: {len(shared) - len(differ)} same, {len(differ)} differ, "
          f"{len(missing)} only chained, {len(added)} only twin")
    if "--list" not in sys.argv:
        return
    for key in differ:
        a, b = old[key], new[key]
        if isinstance(a, dict) and isinstance(b, dict):
            a, b = ({k: side.get(k) for k in set(a) | set(b) if a.get(k) != b.get(k)} for side in (a, b))
        print("  differs", key, "chained", str(a)[:160], "twin", str(b)[:160])
    for label, keys in (("only chained", missing), ("only twin", added)):
        by = defaultdict(int)
        for key in keys:
            by[key[0]] += 1
        for name, count in sorted(by.items()):
            print(f"  {label} {count:3} rows of {name}")


def main() -> int:
    for folder in (SLOTS, CALLS):
        for twin, base in pairs(folder):
            compare(folder, twin, base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
