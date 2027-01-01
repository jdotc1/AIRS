// Generated from registry/models.json; do not edit by hand.
// Exact report-admission identities, not a claim of current engine capability.
// Unknown and future labels retain generic import validation.
enum AnalysisModels {
    static let cfg: Set<String> = [
        "arm64-bounded-cfg-v3",
        "arm64-bounded-calls-v4",
        "arm64-bounded-dwarf-cfg-v5",
        "arm64-bounded-returns-v6",
        "arm64-bounded-teardowns-v7",
        "arm64-bounded-suffixes-v8",
        "arm64-bounded-conditional-v9",
        "arm64-bounded-conditions-v10",
        "arm64-bounded-flags-v11",
        "arm64-bounded-register-flags-v12",
        "arm64-bounded-shifted-flags-v13",
        "arm64-bounded-extended-flags-v14",
        "arm64-bounded-logical-flags-v15",
        "arm64-bounded-logical-immediate-v16",
        "arm64-bounded-nonflag-immediate-v17",
        "arm64-bounded-nonflag-register-v18",
        "arm64-bounded-carry-v19",
        "arm64-bounded-conditional-compare-v20",
        "arm64-bounded-conditional-select-v21",
        "arm64-bounded-bitfield-v22",
        "arm64-bounded-extract-v23",
        "arm64-bounded-variable-shift-v24",
        "arm64-bounded-multiply-v25",
        "arm64-bounded-widening-multiply-v26",
        "arm64-bounded-high-multiply-v27",
        "arm64-bounded-loops-v28",
        "arm64-bounded-loop-calls-v29",
        "arm64-bounded-cfa-register-v30",
        "arm64-bounded-sequential-loops-v31",
        "arm64-bounded-clz-v32",
        "arm64-bounded-rbit-v33",
        "arm64-bounded-udiv-v34",
        "arm64-bounded-x-stack-v35",
        "arm64-bounded-fp-x-stack-v36",
        "arm64-bounded-sdiv-v37",
        "arm64-bounded-w-rbit-v38",
        "arm64-bounded-equivalent-compact-v39",
        "arm64-bounded-local-fde-v40",
        "arm64-bounded-cfi-control-v41",
        "arm64-bounded-w-sdiv-v42",
        "arm64-bounded-w-udiv-v43",
        "arm64-bounded-rev-v44",
        "arm64-bounded-rev16-v45",
        "arm64-bounded-rev32-v46",
        "arm64-bounded-cls-v47",
        "arm64-bounded-movk-v48",
        "arm64-bounded-compare-branch-v49",
        "arm64-bounded-test-bit-branch-v50",
        "arm64-bounded-extract-class-v51",
        "arm64-bounded-cfi-control-v36",
    ]
    /// The one current engine model. Must equal the engine ANALYSIS_MODEL_VERSION; reuse is pinned to it.
    static let current = "arm64-whole-function-v52"
    static let known = cfg.union(["arm64-linear-v1", "arm64-linear-dwarf-v2"])
    static let evaluatedCFI = cfg.union(["arm64-linear-dwarf-v2"])
    /// Whole-function models, each with the names of the assumptions its conclusions can rest on.
    static let wholeFunction: [String: Set<String>] = [
        "arm64-whole-function-v52": ["callee_keeps_registers", "point_is_reached", "run_time_stack_space", "saved_slots_not_overwritten", "swift_error_register"],
    ]
    static let swiftCallerErrorTest = "swift-caller-error-test-v1"
    static let swiftImportEffectAdmission = "swift-import-effect-admission-v1"
    static let swiftIndirectTargetShape = "swift-indirect-target-shape-v1"
    static let swiftValueWitnessAdmission = "swift-value-witness-admission-v1"
    static let swiftViewTrees = "swift-view-trees-v6"
    static let swiftMetadata = "swift-runtime-metadata-v2"
    static let swiftReferences = "swift-references-v1"
    static let swiftBroadNativePairs: [(model: String, profile: String)] = [
        (model: "swift-broad-error-flow-v1", profile: "broad-v1"),
        (model: "swift-broad-error-flow-large-v1", profile: "broad-large-v1"),
        (model: "swift-broad-error-flow-extended-v1", profile: "broad-extended-v1"),
        (model: "swift-broad-error-flow-imports-v1", profile: "broad-imports-v1"),
        (model: "swift-broad-error-flow-extended-v2", profile: "broad-extended-v2"),
        (model: "swift-broad-error-flow-extended-v3", profile: "broad-extended-v3"),
        (model: "swift-broad-error-flow-extended-v4", profile: "broad-extended-v4"),
    ]
}
