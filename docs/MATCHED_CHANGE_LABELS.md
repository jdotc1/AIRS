# Native observation labels for selected comparison pairs

Baseline: public main 5bc78fa, selected-source fact binding merged in public PR5.
This bounded increment extends the donor UnwindAuditComparator-style separation
of matching from audit observations to all selected AIRS pairs. It reuses the
existing host finding signature instead of implementing a second comparator.
The donor tool remains read-only and no donor framework/dependency is imported.

## Explicit API

ComparisonReport.validateMatchedChangeLabels(baselineData:currentData:) first
composes validateSelectedSourceFacts and validateManualPairChanges. Thus row
accounting, selected endpoint membership/facts, source context, recorded manual
selection, admitted configurations and exact model-label guards precede further
classification checks. Manual rows retain their existing verification path.

For every other row with both selected endpoints, the helper uses the same
FindingObservationSignature as manual verification. With equal admitted models
and configurations, equal signatures require unchanged and different signatures
require changed. Model/configuration differences require ambiguous. Compatible
selected pairs cannot choose ambiguous to evade observation checks.

The internal signature refactor changes naming/visibility only, keeping its fields
private. Verdict, coverage, mode, scope, raw optional encoding, sorted reasons
with duplicates, ordered relative checked PCs and ordered evidence facts retain
their accepted semantics. Free-form strings preserve exact UTF-8 distinctions;
relative evidence addresses retain sign and the full admitted VM range. Display
names/prose and facts outside the host signature do not create finding changes.

An internal configuration-difference wrapper delegates to the existing original
Data comparison. Its inputs must already pass configuration admission. Missing
legacy configurations follow the existing policy; no default is invented.
Malformed limits and contradictory recorded configuration status still reject.
The inherited canonical-Unicode unknown-model edge remains fail-closed rather
than claiming full Python acceptance parity for an ambiguous row.

One-sided added/removed rows and ambiguity groups without a selected pair remain
outside signature comparison. They still pass the accounting and source-fact
prerequisites. Unknown matching-basis strings cannot bypass the host's observation
label checks; a future producer with different label conventions may be refused
by this strict opt-in API. Default decoding remains unchanged.

## Observation rules

A comparison names the rule that labelled it in `comparison.observation_rule`.
Every new comparison records `finding-observation-v2`. A document without the key
was labelled by the original rule and is still judged by it: addresses in
`checked_pcs` and `evidence[].address` compare as offsets from the function start,
and `expected`, `observed` and `encoding` compare as written. The check refuses a
name it does not know, including `null`. Report schema and engine model
identities do not change.

Under the original rule a function that only moved could be `changed`, because
some text holds absolute addresses or table offsets. `finding-observation-v2`
keeps everything the original rule compares and reads five producer forms. Let
`start` and `end` be the finding's `function.address` and `function.end_address`.

| Text, as its producer writes it | Comparison under `finding-observation-v2` |
| --- | --- |
| `constant 0x…`, the whole value | Within `[start, end]`: the offset from `start`. Outside: as written. The end is inside because the return address of a last call can equal it. |
| `ARM64 instruction word 0x…; preferred VM target 0x…`, with the word of a B, BL, B.cond, CBZ, CBNZ, TBZ or TBNZ | Target within `[start, end)`: its offset from `start`, with the whole word. Outside: one fixed value, with the word compared without its displacement bits, which the linker chooses. |
| `ARM64 instruction word 0x…`, with the word of an ADR, an ADRP or a load or prefetch of a literal | The word without its displacement bits, which depend on where the code and its data were placed. |
| `preferred_vm=[a, b) encoding=0x… mode=…` | The part of the range inside `[start, end]`, as offsets from `start`, and the row's address, limited in the same way. A range can also cover neighbouring functions. When the mode is `dwarf`, the low 24 bits of the encoding, a table offset, do not compare. |
| `finding.encoding` of a finding whose mode is `dwarf` | The low 24 bits do not compare. |

The first four apply to `expected` and `observed` under any evidence code. A form
is read only when the whole value matches it exactly: `constant` numbers, targets
and range bounds are lowercase hexadecimal without leading zeros up to 2^64 - 1,
words and encodings have eight lowercase digits, and the mode is `none`, `frame`,
`frameless`, `dwarf`, `pauth_frame` or `unknown`. A value that was read never
equals literal text. Any other value compares as written; hexadecimal numbers in
free text are never rewritten.

The rule does not compare which destination outside the function a branch or call
reaches, or which address one of these address instructions names. A call sent to
another function, or a reference to other data, is therefore not reported as a
change by this evidence. `unchanged` means that the recorded observations agree;
it is not a statement that the code is identical.

A constant derived from a code address that falls outside the function, such as
its low 32 bits, compares as written, so a function that only moved can still be
`changed`. A plain data constant that happens to fall inside one build's function
range is read as an offset there.

The shared cases in `fixtures/moved-functions/observation-rule.json` hold the
Python and native implementations to the same answers.

## Limits of success

This verifies recorded observation labels, not whether functions should have been
paired. Symbol, exact-image, body-candidate and future matching-basis semantics
are not recomputed. Body equality, source-function identity, matching completeness,
source completeness and original binary authenticity remain separate questions.
An internally consistent comparison may still have unselected findings or a false
match. Empty selected comparisons do not imply complete source coverage.

The API uses original bounded Data only, with the existing 64 MiB cap per source.
It performs several bounded decoding passes while composing accepted validators;
it is not a single-pass parser. Endpoint maps and selected-row passes are linear
apart from the signature's existing reason sorting. Nothing is read from a file,
executed, hashed, mutated, reclassified or written to a store.

There is no automatic import-policy change, native matching activation, readiness
token, GUI change, new instruction support or new engine model. Native targets
remain macOS 14+, schema 1 and model v50.

## Qualification

Eleven new MatchedChangeLabelsTests methods passed with zero failures in 0.032
seconds. The real AIRSApp debug product built successfully in 16.19 seconds under
the exclusive native gate. Accepted unchanged manual, source-fact, accounting,
compatibility, codec, Python, GUI and distribution results were reused. No
unchanged test suite, source artifact or signing check was repeated.
The first preimplementation compile reported the expected missing API and ran
no runtime test method. Independent read-only implementation review found no
actionable defect and confirmed the behavior-preserving shared-helper refactor.

New small synthetic cases cover equal/different nonmanual observations, ignored
presentation text, all basis strings, model/configuration ambiguity, contradictory
configuration status, source/accounting prerequisites, mixed manual/nonmanual
rows, exact wire strings, malformed configuration and deliberately unselected
groups. Detailed logs remain private; generated build products are removed after
retaining receipts. Build success is not GUI or installed-app acceptance. No user
report or binary corpus is used.

No packaging, signing, installation, production settings/store change or donor
mutation is claimed by this qualification. Installed app, settings and stores
remain unchanged; public integration does not activate native workflows.
