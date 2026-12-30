# The airs-entitlements command

`airs-entitlements` is built from the package in `native`. `airs-entitlements --help`
prints the usage of its comparison, batch, review, project, Swift metadata and Swift function
map commands.

## Swift metadata

`swift-metadata` reads what one ARM64 slice says about its own Swift types, protocols and
conformances, from a Mach-O file or from the principal executable of an app, and prints one
canonical `airs.swift-metadata` JSON document
([reader contract](swift/SWIFT_RUNTIME_METADATA_CONTRACT.md)). The file is opened read-only
and its bytes are treated as data: nothing is loaded or executed. `--arch arm64` or
`--arch arm64e` is needed only when the file has both. `--output` also writes the document
to a new file; an existing file, or a destination inside the selected app, is refused. Exit
status 0 means that nothing was declined. Status 2 means either that the document is
incomplete (it is still printed, gives the reasons, and one sentence on standard error
counts the declined records and names) or that the command failed, in which case standard
output is empty. A type that is absent from the document may still exist in the program.

```sh
airs-entitlements swift-metadata --input Example.app --arch arm64e --output example-swift-metadata.json
```

## Swift function map

`swift-functions` reads which functions the Swift tables of one ARM64 slice hold (type
accessors and completion functions, methods, overrides, protocol defaults, witnesses and the
parts of async functions) and prints one canonical `airs.swift-function-map` JSON document
([reader contract](swift/SWIFT_FUNCTION_MAP_CONTRACT.md)). It takes the arguments of
`swift-metadata`, reads the input the same way and refuses the same destinations. An entry says
that a table holds that function at that position; it says nothing about which call reaches it,
and a function that is not listed may still exist. Exit statuses are those described above; the
sentence on standard error counts the declined records, functions and parts.

```sh
airs-entitlements swift-functions --input Example.app --arch arm64e --output example-swift-functions.json
```
