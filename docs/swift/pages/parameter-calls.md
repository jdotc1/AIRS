# Swift calls through parameters

[Contract](../SWIFT_PARAMETER_CALLS_CONTRACT.md) · document `airs.swift-parameter-calls` · model
`swift-parameter-calls-v1`, on `swift-slot-calls-v26` · app page none

## What it answers

For each function that calls a pointer which it is handed in `x0` to `x7`, and for each such
register: the calls through it, the direct calls of the function, what each of them passes, and
whether that is all that can arrive. A closure or function argument is the usual case. It builds on
[slot calls](slot-calls.md).

## Example

```sh
airs-entitlements swift-parameter-calls --input fixtures/swift-slot-calls/images/closures-o.macho --lines
```

The image is a compiled test fixture. Its first line counts 39 parameters: 16 `closed`, 20
`notInternal`, 3 `unknownCaller`; 15 of the 41 calls through them are complete. One parameter of one
function, shortened, without its `callers`:

```json
{"register":0,"state":"closed","complete":true,"contextRegister":1,
 "calls":[{"address":"0xfcc","form":"blr","complete":true,"targetCount":2},
          {"address":"0xfd0","form":"blr","complete":true,"targetCount":2}],
 "summary":{"functions":["0xef8","0xf1c"],"symbols":[]},
 "pairs":[{"kind":"function","address":"0xef8","from":"null","at":"0x1438"},
          {"kind":"function","address":"0xf1c","from":"null","at":"0x1438"}]}
```

## How far to trust it

- `complete` true: `summary` lacks no function that can arrive, as long as the proofs of the slot
  calls hold for the image. `closedButForImports` also names functions of other images (`symbols`).
- `complete` false: what is listed is a lower bound, and the indirect call has to stay.
- `pairs` says which pointer arrives with which context. A pair or a target can be one that no path
  passes. No signature follows from one member.
- On arm64e the word that arrives is a signed pointer: comparing it with a plain address never
  matches.
- On a build of AIRS's own app with symbols the compiler confirms 1,661 complete rows, 101 pairs of function and context and
  1,637 `internal` flags and contradicts none; 21, 11 and 18 of them could not be tied to it.

## What it declines, and how it says so

- A parameter that is not complete has a `state` and an `openReason`: `notInternal` (others may call
  the function, for one of the reasons the contract lists), `unknownCaller` (a caller passes a word
  that is not followed) or `overLimit`.
- A function that only itself, or a circle that nothing enters, calls is not internal.
- A function pointer kept in a field, a capture box, `self`, an async context or a global makes no
  parameter. `counts.notCovered` counts those calls, so every site is counted once.
- Limits: 64 parameters behind one row and 64 targets (`limit`), and 256 pairs or steps to find them
  (`pairsOverLimit`).
- An image that the slot calls reader refuses is refused.
- Exit 0: the document was written, open parameters included. Exit 2: refusal or failure.
