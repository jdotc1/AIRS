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
| `typenames-macos11`, `closures-macos11`, `-macos11-onone`, `-macos11-osize`, `-macos11-executable`, `keypaths-macos11`, `shapes-macos11`, `conformances-macos11`, `-macos11-onone` | the same sources, and `ClosuresMain.swift` | Built for macOS 11, for which the linker states pointers as rebase and bind opcodes and not as chained fixups; one is an executable, so that its base address is not 0 |
| `synthetic-*` | `cases.py`, `pattern_cases.py`, `shape_cases.py`, `pointer_cases.py` (assembled, no compiler) | Base images for the cases of `cases.json` |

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

| Kind | `-Onone` | `-O` | `-Osize` | `-O, arm64e` | `-O, library evolution` | `macOS 11` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `typeNameReference` | 116 / 0 / 0 / 0 | 114 / 0 / 0 / 0 | 117 / 0 / 0 / 0 | 15 / 0 / 0 / 0 | 68 / 0 / 0 / 0 | 144 / 0 / 0 / 0 |
| `typeNameCell` | 116 / 0 / 0 / 0 | 114 / 0 / 0 / 0 | 117 / 0 / 0 / 0 | 15 / 0 / 0 / 0 | 68 / 0 / 0 / 0 | 144 / 0 / 0 / 0 |
| `captureDescriptor` | 32 / 0 / 0 / 0 | 30 / 0 / 0 / 0 | 30 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 1 / 0 / 0 / 0 | 116 / 0 / 0 / 0 |
| `boxMetadata` | 32 / 0 / 0 / 0 | 30 / 0 / 0 / 0 | 30 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 1 / 0 / 0 / 0 | 116 / 0 / 0 / 0 |
| `keyPathPattern` | 35 / 0 / 0 / 0 | 35 / 0 / 0 / 0 | 35 / 0 / 0 / 0 |  | 35 / 0 / 0 / 0 | 35 / 0 / 0 / 0 |
| `keyPathOnceToken` | 24 / 0 / 0 / 0 | 24 / 0 / 0 / 0 | 24 / 0 / 0 / 0 |  | 24 / 0 / 0 / 0 | 24 / 0 / 0 / 0 |
| `keyPathArgumentWitnesses` | 7 / 0 / 0 / 0 | 7 / 0 / 0 / 0 | 7 / 0 / 0 / 0 |  | 7 / 0 / 0 / 0 | 7 / 0 / 0 / 0 |
| `genericEnvironment` | 4 / 0 / 0 / 0 | 4 / 0 / 0 / 0 | 4 / 0 / 0 / 0 |  | 4 / 0 / 0 / 0 | 4 / 0 / 0 / 0 |
| `typeName` | 368 / 0 / 0 / 6 | 369 / 0 / 0 / 6 | 372 / 0 / 0 / 6 | 115 / 0 / 0 / 2 | 278 / 0 / 0 / 5 | 552 / 0 / 0 / 11 |
| `metadataSource` | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 |  | 8 / 0 / 0 / 0 |
| `existentialShape` | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 |  | 2 / 0 / 0 / 0 | 2 / 0 / 0 / 0 |
| `nonUniqueExistentialShape` | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 |  | 21 / 0 / 0 / 0 | 17 / 0 / 2 / 0 |
| `existentialShapeCache` | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 | 21 / 0 / 0 / 0 |  | 21 / 0 / 0 / 0 | 17 / 0 / 0 / 2 |
| `objcProtocolReference` | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 |  | 3 / 0 / 0 / 0 |  |
| `conformanceDescriptor` | 66 / 0 / 0 / 0 | 65 / 0 / 0 / 0 | 65 / 0 / 0 / 0 | 58 / 0 / 0 / 0 | 60 / 0 / 0 / 0 | 128 / 0 / 0 / 0 |

What the compiler put at the addresses that are reached but not recognized. "Inside" is an address behind
the start: of metadata for boxes and closure contexts, which code refers to 16 bytes in; of the pointer of
an async function, whose context size code loads; of the globals that `-Osize` merges and names by one
base; and of the name of an associated conformance, one byte in, because the witness table that points to it
sets bit 0. Most descriptors, witness tables and private data here are what a proven conformance refers to.
The type and protocol descriptors among them, and the witness tables, are placed by the `metadata` of the
unclaimed ranges.

| What stands there | `-Onone` | `-O` | `-Osize` | `-O, arm64e` | `-O, library evolution` | `macOS 11` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| nominal type descriptor | 57 | 56 | 56 | 31 | 49 | 94 |
| private data of a generic witness table | 43 | 43 | 43 | 37 | 39 | 82 |
| type metadata | 37 | 34 | 34 | 17 | 27 | 73 |
| data of a linked library | 0 | 0 | 0 | 0 | 0 | 216 |
| protocol witness table | 30 | 29 | 29 | 27 | 28 | 59 |
| lazy protocol witness table | 42 | 25 | 25 | 19 | 20 | 53 |
| async function pointer | 21 | 13 | 13 | 13 | 0 | 66 |
| protocol descriptor | 21 | 20 | 20 | 8 | 18 | 30 |
| value witness table | 18 | 18 | 18 | 6 | 20 | 28 |
| async function pointer, inside | 9 | 9 | 9 | 9 | 0 | 38 |
| full type metadata | 33 | 0 | 0 | 0 | 0 | 19 |
| metaclass | 7 | 7 | 7 | 4 | 6 | 13 |
| field offset | 8 | 8 | 8 | 1 | 7 | 11 |
| vector literal | 0 | 8 | 10 | 4 | 4 | 14 |
| full type metadata, inside | 4 | 6 | 6 | 5 | 6 | 10 |
| jump table | 0 | 0 | 22 | 0 | 0 | 0 |
| name of an associated conformance, inside | 3 | 3 | 3 | 2 | 3 | 5 |
| string literal | 3 | 3 | 3 | 2 | 3 | 5 |
| method descriptor | 3 | 3 | 3 | 0 | 4 | 3 |
| module descriptor | 2 | 2 | 2 | 2 | 2 | 4 |
| static array object | 0 | 5 | 5 | 1 | 0 | 0 |
| layout string | 2 | 2 | 2 | 0 | 1 | 1 |
| Objective-C class | 1 | 1 | 1 | 1 | 1 | 2 |
| static object, inside | 0 | 0 | 0 | 0 | 0 | 7 |
| associated type descriptor | 1 | 1 | 1 | 0 | 1 | 1 |
| protocol requirements base | 1 | 1 | 1 | 0 | 1 | 1 |
| Objective-C protocol | 1 | 1 | 1 | 0 | 1 | 0 |
| opaque type descriptor | 1 | 1 | 1 | 0 | 0 | 1 |
| nonUniqueExistentialShape | 0 | 0 | 0 | 0 | 0 | 2 |
| protocol witness table, inside | 1 | 0 | 0 | 0 | 0 | 1 |
| static array object, inside | 0 | 0 | 2 | 0 | 0 | 0 |
| all | 349 | 299 | 325 | 189 | 241 | 839 |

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

| Key | Contents |
| --- | --- |
| `records` | Address, kind, size and references (offset and target) of each record; for a cell the reference that its lookup uses, for a capture descriptor its three counts, for a name its length |
| `symbols` | Every data symbol of the map: address, name, kind and section |
| `slots` | What the loader writes at each address that has a fixup: an address or an imported symbol |
| `gaps` | What the script could not account for. Empty for every image |

A target is the address of the symbol that the IR names plus the IR's addend, so a flag in the low
bits of a word stays visible, or the name of an imported symbol.
