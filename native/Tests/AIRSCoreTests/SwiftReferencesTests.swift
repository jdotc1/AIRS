import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native reference reader against the digests of `fixtures/swift-references`, which the Python reader gives.
final class SwiftReferencesTests: XCTestCase {
    private static let fixtures = SwiftMetadataFixtures.folder.deletingLastPathComponent()
    private static let folder = fixtures.appendingPathComponent("swift-references")

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: fixtures.appendingPathComponent(name)))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftReferencesReader().read(bytes).canonicalData()
    }

    func testImagesGiveTheCommittedDocuments() throws {
        let digests = try SwiftTables.decoded([String: String].self, Self.folder.appendingPathComponent("digests.json"))
        XCTAssertFalse(digests.isEmpty)
        try SwiftTables.check(images: digests, image: Self.image, Self.document)
    }

    private struct Changes: Decodable {
        /// An image, the fewest items under which it is read, and the fewest bytes of strings.
        struct Limit: Decodable { let image: String; let items: Int; let strings: Int }
        /// An image with the bytes at `at` changed if stated, roots to give, a limit of items if one is set, and the
        /// digest or the refusal.
        struct Roots: Decodable {
            struct Root: Decodable { let address: UInt64; let kind: String }
            let image: String
            let roots: [Root]
            let at: Int?
            let bytes: String?
            let items: Int?
            let source: String?
            let outcome: String
        }
        let roots: [Roots]
        let changed: [SwiftTables.ChangedCopy]
        let limits: [Limit]
    }

    private func changes() throws -> Changes {
        // What the Python reader gives for changed copies, given roots and low limits.
        try SwiftTables.decoded(Changes.self, URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("Fixtures/swift-references-outcomes.json"))
    }

    func testChangedCopiesGiveTheOutcomesOfThePythonReader() throws {
        let rows = try changes().changed
        XCTAssertFalse(rows.isEmpty)
        try SwiftTables.check(changed: rows, image: Self.image, Self.document)
    }

    func testGivenRootsGiveTheOutcomesOfThePythonReader() throws {
        let rows = try changes().roots
        XCTAssertFalse(rows.isEmpty)
        for (index, row) in rows.enumerated() {
            var limits = SRLimits()
            if let items = row.items { limits.items = items }
            let roots = row.roots.map { SwiftReferencesRoot(address: $0.address, kind: $0.kind) }
            var bytes = try Self.image(row.image)
            if let at = row.at, let change = row.bytes {
                let digits = Array(change)
                for index in 0..<(digits.count / 2) {
                    bytes[at + index] = try XCTUnwrap(UInt8(String(digits[(2 * index)..<(2 * index + 2)]), radix: 16))
                }
            }
            let outcome: String
            do {
                let data = try SwiftReferencesReader(limits: limits).read(bytes, roots: roots, rootsSource: row.source)
                    .canonicalData()
                outcome = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
            } catch let refusal as SwiftMetadataRefusal {
                outcome = refusal.code
            }
            XCTAssertEqual(outcome, row.outcome, "\(index) \(row.image)")
        }
    }

    func testLimitsRefuseAtTheSameItem() throws {
        for limit in try changes().limits {
            let bytes = try Self.image(limit.image)
            var exact = SRLimits()
            exact.items = limit.items
            exact.strings = limit.strings
            XCTAssertNoThrow(try SwiftReferencesReader(limits: exact).read(bytes), limit.image)
            for below in [(limit.items - 1, limit.strings), (limit.items, limit.strings - 1)] {
                var less = SRLimits()
                (less.items, less.strings) = below
                XCTAssertThrowsError(try SwiftReferencesReader(limits: less).read(bytes), limit.image) {
                    XCTAssertEqual(($0 as? SwiftMetadataRefusal)?.code, "documentLimit")
                }
            }
        }
    }

    /// §1: a chain in which each settled clash uncovers the next: eight readings are made and no more.
    func testClashesAreSettledInAtMostEightReadings() throws {
        let bytes = try Self.image("swift-references/images/relink-near.macho")
        func start() throws -> SRReading {
            let image = try SMImage(bytes)
            return try SRReading(image, SMReading(image, pointerVersion: 2).resolver.pointers, SRLimits())
        }
        let names = try start().walk([]).filter { $0.kind.name == "cString" }.map(\.address)
        func chain(_ length: Int) throws -> SRReading {
            XCTAssertGreaterThanOrEqual(names.count, length)
            let reading = try start()
            try reading.readSettled { reading in
                let settled = Set(reading.clashes.keys)  // what the readings before this one found
                for (number, address) in names.prefix(length).enumerated() {
                    if number > 0 && !settled.contains(names[number - 1]) { break }
                    try reading.reach(address, .importedName)
                    try reading.reach(address, .cString)
                }
            }
            return reading
        }
        let accepted = try chain(7)
        for address in names.prefix(7) {
            XCTAssertEqual(accepted.records[address]?.kind.name, "cString")
            XCTAssertEqual(accepted.records[address]?.reasons, ["twoKinds:cString,importedName"])
        }
        XCTAssertThrowsError(try chain(8)) { XCTAssertEqual(($0 as? SwiftMetadataRefusal)?.code, "documentLimit") }
    }

    /// §2.13: many classes at the head of one chain, and a loop. Each point is one step.
    func testEachPointOfASuperclassChainIsWalkedOnce() throws {
        var words: [SRAddress: SRSuperclasses.Word] = [:]
        for head in stride(from: SRAddress(0), to: 16_000, by: 16) { words[head] = .point(100_000, mapped: true) }
        for point in stride(from: SRAddress(100_000), to: 116_000, by: 16) { words[point] = .point(point + 16, mapped: true) }
        words[116_000] = .symbol("OBJC_CLASS_$_NSObject")
        for (point, next) in [(199_000, 200_016), (200_000, 200_016), (200_016, 200_032), (200_032, 200_000)] {
            words[SRAddress(point)] = .point(SRAddress(next), mapped: true)
        }
        var chains = SRSuperclasses()
        func isForeign(_ start: SRAddress) throws -> Bool { try chains.isForeign(start) { words[$0] ?? .nothing } }
        for head in stride(from: SRAddress(0), to: 16_000, by: 16) { XCTAssertTrue(try isForeign(head)) }
        XCTAssertFalse(try isForeign(199_000))
        XCTAssertFalse(try isForeign(200_000))
        XCTAssertEqual(chains.steps, 1000 + 1001 + 4)
    }

    /// The slot decoder of §3 agrees with M §4 on every slot that M resolves.
    func testSlotsAgreeWithTheMetadataPointers() throws {
        let digests = try SwiftTables.decoded([String: String].self, Self.folder.appendingPathComponent("digests.json"))
        var resolved = 0
        for name in digests.keys.sorted() {
            guard let image = try? SMImage(Self.image(name)) else { continue }
            var pointers = SMPointers(image, version: 2)
            var slots = try SRSlots(image, pointers)
            var work = SMWork()
            for slot in slots.fixed {
                guard let target = try? pointers.resolve(slot, &work) else { continue }
                let facts = slots.slot(SRAddress(slot))
                switch target {
                case .local(let address): XCTAssertEqual(facts?.address, SRAddress(address), name)
                case .symbol(let symbol): XCTAssertEqual(facts?.symbol, symbol, name)
                }
                resolved += 1
            }
        }
        XCTAssertGreaterThan(resolved, 0)
    }
}
