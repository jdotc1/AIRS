# Swift runtime metadata

[Contract](../SWIFT_RUNTIME_METADATA_CONTRACT.md) · document `airs.swift-metadata` · model
`swift-runtime-metadata-v2`, pointer model `swift-metadata-pointer-v1` · app page **Types**

## What it answers

A Swift binary describes its own types so that the runtime can use them, and `strip` keeps that
description. The document lists the types, protocols, conformances, associated types and built-in
layouts that one ARM64 slice records, with fields, cases and generic requirements.

## Example

```sh
airs-entitlements swift-metadata --input fixtures/swift-view-trees/images/views-o.macho
```

The document is one line of JSON. It holds 11 types and 11 conformances, and
`"typeReferences":{"read":40,"total":40}`. One type, formatted and shortened:

```json
{"address":"0x1000048c0","kind":"struct","name":"Views.Cond","module":"Views",
 "fieldMetadata":"read",
 "fields":[{"mutable":true,"name":"flag","type":{"mangled":"Sb","text":"Swift.Bool"}}]}
```

## How far to trust it

- Every record is read, or declined with a reason, and the counts of each section add up. The word
  "proven" is not used here.
- Names of the local symbol table are never evidence: a stripped and an unstripped build give the
  same result, apart from the size and digest of the file.
- Layouts follow the headers of Swift 6.4.4, confirmed against compiler output for the programs in
  `fixtures/swift-runtime-metadata`. Those are the assumption: code of another compiler or version is
  not covered by that check.
- A native reader and a Python reader, which share no code, must give the same bytes.
- Metadata does not name functions. A type that is absent may still exist in the program.

## What it declines, and how it says so

- A whole image is refused with one cause: too large, not a 64-bit Mach-O, not ARM64, another file
  type than executable, library or bundle, malformed commands or segments, encrypted, or a limit on
  the size of the document or on work. The command prints nothing on standard output, one sentence on
  standard error and exits 2.
- A part of a record that cannot be read is named in that record's `declined` list. Each section
  counts its declined records by reason (`declined`, `declinedAt`). The rest stays readable.
- For example, an associated type can have a readable entry name and a type whose expanded
  text exceeds 262,144 UTF-8 bytes. The record is still read. Only the type reference has
  `declined: "textLimit"`. The command reports section records read separately from
  declined records and type names. A comparison can keep other differences even if it
  [cannot compare that type](metadata-comparison.md).
- A flag, kind or operator that the contract does not name is declined or listed as unrecognized.
- Exit 0: nothing was declined. Exit 2 with a document: something was declined or not recognized,
  and one sentence on standard error says what.
