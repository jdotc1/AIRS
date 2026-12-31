import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native effects against the committed table, which the Python tests check against the reference
/// module. Words and lines are built here as `fixtures/arm64-effects/expected.py` builds them.
///
/// To trace a difference, set AIRS_EFFECT_BLOCK to print one block's lines or AIRS_EFFECT_DUMP to a file
/// path to write every line, and compare with the script's `--block` or `--dump`.
final class ARM64EffectTests: XCTestCase {
    private struct Table: Decodable {
        let words: Int
        let block: Int
        let blocks: [String]
    }

    private static let addresses: [UInt64] = [
        0, 4, 0x1000, 0x1_0000_4abc, 0x7fff_ffff_ffff_fffc, 0xffff_ffff_ffff_0ffc, 0xffff_ffff_ffff_fffc]

    private static let fixed: [UInt32] = [
        0x00000000, 0x0000ffff, 0x00010000, 0x14000040, 0x17ffffff, 0x94000040, 0x97ffffff, 0x54ffffe0,
        0x34ffffe1, 0xb7ffffe1, 0xd65f03c0, 0xd61f0200, 0xd63f0100, 0xd4200020, 0xd4400000, 0x00000010,
        0xb24403bd, 0x9244fbbd, 0xaa0103e0, 0xd50330ff, 0xd503305f, 0xd503201f, 0xd5300000, 0xd5100000,
        0xa9bf7bfd, 0xa8c17bfd, 0x6dbb3bef, 0x6cc53bef, 0x58000040, 0x98000040, 0x9c000040, 0xd8000040,
        0x0e003c00, 0x0e002c00, 0xce000000, 0x4cdf7000, 0x0d40c000, 0xc87f7c00, 0x08207c00, 0xf8200000,
        0xf8bfc000, 0x8b20c000, 0x9340fc00, 0x1e202000, 0x9eaf0000, 0x1e7e0000, 0xf9800000, 0xd9000000,
        0x4e083c00, 0x4e183c00, 0x4e043c00, 0x4e042c00, 0x4e082c00]

    private static func words() -> [UInt32] {
        var words: [UInt32] = []
        words.reserveCapacity(900_000)
        func add(_ high: UInt32, _ rm: UInt32, _ low: UInt32, _ rn: UInt32, _ rd: UInt32) {
            words.append(high << 21 | rm << 16 | low << 10 | rn << 5 | rd)
        }
        for high in UInt32(0)..<2048 {
            for low in UInt32(0)..<64 {
                add(high, 2, low, 1, 4)
                add(high, 31, low, 31, 31)
            }
        }
        for high in UInt32(0)..<2048 {
            for middle in UInt32(0)..<32 {
                for low: UInt32 in [0, 31] { add(high, middle, low, 1, 4) }
            }
        }
        let registers: [(UInt32, UInt32, UInt32)] = [(29, 31, 30), (31, 29, 8), (30, 30, 31), (31, 31, 9),
                                                     (8, 31, 29), (0, 0, 0)]
        for high in UInt32(0)..<2048 {
            for low: UInt32 in [1, 3, 7, 63] {
                for (rd, rn, rm) in registers { add(high, rm, low, rn, rd) }
            }
        }
        for high in UInt32(0)..<2048 {
            for low in UInt32(0)..<64 { add(high, 0, low, 0, 0) }
        }
        for index in UInt32(0)..<32 {
            words.append(0xaa0003e0 | index << 16 | 4)
            words.append(0xaa0203e0 | index)
            words.append(0xd65f0000 | index << 5)
            words.append(0xd61f0000 | index << 5)
            words.append(0xd63f0000 | index << 5)
            for size in UInt32(0)..<2 { words.append(size << 30 | 0x08207c00 | index << 16 | 1 << 5 | 6) }
        }
        for hint in UInt32(0)..<128 { words.append(0xd503201f | hint << 5) }
        for field in UInt32(0)..<128 { words.append(0xd503301f | field << 5) }
        for word in fixed {
            words.append(word)
            for bit in 0..<32 { words.append(word ^ 1 << bit) }
        }
        var state: UInt64 = 0x0123456789abcdef
        for index in 0..<200_000 {
            state = state &* 6364136223846793005 &+ 1442695040888963407
            let word = UInt32(truncatingIfNeeded: state >> 32)
            words.append(word)
            if index < 50_000 { words.append(word | 31 << [0, 5, 10, 16][index & 3]) }
        }
        return words
    }

    private static func hex(_ value: UInt64, digits: Int) -> String {
        let text = String(value, radix: 16)
        return String(repeating: "0", count: max(0, digits - text.count)) + text
    }

    private static func line(_ word: UInt32, _ address: UInt64) -> String {
        let head = hex(UInt64(word), digits: 8) + " " + hex(address, digits: 16) + " "
        guard let effect = ARM64Effect.decode(word, at: address) else { return head + "-\n" }
        func list(_ values: [Int]) -> String { values.map { String($0) }.joined(separator: ",") }
        func number<T: BinaryInteger>(_ value: T?, radix: Int = 10) -> String {
            value.map { String($0, radix: radix) } ?? "-"
        }
        let parts: [String] = [
            effect.kind.rawValue, list(effect.writtenRegisters), list(effect.writtenVectorRegisters),
            effect.writesSP ? "1" : "0", number(effect.rd), number(effect.rn), number(effect.rm),
            // A subtracted immediate prints as its 64-bit pattern, as the script prints it.
            number(effect.value, radix: 16), effect.operation.rawValue, number(effect.target, radix: 16),
            list(effect.registers), effect.vector ? "1" : "0", number(effect.width), number(effect.size),
            number(effect.offset), number(effect.step)]
        return head + parts.joined(separator: "|") + "\n"
    }

    func testEveryBlockMatchesTheCommittedTable() throws {
        var root = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { root.deleteLastPathComponent() }
        let table = try JSONDecoder().decode(Table.self, from: Data(
            contentsOf: root.appendingPathComponent("fixtures/arm64-effects/blocks.json")))
        let words = Self.words()
        XCTAssertEqual(words.count, table.words)
        let size = table.block
        XCTAssertEqual(table.blocks.count, (words.count + size - 1) / size)
        let environment = ProcessInfo.processInfo.environment
        let shown = environment["AIRS_EFFECT_BLOCK"].flatMap { Int($0) }
        var dump = environment["AIRS_EFFECT_DUMP"] == nil ? nil : Data()
        var different: [Int] = []
        for (number, expected) in table.blocks.enumerated() {
            let start = number * size
            guard start < words.count else { break }
            var text = ""
            for index in start..<min(start + size, words.count) {
                text += Self.line(words[index], Self.addresses[index % Self.addresses.count])
            }
            if shown == number { print(text, terminator: "") }
            dump?.append(contentsOf: text.utf8)
            let digest = SHA256.hash(data: Data(text.utf8)).map { Self.hex(UInt64($0), digits: 2) }.joined()
            if digest != expected { different.append(number) }
        }
        if let dump, let path = environment["AIRS_EFFECT_DUMP"] { try dump.write(to: URL(fileURLWithPath: path)) }
        XCTAssertEqual(different, [], "blocks of \(size) words that differ")
    }

    func testViewsKeepTheOrderOfTheTransferredRegisters() throws {
        let pair = try XCTUnwrap(ARM64Effect.decode(0x6dbb3bef, at: 0))
        XCTAssertEqual(pair.registers, [15, 14])
        XCTAssertEqual(pair.offset, -80)
        XCTAssertTrue(pair.writesSP)
        let four = try XCTUnwrap(ARM64Effect.decode(0x4cdf201e, at: 0))
        XCTAssertEqual(four.registers, [30, 31, 0, 1])
        XCTAssertEqual(four.writtenVectorRegisters, [0, 1, 30, 31])
        XCTAssertEqual(four.step, 64)
    }

    func testSignedWordOffsetAdd() {
        XCTAssertEqual(ARM64Effect.signedWordOffsetAdd(0x8b29c148), .init(rd: 8, rn: 10, rm: 9))
        XCTAssertEqual(ARM64Effect.signedWordOffsetAdd(0x8b3fc3ff), .init(rd: 31, rn: 31, rm: 31))
        // UXTW, SXTX, a shift of one, 32-bit, ADDS, SUB and the shifted-register form.
        for word: UInt32 in [0x8b294148, 0x8b29e148, 0x8b29c548, 0x0b29c148, 0xab29c148, 0xcb29c148, 0x8b090148] {
            XCTAssertNil(ARM64Effect.signedWordOffsetAdd(word), String(word, radix: 16))
        }
    }

    func testArithmeticShiftRight() {
        XCTAssertEqual(ARM64Effect.arithmeticShiftRight(0x9342fd28), .init(rd: 8, rn: 9, shift: 2))
        XCTAssertEqual(ARM64Effect.arithmeticShiftRight(0x937ffd28), .init(rd: 8, rn: 9, shift: 63))
        // 32-bit, LSR, BFM and a field that does not end at bit 63.
        for word: UInt32 in [0x13027d28, 0xd342fd28, 0xb342fd28, 0x9342f928, 0x93407d28] {
            XCTAssertNil(ARM64Effect.arithmeticShiftRight(word), String(word, radix: 16))
        }
    }

    func testLiteralTarget() {
        // W, X, S, D and Q.
        for word: UInt32 in [0x18000040, 0x58000040, 0x1c000040, 0x5c000040, 0x9c000040] {
            XCTAssertEqual(ARM64Effect.literalTarget(word, at: 0x1000), 0x1008, String(word, radix: 16))
        }
        XCTAssertEqual(ARM64Effect.literalTarget(0x58ffffe0, at: 0x1000), 0xffc)
        XCTAssertEqual(ARM64Effect.literalTarget(0x58ffffe0, at: 0), 0xffff_ffff_ffff_fffc)
        // LDRSW, PRFM, the reserved vector size, LDUR and a branch.
        for word: UInt32 in [0x98000040, 0xd8000040, 0xdc000040, 0xf8400040, 0x54000040] {
            XCTAssertNil(ARM64Effect.literalTarget(word, at: 0x1000), String(word, radix: 16))
        }
    }
}
