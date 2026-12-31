# Whole-function unwind check

An unwind rule says where a caller's registers are while a function runs. This check
follows all paths of a function, works out where those registers really are, and
applies the rule at each instruction where it matters. Nothing is executed.

The audit model `arm64-whole-function-v52` reports its conclusions.

| Module | Part |
| --- | --- |
| `arm64_effects.py` | what one instruction changes |
| `unwind_flow.py` | the state before every instruction of one function |
| `unwind_rules.py` | the compact or DWARF rule at an address |
| `unwind_check.py` | what lies outside a function, the points to check, the comparison |
| `no_return.py` | names of functions that never return |

## What is followed

Each block of a function has one state: where SP and x29 point, and which registers
and stack slots hold a value the caller had. Where paths meet, equal facts stay and
different ones become unknown. Blocks are repeated until nothing changes. A value is
known if it is one the caller had, a constant, or an address on the stack at a known
distance. What a function gets from memory or from a call is not, and after a call
neither is any register that the calling convention lets a callee change.

- **Calls.** Code of other images, and code called through a pointer that was passed in or
  read from memory, is taken to keep what the ARM64 calling convention promises, and to
  write to its caller's frame only through an address it was given. The whole check rests
  on this, so it is not named on each conclusion. For a function of the same image it is
  not taken on trust: its own exits are followed, and a register it does not give back is
  unknown in its callers. So is what a caller keeps where the callee writes, counted from
  its entry stack pointer or from its caller's x29. If the callee could not be followed,
  gives a register back only on an assumption, writes at an address that is not known or
  passes a stack address on, its callers' conclusions carry a name for that. So they do for
  a call to one of several functions whose addresses the code forms. The name does not say
  that the assumption is likely: following such a callee further could show that it does
  not hold.
- **Slots.** Once a call gets an address in the frame, or a callee returns one, stores one
  in memory or could not be followed, any later call may write there. After that, or after
  a write whose address is not known, a saved register or the stack pointer read back from
  a slot is still used, and the conclusion says so. A number or a pointer read back is not
  known any more. What lies below the stack pointer is not kept, not even in a function
  without calls.
- **Calls that never return.** An exact list of names, and the functions of the image in
  which every path ends in one of them or in a trap. Code after such a call is not
  followed.
- **Known numbers.** Arithmetic on constants is worked out, and `cbz`, `cbnz`, `tbz` and
  `tbnz` on a known number go one way only.
- **Jump tables.** The branch, the table and the address it is relative to must be formed
  shortly before the branch, those addresses must be the same on every path, and no other
  path may enter after the bounds check. The length comes from that check, if the code also
  shows that the upper half of the index is zero. A table without one ends at the next
  address the code refers to, at the latest after 1,024 entries. Entries of it that lead
  out of the function are passed over, and all code of the function must be accounted for.
  A table that could not be read completely, whose index was changed by a call, or that has
  an entry outside the function within its checked length leaves the function without a
  conclusion. Together the tables of a function may lead to no more places than it has
  instructions.
- **Other branches through a register** are tail calls if every register has been given
  back, the address does not lie in the function and no code is left over. An address that
  was passed in or read from memory is taken to be that of a function. One that the code
  itself makes from an address of code, x30 included, in a way that is not followed, is
  not. Once an address made from x30 has gone where it is not followed, no address that is
  not known is taken to be that of a function. A branch, or a return through another
  register, to the caller's x30 is a return.
  In an image with Swift metadata, x20 and x22 may differ, and SP must only be known.

An instruction, call target or branch that cannot be followed leaves the function
without a conclusion. So does code elsewhere that branches to, calls or forms an address
in its middle, or reads one from a jump table.

## Where the rule is compared

The points are chosen from the instructions, never from the rule: every reached call,
or, in a function without calls, the instructions between the set-up of its frame and
its release; without a frame, all of them. A jump to another function is not a call.

The set-up ends with the last instruction before the first branch that saves a register in
the frame, is the first to set x29 as frame pointer, or lowers SP. The release is the code
that has given x29 back, or raised SP above the frame, and from which control only leaves
the function by a return or a jump. Code that changes them for a while, puts something else
into x29, or ends in a trap or an endless loop is compared. What is pushed after x29 was
set and the last register saved can be popped again without a release. Without x29 as frame
pointer, a function that raises SP part of the way and then does something else has no
conclusion.

At each point the rule must give back x19 to x30, SP and d8 to d15. A call is compared as
it is while the callee runs: x30 holds the return address, and the callee may already have
written what it can reach.

- **Agreement**: every value is the caller's at every point.
- **Inconsistency**: a value is known and is not the caller's, and the function itself
  gives that register back at every return; for x30, it returns to its caller. Where
  several differ, the one that rests on the fewest assumptions is named, then the first in
  the code.
- **Unresolved**: anything else, with a reason. An unknown value is never a verdict.

## What a conclusion may rest on

Each is named on the conclusion it was needed for.

| Name | Meaning |
| --- | --- |
| `saved_slots_not_overwritten` | A saved register, or the stack pointer, was read back after a write whose address is not known, or during or after a call that could reach the frame through an address it was given |
| `run_time_stack_space` | SP was moved by an amount that is not known; it made room and did not release any |
| `callee_keeps_registers` | Code of the image was called that could not be followed to its exits, whose own exits rest on one of these assumptions, or that may write anywhere, and it keeps what the calling convention promises |
| `point_is_reached` | An inconsistency lies after a branch, a call or a jump, even one that goes one way only, and that place can be reached |
| `swift_error_register` | x21 is not in the rule because it is Swift's error register; see below |

## Registers Swift does not preserve

Some Swift functions do not promise x20, x21 or x22 to their caller, and their rules
rightly say nothing about them. In an image with Swift metadata, a difference in only
these registers is set aside, and listed, when the code shows why:

- **x20 and x22**: the function marks x29 as a Swift async frame, or does nothing but
  continue in the function its async context names.
- **x21**: a caller tests x21 right after calling the function, and before the call x21
  held zero or what that caller itself got in it. Without such a caller, x21 is set aside
  only under the name `swift_error_register`.

Nothing is set aside if the function saves the register together with the others or
before its frame is complete: then the rule had to say where. x22 alone in the slot below
the frame record is the function's own async context, not a saved register.

## In a report

Reports of the model `arm64-whole-function-v52` have, besides the members of earlier
models:

- `assumptions` on every finding: the names above, sorted; empty where the verdict rests on
  none and on every unresolved finding.
- `assumed_agreement_count` and `assumed_inconsistency_count` in the summary: how many of
  the agreements and inconsistencies rest on at least one.
- `no_rule_count` in the summary: functions for which the metadata has no rule at all. They
  are part of the unresolved count.
- Evidence with the code `assumption` for each name, and `register_not_compared` for each
  register that was set aside.

`src/airs/report.py` and `AuditReport.swift` check the names and the counts when they read a
report; they do not compare the evidence with them. Both are tested with the same file of
wrong reports.

## Examples

`fixtures/unwind-flow/cases.s` holds small functions written for this check. A comment
before each states its conclusion, worked out from the instructions and the `.cfi`
lines. Apple's assembler and linker make the image and its unwind tables from them.

    python3 -B scripts/unwind-flow-cases.py write
    python3 -B scripts/unwind-flow-cases.py check

`write` stores the image. `check` builds it again and compares the conclusions with the
comments; CI runs it. The unit tests use the stored image and need no Xcode.

## Limits

- One ARM64 image at a time. arm64e is refused: it signs return addresses.
- At most 1,048,576 steps per function and, by default, 16,777,216 per image. Each
  instruction followed counts, and so do the stack slots of each state that is copied,
  joined or looked through, the entries of jump tables and the bytes of DWARF programs.
  Above the second limit no function has a conclusion, because what one gives back depends
  on others.
- The audit follows no image with more than 1,000,000 instructions.
- Vector-length (SVE and SME) instructions are not described.
- A write to the upper half of v8 to v15 makes d8 to d15 unknown.
- Agreement is about the points named above. It says nothing about the set-up and
  release of a frame, where a compact rule is not exact by design.
