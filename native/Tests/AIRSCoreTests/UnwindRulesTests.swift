import Foundation
import XCTest
@testable import AIRSCore

/// The vectors are shared with the Python reader; scripts/unwind-rule-vectors.py describes their origin.
final class UnwindRulesTests: XCTestCase {
    private struct Vectors: Decodable {
        let format: String
        let compact: [Compact]
        let tables: [Table]
    }

    private struct Compact: Decodable {
        let encoding: UInt32
        let frame: [Int64]?
        let saved: [String: Int64]?
        let refusal: String?
    }

    private struct Table: Decodable {
        let name: String
        let address: UInt64
        let section: String
        let refusal: String?
        let records: [Record]?
    }

    private struct Record: Decodable {
        let name: String
        let offset: Int
        let start: UInt64
        let end: UInt64
        let refusal: String?
        let rows: [Row]?
    }

    private struct Row: Decodable {
        let value: UnwindFrameTable.Row

        init(from decoder: any Decoder) throws {
            var fields = try decoder.unkeyedContainer()
            let address = try fields.decode(UInt64.self)
            let frame = try fields.decode([Int64].self)
            let saved = try fields.decode([String: Int64].self)
            let undefined = try fields.decode([Int].self)
            value = .init(address: address, rule: try UnwindRulesTests.rule(frame, saved, undefined))
        }
    }

    private static func rule(_ frame: [Int64], _ saved: [String: Int64], _ undefined: [Int] = []) throws -> UnwindRule {
        UnwindRule(frameRegister: Int(try XCTUnwrap(frame.first)), frameOffset: try XCTUnwrap(frame.last),
                   saved: Dictionary(uniqueKeysWithValues: try saved.map { (try XCTUnwrap(Int($0.key)), $0.value) }),
                   undefined: Set(undefined))
    }

    private func vectors() throws -> Vectors {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "unwind-rules", withExtension: "json", subdirectory: "Fixtures"))
        let vectors = try JSONDecoder().decode(Vectors.self, from: Data(contentsOf: url))
        XCTAssertEqual(vectors.format, "airs-unwind-rules-v1")
        return vectors
    }

    private func bytes(_ text: String) throws -> [UInt8] {
        let digits = Array(text.utf8)
        return try stride(from: 0, to: digits.count, by: 2).map {
            try XCTUnwrap(UInt8(String(decoding: digits[$0..<$0 + 2], as: UTF8.self), radix: 16))
        }
    }

    private func outcome<Value>(_ body: () throws -> Value) throws -> (value: Value?, refusal: String?) {
        do { return (try body(), nil) } catch let refusal as UnwindRuleRefusal { return (nil, refusal.code.rawValue) }
    }

    func testCompactEncodings() throws {
        let compact = try vectors().compact
        XCTAssertGreaterThan(compact.count, 512)
        for entry in compact {
            let result = try outcome { try UnwindRule.compact(entry.encoding) }
            let name = String(entry.encoding, radix: 16)
            XCTAssertEqual(result.refusal, entry.refusal, name)
            if entry.refusal == nil {
                XCTAssertEqual(result.value, try Self.rule(XCTUnwrap(entry.frame), XCTUnwrap(entry.saved)), name)
            }
        }
        XCTAssertEqual(UnwindRule.dwarfOffset(0x4300_0014), 0x14)
        XCTAssertNil(UnwindRule.dwarfOffset(0x0400_0014))
    }

    func testFrameTables() throws {
        let tables = try vectors().tables
        XCTAssertGreaterThan(tables.count, 60)
        for entry in tables {
            let section = try bytes(entry.section)
            let table = try outcome { try UnwindFrameTable(section: section, address: entry.address) }
            XCTAssertEqual(table.refusal, entry.refusal, entry.name)
            for record in entry.records ?? [] {
                let result = try outcome {
                    try XCTUnwrap(table.value).rows(at: record.offset, start: record.start, end: record.end)
                }
                XCTAssertEqual(result.refusal, record.refusal, "\(entry.name)/\(record.name)")
                XCTAssertEqual(result.value, record.rows?.map(\.value), "\(entry.name)/\(record.name)")
            }
        }
    }

    func testRuleSelection() {
        let first = UnwindRule(frameRegister: 31, frameOffset: 0), second = UnwindRule(frameRegister: 31, frameOffset: 16)
        let rows = [UnwindFrameTable.Row(address: 8, rule: first), .init(address: 12, rule: second)]
        XCTAssertNil(UnwindFrameTable.rule(at: 4, in: rows))
        XCTAssertEqual(UnwindFrameTable.rule(at: 8, in: rows), first)
        XCTAssertEqual(UnwindFrameTable.rule(at: 11, in: rows), first)
        XCTAssertEqual(UnwindFrameTable.rule(at: 12, in: rows), second)
        XCTAssertEqual(UnwindFrameTable.rule(at: 400, in: rows), second)
    }
}
