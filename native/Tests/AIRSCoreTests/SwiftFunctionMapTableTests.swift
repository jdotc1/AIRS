import Foundation
import XCTest
@testable import AIRSCore

/// The native function map reader against the committed tables of `fixtures/swift-function-map`. The reference
/// reader reproduces the same tables in the Python tests, which also check the hand-made values and the
/// compiler's truth, so a result here is either the same document byte for byte or the same refusal code.
final class SwiftFunctionMapTableTests: XCTestCase {
    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }
    private struct Manifest: Decodable {
        struct Image: Decodable { let name: String }
        let images: [Image]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-function-map")

    /// An image of this folder, or `metadata/NAME` for one of the metadata fixtures.
    private static func image(_ name: String) throws -> [UInt8] {
        if name.hasPrefix("metadata/") {
            return try SwiftMetadataFixtures.image(String(name.dropFirst("metadata/".count)))
        }
        return Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftFunctionMapReader().read(bytes).canonicalData()
    }

    private func digests() throws -> Digests {
        try SwiftTables.decoded(Digests.self, Self.folder.appendingPathComponent("digests.json"))
    }

    func testImagesGiveTheCommittedDocuments() throws {
        let compiled = try SwiftTables.decoded(Manifest.self, Self.folder.appendingPathComponent("manifest.json"))
        XCTAssertEqual(compiled.images.count, 9)
        for name in compiled.images.map(\.name) {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try Self.document(Self.image(name)) == expected, name)
        }
        let outcomes = try digests().images
        XCTAssertEqual(outcomes.count, 41)
        try SwiftTables.check(images: outcomes, image: Self.image, Self.document)
    }

    func testCases() throws {
        let outcomes = try digests().cases
        XCTAssertEqual(outcomes.count, 386)
        try SwiftTables.check(cases: Self.folder.appendingPathComponent("cases.json"), outcomes: outcomes,
                              image: Self.image, Self.document)
    }

    func testChangedCopies() throws {
        let rows = try digests().changed
        XCTAssertEqual(rows.count, 520)
        try SwiftTables.check(changed: rows, image: Self.image, Self.document)
    }

    func testBothDocumentsOfOnePass() throws {
        for name in try digests().images.keys.sorted() {
            let bytes = try Self.image(name)
            let both = try SwiftFunctionMapReader().readWithMetadata(bytes)
            XCTAssertTrue(try both.metadata.canonicalData() == SwiftMetadataReader().read(bytes).canonicalData(), name)
        }
    }
}
