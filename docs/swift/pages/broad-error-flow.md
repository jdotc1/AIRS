# Broad Swift error flow

[Scope](../BROAD_SCOPE.md), [ABI](../BROAD_ABI.md), [callsite](../BROAD_CALLSITE.md),
[declarations](../BROAD_DECLARATIONS.md) · model `swift-broad-error-flow-v1` · app page
**Swift Error Flow**

## What it answers

For calls to throwing Swift functions in a selected ARM64 image: where the success and the error
return go inside the caller, within stated limits. Four files describe it: the whole, how a type or
ABI is admitted, how a call is admitted, and how a symbol's declaration is parsed. Later profiles
have their own pages, such as [extended v4](../../SWIFT_BROAD_EXTENDED_V4_PROFILE.md).

## Example

A later profile, on a fixture with imported callees:

```sh
python3 -I -B airs_cli.py swift-error-flow fixtures/swift-error-flow/broad-imports/OwnedImports.macho \
  --swift-profile broad-extended-v4 --include-error-regions --validate-region-entries \
  --include-structured-presentation --include-outcome-witnesses --format text
```

Without `--format text` the output is JSON. The first lines and one call, shortened:

```text
Profile: "broad-extended-v4"
word_scan_complete: "True"
selected_call_candidates: "17"
Call "0x100000d8c": "unresolved"; "imported_callee_outcome_unmodeled"
  import "_$s10Foundation4DataV10contentsOf7options…"; … declaration "throwing"
```

## How far to trust it

This is what the four files say of `broad-v1`. A later profile states more on its own page.

- A result is a fact about the caller's own instructions, under the named research assumption
  `swift6-arm64-sync-untyped-research-v1`: ordinary ARM64, synchronous, untyped `throws`, the error
  in `x21`.
- The value of `x21` before the call is an unproven precondition of the profile.
- A witness is eligible only after a separate validator has checked the bytes again.
- It does not prove that the code runs or the call returns, what `try` and `catch` the source had, or
  what the handler does. A symbol's spelling alone never establishes the ABI.
- The measured results are in the [qualification ledger](../BROAD_QUALIFICATION.md).

## What it declines, and how it says so

- Each call has a state and a reason, such as `declined` or `unresolved`. Async, typed throws,
  dynamic dispatch and unknown instructions do not become success.
- `word_scan_complete`, `call_details_complete` and `outcome_witnesses_complete` say whether the
  report covers everything; `omitted_calls` counts what was left out. The limits of size, functions
  and output are in the [scope](../BROAD_SCOPE.md#resource-ceilings).
