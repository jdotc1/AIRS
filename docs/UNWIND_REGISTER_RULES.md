# Unwind register rules

A compact-unwind encoding and a DWARF call-frame record answer the same question:
given the registers inside a function, where are its caller's? AIRS reads both into
one form, in Python and in Swift. The audit uses the Python reader since the model
`arm64-whole-function-v52`; earlier models had their own, narrower ones. The app does
not use the Swift reader yet.

| File | Role |
| --- | --- |
| `src/airs/unwind_rules.py` | Python reader |
| `native/Sources/AIRSCore/UnwindRules.swift` | Swift reader; needs only the standard library |
| `native/Tests/AIRSCoreTests/Fixtures/unwind-rules.json` | Vectors both must match |
| `scripts/unwind-rule-vectors.py` | Where the vectors come from |

## The rule

A rule has a frame address, which is x29 or SP plus an offset, and the offset from
that address of each register saved in the frame. Registers have DWARF numbers: x19
to x30 are 19 to 30, SP is 31, and d8 to d15 are 72 to 79. A register that is not
listed still holds the caller's value. That is what Apple's unwinder assumes; generic
DWARF does not. A register the record declares undefined is listed separately and is
never recoverable.

The readers say where a value should be. They do not say that it is there: that
needs the function's instructions.

## Compact encodings

- Frame mode (`0x04`): the frame address is x29 + 16, with x29 and x30 in the frame
  record. The pairs x19/x20 to x27/x28 and d8/d9 to d14/d15 follow below it in that
  order, sixteen bytes each, with the lower-numbered register at the higher address.
- Frameless mode (`0x02`): the frame address is SP plus the stack size. An encoding
  that also names saved pairs is refused.
- DWARF mode (`0x03`): `dwarf_offset` gives the record's offset in `__eh_frame`.
- Any other mode, and any bit without a meaning above, is refused. The four top bits
  are not about recovery and are ignored.

## DWARF records

One common-record layout is read: version 1, `zR`, code alignment 1, data alignment
-8, return address in x30, 64-bit pointers relative to their own address. A record
with language data (LSDA) or a personality is not read.

Accepted opcodes are the advances except `set_loc`; `offset`, `offset_extended`,
`restore`, `restore_extended`, `undefined` and `same_value` for x19 to x30 and d8 to
d15; `remember_state` and `restore_state`; and `def_cfa`, `def_cfa_register` and
`def_cfa_offset` with x29 or SP. Every other opcode, including expressions and
return-address signing, is refused.

- A defect in a record header refuses the whole table, because the extent of the
  other records is then unknown.
- An unsupported or malformed program refuses only its own record. No rows from
  before the defect are kept.
- A record is used only if its range is exactly the function's and no other record
  covers part of it. A copy is not another record: a linker can leave several with the
  same range, the same common state and the same program but for its padding.

Refusals carry a stable code, listed in the Swift enumeration. The limits are 64 MiB
and 262,144 records per section, 4,096 rows and 64 remembered states per record, and
2 GiB for any one offset.

## Vectors

The expected rules do not come from either reader. For each of the 512 combinations
of register pairs, the script states where every register is and Apple's assembler
chooses the encoding; it chooses a compact one only if the stated places are the ones
the format implies. The DWARF programs are assembled and linked, and their rows are
read from `llvm-dwarfdump`. Malformed records are literal bytes with a stated refusal.

    python3 -B scripts/unwind-rule-vectors.py write
    python3 -B scripts/unwind-rule-vectors.py check

`write` replaces the file. `check` assembles again and compares the Python reader
with the result; CI runs it. Both need Xcode's command-line tools.

## Use in another project

Copy the Swift file and the vectors, and run the vectors in that project's tests. The
caller supplies the section bytes and address, the encoding, and function bounds from
an independent source such as `LC_FUNCTION_STARTS`. It must treat a slot outside the
function's own frame, or one with no known value, as unknown.
