import CryptoKit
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

extension SwiftDispatchSlotsImportedTests {
    func testResilientWitnessesThatAreData() throws {
        for name in ["o", "onone", "o-arm64e", "onone-arm64e", "local"] {
            let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
                .appendingPathComponent("swift-dispatch-slots-imported")
            let bytes = Array(try Data(contentsOf: folder.appendingPathComponent("images/resilient-\(name).macho")))
            let expected = try Data(contentsOf: folder.appendingPathComponent("expected/resilient-\(name).json"))
            XCTAssertTrue(try SwiftDispatchSlotsReader().read(bytes).canonicalData() == expected, name)
        }
    }
}

extension SwiftDispatchSlotsImportedTests {
    private struct ChangedPair: Decodable {
        let name: String
        let image: String
        let edits: [SwiftTables.Edit]
        let sha256: String
    }

    private struct Bounded: Decodable {
        let image: String
        let limit: String
        let value: Int
        let sha256: String
    }

    func testBoundsOfWhatVersion4Adds() throws {
        let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
            .appendingPathComponent("swift-dispatch-slots-imported")
        let cases = try JSONDecoder().decode(
            [Bounded].self, from: Data(contentsOf: folder.appendingPathComponent("limit-cases.json")))
        XCTAssertFalse(cases.isEmpty)
        for entry in cases {
            var reader = SwiftDispatchSlotsReader()
            switch entry.limit {
            case "wordLimit": reader.wordLimit = entry.value
            case "nameTextLimit": reader.nameTextLimit = entry.value
            default: XCTFail(entry.limit)
            }
            let bytes = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(entry.image).macho")))
            let found = try reader.read(bytes).canonicalData()
            XCTAssertEqual(SHA256.hash(data: found).map { String(format: "%02x", $0) }.joined(), entry.sha256,
                           entry.limit)
        }
    }

    /// Pairs that F lists with a reason: the same bytes as the reference reader's.
    func testChangedPairs() throws {
        let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
            .appendingPathComponent("swift-dispatch-slots-imported")
        let cases = try JSONDecoder().decode(
            [ChangedPair].self, from: Data(contentsOf: folder.appendingPathComponent("resilient-cases.json")))
        XCTAssertFalse(cases.isEmpty)
        for entry in cases {
            let bytes = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(entry.image).macho")))
            let found = try SwiftDispatchSlotsReader().read(SwiftTables.changed(bytes, entry.edits)).canonicalData()
            XCTAssertEqual(SHA256.hash(data: found).map { String(format: "%02x", $0) }.joined(), entry.sha256, entry.name)
        }
    }
}
