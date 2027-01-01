import AppKit
import SwiftUI
import XCTest
import LumenUI
@testable import AIRSCore
@testable import AIRSApp

/// No page of the open file may need more than the window leaves it beside the sidebar.
@MainActor
final class SwiftPageWidthTests: XCTestCase {
    /// The sidebar as the window draws it, with room to spare.
    private static let sidebar: CGFloat = 250

    func testEveryPageFitsBesideTheSidebar() async throws {
        let folder = SwiftMetadataPageFixtures.folder("swift-static-data/images")
        let image = folder.appendingPathComponent("strings-o.macho")
        let session = SwiftSession()
        session.open(image)
        await session.waitUntilSettled()
        for kind in [SwiftDocumentKind.data, .calls, .views] {
            session.request(kind)
            await session.waitUntilSettled()
        }
        // The choice of a kind is as wide as the longest name, so the document gets a record of every kind.
        var document = try XCTUnwrap(session.data.value)
        let one = try XCTUnwrap(document.records.first { $0.state == "proven" })
        for kind in SwiftReasonWords.recordKinds.keys {
            var record = one
            record.kind = kind
            document.records.append(record)
        }
        session.data = .read(document)
        let types = SwiftTypesWorkspace()
        types.open(image)
        await types.waitUntilSettled()
        let store = AIRSTheme.makeStore()
        func narrowest(_ page: some View) async throws -> CGFloat {
            let host = NSHostingController(rootView: page.lumenMetrics(.standard)
                .lumenPaletteRoot(store: store, windowChrome: false))
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 781, height: 750),
                                  styleMask: [.titled], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.contentView = host.view
            defer { window.contentView = nil; window.close() }
            for _ in 0..<12 {
                host.view.layoutSubtreeIfNeeded()
                try await Task.sleep(for: .milliseconds(60))
            }
            return host.sizeThatFits(in: CGSize(width: 0, height: 750)).width
        }
        let widths = [
            "Types": try await narrowest(SwiftTypesView(workspace: types)),
            "Functions": try await narrowest(SwiftFunctionsView(session: session)),
            "Views": try await narrowest(SwiftViewsPage(session: session)),
            "Constants": try await narrowest(SwiftDataPage(session: session))
        ]
        for window in [CGFloat(1000), 1031, 1200] {
            for (page, width) in widths {
                XCTAssertLessThanOrEqual(width, window - Self.sidebar, "\(page) at \(window)")
            }
        }
        print("PAGE WIDTHS \(widths)")
    }
}
