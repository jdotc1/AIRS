import Foundation
import XCTest
@testable import AIRSCore

/// The jump tables and async function pointers of the `jumps-*` fixture images: the accounting, and their
/// rows against the committed documents once those state this model.
final class SwiftStaticDataTablesTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data")
    private static let names = ["arm64e", "macos11", "o", "onone", "osize"].map { "jumps-\($0)" }
    private static let kinds = ["jumpTable", "asyncFunctionPointer"]

    private static func read(_ name: String) throws -> (bytes: [UInt8], document: SwiftStaticData) {
        let bytes = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
        return (bytes, try SwiftStaticDataReader().read(bytes))
    }

    func testTablesAndPointersEndWhereStated() throws {
        for name in Self.names {
            let document = try Self.read(name).document
            for record in document.records where record.kind.map(Self.kinds.contains) == true {
                let at = "\(name) 0x\(String(record.address, radix: 16))"
                let references = document.references.filter { $0.record == record.address }
                XCTAssertFalse(record.provenBy.isEmpty, at)
                if record.kind == "jumpTable" {
                    let count = try XCTUnwrap(record.count), stride = try XCTUnwrap(record.stride)
                    XCTAssertEqual(record.end, record.address + UInt64(count) * stride, at)
                    XCTAssertEqual(references.count, count, at)
                    XCTAssertTrue(references.allSatisfy { $0.role == "case" && $0.form == "scaled" }, at)
                } else {
                    XCTAssertEqual(record.end, record.address + 8, at)
                    XCTAssertEqual(references.map(\.role), ["function"], at)
                    XCTAssertEqual(try XCTUnwrap(record.contextSize) % 16, 0, at)
                }
            }
        }
    }

    /// The rows of the new kinds, those of their two reasons and their references, as the document writes them.
    private static func rows(_ data: Data) throws -> [NSDictionary] {
        let document = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let records = try XCTUnwrap(document["records"] as? [[String: Any]]).filter {
            kinds.contains($0["kind"] as? String ?? "")
                || ["tableExtent", "tableUse"].contains($0["reason"] as? String ?? "")
        }
        let addresses = Set(records.compactMap { $0["address"] as? String })
        let references = try XCTUnwrap(document["references"] as? [[String: Any]])
            .filter { addresses.contains($0["record"] as? String ?? "") }
        return (records + references).map { $0 as NSDictionary }
    }

    func testImagesGiveTheCommittedRows() throws {
        var compared = 0
        for name in Self.names {
            let url = Self.folder.appendingPathComponent("expected/\(name).json")
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            compared += 1
            let found = try Self.rows(Self.read(name).document.canonicalData())
            let expected = try Self.rows(Data(contentsOf: url))
            XCTAssertFalse(expected.isEmpty, name)
            XCTAssertEqual(found, expected, name)
        }
        try XCTSkipIf(compared == 0, "There are no expected documents for these images yet.")
    }
}
