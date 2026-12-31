import Observation

/// The pages exclude one another, so one value names the page in front.
enum AIRSPage: Sendable { case unwind, entitlements, swiftTypes, swiftFlow }

/// One AIRS window owns navigation for both workspaces and their commands.
@Observable
@MainActor
final class AIRSNavigation {
    private(set) var page: AIRSPage = .unwind
    var showsEntitlements: Bool { page == .entitlements }
    var showsSwiftTypes: Bool { page == .swiftTypes }
    var showsSwiftFlow: Bool { page == .swiftFlow }
    func show(_ page: AIRSPage) { self.page = page }
    let swiftTypes: SwiftTypesWorkspace
    let swiftFlow: SwiftFlowWorkspace
    /// A job on either Swift page. It holds back the rest of the app.
    var isSwiftBusy: Bool { swiftTypes.isBusy || swiftFlow.isBusy }
    private var rememberedUnwind: AIRSDestination = .audit
    private var rememberedEntitlements: AIRSDestination = .entitlements
    init(swiftFlow: SwiftFlowWorkspace? = nil, swiftTypes: SwiftTypesWorkspace? = nil) {
        self.swiftFlow = swiftFlow ?? SwiftFlowWorkspace()
        self.swiftTypes = swiftTypes ?? SwiftTypesWorkspace()
    }
    func allowsEntitlementNavigation(audit: AuditWorkspace, fileOpen: AIRSFileOpen) -> Bool {
        showsEntitlements && !isSwiftBusy && !audit.blocksFileOpen && !fileOpen.blocksActions && fileOpen.errorMessage == nil
    }
    func performAudit(_ action: () -> Void) {
        guard !isSwiftBusy else { return }
        show(.unwind)
        action()
    }
}

enum AIRSWorkspace: String, Sendable { case unwind, entitlements }

enum AIRSDestination: String, Hashable, CaseIterable, Identifiable {
    case swiftTypes, swiftFlow
    case audit, auditBatch, auditHistory, auditLibrary
    case entitlements, entitlementBatch, entitlementHistory, entitlementLibrary, entitlementRecovery
    var id: Self { self }
    var title: String {
        switch self {
        case .swiftTypes: return "Swift Types"
        case .swiftFlow: return "Swift Error Flow"
        case .audit: return "Unwind Analysis"
        case .entitlements: return "Compare Entitlements"
        case .auditBatch: return "Image Batches"
        case .entitlementBatch: return "Comparison Queue"
        case .auditHistory, .entitlementHistory: return "Batch History"
        case .auditLibrary, .entitlementLibrary: return "Report Library"
        case .entitlementRecovery: return "Recovery"
        }
    }
    var symbol: String {
        switch self {
        case .swiftTypes: return "curlybraces"
        case .swiftFlow: return "point.3.connected.trianglepath.dotted"
        case .audit: return AppDesign.Symbol.audit
        case .entitlements: return AppDesign.Symbol.entitlements
        case .auditBatch, .entitlementBatch: return AppDesign.Symbol.batch
        case .auditHistory, .entitlementHistory: return AppDesign.Symbol.history
        case .auditLibrary, .entitlementLibrary: return AppDesign.Symbol.library
        case .entitlementRecovery: return AppDesign.Symbol.recovery
        }
    }
}

extension AIRSNavigation {
    func remember(_ destination: AIRSDestination) {
        switch destination {
        case .entitlements, .entitlementBatch, .entitlementHistory, .entitlementLibrary, .entitlementRecovery:
            rememberedEntitlements = destination
        default:
            rememberedUnwind = destination
        }
    }
    func workspace(audit: AuditWorkspace, entitlements: EntitlementsWorkspace) -> AIRSWorkspace {
        switch destination(audit: audit, entitlements: entitlements) {
        case .entitlements, .entitlementBatch, .entitlementHistory, .entitlementLibrary, .entitlementRecovery: return .entitlements
        default: return .unwind
        }
    }

    func selectWorkspace(_ target: AIRSWorkspace, audit: AuditWorkspace,
                         entitlements: EntitlementsWorkspace, fileOpen: AIRSFileOpen) {
        guard canSelectDestination(audit: audit, entitlements: entitlements, fileOpen: fileOpen),
              workspace(audit: audit, entitlements: entitlements) != target else { return }
        let previous = destination(audit: audit, entitlements: entitlements)
        let next = target == .unwind ? rememberedUnwind : rememberedEntitlements
        select(next, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
        guard destination(audit: audit, entitlements: entitlements) == next else { return }
        if target == .unwind { rememberedEntitlements = previous } else { rememberedUnwind = previous }
    }

    func destination(audit: AuditWorkspace, entitlements: EntitlementsWorkspace) -> AIRSDestination {
        switch page {
        case .swiftTypes: return .swiftTypes
        case .swiftFlow: return .swiftFlow
        case .entitlements:
            if entitlements.showingBatchRecovery { return .entitlementRecovery }
            if entitlements.showingBatchHistory { return .entitlementHistory }
            if entitlements.showingBatch { return .entitlementBatch }
            if entitlements.showingLibrary { return .entitlementLibrary }
            return .entitlements
        case .unwind: break
        }
        if audit.showingBatchHistory { return .auditHistory }
        if audit.showingBatch { return .auditBatch }
        if audit.showingLibrary { return .auditLibrary }
        return .audit
    }

    func canSelectDestination(audit: AuditWorkspace, entitlements: EntitlementsWorkspace, fileOpen: AIRSFileOpen) -> Bool {
        !isSwiftBusy && !audit.blocksWorkspaceNavigation && !entitlements.isBusy && entitlements.errorMessage == nil &&
            !fileOpen.blocksActions && fileOpen.errorMessage == nil
    }

    func select(_ destination: AIRSDestination, audit: AuditWorkspace,
                entitlements: EntitlementsWorkspace, fileOpen: AIRSFileOpen) {
        guard canSelectDestination(audit: audit, entitlements: entitlements, fileOpen: fileOpen) else { return }
        // A failed checkpoint must retain a visible route to its settlement controls.
        guard !audit.hasUnsavedBatchHistory || destination == .auditBatch else { return }
        switch destination {
        case .swiftTypes: show(.swiftTypes)
        case .swiftFlow: show(.swiftFlow)
        case .audit:
            show(.unwind)
            audit.showingBatch = false; audit.showingBatchHistory = false; audit.showingLibrary = false
        case .auditBatch: show(.unwind); audit.showBatchResults()
        case .auditHistory: show(.unwind); audit.openBatchHistory()
        case .auditLibrary: show(.unwind); audit.openLibrary()
        case .entitlements: show(.entitlements); entitlements.showComparison()
        case .entitlementBatch: show(.entitlements); entitlements.openBatch()
        case .entitlementHistory: show(.entitlements); entitlements.openBatchHistory()
        case .entitlementLibrary: show(.entitlements); entitlements.openLibrary()
        case .entitlementRecovery: show(.entitlements); entitlements.openBatchRecovery()
        }
        remember(destination)
    }
}
