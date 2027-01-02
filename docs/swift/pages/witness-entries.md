# Swift protocol witness entries

[Contract](../SWIFT_WITNESS_ENTRIES_CONTRACT.md) · document `airs.swift-witness-entries` ·
model `swift-witness-entries-v1` · app page none

## What it answers

For each conformance, which entries are stored? For a callable entry, which requirement
does it implement, where is the witness and which registers carry the incoming arguments?
A stored witness can be a thunk. The reader keeps its entry address. It does not follow
branches inside the thunk or claim that a caller reaches it.

## A resilient requirement

```sh
airs-entitlements swift-witness-entries --input fixtures/swift-slot-calls/images/client-o.macho --lines
```

In the [optimized client](../../../fixtures/swift-slot-calls/sources/Client.swift),
`Hexagon` implements the drawing library's `Shape` protocol. The conformance at
`0x4f90` includes a pair at `0x4fa4`. The first word refers to the imported
`area()` requirement. The second word at `0x4fa8` names the local witness at
`0x124c`. The imported descriptor symbol gives the signature, so the entry can list
the incoming registers. The library owns the descriptor that supplies the index.
The image alone yields `state: unknown` with `reason: requirementIndex`.

Use the declarations from the [owned library and client](../../../fixtures/swift-witness-entries/README.md)
to supply that fact. The declaration file applies only to this slice.

```sh
airs-entitlements swift-witness-entries --input fixtures/swift-slot-calls/images/client-o.macho --declarations fixtures/swift-witness-entries/declarations/client-o.json
```

The corresponding entry in the document is now complete under the supplied declaration.

```json
{
  "basis": "supplied",
  "conformance": "0x4f90",
  "content": "function",
  "declarationSymbol": "$s9Protocols5ShapeP4areaSiyFTq",
  "from": "0x4fa4",
  "function": "0x124c",
  "incoming": {"metadata":"x0","parameters":[],"self":"x20","witnessTable":"x1"},
  "index": 0,
  "kind": "method",
  "signature": {"effects":"sync","parameters":[],"receiver":"instance","result":"Int"},
  "state": "complete",
  "table": "0x4f90",
  "tableKind": "runtimeWitness",
  "witnessWord": "0x4fa8"
}
```

## Where the signature matters

The client's `Echo` conformance at `0x4e08` implements three instance methods of
`Plugin`. The first two have the same requirement flags. Only their declarations
distinguish a regular argument from a synchronous error parameter.

| Requirement | Witness | Ordinary parameter | Self | Metadata | Witness table | Other |
| --- | --- | --- | --- | --- | --- | --- |
| `run(_:)` | `0xfd0` | x0 | x20 | x1 | x2 | none |
| `stop() throws` | `0xfd4` | none | x20 | x0 | x1 | error in x21 |
| `sync(_:) async throws` | `0xfe8` | x0 | x20 | x1 | x2 | async context in x22 |

For the last method the word holds an async descriptor at `0x4e18`. The reader
keeps that address as well as the witness address. Three other entries in this
image point to `0xe48`. Their different conformances and indices remain separate.

## Limits

A declaration document is an explicit assumption. The slice identity binds it
to the bytes the user selected. It does not prove the declarations. An incompatible
declaration leaves the row unknown. A deleted setter keeps the imported target
and has no local function or register placement. A base table and a reference
to an associated type are data. Unknown rows retain independently established facts.
The [fixture notes](../../../fixtures/swift-witness-entries/README.md) give coverage
with and without declarations and distinguish named from unnamed LLVM parameters.
