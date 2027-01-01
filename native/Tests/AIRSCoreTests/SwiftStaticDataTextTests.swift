import Foundation
import XCTest
@testable import AIRSCore

/// The text of a string literal record, read at the address and for the size that the document proves.
final class SwiftStaticDataTextTests: XCTestCase {
    private static func slice(_ name: String) throws -> SwiftImageSlice {
        try SwiftMetadataFile.load(SwiftMetadataFixtures.folder.deletingLastPathComponent()
            .appendingPathComponent("swift-static-data/images/\(name).macho"), architecture: nil)
    }

    func testExactBytesDecodeStrictlyOrNotAtAll() throws {
        let slice = try Self.slice("strings-o")
        let document = try SwiftStaticDataReader().read(slice.bytes)
        let reader = try XCTUnwrap(SwiftStaticDataText(slice: slice))
        let literals = document.records.filter { $0.kind == "stringLiteral" && $0.state == "proven" }
        XCTAssertFalse(literals.isEmpty)
        for record in literals {
            let size = try XCTUnwrap(record.size)
            XCTAssertEqual(reader.text(of: record)?.utf8.count, Int(size), "\(record.address)")
        }

        let ascii = try XCTUnwrap(literals.first { $0.ascii && ($0.size ?? 0) > 3 })
        let text = try XCTUnwrap(reader.text(of: ascii))
        XCTAssertTrue(text.utf8.allSatisfy { $0 < 0x80 })
        XCTAssertEqual(reader.text(at: ascii.address, size: 2), String(text.prefix(2)))
        XCTAssertEqual(reader.text(at: ascii.address, size: 0), "")

        let wide = try XCTUnwrap(literals.first { !$0.ascii })
        let whole = try XCTUnwrap(reader.text(of: wide))
        XCTAssertTrue(whole.utf8.contains { $0 >= 0x80 })
        // A size that ends inside the first character of more than one byte.
        let first = try XCTUnwrap(Array(whole.utf8).firstIndex { $0 >= 0x80 })
        XCTAssertNil(reader.text(at: wide.address, size: UInt64(first + 1)))

        XCTAssertNil(reader.text(at: 0, size: 1))
        XCTAssertNil(reader.text(at: .max, size: 1))
        XCTAssertNil(reader.text(at: ascii.address, size: .max))
        XCTAssertNil(reader.text(of: try XCTUnwrap(document.records.first { $0.kind == "typeNameReference" })))
    }

    func testASectionWithoutFileBytesGivesNoText() throws {
        var found = false
        for name in ["strings-o", "closures-o", "arrays-o", "keypaths-o", "layouts-o"] {
            let slice = try Self.slice(name)
            let reader = try XCTUnwrap(SwiftStaticDataText(slice: slice))
            for section in try SMImage(slice.bytes).sections where section.flags & 0xff == 1 && section.size > 0 {
                XCTAssertNil(reader.text(at: section.address, size: 1), name)
                found = true
            }
        }
        XCTAssertTrue(found, "A fixture has a section of zeros that the file does not hold")
    }
}
