#!/usr/bin/env python3
"""Hold every answer of the slot call reader on a whole release program against the compiler. Maintainer script; needs
Xcode. The program is never loaded or run. It is data, so the steps run with -I.

A SwiftPM package, built once with `swift build -c release -v`, in three steps:

    python3 -I -B truth_at_scale.py emit    --log BUILD_LOG --work WORK --module NAME...
    python3 -I -B truth_at_scale.py twin    --program PROGRAM --reader TOOL --work WORK
    python3 -I -B truth_at_scale.py compare --work WORK --objects INTERMEDIATES

A folder of library images of package_images.py, in two steps:

    python3 -I -B package_images.py SOURCES --output IMAGES
    python3 -I -B truth_at_scale.py images  --images IMAGES --reader TOOL --work WORK

BUILD_LOG is the output of the verbose build, PROGRAM the linked program with its .dSYM beside it, INTERMEDIATES the
folder of that build's object files, TOOL the release airs-entitlements. `--wrapper COMMAND` sends each compiler run
through a command, such as one that queues them. WORK receives report.json (for `images` one in a folder for each
image, and total.json).

Each Swift module is compiled a second time with the command of the build, once with -emit-ir and once with -emit-sil.
The compiler's answer for a branch is found without looking at the reader's rows, in this order:

    call      every indirect IR call gets its own line, the IR goes through the backend again, and a function counts
              only when its code is that of the linked program.
    dispatch  the same with one line for all calls of a function that have the same dispatch, for branches in which the
              code generator merged such calls; and a reproduced function with one indirect call and one branch.
    line      the function and the exact file, line and column, never line 0.
    witness   for reproduced code without a candidate above, the symbol and an independently read load offset.
              Every indirect IR call of every copy must be a value witness. A choice of slots needs the table
              load at -8 in the same block.
    local     a single indirect branch with an assembler-local name recovered by the object comparison.
              Remove only l_. All indirect calls of every copy must have the same value witness dispatch.

A row without one of these has "no truth" and its reason. Value witness tables kept in an async context are followed by
truth.py's Contexts. An IR call is a SIL class or witness method only when it has Swift's calling convention and passes
self. Functions whose names the linker drops (l_...) get them from object files, by place and equal code: those of the
build, or for library images that of the second compile. The stripped copy of the same linked program goes to the
reader.

Targets of class and protocol rows are held against the member that the dispatch names, and against the set of the
vtables and witness tables of the module (report: targetSets). That set is every implementation the module has for the
static type, so a reader that followed the callers can rightly list fewer: a closed row that lacks one is listed under
closedLacking, to be read in the code, and is not counted as wrong. A row that states `exact` (a fresh object) may name
a subclass of the compiler's static class and list that class's targets alone: it agrees (report: narrowerExact). Types
are told apart by their last name. Not compared: the sets of `function` rows, targets of value witness calls,
`exact`, the role and source of a `convention`, and coroutine resumes.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import ChainMap, Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


T = load("swift_slot_calls_fixture_truth", HERE / "truth.py")
tool = T.tool
PROCESSES = 5
TARGET, LEVEL = "arm64-apple-macos27.0", "-O2"  # a folder of images states its own in image.json
LEVELS = {"-O": "-O2", "-Osize": "-Os"}
WRAPPER: list = []  # a command that each compiler run goes through
KINDS = {"classMetadata": "class", "protocolWitness": "protocolWitness", "valueWitness": "valueWitness"}
# Flags of the build's command that only state what else is written, with the number of their arguments.
DROPPED = {"-c": 0, "-emit-module": 0, "-emit-module-path": 1, "-serialize-diagnostics": 0, "-emit-dependencies": 0,
           "-dependency-scan-serialize-diagnostics-path": 1, "-emit-const-values": 0, "-save-temps": 0,
           "-const-gather-protocols-list": 1, "-emit-objc-header": 0, "-emit-objc-header-path": 1,
           "-output-file-map": 1, "-explicit-module-build": 0, "-clang-scanner-module-cache-path": 1,
           "-sdk-module-cache-path": 1, "-validate-clang-modules-once": 0, "-clang-build-session-file": 1,
           "-no-emit-module-separately-wmo": 0, "-color-diagnostics": 0}


# ---------------------------------------------------------------- the compiler a second time
def commands(log: Path) -> dict:
    """{module: the driver command of the build}."""
    found = {}
    for line in log.read_text(errors="replace").splitlines():
        head, _, command = line.strip().partition(" -- ")
        # A line into which a diagnostic was written is not whole; the build states each command more than once.
        if head.startswith("builtin-Swift") and "\x1b" not in command \
                and (match := re.search(r" -module-name (\w+) ", command)):
            found.setdefault(match[1], shlex.split(command))
    return found


def trimmed(command: list) -> list:
    kept, skip = [], 0
    for item in command:
        if skip:
            skip -= 1
        elif item in DROPPED:
            skip = DROPPED[item]
        else:
            kept.append(item)
    return kept


def emit(options) -> int:
    found, work = commands(options.log), options.work.resolve()
    jobs = []
    for module in options.module:
        command = trimmed(found[module])
        folder = work / "modules" / module
        folder.mkdir(parents=True, exist_ok=True)
        listing = next(item[1:] for item in command if item.startswith("@"))
        sources = shlex.split(Path(listing).read_text())
        entries = {source: {"llvm-ir": str(folder / f"{index:04d}-{Path(source).stem}.ll")}
                   for index, source in enumerate(sources)}
        (folder / "map.json").write_text(json.dumps(entries))
        jobs.append((module, "ir", [*command, "-emit-ir", "-output-file-map", str(folder / "map.json")]))
        single = list(command)
        if "-num-threads" in single:
            at = single.index("-num-threads")
            del single[at:at + 2]
        jobs.append((module, "sil", [*single, "-emit-sil", "-o", str(folder / "module.sil")]))

    def emitted(job) -> bool:
        module, kind, command = job
        result = subprocess.run([*options.wrapper, *command], capture_output=True, text=True, errors="replace",
                                cwd=work)
        (work / "modules" / module / f"{kind}.log").write_text(result.stderr)
        print(module, kind, result.returncode, flush=True)
        return result.returncode == 0

    with ThreadPoolExecutor(3) as pool:
        return 0 if all(list(pool.map(emitted, jobs))) else 1


# ---------------------------------------------------------------- the twin and the reader
def twin(options) -> int:
    work = options.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    full, stripped = work / "program.full", work / "program.macho"
    shutil.copyfile(options.program, full)
    shutil.copyfile(options.program, stripped)
    stripped.chmod(0o755)
    tool("strip", "-S", "-x", str(stripped))
    dwarf = Path(f"{options.program}.dSYM")
    shutil.rmtree(work / "program.dSYM", ignore_errors=True)
    shutil.copytree(dwarf, work / "program.dSYM")
    with (work / "rows.json").open("w") as out:
        result = subprocess.run([str(options.reader), "swift-slot-calls", "--input", str(stripped)], stdout=out)
    print("reader", result.returncode, (work / "rows.json").stat().st_size)
    return result.returncode


# ---------------------------------------------------------------- the truth
def bare(symbol: str) -> str:
    """Keep the established spelling for the original call, dispatch and line keys."""
    return symbol.removeprefix("l_").removeprefix("_")


def cut_twin(full: Path, at: dict) -> None:
    """Fill PIECES with the twin's functions, cut at LC_FUNCTION_STARTS, and CODE with those that have a name."""
    words = sorted(word for code in T.disassembly(full).values() for word in code)
    PIECES.clear()
    CODE.clear()
    if not words:
        return
    addresses = [word[0] for word in words]
    found = [int(m[1], 16) for m in re.finditer(r"^\s*0x([0-9A-F]+)", tool("dyld_info", "-function_starts", str(full)),
                                                 re.M)]
    starts = sorted({a for a in [*found, *at] if addresses[0] <= a <= addresses[-1]})
    PIECES.update({a: words[bisect_right(addresses, a - 1):bisect_right(addresses, b - 1)]
                   for a, b in zip(starts, [*starts[1:], addresses[-1] + 4])})
    for start, code in PIECES.items():
        for symbol in at.get(start, []):
            CODE[symbol] = code


def name_locals(objects: list, at: dict, recovered: list, *, attach: bool = True) -> int:
    """The linker drops the names of assembler-local functions (l_...). Such a function gets the name that stands at
    the same distance behind the last named one in an object file, when its code is also the same. Returns how many
    functions stay without a name."""
    defined: dict = defaultdict(list)  # name -> [(object, address)]
    tables: dict = {}
    for path in objects:
        symbols = {}
        for line in tool("nm", str(path)).splitlines():
            if (m := re.match(r"([0-9a-f]{16}) [tT] (.*)$", line)) and not m[2].startswith("ltmp"):
                symbols[int(m[1], 16)] = m[2]
                defined[m[2]].append((path, int(m[1], 16)))
        tables[path] = symbols
    decoded: dict = {}
    unnamed, named = 0, None
    for start in sorted(PIECES):
        if at.get(start):
            named = start
            continue
        for name in at.get(named, []):
            for path, address in defined.get(name, []):
                other = tables[path].get(address + start - named, "")
                if other.startswith("l_") and other not in at.get(start, []):
                    if path not in decoded:
                        decoded[path] = T.disassembly(path)
                    if T.same_code(PIECES[start], decoded[path].get(other, [])):
                        recovered.append((start, other))
                        if attach:
                            at.setdefault(start, []).append(other)
                            CODE[other] = PIECES[start]
        unnamed += not at.get(start)
    return unnamed


PIECES: dict = {}    # {function start: [(address, mnemonic, operands)]} of the twin
CODE: dict = {}      # the same by symbol, every name of a folded function
AT: dict = {}        # {address: [symbol]} of the twin
SILS: dict = {}      # {module: SIL}
TABLES: dict = {}    # {module: Tables}
WORK = Path()
LATE_NAMES = False   # no object files were given: the second compile names the local functions


class Lenient(T.SIL):
    """A SIL function that truth.py cannot read states nothing, and is counted."""

    def __init__(self, text: str) -> None:
        self.unread: list = []
        super().__init__(text)

    def function(self, name: str, signature: str, body: list) -> None:
        try:
            super().function(name, signature, body)
        except Exception as error:  # a form that the owned images do not have
            self.applies.pop(name, None)
            self.unread.append((name, type(error).__name__))
        signatures(body, self.applies.get(name, []))


def signatures(body: list, applies: list) -> None:
    """Give each class and witness apply of one SIL function the type that its method instruction states. truth.py
    keeps the member's name alone, which overloads share."""
    stated, found = {}, []
    for line in body:
        if match := re.match(r"\s+(%\d+) = (?:class_method|super_method|witness_method) (.*)$", line):
            if kind := re.search(r"#[^ ]+ : (.*?)(?:, %\d+ : \$|, \$@convention| : \$@convention)", match[2]):
                stated[match[1]] = kind[1]
        elif match := re.match(r"\s*(?:(?:%\d+|\([%\d, ]+\)) = )?(?:apply|try_apply|begin_apply)(?: \[\w+\])* (%\d+)",
                               line):
            if match[1] in stated:
                found.append(stated[match[1]])
    slots = [apply for apply in applies if apply["form"] in ("class", "witness")]
    if len(slots) == len(found):
        for apply, kind in zip(slots, found):
            apply["signature"] = kind


def descendants(parents: dict, root: str) -> set:
    """A class and its subclasses, of {class: superclass}."""
    found, more = {root}, True
    while more:
        more = {name for name, parent in parents.items() if parent in found} - found
        found |= more
    return found


def simple(name: str | None) -> str:
    """The last name of a type, without generic arguments."""
    plain = name or ""
    while (shorter := re.sub(r"<[^<>]*>", "", plain)) != plain:
        plain = shorter
    return plain.strip().split(".")[-1]


class Tables:
    """The classes, vtables and witness tables of a module's SIL, a method keyed by its declaration and type, so that
    overloads stay apart, and nested classes included."""

    def __init__(self, text: str) -> None:
        self.parent: dict = {}
        self.vtables: dict = defaultdict(dict)  # class -> {(declaration, type): implementation}
        self.witnesses: list = []  # (type, protocol, {(declaration, type): implementation})
        table = None
        for line in text.splitlines():
            if match := re.match(r"\s*(?:@\S+(?:\([^)]*\))? )*"
                                 r"(?:(?:open|public|final|internal|private|fileprivate|package) )*class (\w+)"
                                 r"(?:<.*?>)?(?: : ([^{]*))? \{", line):
                self.parent[match[1]] = simple(re.sub(r"<.*", "", match[2].split(",")[0])) if match[2] else None
            elif match := re.match(r"sil_vtable (?:\[\w+\] )*([\w.]+) \{", line):
                table = self.vtables[simple(match[1])]
            elif match := re.match(r"sil_witness_table (?:\[\w+\] |\w+ )*(?:<.*> )?([\w.]+)(?:<.*?>)?: ([\w.]+) module",
                                   line):
                table = {}
                self.witnesses.append((simple(match[1]), simple(match[2]), table))
            elif line == "}":
                table = None
            elif table is not None and (match := re.match(r"\s+(?:method )?#([^:]+): (.*) : @(\$\w+)", line)):
                table[(match[1], match[2])] = match[3]

    def targets(self, apply: dict) -> dict:
        """The implementations that the module has for one class or witness apply, as {type: implementation}; empty
        when it says none."""
        if "signature" not in apply:
            return {}
        key = (f"{apply['named']}.{apply['member']}", apply["signature"])
        if apply["form"] == "class":
            declaring = simple(key[0].split("!")[0].rsplit(".", 1)[0])
            static = simple(apply["static"])
            base = static if static in descendants(self.parent, declaring) else declaring
            reached = {base} if apply["exact"] else descendants(self.parent, base)
            joined = {simple(kind) for kind in apply.get("types", ())}
            if joined and joined <= descendants(self.parent, base):
                reached = joined
            return {name: self.vtables[name][key] for name in reached if key in self.vtables.get(name, {})}
        protocol = simple(apply["named"])
        constraint = simple(apply["static"]) or protocol
        allowed = {kind for kind, name, _ in self.witnesses if name == constraint}
        if apply["exact"]:
            allowed &= {simple(apply["concrete"])}
        return {kind: table[key] for kind, name, table in self.witnesses
                if name == protocol and kind in allowed and key in table}


def classify(symbol: str, call: dict, sil) -> dict:
    """The dispatch of one IR call as the IR and SIL state it, or {"gap": reason}. The rules are those of
    image_truth in truth.py, without the targets."""
    function = T.base_function(symbol)
    origin = call["origin"]
    offset = T.value_witness(origin)
    swift = call["swift"]  # the calling convention: a value witness has that of C, a method has Swift's
    if offset is not None and not swift:
        if offset not in T.VALUE_WITNESSES:
            return {"gap": "value witness at an unknown offset"}
        source = call["source"]
        return {"kind": "slot", "table": "valueWitness", "offset": offset, "async": False,
                "declaration": T.VALUE_WITNESSES[offset],
                "baseSymbol": source[1] if source[0] in ("own", "accessor", "symbol") else None}
    if origin[0] == "async" and origin[1][0] == "constant":
        return {"kind": "asyncDirect"}
    applies = sil.applies.get(function, [])
    here = [a for a in applies if a["where"] == call["where"]] or \
           [a for a in applies if a["where"][:2] == call["where"][:2] and call["where"][1]]
    if not here and not call["where"][1] and len(applies) == 1:
        here = applies
    slot_like = origin[0] == "async" and origin[1][0] == "load" or origin[0] == "load"
    # An apply at the same place is this call only when the call has its convention and passes self.
    slots = [a for a in here if a["form"] in ("class", "witness") and a["async"] == (origin[0] == "async")
             and (a["async"] or not call["musttail"]) and swift and call["self"]]
    values = [a for a in here if a["form"] == "value" and swift == (a["convention"] != "c")]
    if slot_like and slots and not values:
        if len({(a["form"], a["named"], a["member"], a["static"]) for a in slots}) != 1:
            return {"gap": "two slot calls at one source place"}
        apply = slots[0]
        load = origin[1] if origin[0] == "async" else origin
        if load[2] is None:
            return {"gap": "slot offset is not a constant in the IR"}
        named = apply["named"]
        return {"kind": "slot", "table": "class" if apply["form"] == "class" else "protocolWitness",
                "offset": load[2], "async": apply["async"], "declaration": f"{named}.{apply['member']}",
                "base": apply["static"] if apply["form"] == "class" else None, "_apply": apply}
    if values and not slots:
        return {"kind": "function", "call": "c" if values[0]["convention"] == "c" else "swift"}
    if origin[0] == "result" and function in sil.ends and not values:
        return {"kind": "coroutineResume"}
    if call["musttail"] and origin[0] == "load" and not slots and not values and re.search(r"Ya|T[QY]\d+_$", symbol):
        return {"kind": "asyncReturn"}
    if ".resume." in symbol and function in sil.ends and not slots and not values:
        return {"kind": "coroutineResume"}
    known = "no function in SIL" if function not in sil.bodies else \
        "no SIL apply at the place" if not here else "SIL applies of another form at the place"
    convention = "Swift" if swift else "C"
    return {"gap": f"not explained: {convention} call, callee {origin[0]}, {known}"}


def by_call(lines: list, text: str, calls: dict) -> tuple[list, dict]:
    """(the IR with its own line on every indirect call, {line number: call}), as truth.py's relabel writes it."""
    nodes = dict(re.findall(r"^(!\d+) = (?:distinct )?!DILocation\((.*)\)$", text, re.M))
    top = max((int(number) for number in re.findall(r"^!(\d+) = ", text, re.M)), default=0)
    changed, added, truths = list(lines), [], {}
    for found in calls.values():
        for call in found:
            at = call["text"]
            debug = re.search(r"!dbg (!\d+)", changed[at])
            if not debug or debug[1] not in nodes:
                continue
            body = re.sub(r"(line|column): \d+(, )?", "", nodes[debug[1]])
            key = f"!{top + call['id']}"
            added.append(f"{key} = !DILocation(line: {T.LABEL + call['id']}, column: 1, {body})")
            changed[at] = changed[at].replace(debug[0], f"!dbg {key}")
            truths[call["id"]] = call["truth"]
    return changed + added, truths


def by_dispatch(lines: list, calls: dict) -> tuple[list, dict]:
    """The same with one line for all calls of one function that have the same dispatch. by_call gives each call its
    own line, so a branch in which the code generator merged calls keeps none; a merge of calls with the same dispatch
    keeps this one, and a merge of different ones has none, as before."""
    scopes = {}
    for line in lines:
        if line.startswith("define ") and (debug := re.search(r" !dbg (!\d+)", line)):
            symbol = re.search(r'@(?:"([^"]+)"|([\w.$]+))\(', line)
            scopes[(symbol[1] or symbol[2]).lstrip("\x01")] = debug[1]
    top = max((int(m[1]) for line in lines if (m := re.match(r"!(\d+) = ", line))), default=0)
    groups, added, changed = {}, [], list(lines)
    for symbol, found in calls.items():
        for call in found:
            truth, at = call["truth"], call["text"]
            debug = re.search(r"!dbg (!\d+)", changed[at])
            if "gap" in truth or symbol not in scopes or not debug:
                continue
            key = (symbol, truth["kind"], truth.get("table"), truth.get("offset"), truth.get("async"),
                   truth.get("call"), truth.get("declaration"))
            if key not in groups:
                number = len(groups) + 1
                groups[key] = (number, {**truth, "_sets": []})
                added.append(f"!{top + number} = !DILocation(line: {T.LABEL + number}, column: 1, "
                             f"scope: {scopes[symbol]})")
            number, merged = groups[key]
            merged["_sets"] += truth.get("_sets", [])
            for item in ("base", "baseSymbol"):  # what the merged calls do not share is not stated
                if merged.get(item) != truth.get(item):
                    merged[item] = None
            changed[at] = changed[at].replace(debug[0], f"!dbg !{top + number}")
    return changed + added, {number: truth for number, truth in groups.values()}


def compiled(folder: Path, stem: str, lines: list) -> Path:
    """The object of IR text that is already optimized."""
    source, member = folder / f"{stem}.ll", folder / f"{stem}.o"
    source.write_text("\n".join(lines) + "\n")
    result = subprocess.run([*WRAPPER, "xcrun", "clang", "-c", "-x", "ir", "-target", TARGET, LEVEL, "-Xclang",
                             "-disable-llvm-passes", str(source), "-o", str(member)],
                            capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise T.tables_truth.TruthError(f"clang failed: {result.stderr[-2000:]}")
    return member


def tied(member: Path, truths: dict, linked=None) -> tuple[dict, list]:
    """({twin branch address: truth}, [the symbols whose code is the twin's]) of one object whose line numbers above
    T.LABEL name the truths. The line of a branch is found by bisection."""
    if linked is None:
        linked = CODE
    spans = T.line_table(member)
    starts, found, same = [span[0] for span in spans], {}, []
    for symbol, code in T.disassembly(member).items():
        if symbol not in linked or not T.same_code(linked[symbol], code):
            continue
        same.append(symbol)
        for (address, mnemonic, _), (there, _, _) in zip(linked[symbol], code):
            if T.INDIRECT.match(mnemonic):
                index = bisect_right(starts, there) - 1
                if index >= 0 and there < spans[index][1] and spans[index][3] - T.LABEL in truths:
                    found[address] = truths[spans[index][3] - T.LABEL]
    return found, same


def incomplete_definitions(lines: list, calls: dict) -> set:
    """Reject a symbol for the secondary key if even one definition lacks an inventory
    of its indirect calls. Direct calls have their own symbol before the arguments.
    """
    blocked, name = set(), None
    for index, line in enumerate(lines):
        if line.startswith("define "):
            definition = re.search(r'@(?:"([^"]+)"|([\w.$]+))\(', line)
            name = (definition[1] or definition[2]).lstrip("\x01")
            seen = {c["text"] for c in calls.get(name, ())}
            if not seen:
                blocked.add(name)
        elif line == "}":
            name = None
        elif name is not None and index not in seen:
            if re.search(r"\b(?:invoke|callbr)\b", line) or (
                    re.search(r"\bcall\b", line) and not re.search(
                        r'\bcall [^@()]*@(?:"[^"]+"|[\w.$]+)\(', line)):
                blocked.add(name)
    return blocked


def one_file(job: tuple) -> dict:
    """What one IR module says: {"ties": {address: truth}, "merged": ..., "calls": {function: [call]}}."""
    module, path = job
    name = f"{module}-{path.stem}"
    text = path.read_text(errors="replace")
    try:
        ir = T.IR(text, T.tables_truth.Module(text))
    except Exception as error:
        return {"failed": f"{name}: IR not read: {type(error).__name__}: {error}"}
    sil = SILS[module]
    lines = text.split("\n")
    try:  # a table that the async context kept (truth.py, Contexts)
        T.Contexts(ir, text).apply(lines)
    except Exception as error:
        return {"failed": f"{name}: context not followed: {type(error).__name__}: {error}"}
    for found in ir.calls.values():
        for c in found:
            c["swift"] = bool(re.search(r"\bcall (?:\w+ )*?swift(?:tail)?cc ", lines[c["text"]]))
    calls = {}
    for symbol, found in ir.calls.items():
        plain = symbol.lstrip("\x01")
        calls[plain] = []
        for c in found:
            truth = classify(plain, c, sil)
            if apply := truth.pop("_apply", None):
                truth["_sets"] = [TABLES[module].targets(apply)]
            calls[plain].append({"id": c["id"], "where": c["where"], "text": c["text"], "truth": truth})
    folder = WORK / "tie" / "work" / name
    folder.mkdir(parents=True, exist_ok=True)
    ties, merged, same, failed, locals_found = {}, {}, [], None, []
    linked = CODE
    try:
        changed, truths = by_call(lines, text, calls)
        member = compiled(folder, "call", changed)
        if LATE_NAMES:
            # Never leave one module's local names in the next job of this worker.
            name_locals([member], AT, locals_found, attach=False)
            linked = ChainMap({s: PIECES[a] for a, s in locals_found}, CODE)
        ties, same = tied(member, truths, linked)
    except Exception as error:
        failed = f"{name}: second compile failed: {str(error)[-300:]}"
    try:
        changed, truths = by_dispatch(lines, calls)
        merged, _ = tied(compiled(folder, "dispatch", changed), truths, linked)
    except Exception as error:
        failed = f"{name}: third compile failed: {str(error)[-300:]}"
    shutil.rmtree(folder, ignore_errors=True)
    # Reproduced code with one indirect branch and one indirect IR call: no line is needed to tie these two.
    for symbol in same:
        branches = [address for address, mnemonic, _ in linked[symbol] if T.INDIRECT.match(mnemonic)]
        found = calls.get(bare(symbol), [])
        if len(branches) == 1 and len(found) == 1:
            merged.setdefault(branches[0], found[0]["truth"])
    # Which functions of the module have the twin's code.
    return {"ties": ties, "calls": calls, "failed": failed, "same": same, "merged": merged,
            "reproducedAt": [(linked[s][0][0], bare(s)) for s in same if linked[s]],
            "incomplete": incomplete_definitions(lines, calls), "locals": locals_found}


def tie(symbols: list, exact: list, merged: list, where: tuple, by_function: dict, reproduced: set,
        secondary: tuple | None = None) -> tuple:
    """(truth or None, how it was tied or why there is none, the target sets) of one branch. `symbols` are the names of
    its function, `exact` and `merged` the truths of the call and dispatch compiles at its address."""
    how, candidates = "call", exact
    if not candidates and merged:
        how, candidates = "dispatch", merged
    if not candidates:
        how, candidates = "line", []
        # Line 0 is no place. Only the exact column: a merged branch gets the place of the enclosing scope.
        if where[1] and where[2]:
            for symbol in symbols:
                for calls in by_function.get(symbol, []):
                    candidates += [c["truth"] for c in calls if tuple(c["where"]) == tuple(where)]
    if not candidates and secondary:
        how, candidates = secondary
    sets = [found for c in candidates for found in c.get("_sets", [])]
    candidates = [{key: value for key, value in c.items() if key != "_sets"} for c in candidates]
    distinct = {json.dumps(c, sort_keys=True) for c in candidates}
    # Copies of one function in several modules may differ only in whether the base is named.
    if len(distinct) > 1:
        plain = {json.dumps({**c, "baseSymbol": None}, sort_keys=True) for c in candidates}
        if len(plain) == 1:
            distinct = plain
    if not distinct:
        why = "outlined by the machine outliner" if any(s.startswith("OUTLINED_") for s in symbols) else \
              "function has no IR (not Swift of these modules)" if not any(s in by_function for s in symbols) \
              else "code reproduced, but the branch is no single IR call (the code generator merged or made it)" \
              if reproduced & set(symbols) else \
              "code not reproduced, and " + ("no source line" if not where[1] else "no IR call at its place")
        return None, why, []
    if len(distinct) > 1:
        return None, "different IR calls or folded functions at one place", []
    truth = json.loads(distinct.pop())
    return (None, truth["gap"], []) if "gap" in truth else (truth, how, sets)


def witness_offsets(listing: list, starts: set) -> dict:
    """Offsets loaded into branch registers in a straight-line block of the linked twin.

    Use only disassembler operands. Record a preceding table load at -8 separately.
    Drop facts at entries, branch destinations, calls, jumps and unsupported instructions.
    """
    targets = set(starts)
    for _, op, args in listing:
        if op in ("b", "bl", "cbz", "cbnz", "tbz", "tbnz") or op.startswith("b."):
            dest = re.search(r"(?:^|, )(0x[0-9a-f]+)(?: |$)", args)
            if not dest:
                return {}
            targets.add(int(dest[1], 16))
    offsets, known = {}, {}
    previous = None
    for address, op, args in listing:
        if address in targets or previous != address - 4:
            known.clear()
        previous = address
        if T.INDIRECT.match(op):
            value = known.get(args.split(",")[0])
            if value is not None:
                offsets[address] = value
            known.clear()
            continue
        if op in ("nop", "cmp", "cmn", "tst", "cbz", "cbnz", "tbz", "tbnz") or op.startswith("b."):
            continue  # only the fall-through edge; facts are cleared at the branch destination
        if op in ("str", "stur", "stp") and args.endswith("]"):
            continue
        if op in ("ldr", "ldur") and (load := re.fullmatch(
                r"(x\d+), \[(x\d+)(?:, #(-?0x[0-9a-f]+|-?\d+))?\]", args)):
            dest, base, number = load.groups()
            if base == "x29":
                known.pop(dest, None)
            else:
                known[dest] = (int(number or "0", 0), (known.get(base) or (None,))[0] == -8)
        elif op == "mov" and (move := re.fullmatch(r"(x\d+), (x\d+)", args)):
            known[move[1]] = known.get(move[2])
        elif op == "ldp" and (pair := re.fullmatch(r"(x\d+), (x\d+), \[sp[^\]]*\].*", args)):
            for reg in pair.groups():
                known.pop(reg, None)
        elif op in ("add", "sub", "mov", "adr", "adrp", "ldrsw", "ldr", "ldur") and (
                write := re.match(r"([wx]\d+|sp), ", args)) and "]!" not in args and "]," not in args:
            known.pop("x" + write[1][1:], None)
        else:
            known.clear()
    return offsets


def single_locals(listing: list, starts: list, recovered: list) -> dict:
    """Local spellings with object evidence at this address and just one branch in the linked listing."""
    counts = Counter(starts[bisect_right(starts, a) - 1] for a, m, _ in listing
                     if starts and starts[0] <= a and T.INDIRECT.match(m))
    single = defaultdict(set)
    for start, name in recovered:
        if counts[start] == 1:
            single[start].add(name)
    return single


def witness_key(start: int, names: list, load: tuple | None, by_function: dict,
                reproduced_at: dict, incomplete: set, single: dict) -> tuple | None:
    """A secondary key for a merged call. Every copy must allow the offset, and every
    indirect call must be a value witness. A choice of offsets also needs the -8 load.
    The local key instead needs one branch and a single dispatch across all copies.
    tie() enforces agreement and leaves the base unnamed where copies differ.
    """
    if not names:
        return None
    local = any(n.startswith("l_") for n in names)
    # l___swift... spells __swift... in IR. Strip only l_ for this key.
    symbols = [n[2:] if n.startswith("l_") else bare(n) for n in names]
    if incomplete.intersection(symbols):
        return None
    if local:
        if set(names) != single.get(start) or not all(n.startswith("l_") for n in names):
            return None
        offset, table_load = load[0] if load else None, False
    elif load and set(symbols) <= reproduced_at.get(start, set()):
        offset, table_load = load
    else:
        return None
    choices = []
    for symbol in symbols:
        copies = by_function.get(symbol)
        if not copies:
            return None
        for calls in copies:
            truths = [call["truth"] for call in calls]
            if not truths or any(t.get("kind") != "slot" or t.get("table") != "valueWitness" for t in truths):
                return None
            matched = truths if offset is None else [t for t in truths if t["offset"] == offset]
            if not matched or (not table_load and len(matched) != len(truths)):
                return None
            choices.extend(matched)
    return ("local name" if local else "witness offset"), choices


def signed_probes(code: list, imports: dict) -> set:
    """The stack probes of arm64e, which go through an authenticated pointer: ADRP x17; ADD x17; LDR x16, [x17];
    BLRAA x16, x17 at ___chkstk_darwin. truth.py's branches finds the other forms. `code` is [(address, mnemonic,
    operands)] with the operands whole."""
    found = set()
    for index, (address, mnemonic, operands) in enumerate(code):
        if mnemonic != "blraa" or operands.replace(" ", "") != "x16,x17" or index < 3:
            continue
        (_, first, page), (_, second, add), (_, third, load) = code[index - 3:index]
        page = re.match(r"x17, (?:0x)?([0-9a-f]+)", page)
        add = re.match(r"x17, x17, #(0x[0-9a-f]+|\d+)", add)
        if (first, second, third) == ("adrp", "add", "ldr") and page and add and load.startswith("x16, [x17]") \
                and imports.get(int(page[1], 16) + int(add[1], 0)) == "___chkstk_darwin":
            found.add(address)
    return found


# ---------------------------------------------------------------- the comparison
def type_name(text: str) -> str | None:
    """The nominal type that a demangled descriptor, accessor, metadata or witness symbol names."""
    match = re.search(r"(?:value witness|descriptor|accessor|metadata) for (.*)$", text)
    if not match:
        return None
    name = match[1]
    name = re.sub(r"^(?:type metadata for )", "", name)
    while "<" in name:
        shorter = re.sub(r"<[^<>]*>", "", name)
        if shorter == name:
            break
        name = shorter
    return name.strip()


def demangled(symbols) -> dict:
    names = sorted(set(symbols))
    if not names:
        return {}
    return dict(zip(names, tool("swift-demangle", stdin="\n".join("_" + n for n in names) + "\n").splitlines()))


STATES = ("proven", "function", "notSlot", "convention", "indicated")


def score(rows: dict, truths: dict, at: dict, names: dict, starts: list, line_of, parents: dict) -> dict:
    """The verdict tables: every row and its `likely` against the truth of its branch. `truths` is {address: (truth or
    None, how it was tied or why there is none, target sets)}, `names` the demangled names of symbols and `parents`
    {class: superclass}."""
    address_of = {bare(name): address for address, found in at.items() for name in found}

    def start_of(address: int):
        index = bisect_right(starts, address) - 1
        return starts[index] if index >= 0 else None

    def stated_base(item: dict) -> str | None:
        if "base" in item:
            return next((found for n in at.get(int(item["base"], 16), [])
                         if (found := type_name(names[n.removeprefix("_")]))), None)
        return type_name(names[item["baseSymbol"]]) if "baseSymbol" in item else None

    def compilers_base(truth: dict) -> str | None:
        return truth.get("base") or (type_name(names[truth["baseSymbol"]]) if truth.get("baseSymbol") else None)

    def narrower(item: dict, truth: dict) -> str | None:
        """The subclass of the compiler's static class that a row states as the exact type, or None."""
        stated, wanted = stated_base(item), compilers_base(truth)
        if not (item.get("exact") and stated and wanted) or simple(stated) == simple(wanted):
            return None
        return simple(stated) if simple(stated) in descendants(parents, simple(wanted)) else None

    def faults(state: str, item: dict, truth: dict, notes: Counter) -> list:
        """What a row (or its `likely`) states that the compiler does not."""
        if state == "function":
            if truth["kind"] != "function":
                return [f"function value at {truth['kind']}" + (f" {truth['table']}" if "table" in truth else "")]
            if item.get("call") in ("c", "swift") and item["call"] != truth["call"]:
                return [f"call {item['call']} at a {truth['call']} call"]
            return []
        if state == "notSlot":
            if truth["kind"] == "slot":
                return [f"notSlot {item.get('reason')} at a {truth['table']} dispatch"]
            reason = item.get("reason")
            wanted = {"asyncReturn": ("asyncReturn",), "accessorResume": ("coroutineResume",),
                      "importPointer": ("stackProbe",), "constantTarget": ("asyncDirect", "function")}.get(reason, ())
            if truth["kind"] not in wanted:
                notes[f"notSlot {reason} where the truth says {truth['kind']} (no slot either way)"] += 1
            return []
        if truth["kind"] != "slot":
            return [f"a {item.get('table')} slot where the compiler has {truth['kind']}"]
        found = []
        if item.get("table") != truth["table"]:
            found.append(f"table {item.get('table')} not {truth['table']}")
        if item.get("offset") != truth["offset"]:
            found.append(f"offset {item.get('offset')} not {truth['offset']}")
        record = item.get("record")
        if state != "convention" and truth["async"] != (record == "async") or \
                record == "coroutine" and not re.search(r"!(modify|read|yielding)", truth["declaration"]):
            found.append(f"record {record}, async {truth['async']}")
        stated = stated_base(item)
        if stated is not None:
            wanted = compilers_base(truth)
            if wanted is None:
                notes["base stated, the compiler's is not named"] += 1
            elif narrower(item, truth):
                notes["base is the exact subclass of the compiler's"] += 1
            elif stated.split(".")[-1] != wanted.split(".")[-1]:
                found.append(f"base {stated} not {wanted}")
            else:
                notes["base agrees"] += 1
        if truth["table"] != "valueWitness" and item.get("targets"):
            member = truth["declaration"].split("!")[0].split(".")[-1]  # a nested type has dots of its own
            for target in item["targets"]:
                shown = " ".join(names.get(n.removeprefix("_"), n) for n in at.get(int(target, 16), []))
                if member in ("deinit", "init") or re.search(rf"\b{re.escape(member)}\b", shown):
                    notes["target names the member"] += 1
                else:
                    notes["target does not name the member"] += 1
                    found.append(f"target {shown[:120]} for {truth['declaration']}")
        return found

    sets_table: Counter = Counter()
    lacking: list = []

    def target_set(which: str, address: int, item: dict, truth: dict, how: str, sets: list) -> None:
        """Hold the targets of a class or protocol row against the tables of the module."""
        if item.get("table") not in ("class", "protocolWitness") or truth["kind"] != "slot":
            return
        # Calls that a compile merged can all be at the branch; at a line only one of them is.
        exact = narrower(item, truth)  # then only the exact class's own entry counts
        found = [{of[exact]} if exact in of else set(of.values()) for of in sets]
        known = (set.intersection if how == "line" else set.union)(*found) if found else set()
        key = f"{which} {'closed' if item.get('closed') else 'open'}"
        if not known:
            sets_table[f"{key}: the tables state no set"] += 1
            return
        listed = {int(target, 16) for target in item.get("targets", [])}
        missing = sorted(symbol for symbol in known if symbol in address_of and address_of[symbol] not in listed)
        sets_table[f"{key}: {'lacks one' if missing else 'holds the set'}"] += 1
        if missing and item.get("closed"):
            lacking.append({"address": hex(address), "which": which, "declaration": truth["declaration"],
                            "tiedBy": how, "missing": missing})

    table: dict = defaultdict(Counter)    # "state table" -> verdicts
    resumes: Counter = Counter()
    ties: dict = defaultdict(Counter)
    likely: dict = defaultdict(Counter)   # "assumption state table" -> verdicts
    reasons: dict = defaultdict(Counter)  # state -> why there is no truth
    unread: dict = defaultdict(Counter)   # state unknown and others -> what the compiler says is there
    notes: Counter = Counter()
    wrong, exact_rows = [], []
    for address, row in sorted(rows.items()):
        state = row["state"]
        if state == "jumpTable":
            table["jumpTable"]["not compared"] += 1
            continue
        truth, how, sets = truths.get(address, (None, "the reader's row is no indirect branch of the twin's list", []))
        symbols = [bare(n) for n in at.get(start_of(address), [])]
        where = line_of(address)

        def full_row(problems: list) -> dict:
            return {"address": hex(address), "faults": problems, "tiedBy": how, "line": list(where),
                    "symbols": symbols, "truth": truth, "row": row}

        # score_functions of truth.py scores no function row at a coroutine resume; its targets are looked at.
        if state == "function" and truth and truth["kind"] == "coroutineResume":
            shown = [n for t in row.get("targets", []) for n in at.get(int(t, 16), [])]
            table["function at a coroutine resume"]["not scored"] += 1
            resumes["targets all resume functions" if shown and all(".resume." in n for n in shown)
                    else "no target or another one"] += 1
        elif state in STATES:
            detail = row.get("pair") if state == "function" else row.get("table") or row.get("reason")
            key = f"{state} {detail or ''}".strip()
            if truth is None:
                table[key]["noTruth"] += 1
                reasons[key][how] += 1
            else:
                if state not in ("function", "notSlot"):
                    target_set("row", address, row, truth, how, sets)
                if problems := faults(state, row, truth, notes):
                    table[key]["wrong"] += 1
                    ties[key][f"wrong by {how}"] += 1
                    wrong.append(full_row(problems))
                else:
                    table[key]["agree"] += 1
                    ties[key][f"agree by {how}"] += 1
                    if state not in ("function", "notSlot") and (exact := narrower(row, truth)):
                        exact_rows.append({"address": hex(address), "exact": exact,
                                           "compiler": compilers_base(truth)})
        else:
            unread[state][truth["kind"] + " " + truth.get("table", "") if truth else "no truth: " + how] += 1
        if guess := row.get("likely"):
            key = f"{guess['assumption']} {guess.get('state', '?')} {guess.get('table', '')}".strip()
            if truth is None:
                likely[key]["noTruth"] += 1
            elif guess.get("state") not in STATES:
                likely[key]["states no dispatch"] += 1
            else:
                if guess["state"] not in ("function", "notSlot"):
                    target_set("likely", address, guess, truth, how, sets)
                if problems := faults(guess["state"], guess, truth, Counter()):
                    likely[key]["wrong"] += 1
                    wrong.append({**full_row(problems), "likely": guess["assumption"]})
                else:
                    likely[key]["agree"] += 1
    return {"rows": {k: dict(v) for k, v in sorted(table.items())},
            "ties": {k: dict(v) for k, v in sorted(ties.items())},
            "likely": {k: dict(v) for k, v in sorted(likely.items())},
            "targetSets": dict(sorted(sets_table.items())), "closedLacking": lacking,
            "narrowerExact": exact_rows,
            "noTruthReasons": {k: dict(v.most_common()) for k, v in sorted(reasons.items())},
            "rowsWithoutAnswer": {k: dict(v.most_common()) for k, v in sorted(unread.items())},
            "notes": dict(notes), "coroutineResumeRows": dict(resumes), "wrong": wrong}


def compare(options) -> int:
    global WORK, WRAPPER, TARGET, LEVEL, LATE_NAMES
    WORK, WRAPPER = options.work.resolve(), options.wrapper
    if (WORK / "image.json").exists():
        image = json.loads((WORK / "image.json").read_text())
        TARGET, LEVEL = image["target"], LEVELS.get(image["opt"], "-O2")
    full = WORK / "program.full"
    document = json.loads((WORK / "rows.json").read_text())
    rows = {int(row["address"], 16): row for row in document["calls"]}

    at = AT
    at.clear()
    for line in tool("nm", str(full)).splitlines():
        if (match := re.match(r"([0-9a-f]{16}) (\S) (.*)$", line)) and match[2] not in "Uu-":
            if not match[3].startswith("ltmp"):
                at.setdefault(int(match[1], 16), []).append(match[3])
    text_range = next((int(m[2], 16), int(m[2], 16) + int(m[1], 16)) for m in re.finditer(
        r"^\s*\d+\s+__text\s+([0-9a-f]+)\s+([0-9a-f]+)", tool("llvm-objdump", "-h", str(full)), re.M))
    imports = {}
    for line in tool("dyld_info", "-fixups", str(full)).splitlines():
        words = line.split()
        if len(words) >= 5 and words[2].startswith("0x") and words[3].endswith("bind") \
                and not words[3].endswith("rebase"):
            imports[int(words[2], 16)] = words[4].split("/", 1)[-1]
    found, jumps, probes = T.branches(full, [text_range], imports)
    listing = [(int(m[1], 16), m[2], m[3]) for line in tool("llvm-objdump", "-d", "--no-show-raw-insn",
                                                            str(full)).splitlines()
               if (m := re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)$", line))]
    probes |= signed_probes(listing, imports)
    spans = T.line_table(WORK / "program.dSYM")
    span_starts = [span[0] for span in spans]
    cut_twin(full, at)
    LATE_NAMES = options.objects is None
    recovered = []
    unnamed = None if LATE_NAMES else name_locals(sorted(options.objects.rglob("*.o")), at, recovered)
    listed = [int(m[1], 16) for m in re.finditer(r"^\s*0x([0-9A-F]+)",
                                                  tool("dyld_info", "-function_starts", str(full)), re.M)]

    def line_of(address: int):
        index = bisect_right(span_starts, address) - 1
        if index >= 0 and spans[index][0] <= address < spans[index][1]:
            return spans[index][2:]
        return (None, 0, 0)

    jobs = []
    SILS.clear()
    for folder in sorted((WORK / "modules").iterdir()):
        sys.setrecursionlimit(20000)
        SILS[folder.name] = Lenient((folder / "module.sil").read_text(errors="replace"))
        TABLES[folder.name] = Tables(SILS[folder.name].text)
        jobs += [(folder.name, path) for path in sorted(folder.glob("*.ll"))]
    print("IR modules", len(jobs), "branches", len(found), flush=True)
    exact: dict[int, list] = defaultdict(list)
    by_function: dict[str, list] = defaultdict(list)
    merged: dict[int, list] = defaultdict(list)
    failures = []
    reproduced: set = set()
    reproduced_at: dict = defaultdict(set)
    incomplete: set = set()
    pool = None
    if len(jobs) > 1:
        pool = ProcessPoolExecutor(PROCESSES, mp_context=multiprocessing.get_context("fork"))
    for number, result in enumerate((pool.map if pool else map)(one_file, jobs), 1):
        reproduced.update(bare(symbol) for symbol in result.get("same", ()))
        for start, name in result.get("reproducedAt", ()):
            reproduced_at[start].add(name)
        incomplete.update(result.get("incomplete", ()))
        recovered.extend(result.get("locals", ()))
        if result.get("failed"):
            failures.append(result["failed"])
        for address, truth in result.get("merged", {}).items():
            merged[address].append(truth)
        for address, truth in result.get("ties", {}).items():
            exact[address].append(truth)
        for symbol, calls in result.get("calls", {}).items():
            by_function[symbol].append(calls)
        if number % 50 == 0:
            print("read", number, flush=True)
    if pool:
        pool.shutdown()
    if LATE_NAMES:
        named = {a for a, _ in recovered}
        unnamed = sum(not at.get(start) and start not in named for start in PIECES)

    starts = sorted(address for address in {*at, *listed} if text_range[0] <= address < text_range[1])
    offsets = {} if failures else witness_offsets(listing, set(starts))
    single = single_locals(listing, starts, recovered)
    jump_functions = {starts[bisect_right(starts, a) - 1] for a, _ in jumps if starts and a >= starts[0]}
    unknown_functions: Counter = Counter()
    truths: dict[int, tuple] = {}
    for address, _ in found:
        index = bisect_right(starts, address) - 1
        start = starts[index] if index >= 0 else None
        if address in probes:
            truths[address] = ({"kind": "stackProbe"}, "code", [])
            continue
        names = at.get(start, [])
        symbols = [bare(name) for name in names]
        secondary = None if failures or start in jump_functions else witness_key(
            start, names or sorted(single.get(start, ())), offsets.get(address), by_function, reproduced_at,
            incomplete, single)
        truths[address] = tie(symbols, exact.get(address, []), merged.get(address, []), line_of(address), by_function,
                              reproduced, secondary)
        if truths[address][0] is None and not any(s in by_function for s in symbols):
            unknown_functions.update(at.get(start, [])[:1])

    # Names: the reader's bases are addresses of descriptors or symbols of accessors.
    base_symbols = []
    for row in rows.values():
        for item in (row, row.get("likely", {})):
            if "base" in item:
                base_symbols += [n.removeprefix("_") for n in at.get(int(item["base"], 16), [])]
            if "baseSymbol" in item:
                base_symbols.append(item["baseSymbol"])
            base_symbols += [n.removeprefix("_") for t in item.get("targets", []) for n in at.get(int(t, 16), [])]
    base_symbols += [t["baseSymbol"] for t, _, _ in truths.values() if t and t.get("baseSymbol")]
    parents = {name: parent for tables in TABLES.values() for name, parent in tables.parent.items()}
    verdicts = score(rows, truths, at, demangled(base_symbols), starts, line_of, parents)

    missing = [hex(address) for address, _ in found if address not in rows]
    report = {"image": document["image"].get("sha256"), "model": document["model"], "sites": len(rows),
              "branchesOfTwin": len(found), "jumpTablesOfTwin": len(jumps), "branchesWithoutRow": missing,
              **verdicts, "functionsWithoutIR": dict(unknown_functions.most_common(12)),
              "functionsReproduced": [len(reproduced & set(by_function)), len(by_function)],
              "twinFunctionsWithoutName": unnamed, "failedFiles": failures,
              "unreadSILFunctions": {m: len(s.unread) for m, s in SILS.items() if s.unread}}
    report["wrong"] = report.pop("wrong")  # last in the file
    (WORK / "truths.json").write_text(json.dumps({hex(a): t[:2] for a, t in sorted(truths.items())}) + "\n")
    (WORK / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "wrong"}, indent=1))
    print("wrong rows", len(report["wrong"]), "closed rows that lack a target", len(report["closedLacking"]))
    return 0


# ---------------------------------------------------------------- a folder of library images
def total(reports: list) -> dict:
    """The tables of several reports added up."""
    found = {"rows": defaultdict(Counter), "likely": defaultdict(Counter), "targetSets": Counter()}
    for report in reports:
        for part in ("rows", "likely"):
            for key, counts in report[part].items():
                found[part][key].update(counts)
        found["targetSets"].update(report["targetSets"])
    return {"images": len(reports), "rows": {k: dict(v) for k, v in sorted(found["rows"].items())},
            "likely": {k: dict(v) for k, v in sorted(found["likely"].items())},
            "targetSets": dict(sorted(found["targetSets"].items())),
            "wrong": sum(len(r["wrong"]) for r in reports),
            "closedLacking": sum(len(r["closedLacking"]) for r in reports)}


def images(options) -> int:
    """Lay out each image of package_images.py, run the reader on its stripped copy and compare, several at once."""
    work = options.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    chosen = [folder for folder in sorted(options.images.resolve().iterdir())
              if (folder / "image.json").exists() and (not options.image or folder.name in options.image)]

    def one(folder: Path):
        image = json.loads((folder / "image.json").read_text())
        here, module = work / folder.name, image["modules"][0]
        paths = image.get("paths") or {kind: f"{image['name']}.{kind}"
                                       for kind in ("full", "macho", "dSYM", "ll", "sil")}
        shutil.rmtree(here, ignore_errors=True)
        (here / "modules" / module).mkdir(parents=True)
        for name, target in {"image.json": "image.json", "program.full": paths["full"], "program.macho": paths["macho"],
                             "program.dSYM": paths["dSYM"], f"modules/{module}/0000-{module}.ll": paths["ll"],
                             f"modules/{module}/module.sil": paths["sil"]}.items():
            (here / name).symlink_to(folder / target)
        with (here / "rows.json").open("w") as out:
            read = subprocess.run([str(options.reader), "swift-slot-calls", "--input", str(here / "program.macho")],
                                  stdout=out)
        if read.returncode != 0:
            return folder.name, None, "the reader failed"
        if not json.loads((here / "rows.json").read_text())["calls"]:
            return folder.name, None, "no indirect call"
        with (here / "compare.log").open("w") as log:
            command = [sys.executable, "-I", "-B", str(HERE / "truth_at_scale.py"), "compare", "--work", str(here),
                       "--wrapper", shlex.join(options.wrapper)]
            if subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode != 0:
                return folder.name, None, "the comparison failed, see compare.log"
        return folder.name, json.loads((here / "report.json").read_text()), ""

    reports, failed = [], 0
    with ThreadPoolExecutor(options.processes) as pool:
        for name, report, note in pool.map(one, chosen):
            print(name, note or f"wrong rows {len(report['wrong'])}", flush=True)
            failed += report is None and note != "no indirect call"
            if report:
                reports.append(report)
    added = total(reports)
    (work / "total.json").write_text(json.dumps(added, indent=1) + "\n")
    print(json.dumps(added, indent=1))
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    wrapper = {"default": [], "type": shlex.split, "help": "a command that each compiler run goes through"}
    step = steps.add_parser("emit")
    step.add_argument("--log", required=True, type=Path)
    step.add_argument("--work", required=True, type=Path)
    step.add_argument("--module", required=True, nargs="+")
    step.add_argument("--wrapper", **wrapper)
    step = steps.add_parser("twin")
    step.add_argument("--program", required=True, type=Path)
    step.add_argument("--reader", required=True, type=Path)
    step.add_argument("--work", required=True, type=Path)
    step = steps.add_parser("compare")
    step.add_argument("--work", required=True, type=Path)
    step.add_argument("--objects", type=Path, help="the folder of the build's object files")
    step.add_argument("--wrapper", **wrapper)
    step = steps.add_parser("images")
    step.add_argument("--images", required=True, type=Path, help="the output folder of package_images.py")
    step.add_argument("--reader", required=True, type=Path)
    step.add_argument("--work", required=True, type=Path)
    step.add_argument("--image", nargs="+", help="only these image folders")
    step.add_argument("--processes", type=int, default=max(1, (os.cpu_count() or 3) - 2))
    step.add_argument("--wrapper", **wrapper)
    options = parser.parse_args()
    return {"emit": emit, "twin": twin, "compare": compare, "images": images}[options.step](options)


if __name__ == "__main__":
    sys.exit(main())
