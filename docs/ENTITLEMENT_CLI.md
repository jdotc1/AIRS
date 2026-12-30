# The airs-entitlements command

`airs-entitlements` is built from the package in `native`. `airs-entitlements --help`
prints the usage of its comparison, batch, review, project and Swift metadata commands.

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
