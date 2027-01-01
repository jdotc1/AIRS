# Swift metadata comparison

[Contract](../SWIFT_METADATA_COMPARISON_CONTRACT.md) · document `airs.swift-metadata-comparison` ·
model `swift-metadata-comparison-v1` · no app page

## What it answers

Which types, protocols, conformances, associated types and recorded layouts differ between two
builds, and where that cannot be told. It compares two
[runtime metadata](runtime-metadata.md) documents. Each side can be a Mach-O file, an app or a saved
document.

## Example

```sh
airs-entitlements swift-compare --before fixtures/swift-metadata-comparison/images/before.macho \
  --after fixtures/swift-metadata-comparison/images/after.macho
```

One row of the document, shortened:

```json
{"item":"type","key":["Atlas.Bounds"],"disposition":"changed",
 "changes":[{"facet":"fieldOrder","before":["north","south","east","west"],
             "after":["north","east","south","west"]}]}
```

The command exits 2 here and says on standard error: `Swift comparison is incomplete: 58 differences
found, and 2 entries could not be compared in full; the document gives the reasons.`

## How far to trust it

- A row has one of six dispositions: `changed`, `notCompared`, `added`, `removed`, `unobserved` or
  `ambiguous`.
- `added` and `removed` are said only when the other side's list is complete. Else the row says
  `unobserved`. A renamed type is one removed and one added; no pair is proposed.
- Equal means equal text, and needs both values to be complete. Two private types of one name, or two
  opaque results with the same parent and number, cannot be told apart by text.
- `changed` says nothing about why, about compatibility or about behaviour.
- Not compared: addresses, digests, flags words, raw bytes of mangled names, metadata accessors,
  witness tables, field offsets. Method names, bodies and default values are not in the metadata.
- An image records imported types (`__C.`) and layouts only where it needs them, so compare builds
  made with the same settings. Another optimization mode alone can add or remove such an entry.

## What it declines, and how it says so

- The comparison is refused, before any row, for a document that is too large, that is not in the
  canonical form or could not have been written by a metadata reader, or that has another model
  (`documentLimit`, `invalidDocument`, `modelMismatch`). Nothing is printed and the exit is 2.
- Exit 0: everything was compared and nothing differs. Exit 1: everything was compared and something
  differs. Exit 2 with a document: something could not be compared or a list is not complete.
