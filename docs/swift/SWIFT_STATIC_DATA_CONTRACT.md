# Swift static data: reader contract

A Swift image holds many small records that no section lists: the name and the cache of a type that
code looks up, the strings that spell types, the patterns of key paths, the layouts of what closures
capture, the metadata of the boxes that hold it, the shapes of existential types, the descriptors of
conformances, the objects that the compiler lays out itself, the layouts of types, the tables of jumps and the pointers to async functions. Code reaches them by address, and `strip` removes their names. This contract says which records AIRS recognizes, where
each one ends, what it refers to, from what evidence, and what stays unknown.

- Document kind `airs.swift-static-data`, schema 1, model `swift-static-data-v13`, flow model
  `swift-address-flow-v11`.
- Version 1 recognized the references, cells and strings that name types, and capture descriptors.
  Version 2 adds the metadata of boxes and closure contexts, key path patterns and what only they
  refer to, and to the flow the calls that allocate (§4.5). Version 3 adds the shapes of existential
  types, the Objective-C protocol references that names lead to and protocol conformance descriptors.
  Version 4 adds static arrays and objects (§5.10) and type layouts (§5.11), and to the flow what they need.
  Version 5 adds the tables of jumps (§5.12) and async function pointers (§5.13), and to the flow table branches
  (§4.6) and what tells an async function pointer (§4.5).
  Version 7 adds the slots through which code reaches Objective-C selectors, classes and protocols (§5.16); the flow stays.
  Version 8 recognizes no further kind: in the flow an address of the frame that moves by an amount it does not know leaves no slot
  safe from a later store or call (§4.2).
  Version 9 recognizes no further kind: the flow reads the signed forms of `BLR`, `BR` and `RET` as those words (§4.2), which arm64e
  code is made of. It also finds the lookups that the paths into one shared call make, each with its own cell and reference (§4.5).
  And it no longer drops what a block that nothing reaches passes on, which gave a cell a reference that another path contradicts
  (§4.4); version 8 did that.
  Version 10 recognizes no further kind: in the flow a word of a callee that the flow walks through can give a `BR` its way back into
  the function as a word of the function itself can (§4.4). Version 9 named the words of the function only.
  Version 11 recognizes no further kind: after a call of a function with a refused word the flow keeps no register that this
  function does not store, and no slot (§4.3). Version 10 took such a word to write nothing. A zero in `x21`, the error register, is
  not known after a call either. And a call loses what the functions lose that its target ends into or calls, and after a call that
  can store through the `x29` of its caller no slot is kept.
  Version 12 recognizes no further kind: after a call no slot is kept when a function that it reaches can write at or above the
  stack pointer that the call gives it, however it moves its own; version 11 looked at whether one function moves it at all. And a
  register is lost that a function replaces which the target goes on to behind another branch, or by a conditional one (§4.3).
  What is lost only so is given beside the document as `likely` (§7.1).
  An address in anything else is `unknown`, and its bytes are part of an unclaimed range. A later model that recognizes more has its own
  identity.
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M
  here. These parts of M hold as they stand there: the order of checks and the arithmetic (M §1), the
  image and its refusals (M §2), limits (M §3.1), pointers (M §4, with the pointer slots of M §4.2,
  `swift-metadata-pointer-v2`, wherever this contract or a part of M that it uses speaks of one), text (M §5), type references
  (M §6, §8) and the form of a document (M §12.1). An image that M refuses is refused here with the
  same code.
- Layout authority: the compiler and runtime sources at `swift-6.4.4-RELEASE`
  (`lib/IRGen/{GenReflection,GenKeyPath,GenHeap,GenMeta,GenProto,MetadataRequest}.cpp`, `stdlib/public/core/KeyPath.swift`,
  `include/swift/ABI/{KeyPath,Metadata,MetadataValues}.h`, `include/swift/RemoteInspection/Records.h`),
  confirmed against compiler output for the owned fixtures. The layout of `selfNamedTypeCell` is that
  of releases up to 6.3.
- Two readers implement it. They share no code. For any input, both must give the same document bytes
  or the same refusal code, unless one of them refuses with `workLimit` (M §3.1). Both read
  instructions by the closed list of `arm64_effects`; the native list is checked against the other
  word by word.

## 1. What a row means

1. A `proven` record says: the bytes from `address` to `end` have the layout of this kind, and the
   image refers to them in a way that §5 asks for. Its end is stated by the record or fixed by its
   kind. An end is never estimated. One kind has an end that what follows it confirms, and says when that can be wrong (§5.12).
2. `unknown` is an answer, with a reason; a `likely` beside it (§7.1) does not change it. The address stays in the records and in the counts, has no
   kind and no end, and nothing about it is inferred from its neighbours.
3. An unclaimed range says only that no proven record of this document covers it. `metadata` lists the
   descriptors and witness tables that M's document places in it, by their starts. Other readers may
   know what is there: type descriptors, witness tables and metadata are among them.
4. A fact of §4 says that a value arrives on at least one path through the instructions as they stand,
   under the calling convention. It does not say that the code ever runs, or that no other value
   arrives.

## 2. Places

A **data place** is a section of the segment `__TEXT` named `__const`, `__constg_swiftt`,
`__swift5_typeref` or `__swift5_capture`, or a section named `__const`, `__data`, `__bss` or `__common`
of any other segment. Every section that fits is one, in load-command order, except one that has no
bytes, whose range is not inside its segment's memory range or ends at 2^64, or that overlaps an
earlier data place.

The **code** is the first section `__text` of `__TEXT`. A **code address** is a multiple of 4 inside
it. The **names** are the first section `__swift5_typeref` of `__TEXT` and the **captures** the first
`__swift5_capture` of it, when they are data places.

The **strings** are the first section `__cstring` of `__TEXT`, when its type (the low byte of its flags) is 2, zero-terminated strings, and
the whole of it is mapped. They are no data place: an address in them is tried only as a `stringLiteral` (§5.15), and only when it has one of
the uses named there. Any other reached address in them, inside a proven literal or not, counts in `elsewhere.other`, and no range of them is unclaimed.

The **reference places** are the sections named `__objc_selrefs`, `__objc_classrefs`, `__objc_superrefs`, `__objc_protorefs` and `__got` of any segment but `__TEXT`, each under
the conditions of a data place; one that overlaps a data place or an earlier reference place is none. They are no data places: a reached address in them is tried only by §5.16, and no range of them is unclaimed. A reached address in `__got`
that no proven record covers counts in `elsewhere.other`; in the other four it is an `unknown` record.

Eight bytes are **zero** when they are mapped (M §2) and all zero, or lie in one section, inside one
segment's memory range and wholly past its file-backed part. They are not zero when the image states a
fixup (M §4) less than 8 bytes from their start: the loader writes there, and the file can hold zeros for a
slot that it binds.

## 3. Instructions

### 3.1 Functions

Functions come from the first `LC_FUNCTION_STARTS` (`0x26`), data words from the first
`LC_DATA_IN_CODE` (`0x29`); both give a file offset u32 and a size u32 at 8. The starts are unsigned
LEB128 deltas from `imageBase`, ended by a delta of zero or the end of the data. A function runs from
its start to the next start, the last one to the end of the code. The code is declined, no instruction
is read and `code.declined` is the reason, tried in this order:

| Reason | When |
| --- | --- |
| `noCode` | there is no such section, its address is not a multiple of 4, or its bytes are not mapped |
| `functionStarts` | the first command of either kind is shorter than 16 bytes or its data lies outside the file, a delta has more than 10 bytes, runs past the data or passes 2^64, or a start inside the code is not a multiple of 4 |
| `noFunctionStarts` | there is no such command, or it lists nothing inside the code |

Starts outside the code are left out. Words before the first start belong to no function and are not
read. A trailing part of the code shorter than 4 bytes is not read.

A word that overlaps the range of a data-in-code entry (offset u32 from `imageBase`, length u16, kind
u16) is **data**; what lies outside the code, and a last part under 8 bytes, is ignored. A data word is
not an instruction: it has no effect, is no branch and passes no state on.

### 3.2 Import stubs

A stub is an entry of a section of type 8 (`S_SYMBOL_STUBS`) of `__TEXT`, the first in load-command
order that holds the address, at a multiple of the section's `reserved2` from its start. That number is
the size of the entry, 12 or 16, and its words are those of one of these:

- 12: `ADRP Xa`; `LDR X16, [Xa, #i]`; `BR X16`
- 12: `NOP`; `LDR X16`, a literal; `BR X16`
- 16: `ADRP Xa`; `ADD Xa, Xa, #i`; `LDR X16, [Xa]`; `BRAA X16, Xa`

The stub leads to the symbol in the pointer slot that they name (M §4.2). Any other entry, one that is
not wholly mapped by the segment that maps the first byte of the section, and a slot that does not
resolve to a symbol, lead to nothing.

## 4. Address flow

### 4.1 Values

A register or a stack slot holds nothing known, or one of these. `r` is one of `x0`–`x7`.

| Value | Meaning |
| --- | --- |
| `page(v)` | the result of `ADRP` |
| `address(v)` | an address that the image states |
| `stack(d)` | the stack pointer at the entry of the function plus `d` |
| `entry(r)` | what `r` held at the entry of the function |
| `word(r)` | the eight bytes at `entry(r)` |
| `name(r)` | `entry(r)` plus the signed low half of `word(r)` |
| `length(r)` | `word(r)` shifted right by 32, signed |
| `size(v)` | the four bytes at `v`, unsigned |
| `signed(v)` | `address(v)`, signed by `PACDA` |
| `type(r)` | the result of looking up `name(r)`, `length(r)`, with or without bit 0 set |
| `constant(n)` | the number `n` |
| `large(v)` | `address(v)` with bit 63 set |
| `either(V)` | one of the addresses of the set `V`, which has at least 2 and at most 8 |
| `bound(s, a)` | what the pointer slot `s` resolves to, a symbol, plus `a` |
| `result(f, a)` | what a call of the address `f` left in `x0`; `a` holds the addresses that `x0`–`x7` held before it, each with its register |

A state is a value for each register and each 8-byte stack slot, slots named by `d`, and `low`, the
lowest `d` of any `stack(d)` that a register other than `x29` and the stack pointer has received,
lowered as §4.2, *Kept frame addresses*, says (none at first), or *below every slot* (§4.2, *Addresses that move*). A function starts with `entry(r)` in `x0`–`x7`, `stack(0)` in the stack pointer and
nothing else.

### 4.2 One instruction

Everything that the effects table says is written becomes unknown, then the results below, taken from
the state before the instruction, are written. Register 31 is the stack pointer as the base of a memory
access, as `Xn` and `Xd` of an `ADD`/`SUB` of an immediate, as `Xn` of the extended `ADD` and as `Xd`
of an `ORR` of an immediate. Anywhere else it is the zero register: it holds nothing known, and a
result for it is dropped. A register for which one instruction has two results is unknown, and so is a
base register that the same instruction loads and changes.

| Instruction | Result |
| --- | --- |
| `ADRP` | `page(v)` |
| `ADR` | `address(v)` |
| 64-bit register move | the value moved |
| 64-bit `ADD`/`SUB` of an immediate | of `page` or `address`: `address` of the sum; of `stack`: `stack` of the sum; of `bound(s, a)`: `bound` of `s` and the sum |
| `ADD Xd, Xn, Wm, SXTW` without a shift | `name(r)` when `Xn` holds `entry(r)` and `Xm` holds `word(r)` |
| `ASR Xd, Xn, #32` | `length(r)` when `Xn` holds `word(r)` |
| 64-bit `ORR` of the immediate 1 | `type(r)` of `type(r)` |
| `MOVZ` without a shift, and `ORR` of an immediate with the zero register, both 32 and 64 bits wide | `constant(n)`, `n` the immediate |
| load of one 8-byte general register at offset 0 of `entry(r)` | `word(r)` |
| load of 8-byte general registers at `stack(d)` plus an offset | the values of those slots |
| load of one 8-byte general register at `page` or `address` plus a constant offset, when that is a pointer slot `s` that resolves to a symbol (M §4) | `bound(s, 0)` |
| `LDR` of a `W` register with an unsigned, pre- or post-indexed offset, `page` or `address` base | `size` of the address loaded from: the base itself when post-indexed |
| `LDP` of `W` registers, the same bases and forms | `size` of the address loaded from, and of that plus 4 for the second register |
| 64-bit `ORR` of the immediate `0x8000000000000000`, `Xd` not register 31 | `large(v)` of `address(v)` |
| 64-bit `CSEL Xd, Xn, Xm` | when each of `Xn` and `Xm` holds `address` or `either`: `either` of all their addresses, `address(v)` when that is only `v`, and nothing for more than 8 |
| `PACDA Xd, Xn` with `address(v)` in `Xd` | `signed(v)` |
| base register changed by a constant, 0 included | of `page` or `address`: `address` of the sum; of `stack`: `stack` of the sum; otherwise, and for a change by a register, unknown |

- Sums of addresses are modulo 2^64.
- The words `0xDAC1` in bits 16–31 with bits 10–15 of at most 17 sign, authenticate or strip a pointer in the
  register of bits 0–4 (`PACIA` … `AUTDZB`, `XPACI`, `XPACD`). They write that register, which becomes unknown
  except as the table says of `PACDA`, and do nothing else. The effects table refuses them; here they count as accepted by it, everywhere in §4
  and §7.
- The signed forms of three words are those words: `BLRAA`, `BLRAB` (`0xD73F0800`, `0xD73F0C00`, plus `n` × 32 and `m`), `BLRAAZ` and
  `BLRABZ` (`0xD63F081F`, `0xD63F0C1F`, plus `n` × 32) are `BLR Xn`; `BRAA`, `BRAB` (`0xD71F0800`, `0xD71F0C00`), `BRAAZ` and `BRABZ`
  (`0xD61F081F`, `0xD61F0C1F`) are `BR Xn`; `RETAA` and `RETAB` (`0xD65F0BFF`, `0xD65F0FFF`) are `RET`. The effects table refuses them;
  here they count as accepted by it, and wherever §4, §5 and §7 name `BLR`, `BR` or `RET` they mean these too. Two places read the plain
  words only: the `BR Xt` of a table (§4.6), and the words of stubs (§3.2, §5.16), which are written out. Everywhere else in §4.6 a signed
  call is a `BLR`: it writes every register, and it is a call that stands between a load and the `BR`. The flow does not check a signature: a signed branch reaches its register or
  faults, so what holds after the plain word holds after the signed one.
- No other word of pointer authentication is added, and these stay refused: `ERETAA` and `ERETAB`, which return from an exception and
  stand in no program that Swift compiles for an application; `LDRAA` and `LDRAB`, loads through a signed base whose address the flow does
  not form; and the words of `FEAT_PAuth_LR` (`RETAASPPC`, `PACIASPPC` and their relatives), whose second modifier the flow does not
  follow and which no fixture holds.
- A store at `stack(d)` plus an offset first forgets every slot that its bytes overlap; a store of
  8-byte general registers then writes their values. A store to any other place forgets every slot
  when its base is `x29` or the stack pointer, and otherwise every slot that ends above `low`. An
  instruction that the table calls an update is a store of unknown values.
- While `low` is none, nothing ends above it.
- A structure load or store moves unknown values.
- A word that the table refuses makes everything unknown, `low` stays, and the flow goes on.

**Addresses that move.** Code can go back in an array from an address that it made in the middle or at the end, so an address in the frame says nothing about the slots below it once it moves by an amount that the flow does not know. `low` is then *below every slot*,
so that a call, and a store that cannot be placed, forget all of them. This happens at each of these:

- a 64-bit word that computes with registers (bits 25 to 27 are 5; not the words `0xDAC1` of the pointer marks and not a conditional compare), or a 64-bit word that computes with an immediate (bits 26 to 28 are 4), writes a general register or `SP` and has a source that holds a `stack(d)`. The register that it writes is a source, too, when the word keeps a part of it: `BFM` with its aliases, and `MOVK` unless it writes the high 16 bits. `MOV` of a register, `ADR`, `ADRP` and the other moves of an immediate are none, nor is `ADD` or `SUB` of an immediate that sets no flags, nor a word that the table refuses; `ADDS` and `SUBS` are;
- a store whose offset is a register, when its base or that register holds a `stack(d)`, before it forgets what a store that cannot be placed forgets;
- a load or store changes a base by a register, when either holds a `stack(d)`;
- a word of *Kept frame addresses*, below, that takes one without its number.

**Kept frame addresses.** Where paths meet, a register, `x29` and `SP` among them, or a slot that holds on one a `stack(d)` or an address without a number, and on the other not the same, holds *an address without a number*: it may be an address of the frame, and each address of the frame that it can be is at or above `low`. Whatever else the other side holds, a term or nothing, is gone. `low` becomes the lowest of the two `low` and of every `d` that the two sides hold there. Such a value is in no table, proof, passed value or sibling; wherever a value is asked for, it is nothing known. It is followed so far and no farther:

- `MOV` of a register copies it, and a store of 8-byte general registers at `stack(d)` writes it to the slots, from which a load gives it again;
- `ADD` and `SUB` of an immediate without flags, of 64 bits, give it again; when they subtract `k`, `low` goes down by `k` (`low` *below every slot* stays);
- a load or store with it as the base gives unknown values and stores as at a place that is not known. `low` first goes down to `low` plus the lesser of the offset and the step of the base, when one of them is below 0, once; a base that the word changes by a constant holds such an address after it;
- `low` is *below every slot* when `ADD` or `SUB` writes one to `x29` or `SP`, or `MOV` to `x29`; when a store other than one of whole 8-byte general registers is given one; when a store takes one as an offset, or a load or store as the step by which it changes its base; and when any other word that writes a general register or `SP` has one as a source, the words of 32 bits, the pointer marks and the words of the list above among them. A word that writes no general register, such as a move into a vector register, a compare or `MSR`, changes nothing, as for a `stack(d)`. A load that takes one only as the offset of its address changes nothing by it either: it writes nothing of it.

**The third fall.** An edge leads back when the word at which its target block begins is at or before the word that the edge leaves; every cycle holds such an edge. When `low` of a block that holds a state is lowered by a meet along such an edge for the third time, it is *below every slot*. A walk down an array, which would lower `low` without end, ends so.

### 4.3 Calls

A call is `BL`, `BLR`, a `B` that leaves the function or leads to its start, and the taken side of a
conditional branch that leaves the function. Its target decides, the first that applies:

1. It is the start of a function of at most 16 words, all accepted by the table and none of them data,
   whose last word is `RET` or a `B` that leaves it or leads to its start, with no other branch, return
   or trap and with at most one `BL` or `BLR`: the flow goes through its words with the state of the
   caller, a `B` at the end being a call. This nests at most 4 deep; a deeper one is treated as in 2.
   The compiler moves repeated instructions into such functions, and they do not keep the calling
   convention.
2. Otherwise `x0`–`x18` and `x30` become unknown, and every slot that ends above `low` is forgotten.
   When the target is the start of a function, its words, data words left out, say more: a register of
   `x19`–`x28` becomes unknown, too, when one of them writes it and none stores it, as an 8-byte general
   register, with `x29` or the stack pointer as the base; and every slot is forgotten when the target
   **writes its caller's frame**, as said below. An update stores but
   keeps no register. A refused word counts as one that writes each of `x19`–`x28`, and it makes every
   slot forgotten, also when a word writes the stack pointer. A function of at most 16 words with a
   refused word is such a target, since 1 wants every word accepted. Beside its own losses the target has
   those of the function that it ends into by a final `B`, and so on, as long as each has no other branch,
   return or trap; behind one that has another, the losses of a function count only when it holds a refused word.
   But on any way out, behind another branch or by a conditional one, a register is lost that a function there, or one
   that it calls or goes on to, writes by another word than such a load from the frame and does not store. That a load
   there can bring back another value than the register had is not noticed: a known limit.
   A register that a function before it on this way stores is not lost
   by a function that writes it only by loading it, as an 8-byte general register, with `x29` or the stack
   pointer as the base: functions share an epilogue that loads back what each of them stored.
   Code that the outliner makes keeps no convention, also where it has branches or stands behind another call. So
   what a function loses that one of these calls by `BL` is lost, too, when none before it on that way stores it in
   the form above, and so on through its calls.
   And the call **receives** registers: the target *reaches* the functions at whose start a `BL`, a `B` or a
   conditional branch of it leads, and what those reach; each register of `x19`–`x29` that it or one of them reads is
   received, when neither this one nor a function before it on that way stores it so. A store of 8-byte general registers with
   `x29` or the stack pointer as the base reads its base only, `BR` and `BLR` read their register, and a
   refused word reads each of them. Of a frame address in `x19`–`x28` `low` tells already. A call that receives
   `x29` by another word than a load with `x29` as the base can write below that address and above it: `low` is then
   below every slot, before the slots are forgotten. With any target or none, `x21`
   becomes unknown when it held the value zero, however that was made: a caller passes null in it to a
   callee that can throw, and the error may come back in it. Any other value in `x21` stays, since it
   cannot be the error register at that call. What is not named here is kept.
   The order of the words does not count: a register that the function stores is kept, also when a
   word, refused or not, writes it after it was loaded back. It does not count along the final `B`s
   either: a tail that loads a register from another slot than the one it was stored in is not noticed.
   This is a known limit. `x0` then holds
   `result(f, a)`, `f` the target of the call and `a` each `address(v)` of `x0`–`x7` before it; after a
   call without a target it is unknown.

**What writes the caller's frame.** The frame of the caller, with the arguments that it passes on the stack, lies at
and above the stack pointer that a function starts with, its *entry*. Each address that the function makes from the stack
pointer, in the stack pointer itself, in `x29` or in another register, is followed through its words path by path as a bound:
it lies at most so many bytes above the entry. All counts are of 64-bit words.

- `ADD` and `SUB` of an immediate, and a pre- or post-index by a constant, move the bound, the stack pointer's in a load into no
  register (`LDR xzr, [sp], #16`), too; `MOV` copies it.
- `SUB` or `SUBS` of a register that holds no such address, shifted by `LSL` or `LSR` or extended by zeros, keeps it, and so
  does `AND` with a mask that clears low bits only. A register that is subtracted from an address of the stack is a size, and
  the subtraction does not wrap: this is an assumption, on which the regions of the view trees contract (its 8.10) rest, too.
- `CSEL`, and paths that meet, take the higher bound; a register that holds no such address on one side keeps that of the other.
- After any other word with such an address as a source, one that adds a register too, the bound of its result is not
  known. Neither is one above 2^16, or above the sum of all constants by which words of the function move an address up: only a
  loop leads there. The stack pointer after a word that writes it in any other way, and after a refused word, has none that is known.
- Signing, authenticating and stripping leave an address as it is. After a call `x0`–`x18` and `x30` hold none, and the stack
  pointer is where it was.

A function writes its caller's frame up to `b + n` when a store or an update of `n` bytes goes through an address with the bound
`b` and `b + n` is above 0, its constant offset counted in `b`. Up to an end that is not known it writes when

- the bound is not known, or the store has no constant offset;
- an address whose bound is not below 0, or not known, stands in `x0`–`x8` or `x20` at a call or where it goes to another function or by
  `BR`, or in `x9`–`x18` at a `BL`, `B` or conditional branch to a function of the image (elsewhere the calling convention holds, by
  which none of these is an argument), or in a register of `x19`–`x28` that the function at whose start it goes on receives, or is
  stored from a general register, by a store, an exclusive store, or an atomic word (the register that `CAS`, `CASP`, `SWP`, `LDADD` and their like put into memory);
- a path leads to a refused word, which can write anywhere, to a data word, or by a branch into a function behind its start.

When it calls a function, or goes on to one, that writes its caller's frame up to `w`, it writes its own caller's up to the bound of
the stack pointer there plus `w`, when that is above 0; up to an unknown end when either is not known. A path that runs over the last
word of a function goes on to the next function with the stack pointer that it has; when there is none, or when another register
holds an address with a bound that is not below 0 or not known, the end is not known. Ends above 2^16 are not known either.
Functions that call each other have the least solution. An address below the entry that is stored and loaded again is not followed, and neither is one that a
callee gives back.

A `BR` inside goes to every word of the function that is no data when the function computed its address, as it does for the cases
of a switch; what a table says is not asked. Any other `BR` goes to every word that no other leads to. The address is computed
unless on every way to the `BR` its register was last written by an 8-byte load that does not change it as its base, by a `MOV` from a register
for which the same holds, or by an authentication of the register itself, or holds an argument or context register (`x0` to `x8`,
`x20`, `x22`) as at the start; a call replaces `x0` to `x18` and `x30`. When an `ADR` of the function forms an address inside it, behind its
start, each `BR` of the function counts as computed. So a jump through memory or through an argument back into the function itself, to a word to which
another leads too, is not seen: code written by hand can do that, and a compiler does not emit it. For the
return address (§4.4) each `BR`, a computed one too, goes only to the words that no other leads to.

A call that the flow goes through is still a call of that function, and so is each call inside it, at
its own address (§4.5).

A call of a stub that leads to one of these symbols then leaves `type(r)` in `x0`, when the registers
hold `name(r)` and `length(r)`, also when a function starts at the stub:

| Symbol | Name in | Length in |
| --- | --- | --- |
| `swift_getTypeByMangledNameInContext`, `swift_getTypeByMangledNameInContext2` | `x0` | `x1` |
| `swift_getTypeByMangledNameInContextInMetadataState`, `swift_getTypeByMangledNameInContextInMetadataState2` | `x1` | `x2` |

### 4.4 Order

Here a branch is a `B`, a conditional branch (`B.cond`, `BC.cond`, `CBZ`, `CBNZ`, `TBZ`, `TBNZ`) or a
`BR`, not a `BL` or `BLR`. Blocks begin at the function's start, at every target of a `B` or a
conditional branch inside the function, at every *word entered another way* and after every branch, return, trap and data word. A block ends
before the next one begins, and at the end of the function.

A block passes its state on to the target of the `B` or conditional branch at its end, and to the next
block unless it ends in a `B`, `BR`, return, trap or data word. The entries of a table that is read (§4.6) lead to words
of the function, and blocks begin at those words, too. When the number of entries is not known, they end before the next table that
any function of the image reads and before the first entry that leads out of the function. A block that ends in the `BR Xt` of a
table whose number of entries is known passes its state on to them. The `BR` of a table without a count passes nothing on: the
words its entries lead to are entries of the function with nothing known, which is met with what else reaches them. A `B` to the function's start is a call
only and passes nothing on; a conditional branch to it is an ordinary one. A branch that leaves the
function is a call (§4.3); of a conditional one,
the state passed to the next block is the one before that call.

A word entered another way is one behind the function's start to which a `BL` of any function, its own included, or a `B` or conditional branch of another function
leads, in a function with or without a `BR`. Its block is an entry with nothing known, which is met with what else reaches it, in both readings below. For point 5 of
§4.6 such a branch or `BL` counts like a direct branch of the function.

The order is fixed. The first block holds the state of §4.1 and is pending, and so is each block that is an entry with nothing known. The pending block with the
lowest address is always taken next. The first state that reaches a block is copied; a later one is met
with what the block holds: a value stays only if both agree, or as an address without a number, and `low` is the lower of the two and of the addresses that become such (§4.2, *Kept frame addresses* and *The third fall*). A block that is
copied into, or whose state changes by a meet, becomes pending.

Blocks that nothing reaches, such as the targets of a `BR` and the code that catches an error, are read afterwards: the lowest one
that has no state starts with nothing known and is worked off in the same way, and what it passes on is met with every block, whether
that one had a state or not. This is repeated until every block has a state. Such a block can run, so what it brings holds as much as
what any other block brings.

**The tables of a function** are looked for first as if a state that comes from a block that nothing reaches were not passed on to a
block that had a state when its round began, and then again with every state passed on, along the entries found the first time and
those found since. Only the second reading gives facts.

**A `BR` that can go anywhere.** In a function with a `BR`, signed or not, nothing is carried when an address strictly inside the
function is held by a pointer slot, or is formed by a word of it (`formed` or `moved`, §4.5), or when a word of it gives the
start of the function itself as a value: forms it, or loads a pointer slot that resolves to it; or when a return address
of it becomes a value (below). The words of a callee that the flow
goes through (§4.3) count like the function's own, in both ways: such a callee can hand the address back. A `B` or `BL` to the
start, and the words of functions that the flow does not go through, do not count. Then every word is a block of its own,
which starts with nothing known and passes nothing on, no lookup is looked for by one path, and no table is read. A table that
an earlier reading of the function saw stays a row without a count (`tableExtent`). Left out are, for the tables that the last reading of
the function still reads:

- the address at which a table that is read begins: a table in the code holds no instruction;
- the word that forms the anchor of a table that is read (§4.6), when the `ADD` of its `BR` writes the register of that word, or the
  word is an `ADR` of its own address, and in both cases no word between it and the `ADD` has the number of that register in bits
  0 to 4, 5 to 9, 10 to 14 or 16 to 20, is refused, is data or is a branch or a call. Only the word is left out: the same address
  counts when a slot holds it or another word forms it.

A function without such an address is taken to have no other way into it than the entries of its tables, so its other `BR`s
leave it. Not seen: an address inside the function that a function computes through which the flow does not go, one that is
kept with a constant added, and a `BR` or `BLR` of another function whose target is a constant address inside this one.

**The return address.** A `BL` or `BLR` puts the address of the next word into `x30`: an address inside the function that no
word states. It *becomes a value* when
- a `BL` of the function goes to a function, by any of its words and whether or not the flow goes through it, that *hands out
  its return address*; or
- a word of the function reads `x30`, for a store into the frame too, and a path leads to it from one of the function's own `BL` and `BLR` words
  on which no other word writes `x30`. A `PAC`, `AUT` or `XPAC` word of `x30` writes it with the same address, so the path goes on behind it: a
  word of §4.2 with `x30` in bits 0-4, and every hint (`D503201F` with any value in bits 5-11), named or not, since a hint does at most that.
  The named hints of `x30` are 7 (`XPACLRI`) and 24 to 31 (`PACIAZ` to `AUTIBSP`).

A function hands out its return address when
- one of its words reads `x30` otherwise than to store it in the frame; or
- it stores `x30` in the frame, and a load or an atomic whose base is `SP` or `x29` takes a byte of that place into another
  register than `x30` and `XZR`, or can: its offset is a register, or what its base or that of the store holds is not known; or
- a `B` or a conditional branch of it goes to another function, by any of its words, that hands out its return address.

A word *reads `x30`* when it is one of the general registers that the architecture gives the word as source operands, as `x30` or `w30`: `CBZ`, `CBNZ`,
`TBZ` and `TBNZ` read the register that they test, `B.cond` and `BC.cond` read none. A `BR` or
`BLR` form reads its target and its modifier. A refused word reads it when one of its 5-bit fields at bits 0, 5, 10 and 16 holds 30.
These read it for nobody: `RET`, `RETAA` and `RETAB`; a `PAC`, `AUT` or `XPAC` word that changes `x30` itself, with another
register or none as its modifier; a hint; `CA1E07D0` (`EOR X16, X30, X30, LSL #1`), of the check of the return address; a data word.
A store into the frame is a store of general registers whose base is `SP` or `x29`, with a constant offset, no atomic and no store exclusive.

What a base holds is the distance from `SP` at the start of the function. It is followed over the paths, from 0: `ADD` and `SUB` of an immediate with
`SP` or `x29` as source and one of them as result, and a load or store that writes `SP` or `x29` back as its base by a constant, keep it known.
Any other word that writes one of them, and two paths that differ, make it unknown. `x29` holds the frame of a caller
at the start and after a load of general registers that writes it; what is loaded from there does not count. The paths of
this rule are the direct branches inside the function and fall-through, also from a `BL` and `BLR` to the next word; a `BR`
leads to every word that no other word leads to. At a word entered another way (above) nothing is known of `SP` and `x29`, and `x30` can
hold what one of the function's own calls put there. For the second case above, not for the distances, a `BL` into the function itself also leads to its target.

Not seen: a return address that a callee of a `BLR` or an import hands out, one that a function reads from its frame through
another base than `SP` and `x29`, and one that it reads from the frame of its caller.

### 4.5 Facts

From the states so obtained. The place of a fact is the address of the instruction itself, also when
the flow went through a short function to reach it (§4.3).

- **use**: an address `v` is used
  - `formed`, when an `ADR` gives it or an `ADD`/`SUB` of an immediate gives it from a `page`; the
    register is the one that receives it;
  - `moved`, when an `ADD`/`SUB` of an immediate gives it from an `address`; the same register. A `SUB` of the unshifted immediate 32 from `address(a)` with `a` in the
    strings (§2) is no use: it is the first step of an object word (§5.15);
  - `accessed`, when a load, a store or an update has a base of `page` or `address` and a constant
    offset and `v` is their sum; the register is the base. An `LDR` of a literal accesses `v` without a
    register; `LDRSW` and `PRFM` of a literal are no use.
- **lookup function**: a function that stores `type(r)`, one 8-byte general register, at offset 0 of
  `entry(c)` has the role `(c, r)`: it looks up the name that `r` leads to and keeps the type where `c`
  points. A function that calls one with the role `(c, r)` while `c` holds `entry(c')` and `r` holds
  `entry(r')` has the role `(c', r')`. A function can have several.
- **lookup**: a call of a function with the role `(c, r)` while `c` holds `address(p)` and `r` holds
  `address(q)` is a lookup of the reference `q` with the cell `p`. It is also a use of `p` as `cell`
  with the register `c` and of `q` as `reference` with the register `r`.
- **lookup by one path**: a chain of conditions can put a cell and a reference in the registers in each branch and end in one call,
  where the states of §4.4 keep neither. So when two to eight blocks pass their state to a block (§4.4) that holds a `BL` or a `B` that
  is a call, the words of that block are also gone through once for each of them, from its start, with the state that this one block
  passes on, and every call met so is looked at for lookups, too. The entry of the function is no block. A block that passes a state
  on several times counts once, with the last; one that was read afterwards counts like any other, also when the state it passes on is
  ignored. When more than eight pass on to a block, none is looked at by itself. Each look takes both registers from one state, so the
  cell of one path never comes with the reference of another. Such a call gives lookups and nothing else: no role passes to a caller
  from it, and no other fact of this section. The lookup is that of the call, at its address, so a record names it as any other, and
  several paths through one call can give several lookups; two references for one cell disagree (§5) as they do from two calls. Only the
  block of the call is looked at this way: values that paths lose where they meet in an earlier block are not looked for.
- **allocation function**: a function that calls a stub that leads to `swift_allocObject` or
  `swift_initStackObject`, or another allocation function with the register `r'`, while `x0`, or `r'`,
  holds `entry(r)`, allocates with the metadata in `r`. It can do so with several.
- **initialization**: a call of a stub that leads to `swift_initStaticObject` while `x1` holds `address(v)`
  is a use of `v` as `initialized` with the register `x1`. The walk of every function that reaches the call,
  through short functions too, looks at it by itself. There it has the reference `q` when `x0` holds
  `result(f, a)` and, for the roles `(c, r)` of `f` for which `a` has an address in both `c` and `r`, the one
  in `r` is always `q`, and there is such a role; otherwise it has none there. `v` has the reference `q` when
  at least one of all the walks that initialize it has a reference, and each that has one has `q`: one object
  has one class.
- **layout**: a call of a stub that leads to one of these symbols hands type layouts to the runtime:

  | Symbol | Layouts |
  | --- | --- |
  | `swift_getTupleTypeLayout2` | `x1`, `x2` |
  | `swift_getTupleTypeLayout3` | `x1`, `x2`, `x3` |
  | `swift_initEnumMetadataSingleCase`, `swift_initEnumMetadataSinglePayload`, `swift_initRawStructMetadata`, `swift_initRawStructMetadata2` | `x2` |
  | `swift_initStructMetadata`, `swift_initClassMetadata`, `swift_initClassMetadata2`, `swift_updateClassMetadata`, `swift_updateClassMetadata2`, `swift_initEnumMetadataMultiPayload` | the array at `x3`, of `x2` elements |
  | `swift_getTupleTypeLayout` | the array at `x3`, of as many elements as bits 0–15 of `x2` say |

  An array is read only when its register holds `stack(d)` and the other `constant(n)`: its elements are the
  slots `d + 8i` for `i` below `n`. A layout that is `address(v)` is a use of `v` as `layout` with the named
  register, for an array `x3`. One that is `bound(s, 64)` with a symbol that ends in `WV` is an imported
  layout (§6.4). Any other says nothing. The functions whose names end in `WithLayoutString` take something
  else and are not among these.
- **allocation**: a call of such a stub while `x0` holds `address(v)`, or of an allocation function
  while its register holds it, is a use of `v` as `allocated` with that register.
- **string literal**: Swift keeps a string of more than 15 bytes as two words, the count word and the object word. The object word of a literal is the address of its
  first byte less 32, with bit 63 set. `a` is used
  - as `largeString`, when an `ORR` gives `large(v)` with `v` + 32 = `a`, or when the same `ORR` has `either(V)` as its operand, with a `v` in `V` for which `v` + 32 = `a`; the register is the one that receives
    the result, which is unknown in the second case. No other rule looks at `either`, and a meet keeps it only when both sets are equal;
  - as `literalCall`, by a call of a stub that leads to `$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC` while `x0` holds
    `address(a)`, with the register `x0`. The call states the count when `x1` holds `constant(n)`, and whether the text is ASCII when `x2` holds `constant(0)` or `constant(1)`.
    Every walk that reaches the call states for itself.
- **async function pointer**: `v` is used as `asyncFunction`
  - by a call of a stub that leads to `swift_task_create` or `swift_asyncLet_begin` while `x3` holds `address(v)`
    or `signed(v)`, with the register `x3`;
  - by a call of a stub that leads to `swift_task_alloc` while `x0` holds `size(v + 4)`, with the register `x0`:
    a caller allocates the context that the pointer states.

### 4.6 Table branches

A switch reads how far to jump from a table. The `BR` here is the unsigned word only: a signed branch authenticates its register, and a
sum of an anchor and an entry has no signature, so no table stands behind `BRAA` and its relatives, which end their block all the
same. All of this must stand in the block (§4.4) of the `BR Xt`, and every
register is looked up backwards: the *last write* of a register before a word is the nearest word before it
in the block that writes it. A word writes a register when the effects table says so or when it is one of the pointer words of
§4.2 for that register. A word that is refused, a data word, a `BL` and a `BLR` write every register. A *register move* is an `ORR` of
the zero register and an unshifted register, 32 or 64 bits wide. No register named here is register 31, unless it says so.

1. The last write of `Xt` before the `BR` is a 64-bit `ADD Xt, Xa, Xe, LSL #s` of registers, `s` from 0 to 3; with `s` 0 the
   two operands can stand in either order, and the order given is tried first.
2. Before it, by the flow, `Xa` holds `address(a)`, the *anchor*.
3. The last write of `Xe` before the `ADD` is a load of a general register with a register offset: `LDRB`, `LDRH` or `LDR` of a `W`
   register, or `LDRSB`, `LDRSH` or `LDRSW` of an `X` register (these are the *signed* ones). Its width is `w` bytes, its index `Xm` or `Wm`, extended with `LSL`, `UXTW`
   or `SXTW`, by a shift of log2 `w`. Its base holds `address(t)`, the *table*.
4. No call stands between the load and the `BR`.

The use of `t` is `table`; its place is the load, its register the base.

The number of entries is known in two ways.

**Clamped.** The last write of the index register before the load is `CSEL Xm, Xm, XZR, LS`, the load takes `Xm` with `LSL`, and the word before
the `CSEL` is in the same block and is a 64-bit `CMP Xm, #n`, unshifted. The compiler writes this for arm64e. The table has `n` + 1 entries.

**Checked.** The table is not clamped, and

5. the block starts after a `B.HI` or `B.HS` that is not a data word, no direct branch of the function leads to its start, which is no word entered another way (§4.4), and the word before
   that branch is in the same block as the branch and is a `CMP` of a register `Ri` and an unshifted immediate `n`;
6. the index of the load is `Ri`, not written in the block before the load; or its last write there is a register move from `Ri`, and `Ri`
   is not written in the block before that move;
7. the whole index is checked: the `CMP` is a 64-bit one; or it is a 32-bit one, and the load takes `Wm` with `UXTW`, or the move of
   point 6 is one of `W` registers, or the last write of `Ri` before the `CMP` in its block is an `LDRB`, `LDRH` or `LDR` of a `W` register or a
   data-processing word (bits 28 to 25 are 1000, 1001, 0101 or 1101) with bit 31 clear that is no `ADR`: all of these clear the high half. The
   loads are those with an unsigned, register, pre- or post-indexed offset (not one that writes the same register back), and the literal `LDR`. Other words that do so, such as `LDUR` or
   `LDRSB` of a `W` register, are not looked for.

It then has `n` + 1 entries after a `B.HI` and `n` after a `B.HS`, if its end is confirmed (§5.12). A `BR` whose place is reached by two walks
(§4.3) is looked at in its own function only.

## 5. Records

A record, except a `stringLiteral` (§5.15), is tried only at an address in a data place or a reference place that is reached: used by code (§4.5), the target
of a pointer slot of the image (M §4.2; every slot of every chain and every fixup of the opcodes is tried), given by the
walk of §5.2, named by a metadata section (§5.3), given by F as an `asyncRecord` (§5.13), or named by a reference of a recognized record. A
`boxMetadata` is tried at 16 bytes before each such address, too. That alone does not make its start a
reached address: nothing else is tried there, and it has no unknown row.
Records are recognized until no more addresses are reached.

"A name" is a mangled name that starts in the names and scans without failure (M §5) to at least one
byte, with its zero byte in the names. Every record lies inside one data place, a `stringLiteral` inside the strings, those of §5.16 inside one reference place, and, unless a rule says
otherwise, is mapped. "A tagged name" is a direct reference whose value, taken as a signed word, has bit
0 set and which leads to a name once that bit is cleared. "A code reference" is a direct reference to a
code address.

| Kind | Bytes | Where |
| --- | --- | --- |
| `typeNameReference` | 8 | `__TEXT,__const` |
| `typeNameCell` | 8 | not in `__TEXT` |
| `selfNamedTypeCell` | 8 | not in `__TEXT` |
| `captureDescriptor` | 12 + 4c + 8s | the captures |
| `keyPathPattern` | 24 + n | `__TEXT,__const` |
| `keyPathOnceToken` | 8 | not in `__TEXT` |
| `keyPathArgumentWitnesses` | 32 | not in `__TEXT` |
| `genericEnvironment` | §5.5 | the names |
| `boxMetadata` | 40 | not in `__TEXT` |
| `existentialShape`, `nonUniqueExistentialShape` | §5.7 | `__TEXT,__const` |
| `existentialShapeCache` | 8 | not in `__TEXT` |
| `objcProtocolReference` | 8 | `__TEXT,__const` |
| `conformanceDescriptor` | §5.9 | `__TEXT,__const` |
| `staticArray` | §5.10 | not in `__TEXT` |
| `staticArrayHeader` | 32 or 40 | not in `__TEXT` |
| `staticObjectHeader` | 24 | not in `__TEXT` |
| `typeLayout` | 24 | `__TEXT,__const` |
| `jumpTable` | §5.12 | a data place of `__TEXT`, or the code |
| `asyncFunctionPointer` | 8 | `__TEXT,__const` |
| `stringLiteral` | §5.15 | the strings |
| `selectorReference`, `classReference`, `protocolReference` | 8 | a reference place |
| `typeName` | the name and its zero byte | the names |
| `metadataSource` | the string and its zero byte | the names |

### 5.1 References, cells and names

- **`typeNameReference`**: at a multiple of 8. Word 0 is a direct reference to a name, word 1 the
  length of that name exactly, without its zero byte.
- **`typeNameCell`**: at a multiple of 8, eight zero bytes. At least one lookup has it as the cell, all
  its lookups have the same reference, and that is a `typeNameReference`. The cell itself holds no
  reference; `lookup` is the address of the `typeNameReference`.
- **`selfNamedTypeCell`**: at a multiple of 8. Word 0 is a direct reference to a name, word 1 the
  negated length of it exactly.
- **`typeName`**: a name that a recognized record of another kind or a metadata section (§5.3) refers
  to. Its own references are the symbolic references in it.

A `typeNameCell` and a `keyPathOnceToken` need not be mapped: their eight bytes are zero (§2) and inside
one data place.

### 5.2 Capture descriptors

The captures are walked from their start. When that is not a multiple of 4, or they are not mapped as a
whole, there is no walk and `captures.stopped` is their address. A descriptor is three u32
(captures `c`, metadata sources `s`, bindings), `c` direct references to names and `s` pairs of direct
references: a name and a metadata source, the second of which may be null. The walk goes on at the end
of each descriptor and stops at the first one that does not fit in what is left; `captures.stopped` is
its address, and it is not counted or reached. `captures.records` counts the ones that fit, and all of
them are reached, but one whose references are not all as stated is not recognized.

A **`metadataSource`** is a string in the names of at least one byte, all in `0x21`–`0x7e`, ended by a
zero byte in the names.

### 5.3 Names that the metadata sections refer to

M §3 walks the sections `__swift5_fieldmd`, `__swift5_assocty` and `__swift5_builtin`. In each record
that this walk passes over whole, whatever else M says about it, these words are direct references to
names:

| Section | Words of a record |
| --- | --- |
| `__swift5_fieldmd` | the type, the superclass, and the type of each field (M §7.5) |
| `__swift5_assocty` | the conforming type, the protocol, and the type of each entry (M §11) |
| `__swift5_builtin` | the type (M §11) |

A word that is not null and leads to a name reaches it. Any other word reaches nothing here; M's
document says why it cannot be read.

### 5.4 Key path patterns

A pattern is what the runtime makes a key path from. At a multiple of 8:

| Offset | Content | Rule |
| --- | --- | --- |
| 0 | once token | null, or a direct reference to a `keyPathOnceToken` |
| 4 | generic environment | null, or a direct reference to a multiple of 4 in the names |
| 8 | root type | a tagged name |
| 12 | value type | a tagged name |
| 16 | Objective-C key path | null, or a direct reference to a C string (M §5) |
| 20 | header, u32 | bits 0–23 the size `n` of what follows, a multiple of 4; of the others only bit 31 may be set |

With `n` = 0 the pattern has no component and is the identity. Otherwise components follow one
another, a tagged name (role `componentType`) between two of them, and the last ends at exactly
24 + n. A component is a header u32 and a body of words. Bit 31 of the header is clear; bits 24–30 are
its kind and bits 0–23 its payload.

| Kind | Component | Payload | Body |
| --- | --- | --- | --- |
| 1 | `struct` | bits 0–22 an offset, bit 23 mutable | see below |
| 3 | `class` | the same | see below |
| 2 | `computed` | flags | identifier; getter; with `0x400000` setter; with `0x80000` argument layout, argument witnesses, argument initializer |
| 4 | `optionalChain`, `optionalWrap`, `optionalForce` | 0, 1, 2; no other | none |
| 0 | `external` | the count `a` of arguments | property descriptor, then `a` tagged names. A component of kind 1, 2 or 3 follows, without a name between them |

- Offset `0x7ffffd`: one word, an indirectable reference (M §4.2) that is not null (`fieldOffset`).
  `0x7ffffe` and `0x7fffff`: one word, a number. Any other offset: no body.
- Flags of `computed`: `0x800000` mutating, `0x400000` settable, `0x200000` and `0x100000` the
  identifier is a number, `0x80000` arguments, and in bits 0–3 how the identifier is found: 0; 1, a
  function; 2, a pointer slot. Any other bit or value, both identifier flags at once, and one of them
  with a value other than 0 in bits 0–3 are not a pattern.
- `identifier`: a number is no reference. Otherwise a direct reference that is not null and leads into
  a segment; with 1 a code reference; with 2 to a pointer slot that resolves.
- `getter`, `setter`, `argumentLayout`, `argumentInitializer`: code references.
- `argumentWitnesses`: null, or a direct reference to a `keyPathArgumentWitnesses`.
- `propertyDescriptor`: an indirectable reference; null is allowed.
- An address is in a segment when the memory range of one holds it, zero-fill included. With bit 0
  clear, an indirectable reference must lead into a segment; with bit 0 set, to a pointer slot that
  resolves.

A **`keyPathOnceToken`** is eight zero bytes (§2) at a multiple of 8. A **`keyPathArgumentWitnesses`** is four
pointer slots at a multiple of 8, each of which resolves to a code address or a symbol; the first may be
eight zero bytes (§2). These two and a `genericEnvironment` are tried only where a pattern refers to them. A
pattern is recognized only when its token and its witnesses are, whether or not its environment is.

### 5.5 Generic environments

At a multiple of 4. Flags u32 (levels `l` in bits 0–11, at least 1; requirements `q` in bits 12–27; no
other bit), `l` u16 counts that do not decrease, one byte for each parameter that the last of them
counts, zero bytes to a multiple of 4 of the offset in the record, and then requirements of 12 bytes
(M §7.3): first `q` of them, then those that `q` does not count.

- Every requirement has flags whose bits 0–4 are 0, 1, 2, 4, 5 or 31 and which have no other bit than
  these, `0x20`, `0x80` and `0x100`, and a name as its subject (`requirementSubject`).
- For the kinds 1, 2 and 4 the second word is a name, too (`requirementType`). For the kind 0 it is an
  indirectable reference to a protocol (`requirementProtocol`), not null and with bit 1 clear. For the
  others it is no reference and is not checked.
- After the first `q`, the compiler writes one requirement of kind 5 for each parameter that suppresses
  `Copyable` or `Escapable`. So the next 12 bytes belong to the record, again and again, while they
  have the flags `0x05` or `0x25`, a name as the subject, a u16 parameter index below the number of
  parameters and above that of every earlier requirement of kind 5 whose index is not `0xffff`, and a u16
  set of 1, 2 or 3.

`requirements` is the number of those read, counted by `q` or not. The compiler counts a requirement to a
marker protocol in `q` but writes none. An environment whose first `q` requirements do not all fit stays
unknown.

### 5.6 Box metadata

The metadata of a heap object that the compiler lays out itself: a box for a captured variable, or the
context of a closure. At a multiple of 8. Code and the runtime use the address 16 bytes after the start,
the `addressPoint`.

| Offset | Content | Rule |
| --- | --- | --- |
| 0 | destructor | a pointer slot that resolves to a code address |
| 8 | value witnesses, eight bytes | zero (§2) |
| 16 | kind, eight bytes | `0x400` |
| 24 | offset of the first capture, u32 | 0 or at least 16 |
| 28 | u32 | zero |
| 32 | capture descriptor | a pointer slot that resolves to a recognized `captureDescriptor`, or eight zero bytes (§2) |

With zero at 32, the address point must be `allocated` (§4.5), too. The compiler shares one metadata
between boxes of one layout, so the capture descriptor is that of one of them, not of every one.

### 5.7 Existential type shapes

A shape is tried only where a symbolic reference `0x0a` (`existentialShape`) or `0x0b`
(`nonUniqueExistentialShape`) of a recognized `typeName` leads. The control byte alone says which form it
is. Code also hands shapes to the runtime; one that only code reaches is not recognized and stays unknown.
A shape stands at a multiple of 4.

Let `b` be 4 for `0x0b` and 0 for `0x0a`. All integers are little-endian.

| Offset | Content | Rule |
| --- | --- | --- |
| 0 (`0x0b` only) | uniquing cache | direct reference, not null, to an `existentialShapeCache` |
| b | flags u32 | see below |
| b+4 | existential type | direct reference, not null, to a name without symbolic references |
| b+8 | requirement header: four u16: parameters `p`, requirements `r`, key arguments `k`, flags | flags 0 |
| b+16, with `0x100` | generalization header: the same four u16: `g`, `s`, `j`, flags | flags 0 |
| next, with `0x200` | type expression | direct reference, not null, to a name without symbolic references |
| next | parameter descriptors, one byte each | see below |
| next | zero bytes until the offset from the record start is a multiple of 4 | |
| next | `r` requirements of the requirement signature, then `s` of the generalization signature | 12 bytes each |

Without `0x100`, `g`, `s` and `j` are 0 and there is no second header.

**Flags.** Bits 0–7 are the special kind: 0 none, 1 class, 2 metatype. `0x100` generalization signature,
`0x200` type expression, `0x800` implicit requirement parameters, `0x1000` implicit generalization
parameters. Recognized only when: the special kind is 0, 1 or 2; no other bit is set; `0x200` is set
exactly when the kind is 2; `0x1000` is set only with `0x100`. Special kind 3 (explicit layout), `0x400`
(suggested value witnesses, one indirectable word after the type expression) and `0x2000` (type packs)
are not read. Such a shape stays unknown.

**Counts.** `p` is at least 1 and `p` = `g` + 1 (the generalization parameters, then `Self`). With
`0x100`, `g` is at least 1. `k` is the number of the `p` parameters whose descriptor byte is `0x80`, plus
the number of the `r` requirements with flag bit `0x80`; `j` is the same for the `g` parameters and the `s`
requirements. Where the descriptors are implicit (`0x800` for the first list, `0x1000` for the second),
every parameter counts as `0x80`.

**Parameter descriptors.** `p` bytes unless `0x800`, then `g` bytes unless `0x1000` or without `0x100`.
Each is `0x80` or `0x00`. One padding run follows both lists together.

**Type expression.** With special kind 2 the name is `x` followed by one or more `m` (`xm`, `xmm`). Any
other text is not a shape.

**Requirement.** Flags u32, subject (direct reference, not null, to a name; role `requirementSubject`),
second word.

| Flags | Kind | Second word | Condition |
| --- | --- | --- | --- |
| `0x80` | protocol with witness table | indirectable reference to a protocol descriptor | bit 1 clear |
| `0x00` | Objective-C protocol | indirectable reference to a protocol | bit 1 set |
| `0x01` | same type | direct reference to a name (`requirementType`) | |
| `0x02` | base class | the same | |
| `0x05` | inverted protocols | two u16, no reference: index, set | index `0xFFFF` and set `0xFFFE` or `0xFFFD`; or index below the parameter count of that signature and set 1, 2 or 3 |
| `0x1F` | layout | u32 0, no reference | |

A shape with any other flags value (same conformance, same shape, pack or value bits) stays unknown. The
word for a protocol has two tags, bit 0 indirect and bit 1 Objective-C; with both cleared it is the offset.
A word whose offset is 0 is null and does not fit, and the rules of §5.4 for an indirectable reference hold
for any other. The order of the rows is
the compiler's and is not checked.

**Marker protocols.** A requirement on a marker protocol (`Sendable`) is neither written nor counted in a
shape: `any P<Int> & Sendable` has the header and the rows of `any P<Int>`, and the source leaves the loop
before it counts. The name omits `Sendable` too. This differs from a generic
environment (§5.5).

**End.** Stated by the record: `b + 16`, plus 8 with `0x100`, plus 4 with `0x200`, plus the descriptor
bytes, rounded up to a multiple of 4, plus `12 (r + s)`.

A shape is recognized only when its cache is; a cache that §5.14 drops does not drop its shape. A target
is tried also when M declines the reference. An address that both `0x0a` and `0x0b` lead to is dropped as
two kinds (§5.14), also when only one of the two forms fits.

An **`existentialShapeCache`** is eight zero bytes (§2) at a multiple of 8, which may be zero-fill. It is
tried only where a shape refers to it.

### 5.8 Objective-C protocol references

An `objcProtocolReference` is tried only where a symbolic reference `0x0c` of a recognized `typeName`
leads, and only when M does not decline that reference. At a multiple of 4:

| Offset | Content | Rule |
| --- | --- | --- |
| 0 | protocol slot | direct reference, not null, to a pointer slot at a multiple of 8 that resolves; it need not be in a data place |
| 4 | name | direct reference, not null, to a name without symbolic references |

What the slot leads to, the structure of the Objective-C protocol, is not a record here.

### 5.9 Protocol conformance descriptors

M §10 lists the conformances of the image from the section `__swift5_proto`. Each word of that section at
which M reads one reaches its descriptor, `by` `metadata`. A `conformanceDescriptor` is tried only there. It
stands at a multiple of 4 and says what conforms to which protocol, with which witness table:

| Offset | Content (`role`) | Rule |
| --- | --- | --- |
| 0 | the protocol (`protocol`) | an indirectable reference, not null |
| 4 | the conforming type (`conformingType`) | by the type reference kind, below; not null |
| 8 | the witness table (`witnessTable`) | a direct reference into a segment; null only with `genericWitnessTable` |
| 12 | flags u32 | M §10, no unrecognized bit |

After it come, in this order, the parts that the flags announce. Nothing separates them, and the record
ends after the last:

| With | Bytes | Content |
| --- | --- | --- |
| `retroactive` | 4 | the module of the conformance (`retroactiveContext`): an indirectable reference, not null |
| bits 8–15, `c` | 12c | conditional requirements |
| bits 24–31, `d` | 8d | pack descriptors: four u16, of which the first is 0 or 1 and the last is 0 |
| `resilientWitnesses` | 4 + 8w | the count `w`, u32, at least 1; then `w` pairs |
| `genericWitnessTable` | 12 | two u16, `instantiator`, `privateData` |
| `globalActorIsolation` | 8 | `globalActor`, `globalActorConformance` |

- **Conforming type.** Kind 0 is a direct reference into a segment. Kind 1 is a direct reference to a
  pointer slot that resolves; the row is `indirect`. Kind 2 is a direct reference to a C string (M §5) that
  is not empty, the name of an Objective-C class. A descriptor with another kind stays unknown. The kinds 0
  and 1 lead to the descriptor of the type, or with `conformanceOfProtocol` to that of the extension.
- **Conditional requirements.** Flags u32, a name as the subject (`requirementSubject`) and a second word,
  as the table of §5.7 says for the flags `0x80`, `0x00`, `0x01`, `0x02`, `0x05` and `0x1F`, and with these
  changes: flags may also have bit `0x20`, and of every kind but 0 also `0x100`; the kind 4, same shape,
  has a name (`requirementType`) as second word; and an index of the kind 5 other than `0xFFFF` has no
  upper limit, since a descriptor does not state the number of parameters. The compiler counts the
  requirements that suppress `Copyable` or `Escapable` here, unlike in a generic environment (§5.5).
- **Resilient witnesses.** Each pair is the requirement (`witnessRequirement`), an indirectable reference,
  not null, and what satisfies it (`witness`), a direct reference into a segment, not null. Bit 0 of the
  second word is a `tag`, as in a tagged name, and no part of the offset, which is not 0 without it. With
  the tag the witness is the encoded name of a type, or of the function that gives a witness table (§6.2),
  and not a function itself. It reaches a `typeName` when a name starts there.
- **Generic witness table.** The first u16 is the number of words of the table at offset 8, which is 0 when
  the compiler leaves the table to the runtime, and the second twice the number of private words, plus 1; an even number does not fit. `instantiator` is null or a code reference,
  `privateData` null or a direct reference into a segment.
- **Global actor.** `globalActor` is a direct reference to a name, `globalActorConformance` an indirectable
  reference, not null.

`traits` are the names that M §10 gives to the flags. `requirements`, `packs` and `witnesses` are `c`, `d` and
`w`, each only when it is not 0. **`instantiation`** is there exactly with `genericWitnessTable`: the runtime
then builds the witness table that code uses, and the table at offset 8, if there is one, is only the pattern
for it. `words` is how many words of the pattern it copies, `privateWords` how many words stand before the
table that it builds. The size of that table follows from the protocol and is not stated here. Without `instantiation` the table at offset 8 is the
one that code uses.

**What the instantiator stores.** With an `instantiator`, `instantiation` can have `filled` or `filledReason`.
The runtime calls the instantiator with the new table in `x0`, the metadata of the conforming type in `x1` and
the instantiation arguments in `x2`, after it has copied the pattern. The words of the function are gone through
with the values and the step of §4 from `x0` to `x2` of the entry. `filled` lists, by `index`, the words 1 to
`words` − 1 that the instantiator stores: `from`, the address of the store, and for the result of
`swift_getWitnessTable` the `form` `witnessTable`, the address of the `call`, `conformance`, the address of a
conformance descriptor, or `conformanceSymbol`, the symbol ending in `Mc` that `x0` of the call is bound to,
and `metadata` `entry(x1)` when `x1` of the call is that of the entry. The instantiation arguments of the call
are not stated. A row without these has a `reason`: `storedValue`, another value is stored; `notOnEveryWay`,
the ways to the returns do not store the same there. Without `filled` and `filledReason` no word is stored.

`filledReason` leaves every word unknown. The first that the pass meets, lowest word first, stands:

| `filledReason` | When |
| --- | --- |
| `notAFunction` | the instantiator is no function start (§3.1) |
| `unreadWord` | a data word, or a word that the table of §2 refuses |
| `indirectBranch` | `BR` or `BLR` in the instantiator |
| `leaves` | a branch or a fall that leaves the function or leads back to its start |
| `otherCall` | a `BL` that is neither a stub of `swift_getWitnessTable` nor to a function start, or one to a function that gets the table |
| `helper…` | a `BL` to a function of the image that is not the helper below |
| `tableLeaves` | the table is an argument of the call, stands in the frame at or above `x2` of the call, or is stored in the table |
| `unknownStore` | a store or update whose base is neither in the frame nor the table, or a store to the table that is not one 8-byte general register at a constant offset with an unchanged base |
| `outsidePattern` | a store to the table at an offset that is no word from 1 to `words` − 1: word 0, a private word, a requirement behind the pattern |
| `noReturn` | no way leads to a `RET` |

**A local helper.** A `BL` of the instantiator to a function of the image is accepted when, by the flow over
that function and one level deep, every way to a `RET` returns either the content of one 8-byte writable word C
where it is not zero, or the result of `swift_getWitnessTable` that the way has stored to C (`STLR` or `STR`).
C is tested by `CBZ` or `CBNZ`, loaded and stored at the same address, and there is no other store outside the
frame and no other branch out. No call of the helper receives the table: where the instantiator holds it in one of
`x0` to `x8` or `x20` at its call, the helper does not leave it in one of these at a call of its own, and no word
of the frame at or above `x2` of `swift_getWitnessTable` holds it. What an earlier helper returned says nothing
where the getter is given it. Before `swift_getWitnessTable` there can be other calls, each by `BL` to a
function or stub, or by `BLR` through an argument that the instantiator passed as the address of one; none gets
an address of the frame, and when there are calls `x1` of `swift_getWitnessTable` is the result of one. Which
call gives the metadata follows from that and from nothing else, and no called function is read. Arguments of the helper are replaced by what the instantiator
passes at this call. A `PAC` signing instruction keeps the address it signs; the word that was read at an address is
not that address. The word's row has `form`
`cachedWitnessTable` and states, and only states:

| Key | What |
| --- | --- |
| `helper`, `call`, `getter` | the helper, the call of it, and the `BL` of `swift_getWitnessTable` in it |
| `cache`, `cacheZero` | C, and whether the file holds zero there |
| `conformance`, `conditions` | the descriptor in `x0`, and how many conditional requirements its flags state; or `conformanceSymbol`; neither when not proven |
| `metadata` | what is in `x1`: `from` `entry(x1)`, or `accessor` with the description of that call and, when `x0` of it is a constant, `request` (the same number as `arguments.x0`) |
| `calls` | with two calls or more, the description of each, in order |
| `arguments`, `argumentsReason` | what is in `x2`: `none` (zero), `entry(x2)` or `stackArray`; else the reason `leftByCall` (what a call left there) or `notStated` |
| `argumentWords` | of a `stackArray`, as many words as the descriptor states conditions: each a proven value or null |

A call is described by `call` (its address), `address` or `symbol` of its target, and `arguments`: what is proven
in `x0` to `x3`, by register. How many of these the target takes is not known. A value is a number, an address,
`entry(xN)`, or `{resultOf: call}`, the result of the call at that address.

The word is the content of C or the result of that call. The document does not say that the content of C is
this table: that depends on who else writes C.

The reasons are `helperResult` (a way returns something else), `helperNoTest`, `helperNoGetter`,
`helperGetterPlace`, `helperGetterDiffers`, `helperCacheAddress`, `helperCacheDiffers`, `helperLoad`,
`helperStore`, `helperBranch`, `helperLeaves`, `helperIndirectBranch`, `helperIndirectCall`, `helperOtherCall`,
`helperMetadata`, `helperTablePassed`, `helperFrameGiven`, `helperUnreadWord` and `helperTooLong`.

Where the runtime reads the instantiation arguments (`stdlib/public/runtime/Metadata.cpp` at
`swift-6.4.4-RELEASE`): `swift_getWitnessTable` returns the pattern without reading them when there is no
generic table or it needs no instantiation; `instantiateWitnessTable` copies one for each conditional
requirement that has a key argument and passes the array on to the instantiator.

### 5.10 Static arrays and objects

Heap objects that the compiler lays out in the image. Their address is that of the metadata word, and the
elements of an array begin 32 bytes after it:

| Offset | Content |
| --- | --- |
| 0 | metadata |
| 8 | reference count |
| 16 | of an array, the count, eight bytes |
| 24 | of an array, twice the capacity, plus 1 or not |

They come in two forms. An array literal of constants is **complete** in the image when the target is macOS 15
or later. Any other object, and an array for an older target, is **initialized** at run time: its first two
words are zero, a once token stands before it, and code hands the metadata and the object to
`swift_initStaticObject`. `-Onone` lays out neither.

**Count.** The count is at least 1, and the word after it is twice the count or that plus 1. This holds for
every array here.

**Complete.** At a multiple of 8, a pointer slot that resolves to the symbol `$ss20__StaticArrayStorageCN`,
then one that resolves to `_swiftImmortalRefCount`, then a count. It is tried at every pointer slot of the
image that resolves to the first symbol, whether or not anything reaches it. The record is a
**`staticArrayHeader`** of 32 bytes: its metadata is one class for all element types, so nothing in the image
states the size of an element, and the end of the last one is not known. The elements begin at `end`.

**Initialized.** Tried at `v` for each `initialized` use of `v` (§4.5). `v` is a multiple of 8, and the 24 bytes
from `v − 8` are mapped and zero (§2): the token, the metadata and the reference count. The record starts at `v − 8`, and
`addressPoint` is `v`. It is

- a **`staticObjectHeader`** of 24 bytes, unless `v` has a reference (§4.5), that is a recognized
  `typeNameReference`, and its name is `_ContiguousArrayStorage<T>`: the bytes
  `s23_ContiguousArrayStorageC`, or a symbolic reference `0x02` whose slot resolves to the symbol
  `$ss23_ContiguousArrayStorageCMn`, then `y`, `T`, `G` and the end of the name;
- with such a name a count must follow, or nothing is recognized. When `T` is in the table below, the record is
  a **`staticArray`** that ends at `v + 32 + count · stride`;
- with such a name and any other `T`, a **`staticArrayHeader`** of 40 bytes, which ends at `v + 32`.

Nothing is recognized when the record so ended does not lie mapped in one data place.

| `T` | `stride` |
| --- | --- |
| `Si`, `Su`, `Sd`, `s5Int64V`, `s6UInt64V` | 8 |
| `Sf`, `s5Int32V`, `s6UInt32V` | 4 |
| `s5Int16V`, `s6UInt16V` | 2 |
| `Sb`, `s4Int8V`, `s5UInt8V` | 1 |
| `SS` | 16 |
| `s12StaticStringV` | 24 |

`T` is one of these texts or, for one that begins with `s`, a symbolic reference `0x02` whose slot resolves to
the symbol `$s`, the text, `Mn`: the compiler names these types by their descriptors. `count` is that of the
array, `stride` the size of an element with its padding, and `element` the text in the table.
An initializer can state an address only through a fixup, so in a `staticArray` every pointer slot that
starts from `v + 32` on and before the end is a reference (`element`), and there is no other. The text of a longer `String` is held
as its address less 32 with bit 63 set. M §4 declines such a slot (`taggedPointer`), and the row has that
`declined` and no address.

### 5.11 Type layouts

The size, stride, flags and number of extra inhabitants of a type, which code hands to the runtime when it
builds the metadata of a type that holds one. The compiler writes a constant for each distinct layout that no
runtime table states. A `typeLayout` is tried only at an address used as `layout` (§4.5), at a multiple of 8:

| Offset | Content | Rule |
| --- | --- | --- |
| 0 | `size`, eight bytes | below 2^63 |
| 8 | `stride`, eight bytes | `size` rounded up to a multiple of the alignment, and at least 1 |
| 16 | `flags`, u32 | bits 0–7 are the alignment less 1, a power of two less 1; of the others only those of `0x03BB0000`; `0x00100000` only with `0x00020000` |
| 20 | `extraInhabitants`, u32 | at most `0x7FFFFFFF` |

It has no references. The call proves it, not the bytes: the same four words stand in every value witness
table, at the offset 64, and many constants look like them.

### 5.12 Jump tables

A `jumpTable` is tried only at an address used as `table` (§4.6). It has `count` entries of `width` bytes, one after the other, and
no terminator. An entry `e`, sign-extended when the load is, leads to `anchor` + (`e` << `shift`). It is proven when

- every use of `t` as `table` is clamped or checked, and all of them have the same `width`, `signed`, `shift`, `anchor` and number of
  entries, and belong to one function;
- the number of entries is from 1 to 4096, `t` is a multiple of `width` and the entries are mapped;
- every entry leads to a multiple of 4 inside that function that is not a data word and not in the table;
- no address after `t` and before its end is reached (§5), by any use;
- when no use of it is clamped, its end is *confirmed*: its last entry is not 0, and from its end to the next reached address in the
  data place, or to the end of the place when there is none, there are fewer than 16 bytes, all of them 0.

The last two are looked at once, after no more addresses are reached but before the cases of tables are. The end of a checked table needs them because the check can be the
programmer's own and wider than the table: the compiler leaves out the cases that it knows not to occur, and what follows the table
would be counted. A confirmed end is wrong only where an object that nothing refers to fills the space exactly.

The compiler can also put a table into the code, behind the function that uses it: all tables for arm64e, and those without optimization.
No data-in-code entry need say so, but the linker lists such a table among the function starts, so the image states where it
starts and where the next thing starts. A table in the code is tried only when `t` is itself such a start, other than that of the function that
uses it, or when every use of it is clamped. Its number of entries is then

- when `t` is a start: the bytes from `t` to the end of that range (§3.1), divided by 4. The `width` must be 4, and when a use is clamped,
  the clamp must give the same number. A check can be wider, not narrower. A use with neither is allowed here. When no use is clamped, the last
  entry must not be 0: it can be what fills the space up to the next start. The table has `bounded`;
- otherwise that of the clamp, and the table must lie inside the function that uses it.

It is proven when, too, all its uses have the same `width`, `signed`, `shift` and `anchor` and belong to one function, the second and third rule and the rule about addresses inside
it hold, and no `B`, `BL` or conditional branch in a word outside it leads into it or to its start. Its end needs no confirmation. Otherwise it has no
row, and its start counts in `elsewhere.code`, as any use of an address in the code. The flow does not know the table: its words are read as
instructions, in a block or a function that no path enters.

At last the tables that hold so far, in data and in the code, are looked at together. When an entry of one leads into a table in the code, neither
of the two is proven; tables in the code that overlap count as one here.

When a table is not proven, the reason is `tableExtent` if a use is neither clamped nor checked, or an address inside it is
reached, or its end is not confirmed, and `tableUse` otherwise. A table without entries has no last entry, so its end is not confirmed. When
uses with a clamp or a check disagree, no end is looked at, and the reason is `tableUse`; so it is for a table outside `__TEXT`. A table that is not proven has no references and reaches nothing.

A table in a data place with neither a clamp nor a check has a start and no end that the image states: a switch over all cases of an enumeration has none.
Each entry, also one that is 0, is a reference `case`. The code addresses that it leads to are reached. Each entry looked at is a unit of
work (M §3.1).

### 5.13 Async function pointers

An async function is called through a constant that states its context size. An `asyncFunctionPointer` is tried at an address used
as `asyncFunction` (§4.5), and at each `asyncRecord` that F gives a method, an override, a witness or a default whose declaration is `async`
([SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F, §3; not one with `calleeAllocated`, whose record is another), at a multiple of 4:

F is read by itself, with its own limits and its own pointers (M §4.1). When F refuses the image, no record is given by it, and the document
says so in `functionMap`. A declaration that F gives without a function has none either.

| Offset | Content | Rule |
| --- | --- | --- |
| 0 | the function | a code reference that is not null and leads to the start of a function (§3.1) |
| 4 | `contextSize`, u32 | a multiple of 16, at least 16 and below 2^31 |

### 5.14 Overlap

Records are recognized without regard to each other, then compared once. Where two of them overlap, or
two kinds fit one address, none of them is proven. What their references reached stays reached.

### 5.15 String literals

A **literal slot** is a pointer slot `s` at a multiple of 8 in a data place outside `__TEXT` that M §4.1 or §4.2 declines as `taggedPointer`, so that it is a rebase without
authentication, for which all of this holds:

- its high byte is `0x80`: with chained fixups the bits 36–43 of the slot in the formats 2 and 6, and 43–50 in the format 12; with opcodes the bits 56–63 of the word;
- its target plus 32 is an address `a` in the strings. The target is that of the rebase (M §4.1), and with opcodes the bits 0–55 of the word;
- the eight bytes at `s` − 8 are mapped and lie in the data place of `s`, and no slot holds any of them;
- they are a count word: the bits 48–63 are `0xD000`, ASCII, or `0x1000`, not ASCII, and the low 48 bits are the count `n`.

It is a use of `a` as `literalSlot`, from `s`. It states the count and whether the text is ASCII. It is no use as `pointer` and reaches no other address.

A `stringLiteral` is tried at each address in the strings that is used as `largeString`, `literalCall` or `literalSlot`. Its bytes go from there to the first zero byte, which
is part of the record and lies in the strings. All of this holds:

- the text has more than 15 bytes if any of its uses is `largeString` or `literalSlot`, else at least 1;
- the text is well-formed UTF-8;
- the start is that of the strings, or the byte before the start is zero, whatever put it there;
- each use that states a count states the length of the text, and each that says whether it is ASCII is right.

A `stringLiteral`, proven or unknown, lists only the uses of its own start, all of them. The count word that code puts together beside an object word is not looked at. Text that holds a zero byte never stands in the strings.

### 5.16 Objective-C references

At a multiple of 8 in a reference place, tried only there, and nothing else is: 8 bytes that are one pointer slot of the image, which M does not decline and which has no authentication. No other
slot starts less than 8 bytes from its start.

| Kind | Section | The slot |
| --- | --- | --- |
| `selectorReference` | `__objc_selrefs` | resolves to an address `a` in the first section `__objc_methname` of `__TEXT`, whose type is 2 (as for the strings) and which is mapped |
| `classReference` | `__objc_classrefs`, `__got` | binds a symbol that begins, as M writes it, with `OBJC_CLASS_$_` and goes on, with the addend 0; or, not in `__got`, resolves to a listed class |
| `classReference` | `__objc_superrefs` | one of the two; or resolves to a listed metaclass; or binds a symbol that begins with `OBJC_METACLASS_$_` and goes on, with the addend 0 |
| `protocolReference` | `__objc_protorefs` | resolves to a listed protocol |

The bytes from `a` to the first zero byte are the **selector**: at least one byte, well-formed UTF-8, with the zero byte in the section, and `a` is the start of the section or the byte before it is zero.
A **list** is every section named `__objc_classlist` or `__objc_nlclslist`, for protocols `__objc_protolist`, of a segment other than `__TEXT`, that has bytes and whose range is inside its segment's memory range and ends below 2^64. Its slots
are those at the offsets 0, 8, 16 and so on that lie wholly inside it, whether something reaches them or not; one that does not resolve to an address is left out. A **listed class** and a **listed protocol** are the addresses to which they resolve, and a
**listed metaclass** is an address to which the pointer slot at a listed class, its first eight bytes, resolves, with authentication or without. Nothing else of what a class or a protocol holds is looked at.
In `__objc_superrefs` a target that is both a listed metaclass and a listed class counts as the metaclass; elsewhere only listed classes count.

A **selector stub** is an entry of the first section `__objc_stubs` of `__TEXT`, wholly mapped, whose words are those of one of these. An entry of 32 bytes begins at a multiple of 32 from the start of the section, one of 12 at a multiple of 12:

- 32: `ADRP X1`; `LDR X1, [X1, #i]`; `ADRP X16`; `LDR X16, [X16, #j]`; `BR X16`; three times `BRK #1`
- 32: `ADRP X1`; `LDR X1, [X1, #i]`; `ADRP X17`; `ADD X17, X17, #j`; `LDR X16, [X17]`; `BRAA X16, X17`; twice `BRK #1`
- 12: `ADRP X1`; `LDR X1, [X1, #i]`; `B t`

The pointer slot that the second `LDR` of the first two names resolves to the symbol `objc_msgSend`, and `t` is an import stub (§3.2) that leads to it. The loads are of 8 bytes, and no `ADD` is shifted. A call (§4.3) whose target is the start of a selector stub is a use of the address
that `LDR X1` loads from, as `selectorStub`, from the call, with the register 1. It is a fact of this section and not of the flow. No word of a stub that lies outside the code (§2) is a use, and an address that only stubs without a call use is not reached.

As for every record, the target of a proven one is reached (§5), with the use `record`. An address in a reference place that is used as a table and is no proven record has the reason that it would have in the strings.

A class of the image itself is most often used by its own address and not through a slot; that is no use of a record here.

## 6. Rows

### 6.1 Records

One record for each proven record, at its start, and one with the state `unknown` for each reached
address in a data place that no proven record covers, for each address at which a `stringLiteral` is tried and not proven, and for each reached address in a reference place other than `__got` that no proven record covers. Ordered by address.

`uses` lists every way in which the record or an address in it is reached, each once, ordered by
`offset`, `by`, `from` and `register`:

| `by` | `from` | `register` |
| --- | --- | --- |
| `accessed`, `allocated`, `asyncFunction`, `cell`, `formed`, `initialized`, `largeString`, `layout`, `literalCall`, `moved`, `reference`, `table` | the instruction | as §4.5 and §4.6 say |
| `selectorStub` | the call | 1 (§5.16) |
| `declaration` | the word or the pointer slot through which F's entry reaches its function (§5.13); a slot is listed as `pointer` too | |
| `metadata` | the word of the metadata section that refers to it (§5.3, §5.9) | |
| `literalSlot` | the pointer slot of the object word (§5.15) | |
| `pointer` | the pointer slot | |
| `record` | the record that refers to it | |
| `section` | the start of the walk | |

`offset` is the distance of the address used from the start of the record; 0 is left out. The zero byte
that ends a name is part of its record.

`provenBy` lists addresses, ascending and each once, of recognized records also when §5.14 drops them: of a
`typeNameReference` and a `selfNamedTypeCell`, the name; of a `typeNameCell`, the calls that look it up
and the `typeNameReference`; of a `captureDescriptor`, the start of the walk; of a `keyPathPattern`,
the names of the root and value types; of a `boxMetadata`, the capture descriptor, or the calls that
allocate with it when it has none; of a `conformanceDescriptor`, the word of `__swift5_proto`; of a
complete `staticArrayHeader`, its two pointer slots; of the other objects of §5.10, the calls that initialize
them and, but for a `staticObjectHeader`, the `typeNameReference`; of a `typeLayout`, the calls that use it; of a `jumpTable`, its table branches;
of an `asyncFunctionPointer`, the calls that use it and the words of F; of a `stringLiteral`, the places of its uses as
`largeString`, `literalCall` and `literalSlot`; of the kinds of §5.16, the slot of the list for a listed class or protocol, and for a listed metaclass that for its class, the lowest one, and otherwise none;
of any other, the records and the words of metadata sections that refer to it.

`reason` of an unknown record is the first that applies:

| Reason | When |
| --- | --- |
| `overlap` | a record that starts at this address was recognized and dropped by §5.14 |
| `cellNotZero` | a lookup has it as the cell, but it is not eight zero bytes at a multiple of 8 in one data place outside `__TEXT` |
| `lookupsDisagree` | its lookups have different references |
| `tableExtent` | it is used as `table`, and a use is neither clamped nor checked, or an address inside it is reached, or its end is not confirmed |
| `tableUse` | it is used as `table`, and only another rule of §5.12 fails |
| `literalText` | a `stringLiteral` is tried there, and a rule of §5.15 fails |
| `lookupReference` | its lookups have one reference that is not a proven `typeNameReference` |
| `pointersNotRead` | any other, in an image whose `pointers` have `declined`: no slot resolves, so nothing that holds a pointer can be recognized, and no call of an imported function |
| `notRecognized` | any other |

### 6.2 References

One row for each reference that a proven record holds, ordered by record and offset. A null reference
that is allowed has no row.

| `role` | In | Target |
| --- | --- | --- |
| `name` | `typeNameReference`, `selfNamedTypeCell` | a `typeName` |
| `captureType`, `sourceType` | `captureDescriptor` | a `typeName` |
| `metadataSource` | `captureDescriptor` | a `metadataSource` |
| `symbolic` | `typeName` | as the control byte says (M §8.2) |
| `destructor` | `boxMetadata` | code |
| `captureDescriptor` | `boxMetadata` | a `captureDescriptor` |
| `onceToken`, `genericEnvironment`, `argumentWitnesses` | `keyPathPattern` | the record of that kind |
| `rootType`, `valueType`, `componentType`, `externalArgument` | `keyPathPattern` | a `typeName` |
| `objcKeyPath` | `keyPathPattern` | a string |
| `identifier`, `fieldOffset`, `propertyDescriptor` | `keyPathPattern` | §5.4 |
| `getter`, `setter`, `argumentLayout`, `argumentInitializer` | `keyPathPattern` | code |
| `destroy`, `copy`, `equals`, `hash` | `keyPathArgumentWitnesses` | code or a symbol, in this order |
| `requirementSubject`, `requirementType` | `genericEnvironment`, a shape, `conformanceDescriptor` | a `typeName` |
| `requirementProtocol` | the same | a protocol descriptor, or with `tag` an Objective-C protocol |
| `uniqueCache` | `nonUniqueExistentialShape` | an `existentialShapeCache` |
| `existentialType`, `typeExpression` | a shape | a `typeName` |
| `protocolSlot` | `objcProtocolReference` | the pointer slot itself, not what it resolves to |
| `protocolName` | `objcProtocolReference` | a `typeName` |
| `protocol`, `conformingType`, `witnessTable`, `retroactiveContext` | `conformanceDescriptor` | §5.9 |
| `witnessRequirement`, `witness` | `conformanceDescriptor` | the descriptor of a requirement, and what satisfies it |
| `instantiator`, `privateData` | `conformanceDescriptor` | code, and the bytes that the runtime keeps for it |
| `globalActor`, `globalActorConformance` | `conformanceDescriptor` | a `typeName`, and a conformance descriptor |
| `metadata`, `referenceCount` | `staticArrayHeader` | a symbol |
| `element` | `staticArray` | what the slot resolves to |
| `case` | `jumpTable` | code |
| `function` | `asyncFunctionPointer` | code |
| `selector`, `protocol` | `selectorReference`, `protocolReference` | the text, the protocol; `targetKind` is `data` |
| `class`, `metaclass` | `classReference` | the class or metaclass, as the slot resolves to one or the other or binds the symbol of one or the other; `targetKind` of an address is `data`, and a symbol has none |

References of a `boxMetadata`, a `keyPathArgumentWitnesses`, the objects of §5.10 and the kinds of §5.16 are pointer slots: 8 bytes
wide, with the form `bind` when the slot resolves to a symbol and `absolute` otherwise. Those of a
`jumpTable` are as wide as its entries, with the form `scaled`. Every other
one is 4 bytes wide and relative to its own address, with the form `relative`.

- `tag` is bit 0 of a tagged name or a `witness`, 1, and `address` is then the target without it. Of a
  `requirementProtocol` it is 2 when bit 1 is set, and `targetKind` is then `data`.
- An indirectable reference with bit 0 set, and an `identifier` with 2, is `indirect`: `slot` is the
  address of the pointer slot, and `address` or `symbol` what it resolves to. The reference reaches what
  the slot resolves to, not the slot.

For a symbolic one
`control` is the control byte, `offset` is that of the word after it, and M §8.2 says what it leads to:
`address`, `symbol` and `declined` are those of M's reference. When M's `form` is `indirect`, `slot` is
the address of the pointer slot and `indirect` is true. The reference then reaches what the slot
resolves to, not the slot. A reference without an `address` reaches nothing.

`targetKind` of an address is `propertyDescriptor` for that role, `protocolDescriptor` for
`requirementProtocol` and `protocol`, `witnessTable` for that role, `conformanceDescriptor` for
`globalActorConformance`, `contextDescriptor` for `retroactiveContext`, `protocolRequirement` for
`witnessRequirement`, `typeDescriptor` for a `conformingType` of the kinds 0 and 1, or with
`conformanceOfProtocol` `contextDescriptor`, `code` for a code address,
and `data` otherwise. A symbol has none, but `destroy`,
`copy`, `equals` and `hash` are always `code`. For a symbolic reference it follows from M's `kind`, and is
left out when M gives none:

| M's `kind` | `targetKind` |
| --- | --- |
| `class`, `struct`, `enum`, `nominal` | `typeDescriptor` |
| `protocol` | `protocolDescriptor` |
| `opaqueType` | `opaqueTypeDescriptor` |
| `accessor` | `code` |
| any other | `data` |

M declines a reference with the control byte `0x0a`. Here it leads to the target of its word: the row has
that `address`, the `targetKind` `data` and no `declined`, unless the word is null or the byte at the target
is not mapped (M §2). The target needs no alignment and no further bytes, unlike the address that M gives a
shape. M declines one with `0x07`, too. The compiler writes it for the function that gives the witness table
of an associated conformance, in the strings that a `witness` leads to. When its word leads to a code
address, the row has that `address`, the `targetKind` `code` and no `declined`. In both cases the reference
reaches its target, and the name still has M's `declined`. When a proven record of the kind `existentialShape`,
`nonUniqueExistentialShape` or `objcProtocolReference` starts at the target of a symbolic reference, direct or
indirect, its `targetKind` is that kind. `flags` of a shape is a hexadecimal number like an address.

### 6.3 Unclaimed ranges

For each data place, the longest ranges that no proven record covers, ordered by address.

`metadata` lists what M's document places in the range: the `address` of each entry of `types`
(`typeDescriptor`), `protocols` (`protocolDescriptor`) and `conformances` (`conformanceDescriptor`), and
each `witnessTable` of a conformance (`witnessTable`), each address and kind once, ordered by address
and then by kind. M states where these start and not where they end, so the range is not split at them. A
range without any has no `metadata`. A conformance descriptor that is proven here is in no range.

### 6.4 Imported layouts

Code takes the layout of many types from a value witness table of the runtime, 64 bytes after its start.
Nothing of it lies in the image, so it is no record. `importedLayouts` has one row for each imported layout of
§4.5, each once, ordered by `from`, `register` and `slot`: the call (`from`), the `register`, the pointer slot
that binds the table (`slot`), its `symbol` and the `offset`, 64. Without any there is no `importedLayouts`.

## 7. Document

```
document   kind! schemaVersion! model! flowModel! metadataModel! pointerModel! image! functionMap code! captures! elsewhere! counts! records!
           references! unclaimed! importedLayouts likely
code       functions words refused data lookupFunctions declined
captures   records! proven! stopped
elsewhere  code! other!
counts     proven! unknown! references! unclaimed! unclaimedBytes! likely
record     address! state! end kind section! writable reason uses! provenBy lookup captures sources bindings
           addressPoint firstCapture components flags signatures parameters requirements traits packs witnesses
           instantiation count stride element size extraInhabitants anchor shift signed clamped bounded contextSize
           ascii name text selector likely
likely     assumption! and keys of a record
use        by! from! register offset
component  offset! kind! header!
signature  parameters! requirements! keyArguments!
instantiation  words! privateWords!
reference  record! offset! width! form! role! indirect tag control slot address symbol targetKind declined
range      address! end! section! writable metadata
imported layout  from! register! slot! symbol! offset!
start      address! kind!
```

| Key | Value |
| --- | --- |
| `metadataModel`, `image` | as M writes `model` and `image`, but for `pointers` |
| `pointerModel` | `swift-metadata-pointer-v2` |
| `pointers` of `image` | as M writes them. The `encoding` is also `opcodes`, when there is no command for chained fixups and at least one with opcodes; `none` means neither. `declined` is there when one reason declines every slot: `fixupHeader`, or `fixupSegment` for the table of the segments, with chained fixups (M §4.1), and `noFixups` or `fixupOpcodes` without them (M §4.2) |
| `functions`, `words`, `data`, `refused` | functions read, all their words, those that are data, and those that are not data and that the flow refuses (§4.2). When the code is declined, `code` holds only `declined`; otherwise it holds the five numbers |
| `functionMap` | only when F refuses the image: an object with `declined`, F's code (§5.13) |
| `lookupFunctions` | functions with at least one role |
| `captures` of the document | §5.2; `proven` counts proven records. Both are 0 without captures |
| `elsewhere.code`, `elsewhere.other` | distinct reached addresses inside the code; and those outside the code, every data place and every reference place, together with those in a `__got` that no proven record covers |
| `counts.proven`, `counts.unknown` | an object from kind, or from reason, to a number, for those that occur |
| `state` | `proven` or `unknown` |
| `end` | the address after the last byte |
| `section` | `segment,section`, written as M §3 writes them |
| `writable` | true when the initial protection of the segment has the write bit and its flags do not have `0x10` (read-only once the image is loaded) |
| `register` | a number, 0 to 31; 31 is the stack pointer |
| `captures`, `sources`, `bindings` of a record | the three counts of a capture descriptor |
| `addressPoint` | of a `boxMetadata`: its start plus 16; of an initialized object of §5.10: its start plus 8 |
| `firstCapture` | of a `boxMetadata`: the word at 24 |
| `count`, `stride`, `element` | of the arrays of §5.10; `stride` and `element` only of a `staticArray` |
| `count`, `stride`, `anchor`, `shift`, `signed` | of a `jumpTable`: the entries, the `width` of one, the address and the shift of §5.12; `signed` only when true |
| `clamped` | true, of a `jumpTable` with a clamped use |
| `bounded` | true, of a `jumpTable` whose start and end are function starts, or the end of the code |
| `contextSize` | of an `asyncFunctionPointer` |
| `size`, `ascii` | of a `stringLiteral`: the bytes of the text without the zero byte, and whether all of them are below `0x80`; `ascii` only when true. The text itself is not in the document |
| `size`, `stride`, `flags`, `extraInhabitants` | of a `typeLayout`: numbers, `flags` in hexadecimal |
| `components` | of a `keyPathPattern` that has any, in order: `offset` in the record, `kind` as in §5.4, `header` in hexadecimal |
| `flags`, `signatures` | of a shape: its flags in hexadecimal; the counts of the requirement signature and, with `0x100`, of the generalization signature, in this order |
| `parameters`, `requirements` of a record | the two counts of a `genericEnvironment`; `requirements` also of a `conformanceDescriptor`, §5.9 |
| `traits`, `packs`, `witnesses`, `instantiation` | of a `conformanceDescriptor`, §5.9 |
| `name` | of a `typeName`: the typeRef of M §8, with its `declined` when the program fails |
| `text` | of a `metadataSource`: the string |
| `selector` | of a `selectorReference`: the selector |
| `form` | `relative`, `absolute`, `bind` or `scaled` |

Limits are those of M §3.1, where an item is an element of any list in the document.

**Lines.** The command can also write the document as JSON lines. Each line is one object in the form
of M §12.1: first one with `table` `image` that holds every key of the document but the five lists,
then one for each element of `records`, `references`, `unclaimed` and `importedLayouts`, in this order, with
`table` `record`, `reference`, `range` or `importedLayout` and with `image`, the UUID, when there is one. The lines hold nothing
that the document does not. Rows of the list `likely` (§7.1) come last, with `table` `likely`.

### 7.1 Likely

A call can lose more than version 11 of the static data saw: a function on its way writes its caller's frame, or replaces a
register of `x19` to `x28`, without the signs that version 11 looked for. That can be only because the distance of a store, or the way of a `BR`,
is not known, where the store stays in the function's own frame. What is lost so is given apart, under one assumption:

> **`calleeKeepsFrame`**: no function on the way of a call writes its caller's frame or replaces `x19` to `x28`, except where
> the rule of version 11 already sees it.

The assumption is not checked, and it can be false: code written by hand, a nested function that leaves `sp` where it was, and an
outlined function break it. So a `likely` is no proof. No statement outside a `likely` rests on one: the document without the keys
of the name `likely` is the document of a reader that does not know them, byte for byte. It is never evidence for another row,
in this document or in another, and a consumer that learns that the assumption does not hold withdraws every `likely` at once.

**The second flow.** With the assumption a call loses every slot when a word is refused, as before, or when it loses every slot
without the assumption and one of the functions that rule 2 of §4.3 has for the registers (the target and those that it goes on
to) stores with the stack pointer as the base and none of its words writes the stack pointer; and a register is not lost
because of what is replaced behind another branch or a conditional one. All else is as before. Only the functions are read a second
time whose flow asks for a call that loses other registers or slots then; of every other one the facts stay. The tables that
bound one another (§4.4) are those that either flow reads. The document that these facts give, by all of this contract, is
compared with the one without the assumption, by the address of the records. Only its `proven` records count.

- Where the document has an `unknown` record at the address, that record stays as it is and has one more key, `likely`: an object of
  `assumption`, `state`, `uses` when there are any that the unknown record does not have, these alone, and each other key of the proven
  record that the unknown one does not have, with its value. When both have another key than `state`, `reason` and `uses` with
  different values, there is no `likely`.
- Where the document has no record at the address, the list `likely` of the document has one: `assumption`, and the whole proven
  record. Ascending by `address`; the key is left out when there are none. Such an entry is no row and is not counted among the rows.
- A `proven` record has none, also where the other one says more. References and unclaimed ranges are those without the assumption.

`counts.likely` is the number of both together, left out when it is 0. In every other count such a record is the unknown one, or none.
When the second flow or its document meets a limit, or the document with the keys would be over one, there is no `likely` at all.

## 8. Checks

1. **Toolchain truth.** Seven owned sources are each compiled at `-Onone`, `-O` and `-Osize`, and again for
   macOS 11, for which the linker writes rebase and bind opcodes instead of chained fixups. The
   linker map and the compiler's IR of the unstripped twin say what stands at every address, its size
   and its references, without a reader. Every proven record and every reference must agree. For every
   setting the fixtures' README states, for the kinds of this model, the right, wrong and unknown
   answers, and the records that nothing reached.
2. **Two readers** give the same bytes for every fixture, every case and a table of changed copies.
3. **Cases.** Hand-made changes of a small image, and hand-made code, list the rows that this contract
   calls for: each rule of §5 broken once, joins that disagree, a slot that is overwritten, a function
   that the flow goes through, a `selfNamedTypeCell`.
4. **Symbols are not evidence**, as in M.
5. **Accounting.** `counts` agrees with the lists, proven records and unclaimed ranges together cover
   every data place exactly once, a table in the code apart, and every reached address is in a record or in `elsewhere`.
6. **Likely** (§7.1). No compiled image of the fixtures has one, so the toolchain truth says nothing about them. Each case that has one
   says whether it is right, and these are counted apart: nine wrong and one right. That shows what the assumption does
   when it is false, and not how often it is.
