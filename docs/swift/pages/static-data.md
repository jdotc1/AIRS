# Swift static data

[Contract](../SWIFT_STATIC_DATA_CONTRACT.md) · document `airs.swift-static-data` · model
`swift-static-data-v13`, flow `swift-address-flow-v11` · app page **Constants & Text**

## What it answers

A Swift image holds small records that no section lists, and code reaches them by address: type name
references and their caches, strings, key path patterns, closure captures and boxes, existential
shapes, conformance descriptors, static arrays and objects, type layouts, jump tables and more. The
document says which it recognizes, where each ends and what it refers to.

## Example

```sh
airs-entitlements swift-static-data --input fixtures/swift-static-data/images/closures-o.macho --lines
```

Two of the record lines, shortened. The first is proven, the second is not:

```json
{"address":"0x3db0","end":"0x3db8","kind":"typeNameReference","state":"proven",
 "provenBy":["0x3f12"],"uses":[{"by":"formed","from":"0xc90","register":1}, …]}

{"address":"0x3d80","state":"unknown","reason":"notRecognized",
 "uses":[{"by":"accessed","from":"0xcac","register":8}, …]}
```

## How far to trust it

- `proven`: the bytes from `address` to `end` have the layout of this kind, and the image refers to
  them as the contract asks. The end is stated by the record or fixed by its kind. A jump table is the
  exception: what follows it confirms its end, and the contract (§5.12) says when that can be wrong.
- A use says that a value arrives on at least one path under the calling convention. It does not say
  that the code runs, or that no other value arrives.
- An unclaimed range says only that no proven record covers it.
- The flow assumes that a register subtracted from a stack address is a size and does not wrap.
- A `likely` rests on the assumption `calleeKeepsFrame`: a called function does not write its
  caller's frame or replace `x19` to `x28`, beyond what the reader sees. It is not checked and can be
  false. A `likely` is not counted as proven, and no other statement rests on it.
- The checks: every proven record of the compiled fixtures agrees with the linker map and the
  compiler's IR, and two readers give the same bytes.

## What it declines, and how it says so

- A reached address without a proven record is `unknown` with a reason, such as `notRecognized`,
  `overlap`, `lookupsDisagree` or `tableExtent`. It stays in the records and counts, with no end.
- An image that the metadata reader refuses is refused here in the same way.
- Exit 0: the document was written. Exit 2 with a document: the code was not read or the walk of
  captures stopped early. Unknown records alone do not give 2.
