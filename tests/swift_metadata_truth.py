"""Compare a Swift runtime metadata document with the compiler's truth for one owned image.

The contract is docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md. The truth is
fixtures/swift-runtime-metadata/truth/NAME.json with the image's entry in
manifest.json. No image bytes are read and no reader is imported.

    python3 tests/swift_metadata_truth.py DOCUMENT.json NAME

`expected()` turns the compiler's constants ("words") into the document that the
contract calls for. A value the truth cannot give is a `Hole`: the key must be
there (or may be, for `OPTIONAL`), and its value is only checked for its form.

Not checked against the truth, because it cannot say:

- addresses of functions and of data without a symbol in the truth: `accessor`,
  `witnessTable`, a requirement's `default` (also which function it is), the
  target of an accessor, shape, Objective-C protocol record or class name
  reference. Only presence and spelling of an address are checked;
- the text of a type string that the truth has no official text for (bound
  generics the demangler could not be given a stand-in for, constrained
  existentials), and the name of an existential shape. It must be there;
- imported names that need substitutions to read, and an imported symbol whose
  spelling the local symbol's name abbreviates (it must still be a bind target
  of this image with the right ending);
- `form` of a reference declined for want of chained fixups;
- `importsFormat`; `importCount` beyond "no less than the distinct bind targets";
  `formats` of an image without any fixup;
- anything about hostile input, refusals, limits, or bytes of the document
  (key order and escaping), and that symbols are not read as evidence.

Taken from the build, not from the truth files: `bytes`, `sha256`, `fileType`,
`architecture` and the use of chained fixups come from the manifest; `imageBase`
is the linker's default for the file type; `formats` is the linker's format for
the target; `swiftABI` 7 and `swiftLanguage` are those of the toolchain.

How a document name differs from the official demangled text (contract 8.5); the
function `spelled` is the one place that applies it:

1. a private name has no discriminator: `(X in _32HEX)` is `X`;
2. an extension context has no generic signature (`T< where ...>`, `T<A where ...>`);
3. `<<opaque return type of X>>` is `<<opaque return type in PARENT>>` for a local
   descriptor and `<<opaque return type of SYMBOL>>` for an imported one;
4. `X #1 in f() -> R` is PARENT.X: the image does not name the function.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures/swift-runtime-metadata"

# Every `declined` reason a fixture may show, with its cause. There are no
# unrecognized flags in any of these images, so `unrecognizedFlags` is never allowed.
ACCESSOR = "the compiler names a type through an accessor function (a 0x09 reference)"
OBJC = "a generic or protocol requirement names an Objective-C protocol (bit 1 of its word)"
UNFIXED = "linked with -no_fixup_chains, so no pointer slot can be resolved"
EXPLAINED: dict[str, dict[str, str]] = {
    "client": {},
    "corners": {},
    "defaults": {},
    "functions": {},
    "generics": {"objcProtocolReference": OBJC},
    "imports": {"objcProtocolReference": OBJC},
    "kinds-arm64e": {"objcProtocolReference": OBJC},
    "kinds-no-chained": {"objcProtocolReference": OBJC, "noChainedFixups": UNFIXED,
                         "reference:noChainedFixups": UNFIXED},
    "kinds-o": {"objcProtocolReference": OBJC},
    "kinds-onone": {"objcProtocolReference": OBJC},
    "legacy": {},
    "library": {},
    "names-off": {"objcProtocolReference": OBJC},
    "older": {"accessorReference": ACCESSOR},
    "plain-c": {},
    "reflection-off": {"objcProtocolReference": OBJC},
    "views": {},
}

TYPE_KINDS = {16: "class", 17: "struct", 18: "enum"}
CONTEXT_KINDS = {0: "module", 1: "extension", 2: "anonymous", 3: "protocol", 4: "opaqueType", **TYPE_KINDS}
PARAMETER_KINDS = {0: "type", 1: "pack", 2: "value"}
REQUIREMENT_KINDS = {0: "conformance", 1: "sameType", 2: "superclass", 3: "sameConformance",
                     4: "sameShape", 5: "invertedProtocols", 31: "layout"}
PROTOCOL_REQUIREMENTS = ("baseProtocol", "method", "init", "getter", "setter", "readCoroutine",
                         "modifyCoroutine", "associatedType", "associatedConformance")
CLASS_BITS = {6: "defaultOverrideTable", 7: "actor", 8: "defaultActor", 12: "negativeImmediateMembers",
              13: "resilientSuperclass", 14: "overrideTable", 15: "vtable"}
CONFORMANCE_TRAITS = {6: "retroactive", 7: "synthesizedNonunique", 16: "resilientWitnesses",
                      17: "genericWitnessTable", 18: "conformanceOfProtocol", 19: "globalActorIsolation"}
FIELD_KINDS = ("struct", "class", "enum", "multiPayloadEnum", "protocol", "classProtocol",
               "objcProtocol", "objcClass")
INVERTIBLE = ("Copyable", "Escapable")
STANDARD = {"SH": "Swift.Hashable", "SQ": "Swift.Equatable", "ST": "Swift.Sequence", "Sl": "Swift.Collection",
            "SL": "Swift.Comparable", "SE": "Swift.Encodable", "Se": "Swift.Decodable",
            "SY": "Swift.RawRepresentable", "Sj": "Swift.Numeric", "Sz": "Swift.BinaryInteger",
            "Sa": "Swift.Array", "SD": "Swift.Dictionary", "Sq": "Swift.Optional", "SS": "Swift.String",
            "Si": "Swift.Int", "Su": "Swift.UInt", "Sb": "Swift.Bool", "Sd": "Swift.Double",
            "Sh": "Swift.Set", "ScA": "Swift.Actor", "ScM": "Swift.MainActor"}
ADDRESS = re.compile(r"0x(0|[1-9a-f][0-9a-f]*)\Z")


class Hole:
    """A value the truth cannot give. `accepts` checks what can still be said about it."""

    def __init__(self, what: str, accepts=None, optional: bool = False) -> None:
        self.what, self.optional = what, optional
        self.accepts = accepts or (lambda value: isinstance(value, str) and value != "")

    def holds(self, value) -> bool:
        try:
            return bool(self.accepts(value))
        except TypeError:  # a list or object where one word belongs
            return False


SOME_TEXT = Hole("some text")
SOME_ADDRESS = Hole("an address", lambda value: isinstance(value, str) and bool(ADDRESS.match(value)))
OPTIONAL = Hole("anything", lambda value: True, optional=True)


class TruthGap(ValueError):
    """The truth does not have the shape this module reads."""


def image_names() -> list[str]:
    return sorted(path.stem for path in (FIXTURES / "truth").glob("*.json"))


def load_truth(name: str) -> dict:
    truth = json.loads((FIXTURES / "truth" / f"{name}.json").read_bytes())
    manifest = json.loads((FIXTURES / "manifest.json").read_bytes())
    truth["name"] = name
    truth["manifest"] = next(entry for entry in manifest["images"] if entry["name"] == name)
    return truth


def pruned(entry: dict) -> dict:
    """Contract 12.1: leave out false and empty values. Zero is a value."""
    return {key: value for key, value in entry.items()
            if not (value is None or value is False or (isinstance(value, (str, list, dict)) and not value))}


class Words:
    """One constant of the compiler, read by byte offset."""

    def __init__(self, symbol: str, words: list) -> None:
        self.symbol, self.items, offset = symbol, {}, 0
        for word in words:
            if isinstance(word, list):
                size = len(word[1]) if isinstance(word[1], list) else {"i16": 2, "i8": 1}[word[0]]
                value = word[1]
            else:
                size, value = 4, word
            self.items[offset] = (size, value)
            offset += size
        self.length, self.position = offset, 0

    def take(self, size: int):
        held = self.items.get(self.position)
        if held is None or held[0] != size:
            raise TruthGap(f"{self.symbol}: no {size}-byte word at offset {self.position}")
        self.position += size
        return held[1]

    def u32(self) -> int:
        value = self.take(4)
        if not isinstance(value, int):
            raise TruthGap(f"{self.symbol}: expected a number at offset {self.position - 4}")
        return value & 0xFFFFFFFF

    def u16(self) -> int:
        return self.take(2) & 0xFFFF

    def u8(self) -> int:
        return self.take(1) & 0xFF

    def pointer(self):
        """The reference text, or None for a null word."""
        value = self.take(4)
        return None if value == 0 else value

    def align(self) -> None:
        while self.position % 4 and self.position < self.length:
            self.take(self.items[self.position][0])
        self.position = (self.position + 3) // 4 * 4

    def skip(self, count: int) -> None:
        end = self.position + count
        while self.position < end:
            if self.position not in self.items:
                raise TruthGap(f"{self.symbol}: the constant ends inside a part that is stepped over")
            self.take(self.items[self.position][0])
        if self.position != end:
            raise TruthGap(f"{self.symbol}: a stepped-over part ends inside a word")


def target_of(reference: str) -> tuple[str, str, int]:
    """(operator, target, addend) of a reference word: & symbol, * slot, ' string."""
    if reference.startswith("'"):
        return "'", reference[1:], 0
    match = re.match(r"([&*])(.*?)(?:\+(\d+))?\Z", reference, re.S)
    if not match:
        raise TruthGap(f"reference word not understood: {reference!r}")
    return match[1], match[2], int(match[3] or 0)


def without_brackets(text: str, start: int) -> int:
    """The position after the bracket group that opens at `start`; `->` closes nothing."""
    depth, position = 0, start
    while position < len(text):
        if text[position] == "<":
            depth += 1
        elif text[position] == ">" and text[position - 1] != "-":
            depth -= 1
            if not depth:
                return position + 1
        position += 1
    return position


class Image:
    def __init__(self, truth: dict) -> None:
        self.truth, self.name = truth, truth["name"]
        self.words = truth.get("words", {})
        self.types2 = set(truth.get("types2", []))
        self.addresses: dict[str, str] = {}
        self.official: dict[str, str] = {}
        for symbol in truth.get("symbols", []):
            self.addresses[symbol["name"]] = symbol["address"]
            self.official[symbol["name"]] = symbol["text"]
        self.strings: dict[str, dict] = {}
        for entry in truth.get("typeReferences", []):
            key = " ".join(["symbolic", entry["mangled"], *entry.get("referents", [])])
            self.strings[key] = entry
        for entry in truth.get("defaultAssociatedTypes", []):
            self.strings[entry["name"]] = entry
        self.accessors = {entry["name"] for entry in truth.get("accessorStrings", [])}
        self.binds = {target.split(" ")[0] for _, target in truth.get("pointers", [])
                      if not target.startswith("0x")}
        flags = truth["manifest"]["flags"]
        self.chained = "-no_fixup_chains" not in flags
        self.arm64e = any(flag.startswith("arm64e-") for flag in flags)
        self.spellings: dict[str, str] = {}
        for symbol, text in self.official.items():
            if text and " #" in text and symbol.endswith("Mn"):
                local = text.removeprefix("nominal type descriptor for ")
                parent = self.walk(symbol)[1]
                self.spellings[local] = f"{parent}.{local.split(' #')[0]}"
        for symbol, text in self.official.items():
            if text and symbol.endswith("MQ") and symbol in self.words:
                opaque = text.removeprefix("opaque type descriptor for ")
                parent = self.context_name(target_of(self.words[symbol][1])[1])
                self.spellings[opaque] = f"<<opaque return type in {parent}>>"

    # -------------------------------------------------------------- names

    def spelled(self, text: str, referents=()) -> str:
        """The official demangled text as the document writes it (contract 8.5)."""
        for official in sorted(self.spellings, key=len, reverse=True):
            text = text.replace(official, self.spellings[official])
        for referent in referents:
            symbol = f"$s{referent}MQ"
            if referent.endswith("QO") and symbol not in self.words and symbol in self.binds:
                text = re.sub(r"<<opaque return type of .*?>>(?=\.\d)",
                              lambda _: f"<<opaque return type of {symbol}>>", text)
        text = re.sub(r"\(([^()]+?) in _[0-9A-F]{32}\)", r"\1", text)
        if "(extension in " in text:
            position = 0
            while (position := text.find("<", position)) >= 0:
                end = without_brackets(text, position)
                if not text.startswith("<<", position) and re.match(r"<(?:[^<>]*? )?where ", text[position:end]):
                    text = text[:position] + text[end:]
                else:
                    position += 2 if text.startswith("<<", position) else 1
        return text

    def walk(self, symbol: str) -> tuple[str | None, str | None, bool]:
        """(module, parent's full name, private) from the parent words of a local context."""
        private, current, parent_name = symbol.endswith("MXX"), symbol, None
        for _ in range(64):
            if current.endswith("MXM"):
                return current[2:-3] if current not in self.words else self.words[current][2][1:], parent_name, private
            operator, parent, _ = target_of(self.words[current][1])
            if operator != "&" or parent not in self.words:
                return None, parent_name, private
            private |= parent.endswith("MXX")
            if parent_name is None:
                parent_name = self.context_name(parent)
            current = parent
        raise TruthGap(f"parent chain does not end: {symbol}")

    def context_name(self, symbol: str) -> str:
        if symbol.endswith("MXM"):
            return self.words[symbol][2][1:]
        if symbol.endswith("MXX"):
            return self.context_name(target_of(self.words[symbol][1])[1])
        if symbol.endswith("MQ"):
            return f"<<opaque return type in {self.context_name(target_of(self.words[symbol][1])[1])}>>"
        for prefix in ("nominal type descriptor for ", "protocol descriptor for ", "extension descriptor "):
            text = self.official.get(symbol) or ""
            if text.startswith(prefix):
                return self.spelled(text.removeprefix(prefix))
        raise TruthGap(f"no name for the context {symbol}")

    def imported_name(self, symbol: str):
        """Contract 8.6, for entities without substitutions."""
        if symbol.endswith("MQ"):
            return f"<<opaque return type of {symbol}>>"
        entity, names, position = symbol[2:-2], [], 0
        if symbol.endswith("Mn"):
            entity = entity[:-1] if entity.endswith(("V", "C", "O")) else entity
        if entity in STANDARD:
            return STANDARD[entity]
        if entity.startswith("So"):
            names, position = ["__C"], 2
        elif entity.startswith("s"):
            names, position = ["Swift"], 1
        while position < len(entity):
            match = re.compile(r"[1-9]\d*").match(entity, position)
            if not match:
                if entity[position] in "VCO" and names:
                    position += 1
                    continue
                return SOME_TEXT
            position = match.end() + int(match[0])
            names.append(entity[match.end():position])
        return ".".join(names)

    # -------------------------------------------------------------- references

    def local_symbol(self, referent: str) -> tuple[str | None, str]:
        """(local descriptor or None, symbol ending) for a referent's mangling."""
        if referent.endswith("QO"):
            stem, suffix = referent, "MQ"
        elif referent.endswith("P"):
            stem, suffix = referent[:-1], "Mp"
        else:
            stem, suffix = referent, "Mn"
        if f"$s{stem}{suffix}" in self.words:
            return f"$s{stem}{suffix}", suffix
        return None, suffix

    def by_tail(self, referent: str, pool, suffix: str) -> str | None:
        """The one symbol of `pool` that ends as an abbreviated referent does."""
        stem = referent[:-1] if suffix == "Mp" else referent
        for match in re.finditer(r"\d+", stem):
            tail = stem[match.start():] + suffix
            found = [symbol for symbol in pool if symbol.endswith(tail)]
            if len(found) == 1:
                return found[0]
            if not found:
                continue
        return None

    def local_reference(self, symbol: str, form: str) -> dict:
        kind = CONTEXT_KINDS[self.words[symbol][0] & 0x1F]
        name = self.context_name(symbol)
        return {"form": form, "kind": kind, "address": self.addresses[symbol], "name": name}

    def unresolved(self, form="indirect") -> dict:
        return {"form": Hole("direct or indirect", lambda value: value == form, optional=True),
                "declined": "noChainedFixups"}

    def imported_reference(self, symbol: str | None, suffix: str) -> dict:
        kind = {"Mn": "nominal", "Mp": "protocol", "MQ": "opaqueType"}[suffix]
        if symbol is None:
            symbol = Hole(f"a bind target ending in {suffix}",
                          lambda value: value in self.binds and value.endswith(suffix))
            return {"form": "indirect", "kind": kind, "symbol": symbol, "name": SOME_TEXT}
        return {"form": "indirect", "kind": kind, "symbol": symbol, "name": self.imported_name(symbol)}

    def referent(self, referent: str, form: str) -> dict:
        """The reference record of one referent of a type string."""
        if form == "kind10":
            return {"form": OPTIONAL, "kind": "existentialShape", "address": OPTIONAL, "declined": "existentialShape"}
        if form == "kind11":
            return {"form": "direct", "kind": "existentialShape", "address": SOME_ADDRESS, "name": SOME_TEXT}
        if form == "kind12":
            plain = re.fullmatch(r"So(\d+)(.+)P|(\d+)(\D+?)(\d+)(\D+?)P", referent)
            name = SOME_TEXT
            if plain and plain[1] and not plain[1].startswith("0") and int(plain[1]) == len(plain[2]):
                name = f"__C.{plain[2]}"
            elif plain and plain[3] and int(plain[3]) == len(plain[4]) and int(plain[5]) == len(plain[6]):
                name = f"{plain[4]}.{plain[6]}"
            return {"form": "direct", "kind": "objcProtocol", "address": SOME_ADDRESS, "name": name}
        symbol, suffix = self.local_symbol(referent)
        if form == "direct":
            symbol = symbol or self.by_tail(referent, [s for s in self.words if s.endswith(suffix)], suffix)
            if symbol:
                return self.local_reference(symbol, "direct")
            return {"form": "direct", "kind": SOME_TEXT, "address": SOME_ADDRESS, "name": SOME_TEXT}
        if form != "indirect":
            raise TruthGap(f"reference form not understood: {form}")
        if not self.chained:
            return self.unresolved()
        if symbol:
            return self.local_reference(symbol, "indirect")
        exact = f"$s{referent[:-1] if suffix == 'Mp' else referent}{suffix}"
        found = exact if exact in self.binds else self.by_tail(referent, self.binds, suffix)
        if found is None:
            # A copy that the compiler emitted into this image, reached through a pointer slot.
            local = self.by_tail(referent, [name for name in self.words if name.endswith(suffix)], suffix)
            if local:
                return self.local_reference(local, "indirect")
        return self.imported_reference(found, suffix)

    def pointed(self, word: str) -> dict:
        """The reference record of an indirectable or direct word of a constant."""
        operator, target, _ = target_of(word)
        if operator == "&":
            if target.endswith("MXM"):
                return {"form": "direct", "kind": "module", "address": self.addresses[target],
                        "name": self.context_name(target)}
            return self.local_reference(target, "direct")
        if not self.chained:
            return self.unresolved()
        if target in self.words:
            return self.local_reference(target, "indirect")
        return self.imported_reference(target, target[-2:])

    def type_ref(self, word: str, text=None) -> dict:
        """The typeRef for a word that points at a type string."""
        operator, target, _ = target_of(word)
        if operator == "'":
            return {"mangled": target, "text": SOME_TEXT}
        if target in self.accessors:
            return {"mangled": "_____", "declined": "accessorReference",
                    "references": [{"form": "direct", "kind": "accessor", "address": SOME_ADDRESS}]}
        entry = self.strings.get(target)
        if entry is None:
            raise TruthGap(f"the truth does not describe the type string {target!r}")
        return self.string_ref(entry, text)

    def string_ref(self, entry: dict, text=None) -> dict:
        referents, forms = entry.get("referents", []), entry.get("forms", [])
        references = [self.referent(name, form) for name, form in zip(referents, forms)]
        result = {"mangled": entry["mangled"], "references": references}
        failed = next((r["declined"] for r in references if "declined" in r), None)
        if failed:
            result["declined"] = f"reference:{failed}"
            return pruned(result)
        official = entry.get("referenceText") or text
        result["text"] = SOME_TEXT if official is None else self.opaque(self.spelled(official, referents),
                                                                        entry["mangled"])
        return pruned(result)

    def opaque(self, text: str, mangled: str):
        """Arguments of an opaque result follow it in the document; -compact text omits them."""
        if "Qo" not in mangled or "y_Qo" in mangled:
            return text

        def accepts(value) -> bool:
            if not isinstance(value, str):
                return False
            found = False
            while match := re.search(r">>\.\d+(?=<)", value):
                value = value[:match.end()] + value[without_brackets(value, match.end()):]
                found = True
            return found and value == text

        return Hole(f"{text} with its arguments", accepts)

    # -------------------------------------------------------------- generics

    def text_of(self, ref: dict):
        return ref.get("text")

    def requirement(self, words: Words) -> dict:
        flags, subject, start = words.u32(), words.pointer(), words.position
        kind = flags & 0x1F
        if flags & ~(0x1F | 0x20 | 0x80 | 0x100):
            words.skip(4)
            return {"declined": "requirementFlags"}
        if kind not in REQUIREMENT_KINDS:
            words.skip(4)
            return {"declined": f"requirementKind:{kind}"}
        subject = self.type_ref(subject)
        entry = {"kind": REQUIREMENT_KINDS[kind], "subject": subject, "key": bool(flags & 0x80),
                 "pack": bool(flags & 0x20), "value": bool(flags & 0x100)}
        first, second = self.text_of(subject), None
        if kind == 0:
            word = words.pointer()
            operator, _, addend = target_of(word)
            if addend & 2:
                entry["declined"] = "objcProtocolReference"
            else:
                entry["protocol"] = self.pointed(word)
                second, form = entry["protocol"].get("name"), "{0}: {1}"
        elif kind in (1, 2, 4):
            entry["type"] = self.type_ref(words.pointer())
            second = self.text_of(entry["type"])
            form = {1: "{0} == {1}", 2: "{0}: {1}", 4: "{0}.shape == {1}.shape"}[kind]
        elif kind == 3:
            words.skip(4)
            entry["declined"] = "sameConformance"
        elif kind == 5:
            index, bits = words.u16(), words.u16()
            if index == 0xFFFF or not bits or bits & ~3:
                entry["declined"] = "invertedProtocols"
            else:
                entry["protocols"] = [name for bit, name in enumerate(INVERTIBLE) if bits >> bit & 1]
                second = ", ".join(f"{{0}}: ~Swift.{name}" for name in entry["protocols"])
                form = second
        else:
            if words.u32():
                entry["declined"] = "layoutKind"
            else:
                entry["layout"] = "AnyObject"
                second, form = "AnyObject", "{0}: {1}"
        if words.position != start + 4:
            raise TruthGap(f"{words.symbol}: a requirement is not 12 bytes")
        if first is not None and second is not None:
            entry["text"] = (SOME_TEXT if isinstance(first, Hole) or isinstance(second, Hole)
                             else form.format(first, second))
        return pruned(entry)

    def depth_bounds(self, symbol: str) -> list[int]:
        """Cumulative parameter totals, one for each depth (contract 7.2)."""
        if symbol not in self.words or symbol.endswith(("MXM", "Mp")):
            return []
        words = self.words[symbol]
        operator, parent, _ = target_of(words[1])
        bounds = self.depth_bounds(parent) if operator == "&" else []
        if not words[0] & 0x80:
            return bounds
        total = bounds[-1] if bounds else 0
        if symbol.endswith("MXE"):
            count = words[3][1]
            entry = self.strings.get(target_of(words[2])[1], {})
            referents = entry.get("referents", [])
            local = self.local_symbol(referents[0])[0] if referents else None
            extended = self.depth_bounds(local) if local else []
            return bounds + (extended if extended and extended[-1] == count else [count])
        # anonymous: the header follows the parent; a type has two pointers between
        start = 2 if symbol.endswith("MXX") else {16: 13, 17: 9, 18: 9}[words[0] & 0x1F]
        count = words[start][1]
        return bounds + [count] if count > total else bounds

    def generic(self, words: Words, symbol: str) -> dict:
        parameters, requirements = words.u16(), words.u16()
        words.u16()
        flags = words.u16()
        bounds = self.depth_bounds(symbol)
        found = []
        for index in range(parameters):
            byte = words.u8()
            depth = sum(bound <= index for bound in bounds)
            position = index - (bounds[depth - 1] if depth else 0)
            name, rest = chr(65 + position % 26), position // 26
            while rest:
                name += chr(65 + rest % 26)
                rest //= 26
            found.append(pruned({"name": name + (str(depth) if depth else ""),
                                 "kind": PARAMETER_KINDS[byte & 0x3F], "key": bool(byte & 0x80)}))
        words.align()
        result = {"parameters": found, "requirements": [self.requirement(words) for _ in range(requirements)]}
        if flags & 1:
            packs = words.u16()
            words.u16()
            words.skip(8 * packs)
        if flags & 2:
            bits = words.u16()
            counts = [words.u16() for _ in range(bin(bits).count("1"))]
            words.align()
            words.skip(12 * (counts[-1] if counts else 0))
            result["conditionalProtocols"] = [name for bit, name in enumerate(INVERTIBLE) if bits >> bit & 1]
        if flags & 4:
            words.align()
            words.skip(4 * words.u32())
        return pruned(result)

    # -------------------------------------------------------------- records

    def field_list(self, symbol: str, attached: bool) -> list[dict]:
        """Fields from the field descriptor's words and, where attached, the truth's field records."""
        words = Words(symbol, self.words[symbol])
        words.pointer(), words.pointer()
        kind = words.u16()
        words.u16()
        described = {record["index"]: record for record in self.truth.get("fields", [])
                     if record["owner"] == symbol[:-2] + "Mn"} if attached else {}
        fields = []
        for index in range(words.u32()):
            flags, held, name = words.u32(), words.pointer(), words.pointer()
            record = described.get(index)
            if attached and record is None:
                raise TruthGap(f"{symbol}: no field record {index}")
            if record is not None:
                flags = record["flags"]
                name = None if record["name"] is None else f"'{record['name']}"
            entry = {"name": name[1:] if name else None, "mutable": bool(flags & 2),
                     "indirect": bool(flags & 1), "artificial": bool(flags & 4),
                     "declined": "fieldFlags" if flags & ~7 else None}
            if held is not None:
                text = (record or {}).get("payload") or (record or {}).get("text")
                ref = self.type_ref(held)
                if text is not None and "declined" not in ref:
                    ref["text"] = self.opaque(self.spelled(text, record.get("referents", [])), ref["mangled"])
                entry["type"] = ref
            elif attached and kind not in (2, 3):
                entry["type"] = {"declined": "nullReference"}
            fields.append(pruned(entry))
        return fields

    def type_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        flags = words.u32()
        words.pointer(), words.pointer()
        accessor, field_pointer = words.pointer(), words.pointer()
        kind = TYPE_KINDS[flags & 0x1F]
        module, _, private = self.walk(symbol)
        specific, generic = flags >> 16, bool(flags & 0x80)
        traits, unrecognized = [], 0
        for bit in range(16):
            if not specific >> bit & 1:
                continue
            if bit in (0, 1):
                if specific & 3 == 3:
                    unrecognized |= 1 << bit + 16
                else:
                    traits.append(("singletonInitialization", "foreignInitialization")[bit])
            elif bit == 2:
                traits.append("importInfo")
            elif bit == 3:
                traits.append("prespecialized" if generic else "singletonMetadataPointer")
            elif bit == 4:
                traits.append("layoutString")
            elif kind == "class" and bit in CLASS_BITS:
                traits.append(CLASS_BITS[bit])
            elif not (kind == "class" and bit in (9, 10, 11) and specific >> 13 & 1):
                unrecognized |= 1 << bit + 16
        entry = {"address": self.addresses[symbol], "kind": kind, "name": self.context_name(symbol),
                 "module": module, "private": private,
                 "section": "__swift5_types2" if symbol in self.types2 else "__swift5_types", "flags": flags,
                 "unrecognizedFlags": unrecognized or None, "accessor": SOME_ADDRESS if accessor else None,
                 "fieldMetadata": "read" if field_pointer else "absent"}
        superclass = None
        if kind == "class":
            superclass = words.pointer()
            words.skip(12)
            count, offset = words.u32(), words.u32()
            entry["fieldOffsetVector"] = offset
        elif kind == "struct":
            count, offset = words.u32(), words.u32()
            entry["fieldOffsetVector"] = offset
        else:
            word = words.u32()
            entry["payloadCases"] = word & 0xFFFFFF
            if word >> 24:
                entry["payloadSizeOffset"] = word >> 24
            entry["emptyCases"] = words.u32()
            count = entry["payloadCases"] + entry["emptyCases"]
        if superclass:
            entry["superclass"] = self.type_ref(superclass)
        if field_pointer:
            descriptor = target_of(field_pointer)[1]
            entry["fields"] = self.field_list(descriptor, attached=True)
            if len(entry["fields"]) != count:
                raise TruthGap(f"{symbol}: the field descriptor does not hold {count} fields")
        declined = []
        if unrecognized:
            declined.append("trailing:unrecognizedFlags")
        else:
            traits += ["generic"] if generic else []
            if generic:
                words.skip(8)
                entry["generic"] = self.generic(words, symbol)
            if flags & 0x20:
                if kind == "class":
                    declined.append("trailing:invertedProtocols")
                else:
                    words.align()
                    words.skip({2: 4, 1: 12}.get(specific & 3, 0))
                    if generic and specific >> 3 & 1:
                        declined.append("trailing:prespecialized")
                    else:
                        bits = words.u16()
                        if not bits or bits & ~3:
                            declined.append("trailing:invertedProtocols")
                        else:
                            traits += [name for bit, name in enumerate(("noncopyable", "nonescapable"))
                                       if bits >> bit & 1]
        entry["traits"] = sorted(set(traits), key=str.encode)
        entry["declined"] = sorted(declined)
        return pruned(entry)

    def protocol_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        flags = words.u32()
        words.pointer(), words.pointer()
        signature, requirements, names = words.u32(), words.u32(), words.pointer()
        module, _, private = self.walk(symbol)
        specific = flags >> 16
        special = specific >> 2 & 0x3F
        unrecognized = specific & 0xFF00 | (special << 2 if special > 1 else 0)
        entry = {"address": self.addresses[symbol], "name": self.context_name(symbol), "module": module,
                 "private": private, "flags": flags, "unrecognizedFlags": unrecognized << 16 or None,
                 "classConstrained": not specific & 1, "resilient": bool(specific & 2),
                 "special": "error" if special == 1 else None}
        if unrecognized:
            entry["declined"] = ["requirementSignature:unrecognizedFlags"]
            return pruned(entry)
        entry["requirementSignature"] = [self.requirement(words) for _ in range(signature)]
        names = names[1:].split(" ") if names else []
        entry["associatedTypes"] = names
        found, associated = [], iter(names)
        for index in range(requirements):
            bits, default = words.u32(), words.pointer()
            kind = bits & 0xF
            if kind >= len(PROTOCOL_REQUIREMENTS):
                found.append({"index": index, "declined": f"requirementKind:{kind}"})
                continue
            name = PROTOCOL_REQUIREMENTS[kind]
            item = {"index": index, "kind": name, "instance": bool(bits & 0x10),
                    "async": bool(bits & 0x20) and 1 <= kind <= 4,
                    "calleeAllocated": bool(bits & 0x20) and kind in (5, 6)}
            if name == "associatedType":
                item["associatedType"] = next(associated, None)
            unknown = bits & 0xFFC0 | (bits & 0x20 if kind in (0, 7, 8) else 0)
            if unknown:
                item["unrecognizedFlags"], item["declined"] = unknown, "unrecognizedFlags"
            elif default:
                _, target, addend = target_of(default)
                if name == "associatedType" and addend & 1:
                    item["defaultType"] = self.type_ref(default)
                else:
                    known = self.addresses.get(target)
                    item["default"] = known if known and not addend & ~1 else SOME_ADDRESS
            found.append(pruned(item))
        entry["requirements"] = found
        return pruned(entry)

    def conformance_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        protocol, held, table, flags = words.pointer(), words.pointer(), words.pointer(), words.u32()
        form = flags >> 3 & 7
        if form in (0, 1):
            operator, target, _ = target_of(held)
            if form == 0:
                conforming = self.local_reference(target, "direct")
            elif not self.chained:
                conforming = self.unresolved()
            elif target in self.words:
                conforming = self.local_reference(target, "indirect")
            else:
                conforming = self.imported_reference(target, "Mn")
        elif form == 2:
            conforming = {"form": "direct", "kind": "objcClass", "address": SOME_ADDRESS, "name": f"__C.{held[1:]}"}
        else:
            conforming = {"declined": f"typeReferenceKind:{form}"}
        known = 0x38 | 0xFF00 | 0xFF000000 | sum(1 << bit for bit in CONFORMANCE_TRAITS)
        unrecognized = flags & ~known
        entry = {"address": self.addresses[symbol], "protocol": self.pointed(protocol), "type": conforming,
                 "flags": flags, "unrecognizedFlags": unrecognized or None,
                 "traits": sorted(name for bit, name in CONFORMANCE_TRAITS.items() if flags >> bit & 1),
                 "witnessTable": SOME_ADDRESS if table else None}
        if unrecognized:
            entry["declined"] = ["trailing:unrecognizedFlags"]
            return pruned(entry)
        if flags >> 6 & 1:
            entry["retroactiveContext"] = self.pointed(words.pointer())
        entry["conditions"] = [self.requirement(words) for _ in range(flags >> 8 & 0xFF)]
        words.skip(8 * (flags >> 24))
        if flags >> 16 & 1:
            words.skip(8 * words.u32())
        if flags >> 17 & 1:
            words.skip(12)
        if flags >> 19 & 1:
            entry["globalActor"] = self.type_ref(words.pointer())
            words.skip(4)
        if words.position != words.length:
            raise TruthGap(f"{symbol}: {words.length - words.position} bytes follow the last part")
        return pruned(entry)

    def associated_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        conforming, protocol, count, size = words.pointer(), words.pointer(), words.u32(), words.u32()
        if size != 8:
            raise TruthGap(f"{symbol}: record size {size}")
        types = []
        for _ in range(count):
            name, held = words.pointer(), words.pointer()
            types.append(pruned({"name": name[1:], "type": self.type_ref(held)}))
        return {"address": self.addresses[symbol], "conforming": self.type_ref(conforming),
                "protocol": self.type_ref(protocol), "types": types}

    def builtin_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        held, size, packed, stride, extra = words.pointer(), words.u32(), words.u32(), words.u32(), words.u32()
        if packed & ~0x1FFFF:
            raise TruthGap(f"{symbol}: unexpected built-in flags")
        return pruned({"address": self.addresses[symbol], "type": self.type_ref(held), "size": size,
                       "alignment": packed & 0xFFFF, "stride": stride, "extraInhabitants": extra,
                       "bitwiseTakable": bool(packed >> 16 & 1)})

    def unattached_entry(self, symbol: str) -> dict:
        words = Words(symbol, self.words[symbol])
        held, superclass = words.pointer(), words.pointer()
        entry = {"address": self.addresses[symbol], "kind": FIELD_KINDS[words.u16()], "type": self.type_ref(held),
                 "superclass": self.type_ref(superclass) if superclass else None,
                 "fields": self.field_list(symbol, attached=False)}
        return pruned(entry)

    def header(self) -> dict:
        truth, manifest = self.truth, self.truth["manifest"]
        flags = manifest["flags"]
        swift = not any(source.endswith(".c") for source in manifest["sources"])
        file_type = "dylib" if {"-emit-library", "-dynamiclib"} & set(flags) else \
            "bundle" if "-emit-bundle" in flags else "execute"
        minimum = truth["image"]["minos"]
        pointer_format = 12 if self.arm64e else 2 if int(minimum.split(".")[0]) < 12 else 6
        pointers = {"encoding": "none"}
        if self.chained:
            formats = [pointer_format] if truth.get("pointers") else Hole("any formats", lambda v: True, optional=True)
            pointers = {"encoding": "chained", "formats": formats,
                        "importsFormat": Hole("1, 2 or 3", lambda value: type(value) is int and value in (1, 2, 3)),
                        "importCount": Hole(f"at least {len(self.binds)}",
                                            lambda value: type(value) is int and value >= len(self.binds))}
        version = re.search(r"Swift version (\d+\.\d+)", manifest["toolchain"])
        image = {"architecture": "arm64e" if self.arm64e else "arm64", "fileType": file_type,
                 "bytes": manifest["bytes"], "sha256": manifest["sha256"], "uuid": truth["image"]["uuid"],
                 "imageBase": "0x100000000" if file_type == "execute" else "0x0",
                 "platform": {"macOS": 1}[truth["image"]["platform"]],
                 "minimumOS": ".".join((minimum.split(".") + ["0", "0"])[:3]),
                 "sdk": ".".join((truth["image"]["sdk"].split(".") + ["0", "0"])[:3]),
                 "swiftABI": 7 if swift else None, "swiftLanguage": version[1] if swift and version else None,
                 "pointers": pointers}
        return pruned(image)

    def sections(self, counts: dict) -> tuple[list[dict], list[str]]:
        table = ("__swift5_types", "__swift5_types2", "__swift5_protos", "__swift5_proto", "__swift5_fieldmd",
                 "__swift5_assocty", "__swift5_builtin")
        present = {section["name"]: section for section in self.truth.get("sections", [])}
        sections = []
        for name in table:
            if section := present.get(f"__TEXT,{name}"):
                size = section["size"]
                records = size // {"__swift5_fieldmd": 1, "__swift5_assocty": 1,
                                   "__swift5_builtin": 20}.get(name, 4)
                records = counts.get(name, records)
                sections.append(pruned({"name": name, "address": section["address"], "bytes": size,
                                        "records": records, "read": records}))
        read = {f"__TEXT,{name}" for name in (*table, "__swift5_typeref", "__swift5_reflstr")}
        other = sorted((name for name in present
                        if name.split(",")[1].startswith("__swift") and name not in read), key=str.encode)
        return sections, other

    def document(self) -> dict:
        def listed(suffix: str) -> list[str]:
            return sorted((symbol for symbol in self.words if symbol.endswith(suffix)),
                          key=lambda symbol: int(self.addresses[symbol], 16))

        types = [self.type_entry(symbol) for symbol in listed("Mn")]
        attached = {target_of(self.words[symbol][4])[1] for symbol in listed("Mn") if self.words[symbol][4] != 0}
        sections, other = self.sections({"__swift5_fieldmd": len(listed("MF")),
                                         "__swift5_assocty": len(listed("MA"))})
        return {"kind": "airs.swift-metadata", "schemaVersion": 1, "model": "swift-runtime-metadata-v2",
                "pointerModel": "swift-metadata-pointer-v1", "image": self.header(), "sections": sections,
                "uninterpretedSections": other, "types": types,
                "protocols": [self.protocol_entry(symbol) for symbol in listed("Mp")],
                "conformances": [self.conformance_entry(symbol) for symbol in listed("Mc")],
                "associatedTypes": [self.associated_entry(symbol) for symbol in listed("MA")],
                "builtinLayouts": [self.builtin_entry(symbol) for symbol in listed("MB")],
                "unattachedFields": [self.unattached_entry(symbol) for symbol in listed("MF")
                                     if symbol not in attached],
                "typeReferences": OPTIONAL}


def expected(truth: dict) -> dict:
    return Image(truth).document()


# ------------------------------------------------------------------ comparison

LISTS = ("types", "protocols", "conformances", "associatedTypes", "builtinLayouts", "unattachedFields")


def shown(value) -> str:
    if isinstance(value, Hole):
        return value.what
    text = json.dumps(value, sort_keys=True, ensure_ascii=True,
                      default=lambda item: f"<{item.what}>")
    return text if len(text) <= 160 else text[:157] + "..."


def differences(where: str, found, wanted, lines: list[str]) -> None:
    if isinstance(wanted, Hole):
        if not wanted.holds(found):
            lines.append(f"{where}: document {shown(found)}, truth {wanted.what}")
    elif isinstance(wanted, dict) and isinstance(found, dict):
        for key in sorted(set(found) | set(wanted)):
            step = f"{where}.{key}"
            if key not in found:
                if not (isinstance(wanted[key], Hole) and wanted[key].optional):
                    lines.append(f"{step}: document has none, truth {shown(wanted[key])}")
            elif key not in wanted:
                lines.append(f"{step}: document {shown(found[key])}, truth has none")
            else:
                differences(step, found[key], wanted[key], lines)
    elif isinstance(wanted, list) and isinstance(found, list):
        if len(found) != len(wanted):
            lines.append(f"{where}: document has {len(found)} entries, truth {len(wanted)}")
        for index, (one, other) in enumerate(zip(found, wanted)):
            differences(f"{where}[{index}]", one, other, lines)
    elif type(found) is not type(wanted) or found != wanted:
        lines.append(f"{where}: document {shown(found)}, truth {shown(wanted)}")


def walked(value, where: str = ""):
    """Every object of a document with its place."""
    if isinstance(value, dict):
        yield where, value
        for key, item in value.items():
            yield from walked(item, f"{where}.{key}" if where else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            label = item.get("address") if isinstance(item, dict) else None
            yield from walked(item, f"{where} {label}" if label and "." not in where else f"{where}[{index}]")


def stated_by_v1(document: dict) -> dict:
    """Without the keys that the context table adds; fixtures/swift-record-parents checks those."""
    kept = {key: value for key, value in document.items()
            if key not in ("contexts", "contextsDeclined", "declinedAtDeclined")}
    if isinstance(kept.get("sections"), list):
        kept["sections"] = [{k: v for k, v in s.items() if k != "declinedAt"} if isinstance(s, dict) else s
                            for s in kept["sections"]]
    return kept


def compare(document: dict, truth: dict) -> list[str]:
    """Every disagreement, one line each; an empty list means the document matches."""
    if not isinstance(document, dict):
        return ["document: not an object"]
    document = stated_by_v1(document)
    wanted, lines = expected(truth), []
    for key in sorted(set(document) | set(wanted)):
        if key not in LISTS:
            if key not in document:
                lines.append(f"{key}: document has none, truth {shown(wanted[key])}")
            elif key not in wanted:
                lines.append(f"{key}: document {shown(document[key])}, truth has none")
            elif key == "sections" and isinstance(document[key], list):
                named = {str(section.get("name")): section for section in document[key] if isinstance(section, dict)}
                for name in sorted(set(named) - {section["name"] for section in wanted[key]}):
                    lines.append(f"sections {named[name].get('address')} {name}: in the document, not in the truth")
                for section in wanted[key]:
                    where = f"sections {section['address']} {section['name']}"
                    if section["name"] not in named:
                        lines.append(f"{where}: in the truth, not in the document")
                    else:
                        differences(where, named[section["name"]], section, lines)
                listed = [str(s.get("name")) if isinstance(s, dict) else None for s in document[key]]
                if listed != [s["name"] for s in wanted[key]] and sorted(map(str, listed)) == sorted(named):
                    lines.append("sections: not in the order of contract 3, or one is listed twice")
                elif len(listed) != len(named):
                    lines.append("sections: an entry is listed twice or is not an object")
            else:
                differences(key, document[key], wanted[key], lines)
            continue
        found = document.get(key)
        if not isinstance(found, list):
            lines.append(f"{key}: document {shown(found)}, truth a list")
            continue
        entries = {}
        for entry in found:
            address = entry.get("address") if isinstance(entry, dict) else None
            if not isinstance(address, str) or not ADDRESS.match(address):
                lines.append(f"{key}: an entry has the address {shown(address)}")
            elif address in entries:
                lines.append(f"{key} {address}: listed twice")
            else:
                entries[address] = entry
        order = [int(address, 16) for address in entries]
        if order != sorted(order):
            lines.append(f"{key}: not ordered by address")
        for entry in wanted[key]:
            address = entry["address"]
            if address not in entries:
                lines.append(f"{key} {address}: in the truth ({shown(entry.get('name', '-'))}), not in the document")
            else:
                differences(f"{key} {address}", entries.pop(address), entry, lines)
        for address, entry in entries.items():
            lines.append(f"{key} {address}: in the document ({shown(entry.get('name', '-'))}), not in the truth")

    allowed = EXPLAINED.get(truth["name"], {})
    total, read, reasons = 0, 0, Counter()
    for where, item in walked(document):
        declined = item.get("declined")
        if where != "typeReferences" and not where.startswith("sections"):
            values = [declined] if isinstance(declined, str) else declined if isinstance(declined, list) else []
            for value in values:
                if str(value) not in allowed:
                    lines.append(f"{where}.declined: {value} has no cause in the truth of {truth['name']}")
        if "unrecognizedFlags" in item:
            lines.append(f"{where}.unrecognizedFlags: {shown(item['unrecognizedFlags'])}, no image has one")
        # A typeRef is the only object with `mangled`, or else only its reason.
        if "mangled" in item or (item == {"declined": "nullReference"} and where.endswith(".type")):
            total += 1
            if "text" in item:
                read += 1
            else:
                reasons[str(item.get("declined"))] += 1
    counted = pruned({"total": total, "read": read, "declined": dict(reasons)})
    if document.get("typeReferences") != counted:
        lines.append(f"typeReferences: document {shown(document.get('typeReferences'))}, "
                     f"its own type references {shown(counted)}")
    return lines


def main(arguments: list[str]) -> int:
    if len(arguments) != 2 or arguments[1] not in image_names():
        print(f"usage: swift_metadata_truth.py DOCUMENT.json {{{','.join(image_names())}}}", file=sys.stderr)
        return 2
    try:
        document = json.loads(Path(arguments[0]).read_bytes())
    except (OSError, ValueError, RecursionError) as error:
        print(f"document not read: {error}", file=sys.stderr)
        return 2
    lines = compare(document, load_truth(arguments[1]))
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
