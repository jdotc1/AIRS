import Foundation
import XCTest
@testable import AIRSCore

/// The records of `swift-static-data-v3` on the fixture images, without expected documents.
final class SwiftStaticDataV2Tests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data/images")

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("\(name).macho")))
    }

    func testKeyPathPatternsAndAccounting() throws {
        for name in ["keypaths-library", "keypaths-o", "keypaths-onone", "keypaths-osize"] {
            let bytes = try Self.image(name)
            let document = try SwiftStaticDataReader().read(bytes)
            XCTAssertEqual(document.counts.proven["keyPathPattern"], 35, name)
            let proven = document.records.filter { $0.state == "proven" }
            XCTAssertEqual(proven.count, document.counts.proven.values.reduce(0, +), name)
            XCTAssertEqual(document.records.count - proven.count, document.counts.unknown.values.reduce(0, +), name)
            XCTAssertEqual(document.references.count, document.counts.references, name)
            // Every component ends where the next one or its type name begins, inside its pattern.
            for record in proven where record.kind == "keyPathPattern" {
                let end = try XCTUnwrap(record.end)
                XCTAssertEqual(record.components.map(\.offset), record.components.map(\.offset).sorted(), name)
                XCTAssertTrue(record.components.allSatisfy { record.address + $0.offset + 4 <= end }, name)
            }
            // Proven records and unclaimed ranges cover every data place exactly once.
            var spans = proven.map { ($0.address, $0.end ?? 0) } + document.unclaimed.map { ($0.address, $0.end) }
            spans.sort { $0.0 < $1.0 }
            var work = SMWork()
            var next = 0
            for place in try SDPlaces(SMImage(bytes), &work).all.sorted(by: { $0.address < $1.address }) {
                var at = place.address
                while at < place.end, next < spans.count, spans[next].0 == at, spans[next].1 > at {
                    at = spans[next].1
                    next += 1
                }
                XCTAssertEqual(at, place.end, "\(name) \(place.name)")
            }
            XCTAssertEqual(next, spans.count, name)
        }
    }

    func testBoxesHaveAnAddressPointAndADestructor() throws {
        for name in ["closures-arm64e", "closures-o", "closures-onone", "closures-osize"] {
            let document = try SwiftStaticDataReader().read(Self.image(name))
            let boxes = document.records.filter { $0.kind == "boxMetadata" }
            XCTAssertFalse(boxes.isEmpty, name)
            for box in boxes {
                XCTAssertEqual(box.addressPoint, box.address + 16, name)
                XCTAssertFalse(box.provenBy.isEmpty, name)
                XCTAssertTrue(document.references.contains { $0.record == box.address && $0.role == "destructor" }, name)
            }
        }
    }
}
