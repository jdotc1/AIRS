import Foundation
import XCTest
@testable import AIRSCore

/// The native reader's runtime names of classes against `fixtures/swift-class-names` (contract §3.5).
final class SwiftClassNameTests: XCTestCase {
    private struct Case: Decodable {
        let name: String
        let image: String
        let edits: [SwiftTables.Edit]
        let type: String
        let keys: [String: String]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-class-names")

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    func testImagesGiveTheCommittedDocuments() throws {
        for name in ["names-arm64e", "names-o", "names-o-macos11", "names-onone"] {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try SwiftDispatchSlotsReader().read(Self.image(name)).canonicalData() == expected, name)
        }
    }

    func testChangedCopies() throws {
        let cases = try JSONDecoder().decode(
            [Case].self, from: Data(contentsOf: Self.folder.appendingPathComponent("cases.json")))
        XCTAssertFalse(cases.isEmpty)
        for entry in cases {
            let document = try SwiftDispatchSlotsReader().read(
                SwiftTables.changed(Self.image(entry.image), entry.edits))
            let row = try XCTUnwrap(document.types.first { "0x" + String($0.address, radix: 16) == entry.type })
            let stated = [("runtimeName", row.runtimeName), ("runtimeNameReason", row.runtimeNameReason),
                          ("runtimeNameDetailReason", row.runtimeNameDetailReason),
                          ("privateDiscriminator", row.privateDiscriminator),
                          ("enclosingPrivateDiscriminator", row.enclosingPrivateDiscriminator),
                          ("enclosing", row.enclosing)]
            XCTAssertEqual(Dictionary(uniqueKeysWithValues: stated.compactMap { key, value in value.map { (key, $0) } }),
                           entry.keys, entry.name)
        }
    }

    func testGrammarRefuses() throws {
        let good = "_TtCF5Names5plainFSiPs9AnyObject_L_10InFunction"
        var parser = SSRuntimeName(good)
        try parser.parse()
        XCTAssertEqual(parser.enclosing, "F5Names5plainFSiPs9AnyObject_")
        XCTAssertEqual(parser.path, ["Names", "InFunction"])
        let deep = "_TtCF5Names1f" + String(repeating: "M", count: 80) + "SiL_1A"
        for name in [String(good.dropLast()), good + "x", "_TtC5Names03abc", "_TtC9999999Names1A", "_TtC5Names1\u{e9}",
                     deep] {
            var refused = SSRuntimeName(name)
            XCTAssertThrowsError(try refused.parse(), name)
        }
        var bound = SSRuntimeName("_TtGC5Names3BoxSi_")
        try bound.parse()
        XCTAssertEqual(bound.path, ["Names", "Box"])
    }
}
