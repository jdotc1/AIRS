# Swift runtime metadata: reader contract

Swift binaries carry a description of their own types, because the runtime needs it to build
metadata, look up conformances and print values. `strip` does not remove it. This contract says how
AIRS reads that description from an ARM64 Mach-O file as data, what each result means, and when the
reader must decline.

- Document kind `airs.swift-metadata`, schema 1.
- Reader model `swift-runtime-metadata-v2`; pointer model `swift-metadata-pointer-v1`.
- Layout authority: `include/swift/ABI/{Metadata,MetadataValues,GenericContext}.h` at
  `swift-6.4.4-RELEASE`, confirmed against compiler output for the owned fixtures in
  `fixtures/swift-runtime-metadata`. Where a comment, a header and the compiler's output disagree,
  the compiler's output decides.
- Mangling authority: `lib/Demangling/Demangler.cpp` at `swift-6.4.2-RELEASE` for what an operator
  does, and the output of `swift-demangle -compact` from Swift 6.4.4 for how a type is written.
- Two readers implement this contract without sharing code: the native reader in `AIRSCore` (the
  product) and `scripts/swift_metadata_reference.py` (the check). For any input, both must give the
  same document bytes or the same refusal code, unless one of them refuses with `workLimit` (§3.1).

## 1. What a result means

1. The image is bytes. It is never loaded, executed, or resolved against the files of this Mac.
2. Local symbol-table entries are never evidence. A result is the same for a stripped and an
   unstripped image, apart from `image.bytes` and `image.sha256`.
3. Every record is either read or declined with one reason code, and the counts add up. A declined
   part of a record leaves the rest of that record readable; the part is named in the record's
   `declined` list.
4. A flag bit, kind or operator this contract does not name is declined or reported as unrecognized.
   It is never guessed.
5. Metadata does not name functions. A method or requirement descriptor holds flags and an address.
   A name appears only when it is stored in the image (a type, field, case, associated type) or is
   part of an imported symbol's name.
6. A type that is absent from the document may still exist. Reflection can be disabled, records can
   be stripped as dead, and Embedded Swift has none.

Where more than one check fails, the one stated first gives the reason.

All integers are little-endian. Addresses, lengths and counts are computed as mathematical integers:
an address below 0, or an address or end of a range above 2^64 − 1, is `unmappedAddress`. So the last
byte of the address space is never mapped. No value wraps.

## 2. Image

Input is one thin Mach-O image: the exact slice bytes, selected by the caller. A refused image gives
one code and no document. The checks run in this order:

1. `imageTooLarge`: more than 536,870,912 bytes.
2. `notMachO64`: fewer than 32 bytes, or the first four bytes are not `0xfeedfacf`.
3. `unsupportedCPU`: the CPU type is not `0x0100000c`.
4. `unsupportedFileType`: not execute 2, dylib 6 or bundle 8.
5. `malformedLoadCommands`: a command area past the file; more than 16,384 commands; a command
   shorter than 8 bytes, not a multiple of 8, or past the command area; a command in the table below
   that is shorter than its fixed part; a segment command whose size is not 72 + 80 × its section
   count.
6. `malformedSegment`: a file range past the image; an address range that ends above 2^64; a file
   size above the memory size; two segments of nonzero memory size that overlap; not exactly one
   segment with file offset 0 and a nonzero file size; a section that §3 reads, or the
   `__objc_imageinfo` used below, whose address range does not lie inside the file-backed part of
   its segment, also when it is empty, or ends above 2^64 − 1.
7. `encryptedImage`: an `LC_ENCRYPTION_INFO_64` with a nonzero encryption identifier.

| Command | Number | Fixed part |
| --- | --- | --- |
| `LC_SEGMENT_64` | `0x19` | 72 |
| `LC_UUID` | `0x1b` | 24 |
| `LC_ENCRYPTION_INFO_64` | `0x2c` | 24 |
| `LC_BUILD_VERSION` | `0x32` | 24 |
| `LC_DYLD_CHAINED_FIXUPS` | `0x80000034` | 16 |

- `architecture` is `arm64e` when the CPU subtype without its top byte is 2, otherwise `arm64`.
- `imageBase` is the address of the segment with file offset 0 and a nonzero file size.
- A range of `n` bytes at address `A` is mapped only when one segment holds all of it within its
  file-backed part, and that segment is not `__LINKEDIT`. Anything else is `unmappedAddress`. An
  empty range is always mapped. (`__LINKEDIT` holds the symbol table, which differs between a
  stripped and an unstripped image. Only §4.1 reads it.)
- A record, descriptor or pointer slot whose address is not a multiple of 4 is `misalignedAddress`.
  This is checked before the mapping.
- A section belongs to the segment whose command holds it, and its bytes are found by address
  through that segment. Its own segment name and file offset fields are ignored.
- `uuid` is the first `LC_UUID`, in upper-case groups. `platform`, `minimumOS` and `sdk` come from
  the first `LC_BUILD_VERSION`.
- `swiftABI` and `swiftLanguage` come from the second word of the first section named
  `__objc_imageinfo` in any segment: bits 8–15 are the ABI number, bits 24–31 and 16–23 the language
  major and minor version. A section under 8 bytes, or ABI 0, means both are absent.

## 3. Sections

Records are read only from sections of the `__TEXT` segment, the first of each name in load-command
order.

| Section | Record | Meaning |
| --- | --- | --- |
| `__swift5_types` | 4 bytes | Nominal types |
| `__swift5_types2` | 4 bytes | Nominal types that older runtimes must not see |
| `__swift5_protos` | 4 bytes | Protocols |
| `__swift5_proto` | 4 bytes | Conformances |
| `__swift5_fieldmd` | 16 bytes + fields | Field descriptors, walked in order |
| `__swift5_assocty` | 16 bytes + entries | Associated type witnesses, walked in order |
| `__swift5_builtin` | 20 bytes | Sizes of types that have no field description |

`uninterpretedSections` lists, as `segment,section`, every section whose name begins with `__swift`,
except the first one in `__TEXT` of each name in the table and of `__swift5_typeref` and
`__swift5_reflstr`, which the records point into. Each string is listed once, in byte order. A
segment or section name is its bytes up to the first zero within the 16; a byte outside
`0x21`–`0x7e`, a comma and `%` are written as `%` and two lower-case hexadecimal digits.

- A section whose address is not a multiple of 4 is one record, declined `misalignedAddress`.
- For a section of fixed records, `records` is size / record size. A remainder is one more record,
  declined `partialRecord`.
- A walked record has a head, a record size and a count. The walk stops at the first record whose
  head does not fit in the section (`partialRecord`), whose record size is wrong (`recordSize`) or
  whose entries do not fit (`partialRecord`); the rest of the section counts as that one record.
- A record is `read` when it yields an entry, even one with declined parts, and `declined` when it
  yields none. A field descriptor that an entry of `types` points to is `read` (§11).
- A descriptor is listed once. A later record that names an address which an earlier record of the
  same kind named, read or declined, is `duplicateRecord`. `__swift5_types` and `__swift5_types2`
  are one kind, in this order.

### 3.1 Limits

A count read from the image is first compared with the mapped bytes left for its entries. If they do
not fit, the part is declined `unmappedAddress` and no entry is read. A part that is only stepped
over needs no such check; what is read after it does.

Two limits refuse the whole image with `documentLimit`. What §12.4 names is not counted for them. Neither depends on the order in which a
reader works, because each is a property of the document it would write:

- more than 2,000,000 items, where an item is a section record or an element of any list in the
  document;
- more than 134,217,728 bytes of strings, each counted in UTF-8 bytes each time the document
  contains it, keys not included.

A reader may also refuse with `workLimit`. That is a guard for hostile input, not a result, so each
reader has its own, and no fixture reaches it. The native reader counts the items it pushes (§8.3),
16 for each value it makes for them and for each part listed in one, and 4 for each byte of text that
it scans or produces; the sum is at most 2^30. It also holds at most 2^20 items for one name, and
2^22 values and parts in all, at one time.

## 4. Pointers

| Form | Rule for slot value `v`, a signed 32-bit integer at address `s` |
| --- | --- |
| direct | target `s + v` |
| direct with kind | kind `v & 3`, target `s + (v & ~3)` |
| indirectable | bit 0 clear: target `s + v`; bit 0 set: the pointer slot at `s + (v & ~1)` |
| indirectable with bit | as indirectable, with bit 1 as an extra flag and offset `v & ~3` |

In every form `v == 0` is null. A null in a field that is not marked "may be null" declines
`nullReference`.

### 4.1 Pointer slots (`swift-metadata-pointer-v1`)

A pointer slot is eight bytes that the loader rewrites. It resolves to a local address or an
imported symbol only when the image has one `LC_DYLD_CHAINED_FIXUPS` command and all of this holds.
The rules are tried in this order:

| Rule | Otherwise |
| --- | --- |
| The slot's address is a multiple of 4. | `misalignedAddress` |
| Its eight bytes are mapped. | `unmappedAddress` |
| There is at least one such command. | `noChainedFixups` |
| There is exactly one, its data lies inside the file, and its 28-byte header has version 0, imports format 1, 2 or 3 and symbols format 0. The starts offset, the symbols offset and the whole import table lie inside the data. | `fixupHeader` |
| The per-image table (a u32 count and that many u32 offsets) lies inside the data and has no more entries than there are segment commands, whose order it follows. The entry of the slot's segment, when there is one and it is not zero, leads to a 22-byte record and its page starts inside the data, with `segment_offset` equal to the segment's address minus `imageBase` and page size `0x4000`. | `fixupSegment` |
| The slot's segment has an entry that is not zero. | `slotNotAFixup` |
| Its pointer format is 2, 6 or 12. | `fixupFormat:<n>` |
| The slot's page is below the page count, its start has no high bit, and following the chain from it reaches exactly the slot. All eight bytes of every step, the slot included, lie in that page and are mapped. | `slotNotAFixup` |
| For a rebase, the tag bits are zero. | `taggedPointer` |
| For a rebase, the target is mapped for one byte. | `unmappedAddress` |
| For a bind, the ordinal is below the import count. | `importIndex` |
| For a bind, the name is NUL-terminated UTF-8 of at most 65,536 bytes inside the data, and not empty once a leading underscore is taken away. | `importName` |
| For a bind, the sum of both addends is zero modulo 2^64. | `boundAddend` |

| | Formats 2 and 6 | Format 12 (arm64e) |
| --- | --- | --- |
| bind | bit 63 | bit 62; bit 63 marks an authenticated pointer |
| next, in units of | bits 51–62, 4 bytes | bits 51–61, 8 bytes |
| rebase target | bits 0–35; format 2 an address, format 6 an offset from `imageBase` | bits 0–42, or 0–31 when authenticated; an offset from `imageBase` |
| rebase tag bits | bits 36–43 | bits 43–50 when not authenticated |
| bind ordinal | bits 0–23 | bits 0–23 |
| bind addend | bits 24–31, unsigned | bits 32–50, signed, when not authenticated |

`next` 0 ends a chain. The other bits of a slot are not looked at. Import formats: 1 is `{ordinal:8, weak:1, name:23}`; 2 adds a signed 32-bit
addend; 3 is `{ordinal:16, weak:1, reserved:15, name:32}` and a 64-bit addend. A symbol is written
without one leading underscore, if it has one: Mach-O adds it.

A pointer format other than these declines only the slots that need it; the rest of the document
stands.

### 4.2 Pointer slots with opcodes (`swift-metadata-pointer-v2`)

The metadata document of this contract has version 1. A document that builds on it can name version 2.
For an image with an `LC_DYLD_CHAINED_FIXUPS` command that is version 1. An image without one, as a
linker writes for older systems, can state its pointers as opcodes, in an `LC_DYLD_INFO` or
`LC_DYLD_INFO_ONLY` command. The rules are tried in this order:

| Rule | Otherwise |
| --- | --- |
| The slot's address is a multiple of 4. | `misalignedAddress` |
| Its eight bytes are mapped. | `unmappedAddress` |
| There is at least one such command. | `noFixups` |
| There is exactly one, of at least 48 bytes, and its rebase, bind, weak bind and lazy bind streams can be read as below. | `fixupOpcodes` |
| Some stream states a fixup at the slot, and no stream states one at another address less than 8 bytes away. | `slotNotAFixup` |
| For a rebase, bits 56–63 of the slot are zero. | `taggedPointer` |
| For a rebase, the target, the value of the slot, is mapped for one byte. | `unmappedAddress` |
| For a bind, the name follows the rule of §4.1. | `importName` |
| For a bind, the addend is zero. | `boundAddend` |

When more than one stream states a fixup at the slot, the one that the loader applies last holds: weak
bind, then lazy bind, then bind, then rebase. In one stream it is the last one. A lazy bind so gives the
symbol, and not the code that finds it.

The four streams are the pairs of a file offset and a size, both u32, at 8, 16, 24 and 32 of the command.
A stream of size 0 is empty; any other lies inside the file. It is a list of opcodes, bits 4–7 of a byte,
with an immediate in bits 0–3, some followed by numbers: ULEB128, or SLEB128 for an addend, each of at
most 10 bytes; bits above the 64th are dropped. Sums are modulo 2^64. A stream starts with no type, but type 1 for lazy
binds, no segment, no symbol and addend 0, and ends with its last byte or with opcode `0x00`. In the lazy
binds `0x00` does nothing: the entries that follow keep the state. The rest of the immediate and the library ordinals are not looked at.

| Rebase opcode | Effect |
| --- | --- |
| `0x10` | the type is the immediate |
| `0x20` | the address is a ULEB128 after the start of the segment with the index of the immediate |
| `0x30`, `0x40` | the address grows by a ULEB128, by 8 times the immediate |
| `0x50`, `0x60` | as many fixups as the immediate, as a ULEB128 says, 8 bytes apart |
| `0x70` | one fixup, then the address grows by a ULEB128 |
| `0x80` | as many fixups as a first ULEB128 says, a second one and 8 bytes apart |

| Bind opcode | Effect |
| --- | --- |
| `0x10`, `0x20`, `0x30` | the library ordinal; `0x20` has a ULEB128 |
| `0x40` | the symbol is the string up to the next zero byte, which lies in the stream |
| `0x50` | the type is the immediate |
| `0x60` | the addend is an SLEB128 |
| `0x70`, `0x80` | as `0x20` and `0x30` of a rebase |
| `0x90` | one fixup |
| `0xA0`, `0xB0` | one fixup, then the address grows by a ULEB128, by 8 times the immediate |
| `0xC0` | as `0x80` of a rebase |

The index of a segment is its place in the order of the segment commands and is below their number, whether
or not a fixup follows. Each fixup moves the address by 8 bytes. It needs type 1, a segment and for a bind a
symbol; its eight bytes lie in the memory of that segment. All streams together state at most one fixup for
every 4 bytes of the image, and at most 2^24, where each statement counts, also of an address that has one.
Any other opcode, and anything that these rules exclude, declines every slot.

## 5. Text

A C string starts at a mapped address, else `unmappedAddress`. It is UTF-8 of at most 65,536 bytes,
ended by a zero byte inside the same mapped range, otherwise `invalidText`.

A mangled name is scanned from its first byte. The first failure from the left is the reason.

- A zero byte that is not inside a reference ends the name.
- `0x01`–`0x17` starts a symbolic reference with 4 more bytes, which one segment must hold.
- `0x18`–`0x1f` would start one with 8 more bytes: `absoluteSymbolicReference`.
- `0xff` is padding. It is dropped, and the grammar never sees it.
- `0x21`–`0x7e` is a character.
- Any other byte is `invalidMangledByte`; a byte that is not mapped is `unmappedAddress`. A name may
  go on in the next segment.
- A name has at most 65,536 bytes before its end, references and padding included. After that many
  only the zero byte may follow: any other byte there, or a reference of `0x01`–`0x17` that would go
  past them, is `mangledNameLimit`, whatever else is wrong with it.

`mangled` is the spelling the compiler uses for its own private symbols: the characters as they are,
each reference as five underscores. `Kinds.Point?` is `_____Sg` with one reference. A leading `$s`
is kept in `mangled`; the grammar starts after it.

When the scan fails there is no `mangled` and no `references`, and `declined` is the reason. A null
where a mangled name is required is written the same way, with `nullReference`.

No name and no `text` in the document is longer than 262,144 UTF-8 bytes. A longer one is declined
`textLimit`. Its length must be known before the text is built, since repeated parts can make it
grow exponentially.

## 6. Contexts

Types, protocols and opaque types hang in a chain of contexts that ends at a module. A context
starts with flags u32 and a parent (indirectable to a context).

| Flag bits | Meaning |
| --- | --- |
| 0–4 | kind |
| 5 (`0x20`) | has an inverted-protocol set |
| 6 (`0x40`) | unique; not interpreted |
| 7 (`0x80`) | generic |
| 8–15 | zero |
| 16–31 | kind-specific |

| Kind | Fixed part after these 8 bytes | Total | Full name |
| --- | --- | --- | --- |
| 0 `module` | name | 12 | its name |
| 1 `extension` | extended type (mangled name) | 12 | `(extension in M):T` |
| 2 `anonymous` | none | 8 | its parent's full name |
| 3 `protocol` | name; signature entry count u32; requirement count u32; associated type names (C string, may be null) | 24 | `PARENT.Name` |
| 4 `opaqueType` | none | 8 | `<<opaque return type in PARENT>>` |
| 16 `class` | name; accessor and fields, each may be null; superclass (mangled name, may be null); u32 × 5: negative size or bounds, positive size or flags, immediate member count, field count, field offset vector offset | 44 | `PARENT.Name` |
| 17 `struct` | name; accessor and fields, each may be null; field count u32; field offset vector offset u32 | 28 | `PARENT.Name` |
| 18 `enum` | name; accessor and fields, each may be null; payload word u32; empty case count u32 | 28 | `PARENT.Name` |

Pointers in this table are direct. A name is a C string.

A full name comes from a walk from the context to its module. Each context is checked in this order:

1. The address is a multiple of 4, and the first 8 bytes are mapped.
2. The kind is in the table: `contextKind:<n>`.
3. Bits 8–15 are zero, and a module or protocol has neither `0x20` nor `0x80`: `contextFlags`.
4. The fixed part is mapped.
5. The context's own name, when its kind has one, is a C string and not empty: `emptyName`.
6. An extension's `T` can be named (below): `extendedType`.
7. A module has no parent and every other context has one: `contextChain`. The parent pointer
   resolves (§4).
8. The parent of an extension is a module context or an `MXM` symbol: `contextChain`, also when the
   first 8 bytes of the parent cannot be read.

Then the walk goes on with the parent. A parent that is an imported symbol ends the walk, and the
symbol's name (§8.6) stands for the parent's full name. A 65th context on one walk, an imported
symbol not counted, is `contextChain` before anything in it is checked; this also ends a loop.

`module` is the name of the module that ends the walk, so for a type in an extension it is the
module that declares the extension. When the walk ends at an imported symbol it is the module §8.6
gives for that symbol, if any. `private` is true when an anonymous context, or an `MXX` symbol, is
on the walk: the declaration is `private`, `fileprivate` or inside a function body. The image does
not say which.

### 6.1 Imported names of types

When kind-specific bit 2 (`importInfo`) of a class, struct or enum is set, its name string is
followed by further C strings, each a tag character and a value, and ends with an empty one. The
type's own name is the value of tag `N` when there is one, otherwise the first string. With a tag
`R` it is `related decl 'VALUE' for NAME`. Other tags are ignored, and the last string with a tag
counts. An empty first string is `emptyName`, whatever follows it. More than 16 tagged strings is
`invalidText`. (`Key`, `NNSAttributedStringKey`, `St` is `NSAttributedStringKey`.)

Names are used as stored: a raw identifier keeps its backticks and its no-break spaces.

### 6.2 Extensions

The extended type is read as a type reference (§8), and the extension's own generic context as in
§7.1, both one level deeper than the walk that met the extension. The walk of a record's descriptor, and the references in a record's own mangled names,
are level 0. An extension met at level 4 is `contextChain`, so the one that led to it is
`extendedType`. A full name therefore depends only on the context's address and the level.

`T` is

- for a nominal type, its full name without any arguments; `xSg` is `Swift.Optional`;
- for the generic parameter `x`, the name of the protocol in the only conformance requirement (§7.3)
  of the extension's own generic context whose subject is spelled `x`;
- otherwise nothing: the extension is declined `extendedType`. So is one whose extended type or
  generic context is declined, whatever the reason.

Only the value of the extended type counts here: its text is not formed. `M` is the full name of the
extension's parent.

### 6.3 Context table

`contexts` states the chains that §6 walks. It has one row for every context on the walk of every entry
of `types` and `protocols`, and of every reference record that has `address`, `name` and the `kind` of a
context. Each context has one row, however many walks meet it; rows are ordered by address.

- `flags` is the whole flags word, `kind` the name of its kind in the table of §6.
- `name` is the context's own name (§6, §6.1) for a module, protocol, class, struct or enum.
- `parent` is the address of the next context. When the parent is an imported symbol, `parentSymbol` is
  that symbol. A module has neither.
- `parameters` is written for a class, struct, enum or extension with flag `0x80`: its parameter count
  (§7.1.1) less the count of the generic context around it, so the parameters of this level only; for an
  extension, all of those of the extended type. The count around it is that of the nearest context around
  it that is not anonymous. An anonymous context repeats the whole generic signature of what it stands
  for, so its row has neither `parameters` nor `parametersReason`.
- When the count cannot be told, `parametersReason` is written instead: `anonymousScope` (a generic
  anonymous context lies between and the difference is not 0: the parameters belong to this declaration
  or to a function around it, and the image does not say which; `scopeParameters` then states the
  difference, which the scope and the declaration in it add together), `outerCount` (the count around it is not
  known: a context around it is imported and is not a module, or has one of the two following reasons),
  `unmappedAddress` (the header), `genericParameter` (the count is below the one around it). The count of
  a context with `anonymousScope` is known, so the contexts it holds are counted as usual. Swift 6.4
  refuses a local type in a generic function ("cannot be nested in generic function"), so in its output
  these parameters are the declaration's own; this model does not conclude it.
- An extension has `extends`, the `T` of §6.2, and `protocolExtension` when `T` came from the requirement
  on `x`. `requirements` is the number of requirements of its generic context, and `constraints` their
  texts, in order, only when every one has a text. That context holds the extension's whole signature: the
  image does not separate the requirements of its `where` clause from those of the extended type. These
  are strings, not typeRefs: `typeReferences` does not count them.

A reference record joins to its row by `address`. A reference of kind `accessor`, `existentialShape`,
`objcProtocol` or `objcClass`, and one to an imported symbol, names no context of this image: it has no
row, and its `kind` or `symbol` says which of these it is. For an `accessor` reference inside a larger type, no compiled fixture
has one; the case is a copy with one reference changed.

Two types under one anonymous context address share that scope. That is all it says about them.

### 6.4 Names of anonymous contexts

An anonymous context with flag bit 16 (`HasMangledName` of `AnonymousContextDescriptorFlags`,
`MetadataValues.h`) is followed by a direct pointer to its mangled name: after the parent, or, with
flag `0x80`, at the next multiple of 4 after its generic context (`TargetAnonymousContextDescriptor`,
`Metadata.h`). The name is scanned as in §5 and stored as `mangledName`. Where the declaration is local
to a function, the name of an outer anonymous context is the function's.

`discriminator` is written only when §8 reads the name as a nominal type whose own name is a private
name: it is the identifier that `LL` drops. Otherwise `discriminatorReason` says why there is none:
`noMangledName` (bit 16 is not set), `symbolicReference` (the name holds a reference; `mangledName` is
then left out), `nameNotRead` (§8 does not read it as a type), `noPrivateName`, or the reason for which
the generic context or the name could not be read. A row whose `parentSymbol` is an `MXX` symbol has
`discriminatorReason` `importedContext` unless it is itself anonymous. So a private declaration has, on
its chain, a discriminator or a reason. A release build usually states neither name; the runtime names
of classes are not read by this model.

## 7. Types

A record is a direct pointer with kind. It is checked in this order:

1. It is not null.
2. Its kind is 0, a descriptor, or 1, a pointer slot that holds a descriptor's address:
   `typeRecordKind`.
3. The slot resolves (§4.1), and to a local address: `importedTypeRecord`.
4. The descriptor is not a duplicate (§3).
5. The descriptor has a full name (§6).
6. Its kind is class, struct or enum: `contextKind:<n>`.

`flags` is the whole flags word. Kind-specific bits, numbered from bit 16 of that word:

| Bit | Trait | Applies to |
| --- | --- | --- |
| 0–1 | 1 `singletonInitialization`, 2 `foreignInitialization` | all |
| 2 | `importInfo` | all |
| 3 | `prespecialized` when generic, else `singletonMetadataPointer` | all |
| 4 | `layoutString` | all |
| 6 | `defaultOverrideTable` | class |
| 7 | `actor` | class |
| 8 | `defaultActor` | class |
| 9–11 | how the resilient superclass is referenced; not reported | class with bit 13 |
| 12 | `negativeImmediateMembers` | class |
| 13 | `resilientSuperclass` | class |
| 14 | `overrideTable` | class |
| 15 | `vtable` | class |

Every other set bit is unrecognized, and so are bits 0 and 1 when both are set. `unrecognizedFlags`
holds those bits in their positions in the flags word. When it is not zero, nothing after the fixed
part is read, `generic` is left out, and `declined` has `trailing:unrecognizedFlags`.

The context flag `0x80` gives the trait `generic`. `noncopyable` and `nonescapable` come from §7.4.

- `accessor` is the address of the metadata accessor. It must be mapped for one byte, else
  `accessor:unmappedAddress`.
- `superclass` is a type reference, left out when the pointer is null.
- `payloadCases` is bits 0–23 of the payload word. `payloadSizeOffset` is bits 24–31, written when not 0:
  where the metadata of the enum keeps its payload size, in pointer-sized words from its address point.
- `fieldOffsetVector` is the stored word. With `resilientSuperclass` it is relative to a value the
  runtime computes.

### 7.1 Generic context

A generic context stands at the first address after the fixed part. A class, struct or enum first
has two pointers, 8 bytes, which are stepped over.

1. Header: parameter count, requirement count, key argument count and flags, each u16.
2. One byte for each parameter: kind in bits 0–5 (0 `type`, 1 `pack`, 2 `value`), bit 6 zero, bit 7
   key argument. Otherwise `genericParameter`.
3. At the next multiple of 4, even when there are none: 12 bytes for each requirement (§7.3).
4. With flag 1: pack count u16, shape class count u16, and 8 bytes for each pack.
5. With flag 2: a u16 set of protocols that the type conforms to only under conditions, with bit 0
   `Copyable` and bit 1 `Escapable`; one u16 cumulative count for each set bit; at the next multiple
   of 4, even when there are none, 12 bytes for each requirement up to the last count. A set of zero
   or with another bit, or a count below the one before it, is `invertedProtocols`.
6. With flag 4: at the next multiple of 4, a u32 count and a u32 for each value parameter.

Another flag bit is `genericFlags`, checked before the parameters are read. The parameters, the
requirements of 3, the set and its counts, and the pack and value counts must be mapped. The items of
4 and 6, and the requirements of 5, are stepped over.

`generic` holds `parameters`, `requirements` and `conditionalProtocols`, the names of the set of 5
in bit order. It is complete or absent: a failure in any step, or in §7.2, is `generic:<reason>`,
and nothing after it is read. A requirement that is declined by itself stays in the list, so the
count always matches the descriptor.

### 7.2 Names of parameters

Parameter lists are cumulative: a generic context repeats the parameters of the contexts around it.
`name` is the demangler's name for (depth, index), which is found by going from the outermost
context of the walk to the record's own with a running total:

- a generic class, struct, enum or anonymous context whose count is above the total starts the next
  depth, and its new parameters are index 0, 1, … of it. A count equal to the total adds nothing.
- a generic extension starts one depth for each argument list of its extended type that is not
  empty, outermost first, with as many parameters as the list has arguments. (`_____yx_qd__G` is two
  depths of one.) `xSg` is one list of one. For `x`, all parameters are one depth. The sum must
  equal the extension's count.
- a count below the total, or a sum that does not fit, is `generic:genericParameter`. The header of
  an outer generic context must be mapped, else `generic:unmappedAddress`.

When the walk ends at an imported symbol that is not a module, none of this is checked and `name` is
left out for every parameter.

The name is the letter `A` + index mod 26, then, while the index divided by 26 is not zero, the
letter for that quotient in the same way; then the depth in decimal when it is not 0. Index 25 is
`Z`, 26 `AB`, 27 `BB`, 52 `AC`; index 1 at depth 2 is `B2`.

### 7.3 Requirements

A requirement is flags u32, a subject (direct, mangled name) and one word. Flags: kind in bits 0–4,
`0x20` `pack`, `0x80` `key`, `0x100` `value`. Any other bit gives an entry with only
`"declined":"requirementFlags"`; a kind that is not in the table one with only
`"declined":"requirementKind:<n>"`.

| Kind | Word | Key | Text |
| --- | --- | --- | --- |
| 0 `conformance` | protocol, indirectable with bit; the bit marks an Objective-C protocol: `objcProtocolReference` | `protocol` | `S: P` |
| 1 `sameType` | mangled name, direct | `type` | `S == T` |
| 2 `superclass` | mangled name, direct | `type` | `S: T` |
| 3 `sameConformance` | declined `sameConformance` | | |
| 4 `sameShape` | mangled name, direct | `type` | `S.shape == T.shape` |
| 5 `invertedProtocols` | parameter index u16, protocol set u16 | `protocols` | `S: ~Swift.Copyable`, `S: ~Swift.Escapable`, or both, joined with `, ` |
| 31 `layout` | u32; 0 is a class, any other `layoutKind` | `layout` | `S: AnyObject` |

**Open case: requirements on Objective-C protocols.** Such a requirement is declined as `objcProtocolReference`, although the image can hold
the name of the protocol behind the word. A later model can read it; until then the requirement is known to be there, and its protocol is not named.

`S` is the text of the subject, `P` the protocol's full name. A reason in the table is the entry's
own `declined`; the entry keeps its `kind`, its flags and its `subject`. `text` is left out when one
of its parts has none. For kind 5 the set names the protocols the subject need not conform to; an
index of `0xffff`, a set of zero or a bit above 1 is `invertedProtocols`.

### 7.4 After the generic context

These parts exist only for a struct or enum and are read only when the context flag `0x20` is set,
from the first multiple of 4 after the generic context, or after the fixed part of a type that is
not generic:

1. with `foreignInitialization`, 4 bytes, and with `singletonInitialization`, 12 bytes, are stepped
   over;
2. with `prespecialized`, `trailing:prespecialized`;
3. a u16 set, bit 0 `noncopyable`, bit 1 `nonescapable`. A set of zero or with another bit is
   `trailing:invertedProtocols`.

A class with `0x20` has `trailing:invertedProtocols`. Version 1 reads nothing else of a class after
its generic context: tables of methods, overrides and initialization belong to a later model.

### 7.5 Fields

`fields` points to a field descriptor: type (mangled name), superclass (mangled name, may be null),
kind u16, record size u16, count u32; 16 bytes. `fieldMetadata` is

- `absent` when the pointer is null;
- `declined:<reason>` when the descriptor is misaligned or not mapped; its kind does not fit the
  type (struct 0, class 1 or 7, enum 2 or 3): `fieldKind`; the record size is not 12:
  `fieldRecordSize`; the count is not the type's field count, or for an enum the sum of its payload
  and empty cases: `fieldCount`; or the records are not mapped;
- `read` otherwise. Only then is there a `fields` list.

A field record is flags u32, type (direct, mangled name, may be null) and name (direct, may be
null). Flags: 1 `indirect`, 2 `mutable`, 4 `artificial`.

- An entry keeps everything that can be read. Its own `declined` is the first of: another flag bit
  (`fieldFlags`); a name that is not a C string.
- `name` is left out when the pointer is null or the name is empty. `-disable-reflection-names`
  leaves that.
- A null type of a case is a case without a payload, and `type` is left out. A null type of a
  struct's or class's field is declined `nullReference` (§5).
- A case can have a type and still count as empty, when the type has no size: `case nothing(())`.
  The cases with a payload come first; the order between the two groups in the source is not
  recorded.

## 8. Type references

### 8.1 Order

First the name is scanned (§5). Then every symbolic reference in it is resolved, in order. Then the
program runs from left to right, and its first failure is the reason. A reference that was declined
fails at its position with `reference:<reason>`.

### 8.2 References

The word `w` of a reference stands right after its control byte, at address `p`. A word of zero is
`nullReference`.

| Byte | Target | On success |
| --- | --- | --- |
| `0x01` | context at `p + w` | a nominal type, a protocol or an opaque type |
| `0x02` | context in the pointer slot at `p + w` | the same |
| `0x09` | function at `p + w`, mapped for one byte | recorded; the program fails at its position with `accessorReference` |
| `0x0a`, `0x0b` | existential shape at `p + w` | an existential shape |
| `0x0c` | Objective-C protocol record at `p + w` | a protocol |
| other | | `symbolicReference:<n>`, `n` in decimal |

A context must have a full name (§6) and then be a class, struct, enum, protocol or opaque type,
else `contextKind:<n>` with the kind found.

**Objective-C protocol record.** Two words, 8 bytes, at a multiple of 4 and mapped. The second is a
direct pointer to a mangled name without references whose value is an existential of exactly one
protocol. That protocol is the result (`So16NSWindowDelegate_p` is `__C.NSWindowDelegate`). Anything
else, a second word of zero included, is `objcProtocolReference`.

**Existential shape.** `0x0a` is declined `existentialShape`. For `0x0b` the record is: a word that
is not interpreted, flags u32, existential type (direct, mangled name), a requirement signature
header of four u16, and, with flag `0x100`, a generalization signature header of four u16 whose
first is the parameter count. Bits 0–7 of the flags are 0, 1 or 2; the other bits that may be set
are `0x100`, `0x200`, `0x800` and `0x1000`. The existential type must be a name without references
whose value is a constrained existential, or an existential metatype of one. In it a generic
parameter of depth 0 stands for the argument with its index, which must be below the parameter
count, 0 without a generalization signature; the arguments follow the reference (`Xj`). There is no
parameter of another depth. The record is at a multiple of 4, its first 12 bytes and then its
headers are mapped, and any other content, a null name included, is `existentialShape`.

Each reference is recorded in `references`, in order, with the keys that apply:

| Key | Value |
| --- | --- |
| `form` | `direct`, or `indirect` when the target came from a pointer slot. Left out for a null word and an unknown control byte. |
| `kind` | the context's kind from §6; `nominal` for an `Mn` symbol; `accessor`; `existentialShape`; `objcProtocol`; `objcClass` (§10). Left out until it is known: for a context, when it is misaligned, its first 8 bytes are not mapped or its kind is not in the table. |
| `address` | the target's address, when the target is local. Left out when it is misaligned or when its first bytes are not mapped: 8 of a context or an Objective-C protocol record, 12 of a shape, 1 of a function or a class name. |
| `symbol` | the imported symbol, when the target is one |
| `name` | the full name; for a shape, the text of its existential type. Left out when the reference is declined. |
| `declined` | the reason |

Protocol positions elsewhere (§7.3, §10) use the same record. There a context must be a protocol, or
a symbol an `Mp`; otherwise `contextKind:<n>` or `importedSymbolKind`.

### 8.3 Program

A mangled name is a program for a stack machine. An operator pops items, top first, and pushes at
most one. An operator that does not find the items it needs is `malformedMangling`; so is a program
that ends inside an operator, or that does not leave exactly one item. That item must be a type, or
a protocol where this contract asks for one or allows it (§8.6, §11). Within one operator the order
is: its characters, the items it pops, its own conditions, the depth.

An operator that is not in §8.4 is `unsupportedOperator:<op>`, where `<op>` is its first character,
and also the next one when the first is `B`, `H`, `Q`, `R`, `X` or `Y`. An `L` without a second `L`,
at the end of the name too, is `unsupportedOperator:L`. The end of the name or a reference where any
other operator needs a character is `malformedMangling`.

Items are: identifier, private name, module, nominal type, any other type, protocol, opaque type,
shape, extension, requirement, conformance, dependent conformance, conformance reference,
retroactive conformance, and marks. In the table

- *type* is a nominal or any other type, but never a protocol;
- *name* is an identifier or a private name;
- *context* is an identifier or a module (both name a module), a nominal type without arguments, or
  an extension;
- *protocol* is a protocol item, or a name and then a context;
- *list of X* is the mark `y` for an empty list, or elements up to and including the first in
  program order, which is followed by the mark `_`: `Si_SSSb` is a list of three;
- *argument lists* are popped as: all types on top, which form one list, then `y`, which ends the
  lists, or `_`, after which the next list follows. The list popped first belongs to the innermost
  level;
- INDEX is `_` for 0 or `<n>_` for n + 1; PARAM is `z` for the first parameter of depth 0, `s` for
  `Self`, `d` INDEX INDEX for depth first + 1 and index second, or INDEX for depth 0 and index INDEX
  + 1. A number above 2^31 − 1 as it is written is `malformedMangling`, and so is a depth or an index
  of a parameter above it.

**Identifiers** start with a digit. `<n>` is followed by a run of n characters. A leading `00` is
Punycode: `<n>`, an optional `_`, and a run of n characters that is decoded. Any other leading `0`
starts word substitution, and then these steps repeat:

1. While word substitution is on and the next character is a letter, that word is appended, counted
   from `a` or `A`. An upper-case letter turns word substitution off.
2. A `0` ends the identifier.
3. `<n>` and a run of n characters are appended.
4. With word substitution off, the identifier ends. Otherwise step 1 follows.

`0aB4Name` is word 0, word 1 and `Name`; `0A0` is word 0. A run of 0 characters, a run that contains
a reference, a word that does not exist and an empty identifier are `malformedMangling`.

*Words* are numbered from 0 in the order they appear in the runs of the same name's identifiers. A
word starts at a character that is neither a digit nor `_`. It ends before `_`, at the end of the
run, or before an upper-case letter that follows a character that is not upper-case. Only words of
two or more characters count, and only the first 26. Punycode, substituted words and referents give
none.

*Punycode* is RFC 3492 with the digits `a`–`z` for 0–25 and `A`–`J` for 26–35 and the delimiter `_`.
A decoded value from `0xd800` to `0xd87f` stands for the ASCII character `value − 0xd800`; any other
surrogate or a value above `0x10ffff` is `malformedMangling`.

**Substitutions.** The operators marked + in §8.4 append what they push to the substitution list, in
program order, and so does each context reference and each Objective-C protocol reference, but not a
reference to an opaque type. This includes everything inside conformances that are parsed and
dropped. After `A`: a lower-case letter pushes that entry (`a` is 0) and goes on; an upper-case
letter pushes it and ends; a number before a letter pushes that many copies, and 0 pushes one; `A_`
is entry 26, and `A<n>_` entry n + 27. A missing entry and a number of copies above 2,048 are
`malformedMangling`.

**Depth.** An item made from no other item has depth 1. Any other has 1 + the greatest depth among
the items its operator popped, dropped conformances included. A substitution keeps its depth. The
value of `Xj` has the depth of the shape's existential type plus the greatest depth among the
arguments and conformances it popped, or 0 when it popped none. More than 512 is `depthLimit`,
checked when the item is made.

### 8.4 Operators

A `+` in the last column means that the result joins the substitution list.

| Operator | Pops, top first | Pushes | |
| --- | --- | --- | --- |
| digit … | | identifier | + |
| `LL` | identifier, identifier | private name: the second one popped. The first, a discriminator, is dropped. | |
| `s`, `So`, `SC` | | module `Swift`, `__C`, `__C_Synthesized` | |
| `S`, `Sc` and a letter | | standard type (nominal) or protocol of §8.7. A number up to 2,048 right after `S` pushes that many copies, and 0 pushes one: `S2i`, `S2cA`. An unknown letter is `malformedMangling`. | |
| `A` … | | substitutions | |
| `C`, `O`, `V`, `a` | name, context | nominal type | + |
| `P` | name, context | protocol | + |
| `E` | identifier or module, nominal type without arguments | extension of that type, declared in that module | |
| `G` | retroactive conformances, argument lists, nominal type without arguments | nominal type with arguments | + |
| `Sg` | type | `Swift.Optional` with that argument | + |
| `x`, `q` PARAM | | generic parameter | |
| `Qz`, `Qy` PARAM, `Qx` | member; for `Qx` then a type | member of the first parameter, of PARAM, or of the type | + |
| `QZ`, `QY` PARAM, `QX` | list of members, without `y`; for `QX` then a type | member of a member …, in program order | + |
| `t` | list of elements | tuple | |
| `QP` | list of types | pack | |
| `Qp` | type (the count), type (the pattern) | pack expansion | |
| `$` INDEX, `$n` INDEX | | integer INDEX, or its negative; the negative of 0 is 0 | |
| `B` and one of `A b B c D d e I j o O p P t w` | | built-in type | |
| `Bf<n>_`, `Bi<n>_` | | built-in type with a size from 1 to 4,096 | |
| `Bv<n>_` | built-in type, not a fixed array | built-in vector of n from 1 to 4,096 | |
| `BV` | type (the element), type (the count) | built-in fixed array | |
| `p` | list of protocols | existential | |
| `Xl` | list of protocols | existential with `AnyObject` | |
| `Xc` | type (the superclass), list of protocols, not empty | existential with a superclass | |
| `XP` | list of requirements, without `y`; type | constrained existential | |
| `Xj` | retroactive conformances, all types on top, shape | constrained existential, or its metatype, with these arguments. A number of arguments other than the parameter count of the shape, which is 0 without a generalization signature, is `existentialShape`. | |
| `m` | type | metatype | |
| `Xp` | type | existential metatype | |
| `Rs` PARAM | type | requirement `PARAM == type` | |
| `RS` | type (the subject), type | requirement | |
| `Rt` PARAM | member, type | requirement on that member of PARAM | + the member |
| `RT` PARAM | list of members, without `y`; type | requirement on that member of a member of PARAM | + the member |
| `Ri` INDEX PARAM | | requirement: PARAM need not be `Copyable` (0) or `Escapable` (1); another INDEX is `invertedProtocols` | |
| `Ya`, `Yb`, `K`, `YA`, `YC`, `YT` | | marks: `async`, `@Sendable`, `throws`, `@isolated(any)`, `nonisolated(nonsending)`, `sending` result | |
| `YK`, `Yc` | type | marks: `throws(E)`, global actor | |
| `c`, `XE`, `XB`, `XL`, `XC`, `XK`, `XA` | `YT`?; one of `YA`, `YC`, `Yc`?; `K` or `YK`?; `Yb`?; `Ya`?; parameters; result | function type. Parameters and result are each a type, or `y` for `()`. | |
| `z`, `h`, `n`, `Yi`, `Yu` | type | type with `inout`, `__shared`, `__owned`, `isolated`, `sending` | |
| `Xo`, `Xu`, `Xw` | type | type with `unowned`, `unowned(unsafe)`, `weak` | |
| `Qo` INDEX | retroactive conformances, argument lists, opaque type | opaque result number INDEX with these arguments | + |
| `y`, `_`, `d` | | marks | |
| `HP`, `Hp` | protocol | conformance reference | |
| `HC` | list of any conformances; a conformance reference, or an identifier or module and then a protocol; type | conformance | |
| `HX` | list of any conformances | conformance | |
| `HD` INDEX | protocol, type | dependent conformance | |
| `HI` INDEX | protocol, dependent conformance | dependent conformance | |
| `HA` INDEX | protocol, type, dependent conformance | dependent conformance | |
| `HO` | type, dependent conformance | conformance | |
| `g` INDEX | conformance or dependent conformance | retroactive conformance | |

- A *member* is a protocol item when there is one on top, then an identifier.
- An *element* of a tuple is, top first, its `_` when it is the first, the mark `d` for a variadic
  one, an identifier as its label, and a type; mark and label are optional.
- *Any conformance* is a conformance or a dependent conformance. They are parsed and dropped. An
  INDEX of 0 after `HD`, `HI` or `HA` is `malformedMangling`.

**Levels.** Every class, struct, enum and type alias of a nominal type's chain takes one argument
list, generic or not, from the innermost outwards; an extension passes the lists on to the type it
extends. A list may be empty (`y_SiG` on `Outer.Inner` is `Outer.Inner<Int>`). When the lists run
out, the remaining outer levels have no arguments. A list left over is `genericArguments`. The
number of arguments is not checked against the descriptors. A nominal type whose name is in
guillemets (§8.6) has no levels: it takes all lists as one, outermost first.

### 8.5 Text

`text` is what `swift-demangle -compact` prints for the complete name, with five differences:

1. A private name is written without its discriminator: `Kinds.Hidden`.
2. An extension context is written without its generic signature:
   `(extension in Main):Main.Box<Swift.Int>.InBoxExt<Swift.String>`.
3. An opaque result is `<<opaque return type in PARENT>>.N` for a local descriptor and
   `<<opaque return type of SYMBOL>>.N` for an imported one. Its arguments, if any, follow as one
   list, outermost first: `<A, B>`.
4. A type declared in a function is `Kinds.Choice`: the image does not name the function.
5. The tool stops at its own depth limit and prints `<<too complex>>` for the rest. `text` is whole
   up to the limits of §8.3.

| Value | Text |
| --- | --- |
| nominal type | the chain joined with `.`, each level followed by its arguments, if any, as `<A, B>`, or written as the next three rows say: `(extension in Main):[Swift.Int].Inner<Swift.String>` |
| `Swift.Optional<T>` | `T?`, with `(T)?` for a type that is not simple |
| `Swift.ImplicitlyUnwrappedOptional<T>` | the same with `!` |
| `Swift.Array<T>`, `Swift.Dictionary<K, V>` | `[T]`, `[K : V]`, with exactly that number of arguments |
| generic parameter, member | `A`, `B1`, `Self`; `A.Swift.Sequence.Element`, or `A.Element` without a protocol |
| tuple | `(A, label: B, C...)`; `()` |
| pack, pack expansion | `Pack{A, B}`; `repeat T` |
| integer | decimal, with `-` |
| existential | `Any`; `P`; `P & Q`; `P & Swift.AnyObject`; `Swift.AnyObject`; `Base & P & Q` |
| constrained existential | `any E<R, R>`: `any Kinds.Source<Self.Kinds.Source.Element == Swift.Int>`, `any Any<Self: ~Swift.Copyable>` |
| metatype `m` | `T.Protocol` when `T` is a value of `p`, `Xl`, `Xc` or `Xp`, else `T.Type`; `(T)` for a type that is not simple |
| existential metatype `Xp` | `T.Type`, never with parentheses: `P & Q.Type` |
| type with a modifier | the word, a space, the type |
| function type | see below |

A type is *simple* when it is a nominal type, a generic parameter, a member, a tuple, a pack, an
integer, a built-in type, a metatype of either kind, an existential of `p` with at most one
protocol, or `Swift.AnyObject` alone. Every other type is not: functions, compositions, constrained
existentials, opaque results, pack expansions, and types with a modifier.

A function type is, in this order: `@autoclosure ` (`XK`, `XA`), `@convention(block) ` (`XB`),
`@escaping @convention(block) ` (`XL`) or `@convention(c) ` (`XC`); `@isolated(any) `, `@Actor ` or
`nonisolated(nonsending) `; `@Sendable `; the parameters; ` async`; ` throws` or ` throws(E)`;
` -> `; `sending `; the result. Parameters are the text of a tuple, `()` for `y`, or any other type
in parentheses. `c` and `XE` have no prefix.

Built-in types are listed in §8.7.

### 8.6 Imported names

A context can be an imported symbol. It is `$s`, an entity and a suffix; any other symbol is
`importedSymbolKind`.

| Suffix | Context | Entity | Name |
| --- | --- | --- | --- |
| `Mn` | nominal type | a program that leaves one nominal type without arguments | its text |
| `Mp` | protocol | a standard protocol (`SH`), or a name and a context with nothing after them, not even `P` | its text |
| `MXM` | module | one identifier | the identifier |
| `MQ` | opaque type | not parsed | `<<opaque return type of SYMBOL>>` |
| `MXE`, `MXX` | extension, anonymous context | not parsed | `«SYMBOL»` |

The entity is read with the grammar above, with its own substitutions and words. When it does not
give what the table asks for, the name is the symbol itself in guillemets, `«$s…»`, and the
reference is still good. SYMBOL is the symbol as §4.1 writes it.

The module of an `Mn` or `Mp` entity is its outermost context, or the module that declares the
extension when there is one in its chain, the innermost if several. An `MXM` symbol is a module
itself. A name in guillemets and an `MQ` symbol give none.

In a mangled name, `Mn` is a nominal type, `Mp` a protocol and `MQ` an opaque type. The other
suffixes can only be parents, or the retroactive context of a conformance; elsewhere they are
`importedSymbolKind`.

### 8.7 Standard names

After `S`, all in the module `Swift`:

| | |
| --- | --- |
| types | `A` AutoreleasingUnsafeMutablePointer, `D` Dictionary, `I` DefaultIndices, `J` Character, `N` ClosedRange, `O` ObjectIdentifier, `P` UnsafePointer, `R` UnsafeBufferPointer, `S` String, `V` UnsafeRawPointer, `W` UnsafeRawBufferPointer, `a` Array, `b` Bool, `d` Double, `f` Float, `h` Set, `i` Int, `n` Range, `p` UnsafeMutablePointer, `q` Optional, `r` UnsafeMutableBufferPointer, `s` Substring, `u` UInt, `v` UnsafeMutableRawPointer, `w` UnsafeMutableRawBufferPointer |
| protocols | `B` BinaryFloatingPoint, `E` Encodable, `F` FloatingPoint, `G` RandomNumberGenerator, `H` Hashable, `K` BidirectionalCollection, `L` Comparable, `M` MutableCollection, `Q` Equatable, `T` Sequence, `U` UnsignedInteger, `X` RangeExpression, `Y` RawRepresentable, `Z` SignedInteger, `e` Decodable, `j` Numeric, `k` RandomAccessCollection, `l` Collection, `m` RangeReplaceableCollection, `t` IteratorProtocol, `x` Strideable, `y` StringProtocol, `z` BinaryInteger |

After `Sc`, also in `Swift`:

| | |
| --- | --- |
| types | `C` CheckedContinuation, `E` CancellationError, `G` TaskGroup, `J` UnownedJob, `M` MainActor, `P` TaskPriority, `S` AsyncStream, `T` Task, `c` UnsafeContinuation, `e` UnownedSerialExecutor, `g` ThrowingTaskGroup, `s` AsyncThrowingStream, `t` UnsafeCurrentTask |
| protocols | `A` Actor, `F` Executor, `I` AsyncIteratorProtocol, `f` SerialExecutor, `h` TaskExecutor, `i` AsyncSequence |

`So`, `SC` and `Sg` are not among them: §8.4 lists them.

Built-in types are written with `Builtin.` before their names:

| | |
| --- | --- |
| one letter after `B` | `A` ImplicitActor, `b` BridgeObject, `B` UnsafeValueBuffer, `c` RawUnsafeContinuation, `D` DefaultActorStorage, `d` NonDefaultDistributedActorStorage, `e` Executor, `I` IntLiteral, `j` Job, `o` NativeObject, `O` UnknownObject, `p` RawPointer, `P` PackIndex, `t` SILToken, `w` Word |
| with a number | `Bf32_` FPIEEE32, `Bi64_` Int64, `Bi8_Bv16_` Vec16xInt8 |
| `BV` with the count 4 and the element `Si` | `FixedArray<4, Swift.Int>` |

## 9. Protocols

A record is an indirectable pointer with bit. It is checked in this order:

1. It is not null.
2. Bit 1 is clear: `protocolRecordBit`.
3. A pointer slot resolves (§4.1), and to a local address: `importedProtocolRecord`.
4. The descriptor is not a duplicate (§3).
5. The descriptor has a full name (§6).
6. Its kind is protocol: `contextKind:<n>`.

Kind-specific bits, numbered from bit 16 of the flags word: 0 is clear when only classes can conform
(`classConstrained`); 1 is `resilient`; 2–7 are a special protocol, 0 for none and 1 for `special`
`error`. Every other set bit is unrecognized, and so are bits 2–7 when they hold another value.
`unrecognizedFlags` holds those bits in their positions in the flags word. When it is not zero,
`requirementSignature:unrecognizedFlags` is declined and nothing after the fixed part is read.

After the fixed part come, in this order:

1. `requirementSignature`: 12 bytes for each entry (§7.3).
2. `requirements`: 8 bytes each, flags u32 and a default implementation (direct, may be null).
3. The associated type names, which the fixed part points to: one string with one space between
   names. Their number must be the number of requirements of kind `associatedType`, a null pointer
   and an empty string counting as no names, and no name may be empty:
   `associatedTypes:associatedTypeNames`.
   `associatedTypes` lists them, and the n-th is also the `associatedType` of the n-th such
   requirement.

When one of them cannot be read, `<part>:<reason>` is declined, and nothing after it is read.

Flags of a requirement: kind in bits 0–3, `0x10` `instance`, `0x20`, and a discriminator in bits
16–31 that is not reported.

| Kind | | `0x20` | Default |
| --- | --- | --- | --- |
| 0 | `baseProtocol` | unrecognized | `default` |
| 1, 2, 3, 4 | `method`, `init`, `getter`, `setter` | `async` | `default` |
| 5, 6 | `readCoroutine`, `modifyCoroutine` | `calleeAllocated` | `default` |
| 7 | `associatedType` | unrecognized | `defaultType` when bit 0 of the target is set: the mangled name at the target with bit 0 cleared; otherwise `default` |
| 8 | `associatedConformance` | unrecognized | `default`, with bit 0 cleared |

`index` is the position of the requirement in the list, from 0. `default` is an address that must be
mapped for one byte. Another kind gives an entry with only `index` and
`"declined":"requirementKind:<n>"`, whatever its bits. With an unrecognized bit, which includes bits 6–15, the entry
has `unrecognizedFlags` and `"declined":"unrecognizedFlags"`, and its default is not read.

## 10. Conformances

A record is a direct pointer. It is checked in this order:

1. It is not null.
2. The descriptor is not a duplicate (§3).
3. Its address is a multiple of 4, and its 16 bytes are mapped.

The descriptor is: protocol (indirectable), type (one word), witness table (direct, may be null),
flags u32.

| Flag bits | Meaning |
| --- | --- |
| 3–5 | type reference kind |
| 6 | `retroactive` |
| 7 | `synthesizedNonunique` |
| 8–15 | number of conditional requirements |
| 16 | `resilientWitnesses` |
| 17 | `genericWitnessTable` |
| 18 | `conformanceOfProtocol` |
| 19 | `globalActorIsolation` |
| 24–31 | number of conditional pack descriptors |

The other bits are unrecognized. The named ones are `traits`.

- `protocol` is a reference record in a protocol position (§8.2).
- `type` is a reference record. Kind 0 is a direct pointer to a descriptor and kind 1 a pointer slot
  that holds one, `direct` and `indirect`; the context must be a class, struct or enum, or an `Mn`
  symbol. Kind 2 is a direct pointer to the name of an Objective-C class, a C string that is not
  empty (`emptyName`): form `direct`, kind `objcClass`, name `__C.NSString`. Another kind has only
  `"declined":"typeReferenceKind:<n>"`, whatever the word holds.
- `witnessTable` is an address that must be mapped for one byte, else
  `witnessTable:unmappedAddress`.

After the fixed part come, in this order, the parts that the flags announce:

1. with `retroactive`, 4 bytes: a context of any kind, indirectable. `retroactiveContext` is its
   reference record.
2. `conditions`: 12 bytes for each conditional requirement (§7.3).
3. 8 bytes for each pack descriptor, stepped over.
4. with `resilientWitnesses`: a u32 count, then 8 bytes for each witness, stepped over.
5. with `genericWitnessTable`: 12 bytes, stepped over.
6. with `globalActorIsolation`: 8 bytes. The first word is the actor's type (direct, mangled name),
   `globalActor`; the second is not interpreted.

With an unrecognized flag bit `trailing:unrecognizedFlags` is declined and none of these is read.
When the bytes of an item are not mapped, its part is declined `unmappedAddress` and nothing after
it is read; the parts are `trailing` for 1, `conditions` for 2, `witnesses` for the count of 4 and
`globalActor` for 6.

## 11. Associated types and built-in layouts

**Associated types.** A record is walked (§3): conforming type (direct, mangled name), protocol
(direct, mangled name), count u32, record size u32, which must be 8; then 8 bytes for each entry, a
name (direct) and a type (direct, mangled name). `protocol` is a type reference whose value must be
a protocol. The `declined` of an entry is about its name; `nullReference`, `emptyName` or the reason
for which it is not a C string.

If the expanded type name exceeds the text limit in §5, the entry keeps its name and
`type.declined` is `textLimit`. This counts once in `typeReferences.declined` for that
occurrence. The section counts the enclosing record as read. The reader continues with
the remaining entries and records. The image and document limits in §2 and §3.1 still apply.

**Built-in layouts.** A record is: type (direct, mangled name), size u32, a word, stride u32, extra
inhabitants u32. The word holds the alignment in bits 0–15 and `bitwiseTakable` in bit 16; with
another bit set the record is declined `builtinFlags`.

**Field descriptors.** Every record of `__swift5_fieldmd` is walked with the head of §7.5 and record
size 12. A kind above 7 is declined `fieldKind`, also when a type points to the descriptor. A
descriptor that the `fields` pointer of an entry of `types` names is `read` there, whatever that
entry says about it, unless the walk stops at it. Any other is an entry of `unattachedFields`, with the type, the superclass and
the fields it records itself. In such an entry a null type of a field is allowed, `type` is then
left out, and no count is compared. Its own type may be a protocol.

## 12. Document

### 12.1 Form

Documents are compared as bytes: one JSON object, keys in byte order, no spaces or line breaks
outside strings, one final line feed. Integers are decimal. In strings, `"` and `\` are escaped with
`\`; U+0008, U+0009, U+000A, U+000C and U+000D are `\b \t \n \f \r`; every other character outside
U+0020–U+007E is `\u` and four lower-case hexadecimal digits, as a surrogate pair above U+FFFF. A
name from the image can therefore never reach a terminal or a log as a control character. (This is
Python's `json.dumps` with `sort_keys` and the separators `,` and `:`.)

An object has only the keys below. A key marked `!` is always there. Any other key is left out when
it does not apply, and when its value would be false, an empty list, an empty object or an empty
string. Zero is a value and is written.

- Addresses are strings: `0x` and lower-case hexadecimal without leading zeros.
- `flags` and `unrecognizedFlags` are integers.
- `declinedAt` of a section is an object from reason to the addresses of the records declined for it,
  ascending, each once. A remainder is at its own address; a walked record at its head.
- A `declined` value on a single object is a reason; on a type, protocol or conformance it is a list
  of `part:reason`; in `sections` and `typeReferences` it is an object from reason to count.
- The top-level lists of records and `contexts` are ordered by address. Lists inside an entry keep the stored
  order, except `traits` and a list of `declined` parts, which are sorted by bytes and hold no
  string twice. `sections` follows the table of §3 and names only sections that are there.

### 12.2 Objects

```
document      kind! schemaVersion! model! pointerModel! image! sections! uninterpretedSections! types! protocols! conformances!
              associatedTypes! builtinLayouts! unattachedFields! typeReferences! contexts!
              contextsDeclined declinedAtDeclined
image         architecture! fileType! bytes! sha256! uuid imageBase! platform minimumOS sdk swiftABI swiftLanguage pointers!
pointers      encoding! formats importsFormat importCount
section       name! address! bytes! records! read! declined declinedAt
context       address! kind! flags! name parent parentSymbol parameters parametersReason scopeParameters extends
              protocolExtension requirements constraints mangledName discriminator discriminatorReason
type          address! kind! name! module private section! flags! unrecognizedFlags traits accessor generic superclass
              fieldMetadata! fields payloadCases emptyCases payloadSizeOffset fieldOffsetVector declined
generic       parameters requirements conditionalProtocols
parameter     name kind! key
requirement   kind subject type protocol layout protocols key pack value text declined
field         name type mutable indirect artificial declined
typeRef       mangled references text declined
reference     form kind address symbol name declined
protocol      address! name! module private flags! unrecognizedFlags classConstrained resilient special associatedTypes
              requirementSignature requirements declined
protocolReq   index! kind instance async calleeAllocated associatedType defaultType default unrecognizedFlags declined
conformance   address! type! protocol! flags! unrecognizedFlags traits conditions globalActor witnessTable retroactiveContext declined
assocType     address! conforming! protocol! types!
associated    name type! declined
builtin       address! type! size! alignment! stride! extraInhabitants! bitwiseTakable
unattached    address! kind! type! superclass fields
typeReferences total! read! declined
```

| Key | Value |
| --- | --- |
| `kind`, `schemaVersion`, `model`, `pointerModel` of the document | as at the top of this contract |
| `fileType` | `execute`, `dylib`, `bundle` |
| `bytes`, `sha256` | size and lower-case digest of the slice |
| `platform` | the integer in `LC_BUILD_VERSION` |
| `minimumOS`, `sdk` | `major.minor.patch`, always three numbers |
| `swiftABI`, `swiftLanguage` | an integer; `major.minor` |
| `encoding` | `chained` when there is at least one chained-fixups command, else `none` |
| `formats`, `importsFormat`, `importCount` | written only when the header rule of §4.1 holds and the per-image table lies inside the data with no more entries than there are segments. `formats` lists the distinct pointer formats of its nonzero entries that lie inside the data, ascending |
| `name`, `address`, `bytes` of a section | its name without the segment, its address and size |
| `address` of an entry | of a type, protocol or conformance, its descriptor; of any other entry, its record |
| `kind` of a type | `struct`, `enum`, `class` |
| `section` of a type | the name of the section whose record listed it |
| `payloadCases`, `emptyCases` | always written for an enum |
| `fieldOffsetVector` | always written for a struct or class |
| `superclass`, `subject`, `globalActor`, `conforming`, `defaultType`; `type` except in a conformance; `protocol` of an associated type record | typeRef |
| `protocol` of a requirement and a conformance, `type` of a conformance, `retroactiveContext` | reference |
| `conditions`, `requirementSignature`, `requirements` of `generic` | list of requirement |
| `requirements` of a protocol | list of protocolReq |
| `types` | list of associated |
| `associatedTypes` of a protocol | the names in order |
| `layout` | `AnyObject` |
| `protocols`, `conditionalProtocols` | `Copyable`, `Escapable`, in bit order |
| `kind` of unattached fields | `struct`, `class`, `enum`, `multiPayloadEnum`, `protocol`, `classProtocol`, `objcProtocol`, `objcClass` for 0–7 |

`module` is left out when the walk ends at an imported symbol that gives none (§8.6).

`typeReferences` counts the typeRef objects in the document, once for each time they are written:
`read` those with `text`, `declined` the others by reason, `total` both.

### 12.3 Declined parts

| Record | Parts |
| --- | --- |
| type | `accessor`, `generic`, `trailing` |
| protocol | `requirementSignature`, `requirements`, `associatedTypes` |
| conformance | `witnessTable`, `trailing`, `conditions`, `witnesses`, `globalActor` |

A failure that is already recorded inside a typeRef, reference, requirement, field, protocol
requirement or associated type is not repeated in its owner's list. `fieldMetadata` alone carries
the reasons that concern a type's field descriptor. When a part cannot be located because an earlier
part failed, only the first one that failed is named.

### 12.4 What never refuses an image

`contexts` and `declinedAt` repeat where things are. They are added after everything else is counted
for §3.1, first every `declinedAt`, then `contexts`. Each is written whole when its items and string
bytes still fit under both limits, and is otherwise left out whole: `declinedAtDeclined` or
`contextsDeclined` is then `documentLimit`, and `contexts` is empty.

Building `contexts` has its own work bound of 16,777,216 units: 64 for each row, the bytes of each
mangled name that it states, and for each requirement, once for each address, 12 and the bytes of its
text. Past it, `contextsDeclined` is `workLimit` and `contexts` is empty; `workLimit` met while building
it (§3.1) does the same. None of this counts toward the work of §3.1. So no image that reads without
these facts is refused because of them. The reasons are not counted.

## 13. Checks

1. **Toolchain truth.** Each compiled fixture is built from owned source and stripped. The
   compiler's symbol names in an unstripped twin, its IR and its syntax tree, `dyld_info` and
   `swift-demangle` say what must be found at each address, without a metadata reader. The document
   must hold every expected item, no other, and no declined value beyond those the expectation
   explains. The assembled images of checks 3 and 4 have no such source.
2. **Two readers.** The document of the reference reader is committed for each compiled fixture,
   after it has passed check 1. Both readers must reproduce its bytes.
3. **Mangled names.** A committed table of names, with their references, holds the text
   `swift-demangle` gives for the equivalent complete name, or the reason for which this contract
   declines it. 23 texts have no such name and rest on this contract alone: 22 hold a symbol in
   guillemets (§8.6), and one is a type of depth 512, which the tool does not print.
4. **Cases and changed copies.** Two committed tables of cases change some bytes of an assembled
   image (wrong counts, flags and pointers, loops, limits, names that grow) and list the values that
   this contract calls for, worked out by hand. A third table holds the digest of the reference
   reader's document, or its refusal code, for each case and for 1,000 copies of the images with one
   changed word. Both readers must reproduce it.
5. **Symbols are not evidence.** A copy of a fixture whose symbol and string tables are overwritten
   gives the same document apart from `image.sha256`.
6. **Accounting.** For every section, `records` equals `read` plus the declined counts, and `read`
   equals the number of entries those records produced, where a field descriptor that an entry of
   `types` points to counts as one.
