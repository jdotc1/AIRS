# Dispatch table fixtures

Owned Swift images and compiler truth for a reader of class vtables, protocol
witness tables and value witness tables. The images are never loaded or run.

    python3 -B build.py --output BUILD --install
    python3 -B truth.py --build BUILD

`truth/NAME.json` holds `image`, `code` (the bounds of `__TEXT,__text`), `tables`,
`symbols`, `gaps`, `asyncRecords` (`[record, function, context size]`) and
`associatedConformances` (`[name, accessor]`), one record per line with sorted keys. The images are built in
`BUILD/comparison-fixtures/dispatch-slots`. Each table has `address`, `addressPoint`, `kind`,
`symbol`, `owner`, `descriptor`, `size` and `slots`. A slot is
`[offset, target, target symbol, description]`. The offset is in bytes from the
address point, or from the table's start where there is no address point. The
target is a hex address, an imported name, or null.

| kind | contents |
| --- | --- |
| `classMetadata` | every 8-byte word; `methods` names the declaring and implementing class of each vtable slot |
| `valueMetadata` | every 8-byte word of struct and enum metadata |
| `genericMetadataPattern` | relative words, by offset in the pattern |
| `genericClassMethods` | vtable of a class without static metadata; `slots` is empty |
| `witnessTable`, `witnessTablePattern` | every word |
| `conformanceWithoutStaticTable` | relative words of the conformance descriptor, by offset |
| `valueWitnessTable` | every word; the two 32-bit words are integers |
| `importedValueWitnessTable` | no slots; `users` lists the referring records |

A class table has `fieldVectors`, `[descriptor, fields, word offset]` for each
class of its chain, `genericVectors`, the same for the key arguments of the
generic classes of it, and a witness table has `requirements`, `[address, flags]` of
its protocol. Fields of metadata that are narrower than a word are joined into
words. A method row has `flags`, `index`, `implementationAddress`, `offset`, `declaredBy`, `method` (descriptor address),
`methodSymbol`, `implementedBy`, `implementation` (null when the descriptor has
none) and, for static metadata, `slotSymbol`.

## Scores

The reference reader's documents are in `expected/`, and `lines/` holds three of
them as JSON lines (`python3 expected.py`). `python3
tests/swift_dispatch_slots_truth.py` scores them against `truth/`. A wrong
answer of any kind fails the tests. Every unknown slot is an entry of a
`runtimeWitness` table for a protocol of another image, whose requirement number
the image does not state.

| Image | Setting | Table | Right | Wrong | Unknown | Not found |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `classes-arm64e` | `-O, arm64e` | `class` | 214 | 0 | 0 | 0 |
| `classes-arm64e` | `-O, arm64e` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-o` | `-O` | `class` | 214 | 0 | 0 | 0 |
| `classes-o` | `-O` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-o-macos11` | `-O, macOS 11` | `class` | 214 | 0 | 0 | 0 |
| `classes-o-macos11` | `-O, macOS 11` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-o-opcodes` | `-O, opcodes` | `class` | 214 | 0 | 0 | 0 |
| `classes-o-opcodes` | `-O, opcodes` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-onone` | `-Onone` | `class` | 214 | 0 | 0 | 0 |
| `classes-onone` | `-Onone` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-onone-macos11` | `-Onone, macOS 11` | `class` | 214 | 0 | 0 | 0 |
| `classes-onone-macos11` | `-Onone, macOS 11` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-osize` | `-Osize` | `class` | 214 | 0 | 0 | 0 |
| `classes-osize` | `-Osize` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `classes-osize-macos11` | `-Osize, macOS 11` | `class` | 214 | 0 | 0 | 0 |
| `classes-osize-macos11` | `-Osize, macOS 11` | `runtimeClass` | 12 | 0 | 0 | 0 |
| `protocols-library` | `-O, library evolution` | `class` | 15 | 0 | 0 | 0 |
| `protocols-library` | `-O, library evolution` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-library` | `-O, library evolution` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-library` | `-O, library evolution` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-o` | `-O` | `class` | 15 | 0 | 0 | 0 |
| `protocols-o` | `-O` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-o` | `-O` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-o` | `-O` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-o-macos11` | `-O, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `protocols-o-macos11` | `-O, macOS 11` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-o-macos11` | `-O, macOS 11` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-o-macos11` | `-O, macOS 11` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-o-opcodes` | `-O, opcodes` | `class` | 15 | 0 | 0 | 0 |
| `protocols-o-opcodes` | `-O, opcodes` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-o-opcodes` | `-O, opcodes` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-o-opcodes` | `-O, opcodes` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-onone` | `-Onone` | `class` | 15 | 0 | 0 | 0 |
| `protocols-onone` | `-Onone` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-onone` | `-Onone` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-onone` | `-Onone` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-onone-macos11` | `-Onone, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `protocols-onone-macos11` | `-Onone, macOS 11` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-onone-macos11` | `-Onone, macOS 11` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-onone-macos11` | `-Onone, macOS 11` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-osize` | `-Osize` | `class` | 15 | 0 | 0 | 0 |
| `protocols-osize` | `-Osize` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-osize` | `-Osize` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-osize` | `-Osize` | `valueWitness` | 47 | 0 | 0 | 0 |
| `protocols-osize-macos11` | `-Osize, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `protocols-osize-macos11` | `-Osize, macOS 11` | `protocolWitness` | 40 | 0 | 0 | 0 |
| `protocols-osize-macos11` | `-Osize, macOS 11` | `runtimeWitness` | 0 | 0 | 20 | 0 |
| `protocols-osize-macos11` | `-Osize, macOS 11` | `valueWitness` | 47 | 0 | 0 | 0 |
| `values-o` | `-O` | `class` | 15 | 0 | 0 | 0 |
| `values-o` | `-O` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-o` | `-O` | `valueWitness` | 208 | 0 | 0 | 0 |
| `values-o-macos11` | `-O, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `values-o-macos11` | `-O, macOS 11` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-o-macos11` | `-O, macOS 11` | `valueWitness` | 208 | 0 | 0 | 0 |
| `values-onone` | `-Onone` | `class` | 15 | 0 | 0 | 0 |
| `values-onone` | `-Onone` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-onone` | `-Onone` | `valueWitness` | 208 | 0 | 0 | 0 |
| `values-onone-macos11` | `-Onone, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `values-onone-macos11` | `-Onone, macOS 11` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-onone-macos11` | `-Onone, macOS 11` | `valueWitness` | 208 | 0 | 0 | 0 |
| `values-osize` | `-Osize` | `class` | 15 | 0 | 0 | 0 |
| `values-osize` | `-Osize` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-osize` | `-Osize` | `valueWitness` | 208 | 0 | 0 | 0 |
| `values-osize-macos11` | `-Osize, macOS 11` | `class` | 15 | 0 | 0 | 0 |
| `values-osize-macos11` | `-Osize, macOS 11` | `runtimeWitness` | 0 | 0 | 5 | 0 |
| `values-osize-macos11` | `-Osize, macOS 11` | `valueWitness` | 208 | 0 | 0 | 0 |

## Twins with opcode fixups

`classes`, `protocols` and `values` at each of the three settings are built again for
`arm64-apple-macos11.0` (`*-macos11`), for which the linker states pointers as rebase and bind
opcodes (`LC_DYLD_INFO_ONLY`). `classes-o-opcodes` and `protocols-o-opcodes` are the present target
linked with `-no_fixup_chains`; the linker then also binds lazily, so addresses move although the
instructions are the same. `../../tests/swift_slot_pairs.py` compares the truth of each twin with
that of its chained build.
