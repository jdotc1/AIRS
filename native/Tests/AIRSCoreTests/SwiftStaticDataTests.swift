import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native static data reader against the documents and tables of `fixtures/swift-static-data`, and the
/// accounting of §8 on each of its images.
final class SwiftStaticDataTests: XCTestCase {
    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data")

    private static func image(_ name: String) throws -> [UInt8] {
        if name.hasPrefix("metadata/") {
            return try SwiftMetadataFixtures.image(String(name.dropFirst("metadata/".count)))
        }
        return Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftStaticDataReader().read(bytes).canonicalData()
    }

    private func names() throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: Self.folder.appendingPathComponent("images").path)
            .filter { $0.hasSuffix(".macho") }.map { String($0.dropLast(6)) }.sorted()
    }

    func testImagesGiveTheCommittedDocuments() throws {
        let expected = Self.folder.appendingPathComponent("expected")
        let files = try FileManager.default.contentsOfDirectory(atPath: expected.path).filter { $0.hasSuffix(".json") }
        XCTAssertFalse(files.isEmpty)
        for file in files {
            let name = String(file.dropLast(5))
            XCTAssertTrue(try Self.document(Self.image(name)) == Data(contentsOf: expected.appendingPathComponent(file)), name)
        }
        for name in ["closures-o", "keypaths-o"] {
            let lines = try Data(contentsOf: Self.folder.appendingPathComponent("lines/\(name).jsonl"))
            XCTAssertTrue(try SwiftStaticDataReader().read(Self.image(name)).lines() == lines, name)
        }
    }

    func testEveryImageAccounts() throws {
        for name in try names() {
            let document = try SwiftStaticDataReader().read(Self.image(name))
            let proven = document.records.filter { $0.state == "proven" }
            XCTAssertEqual(proven.count, document.counts.proven.values.reduce(0, +), name)
            XCTAssertEqual(document.records.count - proven.count, document.counts.unknown.values.reduce(0, +), name)
            XCTAssertEqual(document.references.count, document.counts.references, name)
            XCTAssertEqual(document.unclaimed.count, document.counts.unclaimed, name)
            // Proven records and unclaimed ranges together cover every data place exactly once.
            var spans = proven.map { ($0.address, $0.end ?? 0) } + document.unclaimed.map { ($0.address, $0.end) }
            spans.sort { $0.0 < $1.0 }
            var work = SMWork()
            let places = try SDPlaces(SMImage(Self.image(name)), &work).all.sorted { $0.address < $1.address }
            var next = 0
            for place in places {
                var at = place.address
                while at < place.end, next < spans.count, spans[next].0 == at, spans[next].1 > at {
                    at = spans[next].1
                    next += 1
                }
                XCTAssertEqual(at, place.end, "\(name) \(place.name)")
            }
            XCTAssertEqual(next, spans.count, name)
            XCTAssertEqual(document.lines().split(separator: 10).count,
                           1 + document.records.count + document.references.count + document.unclaimed.count, name)
        }
    }

    /// The document that each case of `cases.json` states, without `image`, is the one that is read.
    func testCasesStateTheirDocuments() throws {
        let table = try Self.object(Data(contentsOf: Self.folder.appendingPathComponent("cases.json")))
        let images = try XCTUnwrap(table["images"] as? [String: [String: Any]])
        for entry in try XCTUnwrap(table["cases"] as? [[String: Any]]) {
            let name = try XCTUnwrap(entry["name"] as? String), image = try XCTUnwrap(entry["image"] as? String)
            var stated = try XCTUnwrap(images[image])
            for (key, value) in try XCTUnwrap(entry["differs"] as? [String: Any]) {
                guard key == "records" || key == "references" else { stated[key] = value; continue }
                func address(_ row: [String: Any]) -> String {
                    key == "records" ? row["address"] as! String : "\(row["record"]!)+\(row["offset"]!)"
                }
                func order(_ row: String) -> [UInt64] {
                    row.split(separator: "+").map {
                        $0.hasPrefix("0x") ? UInt64($0.dropFirst(2), radix: 16)! : UInt64($0)!
                    }
                }
                var rows = Dictionary(uniqueKeysWithValues: try XCTUnwrap(stated[key] as? [[String: Any]])
                    .map { (address($0), $0 as Any) })
                for (row, changed) in try XCTUnwrap(value as? [String: Any]) {
                    rows[row] = changed is NSNull ? nil : changed
                }
                stated[key] = rows.keys.sorted { order($0).lexicographicallyPrecedes(order($1)) }.map { rows[$0]! }
            }
            let edits = try JSONDecoder().decode([SwiftTables.Edit].self, from:
                JSONSerialization.data(withJSONObject: try XCTUnwrap(entry["edits"])))
            var found = try Self.object(Self.document(SwiftTables.changed(Self.image(image), edits)))
            found["image"] = nil
            for key in Set(found.keys).union(stated.keys).sorted() {
                XCTAssertEqual(found[key] as? NSObject, stated[key] as? NSObject, "\(name) \(key)")
            }
        }
    }

    /// The case format does not state `image`: its `pointers` for opcodes, for neither command and for
    /// opcodes that are refused.
    func testImagePointers() throws {
        func pointers(_ edits: String) throws -> NSDictionary {
            let list = try JSONDecoder().decode([SwiftTables.Edit].self, from: Data(edits.utf8))
            let found = try Self.object(Self.document(SwiftTables.changed(Self.image("synthetic-opcodes"), list)))
            return try XCTUnwrap((found["image"] as? [String: Any])?["pointers"] as? NSDictionary)
        }
        XCTAssertEqual(try pointers("[]"), ["encoding": "opcodes"])
        XCTAssertEqual(try pointers(#"[[1072, "7f000000"]]"#), ["encoding": "none", "declined": "noFixups"])
        XCTAssertEqual(try pointers(#"[[1120, "22000000"]]"#), ["encoding": "opcodes", "declined": "fixupOpcodes"])
    }

    private static func object(_ data: Data) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    func testCommittedDigests() throws {
        let url = Self.folder.appendingPathComponent("digests.json")
        try XCTSkipUnless(FileManager.default.fileExists(atPath: url.path), "There are no digests.")
        let digests = try SwiftTables.decoded(Digests.self, url)
        try SwiftTables.check(images: digests.images, image: Self.image, Self.document)
        let cases = try Self.object(Data(contentsOf: Self.folder.appendingPathComponent("cases.json")))
        for entry in try XCTUnwrap(cases["cases"] as? [[String: Any]]) {
            let name = try XCTUnwrap(entry["name"] as? String), image = try XCTUnwrap(entry["image"] as? String)
            let edits = try JSONDecoder().decode([SwiftTables.Edit].self, from:
                JSONSerialization.data(withJSONObject: try XCTUnwrap(entry["edits"])))
            let bytes = try Self.document(SwiftTables.changed(Self.image(image), edits))
            XCTAssertEqual(SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined(),
                           digests.cases[name], name)
        }
        try SwiftTables.check(changed: digests.changed, image: Self.image, Self.document)
    }
}
