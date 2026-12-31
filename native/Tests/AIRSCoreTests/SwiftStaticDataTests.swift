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
        let tables = try FileManager.default.contentsOfDirectory(atPath: Self.folder.appendingPathComponent("lines").path)
        for name in tables.filter({ $0.hasSuffix(".jsonl") }).map({ String($0.dropLast(6)) }) {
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
            var spans = Self.spans(document)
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
                           1 + document.records.count + document.references.count + document.unclaimed.count
                               + document.importedLayouts.count, name)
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
                guard key == "records" || key == "references" else {
                    stated[key] = value is NSNull ? nil : value
                    continue
                }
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

    /// An array whose stated count leads past the last address, in an image that is loaded near it.
    func testArrayThatEndsPastTheLastAddress() throws {
        var bytes = try Self.image("synthetic-objects")
        func number(_ at: Int, _ size: Int) -> UInt64 {
            (0..<size).reduce(0) { $0 | UInt64(bytes[at + $1]) << UInt64(8 * $1) }
        }
        func put(_ value: UInt64, _ at: Int) {
            for index in 0..<8 { bytes[at + index] = UInt8(truncatingIfNeeded: value >> UInt64(8 * index)) }
        }
        func arrays() throws -> [[String: Any]] {
            let records = try XCTUnwrap(Self.object(Self.document(bytes))["records"] as? [[String: Any]])
            return records.filter { $0["kind"] as? String == "staticArray" }
        }
        let shift: UInt64 = 0xffff_fff0_0000_0000
        var at = 32, segments: [(address: UInt64, size: UInt64, offset: UInt64)] = []
        for _ in 0..<number(16, 4) {
            if number(at, 4) == 0x19 {
                let address = number(at + 24, 8)
                segments.append((address &+ shift, number(at + 48, 8), number(at + 40, 8)))
                put(address &+ shift, at + 24)
                for section in 0..<Int(number(at + 64, 4)) {
                    put(number(at + 104 + 80 * section, 8) &+ shift, at + 104 + 80 * section)
                }
            }
            at += Int(number(at + 4, 4))
        }
        let before = try arrays()
        let array = try XCTUnwrap(before.first { $0["element"] as? String == "Sb" })
        let start = try XCTUnwrap(UInt64(XCTUnwrap(array["address"] as? String).dropFirst(2), radix: 16))
        let segment = try XCTUnwrap(segments.first { $0.address <= start && start - $0.address < $0.size })
        put(UInt64(Int64.max), Int(start - segment.address + segment.offset) + 24)
        put(UInt64(Int64.max) << 1, Int(start - segment.address + segment.offset) + 32)
        XCTAssertEqual(try arrays().count, before.count - 1)
    }

    /// A literal slot lies in its data place with all eight bytes: a data section that ends four bytes into one
    /// leaves its text without a use, and so without a row.
    func testLiteralSlotPastTheEndOfItsPlace() throws {
        let bytes = try Self.image("strings-o")
        func text(_ bytes: [UInt8]) throws -> [String] {
            try SwiftStaticDataReader().read(bytes).records.filter { $0.address == 0x2e00 }.map(\.state)
        }
        XCTAssertEqual(try text(bytes), ["proven"])
        XCTAssertEqual(try text(SwiftTables.changed(bytes, [.init(offset: 1576, hex: "2c00")])), [])
    }

    /// The proven records that lie in a data place, and the unclaimed ranges.
    /// A table in the code, a string literal and an Objective-C reference lie in no data place.
    static func spans(_ document: SwiftStaticData) -> [(UInt64, UInt64)] {
        let outside = ["selectorReference", "classReference", "protocolReference"]
        return document.records.filter {
            $0.state == "proven" && $0.section != "__TEXT,__text" && $0.section != "__TEXT,__cstring"
                && !outside.contains($0.kind ?? "")
        }.map { ($0.address, $0.end ?? 0) } + document.unclaimed.map { ($0.address, $0.end) }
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
