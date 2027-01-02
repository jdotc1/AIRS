# Registers at a function boundary

`swift-function-registers-v1` reads ordinary arm64 code as data. It starts at each listed function entry.
It answers two questions, in order. Which entry registers can we prove are given back on every normal
return? Which incoming register values does the code use? A function may have a complete answer to
one question and no complete answer to the other. No row describes a return value, a type, a signature
or the number of arguments.

## 1. Image and boundaries

Use the [metadata reader](SWIFT_RUNTIME_METADATA_CONTRACT.md) with pointer version 2 for admission
and image identity. Use the first function-start and data-in-code commands and the first `__TEXT,__text`
as in [static data §3.1](SWIFT_STATIC_DATA_CONTRACT.md). Keep the image address, without a slide.
A missing or unusable code range or start list gives the corresponding `declined` code
(`noCode`, `noFunctionStarts`, `functionStarts`) and no functions. A function starts at a listed address
and ends at the next one or the end of the section. Never run the input. Other entry points, exceptions,
long jumps and asynchronous transfers into a body are outside the model.

A row covers the instruction paths from that one entry, taking both successors of a conditional branch.
Paths describe possible control flow, without evaluating conditions. Treat addresses as ordinary machine
addresses. The model requires valid code, an allocated private stack frame disjoint from ordinary
non-frame addresses and no hidden aliases of that private frame. It follows explicit frame addresses as
described below. It makes no assumption that an unknown callee obeys a register convention.

## 2. Preservation

The candidates, in order, are `x19` through `x29` and `d8` through `d15`. In particular, check `x29`
even for a function with a conventional prologue. Only the low 64 bits of each listed vector register
are in this question. Nothing about the high half follows from a saved D register.

Start with all registers holding their own entry values. A write, even a W write, loses that fact for
the corresponding register. A full-width move to itself (X or MOV.16B) and adding zero to the same
X register keep it.
A private save and a matching reload can recover the fact (§4). A different computation that might
produce the same number does not suffice.

Only a return through the original `x30` at the original stack depth is a normal return. Intersect
the facts over all normal returns. List exactly the candidates in this intersection. If all are there
the answer is `complete`. If some cannot be shown, it is `unknown` with `notRestored`. Absence proves
no violation of the calling convention. A function with no reachable normal return has `noReturn`
and an empty list. An unfinished path makes the whole preservation list empty (§6).

## 3. Inputs

The input order is `x0` through `x29`, then `v0` through `v31`. A W or scalar FP operand names its
containing register. The stack pointer and link register are not arguments here. Count a register
whose own entry value is read on at least one path, before a write or after its restoration. Count
address bases, indexes, comparisons, stored data, and the target of an indirect transfer. Count
reads by a resolved callee (§5). A private save is deferred (§4). Merely passing through a return,
or being named by a source declaration, adds no input. An ignored argument need not be present.

Use the shared ARM64 effects decoder and the general sources of the static data reader. Ordinary
loads read the base and index, stores also read their data. Only ordinary single and paired memory
operations and literal loads are followed. Exclude updates, structure accesses, constrained overlapping
writeback and duplicate load-pair destinations. Treat signed or authenticated control flow as unsupported.
In the hint space admit NOP only.

Follow scalar FMOV in either direction between W and S or X and D, and two-source FMUL, FDIV,
FADD and FSUB with S or D operands. Also follow MOV.16B between V registers, the ORR.16B
encoding with both source registers equal. Count the source once. A move reads the low half too,
but does not prove the high half survives a call.

Handle refused words first. For other decoded SIMD or FP operations, `vectorRead` means an
additional vector input cannot be excluded. Never guess that register. When the decoder gives a
vector effect with no general source, drop its destination and continue the preservation proof.
Otherwise stop the path. In both cases the input answer remains incomplete.

## 4. The private frame

Record SP as a byte offset from entry, initially zero. Track its copies through full-width moves and
addition or subtraction of an immediate. Forget a derived address on replacement. Keep SP aligned
to 16 bytes, between −1,048,576 and zero. A nonconstant SP change or computing with a frame address
by another operation, including adding an index to SP, gives `frameAddress`. Count the index input
first. Do not mistake the result for an ordinary pointer. Storing a frame address as data or passing it
to a consumer we cannot follow gives `frameEscape`.

Use each memory operation's original base plus offset for the access, then apply its explicit base
step, once, including to a derived base other than SP. For pairs apply the element rule twice in
address order. A frame-derived index into any memory, or any register index into a frame, gives
`frameAddress`. The live private interval is from the lower of old and new SP to entry SP, end excluded.
A frame access must fit wholly inside it. An access at or above entry SP gives `callerStack`.
An access below the allocated interval gives `frameAddress`. No red zone is assumed.

A private eight-byte store of an intact preservation candidate or the original link register records
the entry value at that byte offset. Count neither the save nor an exact reload into the same register
as a new input. Any other load touching a saved word consumes its stored input, even through a
different register or a borrowed address. A store covering a whole saved word replaces it. A partial
overwrite or partial release of a saved word gives `partialSave`. Track initialized byte intervals
in the current allocation, coalescing touching intervals. A private load, including a borrow, that
is not entirely covered gives `uninitializedFrame`. On every SP increase, clip the initialized
intervals to the remaining frame and discard wholly released saves. Each newly allocated byte
starts uninitialized, even if it was previously used. Keep at most 64 saved words and 64 coalesced
intervals. Ordinary stores of other values count their register sources immediately.

Memory forms are the shared decoder's loads and stores, restricted to literal, standard single
and paired accesses. An unmodelled atomic or ordered access, structure transfer, prefetch, or
overlap between a written-back general base and its data register gives `instruction`. Test the
form before counting operands. Read address registers first, then check the private range, then
process the data. For a vector store, compare the base against general sources only. A borrow
uses the entire byte interval of a single fixed-offset load as one read.

## 5. Control and finished callees

Discover dependencies from the entry, following local direct edges, conditional fall-through and the
continuation of direct calls. Stop discovery at a return, trap, undecodable or data word, indirect
transfer or end. A BL must name a listed start. A B to a different listed start is a tail call.
A local B goes to its destination, including a jump to this entry. A conditional destination must
be local. Resolve the dependency graph from leaves upward, with no recursion into an unfinished
function. A remaining cycle and every function that needs it get `dependencyCycle` and two empty
lists. A provisional answer never supplies proof.

A call or tail call needs a finished callee with both answers complete. Otherwise stop with
`calleeUnknown`. Intersect the callee's inputs with the caller's intact entries. The caller's
preservation proof uses only the callee's established facts. Internally keep the distinct masks of
intact entry registers at normal returns, including volatile registers. Continue a BL once for each
mask, retaining just entries intact on that return. BL itself loses the original link. A tail call
requires the original link and stack depth and contributes the corresponding exits directly.

A frame address in a register that the callee does not use is harmless. If the callee uses such a
register, the supported borrower has one ordinary fixed-offset load without writeback through that
register followed by `ret`. Check the load against the caller's frame and count every saved value it
touches. An unused adjacent save is still private. Reject other consumers, or a callee that leaves a
derived frame address live at return, with `frameEscape`. A pointer cannot silently become an
ordinary address on crossing a call. A borrower starts with the single nonliteral load and returns
in the second word, regardless of padding. Check the callee's completeness before importing any
inputs, then the tail return state if applicable, then the callee's escaping addresses and the
borrowed address. A returning function records internally if any derived address other than SP
remains in a register at an exit. The original register facts of the call masks exclude the link
on BL, even if a callee does not change it.

## 6. Bounds and reasons

Walk distinct states at each word in first-in, first-out order, fall-through before the taken edge.
An equal state arriving at the same instruction needs no second visit. A state contains the intact
mask, SP, derived frame addresses, saved words and initialized intervals. Sort multiple exit masks
as unsigned integers, using bit numbers 0–30 for X and 32–63 for V. Stop at 4,096 words per function, 4,096 distinct
instruction states, 64 saves, 64 initialized intervals or 32 distinct exits. Count states on
removal from the queue, without counting duplicates or exits. Exceeding one gives `functionLimit`.
Skip dependency discovery for an oversized function. Visit a function only after its dependencies
have finished, leaving cycles unresolved. An out-of-range successor fails when reached.
A trap ends its path. Reaching data gives `dataInCode`, a refused word or memory form gives
`instruction`, an unresolved direct call gives `externalCall`, and a transfer through a register gives
`indirectCall` or `indirectBranch`. Leaving the range otherwise gives `outsideFunction`. A return with
a different stack depth or link gives `returnState`. The first blocking step ends the walk. Give that
reason to both answers, except that an earlier input refusal stands. Inputs already seen are a lower
bound. On arm64e each listed function has two empty answers with reason `arm64e`.

Refuse the image with `workLimit` above 100,000 functions, 8,388,608 whole code words or
16,777,216 visited instruction states in all. Check the text and function limits during admission,
before allocating code arrays. The function-start and data-in-code tables share a separate limit of
1,073,741,824 units. Charge a unit for each start byte read, eight for each full data entry and one
for each text word touched by that entry, including repeated overlaps. Apply the metadata document
limits separately to the result, refusing with `documentLimit` on overflow.

## 7. Document

Canonical JSON uses the metadata writer's key order, encoding and final newline. Required keys are
`kind` (`airs.swift-function-registers`), `schemaVersion` (1), `model` (`swift-function-registers-v1`),
`image` (the metadata image), `counts` and `functions`. Only a declined code reading adds `declined`.
Counts are `functions`, `preservationComplete` and `inputsComplete`, including zeros. There is one
function per start in ascending order. Each has `address` (lowercase hex with 0x), `preservation` and
`inputs`. Both answers always have `state` and `registers`, including empty arrays. Only an `unknown`
answer has `reason`. A complete empty input list is different from one whose inputs are unknown.

With `--lines`, write the header without `functions` and with `row` equal to `image`. Then write each
function with `row` equal to `function` and, if present, the image UUID as `image`. The command
`airs-entitlements swift-function-registers` uses the input, architecture and new-file rules of
`swift-metadata`. The independent reference takes a file and the same architecture and lines options.

## 8. Checks

The [owned examples](../../fixtures/swift-function-registers/README.md) keep worked answers separate
from both implementations. The counts below are for these three small images only.

| Image | Functions | Preservation complete | Inputs complete |
| --- | ---: | ---: | ---: |
| `synthetic-registers` | 132 | 94 | 106 |
| `compiled-registers` | 10 | 10 | 10 |
| `frame-registers` | 3 | 3 | 3 |

The first group pairs reads of each vector register with earlier writes and includes separate
prologue saves. It exercises explicit reads of `x29`, loads through a borrowed frame address, partial
saves, reused storage, unsupported address arithmetic, different returns and cycles. The other two
groups compare the input lists with the compiler's final machine IR. The last group also checks the
registers the compiler records as saved and restored by two callers. An operand read can differ from
a formal live-in. For example, a bare `ret` can pass an incoming value back without reading it.
