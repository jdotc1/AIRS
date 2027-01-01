# Swift dispatch slots

[Contract](../SWIFT_DISPATCH_SLOTS_CONTRACT.md) · document `airs.swift-dispatch-slots` · model
`swift-dispatch-slots-v4` · no app page of its own

## What it answers

Swift code calls methods, protocol requirements and basic value operations through tables: class
metadata, witness tables and value witness tables. The document finds these tables and says what
stands in every word of them.

## Example

```sh
airs-entitlements swift-dispatch-slots --input fixtures/swift-dispatch-slots/images/classes-o.macho --lines
```

The first line has the counts, here 214 proven slots in class tables and 12 in tables that the
runtime builds. Two of the other lines, shortened:

```json
{"row":"slot","state":"proven","table":"0x3ed0","tableKind":"runtimeClass",
 "offset":96,"role":"getter","content":"function","function":"0x1a60"}

{"row":"type","kind":"struct","address":"0x3fb4","reason":"generic"}
```

## How far to trust it

- `proven` means: in the file, at this offset of this table, stands this content. It does not say
  that a call uses the table or that the slot is ever used.
- `provisional` means the runtime completes or copies the table before use: the row says what the
  file holds, not what the running table holds.
- Tables of the kinds `runtimeClass` and `runtimeWitness` are built by the runtime. Their rows come
  from the descriptor.
- A slot is identified by its table and offset, never by its function: the linker merges equal
  functions, and dead methods lead to a runtime error function.
- One row alone does not give every function that a call can reach. The contract (§1) lists the
  further conditions.
- The checks: every proven slot and table extent in the compiled fixtures must agree with the
  compiler's IR and the linker map, and two readers must give the same bytes.
- Not read: tables with no descriptor that leads to them (specialized witness tables among them),
  conformance tables, foreign class metadata and default overrides.

## What it declines, and how it says so

- A table or word that is not certain is `unknown`, with a reason, and stays counted.
- `unread` of a proven table names slots that the running table has and that have no row. `sections`
  counts records that the metadata reader declined.
- An image that the metadata or function map reader refuses is refused here in the same way.
- Exit 0: the document was written; unknown rows do not change that. Exit 2: refusal or failure,
  nothing on standard output.
