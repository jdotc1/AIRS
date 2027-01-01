import Observation

/// The pages exclude one another, so one value names the page in front.
enum AIRSPage: Sendable {
    case unwind, entitlements, swiftTypes, swiftFunctions, swiftViews, swiftData, swiftFlow
}

/// One AIRS window owns navigation for both workspaces and their commands.
@Observable
@MainActor
final class AIRSNavigation {
    private(set) var page: AIRSPage = .unwind
    var showsEntitlements: Bool { page == .entitlements }
    var showsSwiftTypes: Bool { page == .swiftTypes }
    var showsSwiftFlow: Bool { page == .swiftFlow }
    /// One of the four pages that show the open Swift file.
    var showsSwiftSession: Bool {
        switch page {
        case .swiftTypes, .swiftFunctions, .swiftViews, .swiftData: true
        case .unwind, .entitlements, .swiftFlow: false
        }
    }
    var swiftSession: SwiftSession { swiftTypes.session }
    func show(_ page: AIRSPage) { self.page = page }
    let swiftTypes: SwiftTypesWorkspace
    let swiftFlow: SwiftFlowWorkspace
    /// Opening or exporting a Swift file, or a job of Error Flow. Reading a document holds nothing back.
    var isSwiftBusy: Bool { swiftSession.isBusy || swiftFlow.isBusy }
    private var rememberedUnwind: AIRSDestination = .audit
    private var rememberedEntitlements: AIRSDestination = .entitlements
    init(swiftFlow: SwiftFlowWorkspace? = nil, swiftTypes: SwiftTypesWorkspace? = nil) {
        self.swiftFlow = swiftFlow ?? SwiftFlowWorkspace()
        self.swiftTypes = swiftTypes ?? SwiftTypesWorkspace()
        swiftSession.showRoute = { [weak self] route in self?.show(route) }
        swiftSession.onFunctions = { [weak self] in self?.show(.swiftFunctions) }
    }
    func allowsEntitlementNavigation(audit: AuditWorkspace, fileOpen: AIRSFileOpen) -> Bool {
        showsEntitlements && !isSwiftBusy && !audit.blocksFileOpen && !fileOpen.blocksActions && fileOpen.errorMessage == nil
    }
    /// The page a link leads to. Types selects its own target; the other pages read theirs from the session.
    private func show(_ route: SwiftRoute) {
        switch route {
        case .type(let name):
            show(.swiftTypes); swiftTypes.select(named: name); swiftSession.route = nil
        case .function: show(.swiftFunctions)
        case .view: show(.swiftViews)
        case .record: show(.swiftData)
        }
    }
    func performAudit(_ action: () -> Void) {
        guard !isSwiftBusy else { return }
        show(.unwind)
        action()
    }
}

enum AIRSWorkspace: String, Sendable { case unwind, entitlements }

enum AIRSDestination: String, Hashable, CaseIterable, Identifiable {
    case swiftTypes, swiftFunctions, swiftViews, swiftData, swiftFlow
    case audit, auditBatch, auditHistory, auditLibrary
    case entitlements, entitlementBatch, entitlementHistory, entitlementLibrary, entitlementRecovery
    var id: Self { self }
    var title: String {
        switch self {
        case .swiftTypes: return "Types"
        case .swiftFunctions: return "Functions & Calls"
        case .swiftViews: return "Views & Buttons"
        case .swiftData: return "Constants & Text"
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
        case .swiftFunctions: return "function"
        case .swiftViews: return "rectangle.3.group"
        case .swiftData: return "textformat"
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
        case .swiftFunctions: return .swiftFunctions
        case .swiftViews: return .swiftViews
        case .swiftData: return .swiftData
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
        case .swiftFunctions: show(.swiftFunctions)
        case .swiftViews: show(.swiftViews)
        case .swiftData: show(.swiftData)
        case .swiftFlow:
            show(.swiftFlow)
            if swiftFlow.input == nil, !swiftSession.isSaved, let input = swiftSession.input { swiftFlow.selectInput(input) }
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
