# Swift function map: reader contract

`strip` removes the names of a Swift image's own functions. Some tables that lead to those functions
stay, because the runtime or a tool needs them: the methods of a class, the functions that satisfy a
protocol for a type, the default implementations that a protocol built for library evolution
records, the functions that a type's descriptor names to access and complete its metadata, and the
parts of async functions. This contract says how AIRS reads these tables and what an entry means.

- Document kind `airs.swift-function-map`, schema 1, model `swift-function-map-v1`.
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M
  here. These parts of M hold as they stand there: the order of checks and the arithmetic (M §1), the
  image and its refusals (M §2), limits (M §3.1), pointers (M §4), text (M §5), contexts and references
  (M §6, §8.2) and the form of a document (M §12.1). The document names M's two models.
- An image that M refuses is refused here with the same code, `documentLimit` and `workLimit`
  included.
- Layout authority: `include/swift/ABI/{Metadata,MetadataValues}.h` at `swift-6.4.4-RELEASE`,
  confirmed against compiler output for the owned fixtures. The three lists of §7 are in no ABI
  header; for them the authority is the compiler's own output.
- Two readers implement it without sharing code. For any input, both must give the same document
  bytes or the same refusal code, unless one of them refuses with `workLimit` (M §3.1).

## 1. What an entry means

1. An entry says: at this position of this table, the image holds this function. It does not say that
   the function is ever reached, that nothing else can take its place, or that a given call goes
   through the table.
2. One function can stand in several entries: the linker merges equal functions, and tables share
   implementations. This is never used to say that two declarations are the same.
3. The image's own methods and requirements have a kind and a position, no name. A name appears only
   when an imported symbol carries it.
4. An empty entry says only that the word or slot in the file is zero. It does not say that no
   function stands there at run time, or that the method or requirement is never called.
5. A function that no entry holds may still be a method or a witness. Tables that are declined are
   not read, and §2 names tables that this model does not know.
6. In a witness table and in a resilient witness the function is normally the protocol witness that
   the compiler wrote for that conformance. It calls the method of the source, or holds its body
   after inlining. It need not be the function that a method table or a default holds for the same
   declaration.
7. Every table is read or declined with a reason. Every entry holds a function of the image, an
   imported function, nothing, or a reason, and the counts add up.

## 2. Tables

| Table | For | Read from |
| --- | --- | --- |
| accessor, completion function | every object of M's `types` | the descriptor (§4) |
| methods, overrides | the classes among them | the descriptor (§4) |
| default implementations | every object of M's `protocols` | its requirements (§5) |
| witnesses, resilient witnesses | every object of M's `conformances` | §6 |
| parts of async functions | the image | three sections (§7) |

`types`, `protocols` and `conformances` hold one object for each object of M's list of the same name,
with the same address and in the same order, also when it holds no entry.

This model does not read the metadata patterns of generic types and of classes with a resilient
superclass, the function that instantiates a witness table, the accessor functions of associated
conformances, value witness tables, what follows the override table of a class descriptor (the
default override table and prespecialized metadata among it), the records of dynamic replacements,
or the method lists of Objective-C. All of them can lead to functions of the image.

## 3. Functions

An entry reaches its function through a *word* (direct, M §4) or a *slot* (a pointer slot, M §4.1). What
the entry holds is settled by the first of these that applies:

1. Its declaration (§3.1) is declined: `declined` is that reason, and the word or slot is not looked at.
2. The word is zero, or the slot's address is a multiple of 4 and its eight bytes are mapped and all
   zero: the entry is *empty*. M §4.1 is not consulted for such a slot, also when a chain passes
   through it.
3. The declaration is a callee-allocated coroutine: `declined` is `calleeAllocated`.
4. A slot does not resolve by M §4.1: `declined` is that reason. It resolves to an imported symbol: `symbol`.
5. The local target is what the declaration calls for (§3.2), otherwise `declined` is the reason.

The document of this contract reads the pointers of version 1 (M §4.1). A document that builds on it can name version 2. M is then read with version 2 as
a whole, too, every "M §4.1" here is M §4.2, and a slot is empty only when, in addition, the opcodes state no fixup less than 8 bytes from its start: an
image with opcodes keeps zeros in a slot that the loader binds. The opcodes state a fixup only in an
image without `LC_DYLD_CHAINED_FIXUPS`, and only where M §4.2 reads all four streams; when it declines every slot they state none. For an image with chained fixups both versions say the same.

| Key | Value |
| --- | --- |
| `function` | the function's address |
| `asyncRecord`, `contextSize` | for a function that an async record leads to: the record's address, and its second word |
| `symbol` | the imported symbol of a slot |
| `declined` | the reason |

An entry has at most one of `function`, `symbol` and `declined`, and an empty entry has none of
these keys. `asyncRecord` and `contextSize` stand only beside `function`.

### 3.1 Declarations

What an entry's word or slot must lead to depends on its declaration.

- A method in a method table (§4) and a requirement in M's `protocols` have flags, which say whether
  the declaration is async or a callee-allocated coroutine.
- An imported symbol stands for a method or a requirement of another image. It must begin with `$s` and
  end in `Tq`, else `importedSymbolKind`. It is a callee-allocated coroutine when what is left without
  `Tq`, and then without one `Z` at its end, ends in `vx`, `vy`, `ix` or `iy`. Otherwise its declaration
  is *open*: a symbol does not always say that a function is async.
- An accessor, a completion function and a part of an async function are not async.

### 3.2 Targets

| The declaration is | The target is |
| --- | --- |
| not async | a code address |
| async | an async record |
| open | a code address; when that is `notCode`, an async record; when that fails for any reason, `notCode` |

A *code address* is a multiple of 4 (`misalignedAddress`), mapped for 4 bytes (`unmappedAddress`), and in
a code section (`notCode`) without stubs (`stub`). The section of an address is the first one, in
load-command order, of the segment that maps the address, whose address range holds all 4 bytes. Its
name does not matter. It is a code section when its flags word holds `0x80000000` (pure
instructions) or `0x400` (some instructions). An address that no section holds is `notCode`. The
section has stubs when the low 8 bits of that word are 8 (symbol stubs): the address is then not the
function itself, and this model does not work out which function it leads to.

An *async record* is 8 bytes at a multiple of 4: a word that leads to a code address, and a u32, the
size of the function's context. Its checks run in this order: alignment, mapping, a word of zero
(`nullReference`), the code address.

The record of a callee-allocated coroutine begins with the same two words, so the target alone cannot
tell the two apart. This is why §3 settles such a declaration first.

## 4. Types

`accessor` is the accessor word of the descriptor (M §6). It is read from the image, not taken from M's
key of that name, and also when the other parts cannot be found.

The other parts follow the generic context (M §7.1), or the fixed part (M §6) of a type that is not
generic, from the first multiple of 4. When M declined `generic`, or `trailing` for
`unrecognizedFlags`, they cannot be found: `declined` has `tables:notLocated`, whether or not the
flags announce a part, and none of them is read. In order:

1. A class with `resilientSuperclass`: 4 bytes, `resilientSuperclass`. M reports the superclass.
2. With `foreignInitialization`, 4 bytes, one word. With `singletonInitialization`, 12 bytes, three
   words. The last word is `completion`.
3. A class with `vtable`: `methodTableOffset` u32 and a u32 count, then 8 bytes for each method: flags
   u32 and a word. This is `methods`.
4. A class with `overrideTable`: a u32 count, then 12 bytes for each override: the class (indirectable
   to a context), the method (indirectable) and a word. This is `overrides`.

A part is used only when all of it is mapped as one range (M §2), a table with its header and all its
entries. Otherwise `declined` has `<part>:unmappedAddress`, nothing of that part is written,
`methodTableOffset` included, and nothing after it is read. That is also so for the first part when
something in front of it, which is only stepped over, is not mapped. A table without entries is used:
`methodTableOffset` is written. What follows these four parts is not read.

`methodTableOffset` is the position of the first method in the class metadata, in words. For a class
with a resilient superclass it is relative to a value that the runtime computes.

**Methods.** `index` is the position in the table, from 0, and `address` that of the entry. Flags:

| Bits | |
| --- | --- |
| 0–3 | `kind`: 0 `method`, 1 `init`, 2 `getter`, 3 `setter`, 4 `modifyCoroutine`, 5 `readCoroutine` |
| `0x10` | `instance` |
| `0x40` | `async` for kinds 0–3, `calleeAllocated` for 4 and 5 |
| 16–31 | a discriminator, not reported |

Another kind is `methodKind:<n>`, and the entry then has no key from the flags. Any other bit is
`unrecognizedFlags`: of the keys from the flags the entry has only `kind`, and those bits, in their
positions, as `unrecognizedFlags`. Bit `0x20` is one of them. The header calls it dynamic, and no
compiler output seen so far sets it.

An optimizing compiler can leave the word empty for a method that is never called through the table.

**Overrides.** `index` and `address` are as for a method. `class` is a reference record (M §8.2) in a
position that only a class may fill: a local context of another kind is `contextKind:<n>`, and an
imported symbol that does not end in `Mn` is `importedSymbolKind`. Its own `declined` is not that of the
entry. `method` is a declaration object:

| The method word | `method` | The entry's declaration |
| --- | --- | --- |
| leads to an imported symbol | `symbol` | §3.1 |
| leads to a local address that is an entry of the method table of `class`, where `class` is a class of `types` whose methods were read | `address`, `index` | that method; when it is declined, declined with its reason |
| leads to another local address, mapped or not | `address` | `methodDescriptor` |
| is zero | left out | `nullReference` |
| does not resolve | left out | the reason of M §4.1 |

An override whose method has an `index` takes that entry's `kind`, `instance`, `async` and
`calleeAllocated`, as far as they are there. Another override has none of these keys.

## 5. Protocols

Only a protocol built for library evolution records default implementations in its descriptor. An
extension of any other protocol can supply a default in the source and leave nothing here, so a
missing `defaults` does not say that the protocol has none.

`defaults` lists each requirement whose default word is not zero and whose kind is from 1 to 6 or not
known to M. `index` is that of M, and `address` is that of the requirement's flags. `kind`, `instance`,
`async` and `calleeAllocated` are as in M. When M declines the requirement, its reason is that of the
declaration, and of these four keys only `kind` is written, when M gives one. That holds for any
reason, also when only the address of the default is at fault, and for the witnesses of §6 that stand
for the requirement as well. The word is read from the image, not taken from M's `default`.

When an item of M's `declined` for the protocol begins with `requirementSignature:` or
`requirements:`, `declined` has `defaults:notLocated`. A failure of `associatedTypes` changes nothing here.

Requirements of the other kinds are not listed. The default of an associated conformance can lead to
an accessor function (§2).

## 6. Conformances

`type` and `protocol` are the names that M's reference records of the same keys hold, left out when
they hold none.

**Witness table.** When M gives `witnessTable`, that address starts a row of slots: first one for the
descriptor, then one for each requirement of the protocol, in the protocol's order. What each slot is
comes only from the protocol. The checks run in this order, and when one fails no slot is listed:

1. The first slot resolves by M §4.1, else `witnesses:<reason>`; to the address of this conformance's
   descriptor, else `witnesses:witnessTableHeader`. An empty slot is `witnesses:witnessTableHeader`.
2. M's `protocol` has no `symbol`, else `witnesses:importedProtocol`.
3. M's `protocol` has an `address`, `protocols` has an object with it, and no item of that object's
   `declined` in M begins with `requirementSignature:` or `requirements:`, else `witnesses:notLocated`. (M
   writes no `requirements` for a protocol that has none; such a protocol has been read.)
4. All slots are mapped as one range, else `witnesses:unmappedAddress`.

When M declines `witnessTable`, `declined` has `witnesses:` with the same reason.

`witnesses` lists the slots whose requirement has a kind from 1 to 6 or one that M does not know.
`index` is the position of the requirement, from 0, and `address` that of the slot: the table's address
plus 8 × (`index` + 1). The other keys are as in §5.

The other slots belong to base protocols, associated types and associated conformances. Neither this
model nor M reads them.

With `genericWitnessTable` these are the slots of the pattern from which the runtime makes the table it
uses. The type need not be generic. What the runtime fills in later can be empty here.

**Resilient witnesses.** They are read only for a conformance with the trait `resilientWitnesses`, after
parts 1 to 3 of M §10: a u32 count, then 8 bytes for each witness, the requirement (indirectable) and a
word. When an item of M's `declined` begins with `trailing:` or `conditions:`, `declined` has
`resilientWitnesses:notLocated`. When the count and the witnesses it announces are not mapped as one
range, it has `resilientWitnesses:unmappedAddress`. None is listed then.

`index` is the position in the stored row, from 0, and `address` that of the 8 bytes. `requirement` is a
declaration object:

| The requirement word | `requirement` | The entry's declaration |
| --- | --- | --- |
| leads to an imported symbol that begins with `$s` and ends in `Tl`, `Tn` or `Tb` | | the witness is not listed |
| leads to another imported symbol | `symbol` | §3.1 |
| leads to a local address that is a requirement of the protocol, which must pass check 3 above | `address`, `index` | that requirement (§5); of kind 0, 7 or 8 the witness is not listed |
| leads to another local address, mapped or not | `address` | `requirementDescriptor` |
| is zero | left out | `nullReference` |
| does not resolve | left out | the reason of M §4.1 |

A symbol ending in `Tl` stands for an associated type, in `Tn` for its conformance and in `Tb` for the
conformance to a base protocol. When the word does not resolve, it is not known whether the witness
stands for one of these, so it is listed. A witness whose requirement has an `index` takes `kind`, `instance`,
`async` and `calleeAllocated` as in §5. An image has such requirements of its own when it links two
modules and the one with the protocol is built for library evolution.

## 7. Parts of async functions

The compiler cuts an async function into parts, each a function of its own in the image, and lists
them in three sections. They are read from `__TEXT`, the first of each name, as rows of 4-byte words.

| Section | List | An element leads to |
| --- | --- | --- |
| `__swift_as_entry` | `asyncEntries` | the part with which an async function begins |
| `__swift_as_ret` | `asyncReturns` | a part that runs when an async function that was called returns |
| `__swift_as_cont` | `asyncContinuations` | a part that runs after a suspension |

An element has `index`, from 0, `address`, and its function. The lists do not say to which function a
part belongs. An image without the sections says nothing about its async functions.

The records of these sections are counted as M §3 counts fixed records. A section that is not mapped
as one range is one record, declined `unmappedAddress`; its alignment is checked first. Every whole
word gives an element and is read, also when the element is empty or declined.

## 8. Document

```
document      kind! schemaVersion! model! metadataModel! pointerModel! image! sections! types! protocols! conformances!
              asyncEntries! asyncReturns! asyncContinuations! entries! declinedParts!
image         as in M
section       as in M
type          address! kind! name! accessor completion methodTableOffset methods overrides declined
function      function asyncRecord contextSize symbol declined
method        index! address! kind instance async calleeAllocated unrecognizedFlags + function
override      index! address! class! method kind instance async calleeAllocated + function
declaration   symbol address index
protocol      address! name! defaults declined
default       index! address! kind instance async calleeAllocated + function
conformance   address! type protocol witnesses resilientWitnesses declined
witness       index! address! kind instance async calleeAllocated + function
resilient     index! address! requirement kind instance async calleeAllocated + function
part          index! address! + function
entries       total! functions! imported! empty! declined!
```

- "+ function" means that the keys of a function stand in the object itself. `accessor` and
  `completion` are function objects, left out when they are empty.
- `kind`, `schemaVersion` and `model` of the document are as at the top; `metadataModel` is M's reader
  model. `kind` of a type is M's.
- `sections` holds M's objects for `__swift5_types`, `__swift5_types2`, `__swift5_protos` and
  `__swift5_proto`, so that a record which M declined is seen, and then those of §7, in this order.
- A `declined` list holds only the parts of this contract: `tables`, `resilientSuperclass`,
  `completion`, `methods` and `overrides` of a type, `defaults` of a protocol, `witnesses` and
  `resilientWitnesses` of a conformance. `declinedParts` is an object from each `part:reason` to the
  number of objects whose list holds it.
- `entries` counts every element of `methods`, `overrides`, `defaults`, `witnesses`,
  `resilientWitnesses` and the three lists of §7, and every accessor and completion function that is
  written. Each counts once, by its own keys: `functions` has `function`, `imported` has `symbol`,
  `declined` has `declined`, and `empty` none of them. `total` is their sum. It says nothing about the
  functions of a table that `declinedParts` names.
- A document is complete when no section in it has declined records, `declinedParts` is empty and no
  object inside `types`, `protocols`, `conformances` or the three lists has a key `declined`. The counts
  alone do not say so: a reference that failed, such as the `class` of an override, is in none of them.

The limits of M §3.1 apply to this document by itself: its items are the records of the sections it
lists and the elements of all its lists, `formats` of `image`, `sections` and each `declined` among them.
There is one more rule: of a witness table that passes its checks every slot after the first is an
item, and of a row of resilient witnesses that is mapped every stored witness, whether it is listed or
not. One that is listed is still one item.

## 9. Beside an audit

An entry is joined to a finding of an audit when, and only when, all of these hold: the map's
`image.sha256` is the audit's `image.slice_sha256`; the two `image.architecture` values are equal; the
finding's `function.boundary_source` is `lc_function_starts`; and the entry's `function` is the finding's
`function.address`. An address inside a function is not matched to it.

Every entry that matches is attached, in document order, and none is preferred. An entry that leads to
an async function or a coroutine names its first part only.

The join adds a description to a finding. It never changes a verdict, a coverage or a count.

## 10. Checks

1. **Toolchain truth.** For each compiled fixture, the compiler's IR gives every word of a type,
   protocol and conformance descriptor that leads to a function, every slot of a witness table and
   every element of the lists of §7 with the symbol it refers to, and the unstripped twin gives that
   symbol's address. The document must hold every such entry, no other, and no declined value beyond
   those the expectation explains.
2. **Cases.** Hand-made changes of assembled images list the values that this contract calls for.
3. **Two readers** give the same bytes for every fixture, every case and a table of changed copies.
4. **Symbols are not evidence**, as in M.
5. **Accounting.** The counts of `entries`, `sections` and `declinedParts` agree with the lists.
