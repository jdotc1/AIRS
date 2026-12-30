import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// What the tests of the committed tables share: the rows of the tables, changed copies and outcomes.
enum SwiftTables {
    struct Edit: Decodable {
        let offset: Int
        let hex: String
        init(offset: Int, hex: String) { self.offset = offset; self.hex = hex }
        init(from decoder: Decoder) throws {
            var row = try decoder.unkeyedContainer()
            offset = try row.decode(Int.self)
            hex = try row.decode(String.self)
        }
    }
    struct ChangedCopy: Decodable {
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
    struct Case: Decodable {
        let name: String
        let image: String
        let rule: String
        let why: String
        let length: Int?
        let edits: [Edit]?
    }
    struct CaseTable: Decodable { let cases: [Case] }
    private struct Job: Sendable {
        let label: String
        let bytes: @Sendable () -> [UInt8]
        let expected: String
    }

    static func decoded<T: Decodable>(_ type: T.Type, _ url: URL) throws -> T {
        try JSONDecoder().decode(type, from: Data(contentsOf: url))
    }

    static func changed(_ bytes: [UInt8], _ edits: [Edit], length: Int? = nil) -> [UInt8] {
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

    /// The outcome of each whole image. `document` reads an image to the canonical bytes of its document.
    static func check(images: [String: String], image: (String) throws -> [UInt8],
                      _ document: @Sendable ([UInt8]) throws -> Data) throws {
        run(try images.map { name, expected in
            let bytes = try image(name)
            return Job(label: name, bytes: { bytes }, expected: expected)
        }, document)
    }

    /// The outcome of each case of a table, against the table's part of `digests.json`.
    static func check(cases table: URL, outcomes: [String: String], image: (String) throws -> [UInt8],
                      _ document: @Sendable ([UInt8]) throws -> Data) throws {
        let cases = try decoded(CaseTable.self, table).cases
        XCTAssertEqual(cases.count, outcomes.count)
        var images: [String: [UInt8]] = [:]
        var jobs: [Job] = []
        for entry in cases {
            let base = try images[entry.image] ?? image(entry.image)
            images[entry.image] = base
            jobs.append(Job(label: "\(table.lastPathComponent) \(entry.name) (\(entry.rule) \(entry.why))",
                            bytes: { changed(base, entry.edits ?? [], length: entry.length) },
                            expected: try XCTUnwrap(outcomes[entry.name])))
        }
        run(jobs, document)
    }

    /// The outcome of each changed copy.
    static func check(changed rows: [ChangedCopy], image: (String) throws -> [UInt8],
                      _ document: @Sendable ([UInt8]) throws -> Data) throws {
        var images: [String: [UInt8]] = [:]
        var jobs: [Job] = []
        for row in rows {
            let base = try images[row.image] ?? image(row.image)
            images[row.image] = base
            jobs.append(Job(label: "\(row.image) \(row.edit.offset) \(row.edit.hex)",
                            bytes: { changed(base, [row.edit]) }, expected: row.outcome))
        }
        run(jobs, document)
    }

    /// The digest of the document, or the refusal code.
    private static func outcome(_ bytes: [UInt8], _ document: ([UInt8]) throws -> Data) -> String {
        do {
            return SHA256.hash(data: try document(bytes)).map { String(format: "%02x", $0) }.joined()
        } catch let refusal as SwiftMetadataRefusal {
            return refusal.code
        } catch {
            return "error: \(error)"
        }
    }

    /// Dispatch worker threads have 512 KB of stack, which is also what the app's readers get.
    private static func run(_ jobs: [Job], _ document: @Sendable ([UInt8]) throws -> Data) {
        final class Misses: @unchecked Sendable {
            private let lock = NSLock()
            private var lines: [String] = []
            func add(_ line: String) { lock.withLock { lines.append(line) } }
            var sorted: [String] { lock.withLock { lines.sorted() } }
        }
        let misses = Misses()
        DispatchQueue.concurrentPerform(iterations: jobs.count) { index in
            let job = jobs[index], found = outcome(job.bytes(), document)
            if found != job.expected { misses.add("\(job.label): \(found), expected \(job.expected)") }
        }
        XCTAssertEqual(misses.sorted, [])
    }
}
