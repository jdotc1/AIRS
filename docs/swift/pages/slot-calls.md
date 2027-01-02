# Swift calls through slots

[Contract](../SWIFT_SLOT_CALLS_CONTRACT.md) · document `airs.swift-slot-calls` · model
`swift-slot-calls-v26`, flow `swift-slot-flow-v14` · app page **Functions & Calls** (with **Read
Function Calls**)

## What it answers

For each branch through a register: which kind of table the target comes from, at which offset, and
which functions can stand there. It builds on [dispatch slots](dispatch-slots.md).

## Example

```sh
airs-entitlements swift-slot-calls --input fixtures/swift-slot-calls/images/callers-o.macho --lines
```

The first line counts 67 sites: 39 `proven`, 7 `function`, 2 `indicated`, 4 `notSlot`, 15
`unknown`. Two of the rows, shortened:

```json
{"address":"0x10000155c","state":"proven","table":"class","offset":112,
 "basis":"passedObject","closed":true,"targets":["0x100000ea0"]}

{"address":"0x100000e64","state":"unknown","reason":"untypedTable"}
```

## How far to trust it

- Every site has one row. `proven`: the target was loaded from a table of that kind at that offset.
  It does not say that the site is reached.
- `signed`, on each branch that authenticates: the key, and the modifier as a `constant` and whether an
  `address` is part of it. Where the constant is `null`, `constantReason` says why: `untracked` (nothing
  is said of it), `differs` (paths disagree) or `otherEntry` (the function has another entry).
- `closed` true: `targets` holds every function the site can reach inside the image, as long as the
  program changes no table, isa or signed pointer at run time. Without it the list can be incomplete,
  unless the row says `complete` and also names functions of other images (`symbols`).
- `convention`: how a value witness call is made is proven, its target is open. `function`: a call of
  a function value. `indicated`: it looks like a table call; this is no proof and has no targets.
  `notSlot` and `jumpTable`: the branch does not call through a table.
- A proof rests on the Swift calling convention and on what compilers write. The contract's §10 lists
  these; hand-written or computed entries into functions are not covered.
- A `likely` beside a row is no proof. It says what one unchecked assumption would give:
  - `calleeKeepsFrame`: a called function does not write its caller's frame or replace `x19` to
    `x28`, beyond what the reader already sees.
  - `calleeKeepsSpills`: that, and a call leaves a table saved in the frame as it is, unless the
    call is handed it.
  - `storesKeepSpills`: that, and a store through an unknown address does not write such a table.
  - `brIsTailCall`: a `BR` after the function gave its frame back leaves the function.
  - `contextKeepsTables`: a table saved in an async context is changed only by the parts of that
    function.
- The checks compare rows of the compiled fixtures with the compiler's SIL and IR. A wrong proven
  row fails the tests.
- In the [v25 comparison](../HOW_FAR_TO_TRUST_IT.md#airss-own-app) on the stripped copy of
  AIRS's SwiftPM release build, 34,476 of 39,757 `proven` rows agreed with the compiler.
  No matched row disagreed. The remaining 5,281 had no match. The comparison did not cover v26.
- A `function` row with `contextAlsoRead` true rests on the two words standing side by side in memory, as a
  stored function value does: this is no proof. Models v17 to v24 also gave such rows in the context of
  async functions, where a few were wrong; v25 does not.

## What it declines, and how it says so

- `unknown` rows have a `reason`. On AIRS's own stripped app that is one call in ten;
  [what stays open](../SWIFT_SLOT_CALLS_OPEN_CALLS.md) lists them by reason.
- Devirtualized and inlined calls have no site. `objc_msgSend` is not a slot.
- An image that the metadata, function map, dispatch slot or static data readers refuse is refused.
- Exit 0: the document was written, unknown rows included. Exit 2: refusal or failure.
