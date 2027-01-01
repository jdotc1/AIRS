# Swift calls through parameters: reader contract

The [slot call contract](SWIFT_SLOT_CALLS_CONTRACT.md), called P here, says of each indirect branch which functions it
can reach. This contract says the same of a pointer that a function was handed: for each function and each of its
parameters, where the function calls it, who calls the function, what each of them passes, which context goes with it,
and whether that is all. It covers arm64 and arm64e.

- Document kind `airs.swift-parameter-calls`, schema 1, model `swift-parameter-calls-v1`, command `swift-parameter-calls`.
- It rests on `swift-slot-calls-v24` with its flow `swift-slot-flow-v14`, and through P on the models that P names.
  The image, its refusals, limits, pointers and the form of a document are those of P. **Sites**, **terms**, **marks**,
  **other entries**, **internal**, what is **passed**, **results** and the rows of P are used as P states them and are not
  repeated here. This model changes none of them, and P's document is what it was.
- Two readers implement it without sharing code. For any input, both give the same document bytes or the same refusal code, unless one of them refuses with `workLimit`.

## 1. What a row means

1. A **parameter** is a pair of a function `f` and a register `q` of `x0` to `x7`: the word that `q` held at the start
   of `f`, which `f` calls, or hands on to a function that does (§2). It says nothing about the type or the source name.
2. `calls` are sites of `f` whose target is that word. It does not say that they are reached, or that the list holds
   every place where the word can end up being called: `f` can also store it, or pass it where this model does not
   follow.
3. `callers` are the direct calls of `f` that the image holds. With `internal` true they are all the ways into `f`, as
   far as P §5.2 and §10 cover them. With `internal` false there can be others, and the parameter says `moreCallers`.
4. `pairs` says which pointer arrives with which context. `summary` holds the pointers alone. Either can hold a member
   that no path passes. Nobody may infer a signature from one member.
5. **`complete`.** With `complete` true the summary lacks no target, and a consumer may replace the indirect call by a
   choice among the targets, passing the registers as the call passes them. **With `complete` false the indirect call
   has to stay**, whatever is listed: a list that is not complete is a lower bound and no more. The targets are plain
   names of functions. On arm64e the word that a parameter holds is a **signed** pointer, so a comparison of it with a
   plain address never matches: a consumer has to sign the address or strip the word as the call authenticates it (the
   call says `authenticated`; this document states no key or modifier). A weak import that is missing at run time
   arrives as null, and `summary.null` does not say so.

## 2. Parameters

A function is **read** when it has no other entry (P §3). A **direct call** of `f` is a `B`, `BL` or conditional branch in
a code word that leads to the start of `f`, as in condition 5 of P §5.2. A `BL` of `f` to itself is one, and so is a `B`.

- **A call through `(f, q)`** is a site of a read function `f` whose target term `v` is `arg(q)`, `q` one of `x0` to `x7`,
  whatever its mark: authentication does not change which function arrives.
- **Handed on.** `(f, q)` is handed on to `(h, r)` at a direct call `c` of `h` that stands in the read function `f` when
  `(h, r)` is a parameter and one of the values of `c` for `r` (§3) is `parameter` `q`.
- The **parameters** are the least set of pairs that have a call through them or are handed on to a parameter.

A saved word is covered where the flow of P follows it; handing it to an indirect call, an import or an unread function
makes no parameter.

## 3. What a caller passes

The values of a direct call `c` for a register `r`. A call in no function passes `unknown`, `noFunction`, and one in a
function that is not read `unknown`, `otherEntry`. Else the term `t` of `r` is taken in the state before the branch, in
the flow of the function that holds it and never in that of a walk (as in P §5.2):

| `t` | Value |
| --- | --- |
| `address(a)`, `a` the start of a function of F that is no stub and no data word | `function` `a` |
| `import(s)`, `s` fixed (P §5.3) | `import` `s`, as `symbol` writes it |
| `zero` | `null` |
| `arg(q)`, `q` one of `x0` to `x7` | `parameter` `q`, of the function that holds the call |
| `returned(p, i)` whose `Set` (P §5.4) is `functions(F)` | `function` `a`, for each `a` of `F` |
| `either(f, n, a, b)` | the values of `a` and those of `b` |
| any other | `unknown`, with the first reason below that applies |

A term that is, or is built on, a joined load (P §3) counts as nothing known, here and in §4 and §6; a `word` is a term
and is not nothing known. `null` is a value here. P §5.2 holds it for nothing known, so a row of P can be open where
this model is complete.

| `reason` | When |
| --- | --- |
| `authenticated` | `t` has a mark or is built on a term that has one |
| `notTracked` | nothing is known of `r`, also not way by way (below) |
| `context` | a root (§6) of `t` is `arg(x20)` or `arg(x22)`, also through several loads: a context, a capture box or `self` |
| `stackArgument` | `t` is a `stackArg` |
| `loaded` | `t` is a `load` or a `word`, or is built on one; `isa`, `half`, `offset` and `code` terms are not loads by themselves |
| `result` | `t` is a `returned` |
| `address` | `t` is an address that is not the start of such a function |
| `other` | any other |

The `unknown` of a call in no function or in one that is not read has no `context`.

**Way by way.** Paths that bring different words to one call leave nothing known in a register. A **reading** of a
direct call is for the register of a target, alone or with that of a context. When nothing is known of one of them in
the state before the branch, the call is read once more as P §5.5 reads a row, with the block of the call in the place
of that of the site: the place, the chain, the ways, the ways behind a way, their limits and the cases in which nothing
is found are those of §5.5. The state of each way gives the values, and with a second register the contexts (§4), by the
table above. When the first place is refused, the call gives what the state before the branch gives, `unknown`
`notTracked` for a target of which nothing is known. A way that knows nothing of a register of the reading is looked at
from further back: first every way that lacks the target, until no such way can be replaced, then every way that lacks
the context. This goes in rounds: the ways that lack it when a round starts are taken in the order of the `ways` of P
§5.5 (the address of the last word of the way, then its `then`), and each is replaced by the ways behind it. **A way
whose place further back is refused, or whose replacement would make more than 16 ways, stays as it is**, and lacks only
what it lacked: `unknown` `notTracked` for a target, `from` `unknown` for a context. So the targets of a reading do not
depend on its second register. The call gives what all ways give, each once. P §5.5 counts its work by itself and keeps
a row when that runs out; that limit is not used here: this work is the document's, and a document over its limit is
refused. A value that a way states stands also when another way states `unknown`. This changes no row of P.

## 4. Pointer and context

P §5.4 states a pair `arguments`: `x20` takes the register behind the one that holds the target. A call through `(f, q)`
whose row in P has that pair has `contextRegister` `q + 1`, when `q` is under 7. The **context registers** of a
parameter `(f, q)` are the least set with: those of the calls through it; and `x`m, `m` of 0 to 7, when a direct call
`c` gives, in a reading for `r` and `n` of a callee `(h, r)` that has the context register `n`, the value `parameter`
`q` together with the context `argument` `m`: way by way and arm by arm, so the value and the register come from one
path. A thunk can so hold the context in any register. With one element the parameter has it as `contextRegister`. With
more, the pairing of the parameter is not one register: it has `contextAmbiguous`, no `pairs`, and the values passed to
it have no `context`.

**The order.** The solution is found in this order, and each step is a least solution over the steps before it, so there
is one result: (1) the parameters, reading each direct call for the target alone; (2) the context registers; (3) the
values of each direct call of each parameter, read for `q` and `contextRegister`, or for `q` alone without one; (4) the
summaries and states (§5); (5) the pairs. Every triple of step 5 is a reading of its own for its two registers, and every
step of the contexts below for its one register, way by way like any other.

**One value, one context.** For a parameter with `contextRegister` `n`, each value that a direct call passes has the
context that goes with it: where the caller had the word in `x`n from. `from` is `null` (`zero`), `new`, `loaded`,
`ownContext` or `argument` (with `register` when the term is an `arg`), as `contextFrom` of P §5.4 says them, `unpaired`,
or `unknown` (any other term, and nothing known). The two registers are read on the same way into the call:

- way by way (§3), each way gives its own value and context;
- when both terms are selects of one word of flags with one condition, value and context are taken arm by arm;
- when one term is a select and the other is not, each arm goes with the one other word;
- when both are selects in any other way, which arm goes with which is not known: each value has `from` `unpaired`, and
  **no product of the two is ever stated**.

**Pairs that arrive.** `pairs` of `(f, q)` is found by a walk over triples of a function, the register of the target and
that of the context, beginning with `(f, q, n)`, `n` the `contextRegister`. For each direct call `c` of the triple's
function, for each value that `c` passes in the two registers:

| Target | Context | Gives |
| --- | --- | --- |
| `function`, `import`, `null` | not an `argument` with `register` | the pair, with `at` `c` |
| `function`, `import`, `null` | `argument` `m` | the target with each context that arrives in `m` of the function that holds `c` |
| `parameter` `q'` | `argument` `m` | what the walk gives for (that function, `q'`, `m`) |
| `parameter` `q'` | any other | each function, symbol and null that arrives in `q'` of that function (its summary) with this context, `at` `c` |
| `unknown` | any | nothing: `unknownAt` says where (§5) |

The contexts of a **step**, a function `h` and a register `m`, are what each direct call `c` of `h` has for `m`, with
`at` `c`, and for `argument` `m'` those of the step of the function that holds `c` and `m'`. A call that is in no
function or in one that is not read has `unknown`, with `at` `c`. The contexts of a step hold `unknown` without `at`
when `h` is not internal; a step that, with all that it reaches, has none has that one alone. So a pair is a pointer and
a context that one chain of calls brings together. What one call passes is never mixed with what another passes.

## 5. Internal, state and completeness

A function has `internal` as P §5.2 states it. With false it has `condition`, the lowest condition that fails, and `at`,
the place of that failure as the `refusal` of P §5.4 gives it for `notInternal`: left out where that has none.

**The walk.** For a parameter `p`, let `R` be `p` and every parameter that a `parameter` value of a caller of a member
of `R` names. A member is visited once, so the walk ends, on a circle of functions that hand a word on to each other as
on any other: the circle adds nothing of its own and holds what enters it at any of its members. Nothing of a row is
stated before the walk has ended, and no value of a walk that is under way is a fact about a member. `summary.functions`
and `summary.symbols` are the `function` and `import` values of the callers of all members of `R`, ascending and each
once; `summary.null` is true when one of them is `null`.

**Limits of a row.** When `R` has more than 64 members, or the summary more than 64 targets (functions and symbols),
there is no result: the row has `limit` true, empty lists in `summary`, no `pairs` and no `unknownAt`, and is not
complete. **Limits of the pairs.** When the walk of §4 from `(f, q, n)` reaches more than 256 triples and steps, counted
together and each once, or `pairs` would have more than 256 elements, the row has `pairsOverLimit` true and no `pairs`.
Its summary, state and `complete` are what they are. So a parameter with `complete` true and a `contextRegister` or
`contextAmbiguous` that has no `pairs` says which of the two it is. A row over the limit of `R` or of targets has no
such walk and no `pairsOverLimit`. Every limit is a count of a set, so both readers meet it at the same rows. A reader
may work out what arrives once for each set of parameters, triples or steps that reach one another and share it with all
that reach that set; the bytes do not depend on this. The walks count as work.

`state` is the first that applies, and `complete` is true for the last two states and for no other:

| `state` | When | `complete` |
| --- | --- | --- |
| `notInternal` | `f` is not internal: who else calls it is not known | false |
| `overLimit` | the row is over a limit: what arrives was not worked out to the end | false |
| `unknownCaller` | a member of `R` has a caller with an `unknown` value, or is a parameter of a function that is not internal; or no caller of a member of `R` passes a value that is not a `parameter` | false |
| `closedButForImports` | `summary.symbols` is not empty | true: the list is whole, and some of its code is in other images |
| `closed` | every value that arrives is a function of the image or null | true |

**`openReason`**, the one reason of a row that is not complete. With `notInternal` it is that of the condition of `f`.
With `overLimit` it is `limit`. With `unknownCaller` each function of a member of `R` that is not internal counts under
the line of its **lowest** failing condition alone, and `openReason` is the first line of this table that holds of any
member:

| `openReason` | When |
| --- | --- |
| `addressTaken` | a function fails condition 1 or 3 of P §5.2: its address is declared, stored or computed |
| `exported` | condition 2: it has a name in the export trie, or is the entry point |
| `entriesNotListed` | condition 2 otherwise: the trie or a load command leaves the ways in open |
| `pointersNotRead` | condition 4 |
| `callerNotRead` | condition 5: a branch to it is in no function or in one that is not read |
| `noCaller` | condition 5: nothing branches to it |
| `unknownCaller` | a caller passes `unknown` with another reason than those of the next line |
| `notFollowed` | a caller passes `unknown` with `loaded`, `context`, `stackArgument` or `result`: the pointer comes from where this model does not follow it |
| `noSource` | none of these: no value that is not a `parameter`, as for a circle that nothing enters |
| `limit` | a limit of a row |

`unknownAt` lists, ascending, the direct
calls of `f` that pass `unknown`, or a `parameter` from which the same walk reaches an `unknown` value or a function that is not
internal; it is left out when there is none.

## 6. Every site is counted

Each site of P is in exactly one place: a call through a parameter, a kind of `notCovered`, or a kind of `elsewhere`.
The **roots** of a term are its innermost terms: a term that holds no other is its own root; an `either`, nested or not,
has the roots of all its arms; and a term built on another (`plus`, `load`, `code` and the like) has the roots of that
term. The first line that applies counts:

| Site | Counted as |
| --- | --- |
| its row in P is `proven`, `convention` or `indicated` | `elsewhere.table` |
| its row is `notSlot` or `jumpTable` | `elsewhere.notPointer` |
| its function is not read | `notCovered.otherEntry` |
| `v` is `arg(q)`, `q` of `x0` to `x7` | a call through `(f, q)` |
| `v` is an `either`, or built on one, and has a root `arg` or `stackArg` | `notCovered.select` |
| `v` is a `stackArg` | `notCovered.stackArgument` |
| a root of `v` is `arg(x20)` | `notCovered.captureBox`: a capture box or `self`, which the words do not tell apart |
| a root of `v` is `arg(x22)` | `notCovered.asyncContext` |
| `v` is built on an `arg(q)` or a `stackArg` | `notCovered.field`: a field of what was received |
| nothing is known of `v`, or a root of it is a `word` | `notCovered.lost`; a word out of a global is such a one |
| any other | `elsewhere.notReceived`: a constant or a result |

## 7. Observed at a call

A call through a parameter can have `observed`, what the words around it do with registers of the Swift convention. It is
no signature and has no types. `basis` says what it rests on; version 1 has `proven` only, and states nothing that P does
not state:

| Key | Rests on |
| --- | --- |
| `x20` `pair` | the row has `context` `x20` with a `pair` (P §5.4) |
| `x20` `targets` | a context row (P §5.4): some function that can arrive reads `x20`. `from` is its `contextFrom` |
| `errorCleared`, `errorTested` | P §7: `x21` holds zero at the call, or is tested behind it. It does not say that the callee throws |

`observed` is left out when it would hold `basis` alone. Argument registers and results are not stated.

## 8. Document

```
document   kind! schemaVersion! model! slotCallModel! flowModel! slotModel! metadataModel! functionModel! image! counts! functions!
function   address! internal! condition at parameters!
parameter  register! state! complete! openReason limit pairsOverLimit summary! pairs calls! handedOn! callers! contextRegister contextAmbiguous moreCallers unknownAt
summary    functions! symbols! null
pair       kind! address symbol from! at
call       address! form! targetCount! complete! openReason contextRegister authenticated observed
observed   basis! x20 from errorCleared errorTested
handedOn   at! function! register!
caller     at! function form! passes!
passes     kind! address symbol register reason context
context    from! register
counts     sites! outsideFunctions! calls! callsComplete! callsOpen! notCovered! elsewhere! functions! internal! parameters! state! callers! passes!
```

| Key | Value |
| --- | --- |
| `functions` | one object for each function with a parameter, ascending by `address` |
| `parameters` | ascending by `register`, a number from 0 to 7 |
| `calls` | the calls through the parameter, ascending by `address`; `form` as P names it |
| `handedOn` | ascending by `at`, then by `function`, then by `register`, each once; `function` and `register` are those of the parameter that is reached |
| `callers` | one object for each direct call of the function, ascending by `at`, the same calls in each of its parameters; `function` is the one that holds the branch, left out when none does |
| `form` of a caller | `bl`, `b` or `conditional` |
| `targetCount`, `complete`, `openReason` of a call | those of its parameter; the count is that of the targets in the summary |
| `authenticated` of a call | true when the word handed in is a signed pointer: the `form` authenticates, or `v` has a mark; else left out |
| `pairs` | of a parameter with `contextRegister` that is over neither limit, each once; ascending by `kind` (`function`, `import`, `null`), `address` or `symbol`, `from` in the order `null`, `new`, `loaded`, `ownContext`, `argument`, `unpaired`, `unknown`, then `at`, none first |
| `passes` | each value with its context once; ascending by `kind` in the order `function`, `import`, `null`, `parameter`, `unknown`; then by `address`, `symbol`, `register` or `reason`; then by `from`, in the order of `pairs`, and `register` |
| `context` of `passes` | of every value for a parameter with `contextRegister` but the two of §3, and of no other |
| `address`, `symbol`, `register`, `reason` of `passes` | of `function`, `import`, `parameter`, `unknown` |
| `summary.null`, `limit`, `pairsOverLimit`, `contextAmbiguous`, `moreCallers` | true, else left out; `moreCallers` is of `notInternal` |
| `counts.sites`, `counts.outsideFunctions` | as P counts them |
| `counts.calls` | the number of calls in all parameters |
| `counts.callsComplete`, `counts.callsOpen` | the calls with `complete` true; and from each `openReason` that occurs to its number of the other calls |
| `counts.notCovered`, `counts.elsewhere`, `counts.state` | objects from each kind or state that occurs to its number |
| `counts.functions`, `counts.internal`, `counts.parameters`, `counts.callers` | the functions listed, those with `internal` true, their parameters, and the caller objects of all parameters |
| `counts.passes` | from each `kind` that occurs to the number of values in all caller objects |

`image` and addresses are as P writes them. With `pointers` declined in `image`, no function is internal (condition 4).
Lines are as in the [slot contract](SWIFT_DISPATCH_SLOTS_CONTRACT.md) §7, with `row` `image` and `function`. Limits are
those of M §3.1, an item being an element of any list; a document over a limit is refused, never cut. Finding `R` and
reading calls way by way count as work. The limits of a row and of its pairs (§5) end no document.

## 9. Checks

1. **Cases.** `fixtures/swift-parameter-calls/cases.py` writes an image and states by hand each case's whole document.
2. **Two readers** give the same bytes for the cases and for the committed slot call images that `cases.py` names.
3. **Accounting.** In every document `sites` = `calls` + the sum of `notCovered` + the sum of `elsewhere`, and
   `parameters` = the sum of `state`, `calls` = `callsComplete` + the sum of `callsOpen`. `sites` and `outsideFunctions`
   are those of P's document of the same image.
4. **Against P.** For each call through `(f, q)` that is complete and whose row in P is closed, the two lists of targets
   are the same, unless this model read a call of the walk way by way.
5. **Toolchain truth.** For function values, SIL of the whole module gives for each direct `apply` of a function what
   each argument is: a `function_ref`, directly or behind `thin_to_thick_function`, `partial_apply` or a conversion;
   `nil`; a parameter; the result of a direct `apply`, followed to the returns; or not settled. A row with `complete`
   true whose summary lacks a function that the compiler passes is wrong, and so is a pair whose function it does not
   pass, unless `from` says `unpaired` or `unknown`, and `internal` true for a function that the compiler enters in
   another way. `truth.py` beside `cases.py` checks this; which context goes with which function it does not check.

## 10. What the reader does not claim

- Nothing that P §10 excludes: a function entered by a computed address, run into from the function before it, or found
  through the unwind sections has callers that are not listed, whatever `internal` says.
- What §6 counts as not covered is not followed: a function whose pointer the compiler kept there has no parameter for it.
- Functions that the linker folded into one are one function here. A caller that is listed is not said to run, and a
  complete list says what can arrive, not what each call site reaches.
- The contexts of `pairs` are described by where a caller had them: two `loaded` ones can be one object or two.
