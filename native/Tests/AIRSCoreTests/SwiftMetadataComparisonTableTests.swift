import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native comparison against the committed tables of `fixtures/swift-metadata-comparison`. The Python
/// tests hold the reference comparison to the same tables, so a result here is either the same document
/// byte for byte or the same refusal code.
final class SwiftMetadataComparisonTableTests: XCTestCase {
    private struct Digests: Decodable {
        let pairs: [String: String]
        let cases: [String: [String]]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-metadata-comparison")

    private func digests() throws -> Digests {
        try SwiftTables.decoded(Digests.self, Self.folder.appendingPathComponent("digests.json"))
    }

    private func object(_ name: String) throws -> [String: Any] {
        let data = try Data(contentsOf: Self.folder.appendingPathComponent(name))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    /// A metadata document of this folder, or `metadata/NAME` for one of the metadata fixtures.
    private func document(_ name: String) throws -> Data {
        let url = name.hasPrefix("metadata/")
            ? SwiftMetadataFixtures.folder.appendingPathComponent("expected/\(name.dropFirst("metadata/".count)).json")
            : Self.folder.appendingPathComponent("documents/\(name).json")
        return try Data(contentsOf: url)
    }

    private func outcome(_ compare: () throws -> SwiftMetadataComparison) throws -> String {
        do { return digest(try compare().canonicalData()) } catch let refusal as SwiftMetadataRefusal { return refusal.code }
    }

    private func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    /// One side of a case: a document, or `text` that stands for the bytes themselves.
    private func side(_ value: Any?) throws -> Data {
        let object = try XCTUnwrap(value as? [String: Any])
        if object.count == 1, let text = object["text"] as? String { return Data(text.utf8) }
        return try canonical(object)
    }

    /// The form of the reader contract's §12.1. The sorted keys of JSONSerialization are not in byte order.
    private func canonical(_ value: Any) throws -> Data {
        func text(_ string: String) -> String {
            var result = "\""
            for unit in string.utf16 {
                switch unit {
                case 0x22: result += "\\\""
                case 0x5c: result += "\\\\"
                case 0x08: result += "\\b"
                case 0x09: result += "\\t"
                case 0x0a: result += "\\n"
                case 0x0c: result += "\\f"
                case 0x0d: result += "\\r"
                case 0x20...0x7e: result.unicodeScalars.append(Unicode.Scalar(UInt8(unit)))
                default: result += String(format: "\\u%04x", unit)
                }
            }
            return result + "\""
        }
        func write(_ value: Any) throws -> String {
            if let string = value as? String { return text(string) }
            if let number = value as? NSNumber {
                return CFGetTypeID(number) == CFBooleanGetTypeID() ? (number.boolValue ? "true" : "false") : number.stringValue
            }
            if let list = value as? [Any] { return "[" + (try list.map(write).joined(separator: ",")) + "]" }
            let object = try XCTUnwrap(value as? [String: Any])
            let keys = object.keys.sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) }
            return "{" + (try keys.map { text($0) + ":" + (try write(object[$0] as Any)) }.joined(separator: ",")) + "}"
        }
        return Data((try write(value) + "\n").utf8)
    }

    private func value(_ document: Any, at pointer: String) -> Any? {
        var found: Any? = document
        for step in pointer.split(separator: "/") {
            let part = String(step.replacing("~1", with: "/").replacing("~0", with: "~"))
            if let list = found as? [Any] {
                found = Int(part).flatMap { list.indices.contains($0) ? list[$0] : nil }
            } else {
                found = (found as? [String: Any])?[part]
            }
        }
        return found
    }

    func testCasesWorkedOutByHand() throws {
        let cases = try XCTUnwrap(try object("cases.json")["cases"] as? [[String: Any]])
        let outcomes = try digests().cases
        XCTAssertGreaterThan(cases.count, 200)
        XCTAssertEqual(cases.count, outcomes.count)
        for entry in cases {
            let name = try XCTUnwrap(entry["name"] as? String)
            let before = try side(entry["before"]), after = try side(entry["after"])
            let expected = try XCTUnwrap(outcomes[name])
            XCTAssertEqual(try outcome { try .init(before: before, after: after) }, expected[0], name)
            XCTAssertEqual(try outcome { try .init(before: after, after: before) }, expected[1], "\(name), exchanged")
            guard let values = entry["values"] as? [[Any]] else {
                XCTAssertEqual(expected[0], entry["refusal"] as? String, name)
                continue
            }
            let data = try SwiftMetadataComparison(before: before, after: after).canonicalData()
            let found = try JSONSerialization.jsonObject(with: data)
            for row in values {
                let pointer = try XCTUnwrap(row[0] as? String)
                let wanted = row[1] is NSNull ? nil : try canonical([row[1]])
                XCTAssertEqual(try value(found, at: pointer).map { try canonical([$0]) }, wanted, "\(name) \(pointer)")
            }
        }
    }

    func testTheOwnedPairDiffersAsItsSourcesDo() throws {
        let listed = try XCTUnwrap(try object("differences.json")["rows"] as? [[String: Any]])
        XCTAssertEqual(listed.count, 60)
        let data = try SwiftMetadataComparison(before: document("before"), after: document("after")).canonicalData()
        let found = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(try canonical(XCTUnwrap(found["rows"])),
                       try canonical(listed.map { row in row.filter { $0.key != "because" } }))
        XCTAssertEqual(data, try Data(contentsOf: Self.folder.appendingPathComponent("expected/before-after.json")))
    }

    func testEveryPairOfDocuments() throws {
        let outcomes = try digests().pairs
        XCTAssertEqual(outcomes.count, 576)
        var documents: [String: SwiftMetadataDocument] = [:]
        for name in Set(outcomes.keys.flatMap { $0.split(separator: " ").map(String.init) }) {
            documents[name] = try SwiftMetadataDocument.decode(document(name))
        }
        XCTAssertEqual(documents.count, 24)
        for (pair, expected) in outcomes {
            let names = pair.split(separator: " ").map(String.init)
            let before = try XCTUnwrap(documents[names[0]]), after = try XCTUnwrap(documents[names[1]])
            XCTAssertEqual(try outcome { try .init(before: before, after: after) }, expected, pair)
        }
    }

    func testSavedVersionOneDocumentsCompareAsVersionTwoDo() throws {
        func found(_ before: String, _ after: String) throws -> [String: Any] {
            let data = try SwiftMetadataComparison(
                before: SwiftMetadataComparison.document(document(before)),
                after: SwiftMetadataComparison.document(document(after))).canonicalData()
            return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        }
        let newer = try found("before", "after"), older = try found("before-v1", "after-v1")
        let mixed = try found("before-v1", "after")
        for other in [older, mixed] {
            XCTAssertEqual(try canonical(XCTUnwrap(other["rows"])), try canonical(XCTUnwrap(newer["rows"])))
        }
        XCTAssertEqual(older["metadataModel"] as? String, "swift-runtime-metadata-v1")
        XCTAssertNil((older["before"] as? [String: Any])?["metadataModel"])
        XCTAssertEqual(mixed["metadataModel"] as? String, "swift-runtime-metadata-v2")
        XCTAssertEqual((mixed["before"] as? [String: Any])?["metadataModel"] as? String, "swift-runtime-metadata-v1")
        XCTAssertEqual((mixed["after"] as? [String: Any])?["metadataModel"] as? String, "swift-runtime-metadata-v2")
    }

    /// The images of this folder give its documents, so the comparison starts from what the reader writes.
    func testTheImagesGiveTheDocuments() throws {
        for name in ["before", "after", "before-o", "before-names-off", "before-reflection-off"] {
            let bytes = try Data(contentsOf: Self.folder.appendingPathComponent("images/\(name).macho"))
            XCTAssertTrue(try SwiftMetadataReader().read([UInt8](bytes)).canonicalData() == document(name), name)
        }
    }
}
