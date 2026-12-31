Reader's note: this contract cites many result and design pages by name, and most
of the pages for earlier models are not in this repository. A cited page that is
absent is a historical reference and cannot be consulted here.

Current source model: `arm64-whole-function-v52` follows all paths of every function
and compares the unwind rule at each call, or in the body of a function without calls.
[WHOLE_FUNCTION_UNWIND_CHECK.md](WHOLE_FUNCTION_UNWIND_CHECK.md) describes it. It
replaces the bounded auditor for new reports; reports of earlier models keep their
identity and meaning. Sections 1 to 8 below were written for the earlier models. For
v52 they hold with these changes:

- **Precedence.** A known wrong value in a register that the function itself restores is
  an inconsistency, also when another value is unknown. Earlier models left such a
  function unresolved.
- **Assumptions.** A verdict may rest on something the instructions do not show. Each
  such assumption has a fixed name, stands on the finding in `assumptions`, and is
  counted apart: `assumed_agreement_count` and `assumed_inconsistency_count`. An
  unresolved finding has none.
- **No rule.** A function that the metadata gives no rule stays unresolved and in the
  denominator. `no_rule_count` says how many there are.
- **Callees.** Functions of the same image are followed too. Only code outside the image,
  and code called through a pointer that was passed in or read from memory, is taken to
  keep the calling convention without a name for it.
- **Ranges.** A function under several metadata ranges is compared at each instruction
  with the range that covers it, also when the table has an issue such as repeated
  entries. The rule of the range at its start, which the finding shows, must be readable
  even if nothing is compared with it.
- **Which functions.** The conditions here replace those of section 7. The image is
  ordinary ARM64, the function starts are the image's own, and every instruction, branch
  and call that is reached can be followed. At least one instruction is compared, and an
  agreement has no unknown value there. A function need not have one shape, one rule or a
  return: an agreement says nothing about what it gives back at its end. For an
  inconsistency, it must give the register back at each return that it has.
- **Rules read.** Compact frame rules with d8 to d15, frameless rules, and DWARF records
  as [UNWIND_REGISTER_RULES.md](UNWIND_REGISTER_RULES.md) lists them.
- **Swift.** x20, x21 and x22 are set aside where Swift does not preserve them, and the
  evidence says so.
- **Limits.** The limits of section 8 on instructions, observations and evidence are those
  of earlier models. For v52 there is no limit on the instructions or observations of one
  function. A function may take 1,048,576 steps and an image 16,777,216. An image with
  more than 1,000,000 instructions, or one that needs more steps, has no conclusion for
  any function, because what one function gives back depends on others; the report has the
  issue `analysis_budget_reached`. A report holds at most 131,072 evidence entries, 32 for
  each function, and 64 MiB. Where it has no room, the last functions lose their
  conclusion, not their place: their reason is `report_evidence_budget`.

Earlier source model: `arm64-bounded-extract-class-v51` restricts extract-family
entry to the EXTR class. Outside-class words remain unsupported; valid EXTR and
inside-class refusal behavior are unchanged. The bitfield family is deliberately
unchanged. See EXTRACT_CLASS.md. Historical checkpoints below retain their meaning.

Current source model: `arm64-bounded-test-bit-branch-v50` adds exact TBZ/TBNZ
through the existing bounded conditional-edge machinery. Unknown predicates fork
and raw stack sources refuse. See TEST_BIT_BRANCH.md and TEST_BIT_BRANCH_RESULTS.md.
Historical checkpoints below retain their meaning.

Current source model: `arm64-bounded-compare-branch-v49` adds CBZ/CBNZ W/X
through existing bounded paths, loops and shared teardowns. Raw stack values
refuse and uncertain edges retain uncertainty. See COMPARE_BRANCH.md and
COMPARE_BRANCH_RESULTS.md. Earlier checkpoints retain their meaning.

Current source model: `arm64-bounded-movk-v48` adds exact W/X MOVK with
conservative retained-bit provenance and existing frame/recovery guards. See
MOVK.md and MOVK_RESULTS.md. Earlier checkpoints retain their meaning.

Current source model: `arm64-bounded-cls-v47` adds scalar W/X count-leading-sign
bits through existing CLZ state handling. The sign bit itself is excluded. Raw-stack,
unknown/provenance, frame and synchronous-recovery boundaries remain conservative.
Exact Python/native admission retains historical labels. See [CLS](CLS.md) and
[bounded qualification](CLS_RESULTS.md). Earlier checkpoints retain meaning.

Current source model: `arm64-bounded-rev32-v46` adds exact scalar X byte reversal
inside 32-bit lanes through shared REV handling. W REV remains its existing form.
Raw-stack/unknown, frame and synchronous-recovery boundaries remain conservative.
Exact Python/native admission retains historical labels. See [REV32](REV32.md)
and [bounded qualification](REV32_RESULTS.md). Earlier checkpoints retain meaning.

Current source model: `arm64-bounded-rev16-v45` adds scalar byte swaps within
16-bit lanes through the existing REV state path. Raw-stack, unknown/provenance,
frame and synchronous-recovery boundaries remain conservative. Exact Python/native
model admission retains historical labels. See [REV16](REV16.md) and
[bounded qualification](REV16_RESULTS.md). Earlier checkpoints retain their meanings.

Current source model: `arm64-bounded-rev-v44` adds exact scalar full-width byte
REV W/X. Raw-stack and unknown-value refusal, zero-extending W writes, frame
transitions and synchronous recovery boundaries remain conservative. Python/native
exact model admission retains historical labels. See [REV](REV.md) and
[bounded qualification](REV_RESULTS.md). Earlier checkpoints retain their meanings.

Current source model: `arm64-bounded-w-udiv-v43` adds scalar W unsigned division
through the existing X transfer and zero-extending W write. Exact controls,
raw-stack refusal, unknown-state and recovery boundaries remain conservative.
Python/native model admission registers exact v43 and retains historical labels.
See [W UDIV](UDIV_W.md) and [qualification scope](UDIV_W_RESULTS.md).
Earlier checkpoint statements below retain their historical meanings.

Current source model: `arm64-bounded-w-sdiv-v42` adds scalar W signed division
through the existing X transfer and zero-extending W write. Raw stack provenance,
unknown inputs and recovery boundaries remain conservative. Exact Python/native
model admission includes v42 while retaining historical identities. See
[the W SDIV contract](SDIV_W.md) and [qualification scope](SDIV_W_RESULTS.md).
The following checkpoints are historical and retain their original meanings.

Current integrated model: `arm64-bounded-cfi-control-v41` adds bounded
fixed-width location advances and remembered recovery state through explicit
engine opt-in. Historical direct-parser defaults preserve v40 refusal, structural
preflight, overlap checks and global budget accounting. Exact report identities
v1–v40 and the alternate historical CFI-v36 remain distinct. See
[the v41 contract](CFI_CONTROL_V41.md). Raw signature evidence is independent
structural byte evidence and does not change unwind scope, verdict or trust.
Historical model checkpoints below retain their original meaning.

Current isolated model: `arm64-bounded-equivalent-compact-v39` admits fully
covering contiguous ranges with exactly equal frame/frameless compact encodings
through the existing auditor. Original metadata remains unchanged; changed rules,
gaps, overlaps, excluded modes and unknown recovery remain conservative. Sixteen
new Python methods, sixteen affected methods and three native admission methods
pass; the real native app debug target built. See EQUIVALENT_COMPACT.md and
EQUIVALENT_COMPACT_RESULTS.md. Accepted v38 workloads were not rerun, and release
integration remains separate. Historical checkpoints below retain their scope.

Current isolated model: `arm64-bounded-w-rbit-v38` adds exact scalar W RBIT,
reusing the X reversal transfer and existing zero-extending W write. Raw stack
sources still decline, symbolic values stay unknown, NZCV is unchanged and body
FP writes remain refused. Twelve new Python methods, three new native admission
methods and 23 affected existing methods pass in composed receipts. The real
native debug app target built; no prepared library was compiled or analyzed.
See RBIT_W.md and RBIT_W_RESULTS.md. Historical checkpoints below retain their
original scope; the release lane is unchanged.

# Analysis contract

Current isolated model: arm64-bounded-sdiv-v37 adds scalar X signed division with
concrete signed64 truncation toward zero, explicit zero/overflow behavior and
unchanged provenance/unknown/frame scope. Eighteen new Python methods, three new
native methods and twelve affected selectors pass. See SDIV_X.md and
SDIV_X_RESULTS.md. The retained complete nonleaf body gains typed call-site
agreement; no new whole-image/workload result or release action is claimed.

Previous isolated development model: arm64-bounded-fp-x-stack-v36 adds bounded
unsigned X29-relative X STR/LDR using known allocated-frame authority and the
existing slot/provenance/frame helpers. Eighteen new Python methods, three new
native methods and six affected checks pass; real native debug products built.
See FP_X_STACK.md, FP_X_STACK_RESULTS.md and CURRENT_ENGINE_MATRIX.md. The last
whole-image receipt remains v35; the prepared nonleaf-v35 workload remains unrun.

Current engine navigation: CURRENT_ENGINE_MATRIX.md identifies the isolated v37
subset, conservative boundaries, accepted receipts and separate release gates.
Frame-effect maintenance now shares one Instruction.changes_fp classification
across legacy and CFG body admission, preserving the prior v35 policy/model.
Five new and three affected methods pass; see FRAME_EFFECT_RESULTS.md. No native
or whole-image check was repeated for this source-only maintenance.

Isolated development checkpoint (21 October 2026): bounded SP-relative X stack
slots are implemented under `arm64-bounded-x-stack-v35`. Exact unsigned scaled
STR/LDR, known whole-slot reads, mixed-width invalidation, pointer escape/lifetime
and frame guards are qualified with 23 new Python methods, three new native
methods and three affected identity checks in composed receipts. The real native
debug products built; independent review and its corrected test typo are recorded
in X_STACK_SLOTS_RESULTS.md. See X_STACK_SLOTS.md for the bounded contract.
The subsequently authorized two-library comparison measured 16 agreement,
0 inconsistency, 0 unresolved with the same 16-function denominator, five
cumulative gains and no observed regressions. See V35_WHOLE_IMAGE_COMPARISON.md.
Release integration and GUI qualification are not claimed.

Previous isolated development checkpoint (21 October 2026): X-only UDIV is implemented
under model `arm64-bounded-udiv-v34`, following the accepted v33 RBIT change.
Sixteen new Python methods and five affected selectors pass in composed receipts;
independent semantic review found no actionable defect. Exact Python/native model
registration is qualified: the real native debug target built and all three new
admission tests passed after competing compilations cleared. This is not release
integration or a new aggregate result. See UDIV.md and UDIV_RESULTS.md. Subsequent older checkpoints
retain their original scope.

Previous isolated development model `arm64-bounded-rbit-v33` adds X-only scalar
RBIT with exact fixed-bit admission, concrete 64-bit reversal, conservative
unknowns, stack-provenance refusal and unchanged NZCV/recovery scope. Python and
native admission register its exact identity. See RBIT_X.md and RBIT_X_RESULTS.md.
This branch is separate from the release lane; no memory/CFI/loop/asynchronous
scope expands.

Previous model `arm64-bounded-clz-v32` adds scalar CLZ W/X only, with exact fixed-bit
admission, concrete width-masked leading-zero count, conservative unknown values,
raw stack-provenance rejection and unchanged flags/recovery scope. See CLZ.md and
CLZ_RESULTS.md. No memory, loop, CFI or asynchronous scope expands. Python report import
now registers the exact v32 model in the existing supported-finding admission
checks, matching native registration. Unknown model labels retain generic
wire-format handling; import acceptance is not semantic verification. See
V32_IMPORT_ADMISSION_RESULTS.md.

Previous model `arm64-bounded-sequential-loops-v31` admits at most two disjoint,
address-ordered natural loops. It retains the existing per-path state, shared
budget, all explored exits, unknown precedence and checked-PC recovery scope.
See `SEQUENTIAL_LOOPS.md` and `SEQUENTIAL_LOOPS_RESULTS.md`. Decoded loop count
is structural evidence, not an execution or termination claim.

Previous model `arm64-bounded-cfa-register-v30` adds only
`DW_CFA_def_cfa_register` (opcode `0x0d`) to the bounded FDE evaluator. It
switches an already-defined CFA base between SP and x29 while preserving its
unsigned bounded offset. Missing prior CFA, other registers, malformed operands,
unknown recovery, and any other unsupported CFI still decline. See
`CFA_REGISTER.md` and `CFA_REGISTER_RESULTS.md`. The previous
`arm64-bounded-loop-calls-v29` adds direct calls inside the v28
single-natural-loop subset when the existing framed-call target and ABI summary
apply. It checks recovery at original BL PCs; exact recurrence retains full
modeled state and whether a call occurred. See `LOOP_CALLS.md` and
`LOOP_CALLS_RESULTS.md`. Historical model sections below remain unchanged.

Previous model `arm64-bounded-loops-v28` added one natural loop with a conditional
backedge, adapting owned MacScope dominance/predecessor-closure code and scalar
loop witnesses. Complete path-local state recurrence closes safety exploration;
changing states are explored to exit or an unresolved budget. Calls inside the
loop in v28, setup/teardown participation and unsupported cycle shapes decline. No
termination or arithmetic-output claim is added. Contract/results:
`docs/BOUNDED_LOOPS.md`, `docs/BOUNDED_LOOPS_RESULTS.md`. Current app:
`dist/AIRS.app`; previous v27: `dist/high-multiply-v27/AIRS.app`. Earlier blocks
retain historical meanings.


Current model `arm64-bounded-high-multiply-v27` adds canonical SMULH/UMULH,
reusing owned MacScope decode/intrinsic operand handling and adding concrete
signed/unsigned high64 evaluation. Ra=31 is the bounded subset;noncanonical
spellings remain unresolved without an ISA-invalid claim. Unknown/provenance,
NZCV and recovery boundaries remain intact. Contract/results:
`docs/HIGH_MULTIPLY.md`, `docs/HIGH_MULTIPLY_RESULTS.md`. Current app:
`dist/AIRS.app`;previous v26:`dist/widening-multiply-v26/AIRS.app`. Earlier
sections retain historical meanings.

Current model `arm64-bounded-widening-multiply-v26` adds SMADDL/SMSUBL/
UMADDL/UMSUBL and SMULL/SMNEGL/UMULL/UMNEGL aliases,adapting owned MacScope
widening and accumulate algorithms. Factors project to signed/unsigned32;
accumulator/result remain64. Raw stack provenance is rejected before projection,
even in leaves. High-half multiplies remain unsupported. Contract/results:
`docs/WIDENING_MULTIPLY.md`, `docs/WIDENING_MULTIPLY_RESULTS.md`. Current app:
`dist/AIRS.app`;previous v25:`dist/multiply-v25/AIRS.app`. Earlier sections
retain historical meanings.

Current model `arm64-bounded-multiply-v25` adds bounded W/X MADD/MSUB and
MUL/MNEG aliases using adapted owned MacScope decoding and accumulate algorithms.
Exact controls,modular width,all-source unknown/provenance checks and unchanged
NZCV/recovery scope are explicit. Widening/high-half multiplies remain unsupported.
Contract/results:`docs/MULTIPLY.md`, `docs/MULTIPLY_RESULTS.md`. Current app:
`dist/AIRS.app`;previous v24:`dist/variable-shift-v24/AIRS.app`. Earlier sections
retain historical meanings.

Current model `arm64-bounded-variable-shift-v24` adds bounded W/X LSLV,
LSRV, ASRV and RORV, including register-count aliases. MacScope modulo-count,
signed/unsigned shift and rotate algorithms were adapted with exact controls,
conservative unknowns and provenance guards. Contract/results:
`docs/VARIABLE_SHIFT.md`, `docs/VARIABLE_SHIFT_RESULTS.md`. Current app:
`dist/AIRS.app`; previous v23:`dist/extract-v23/AIRS.app`. Earlier sections
retain historical meanings.

Current model `arm64-bounded-extract-v23` adds bounded W/X EXTR and immediate
ROR aliases using adapted owned MacScope algorithms and current guarded decoding.
Strict fixed controls, N/width, W shifts, concrete operands and provenance rules
retain conservative unknowns and unchanged checked scope. Contract/results:
`docs/EXTRACT.md`, `docs/EXTRACT_RESULTS.md`. Current app:`dist/AIRS.app`;
previous v22:`dist/bitfield-v22/AIRS.app`. Earlier sections are historical.

Current model `arm64-bounded-bitfield-v22` adds bounded W/X SBFM/BFM/UBFM
and extract/insert/shift/extend/clear aliases,retaining the legacy positive W LSL.
MacScope algorithms were adapted with strict encoding,width,merge and provenance
rules. Contract/results:`docs/BITFIELD.md`, `docs/BITFIELD_RESULTS.md`.
Current app:`dist/AIRS.app`;previous v21:`dist/conditional-select-v21/AIRS.app`.
Earlier sections retain historical meanings.

Current model `arm64-bounded-conditional-select-v21` adds X CSEL and W/X
CSINC/CSINV/CSNEG,including CSET/CSETM/CINC/CINV/CNEG aliases,while retaining W
CSEL. MacScope dispatch and false-arm transforms were adapted; NZCV and bounded
recovery identity rules remain explicit. Contract/results:
`docs/CONDITIONAL_SELECT.md`, `docs/CONDITIONAL_SELECT_RESULTS.md`.
Current app:`dist/AIRS.app`; previous v20:`dist/conditional-compare-v20/AIRS.app`.
Earlier sections retain historical meanings.

Current model `arm64-bounded-conditional-compare-v20` adds bounded W/X
CCMP/CCMN register and imm5 forms,EQ–LE predicates and literal NZCV fallback.
Unknown predicates remain conservative. Existing MacScope field decoding was
adapted; AIRS recovery boundaries remain intact. Contract/results:
`docs/CONDITIONAL_COMPARE.md`, `docs/CONDITIONAL_COMPARE_RESULTS.md`.
Current app:`dist/AIRS.app`; previous v19:`dist/carry-v19/AIRS.app`.
Earlier sections retain historical meanings.

Current model `arm64-bounded-carry-v19` adds bounded W/X ADC/ADCS/SBC/SBCS
register forms and NGC/NGCS aliases, with explicit incoming carry, borrow,
width and NZCV semantics. Unknown carry remains unknown. Exact semantics and
fresh/reused receipts: `docs/CARRY.md`, `docs/CARRY_RESULTS.md`. Current app:
`dist/AIRS.app`; previous v18:`dist/nonflag-register-v18/AIRS.app`.
Earlier sections retain historical model meanings.

Current model `arm64-bounded-nonflag-register-v18` adds bounded W/X AND/BIC/
ORR/ORN/EOR/EON register forms, LSL/LSR/ASR/ROR and MOV/MVN aliases, preserving
prior NZCV and the existing exact X MOV identity behavior. Exact semantics and
fresh/reused receipts are in `docs/NONFLAG_REGISTER.md` and
`docs/NONFLAG_REGISTER_RESULTS.md`. Current app: `dist/AIRS.app`; previous v17:
`dist/nonflag-immediate-v17/AIRS.app`. Earlier sections retain historical meanings.

Current model `arm64-bounded-nonflag-immediate-v17` adds bounded W/X AND, ORR
and EOR immediate and bitmask MOV aliases while preserving prior NZCV, including
unknown flags. Non-flag SP/WSP destinations remain unresolved. Exact semantics
and fresh/reused receipts are in `docs/NONFLAG_IMMEDIATE.md` and
`docs/NONFLAG_IMMEDIATE_RESULTS.md` from repository root. Current app:
`dist/AIRS.app`; previous v16: `dist/logical-immediate-v16/AIRS.app`.

Current model `arm64-bounded-logical-immediate-v16` adds bounded W/X
ANDS-immediate and TST with explicit repeated/rotated bitmask decoding. Exact
semantics and fresh/reused receipts are in `docs/LOGICAL_IMMEDIATE.md` and
`docs/LOGICAL_IMMEDIATE_RESULTS.md` from repository root. Earlier sections retain
historical model meanings. Current app: `dist/AIRS.app`; previous v15:
`dist/logical-flags-v15/AIRS.app`.

Current model `arm64-bounded-logical-flags-v15` adds bounded W/X ANDS/BICS
register forms and TST, with LSL/LSR/ASR/ROR operands. Exact semantics and fresh/
reused receipts are in `docs/LOGICAL_FLAGS.md` and `docs/LOGICAL_FLAGS_RESULTS.md`
from repository root. Earlier sections retain historical model meanings. Current
app: `dist/AIRS.app`; previous v14: `dist/extended-flags-v14/AIRS.app`.

Current model `arm64-bounded-extended-flags-v14` adds bounded extended-register
W/X ADDS/SUBS operands. Exact semantics and fresh/reused receipts are in
`docs/EXTENDED_FLAGS.md` and `docs/EXTENDED_FLAGS_RESULTS.md` from repository root.
Earlier sections retain historical model meanings. Current app: `dist/AIRS.app`;
previous v13: `dist/shifted-flags-v13/AIRS.app`.

Current model `arm64-bounded-shifted-flags-v13` adds bounded LSL/LSR/ASR
shifted operands to W/X ADDS/SUBS register forms. Exact semantics and fresh/reused
receipts are in `docs/SHIFTED_FLAGS.md` and `docs/SHIFTED_FLAGS_RESULTS.md` from
repository root. Earlier sections retain historical model meanings. Current app:
`dist/AIRS.app`; previous v12: `dist/register-flags-v12/AIRS.app`.

Current model `arm64-bounded-register-flags-v12` adds unshifted W/X ADDS and
SUBS register forms, including CMP/CMN aliases and ZR operands. Exact semantics
and fresh/reused evidence are in `docs/REGISTER_FLAGS.md` and
`docs/REGISTER_FLAGS_RESULTS.md` from repository root. Earlier sections retain
historical model meanings. Current app: `dist/AIRS.app`; prior v11:
`dist/flags-v11/AIRS.app`.

Current model `arm64-bounded-flags-v11` adds bounded W ADDS and X ADDS/SUBS
immediate flag producers, including CMN/CMP aliases. Exact semantics and fresh/
reused receipts are in `docs/FLAG_PRODUCERS.md` and
`docs/FLAG_PRODUCERS_RESULTS.md` from repository root. Earlier sections retain
historical model meanings. Current app: `dist/AIRS.app`; v10 is preserved at
`dist/conditions-v10/AIRS.app`.

Current model `arm64-bounded-conditions-v10` adds condition codes EQ through LE
(0–13) to bounded branches and W CSEL. Exact semantics and fresh/reused receipts,
including the completed v10 native overview/detail check after UI-control recovery,
are in `docs/CONDITION_CODES.md` and `docs/CONDITION_CODES_RESULTS.md` from repository
root. Earlier continuation sections retain historical model meanings.

Current model `arm64-bounded-conditional-v9` adds bounded GT/LE return teardown
transfers with recognized successors. Exact semantics and fresh/reused receipts
are in `docs/CONDITIONAL_TEARDOWNS.md` and
`docs/CONDITIONAL_TEARDOWNS_RESULTS.md` from repository root. Earlier continuation
sections retain historical model meanings.

Current model `arm64-bounded-suffixes-v8` adds bounded restore-prefix transfers
to shared return suffixes. Exact semantics and fresh/reused receipts are in
`docs/SHARED_SUFFIXES.md` and `docs/SHARED_SUFFIXES_RESULTS.md` from repository
root. Earlier continuation sections retain historical model meanings.

Current model `arm64-bounded-teardowns-v7` adds independently checked differing
contiguous return teardowns. Exact semantics and fresh/reused receipts are in
`docs/DIFFERING_TEARDOWNS.md` and `docs/DIFFERING_TEARDOWNS_RESULTS.md` from
repository root. Earlier continuation sections retain historical model meanings.

Current model `arm64-bounded-returns-v6` adds multiple RET terminals with identical
bounded teardowns. Exact semantics and fresh/reused evidence are in
`docs/MULTIPLE_RETURNS.md` and `docs/MULTIPLE_RETURNS_RESULTS.md` from repository
root. Earlier continuation sections retain their historical model meanings.

Current model `arm64-bounded-dwarf-cfg-v5` adds bounded FDE recovery at direct
calls through forward CFGs. The exact intersection and fresh/reused evidence
are recorded in `docs/DWARF_CFG.md` and `docs/DWARF_CFG_RESULTS.md` from repository
root. Earlier continuation sections below describe historical model subsets.

Current continuation: `arm64-bounded-calls-v4` adds bounded compact-frame direct
calls through forward CFGs. See `docs/CFG_CALLS.md` (from repository root) and
`docs/CFG_CALLS_RESULTS.md` for exact semantics, fresh evidence and reused receipts.
Older model sections below retain their historical scope.

## 1. What a result means

AIRS is a bounded static diagnostic model. It compares a supported
metadata rule with symbolic caller-recovery state derived from a supported
function shape. It does not prove arbitrary execution, runtime memory validity,
exception personality behavior or whole-binary correctness.

Each finding has three independent dimensions: coverage, verdict and scope.
Coverage reports metadata presence and, for CFI, bounded evaluation status. Verdict records the comparison outcome.
Scope states which observation class was checked. Never infer one dimension
from another, and never collapse unresolved into agreement.

### Verdict lattice used by the starter

| Condition | Result |
| --- | --- |
| Missing rule, unavailable boundary, unsupported instruction/format/model, uncertain recovered value, or budget exhaustion | Unresolved |
| Fully supported model, at least one known recovery discrepancy, and no unknown required recovery value | Supported inconsistency |
| Fully supported model, at least one justified observation, and all required recovery identities agree | Agreement within scope |

If a modeled observation has both a known discrepancy and an unknown required
recovery value, the starter reports unresolved. This is a deliberate conservative
precedence rule. Future versions may expose a local discrepancy alongside a
separate incomplete-analysis status, but must version and explain that change.

Input-table corruption is a separate parse error. A supported inconsistency
does not by itself establish which compiler, linker, assembly author or runtime
component is responsible.

## 2. Synchronous and asynchronous interpretation

Apple compact unwind is used for exception unwinding; its existence does not
promise valid recovery at every arbitrary stopped instruction. Prologue and
epilogue transitions can require different treatment in a sampling profiler or
debugger. The LLVM CFI-validation discussion and existing stack-unwinding work
make this distinction material to an auditor's claims. [R3, R5 in
REFERENCES.md](REFERENCES.md)

The starter therefore has two supported observation scopes:

* **`synchronous_call_sites`:** frame-mode or supported DWARF comparisons at listed modeled direct
  BL suspension states. BL writes its next PC into LR. The callee is summarized
  under the documented ABI assumptions before caller recovery is compared.
* **`modeled_leaf_body`:** frameless or supported DWARF leaf structural comparisons before identified
  body instructions, after supported setup and before supported teardown. This
  is explicitly not asynchronous unwind validation or proof that an exception
  will be raised at those instructions.

`checked_pcs` records the call instruction address for call observations and the
body instruction address for leaf observations. A runtime adapter must not
reinterpret these as raw sampled PCs or normalized return PCs without an explicit
mapping. No runtime slide is applied by the engine.

Frame-mode functions without a supported direct call are unresolved in v0.
Frameless functions containing a call are unresolved. A lone RET without a
distinct supported body state is unresolved. These limits are intentional, not
parser failures or evidence of bad code.

## 3. Identity and address spaces

| Name | Meaning | Representation |
| --- | --- | --- |
| Container file offset | Byte position in a thin/FAT input file | Integer; includes the selected slice offset where relevant |
| Slice-relative file offset | Byte position from the selected Mach-O header | Integer; used by load commands/sections internally |
| Preferred VM address | Unslid image virtual address | Internal integer; lowercase hexadecimal string on the wire |
| Image-relative offset | Preferred address minus `__TEXT.vmaddr` | Hexadecimal string on the wire |
| Runtime address | Preferred address plus a verified process slide | Outside the starter's input/output interpretation |

Use the `__TEXT` segment base for compact function offsets. A page-zero segment
must not become that base. UUID, architecture/subtype and selected-slice digest
identify the image; the full-container digest records the original container.
Equal filenames or equal numeric addresses across builds do not establish
identity. A UUID alone is not a replacement for an exact-byte match in handoff.

All ranges are half open: `[start, end)`. The end does not belong to the range.
Within a page of compact-unwind entries the starts increase. An entry with the start
and the resolved encoding of the entry before it is a repeat: it is read once, adds no
range, counts toward the entry limit, and the report names it with the issue
`repeated_unwind_entries`. As with any other issue of the table, a function that spans
several ranges then stays unresolved. An equal start with another encoding, and any
start that goes back, refuse the image. The rule gives an image that was read before
the same report, so the model identity stays.

The sentinel supplies the final compact range endpoint. A finding ID includes
schema/model identity, selected-slice digest, architecture and function range.
It is stable for the same bytes, not a cross-build source-function identifier.

## 4. Function boundaries and rule joins

The parser reads function starts independently from unwind entries. Preferred
provenance is `LC_FUNCTION_STARTS`. Names may come from symbols, but aliases do
not create duplicate functions and interior labels must not split authoritative
function-start ranges. Symbol-only fallback is displayed as weaker provenance.

Executable sections with embedded data or relocations are visibly qualified.
The starter's semantic checker accepts only exact `lc_function_starts`
provenance. A range inferred from compact metadata alone cannot prove a complete
function and does not receive a semantic finding.

For a known start, the next supported start in the same executable section or
that section's end bounds the candidate function. This is still a model of the
available layout. Full decoding, a recognized return, and allowed trailing NOP
padding are additional requirements; start metadata alone does not prove that
every byte in the candidate range is semantically reachable code.

A compact rule can cover more than one function. That is accepted. A function
spanning multiple compact rules requires PC-sensitive selection and is unresolved
in v0. Never assign the first rule to every PC and then report an apparent
discrepancy caused by that shortcut.

## 5. Symbolic state and ABI assumptions

The model begins with symbolic identities for entry SP and registers x0–x30.
It can represent a known constant, an original register identity with a constant
displacement, an entry-SP-relative address, or an explicit unknown. Stack storage
contains only values written by supported instructions to known allocated slots.

The required caller state is entry SP and original x19–x30 identities. Original
x30 means the function's caller-return identity, not an assertion that x30 is an
ordinary callee-saved register. A direct BL changes LR; later restoration must be
modeled explicitly. Symbols can have equal concrete values on some executions,
but different symbolic identities do not establish restoration for arbitrary
allowed entry states.

A direct callee is summarized as ABI-conforming: it preserves SP and x19–x29,
and does not modify the caller's unescaped allocated stack storage. Volatile
registers become unknown. After recording the BL suspension state, resuming from
the callee makes LR unknown until restored. Callee code is not analyzed, and a
BL into the current function's own range is not summarized this way.

Passing a derived stack address to an unmodeled call could allow caller storage
to change, so such escapes are unresolved. The normal FP frame-chain assumption
is stated separately; it is not permission to assume arbitrary unknown memory
cannot alias saved slots.

The decoder accepts only explicitly implemented forms. Unsupported instructions
are errors in the model, not implicit no-ops. Word-size changes, indirect calls,
PAC instructions, SIMD accesses, unfamiliar hints and general branches require
new semantics before they can contribute to a supported result. See
[DECODER_SCOPE.md](DECODER_SCOPE.md) for exact forms.

## 6. Recovery rules checked in v0

For ordinary ARM64 frame mode, the compact rule restores caller SP from FP+16,
caller FP from the saved word at FP, and caller LR from FP+8. Selected integer
pairs are recovered in the order defined by the format/implementation. The lower
numbered register is at the higher address: the first selected pair begins with
its lower register at FP−8 and its higher register at FP−16. Subsequent selected
pairs continue downward. [R1, R2](REFERENCES.md)

The model compares all required preserved identities. If a metadata pair is
omitted but those registers still contain their original values at the checked
state, omission alone is not a discrepancy. If the needed value changed and the
rule cannot recover its original identity, a fully known supported comparison
can report an inconsistency. If the saved location was never modeled, report an
unknown, not a guessed value.

For the supported frameless leaf subset, there are no saved-pair flags. The
encoded stack field gives stack size in units of 16 bytes; the comparison checks
that body SP plus that size recovers entry SP and that required register
identities remain available. [R1](REFERENCES.md)

Authenticated LR frame mode `0x05`, ordinary ARM64e/PAC behavior, SIMD saved
pairs and frameless saved-pair semantics remain unresolved. Preserve mode `0x05`
as its own metadata mode. It must not be decoded as ordinary `0x04` frame mode.

## 7. Complete-function requirements

A supported result requires all of the following:

1. Accepted ordinary ARM64 image and independent code-only function provenance.
2. One metadata rule covering the complete candidate function range.
3. Supported nonzero mode/encoding fields, with no unimplemented save semantics.
4. A nonempty aligned function within configured limits.
5. Complete decoding using the explicit whitelist.
6. A recognized RET x30; only NOP padding may follow it.
7. A supported setup/body/teardown shape with no unmodeled SP/FP transition in
   the body and at least one justified observation.
8. A complete modeled return restoring entry SP and original x19–x30.
9. No unknown value in any required recovery comparison.

These conditions establish the scope of a static comparison. They are not a
formal proof of actual control-flow reachability, runtime stack validity,
exception correctness or every possible interruption point.

## 8. Limits and uncertainty

Defaults are defined in `types.Limits`: 512 MiB input, 4,096 load commands,
4,096 sections, 50,000 functions, 200,000 unwind entries, 16,384 instructions
per function and 1,000,000 candidate instructions per audit. An additional cap
allows 256 observations per function, 32 retained evidence entries per function
and 8,192 evidence entries per report. The parser has
additional bounded FAT, symbol and decoded-name ceilings documented in code.
Native and imported audit reports are bounded to 64 MiB. Generated JSON is also
capped at 64 MiB before output commit; an oversized serialization produces a
clear error and no partial file. Effective limits are recorded in
`analysis_config.limits`. Baseline comparison identifies differing or missing
configurations as an interpretation note.

Observation exhaustion makes the function unresolved. Evidence-display
truncation does not stop recovery comparison: all collected values are checked,
any unknown still overrides mismatches, and a supported inconsistency retains a
concrete discrepancy. The report states when retained evidence is a sample.

A global analysis budget does not remove functions from the report. It produces
unresolved results for those that cannot be analyzed. Parser limits fail with
a stable input-error code before unsafe iteration. Limits may be configurable
in a later preview, but changing them must not change the meaning of a verdict.

Historical `arm64-linear-v1` preserves DWARF references without evaluating
FDEs. `arm64-linear-dwarf-v2` adds only the subset in [DWARF_CFI.md](DWARF_CFI.md):
exact FDE/function joins, bounded rows and supported recovery at the existing
observation scopes. Merely finding `__eh_frame` or an in-range offset still
establishes neither evaluated CFI nor an asynchronous promise. Other CFI remains
unresolved. Evaluated metadata coverage is separate from supported verdicts.

## 9. Report and comparison invariants

Summary counts must equal actual findings. Supported findings need checked PCs,
present metadata and compatible scope. Known-model imports additionally require
the exact architecture, boundary and encoding relationships that the analyzer
supports. Unknown future model strings are preserved; comparisons with the
current model are ambiguous rather than silently equivalent.

For exact bytes, numeric offsets identify the same function range. Equivalent
hexadecimal formatting must not create added/removed rows. Across builds,
unique eligible symbol names are review candidates only. Generic entry/section
labels and generated address-shaped labels provide no cross-build symbol evidence
(see GENERATED_SYMBOL_MATCHING.md). Unnamed and duplicate-name
functions need future identity work; no nearest-address heuristic is used.

Saved-report comparisons can explicitly pair cross-build findings through the
API/CLI (MANUAL_FUNCTION_PAIRS.md). Pairs must be one-to-one and refer to IDs in
the selected reports. They record user review selection, not proven function
identity. Exact-image offsets remain authoritative; model/configuration mismatch
remains ambiguous. Pairing does not change source findings or analysis scope.

Every handoff preserves the evidence's source model and address space. The
destination must verify exact selected-image identity before applying the range.
Imported-report validation is not a signature or a claim that the imported
analysis was actually run.

## 10. Changing the model

When adding a supported instruction or rule family, document its consumed state,
produced state, alias behavior, unknown propagation and observation scope. Add
reviewed owned examples and a meaningful boundary test. Changes that alter the
meaning of supported results require a new analysis-model version and explicit
comparison behavior. Keep schema versioning separate from analysis semantics.


## 11. Source annotations are independent evidence labels

Optional source_annotations v1 binds a companion dSYM to the original report's
container/selected-slice identity and maps existing function-entry preferred PCs.
It cannot change code identity, function boundaries, checked scope, denominator,
recovery evidence or verdicts. Missing/ambiguous source stays explicit; matching
a dSYM does not evaluate CFI. Available local source contents are not verified
against the build. No source label establishes cross-build function identity.
See [SOURCE_ANNOTATIONS.md](SOURCE_ANNOTATIONS.md) for the bounded format and
[C10_RESULTS.md](C10_RESULTS.md) for actual evidence.


## 12. Bounded v3 leaf control flow

`arm64-bounded-cfg-v3` retains the v2 linear/CFI rules and adds only the
instruction/path subset in [BOUNDED_CFG.md](BOUNDED_CFG.md). Both unknown
conditional successors are retained with separate states at reconvergence.
Agreement requires every conservative body path-state to recover caller
identities and every terminal state to restore them. A supported inconsistency
needs a known-reachable concrete mismatch; a possible-only bad path is unresolved.
Required unknowns and resource exhaustion still override discrepancies.

The new subset is forward-only compact-frameless leaf code, with one shared
setup/teardown shape and exact ordinary ARM64 subtype. W writes zero-extend
and cannot preserve full-X identity by assumption; partial stack writes
invalidate overlapping saved words. Calls, loops, indirect edges and DWARF CFG
remain unresolved. Scope stays modeled_leaf_body; no async/all-PC claim follows.
Historical model versions remain separately interpreted.


## 13. Optional exact-body review evidence

Explicit API/CLI opt-in can add bounded exact-byte fingerprints to existing
supported functions; see FUNCTION_BODY_FINGERPRINTS.md. This evidence preserves
encoded immediates and is not relocation-insensitive or function-identity proof.
It cannot affect findings, checked PCs, analysis budgets or comparison signatures.
Imported annotations receive structural validation, not byte verification. The
native app keeps this option off; automatic matching is not part of this producer.


## 14. Optional exact-body candidate selection

Saved-report API/CLI comparison can opt into unique remaining exact-body review
candidates (EXACT_BODY_CANDIDATES.md). Established manual/symbol matches and exact
image offsets retain precedence; ambiguous symbol groups and duplicate body keys
are not guessed. Imported digests are structurally admitted but unauthenticated.
Model/configuration differences remain ambiguous and body equality cannot override
changed finding signatures. This comparison phase does not change unwind findings.


## 15. Native fingerprint preservation

Native FunctionInfo can retain optional exact-byte body fingerprints through its
typed codec (NATIVE_BODY_FINGERPRINT_CODEC.md). Missing evidence remains absent;
null, extra fields and contradictory context reject. Imported digests are not
rehashed or authenticated. Native production/matching defaults and analysis
semantics remain unchanged; numeric normalization is explicitly qualified.


## 16. Native comparison-context facts

Native typed comparison records preserve optional configuration/candidate status
and bounded one-to-one manual-pair metadata (NATIVE_COMPARISON_CONTEXT.md).
Absence remains unavailable, explicit false/empty values retain meaning, and
malformed selections reject. Import does not bind IDs to source reports,
authenticate evidence, recompute matches or change row classifications. Native
production/matching defaults and analysis semantics remain unchanged.


## 17. Explicit native manual-endpoint binding

An opt-in Data API can bind recorded manual endpoints and row verdict/scope facts
to two admitted audit reports (MANUAL_PAIR_SOURCE_BINDING.md). Declared image/model
flags must agree, and pair rows must correspond one-to-one. This is not digest
authentication, configuration-identity verification, change-signature computation
or validation of other match bases. It supplies no automatic native activation
or full comparison-readiness claim.


## 18. Explicit native manual-pair compatibility

The optional compatibility helper extends endpoint binding with original saved
configuration comparison (MANUAL_PAIR_COMPATIBILITY.md). Reported change status,
when present, must match source configurations; differing configurations or models
require ambiguous manual rows. Two legacy omissions compare equal without
inventing defaults. This does not authenticate evidence, recompute change
signatures, qualify nonmanual rows or activate native workflows.


## 19. Explicit native manual-row change evidence

The opt-in manual change validator extends source and compatibility prerequisites
with the host's selected finding signature (MANUAL_PAIR_CHANGES.md). Compatible
manual rows require the recomputed changed/unchanged label; incompatible rows
remain ambiguous. Relative addresses preserve sign and exact free-form strings
retain wire distinctions. Names and explanatory prose are not change evidence.
This does not authenticate selected reports, validate nonmanual rows or summaries,
activate matching, establish function identity, or change engine model semantics.


## 20. Explicit comparison row accounting

The opt-in row accounting validator (COMPARISON_ROW_ACCOUNTING.md) checks category
shapes, per-side selected endpoint uniqueness and exact summary totals over bounded
recorded rows. A selected ambiguous pair counts as matched; unselected ambiguity
groups do not invent matches. Typed endpoint facts follow selected IDs. This is
neither source completeness nor identity/matching/signature verification. Existing
decoding, native workflow activation and engine model semantics remain unchanged.


## 21. Explicit selected-source facts across comparison rows

The opt-in selected-source validator (COMPARISON_SOURCE_FACTS.md) composes row
accounting and existing source-context/manual-endpoint checks, then binds every
selected baseline/current ID and its verdict/scope to the corresponding admitted
source finding. Unknown IDs fail rather than disappearing. Omitted ambiguity
endpoints do not imply source completeness. Matching semantics, configuration
identity, nonmanual signatures, binary authenticity and GUI activation remain
separate; engine model semantics are unchanged.


## 22. Explicit observation labels for all selected pairs

The opt-in matched-label validator (MATCHED_CHANGE_LABELS.md) composes selected
source facts and manual verification, then applies the shared host observation
signature to other two-endpoint rows. Comparable pairs require changed/unchanged;
model/configuration differences require ambiguous. Unselected groups and one-sided
rows do not invent pairs. This does not verify matching-basis semantics, source
completeness, source-function identity, original binary bytes or GUI behavior.
Default decoding, matching and engine model semantics remain unchanged.


## 23. Explicit exact-image offset authority

The opt-in exact-image validator (EXACT_IMAGE_OFFSET_ROWS.md) composes prior source,
accounting and observation checks. Cross-image rows cannot claim exact-image
matching; same-image rows require canonical numeric offset groups. Only singleton
side groups select IDs, multiplicity stays ambiguous, and unique one-sided groups
remain added/removed. This checks declared groups against admitted source reports,
not original bytes, source completeness or cross-image matching semantics. Default
matching/decoding, GUI activation and engine model semantics remain unchanged.


## 24. Explicit unique-symbol pair evidence

The opt-in unique-symbol pair validator (UNIQUE_SYMBOL_PAIRS.md) composes existing
source/accounting/observation and exact-image rules. Selected cross-image symbol
pairs require exact usable wire names, canonical symbol keys and singleton source
groups after validated manual pins. Missing or generated names and hidden duplicates
cannot provide symbol evidence. One-sided groups, body/other bases, source
completeness, source-function identity and binary authenticity remain separate.
Default matching/decoding, GUI activation and engine model semantics are unchanged.


## 25. Explicit exact-body pair evidence

The opt-in native body-pair validator (BODY_CANDIDATE_PAIRS.md) composes prior
source, accounting, observation, offset and symbol checks. Selected body rows
require explicit opt-in, matching architecture/subtype, equal admitted fingerprint
tuples and canonical keys. Post-manual source buckets exclude established symbol
pairs but retain ambiguous-group blockers; only unique standalone endpoints select.
Imported digests remain unauthenticated, omitted candidates remain unverified,
and matching defaults, engine semantics and native GUI workflows are unchanged.


## 26. Explicit duplicate-symbol group evidence

The opt-in duplicate-symbol validator (DUPLICATE_SYMBOL_GROUPS.md) composes prior
source, accounting, observation, offset, symbol-pair and body-pair checks. Declared
symbol keys must name existing usable source groups after validated manual pins.
Source-name multiplicity requires ambiguous classification and selects only actual
singleton sides; body matching cannot consume these blocked groups. Unselected
ambiguity without multiplicity rejects, while incompatible selected unique pairs
retain their prior ambiguous labels. Singleton one-sided matching outcomes,
completeness, binary authenticity and GUI activation remain separate.


## 27. Explicit singleton symbol outcomes

The opt-in one-sided symbol validator (ONE_SIDED_SYMBOL_ROWS.md) composes prior
validation and binds declared singleton added/removed rows to exact source groups
after manual pins and eligible body selection. Omitted body rows cannot restore
consumed endpoints. Missing body status remains unavailable: affected outcomes
refuse, while outcomes independent of that status can be checked. Established
symbol pairs cannot hide one endpoint. Completeness, unmatched/future matching,
binary authenticity, GUI activation and engine semantics remain separate.


## 28. Explicit unmatched-row evidence

The opt-in unmatched-row validator (UNMATCHED_ROWS.md) composes prior comparison
validation. Declared unmatched rows require one exact side-specific source ID,
a canonical key, the corresponding added/removed label and a host-unusable name.
Validated manual pins and eligible body pairs consume endpoints independently of
imported row omissions. Missing body status remains unavailable when consumption
could affect the row. Native source-name admission, omitted groups, future bases,
completeness, binary authenticity, GUI activation and engine semantics are unchanged.


## 29. Explicit recorded matching-policy consistency

The opt-in matching-policy validator (MATCHING_POLICY.md) composes declared-row
checks and requires a known host basis vocabulary. Canonical policy metadata follows
validated nonempty manual selections and explicit true body opt-in; missing status
remains unavailable, not an invented false value. Body opt-in stays recorded when
same-image or subtype authority prevents selection. Unknown policy/basis strings
reject only at this explicit boundary. Complete producer reconstruction, remaining
field semantics, source identity, binary authenticity and GUI activation are not
established; generic decoding and matching defaults remain unchanged.


## 30. Explicit canonical manual-pair keys

The opt-in manual-key validator (MANUAL_PAIR_KEYS.md) composes recorded-policy
and prior declared-row checks. Manual review keys require the exact ordered
baseline/current selected IDs under the host's canonical namespace. Pin membership,
source facts, compatibility and observation labels remain prerequisites. Keys do
not establish identity, authenticity or complete output. Earlier APIs retain their
existing key scope; generic decoding, producer defaults and GUI behavior are unchanged.


## 31. Explicit selected function-name facts

The opt-in selected-name validator (SELECTED_FUNCTION_NAMES.md) composes canonical
manual keys and prior declared-row checks. A selected current source name takes
precedence over a selected baseline name; exact UTF-8 labels preserve empty and
generated names without normalization or display fallbacks. Rows with neither
endpoint selected retain an unverified representative label. This checks saved
presentation facts, not authenticated symbols, source-function identity or complete
producer output. Earlier APIs, decoding, matching and GUI behavior are unchanged.


## 32. Explicit unselected symbol-group names

The opt-in unselected-symbol name validator (UNSELECTED_SYMBOL_NAMES.md) composes
selected-name and prior declared-row proofs. Symbol rows with no selected endpoint
must retain the exact UTF-8 source-group name established by canonical key and
post-pin membership validation. Unselected exact-offset representative labels
remain outside this boundary. This is presentation consistency, not identity,
binary authentication or complete-output reconstruction; earlier APIs and native
workflows retain their scope.


## 33. Explicit unselected exact-offset representative names

The opt-in offset-name validator (UNSELECTED_OFFSET_NAMES.md) composes earlier
symbol-group and selected-name checks. Exact-image rows without selected endpoints
must use the first current group member's name in recorded finding order, falling
back to the first baseline member only when the current group is absent. Names
are exact UTF-8 presentation facts, including empty/generated names. Numeric
offsets, source membership and multiplicity remain prerequisites from composition.
Recorded source order is not authenticated; complete output, identity and native
activation remain separate. Earlier APIs and defaults retain their scope.


## 34. Explicit canonical declared-row ordering

The opt-in row-order validator (CANONICAL_ROW_ORDER.md) composes all prior
declared-row/name checks and requires strictly ascending complete row keys in
raw UTF-8 lexical order. This matches the producer's Unicode scalar sorting,
preserving spelling and avoiding numeric, localized or display-name sorting.
It does not reorder input. Empty, singleton and ordered partial comparisons
remain possible; completeness, authenticity, identity and native activation
remain separate. Earlier APIs, decoding and matching defaults retain their scope.


## 35. Explicit same-image saved-report group coverage

The opt-in same-image coverage validator (SAME_IMAGE_ROW_COVERAGE.md) composes
all prior declared-row/name/order proofs and explicitly requires same-image
authority. Declared canonical keys must cover the union of numeric offset groups
in both admitted saved reports. Duplicate findings and alternate source spellings
contribute one group each. Empty same-image snapshots may have empty coverage;
cross-image use refuses even when empty. Coverage does not establish original
binary-function completeness, authenticity, identity or exact remaining producer
fields. Earlier APIs retain partial-output scope; defaults and GUI behavior are
unchanged.


## 36. Explicit-body-disabled cross-image saved-report coverage

The opt-in body-disabled coverage validator (BODY_DISABLED_ROW_COVERAGE.md)
composes declared-row/name/order proofs and requires cross-image sources with
explicitly false body status. Expected raw UTF-8 keys include validated manual
pairs and remaining usable-name symbol or side-specific unmatched groups after
pins. Duplicate raw names collapse; generated labels retain separate side keys.
Missing/enabled body status and same-image use refuse, even for empty sources.
This adds saved-report omission detection, not original-binary completeness,
authenticity, identity, exact remaining fields or native activation. Earlier APIs
retain partial-output scope; defaults are unchanged.


## 37. Explicit-body-enabled cross-image saved-report coverage

The opt-in body-enabled coverage validator (BODY_ENABLED_ROW_COVERAGE.md)
composes declared-row/name/order proofs and requires cross-image sources with
explicit true body status. The existing body projection, guarded by equal source
architecture and exact subtype, supplies all required body keys after manual pins.
Consumed endpoints are excluded per side before rebuilding remaining symbol and
unmatched groups. Established symbols and duplicate blockers retain precedence.
Model/configuration incompatibility retains ambiguous labels without suppressing
coverage. Missing/false status or same-image use refuses, even when empty. Coverage
is limited to saved-report groups, not original bytes, function identity, complete
remaining producer fields or GUI activation. Earlier APIs/defaults retain scope.


## 38. Explicit covered saved-report comparison decoding

The opt-in covered decoder (COVERED_COMPARISON_DECODE.md) bounds comparison bytes
before existing generic admission. It selects same-image coverage while preserving
body metadata, or the explicit false/true cross-image coverage branch. Missing
cross-image body status refuses. Composed source-context checks reject forged
dispatch flags. The decoded modeled fields are returned unchanged; generic decode,
matching defaults and native workflows retain their scope. Success establishes
saved-report group coverage plus composed field checks, not authenticated bytes,
function identity, every producer field or GUI acceptance.


## 39. Explicit producer body-option metadata

New comparisons always serialize the validated body-candidate Boolean, including
false for the existing default (EXPLICIT_BODY_STATUS.md). This additive wire field
records caller configuration independently of fingerprint presence or phase output.
Matching, policy suffixes, limitations, precedence and schema/model versions retain
their meaning. Historical absent metadata remains unavailable; no decoder default
or source report mutation is introduced. Native caller activation and runtime
acceptance remain separate.


## 40. Opt-in covered batch comparison acceptance

The explicit covered batch policy (COVERED_BATCH_COMPARISON.md) delegates to the
bounded covered decoder at the existing acceptance point, before budget decrement
or payload/model storage. Validation failures remain unavailable with no accepted
comparison fields; later pairs continue under existing progress/cancellation
rules. The policy is immutable per runner. The exact no-argument initializer and
GUI callers retain legacy acceptance; source pairing, retained reports and export
contracts are unchanged. This is source/unit integration, not GUI activation,
authenticated bytes, function identity or native workflow acceptance.


## 41. Structural comparison schema vocabulary

The baseline-diff v1 schema and generator (COMPARISON_SCHEMA_ALIGNMENT.md) admit
the four supported policies and five bases. Optional body status is Boolean;
optional manual pairs are bounded exact two-ID objects with strict endpoint text
shape. Historical absence remains valid. This structural contract does not prove
bijection, source membership, metadata consistency, coverage, authenticity or
identity; explicit native validators retain those scopes. Runtime dependencies,
matching defaults, other schema contracts and GUI behavior are unchanged.


## 42. Owned producer/native coverage integration controls

The producer coverage controls (PRODUCER_COVERAGE_BRIDGE.md) join existing Python
comparison generation to the covered native decoder through strict batch acceptance.
Exact serialized strings and independent expected counts/bases/status preserve the
protocol boundary. Synthetic digests are placeholders; mutations isolate missing
groups and foreign source endpoints while retaining structural validity. These
controls do not change matching or GUI activation, authenticate bytes, establish
analysis truth or prove packaged-engine transport and original-binary completeness.


## 43. Owned producer/native observation-label parity

The separate observation controls (PRODUCER_OBSERVATION_PARITY.md) qualify the
producer/native signature boundary for reason sorting with duplicate preservation,
relative addresses, checked-PC ordering, raw evidence text and presentation-only
messages. Expected changed/unchanged labels are independently prescribed; flipped
labels with consistent accounting must refuse strict acceptance. Existing matching
and observation implementations remain unchanged. Synthetic saved-report parity
does not prove machine-code equivalence, analysis truth, regression severity,
authenticity, packaged transport or GUI acceptance.


## 44. Batch acceptance policy provenance

The immutable batch-result policy (BATCH_ACCEPTANCE_POLICY.md) records requested
legacy or covered acceptance before initial progress. Strict export includes its
policy string through success, refusal, cancellation and unpaired outcomes; legacy
export omits the new field. Existing four-label result construction defaults to
legacy, and runner defaults are unchanged. The field is not a success certificate:
row state and accepted payload presence remain authoritative. Export performs no
revalidation, and manually constructed metadata is not portable proof, identity,
authentication or GUI activation.

## Swift synchronous error-flow recovery

`swift-sync-error-edges-v1` is a separate structural model, exposed through
`swift-error-flow`. Its exact declaration subset, bounded alias window, explicit
scan/detail completeness and excluded claims are specified in SWIFT_ERROR_FLOW.md.
Its candidates do not enter unwind agreement or inconsistency accounting.

The opt-in `swift-sync-error-region-v1` supplement admits only bounded structural
error-fallthrough intervals ending at a forward success entry. Opaque calls and
raw targets are retained without return, reachability, exclusive-entry or
postdominator proof. Region refusal preserves the underlying edge result.
SWIFT_ERROR_FLOW.md specifies the 16-word and already-scanned-prefix limits.

The additional opt-in `swift-region-direct-entries-v1` validator checks only
caller-local direct B/BL/conditional/register-test branch targets into each
candidate half-open interval. Unknown words or partial caller coverage prevent
an absence result; observed conflicts remain visible with exact counts and
bounded details. It never establishes exclusive entry, indirect/external-entry
absence, reachability, a postdominator or handler semantics. Default edge/region
reports and unwind verdicts remain unchanged. See SWIFT_ERROR_FLOW.md.

The opt-in `swift-structural-presentation-v1` consumer assigns blocked, unresolved
or eligible_structural_only presentation status to retained producer candidates.
Only complete, consistent caller-local direct validation can enable a labeled
bounded structural display plan. Source reconstruction is always disabled;
indirect/external entry, reachability, call return and handler meaning remain
unproven. The consumer does not admit arbitrary saved reports. Default analysis
and unwind results remain unchanged; see SWIFT_ERROR_FLOW.md.

The bounded Swift text renderer consumes current in-process producer facts only.
Eligible structural plans, blocked/unresolved evidence, raw post-call/region words,
opaque targets, full source counts and proof limits remain distinct. Renderer
row/byte caps never widen eligibility or source claims. Rendering failure returns
no partial text; default JSON and unwind semantics remain unchanged. See
SWIFT_ERROR_FLOW.md for explicit caps and qualification scope.

Edge model `swift-sync-error-edges-v2` adds only exact ordinary synchronous
untyped Int-to-Void throwing free-function declarations (`yySiKF`), retaining the
previous Int-to-Int mapping. Historical v1 results keep their identity. Region,
entry, presentation and unwind semantics remain unchanged; the owned later-
epilogue jump remains a region refusal. See SWIFT_ERROR_FLOW.md.

Region/entry/presentation v2 adds bounded shared restore/return tails for a terminal
error-arm B past a separate straight-line success arm. The error interval excludes
both success and tail words. Eight-word success/tail caps, narrow SP-restore shape,
complete scanned-prefix evidence and exact expected-edge exemptions are required.
Other caller-local direct entries conflict, unknown coverage withholds eligibility,
and blocked/unresolved text retains all bounded interval evidence. Edge identity,
default output and unwind semantics are unchanged. Historical region-v1 refusal
of the owned later-epilogue example is superseded only within this new component
scope. Restored state, reachability and reconstructed Swift remain unproven. See
SWIFT_ERROR_FLOW.md for qualification and limits.

Region v3 additionally admits a final SP post-indexed LDP of distinct callee-saved
registers with a positive 16-byte-aligned increment up to 496, immediately followed
by exact RET x30. Both words must fit the existing tail budget and scan prefix.
It reuses the existing decoder and direct-entry guards; other component identities,
default output and proof limitations remain unchanged. The tail's restored-state
claim remains false. See SWIFT_ERROR_FLOW.md for focused qualification.

Region v4 additionally admits exact raw ADD SP,X29,#0 only as the start of an
adjacent ordered SP-post-index LDP X29,X30 / RET X30 sequence. Existing positive
aligned increment and caller/tail bounds apply to all three words. Other reset
aliases/forms or intervening words decline. It reuses the existing decoder,
entry guards and presentation contracts without proving FP provenance, stack
balance, restored state or unwind correctness. See SWIFT_ERROR_FLOW.md.

Region v5 adds bounded success-fallthrough / error-forward XCBNZ layouts only
when a terminal success-arm B skips a bounded straight-line error arm into an
existing qualified shared tail. Error, success and tail intervals remain separate.
Entry v3 exempts only the exact recorded test-to-error and success-exit-to-join
edges; other cross-arm/tail direct entries conflict. Presentation v3 binds this
geometry and complete success evidence before structural display. Declines retain
partial inspected success words with explicit completeness, without publishing
out-of-range targets as VM addresses. Edge v2/default output and unwind verdicts
are unchanged; no runtime or source-reconstruction proof is added. See
SWIFT_ERROR_FLOW.md for bounds, historical component scopes and qualification.

Edge v3 adds exact ordinary parameterless synchronous untyped throwing free
functions returning Void (`yyKF`) to the bounded declaration matcher. Parameter
metadata is a fresh empty list; prior Int-parameter mappings retain their facts.
Other parameterless returns, async/typed/generic/method/thunk forms still refuse.
Region v5, entry v3, presentation v3 and unwind identities are unchanged. One new
owned compiler case and focused source/CLI/renderer controls qualify this subset;
symbol declarations do not authenticate runtime targets. See SWIFT_ERROR_FLOW.md.

## Parameterless throwing Int extension

Edge v4 adds only exact `SiyKF` free-function declarations: no parameters and
Swift.Int result, ordinary synchronous untyped throws. Prior declaration facts
remain unchanged. Other result types, methods, async, typed throws, generics and
thunks remain refused. Region v5, incoming v3 and presentation v3 are unchanged;
source reconstruction and runtime identity proof remain disabled.

Five new focused tests and 38 affected declaration/renderer/component controls
passed in composed runs. One initial test incorrectly compared a declaration
with a call record containing additional attribution fields; only that changed
test was rerun after correcting its comparison. Existing owned-image results
are reused for their original signatures; this extension has synthetic source
and renderer qualification, not a new compiled-image or installed-app claim.

## Bounded success-result evidence

When structured presentation is requested, `swift-success-result-v1` records
whether x0 is preserved along the recorded success path of an exact Swift.Int
throwing call. Swift's ARM64 calling-convention summary assigns the first integer
result to x0. The new result requires eligible caller-local structural evidence
and the existing bounded shared return tail. It reuses admitted caller bytes,
with at most eight post-call words, eight success-arm words and eight tail words.
Post-call NOP and MOV to other registers, success NOP and MOV/MOVZ/MOVN to other
registers, and the exact terminal success branch to the shared join are admitted.
The existing tail whitelist restores x19..x30, adjusts SP and ends in RET x30.
Any x0 write, call, unknown operation, unsupported return, incomplete entry check
or missing shared tail withholds the candidate. Even x0 self-copy is declined
by this initial conservative subset.

The candidate describes selected-path register preservation only. Runtime value,
path exclusivity, caller return type and source-reconstruction proof remain false.
No error-arm result is inferred. Default edge-only output and edge v4, region v5,
incoming v3 and presentation v3 identities are unchanged. JSON carries raw bounded
path evidence; text exposes the same scoped result with explicit omission counts.
The text renderer accepts prior reports lacking the optional result model, but
requires the current model when result evidence is present.

Twelve new focused methods passed in composed runs, including both arm layouts,
x0 clobbers, post-call writes, call/unknown/return refusals, partial scans, direct
side entries, unsupported declarations, default-output isolation and CLI JSON/text.
Exact 24-word coverage and each independent one-word overflow were checked;
text displays the success-result model identity. Independent semantic review
found no false-preserved-result blocker.
Forty-nine affected renderer, declaration, forward-arm and shared-tail controls
passed once. Existing owned-image results are reused only for their original
scopes; this increment has synthetic analysis/CLI qualification and no new native
app, compiled-image, installed-app or release qualification.

## Bounded success-result copies

Success-result v2 adds live 64-bit MOV result-copy tracking across existing
bounded post-call/success paths. Overwritten copies are removed and XZR is
excluded; x0 must hold a live copy before the existing return tail. Copied
candidates are distinguished from direct preservation. Other component models,
24-word maximum and all proof restrictions are unchanged. Eight new and
25 affected synthetic controls passed. See SWIFT_ERROR_FLOW.md for exact scope.

## Success-entry return-tail recovery

Success-result v3 recognizes the existing bounded return-tail whitelist directly
at a success entry equal to the recorded error join. Complete caller-local direct
entry checks protect the entire tail, with only exact test/terminal-error-branch
exemptions. Unsupported or conflicting evidence withholds the result; all runtime
and source proof flags remain false. Thirteen new and 33 affected synthetic/CLI
controls passed. See SWIFT_ERROR_FLOW.md for exact limits and evidence scope.

## Bounded success-path constants

A separate success-constant v1 component tracks complete 64-bit literal patterns
assigned within an eligible bounded success arm and retained through its shared
return tail. It starts with no incoming constants, uses only existing MOVZ/MOVN
and MOV decoding, and distinguishes literals from call-result preservation.
Evidence is at most 16 words; runtime, caller-type, exclusive-path and source
proofs remain false. Twelve new and 46 affected synthetic/CLI controls passed.
See SWIFT_ERROR_FLOW.md for exact scope and exclusions.

## Bounded error-arm constants

Error-constant v1 reuses the success constant rules on eligible bounded error
intervals, clearing all known constants at every opaque call. Known x0 bits must
be assigned after the last call and survive the validated shared return tail.
Call return and handler/source/runtime meaning remain unproven. Evidence stays
within 24 words; prior models are unchanged. Thirteen new and 58 affected
synthetic/CLI controls passed. See SWIFT_ERROR_FLOW.md for exact scope.

## Bound return-choice summaries

Return-choice v1 combines eligible same-call, same-tail success/error evidence
into a structural summary. It requires an error literal and an unambiguous
success literal or direct/copied call result. Missing or inconsistent outcomes
remain unresolved. Literal equality is unknown for a call-result/literal pair;
all runtime/source proof restrictions and existing models remain unchanged.
Twelve new and 38 affected synthetic/CLI controls passed. See SWIFT_ERROR_FLOW.md.

## Owned return-choice layout coverage

A fresh optimized owned Swift input qualified two Int throwing-call layouts.
Error-constant v2 and return-choice v2 close the observed success-entry-tail gap
by binding to the already validated result candidate, exact tail words, call and
entry identities and x0. Explicit source/layout guards reject mixed metadata.
Eleven new and 50 affected synthetic/CLI controls passed; a seven-word replay
of retained owned evidence qualified the changed boundary without rebuilding,
rehashing or readmitting the binary. See SWIFT_ERROR_FLOW.md for evidence scopes.

## Literal outcomes after Void validation calls

Existing admitted throwing Void declarations can now supply caller-assigned
literal outcome evidence through success-constant v2, error-constant v3 and
return-choice v3. X0 is never treated as a Void call result or assumed literal;
explicit selected-arm assignments are required. Bounds, entry checks and proof
restrictions remain unchanged. Eleven new and 61 affected controls passed; a
nine-word retained owned-example replay qualified the new helper context without
recompilation, rehashing or readmission. See SWIFT_ERROR_FLOW.md for exact scope.

## Known-seeded MOVK outcome literals

Bounded success/error arms now admit decoded 64-bit MOVK. Complete known values
receive exact lane replacement; unknown values remain unknown. Result aliases
are invalidated at the updated destination. No W-width, post-call-window or
return-tail support is added. Region v6 and the updated outcome model identities
retain existing bounds and proof restrictions. Thirteen new and 171 affected
synthetic/CLI controls passed with independent review. See SWIFT_ERROR_FLOW.md.

## Zero-extended W move-wide outcomes

A Swift-local adapter admits exact W MOVZ/MOVN seeds using existing move-wide
field decoding, with reserved shifts rejected and original words retained.
Literal patterns zero-extend from 32 bits; result aliases are invalidated at the
written destination. Core decoding/admission, post-call windows and return-tail
whitelists remain unchanged. Twelve new and 218 affected synthetic/CLI controls
passed. See SWIFT_ERROR_FLOW.md for model identities, bounds and exclusions.

## Known-seeded W MOVK outcome updates

Bounded arms now admit the existing decoded W MOVK form. Known values receive
exact lane replacement with zero extension; unknown values stay unknown and
written result aliases are invalidated. Decoder/admission, entry classification,
post-call windows, tail whitelists and evidence limits retain prior scope.
Twelve new and 196 affected controls passed in composed runs with independent
review. See SWIFT_ERROR_FLOW.md for model identities and qualification limits.

## Canonical W-register outcome copies

Exact unshifted W MOV copies now propagate known zero-extended literal patterns
within bounded outcome arms. Unknown sources invalidate constants; W copies do
not preserve original 64-bit call-result aliases. The existing logical decoder
is reused through a local canonical-alias adapter. Core decoding, post-call
windows, return tails and evidence limits retain prior scope. Twelve new and
208 affected synthetic/CLI controls passed. See SWIFT_ERROR_FLOW.md for details.

## Owned W outcome qualification

One fresh optimized Swift fixture qualified two throwing-Void handler outcomes:
32-bit literal assembly and W-versus-X all-ones width. The first 205-word scan
retained all 17 calls, recovering two candidates and declining 15. Twenty-two
captured words matched retained disassembly and relocated regression fixtures;
six new regression/CLI methods passed. Analyzer semantics are unchanged and
prior checks are reused. W-copy compiler coverage remains open because no such
word was emitted. See SWIFT_ERROR_FLOW.md for exact scope and acceptance limits.

## Scalar SP restore-tail candidates

Bounded return tails now admit existing unsigned 64-bit SP-relative LDR into
x19..x30 at scaled offsets through 4096 bytes. No x0, W-width, FP-base or indexed
load is added. Tail/prefix/entry bounds remain unchanged and restored-state/frame
proof stays false. Twelve new and 226 affected synthetic/CLI controls passed
with independent review. See SWIFT_ERROR_FLOW.md for model scopes and limits.

## Terminal scalar post-index tail candidates

Bounded tails now admit SP post-index 64-bit LDR into x19..x30 with positive
16-byte-aligned increments through 240, immediately followed by RET x30. Local
word decoding reuses existing field/sign helpers; explicit writeback evidence
does not establish frame or runtime state. Bounds, source proof restrictions
and arm/post-call subsets retain prior scope. Twelve new and 272 affected
synthetic/CLI controls passed. See SWIFT_ERROR_FLOW.md for model identities.

## Exact split FP/LR restore tails

After an exact FP-to-SP reset, a bounded LDR x30,[sp,#8], post-index LDR
x29,[sp],#16 and RET x30 sequence is now admitted as a structural tail.
Wrong order/fields and incomplete or over-budget lookahead are refused.
Existing decoding, entry protection and runtime/source proof restrictions
remain unchanged. Twelve new and 250 affected synthetic/CLI controls passed.
See SWIFT_ERROR_FLOW.md for model identities and qualification scope.

## Owned assembler-backed epilogue qualification

A fresh Swift-provider/assembly-handler input qualified canonical W-copy and
scalar/post-index/split-tail encodings as data. The first 232-word scan retained
all 21 calls, recovering two candidates and declining 19. Twenty-two captured
words matched disassembly and relocated fixtures; six new regression/CLI methods
passed. Analyzer code/models are unchanged. This is assembler-backed evidence;
Swift-frontend emission and runtime/ABI/CFI/native-release gates remain open.
See SWIFT_ERROR_FLOW.md for exact scope.

## Adjacent compare-zero return edges

The current edge model is `swift-sync-error-edges-v5`. In the existing eight-word
post-call window, exact unshifted `SUBS XZR,Xn,#0` (the 64-bit CMP alias) may test
a live x21 alias when immediately followed by B.EQ or B.NE. EQ targets success;
NE targets error. Both successors must remain distinct, forward and inside the
caller. Raw comparison/branch words, comparison PC, condition and tested register
are retained. W comparisons, nonzero/shifted immediates, unrelated registers,
intervening instructions and other conditions are refused.

This addition recovers selected-word edges only. For this form, error-region
recovery declines with `compare_branch_region_not_qualified`; incoming-entry,
structured presentation and outcome recovery remain withheld. In particular,
no flag-entry or general NZCV dataflow proof is claimed. Existing CBZ/CBNZ region
behavior retains its prior qualification. Compiler-produced CMP emission,
flag-entry qualification and native/release acceptance remain open.

Ten new focused methods and 94 affected edge/signature/tail/CLI/rendering methods
passed. Prior owned-image qualification is reused without recompilation,
disassembly, binary admission or hashing.

## Compare-window direct-entry evidence

`swift-sync-error-edges-v6` adds opt-in `swift-compare-flag-entries-v1` evidence
for retained recovered CMP-zero edges. Caller-local direct targets into the
post-call alias/flag interval, through B.cond inclusive, are conflicts. Unknown
words or incomplete caller prefixes leave absence unresolved; observed conflicts
remain explicit despite those gaps. Exact totals and capped details are separate.
No NZCV, dominance, exclusive-entry, indirect/external-entry or runtime proof is
implied by a complete scan with no observed conflict. Handler and structured
outcome gates remain closed for this form. Twenty new and 121 affected controls
passed with independent review; no owned binary workflow was repeated.

## Screened CMP/B.EQ handler intervals

`swift-sync-error-edges-v7` with `swift-sync-error-region-v13` admits bounded
error-fallthrough interval candidates for CMP-zero/B.EQ only. Recovery requires
complete clear caller-local flag-entry evidence bound to the exact call/window,
adjacent comparison and consistent fallthrough/success geometry. The existing
instruction subset, 16-word limit, raw evidence and opaque-call restrictions
apply. Error-interval incoming conflicts remain separate from flag-window checks.
B.NE, shared tails and all CMP structured outcomes remain withheld. This is
structural evidence, not NZCV, dominance, exclusive-entry, source or runtime
proof. Twenty-one new and 208 affected methods passed; prior results were reused.

## CMP structural display plans

`swift-sync-error-edges-v8` and `swift-structural-presentation-v4` allow structural
plans for screened CMP-zero/B.EQ simple error-fallthrough regions only. Exact
call/window binding, raw comparison/branch meaning and complete clear flag/handler
entry evidence are required independently. The plan records the comparison PC,
branch PC, encoded EQ condition and nonzero error predicate. Shared/forward layouts
remain ineligible. Explicit outcome guards preserve declined results/constants,
unresolved choices and disabled source reconstruction. Twelve new and 206 affected
methods passed; runtime, compiler-emission and native/release qualification remain
separate gates.

## CMP selected-path outcomes

`swift-sync-error-edges-v9`, `swift-success-result-v11`,
`swift-error-constant-v11` and `swift-return-choice-v11` allow qualified simple
CMP-zero/B.EQ plans to pair a preserved/copied call result with error literal
bits through a validated bounded success-entry return tail. Raw comparison and
branch meaning, direct tail entries, opaque-call constant invalidation and full
condition/outcome binding remain checked. Success-path literals, B.NE and shared
CMP tails remain withheld. Every source/runtime/exclusive-path/caller-return-type
proof flag remains false. Fifteen new and 215 affected methods passed; prior
compiler, binary and native qualification retain their original scopes.

## CMP success-literal evidence

`swift-sync-error-edges-v10`, `swift-success-constant-v10`,
`swift-error-constant-v12` and `swift-return-choice-v12` admit bounded X MOVZ/MOVN
success prefixes for screened simple CMP/B.EQ handlers. Seed writes invalidate
error aliases; literal prefixes never widen CBZ/CBNZ. Constant knowledge starts
empty, exact CMP/EQ words remain bound, and success literals receive independent
cached caller-local tail-entry validation. Error-tail reuse and choice require
exact outcome identity/proof binding and exactly one success source. Prefix/tail
bounds remain eight words each. W/MOVK prefixes, NE/shared layouts and runtime or
source proof remain withheld. Twenty-four new and 256 affected methods passed.

## CMP X MOVK literal updates

`swift-sync-error-edges-v11`, `swift-success-constant-v11`,
`swift-error-constant-v13` and `swift-return-choice-v13` admit X MOVK updates in
bounded CMP success prefixes. Existing transfer updates known bits only; unknown
values remain unknown. Destinations invalidate error aliases, prefixes cannot
widen CBZ/CBNZ, and W prefixes remain refused. Existing eight-word prefix/tail,
entry, identity and false-proof constraints retain their scopes. Fifteen new and
268 affected methods passed; compiler/runtime/native qualification remains open.

## CMP W seed zero extension

`swift-sync-error-edges-v12`, `swift-success-constant-v12`,
`swift-error-constant-v14` and `swift-return-choice-v14` admit W MOVZ/MOVN seeds
in bounded CMP success prefixes. Existing 32-bit masking zero-extends into X;
reserved shifts refuse, and W writes invalidate full-width error aliases.
Existing X copies/updates retain exact bits. W-copy/W-MOVK prefixes, narrow tests,
CBZ/CBNZ literal-prefix widening and unsupported handler layouts remain refused.
Fifteen new and 271 affected methods passed. Source/runtime/exclusive-path proof
and compiler/native qualification remain separate and unestablished.

## CMP W MOVK known-state updates

`swift-sync-error-edges-v13`, `swift-success-constant-v13`,
`swift-error-constant-v15` and `swift-return-choice-v15` admit W MOVK updates in
bounded CMP success prefixes. Existing transfer replaces a legal halfword only
for known input, then clears upper X bits through 32-bit masking. Unknown input
remains unknown; full error aliases are invalidated. Reserved shifts, W-copy
prefixes and unsupported handler layouts remain refused. Fifteen new and 286
affected methods passed with independent review. Proof and release gates retain
their prior scopes.

## CMP W literal copies

`swift-sync-error-edges-v14`, `swift-success-constant-v14`,
`swift-error-constant-v16` and `swift-return-choice-v16` admit canonical W MOV in
bounded CMP literal prefixes. Known sources zero-extend low 32 bits; unknown
sources invalidate knowledge. W copies kill full destination error aliases and
do not preserve unknown full-width call results. WZR semantics and existing
bounds, entry and proof gates remain intact. Fifteen new and 301 affected methods
passed with independent review. Unsupported layouts and runtime/source proof
remain withheld.

## CMP shared restore-tail region evidence

`swift-sync-error-edges-v15`, `swift-sync-error-region-v14` and
`swift-region-direct-entries-v6` admit bounded flag-screened CMP/B.EQ
error-fallthrough regions with an existing recognized shared restore/RET tail.
Only the exact recorded EQ branch to success and qualifying terminal error branch
are expected entries; other direct entries into protected intervals conflict.
Shared CMP presentation/outcomes, NE/forward layouts and runtime/source proof
remain withheld. Thirteen new and 364 affected methods passed in composed runs.

## CMP shared structural plans

`swift-sync-error-edges-v16` and `swift-structural-presentation-v5` admit screened
CMP/B.EQ shared-epilogue structural plans. Exact flag and entry checks, encoded
error-branch target and bounded full-record re-decoding bind the success arm and
restore tail. Shared CMP outcomes remain explicitly declined/unresolved; NE and
forward CMP layouts remain withheld. Runtime/source/exclusive-entry and restored
state are unproven. Eleven new and 330 affected methods passed; prior binary and
native receipts retain their original scope.

## CMP shared outcome evidence

For screened CMP-zero/B.EQ shared tails, `swift-sync-error-edges-v17` can pair
an Int call result preserved or copied through the success arm with an
error-path literal. `swift-success-result-v12`, `swift-error-constant-v17`, and
`swift-return-choice-v17` retain the existing exact instruction and shared-tail
checks, invalidate constants at opaque calls, and bind the full condition and
common return PC. An error literal may stand alone when the success result is
clobbered; the return choice then remains unresolved. Shared CMP success
literals, NE/forward layouts and runtime/source/exclusive-entry/restore-state
proof remain withheld. Fourteen new and 284 affected methods passed, with an
independent semantic review; prior compiler and native evidence was reused.

## CMP shared success literal evidence

For screened CMP-zero/B.EQ shared tails, `swift-success-constant-v15` tracks
literal assignments through the post-call prefix and selected success arm.
The decoded arm and shared tail must match the recorded evidence;
`swift-return-choice-v18` binds the condition and shared return as before.
The result is structural only and does not establish execution, exclusive
entry, caller return type, handler behavior, restored state or source. NE and
forward CMP handlers remain withheld.

## CMP/B.NE forward-region evidence

`swift-sync-error-edges-v19` can record a screened CMP-zero/B.NE forward-error
region with `swift-sync-error-region-v15` and caller-local entry evidence from
`swift-region-direct-entries-v7`. Exact recorded and decoded compare and branch
words, target geometry, complete flag-window screening and the bounded forward
arm and tail recognizer remain mandatory. Only the exact B.NE edge is exempted
from incoming conflicts. Presentation and outcomes remain gated; no runtime,
source, exclusive-entry, flag-state or restored-state proof is implied.

## CMP/B.NE forward presentation

A screened CMP-zero/B.NE forward-error region can receive a structural plan
under `swift-sync-error-edges-v20` and `swift-structural-presentation-v6`.
Exact caller-byte binding and complete forward-region reconstruction supplement
the existing compare, geometry and caller-local entry checks. Outcome recovery
remains explicitly gated. This does not prove source, runtime behavior, flag
state, exclusive entry, handler semantics or restored state.

## CMP/B.NE error-literal evidence

For screened CMP-zero/B.NE forward error regions, `swift-error-constant-v18`
can report selected-path constant bits. Caller-local entries are rederived from
the supplied bounded bytes and must match the recorded flag and region screens;
the structural plan must also match those bytes. Existing conservative transfer
rules clear constants at opaque calls and preserve unknown values. This does not
prove runtime behavior, call return, handler semantics, exclusive entry, caller
return type, restored state or source. B.NE success outcomes and return choices
remain gated.

## CMP/B.NE success-result evidence

For screened CMP-zero/B.NE forward-error regions, `swift-success-result-v13`
can record a selected success path preserving an Int call result or restoring a
full-width copy to x0. Caller-local entry screens and the structural plan must
match the bounded caller bytes; the encoded B.NE targets the error arm. Narrow
writes invalidate the corresponding full-width alias. Success literals and
return choices remain gated. No runtime, source, exclusive-entry, handler or
restored-state proof is implied.

## CMP/B.NE return-choice evidence

For screened CMP-zero/B.NE forward shared tails, `swift-return-choice-v19` can
pair the qualified preserved or copied Int success result with a qualified
error-path literal. Full condition, call, arm and shared-return bindings and
false proof flags are required. B.NE success literals remain withheld. The
result is structural evidence and does not establish runtime behavior, source,
call return, handler semantics, exclusive entry or restored state.

## CMP/B.NE success-literal evidence

For screened CMP-zero/B.NE forward-error regions, `swift-success-constant-v16`
tracks literal bits through the caller-bound post-call prefix and fallthrough
success arm. Complete flag and entry evidence and exact terminal-branch and
shared-tail bindings are required. `swift-return-choice-v20` may pair exactly
one qualified success literal or preserved Int result with an error literal.
Unknown values and conflicts remain unresolved; no runtime, source, call-return,
exclusive-entry, handler or restored-state proof is implied.

## Owned CMP/B.NE fixture qualification

One newly assembled and linked owned CMP/B.NE forward handler was analyzed as
input without execution. Its success and error literal choice and eight recorded
instruction words matched retained disassembly and a relocated regression
fixture. Five new methods passed, including refusal cases. This is structural
assembler-backed evidence; it does not qualify Swift frontend emission, runtime,
ABI/CFI, restored state or native release behavior. The existing provider object
and prior results were reused.

## Owned frontend post-call arithmetic observation

A newly compiled owned Swift throwing-call example emitted CBZ and a wrapping
ADD on its success path. The call edge was recovered; the shared error region,
structural plan and return choice remained declined or unresolved. Ten emitted
words matched the relocated regression fixture and five report words matched
retained disassembly; four new regression methods passed. The image was not
executed. This is a conservative refusal, not CMP/B.NE frontend qualification or
runtime, ABI/CFI, arithmetic-recovery or native release proof.

## Bounded shared success ADD evidence

For screened CBZ error-fallthrough shared tails, AIRS can represent one
unshifted nonflagging 64-bit `ADD X0, X0, #imm` (1–4095) on the success path
as a modulo-64 operation on a preserved Int call result. The bounded success arm
otherwise contains only NOPs. Actual caller words, entry evidence, success arm
and shared tail are bound before a candidate is reported. Unsupported operands,
widths, shifted or flag-setting forms, multiple adds and unpreserved results
remain refused. This is machine-level selected-path evidence, not runtime or
source proof.

## Bounded shared success SUB evidence

For screened CBZ error-fallthrough shared tails, AIRS can represent one
unshifted nonflagging 64-bit `SUB X0, X0, #imm` (1–4095) as a modulo-64
operation on a preserved Int call result. The bounded success arm otherwise
contains only NOPs. Caller words, entry evidence, success arm and shared tail
must agree. Operation and immediate are bound to recorded words; malformed,
conflicting or oversized records are refused. Unsupported operands, widths,
shifted or flag-setting forms and multiple operations remain outside scope.
This is machine-level selected-path evidence, not runtime or source proof.

## Full-width copies around success arithmetic

For screened CBZ error-fallthrough shared tails, the bounded success arm may
contain full-width MOV copies around one admitted 64-bit X0 ADD or SUB. Live
aliases before the operation represent the original Int call result; at the
operation they are reset to adjusted x0, and later copies represent that
adjusted value. An old original copy cannot become the adjusted return. Narrow
copies, literal writes, repeated operations and unsupported layouts remain
refused. Exact caller, entry, arm and shared-return bindings and structural-only
proof limits remain in force.

## Success arithmetic on tracked register copies

For screened CBZ error-fallthrough shared tails, one nonflagging unshifted
64-bit ADD or SUB immediate may operate in place on a live full-width Int
call-result alias in x0 through x30. The original aliases are invalidated at
the operation, and an adjusted alias must be restored to x0 before the shared
return. Register 31, different source and destination registers, narrow or
flag-setting operations and multiple adjustments remain outside scope. Exact
caller, entry, arm, opcode/register and shared-tail bindings and structural-only
proof limits remain required.

## Cross-register success arithmetic

For screened CBZ error-fallthrough shared tails, a single unshifted nonflagging
64-bit ADD or SUB immediate may read a live full-width Int call-result alias
and write a different register in x0 through x30. Original aliases are
invalidated at the operation, and an adjusted destination alias must reach x0
before return. Both operand registers, immediate, caller words, direct entries,
arm and shared return are bound to the evidence. Register 31, narrow, shifted
or flag-setting forms and multiple operations remain outside scope. These are
machine-level selected-path facts, not runtime or source proof.

## Shifted success arithmetic

The screened CBZ shared-tail arithmetic subset also accepts the encoding's
12-bit immediate shift for one nonflagging 64-bit ADD or SUB. Effective shifted
amounts are 4,096 through 16,773,120 in steps of 4,096; unshifted nonzero 12-bit
amounts remain supported. Explicit shift metadata and the effective value must
bind to the same exact opcode and registers before a structural choice or text
expression is emitted. Live-alias, x0 restoration, direct-entry and shared-tail
requirements remain unchanged. This does not widen the supported layouts or
admit SP, narrow, flag-setting, zero-immediate or repeated operations, and it
does not establish runtime behavior or reconstruct Swift source.

## Comparison and forward-branch success arithmetic

The bounded success-arithmetic subset includes screened CMP-zero/B.EQ
error-fallthrough and CMP-zero/B.NE success-fallthrough layouts, and a
full-width CBNZ success-fallthrough layout. Each permits one nonflagging X
ADD or SUB immediate with the existing shift and register-copy rules, and
requires the adjusted result to reach x0 before a shared return. In forward
layouts, a terminal direct branch must skip the bounded error handler and
counts toward the eight-word success-arm limit.

Comparison forms retain complete flag-window and incoming-edge validation.
CBNZ arithmetic additionally binds the actual BL word and callee target,
reconstructs the post-call error-alias window and screens direct entries into
that window without claiming NZCV state. Caller bytes, region bounds,
instructions, incoming evidence and presentation must remain consistent.
Partial, unknown, stale or conflicting evidence cannot produce an adjusted
result. These are selected-path modulo-64 observations, not runtime behavior,
exclusive reachability, reconstructed source or proof of caller return type.

## Common arithmetic call and evidence binding

All four supported arithmetic layouts (CBZ, CBNZ, CMP-zero/B.EQ and
CMP-zero/B.NE) bind the actual BL word and its encoded target to the recorded
call, reconstruct the exact post-call error-alias window and screen direct
entries into that window. The full error region and presentation must also
match current caller bytes. These checks extend the original CBNZ protection
to the earlier arithmetic forms; they add no instruction or layout family.

Replacing or redirecting the recorded call, bypassing a required copy, or
combining a stale handler with current arithmetic cannot yield an adjusted
result. This is consistency validation of in-process producer evidence, not
saved-report admission, callee authentication or runtime proof. Existing
arithmetic bounds, unknown handling and non-arithmetic recovery remain intact.

## Preserved and copied call-result binding

Preserved and copied scalar call results now use the same current-call and
alias-window binding as adjusted results. This covers CBZ, CBNZ, CMP-zero/B.EQ
and CMP-zero/B.NE shared tails, plus the existing CBZ/EQ success-entry tails.
Current caller bytes, recorded scan, error region and presentation must agree;
the original BL and encoded target must match the call evidence. An observed
direct entry into the post-call window withholds the call-result candidate and
any return choice that depends on it, including when it bypasses a saved copy.

This tightens in-process call-result consistency only. Literal recovery, the
instruction subset and existing bounds are unchanged. No saved-report admission,
callee authentication, exclusive reachability or runtime proof is added.

## Literal-outcome call and path binding

Success and error literal candidates now require a matching current BL word
and target, post-call error-alias window, caller scan, error region, incoming
validation and presentation. An observed direct entry into the post-call window
withholds the literal outcome and any return choice that needs it. Literal bits
do not depend on the call result, but the selected success/error path still
depends on valid call and error-test evidence.

This applies to existing CBZ/CBNZ and CMP-zero EQ/NE shared layouts and supported
success-entry outcomes. X/W move-wide literals, copies, MOVK assembly, opaque-call
clearing and interval/tail bounds retain their meaning. No instruction or layout
family, saved-report admission, callee authentication or runtime claim is added.

## Current-call structural presentation

Structural display plans require current caller bytes and function bounds. The
actual BL word and target, reconstructed error-alias/test window, current direct
entries, region and incoming evidence must agree before presentation is eligible.
CBZ/CBNZ post-call alias windows receive the same direct-entry screening used for
comparison windows, without claiming flag-state recovery. An observed window
entry blocks the plan; incomplete or stale evidence leaves it unresolved.

Withheld plans retain raw edge and region evidence. Post-call conflict details
are capped at sixteen rows with an exact total and explicit completeness flag.
Partial instruction bytes cannot enable a plan. Supported instructions, layouts,
outcome calculations and proof limitations are unchanged; absence of observed
direct entries does not prove exclusive entry, reachability or runtime behavior.

## Shared return-choice tail binding

`swift-return-choice-v33` requires shared-tail choices to retain one consistent
bounded return sequence across the region, presentation and both selected
outcomes. The recorded join, start, contiguous PCs, exclusive end, words, kinds
and optional scalar writeback metadata must agree. The existing return-tail
decoder reconstructs at most eight recorded words within synthetic bounds;
it does not reread the input image or establish runtime restore state.

Each selected outcome must end with the complete ordered return-tail block,
with no earlier return-tail rows, within the existing 24-row instruction limit.
Only the phase marker is removed for full-row comparison, and metadata types
must match. Restore-state proof must remain exactly false. Empty, malformed,
inconsistent, reordered or unsupported recorded tails leave the choice unresolved.

This tightens the join of in-process producer records. Direct success-entry
choices, instruction recovery, supported tail families and all other model
identities remain unchanged. Raw evidence remains available; saved-report
admission, caller return types, callee authentication, exclusive reachability,
source reconstruction and runtime behavior remain outside this claim.

## Direct success-entry return-choice tail binding

`swift-return-choice-v34` applies bounded recorded-tail consistency to the
existing direct success-entry choices. The success entry must equal the region
join, and a direct presentation cannot carry a shared-epilogue descriptor. The
selected success outcome supplies a nonempty final contiguous tail of at most
eight rows; both outcomes must retain that exact sequence within their existing
24-row instruction limits, with no earlier return-tail rows.

Direct and shared choices use the same canonical interval, encoded-tail and
full metadata-type comparison. The return PC comes from the rebuilt final RET,
then binds both outcomes. This preserves CBZ/EQ preserved/copied call results
and EQ caller-assigned literals, including admitted Void callees. Literal seeds
remain post-call prefix evidence before the test, not a new success arm.

Only return-choice consistency changes. Shared-tail meaning, other model
identities, instruction recovery and supported restore families remain intact.
The reconstruction uses recorded words without rereading or executing the input
image. Saved-report admission, callee authentication, exclusive reachability,
restored state, source reconstruction and runtime proof remain outside scope.

## Shared success-arm return-choice binding

`swift-return-choice-v36` requires each selected shared success outcome to retain
the complete ordered success block immediately before its validated return tail.
The presentation and region must agree on an interval of one to eight canonical
contiguous instruction words beginning at the success entry. Ordinary shared
arms end at the join; forward arms end at the error entry and finish with an
encoded branch to the join, with exact boolean completeness.

Recorded instruction kinds, branch metadata and outcome phase rows must agree
with the existing bounded decoder. Literal/copy forms and the single supported
arithmetic operation retain their existing restrictions. The adjusted-operation
descriptor binds to this contiguous block rather than a filtered list. Earlier
rows cannot hide extra success instructions or interrupt the block. Direct
success-entry choices retain their separate contract.

This is in-process record consistency. Post-call row contents and counts, literal
values and preserved/copied/adjusted result aliases are not independently
rederived. Coordinated alterations may remain consistent. Original image access,
saved-report admission, callee authenticity, exclusive reachability, source
reconstruction and runtime behavior are outside this claim.

## Recorded post-call choice consistency

`swift-return-choice-v37` reconciles the bounded recorded post-call window with
the selected success outcome. It reconstructs the existing edge model from the
recorded words and checks canonical addresses, instruction kinds, test and
successor metadata, and the complete ordered outcome prefix. Preserved, copied
and adjusted results and CMP-selected literals retain the window; non-CMP
literal success outcomes retain their existing empty prefix. This applies to
both shared-tail and direct success-entry choices. Malformed or inconsistent
records withhold the choice; raw evidence remains available.

This is consistency between in-process records, not an image reread. It does not
independently recompute literal bits or result aliases, authenticate the callee,
prove exclusive entry or runtime behavior, or admit saved reports. Coordinated
alterations can remain consistent. Instruction recovery and other model identities
are unchanged.

## Recorded error literal choice consistency

`swift-return-choice-v38` derives the error-arm X0 literal from the already
bound recorded instructions before accepting the paired choice. Existing bounded
X/W move-wide operations, copies, zero-register behavior and opaque-call clearing
are replayed on those records. Unknown or mismatched bits withhold the choice;
raw evidence remains available. No instruction family or other model changes.

This checks the recorded error path only. It does not reread the input image,
independently rederive the success literal or result aliases, prove reachability,
authenticate the callee, or establish runtime behavior. Coordinated changes to
recorded instructions and outcome may remain consistent.

## Recorded success literal choice consistency

`swift-return-choice-v39` reconciles success literal bits with already-bound
recorded instructions before presenting a paired choice. For CMP tests, replay
begins with the recorded prefix before the comparison and continues through the
shared success arm when present. Other supported literal choices replay the
shared success arm alone. Existing X/W move-wide and copy operations, zero
register behavior and unknown handling are preserved. Unknown or mismatched
bits withhold the choice; raw evidence remains visible.

These are in-process record checks, not an image reread, callee authentication,
exclusive-entry proof or runtime evaluation. Result aliases are not independently
rederived. Coordinated record alterations may remain consistent. No instruction
family or other model identity changes.

## Recorded result-alias choice consistency

`swift-return-choice-v40` replays the bounded call-result alias state across
the already-bound post-call prefix and success arm before presenting a paired
choice. X-register copies preserve an alias; unknown writes remove it. One
admitted immediate adjustment must read a live alias and resets the tracked
state to its destination. The final X0 alias, candidate status and recorded
pre-tail alias list must agree. Stale or inconsistent records withhold the
choice while raw evidence remains visible.

This is an in-process consistency check, not an image reread, runtime-value
proof, callee authentication, or proof of exclusive entry. Coordinated record
alterations may remain consistent. No instruction family or other model
identity changes.

## Recorded call-word choice consistency

`swift-return-choice-v41` binds each paired choice to the recorded call word
and its encoded BL target. The call and callee addresses must be canonical,
aligned unsigned 64-bit addresses; the word must be a canonical supported BL
whose signed target matches the recorded callee. Invalid, stale or inconsistent
records withhold the paired choice while preserving raw evidence.

The binding checks recorded facts only. It does not reread the input image,
authenticate the callee, establish runtime behavior or prove exclusive entry.
Coordinated record alterations can remain consistent. No instruction family or
other model identity changes.

## Retained entry-ledger choice consistency

`swift-return-choice-v42` withholds a paired choice when the retained
caller-local region-entry ledger contradicts eligible presentation. CMP
choices additionally require a consistent flag-window ledger, protected
interval and scan count. Complete zero counts must agree with empty details;
proof flags remain false. Non-CMP records do not gain a new flag ledger.
Raw evidence remains visible when the choice is withheld.

These are consistency checks of retained records. They do not rescan an image,
independently prove absence of entry, authenticate a callee or prove runtime
behavior. Coordinated alterations can remain consistent. No instruction family
or other model identity changes.

## Malformed choice-container refusal

`swift-return-choice-v43` returns unresolved for malformed in-process call,
presentation, outcome, required callee and error-region containers instead of
raising from those boundaries. Missing unselected outcomes retain their existing
behavior, and proof flags remain false. This is not saved-report admission or a
claim that the complete renderer accepts arbitrary malformed objects. No
instruction family or other model identity changes.

## Retained declaration consistency for paired return choices

`swift-return-choice-v44` reparses the retained callee symbol using the existing
bounded grammar and requires all derived declaration fields to match the retained
record. Inconsistent or unsupported declarations leave the paired choice
unresolved. Valid Swift.Void literal outcomes remain supported; register-result
outcomes still require Swift.Int. The check does not authenticate a target,
reread the image, prove runtime behavior or establish a saved-report contract.

## Contradictory post-call presentation ledger

`swift-return-choice-v45` and the standalone structured plan withhold their
interpretations when an eligible presentation also carries a post-call entry
ledger. The in-process producer attaches that ledger only to blocked or
unresolved presentations. Raw retained ledger evidence remains visible. This
record-consistency check does not rescan the image, establish exclusive entry
or prove runtime behavior; missing error-outcome evidence remains independent
for the standalone operation.

## Component security change analysis

The separate component security-delta analysis compares recorded evidence only
at accepted exact component locations, retains explicit incomplete and
unexamined states, and correlates observations without establishing causation.
It does not establish effective entitlement authorization, dynamic library
loading, privacy compliance, signature trust, notarization, maliciousness or a
numeric security score. See [component security change analysis](COMPONENT_SECURITY_DELTA.md).

The opt-in [real-release qualification harness](security-delta-real-corpus/SPEC.md)
checks this boundary independently. Its acquisition and raw oracle are test
tooling and do not confer live filesystem authority on imported reports or the
pure analyzer. Missing usable Info evidence is unavailable; staleness requires
a mismatch against previously usable captured bytes.

## Observation rule of saved comparisons

A new comparison records `comparison.observation_rule` as
`finding-observation-v2`: a function that only moved is compared by offsets from
its own start where its observation text holds addresses or table offsets. A
document without the key keeps the original rule, which compares that text as
written, so it still opens. The native label checks apply the rule the document
names and refuse an unknown one. The exact forms read and their limits are in
[Matched change labels](MATCHED_CHANGE_LABELS.md#observation-rules). Matching,
report schema and engine model identities are unchanged.
