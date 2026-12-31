import Foundation
import XCTest
@testable import AIRSCore

/// The existential type shapes of every `shapes-*` fixture image, without expected documents.
final class SwiftStaticDataTypeShapesTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data/images")

    func testShapesEndWhereStatedAndEveryDataByteIsCoveredOnce() throws {
        let files = try FileManager.default.contentsOfDirectory(atPath: Self.folder.path)
            .filter { $0.hasPrefix("shapes-") && $0.hasSuffix(".macho") }.sorted()
        XCTAssertFalse(files.isEmpty)
        for name in files {
            let bytes = Array(try Data(contentsOf: Self.folder.appendingPathComponent(name)))
            let document = try SwiftStaticDataReader().read(bytes)
            let proven = document.records.filter { $0.state == "proven" }
            let shapes = proven.filter { $0.kind == "existentialShape" || $0.kind == "nonUniqueExistentialShape" }
            XCTAssertFalse(shapes.isEmpty, name)
            for shape in shapes {
                let flags = try XCTUnwrap(shape.flags)
                let generalized = flags & 0x100 != 0
                XCTAssertEqual(shape.signatures.count, generalized ? 2 : 1, name)
                var size = (shape.kind == "existentialShape" ? 0 : 4) + 16
                if generalized { size += 8 }
                if flags & 0x200 != 0 { size += 4 }
                if flags & 0x800 == 0 { size += shape.signatures[0].parameters }
                if generalized && flags & 0x1000 == 0 { size += shape.signatures[1].parameters }
                size = (size + 3) / 4 * 4 + 12 * shape.signatures.reduce(0) { $0 + $1.requirements }
                XCTAssertEqual(shape.end, shape.address + UInt64(size), "\(name) 0x\(String(shape.address, radix: 16))")
                XCTAssertFalse(shape.provenBy.isEmpty, name)
            }
            // Proven records and unclaimed ranges cover every data place exactly once.
            var spans = proven.map { ($0.address, $0.end ?? 0) } + document.unclaimed.map { ($0.address, $0.end) }
            spans.sort { $0.0 < $1.0 }
            var next = 0
            var work = SMWork()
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
}
