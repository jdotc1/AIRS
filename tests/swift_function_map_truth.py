"""Compare a Swift function map document with the compiler's truth for one owned image.

The contract is docs/swift/SWIFT_FUNCTION_MAP_CONTRACT.md. The truth is
fixtures/swift-function-map/truth/NAME.json, which truth.py beside those files
writes from the compiler IR and from the tools on the linked image. No image
bytes are read, no reader is imported and Xcode is not needed.

    python3 tests/swift_function_map_truth.py DOCUMENT.json NAME

`expected()` turns the truth into the document that the contract calls for, and
`compare()` reports each place where a document differs from it: a value, a key
that is missing or not called for, a record that is missing, not called for or
out of order, and a `declined` value that `ALLOWED` does not list for the image.

Not checked, because the truth cannot say or does not try:

- the bytes of the document: key order, spacing, escaping, the final line feed;
- in `image`: `swiftABI`, `swiftLanguage`, and in `pointers` everything but
  `encoding`;
- where a word of the file is zero but the image would hold a function at run
  time, and what the tables that the contract does not read lead to;
- which part of an async function belongs to which function, which the lists do
  not say, and whether a function is ever reached;
- refusals, limits, hostile input, and that symbols are not read as evidence.

The compiler output of these images calls for no `function` object with
`symbol`, no `unrecognizedFlags`, no entry at all in the `declined` list of a
type, protocol or conformance (so no `witnesses:importedProtocol`: every
conformance here to a protocol of another image has resilient witnesses and no
witness table) and no stub or data target. Changed images have to cover those.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "swift-function-map"
TRUTH = FIXTURES / "truth"

HEADER = {"kind": "airs.swift-function-map", "schemaVersion": 1, "model": "swift-function-map-v1",
          "metadataModel": "swift-runtime-metadata-v1", "pointerModel": "swift-metadata-pointer-v1"}
METHOD_KINDS = ("method", "init", "getter", "setter", "modifyCoroutine", "readCoroutine")
REQUIREMENT_KINDS = ("baseProtocol", "method", "init", "getter", "setter", "readCoroutine", "modifyCoroutine",
                     "associatedType", "associatedConformance")
LISTS = ("asyncEntries", "asyncReturns", "asyncContinuations")
IMAGE_KEYS = ("architecture", "fileType", "bytes", "sha256", "uuid", "imageBase", "platform", "minimumOS", "sdk")

# The declined values each image may hold, with the cause. An image that is not
# listed may hold none.
CALLEE = "a callee-allocated coroutine: its record cannot be told from an async record"
UNCHAINED = "the image has no chained fixups, so the pointer slot that names a requirement does not resolve"
ALLOWED: dict[str, dict[str, str]] = {
    "coroutines": {"calleeAllocated": CALLEE},
    "coroutines-client": {"calleeAllocated": CALLEE},
    "kinds-no-chained": {"noChainedFixups": UNCHAINED},
}


class Difference(Exception):
    """The truth holds something that this module cannot turn into a document."""


def image_names() -> list[str]:
    return sorted(path.stem for path in TRUTH.glob("*.json"))


def load_truth(name: str) -> dict:
    return json.loads((TRUTH / f"{name}.json").read_text())


# ------------------------------------------------------------- the expected document

def put(target: dict, key: str, value) -> None:
    """Writes a key unless the contract leaves it out: false and empty values."""
    if value is None or value is False or value in ("", [], {}):
        return
    target[key] = value


class Expectation:
    def __init__(self, truth: dict) -> None:
        self.truth = truth
        self.symbols = truth["symbols"]
        self.records = truth["records"]
        self.chained = truth["image"]["chained"]

    def function(self, symbol: str | None, declaration: dict) -> dict:
        """The keys of a function (§3) for a word or slot that leads to `symbol`."""
        if "declined" in declaration:
            return {"declined": declaration["declined"]}
        if symbol is None:
            return {}
        if declaration.get("calleeAllocated"):
            return {"declined": "calleeAllocated"}
        if symbol.endswith("Twc"):
            raise Difference(f"a coroutine record under a declaration that is not callee-allocated: {symbol}")
        if symbol not in self.symbols:
            raise Difference(f"the truth does not say where {symbol} is")
        if self.symbols[symbol] is None:
            return {"symbol": symbol}
        asynchronous = symbol.endswith("Tu")
        wanted = asynchronous if declaration.get("open") else bool(declaration.get("async"))
        if wanted != asynchronous:
            if wanted:
                raise Difference(f"an async declaration leads to code: {symbol}")
            return {"declined": "notCode"}
        if not asynchronous:
            return {"function": self.symbols[symbol]}
        code, size = self.records[symbol]
        return {"function": self.symbols[code], "asyncRecord": self.symbols[symbol], "contextSize": size}

    @staticmethod
    def method_keys(flags: int) -> dict:
        kind = flags & 0xF
        if kind >= len(METHOD_KINDS) or flags & 0xFFFF & ~0x5F:
            raise Difference(f"method flags {flags:#x}")
        found: dict = {"kind": METHOD_KINDS[kind]}
        put(found, "instance", bool(flags & 0x10))
        put(found, "async" if kind < 4 else "calleeAllocated", bool(flags & 0x40))
        return found

    @staticmethod
    def requirement_keys(flags: int) -> dict:
        kind = flags & 0xF
        if kind >= len(REQUIREMENT_KINDS) or flags & 0xFFFF & ~0x3F:
            raise Difference(f"requirement flags {flags:#x}")
        found: dict = {"kind": REQUIREMENT_KINDS[kind]}
        put(found, "instance", bool(flags & 0x10))
        put(found, "async" if kind < 5 else "calleeAllocated", bool(flags & 0x20))
        return found

    @staticmethod
    def imported_declaration(symbol: str) -> dict:
        stem = symbol.removesuffix("Tq")
        if stem == symbol or not stem.startswith("$s"):
            raise Difference(f"an imported method symbol: {symbol}")
        if stem.removesuffix("Z").endswith(("vx", "vy", "ix", "iy")):
            return {"calleeAllocated": True}
        return {"open": True}

    def types(self) -> list[dict]:
        tables = {entry["symbol"]: entry for entry in self.truth["types"]}
        found = []
        for entry in self.truth["types"]:
            item: dict = {"address": entry["address"], "kind": entry["kind"], "name": entry["name"]}
            for key in ("accessor", "completion"):
                put(item, key, self.function(entry[key], {}))
            if "methods" in entry:
                item["methodTableOffset"] = entry["methodTableOffset"]
                item["methods"] = []
                for index, method in enumerate(entry["methods"]):
                    keys = self.method_keys(method["flags"])
                    item["methods"].append({"index": index, "address": method["address"], **keys,
                                            **self.function(method["function"], keys)})
            if "overrides" in entry:
                item["overrides"] = [self.override(index, override, tables)
                                     for index, override in enumerate(entry["overrides"])]
            found.append(item)
        return found

    def override(self, index: int, override: dict, tables: dict) -> dict:
        item: dict = {"index": index, "address": override["address"]}
        held = override["class"]
        unresolved = held["via"] == "slot" and not self.chained
        reference: dict = {"form": "indirect" if held["via"] == "slot" else "direct"}
        if unresolved:
            reference["declined"] = "noChainedFixups"
        elif held["address"] is None:
            reference.update(kind="nominal", symbol=held["symbol"], name=held["name"])
        else:
            reference.update(kind="class", address=held["address"], name=held["name"])
        item["class"] = reference
        method = override["method"]
        keys: dict = {}
        if method["via"] == "slot" and not self.chained:
            declaration = {"declined": "noChainedFixups"}
        elif "symbol" in method:
            item["method"] = {"symbol": method["symbol"]}
            declaration = self.imported_declaration(method["symbol"])
        else:
            item["method"] = {"address": method["address"], "index": method["index"]}
            keys = declaration = self.method_keys(
                tables[held["symbol"]]["methods"][method["index"]]["flags"])
        item.update(keys)
        item.update(self.function(override["function"], declaration))
        return item

    def protocols(self) -> list[dict]:
        found = []
        for entry in self.truth["protocols"]:
            item: dict = {"address": entry["address"], "name": entry["name"]}
            defaults = []
            for index, requirement in enumerate(entry["requirements"]):
                if requirement["default"] is None:
                    continue
                keys = self.requirement_keys(requirement["flags"])
                defaults.append({"index": index, "address": requirement["address"], **keys,
                                 **self.function(requirement["default"], keys)})
            put(item, "defaults", defaults)
            found.append(item)
        return found

    def conformances(self) -> list[dict]:
        protocols = {entry["symbol"]: entry for entry in self.truth["protocols"]}
        found = []
        for entry in self.truth["conformances"]:
            item: dict = {"address": entry["address"], "type": entry["type"]}
            if self.chained or entry["protocolVia"] == "direct":
                item["protocol"] = entry["protocol"]
            declined: list[str] = []
            table = entry["witnessTable"]
            if table is not None:
                if not self.chained:
                    declined.append("witnesses:noChainedFixups")
                elif entry["protocolAddress"] is None:
                    declined.append("witnesses:importedProtocol")
                else:
                    requirements = protocols[entry["protocolSymbol"]]["requirements"]
                    put(item, "witnesses", self.witnesses(table, requirements))
            put(item, "resilientWitnesses", self.resilient(entry, protocols))
            put(item, "declined", sorted(declined))
            found.append(item)
        return found

    def witnesses(self, table: dict, requirements: list[dict]) -> list[dict]:
        base = int(table["address"], 16)
        found = []
        for index, requirement in enumerate(requirements):
            if not 1 <= requirement["flags"] & 0xF <= 6:
                continue
            keys = self.requirement_keys(requirement["flags"])
            found.append({"index": index, "address": hex(base + 8 * (index + 1)), **keys,
                          **self.function(table["slots"][index + 1], keys)})
        return found

    def resilient(self, entry: dict, protocols: dict) -> list[dict]:
        found = []
        for index, witness in enumerate(entry.get("resilient", [])):
            requirement = witness["requirement"]
            unresolved = requirement["via"] == "slot" and not self.chained
            if not witness["listed"] and not unresolved:
                continue
            item: dict = {"index": index, "address": witness["address"]}
            keys: dict = {}
            if unresolved:
                declaration = {"declined": "noChainedFixups"}
            elif "symbol" in requirement:
                item["requirement"] = {"symbol": requirement["symbol"]}
                declaration = self.imported_declaration(requirement["symbol"])
            else:
                item["requirement"] = {"address": requirement["address"], "index": requirement["index"]}
                requirements = protocols[entry["protocolSymbol"]]["requirements"]
                keys = declaration = self.requirement_keys(requirements[requirement["index"]]["flags"])
            item.update(keys)
            item.update(self.function(witness.get("function"), declaration))
            found.append(item)
        return found

    def document(self) -> dict:
        image = {key: self.truth["image"][key] for key in IMAGE_KEYS}
        image["pointers"] = {"encoding": "chained" if self.chained else "none"}
        sections = [{**section, "read": section["records"]} for section in self.truth["sections"]]
        parts = {key: [{"index": index, "address": address, **self.function(symbol, {})}
                       for index, (address, symbol) in enumerate(self.truth[key])] for key in LISTS}
        types, protocols, conformances = self.types(), self.protocols(), self.conformances()

        functions = [item[key] for item in types for key in ("accessor", "completion") if key in item]
        for records, lists in ((types, ("methods", "overrides")), (protocols, ("defaults",)),
                               (conformances, ("witnesses", "resilientWitnesses"))):
            functions += [entry for item in records for key in lists for entry in item.get(key, [])]
        functions += [entry for key in LISTS for entry in parts[key]]
        counts = {"total": len(functions), "functions": 0, "imported": 0, "empty": 0, "declined": 0}
        for entry in functions:
            counts["functions" if "function" in entry else "imported" if "symbol" in entry
                   else "declined" if "declined" in entry else "empty"] += 1
        declined_parts: dict[str, int] = {}
        for item in [*types, *protocols, *conformances]:
            for part in item.get("declined", []):
                declined_parts[part] = declined_parts.get(part, 0) + 1
        return {**HEADER, "image": image, "sections": sections, "types": types, "protocols": protocols,
                "conformances": conformances, **parts, "entries": counts, "declinedParts": declined_parts}


def expected(truth: dict) -> dict:
    """The document that the contract calls for, with only the keys of `image` that the truth gives."""
    return Expectation(truth).document()


# ------------------------------------------------------------------- the comparison

# Lists whose items are records with an identity, and the key that gives it.
KEYED = {"sections": "name", "types": "address", "protocols": "address", "conformances": "address",
         "methods": "address", "overrides": "address", "defaults": "address", "witnesses": "address",
         "resilientWitnesses": "address", **{name: "address" for name in LISTS}}


def shown(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return text if len(text) <= 160 else text[:157] + "..."


def differ(path: str, want, have, out: list[str], name: str = "") -> None:
    if isinstance(want, dict) and isinstance(have, dict):
        for key in sorted(set(want) | set(have)):
            here = f"{path} {key}".strip()
            if key not in have:
                out.append(f"{here}: missing, expected {shown(want[key])}")
            elif key not in want:
                if path == "image" and key in ("swiftABI", "swiftLanguage"):
                    continue
                if path == "image pointers":
                    continue
                out.append(f"{here}: not called for, found {shown(have[key])}")
            else:
                differ(here, want[key], have[key], out, key)
    elif name in KEYED and isinstance(want, list) and isinstance(have, list):
        differ_records(path, KEYED[name], want, have, out)
    elif type(want) is not type(have) or want != have:
        out.append(f"{path}: expected {shown(want)}, found {shown(have)}")


def differ_records(path: str, key: str, want: list, have: list, out: list[str]) -> None:
    wanted = {item[key]: item for item in want}
    found: dict = {}
    for position, item in enumerate(have):
        identity = item.get(key) if isinstance(item, dict) else None
        if not isinstance(identity, str):
            out.append(f"{path}[{position}]: a record without {key}: {shown(item)}")
        elif identity in found:
            out.append(f"{path} {identity}: listed twice")
        else:
            found[identity] = item
    for identity, item in wanted.items():
        if identity not in found:
            out.append(f"{path} {identity}: missing, expected {shown(item)}")
        else:
            differ(f"{path} {identity}", item, found[identity], out)
    for identity, item in found.items():
        if identity not in wanted:
            out.append(f"{path} {identity}: not called for, found {shown(item)}")
    order = [identity for identity in found if identity in wanted]
    calls = [identity for identity in wanted if identity in found]
    if order != calls:
        first = next(index for index, pair in enumerate(zip(order, calls)) if pair[0] != pair[1])
        out.append(f"{path}: out of order at position {first}, expected {calls[first]}, found {order[first]}")


def declined_values(value, path: str):
    """Every `declined` value in a document, with where it stands."""
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path} {key}".strip()
            if key == "declined" and isinstance(item, str):
                yield path, item
            elif key == "declined" and isinstance(item, list):
                yield from ((path, str(part)) for part in item)
            elif key != "entries":
                yield from declined_values(item, here)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            label = item.get("address", index) if isinstance(item, dict) else index
            yield from declined_values(item, f"{path} {label}")


def compare(document: dict, truth: dict, name: str) -> list[str]:
    """Every disagreement between a document and the truth of one image; empty when there is none."""
    out: list[str] = []
    if not isinstance(document, dict):
        return ["the document is not an object"]
    differ("", expected(truth), document, out)
    allowed = ALLOWED.get(name, {})
    for path, value in declined_values(document, ""):
        if value not in allowed:
            out.append(f"{path}: declined {value} has no cause in this image")
    return out


def main() -> int:
    arguments = sys.argv[1:]
    if len(arguments) != 2 or arguments[1] not in image_names():
        print(f"usage: {Path(sys.argv[0]).name} DOCUMENT.json NAME", file=sys.stderr)
        print(f"names: {' '.join(image_names())}", file=sys.stderr)
        return 2
    try:
        document = json.loads(Path(arguments[0]).read_bytes())
    except (OSError, ValueError, RecursionError) as error:
        print(f"document not read: {error}", file=sys.stderr)
        return 2
    found = compare(document, load_truth(arguments[1]), arguments[1])
    for line in found:
        print(line)
    if found:
        print(f"{len(found)} differences", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
