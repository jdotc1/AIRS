# The airs-entitlements command

`airs-entitlements` is built from the package in `native`. `airs-entitlements --help`
prints the usage of its comparison, batch, review, project and Swift commands.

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
reports how many section records were read and counts declined records and type names
separately) or that the command failed, in which case standard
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

## Swift static data

`swift-static-data` reads the records of one ARM64 slice that code and pointers reach by
address: type name references, cells and strings, capture descriptors, key path patterns,
static arrays and other static objects, jump tables, async function pointers, large string
literals, and the slots through which code refers to Objective-C selectors, classes and
protocols. It prints one canonical `airs.swift-static-data` JSON document
([reader contract](swift/SWIFT_STATIC_DATA_CONTRACT.md)), or with `--lines` the same content
as one JSON object on each line. Otherwise it takes the arguments of `swift-metadata`, reads
the input the same way and refuses the same destinations. A proven record says where it ends
and what it refers to; a reached address without a proven record is `unknown`, with a reason,
and an unclaimed range says only that no proven record covers it. Exit status 2 means that the
code was not read or the capture walk stopped early; unknown records do not count.

```sh
airs-entitlements swift-static-data --input Example.app --arch arm64e --lines --output example-swift-static-data.jsonl
```

## Swift dispatch slots

`swift-dispatch-slots` reads the tables of one ARM64 slice through which Swift code calls:
class metadata, witness tables and value witness tables. It prints one canonical
`airs.swift-dispatch-slots` JSON document
([reader contract](swift/SWIFT_DISPATCH_SLOTS_CONTRACT.md)), or with `--lines` the same content
as one JSON object on each line. Otherwise it takes the arguments of `swift-metadata`, reads
the input the same way and refuses the same destinations. A proven slot says what the file
holds at one offset of one table, not that a call uses it; a table or word that is not certain
is `unknown`, with a reason. Exit status 0 means that the document was written; unknown rows do
not count.

```sh
airs-entitlements swift-dispatch-slots --input Example.app --arch arm64e --lines --output example-swift-dispatch-slots.jsonl
```

## Swift calls through slots

`swift-slot-calls` lists the branches of one ARM64 slice that call through a register, and says
which table and slot the target comes from and which functions can stand there. It prints one
canonical `airs.swift-slot-calls` JSON document
([reader contract](swift/SWIFT_SLOT_CALLS_CONTRACT.md)), or with `--lines` the same content as
one JSON object on each line. Otherwise it takes the arguments of `swift-metadata`, reads the
input the same way and refuses the same destinations. A call is `proven` only with evidence for
the table; a call without an answer is `unknown`, with a reason
([what stays open](swift/SWIFT_SLOT_CALLS_OPEN_CALLS.md)). A set of targets is
complete only when the row says `closed`. Exit status 0 means that the document was written;
unknown rows do not count.

```sh
airs-entitlements swift-slot-calls --input Example.app --arch arm64e --lines --output example-swift-slot-calls.jsonl
```

## Swift calls through parameters

`swift-parameter-calls` lists the functions of one ARM64 slice that call a pointer which they are
handed in a register, and for each such register the calls through it, the direct calls of the
function and what each of them passes. It prints one canonical `airs.swift-parameter-calls` JSON
document ([reader contract](swift/SWIFT_PARAMETER_CALLS_CONTRACT.md)), or with `--lines` the same
content as one JSON object on each line. Otherwise it takes the arguments of `swift-metadata`,
reads the input the same way and refuses the same destinations. What arrives in a register is all
that can arrive only when its state is `closed`, or `closedButForImports` with the imported
symbols named; every other state has a reason. Exit status 0 means that the document was written;
open parameters do not count.

```sh
airs-entitlements swift-parameter-calls --input Example.app --arch arm64e --lines --output example-swift-parameter-calls.jsonl
```

## Swift protocol witness entries

`swift-witness-entries` reads one ARM64 image as data. For each conformance it
lists the stored ordinary or resilient entries, including data, imported targets
and adapting thunks. A callable entry retains its local address even if the reader
cannot establish a signature. When the signature is available, the reader reports
where the Swift convention places the incoming arguments.

`--declarations` optionally supplies assumptions for the selected slice. Use a
canonical declaration file bound to its SHA-256. Rows using it say `supplied`.
The default output is one `airs.swift-witness-entries` document. With `--lines`
the image header precedes the conformances and entries. The input and output
rules follow `swift-metadata`. Status 0 includes documents with unknown entries.
Status 2 reports an input, argument or output error. See the [worked example](swift/pages/witness-entries.md)
and [contract](swift/SWIFT_WITNESS_ENTRIES_CONTRACT.md).

```sh
airs-entitlements swift-witness-entries --input fixtures/swift-slot-calls/images/client-o.macho --declarations fixtures/swift-witness-entries/declarations/client-o.json --lines
```

## Swift function registers

`swift-function-registers` reports which registers each listed arm64 function preserves,
which incoming values it reads and whether it writes `x0`, `x1` and `d0` on every normal
return. Each register's last write has a width when all paths write it. A private save and
restore alone does not count as an input. Preservation includes `x19` through `x29` and
the low 64 bits of `v8` through `v15`. The report counts `byConvention` answers separately
when they depend on an imported callee. An `unknown` answer gives a reason and can still
list established facts. All answers are unknown on arm64e.

The command prints one canonical `airs.swift-function-registers` JSON document.
With `--lines` it writes an image header followed by one object per function.
The input and output rules are those of `swift-metadata`. Exit status 0 means a
document was written, even when some answers are unknown. Status 2 means the input,
arguments or output were refused or an I/O error occurred. See the
[worked example](swift/pages/function-registers.md) and
[reader contract](swift/SWIFT_FUNCTION_REGISTERS_CONTRACT.md).

```sh
airs-entitlements swift-function-registers --input Example.app --arch arm64 --lines --output example-swift-function-registers.jsonl
```

## Swift references

`swift-references` says for each Swift record of one ARM64 slice which bytes are references and to
what, which are values or zero until the program runs, and which are not read. It prints one
canonical `airs.swift-references` JSON document
([reader contract](swift/SWIFT_REFERENCES_CONTRACT.md)), takes the arguments of `swift-metadata`,
reads the input the same way and refuses the same destinations. A record that is not complete says
why. Exit status 0 means that the document was written; incomplete records do not count.

```sh
airs-entitlements swift-references --input Example.app --output example-swift-references.json
```

## SwiftUI view trees

`swift-view-trees` reads which types stand where in the static type of each SwiftUI `body` of one
ARM64 slice: the scenes of the app, the views of each body, their modifiers, and the branches of a
condition. From the code of those bodies it adds the actions of buttons and the content closures of
scenes where it can prove them. An action that has no function can state the stored property that it
is read from, and an action or closure can state where its result stands in the tree. It prints one canonical `airs.swift-view-trees` JSON document
([reader contract](swift/SWIFT_VIEW_TREES_CONTRACT.md)). It reads the input the way `swift-metadata`
does and refuses the same destinations; it has no `--lines`.

A row does not say what is on the screen or that code runs, and what the types and the code do not
say is an `unknown` row. It also lists literal strings that the code of the bodies passes to a few
calls, without saying which view shows them. Exit status 0 means that the document was written whole; 2 that a body was declined,
with the reason in the document, or that reading or writing failed.

```sh
airs-entitlements swift-view-trees --input Example.app --arch arm64e --output example-swift-view-trees.json
```

## Swift comparison

`swift-compare` compares what two builds record about their Swift types, protocols,
conformances, associated types and recorded layouts, and prints one canonical
`airs.swift-metadata-comparison` JSON document
([contract](swift/SWIFT_METADATA_COMPARISON_CONTRACT.md)). `--before` and `--after` each take a
Mach-O file, an app or a document that `swift-metadata` saved, so that a build can be compared
later without its binary. `--arch` chooses the slice of a binary that has both arm64 and arm64e.
`--output` works as above.

A row says that an entry was added, removed or changed, and what changed in it: fields and cases
by name, generic requirements, superclass, traits and so on. Addresses are not compared. An entry
that is missing on one side counts as added or removed only when that side's list was read in
full; else the row says `unobserved`. Bodies of functions, default values and method names are not
in the metadata, so a change to them alone gives no row. An image records imported types (their names
begin `__C.`) and layouts only where it needs them, so compare builds made with the same settings:
another optimization mode alone can add or remove such an entry.

Exit status 0 means that everything was compared and nothing differs, 1 that everything was
compared and something differs. Status 2 means that something could not be compared, or that a list
of one side is not complete (the document is still printed and says which, and one sentence on
standard error counts the differences that were found), or that the command failed, in which case
standard output is empty.

```sh
airs-entitlements swift-compare --before Example-1.app --after Example-2.app --output example-changes.json
```
