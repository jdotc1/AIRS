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
class IR:
    """The indirect calls of one IR module and where each callee comes from."""

    def __init__(self, text: str, module) -> None:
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
            self.count += 1
            self.calls[name].append({"text": number, "id": self.count, "where": where or (None, 0, 0), "origin": origin,
                                     "source": self.source(name, callee[1], values, stores, parameters, header),
                                     "self": "swiftself" in arguments, "error": "swifterror" in arguments,
                                     "musttail": instruction[1].strip() == "musttail"})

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
            return ("own", name) if witness and pointer == parameters[-1] else ("parameter",)
        argument = self.loaded(pointer, values, stores)
        if argument and argument[1] is not None and argument[1] >= 16 and enclosing(argument[0]):
            return ("argument", argument[1])
        text = values.get(pointer, "")
        if match := re.match(r"extractvalue %swift\.metadata_response (%[\w.-]+), 0", text):
            text = values.get(match[1], "")
        if match := re.match(r"(?:tail )?call [^@]*@(?:\x22([^\x22]+)\x22|([\w.$]+))\((.*)", text):
            symbol = match[1] or match[2]
            if symbol.endswith("Ma"):
                return ("accessor", symbol)
            if mangled := re.search(r"@\x22?(\$s[^\x22 ,)]+M[dD])", match[3]):
                return ("symbol", mangled[1])
        return ("other", text[:80] or pointer)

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
class SIL:
    def __init__(self, text: str) -> None:
        self.classes: dict[str, dict] = {}
        self.protocols: dict[str, bool] = {}
        self.vtables: dict[str, dict] = defaultdict(dict)
        self.witnesses: list = []  # (type, protocol, {member: implementation})
        self.applies: dict[str, list] = defaultdict(list)
        self.ends: set[str] = set()
        table = None
        function, body, signature = None, [], ""
        for line in text.splitlines():
            if function:
                if line.startswith("} // end sil function"):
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
                entry.update(form="class", named=found[3], member=found[4], static=static, exact=exact)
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
                entry.update(form="witness", named=found[2], member=found[3], static=constraint,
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
            found = []
            for name in reached:
                entry = self.vtables.get(name, {}).get(member)
                if entry and entry[0] == declared[0] and entry[1] not in found:
                    found.append(entry[1])
            closed = apply["exact"] or not any(self.classes[name]["open"] for name in reached)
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


# ---------------------------------------------------------------- one image
def image_truth(folder: Path, name: str, target: str, level: str) -> dict:
    twin = folder / f"{name}.full"
    linked = tables_truth.Linked(folder / f"{name}.map", twin)
    text = (folder / f"{name}.ll").read_text(errors="replace")
    ir = IR(text, tables_truth.Module(text))
    sil = SIL((folder / f"{name}.sil").read_text(errors="replace"))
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

    def type_of(symbol: str) -> str | None:
        """The name of the nominal type whose value witness, metadata or metadata accessor the symbol is."""
        text = tool("swift-demangle", stdin="_" + symbol + "\n").strip()
        match = re.match(r"(?:.* value witness for|type metadata accessor for|(?:full )?type metadata for) "
                         r"(?:[\w$]+\.)+?(\w+)(?:<.*>)?$", text)
        return match[1] if match else None

    def stated(record: dict, sources: set) -> None:
        """What the pointer of the table says about the type, when every candidate call agrees."""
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
    for symbol in sorted(machine, key=lambda item: machine[item][0][0]):
        calls = ir.calls.get(symbol[1:], [])
        for address, mnemonic, start, where in machine[symbol]:
            candidates = [c for c in calls if c["id"] == exact_calls.get(address)] or \
                         [c for c in calls if c["where"] == where] or \
                         [c for c in calls if c["where"][:2] == where[:2]] or \
                         (calls if len(calls) == len(machine[symbol]) else [])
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
            records.append(record)
    for address, source in unsettled:
        print(f"{name} {address}: the type is not settled: {source}", file=sys.stderr)
    lost = sorted([symbol, len(calls)] for symbol, calls in ir.calls.items() if "_" + symbol not in machine)
    return {"image": name, "records": sorted(records, key=lambda r: int(r["address"], 16)),
            "gaps": sorted(gaps, key=lambda r: int(r["address"], 16)),
            "jumpTables": [hex(address) for address, _ in jumps], "irCallsWithoutBranch": lost}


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
        except tables_truth.TruthError as error:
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
