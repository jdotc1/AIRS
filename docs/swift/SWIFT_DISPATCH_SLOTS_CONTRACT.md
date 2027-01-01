# Swift dispatch slots: reader contract

Swift code calls a method of a class, a requirement of a protocol and the basic operations of a value
through a table: it loads a function from a fixed offset in the class metadata, the witness table or the
value witness table. A stripped image keeps these tables and loses their names. This contract says how
AIRS finds the tables that the image holds and what stands in every word of them.

- Document kind `airs.swift-dispatch-slots`, schema 1, model `swift-dispatch-slots-v4`. Version 3 reads the
  tables of an image that states its pointers as opcodes, as a linker writes for older systems; for an image with chained fixups only the names of the models change.
  Version 4 lists the words of the generic witness table patterns whose protocol is in another image and the
  witnesses of resilient conformances that are data (§4), and states the name under which the Objective-C runtime
  knows a class, with what that name says (§3.5).
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M here, and
  on [SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F. The image and its
  refusals, limits, pointers and the form of a document are those of M. What an entry of a table holds,
  and the methods, overrides and witnesses that descriptors list, are those of F. An image that M or F
  refuses is refused here with the same code.
- Layout authority: `include/swift/ABI/{Metadata,MetadataValues}.h` and `ValueWitness.def` at
  `swift-6.4.4-RELEASE`, and `runtime/objc-runtime-new.h` of objc4 at `objc4-951.7`, confirmed against compiler output for the owned fixtures.
- Two readers implement it without sharing code. For any input, both must give the same document bytes
  or the same refusal code, unless one of them refuses with `workLimit` (M §3.1).

A *word* is eight bytes of a table at a multiple of 8. "Slot" here is a row of the document: a word of a
table, or an entry of a table that only the runtime makes. "Pointer slot" is that of version 2, M §4.2, which is M §4.1 for an image with
chained fixups. M and F are read with that version as a whole. A word or pointer slot is *empty* when it is eight mapped zero bytes and, in an image
without chained fixups, the opcodes state no fixup less than 8 bytes from its start. The opcodes state a fixup only in an
image without `LC_DYLD_CHAINED_FIXUPS`, and only where M §4.2 reads all four streams; when it declines every slot they state none. u16 and u32 are unsigned little-endian integers.

## 1. What a row means

1. A proven slot says: in the file, at this offset of this table, stands this content; with a role, it is
   the entry of that method, requirement, operation or field. It does not say that a given call uses the
   table, or that the slot is ever used.
2. The runtime builds some tables from a descriptor when the program runs. They have no address in the
   image; their rows are taken from the descriptor and say so by the kind of the table (`runtimeClass`,
   `runtimeWitness`).
3. A table is `provisional` when the image holds it and the runtime completes or copies it before use.
   Its rows say what the file holds, not what the running table does, and each of its slots says
   `provisional`, too.
4. Dead methods leave a slot that leads to a function of the runtime, such as `swift_deletedMethodError`.
   The linker merges equal functions, so one function can stand in slots that have nothing to do with
   each other. A slot is identified by its table and offset, never by its function.
5. A wrong answer is worse than none. What is not certain is `unknown`, with a reason, and stays counted.
6. Every word of a proven table that the image holds, from its start to its end, has exactly one slot. A table
   whose extent nothing in the image states is `unknown`.
7. Not read: tables without a descriptor that leads to them (specialized witness tables among them), conformance
   tables, foreign class metadata, default overrides, and the requirements that a runtime witness table takes
   from the defaults of its protocol (F `defaults` lists those). The words of struct and enum metadata and of
   metadata patterns get no slots. In an image that states its pointers neither by chained fixups nor by opcodes that M §4.2
   can read, no metadata is found.
8. What is left out is said. `unread` of a proven table names the slots that the running table has and that
   have no row of their own. `sections` counts the type and conformance records that M declined, which are
   in no list. An `unknown` table of a class keeps its `chain`, so that the class is still seen to descend
   from the classes there.
9. A row alone does not admit a call. That a slot of a class gives every function that a call can reach needs
   more: no table of the class or of one that descends from it is `unknown` or `provisional`, no table of any
   class has `chainBroken`, `sections` has no declined type records, and no class outside the image descends
   from the class. This document does not decide the last point.

## 2. Metadata

The metadata of a type is found by the pointer slots that lead to its descriptor. Every pointer slot of
every chain of the image, or every address at which its opcodes state a fixup, is tried. One at `s` that resolves to the address of an object of M's `types`
gives a candidate, and the candidate is metadata of that type when every check holds.

**Classes.** The address point is `a = s - 64`. A class with the trait `resilientSuperclass` has no
candidates: the runtime builds its metadata.

- `a` is a multiple of 8, and the 80 bytes at `a` are mapped as one range, not in `__TEXT`.
- The pointer slot at `a` resolves.
- The one at `a + 32` resolves to a local address of which bit 1 is set and bit 0 clear; in an image without chained fixups, of which exactly one of
  the two is set: a class for iOS before 12.2 is marked with bit 0.
- With `z` the u32 at `a + 56` and `p` the u32 at `a + 60`: `p` is a multiple of 8 and at least 24, `z - p`
  is a multiple of 8 and at least 80, and the `z` bytes at `a - p` are mapped as one range.
- `p` and `z - p` are 8 times the u32 at 24 and at 28 of the descriptor.

**Structs and enums.** The address point is `a = s - 8`.

- `a` is a multiple of 8, and the 24 bytes at `a - 8` are mapped as one range, not in `__TEXT`.
- The eight bytes at `a` are the number `0x200` for a struct, `0x201` or `0x202` for an enum.
- The pointer slot at `a - 8` resolves to an imported symbol that ends in `WV`, or to the local address of
  a value witness table (§5).

A type that is not generic and has more than one has none. A generic type can have several. The reason
why a type has none is the first that applies:

| Reason | When |
| --- | --- |
| `resilientSuperclass` | a class with that trait |
| `severalMetadata` | the type is not generic and more than one candidate holds |
| `generic` | a type with that trait |
| `pointersNotRead` | any other, in an image whose `pointers` have `declined` (§7): no slot resolves, so metadata was not looked for |
| `notFound` | any other |

## 3. Classes

### 3.1 The chain

The chain of a class is the class, its superclass, that one's superclass, and so on. The superclass
word of a descriptor leads to a mangled name, or is null, and then the chain ends. When the name begins
with a symbolic reference `0x01` or `0x02` that leads to a class of `types`, that is the next class.
Otherwise the chain ends *outside*, and `outside` is the symbol that the reference leads to, or the name
as M writes `mangled`.

### 3.2 Tables

A class has one table of the kind `class` for each address point `a` that it has. `address` is `a`,
`start` is `a - p` and `end` is `a - p + z`. A class with the trait `generic` or `resilientSuperclass` has
one table of the kind `runtimeClass`, too, with or without metadata; `address` is that of its descriptor.
Any other class without metadata has one `unknown` table of the kind `class`, with the address of its
descriptor and the reason of §2, `severalMetadata`, `pointersNotRead` or `notFound`: the image holds or should hold its table,
and this model did not find it.

A table of a class has `chain` and `outside` in every state. When a class stands in its own chain, or when M
declined the superclass of a class of the chain, the table has `chainBroken` and no `outside`, and `chain` ends
with the last class that was reached for the first time.

A table is `unknown` with the first reason that applies:

| Reason | When |
| --- | --- |
| `chain` | the table has `chainBroken` |
| `notLocated` | F's list `declined` of a class of the chain has an item that begins with `tables:`, `resilientSuperclass:`, `completion:`, `methods:` or `overrides:` |
| `overrideUnresolved` | an override of a class `c` of the chain does not say which slot it fills, or two of them fill the same one |
| `defaultOverrides` | the table is a `runtimeClass`, and a class of the chain has the trait `defaultOverrideTable` |
| `superclassDisagrees` | the table is a `class`, the pointer slot at `a + 8` is not empty, and it does not lead to what the chain says: metadata of the next class; where the chain ends, an imported symbol; and where `outside` begins with `So`, an Objective-C class, an imported symbol or any local address |
| `methodOutsideMetadata` | the table is a `class`, and a slot of §3.3 with an offset does not lie in the bytes from 80 to `z - p` |
| `methodsOverlap` | two slots of §3.3 have the same offset |

An override says which slot it fills when its `method` has an `index` and its `class` is the `address` of a class
behind `c` in the chain, or when both have a `symbol`. Two overrides of one class fill the same slot when their
methods have the same `address` or the same `symbol`. Otherwise the function of a class further back could be
taken for the one that the runtime puts there.

A proven table has `unread` with `outsideMethods` when the chain ends outside and `outside` does not begin with
`So`: the methods that classes of other images declare have no slots here, but for those that the chain
overrides. In a `class` table their words are among the words without a `role`.

A `class` table is `provisional` when a class of the chain has the trait `singletonInitialization` or `generic`.
A `class` table is the whole metadata record: `p` bytes in front of `a` and `z - p` from `a` on, as the record
states and the descriptor agrees (§2).

### 3.3 Method slots

A table has one method slot for each entry of F's `methods` of each class `c` of the chain. Its offset is
8 × (`methodTableOffset` of `c` + `index`). When `c` or a class behind it in the chain has the trait
`resilientSuperclass`, only the runtime knows the offset: it is left out, and the reason is
`resilientSuperclass`.

`role`, `instance`, `async` and `calleeAllocated` are `kind` and those keys of the method. `declaring` is the
address of `c`, `declaration` that of its entry of `methods` and `index` that entry's declaration order. For an
override, `declaring` and `declaration` are thus the base class and method. `implementing` is the address of the
first class of the chain, in front of `c`, that has an override with this entry as its `method`; it is left out
without one. What the slot holds is

- in a `class` table with an offset: what the pointer slot at `a` + offset holds by F §3, with the
  declaration of the method. `from` is its address;
- otherwise: what that override of `implementing` holds, the first one there; without one, what the entry of
  `methods` holds. `from` is the address of that override or entry.

One more slot stands for each symbol that is the `method` of an override whose `class` has a `symbol`, in
any class of the chain. It holds what that override holds in the first class of the chain that has one,
there the first one; `from` is its address. It has no offset, the reason `outsideImage`,
`declaringSymbol` and `declarationSymbol` with the symbols of `class` and `method`, and no `role`.

### 3.4 The other words

A `class` table has a slot for every other word of its extent, too. Its offset is from `a`, negative in
front of it, and `from` is its address. These words have a fixed `role`:

| Offset | `role` | Offset | `role` |
| --- | --- | --- | --- |
| -24 | `layoutString` | 32 | `data` |
| -16 | `destroy` | 40 | `flagsAndInstanceAddressPoint` |
| -8 | `valueWitnessTable` | 48 | `instanceSizeAndAlignMask` |
| 0 | `isa` | 56 | `classSizeAndAddressPoint` |
| 8 | `superclass` | 64 | `descriptor` |
| 16, 24 | `cache` | 72 | `ivarDestroyer` |

Two more roles come from the descriptor `d` of each class `c` of the chain, when neither `c` nor a class
behind it has the trait `resilientSuperclass`. `declaring` is `c` and `index` counts from 0.

- `fieldOffset`: with `n` the u32 at `d + 36` and `o` the u32 at `d + 40`, when `o` is not 0, the words at
  8 × (`o` + `index`), `index` below `n`.
- `genericArgument`: for a class with the trait `generic` for which M did not decline `generic`, the words at
  8 × (`b` + `index`), `index` below `k`. `b` is the u32 at `d + 28` minus the u32 at `d + 32`, and `k` the
  u16 at `d + 56`.

A word that several rules name has the first of: the fixed role, a method slot, `fieldOffset`,
`genericArgument`. A word that the first of these rules gives to two classes, and a word that none names, has
no `role` and only its content (§6). A role outside the extent
gives no slot.

### 3.5 Runtime names

The object of `types` of a class with `metadata` says under which name the runtime knows the class. In an image
without debug information this is where two private classes of one name differ.

**The name.** At each address point `a`, the pointer slot at `a + 32` resolves to a local address (§2). Without
its low three bits (`FAST_FLAGS_MASK`) that is the address `r` of a `class_ro_t`. `runtimeName` is stated when,
for every address point, each step holds, and the names are equal:

| Check | Otherwise `runtimeNameReason` |
| --- | --- |
| `r` is a multiple of 8. | `misalignedAddress` |
| The 72 bytes at `r` are mapped in one section of a segment other than `__TEXT`. | `classDataNotInSection` |
| `RO_META`, bit 0 of the u32 at `r`, is clear. | `metaclassData` |
| The pointer slot at `r + 24` resolves (M §4.2) to a local address `n`. | the reason of M, or `nameNotLocal` for an imported symbol |
| The string at `n` is read as M §5 reads a name, and is not empty. | `unmappedAddress`, `invalidText` or `emptyName` |
| The string with its zero byte lies in one section. | `nameNotInSection` |

The names of all types of a document have at most 4,194,304 bytes together, taken in the order of `types`; a name
that would pass that is not stated, with `nameLimit`. The first address point, in ascending order, that fails a check gives the reason. Two address points with
different names give `severalNames`. A class without `metadata` has its `reason` as `runtimeNameReason`.
A class that the runtime builds has no `class_ro_t` that this model looks for, also where its pattern holds one.

**What the name says.** Only a name that begins with `_Tt` says more; any other, such as one given by
`@objc(Name)`, stands alone. Such a name is read by the grammar below, all of it:

```
name      "_Tt" ( "C" context declared | "G" "C" context declared type+ "_" )
context   "s" | identifier | ("C" | "V" | "O") context declared | ["Z"] "F" context function
function  "U" index type | ("c" | "C") type | "d" | "D" | ("g" | "s") declared type | declared type
declared  "P" identifier identifier | "L" index identifier | identifier
type      "S" standard | "S" index | ("C" | "V" | "O") context declared | "G" type type+ "_"
          | ("T" | "t") ([identifier] type)* "_" | "F" ["z"] ["Z"] type type | ("R" | "M") type
          | "P" protocol* "_"
protocol  "S" index [declared] | context declared
index     digit* "_"
standard  one of a b d f i P p q Q R r S u V v
```

An `identifier` is a decimal length without a leading zero and that many bytes. The name is ASCII, and no more
than 64 productions stand in one another. In `protocol`, `declared` follows an index when a digit, `P` or `L`
does. The *path* of a name is what its first `context` and `declared` go through, the contexts of the types
excepted. Then:

1. A name that the grammar does not read is `nameGrammar`.
2. The modules (`s` is `Swift`) and the names of the classes, structs and enums of the path, outermost first and
   joined with `.`, must be the `name` of the type in M's `types`. Otherwise `nameDisagrees`.
3. The first identifier of each `P` of the path must be `_` and 32 characters `0`–`9`, `A`–`F` (else
   `nameGrammar`). When the class's own `declared`, the last one of the path, is a `P`, its identifier is
   `privateDiscriminator`: the class itself is declared private. Otherwise that of the innermost `P` of the path,
   if any, is `enclosingPrivateDiscriminator`: a type or function around the class is private, and the key says
   nothing about how the class itself is declared: the compiler marks only the outermost private declaration of a
   nest, so a private class in a private type is named like a public one there. A class has at most one of the two
   keys.
4. `enclosing` is the text of the innermost `F` entity of the path, from its `Z` or `F`, as it stands. It is left
   out when the path has none. Nothing is demangled from it.

When 1 or 2 fails, `runtimeNameDetailReason` says so, `runtimeName` stands, and none of these keys is stated.

## 4. Witness tables

**In the image.** An object of M's `conformances` with `witnessTable` has a table of the kind
`protocolWitness` at that address `t`, which is also its address point. It is `unknown` with the first that
applies:

1. F lists no witnesses for it because a check of F §6 fails: F's reason, without `witnesses:`.
2. `extent`: nothing states how many words the table has.

With `r` the number of requirements of the protocol, a table has `w` words and `end` is `t` + 8 × `w`. Without
the trait `genericWitnessTable`, `w` is 1 + `r`; with `resilientWitnesses` and without `genericWitnessTable` the
extent is not stated. With `genericWitnessTable` the image holds a pattern, and the descriptor states its size.
Let `q` be the conformance descriptor + 16, + 4 with `retroactive`, + 12 for each condition, + 8 for each pack
descriptor, and with `resilientWitnesses` + 4 + 8 × their count (M §10). `w` is the u16 at `q`. The extent is
not stated when M declined `trailing`, `conditions` or `witnesses`, when the 4 bytes at `q` are not mapped, or
when `w` is 0 or above 1 + `r`. The table is `provisional`, and `privateWords` is the u16 at `q + 2` shifted
right by one. So many words, for private data and conditional conformances, stand in front of the table that the
runtime makes. The image does not hold them: they have no slots, and nothing stands in front of `t`. With `w` below 1 + `r` the table has `unread` with
`requirementsBeyondEnd`.

The table has a slot for each of its `w` words. The one at 0 has the role `conformanceDescriptor`. The one at 8
× (`index` + 1) is that of the requirement with that `index`. A requirement beyond the extent has none.

`role`, `instance`, `async` and `calleeAllocated` are M's `kind` and those keys of the requirement,
`declaring` is the address of the protocol, `declaration` that of the requirement and `index` its index.
`from` is the address of the pointer slot. What it holds depends on the role:

| Role | What the pointer slot holds |
| --- | --- |
| `method`, `init`, `getter`, `setter`, `readCoroutine`, `modifyCoroutine` | F §3, with the declaration of the requirement |
| `baseProtocol` | `witnessTable`, a local address, which must be a multiple of 8 (`misalignedAddress`), or `symbol` |
| `associatedType` | a local address with bit 0 set. `typeName` is that address without the bit. The scan of M §5 must succeed there and give at least one character or reference. Anything else, a symbol included, is `associatedTypeForm` |
| `associatedConformance` | a local address with bit 0 set. `typeName` is that address without the bit; 6 bytes are mapped there as one range: `0xff`, `0x07` or `0x08`, and a direct reference that is not zero, to `accessor`, a code address (F §3.2). Anything else, a symbol included, is `associatedConformanceForm` |

For the last three an *empty* slot is settled first, and a slot that does not resolve by M §4.2 has that
reason. A requirement that M declines gives a slot without `role`, `unknown` with M's reason.

**Patterns of imported protocols.** A table that is `unknown` with `importedProtocol`, of a conformance with
`genericWitnessTable`, stays `unknown` and has no slots: which requirement a word is for stands in the image of the
protocol. Its descriptor still states how many words the pattern has. With `w` that u16 at `q` and
`privateWords` as above, the table has `privateWords` and, when every check holds, `words`: one row for each word
`index` from 1 to `w` − 1, with its `address`, `t` + 8 × `index`, and `content` with the keys of §6 (`reason` when
the word cannot be read). A row has no `role`, and its `index` is the number of the word, not that of a
requirement. `null` says that the pattern holds nothing there and nothing else: the instantiator can fill the word.
Word 0 has no row. The private words are not in the image and have no rows. With `w` = 1 there is no `words`.

`w` cannot be compared with the number of requirements, so the first of these that holds leaves `words` out and
stands in `wordsReason`:

| `wordsReason` | When |
| --- | --- |
| `extent` | the descriptor does not state `w` as above, or `w` is 0; no `privateWords` either |
| `misalignedAddress` | `t` is not a multiple of 8 |
| `unmappedAddress` | the 8 × `w` bytes at `t` are not mapped as one range |
| `outsideSection` | no one section of a segment other than `__TEXT` holds them |
| `tableOverlap` | another table of the document starts behind `t` and before `t` + 8 × `w`, or the extent of a proven table meets that range |
| `wordLimit` | with the words of this table, the document would have more than 65,536 words, or their symbols more than 4,194,304 bytes; tables are taken in the order of the conformances |

A stated size that passes these checks is still only stated. A table without `genericWitnessTable` states none.

**At run time.** A conformance with the trait `resilientWitnesses` has a table of the kind `runtimeWitness`;
`address` is that of the conformance. It is `unknown` when F has `resilientWitnesses:` in `declined`, with F's
reason, and else with `repeatedRequirement` when the `requirement` of two elements has the same `index` or the
same `symbol`. It has `unread` with `requirementDefaults` unless the protocol is one of the image and each of its
requirements has an element: the runtime takes the others from the defaults of the protocol. It has a slot for each element of F's `resilientWitnesses`, with what that holds; `from` is its
address. When its `requirement` has an `index`, the offset is 8 × (`index` + 1), and `role`, `instance`, `async`,
`calleeAllocated`, `declaring`, `declaration` and `index` are as above. These are entries, not words.
Otherwise the offset is not known.
When `requirement` has a `symbol`, that is `declarationSymbol` and the reason is `importedProtocol`; else the
reason is why the element is declined.

**Witnesses that are data.** F leaves out, on purpose, each stored pair whose requirement is a base protocol,
an associated type or an associated conformance: a symbol that ends in `Tb`, `Tl` or `Tn`, or a requirement of
kind 0, 7 or 8 of a protocol of the image. The function map has no row for them; they stand here. Each is a slot
of the `runtimeWitness` table with `from` the address of the pair. `role` is `baseProtocol`, `associatedType` or
`associatedConformance`. An imported requirement is `declarationSymbol`, with no offset and the reason
`importedProtocol`. A requirement of the image has `declaring`, `declaration` (the address of its descriptor),
`index` and the offset 8 × (`index` + 1). The second word of the pair is a relative pointer; where it leads is
read as the word of a table with that role (above): `typeName`, and for a conformance `accessor`, and `target`;
a base protocol witness without bit 0 is a witness table. `nullReference` when the word is 0,
`unmappedAddress` when nothing is mapped where it leads. `accessor` is an address only: nothing is said about
what the function returns. These pairs count for `repeatedRequirement` and for `requirementDefaults` like the
elements of F.

In either table a requirement that M declines gives a slot without `role`, `unknown` with M's reason and without a
content, whatever stands in the word; `offset`, `declaring`, `declaration` and `index` stay.

## 5. Value witness tables

A value witness table is found from the metadata of a struct or enum (§2), at the pointer slot in front of
the address point, and from the pattern of a generic struct or enum. Such a descriptor has, at the first
address behind its fixed part, two direct references, which M §7.1 steps over; the second leads to the pattern, whose
fourth word is an indirectable reference (M §4) to the table. They are not read when M declined
`trailing:unrecognizedFlags`.

`valueWitnessTable`, the address of a table, or `valueWitnessSymbol` of a type says what its pattern leads
to when it is generic, and what its metadata leads to otherwise. The table that metadata of a generic type
leads to is a table of the document, too, but no key of the type. A class has neither key.

`valueWitnessReason` is for generic types only, the first of these that fails: the two references are mapped
as one range (`unmappedAddress`); the pattern is at a multiple of 4, an address below 0 included
(`misalignedAddress`); its 16 bytes are mapped as one range (`unmappedAddress`); the fourth word resolves (the reason of M §4); then the checks
below. A second reference or a fourth word of zero ends the search with none of the three keys.

| Check | Otherwise |
| --- | --- |
| The address is a multiple of 8. | `misalignedAddress` |
| 88 bytes are mapped, 112 with the flag `0x200000`. | `unmappedAddress` |
| The flags have no bits but `0x03fb00ff`; the low eight bits are one less than a power of two. | `valueWitnessFlags` |
| Without the flag `0x400000`, the stride is the size rounded up to the alignment, and at least 1. | `valueWitnessStride` |
| Each pointer slot of the table below holds a function or a symbol by F §3, as a declaration that is not async. | `valueWitnessFunction` |

| Offset | `role` | Offset | `role` |
| --- | --- | --- | --- |
| `0x00` | `initializeBufferWithCopyOfBuffer` | `0x30` | `getEnumTagSinglePayload` |
| `0x08` | `destroy` | `0x38` | `storeEnumTagSinglePayload` |
| `0x10` | `initializeWithCopy` | `0x58` | `getEnumTag`, only with the flag `0x200000` |
| `0x18` | `assignWithCopy` | `0x60` | `destructiveProjectEnumData`, only with that flag |
| `0x20` | `initializeWithTake` | `0x68` | `destructiveInjectEnumTag`, only with that flag |
| `0x28` | `assignWithTake` | | |

Each such address is one table of the kind `valueWitness`, however many types lead to it; `types` lists their
descriptors, ascending, each once. The address is the address point, and nothing of the table stands in front of
it. `end` is behind its 88 or 112 bytes, as the flags state. It is `provisional` with the flag `0x400000`. The
keys `size` and `stride` are the eight bytes at `0x40` and `0x48`, `flags` and `extraInhabitants` the u32 at
`0x50` and `0x54`. It has a slot for each of its 11 or 14 words, with `from` its address. Besides the roles
above, the word at `0x40` has the role `size`, at `0x48` `stride` and at `0x50` `flagsAndExtraInhabitantCount`:
the flags in the low half of one integer, the count in the high half.

## 6. Content

Every slot has one `content`. It is decided by the word alone, in this order. The first that applies holds.

| `content` | When | Keys |
| --- | --- | --- |
| `import` | M §4.2 resolves the word to an imported symbol | `symbol` |
| `function` | it resolves to a local *function entry* | `function`, and those of F §3 |
| `local` | it resolves to any other local address | `target` |
| `unknown` | M §4.2 fails with another reason than `slotNotAFixup`, or with that one while the opcodes state a fixup less than 8 bytes from the start of the word | the reason is that one |
| `null` | the word is empty | `empty` |
| `integer` | any other | `value`, the eight bytes as one unsigned integer |

A function entry is a code address of F §3.2. Two 32-bit fields in one word are one slot with one `integer`, or
`null` when both are zero.

A role can ask for more than the word says: a method slot (F §3, with the declaration), a requirement (§4) and
an operation of a value witness table (§5). There these rules decide what a local address is. An async
declaration makes a function of an async record. What the rule refuses, an integer included, has the content
`unknown` with the rule's reason; an integer in such a role is `slotNotAFixup`. A local address that a
requirement accepts as data keeps `local` and its `target`, with the keys of §4.

A slot that is not a word (a runtime table, or without an offset) has the content of what it holds:
`function`, `import`, `null` when empty, or `unknown` when declined.

## 7. Document

```
document  kind! schemaVersion! model! metadataModel! functionModel! pointerModel! image! sections! counts! types!
          tables! slots!
counts    types! tables! slots!
type      address! kind! metadata reason valueWitnessTable valueWitnessSymbol valueWitnessReason runtimeName
          runtimeNameReason runtimeNameDetailReason privateDiscriminator enclosingPrivateDiscriminator enclosing
table     address! kind! state! reason provisional dynamic unread start end type typeSymbol typeName chain chainBroken
          outside conformance protocol protocolSymbol privateWords types size stride flags extraInhabitants words wordsReason
word      index! address! content! reason function symbol target value empty
slot      table! tableKind! state! reason provisional offset role index declaring declaration declaringSymbol declarationSymbol
          implementing instance async calleeAllocated from! content! function asyncRecord contextSize symbol target value
          empty witnessTable typeName accessor
```

| Key | Value |
| --- | --- |
| `metadataModel`, `image` | as M writes `model` and `image`, but for `pointers`; `functionModel` is F's `model` |
| `pointerModel` | `swift-metadata-pointer-v2`, also for an image with chained fixups; `functionModel` stays `swift-function-map-v1` |
| `pointers` of `image` | as the static data contract ([SWIFT_STATIC_DATA_CONTRACT.md](SWIFT_STATIC_DATA_CONTRACT.md) §7) writes them: the `encoding` can be `opcodes`, and `declined` says that no slot of the image was read, and why |
| `sections` | M's objects for `__swift5_types`, `__swift5_types2`, `__swift5_protos` and `__swift5_proto`, so that a record which M declined is seen |
| `types` | one object for each object of M's `types`, in its order; `metadata` lists the address points, ascending; the last six keys are of classes only (§3.5) |
| `state` of a table | `proven`, or `unknown` with `reason`. An `unknown` table has no other keys than `address`, `kind`, `state`, `reason`, and those of its identity: `type`, `chain`, `chainBroken` and `outside` of a class table; `conformance` and those of the protocol and the type of a witness table, and `privateWords`, `words` and `wordsReason` of a pattern of §4 |
| `start` | of a table of the kind `class`, where the metadata begins. Any other table begins at `address` |
| `end` | of the kinds `class`, `protocolWitness` and `valueWitness` |
| `provisional` | of a table: true, or left out; of a slot: as of its table |
| `unread` | of a proven table: what of the running table has no row of its own, sorted. `outsideMethods` (§3.2), `requirementDefaults` and `requirementsBeyondEnd` (§4) |
| `chainBroken` | true, or left out (§3.2) |
| `dynamic` | of a proven table: what the runtime does, sorted. `genericClass`, `incompleteMetadata` (`singletonInitialization`) and `resilientSuperclass` when a class of the chain has that trait; `genericWitnessTable` and `resilientWitnesses` for a conformance with that trait; `incompleteValue` for the flag `0x400000` |
| `type`, `chain` | of a table of a class: the descriptor, and those of the classes behind it in the chain, in its order. The superclass is the first of `chain`; without one it is `outside`, if any |
| `conformance` | of a witness table: its descriptor |
| `protocol`, `protocolSymbol` | the `address` or else the `symbol` of M's reference record `protocol` |
| `type`, `typeSymbol`, `typeName` | of a witness table: the `address`, else the `symbol`, else the `name` of M's reference record `type`; none when it has none. The `typeName` of a slot is that of §4 |
| `state` of a slot | `proven` when it has an offset and its `content` is not `unknown`; otherwise `unknown` |
| `reason` of a slot | why it has no offset; when it has one, why what it holds is declined |
| `offset` | from the address point, a signed integer |
| `function`, `asyncRecord`, `contextSize`, `symbol` | as in F §3 |
| `target` | the local address, as resolved |
| `empty` | true when the word or pointer slot is empty |
| `counts.types` | an object from `metadata`, or the reason, to the number of types, for those that occur |
| `counts.tables`, `counts.slots` | an object from each kind of table that `tables` has to an object with `proven` and `unknown`, both written also when 0 |

`tables` are ordered by address, then kind, then `conformance`; `slots` by table and its kind, then offset as a
number, those without one last, then `from`. An `unknown` table has no slots. Limits are those of M §3.1, where
an item is an element of any list in the document. What version 4 adds with a bound of its own, the
`words` of tables (§4) and the keys of §3.5, does not count: an image that version 3 read is not refused for them.

**Lines.** The command can also write JSON lines, each one object in the form of M §12.1: first one with `row`
`image` that holds every key of the document but the three lists, then one for each element of `types`,
`tables` and `slots`, in this order, with `row` `type`, `table` or `slot` and with `image`, the UUID, if any.

## 8. Checks

1. **Toolchain truth.** Owned sources of classes, protocols and values are each compiled at `-Onone`, `-O` and
   `-Osize`. The compiler's IR and the linker map of the unstripped twin give every table and what stands at
   each of its offsets, without a reader. Every proven slot must agree, and the extent of every proven table.
   For every setting the fixtures' README states, by kind of table, the slots that are right, wrong and unknown,
   and the tables that were not found.
2. **Two readers** give the same bytes for every fixture, every case and a table of changed copies.
3. **Cases.** Hand-made changes of small images break each check of §2 to §5 once and list the rows that
   this contract calls for.
4. **Symbols are not evidence**, as in M.
5. **Accounting.** The counts agree with the lists. Every word of every proven table with an `end` has
   exactly one slot.
