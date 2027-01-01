import AppKit
import SwiftUI
import LumenUI
import LumenTokens
import XCTest
import AIRSEntitlements
@testable import AIRSApp

/// The folder of the fixtures of the repository.
enum SwiftMetadataPageFixtures {
    static func folder(_ name: String) -> URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("fixtures/" + name, isDirectory: true)
    }
}

/// Draws the whole window, or a part of a page, off screen in both appearances.
@MainActor
struct SwiftPageRenders {
    let output: URL?
    /// Where the window's other parts keep their stores. The test removes it.
    let root: URL
    let store = AIRSTheme.makeStore()

    init(_ variable: String) throws {
        output = ProcessInfo.processInfo.environment[variable].map { URL(fileURLWithPath: $0, isDirectory: true) }
        if let output { try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true) }
        root = FileManager.default.temporaryDirectory.appendingPathComponent("swift-pages-\(UUID())")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    }

    /// The window on a page, with the session as `prepare` leaves it.
    func window(_ page: AIRSPage, _ name: String,
                prepare: @MainActor (SwiftSession) async throws -> Void) async throws {
        let audit = AuditWorkspace(recents: SettingsReviewRecents(), supportRoot: root, preferences: .standard)
        let entitlements = EntitlementsWorkspace(
            library: EntitlementReportLibrary(root: root.appendingPathComponent("reports")),
            batchHistory: EntitlementBatchHistory(root: root.appendingPathComponent("history")),
            recovery: EntitlementBatchRecovery(root: root.appendingPathComponent("recovery")),
            inspectionLibrary: InspectionLibrary(root: root.appendingPathComponent("inspection")))
        let fileOpen = AIRSFileOpen(hasModal: { false },
            projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        for dark in [false, true] {
            let navigation = AIRSNavigation()
            try await prepare(navigation.swiftSession)
            navigation.show(page)
            let view = AIRSWindowView(audit: audit, entitlements: entitlements, navigation: navigation,
                                      fileOpen: fileOpen)
                .lumenMetrics(.standard)
                .lumenPaletteRoot(store: store, windowChrome: false)
                .preferredColorScheme(dark ? .dark : .light)
                .background(Color(nsColor: .windowBackgroundColor))
            try await draw(view, name, size: NSSize(width: 1200, height: 800), dark: dark)
            XCTAssertNil(navigation.swiftSession.route, "\(name): the page that selects the target takes the route")
        }
        XCTAssertEqual(store.unknownTokens, [], "Every colour the page asks for is registered")
    }

    /// A page or a popover alone, for what the window holds no state for.
    func part(_ view: some View, _ name: String, size: NSSize = NSSize(width: 980, height: 750)) async throws {
        for dark in [false, true] {
            try await draw(view.lumenMetrics(.standard)
                .lumenPaletteRoot(store: store, windowChrome: false)
                .background(Color(nsColor: .windowBackgroundColor)), name, size: size, dark: dark)
        }
        XCTAssertEqual(store.unknownTokens, [], "Every colour the page asks for is registered")
    }

    private func draw(_ view: some View, _ name: String, size: NSSize, dark: Bool) async throws {
        let label = "\(name)-\(dark ? "dark" : "light")"
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentView = host
        window.setContentSize(size)
        defer { window.contentView = nil; window.close() }
        for _ in 0..<12 {
            host.layoutSubtreeIfNeeded()
            try await Task.sleep(nanoseconds: 60_000_000)
        }
        XCTAssertFalse(window.isVisible)
        XCTAssertLessThanOrEqual(host.fittingSize.width, size.width + 1, label)
        XCTAssertLessThanOrEqual(host.fittingSize.height, size.height + 1, label)
        let bitmap = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: bitmap)
        if let output {
            try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
                .write(to: output.appendingPathComponent(label + ".png"))
        }
    }
}
