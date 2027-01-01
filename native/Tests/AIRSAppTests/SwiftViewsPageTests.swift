import AppKit
import SwiftUI
import LumenUI
import LumenTokens
import XCTest
@testable import AIRSCore
@testable import AIRSApp

final class SwiftViewsPageTests: XCTestCase {
    private static let folder = SwiftMetadataPageFixtures.folder("swift-view-trees/images")

    private static func document(_ name: String) throws -> SwiftViewTrees {
        try SwiftViewTreesReader().read(Array(try Data(contentsOf: folder.appendingPathComponent(name + ".macho"))))
    }

    func testTheTreeIsTheRowsAndNoActionIsGivenToAButton() throws {
        let document = try Self.document("shelf-o")
        let content = SwiftViewsContent(document)
        XCTAssertEqual(content.roots.map(\.id), document.rows.indices.filter { document.rows[$0].parent == nil })
        XCTAssertEqual(content.roots.first?.isApp, true)
        var actions = 0
        for root in content.roots {
            let detail = try XCTUnwrap(content.detail(root.id))
            XCTAssertFalse(detail.nodes.contains { ["action", "closure", "literal"].contains(document.rows[$0.id].kind) })
            for node in detail.nodes {
                XCTAssertFalse(detail.actions.contains { node.title == $0.title })
            }
            for action in detail.actions {
                XCTAssertEqual(document.rows[action.id].parent, root.id)
                XCTAssertFalse(action.runs.isEmpty)
                XCTAssertFalse(action.position.isEmpty)
            }
            actions += detail.actions.count
        }
        XCTAssertEqual(actions, document.counts["action"])
        XCTAssertEqual(content.actionCount, document.counts["action"])
        XCTAssertEqual(content.unknownCounts.map(\.count).reduce(0, +),
                       document.counts.filter { $0.key.hasPrefix("unknown:") }.values.reduce(0, +))
        XCTAssertEqual(content.unknownCounts.count, document.counts.keys.filter { $0.hasPrefix("unknown:") }.count)
    }

    func testNamesOfSpelledTypes() {
        XCTAssertEqual(SwiftPageText.short("SwiftUI.VStack<SwiftUI.TupleView<(SwiftUI.Text, Views.Row)>>"), "VStack")
        XCTAssertEqual(SwiftPageText.short("Views.Box<Swift.Int>.Inner"), "Inner")
        XCTAssertEqual(SwiftPageText.tuple("(SwiftUI.Text, SwiftUI.Button<SwiftUI.Text>, (Swift.Int) -> ())")?
            .hasPrefix("(Text, Button, "), true)
        XCTAssertNil(SwiftPageText.tuple("SwiftUI.Text"))
    }

    @MainActor
    func testFilterAndALinkThatLiftsIt() async throws {
        let document = try Self.document("shelf-o")
        let model = SwiftViewsModel()
        await model.load(document)
        await model.waitUntilSettled()
        let content = try XCTUnwrap(model.content)
        XCTAssertEqual(model.selection, content.roots.first?.id)
        XCTAssertEqual(model.detail?.root.id, model.selection)

        model.filter = "no view of this name"
        await model.waitUntilSettled()
        XCTAssertTrue(model.shown.isEmpty)

        let last = try XCTUnwrap(content.roots.last)
        model.filter = last.title
        await model.waitUntilSettled()
        XCTAssertTrue(model.shown.contains { $0.id == last.id })

        let literal = try XCTUnwrap(document.rows.first { $0.kind == "literal" }?.value)
        model.filter = literal
        await model.waitUntilSettled()
        XCTAssertFalse(model.shown.isEmpty, literal)

        model.filter = "no view of this name"
        await model.waitUntilSettled()
        model.select(descriptor: try XCTUnwrap(last.descriptor))
        await model.waitUntilSettled()
        XCTAssertEqual(model.filter, "")
        XCTAssertEqual(model.selection, content.root(descriptor: last.descriptor ?? 0)?.id)
        XCTAssertEqual(model.shown.count, content.roots.count)
    }

    /// Every kind, role and reason that an image of the repository yields has a sentence.
    func testEveryCodeOfTheFixturesHasWords() throws {
        var missing = Set<String>()
        func need(_ table: [String: String], _ code: String?, _ name: String) {
            if let code, table[code] == nil { missing.insert(name + ":" + code) }
        }
        for url in try FileManager.default.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)
            where url.pathExtension == "macho" {
            let document = try SwiftViewTreesReader().read(Array(try Data(contentsOf: url)))
            for row in document.rows {
                need(SwiftReasonWords.treeKinds, row.kind, "kind")
                need(SwiftReasonWords.roles, row.role, "role")
                need(SwiftReasonWords.unknownRows, row.reason, "unknown")
                if row.kind == "unknown" { need(SwiftReasonWords.unknownPlaces, row.role, "place") }
                need(SwiftReasonWords.sourceUnknown, row.unknownSourceReason, "source")
                if case .unknown(let reason)? = row.slotFlow { need(SwiftReasonWords.slotUnknown, reason, "slot") }
                if case .types(let captures)? = row.captures {
                    for capture in captures { need(SwiftReasonWords.captureUnknown, capture.stored.reason, "capture") }
                }
            }
            for declined in document.declined where !declined.reason.hasPrefix("code:") {
                need(SwiftReasonWords.declinedBodies, declined.reason, "declined")
            }
        }
        XCTAssertEqual(missing, [])
    }

    /// Offscreen pictures of every state, in both appearances. `AIRS_SWIFT_VIEWS_RENDERS` names a folder.
    @MainActor
    func testPageRendersInEveryState() async throws {
        let renders = try SwiftPageRenders("AIRS_SWIFT_VIEWS_RENDERS")
        let root = renders.root
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        let shelf = try Self.document("shelf-o")
        func set(_ load: SwiftLoad<SwiftViewTrees>, file: String? = "shelf-o.macho",
                 in session: SwiftSession) {
            session.fileName = file
            session.architecture = file == nil ? nil : "arm64"
            session.views = load
            // Only a page that waits or reads has a job in front.
            if case .waiting = load { session.running = .types }
            if case .reading = load { session.running = .views }
        }
        func state(_ name: String, _ load: SwiftLoad<SwiftViewTrees>, file: String? = "shelf-o.macho") async throws {
            try await renders.window(.swiftViews, name) { set(load, file: file, in: $0) }
        }
        try await state("views-nofile", .notRead, file: nil)
        try await state("views-waiting", .waiting)
        try await state("views-reading", .reading(nil))
        try await state("views-cancelled", .cancelled)
        try await state("views-failed", .failed("The load commands of the image are malformed."))
        try await state("views-saved", .unavailable("saved"))

        func opened(_ name: String, _ image: String, _ descriptor: UInt64?) async throws {
            try await renders.window(.swiftViews, name) { session in
                session.open(Self.folder.appendingPathComponent(image + ".macho"))
                await session.waitUntilSettled()
                session.request(.views)
                await session.waitUntilSettled()
                session.route = descriptor.map { .view($0) }
            }
        }
        for root in SwiftViewsContent(shelf).roots {
            try await opened("views-read-shelf-\(root.title)", "shelf-o", root.descriptor)
        }
        for name in ["stored-o", "kept-o"] {
            let made = SwiftViewsContent(try Self.document(name))
            let most = try XCTUnwrap(made.roots.max {
                (made.detail($0.id)?.actions.count ?? 0) < (made.detail($1.id)?.actions.count ?? 0)
            })
            try await opened("views-read-\(name)", name, most.descriptor)
        }

        let model = SwiftViewsModel()
        await model.load(shelf)
        model.filter = "no view of this name"
        await model.waitUntilSettled()
        let filtered = SwiftSession()
        set(.read(shelf), in: filtered)
        try await renders.part(SwiftViewsPage(session: filtered, model: model), "views-filter-empty")

        var empty = shelf
        empty.rows = []
        empty.declined = [.init(record: 0x1000, descriptor: nil, reason: "bodyType")]
        try await state("views-empty", .read(empty), file: "empty.macho")
        try await renders.part(SwiftViewsDeclinedView(declined: SwiftViewsContent(empty).declined),
                               "views-declined", size: NSSize(width: 440, height: 200))
    }
}
