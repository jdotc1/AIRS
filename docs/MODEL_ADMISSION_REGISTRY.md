# Exact model-admission registry hardening

## Generated registries

The Python and Swift registries are generated from `registry/models.json` by
`scripts/generate-model-registries.py`. To add a model or profile, edit that source
file, run `python3 -I -B scripts/generate-model-registries.py`, and add the engine
or application code the new identity needs. A test fails if the generated files
are stale.

## Historical admission hardening

The Python and native report validators previously repeated the same historical
model identities in three membership lists each. Future additions could omit a
validation path and accidentally use generic import rules for a recognized model.
Each language now maintains one immutable explicit CFG identity set, with known
and evaluated-CFI sets derived by adding the exact historical linear identities.

The current CFG label count is 50, asserted by the registry tests.
`arm64-whole-function-v52` is current. It is registered in a list of its own, with the
names of the assumptions its verdicts can rest on; both validators refuse any other name.
v51 and earlier identities remain registered with their historical policies. Unknown labels are not registered CFG
models; generic saved-report wire validation remains unchanged. The counts below
describe historical checkpoints.

No prefix, version range or current-engine label determines admission. All 46 CFG
labels, including the distinct historical CFI-control v36 alias, retain their
previous policies. Linear v1/v2 differences and unknown-label generic validation
remain unchanged. Guard order, error messages, schema and model v47 are preserved.

Fresh bounded validation:

- Three new Python methods passed in 0.027 seconds: exact policy relationships,
  every CFG label's subtype and evaluated-CFI boundaries, and native label parity.
- The real AIRSApp debug target built successfully in 10.69 seconds. The build
  emitted an existing unnecessary-await diagnostic in entitlement extraction.
- Focused native registry tests cover historical policy sets and each CFG label's
  valid admission followed by capability-subtype refusal; both passed with zero failures in 0.022 seconds.
- Independent source review found no admission widening or historical-policy drift.

Accepted CLS v47 and earlier semantic, owned-image, GUI and distribution results
are reused. No corpus pass, app launch, packaging, signing, installation or release
was performed. Installed app, settings and stores were left unchanged.


## Broad Swift model/profile pairs

Broad Swift admission uses a separate exact-pair registry:

| Model | Profile |
|---|---|
| `swift-broad-error-flow-v1` | `broad-v1` |
| `swift-broad-error-flow-large-v1` | `broad-large-v1` |
| `swift-broad-error-flow-extended-v1` | `broad-extended-v1` |
| `swift-broad-error-flow-imports-v1` | `broad-imports-v1` |

No prefix or version range grants admission. Mismatched known model/profile
pairs remain unsupported raw evidence. Imports require callsite model
`swift-broad-import-callsite-v1` and stub model
`arm64-import-stub-double-binding-v1`; import rows remain unresolved attribution
only. The recognized declaration syntax is `swift-import-declaration-syntax-v1`;
other syntax strings retain raw evidence without a throwing interpretation.
Unknown stub models in the exact imports pair refuse.

The engine also offers `swift-broad-error-flow-imports-got-v1` /
`broad-imports-got-v1`. It is engine-only: the native app does not admit that
pair and offers no way to request it.

`tests/test_swift_broad_native_parity.py` pins the Python/native pairs and import
model/count literals, and names the engine-only profile explicitly so that a new
engine profile cannot go unlisted on either side. Native report and workspace tests cover admission,
refusals and requested-model pinning. These broad identities do not alter the
CFG identity registry or historical audit admission.
