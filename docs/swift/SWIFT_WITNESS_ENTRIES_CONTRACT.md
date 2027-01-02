# Swift protocol witness entries

Document `airs.swift-witness-entries`, schema 1, model `swift-witness-entries-v1`.
The unit is a stored entry of a conformance. A caller may never use that entry.
The file is data. The reader never opens another binary, invokes a demangler or runs
the selected program.

## 1. Evidence

Use the [metadata](SWIFT_RUNTIME_METADATA_CONTRACT.md) (M),
[function map](SWIFT_FUNCTION_MAP_CONTRACT.md) (F) and
[dispatch slots](SWIFT_DISPATCH_SLOTS_CONTRACT.md) (D) from the same traversal of one
ARM64 slice. Their refusals apply. Read the pointer formats of D, including authenticated
pointers. Preserve the unslid virtual addresses. A local witness can be an adapting
thunk. Its address is the entry named by the table. Do not follow its branches to a
different implementation.

A complete entry describes what is stored and, for a callable entry, the incoming
placement under §4. Placement always depends on a declaration and a calling convention.
A declaration supplied by the user is an explicit assumption about that slice. A
complete entry using it is conditional on its accuracy. No symbol-table name, calling
instruction, implementation body, neighboring table or other installed library fills a gap.

## 2. Inventory

The `sections` array keeps D's section counts. In M's order emit one `conformances`
row per conformance with its `address`, `type` and `protocol` references and `tables`
in D order. Each table keeps its address, kind and available `reason`, `unread`,
`provisional`, `dynamic` and `wordsReason`. A header without tables says `noTable`
or gives the first declined part. Unread defaults, missing words and a pattern awaiting
instantiation remain explicit. The inventory concerns the supplied image only.

Use D's `protocolWitness` and `runtimeWitness` tables. Attribute slots by both table
kind and address to the unique proven table. Refuse an ambiguous owner with
`ambiguousWitnessTable`. Leave out the
conformance header word. In D slot order, emit an entry even for an unknown slot.
Then emit the bounded words of untyped imported patterns in D table and word order.
These have a `wordIndex` and no inferred requirement index. Every entry identifies its
`conformance`, `table`, `tableKind`, source address `from`, `witnessWord` and `content`. Join the
conformance by address for protocol and conforming type. Keep D's evidence for the
address of a declaration or its imported symbol, the stored code or data, an imported
target and an async record when available.

For an ordinary table the requirement index is zero-based after the header. For a
resilient pair, use the requirement descriptor named by its first relative word and
the target of its second relative word (F §6 and D §4). A pair's order in the
conformance never establishes a requirement index. An imported descriptor can acquire
an index only from §5. Local roles follow M §9, including `init` for an initializer
and `modifyCoroutine` for a modify accessor. A stored base protocol names a witness
table. An associated type can hold an encoded type reference. An associated conformance
can name an accessor through that reference. These are data entries. Report the
`witnessTable`, `typeName` or separate `accessor` as applicable without treating a
data address as callable code. For an async record retain both the record and the
function it names. Empty entries and imports never acquire a local implementation.

`from` is the start of the pair for a resilient witness and the address of the
word otherwise. `witnessWord` is `from + 4` for a resilient witness and `from`
otherwise. Write all addresses in canonical lowercase hexadecimal. Retain D's
`declaration` or `declarationSymbol`, `function`, `asyncRecord`, `contextSize`,
`symbol`, `target`, `value`, `empty`, `witnessTable`, `typeName` and `accessor`
when present. Write the requirement's `index` and `kind` when established.

## 3. When a declaration is available in the image

For a local requirement, a regular exported Swift descriptor at its exact address
can supply a signature. Require a single regular export for the protocol descriptor
at its address as well. For an imported requirement use the exact pair of protocol and
requirement symbols from the bind records. Remove just the leading Mach-O underscore
from exports. Compare every available supported owner spelling from the protocol
descriptor and the member descriptor with each other and with M's name, byte for
byte. A disagreement gives `declarationMismatch` even with a supplied declaration.

Only one export command is accepted, `LC_DYLD_EXPORTS_TRIE`, `LC_DYLD_INFO` or
`LC_DYLD_INFO_ONLY`, with an in-file trie of at most 8 MiB. Read unsigned LEB128
values of at most 64 bits. Traverse child offsets once each, starting at zero.
Reject incomplete terminals, missing child counts or terminators, empty edges,
repeated offsets, overlapping encodings and out-of-range child offsets. Keep only regular terminals with
flags 0 or 4 and one image-relative address, added without overflow. Ignore aliases
at an address and duplicate names at different addresses. The limits are 65,536 nodes,
1,024 bytes per name (including re-export names) and 16 MiB summed over all path prefixes.
A malformed or excessive
trie supplies no signatures. A missing export never hides an entry.

The supported spelling is `$s`, a module and a protocol identifier followed by `Mp`.
Each identifier is a nonzero decimal byte length without leading zeros followed by that
many ASCII identifier characters, starting with a letter or underscore. The requirement
has the identical prefix up to `Mp`, then `P`, one member identifier, a suffix below
and `Tq`. Require a full match. Other spellings need §5.

| Suffix | Role and declaration |
| --- | --- |
| `SiyF` | instance method returning Int with no arguments |
| `yS2iF` | instance method taking one Int and returning Int |
| `yySiF` | instance method taking one Int and returning Void |
| `Sivg`, `SivgZ` | instance or static getter returning Int |
| `Sivs` | instance setter taking Int |
| `SivM` | instance modify accessor of an Int property |

The method forms also admit `K`, `Ya` or `YaK` immediately before the final `F`
for throwing, async or both. Do not deduce the lowering of a dependent type merely
from its spelling. Where independent evidence disagrees the entry is unknown.

## 4. Incoming placement

The supported declarations have a single `swiftself`, a trailing Self metadata
argument and a trailing Self witness table argument. They have no method-level generic
arguments, packs, additional indirect results or other hidden parameters. The
[Darwin ARM64 calling convention in LLVM](https://github.com/llvm/llvm-project/blob/main/llvm/lib/Target/AArch64/AArch64CallingConvention.td)
assigns the special registers. The owned compiler examples in
[the fixture notes](../../fixtures/swift-witness-entries/README.md) distinguish
the Swift parameter roles. A register need not be read by a particular implementation.
An optimized wrapper can leave a pointer parameter unnamed. Its position is observable
in LLVM, while its role follows from the declaration and the convention.

- `self` is x20. The receiver is the instance or its metatype as stated by the
  declaration. A static requirement and an initializer take the metatype.
- Each ordinary Int parameter takes the next x register starting at x0. The
  caller-allocated modify coroutine has a buffer in x0 and no ordinary parameter.
  The next two x registers in order carry `metadata` and `witnessTable`.
- A single opaque indirect result (`opaqueSelf` or `opaqueAssociated`) takes
  `indirectResult` in x8. These declarations explicitly require indirect lowering.
  An ordinary Int or Void result has no indirect result argument.
- A synchronous throwing method receives `error` in x21. An async method receives
  `asyncContext` in x22. A throwing async entry has no synchronous error argument.
  Nothing here describes its resumed parts.

The reader handles methods with zero through six Int parameters, Int or Void results
and all four effects. It also handles synchronous methods with an opaque result, an
initializer with a single opaque Self result, a getter of Int or an opaque associated
type, an ordinary setter of Int, and a caller-allocated modify accessor. The latter
four forms are synchronous and nonthrowing. Getter and modify have no ordinary
parameters. A setter takes one. Setter and modify have result Void in this notation.
Other shapes stay unknown. The registers describe entry into the witness, never a
call made by that witness.

## 5. Supplied declarations

`--declarations` accepts one optional, canonical JSON document (M §12.1, one
line ending in a line feed) of at most 1 MiB, from a regular file with no final symlink.
The exact keys are `kind`
(`airs.swift-witness-declarations`), `schemaVersion` (1), `sha256` (M's lowercase
slice digest) and `requirements` (an array with at most 4,096 items). A document
cannot supply function addresses or register numbers. Duplicate keys, unknown fields,
wrong types, repeated declarations or two declarations at the same index in one
protocol refuse the declaration input with `invalidDeclarations`. A different slice
gives `declarationImage`. The digest establishes which bytes the user meant. It
cannot establish whether a supplied declaration is true.

A requirement has `protocol`, `declaration`, `index` (0 through 65,535) and
`kind`. The two identifiers are both canonical lowercase hex addresses in the
slice or both literal Swift symbols beginning with `$s`, respectively ending in
`Mp` and the appropriate `Tq`, `Tb`, `Tl` or `Tn`. Use the descriptor's
address, never the address of its code. The key is the pair of identifiers.
A data kind (`baseProtocol`, `associatedType`, `associatedConformance`) has only
those fields. The six callable kinds in D §4 also take all four signature fields.

| Field | Values |
| --- | --- |
| `receiver` | `instance` or `metatype` |
| `parameters` | array of zero through six `Int` entries |
| `result` | `Int`, `Void`, `opaqueSelf`, `opaqueAssociated` |
| `effects` | `sync`, `throws`, `async`, `asyncThrows` |

Identifiers use at most 1,024 ASCII bytes in the range 33 through 126. A symbol
has at least one byte between its prefix and suffix. Omit unsupported requirements.
A supplied declaration must agree with the image's available index, role, receiver,
async form and any signature read by §3. For a local function, the presence of
an async record must agree with the declaration, even on an imported requirement.
Unmatched declarations supply nothing.

## 6. Result

The header gives `kind`, `schemaVersion`, `model`, the four upstream model names
(`metadataModel`, `functionModel`, `pointerModel` and `dispatchModel`),
`image`, `sections` and `counts`. `conformances` and `entries` are arrays, even
when empty. Each entry's `state` is `complete` or `unknown`. An unknown row has
one `reason`, the first applicable gap. Keep all independent stored facts.

1. An untyped pattern word gives `untypedPattern`. An unreadable slot gives its
   D reason. An imported resilient declaration alone does not make the target unreadable.
2. A missing protocol or requirement gives `protocol` or `requirement`. Conflicting
   facts give `declarationMismatch`. A missing role gives `requirementKind`.
3. An entry without an index gives `requirementIndex`. A local code address or a
   data target that cannot be established gives `functionAddress` or `dataTarget`.
4. A callable entry still needing a declaration gives `declarationMissing`. A form
   outside §4 gives `unsupportedConvention`.

The `basis` of an entry is `image`, `export`, `import` or `supplied`. The
`signature` contains exactly the four fields of §5, including an empty `parameters`
array when applicable. A supplied index always makes the basis `supplied`. Emit
`incoming` only with a local function and a supported declaration, including when
the imported index is missing. It contains register strings `self`, `metadata`
and `witnessTable`, an ordered array `parameters` (possibly empty), and only the
applicable `indirectResult`, `coroutineBuffer`, `error` or `asyncContext` register.
Use lowercase names such as `x0`. Omit unavailable fields.

`counts` gives integer totals `conformances`, `entries`, `complete` and `incoming`
and an `unknown` object mapping each observed entry reason to its count. A table
with no entries contributes only its conformance. Keep M's item and string bounds.
Stop with `documentLimit` if exceeded.

The default is canonical JSON. With `--lines` emit the header, then conformances, then
entries with `row` values `image`, `conformance`, `entry`. Each non-header line
includes the image UUID when available. Exit 0 means a document was written. The status
of an individual entry is in that entry. Exit 2 reports a refusal or argument error.
For an I/O error the native command exits 2 and the Python reference exits 1.
