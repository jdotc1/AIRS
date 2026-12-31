# Swift view trees: reader contract

A SwiftUI `body` returns `some View`, and the image records which type that is, spelled out, also
after `strip`. This reader turns those types into rows. A row states that a type stands at a place in
the static type of a `body`: under which node, in which role and in which order. It never states what
is on the screen: not which case of a choice is shown, how often a list repeats, what an initializer or a
modifier was given, or that nothing else is there. Whatever the type does not say is a row of kind
`unknown`. Nothing is run, nothing is taken from a symbol of the image's own functions, and nothing is
inferred from names of values or from counting.

- Document kind `airs.swift-view-trees`, schema 1, model `swift-view-trees-v1`.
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
for actions, closures, captures, titles and ids.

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
by arithmetic is `computedWith`. A 32-bit write keeps the low half of a constant or address and no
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

Every other call forgets `x0` to `x18`, `x30` and the SIMD registers; `x19` to `x29` are taken to be
kept. `swift_retain`, `objc_retain`, `swift_unknownObjectRetain`, `swift_bridgeObjectRetain` and their
four releases (leading underscores aside) do nothing to a box, and the retains give `x0` back. For any
other callee a box pointer in `x0` to `x8` or `x20` is `givenToACall`; so is a box pointer in the frame
when one of those registers holds a frame address. The frame is forgotten once a frame address has
been given or stored away. `swift_allocObject` gives a new box of metadata `x0` and size `x1`. The
`String` initializer for literals with `x0` and `x1` constant gives the two halves of a `String` in
`x0` and `x1`.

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
none. A call keeps `x19` to `x28` and the frame, except what outlined code writes (§8.6). The `word:`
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

## 9. Checks

`tests/test_swift_view_trees_reference.py` reads the images of `fixtures/swift-view-trees` and holds
every row against the truth that the compiler gives for the same sources. A row that the truth does
not have is wrong. What the truth has and no row states is counted apart; with these sources it is one
`font` modifier in each image, which keeps the type of its `Text`. Of the action and closure rows,
`function` must be the closure or the forwarder of the truth, and `address` and `forwarder` each its own.
A literal row's `value` must be one that the sources of its root write, or that a helper is given; a
title or an id must be the one of its own button or scene. Real applications, library
evolution, more than two scenes and two scenes of one type are not covered.
