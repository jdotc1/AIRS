import CryptoKit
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
        let changed: [ChangedCopy]
        enum CodingKeys: String, CodingKey {
            case images, imageCases = "cases-image", recordCases = "cases-records", changed
        }
    }
    private struct ChangedCopy: Decodable {
        let image: String
        let edit: Edit
        let outcome: String
        init(from decoder: Decoder) throws {
            var row = try decoder.unkeyedContainer()
            image = try row.decode(String.self)
            edit = Edit(offset: try row.decode(Int.self), hex: try row.decode(String.self))
            outcome = try row.decode(String.self)
        }
    }
    private struct Edit: Decodable {
        let offset: Int
        let hex: String
        init(offset: Int, hex: String) { self.offset = offset; self.hex = hex }
        init(from decoder: Decoder) throws {
            var row = try decoder.unkeyedContainer()
            offset = try row.decode(Int.self)
            hex = try row.decode(String.self)
        }
    }
    private struct Case: Decodable {
        let name: String
        let image: String
        let rule: String
        let why: String
        let length: Int?
        let edits: [Edit]?
    }
    private struct CaseTable: Decodable { let cases: [Case] }
    private struct Job: Sendable {
        let label: String
        let bytes: @Sendable () -> [UInt8]
        let expected: String
    }

    private func decoded<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
        let data = try Data(contentsOf: SwiftMetadataFixtures.folder.appendingPathComponent(name))
        return try JSONDecoder().decode(type, from: data)
    }

    private static func outcome(_ bytes: [UInt8]) -> String {
        do {
            let document = try SwiftMetadataReader().read(bytes)
            return SHA256.hash(data: document.canonicalData()).map { String(format: "%02x", $0) }.joined()
        } catch let refusal as SwiftMetadataRefusal {
            return refusal.code
        } catch {
            return "error: \(error)"
        }
    }

    private static func changed(_ bytes: [UInt8], _ edits: [Edit], length: Int? = nil) -> [UInt8] {
        var copy = bytes
        if let length {
            copy = Array(copy.prefix(length))
            copy += [UInt8](repeating: 0, count: length - copy.count)
        }
        for edit in edits {
            var at = edit.offset
            var digits = edit.hex.utf8.makeIterator()
            while let high = digits.next(), let low = digits.next() {
                copy[at] = UInt8(String(decoding: [high, low], as: UTF8.self), radix: 16)!
                at += 1
            }
        }
        return copy
    }

    /// Dispatch worker threads have 512 KB of stack, which is also what the app's readers get.
    private func run(_ jobs: [Job]) {
        final class Misses: @unchecked Sendable {
            private let lock = NSLock()
            private var lines: [String] = []
            func add(_ line: String) { lock.withLock { lines.append(line) } }
            var sorted: [String] { lock.withLock { lines.sorted() } }
        }
        let misses = Misses()
        DispatchQueue.concurrentPerform(iterations: jobs.count) { index in
            let job = jobs[index], found = Self.outcome(job.bytes())
            if found != job.expected { misses.add("\(job.label): \(found), expected \(job.expected)") }
        }
        XCTAssertEqual(misses.sorted, [])
    }

    func testImagesGiveTheCommittedDocuments() throws {
        let digests = try decoded(Digests.self, "digests.json")
        for name in SwiftMetadataFixtures.names {
            let expected = try Data(contentsOf: SwiftMetadataFixtures.folder.appendingPathComponent("expected/\(name).json"))
            let document = try SwiftMetadataReader().read(SwiftMetadataFixtures.image(name))
            XCTAssertTrue(document.canonicalData() == expected, name)
        }
        XCTAssertEqual(digests.images.count, 28)
        run(try digests.images.map { name, expected in
            let bytes = try SwiftMetadataFixtures.image(name)
            return Job(label: name, bytes: { bytes }, expected: expected)
        })
    }

    func testCases() throws {
        let digests = try decoded(Digests.self, "digests.json")
        for (table, outcomes) in [("cases-image", digests.imageCases), ("cases-records", digests.recordCases)] {
            let cases = try decoded(CaseTable.self, "\(table).json").cases
            XCTAssertEqual(cases.count, outcomes.count)
            var images: [String: [UInt8]] = [:]
            var jobs: [Job] = []
            for entry in cases {
                let base = try images[entry.image] ?? SwiftMetadataFixtures.image(entry.image)
                images[entry.image] = base
                jobs.append(Job(label: "\(table) \(entry.name) (\(entry.rule) \(entry.why))",
                                bytes: { Self.changed(base, entry.edits ?? [], length: entry.length) },
                                expected: try XCTUnwrap(outcomes[entry.name])))
            }
            run(jobs)
        }
    }

    func testChangedCopies() throws {
        let rows = try decoded(Digests.self, "digests.json").changed
        XCTAssertEqual(rows.count, 1000)
        var images: [String: [UInt8]] = [:]
        var jobs: [Job] = []
        for row in rows {
            let base = try images[row.image] ?? SwiftMetadataFixtures.image(row.image)
            images[row.image] = base
            jobs.append(Job(label: "\(row.image) \(row.edit.offset) \(row.edit.hex)",
                            bytes: { Self.changed(base, [row.edit]) }, expected: row.outcome))
        }
        run(jobs)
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
        let table = try decoded(CaseTable.self, "cases-image.json").cases
        let entry = try XCTUnwrap(table.first { $0.name == "extension-of-long-name" })
        let bytes = Self.changed(try SwiftMetadataFixtures.image(entry.image), entry.edits ?? [])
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
