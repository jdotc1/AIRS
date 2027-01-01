import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The walk of an instantiation function (§5.9) against the reference reader, whose results are in `twin.json`.
final class SwiftStaticDataInstantiatorTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-static-data-instantiator")

    private struct Twin: Decodable {
        struct Changed: Decodable {
            let name: String
            let offset: Int
            let digest: String

            init(from decoder: Decoder) throws {
                var values = try decoder.unkeyedContainer()
                name = try values.decode(String.self)
                offset = try values.decode(Int.self)
                digest = try values.decode(String.self)
            }
        }

        struct Walk: Decodable {
            let base, start: UInt64
            let words: [UInt32]
            let starts, getters, conformances: [UInt64]
            let conditions: [Int]
            let symbols: [String: String]
            let zero: Bool?
            let count, work: Int
            let reason: String?
            let rows: String
        }

        let images: [String: String]
        let changed: [Changed]
        let walks: [Walk]
    }

    private static func twin() throws -> Twin {
        try JSONDecoder().decode(Twin.self, from: Data(contentsOf: folder.appendingPathComponent("twin.json")))
    }

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    private static func digest(_ bytes: [UInt8]) throws -> String {
        SHA256.hash(data: try SwiftStaticDataReader().read(bytes).canonicalData())
            .map { String(format: "%02x", $0) }.joined()
    }

    func testImagesGiveTheBytesOfTheReference() throws {
        let twin = try Self.twin()
        XCTAssertFalse(twin.images.isEmpty)
        for (name, digest) in twin.images {
            XCTAssertEqual(try Self.digest(Self.image(name)), digest, name)
        }
    }

    func testImagesWithAWordReplacedGiveTheBytesOfTheReference() throws {
        let twin = try Self.twin()
        XCTAssertFalse(twin.changed.isEmpty)
        var images: [String: [UInt8]] = [:]
        var different = 0
        for change in twin.changed {
            var bytes = try images[change.name] ?? Self.image(change.name)
            images[change.name] = bytes
            for (place, byte) in [0x1f, 0x20, 0x03, 0xd5].enumerated() { bytes[change.offset + place] = UInt8(byte) }
            if try Self.digest(bytes) != change.digest {
                different += 1
                if different < 5 { XCTFail("\(change.name) at \(change.offset)") }
            }
        }
        XCTAssertEqual(different, 0)
    }

    /// The hand cases of the reference reader's tests: the same rows or reason, and the same work.
    func testEveryHandCaseIsWalkedAsTheReferenceWalksIt() throws {
        let twin = try Self.twin()
        XCTAssertFalse(twin.walks.isEmpty)
        for (number, walk) in twin.walks.enumerated() {
            let words = walk.words, base = walk.base, starts = walk.starts
            let end = base + UInt64(4 * words.count)
            var program = SDProgram(starts: starts, body: { index in
                let start = starts[index], next = index + 1 < starts.count ? starts[index + 1] : end
                let first = Int((start - base) / 4)
                return SDBody(start: start, count: Int((next - start) / 4), word: { words[first + $0] },
                              isData: { _ in false })
            }, stubs: [:])
            program.end = end
            for getter in walk.getters { program.stubNames[getter] = "swift_getWitnessTable" }
            for (slot, symbol) in walk.symbols { program.symbols[try XCTUnwrap(UInt64(slot))] = symbol }
            let conditions = Dictionary(uniqueKeysWithValues: zip(walk.conformances, walk.conditions))
            let facts = SDFillFacts(conformances: Set(walk.conformances), conditions: { conditions[$0] ?? 0 },
                                    cacheZero: { _ in walk.zero })
            var work = SMWork()
            let found = try SDAddressFlow.filled(program, start: walk.start, words: walk.count, facts, &work)
            var bytes: [UInt8] = []
            SMJSON.fields([("rows", .list(found.rows) { SDFact.fields($0).json })]).write(into: &bytes)
            bytes.append(10)
            XCTAssertEqual(found.reason, walk.reason, "case \(number)")
            XCTAssertEqual(String(decoding: bytes, as: UTF8.self), walk.rows, "case \(number)")
            XCTAssertEqual(work.total, walk.work, "case \(number)")
        }
    }
}
