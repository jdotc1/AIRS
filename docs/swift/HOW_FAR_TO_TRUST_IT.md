# How far to trust `swift-slot-calls`

`swift-slot-calls` reads a stripped Mach-O and says where each indirect call goes. Its answers were compared with what
the Swift compiler says about the same code. **Agreement on these programs is evidence, not proof.** Other code, other
compiler versions and other build options can give a wrong row.

## What was compared, and how

Two sets of release builds: AIRS's own app, and library images of RevenueCat 5.98.0, GRDB 7.11.1, SwiftSoup 2.14.3,
RxSwift 6.10.2, Nuke 13.2.0, swift-collections 1.7.8 and swift-async-algorithms 1.1.7. The package images were built
with Swift 6.4.4 for macOS 27: all for arm64 with `-O`, RevenueCat and GRDB also for arm64e, and RevenueCat also with
`-Osize`. Both sets were read with model `swift-slot-calls-v25`.

All numbers on this page are those of `v25`. `v26` adds to each authenticated call how it is signed, and counts
functions that only call each other as not internal. On AIRS's own app, stripped, its document differs from that of
`v25` in the model name only. The comparison itself was not repeated with `v26`, on the app or on the packages.

The reader saw only the stripped copy of a program. The compiler's answer for each indirect branch came from the IR and
SIL of the same modules, without looking at the reader's rows. A branch was tied to a call of the compiler by compiling
again with a line number of its own for each call (or for each kind of dispatch), counted only where the code came out
the same as in the program; or else by exact file, line and column.

- **Agree:** the compiler says the same. **Wrong:** the row states something that the compiler contradicts.
- **Not tied:** the compiler's answer could not be matched to the branch, for example because calls were merged. Such a
  row is neither confirmed nor refuted.

| row | what agreement covers |
|---|---|
| `proven`, `convention`, `indicated` | table, offset and `async`; the base type where both name one; each listed target of a class or protocol row names the method |
| `function` | the compiler calls a function value there, as a C or a Swift call as the row says |
| `notSlot` | the compiler has no method or witness dispatch there |
| `likely` | the same checks on the answer given under an assumption |

## AIRS's own app

The reader saw the stripped copy of an arm64 SwiftPM release build with 72,295 call sites. The
initial comparison matched 33,879 of its 39,757 `proven` rows. Of the remaining 5,878, a
[second comparison](SWIFT_SLOT_CALLS_OPEN_CALLS.md#a-separate-compiler-comparison-on-the-v25-build)
matched 441 by reproduced symbol and witness offset and 156 by assembler-local name. The table
includes those 597 matches. The second comparison used the saved v25 document and compiler
output and covered only the unmatched `proven` rows of this build.

| row | agree | wrong | not tied |
|---|---:|---:|---:|
| `proven` | 34,476 | 0 | 5,281 |
| `convention` | 551 | 0 | 95 |
| `indicated` | 131 | 0 | 457 |
| `function` | 1,327 | 0 | 1,804 |
| `notSlot` | 20,972 | 0 | 48 |
| `likely` | 4,441 | 0 | 613 |

## Open-source packages

| row | agree | wrong | not tied |
|---|---:|---:|---:|
| `proven` | 31,531 | 0 | 1,526 |
| `convention` | 1,791 | 0 | 144 |
| `indicated` | 1,578 | 0 | 217 |
| `function` | 1,086 | 0 | 2,125 |
| `notSlot` | 17,724 | 0 | 142 |
| `likely` | 3,019 | 0 | 319 |

- Two of the agreeing `proven` rows name a subclass of the compiler's class: the object was made just before the call,
  and the row states its exact type. The script lists such rows (`narrowerExact`).
- The targets of 26 closed class and protocol rows could also be compared with the module's vtables and witness tables.
  22 list every implementation. Four (two places in one function, in both GRDB builds) list fewer; the callers of that
  function, read in one build, show that this is right.

## A corrected fault

Models `swift-slot-calls-v17` to `v24` had seven wrong rows here, all `function` rows that paired two unrelated words
out of an async function's context; `v25` gives no such row, at the cost of confirmed `function` rows: 89 in the app and
188 in the packages. The file does not tell a stored function in an async context from unrelated words: of 93 such pairs that
the compiler confirms in the packages, `v25` keeps 6.

## What was not compared

- The target lists of closed `function` rows.
- The role and source of `convention` rows.
- Which words a `function` row names, and where it says the context comes from.
- Coroutine resumes, and the reason that a `notSlot` row gives.
- Targets where the compiler's answer has none, such as those of value witness calls.
- `exact`, jump tables and rows without an answer.

## How to repeat it

It needs Xcode and a release build of `airs-entitlements` (`TOOL`). The programs that are compared are never loaded
or run. For the packages, put their sources in one folder (`SOURCES`), each under its package name:

```sh
cd fixtures/swift-slot-calls
python3 -I -B package_images.py SOURCES --output IMAGES
python3 -I -B package_images.py SOURCES --output IMAGES --variant arm64e-O --package RevenueCat GRDB
python3 -I -B package_images.py SOURCES --output IMAGES --variant arm64-Osize --package RevenueCat
python3 -I -B truth_at_scale.py images --images IMAGES --reader TOOL --work WORK
```

For a SwiftPM program, keep the output of `swift build -c release -v` and run the `emit`, `twin` and `compare` steps
given at the top of `truth_at_scale.py`.
