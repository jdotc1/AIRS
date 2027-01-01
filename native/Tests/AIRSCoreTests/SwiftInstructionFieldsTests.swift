import Foundation
import Testing
@testable import AIRSCore

/// The fields that the native Swift readers take out of instruction words, against llvm-objdump's, from the file
/// that `tests/test_swift_instruction_fields.py` reads too (`scripts/gen-swift-instruction-fields.py` writes it and
/// states its format). A reader may refuse a word. What it names must be right, and it must leave out no register.
@Suite struct SwiftInstructionFieldsTests {
    private static let place: UInt64 = 0x1_0000_0000

    private struct Vector {
        let word: UInt32
        let name: String
        let category: Substring
        let reads, writes: UInt32
        var keys: [Substring: Substring] = [:]
    }

    private static func vectors() throws -> [Vector] {
        var root = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { root.deleteLastPathComponent() }
        let text = try String(contentsOf: root.appendingPathComponent("tests/fixtures/swift_instruction_fields.txt"),
                              encoding: .utf8)
        var name = ""
        var result: [Vector] = []
        for line in text.split(separator: "\n") {
            if line.hasPrefix("#") {
                name = String(line.dropFirst(2))
                continue
            }
            let parts = line.split(separator: " ")
            var vector = Vector(word: UInt32(parts[0], radix: 16)!, name: name, category: parts[1],
                                reads: UInt32(parts[2], radix: 16)!, writes: UInt32(parts[3], radix: 16)!)
            for item in parts.dropFirst(4) {
                let pair = item.split(separator: "=", maxSplits: 1)
                vector.keys[pair[0]] = pair.count == 2 ? pair[1] : ""
            }
            result.append(vector)
        }
        return result
    }

    private static func instruction(_ word: UInt32) -> SDBody.Instruction {
        SDBody(start: place, count: 1, word: { _ in word }, isData: { _ in false }).instructions[0]
    }

    @Test func readersNameTheFieldsOfTheVectors() throws {
        var found: [String: (count: Int, example: String)] = [:]
        for vector in try Self.vectors() {
            let word = vector.word, name = vector.name
            func expect(_ check: String, _ holds: Bool, _ ours: @autoclosure () -> String) {
                if holds { return }
                if found[check] == nil { found[check] = (0, "\(String(word, radix: 16)) \(name): \(ours())") }
                found[check]!.count += 1
            }
            let instruction = Self.instruction(word)
            // Bit 31 is SP; the sets of registers here hold x0 to x30.
            let reads = vector.reads & 0x7fff_ffff, writes = vector.writes & 0x7fff_ffff
            let computed = SDAddressFlow.computes(word) & 0x7fff_ffff
            let moved = vector.keys["c"] != nil ? reads : 0
            expect("computes", computed & ~reads == 0 && moved & ~computed == 0, String(computed, radix: 16))
            if vector.keys["sys"] == nil {
                expect("writesFlags", SCStack.writesFlags(word) == (vector.keys["f"] != nil), "flags")
            }
            guard let effect = instruction.effect else { continue }
            let vectorWrites = UInt32(vector.keys["v"] ?? "0", radix: 16)!
            expect("vector writes", effect.vectorWrites == vectorWrites, String(effect.vectorWrites, radix: 16))
            expect("writes", effect.writes == writes, String(effect.writes, radix: 16))
            if vector.category == "j", let distance = vector.keys["t"] {
                expect("branch target", effect.target == Self.place &+ UInt64(bitPattern: Int64(distance)!),
                       "\(effect.target ?? 0)")
            }
            if let base = vector.keys["b"], [.load, .store, .update].contains(effect.kind) {
                expect("base", effect.rn.map { Int($0) == Int(base)! } ?? true, "\(effect.rn ?? 255)")
                if let step = vector.keys["wb"], step != "x" {
                    expect("writeback step", effect.step == Int32(step)!, "\(effect.step ?? 0)")
                }
                if let offset = vector.keys["o"], let ours = effect.offset {
                    expect("offset", ours == Int32(offset)!, "\(ours)")
                }
            }
            if vector.category == "i" || name == "bl" { continue }
            var stack: UInt32 = 0, operands: UInt32 = 0
            for register in 0..<31 {
                if SCStack.reads(instruction, register) { stack |= 1 << UInt32(register) }
                if SCOperands.reads(word, register) { operands |= 1 << UInt32(register) }
            }
            // `SCStack.reads` may name more: its users then claim less.
            expect("SCStack.reads", reads & ~stack == 0, String(stack, radix: 16))
            // UDF has an immediate where Rn stands; it ends the function, so nothing follows from it.
            expect("SCOperands.reads", name == "udf" || operands == reads, String(operands, radix: 16))
            if vector.category == "d" || vector.category == "j" {
                // A test (CBZ, TBZ), a word that only sets flags and one that makes nothing read nothing there (§8.11).
                let sources = SwiftViewTreeReceives.sources(word, effect.kind) & 0x7fff_ffff
                let nothing = vector.keys["fo"] != nil || vector.keys["nil"] != nil || vector.category == "j"
                let wanted = nothing ? 0 : reads
                if word >> 16 != 0xdac1 {
                    expect("view trees sources", wanted & ~sources == 0 && sources & ~reads == 0,
                           String(sources, radix: 16))
                }
            }
        }
        for (check, entry) in found.sorted(by: { $0.key < $1.key }) {
            Issue.record("\(check): \(entry.count) words, first \(entry.example)")
        }
    }

    /// `MOV Xr, SP; <word>; RET`: whether the reader takes the register to be only a base, which keeps its `MOV`.
    private func onlyABase(_ word: UInt32) -> Bool {
        let words: [UInt32] = [0x9100_03f7, word, 0xd65f_03c0]  // mov x23, sp
        let body = SDBody(start: Self.place, count: words.count, word: { words[$0] }, isData: { _ in false })
        return SCStack.quiet(body).contains(Self.place)
    }

    @Test func aCallThroughTheRegisterIsNoBaseUse() {
        #expect(onlyABase(0xd63f_0100))  // blr x8
        #expect(!onlyABase(0xd63f_02e0))  // blr x23
    }

    @Test(arguments: [UInt32(0xd73f_0917), 0xd73f_0d17])  // blraa x8, x23 and blrab x8, x23
    func theModifierOfAnAuthenticatedCallIsRead(word: UInt32) {
        #expect(!onlyABase(word))
    }

    /// MADD's third source; the data of STXR and STXP; CAS and CASP; LDADD and SWP; MSR; LD1 stepping by Xm.
    @Test(arguments: [UInt32(0x9b1f_1ca3), 0xc81f_7ca3, 0xc83f_1ca3, 0xc8bf_7ca3, 0x483c_7f9c, 0xf83e_00a3,
                      0xf83e_80a3, 0xd51b_d05e, 0x4cde_70a3, 0x4cd7_70a3])
    func everySourceIsRead(word: UInt32) throws {
        let vector = try #require(try Self.vectors().first { $0.word == word })
        for register in 0..<31 where vector.reads >> UInt32(register) & 1 != 0 {
            #expect(SCStack.reads(Self.instruction(word), register), "x\(register)")
        }
    }

    @Test(arguments: [UInt32(0xd51b_d05e), 0x9e42_ffde, 0x9e43_2d40])  // msr, scvtf and ucvtf with a fixed point
    func viewTreesReadSystemAndFixedPointSources(word: UInt32) throws {
        let vector = try #require(try Self.vectors().first { $0.word == word })
        let effect = try #require(Self.instruction(word).effect)
        #expect(SwiftViewTreeReceives.sources(word, effect.kind) == vector.reads)
    }
}
