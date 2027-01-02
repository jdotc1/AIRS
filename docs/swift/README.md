# Swift readers: index

AIRS reads Swift programs from their Mach-O files without running them. Each reader gives one
document and has a contract that states what the document means, how it is built and when the reader
must decline. Each also has a [short page](pages) with an example.

Build the command with `swift build --package-path native --product airs-entitlements`. The examples
run from the repository root and write `airs-entitlements` for the built program.

| Contract and page | Model | What it answers | Command | Page in the app |
| --- | --- | --- | --- | --- |
| [Runtime metadata](SWIFT_RUNTIME_METADATA_CONTRACT.md) · [page](pages/runtime-metadata.md) | `swift-runtime-metadata-v2` \* | Which types, protocols and conformances does the image record about itself? | `airs-entitlements swift-metadata` | Types |
| [Metadata comparison](SWIFT_METADATA_COMPARISON_CONTRACT.md) · [page](pages/metadata-comparison.md) | `swift-metadata-comparison-v1` | What differs between the recorded types of two builds? | `airs-entitlements swift-compare` | none |
| [Function map](SWIFT_FUNCTION_MAP_CONTRACT.md) · [page](pages/function-map.md) | `swift-function-map-v1` | Which functions do the Swift tables hold, and in what place? | `airs-entitlements swift-functions` | Functions & Calls |
| [Dispatch slots](SWIFT_DISPATCH_SLOTS_CONTRACT.md) · [page](pages/dispatch-slots.md) | `swift-dispatch-slots-v4` | What stands in every word of the tables through which Swift calls? | `airs-entitlements swift-dispatch-slots` | none |
| [Protocol witness entries](SWIFT_WITNESS_ENTRIES_CONTRACT.md) · [page](pages/witness-entries.md) | `swift-witness-entries-v1` | Which witness implements a requirement and where does its declaration place the incoming arguments? | `airs-entitlements swift-witness-entries` | none |
| [Slot calls](SWIFT_SLOT_CALLS_CONTRACT.md) · [page](pages/slot-calls.md) | `swift-slot-calls-v26`, flow `swift-slot-flow-v14` | Which table does a call through a register use, and which functions can it reach? | `airs-entitlements swift-slot-calls` | Functions & Calls |
| [Parameter calls](SWIFT_PARAMETER_CALLS_CONTRACT.md) · [page](pages/parameter-calls.md) | `swift-parameter-calls-v1` | Which functions can arrive in a pointer that a function is handed in a register and calls? | `airs-entitlements swift-parameter-calls` | none |
| [Function registers](SWIFT_FUNCTION_REGISTERS_CONTRACT.md) · [page](pages/function-registers.md) | `swift-function-registers-v2` | Which registers does each arm64 function preserve, which entry values does it read and which result registers does it write on every return? | `airs-entitlements swift-function-registers` | none |
| [Static data](SWIFT_STATIC_DATA_CONTRACT.md) · [page](pages/static-data.md) | `swift-static-data-v13`, flow `swift-address-flow-v11` | Which records does code reach by address, where do they end and what do they refer to? | `airs-entitlements swift-static-data` | Constants & Text |
| [View trees](SWIFT_VIEW_TREES_CONTRACT.md) · [page](pages/view-trees.md) | `swift-view-trees-v6` \* | Which types stand where in the type of each SwiftUI `body`? | `airs-entitlements swift-view-trees` | Views & Buttons |
| [References](SWIFT_REFERENCES_CONTRACT.md) · [page](pages/references.md) | `swift-references-v2` \* | Which bytes of each record are references, and is that list complete? | `airs-entitlements swift-references` | none |
| [Declaration syntax](DECLARATION_GRAMMAR_CONTRACT.md), [version 2](DECLARATION_GRAMMAR_V2.md) · [page](pages/declaration-syntax.md) | `swift-declaration-syntax-v2` | What declaration does a mangled Swift symbol spell, and does it say `throws`? | none: Python library | none |
| [Broad error flow](BROAD_SCOPE.md), [ABI](BROAD_ABI.md), [callsite](BROAD_CALLSITE.md), [declarations](BROAD_DECLARATIONS.md) · [page](pages/broad-error-flow.md) | `swift-broad-error-flow-v1` \* | Where do the success and error returns of a call to a throwing function go? | `python3 -I -B airs_cli.py swift-error-flow` | Swift Error Flow |

\* Listed in [the model registry](../../registry/models.json), with the same name. The registry also
lists later broad profiles, which are described [outside this folder](../SWIFT_BROAD_EXTENDED_V4_PROFILE.md).
The other models above are named by their contracts and readers, not by the registry.

The first ten rows are readers of the native core. The four pages **Types**, **Functions & Calls**,
**Views & Buttons** and **Constants & Text** are described in
[The Swift pages of the application](../NATIVE_SWIFT_PAGES.md).

[How far to trust `swift-slot-calls`](HOW_FAR_TO_TRUST_IT.md) sets its answers beside the compiler's.

## Other files in this folder

These record how the broad profile was checked and packaged, or hold data of a contract. They are not
reader contracts.

| File | Holds |
| --- | --- |
| [BROAD_QUALIFICATION.md](BROAD_QUALIFICATION.md) | Measured results of the broad profile |
| [BROAD_QUALIFICATION_HARNESS.md](BROAD_QUALIFICATION_HARNESS.md) | The program that measures them |
| [BROAD_PACKAGING.md](BROAD_PACKAGING.md) | The source package of the broad profile |
| [BROAD_PORTING.md](BROAD_PORTING.md) | Porting it and reusing its evidence |
| [BROAD_REVIEW_ROUND_1.md](BROAD_REVIEW_ROUND_1.md), [round 2](BROAD_REVIEW_ROUND_2.md) | Two source reviews |
| [ADVANCED_RESULTS.md](ADVANCED_RESULTS.md), [ADVERSARIAL_MATRIX.md](ADVERSARIAL_MATRIX.md) | Results and required cases of earlier error-flow work |
| [OWNED_ADVANCED_QUALIFICATION.md](OWNED_ADVANCED_QUALIFICATION.md) | Observations on an owned source |
| [swift_view_trees_initializers.json](swift_view_trees_initializers.json), [swift_view_trees_moves.json](swift_view_trees_moves.json) | Tables that the view tree readers use |
