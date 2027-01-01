import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The typed read access to view tree rows against the document's own bytes, which it does not change.
final class SwiftViewTreesReadingTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-view-trees/images")

    private static func read(_ url: URL) throws -> SwiftViewTrees {
        try SwiftViewTreesReader().read(Array(try Data(contentsOf: url)))
    }

    /// The digests are those of the Python reader, which writes the same document byte for byte.
    func testCanonicalBytesAreUnchanged() throws {
        for (name, digest) in [("stored-o", "1043602a5441b320fb294ff3c84b7af1adbe073c85e195c1515f9aa9dcca1e43"),
                               ("views-o", "48ff7b22760b5dc4b874621d8391afb6b90258cd20076d3504e039efaf5bd638")] {
            let data = try Self.read(Self.folder.appendingPathComponent(name + ".macho")).canonicalData()
            XCTAssertEqual(SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined(), digest, name)
        }
    }

    func testTypedValuesAreWhatTheDocumentWrites() throws {
        var seen = Set<String>()
        for url in try FileManager.default.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)
            where url.pathExtension == "macho" {
            let document = try Self.read(url)
            let json = try XCTUnwrap(JSONSerialization.jsonObject(with: document.canonicalData()) as? [String: Any])
            XCTAssertEqual(json["counts"] as? [String: Int], document.counts, url.lastPathComponent)
            let rows = try XCTUnwrap(json["rows"] as? [[String: Any]])
            XCTAssertEqual(rows.count, document.rows.count)
            for (written, row) in zip(rows, document.rows) {
                let source = written["source"] as? [String: Any]
                XCTAssertEqual(row.actionSource?.field, source?["field"] as? String)
                XCTAssertEqual(row.actionSource?.type, source?["type"] as? String)
                XCTAssertEqual(row.unknownSourceReason, written["sourceUnknown"] as? String)
                switch row.slotFlow {
                case .slot(let element, _, let elementType, _, let path, let conditional)?:
                    let slot = try XCTUnwrap(written["slot"] as? [String: Any])
                    XCTAssertEqual(element, slot["element"] as? Int)
                    XCTAssertEqual(elementType, slot["elementType"] as? String)
                    XCTAssertEqual(path, slot["path"] as? [String])
                    XCTAssertEqual(conditional, slot["conditional"] as? Bool ?? false)
                    seen.insert("slot")
                case .result?:
                    XCTAssertNotNil(written["result"])
                    seen.insert("result")
                case .unknown(let reason)?:
                    XCTAssertEqual(reason, written["slotUnknown"] as? String)
                    seen.insert("slotUnknown")
                case nil:
                    XCTAssertTrue(["slot", "result", "slotUnknown"].allSatisfy { written[$0] == nil })
                }
                if case .types(let captures)? = row.captures {
                    let values = try XCTUnwrap(written["captures"] as? [[String: Any]])
                    for (capture, value) in zip(captures, values) {
                        let stored = try XCTUnwrap(value["value"] as? [String: Any])
                        XCTAssertEqual(capture.stored.kind, stored["kind"] as? String)
                        XCTAssertEqual(capture.stored.text, stored["text"] as? String)
                        XCTAssertEqual(capture.stored.reason, stored["reason"] as? String)
                        seen.insert("capture")
                    }
                }
                if row.actionSource != nil { seen.insert("source") }
            }
        }
        XCTAssertEqual(seen, ["slot", "result", "slotUnknown", "capture", "source"])
    }
}
