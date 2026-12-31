# Swift static data fixtures

Owned, compile-only sources and the images built from them, for
[the static data contract](../../docs/swift/SWIFT_STATIC_DATA_CONTRACT.md). The images are
inspected as data. Nothing here is loaded or executed.

| Images | Source | Purpose |
| --- | --- | --- |
| `typenames-onone`, `-o`, `-osize` | `TypeNames.swift` | Types that code looks up by name: concrete, generic, nested, tuples, functions, existentials, imported ones; functions that the optimizer merges or outlines |
| `closures-onone`, `-o`, `-osize`, `closures-arm64e` | `Closures.swift` | Closures and boxes that capture values, references, generic values with their metadata sources, and other closures |
| `keypaths-onone`, `-o`, `-osize`, `keypaths-library` | `KeyPaths.swift` | Key paths of every component kind; the last with library evolution |
| `synthetic-*` | `cases.py` (assembled, no compiler) | Base images for the cases of `cases.json` |

`manifest.json` records each compiled image's source, flags, size, SHA-256 and toolchain.

## Answers

What the reader says about each record that the compiler wrote, for the kinds that the model
recognizes. The images are stripped; the truth comes from their unstripped twins.

- right: proven, with the compiler's start, end, kind, section and references;
- wrong: proven, but different in one of them, or not a record at all;
- unknown: reached, but not recognized;
- unreached: neither code nor a record that the model reads leads to it. Its bytes are in an
  unclaimed range. Names that only the tables of the runtime metadata use are the main case.

| Image | Kind | Right | Wrong | Unknown | Unreached |
| --- | --- | ---: | ---: | ---: | ---: |
| `closures-arm64e` | `typeNameReference` | 7 | 0 | 0 | 0 |
| `closures-arm64e` | `typeNameCell` | 7 | 0 | 0 | 0 |
| `closures-arm64e` | `captureDescriptor` | 27 | 0 | 0 | 0 |
| `closures-arm64e` | `typeName` | 37 | 0 | 0 | 1 |
| `closures-arm64e` | `metadataSource` | 2 | 0 | 0 | 0 |
| `closures-o` | `typeNameReference` | 7 | 0 | 0 | 0 |
| `closures-o` | `typeNameCell` | 7 | 0 | 0 | 0 |
| `closures-o` | `captureDescriptor` | 27 | 0 | 0 | 0 |
| `closures-o` | `typeName` | 37 | 0 | 0 | 1 |
| `closures-o` | `metadataSource` | 2 | 0 | 0 | 0 |
| `closures-onone` | `typeNameReference` | 7 | 0 | 0 | 0 |
| `closures-onone` | `typeNameCell` | 7 | 0 | 0 | 0 |
| `closures-onone` | `captureDescriptor` | 28 | 0 | 0 | 0 |
| `closures-onone` | `typeName` | 35 | 0 | 0 | 1 |
| `closures-onone` | `metadataSource` | 2 | 0 | 0 | 0 |
| `closures-osize` | `typeNameReference` | 7 | 0 | 0 | 0 |
| `closures-osize` | `typeNameCell` | 7 | 0 | 0 | 0 |
| `closures-osize` | `captureDescriptor` | 27 | 0 | 0 | 0 |
| `closures-osize` | `typeName` | 37 | 0 | 0 | 1 |
| `closures-osize` | `metadataSource` | 2 | 0 | 0 | 0 |
| `keypaths-library` | `typeNameReference` | 32 | 0 | 0 | 0 |
| `keypaths-library` | `typeNameCell` | 32 | 0 | 0 | 0 |
| `keypaths-library` | `typeName` | 32 | 0 | 0 | 40 |
| `keypaths-o` | `typeNameReference` | 32 | 0 | 0 | 0 |
| `keypaths-o` | `typeNameCell` | 32 | 0 | 0 | 0 |
| `keypaths-o` | `typeName` | 32 | 0 | 0 | 40 |
| `keypaths-onone` | `typeNameReference` | 30 | 0 | 0 | 0 |
| `keypaths-onone` | `typeNameCell` | 30 | 0 | 0 | 0 |
| `keypaths-onone` | `typeName` | 30 | 0 | 0 | 38 |
| `keypaths-osize` | `typeNameReference` | 32 | 0 | 0 | 0 |
| `keypaths-osize` | `typeNameCell` | 32 | 0 | 0 | 0 |
| `keypaths-osize` | `typeName` | 32 | 0 | 0 | 40 |
| `typenames-o` | `typeNameReference` | 39 | 0 | 0 | 0 |
| `typenames-o` | `typeNameCell` | 39 | 0 | 0 | 0 |
| `typenames-o` | `captureDescriptor` | 2 | 0 | 0 | 0 |
| `typenames-o` | `typeName` | 40 | 0 | 0 | 14 |
| `typenames-onone` | `typeNameReference` | 55 | 0 | 0 | 0 |
| `typenames-onone` | `typeNameCell` | 55 | 0 | 0 | 0 |
| `typenames-onone` | `captureDescriptor` | 3 | 0 | 0 | 0 |
| `typenames-onone` | `typeName` | 57 | 0 | 0 | 14 |
| `typenames-osize` | `typeNameReference` | 42 | 0 | 0 | 0 |
| `typenames-osize` | `typeNameCell` | 42 | 0 | 0 | 0 |
| `typenames-osize` | `captureDescriptor` | 2 | 0 | 0 | 0 |
| `typenames-osize` | `typeName` | 43 | 0 | 0 | 14 |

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
python3 expected.py                          # expected/ and digests.json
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
