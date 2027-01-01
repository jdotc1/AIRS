import XCTest
@testable import AIRSCore

/// The address flow on hand-assembled functions, without an image.
final class SwiftAddressFlowTests: XCTestCase {
    private static let stub: UInt64 = 0x9000

    // MARK: Words

    private func word(_ base: UInt32, _ rd: Int = 0, _ rn: Int = 0) -> UInt32 { base | UInt32(rn) << 5 | UInt32(rd) }
    private func relative(_ base: UInt32, _ rd: Int, _ bytes: Int) -> UInt32 {
        let value = UInt32(bitPattern: Int32(bytes))
        return base | (value & 3) << 29 | (value >> 2 & 0x7ffff) << 5 | UInt32(rd)
    }
    private func adr(_ rd: Int, _ bytes: Int) -> UInt32 { relative(0x1000_0000, rd, bytes) }
    private func adrp(_ rd: Int, _ pages: Int) -> UInt32 { relative(0x9000_0000, rd, pages) }
    private func add(_ rd: Int, _ rn: Int, _ value: Int) -> UInt32 { word(0x9100_0000 | UInt32(value) << 10, rd, rn) }
    private func sub(_ rd: Int, _ rn: Int, _ value: Int) -> UInt32 { word(0xd100_0000 | UInt32(value) << 10, rd, rn) }
    private func mov(_ rd: Int, _ rm: Int) -> UInt32 { word(0xaa00_03e0 | UInt32(rm) << 16, rd) }
    private func addName(_ rd: Int, _ rn: Int, _ rm: Int) -> UInt32 { word(0x8b20_c000 | UInt32(rm) << 16, rd, rn) }
    private func length(_ rd: Int, _ rn: Int) -> UInt32 { word(0x9360_fc00, rd, rn) }
    private func setBit(_ rd: Int, _ rn: Int) -> UInt32 { word(0xb240_0000, rd, rn) }
    private func ldr(_ rt: Int, _ rn: Int, _ offset: Int = 0) -> UInt32 { word(0xf940_0000 | UInt32(offset / 8) << 10, rt, rn) }
    private func str(_ rt: Int, _ rn: Int, _ offset: Int = 0) -> UInt32 { word(0xf900_0000 | UInt32(offset / 8) << 10, rt, rn) }
    private func strNarrow(_ rt: Int, _ rn: Int, _ offset: Int) -> UInt32 { word(0xb900_0000 | UInt32(offset / 4) << 10, rt, rn) }
    private func indexed(_ base: UInt32, _ rt: Int, _ rn: Int, _ step: Int) -> UInt32 {
        word(base | (UInt32(truncatingIfNeeded: step) & 0x1ff) << 12, rt, rn)
    }
    private func pair(_ base: UInt32, _ first: Int, _ second: Int, _ rn: Int, _ offset: Int) -> UInt32 {
        word(base | (UInt32(truncatingIfNeeded: offset / 8) & 0x7f) << 15 | UInt32(second) << 10, first, rn)
    }
    private func branch(_ base: UInt32, _ from: UInt64, _ to: UInt64) -> UInt32 {
        base | UInt32(truncatingIfNeeded: (Int64(to) - Int64(from)) / 4) & 0x3ff_ffff
    }
    private func bl(_ from: UInt64, _ to: UInt64) -> UInt32 { branch(0x9400_0000, from, to) }
    private func b(_ from: UInt64, _ to: UInt64) -> UInt32 { branch(0x1400_0000, from, to) }
    private func cbz(_ rt: Int, _ bytes: Int) -> UInt32 { 0xb400_0000 | (UInt32(truncatingIfNeeded: bytes / 4) & 0x7ffff) << 5 | UInt32(rt) }
    private let ret: UInt32 = 0xd65f_03c0, br: UInt32 = 0xd61f_0200, nop: UInt32 = 0xd503_201f, refused: UInt32 = 0xffff_ffff
    /// A use of whatever address the register holds, as `moved` or `formed`.
    private func probe(_ register: Int) -> UInt32 { add(9, register, 0) }

    private func movz(_ rd: Int, _ value: Int) -> UInt32 { 0xd280_0000 | UInt32(value) << 5 | UInt32(rd) }

    private func read(_ functions: [(UInt64, [UInt32])], stub: SDStubArguments = .init(name: 0, length: 1),
                      data: Set<UInt64> = [], initializers: Set<UInt64> = [],
                      layouts: [UInt64: SDLayoutArguments] = [:], symbols: [UInt64: String] = [:]) throws -> SDCode {
        let program = SDProgram(starts: functions.map(\.0), body: { index in
            let (start, words) = functions[index]
            return SDBody(start: start, count: words.count, word: { words[$0] },
                          isData: { data.contains(start + UInt64($0 * 4)) })
        }, stubs: [Self.stub: stub], initializers: initializers, layouts: layouts, symbols: symbols)
        var work = SMWork()
        return try SDAddressFlow.read(program, &work)
    }

    /// The addresses that the instruction at word `index` of the function at 0x1000 uses.
    private func used(_ code: SDCode, _ index: Int, at start: UInt64 = 0x1000) -> [UInt64] {
        code.uses.filter { $0.from == start + UInt64(index * 4) }.map(\.address).sorted()
    }

    // MARK: One instruction

    func testValues() throws {
        let code = try read([(0x1000, [
            adrp(8, 1), add(8, 8, 16), mov(10, 8), probe(10),      // 0: page, formed, move
            sub(11, 8, 4), adr(12, 8), probe(31),                  // 4: moved, formed, stack
            ldr(9, 8, 8), indexed(0xf840_0400, 9, 8, 24), probe(8), // 7: accessed, post-index
            indexed(0xf840_0c00, 9, 8, -8), probe(8),              // 10: pre-index
            0x5800_0040, mov(8, 31), probe(8),                     // 12: literal, zero register
            adr(13, 0), pair(0xa940_0000, 13, 13, 31, 0), probe(13), // 15: two results
            adr(14, 0), refused, probe(14), ret,                   // 18: a refused word
        ])])
        XCTAssertEqual(used(code, 1), [0x2010])
        XCTAssertEqual(used(code, 3), [0x2010])
        XCTAssertEqual(used(code, 4), [0x200c])
        XCTAssertEqual(used(code, 5), [0x101c])
        XCTAssertEqual(used(code, 6), [])
        XCTAssertEqual(used(code, 7), [0x2018])
        XCTAssertEqual(used(code, 8), [0x2010])
        XCTAssertEqual(used(code, 9), [0x2028])
        XCTAssertEqual(used(code, 10), [0x2020])
        XCTAssertEqual(used(code, 11), [0x2020])
        XCTAssertEqual(used(code, 12), [0x1038])
        XCTAssertNil(code.uses.first { $0.from == 0x1030 }?.register)
        XCTAssertEqual(used(code, 14), [])
        XCTAssertEqual(used(code, 17), [])
        XCTAssertEqual(used(code, 20), [])
        XCTAssertEqual(code.refused, 1)
    }

    func testStackSlots() throws {
        let code = try read([(0x1000, [
            adr(8, 0x100), pair(0xa980_0000, 8, 8, 31, -32),       // 0: pre-index pair
            pair(0xa940_0000, 10, 11, 31, 0), probe(10), probe(11), // 2
            strNarrow(8, 31, 4), ldr(10, 31), probe(10),           // 5: overlap from below
            ldr(11, 31, 8), probe(11),                             // 8
            str(31, 0), ldr(11, 31, 8), probe(11),                 // 10: other place, low none
            add(12, 31, 8), str(31, 0), ldr(11, 31, 8), probe(11), // 13: above low
            str(8, 31), str(31, 29), ldr(11, 31), probe(11), ret,  // 17: unknown x29
        ])])
        XCTAssertEqual(used(code, 3), [0x1100])
        XCTAssertEqual(used(code, 4), [0x1100])
        XCTAssertEqual(used(code, 7), [])
        XCTAssertEqual(used(code, 9), [0x1100])
        XCTAssertEqual(used(code, 12), [0x1100])
        XCTAssertEqual(used(code, 16), [])
        XCTAssertEqual(used(code, 20), [])
    }

    func testPointerSigningLosesOnlyItsRegister() throws {
        let code = try read([(0x1000, [
            adr(8, 0x100), adr(10, 0x200), 0xdac1_23e8, probe(8), probe(10), ret, // 0: PACIZA x8
        ])])
        XCTAssertEqual(used(code, 3), [])
        XCTAssertEqual(used(code, 4), [0x1204])
        XCTAssertEqual(code.refused, 0)
    }

    /// The count of a literal in x21 over a call: when it was zero, x21 can hold an error.
    func testACallLosesWhatTheFunctionsLoseThatTheCalleeEndsInto() throws {
        let long = [UInt32](repeating: nop, count: 16)
        // An address in x19 or at sp+16 over a call of the function at 0x2000, which ends into the one at 0x3000.
        let keeps = [adr(19, 0x100), bl(0x1004, 0x2000), probe(19), ret]
        let stores = [adr(8, 0x100), str(8, 31, 16), bl(0x1008, 0x2000), ldr(19, 31, 16), probe(19), ret]
        let cases: [(main: [UInt32], first: [UInt32], last: [UInt32], kept: Bool)] = [
            (keeps, long, [mov(19, 0), ret], false), (keeps, long, [mov(21, 0), ret], true),
            (keeps, long, [str(19, 31), mov(19, 0), ret], true),
            // An epilogue that functions share loads back what the first one stored, and nothing else.
            (keeps, [str(19, 31)] + long, [ldr(19, 31), ret], true), (keeps, long, [ldr(19, 31), ret], false),
            (keeps, [str(19, 31)] + long, [mov(19, 0), ret], false),
            (stores, long, [str(0, 31, 16), ret], false),
            (stores, long, [sub(31, 31, 32), str(0, 31, 16), add(31, 31, 32), ret], true),
            // Behind a function with another branch a word counts that is no load from the frame.
            (keeps, [cbz(0, 8), nop], [mov(19, 0), ret], false), (keeps, [cbz(0, 8), nop], [ldr(19, 31), ret], true),
            (keeps, [cbz(0, 8), nop], [str(19, 31), mov(19, 0), ret], true),
            (keeps, [cbz(0, 8), nop], [refused, ret], false),
        ]
        for (number, one) in cases.enumerated() {
            let first = one.first + [b(0x2000 + UInt64(one.first.count * 4), 0x3000)]
            let code = try read([(0x1000, one.main), (0x2000, first), (0x3000, long + one.last)])
            XCTAssertEqual(used(code, one.main.count - 2), one.kept ? [0x1100] : [], "\(number)")
        }
    }

    func testACallReceivesAndLosesWhatTheFunctionsThatItReachesReadAndWrite() throws {
        let long = [UInt32](repeating: nop, count: 16), kept: UInt32 = 0xa9bf_7bfd  // stp x29, x30, [sp, #-16]!
        let writes = mov(19, 0), through = str(0, 29, 16)
        let x19 = [adr(19, 0x100), bl(0x1004, 0x2000), probe(19), ret]
        let slot = [add(29, 31, 0), adr(8, 0x100), str(8, 31, 16), bl(0x100c, 0x2000), ldr(19, 31, 16), probe(19), ret]
        let cases: [(main: [UInt32], first: [UInt32], last: [UInt32], kept: Bool)] = [
            (x19, [], [writes], false), (x19, [str(19, 31)], [writes], true), (x19, [], [str(19, 31), writes], true),
            (x19, [], [mov(21, 0)], true),
            // A store through x29, or a word that forms another address from it.
            (slot, [], [through], false), (slot, [kept], [through], true), (slot, [], [kept, through], true),
            (slot, [], [0xd100_83a0], false), (slot, [through], [], false), (slot, [], [refused], false),
            (slot, [], [0xd61f_03a0], false), (slot, [], [0xd61f_0260], true),  // br x29, br x19
            (slot, [], [ldr(0, 29, 16)], true),  // a load writes nothing there
        ]
        for (number, one) in cases.enumerated() {
            let at = 0x2000 + UInt64(one.first.count * 4)
            // BL, B or CBZ x0 leads from the first to the second. A register is lost over a BL only.
            let ways = [bl(at, 0x3000), b(at, 0x3000), cbz(0, Int(0x3000 - at))]
            for leads in one.main.count > 4 ? ways : [ways[0]] {
                let code = try read([(0x1000, one.main), (0x2000, one.first + [leads] + long + [ret]),
                                     (0x3000, one.last + long + [ret])])
                XCTAssertEqual(used(code, one.main.count - 2), one.kept ? [one.main.count > 4 ? 0x1104 : 0x1100] : [],
                               "\(number) \(leads)")
            }
        }
        // Two functions that call each other; the second one writes x19.
        let code = try read([(0x1000, x19), (0x2000, long + [bl(0x2040, 0x3000), ret]),
                             (0x3000, long + [writes, bl(0x3044, 0x2000), ret])])
        XCTAssertEqual(used(code, 2), [])
    }

    func testAConditionalBranchOutLosesWhatTheFunctionsBehindItReplace() throws {
        let long = [UInt32](repeating: nop, count: 16), keeps = [adr(19, 0x100), bl(0x1004, 0x2000), probe(19), ret]
        let cases: [(first: [UInt32], last: [UInt32], kept: Bool)] = [
            ([], [mov(19, 0), ret], false), ([], [ldr(19, 31), ret], true), ([], [str(19, 31), mov(19, 0), ret], true),
            ([], [ret], true), ([str(19, 31)], [ldr(19, 31), ret], true), ([str(19, 31)], [mov(19, 0), ret], false),
            // Another function behind it, called or gone on to; the one that calls stores the register.
            ([], [bl(0x3000, 0x4000), ret], false), ([], [b(0x3000, 0x4000)], false),
            ([], [str(19, 31), bl(0x3004, 0x4000), ret], true),
        ]
        for (number, one) in cases.enumerated() {
            let out = cbz(0, 0x1000 - 4 * (long.count + one.first.count))
            let code = try read([(0x1000, keeps), (0x2000, long + one.first + [out, ret]), (0x3000, one.last),
                                 (0x4000, [mov(19, 0), ret])])
            XCTAssertEqual(used(code, 2), one.kept ? [0x1100] : [], "\(number)")
        }
    }

    func testHowFarAFunctionWritesAboveTheStackPointerThatItIsGiven() throws {
        enum Word { case word(UInt32), bl(Int), b(Int, Int) }
        func w(_ words: UInt32...) -> [Word] { words.map { .word($0) } }
        let push: UInt32 = 0xf81f_0ffe, pop: UInt32 = 0xf841_07fe, pair: UInt32 = 0xa9bf_7bfd
        let down = sub(31, 31, 32), up = add(31, 31, 32), by: UInt32 = 0xcb29_63ff  // sub sp, sp, x9
        let x9 = add(9, 31, 0), writes = str(0, 9), over = cbz(1, 8), arg = str(0, 31, 16), x29 = add(29, 31, 0)
        let long = [UInt32](repeating: nop, count: 16), far = SDFrameWrites.far
        let loop = w(ret, str(0, 31, 8), 0xb5ff_ffe1, ret), x10 = add(10, 1, 4), br10: UInt32 = 0xd61f_0140
        let cases: [(functions: [[Word]], above: Int64)] = [
            ([w(arg, ret)], 24), ([w(down, arg, up, ret)], 0), ([w(down, str(0, 31, 32), up, ret)], 8),
            // Above its own push, and in it.
            ([w(push, str(0, 31, 32), pop, ret)], 24), ([w(push, str(0, 31, 8), pop, ret)], 0),
            ([w(pair, x29, str(0, 29, 16), ret)], 8), ([w(pair, x29, str(0, 29, 8), ret)], 0),
            // An address that only one way makes, the higher one of two, and one behind a write-back.
            ([w(down, over, x9, writes, up, ret)], 0), ([w(over, x9, writes, ret)], 8),
            ([w(down, x9, over, add(9, 31, 32), writes, up, ret)], 8),
            ([w(down, x9, 0xf842_052a, writes, up, ret)], 8),
            // One that moves by a register: up, then down by a size.
            ([w(down, x9, 0x4cc2_7120, writes, up, ret)], far), ([w(down, 0x8b2a_63e9, writes, up, ret)], far),
            ([w(down, 0xf829_6be0, up, ret)], far), ([w(down, x9, 0xf829_6800, up, ret)], far),
            ([w(by, arg, ret)], 24), ([w(by, ret)], 0), ([w(down, by, arg, ret)], 0),
            ([w(down, x9, 0xcb0a_1129, writes, up, ret)], 0),
            ([w(down, 0xcb2a_c3e9, writes, up, ret)], far),  // sxtw
            ([w(down, x9, 0xcb09_0149, writes, up, ret)], far),  // sub x9, x10, x9
            // AND of ~15 and of 15, CSEL and CSINC.
            ([w(down, x9, 0x927c_ed29, writes, up, ret)], 0), ([w(down, x9, 0x9240_0d29, writes, up, ret)], far),
            ([w(down, x9, 0x9a81_0129, writes, up, ret)], 0), ([w(down, x9, 0x9a81_0529, writes, up, ret)], far),
            // A loop that moves an address up, and one that moves it down.
            ([w(down, x9, 0xf800_8520, 0xb5ff_ffe1, up, ret)], far),
            ([w(down, x9, 0xf81f_8d20, 0xb5ff_ffe1, up, ret)], 0),
            // An address that a callee is given, or that can be read back.
            ([w(add(0, 31, 16)) + [.bl(1)] + w(ret), w(ret)], far),
            ([w(down, add(0, 31, 16)) + [.bl(1)] + w(up, ret), w(ret)], 0),
            ([w(add(8, 31, 16), str(8, 1), ret)], far), ([w(down, add(8, 31, 16), str(8, 1), up, ret)], 0),
            ([w(add(19, 31, 16)) + [.bl(1)] + w(ret), w(str(0, 19), ret)], far),
            ([w(add(19, 31, 16)) + [.bl(1)] + w(ret), w(ret)], 0),
            // In x9 to x18 as well at a BL or B to a function, not at a BLR; and stored by SWP, CAS, STLXR and CASP.
            ([w(add(9, 31, 16)) + [.bl(1)] + w(ret), w(ret)], far),
            ([w(add(18, 31, 16)) + [.bl(1)] + w(ret), w(ret)], far),
            ([w(add(9, 31, 16), 0xd63f_0100, ret)], 0), ([w(add(8, 31, 16), 0xd63f_0100, ret)], far),
            ([w(down, add(9, 31, 32)) + [.b(1, 0)], w(ret)], far), ([w(down, x9) + [.bl(1)] + w(up, ret), w(ret)], 0),
            ([w(x9, 0xf829_816a, ret)], far), ([w(x9, 0xc8aa_7d69, ret)], far), ([w(x9, 0xc808_fd69, ret)], far),
            ([w(x9, 0x482a_7d68, ret)], far), ([w(down, x9, 0xf829_816a, up, ret)], 0), ([w(x9, 0xf82a_8169, ret)], 0),
            // A load into no register moves the stack pointer all the same: LDR xzr and LDP xzr, x19.
            ([w(push, 0xf841_07ff, str(0, 31, 8), ret)], 16), ([w(push, 0xa8c1_4fff, str(0, 31, 8), ret)], 16),
            // A BR to an address that the function computed leads to the head of a loop, too: BR x10 after ADD, CSEL,
            // MOV from a sum, and behind a load that changes its base; and every BR when an ADR forms an address inside.
            ([w(x10, br10) + loop], 16), ([w(down, x10, br10) + loop], 0),
            ([w(0x9a82_002a, br10) + loop], 16), ([w(br10) + loop], 16),
            ([w(add(9, 1, 4), mov(10, 9), br10) + loop], 16), ([w(ldr(10, 0), over, add(10, 10, 4), br10) + loop], 16),
            ([w(0xf840_054a, br10) + loop], 16), ([w(0x1000_0048, ldr(10, 0), br10) + loop], 16),
            // A known limit: one that was loaded whole, or is an argument, leads to what nothing else leads to.
            ([w(ldr(10, 0), br10) + loop], 0), ([w(0xd61f_0020) + loop], 0),
            ([w(ldr(9, 0), mov(10, 9), 0xdac1_192a, br10) + loop], 0),
            // A refused word in a callee.
            ([[.bl(1)] + w(ret), w(0xd50b_7429, ret)], far), ([w(ret), w(0xd50b_7429, ret)], 0),
            // A callee writes above the frame of its caller, too.
            ([[.bl(1)] + w(ret), w(arg, ret)], 24), ([w(down) + [.bl(1)] + w(up, ret), w(arg, ret)], 0),
            ([w(down) + [.bl(1)] + w(up, ret), w(str(0, 31, 40), ret)], 16),
            ([w(down, up) + [.b(1, 0)], w(arg, ret)], 24), ([w(down) + [.b(1, 0)], w(up, arg, ret)], 24),
            ([w(0xd140_83ff) + [.bl(1)] + w(ret), w(0x8b2a_63e9, writes, ret)], far),
            ([w(by) + [.bl(1)] + w(ret), w(arg, ret)], 24),
            ([w(by) + [.bl(1)] + w(ret), w(down, arg, up, ret)], 0),
            // Functions that call each other, without and with an end to it.
            ([w(push) + [.bl(1)] + w(pop, ret), w(push) + [.bl(0)] + w(pop, ret)], 0),
            ([w(arg, up) + [.bl(1)] + w(ret), [.bl(0)] + w(ret)], far),
            // On into the next function; into a function behind its start; nothing behind the last one.
            ([w(mov(9, 10)), w(arg, ret)], 24), ([w(mov(9, 10), ret), w(arg, ret)], 0), ([w(mov(9, 10))], far),
            ([[.b(1, 1)], w(down, arg, up, ret)], far), ([w(refused, ret)], far),
        ]
        for (number, one) in cases.enumerated() {
            var starts: [UInt64] = [], next: UInt64 = 0x1000
            for function in one.functions {
                starts.append(next)
                next += UInt64(4 * (long.count + function.count))
            }
            let functions = one.functions.enumerated().map { index, words in
                long + words.enumerated().map { position, word in
                    let at = starts[index] + UInt64(4 * (long.count + position))
                    switch word {
                    case .word(let value): return value
                    case .bl(let other): return bl(at, starts[other])
                    case .b(let other, let behind):
                        return b(at, starts[other] + UInt64(behind == 0 ? 0 : 4 * (long.count + behind)))
                    }
                }
            }
            let program = SDProgram(starts: starts, body: { index in
                SDBody(start: starts[index], count: functions[index].count, word: { functions[index][$0] },
                       isData: { _ in false })
            }, stubs: [:], initializers: [], layouts: [:], symbols: [:])
            var work = SMWork()
            XCTAssertEqual(try SDCallLosses().writtenAbove(0, program, &work), one.above, "\(number)")
        }
    }

    func testACallForgetsTheSlotsWhenTheCalleeWritesAboveItsStackPointer() throws {
        let long = [UInt32](repeating: nop, count: 16)
        let main = [adr(8, 0x100), str(8, 31, 16), bl(0x1008, 0x2000), ldr(19, 31, 16), probe(19), ret]
        let keepsLink = [mov(9, 30), bl(0x2044, 0x3000), mov(30, 9), ret]
        let cases: [(first: [UInt32], last: [UInt32], kept: Bool)] = [
            // Functions that keep x30 in a register, and code that stores above its own push.
            (keepsLink, [str(0, 31, 16), ret], false),
            (keepsLink, [sub(31, 31, 32), str(0, 31, 16), add(31, 31, 32), ret], true),
            ([0xf81f_0ffe, str(0, 31, 32), 0xf841_07fe, ret], [ret], false),
            ([0xf81f_0ffe, str(0, 31, 8), 0xf841_07fe, ret], [ret], true),
        ]
        for (number, one) in cases.enumerated() {
            let code = try read([(0x1000, main), (0x2000, long + one.first), (0x3000, long + one.last)])
            XCTAssertEqual(used(code, 4), one.kept ? [0x1100] : [], "\(number)")
        }
    }

    func testAZeroInTheErrorRegister() throws {
        for (value, count) in [(0, nil), (7, 7)] as [(Int, UInt64?)] {
            let words = [movz(21, value), bl(0x1004, 0x9200), adr(0, 0x100), mov(1, 21), bl(0x1010, 0x9100), ret]
            var program = SDProgram(starts: [0x1000], body: { _ in
                SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
            }, stubs: [:])
            program.literalStubs = [0x9100]
            var work = SMWork()
            let code = try SDAddressFlow.read(program, &work)
            XCTAssertEqual(code.literals.map(\.address), [0x1108])
            XCTAssertEqual(code.literals.map(\.count), [count])
        }
    }

    // MARK: Layouts

    func testLayoutsInRegisters() throws {
        let code = try read([(0x1000, [
            adr(1, 0x100), adrp(8, 1), ldr(2, 8, 8), add(2, 2, 64), bl(0x1010, 0x9100), ret, // 0
            adrp(8, 1), ldr(1, 8, 8), add(1, 1, 56), ldr(2, 8, 16), add(2, 2, 64), bl(0x102c, 0x9100), ret, // 6
        ])], layouts: [0x9100: .registers(1...2)], symbols: [0x2008: "$sytWV", 0x2010: "$sSiN"])
        XCTAssertTrue(code.uses.contains(.init(address: 0x1100, by: .layout, from: 0x1010, register: 1)))
        XCTAssertEqual(code.imported, [.init(from: 0x1010, register: 2, slot: 0x2008)])
    }

    func testLayoutArray() throws {
        func call(_ count: UInt32, _ target: UInt64, at: UInt64) -> [UInt32] {
            [sub(31, 31, 32), adr(8, 0x100), adr(9, 0x200), adr(10, 0x300), pair(0xa900_0000, 8, 9, 31, 0),
             str(10, 31, 16), add(3, 31, 0), count, bl(at + 0x20, target), ret]
        }
        // MOVZ x2 and ORR w2, wzr, #2: two elements of three slots.
        let code = try read([(0x1000, call(movz(2, 2), 0x9100, at: 0x1000)),
                             (0x2000, call(0x321f_03e2, 0x9100, at: 0x2000)),
                             // The low 16 bits of 0x10001 say one.
                             (0x3000, call(0x3200_83e2, 0x9200, at: 0x3000))],
                            layouts: [0x9100: .array(low: false), 0x9200: .array(low: true)])
        func layouts(_ from: UInt64) -> [UInt64] { code.uses.filter { $0.from == from && $0.by == .layout }.map(\.address).sorted() }
        XCTAssertEqual(layouts(0x1020), [0x1104, 0x1208])
        XCTAssertEqual(layouts(0x2020), [0x2104, 0x2208])
        XCTAssertEqual(layouts(0x3020), [0x3104])
    }

    // MARK: Static objects

    func testInitializationThroughAHelperAboveAndBelow() throws {
        // The lookup function keeps the type of the reference in x1 at the cell in x0.
        let looks: [UInt32] = [mov(19, 0), ldr(8, 1), length(2, 8), addName(1, 1, 8), bl(0x3010, Self.stub),
                               setBit(0, 0), str(0, 19), bl(0x301c, 0x9200), ret] // two calls: not gone through
        // Gone through by its callers: it initializes what they put in x1 with their x0.
        func helper(_ at: UInt64) -> [UInt32] { [bl(at, 0x9100), ret] }
        func caller(_ at: UInt64, _ reference: Int, _ object: Int, _ target: UInt64) -> [UInt32] {
            [adr(0, 0x100), adr(1, reference), bl(at + 8, 0x3000), adr(1, object), bl(at + 16, target), ret]
        }
        let code = try read([
            (0x800, helper(0x800)), (0x1000, caller(0x1000, 0x200, 0x300, 0x800)), (0x3000, looks),
            (0x4000, caller(0x4000, 0x200, 0x300, 0x8000)),
            // The same object with two references has none.
            (0x5000, caller(0x5000, 0x200, 0x500, 0x800)), (0x6000, caller(0x6000, 0x800, 0x500 - 0x1000, 0x8000)),
            // Without a lookup there is a use and no reference.
            (0x7000, [adr(1, 0x100), bl(0x7004, 0x9100), ret]), (0x8000, helper(0x8000)),
        ], stub: .init(name: 1, length: 2), initializers: [0x9100])
        XCTAssertEqual(code.references, [0x130c: 0x1204, 0x430c: 0x4204])
        XCTAssertTrue(code.uses.contains(.init(address: 0x130c, by: .initialized, from: 0x800, register: 1)))
        XCTAssertTrue(code.uses.contains(.init(address: 0x430c, by: .initialized, from: 0x8000, register: 1)))
        XCTAssertTrue(code.uses.contains(.init(address: 0x550c, by: .initialized, from: 0x800, register: 1)))
        XCTAssertTrue(code.uses.contains(.init(address: 0x7100, by: .initialized, from: 0x7004, register: 1)))
    }

    // MARK: Order

    func testJoinsAndLoop() throws {
        let code = try read([(0x1000, [
            adr(8, 0x100), adr(14, 0x100), cbz(0, 12), adr(8, 0x200), nop, // 0
            probe(8), probe(14),                                           // 5: join at 0x1014
            adr(10, 0x100), probe(10), add(10, 10, 8), cbz(0, -8), ret,    // 7: loop
        ])])
        XCTAssertEqual(used(code, 5), [])
        XCTAssertEqual(used(code, 6), [0x1104])
        XCTAssertEqual(used(code, 8), [])
    }

    func testUnreachedAndData() throws {
        let code = try read([(0x1000, [
            adr(8, 0x100), br, probe(8), adr(10, 0x100), probe(10), ret, // 0
            adr(11, 0x100), 0, probe(11),                                // 6: a data word
        ])], data: [0x101c])
        XCTAssertEqual(used(code, 2), [])
        XCTAssertEqual(used(code, 4), [0x110c])
        XCTAssertEqual(used(code, 8), [])
        XCTAssertEqual(code.data, 1)
    }

    // MARK: Calls

    func testShortAndLongCallees() throws {
        let code = try read([
            (0x1000, [bl(0x1000, 0x2000), probe(19), adr(19, 0), adr(20, 0), adr(8, 0),
                      bl(0x1014, 0x3000), probe(19), probe(20), probe(8), ret]),
            (0x2000, [adr(19, 0), ret]),
            // Two calls: not gone through. x20 is saved, x19 is not.
            (0x3000, [str(20, 31), mov(19, 0), mov(20, 0), bl(0x300c, 0x4000), bl(0x3010, 0x4000), ret]),
        ])
        XCTAssertEqual(used(code, 1), [0x2000])
        XCTAssertEqual(used(code, 6), [])
        XCTAssertEqual(used(code, 7), [0x100c])
        XCTAssertEqual(used(code, 8), [])
    }

    func testRolesThroughTwoLevels() throws {
        // x0 is the cell, x1 the reference; the stub takes the name in x1 and the length in x2.
        let looks: [UInt32] = [mov(19, 0), ldr(8, 1), length(2, 8), addName(1, 1, 8), bl(0x2010, Self.stub),
                               setBit(0, 0), str(0, 19), bl(0x201c, 0x8000), ret]
        // The same with the two arguments exchanged, and again.
        let second: [UInt32] = [mov(8, 0), mov(0, 1), mov(1, 8), bl(0x300c, 0x2000), bl(0x3010, 0x8000), ret]
        let third: [UInt32] = [bl(0x4000, 0x3000), bl(0x4004, 0x8000), ret]
        let top: [UInt32] = [adr(0, 0x100), adr(1, 0x200), bl(0x1008, 0x4000), ret]
        let code = try read([(0x1000, top), (0x2000, looks), (0x3000, second), (0x4000, third)],
                            stub: .init(name: 1, length: 2))
        XCTAssertEqual(code.lookupFunctions, 3)
        XCTAssertEqual(code.lookups, [.init(site: 0x1008, cell: 0x1204, reference: 0x1100)])
        XCTAssertTrue(code.uses.contains(.init(address: 0x1204, by: .cell, from: 0x1008, register: 1)))
        XCTAssertTrue(code.uses.contains(.init(address: 0x1100, by: .reference, from: 0x1008, register: 0)))
    }
}
