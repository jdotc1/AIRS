import AppKit
import SwiftUI
import LumenUI
import XCTest
@testable import AIRSCore
import AIRSEntitlements
@testable import AIRSApp

/// Holds a reader until the test lets it go.
private actor SessionHold {
    private var waiting: [CheckedContinuation<Void, Never>] = []
    private var open = false
    private(set) var entered = 0
    func wait() async {
        entered += 1
        if open { return }
        await withCheckedContinuation { waiting.append($0) }
    }
    func release() {
        open = true
        waiting.forEach { $0.resume() }
        waiting = []
    }
    /// Returns once a reader stands at the hold.
    func reached() async {
        while entered == 0 { try? await Task.sleep(nanoseconds: 2_000_000) }
    }
}

final class SwiftSessionTests: XCTestCase {
    private let images = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("fixtures/swift-runtime-metadata/images", isDirectory: true)

    private func image(_ name: String) -> URL { images.appendingPathComponent(name + ".macho") }

    private func scratch() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("swift-session-\(UUID())", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    private func holding(views hold: SessionHold) -> SwiftSessionReader {
        var reader = SwiftSessionReader.live
        reader.views = { bytes in
            await hold.wait()
            return try await SwiftSessionReader.live.views(bytes)
        }
        return reader
    }

    @MainActor
    private func opened(_ name: String, _ reader: SwiftSessionReader = .live) async -> SwiftSession {
        let session = SwiftSession(reader: reader)
        session.open(image(name))
        await session.waitUntilSettled()
        return session
    }

    @MainActor
    func testOpeningReadsTypesAndFunctionTablesAndNothingElse() async {
        let session = await opened("views")
        XCTAssertNil(session.errorMessage)
        XCTAssertEqual(session.fileName, "views.macho")
        XCTAssertEqual(session.architecture, "arm64")
        XCTAssertNotNil(session.types.value)
        XCTAssertNotNil(session.functions.value)
        XCTAssertEqual(session.slice?.slice.architecture, "arm64")
        XCTAssertEqual(session.slice?.bytes, [UInt8]((try? Data(contentsOf: image("views"))) ?? Data()))
        guard case .notRead = session.calls, case .notRead = session.views, case .notRead = session.data else {
            return XCTFail("Calls, views and constants are read only when asked for")
        }
    }

    @MainActor
    func testOneJobRunsAtATimeAndTheOthersWaitAndCanBeDropped() async {
        let hold = SessionHold()
        let session = await opened("views", holding(views: hold))
        session.request(.views)
        session.request(.data)
        session.request(.calls)
        XCTAssertEqual(session.running, .views)
        guard case .reading = session.views, case .waiting = session.data, case .waiting = session.calls else {
            return XCTFail("One reads, the others wait")
        }
        XCTAssertFalse(session.isBusy)
        session.cancel(.data)
        guard case .cancelled = session.data else { return XCTFail("A waiting read is dropped at once") }
        await hold.release()
        await session.waitUntilSettled()
        XCTAssertNotNil(session.views.value)
        XCTAssertNotNil(session.calls.value)
        XCTAssertNotNil(session.data.value, "The calls read hands out the constants it made")
        XCTAssertNil(session.running)
    }

    @MainActor
    func testCancelKeepsNothingAndTheNextJobStartsAfterTheReaderReturns() async {
        let hold = SessionHold()
        let session = await opened("views", holding(views: hold))
        session.request(.views)
        session.request(.data)
        await hold.reached()
        session.cancel(.views)
        guard case .cancelled = session.views else { return XCTFail("Cancelled at once") }
        guard case .waiting = session.data else { return XCTFail("The cancelled reader has not returned yet") }
        await hold.release()
        await session.waitUntilSettled()
        guard case .cancelled = session.views else { return XCTFail("The late result is dropped") }
        XCTAssertNotNil(session.data.value)
    }

    @MainActor
    func testAnotherFileAsksFirstAndDropsTheLateResultOfTheOldOne() async {
        let hold = SessionHold()
        let session = await opened("views", holding(views: hold))
        session.request(.views)
        await hold.reached()
        session.open(image("library"))
        XCTAssertTrue(session.asksToStop)
        session.keepReading()
        XCTAssertFalse(session.asksToStop)
        XCTAssertFalse(session.isOpening)
        guard case .reading = session.views else { return XCTFail("The read goes on") }

        session.open(image("library"))
        session.stopAndOpen()
        await session.waitUntilSettled()
        XCTAssertEqual(session.fileName, "library.macho")
        XCTAssertNotNil(session.functions.value, "The new file does not wait for the old reader")
        await hold.release()
        try? await Task.sleep(nanoseconds: 200_000_000)
        guard case .notRead = session.views else { return XCTFail("Nothing of the old file arrives") }
    }

    @MainActor
    func testAnotherArchitectureReadsAgainAndForgetsTheDocumentsAndTheHistory() async {
        let plain = image("views"), other = image("kinds-arm64e")
        var reader = SwiftSessionReader.live
        reader.architectures = { _ in ["arm64", "arm64e"] }
        reader.load = { _, architecture in
            try await SwiftSessionReader.live.load(architecture == "arm64e" ? other : plain, nil)
        }
        let session = await opened("views", reader)
        session.request(.data)
        await session.waitUntilSettled()
        XCTAssertNotNil(session.data.value)
        session.follow(.function(4), from: .type("Views.Sidebar"))
        XCTAssertTrue(session.canGoBack)
        session.choose(architecture: "arm64e")
        await session.waitUntilSettled()
        XCTAssertEqual(session.architecture, "arm64e")
        XCTAssertFalse(session.canGoBack)
        XCTAssertNil(session.route)
        guard case .notRead = session.data else { return XCTFail("The other slice has its own documents") }
    }

    @MainActor
    func testARefusalKeepsTheFileAndAReadersOwnSentenceIsStated() async throws {
        struct Refused: LocalizedError { var errorDescription: String? { "The reader's sentence." } }
        var reader = SwiftSessionReader.live
        reader.data = { _ in throw Refused() }
        let session = await opened("views", reader)
        session.request(.data)
        await session.waitUntilSettled()
        guard case .failed(let sentence) = session.data else { return XCTFail("Refused") }
        XCTAssertEqual(sentence, "The reader's sentence.")
        let other = try scratch().appendingPathComponent("notes.txt")
        try Data("not an image".utf8).write(to: other)
        session.open(other)
        await session.waitUntilSettled()
        XCTAssertEqual(session.errorMessage, "The input is not a Mach-O file.")
        XCTAssertEqual(session.fileName, "views.macho")
        XCTAssertNotNil(session.functions.value)
    }

    @MainActor
    func testPartsOfACallsReadAreKeptWhenItIsCancelled() async {
        let hold = SessionHold()
        var reader = SwiftSessionReader.live
        reader.calls = { bytes, progress, part in
            part(.staticData(try await SwiftSessionReader.live.data(bytes)))
            progress(.init(step: "functions", done: 1, total: 2))
            await hold.wait()
            return try await SwiftSessionReader.live.calls(bytes, progress, part)
        }
        let session = await opened("views", reader)
        session.request(.calls)
        session.request(.data)
        await hold.reached()
        while session.data.value == nil { await Task.yield() }
        while !session.statusLine.contains("1 of 2") { await Task.yield() }
        XCTAssertEqual(session.statusLine, "Reading calls: functions 1 of 2")
        session.cancel(.calls)
        await hold.release()
        await session.waitUntilSettled()
        XCTAssertNotNil(session.data.value)
        guard case .cancelled = session.calls else { return XCTFail("No calls") }
    }

    @MainActor
    func testNavigationStaysFreeWhileAReaderRunsAndQuitDoesNotWaitForIt() async throws {
        let root = try scratch()
        let audit = AuditWorkspace(recents: SettingsReviewRecents(), supportRoot: root, preferences: .standard)
        let entitlements = EntitlementsWorkspace(library: EntitlementReportLibrary(root: root.appendingPathComponent("reports")),
            batchHistory: EntitlementBatchHistory(root: root.appendingPathComponent("history")),
            recovery: EntitlementBatchRecovery(root: root.appendingPathComponent("recovery")),
            inspectionLibrary: InspectionLibrary(root: root.appendingPathComponent("inspection")))
        let fileOpen = AIRSFileOpen(hasModal: { false }, projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        let hold = SessionHold()
        let navigation = AIRSNavigation(swiftTypes: SwiftTypesWorkspace(session: SwiftSession(reader: holding(views: hold))))
        let session = navigation.swiftSession
        session.open(image("views"))
        await session.waitUntilSettled()
        session.request(.views)
        XCTAssertFalse(navigation.isSwiftBusy)
        for destination in [AIRSDestination.swiftViews, .swiftData, .swiftFunctions, .swiftTypes, .audit] {
            navigation.select(destination, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
            XCTAssertEqual(navigation.destination(audit: audit, entitlements: entitlements), destination)
        }
        session.follow(.record(8), from: .type("Views.Sidebar"))
        XCTAssertEqual(navigation.page, .swiftData)
        session.back()
        XCTAssertEqual(navigation.page, .swiftTypes)
        await navigation.swiftTypes.waitUntilShown()
        XCTAssertEqual(navigation.swiftTypes.detail?.fullName, "Views.Sidebar")
        session.showFunctions(of: "Views.Sidebar")
        XCTAssertEqual(navigation.page, .swiftFunctions)
        XCTAssertEqual(session.typeFilter, "Views.Sidebar")
        navigation.select(.swiftFlow, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
        XCTAssertEqual(navigation.swiftFlow.input, image("views"), "Error Flow starts with the open file")

        await hold.reached()
        // The held reader never returns here; the quit goes on without it.
        let ready = await session.finishBeforeQuit()
        XCTAssertTrue(ready)
        guard case .cancelled = session.views else { return XCTFail("The read was cancelled") }
        await hold.release()
    }

    @MainActor
    func testExportRefusesTheInputAndWritesTheDocumentsBytes() async throws {
        let root = try scratch()
        let binary = root.appendingPathComponent("copy.macho")
        try FileManager.default.copyItem(at: image("views"), to: binary)
        let session = SwiftSession()
        session.open(binary)
        await session.waitUntilSettled()
        let map = try XCTUnwrap(session.functions.value?.0)
        XCTAssertThrowsError(try session.export({ map.canonicalData() }, to: binary))
        XCTAssertEqual(try Data(contentsOf: binary), try Data(contentsOf: image("views")))
        XCTAssertEqual(session.exportName(".swift-function-map.json"), "copy.swift-function-map.json")
        let output = root.appendingPathComponent(session.exportName(".swift-function-map.json"))
        try session.export({ map.canonicalData() }, to: output)
        XCTAssertTrue(session.isBusy)
        await session.waitUntilSettled()
        XCTAssertEqual(session.status, "Exported copy.swift-function-map.json.")
        XCTAssertEqual(try Data(contentsOf: output), map.canonicalData())
        try session.export({ map.canonicalData() }, to: root.appendingPathComponent("missing/folder/map.json"))
        await session.waitUntilSettled()
        XCTAssertTrue(session.errorMessage?.hasPrefix("Export failed. ") == true, session.errorMessage ?? "")
    }

    @MainActor
    func testASavedReportHoldsTypesOnly() async throws {
        let root = try scratch()
        let read = await opened("views")
        let document = try XCTUnwrap(read.types.value)
        let json = root.appendingPathComponent("views.swift-metadata.json")
        try document.canonicalData().write(to: json)
        let session = SwiftSession()
        session.openSaved(json)
        await session.waitUntilSettled()
        XCTAssertTrue(session.isSaved)
        XCTAssertNil(session.slice)
        XCTAssertNotNil(session.types.value)
        session.request(.views)
        guard case .unavailable = session.functions, case .unavailable = session.views,
              case .unavailable = session.data, case .unavailable = session.calls else {
            return XCTFail("Only types")
        }
    }

    /// Lays each state of the pages out in the whole window without ordering it on screen. PNG files are
    /// written only when `AIRS_SWIFT_WINDOW_RENDERS` names a folder.
    @MainActor
    func testEveryStateLaysOutWithoutAWindowOnScreen() async throws {
        let root = try scratch()
        let output = ProcessInfo.processInfo.environment["AIRS_SWIFT_WINDOW_RENDERS"].map { URL(fileURLWithPath: $0, isDirectory: true) }
        if let output { try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true) }
        let audit = AuditWorkspace(recents: SettingsReviewRecents(), supportRoot: root, preferences: .standard)
        let entitlements = EntitlementsWorkspace(library: EntitlementReportLibrary(root: root.appendingPathComponent("reports")),
            batchHistory: EntitlementBatchHistory(root: root.appendingPathComponent("history")),
            recovery: EntitlementBatchRecovery(root: root.appendingPathComponent("recovery")),
            inspectionLibrary: InspectionLibrary(root: root.appendingPathComponent("inspection")))
        let fileOpen = AIRSFileOpen(hasModal: { false }, projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        let store = AIRSTheme.makeStore()
        let refused = "The input is not a Mach-O file."
        typealias Change = @MainActor (SwiftSession) -> Void
        let pages: [(String, AIRSPage, Bool, Change)] = [
            ("types-no-file", .swiftTypes, false, { _ in }),
            ("functions-no-file", .swiftFunctions, false, { _ in }),
            ("types-open", .swiftTypes, true, { _ in }),
            ("types-back-two-slices", .swiftTypes, true, { $0.choices = ["arm64", "arm64e"]; $0.canGoBack = true }),
            ("types-open-refused", .swiftTypes, true, { $0.errorMessage = refused }),
            ("views-reading", .swiftViews, true, { $0.views = .reading(nil) }),
            ("functions-reading-steps", .swiftFunctions, true,
             { $0.functions = .reading(.init(step: "functions", done: 40, total: 100)) }),
            ("data-waiting", .swiftData, true, { $0.running = .views; $0.data = .waiting }),
            ("views-cancelled", .swiftViews, true, { $0.views = .cancelled }),
            ("data-refused", .swiftData, true, { $0.data = .failed(refused) }),
            ("views-saved-only", .swiftViews, true, { $0.isSaved = true; $0.views = .unavailable("") }),
            ("views-back-two-slices", .swiftViews, true,
             { $0.choices = ["arm64", "arm64e"]; $0.canGoBack = true; $0.views = .cancelled }),
            ("functions-open-refused", .swiftFunctions, false, { $0.errorMessage = refused })
        ]
        let size = NSSize(width: 1200, height: 800)
        for dark in [false, true] {
            for (name, page, opens, change) in pages {
                let navigation = AIRSNavigation()
                let session = navigation.swiftSession
                // Calls, views and constants are set by hand, so that no page asks a reader for them.
                if opens {
                    session.open(image("views"))
                    await session.waitUntilSettled()
                    session.views = .cancelled; session.data = .cancelled
                }
                change(session)
                navigation.show(page)
                let view = AIRSWindowView(audit: audit, entitlements: entitlements, navigation: navigation, fileOpen: fileOpen)
                    .lumenMetrics(.standard)
                    .lumenPaletteRoot(store: store, windowChrome: false)
                    .preferredColorScheme(dark ? .dark : .light)
                    .background(Color(nsColor: .windowBackgroundColor))
                try await render(view, size: size, dark: dark, to: output?.appendingPathComponent("\(name)-\(dark ? "dark" : "light").png"))
            }
            let loose: [(String, AnyView)] = [
                ("filter-empty", AnyView(SwiftFilterEmptyView(filter: "Cart"))),
                ("calls-reading", AnyView(SwiftReadingView(kind: .calls, fileName: "views.macho",
                    progress: .init(step: "functions", done: 40, total: 100), cancel: {})))
            ]
            for (name, view) in loose {
                try await render(view.lumenPaletteRoot(store: store, windowChrome: false)
                    .background(Color(nsColor: .windowBackgroundColor)),
                    size: size, dark: dark, to: output?.appendingPathComponent("\(name)-\(dark ? "dark" : "light").png"))
            }
        }
        XCTAssertEqual(store.unknownTokens, [])
    }

    @MainActor
    private func render(_ view: some View, size: NSSize, dark: Bool, to file: URL?) async throws {
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentView = host
        window.setContentSize(size)
        defer { window.contentView = nil; window.close() }
        for _ in 0..<4 {
            host.layoutSubtreeIfNeeded()
            try await Task.sleep(nanoseconds: 60_000_000)
        }
        XCTAssertFalse(window.isVisible)
        XCTAssertLessThanOrEqual(host.fittingSize.width, size.width + 1)
        let bitmap = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: bitmap)
        if let file { try XCTUnwrap(bitmap.representation(using: .png, properties: [:])).write(to: file) }
    }
}
