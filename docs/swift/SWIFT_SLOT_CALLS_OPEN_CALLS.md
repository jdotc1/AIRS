# Swift slot calls: what the file alone does not say

The census below uses an optimized arm64 build of AIRS with its symbols stripped, of source that reports version 0.4.0
(image SHA-256 `9029b19595717b1547cd79bbf188b51153d4f94249b9b53ac57a2682012713f3`), read with `swift-slot-calls-v26`. Its counts describe this
image alone. The row kinds, reasons and assumptions are those of the
[slot call contract](SWIFT_SLOT_CALLS_CONTRACT.md). The tables are counted from the document by `scripts/swift_slot_calls_census.py`,
which fails when they do not add up to its counts; the last column and the open cases come from separate studies.
A further rule is built only when a measurement beforehand shows at least 50 rows that it proves with their convention.

## All states (65,763 sites)

| State | `proven` | `notSlot` | `unknown` | `function` | `indicated` | `convention` | `jumpTable` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Rows | 36,340 | 18,977 | 6,612 | 2,815 | 533 | 479 | 7 |

| `proven`, by convention | Rows | `proven`, by openness | Rows |
| --- | ---: | --- | ---: |
| with a `convention` | 35,663 | closed | 364 |
| `typeNotPassed` | 394 | `outsideImage` | 22,886 |
| `waysDiffer` | 283 | `baseUnknown` | 10,347 |
| | | `runtimeTable` | 2,546 |
| | | `waysDiffer` | 185 |
| | | `candidateUnknown` | 12 |

## Rows without an answer

These are `unknown` with no `likely`, or with a `likely` that is `unknown` too. A function can be in several groups.

| Group | What it means | Rows | Functions | Example | What would answer it |
| --- | --- | ---: | ---: | --- | --- |
| `untracked`, `noSibling` | The target is a word of memory or of the stack that is not followed, and `x20` does not hold the word beside it. | 522 | 198 | `0x100010014` | Not studied for this group; see *Untracked rows*. |
| `otherEntry` | The function can be entered at a place that its branches do not show, so none of its calls is read. | 442 | 54 | `0x100034c90` | In part: *Parked targets*, below. |
| `untypedTable`, table at a positive offset | The table pointer was read at a positive offset of something whose type is not known. | 151 | 52 | `0x100056830` | Not studied for this group; see *Table rows*. |
| `otherEntry`; `brIsTailCall` gives no answer | As `otherEntry`, and still so when `brIsTailCall` is assumed. | 133 | 62 | `0x10004005c` | In part: *Parked targets*, below. |
| `untypedTable`, slot load only | The row lists no load that gave the table pointer, and the image states no type for it. | 108 | 102 | `0x100033dbc` | Not studied for this group; see *Table rows*. 11 of them were `function` rows before v25. |
| `untracked`, `contextNotSet` | The target and `x20` were loaded side by side from memory where the function may keep unrelated values, and `x20` is also used otherwise. | 77 | 61 | `0x1000217b0` | `function` rows before v25. Most were right, but the image does not say which; see *Loaded pairs in kept memory*. |
| `noTable`, `contextNotSet` | The target and `x20` stand side by side, but `x20` is also used otherwise, so they are not read as a function value. | 74 | 70 | `0x10006d788` | Not studied. |
| `untypedTable`, table at a negative offset | The table pointer was read at a negative offset other than -8, and nothing states its type. | 65 | 10 | `0x100073584` | Not studied for this group; see *Table rows*. |
| `tableExtent` | A switch over all cases: the image says where its table of jumps starts, not where it ends. | 62 | 62 | `0x10002f748` | No rule built. Counted (v23): in 55 of 62 all entries lie before the next address that is referred to, which would be an assumption. A few have a bound check that could be proven (not counted). |
| `untypedTable`, through a record | An asynchronous call through a record of a table whose kind nothing states. | 47 | 42 | `0x10002b3ec` | Not studied. |
| `untypedTable`, table at 0 | The table pointer is the first word of a value, as in a class method call, and nothing states the type. | 41 | 38 | `0x1000d6ff8` | At most a statement of the offset, without targets; see *Class method calls*. |
| `untracked`, `targetUnknown` | Nothing is known of what the target register holds. | 38 | 16 | `0x10005ebe0` | Not studied for this group; see *Untracked rows*. |
| `untracked`, `noRule` | No rule says what a target of this kind can be. | 31 | 29 | `0x10002c5c8` | Not studied for this group; see *Untracked rows*. |
| `noTable`, `noRule`, record | The target is from no table, and no rule reads a value of its kind. | 29 | 29 | `0x10001a32c` | No rule studied. Estimate (v23): these are 29 async pointers that were passed in. |
| `noTable`, `notInternal` 5 | The target is an argument, and the function has no direct call, or one from code that cannot be followed. | 24 | 24 | `0x100078a44` | Not studied. |
| `noTable`, `notInternal` 1 | The target is an argument, and the function is declared or its address is taken, so not every caller can be seen. | 12 | 12 | `0x100009aa8` | Not studied. |
| `noTable`, `callerUnknown` | The target is an argument, and a caller passes something that is not known. | 7 | 6 | `0x1000f52dc` | Not studied. |
| `noTable`, `notInternal` 3 | The target is an argument, and a word of the data leads to the function, so not every caller can be seen. | 6 | 6 | `0x1000a6e94` | Not studied. |
| `noTable`, `noSibling` | The target is a loaded word or an argument of no table, and `x20` does not hold the word beside it. | 4 | 3 | `0x1004430bc` | Not studied. |
| `receiverNotProven` | The table is that of `x20`, and the function is not proven to get an object there. | 1 | 1 | `0x1006b37f4` | Not studied. |
| `untypedTable`, table at -8 | The table pointer is the word in front of something that is not proven to be metadata. | 1 | 1 | `0x10115bfa4` | Not studied. |
| All | | 1,875 | 761 | | |

## Rows with only a `likely`

Each says what one assumption would give (contract §8.1). No assumption is checked, and each can be false.

| Group | What it assumes | The `likely` says | Rows | Functions | Example | What would answer it |
| --- | --- | --- | ---: | ---: | --- | --- |
| `calleeKeepsFrame` | No function on the way of an earlier call writes the frame of its caller or replaces a saved register unseen. | 2,428 `proven`, 51 `convention`, 30 `function` | 2,509 | 394 | `0x1000027ec` | No cheap proof; see *Sums on a stack address*. |
| `contextKeepsTables` | A value table kept in the async context is changed only by stores of the function at known places. | 1,073 `proven` | 1,073 | 216 | `0x100025914` | A proof of it: not studied. |
| `storesKeepSpills` | As `calleeKeepsSpills`, and a store to an address not known to be in the frame writes no saved value table. | 731 `proven`, 1 `convention` | 732 | 93 | `0x10005e1f0` | A proof of it: not studied. |
| `calleeKeepsSpills` | As `calleeKeepsFrame`, and a call leaves every value table saved in the frame that it is not handed. | 300 `proven`, 1 `convention`, 1 `function` | 302 | 62 | `0x10000af74` | A proof of it: not studied. One of `calleeKeepsFrame` would give none of these rows (simulated, v23). |
| `brIsTailCall` | A jump taken after the function gave its frame back leaves the function. | 89 `proven`, 17 `function`, 14 `notSlot`, 1 `jumpTable` | 121 | 29 | `0x10005438c` | A proof of it: not studied. |
| All | | | 4,737 | 753 | | |

## Open cases, by name

The sizes here and in the last column above are not counted by the census script. Those marked v23 were taken on the model before this one.

- **Loaded pairs in kept memory.** Two words loaded side by side were read as a stored function value by v17 to v24. Out of the context of an async function that
  was wrong at 7 calls when two programs were compared with the compiler: unrelated values stand side by side there. Since v25 such a pair counts only when `x20` is set
  for that call alone, also in a function that can be the rest of a coroutine. This gives up 88 rows here. In the comparison it took 89 of 1,069 confirmed rows of
  an unstripped build of this app and 188 of 736 of the packages, among them 87 of 93 in async functions. What the words were stored as, by the part of the function that
  ran before, would tell the two apart: not studied.
- **Parked targets of async functions** (v23). An async function jumps to a target that it kept in its frame over an earlier call. Of 571 rows (558
  of this cause in 62 functions, and 13 jumps through a witness), a rule that is not built would give 15 proven and 192 likely (`contextKeepsTables`) and leave 364 open:
  counted by a separate script on the functions concerned only. How much else that rule would move is not measured.
- **Sums on a stack address** (v23). Nearly all rows of `calleeKeepsFrame` wait for functions that add a register to an address of their own
  frame and hand the sum to a call or store through it. In 1,303 functions the reach of such an address is lost at a call (counted). The
  amount is mostly a field offset that is read from metadata while the program runs, so the image does not show that the sum stays in its
  object. No few functions carry the rest: all that is open in the 200 that matter most would give 658 of 2,490 rows (simulated). An index that
  a bit field or a byte limits could be proven; those are not counted.
- **Stored properties.** An object, witness table or function value loaded from a stored property whose type the field records name: 2 rows would
  be proven (counted by a separate script; both are properties of an existential type whose holder is named by its field offset global), at
  most 19 (estimate), none from a property of class type.
- **Protocol witness calls.** The compiler names a protocol witness call at 36 `unknown` rows of an unstripped build of this app. 21 take the table from the metadata of a
  generic class and 9 from an existential kept in the async context. With the protocol named, 16 would be proven by cheap rules and 26 at best (simulated), so no rule is built.
- **Class method calls** with an unknown receiver: about 106 have a value from memory whose holder the image does not name (estimate).
- **Values from the async context.** 407 `untracked` and `untypedTable` rows take their value from it, and where that value came from was
  not traced: not studied.
- **Untracked rows** (v23, 702 rows, counted by a separate script, a few read by hand). The largest causes: 254 a context field loaded after a
  call lost `x22` (keeping `x22` would give only 5 of them a witness term; for 250 the function part never stores the slot); 98 a value witness
  of metadata that a call returned (a rule built since, expected to prove 58); 83 a frame slot lost at a call (at most 21 with a known source);
  51 a value that went through vector registers; 34 an address made by `ADD`; 34 inside a walked callee; 32 the resume pointer of an imported
  accessor (a rule built since).
- **Table rows** (v23, 658 `untypedTable` and `noTable` rows, estimates from 35 sites read). 223 a function value that was a parameter and was
  refused at the callers (a rule built since, at most 94 rows); 166 a value witness table of metadata from a call, lost in the frame (104) or
  in the context (62); 106 class methods with an unknown class; 52 a function pointer in an argument or field; 44 value witness tables not traced;
  29 an async pointer parameter.

## A separate compiler comparison on the v25 build

The [compiler comparison](HOW_FAR_TO_TRUST_IT.md) used a different SwiftPM release build of AIRS for arm64.
The compiler records belong to the linked program with symbols. The reader saw the stripped copy
(image SHA-256 `1945db06c722a9b0893064f957d9632b11b5c89157cbe433f7f36b5bf5487281`, 72,295 sites).
Of its 39,757 `proven` calls, 33,879 agreed in the original comparison. Here we examined only the 5,878
without a match, using the saved compiler output and the `swift-slot-calls-v25` document.

| Additional compiler key | Agree | Disagree |
| --- | ---: | ---: |
| Reproduced symbol and witness offset | 441 | 0 |
| Assembler-local name | 156 | 0 |

The first key needs the reproduced function at that address. The offset comes from the linked instructions,
independently of the reader. When the IR has a choice of slots, the load of the table at −8 must also be visible
in the block. A repeated symbol at another address does not establish a match there.

The second key removes just the `l_` prefix and requires one indirect branch. In the saved build we recovered
the local names from the IR of single-payload enum witnesses and the addresses they pass to the corresponding
runtime stubs. In a fresh comparison the object files supply the names. Both keys reject incomplete definitions,
unexplained indirect calls and conflicting dispatches. A base type is compared only when both sides name it.

In total, **34,476 agreed and 5,281 remain untied**. None of the matched rows disagreed. The untied rows
remain unconfirmed. These two keys change only the comparison. They do not change any reader answer.
