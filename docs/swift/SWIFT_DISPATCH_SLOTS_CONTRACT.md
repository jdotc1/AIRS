# Swift dispatch slots: reader contract

Swift code calls a method of a class, a requirement of a protocol and the basic operations of a value
through a table: it loads a function from a fixed offset in the class metadata, the witness table or the
value witness table. A stripped image keeps these tables and loses their names. This contract says how
AIRS finds the tables that the image holds and what stands at each offset.

- Document kind `airs.swift-dispatch-slots`, schema 1, model `swift-dispatch-slots-v1`.
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M here, and
  on [SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F. The image and its
  refusals, limits, pointers and the form of a document are those of M. What an entry of a table holds,
  and the methods, overrides and witnesses that descriptors list, are those of F. An image that M or F
  refuses is refused here with the same code.
- Layout authority: `include/swift/ABI/{Metadata,MetadataValues}.h` and `ValueWitness.def` at
  `swift-6.4.4-RELEASE`, confirmed against compiler output for the owned fixtures.
- Two readers implement it without sharing code. For any input, both must give the same document bytes
  or the same refusal code, unless one of them refuses with `workLimit` (M §3.1).

"Slot" here is an entry of a dispatch table. "Pointer slot" is that of M §4.1; it is *empty* when it is
eight mapped zero bytes.

## 1. What a row means

1. A proven slot says: in the file, at this offset of this table, stands this entry, and it is the
   entry of this method, requirement or operation. It does not say that a given call uses the table,
   or that the slot is ever used.
2. The runtime builds some tables from a descriptor when the program runs. They have no address in the
   image; their rows are taken from the descriptor and say so by the kind of the table (`runtimeClass`,
   `runtimeWitness`).
3. A table is `provisional` when the image holds it and the runtime completes or copies it before use.
   Its rows say what the file holds.
4. Dead methods leave a slot that leads to a function of the runtime, such as `swift_deletedMethodError`.
   The linker merges equal functions, so one function can stand in slots that have nothing to do with
   each other. A slot is identified by its table and offset, never by its function.
5. A wrong answer is worse than none. What is not certain is `unknown`, with a reason, and stays in the
   counts.
6. Not read: tables without a descriptor that leads to them (specialized witness tables among them), the
   words in front of a witness table, conformance tables and the value witness table in front of class
   metadata, foreign class metadata, default overrides, and the requirements that a runtime witness
   table takes from the defaults of its protocol (F `defaults` lists those). M follows pointers only by
   chained fixups: in an image without them no metadata is found.

## 2. Metadata

The metadata of a type is found by the pointer slots that lead to its descriptor. Every pointer slot of
every chain of the image is tried. One at `s` that resolves to the address of an object of M's `types`
gives a candidate, and the candidate is metadata of that type when every check holds.

**Classes.** The address point is `a = s - 64`. A class with the trait `resilientSuperclass` has no
candidates: the runtime builds its metadata.

- `a` is a multiple of 8, and the 80 bytes at `a` are mapped as one range, not in `__TEXT`.
- The pointer slot at `a` resolves.
- The one at `a + 32` resolves to a local address of which bit 1 is set and bit 0 clear.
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
descriptor and the reason of §2, `severalMetadata` or `notFound`: the image holds or should hold its table,
and this model did not find it.

A table is `unknown` with the first reason that applies:

| Reason | When |
| --- | --- |
| `chain` | a class stands in its own chain, or M declined the superclass of a class of the chain |
| `notLocated` | F's list `declined` of a class of the chain has an item that begins with `tables:`, `resilientSuperclass:`, `completion:`, `methods:` or `overrides:` |
| `defaultOverrides` | the table is a `runtimeClass`, and a class of the chain has the trait `defaultOverrideTable` |
| `superclassDisagrees` | the table is a `class`, the pointer slot at `a + 8` is not empty, and it does not lead to what the chain says: metadata of the next class; where the chain ends, an imported symbol; and where `outside` begins with `So`, an Objective-C class, an imported symbol or any local address |
| `methodOutsideMetadata` | the table is a `class`, and a slot of §3.3 with an offset does not lie in the bytes from 80 to `z - p` |
| `methodsOverlap` | two slots of §3.3 have the same offset |

A `class` table is `provisional` when a class of the chain has the trait `singletonInitialization` or
`generic`.

### 3.3 Slots

A table has one slot for each entry of F's `methods` of each class `c` of the chain. Its offset is
8 × (`methodTableOffset` of `c` + `index`). When `c` or a class behind it in the chain has the trait
`resilientSuperclass`, only the runtime knows the offset: it is left out, and the reason is
`resilientSuperclass`.

`role`, `instance`, `async` and `calleeAllocated` are `kind` and those keys of the method, `declaring` is the
address of `c`, `declaration` that of the entry of `methods` and `index` its index. What the slot holds is

- in a `class` table with an offset: what the pointer slot at `a` + offset holds by F §3, with the
  declaration of the method. `from` is its address;
- otherwise: what the override holds that stands in the first class of the chain, in front of `c`, with
  this entry as its `method`; without one, what the entry of `methods` holds. `from` is the address of
  that override or entry.

One more slot stands for each symbol that is the `method` of an override whose `class` has a `symbol`, in
any class of the chain. It holds what that override holds in the first class of the chain that has one,
there the first one; `from` is its address. It has no offset, the reason `outsideImage`,
`declaringSymbol` and `declarationSymbol` with the symbols of `class` and `method`, and no `role`. An
override whose `method` has no symbol gives none.

## 4. Witness tables

**In the image.** An object of M's `conformances` with `witnessTable` has a table of the kind
`protocolWitness` at that address `t`. It is `unknown` when F lists no witnesses for it because a check of
F §6 fails; the reason is F's, without `witnesses:`. Otherwise it has a slot for every requirement of the
protocol, at 8 × (`index` + 1), and `end` is `t` + 8 × (1 + the number of requirements), also for a protocol
that has none. The slot at 0 leads to the conformance and is not listed. The table is `provisional` when
the conformance has the trait `genericWitnessTable`.

`role`, `instance`, `async` and `calleeAllocated` are M's `kind` and those keys of the requirement,
`declaring` is the address of the protocol, `declaration` that of the requirement and `index` its index.
`from` is the address of the pointer slot. What it holds depends on the role:

| Role | What the pointer slot holds |
| --- | --- |
| `method`, `init`, `getter`, `setter`, `readCoroutine`, `modifyCoroutine` | F §3, with the declaration of the requirement |
| `baseProtocol` | `witnessTable`, a local address, which must be a multiple of 8 (`misalignedAddress`), or `symbol` |
| `associatedType` | a local address with bit 0 set. `typeName` is that address without the bit. The scan of M §5 must succeed there and give at least one character or reference. Anything else, a symbol included, is `associatedTypeForm` |
| `associatedConformance` | a local address with bit 0 set. `typeName` is that address without the bit; 6 bytes are mapped there as one range: `0xff`, `0x07` or `0x08`, and a direct reference that is not zero, to `accessor`, a code address (F §3.2). Anything else, a symbol included, is `associatedConformanceForm` |

For the last three an *empty* slot is settled first, and a slot that does not resolve by M §4.1 has that
reason. A requirement that M declines gives a slot without `role`, with M's reason.

**At run time.** A conformance with the trait `resilientWitnesses` has a table of the kind `runtimeWitness`;
`address` is that of the conformance. It is `unknown` when F has `resilientWitnesses:` in `declined`, with F's
reason. It has a slot for each element of F's `resilientWitnesses`, with what that holds; `from` is its
address. When its `requirement` has an `index`, the offset is 8 × (`index` + 1), and `role`, `instance`, `async`,
`calleeAllocated`, `declaring`, `declaration` and `index` are as above. Otherwise the offset is not known.
When `requirement` has a `symbol`, that is `declarationSymbol` and the reason is `importedProtocol`; else the
reason is why the element is declined.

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
as one range (`unmappedAddress`); the pattern is at a multiple of 4 (`misalignedAddress`); its 16 bytes are
mapped as one range (`unmappedAddress`); the fourth word resolves (the reason of M §4); then the checks
below. A second reference or a fourth word of zero ends the search with none of the three keys.

| Check | Otherwise |
| --- | --- |
| The address is a multiple of 8. | `misalignedAddress` |
| 88 bytes are mapped, 112 with the flag `0x200000`. | `unmappedAddress` |
| The flags have no bits but `0x03fb00ff`; the low eight bits are one less than a power of two. | `valueWitnessFlags` |
| Without the flag `0x400000`, the stride is the size rounded up to the alignment, and at least 1. | `valueWitnessStride` |
| Each pointer slot of the table below holds a function or a symbol by F §3, as a declaration that is not async. | `valueWitnessFunction` |

| Offset | `role` |
| --- | --- |
| `0x00` | `initializeBufferWithCopyOfBuffer` |
| `0x08` | `destroy` |
| `0x10` | `initializeWithCopy` |
| `0x18` | `assignWithCopy` |
| `0x20` | `initializeWithTake` |
| `0x28` | `assignWithTake` |
| `0x30` | `getEnumTagSinglePayload` |
| `0x38` | `storeEnumTagSinglePayload` |
| `0x58` | `getEnumTag`, only with the flag `0x200000` |
| `0x60` | `destructiveProjectEnumData`, only with that flag |
| `0x68` | `destructiveInjectEnumTag`, only with that flag |

The size stands at `0x40`, the stride at `0x48` (eight bytes each), the flags at `0x50` and the number of
extra inhabitants at `0x54` (u32 each). They are keys of the table, not slots.

Each such address is one table of the kind `valueWitness`, however many types lead to it; `types` lists
their descriptors, ascending, each once. `end` is behind its 88 or 112 bytes. It is `provisional` with the
flag `0x400000`. Its slots have `role`, `offset`, `from` and
what they hold.

## 6. Document

```
document  kind! schemaVersion! model! metadataModel! functionModel! pointerModel! image! counts! types! tables! slots!
counts    types! tables! slots!
type      address! kind! metadata reason valueWitnessTable valueWitnessSymbol valueWitnessReason
table     address! kind! state! reason provisional start end type chain outside conformance protocol types size stride flags
          extraInhabitants
slot      table! tableKind! state! reason offset role index declaring declaration declaringSymbol declarationSymbol instance
          async calleeAllocated from! function asyncRecord contextSize symbol empty witnessTable typeName accessor
```

| Key | Value |
| --- | --- |
| `metadataModel`, `pointerModel`, `image` | as M writes `model`, `pointerModel` and `image`; `functionModel` is F's `model` |
| `types` | one object for each object of M's `types`, in its order; `metadata` lists the address points, ascending |
| `state` of a table | `proven`, or `unknown` with `reason`. An `unknown` table has no other keys than `address`, `kind`, `state`, `reason`, and `type` or `conformance` and `protocol` |
| `start` | of a table of the kind `class`, where the metadata begins. Any other table begins at `address` |
| `end` | of the kinds `class`, `protocolWitness` and `valueWitness` |
| `provisional` | true, or left out |
| `type`, `chain` | of a table of a class: the descriptor, and those of the classes behind it in the chain, in its order |
| `conformance`, `protocol` | of a witness table: the descriptors; `protocol` is left out when it is not in the image |
| `state` of a slot | `proven` when it has an offset and what it holds is not declined; otherwise `unknown` |
| `reason` of a slot | why it has no offset; when it has one, why what it holds is declined |
| `function`, `asyncRecord`, `contextSize`, `symbol` | as in F §3 |
| `empty` | true when the word or pointer slot is empty |
| `counts.types` | an object from `metadata`, or the reason, to the number of types, for those that occur |
| `counts.tables`, `counts.slots` | an object from each kind of table that the list has to an object with `proven` and `unknown`, both written also when 0 |

`tables` are ordered by address, then kind, then `conformance`; `slots` by table and its kind, then offset, those without one
last, then `from`. An `unknown` table has no slots. Limits are those of M §3.1, where an item is an element of
any list in the document.

**Lines.** The command can also write the document as JSON lines. Each line is one object in the form of
M §12.1: first one with `row` `image` that holds every key of the document but the three lists, then one
for each element of `types`, `tables` and `slots`, in this order, with `row` `type`, `table` or `slot` and
with `image`, the UUID, when there is one.

## 7. Checks

1. **Toolchain truth.** Owned sources of classes, protocols and values are each compiled at `-Onone`, `-O`
   and `-Osize`. The compiler's IR and the linker map of the unstripped twin give every table and what
   stands at each of its offsets, without a reader. Every proven slot must agree. For every setting the
   fixtures' README states, by kind of table, the slots that are right, wrong and unknown, and the tables
   that were not found.
2. **Two readers** give the same bytes for every fixture, every case and a table of changed copies.
3. **Cases.** Hand-made changes of small images break each check of §2 to §5 once and list the rows that
   this contract calls for.
4. **Symbols are not evidence**, as in M.
5. **Accounting.** The counts agree with the lists.
