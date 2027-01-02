# Swift runtime metadata fixtures

Owned, compile-only sources and the images built from them. The images are inspected
as data. Nothing here is loaded or executed.

| Image | Source | Purpose |
| --- | --- | --- |
| `kinds-onone` | `Kinds.swift`, `-Onone` | Structs, enums, classes, actors, noncopyable types, function types, metatypes, existentials, containers, Objective-C and imported C types, unusual names |
| `kinds-o` | `Kinds.swift`, `-O` whole module | The same declarations, optimized |
| `kinds-arm64e` | `Kinds.swift`, arm64e | Authenticated chained pointer format |
| `kinds-no-chained` | `Kinds.swift`, `-no_fixup_chains` | No chained fixups |
| `generics` | `Generics.swift` | Generic signatures, requirements, packs, value parameters, protocols, conformances, opaque types |
| `library` | `Library.swift`, library evolution | Resilient and frozen types, protocols with default implementations |
| `client` | `Client.swift` | Subclasses, conformances, fields and extensions across the module boundary |
| `views` | `Views.swift`, `-O` executable | SwiftUI application, views and their generic body types |
| `legacy` | `Legacy.swift`, macOS 11 executable | `DYLD_CHAINED_PTR_64` pointer slots |
| `reflection-off` | `Kinds.swift`, `-disable-reflection-metadata` | Null field descriptor pointers |
| `names-off` | `Kinds.swift`, `-disable-reflection-names` | Field and case records whose name word is zero |
| `plain-c` | `plain.c` | No Swift section |
| `corners` | `Corners.swift` | Cases without a size or a type, types in extensions of generic and standard types, thirty parameters, inverted requirements, raw identifiers, opaque results |
| `imports` | `Imports.swift` | Imported error, enum, option set, struct, class and protocol types; weak and unowned references; C and block functions |
| `functions` | `Functions.swift` | Function types, tuples, metatypes, existentials, value parameters and packs |
| `defaults` | `Defaults.swift`, library evolution | Default associated types and conformances, default implementations, resilient and frozen types |
| `older` | `Older.swift`, macOS 12 | Field types that the deployment target cannot all demangle |
| `names` | `names.py` (assembled, no compiler) | One built-in layout record for each mangled name of the table `names.json` |
| `synthetic-records-*` | `cases_records.py` (assembled, no compiler) | Base images for the cases of `cases-records.json` |
| `synthetic-image*` | `cases_image.py` (assembled, no compiler) | Base images for the cases of `cases-image.json` |

`cases-records.json` holds cases for §7–§11 of the reader contract: types, generic contexts,
type references, protocols, conformances, associated types, built-in layouts and unattached
field descriptors. Each case names a base image, cuts it or fills it with zero bytes to `length`
when there is one, writes bytes at file offsets, and lists what the document must then hold at JSON
pointers, where `null` means that the key is absent. The values
are worked out from the contract by hand. `python3 cases_records.py` writes the file and the
`synthetic-records-*` images without any tool. Two cases use `kinds-onone` instead. The
synthetic images are not listed in `manifest.json`.

The cases `associated-limit-before` and `associated-limit-after` give three distinct
associated types in two records. In the second case, the expanded type of `Element` is
one byte over the text limit. The next entry, `Index`, stays the same. The last entry,
`x`, changes from `Swift.Int` to `Swift.String`. Both section records are read. Comparing
the documents gives one gap, one unchanged type and one change.

`cases-image.json` holds cases in the same form for §2–§6 of the reader contract: the image,
sections, limits, pointers, text, contexts, extensions and the imported names of types.
`python3 cases_image.py` writes the file and the five `synthetic-image*` images without any
tool. `-commands` carries 16,384 load commands and `-long` very long strings, so both are larger
than the other three. A few cases need a reader to build a document of up to 2,000,000 items or
134,217,728 bytes of strings.

`names.json` is the committed table of mangled names (check 3 of the reader contract). Record i
of `__swift5_builtin` in `images/names.macho` points to the name of entry i, so a reader's
`builtinLayouts[i].type` must match the entry: `mangled`, `text` or `declined`, and in `found`
its `references`, without the address of a local target. `names.py` holds the list and writes both
files without any tool. `python3 names.py --check`, which needs Xcode, has `swift-demangle` confirm
the text of every entry that has an `official` name, and the names of the referents. The contract
alone stands behind the declined entries, the names written in guillemets and one text of 511 nested
optionals, which the tool does not print. In an entry, `bytes` gives the stored name where `mangled`
and `references` do not. With `references`, which say what the image's writer points each word to,
the reference words are zero in the table and filled in the image; without, they are literal. Names
start at multiples of 4. An entry with neither `mangled` nor `bytes` has a type word of zero
(`nullReference`) or one that points past the image (`unmappedAddress`). A `control` reference points
to a module context. `names.macho` is not listed in `manifest.json`.

`expected/NAME.json` is the document that `scripts/swift_metadata_reference.py` gives for each
compiled image, and `digests.json` holds the SHA-256 of the document, or the refusal code, for
every image, for every case, and for 1,000 copies of the images with one changed 4-byte word
(`changed`: image, file offset, bytes, outcome). They tie the native reader and the reference
reader to each other byte for byte. They do not say that a value is right: `truth/`, `names.json`
and the cases do. `python3 expected.py` writes them without any tool, and `python3 expected.py
--check` compares them.

`manifest.json` records each committed image's sources, flags, size, SHA-256 and toolchain.

The macOS 11 target does not use chained fixups by default, so `legacy` asks the linker
for them with `-fixup_chains`.

## Regenerate

Needs Xcode.

```bash
python3 build.py --output build              # every image, nothing committed changes
python3 build.py --output build --install    # also replace images/ and manifest.json
python3 build.py --output build --only kinds-o --only client
python3 build.py --output build --only corners --only imports --only functions --only defaults --only older
```

The output folder holds, for each image, the linked twin (`NAME.full`), the stripped copy
(`NAME.macho`), the compiler IR (`NAME.ll`) and the syntax tree (`NAME.ast.json`). The script
fails if stripping changed a section's address or bytes, if a local symbol other than the
placeholder that `strip` itself adds (`radr://5614542`) remains, or if a stripped image
contains a local folder path.

## Truth files

`truth/NAME.json` holds the expected values for each image. `truth.py` takes them from the
linked twin (`nm`, `otool`, `dyld_info`, `swift-demangle`), the compiler IR and the syntax
tree. It decodes no descriptor from image bytes.

```bash
python3 truth.py --build build --output truth
python3 truth.py --build build --output truth --only older
```

Each file has sorted keys and one record per line. A symbol is written without the one
leading underscore that Mach-O adds.

| Key | Contents |
| --- | --- |
| `symbols` | Descriptor and requirement symbols: address, name, official demangled text. `aliasOf` is the descriptor and the IR element path of a requirement symbol |
| `words` | For each descriptor symbol that the IR defines, its constant in order |
| `types2` | The types whose record the IR places in `__swift5_types2` |
| `typeReferences` | Each `symbolic` local symbol: address, text with `_____` per reference, `referents`, `forms`, and `referenceText` where it needs no guess |
| `fields` | One record for each field record in the image, in section order |
| `accessorStrings` | Strings that are a `0x09` reference to an accessor function (`get_type_metadata …`, `get_witness_table …`): address, name, and the function's name in the IR |
| `defaultAssociatedTypes` | `default assoc type` strings (`0xFF` and a type string): address, `mangled`, `referents`, `forms`, `referenceText` where it needs no guess |
| `pointers` | `[address, target]` for each fixup; a bind target is the symbol, a rebase target an address |
| `sections`, `image` | `__swift*` sections; UUID, platform and versions |
| `gaps` | What could not be established, and the record counts behind the cross-checks |

In `words`, a bare integer is a 32-bit word and `["i16", n]` or `["i8", n]` a narrower one
(`["i8", [n, …]]` is a byte array). A string is a 32-bit relative reference: `&name` points at
a symbol, `*name` at a pointer slot that holds it, `'text` at that string, and `+N` is added to
the target (tag bits of the pointer, or an offset into the target). A name that the compiler
imported from C is a string of several parts separated by NUL bytes.

A `referents` entry is spelled from the local symbol's name, so it may use substitutions that
point into an earlier part of that name. `forms` names the reference byte: `direct` (1),
`indirect` (2), `kind10` and `kind11` (extended existential type shapes), `kind12` (an
Objective-C protocol, whose target is a local record and not a Swift descriptor).

In `fields`, `owner` is the symbol of the type's descriptor, `index` the position in its field
descriptor, `flags` the record's flags word and `type` the address of the type string (absent
for a case with no type). `name` is the stored string, or null where the image stores none; a
raw identifier with a space is stored in backticks with a no-break space, and `declaredName`
then holds the source spelling. The type is in `text`, or in `payload` for an enum case. It is
the official demangled text of the string that the record points to, including `weak` or
`unowned`, and is absent where forming it would need a guess (`mangled` and `referents`
remain) or where the string is only an `accessor`. `declared` is the type in the syntax tree,
present only where it differs or where there is no text. The two differ, for example, in the
labels of a case's values (the image keeps them), in `@escaping` and `Sendable` (the image can
omit them) and in an opaque result (the image names its underlying type). `kind`,
`indirect` (a case declared `indirect`), `enumIndirect` (a case of an `indirect enum`) and
`declared` are absent for records that the syntax tree does not list: storage the compiler adds
(an actor's `$defaultActor`), the members of imported C types, and enum cases whose names are
not stored.

The text of a string with references is read by putting each referent's mangling, or a
stand-in type that leaves the later substitution indices unchanged, in place of the reference.
Where both can be formed they must agree.

The script stops if a record section's size does not match the records in the IR, if a symbol
it needs is not listed, if it cannot explain a difference between stored and declared field
names, if the IR bytes of a string do not match its symbol, or if a relative reference is not
relative to its own slot.
