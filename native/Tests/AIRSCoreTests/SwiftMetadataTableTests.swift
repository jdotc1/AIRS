import Foundation
import XCTest
@testable import AIRSCore

/// The native reader against the committed tables. The reference reader reproduces the same tables in the
/// Python tests, which also check the hand-made values and the compiler's truth, so a result here is either
/// the same document byte for byte or the same refusal code.
final class SwiftMetadataTableTests: XCTestCase {
    private struct Digests: Decodable {
        let images: [String: String]
        let imageCases: [String: String]
        let recordCases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
        enum CodingKeys: String, CodingKey {
            case images, imageCases = "cases-image", recordCases = "cases-records", changed
        }
    }

    private func decoded<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
        try SwiftTables.decoded(type, SwiftMetadataFixtures.folder.appendingPathComponent(name))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftMetadataReader().read(bytes).canonicalData()
    }

    func testImagesGiveTheCommittedDocuments() throws {
        let digests = try decoded(Digests.self, "digests.json")
        for name in SwiftMetadataFixtures.names {
            let expected = try Data(contentsOf: SwiftMetadataFixtures.folder.appendingPathComponent("expected/\(name).json"))
            let document = try SwiftMetadataReader().read(SwiftMetadataFixtures.image(name))
            XCTAssertTrue(document.canonicalData() == expected, name)
        }
        XCTAssertEqual(digests.images.count, 28)
        try SwiftTables.check(images: digests.images, image: SwiftMetadataFixtures.image, Self.document)
    }

    func testCases() throws {
        let digests = try decoded(Digests.self, "digests.json")
        for (table, outcomes) in [("cases-image", digests.imageCases), ("cases-records", digests.recordCases)] {
            try SwiftTables.check(cases: SwiftMetadataFixtures.folder.appendingPathComponent("\(table).json"),
                                  outcomes: outcomes, image: SwiftMetadataFixtures.image, Self.document)
        }
    }

    func testChangedCopies() throws {
        let rows = try decoded(Digests.self, "digests.json").changed
        XCTAssertEqual(rows.count, 1000)
        try SwiftTables.check(changed: rows, image: SwiftMetadataFixtures.image, Self.document)
    }

    func testAssociatedNameLimitKeepsOtherChanges() throws {
        let table = try decoded(SwiftTables.CaseTable.self, "cases-records.json")
        func metadata(_ name: String) throws -> SwiftMetadataDocument {
            let entry = try XCTUnwrap(table.cases.first { $0.name == name })
            let image = try SwiftMetadataFixtures.image(entry.image)
            return try SwiftMetadataReader().read(SwiftTables.changed(image, entry.edits ?? []))
        }
        let before = try metadata("associated-limit-before")
        let after = try metadata("associated-limit-after")
        XCTAssertTrue(before.isComplete)
        XCTAssertFalse(after.isComplete)
        XCTAssertEqual(after.sections.reduce(0) { $0 + $1.read }, 14)
        XCTAssertTrue(after.sections.allSatisfy { $0.read == $0.records && $0.declined.isEmpty })
        XCTAssertEqual(after.typeReferences.declined, ["textLimit": 1])
        XCTAssertEqual(after.typeReferences.read, 19)
        let result = try SwiftMetadataComparison(before: before.canonicalData(), after: after.canonicalData())
        XCTAssertFalse(result.isComplete)
        XCTAssertTrue(result.hasDifferences)
        XCTAssertEqual(result.totals.associatedType.unchanged, 1)
        XCTAssertEqual(result.totals.associatedType.notCompared, 1)
        XCTAssertEqual(result.totals.associatedType.changed, 1)
        XCTAssertEqual(result.rows.count, 2)
        let gap = try XCTUnwrap(result.rows.first { $0.disposition == .notCompared })
        XCTAssertEqual(gap.key, ["Demo.Point", "Demo.Shape", "Element"])
        XCTAssertEqual(gap.gaps.first?.facet, "type")
        XCTAssertEqual(gap.gaps.first?.after, "textLimit")
        let change = try XCTUnwrap(result.rows.first { $0.disposition == .changed })
        XCTAssertEqual(change.key, ["Demo.Point", "Demo.Shape", "x"])
        XCTAssertEqual(change.changes.first?.before, .string("Swift.Int"))
        XCTAssertEqual(change.changes.first?.after, .string("Swift.String"))
    }

    /// A value is dropped with the name it was made for, so a reader holds few of them at any size of image.
    func testFewValuesAreHeld() throws {
        func held(_ bytes: [UInt8]) throws -> Int {
            var reading = SMReading(try SMImage(bytes))
            _ = try reading.document()
            return reading.resolver.graph.held
        }
        for name in SwiftMetadataFixtures.names + ["names"] {
            XCTAssertLessThan(try held(SwiftMetadataFixtures.image(name)), 256, name)
        }
        // An extension whose extended type is 65,536 operators, each of which makes a value.
        var (bytes, name) = try longName()
        bytes.replaceSubrange(name, with: repeatElement(UInt8(ascii: "y"), count: name.count))
        XCTAssertLessThan(try held(bytes), 256)
    }

    /// The image of the case `extension-of-long-name`, and the file range of that name.
    private func longName() throws -> ([UInt8], Range<Int>) {
        let table = try decoded(SwiftTables.CaseTable.self, "cases-image.json").cases
        let entry = try XCTUnwrap(table.first { $0.name == "extension-of-long-name" })
        let bytes = SwiftTables.changed(try SwiftMetadataFixtures.image(entry.image), entry.edits ?? [])
        let letter = UInt8(ascii: "a")
        let start = try XCTUnwrap(bytes.firstRange(of: [UInt8](repeating: letter, count: 100))).lowerBound
        let end = try XCTUnwrap(bytes[start...].firstIndex { $0 != letter })
        // The name starts at the second letter: 65,536 bytes.
        XCTAssertEqual(end - start, 65_537)
        return (bytes, start + 1..<end)
    }

    /// The long name made of `count` references to one Objective-C protocol whose own name is `text`.
    /// Gives the file offset of that protocol too.
    private func protocolReferences(_ count: Int, _ text: String) throws -> ([UInt8], Int) {
        var (bytes, name) = try longName()
        func put(_ at: Int, _ value: [UInt8]) { bytes.replaceSubrange(at..<at + value.count, with: value) }
        func relative(_ from: Int, _ to: Int) -> [UInt8] {
            withUnsafeBytes(of: Int32(to - from).littleEndian, Array.init)
        }
        let target = (name.lowerBound + 5 * count + 4) & ~3
        for at in stride(from: name.lowerBound, to: name.lowerBound + 5 * count, by: 5) {
            put(at, [0x0c] + relative(at + 1, target))
        }
        put(name.lowerBound + 5 * count, [0])
        put(target, [0, 0, 0, 0] + relative(target + 4, target + 8))
        put(target + 8, Array(text.utf8) + [0])
        XCTAssertLessThan(target + 9 + text.utf8.count, name.upperBound)
        return (bytes, target)
    }

    func testPartsOfValuesCount() throws {
        var graph = SMGraph()
        let word = graph.word("A")
        let tuple = graph.add(.tuple(Array(repeating: (label: nil, type: word, variadic: false), count: 1_000)))
        XCTAssertEqual(graph.held, 1_002)
        _ = graph.add(.metatype(tuple))
        XCTAssertEqual(graph.compact(from: 1, keeping: tuple), tuple)
        XCTAssertEqual(graph.held, 1_002)
        XCTAssertEqual(graph.compact(from: 0, keeping: word), word)
        XCTAssertEqual(graph.held, 1)
        graph.truncate(to: 0)
        XCTAssertEqual(graph.held, 0)
    }

    /// A name can hold thousands of references, so nothing that one of them needed may stay behind.
    func testReferencesLeaveOnlyTheirResult() throws {
        for (text, kept) in [("Si_S2047it", 0), ("S2047H_p", 0), ("4Main4NameP_p", 3)] {
            let (bytes, target) = try protocolReferences(1, text)
            let image = try SMImage(bytes)
            let segment = try XCTUnwrap(image.segments.first {
                $0.fileOffset <= target && target < $0.fileOffset + Int($0.fileSize)
            })
            var resolver = SMResolver(image: image)
            let address = segment.address + UInt64(target - segment.fileOffset)
            if kept == 0 {
                XCTAssertThrowsError(try resolver.objcProtocol(address), text)
            } else {
                let node = try resolver.objcProtocol(address)
                XCTAssertEqual(try resolver.graph.text(node, &resolver.work), "Main.Name")
            }
            XCTAssertLessThanOrEqual(resolver.graph.held, kept, text)
        }
    }

    func testHostileNamesAreRefused() throws {
        // More items than a readable name can have, from few bytes.
        var (bytes, name) = try longName()
        let items = Array(String(repeating: "S2047i", count: 520).utf8) + [0]
        bytes.replaceSubrange(name.lowerBound..<name.lowerBound + items.count, with: items)
        // Many references whose names are long.
        let long = "s10000" + String(repeating: "a", count: 10_000) + "V" + String(repeating: "AAV", count: 25) + "1P_p"
        for image in [bytes, try protocolReferences(8_000, long).0] {
            XCTAssertThrowsError(try SwiftMetadataReader().read(image)) {
                XCTAssertEqual($0 as? SwiftMetadataRefusal, SwiftMetadataRefusal(code: "workLimit"))
            }
        }
    }

    /// Symbol, string and indirect symbol tables can hold anything without changing a value.
    func testSymbolsAreNotRead() throws {
        for name in SwiftMetadataFixtures.names {
            var bytes = try SwiftMetadataFixtures.image(name)
            let before = try SwiftMetadataReader().read(bytes)
            func word(_ at: Int) -> Int { (0..<4).reduce(0) { $0 | Int(bytes[at + $1]) << (8 * $1) } }
            func fill(_ start: Int, _ count: Int, _ value: UInt8) {
                for at in start..<start + count { bytes[at] = value }
            }
            var at = 32, symbols = 0
            for _ in 0..<word(16) {
                if word(at) == 2 {
                    symbols += word(at + 12)
                    fill(word(at + 8), 16 * word(at + 12), 0xa5)
                    fill(word(at + 16), word(at + 20), 0x5a)
                }
                if word(at) == 0xb { fill(word(at + 56), 4 * word(at + 60), 0x5a) }
                at += word(at + 4)
            }
            XCTAssertGreaterThan(symbols, 0, name)
            var after = try SwiftMetadataReader().read(bytes)
            XCTAssertNotEqual(after.image.sha256, before.image.sha256, name)
            after.image.sha256 = before.image.sha256
            XCTAssertEqual(after, before, name)
        }
    }
}
