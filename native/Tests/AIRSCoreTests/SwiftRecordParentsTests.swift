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
                     "forms-accessor"] {
            let image = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
            let expected = try Data(contentsOf: folder.appendingPathComponent("expected/\(name).json"))
            let document = try SwiftMetadataReader().read(image)
            XCTAssertEqual(String(decoding: document.canonicalData(), as: UTF8.self),
                           String(decoding: expected, as: UTF8.self), name)
            XCTAssertEqual(try SwiftMetadataDocument.decode(expected), document, name)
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
