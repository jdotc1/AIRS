import Foundation
import XCTest
@testable import AIRSCore

/// The protocol conformance descriptors of every `conformances-*` fixture image, without expected documents.
final class SwiftStaticDataConformanceTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data/images")

    func testEveryConformanceIsProvenAndEveryDataByteIsCoveredOnce() throws {
        let names = ["arm64e", "library", "o", "onone", "osize"].map { "conformances-\($0).macho" }
        var read = 0
        for name in names {
            let url = Self.folder.appendingPathComponent(name)
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            read += 1
            let bytes = Array(try Data(contentsOf: url))
            let image = try SMImage(bytes)
            var reading = SMReading(image)
            let listed = try reading.document().conformances
            let document = try SwiftStaticDataReader().read(bytes)
            let proven = document.records.filter { $0.state == "proven" }
            let records = Dictionary(uniqueKeysWithValues: proven.map { ($0.address, $0) })
            XCTAssertFalse(listed.isEmpty, name)
            for conformance in listed {
                let at = "\(name) 0x\(String(conformance.address, radix: 16))"
                guard let record = records[conformance.address], record.kind == "conformanceDescriptor" else {
                    XCTFail("\(at) is not a proven conformance descriptor")
                    continue
                }
                let flags = conformance.flags
                var size = 16 + 12 * Int(flags >> 8 & 0xff) + 8 * Int(flags >> 24)
                if flags & 1 << 6 != 0 { size += 4 }
                if flags & 1 << 16 != 0 { size += 4 + 8 * (record.witnesses ?? 0) }
                if flags & 1 << 17 != 0 { size += 12 }
                if flags & 1 << 19 != 0 { size += 8 }
                XCTAssertEqual(record.end, record.address + UInt64(size), at)
                XCTAssertFalse(record.provenBy.isEmpty, at)
            }
            XCTAssertEqual(proven.filter { $0.kind == "conformanceDescriptor" }.count, listed.count, name)
            // Proven records and unclaimed ranges cover every data place exactly once.
            var spans = proven.map { ($0.address, $0.end ?? 0) } + document.unclaimed.map { ($0.address, $0.end) }
            spans.sort { $0.0 < $1.0 }
            var work = SMWork()
            var next = 0
            for place in try SDPlaces(image, &work).all.sorted(by: { $0.address < $1.address }) {
                var at = place.address
                while at < place.end, next < spans.count, spans[next].0 == at, spans[next].1 > at {
                    at = spans[next].1
                    next += 1
                }
                XCTAssertEqual(at, place.end, "\(name) \(place.name)")
            }
            XCTAssertEqual(next, spans.count, name)
        }
        XCTAssertGreaterThan(read, 0)
    }
}
