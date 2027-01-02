# Compiler evidence for stored Swift protocol witnesses

The [four owned images](../swift-slot-calls/README.md) use
[DrawingProtocols.swift](../swift-slot-calls/sources/DrawingProtocols.swift)
and [Client.swift](../swift-slot-calls/sources/Client.swift). The drawing library
exports protocol requirements. The client implements three of those protocols with
resilient witness records. The two client builds differ in optimization. The two
drawing builds differ in architecture and pointer representation.

## What the compiler records

[compiler_witness_entries.py](compiler_witness_entries.py) reads compiler text only.
For each emitted conformance the SIL lists the requirement and its binding. LLVM IR
gives the stored table operands, the layouts of the descriptors, the aliases at the
requirement addresses and the parameters of the witness functions. The matching
assembly and link map connect those symbols to image addresses. The extractor checks
the ordinary entries, authenticated references, resilient pairs and async descriptors
separately. It does not import a reader or inspect the Mach-O bytes.

[truth](truth) contains its output. The link map gives the unslid addresses as
integers. `entryAddress` identifies the stored witness word. `pairOrdinal` is only
the position within a resilient list. For imported protocols defined in the drawing
library, `index` comes from the exact requirement symbol in the library's descriptor.
The imported `Error` protocol has no definition in these sources. Its entries keep
their symbols and have null indices. Two client conformances survive in SIL alone in
the optimized build. Their eight entries appear under `silOnly` and contribute no
stored entry.

| Image | Conformances | Stored entries | Known indices | Local code | Complete with image alone | Complete with declarations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| drawing-o | 10 | 46 | 42 | 43 | 35 | 42 |
| drawing-arm64e | 10 | 46 | 42 | 43 | 35 | 42 |
| client-o | 14 | 45 | 45 | 39 | 2 | 43 |
| client-onone | 16 | 53 | 53 | 45 | 6 | 53 |
| Total | 50 | 190 | 182 | 170 | 78 | 180 |

The 170 code bindings include 166 direct entries and four async descriptors.
Six base tables, twelve associated data entries and two deleted setters account
for the other 20. A body can implement more than one requirement. Count the binding
once for each stored word even when several point to the same body.

## Declarations and comparison

[declarations.py](declarations.py) transcribes the supported signatures from the
two Swift sources and combines them with compiler descriptor identities. The
[declarations](declarations) files are optional, slice-specific inputs. They have no
witness code addresses or register claims. [expected.py](expected.py) produces
[reference documents](expected) in two modes. A name ending in `-supplied` uses
the matching declaration file. Other documents use the image alone.

The [tests](../../tests/test_swift_witness_entries.py) match each entry to its compiler
record by conformance and witness word. They check target, kind, index, effects and
LLVM parameters independently of the saved document comparison. LLVM identifies
both trailing arguments by name on 153 of 170 code bindings. Eight of those belong
to the imported `Error` requirements. Among the 162 placements obtained with
declarations, 145 have both names and 17 have two unnamed pointer parameters.
For the 17, the parameters occupy the observed positions and their roles follow
from the Swift convention. The compiler did not record those names. None of these
observations says whether code reads an argument.

## Reproduction

The tests use the committed compiler records directly. To create records for newly
built fixtures, supply the matching compiler outputs in one directory, with stems
`protocols-o`, `protocols-arm64e`, `client-o` and `client-onone`, each with suffixes
`.sil`, `.ll`, `.s` and `.map`. The two `protocols-` stems here mean the drawing
library compiled as `Protocols`. Use a new output directory.

```sh
python3 -I -B fixtures/swift-witness-entries/compiler_witness_entries.py INPUT_DIR OUTPUT_DIR
```

For new images, review the new compiler records and update their identities and
declarations before generating new documents. All three writers require absent
destinations. See the [reader contract](../../docs/swift/SWIFT_WITNESS_ENTRIES_CONTRACT.md)
for the supported signature shapes and the meaning of a conditional result.
