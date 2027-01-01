#!/usr/bin/env python3
"""Write what the compiler says about every indirect branch of the owned images. Maintainer script; needs Xcode.

A branch is tied to its source line by the line table of the linked twin, to the
call in the compiler IR by function, line and column, and to the declaration
that is called by the SIL apply at that place. The tables and their slots come
from the SIL tables and from truth.py of the dispatch table fixtures, which is
loaded by path and not changed. Machine code is used only to list the branches
and to set jump tables apart. What cannot be tied goes to "gaps" with a reason.

    python3 truth.py --build BUILD

BUILD is the folder given to build.py beside this script as --output.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tables_truth = load("swift_dispatch_slots_truth_builder", HERE.parent / "swift-dispatch-slots" / "truth.py")
tool = tables_truth.tool
# The truth of the static data states the tables of jumps from the assembly and compares them with the twin.
static_truth = load("swift_static_data_truth_builder", HERE.parent / "swift-static-data" / "truth.py")

VALUE_WITNESSES = {0: "initializeBufferWithCopyOfBuffer", 8: "destroy", 16: "initializeWithCopy",
                   24: "assignWithCopy", 32: "initializeWithTake", 40: "assignWithTake",
                   48: "getEnumTagSinglePayload", 56: "storeEnumTagSinglePayload", 88: "getEnumTag",
                   96: "destructiveProjectEnumData", 104: "destructiveInjectEnumTag"}
INDIRECT = re.compile(r"^(?:blr|blraa|blrab|blraaz|blrabz|br|braa|brab|braaz|brabz)$")


def base_function(name: str) -> str:
    """The source function of a partial function that LLVM split off."""
    return re.sub(r"(T[QY]\d+_|\.resume\.\d+)+$", "", name)


# ---------------------------------------------------------------- machine code
def branches(twin: Path, code: list, imports: dict) -> tuple[list, list, set]:
    """(indirect branches, jump table branches, stack probes) of __text."""
    listing = tool("llvm-objdump", "-d", "--no-show-raw-insn", str(twin))
    rows = []
    for line in listing.splitlines():
        if match := re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)$", line):
            address = int(match[1], 16)
            if any(low <= address < high for low, high in code):
                rows.append((address, match[2], match[3]))
    found, jumps, probes = [], [], set()
    for index, (address, mnemonic, operands) in enumerate(rows):
        if not INDIRECT.match(mnemonic):
            continue
        before = rows[max(0, index - 8):index]
        earlier = [m for _, m, _ in before]
        table = (mnemonic == "br" and before and before[-1][1] == "add"
                 and before[-1][2].startswith(operands.strip() + ",")
                 and "adr" in earlier and any(m in ("ldrsw", "ldrb", "ldrh") for m in earlier))
        (jumps if table else found).append((address, mnemonic))
        if operands.strip() == "x16" and len(before) > 1:
            page = re.match(r"x16, (?:0x)?([0-9a-f]+)", before[-2][2])
            load = re.match(r"x16, \[x16(?:, #0x([0-9a-f]+))?\]", before[-1][2])
            if before[-2][1] == "adrp" and page and load and \
                    imports.get(int(page[1], 16) + int(load[1] or "0", 16)) == "___chkstk_darwin":
                probes.add(address)
    return found, jumps, probes


def line_table(dsym: Path) -> list:
    """[(start, end, file, line, column)] of the twin."""
    spans, files, previous = [], {}, None
    name_index = None
    for line in tool("dwarfdump", "--debug-line", str(dsym)).splitlines():
        if line.startswith("debug_line["):
            files, previous = {}, None
        elif match := re.match(r"file_names\[\s*(\d+)\]:", line):
            name_index = int(match[1])
        elif match := re.match(r'\s+name: "(.*)"', line):
            files[name_index] = match[1].split("/")[-1]
        elif match := re.match(r"0x([0-9a-f]+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\d+\s+\d+\s+\d+\s*(.*)$", line):
            address = int(match[1], 16)
            if previous:
                spans.append((previous[0], address, *previous[1:]))
            previous = None if "end_sequence" in match[5] else (
                address, files.get(int(match[4]), "?"), int(match[2]), int(match[3]))
    return sorted(spans)


# ---------------------------------------------------------------- IR
SIGNING_KEYS = ("IA", "IB", "DA", "DB")
AUTHENTICATING = ("blraa", "blrab", "blraaz", "blrabz", "braa", "brab", "braaz", "brabz")


def signing(arguments: str, values: dict) -> dict | None:
    """How the `ptrauth` bundle of a call says that its callee is signed: None without one; without `constant`
    when the modifier comes from elsewhere."""
    found = re.search(r'\[ "ptrauth"\(i32 (\d+), i64 (.*?)\) \]', arguments)
    if not found:
        return None
    key, operand = SIGNING_KEYS[int(found[1])], found[2]
    value = values.get(operand, operand)
    if re.fullmatch(r"-?\d+", value):
        return {"key": key, "constant": int(value), "byAddress": False}
    if blend := re.match(r"(?:tail )?call i64 @llvm\.ptrauth\.blend\(i64 \S+, i64 (\d+)\)", value):
        return {"key": key, "constant": int(blend[1]), "byAddress": True}
    if value.startswith("ptrtoint "):
        return {"key": key, "constant": 0, "byAddress": True}
    return {"key": key}


def signed_branches(ir, machine: dict, ties: dict, exact: dict, probes: set) -> tuple[list, list]:
    """(what the IR says of each authenticating branch, the branches of which it says nothing)."""
    found, gaps = [], []
    for symbol in machine:
        for address, mnemonic, _, where in machine[symbol]:
            if mnemonic not in AUTHENTICATING:
                continue
            if address in probes:  # the backend adds the call of the probe: the IR has none
                gaps.append({"address": hex(address), "reason": "a stack probe"})
                continue
            calls = ties[address] if address in exact or where[1] else ir.calls.get(symbol[1:], [])
            said = {json.dumps(call["signing"], sort_keys=True) for call in calls if call["signing"]}
            one = json.loads(said.pop()) if len(said) == 1 else None
            if one and "constant" in one:
                found.append({"address": hex(address), **one})
            else:
                gaps.append({"address": hex(address),
                             "reason": "a modifier from elsewhere" if one else
                             f"{len(said)} signings at one place" if said else "no IR call with a bundle"})
    return (sorted(found, key=lambda r: int(r["address"], 16)),
            sorted(gaps, key=lambda r: int(r["address"], 16)))


class IR:
    """The indirect calls of one IR module and where each callee comes from."""

    def __init__(self, text: str, module, origins: bool = False) -> None:
        self.origins = origins
        self.module = module
        metadata: dict[str, str] = {}
        for line in text.splitlines():
            if match := re.match(r"^(!\d+) = (?:distinct )?(.*)$", line):
                metadata[match[1]] = match[2]
        self.locations = {}
        for key, body in metadata.items():
            if body.startswith("!DILocation("):
                line = re.search(r"line: (\d+)", body)
                column = re.search(r"column: (\d+)", body)
                scope = re.search(r"scope: (!\d+)", body)
                name = None
                node = scope[1] if scope else None
                while node and name is None:
                    entry = metadata.get(node, "")
                    if file := re.search(r"file: (!\d+)", entry):
                        found = re.search(r'filename: "([^"]*)"', metadata.get(file[1], ""))
                        name = found[1].split("/")[-1] if found else "?"
                    parent = re.search(r"scope: (!\d+)", entry)
                    node = parent[1] if parent else None
                self.locations[key] = (name, int(line[1]) if line else 0, int(column[1]) if column else 0)
        self.calls: dict[str, list] = defaultdict(list)
        current, body = None, []
        self.count = 0
        for number, line in enumerate(text.splitlines()):
            if line.startswith("define "):
                current = re.search(r'@(?:"([^"]+)"|([\w.$]+))\(', line)
                current = current[1] or current[2]
                header = line
                body = []
            elif line == "}" and current:
                self.function(current, body, header)
                current = None
            elif current:
                body.append((number, line.strip()))

    def function(self, name: str, body: list, header: str) -> None:
        values, stores = {}, defaultdict(list)
        parameters = re.findall(r"(%(?:\x22[^\x22]*\x22|[\w.$-]+))(?=, |\))", header[header.index("("):])
        for _, line in body:
            if match := re.match(r"^(%(?:\x22[^\x22]*\x22|[\w.$-]+)) = (.*)$", line):
                values[match[1]] = match[2]
        for _, line in body:
            if match := re.match(r"^store (?:volatile )?\S+ (%(?:\x22[^\x22]*\x22|[\w.$-]+)), ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+))", line):
                stores[self.address(match[2], values)].append(match[1])
        sized = self.sized_blocks(body, values, stores) if self.origins else set()
        for number, line in body:
            instruction = re.match(r"^(?:%(?:\x22[^\x22]*\x22|[\w.$-]+) = )?((?:tail |musttail |notail )?)call (.*)$", line)
            if not instruction:
                continue
            rest = instruction[2]
            callee = re.search(r"\s(%(?:\x22[^\x22]*\x22|[\w.$-]+))\(", rest)
            direct = re.search(r"@[\w.$]+\(|@\"[^\"]+\"\(|\basm\b", rest)
            if not callee or (direct and direct.start() < callee.start()):
                continue
            debug = re.search(r"!dbg (!\d+)", line)
            where = self.locations.get(debug[1]) if debug else None
            origin = self.origin(callee[1], values, stores, 0)
            arguments = rest[callee.end():]
            spilled = spilled_witness(callee[1], values) if self.origins else None
            if spilled is not None and value_witness(origin) is None:
                origin = ("load", ("load", ("param",), -8), spilled)
            came = came_from(self, name, callee[1], values, stores, parameters, header) if self.origins else None
            self.count += 1
            self.calls[name].append({"signing": signing(arguments, values),
                                     "came": came, "sized": self.table_base(callee[1], values, stores) in sized,
                                     "text": number, "id": self.count, "where": where or (None, 0, 0), "origin": origin,
                                     "source": self.source(name, callee[1], values, stores, parameters, header),
                                     "self": "swiftself" in arguments, "error": "swifterror" in arguments,
                                     "musttail": instruction[1].strip() == "musttail"})

    def table_base(self, callee: str, values: dict, stores: dict) -> str | None:
        """The metadata value in front of which the table stands that a value witness is loaded from."""
        slot = self.loaded(callee, values, stores)
        table = self.loaded(slot[0], values, stores) if slot else None
        return self.behind(table[0], values, stores) if table and table[1] == -8 else None

    def sized_blocks(self, body: list, values: dict, stores: dict) -> set:
        """The metadata values from whose value witness tables a stack block of the function takes its size:
        an `alloca` of the word at 64 of the table."""
        found = set()
        for _, line in body:
            if not (block := re.search(r"= alloca i8, i64 (%[\w.$-]+)", line)):
                continue
            size = re.match(r"load (?:volatile )?i64, ptr (%[\w.$-]+)", values.get(block[1], ""))
            table, offset = self.address(size[1], values) if size else (None, None)
            if offset != 64:
                continue
            if base := re.match(r"load (?:volatile )?ptr, ptr (%[\w.$-]+)", values.get(self.strip(table, values), "")):
                metadata, before = self.address(base[1], values)
                if before == -8:
                    found.add(self.behind(metadata, values, stores))
        return found - {None}

    def loaded(self, value: str, values: dict, stores: dict) -> tuple | None:
        """(base, offset) when the value is loaded from memory; a local that is stored once is read through."""
        for _ in range(12):
            value = self.strip(value, values)
            match = re.match(r"load (?:volatile )?ptr, ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+))", values.get(value, ""))
            if not match:
                return None
            base, offset = self.address(match[1], values)
            stored = stores.get((base, offset), [])
            if len(stored) != 1:
                return base, offset
            value = stored[0]
        return None

    def behind(self, value: str, values: dict, stores: dict) -> str:
        """The value behind casts and locals that are stored once."""
        for _ in range(12):
            value = self.strip(value, values)
            match = re.match(r"load (?:volatile )?ptr, ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+))", values.get(value, ""))
            stored = stores.get(self.address(match[1], values), []) if match else []
            if len(stored) != 1:
                break
            value = stored[0]
        return value

    def source(self, name: str, callee: str, values: dict, stores: dict, parameters: list, header: str) -> tuple:
        """Where the pointer comes from that a call's table is loaded from:
        ("own", function) the metadata parameter of a value witness of the type that the function's symbol names,
        ("accessor", symbol) the result of a metadata accessor, ("symbol", symbol) metadata named directly,
        ("argument", offset) loaded from the metadata of the enclosing type, ("parameter",) and ("other", text)."""
        witness = bool(re.search(r"w[A-Za-z]{2}$", name))

        def enclosing(value: str) -> bool:
            value = self.behind(value, values, stores)
            if value in parameters and (witness and value == parameters[-1] or re.fullmatch(r'%"[A-Za-z_]\w*<.*>"', value)):
                return True  # the IR names a type's metadata parameter after the type
            isa = self.loaded(value, values, stores)  # the isa of the object that a method is called on
            if not isa or isa[1] != 0:
                return False
            return bool(re.search(rf"swiftself (?:[\w()]+ )*{re.escape(isa[0])}[,)]", header)
                        or re.search(r"call [^@]*@swift_allocObject\(", values.get(isa[0], "")))

        slot = self.loaded(callee, values, stores)
        table = self.loaded(slot[0], values, stores) if slot else None
        if not table:
            return ("other", "the callee is not loaded from a table")
        if table[1] != -8:
            # A witness table: is the table itself an argument of the enclosing type?
            if table[1] is not None and table[1] >= 16 and enclosing(table[0]):
                return ("argument", table[1])
            return ("other", "")
        pointer = self.behind(table[0], values, stores)
        if pointer.startswith("@"):
            return ("symbol", pointer[1:].strip("\x22"))
        if pointer in parameters:
            return ("own", name) if witness and pointer == parameters[-1] else ("parameter", pointer)
        argument = self.loaded(pointer, values, stores)
        if argument and argument[1] is not None and argument[1] >= 16 and enclosing(argument[0]):
            return ("argument", argument[1])
        text = values.get(pointer, "")
        if text.startswith("phi ptr "):
            # Each path asks for the type itself: one accessor that takes the request alone gives one type.
            one = self.one_accessor(pointer, values)
            return ("accessor", one) if one else ("other", text[:80])
        if match := re.match(r"extractvalue %swift\.metadata_response (%[\w.-]+), 0", text):
            text = values.get(match[1], "")
        if match := re.match(r"(?:tail )?call [^@]*@(?:\x22([^\x22]+)\x22|([\w.$]+))\((.*)", text):
            symbol = match[1] or match[2]
            if symbol.endswith("Ma"):
                return ("accessor", symbol)
            if mangled := re.search(r"@\x22?(\$s[^\x22 ,)]+M[dD])", match[3]):
                return ("symbol", mangled[1])
        return ("other", text[:80] or pointer)

    def one_accessor(self, pointer: str, values: dict) -> str | None:
        """The metadata accessor, one and the same without generic arguments, that gave the pointer on every path."""
        found, seen, pending = set(), set(), [pointer]
        while pending:
            pointer = self.strip(pending.pop(), values)
            if pointer in seen:
                continue
            seen.add(pointer)
            text = values.get(pointer, "")
            if text.startswith("phi ptr "):
                pending += re.findall(r"\[ ([^,]+), ", text)
                continue
            if match := re.match(r"extractvalue %swift\.metadata_response (%[\w.-]+), 0", text):
                text = values.get(match[1], "")
            call = re.match(r"(?:tail )?call [^@]*@(?:\x22([^\x22]+Ma)\x22|([\w.$]+Ma))\(i64 (?:noundef )?\d+\)", text)
            found.add(call and (call[1] or call[2]))
        return found.pop() if len(found) == 1 else None

    def strip(self, value: str, values: dict) -> str:
        """The value before casts and pointer authentication."""
        casts = (r'(?:inttoptr|bitcast|ptrtoint) \S+ (%(?:\x22[^\x22]*\x22|[\w.$-]+)) to',
                 r'(?:tail )?call i64 @llvm\.ptrauth\.(?:auth|strip)(?:\.\w+)?\(i64 (%(?:\x22[^\x22]*\x22|[\w.$-]+))')
        while match := next((m for m in (re.match(c, values.get(value, "")) for c in casts) if m), None):
            value = match[1]
        return value

    def address(self, value: str, values: dict) -> tuple:
        """(base value, byte offset) of an address; offset None if not constant."""
        offset = 0
        while (text := values.get(value := self.strip(value, values), "")).startswith("getelementptr"):
            match = re.match(r"getelementptr (?:inbounds |nuw |nusw )*(.*?), ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+))((?:, i\d+ [%\w.$-]+)+)", text)
            if not match:
                return value, None
            indices = re.findall(r", i\d+ ([%\w.$-]+)", match[3])
            if any(not re.fullmatch(r"-?\d+", item) for item in indices):
                return value, None
            kind = self.module.type(tables_truth.Tokens(match[1]))
            offset += int(indices[0]) * self.module.layout(kind)[0]
            for item in indices[1:]:
                step, kind = self.module.member_offset(kind, int(item))
                offset += step
            value = match[2]
        return value, offset

    def origin(self, value: str, values: dict, stores: dict, depth: int) -> tuple:
        """("load", origin of the base, offset), ("async", load), ("result",), ("param",) or ("unknown",)."""
        value = self.strip(value, values)
        text = values.get(value)
        if depth > 12:
            return ("unknown",)
        if text is None:
            return ("param",)
        if match := re.match(r"(?:tail )?call i64 @llvm\.ptrauth\.resign\.load\.relative\(i64 (%(?:\x22[^\x22]*\x22|[\w.$-]+))", text):
            return ("async", self.origin(match[1], values, stores, depth + 1))
        if text.startswith("add i64") and (constant := re.search(r"ptrtoint \(ptr (?:getelementptr[^@]*)?@(\x22[^\x22]*\x22|[\w.$]+)", text)):
            return ("async", ("constant", constant[1].strip("\x22")))
        if match := re.match(r"add i64 (%(?:\x22[^\x22]*\x22|[\w.$-]+)), (%(?:\x22[^\x22]*\x22|[\w.$-]+))", text):
            for item in match.groups():
                if pointer := re.match(r"ptrtoint ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+)) to", values.get(item, "")):
                    record, offset = self.address(pointer[1], values)
                    return ("async", self.origin(record if offset == 0 else pointer[1], values, stores, depth + 1))
            return ("unknown",)
        if match := re.match(r"load (?:volatile )?ptr, ptr (%(?:\x22[^\x22]*\x22|[\w.$-]+))", text):
            base, offset = self.address(match[1], values)
            stored = stores.get((base, offset), [])
            if len(stored) == 1:
                return self.origin(stored[0], values, stores, depth + 1)
            return ("load", self.origin(base, values, stores, depth + 1), offset)
        if text.startswith("getelementptr"):
            base, offset = self.address(value, values)
            return ("address", self.origin(base, values, stores, depth + 1), offset)
        if re.match(r"(?:tail |musttail |notail )?call |extractvalue ", text):
            return ("result",)
        if match := re.match(r"(phi|select) ", text):
            found = {self.origin(item, values, stores, depth + 4)
                     for item in re.findall(r"(?:\[ |, ptr )(%(?:\x22[^\x22]*\x22|[\w.$-]+))", text)}
            return found.pop() if len(found) == 1 else ("unknown",)
        return ("unknown",)


# ---------------------------------------------------------------- where metadata comes from
# The origins images: read from the IR alone (README, "Origins images").
DEMANGLED: dict = {}


SPILLED = re.compile(r"%(InitializeBufferWithCopyOfBuffer|Destroy|InitializeWithCopy|AssignWithCopy|"
                     r"InitializeWithTake|AssignWithTake|GetEnumTagSinglePayload|StoreEnumTagSinglePayload|"
                     r"GetEnumTag|DestructiveProjectEnumData|DestructiveInjectEnumTag)(?:\.i)*\d*(?:\.reload\d*)?")


def spilled_witness(callee: str, values: dict) -> int | None:
    """The offset of a value witness whose table or function the coroutine split kept in the frame. The IR
    still names the value after the witness."""
    if not (match := SPILLED.fullmatch(callee)):
        return None
    name = match[1][0].lower() + match[1][1:]
    return next(offset for offset, known in VALUE_WITNESSES.items() if known == name)


def came_from(ir, name: str, callee: str, values: dict, stores: dict, parameters: list, header: str) -> str:
    """argument, closure, global, returned or context: where the metadata of a value witness call comes from,
    read from the IR. `several` when the incoming values differ, `unknown` when the IR does not settle it."""
    slot = ir.loaded(callee, values, stores)
    table = ir.loaded(slot[0], values, stores) if slot else None
    held = not table or table[1] != -8
    if held and not (SPILLED.fullmatch(callee) and (".resume." in name or re.search(r"T[QY]\d+_", name))):
        return "unknown"
    if held:
        return "context"
    if name not in DEMANGLED:
        DEMANGLED[name] = tool("swift-demangle", stdin="_" + name.split(".resume.")[0] + "\n").strip()
    text = DEMANGLED[name]
    closure = "closure #" in text or "partial apply" in text
    path = "key path" in text
    frame = ".resume." in name or bool(re.search(r"T[QY]\d+_", name))
    method = bool(re.search(r"Origins\.Tank\.", text))
    local = r"(%(?:\x22[^\x22]*\x22|[\w.$-]+))"

    def marked(value: str, word: str) -> bool:
        return bool(re.search(rf"{word} (?:[\w()]+ )*{re.escape(value)}[,)]", header))

    def parameter(value: str) -> str:
        if marked(value, "swiftasync") or frame:
            return "context"
        if closure:
            return "closure"
        if path or method and marked(value, "swiftself"):
            return "context"
        return "argument"

    def came(value: str, seen: frozenset) -> set:
        value = ir.behind(value, values, stores)
        if value.startswith("@"):
            return {"global"}
        if value in parameters:
            return {parameter(value)}
        if value in seen or len(seen) > 14:
            return set()
        seen |= {value}
        text = values.get(value, "")
        if match := re.match(rf"extractvalue .*? {local}, \d", text):
            return came(match[1], seen)
        if "llvm.swift.async.context.addr" in text:
            return {"context"}
        if re.match(r"(?:tail |musttail |notail )?call ", text):
            # Metadata from a cache that a global holds, against a result that a function computes.
            return {"global" if "instantiateConcreteTypeFromMangledName" in text else "returned"}
        if match := re.match(rf"load (?:volatile )?ptr, ptr {local}", text):
            address, offset = ir.address(match[1], values)
            if address.startswith("@") or match[1].startswith("@"):
                return {"global"}
            if address.startswith("%") and values.get(address, "").startswith("alloca"):
                if not stores.get((address, offset)) and any(
                        re.match(r"(?:tail )?call ", item) and re.search(r"ptr (?:nonnull )?@", item)
                        and re.search(rf"ptr (?:nonnull )?{re.escape(address)}\)", item) for item in values.values()):
                    return {"global"}  # an outlined copy from a global into a temporary
                return set().union(*(came(item, seen) for item in stores.get((address, offset), [])), set())
            return came(address, seen)
        if re.match(r"load (?:volatile )?ptr, ptr (?:getelementptr[^@]*)?@", text):
            return {"global"}
        if re.match(r"(?:phi|select) ", text):
            return set().union(*(came(item, seen) for item in re.findall(rf"(?:\[ |, ptr ){local}", text)), set())
        if text.startswith("getelementptr"):
            if "KeyPathCMo" in values.get((re.findall(r", i64 (%[\w.]+)", text) or [""])[0], ""):
                return {"context"}
            return came(re.search(rf"ptr {local}", text)[1], seen) if re.search(rf"ptr {local}", text) else {"global"}
        return {"unknown: " + text[:40]}

    found = came(table[0], frozenset())
    return found.pop() if len(found) == 1 else "several" if found else "unknown"


def value_witness(origin: tuple) -> int | None:
    """The offset when the callee is loaded from the table stored before a metadata record."""
    if origin[0] == "load" and origin[1][0] == "load" and origin[1][2] == -8:
        return origin[2]
    return None


def chain_of(origin: tuple) -> list:
    """The loads of a callee, outermost first: ["load", offset] and ["asyncRecord"]."""
    if origin[0] == "async":
        return chain_of(origin[1]) + [["asyncRecord"]]
    if origin[0] == "load":
        return chain_of(origin[1]) + [["load", origin[2]]]
    return []


# ------------------------------------------ what the async context keeps (suspended-*)
class Contexts:
    """A value witness table, or a witness, that a later part of an async function loads from the async context.
    It is stated only when every store of the parts of that function at that place of the context stores such a
    thing, and no part hands the address of that place to anyone. Value names prove nothing here."""

    NAME = r"%(?:\x22[^\x22]*\x22|[\w.$-]+)"

    def __init__(self, ir: IR, text: str) -> None:
        self.ir, self.parts, current = ir, {}, None
        for line in text.splitlines():
            if line.startswith("define "):
                name = re.search(r'@(?:"([^"]+)"|([\w.$]+))\(', line)
                context = re.search(r"swiftasync [^%]*(%[\w.]+)", line)
                current = (name[1] or name[2], context[1] if context else None, {}, [])
            elif line == "}" and current:
                self.parts[current[0]] = current[1:]
                current = None
            elif current:
                line = line.split(", !")[0].strip()
                if match := re.match(rf"^({self.NAME}) = (.*)$", line):
                    current[2][match[1]] = match[2]
                if "#dbg_" not in line and "@llvm.lifetime" not in line:
                    current[3].append(line)
        self.families = defaultdict(list)
        for name, (context, values, body) in self.parts.items():
            if context:
                self.families[base_function(name)].append(name)
        self.stores, self.handed = {}, {}
        for family, names in self.families.items():
            stores, handed = defaultdict(list), set()
            for name in names:
                _, values, body = self.parts[name]
                for line in body:
                    store = re.match(rf"store (?:volatile )?(.+?) ([^ ,]+), ptr ({self.NAME})", line)
                    if store and (place := self.place(name, store[3])) is not None:
                        # A store of another width than a pointer covers what it may reach.
                        exact = store[1] in ("ptr", "i64")
                        for at in [place] if exact else range(place - 7, place + 64):
                            stores[at].append((name, store[2] if exact else ""))
                    if copy := re.search(rf"@llvm\.mem(?:cpy|move|set)\.[\w.]+\(ptr [^%@]*({self.NAME}), [^,]*?[^,]+, i64 (?:noundef )?([%\w.]+)", line):
                        if (place := self.place(name, copy[1])) is not None:
                            handed.update(range(place, place + (int(copy[2]) if copy[2].isdigit() else 1 << 16)))
                    rest = line
                    if match := re.match(rf"^({self.NAME}) = (.*)$", line):
                        rest = match[2]
                    if rest.startswith("getelementptr"):
                        continue
                    if rest.startswith("load "):
                        continue
                    if store:
                        rest = f"{store[1]} {store[2]}"
                    for value in re.findall(self.NAME, rest):
                        if (place := self.place(name, value)) is not None and value != self.parts[name][0]:
                            handed.add(place)
            self.stores[family], self.handed[family] = stores, handed

    def place(self, part: str, address: str) -> int | None:
        """The offset in the context of the function that the part belongs to, of an address in the part."""
        context, values, _ = self.parts[part]
        base, offset = self.ir.address(address, values)
        if offset is None:
            return None
        if re.search(r"TQ\d+_$", part):  # a return part gets the context of the callee: its own is the parent there
            loaded = re.match(rf"load ptr, ptr ({self.NAME})", values.get(base, ""))
            return offset if loaded and self.ir.address(loaded[1], values) == (context, 0) else None
        return offset if base == context else None

    def proves(self, part: str, value: str, seen: frozenset) -> set | None:
        """{("table", source)} when the value is a value witness table, {("witness", offset, source)} when it is a
        witness out of one, None when the IR does not prove either. A value in a cycle adds nothing."""
        _, values, _ = self.parts[part]
        value = self.ir.strip(value, values)
        if (part, value) in seen:
            return set()
        seen |= {(part, value)}
        text = values.get(value, "")
        if text.startswith("phi ptr "):
            found = [self.proves(part, item, seen) for item in re.findall(rf"\[ ({self.NAME}), ", text)]
            if not found or None in found or len(re.findall(r"\[ ", text)) != len(found):
                return None
            return set().union(*found)
        if not (match := re.match(rf"load (?:ptr|i64), ptr ({self.NAME})", text)):
            return None
        if (place := self.place(part, match[1])) is not None:
            family = base_function(part)
            stored = self.stores[family].get(place, [])
            if not stored or place in self.handed[family]:
                return None
            found = [self.proves(other, item, seen) if item.startswith("%") else None for other, item in stored]
            return None if None in found else set().union(*found)
        base, offset = self.ir.address(match[1], values)
        if offset == -8:
            return {("table", self.source(part, base))}
        if offset in VALUE_WITNESSES:
            tables = self.proves(part, base, seen)
            if tables and all(item[0] == "table" for item in tables):
                return {("witness", offset, item[1]) for item in tables}
        return None

    def source(self, part: str, metadata: str) -> tuple:
        _, values, _ = self.parts[part]
        metadata = self.ir.strip(metadata, values)
        text = values.get(metadata, "")
        if match := re.match(r"extractvalue %swift\.metadata_response (%[\w.-]+), 0", text):
            text = values.get(match[1], "")
        if match := re.match(r"(?:tail )?call [^@]*@(?:\x22([^\x22]+)\x22|([\w.$]+))\((.*)", text):
            symbol = match[1] or match[2]
            if symbol.endswith("Ma"):
                return ("accessor", symbol)
            if mangled := re.search(r"@\x22?(\$s[^\x22 ,)]+M[dD])", match[3]):
                return ("symbol", mangled[1])
        return ("other", "kept in the context")

    def apply(self, lines: list) -> None:
        for name, calls in self.ir.calls.items():
            if name not in self.parts or not self.parts[name][0]:
                continue
            for call in calls:
                callee = re.search(rf"\s({self.NAME})\(", lines[call["text"]].split("call ", 1)[1])
                if value_witness(call["origin"]) is not None or not callee:
                    continue
                found = self.proves(name, callee[1], frozenset())
                if not found or any(item[0] != "witness" for item in found) or len({item[1] for item in found}) != 1:
                    continue
                offset = next(iter(found))[1]
                sources = {item[2] for item in found}
                call["origin"] = ("load", ("load", ("param",), -8), offset)
                call["source"] = sources.pop() if len(sources) == 1 else ("other", "the stores differ")


# ------------------------------------------ one source line to each IR call
LABEL = 1_000_000


def disassembly(path: Path) -> dict:
    """{function: [(address, mnemonic, operands)]} of the code of an image or an object."""
    found, current = {}, None
    for line in tool("llvm-objdump", "-d", "--no-show-raw-insn", str(path)).splitlines():
        if match := re.match(r"^[0-9a-f]+ <(.*)>:", line):
            if not match[1].startswith("ltmp"):
                current = match[1]
                found[current] = []
        elif current and (match := re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)$", line)):
            found[current].append((int(match[1], 16), match[2], match[3].split()[0] if match[3] else ""))
    return found


def same_code(left: list, right: list) -> bool:
    """Equal up to what the linker rewrites in address arithmetic."""
    loose = {"adrp", "adr", "nop", "add", "ldr"}
    return len(left) == len(right) and all(
        (a[1] == b[1] and (not INDIRECT.match(a[1]) or a[2] == b[2])) or (a[1] in loose and b[1] in loose)
        for a, b in zip(left, right))


def relabel(folder: Path, name: str, text: str, ir: IR, target: str, level: str) -> dict:
    """{twin branch address: IR call id}. The same IR, with its own line number on every indirect
    call, goes through the backend again; a function counts only if its code is the twin's."""
    lines = text.split("\n")
    nodes = dict(re.findall(r"^(!\d+) = (?:distinct )?!DILocation\((.*)\)$", text, re.M))
    top = max(int(number) for number in re.findall(r"^!(\d+) = ", text, re.M))
    added = []
    for calls in ir.calls.values():
        for call in calls:
            debug = re.search(r"!dbg (!\d+)", lines[call["text"]])
            if not debug or debug[1] not in nodes:
                continue
            body = re.sub(r"line: \d+(, )?", "", nodes[debug[1]])
            body = re.sub(r"column: \d+(, )?", "", body)
            key = f"!{top + call['id']}"
            added.append(f"{key} = !DILocation(line: {LABEL + call['id']}, column: 1, {body})")
            lines[call["text"]] = lines[call["text"]].replace(debug[0], f"!dbg {key}")
    work = folder / "work" / name
    source, member = work / "relabel.ll", work / "relabel.o"
    source.write_text("\n".join(lines + added) + "\n")
    tool("clang", "-c", "-x", "ir", "-target", target, level, "-Xclang", "-disable-llvm-passes",
         str(source), "-o", str(member))
    spans = line_table(member)
    twin, again = disassembly(folder / f"{name}.full"), disassembly(member)
    found = {}
    for symbol, code in twin.items():
        other = again.get(symbol)
        if other is None or not same_code(code, other):
            continue
        for (address, mnemonic, _), (there, _, _) in zip(code, other):
            if INDIRECT.match(mnemonic):
                line = next((row[3] for row in spans if row[0] <= there < row[1]), 0)
                if line > LABEL:
                    found[address] = line - LABEL
    return found


# ---------------------------------------------------------------- SIL
def block_arguments(body: list) -> tuple[dict, dict, set]:
    """({block argument: (block, its place)}, {block: [the values of each br and cond_br to it]}, the blocks
    that another instruction leads to, whose values are not followed)."""
    params, incoming, opaque = {}, defaultdict(list), set()
    for line in body:
        text = line.split("//")[0]
        if match := re.match(r"^(bb\d+)(?:\((.*)\))?:", text):
            for index, value in enumerate(re.findall(r"(%\d+) : ", match[2] or "")):
                params[value] = match[1], index
        elif re.match(r"^\s+(?:br|cond_br) ", text):
            for block, arguments in re.findall(r"\b(bb\d+)\b(?:\(([^()]*)\))?", text):
                incoming[block].append(re.findall(r"%\d+", arguments))
        else:
            opaque.update(re.findall(r"\bbb\d+\b", re.sub(r'"[^"]*"', "", text)))
    return params, incoming, opaque


class SIL:
    def __init__(self, text: str) -> None:
        self.classes: dict[str, dict] = {}
        self.protocols: dict[str, bool] = {}
        self.vtables: dict[str, dict] = defaultdict(dict)
        self.witnesses: list = []  # (type, protocol, {member: implementation})
        self.applies: dict[str, list] = defaultdict(list)
        self.ends: set[str] = set()
        self.bodies: dict[str, tuple] = {}
        self.text = text
        table = None
        function, body, signature = None, [], ""
        for line in text.splitlines():
            if function:
                if line.startswith("} // end sil function"):
                    self.bodies[function] = (signature, body)
                    self.function(function, signature, body)
                    function = None
                else:
                    body.append(line)
            elif match := re.match(r"^sil [^@]*@(\$\S+) : \$(.*?) \{", line):
                function, signature, body = match[1], match[2], []
            elif match := re.match(r"^(?:@\S+ )*((?:(?:open|public|final) )*)class (\w+)(?:<.*?>)?(?: : ([^{]*))? \{", line):
                parent = re.sub(r"<.*", "", match[3].split(",")[0].strip()) if match[3] else None
                self.classes[match[2]] = {"open": "open" in match[1].split(), "parent": parent}
            elif match := re.match(r"^(?:@\S+ )*(public )?protocol (\w+)", line):
                self.protocols[match[2]] = bool(match[1])
            elif match := re.match(r"^sil_vtable (?:\[\w+\] )*(\w+) \{", line):
                table = self.vtables[match[1]]
            elif match := re.match(r"^sil_witness_table (?:\[\w+\] |\w+ )*(?:<.*> )?(\w+)(?:<.*?>)?: (\w+) module", line):
                table = {}
                self.witnesses.append((match[1], match[2], table))
            elif line == "}":
                table = None
            elif table is not None:
                if match := re.match(r"\s+(?:method )?#(\w+)\.([^:]+): .* : @(\$\w+)", line):
                    table[match[2]] = (match[1], match[3])

    def function(self, name: str, signature: str, body: list) -> None:
        types, defined = {}, {}
        for line in body:
            if match := re.match(r"^bb\d+\((.*)\):", line):
                for value, kind in re.findall(r"(%\d+) : \$([^,)]+(?:\.Type)?)", match[1]):
                    types[value] = kind
            elif match := re.match(r"^\s+(?:(%\d+)|\((%\d+), (%\d+)\)) = (.*)$", line):
                defined[match[1] or match[2]] = match[4]

        def follow(value: str) -> tuple[str | None, bool]:
            """(static type, whether the object was allocated in this function)."""
            for _ in range(20):
                text = defined.get(value, "")
                if match := re.match(r"(?:upcast|begin_borrow|move_value|copy_value|unchecked_ref_cast)(?: \[\w+\])* (%\d+)", text):
                    source = follow(match[1])
                    return source
                if match := re.match(r"alloc_ref(?: \[[^\]]*\])* \$(\w+)", text):
                    return match[1], True
                if match := re.match(r"apply (%\d+).*-> @owned (\w+)", text):
                    made = re.match(r"function_ref @\$\S+fC ", defined.get(match[1], ""))
                    return match[2], bool(made)
                if match := re.match(r"value_metatype \$@thick (\w+)", text):
                    return match[1], False
                break
            kind = types.get(value)
            if kind:
                kind = re.sub(r"<.*>|@\w+ |\.Type", "", kind)
            return kind, False

        params, incoming, opaque = block_arguments(body)
        # The instructions whose result is the object of their operand.
        FORWARDS = "upcast|begin_borrow|move_value|copy_value|unchecked_ref_cast|end_init_let_ref"

        def exact_types(value: str, seen: set) -> set | None:
            """The types of the objects that can be in a value, each exact, or None when one is not known.
            A block argument that is met again, in a cycle, adds nothing."""
            if value in params:
                if value in seen:
                    return set()
                seen.add(value)
                block, index = params[value]
                if block in opaque or not incoming.get(block):
                    return None
                found = set()
                for arguments in incoming[block]:
                    more = exact_types(arguments[index], seen) if index < len(arguments) else None
                    if more is None:
                        return None
                    found |= more
                return found
            if match := re.match(rf"(?:{FORWARDS})(?: \[\w+\])* (%\d+)",
                                 defined.get(value, "")):
                return exact_types(match[1], seen)
            kind, exact = follow(value)
            return {kind} if exact else None

        def joined_types(value: str) -> list | None:
            """The set of §9.2 for a receiver that is a block argument, also behind upcasts."""
            source = value
            while match := re.match(rf"(?:{FORWARDS})(?: \[\w+\])* (%\d+)",
                                    defined.get(source, "")):
                source = match[1]
            return sorted(exact_types(source, set()) or ()) or None if source in params else None

        generics = dict(re.findall(r"(\w+) : (\w+)", signature.split(">", 1)[0])) if signature.find("<") >= 0 else {}
        if match := re.search(r"<([^<>]* where [^<>]*)>", signature):
            generics = dict(re.findall(r"(\w+) : (\w+)", match[1]))
        for line in body:
            text = line.strip()
            match = re.match(r"^(?:(?:%\d+|\([%\d, ]+\)) = )?(apply|try_apply|begin_apply|end_apply|abort_apply)\b(.*)$", text)
            if not match:
                continue
            where = re.search(r'loc (?:\* )?"([^"]*)":(\d+):(\d+)', text)
            where = (where[1].split("/")[-1], int(where[2]), int(where[3])) if where else (None, 0, 0)
            if match[1] in ("end_apply", "abort_apply"):
                self.ends.add(name)
                continue
            callee = re.match(r"(?: \[\w+\])* (%\d+)", match[2])
            if not callee:
                continue
            definition = defined.get(callee[1], "")
            kind = match[2].split(" : $", 1)[-1].split(", loc ")[0]
            entry = {"where": where, "async": "@async" in kind, "throws": "@error" in kind or match[1] == "try_apply"}
            if found := re.match(r"(class_method|super_method) (%\d+), #(\w+)\.(\S+) :", definition):
                static, exact = follow(found[2])
                entry.update(form="class", named=found[3], member=found[4], static=static, exact=exact,
                             operand=found[2])
                if found[1] == "class_method" and (types_in := joined_types(found[2])):
                    entry["types"] = types_in
            elif found := re.match(r"witness_method \$(.*?), #(\w+)\.(\S+) :", definition):
                operand = found[1]
                if existential := re.search(r"\bany (\w+)", operand):
                    constraint = existential[1]
                else:
                    constraint = generics.get(operand.split()[-1])
                # An existential that this function filled itself fixes the type.
                concrete = None
                operand_value = re.search(r", (%\d+) : \$\*?@opened", definition)
                opened = defined.get(operand_value[1], "") if operand_value else ""
                if source := re.match(r"open_existential_addr \w+ (%\d+) to ", opened):
                    filled = [m[1] for row in body if (m := re.search(
                        rf"init_existential_addr {source[1]}, \$(\w+)", row))]
                    if len(filled) == 1:
                        concrete = filled[0]
                entry.update(form="witness", named=found[2], member=found[3], static=constraint, operand=operand,
                             exact=concrete is not None, concrete=concrete)
            elif definition.startswith(("function_ref", "dynamic_function_ref", "prev_dynamic_function_ref", "builtin")):
                continue
            else:
                entry.update(form="value", convention="c" if "@convention(c)" in kind else "swift")
            self.applies[name].append(entry)

    def thunk(self, method: str, described: str) -> dict | None:
        """The declaration behind a dispatch thunk: by the method's symbol for a class, by name for a protocol."""
        entry = {"where": None, "throws": "KF" in method, "exact": False}
        for name, table in self.vtables.items():
            for member, (declared, symbol) in table.items():
                if symbol == method and declared == name:
                    return {**entry, "form": "class", "named": name, "static": name, "member": member}
        match = re.match(r"dispatch thunk of (?:async )?(?:static )?\w+\.(\w+)\.(\w+)(?:\.(getter|setter|modify))?", described)
        if match and match[1] in self.protocols:
            member = match[2] + (f"!{match[3]}" if match[3] else "")
            return {**entry, "form": "witness", "named": match[1], "static": match[1], "member": member}
        return None

    def descendants(self, root: str) -> list[str]:
        found = [root]
        for name, entry in self.classes.items():
            if entry["parent"] == root:
                found += self.descendants(name)
        return found

    def targets(self, apply: dict) -> tuple[str, str, list, bool]:
        """(base type, declaration, implementation symbols, closed)."""
        member = apply["member"]
        if apply["form"] == "class":
            base = apply["named"]
            if apply["static"] in self.descendants(base):
                base = apply["static"]
            declared = self.vtables.get(base, {}).get(member)
            if declared is None:
                raise KeyError(f"no vtable entry {base}.{member}")
            reached = [base] if apply["exact"] else self.descendants(base)
            # §9.2: the exact types that reach a block argument; one that is no subclass of the base changes nothing.
            joined = set(apply.get("types", ()))
            if joined and joined <= set(self.descendants(base)):
                reached = [name for name in self.descendants(base) if name in joined]
            else:
                joined = set()
            found = []
            for name in reached:
                entry = self.vtables.get(name, {}).get(member)
                if entry and entry[0] == declared[0] and entry[1] not in found:
                    found.append(entry[1])
            closed = apply["exact"] or bool(joined) or not any(self.classes[name]["open"] for name in reached)
            return base, f"{declared[0]}.{member}", found, closed
        protocol = apply["named"]
        constraint = apply["static"] or protocol
        allowed = {kind for kind, name, _ in self.witnesses if name == constraint}
        found = []
        if apply["exact"]:
            allowed &= {apply["concrete"]}
        for kind, name, table in self.witnesses:
            if name == protocol and kind in allowed and member in table and table[member][1] not in found:
                found.append(table[member][1])
        return constraint, f"{protocol}.{member}", found, apply["exact"] or not self.protocols.get(protocol, True)


# ---------------------------------------------------------------- what the callers pass
def unknown(why: str, function: str, detail: str = "") -> tuple:
    """A way in that the SIL walk does not settle, with its cause."""
    return ("?", (why, function, detail))


UNSETTLED = "a caller passes something that the SIL does not settle"
ENTRY = "an entry other than a direct call"
UNCALLED = "a function that nothing calls"


class Callers:
    """What every caller of a function of the module passes, followed through the SIL. A value is a set of
    (type, exact); an item from unknown() in it says that some way in is not settled."""

    def __init__(self, sil: SIL, stacks: bool = False) -> None:
        self.sil = sil
        # For the stacks images: a public function is a way in from another image, and a substitution
        # without a type parameter or an opened type is a known type, generic or nested ones too.
        self.stacks = stacks
        self.public = set(re.findall(r"^sil (?!hidden |private |shared )(?:\[[^\]]*\] )*@(\$\S+)",
                                     sil.text, re.M)) if stacks else set()
        self.functions = {}
        self.sites = defaultdict(list)  # callee -> [(caller, substitutions, arguments)]
        self.escapes = defaultdict(set)  # function -> {(how, where)}
        # A scope of the debug information names its function without being a way into it.
        named = Counter(re.findall(r"@(\$[\w$.]+)", "\n".join(
            line for line in sil.text.splitlines() if not line.startswith("sil_scope "))))
        refs = Counter()
        for name, (signature, body) in sil.bodies.items():
            defined, blocks, branches = {}, {}, defaultdict(list)
            for line in body:
                if match := re.match(r"^(bb\d+)(?:\((.*)\))?:", line):
                    blocks[match[1]] = re.findall(r"(%\d+) : ", match[2] or "")
                elif match := re.match(r"^\s+(?:(%\d+)|\((%\d+), (%\d+)\)) = (.*)$", line):
                    defined[match[1] or match[2]] = match[4]
                if match := re.match(r"^\s+br (bb\d+)\((.*?)\)", line):
                    branches[match[1]].append(re.findall(r"%\d+", match[2]))
            generics = []
            if match := re.search(r"<([^()]*?)(?: where [^()]*)?> \(", signature):
                generics = [item.split(":")[0].strip() for item in match[1].split(",")]
            self.functions[name] = {"defined": defined, "blocks": blocks, "branches": branches, "generics": generics,
                                    "method": "@convention(method)" in signature}
            references = {value: text.split()[1][1:] for value, text in defined.items()
                          if text.startswith("function_ref @")}
            refs.update(references.values())
            for line in body:
                text = line.split("//")[0]
                applied = re.match(r"^\s+(?:%\d+ = |\([%\d, ]+\) = )?(?:try_apply|apply|begin_apply)(?: \[\w+\])* "
                                   r"(%\d+)(<.*?>)?\((.*?)\)", text)
                partial = None
                if not applied:
                    # The forwarder of a partial application with stated types passes those types on.
                    partial = re.match(r"^\s+%\d+ = partial_apply(?: \[\w+\])* (%\d+)(<.*>)\((.*?)\)", text)
                    applied = partial
                if applied and applied[1] in references:
                    substitutions = [item.strip() for item in split(applied[2][1:-1])] if applied[2] else []
                    arguments = None if partial else re.findall(r"%\d+", applied[3])
                    self.sites[references[applied[1]]].append((name, substitutions, arguments))
                    text = text.replace(applied[1], "", 1)
                if re.match(r"^\s+(debug_value|strong_re|release_value|retain_value)", text):
                    continue
                for value, callee in references.items():
                    if re.search(rf"{value}(?!\d)", text) and not text.lstrip().startswith(f"{value} = "):
                        how = "closure or function value"
                        self.escapes[callee].add((how, name))
                if "keypath $" in text:
                    for callee in re.findall(r"@(\$[\w$.]+)", text):
                        self.escapes[callee].add(("key path", name))
        # A name that stands anywhere else, such as in a table, is a way in.
        for name in self.functions:
            if named[name] > refs[name] + 1 and not self.escapes.get(name):
                self.escapes[name].add(("table", ""))

    def generic(self, name: str, parameter: str, seen: frozenset = frozenset()) -> set:
        function = self.functions.get(name)
        if function is None or parameter not in function["generics"]:
            return {unknown(UNSETTLED, name, f"no type parameter {parameter}")}
        if (name, parameter) in seen:
            return set()
        seen = seen | {(name, parameter)}
        index, found = function["generics"].index(parameter), set()
        for caller, substitutions, _ in self.sites.get(name, []):
            item = substitutions[index] if index < len(substitutions) else "?"
            if item in self.functions[caller]["generics"]:
                found |= self.generic(caller, item, seen)
            elif (re.fullmatch(r"[A-Za-z_][\w.]*(?:<[\w., <>]*>(?:\.\w+)?)?", item)
                  and not re.search(r"\b[TUV]\b", item)) if self.stacks else re.fullmatch(r"\w+", item):
                found.add((item, True))
            else:
                item = "of an opened existential" if item.startswith("@opened") else item
                found.add(unknown(UNSETTLED, caller, f"the substitution {item}"))
        return found | self.entries(name)

    def entries(self, name: str) -> set:
        found = {unknown(ENTRY, name, f"{how} in {where}" if where else how)
                 for how, where in self.escapes.get(name, ())}
        if name in self.public:
            found.add(unknown(ENTRY, name, "public"))
        if not self.sites.get(name) and not found:
            found.add(unknown(UNCALLED, name))
        return found

    def argument(self, name: str, index: int, seen: frozenset = frozenset()) -> set:
        if (name, index) in seen:
            return set()
        seen = seen | {(name, index)}
        found = set()
        for caller, _, arguments in self.sites.get(name, []):
            if arguments is None:
                found.add(unknown(ENTRY, name, f"partial application in {caller}"))
                continue
            found |= self.value(caller, arguments[index], seen) if index < len(arguments) \
                else {unknown(UNSETTLED, caller, "no such argument")}
        return found | self.entries(name)

    def origin(self, name: str, value: str) -> tuple[str, str]:
        """The value behind casts and borrows."""
        defined = self.functions[name]["defined"]
        while match := re.match(r"(?:upcast|begin_borrow|move_value|copy_value|unchecked_ref_cast|end_init_let_ref)(?: \[\w+\])* (%\d+)",
                                defined.get(value, "")):
            value = match[1]
        return value, defined.get(value, "")

    def parameter(self, name: str, value: str) -> int | None:
        value, _ = self.origin(name, value)
        entry = self.functions[name]["blocks"].get("bb0", [])
        return entry.index(value) if value in entry else None

    def field(self, name: str, value: str, struct: str, member: str, seen: frozenset) -> set:
        """The field of a struct value: the operand that built it, followed through the arguments."""
        value, text = self.origin(name, value)
        declared = re.search(rf"^(?:@\w+ )*struct {struct} \{{\n(.*?)^\}}", self.sil.text, re.M | re.S)
        members = re.findall(r"^  @_hasStorage[^\n]*?(?:var|let) (\w+):", declared[1], re.M) if declared else []
        unsettled = {unknown(UNSETTLED, name, f"the field {struct}.{member}")}
        if member not in members:
            return unsettled
        if match := re.match(rf"struct \${struct} \((.*?)\)", text):
            return self.value(name, re.findall(r"%\d+", match[1])[members.index(member)], seen)
        if match := re.match(r"apply (%\d+)\((.*?)\)", text):  # an initializer that builds the struct from an argument
            callee = re.match(r"function_ref @(\$\S+fC) ", self.functions[name]["defined"].get(match[1], ""))
            inner = self.functions.get(callee[1]) if callee else None
            built = [re.match(rf"struct \${struct} \((.*?)\)", item) for item in inner["defined"].values()] if inner else []
            if built := [item for item in built if item]:
                index = self.parameter(callee[1], re.findall(r"%\d+", built[0][1])[members.index(member)])
                if index is not None:
                    return self.value(name, re.findall(r"%\d+", match[2])[index], seen)
            return unsettled
        index = self.parameter(name, value)
        if index is None:
            return unsettled
        if (name, index, member) in seen:
            return set()
        seen = seen | {(name, index, member)}
        found = set()
        for caller, _, arguments in self.sites.get(name, []):
            found |= self.field(caller, arguments[index], struct, member, seen) if arguments else unsettled
        return found | self.entries(name)

    def value(self, name: str, value: str, seen: frozenset) -> set:
        function = self.functions[name]
        value, text = self.origin(name, value)
        unsettled = {unknown(UNSETTLED, name, text.split(",")[0] or f"the block argument {value}")}
        if match := re.match(r"struct_extract (%\d+), #(\w+)\.(\w+)", text):
            return self.field(name, match[1], match[2], match[3], seen)
        if match := re.match(r"alloc_ref(?: \[[^\]]*\])* \$(\w+)", text):
            return {(match[1], True)}
        if match := re.match(r"metatype \$@thick (\w+)\.Type", text):
            return {(match[1], True)}
        if match := re.match(r"value_metatype \$@thick [\w.]+, (%\d+)", text):
            return self.value(name, match[1], seen)
        if match := re.match(r"apply (%\d+).*-> @owned (\w+)", text):
            called = function["defined"].get(match[1], "")
            made = re.match(r"function_ref @\$\S+fC ", called)
            # An initializer of a class (fc) gets the new object as its last argument and returns the same object.
            passed = re.match(r"apply %\d+\((?:.*, )?(%\d+)\)", text)
            if passed and re.match(r"function_ref @\$\S+cfc ", called):
                return self.value(name, passed[1], seen)
            return {(match[2], True)} if made else unsettled
        for block, arguments in function["blocks"].items():
            if value not in arguments:
                continue
            index = arguments.index(value)
            if block == "bb0":
                if function["method"] and index == len(arguments) - 1:  # self: its class or one below it
                    found = re.search(rf"{value} : (?:@\w+ )*\$(?:@thick )?(\w+)", "\n".join(self.sil.bodies[name][1]))
                    return {(found[1], False)} if found else unsettled
                return self.argument(name, index, seen)
            sources = function["branches"].get(block)
            if not sources:
                return unsettled
            return set().union(*(self.value(name, items[index], seen) for items in sources))
        return unsettled


def split(text: str) -> list[str]:
    """The items of a list of substitutions."""
    found, depth, item = [], 0, ""
    for character in text:
        depth += (character in "<([") - (character in ">)]")
        if character == "," and not depth:
            found.append(item)
            item = ""
        else:
            item += character
    return found + [item]


# ---------------------------------------------------------------- open switches
def open_switches(folder: Path, name: str) -> list[dict]:
    """The tables of jumps that no check and no clamp bounds, with the branch that reads each."""
    linked = static_truth.Linked(folder / f"{name}.map", folder / f"{name}.full")
    twin = static_truth.Twin(folder / f"{name}.full")
    tables = {record["address"]: record for record in static_truth.jump_tables(folder, name, linked, twin)}
    found = []
    for function in static_truth.assembly(folder / f"{name}.s")[0]:
        words = function["words"]
        for at, text in enumerate(words):
            if not (match := re.fullmatch(r"adrp (x\d+), (lJTI\w+)@PAGE", text)):
                continue
            later = words[at + 1:]
            load = next(i for i, word in enumerate(later) if re.match(r"ldr[bhs]*[bhw]? [wx]\d+, \[x\d+, [wx]\d+", word))
            jump = next(i for i in range(load + 1, len(later)) if later[i].startswith("br "))
            record = tables[hex(linked.names[match[2]])]
            if record["checked"] or record.get("clamped"):
                continue
            branch = linked.names[function["symbol"]] + 4 * (at + 1 + jump)
            found.append({"address": hex(branch), "function": function["symbol"][1:], "table": record["address"],
                          "count": record["count"], "width": record["stride"],
                          "cases": sorted({item[1] for item in record["references"]}, key=lambda a: int(a, 16))})
    return sorted(found, key=lambda item: int(item["address"], 16))


# ---------------------------------------------------------------- one image
def image_truth(folder: Path, name: str, target: str, level: str) -> dict:
    origins = name.startswith(("origins-", "kept-", "types-"))
    stacks = name.startswith("stacks-") or origins
    twin = folder / f"{name}.full"
    linked = tables_truth.Linked(folder / f"{name}.map", twin)
    text = (folder / f"{name}.ll").read_text(errors="replace")
    ir = IR(text, tables_truth.Module(text), origins)
    sil = SIL((folder / f"{name}.sil").read_text(errors="replace"))
    if name.startswith("suspended-"):
        Contexts(ir, text).apply(text.split("\n"))
    tables = tables_truth.image_truth(folder, name)["tables"]
    code = [(start, start + size) for start, size, segment, section in linked.sections
            if (segment, section) == ("__TEXT", "__text")]
    found, jumps, probes = branches(twin, code, linked.targets)
    spans = line_table(folder / f"{name}.dSYM")
    exact_calls = relabel(folder, name, text, ir, target, level)
    functions = sorted({address: symbol for address, symbol in sorted(linked.symbols, reverse=True)
                        if any(low <= address < high for low, high in code)
                        and symbol.startswith("_") and not symbol.startswith("ltmp")}.items())

    def function_of(address: int):
        return max((item for item in functions if item[0] <= address), default=(None, None))

    def line_of(address: int):
        return next(((f, line, column) for low, high, f, line, column in spans if low <= address < high), (None, 0, 0))

    def address_of(symbol: str) -> str | None:
        address = linked.names.get("_" + symbol)
        return None if address is None else hex(address)

    # (offset, target) pairs that the tables of the image hold, and the value witnesses by offset.
    held, witnesses = set(), defaultdict(set)
    for table in tables:
        for slot in table["slots"]:
            held.add((slot[0], slot[1]))
            if table["kind"] == "valueWitnessTable" and slot[2]:
                witnesses[slot[0]].add((slot[1], slot[2].removeprefix("_")))
        for row in table.get("methods", []):
            held.add((row["offset"], row["implementationAddress"]))

    plain_names = sorted({"_" + base_function(symbol[1:]) for _, symbol in functions if symbol.startswith("_$s")})
    plain = dict(zip(plain_names, tool("swift-demangle", stdin="\n".join(plain_names) + "\n").splitlines()))

    def value_tables() -> dict:
        """The value witnesses in the image of each struct and enum of this module: {type: {offset: symbol}}.
        A type whose metadata points to a table of the runtime has none here, nor has one that comes from C: its
        metadata is one record for all images, so its table can be that of another one."""
        text = (folder / f"{name}.ll").read_text()
        bodies = dict(re.findall(r'^@"(\$s[^"]+WV)" = [^{]*\{ (.*) \}, align \d+$', text, re.M))
        found = {}
        for length, rest, table in re.findall(r'^@"\$s(?:7Callers|12CallersFromC|6Stacks|7Origins)(\d+)([^"]+)Mf" = [^{]*<\{[^{}]*\}> <\{ ptr null, '
                                              r'ptr @"?([^",]+)"?', text, re.M):
            if rest[int(length):] in ("V", "O") and table in bodies:
                items = re.findall(r'(ptr|i\d+) (?:@"?([^",]+)"?|[^,]+)', bodies[table])
                found[rest[:int(length)]] = {8 * index: symbol for index, (kind, symbol) in enumerate(items)
                                             if kind == "ptr" and symbol}
        return found

    types = value_tables() if stacks or name.startswith("callers-") else {}

    def type_of(symbol: str) -> str | None:
        """The name of the nominal type whose value witness, metadata or metadata accessor the symbol is."""
        text = tool("swift-demangle", stdin="_" + symbol + "\n").strip()
        match = re.match(r"(?:.* value witness for|type metadata accessor for|(?:full )?type metadata for) "
                         r"(?:[\w$]+\.)+?(\w+)(?:<.*>)?$", text)
        return match[1] if match else None

    def stated(record: dict, sources: set) -> None:
        """What the pointer of the table says about the type, when every candidate call agrees."""
        if stacks:
            record["_sources"] = sorted(map(list, sources), key=str)
        source = next(iter(sources)) if len(sources) == 1 else ("other", "the candidate calls differ")
        if record["table"] == "valueWitness":
            if source[0] in ("own", "accessor", "symbol") and (found := type_of(source[1])):
                record.update(baseType=found, exactType=True)
            elif source[0] == "argument":
                record.update(genericArgument=True, offset=source[1])
            elif source[0] != "parameter":
                unsettled.append((record["address"], source))
        elif record["table"] == "protocolWitness" and source[0] == "argument":
            record.update(genericArgument=True, offset=source[1])

    unsettled = []
    machine = defaultdict(list)
    for address, mnemonic in found:
        start, symbol = function_of(address)
        machine[symbol].append((address, mnemonic, start, line_of(address)))

    dispatched: dict[int, dict] = {}  # IR call id -> the SIL apply that it was tied to
    # The client is a library. Its exported functions can have callers outside the image,
    # while a hidden extension method can take a smaller set than the protocol allows.
    library = stacks or name.startswith("client-")
    callers = Callers(sil, library) if library or name.startswith("callers-") else None

    def passed(record: dict, calls: list) -> dict | None:
        """What the callers pass, when the table of this dispatch comes from an argument of its function."""
        function = base_function(record["function"])
        if function not in callers.functions:
            return None
        applies = [dispatched.get(c["id"]) for c in calls]
        if record["table"] == "valueWitness":
            names = {c["source"][1][1:] for c in calls if c["source"][0] == "parameter"}
            if len(names) != 1 or len({c["source"] for c in calls}) != 1:
                return None
            parameter = next(iter(names))
            if parameter not in callers.functions[function]["generics"]:
                return None
            kind, apply, found = "types", None, callers.generic(function, parameter)
        else:
            if not applies or None in applies:
                return None
            apply = applies[0]
            if apply["form"] == "witness":
                parameter = apply["operand"].lstrip("$")
                if parameter not in callers.functions[function]["generics"]:
                    return None
                kind, found = "conformances", callers.generic(function, parameter)
            else:
                index = callers.parameter(function, apply["operand"])
                if index is None:
                    value, text = callers.origin(function, apply["operand"])
                    inner = re.match(r"value_metatype \$@thick [\w.]+, (%\d+)", text)
                    index = callers.parameter(function, inner[1]) if inner else None
                subject = None
                if index is None:  # a field of an argument
                    _, text = callers.origin(function, apply["operand"])
                    extract = re.match(r"struct_extract (%\d+), ", text)
                    index = callers.parameter(function, extract[1]) if extract else None
                    subject = apply["operand"]
                if index is None:
                    return None
                entry = callers.functions[function]["blocks"]["bb0"]
                is_self = callers.functions[function]["method"] and index == len(entry) - 1
                parameter = "self" if is_self else index
                kind, found = "classes", callers.value(function, subject or entry[index], frozenset())
        known = sorted(item for item in found if item[0] != "?")
        causes = sorted(item[1] for item in found if item[0] == "?")
        targets, missing = set(), []
        for type_name, exact in known:
            if kind == "types":
                symbol = types.get(type_name, {}).get(record["slotOffset"])
                if symbol and (address := address_of(symbol)):
                    targets.add((address, symbol))
                else:
                    missing.append(type_name)
            else:
                chosen = dict(apply, exact=exact, concrete=type_name) if kind == "conformances" \
                    else dict(apply, static=type_name, exact=exact)
                symbols = sil.targets(chosen)[2]
                targets |= {(address_of(symbol), symbol) for symbol in symbols}
                if not symbols:
                    missing.append(type_name)
        if not known and not causes:
            causes = [(UNCALLED, function, "no caller gives a value")]
        return {"argument": parameter, "kind": kind, "list": [{"type": t, "exact": e} for t, e in known],
                "complete": not causes and bool(known), "targets": sorted(map(list, targets), key=str),
                **({"incompleteBecause": [{"why": why, "function": where.removeprefix("$"),
                                           **({"detail": detail} if detail else {})} for why, where, detail in causes]}
                   if causes else {}),
                # The table of these is not in the image: the call also reaches a target outside it.
                **({"outsideImage": missing} if missing else {})}

    def classify(symbol: str, call: dict) -> dict:
        """The truth of one IR call, or {"gap": reason}."""
        function = base_function(symbol[1:])
        origin = call["origin"]
        applies = sil.applies.get(function, [])
        here = [a for a in applies if a["where"] == call["where"]] or \
               [a for a in applies if a["where"][:2] == call["where"][:2] and call["where"][1]]
        if not here and not call["where"][1] and len(applies) == 1:
            here = applies
        base = {"self": call["self"], "error": call["error"], "chain": chain_of(origin)}
        if function.endswith("Tj") and not re.search(r"T[QY]\d+_$", symbol) and not here and value_witness(origin) is None:
            found = sil.thunk(function[:-2], plain.get("_" + function, ""))
            if found:
                here = applies = [found]
                found["async"] = origin[0] == "async"
                base["dispatchThunk"] = True
        offset = value_witness(origin)
        if offset is not None:
            if offset not in VALUE_WITNESSES:
                return {"gap": f"value witness at an unknown offset {offset}"}
            return {**base, "throughSlot": True, "table": "valueWitness", "declaration": VALUE_WITNESSES[offset],
                    "baseType": None, "slotOffset": offset, "async": False, "throws": False, "exactType": False,
                    "closed": False,
                    "targets": sorted([a, s] for a, s in witnesses.get(offset, ()))}
        if origin[0] == "async" and origin[1][0] == "constant":
            return {**base, "throughSlot": False, "table": None, "kind": "asyncDirect", "async": True,
                    "throws": "K" in function[-5:]}
        slot_like = origin[0] == "async" and origin[1][0] == "load" or origin[0] == "load"
        # A slot of an async method leads to a record, never to the function itself.
        slots = [a for a in here if a["form"] in ("class", "witness") and a["async"] == (origin[0] == "async")
                 and (a["async"] or not call["musttail"])]
        values = [a for a in here if a["form"] == "value"]
        if slot_like and slots and not values:
            if len({(a["form"], a["named"], a["member"], a["static"], a["exact"]) for a in slots}) != 1:
                return {"gap": "two slot calls at one source place"}
            apply = slots[0]
            if len({tuple(a.get("types", ())) for a in slots}) != 1:  # the applies differ in what reaches them
                apply = {key: value for key, value in apply.items() if key != "types"}
            dispatched[call["id"]] = apply
            load = origin[1] if origin[0] == "async" else origin
            if load[2] is None:
                return {"gap": "slot offset is not a constant in the IR"}
            try:
                kind, declaration, symbols, closed = sil.targets(apply)
            except KeyError as error:
                return {"gap": str(error.args[0])}
            targets, checked = [], True
            for target in symbols:
                entry = target + "Tu" if apply["async"] else target
                address = address_of(entry)
                if (load[2], address) not in held:
                    checked = False
                targets.append([address_of(target), target])
            if not checked and apply["form"] == "class":
                return {"gap": f"no table of the image holds the targets of {declaration} at offset {load[2]}"}
            return {**base, "throughSlot": True,
                    "table": "classMetadata" if apply["form"] == "class" else "protocolWitness",
                    "declaration": declaration, "baseType": kind, "slotOffset": load[2], "async": apply["async"],
                    "throws": apply["throws"], "exactType": apply["exact"], "closed": closed,
                    "targets": sorted(targets, key=str), "offsetInTables": checked}
        unslotted = {**base, "throughSlot": False, "table": None}
        if values and not slots:
            return {**unslotted, "kind": "cFunctionPointer" if values[0]["convention"] == "c" else "functionValue",
                    "async": values[0]["async"], "throws": values[0]["throws"]}
        if origin[0] == "result" and function in sil.ends and not values:
            return {**unslotted, "kind": "coroutineResume"}
        if call["musttail"] and origin[0] == "load" and not slots and not values and re.search(r"Ya|T[QY]\d+_$", symbol):
            return {**unslotted, "kind": "asyncReturn"}
        if ".resume." in symbol and function in sil.ends and not slots and not values:
            return {**unslotted, "kind": "coroutineResume"}
        return {"gap": f"not explained: callee {origin[0]}, {len(slots)} slot and {len(values)} value applies"}

    records, gaps = [], []
    ties: dict[int, list] = {}
    for symbol in sorted(machine, key=lambda item: machine[item][0][0]):
        calls = ir.calls.get(symbol[1:], [])
        for address, mnemonic, start, where in machine[symbol]:
            candidates = [c for c in calls if c["id"] == exact_calls.get(address)] or \
                         [c for c in calls if c["where"] == where] or \
                         [c for c in calls if where[1] and c["where"][:2] == where[:2]] or \
                         (calls if len(calls) == len(machine[symbol]) else [])
            ties[address] = candidates
            if address in probes:
                head = {"address": hex(address), "branch": mnemonic, "function": symbol[1:], "start": hex(start),
                        "line": [where[0], where[1], where[2]], "tiedBy": "code",
                        "demangled": plain.get("_" + base_function(symbol[1:]), symbol)}
                records.append({**head, "throughSlot": False, "table": None, "kind": "stackProbe", "chain": []})
                continue
            truths = {json.dumps(classify(symbol, c), sort_keys=True) for c in candidates}
            head = {"address": hex(address), "branch": mnemonic, "function": symbol[1:],
                    "start": hex(start), "line": [where[0], where[1], where[2]],
                    "demangled": plain.get("_" + base_function(symbol[1:]), symbol),
                    "tiedBy": "call" if address in exact_calls else "line"}
            if len(truths) != 1:
                reason = ("branch of a function that the machine outliner made" if symbol.startswith("OUTLINED_")
                          else "no IR call can be tied to this branch") if not truths else \
                    f"{len(truths)} different IR calls at one source place"
                if re.search(r"Tm$", symbol):
                    reason = "a merged function serves more than one source function"
                gaps.append({**head, "reason": reason})
                continue
            truth = json.loads(truths.pop())
            if "gap" in truth:
                reason = "a merged function serves more than one source function" if symbol.endswith("Tm") else truth["gap"]
                gaps.append({**head, "reason": reason})
                continue
            record = {**head, **truth}
            if record.get("throughSlot"):
                stated(record, {c["source"] for c in candidates})
                if origins:
                    record["_came"] = sorted({c["came"] for c in candidates})
                    if record.get("table") == "valueWitness":
                        record["sizedBlock"] = any(c["sized"] for c in candidates)
                if callers and (given := passed(record, candidates)):
                    record["passed"] = given
            records.append(record)
    for address, source in unsettled:
        print(f"{name} {address}: the type is not settled: {source}", file=sys.stderr)
    lost = sorted([symbol, len(calls)] for symbol, calls in ir.calls.items() if "_" + symbol not in machine)
    document = {"image": name, "openSwitches": open_switches(folder, name),
                "records": sorted(records, key=lambda r: int(r["address"], 16)),
                "gaps": sorted(gaps, key=lambda r: int(r["address"], 16)),
                "jumpTables": [hex(address) for address, _ in jumps], "irCallsWithoutBranch": lost}
    signed, unsigned = signed_branches(ir, machine, ties, exact_calls, probes | pointer_probes(twin))
    if signed or unsigned:
        document["signing"], document["signingGaps"] = signed, unsigned
    if not name.startswith(("closures-", "passing-", "restored-")):
        return document
    probes_through_pointer(twin, document)
    document = closure_records(folder, name, document, ties, linked)
    return document if name.startswith("closures-") else passing_records(folder, name, document, ties)


# ---------------------------------------------------------------- the stacks images
# A value witness record of these images also says where the metadata comes from, which types can arrive and
# which values went through the frame (README, "Stacks images").
# The register of the metadata is that of the last argument of the witness, which its role fixes.
REGISTER = {"destroy": "x1", "getEnumTag": "x1", "destructiveProjectEnumData": "x1",
            "initializeBufferWithCopyOfBuffer": "x2", "initializeWithCopy": "x2", "assignWithCopy": "x2",
            "initializeWithTake": "x2", "assignWithTake": "x2", "getEnumTagSinglePayload": "x2",
            "destructiveInjectEnumTag": "x2", "storeEnumTagSinglePayload": "x3"}
SHARED = "a type imported from C: the runtime keeps one metadata record of it for all images"
GENERIC = {"Optional", "Array", "Pair"}
OUTSIDE = {"Date": "Foundation.Date", "URL": "Foundation.URL", "UUID": "Foundation.UUID",
           "Int": "Swift.Int", "String": "Swift.String", "JSONDecoder": "Foundation.JSONDecoder",
           "JSONDecoder.KeyDecodingStrategy": "Foundation.JSONDecoder.KeyDecodingStrategy"}


def wide(register: str) -> str:
    return "x" + register[1:] if register[0] == "w" else register


class Frame:
    """The code of one function, traced backward in a straight line from a call. What the line does not settle,
    such as a value that reaches the call over a join, is left unsettled and not guessed."""

    def __init__(self, code: list) -> None:
        self.code = code  # (address, mnemonic, operands)
        # x19 names the frame only where the function makes it its base pointer.
        based = any(mnemonic == "mov" and ops == "x19, sp" for _, mnemonic, ops in code)
        self.frame = ("sp", "x29", "x19") if based else ("sp", "x29")
        self.joins = {int(m[1], 16) for _, mnemonic, ops in code
                      if re.match(r"(b|b\..+|cbn?z|tbn?z)$", mnemonic) and (m := re.search(r"0x([0-9a-f]+)", ops))}

    def defined(self, register: str, index: int):
        """(index, mnemonic, operands) of the word before `index` that wrote the register."""
        for at in range(index - 1, -1, -1):
            address, mnemonic, ops = self.code[at]
            if self.code[at + 1][0] in self.joins:
                return None
            if mnemonic.startswith("bl") and int(register[1:]) < 19:
                return None
            if mnemonic in ("b", "br", "ret"):
                return None
            parts = [wide(item.strip()) for item in ops.split(",") if item.strip()] or [""]
            if mnemonic.startswith(("str", "stur", "stp", "cmp", "cb", "tb", "bl")) or mnemonic.startswith("b."):
                continue
            if parts[0] == register or mnemonic.startswith("ldp") and parts[1:2] == [register]:
                return at, mnemonic, ops
        return None

    def stores(self, slot: tuple, index: int) -> list:
        found = []
        for address, mnemonic, ops in self.code[:index]:
            match = re.match(r"(.*?), \[(\w+)(?:, #(-?0x[0-9a-f]+|-?\d+))?\]", ops)
            if not match or not mnemonic.startswith(("str", "stur", "stp")) or match[2] != slot[0]:
                continue
            offset = int(match[3] or "0", 0)
            if slot[1] in ((offset, offset + 8) if mnemonic == "stp" else (offset,)):
                found = [hex(address)]  # the last one on the line
        return found

    def trace(self, register: str, index: int, value: str, kept: list, depth: int = 0) -> str | None:
        """Follow the value of a register back through moves; note a reload from the frame. Returns the
        register that a load from memory other than the frame took it from, "" at another source, else None."""
        found = self.defined(register, index)
        if found is None or depth > 12:
            return None
        at, mnemonic, ops = found
        if match := re.match(r"mov$", mnemonic) and re.match(r"[xw]\d+, ([xw]\d+)$", ops):
            return self.trace(wide(match[1]), at, value, kept, depth + 1)
        if mnemonic.startswith(("aut", "pac", "xpac")):
            return self.trace(register, at, value, kept, depth + 1)
        if mnemonic.startswith(("ldr", "ldur", "ldp")) and (
                match := re.search(r"\[(\w+)(?:, #(-?0x[0-9a-f]+|-?\d+))?\]", ops)):
            offset = int(match[2] or "0", 0)
            if mnemonic == "ldp" and wide(ops.split(",")[1].strip()) == register:
                offset += 8
            if match[1] in self.frame:
                stores = self.stores((match[1], offset), at)
                if not stores:
                    return None
                kept.append({"value": value, "slot": [match[1], offset], "stores": stores,
                             "load": hex(self.code[at][0])})
                return ""
            return match[1]
        return ""

    def kept(self, address: int, register: str) -> list | None:
        index = next((i for i, item in enumerate(self.code) if item[0] == address), None)
        if index is None or not self.code[index][1].startswith("bl"):
            return None
        kept: list = []
        target = self.code[index][2].split(",")[0]
        table = self.trace(target, index, "target", kept)
        metadata = self.trace(register, index, "type", kept)
        if table:
            found = self.defined(target, index)
            typed = self.trace(table, found[0] if found else index, "table", kept)
            if typed is None:
                return None
        if table is None or metadata is None:
            return None
        return [item for i, item in enumerate(kept) if item not in kept[:i]]


def frames(folder: Path, name: str) -> list:
    found, code = [], []
    for line in tool("llvm-objdump", "-d", "--no-show-raw-insn", str(folder / f"{name}.full")).splitlines():
        if re.match(r"^[0-9a-f]+ <(?!ltmp)", line):
            code = []
            found.append(code)
        elif match := re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)$", line):
            code.append((int(match[1], 16), match[2], re.split(r"\s+[;<]", match[3])[0].strip()))
    return [Frame(item) for item in found if item]


def element(module: str, written: str, own_tables: set, classes: set, values: set, foreign: set) -> dict:
    """One type: where its table is, and whether it is generic or nested in a generic type."""
    text = re.sub(rf"\b(?:{module}|Foundation|Swift|__C)\.", "", written)
    if text in foreign:
        return {"type": f"__C.{text}", "kind": "imported", "table": "shared", "generic": False}
    generic = bool(re.search(r"[<\[?]", text)) or text.split(".")[0] in GENERIC or text in ("Inner", "Outer.Inner")
    head = re.sub(r"<.*>", "", text).split(".")[-1]
    if head in classes:
        kind, table, name = "class", "runtime", f"{module}.{text}"
    elif head in values or head in ("Pair", "Outer"):
        kind, table, name = "value", "image" if head in own_tables else "runtime", f"{module}.{text}"
    else:
        kind, name = "outside", OUTSIDE.get(text, written)
        table = "outside"
    return {"type": name, "kind": kind, "table": table, "generic": generic}


def metadata_of(record: dict, source: list, headers: dict) -> dict:
    """What the metadata of the call is and where the function has it from, as the IR says."""
    kind = source[0]
    if kind == "parameter":
        header = headers.get(record["function"], "").split(") ")[0]
        plain = [item for item in re.split(r",\s*(?![^()<>]*[)>])", header)
                 if not re.search(r"swiftself|swifterror|swiftasync|\bsret\b", item)]
        index = next((i for i, item in enumerate(plain) if item.split()[-1] == source[1]), None)
        return {"is": "typeParameter", "name": source[1].lstrip("%").strip('"'),
                "from": "argumentRegister" if index is not None else "value",
                **({"argumentRegister": f"x{index}"} if index is not None else {})}
    if kind == "argument":
        return {"is": "typeParameter", "from": "genericArgument", "offset": source[1]}
    types = [item["type"] for item in record.get("types") or []]
    origin = {"accessor": "accessor", "symbol": "address", "own": "argumentRegister"}.get(kind)
    if origin is None:
        text = str(source[1]) if len(source) > 1 else ""
        origin = "runtimeFunction" if "call " in text else "field" if "load " in text else "other"
    return {"is": "type" if types else "unsettled", "from": origin, **({"types": types} if types else {})}


def pointer_probes(image: Path) -> set:
    """The stack probes of arm64e that call through a signed pointer of the import table: `blraa x16, x17`
    after `ldr x16, [x17]` of a fixed address."""
    listing = tool("llvm-objdump", "-d", "--no-show-raw-insn", str(image))
    code = [(int(m[1], 16), " ".join(m[2].split())) for m in
            re.finditer(r"^\s*([0-9a-f]+):\s+(\S.*)$", listing, re.M)]
    return {code[i][0] for i in range(3, len(code))
            if code[i][1] == "blraa x16, x17" and code[i - 1][1] == "ldr x16, [x17]"
            and code[i - 2][1].startswith("add x17, x17, #") and code[i - 3][1].startswith("adrp x17,")}


def probes_through_pointer(image: Path, document: dict) -> None:
    """State each stack probe through a pointer, which the shared truth does not know, as a probe."""
    probes = pointer_probes(image)
    moved = []
    for key in ("records", "gaps"):
        keep = []
        for item in document[key]:
            (moved if int(item["address"], 16) in probes else keep).append(item)
        document[key] = keep
    head = ("address", "branch", "function", "start", "line", "demangled")
    document["records"] = sorted(document["records"] + [
        {**{k: item[k] for k in head}, "tiedBy": "code", "throughSlot": False, "table": None,
         "kind": "stackProbe", "chain": []} for item in moved], key=lambda item: int(item["address"], 16))


def stacks_records(folder: Path, name: str, document: dict) -> dict:
    """Add to each value witness record of a stacks or origins image what the compiler says about its
    metadata."""
    origins = name.startswith(("origins-", "kept-", "types-"))
    module = name.split("-")[0].capitalize()
    ir = (folder / f"{name}.ll").read_text()
    # A function with a stack block whose size is known only at run time.
    blocks = {match[1] or match[2] for match in re.finditer(
        r'^define [^@]*@(?:"([^"]+)"|([\w.$]+))\((?:(?!^\}).)*?= alloca i8, i64 %', ir, re.M | re.S)}
    headers = {match[1] or match[2]: match[3]
               for match in re.finditer(r'^define [^@]*@(?:"([^"]+)"|([\w.$]+))\((.*)$', ir, re.M)}
    source_text = (HERE / "sources" / f"{module}.swift").read_text()
    classes = set(re.findall(r"^(?:public )?(?:final )?class (\w+)", source_text, re.M))
    values = set(re.findall(r"^(?:public )?(?:struct|enum) (\w+)", source_text, re.M)) | {"Inner"}
    # Imported from C: the runtime keeps one metadata record of such a type for all images.
    foreign = set(re.findall(r"\b(C[A-Z]\w+);", (HERE / "sources" / "Imported" / "imported.h").read_text()))
    code = [] if origins else frames(folder, name)
    if origins:
        probes_through_pointer(folder / f"{name}.macho", document)
    own_tables = set()
    for match in re.finditer(rf'^@"\$s{len(module)}{module}(\d+)([^"]+?)[VO]WV" =', ir, re.M):
        rest = match[2]
        own_tables.add(rest[-5:] if rest.endswith("Inner") else rest[:int(match[1])])

    def one(written: str) -> dict:
        return element(module, written, own_tables, classes, values, foreign)

    for record in document["records"]:
        sources = record.pop("_sources", [])
        came = record.pop("_came", [])
        passed = record.get("passed")
        if not record.get("throughSlot") or record.get("table") != "valueWitness":
            continue
        source = sources[0] if len(sources) == 1 else ["several"]
        found, why, kind = None, None, source[0]
        if kind in ("accessor", "symbol"):
            text = tool("swift-demangle", stdin="_" + source[1] + "\n").strip()
            stated = re.sub(r"^(?:demangling cache variable for )?(?:type metadata accessor for|"
                            r"(?:full )?type metadata for) ", "", text)
            found = [one(stated)]
        elif kind == "own":
            text = tool("swift-demangle", stdin="_" + source[1] + "\n").strip()
            match = re.search(r"value witness for (.*)$", text)
            found = [one(match[1])] if match else None
            why = None if match else "the function does not name the type"
        elif kind == "parameter":
            if passed and passed["list"]:
                found = [one(item["type"]) for item in passed["list"]]
            if not passed or not passed["complete"]:
                causes = (passed or {}).get("incompleteBecause", [])
                why = "; ".join(sorted({f'{c["why"]}{": " + c["detail"] if c.get("detail") else ""}'
                                        for c in causes})) \
                    or "a type parameter that the callers' walk does not settle"
        elif kind == "argument":
            why = "a generic argument of the enclosing type, chosen by whoever made it"
        else:
            why = "metadata that is known only at run time"
        if found and not why and any(item["kind"] == "imported" for item in found):
            why = SHARED
        if found and not why and any(item["generic"] for item in found):
            why = "a generic type"
        record.update(source=kind, types=found, complete=bool(found) and not why)
        if origins:
            record["origin"] = came[0] if len(came) == 1 else "several"
            if why:
                record["why"] = why
            continue
        record["stackBlock"] = record["function"] in blocks
        role = record["declaration"]
        record["role"], record["register"] = role, REGISTER[role]
        record["metadata"] = metadata_of(record, source, headers)
        at = int(record["address"], 16)
        frame = next((f for f in code if f.code[0][0] <= at <= f.code[-1][0]), None)
        record["kept"] = frame.kept(at, record["register"]) if frame else None
        if why:
            record["why"] = why
    return document


# ---------------------------------------------------------------- the closures images
# What a branch of these images is beside the slot calls: a call of a function value and how it passes its
# context, an async return, or a direct async call. For a function value the functions that can arrive are
# followed in the IR (README, "Closures images"). A set is `closed`, `open` with a reason when something outside
# the walked code can put a function there, or `unsettled` when the walk cannot say.
LOCAL = r'%(?:\x22[^\x22]*\x22|[\w.$-]+)'
NAMED = r'@(?:\x22[^\x22]*\x22|[\w.$]+)'


def arguments_of(text: str) -> list:
    """The arguments that follow the opening parenthesis of `text`, split at the top level."""
    depth, start, found = 0, 0, []
    for index, char in enumerate(text):
        if char in "([{<":
            depth += 1
        elif char in ")]}>":
            if depth == 0:
                found.append(text[start:index])
                return [item.strip() for item in found if item.strip()]
            depth -= 1
        elif char == "," and depth == 0:
            found.append(text[start:index])
            start = index + 1
    return [item.strip() for item in found if item.strip()]


def operand_of(argument: str) -> str:
    """The value of one argument, without its type and attributes."""
    if match := re.search(rf"(?:ptrauth|ptrtoint) \(ptr ({NAMED})", argument):
        return match[1]
    found = re.findall(rf"(?:{LOCAL}|{NAMED}|\bnull\b|\bundef\b|\bpoison\b|-?\d+)$", argument)
    return found[0] if found else argument


def called(line: str) -> tuple | None:
    """(callee operand, argument texts) of the call that a line of IR makes."""
    start = re.search(r"\b(?:call|invoke) ", line)
    if not start:
        return None
    match = re.compile(rf"(?<=\s)({LOCAL}|{NAMED})\(").search(line, start.end())
    return (match[1], arguments_of(line[match.end():])) if match else None


def plain_name(value: str) -> str:
    return value[1:].strip('"')


class Flow:
    """The functions of one IR module, followed for where a function value comes from."""

    def __init__(self, text: str) -> None:
        self.functions, self.declared, self.signed = {}, set(), {}
        taken, current = set(), None
        # Functions that are also called through their async record, with arguments that no site here shows.
        self.recorded = set()
        lines = text.splitlines()
        self.lines = lines
        for number, line in enumerate(lines):
            if line.startswith("define "):
                match = re.search(rf"({NAMED})\(", line)
                name = plain_name(match[1])
                parameters = [operand_of(item) for item in arguments_of(line[match.end():])]
                current = self.functions[name] = {
                    "name": name, "header": line, "parameters": parameters, "values": {}, "returns": [],
                    "stores": defaultdict(list), "calls": [],
                    "local": bool(re.match(r"define (?:\w+ )*?(?:internal|private|hidden|linkonce_odr hidden) ", line))}
                continue
            if line == "}":
                current = None
                continue
            body = line.strip()
            if current is None:
                if body.startswith("declare "):
                    self.declared.add(plain_name(re.search(rf"({NAMED})\(", body)[1]))
                    continue
                if match := re.match(rf"({NAMED}) = .*constant \{{ ptr, i32, i64, i64 \}} \{{ ptr ({NAMED}),", body):
                    self.signed[plain_name(match[1])] = plain_name(match[2])
                    continue
                if body.startswith(("!", "@llvm.", "attributes ")):
                    continue
                own = re.match(rf"({NAMED}) = ", body)
                for item in re.findall(NAMED, body[own.end():] if own else body):
                    # The relative word of a function's own async record is no way to reach it from outside.
                    if not (own and plain_name(own[1]) == plain_name(item) + "Tu"):
                        taken.add(plain_name(item).removesuffix("Tu"))
                continue
            if body.startswith(("#dbg", "call void @llvm.dbg")):
                continue
            current["calls"].append((number, body)) if re.search(r"\b(?:call|invoke) ", body) else None
            if match := re.match(rf"({LOCAL}) = (.*)$", body):
                current["values"][match[1]] = match[2]
            if match := re.match(rf"store (?:volatile )?\S+ ({LOCAL}|{NAMED}|null), ptr ({LOCAL})", body):
                current["stores"][match[2]].append(match[1])
            if match := re.match(r"ret (.*?)(?:, !dbg !\d+)?$", body):
                current["returns"].append(match[1])
            # Any use of a function but as the callee of a direct call takes its address.
            found = called(body)
            used = re.findall(NAMED, body)
            if found and found[0].startswith("@") and found[0] in used:
                used.remove(found[0])
            if not re.match(rf"{LOCAL} = load i32, ptr ", body):  # the size that stands in a record
                for item in map(plain_name, used):
                    if item.endswith("Tu") and re.match(rf"{LOCAL} = add i64 ", body):
                        self.recorded.add(item[:-2])
                    else:
                        taken.add(item.removesuffix("Tu"))
        self.taken = taken | {self.signed[name] for name in taken if name in self.signed}
        self.sites = defaultdict(list)
        for name, function in self.functions.items():
            for number, body in function["calls"]:
                found = called(body)
                if found and found[0].startswith("@"):
                    self.sites[plain_name(found[0])].append((name, found[1]))

    def strip(self, function: dict, value: str) -> str:
        casts = (rf"(?:inttoptr|bitcast|ptrtoint) \S+ ({LOCAL}) to",
                 rf"(?:tail )?call i64 @llvm\.ptrauth\.(?:auth|strip|sign|resign)(?:\.\w+)*\(i64 ({LOCAL})")
        while match := next((m for m in (re.match(c, function["values"].get(value, "")) for c in casts) if m), None):
            value = match[1]
        return value

    def pointer(self, function: dict, value: str) -> tuple:
        """(base, byte offset or None) of an address, for the offsets that these rules need."""
        value = self.strip(function, value)
        text = function["values"].get(value, "")
        if match := re.match(rf"getelementptr (?:inbounds |nuw |nusw )*(.+?), ptr ({LOCAL}), (.*?)(?:, !dbg.*)?$", text):
            indices = re.findall(r"i\d+ (-?\d+)", match[3])
            if match[1] == "i8" and len(indices) == 1:
                return self.strip(function, match[2]), int(indices[0])
            if match[1] in ("%swift.context", "<{ ptr, ptr }>") and indices == ["0", "1"]:
                return self.strip(function, match[2]), 8
            path = re.findall(r"i\d+ (-?\d+|%[\w.]+)", match[3])
            if all(index == "0" for index in path):
                return self.pointer(function, match[2])
            # A field of a structure: the path of indices stands for the offset.
            return self.strip(function, match[2]), tuple(path) if match[1] != "i8" else None
        return value, 0

    def escapes(self, function: dict, base: str) -> bool:
        """Whether the address of a stack slot goes where a store can be missed: anything but a load, a store
        into it, an address computed from it and a marker of its life."""
        names = {base} | {name for name in function["values"] if self.pointer(function, name)[0] == base}
        for _, body in function["calls"]:
            found = called(body)
            if found and "@llvm.lifetime" not in body and "@llvm.dbg" not in body \
                    and any(operand_of(argument) in names for argument in found[1]):
                return True
        return any(value in names for items in function["stores"].values() for value in items)

    def loaded(self, function: dict, value: str) -> tuple | None:
        match = re.match(rf"load (?:atomic )?(?:volatile )?(?:ptr|i64), ptr ({LOCAL}|{NAMED})",
                         function["values"].get(self.strip(function, value), ""))
        return self.pointer(function, match[1]) if match else None

    def same(self, function: dict, one: str, other: str) -> bool:
        """Two names of one value, or two loads of one address, as the unoptimized code writes a context."""
        def address(value: str) -> str:
            match = re.match(rf"load ptr, ptr ({LOCAL})", function["values"].get(value, ""))
            return match[1] if match else value

        return one == other or address(one) == address(other) != other

    def record_of(self, function: dict, value: str) -> str | None:
        """The async function pointer record from which a callee is computed: a local or a global."""
        text = function["values"].get(self.strip(function, value), "")
        if match := re.match(rf"add i64 (?:{LOCAL}, )?ptrtoint \(ptr ({NAMED}) to i64\)", text):
            return match[1]
        if match := re.match(rf"add i64 ({LOCAL}), ({LOCAL})", text):
            for item in match.groups():
                if found := re.match(rf"ptrtoint ptr ({LOCAL}) to", function["values"].get(item, "")):
                    return found[1]
        return None

    def of(self, function: dict, value: str, index: int | None, seen: frozenset) -> tuple[set, set, set]:
        """(functions, reasons why the set is open, reasons why the walk cannot say) of a value, or of the
        element `index` of an aggregate."""
        nothing: tuple = (set(), set(), set())

        def known(name: str):
            return {name}, set(), set()

        def open_(why: str):
            return set(), {why}, set()

        def unsettled(why: str):
            return set(), set(), {why}

        def union(items):
            out = (set(), set(), set())
            for item in items:
                for into, part in zip(out, item):
                    into |= part
            return out

        if value in ("null", "undef", "poison", "zeroinitializer") or re.fullmatch(r"-?\d+", value):
            return nothing
        if match := re.search(rf"(?:ptrauth|ptrtoint) \(ptr ({NAMED})", value):
            value = match[1]
        if value.startswith("{"):
            items = arguments_of(value[1:].strip() )
            if index is None or index >= len(items):
                return unsettled("a constant aggregate")
            return self.of(function, operand_of(items[index]), None, seen)
        if value.startswith("@"):
            name = plain_name(value)
            name = self.signed.get(name, name)
            if name.endswith("Tu"):
                name = name[:-2]
            if name in self.functions:
                return known(name)
            return open_("a function of another image") if name in self.declared else open_("a pointer of a global")
        value = self.strip(function, value)
        key = (function["name"], value, index)
        if key in seen:
            return nothing
        if len(seen) > 400:
            return unsettled("too deep")
        seen |= {key}
        if value in function["parameters"]:
            position = function["parameters"].index(value)
            name = function["name"]
            if not function["local"]:
                return open_("an argument of an exported function")
            if name in self.taken:
                return open_("an argument of a function whose address is stored or passed")
            if name in self.recorded:
                return unsettled("an argument of a function that is also called through its record")
            if index is not None:
                return unsettled("an aggregate argument")
            sites = self.sites.get(name, [])
            if not sites:
                return open_("an argument of a function that nothing calls")
            return union(self.of(self.functions[caller], operand_of(args[position]), None, seen)
                         if position < len(args) else unsettled("a call with other arguments")
                         for caller, args in sites)
        text = function["values"].get(value)
        if text and text.startswith("getelementptr") and self.pointer(function, value)[1] == 0:
            return self.of(function, self.pointer(function, value)[0], index, seen)
        if text is None:
            return unsettled("a value without a definition")
        if match := re.match(rf"extractvalue .*? ({LOCAL}), (\d+)(?:, !dbg.*)?$", text):
            return self.of(function, match[1], int(match[2]), seen)
        if match := re.match(rf"insertvalue .*? ({LOCAL}|undef|poison|zeroinitializer|\{{.*\}}), \S+ "
                             rf"({LOCAL}|{NAMED}|null|ptrauth \(.*?\)|ptrtoint \(.*? to i64\)|-?\d+), (\d+)(?:, !dbg.*)?$", text):
            if index == int(match[3]):
                return self.of(function, match[2], None, seen)
            return self.of(function, match[1], index, seen)
        if text.startswith("phi "):
            return union(self.of(function, item, index, seen)
                         for item in re.findall(rf"\[ ({LOCAL}|{NAMED}|null|undef|poison|ptrauth \(.*?\)|ptrtoint \(.*? to i64\)|-?\d+), %", text))
        if text.startswith("select "):
            items = arguments_of(text[len("select "):] + ")")
            return union(self.of(function, operand_of(item), index, seen) for item in items[1:3])
        if re.match(r"(?:tail |musttail |notail )?call ", text):
            found = called(text)
            if not found:
                return unsettled("a call that the walk does not read")
            if not found[0].startswith("@"):
                return open_("a result of a call through a pointer")
            name = plain_name(found[0])
            if name not in self.functions:
                return open_("a result of a function of another image")
            callee = self.functions[name]
            if "swifttailcc" in callee["header"]:
                return unsettled("a result of an async function")
            out = []
            for item in callee["returns"]:
                written = re.match(r"(\{[^{}]*\}|\[[^\]]*\]|\S+) (.*)$", item)
                out.append(self.of(callee, written[2], index, seen) if written else unsettled("a return"))
            return union(out)
        if match := re.match(rf"load (?:atomic )?(?:volatile )?\S+, ptr ({LOCAL}|{NAMED}|getelementptr)", text):
            if match[1].startswith("@") or match[1] == "getelementptr":
                return open_("a value from a global")
            base, offset = self.pointer(function, match[1])
            if function["values"].get(base, "").startswith("alloca"):
                stored = [item for where, items in function["stores"].items()
                          if self.pointer(function, where) == (base, offset) for item in items]
                if stored and offset is not None and not self.escapes(function, base):
                    return union(self.of(function, item, index, seen) for item in stored)
                return unsettled("a value that was copied through the frame")
            if "swiftasync" in function["header"] and (base in function["parameters"] or ".reload" in value
                                                       or "reload" in match[1]):
                return unsettled("a value that an async function kept in its context")
            return open_("a value from memory")
        return unsettled(f"an instruction that the walk does not follow: {text.split()[0]}")

    def branch(self, name: str, number: int) -> tuple:
        """What the indirect call at one line of the IR is."""
        function, line = self.functions[name], self.lines[number].strip()
        callee, args = called(line)
        context = next((operand_of(a) for a in args if re.search(r"\bswiftself\b", a)), None)
        frame = next((operand_of(a) for a in args if re.search(r"\bswiftasync\b", a)), None)
        musttail = "musttail" in line
        asynchronous = frame is not None
        slot = self.loaded(function, callee)
        if musttail and slot and slot[1] == 8 and frame is not None \
                and self.same(function, self.strip(function, frame), slot[0]):
            return ("asyncReturn",)
        # A block: its invoke pointer at offset 16, the block itself the first argument. A C pointer at that
        # offset has the same form, so the block must be one that the IR shows to be a block.
        field = self.loaded(function, callee)
        if field and args and self.strip(function, operand_of(args[0])) == field[0]:
            made = function["values"].get(field[0], "")
            typed = any("%objc_block" in text for text in function["values"].values())
            if "@_Block_copy(" in made or typed and field[1] is not None:
                return ("value", "block", "x0", asynchronous, set(), {"a block"}, set())
        record = self.record_of(function, callee)
        if record and record.startswith("@"):
            return ("asyncDirect", plain_name(record)[:-2])
        convention = ("swift", "x20") if context is not None else ("unstated", None)
        if record:
            found = self.of(function, record, None, frozenset())
            return ("value", *convention, True, *found)
        if slot and slot[0] in function["values"]:  # out of a table: no function value
            table = self.loaded(function, slot[0])
            if table and table[1] == -8:
                return ("table",)
        return ("value", *convention, asynchronous, *self.of(function, callee, None, frozenset()))


def closure_records(folder: Path, name: str, document: dict, ties: dict, linked) -> dict:
    """State for each branch of a closures image that is no slot call what it is."""
    text = (folder / f"{name}.ll").read_text(errors="replace")
    if name.startswith("passing-"):
        # These arrays list async functions for debuggers, and an async record names its own function: neither
        # line is a way to call it from elsewhere. The lines are emptied, not removed: the ties count lines.
        text = "\n".join("" if line.startswith("@__swift_async_") or "%swift.async_func_pointer <{" in line
                          and line.startswith("@") else line for line in text.split("\n"))
    flow = Flow(text)
    records, gaps = [], []
    # Functions with the same code can share one body. It then does what each of them does.
    at = defaultdict(set)
    for where, symbol in linked.symbols:
        if symbol[1:] in flow.functions:
            at[where].add(symbol[1:])

    def every(f: tuple) -> tuple:
        return (*f[:4], *map(frozenset, f[4:])) if f[0] == "value" else f

    def shared(owner: str, kind: tuple) -> bool:
        """Whether each function that shares the body of `owner` has a call that is this one."""
        others = next((names - {owner} for names in at.values() if owner in names), set())
        return all(any(called(flow.lines[number].strip())[0][0] == "%"
                       and every(flow.branch(other, number)) == kind
                       for number, body in flow.functions[other]["calls"] if called(body))
                   for other in others)
    head = ("address", "branch", "function", "start", "line", "demangled", "tiedBy")
    for item in sorted(document["records"] + document["gaps"], key=lambda r: int(r["address"], 16)):
        address = int(item["address"], 16)
        gap = "reason" in item
        if not gap and (item.get("throughSlot") or item.get("kind") in ("stackProbe", "coroutineResume")):
            records.append(item)
            continue
        owner = item["function"]
        found = []
        for candidate in ties.get(address, []):
            if owner in flow.functions and called(flow.lines[candidate["text"]].strip()):
                found.append(flow.branch(owner, candidate["text"]))
        # Candidates of one source line must agree in everything, their sets too: no union is guessed.
        kinds = {every(f) for f in found}
        if len(kinds) != 1 or next(iter(kinds))[0] == "table":
            if gap:
                gaps.append(item)
            elif item.get("table"):
                records.append(item)
            else:  # the SIL names a kind that the IR line of this branch does not settle
                why = "the IR calls of this source line differ" if kinds else "no IR call can be tied to this branch"
                gaps.append({**{key: item[key] for key in head if key in item}, "reason": why})
            continue
        kind = next(iter(kinds))
        if not shared(owner, kind):
            gaps.append({**{key: item[key] for key in head if key in item},
                         "reason": "one body serves functions whose calls differ"})
            continue
        base = {**{key: item[key] for key in head if key in item}, "throughSlot": False, "table": None, "chain": []}
        if kind[0] == "asyncReturn":
            records.append({**base, "kind": "asyncReturn"})
        elif kind[0] == "asyncDirect":
            target = linked.names.get("_" + kind[1])
            if target is None:
                gaps.append({**{key: item[key] for key in head if key in item},
                             "reason": "the record's function is not in the linker map"})
                continue
            records.append({**base, "kind": "asyncDirect", "target": hex(target), "targetSymbol": kind[1],
                            "record": "async"})
        else:
            functions, opened, unsettled = (set(part) for part in kind[4:])
            missing = [symbol for symbol in functions if linked.names.get("_" + symbol) is None]
            if missing:
                unsettled.add("a function that is not in the linker map")
            if not functions and not opened and not unsettled:
                opened.add("no function reaches it")
            state = "open" if opened else "unsettled" if unsettled else "closed"
            record = {**base, "kind": "function", "call": kind[1], "context": kind[2], "async": kind[3],
                      "set": state, "closed": state == "closed",
                      "targets": sorted((hex(linked.names["_" + symbol]) for symbol in functions
                                         if symbol not in missing), key=lambda a: int(a, 16))}
            if state != "closed":
                record["why"] = sorted(opened or unsettled)
            records.append(record)
    return {**document, "records": records, "gaps": gaps}


# ---------------------------------------------------------------- the passing images
# Beside the call and the set of a closures image, these state where the context of each call of a function value
# comes from, and tell a Swift function without context (`thin`) from a C pointer (`unstated`).
def paired(flow: Flow, function: dict, callee: str, context: str, seen: frozenset = frozenset()) -> bool:
    """Whether the context is the word that stands beside the function: the next argument, the second element of
    one aggregate, the word loaded 8 bytes behind it, or that on each way into a `phi`."""
    callee, context = flow.strip(function, callee), flow.strip(function, context)
    if callee in function["parameters"]:
        return context in function["parameters"] \
            and function["parameters"].index(context) == function["parameters"].index(callee) + 1
    one, other = function["values"].get(callee, ""), function["values"].get(context, "")
    element = rf"extractvalue .*? ({LOCAL}), (\d+)(?:, !dbg.*)?$"
    if (first := re.match(element, one)) and (second := re.match(element, other)):
        return first[1] == second[1] and int(second[2]) == int(first[2]) + 1
    if (first := flow.loaded(function, callee)) and (second := flow.loaded(function, context)):
        (base, offset), (beside, behind) = first, second
        if base != beside:
            return False
        if isinstance(behind, tuple):
            before = ("0",) * len(behind) if offset == 0 else offset
            return isinstance(before, tuple) and before[:-1] == behind[:-1] \
                and int(behind[-1]) == int(before[-1]) + 1
        return isinstance(offset, int) and behind == offset + 8
    if one.startswith("phi ") and other.startswith("phi "):
        if (callee, context) in seen:
            return True
        ways = [dict((label, value) for value, label in re.findall(r"\[ (\S+), (%[\w.$-]+) \]", text))
                for text in (one, other)]
        return ways[0].keys() == ways[1].keys() and all(
            value in ("null", "undef", "poison") or ways[1][label] in ("null", "undef", "poison")
            or paired(flow, function, value, ways[1][label], seen | {(callee, context)})
            for label, value in ways[0].items())
    return False


def passed_context(flow: Flow, name: str, number: int) -> tuple[str, str]:
    """(call, where the context comes from) of the indirect call at one line of the IR."""
    function, line = flow.functions[name], flow.lines[number].strip()
    callee, args = called(line)
    argument = next((a for a in args if re.search(r"\bswiftself\b", a)), None)
    context = operand_of(argument) if argument else None
    if context in (None, "null", "undef", "poison"):
        return ("thin" if re.search(r"\bcall (?:\w+ )*?swift(?:tail)?cc ", line) else "unstated"), "none"
    record = flow.record_of(function, callee)
    if paired(flow, function, record or callee, context):
        return "swift", "neighbour"
    if argument and context in function["parameters"]:
        own = [a for a in arguments_of(function["header"][function["header"].index("(") + 1:])
               if operand_of(a) == context]
        return "swift", "own context" if own and re.search(r"\bswiftself\b", own[0]) else "receiver"
    text = function["values"].get(flow.strip(function, context), "")
    if re.search(r"call .*@swift_(?:allocObject|initStackObject)\(", text):
        return "swift", "new"
    return "swift", "loaded" if text.startswith("load ") else "receiver"


def passing_records(folder: Path, name: str, document: dict, ties: dict) -> dict:
    """Add the call and the source of the context to each record of a call of a function value."""
    flow = Flow((folder / f"{name}.ll").read_text(errors="replace"))
    for record in document["records"]:
        if record.get("kind") != "function" or record["call"] == "block":
            continue
        owner = record["function"]
        found = {passed_context(flow, owner, candidate["text"])
                 for candidate in ties.get(int(record["address"], 16), [])
                 if owner in flow.functions and called(flow.lines[candidate["text"]].strip())}
        calls, sources = {call for call, _ in found}, {source for _, source in found}
        if len(calls) == 1:
            record["call"] = calls.pop()
        record["contextFrom"] = sources.pop() if len(sources) == 1 else "unsettled"
    return document


def score_functions(document: dict, truth: dict) -> dict:
    """The score of the rows of version 6 that are no slot calls (contract, §9.3), beside the score of the slot
    calls, which this does not change. A closed row that holds more than the truth's set counts as `wider`, one
    that lacks a member as wrong. A row whose set the truth leaves unsettled is `untied` when closed. A
    `constantTarget` row at a call of a function value is right only when the truth's set is closed and is
    exactly that one target. A `complete` row, whose members can be outside the image, lacks no function of the
    truth's set, and that set may be open only because of another image; `constant` counts these rows again under their own name, so that they never look
    like rows of the state `function`. Where the truth's set is open or unsettled and holds the target, the row
    is `untied`, never right."""
    counts = dict.fromkeys(("right", "wider", "wrong", "unknown", "notFound", "untied", "constant"), 0)
    wrong, wider = [], []
    rows = {row["address"]: row for row in document["calls"]}

    def bad(address: str, why: str) -> None:
        counts["wrong"] += 1
        wrong.append((address, why))

    for record in truth["records"]:
        kind = record.get("kind")
        address = record["address"]
        # A branch through a slot of a table is no call of a function value, in whichever image it stands.
        if record.get("throughSlot") and record.get("table") in ("classMetadata", "protocolWitness", "valueWitness") \
                and rows.get(address, {}).get("state") == "function":
            bad(address, f'a function value at a {record["table"]} call')
            continue
        if kind not in ("function", "asyncReturn", "asyncDirect"):
            continue
        row = rows.get(address)
        if row is None:
            counts["notFound"] += 1
            continue
        state, reason = row["state"], row.get("reason")
        if state == "notSlot" and reason == "constantTarget" and kind == "function":
            if record["set"] == "closed" and record["targets"] == [row.get("target")]:
                counts["right"] += 1
                counts["constant"] += 1
            elif record["set"] != "closed" and row.get("target") in record["targets"]:
                counts["untied"] += 1
            else:
                bad(address, "a constant target that the truth's set does not equal")
        elif state == "notSlot" and reason in ("asyncReturn", "constantTarget"):
            wanted = "asyncReturn" if reason == "asyncReturn" else "asyncDirect"
            if kind != wanted:
                bad(address, f"{reason} at a {kind}")
            elif kind == "asyncDirect" and "target" not in record:
                counts["untied"] += 1  # the truth of an older image does not name the target
            elif kind == "asyncDirect" and row.get("target") != record["target"]:
                bad(address, "another target")
            else:
                counts["right"] += 1
        elif state == "function":
            if kind != "function":
                bad(address, f"a function value at an {kind}")
            elif (row.get("call"), row.get("context")) != (record["call"], record["context"]) \
                    and not (row.get("call") == "unstated" and row.get("context") in (None, "none")):
                bad(address, f'{row.get("call")} {row.get("context")} at a {record["call"]} call')
            elif row.get("complete"):
                if record["set"] == "unsettled":
                    counts["untied"] += 1
                elif record["set"] == "open" and set(record.get("why", ())) != {"a function of another image"}:
                    bad(address, "complete, the truth's set is open for a cause in the image")
                elif not set(record["targets"]) <= set(row["targets"]):
                    bad(address, "a target is missing")
                else:
                    counts["right"] += 1
            elif not row.get("closed"):
                counts["right"] += 1
            elif record["set"] == "unsettled":
                counts["untied"] += 1
            elif record["set"] == "open":
                bad(address, "closed, the truth's set is open")
            elif not set(record["targets"]) <= set(row.get("targets", [])):
                bad(address, "a target is missing")
            elif set(row["targets"]) != set(record["targets"]):
                counts["wider"] += 1
                wider.append(address)
            else:
                counts["right"] += 1
        elif state in ("proven", "indicated", "convention"):
            bad(address, f"{state} at a {kind}")
        else:
            counts["unknown"] += 1
    return {"counts": counts, "wrong": wrong, "wider": wider}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", required=True, type=Path, help="the folder given to build.py as --output")
    parser.add_argument("--only", action="append", help="write the truth of this image (repeatable)")
    options = parser.parse_args()
    folder = options.build.resolve() / "comparison-fixtures" / "slot-calls"
    manifest = json.loads((HERE / "manifest.json").read_text())
    (HERE / "truth").mkdir(exist_ok=True)
    for image in manifest["images"]:
        name = image["name"]
        if options.only and name not in options.only:
            continue
        try:
            flags = image["flags"]
            level = "-O0" if "-Onone" in flags else "-Os" if "-Osize" in flags else "-O2"
            document = image_truth(folder, name, flags[flags.index("-target") + 1], level)
            if name.startswith(("stacks-", "origins-", "kept-", "types-")):
                document = stacks_records(folder, name, document)
        except (tables_truth.TruthError, static_truth.TruthError) as error:
            print(f"{name}: {error}", file=sys.stderr)
            return 1
        text = tables_truth.render(document)
        if any(marker in text for marker in ("/Users", "/private", "/Volumes", "/var/folders")):
            print(f"{name}: a local path marker is inside the truth", file=sys.stderr)
            return 1
        (HERE / "truth" / f"{name}.json").write_text(text)
        count = Counter(r["table"] or r["kind"] for r in document["records"])
        print(name, dict(sorted(count.items())), "gaps", len(document["gaps"]), "jump", len(document["jumpTables"]),
              dict(Counter(r["tiedBy"] for r in document["records"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
