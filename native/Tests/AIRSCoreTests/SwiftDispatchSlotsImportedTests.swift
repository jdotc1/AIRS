import Foundation
import XCTest
@testable import AIRSCore

/// The words of witness table patterns whose protocol is in another image: the native reader against the
/// documents of `fixtures/swift-dispatch-slots-imported`, and the reasons of a count that is proven wrong.
final class SwiftDispatchSlotsImportedTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-dispatch-slots-imported")

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    func testImagesGiveTheCommittedDocuments() throws {
        for name in ["o", "onone", "o-arm64e", "onone-arm64e"] {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try SwiftDispatchSlotsReader().read(Self.image(name)).canonicalData() == expected, name)
        }
    }

    func testACountThatCanBeProvenWrong() throws {
        let bytes = try Self.image("o")
        let read = try SwiftDispatchSlotsReader().read(bytes)
        let tables = read.tables.filter { $0.kind == "protocolWitness" }
        XCTAssertEqual(tables.count, 2)
        let cases: [(Int, Int, String)] = [(1, 64, "outsideSection"), (0, 3, "tableOverlap"), (1, 0, "extent"),
                                           (1, 0xffff, "unmappedAddress")]
        for (position, words, reason) in cases {
            var changed = bytes
            let conformance = try XCTUnwrap(tables[position].conformance)
            // This image is at address 0, and its first segment starts the file.
            let at = Int(conformance) + 16 + 12 * Int(changed[Int(conformance) + 13])
            changed[at] = UInt8(words & 0xff)
            changed[at + 1] = UInt8(words >> 8)
            let found = try SwiftDispatchSlotsReader().read(changed).tables.first { $0.address == tables[position].address }
            XCTAssertEqual(found?.wordsReason, reason)
            XCTAssertEqual(found?.words.count, 0)
            XCTAssertEqual(found?.reason, "importedProtocol")
        }
    }
}
