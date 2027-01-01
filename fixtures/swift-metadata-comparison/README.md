# Swift metadata comparison fixtures

One module, `Atlas`, in two versions, and the images built from them, for
[the comparison contract](../../docs/swift/SWIFT_METADATA_COMPARISON_CONTRACT.md). The sources are
owned and compile-only. The images are inspected as data. Nothing here is loaded or executed.

| Image | Sources | Build | Purpose |
| --- | --- | --- | --- |
| `before` | `sources/before` | `-Onone` | The first version |
| `after` | `sources/after` | `-Onone` | The second version; its differences from the first are in `differences.json` |
| `before-o` | `sources/before` | `-O` | Check 6 of the contract: an optimized build of one source |
| `before-names-off` | `sources/before` | `-disable-reflection-names` | Check 6: no field names |
| `before-reflection-off` | `sources/before` | `-disable-reflection-metadata` | Check 6: no reflection metadata |

Every image is an arm64 dylib for macOS 27, built as one module and stripped. `manifest.json` records
the sources, flags, size, SHA-256 and toolchain of each. `documents/NAME.json` is the
`airs.swift-metadata` document that `scripts/swift_metadata_reference.py` makes of `images/NAME.macho`.

## The two versions

Each version has the same seven files. A comment in a file of `sources/after` marks each edit that the
file makes. `Steady.swift` is the same in both, and `Quiet.swift` holds edits that leave no trace in
the metadata. `Places.swift` and `Layers.swift` declare private types of the same names; each has a
function that uses them, without which an optimized build leaves them out.

## Expected differences

`differences.json` was written by hand from the sources, before any comparison was run. `rows` holds
the rows that section 7 of the contract calls for when `before` is compared with `after`: these and no
others. Each row has one key more, `because`, which names the edit in the source. `noRow` lists edits
that must give no row.

## Cases

- `cases.py`: makes the pairs of small documents for check 2 of the contract.
- `cases.json`: the cases that `cases.py` writes, one on each line, with the expected values.

`documents/before-v1.json` and `documents/after-v1.json` are the pair as the reader model
`swift-runtime-metadata-v1` wrote it. They are kept as they are, so that saved documents go on to compare.

## Expected documents

`expected/before-after.json` is the comparison of the two versions. `digests.json` has the outcome of
each case, as given and with its sides exchanged, and of each pair of the metadata documents here and in
`fixtures/swift-runtime-metadata`. `expected.py` writes both with the reference comparison; the tests of
the native and of the reference comparison check them. They tie the two to the same bytes. What a
comparison has to say is in `cases.json` and `differences.json`.

## Regenerate

```bash
python3 cases.py               # cases.json
python3 expected.py            # expected/ and digests.json
python3 expected.py --check    # exit 1 when one of them is not up to date
```

The images need Xcode.

```bash
python3 build.py --build-dir build                      # every image, nothing committed changes
python3 build.py --build-dir build --twice              # also fail unless two builds give the same bytes
python3 build.py --build-dir build --twice --install    # also replace images/, documents/ and manifest.json
```

`build.py` loads the build script of the function map fixtures, and through it that of the metadata
fixtures, for the steps the three share. It fails if stripping changed a section, if a local symbol
other than the placeholder of `strip` remains, or if a stripped image contains a local folder path.
`differences.json` is never generated; after an edit to the sources it is corrected by hand.
