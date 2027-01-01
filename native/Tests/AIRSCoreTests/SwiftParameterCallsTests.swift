import Foundation
import XCTest
@testable import AIRSCore

/// The native parameter call reader against the cases, the documents and the digests of
/// `fixtures/swift-parameter-calls`.
final class SwiftParameterCallsTests: XCTestCase {
    private static let fixtures = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-parameter-calls")
    private static let slotCalls = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-slot-calls")

    /// An image of this folder, or of the slot calls. The bytes are data: nothing is loaded or executed.
    private static func image(_ name: String) throws -> [UInt8] {
        let own = fixtures.appendingPathComponent("images/\(name).macho")
        let url = FileManager.default.fileExists(atPath: own.path) ? own
            : slotCalls.appendingPathComponent("images/\(name).macho")
        return [UInt8](try Data(contentsOf: url))
    }

    /// The document without its image, as JSON with sorted keys.
    private static func stated(_ value: Any) throws -> String {
        var object = try XCTUnwrap(value as? [String: Any])
        object["image"] = nil
        return String(decoding: try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]),
                      as: UTF8.self)
    }

    private static let read: @Sendable ([UInt8]) throws -> Data = {
        try SwiftParameterCallsReader().read($0).canonicalData()
    }

    func testEachCaseGivesExactlyItsDocument() throws {
        let table = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(contentsOf: Self.fixtures.appendingPathComponent("cases.json"))) as? [String: Any])
        var jobs: [(name: String, bytes: [UInt8], expected: String)] = []
        for (name, document) in try XCTUnwrap(table["images"] as? [String: Any]) {
            jobs.append((name, try Self.image(name), try Self.stated(document)))
        }
        for entry in try XCTUnwrap(table["cases"] as? [[String: Any]]) {
            let edits = try XCTUnwrap(entry["edits"] as? [[Any]]).map { row in
                SwiftTables.Edit(offset: try XCTUnwrap(row[0] as? Int), hex: try XCTUnwrap(row[1] as? String))
            }
            let bytes = SwiftTables.changed(try Self.image(try XCTUnwrap(entry["image"] as? String)), edits)
            jobs.append((try XCTUnwrap(entry["name"] as? String), bytes,
                         try Self.stated(try XCTUnwrap(entry["document"]))))
        }
        XCTAssertGreaterThan(jobs.count, 30)
        final class Misses: @unchecked Sendable {
            private let lock = NSLock()
            private var lines: [String] = []
            func add(_ line: String) { lock.withLock { lines.append(line) } }
            var sorted: [String] { lock.withLock { lines.sorted() } }
        }
        let misses = Misses(), all = jobs
        // Dispatch worker threads have 512 KB of stack, which is also what the app's readers get.
        DispatchQueue.concurrentPerform(iterations: all.count) { index in
            let job = all[index]
            do {
                let document = try Self.read(job.bytes)
                let found = try Self.stated(try JSONSerialization.jsonObject(with: document))
                if found != job.expected { misses.add("\(job.name):\n  \(found)\n  expected\n  \(job.expected)") }
            } catch {
                misses.add("\(job.name): \(error)")
            }
        }
        XCTAssertEqual(misses.sorted, [])
    }

    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }

    private static func digests() throws -> Digests {
        let url = fixtures.appendingPathComponent("digests.json")
        try XCTSkipUnless(FileManager.default.fileExists(atPath: url.path), "There are no digests yet.")
        return try SwiftTables.decoded(Digests.self, url)
    }

    func testCommittedDocumentsAndLines() throws {
        let folder = Self.fixtures.appendingPathComponent("expected")
        try XCTSkipUnless(FileManager.default.fileExists(atPath: folder.path), "There are no documents yet.")
        let names = try FileManager.default.contentsOfDirectory(atPath: folder.path)
            .filter { $0.hasSuffix(".json") }.map { String($0.dropLast(5)) }.sorted()
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let document = try SwiftParameterCallsReader().read(Self.image(name))
            XCTAssertEqual(document.canonicalData(),
                           try Data(contentsOf: folder.appendingPathComponent("\(name).json")), name)
            let lines = Self.fixtures.appendingPathComponent("lines/\(name).jsonl")
            if FileManager.default.fileExists(atPath: lines.path) {
                XCTAssertEqual(document.lines(), try Data(contentsOf: lines), name)
            }
        }
    }

    func testDigestsOfImagesCasesAndChangedCopies() throws {
        let digests = try Self.digests()
        try SwiftTables.check(images: digests.images, image: Self.image, Self.read)
        try SwiftTables.check(cases: Self.fixtures.appendingPathComponent("cases.json"), outcomes: digests.cases,
                              image: Self.image, Self.read)
        try SwiftTables.check(changed: digests.changed, image: Self.image, Self.read)
    }

    /// An image is refused exactly where the slot calls refuse it, with the same code.
    func testRefusalsAreThoseOfTheSlotCalls() throws {
        func code(_ read: () throws -> Void) -> String? {
            do { try read() } catch let refusal as SwiftMetadataRefusal { return refusal.code } catch { return "\(error)" }
            return nil
        }
        let whole = try Self.image("synthetic-parameter-calls")
        var otherProcessor = whole
        otherProcessor.replaceSubrange(4..<8, with: [7, 0, 0, 1])
        for bytes in [[], [UInt8](repeating: 0, count: 64), Array(whole.prefix(40)), Array(whole.prefix(0x700)),
                      otherProcessor] {
            let expected = code { _ = try SwiftSlotCallsReader().read(bytes) }
            XCTAssertNotNil(expected)
            XCTAssertEqual(code { _ = try SwiftParameterCallsReader().read(bytes) }, expected)
        }
    }
}
