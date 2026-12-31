# Swift static data fixtures

Owned, compile-only sources and the images built from them, for
[the static data contract](../../docs/swift/SWIFT_STATIC_DATA_CONTRACT.md). The images are
inspected as data. Nothing here is loaded or executed.

| Images | Source | Purpose |
| --- | --- | --- |
| `typenames-onone`, `-o`, `-osize` | `TypeNames.swift` | Types that code looks up by name: concrete, generic, nested, tuples, functions, existentials, imported ones; functions that the optimizer merges or outlines |
| `closures-onone`, `-o`, `-osize`, `closures-arm64e` | `Closures.swift` | Closures and boxes that capture values, references, generic values with their metadata sources, and other closures |
| `keypaths-onone`, `-o`, `-osize`, `keypaths-library` | `KeyPaths.swift` | Key paths of every component kind; the last with library evolution |
| `shapes-onone`, `-o`, `-osize`, `shapes-library` | `Shapes.swift` | Existential types with constraints, unique and not, and Objective-C protocols as types |
| `conformances-onone`, `-o`, `-osize`, `conformances-library`, `conformances-arm64e` | `Conformances.swift` | Conformances of every form: conditional, retroactive, resilient, generic, isolated to a global actor, of Objective-C classes, with parameter packs |
| `arrays-onone`, `-o`, `-osize`, `arrays-library`, `arrays-arm64e`, `arrays-macos14` | `StaticArrays.swift` | Arrays and objects that the compiler lays out in the image: complete ones, ones that code completes the first time, and their headers; one for macOS 14, where fewer of them are complete |
| `layouts-onone`, `-o`, `-osize`, `layouts-library`, `layouts-arm64e` | `TypeLayouts.swift` | Generic and resilient types whose metadata code completes with type layouts |
| `typenames-macos11`, `closures-macos11`, `-macos11-onone`, `-macos11-osize`, `-macos11-executable`, `keypaths-macos11`, `shapes-macos11`, `conformances-macos11`, `-macos11-onone`, `arrays-macos11`, `layouts-macos11` | the same sources, and `ClosuresMain.swift` | Built for macOS 11, for which the linker states pointers as rebase and bind opcodes and not as chained fixups; one is an executable, so that its base address is not 0 |
| `jumps-onone`, `-o`, `-osize`, `jumps-arm64e`, `jumps-macos11` | `Jumps.swift` | Switches that become tables of jumps, with entries of 1, 2 and 4 bytes: checked, clamped and neither, one behind a check that is wider than the table; and async functions, closures and methods, with coroutine accessors. The image for macOS 11 is built without the async part |
| `strings-onone`, `-o`, `-osize`, `strings-arm64e`, `strings-macos11` | `Strings.swift` | String literals in code and in constant data: returned, passed, chosen by a condition, interpolated, static, not ASCII, with a zero byte, of equal or tail-sharing text, of more than 4095 bytes; short literals and other strings beside them; and an address of a global, minus 32 with the top bit set, that is no literal |
| `synthetic-*` | `cases.py`, `pattern_cases.py`, `shape_cases.py`, `object_cases.py`, `pointer_cases.py` (assembled, no compiler) | Base images for the cases of `cases.json` |

`manifest.json` records each compiled image's source, flags, size, SHA-256 and toolchain.

## Answers

What the reader says about each record that the compiler wrote, for the kinds that the model
recognizes. The images are stripped; the truth comes from their unstripped twins.

- right: proven, with the compiler's start, end, kind, section and references;
- wrong: proven, but different in one of them, or not a record at all;
- unknown: reached, but not recognized;
- unreached: neither code nor a record that the model reads leads to it. Its bytes are in an
  unclaimed range. These are names that only an associated conformance or a witness table accessor uses.

Each cell holds these four numbers, in this order: right / wrong / unknown / unreached. An empty cell is a
kind that the compiler did not write in that setting.

| Kind | `-Onone` | `-O` | `-Osize` | `-O, arm64e` | `-O, library evolution` | `-O, macOS 14` | `macOS 11` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `typeNameReference` | 183 / 0 / 0 / 0 | 194 / 0 / 0 / 0 | 194 / 0 / 0 / 0 | 95 / 0 / 0 / 0 | 148 / 0 / 0 / 0 | 74 / 0 / 0 / 0 | 249 / 0 / 0 / 0 |
| `typeNameCell` | 183 / 0 / 0 / 0 | 194 / 0 / 0 / 0 | 194 / 0 / 0 / 0 | 95 / 0 / 0 / 0 | 148 / 0 / 0 / 0 | 74 / 0 / 0 / 0 | 249 / 0 / 0 / 0 |
| `captureDescriptor` | 44 / 0 / 0 / 0 | 38 / 0 / 0 / 0 | 38 / 0 / 0 / 0 | 35 / 0 / 0 / 0 | 1 / 0 / 0 / 0 |  | 116 / 0 / 0 / 0 |
| `boxMetadata` | 44 / 0 / 0 / 0 | 38 / 0 / 0 / 0 | 38 / 0 / 0 / 0 | 35 / 0 / 0 / 0 | 1 / 0 / 0 / 0 |  | 116 / 0 / 0 / 0 |
| `keyPathPattern` | 35 / 0 / 0 / 0 | 35 / 0 / 0 / 0 | 35 / 0 / 0 / 0 |  | 35 / 0 / 0 / 0 |  | 35 / 0 / 0 / 0 |
| `keyPathOnceToken` | 24 / 0 / 0 / 0 | 24 / 0 / 0 / 0 | 24 / 0 / 0 / 0 |  | 24 / 0 / 0 / 0 |  | 24 / 0 / 0 / 0 |
| `keyPathArgumentWitnesses` | 7 / 0 / 0 / 0 | 7 / 0 / 0 / 0 | 7 / 0 / 0 / 0 |  | 7 / 0 / 0 / 0 |  | 7 / 0 / 0 / 0 |
| `genericEnvironment` | 4 / 0 / 0 / 0 | 4 / 0 / 0 / 0 | 4 / 0 / 0 / 0 |  | 4 / 0 / 0 / 0 |  | 4 / 0 / 0 / 0 |
| `typeName` | 500 / 0 / 0 / 6 | 511 / 0 / 0 / 6 | 511 / 0 / 0 / 6 | 257 / 0 / 0 / 2 | 410 / 0 / 0 / 5 | 86 / 0 / 0 / 0 | 713 / 0 / 0 / 11 |
| `metadataSource` | 3 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 |  |  | 8 / 0 / 0 / 0 |
| `existentialShape` | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 |  | 2 / 0 / 0 / 0 |  | 2 / 0 / 0 / 0 |
| `nonUniqueExistentialShape` | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 |  | 21 / 0 / 0 / 0 |  | 17 / 0 / 2 / 0 |
| `existentialShapeCache` | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 |  | 21 / 0 / 0 / 0 |  | 17 / 0 / 0 / 2 |
| `objcProtocolReference` | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 |  | 3 / 0 / 0 / 0 |  |  |
| `conformanceDescriptor` | 73 / 0 / 0 / 0 | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 | 65 / 0 / 0 / 0 | 62 / 0 / 0 / 0 |  | 133 / 0 / 0 / 0 |
| `staticArray` |  |  |  |  |  | 41 / 0 / 0 / 0 | 44 / 0 / 0 / 0 |
| `staticArrayHeader` |  | 70 / 0 / 0 / 0 | 60 / 0 / 0 / 0 | 66 / 0 / 0 / 0 | 58 / 0 / 0 / 0 | 23 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| `staticObjectHeader` |  | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 |
| `typeLayout` | 10 / 0 / 0 / 0 | 10 / 0 / 0 / 0 | 10 / 0 / 0 / 0 | 8 / 0 / 0 / 0 | 10 / 0 / 0 / 0 |  | 9 / 0 / 0 / 0 |
| `jumpTable` | 5 / 0 / 0 / 0 | 6 / 0 / 3 / 0 | 7 / 0 / 6 / 0 | 9 / 0 / 0 / 0 |  |  | 6 / 0 / 3 / 0 |
| `asyncFunctionPointer` | 24 / 0 / 8 / 4 | 22 / 0 / 6 / 5 | 22 / 0 / 6 / 5 | 22 / 0 / 6 / 5 |  |  |  |

What the compiler put at the addresses that are reached but not recognized. "Inside" is an address behind
the start: of metadata for boxes and closure contexts, which code refers to 16 bytes in; of the pointer of
an async function, whose context size code loads; of the globals that `-Osize` merges and names by one
base; and of the name of an associated conformance, one byte in, because the witness table that points to it
sets bit 0. Most descriptors, witness tables and private data here are what a proven conformance refers to.
The type and protocol descriptors among them, and the witness tables, are placed by the `metadata` of the
unclaimed ranges.

| What stands there | `-Onone` | `-O` | `-Osize` | `-O, arm64e` | `-O, library evolution` | `-O, macOS 14` | `macOS 11` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| nominal type descriptor | 90 | 88 | 88 | 63 | 77 | 7 | 123 |
| type metadata | 55 | 51 | 51 | 34 | 40 | 6 | 88 |
| private data of a generic witness table | 49 | 49 | 49 | 43 | 41 | 0 | 87 |
| data of a linked library | 0 | 0 | 0 | 0 | 0 | 0 | 288 |
| protocol witness table | 31 | 30 | 30 | 28 | 28 | 0 | 59 |
| lazy protocol witness table | 50 | 28 | 28 | 22 | 21 | 0 | 55 |
| value witness table | 29 | 29 | 29 | 17 | 31 | 4 | 39 |
| protocol descriptor | 22 | 21 | 21 | 9 | 18 | 0 | 30 |
| global variable | 16 | 16 | 16 | 16 | 7 | 15 | 16 |
| vector literal | 0 | 16 | 18 | 12 | 14 | 7 | 22 |
| jump table | 0 | 3 | 72 | 0 | 0 | 0 | 3 |
| once token of a global variable | 16 | 9 | 4 | 9 | 6 | 15 | 16 |
| field offset | 13 | 13 | 13 | 6 | 11 | 2 | 15 |
| async function pointer | 14 | 12 | 7 | 12 | 0 | 0 | 27 |
| full type metadata | 51 | 0 | 0 | 0 | 0 | 0 | 19 |
| metaclass | 10 | 10 | 10 | 7 | 8 | 1 | 15 |
| full type metadata, inside | 4 | 6 | 6 | 5 | 6 | 0 | 10 |
| name of an associated conformance, inside | 3 | 3 | 3 | 2 | 3 | 0 | 5 |
| string literal | 3 | 3 | 3 | 2 | 3 | 0 | 5 |
| method descriptor | 3 | 3 | 3 | 0 | 4 | 0 | 3 |
| module descriptor | 2 | 2 | 2 | 2 | 2 | 0 | 4 |
| static array object, inside | 0 | 4 | 2 | 4 | 4 | 0 | 0 |
| coroutine function pointer, inside | 2 | 2 | 2 | 2 | 0 | 0 | 0 |
| Objective-C class | 1 | 1 | 1 | 1 | 1 | 0 | 2 |
| associated type descriptor | 1 | 1 | 1 | 0 | 1 | 0 | 1 |
| protocol requirements base | 1 | 1 | 1 | 0 | 1 | 0 | 1 |
| Objective-C protocol | 1 | 1 | 1 | 0 | 1 | 0 | 0 |
| asyncFunctionPointer, inside | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| coroutine allocator | 1 | 1 | 1 | 1 | 0 | 0 | 0 |
| merged globals, inside | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| opaque type descriptor | 1 | 1 | 1 | 0 | 0 | 0 | 1 |
| coroutine function pointer | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| nonUniqueExistentialShape | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| protocol witness table, inside | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| asyncFunctionPointer | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| merged globals | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| all | 472 | 404 | 473 | 297 | 328 | 57 | 937 |

## Regenerate

The images and the truth files need Xcode.

```bash
python3 build.py --output build              # every image, nothing committed changes
python3 build.py --output build --install    # also copy into images/ and replace manifest.json
python3 truth.py --build build               # truth/
```

The cases, the expected documents and the table above need no tool:

```bash
python3 cases.py                             # images/synthetic-* and cases.json
python3 expected.py                          # expected/, lines/ and digests.json
python3 expected.py --check                  # compare, change nothing
python3 ../../tests/swift_static_data_truth.py
```

## Truth files

`truth.py` takes every value from the compiler IR, the linker map, and `nm`, `dyld_info` and
`swift-demangle` on the unstripped twin. It decodes no record from image bytes, and it stops when the
IR and the map disagree about a place, a section or a size.

A `jumpTable` comes from the compiler's assembly: its entries, their width, its function, `checked` (a
compare and branch of the index before it) or `clamped` (a conditional select of the index), and `bound`,
what that allows. `count` is that of the assembly's table. The script compares the references to the
table, the anchor and every entry with the bytes of the linked twin, and the two function pointer kinds
with their bytes there.

| Key | Contents |
| --- | --- |
| `records` | Address, kind, size and references (offset and target) of each record; for a cell the reference that its lookup uses, for a capture descriptor its three counts, for a name its length |
| `symbols` | Every data symbol of the map: address, name, kind and section |
| `slots` | What the loader writes at each address that has a fixup: an address or an imported symbol |
| `gaps` | What the script could not account for. Empty for every image |
| `covers` | Which of `jumpTable`, `asyncFunctionPointer`, `coroutineFunctionPointer` and `stringLiteral` the file states. Without it, proven records of these, except the coroutine pointers, are not scored |
| `cstrings` | In the truth of the string images: every byte range of `__TEXT,__cstring`, and what it is: a literal, the empty string, another string, zero padding, or a string of a linked library |

A `stringLiteral` is a `.str` constant of the IR of more than 15 bytes, or of 1 to 15 bytes that a
`string_literal` of the SIL has: the address of its first byte, `size` without the terminating zero, `ascii`
(only when true), `section`, and `users`, the functions and data of the IR that
name it. In `__cstring` it is the only string of the linker map whose bytes in the linked twin are all of the
constant's. A literal that holds a zero byte stands in `__TEXT,__const` under its own name. `inSIL` says that a
`string_literal` instruction of the SIL has the same text. `notReachedBy` says why no use of the contract's §5.15
leads to a literal, where the IR says: `inConst`, `cStringOnly`, `staticStringOnly` or `chosen` (the address minus 32
is only one of several of a select or phi). The scorer counts the literals that are not reached by these, and the
rest as `other`.

A target is the address of the symbol that the IR names plus the IR's addend, so a flag in the low
bits of a word stays visible, or the name of an imported symbol.
