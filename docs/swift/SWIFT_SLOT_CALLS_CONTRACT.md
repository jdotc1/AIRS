# Swift slot calls: reader contract

The [slot contract](SWIFT_DISPATCH_SLOTS_CONTRACT.md) says what stands in the dispatch tables of a stripped
Swift image. This contract says which instructions call through such a table: which kind of table, which
offset, and which functions can be reached. It covers arm64 and arm64e.

- Document kind `airs.swift-slot-calls`, schema 1, model `swift-slot-calls-v26`, flow `swift-slot-flow-v14`.
- Model v14 follows the stack pointer of a callee to tell whether it writes its caller's frame (§3), and adds `likely`
  under `calleeKeepsFrame` (§8.1). Model v15 adds `likely` under `brIsTailCall` (§8.1). Model v16 keeps an address of the frame without its number where paths differ (D §4.2).
  In the images of this folder it gave rows to `passing` at arm64e (8 rows) and at arm64 `-O` (5), and two
  `indicated` rows to `stacks` at arm64 `-Onone`.
- Model v17 takes two single loads of adjacent words for a pair (§3, §5.4), reads a value witness call on the result of a call
  in the words alone (§4), takes a loaded pair whatever else reads `x20` (§5.4), and states in `indicated` rows the witness and the source of the metadata, and in rows of a loaded
  pair the source of the context (§8).
  In the images of this folder, loaded pairs gained rows at arm64 and at arm64e, optimized only; the reading in the
  words gained one, at arm64 `-Osize`; `role` and `metadataFrom` of `indicated` rows are seen at arm64 only.
- Model v18 reads a call behind a place where paths meet once for each way into it (§5.5), and adds `likely` under
  `calleeKeepsSpills` (§8.1). The flow is that of v17. A row that §5.5 proves has no `likely` any more; every other
  statement of v17 stays.
- Model v19 goes back behind a way that is not proven by itself (§5.5, *ways behind a way*), and adds `likely` under
  `storesKeepSpills` (§8.1). The flow is that of v18. A row that §5.5 proves has no `likely` any more; every other statement of v18 stays.
- Model v20 finds an async return behind a conditional branch (§3), and takes the sum of an `ADRP` and an `ADD` for an address only where the page
  reaches the `ADD` (§3, *closed inside*).
  So fewer functions have another entry. The flow is that of v19.
- Model v21 keeps a word of a value witness table where two paths loaded it at two places (§3, *Joined loads*), for calls that §5.5 does not prove.
  **A change of form:** an element of `loads` can have `also`. A row that v20 states keeps its `ways`, its `convention` and its `role`.
- Model v22 adds `likely` under `contextKeepsTables` (§8.1), for calls in the later parts of async functions. The flow is that of v21, and every other statement of v21 stays.
- Model v23 finds an async return behind a place where paths meet (§3, *stretches*), and takes fewer words of the data for an address inside a function
  (§3, *Words that lead behind a start*). So fewer functions have another entry, and §5.5 reads more of them. The flow is that of v21. A row that v22 proves stays proven, with the same table, offset and targets;
  one whose `v` is joined can gain `ways`, and then has no `also`. A joined row that had a `convention` as it stood keeps it where v22 said `waysDiffer`.
- Model v25 corrects wrong `function` rows of v17 to v24. In memory where a function keeps its own values from one of its parts to
  the next, unrelated words stand side by side, so a loaded pair counts there only when `x20` is set for this call (§5.4). Other loaded
  pairs say with `contextAlsoRead` that it is not. Compared with the compiler this takes 89 of 1,069 right loaded pairs
  in an application and 188 of 736 in a set of packages, 87 of 93 in their async functions.
- Model v24 (flow `swift-slot-flow-v14`) takes the page of an `ADRP` everywhere only to the `ADD`s that it reaches (§3, *Where a page goes*), so more functions are internal (§5.2); knows `swift_getOpaqueTypeMetadata` and `…2` as functions that give metadata (§3);
  and has the row `notSlot` with the reason `accessorResume` for the call that ends an access through the coroutine accessor of another image (§3, §4).
- Model v26 says how every authenticated call is signed: the key `signed` and `counts.signed` (§8.2). The flow is that of v25. And a function that only
  itself or a circle of such functions calls is no longer internal (§5.2, condition 6): what such a circle passes is open.
- It builds on the slot contract, called S here, on
  [SWIFT_STATIC_DATA_CONTRACT.md](SWIFT_STATIC_DATA_CONTRACT.md), called D, and through them on
  [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M, and
  [SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F. The image, its refusals, limits,
  pointers and the form of a document are those of M. Functions, data words and import stubs are those of
  D §3. Pointers, those of the stubs included, are read as S reads them. An image that M, F, S or D refuses is refused here with the same code.
- Two readers implement it without sharing code. For any input, both must give the same document bytes
  or the same refusal code, unless one of them refuses with `workLimit` (M §3.1).

A *site* is an indirect branch: one of the words below that is in a function and is not data. `RET`, `RETAA`
and `RETAB` are no sites. A *term* is what the flow of §3 knows about a register.

| Word | `form` | Word | `form` |
| --- | --- | --- | --- |
| `BLR` | `blr` | `BR` | `br` |
| `BLRAA`, `BLRAB`, `BLRAAZ`, `BLRABZ` | `blraa`, `blrab`, `blraaz`, `blrabz` | `BRAA`, `BRAB`, `BRAAZ`, `BRABZ` | `braa`, `brab`, `braaz`, `brabz` |

## 1. What a row means

1. Every site has exactly one row. Its `state` is `proven`, `convention`, `function`, `indicated`, `notSlot`, `jumpTable` or `unknown`.
2. `proven` says: the target of this branch was loaded from a table of this `table` kind at `offset`. It does
   not say that the site is reached, or that a listed target is ever called.
3. `base` says that the object or type at the site is that type, or with `exact` false a type that descends
   from it.
4. `closed` true says: `targets` holds every function that this site can reach, as long as the program
   changes no table, no isa and no signed pointer at run time. `closed` false says that `targets`, empty or
   not, can be incomplete. `closed` admits calls inside the image only. A row with `symbols` has members outside it: it
   has no `closed` and says `complete` true, which claims that every pointer that reaches the call is one of `targets`
   or `symbols`. No other list without `closed` true is complete.
5. `indicated` says that the call has the form that the compiler gives to a call through this kind of table, and that code of another origin could have it too. It is no proof, has no
   targets, and counts apart from `proven` everywhere.
6. `function` says that the call goes through a function value and no table (§5.4): how the call is made, which functions it can reach, or both. It counts apart from `proven`.
   A closed set of such a row never lacks a function that the site can reach, but it may hold one that no path really passes. Nobody may infer a signature from one member.
7. A wrong answer is worse than none. What is not certain is `unknown`, or open, with a reason. A `likely` beside it (§8.1)
   is no answer: it says what one assumption would give.
8. `signed` (§8.2) says with which key and modifier the branch checks the pointer that it takes, as far as the words
   of the function say it. It stands beside every `state` and proves none: it says nothing of the target, and no type is
   inferred from its constant.

## 2. Instructions

The words and their effects are those of D §3, with these added, which D's table refuses. `d`, `n`, `m` are
register numbers; the word is the base value with `n` × 32, `m` or `n` × 65536, and `d` added. From `swift-static-data-v9` D reads the
`BLR`, `BR` and `RET` forms among them itself (D §4.2), with the same effect as here.

| Words | Base value |
| --- | --- |
| `PACIA`, `PACIB`, `PACDA`, `PACDB` `Xd, Xn` | `0xDAC10000`, `0400`, `0800`, `0C00` |
| `AUTIA`, `AUTIB`, `AUTDA`, `AUTDB` `Xd, Xn` | `0xDAC11000`, `1400`, `1800`, `1C00` |
| the `Z` forms of these eight `Xd` | the same plus `0x23E0` |
| `XPACI`, `XPACD` `Xd` | `0xDAC143E0`, `0xDAC147E0` |
| `BLRAA`, `BLRAB` `Xn, Xm` | `0xD73F0800`, `0xD73F0C00` |
| `BRAA`, `BRAB` `Xn, Xm` | `0xD71F0800`, `0xD71F0C00` |
| `BLRAAZ`, `BLRABZ` `Xn` | `0xD63F081F`, `0xD63F0C1F` |
| `BRAAZ`, `BRABZ` `Xn` | `0xD61F081F`, `0xD61F0C1F` |
| `RETAA`, `RETAB` | `0xD65F0BFF`, `0xD65F0FFF` |

Each `PAC`, `AUT` and `XPAC` word writes `Xd` only. A `BLR` form is a call, a `BR` form ends its block as
`BR` does, `RETAA` and `RETAB` are returns. This larger table is the one meant wherever D §4 speaks of its table:
in the flow, for the short functions and for the words of a callee (D §4.3), and for the ends of blocks (D §4.4). `AUTIA` and the other words without `Z` and the `BLRA` and
`BRA` forms take the modifier from the register named; register 31 there is the stack pointer.

## 3. Flow (`swift-slot-flow-v14`)

The blocks, their order, the meet, the stack slots, `low`, stores and calls are those of D §4.2 to §4.4, with
two differences. One is stated under *Addresses that move*. The other: a block that nothing reaches starts with nothing known and then passes its state on like any
other, also to a block that had one. The lowest block without a state is taken when none is pending.
The terms replace D's values. `page`, `address` and `stack` are D's. Two terms are equal when they are of the
same kind with equal parts, the addresses of their loads included.

**Other entries.** The flow knows only the direct branches of a function. A function can be entered in another
way, at any word, when one of these holds:

- it has a `BR` form that is neither a table jump, nor an open switch, nor a tail call: it can be a jump through a table that nothing proves;
- a `B` or conditional branch of another function, or a `BL` of any function, its own included, leads into it, but not to its start;
- the target of a `BLR` or `BR` form of any function, its own included, has the term `address(a)`, or `code` of it, with `a` in it, but not its start;
- the unwind data names a handler table for it, whose landing pads the unwinder enters. These are the functions
  that hold a function offset of the handler index of the first `__TEXT,__unwind_info`: the entries of 8 bytes,
  a function offset u32 from `imageBase` first, from the third word of the first entry of the first-level index to that
  of its last entry. The index has its offset u32 at 20 and its count u32 at 24, and entries of 12 bytes. When the image has a
  `__gcc_except_tab` section with a size in any segment and this index cannot be read, it is every function. It cannot be read
  when there is no such section, the version u32 at 0 is not 1, the count is 0, the two offsets descend or are
  not a multiple of 8 apart, or a part is outside the section or not mapped.

Every site of such a function is `unknown`, `otherEntry`, whatever its term: a switch can join its cases in a
block that the flow reaches from one of them only.

**Table jumps.** A plain `BR` is a *table jump* when a proven `jumpTable` record of D has it in `provenBy`. D's document of the same image,
with D's own instruction table, decides that. Every address that a `case` of the record leads to begins a block, and the
state at the `BR` passes to each of them, in ascending order, as to the target of a conditional branch. `otherEntry` comes first: a table jump of a function with another entry is `unknown`, `otherEntry`.

**Open switches.** A switch over all cases of an enumeration checks no index, so the image states where its table starts and not where it ends. A plain `BR` that is no table jump is an *open switch* when

- points 1 to 4 of D §4.6 hold for it, judged with the blocks and states of D's own flow, as in D's document, with the table `t`, the anchor, the width `w`, the shift and the sign that they give, and `t` is a multiple of `w` in a data place of `__TEXT`;
- the first entry leads to a multiple of 4 in the function that is not a data word. The *possible entries* are those from `t` up to the first of: the lowest address above `t` at which a record of D's document starts, proven or unknown; the end of the data
  place. More than 4096 of them make it no open switch. The *possible cases* are the addresses that the possible entries lead to, as D §5.12 says, that are such words; what the other entries lead to is left out;
- with the edges from every table jump and open switch of the function to its cases, a path of the blocks leads from the start of the function to each of its blocks. This is judged once, with all
  the open switches that the other points give; when it fails, the function has none.

Its possible cases begin blocks and take the state as those of a table jump do. The real cases are among them, since no other object starts inside the table. Its row is `unknown`, `tableExtent`.
Each possible entry is one unit of work (M §3.1).

**Tail calls.** Any other `BR` form is a *tail call*, a jump that leaves the function, in six cases:

- its term is `import`, or `address(a)` with `a` outside the function, the stack pointer holds at the `BR` what it held at the
  start, and no path of the function leads to the `BR` from one of its own `BL` and `BLR` words on which no other word writes `x30` (D §4.4,
  the return address, with its paths): else the callee comes back behind that call;
- its term is `load` or `code` of a `load`, or it is a *pointer jump*, its function is *closed inside*, the stack pointer
  holds at the `BR` what it held at the start, and the base of that load holds no frame address (below);
- it is a **witness jump** (below);
- it is an **async return** (below);
- it is a **direct async call** (below);
- none of these, and it is a **jump with a whole target** (below).

A pointer jump takes a pointer that was loaded as a whole. It is looked for backwards from the `BR` in its block, with the last write of D §4.6,
beginning with the target register: a 64-bit register move leads on to its source; a `PAC`, `AUT` or `XPAC` word leads on to the last write of
the same register before it; a load of 8-byte general registers, one or two, in any form with a base register that is
neither `x29` nor the stack pointer and holds no frame address, ends the search and makes it a pointer jump, unless the register is the base that a pre- or
post-indexed form writes back. Everything else, and the start of the block, ends it without one.

**The check of the return address.** In an arm64e image the compiler puts the four words `D50323FF CA1E07D0 B6F00050 D4388E20` (`AUTIBSP`, `EOR X16, X30, X30, LSL #1`, `TBZ X16, #62` over the next word, `BRK #0xC471`) before the word that leaves a function. Every rule of this contract that looks backwards from a `BR` form in its block, or that
asks for no branch, call or return before it, passes over these four words, wherever they stand on that way, as if the block of the first of them went on behind them, when no other branch of the function, no `case` of a table jump or an open switch and no other entry leads to one of them or to the word behind them. They count for no number of words. A search for a write of `X16` ends there without a result. In any other image, and when one of the words differs, nothing is passed over.

A witness jump is a `BR` form whose term is `load(load(m, -8), o)` with the `o` of a function witness (S §5), in a function that has *released its frame* there: the function stores `x29` and `x30` nowhere, or it loads both again in the 16 words before the `BR`, in one word, with no branch, call or return between.
All of §5.3 (a) to (c) must hold for its own row, with an `origin` other than `passed`, which rests on what other functions do. In this check, which is that of the whole row, the checks of §4 and the reasons of §3 included, an argument that has the origin `passed` alone has none. The function has another entry (D §4) if one such `BR` of it fails this; otherwise these jumps give it none. A `BR` that is a tail call by one of the other cases needs none of this and is no witness jump. A store of `x29` or of `x30` alone counts as one of both. The shape alone proves nothing: a computed jump in a function written by hand can look the same.

**Async returns.** A function **is async** when F gives it an `asyncRecord`, or its address is an element of `asyncEntries`,
`asyncReturns` or `asyncContinuations`, or one of its words is `0xB24403BD`
(`ORR X29, X29, #0x1000000000000000`).

A `BR` form whose term is no `import` and no `address` is an **async return** when all of this holds (its row
comes before the lines of §4, whatever the term is):

1. The function is async, and it stores `x29` and `x30` nowhere, or in each stretch one of the last 16 words in front of the `BR` loads both again, with no branch (a conditional one is one here), call or return
   between it and the `BR`.
2. **The load.** Looking backwards from the branch in each of its *stretches*, beginning with the target register
   and led on by 64-bit register moves and `PAC`, `AUT` and `XPAC` words as for a pointer jump, the search ends at
   `LDR Xt, [Xb, #8]` (64-bit, unsigned offset) or `LDR Xt, [Xb, #8]!` (64-bit, pre-indexed), or at the same load
   as one half of a pair: `LDP Xt, Xo, [Xb, #8]` or `LDP Xo, Xt, [Xb]` (64-bit, signed offset), with `Xo` neither
   `Xt` nor `Xb`; a pair counts as the unsigned offset form in 3. `Xb` is neither `x29` nor `SP`.
3. **The context.** One of these, with no call between the first word that it names and the branch:
   a. `Xb` is `x22`, the form is the unsigned offset, and no word after the load writes `x22`;
   b. `Xb` is not `x22`, its last write before the load in the stretch is `MOV Xb, X22`, and no word from that move
      to the branch writes `x22`;
   c. `Xb` is not `x22`, the form is the unsigned offset, one word after the load is `MOV X22, Xb`, no word
      between the load and that move writes `Xb`, and no word after the move writes `x22`.
4. In an arm64 image the form is `br`. In an arm64e image it is `braa`, and the last write of its modifier
   register in the stretch is `MOVK Xm, #0xD707, LSL #48`.

The **stretches** are the ways back from the branch. An *edge* goes to the first word of a block from a direct branch, a conditional branch, a fall-through, or a case of a table jump or of an open switch.
A stretch is at first the instruction block of the branch, and it goes back into each block that has an edge to its first word; there is one stretch for each such block, and two edges from one block are one way.
It goes back only while, with the words that it has, 2 has not found its load, or none of a, b and c of 3 holds and one of them could with more words, or 1 or 4 has not found its word. A stretch that meets 1 to 4 goes no further. It goes back from a first word only when the pointers of the image were all read and nothing
states the address of that word, as *closed inside* below asks of an address. 1 to 4 hold for every stretch, each by itself: the registers, the moves and the form of the load can be others in each. There is no async return when a stretch would go back from the start of the function or from a first word to which no edge comes, would hold a block twice or
more than 12 blocks, that of the branch included, or when there would be more than 16 stretches. Whoever comes to the branch then ran one of the stretches, every word of it in order. The check of the
stack that compilers write between the load and the jump ends in a conditional branch, and a part that can end in two ways often shares its last words. In 2 and 3 a conditional branch is no call and writes no register.

Row: `state` `notSlot`, `reason` `asyncReturn`, `tailCall` true, and `loads` as for any row, also when the context is a `word`. The jump gives its function no other entry.
The other causes of another entry stay, and `otherEntry` comes first.

**Direct async calls.** A `BR` form is a direct async call when its term is `code(address(r))`, F or D proves an async function pointer
record at `r` whose function is a function of this image, and the function has released its frame there. (A
32-bit load at offset 0 of an `address(r)` gives `half(address(r))`, as at offset 0 of any term.) On arm64e the
form is `br`.

Row (before the lines of §4): `state` `notSlot`, `reason` `constantTarget`, `target` the function of the record,
`record` `async`, `tailCall` true. No other entry from it.

**Jumps with a whole target.** A `BR` form that no other case accepts is a tail call when (1), (2) and (3) hold. Its row is as
that of any tail call, and the jump gives its function no other entry.

(1) The target was taken whole. Either
- its term is `arg(r)`, `stackArg(d)`, `returned(p, i)`, or `load(...)` whose base holds no frame address; or `word(p, i)` of a load whose base holds no
  frame address; or `code(t)` with `t` one of these (the record that a caller or a load gives, as `code(load)`); or
- nothing is known of it, and on every path back from the `BR` over direct branches, fall-through and the cases of table
  jumps and open switches the register is last set by an 8-byte load of a general register whose base holds no frame
  address, without writeback into it; by a `BL` or `BLR`, for `x0` and `x1`; or by nothing, for `x0`-`x8`, `x20` and `x22`
  at the start of the function. 64-bit register moves and `PAC`, `AUT` and `XPAC` words are followed. Any other writer
  fails it, a refused or data word too, and so does a path that ends in a word that nothing leads to.

A load that the flow takes from a callee it goes through (D §4.3) is none of these loads, as a term and as `code` of it, whatever its base:
the callee can load from the frame of its caller. When nothing is known of the target, a `BL` to such a callee sets neither `x0` nor `x1`, and the
path fails there, as the words of the callee say what they set. The same holds for the load of the second case of the list above
(a loaded term, closed inside).

**A base that holds a frame address.** `SP` does, and `x29` does at the start. Over the direct branches, fall-through,
table jumps and open switches of the function, from its start and from every word that nothing leads to, a register can
hold one after a word that writes it when the word is an `ADD` or `SUB` (immediate or extended register) of `SP`; or is
no load, store or call and has such a register, not 31, in one of the fields at bits 5, 10 and 16; or is a load of the frame
word, named by its base (`SP` or `x29`) and offset, that some path last stored such a register to. Any other write ends it, and so does a `BL` or `BLR` for
`x0`-`x17` and `x30`. Writeback keeps it. A base can be any register, so this is asked of the base, not of its number.

A word of the frame whose slot the flow does not know can be a sum that was spilled, so (1) takes none.

(2) No address inside the function can be such a value: the function is closed inside (below), and no signed 32-bit word
outside the code and the pointer slots *leads behind its start*, counted from its own address or, when it is a word of no proven record, from `imageBase`.

*Words that lead behind a start.* The words are those of condition 3 of §5.2, but in a section named `__swift5_typeref` only those at a multiple of 4 that are not inside a name. A word leads behind the start of a function when the sum is an address in the function, is not its start, and is a multiple of 4:
an instruction stands nowhere else, and (2) speaks of a target that is the sum itself. *Names* are read in such a section from its first byte on. Zeros are passed over. At any other byte a name begins: a byte from `0x01` to `0x17` has 4 more bytes behind it, whatever they are (a symbolic reference), a byte from `0x21` to `0x7E`
and `0xFF` stand alone, and a zero ends the name and belongs to it. Where another byte stands in such a place, or the section ends before the zero, what began there is no name, and the next one is looked for behind the next zero that follows its beginning. A word is inside a name when all its four bytes belong to one. The compiler writes other small records in this section, too, and their words count.

(3) It leaves as a tail call does. The stack pointer holds what it held at the start. For `x29`, `x30` and each of
`x19`-`x28` that a word of the function stores with `SP` or `x29` as base, on every path back from the `BR` the last word
that writes the register is a load with such a base, or there is none. For `x30` a `BL` or `BLR` on such a path, with no
load of `x30` behind it, fails. Passed over: `PACIASP`, `PACIBSP`, `AUTIASP`, `AUTIBSP` and `XPACLRI` for `x30`, an
`AND x29, x29, #imm` for `x29`. In a function that is async (below) `x22` is the context and is not looked at.

The paths of (1) and (3) take only the branches that are seen. That is sound because every such `BR` of the function
must pass: on any run, the first way behind the start by one of them has a target that was judged on a path the run
really took. A `BR` that fails gives the function another entry.

A function is closed inside when nothing in the image states an address in it other than its start: no pointer slot resolves to one, no use of D §4.5
names one, no `ADR` gives one, and no `ADRP` gives one together with a 64-bit `ADD` of an unshifted immediate that its page reaches. What is left out is a word, never an address: the `ADR`, or the `ADD` behind an `ADRP`, in the block of the
`BR` of a table jump or an open switch of the function, that forms
- the anchor, when the `ADD` of the jump writes that register (its `Xd` is the anchor's register), or when the word is
  an `ADR` whose value is its own address, or
- the table, when the load of the table writes that register,
and no word between the two reads it. A word between reads it when one of its 5-bit fields at bits 0, 5, 10 and 16 holds
the number; a refused or data word, a call, a branch, a leader and an atomic (a word that loads and stores at once, such as `CASP`,
which stores registers that no field names) read every register. A word that is left out states
nothing: no address and no use of D §4.5, and where it forms a table, the load names no table either. Every other
statement of an address counts. An `ADR` of itself is what clang and swiftc write for arm64e (`adr x17, .`, then
`add x16, x17, x16`): no label of the source stands at that word, and every other statement of that address still counts.
Nor is a function closed inside when a return address of it becomes a value, as D §4.4 says: a `BL` of it goes to a function that hands out its
return address, or a word of it reads `x30` behind one of its own calls. This is asked only of a function with a `BR` form.
Nor is it when a word of its own gives its start as a value: an `ADR`, an `ADRP` with an `ADD`, or a
use of D §4.5 of the start or of a pointer slot that resolves to it, a word that is left out as above excepted. The words of
a callee that the flow goes through (D §4.3), by a call or a branch, count here like the function's own, as in D §4.4: such a callee can hand the start back. A `B` or
`BL` gives no value, and the words of functions that the flow does not go through do not count here: every function pointer states a start. What is not seen is an
address that such another function computes inside this one, one that is kept with a constant added, or one that the function
makes by adding an offset to its own start when both came from outside (`s->code + off`).
No function is closed inside, and none has a receiver (§5) or is a value witness (§5.1), when the `pointers` of the image in D's document (D §7) have `declined`, or any fixup chain of it has a format or a start that M §4.1 declines.
Every rule reads pointers, and F, as S does: M and F with version 2 (M §4.2), so in an image without chained fixups those of its opcodes. Every declaration, method, override and async
record of F in this contract is that of F read so, not that of F's own document or of the F that D reads (D §5.13). A computed jump goes to such an address or to the sum of an address and a number, and a sum is not loaded as a pointer.

**Where a page goes.** From the word behind an `ADRP`, along every direct branch, taken or not, every fall-through and the cases of table jumps and open switches, a register
*holds the page*: the one that the `ADRP` writes, and each to which a 64-bit register move copies it from one that holds it, until a word writes that register. A `BL` or `BLR` writes `x30` alone here:
a callee can leave any other register as it was, and outlined functions do.
The page reaches an `ADD` whose source register holds it there. The page is *lost sight of* when

- a register that holds it is read by any other word than such an `ADD`, a 64-bit register move, or a load or store that has it only as its base, with a constant offset and without writeback
  (a word also reads a register of which it keeps bits, as `MOVK` and `BFM` do; the PAC and AUT hints and `XPACLRI` read those of `x16`, `x17` and `x30` that they work on;
  an atomic, an exclusive or an ordered load or store without an offset has the offset 0; a prefetch is no load, and a word of the system group reads its register);
- `x0`-`x8`, `x20` or `x22` holds it at a `BL` or `BLR`, or one of these or `x19`-`x29` at a `RET` or where the path leaves the function;
- any register holds it at a `BR` form that is neither a table jump nor an open switch: its targets can be words of this function, as those of a computed `goto` are;
- a path from its `ADRP` comes to a `BL` or `BLR` while a register holds it, in a function for which the unwind data names a handler table: the unwinder enters a landing pad with `x19`-`x28` as they were;
- any other register than these holds it at a `BL`, `x30` left out, which the `BL` writes, or where the path leaves the function by a direct branch or a fall-through, `x30` included, and the code that follows there *takes the register as it is*: an outlined function can finish the address;
- or the path comes to a refused or a data word while a register holds it.

Code *takes a register as it is* when a path from its first word comes to a word that reads the register before one writes it. The paths are the direct branches, taken or not, the fall-throughs and the cases of table jumps and open switches, through functions too:
at a `BL` both the word it leads to and the next word follow, and at a `BLR` the next word. They end at a word that writes the register, a `RET`, any other `BR` form, a trap, a data word, and outside the code words. A store of general registers into the frame (D §4.4)
does not read the registers that it stores: that is how a callee saves them. A refused word reads every register.

An `ADD` is here a 64-bit one of an immediate without a shift; any other word that reads the page loses sight of it. A page that is lost sight of reaches every such `ADD` of its function, in any order, as if each could have it as its source. The same holds wherever this contract asks for an `ADRP` with an `ADD` of one function.
The sums are those of one function: an address whose `ADD` is in another function than its `ADRP` is not seen. Where the code takes the register as it is, the function's own `ADD`s stand in for it, which is no proof.
A store of general registers into the frame counts as a save and not as a read, so a callee that stores the register into an object of its frame and hands that object's address to a function that loads it is not seen to take it.

| Term | Meaning |
| --- | --- |
| `arg(r)` | what `r` held at the entry of the function; `r` is `x0`–`x7`, `x20` or `x22` |
| `stackArg(d)` | what the eight bytes at `d` above the stack pointer held at the entry of the function, where the caller leaves the arguments that no register holds; `d` is a multiple of 8 from 0 to 504 |
| `load(t, o, p)` | the eight bytes at `t` + `o`, loaded at `p`; `o` is a signed constant |
| `plus(t, o)` | `t` + `o` |
| `blend(t, k)` | `t` with `k` in its high 16 bits |
| `word(p, i)` | what the load at `p` gave its register number `i` (0 or 1, in the order of the word), when no other rule says anything of it |
| `returned(p, i)` | what the `BL` at `p` left in `x`i, `i` 0 or 1 |
| `either(f, n, a, b)` | `a` when condition `n` holds for the flags of the word at `f`, else `b` |
| `import(s)` | the pointer to the imported symbol `s` |
| `resume(s)` | the function that ends the access which the coroutine accessor `s` began |
| `mask` | the eight bytes that `_swift_isaMask` holds |
| `isa(t, p)` | `load(t, 0, p)` with `mask` applied |
| `zero` | the number 0 |
| `half(t)`, `offset(t)` | the four bytes at `t`, unsigned, and sign-extended |
| `code(t)` | `t` plus `offset(t)`: where the relative word at `t` leads |
| `metadata(T)`, `object(T)` | metadata of the type `T`; a new instance of exactly the class `T` |
| `witness` | a witness table that the runtime returned |

A function starts with `arg(r)` in `x0`–`x7`, `x20` and `x22`, and `stack(0)` in the stack pointer. Each kind of
term, D's three included, is one step and holds at most one other term: a term of more than 8 steps is nothing known.

**Loaded words.** A load at `p` of one or two 8-byte general registers, in any form, gives a register of which the table below says nothing known the term `word(p, i)`. This holds for a load of a slot that has no term and for a load whose base is nothing known, too; `XZR` gets none, nor does a register that the word
names twice or writes back as its base. Before the word gives its terms, every register and every slot whose term is built on a `word(p, 0)` or `word(p, 1)` of the same `p`, at any depth or as the modifier of a mark, becomes nothing known: an older result of the same word is another value.
A constant other than `zero` is no term: a load of a slot that holds one, and a load whose base is one, give `word(p, i)`. The size of a type rounded up for a stack block (§5.3, `stackSize`) is no term either, and serves only as such a size, also after it was kept in a slot, and in a modifier: a load whose base it is gives `word(p, i)`, a sum of it and a number is nothing known, and a branch to it is `untracked` as one to nothing known, without `loads`.
A load word is **once** when it lies on no cycle of the graph of the function whose flow is walked, whose edges are those of the flow: its direct branches, its table jumps and its open switches. A load that the flow takes from a callee that it walks through (D §4.3) is never once.
A `word` is no address and no argument: D's rules and §5.1 and §5.2 say nothing about it, and what is passed as a `word`, or as a term built on one, is nothing known. An atomic word that both reads and writes memory, a swap, a compare and swap or a read-modify-write, gives none; `LDXR`, `LDAR` and `LDAPR` are loads. A site whose `v` is a `word`, or whose `t` in §4 is one, is `untracked` as one with nothing known, and has no `loads`.

**Pairs of loads.** The load at `p` and the load at `q` are a *pair of loads* when all of this holds:

- each is a 64-bit `LDR` with an unsigned offset or an `LDUR`, both with one base register that is neither `SP` nor `x29`,
  at offsets that differ by 8, and the first does not write that register;
- `q` is the next word, or the one behind the next when that one is a `CBZ` or `CBNZ`;
- nothing leads to `q`, or to the word between, but the word before it: neither is the target of a direct branch, a case
  of a table jump or a way into the function.

Before the load at `p` gives its term, every register and slot whose term is built on a `load(…, q)` or a `word(q, …)`
becomes nothing known: what an earlier turn of a loop read at `q` is not the word beside what `p` reads now.

**Joined loads.** Where paths meet, two terms that are not equal are *joined* when they are equal but for the addresses `p` and `q`, and both are

- `load(metadata(T), −8, p)`, or
- `load(load(metadata(T), −8, q), o, p)`.

Here `metadata(T)` is the same term on both sides, with one `T`, with one symbol, or of no type (the callee table below), and a load stands for one that is itself joined, too. The joined term has at each of its loads the addresses of both sides, each once; when a load would have more than 8 it is nothing known.
It says of every path what the term of that path says: that the word was loaded at `o` out of the value witness table of a `T`, or is that table. It does not say that the paths bring one value, for a generic `T`, and metadata of no type, can be another type on each.
Joined terms are equal when they are equal with all their addresses, like every term. Marks are kept as at any meet, and a mark is the same only when its modifier is equal, addresses included.
No other terms are joined, also none that is built on one of these, as `plus(t, a)`, and none whose innermost term is another than `metadata`, as imported metadata.

A *joined* term is one with a load that has several addresses, at any depth. Each rule of this contract and of D takes it for nothing known, with these exceptions alone:

- a register move, a store to the frame and a load from it carry it;
- a 64-bit load at `o` with a joined `load(metadata(T), −8, q)` as its base gives `load(load(metadata(T), −8, q), o, p)`, and no other word gives a term that is computed from a joined one, also not as the modifier of a mark;
- whether a term is built on the load at `p` asks whether `p` is one of its addresses;
- a site whose `v` is joined is worked out by §4 to §8 as with one address, and of §5.3 (c) looks at `m` and the sources as for any row, where `m` is never joined, and (d) lists the reloads as for any row; but no slot that holds a joined term is a spilled table of §8.1;
- a branch whose `v` is joined is a call or a jump through a table as with one address, under the same conditions, so where these hold it gives the function no other entry.

So what a word gives for more addresses is never more than what it gives for fewer, and nothing that joining adds hangs on the order in which the blocks are walked.

**Results of calls.** The `BL` at `p` is a word of the function whose flow is walked, never a word of a walk through a
callee (D §4.3). Its target is the start of a function `h` of F that the flow does not walk through, or a stub of
`__Block_copy`. `x0` holds `returned(p, 0)` when no line of the callee table of §3 gives it a term. `x1` holds
`returned(p, 1)` when the target is a function of F. A stub gives `returned(p, 0)` only. Before this `BL` gives
its terms, every register and slot whose term is built on a `returned` of the same `p`, at any depth or as the
modifier of a mark, becomes nothing known.

**Selects.** A 64-bit `CSEL Xd, Xn, Xm, cond`. `f` is the last word before it in its instruction block that
writes the flags, with no call between; without one there is no term. Of the system words every `MSR`, and `MRS` of `RNDR` and
`RNDRRS`, count as such a word, and so does `FJCVTZS`. An arm with a mark, or built on a term that has one, gives no term. `n` is `cond`. `a` and `b` are the terms of
`Xn` and `Xm` (the zero register holds `zero`), each of the kind `arg`, `address`, `zero`, `load`, `stack`,
`returned` or `either`; with another, nothing known. When `a` and `b` are equal the result is `a`. An `either`
holds at most one level of `either` inside it (at most 4 leaves). Two are equal when all parts are equal. When
the flow passes the word at `f`, every term built on an `either` of `f` becomes nothing known. A meet adds no
union.

**Loads out of a result.** A load out of a term that is a `returned` or an `either`, or is built on one, gives
`word(p, i)` as if nothing were known of its base: what a function returned is an object like any other, and §5.3
follows what is loaded out of it. The one exception is the load at offset 16 out of `returned(p, 0)`, `p` a `BL` to
a stub of `__Block_copy`, which gives the `load` that `block` (§5.4) asks for.

**Two-register loads.** Before a load of two 8-byte general registers at `p` gives its terms, every register and
slot whose term is built on a `load(…, p)` or a `word(p, …)` becomes nothing known.

**Elsewhere.** A site whose `v`, or whose `t` in §4, is a `returned` or an `either`, and that no rule below
proves, is reported as one with nothing known (`untracked`, no `loads`). §5.3 treats both as nothing known. In
§5.2 they give only what §3.5 says.

**Marks.** An `AUT` word leaves the term of `Xd` and puts a mark beside it: the key (`IA`, `IB`, `DA`, `DB`) and the
term of the modifier without its own mark, which is `zero` for the `Z` forms;
a modifier that is nothing known leaves a mark that fits no rule. A mark is no part of a term. No rule looks at it
except those that name it, and terms with different marks are equal. A term keeps the marks of the terms that it is built on. A later `AUT` replaces the mark; a `PAC` or
`XPAC` word, and every other word that gives a term, drops it. A register move, a store to the frame and a load from it keep it.
The result of `code(t)` keeps the marks of the operand that holds `t`, and that of `isa(t, p)` those inside the loaded word's term.
A meet keeps a mark, at any step of a term, only when both sides have the same one. The loads of a modifier are not among the `loads` of a row.

As in D §4.2 everything written becomes unknown and then the results are taken from the state before.

| Instruction | Result |
| --- | --- |
| `ADRP`, `ADR`, register move, stack loads and stores | as D |
| 64-bit `ADD`/`SUB` of an immediate | of `page`, `address`, `stack` as D; of `plus(t, a)`: `plus(t, a ± k)`; of any other term `t`: `plus(t, ± k)`, and `t` when `k` is 0 |
| load of one or two 8-byte general registers with a constant offset | per register, at `b` = the base term and offset `a`, a `page(v)` counting as `address(v)`: of `address(v)` with `v` + `a` a pointer slot that binds the symbol `s`: `import(s)`; of `import(_swift_isaMask)` at 0: `mask`; of `address(v)` with `v` in a proven `protocolWitness` table of S that starts at `w`: `load(address(w), v − w + a, p)`; of `plus(t, c)`: `load(t, c + a, p)`; of any other term: `load(b, a, p)`. A literal load and every other load of an `address` give nothing |
| pre- or post-indexed forms | the base register as for `ADD` |
| `LDRSW` or `LDURSW` with a constant offset, at offset 0 of `t` | `offset(t)`; the other loads that extend the sign, `LDPSW`, `LDTRSW` and `LDAPURSW`, give nothing |
| any other load of 32-bit general registers with a constant offset, `LDUR`, `LDAR` and `LDP` included, at offset 0 of `t` | the first register gets `half(t)` |
| `SXTW Xd, Wn` | `offset(t)` of `half(t)` |
| `ADD Xd, Xn, Xm, LSL #0` | `code(t)` of `offset(t)` and `t`, in either order |
| `ADD Xd, Xn, Wm, SXTW` without shift | `code(t)` when `Xn` holds `t` and `Xm` holds `half(t)` |
| `AND Xd, Xn, Xm, LSL #0` | `isa(t, p)` of `load(t, 0, p)` and `mask`, in either order |
| `MOVZ Xd, #0` without a shift, 64-bit move from `XZR` | `zero` |
| `MOVK Xd, #k, LSL #48` | `blend(t, k)` of `Xd`'s term `t` |
| `PAC`, `AUT` and `XPAC` words | the term of `Xd` |

**Calls.** D §4.3 holds, with every `BLR` form a call, and for `x21` and `x22` this: when the flow goes through the callee, both hold what the walk left, unless the callee restores them (below). After any other call `x21` becomes unknown when it held `zero` or `constant` before the call, else it keeps
its term; `x22` keeps its term, but in a function that F gives an `asyncRecord`, or whose address is an element of `asyncEntries`, `asyncReturns` or `asyncContinuations`, it becomes unknown. Both are callee-saved: a callee writes `x21` only as the error register, in which a
caller passes null to a callee that can throw, and only async functions, which are entered by a jump, change `x22`. When a word of the callee is refused, D §4.3 holds for both as well.

**Registers that a walked callee restores.** After the flow went through a function `h` of D §4.3, 1, at any depth
of nesting, each register `r` of `x19` to `x29` that `h` *restores* holds what it held before the call, with what it
came through (the facts behind `kept` and `metadataFrom`), or nothing known if it held nothing. This comes after
everything that the walk makes unknown. A term that is built, at any depth or as the modifier of a mark, on a load
word of a function that this walk went through, those of the walks inside it included, is not given back, nor is one
built on an `either` whose flags word is a word of such a function: `r` then holds what the walk left. (The walk runs
that word again, so the old term would equal a new value.) No load is run again, and no frame slot is given back.

Whether `h` restores `r` is read from its words, taken in order, whatever the flow knows about `SP`. `e` and every
other *distance* count from the `SP` that the function has at its entry. A word writes `r` when it writes the general
register `r`; a vector register of the same number is another one. `h` **restores** `r` when all of this holds:

1. The last word of `h` is a `RET` form. A function that ends in a `B` restores nothing.
2. Every word that writes `SP` is a 64-bit `ADD` or `SUB` of `SP` and an immediate to `SP`, or a load or store with
   base `SP` that changes it by an immediate. What these add to `SP` sums to zero.
3. No word makes a value from `SP` or `x29` except those of 2 and `ADD x29, SP, #k`, and no load or store has the base
   `x29`. `ADD`, `SUB`, `ADDS` and `SUBS` with `SP` as a source, `CMP SP` included, make such a value, and so does a
   `PAC` or `AUT` word with `SP` as its modifier; `PACIASP`, `PACIBSP`, `AUTIASP` and `AUTIBSP`, which make only
   `x30`, are allowed. No word reads `x29`, but a store of the pair `x29`, `x30` with base `SP`; a `BLR` or `RET` form
   that names `x29` reads it. Nor does `x29` come out of the frame elsewhere: no load and no atomic word with base `SP`
   overlaps the eight bytes where a word of `h` stored `x29`, but a 64-bit load, alone or in a pair, that gives them
   to `x29`, and when `h` stores `x29`, no such word has an offset or a size that is not known from the word.
   Every such store of `h` stands before any word of `h` writes `x29`.
4. `r` has a **save**: a store of the 64-bit general register `r`, alone or in a pair, with base `SP`, at the distance
   `e`, before any word of `h` writes `r` and before every `BL` and `BLR` of `h`. A store exclusive is no save.
5. `r` has a **reload**: the last word of `h` that writes `r` is a 64-bit load of `r`, alone or in a pair, with base
   `SP`, from the same distance `e`, and it comes after every `BL` and `BLR` of `h`. `LDRAA` and `LDRAB` are no reload.
6. `e + 8 <= 0`, and from the save to the reload `SP` is never above `e`.
7. No other store of `h` with base `SP`, atomic words included, overlaps the eight bytes at `e`, and no store with
   base `SP` has an offset or a size that is not known from the word.
8. Each `BL` of `h` goes to a stub, or to a function of F that **leaves its caller's frame alone**. That function is
   followed from its first word, a `B` being followed, up to its first call, `RET` or branch other than a `B`. On
   that way no word reads `x29`, but a store of the pair `x29`, `x30` with base `SP`, and none takes a stored `x29` out
   of the frame, as in 3: `x29` can hold an address in the frame of `h`. At the call or branch that ends the way, `SP`
   is not above the distance 0. It has no store with base `SP` that reaches the distance 0 or higher or whose
   offset or size is unknown, no word that writes `SP` other than those of 2, and no word that makes a value from `SP`
   other than those that 2 and 3 allow. At a `RET` that the way reaches, what its words added to `SP` sums to zero,
   and so it does at a `B` to a stub, which ends the way. The way fails at a word that the table refuses, a data word,
   a trap, the end of the function, a `B` that it has followed before, and a `B` to what is neither a stub nor the
   start of a function of F. A stub passes, and so does a `BLR` of `h`.

**The stack probe.** A call of an import stub that leads to `___chkstk_darwin`, and a `BLR` whose target term is that import, makes only `x9`, `x16`, `x17` and `x30` unknown. No stack slot is forgotten, and `low` stays.

**Frame addresses that only serve as a base.** An `ADD` or `SUB` with a constant that writes a `frame(d)` to `Xa` does not lower `low` when `Xa` is written again in the same instruction block and every word between that reads `Xa` is a load or store with `Xa` as its base, without
writeback and without `Xa` among the stored general registers, or a block word (below) with `Xa` as its first source. Such a store writes its slot as if it named the slot through `SP`. A call and a `BR` form read `x0` to `x8`, `x15` and `x20` and write `x9` to `x14`, `x16` and `x17`, which no
callee takes an argument in; the stack probe reads `x9`. Two kinds of call do not read `x8` but write it. The first is a `BL` to the start of a function of F that **leaves `x8` alone**: on every way from its first word, following the edges that the flow follows, a word that writes all of `x8`
without reading it comes before any word that reads `x8` or a part of it, any call, any branch out of the function, any indirect branch and any word that the table of effects refuses. A way that comes back to a word it has passed, or that returns, ends there; `RET X8` is a word that reads `x8`. The second is a `BLR` that is a **witness call**, whose target is `load(load(m, -8), o)` with the `o` of a function witness (S §5). No value witness takes or returns anything through `x8`. The form of a witness call alone proves no
such call. So, when the flow of a function has ended, each witness call by which an address did not lower `low` must have a row with a `convention`; if some have none, the flow of the functions with such calls is done once more, in which every call of theirs reads `x8`, and with it all that follows from it, what callers pass (§5.2) included. This is repeated until every such call has one. This is no circle: at the first call in a run
of the function that would not be a value witness, all that the flow holds there comes from calls that were.

**Base registers.** The word `MOV Xa, SP`, with `Xa` one of `x19` and `x23` to `x28`, does not lower `low` when `Xa` is a base register of the function. It is one when every word of the function that is not data is one of these:
`MOV Xa, SP` itself; a load that writes `Xa` as one of the registers that it loads, with `SP` or `x29` as base; a load or store with `Xa` as its base, with a constant offset, without writeback and without `Xa` among the registers that it transfers (a vector register of the same number, such as `Q19`, is not `Xa`); an `ADD` or `SUB`
with a constant that reads `Xa` and writes another register; a store with `SP` or `x29` as base before the first `MOV Xa, SP`, which saves what the caller had; a call other than a `BLR` through `Xa`; or a word that neither writes `Xa` nor reads it.
A refused word is none of these. An atomic, a compare-and-swap or a store-exclusive is no load or store here. A store reads its base, its index register or the register that it steps by, and the general registers that it stores: the fields of its word that hold an immediate,
an extension or a vector register name none. Of the SIMD and floating-point words, apart from loads and stores, only `FMOV`, `SCVTF` and `UCVTF` from a general register and `DUP` and `INS` from one read a general register, each from its bits 5 to 9;
a condition or an opcode in bits 10 to 14, as in `FCSEL`, names none. An atomic, a compare-and-swap or a store-exclusive reads the base and each general register whose value it takes.

**Arguments on the stack.** At the entry of the function the slot at each such `d` holds `stackArg(d)`. It is a slot as any other: a store there replaces the term, a store that cannot be placed, a word that the table of effects refuses and a call after an address at or below it was made
forget it. An 8-byte load of a general register gives the term; a load of another size, or at another offset, gives nothing known. The area belongs to the function that is called, so its caller does not change it while the function runs. §5.1 and §5.2 say nothing about a `stackArg`: it
is neither the context nor something that callers are asked for. For §5.3 it is a value like `arg(r)`.

**Stack blocks.** Code makes room for a value of a size that is known only at run time below everything that its frame holds so far. A **block word** is a 64-bit `SUB` or `SUBS` with a register, shifted or extended, for which all of this holds: its first source holds a `block`,
or the `stack(d)` that `SP` holds at this word, too; its second source is no constant; and its result is written to `SP` in the same instruction block, by the word itself or by the first `MOV SP, Xb` or `ADD SP, Xb, #0` behind it, with no write of `Xb` and no other write of `SP` between. Its result is the term `block`, and so is what `SP` holds then.
Any other `SUB` with a register from an address in the frame gives nothing known and is an address that moves (next). When `SP` holds neither a `stack(d)` nor a `block`, as after code has set it to a value that it loaded, a `SUB` from it or from a register with the same value gives nothing known.

**Addresses that move.** Code can go back in an array from an address that it made in the middle or at the end, so an address in the frame says nothing about the slots below it once it moves by an amount that the flow does not know. `low` is then *below every slot*,
so that a call, and a store that cannot be placed, forget all of them. This happens at each of these:

- a 64-bit word that computes with registers (bits 25 to 27 are 5; not the words `0xDAC1` of the pointer marks and not a conditional compare), or a 64-bit word that computes with an immediate (bits 26 to 28 are 4), writes a general register or `SP` and has a source that holds a `stack(d)`. The register that it writes is a source, too, when the word keeps a part of it: `BFM` with its aliases, and `MOVK` unless it writes the high 16 bits. `MOV` of a register, `ADR`, `ADRP` and the other moves of an immediate are none, nor is `ADD` or `SUB` of an immediate that sets no flags, nor a block word, nor the word that rewrites a base of *Frame addresses that only serve as a base*; `ADDS` and `SUBS` are;
- a store whose offset is a register, when its base or that register holds a `stack(d)`, before it forgets what a store that cannot be placed forgets;
- a load or store changes a base by a register, when either holds a `stack(d)`;
- a word of D §4.2, *Kept frame addresses*, takes an address without a number, or `low` falls a third time as D says there.

Where paths meet, addresses of the frame are kept and moved as D §4.2, *Kept frame addresses* and *The third fall*, says; for them the words that give an address without a number by an `ADD` or `SUB` are never those of *Frame addresses that only serve as a base*, and what came through the frame is not held for such a value.

A callee of the table below is never taken by the first case of D §4.3. That case passes the state through a
short function, and `x0` is then what the flow left there; a site inside such a function takes its row from the
flow of its own function only. After any other call, `x0` holds the first of these that applies, and otherwise nothing known:

| Callee | Term in `x0` |
| --- | --- |
| stub of `swift_allocObject` or `swift_initStackObject`, with `metadata(T)` or `address` of class metadata of `T` in `x0` before, `T` a class | `object(T)` |
| the function (F §3, so no stub) that is the metadata accessor of the descriptor of a type `T`, when it is that of no other descriptor | `metadata(T)` |
| stub of an imported symbol that begins with `$s` and ends in `Ma` | `metadata` of that symbol |
| stub of `swift_getObjectType`, `swift_getAssociatedTypeWitness` or a function of the list below, and the *mangled name helper* (below) | `metadata` of no type |
| stub of `swift_getWitnessTable` or `swift_getAssociatedConformanceWitness` | `witness` |
| stub of an imported symbol `s` that is a *coroutine accessor* | `resume(s)` |

The further functions that give metadata are `swift_getTupleTypeMetadata`, `swift_getTupleTypeMetadata2`, `swift_getTupleTypeMetadata3`, `swift_getFunctionTypeMetadata`, `swift_getFunctionTypeMetadata0`, `swift_getFunctionTypeMetadata1`, `swift_getFunctionTypeMetadata2`, `swift_getFunctionTypeMetadata3`,
`swift_getMetatypeMetadata`, `swift_getExistentialMetatypeMetadata`, `swift_getExistentialTypeMetadata`, `swift_getGenericMetadata`, `swift_getSingletonMetadata`, `swift_checkMetadataState`, `swift_getDynamicType`, `swift_getForeignTypeMetadata`, `swift_getOpaqueTypeMetadata`, `swift_getOpaqueTypeMetadata2`, `swift_getTypeByMangledNameInContext`,
`swift_getTypeByMangledNameInContext2` and `swift_getTypeByMangledNameInContextInMetadataState2`. A lookup by name can give null; the load of a table in front of null ends the program before any call.

A **coroutine accessor** is a function whose symbol begins with `$s` and ends, in front of an optional `Z` (a static member) and then an optional `Tj` (a dispatch thunk), in `vM`, `vr`, `iM` or `ir`: the modify or the read accessor of a variable or a subscript.
A mangling is read from the front and its last operator is the outermost, so these letters are the accessor unless they belong to something else. So the symbol has no `.` (a suffix of the compiler's own functions); no decimal number in it,
which is any run of digits or the end of one, counts bytes from behind it to the end of these two letters or to a place between there and the end of the symbol, that end included (an identifier, as in `$s4main3ivM`); and what stands in front of them does not end in an `A` with nothing but digits and lowercase letters behind it (a run of substitutions).
This is no whole demangler: a name made by hand could still end so without being an accessor; a compiler's name should not.
It runs up to the place where the value can be used and returns in `x0` the function that its caller calls once to end the access. `resume(s)` is that function. Only the row of §4 says anything of it: it is no whole target of a tail call, and a load or a sum on it is nothing known.

The **mangled name helper** is a function of F that consists of exactly these words, where `BL` leads to a stub of `swift_getTypeByMangledNameInContext` or `swift_getTypeByMangledNameInContext2`. In an arm64e image, and in no other, `PACIBSP` can come first and `RETAB` can stand for `RET`. As a callee of the table it is never walked through.

```
a9be4ff4 a9017bfd 910043fd aa0003f3 f9400000 92400008 f100001f fa401900 54000120 f9400029
9360fd28 8b29c020 aa0803e1 d2800002 d2800003 BL       f9000260 a9417bfd a8c24ff4 d65f03c0
```

An `address(v)` that is an address point of metadata in S's `types`, or of a class table, is `metadata(T)`
from the start. A `metadata(T)` of another image is of a class when its accessor's symbol ends in `CMa`.

## 4. The table

The site's target register holds a term `v`. The first that applies decides.

| `v` | Row |
| --- | --- |
| `import(s)` | `notSlot`, reason `importPointer`, `symbol` |
| `resume(s)` | `notSlot`, reason `accessorResume`, `symbol` |
| `address(a)` | `notSlot`, reason `constantTarget`, `target` |
| `load(t, o, p)` | the table is `t` |
| `code(load(t, o, p))` | the table is `t`, and the call goes through a record: the loaded word leads to an async function pointer, or to that of a coroutine whose caller allocates its frame |
| nothing known, a `returned` or an `either` | `function` when §5.4 says so, else `unknown`, `untracked` |
| any other | `function` when §5.4 says so, else `unknown`, `noTable` |

A register offset (`LDR Xt, [Xn, Xm]`) gives no term, so such a site is `untracked`.

With `t` the term of the table, the kind is proven by the first of these. Nothing else proves it: the shape of
two loads from an argument proves nothing. An *isa mark* on the load of `u` is one with the key `DA` and the
modifier `blend(u, 0x6AE1)`. The rows `allocation`, `receiver` and `isaMask` do not apply to a `t` with another mark.

| `table` | `basis` | When |
| --- | --- | --- |
| `class` | `address` | `t` is `metadata(T)` of a class |
| `class` | `allocation` | `t` is `load(object(T), 0)` or `isa(object(T))` |
| `class` | `receiverType` | `t` is `arg(x20)`, and the function has a receiver type (§5) |
| `class` | `receiver` | `t` is `load(arg(x20), 0)` or `isa(arg(x20))`, and the function has a receiver object (§5) |
| `class` | `passedObject` | `t` is `load(arg(r), 0)` or `isa(arg(r))`, without a mark other than an isa mark, and what is passed in `r` is `objects` (§5.2) |
| `class` | `passedType` | `t` is `arg(r)`, and what is passed in `r` is `types`, all of them known classes (§5.2) |
| `class` | `isaAuth` | `t` is `load(u, 0)` or `isa(u)` with an isa mark |
| `class` | `isaMask` | `t` is `isa(u)` |
| `valueWitness` | `metadata` | `t` is `load(m, -8)`, where `m` is `metadata`, or a term that a rule above proves to be class metadata |
| `valueWitness` | `ownMetadata` | `t` is `load(m, -8)`, where `m` is the own metadata of a value witness (§5.1) |
| `valueWitness` | `genericArgument` | `t` is `load(m, -8)`, where `m` is a generic argument that is metadata (§5.1) |
| `valueWitness` | `passedType` | `t` is `load(arg(r), -8)`, without a mark other than that of `pointerAuth`, and what is passed in `r` is `types` (§5.2) |
| `valueWitness` | `pointerAuth` | `t` is `load(u, -8)`, with a mark of the key `DA` and the modifier `blend(plus(u, -8), 0x2E3F)` |
| `protocolWitness` | `address` | `t` is `address(w)` and S has a proven table of the kind `protocolWitness` at `w` |
| `protocolWitness` | `runtime` | `t` is `witness` |
| `protocolWitness` | `genericArgument` | `t` is a generic argument that is a witness table (§5.1) |
| `protocolWitness` | `passedTable` | `t` is `arg(r)`, and what is passed in `r` is `tables` or `witness` (§5.2) |

Otherwise the row has the state `function` when §5.4 gives it one.

Otherwise the row is `indicated`, with `table` `valueWitness` and `basis` `metadataPassed`, when all of this holds: `v` is `load(t, o, p)`; `t` is `load(m, -8)`, without a mark or with that of the basis `pointerAuth`, and `m` is an `arg`, a `load` or a `word`;
`o` is the function offset in S §5 of a role of §5.1; and at the site the register of that role holds the term `m`. A value witness gets as its last argument the metadata from which its table was taken.
The row has `role`, that of `o`, and `metadataFrom`, the source of `m` in the form of §5.3; a term with no source there gives `metadataFromReason` `baseUnknown` instead.
Of the three checks below only the first and the last part of `noSlot` apply to it, and one that fails turns it `unknown`. It has no base keys, no `closed` and no `targets`, and the kinds of its `loads` are those of a row that is not `proven`.

**In the words alone.** A row that would be `unknown` with the reason `untracked`, `noTable` or `untypedTable`, that of no
table jump and no open switch, is `indicated`, with the same `table` and `basis`, when the words of the block of the branch
say what the terms do not. The block goes back from the branch to the nearest word that a branch leads to, or that stands
behind a `B`, a conditional branch or a `RET`. Reading backwards in it, through register moves and signing and
authenticating words:

1. the branch register was last written by a 64-bit `LDR`, with an unsigned offset or pre-indexed, or `LDUR`, at the
   function offset `o` of a role of §5.1, from a register `Xt`;
2. `Xt` was last written before that by a load at -8 from a register `Xm`;
3. `Xm`, there, and the register of the role, at the branch, both lead by moves to `x0` of one and the same `BL` or `BLR`
   form, with no other call between that word and the branch.

A register of the role whose term is something known that is no result of a call keeps the row as it was. The row has
`role` and `metadataFrom` with the `root` `result`: `at` is the address of the call, `loads` is empty, and `function` or
`symbol` names what was called when the word or the term says it; else the row has `metadataFromReason` `calleeUnknown`.
This says what the words do, not that `x0` was metadata: a function that returns an object whose word at -8 is a pointer,
and is then passed that object, has the same words.

Otherwise the row is `unknown`: `receiverNotProven` when `t` is `load(arg(x20), 0)` or `arg(x20)`, else
`untypedTable`. A witness table taken from an existential container or from an argument of a generic function is thus
`untypedTable` in this model. So is self kept in the frame of an async function.

`offset` is `o`. Three checks can still turn the row `unknown`. The *stated table* is that of the base (§5): its
table of the kind `class` in S, the one with the lowest address when it has several, or, when it has none, `runtimeClass`; for a base that is a struct or enum the one that S's type key
`valueWitnessTable` names; for `table` `valueWitness` a class has none, since its table is one of the runtime's; for `protocolWitness` with `basis` `address` the table at `w`. It counts only when S has it `proven` and
each of its slots has an `offset`. Without one, only the first and the last part of `noSlot` apply.

- `noSlot`: `o` is not a multiple of 8; or the stated table has no slot with a method, operation or requirement
  `role` at `o`; or `table` is `valueWitness` and `o` is no function offset of S §5.
- `recordDisagrees`: the slot of the stated table at `o` has an `asyncRecord` and `v` is
  not a `code` term, or the reverse. A slot that holds no function of this image says nothing.
- `discriminatorDisagrees`: on arm64e the branch authenticates with a modifier `blend(a, k)`, and the word at `o` of
  a stated table that is not `runtimeClass` holds an authenticated chained pointer with another diversity than
  `k` or without address diversity, or a pointer that is not authenticated. No pointer of an image without chained fixups is authenticated.

## 5. The base type

A function `f` has a **receiver** of the class `K` only when all of these hold. Methods of a class are called
with self in `x20`; these checks exclude the ways in which the same code can be run with something else there.

1. Over all classes, exactly one element of F's `methods` or `overrides` has `function` `f`; `K` is its class.
   Its kind is not `init`.
2. No other declaration of F (witnesses, resilient witnesses, defaults, value witnesses, completion and
   accessor functions) has `function` `f`, and every pointer slot that resolves to `f`, or to a mapped
   address whose signed 32-bit word leads to `f` (a *record* of `f`), is a word of a table of the kind `class` in S or a method entry of a descriptor.
3. No `B`, `BL` or conditional branch in a *code word* leads to `f`, but for one of the function that starts at `f`, and no code gives the address `a` of `f` or of a
   record of it: no use of D §4.5 names it, no `ADR` gives it, and in no function does an `ADRP` of the page of `a` reach
   a 64-bit `ADD` of the unshifted immediate `a` mod 4096 (§3, *Where a page goes*; no word is left out here).
4. The export trie has at most one name at `f`; a stub and its resolver at one address are one.

The **code words** are the words at multiples of 4 of the sections that hold code (F §3), stubs and data words left out,
as far as they are mapped, each once. The uses of D §4.5 are those of D's own flow with the larger table of §2.

The element's `instance` says which: a receiver object when true, a receiver type when false. For an async
method only the entry function has a receiver.

| `basis` | `base` | `exact` |
| --- | --- | --- |
| `receiver`, `receiverType` | `K` | false |
| `allocation`, `address`, and `metadata` or `ownMetadata` with a `T` | `T` | true |
| any other | left out, `baseReason` `notStated` | left out |

`base` is the address of the descriptor. A `T` of another image gives `baseSymbol`, the accessor's symbol.

### 5.1 Value witnesses and generic arguments

The functions of a value witness table have parameters that the ABI fixes, and the last one is the metadata of the value's type. A function
`f` is a **value witness** when all of these hold:

1. at least one slot of S has `function` `f`, and every such slot is `proven`, of `tableKind` `valueWitness`, and has the same `role`, one of the table below;
2. no declaration of F (methods, overrides, witnesses, resilient witnesses, defaults, completion and accessor functions) has `function` `f`, and
   every pointer slot that resolves to `f`, or to a record of `f`, is a word of a `valueWitness` table of S;
3. the conditions 3 and 4 of a receiver hold for `f`.

Its *own metadata* is the term `arg(r)` with the register of its role:

| `role` | `r` |
| --- | --- |
| `destroy`, `getEnumTag`, `destructiveProjectEnumData` | `x1` |
| `initializeBufferWithCopyOfBuffer`, `initializeWithCopy`, `assignWithCopy`, `initializeWithTake`, `assignWithTake`, `getEnumTagSinglePayload`, `destructiveInjectEnumTag` | `x2` |
| `storeEnumTagSinglePayload` | `x3` |

It is metadata of `T` when every table with a slot of `f` has `T` as the one element of its `types`, else metadata of no type.

Metadata of a generic struct or enum holds the arguments of the type from byte 16 on, one word each: those of the key parameters in the order of the descriptor, then a witness table for
each key requirement that is a conformance to a Swift protocol, in the order of the descriptor. The term `load(m, 16 + 8 i, p)`, where `m` is metadata of
`T` of this image, from `metadata(T)` or as own metadata, is a **generic argument** when M reads `T`'s generic context, `T` is a struct or an enum, all its parameters
are of the kind `type`, and `i` is below the number of these arguments. A requirement that M declines as `objcProtocolReference` has no argument; a `T` with one
that M declines for any other reason has no generic argument. It is metadata of no type for a parameter, and a witness table for a requirement.
A generic argument has no base.

### 5.2 What the callers pass

A function `f` is **internal** when the image shows every way into it, so that all of these hold:

1. No declaration of F has `function` `f`, the elements of `asyncEntries`, `asyncReturns` and `asyncContinuations` included, no pointer slot resolves to `f` or to a record of `f`, and no code gives the address of `f` or of a record of it (condition 3 of a receiver, without its first part).
2. There is an export trie that is not declined, with no name at `f`. `f` is not at `imageBase` plus the entry offset of an `LC_MAIN` (`0x80000028`, u64 at 8), and there is no `LC_UNIXTHREAD` (`0x5`), no `LC_ROUTINES_64` (`0x1A`), no `LC_FUNCTION_VARIANTS`
   (`0x37`) and no `LC_FUNCTION_VARIANT_FIXUPS` (`0x38`): such a table names further entries, which no export says.
3. No signed 32-bit word outside the code words leads to `f`, from its own address or from `imageBase`: each word at a multiple of 4 in each section that holds no code, and each at any address in a section named `__swift5_typeref`, as far as it is mapped.
   Each such word is also added to the last address at or before it, in the same section, that the image states: an `ADR`,
   an `ADRP` with an `ADD` that its page reaches (§3, no word left out), a use of D §4.5, a pointer slot that resolves in the image, an export, or a
   symbol of `LC_SYMTAB` that is in a section. A table can be read relative to where it starts, as a relative C++ vtable is.
   What stays open: when the image also states an address between the start of such a table and the word, the sum is taken
   from the wrong start.
   A word of a proven record (below) counts from its own address alone.
   The sections `__unwind_info` and `__eh_frame` of `__TEXT` are left out: they say where functions start and end for the unwinder, which calls none of these starts, and the linker gives them to every image.
4. D's `pointers` are not declined, and no fixup chain has a format or a start that M §4.1 declines; the pointer slots of this section are those that D reads, as in §3.
5. At least one `B`, `BL` or conditional branch in a code word leads to `f`, and each of them is in a function without another entry (§3). These are its **calls**.
6. Something leads in: one of its calls is in a function that fails one of the conditions 1 to 5, or in one that is internal.
   The internal functions are the least set with this, so functions that only each other call, or one that only itself
   calls, are not internal. Nothing in the image shows how they are entered, and what they pass proves nothing.

**Words of proven records.** In a proven record the meaning of every word is known, and none counts from `imageBase` or from
a stated address. So such a word is read from its own address only, whatever that word is, wherever this contract
asks what a signed 32-bit word outside the code leads to. A record is proven as a whole or not at all. *Leads to code* is
said of a word that is a direct pointer to a function as F reads one; *in a data segment* of an address that is a multiple of 4 in a
segment whose name begins with `__DATA`, in a section that holds no code or behind the bytes of the file.

A *conformance descriptor* that M reads from `__swift5_proto` is a proven record, from its start to its end, when

- M declines nothing in it, at any depth, and it has no unrecognized flag, no pack descriptor and no global actor;
- its witness table is null, or is a pointer slot that resolves to the descriptor;
- each resilient witness is what its requirement asks for. The requirement is a pointer slot that binds a symbol beginning with
  `$s`, or a requirement of the protocol, which the first word of the descriptor leads to without a pointer slot. For a method (`Tq`, kinds 1 to 4) the witness is null, a function or an async
  record, as F reads it. For an associated type (`Tl`, kind 7) the witness has its low bit set, and at the address without that bit
  stands a mangled name that can be read to its end. For a base protocol or an associated conformance (`Tb`, `Tn`, kinds 0 and 8)
  the low bit is set, and at the address without it stand the bytes `FF 07` and a word that leads to code. No other requirement is known;
- with `genericWitnessTable`, its second word is null or leads to code, and its third is null or leads into a data segment.

The *head* of a class, struct or enum descriptor that M reads from `__swift5_types` or `__swift5_types2` is a proven record. It is the fixed part, 44 bytes of a class
and 28 of the others, with

- for a generic type, the two pointers in front of its generic context: the first leads into a data segment; the second to a section without code or into a
  data segment, where a word that leads to code stands and then one that is null or does;
- for any other type, first with `resilientSuperclass` one word, the superclass: with 0 in bits 25 to 27 of the flags it leads to a class
  descriptor of the image, with 1 to a pointer slot that resolves to one or binds a symbol `$s…Mn`, and another number is not known. Then with `singletonInitialization` three
  words: the first leads into a data segment, the second to a section without code or into a data segment, the third to code.

M declines nothing of the type itself, it has no unrecognized flag and a module, and its parent and its name are not null. Its accessor is null or leads to
code; its fields are null or read by M; the superclass of a class is null or read without a refusal. With
`resilientSuperclass` the word at 24 leads to a section without code or into a data segment, and the word at 28 is 0 or 1. The parameters,
the requirements and the tables of methods behind the head are not part of it: their words are read in every way.

A record that shares a byte with one of these is not proven: another record of these kinds, proven or not (a protocol descriptor with its requirements, a
conformance descriptor, a field descriptor with its fields and a type descriptor count here with the length that their own counts state); a section of M §3; a pointer
slot; an address that M's document states behind the start of the record; or what an entry of `__swift5_types`, `__swift5_types2`, `__swift5_protos` or `__swift5_proto` leads to, also through a pointer slot and
also when M declines it, which counts as a record of the kind of that list. Two records of different kinds at one address are both not proven.

These lengths follow from flags and counts alone, also of a record that is not proven or that M declines. A protocol descriptor has 24 bytes, its signature and its
requirements; a conformance descriptor 16 and all parts of M §10. A type descriptor has its fixed part; the two pointers and the generic context (M §7.1);
from the next multiple of 4 the superclass word, the initialization, the methods and the overrides (F §4); with `resilientSuperclass` and bit 0 of the word at 28 one word;
with `prespecialized` a count, for each one word, of a class two, and one word more; with the context flag `0x20` a u16; then, each from a multiple of 4, with
`singletonMetadataPointer` one word and with `defaultOverrideTable` a count and 12 bytes for each. Unknown flags add nothing. A length ends in front of a part whose count is not mapped or
whose place is not known: behind the fixed part with another version (bits 8 to 15 of the flags), behind the generic context with an unknown flag in it, behind an
inverted set with an unknown bit, and in front of an initialization with both of its bits. A record that by its flags is not of the kind of its list counts with 4 bytes, one that is not mapped with 1. A length
can reach behind the mapped bytes.
The padding behind the parameters of a generic context and behind its inverted set belongs to the record; other padding counts only when a part follows it.
Whether the bytes of an array are mapped, or its entries well formed, plays no part: a count that cannot be true refuses what stands behind it. A field
descriptor counts when a type in M's document leads to it, and not for an entry of a list that has no type there.

What is **passed** to `f` in a register `r` of `x0`–`x7` and `x20` is one of these, or nothing known:

| Passed | Meaning |
| --- | --- |
| `tables(W)` | one of the witness tables at the addresses `W`, each a proven `protocolWitness` table of S |
| `witness` | a witness table |
| `types(Y)` | metadata; `Y` holds types of this image, each exact or not, or it is only `other`: some type that is not known |
| `objects(Y)` | an instance of one of the classes `Y` of this image, each exact or not |
| `functions(F)` | one of the functions at the addresses `F` (§5.4) |

A type that is not exact stands for itself and every class that descends from it. Each call of `f` gives for `r` what the term of `r` says in the state before the branch,
in the flow of the function that holds the branch and never in that of a walk through it (D §4.3):

| Term | Gives |
| --- | --- |
| `address(w)`, `w` the start of a proven `protocolWitness` table of S | `tables({w})` |
| `address(a)`, `a` the start of a function of F that is no stub and no data word; `either`; `returned` | `Set` of the term (§5.4) |
| `witness`, and a generic argument that is a witness table | `witness` |
| `metadata(T)` of this image | `types({T, exact})` |
| any other `metadata`, and a generic argument that is metadata | `types({other})` |
| imported metadata (§5.3); a metadata word of the context in a box destroyer; a generic argument of the receiver | `types({other})` |
| `object(T)` | `objects({T, exact})` |
| `arg(x20)` in a function that has a receiver of the class `K` | `objects({K})` for a receiver object, `types({K})` for a receiver type |
| `arg(q)` that is the own metadata of a value witness | `types({T, exact})`, or `types({other})` without a `T` |
| `arg(q)`, `q` one of these registers, in an internal function `g` | what is passed to `g` in `q` |
| any other | nothing known |

A term that has a mark, or is built on a term that has one, gives nothing known. What is passed in `r` is the union over all calls: `tables`, `types` and `objects` unite their sets, `tables` and `witness` give `witness`, and any other two kinds nothing known. Nothing known is a value, and a union with it is nothing known. `Y` holds each type once; one that occurs exact and
not exact is not exact. A union of `types` in which one side has `other`, or with more than 64 types, is `types({other})`. More than 64 addresses give `witness`, and more than 64 classes of `objects` nothing known. It is the least solution: it begins without an answer for every internal function, a call that hands
on what has no answer yet gives nothing to the union, and this is repeated until nothing changes. What has no answer at the end is nothing known, as no path from outside leads there.

`f` can have an `arg(r)` in a term only where nothing has written the register, so what is passed holds wherever the term stands. In the rows of §4 with a basis of this section `arg(r)` itself has no mark;
only the load or the `isa` above it can have the one that the row allows.

A row with one of the three bases `passedObject`, `passedType` and `passedTable` has `bases`, the addresses of the descriptors in `Y`, ascending, when `Y` has no `other`; with one of them only it has `base` instead. `exact` is true when every element is exact. For `tables` it has neither. With `other`, or for `witness`, it has `baseReason` `notStated`.
The checks `noSlot`, `recordDisagrees` and `discriminatorDisagrees` of §4 are made with the stated table of each element of the set; `noSlot` when it fails for any, else `recordDisagrees` when that does, else `discriminatorDisagrees`.

### 5.3 The convention of a value witness call

A row has the key `convention` when all of this holds at the site, in the state that the flow has there, thus on every path to it:

(a) **Slot.** The target is `load(t, o)` of 8 bytes, on arm64e authenticated as the ABI says (below), and `o` is the offset of a function witness of S §5. The sizes, the strides, the flags and the extra inhabitants are none.
On arm64e the pointer is authenticated with the key `IA` and the modifier `blend(plus(t, o), k)`, or `blend(t, k)` when `o` is 0, where `t` stands without its mark and `k` is the discriminator of the witness at `o`: by the branch, a `BLRAA` or `BRAA` whose modifier register holds that term, or before a `BLR` or `BR` whose target has that mark. A modifier with the right `k` and another address is not this one: the ABI signs each pointer with the address of its own slot.
(b) **Table and type.** `t` is `load(m, -8)` of 8 bytes, on arm64e authenticated as the ABI says and in any other image without a mark, and `m` is **type metadata**, which one of these proves. `origin` names it, the first that holds:

| `origin` | `m` |
| --- | --- |
| `metadata` | the term `metadata`, of a type or of none: an address of metadata, or the result of an accessor or of a runtime function that gives metadata |
| `ownMetadata` | the own metadata of a value witness (§5.1) |
| `genericArgument` | a generic argument that is metadata (§5.1), read from a type that this table proves |
| `passed` | an argument to which every caller passes metadata (§5.2) |
| `typeParameter` | a term that the function itself uses as metadata: it is in the register in which a runtime function takes metadata, or in which a metadata accessor of this image takes a generic argument that is a type, at a call of it in the function |
| `stackSize` | the metadata in front of which a table stands whose size word the function uses as the size of a stack block (§3): the amount is `load(t, 64)`, plus 15 and with the low four bits cleared, and `t` is the table of (b). Only a value witness table has the size of a value there |
| `importedSymbol` | imported metadata (below): the type that the name of an imported symbol states |
| `captureDescriptor` | a metadata word of the context of a box destroyer (below) |
| `selfArgument` | a generic argument read from the class metadata of the receiver object (below) |
| `signedTable` | in an arm64e image, a term in front of which a table stands that the function authenticated as the basis `pointerAuth` says. Only the pointer in metadata to its value witness table is signed so, with its own address, and the program ends when a word in front of anything else is authenticated. A `witness` is a witness table and no metadata, so it is never `m`, whatever the function authenticates in front of it, and whether one call gave it or two |

For `typeParameter`, `stackSize` and `signedTable`, terms are the same when they are the same value: the same argument, in a register or on the stack; the same `word(p, i)`, or the same `load(t, o, p)` with the same `p`, of a load that is once; or loads with the same offsets from the same value out of metadata or a witness table, whose words do not change. What a call gave is the same value only when it is the result of the same one call, by its place: the call word itself, and for a call in a callee that is walked through also the `BL` in this function that begins the walk and each `BL` on the way, and an address only when it is the same address: two calls that give the term `metadata` can give two types, and so can two calls of one accessor. This holds for a word loaded from there as well. A term counts as metadata here only when the table above gives it an origin at this site other than `signedTable`, for `typeParameter` and `stackSize` with the uses below; that the function uses it as metadata on some path is not enough. Two loads of one place that is neither are two values, since a store between them can change it. A register whose term has itself a mark of a signature shows no use and holds no `m`; a mark of a term that it was loaded through does not matter. A `word`, or a `load` out of anything else than metadata or a witness table, of a load that is not once has none of these origins, and neither has a term that is built on such a `word`, also when every load above the word is once; imported metadata, the metadata words of a box destroyer and the generic arguments of a receiver are one value without that.

**Imported metadata.** A *full record symbol* is `$sytN`, `$sypN`, `$syXlN`, or `$sB` followed by letters, digits
and `_` and ending in `N`: it names the start of the full record, and the type stands 8 bytes behind it. An *address
point symbol* is one of `$sSJN`, `$sSSN`, `$sSWN`, `$sSbN`, `$sSdN`, `$sSfN`, `$sSiN`, `$sSsN`, `$sSuN`, `$sSvN`,
`$sSwN`, or a symbol that begins `$s` and not `$sB`, goes on with letters, digits and `_`, and ends in `VN`, `ON` or
`CN`. No other symbol states metadata. A symbol `s` is *fixed* when no pointer slot of the image that binds it can be
written after the image is loaded: each is in a section named `__got` or `__auth_got`, or in a segment whose initial
protection lacks the write bit or whose flags have `0x10` (the `writable` of D is false). One slot elsewhere that
binds `s` and `s` states nothing, wherever the term came from: a term does not say from which slot it was loaded. No
symbol is fixed when the pointers are not all read (condition 4 of §5.2).
**Imported metadata** is `import(s)` with `s` a fixed address point symbol, or `plus(import(s), 8)` with `s` a fixed
full record symbol. For a full record symbol the flow holds the table as `load(import(s), 0)`, which is `load(m, −8)`
of `m` = `plus(import(s), 8)`; on arm64e the address in its modifier is that of the slot, `m − 8`. In the whole of §5.3
this `load(import(s), 0)` is `load(m, −8)`, as evidence for `stackSize` too, and nowhere else: `pointerAuth` of §4 and the
witness call of §3 do not use it. An `import` with a mark, under `plus` or not, is no imported metadata. A word
loaded out of imported metadata has no source in `metadataFrom`: it is no type here. Imported metadata is
one value wherever the function has it, and its words do not change.

**Box destroyers.** A *box record* at `p`, a multiple of 8, is: the word `0x400` (u64, no pointer slot) at `p`, a u32
`o` at `p + 8`, at least 16 and a multiple of 8 (the words at 0 and 8 of an object are its header), at `p + 16` a rebasing pointer slot whose target is the start of a proven `captureDescriptor` of D,
and at `p − 16` a rebasing pointer slot whose target is the start of a function `f` of F, the *destroyer* of the
record. The *metadata words* of a record are `o + 8 i` for each metadata source of its descriptor whose source string
is exactly `B` followed by the decimal number `i`, without a leading zero, `i` below the number of bindings, and whose
type name, the first of the two references of the source, does not end in the two characters `QP`, a symbolic
reference behind them left out: such a name is a
pack, and its word is a tagged pointer to an array of metadata. A type name is read to its closing zero, a symbolic
reference (a byte from 1 to `0x17` with 4 bytes, one from `0x18` to `0x1F` with 8) passed as a whole and no character;
when a type name of a metadata source of a descriptor cannot be read to its end, that descriptor has no metadata word.

A function `f` of F is a **box destroyer** when at least one box record names it; every pointer slot that resolves to
`f`, or to a record of `f`, is the word `p − 16` of a box record; no `B`, `BL` or conditional branch in a code word
leads to `f`, one of `f` itself included; no code gives the address of `f` or of a record of it (condition 3 of a
receiver); no signed 32-bit word outside the code and the pointer slots leads to `f` (the relative words of condition 3 of
§5.2; the bytes of a pointer are no relative word); no declaration of F has `function` `f`; there is an export trie that is not declined, with no name at `f`;
`f` is not the entry of the image, and the pointers are all read (conditions 2 and 4 of §5.2). In a box destroyer
`load(arg(x20), d, p)` is metadata when `d` is a metadata word of **every** box record that names `f`. All such loads
with one `d` are one value: a binding is written once, before the context is used.

**The arguments of self.** A class `A` of the image with a generic context has *readable arguments* when none of its
parameters is a pack, no requirement of its context is declined (an `objcProtocolReference` adds no word and stays
readable), and the number `g` = 8 × (metadataPositiveSizeInWords − numImmediateMembers), the u32 at +28 and at +32 of
its descriptor, is at least 16 and at most 8 × 2^20. The word `g + 8 i` of class metadata holds the `i`-th key parameter of `A`, and the key
witness tables follow them. In a function with a receiver object of a class `K` (§5), `K` and the classes of the chain
above `K` are *its classes*; `a` is an *argument word* when one of them with readable arguments has a key parameter of
the kind `type` at `a` and none has another of its words there. Each offset comes from the descriptor of its class; the
chain ends in front of a class outside the image, and the classes above its end add no argument words. A resilient
ancestor there is told by `resilientSuperclass` on the class itself. No offset is an argument word of `K` when one of its
classes is no class of S or has `resilientSuperclass` or `negativeImmediateMembers` among its traits. No load is metadata
in a method that a signed 32-bit word outside the code and the pointer slots leads to (as condition 3 of §5.2), other
than the implementation words of the method and override entries of the class descriptors.
`load(c, a)` is metadata when `c` is `load(arg(x20), 0)` or `isa(arg(x20))`, with no mark but that of an isa, and `a` is
an argument word. It is one value: the arguments of a class do not change, and the two forms of `c` are the same class, also
when the pointer comes through one and the register that the witness takes through the other. For `metadataFrom`, `isa` is a load at 0.
A final method has no entry in a vtable, so a function has a receiver only as the vtable or override table of a class
descriptor names it.

**Uses.** The words that show `typeParameter` or `stackSize` are *uses* of `m`: the `BL` or `BLR` that takes the term as metadata, and the block word. A use on one path says nothing about a word that is something else on another. So one of these must hold in the graph of the function:

- every path from its start to the site goes through a use of `m`, and there is such a path;
- every path from the site to an end of the function goes through a use of `m`, before any other call. Uses of both kinds count together here. A use in a callee that the flow walks through (D §4.3) is one at the `BL` in this function that begins the walk, since such a callee runs from its first word to its last; for the second condition it counts only when no other call stands before it in the walk. An end is a return, a tail call, a trap or another word without a successor, and a branch that the flow cannot follow. For a site that is itself a tail call only the first can hold.

A runtime function takes metadata in the registers that this table names; `r` counts from `x0`. They are those of the functions' declarations in the Swift runtime.

| Function | Registers |
| --- | --- |
| `swift_getTupleTypeMetadata2`, `swift_getFunctionTypeMetadata1` | 1, 2 |
| `swift_getTupleTypeMetadata3` | 1, 2, 3 |
| `swift_allocBox` | 0 |
| `swift_checkMetadataState`, `swift_getDynamicType` | 1 |
| `swift_getEnumTagSinglePayloadGeneric` | 2 |
| `swift_storeEnumTagSinglePayloadGeneric` | 3 |
| the accessors `$sSaMa`, `$sSqMa`, `$ss23_ContiguousArrayStorageCMa` | 1 |
| the accessor `$ss6ResultOMa` | 1, 2 |
| `swift_getMetatypeMetadata`, `swift_conformsToProtocol`, `swift_conformsToProtocol2` | 0 |
| `swift_getWitnessTable` | 1 |
| `swift_getAssociatedTypeWitness` | 2 |
| `swift_getAssociatedConformanceWitness` | 1, 2 |
| `swift_dynamicCast` | 2, 3 |

(c) **The type is passed.** The register in which the witness of the role at `o` takes the metadata (S §5, as for §5.1) holds `m`: the same term, or one that is the same value by those rules, such as a second load of one word out of metadata. `register` is its number. Two calls of the accessor of a generic type give one term and can give two types. So when `m` is `metadata`, or a load from it, the pointer of the call and that register must both have come from the same one source: one call that gave it, by its place, or one address. With another source on any path, or two, it is `typeNotPassed`.
(d) **Kept values.** `kept` lists what of the pointer, the table and `m` went through the frame on the way to the site, on any path: `value` (`target`, `table`, `type`), `slot` (`d`), `stores` (the addresses of the stores that a path from which the reload can have it ends with) and `load`. `type` stands for `m` both in the register that the witness takes and on the way to the load of the table, and `table` for `t` on the way to the load of the pointer. The list is in the order of the numbers `load`, then `slot`, then of the names as listed here; an entry stands once, and `stores` ascend. A reload of an argument that was passed on the stack is an entry with empty `stores`. The flow gives a slot a term only while nothing can have written it: a store that it cannot place, a call after an address at or below the slot was made (`low`), and a word that the table of effects refuses end it.

`convention` holds `role`, `origin`, `stackSize` true whenever the line `stackSize` of the table holds, whatever the `origin` is, `register`, `metadataFrom` and `kept`; `loads` of the row lists the loads as before. `metadataFrom` is the one source of `m`, which is the same on every path since the flow has one
term for it: `root` is `import` with `symbol`, for imported metadata (`loads` is then empty), `argument` with `register`, `stackArgument` with `slot`, the `d` of `stackArg(d)`, `result` with the `symbol` or `function` that was called, `address` with `address`, or `word` with the `address` `p` and the `index` `i`, and `loads` lists the offsets of the loads from there to `m`, in order. It says how the call is made and not which type `m` is.
A row that a check of §4 or a reason of §3 makes `unknown` has none and says no `conventionReason`. A row with a `convention` that no line of the table in §4 proves has the state `convention`: the kind of the table, the slot and the passing of the type are proven, the target is open. It has `table`, `offset`, `convention` and `loads`, never `targets` or `closed`, and is counted apart from `proven` and from `indicated`. A `proven` value witness row can have the key as well; that adds nothing to its set.
A value witness call that has none says why in `conventionReason`, the first that holds: `slotNotAFunction`, `typeNotProven`, `typeNotPassed`.

### 5.4 Function values

A Swift function value is two words: the function and its context. A call passes the context in `x20`.

**Siblings.** The target term `v` and the term `x` that `x20` holds at the site are siblings when one line holds.
`v` can have an `IA` mark; neither has another mark.

| `pair` | `v` | `x` |
| --- | --- | --- |
| `arguments` | `arg(x`i`)`, `i` 0 to 6 | `arg(x`i+1`)` |
| `stackArguments` | `stackArg(d)` | `stackArg(d + 8)` |
| `loaded` | `load(t, o, p)` | `load(t, o + 8, p)`, `p` a two-register load |
| `loaded` | `load(t, o, p)` | `load(t, o + 8, q)`, `p` and `q` a pair of loads (§3), in either order |
| `loaded` | `word(p, 0)` | `word(p, 1)`, when the base register of `p` is neither `SP` nor `x29` and holds no `stack(d)` |
| `loaded` | `word(p, 0)` | `word(q, 0)`, `p` and `q` a pair of loads (§3) with the offset at `q` 8 behind that at `p`, neither base with a `stack(d)` |
| `returned` | `returned(p, 0)` | `returned(p, 1)` |
| that of the arms | `either(f, n, a, b)` | `either(f, n, a', b')` |

In the last line `(a, a')` and `(b, b')` are each siblings by a line above, or `a` is an `address` and `a'` is
`zero`, a `stack` or a `returned`. `pair` is that of the first pair of arms that is one by a line above, in the
order `a`, `b`; with none it is left out.

**`x20` is set for this call.** All words below are words of the site's function, and paths follow the edges of
the flow. A path ends at a return, a tail call, a trap and the last word of the function, also when that is a `BL` of a function that does not return.

- A *write* is a word that writes `x20` or `w20`.
- The *writes of the site* are found backwards from the site: the first write on each path. There is none, and
  the condition fails, when a path reaches the start of the function, or a block without a predecessor, first.
- A *pair call* is the site, or a `BLR` form, or a `BR` form that is a tail call, whose target register is not
  `x20` and holds a term equal to `v`, while `x20` holds a term equal to `x`.
- A *transparent call* cannot be what `x20` was set for, because it takes nothing there. It is one of these:
  1. a `BL` to a stub of a *C function* below, or a `BLR` form whose term is the `import` of one;
  2. a `BL` to the start of a function of F that *takes no context* (below), or to a stub of a type metadata accessor,
     an import whose symbol begins with `$s` and ends in `Ma`;
  3. a `BLR` form whose row has a `convention` (§5.3), whatever the `origin`: a function of a value witness table
     has the C convention.
- The *C functions* are `_swift_retain`, `_swift_release`, `_swift_retain_n`, `_swift_release_n`,
  `_swift_bridgeObjectRetain`, `_swift_bridgeObjectRelease`, `_swift_unknownObjectRetain`,
  `_swift_unknownObjectRelease`, `_swift_errorRetain`, `_swift_errorRelease`, `_swift_allocObject`,
  `_swift_deallocObject`, `_swift_deallocClassInstance`, `_swift_initStackObject`, `_swift_setDeallocating`,
  `_swift_slowAlloc`, `_swift_slowDealloc`, `_swift_allocBox`, `_swift_projectBox`,
  `_swift_isUniquelyReferenced_nonNull_native`, `_swift_beginAccess`, `_swift_endAccess`, `_swift_once`,
  `_swift_getObjectType`, `_swift_getWitnessTable`, `_swift_getAssociatedTypeWitness`,
  `_swift_getAssociatedConformanceWitness`, `_swift_checkMetadataState`, `_swift_getSingletonMetadata`,
  `_swift_getGenericMetadata`, `_swift_getForeignTypeMetadata`, `_swift_getTypeByMangledNameInContext`,
  `_swift_getTypeByMangledNameInContext2`, `_swift_getTypeByMangledNameInContextInMetadataState`,
  `_swift_getTypeByMangledNameInContextInMetadataState2`, `_swift_arrayInitWithCopy`, `_swift_arrayDestroy`,
  `_swift_dynamicCast`, `_objc_retain`, `_objc_release`, `_objc_opt_self`, `_memcpy`, `_memmove`, `_memset`, `_bzero`,
  `___chkstk_darwin` and `___stack_chk_fail`. The list is closed: `_swift_willThrow` takes `x20`, and so does a
  retain or release that is named after that register.
- A function `h` of F **takes no context** when no way from its start reaches a *context read*. The ways follow the
  edges of the flow, go on behind a word that writes `x20`, and end at a `RET` form and at a trap. A context read is
  each of these:
  - a word that reads `x20` or `w20` as defined below, also when it only stores it;
  - a load with the base `SP` or `x29` that writes `X20` or `W20`, at any address: it can bring back out of a frame
    what `x20` held at the start of `h` or of a caller;
  - a `BL` or `BLR` form that is no transparent call, and a branch that leaves `h`, unless it goes to the start of a
    function of F that takes no context, to the start of `h`, or to a stub that form 1 or 2 names;
  - a `BR` form that is no table jump, and an open switch;
  - a word that the table of effects refuses, a data word, and the end of `h` when a way runs past its last word and
    that is no `BL`. A `BL` there does not return and is judged as the call that it is.

  A function that saves `x20` and uses it for itself is therefore never one that takes no context, although most such
  functions take none. Functions that lead to one another are solved together: a function takes
  no context until a way to a context read is found. A function can be called with a context and not take it; a row
  says what the machine code uses, not what the source declares.
- A function `h` of F **takes a context** when some way from its start reaches a *context use*, and its start is
  no element of `asyncReturns` or `asyncContinuations`, where `x20` can hold an error. The ways follow the edges
  of the flow, those of table jumps and open switches included, and a `B` to the start of a function of F that is
  no element of these two lists, from where they go on in that function. A way ends behind a word that writes all
  of `X20` or `W20`; at a `RET` form, a trap, a data word, a word that the table of effects refuses and the last
  word of a function when no edge leaves it; at a `BR` form that is no table jump and no open switch; at a `BL` or
  `BLR` form, unless it is a `BL` to a stub of a C function or a `BLR` form whose term is the `import` of one, and
  that C function is not `___stack_chk_fail`, which does not return: what stands behind such a call belongs to other
  ways; and at any other branch that leaves the function. A *context use* is a word that the table of effects accepts and
  that reads `x20` or `w20` as defined above, except a word of the kind `store` in that table whose only reads of
  `x20` are as a stored register and whose base is `SP` or `x29`. `BLR X20` is none: the way ends there. A word that reads and writes `x20` is a use. This is plain reachability;
  nothing is assumed about any function. A function can take neither a context nor no context; then nothing is
  said of it.
- A *user* of a write is a word that a path from the write reaches without passing another write (that other
  write included, when it also reads) and that either reads `x20` or `w20`, or is a `BL`, a `BLR` form, a `BR`
  form that is no table jump and no open switch, a `RET` form, or a `B` or conditional branch that leaves the
  function or leads to its start.
- A word *reads* `x20` when the architecture gives it `X20` or `W20` as a source operand (a stored register, a
  base, an index, the kept bits of `MOVK` and `BFM`, both arms of a select, a compared or stored register of an atomic word). A call or jump, `RET X20` included, does not count as a
  read; it is a user by the line above. A `CBZ`, `CBNZ`, `TBZ` or `TBNZ` of `x20` does, also when it leaves the function. A word that the table of effects refuses reads it.

The condition holds when there is at least one write of the site and every user of each of them is a pair call or
a transparent call.

**Row.** `block` (below) comes first. When §4 proves no table kind, `v` does not have the form of §5.3 (a) and (b), `v` and `x` are siblings
and `x20` is set for this call, or `pair` is `loaded` and the pair is not out of *kept memory* (below): `state` `function`, `call` `swift`, `context` `x20`, `pair`, and
`contextAlsoRead` true when `pair` is `loaded` and `x20` is not set for this call. It says:
the branch passes in `x20` the word that stands beside its target; without `contextAlsoRead` it says as well that
nothing else in the function uses that value. It does not say that the callee reads it. A loaded pair out of other memory needs no more: `x20`
is where a context belongs, and the word beside the code in memory is that context, also when the function retains it
before the call or releases it behind. This is how compilers lay out a stored function value, and no proof (§10). The two words are the same values as at their loads, followed as all values are: a
first word that was held over a call in a register that the call does not keep is nothing known, and the row stays as it was. A function with another entry has `otherEntry` rows as before; a `BR` form
that is no tail call by §3 gives its function another entry, so P applies to `BLR` forms and tail calls.

**Kept memory.** A compiler keeps unrelated values side by side only where it keeps the values of a function itself: in its
stack frame, in the context of an async function and in the frame of a coroutine. Words in the stack frame make no pair by the
lines above. A pair is *out of kept memory* when one of these holds for the function `g` that holds the site:

1. `g` *keeps an async context*: it is async (§3, *Async returns*); or a 64-bit `LDR` with an unsigned offset in it reads a pointer
   slot that binds `_swift_async_extendedFramePointerFlags`, as images for systems before macOS 12 do in place of the word of
   §3; or a `B` in a function that keeps an async context leads to its start. Any base counts, since such a function also loads
   the address of its context, or of its parent's, out of memory and out of its frame.
2. The innermost term of the base of a load of the pair is `arg(x22)`.
3. `g` *can be the rest of a coroutine*: a code word gives its address, as in the last part of condition 1 of §5.2; or a `B` leads to its start from a function that can be one, with `arg(x0)` in `x0` before the branch. And the
   innermost term of the base of a load of the pair is `arg(x0)` or a `word`, or nothing is known of the base, as of a joined
   one. The rest of a coroutine gets the buffer in `x0`, and its frame is that buffer or what the first word of it leads to.
   The first part of the coroutine hands out the address of the rest, so a code word gives it; a table or a record names the first part and never the rest, and
   an address that only data gives is none of a rest;
   the linker and the compiler fold equal rests into one body that others branch to.
4. The base of a load of the pair is an address in the frame of `g` of which the flow has lost the number (D §4.2), or nothing is
   known of it and some way leads to the load from a word that is no load, writes the base register and reads `SP` or `x29`, with no other
   write of that register between. A `word` is not nothing known here.
5. Some way from the start of `g` leads to a load of the pair in `g` itself without a word that writes its base register, and that register
   is none of `x0` to `x8`, `x20` and `x22`. Such a function was cut out of others and works on their registers, so nothing is
   known of the memory.

`B` stands for conditional branches too. The functions of 1 and 3 are the least sets that these lines give. The *base* is the
term that the base register of the load holds in front of it, and for a load in a callee that is walked through, in front of it on that walk, so that one
load can have another base at each of the calls that lead through it. A base that holds a number, `zero` included, counts as one of which nothing is known; for an `either` a line holds when it holds for one of its arms, at any
depth. And *a load of the pair* is a load of any arm that is a pair by a
line with `loaded`. The rule asks what is known of the memory and never what the words look like: a pair out of kept memory can be a stored function value that lives over a suspension, and its row
is then as open as it was before v17.

**`block`.** `v` is `load(returned(p, 0), 16, q)`, `p` a `BL` to a stub of `__Block_copy`, and `x0` holds
`returned(p, 0)` at the site. Row: `state` `function`, `call` `block`, `context` `x0`. It needs no other
condition.

**Kind.** `functions(F)` is one more kind of what is passed (§5.2): one of the functions at the addresses `F`.

**What a term gives** as a function value, `Set(t)`, in the flow of the function `g` that holds the word:

| `t` | `Set(t)` |
| --- | --- |
| `address(a)`, `a` the start of a function of F that is no stub and no data word | `functions({a})` |
| `either(f, n, a, b)` | the union of `Set(a)` and `Set(b)` |
| `arg(q)`, `q` one of `x0`–`x7`, `x20`, `g` internal | what is passed to `g` in `q` |
| `returned(p, i)`, the target of `p` a function `h` of F | `results(h, i)` |
| any other | nothing known |

A term with a mark, or built on one, gives nothing known, as in §5.2.

**Passed.** The table of §5.2 gets these lines: `address(a)` of a function, `either` and `returned` give
`Set(t)`; `arg(q)` of an internal `g` gives what is passed to `g`, whatever its kind, as before. An `either`
whose arms are not both function values gives nothing known. `functions` unites only with `functions`; with any
other kind, or with more than 64 addresses, the result is nothing known.

**Results.** `results(h, i)` is the union over the exits of `h` of `Set` of the term in `x`i there. It is
`functions` or nothing known. An exit is

- a `RET` form;
- a `B` or conditional branch that leaves `h` for the start of another function `h'` of F, which gives
  `results(h', i)`. A branch to the start of `h` itself gives nothing to the union.

It is nothing known when `h` has another entry (§3), has any `BR` form, has a branch that leaves it for a stub or
for an address that is no function start, or can run past its last word (a last word that is no `RET`, `B` or
trap). A trap gives nothing to the union. `h` need not be internal.

**Least solution.** `passed` and `results` are solved together: every internal function and every `results`
begins without an answer; what has none gives nothing to a union; this is repeated until nothing changes. What
has no answer at the end is nothing known, also as one arm of an `either`.

**Site.** `v` is `arg`, `returned` or `either` (with at most an `IA` mark, which `Set` disregards at the site
only). The row is *closed* when `Set(v)`, with the mark left out, is `functions(F)`: `targets` is `F`, ascending,
`closed` true. Otherwise `closed` is false and `targets` is empty. The *leaves* of `v` are `v` itself, or the
arms of its `either`s, in the order `a`, `b`, depth first. `openReason` is that of the first leaf whose own `Set`
is nothing known, and `candidateUnknown` when there is no such leaf:

| `openReason` | Leaf | `openDetail` |
| --- | --- | --- |
| `notInternal` | `arg(q)`, `g` not internal | the number of the lowest condition of §5.2 that fails |
| `callerUnknown` | `arg(q)`, `g` internal | the lowest address of a call of `g` whose own contribution is nothing known or another kind; left out when there is none |
| `resultUnknown` | `returned(p, i)` | `p` |
| `candidateUnknown` | a leaf of another kind (`zero`, `load`, `stack`), or no leaf is nothing known and the union has no element or more than 64 | none |

**Which rows.**

- P or `block` applies: the row of §3.4. When `v` is `arg`, `returned` or `either` it also has `targets`,
  `closed`, and `openReason`/`openDetail` when open.
- Neither applies, `v` is `arg`, `returned` or `either`, and the row would be closed: `state` `function`, with
  `targets` and `closed` true. When each function in `targets` takes no context, `call` is `unstated` and
  `context` `none`: what `x20` holds does not matter for this call. Else, when at least one takes a context and the form is not `blraaz`, `blrabz`, `braaz` or
  `brabz`, `call` is `swift`, `context` `x20` and `contextBy` `targets`, with no `pair`; such a row is a
  **context row**. Else `call` is `unstated` and there is no `context`.
- Neither applies, the row would be open, the form is `blr` or `br`, `v` is an `arg(q)` without a mark and **every caller
  states the pointer** (below): `state` `function`, `call` `unstated`, `complete` true, `basis` `arguments`, `targets`
  and `symbols`, no `closed` and no `context`.
- Neither applies and the row would be open otherwise: the row stays as §4 and §3.1 say (`untracked`, `noTable`).

Every caller states the pointer of `arg(q)` of `g` when `g` is internal, `q` is a register of §5.2, and each call of
`g` has in `q` a term that is, or is an `either` whose arms are all: an `import(s)` with `s` fixed (§5.3); the address
of a function of F that is no stub and no data word; or `arg(q')` of the caller, for which the same holds. A term with
a mark or a `word` in it states nothing, nor does anything else. A mark is that of an `AUT` word (§3): a pointer that a
caller signs has none, since a `PAC` word drops it, and states what it was signed from. A circle of callers adds nothing of its own.
`symbols` lists the `s`, ascending, at least one, and `targets` the functions; the two together hold at most 64.
Without a symbol the row is that of the sets above. A row with `symbols` says nothing about `x20`: what an import
reads of it is not known here.

`basis` is `arguments` when `closed` or `complete` is true and a leaf of `v` is `arg`, `returned` when `closed` is true and
none is; else left out. `function` rows stand after the lines of §4 that prove a table kind, and before
`indicated` and `unknown`. A `convention` row stays.

A context row says: at least one function in `targets` has a way from its start on which it reads what `x20`
held there, so the word in `x20` at the branch is an argument of the call. It does not say that every function
in `targets` reads it, that the function reached at run time does, or that the word is the second word of a
function value: it can be a method's receiver.

A context row also has `contextFrom` when `x`, the term that `x20` holds, is not a sibling of `v` and is one of:
`arg(x`i`)`, `i` 0 to 7, or `stackArg(d)`: `argument`; `arg(x20)`: `ownContext`; `load`, or `word(p, i)` when the
base register of the load `p` is neither `SP` nor `x29` and holds no `stack(d)`: `loaded`;
`object(T)`: `new`. It is left out for every other term. It says where this function had the word from, not
what the source called it.

**Where the context comes from.** A `function` row with `pair` `loaded` has `contextSource`: `at`, the load that gave `x20`;
`offset`, that of the word from the base of the load, left out when the instruction does not state it; and `root`, with the
fields of §5.3, and `loads`, for the base. A base without a source gives `contextSourceReason` `baseUnknown` and no `root`. Where `x20` holds a select or the meet of two
words (`pair` from the arms), there is no one load: the row has `contextSourceReason` `twoSources` and no `contextSource`.
The row says that the two words stand side by side and are passed as code and context, not that a type declares them one value.

**Refusal.** A row with the `reason` `untracked` or `noTable`, and a `function` row with `closed` false, has `refusal`. It says why
the call has no pair, no closed set, or neither, by the first of these that applies. It is found when the row is
decided and changes no other key.

| `by` | When | `at` |
| --- | --- | --- |
| `targetUnknown` | the target register holds nothing known | none |
| `contextNotSet` | `v` and `x` are siblings, by the line `loaded` only in a pair out of kept memory; `v` does not have the form of §5.3 (a) and (b), but `x20` is not set for this call | the lowest write of the site, a write of `x20`, that has a user which is neither a pair call for the same `v` and `x` nor a transparent call, or from which a way reaches a data word; none when a way from the start of the function has no write |
| as `openReason` | `v` is `arg`, `returned` or `either`, with at most an `IA` mark: why its set is not closed, by the table above. That there is no pair is not said here | below |
| `noSibling` | `v` is a `load`, a `word` or a `stackArg`, and `v` and `x` are no siblings by the table of this section. It does not say what `x20` holds: two words that are loaded side by side from the frame are no siblings by that table either | the load of `v`, `p`; none for a `stackArg` |
| `noRule` | any other `v`, for which this section has no rule, such as a `code`; and siblings where `v` has the form of §5.3 (a) and (b) | none |

With `notInternal`, `condition` is the number that `openDetail` gives, and `at` is, for condition 1, the lowest pointer slot that leads to the function or to a
record of it, else the lowest `ADR` that does, and none when it is only declared or given in another way; for condition 3, the lowest word outside the code that leads to it;
for condition 5, the lowest branch to it that is in no function or in one with another entry, and none when nothing branches to it. Conditions 2, 4 and 6 have no
place. With `callerUnknown` and `resultUnknown`, `at` is what `openDetail` gives, and is left out with it. In a row with
`openReason`, `by` is the same or `contextNotSet`.

**What a closed set says.** It may hold a function that no path really passes; it never lacks one. A consumer
must not infer a signature from one member.

### 5.5 Ways into a shared call

Compiled code often ends several paths in one call: each loads the table of its own type, and the last words are shared.
Where the paths meet, §3 keeps a term only when all of them have it. This section looks at each path by itself.

It applies to a row that is `unknown` with the reason `untracked`, when every row is worked out. In this section a row whose `v` is joined (§3), that of a site and that of a way, counts as such a row whatever else it says.
A row with a joined `v` that this section does not prove stays as it was.
It changes no flow, no fact of
§5.1 to §5.4 and no other row, and nothing that it finds is evidence for another row. It is no part of a reading under an assumption (§8.1).

**The place.** *Blocks* are the instruction blocks of the flow, and *edges* those of §3: a fall-through, a direct branch, a
case of a table jump or of an open switch. From the block of the site go back along the edges while a block has exactly one
block with an edge to it. The first block that has more is `M`; the blocks from `M` to that of the site are the *chain*. The
blocks with an edge to `M` are its *ways*; two edges from one block are one way. Nothing is found when

- there is no such `M`, the chain has more than 12 blocks or a block twice, or `M` has more than 16 ways;
- a block of the chain is the first of the function;
- a block of the chain, or a way, is not reached from the first block along the edges;
- the function has another entry (§3); or
- the pointers of the image were not all read, or a pointer slot of the image, or a signed 32-bit word outside the code words
  taken as a distance from its own address and from nothing else, leads behind the start of the function (§3): something that this flow does not see could enter there. The words are those
  that §3 names, and those of the pointer slots too.

**Each way.** The state that the flow passes from the way to `M`, when nothing changes any more, runs through the chain up to
the site by the rules of §3. The row is then worked out by §4 to §7 as if the site had been reached with that state.
Whoever reaches the site came into `M` last by one of its ways and then ran these words, so a statement that holds for every way holds.

**Ways behind a way.** A way whose row is `unknown` with the reason `untracked` is looked at once more from further back. From its block,
which counts itself, go back as above to the first block `M'` with more than one block with an edge to it. The blocks from `M'` to that of the way stand in front of the chain,
and the ways into `M'` take the place of the way: the state that passes from each of them to `M'` runs through the longer chain up to the site.
This repeats for each of them that is again `unknown` with that reason. Whoever passed from the way to `M` came into `M'` last by one of its ways, so the statement above holds for them too.
What is said above of a chain, its first block and the blocks that are not reached holds for each longer chain: at most 12 blocks, none twice. All ways that remain
count together, at most 16. Where one place is refused, or one way is in the end not `proven`, the row stays as it was.

**The row.** It becomes `proven` when it is `proven` for every way, with one `table`, one `offset`, one `discriminator`, and
`record` in all ways the same or in none. Otherwise it stays as it was. It then has:

| Key | Value |
| --- | --- |
| `targets` | those of all ways, ascending and each once |
| `closed` | true when it is true for every way, else false |
| `openReason` | when `closed` is false: that of the ways that are open when they have the same one, else `waysDiffer` |
| `basis` | that of the ways when they have the same one, else `ways` |
| `base`, `bases`, `baseSymbol`, `baseReason`, `exact` | when all of these are the same for every way, as there; else only `baseReason` `waysDiffer` |
| `convention`, `conventionReason` | one `convention` that is the same for every way; else, when the row had a joined `v` and a `convention` as it stood, that one; else one `conventionReason` that is the same for every way; else neither, when no way has one of the two; else `conventionReason` `waysDiffer` |
| `role` | when `conventionReason` is `waysDiffer` and every way has a `convention` with this one `role` |
| `loads` | when they are the same for every way, else left out |
| `self`, `errorCleared`, `errorTested`, `tailCall`, `signed` | what the row had |
| `ways` | one object for each way, ascending by `at`, the address of the last word of its block. It has each key of this table but `role`, `self`, `errorCleared`, `errorTested`, `tailCall` and `signed` that is not the same for every way, with its value there. The base keys count as one here: where one of them differs, each way has all that it has. So do `convention` and `conventionReason`, and `closed` and `openReason`. A way that stands behind others has `then`: the address of the last word of each way that it took the place of, and of no other block, in the order in which they run. Ways with one `at` stand in the order of `then`, compared word by word as numbers; only where one list is the beginning of the other does the shorter stand first, and none counts as the empty list |

**Limits.** This section counts its work by itself, from 0. When it meets a limit, or the document with its rows and the `likely` of
`calleeKeepsFrame` and `brIsTailCall` is over one, every row stays as it was, its `likely` included.

## 6. Targets, closed and open

**Export trie.** It is the data of the first load command that is `LC_DYLD_EXPORTS_TRIE` (`0x80000033`, file offset
u32 at 8 and size u32 at 12) or `LC_DYLD_INFO` or `LC_DYLD_INFO_ONLY` (`0x22`, `0x80000022`, at 40 and 44). A size of
0 at an offset inside the file is a trie without names. The root is at 0. A node is a ULEB128 size, that many bytes of an export when it is not 0, a
u8 number of children, and for each child a label that ends with a zero byte and the ULEB128 offset of its node.
An export is, within its size, ULEB128 flags and then: with the flag 8 a re-export, which has no address here; with the flag 16 the two
offsets, ULEB128 from `imageBase`, of a stub and its resolver; else one such offset, which is no address of the image when the low two bits of
the flags are 2. Each node is read once. The trie is declined as a whole when the command is shorter than its
fields, the data lies outside the file, a node is reached twice, a ULEB128 has more than 10 bytes or passes 2^64, or a
number or a label runs past its end, or an export past its size. Each byte of the trie counts as one value of work (M §3.1).

A class `C` is **exported** when the export trie has a name at the address of its descriptor, its metadata, or
its metadata accessor. Without such a command, or when the trie is declined, every class is exported, and
condition 4 of §5 fails. The **family** of `K` is `K` and every class of the image whose S `chain` holds `K`.

**Candidates.** For `table` `class` with a `base`: the slot at `offset` of every table of the kinds `class` and
`runtimeClass` of each class of the family, or of the base alone when `exact`. For `valueWitness` with an exact
struct or enum: the slot of the stated table. For `protocolWitness` with
`basis` `address`: the slot of the stated table. For the bases of §5.2, those of every element of the set, each by itself: a class as with a `base` that is it, a struct or enum its stated table, a witness table its slot. Otherwise there are none.
An element *gives its candidates* when none is missing: a class for `table` `class`, when it and, if it is not exact, each class of its family has a table of the kind `class` or `runtimeClass` with a proven `function` or `import` at `offset`;
a struct or enum for `valueWitness`, when it is exact and its stated table has a proven one there; a witness table, when its slot there has one. A class gives none for `valueWitness`: its table is one of the runtime's. `targets` lists, ascending and each once,
the `function` of each candidate, then the `symbol` of each import.

**Closed.** `closed` is true only when the first matching reason below does not exist. `openReason` is it.

| Reason | When |
| --- | --- |
| `baseUnknown` | `table` is `class` or `valueWitness` without `base` and `bases` |
| `runtimeTable` | `basis` is `runtime`, or `passedTable` with `witness`; or any table of the candidates is `provisional` or `runtimeClass`, or is that of a struct or enum that is generic or has the trait `foreignInitialization` (M): of a type that comes from C the runtime keeps one metadata record for all images that carry one, and it need not be this image's |
| `outsideImage` | the base is of another image; or a candidate is an import |
| `candidateUnknown` | there is no candidate; or an element of a set of §5.2 does not give its candidates; or a table of the family is `unknown`, or lacks a proven `function` or `import` at `offset` |
| `hierarchyUnknown` | the base is not exact, and some class table of S is `unknown`, has `chainBroken`, or ends outside with an `outside` that is neither an imported symbol nor begins with `So`; or S's `sections` do not show that every type was read: `__swift5_types` or `__swift5_types2` has a `declined`, or `read` below `records` |
| `exportedClass` | the base is not exact, and a class of the family is exported |

For a set of §5.2 the base is not exact when any element is not, and it is never of another image.

So a class call with a base that is not exact is closed only when no class that descends from it has a name that
another image can link to. A stripped file does not say `final`, `open` or `public`: without that proof it is
open. An executable or library that exports its classes, a public class that nothing subclasses included, is
open. A witness call with `basis` `address` reads one table of this image and is closed unless that table is
provisional; a conformance that another image declares is another table and cannot be at that address.

## 7. Self, error and record

- `self` is true when `table` is `class` and `x20` at the site holds the term that the table was taken from: `u`
  of an isa load, `t` itself for the bases `receiverType` and `passedType`. Otherwise it is left out. That does not say that the call has no self.
- `errorCleared` is true when `x21` holds `zero` at the site.
- `errorTested` is true for a `BLR` form when a 64-bit `CBZ` or `CBNZ` of `x21` stands after it in its block, or ends it,
  with no call, no data word, no refused word and no word that writes `x21` between.
- `record` is `async` or `coroutine` when `v` is a `code` term. An async function is called by a jump, since its
  caller ends there, and a coroutine by a call: `async` for a `BR` form, `coroutine` for a `BLR` form. The key is left out for every
  other target: this model does not say that a call is synchronous.

Neither error key says that the callee throws.

## 8. Document

```
document  kind! schemaVersion! model! flowModel! slotModel! metadataModel! functionModel! image! counts! calls!
call      address! function! form! state! tailCall reason refusal pair call context contextAlsoRead contextBy contextFrom table basis offset base bases baseSymbol baseReason exact loads
          jumpTable targets symbols closed complete openReason openDetail convention conventionReason role metadataFrom metadataFromReason contextSource contextSourceReason record self errorCleared errorTested discriminator signed symbol target ways likely
ways      at! and keys of a call (§5.5)
signed    key! constant! address! constantReason addressFrom
addressFrom  offset! root! register slot address index loads!
likely    assumption! and keys of a call and at asyncContext importedAccessor (§8.1)
asyncContext  slot! load! value!
convention  role! origin! stackSize register! metadataFrom! kept!
metadataFrom  root! register slot symbol function address index at loads!
contextSource  at! offset root register slot symbol function address index loads
kept      value! slot! stores! load!
refusal   by! condition at
load      address! also kind! offset!
counts    sites! outsideFunctions! state! reason! table! closed! open! function! functionClosed! functionOpen! functionComplete! ways likely signed
```

| Key | Value |
| --- | --- |
| `calls` | one object for each site, ascending by `address` |
| `loads` | the loads of `v`'s term, the innermost first, for every row whose `v` has one, and left out of a row whose `ways` differ in them; the loads of `mask` and of `half` are not listed. `address` is where the load stands, and for a load with several (§3, *Joined loads*) the lowest of its addresses, with the others in `also`, ascending; otherwise there is no `also`. `kind` is `slot` for the load that gave `v`, or gave the record of a `code` term; in a `proven` row, `isa` for the load that gave `t` when `table` is `class` and `valueWitnessTable` for it when `table` is `valueWitness`; else `load` |
| `table`, `basis`, `offset`, `targets`, `closed` | of a `proven` row; the first three also of an `indicated` one, the last three also of a `function` row (§5.4). `targets` is written also when empty. The base keys of §5 are of a `proven` row, too |
| `symbols` | of a `function` row where every caller states the pointer and one states an import (§5.4): the names, as `symbol` writes them |
| `complete` | true, and no `closed`, in a row with `symbols`: every pointer that reaches the call is one of `targets` or `symbols`. A weak import can be missing at run time; the pointer is then zero |
| `tailCall` | true for a `BR` form that is a tail call (§3), in every state but `otherEntry` rows |
| `jumpTable` | the address of the table, of a row with the `state` `jumpTable`, which is that of a table jump. Such a row has only `address`, `function`, `form`, `state`, `jumpTable` and `targets`, and no error keys. `targets` are here the addresses that the cases lead to, ascending and each once |
| `openReason` | when `closed` is false |
| `refusal` | of a row with the `reason` `untracked` or `noTable` and of a `function` row with `closed` false (§5.4) |
| `contextAlsoRead` | true in a `function` row of a loaded pair in which `x20` is not set for this call (§5.4): the function also uses the word in `x20` otherwise. Else left out |
| `pair`, `call`, `context`, `openDetail` | of a `function` row, §5.4. `pair` is `arguments`, `stackArguments`, `loaded` or `returned`, and is left out of a context row; `call` is `swift`, `block` or `unstated`; `context` is `x20` for `swift`, `x0` for `block`, and for `unstated` `none` when no target takes a context, else left out. `openDetail` is a number for `notInternal` and an address otherwise |
| `contextBy`, `contextFrom` | of a context row, §5.4: `targets`; and, when known, `argument`, `ownContext`, `loaded` or `new` |
| `convention`, `conventionReason` | §5.3, one of the two in each row whose target has the form of (a) and (b) there, whatever proves it. A row with the `state` `convention` has `table`, `offset` and `loads` too, and no `basis`, `targets`, `closed` or base keys |
| `ways` | of a row that §5.5 proves, which is how such a row is known |
| `role`, `metadataFrom`, `metadataFromReason` | `role` also of a row with `ways`, §5.5. Of an `indicated` row, §4: the witness, by its role of §5.1, whose function offset `offset` is, and where the metadata came from |
| `contextSource`, `contextSourceReason` | of a `function` row with `pair` `loaded`, §5.4 |
| `slot` of `kept` | the distance `d` from `SP` at the entry of the function, a signed number |
| `bases` | §5.2; more than one descriptor |
| `image` | as S writes it, `pointers` included: with `declined` there, no pointer of the image was read |
| `reason` | of a row that is neither `proven`, `convention`, `function`, `indicated` nor `jumpTable`. In an image whose `pointers` have `declined` it is `pointersNotRead` in every such row, whatever it would be otherwise: the call was not looked at with the tables of the image |
| `discriminator` | of a row whose branch takes its modifier from a register: the constant `k` of a modifier `blend(a, k)` of the branch |
| `signed` | of every row whose branch authenticates, in every `state`, §8.2 |
| `counts.signed` | from each `key` that occurs in `signed` to an object from each `form` that occurs with it to its number of rows; left out when no row has `signed` (§8.2) |
| `counts.sites` | the number of rows |
| `counts.outsideFunctions` | indirect branches among the code words (§5) that are in no function |
| `counts.state`, `counts.reason`, `counts.table` | objects from each value that occurs to its number of rows, `counts.table` of the `proven` rows only |
| `counts.closed`, `counts.open` | `proven` rows with `closed` true and false |
| `counts.function` | from each `call` that occurs to its number of `function` rows, except that a context row counts under `swiftContext` and not under `swift` |
| `counts.functionClosed`, `counts.functionOpen` | `function` rows with `closed` true and false |
| `counts.ways` | rows with `ways`, left out when it is 0 |
| `counts.functionComplete` | `function` rows with `complete`, which are in neither of the two |

A row has the error keys in every state but `jumpTable`, and a row with `otherEntry` has only `address`, `function`, `form`,
`state`, `reason` and, for an authenticating word, `signed`. Lines are as in S §7, with `row` `image` and `call`.
Limits are those of M §3.1, an item being an element of any list.

### 8.1 Likely

Some rows are `unknown` only because one thing is not proven that compiled code nearly always keeps. What they would say is
given apart, in the key `likely`, under a named assumption: `calleeKeepsFrame`, `brIsTailCall`, `calleeKeepsSpills`, `storesKeepSpills` or `contextKeepsTables`. A `likely` is no proof. No statement outside a `likely` rests on
one: the document without the keys of the name `likely` is the document of a reader that does not know them, byte for byte. It
is never evidence for another row, in this document or in another, and a consumer that learns that an assumption does not hold
withdraws every `likely` of that assumption at once. `storesKeepSpills` contains `calleeKeepsSpills`, and that contains `calleeKeepsFrame`: whoever
withdraws those of one withdraws those of each that contains it. `contextKeepsTables` contains none and is contained in none.

**They never meet.** A row has at most one `likely`: `calleeKeepsFrame` gives none to a row with the reason `otherEntry`,
`brIsTailCall` gives one to such rows only, `calleeKeepsSpills` gives one only where the first gives none and §5.5 proves nothing, and `storesKeepSpills` only where all of these give none. `contextKeepsTables` comes last, and gives one only where none of the others does.

`counts.likely` is the number of rows with a `likely`, of all assumptions, left out when it is 0; in every other count they
are what their row states.

**Limits.** Each assumption is by itself. When its own reading meets a limit, which counts from 0 for it, none of its rows has a
`likely`, and those of the others are not touched. The keys are then put on the rows one assumption at a time, `calleeKeepsFrame`
first, then `brIsTailCall`, then the rows of §5.5, then `calleeKeepsSpills`, then `storesKeepSpills`, then `contextKeepsTables`: when the document with them is over a limit, that assumption's keys are taken off again. So the only way in which one
bears on another is that a later one is left out when the document holds its keys alone but not those of all.

**`calleeKeepsFrame`.** A call can lose more than version 11 of the static data saw: a function on its way writes its caller's frame, or replaces a
register of `x19` to `x28`, without the signs that version 11 looked for. That can be only because the distance of a store, or the way of a `BR`,
is not known, where the store stays in the function's own frame. What is lost so is given apart, under the assumption:

> no function on the way of a call writes its caller's frame or replaces `x19` to `x28`, except where
> the rule of version 11 already sees it.

The assumption is not checked, and it can be false: code written by hand, a nested function that leaves `sp` where it was, and an
outlined function break it.

**The second flow.** With the assumption a call loses every slot when a word is refused, as before, or when it loses every slot
without the assumption and one of the functions that rule 2 of D §4.3 has for the registers (the target and those that it goes on
to) stores with the stack pointer as the base and none of its words writes the stack pointer; and a register is not lost
because of what is replaced behind another branch or a conditional one. All else is as before. Only the functions are read a second
time whose flow asks for a call that loses other registers or slots then, those asked for in a callee that it walks included. They
start without the second runs of §3, whose condition is asked again with the new rows; what the flow of every other
function gave stays. Then the other entries of §3, and §5.2 to §5.4, are worked out again with both, and with them each row that is `unknown`
in the document. A row with the reason `pointersNotRead` or `otherEntry` has no `likely` of this assumption.

A row that is then in another state than `unknown` is given beside the unknown one: that row stays as it is and has one more key,
`likely`, an object of `assumption`, of `state`, `reason`, `refusal` and `conventionReason` as the new row has them, and of each other
key of the new row that the unknown one does not have, with its value. When both have another key than these with different
values, there is no `likely`. A row in any other state has none: not an `indicated` one that would be `proven`, and not
a `proven` one that would state more.

**`brIsTailCall`.** A `BR` that no rule of §3 takes makes every row of its function `otherEntry`, since it could go back
into the function.

> A `BR` that stands after the function gave its frame back leaves the function.

The assumption is not checked, and it can be false: a jump through an address that is loaded from memory or passed by the
caller can lead back into the function, as code written by hand may do. It is asked of a function of F whose other entries are all such
`BR`s: none by a branch or a constant target behind its start, and none by an exception handler. Every one of those `BR`s must
meet all of the following, or no row of the function has a `likely`:

1. On every way from the first word to the `BR`, `x29` and `x30` were each stored while they held what they held at the start,
   and were then loaded by 8-byte loads from the place where they were stored. A function that stores them nowhere has no
   frame, and does not qualify.
2. On every way, `SP` at the `BR` holds what it held at the start.
3. Every word of the function has a way from its first word, but padding (`NOP`), traps and data words: what nothing else
   reaches, a `BR` may go to.
4. The function did not compute the address in the register of the `BR`. On every way, the last word that wrote the register
   is an 8-byte load that does not change it as its base, a `MOV` from a register for which the same holds, or an authentication of the register itself; or no word
   wrote it and it is an argument or context register (`x0` to `x8`, `x20`, `x22`). A call replaces `x0` to `x18` and `x30`. A
   sum, a difference, an `ADR`, `ADRP`, `CSEL` or anything else as the origin disqualifies: the target of a switch is such a
   sum, and a case that is reached both by the `BR` and by a branch meets condition 3.
5. No pointer slot of the image resolves to an address inside the function other than its start, and the pointers of the image
   were all read, as *closed inside* (§3) asks: a table of labels in the data says that a `BR` can land there.

The ways are those of fall-through, direct branches and the cases of table jumps and open switches. `SP` and `x29` are
followed by `ADD` and `SUB` with a constant and by the write-back of loads and stores; any other write makes them unknown.
`PACIBSP` and its like, the two words that set and take out the mark of an async frame in `x29`, and `MOV X29, X29` leave the
value what it was. A word that the table of effects refuses makes all unknown.

A store that overlaps the place of a saved word forgets that word. The store can go through `SP`, `x29` or a **copy**:
another register that a 64-bit `ADD` or `SUB` with a constant, or a 64-bit `MOV`, wrote from `SP`, `x29` or a copy, and that
write-back by a constant moves along. Any other write of the register ends the copy, and so does a call for `x0` to `x18` and
`x30`. Where two ways give a copy different places, or only one of them gives one, its place is unknown. A store through `SP`,
`x29` or a copy whose place is unknown, or with an offset that is not a constant, forgets every saved word. A store through
any other address is taken to lie outside the frame (§10). Only `SP` and `x29` count for where the words are stored and
loaded again.

**Compiled truth.** `sources/TailCalls.swift` of the fixtures was written to give rows with this `likely`: its functions
hold a page and an `ADD` immediate, formed apart, whose sum lies inside the function. Since model v20 the page does not reach
that `ADD` (§3, *closed inside*), so the seven rows are stated outright, at `-O` for arm64 and arm64e, and the tables test holds
them against the unstripped twins: three name a target or a value witness's role, one more a slot of an open class set, none
is wrong, and three name nothing (a C function pointer, and an arm64 receiver that is not proven). The compiled images still
have eight rows with this `likely`, none at a call through a table that the truth describes.

**The row.** Each function is read by itself: its `BR`s are taken as tail calls and its number is no other entry, and what the
rest of the image says, of callers and targets too, is what it was. A row that is `unknown` with the reason `otherEntry`
stays as it is and has one more key, `likely`, an object of `assumption`, of `state`, `reason`, `refusal` and
`conventionReason` as the row so read has them, of each other key of that row that the unknown one does not have, and of `at`,
the addresses of the `BR`s taken so, ascending. A row that stays `unknown` has a `likely` only where it then states a key of
the call besides `state`, `reason`, `refusal` and `conventionReason`, as `tailCall` of the `BR` itself.

**`calleeKeepsSpills`.** A function that hands out the address of an object of its frame loses, at every later call, each slot that ends above
that address (D §4.2): the callee could write past the object. Compiled code keeps value tables in such slots, and a callee writes only the object.

> No function on the way of a call writes its caller's frame or replaces `x19` to `x28`, except where the rule of version 11
> already sees it; and a call leaves every *spilled table* of the frame as it is, although the address of something at or below it went out,
> unless the call is handed its bytes.

A spilled table is an 8-byte slot of the frame that holds the term `load(m, −8)` or `load(load(m, −8), o)`, for any `m` and `o`.
A call is *handed the bytes* of the slot at `d` when one of `x0` to `x7` or `x20` holds a frame address of at most `d` and more than `d − 40`. An address in `x8`,
or one without its number (D §4.2), does not count: `x8` is a scratch register at most calls, and an address without its number is what paths that disagree leave in a register. Either can be the address of
a buffer that reaches the slot. That a callee does not write a slot whose table is used again after the call is the assumption, and it is not checked.

The flow is that of `calleeKeepsFrame`, and with it, where a call of the function whose flow is walked, or of a callee that it walks through, makes the slots above the
lowest address that went out unknown, the spilled tables stay whose bytes that call is not handed. Nothing else changes: a store through an address that is not known forgets them as before,
and so does a call that loses every slot, one that can write through the `x29` it is given included. Where the lowest address is below every slot because an address moved
(D §4.2), a later call spares the spilled tables all the same. A slot with any other term, a metadata address included, is lost as before. The functions read again are those
of `calleeKeepsFrame` and those whose flow asks for a call that loses a spilled table otherwise. A row gets its `likely` as there, and none where the reading of
`calleeKeepsFrame` gave one, also when those keys were taken off for a limit. When that reading met a limit itself, this one gives nothing.

The assumption is not checked, and it can be false. A callee can write the slot through an address that it got earlier, or that it finds in memory. The compiler
can use the slot of a value that is no longer needed for something that a callee writes. An existential container that is passed `inout` is the case to know: the callee can
put a value of another type into it, and with it other metadata at offset 24 and another witness table at offset 32. Metadata and witness tables are
therefore no spilled tables. But a function that loads a value table through the metadata of the container, keeps the table in its frame and uses it again after the call
has a slot that the callee does not write and that no longer belongs to the value: the row then names the table of the old type, which is the table that the code calls through.

**`storesKeepSpills`.** A store through an address of which nothing is known makes every slot above the lowest address that went out unknown (D §4.2): it could
point into the frame. In compiled code it is nearly always an address in the heap, or in an object that the function was given.

> What `calleeKeepsSpills` says holds; and a store through registers that hold nothing that the flow knows to be an address of the frame writes no spilled table.

The flow is that of `calleeKeepsSpills`, and with it, where such a store of the function whose flow is walked, or of a callee that it walks through, makes the slots above
the lowest address that went out unknown, the spilled tables stay. The address counts as known to be of the frame when the base is `SP` or `x29`, or when the base or an offset register
holds `stack(d)` or an address of the frame without its number: such a store forgets what it did. A store here is a word that the table of effects calls a store or an update,
exclusive stores and atomics that load and store included; pairs, vector and structure stores and stores that write their base back are among them. A word that the table refuses forgets what it did.
The functions read again are those of `calleeKeepsSpills` and those whose flow asks for a store that loses a spilled table otherwise. A row gets its `likely` as there, and none where the reading of
`calleeKeepsFrame` or of `calleeKeepsSpills` gave one, also when those keys were taken off for a limit. When one of these readings met a limit itself, this one gives nothing.

The assumption is not checked, and it can be false. The function can have put an address of its frame into memory and have read it back, or got it back from a call: the flow then knows nothing of it, and a store
through it can reach the slot. An `inout` value or a buffer whose address goes through an object is such a case, and so is an address that is computed with an index into a buffer of the frame and that the flow lost. The row then names the table that was in the slot before.

**Why such a slot is rarely written.** This is an argument and no proof, and no row rests on it. What these two assumptions keep is the pointer to a value witness table, or a function that was loaded from
one. No value of the Swift language has such a pointer as a field: the runtime puts it in front of the metadata, and code loads it from there when it needs it. So a slot of the frame that holds one is a register that the
compiler saved, whose address it gives to nobody, and it takes for granted that no other store reaches such a slot. Where the assumption is false, the program wrote outside of the object that it had an address of, or the code was not written by a compiler.

**`contextKeepsTables`.** The compiler cuts an async function into parts, one behind each place where it can wait. What a later part needs, an earlier one stores in the async context of the
function. Value tables, and witnesses loaded from them, are kept so. The flow of §3 ends with the part.

> A spilled table in the async context of a function is changed by nothing but stores of the parts of that function at known places of the context. Each part has the context that the parts
> that lead to it had, and is entered only from these. A call that returns leaves `x22` as it was.

*Parts.* The parts are the functions of F that are an element of `asyncEntries`, `asyncReturns` or `asyncContinuations`: entry, return and continuation parts. When a function is in two of the
lists, no row of the image has a `likely` of this assumption. Part A **leads to** B when B is a return or a continuation part and a word of A states the address of B's start, or when a direct
or conditional branch of A goes to the start of B, whatever part B is. The ways into B are **not known** when the pointers of the image were not all read, when a pointer slot resolves to its start, when a function that is no part has such a word or branch, when
§3 finds another entry of it, when a `BL` of any function goes to its start, or when such a word or branch is in code of no function.
A word of a function states an address as *closed inside* (§3) has it: a use of any kind that D §4.5 has, an `ADR`, or an `ADRP` with a 64-bit `ADD` of an immediate that its page reaches. The uses alone are not enough, since D gives none for a function that a `BR` can enter in a way that it does not see. In code of no function,
each `ADR` states its address, and each `ADRP` there with each 64-bit `ADD` of an immediate there states their sum. Where F finds the parts, a list of 32-bit distances, is no pointer slot.

*Own context.* `context(k)` is the address `k` bytes into the async context of the function. In an entry or a continuation part `x22` holds `context(0)` at the start. In a return part it holds the context of the function that was
called; a 64-bit load at 0 from it, before `x22` is written and by `x22` or a register that it was moved to, gives `context(0)`; on `arm64e` the load alone gives nothing known, and an `AUT` of its register behind it gives `context(0)`. `ADD` and `SUB` of a constant move `k`. A register move, a store to the
frame and a load from it carry the term. Where paths have different `k`, or only some of them have such an address, or a word computes another address from it, the term is *in the context*, without a number. A `BL` or `BLR` leaves `x22` what it was, whatever term that is, in this reading only; §3 says otherwise for the others.

*Slots.* A slot of the context is the 8 bytes at a `k`, with a spilled table as its term: `load(m, −8)` or `load(load(m, −8), o)` where `m` is `metadata(T)` in the sense of *Joined loads* (§3), joined terms included. A 64-bit store of such a term at `context(k)`, also one of the two of a pair, sets the slot.
Any other store that covers a byte of it, by its base at `context(k)` and its size, makes it nothing known, and a store does so for every slot when its base or offset register is in the context without a number, or when its base is `context(k)` and its offset is a register. A 64-bit load at `context(k)` gives the term of the slot. A word at which D §4 takes everything for unknown does that to every slot, too. Every other store leaves the slots:
that is the assumption. What makes a term in a register nothing known because a load or a call runs again (§3) does so in a slot, too. A callee that the flow walks through takes part in all this.

*Slots that go out.* When, in any part, one of `x0` to `x7` or `x20` holds `context(d)` at a `BL`, `BLR` or a way out of the part, no slot at a `k` from `d` to less than `d + 40` is ever set in the parts that are joined with it: by *leads to*, in either direction and over any number of parts, but not over a way into an entry part, which starts a context of its own. An async return is a way out here, too. The same goes for the slot at `d`, and for no other, when `context(d)` is stored anywhere from a register other than `x22`. An address in the context without a number does not count,
and neither does `x22` itself.

*From part to part.* The slots at the start of B are the meet, as at any place where paths meet, over every part that leads to it, and there over every way out: each `BR` form, each direct or conditional branch out of the part, and each `RET`, but not an async return (§3). An entry part, and a part
whose ways in are not known, starts with no slot, whatever else leads to it. Everything else at the start of a part is as §3 says. The parts are read again until nothing changes, at first without the parts that were not read yet. A part is reached when it is an entry part, when its ways in are not known, or when a part that is reached leads to it. One that is not reached starts with no slot, whatever leads to it, and passes on what it stores like any other: parts that lead only to each other are such parts.
Parts joined in the sense of *Slots that go out* that are more than 64, or that have more than 512 slots at one place, give no row.

*The row.* A row of a part that is `unknown` with the reason `untracked` or `untypedTable`, and that no other assumption gives a `likely`, is worked out again by §4 to §7, but not §5.3 and §5.5, with the term that this reading has for its `v`. When that gives the state `proven` with the `table` `valueWitness`, the row has the `likely`, with the
keys as under `calleeKeepsFrame`, but for two things: it has `loads` of its own, which can differ from those of the row, and no `convention` and no `conventionReason`. `asyncContext` lists the loads from a slot by which `v` or its table came in the part of the site: `load` is the address of the load, `slot` is `k`, `value` is `target` or `table`; ascending by `load`. What a load takes from a slot came by that load alone: how the value came before it was stored is not listed, in the same part neither. A row for which it would be empty has no `likely` of this assumption. `importedAccessor` is true when the metadata is that of a symbol of another image (`baseSymbol`), and is left out otherwise.
The `loads` of the row can lie in other parts.

The assumption is not checked, and it can be false. An outlined function that the flow does not walk through can store into the context of its caller. A callee can write through an address that it got earlier, or beyond 40 bytes in a large object that it was given. Metadata, class pointers, objects and witness tables are no slots here, because a
value that is passed `inout` over a wait can hold them, and the callee can put others there. The argument above for why such a slot is rarely written holds for the context as for the frame.

### 8.2 How a call is signed

An authenticated branch checks the pointer that it takes against a key and a 64-bit modifier, and the same pointer
under another key or modifier ends the program. `signed` states both, on every row whose branch authenticates, whatever
its `state`, `unknown` included.

**Which branches.** A `BLRAA`, `BLRABZ`, `BRAA` or any other of the eight authenticating words of §2 authenticates itself: the
`key` is `IA` for the `A` words and `IB` for the `B` words. A `BLR` or `BR` authenticates when its target register has a
*signature* (below) at the branch, that is when an `AUT` word with an instruction key did it in front. A `BLR` or `BR` without one states nothing: no
`signed`, on `arm64e` as in any other image. That is no claim that its target was never checked. The rule goes by the words, so an arm64 image that holds
such words has the key too.

**The modifier** is 16 bits of a constant, an address, or both: the ABI blends them by writing the constant into bits 48
to 63 of the address. `constant` is the constant and `address` says whether an address is part of the modifier, as a
signed pointer of a chain states its diversity and its address diversity. The five cases that a row can state are
apart, and none stands for another:

| The modifier | `constant` | `address` |
| --- | --- | --- |
| zero: the `Z` words, and a register that holds 0 | 0 | false |
| a constant alone | k | false |
| an address alone | 0 | true |
| an address with a constant blended into it | k | true |
| not known | `null` | `null` |

Where one half is known and the other not, `constant` is `null` and `address` says what is known. `constant` and
`address` are always written, and `constantReason` is written exactly when `constant` is `null`.

**Stamps.** The terms of §3 drop constants, and keep no `blend` where the address under it is not known. So a second
reading follows, for `signed` alone, what a register was made of. It runs over the blocks and edges of the flow of a
function **after that flow has ended**, and it changes nothing in it: the terms and marks at every word are those
that the flow has there at its end. A *stamp* stands beside a register or a frame slot, also beside one of which no term is known. It is
`number(c)`, `stamped(c)` or `wide`, where `c` is a constant of 16 bits or `differs`. `number` says that the register holds
that constant, `stamped` that a blend wrote it into bits 48 to 63, and `wide` that it holds something that is neither
a constant of 16 bits nor an address with such a constant.

| Word | Stamp of the register that it writes |
| --- | --- |
| `MOVZ` `Xd` or `Wd` with no shift, of `k` | `number(k)` |
| 64-bit move from `XZR` | `number(0)` |
| `MOVK Xd, #k, LSL #48` | `wide` when the stamp of `Xd` in front is a `number` or `wide`, else `stamped(k)` |
| any other `MOVK`; `ADD` or `SUB` of an immediate, of either width and with or without flags | `wide` when the stamp of its source (`Xd` for a `MOVK`) is a `number` or `wide`, else none |
| a shifted `MOVZ`, `MOVN`, `ORR` of an immediate with `XZR` or `WZR`, a `PAC` word of §2, `PACGA` | `wide` |
| 64-bit register move | that of the source |
| any other, an `AUT` and an `XPAC` word included | none |

**Only whole words go through the frame.** An 8-byte store of a general register gives its slot the stamp of that
register, and an 8-byte load of a general register from a slot takes it, one register of a pair like a single one; the
zero register has no stamp, so a store of `XZR` gives the slot none, unlike a move from it. A store
of another size or of another kind of register leaves the slot without a stamp, and a load of another size gives none.
As in §3, a repeated load destination takes nothing. A register that is also the base written back by the
instruction carries no stamp or signature through that transfer, even for a writeback of zero. The usual
register and slot invalidation still applies. Read the other member of a pair independently. A store can
use one source twice.
A stamp is kept and lost as a term is: by calls, by the walk through a callee and the registers that it restores, by
stores that cannot be placed and by refused words, but that `PACGA` gives its own `Xd` its stamp. A `number` in `x21` is
lost at a call, as `zero` is. A stamp is no term: nothing that forgets terms built on a load or on a result forgets it,
since the bits stay what they are.

A function starts with no stamps, and so does every block that the flow of §3 started with nothing known. Where paths
meet, the first line that holds gives the stamp: `wide` with anything is `wide`; two `number` are a `number` and two `stamped`
are `stamped`, with `c` when both have the same and else with `differs`; a `number` with anything else is `wide`; any
other two give none. So equal constants stay, and different ones are said to differ. This meet has one result
in whatever order the paths are taken: the stamps form a tree under it, with `wide` at the top, below it `number(differs)`
with every `number(k)` under it, and none with `stamped(differs)` and every `stamped(k)` under it, and the meet of two is
the lowest stamp that stands above both. No word gives a higher stamp a lower result, so the reading has one end for
every order of the walk, loops included.

**The reading of a modifier.** For a modifier register with the term `m` (without its mark) and a target `v`, the first
line that holds:

| When | `constant` | `address` | `constantReason` |
| --- | --- | --- | --- |
| stamp `wide` | `null` | `null` | `untracked` |
| stamp `number(c)` | `c` | false | `differs` when `c` is |
| stamp `stamped(c)` | `c` | true | `differs` when `c` is |
| `m` is `zero` | 0 | false | |
| `m` is an address by its form | 0 | true | |
| else | `null` | `null` | `untracked` |

`m` is an **address by its form** when it is `address(a)`, `stack(d)` or `block`, when it is `plus(t, a)` with `t` an
`import`, `metadata`, `object` or `witness`, or when it is the **place that the target was loaded from**. That is so when
all of this holds:

- `v` is `load(t, o, p)` or `code` of it, and `m` is `t` with `o` 0, or `plus(t, o)`;
- no `blend` is among the terms that `t` is built on;
- `m` carries the marks of `t` (§3), at every step of the term: a register that was authenticated after it was copied
  holds another value than its copy, and the two terms are equal;
- where neither has a mark, the function and the callees that the flow walks through for it have no `XPAC` word,
  which takes a signature away and leaves no mark.

No other sum says anything: `ADD x17, x1, #1` makes no address that is seen here. Any other word that a register holds, an
argument or a loaded one included, may be an address or a finished modifier, so nothing is said of it. A joined `m` (§3) is
nothing known here. Register 31 as the modifier is the stack pointer (§2). A `BLRA` or `BRA` word with `Z` needs no reading:
`constant` is 0 and `address` false.

**Signatures.** `AUTIA`, `AUTIB` and their `Z` forms give `Xd` a signature beside its term, also when no term is known:
the key and the reading of the modifier at that word (`v` is then the term of `Xd` in front of the word). A 64-bit
register move, a store into the frame and a load from it keep it, and it is kept and lost by calls, walks and stores as a
stamp is. Every other word that writes the register drops it, `PAC`, `XPAC`, `AUTDA` and `AUTDB` included. Where paths
meet, signatures of one key and one `address` give both, with `constant` when both have the same and else `null`; where
`address` differs, it and `constant` are `null`. The `constantReason` of a `null` constant is then `untracked` when either
side has that, else `differs`. Where the keys differ, or one side has none, there is no signature. The stamp reading and the signatures count no work of their own.

**The address.** `addressFrom` is written only with `address` true, and only when the flow has a term for the address
that has a source. The term is `a` when the modifier term is `blend(a, k)`; the modifier term itself when it is an
address by its form; and no other. For a `BLR` or `BR` the modifier term is that of the mark `IA` or `IB` on the target
term, when it has one. The source is written as `contextSource` writes one (§8), without `at`: `root` with its keys and
`loads` give a value as for `metadataFrom` (§5.3), and `offset` is what is added to it. For `plus(t, o)` it is the
source of `t` with `offset` `o`; for any other term its source with `offset` 0. The loads of a term lead back to its root,
and only these roots are written:

| The root of the term | `root` and its keys |
| --- | --- |
| `arg(r)` | `argument`, `register` |
| `stackArg(d)` | `stackArgument`, `slot` |
| `word(p, i)` | `word`, `address`, `index` |
| `address(a)`, and a `metadata` that began as an address | `address`, `address` |

Every other term has no source: a `stack`, a `block`, an `import`, an `object`, a `witness`, a result, a select, any
other `metadata`, and a term that is or is built on a joined one (§3). Then the key is left out, and `address` stays true.
`loads` is written also when empty.

**Rows without a reading.** In a function with another entry (§3) the flow says nothing of a register at any site. So
every row of such a function, whatever its `reason`, `pointersNotRead` included, states what the word alone says: an
authenticating word has `signed` with its `key`, for a `Z` word `constant` 0 and `address` false, else `null`, `null` and
the `constantReason` `otherEntry`; a `BLR` or `BR` has none.

**`discriminator`** stays as it is, for the readers of the document and for §4, §5.3 and §5.5, which go on asking the
terms and marks. Where a row states both constants, they are the same. `signed` also has the constant where the flow has no term for the
modifier, as with an address that is joined or lost. No `likely` has `signed`: an assumption of §8.1 changes no word.

**No other row moves.** No term, mark, edge, set of callers or check reads a stamp or a signature, and the reading
starts when the flow has ended. So `signed` and `counts.signed` are all that this section adds to a document.

**Cost.** The reading can be left out for a function that has none of the eight authenticating words and that has no
plain `BLR` or `BR` together with an `AUT` word of an instruction key, in it or in a callee that the flow walks through;
the output is the same. So it costs nothing in the code that compilers write for arm64.

**Counts.** `counts.signed` counts the rows with `signed` by `key` and then by `form`. Its numbers add up to the number of
rows with `signed`; the other rows of `counts.sites` are branches of which no authentication is stated.

## 9. Checks

1. **Owned fixtures.** Sources of this contract's own are compiled at `-Onone`, `-O` and `-Osize`, and once for
   arm64e, with a line table in the unstripped twin. They hold, each on a line of its own: calls on an internal
   hierarchy (closed), on a public and an open one (open), on an allocation, in a method and in a free
   function, through existentials and generic arguments (unknown here), value witness calls, async and
   throwing calls, a method that is also called directly, two methods that the compiler merges, and a switch over a
   jump table whose cases allocate different subclasses before one call.
2. **Toolchain truth.** For each indirect branch of the unstripped twin, SIL (`class_method`, `witness_method`)
   and IR give the dispatch: kind, declaring type and member, and from the sources' access levels whether its set is closed. IR and the
   linker map give offsets and implementations. The branch is tied to its IR call, where that fails to its
   function and source line, and otherwise it is a gap without an answer. Where the receiver is a block argument whose incoming values all have an exact type, the set is
   that of these types. No reader takes part.
3. **Score.** A `proven` row is *right* when `table`, `offset`, `base`, `exact` and `record`, as far as the row
   states them, agree with the dispatch of its branch, every target is one of the truth's candidates, and, with
   `closed` true, the truth's set is closed and the targets are exactly those. Any other `proven` row is
   *wrong*, one at a branch that is no dispatch included, and so is a `notSlot` row at a dispatch. A dispatch whose
   row is `unknown` is *unknown*, one without a row *not found*. A proven row at a gap is *untied* and counts for
   nothing. The fixtures' README states these numbers by setting and table kind, and apart from them
   the closed rows, right and wrong. A wrong row fails the tests.
   A `function` row is right when the truth's call at its branch is one of a function value with the same `call` and `context`, and, with `closed` true, the truth's set is closed and `targets` holds all of it. A target more than that counts apart, as *wider*, and only a fixture that declares it may have one. With `complete`, `targets` holds all of the truth's set, which may be open only because of a function of another image; such rows are counted in their own column.
   A context row is scored as any other `function` row. Where the row and the truth both have `contextFrom`, the two are the same, else the row is wrong. The README counts context rows apart.
   A `convention` is right when the truth's value witness call at its branch has the same role, register and source of the metadata; any other is a wrong row.
   A row proven by a joined load alone (§3) has `also` in an element of its `loads`, and §5.5 gives no proof of it. In `joined-o` and `joined-arm64e` §5.5 proves each call of that kind. In `meeting-o` and `meeting-arm64e` two 32-bit words of the data lead into the functions, so that §5.5 does not read them, and three calls are proven by a joined load alone: one is held by the record of the compiler, two were read in the machine code. In the AIRS app such a word was the reason in 55 of 58 rows up to v22, and 12 of the 58 were read in its machine code; with v23 three rows are proven by a joined load alone.
   A row can also rest on a joined load without `also`: a jump through a joined word gives its function no other entry (§3), so that the rows of the function are read. Nothing in the document marks them. In the AIRS app there are 21, in 11 functions, and in each of these §5.5 proves the jump itself on every way; three of these jumps were read in the machine code.
   `signed` is scored by itself, in the arm64e images. The truth is the `ptrauth` operand bundle of the IR call of the
   branch: the key, and the modifier as a number (zero, or a constant alone), as `llvm.ptrauth.blend` of an address and a
   number (both), or as the address of a value (an address alone). A modifier that the IR takes from elsewhere is a gap.
   The call is tied to its branch as above; where neither the call nor a line ties it, it is tied when every bundle of its
   function says the same, and else is a gap, as is a stack probe, which the IR does not call. A `signed` is *wrong* when its `key` differs, or a `constant` or `address` that is not `null`
   differs; a `null` is *unknown*. A wrong one fails the tests. The truth states no term for the address, so `addressFrom`
   is held by the cases alone.
4. **Two readers** give the same bytes for every fixture, every case and a table of changed copies.
5. **Cases.** Hand-made changes of small images break each condition of §5, each reason of §6 and each kind of other entry of §3 once.
6. **Accounting.** `counts.sites` is the number of indirect branch words in functions that a disassembler
   finds outside data; every one has one row.
7. **Likely** (§8.1). In the compiled images of the fixtures the 13 under `calleeKeepsFrame`, the five under `calleeKeepsSpills`, the nine under `storesKeepSpills` and the 123 under `contextKeepsTables`, all right,
   are held against the toolchain truth, and the eight under `brIsTailCall` (§8.1) stand at no call through a table that it describes. Each case that has one says whether it is right, and these are counted apart, by assumption: under
   `calleeKeepsFrame` six wrong and one right, under `brIsTailCall` one wrong and 16 right, under `calleeKeepsSpills` three wrong
   and five right, under `storesKeepSpills` one wrong and seven right, under `contextKeepsTables` one wrong and 25 right. That shows what an assumption does when it is false, and not
   how often it is.

## 10. What the reader does not claim

- It does not claim to find all dynamic calls: a devirtualized or inlined call has no site, and `objc_msgSend`,
  closures and function values are not slots. Their sites are rows that are not `proven`; §5.4 explains some.
- It does not follow values through memory other than the frame, through other functions, or through the
  context of an async function, but for the `likely` under `contextKeepsTables`. It has no types for arguments, but for those of §5.1 and §5.2.
- `closed` does not cover a program that rewrites tables, changes the class of an object, or forges signed
  pointers at run time, or code injected into the process.
- A jump through a table that is neither proven by D nor an open switch leaves its function without a `proven` row. Of an open switch the possible cases can be more than the real ones; a compiler that gives
  a table by an address before it, or puts another object that the image refers to inside it, is not covered.
- What callers pass covers the ways into a function that §5.2 lists. A program that takes the start of a function from its own unwind sections and calls it is not covered. A function that is entered by an address that the program computes in another way, or that
  hand-written code runs into from the function before it, is not covered.
- That no computed jump looks like a pointer jump rests on what compilers write: code that stores a sum of an address and a number and loads it again is not found.
- A function that leaves with `x30` pointing behind one of its own calls is entered again there when the callee returns. §3 asks for this at a `BR` with a
  constant or imported target and at a jump with a whole target. It is not looked for at a direct `B` or conditional branch out of the function, at a jump to a
  loaded pointer, a witness jump, an async return or a direct async call: compilers load `x30` again before these.
- An own metadata rests on the ABI of the value witness table and the checks of §5.1, not on a proof of every caller.
- A pair of loads says that two adjacent words were read and passed as a target and `x20`. Two adjacent fields of different
  things that a function happens to pass so look the same. Kept memory (§5.4) is the one place where a compiler does so as a
  rule. `contextAlsoRead` marks the rows that rest on the layout alone. Without it a row
  out of kept memory can still be wrong, when a function calls a pointer that it kept and hands its neighbour over in `x20` for it
  alone, as with a kept witness beside `self`. And line 5 of kept memory asks only for loads in the function itself: a pair that a callee
  loads, one that is walked through and was cut out of the function too, is not seen to come from a register that nobody wrote.
- A receiver rests on the Swift calling convention and the four checks of §5, not on a proof of every caller.
- An open set says nothing about how large the true set is.
- That a callee stays above an address in the middle of an array that it is given is what compilers write; it is not shown.
- An address of the frame that was stored in a slot which a call or a store then forgot is not known when it is loaded again, and what moves it then does not lower `low`.
- An address of the frame that goes through a vector register is not followed, and what moves it afterwards does not lower `low`.
- What a kept address of the frame gains depends on the proof of the metadata, not on the architecture: a value witness
  row is proven where the metadata comes from an accessor or from callers that are all in the image, and on `arm64e`
  also where the discriminator names the witness.
- That the amount of a stack block is no negative number, and that code stays inside its block, is what compilers write; it is not shown.
- A function writes `x20` with a value that nothing but a call of one pair uses only to pass it to that call.
- The listed runtime functions and C library functions take nothing in `x20`.
- A pair read by one instruction, passed in two adjacent argument registers or returned in `x0` and `x1`, and
  split at a call into target and `x20`, is a Swift function value.
- A closed set through arguments or results can hold a function that no path passes; it never lacks one.
- That a caller does not set `x20` for a function that takes no context, §5.4: a method that ignores its `self` and
  is called between the write of `x20` and a C function pointer beside which the same object stands would make that
  call look like one of a Swift function value. Optimized callers leave `x20` unset for such a method, and
  unoptimized methods store it, which is a read.
- That a function which reads what `x20` held at its entry, other than to store it in its frame, takes a context
  rests on the Swift calling convention. Hand-written code that reads `x20` for something else is not covered.
- Where only a function that no path passes takes a context, a context row names `x20` for a call that passes
  nothing there.
- `contextFrom` says where the word came from in this function, not what the source called it.
- A jump of an async function through the word at +8 of its context is its return.
- That the value under a `MOVK` of the high 16 bits is an address (§8.2) is what compilers write; it is not shown. A
  constant that a word outside the table of stamps made, a 32-bit move or a select included, is not seen to be one.
- `signed` is what the words ask of the pointer. It does not say how the pointer was signed, and a constant says nothing of the
  type of a function: no rule of this contract derives one from the other.
- A store of general registers into the frame counts as a save and not as a read (§3), so an address that a function behind
  that store finishes is not seen.
- A direct `BL` inside an image is not rebound.
- No computed entry into a function, no patched code, no forged signed pointer (as before).
- That a symbol with one of the names of imported metadata (§5.3) is bound to what the name says is the mangling of
  Swift; no other image is read.
- That no code of the image reads a word of a proven record (§5.2) as an offset from `imageBase` or from another address rests on
  what compilers write and on what the Swift runtime reads.
- That a box destroyer is entered by the runtime alone, with the object of its own heap metadata in `x20`, and that a
  binding of a context is written once, rest on the Swift runtime and on what compilers write.
- That the class of a receiver object is the receiver's class or a subclass of it that the compiler or the Swift runtime
  made rests on the same; an object of a class that the Objective-C runtime made has no Swift part behind its isa.
- That a store through an address other than `SP` and `x29` does not reach below the `SP` that a function has at its
  entry, so that the registers it saved there are the ones that it reloads (§3). §8.1 rests on the same for its saved `x29`
  and `x30`, except for the copies of such an address that it follows.
- That a function which a walked function reaches by `BL`, `BLR` or `B` returns with `SP` as it was at the call and
  does not write the bytes where that function saved a register, beyond what "leaves its caller's frame alone" (§3)
  looks at: a function behind a stub or a `BLR`, and what a function of F does after its first call or conditional
  branch, are not looked at.
