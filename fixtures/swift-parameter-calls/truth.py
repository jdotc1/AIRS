#!/usr/bin/env python3
"""Write what the compiler passes to the functions of the owned images that take functions. Maintainer script;
needs Xcode.

The SIL of each image's module is compiled with the flags of the slot call manifest. For each function and each
of its parameters of a function type, the direct applies of the module say what is passed: a function, directly
or behind a conversion or a closure; nil; the parameter of the function that holds the apply, followed to its own
applies; the result of a direct apply, followed to the returns; or a value that is not settled. The register of a
parameter follows from the types of the parameters in front of it. The committed images are stripped, so the
address of a function comes from the symbols of a linked twin, which is taken only when its code is that of the image.

    python3 truth.py --build BUILD      # write truth/NAME.json; BUILD/NAME.sil and NAME.full are made when not there
    python3 truth.py --check            # compare the truth with the reader's documents; no compiler

The comparison is of targets only: which context goes with which function is not checked here.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SLOT_CALLS = HERE.parent / "swift-slot-calls"
IMAGES = ("closures-arm64e", "closures-o", "closures-o-macos11", "closures-o-nowmo", "closures-onone",
          "closures-osize", "passing-arm64e", "passing-o", "passing-osize")

CONVERSIONS = ("convert_function", "convert_escape_to_noescape", "thin_to_thick_function", "mark_dependence",
               "copy_value", "begin_borrow", "move_value", "explicit_copy_value", "copy_block",
               "convert_ref_to_function", "strong_copy_unowned_value")


# ---------------------------------------------------------------- the module

def split(text: str) -> list[str]:
    """The parts of a list at its top level."""
    parts, depth, last = [], 0, 0
    for index, letter in enumerate(text):
        if letter in "(<[":
            depth += 1
        elif letter in ")]" or letter == ">" and text[index - 1] != "-":
            depth -= 1
        elif letter == "," and depth == 0:
            parts.append(text[last:index].strip())
            last = index + 1
    parts.append(text[last:].strip())
    return [part for part in parts if part]


class Function:
    def __init__(self, name: str, signature: str):
        self.name, self.signature = name, signature
        self.values: dict = {}  # %n: (operation, operand text)
        self.arguments: dict = {}  # block: [(%n, type)]
        self.branches: dict = {}  # block: [[%n]] of the branches to it
        self.applies: list = []  # (%n of the callee, [%n of the arguments], %n of the result or None)
        self.returns: list = []
        self.used: list = []  # (operation, [%n]) of every other instruction
        self.entry: list = []


def module(text: str) -> tuple[dict, set]:
    """({name: Function}, the names that tables of the module hold)."""
    functions, current, block, table, tabled = {}, None, None, False, set()
    for line in text.splitlines():
        line = re.sub(r"\s*//.*$", "", line).rstrip()
        if not line:
            continue
        if current is None:
            if found := re.match(r"sil [^@]*@(\$\S+) : \$(.*?) \{$", line):
                current = functions[found[1]] = Function(found[1], found[2])
                block = None
            elif re.match(r"sil_(vtable|witness_table|default_witness_table)\b", line):
                table = True
            elif line == "}":
                table = False
            elif table:
                tabled.update(re.findall(r"@(\$\w+)", line))
            continue
        if line == "}":
            current = None
            continue
        if found := re.match(r"(bb\d+)(?:\((.*)\))?:$", line):
            block = found[1]
            current.arguments[block] = [tuple(part.split(" : ", 1)) for part in split(found[2] or "")]
            if block == "bb0":
                current.entry = current.arguments[block]
            continue
        body = line.strip()
        result = None
        if found := re.match(r"(%\d+|\(%[\d, %]+\)) = (.*)$", body):
            result, body = found[1], found[2]
        operation = body.split(" ", 1)[0]
        rest = body[len(operation):].strip()
        if operation in ("apply", "try_apply", "begin_apply", "partial_apply"):
            called = re.match(r"(?:\[[^\]]*\] )*(%\d+)(?:<.*?>)?\((.*?)\) : \$", rest)
            if called:
                arguments = re.findall(r"%\d+", called[2])
                if operation == "partial_apply":
                    current.values[result] = ("partial_apply", called[1])
                    current.used.append(("partial_apply", arguments))
                else:
                    current.applies.append((called[1], arguments, result))
                    if result:
                        current.values[result] = ("apply", called[1])
                continue
        if operation == "br":
            if found := re.match(r"(bb\d+)\((.*)\)$", rest):
                current.branches.setdefault(found[1], []).append(re.findall(r"%\d+", found[2]))
            continue
        if operation == "return":
            current.returns += re.findall(r"%\d+", rest)[:1]
        if result:
            current.values[result] = (operation, rest)
        if operation not in ("debug_value", "strong_retain", "strong_release", "retain_value", "release_value",
                             "fix_lifetime"):
            current.used.append((operation, re.findall(r"%\d+", rest)))
    return functions, tabled


def registers(function: Function) -> dict:
    """{register: index of the parameter} for the parameters of a thick function type, as far as the types in
    front of them say where they are."""
    indirect = len(re.findall(r"@out ", function.signature.rsplit(" -> ", 1)[-1]))
    found, register = {}, 0
    for index, (_, written) in enumerate(function.entry):
        if index < indirect:
            continue
        kind = written.removeprefix("$")
        while kind.startswith(("@guaranteed ", "@owned ")):
            kind = kind.split(" ", 1)[1]
        words = re.sub(r"^(@\w+(\([^)]*\))? )+", "", kind)
        if kind.startswith("*"):
            size = 1
        elif "->" in kind and not words.startswith(("Array<", "Dictionary<", "Set<")):
            thin = "@convention(thin)" in kind or "@convention(c)" in kind or "@convention(block)" in kind
            size = 1 if thin else 2
            if size == 2 and register < 7:
                found[register] = index
        elif words in ("Double", "Float"):
            size = 0
        elif kind.startswith("@thin "):
            size = 0
        elif re.match(r"(Int|UInt|Bool|Builtin\.|Array<|Meter\b|Tally\b|Gauge\b)", words):
            size = 1
        else:
            break
        register += size
    return found


# ---------------------------------------------------------------- what is passed

class Values:
    def __init__(self, functions: dict):
        self.functions = functions
        self.applies: dict = {}  # name: [(holder, [%n])]
        for function in functions.values():
            for callee, arguments, _ in function.applies:
                name = self.reference(function, callee)
                if name:
                    self.applies.setdefault(name, []).append((function, arguments))

    def reference(self, function: Function, value: str):
        """The function that `value` names, or None."""
        seen = set()
        while value not in seen:
            seen.add(value)
            operation, rest = function.values.get(value, (None, ""))
            if operation in ("function_ref", "dynamic_function_ref"):
                return re.match(r"@(\S+)", rest)[1]
            if operation not in CONVERSIONS:
                return None
            value = re.findall(r"%\d+", rest)[0]
        return None

    def of(self, function: Function, value: str, seen: set) -> set:
        """{('function', name, whether behind a closure) | ('null',) | ('unsettled',)}."""
        key = function.name, value
        if key in seen:
            return set()
        seen.add(key)
        for index, (named, _) in enumerate(function.entry):
            if named == value:
                return self.parameter(function.name, index, seen)
        for block, arguments in function.arguments.items():
            for index, (named, _) in enumerate(arguments):
                if named != value:
                    continue
                into = function.branches.get(block)
                if not into:
                    return {("unsettled",)}
                return set().union(*[self.of(function, branch[index], seen) for branch in into])
        operation, rest = function.values.get(value, (None, ""))
        if operation in ("function_ref", "dynamic_function_ref"):
            return {("function", re.match(r"@(\S+)", rest)[1], False)}
        if operation in CONVERSIONS:
            return self.of(function, re.findall(r"%\d+", rest)[0], seen)
        if operation == "partial_apply":
            return {(found[0], found[1], True) if found[0] == "function" else found
                    for found in self.of(function, rest, seen)}
        if operation == "enum" and "#Optional.none" in rest:
            return {("null",)}
        if operation == "enum" and "#Optional.some" in rest:
            return self.of(function, re.findall(r"%\d+", rest)[-1], seen)
        if operation == "apply":
            name = self.reference(function, rest)
            callee = self.functions.get(name)
            if callee and callee.returns:
                return set().union(*[self.of(callee, returned, seen) for returned in callee.returns])
        return {("unsettled",)}

    def parameter(self, name: str, index: int, seen: set) -> set:
        """What the direct applies of the function pass for its parameter `index`."""
        found = self.applies.get(name)
        if not found or not name:
            return {("unsettled",)}
        result = set()
        for holder, arguments in found:
            if index < len(arguments):
                result |= self.of(holder, arguments[index], seen)
        return result


def code(image: Path) -> tuple:
    """(address, bytes) of __text."""
    data, position = image.read_bytes(), 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, position)
        if command == 0x19:
            for index in range(struct.unpack_from("<I", data, position + 64)[0]):
                section = position + 72 + 80 * index
                if data[section:section + 32].split(b"\0")[0] == b"__text" \
                        and data[section + 16:section + 32].rstrip(b"\0") == b"__TEXT":
                    address, length = struct.unpack_from("<QQ", data, section + 32)
                    start, = struct.unpack_from("<I", data, section + 48)
                    return address, data[start:start + length]
        position += size
    raise SystemExit(f"{image.name} has no __text")


def symbols(image: Path) -> dict:
    """{name without its underscore: address} of the code symbols."""
    listing = subprocess.run(["xcrun", "nm", str(image)], check=True, capture_output=True, text=True).stdout
    found = {}
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in "tT":
            found[parts[2].removeprefix("_")] = int(parts[0], 16)
    return found


def image_truth(name: str, text: str, twin: Path) -> dict:
    functions, tabled = module(text)
    values = Values(functions)
    if code(twin) != code(SLOT_CALLS / "images" / f"{name}.macho"):
        raise SystemExit(f"{name}: the twin has other code than the committed image")
    addresses = symbols(twin)

    def places(passed: str, closure: bool) -> list:
        """The addresses that stand for the function: its own, and behind a closure that of the forwarder."""
        found = [addresses[passed]] if passed in addresses else []
        if closure:
            found += [address for symbol, address in addresses.items() if symbol.startswith(passed + "TA")]
        return sorted(set(found))

    records = []
    for function in functions.values():
        if function.name not in addresses:
            continue
        for register, index in registers(function).items():
            found = values.parameter(function.name, index, set())
            passed, unplaced = [], 0
            for one in sorted(found):
                if one[0] != "function":
                    continue
                at = places(one[1], one[2])
                if at:
                    passed.append([hex(a) for a in at])
                else:
                    unplaced += 1
            records.append({"function": hex(addresses[function.name]), "register": register, "passed": passed,
                            "unplaced": unplaced, "null": ("null",) in found,
                            "unsettled": ("unsettled",) in found})
    # Functions that the compiler enters otherwise than by a direct call: a table holds them, or their address is
    # a value that no apply takes as its callee.
    escaped = {passed for passed in tabled}
    for function in functions.values():
        taken = {value for _, operands in function.used for value in operands}
        taken |= {value for _, arguments, _ in function.applies for value in arguments}
        for value in taken:
            operation, rest = function.values.get(value, (None, ""))
            if operation in ("function_ref", "thin_to_thick_function"):
                named = values.reference(function, value)
                if named:
                    escaped.add(named)
    return {"kind": "airs.swift-parameter-calls-truth", "schemaVersion": 1, "image": name,
            "records": sorted(records, key=lambda r: (int(r["function"], 16), r["register"])),
            "enteredOtherwise": [hex(a) for a in sorted({addresses[n] for n in escaped if n in addresses})]}


# ---------------------------------------------------------------- the comparison

def compare(name: str) -> tuple[dict, list]:
    """(counts, what is wrong) of one image."""
    truth = json.loads((HERE / "truth" / f"{name}.json").read_text())
    document = json.loads((HERE / "expected" / f"{name}.json").read_text())
    stated = {(f["address"], p["register"]): p for f in document["functions"] for p in f["parameters"]}
    counts = dict.fromkeys(("parameters", "ofTruth", "complete", "completeSettled", "passed", "missing", "extra",
                            "openWithTruth"), 0)
    counts["parameters"] = len(stated)
    wrong = []
    for record in truth["records"]:
        parameter = stated.get((record["function"], record["register"]))
        if parameter is None:
            continue
        counts["ofTruth"] += 1
        if not parameter["complete"]:
            counts["openWithTruth"] += 1
            continue
        counts["complete"] += 1
        listed = set(parameter["summary"]["functions"])
        counts["passed"] += len(record["passed"])
        for at in record["passed"]:
            if not listed & set(at):
                counts["missing"] += 1
                wrong.append(("missing", record["function"], record["register"], at))
        if record["null"] and not parameter["summary"].get("null"):
            wrong.append(("null", record["function"], record["register"]))
        if not record["unsettled"] and not record["unplaced"]:
            counts["completeSettled"] += 1
            known = {a for at in record["passed"] for a in at}
            counts["extra"] += len(listed - known)
            for pair in parameter.get("pairs", []):
                if pair["kind"] == "function" and pair["address"] not in known \
                        and pair["from"] not in ("unpaired", "unknown"):
                    wrong.append(("pair", record["function"], record["register"], pair["address"]))
    otherwise = set(truth["enteredOtherwise"])
    for function in document["functions"]:
        if function["internal"] and function["address"] in otherwise:
            wrong.append(("internal", function["address"]))
    return counts, wrong


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", type=Path, help="folder of the SIL files; writes truth/")
    parser.add_argument("--check", action="store_true", help="compare truth/ with expected/")
    options = parser.parse_args()
    if options.build:
        manifest = {e["name"]: e for e in json.loads((SLOT_CALLS / "manifest.json").read_text())["images"]}
        (HERE / "truth").mkdir(exist_ok=True)
        for name in IMAGES:
            sil = options.build.resolve() / f"{name}.sil"
            if not sil.is_file():
                flags = iter(manifest[name]["flags"])
                command = ["xcrun"]
                for flag in flags:
                    if flag in ("-module-cache-path", "-file-prefix-map", "-Xlinker"):
                        next(flags)
                    elif flag not in ("-emit-library", "-g"):
                        command.append(flag)
                command += ["-module-cache-path", str(options.build.resolve() / "cache"), "-emit-sil",
                            *manifest[name]["sources"], "-o", str(sil)]
                subprocess.run(command, cwd=SLOT_CALLS, check=True)
            twin = options.build.resolve() / f"{name}.full"
            if not twin.is_file():
                entry = manifest[name]
                command = [part.replace("@CACHE@", str(options.build.resolve() / "cache"))
                           .replace("@FIXTURES@", str(SLOT_CALLS)) for part in entry["flags"]]
                subprocess.run(["xcrun", *command, *entry["sources"], "-o", str(twin)], cwd=SLOT_CALLS, check=True)
            found = image_truth(name, sil.read_text(), twin)
            (HERE / "truth" / f"{name}.json").write_text(json.dumps(found, sort_keys=True, indent=1) + "\n")
    failed = 0
    if options.check or options.build:
        for name in IMAGES:
            counts, wrong = compare(name)
            failed += len(wrong)
            print(name, " ".join(f"{key}={value}" for key, value in counts.items()), f"wrong={len(wrong)}")
            for one in wrong[:6]:
                print("   ", *one)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
