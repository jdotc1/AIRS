#!/usr/bin/env python3
"""Write what the compiler says about the function tables of the owned images. Maintainer script; needs Xcode.

Every value comes from the compiler IR and from Apple's and Swift's tools on the
linked twin (nm, otool, dyld_info, lipo, swift-demangle). No table is decoded from
image bytes, and no reader of the metadata or of the function map is used.

The IR names what each word of a descriptor and each slot of a witness table
refers to. Methods, overrides and requirements are located by the types the
compiler gives the members of a descriptor constant. The script stops when

- the records of a section, or the elements of a list of async parts, do not
  agree with the section's size in the twin;
- a function that a table names does not lie in a section with instructions;
- the arrays of two modules in one list of async parts do not stand in the
  order in which the modules were linked;
- a slot of a witness table holds something else, by the twin's fixups, than the
  IR says.

    python3 truth.py --build BUILD --older OLDER --output truth

BUILD is the output folder of build.py beside this script, OLDER that of the
build.py of the metadata fixtures. Without --older only the images of this
folder are written.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # loading the other scripts must leave no cache beside them
JOBS = 3


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build = load("swift_function_map_build", HERE / "build.py")
# The older truth script imports its own build script as "build".
sys.modules["build"] = build.shared
ir = load("swift_metadata_truth", build.METADATA / "truth.py")
del sys.modules["build"]
TruthError = ir.TruthError

# Flags of a type context descriptor, above bit 16, and of a conformance descriptor.
INITIALIZATION = 0x3
RESILIENT_SUPERCLASS = 1 << 13
OVERRIDE_TABLE = 1 << 14
VTABLE = 1 << 15
RETROACTIVE = 1 << 6
RESILIENT_WITNESSES = 1 << 16
GENERIC_WITNESS_TABLE = 1 << 17
GLOBAL_ACTOR = 1 << 19

KINDS = {16: "class", 17: "struct", 18: "enum"}
DESCRIBED = ("nominal type descriptor for ", "protocol descriptor for ")
# The document's list, its section, and the array each module's compiler output puts there.
LISTS = (("asyncEntries", "__swift_as_entry", "__swift_async_entry_functlets"),
         ("asyncReturns", "__swift_as_ret", "__swift_async_ret_functlets"),
         ("asyncContinuations", "__swift_as_cont", "__swift_async_cont_functlets"))
RECORD_SECTIONS = ("__swift5_types", "__swift5_types2", "__swift5_protos", "__swift5_proto")
METHOD_KINDS = range(1, 7)  # requirement kinds that are functions of a conformance
REFERENCE = re.compile(r"^=?([&*'])(.*?)(?:\+(\d+))?$", re.DOTALL)


class Reference:
    """One word that refers to something: how, to which symbol or string, and how far past it."""

    def __init__(self, word: str) -> None:
        match = REFERENCE.match(word)
        if not match:
            raise TruthError(f"reference not understood: {word}")
        self.form, self.name, self.past = match[1], match[2], int(match[3] or 0)

    @property
    def via(self) -> str:
        return "slot" if self.form == "*" else "direct"


def symbol_of(word, what: str) -> str | None:
    """The symbol a direct reference to a function names; None for zero."""
    if word in (0, None):
        return None
    reference = Reference(word)
    if reference.form != "&" or reference.past:
        raise TruthError(f"{what}: a function word that is not a direct reference: {word}")
    return reference.name


class Twin:
    """What the tools say about the linked image with its symbols."""

    def __init__(self, path: Path) -> None:
        self.defined: dict[str, int] = {}
        self.ambiguous: set[str] = set()
        self.undefined: set[str] = set()
        self.arrays: dict[str, list[int]] = {}  # one name per module for each list of async parts
        for line in ir.run("nm", str(path)).splitlines():
            if match := re.match(r"([0-9a-f]{16}| {16}) (\S) (.*)$", line):
                name = match[3].removeprefix("_")
                if match[2] in "Uu":
                    self.undefined.add(name)
                elif match[2] != "-":
                    address = int(match[1], 16)
                    if name.startswith("__swift_async_") and name.endswith("_functlets"):
                        self.arrays.setdefault(name, []).append(address)
                    if self.defined.setdefault(name, address) != address:
                        self.ambiguous.add(name)
        self.sections: list[dict] = []
        self.image: dict = {"chained": False}
        current, command, segment = None, None, None
        for line in ir.run("otool", "-l", str(path)).splitlines():
            words = line.split()
            if not words:
                continue
            key = words[0]
            if key == "cmd":
                command, current = words[1], None
                if command == "LC_SEGMENT_64":
                    segment = {}
                elif command == "LC_DYLD_CHAINED_FIXUPS":
                    self.image["chained"] = True
            elif key == "Section":
                current = {}
            elif current is not None and key in ("sectname", "segname", "addr", "size", "flags"):
                current[key] = words[1]
                if key == "flags":
                    self.sections.append({"segment": current["segname"], "name": current["sectname"],
                                          "address": int(current["addr"], 16), "size": int(current["size"], 16),
                                          "flags": int(current["flags"], 16)})
                    current = None
            elif command == "LC_SEGMENT_64" and key in ("vmaddr", "fileoff", "filesize"):
                segment[key] = int(words[1], 0)
                if key == "filesize" and segment["fileoff"] == 0 and segment["filesize"]:
                    self.image["imageBase"] = hex(segment["vmaddr"])
            elif command == "LC_UUID" and key == "uuid":
                self.image["uuid"] = words[1]
            elif command == "LC_BUILD_VERSION" and key in ("platform", "minos", "sdk"):
                if key == "platform":
                    self.image["platform"] = {"MACOS": 1}.get(words[1], int(words[1]) if words[1].isdigit() else words[1])
                else:
                    parts = (words[1].split(".") + ["0", "0"])[:3]
                    self.image[{"minos": "minimumOS", "sdk": "sdk"}[key]] = ".".join(parts)
        header = ir.run("otool", "-hv", str(path))
        self.image["fileType"] = "execute" if " EXECUTE " in header else "dylib"
        self.image["architecture"] = ir.run("lipo", "-archs", str(path)).strip()
        self.fixups = {int(address, 16): target for address, target in ir.read_pointers(path)}

    def address(self, name: str) -> int | None:
        """The address of a defined symbol; None when the image imports it."""
        if name in self.ambiguous:
            raise TruthError(f"two addresses for one symbol: {name}")
        if name in self.defined:
            return self.defined[name]
        if name in self.undefined:
            return None
        raise TruthError(f"no symbol in the twin: {name}")

    def section_of(self, address: int) -> dict | None:
        return next((section for section in self.sections
                     if section["address"] <= address < section["address"] + section["size"]), None)

    def text_section(self, name: str) -> dict | None:
        return next((section for section in self.sections
                     if section["segment"] == "__TEXT" and section["name"] == name), None)

    def check_code(self, address: int, name: str) -> None:
        section = self.section_of(address)
        if section is None or not section["flags"] & 0x80000400 or section["flags"] & 0xFF == 8 or address % 4:
            raise TruthError(f"a function is not in a section with instructions: {name} at {hex(address)}")


class Constant:
    """One IR constant: its words with their offsets, and the typed members of a descriptor."""

    def __init__(self, module, name: str) -> None:
        self.name = name
        self.words = module.words(name)
        self.at: dict[int, object] = {}
        offset = 0
        for word in self.words:
            self.at[offset] = word
            if isinstance(word, list):
                offset += len(word[1]) if word[0] == "i8" and isinstance(word[1], list) else int(word[0][1:]) // 8
            elif isinstance(word, str) and word.startswith("=") or word is None:
                offset += 8
            else:
                offset += 4
        kind = module.constant(name)[0]
        self.size = offset
        if self.size > module.layout(kind)[0]:
            raise TruthError(f"the words of a constant do not fit its type: {name}")
        self.members: dict[str, list[int]] = {}
        resolved = module.resolve(kind)
        if resolved[0] == "struct":
            for member, at in zip(resolved[2], module.members(resolved)[0]):
                if member[0] == "named":
                    self.members.setdefault(member[1].removeprefix("%swift."), []).append(at)

    def word(self, offset: int):
        if offset not in self.at:
            raise TruthError(f"no word at offset {offset} of {self.name}")
        return self.at[offset]


class Image:
    def __init__(self, name: str, folder: Path, ir_names: list[str]) -> None:
        self.name = name
        self.twin = Twin(folder / f"{name}.full")
        self.modules = [ir.Module((folder / item).read_text()) for item in ir_names]
        stripped = (folder / f"{name}.macho").read_bytes()
        self.twin.image.update(bytes=len(stripped), sha256=hashlib.sha256(stripped).hexdigest())
        self.gaps: Counter = Counter()
        self.constants: dict[str, Constant] = {}
        self.symbols: dict[str, str | None] = {}
        self.records: dict[str, list] = {}
        self.texts: dict[str, str | None] = {}
        self.anchored: set[int] = set()
        self.descriptor_symbols = {address: symbol for symbol, address in self.twin.defined.items()
                                   if symbol.startswith("$s") and symbol.endswith(("Tq", "Tl", "Tn", "Tb"))}

    def module_of(self, symbol: str):
        found = [module for module in self.modules if symbol in module.definitions]
        if not found:
            raise TruthError(f"{self.name}: not defined in the IR: {symbol}")
        return found[0]

    def constant(self, symbol: str) -> Constant:
        if symbol not in self.constants:
            self.constants[symbol] = Constant(self.module_of(symbol), symbol)
        return self.constants[symbol]

    def text(self, symbol: str) -> str | None:
        if symbol not in self.texts:
            self.texts.update(ir.demangle([symbol]))
        return self.texts[symbol]

    def demangled_name(self, symbol: str) -> str | None:
        line = self.text(symbol) or ""
        name = next((line.removeprefix(prefix) for prefix in DESCRIBED if line.startswith(prefix)), None)
        if name is None:
            return None
        name = re.sub(r"\(([^()]*) in _[0-9A-F]{32}\)", r"\1", name)
        previous = None
        while name != previous:
            previous, name = name, re.sub(r"(?<=\w)<[^<>]*>", "", name)
        return name

    def context_name(self, symbol: str) -> str | None:
        """The full name of a type or protocol, from the IR's context chain or from the demangler."""
        if self.twin.address(symbol) is None:
            return self.demangled_name(symbol)

        def walk(current: str) -> str | None:
            words = self.constant(current).words
            kind = words[0] & 0x1F
            if kind == 1:  # extension: the demangler writes the whole name
                return None
            if kind == 2:  # anonymous
                return parent(words[1])
            if not isinstance(words[2], str):
                raise TruthError(f"{self.name}: a context without a name: {current}")
            strings = Reference(words[2]).name.split("\0")
            name = strings[0]
            if kind >= 16 and words[0] >> 16 & 0x4:  # importInfo: tagged strings follow the name
                tags = {}
                for value in strings[1:]:
                    if not value:
                        break
                    tags[value[0]] = value[1:]
                name = tags.get("N", name)
                if "R" in tags:
                    name = f"related decl '{tags['R']}' for {name}"
            if kind == 0:
                return name
            above = parent(words[1])
            return None if above is None else f"{above}.{name}"

        def parent(word) -> str | None:
            target = Reference(word).name
            if self.twin.address(target) is None:
                if target.endswith("MXM"):
                    return self.demangled_module(target)
                return self.demangled_name(target)
            return walk(target)

        name = walk(symbol)
        official = self.demangled_name(symbol)
        if name is None:
            return official
        if official != name:
            self.gaps["namesThatDifferFromTheDemangler"] += 1
        return name

    def demangled_module(self, symbol: str) -> str:
        return "__C" if symbol == "$sSoMXM" else "Swift" if symbol == "$ssMXM" else symbol

    def note(self, symbol: str | None, role: str = "function") -> str | None:
        """Records the address of a function symbol and what it leads to; returns the symbol."""
        if symbol is None or symbol in self.symbols:
            return symbol
        address = self.twin.address(symbol)
        self.symbols[symbol] = None if address is None else hex(address)
        if address is None:
            return symbol
        if symbol.endswith(("Tu", "Twc")):
            words = self.constant(symbol).words
            body = Reference(words[0])
            code = self.twin.address(body.name)
            if body.form != "&" or body.past or code is None or not isinstance(words[1], int):
                raise TruthError(f"{self.name}: a record that is not understood: {symbol}")
            self.twin.check_code(code, body.name)
            self.symbols[body.name] = hex(code)
            self.records[symbol] = [body.name, words[1]]
        else:
            self.twin.check_code(address, symbol)
        return symbol

    def anchor(self, address: int) -> None:
        """Counts a method or requirement descriptor and whether a symbol confirms its place."""
        if address in self.descriptor_symbols:
            self.anchored.add(address)
        else:
            self.gaps["methodAndRequirementDescriptorsWithoutASymbol"] += 1

    def listed(self, section: str) -> list[str]:
        """The descriptors that the records of one section point to, in every module."""
        targets = [word for module in self.modules for word in module.records(section)]
        held = self.twin.text_section(section)
        size = held["size"] if held else 0
        if size != 4 * len(targets):
            raise TruthError(f"{self.name}: {section} holds {size} bytes, the IR has {len(targets)} records")
        names = []
        for target in targets:
            reference = Reference(target)
            if reference.form != "&":
                raise TruthError(f"{self.name}: a record that is not direct: {target}")
            names.append(reference.name)
        if len(set(names)) != len(names):
            raise TruthError(f"{self.name}: {section} names a descriptor twice")
        return names

    # -------------------------------------------------------------- types

    def type_entry(self, symbol: str) -> dict:
        constant = self.constant(symbol)
        address = self.twin.address(symbol)
        flags = constant.word(0)
        kind = KINDS[flags & 0x1F]
        high = flags >> 16 & 0xFFFF
        generic = bool(flags & 0x80)
        entry = {"symbol": symbol, "address": hex(address), "kind": kind, "name": self.context_name(symbol),
                 "text": self.text(symbol), "generic": generic,
                 "accessor": self.note(symbol_of(constant.word(12), symbol)), "completion": None}
        resilient = kind == "class" and bool(high & RESILIENT_SUPERCLASS)
        after = (44 if kind == "class" else 28) + (4 if resilient else 0)
        initialization = high & INITIALIZATION
        if initialization:
            if generic or initialization == 3:
                raise TruthError(f"{self.name}: metadata initialization not understood: {symbol}")
            at = after + (8 if initialization == 1 else 0)
            completion = symbol_of(constant.word(at), symbol)
            if completion is not None and not completion.endswith("Mr"):
                raise TruthError(f"{self.name}: not a completion function: {completion}")
            entry["completion"] = self.note(completion)
            after = at + 4
        entry["initialization"] = initialization
        entry["resilientSuperclass"] = resilient
        methods = constant.members.get("method_descriptor", [])
        overrides = constant.members.get("method_override_descriptor", [])
        vtable = kind == "class" and bool(high & VTABLE)
        overriding = kind == "class" and bool(high & OVERRIDE_TABLE)
        if bool(methods) != vtable or bool(overrides) != overriding:
            raise TruthError(f"{self.name}: the flags and the members of a descriptor disagree: {symbol}")
        if methods:
            start = methods[0]
            if constant.word(start - 4) != len(methods) or (not generic and start - 8 != after):
                raise TruthError(f"{self.name}: a method table that is not understood: {symbol}")
            entry["methodTableOffset"] = constant.word(start - 8)
            entry["methods"] = []
            for at in methods:
                self.anchor(address + at)
                entry["methods"].append({"address": hex(address + at), "flags": constant.word(at),
                                         "function": self.note(symbol_of(constant.word(at + 4), symbol))})
        if overrides:
            if constant.word(overrides[0] - 4) != len(overrides):
                raise TruthError(f"{self.name}: an override table that is not understood: {symbol}")
            entry["overrides"] = [{"address": hex(address + at), "class": constant.word(at),
                                   "method": constant.word(at + 4),
                                   "function": self.note(symbol_of(constant.word(at + 8), symbol))}
                                  for at in overrides]
        if constant.members.get("method_default_override_descriptor"):
            self.gaps["defaultOverrideTableEntriesNotListed"] += len(
                constant.members["method_default_override_descriptor"])
        if generic:
            self.gaps["genericTypesWhoseMetadataPatternIsNotListed"] += 1
        return entry

    def resolve_overrides(self, types: list[dict]) -> None:
        """Turns the class and method words of each override into symbols and positions."""
        positions = {int(method["address"], 16): (entry["symbol"], index)
                     for entry in types for index, method in enumerate(entry.get("methods", []))}
        for entry in types:
            for override in entry.get("overrides", []):
                reference = Reference(override["class"])
                address = self.twin.address(reference.name)
                override["class"] = {"symbol": reference.name, "via": reference.via,
                                     "address": None if address is None else hex(address),
                                     "name": self.context_name(reference.name)}
                reference = Reference(override["method"])
                address = self.twin.address(reference.name)
                if address is None:
                    if reference.past > 1:
                        raise TruthError(f"{self.name}: an offset into an imported method")
                    override["method"] = {"symbol": reference.name, "via": reference.via}
                    continue
                # "+1" of a pointer slot is the indirect bit, not a distance.
                address += reference.past if reference.form == "&" else 0
                owner, index = positions.get(address, (None, None))
                if owner != override["class"]["symbol"]:
                    raise TruthError(f"{self.name}: an override of a local method outside its class's table")
                override["method"] = {"address": hex(address), "index": index, "via": reference.via}

    # ---------------------------------------------------------- protocols

    def protocol_entry(self, symbol: str) -> dict:
        constant = self.constant(symbol)
        address = self.twin.address(symbol)
        flags = constant.word(0)
        offsets = constant.members.get("protocol_requirement", [])
        if flags & 0x1F != 3 or constant.word(16) != len(offsets):
            raise TruthError(f"{self.name}: a protocol descriptor that is not understood: {symbol}")
        requirements = []
        for at in offsets:
            self.anchor(address + at)
            requirement = {"address": hex(address + at), "flags": constant.word(at), "default": None}
            word = constant.word(at + 4)
            if word not in (0, None):
                if requirement["flags"] & 0xF in METHOD_KINDS:
                    requirement["default"] = self.note(symbol_of(word, symbol))
                else:
                    requirement["otherDefault"] = True
            requirements.append(requirement)
        return {"symbol": symbol, "address": hex(address), "name": self.context_name(symbol),
                "text": self.text(symbol), "resilient": bool(flags >> 17 & 1), "requirements": requirements}

    # -------------------------------------------------------- conformances

    def conformance_entry(self, symbol: str, protocols: dict[str, dict], requirements: dict[int, tuple]) -> dict:
        constant = self.constant(symbol)
        address = self.twin.address(symbol)
        flags = constant.word(12)
        protocol = Reference(constant.word(0))
        local = self.twin.address(protocol.name)
        entry = {"symbol": symbol, "address": hex(address), "text": self.text(symbol), "flags": flags,
                 "protocol": self.context_name(protocol.name), "protocolSymbol": protocol.name,
                 "protocolVia": protocol.via, "protocolAddress": None if local is None else hex(local),
                 "witnessTable": None}
        kind = flags >> 3 & 0x7
        type_word = Reference(constant.word(4))
        if kind == 2:  # the name of an Objective-C class
            entry["type"] = f"__C.{type_word.name}"
        elif kind in (0, 1):
            entry["type"] = self.context_name(type_word.name)
        else:
            raise TruthError(f"{self.name}: a type reference kind that is not understood: {symbol}")

        position = 16
        if flags & RETROACTIVE:
            position += 4
        position += 12 * (flags >> 8 & 0xFF) + 8 * (flags >> 24 & 0xFF)
        if flags & RESILIENT_WITNESSES:
            count = constant.word(position)
            position += 4
            entry["resilient"] = []
            for _ in range(count):
                requirement = Reference(constant.word(position))
                target = self.twin.address(requirement.name)
                if target is None:
                    held = {"symbol": requirement.name, "via": requirement.via}
                else:
                    target += requirement.past if requirement.form == "&" else 0
                    if target not in requirements:
                        raise TruthError(f"{self.name}: a witness for something that is no requirement")
                    owner, index = requirements[target]
                    if owner != protocol.name:
                        raise TruthError(f"{self.name}: a witness for another protocol's requirement")
                    held = {"address": hex(target), "index": index, "via": requirement.via}
                listed = not (target is None and requirement.name.endswith(("Tl", "Tn", "Tb")))
                if target is not None:
                    listed = protocols[protocol.name]["requirements"][held["index"]]["flags"] & 0xF in METHOD_KINDS
                # Associated types and conformances are not functions of the conformance: their
                # witness is not looked at.
                item = {"address": hex(address + position), "requirement": held, "listed": listed}
                if listed:
                    item["function"] = self.note(symbol_of(constant.word(position + 4), symbol))
                entry["resilient"].append(item)
                position += 8
        if flags & GENERIC_WITNESS_TABLE:
            position += 12
        if flags & GLOBAL_ACTOR:
            position += 8
        if position != constant.size:
            raise TruthError(f"{self.name}: {symbol} has {constant.size} bytes, its flags call for {position}")

        if (word := constant.word(8)) not in (0, None):
            table = Reference(word)
            if table.form != "&" or table.past:
                raise TruthError(f"{self.name}: a witness table that is not direct: {symbol}")
            entry["witnessTable"] = self.witness_table(table.name, symbol, protocols.get(protocol.name))
        return entry

    def witness_table(self, name: str, conformance: str, protocol: dict | None) -> dict:
        constant = self.constant(name)
        address = self.twin.address(name)
        slots = []
        for index, word in enumerate(constant.words):
            slot = address + 8 * index
            if word is None:
                if slot in self.twin.fixups:
                    raise TruthError(f"{self.name}: a fixup in an empty slot of {name}")
                slots.append(None)
                continue
            reference = Reference(word)
            target = self.twin.address(reference.name) if reference.form == "&" else None
            found = self.twin.fixups.get(slot)
            expected = reference.name if target is None else hex(target + reference.past)
            if found is None or (found.lower() != expected if target is not None else found != expected):
                raise TruthError(f"{self.name}: slot {index} of {name} is {found} by the fixups, {expected} by the IR")
            slots.append(reference.name)
        if slots[0] != conformance:
            raise TruthError(f"{self.name}: {name} does not begin with its conformance")
        if protocol is not None:
            if len(slots) != 1 + len(protocol["requirements"]):
                raise TruthError(f"{self.name}: {name} and its protocol differ in length")
            for symbol, requirement in zip(slots[1:], protocol["requirements"]):
                if requirement["flags"] & 0xF in METHOD_KINDS:
                    self.note(symbol)
        return {"symbol": name, "address": hex(address), "slots": slots}

    # ---------------------------------------------------------- the image

    def truth(self) -> str:
        sections = []
        for name in RECORD_SECTIONS:
            if held := self.twin.text_section(name):
                sections.append({"name": name, "address": hex(held["address"]), "bytes": held["size"],
                                 "records": held["size"] // 4})
        types = [self.type_entry(symbol)
                 for section in ("__swift5_types", "__swift5_types2") for symbol in self.listed(section)]
        types.sort(key=lambda item: int(item["address"], 16))
        self.resolve_overrides(types)
        protocols = {symbol: self.protocol_entry(symbol) for symbol in self.listed("__swift5_protos")}
        requirements = {int(item["address"], 16): (symbol, index)
                        for symbol, entry in protocols.items() for index, item in enumerate(entry["requirements"])}
        conformances = [self.conformance_entry(symbol, protocols, requirements)
                        for symbol in self.listed("__swift5_proto")]
        conformances.sort(key=lambda item: int(item["address"], 16))

        parts = {}
        for key, name, array in LISTS:
            held_by = [module.words(constant) for module in self.modules for constant in module.placed(name)]
            targets = [word for words in held_by for word in words]
            held = self.twin.text_section(name)
            size = held["size"] if held else 0
            if size != 4 * len(targets):
                raise TruthError(f"{self.name}: {name} holds {size} bytes, the IR has {len(targets)} elements")
            if held:
                sections.append({"name": name, "address": hex(held["address"]), "bytes": size,
                                 "records": len(targets)})
            # The twin names where each module's array begins, which fixes the order of the modules.
            starts, position = [], held["address"] if held else 0
            for words in held_by:
                starts.append(position)
                position += 4 * len(words)
            if starts != sorted(self.twin.arrays.get(array, [])):
                raise TruthError(f"{self.name}: the arrays in {name} do not stand where the IR's order puts them")
            parts[key] = [[hex(held["address"] + 4 * index), self.note(symbol_of(word, name))]
                          for index, word in enumerate(targets)]

        if unused := set(self.descriptor_symbols) - self.anchored:
            raise TruthError(f"{self.name}: {self.descriptor_symbols[min(unused)]} stands at {hex(min(unused))}, "
                             "where the IR puts no method or requirement")
        defined = {symbol for module in self.modules for symbol in module.definitions
                   if symbol.startswith("$s") and symbol.endswith(("Mn", "Mp", "Mc"))}
        listed = {entry["symbol"] for entry in [*types, *protocols.values(), *conformances]}
        if missed := defined - listed:
            self.gaps["descriptorsInTheIRThatNoRecordLists"] += len(missed)

        return ir.render({
            "image": self.twin.image,
            "sections": sections,
            "types": types,
            "protocols": sorted(protocols.values(), key=lambda item: int(item["address"], 16)),
            "conformances": conformances,
            **parts,
            "symbols": self.symbols,
            "records": self.records,
            "gaps": dict(self.gaps),
        })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", required=True, type=Path, help="output folder of build.py beside this script")
    parser.add_argument("--older", type=Path, help="output folder of the metadata fixtures' build.py")
    parser.add_argument("--output", required=True, type=Path, help="folder that receives NAME.json")
    parser.add_argument("--only", action="append", help="write the truth of this image (repeatable)")
    options = parser.parse_args()
    wanted = [(image.name, options.build.resolve(), image.ir_names()) for image in build.IMAGES]
    if options.older:
        wanted += [(image.name, options.older.resolve(), [f"{image.name}.ll"])
                   for image in build.shared.IMAGES if image.source.endswith(".swift")]
    if options.only:
        unknown = set(options.only) - {name for name, _, _ in wanted}
        if unknown:
            parser.error(f"unknown image: {', '.join(sorted(unknown))}")
        wanted = [item for item in wanted if item[0] in options.only]

    def one(item) -> str:
        try:
            return Image(*item).truth()
        except TruthError as error:
            raise TruthError(f"{item[0]}: {error}") from None

    try:
        with ThreadPoolExecutor(max_workers=JOBS) as pool:
            documents = list(pool.map(one, wanted))
    except TruthError as error:
        print(error, file=sys.stderr)
        return 1
    options.output.mkdir(parents=True, exist_ok=True)
    total = 0
    for (name, _, _), document in zip(wanted, documents):
        data = document.encode()
        (options.output / f"{name}.json").write_bytes(data)
        total += len(data)
        print(f"{name:18} {len(data):8}")
    print(f"total {total} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
