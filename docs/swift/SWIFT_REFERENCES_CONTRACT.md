# Swift references: reader contract

A tool that writes a record of an image again takes the record's bytes and replaces only its references
by expressions against the labels of their targets. It need not understand the kind. This document states,
record by record, every place to replace, and whether that list is all of them.

- Document kind `airs.swift-references`, schema 1.
- Reader model `swift-references-v2`; pointer model `swift-metadata-pointer-v2`.
- It uses [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M: image (§2),
  refusals, pointer slots (§4), text (§5) and the limits of §3.1.
- Layout authority: `include/swift/ABI/{Metadata,MetadataValues,GenericContext}.h` at `swift-6.4.4-RELEASE`
  and `docs/ABI/Mangling.rst`.
- Reference reader: `scripts/swift_references_reference.py`. It does not run any byte of the image.

## 1. What a record states

A **record** is the bytes from `address` to `end`. Every one of them is exactly one of

| Class | Meaning |
| --- | --- |
| value | copy it |
| reference | has a row in `references` |
| zero at run time | in `zero`: the file holds zero and the runtime writes there; write zero |
| not read | in `notRead`: nothing is said about it |

The layout claims bytes. **A byte that no claim covers is not read**, so a part that the reader steps over
or does not know is not read without a rule that says so.

`complete` is true only when all of this holds; otherwise `reasons` says which does not.

| Condition | Reason |
| --- | --- |
| The kind's layout is stated (§2), not observed. | `observedLayout` |
| The record has an `end`: every part that decides its length is known. | `noEnd:<why>` |
| No byte is not read. | `notRead` |
| Every reference has a target that lies in the memory of a segment, or an imported symbol; a slot that a reference goes through resolves. | `unresolved` |
| Every fixup slot of the image that overlaps the record has a row. | `unclaimedFixup` |
| No other record shares a byte with it. | `overlap` |
| The record's bytes are mapped (M §2). | `unmapped` |
| The record's address is a multiple of the alignment it states. | `misaligned` |
| Every fixup of the **image** is known (§3.2). | `fixupsNotRead` |

Without an `end` the record keeps the rows of the part that was read, and claims nothing behind it.

`complete` holds against the same versions of the libraries that the image was linked with: offsets, counts and
hashes of their declarations are values.

`complete` is about the places **inside** the record. Who refers to it is a filter on `address` and
`targetRecord` over the records listed. It is not transitive. A record that is not listed is unknown, not
free of references.

**One record per start.** Two walks that reach one address with one kind give one record. With two kinds,
the one with the lower name in byte order stands, has `twoKinds:` with the names of all of them in that order,
separated by commas, and is not complete. The image is then read again with that settled, so that nothing of the
reading of another kind remains and the order of reading changes nothing. A pass can uncover the next such
address; the image is read at most 8 times, and one whose eighth reading still finds a new one is refused with
`documentLimit`. A given root (§1.1) does not take part:
the given one has `twoKinds`. The limit of the bytes of strings (§4) is of
the document: a reading that is made again is not held to it. Records that share bytes, as a name that is the
tail of another would, are all not complete (`overlap`): a consumer may write a byte once only, and this
document does not choose the owner. A record that many others refer to is one record with many referrers,
which is no overlap.

### 1.1 Roots from a consumer

A consumer that knows more records from its own analysis of the code names them with `--roots FILE`, a JSON
list of `{"address": "0x…", "kind": …}`, or an object with that list as `roots` and with `source`, a string of
up to 256 characters that says what made the list; the document repeats it as `rootsSource`. A file of another
form refuses the image with `rootsRefused`. The
roots are read in the order of the file, after everything the image itself leads to. A record that exists
only because of them, whether named or reached from a named one, has `root: "given"`: that it is a record
rests on the consumer, and `complete` says only that this layout, read there, leaves nothing out.

Somebody else's analysis is sometimes wrong. A root that cannot be a record is listed in `rootsDeclined` with
the first of these that holds, and the others are read:

| `reason` | |
| --- | --- |
| `unknownKind` | the kind is not one of §2 |
| `unmapped` | the address is not in the mapped bytes |
| `outsideSections` | it is in no section |
| `duplicateKind` | a record of another kind starts there |
| `noLength` | a `metadataExtraData` that no pattern read before it names: only a pattern states its length |
| `limit` | what it leads to would pass the limits of §4; none of it is listed |

**A root does not spoil what the image states.** Where a given record shares bytes with one that is not given,
only the given one has `overlap`. Where a given record leads to a record that is not given as another kind,
the given one has `twoKinds`. A row of a record that is not given names no given record in `targetRecord`.
So the records and rows that the image states are those of the document without roots. Records read in a gap
(§2.23) come after the roots, and a root can change them.

`scripts/swift_reference_roots.py IMAGE STATIC_DATA` writes such a file from a static data document in lines
([SWIFT_STATIC_DATA_CONTRACT.md](SWIFT_STATIC_DATA_CONTRACT.md)) of the same image, refused otherwise
(`anotherImage`): a `mangledName` root for each proven `typeName` record with an end, and roots of the same names for the proven
`keyPathPattern`, `genericEnvironment` and `asyncFunctionPointer` records. It adds an `opaqueTypeDescriptor` root
for each address of an `unknown` record whose first word has the kind of one and which a `formed` use passes to
the runtime: the first branch within 16 instructions goes through a stub to `swift_getOpaqueTypeConformance` or
`…2` with the address in register 1, or to `swift_getOpaqueTypeMetadata` or `…2` with it in register 2. The reference reader does
not depend on that model.

## 2. Kinds

| Kind | Layout | Source | Alignment |
| --- | --- | --- | --- |
| `conformanceDescriptor` | stated | `TargetProtocolConformanceDescriptor` and its trailing objects, `Metadata.h` | 4 |
| `classDescriptor`, `structDescriptor`, `enumDescriptor` | stated | `Target{Class,Struct,Enum}Descriptor`, their generic context and trailing objects, `Metadata.h`, `GenericContext.h` | 4 |
| `protocolDescriptor` | stated | `TargetProtocolDescriptor`, its requirement signature and requirements, `Metadata.h` | 4 |
| `moduleDescriptor`, `extensionDescriptor`, `anonymousDescriptor`, `opaqueTypeDescriptor` | stated | `Target{Module,Extension,Anonymous,OpaqueType}ContextDescriptor`, `Metadata.h` | 4 |
| `fieldDescriptor`, `associatedTypeDescriptor` | stated | `FieldDescriptor`, `AssociatedTypeDescriptor`, `RemoteInspection/Records.h` | 4 |
| `typeList`, `protocolList`, `conformanceList` | stated | the entries that the runtime reads from the section, `Metadata.h` | 4 |
| `captureDescriptor`, `builtinDescriptor`, `multiPayloadDescriptor` | stated | `CaptureDescriptor`, `BuiltinTypeDescriptor`, `MultiPayloadEnumDescriptor`, `RemoteInspection/Records.h`, and their iteration in `TypeRefBuilder.h` | 4 |
| `keyPathPattern`, `keyPathArgumentWitnesses`, `genericEnvironment` | stated, but see §2.20 | `stdlib/public/core/KeyPath.swift`, `lib/IRGen/GenKeyPath.cpp`, `Metadata.h` | 8, 8, 4 |
| `asyncFunctionPointer` | stated | `AsyncFunctionPointer`, `include/swift/ABI/Task.h`; aligned to 8 by the compiler | 8 |
| `coroFunctionPointer` | stated | `CoroFunctionPointer`, `lib/IRGen/IRGenModule.cpp`; aligned to 8 by the compiler | 8 |
| `importedName` | stated | `TypeImportInfo`, `MetadataValues.h`: strings up to an empty one | 1 |
| `mangledName` | stated | the walk of M §5, `Mangling.rst` (symbolic references) | 2 |
| `cString` | stated | bytes to the first zero byte | 1 |
| `witnessTable` | stated | `TargetWitnessTable`, `TargetProtocolDescriptor` and `TargetGenericWitnessTable`, `Metadata.h` | 8 |
| `metadataCache` | stated | `TargetSingletonMetadataCache`, `Metadata.h` | 8 |
| `structMetadata`, `enumMetadata` | stated | `TargetTypeMetadataHeader`, `Target{Struct,Enum}Metadata`, `Metadata.h` | 8 |
| `valueWitnessTable` | stated | `ValueWitness.def`, `TargetValueWitnessFlags`, `MetadataValues.h` | 8 |
| `resilientClassPattern`, `genericValuePattern`, `genericClassPattern` | stated | `TargetResilientClassMetadataPattern`, `TargetGeneric{Value,Class}MetadataPattern`, `Metadata.h` | 4 |
| `metadataExtraData` | stated | `TargetGenericMetadataPartialPattern`, `Metadata.h` | 8 |
| `classMetadata` | stated | `TargetClassMetadata` and the header in front of it, `Metadata.h`; the extent from `TargetClassDescriptor` | 8 |
| `metaclass` | stated | `objc_class`, objc4 `runtime/objc-runtime-new.h` at `objc4-951.7` | 8 |
| `classData`, `objcMethodList`, `objcIvarList`, `objcPropertyList`, `objcProtocolList`, `objcProtocol` | stated | `class_ro_t`, `method_list_t`, `ivar_list_t`, `property_list_t`, `protocol_list_t`, `protocol_t`, the same file | 8; 4 for a method list of relative entries |
| `objcIvarOffset` | stated | what `ivar_t` points to, the same file | 4; 8 for a Swift class |

Records are reached from the sections `__swift5_types` and `__swift5_types2` of `__TEXT` (entries with the
low two bits 0), `__swift5_protos` (bit 0 clear) and `__swift5_proto`, each entry a relative reference to a descriptor, and from the
references of reached records. A target of a kind that this model does not read is a target and no record.

The sections below are numbered by record: 2.1 conformances, 2.2 types, 2.3 generic parts, 2.4 names, 2.5
protocols, 2.6 other contexts,
2.7 reflection records, 2.8 section lists, 2.9 witness tables, 2.10 type metadata and its initialization,
2.11 value witness tables, 2.12 patterns, 2.13 class metadata,
2.14 Objective-C class data. A reference to a context (a parent, a protocol, a type of a conformance, a symbolic reference with
control `0x01` or `0x02`) makes its target a record when the target is a context of a kind read here, also
when it is reached through a slot of the image.

### 2.1 Conformance descriptor

16 bytes: protocol (reference, bit 0 indirect), type, witness table pattern (reference, may be null: then
value), flags (value). The type word is by flag bits 3–5: 0 direct and 1 through a slot, a type descriptor;
2 direct, the C string of an Objective-C class; 3 through a slot, an Objective-C class. Another kind is not
read and gives `noEnd:typeReferenceKind`. The flag bits are 3–5, 6 `retroactive`, 7, 8–15 the number `c` of
conditional requirements, 16 `resilientWitnesses`, 17 `genericWitnessTable`, 18, 19 `globalActorIsolation`
and 24–31 the number `d` of pack shape descriptors. With any other bit set the record has no `end`
(`noEnd:unrecognizedFlags`).

Behind the 16 bytes, in this order:

1. With `retroactive`, 4: a reference to a context, bit 0 indirect.
2. `c` times 12: flags (value), subject (reference to a mangled name) and a word by bits 0–4 of the flags:
   0, a protocol, bit 0 indirect and bit 1 Objective-C (`tag` holds both); 1, 2, 4, a mangled name; 5 and
   31, value. Another kind leaves the word not read.
3. `d` times 8: value.
4. With `resilientWitnesses`: a count `w` (value), then `w` times a requirement (reference, bit 0 indirect)
   and what satisfies it (direct reference, may be null). Bit 0 of the latter is a tag only for an associated type or
   associated conformance requirement (kinds 7 and 8 of its flags); for an imported requirement it is read as
   one only when the word without it leads to a name in `__swift5_typeref`.
5. With `genericWitnessTable`: two u16 (value), instantiator and private data (direct references, may be null).
6. With `globalActorIsolation`: the actor's type (direct, mangled name) and its conformance (reference,
   bit 0 indirect).

When the bytes that a count stands in are not mapped, the record has `noEnd:unmapped`.

### 2.2 Type descriptors

Flags (value), parent (reference, bit 0 indirect), name (reference to a C string, or with `hasImportInfo`
to an `importedName`), accessor and field descriptor (references, may be null). A struct and an enum have two
more value words, 28 bytes. A class has 44: superclass (reference to a mangled name, may be null), a word
that is a value, or with `resilientSuperclass` a reference to the cache of its bounds, and four value words.

Behind it, in this order, what the type flags (bits 16–31) and the context flags announce: the generic
context (flag `0x80`, §2.3); the resilient superclass (a reference, through a slot for the kinds 1 and 3 of
bits 25–27); foreign initialization (a completion reference) or singleton initialization (cache, incomplete
metadata or resilient pattern, completion); the method table (offset and count, then flags and an
implementation each); the override table (count, then class and method, both bit 0 indirect, and an
implementation); with a resilient superclass and bit 0 of the word at 28, the Objective-C class stub; the
inverted protocol set (flag `0x20`, 2 bytes, structs and enums); the singleton metadata pointer (bit 19 of
the word, not generic, after padding to 4); the default override table of a class (count, then three
references, the middle two readings as in an override).

The type flags read are 0–4, and for a class 6–15. With another, with both initializations, with bits 8–15
of the word or with an inverted set on a class, the record has no `end` (`noEnd:unrecognizedFlags`). A
generic type with prespecializations has none (`noEnd:prespecialized`). Padding is value when zero and not
read otherwise.

### 2.3 Generic context

Instantiation cache and default pattern (references), then four u16: parameters, requirements, key arguments
and flags; one byte per parameter, padding, 12 bytes per requirement (flags value, subject a mangled name,
and the word as in §2.1). With flag 1 two u16 and 8 bytes per pack. With flag 2 the protocol set, one count
per set bit, padding and the requirements up to the last count. With flag 4 a count and a u32 each. Another
flag gives `noEnd:genericFlags`.

### 2.4 Mangled name

A mangled name is aligned to 2, with or without a reference in it. An associated type witness and a default
reach a name by a pointer with bit 0 set, and the runtime tells a name from other things by that bit
(`stdlib/public/runtime/Metadata.cpp`), so a name at an odd address is read wrongly and the process crashes.
The compiler aligns every name to 2 (`lib/IRGen/GenReflection.cpp`).

The record is the walk of M §5: characters and `0xff` padding are value, a byte `0x01`–`0x17` is value and
the 4 bytes behind it are a reference, and the zero byte that ends the walk is the last byte. The 4 bytes of
a reference may be zero and do not end the name. Control byte `0x02` is through a slot; `0x01`, `0x07`,
`0x08`, `0x09`, `0x0a`, `0x0b` and `0x0c` are direct; for another one the 4 bytes are not read. A byte
`0x18`–`0x1f` starts 8 bytes that are not read. A walk that leaves the mapped bytes or passes the limit of
M §5 has no `end`.

The section `__swift5_reflstr` is read through as well: strings one behind another, zero bytes between two
of them belonging to no record. `__swift5_typeref` is **not** read through: the compiler puts other records,
such as the generic environments of key paths, between the mangled names, and nothing says where one
begins. A mangled name that only code refers to is therefore not listed, so its references are unknown.

### 2.5 Protocol descriptor

Flags (value), parent, name (C string), the numbers `s` of requirements in the signature and `p` of protocol
requirements, and the associated type names (C string, may be null): 24 bytes. Then `s` requirements of 12
bytes as in §2.3 and `p` times flags (value) and a default implementation (direct reference, may be null;
bit 0 is the tag of a mangled name for the requirement kinds 7 and 8 only). Of the context flags only the kind and bit 6 are read, of the kind's flags
bits 16–23; another bit gives `noEnd:unrecognizedFlags`.

### 2.6 Other contexts

Flags (value) and parent (reference, may be null), then by kind:

| Kind | Behind the parent | Flags read besides the kind and bit 6 |
| --- | --- | --- |
| module | name (C string) | none |
| extension | extended context (mangled name), generic context | generic |
| anonymous | generic context, mangled name | generic, bit 16: the mangled name is there |
| opaque type | generic context, `n` mangled names, 2 bytes of inverted protocols | generic, bit 5: the set is there; bits 16–31 are `n` |

The generic context (flag `0x80`) is §2.3 without the cache and the default pattern. Another flag gives
`noEnd:unrecognizedFlags`.

### 2.7 Reflection records

The records of `__swift5_fieldmd` and of `__swift5_assocty` stand one behind another, and both sections are
read through; a type descriptor also leads to its field descriptor.

A field descriptor is the type's mangled name and its superclass's (references, may be null), two u16 (kind,
size of a field record) and a count (value), then per field flags (value), the mangled type and the name (a C
string), both may be null. An associated type descriptor is the mangled names of the conforming type and of
the protocol, a count and a record size (value), then per type its name (C string) and the mangled name of
what stands for it. A record size other than 12 and 8 gives `noEnd:recordSize`.

### 2.8 Section lists

A list record is a whole section: `typeList` of `__swift5_types` or `__swift5_types2`, `protocolList` of
`__swift5_protos`, `conformanceList` of `__swift5_proto`. Each entry is a reference of 4 bytes: of types
and protocols to a context, bit 0 indirect (a type entry with bit 1 set is not read); of conformances to a
conformance descriptor, direct.

**Adding and dropping entries.** The list has no count, no terminator and no key: the runtime takes the
number of entries from the size of the section, which the load commands state. To **drop** an entry, leave
its 4 bytes out and make the section smaller by 4; do not write zero, which is no null here. To **add** one,
make the section larger by 4. Each word is a distance from its own place, so after either change every entry
that moved is computed again from its row, never copied. The size stays a multiple of 4. A descriptor that
no entry names does not exist for a lookup by name or for a conformance test at run time, and a dropped
descriptor that an entry still names leaves a reference without a target. The layout states no order of
entries; a consumer that keeps the order changes the least.

### 2.9 Witness table

The third word of a conformance descriptor leads to its witness table, which with `genericWitnessTable` is the
pattern from which the runtime makes the table it uses. The record is 8-byte words. Its length:

- with `genericWitnessTable`, the number of words that the descriptor states (§2.1, point 5); 0 words and a
  table is `noEnd:noWordCount`;
- else 1 + the number of requirements that the protocol descriptor states. A protocol of another image states
  nothing here: `noEnd:importedProtocol`. A reference to a protocol that does not resolve, or that leads to no
  protocol descriptor, is `noEnd:protocolUnresolved`.

The distance to the next symbol or record is never a length. A table without `end` has the row of word 0 alone.
`noEnd:wordsBeyondRequirements`: a pattern states more words than the protocol has requirements and 1.
`noEnd:twoShapes`: the descriptors that name one table state different lengths or protocols.

A word with a fixup is a reference (`absolute` or `bind`). Of the requirement of an associated type or an
associated conformance, bit 0 marks a mangled name: it is the `tag`, and the name is a record. With a protocol
of another image the requirement is not known; an odd address in `__TEXT,__swift5_typeref` is then read so, and
any other word has no tag. A word without a fixup is value when it is zero, as a requirement that the
instantiator fills in the copy is, and else not read.
At run time the runtime may write the resolved type over an associated type word in memory. The file holds
the reference, so a copy writes the reference.

### 2.10 Type metadata and its initialization

A type descriptor with singleton initialization (§2.2, not generic) leads to its cache, `metadataCache`, two
words that the runtime writes, and for a struct or an enum to its incomplete metadata; a class with a
resilient superclass to a `resilientClassPattern` instead. Completion functions are targets only, and so is
the completion function of foreign initialization. Class metadata is not one of the kinds of this section.

`structMetadata` and `enumMetadata` are the metadata of a struct or an enum that is not generic, complete or
incomplete. Besides those that a descriptor with singleton initialization names, they are found where an
8-byte word holds the metadata kind, `0x200` or `0x201`, and the slot behind it holds the address of such a
descriptor that is a record. Metadata of a generic type is not listed.

**The record is the whole allocation, so a reference to the address point, which lies 16 bytes behind its
start, has `targetRecord` and the `targetOffset` 16.** It is the layout string (a slot or nothing), the value
witness table (a slot or nothing), then from the address point the kind (value) and the descriptor
(reference). A struct with a field offset vector has at the word that the descriptor states one u32 per
field, and padding to 8. An enum whose descriptor states a payload size word has 8 bytes there. A word before
the address point of these two that the descriptor states as below 2 takes the `end` away
(`noEnd:payloadSizeOffset`, `noEnd:fieldOffsetVector`), and so does a kind word that does not fit the
descriptor, or a generic one (`noEnd:metadataKind`).

The layout string word is stated by `Metadata.h` of 6.4.4 (`TargetTypeMetadataHeader`). An image built without
it gives a record that starts 8 bytes early, which does a copy no harm: the runtime reads the word only when
the type descriptor has the flag `HasLayoutString`.

In the metadata and the witness table of a type with singleton initialization the runtime writes: of the two
words before the address point, the field offsets, the payload size, and the size, stride, flags and extra
inhabitants of the table, each one that holds zero in the file is in `zero`. One that does not is value or a
reference. Everywhere else a zero is value.

### 2.11 Value witness tables

A table is reached through the value witness word of metadata and through a generic value pattern. A table of
another image is a target only. It is 8 functions, size and stride (8 bytes each), flags and extra inhabitants
(4 bytes each), 88 bytes; with the flag `0x00200000` three more functions of an enum, 112 bytes. When the
flags are zero, the three functions are there when the table is an
enum's by what leads to it (the kind word of metadata, the metadata kind in the flags of a pattern); a value
witness table and the words of a partial pattern are read after every record that can lead to them, so that
the order of reading does not matter among the records that are not given. With zero flags a table that nothing
leads to when it is read, as a given one may be, is not complete, and one that a struct and an enum both lead
to is not complete either; where a root leads to a table that was read before, and disagrees, the table is not
complete, or the root's record when the image states the table
(`enumWitnesses`). The functions are targets only. A function word that is neither a slot nor zero is
not read.

### 2.12 Patterns

The default instantiation pattern of a generic struct, enum or class is a record. A value pattern is the
instantiation and completion functions, the pattern flags (value) and the value witness table (reference, bit
0 indirect), 16 bytes, and with flag bit 0 a partial pattern. A class pattern is the two functions, flags, the
destructor and the instance variable destroyer (references), class flags and four u16 (value), 32 bytes, then
a partial pattern with flag bit 0 and one with bit 31. A value pattern with a flag other than 0, 1 and 21–31,
and a class pattern with one other than 0, 1 and 31, has no `end` (`noEnd:unrecognizedFlags`). A partial
pattern is a reference to words and two u16, their place in the metadata and their number `n`. The words are
a record, `metadataExtraData`, of `8n` bytes: each a reference when it is a slot and value otherwise, since
the runtime copies them and only a pointer stays a reference when it is copied. Words that two partial
patterns name with different numbers are not complete (`twoLengths`).

A resilient class pattern is 24 bytes: the relocation function, the destructor, the instance variable
destroyer (references), the class flags (value), and the class data and metaclass (references).
`swift_relocateClassMetadata` (`Metadata.cpp` at `swift-6.4.4-RELEASE`) copies no word of either: the metadata
that it allocates takes the destructors and flags from the pattern, and its isa and data word lead to the
metaclass and the `class_ro_t` of the image, which are records (`metaclass`, `classData` and what they lead to,
§2.14, of a Swift class). `swift_initClassMetadata2` then writes the instance start and size of that class data,
the ivar offset variables, and for a generic superclass the superclass of the metaclass; of these a word that
holds zero in the file is in `zero`. The runtime computes the layout from the superclass that it finds and only
raises the instance start that the file states, so nothing here `relies` on another image.
### 2.13 Class metadata

**How it is reached.** As in SWIFT_DISPATCH_SLOTS_CONTRACT.md §2: every pointer slot that resolves to a class
descriptor of this image whose class is not generic and has no resilient superclass gives a candidate address
point 64 bytes in front of it. The point is a multiple of 8, the 80 bytes there are mapped and not in `__TEXT`,
the slot at the point resolves, and the one at 32 behind it resolves to a local address marked as a Swift class
(bit 1; in an image of opcodes bit 0 or bit 1). A descriptor with more than one candidate has none. A class with
a resilient superclass has no static metadata: what stands in the image is a pattern, and it is not a record.

**The record** starts at the lowest word of the allocation, `n` words in front of the address point, and has
`n + p` words, where `n` and `p` are the metadata's negative and positive size of the descriptor. The class size
and class address point that the metadata states are the same numbers in bytes; else the record has no `end`
(`noEnd:sizesDisagree`). `targetOffset` of a reference to the class is therefore `8n`.

From the start: the words in front of the address point (layout string, destroyer, value witness table); the
metaclass (a reference that makes it a record), superclass, two cache words and the data word, which leads to
the class's Objective-C data with its Swift bits as `tag`; from 40 the values flags, instance address point,
instance size (u32), alignment mask and a reserved word (u16), class size and class address point (u32); from
64 words: the descriptor, the ivar destroyer, and then the members of the class and its superclasses (generic
arguments, field offsets, method entries).

A word of 8 bytes is a reference when the linker states a fixup there, and a value otherwise: an image holds no
address without a fixup. A signed method entry has its own `auth` on its row. The value witness table is a
reference and not a part of this record.

**Filled at run time.** Of a class whose descriptor states singleton initialization, `swift_initClassMetadata2`
and `swift_updateClassMetadata2` (`stdlib/public/runtime/Metadata.cpp` at `swift-6.4.4-RELEASE`) write, and
these are in `zero` when the file holds zero: the superclass word, instance size and alignment mask, every
member word from 80 (inherited generic arguments, method entries and field offsets, own method entries and
field offsets; the offset of an empty field is left as it is, which is the same), instance start and size of
the class data, and each offset variable of its ivar list: it writes all 8 bytes, and the high half stays zero,
since an instance size fits in 32 bits. Every other word is a value.

Two words are written that are not zero in the file: the instance address point, rounded up to the alignment,
and the class data's pointer to the ivar list, replaced by a copy when the size of a field differs. Both are
made again from the bytes of the file, so a copy of the record works.

**Other images.** When a superclass of the chain is imported, the field offsets and the instance size that the
file states are the numbers that the compiler saw for that superclass's layout. Written again from its bytes and
rows against the same library the record does what the original did: the Objective-C runtime slides the offsets
through the ivar offset variables as before, provided that the class's data (data word) and its offset variables
(the ivar list) go along. So the record stays `complete` and has `relies: ["superclassOfOtherImage"]`, as has the
class's data: values hold for that layout. A consumer who replaces the superclass must compute them again.
`SwiftObject`, the root of Swift classes under Objective-C interoperation, does not count. Swift code that reads
field offsets through `Wvd` variables or from the metadata is not seen by this document.

The chain of superclass words is walked once: what is found holds for every point passed, those of a loop
included, and each step counts against the work that a reader may refuse with `workLimit` (M §3.1).

### 2.14 Objective-C class data

Layouts of objc4 `runtime/objc-runtime-new.h` at `objc4-951.7`, reached from the data word of class metadata and
of a metaclass. What holds pointers is not looked for in `__TEXT`: only a method list can be there.

- `classData` (`class_ro_t`): flags, instance start, instance size and a reserved word (values); ivar layout,
  name, method list, protocol list, ivar list, weak ivar layout and property list (pointers, may be null); with
  flag `0x40` a Swift metadata initializer. Another flag above bit 10 gives `noEnd:unrecognizedFlags`.
- `objcMethodList`: entry size with flags, count, then entries. With flag bit 31 an entry is three relative
  references of 4 bytes: a selector reference (`relativeSlot`), the type string and the implementation. Without
  flags it is three pointers. Another flag or size gives `noEnd:entrySize`.
- `objcIvarList`: entry size 32, count, then offset variable, name and type (pointers), alignment and size
  (values). `objcPropertyList`: entry size 16, count, then name and attributes.
- `objcIvarOffset`: the variable that an ivar entry points to. Of an Objective-C class it is the `int32_t` of
  `ivar_t`, 4 bytes. Of a class with the Swift bit in its data word it is a field offset variable, which Swift
  code loads with 8 bytes: alignment 8, the offset in the low half (the runtime writes all 8 bytes; the high half stays zero), and a value
  in the high half. An address that is no multiple of 8 gives `misaligned`, a high half that is not zero
  `upperHalfNotZero`, a variable that classes of both kinds lead to `twoLengths`, and one that only a given root
  names has no `end` (`noEnd:ivarOffsetWidth`).
- The class data that a generic class pattern copies stands in its `metadataExtraData`, at the words that the
  pattern states (`ClassRODataOffset`, `MetaclassRODataOffset`). It is no record of its own; the lists and
  strings that its pointers lead to are.
- `objcProtocolList`: a count of 8 bytes and that many pointers to protocols.
- `objcProtocol` (`protocol_t`): isa, name, protocol list, four method lists and a property list (pointers),
  size and flags (values), then, as far as the size says, the extended method types (a target, no record), the
  demangled name and the class properties. A size other than 72, 80, 88 and 96 gives `noEnd:protocolSize`.

Names, type strings, attributes and ivar layouts are `cString` records; an empty one outside the sections of
strings is a target only. A pointer to a list with its low bit set (a list of lists) is not followed.

### 2.15 Capture descriptors

The records of `__swift5_capture`, one behind another: the numbers `c` of captures, `s` of metadata sources
and of bindings (values), then `c` mangled names and `s` times a mangled name and a metadata source, which is
a C string of its own grammar; each reference may be null. The bindings are not part of the record.

### 2.16 Builtin type descriptors

The records of `__swift5_builtin`, 20 bytes each: a mangled name (may be null), size, alignment and flags,
stride and number of extra inhabitants (values). A flag above bit 16 leaves its word not read.

### 2.17 Multi-payload enum descriptors

The records of `__swift5_mpenum`, one behind another: a mangled name (may be null), a word with the flags in
bits 0–15 and the number `w` of words from there on in bits 16–31, and `w − 1` words more (values). With
`w` = 0 the record has `noEnd:size`; a flag other than bit 0 leaves the flag word not read.

### 2.18 Key path patterns

Only code refers to a pattern, so one is listed only when a consumer names it as a root (§1.1). It states, as
[SWIFT_STATIC_DATA_CONTRACT.md](SWIFT_STATIC_DATA_CONTRACT.md) §5.4 gives it: a once token and a generic
environment (references, may be null), the tagged names of the root and value types, an Objective-C string
(may be null), and a header with the size `n` of the components, so the record has 24 + `n` bytes. The
components and the tagged names between them are read as that section says. A component that does not fit
leaves the rest of the record not read; another bit in the header gives `noEnd:patternHeader`.

### 2.19 Key path argument witnesses

Four pointer slots, of which one that holds eight zero bytes and no fixup is value. Reached from a pattern.

### 2.20 Generic environments

Reached from a pattern, or named as a root. Flags (levels in bits 0–11, requirements `q` in bits 12–27), one
u16 count for each level, one byte for each parameter, padding to 4, `q` requirements as in §2.3. Behind
them the compiler writes a requirement of kind 5 for each parameter that suppresses `Copyable` or
`Escapable`; nothing counts these. They are read by the rule of the static data contract §5.5, and an
environment that has one is `observedLayout`.

### 2.21 Async and coroutine function pointers

An async function pointer is the function (direct reference) and the size of its context (value), 8 bytes. A
coroutine function pointer is the function (direct reference), the size of its frame (value) and the type
identifier that a caller passes to `swift_coro_alloc` (a value of 8 bytes), 16 bytes.

Code refers to most of them, so one is listed when a consumer names it as a root (§1.1), or when a descriptor
says what it is. In the flags of a method or requirement descriptor one bit (`IsAsyncMask`, 0x40 for methods,
0x20 for requirements) says that the implementation is such a pointer, and the kind says which: for the read and
modify coroutines (method kinds 4 and 5, requirement kinds 5 and 6) a coroutine function pointer, for the other
kinds an async one. The implementation in a class's method table, the default implementation of a protocol
requirement, and in the override table, the default override table and the resilient witnesses when the
descriptor that says it is in the image, are reached as that. A zero word or a bind gives a row only.

Nothing in the first 8 bytes tells the two apart. A root of `asyncFunctionPointer` rests on the consumer's
proof: where a descriptor says that the address is a coroutine function pointer, that stands and the root is
declined (`duplicateKind`).

### 2.22 Context descriptors without a list of their own

Opaque type descriptors, anonymous contexts, extensions and modules have no list. They are
records (§2.6) when a reference that is listed leads to them: a symbolic reference of a mangled name whose kind
byte names a context (1 and 2), the parent of a context, and the context of a conformance or of a generic
requirement. The kind is the one in their flags. Code refers to an opaque type descriptor, so one that nothing
else leads to is listed when it is a root (§1.1), and with it its parents.

A descriptor that only code refers to and that no consumer names is looked for in the gaps (§2.23).

### 2.23 Gaps between context descriptors

After everything that the image states and that a consumer gives, the reader reads the **gaps** of the section
`__TEXT,__constg_swiftt`: what stands between two listed context descriptors, or between one and an edge of the
section. A gap is read as context descriptors, one behind another: the first starts where the record in front
ends, and each size follows from the descriptor itself. Each has `root: "gap"`, and so has what only it leads to.

**What is assumed.** That the section holds context descriptors and nothing else. No list of the image says so; it
is what the compiler is seen to do. Also that the listed records end where they say and that a consumer's root, where
one bounds a gap or is a parent, is right. So `root: "gap"` is an inference from the layout and not proven, and
`complete` says only that this layout, read there, leaves nothing out.

A gap is read only if all of this holds for each descriptor in it, and the last one ends where the gap ends:

1. Its kind is module, extension, anonymous context or opaque type. Types and protocols have lists, so one that
   no list names contradicts the image.
2. It has no flag but these, besides the kind: none for a module; `0xc0` for an extension; `0x100c0` for an
   anonymous context; `0xffff00e0` for an opaque type, where `0x20` adds the 2 bytes of the inverted protocols.
3. Its layout (§2.3, §2.6) reads to the end, with no byte not read, every reference resolved and no known fixup
   slot in it.
4. Each name it refers to reads to its end, with no byte not read and every reference resolved, is not empty and
   lies outside the section. A mangled name lies in `__TEXT,__swift5_typeref`; only the name that an anonymous
   context has itself may lie elsewhere.
5. Its parent is null (a distance of 0) for a module, a module for an extension, and otherwise a module, an extension, an anonymous
   context, a class, a struct or an enum, which is a listed record or stands in a gap that is read. A parent in
   another image is not accepted, and no chain of parents comes back to itself.
6. Every context that it or one of its names refers to inside the section is the start of a listed context or
   of one in a gap that is read.

Zero bytes up to a multiple of 4 behind a descriptor are padding and belong to no record. More are not padding.
Ranges of sections of that name that share bytes are one range.

One failure declines the gap as a whole, and nothing of it is listed. `gapsDeclined` has its `address` and `size`
and the first `reason` that was met:

| `reason` | |
| --- | --- |
| `otherRecord` | a listed record in the section is no context descriptor, so that the assumption does not hold there |
| `boundary` | the record in front has no end or shares bytes with another |
| `padding` | bytes in front of a multiple of 4 are not zero |
| `kind`, `flags`, `layout`, `name` | points 1 to 4 |
| `overshoot` | a descriptor passes the end of the gap, or fewer than 8 bytes are left |
| `context` | points 5 and 6, also because of another gap that is declined |

What the whole image decides is no reason to decline: a record of a gap can have `overlap`, `twoKinds`,
`misaligned` or `fixupsNotRead` (§1) and is then not complete.

**A gap changes nothing else.** The records and rows without `root: "gap"` are those of a reading without gaps.
Where a record of a gap shares bytes with another, only the former has `overlap`, and no row of another record
names one of a gap in `targetRecord`. When an image with gaps would be refused, for the limits of §4 for example, it
is read again without them: the document has `gaps: "notRead"` and is otherwise the one without gaps, or its refusal.
A trial of the gaps that makes more claims than the limit of §4 counts as such a refusal.

What stays unlisted: a descriptor that only code refers to in `__TEXT,__const`, where other data stands between
descriptors; one in a declined gap; and one whose parent is in another image. Their bytes count as uncovered when a
record starts in their section.

## 3. References

A row has `record`, `offset` (from `record`), `width`, `form` and the keys that apply.

| `form` | The place holds | Logical value |
| --- | --- | --- |
| `relative` | 4 bytes: `address + tag − place`, as a signed 32-bit integer | `address + tag` |
| `relativeSlot` | 4 bytes: `slot + tag − place` | the pointer in the slot |
| `absolute` | an 8-byte fixup slot | `address + tag + addend`, and `high8` in bits 56–63 |
| `bind` | an 8-byte fixup slot | `symbol + addend + tag` |

A distance that gives no address (below 0 or at least 2^64) has no row: the 4 bytes are not read and the
record is `unresolved`. `place` is `record + offset`. `tag` is the value of the low bits that are no part of the distance, left out
when 0. Of a `relativeSlot` row, `address` or `symbol` is what the slot resolves to (M §4). `symbol` is
written without one leading underscore. `auth` is on a signed slot: `key` (`IA`, `IB`, `DA`, `DB`),
`diversity` and `addressDiversity`. `targetRecord` and `targetOffset` are written when `address` lies inside
a listed record and not at its start.

A fixup slot is decoded by this contract and not by M §4, which declines a tag: `high8` is what stands in the
bits 36–43 of a chained rebase (formats 2 and 6), 43–50 (format 12) or 56–63 of a rebased word of opcodes,
and `address` is the target without it. The chain's `next` is the linker's and is not stated.

### 3.1 Who provides an import

A `symbol` alone is not an identity: two libraries can provide one name. A `bind` row, and a `relativeSlot`
row whose slot holds an import, also has `addend` (added to the symbol's address, left out when 0) and:

- `ordinal`, the library ordinal as the image states it, written whenever it states one, 0 included: 1 and
  up name a load command, 0 is the image itself, -1 the main executable, -2 flat lookup, -3 weak lookup.
  Chained imports hold it in 8 bits (formats 1 and 2) or 16 (format 3); the top 15 values of the width are
  negative. An address of the opcode streams that only a weak bind fills has none.
- `library`, the install name of that load command (`LC_LOAD_DYLIB`, `LC_LOAD_WEAK_DYLIB`,
  `LC_REEXPORT_DYLIB`, `LC_LAZY_LOAD_DYLIB`, `LC_LOAD_UPWARD_DYLIB`, counted together).
- `weak`, when the import is weak.
- `ordinalOutOfRange`, in place of `library`, when the ordinal names no load command. It refuses nothing.

For a `relativeSlot` the identity of the target is the `slot`: a consumer that keeps the slot keeps the
import, whatever its symbol.

### 3.2 When fixups are not all known

A word that the loader rewrites, and that the reader does not know to be one, would pass as a value. So when
any fixup of the image may be missing, **no** record of the image is complete: every one has `fixupsNotRead`
and the document has `fixups: "notRead"` at the top. The image is still read and the rows are given. This
holds when a segment's chains are in another format than 2, 6 and 12 (such as 1, arm64e for macOS 11), when
its page table does not fit (size of the page, place of the segment, a start with the high bit set that is
not `0xffff`, a page outside the file's bytes), when a chain does not end at a `next` of 0 inside its page or
steps into its own fixup, when the fixup data or the opcode stream is not read, and when the image has neither.

## 4. Document

```
document   kind! schemaVersion! model! metadataModel! pointerModel! image! records! references! sections! counts!
           rootsDeclined rootsSource fixups gaps gapsDeclined
declined   address! kind! reason!
gap        address! size! reason!
record     address! end alignment! section kind! complete! reasons notRead zero relies root
range      offset! width!
section    section! address! size! uncovered
uncovered  address! size! zero
reference  record! offset! width! form! tag address symbol slot addend high8 auth ordinal library weak
           ordinalOutOfRange targetRecord targetOffset
auth       key! diversity! addressDiversity!
counts     records! complete! references! kinds!
```

**What no record covers.** A list of complete records is not a complete section. `sections` has one element
for each section in which a record starts, with the ranges of it that belong to no record, joined, and
`zero` when every byte of a range is zero. A record without an `end` covers the bytes it claims. A consumer
that copies a whole section must not copy a range that is not zero as if it held no reference.

`records` are ordered by `address`, `sections` by `address`, `references` by `record` and `offset`, `reasons` by bytes. `counts.kinds`
is an object from kind to `records` and `complete`. `image` is M's. Form, numbers and addresses are those of
M §12.1. A key marked `!` is always there; another is left out when it does not apply or would be empty,
zero or false.
`relies` names what values of a record hold for and a copy into another setting would have to compute again; it
takes nothing from `complete` (§2.13).

**Limits.** A count above 2,000,000, or more than 134,217,728 bytes of the strings of the document (keys not
included; those of `reasons` and `relies` are), refuses the image with `documentLimit`. No document is ever cut. The count is the sum of: one for
each record when it is first reached; one for each **claim** made while records are read, those of a record
read in part included; one for each element of `rootsDeclined` and of `gapsDeclined`; and at the end one for each element of `records`, of `references`, of
`sections` and of their `uncovered`. What a root declined with `limit` had counted is taken back. Claims
made while a gap is tried (§2.23) are counted apart, against the same limit.

A claim is one piece of a record as the reader takes it:

- each reference, one: its row, or the piece that stands in its place (a null word as value, a distance that
  gives no address as not read);
- in a mangled name, one for each byte outside a reference, control bytes and the last byte included, and one
  for the 8 bytes of an absolute reference;
- in a C string and an imported name, one for each byte;
- in every other record, those of §2.10 to §2.12 included, one for each field and each word or
  entry, except these, which are one
  claim together: the four u16 of a generic context's header; its parameter bytes; the two u16 of its pack
  header; its pack descriptors; the count of value parameters with their descriptors; each run of padding;
  the 8 bytes of one pack shape descriptor of a conformance; the two u16 of a generic witness table's sizes;
  the two u16 and the count of a field descriptor; the count and the record size of an associated type
  descriptor; the two counts of a protocol. A u16 of an inverted protocol set or of its counts is one;
- in a witness table, one for each word;
- in class metadata, one for each word of 8 bytes, and between 40 and 64 behind the address point one for each
  of the seven fields; in a metaclass, one for each of its five words;
- in the Objective-C data, one for each field of 4 bytes and each pointer, and one for the count of a protocol
  list;
- each run of bytes that no other claim covers, in a record with an `end`, one.

## 5. Checks

1. **Round trip.** In every fixture, every reference of a complete record is blanked and computed again from
   its row; the bytes must be the image's. For a fixup slot the word must decode to the row.
2. **Fixups.** The decoder agrees with M §4 on every slot that M resolves.
3. **Misread layouts** (tests only). An aligned value word of a record that would be a reference to the start
   of another record is reported.
4. **Cases.** Changed copies: an unknown flag, a count past the image, an overlap.
5. **Gaps.** Every module, extension, anonymous and opaque type descriptor of the unstripped builds of
   `sources/Gaps.swift` and `sources/GapsAlone.swift` is a record in the stripped ones, and no other is. Changed
   copies decline with each reason.
