import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native slot call reader against the documents and tables of `fixtures/swift-slot-calls`, and the
/// accounting of §9.6 on each of its images.
final class SwiftSlotCallsTests: XCTestCase {
    /// Two spellings of one character are two names (`tests/test_swift_slot_calls_tables.py` has the same case).
    func testAComposedAndADecomposedSymbolAreTwoSymbols() throws {
        let image = try SMImage(Self.image("callers-c-o"))
        let got = try XCTUnwrap(image.sections.first { $0.name == Array("__got".utf8) })
        let data = try XCTUnwrap(image.sections.first { $0.name == Array("__data".utf8) })
        let composed = "$s4Caf\u{e9}VN", decomposed = "$s4Cafe\u{301}VN"
        var work = SMWork()
        let found = try SCMetadataImports(image, [data.address: composed, got.address: decomposed], &work)
        XCTAssertEqual(found.fixed, [SMBytes(decomposed)])
        XCTAssertFalse(found.fixed.contains(SMBytes(composed)))
        // Neither do a prefix and a suffix join a combining character to the letter before it.
        XCTAssertTrue(SMBytes.begins("$s\u{301}", "$s"))
        XCTAssertEqual(SMBytes.ascii("\u{212a}"), "")
    }

    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-slot-calls")

    private static func exists(_ path: String) -> Bool {
        FileManager.default.fileExists(atPath: folder.appendingPathComponent(path).path)
    }

    private static func image(_ name: String) throws -> [UInt8] {
        if name.hasPrefix("metadata/") {
            return try SwiftMetadataFixtures.image(String(name.dropFirst("metadata/".count)))
        }
        return Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftSlotCallsReader().read(bytes).canonicalData()
    }

    private static func files(_ path: String, _ suffix: String) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: folder.appendingPathComponent(path).path)
            .filter { $0.hasSuffix(suffix) }.map { String($0.dropLast(suffix.count)) }.sorted()
    }

    func testImagesGiveTheCommittedDocuments() throws {
        try XCTSkipUnless(Self.exists("expected"), "There are no expected documents.")
        let names = try Self.files("expected", ".json")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try Self.document(Self.image(name)) == expected, name)
        }
        guard Self.exists("lines") else { return }
        for name in try Self.files("lines", ".jsonl") {
            let lines = try Data(contentsOf: Self.folder.appendingPathComponent("lines/\(name).jsonl"))
            XCTAssertTrue(try SwiftSlotCallsReader().read(Self.image(name)).lines() == lines, name)
        }
    }

    /// The slot calls read the flow without string literals. In the copy, the function at 0xdb8 forms the object
    /// word of a literal whose text would be the function at 0xfe4. The documents are those of the Python reader,
    /// by digest, without the versions of the two models of the slot calls.
    func testStringLiteralsAreNoUseForTheSlotCalls() throws {
        let original = Array(try Data(contentsOf: Self.folder.deletingLastPathComponent()
            .appendingPathComponent("swift-static-data/images/strings-o.macho")))
        let changed = SwiftTables.changed(original, [.init(offset: 3512, hex: "69100010290141b2c0035fd6")])
        for (bytes, digest) in [(original, "9078247d50ef2d36e5fdcfbe8639f6082dad53507a36b5e2d74b60aa425968d3"),
                                (changed, "597ea06087626f8c64e68cdf1dc1462f2e3b8717260af76e9a02579af47d6c67")] {
            let text = String(decoding: try Self.document(bytes), as: UTF8.self)
                .replacingOccurrences(of: "swift-slot-(calls|flow)-v[0-9]+", with: "swift-slot-$1", options: .regularExpression)
            XCTAssertEqual(SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined(), digest)
        }
        // The one site of the image does not depend on the uses, so they are looked at, too.
        for literals in [true, false] {
            var resolver = SMReading(try SMImage(changed)).resolver
            var reader = try SDCodeReader(&resolver)
            reader.literalUses = literals
            XCTAssertEqual(try reader.read(&resolver).uses.contains { $0.address == 0xfe4 }, literals)
        }
    }

    /// A generic class with one parameter and nothing behind it: the padding behind the parameter is part of its
    /// record, which no case states.
    func testRecordLengthEndsBehindThePaddingOfTheParameters() throws {
        let name = try XCTUnwrap(Self.files("images", ".macho").first)
        var bytes = try Self.image(name)
        let image = try SMImage(bytes)
        let section = try XCTUnwrap(image.sections.first { $0.name == Array("__text".utf8) && $0.size >= 68 })
        let start = (section.address + 3) & ~3
        let at = try image.offset(start, 64)
        bytes.replaceSubrange(at..<at + 64, with: repeatElement(0, count: 64))
        bytes[at] = 16 | 0x80  // a generic class
        bytes[at + 52] = 1  // the parameter count of the header at 52
        bytes[at + 60] = 0x80
        XCTAssertEqual(try SMImage(bytes).recordEnd(SCExtentRecord.type, start), start + 64)
    }

    func testEveryImageAccounts() throws {
        let names = try Self.files("images", ".macho")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let bytes = try Self.image(name)
            let document = try SwiftSlotCallsReader().read(bytes)
            XCTAssertEqual(document.counts.sites, document.calls.count, name)
            XCTAssertEqual(document.calls.count, document.counts.state.values.reduce(0, +), name)
            XCTAssertEqual(document.calls.filter { $0.reason != nil }.count,
                           document.counts.reason.values.reduce(0, +), name)
            XCTAssertEqual(document.counts.table.values.reduce(0, +), document.counts.state["proven"] ?? 0, name)
            XCTAssertEqual(document.counts.closed + document.counts.open, document.counts.state["proven"] ?? 0, name)
            XCTAssertEqual(document.calls.map(\.address), try Self.branches(bytes), name)
            XCTAssertEqual(document.lines().split(separator: 10).count, 1 + document.calls.count, name)
            var tally: [String: Int] = [:]
            for call in document.calls {
                tally[[call.state, call.table, call.basis, call.reason ?? call.openReason ?? call.closed.map { _ in "closed" }]
                    .compactMap { $0 }.joined(separator: " "), default: 0] += 1
            }
            print("rows \(name) outside=\(document.counts.outsideFunctions) "
                + tally.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "; "))
        }
    }

    /// The addresses of the indirect branch words of the functions, data left out.
    private static func branches(_ bytes: [UInt8]) throws -> [UInt64] {
        var resolver = SMReading(try SMImage(bytes)).resolver
        let program = try SDCodeReader(&resolver).program()
        var found: [UInt64] = []
        for index in program.starts.indices {
            let body = program.body(index)
            for (position, instruction) in body.instructions.enumerated()
            where !instruction.isData && SCSite.form(instruction.word) != nil {
                found.append(body.address(position))
            }
        }
        return found
    }

    func testDocumentsAndChangedCopiesGiveTheirDigests() throws {
        try XCTSkipUnless(Self.exists("digests.json"), "There are no digests.")
        let digests = try SwiftTables.decoded(Digests.self, Self.folder.appendingPathComponent("digests.json"))
        try SwiftTables.check(images: digests.images, image: Self.image, Self.document)
        if Self.exists("cases.json") {
            try SwiftTables.check(cases: Self.folder.appendingPathComponent("cases.json"), outcomes: digests.cases,
                                  image: Self.image, Self.document)
        }
        try SwiftTables.check(changed: digests.changed, image: Self.image, Self.document)
    }
}
