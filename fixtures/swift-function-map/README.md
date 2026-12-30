# Swift function map fixtures

Owned, compile-only sources and the images built from them, for
[the function map contract](../../docs/swift/SWIFT_FUNCTION_MAP_CONTRACT.md). The images are
inspected as data. Nothing here is loaded or executed.

| Image | Source | Purpose |
| --- | --- | --- |
| `tables` | `Tables.swift`, `-Onone` | Method and override tables of three class levels and of generic classes, types with a completion function (one of a foreign class), every kind of protocol requirement, plain, inherited, generic, conditional, derived and retroactive conformances |
| `tables-o` | `Tables.swift`, `-O` whole module | The same declarations, optimized: empty words and functions that share an address |
| `tables-arm64e` | `Tables.swift`, arm64e | Signed pointer slots |
| `resilient` | `Resilient.swift`, library evolution | Open classes, protocols with default implementations, a conformance inside the module |
| `resilient-client` | `ResilientClient.swift` | Overrides of imported methods, a generic class with a resilient superclass, resilient witnesses of imported requirements |
| `linked` | `LinkA.swift` with library evolution and `LinkB.swift` without, one image | Overrides and resilient witnesses that lead to local methods and requirements, through pointer slots |
| `coroutines` | `Coroutines.swift`, `CoroutineAccessors`, library evolution | Callee-allocated coroutines as methods, overrides, requirements, defaults and witnesses |
| `coroutines-client` | `CoroutinesClient.swift`, the same flags | The same across a module boundary: overrides and resilient witnesses of imported coroutines |
| `concurrency` | `Concurrency.swift`, `-O` | Async functions of many shapes, for the three lists of async parts |
| `synthetic-*` | `cases.py` (assembled, no compiler) | Base images for the cases of `cases.json` |

The truth files also cover the 16 Swift images of the
[metadata fixtures](../swift-runtime-metadata/README.md), from their own build.

`manifest.json` records each compiled image's sources, flags, size, SHA-256 and toolchain. It does
not list the synthetic images.

## Regenerate

The images and the truth files need Xcode.

```bash
python3 build.py --output build              # every image, nothing committed changes
python3 build.py --output build --install    # also copy into images/ and replace manifest.json
python3 ../swift-runtime-metadata/build.py --output build-metadata
python3 truth.py --build build --older build-metadata --output truth
```

`build.py` loads the build script of the metadata fixtures for the steps the two share. It fails if
stripping changed a section, if a local symbol other than the placeholder of `strip` remains, or if
a stripped image contains a local folder path. Module interfaces and object files stay in the output
folder. Two builds into different folders give the same bytes.

The cases and the expected documents need no tool:

```bash
python3 cases.py               # images/synthetic-* and cases.json
python3 expected.py            # expected/ and digests.json
python3 expected.py --check    # compare, change nothing
```

## Truth files

`truth.py` takes every value from the compiler IR and from `nm`, `otool`, `dyld_info`, `lipo` and
`swift-demangle` on the linked twin. It decodes no table from image bytes. It finds methods,
overrides and requirements by the types that the IR gives the members of a descriptor, and it stops
when the sections, the symbols of method descriptors or the fixups of the witness tables disagree
with the IR. A symbol is written without the one leading underscore that Mach-O adds.

Each file has sorted keys and one record per line.

| Key | Contents |
| --- | --- |
| `image` | Architecture, file type, UUID, image base, platform and versions, size and SHA-256 of the stripped copy, and whether there are chained fixups |
| `sections` | The record sections and the sections of async parts, with their record counts |
| `types` | For each descriptor: symbol, official text, address, name, `accessor` and `completion` by symbol, `methodTableOffset`, `methods` (address, flags word, function) and `overrides` (class and method, each `direct` or through a pointer `slot`, and function) |
| `protocols` | Each requirement in order: address, flags word, and the symbol of its default implementation where it is a function |
| `conformances` | Names of type and protocol, the witness table with the symbol in each slot, and each resilient witness (requirement, function, and whether the contract lists it) |
| `asyncEntries`, `asyncReturns`, `asyncContinuations` | Address of each element and the symbol it refers to |
| `symbols` | Every function and record symbol mentioned, with its address, or null for an imported one |
| `records` | For each async or coroutine record: its function and context size |
| `gaps` | What is not in the lists or has no second witness, with counts |

A null symbol in a table means that the word or slot is zero.

In `gaps`, `genericTypesWhoseMetadataPatternIsNotListed` and
`defaultOverrideTableEntriesNotListed` count tables that the contract does not read.
`methodAndRequirementDescriptorsWithoutASymbol` counts entries whose place rests on the IR alone,
and `namesThatDifferFromTheDemangler` names taken from the IR's chain of contexts (types local to a
function).

## Comparison

`tests/swift_function_map_truth.py` turns a truth file into the document that the contract calls for
and lists where a document differs:

```bash
python3 tests/swift_function_map_truth.py DOCUMENT.json NAME
```

It needs no Xcode. Its docstring says what it cannot check, and `ALLOWED` in it lists the `declined`
values that each image may hold, with their causes: callee-allocated coroutines in the two
`coroutines` images, and in `kinds-no-chained` the requirements that stand behind pointer slots.

## What the compiled images do not contain

No compiled image has a function object with `symbol`, an entry in a `declined` list, unrecognized
method flags, a target that is not code or a stub. A witness table for a protocol of another image
does not occur, because the compiler writes resilient witnesses for every such conformance here.
The cases cover these.

## Cases

`cases.py` assembles four small images with the image builder of the metadata fixtures and writes
them and `cases.json`. Each case names one of these images, cuts it or fills it with zero bytes to
`length` when there is one, writes bytes at file offsets (some cases write none), and gives either
the refusal or what the document must then hold at JSON pointers, where `null` means that nothing is
there. The values are worked out from the contract by hand, and the script uses no reader. A few
cases of `synthetic-limits` need a reader to build a document of up to 2,000,000 items.

## Expected documents and digests

`expected/NAME.json` is the document that `scripts/swift_function_map_reference.py` gives for each
compiled image of this folder. `digests.json` holds the SHA-256 of the document, or the refusal code:

| Key | Contents |
| --- | --- |
| `images` | Every image of this folder, and every image of the metadata fixtures as `metadata/NAME` |
| `cases` | Every case of `cases.json` |
| `changed` | Copies with one changed 4-byte word whose function map differs in more than the image's digest: image, file offset, bytes, outcome. There are 40 for each compiled image of this folder and 10 for each compiled Swift image of the metadata fixtures, and the changed words include those of the tables that the map is read from |

They tie the native reader and the reference reader to each other byte for byte. They do not say
that a value is right: `truth/` and the cases do. The documents of the metadata reader for the same
cases belong to the [metadata fixtures](../swift-runtime-metadata/README.md) and are not repeated
here. `expected.py` uses the functions of the script of the same name there.
