# Swift view trees: reader contract

A SwiftUI `body` returns `some View`, and the image records which type that is, spelled out, also
after `strip`. This reader turns those types into rows. A row states that a type stands at a place in
the static type of a `body`: under which node, in which role and in which order. It never states what
is on the screen: not which case of a choice is shown, how often a list repeats, what an initializer or a
modifier was given, or that nothing else is there. Whatever the type does not say is a row of kind
`unknown`. Nothing is run, nothing is taken from a symbol of the image's own functions, and nothing is
inferred from names of values or from counting.

- Document kind `airs.swift-view-trees`, schema 1, model `swift-view-trees-v6`.
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M
  here, and on [SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F. An image
  that M or F refuses is refused here with the same code.
- The layouts and names of SwiftUI's types are SwiftUI's own. §5 lists all that this model knows;
  any other type keeps its own name and its content is `unknown`.

## 1. The document

`kind`, `schemaVersion`, `model`, `metadataModel` (M's model), `image` (`architecture`, `fileType`,
`bytes`, `sha256`), `rows`, `declined` and `counts`. Bytes are M §12.1's canonical form. `counts`
gives the number of rows of each kind; `unknown` rows are counted by role, as `unknown:<role>`.

## 2. Rows

`id` (the row's position in `rows`) and `kind`; for every row but a root, `parent` (an `id`), `role`
and `order` (from 0 among the rows of one parent and role). Keys without a value are absent.

A row is identified by its root's `descriptor` and the path of roles and orders from that root. An
`address` is a fact of a row and never its key: one function can serve several places.

| `kind` | States | Other keys |
| --- | --- | --- |
| `app` | the `body` of a type that conforms to `App`; a root | `type`, `descriptor`, `address`, `evidence` |
| `body` | the `body` of a type that conforms to `View` or `Scene`; a root | the same |
| `scene` | `WindowGroup`, `Window` or `Settings` | `type`, `evidence` |
| `view` | a type at a place of the tree | `type`, `descriptor`, `substitutions`, `evidence` |
| `choice` | one of several types may be shown: the builder's branches | `type`, `mayBeEmpty`, `evidence`; children in `case` |
| `foreach` | a `ForEach`: its content, any number of times | `type`, `evidence` |
| `modifier` | the second argument of a `ModifiedContent` around the parent | `type`, `descriptor`, `evidence` |
| `unknown` | something that may stand there and is not stated | `reason` |

- `type` is M's spelled name, whole. `descriptor` is the address of the type's descriptor when exactly
  one type of the image has that name. A root always states the descriptor that its own conformance
  record names, also when several types share its name, because it identifies the row.
- `address` of a root is the function that the conformance's witness table holds for `body`, when
  exactly one conformance of that protocol has that descriptor and F reads the entry. It is normally
  the protocol witness, not the getter of the source (F §1.6).
- `substitutions` are the types given to the generic parameters of an own view, those of every level
  of a nested type, the outer level first; the `generic` rows follow the same list.
- `evidence` is `bodyType:<address of the associated type record>` and, for a root with an `address`,
  `witness:<address>`.
- Roles: `body` (under a root), `content`, `label`, `icon`, `case`, `modifier`, `generic`
  (the type is given to an own view's generic parameter; whether its `body` shows it is not stated).

`action`, `closure` and `literal` rows come from code and are §8's. A `literal` row has `value`,
`address` (of the call) and `evidence`. Its `role` is `literal` under a root, or `title` or `id` under
the `action` or `closure` row of the call that is given both.

## 3. Bodies

A body is an associated type `Body` of a conformance to `App`, `View` or `Scene` of `SwiftUI` or
`SwiftUICore`, as M reads it. The roots stand in this order: the apps, then the others, each by
descriptor address and record address. An own view used in several places is several `view` rows with
one `descriptor`; its body is listed once, under its own root. A conforming type of another kind of
protocol (a `ViewModifier`) has no root.

A root has no content but an `unknown` edge when its `Body` is `Never` (`noBody`: a representable, a
primitive), when it is SwiftUI's `_ShapeView` (`shape`), or when one descriptor has several `Body`
records for the same protocol (`severalRecords`). Where several types conform to `App`, each is a root
with an `unknown` edge `entryPoint`: which one starts is not stated. A declined app counts as one of
them, and one whose descriptor is not read as a type of its own; two records of one type are one app.
These edges, in the order of the app roots, follow the rows of all trees (every root and what stands
under it) and come before the first row of §8.

## 4. From a type to rows

- A tuple (`TupleContent`, `TupleView`, `_TupleScene`) makes no row: its elements stand at its place.
  Where a modifier is applied to a tuple, the tuple is a `view` row and its elements are its content.
- `ModifiedContent<V, M>` makes the rows of `V` and then one `modifier` row under `V`'s row. The
  innermost modifier has `order` 0. Where `M` is itself a `ModifiedContent<M1, M2>`, it is the rows of
  `M1` and then of `M2`, never one row.
- The opaque result of a method of SwiftUI's `View` (`.sheet`, `.toolbar`, `.navigationTitle`) has its
  receiver as argument 0: that makes the rows at this place, then one `modifier` row. Its other
  arguments are not read (`content`, `opaqueArguments`).
- Any other type that is not a named type, an opaque reference that stays in the text among them, is an
  `unknown` row at its place with its `type` (`opaqueType`) and `evidence`, never a view of that name.
  The `type` of an opaque result's `modifier` row is the method's opaque head, without its `.N`.
- `_ConditionalContent<A, B>` is a `choice`. A `_ConditionalContent` or `Optional` that stands directly
  in another is part of the same row; its children, role `case`, are the leaves from left to right.
  `Optional` among these levels sets `mayBeEmpty` to true. A tuple or a modifier between two of them
  starts a new choice; a tuple in a case is a `view` row, as under a modifier. Nested `if`, `else if`
  chains and `switch` are not told apart, and the row is not a statement of the source.
- `ForEach<Data, ID, C>` is a `foreach` row with `C` as content.
- Every other type is a `scene` row for the three scene types of §2, else a `view` row.
- A generic parameter of the body's own type (`A`) is a `view` row under that name.

## 5. Types whose arguments are content

| Type | Argument (from 0): role |
| --- | --- |
| `WindowGroup`, `Window`, `Settings`, `VStack`, `HStack`, `ZStack`, `LazyVStack`, `LazyHStack`, `Group`, `ScrollView`, `Form`, `NavigationView` | 0: content |
| `List`, `NavigationStack` | 1: content |
| `Section` | 0: label, 1: content, 2: label |
| `GroupBox` | 0: label, 1: content |
| `Button`, `Toggle` | 0: label |
| `Label` | 0: label, 1: icon |

An argument that is `EmptyView` in one of these places makes no row. `Text`, `Image`, `Spacer`,
`Divider`, `Color` and `EmptyView` have no content. The label rows of `Button`, `Toggle` and `Label`
stand in the type also where the source gave only a string.

## 6. Unknown edges

They are written by this rule, not when something is noticed.

| Parent | `role` | `reason` |
| --- | --- | --- |
| every `view` and `scene` | `arguments`, `modifiers` | `notInType` |
| every `scene` | `closure` | `notProven` |
| every `action` | `node` | `notProven` |
| every `closure` | `scene` | `notProven` |
| every `literal` of role `literal` | `node` | `notProven` |
| an `action` or `closure` of an initializer that is not listed | `closure` | `unlistedInitializer` |
| every `modifier` | `arguments` | `notInType` |
| every `choice` | `condition` | `notInType` |
| the `modifier` of an opaque result | `content` | `opaqueArguments` |
| a root (§3) | `content`, `entryPoint` | `noBody`, `shape`, `severalRecords`, `severalApps` |
| every `foreach` | `count` | `notInType` |
| `AnyView` | `content` | `typeErased` |
| a type outside §5 that is not own | `content` | `unlistedType` |
| an own type whose body lists no content here | `content` | `noBody` |
| an own type whose name several types of the image have | `content` | `sharedName` |

`modifiers` stands for the modifiers that keep a view's type, such as most of those of `Text` and
`Image`; they leave nothing in the type. The content closure of a scene is code: this step does not
tie one to a scene.

## 7. Declined and limits

A body is declined as a whole, with `record`, `descriptor` when known and `reason`, and has no rows:
`bodyType` (M reads no type or no conforming descriptor), `typeText` (a name longer than 65,536
characters), `typeDepth` (more than 64 levels), `rowLimit` (more than 1,000,000 rows in the document),
`textLimit` (M §3.1).

Two parts are declined as a whole when their rows would take the document over that limit, with a
`reason` alone, after the entries of the bodies: the `entryPoint` edges of §3 (`entryPoint:rowLimit`),
then all rows of §8 (`code:rowLimit`). The rows before them stay. No part is ever cut short.

The rows of §8 are also declined as a whole, as `code:` and the reason, when the reading of the code
is refused, for one at a limit on work. Such a limit is each reader's own.

## 8. Rows from code

An `action` row says that code reached from a root gives this closure value to a `Button` initializer;
a `closure` row, that code reached from the `app` root gives it to a scene initializer as content.
Neither says which node or scene it belongs to, that the call runs, or that what it makes is shown: a
scene or a button can be made and thrown away. Both stand under the root with an `unknown` edge to it.

### 8.1 The code of a body

The functions reached from the root's `address`: the function itself, then every function that a
reached one branches to (`B`, `BL`) or forms the address of (`ADR`, `ADRP` with `ADD`), among the
image's function starts. Calls through a register are not followed. Not searched: the witness of
another root, and the functions that an action row of the image states. A function reached from two
roots gives its rows under each, with `sharedFunction` in `evidence`.

### 8.2 Initializers

A call is an imported symbol of `swift_view_trees_initializers.json`, which gives for each its row
kind, the register of the function and the register of its context. The file is written by
`scripts/gen-swift-view-trees-initializers.py` from one SDK, whose version it names: one call of every
initializer of `Button`, `WindowGroup`, `Window`, `Settings`, `MenuBarExtra` and `DocumentGroup` in
SwiftUI's interface is compiled, and an initializer is listed only when the library shows the sample's
own closure and its context in those registers. `WindowGroup`'s internal `lazyContent` initializer is
listed from the fixture images and their truth. An initializer that is not listed, or whose closure
is not in the registers that the flow follows, is not read.

Another initializer of `Button` gives an `action` row with `captures` `"unknown"` and no function. A
scene initializer that is not listed, or that is a local copy without a symbol, gives no row. The type
of a scene's content is not stated.

### 8.3 The function

The values are those of M's address flow (the static data contract's) at the call, the same on every
path to the call: a register that one path leaves unknown or gives another value has none. This holds
for actions, closures, captures, titles and ids. Versions 3 and 5 read the flow of `swift-static-data-v11`: the
address of a box or a word of the frame is not kept over a call of a function with a refused word, unless
the function stores the register that holds the address (its 4.3). Version 6 loses after a call what version 12
of the static data loses; what that contract gives as `likely` (its 7.1) is not used here and has no key.

- `function`: the address given to the initializer, when it is one function start of the image. It is
  stated without saying what it is.
- `address`: the closure or function itself. Only when the context is the constant 0: then `function`
  is it.
- `forwarder`: `function` again, when the context is a box for captures (§8.4): it is entered through a
  forwarder of the compiler's.
- `branchesTo`: the function start where a forwarder goes, when it does nothing but load from its
  context (64-bit `LDR` and `LDP` from `x20` while it holds the context), move 64-bit registers and
  branch to another function, with at most 31 words before the branch and no data among them; there may
  be no load and no move, only the branch. It is not stated as the closure: a closure that was inlined into its forwarder and ends in a
  call looks the same.

A signed function pointer (`arm64e`) is no address to the flow: the row then has none of these.

### 8.4 Captures

- `"none"`: the context is the constant 0.
- A list of `{type, value}`: the context is the result of `swift_allocObject` for metadata of kind
  `0x400` (a box) with a capture descriptor without metadata sources. The types are the descriptor's,
  in its order. `box` is the metadata's address. A `value` says what the code stores into the box
  between its allocation and the initializer's call (8.4.1 to 8.4.4).
- `"unknown"`: anything else.

#### 8.4.1 The run

The call is a `BL` or `BLR` inside a function, otherwise `noCall`. The literal reader reads no
function for which it has one of these reasons: following the direct branches from the start,
`indirectBranch` when a `BR` is reached; then `unreachedCode` when a word that is not reached is neither
a `NOP`, a trap nor a data word. Blocks end after every `B`, conditional branch, `RET`, trap and
data word, and begin at every target of a `B` or conditional branch of the function. A conditional
branch whose target is a trap word does not end a block and is passed over. The run is the words of
the call's block from its beginning to the call. At the beginning of the function `x0` to `x8` and
`x20` hold the arguments of those numbers; at another block nothing is known. `x31` is the frame.

A `B`, a branch, `BR`, `RET`, trap or data word, a word that 8.4.2 does not list, or a function that is
read through and cannot be followed, ends what is known: if a box was already allocated in the run,
every value is unknown (`calleeNotRead` for the function, otherwise `instructionNotModelled`);
otherwise reading goes on from the next word with nothing known.

The context register must then hold a box allocated in the run, at offset 0. Otherwise the reason is
`noContext` (it is the constant 0), `resultOfACall`, `referenceNotABox` (an argument, or loaded
through one) or `notABoxAllocatedInThisBlock` (anything else). A box whose pointer left the registers
and the frame has the first of these that happened: `storedInAnObject` (stored into a box),
`storedElsewhere`, `computedWith`, `givenToACall`. `anotherBox`: its metadata is not the row's.

#### 8.4.2 Words and calls

Known values are constants, addresses, frame addresses, box pointers with an offset, arguments, what
is loaded through an argument, results of calls and the halves of a `String`. Modelled: hints;
`MOVZ`, `MOVN`, `MOVK`; `ADR`, `ADRP`; `ADD` and `SUB` of an immediate (of a constant, address, frame
address or box pointer; adding 0 copies any value); `ORR` of an immediate; `ORR` of two registers (a
copy when one is the zero register, or of two constants); loads and stores of one register with an
unsigned, unscaled, pre- or post-indexed offset, of 1, 2, 4, 8 or 16 bytes, general or SIMD; pairs
with an offset, pre- or post-index (not `LDPSW`, not the no-allocate forms); loads and stores at a
register offset; `FMOV` to a general register; every vector modified immediate, `ORR`, `BIC` and `FMOV` among them (only a zero from `MOVI` of the
`cmode` 1110 is followed; any other leaves the register not known, and a store of it is a stored value
that is not known); add, subtract and
logical operations on registers, `AND` and `EOR` of an immediate, bit fields and selects (the result is
not known); the `PAC` instructions of one register, which keep an address. A box or frame pointer used
by arithmetic is `computedWith`; so is one in the frame that a vector load, a load of another width or
place, or a load or store at a register offset from a frame address can take along or reach. A frame address
there has then left the frame, too. A load changes no word of the frame. A 32-bit write keeps the low half of a constant or address and no
pointer.

A store through a box pointer writes the box. A store through a frame address writes the frame, and
replaces what it overlaps; a load from the frame needs the same place and width. A store anywhere else
leaves the box alone; a box pointer stored there is `storedElsewhere`. A store at a register offset is
not followed, and forgets the frame when its base or index is a frame address. A 16-byte SIMD load
from an address in `__TEXT` of a section that nothing writes gives its bytes; a SIMD store of known
bytes is one constant store for each 8 bytes.

A call of a function of the image (a target without a symbol) that has no conditional branch and no
`B` into itself, which is how outlined code looks, is read through with the same registers, to three
levels: to its `RET`, or a final `B`, which is a call in turn. It may hold the allocation; `allocation`
is then the address of the outer call. One allocating call twice is not modelled. A function that runs
off its end or holds a word that is not modelled is `calleeNotRead`.

Every other call forgets `x0` to `x18`, `x30` and the SIMD registers, a zero in `x21`, and of `x19`
to `x28` what a function of the image loses by §8.5; the rest of `x19` to `x29` is kept. A function
that loses the frame by §8.5 counts as given a frame address. `swift_retain`, `objc_retain`,
`swift_unknownObjectRetain`, `swift_bridgeObjectRetain` and their four releases (leading underscores
aside) do nothing to a box, and the retains give `x0` back. For any other callee a box pointer in
`x0` to `x8` or `x20`, or in a register of `x19` to `x29` that the callee receives by §8.5, is
`givenToACall`; so is a box pointer in the frame when one of those
registers holds a frame address, or the callee loses the frame. Once a frame address has been given or
stored away, or a word has computed with it, every call forgets the frame, and a box pointer in the
frame, or stored there later, is `givenToACall` at the next call, whatever its registers hold. `swift_allocObject` gives a new box of metadata `x0` and size
`x1`. The `String` initializer for literals with `x0` and `x1` constant gives the two halves of a
`String` in `x0` and `x1`.

#### 8.4.3 Offsets

The first capture is at offset 16. Only these types have a layout (size, alignment): (8, 8)
`Swift.Int`, `Swift.UInt`, `Swift.Int64`, `Swift.UInt64`, `Swift.Double`, `CoreGraphics.CGFloat`,
`CoreFoundation.CGFloat`, `Builtin.NativeObject`; (4, 4) `Swift.Int32`, `Swift.UInt32`, `Swift.Float`;
(2, 2) `Swift.Int16`, `Swift.UInt16`; (1, 1) `Swift.Int8`, `Swift.UInt8`, `Swift.Bool`; (16, 8)
`Swift.String`. Each offset is rounded up to the alignment. The first capture of another type, and all
behind it, are `typeOfUnknownSizeAtOrBefore`. Before that: `sizeNotKnown` when `x1` of the allocation
is not a constant, and `sizeMismatch` when every type has a layout and the last end is not that size;
either holds for all captures.

#### 8.4.4 Values

Of the stores that overlap a capture's bytes, in the order of their offsets, the first rule that fits:

1. A byte stored twice: `writtenTwice`. A byte not stored: `partlyWritten`, or `notWritten` when none is.
2. All constants, type not `String`: `constant`, from the bytes that fall in the capture.
3. A stored value not known: `valueNotKnown`.
4. A store that reaches beyond the capture: `storeSpansFields`.
5. `String`: the stores are two of 8 bytes at 0 and 8, else `valueNotKnown`. Two constants or addresses
   are read as the small or large form of 8.5, and the two halves of one initializer call as its form:
   `string`, or the string reader's reason (`unusedBytesNotZero`, `notAString`, `flags`, `count`,
   `notInAConstantSection`, `notTerminatedAtCount`, `asciiFlag`, `notUtf8`). Addresses count as
   constants. The second word decides: its top four bits `0xE` or `0xA` make a small string, a top
   byte `0x80` a large one, anything else is `notAString`. Small: `unusedBytesNotZero`. Large: `flags`,
   then `count` (15 or less), `notInAConstantSection`, `notTerminatedAtCount`. Initializer:
   `notInAConstantSection` (also for a count of 2^20 or more, or an ASCII flag other than 0 or 1),
   then `notTerminatedAtCount`; without a flag the bytes decide it. Last in every form: `asciiFlag`,
   then `notUtf8`. Two words that are
   arguments or loaded through them: `argument`. Otherwise `valueNotKnown`.
6. All arguments or loaded through arguments: `argument`; `valueNotKnown` when a loaded width is not
   the stored width, or an argument is stored wider than 8.
7. One store of 8 bytes: `address`, `box`, or `result` of a call that has a symbol or a direct target.
   Otherwise `valueNotKnown`.

| `value.kind` | Keys |
| --- | --- |
| `constant` | `bytes`: lower-case hex of `width` bytes, low byte first; `width`: the capture's size; `evidence` |
| `string` | `text`, `evidence` |
| `argument` | `parts`: for each store `register`, `offset` (only when loaded through it), `at` (in the capture), `width`; `evidence` |
| `address` | `address`; `function`: whether it is a function start; `evidence` |
| `box` | `allocation`: the address of the allocating call; `evidence` |
| `result` | `call`; `symbol` (without leading underscores), or else `target`; `evidence` |
| `unknown` | `reason` only |

`evidence` has the address of the storing word of each of those stores, in the same order, as `0x…`
text; a pair that stores both halves is listed twice.

### 8.5 Literal strings

A `literal` row says that code reached from a root passes this `String` to this call. It does not say
which node shows it, that it is shown (a `LocalizedStringKey` is a key), or that the call runs. The
strings are those that the literal reader (`swift_view_trees_literals.py`) proves constant at the
call, in the registers that this list gives for the imported symbol; no other call and no other
register is read.

| Call | First register |
| --- | --- |
| `LocalizedStringKey(stringLiteral:)`, `Image(systemName:)` | `x0` |
| `Label(_: LocalizedStringKey, systemImage:)`: the symbol name | `x4` |
| `WindowGroup(id:title:lazyContent:)`: the id | `x0` |
| `WindowGroup(_:id:content:)`, `Window(_:id:content:)`: the id | `x4` |

A `String` is proven from the two words in the register and the next one, or from an initializer:

- small: up to 15 UTF-8 bytes in the two words, low byte first. The top byte of the second word is
  `0xE0 | count` when all bytes are ASCII and `0xA0 | count` otherwise; unused bytes are zero. An empty
  string has a `value` too.
- large: the first word is the count (low 48 bits, more than 15) under flags: `0x1000` is set, `0x2000`
  and the low twelve bits of the flags are clear, and `0x8000` (ASCII) comes only with `0x4000`. The
  second is `0x8000000000000000 | (address of the bytes - 32)`. `count` bytes without a zero, then a
  zero, in a section that is not written.
- initializer: `x0` and `x1` of `String(_builtinStringLiteral:utf8CodeUnitCount:isASCII:)`, constant at
  that call, give the bytes and their count.

In every form the bytes are UTF-8 and agree with the ASCII flag. A word holds only when at most 64
instructions form it, moves included, and the same ones on every path; a function with a `BR`, or with a block that no path reaches, gives
none. The flow goes through the words of a short function as the static data contract does (its 4.3,
rule 1, to the same depth), and so keeps what that function does not write. A word that the closed list of
the static data contract refuses (its 4.2) has an effect that is not known: after it no register or
frame word is known, and no key or register is
followed across it (§8.6, §8.8), where it also counts as writing memory.

**What a call loses.** Any other call keeps `x19` to `x28` and the frame, except this. A function of
the image loses what the static data contract says (its 4.3, rule 2): a register that it writes and
does not store, and every frame word when it writes its caller's frame, which it, or a function that it
reaches, does by a store at or above the `sp` that it was given. Beside its own
losses it has those of the function that it ends into by a final `B`, and so on, as long as each has
no other branch, return or trap. Behind another branch, or a conditional branch out, it loses a register that
a function there writes by another word than a load from `sp` or `x29` and does not store; that such a load there can bring
back another value than the register had is a known limit. With a refused word in it, or in any function along its final `B`s,
straight or not, it loses `x19` to `x28` and the frame. A register that a function before it on this way
stores is not lost by a function that writes it only by loading it back, 8 bytes from `sp` or `x29`. It also
loses a register that a function loses that it calls, when none on the way stores it. And it **receives** each
register of `x19` to `x29` that it, or a function that it reaches by a call or a branch, reads and none
on the way stores; when that is `x29`, read by another word than a load from it, it loses the frame. All of
this is the static data contract's rule, except that there a function with a refused word keeps what it
stores. A register that a short function saves and
loads back is still lost when the function that its final `B` leads to loses it. After every call
that the flow does not go through, an import or a `BLR` too, a zero in `x21` is not known: a caller
passes null in it to a callee that can throw, and the error may come back in it. Any other value in
`x21` stays. The flows of §8.4, §8.6, §8.9 and §8.10 lose the same.

**Addresses that move in these flows.** The flows of §8.5, §8.6 and §8.9 keep no address of the frame
without its number (D §4.2, *Kept frame addresses*). Where paths meet and a register other than `x29`
and `SP`, or a slot, holds a `stack(d)` on one and not the same on the other, `low` goes below every
slot and the two values are unknown.

A call, or a store that cannot be placed, can also write the frame through an address in it. For the
words of this section it forgets what the static data contract says (its 4.2 and 4.3): every frame word
that ends above the lowest frame address that a register other than `x29` and `sp` has received, and all
of them once such an address has moved by an amount that is not known.

The `word:`
entries are the instructions that form the two words, moves included, ascending, then the address of
the bytes for the large and initializer forms; for the initializer form they are those of `x0` and `x1`
and the initializer's call, and later moves of its result are not listed. Only a 64-bit move, store
or load carries a word of such a result.

The `evidence` is `call:`, `symbol:`, `function:`, `register:`, `form:` (how the string is built) and
`word:` entries, the addresses that make it; `sharedFunction` as in §8.1.

### 8.6 What one initializer call is given

A title or an id and an action or a content closure that are arguments of the same initializer call
belong together: the `literal` row stands under that `action` or `closure` row, and not under the
root. The table of §8.2 says where each initializer takes them.

- `id`: a `String` in the registers that the table names.
- `title`: for an initializer marked `title`, whose first parameter is a `LocalizedStringKey`, the
  string of the `LocalizedStringKey(stringLiteral:)` call whose four result words are in `x0` to `x3`
  at the initializer's call. That is the last such call on a straight line that no branch enters;
  the words are followed through moves between registers, through `and w2, wN, #1` on the flag, and
  through other calls in the registers `x19` to `x28` that the called function keeps: a function of
  the image can be outlined code, which keeps what it does not write or saves, and is read with what it
  branches to at its end. A key that goes through the stack is not
  followed, and its string then stands under the root.

A straight line has no branch of any kind, a conditional one included, between the key's call and the
initializer's call. A title or id call is not also listed under the root. A tied row has no `function:`
entry and its `call:` is the initializer's, while the `address` of a title row is the key's call.
`sharedFunction`, where present, is the last entry of `evidence`.

A `title` says what the initializer was given as key or text, not what is shown.

### 8.7 The order of these rows

The `rows` of §8 follow all others, so their ids are higher. "Root order" is that of §3; a root without
an `address` has no row here.

1. `action` and `closure` rows, one list: by root in root order, then by the address of the
   initializer's call, whatever the kind. Each is followed at once by the rows under it, in this order:
   its `unknown` edge (`node` for an action, `scene` for a closure); for an initializer that the table
   does not list, the `unknown` edge `closure` (`unlistedInitializer`); its `title` literal; its `id`
   literal.
2. After the last of them, the `literal` rows with role `literal`: by root in root order, then by the
   address of the function, then of the call, then by register. Each is followed at once by its
   `unknown` edge `node`.

`order` counts from 0 for each parent and role, as in §2: the `action`, `closure` and `literal` rows of
one root are three counts.

## Places, sources and slots

§8.8 to §8.10 are new in `swift-view-trees-v2`. §8.8 adds rows; §8.9 and §8.10 add keys to `action`
and `closure` rows and nothing else. No key of `swift-view-trees-v1` has another meaning, so the
schema stays 1. `swift-view-trees-v3` adds no row and no key (§8.3). Version 4 was not published. Version 5
adds no row and one key, `slot.conditional` (§8.12): §8.10 to §8.12 let more rows state `slot` or `result`,
more modifiers are listed, and the tag store of `_ConditionalContent` keeps its value (§8.10). Version 6
loses more after a call, as `swift-static-data-v12` does; no new row or key.

### 8.8 Places

A **place** is a pair (c, i): c a `BL` or `B` of a reached function (8.1), i the initializer call it
leads to. Ordinarily c = i. Otherwise c targets a function of the image that is one straight block of
at most 16 words, holding at most one call (a final `B` counts as one), ending in `RET` or a final `B`,
read through to depth 4; i is the listed initializer's call inside that chain. One row per (root,
place). Each value of the row (8.3, titles, ids) is what the registers hold at i after the chain's
words, equal on every path to c; else it is unknown. A tail that changes one of `x0` to `x3` gives no
title. `captures` are read by 8.4 at c, from the register that the chain's 64-bit moves bring to the
context register of i; when it comes from no register, or a word of the chain writes memory, every
value is unknown for `changedInTail`. Values of different places are never joined. A function read through only as such a tail gets no
row of its own if every `B`, `BL`, conditional branch and address formation that names it is a recorded
place or a link of one; any other reference keeps that row, with the values of its own call. `evidence`
has `call:` c and, when c ≠ i, `through:` i after it. 8.7 orders by (c, i).

### 8.9 `source`

On an `action` or `closure` row that has no `function`, except a row of an initializer that is not in
the list (`unlistedInitializer`), which gets neither `source` nor `sourceUnknown`. The address flow of
[SWIFT_STATIC_DATA_CONTRACT.md](SWIFT_STATIC_DATA_CONTRACT.md), over registers and frame cells (kept
as that flow keeps them, over calls too, less what a call loses by §8.5; §8.11 belongs to the slot flow
alone), proves on every path to c:

1. the function register holds the word loaded from P and the context register the word loaded from P+8;
2. P = B + o, B any value, o the offset added last: a 32-bit word loaded by `LDRSW` from M + k
   (k constant), and by nothing else. An earlier offset stays part of B; no other split of the sum is
   tried. The two operands of the addition may stand in either order; when both are `LDRSW` words,
   neither is taken;
3. M is type metadata of a struct T: the result `x0` of a call of the accessor that T's descriptor
   names, or of a concrete-type-from-mangled-name call whose name reads as T; it may pass through
   registers and frame cells;
4. with v the descriptor's field offset vector offset, i = (k − 8v)/4 is an integer, 0 ≤ i < field count;
5. field i's recorded type is a function type, or `Optional` of one.

"On every path" means the same facts: the same two loads, the same metadata call, the same offset load
and the same last addition. Two call sites of one accessor, two loads of one field or two additions prove
nothing: the row's evidence names one word of each kind. Paths that bring different values of B
into one addition are not told apart: the property is the same, and which value of T is not stated.

Then `source: {type, descriptor, field, optional}`: `type` is T's name without generic arguments,
`field` the record's name, `optional` a boolean. It states what the action is read from: not which
value of T, and no function. Its `evidence` entries, appended: `metadata:` (the call), `offset:` (the
32-bit load), `field:` (the load of the function word). Otherwise `sourceUnknown`, the first that
applies: `functionNotRead` (the function that holds the call has an indirect branch, or a block that no
path reaches holds the call, or the flow does not reach the call for another reason), `flowLimit`,
`notProven` (one of conditions 1 to 3 does not hold on every path; which one can depend on the way
that a reader takes, and is not stated), `notAFunctionField` (class, nested field, other type, bad
index).

### 8.10 The slot flow: `slot` and `result`

One flow per function F says where the value of an initializer's result goes. Every `action` and
`closure` row gets exactly one of `slot`, `result`, `slotUnknown`; no other row gets any (a title or id
belongs to its row's initializer). F is the function that holds c. A row with `through:` in its
evidence (c ≠ i) has `slotUnknown: sharedTail`. The places of F are the c of its other rows.

#### Graph

The words of F. A block ends after every `B`, conditional branch, `RET`, trap and data word, and
begins at every target inside F of a `B` or conditional branch. The reader declines F, for every row:
`flowLimit` when F has more than 16,384 words; `functionNotRead` when a `BR` is reached and F's jumps are
not tail calls, or when a word that is not reached is neither a `NOP`, a trap nor a data word. A path that ends in a trap or data
word has no say. A `B` whose target is outside F is a call, then an exit. A conditional branch whose target is
outside F is the same on its taken side, which has a state of its own. `RET` is an exit.

**Tail jumps.** A reached `BR` or `BRAA`-form is a tail call when all of this holds for F, read from the
words alone, and it ends its block. It is then the `BLR` of its register, followed by an exit.
- No address inside F, past its first word, is held by data or formed by a word of F.
- Every `BR` form of F is reached by direct branches from its first word, with `sp` as at entry, `x19` to
  `x30` as at entry, a frame that was made and taken down (`sp` was lowered, F has made a call and has
  loaded `x30` back), and its target register loaded as 8 bytes. A dispatch before the frame is made is
  therefore no tail call.
- F hands out no return address (the slot calls contract, D §4.4). The end of F
behind a word that is no `B`, call, return or trap, or behind a conditional branch, is an exit without a
result: the words run on into the next function.

The work list is first in, first out, and starts with the entry block. After a block is evaluated, each
successor (for a conditional branch the target, then the next word) takes the state if it has none,
or else the meet of its own and this one, and is appended when that changed it and it is not listed. A
block evaluated more than 16 times is `flowLimit`. When the list is empty, every block with a state is
evaluated once more from that state, in address order, and only that pass gives consumption points,
results and exits. Reasons for `slotUnknown` noted in any evaluation stay.

#### State

At entry `sp` is offset 0 of the frame and `x8` is offset 0 of the result region; nothing else is known.

An **address** is (region, constant, loaded offsets). The regions are the **result region** (the
incoming `x8`), the **frame** (constants from the entry `sp`), and one **dynamic region** for each word
`SUB` or `SUBS Xd, Xn, Xm` (64-bit, no shift; or Xn is `sp`, which only the extended form takes, with
`UXTX` and a shift of 0 to 4, and where Xd of a `SUB` can be `sp`, too) whose Xn holds an address in the frame or in a dynamic
region; executing such a word again forgets everything about its region. Nothing else is a region, and
different regions are disjoint. A **loaded offset** (M, k) is a 32-bit word loaded at constant k > 0
from metadata M. Two addresses are the same when region, constant and the multiset of loaded offsets
are equal.

A **lost address** is one of a set of addresses, at most one of each region, or something else. It is
what is left when it is not known which address stands somewhere, or whether one still does. When two
addresses of one region would be in the set, the whole region is named instead. A lost address proves
nothing: no value arrives, moves or is consumed through it, it is no tuple base, and no metadata, offset or
witness is found through it. Where a callee receives it, where it is stored outside the frame, or where a
word reads it whose result is not followed, it counts as every address that it may be.

A register holds nothing that is known, or: an address; a lost address; a constant; metadata M; the value witness table
of M (the 8 bytes at M − 8); a witness (M, s), the 8 bytes at s of that table; a loaded offset (M, k).
A **frame cell** or other 8-byte cell holds what an `STR`, `STP` or their forms of 64 bits stored there
from a register.

Beside them: the **live values** (address → place, `path`, the word that moved the value there); the
**tuple bases** (address → metadata); the bases that are **spent**; the element addresses that have been
**written**; and whether something else was written into the result region (**dirty**).

#### Metadata

Only these calls give metadata in `x0`:

- `swift_getTupleTypeMetadata`, `…2`, `…3` (`proof` `tupleCall`). Every one of them gives a tuple. The
  element names are read when the call is `…2` or `…3` and `x1`, `x2`(, `x3`) each hold metadata whose
  name is read.
- A call of the concrete-type-from-mangled-name helper (`proof` `mangledName`). The helper is a function
  of the image whose first words are one of these four, where `BL` is a call of
  an imported function whose name starts with `swift_getTypeByMangledNameInContext`:
- d100c3ff a9027bfd 910083fd f90007e0 f9000be1 f9400008 f81f83a8 92400108 f1000508 54000160 14000001 f85f83a8 aa0803e0 f90003e0 b40000c8 14000001 f94003e0 a9427bfd 9100c3ff d65f03c0 f9400be8 f9400109 9360fd21 8b29c100 d2800003 aa0303e2 BL f94007e9 aa0003e8 f9000128 f90003e0 17fffff1
- a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029 9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0
- a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 b4000040 36000120 f9400029 9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f03c0
- d503237f a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029 9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL f9000260 a9417bfd a8c24ff4 d65f0fff

  When `x1` holds a constant there, the name stands at x1 plus the signed 32-bit word at x1, and is read
  and spelled as M does (§2). It is a tuple when the text is one bracket from its first character to its
  last; its element names are the parts' texts.
- A metadata accessor that a type descriptor of the image names, when the registers it takes are known:
  `x0` for a type that is not generic; for a generic struct or enum, with n the number of key arguments
  in the descriptor's generic header, `x0` to `xn` when n ≤ 3 and `x0`, `x1` when n > 3. No accessor of
  another generic kind is listed.
- `swift_getOpaqueTypeMetadata2`, `swift_getForeignTypeMetadata`, `swift_getSingletonMetadata`,
  `swift_getGenericMetadata`, `swift_getTypeByMangledNameInContext2`,
  `swift_getTypeByMangledNameInContextInMetadataState2`, and a symbol that starts with `$s` and ends in
  `Ma`.

**The same M**: two calls whose type text is read and equal, or else the same call address.

#### Words

- `MOVZ`, `MOVN`, `MOVK`, `ADR`, `ADRP` give constants. A 64-bit `MOV` of a register copies what it
  holds. A 64-bit `ADD` or `SUB` of an immediate moves an address by it, and each one of a lost address;
  `ADD` also adds to a constant. Any other 64-bit `ADD` or `SUB` with a lost address as an operand, shifted
  or extended too, gives a lost address that names the whole region of each address in its operands; none
  of them becomes unsafe by it. The `SUB` that makes a dynamic region comes first.
- A 64-bit `ADD` of two registers without a shift, one an address and one a loaded offset (M, k), in
  either order, gives the address with (M, k) added. **This is what makes a tuple**: when M is a tuple's
  metadata, k ≥ 0x30 and (k − 0x20) is a multiple of 16, the address before the addition is a tuple base
  of M from here on.
- A load from a known address: a 64-bit general load gives what the cell holds; any other gives nothing
  known. A load through metadata M: at −8, 8 bytes, the value witness table; a 4-byte load at k > 0, the
  loaded offset (M, k). An 8-byte load at s through M's table: the witness (M, s).
- A 64-bit general load through a lost address gives a lost address of every address that stands in a cell
  it may read: the cell at its offset, or any cell of a region that is named as a whole. Any other load
  through one gives nothing known. A load of a cell in an unsafe region leaves an address there a lost one.
- A load whose result is not followed (a vector load, one of another width than 8 bytes, or one that takes
  only part of a cell) reads the addresses that stand in the cells it touches: the region of each becomes
  unsafe. The same through a lost address, for every cell it may read.
- A store through a lost address loses every value of its regions (`usedByCall`), wipes their cells, and
  makes the result region dirty if that is one of them. A **wiped** cell reads as nothing known, but an
  address that stood in it stays there as a lost address.
- A store to a known address: every live value whose first 8 bytes it overlaps is lost
  (`writtenOver`); its cells are forgotten (one that its bytes overlap only in part is wiped); a store into the result region makes it dirty, and so does
  a value that arrives there at another place than offset 0 (but see **Beside the value**); an element it
  writes is marked written. A 64-bit general store of a register then records what it holds in the
  cell. An address stored into a cell that is not in the frame (a dynamic region counts as outside), or
  stored through a base that is no known address, makes the region it points into **unsafe** from that word
  on: whoever reads the place later reaches a value that comes later, too. The register of a vector store
  is no general register and holds no address. Two addresses overlap only when they have the same region and the same loaded
  offsets.
- A load or store at `[Xn, Xm]` without shift or extension names the address that `ADD Xd, Xn, Xm` would
  give: with an address and a loaded offset (M, k), it is one at that address with (M, k) added and
  follows the rule for a known address. With any other `Xm`, or with a shift or an extension, a load
  is one through a lost address that names the whole region of each address in `Xn` and `Xm`, and a store makes the region of each address in `Xn` and `Xm` **unsafe**, as the
  `ADD` would. No such word makes a tuple base; only the `ADD` does.
- **What a body that is read through saves.** In such a body (case 7 below), a 64-bit general store of
  `x19` to `x30` only, through `sp`, all of it below the `sp` with which the body was entered, loses
  nothing by itself when every one of its registers is loaded again, 8 bytes through `sp`, from the
  place where it was put, before the body ends, with no other store to that place in between and
  `sp` moved only by `ADD` or `SUB` of an immediate and by the writeback of a load or store. The saved
  addresses are received all the same: by a callee on no list, through the 8 cells at its `sp`; and by
  whoever is given an address of the same region at or below the place (an address with loaded offsets
  counts by its constant: at or below the place only when the constant is). Such an address that is
  stored outside the frame, or that makes its region unsafe, takes them with it. Another store to the
  place before the body ends loses them. A store that fails any of this, and the same words in F itself,
  follow the rule of the store above.
- The **loads and stores** of these rules are all forms of `LDR`, `LDUR`, `LDP`, `LDPSW`, `LDRS*`, the
  literal forms, `STR`, `STUR` and `STP` (byte and halfword forms included), of general and vector
  registers, with every addressing form. Every other word that touches memory (exclusives, acquire and
  release forms, atomics, vector structure loads and stores, `LDNP`, `STNP`, `LDTR`, `STTR`) is a word
  that is **not modelled**. A prefetch is a hint.
- Hints and the signing and authentication words keep every register. Every other word forgets the
  registers it writes; a word whose effect is not modelled forgets `x0` to `x30`, and `sp` too when it
  writes `sp` back.
- A word that reads a register holding an address and whose result is none of those above (`ADD` of an
  address that is not lost and a register that is no loaded offset, a shifted `ADD` of one, a 32-bit or logical operation, a
  select, a bit field, a move or a conversion into a vector register, `MSR`; a word that is not modelled counts as reading every
  register, `sp` included) makes that address's region **unsafe**: its live
  values are lost (`usedByCall`), and a value that arrives in it later is lost at once, until the region
  is made again (the frame and result region: for the rest of F). Its cells read as wiped ones from
  that word on, since a store through such a pointer may have changed them. An unsafe region makes unsafe
  every region that an address in one of its cells points to, a lost address included, at once and for
  addresses stored there later; repeated until nothing is added. Words that only set flags, loads,
  stores, hints, signing and authentication words and the `SUB` that makes a dynamic region are not such
  words.

#### Tuples and elements

An address a is **element j** of the tuple base b of M when a is b + (M, 0x20 + 16·j), j ≥ 1, and
element 0 when a is b. Anywhere else inside an element it is no element.

The **number of elements** of M, where known, is 2 or 3 for `…2` and `…3`, the low 16 bits of a
constant `x1` for `swift_getTupleTypeMetadata`, and the number of names when the name is read. A j at or
beyond it is no element, and the base is spent. An address that is a tuple base of two different M is
spent.

The **whole tuple's type** of a tuple N is N itself, `TupleView<N>`, or `TupleContent<A, B, ...>` with
exactly the names of N's elements in order (two or more; with or without `Pack{...}` around them), of
`SwiftUI` or `SwiftUICore`, or the `Optional` of that `TupleContent` (the same text followed by one `?`),
whose payload is at offset 0. For an `if` with two or more children the tuple M of `slot` is the block's
own tuple inside the `if`, not the one around it.

**A tuple built in element.** When a tuple base is consumed, the values of another tuple base inside it
that was not consumed are lost (`notATupleElement`).

A value that **arrives** at an address replaces what stood there (the other place's value is
`writtenOver`) and writes it. A whole value that is written at an address, one that arrives or one that
a copy or take writes without a value of a place, also ends (`writtenOver`) every other value that may lie
inside it: each one in the region whose loaded offsets contain those of the address, except at the same
loaded offsets below it. When the address is a tuple base of M and the type of the copy or take is that of
M's element 0, both names read, the values at the elements from 1 on and below them stay. A second write of an element address makes its tuple base spent.

A base is also spent when it is consumed, or taken from. It stays spent until its region is made again,
or, for a base in the frame or result region, for the rest of F. A value of a spent base is no element.

#### Calls

Every call forgets `x0` to `x18` and `x30`, except what is said below, and a zero in `x21`. A function of the
image that is not read through, an accessor or the helper too, also loses what §8.5 says of `x19` to `x28`.
Beside its registers it receives those of `x19` to `x29` that §8.5 says, and, when it loses the frame there,
the address in `sp`; no tuple is consumed by that. A callee **receives** the
registers listed for it. When it receives an address, every live value of that region is lost
(`usedByCall`), whatever address of the region it was given, and the result region becomes dirty if
that is the region. An address in a frame cell at or above a received frame address is received too, and so on from that
address. A callee that is on no list receives what §8.11 says of it, at most `x0` to `x8`, `x20` and the 8
cells at `sp` to `sp`+56.

Lists give every address a callee can read or write. They are: the concrete-type helper (`x0`, `x1`);
the accessors above; the value witnesses at 0x30 (`x0` to `x2`) and 0x38 (`x0` to `x3`); and these
runtime functions, each with the number of registers from `x0` that it takes:
`swift_getTupleTypeMetadata` 6, `swift_getTupleTypeMetadata2` 5, `swift_getTupleTypeMetadata3` 6, `swift_getOpaqueTypeMetadata2` 4, `swift_getOpaqueTypeConformance2` 3, `swift_getWitnessTable` 3, `swift_getForeignTypeMetadata` 2, `swift_getSingletonMetadata` 2, `swift_getAssociatedTypeWitness` 5, `swift_getTypeByMangledNameInContext2` 4, `swift_getTypeByMangledNameInContextInMetadataState2` 5, `swift_getKeyPath` 2, `swift_getObjectType` 1, `swift_getEnumCaseMultiPayload` 2, `swift_storeEnumTagMultiPayload` 3, `swift_allocObject` 3, `swift_deallocObject` 3, `swift_setDeallocating` 1, `swift_initStackObject` 2, `swift_allocBox` 1, `swift_projectBox` 1, `swift_beginAccess` 4, `swift_endAccess` 1, `swift_once` 3, `swift_slowAlloc` 2, `swift_slowDealloc` 3, `memcpy` 3, `memmove` 3, `memset` 3, `bzero` 2.
One function of SwiftUI is on the list beside them, with 2 (`x0`, `x1`):
`$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC`, `LocalizedStringKey(stringLiteral:)`. Its
`String` is in `x0` and `x1`, its metatype is thin and its result is in `x0` to `x3` (8.6), so `x8`,
`x20` and the stack cells hold what is left over. No other function of SwiftUI is on the list.
Nothing is derived from a mangled type, and `swift_retain_x19`, `objc_msgSend` and other entry points
with their own convention are on no list. **When a listed callee receives a tuple base of M and M's
metadata, the tuple is consumed first.**

**What a call writes.** Whoever is given an address may write there. After a call, every cell of that
region at or above a received address is wiped (a cell whose loaded offsets differ from
the address's counts as above it). So are the cells at or above `x8` after the place's own call and
after a listed modifier (which also is given `x20`), and at or above `x0` after a copy, take or
destroy. A later call that can reach the cell receives the lost address in it like any other, until a
store by F over the whole cell, or making a dynamic region again, ends that.

**A place whose callee is not in the initializer table (8.2) is given no value:** its row states
`slotUnknown: notProven`, and its call is a callee on no list. For such a symbol nobody knows that the
result goes to `x8`, which may hold a left-over address.

The cases, the first that applies:

1. **The place's own call**, when the callee is in the initializer table. Earlier values of the same place are forgotten. It receives as a callee on
   no list, except that its own write at offset 0 of the result region does not make it dirty; and when `x8`
   held offset 0 of that region, the region is no longer dirty from earlier writes (unsafe stays). After
   that, any other address of the region that it receives, in a register beside `x8` or in a stack cell,
   makes it dirty. The value then starts at the address in `x8` as it stood before the call, with an empty
   `path`; when that is no address, `resultNotFollowed`. This holds for every listed initializer.
2. **A listed modifier** (the symbol, leading underscores aside, is in
   `swift_view_trees_moves.json`). When a value is live at `x20` and `x8` holds an address, the value
   leaves `x20`, the call receives as a callee on no list (`x8` and `x20` aside), and the value arrives
   at `x8` with `modifier:<symbol>` appended to its `path`. Otherwise the call is one on no list. When
   `x20` is a tuple base, its elements are lost first (`notATupleElement`), the base is spent and nothing
   at it moves.
3. `swift_release`, `objc_release`, `swift_unknownObjectRelease`, `swift_bridgeObjectRelease` change no
   value; `swift_retain`, `objc_retain`, `swift_unknownObjectRetain`, `swift_bridgeObjectRetain` also
   keep `x0`.
4. `swift_storeEnumTagMultiPayload` with an address in `x0`, when `x1` is the metadata of a type whose spelled
   name begins `SwiftUI._ConditionalContent<` and ends `>.Storage`, that `>` closing the first `<`: no value of
   the region of `x0` is lost. For a payload case the function stores only the tag, behind the payload; this
   enum has no case without a payload, so every tag that can be stored in it is such a case, whether `w2` is
   known or not (a compiler may compute it, when both branches make one call). In the result region, an
   address other than offset 0 makes the region dirty. For any other type it is the listed callee: a case
   without a payload also writes the payload area.
5. Any other imported function (a stub with a symbol, or a bound slot, below): on the list, or on no
   list; then `x0` is metadata if the callee is one of those above. An imported symbol that starts with `$s`
   and ends in `Ma` receives `x0` to `x3` and no stack cell.
6. The concrete-type helper, then an accessor, as above.
7. A function of the image that is **read through**: one straight run without a conditional branch,
   `BR`, trap or data word that ends in `RET` or in a `B` out of it (a call in turn). Its words act on
   the same state, to three levels. When it cannot be followed, the next case applies, and the reading that
   was given up has noted nothing: no reason, consumption, loss or exit. A run **moves `sp`
   by an amount that is not known** when a word sets `sp` other than by `ADD` or `SUB` of an immediate to
   `sp` or `x29`, or by the writeback of a load or store. Such a run is not read through when `sp` is
   proven to come back: after storing the caller's `x29` it set `x29` from `sp` by an immediate, later set
   `sp` from `x29` by an immediate, and `sp` is at its entry value at the `RET` or final `B`. Otherwise it
   is read through, and `sp` is not known after it. The form is checked before the first word of the run is
   taken. Inside the run a `BLR`, and any call without a list, receives what stands in its registers then:
   what the function as a whole receives counts only when it is not read through. A cell that holds a
   saved register of the body (above) is no stack argument of a `BLR` or of an import there: a callee owns
   its argument area and may change it, so a value that the body loads back from there is not in one. A
   function of the image that is called by its address gets no such exemption, and its reach decides, since
   outlined code need not follow the calling convention. An address that is handed on still exposes it.
8. A callee on no list.

**`BLR` and its authenticated forms.** A target that is the witness (M, s):

- s = 0x8 (destroy): the value at `x0` is lost. When `x0` is a tuple base of M and `x1` is M, all its
  elements are lost and the base is spent. Destroy is never a consumption.
- s = 0x10 or 0x18 (copy), 0x20 or 0x28 (take), with destination `x0`, source `x1` and metadata `x2`,
  **when `x0` holds an address**; a copy or take whose `x0` holds none is a callee on no list.
  When `x1` is a tuple base of N and `x2` is the **whole tuple's type** (Tuples and elements), the
  tuple is **consumed** and no element moves. When `x1` is a tuple base of N, spent or not, and `x2` is
  neither the whole tuple's type nor the type of N's element 0, both read, its elements are lost
  (`notATupleElement`), the base is spent and nothing at it arrives. Otherwise the value at exactly `x1` arrives at `x0`; a take
  removes it from `x1` and spends `x1` if that is a tuple base. When no value arrives, what stood at
  `x0` is lost (`writtenOver`) and `x0` is written. The call gives `x0` back.
- A tag store (0x38) whose `w1` is the constant 0 on every path writes nothing at `x0`.
- s = 0x30 or 0x38: a listed callee, but for the tag store above.
- A lost address in `x0` or `x1` of a destroy, copy or take is received. A copy or take gives it back in
  `x0`.

A target that is a constant equal to the start of a function of the image is a `BL` of that function. A
target that is the 8-byte word loaded, at a constant address, from a bound import slot with no addend in
`__DATA_CONST` or `__AUTH_CONST` is a call of that import; a slot in any other segment is not. Any other
`BLR` is a callee on no list.

**Sized writes.** `memcpy`, `memmove`, `memset` and `bzero` with a constant length n below 2^31 in `x2`
(`x1` for `bzero`) and an address in `x0` (for the copies, in `x1` too) write [x0, x0+n) and read [x1,
x1+n). A write of n bytes at a, by one of these or by a store, writes every element base b of the same
loaded offsets with a ≤ b < a + n, misaligned ones too. Sums of constants are of 64 bits and wrap. A cell or value of a region is outside a range only when that is certain: it has the range's loaded
offsets and none of its first 8 bytes lie in it; or it has all of them and more, and its constant is at or
beyond the range's end; or the range's address has all of its loaded offsets and more, and its constant
+ 8 is at or below the range's start. All else of the region is inside and is lost, wiped or made dirty as
by a store. Every address that stands, stood or is saved in a cell of the range read is received, and on
from it. The first three give `x0` back. At the place's own call, and in every other case, they are
listed callees.

#### Meet

A register, cell or live value stays when both sides have it (a live value: same place and `path`, the
lower moving word). Where the two sides of a register or cell differ and one of them is an address, a
lost address of both sides is left. A live value that does not stay is lost (`unlikeOnPaths`). Tuple bases, spent bases,
written elements, unsafe regions and dirty are united.

#### Consumption, exits and what a row states

**Consuming** the tuple base b of M: every live value at an element of b, b itself included, is removed;
if b was not already spent, the flow notes for its place the point (the word of F; for a word of a
function read through, F's call), M, j, `path` and the moving word. b is spent.

At each exit, every tuple base in the result region is consumed, at a final `B`, a tail `BR` and on the
taken side of a conditional branch out of F only when `x8` held the result region's address before the
call, and at the end of F without a branch not at all. Then, if a value is live at offset 0 of the result region, that
address is no tuple base and the region is not dirty, the exit has that result.

**Beside the value.** A store, or a copy or take, at (M, 0x24) + c of the result region, where M is
`SwiftUI.ModifiedContent<X, ...>` and X is the type of the value at offset 0, does not make the region
dirty: it writes the modifier. X is the type of that value when, with a `path`, its name begins with the
opaque return type of the last modifier; and without one, when the place calls an initializer of a
`SwiftUI` struct and X is that struct.

**`slot`**, when the place has a consumption and all of them give the same M, j and `path`:
`{function, tuple: {type, proof, metadata}, element, elementType, instance, path, conditional}` (`conditional`: §8.12). `function` F;
`element` j; `metadata` the address of the call that gives M and `proof` as above; `type` the tuple's
spelled name and `elementType` its element j, both only when every element name is read; `instance` the
sorted addresses of the consumption points; `path` the modifiers the value went through, innermost
first. Metadata, `proof` and the evidence are those of the lowest point. It says that element j of tuple
M **starts with** the value of the place, on every path to each point, or, with `conditional`, whenever the value
is made (§8.12). This is weaker than "this is
element j": an inlined modifier, or one that adds an empty type, leaves no trace, so `[]` does not say
that there is none. The row is the element only when `elementType` names the row's own type.

**Neighbours.** Two rows are neighbours when `function` and `tuple.metadata` are equal and their
`instance` lists share an address; `element` then orders them. Nothing else is said of two rows: not that
they are on screen or adjacent, and nothing across different `instance`s.

**`result`**, when there is no `slot`, F has an exit and every exit has this place's result with one
`path`: `result: {function, path}`. The function's result **starts with** the value, in the same weak
sense. A value returned in registers is not stated.

**`slotUnknown`** otherwise: `sharedTail`, then the reason that declines F (`functionNotRead`,
`flowLimit`), and else `notProven`. The names in brackets above (`usedByCall`, `writtenOver`,
`unlikeOnPaths`, `resultNotFollowed`) say how a value is lost; which loss comes first can depend on the
way that a reader takes, so no row states it.

**Evidence**, appended to the row's, before `sharedFunction`: `slot:` the word that last moved the value
(also when that word is in a function that is read through),
and for `slot` with j > 0, `offset:` the lowest 32-bit load of (M, 0x20 + 16·j) in F.

**Limits.** More than 1,024 live values, or 1,024 dynamic regions, is `flowLimit` for every row of F.
§8.12 reads again a row that would say `notProven`. No other row changes. `slot` adds no rows and changes no id; keys are written in M §12.1's canonical form.

#### The modifier list

`swift_view_trees_moves.json` is generated by `scripts/gen-swift-view-trees-moves.py`. It calls every
public method of `View`, of `Scene` and of `ModifiedContent where Modifier == AccessibilityAttachmentModifier` in
the SDK's interfaces on a generic view or scene, in a library that is compiled at
`-Onone` and `-O` and never run, and lists the symbols whose calls all have the view in `x20` and the
result's address in `x8`. `popoverCore` is internal: it is proven in the compiler's own copy of `popover`'s
exported implementation, whose view is in `x20` from the start. A method that the script cannot call, or whose call is inlined, is not listed,
and a value given to it is lost.

### 8.11 What a call reads

A callee can neither read nor write what it does not receive. This rule stands on its own, and another
contract may cite it. It decides which of `x0` to `x8`, `x20` and the 8 cells at `sp` a callee receives,
beside the lists of §8.10. An address reachable from what it does receive is received as §8.10 says. It says nothing of `x19` to `x29`: which of them a function of the image
receives, §8.5 says, and both hold.

**The stack probe.** A call of `___chkstk_darwin` receives nothing, makes only `x9`, `x16`, `x17` and `x30`
unknown, and changes no cell at or above `sp`.

**Imports.** An imported constructor, static method or static getter of a struct or an enum (an extension
of one too) has a thin metatype and no context register: it does not receive `x20`. They are the symbols
listed as `thinSelf` in `swift_view_trees_moves.json`, by context, made from the exports of SwiftUI and
SwiftUICore. Every other import receives `x20`: a class, a protocol or its extension, an instance member, a
static setter or subscript, a function that throws or is async, a closure, a thunk, any symbol not listed.
Listed runtime functions take their count of registers; `swift_retain` and its kin take `x0`.

**Functions of the image.** A function receives a register of `x0` to `x8`, `x20` only when some path from
its first word reads it, or reaches a call or jump that receives it, before a word writes it. What the
functions of an image receive is the least solution over their calls: each starts with nothing received and
is read again when what one of its callees receives has grown. Recursion needs no rule of its own, and no
answer depends on which function is asked for first.
- Paths go over `B`, conditional branches and `BL`; a callee is judged by this same rule. The register that
  `CBZ` or `TBZ` tests is not read: a test gives no address away.
- A function of more than 4,096 words and one whose reading is not settled after 16,384 steps receive
  everything and the cells. A reached word that is not modelled, a load or store included, ends its path,
  which receives every register not yet written and the cells, with the save counted as read.
- A path that runs past the last word of the function receives every register not yet written, and the
  cells, behind a `BL` or a conditional branch too: nothing here proves that a call does not return.
- `BL` writes nothing for this purpose: a register still holds the incoming value after it.
- A `BR`, a `BLR` and a data word that is reached receive every register not yet written.
- A register that `MSR` writes to a system register is read, and so is one that a move or a conversion, `SCVTF` and
  `UCVTF` with fraction bits included, takes into a vector register.
- The base and index of a load or store, and every register a store writes out, are read. A 64-bit `STLR` with
  no offset and no write-back, whose base is not `sp` and holds no frame address, is such a store of 8 bytes;
  every other ordered or exclusive form is a word that is not modelled.
- **x20 saved.** An 8-byte `STR` or `STP` of the unwritten `x20` to the body's own frame is no read, and the
  8-byte load of the same bytes into `x20` is no write. The save is kept path by path and counts as a read
  when: another store, or a partial or other load, touches those bytes; a load or store in the frame has
  no known offset; an address of the frame at or below them is formed, or one that is not known; the
  paths that meet do not agree on it; a function of the image that receives the cells is called with `sp`
  not as at entry, or not known, since it can read them through its own `sp`; a `BR` or `BLR` comes after
  some register other than `x29` was given an address of the frame.

**Addresses of the frame.** A register holds the entry `sp` plus a known constant where an `ADD` or `SUB`
of an immediate, a 64-bit move or the write-back of a load or store made it so (a load that also writes its
base is no write-back). It holds an address of the frame **that is not known** where the paths that meet
disagree, one side holding no frame address included, where a write-back has no known step, and where
another data word made it from a frame address. A use of such a register receives the cells and counts the
save as read: as base or index of a load or store, as operand of a data word, stored as data, in `x0` to
`x28` at a `BL`, a `B` out, a `BR` or a `BLR` whose callee is not listed, and in a register that a listed
callee takes. A callee may return with any register that it may change moved: after a `BL` or a `BLR`,
`x0` to `x18`, `x30` and what §8.5 says the callee loses of `x19` to `x28` hold no known distance from
the entry `sp`. Each holds an address of the frame that is not known when a frame address stood in `x0`
to `x8` or `x20` at the call, or one was stored before; otherwise none. The stack probe changes `x9`,
`x16`, `x17` and `x30` only, and a retain leaves `x0`. The same happens at once when a frame address, known or not, is stored as data, when a word
takes one and writes no general register (a move or a conversion into a vector register, `MSR`), and when a data word other than a
move or an `ADD` or `SUB` of an immediate reads one.

**Stack cells.** For the cells at `sp`, the answer for a function of the image is its **reach**: the
greatest number of bytes above its entry `sp` that it can read on these paths, 0 for none. A load or store
at a known offset from the entry `sp` reaches its last byte above it. The reach is **unbounded** when an
address at or above the entry `sp` is formed, an address of the frame that is not known is used, a load or
store has no known offset from a frame address, a `BR`, `BLR`, data word or word that is not modelled is
reached, a path runs past the last word, `sp` is not known, or paths with different `sp` are joined. A
call, or a jump out, with `sp` at the entry value minus s to a function of reach w gives the caller the
reach w - s when that is above 0, and an unbounded one stays unbounded. An import that is not listed
reads arguments of its own: it makes the reach unbounded only with `sp` as at entry or not known. A reach
above 4,096 is unbounded. The reach is part of the least fixpoint: where it differs, the greater one holds.
At a call, the cell at `sp` + 8n, n below 8, is received only when 8n is below the callee's reach.

**What comes back.** An address in `x0` to `x7` that a function of the image does not receive, and is not
read through by that call, is a lost address in the same register after the call: the function may return it
untouched.

### 8.12 One state for each kind of path

A row that §8.10 would leave `notProven` is read again by the flow of §8.10 with one state for each kind of path
through F. A state also records, for the places of F: those whose call ran, those whose value was lost, and the
consumptions (place, point, M, j, `path`, moving word). States at one block are the same state, and meet as
§8.10 says, when they agree in these, in the live values (address, place, `path`), in the tuple bases with their
metadata, and in spent bases, written elements, unsafe regions and dirty. A place whose call runs twice on a
path states nothing by this rule. A value is **lost** on a path when §8.10 gives a reason for it; when a destroy or a
dynamic region made again removes it while no copy of it is held and no consumption of its place is recorded; and
when it is removed at an element of a tuple base that is already spent, which records nothing.

The exits are those of §8.10, and the end of F where F runs into the next function, which has no
result and consumes nothing. An exit says of a place: **not run**; **lost**, when its value was lost on the way, or is still held other than
as the result; **element j** of M under `path`, for each consumption; **result**, when it is the exit's result
and no consumption took it; otherwise **lost**.

The row states `slot` when at least one exit says element j, all that say an element give the same M, j and
`path`, and none says **lost** or **result**. Its keys and evidence are those of §8.10. It states nothing when F
has more than 48 states at one block (`STATE_LIMIT`) or when more than 6,000 blocks are read (`VISIT_TOTAL`).

**`slot.conditional`** is `true` when some exit says **not run**, and is absent otherwise. It reads: whenever the
value is made, element j of M starts with it. It does not say that the element is made, or that it holds this
value on every run. Where the place is the only child of an `if`, the element is the one of the `if` itself in
the block around it, and `elementType` then names the `if`'s type (`Optional` or `_ConditionalContent`), not the
row's: the row is inside element j, not the element. Two rows with `conditional` may give one element, as the two
branches of an `if` do; they are then not ordered among themselves.

## 9. Checks

`tests/test_swift_view_trees_reference.py` reads the images of `fixtures/swift-view-trees` and holds
every row against the truth that the compiler gives for the same sources. A row that the truth does
not have is wrong. What the truth has and no row states is counted apart; with these sources it is one
`font` modifier in each image, which keeps the type of its `Text`. Of the action and closure rows,
`function` must be the closure or the forwarder of the truth, and `address` and `forwarder` each its own.
A literal row's `value` must be one that the sources of its root write, or that a helper is given; a
title or an id must be the one of its own button or scene. Real applications, library
evolution, more than two scenes and two scenes of one type are not covered.
