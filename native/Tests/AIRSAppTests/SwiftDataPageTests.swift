import AppKit
import SwiftUI
import XCTest
@testable import AIRSCore
@testable import AIRSApp

final class SwiftDataPageTests: XCTestCase {
    private static let folder = SwiftMetadataPageFixtures.folder("swift-static-data/images")

    private static func read(_ name: String) throws -> (SwiftStaticData, SwiftImageSlice) {
        let slice = try SwiftMetadataFile.load(folder.appendingPathComponent(name + ".macho"), architecture: nil)
        return (try SwiftStaticDataReader().read(slice.bytes), slice)
    }

    func testRowsAndNumbersAreTheDocuments() throws {
        let (document, slice) = try Self.read("strings-o")
        let content = SwiftDataContent(document, slice: slice)
        XCTAssertEqual(content.rows.count, document.records.count + document.unclaimed.count)
        XCTAssertEqual(Dictionary(uniqueKeysWithValues: content.provenCounts.map { ($0.name, $0.count) }).values.sorted(),
                       document.counts.proven.values.sorted())
        XCTAssertEqual(content.unknownCounts.map(\.count).sorted(), document.counts.unknown.values.sorted())
        XCTAssertEqual(Set(content.kinds), Set(document.counts.proven.keys))
        // The four lists hold every row once, and proven and unknown never stand in one.
        var listed = 0
        for show in SwiftDataContent.Show.allCases {
            let rows = SwiftDataContent.filter(content.rows, show: show, kind: nil, text: "").flatMap(\.rows)
            listed += rows.count
            for row in rows where show != .notCovered {
                XCTAssertEqual(document.records[row.index].state == "proven", show != .unknown)
            }
        }
        XCTAssertEqual(listed, content.rows.count)
        // No line without likely readings; with them, the number is the document's.
        XCTAssertNil(content.likelyNote)
        var likely = document
        likely.counts.likely = 3
        XCTAssertEqual(SwiftDataContent(likely, slice: slice).likelyNote?.hasPrefix("Likely readings: 3."), true)
    }

    func testLiteralTextIsReadAndSearchedAndWrittenOnOneLine() throws {
        let (document, slice) = try Self.read("strings-o")
        let content = SwiftDataContent(document, slice: slice)
        let texts = SwiftDataContent.filter(content.rows, show: .text, kind: "stringLiteral", text: "").flatMap(\.rows)
        XCTAssertEqual(texts.count, document.counts.proven["stringLiteral"])
        XCTAssertFalse(texts.contains { $0.title.contains("\n") })
        let reader = try XCTUnwrap(SwiftStaticDataText(slice: slice))
        let row = try XCTUnwrap(texts.first { (document.records[$0.index].size ?? 0) > 5 })
        let text = try XCTUnwrap(reader.text(of: document.records[row.index]))
        let found = SwiftDataContent.filter(content.rows, show: .text, kind: nil, text: text.uppercased())
        XCTAssertTrue(found.flatMap(\.rows).contains { $0.id == row.id })
        let detail = try XCTUnwrap(content.detail(row.id, isFunction: { _ in false }, typeNames: []))
        XCTAssertEqual(detail.text, text)
        XCTAssertEqual(detail.copy, text)
        XCTAssertEqual(detail.textNote, SwiftDataContent.literalNote)
        XCTAssertFalse(detail.uses.isEmpty)
        XCTAssertEqual(SwiftDataContent.line("a\nb\tc\u{0}d\u{202E}"), "a\\nb\\tc\\u{0}d\\u{202e}")

        // Without the slice there is no text, and the row says what the document does.
        let unread = SwiftDataContent(document, slice: nil)
        XCTAssertTrue(unread.rows[row.id].title.hasPrefix("String literal · "))
        XCTAssertNil(unread.detail(row.id, isFunction: { _ in false }, typeNames: [])?.text)
    }

    func testReferencesLinkBothWays() throws {
        let (document, slice) = try Self.read("closures-o")
        let content = SwiftDataContent(document, slice: slice)
        var followed = 0
        for reference in document.references {
            guard let target = reference.address, let record = content.record(holding: target),
                  let from = content.row(record: reference.record), let to = content.row(record: record.address)
            else { continue }
            let out = try XCTUnwrap(content.detail(from.id, isFunction: { _ in false }, typeNames: []))
            XCTAssertTrue(out.pointsTo.contains { $0.route == .record(record.address) })
            let into = try XCTUnwrap(content.detail(to.id, isFunction: { _ in false }, typeNames: []))
            XCTAssertTrue(into.pointedToBy.contains { $0.route == .record(reference.record) })
            followed += 1
            if followed == 20 { break }
        }
        XCTAssertGreaterThan(followed, 0)
    }

    @MainActor
    func testALinkLiftsTheFiltersThatHideItsRecord() async throws {
        let (document, slice) = try Self.read("closures-o")
        let model = SwiftDataModel()
        await model.load(document, slice: slice)
        await model.waitUntilSettled()
        model.show = .notCovered
        model.filter = "nothing at all"
        await model.waitUntilSettled()
        XCTAssertTrue(model.groups.isEmpty)
        let record = try XCTUnwrap(document.records.first { $0.kind == "captureDescriptor" })
        model.select(record: record.address + 4)
        await model.waitUntilSettled()
        XCTAssertEqual(model.filter, "")
        XCTAssertNil(model.kind)
        XCTAssertEqual(model.show, .records)
        XCTAssertEqual(model.detail?.row.address, record.address)
    }

    /// Every kind, state and reason that an image of the repository yields has a sentence.
    func testEveryCodeOfTheFixturesHasWords() throws {
        var missing = Set<String>()
        func need(_ table: [String: String], _ code: String?, _ name: String) {
            if let code, table[code] == nil { missing.insert(name + ":" + code) }
        }
        let images = try FileManager.default.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)
        var read = 0
        for url in images where url.pathExtension == "macho" {
            let slice = try SwiftMetadataFile.load(url, architecture: nil)
            guard let document = try? SwiftStaticDataReader().read(slice.bytes) else { continue }
            read += 1
            need(SwiftReasonWords.codeDeclined, document.code.declined, "code")
            for record in document.records {
                need(SwiftReasonWords.states, record.state, "state")
                need(SwiftReasonWords.recordKinds, record.kind, "kind")
                need(SwiftReasonWords.recordReasons, record.reason, "reason")
                need(SwiftReasonWords.recordReasonNames, record.reason, "reasonName")
                need(SwiftReasonWords.likelyAssumptions, record.likely?.by, "likely")
                for use in record.uses { need(SwiftReasonWords.uses, use.by, "use") }
            }
            for reference in document.references {
                need(SwiftReasonWords.referenceRoles, reference.role, "role")
                need(SwiftReasonWords.referenceForms, reference.form, "form")
                if let code = reference.declined, SwiftReasonWords.declinedReference(code) == nil {
                    missing.insert("declined:" + code)
                }
            }
            for range in document.unclaimed {
                for start in range.metadata { need(SwiftReasonWords.metadataStarts, start.kind, "start") }
            }
        }
        XCTAssertGreaterThan(read, 50)
        XCTAssertEqual(missing, [])
    }

    /// Offscreen pictures of every state, in both appearances. `AIRS_SWIFT_DATA_RENDERS` names a folder.
    @MainActor
    func testPageRendersInEveryState() async throws {
        let renders = try SwiftPageRenders("AIRS_SWIFT_DATA_RENDERS")
        let root = renders.root
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        let (strings, slice) = try Self.read("strings-o")
        func set(_ load: SwiftLoad<SwiftStaticData>, file: String? = "strings-o.macho",
                 in session: SwiftSession) {
            session.fileName = file
            session.architecture = file == nil ? nil : "arm64"
            session.data = load
            // Only a page that waits or reads has a job in front.
            if case .waiting = load { session.running = .types }
            if case .reading = load { session.running = .data }
        }
        func state(_ name: String, _ load: SwiftLoad<SwiftStaticData>, file: String? = "strings-o.macho") async throws {
            try await renders.window(.swiftData, name) { set(load, file: file, in: $0) }
        }
        try await state("data-nofile", .notRead, file: nil)
        try await state("data-waiting", .waiting)
        try await state("data-reading", .reading(nil))
        try await state("data-cancelled", .cancelled)
        try await state("data-failed", .failed("The load commands of the image are malformed."))
        try await state("data-saved", .unavailable("saved"))

        func opened(_ name: String, _ image: String, _ address: UInt64?) async throws {
            try await renders.window(.swiftData, name) { session in
                session.open(Self.folder.appendingPathComponent(image + ".macho"))
                await session.waitUntilSettled()
                session.request(.data)
                await session.waitUntilSettled()
                session.route = address.map { .record($0) }
            }
        }
        try await opened("data-read-text", "strings-o", nil)
        let plain = strings.records.first { $0.state == "proven" && $0.kind != "stringLiteral" && $0.text == nil }
        try await opened("data-read-records", "strings-o", try XCTUnwrap(plain).address)
        let unknown = try XCTUnwrap(strings.records.first { $0.state == "unknown" })
        try await opened("data-read-unknown", "strings-o", unknown.address)
        let (closures, _) = try Self.read("closures-o")
        let capture = try XCTUnwrap(closures.records.first { $0.kind == "captureDescriptor" })
        try await opened("data-read-capture", "closures-o", capture.address)

        func listed(_ name: String, _ change: (SwiftDataModel) -> Void) async throws {
            let model = SwiftDataModel()
            await model.load(strings, slice: slice)
            change(model)
            await model.waitUntilSettled()
            let session = SwiftSession()
            set(.read(strings), in: session)
            try await renders.part(SwiftDataPage(session: session, model: model), name)
        }
        try await listed("data-read-notcovered") { $0.show = .notCovered }
        var likely = strings
        likely.counts.likely = 3
        try await renders.window(.swiftData, "data-likely-line") { session in
            session.open(Self.folder.appendingPathComponent("strings-o.macho"))
            await session.waitUntilSettled()
            session.data = .read(likely)
        }
        try await listed("data-filter-empty") { $0.filter = "nothing of this text" }
        var empty = strings
        empty.records = []
        empty.unclaimed = []
        empty.references = []
        empty.code.declined = "noFunctionStarts"
        empty.counts = .init()
        try await state("data-empty", .read(empty))
        try await renders.part(SwiftDataKindsView(entries: SwiftDataContent(strings, slice: slice).provenCounts),
                               "data-kinds", size: NSSize(width: 400, height: 440))
    }
}
