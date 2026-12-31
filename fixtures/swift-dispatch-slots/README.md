# Dispatch table fixtures

Owned Swift images and compiler truth for a reader of class vtables, protocol
witness tables and value witness tables. The images are never loaded or run.

    python3 -B build.py --output BUILD --install
    python3 -B truth.py --build BUILD

`truth/NAME.json` holds `image`, `tables`, `symbols` and `gaps`, one record per
line with sorted keys. The images are built in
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

A method row has `offset`, `declaredBy`, `method` (descriptor address),
`methodSymbol`, `implementedBy`, `implementation` (null when the descriptor has
none) and, for static metadata, `slotSymbol`.
