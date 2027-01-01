import SwiftUI
import LumenUI
import LumenTokens
import AIRSEntitlements

/// One persistent shell for both workflows. Child pages own evidence, never window chrome.
struct AIRSWindowView: View {
    @ObservedObject var audit: AuditWorkspace
    @Bindable var entitlements: EntitlementsWorkspace
    @Bindable var navigation: AIRSNavigation
    @Bindable var fileOpen: AIRSFileOpen

    @Environment(\.lumenPalette) private var palette
    @State private var columns = NavigationSplitViewVisibility.all

    var body: some View {
        VStack(spacing: 0) {
            NavigationSplitView(columnVisibility: $columns) {
                AIRSSidebar(audit: audit, entitlements: entitlements, navigation: navigation, fileOpen: fileOpen)
                    .lumenSidebarColumn()
                    .lumenSidebarToggle(columnVisibility: $columns)
            } detail: {
                VStack(spacing: 0) {
                    if navigation.showsSwiftTypes {
                        SwiftTypesView(workspace: navigation.swiftTypes,
                            blocked: audit.isBusy || entitlements.isBusy)
                    } else if navigation.page == .swiftFunctions {
                        SwiftFunctionsView(session: navigation.swiftSession,
                            blocked: audit.isBusy || entitlements.isBusy)
                    } else if navigation.page == .swiftViews {
                        SwiftViewsPage(session: navigation.swiftSession,
                            blocked: audit.isBusy || entitlements.isBusy)
                    } else if navigation.page == .swiftData {
                        SwiftDataPage(session: navigation.swiftSession,
                            blocked: audit.isBusy || entitlements.isBusy)
                    } else if navigation.showsSwiftFlow {
                        SwiftFlowView(workspace: navigation.swiftFlow, audit: audit)
                    } else if navigation.showsEntitlements {
                        EntitlementsView(workspace: entitlements,
                            navigationAllowed: navigation.allowsEntitlementNavigation(audit: audit, fileOpen: fileOpen))
                    } else {
                        WorkspaceView(workspace: audit)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .background(palette[.bgCanvas])
                .disabled(fileOpen.blocksActions)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .navigationTitle(windowTitle)
            .toolbar { AIRSWindowToolbar(audit: audit, entitlements: entitlements,
                                         navigation: navigation, fileOpen: fileOpen) }
            LumenStatusBar {
                if isWorking { ProgressView().controlSize(.mini) }
                Text(currentStatus).lineLimit(1).help(currentStatus)
                Spacer(minLength: Lumen.Space.s4)
                if let cancel = cancelAction { Button("Cancel", action: cancel).controlSize(.mini) }
                Text("Local workspace")
            }
            .padding(.horizontal, Lumen.Space.s2)
            .padding(.vertical, Lumen.Space.s1)

        }
        .onChange(of: navigation.destination(audit: audit, entitlements: entitlements)) { old, new in
            navigation.remember(old)
            navigation.remember(new)
        }
        .sheet(item: $fileOpen.intakeReview) { review in
            AppIntakeView(review: review,
                inspect: { fileOpen.confirmIntake(audit: audit, entitlements: entitlements, navigation: navigation) },
                unwind: { fileOpen.confirmIntake(unwind: true, audit: audit, entitlements: entitlements, navigation: navigation) },
                swap: fileOpen.swapIntake, cancel: { fileOpen.intakeReview = nil })
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.archiveReview) { review in
            ArchiveReviewView(review: review,
                open: { _ = fileOpen.openArchiveAttachment($0, audit: audit, entitlements: entitlements, navigation: navigation) },
                cancel: fileOpen.cancelArchiveReview)
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.inventoryReview) { review in
            ComponentInventoryView(review: review, status: fileOpen.status, isWriting: fileOpen.isWritingInventory, busy: fileOpen.isBusy,
                captureSignature: { _ = fileOpen.captureSignatureEvidence($0, audit: audit, entitlements: entitlements) }, cancel: fileOpen.cancel,
                export: { fileOpen.chooseInventoryExport(audit: audit, entitlements: entitlements) }, close: fileOpen.closeInventory)
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.signatureEvidenceReview) { review in
            SignatureEvidenceReviewView(session: review, busy: fileOpen.isBusy, status: fileOpen.status,
                export: { fileOpen.chooseInventoryExport(audit: audit, entitlements: entitlements) }, close: fileOpen.closeSignatureEvidence)
                .interactiveDismissDisabled()
        }
        .sheet(item:$fileOpen.projectReview) { session in
            ProjectReviewView(session:session,busy:fileOpen.isBusy,status:fileOpen.status,batchCandidates:projectBatchChoices,
                select:{fileOpen.selectProject($0,audit:audit,entitlements:entitlements)},
                create:{fileOpen.createProject($0,audit:audit,entitlements:entitlements)},
                rename:{fileOpen.renameProject($0,audit:audit,entitlements:entitlements)},
                add:{fileOpen.chooseProjectEvidence(audit:audit,entitlements:entitlements)},
                pin:{fileOpen.pinProjectBaseline($0,audit:audit,entitlements:entitlements)},
                note:{fileOpen.annotateProject($0,acknowledged:$1,audit:audit,entitlements:entitlements)},
                review:{fileOpen.reviewProjectEvidence($0,audit:audit,entitlements:entitlements)},
                export:{fileOpen.exportProjectEvidence($0,audit:audit,entitlements:entitlements)},
                exportMetadata:{fileOpen.exportProjectEvidence(nil,audit:audit,entitlements:entitlements)},
                portablePreview:fileOpen.portableProjectPreview,
                settledExportPreview:fileOpen.settledProjectExportPreview,
                prepareSettledExport:{fileOpen.chooseSettledProjectExport(.export,entitlements:entitlements)},
                prepareSettledReexport:{fileOpen.chooseSettledProjectExport(.reexport,entitlements:entitlements)},
                confirmSettledExport:{fileOpen.chooseSettledProjectExportDestination(audit:audit,entitlements:entitlements)},
                cancelSettledExport:fileOpen.cancelSettledProjectExport,
                storePath:fileOpen.projectStore.storageRoot.path,
                canReturnToOriginalStore:fileOpen.canReturnToOriginalProjectStore,
                previewPortable:fileOpen.previewPortableProjectExport,
                choosePortablePackage:fileOpen.choosePortableProjectPackage,
                chooseSettledPackage:fileOpen.chooseSettledProjectPackage,importedHistory:fileOpen.importedProjectHistory,
                confirmPortable:{fileOpen.choosePortableProjectDestination(audit:audit,entitlements:entitlements)},
                cancelPortable:fileOpen.cancelPortableProjectPreview,
                returnToOriginalStore:{fileOpen.returnToOriginalProjectStore(audit:audit,entitlements:entitlements)},
                remove:{fileOpen.removeProjectEvidence($0,audit:audit,entitlements:entitlements)},
                removeUnreferenced:{fileOpen.removeUnreferencedProjectEvidence($0,audit:audit,entitlements:entitlements)},
                removeProject:{fileOpen.removeProject($0,audit:audit,entitlements:entitlements)},
                link:{fileOpen.linkProjectBatch($0,audit:audit,entitlements:entitlements)},close:fileOpen.closeProjects)
                .interactiveDismissDisabled()
        }
        .sheet(item:$fileOpen.decodeInventoryReview) {session in
            DecodeInventoryView(inventory:session.inventory,busy:fileOpen.isBusy,status:fileOpen.status,
                openAudit:{fileOpen.chooseDecodeAudit($0,audit:audit,entitlements:entitlements,navigation:navigation)},close:fileOpen.closeDecodeInventory)
                .interactiveDismissDisabled()
        }
        .sheet(item:$fileOpen.coverageReview) { _ in
            if let session = fileOpen.savedReportTriage {
                SavedReportTriageView(session: session, owner: fileOpen, audit: audit, entitlements: entitlements, navigation: navigation)
                    .interactiveDismissDisabled()
            }
        }
        .sheet(isPresented: Binding(get: { fileOpen.savedReportTriage != nil && fileOpen.coverageReview == nil },
                                    set: { if !$0 { fileOpen.closeCoverage() } })) {
            if let session = fileOpen.savedReportTriage {
                SavedReportTriageView(session: session, owner: fileOpen, audit: audit, entitlements: entitlements, navigation: navigation)
                    .interactiveDismissDisabled()
            }
        }
        .sheet(item:$fileOpen.policyReview) {session in
            PolicyReviewView(session:session,busy:fileOpen.isBusy,status:fileOpen.status,
                evaluate:fileOpen.evaluatePolicyReview,
                export:{fileOpen.chooseInventoryExport(audit:audit,entitlements:entitlements)},close:fileOpen.closePolicyReview)
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.assessmentReview) { session in
            AssessmentReviewView(session:session,busy:fileOpen.isBusy,status:fileOpen.status,
                run:{fileOpen.runAssessment($0,audit:audit,entitlements:entitlements)},cancel:fileOpen.cancel,
                export:{fileOpen.chooseInventoryExport(audit:audit,entitlements:entitlements)},close:fileOpen.closeAssessment)
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.componentPairReview, onDismiss: { fileOpen.componentPairDismissed(audit:audit,entitlements:entitlements) }) { pair in
            ComponentPairView(pair:pair,swap:fileOpen.swapComponentPair,cancel:{fileOpen.componentPairReview = nil},
                confirm:{fileOpen.confirmComponentPair($0,audit:audit,entitlements:entitlements)})
                .interactiveDismissDisabled()
        }
        .sheet(item: $fileOpen.componentReview) { session in
            ComponentReviewView(session:session,status:fileOpen.status,busy:fileOpen.isBusy,
                read:{fileOpen.readComponentEntitlements($0,audit:audit,entitlements:entitlements)},
                capture:{fileOpen.captureComponentSecurityEntitlements($0,componentID:$1,audit:audit,entitlements:entitlements)},
                captureSignature:{fileOpen.captureComponentSecuritySignature($0,componentID:$1,audit:audit,entitlements:entitlements)},
                export:{fileOpen.chooseInventoryExport(audit:audit,entitlements:entitlements)},
                exportDelta:{fileOpen.chooseSecurityDeltaExport(audit:audit,entitlements:entitlements)},close:fileOpen.closeComponentReview)
                .interactiveDismissDisabled()
        }
        .alert("Decoder inventory unavailable",isPresented:Binding(
            get:{fileOpen.decodeInventoryError != nil},
            set:{if !$0 {fileOpen.dismissDecodeInventoryError()}})) {
                Button("OK",role:.cancel) {fileOpen.dismissDecodeInventoryError()}
            } message: {Text(fileOpen.decodeInventoryError ?? "")}
        .alert("Reading of \(navigation.swiftSession.fileName ?? "the file") is still running.", isPresented: Binding(
            get: { navigation.swiftSession.asksToStop },
            set: { if !$0 { navigation.swiftSession.asksToStop = false } })) {
                Button("Stop and Open") { navigation.swiftSession.stopAndOpen() }
                Button("Keep Reading", role: .cancel) { navigation.swiftSession.keepReading() }
            } message: { Text("Opening another file stops it, and what it had not finished is lost.") }
        .dropDestination(for: URL.self) { urls, _ in
            guard !navigation.isSwiftBusy, !urls.isEmpty, !fileOpen.blocksActions, !audit.blocksFileOpen, !entitlements.isBusy else { return false }
            fileOpen.open(urls, audit: audit, entitlements: entitlements, navigation: navigation)
            return true
        }
        .tint(palette[.accent])
    }
    private var projectBatchChoices:[ProjectBatchChoice] {
        var auditIDs=Set(audit.batchHistoryEntries.filter{$0.issue == nil}.map(\.id))
        if let snapshot=audit.batchSnapshot,snapshot.checkpointRevision != nil {auditIDs.insert(snapshot.id)}
        var entitlementIDs=Set(entitlements.batchHistoryEntries.filter{$0.issue == nil}.map(\.id))
        if let id=entitlements.batchCheckpoint?.historyRecordID {entitlementIDs.insert(id)}
        return auditIDs.sorted{$0.uuidString<$1.uuidString}.map{.init(family:.audit,historyID:$0)}
            + entitlementIDs.sorted{$0.uuidString<$1.uuidString}.map{.init(family:.entitlements,historyID:$0)}
    }
    private var windowTitle: String {
        if navigation.showsSwiftSession {
            return navigation.destination(audit: audit, entitlements: entitlements).title
        }
        if navigation.showsSwiftFlow { return "Swift Error Flow" }
        return navigation.showsEntitlements ? "Entitlements" : "Unwind Analysis"
    }
    private var isWorking: Bool {
        navigation.isSwiftBusy || (navigation.showsSwiftSession && navigation.swiftSession.running != nil) || fileOpen.isBusy || (navigation.showsEntitlements ? entitlements.isWorking : audit.isBusy)
    }
    private var currentStatus: String {
        navigation.showsSwiftSession ? navigation.swiftSession.statusLine :
        navigation.showsSwiftFlow ? navigation.swiftFlow.status : fileOpen.isBusy ? fileOpen.status : (navigation.showsEntitlements ? entitlements.status : audit.status)
    }
    private var cancelAction: (() -> Void)? {
        navigation.swiftSession.isBusy || (navigation.showsSwiftSession && navigation.swiftSession.running != nil) ? navigation.swiftSession.cancelAction :
        navigation.swiftFlow.isBusy ? navigation.swiftFlow.cancel : fileOpen.isBusy ? (fileOpen.canCancel ? fileOpen.cancel : nil) :
            (navigation.showsEntitlements ? (entitlements.canCancel ? entitlements.cancel : nil) :
                (audit.isBusy && audit.canCancel ? audit.cancel : nil))
    }

}

private struct AIRSSidebar: View {
    @ObservedObject var audit: AuditWorkspace
    @Bindable var entitlements: EntitlementsWorkspace
    @Bindable var navigation: AIRSNavigation
    @Bindable var fileOpen: AIRSFileOpen

    var body: some View {
        VStack(spacing: 0) {
            LumenSidebarSection("Workspace") {
                LumenSidebarSwitcher(selection: Binding(
                    get: { navigation.workspace(audit: audit, entitlements: entitlements).rawValue },
                    set: { value in
                        guard let target = AIRSWorkspace(rawValue: value) else { return }
                        navigation.selectWorkspace(target, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
                    }), items: [
                        .init(id: "unwind", title: "Unwind Analysis", systemImage: AppDesign.Symbol.audit),
                        .init(id: "entitlements", title: "Compare Entitlements", systemImage: AppDesign.Symbol.entitlements)
                    ], shortcuts: false)
            }
            LumenSourceList(sections: navigation.workspace(audit: audit, entitlements: entitlements) == .unwind ? [
                section("Swift", [.swiftTypes, .swiftFunctions, .swiftViews, .swiftData, .swiftFlow]),
                section("Unwind", [.audit, .auditBatch, .auditHistory, .auditLibrary])
            ] : [section("Entitlements", [.entitlements, .entitlementBatch, .entitlementHistory,
                                           .entitlementLibrary, .entitlementRecovery])], selection: Binding(
            get: { navigation.destination(audit: audit, entitlements: entitlements).rawValue },
            set: { value in
                guard let value, let destination = AIRSDestination(rawValue: value) else { return }
                navigation.select(destination, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
            }))
        }
        .disabled(!navigation.canSelectDestination(audit: audit, entitlements: entitlements, fileOpen: fileOpen))
        .safeAreaInset(edge: .bottom) {
            Label("AIRS · Local evidence", systemImage: "internaldrive")
                .font(Lumen.Font.caption).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading).padding(Lumen.Space.s5)
        }
    }

    private func section(_ title: String, _ destinations: [AIRSDestination]) -> LumenSourceListSection {
        LumenSourceListSection(title, items: destinations.map {
            LumenSourceListItem(id: $0.rawValue, title: $0.title, systemImage: $0.symbol)
        })
    }
}

private struct AIRSWindowToolbar: ToolbarContent {
    @Environment(\.lumenResolvedChromeStyle) private var chromeStyle
    @ObservedObject var audit: AuditWorkspace
    @Bindable var entitlements: EntitlementsWorkspace
    @Bindable var navigation: AIRSNavigation
    @Bindable var fileOpen: AIRSFileOpen

    var body: some ToolbarContent {
        // One native toolbar item keeps AppKit from splitting or relocating individual actions.
        ToolbarItem(placement: .primaryAction) {
            HStack(spacing: Lumen.Space.s5) {
                HStack(spacing: Lumen.Space.s5) {
                    Menu {
                        if navigation.showsSwiftSession {
                            Button("Binary or App…", action: navigation.swiftSession.chooseInput)
                            Button("Saved Swift Types Report…", action: navigation.swiftSession.chooseSaved)
                        } else if navigation.showsSwiftFlow {
                            Button("Binary or App…", action: navigation.swiftFlow.chooseInput)
                            Button("Saved Swift Report…", action: navigation.swiftFlow.openSaved)
                        } else if navigation.showsEntitlements {
                            if navigation.destination(audit: audit, entitlements: entitlements) == .entitlements {
                                Button("Previous App…") { entitlements.choose(.previous) }
                                Button("Current App…") { entitlements.choose(.current) }
                                Divider()
                            } else if navigation.destination(audit: audit, entitlements: entitlements) == .entitlementBatch {
                                Button("Batch Manifest…", action: entitlements.chooseBatchManifest)
                                    .disabled(!entitlements.canImportBatchManifest)
                                Divider()
                            }
                            Button("Saved Comparison…", action: entitlements.chooseSavedReport)
                        } else {
                            Button("Binary or App…", action: audit.chooseBinary)
                            Button("Audit Report…", action: audit.chooseReport)
                            Divider()
                            Button("Discover App Images…", action: audit.chooseBundleDiscovery)
                            Button("Analyze Selected Images…", action: audit.chooseBatch)
                                .disabled(audit.hasUnretainedBatchReports)
                        }
                    } label: { HStack(spacing: 5) { Image(systemName: "folder"); Text("Open") }.fixedSize() }
                    .disabled(navigation.isSwiftBusy || audit.isBusy || entitlements.isBusy || fileOpen.blocksActions || audit.hasUnsavedBatchHistory)
                    Menu {
                        if navigation.showsEntitlements {
                            Button("Swap Previous and Current", action: entitlements.swap)
                                .disabled(!entitlements.model.canSwap)
                            Button("Keep Current Comparison") { entitlements.keepCurrentReport() }
                                .disabled(entitlements.model.report == nil)
                            Divider()
                            Button("Clear Comparison", action: { entitlements.clear() })
                                .disabled(entitlements.model.previous.isEmpty && entitlements.model.current.isEmpty)
                        } else {
                            Button("Attach dSYM…", action: audit.chooseDSYM).disabled(audit.report == nil)
                            Button("Compare Baseline…", action: audit.chooseBaseline).disabled(audit.report == nil)
                            Button("Keep Current Report", action: audit.keepCurrentReport).disabled(audit.report == nil)
                        }
                    } label: { HStack(spacing: 5) { Image(systemName: "ellipsis.circle"); Text("Actions") }.fixedSize() }
                    .disabled(navigation.isSwiftBusy || audit.isBusy || entitlements.isBusy || fileOpen.blocksActions ||
                              (navigation.showsEntitlements
                               ? navigation.destination(audit: audit, entitlements: entitlements) != .entitlements
                               : navigation.destination(audit: audit, entitlements: entitlements) != .audit))
                }
                LumenToolbarDivider()
                if navigation.page == .swiftFunctions || navigation.page == .swiftViews || navigation.page == .swiftData {
                    SwiftExportMenu(page: navigation.page, session: navigation.swiftSession)
                        .disabled(fileOpen.blocksActions)
                } else if navigation.showsSwiftTypes {
                    Menu {
                        Button("Interface as Swift Text…") { navigation.swiftTypes.chooseExport(.interface) }
                        Button("Evidence as JSON…") { navigation.swiftTypes.chooseExport(.evidence) }
                    } label: {
                        HStack(spacing: 5) { Image(systemName: "square.and.arrow.up"); Text("Export") }.fixedSize()
                    }
                    .disabled(navigation.swiftTypes.isBusy || navigation.swiftTypes.content == nil || fileOpen.blocksActions)
                } else if navigation.showsSwiftFlow {
                    Button(action: navigation.swiftFlow.chooseExport) { HStack(spacing: 5) { Image(systemName: "square.and.arrow.up"); Text("Export") }.fixedSize() }
                        .disabled(navigation.swiftFlow.isBusy || navigation.swiftFlow.report == nil || fileOpen.blocksActions)
                } else if navigation.showsEntitlements {
                    Menu {
                        Button("Complete JSON…", action: entitlements.chooseExport)
                        Button("Text Summary…", action: entitlements.chooseTextExport)
                    } label: {
                        HStack(spacing: 5) { Image(systemName: "square.and.arrow.up"); Text("Export") }.fixedSize()
                    }
                    .disabled(entitlements.isBusy || fileOpen.blocksActions || entitlements.model.report == nil ||
                              navigation.destination(audit: audit, entitlements: entitlements) != .entitlements)
                } else {
                    Button(action: audit.exportCurrentReport) { HStack(spacing: 5) { Image(systemName: "square.and.arrow.up"); Text("Export") }.fixedSize() }
                        .disabled(audit.isBusy || fileOpen.blocksActions || audit.report == nil ||
                                  navigation.destination(audit: audit, entitlements: entitlements) != .audit)
                }
            }
            .fixedSize(horizontal: true, vertical: false)
            .labelStyle(.titleAndIcon)
            .controlSize(.regular)
        }
        .lumenToolbarPlatter(chromeStyle)
    }
}

/// The exports of the pages that show a document of the open file. Each writes the reader's own bytes.
private struct SwiftExportMenu: View {
    let page: AIRSPage
    let session: SwiftSession

    var body: some View {
        Menu {
            switch page {
            case .swiftFunctions:
                Button("Function Tables as JSON…") {
                    if let map = session.functions.value?.0 {
                        session.export({ map.canonicalData() }, suggested: session.exportName(".swift-function-map.json"))
                    }
                }
                .disabled(session.functions.value == nil)
                Button("Calls as JSON…") {
                    if let calls = session.calls.value {
                        session.export({ calls.canonicalData() }, suggested: session.exportName(".swift-slot-calls.json"))
                    }
                }
                .disabled(session.calls.value == nil)
                Button("Calls as JSON Lines…") {
                    if let calls = session.calls.value {
                        session.export({ calls.lines() }, suggested: session.exportName(".swift-slot-calls.jsonl"))
                    }
                }
                .disabled(session.calls.value == nil)
            case .swiftViews:
                Button("View Tree as JSON…") {
                    if let views = session.views.value {
                        session.export({ views.canonicalData() }, suggested: session.exportName(".swift-view-trees.json"))
                    }
                }
                .disabled(session.views.value == nil)
            default:
                Button("Static Data as JSON…") {
                    if let data = session.data.value {
                        session.export({ data.canonicalData() }, suggested: session.exportName(".swift-static-data.json"))
                    }
                }
                .disabled(session.data.value == nil)
                Button("Static Data as JSON Lines…") {
                    if let data = session.data.value {
                        session.export({ data.lines() }, suggested: session.exportName(".swift-static-data.jsonl"))
                    }
                }
                .disabled(session.data.value == nil)
            }
        } label: {
            HStack(spacing: 5) { Image(systemName: "square.and.arrow.up"); Text("Export") }.fixedSize()
        }
        .disabled(session.isBusy)
    }
}
