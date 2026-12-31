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
            0x500c: "objc_msgSend", 0x5010: "_$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC", 0x6000: Self.initializer, 0x7000: Self.modifier,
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
        XCTAssertEqual(try outcomes(f), ["slot 0 T", "slot 1 T"])
        // A word of the metadata that is no offset of an element.
        f = .tuple()
        f.element(); f.element(0x30); f.element(0x38); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0 T", "slot 1 T", "notATupleElement"])
        // No consumption: nothing but the flow's own end.
        f = .tuple()
        f.element(); f.element(0x30); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["notATupleElement", "notATupleElement"])
        // Built in place, the second element's address reaches the first.
        f = .tuple()
        f.emit(Self.mov(8, 21)); f.place(); f.emit(Self.mov(8, 26)); f.place(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall", "slot 1 T"])
    }

    func testSecondWriteAndSpentBases() throws {
        // Element 0 twice: the base is spent, and no value of it is an element.
        var f = Function.tuple()
        f.element(); f.element(0x30); f.element(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["writtenOver", "notATupleElement", "notATupleElement"])
        // Taken from: the values written after it are no elements.
        f = .tuple()
        f.element(); f.element(0x30); f.consume(); f.element(); f.element(0x30); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["slot 0 T", "slot 1 T", "notATupleElement", "notATupleElement"])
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
        XCTAssertEqual(try outcomes(f), ["slot 0 T", "slot 1 T"])
    }

    func testTitleInitializerIsListed() throws {
        // x0 and x1 are received, x2 is not.
        for (register, expected) in [(1, "usedByCall"), (2, "slot 0 T")] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(0, 31), Self.mov(1, 31), Self.mov(register, 21)); f.call(0x5010)
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(register)")
        }
    }

    func testGenericAccessor() throws {
        // Its two registers are received, x2 is not; a callee on no list receives x2 too.
        for (register, expected) in [(1, "usedByCall"), (2, "slot 0 T")] {
            var f = Function.tuple()
            f.element(); f.emit(Self.mov(0, 31), Self.mov(1, 31), Self.mov(register, 21)); f.call(0x3000)
            f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], "\(register)")
        }
    }

    func testWhatACallMayHaveWritten() throws {
        // str x20, [sp, #0x40]; a callee receives sp+0x38 or sp+0x50; ldr x20, [sp, #0x40]. A cell that the callee
        // may have written reads as nothing, so the take is found in no table and is a callee on no list.
        for (received, expected) in [(0x38, "usedByCall"), (0x50, "slot 0 T")] {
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
        for (word, expected) in [(UInt32(0x8a09_02a9), "usedByCall"), (0x2a15_03e9, "usedByCall"),
                                 (0x9e67_02a0, "usedByCall"), (0xb900_63f5, "slot 0 T"), (0xeb09_02bf, "slot 0 T"), (0x6940_26a8, "slot 0 T"), (0x7828_6aa9, "usedByCall"), (0x7868_6aa9, "slot 0 T")] {
            var f = Function.tuple()
            f.element(); f.emit(word); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f), [expected], String(word, radix: 16))
        }
        // What arrives afterwards does not count either.
        var f = Function.tuple()
        f.emit(0x8a09_02a9); f.element(); f.consume(); f.emit(Self.ret)
        XCTAssertEqual(try outcomes(f), ["usedByCall"])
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
        XCTAssertEqual(try outcomes(f, through: body(0x30, 0x5008)), ["slot 0 T"])
        // Not loaded again: the store is one to a cell outside the frame.
        XCTAssertEqual(try outcomes(f, through: body(0x30, 0x5008, reload: false)), ["usedByCall"])
        // In the 8 cells at the sp of a callee on no list the address is received.
        XCTAssertEqual(try outcomes(f, through: body(0, 0x500c)), ["usedByCall"])
    }

    func testANarrowStoreIntoTheMiddleOfACell() throws {
        // str x21, [sp, #0x60]; strb wzr, [sp, #byte]; ldr x21, [sp, #0x60].
        for (byte, kept) in [(UInt32(0x64), false), (0x67, false), (0x68, true), (0x5f, true)] {
            var f = Function.tuple()
            f.emit(0xf900_33f5, 0x3900_03ff | byte << 10, 0xf940_33f5); f.element(); f.consume(); f.emit(Self.ret)
            XCTAssertEqual(try outcomes(f) == ["slot 0 T"], kept, String(byte, radix: 16))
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
        for (kept, expected) in [(true, "slot 0 T modified 1"), (false, "usedByCall")] {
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
        for (slot, expected) in [(0x10, "slot 0 T"), (0x20, "slot 0 T"), (0x8, "notATupleElement")] {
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
        XCTAssertEqual(try outcomes(f), ["usedByCall", "unlikeOnPaths"])
        // One path spends the base: what arrives after the paths meet is no element.
        f = .tuple()
        f.emit(0xb400_00e0); f.consume(); f.element(); f.consume(); f.emit(Self.ret)  // cbz over the take
        XCTAssertEqual(try outcomes(f), ["notATupleElement"])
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
        for (kept, expected) in [(true, "slot 0 T"), (false, "notATupleElement")] {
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

    // MARK: The programs

    /// Every `slot` against the index in the compiler's groups and every `result` against index 0.
    func testNoIndexContradictsTheTruth() throws {
        for program in ["slots", "stored"] {
            for build in ["o", "onone", "osize", "arm64e"] {
                let name = program + "-" + build
                var reader = SwiftViewTreesReader()
                reader.version2 = true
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
                        if !known.isEmpty && !known.contains(where: { $0.index == slot["element"] as? Int }) {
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
}
