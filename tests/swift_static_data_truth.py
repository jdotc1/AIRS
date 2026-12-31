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
is wrong, too. A record with another end than the truth's is wrong, also when
what it holds agrees. Tables of jumps, pointers to async functions and large
string literals are scored only against a truth file that states them (`covers`); elsewhere their
proven records are counted in `elsewhere`. A pointer to a coroutine stands in
the truth under a kind of its own, so one taken for an async function is wrong. An unknown record at any other address is right to be unknown:
`elsewhere` counts those.

Not checked, because the truth does not say it: the ways in which a record is
reached, what a symbolic reference is when the document only gives its kind, and
that a range nobody claims holds nothing of interest.
"""
from __future__ import annotations

import bisect
from collections import Counter
import json
from pathlib import Path
import re
import sys

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "swift-static-data"
TRUTH = FIXTURES / "truth"
EXPECTED = FIXTURES / "expected"
KINDS = ("typeNameReference", "typeNameCell", "captureDescriptor", "boxMetadata", "keyPathPattern",
         "keyPathOnceToken", "keyPathArgumentWitnesses", "genericEnvironment", "typeName", "metadataSource",
         "existentialShape", "nonUniqueExistentialShape", "existentialShapeCache", "objcProtocolReference",
         "conformanceDescriptor", "staticArray", "staticArrayHeader", "staticObjectHeader", "typeLayout",
         "jumpTable", "asyncFunctionPointer", "stringLiteral", "selectorReference", "classReference",
         "protocolReference")
# Kinds whose record is a slot: what it refers to is never reached through another one.
OBJC_REFERENCES = ("selectorReference", "classReference", "protocolReference")
# Kinds that an older truth file does not state.
COVERED = ("jumpTable", "asyncFunctionPointer", "stringLiteral", "selectorReference", "classReference",
           "protocolReference")
# What a truth record, and the third member of one of its references, can say besides targets and counts.
RECORD_FIELDS = ("components", "parameters", "requirements", "addressPoint", "firstCapture", "count", "stride",
                 "element", "flags", "extraInhabitants", "anchor", "shift", "signed", "clamped", "contextSize", "ascii",
                 "selector")
# Fields that a document writes only when true, so one that the truth leaves out must be absent.
FLAGS = ("signed", "clamped", "ascii")
REFERENCE_FIELDS = ("targetKind", "tag", "declined", "role", "form", "width")
# The roles whose word has bit 0 set when it leads to a pointer slot. The truth keeps the bit, and bit 1,
# which a `requirementProtocol` sets for an Objective-C protocol (`tag` 2, or 3 through a slot).
INDIRECTABLE = ("fieldOffset", "propertyDescriptor", "requirementProtocol", "protocol", "retroactiveContext",
                "witnessRequirement", "globalActorConformance")
ANSWERS = ("right", "wrong", "unknown", "unreached")


def image_names() -> list[str]:
    return sorted(path.stem for path in TRUTH.glob("*.json"))


def load_truth(name: str) -> dict:
    return json.loads((TRUTH / f"{name}.json").read_text())


def wanted(truth: dict) -> dict[int, dict]:
    """The records of the truth that the model recognizes, by address."""
    symbols = sorted((int(symbol["address"], 16), symbol["section"]) for symbol in truth["symbols"] if "section" in symbol)
    found = {}
    sources = set()
    for entry in truth["records"]:
        if entry["kind"] == "captureDescriptor":
            targets = dict(entry["references"])
            sources |= {targets[offset] for offset in source_offsets(entry) if offset in targets}
    for entry in [*truth["records"], *metaclass_slots(truth)]:
        kind = entry["kind"]
        if kind == "typeName" and entry["address"] in sources:
            kind = "metadataSource"
        kind = {"keyPathOnce": "keyPathOnceToken"}.get(kind, kind)
        if kind not in KINDS:
            continue
        address = int(entry["address"], 16)
        # With -Osize a record can stand inside a symbol for several merged ones.
        index = bisect.bisect_right(symbols, address, key=lambda item: item[0]) - 1
        # The symbols are those of the data: what lies before them is a table in the code.
        # A string literal has no symbol of the data, so the truth says its section.
        section = entry.get("section") or (symbols[index][1] if index >= 0 else "__TEXT,__text")
        found[address] = {"kind": kind, "end": address + entry["size"] + (kind == "stringLiteral"), "section": section,
                          "references": {offset: target for offset, target, *_ in entry["references"]},
                          "details": {offset: more[0] for offset, _, *more in entry["references"] if more},
                          # `size` of a truth record is its length; a type layout states a size of its own.
                          "notReachedBy": entry.get("notReachedBy"),
                          "stubs": entry.get("stubs", False), "stubCalls": entry.get("stubCalls"),
                          "fields": {**({"size": entry["size"]} if kind == "stringLiteral" else {}),
                                     **{key: entry[key] for key in RECORD_FIELDS if key in entry},
                                     **({"size": entry["layoutSize"]} if "layoutSize" in entry else {})},
                          "lookup": entry.get("reference"), "counts": entry.get("counts")}
    return found


def metaclass_slots(truth: dict) -> list[dict]:
    """The slots of `otherSlots` that the contract proves: a superclass slot that leads to a metaclass of the image."""
    targets = dict(truth["slots"])
    return [{"address": item["address"], "kind": "classReference", "size": 8, "section": item["section"],
             "references": [[0, targets[item["address"]], {"role": "metaclass"}]]}
            for item in truth.get("otherSlots", ())
            if item["section"].endswith(",__objc_superrefs") and item["symbol"].startswith("_OBJC_METACLASS_$_")]


def source_offsets(entry: dict) -> list[int]:
    """Offsets of the metadata sources of a capture descriptor, from its counts."""
    captures, sources, _ = entry["counts"]
    return [12 + 4 * captures + 8 * index + 4 for index in range(sources)]


def target_of(item: dict) -> str:
    """Where the word of a reference leads, as the truth writes it: with the tag, and a symbol with its underscore."""
    if item.get("indirect") and item["role"] in INDIRECTABLE:
        return hex(int(item["slot"], 16) + 1 + (item.get("tag", 0) & 2))
    if item.get("tag"):
        return hex(int(item["address"], 16) + item["tag"])
    if item["form"] == "bind":
        return "_" + item["symbol"]
    return item.get("slot") or item.get("address") or item.get("symbol")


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
    for key, value in want["fields"].items():
        if record.get(key) != value:
            found.append(f"{key} is {record.get(key)}, not {value}")
    if want["kind"] in ("jumpTable", "stringLiteral"):
        found += [f"{key} is {record[key]}, and the truth does not say so" for key in FLAGS
                  if key in record and key not in want["fields"]]
    for offset, detail in want["details"].items():
        item = references.get(offset, {})
        found += [f"{key} of the reference at {offset} is {item.get(key)}, not {detail[key]}"
                  for key in REFERENCE_FIELDS if key in detail and item.get(key) != detail[key]]
    slots = {**slots, **{hex(int(slot, 16) + bits): f"{target} with bits {bits}"
                         for slot, target in slots.items() for bits in (1, 3)}}
    given = {offset: target_of(item) for offset, item in references.items()}
    if {k: slots.get(v, v) for k, v in given.items()} != {k: slots.get(v, v) for k, v in want["references"].items()}:
        found.append(f"references are {given}, not {want['references']}")
    for offset, item in references.items():
        if item.get("role") in ("protocolSlot", "witnessTable") or want["kind"] in OBJC_REFERENCES:
            continue  # its target is the slot itself; the first word of a witness table, a class or a protocol is one, too
        if "slot" in item and "_" + item.get("symbol", "") != slots.get(item["slot"]) != item.get("address"):
            found.append(f"the slot {item['slot']} of the reference at {offset} leads to {slots.get(item['slot'])}")
        if ("slot" in item) != (want["references"].get(offset) in slots):
            found.append(f"the reference at {offset} is {'' if 'slot' in item else 'not '}through a slot")
    return found


def stub_calls(record: dict) -> list[str]:
    """The calls through selector stubs that a record lists."""
    return sorted(use["from"] for use in record.get("uses", ()) if use["by"] == "selectorStub")


def stub_differences(record: dict, want: dict) -> list[str]:
    """A slot that the truth marks `stubs` has the use `selectorStub`, from the truth's `stubCalls` where it lists
    them, and no other slot has it. It is compared whether or not the record is proven."""
    calls = stub_calls(record)
    if bool(calls) != want["stubs"]:
        return [f"the use selectorStub is {'missing' if want['stubs'] else 'there, and no stub loads from the slot'}"]
    if want["stubCalls"] is not None and calls != sorted(want["stubCalls"]):
        return [f"the calls through selector stubs are {calls}, not {sorted(want['stubCalls'])}"]
    return []


def score(document: dict, truth: dict) -> dict:
    """Counts of answers for each kind, what is wrong, and where the unknown records are."""
    want = wanted(truth)
    symbols = {int(symbol["address"], 16): symbol for symbol in truth["symbols"]}
    # A record can begin with a pointer slot. A reference to it is not one through that slot.
    slots = {slot: target for slot, target in truth["slots"] if int(slot, 16) not in want}
    references: dict[str, dict[int, dict]] = {}
    for item in document["references"]:
        references.setdefault(item["record"], {})[item["offset"]] = item
    counts = {kind: Counter() for kind in KINDS}
    wrong, elsewhere, not_reached = [], Counter(), Counter()
    seen = set()
    stubs = Counter()
    for record in document["records"]:
        address = int(record["address"], 16)
        entry = want.get(address)
        if entry is not None and entry["stubs"] or stub_calls(record) and "selectorReference" in truth.get("covers", ()):
            found = stub_differences(record, entry) if entry else ["a use selectorStub, and the truth has no such slot"]
            stubs["wrong" if found else "right"] += 1
            stubs["calls"] += 0 if found else len(stub_calls(record))
            wrong += [f"{record['address']}: {text}" for text in found]
        if record["state"] == "unknown":
            if entry is None:
                symbol = symbols.get(address)
                elsewhere[symbol["kind"] if symbol else "inside another symbol"] += 1
            else:
                counts[entry["kind"]]["unknown"] += 1
                seen.add(address)
            continue
        if entry is None and record["kind"] in COVERED and record["kind"] not in truth.get("covers", ()) \
                and address not in {int(item["address"], 16) for item in truth["records"]}:
            elsewhere[f"{record['kind']} without truth"] += 1
            continue
        found = differences(record, references.get(record["address"], {}), entry, slots) if entry else ["the truth has no such record"]
        kind = entry["kind"] if entry else record["kind"]
        counts.setdefault(kind, Counter())["wrong" if found else "right"] += 1
        wrong += [f"{record['address']} {record['kind']}: {text}" for text in found]
        seen.add(address)
    for address, entry in want.items():
        if address not in seen:
            counts[entry["kind"]]["unreached"] += 1
            if entry["stubs"]:
                stubs["wrong"] += 1
                wrong.append(f"{hex(address)}: a selector stub loads from the slot, and it has no record")
            if entry["kind"] == "stringLiteral":
                not_reached[entry["notReachedBy"] or "other"] += 1
    return {"counts": counts, "wrong": wrong, "elsewhere": elsewhere, "notReached": not_reached, "stubs": stubs}


def setting_of(name: str) -> str:
    return next(title for title, end in SETTINGS if (OLDER if OLDER in name else name).endswith(end))


def table(names: list[str]) -> str:
    """The table of the fixtures' README: right, wrong, unknown and unreached records of each kind."""
    sums: dict[str, dict[str, Counter]] = {}
    for name in names:
        counts = score(json.loads((EXPECTED / f"{name}.json").read_text()), load_truth(name))["counts"]
        for kind, answers in counts.items():
            sums.setdefault(kind, {}).setdefault(setting_of(name), Counter()).update(answers)
    titles = [title for title, _ in SETTINGS]
    lines = ["| Kind | " + " | ".join(f"`{title}`" for title in titles) + " |", "| --- |" + " ---: |" * len(titles)]
    for kind, by in sums.items():
        cells = [" / ".join(str(by[title][answer]) for answer in ANSWERS) if sum(by.get(title, Counter()).values()) else ""
                 for title in titles]
        if any(cells):
            lines.append(f"| `{kind}` | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


# What stands at an unknown address, by the end of the compiler's name for it, where the kind of the symbol
# does not say it.
NAMED = (
    (re.compile(r"Tu\)?$"), "async function pointer"),
    (re.compile(r"Twc\)?$"), "coroutine function pointer"),
    (re.compile(r"Tv\d*_r$"), "static array object"),
    (re.compile(r"Tv\d*_$"), "static object"),
    (re.compile(r"TL$"), "protocol requirements base"),
    (re.compile(r"QOMQ$"), "opaque type descriptor"),
    (re.compile(r"^l_type_layout_"), "layout string"),
    (re.compile(r"^l?_?lJTI|^lJTI"), "jump table"),
    (re.compile(r"-byte-literal$"), "vector literal"),
    (re.compile(r"^l_\.str\."), "string literal"),
    (re.compile(r"McMK$"), "private data of a generic witness table"),
    (re.compile(r"^_associated conformance "), "name of an associated conformance"),
    (re.compile(r"^_OBJC_(META)?CLASS_\$_"), "Objective-C class"),
    (re.compile(r"^__OBJC_PROTOCOL_\$_"), "Objective-C protocol"),
    (re.compile(r"vpZ?(\.\d+)?$"), "global variable"),
    (re.compile(r"_Wz$"), "once token of a global variable"),
    (re.compile(r"^__MergedGlobals\.\d+$"), "merged globals"),
    (re.compile(r"^__swift_coro_\w+_allocator$"), "coroutine allocator"),
)
OLDER = "-macos11"  # any setting, for a system whose images state their pointers as opcodes
SETTINGS = (("-Onone", "-onone"), ("-O", "-o"), ("-Osize", "-osize"), ("-O, arm64e", "-arm64e"),
            ("-O, library evolution", "-library"), ("-O, macOS 14", "-macos14"), ("macOS 11", OLDER))


def standing(address: int, section: str, symbols: list[tuple[int, dict]]) -> str:
    """What the compiler put at an address, and whether the address lies inside it."""
    index = bisect.bisect_right(symbols, address, key=lambda item: item[0])
    start = symbols[index - 1][0]
    same = [symbol for at, symbol in symbols[max(0, index - 8):index] if at == start]
    if all(symbol["section"] != section for symbol in same):
        # The truth names no symbol of the libraries that the linker adds for an older system.
        return "data of a linked library"
    names = {name for symbol in same for form, name in NAMED if form.search(symbol["symbol"])}
    kinds = names or {symbol["kind"] for symbol in same} - {"other", "other swift symbol"}
    if not kinds and any(symbol["symbol"] == "__MergedGlobals" for symbol in same):
        kinds = {"merged globals"}  # one without a number
    if len(kinds) != 1:
        raise ValueError(f"{address:#x}: {[symbol['symbol'] for symbol in same]}")
    return kinds.pop() + (", inside" if address != start else "")


def unknown_table(names: list[str]) -> str:
    """The rows that are unknown, by what the compiler put there, for each setting."""
    found: dict[str, Counter] = {}
    for name in names:
        document = json.loads((EXPECTED / f"{name}.json").read_text())
        symbols = sorted(((int(symbol["address"], 16), symbol) for symbol in load_truth(name)["symbols"]),
                         key=lambda item: item[0])
        setting = setting_of(name)
        for record in document["records"]:
            if record["state"] == "unknown":
                # The truth names no symbol in __cstring: an unknown row there is a string that fails §5.15.
                what = "string that is no literal" if record["section"] == "__TEXT,__cstring" else \
                    standing(int(record["address"], 16), record["section"], symbols)
                found.setdefault(what, Counter())[setting] += 1
    # The column of an older target stands only where such an image is among the named ones.
    titles = [title for title, end in SETTINGS
              if end not in ("-macos14", OLDER) or any(setting_of(name) == title for name in names)]
    lines = ["| What stands there | " + " | ".join(f"`{title}`" for title in titles) + " |",
             "| --- |" + " ---: |" * len(titles)]
    for kind, counts in sorted(found.items(), key=lambda item: (-sum(item[1].values()), item[0])):
        lines.append(f"| {kind} | " + " | ".join(str(counts[title]) for title in titles) + " |")
    lines.append("| all | " + " | ".join(str(sum(counts[title] for counts in found.values())) for title in titles) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    chosen = sys.argv[1:] or image_names()
    for chosen_name in [name for name in chosen if not (EXPECTED / f"{name}.json").exists()]:
        print(chosen_name, "has no expected document")
        chosen.remove(chosen_name)
    print(table(chosen), end="")
    print(unknown_table(chosen), end="")
    for chosen_name in chosen:
        result = score(json.loads((EXPECTED / f"{chosen_name}.json").read_text()), load_truth(chosen_name))
        for text in result["wrong"]:
            print(chosen_name, text)
        if result["stubs"]:
            print(chosen_name, "slots of selector stubs:", dict(result["stubs"]))
        if result["notReached"]:
            print(chosen_name, "string literals not reached:", dict(result["notReached"].most_common()))
        print(chosen_name, "unknown elsewhere:", dict(result["elsewhere"].most_common()))
