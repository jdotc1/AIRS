# Swift function map

[Contract](../SWIFT_FUNCTION_MAP_CONTRACT.md) · document `airs.swift-function-map` · model
`swift-function-map-v1` · app page **Functions & Calls**

## What it answers

`strip` removes the names of an image's own functions, but some tables that lead to them stay. The
document lists what those tables hold: type accessors and completion functions, class methods and
overrides, protocol defaults, witnesses, and the parts of async functions.

## Example

```sh
airs-entitlements swift-functions --input fixtures/swift-function-map/images/resilient-client.macho
```

The counts, and one method of the class `ResilientClient.Turbo`, shortened:

```json
"entries":{"total":173,"functions":173,"imported":0,"empty":0,"declined":0}

{"index":3,"kind":"method","instance":true,"async":true,
 "function":"0x18e4","asyncRecord":"0x7120","contextSize":64}
```

## How far to trust it

- An entry says that the image holds this function at this position of this table. It does not say
  that the function is ever reached, or that a given call goes through the table.
- One function can stand in several entries. That never means two declarations are the same.
- The image's own methods and requirements have a kind and a position, no name. A name appears only
  when an imported symbol carries it.
- A function that no entry holds may still be a method or a witness: declined tables are not read,
  and the contract names the tables this model does not know.
- In a witness table the function is normally the protocol witness that the compiler wrote, not the
  method of the source.
- The checks: every entry of the compiled fixtures is held against the compiler's own output, and a
  native and a Python reader must give the same bytes. The layouts of the three async lists are in no
  ABI header, so compiler output alone is their authority.

## What it declines, and how it says so

- An image that the [metadata reader](runtime-metadata.md) refuses is refused here in the same way.
- Every table is read or declined with a reason. Every entry holds a function of the image, an
  imported function (`symbol`), nothing, or `declined` with a reason. `declinedParts` counts the
  parts of tables that could not be read, and the counts add up.
- Exit 0: nothing was declined. Exit 2 with a document: something was, and one sentence on standard
  error counts the records, functions and parts. Exit 2 without output: the command failed.
