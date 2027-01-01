import Foundation
import XCTest
@testable import AIRSCore

/// fixtures/swift-record-parents: the parent chains, the private discriminators, the addresses of declined
/// records and the payload size offsets, byte for byte as the Python reader writes them.
final class SwiftRecordParentsTests: XCTestCase {
    private var folder: URL {
        var folder = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { folder.deleteLastPathComponent() }
        return folder.appendingPathComponent("fixtures/swift-record-parents")
    }

    func testEveryImageReadsAsExpected() throws {
        for name in ["optimized", "unoptimized", "debug", "evolution", "changed", "forms", "forms-debug",
                     "forms-accessor", "scopes", "scopes-onone"] {
            let image = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
            let expected = try Data(contentsOf: folder.appendingPathComponent("expected/\(name).json"))
            let document = try SwiftMetadataReader().read(image)
            XCTAssertEqual(String(decoding: document.canonicalData(), as: UTF8.self),
                           String(decoding: expected, as: UTF8.self), name)
            XCTAssertEqual(try SwiftMetadataDocument.decode(expected), document, name)
        }
    }

    private struct Cases: Decodable {
        struct Limit: Decodable { let items: Int; let declinedAt: Bool; let contexts: Bool }
        struct Work: Decodable { let work: Int; let contexts: Bool }
        let image: String
        let limits: [Limit]
        let workLimits: [Work]
    }

    private func cases() throws -> (Cases, [[String: Any]]) {
        let data = try Data(contentsOf: folder.appendingPathComponent("cases.json"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        return (try JSONDecoder().decode(Cases.self, from: data), try XCTUnwrap(object["contexts"] as? [[String: Any]]))
    }

    private func bytes(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    func testTheHandMadeContexts() throws {
        let (cases, rows) = try cases()
        let document = try SwiftMetadataReader().read(bytes(cases.image))
        let written = try XCTUnwrap(JSONSerialization.jsonObject(with: document.canonicalData()) as? [String: Any])
        XCTAssertEqual(try XCTUnwrap(written["contexts"] as? [[String: Any]]) as NSArray, rows as NSArray)
        XCTAssertEqual(try SwiftMetadataDocument.decode(document.canonicalData()), document)
    }

    func testAContextThatRunsPastTheAddressSpace() throws {
        let data = try Data(contentsOf: folder.appendingPathComponent("cases.json"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let document = try SwiftMetadataReader().read(bytes("synthetic-top"))
        let written = try XCTUnwrap(JSONSerialization.jsonObject(with: document.canonicalData()) as? [String: Any])
        XCTAssertEqual(try XCTUnwrap(written["contexts"] as? [[String: Any]]) as NSArray,
                       try XCTUnwrap(object["topContexts"] as? [[String: Any]]) as NSArray)
    }

    func testATablePastItsWorkBoundIsLeftOut() throws {
        let large = try SwiftMetadataReader().read(bytes("synthetic-work"))
        XCTAssertEqual(large.types.count, 5000)
        XCTAssertEqual(large.contextsDeclined, "workLimit")
        XCTAssertTrue(large.contexts.isEmpty)
        for limit in try cases().0.workLimits {
            var reading = SMReading(try SMImage(bytes("changed")))
            reading.additionLimit = limit.work
            let document = try reading.document()
            XCTAssertEqual(!document.contexts.isEmpty, limit.contexts, "\(limit.work)")
            XCTAssertEqual(document.contextsDeclined, limit.contexts ? nil : "workLimit", "\(limit.work)")
        }
    }

    func testEachLaterFactIsLeftOutAtItsItem() throws {
        for limit in try cases().0.limits {
            var reading = SMReading(try SMImage(bytes("changed")))
            reading.itemLimit = limit.items
            let document = try reading.document()
            XCTAssertEqual(document.sections.contains { !$0.declinedAt.isEmpty }, limit.declinedAt, "\(limit.items)")
            XCTAssertEqual(!document.contexts.isEmpty, limit.contexts, "\(limit.items)")
            XCTAssertEqual(document.declinedAtDeclined == nil, limit.declinedAt, "\(limit.items)")
            XCTAssertEqual(document.contextsDeclined == nil, limit.contexts, "\(limit.items)")
        }
    }

    /// A document of the model before this one opens, and may not hold a later key.
    func testVersionOneDocumentsOpen() throws {
        let url = folder.deletingLastPathComponent()
            .appendingPathComponent("swift-metadata-comparison/documents/before-v1.json")
        let old = try Data(contentsOf: url)
        let document = try SwiftMetadataDocument.decode(old)
        XCTAssertEqual(document.model, "swift-runtime-metadata-v1")
        XCTAssertEqual(document.canonicalData(), old)
        let text = String(decoding: old, as: UTF8.self)
        XCTAssertThrowsError(try SwiftMetadataDocument.decode(Data(
            text.replacingOccurrences(of: "runtime-metadata-v1", with: "runtime-metadata-v2").utf8)))
    }
}
