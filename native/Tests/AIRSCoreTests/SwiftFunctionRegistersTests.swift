import Foundation
import XCTest
@testable import AIRSCore

final class SwiftFunctionRegistersTests: XCTestCase {
    private static let fixtures = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-function-registers")

    private static func bytes(_ name: String) throws -> [UInt8] {
        let file = fixtures.appendingPathComponent("images/\(name).macho")
        return [UInt8](try Data(contentsOf: file))
    }

    private static func checkDocument(_ name: String) throws {
        let result = try SwiftFunctionRegistersReader().read(bytes(name))
        let expected = try Data(contentsOf: fixtures.appendingPathComponent("expected-v2/\(name).json"))
        let actual = result.canonicalData()
        if actual != expected {
            let object = try XCTUnwrap(JSONSerialization.jsonObject(with: expected) as? [String: Any])
            let reference = try XCTUnwrap(object["functions"] as? [NSDictionary])
            let found = try XCTUnwrap(JSONSerialization.jsonObject(with: actual) as? [String: Any])
            let rows = try XCTUnwrap(found["functions"] as? [NSDictionary])
            for (a, b) in zip(rows, reference) where a != b {
                XCTFail("\(name) at \(a["address"] ?? "?")\n\(a)\nexpected \(b)")
                return
            }
        }
        XCTAssertEqual(actual, expected, name)
    }

    func testCompilerLiveIns() throws {
        try Self.checkDocument("compiled-registers")
    }

    func testLastWritesAndImportedCalls() throws {
        try Self.checkDocument("result-registers")
    }

    func testBindingRefusals() throws {
        try checkBindings("binding-changes")
    }

    func testProviderAndPageBounds() throws {
        try checkBindings("provider-changes")
    }

    private func checkBindings(_ file: String) throws {
        struct Edit: Decodable {
            let label: String
            let at: Int
            let bytes: [UInt8]
            let remaining: [Int]?
        }
        let edits = try Data(contentsOf: Self.fixtures.appendingPathComponent(file + ".json"))
        let source = try Self.bytes("result-registers")
        for edit in try JSONDecoder().decode([Edit].self, from: edits) {
            var copy = source
            let changed = edit.at..<(edit.at + edit.bytes.count)
            XCTAssertNotEqual(Array(source[changed]), edit.bytes, edit.label)
            copy.replaceSubrange(changed, with: edit.bytes)
            let image = try SMImage(copy)
            let code = try SDCodeReader(functionsIn: image, maximumWords: 4096, maximumFunctions: 128)
            let slots = try FRImports.read(image, code: code)
            let expected = Set((edit.remaining ?? []).map { image.imageBase + 1128 + UInt64($0 * 12) })
            XCTAssertEqual(slots, expected, edit.label)
        }
    }

    func testHandCasesAndLongTailChainOnSmallStack() {
        let done = expectation(description: "read the instruction cases on a small stack")
        let thread = Thread {
            defer { done.fulfill() }
            do {
                try Self.checkDocument("synthetic-registers")
                // Each B reaches the next function. A recursive walk would consume the worker stack.
                let starts = (0..<2048).map { UInt64($0 * 4) }
                let chain = FRProgram(starts: starts, end: 8192) { $0 == 8188 ? 0xd65f_03c0 : 0x1400_0001 }
                let rows = try chain.functions(arm64e: false)
                XCTAssertEqual(rows.count, 2048)
                XCTAssertTrue(rows.allSatisfy { $0.inputs.reason == nil && $0.preservation.reason == nil })
                XCTAssertTrue(rows.allSatisfy { $0.results.x0.written == false && $0.results.d0.written == false })
            } catch {
                XCTFail("\(error)")
            }
        }
        thread.stackSize = 448 * 1024
        thread.start()
        wait(for: [done], timeout: 60)
    }

    func testInputOnOnlyOneReturnOfTheCallee() throws {
        // Save LR, call the second function, read x0, restore LR and return.
        // The callee tests x1 and may overwrite x0. The other path keeps x0 intact.
        let words: [UInt32] = [0xf81f_0ffe, 0x9400_0004, 0x9100_0400, 0xf841_07fe, 0xd65f_03c0,
                               0xb400_0041, 0xd280_0000, 0xd65f_03c0]
        let code = FRProgram(starts: [0, 20], end: 32) { words[Int($0 / 4)] }
        let rows = try code.functions(arm64e: false)
        XCTAssertEqual(rows.map(\.inputs.registers), [["x0", "x1"], ["x1"]])
        XCTAssertEqual(rows.map(\.results.x0.written), [true, false])
        XCTAssertEqual(rows.map(\.results.x0.width), ["full", nil])
        XCTAssertTrue(rows.allSatisfy { $0.preservation.reason == nil && $0.inputs.reason == nil })
    }

    func testWordAndReachableStateLimits() throws {
        // A function at the limit ends normally. A longer one is declined before fetching a word.
        let code = FRProgram(starts: [0, 16384], end: 32772) { pc in
            XCTAssertLessThan(pc, 16384)
            return pc == 16380 ? 0xd65f_03c0 : 0xd503_201f
        }
        let rows = try code.functions(arm64e: false)
        XCTAssertEqual(rows.map(\.preservation.reason), [nil, "functionLimit"])
        let loop = FRProgram(starts: [0], end: 8) { pc in
            // SUB SP, SP, #16 followed by B back to the start. Every SP is distinct.
            pc == 0 ? 0xd100_43ff : 0x17ff_ffff
        }
        let result = try XCTUnwrap(loop.functions(arm64e: false).first)
        XCTAssertEqual(result.inputs.reason, "functionLimit")
        XCTAssertTrue(result.preservation.registers.isEmpty)
    }

    private static func single(_ words: [UInt32]) throws -> SwiftFunctionRegisters.Function {
        let code = FRProgram(starts: [0], end: UInt64(words.count) * 4) { words[Int($0 / 4)] }
        return try XCTUnwrap(code.functions(arm64e: false).first)
    }

    func testWholeVectorMovesAndUnrelatedORR() throws {
        let moved = try Self.single([0x4ea1_1c28, 0xd65f_03c0]) // MOV.16B V8, V1
        XCTAssertEqual(moved.inputs.registers, ["v1"])
        XCTAssertNil(moved.inputs.reason)
        XCTAssertEqual(moved.preservation.reason, "notRestored")
        XCTAssertFalse(moved.preservation.registers.contains("d8"))

        let unchanged = try Self.single([0x4ea8_1d08, 0xd65f_03c0]) // MOV.16B V8, V8
        XCTAssertEqual(unchanged.inputs.registers, ["v8"])
        XCTAssertNil(unchanged.inputs.reason)
        XCTAssertNil(unchanged.preservation.reason)

        let combined = try Self.single([0x4ea2_1c28, 0xd65f_03c0]) // ORR.16B V8, V1, V2
        XCTAssertEqual(combined.inputs.reason, "vectorRead")
        XCTAssertTrue(combined.inputs.registers.isEmpty)
        XCTAssertEqual(combined.preservation.reason, "notRestored")
        XCTAssertFalse(combined.preservation.registers.contains("d8"))
    }

    func testZeroGeneralSourceAndFinalFallthrough() throws {
        // SCVTF S3, WZR is outside the FP read list, but has no general-register input.
        let converted = try Self.single([0x1e22_03e3, 0xd65f_03c0])
        XCTAssertEqual(converted.inputs.reason, "vectorRead")
        XCTAssertTrue(converted.inputs.registers.isEmpty)
        XCTAssertNil(converted.preservation.reason)

        // Reaching the end of the range does not consume another instruction state.
        let missing = try Self.single(Array(repeating: 0xd503_201f, count: 4096))
        XCTAssertEqual(missing.inputs.reason, "outsideFunction")
        XCTAssertEqual(missing.preservation.reason, "outsideFunction")
    }

    func testFrameAndReturnMaskLimits() throws {
        // Adjacent saves of X19 consume one interval. Sparse stores of XZR consume no saves.
        let displacement: UInt32 = 1_040 << 10
        for sparse in [false, true] {
            let store: UInt32 = sparse ? 0xf900_03ff : 0xf900_03f3
            for count in [64, 65] {
                var words: [UInt32] = [0xd100_03ff | displacement] // SUB SP, SP, #1040
                for i in 0..<count {
                    words.append(store | UInt32(i * (sparse ? 2 : 1)) << 10)
                }
                words += [0x9100_03ff | displacement, 0xd65f_03c0] // ADD SP, SP, #1040 and RET
                let row = try Self.single(words)
                XCTAssertEqual(row.preservation.reason, count == 64 ? nil : "functionLimit")
                XCTAssertEqual(row.inputs.reason, count == 64 ? nil : "functionLimit")
                XCTAssertTrue(row.inputs.registers.isEmpty)
            }
        }
        // Five independent optional writes yield 32 distinct masks. Six exceed the limit.
        for count in [5, 6] {
            var words: [UInt32] = []
            for i in 1...count {
                words += [0xb400_0040, 0xd280_0000 | UInt32(i)] // CBZ X0, +8 and MOV Xi, #0
            }
            let row = try Self.single(words + [0xd65f_03c0])
            XCTAssertEqual(row.preservation.reason, count == 5 ? nil : "functionLimit")
            XCTAssertEqual(row.inputs.reason, count == 5 ? nil : "functionLimit")
            XCTAssertEqual(row.inputs.registers, ["x0"])
        }
    }

    func testMalformedStartAndPartialDataWord() throws {
        let reader = SwiftFunctionRegistersReader()
        let bytes = try Self.bytes("synthetic-registers")
        let image = try SMImage(bytes)
        let command = Int(image.u32(file: 20))
        let starts = Int(image.u32(file: command + 8))
        var invalid = bytes
        // The tenth ULEB payload has only one bit available.
        invalid.replaceSubrange(starts..<(starts + 10), with: [UInt8](repeating: 0x80, count: 9) + [2])
        let malformed = try reader.read(invalid)
        XCTAssertEqual(malformed.declined, "functionStarts")
        XCTAssertTrue(malformed.functions.isEmpty)

        let data = Int(image.u32(file: command + 24))
        let text = try XCTUnwrap(image.textSection("__text"))
        let offset = text.address - image.imageBase + 1
        var partial = bytes
        for i in 0..<4 { partial[data + i] = UInt8(truncatingIfNeeded: offset >> (i * 8)) }
        partial[data + 4] = 1
        partial[data + 5] = 0
        // One marked byte in the first instruction excludes the whole word.
        let first = try XCTUnwrap(reader.read(partial).functions.first)
        XCTAssertEqual(first.address, text.address)
        XCTAssertEqual(first.inputs.reason, "dataInCode")
        XCTAssertEqual(first.preservation.reason, "dataInCode")
    }

    func testRefusedImageAndDeclinedBoundaries() throws {
        let reader = SwiftFunctionRegistersReader()
        XCTAssertThrowsError(try reader.read([])) { error in
            XCTAssertTrue(error is SwiftMetadataRefusal)
        }
        let bytes = try Self.bytes("compiled-registers")
        let original = try SMImage(bytes)
        // The fixture's last two commands are LC_FUNCTION_STARTS and LC_DATA_IN_CODE.
        let command = Int(original.u32(file: 20))
        XCTAssertEqual(original.u32(file: command), 0x26)
        var absent = bytes
        absent.replaceSubrange(command..<(command + 4), with: [0, 0, 0, 0])
        let empty = try reader.read(absent)
        XCTAssertEqual(empty.declined, "noFunctionStarts")
        XCTAssertEqual(empty.counts.functions, 0)
        var malformed = bytes
        malformed.replaceSubrange((command + 8)..<(command + 12), with: [255, 255, 255, 255])
        XCTAssertEqual(try reader.read(malformed).declined, "functionStarts")
        for (words, starts) in [(1, 100), (1000, 1)] {
            XCTAssertThrowsError(try SDCodeReader(functionsIn: original, maximumWords: words,
                                                  maximumFunctions: starts)) { error in
                XCTAssertEqual((error as? SwiftMetadataRefusal)?.code, "workLimit")
            }
        }
        var authenticated = bytes
        authenticated[8] = 2
        let refused = try reader.read(authenticated)
        XCTAssertFalse(refused.functions.isEmpty)
        XCTAssertTrue(refused.functions.allSatisfy {
            $0.inputs.reason == "arm64e" && $0.inputs.registers.isEmpty &&
            $0.preservation.reason == "arm64e" && $0.preservation.registers.isEmpty &&
            $0.results.x0.reason == "arm64e" && $0.results.x1.reason == "arm64e" && $0.results.d0.reason == "arm64e"
        })
    }

    func testMemoryAndTransferRefusals() throws {
        let samples: [(UInt32, String)] = [
            (0x9400_0004, "externalCall"), (0x1400_0004, "outsideFunction"),
            (0x5800_0001, "outsideFunction"), // a literal load, then a missing fall-through
            (0xd503_233f, "instruction"), (0xf980_0020, "instruction"), // signed hint, PRFM
            (0xa940_0000, "instruction"), (0xf840_0400, "instruction"), // duplicate LDP, overlapping writeback
        ]
        for (word, reason) in samples {
            let program = FRProgram(starts: [0], end: 4) { _ in word }
            let row = try XCTUnwrap(program.functions(arm64e: false).first)
            XCTAssertEqual(row.preservation.reason, reason, String(word, radix: 16))
            XCTAssertEqual(row.inputs.reason, reason)
        }
    }
}
