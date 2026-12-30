#!/usr/bin/env python3
"""Write the table of mangled names and the image that holds them; check the table with swift-demangle.

Each entry says what a reader must write for one name. The expected values come from the reader
contract (docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md) and from `swift-demangle -compact`,
never from a reader. Writing needs no tool; `--check` needs Xcode.

    python3 names.py            write names.json and images/names.macho
    python3 names.py --check    confirm the texts with swift-demangle and that both files are current

In this file a mangled name is written with `{}` where it has a symbolic reference. The written
spelling has five underscores there, and underscores of the name itself can stand beside them.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # importing the builder must leave no cache beside it
from image_builder import Image  # noqa: E402

HERE = Path(__file__).resolve().parent
TABLE = HERE / "names.json"
TARGET = HERE / "images" / "names.macho"
KIND = "airs.swift-metadata-names"
HOLE = "{}"
WRITTEN = "_____"
SUFFIXES = ("MXM", "MXE", "MXX", "Mn", "Mp", "MQ")

ENTRIES: list[dict] = []
GROUPS: list[int] = []     # which part of the table each entry belongs to, for the count
HOLES: list[str] = []      # each entry's name as written here, with `{}`
SEEN: dict[str, tuple] = {}
_group = 0


def group(number: int) -> None:
    global _group
    _group = number


def add(entry: dict, holes: str = "") -> None:
    """Keep a name once, where the list first gives it. Two different results for one name are a mistake."""
    name = json.dumps([entry.get("mangled"), entry.get("bytes"), entry.get("references")], sort_keys=True)
    outcome = (entry.get("text"), entry.get("declined"))
    if entry.get("mangled") is None and entry.get("bytes") is None:
        name = entry["declined"]
    if name in SEEN:
        if SEEN[name] != outcome:
            raise ValueError(f"two results for one name: {str(entry)[:200]}")
        return
    SEEN[name] = outcome
    ENTRIES.append(entry)
    HOLES.append(holes)
    GROUPS.append(_group)


def entity(reference) -> str:
    """What a reference stands for in a complete name, for the simple case."""
    suffix = next(s for s in SUFFIXES if reference.endswith(s))
    return reference.removeprefix("$s").removesuffix(suffix)


def complete(mangled: str, references: tuple) -> str:
    """The complete name, where writing each referent's name in its place keeps the meaning."""
    parts = mangled.removeprefix("$s").split(HOLE)
    name = parts[0]
    for position, part in enumerate(parts[1:]):
        if "A" in "".join(parts[position + 1:]):
            raise ValueError(f"a substitution follows a reference, give the complete name: {mangled}")
        name += entity(references[position]) + part
    return f"$s{name}D"


def t(mangled: str, text: str, *references, official: str | None = None, difference: int | None = None,
      printed: str | None = None, why: str | None = None, unnamed: bool = False) -> None:
    """A name that reads. `official` is the complete name; `unnamed` says that none has this text."""
    entry = {"mangled": mangled.replace(HOLE, WRITTEN), "text": text}
    if mangled.count(HOLE) != len(references):
        raise ValueError(f"references do not match: {mangled}")
    if references:
        entry["references"] = list(references)
    if not unnamed:
        entry["official"] = official or complete(mangled, references)
    if difference:
        entry["difference"], entry["officialText"] = difference, printed
    if why:
        entry["why"] = why
    add(entry, mangled)


def no(mangled: str, reason: str, *references, why: str | None = None) -> None:
    """A name that scans and is declined."""
    if mangled.count(HOLE) != len(references):
        raise ValueError(f"references do not match: {mangled}")
    entry = {"declined": reason}
    if mangled:
        entry["mangled"] = mangled.replace(HOLE, WRITTEN)
    else:
        entry["bytes"] = ""
    if references:
        entry["references"] = list(references)
    if why:
        entry["why"] = why
    add(entry, mangled)


def raw(data: bytes, *, mangled: str | None = None, text: str | None = None, declined: str | None = None,
        references: tuple = (), official: str | None = None, why: str | None = None) -> None:
    """A name given by its bytes. With `references`, each reference word is zero here and the writer fills it."""
    entry: dict = {"bytes": data.hex()}
    if mangled:
        entry["mangled"] = mangled.replace(HOLE, WRITTEN)
    if references:
        entry["references"] = list(references)
    if text is not None:
        entry["text"] = text
        entry["official"] = official
    if declined:
        entry["declined"] = declined
    if why:
        entry["why"] = why
    add(entry)


def shape(type_name: str, flags: int = 0x900, parameters: int = 0) -> dict:
    return {"shape": {"type": type_name, "flags": flags, "parameters": parameters}}


def objc(name: str) -> dict:
    return {"objcProtocol": name}


def control(number: int) -> dict:
    return {"control": number}


MALFORMED = "malformedMangling"

# Imported symbols that many entries use.
S_ = "$s4Main1SVMn"            # struct Main.S
G_ = "$s4Main1GVMn"            # struct Main.G
P_ = "$s4Main1PMp"             # protocol Main.P
Q_ = "$s4Main1QMp"             # protocol Main.Q
C_ = "$s4Main4BaseCMn"         # class Main.Base
ERR = "$s4Main5MyErrVMn"       # struct Main.MyErr
INNER = "$s4Main5OuterV5InnerVMn"
OQ = "$s3Dep4opqGQryFQOMQ"     # an opaque type
OQA = "$s3Dep4opqGyQrxlFQOMQ"  # an opaque type with a generic parameter
OQT = "<<opaque return type of Dep.opqG() -> some>>"
OQAT = "<<opaque return type of Dep.opqG<A>(A) -> some>>"

# ------------------------------------------------------------ 3. standard types, protocols, built-ins

group(3)
STANDARD_TYPES = {
    "A": "AutoreleasingUnsafeMutablePointer", "D": "Dictionary", "I": "DefaultIndices", "J": "Character",
    "N": "ClosedRange", "O": "ObjectIdentifier", "P": "UnsafePointer", "R": "UnsafeBufferPointer", "S": "String",
    "V": "UnsafeRawPointer", "W": "UnsafeRawBufferPointer", "a": "Array", "b": "Bool", "d": "Double", "f": "Float",
    "h": "Set", "i": "Int", "n": "Range", "p": "UnsafeMutablePointer", "q": "Optional",
    "r": "UnsafeMutableBufferPointer", "s": "Substring", "u": "UInt", "v": "UnsafeMutableRawPointer",
    "w": "UnsafeMutableRawBufferPointer",
    "cC": "CheckedContinuation", "cE": "CancellationError", "cG": "TaskGroup", "cJ": "UnownedJob", "cM": "MainActor",
    "cP": "TaskPriority", "cS": "AsyncStream", "cT": "Task", "cc": "UnsafeContinuation",
    "ce": "UnownedSerialExecutor", "cg": "ThrowingTaskGroup", "cs": "AsyncThrowingStream", "ct": "UnsafeCurrentTask",
}
STANDARD_PROTOCOLS = {
    "B": "BinaryFloatingPoint", "E": "Encodable", "F": "FloatingPoint", "G": "RandomNumberGenerator",
    "H": "Hashable", "K": "BidirectionalCollection", "L": "Comparable", "M": "MutableCollection", "Q": "Equatable",
    "T": "Sequence", "U": "UnsignedInteger", "X": "RangeExpression", "Y": "RawRepresentable", "Z": "SignedInteger",
    "e": "Decodable", "j": "Numeric", "k": "RandomAccessCollection", "l": "Collection",
    "m": "RangeReplaceableCollection", "t": "IteratorProtocol", "x": "Strideable", "y": "StringProtocol",
    "z": "BinaryInteger",
    "cA": "Actor", "cF": "Executor", "cI": "AsyncIteratorProtocol", "cf": "SerialExecutor", "ch": "TaskExecutor",
    "ci": "AsyncSequence",
}
for letter, name in STANDARD_TYPES.items():
    t(f"S{letter}", f"Swift.{name}")
for letter, name in STANDARD_PROTOCOLS.items():
    t(f"S{letter}_p", f"Swift.{name}")
no("SH", MALFORMED, why="a protocol alone is not a type; swift-demangle prints it")
no("SQ", MALFORMED, why="a protocol alone is not a type; swift-demangle prints it")
no("SC", MALFORMED, why="the module __C_Synthesized alone")
no("So", MALFORMED, why="the module __C alone")
no("s", MALFORMED, why="the module Swift alone")
no("Sg", MALFORMED, why="Optional without an argument on the stack")
no("S_", MALFORMED, why="not a standard letter")
no("Sz_", MALFORMED, why="a lone mark is left over")
no("ScB", MALFORMED, why="not a letter after Sc")
no("ScZ", MALFORMED, why="not a letter after Sc")
no("Sc", MALFORMED, why="the name ends where a character is needed")
no("S", MALFORMED, why="the name ends where a character is needed")

BUILTINS = {
    "A": "ImplicitActor", "b": "BridgeObject", "B": "UnsafeValueBuffer", "c": "RawUnsafeContinuation",
    "D": "DefaultActorStorage", "d": "NonDefaultDistributedActorStorage", "e": "Executor", "I": "IntLiteral",
    "j": "Job", "o": "NativeObject", "O": "UnknownObject", "p": "RawPointer", "P": "PackIndex", "t": "SILToken",
    "w": "Word",
}
for letter, name in BUILTINS.items():
    t(f"B{letter}", f"Builtin.{name}")
for size in (1, 32, 64, 4096):
    t(f"Bf{size}_", f"Builtin.FPIEEE{size}")
    t(f"Bi{size}_", f"Builtin.Int{size}")
for operator in ("Bf", "Bi"):
    no(f"{operator}0_", MALFORMED, why="size 0")
    no(f"{operator}4097_", MALFORMED, why="size 4097")
    no(f"{operator}_", MALFORMED, why="no size")
    no(f"{operator}32", MALFORMED, why="no closing underscore")
    no(f"{operator}4294967296_", MALFORMED, why="a number above 2^31 - 1")
t("Bi8_Bv16_", "Builtin.Vec16xInt8")
t("Bf32_Bv1_", "Builtin.Vec1xFPIEEE32")
t("Bi64_Bv4096_", "Builtin.Vec4096xInt64")
t("BpBv2_", "Builtin.Vec2xRawPointer")
no("Bi8_Bv0_", MALFORMED, why="vector of 0")
no("Bi8_Bv4097_", MALFORMED, why="vector of 4097")
no("Bv16_", MALFORMED, why="vector without an element")
no("SiBv2_", MALFORMED, why="a vector element must be a built-in type")
t("$3_SiBV", "Builtin.FixedArray<4, Swift.Int>")
t("$_SSBV", "Builtin.FixedArray<0, Swift.String>")
t("xq_BV", "Builtin.FixedArray<A, B>")
no("SiBV", MALFORMED, why="one type for a fixed array of two")
no("$3_SiBVBv2_", MALFORMED, why="a fixed array is not a vector element")
no("BZ", "unsupportedOperator:BZ")
no("B", MALFORMED, why="the name ends where a character is needed")

# ------------------------------------------------------------ 1. operators, marks and text rules

group(1)
# digits and nominal types
t("4Main1SV", "Main.S")
t("4Main1CC", "Main.C")
t("4Main1EO", "Main.E")
t("4Main1Aa", "Main.A", why="a type alias is a nominal type")
t("s4Int8V", "Swift.Int8")
t("So8NSStringC", "__C.NSString")
t("SC3FooV", "__C_Synthesized.Foo")
t("$sSi", "Swift.Int", why="a leading $s is kept in mangled")
t("$s4Main1SV", "Main.S", why="a leading $s is kept in mangled")
# LL
t("4Main3Foo5_ABCDLLV", "Main.Foo", difference=1, printed="Main.(Foo in _ABCD)")
t("4Main1P2_XLL_p", "Main.P", difference=1, printed="Main.(P in _X)")
t("4Main3Foo5_ABCDLLV3BarV", "Main.Foo.Bar", difference=1, printed="Main.(Foo in _ABCD).Bar")
no("4Main3FooLLV", MALFORMED, why="LL pops two identifiers")
no("4Main3Foo5_ABCDLL", MALFORMED, why="a private name alone is not a type")
# m, Xp, y and tuples
t("Sim", "Swift.Int.Type")
t("SimXp", "Swift.Int.Type.Type")
t("SiXp", "Swift.Int.Type")
t("yt", "()")
t("Si_t", "(Swift.Int)")
t("Si_SSt", "(Swift.Int, Swift.String)")
t("Si_SSSbt", "(Swift.Int, Swift.String, Swift.Bool)")
t("Si1x_SS1yt", "(x: Swift.Int, y: Swift.String)")
t("Si1x_t", "(x: Swift.Int)")
t("Si_SS1yt", "(Swift.Int, y: Swift.String)")
t("Sid_t", "(Swift.Int...)")
t("Si1xd_t", "(x: Swift.Int...)")
t("Si1x_SS1ydt", "(x: Swift.Int, y: Swift.String...)")
t("yt_t", "(())")
t("Si_SSt_Sbt", "((Swift.Int, Swift.String), Swift.Bool)")
no("Si1xt", MALFORMED, why="a list without the mark that ends it")
no("SiSSt", MALFORMED, why="a list without the mark that ends it")
no("t", MALFORMED, why="no list")
no("Si_d_t", MALFORMED, why="a variadic mark without a type")
# packs
t("Si_SSQP", "Pack{Swift.Int, Swift.String}")
t("Si_QP", "Pack{Swift.Int}")
t("yQP", "Pack{}")
t("xxQp", "repeat A")
t("xq_Qp", "repeat A")
t("q_xQp", "repeat B")
t("q_Sgq0_Qp", "repeat B?")
t("xxQp_t", "(repeat A)")
t("xxQp_xQP", "Pack{repeat A, A}")
t("xSgxQpSg_t", "((repeat A?)?)")
no("xQp", MALFORMED, why="an expansion takes a pattern and a count")
# integers
t("$_", "0")
t("$0_", "1")
t("$41_", "42")
t("$n_", "0")
t("$n0_", "-1")
t("$n41_", "-42")
no("$", MALFORMED)
no("$n", MALFORMED)
no("$5", MALFORMED, why="no closing underscore")
# existentials
t("yp", "Any")
t("SH_p", "Swift.Hashable")
t("SH_SQp", "Swift.Hashable & Swift.Equatable")
t("yXl", "Swift.AnyObject")
t("SH_Xl", "Swift.Hashable & Swift.AnyObject")
t("SH_So8NSStringCXc", "__C.NSString & Swift.Hashable")
# modifiers
t("Siz", "inout Swift.Int")
t("Sih", "__shared Swift.Int")
t("Sin", "__owned Swift.Int")
t("SiYi", "isolated Swift.Int")
t("SiYu", "sending Swift.Int")
t("SiXo", "unowned Swift.Int")
t("SiXu", "unowned(unsafe) Swift.Int")
t("SiXw", "weak Swift.Int")
t("SizXw", "weak inout Swift.Int")
t("SSSgXo", "unowned Swift.String?")
for operator in ("z", "h", "n", "Yi", "Yu", "Xo", "Xu", "Xw", "m", "Xp"):
    no(operator, MALFORMED, why="no type to take")
    no(f"y{operator}", MALFORMED, why="a mark is not a type")
no("SHz", MALFORMED, why="a protocol is not a type")
no("SHm", MALFORMED, why="a protocol is not a type")
no("SHXp", MALFORMED, why="a protocol is not a type")
no("SHSg", MALFORMED, why="a protocol is not a type")
# leftovers, marks alone
for text in ("y", "_", "d", "Ya", "Yb", "K", "YA", "YC", "YT"):
    no(text, MALFORMED, why="a mark is not a type")
no("SiSi", MALFORMED, why="two items; swift-demangle prints both")
no("SiYa", MALFORMED, why="a mark is left over")
no("Si_", MALFORMED, why="a mark is left over")
no("ySi", MALFORMED, why="a mark is left over")
raw(b"", declined=MALFORMED, why="an empty name leaves no item")
raw(b"\xff\xff", declined=MALFORMED, why="padding only")
# operators outside the table
for name, operator in (
        ("F", "F"), ("Z", "Z"), ("T", "T"), ("M", "M"), ("N", "N"), ("W", "W"), ("D", "D"), ("I", "I"), ("l", "l"),
        ("r", "r"), ("f", "f"), ("i", "i"), ("w", "w"), ("u", "u"), ("v", "v"), ("e", "e"), ("J", "J"),
        ("!", "!"), (".", "."), ("@", "@"), ("~", "~"), ("L", "L"), ("La", "L"), ("Xf", "Xf"),
        ("Xb", "Xb"), ("XM", "XM"), ("Xm", "Xm"), ("XZ", "XZ"), ("Xz", "Xz"), ("Yk", "Yk"), ("YZ", "YZ"),
        ("Qa", "Qa"), ("Qr", "Qr"), ("Qu", "Qu"), ("QO", "QO"), ("Ra", "Ra"), ("Rz", "Rz"), ("Rc", "Rc"),
        ("Rl", "Rl"), ("Rp", "Rp"), ("Rj", "Rj"), ("Hn", "Hn"), ("HF", "HF"), ("Hr", "Hr"), ("Bx", "Bx"),
):
    no(f"Si{name}", f"unsupportedOperator:{operator}")
no("SiXD", "unsupportedOperator:XD", why="swift-demangle prints Self")
no("yyXf", "unsupportedOperator:Xf", why="swift-demangle prints @convention(thin) () -> ()")
for name in ("Q", "R", "X", "Y", "H", "QY"):
    no(f"Si{name}", MALFORMED, why="the name ends where a character is needed")

# ------------------------------------------------------------ 2. simple and other types under Sg, m, Xw, Xp

group(2)
# (mangled, text, simple, existential)
SHAPES_OF_TYPE = (
    ("Si", "Swift.Int", True, False),
    ("4Main1SV", "Main.S", True, False),
    ("4Main1SVySiG", "Main.S<Swift.Int>", True, False),
    ("SiSg", "Swift.Int?", True, False),
    ("SaySiG", "[Swift.Int]", True, False),
    ("SDySiSSG", "[Swift.Int : Swift.String]", True, False),
    ("x", "A", True, False),
    ("q_", "B", True, False),
    ("1TQz", "A.T", True, False),
    ("yt", "()", True, False),
    ("Si_SSt", "(Swift.Int, Swift.String)", True, False),
    ("Si_SSQP", "Pack{Swift.Int, Swift.String}", True, False),
    ("$2_", "3", True, False),
    ("Bw", "Builtin.Word", True, False),
    ("Sim", "Swift.Int.Type", True, False),
    ("ypXp", "Any.Type", True, True),
    ("yp", "Any", True, True),
    ("SH_p", "Swift.Hashable", True, True),
    ("yXl", "Swift.AnyObject", True, True),
    ("SH_SQp", "Swift.Hashable & Swift.Equatable", False, True),
    ("SH_Xl", "Swift.Hashable & Swift.AnyObject", False, True),
    ("SH_So8NSStringCXc", "__C.NSString & Swift.Hashable", False, True),
    ("ypRi_s_XP", "any Any<Self: ~Swift.Copyable>", False, False),
    ("yyc", "() -> ()", False, False),
    ("S2iXE", "(Swift.Int) -> Swift.Int", False, False),
    ("xxQp", "repeat A", False, False),
    ("Siz", "inout Swift.Int", False, False),
    ("Sih", "__shared Swift.Int", False, False),
    ("Sin", "__owned Swift.Int", False, False),
    ("SiYi", "isolated Swift.Int", False, False),
    ("SiYu", "sending Swift.Int", False, False),
    ("SiXo", "unowned Swift.Int", False, False),
    ("SiXu", "unowned(unsafe) Swift.Int", False, False),
    ("SiXw", "weak Swift.Int", False, False),
)
for mangled, text, simple, existential in SHAPES_OF_TYPE:
    wrapped = text if simple else f"({text})"
    t(f"{mangled}Sg", f"{wrapped}?")
    t(f"{mangled}m", f"{wrapped}.Protocol" if existential else f"{wrapped}.Type")
    t(f"{mangled}Xw", f"weak {text}")
    if existential:
        t(f"{mangled}Xp", f"{text}.Type", why="never parentheses")
t("SiSgSg", "Swift.Int??")
t("yycSgSg", "(() -> ())??")
t("ypXpm", "Any.Type.Protocol")
t("ypXpXp", "Any.Type.Type")
t("ypmXp", "Any.Protocol.Type")
t("ypmm", "Any.Protocol.Type")
t("SH_pXpSg", "Swift.Hashable.Type?")
t("SH_SQpXpSg", "Swift.Hashable & Swift.Equatable.Type?")
t("SaySiGSg", "[Swift.Int]?")
t("SayyycG", "[() -> ()]")
t("SayyycGSg", "[() -> ()]?")
t("SDySSyycG", "[Swift.String : () -> ()]")
t("SayxG", "[A]")
t("SaySaySiGG", "[[Swift.Int]]")
t("SqySiG", "Swift.Int?")
t("SqyyycG", "(() -> ())?")
t("s27ImplicitlyUnwrappedOptionalOySiG", "Swift.Int!")
t("s27ImplicitlyUnwrappedOptionalOyyycG", "(() -> ())!")
t("s27ImplicitlyUnwrappedOptionalOySH_SQpG", "(Swift.Hashable & Swift.Equatable)!")
t("s27ImplicitlyUnwrappedOptionalOyG", "Swift.ImplicitlyUnwrappedOptional")
t("s27ImplicitlyUnwrappedOptionalOySiSSG", "Swift.ImplicitlyUnwrappedOptional<Swift.Int, Swift.String>")
t("Sa", "Swift.Array", why="no arguments")
t("SayG", "Swift.Array")
t("SaySiSSG", "Swift.Array<Swift.Int, Swift.String>")
t("SD", "Swift.Dictionary", why="no arguments")
t("SDyG", "Swift.Dictionary")
t("SDySiG", "Swift.Dictionary<Swift.Int>")
t("SDySiSSSbG", "Swift.Dictionary<Swift.Int, Swift.String, Swift.Bool>")
t("SqyG", "Swift.Optional")
t("SqySiSSG", "Swift.Optional<Swift.Int, Swift.String>")
t("SqySSGSg", "Swift.String??")
no("SaySi_SSG", "genericArguments", why="two lists for one level")

# ------------------------------------------------------------ 7. parameters, members, packs

group(7)
for mangled, text in (
        ("x", "A"), ("qz", "A"), ("q_", "B"), ("q0_", "C"), ("q23_", "Z"), ("q24_", "AB"), ("q25_", "BB"),
        ("q26_", "CB"), ("q50_", "AC"), ("q51_", "BC"), ("q674_", "AAB"), ("qd__", "A1"), ("qd_0_", "B1"),
        ("qd0__", "A2"), ("qd_24_", "Z1"), ("qd_25_", "AB1"), ("qd24_25_", "AB26"), ("qs", "Self"),
        ("q2147483645_", "XYSITYG"), ("qd2147483645__", "A2147483647"),
):
    t(mangled, text)
no("q2147483646_", MALFORMED, why="index 2^31 although the written number is below it; swift-demangle refuses")
no("qd2147483646__", MALFORMED, why="depth 2^31 although the written number is below it; swift-demangle refuses")
no("q2147483648_", MALFORMED, why="a number above 2^31 - 1")
no("qd2147483648__", MALFORMED, why="a number above 2^31 - 1")
no("q", MALFORMED)
no("qd_", MALFORMED, why="depth without index")
no("q0", MALFORMED, why="no closing underscore")
t("$2147483646_", "2147483647")
t("$2147483647_", "2147483648", why="the written number is 2^31 - 1 and the value 2^31; swift-demangle accepts")
t("$n2147483646_", "-2147483647")
t("$n2147483647_", "-2147483648")
no("$2147483648_", MALFORMED, why="a number above 2^31 - 1")
no("$n2147483648_", MALFORMED, why="a number above 2^31 - 1")
# members
t("1TQz", "A.T")
t("1TQy_", "B.T")
t("1TQy0_", "C.T")
t("1TQyd__", "A1.T")
t("1TQyz", "A.T")
t("1TQys", "Self.T")
t("SS1TQx", "Swift.String.T")
t("Si1TQx", "Swift.Int.T")
t("1T_1UQZ", "A.T.U")
t("1T_1U1VQZ", "A.T.U.V")
t("1T_QZ", "A.T")
t("1T_1UQY_", "B.T.U")
t("1T_1UQYd__", "A1.T.U")
t("1T_1UQYs", "Self.T.U")
t("SS1T_1UQX", "Swift.String.T.U")
t("1T1M1PPQz", "A.M.P.T")
t("1T1M1PPQy_", "B.M.P.T")
t("1TSHQz", "A.Swift.Hashable.T")
t("7ElementSTQz", "A.Swift.Sequence.Element")
t("1TSH_1USQQY_", "B.Swift.Hashable.T.Swift.Equatable.U")
t("SS1TSH_1USQQX", "Swift.String.Swift.Hashable.T.Swift.Equatable.U")
t("7ElementSTQy_", "B.Swift.Sequence.Element")
t("SS7ElementSTQx", "Swift.String.Swift.Sequence.Element")
t("1TSH_1USQQZ", "A.Swift.Hashable.T.Swift.Equatable.U")
t("7ElementSTQzSg", "A.Swift.Sequence.Element?")
t("7ElementSTQzm", "A.Swift.Sequence.Element.Type")
t("7ElementSTQzxQp", "repeat A.Swift.Sequence.Element")
t("7ElementSTQzxQpSg", "(repeat A.Swift.Sequence.Element)?", why="the pattern is the member")
no("Qz", MALFORMED, why="no member name")
no("1TQy", MALFORMED, why="no parameter")
no("1TQx", MALFORMED, why="no type below the member")
no("QZ", MALFORMED, why="no list")
no("1TQZ", MALFORMED, why="a list without the mark that ends it")
no("yQZ", MALFORMED, why="a list of members is written without y and is not empty")
# packs
t("xSiQp", "repeat A")
t("x_QP", "Pack{A}")
t("q_q0_Qp", "repeat B")
t("q0_q0_Qp_t", "(repeat C)")
t("q0_Sgq0_Qp_t", "(repeat C?)")
t("4Main1SVyq0_q0_Qp_QPG", "Main.S<Pack{repeat C}>")
t("4Main1SVyyQPG", "Main.S<Pack{}>")

# ------------------------------------------------------------ 8. function types

group(8)
CONVENTIONS = (
    ("c", ""), ("XE", ""), ("XK", "@autoclosure "), ("XA", "@autoclosure "), ("XB", "@convention(block) "),
    ("XL", "@escaping @convention(block) "), ("XC", "@convention(c) "),
)
for operator, prefix in CONVENTIONS:
    t(f"yy{operator}", f"{prefix}() -> ()")
    t(f"SSSi{operator}", f"{prefix}(Swift.Int) -> Swift.String")
    t(f"SSSiYaYbKYCYT{operator}", f"{prefix}nonisolated(nonsending) @Sendable (Swift.Int) async throws -> sending Swift.String")
    no(f"y{operator}", MALFORMED, why="no result")
MARKS = (
    ("Ya", "() async -> ()"), ("Yb", "@Sendable () -> ()"), ("K", "() throws -> ()"),
    ("YA", "@isolated(any) () -> ()"), ("YC", "nonisolated(nonsending) () -> ()"), ("YT", "() -> sending ()"),
    ("ScMYc", "@Swift.MainActor () -> ()"), ("4Main1AVYc", "@Main.A () -> ()"),
    ("4Main1EVYK", "() throws(Main.E) -> ()"), ("SiYK", "() throws(Swift.Int) -> ()"), ("xYK", "() throws(A) -> ()"),
    ("YaK", "() async throws -> ()"), )
for mark, text in MARKS:
    t(f"yy{mark}c", text)
t("yyYaYbc", "@Sendable () async -> ()")
t("yyYaYbKYAYTc", "@isolated(any) @Sendable () async throws -> sending ()")
t("yyYaYb4Main1EVYKScMYcYTXB", "@convention(block) @Swift.MainActor @Sendable () async throws(Main.E) -> sending ()")
t("SSSiYaYbKScMYcYTXE", "@Swift.MainActor @Sendable (Swift.Int) async throws -> sending Swift.String")
for mangled, why in (
        ("yyYaYac", "two async marks"), ("yyYbYbc", "two Sendable marks"), ("yyKKc", "two throws marks"),
        ("yyK4Main1EVYKc", "throws and throws(E)"), ("yyYAYCc", "two isolation marks"),
        ("yyYAScMYcc", "two isolation marks"), ("yyYCScMYcc", "two isolation marks"), ("yyYTYTc", "two sending marks"),
        ("yyYbYac", "async after Sendable"), ("yyKYac", "async after throws"), ("yyKYbc", "Sendable after throws"),
        ("yyYAKc", "throws after isolation"), ("yyYTYAc", "isolation after sending"), ("yyYTKc", "throws after sending"),
        ("yyYAYac", "async after isolation"),
):
    no(mangled, MALFORMED, why=why)
no("yyYKc", MALFORMED, why="throws(E) without E")
no("yyYcc", MALFORMED, why="a global actor without its type")
t("ySic", "(Swift.Int) -> ()")
t("Siyc", "() -> Swift.Int")
t("ySi_SStc", "(Swift.Int, Swift.String) -> ()")
t("ySi1x_SS1ytc", "(x: Swift.Int, y: Swift.String) -> ()")
t("ySid_tc", "(Swift.Int...) -> ()")
t("ySi_Sit_tc", "((Swift.Int, Swift.Int)) -> ()")
t("yyt_tc", "(()) -> ()")
t("yytc", "() -> ()", why="an empty tuple as parameters")
t("ytyc", "() -> ()")
t("ySizc", "(inout Swift.Int) -> ()")
t("ySiYizc", "(inout isolated Swift.Int) -> ()")
t("ySiSgc", "(Swift.Int?) -> ()")
t("S2icSic", "(Swift.Int) -> (Swift.Int) -> Swift.Int")
t("ySiyXEc", "(() -> Swift.Int) -> ()")
t("ySiyXKc", "(@autoclosure () -> Swift.Int) -> ()")
t("yySicc", "((Swift.Int) -> ()) -> ()")
t("ySH_SQpc", "(Swift.Hashable & Swift.Equatable) -> ()")
t("SH_SQpyc", "() -> Swift.Hashable & Swift.Equatable")
t("ySimc", "(Swift.Int.Type) -> ()")
t("SSSinYuYTc", "(sending __owned Swift.Int) -> sending Swift.String")
no("yyzBc", MALFORMED, why="z takes a type")
no("yyXz", "unsupportedOperator:Xz")
no("SHyc", MALFORMED, why="a protocol is not a result")
no("ySHc", MALFORMED, why="a protocol is not a parameter")

# ------------------------------------------------------------ 9. existentials and shapes

group(9)
t("{}_p", "Main.P", P_)
t("{}_{}p", "Main.P & Main.Q", P_, Q_)
t("{}_{}pSg", "(Main.P & Main.Q)?", P_, Q_)
t("SH_{}p", "Swift.Hashable & Main.P", P_)
t("{}_pXp", "Main.P.Type", P_)
t("{}_pm", "Main.P.Protocol", P_)
t("{}_pSgXw", "weak Main.P?", P_)
t("{}_Xl", "Main.P & Swift.AnyObject", P_)
t("{}_{}Xc", "Main.Base & Main.P", P_, C_)
t("{}_SQSo8NSStringCXc", "__C.NSString & Main.P & Swift.Equatable", P_)
t("4Main1P_p", "Main.P", why="a protocol as a name and a context")
t("4Main1PP_p", "Main.P")
t("4Main1P_4Main1QPp", "Main.P & Main.Q")
t("s5Error_p", "Swift.Error")
no("Si_p", MALFORMED, why="Int is not a protocol")
no("{}_p", MALFORMED, S_, why="a struct is not a protocol")
no("SHSQp", MALFORMED, why="a list without the mark that ends it")
no("SHp", MALFORMED, why="a list without the mark that ends it")
no("p", MALFORMED, why="no list")
no("yXc", MALFORMED, why="no superclass")
no("ySo8NSStringCXc", MALFORMED, why="Xc needs a protocol; swift-demangle prints one with an empty list")
no("SH_Xc", MALFORMED, why="no superclass")
no("SH_SQXc", MALFORMED, why="a protocol is not a superclass")
# Objective-C protocols
DELEGATE = objc("So16NSWindowDelegate_p")
t("{}_p", "__C.NSWindowDelegate", DELEGATE, official="$sSo16NSWindowDelegate_pD")
t("{}_pSg", "__C.NSWindowDelegate?", objc("So16NSWindowDelegate_p"), official="$sSo16NSWindowDelegate_pSgD")
t("{}_p", "Main.OP", objc("4Main2OP_p"), official="$s4Main2OP_pD")
t("{}_p", "Swift.Hashable", objc("SH_p"), official="$sSH_pD")
t("{}_{}p", "__C.NSCopying & Main.P", objc("So9NSCopying_p"), P_, official="$sSo9NSCopying_4Main1PPpD")
no("{}", MALFORMED, DELEGATE, why="a protocol alone is not a type")
for bad, why in (
        ("Si", "not an existential"), ("yp", "no protocol"), ("SH_SQp", "two protocols"),
        ("SH_Xl", "AnyObject beside the protocol"), ("So8NSStringC", "a class"), ("", "an empty name"),
        ("SH", "a protocol, not an existential"), ("Z", "not a name the grammar reads"),
        ("SH_pSg", "an optional existential"), ("SH_pXp", "a metatype"),
):
    no("{}_p", "reference:objcProtocolReference", objc(bad), why=why)
# constrained existentials written with XP
SOURCE = "any Main.Source<Self.Main.Source.Element == Swift.Int>"
t("4Main6Source_pSi7ElementAaBPRts_XP", SOURCE)
t("4Main6Source_pSi7ElementRts_XP", "any Main.Source<Self.Element == Swift.Int>")
t("4Main6Source_px7ElementAaBPRts_XP", "any Main.Source<Self.Main.Source.Element == A>")
t("4Main6Source_pSi7ElementAaBPRts_XPSg", f"({SOURCE})?")
t("4Main6Source_pSi7ElementAaBPRts_XPm", f"({SOURCE}).Type")
t("4Main6Source_pSi7ElementAaBPRts_XPXp", f"{SOURCE}.Type")
t("4Main6Source_pSi7ElementAaBPRts_XPXw", f"weak {SOURCE}")
t("ypRi_s_XPm", "(any Any<Self: ~Swift.Copyable>).Type")
t("ypRi_s_XPXp", "any Any<Self: ~Swift.Copyable>.Type")
t("3Inv3Tok_pRi_s_XP", "any Inv.Tok<Self: ~Swift.Copyable>")
no("XP", MALFORMED, why="no list and no type")
no("ypXP", MALFORMED, why="no requirement")
no("ypyXP", MALFORMED, why="the list is written without y")
no("ypRi_sXP", MALFORMED, why="a list without the mark that ends it")
no("Ri_s_XP", MALFORMED, why="no base type")
# constrained existentials through shapes
ANY_NC = "any Any<Self: ~Swift.Copyable>"
NC_SHAPE = shape("ypRi_s_XP", 0x800)
t("{}Xj", ANY_NC, NC_SHAPE, official="$sypRi_s_XPD")
t("{}XjSg", f"({ANY_NC})?", NC_SHAPE, official="$sypRi_s_XPSgD")
t("{}Xj", "any Inv.Tok<Self: ~Swift.Copyable>", shape("3Inv3Tok_pRi_s_XP", 0x800), official="$s3Inv3Tok_pRi_s_XPD")
SHAPE_TYPE = "4Main6Source_px7ElementAaBPRts_XP"
for flags in (0x100, 0x1900, 0x1901):
    t("{}SiXj", SOURCE, shape(SHAPE_TYPE, flags, 1), official="$s4Main6Source_pSi7ElementAaBPRts_XPD")
t("{}SSXj", "any Main.Source<Self.Main.Source.Element == Swift.String>", shape(SHAPE_TYPE, 0x1900, 1),
  official="$s4Main6Source_pSS7ElementAaBPRts_XPD")
t("{}SiXjSg", f"({SOURCE})?", shape(SHAPE_TYPE, 0x1900, 1), official="$s4Main6Source_pSi7ElementAaBPRts_XPSgD")
t("{}SiXj", f"{SOURCE}.Type", shape(SHAPE_TYPE + "Xp", 0x1B02, 1), official="$s4Main6Source_pSi7ElementAaBPRts_XPXpD")
t("{}SiSSXj", "any Any<Swift.String == Swift.Int>", shape("ypxq_RS_XP", 0x100, 2), official="$sypSiSSRS_XPD")
t("{}SiSSXj", "any Any<Swift.Int == Swift.String>", shape("ypq_xRS_XP", 0x100, 2), official="$sypSSSiRS_XPD")
no("{}Xj", "existentialShape", shape(SHAPE_TYPE, 0x1900, 1), why="no argument for one parameter")
no("{}SiSiXj", "existentialShape", shape(SHAPE_TYPE, 0x1900, 1), why="two arguments for one parameter")
no("{}SiXj", "existentialShape", NC_SHAPE, why="an argument without a generalization signature")
no("{}Xj", "reference:existentialShape", shape(SHAPE_TYPE, 0x800), why="parameter 0 with a count of 0")
no("{}SiXj", "reference:existentialShape", shape("4Main6Source_pq_7ElementAaBPRts_XP", 0x100, 1),
   why="parameter 1 with a count of 1")
no("{}SiXj", "reference:existentialShape", shape("4Main6Source_pqd__7ElementAaBPRts_XP", 0x100, 1),
   why="a parameter of depth 1")
for flags, why in ((0x903, "kind 3"), (0x9ff, "kind 255"), (0xd00, "bit 0x400"), (0x2900, "bit 0x2000"),
                   (0x4900, "bit 0x4000"), (0x8900, "bit 0x8000"), (0x10900, "bit 0x10000"),
                   (0x80000900, "bit 31")):
    no("{}SiXj", "reference:existentialShape", shape(SHAPE_TYPE, flags, 1), why=why)
for bit in range(17, 31):
    no("{}SiXj", "reference:existentialShape", shape(SHAPE_TYPE, 0x900 | 1 << bit, 1), why=f"bit {bit}")
for bad, why in (
        ("Si", "not a constrained existential"), ("yp", "an unconstrained existential"),
        ("SH_p", "an unconstrained existential"), ("ypXp", "an unconstrained existential metatype"),
        ("ypRi_s_XPm", "a metatype, not an existential metatype"), ("ypRi_s_XPSg", "an optional"),
        ("Z", "not a name the grammar reads"), ("", "an empty name"),
):
    no("{}Xj", "reference:existentialShape", shape(bad, 0x800), why=why)
no("{}", MALFORMED, NC_SHAPE, why="a shape alone is not a type")
no("{}Sg", MALFORMED, NC_SHAPE, why="a shape is not a type")
no("SiXj", MALFORMED, why="no shape")
no("Xj", MALFORMED, why="no shape")
no("{}SiXj", MALFORMED, S_, why="a struct is not a shape")

# ------------------------------------------------------------ 10. requirements inside XP

group(10)
for mangled, requirements in (
        ("SiRss_", "Self == Swift.Int"),
        ("SiRsz_", "A == Swift.Int"),
        ("SiRs__", "B == Swift.Int"),
        ("SiRs0__", "C == Swift.Int"),
        ("SiRsd___", "A1 == Swift.Int"),
        ("SiSSRS_", "Swift.String == Swift.Int"),
        ("SixRS_", "A == Swift.Int"),
        ("Si1TRts_", "Self.T == Swift.Int"),
        ("Si1TRtz_", "A.T == Swift.Int"),
        ("Si1TRt__", "B.T == Swift.Int"),
        ("Si7ElementSTRts_", "Self.Swift.Sequence.Element == Swift.Int"),
        ("Si1A_1BRTs_", "Self.A.B == Swift.Int"),
        ("Si1A_1BRTz_", "A.A.B == Swift.Int"),
        ("Si1A_1BRT__", "B.A.B == Swift.Int"),
        ("Ri_s_", "Self: ~Swift.Copyable"),
        ("Ri0_s_", "Self: ~Swift.Escapable"),
        ("Ri_z_", "A: ~Swift.Copyable"),
        ("Ri0___", "B: ~Swift.Escapable"),
        ("Ri___", "B: ~Swift.Copyable"),
        ("Ri_d___", "A1: ~Swift.Copyable"),
        ("Ri_s_Ri0_s", "Self: ~Swift.Copyable, Self: ~Swift.Escapable"),
        ("SiRss_SSRsz", "Self == Swift.Int, A == Swift.String"),
):
    t(f"yp{mangled}XP", f"any Any<{requirements}>")
t("ypSi1TRts_ABRszXP", "any Any<Self.T == Swift.Int, A == Self.T>", why="Rt adds the member as a substitution")
t("ypSi1A_1BRTs_ACRszXP", "any Any<Self.A.B == Swift.Int, A == Self.A.B>", why="RT adds the member as a substitution")
no("ypRi1_s_XP", "invertedProtocols", why="inverted protocol 2; swift-demangle prints <bit 2>")
no("ypRi2147483646_s_XP", "invertedProtocols", why="inverted protocol 2^31 - 1; swift-demangle prints it")
no("ypRi_", MALFORMED, why="no parameter")
no("ypRss_XP", MALFORMED, why="the requirement takes the base type")
no("ypSiRS_XP", MALFORMED, why="the requirement takes the base type")
no("ypSiRts_XP", MALFORMED, why="no member name")
no("ypSiRTs_XP", MALFORMED, why="no member list")
no("SiRss", MALFORMED, why="a requirement alone is not a type")
no("Ri_s", MALFORMED, why="a requirement alone is not a type")

# ------------------------------------------------------------ 4. levels, nesting and extensions

group(4)
t("4Main5OuterV5InnerV", "Main.Outer.Inner")
t("4Main5OuterV5InnerVySi_SSG", "Main.Outer<Swift.Int>.Inner<Swift.String>")
t("4Main5OuterV5InnerVySi_G", "Main.Outer<Swift.Int>.Inner")
t("4Main5OuterV5InnerVy_SiG", "Main.Outer.Inner<Swift.Int>")
t("4Main5OuterV5InnerVySiG", "Main.Outer.Inner<Swift.Int>", why="the lists ran out")
t("4Main5OuterV5InnerVy_G", "Main.Outer.Inner", why="two empty lists")
t("4Main5OuterV5InnerVyG", "Main.Outer.Inner")
t("4Main5OuterV5InnerVySiSS_SbG", "Main.Outer<Swift.Int, Swift.String>.Inner<Swift.Bool>")
t("4Main1AV1BV1CVySi__SSG", "Main.A<Swift.Int>.B.C<Swift.String>")
t("4Main1AV1BV1CVy_Si_G", "Main.A.B<Swift.Int>.C")
t("4Main1SVyG", "Main.S")
t("{}ySi_SSG", "Main.Outer<Swift.Int>.Inner<Swift.String>", INNER)
t("{}y_SiG", "Main.Outer.Inner<Swift.Int>", INNER)
t("{}ySiG", "Main.Outer.Inner<Swift.Int>", INNER)
t("{}ySi_G", "Main.Outer<Swift.Int>.Inner", INNER)
no("{}ySi_SS_SbG", "genericArguments", INNER, why="three lists for two levels")
no("{}ySi_SSG", "genericArguments", S_, why="two lists for one level")
no("4Main1SVySi_SiG", "genericArguments", why="two lists for one level")
no("4Main1SVy_SiG", "genericArguments", why="two lists for one level")
no("4Main1SVy_G", "genericArguments", why="two empty lists for one level")
no("4Main5OuterV5InnerVySi_SS_SbG", "genericArguments")
no("4Main1SVyyG", MALFORMED, why="y is not a separator")
no("4Main1SVySi", MALFORMED, why="arguments without G")
no("4Main1SVSiG", MALFORMED, why="no y")
no("4Main1SVySiGySSG", MALFORMED, why="the type already has arguments")
no("SaySiGySSG", MALFORMED, why="the type already has arguments")
no("SiSgySSG", MALFORMED, why="Optional already has its argument")
no("xySiG", MALFORMED, why="a parameter takes no arguments")
no("ytySiG", MALFORMED, why="a tuple takes no arguments")
no("SHySiG", MALFORMED, why="a protocol takes no arguments")
no("G", MALFORMED)
no("4Main1SVySiG1TV", MALFORMED, why="a context must be without arguments")
no("SaySiG1SV", MALFORMED, why="a context must be without arguments")
no("4Main1PP1SV", MALFORMED, why="a protocol is not a context; swift-demangle prints Main.P.S")
no("SH1SV", MALFORMED, why="a protocol is not a context; swift-demangle prints Swift.Hashable.S")
no("x1SV", MALFORMED, why="a parameter is not a context")
# extensions
t("4Main1SV5OtherE1TV", "(extension in Other):Main.S.T")
t("4Main1SVAAE1TV", "(extension in Main):Main.S.T")
t("SisE5InnerV", "(extension in Swift):Swift.Int.Inner")
t("Si4MainE5InnerV", "(extension in Main):Swift.Int.Inner")
t("Sq4MainE5InnerVySi_G", "(extension in Main):Swift.Int?.Inner")
t("Sq4MainE5InnerVySS_SiG", "(extension in Main):Swift.String?.Inner<Swift.Int>")
t("Sa4MainE5InArrVySi_G", "(extension in Main):[Swift.Int].InArr")
t("SD4MainE5InDicVySiSS_G", "(extension in Main):[Swift.Int : Swift.String].InDic")
t("Sa4MainE5InArrV", "(extension in Main):Swift.Array.InArr")
t("So9NSRunLoopC10FoundationE16SchedulerOptionsV", "(extension in Foundation):__C.NSRunLoop.SchedulerOptions")
t("So9NSRunLoopC10FoundationE16SchedulerOptionsVSg", "(extension in Foundation):__C.NSRunLoop.SchedulerOptions?")
t("4Main1SV5OtherE1TV5InnerV", "(extension in Other):Main.S.T.Inner")
t("4Main1SV5OtherE1TVySi_G", "(extension in Other):Main.S<Swift.Int>.T")
t("4Main1SV5OtherE1TVySi_SSG", "(extension in Other):Main.S<Swift.Int>.T<Swift.String>")
t("s5SliceV5IndexaySaySiG_G", "Swift.Slice<[Swift.Int]>.Index")
t("SD5IndexVySiSS_G", "[Swift.Int : Swift.String].Index")
t("Sh8IteratorVySi_GSg", "Swift.Set<Swift.Int>.Iterator?")
t("ScS12ContinuationVySi_G", "Swift.AsyncStream<Swift.Int>.Continuation")
no("4Main1SVySiG5OtherE1TV", MALFORMED, why="an extension takes a type without arguments")
no("SaySiG4MainE1TV", MALFORMED, why="an extension takes a type without arguments")
no("SH4MainE1TV", MALFORMED, why="a protocol is not a nominal type; swift-demangle accepts")
no("4Main1SVxE1TV", MALFORMED, why="the extension's module is not a module")
no("x4MainE1TV", MALFORMED, why="a parameter is not a nominal type")
no("4MainE1TV", MALFORMED, why="a module is not a nominal type")

# ------------------------------------------------------------ 12. imported symbols

group(12)
t("{}", "Main.S", S_)
t("{}Sg", "Main.S?", S_)
t("{}m", "Main.S.Type", S_)
t("{}ySiG", "Main.S<Swift.Int>", S_)
t("{}", "__C.NSString", "$sSo8NSStringCMn")
t("{}", "Swift.Int", "$sSiMn")
t("{}", "(extension in Foundation):__C.NSRunLoop.SchedulerOptions", "$sSo9NSRunLoopC10FoundationE16SchedulerOptionsVMn")
t("{}", "Main.Foo", "$s4Main3Foo33_0123456789ABCDEF0123456789ABCDEFLLVMn", difference=1,
  printed="Main.(Foo in _0123456789ABCDEF0123456789ABCDEF)")
t("{}_p", "Swift.Hashable", "$sSHMp", official="$sSH_pD")
t("{}_p", "Swift.Error", "$ss5ErrorMp", official="$ss5Error_pD")
t("{}_p", "Main.P", "$s4Main1PMp", official="$s4Main1P_pD")
no("{}", MALFORMED, P_, why="a protocol alone is not a type")
no("{}", MALFORMED, "$sSHMp", why="a protocol alone is not a type")
no("{}Sg", MALFORMED, P_, why="a protocol is not a type")
# entities that do not give what the suffix asks for
for symbol, why in (
        ("$s4Main3fooyyFMn", "an operator the grammar lacks"), ("$sSaySiGMn", "arguments"), ("$sSHMn", "a protocol"),
        ("$sSiSiMn", "two items"), ("$sSiSgMn", "Optional has an argument"), ("$sSimMn", "a metatype"),
        ("$sytMn", "a tuple"), ("$s4MainMn", "an identifier"), ("$sMn", "nothing"), ("$sABMn", "a missing substitution"),
        ("$s4Main3BoxVAASiRszlE02InB3ExtVMn", "an extension with a generic signature"),
):
    t("{}", f"«{symbol}»", symbol, unnamed=True, why=why)
GUILLEMETS = "«$s4Main3fooyyFMn»"
t("{}Sg", f"{GUILLEMETS}?", "$s4Main3fooyyFMn", unnamed=True)
t("{}m", f"{GUILLEMETS}.Type", "$s4Main3fooyyFMn", unnamed=True)
t("{}ySiG", f"{GUILLEMETS}<Swift.Int>", "$s4Main3fooyyFMn", unnamed=True)
t("{}ySi_SSG", f"{GUILLEMETS}<Swift.Int, Swift.String>", "$s4Main3fooyyFMn", unnamed=True, why="outermost first")
t("{}ySi_SS_SbSuG", f"{GUILLEMETS}<Swift.Int, Swift.String, Swift.Bool, Swift.UInt>", "$s4Main3fooyyFMn",
  unnamed=True, why="all lists as one")
t("{}y_G", GUILLEMETS, "$s4Main3fooyyFMn", unnamed=True, why="empty lists")
for symbol, why in (
        ("$s4Main1PPMp", "a P, which the entity must not have"), ("$s4Main1SVMp", "a struct"), ("$sSiMp", "a struct"),
        ("$s4Main3fooyyFMp", "an operator the grammar lacks"), ("$sSH_pMp", "an existential"),
):
    t("{}_p", f"«{symbol}»", symbol, unnamed=True, why=why)
for symbol, why in (
        ("$s4MainMXM", "a module"), ("$s4MainMXE", "an extension"), ("$s4MainMXX", "an anonymous context"),
        ("$sSiN", "type metadata"), ("$sSiMa", "a metadata accessor"), ("$sSiMf", "full metadata"),
        ("$sSHTL", "a base conformance descriptor"), ("OBJC_CLASS_$_NSObject", "an Objective-C class"),
        ("$sSi", "no suffix"), ("malloc", "not a Swift symbol"),
):
    no("{}", "reference:importedSymbolKind", symbol, why=why)
# opaque results
t("{}yQo_", f"<<opaque return type of {OQ}>>.0", OQ, difference=3, printed=f"{OQT}.0")
t("{}yQo0_", f"<<opaque return type of {OQ}>>.1", OQ, difference=3, printed=f"{OQT}.1")
t("{}yQo_Sg", f"(<<opaque return type of {OQ}>>.0)?", OQ, difference=3, printed=f"({OQT}.0)?")
t("{}yQo_m", f"(<<opaque return type of {OQ}>>.0).Type", OQ, difference=3, printed=f"({OQT}.0).Type")
t("{}yQo_Xw", f"weak <<opaque return type of {OQ}>>.0", OQ, difference=3, printed=f"weak {OQT}.0")
t("{}ySiQo_", f"<<opaque return type of {OQA}>>.0<Swift.Int>", OQA, difference=3, printed=f"{OQAT}.0",
  why="swift-demangle does not print the argument")
t("{}ySi_SSQo_", f"<<opaque return type of {OQA}>>.0<Swift.Int, Swift.String>", OQA, difference=3,
  printed=f"{OQAT}.0", why="outermost first; swift-demangle does not print the arguments")
no("{}", MALFORMED, OQ, why="an opaque type alone is not a type")
no("{}Sg", MALFORMED, OQ, why="an opaque type is not a type")
no("{}Qo_", MALFORMED, OQ, why="no y")
no("{}yQo", MALFORMED, OQ, why="no index")
no("{}yQo_", MALFORMED, S_, why="a struct is not an opaque type")
no("4Main1SVyQo_", MALFORMED, why="a struct is not an opaque type")
no("yQo_", MALFORMED, why="no opaque type")

# ------------------------------------------------------------ 5. substitutions

group(5)
t("4Main1SV_ACt", "(Main.S, Main.S)")
t("4Main1SV_A2Ct", "(Main.S, Main.S, Main.S)", why="two copies")
t("4Main1SV_A0Ct", "(Main.S, Main.S)", why="0 pushes one")
t("4Main1SV_A1Ct", "(Main.S, Main.S)")
t("4Main1SV_AcCct", "(Main.S, (Main.S) -> Main.S)", why="a lower-case letter goes on")
t("4Main1SV_A2cCct", "(Main.S, Main.S, (Main.S) -> Main.S)")
t("4Main1SV_AA1TVt", "(Main.S, Main.T)", why="an identifier is an entry")
t("4Main1SV_AA1BVAA1CVt", "(Main.S, Main.B, Main.C)")
no("4Main1SV_AA1BV_AA1CVt", MALFORMED, why="a second mark for the first element leaves an item over")
t("Si_S2it", "(Swift.Int, Swift.Int, Swift.Int)")
t("S0i", "Swift.Int")
t("S1i", "Swift.Int")
t("ScA_ScFp", "Swift.Actor & Swift.Executor")
t("SH_S2Hp", "Swift.Hashable & Swift.Hashable & Swift.Hashable", why="two copies of a standard protocol")
no("S2H_p", MALFORMED, why="the mark follows the second copy, so the first is left over")
t("SiSg_AAt", "(Swift.Int?, Swift.Int?)", why="Sg adds an entry")
t("SiSg_A0At", "(Swift.Int?, Swift.Int?)")
chain = "Si" + "Sg" * 28
t(f"{chain}_A_A0_t", f"(Swift.Int{'?' * 28}, Swift.Int{'?' * 27}, Swift.Int{'?' * 28})", why="entries 26 and 27")
t(f"{chain}_AZt", f"(Swift.Int{'?' * 28}, Swift.Int{'?' * 26})", why="entry 25")
no(f"{chain}_A1_t", MALFORMED, why="entry 28 of 28")
no("A", MALFORMED, why="the name ends after A")
no("AA", MALFORMED, why="no entry")
no("A_", MALFORMED, why="no entry 26")
no("A0_", MALFORMED, why="no entry 27")
no("Si_AAt", MALFORMED, why="a standard type adds no entry")
no("4Main1SV_ADt", MALFORMED, why="three entries")
no("4Main1SV_A?", MALFORMED, why="not a letter")
no("4Main1SV_A2049Ct", MALFORMED, why="2049 copies")
no("4Main1SV_A2147483648Ct", MALFORMED, why="a number above 2^31 - 1")
no("4Main1SV_A2048", MALFORMED, why="a number without a letter")
t("4Main1SV_A2048Ct", "(" + ", ".join(["Main.S"] * 2049) + ")", why="2048 copies")
t("Si_S2047it", "(" + ", ".join(["Swift.Int"] * 2048) + ")", why="2048 copies of a standard type")
no("S2049i", MALFORMED, why="2049 copies of a standard type")
no("S2147483648i", MALFORMED, why="a number above 2^31 - 1")
no("S2", MALFORMED, why="the name ends after the number")
no("S2g", MALFORMED, why="g is not a standard letter")
no("S2o", MALFORMED, why="o is not a standard letter")
# what references add
t("{}_AAt", "(Main.S, Main.S)", S_, official="$s4Main1SV_ACtD", why="a context reference is an entry")
t("{}Sg_AAt", "(Main.S?, Main.S)", S_, official="$s4Main1SVSg_ACtD")
t("{}Sg_ABt", "(Main.S?, Main.S?)", S_, official="$s4Main1SVSg_ADtD")
t("{}_{}AAABt", "(Main.S, Main.G, Main.S, Main.G)", S_, G_, official="$s4Main1SV_AA1GVAcEtD")
no("{}_ABt", MALFORMED, S_, why="a context reference is one entry, not the two of a written name")
t("{}_p_AA_pt", "(Main.P, Main.P)", P_, official="$s4Main1P_p_4Main1P_ptD")
t("{}_p_AA_pt", "(__C.NSWindowDelegate, __C.NSWindowDelegate)", DELEGATE,
  official="$sSo16NSWindowDelegate_p_So16NSWindowDelegate_ptD", why="an Objective-C protocol reference is an entry")
t("{}yQo__AAt", f"(<<opaque return type of {OQ}>>.0, <<opaque return type of {OQ}>>.0)", OQ,
  official="$s3Dep4opqGQryFQOyQo__3Dep4opqGQryFQOyQo_tD", difference=3, printed=f"({OQT}.0, {OQT}.0)",
  why="an opaque reference is no entry, so AA is the result")
no("{}yQo__ABt", MALFORMED, OQ, why="one entry")
no("{}Xj_AAt", MALFORMED, NC_SHAPE, why="neither a shape reference nor Xj is an entry")
no("{}_AAt", MALFORMED, NC_SHAPE, why="a shape reference is no entry")
# identifiers inside dropped conformances
t("4Main3FooVySiSiSH5OtheryHCg_G_AD1VVt", "(Main.Foo<Swift.Int>, Other.V)", why="an entry made in a dropped part")
t("4Main3FooVySiSiSH5OtheryHCg_G_AEt", "(Main.Foo<Swift.Int>, Main.Foo<Swift.Int>)")
no("4Main3FooVySiG_AD1VVt", MALFORMED, why="without the conformance the entry is not there")

# ------------------------------------------------------------ 11. conformances that are parsed and dropped

group(11)
FOO = "Main.Foo<Swift.Int>"
CONFORMANCES = (
    ("SiSHHPyHC", "concrete, in the type's module"),
    ("SiSHHpyHC", "concrete, in the protocol's module"),
    ("SiSH5OtheryHC", "retroactive, with a module"),
    ("SiSHsyHC", "retroactive, in module Swift"),
    ("Si4Main1PPHPyHC", "protocol written with P"),
    ("Si4Main1PHPyHC", "protocol as name and context"),
    ("SiSHHPSiSQHPyHC_HC", "with a condition"),
    ("SiSHHPSiSQHPyHC_SiSLHPyHCHC", "with two conditions"),
    ("SiSHHPxSHHD0__HC", "with a dependent condition"),
    ("xSHHD0_", "dependent, root"),
    ("xSHHD1_", "dependent, root with index 0"),
    ("xSHHD0_SQHI0_", "dependent, inherited"),
    ("xSHHD0_xSQHA0_", "dependent, associated"),
    ("xSHHD0_xHO", "opaque"),
    ("xSHHD0__HX", "pack of one"),
    ("yHX", "empty pack"),
    ("SiSHHPyHC_xSHHD0_HX", "pack of two"),
)
for conformance, why in CONFORMANCES:
    t(f"4Main3FooVySi{conformance}g_G", FOO, why=why)
t("4Main3FooVySiSiSHHPyHCg0_G", FOO, why="index 1")
t("4Main3FooVySiSHHPyHCg_G", "Main.Foo", why="the conformance takes the only type, so the list is empty")
t("4Main3FooVySiSiSHHPyHCg_SiSQHPyHCg0_G", FOO, why="two retroactive conformances")
t("4Main3FooVyxq_SiSHHPyHCg_G", "Main.Foo<A, B>")
t("{}ySiSiSHHPyHCg_G", "Main.S<Swift.Int>", S_)
t("{}ySiSiSHHPyHCg_Qo_", f"<<opaque return type of {OQA}>>.0<Swift.Int>", OQA, difference=3, printed=f"{OQAT}.0",
  official="$s3Dep4opqGyQrxlFQOySiSiSHHPyHCg_Qo_D", why="after Qo")
t("{}SiSiSHHPyHCg_Xj", SOURCE, shape(SHAPE_TYPE, 0x1900, 1), official="$s4Main6Source_pSi7ElementAaBPRts_XPD",
  why="after Xj")
t("{}SiSiSHHPyHCg_SiSQHPyHCg0_Xj", SOURCE, shape(SHAPE_TYPE, 0x1900, 1),
  official="$s4Main6Source_pSi7ElementAaBPRts_XPD")
for mangled, why in (
        ("4Main3FooVySixSHHD_g_G", "index 0 after HD"),
        ("4Main3FooVySixSHHD0_SQHI_g_G", "index 0 after HI"),
        ("4Main3FooVySixSHHD0_xSQHA_g_G", "index 0 after HA"),
        ("4Main3FooVySiSiSHHPyHCG", "a conformance without g is not an argument"),
        ("4Main3FooVySiSiSHHPHCg_G", "no list of conditions"),
        ("4Main3FooVySiSiSHyHCg_G", "a protocol, not a conformance reference"),
        ("4Main3FooVySHHPyHCg_G", "no conforming type"),
        ("4Main3FooVySiSiHPg_G", "HP without a protocol"),
        ("4Main3FooVySiSiSHHPyHCg_SiG", "a type after the retroactive conformances"),
        ("4Main3FooVySiSHHD0_g", "no G"),
):
    no(mangled, MALFORMED, why=why)
no("SiSHHPyHC", MALFORMED, why="a conformance is not a type")
no("SiSHHPyHCg_", MALFORMED, why="a retroactive conformance is not a type")
no("SHHP", MALFORMED, why="a conformance reference is not a type")

# ------------------------------------------------------------ 6. identifiers

group(6)
t("10HelloWorld0A0V", "HelloWorld.Hello", why="word 0")
t("10HelloWorld0B0V", "HelloWorld.World")
t("10HelloWorld0aB0V", "HelloWorld.HelloWorld")
t("10HelloWorld0aB4NameV", "HelloWorld.HelloWorldName")
t("10HelloWorld0b0V0a0V", "HelloWorld.World.Hello")
t("10HelloWorld04abCdB0V", "HelloWorld.abCdWorld", why="letters after a run")
t("04abCdB04MainV", "abCdCd.Main", why="a word of the run just appended")
t("6ab_cDe0A0V0B0V", "ab_cDe.ab.De", why="an underscore ends a word, one character is none")
t("8ab1Cd2Ef0A0V0b0V0c0V", "ab1Cd2Ef.ab1.Cd2.Ef", why="digits belong to words")
t("10HTTPServer0A0V", "HTTPServer.HTTPServer", why="capitals after capitals do not start a word")
t("4_abc0A0V", "_abc.abc", why="a word does not start at an underscore")
WORDS = "".join(f"{chr(ord('A') + i)}a" for i in range(26))
t(f"52{WORDS}0Z0V", f"{WORDS}.Za", why="26 words")
t(f"54{WORDS}Bb0Z0V", f"{WORDS}Bb.Za", why="a 27th word is not counted")
t(f"52{WORDS}0a0V", f"{WORDS}.Aa")
t("8MainMain0B0V", "MainMain.Main", why="a repeated word is counted again")
no("4Main0B0V", MALFORMED, why="no word 1")
no("0A0V", MALFORMED, why="no word 0")
no("s0A0V", MALFORMED, why="no word 0")
no("1a1b0A0V", MALFORMED, why="words of one character are not counted")
no("{}0A0V", MALFORMED, S_, why="a referent gives no words")
no("007Caf_dma0A0V", MALFORMED, why="Punycode gives no words")
no("4Main0A", MALFORMED, why="the name ends inside an identifier")
no("9Main", MALFORMED, why="a run past the end")
no("5ab{}V", MALFORMED, S_, why="a reference inside a run")
no("10Ma{}", MALFORMED, S_, why="a reference inside a run")
no("0a{}", MALFORMED, S_, why="a reference inside word substitution")
no("S{}", MALFORMED, S_, why="a reference where a character is needed")
no("A{}", MALFORMED, S_, why="a reference where a character is needed")
no("B{}", MALFORMED, S_, why="a reference where a character is needed")
no("Q{}", MALFORMED, S_, why="a reference where a character is needed")
no("X{}", MALFORMED, S_, why="a reference where a character is needed")
no("${}", MALFORMED, S_, why="a reference inside an index")
no("2147483648a", MALFORMED, why="a run length above 2^31 - 1")
no("4294967296x", MALFORMED, why="a run length above 2^32")
# Punycode
for encoded, decoded in (
        ("007Caf_dma", "Café"), ("003exa", "Ω"), ("008nave_Gpa", "naïve"), ("006wgvHBa", "日本"), ("004eCIh", "😀"),
        ("007ab_uhJk", "a-b"), ("0012mytype_cpJCa", "my type"), ("0010mytype_qga", "my\u00a0type"),
        ("0018mytype_qgaHGJCFbha", "`my\u00a0type`"), ("0010ab_ohJksgd", "`a+b`"), ("007_1_HhEgb", "`1`"),
        ("006__1_Jia", "é_1"), ("005___bga", "_é"), ("005_1_bga", "1é"), ("0010abc_viEphc", "a b.c"),
):
    t(f"4Main{encoded}V", f"Main.{decoded}")
t("007Caf_dma4MainV", "Café.Main", why="Punycode module")
t("4Main007Caf_dmaV007Caf_dmaV", "Main.Café.Café")
no("000V", MALFORMED, why="an empty identifier")
no("00", MALFORMED, why="no length")
no("4Main009Caf_dmaV", MALFORMED, why="a run one longer than what is left")
no("4Main002_!V", MALFORMED, why="not a Punycode digit")
no("005{}", MALFORMED, S_, why="a reference inside a Punycode run")
# identifiers as labels and contexts
t("Si6_label_t", "(_label: Swift.Int)")
t("Si10HelloWorld_SS0B0t", "(HelloWorld: Swift.Int, World: Swift.String)",
  why="labels give words")

# ------------------------------------------------------------ 13. reasons, each at its limit and past it

group(13)
# scan
for byte in (0x18, 0x1C, 0x1F):
    raw(bytes([byte]) + bytes(8), declined="absoluteSymbolicReference")
raw(b"Si\x18" + bytes(8), declined="absoluteSymbolicReference")
for byte in (0x20, 0x7F, 0x80, 0xC3, 0xFE):
    raw(b"Si" + bytes([byte]), declined="invalidMangledByte")
    raw(bytes([byte]), declined="invalidMangledByte")
raw(b"Si\xff", mangled="Si", text="Swift.Int", official="$sSiD", why="padding is dropped")
raw(b"\xff\xffS\xffi\xff", mangled="Si", text="Swift.Int", official="$sSiD", why="padding between characters")
raw(b"4Ma\xffin1SV", mangled="4Main1SV", text="Main.S", official="$s4Main1SVD", why="padding inside a run")
raw(b"\xff\x02" + bytes(4), mangled="{}", text="Main.S", references=(S_,), official="$s4Main1SVD",
    why="padding before a reference")
add({"declined": "nullReference", "why": "the record's type word is zero"})
add({"declined": "unmappedAddress", "why": "the record's type word points past the image"})
raw(b"\xff" * 65534 + b"Si", mangled="Si", text="Swift.Int", official="$sSiD", why="65,536 bytes")
raw(b"\xff" * 65535 + b"Si", declined="mangledNameLimit", why="65,537 bytes")
LONG = "4Main65525" + "a" * 65525 + "V"
t(LONG, "Main." + "a" * 65525, why="65,536 bytes")
raw(("4Main65526" + "a" * 65526 + "V").encode(), declined="mangledNameLimit", why="65,537 bytes")
# reference words
for byte, why in ((0x01, "context"), (0x02, "context slot"), (0x09, "accessor"), (0x0A, "shape"), (0x0B, "shape"),
                  (0x0C, "Objective-C protocol")):
    raw(bytes([byte]) + bytes(4), mangled="{}", declined="reference:nullReference", why=why)
for byte in (0x03, 0x17):
    raw(bytes([byte]) + bytes(4), mangled="{}", declined="reference:nullReference",
        why="a zero word and an unknown byte: the zero word is stated first")
# A name starts at a multiple of 4, so its first reference word stands one byte after it.
for byte in (0x01, 0x02, 0x0B, 0x0C):
    raw(bytes([byte]) + (4).to_bytes(4, "little"), mangled="{}", declined="reference:misalignedAddress",
        why="target at name + 5")
    raw(bytes([byte]) + (0x7FFFFFFF).to_bytes(4, "little"), mangled="{}", declined="reference:unmappedAddress",
        why="target at name + 2^31")
    raw(bytes([byte]) + (0x7FFFFFFC).to_bytes(4, "little"), mangled="{}", declined="reference:misalignedAddress",
        why="misaligned and unmapped")
raw(b"\x09" + (0x7FFFFFFF).to_bytes(4, "little"), mangled="{}", declined="reference:unmappedAddress",
    why="an accessor outside the image")
# control bytes, pointing at a module context
no("{}", "reference:contextKind:0", control(1), why="a module")
no("{}", "reference:slotNotAFixup", control(2), why="the pointer slot is not rewritten")
no("{}", "accessorReference", control(9))
no("{}Sg", "accessorReference", control(9))
no("{}", "reference:existentialShape", control(10), why="a nonunique shape")
for number in (3, 4, 5, 6, 7, 8, 13, 14, 16, 22, 23):
    no("{}", f"reference:symbolicReference:{number}", control(number))
# depth: an item made from no other item has depth 1
t("Si" + "m" * 511, "Swift.Int" + ".Type" * 511, why="depth 512")
no("Si" + "m" * 512, "depthLimit", why="depth 513")
t("Si" + "m" * 510 + "_t", "(Swift.Int" + ".Type" * 510 + ")", why="tuple at depth 512")
no("Si" + "m" * 511 + "_t", "depthLimit", why="tuple at depth 513")
t("Si" + "m" * 509 + "Sg_AAt", "({0}, {0})".format("Swift.Int" + ".Type" * 509 + "?"),
  why="a substitution keeps its depth; tuple at 512")
no("Si" + "m" * 509 + "Sg_AAmt", "depthLimit", why="a substitution keeps its depth; tuple at 513")
t("Si" + "Sg" * 511, "Swift.Int" + "?" * 511, unnamed=True,
  why="depth 512 by Sg; swift-demangle prints <<too complex>> from 383 optionals")
no("Si" + "Sg" * 512, "depthLimit", why="depth 513 by Sg")
t("4Main3FooVySiSi" + "m" * 508 + "SHHPyHCg_G", FOO, why="a dropped conformance at depth 512")
no("4Main3FooVySiSi" + "m" * 509 + "SHHPyHCg_G", "depthLimit", why="a dropped conformance makes G 513")
t("{}Xj" + "m" * 509, f"({ANY_NC})" + ".Type" * 509, NC_SHAPE, official="$sypRi_s_XP" + "m" * 509 + "D",
  why="Xj without arguments has the depth of the shape's type, 3")
no("{}Xj" + "m" * 510, "depthLimit", NC_SHAPE, why="513")
argument = "Swift.Int" + ".Type" * 507
t("{}Si" + "m" * 507 + "Xj", f"any Main.Source<Self.Main.Source.Element == {argument}>", shape(SHAPE_TYPE, 0x1900, 1),
  official="$s4Main6Source_pSi" + "m" * 507 + "7ElementAaBPRts_XPD", why="shape type 4 and argument 508")
no("{}Si" + "m" * 508 + "Xj", "depthLimit", shape(SHAPE_TYPE, 0x1900, 1), why="shape type 4 and argument 509")
# text: 2,048 elements of 126 bytes, two parentheses and 2,047 separators are 262,144 bytes
ELEMENT = "a" * 121
AT_LIMIT = "(" + ", ".join([f"Main.{ELEMENT}"] * 2048) + ")"
t(f"4Main121{ELEMENT}V_A2047Ct", AT_LIMIT, why="262,144 bytes of text")
no(f"4Main121{ELEMENT}V_A2047CtSg", "textLimit", why="262,145 bytes of text")
GROWTH = "4Main1PVySiG_" + "".join(f"ACyA2048{letter}G" for letter in "DEFGHI") + "t"
no(GROWTH, "textLimit", why="more than 2^64 characters")
no("4Main1PVySiG_ACyA2048DGACyA2048EGt", "textLimit",
   why="two levels of 2,048")
no("4Main1PVySiG_ACyA2048dGt", MALFORMED, why="a lower-case letter continues the list, and G is a next entry")

# ------------------------------------------------------------ 14. two failures in one name

group(14)
raw(b"Z\x80", declined="invalidMangledByte", why="the scan comes before the program")
raw(b"Z\x18" + bytes(8), declined="absoluteSymbolicReference", why="the scan comes before the program")
raw(b"\x03\x04\0\0\0\x80", declined="invalidMangledByte", why="the scan comes before references")
raw(b"\x80\x18" + bytes(8), declined="invalidMangledByte", why="the first scan failure from the left")
raw(b"\x18" + bytes(8) + b"\x80", declined="absoluteSymbolicReference", why="the first scan failure from the left")
raw(b"\x80" + b"\xff" * 65536, declined="invalidMangledByte", why="before the name is too long")
raw(b"\xff" * 65537 + b"\x80", declined="mangledNameLimit", why="too long before the bad byte")
raw(GROWTH.encode() + b"\xff" * 65536, declined="mangledNameLimit", why="the scan comes before the text")
no("Z{}", "unsupportedOperator:Z", control(3), why="the program fails before the position of the reference")
no("{}Z", "reference:symbolicReference:3", control(3), why="the reference comes first")
no("{}{}", "reference:symbolicReference:3", control(3), control(4), why="the first reference")
no("{}{}", "reference:contextKind:0", control(1), control(3), why="the first reference")
no("Z{}", "unsupportedOperator:Z", control(9))
no("{}Z", "accessorReference", control(9))
no("y{}", "accessorReference", control(9), why="before the check for one item")
no("AA{}", MALFORMED, control(3), why="the missing entry comes first")
no("SiSiZ", "unsupportedOperator:Z", why="before the check for one item")
no("AAZ", MALFORMED, why="the missing entry comes first")
no("ZAA", "unsupportedOperator:Z", why="the first failure")
no("4Main1SVy_SiGZ", "genericArguments", why="the first failure")
no("Z4Main1SVy_SiG", "unsupportedOperator:Z", why="the first failure")
no("ypRi1_s_XPZ", "invertedProtocols", why="the first failure")
no("Si" + "m" * 512 + "Z", "depthLimit", why="the first failure")
no("Si" + "m" * 511 + "Z", "unsupportedOperator:Z", why="depth 512 is allowed")
no("4Main1SVySi" + "m" * 511 + "_SiG", "genericArguments", why="the operator's condition comes before the depth")
no("{}SiSi" + "m" * 511 + "Xj", "existentialShape", shape(SHAPE_TYPE, 0x1900, 1),
   why="the operator's condition comes before the depth")
no("ySo8NSStringC" + "m" * 510 + "Xc", MALFORMED, why="the operator's condition comes before the depth")
no(GROWTH + "Z", "unsupportedOperator:Z", why="a name that does not parse has no text")
no(f"4Main121{ELEMENT}V_A2047CtSgSi", MALFORMED, why="a name that does not parse has no text")


# ------------------------------------------------------------ what the document says of a reference

# Names of referents: of an imported symbol, of an Objective-C protocol record and of a shape's type.
# A symbol with a good suffix that is not here is written in guillemets.
NAMES = {
    "$s4Main1GVMn": "Main.G", "$s4Main1PMp": "Main.P", "$s4Main1QMp": "Main.Q", "$s4Main1SVMn": "Main.S",
    "$s4Main3Foo33_0123456789ABCDEF0123456789ABCDEFLLVMn": "Main.Foo",
    "$s4Main4BaseCMn": "Main.Base", "$s4Main5OuterV5InnerVMn": "Main.Outer.Inner",
    "$sSHMp": "Swift.Hashable", "$sSiMn": "Swift.Int", "$sSo8NSStringCMn": "__C.NSString",
    "$sSo9NSRunLoopC10FoundationE16SchedulerOptionsVMn": "(extension in Foundation):__C.NSRunLoop.SchedulerOptions",
    "$ss5ErrorMp": "Swift.Error",
}
RECORDS = {"4Main2OP_p": "Main.OP", "SH_p": "Swift.Hashable", "So16NSWindowDelegate_p": "__C.NSWindowDelegate",
           "So9NSCopying_p": "__C.NSCopying"}
SHAPES = {
    "3Inv3Tok_pRi_s_XP": "any Inv.Tok<Self: ~Swift.Copyable>",
    "4Main6Source_px7ElementAaBPRts_XP": "any Main.Source<Self.Main.Source.Element == A>",
    "4Main6Source_px7ElementAaBPRts_XPXp": "any Main.Source<Self.Main.Source.Element == A>.Type",
    "ypRi_s_XP": "any Any<Self: ~Swift.Copyable>",
    "ypq_xRS_XP": "any Any<A == B>", "ypxq_RS_XP": "any Any<B == A>",
}
SYMBOL_KINDS = {"Mn": "nominal", "Mp": "protocol", "MQ": "opaqueType", "MXM": "module", "MXE": "extension",
                "MXX": "anonymous"}
CONTROL_KINDS = {0x01: {"form": "direct"}, 0x02: {"form": "indirect"}, 0x09: {"form": "direct", "kind": "accessor"},
                 0x0A: {"form": "direct", "kind": "existentialShape"}, 0x0B: {"form": "direct", "kind": "existentialShape"},
                 0x0C: {"form": "direct", "kind": "objcProtocol"}}


def referent(reference, reason: str) -> dict:
    """One reference of the document. `reason` is the entry's own, where a reference gave it."""
    if isinstance(reference, str):
        found = {"form": "indirect", "symbol": reference}
        suffix = next((s for s in SUFFIXES if reference.startswith("$s") and reference.endswith(s)), None)
        if suffix:
            found["kind"] = SYMBOL_KINDS[suffix]
        if suffix not in ("Mn", "Mp", "MQ"):
            return {**found, "declined": "importedSymbolKind"}
        if suffix == "MQ":
            return {**found, "name": f"<<opaque return type of {reference}>>"}
        return {**found, "name": NAMES.get(reference, f"\u00ab{reference}\u00bb")}
    if "control" in reference:
        number = reference["control"]
        declined = {0x01: "contextKind:0", 0x02: "slotNotAFixup", 0x09: None, 0x0A: "existentialShape"}
        found = dict(CONTROL_KINDS.get(number, {}))
        if number == 0x01:
            found["kind"] = "module"
        why = declined.get(number, f"symbolicReference:{number}")
        return {**found, "declined": why} if why else found
    if "objcProtocol" in reference:
        found, why = CONTROL_KINDS[0x0C], "objcProtocolReference"
        name = RECORDS.get(reference["objcProtocol"])
    else:
        found, why = CONTROL_KINDS[0x0B], "existentialShape"
        name = SHAPES.get(reference["shape"]["type"])
    return {**found, "declined": why} if reason == why else {**found, "name": name}


def referents(entry: dict) -> list[dict]:
    """The references of the document for one entry, without the address of a local target."""
    declined = entry.get("declined", "")
    reason = declined.removeprefix("reference:") if declined.startswith("reference:") else ""
    if "references" in entry:
        return [referent(reference, reason) for reference in entry["references"]]
    if entry.get("mangled") == WRITTEN:  # one reference word given by its bytes
        control = CONTROL_KINDS.get(bytes.fromhex(entry["bytes"])[0], {})
        return [{"declined": reason} if reason == "nullReference" else {**control, "declined": reason}]
    return []


# ------------------------------------------------------------ the two files

def table() -> str:
    entries = [{**entry, "found": referents(entry)} if referents(entry) else entry for entry in ENTRIES]
    lines = ",\n".join(json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in entries)
    return f'{{"kind":{json.dumps(KIND)},"names":[\n{lines}\n],"schemaVersion":1}}\n'


def image() -> bytes:
    made = Image()
    records = made.section("__TEXT", "__const")
    names = made.section("__TEXT", "__swift5_typeref")
    builtins = made.section("__TEXT", "__swift5_builtin", 4)
    slots = made.section("__DATA_CONST", "__got")
    labels: dict[str, str] = {}

    # The target of every control byte: a module context, which is also no rewritten pointer slot.
    records.label("control").u32(0).rel(None).rel("control.name").label("control.name").text("Control")

    def target(reference) -> tuple[int, str]:
        key = json.dumps(reference, sort_keys=True)
        if isinstance(reference, str):
            if key not in labels:
                labels[key] = f"slot.{len(labels)}"
                slots.label(labels[key]).bind("_" + reference)
            return 0x02, labels[key]
        if "control" in reference:
            return reference["control"], "control"
        number = 0x0C if "objcProtocol" in reference else 0x0B
        if key not in labels:
            label = labels[key] = f"record.{len(labels)}"
            records.align(4).label(label)
            if number == 0x0C:
                records.u32(0).rel(f"{label}.name")
                records.label(f"{label}.name").text(reference["objcProtocol"])
            else:
                made_of = reference["shape"]
                records.u32(0, made_of["flags"]).rel(f"{label}.name").u16(1, 0, 0, 0)
                if made_of["flags"] & 0x100:
                    records.u16(made_of["parameters"], 0, 0, 0)
                records.label(f"{label}.name").text(made_of["type"])
        return number, labels[key]

    for index, entry in enumerate(ENTRIES):
        references = [target(r) for r in entry.get("references", ())]
        if "bytes" not in entry and "mangled" not in entry:
            if entry["declined"] == "nullReference":
                builtins.rel(None)
            else:
                builtins.rel("control", 0x40000000)
        else:
            label = f"name.{index}"
            names.align(4).label(label)
            if "bytes" in entry:
                data = bytes.fromhex(entry["bytes"])
                if references:
                    position = 0
                    while position < len(data):
                        if 1 <= data[position] <= 0x17:
                            number, where = references.pop(0)
                            names.u8(number).rel(where)
                            position += 5
                        else:
                            names.raw(data[position:position + 1])
                            position += 1
                else:
                    names.raw(data)
                names.u8(0)
            else:
                pieces = HOLES[index].split(HOLE)
                for piece, (number, where) in zip(pieces, references):
                    names.raw(piece.encode()).u8(number).rel(where)
                names.mangled(pieces[-1])
            builtins.rel(label)
        builtins.u32(8, 8, 8, 0)
    return made.build().data


def check() -> int:
    named = [(index, entry) for index, entry in enumerate(ENTRIES) if "official" in entry]
    for symbol, name in NAMES.items():
        described = "protocol" if symbol.endswith("Mp") else "nominal type"
        named.append((symbol, {"official": symbol, "text": f"{described} descriptor for {name}"}))
    for name, text in {**RECORDS, **SHAPES}.items():
        named.append((name, {"official": f"$s{name}D", "text": text}))
    given = "".join(entry["official"] + "\n" for _, entry in named)
    result = subprocess.run(["xcrun", "swift-demangle", "-compact"], input=given, capture_output=True, text=True,
                            encoding="utf-8")
    if result.returncode != 0:
        print(f"swift-demangle failed: {result.stderr[-2000:]}", file=sys.stderr)
        return 1
    printed = result.stdout.split("\n")[:-1]
    if len(printed) != len(named):
        print("swift-demangle returned a different number of lines", file=sys.stderr)
        return 1
    for (index, entry), line in zip(named, printed):
        expected = entry.get("officialText", entry.get("text"))
        if isinstance(index, str):  # the document leaves out the discriminator of a private name
            line = re.sub(r"\((\w+) in _[0-9A-F]{32}\)", r"\1", line)
        if line == entry["official"] or line != expected:
            print(f"entry {index} not confirmed: {entry['official'][:200]}\n expected {expected[:400]!r}\n"
                  f" printed  {line[:400]!r}", file=sys.stderr)
            return 1
    for path, data in ((TABLE, table().encode("ascii")), (TARGET, image())):
        if not path.is_file() or path.read_bytes() != data:
            print(f"{path.name} is not current; run names.py", file=sys.stderr)
            return 1
    unnamed = sum("text" in entry and "official" not in entry for entry in ENTRIES)
    declined = sum("declined" in entry for entry in ENTRIES)
    confirmed = sum(isinstance(index, int) for index, _ in named)
    print(f"{len(ENTRIES)} entries: {confirmed} texts and {len(named) - confirmed} names of referents confirmed, "
          f"{declined} declined and {unnamed} texts without an official name, both from the contract alone")
    print("by group: " + ", ".join(f"{number}: {count}" for number, count in sorted(Counter(GROUPS).items())))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="confirm the texts with swift-demangle")
    if parser.parse_args().check:
        return check()
    TABLE.write_bytes(table().encode("ascii"))
    TARGET.write_bytes(image())
    print(f"{len(ENTRIES)} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
