import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native dispatch slot reader against the documents and tables of `fixtures/swift-dispatch-slots`, and
/// the accounting of §8.5 on each of its images.
final class SwiftDispatchSlotsTests: XCTestCase {
    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-dispatch-slots")

    private static func exists(_ path: String) -> Bool {
        FileManager.default.fileExists(atPath: folder.appendingPathComponent(path).path)
    }

    private static func image(_ name: String) throws -> [UInt8] {
        if name.hasPrefix("metadata/") {
            return try SwiftMetadataFixtures.image(String(name.dropFirst("metadata/".count)))
        }
        return Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftDispatchSlotsReader().read(bytes).canonicalData()
    }

    private static func files(_ path: String, _ suffix: String) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: folder.appendingPathComponent(path).path)
            .filter { $0.hasSuffix(suffix) }.map { String($0.dropLast(suffix.count)) }.sorted()
    }

    func testImagesGiveTheCommittedDocuments() throws {
        try XCTSkipUnless(Self.exists("expected"), "There are no expected documents.")
        let names = try Self.files("expected", ".json")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try Self.document(Self.image(name)) == expected, name)
        }
        guard Self.exists("lines") else { return }
        for name in try Self.files("lines", ".jsonl") {
            let lines = try Data(contentsOf: Self.folder.appendingPathComponent("lines/\(name).jsonl"))
            XCTAssertTrue(try SwiftDispatchSlotsReader().read(Self.image(name)).lines() == lines, name)
        }
    }

    func testEveryImageAccounts() throws {
        let names = try Self.files("images", ".macho")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let document = try SwiftDispatchSlotsReader().read(Self.image(name))
            XCTAssertEqual(document.types.count, document.counts.types.values.reduce(0, +), name)
            XCTAssertEqual(document.tables.count,
                           document.counts.tables.values.reduce(0) { $0 + $1.proven + $1.unknown }, name)
            XCTAssertEqual(document.slots.count,
                           document.counts.slots.values.reduce(0) { $0 + $1.proven + $1.unknown }, name)
            let slots = Dictionary(grouping: document.slots) { "\($0.tableKind) \($0.table)" }
            for table in document.tables {
                let rows = slots["\(table.kind) \(table.address)"] ?? []
                if table.state != "proven" {
                    XCTAssertTrue(rows.isEmpty, name)
                    continue
                }
                guard let end = table.end else { continue }
                let start = table.start ?? table.address
                XCTAssertEqual(rows.compactMap(\.offset).map { Int64(table.address) + $0 },
                               stride(from: Int64(start), to: Int64(end), by: 8).map { $0 },
                               "\(name) \(table.kind) \(table.address)")
            }
            XCTAssertEqual(document.lines().split(separator: 10).count,
                           1 + document.types.count + document.tables.count + document.slots.count, name)
        }
    }

    /// The document that each case of `cases.json` states, without `image`, is the one that is read.
    func testCasesStateTheirDocuments() throws {
        try XCTSkipUnless(Self.exists("cases.json"), "There are no cases.")
        let table = try Self.object(Data(contentsOf: Self.folder.appendingPathComponent("cases.json")))
        let images = try XCTUnwrap(table["images"] as? [String: [String: Any]])
        for entry in try XCTUnwrap(table["cases"] as? [[String: Any]]) {
            let name = try XCTUnwrap(entry["name"] as? String), image = try XCTUnwrap(entry["image"] as? String)
            var stated = try XCTUnwrap(images[image])
            for (key, value) in try XCTUnwrap(entry["differs"] as? [String: Any]) {
                guard key == "types" || key == "tables" || key == "slots" else { stated[key] = value; continue }
                func number(_ value: Any?) -> UInt64 {
                    UInt64((value as? String ?? "0x0").dropFirst(2), radix: 16) ?? 0
                }
                // How a row is named.
                func row(_ row: [String: Any]) -> String {
                    switch key {
                    case "types": return row["address"] as! String
                    case "tables": return "\(row["address"]!)|\(row["kind"]!)|\(row["conformance"] ?? "")"
                    default: return "\(row["table"]!)|\(row["tableKind"]!)|\(row["from"]!)"
                    }
                }
                func precedes(_ a: [String: Any], _ b: [String: Any]) -> Bool {
                    let first = number(a[key == "slots" ? "table" : "address"])
                    let second = number(b[key == "slots" ? "table" : "address"])
                    if first != second { return first < second }
                    let kind = key == "slots" ? "tableKind" : "kind"
                    if a[kind] as? String != b[kind] as? String {
                        return (a[kind] as? String ?? "") < (b[kind] as? String ?? "")
                    }
                    let offsets = ((a["offset"] as? NSNumber)?.int64Value ?? .max,
                                   (b["offset"] as? NSNumber)?.int64Value ?? .max)
                    if offsets.0 != offsets.1 { return offsets.0 < offsets.1 }
                    if key == "slots" { return number(a["from"]) < number(b["from"]) }
                    return number(a["conformance"]) < number(b["conformance"])
                }
                var rows = Dictionary((try XCTUnwrap(stated[key] as? [[String: Any]])).map { (row($0), $0) },
                                      uniquingKeysWith: { first, _ in first })
                for (name, changed) in try XCTUnwrap(value as? [String: Any]) {
                    rows[name] = changed as? [String: Any]
                }
                stated[key] = rows.values.sorted(by: precedes)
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

    private static func object(_ data: Data) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    func testCommittedDigests() throws {
        try XCTSkipUnless(Self.exists("digests.json"), "There are no digests.")
        let digests = try SwiftTables.decoded(Digests.self, Self.folder.appendingPathComponent("digests.json"))
        try SwiftTables.check(images: digests.images, image: Self.image, Self.document)
        if Self.exists("cases.json") {
            let cases = try Self.object(Data(contentsOf: Self.folder.appendingPathComponent("cases.json")))
            for entry in try XCTUnwrap(cases["cases"] as? [[String: Any]]) {
                let name = try XCTUnwrap(entry["name"] as? String), image = try XCTUnwrap(entry["image"] as? String)
                let edits = try JSONDecoder().decode([SwiftTables.Edit].self, from:
                    JSONSerialization.data(withJSONObject: try XCTUnwrap(entry["edits"])))
                let bytes = try Self.document(SwiftTables.changed(Self.image(image), edits))
                XCTAssertEqual(SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined(),
                               digests.cases[name], name)
            }
        }
        try SwiftTables.check(changed: digests.changed, image: Self.image, Self.document)
    }
}
