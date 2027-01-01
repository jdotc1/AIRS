import Foundation
import XCTest
@testable import AIRSCore

/// Contract 8.10: words written by hand for each rule that can produce a wrong statement, and the two programs
/// whose places the compiler's truth states.
final class SwiftViewTreeSlotsTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-view-trees")

    // MARK: Words written by hand

    /// The words of the function at 0x1000, written one call or instruction at a time.
    private struct Function {
        var words: [UInt32] = []
        var places: [UInt64] = []
        var next: UInt64 { 0x1000 + UInt64(words.count) * 4 }

        mutating func emit(_ more: UInt32...) { words += more }
        private func relative(_ to: UInt64) -> UInt32 {
            UInt32(truncatingIfNeeded: (Int64(to) - Int64(next)) / 4) & 0x3ff_ffff
        }
        mutating func call(_ to: UInt64) { words.append(0x9400_0000 | relative(to)) }
        mutating func branch(_ to: UInt64) { words.append(0x1400_0000 | relative(to)) }
        /// cbz x1, to
        mutating func branchIf(_ to: UInt64) { words.append(0xb400_0001 | (relative(to) & 0x7_ffff) << 5) }
        mutating func place() { places.append(next); call(0x6000) }
        /// The result in x22, the metadata of T in x19 and of (T, T) in x20, a tuple base in x21.
        static func tuple() -> Function {
            var f = Function()
            f.emit(0xd103_03ff, mov(22, 8))  // sub sp, sp, #0xc0
            f.call(0x2000); f.emit(mov(19, 0))
            f.call(0x2000); f.emit(mov(2, 0), mov(1, 19))
            f.call(0x5000); f.emit(mov(20, 0), 0x9100_83f5)  // add x21, sp, #0x20
            f.base()
            return f
        }
        /// The add that makes x21 a tuple base.
        mutating func base() { emit(ldrsw(9, 20, 0x30), add(26, 21, 9)) }
        /// A buffer of its own in `register`: sub xN, sp, x9.
        mutating func buffer(_ register: Int) { emit(0xcb29_63e0 | UInt32(register)) }
        /// A place that gives its value to a buffer in `register`. x0 is what the witness before gave back.
        mutating func build(_ register: Int) { buffer(register); emit(mov(8, register), mov(0, 31)); place() }
        /// The value witness at `slot` of the metadata in `metadata`.
        mutating func witness(_ slot: Int, from: Int, to: Int, metadata: Int) {
            emit(0xf85f_8000 | UInt32(metadata) << 5 | 10, 0xf940_0000 | UInt32(slot / 8) << 10 | 10 << 5 | 11,
                 mov(0, to), mov(1, from), mov(2, metadata), 0xd63f_0160)
        }
        /// A place, built aside and taken into the tuple at the offset that the metadata has at `offset`.
        mutating func element(_ offset: Int? = nil) {
            build(24)
            if let offset { emit(ldrsw(9, 20, offset), add(25, 21, 9)) } else { emit(mov(25, 21)) }
            witness(0x20, from: 24, to: 25, metadata: 19)
        }
        /// The whole tuple taken into the result: a consumption.
        mutating func consume() { witness(0x20, from: 21, to: 22, metadata: 20) }
    }

    private static func ldrsw(_ rt: Int, _ rn: Int, _ offset: Int) -> UInt32 {
        0xb980_0000 | UInt32(offset / 4) << 10 | UInt32(rn) << 5 | UInt32(rt)
    }
    private static func add(_ rd: Int, _ rn: Int, _ rm: Int) -> UInt32 {
        0x8b00_0000 | UInt32(rm) << 16 | UInt32(rn) << 5 | UInt32(rd)
    }
    private static func mov(_ rd: Int, _ rm: Int) -> UInt32 { 0xaa00_03e0 | UInt32(rm) << 16 | UInt32(rd) }
    private static let ret: UInt32 = 0xd65f_03c0

    private static let initializer = SwiftViewTreeInitializers.table.split(separator: "\n")[0]
        .split(separator: " ")[0].description
    private static let modifier = SwiftViewTreeModifiers.table.split(separator: "\n")[0]
        .drop { $0 == " " }.description

    /// What each place states: `slot 1 (T, T) T`, `result`, or the reason, then the path.
    private func outcomes(_ function: Function, through: [UInt32] = []) throws -> [String] {
        // A second accessor, of a struct with one generic parameter: it takes x0 and x1. It is not straight.
        let generic: [UInt32] = [0xb400_0040, Self.ret, Self.ret]
        let functions: [(UInt64, [UInt32])] = [(0x1000, function.words), (0x2000, [Self.ret]), (0x3000, generic),
                                              (0x4000, through + [Self.ret])]
        let program = SDProgram(starts: functions.map(\.0), body: { index in
            let (start, words) = functions[index]
            return SDBody(start: start, count: words.count, word: { words[$0] }, isData: { _ in false })
        }, stubs: [:])
        var type = SwiftMetadataType(address: 0x100, kind: "struct", name: "T", section: "", flags: 0)
        type.accessor = 0x2000
        var box = SwiftMetadataType(address: 0x200, kind: "struct", name: "U", section: "", flags: 0x80)
        box.accessor = 0x3000
        box.generic = SwiftMetadataGeneric(parameters: [.init(name: "A", kind: "type", key: true)],
                                           requirements: [], conditionalProtocols: [])
        let stubs: [UInt64: String] = [
            0x5000: "swift_getTupleTypeMetadata2", 0x5004: "swift_getWitnessTable", 0x5008: "swift_retain",
            0x500c: "objc_msgSend", 0x5014: "swift_getTupleTypeMetadata", 0x5018: "_bzero", 0x501c: "___chkstk_darwin", 0x5020: Self.thinSymbol,
            0x5010: "_$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC", 0x6000: Self.initializer, 0x7000: Self.modifier,
        ]
        let bytes = try Data(contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho"))
        var read = try SwiftFunctionMapReader().readResolving(Array(bytes))
        var result = try SwiftViewTreesReader().read(Array(bytes))
        let mark = result.rows.count
        let template = try XCTUnwrap(result.rows.first { $0.kind == "action" })
        for place in function.places {
            var row = template
            row.evidence = ["call:0x" + String(place, radix: 16), "symbol:" + Self.initializer, "function:0x1000"]
            result.rows.append(row)
        }
        try SwiftViewTreeSlots.apply(to: &result, from: mark, program: program, stubs: stubs, types: [type, box],
                                     &read.resolver)
        return result.rows[mark...].map { row in
            guard let flow = row.flow else { return "nothing" }
            if case .string(let reason) = flow.value {
                XCTAssertEqual(reason, "notProven")
                return row.flowDetail ?? "nothing"
            }
            var fields: [String: SMJSON] = [:]
            if case .object(let object) = flow.value { fields = object }
            var parts = [flow.key]
            if flow.key == "result" { return "result" }
            if case .integer(let element) = fields["element"] { parts.append(String(element)) }
            if case .string(let type) = fields["elementType"] { parts.append(type) }
            if case .array(let path) = fields["path"], !path.isEmpty { parts.append("modified \(path.count)") }
            return parts.joined(separator: " ")
        }
    }

    func testElementsOfATuple() throws {
        var f = Function.tuple()
        f.element(); f.element(0x30); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0", "slot 1"])
        // A word of the metadata that is no offset of an element.
        f = .tuple()
        f.element(); f.element(0x30); f.element(0x38); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0", "slot 1", "notATupleElement"])
        // No consumption: nothing but the flow's own end.
        f = .tuple()
        f.element(); f.element(0x30); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["notATupleElement", "notATupleElement"])
        // Built in place, the second element's address reaches the first.
        f = .tuple()
        f.emit(Self.mov(8, 21)); f.place(); f.emit(Self.mov(8, 26)); f.place(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall", "slot 1"])
    }

    func testSecondWriteAndSpentBases() throws {
        // Element 0 twice: the base is spent, and no value of it is an element.
        var f = Function.tuple()
        f.element(); f.element(0x30); f.element(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["writtenOver", "writtenOver", "notATupleElement"])
        // Taken from: the values written after it are no elements.
        f = .tuple()
        f.element(); f.element(0x30); f.consume(); f.element(); f.element(0x30); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0", "slot 1", "notATupleElement", "notATupleElement"])
    }

    func testCallees() throws {
        // A listed callee that receives the base without the metadata, and one on no list.
        for stub in [UInt64(0x5004), 0x500c] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(0, 21), Self.mov(1, 31), Self.mov(2, 31)); f.call(stub)
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), ["usedByCall"], "\(stub)")
        }
        // With its metadata the tuple is consumed first.
        var f = Function.tuple()
        f.element(); f.element(0x30); f.emit(Self.mov(0, 21), Self.mov(1, 20)); f.call(0x5004); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0", "slot 1"])
    }

    func testTitleInitializerIsListed() throws {
        // x0 and x1 are received, x2 is not.
        for (register, expected) in [(1, "usedByCall"), (2, "slot 0")] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(0, 31), Self.mov(1, 31), Self.mov(register, 21)); f.call(0x5010)
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(register)")
        }
    }

    func testGenericAccessor() throws {
        // Its two registers are received, x2 is not; a callee on no list receives x2 too.
        for (register, expected) in [(1, "usedByCall"), (2, "slot 0")] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(0, 31), Self.mov(1, 31), Self.mov(register, 21)); f.call(0x3000)
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(register)")
        }
    }

    func testWhatACallMayHaveWritten() throws {
        // str x20, [sp, #0x40]; a callee receives sp+0x38 or sp+0x50; ldr x20, [sp, #0x40]. A cell that the callee
        // may have written reads as nothing, so the take is found in no table and is a callee on no list.
        for (received, expected) in [(0x38, "usedByCall"), (0x50, "slot 0")] {
            var f = Function.tuple()
            f.emit(0xf900_23f4, 0x9100_03e0 | UInt32(received) << 10, Self.mov(1, 31)); f.call(0x5010)
            f.emit(Self.mov(20, 31), 0xf940_23f4); f.element(); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(received)")
        }
        // The address that stood there still counts as received: str x24, [sp, #0x40], then two calls with sp+0x38.
        var f = Function.tuple()
        f.buffer(24); f.emit(0xf900_23f8, 0x9100_e3e0, Self.mov(1, 31)); f.call(0x5010)
        f.emit(Self.mov(8, 24), Self.mov(0, 31)); f.place()
        f.emit(0x9100_e3e0, Self.mov(1, 31)); f.call(0x5010)
        f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall"])
    }

    func testAnAddressInAWordThatIsNotModelled() throws {
        // and x9, x21, x9; mov w9, w21; fmov d0, x21; then str w21, [sp, #0x60], a store, and cmp x21, x9, which writes flags.
        // msr tpidr_el0, x21 and ucvtf d0, x21, #1 as well.
        for (word, expected) in [(UInt32(0x8a09_02a9), "usedByCall"), (0x2a15_03e9, "usedByCall"),
                                 (0xd51b_d055, "usedByCall"), (0x9e43_fea0, "usedByCall"),
                                 (0x9e67_02a0, "usedByCall"), (0xb900_63f5, "slot 0"), (0xeb09_02bf, "slot 0"), (0x6940_26a8, "slot 0"), (0x7828_6aa9, "usedByCall"), (0x7868_6aa9, "slot 0")] {
            var f = Function.tuple()
            f.element(); f.emit(word); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], String(word, radix: 16))
        }
        // What arrives afterwards does not count either.
        var f = Function.tuple()
        f.emit(0x8a09_02a9); f.element(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall"])
    }

    /// Each form of load and store, with x12 = x21 + 0x40 as its base, w10 as its register and nothing known in
    /// x9: whether it makes the region of x12 unsafe.
    func testWhichFormsOfLoadAndStoreMakeARegionUnsafe() throws {
        let forms: [(UInt32, String, Bool)] = [
            (0x3940018a, "LDRB [x12]", false),
            (0x3900018a, "STRB [x12]", false),
            (0x3980018a, "LDRSB x [x12]", false),
            (0x39c0018a, "LDRSB w [x12]", false),
            (0x7940018a, "LDRH [x12]", false),
            (0x7900018a, "STRH [x12]", false),
            (0x7980018a, "LDRSH x [x12]", false),
            (0x79c0018a, "LDRSH w [x12]", false),
            (0xb940018a, "LDR w [x12]", false),
            (0xb900018a, "STR w [x12]", false),
            (0xb980018a, "LDRSW [x12]", false),
            (0xf940018a, "LDR x [x12]", false),
            (0xf900018a, "STR x [x12]", false),
            (0x3d40018a, "LDR b [x12]", false),
            (0x3d00018a, "STR b [x12]", false),
            (0x7d40018a, "LDR h [x12]", false),
            (0x7d00018a, "STR h [x12]", false),
            (0xbd40018a, "LDR s [x12]", false),
            (0xbd00018a, "STR s [x12]", false),
            (0xfd40018a, "LDR d [x12]", false),
            (0xfd00018a, "STR d [x12]", false),
            (0x3dc0018a, "LDR q [x12]", false),
            (0x3d80018a, "STR q [x12]", false),
            (0xf840018a, "LDUR x", false),
            (0xf800018a, "STUR x", false),
            (0xb840018a, "LDUR w", false),
            (0xb800018a, "STUR w", false),
            (0xb880018a, "LDURSW", false),
            (0x3880018a, "LDURSB x", false),
            (0x3cc0018a, "LDUR q", false),
            (0x3c80018a, "STUR q", false),
            (0xf840858a, "LDR x post", false),
            (0xf800858a, "STR x post", false),
            (0xf8408d8a, "LDR x pre", false),
            (0xf8008d8a, "STR x pre", false),
            (0xb880858a, "LDRSW post", false),
            (0xf869698a, "LDR x [x12,x9]", false),
            (0x3869698a, "LDRB [x12,x9]", false),
            (0x3ce9698a, "LDR q [x12,x9]", false),
            (0xb8a9698a, "LDRSW [x12,x9]", false),
            (0xf869798a, "LDR x [x12,x9,lsl #3]", false),
            (0xf869c98a, "LDR x [x12,w9,sxtw]", false),
            (0xf829698a, "STR x [x12,x9]", true),
            (0x3829698a, "STRB [x12,x9]", true),
            (0x3ca9698a, "STR q [x12,x9]", true),
            (0xf829798a, "STR x [x12,x9,lsl #3]", true),
            (0xf829c98a, "STR x [x12,w9,sxtw]", true),
            (0x1800004a, "LDR w literal", false),
            (0x5800004a, "LDR x literal", false),
            (0x9800004a, "LDRSW literal", false),
            (0x1c00004a, "LDR s literal", false),
            (0x5c00004a, "LDR d literal", false),
            (0x9c00004a, "LDR q literal", false),
            (0xa9402d8a, "LDP x", false),
            (0xa9002d8a, "STP x", false),
            (0x29402d8a, "LDP w", false),
            (0x29002d8a, "STP w", false),
            (0x69402d8a, "LDPSW", false),
            (0xa9c0ad8a, "LDP x pre", false),
            (0xa980ad8a, "STP x pre", false),
            (0xa8c0ad8a, "LDP x post", false),
            (0xa880ad8a, "STP x post", false),
            (0xad402d8a, "LDP q", false),
            (0xad002d8a, "STP q", false),
            (0x6d402d8a, "LDP d", false),
            (0x6d002d8a, "STP d", false),
            (0x2d402d8a, "LDP s", false),
            (0xc85f7d8a, "LDXR", true),
            (0xc80b7d8a, "STXR", true),
            (0xc87f2d8a, "LDXP", true),
            (0xc85ffd8a, "LDAXR", true),
            (0xc80bfd8a, "STLXR", true),
            (0xc8dffd8a, "LDAR", true),
            (0xc89ffd8a, "STLR", true),
            (0xc8df7d8a, "LDLAR", true),
            (0xf8bfc18a, "LDAPR", true),
            (0xd940018a, "LDAPUR", true),
            (0xd900018a, "STLUR", true),
            (0xf829018a, "LDADD", true),
            (0xf8e9018a, "LDADDAL", true),
            (0xf829818a, "SWP", true),
            (0xc8a97d8a, "CAS", true),
            (0x48287d8a, "CASP", true),
            (0x4c40718a, "LD1 {v10.16b}", true),
            (0x4c00718a, "ST1 {v10.16b}", true),
            (0x4cdf718a, "LD1 post", true),
            (0x4c40018a, "LD4", true),
            (0x4d40c18a, "LD1R", true),
            (0x0d40018a, "LD1 {v10.b}[0]", true),
            (0xa8402d8a, "LDNP", true),
            (0xa8002d8a, "STNP", true),
            (0xf840098a, "LDTR", true),
            (0xf800098a, "STTR", true),
            (0xf820058a, "LDRAA", true),
            (0x69002d8a, "STGP", true),
            (0xf9800180, "PRFM [x12]", false),
            (0xf8a96980, "PRFM [x12,x9]", false),
            (0xf8800180, "PRFUM [x12]", false),
            (0xd8000040, "PRFM literal", false),
            (0xd50b742c, "DC ZVA x12", true),
        ]
        for (word, form, unsafe) in forms {
            var f = Function.tuple()
            f.element(); f.emit(0x9101_02ac, word); f.consume(); f.emit(Self.ret)
            let found = try outcomes(f)
            XCTAssertEqual(found, [unsafe ? "usedByCall" : "slot 0"], form)
            print("FORM", String(format: "%08x", word), found, form)
        }
    }

    func testWhatABodyThatIsReadThroughSaves() throws {
        func bl(_ position: Int, _ to: UInt64) -> UInt32 {
            0x9400_0000 | UInt32(truncatingIfNeeded: (Int64(to) - 0x4000 - Int64(position) * 4) / 4) & 0x3ff_ffff
        }
        // sub sp, #0x40; stp x20, x19, [sp, #place]; a call; ldp; add sp, #0x40.
        func body(_ place: Int, _ callee: UInt64, reload: Bool = true) -> [UInt32] {
            let save = 0xa900_4ff4 | UInt32(place / 8) << 15
            return [0xd101_03ff, save, bl(2, callee), reload ? save | 1 << 22 : 0xd503_201f, 0x9101_03ff]
        }
        // F keeps the address of its tuple in x19 and calls with sp in a buffer of its own.
        var f = Function.tuple()
        f.element(); f.emit(Self.mov(19, 21), 0xcb29_63e9, 0x9100_013f, Self.mov(0, 31)); f.call(0x4000)
        f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f, through: body(0x30, 0x5008)), ["slot 0"])
        // Not loaded again: the store is one to a cell outside the frame.
        XCTAssertEqual(try outcomes(f, through: body(0x30, 0x5008, reload: false)), ["usedByCall"])
        // A word that is not modelled in the body cancels the rule: ldar x10, [x12].
        var cancelled = body(0x30, 0x5008)
        cancelled.insert(0xc8df_fd8a, at: 3)
        XCTAssertEqual(try outcomes(f, through: cancelled), ["usedByCall"])
        // In the 8 cells at the sp of an import, a saved register is no argument.
        XCTAssertEqual(try outcomes(f, through: body(0, 0x500c)), ["slot 0"])
    }

    func testANarrowStoreIntoTheMiddleOfACell() throws {
        // str x21, [sp, #0x60]; strb wzr, [sp, #byte]; ldr x21, [sp, #0x60].
        for (byte, kept) in [(UInt32(0x64), false), (0x67, false), (0x68, true), (0x5f, true)] {
            var f = Function.tuple()
            f.emit(0xf900_33f5, 0x3900_03ff | byte << 10, 0xf940_33f5); f.element(); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f) == ["slot 0"], kept, String(byte, radix: 16))
        }
    }

    func testAnElementThatTheTupleHasNot() throws {
        var f = Function.tuple()
        f.element(); f.element(0x50); f.consume(); f.emit(Self.ret)  // element 3 of two
        XCTAssertEqual(try outcomes(f), ["notATupleElement", "notATupleElement"])
    }

    func testACopyToNoAddress() throws {
        var f = Function.tuple()
        f.build(24); f.emit(Self.mov(22, 31)); f.witness(0x10, from: 24, to: 22, metadata: 19)
        f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall"])
    }

    func testModifiers() throws {
        for (kept, expected) in [(true, "slot 0 modified 1"), (false, "usedByCall")] {
            var f = Function.tuple()
            f.build(24); f.buffer(27)
            f.emit(Self.mov(23, 20), Self.mov(20, 24), Self.mov(8, kept ? 27 : 31))
            f.call(0x7000); f.emit(Self.mov(20, 23))
            f.witness(0x20, from: kept ? 27 : 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            // Without the address of the result in x8 it is a callee on no list.
            XCTAssertEqual(try outcomes(f), [expected], "\(kept)")
        }
    }

    func testCopyAndTake() throws {
        for (slot, expected) in [(0x10, "slot 0"), (0x20, "slot 0"), (0x8, "notATupleElement")] {
            var f = Function.tuple()
            f.build(24); f.witness(slot, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(slot)")
        }
    }

    func testPathsThatMeet() throws {
        // One path writes over the value: cbz x0 over a second place at the same address.
        var f = Function.tuple()
        f.build(24); f.emit(0xb400_0060, Self.mov(8, 24)); f.place()
        f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
        // Contract 8.12: on the paths that do not run the second place, its value starts element 0.
        XCTAssertEqual(try outcomes(f), ["usedByCall", "slot 0"])
        // One path spends the base: what arrives after the paths meet is no element.
        f = .tuple()
        f.emit(0xb400_00e0); f.consume(); f.element(); f.consume(); f.emit(Self.ret)  // cbz over the take
        XCTAssertEqual(try outcomes(f), ["notATupleElement"])
    }

    /// The address of a buffer with a region of its own is at sp+72; the address of the frame goes outside or not.
    func testWhatACellOfAnUnsafeRegionPointsTo() throws {
        let keep: UInt32 = 0xf900_27f8, outside: [UInt32] = [0x9100_03e9, 0xf900_0329]  // str x24; mov x9, sp; str x9, [x25]
        for (words, expected) in [([keep] + outside, "usedByCall"), (outside + [keep], "usedByCall"), ([keep], "slot 0")] {
            var f = Function.tuple()
            f.emit(Self.mov(21, 22)); f.base(); f.buffer(24)
            for word in words { f.emit(word) }
            f.emit(Self.mov(8, 24), Self.mov(0, 31)); f.place()
            f.emit(Self.mov(8, 31), Self.mov(0, 31)); f.call(0x500c)
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected])
        }
    }

    /// sub x24, sp, x9, uxtx without and with a shift; uxtw gives no buffer.
    func testABufferMadeFromTheStackPointer() throws {
        for (word, expected) in [(0xcb29_63f8, "slot 0"), (0xcb29_6ff8, "slot 0"), (0xcb29_43f8, "resultNotFollowed")]
            as [(UInt32, String)] {
            var f = Function.tuple()
            f.emit(Self.mov(21, 22)); f.base(); f.emit(word, Self.mov(8, 24), Self.mov(0, 31)); f.place()
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], String(word, radix: 16))
        }
    }

    /// x23 and x24 are sp; then sub sp, sp, x9, uxtx and mov x24, sp, or a SUBS that writes x24.
    func testWhatASubMakesAnAddressOfItsOwn() throws {
        for words in [[0xcb29_63ff, 0x9100_03f8], [0xeb29_63f8], [0xeb09_02f8]] as [[UInt32]] {
            var f = Function.tuple()
            f.emit(0x9100_03f7, 0x9100_03f8)
            for word in words { f.emit(word) }
            f.emit(Self.mov(8, 24), Self.mov(0, 31)); f.place()
            f.emit(Self.mov(8, 23), Self.mov(0, 31)); f.place()
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            // At the same address the second one would have written over the first.
            XCTAssertEqual(try outcomes(f), ["slot 0", "notATupleElement"], String(words[0], radix: 16))
        }
    }

    /// A value at the start of the result region and one at another place of it.
    func testASecondValueInTheResultRegion() throws {
        var f = Function.tuple()
        f.emit(Self.mov(8, 22)); f.place()
        f.build(24); f.emit(0x9100_42d9)  // add x25, x22, #16
        f.witness(0x20, from: 24, to: 25, metadata: 19); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["notATupleElement", "notATupleElement"])
    }

    func testResultAndTheFinalBranch() throws {
        var f = Function()
        f.place(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["result"])
        // One exit without it.
        f = Function()
        f.emit(0xb400_0040); f.place(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["unlikeOnPaths"])
        // A tuple built in the result region is consumed at a return, and at a final B only when x8 holds it.
        for (kept, expected) in [(true, "slot 0"), (false, "notATupleElement")] {
            var f = Function.tuple()
            f.emit(Self.mov(21, 22)); f.base(); f.element()
            f.emit(Self.mov(8, kept ? 22 : 31))
            f.branch(0x5008)
            XCTAssertEqual(try outcomes(f), [expected], "\(kept)")
        }
    }

    func testARegionThatIsSharedOrDynamic() throws {
        // sub x21, x22, x9 where x22 is not in the frame gives nothing: the place has no address to start at.
        var f = Function()
        f.emit(0xcb09_0015); f.emit(Self.mov(8, 21)); f.place(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["resultNotFollowed"])
    }

    /// §8.5: what a function of the image that is not read through writes and does not save is lost.
    func testARegisterThatACalleeWritesIsLost() throws {
        let skip: UInt32 = 0xb400_0040, write = Self.mov(21, 0)  // cbz x0 over the write of x21
        var f = Function.tuple()
        f.emit(Self.mov(0, 31)); f.call(0x4000); f.element(); f.consume(); f.emit(Self.ret)
        // Before this rule the place was stated as element 0 of the tuple that x21 no longer names.
        XCTAssertEqual(try outcomes(f, through: [skip, write]), ["usedByCall"])
        // str x21, [sp, #-16]! and ldr x21, [sp], #16 around it.
        XCTAssertEqual(try outcomes(f, through: [0xf81f_0ff5, skip, write, 0xf841_07f5]), ["slot 0"])
    }

    /// §8.5: what such a function, or one that it calls, reads and does not save is received.
    func testARegisterThatACalleeReadsIsReceived() throws {
        let skip: UInt32 = 0xb400_0040, store: UInt32 = 0xf900_02bf  // cbz x0 over str xzr, [x21]
        let save: UInt32 = 0xf81f_0ff5, back: UInt32 = 0xf841_07f5  // str x21, [sp, #-16]!; ldr x21, [sp], #16
        var f = Function.tuple()
        f.element(); f.emit(Self.mov(0, 31)); f.call(0x4000); f.consume(); f.emit(Self.ret)
        // Before this rule the place was stated as element 0, though the callee wrote over it.
        for words in [[skip, store], [skip, 0xf900_02b5], [skip, 0xd61f_02a0]] {  // str x21, [x21]; br x21
            XCTAssertEqual(try outcomes(f, through: words), ["usedByCall"], String(words[1], radix: 16))
        }
        XCTAssertEqual(try outcomes(f, through: [save, skip, store, back]), ["slot 0"])
        XCTAssertEqual(try outcomes(f, through: [skip, 0xf900_005f]), ["slot 0"])  // str xzr, [x2]
    }

    /// The buffer with the value is at sp, and x29 is sp+32.
    func testAStoreThroughTheFramePointerWritesTheCallersFrame() throws {
        let skip: UInt32 = 0xb400_0040, store: UInt32 = 0xf81e_03bf  // cbz x0 over stur xzr, [x29, #-32]
        var f = Function.tuple()
        f.emit(0x9100_83fd, 0x9100_03f8, Self.mov(8, 24), Self.mov(0, 31)); f.place()
        f.emit(Self.mov(8, 31), Self.mov(0, 31)); f.call(0x4000)
        f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f, through: [skip, store]), ["usedByCall"])
        XCTAssertEqual(try outcomes(f, through: [0xa9bf_7bfd, skip, store, 0xa8c1_7bfd]), ["slot 0"])
    }

    func testAStoreAtSPWithoutAFrameWritesTheCallers() throws {
        let skip: UInt32 = 0xb400_0040, store: UInt32 = 0xf900_13e0  // cbz x0 over str x0, [sp, #0x20]
        var f = Function.tuple()
        f.element(); f.emit(Self.mov(0, 31)); f.call(0x4000); f.consume(); f.emit(Self.ret)
        // Before this rule the place was stated as element 0, though the callee wrote over it.
        XCTAssertEqual(try outcomes(f, through: [skip, store]), ["usedByCall"])
        // sub sp, sp, #0x40 and add sp, sp, #0x40 around it.
        XCTAssertEqual(try outcomes(f, through: [0xd101_03ff, skip, store, 0x9101_03ff]), ["slot 0"])
    }

    /// The number of elements in x21 over a call: with 1 the second element is none; a zero is no number.
    func testAZeroInTheErrorRegister() throws {
        for (count, expected) in [(UInt32(0), "slot 1"), (1, "notATupleElement"), (2, "slot 1")] {
            var f = Function()
            f.emit(0xd103_03ff, Self.mov(22, 8)); f.call(0x2000); f.emit(Self.mov(19, 0), 0xd280_0015 | count << 5)
            f.call(0x500c); f.emit(Self.mov(1, 21)); f.call(0x5014); f.emit(Self.mov(20, 0), 0x9100_83f5)
            f.base(); f.element(0x30); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(count)")
        }
    }

    func testWaysOutOfTheFunction() throws {
        // Before these rules each was stated as the result, though one path leaves without it.
        var f = Function()
        f.branchIf(0x4000); f.place(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["notATupleElement"])
        f = Function()
        f.place(); f.emit(0xb400_0040, Self.ret, Self.mov(9, 9))  // cbz x0 to a last word that runs on
        XCTAssertEqual(try outcomes(f), ["notATupleElement"])
        // A branch inside the function, and a call as the last word, which does not come back.
        f = Function()
        f.branchIf(0x1008); f.emit(Self.mov(9, 9)); f.place(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["result"])
        f = Function()
        f.place(); f.emit(0xb400_0040, Self.ret); f.call(0x500c)
        XCTAssertEqual(try outcomes(f), ["result"])
    }

    func testLostAddresses() throws {
        let store: UInt32 = 0xf900_02ff  // str xzr, [x23]
        // x23 is the first element's address on one path and the second's on the other: cbz x1; b.
        func joined(_ first: Int, _ second: Int, _ more: [UInt32]) throws -> [String] {
            var f = Function.tuple()
            f.buffer(27); f.buffer(28); f.element()
            f.emit(0xb400_0061, Self.mov(23, first), 0x1400_0002, Self.mov(23, second))
            f.words += more
            f.consume(); f.emit(Self.ret)
            return try outcomes(f)
        }
        // Before this rule the place was stated, though one path wrote over it.
        XCTAssertEqual(try joined(21, 26, [store]), ["usedByCall"])
        XCTAssertEqual(try joined(27, 28, [store]), ["slot 0"])
        // add x23, x23, x9: still an address there, which makes nothing unsafe.
        XCTAssertEqual(try joined(21, 26, [Self.add(23, 23, 9)]), ["slot 0"])
        // str x24, [sp, #0x40]; a call that is given sp+0x38; then ldr x23, [sp, #0x40].
        for (more, expected) in [([store], "usedByCall"), ([], "slot 0")] {
            var f = Function.tuple()
            f.buffer(24); f.emit(0xf900_23f8, 0x9100_e3e0, Self.mov(1, 31)); f.call(0x5010)
            f.emit(Self.mov(8, 24), Self.mov(0, 31)); f.place(); f.emit(0xf940_23f7)
            f.words += more
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected])
        }
    }

    func testLoadsThatAreNotFollowed() throws {
        // The place's address at sp+0x40, a copy at sp+0x50, a call that is given sp+0x50.
        let copies: [([UInt32], String)] = [
            ([0x3dc0_13e0, 0x3d80_17e0], "usedByCall"),                             // q0
            ([0xb940_43e9, 0xb940_47ea, 0xb900_53e9, 0xb900_57ea], "usedByCall"),   // w9 and w10
            ([0xf940_23e9, 0xf900_2be9], "usedByCall"),                             // x9, which is followed
            ([0x3dc0_1be0, 0x3d80_17e0], "slot 0"),                               // q0 from sp+0x60
        ]
        for (copy, expected) in copies {
            var f = Function.tuple()
            f.buffer(24); f.emit(0xf900_23f8, Self.mov(8, 24), Self.mov(0, 31)); f.place()
            f.words += copy
            f.emit(0x9101_43e0, Self.mov(1, 31)); f.call(0x5010)
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], String(copy[0], radix: 16))
        }
    }

    func testAWholeValueEndsWhatLiesInsideIt() throws {
        // A take of the pair, and of its first element, from an address that is not known.
        // An accessor gives no name, so neither is known to be the first element's type.
        for (metadata, expected) in [(20, "writtenOver"), (19, "writtenOver")] {
            var f = Function.tuple()
            f.element(0x30); f.witness(0x28, from: 27, to: 21, metadata: metadata); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(metadata)")
        }
    }

    func testAnAddressStoredOutsideReachesWhatComesLater() throws {
        // str x24, [x27]; str x24, [sp, #0x60]; str q24, [x27], a vector register: then the place, and a call with x27.
        for (store, expected) in [(UInt32(0xf900_0378), "usedByCall"), (0xf900_33f8, "slot 0"),
                                  (0x3d80_0378, "slot 0")] {
            var f = Function.tuple()
            f.buffer(24); f.emit(store, Self.mov(8, 24), Self.mov(0, 31)); f.place()
            f.emit(Self.mov(0, 27)); f.call(0x500c)
            f.witness(0x20, from: 24, to: 21, metadata: 19); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], String(store, radix: 16))
        }
    }

    // MARK: The programs

    /// Every `slot` against the index in the compiler's groups and every `result` against index 0.
    func testNoIndexContradictsTheTruth() throws {
        for program in ["slots", "stored"] {
            for build in ["o", "onone", "osize", "arm64e"] {
                let name = program + "-" + build
                let reader = SwiftViewTreesReader()
                let bytes = try Data(contentsOf: Self.folder.appendingPathComponent("images/\(name).macho"))
                let document = try reader.read(Array(bytes)).canonicalData()
                if let out = ProcessInfo.processInfo.environment["AIRS_VIEW_TREES_OUT"] {
                    try document.write(to: URL(fileURLWithPath: out).appendingPathComponent(name + ".json"))
                }
                let object = try XCTUnwrap(JSONSerialization.jsonObject(with: document) as? [String: Any])
                let rows = try XCTUnwrap(object["rows"] as? [[String: Any]])
                let truth = try JSONSerialization.jsonObject(
                    with: Data(contentsOf: Self.folder.appendingPathComponent("truth/\(name).json")))

                // The places of the truth: for each title, the index and the size of its group.
                var places: [String: [(index: Int, count: Int)]] = [:]
                // The element that holds an `if`, for the titles of its branches: group `body/0/3/then` is in 3.
                var branches: [String: [Int]] = [:]
                func titles(_ value: Any) -> [String] {
                    if let list = value as? [Any] { return list.flatMap(titles) }
                    guard let node = value as? [String: Any] else { return [] }
                    let own = node["action"] != nil ? (node["literals"] as? [String] ?? []).prefix(1) : []
                    return Array(own) + node.values.flatMap(titles)
                }
                func walk(_ value: Any) {
                    if let list = value as? [Any] { for item in list { walk(item) } }
                    guard let node = value as? [String: Any] else { return }
                    for group in node["groups"] as? [[String: Any]] ?? [] {
                        let count = group["count"] as? Int ?? 0
                        for element in group["elements"] as? [[String: Any]] ?? [] {
                            guard let index = element["index"] as? Int else { continue }
                            let parts = (group["group"] as? String ?? "").split(separator: "/")
                            if parts.count > 1, ["then", "else"].contains(parts.last!), let outer = Int(parts[parts.count - 2]) {
                                for title in titles(element) { branches[title, default: []].append(outer) }
                            }
                            for title in titles(element) { places[title, default: []].append((index, count)) }
                        }
                    }
                    for item in node.values { walk(item) }
                }
                walk(truth)

                var slots = 0, results = 0, wrong = 0
                var reasons: [String: Int] = [:]
                for row in rows where ["action", "closure"].contains(row["kind"] as? String) {
                    XCTAssertEqual(["slot", "result", "slotUnknown"].filter { row[$0] != nil }.count, 1, name)
                    if let reason = row["slotUnknown"] as? String { reasons[reason, default: 0] += 1; continue }
                    let id = row["id"] as? Int
                    let title = rows.first { $0["parent"] as? Int == id && $0["role"] as? String == "title" }?["value"]
                    let known = places[title as? String ?? ""] ?? []
                    if let slot = row["slot"] as? [String: Any] {
                        slots += 1
                        // A conditional row may give the element of the `if` around the button (contract 8.12).
                        let around = slot["conditional"] as? Bool == true ? branches[title as? String ?? ""] ?? [] : []
                        if !known.isEmpty && !known.contains(where: { $0.index == slot["element"] as? Int })
                            && !around.contains(slot["element"] as? Int ?? -1) {
                            wrong += 1
                            print("wrong", name, title ?? "", slot, known)
                        }
                    } else {
                        results += 1
                        // "Starts with": the first element of a group is that too.
                        if !known.isEmpty && !known.contains(where: { $0.index == 0 }) {
                            wrong += 1
                            print("wrong", name, title ?? "", "result", known)
                        }
                    }
                }
                print("8.10", name, "slot", slots, "result", results, "wrong", wrong, reasons.sorted { $0.key < $1.key })
                XCTAssertEqual(wrong, 0, name)
            }
        }
    }

    // MARK: What a call receives, how far it writes and what moves

    private static let thinSymbol = SwiftViewTreeThinSelf.symbols.min()!

    /// Hand-written functions from 0x1000 on, 0x100 bytes apart, and what the first can receive. A function is given
    /// as a closure over its start where it calls or branches.
    private func received(_ functions: [[UInt32]]) throws -> SwiftViewTreeReceives.Takes {
        let program = SDProgram(starts: functions.indices.map { 0x1000 + UInt64($0) * 0x100 }, body: { index in
            let words = functions[index]
            return SDBody(start: 0x1000 + UInt64(index) * 0x100, count: words.count, word: { words[$0] },
                          isData: { _ in false })
        }, stubs: [:])
        var receiving = SwiftViewTreeReceives(program: program, stubs: [:])
        var work = SMWork()
        return try receiving.of(0x1000, &work)
    }

    /// `BL` or `B` from the word `at` of the first function to the function `to`.
    private static func go(_ opcode: UInt32, at: Int, to: Int) -> UInt32 {
        opcode | UInt32(truncatingIfNeeded: (to * 0x100 - at * 4) / 4) & 0x3ff_ffff
    }

    func testWhatAFunctionOfTheImageReceives() throws {
        let down: UInt32 = 0xd100_83ff, up: UInt32 = 0x9100_83ff, store20: UInt32 = 0xf900_03f4
        let load20: UInt32 = 0xf940_03f4, reads20: [UInt32] = [0xf940_0280, Self.ret]  // ldr x0, [x20]
        func has(_ register: Int, _ functions: [[UInt32]]) throws -> Bool {
            try received(functions).registers >> UInt32(register) & 1 != 0
        }
        // x20 saved, used, restored and handed on by the last jump.
        XCTAssertTrue(try has(20, [[0xa9bf_4ff4, 0xa9bf_7bfd, Self.mov(20, 0), Self.go(0x9400_0000, at: 3, to: 1),
                                    0xa8c1_7bfd, 0xa8c1_4ff4, Self.go(0x1400_0000, at: 6, to: 2)],
                                   [Self.ret], reads20]))
        // A saved x20 that does not come back is read: on one path only, or stored over.
        XCTAssertTrue(try has(20, [[down, 0xb400_0040, store20, Self.mov(20, 0), load20, up,
                                    Self.go(0x1400_0000, at: 6, to: 1)], reads20]))
        XCTAssertTrue(try has(20, [[down, store20, 0xf900_03e1, Self.mov(20, 0), load20, up,
                                    Self.go(0x1400_0000, at: 6, to: 1)], reads20]))
        XCTAssertFalse(try has(20, [[down, store20, Self.mov(20, 1), Self.mov(20, 0), load20, up, Self.ret], reads20]))
        // A call writes no argument.
        XCTAssertTrue(try has(0, [[0xa9bf_7bfd, Self.go(0x9400_0000, at: 1, to: 1), 0xa8c1_7bfd,
                                   Self.go(0x1400_0000, at: 3, to: 2)], [Self.ret], [0xf940_0001, Self.ret]]))
        // The ways to the stack cells.
        let save: UInt32 = 0xa9bf_7bfd, restore: UInt32 = 0xa8c1_7bfd, frame: UInt32 = 0x9100_03fd
        let ways: [[UInt32]] = [
            [save, frame, 0xf940_0ba8, restore, Self.ret],
            [down, 0x9100_83e8, 0xd63f_0120, up, Self.ret],
            [0x9100_03e8, 0xf81f_0fe8, 0xf940_03e9, 0xf940_012a, 0x9100_43ff, Self.ret],
            [save, frame, 0xcb29_63ff, 0xf940_03e8, 0x9100_03bf, restore, Self.ret],
            [0x8b2a_63e9, 0xf940_0120, Self.ret],  // add x9, sp, x10
        ]
        for words in ways { XCTAssertGreaterThan(try received([words]).reach, 0, "\(words)") }
        XCTAssertEqual(try received([[down, 0xf940_03e8, up, Self.ret]]).reach, 0)
    }

    func testARegisterThatGoesIntoASystemOrAVectorRegisterIsRead() throws {
        // msr tpidr_el0, x0; scvtf and ucvtf with one fraction bit, from x0 and w0, to d0, s0 and h0.
        for word: UInt32 in [0xd51b_d040, 0x9e42_fc00, 0x9e43_fc00, 0x1e42_fc00, 0x1e43_fc00, 0x9e02_fc00, 0x1e03_fc00,
                             0x9ec2_fc00, 0x1ec3_fc00] {
            let form = String(word, radix: 16)
            XCTAssertEqual(try received([[word, Self.ret]]), .init(registers: 1, reach: 0), form)
            XCTAssertEqual(try received([[Self.mov(0, 1), word, Self.ret]]), .init(registers: 2, reach: 0), form)
            // An address of the frame is given away with the cells.
            XCTAssertGreaterThan(try received([[0x9100_03e0, word, Self.ret]]).reach, 0, form)
        }
        // mrs x0, tpidr_el0; fcvtzs x0, d0, #1; msr tpidr_el0, xzr; cbz x0 read none.
        for word: UInt32 in [0xd53b_d040, 0x9e58_fc00, 0xd51b_d05f, 0xb400_0020] {
            XCTAssertEqual(try received([[word, Self.ret]]), .init(registers: 0, reach: 0), String(word, radix: 16))
        }
    }

    func testAnAddressThatIsNotReceivedCanComeBack() throws {
        // `pass(p) -> p`, which is no straight run, and then a callee that is not known.
        var f = Function.tuple()
        f.element(); f.element(0x30); f.emit(Self.mov(0, 21)); f.call(0x4000); f.call(0x8000)
        f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f, through: [0xb400_0021]), ["usedByCall", "usedByCall"])
    }

    func testHowFarACalleeWrites() throws {
        // bzero(tuple base, 32) reaches element 1, whose offset is loaded.
        for (clear, expected) in [(true, ["writtenOver", "writtenOver"]), (false, ["slot 0", "slot 1"])] {
            var f = Function.tuple()
            f.element(); f.element(0x30)
            if clear { f.emit(Self.mov(0, 21), 0xd280_0401); f.call(0x5018) }
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), expected, "\(clear)")
        }
    }

    func testStackProbeAndThinImport() throws {
        // The probe receives nothing; a struct's initializer or static member has no context register.
        for (stub, expected) in [(UInt64(0x501c), "slot 0"), (0x5020, "slot 0"), (0x500c, "usedByCall")] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(27, 20), Self.mov(20, 21), Self.mov(0, 31), Self.mov(1, 31)); f.call(stub)
            f.emit(Self.mov(20, 27)); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(stub)")
        }
    }

    func testAJumpThroughARegister() throws {
        let save: UInt32 = 0xa9bf_7bfd, restore: UInt32 = 0xa8c1_7bfd, load: UInt32 = 0xf940_0008
        let call: UInt32 = 0x9400_0040, jump: UInt32 = 0xd61f_0100
        for (words, expected) in [([load, jump, save, call, restore, jump], false),
                                  ([save, call, load, restore, jump], true)] {
            let body = SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
            var work = SMWork()
            XCTAssertEqual(try SwiftViewTreeClosedTail.proven(body, [], &work), expected, "\(words)")
        }
    }

    /// The walk of the code for strings stops when its task is cancelled.
    func testTheLiteralWalkStopsWhenCancelled() async throws {
        var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
            contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho")))).resolver
        let program = SDProgram(starts: [0x1000], body: { _ in
            SDBody(start: 0x1000, count: 1, word: { _ in Self.ret }, isData: { _ in false })
        }, stubs: [:])
        var literals = SwiftViewTreeLiterals(program: program, image: resolver.image, symbols: [:])
        XCTAssertNoThrow(try literals.calls(0x1000, wanted: [:], &resolver.work))
        let stopped = await Task { () -> Bool in
            withUnsafeCurrentTask { $0?.cancel() }
            do {
                _ = try literals.calls(0x1000, wanted: [:], &resolver.work)
                return false
            } catch { return error is CancellationError }
        }.value
        XCTAssertTrue(stopped)
    }

    private func flow() -> SwiftViewTreeSlots {
        let program = SDProgram(starts: [0x1000], body: { _ in
            SDBody(start: 0x1000, count: 1, word: { _ in Self.ret }, isData: { _ in false })
        }, stubs: [:])
        return SwiftViewTreeSlots(program: program, stubs: [:], types: [])
    }

    func testWhatTakesATupleWhole() {
        var flow = flow()
        flow.proofs[0x10] = ("mangledName", ["A", "B"], 2)
        let tuple = SwiftViewTreeSlots.Base(metadata: .name("(A, B)"), call: 0x10)
        for (name, whole) in [("(A, B)", true), ("SwiftUI.TupleView<(A, B)>", true),
                              ("SwiftUI.TupleContent<Pack{A, B}>", true), ("SwiftUI.TupleContent<Pack{B, A}>", false),
                              ("SwiftUI.TupleContent<Pack{A}>", false)] {
            XCTAssertEqual(flow.wholeTuple(tuple, .name(SMBytes(name))), whole, name)
        }
        // A move as another type loses every element; a take of element 0 does not.
        let base = SwiftViewTreeSlots.Address(region: .frame, constant: -64)
        for (name, kept) in [("A", true), ("SwiftUI.Group<(A, B)>", false)] {
            var state = SwiftViewTreeSlots.State()
            state.setBase(base, tuple)
            state.live[base] = .init(place: 1, moved: 0)
            flow.innerTuple(base, .metadata(.name(SMBytes(name))), &state)
            XCTAssertEqual(state.live[base] != nil, kept, name)
        }
    }

    func testAStoreBesideTheValueAndAnUnsafeRegion() throws {
        var flow = flow()
        var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
            contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho")))).resolver
        let result = SwiftViewTreeSlots.Address(region: .result, constant: 0)
        for (content, dirty) in [("SwiftUI.Button<SwiftUI.Text>", false), ("SwiftUI.Text", true)] {
            var state = SwiftViewTreeSlots.State()
            state.live[result] = .init(place: 1, path: ["modifier:$s7SwiftUI4ViewPAAE5modelyQrF"], moved: 0)
            let type = "SwiftUI.ModifiedContent<\(content), SwiftUI._PaddingLayout>"
            let opaque = "SwiftUI.ModifiedContent<<<opaque return type of $s7SwiftUI4ViewPAAE5modelyQr>>.0, X>"
            let beside = result.adding(.init(metadata: .name(SMBytes(dirty ? type : opaque)), at: 0x24))
            try flow.write(beside, 8, &state, &resolver)
            XCTAssertEqual(state.dirty, dirty, content)
        }
        var state = SwiftViewTreeSlots.State()
        state.unsafe = [.frame]
        state.cells[.init(region: .frame, constant: -8)] = .address(result)
        flow.close(&state)
        XCTAssertEqual(state.unsafe, [.frame, .result])
    }


    func testARunThatBringsStackPointerBackFromAnUnknownAmount() {
        let frame: [UInt32] = [0xa9bf_4ff4, 0xa901_7bfd, 0x9100_43fd]  // push; stp x29, x30; add x29, sp, #16
        let probe: UInt32 = 0xcb29_63ff, close: UInt32 = 0xd100_43bf  // sub sp, sp, x9; sub sp, x29, #16
        let loads: [UInt32] = [0xa941_7bfd, 0xa8c1_4ff4]
        for (words, unknown, back) in [(frame + [probe, close] + loads, true, true),
                                       (frame + [probe] + loads, true, false),
                                       (frame + loads, false, false)] {
            let body = SDBody(start: 0x1000, count: words.count + 1, word: { ($0 < words.count ? words[$0] : Self.ret) },
                              isData: { _ in false })
            let found = SwiftViewTreeSlots.stackPointer(of: body)
            XCTAssertEqual(found.unknown, unknown, "\(words)")
            XCTAssertEqual(found.back, back, "\(words)")
        }
    }


    // MARK: Contract 8.12: one state for each kind of path

    private static func bl(_ target: UInt64) -> (UInt64) -> UInt32 {
        { 0x9400_0000 | UInt32(truncatingIfNeeded: (Int64(target) - Int64($0)) / 4) & 0x3ff_ffff }
    }
    private typealias Item = (UInt64) -> UInt32
    private static func word(_ value: UInt32) -> Item { { _ in value } }
    private static func words(_ values: [UInt32]) -> [Item] { values.map(word) }
    private static func cbz(_ words: Int) -> Item { word(0xb400_0001 | UInt32(words) << 5) }
    private static func forward(_ words: Int) -> Item { word(0x1400_0000 | UInt32(truncatingIfNeeded: words) & 0x3ff_ffff) }

    private static let frameStore: [Item] = words([0xa9bd_7bfd])  // stp x29, x30, [sp, #-0x30]!
    private static let frameEnd: [Item] = words([0xa8c3_7bfd, 0xd65f_03c0])
    private static let buffer = word(0x9100_43f6)  // add x22, sp, #16
    /// x19 the result region, x20 the metadata of a pair; x21 element 1.
    private static let pair: [Item] = [word(mov(19, 8)), bl(0x5000), word(mov(20, 0))]
    private static let second: [Item] = words([ldrsw(9, 20, 0x30), add(21, 19, 9)])
    private static let button = bl(0x6000)
    private static let make: [Item] = [buffer, word(mov(8, 22)), button]

    private static func witness(_ offset: Int, _ destination: Int, _ source: Int) -> [Item] {
        words([mov(0, destination), mov(1, source), mov(2, 20), 0xf85f_8289,
               0xf940_0000 | UInt32(offset / 8) << 10 | 9 << 5 | 10, 0xd63f_0140])
    }
    private static func built(_ destination: Int) -> [Item] {
        [buffer, word(mov(8, 22)), word(mov(0, 31)), button] + witness(0x20, destination, 22)
    }
    private static func skipped(_ items: [Item]) -> [Item] { [cbz(items.count + 1)] + items }
    private static func either(_ one: [Item], _ other: [Item]) -> [Item] {
        [cbz(one.count + 2)] + one + [forward(other.count + 1)] + other
    }

    /// What 8.12 states of each button of the function that is `items`: the element, and `?` when conditional.
    private func claims(_ items: [Item]) throws -> [String?] {
        let words = items.enumerated().map { $1(0x1000 + UInt64($0) * 4) }
        let places = words.indices.filter { words[$0] == Self.button(0x1000 + UInt64($0) * 4) }
            .map { 0x1000 + UInt64($0) * 4 }
        let stubs: [UInt64: String] = [0x5000: "swift_getTupleTypeMetadata2", 0x6000: Self.initializer]
        let program = SDProgram(starts: [0x1000], body: { _ in
            SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
        }, stubs: [:])
        var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
            contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho")))).resolver
        var flow = SwiftViewTreeSlots(program: program, stubs: stubs, types: [])
        let listed = Dictionary(uniqueKeysWithValues: places.map { ($0, true) })
        let found = try flow.readPaths(0x1000, listed, &resolver) ?? [:]
        return places.map { place in
            guard case .object(let slot)? = found[place]?.0, case .integer(let element) = slot["element"] else {
                return nil
            }
            if case .bool(true)? = slot["conditional"] { return "\(element)?" }
            return String(element)
        }
    }

    private func paths(_ body: [Item]) throws -> [String?] {
        try claims(Self.frameStore + body + Self.frameEnd)
    }

    func testOneStateForEachKindOfPath() throws {
        let head = Self.pair + Self.second, make = Self.make, one = Self.built(19), two = Self.built(21)
        XCTAssertEqual(try paths(head + one + Self.skipped(two)), ["0", "1?"])  // a button of one branch
        XCTAssertEqual(try paths(head + one + Self.either(two, two)), ["0", "1?", "1?"])  // the two halves
        XCTAssertEqual(try paths(head + make + Self.skipped(Self.witness(0x20, 21, 22))), [nil])  // dropped on one path
        XCTAssertEqual(try paths(head + make + Self.either(Self.witness(0x20, 19, 22), Self.witness(0x20, 21, 22))),
                       [nil])  // one position or the other
        XCTAssertNil(try paths(head + one + two + Self.skipped(Self.words([0xf900_027f])))[0])  // written over
        XCTAssertEqual(try paths(head + make + Self.skipped([Self.word(Self.mov(0, 22)), Self.bl(0x8000)])
                                 + Self.witness(0x20, 21, 22)), [nil])  // given to own code on one path
        // A place that runs twice, and one destroyed after a second run.
        XCTAssertEqual(try paths(head + two + [Self.cbz(2), Self.forward(-two.count - 1)]), [nil])
        let again = make + Self.witness(0x10, 21, 22) + Self.witness(0x8, 22, 22)
        XCTAssertEqual(try paths(head + again + [Self.cbz(2), Self.forward(-again.count - 1)]), [nil])
        XCTAssertEqual(try paths(head + again), ["1"])  // destroyed after a copy was taken
        XCTAssertEqual(try paths(head + make + Self.skipped(Self.witness(0x8, 22, 22)) + Self.witness(0x20, 21, 22)),
                       [nil])  // destroyed before any copy
        XCTAssertEqual(try paths(head + Self.skipped(make)), [nil])  // in no tuple on either way
    }

    func testAWayIntoTheNextFunctionWithoutATuple() throws {
        let taken = Self.make + Self.witness(0x20, 21, 22)
        let nop: [Item] = [Self.word(0xd503_201f)]
        // One way returns the pair; the other runs on with the value still in it.
        XCTAssertEqual(try claims(Self.frameStore + Self.pair + Self.second + taken
                                  + [Self.cbz(Self.frameEnd.count + 1)] + Self.frameEnd + nop), [nil])
        // The neighbour: on the way that runs on, the place did not run.
        XCTAssertEqual(try claims(Self.frameStore + Self.pair + Self.second
                                  + [Self.cbz(taken.count + Self.frameEnd.count + 1)] + taken + Self.frameEnd + nop),
                       ["1?"])
    }

    func testTwoThousandPlacesWithAConditionalExitEach() throws {
        let items = (0..<2_000).flatMap { _ in [Self.button, Self.cbz(2), Self.word(Self.ret)] } + [Self.word(Self.ret)]
        let started = Date()
        XCTAssertEqual(try claims(items).compactMap { $0 }, [])
        XCTAssertLessThan(Date().timeIntervalSince(started), 60)
        print("2,000 places, 2,000 conditional exits: \(Date().timeIntervalSince(started)) s")
    }

    func testWhichTypesTheRuleOfTheHalvesTakes() {
        let flow = flow()
        let yes = ["SwiftUI._ConditionalContent<A, B>.Storage",
                   "SwiftUI._ConditionalContent<SwiftUI._ConditionalContent<A, B>.Storage, (C) -> D>.Storage"]
        let no = ["SwiftUI._ConditionalContent<A, B>", "Module.Enum<SwiftUI._ConditionalContent<A, B>.Storage>",
                  "SwiftUI._ConditionalContent<A, B>.Other<C>.Storage", "SwiftUI._ConditionalContent<A, B>?"]
        let state = SwiftViewTreeSlots.State()
        XCTAssertEqual((yes + no).map { flow.onlyPayloadCases(.metadata(.name(SMBytes($0))), state) },
                       [true, true, false, false, false, false])
        XCTAssertFalse(flow.onlyPayloadCases(nil, state))
    }

    // MARK: Version 4 cases

    func testABoundSlotResolvesInAConstantSegmentOnly() throws {
        for (folder, name, slot, bound) in [(Self.folder, "slots-o", UInt64(0x1_0000_c088), true),
                                            (Self.folder.deletingLastPathComponent()
                                                .appendingPathComponent("swift-dispatch-slots"),
                                             "classes-o", 0xc660, false)] {
            var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
                contentsOf: folder.appendingPathComponent("images/\(name).macho")))).resolver
            guard case .symbol = try resolver.resolve(slot) else { return XCTFail("\(name) has no import there") }
            var flow = flow()
            XCTAssertEqual(try flow.importedSlot(slot, &resolver) != nil, bound, name)
        }
    }

    func testASavedRegisterIsLoadedBackBeforeTheRunEnds() {
        // stp x20, x19, [sp, #-32]!; ldp x20, x19, [sp], #32; and the same with a `b` out before the load.
        let store: UInt32 = 0xa9be_4ff4, load: UInt32 = 0xa8c2_4ff4, jump: UInt32 = 0x1400_0040
        for (words, saved) in [([store, load, Self.ret], Set([0])), ([store, jump, load, Self.ret], [])] {
            let body = SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
            XCTAssertEqual(SwiftViewTreeSlots.saves(body), saved, "\(words)")
        }
    }

    /// What 8.10 and 8.12 state of each button of a function that ends in a call of the function `body`.
    private func elements(_ main: [Item], calling body: [Item],
                          helper: [Item] = []) throws -> (first: [Int?], byPath: [Int?]) {
        let entry = 0x1000 + UInt64(Self.frameStore.count + main.count + 1 + Self.frameEnd.count) * 4
        let items = Self.frameStore + main + [Self.bl(entry)] + Self.frameEnd + body + helper
        let words = items.enumerated().map { $1(0x1000 + UInt64($0) * 4) }
        let places = words.indices.filter { words[$0] == Self.button(0x1000 + UInt64($0) * 4) }
            .map { 0x1000 + UInt64($0) * 4 }
        let stubs: [UInt64: String] = [0x5000: "swift_getTupleTypeMetadata2", 0x6000: Self.initializer]
        let own = Int(entry - 0x1000) / 4
        let last = own + body.count
        let starts = [0x1000, entry] + (helper.isEmpty ? [] : [entry + UInt64(body.count) * 4])
        let program = SDProgram(starts: starts, body: { index in
            let slice = Array(words[[0, own, last][index]..<[own, last, words.count][index]])
            return SDBody(start: starts[index], count: slice.count, word: { slice[$0] }, isData: { _ in false })
        }, stubs: [:])
        var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
            contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho")))).resolver
        var flow = SwiftViewTreeSlots(program: program, stubs: stubs, types: [])
        let listed = Dictionary(uniqueKeysWithValues: places.map { ($0, true) })
        func element(_ value: SMJSON?) -> Int? {
            guard case .object(let slot)? = value, case .integer(let element) = slot["element"] else { return nil }
            return Int(element)
        }
        let outcomes = try flow.read(0x1000, listed, &resolver)
        let claims = try flow.readPaths(0x1000, listed, &resolver) ?? [:]
        return (places.map { place in
            if case .slot(let value, _)? = outcomes[place] { return element(value) }
            return nil
        }, places.map { element(claims[$0]?.0) })
    }

    func testWhatABodySavesIsNoArgument() throws {
        // stp x20, x19, [sp, #-32]!; stp x29, x30, [sp, #16]; the stack is dynamic and both elements are built.
        let push = Self.words([0xa9be_4ff4, 0xa901_7bfd]), pop = Self.words([0xa941_7bfd, 0xa8c2_4ff4, Self.ret])
        let blr = Self.word(0xd63f_0100)
        let main = Self.pair + Self.second + Self.built(19) + Self.built(21)
            + Self.words([0x9100_03e9, 0xcb0a_0129, 0x9100_013f, Self.mov(0, 31)])
        XCTAssertEqual(try elements(main, calling: push + [blr] + pop).first, [0, 1])
        // A function called by its address reads what it reaches: ldr x0, [sp, #8]; str xzr, [x0].
        let call = { (at: UInt64) -> UInt32 in Self.bl(at &+ 16)(at) }
        XCTAssertNotEqual(try elements(main, calling: push + [call] + pop,
                                       helper: Self.words([0xf940_07e0, 0xf900_001f, Self.ret])).first, [0, 1])
        // A cell that is stored again is not saved, and an outgoing argument is received.
        XCTAssertNotEqual(try elements(main, calling: push + [Self.word(0xf900_07f3), blr] + pop).first, [0, 1])
        XCTAssertNotEqual(try elements(main, calling: Self.words([0xd100_43ff, 0xf900_03f3]) + [blr]
                                                      + Self.words([0x9100_43ff, Self.ret])).first, [0, 1])
    }

    func testAReadingThatIsGivenUpNotesNothing() throws {
        // What it lost: the stack is dynamic and unsafe, and the body puts x19 into it before a branch ends it.
        let dynamic = Self.words([0xcb28_63e9, 0x9100_013f, 0x9100_03eb, 0x8b0a_016c])
        let main = Self.pair + Self.second + Self.built(19) + Self.built(21) + dynamic
        let lost = try elements(main, calling: [Self.word(0xa9be_4ff4), Self.cbz(2), Self.word(0xa8c2_4ff4),
                                                Self.word(Self.ret)])
        XCTAssertEqual(lost.first, [0, 1])
        XCTAssertEqual(lost.byPath, [0, 1])
        // What it consumed: the body copies the tuple whole, which counts only when the body is read through.
        let buffer: [Item] = [Self.word(0x9101_03f3), Self.bl(0x5000), Self.word(Self.mov(20, 0))]
        let start = buffer + Self.second + Self.built(19) + Self.built(21)
        let take: [Item] = [Self.word(0x9102_03e0)] + Self.words([Self.mov(1, 19), Self.mov(2, 20), 0xf85f_8289,
                                                                  0xf940_112a, 0xd63f_0140])
        XCTAssertEqual(try elements(start, calling: take + [Self.word(Self.ret)]).first[1], 1)
        let found = try elements(start, calling: take + [Self.cbz(2), Self.word(0xd503_201f), Self.word(Self.ret)])
        XCTAssertNotEqual(found.first[1], 1)
        XCTAssertNil(found.byPath[1])
    }

    // MARK: The content moved into an Optional

    private static let firstType = "SwiftUI.Button<SwiftUI.Text>", secondType = "SwiftUI.Button<SwiftUI.Image>"
    private static let content = "SwiftUI.TupleContent<Pack{\(firstType), \(secondType)}>"

    func testOneQuestionMarkOfTheContentOnly() {
        var flow = flow()
        flow.proofs[0x10] = ("mangledName", [Self.firstType, Self.secondType], 2)
        let names = "(\(Self.firstType), \(Self.secondType))"
        let tuple = SwiftViewTreeSlots.Base(metadata: .name(SMBytes(names)), call: 0x10)
        XCTAssertTrue(flow.wholeTuple(tuple, .name(SMBytes(Self.content + "?"))))
        for other in [Self.content + "??", "SwiftUI.TupleView<\(names)>?", names + "?",
                      "SwiftUI.Group<\(Self.content)>?"] {
            XCTAssertFalse(flow.wholeTuple(tuple, .name(SMBytes(other))), other)
        }
    }

    /// `claims` of a function that names its metadata by a concrete type helper: 1 and 2 are the elements, 3 the
    /// `Optional` of their content and 4 the content itself.
    private func namedClaims(_ body: [Item]) throws -> (first: [Int?], byPath: [String?]) {
        func constant(_ register: UInt32, _ value: UInt32) -> Item { Self.word(0xd280_0000 | value << 5 | register) }
        var items = Self.frameStore + [Self.word(Self.mov(19, 8))]
        var namings: [Int] = []
        for (key, register) in [(1, 23), (2, 24), (3, 25), (4, 26)] {
            items.append(constant(1, UInt32(key)))
            namings.append(items.count)
            items += [Self.word(0), Self.word(Self.mov(register, 0))]
        }
        items += [constant(0, 0), Self.word(Self.mov(1, 23)), Self.word(Self.mov(2, 24)), Self.bl(0x5000),
                  Self.word(Self.mov(20, 0))]
        items += body + Self.frameEnd
        let helper = try XCTUnwrap(SwiftViewTreeSlots.helpers.first)
        let entry = 0x1000 + UInt64(items.count) * 4
        for position in namings { items[position] = Self.bl(entry) }
        items += helper.map { word in word.map(Self.word) ?? Self.bl(0x9700) }
        let words = items.enumerated().map { $1(0x1000 + UInt64($0) * 4) }
        let own = Int(entry - 0x1000) / 4
        let places = words[..<own].indices.filter { words[$0] == Self.button(0x1000 + UInt64($0) * 4) }
            .map { 0x1000 + UInt64($0) * 4 }
        let stubs: [UInt64: String] = [0x5000: "swift_getTupleTypeMetadata2", 0x6000: Self.initializer,
                                       0x9700: "swift_getTypeByMangledNameInContext2"]
        let program = SDProgram(starts: [0x1000, entry], body: { index in
            let slice = Array(index == 0 ? words[..<own] : words[own...])
            return SDBody(start: index == 0 ? 0x1000 : entry, count: slice.count, word: { slice[$0] },
                          isData: { _ in false })
        }, stubs: [:])
        var resolver = try SwiftFunctionMapReader().readResolving(Array(Data(
            contentsOf: Self.folder.appendingPathComponent("images/slots-o.macho")))).resolver
        var flow = SwiftViewTreeSlots(program: program, stubs: stubs, types: [])
        flow.givenNames = [1: Self.firstType, 2: Self.secondType, 3: Self.content + "?", 4: Self.content]
        let listed = Dictionary(uniqueKeysWithValues: places.map { ($0, true) })
        func slot(_ value: SMJSON?) -> (Int64, Bool)? {
            guard case .object(let slot)? = value, case .integer(let element) = slot["element"] else { return nil }
            if case .bool(true)? = slot["conditional"] { return (Int64(element), true) }
            return (Int64(element), false)
        }
        let outcomes = try flow.read(0x1000, listed, &resolver)
        let claims = try flow.readPaths(0x1000, listed, &resolver) ?? [:]
        return (places.map { place in
            if case .slot(let value, _)? = outcomes[place] { return slot(value).map { Int($0.0) } }
            return nil
        }, places.map { place in slot(claims[place]?.0).map { "\($0.0)" + ($0.1 ? "?" : "") } })
    }

    func testATakeUnderTheOptionalAndTheTagStores() throws {
        // storeEnumTagSinglePayload of the content at x19 (0 the payload, 1 nil), and a take as the Optional.
        func tag(_ value: UInt32) -> [Item] {
            Self.words([Self.mov(0, 19), 0xd280_0001 | value << 5, 0xd280_0022, Self.mov(3, 26), 0xf85f_8349,
                        0xf940_1d2a, 0xd63f_0140])
        }
        let take = Self.words([0x9101_83fb, Self.mov(0, 27), Self.mov(1, 19), Self.mov(2, 25), 0xf85f_8329,
                               0xf940_112a, 0xd63f_0140])
        let made = Self.second + Self.built(19) + Self.built(21)
        let taken = try namedClaims(made + take)
        XCTAssertEqual(taken.first, [0, 1])
        XCTAssertEqual(taken.byPath, ["0", "1"])
        XCTAssertEqual(try namedClaims(made + tag(1) + take).byPath, [nil, nil])  // nil stored before the take
        XCTAssertEqual(try namedClaims(Self.either(made + tag(0), tag(1)) + take).byPath, ["0?", "1?"])
    }

    func testTheNativeLiteralsAreThoseOfTheMovesFile() throws {
        struct Moves: Decodable {
            let modifiers: [String]
            let thinSelf: [String: [String]]
        }
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../docs/swift/swift_view_trees_moves.json").standardized
        let moves = try JSONDecoder().decode(Moves.self, from: Data(contentsOf: file))
        XCTAssertEqual(SwiftViewTreeModifiers.table.split(separator: "\n").map { String($0.drop { $0 == " " }) },
                       moves.modifiers)
        XCTAssertEqual(SwiftViewTreeThinSelf.symbols,
                       Set(moves.thinSelf.flatMap { prefix, rest in rest.map { prefix + $0 } }))
    }

    /// With names, which a mangled name gives, a take of the first element's type does not reach the others.
    func testTheFirstElementsTypeDoesNotReachTheOthers() {
        var flow = flow()
        flow.proofs[0x10] = ("mangledName", ["A", "B"], 2)
        let tuple = SwiftViewTreeSlots.Base(metadata: .name("(A, B)"), call: 0x10)
        let base = SwiftViewTreeSlots.Address(region: .frame, constant: -64)
        let second = base.adding(.init(metadata: .name("(A, B)"), at: 0x30))
        for (copied, kept) in [(SwiftViewTreeSlots.Key.name("A"), true), (.call(0x20), false)] {
            var state = SwiftViewTreeSlots.State()
            state.setBase(base, tuple)
            state.live[second] = .init(place: 1, moved: 0)
            flow.cover(base, .metadata(copied), &state)
            XCTAssertEqual(state.live[second] != nil, kept, "\(copied)")
        }
    }

    func testAWriteBackAndAJoinKeepAFrameAddress() throws {
        // sub sp; add x9, sp, #0; ldr x10, [x9], #32; ldr x0, [x9]: the second load reads the caller's frame.
        let down: UInt32 = 0xd100_43ff, form: UInt32 = 0x9100_03e9, load: UInt32 = 0xf940_0120
        let up: UInt32 = 0x9100_43ff
        XCTAssertGreaterThan(try received([[down, form, 0xf842_052a, load, up, Self.ret]]).reach, 0)
        XCTAssertEqual(try received([[down, form, 0xf940_012a, load, up, Self.ret]]).reach, 0)
        // cbz x11; add x9, sp, #0 on one side and #8 or #0 on the other; b to one load from both.
        for (other, reaches) in [(UInt32(0x9100_23e9), true), (form, false)] {
            let words = [down, 0xb400_006b, form, 0x1400_0003, other, 0x1400_0001, load, up, Self.ret]
            XCTAssertEqual(try received([words]).reach > 0, reaches, "\(other)")
        }
    }

    func testAHelperThatReadsThroughItsStackPointerReadsTheSave() throws {
        // sub sp; str x20, [sp, #8]; bl helper; ldr x20, [sp, #8]
        let words: [UInt32] = [0xd100_43ff, 0xf900_07f4, Self.go(0x9400_0000, at: 2, to: 1), 0xf940_07f4,
                               0x9100_43ff, Self.ret]
        XCTAssertEqual(try received([words, [0xf940_07e0, Self.ret]]).registers >> 20 & 1, 1)
        XCTAssertEqual(try received([words, [Self.ret]]).registers >> 20 & 1, 0)
    }

    func testAPathThatRunsOffTheEndReceivesEverything() throws {
        let off = try received([[Self.mov(9, 10)], [Self.ret]])
        XCTAssertEqual(off.registers, SwiftViewTreeReceives.arguments)
        XCTAssertEqual(off.reach, SwiftViewTreeReceives.unbounded)
        XCTAssertEqual(try received([[Self.mov(9, 10), Self.ret]]), .init(registers: 0, reach: 0))
    }

    func testWhatIsReceivedIsTheLeastFixedPoint() throws {
        // A function that calls itself, and one of two that call each other.
        XCTAssertEqual(try received([[Self.go(0x9400_0000, at: 0, to: 0), Self.ret]]).registers, 0)
        let pair: [[UInt32]] = [[Self.go(0x9400_0000, at: 0, to: 1), Self.ret],
                                [0xb400_0049, Self.go(0x9400_0000, at: 1, to: -1), 0xf940_0040, Self.ret]]
        XCTAssertEqual(try received(pair).registers, 1 << 2)
        // Twelve levels, then ldr x0, [x3].
        var chain: [[UInt32]] = (1...12).map { _ in [Self.go(0x1400_0000, at: 0, to: 1)] }
        chain.append([0xf940_0060, Self.ret])
        XCTAssertEqual(try received(chain).registers, 1 << 3)
    }

    func testHowFarAboveItsEntryACalleeReads() throws {
        // sub sp, #16; bl helper; add sp, #16. The helper loads [sp, #24] or [sp, #8].
        let caller: [UInt32] = [0xd100_43ff, Self.go(0x9400_0000, at: 1, to: 1), 0x9100_43ff, Self.ret]
        for (load, own, around) in [(UInt32(0xf940_0fe0), Int64(32), Int64(16)), (0xf940_07e0, 16, 0)] {
            XCTAssertEqual(try received([[load, Self.ret]]).reach, own)
            XCTAssertEqual(try received([caller, [load, Self.ret]]).reach, around)
        }
    }

    func testAStoreReleaseOfEightBytesIsFollowed() throws {
        // mov x19, xzr; stlr x0, [x19]. The 32-bit form is not modelled.
        XCTAssertEqual(try received([[0xaa1f_03f3, 0xc89f_fe60, Self.ret]]), .init(registers: 1, reach: 0))
        XCTAssertEqual(try received([[0xaa1f_03f3, 0x889f_fe60, Self.ret]]).reach, SwiftViewTreeReceives.unbounded)
    }

    func testTheRegisterThatCBZTestsIsNotRead() throws {
        XCTAssertEqual(try received([[0xb400_0020, Self.ret]]).registers, 0)
        XCTAssertEqual(try received([[0xf940_0009, Self.ret]]).registers, 1)
    }

    func testACalleeInABodyReadThroughIsGivenAllThatItIsHanded() throws {
        // mov x0, x21; blr x9: the body does not receive x0, and the callee that it calls does.
        for (words, expected) in [([Self.mov(0, 21), 0xd63f_0120], ["usedByCall", "usedByCall"]),
                                  ([Self.mov(9, 21)], ["slot 0", "slot 1"])] {
            var f = Function.tuple()
            f.element(); f.element(0x30); f.call(0x4000); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f, through: words), expected, "\(words)")
        }
    }

    func testTheWidthOfASizedWriteAndALengthThatWraps() throws {
        // sub x0, x21, #4 or #8; mov x1, #8; bzero: only the first reaches into the base, unaligned.
        for (words, expected) in [([0xd100_12a0, 0xd280_0101], "notATupleElement"),
                                  ([0xd100_22a0, 0xd280_0101], "slot 0"),
                                  // mov x0, x21; movn x1, #0; add x1, x1, #1: no byte is written.
                                  ([Self.mov(0, 21), 0x9280_0001, 0x9100_0421], "slot 0"),
                                  // A length of 0x7fff0000 costs no more than one of 8.
                                  ([Self.mov(0, 21), 0xd2af_ffe1], "writtenOver")] as [([UInt32], String)] {
            var f = Function.tuple()
            if expected == "writtenOver" { f.element() }
            for word in words { f.emit(word) }
            f.call(0x5018)
            if expected != "writtenOver" { f.element() }
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(words)")
        }
    }

    func testASaveIsLoadedBackBeforeTheRunEnds() {
        let push: UInt32 = 0xa9bf_7bfd, pop: UInt32 = 0xa8c1_7bfd
        for (words, saved) in [([push, pop, Self.ret], Set([0])), ([push, Self.ret, pop], [])] {
            let body = SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
            XCTAssertEqual(SwiftViewTreeSlots.saves(body), saved, "\(words)")
        }
    }

    func testWhatACallGivesBackMayBeAnAddressOfTheFrame() throws {
        // sub sp; add xN, sp, #8; bl H; ldr x1, [xN]: x0 comes back not known, x19 is kept.
        for (register, reaches) in [(UInt32(0), true), (19, false)] {
            let words: [UInt32] = [0xd100_43ff, 0x9100_23e0 | register, Self.go(0x9400_0000, at: 2, to: 1),
                                   0xf940_0001 | register << 5, 0x9100_43ff, Self.ret]
            XCTAssertEqual(try received([words, [Self.mov(9, 10), Self.ret]]).reach > 0, reaches, "x\(register)")
        }
    }
}
