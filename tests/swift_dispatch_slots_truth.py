"""Score a Swift dispatch slots document against the compiler's truth for one owned image.

The contract is docs/swift/SWIFT_DISPATCH_SLOTS_CONTRACT.md. The truth is
fixtures/swift-dispatch-slots/truth/NAME.json, which truth.py beside those files
writes from the compiler IR and the linker map of the unstripped twin. No image
bytes are read, no reader is imported and Xcode is not needed.

    python3 tests/swift_dispatch_slots_truth.py [NAME ...]    the table of the committed documents

For each kind of table of the document:

- right: a proven slot whose offset, content and keys the truth confirms;
- wrong: a proven slot that it does not confirm, an unknown slot whose content
  differs from the truth's, a word of a proven extent without exactly one slot,
  or a proven table whose extent, type or presence the truth does not confirm;
- unknown: any other unknown slot, and every word of an unknown table;
- not found: a table of the truth that the document does not list.

The keys of the types (metadata and value witness tables) are checked, too, and
a difference is listed as wrong. Not checked, because the truth does not say it:
`chain`, `outside`, `provisional`, `dynamic` and `from`.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "swift-dispatch-slots"
TRUTH = FIXTURES / "truth"
EXPECTED = FIXTURES / "expected"
KINDS = ("class", "runtimeClass", "protocolWitness", "runtimeWitness", "valueWitness")
ANSWERS = ("right", "wrong", "unknown", "missing")
SETTINGS = (("-Onone, macOS 11", "-onone-macos11"), ("-O, macOS 11", "-o-macos11"),
            ("-Osize, macOS 11", "-osize-macos11"), ("-O, opcodes", "-o-opcodes"), ("-Onone", "-onone"), ("-O", "-o"), ("-Osize", "-osize"), ("-O, arm64e", "-arm64e"),
            ("-O, library evolution", "-library"))
METHOD_KINDS = ("method", "init", "getter", "setter", "modifyCoroutine", "readCoroutine")
REQUIREMENT_KINDS = ("baseProtocol", "method", "init", "getter", "setter", "readCoroutine",
                     "modifyCoroutine", "associatedType", "associatedConformance")
FIXED_ROLES = {-24: "layoutString", -16: "destroy", -8: "valueWitnessTable", 0: "isa", 8: "superclass",
               16: "cache", 24: "cache", 32: "data", 40: "flagsAndInstanceAddressPoint",
               48: "instanceSizeAndAlignMask", 56: "classSizeAndAddressPoint", 64: "descriptor",
               72: "ivarDestroyer"}
OPERATIONS = {0: "initializeBufferWithCopyOfBuffer", 8: "destroy", 16: "initializeWithCopy",
              24: "assignWithCopy", 32: "initializeWithTake", 40: "assignWithTake",
              48: "getEnumTagSinglePayload", 56: "storeEnumTagSinglePayload", 64: "size", 72: "stride",
              80: "flagsAndExtraInhabitantCount", 88: "getEnumTag", 96: "destructiveProjectEnumData",
              104: "destructiveInjectEnumTag"}
# The keys of a slot that say what stands there and what it is for. The rest are addresses of the row.
COMPARED = ("content", "function", "asyncRecord", "contextSize", "symbol", "target", "value", "empty",
            "witnessTable", "typeName", "accessor", "role", "instance", "async", "calleeAllocated",
            "declaring", "declaration", "index", "implementing", "declarationSymbol")


def image_names() -> list[str]:
    return sorted(path.stem for path in TRUTH.glob("*.json"))


def load_truth(name: str) -> dict:
    return json.loads((TRUTH / f"{name}.json").read_text())


class Truth:
    def __init__(self, truth: dict) -> None:
        self.tables = truth["tables"]
        self.code = [(int(start, 16), int(end, 16)) for start, end in truth["code"]]
        self.records = {record: (function, size) for record, function, size in truth["asyncRecords"]}
        self.accessors = dict(truth["associatedConformances"])
        self.symbols = {symbol["symbol"]: symbol["address"] for symbol in truth["symbols"]}
        self.protocols = sorted(int(s["address"], 16) for s in truth["symbols"] if s["kind"] == "protocol descriptor")

    def plain(self, target, description: str) -> dict:
        """§6, of a word as the truth writes it."""
        if target is None:
            number = int(description.split()[1]) if description.startswith("integer") else 0
            return {"content": "integer", "value": number} if number else {"content": "null", "empty": True}
        if not target.startswith("0x"):
            return {"content": "import", "symbol": target}
        if any(start <= int(target, 16) < end for start, end in self.code):
            return {"content": "function", "function": target}
        return {"content": "local", "target": target}

    def entry(self, target, description: str, asynchronous: bool) -> dict:
        """§6, of a word in the role of a function."""
        if asynchronous and target in self.records:
            function, size = self.records[target]
            return {"content": "function", "function": function, "asyncRecord": target, "contextSize": size}
        return self.plain(target, description)

    def declaring(self, symbol: str) -> str | None:
        return self.symbols.get(symbol)

    def method(self, row: dict) -> dict:
        number, flags = row["flags"] & 15, row["flags"]
        coroutine = number >= 4
        keys = {"role": METHOD_KINDS[number], "instance": bool(flags & 0x10),
                "async": not coroutine and bool(flags & 0x40),
                "calleeAllocated": coroutine and bool(flags & 0x40),
                "declaring": self.declaring(row["declaredBy"]), "declaration": row["method"], "index": row["index"]}
        if row["implementedBy"] != row["declaredBy"]:
            keys["implementing"] = self.declaring(row["implementedBy"])
        return keys

    def class_table(self, table: dict) -> dict[int, dict]:
        words = {offset: (target, description) for offset, target, _, description in table["slots"]}
        methods = {row["offset"]: row for row in table["methods"]}
        fields = {}
        for descriptor, count, vector in table["fieldVectors"]:
            for index in range(count if vector else 0):
                fields[8 * (vector + index)] = {"role": "fieldOffset", "declaring": descriptor, "index": index}
        arguments = {}
        for descriptor, count, base in table["genericVectors"]:
            for index in range(count):
                arguments[8 * (base + index)] = {"role": "genericArgument", "declaring": descriptor, "index": index}
        fields = {**arguments, **fields}
        found = {}
        for offset, (target, description) in words.items():
            row = None if offset in FIXED_ROLES else methods.get(offset)
            if row:
                keys = self.method(row)
                found[offset] = {**keys, **self.entry(target, description, keys["async"])}
            else:
                keys = {"role": FIXED_ROLES[offset]} if offset in FIXED_ROLES else fields.get(offset, {})
                found[offset] = {**keys, **self.plain(target, description)}
        return found

    def runtime_class(self, table: dict) -> dict[int, dict]:
        found = {}
        for row in table["methods"]:
            keys = self.method(row)
            address = row["implementationAddress"]
            held = ({"content": "null", "empty": True} if address is None
                    else self.entry(address, "", keys["async"]))
            if address is not None and held["content"] == "local":
                held = {"content": "function", "function": address}  # code outside __text
            found[row["offset"]] = {**keys, **held}
        return found

    def witness_table(self, table: dict) -> dict[int, dict]:
        words = {offset: (target, description) for offset, target, _, description in table["slots"]}
        found = {0: {"role": "conformanceDescriptor", **self.plain(*words[0])}}
        for index, (address, flags) in enumerate(table["requirements"]):
            offset = 8 * (index + 1)
            if offset not in words:
                continue
            target, description = words[offset]
            number = flags & 15
            role = REQUIREMENT_KINDS[number]
            keys = {"role": role, "instance": bool(flags & 0x10), "async": 1 <= number <= 4 and bool(flags & 0x20),
                    "calleeAllocated": number in (5, 6) and bool(flags & 0x20),
                    "declaring": hex(max(p for p in self.protocols if p < int(address, 16))),
                    "declaration": address, "index": index}
            if 1 <= number <= 6:
                held = self.entry(target, description, keys["async"])
            else:
                held = self.plain(target, description)
                if held["content"] in ("function", "local"):
                    held = {"content": "local", "target": target}
                    if role == "baseProtocol":
                        held["witnessTable"] = target
                    else:
                        name = hex(int(target, 16) - 1)
                        held["typeName"] = name
                        if role == "associatedConformance":
                            held["accessor"] = self.accessors.get(name)
            found[offset] = {**keys, **held}
        return found

    def value_witness(self, table: dict) -> dict[int, dict]:
        words = {offset: (target, description) for offset, target, _, description in table["slots"]}
        if 80 in words and 84 in words:
            low, high = (int(words.pop(at)[1].split()[1]) & 0xFFFFFFFF for at in (80, 84))
            words[80] = (None, f"integer {high << 32 | low}")
        return {offset: {"role": OPERATIONS[offset], **self.plain(*word)} for offset, word in words.items()}

    def runtime_witness(self, table: dict) -> dict[int, dict]:
        """By the position of the requirement word in the conformance descriptor."""
        words = {offset: (target, symbol) for offset, target, symbol, _ in table["slots"]}
        found = {}
        for offset, (target, symbol) in words.items():
            name = symbol.split("+")[0].removeprefix("_got.").removeprefix("_")
            if not name.endswith("Tq") or offset + 4 not in words:
                continue
            implementation = words[offset + 4][0]
            held = self.entry(implementation, "", True)
            if symbol.startswith("_got."):
                held["declarationSymbol"] = name
            found[offset] = held
        return found

    def expected(self) -> dict:
        """{(kind, address): (table of the truth, {offset: slot})}"""
        found = {}
        for table in self.tables:
            kind = table["kind"]
            if kind == "classMetadata":
                found["class", table["addressPoint"]] = table, self.class_table(table)
            elif kind == "genericClassMethods":
                found["runtimeClass", table["address"]] = table, self.runtime_class(table)
            elif kind in ("witnessTable", "witnessTablePattern"):
                found["protocolWitness", table["address"]] = table, self.witness_table(table)
            elif kind == "valueWitnessTable":
                found["valueWitness", table["address"]] = table, self.value_witness(table)
            elif kind == "conformanceWithoutStaticTable":
                slots = self.runtime_witness(table)
                if slots:
                    found["runtimeWitness", table["address"]] = table, slots
        return found


def extent(kind: str, table: dict, truth: dict) -> list[str]:
    """What of a proven table's own keys the truth does not confirm."""
    wanted = {}
    if kind == "class":
        start = int(truth["address"], 16)
        wanted = {"start": hex(start), "end": hex(start + truth["size"]), "type": truth["descriptor"]}
    elif kind == "runtimeClass":
        wanted = {"type": truth["descriptor"]}
    elif kind == "protocolWitness":
        wanted = {"end": hex(int(truth["address"], 16) + truth["size"]), "conformance": truth["descriptor"]}
    elif kind == "valueWitness":
        wanted = {"end": hex(int(truth["address"], 16) + (truth["size"] + 7) // 8 * 8)}
    return [f"{key} is {table.get(key)}, not {value}" for key, value in wanted.items() if table.get(key) != value]


def differences(slot: dict, want: dict) -> list[str]:
    found = []
    for key in COMPARED:
        given, wanted = slot.get(key), want.get(key)
        wanted = None if wanted is False else wanted
        if given != wanted:
            found.append(f"{key} is {given}, not {wanted}")
    return found


def type_differences(document: dict, truth: dict) -> list[str]:
    points: dict[str, set] = {}
    witnesses: dict[str, tuple] = {}
    for table in truth["tables"]:
        if table["kind"] in ("classMetadata", "valueMetadata"):
            points.setdefault(table["descriptor"], set()).add(table["addressPoint"])
        if table["kind"] in ("valueMetadata", "genericMetadataPattern"):
            offset = -8 if table["kind"] == "valueMetadata" else 12
            for at, target, symbol, _ in table["slots"]:
                if at == offset and symbol and symbol.split("+")[0].endswith("WV"):
                    # A pointer slot of the image, which arm64e names another way.
                    if symbol.startswith(("_got.", "slot for ")):
                        name = symbol.split("+")[0].removeprefix("_got.").removeprefix("slot for _")
                        key = ("valueWitnessSymbol", name)
                    elif target.startswith("0x"):
                        key = ("valueWitnessTable", target)
                    else:
                        key = ("valueWitnessSymbol", target)
                    witnesses[table["descriptor"]] = key
    found = []
    for entry in document["types"]:
        address = entry["address"]
        if not set(entry.get("metadata", ())) <= points.get(address, set()):
            found.append(f"type {address}: metadata {entry['metadata']} is not {sorted(points.get(address, ()))}")
        for key in ("valueWitnessTable", "valueWitnessSymbol"):
            if key in entry and witnesses.get(address) != (key, entry[key]):
                found.append(f"type {address}: {key} is {entry[key]}, not {witnesses.get(address)}")
    return found


def score(document: dict, truth: dict) -> dict:
    """Counts of answers for each kind of table and what is wrong."""
    expected = Truth(truth).expected()
    counts = {kind: Counter() for kind in KINDS}
    wrong = type_differences(document, truth)
    slots: dict[tuple, list] = {}
    for slot in document["slots"]:
        slots.setdefault((slot["tableKind"], slot["table"]), []).append(slot)

    def mistake(kind: str, text: str) -> None:
        counts[kind]["wrong"] += 1
        wrong.append(f"{kind} {text}")

    listed = set()
    for table in document["tables"]:
        kind, address = table["kind"], table["address"]
        # An unknown class without metadata is listed at its descriptor.
        entry = expected.get((kind, address))
        own = slots.pop((kind, address), [])
        if table["state"] != "proven":
            if entry is None and kind == "class":
                for key, (record, _) in expected.items():
                    if key[0] == "class" and record["descriptor"] == address:
                        entry, address = expected[key], key[1]
            if entry:
                listed.add((kind, address))
                counts[kind]["unknown"] += len(entry[1])
            continue
        if entry is None:
            mistake(kind, f"{address}: the truth has no such table")
            counts[kind]["wrong"] += len(own)
            continue
        listed.add((kind, address))
        record, want = entry
        for text in extent(kind, table, record):
            mistake(kind, f"{address}: {text}")
        seen = set()
        for slot in own:
            position = (int(slot["from"], 16) - int(address, 16) if kind == "runtimeWitness"
                        else slot.get("offset"))
            proven = slot["state"] == "proven"
            expectation = want.get(position)
            if position in seen:
                mistake(kind, f"{address}+{position}: a second slot")
                continue
            seen.add(position)
            if expectation is None:
                if proven:
                    mistake(kind, f"{address}+{position}: the truth has no such slot")
                else:
                    counts[kind]["unknown"] += 1
                continue
            if kind == "runtimeWitness":
                # The truth does not number the requirements, so no offset is confirmed.
                found = [f"{key} is {slot.get(key)}, not {value}" for key, value in expectation.items()
                         if slot.get(key) != value and slot["content"] != "unknown"]
                if proven:
                    found.append("a proven offset, which the truth does not state")
            else:
                found = differences(slot, expectation) if proven or slot["content"] != "unknown" else []
            if found:
                mistake(kind, f"{address}+{position}: " + "; ".join(found))
            else:
                counts[kind]["right" if proven else "unknown"] += 1
        for position in want.keys() - seen:
            mistake(kind, f"{address}+{position}: no slot")
    for (kind, address), own in slots.items():
        mistake(kind, f"{address}: {len(own)} slots of a table that is not listed")
    for kind, address in expected.keys() - listed:
        counts[kind]["missing"] += 1
    return {"counts": counts, "wrong": wrong}


def document_of(name: str) -> dict:
    return json.loads((EXPECTED / f"{name}.json").read_text())


def table(names: list[str], read=document_of) -> str:
    """The table of the fixtures' README."""
    lines = ["| Image | Setting | Table | Right | Wrong | Unknown | Not found |",
             "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for name in names:
        setting = next(title for title, end in SETTINGS if name.endswith(end))
        for kind, answers in score(read(name), load_truth(name))["counts"].items():
            if answers:
                lines.append(f"| `{name}` | `{setting}` | `{kind}` | "
                             + " | ".join(str(answers[answer]) for answer in ANSWERS) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    chosen = sys.argv[1:] or image_names()
    print(table(chosen), end="")
    for chosen_name in chosen:
        for text in score(document_of(chosen_name), load_truth(chosen_name))["wrong"]:
            print(chosen_name, text)
