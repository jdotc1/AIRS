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

    private func read(_ functions: [(UInt64, [UInt32])], stub: SDStubArguments = .init(name: 0, length: 1),
                      data: Set<UInt64> = []) throws -> SDCode {
        let program = SDProgram(starts: functions.map(\.0), body: { index in
            let (start, words) = functions[index]
            return SDBody(start: start, count: words.count, word: { words[$0] },
                          isData: { data.contains(start + UInt64($0 * 4)) })
        }, stubs: [Self.stub: stub])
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
