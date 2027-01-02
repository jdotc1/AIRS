# Slot call fixtures

Owned Swift images and compiler truth for a reader of the calls that go through
a Swift dispatch slot. The images are never loaded or run.

    python3 -B build.py --output ../../native/.build --install
    python3 -B truth.py --build ../../native/.build

The images are built in `BUILD/comparison-fixtures/slot-calls`.

| Source | What it holds |
| --- | --- |
| `Classes.swift` | class methods in a chain of three, an internal chain, generic classes, property getter, setter and modify, initializers and factories, async and throwing methods, exact and unknown receivers |
| `Receivers.swift` | methods of a class that call each other, in a hierarchy that no other image can name and in an open one, a class method, and a switch that allocates one of six subclasses before one call |
| `Protocols.swift` | calls through existential, opaque and generic arguments, class-bound and inherited protocols, associated types, a conditional conformance, async and throwing requirements, an internal protocol |
| `DrawingProtocols.swift` | a drawing library with library evolution, inherited requirements, conditional conformances, associated types and calls through generic parameters and existentials (`drawing-o`, `drawing-arm64e`) |
| `Client.swift` | a client of the drawing library with local protocols, captured and forwarded values, and calls across suspensions and the module boundary (`client-o`, `client-onone`) |
| `Values.swift` | value witness calls of unspecialized generic code: copy, destroy, assign, take, enum tags |
| `Functions.swift` | closures, function values and C function pointers, which go through no slot |
| `Callers.swift` | the case of an app, linked as an executable (`callers-*`, one of them for macOS 11 with rebase and bind opcodes): internal functions whose callers pass tables, types, class objects and metatypes, handing on and recursion, ways in other than a direct call, existentials, async and throwing functions, merged functions, a switch over all cases |
| `Stacks.swift` | unspecialized generic code that keeps values of generic types in stack blocks of run-time size, and a struct and an enum imported from C (`sources/Imported`) passed as metadata (`stacks-*`) |
| `Origins.swift` | value witness calls in speed- and size-optimized code whose metadata is an argument, a capture of a closure, a global, a returned value or is kept in a context (`origins-*`) |
| `CallersFromC.swift` | linked as an executable, too (`callers-c-*`), with structs from C through the module map in `sources/Plain`: what callers pass is known, but the runtime may use the metadata record of another image, so these sets are open |
| `TailCalls.swift` | functions that end in a jump behind their frame and hold a word that could be an address inside them, linked as an executable without linker hints (`tails-*`): a C function pointer, a class method of `self`, a witness of a generic parameter and a value witness; before model v20 each was stated only as `likely` (contract §8.1) |
| `Joined.swift` | value witnesses of one named type that two paths load, each at its own place, before one call behind them uses what was loaded (`joined-*`): an optional that one path fills and the other leaves empty, values that each path destroys, two types that meet at one place, a generic type, and loops that use what was loaded again |
| `Meeting.swift` | the value witnesses of `Joined.swift` in functions that §5.5 does not read (`meeting-*`): the reader of the enum tag of a struct with optional fields of five types, whose paths meet before one jump, and a call with an optional that one path fills. `Meeting.S` adds two 32-bit words of read-only data that lead into these two functions behind their start, as chance words of large images do; the code is what the compiler emits |
| `Suspended.swift` | async functions in which one part asks for the metadata of a type and a later part, behind one or more suspensions, calls a value witness through the table that the async context kept (`suspended-*`): one await, two, a loop, a way that stores again, two types, a generic type, a value whose address a suspending function gets, a throwing call, `async let` and a continuation. Their truth states such a call when every store of the function's parts at that place of the context stores that witness or a value witness table, and no part hands out the address |

Every image is a dynamic library whose entry points are public and
`@inline(never)`, so the optimizer cannot know the arguments. All images are
compiled with `-g` and then stripped: at `-Onone` and `-Osize` `-g` changes the
code, so the published code bytes are those of the twin that the truth describes.

The drawing library builds as `Protocols` with install name `@rpath/libProtocols.dylib`. The compiler
line tables of the committed drawing images use the original filename `Protocols.swift` for
`DrawingProtocols.swift`. The separate `protocols-*` images use the single-module source above.

In these four images the compiler identifies 225 protocol witness calls. The reader proves 12
and leaves 213 unknown (202 `untypedTable`, 11 `untracked`). In `client-onone` the hidden methods
`paintFaded` and `thrice` receive only the conformances that their callers pass. The SIL calls
give `Ink` and `Chalk` for the first and `Up` and `Down` for the second. Although `Stack` conforms
to `Step`, no caller passes it to `thrice`. The truth records those sets under `passed`, separately
from the open sets of the public protocols.

## Truth documents

`truth/NAME.json` holds `image`, `records`, `gaps`, `jumpTables` (addresses of
the branches of jump tables) and `irCallsWithoutBranch` (IR functions with
indirect calls and no indirect branch), one record per line with sorted keys.
Every indirect branch of `__TEXT,__text` is in `records`, `gaps` or
`jumpTables`.

`openSwitches` lists the tables of jumps that no check and no clamp bounds, from
the assembly of the module: the branch (`address`), `function`, `table`, the
number of entries (`count`), their `width` and the addresses of the `cases`.

In a `callers-*` image a record whose table comes from an argument of its
function has `passed`: `argument` (the type parameter, the parameter index or
`self`), `kind` (`types`, `conformances` or `classes`), `list` of
`{type, exact}`, `targets` (`[address, symbol]`), and `complete`. It is taken
from the SIL and IR of the whole module alone: every direct call, followed back
through parameters, struct fields and block arguments. `outsideImage` names the
passed types whose table is not in the image, such as a class or a standard
library type for a value witness, so that the call also reaches code outside.
When `complete` is false, `incompleteBecause` names each cause (`why`,
`function`, `detail`): a caller passes something that the walk does not settle,
an entry other than a direct call, or a function that nothing calls.

A record has `address`, `branch` (the mnemonic), `function`, `start`,
`demangled`, `line` (file, line, column), `throughSlot`, `table` and `chain`.

- With `throughSlot`: `table` is `classMetadata`, `protocolWitness` or
  `valueWitness`; also `declaration`, `baseType`, `slotOffset` (bytes from the
  address point), `async`, `throws`, `exactType`, `closed`, `targets`
  (`[address, symbol]`), `self` and `error` (the call passes the self or error
  register). A call in a dispatch thunk of a library has `dispatchThunk`.
- A `valueWitness` record states `baseType`, with `exactType`, only where the
  IR operand that the table is loaded from says it: the metadata parameter of a
  value witness function whose symbol names the type, or metadata that an
  accessor returns or the code names. It is null for the metadata of a generic
  parameter or associated type and for metadata that is known only at run time.
- `genericArgument` with `offset` is set on a `valueWitness` or
  `protocolWitness` record whose pointer is loaded from the metadata of the
  enclosing type at that offset, 16 or more. A row with that basis is wrong without it.
- Without: `kind` is `functionValue`, `cFunctionPointer`, `coroutineResume`,
  `asyncReturn`, `asyncDirect` (the async record of a named function) or
  `stackProbe`.
- `chain` lists the loads of the callee as the IR has them, outermost first:
  `["load", offset]` and `["asyncRecord"]`. The addresses of the loads are not
  given.
- `tiedBy` says how the branch was matched to its IR call: `call`, where the
  same IR with one line number for each indirect call gave the same code, or
  `line`, by function and source line, or `code`: a stack probe, which the backend
  adds and the instructions show.

`targets` are the implementations in this image that the slot can reach: for a
class the entries of the static class and its subclasses in the SIL vtables, for
a protocol the witness tables of the protocol, limited to types that conform to
the static constraint. An async entry is named by its function, not its record.
`closed` is true when nothing outside the module can add a target: an exact
type, a class with no `open` class at or below it, or a protocol that is not
public. Where the receiver of a class method is a block argument and every value that a `br` or `cond_br` brings there
has an exact type, through other block arguments too, `targets` are those of these types and the set is closed;
`baseType` and `exactType` stay those of the static type. A value witness call is never closed; its `targets` are the entries at
that offset in the value witness tables of the image, which may be none.
`exactType` is set for an object that the function allocated, and for an
existential that the function filled.

## How a branch is tied to a declaration

The line table of the twin gives the function and line of the branch. The IR
gives the loads that make the callee and the SIL apply at that place gives the
declaration. A value witness call is known from the IR alone. Slot offsets come
from the IR and the targets of class and protocol slots are looked up at that
offset in the tables that
`../swift-dispatch-slots/truth.py` reads from the IR and the linker map. What
cannot be tied is in `gaps` with a reason and no answer: a reader is not scored
on it. These are mostly tail calls that the machine outliner moved, merged
functions, and calls in functions whose code the second backend run did not
reproduce.

## Twins with opcode fixups

`*-macos11` images are built for `arm64-apple-macos11.0`, for which the linker states pointers as
rebase and bind opcodes (`LC_DYLD_INFO_ONLY`). `classes-o-opcodes`, `protocols-o-opcodes` and
`callers-o-opcodes` are the present target linked with `-no_fixup_chains`; the linker then also
binds lazily, so addresses move although the instructions are the same.
`../../tests/swift_slot_pairs.py` compares the truth of each twin with that of its chained build.
The only rows that a `*-macos11` image has beyond its chained build are gaps in the concurrency
code that the older target links into the image.

## Stacks images

A value witness record of a `stacks-*` image has, beside the keys above: `stackBlock` (its function has a
stack block whose size is known only at run time), `role` and `register` (the register of the metadata,
which the role fixes), `metadata` (`is`: `typeParameter`, `type` or `unsettled`; `from`: `argumentRegister`,
`genericArgument`, `accessor`, `address`, `runtimeFunction`, `field`, `value` or `other`, with the name,
register, offset or types) and `kept` (the reloads from the frame on a straight backward line from the
call, with `value`, `slot`, `stores` and `load`; `[]` when nothing went through the frame, null when such a
line does not settle it). An `argumentRegister` of `x8` or above is the count of the argument: it is on the
stack at `8 * (n - 8)`. A type imported from C is never complete, since the runtime keeps one metadata
record of it for all images. The truth does not list a reload of an argument that was passed on the stack, which the
reader states as an entry of `kept` with empty `stores`.

## Origins images

A value witness record of an `origins-*` image has `source`, `types`, `complete` and `why` as in the stacks
images, and `origin`, read from the compiler IR: where the metadata, and with it the table and the witness,
comes from.

| `origin` | The metadata is |
| --- | --- |
| `argument` | a parameter of an ordinary function, or loaded from one |
| `closure` | a parameter or a load in a closure body or a partial apply forwarder |
| `global` | read from a global, from a temporary that an outlined copy filled from one, or from the cache of `__swift_instantiateConcreteTypeFromMangledName` |
| `returned` | the result of any other call: a metadata accessor, an associated type witness, an allocation |
| `context` | reached from `self` of a class, a key path, or an async context or coroutine frame, also when the split kept the table or the function pointer there |

A value witness record also has `sizedBlock`: whether the IR of the function takes the size of a stack block
from the value witness table of the metadata value that this call's table stands in front of. A row that
states `stackSize: true` where it is false is wrong. The records of the stacks images do not state it, so
`stackSize` is not compared there.

`several` stands for more than one of these. The stack probes of arm64e, which call through a signed import
pointer, are stated as `stackProbe`.

## Counts

Rows through a slot by table, how many of them are closed, exact and async, the
rows through no slot, the gaps and the jump table branches.

| Image | Setting | Class | Witness | Value witness | Closed | Exact | Async | No slot | Gaps | Jump tables |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `classes-onone` | `-Onone` | 26 | 0 | 7 | 6 | 2 | 2 | 9 | 0 | 0 |
| `protocols-onone` | `-Onone` | 0 | 21 | 12 | 2 | 1 | 2 | 17 | 2 | 0 |
| `receivers-onone` | `-Onone` | 12 | 0 | 0 | 10 | 0 | 0 | 0 | 0 | 0 |
| `values-onone` | `-Onone` | 0 | 0 | 70 | 0 | 0 | 0 | 7 | 2 | 0 |
| `functions-onone` | `-Onone` | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| `classes-o` | `-O` | 15 | 0 | 7 | 1 | 0 | 2 | 6 | 1 | 0 |
| `protocols-o` | `-O` | 0 | 17 | 14 | 1 | 0 | 2 | 12 | 1 | 0 |
| `receivers-o` | `-O` | 8 | 0 | 0 | 7 | 0 | 0 | 0 | 0 | 0 |
| `values-o` | `-O` | 0 | 0 | 49 | 0 | 0 | 0 | 1 | 0 | 0 |
| `functions-o` | `-O` | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| `classes-osize` | `-Osize` | 9 | 0 | 2 | 0 | 0 | 0 | 6 | 5 | 0 |
| `protocols-osize` | `-Osize` | 0 | 12 | 13 | 0 | 0 | 0 | 5 | 5 | 3 |
| `receivers-osize` | `-Osize` | 8 | 0 | 0 | 7 | 0 | 0 | 0 | 0 | 1 |
| `values-osize` | `-Osize` | 0 | 0 | 11 | 0 | 0 | 0 | 1 | 5 | 12 |
| `functions-osize` | `-Osize` | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| `classes-arm64e` | `-O, arm64e` | 14 | 0 | 7 | 0 | 0 | 2 | 6 | 2 | 0 |
| `protocols-arm64e` | `-O, arm64e` | 0 | 18 | 14 | 1 | 0 | 2 | 10 | 3 | 0 |
| `receivers-arm64e` | `-O, arm64e` | 8 | 0 | 0 | 7 | 0 | 0 | 0 | 0 | 0 |
| `classes-library` | `-O, library evolution` | 37 | 0 | 8 | 1 | 0 | 4 | 9 | 1 | 0 |
| `protocols-library` | `-O, library evolution` | 1 | 27 | 14 | 2 | 0 | 4 | 14 | 1 | 0 |
| `callers-onone` | `-Onone`, executable | 28 | 22 | 11 | 50 | 1 | 0 | 15 | 2 | 4 |
| `callers-o` | `-O`, executable | 18 | 22 | 13 | 40 | 0 | 0 | 7 | 6 | 1 |
| `callers-osize` | `-Osize`, executable | 2 | 6 | 6 | 8 | 0 | 0 | 4 | 18 | 1 |
| `callers-arm64e` | `-O, arm64e`, executable | 18 | 22 | 13 | 40 | 0 | 0 | 7 | 6 | 1 |
| `callers-macos11` | `-O`, executable, macOS 11 | 18 | 22 | 13 | 40 | 0 | 0 | 7 | 27 | 1 |
| `callers-c-onone` | `-Onone`, executable | 0 | 0 | 6 | 2 | 0 | 0 | 0 | 0 | 0 |
| `callers-c-o` | `-O`, executable | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| all | | 222 | 189 | 292 | 225 | 4 | 20 | 167 | 87 | 24 |

The images `*-o-macos11`, `callers-onone-macos11`, `*-o-opcodes`, `stacks-*`, `origins-*`, `kept-*` and `types-*` are not in this table; their records are in `truth/` as well.

## Scores

The reference reader's documents are in `expected/`, and `lines/` holds three of
them as JSON lines (`python3 expected.py`). `python3
tests/swift_slot_calls_truth.py` scores them against `truth/`, branch by branch.
A wrong answer fails the tests, and so does a set that is called closed and is
not. *Untied* are proven rows at a branch that the truth has in `gaps`.
Nothing checks them. Among them are the 19 rows with `ways` of the `origins` images, all value witness calls.

Many dispatches are unknown, because a stripped image does not state the types
of arguments: a call through an existential, or through an argument of a function
that can be entered in another way than by its direct callers, has a load chain in
the document but no table kind. What is proven are calls of a class on itself,
calls that arm64e signs, tables that the code names, and calls on what the direct
callers of an internal function pass to it. *Indicated* rows are calls that have
the form of a value witness call; they are scored by themselves, never as proven.

| Setting | Table | Right | Wrong | Unknown | Not found | Closed right | Closed wrong | Untied |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| onone | class | 18 | 0 | 50 | 0 | 12 | 0 | 1 |
| onone | protocolWitness | 25 | 0 | 80 | 0 | 21 | 0 | 0 |
| onone | valueWitness | 80 | 0 | 92 | 0 | 2 | 0 | 0 |
| onone | jumpTable | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| onone | indicated | 89 | 0 | 0 | 0 | 0 | 0 | 6 |
| o | class | 14 | 0 | 29 | 0 | 13 | 0 | 0 |
| o | protocolWitness | 25 | 0 | 126 | 0 | 19 | 0 | 0 |
| o | valueWitness | 602 | 0 | 496 | 0 | 0 | 0 | 7 |
| o | jumpTable | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| o | indicated | 104 | 0 | 0 | 0 | 0 | 0 | 4 |
| osize | class | 7 | 0 | 12 | 0 | 6 | 0 | 0 |
| osize | protocolWitness | 6 | 0 | 16 | 0 | 5 | 0 | 0 |
| osize | valueWitness | 62 | 0 | 111 | 0 | 0 | 0 | 2 |
| osize | jumpTable | 1 | 0 | 29 | 0 | 0 | 0 | 0 |
| osize | indicated | 61 | 0 | 0 | 0 | 0 | 0 | 6 |
| arm64e | class | 34 | 0 | 8 | 0 | 13 | 0 | 3 |
| arm64e | protocolWitness | 22 | 0 | 89 | 0 | 19 | 0 | 0 |
| arm64e | valueWitness | 1044 | 0 | 90 | 0 | 0 | 0 | 6 |
| arm64e | jumpTable | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| library | class | 0 | 0 | 39 | 0 | 0 | 0 | 0 |
| library | protocolWitness | 1 | 0 | 35 | 0 | 0 | 0 | 0 |
| library | valueWitness | 175 | 0 | 128 | 0 | 0 | 0 | 5 |
| library | indicated | 49 | 0 | 0 | 0 | 0 | 0 | 0 |
| macos11 | class | 19 | 0 | 50 | 0 | 18 | 0 | 0 |
| macos11 | protocolWitness | 38 | 0 | 29 | 0 | 37 | 0 | 0 |
| macos11 | valueWitness | 246 | 0 | 283 | 0 | 0 | 0 | 6 |
| macos11 | jumpTable | 4 | 0 | 1 | 0 | 0 | 0 | 0 |
| macos11 | indicated | 64 | 0 | 0 | 0 | 0 | 0 | 53 |
| opcodes | class | 9 | 0 | 24 | 0 | 9 | 0 | 0 |
| opcodes | protocolWitness | 20 | 0 | 19 | 0 | 19 | 0 | 0 |
| opcodes | valueWitness | 30 | 0 | 160 | 0 | 0 | 0 | 0 |
| opcodes | jumpTable | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| opcodes | indicated | 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| nowmo | valueWitness | 3 | 0 | 1 | 0 | 0 | 0 | 0 |

## Refusals

Why a call of the compiled images has no pair or no closed set (contract, §5.4, `refusal`). The rows of the first three columns have the key; an
open row of a slot has only `openReason`, which stands under `by` here.

<!--refusals-->
| `by` | Condition | `untracked` | `noTable` | Open `function` | Open slot | With `at` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `baseUnknown` |  | 0 | 0 | 0 | 1248 | 0 |
| `callerUnknown` |  | 0 | 38 | 30 | 0 | 62 |
| `candidateUnknown` |  | 5 | 0 | 0 | 63 | 0 |
| `contextNotSet` |  | 14 | 87 | 0 | 0 | 94 |
| `exportedClass` |  | 0 | 0 | 0 | 14 | 0 |
| `noRule` |  | 2 | 42 | 0 | 0 | 0 |
| `noSibling` |  | 313 | 3 | 0 | 0 | 313 |
| `notInternal` | 1 | 0 | 31 | 3 | 0 | 34 |
| `notInternal` | 2 | 0 | 51 | 81 | 0 | 0 |
| `notInternal` | 5 | 0 | 6 | 3 | 0 | 6 |
| `outsideImage` |  | 0 | 0 | 0 | 909 | 0 |
| `resultUnknown` |  | 12 | 0 | 0 | 0 | 12 |
| `runtimeTable` |  | 0 | 0 | 0 | 99 | 0 |
| `targetUnknown` |  | 80 | 0 | 0 | 0 | 0 |
| `waysDiffer` |  | 0 | 0 | 0 | 8 | 0 |
| all | | 426 | 258 | 117 | 2341 | 521 |
<!--/refusals-->

## Words of proven records

Two rows of these images are proven because a word of a proven record counts from its own address alone (contract, §5.2): `0x1a5c`
in `protocols-osize` and `0x1744` in `types-osize`. In both the callers pass the metadata, and the truth has the same
value witness.

## Hand-made cases

    python3 -B cases.py
    python3 -B expected.py --only cases

`cases.py` writes the synthetic images `synthetic-calls` and
`synthetic-calls-arm64e`, with `cases_v2.py` also `synthetic-flow`,
`synthetic-values` and `synthetic-opcode-calls`, which has fixup opcodes, with
`cases_v3.py` also `synthetic-passed`, for what callers pass, open switches,
indicated calls and addresses of the frame that move, with `cases_v5.py` also
`synthetic-uses`, for loaded words, the uses that prove metadata on every path,
uses in a callee that is walked through, the mangled name helper and witness
jumps, with `cases_v6.py` also `synthetic-functions` and `synthetic-functions-arm64e`, for calls of function
values, async returns and direct async calls, the check of the return address, values of an earlier run and
landing pads, with `cases_v7.py` also `synthetic-contexts` and `synthetic-contexts-arm64e`, for closed sets that
state their context by what their targets read, with `cases_v8.py` also `synthetic-restored` and
`synthetic-restored-arm64e`, for registers that a walked callee restores or does not, with
`cases_v9.py` also `synthetic-proofs` and `synthetic-proofs-arm64e`, for metadata by the name of an imported symbol and in
the context of a box destroyer, with `cases_v12.py` to `cases_v14.py` also `synthetic-records`, for words of proven records and for
`refusal`, with `cases_v22.py` also `synthetic-parts` and
`synthetic-parts-arm64e`, for value tables that the async context keeps, with `cases_v23.py` also `synthetic-words`,
for the words of the data that lead behind the start of a function, with `cases_v24.py` also
`synthetic-accessors`, for the end of an access through an imported coroutine accessor and the metadata of an opaque
type (that file also holds the cases of where the page of an `ADRP` goes), with `cases_loaded_pairs.py` also the cases
of memory where a function keeps its own values (§5.4, *Kept memory*), and `cases.json`. Each of the <!--cases-->1277<!--/--> cases changes bytes of one of
them and states the rows that follow from the contract; the reader is not asked, with one exception: the `refusal`
of the rows of the cases that are older than that key is in `cases_refusals.py`, written from the reader's documents after
a second look at the word at each address. `digests.json` holds the SHA-256 of the reference reader's document
for each of the <!--images-->106<!--/--> images and each case, and for <!--copies-->2448<!--/--> copies of the images with a few bytes
changed. `expected.py` writes it, and counts the three numbers of this paragraph and the table of the refusals from the files. A second reader must give the same.

## Closures images

`sources/Closures.swift`, images `closures-{o,osize,onone,arm64e,o-macos11,o-nowmo}`; `o-nowmo` is `-O` without
whole-module optimization. Beside the slot calls, their truth states for each indirect branch one of:

- `function`: a call of a function value. `call` is `swift` (context in `x20`), `block` (context in `x0`) or
  `unstated` (a C or thin pointer); `async` says whether it passes an async context. `set` is `closed`, `open` or
  `unsettled`, `targets` the functions that the walk found and `why` the reason when the set is not closed.
  `open`: something outside the walked code can put a function there, such as a caller of an exported function
  or a value from memory. `unsettled`: the walk over the IR cannot say, so a closed row there counts as untied.
- `asyncReturn`, and `asyncDirect` with `target`: the jumps of async functions.

The walk goes over the IR through direct calls, parameters, `phi`, `select`, aggregates, returned values and
stack slots that do not escape. `nil` adds no function. A closed set can hold more than 64 functions, which the
reader does not state (`crowd` has 65). `truth.py` has `score_functions` for the rows of these branches (§9.3),
which changes no number of the score of the slot calls. It takes a `constantTarget` row at a call of a function
value (a closure that the reader knows as one address) as right only when the truth's set is closed and is exactly
that one function, and counts such rows again as `constant`, so that they never look like rows of the state
`function`. Where the truth's set is open or unsettled and holds the target, the row is `untied`, never right. One
site is such a row: `makerCallers` in `closures-o-nowmo` (`0x3cb0`). The callee returns its own argument, so the
machine code settles the target, while the walk over the IR finds no caller of the callee and leaves the set open. A branch whose source line gives IR calls that differ,
in kind or in set, is a gap, as is one of a body that serves functions with different calls.

The rows of the closures, passing and restored images score so. *Right* is in six columns that add up: function rows that
are closed and are no context rows, context rows, function rows that are complete (they name imports, so they
are neither closed nor open), function rows that are open, the jumps of async functions, and
`constant`. *Unknown* and *untied* are never counted as right.

| Image | Function, closed: right | Context rows: right | Function, complete: right | Function, open: right | Jumps: right | Constant | Wider | Wrong | Untied | Unknown | Not found |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| closures-arm64e | 15 | 6 | 0 | 26 | 13 | 1 | 0 | 0 | 0 | 29 | 0 |
| closures-o | 15 | 6 | 0 | 25 | 13 | 1 | 0 | 0 | 0 | 27 | 0 |
| closures-o-macos11 | 15 | 6 | 0 | 25 | 13 | 1 | 0 | 0 | 0 | 27 | 0 |
| closures-o-nowmo | 15 | 4 | 0 | 28 | 13 | 0 | 0 | 0 | 1 | 29 | 0 |
| closures-onone | 4 | 2 | 1 | 8 | 11 | 0 | 0 | 0 | 0 | 84 | 0 |
| closures-osize | 3 | 0 | 0 | 11 | 4 | 0 | 0 | 0 | 0 | 29 | 0 |
| passing-arm64e | 9 | 14 | 0 | 8 | 11 | 0 | 0 | 0 | 0 | 9 | 0 |
| passing-beside-arm64e | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 16 | 0 |
| passing-beside-o | 0 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 16 | 0 |
| passing-beside-o-macos11 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 14 | 0 |
| passing-o | 9 | 14 | 0 | 8 | 13 | 0 | 0 | 0 | 0 | 7 | 0 |
| passing-osize | 3 | 6 | 0 | 2 | 4 | 0 | 0 | 0 | 0 | 11 | 0 |
| restored-arm64e | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| restored-o | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 |

A context row (contract, §5.4) is always closed: it states `context` `x20` because a function in `targets` reads
it, and has `contextBy` and no `pair`. Its `contextFrom` is held against that of the truth, where `argument`
stands for `receiver` and `ownContext` for `own context`; only the passing and restored images state it. A row that names
another source is wrong, and one that leaves it out is not. The context rows by themselves, where *untied* are
those without a settled target set. In `client-onone` the two `functionValue` records identify
the call but give no targets. The table above covers only the closures, passing and restored images.

| Image | Right | Wider | Wrong | Untied |
| --- | ---: | ---: | ---: | ---: |
| client-onone | 0 | 0 | 0 | 2 |
| closures-arm64e | 6 | 0 | 0 | 0 |
| closures-o | 6 | 0 | 0 | 0 |
| closures-o-macos11 | 6 | 0 | 0 | 0 |
| closures-o-nowmo | 4 | 0 | 0 | 0 |
| closures-onone | 2 | 0 | 0 | 0 |
| passing-arm64e | 14 | 0 | 0 | 0 |
| passing-o | 14 | 0 | 0 | 0 |
| passing-osize | 6 | 0 | 0 | 2 |

Identical functions are folded (`thinThen` into `after`, `thinValue` with `cValue`), and the compiler removes the
pair of functions that only call each other. The cases that need hand-made words are not in these images.


The stack probe of arm64e, a call through a signed import pointer, is stated as `stackProbe` in these images.

## Passing images

`sources/Passing.swift`, images `passing-{o,osize,arm64e}`: function values that are received and then called.
Their truth is that of a closures image with two differences. `call` is `thin` for a Swift function that takes
no context and stays `unstated` for a C pointer; a row that says `unstated` is right for both. `contextFrom`
says where the context comes from: `neighbour` (the word beside the function), `receiver`, `own context`,
`loaded`, `new`, `none`, or `unsettled` when the IR calls of one branch differ. For these images the walk does
not count the debuggers' lists of async functions, or the self reference of an async record, as a way to reach a
function.

Internal functions have every caller inside the image, so their sets can be closed; the exported twin of each is
open. No pass is turned off: every closure comes from a function that makes it, and two different closures
arrive at each function.

Function sites per build (`-O`, `-O` arm64e, `-Osize`):

| Shape | `-O` | arm64e | `-Osize` |
| --- | ---: | ---: | ---: |
| loops over a closure argument, pair in registers, catching, appending, handed on | 10 | 10 | 10 |
| loops with the target kept in the frame | 4 | 4 | 0 |
| target without context (`thin`) | 3 | 3 | 3 |
| context `receiver` | 3 | 3 | 0 |
| context `own context` | 3 | 3 | 0 |
| context `loaded` | 3 | 3 | 3 |
| context `new` | 2 | 2 | 0 |
| async argument called last | 4 | 4 | 0 |
| generic map and filter | 4 | 4 | 4 |
| thunks, context out of a box | 2 | 2 | 2 |

What the compiler did not produce:

- A parameter of type `@convention(thin)` for which a function can be passed: the compiler reports "nontrivial
  thin function reference". The `thin` sites are in a function that it merged from two that differ only in the
  helper they call; the context register then holds the object. All `thin` sets are closed.
- A merged pair of free functions that differ in their helper (`walkHalved`, `walkSquared`): it kept both.
- Contexts of the kinds `receiver`, `own context`, `loaded` and `new` come from merged functions too. Their sets
  are closed, also where the object comes from an exported function.
- In the loops with many live values the target lies in a frame slot and is loaded in each round; in the
  non-throwing ones the context can stay in `x20`.
- At `-Osize` the outliner takes the branches of the loops with many live values and of the async calls into
  functions of its own, and three merged functions have branches that cannot be tied. These are gaps.

`sources/Beside.swift`, images `passing-beside-{o,arm64e,o-macos11}`: two words that stand side by side in memory where
a function keeps its own values and are no function value (§5.4, *Kept memory*). An async function loads a destroy
witness out of its context beside an object, and the two have the shape of a function value. The image for macOS 11
reads the async flags, by which an async context is known there. The stored closures that the other functions of the
file call out of their contexts are open rows.

## Restored images

`sources/Restored.swift`, images `restored-{o,arm64e}`, truth as for the passing images. Two closures save the
context register, call a method of an object that they captured, and give the register back; the call of them
follows. `Journal.post` puts another object in the register for a call, gives the register back and jumps to a
method that reads it. A function calls a method of a class and then a C function pointer twice, with that object still in the
register: those two calls are `unstated`.

## Kept images

`sources/Kept.swift`, images `kept-{o,osize,arm64e}`, truth as for the origins images. A generic function moves SP by
a run-time amount and keeps a type in a callee-saved register. It then calls a short function that the flow goes
through (at most 16 words, no branch, one `BL`), which saves that register itself, and uses the register as the type
of a value witness call. The type is passed there, so a reader that says it is not has lost the saved value.

- `keepOne` and `keepTwo` save one pair, `keepFour` two. `keepFour` is 16 words, 17 with `PACIBSP`: in the arm64e
  image the flow takes its summary instead, and the calls behind it are the control.
- `keepThree` saves two pairs and is 15 words with `PACIBSP`, so `behindThree` shows the shape on arm64e too.
- `twoTypes` and `threeTypes` keep the types in further registers, and some of their tables.

## Types images

`sources/Types.swift`, images `types-{o,osize,arm64e}`, truth as for the origins images. In the value witness calls of
these images the term is in hand, but nothing in the function that calls shows that it is type metadata. `build.py`
builds the module `sources/Resil.swift` with library evolution beside each image and links against it; it is not
published. Its types are those of another module. The parts of the source:

- a type loaded from a symbol of another module: `String`, `Int`, a frozen struct and a resilient one;
- a generic argument read from the class metadata of `self`, in final and open classes, a subclass, and subclasses of
  resilient classes, where its place is known only at run time;
- a generic argument read out of the context of a closure;
- the argument of a generic struct, passed on to an internal function;
- words at the same places that are no type: a witness table, an integer argument and a pack.
