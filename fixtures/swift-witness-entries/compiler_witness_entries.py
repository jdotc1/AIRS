"""Extract Swift witness entries from four owned compiler-text fixtures.

Inputs are the matching .sil, .ll, .s and linker .map files. No executable
image or product reader participates. Run with INPUT_DIR OUTPUT_DIR. Only
the layouts exhibited by these fixtures are accepted. Unknown structured
forms terminate extraction before any output is written.

SIL identifies implementations and roles. Local ABI indices come from
packed protocol requirement arrays, their emitted aliases and the ordered
table operands. Imported indices require an exact requirement-symbol match
in the owned protocol library. SIL and resilient ordinals stay separate.

Addresses are integer link-map VM addresses in each individual image.
A resilient entry address identifies the relative witness field.
The async slot targets a descriptor. Its function address is tracked separately.
Argument roles come from LLVM definition parameters. Registers are derived
using the arm64 Swift convention for these scalar signatures. They make no
claim about actual use at entry, liveness, or a unique role for shared code.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


FIXTURES = {
    "drawing-o": ("protocols-o", "Protocols"),
    "drawing-arm64e": ("protocols-arm64e", "Protocols"),
    "client-o": ("client-o", "Client"),
    "client-onone": ("client-onone", "Client"),
}


def require(ok, context):
    if not ok:
        raise ValueError(f"Unsupported or inconsistent compiler text in {context}")


def fields(text):
    """Split operands, keeping nested LLVM types, expressions and attributes."""
    depth = start = 0
    quoted = False
    parts = []
    for n, ch in enumerate(text):
        if ch == '"':
            quoted = not quoted
        elif not quoted:
            if ch in "([{<":
                depth += 1
            elif ch in ")]}>":
                depth -= 1
                require(depth >= 0, "nested field")
            elif ch == "," and depth == 0:
                parts.append(text[start:n].strip())
                start = n + 1
    require(depth == 0 and not quoted, "operand list")
    return parts + [text[start:].strip()]


def symbols(text):
    return re.findall(r'@"([^"]+)"', text)


def tables(text, module):
    """Only the fixture module owns rows. Conditional constraints aren't entries."""
    result = []
    header = (r"^sil_witness_table (?:hidden )?(?:<[^\n]+> )?(\w+(?:<\w+>)?): "
              r"(\w+) module " + module + r" \{\n(.*?)^\}")
    for match in re.finditer(header, text, re.M | re.S):
        typ, proto, body = match.groups()
        entries, conditions = [], []
        for line in body.splitlines():
            line = line.partition("//")[0].strip()
            role, operand = line.split(" ", 1)
            if role == "conditional_conformance":
                conditions.append(operand)
                continue
            row = {"silOrdinal": len(entries), "role": role}
            if role == "method":
                name, signature = operand.split(": ", 1)
                signature, witness = signature.rsplit(" : ", 1)
                require(name.startswith("#" + proto + "."), name)
                require(witness == "nil" or re.fullmatch(r"@\$s\w+TW", witness), name)
                row.update(requirement=name[1:], witnessSymbol=None if witness == "nil" else witness[1:],
                           isTypeMember="(Self.Type)" in signature,
                           isAsync=" async " in signature, isThrowing=" throws " in signature)
            else:
                require(role in {"base_protocol", "associated_type", "associated_conformance"}, role)
                name, binding = operand.split("): " if role == "associated_conformance" else ": ", 1)
                row.update(requirement=name.lstrip("("), binding=binding)
            entries.append(row)
        result.append(dict(type=typ, protocol=proto, entries=entries, conditions=conditions))
    count = len(re.findall(r"^sil_witness_table .* module " + module + r" \{$", text, re.M))
    require(result and len(result) == count, module)
    return result


def parameters(line):
    """Use named LLVM parameters only. Unnamed pointers remain pointers."""
    cc = re.search(r"\b(swift(?:tail)?cc)\b", line).group(1)
    args = fields(line.split('TW"(', 1)[1].split(") #", 1)[0])
    dedicated = {"swiftself": "x20", "swifterror": "x21", "swiftasync": "x22", "sret": "x8"}
    kinds, registers = [], {}
    integer = 0
    for item in args:
        ty = item.split()[0]
        require(ty in {"ptr", "i64"}, "non-scalar LLVM parameter")
        attr = re.findall(r"\b(swiftself|swifterror|swiftasync|sret)\b|%(SelfWitnessTable|Self)\b", item)
        require(len(attr) <= 1, "LLVM parameter roles")
        role = "".join(attr[0]) if attr else ty
        kinds.append(role)
        if role in dedicated:
            require(ty == "ptr" and role not in registers, "special LLVM parameter")
            registers[role] = dedicated[role]
        else:
            require(integer < 8, "stack argument")
            if attr:
                require(ty == "ptr" and role not in registers, "metadata parameter")
                registers[role] = f"x{integer}"
            integer += 1
    return dict(cc=cc, parameters=kinds, derivedRegisters=registers)


class Compiler:
    def __init__(self, directory, fixture):
        stem, self.module = FIXTURES[fixture]
        self.fixture = fixture
        self.prefix = f"$s{len(self.module)}{self.module}"

        def read(suffix):
            return (directory / (stem + suffix)).read_text(encoding="utf-8")

        ir, asm, link = read(".ll"), read(".s"), read(".map")
        self.sil = tables(read(".sil"), self.module)
        self.arch = re.search(r"^# Arch: (\w+)$", link, re.M).group(1)
        require(f'target triple = "{self.arch}-apple-macosx' in ir and
                self.arch == ("arm64e" if fixture == "drawing-arm64e" else "arm64"), fixture)
        require("%swift.protocol_requirement = type { i32, i32 }" in ir, "requirement width")

        self.globals = dict(re.findall(r'^@"([^"\n]+)" = (.+)$', ir, re.M))
        self.functions = {}
        for line in ir.splitlines():
            if line.startswith("define "):
                match = re.search(r'@"(\$s\w+TW)"\(', line)
                if match and match[1].startswith(self.prefix):
                    self.functions[match[1]] = parameters(line)

        self.asm = {}
        self.equates = {}
        label = None
        for line in asm.splitlines():
            line = line.partition(";")[0].strip()
            if match := re.fullmatch(r"_(\$s\w+):", line):
                label = match[1]
                self.asm[label] = []
            elif match := re.fullmatch(r"_(\$s\w+) = _(\$s\w+)\+(\d+)(-8)?", line):
                self.equates[match[1]] = (match[2], int(match[3]) + int(match[4] or 0))
                label = None
            elif label and (match := re.fullmatch(r"\.(long|quad|short|space)\s+(.+)", line)):
                self.asm[label].append(match.groups())
            else:
                label = None

        base, size = re.search(r"^(0x\w+)\s+(0x\w+)\s+__TEXT\s+__text\s*$", link, re.M).groups()
        self.text = range(int(base, 16), int(base, 16) + int(size, 16))
        self.map = {}
        live = link.split("# Symbols:", 1)[1].split("# Dead Stripped Symbols:", 1)[0]
        for address, size, sym in re.findall(r"^(0x\w+)\s+(0x\w+)\s+\[\s*\d+\] (.+)$", live, re.M):
            if sym.startswith(("_$s", "_associated conformance ", "_symbolic ", "l_got.$s")):
                self.map.setdefault(sym.removeprefix("_"), set()).add((int(address, 16), int(size, 16)))
        self.protocols = self.protocol_arrays()
        self.conformances = self.descriptors()

    def mapped(self, symbol):
        values = self.map.get(symbol, set())
        require(len(values) == 1, "map symbol " + symbol)
        return next(iter(values))

    def protocol_arrays(self):
        """Layout from the emitted packed type. Confirm aliases with .s and .map."""
        result = {}
        for name, value in self.globals.items():
            if not (name.startswith(self.prefix) and name.endswith("Mp") and "constant <{" in value):
                continue
            typed, body = value.split("}> <{ ", 1)
            types = fields(typed.split("<{ ", 1)[1])
            data = fields(body.split(" }>, section", 1)[0])
            count = types.count("%swift.protocol_requirement")
            begin = len(types) - count
            require(types == ["i32"] * begin + ["%swift.protocol_requirement"] * count and
                    data[4] == f"i32 {count}" and len(types) == len(data), name)
            base, size = self.mapped(name)
            require(count > 0 and size >= begin * 4 + count * 8, name)
            start = base + begin * 4
            rows = []
            for i, item in enumerate(data[begin:]):
                match = re.fullmatch(r"%swift\.protocol_requirement (?:zeroinitializer|\{ i32 (-?\d+), i32 0 \})", item)
                require(match, name)
                rows.append(dict(index=i, address=start + i * 8, flags=int(match[1] or 0) & 0xffffffff, symbol=None))

            table_base = False
            for alias, expr in self.globals.items():
                if "alias %swift.protocol_requirement," not in expr or f'@"{name}"' not in expr:
                    continue
                pos = re.search(r'ptr @"[^"]+", i32 0, i32 (\d+)\)(, i32 -1\))?$', expr)
                require(pos, alias)
                index = int(pos[1]) - begin - bool(pos[2])
                offset = 4 * begin + 8 * index
                require(self.equates.get(alias) == (name, offset) and self.mapped(alias)[0] == base + offset, alias)
                if alias.endswith("TL"):
                    require(index == -1, alias)
                    table_base = True
                else:
                    require(0 <= index < count and rows[index]["symbol"] is None, alias)
                    rows[index]["symbol"] = alias
            require(table_base, name)
            result[name] = rows
        return result

    def indirect(self, got):
        """Follow only a compiler-emitted GOT reference to the external label."""
        label = got.removeprefix("got.")
        require(label != got, got)
        pointer, = symbols(self.globals[got])
        if pointer.endswith(".ptrauth"):
            want = [label, got]
            require(symbols(self.globals[pointer]) == want, got)
        else:
            require(pointer == label, got)
        key = "l_" + got
        return label, self.mapped(key)[0] if key in self.map else None

    def descriptors(self):
        result = {}
        for name, value in self.globals.items():
            if not (name.startswith(self.prefix) and name.endswith("Mc") and "constant " in value):
                continue
            shape = re.fullmatch(r"(?:hidden )?constant (?:%swift\.protocol_conformance_descriptor|\{ [^}]+ \}) "
                                 r"\{ (.*) \}, section .+", value)
            require(shape, name)
            data = fields(shape[1])
            proto, self_ref = symbols(data[0])
            typ, back = symbols(data[1])
            require(self_ref == back == name and typ.startswith(self.prefix), name)
            asm = self.asm[name]
            require(asm[1] == ("long", f"_{typ}-_{name}-4") and data[3] == "i32 " + asm[3][1], name)
            if data[2] == "i32 0":
                require(asm[0] == ("long", f"l_{proto}-_{name}+1") and asm[2] == ("long", "0"), name)
                proto, got = self.indirect(proto)
                table = None
            else:
                table, back = symbols(data[2])
                require(back == name and table.endswith(("WP", "Wp")), name)
                require(asm[0] == ("long", f"_{proto}-_{name}") and
                        asm[2] == ("long", f"_{table}-_{name}-8"), name)
                got = None
            matches = []
            for sil in self.sil:
                simple = sil["type"].split("<")[0]
                protocol = sil["protocol"]
                if (typ in {f"{self.prefix}{len(simple)}{simple}{kind}Mn" for kind in "VC"} and
                        proto.endswith(f"{len(protocol)}{protocol}Mp")):
                    matches.append((sil["type"], protocol))
            require(len(matches) == 1 and matches[0] not in result, name)
            result[matches[0]] = (name, proto, got, table, data)
        mapped = {name for name in self.map if name.startswith(self.prefix) and name.endswith("Mc")}
        require(mapped == {d[0] for d in result.values()}, self.fixture + " conformance list")
        return result

    def table_operands(self, table, name, count):
        shape = re.fullmatch(r"(?:internal |hidden )?(?:constant|global) \[(\d+) x ptr\] \[(.*)\], align 8",
                             self.globals[table])
        require(shape and int(shape[1]) == count + 1, table)
        operands = fields(shape[2])
        address, size = self.mapped(table)
        require(len(operands) == len(self.asm[table]) == count + 1 and size >= len(operands) * 8, table)
        result = []
        for number, (operand, asm) in enumerate(zip(operands, self.asm[table], strict=True)):
            auth = None
            if operand.endswith('.ptrauth"'):
                wrapper, = symbols(operand)
                wrapper_ir = self.globals[wrapper].split(" } { ", 1)[1].split(" }, section", 1)[0]
                operand, key, context, discriminator = fields(wrapper_ir)
                require(symbols(context) == [table], wrapper)
                if number:
                    require(context.endswith(f'ptr @"{table}", i32 0, i32 {number}) to i64)'), wrapper)
                else:
                    require(context == f'i64 ptrtoint (ptr @"{table}" to i64)', wrapper)
                auth = dict(key={"i32 0": "ia", "i32 2": "da"}[key],
                            discriminator=int(discriminator.removeprefix("i64 ")), addressDiversity=True)
            if operand == "ptr @swift_deletedMethodError":
                target, addend = "swift_deletedMethodError", 0
            else:
                target, = symbols(operand)
                if operand == f'ptr @"{target}"':
                    addend = 0
                else:
                    require(operand.replace(" inbounds", "") == f'ptr getelementptr (i8, ptr @"{target}", i64 1)', table)
                    addend = 1
            expression = f'"_{target}"+1' if addend else "_" + target
            if auth:
                if addend:
                    expression = "(" + expression + ")"
                expression += f"@AUTH({auth['key']},{auth['discriminator']},addr)"
            require(asm == ("quad", expression), table)
            if number == 0:
                require(target == name and addend == 0, table)
                header = auth
            else:
                row = dict(entryAddress=address + number * 8, tableWord=number, targetSymbol=target, addend=addend)
                if auth:
                    row["authentication"] = auth
                result.append(row)
        return result, header

    def pairs(self, name, data, count):
        """Retain the relative field address and the exact referenced import."""
        base, size = self.mapped(name)
        asm = self.asm[name]
        require(data[3:5] == ["i32 196608", f"i32 {count}"] and
                asm[4] == ("long", str(count)) and size >= 20 + count * 8, name)
        slots = []
        for i in range(count):
            k = 5 + i * 2
            got, back = symbols(data[k])
            target, again = symbols(data[k + 1])
            require(back == again == name, name)
            req, indirect = self.indirect(got)
            require(asm[k] == ("long", f"l_{got}-_{name}-{k * 4}+1"), req)
            addend = int(f'ptr @"{target}", i64 1)' in data[k + 1])
            ref = f'"_{target}"' if " " in target else "_" + target
            require(asm[k + 1] == ("long", f"{ref}-_{name}-{4 * (k + 1) - addend}"), req)
            slots.append(dict(pairOrdinal=i, entryAddress=base + (k + 1) * 4, requirementSymbol=req,
                              requirementGotAddress=indirect, targetSymbol=target, addend=addend))
        return slots

    def bind(self, source, slot):
        """Match the exact emitted target, never a demangled-name approximation."""
        target = slot["targetSymbol"]
        role = source["role"]
        addend = slot.pop("addend")
        slot["functionAddress"] = None
        if target == "swift_deletedMethodError":
            require(role == "method" and source["witnessSymbol"] is None and not addend, target)
            slot.update(targetAddress=None, targetKind="deletedMethod")
            return
        address, size = self.mapped(target)
        slot["targetAddress"] = address + addend
        if role == "method":
            witness = source["witnessSymbol"]
            require(witness and addend == 0, target)
            if source["isAsync"]:
                require(target == witness + "Tu" and "%swift.async_func_pointer" in self.globals[target], target)
                require(symbols(self.globals[target]) == [witness, target] and
                        self.asm[target][0] == ("long", f"_{witness}-_{target}") and size >= 8, target)
                slot["targetKind"] = "asyncDescriptor"
            else:
                require(target == witness, target)
                slot["targetKind"] = "function"
            code, extent = self.mapped(witness)
            require(code in self.text and code % 4 == 0 and witness in self.functions, witness)
            slot.update(functionAddress=code, llvm=self.functions[witness])
            if not extent:
                slot["zeroSizeMapSymbol"] = True
        elif role == "base_protocol":
            base = self.conformances[(source["binding"].split(":")[0], source["requirement"])]
            require(target == base[3] and not addend, target)
            slot["targetKind"] = "baseTable"
        else:
            prefix = {"associated_type": "symbolic ", "associated_conformance": "associated conformance "}[role]
            require(target.startswith(prefix) and addend == 1 and size > addend, target)
            slot.update(targetKind="data", symbolAddend=addend)

    @staticmethod
    def sil_match(entries, target):
        """Order need not coincide. Each emitted binding has to be unique."""
        if target.startswith("symbolic "):
            role = "associated_type"
        elif target.startswith("associated conformance "):
            role = "associated_conformance"
        elif target.endswith("WP"):
            role = "base_protocol"
        else:
            role = "method"
        candidates = [r for r in entries if r["role"] == role]
        if role == "method":
            wanted = None if target == "swift_deletedMethodError" else target.removesuffix("Tu")
            candidates = [r for r in candidates if r["witnessSymbol"] == wanted]
        require(len(candidates) == 1, target)
        return candidates[0]

    def extract(self, library):
        groups, omitted = [], []
        for sil in self.sil:
            desc = self.conformances.get((sil["type"], sil["protocol"]))
            if not desc:
                require(not any(r.get("witnessSymbol") in self.functions for r in sil["entries"]),
                        "SIL without emitted descriptor")
                omitted.append(dict(**sil, reason="noLocalLLVMOrMapDescriptor"))
                continue
            name, proto, got, table, data = desc
            entries = sil["entries"]
            group = dict(sil, conformanceSymbol=name, conformanceAddress=self.mapped(name)[0],
                         protocolSymbol=proto, protocolAddress=None, tableSymbol=table,
                         tableAddress=None, entries=[])
            if table:
                descriptors = self.protocols[proto]
                require(len(descriptors) == len(entries), name)
                slots, header = self.table_operands(table, name, len(descriptors))
                group.update(storage="table" if table.endswith("WP") else "pattern",
                             protocolAddress=self.mapped(proto)[0], tableAddress=self.mapped(table)[0],
                             indexSource=self.fixture)
                if header:
                    group["headerAuthentication"] = header
            else:
                slots = self.pairs(name, data, len(entries))
                descriptors = library.protocols.get(proto, [])
                group.update(storage="resilient", protocolGotAddress=got,
                             indexSource=library.fixture if descriptors else None)

            for slot in slots:
                source = self.sil_match(entries, slot["targetSymbol"])
                self.bind(source, slot)
                if table:
                    req = descriptors[slot["tableWord"] - 1]
                    slot.update(index=req["index"], requirementAddress=req["address"],
                                requirementSymbol=req["symbol"], requirementFlags=req["flags"])
                else:
                    exact = [r for r in descriptors if r["symbol"] == slot["requirementSymbol"]]
                    require((len(exact) == 1) if descriptors else not exact, slot["requirementSymbol"])
                    slot.update(index=exact[0]["index"] if exact else None, requirementAddress=None)
                    if exact:
                        slot["libraryRequirementAddress"] = exact[0]["address"]
                group["entries"].append({**source, **slot})
            require(sorted(row["silOrdinal"] for row in group["entries"]) == list(range(len(entries))), name)
            if descriptors:
                indices = sorted(row["index"] for row in group["entries"])
                require(indices == list(range(len(descriptors))), name)
            groups.append(group)

        all_entries = [r for group in groups for r in group["entries"]]
        code = [row for row in all_entries if row["functionAddress"] is not None]
        counts = dict(conformances=len(groups), entries=len(all_entries),
                      indexed=sum(row["index"] is not None for row in all_entries),
                      functions=len(code), distinctFunctions=len({row["functionAddress"] for row in code}),
                      zeroSizeMapSymbols=sum("zeroSizeMapSymbol" in row for row in code),
                      bothMetadataNames=sum({"Self", "SelfWitnessTable"} <= set(row["llvm"]["parameters"])
                                            for row in code),
                      silOnlyConformances=len(omitted), silOnlyEntries=sum(len(g["entries"]) for g in omitted),
                      storage=dict(Counter(group["storage"] for group in groups)),
                      targets=dict(Counter(row["targetKind"] for row in all_entries)))
        return dict(fixture=self.fixture, arch=self.arch, counts=counts, conformances=groups, silOnly=omitted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    results = {}
    library = Compiler(args.inputs, "drawing-o")
    for key in FIXTURES:
        fixture = library if key == library.fixture else Compiler(args.inputs, key)
        path = args.output / (key + ".json")
        require(not path.exists(), "existing result " + path.name)
        results[path] = fixture.extract(library)
    for path, doc in results.items():
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(doc, ensure_ascii=True, separators=(",", ":")) + "\n")
        require(json.loads(path.read_text(encoding="utf-8")) == doc, path.name)
        print(doc["fixture"], json.dumps(doc["counts"], sort_keys=True))


if __name__ == "__main__":
    main()
