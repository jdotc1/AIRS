import Foundation
import XCTest
@testable import AIRSCore

/// Contract 8.9 against the truth of the programs that keep their actions in properties.
final class SwiftViewTreeSourcesTests: XCTestCase {
    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-view-trees")

    /// The documents of an image with the rows of the second version.
    private static func rows(_ name: String) throws -> [[String: Any]] {
        var reader = SwiftViewTreesReader()
        let bytes = try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho"))
        let document = try reader.read(Array(bytes)).canonicalData()
        if let out = ProcessInfo.processInfo.environment["AIRS_VIEW_TREES_OUT"] {
            try document.write(to: URL(fileURLWithPath: out).appendingPathComponent(name + ".json"))
        }
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: document) as? [String: Any])
        return try XCTUnwrap(object["rows"] as? [[String: Any]])
    }

    /// What the truth says of the buttons of each view, by type and title.
    private static func truth(_ name: String) throws -> [String: [String: Any]] {
        let data = try Data(contentsOf: folder.appendingPathComponent("truth/\(name).json"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        var found: [String: [String: Any]] = [:]
        func walk(_ value: Any, _ type: String) {
            if let list = value as? [Any] { for item in list { walk(item, type) } }
            guard let node = value as? [String: Any] else { return }
            if let action = node["action"] as? [String: Any], let title = (node["literals"] as? [String])?.first {
                found[type + " " + title] = action
            }
            for item in node.values { walk(item, type) }
        }
        for view in object["views"] as? [[String: Any]] ?? [] {
            walk(view["content"] ?? [], view["type"] as? String ?? "")
        }
        return found
    }

    // MARK: Words written by hand

    private func ldrsw(_ rt: Int, _ rn: Int, _ offset: Int) -> UInt32 {
        0xb980_0000 | UInt32(offset / 4) << 10 | UInt32(rn) << 5 | UInt32(rt)
    }
    private func add(_ rd: Int, _ rn: Int, _ rm: Int) -> UInt32 {
        0x8b00_0000 | UInt32(rm) << 16 | UInt32(rn) << 5 | UInt32(rd)
    }
    private func mov(_ rd: Int, _ rm: Int) -> UInt32 { 0xaa00_03e0 | UInt32(rm) << 16 | UInt32(rd) }
    private func bl(_ from: UInt64, _ to: UInt64) -> UInt32 {
        0x9400_0000 | UInt32(truncatingIfNeeded: (Int64(to) - Int64(from)) / 4) & 0x3ff_ffff
    }
    /// ldp x4, x5, [x8]
    private let pair: UInt32 = 0xa940_1504, ret: UInt32 = 0xd65f_03c0

    /// Two structs with a field offset vector at word 2: field `i` is at byte 16 + 4i of the metadata.
    private static let types: [SwiftMetadataType] = [(0x100, "T", 0x2000), (0x200, "U", 0x3000)].map {
        var type = SwiftMetadataType(address: UInt64($0.0), kind: "struct", name: $0.1, section: "", flags: 0)
        type.accessor = UInt64($0.2)
        type.fieldMetadata = "read"
        type.fieldOffsetVector = 2
        let fields = $0.1 == "T" ? ["() -> ()", "SwiftUI.Binding<() -> ()>", "Swift.Int", "(() -> ())?"] : ["Swift.Int"]
        type.fields = fields.enumerated().map { index, text in
            var field = SwiftMetadataField()
            field.name = "f\(index)"
            field.type = SwiftMetadataTypeRef(text: text)
            return field
        }
        return type
    }

    /// The outcome at the last word but one of the function at 0x1000, whose x26 is the base of the value.
    private func outcome(_ words: [UInt32], short: [UInt32] = []) throws -> String {
        var functions: [(UInt64, [UInt32])] = [(0x1000, words), (0x2000, [ret]), (0x3000, [ret])]
        if !short.isEmpty { functions.append((0x4000, short)) }
        let program = SDProgram(starts: functions.map(\.0), body: { index in
            let (start, words) = functions[index]
            return SDBody(start: start, count: words.count, word: { words[$0] }, isData: { _ in false })
        }, stubs: [:])
        var sources = SwiftViewTreeSources(program: program, types: Self.types)
        let bytes = try Data(contentsOf: Self.folder.appendingPathComponent("images/stored-o.macho"))
        var read = try SwiftFunctionMapReader().readResolving(Array(bytes))
        switch try sources.source(function: 0x1000, site: 0x1000 + UInt64(words.count - 2) * 4,
                                  registers: (4, 5), &read.resolver) {
        case .source(let found): return "\(found.type).\(found.field)\(found.optional ? "?" : "")"
        case .unknown(let reason): return reason
        }
    }

    /// The metadata of T in x19, then `rest`, then the call that takes the action.
    private func proven(_ rest: [UInt32], accessor: UInt64 = 0x2000) throws -> String {
        try outcome([bl(0x1000, accessor), mov(19, 0)] + rest + [0x9400_1000, ret])
    }

    func testWordsWrittenByHand() throws {
        XCTAssertEqual(try proven([ldrsw(8, 19, 16), add(8, 26, 8), pair]), "T.f0")
        XCTAssertEqual(try proven([ldrsw(8, 19, 28), add(8, 8, 26), pair]), "T.f3?")
        // An earlier offset stays part of B.
        XCTAssertEqual(try proven([ldrsw(9, 19, 20), add(9, 26, 9), ldrsw(8, 19, 16), add(8, 9, 8), pair]), "T.f0")
        // Another field on one path: cbz x1, the second load; the first load; b over it.
        XCTAssertEqual(try proven([0xb400_0061, ldrsw(8, 19, 16), 0x1400_0002, ldrsw(8, 19, 28), add(8, 26, 8), pair]),
                       "unlikeOnPaths")
        // Two bases into one addition: the same property. Two additions: not the same address.
        XCTAssertEqual(try proven([0xb400_0061, mov(9, 26), 0x1400_0002, mov(9, 25), ldrsw(8, 19, 16), add(8, 9, 8), pair]),
                       "T.f0")
        XCTAssertEqual(try proven([ldrsw(8, 19, 16), 0xb400_0061, add(9, 26, 8), 0x1400_0002, add(9, 26, 8),
                                   0xa940_1524]), "unlikeOnPaths")
        // Metadata of another type on one path, and of a type whose field is no function.
        XCTAssertEqual(try outcome([0xb400_0061, bl(0x1004, 0x2000), 0x1400_0002, bl(0x100c, 0x3000),
                                    ldrsw(8, 0, 16), add(8, 26, 8), pair, 0x9400_1000, ret]), "unlikeOnPaths")
        XCTAssertEqual(try proven([ldrsw(8, 19, 16), add(8, 26, 8), pair], accessor: 0x3000), "notAFunctionField")
        // Metadata that is an argument.
        XCTAssertEqual(try outcome([mov(19, 1), ldrsw(8, 19, 16), add(8, 26, 8), pair, 0x9400_1000, ret]),
                       "metadataNotProven")
        // A constant offset, and a word that is not sign-extended.
        XCTAssertEqual(try proven([0x9100_4348, pair]), "offsetNotFromMetadata")
        XCTAssertEqual(try proven([ldrsw(8, 19, 16) ^ 0x00c0_0000, add(8, 26, 8), pair]), "offsetNotFromMetadata")
        // An index outside the fields, before the vector, a wrapper around a closure and a field that is no function.
        for offset in [32, 8, 20, 24] {
            XCTAssertEqual(try proven([ldrsw(8, 19, offset), add(8, 26, 8), pair]), "notAFunctionField", "\(offset)")
        }
        // The function and context registers must hold the two words of one place: ldr x4, [x8]; ldr x5, [x26].
        XCTAssertEqual(try proven([ldrsw(8, 19, 16), add(8, 26, 8), 0xf940_0104, 0xf940_0345]), "notALoad")
    }

    /// §8.5: a short function is gone through, so what it does not write is kept; a key of §8.6 is not.
    func testLiteralsKeepWhatAShortFunctionDoesNotWrite() throws {
        let key = SwiftViewTreeLiterals.key
        let symbols: [UInt64: String] = [0x5000: key, 0x6000: "button"]
        let image = try SMImage(Array(try Data(contentsOf: Self.folder.appendingPathComponent("images/stored-o.macho"))))
        /// movz x8, #0xe200, lsl #48; bl the short function; mov x1, x8; bl the key; bl the short one; bl the button.
        func given(_ short: [UInt32]) throws -> [SwiftViewTreeLiterals.Call] {
            let functions: [(UInt64, [UInt32])] = [
                (0x1000, [0xd2fc_4008, bl(0x1004, 0x2000), 0xaa08_03e1, bl(0x100c, 0x5000), bl(0x1010, 0x2000),
                          bl(0x1014, 0x6000), ret]),
                (0x2000, short),
            ]
            let program = SDProgram(starts: functions.map(\.0), body: { index in
                let (start, words) = functions[index]
                return SDBody(start: start, count: words.count, word: { words[$0] }, isData: { _ in false })
            }, stubs: [:])
            var literals = SwiftViewTreeLiterals(program: program, image: image, symbols: symbols)
            var work = SMWork()
            return try literals.calls(0x1000, wanted: [key: [0]], &work)
        }
        // movz x0, #0x6948; ret
        let kept = try given([0xd28d_2900, ret])
        XCTAssertEqual(kept.map { $0.strings[0]?.value }, ["Hi", nil])
        XCTAssertNil(kept.last?.keyCall)
        // The same, and x8 is written: movz x8, #0.
        XCTAssertNil(try given([0xd28d_2900, 0xd280_0008, ret]).first?.strings[0])
    }

    /// §8.8: the register at c that a tail's 64-bit moves bring to a register of i.
    func testTheRegisterThatATailBringsAlong() {
        func origin(_ words: [UInt32]) -> Int? {
            let body = SDBody(start: 0x2000, count: words.count, word: { words[$0] }, isData: { _ in false })
            return SwiftViewTreeTails.origin(5, [.init(body: body, call: words.count - 1)])
        }
        let branch: UInt32 = 0x1400_0100
        XCTAssertEqual(origin([branch]), 5)
        XCTAssertEqual(origin([0xaa14_03e9, 0xaa09_03e5, branch]), 20)  // mov x9, x20; mov x5, x9
        XCTAssertNil(origin([0xd280_0005, branch]))  // mov x5, #0
        XCTAssertNil(origin([0x2a14_03e5, branch]))  // mov w5, w20
        XCTAssertNil(origin([0xf900_03e0, branch]))  // str x0, [sp]
    }

    /// An addition that runs again names another address: a word loaded through its earlier run does not pair
    /// with one loaded through the later run.
    func testAnAdditionThatRunsAgainNamesAnotherAddress() throws {
        let again: UInt32 = 0x8b0a_0288  // add x8, x20, x10
        // A loop: one round loads the function, a later one only the context, of another base.
        XCTAssertEqual(try proven([ldrsw(10, 0, 16), again, 0xb500_0056, 0xf940_0104, 0xf940_0505,
                                   mov(20, 21), 0xb5ff_ff77]), "unlikeOnPaths")
        // The addition in a short function that two calls run, with another base for the second.
        let outlined = try outcome([bl(0x1000, 0x2000), ldrsw(10, 0, 16), bl(0x1008, 0x4000), 0xf940_0104,
                                    mov(20, 21), bl(0x1014, 0x4000), 0xf940_0505, 0x9400_1000, ret],
                                   short: [again, ret])
        XCTAssertEqual(outlined, "notALoad")
    }

    /// No source is followed across a call of a function that holds a word that the decoder refuses. Changed
    /// bytes of `stored-o`; the Python reader states the same.
    func testNoSourceAcrossACalledFunctionWithARefusedWord() throws {
        var bytes = Array(try Data(contentsOf: Self.folder.appendingPathComponent("images/stored-o.macho")))
        func source() throws -> NSDictionary? {
            let document = try SwiftViewTreesReader().read(bytes).canonicalData()
            let object = try XCTUnwrap(JSONSerialization.jsonObject(with: document) as? [String: Any])
            let rows = try XCTUnwrap(object["rows"] as? [[String: Any]])
            let row = try XCTUnwrap(rows.first { $0["id"] as? Int == 279 })
            return (row["source"] as? [String: Any]).map {
                ["type": $0["type"], "field": $0["field"], "optional": $0["optional"]] as NSDictionary
            }
        }
        // `bl swift_retain` becomes a `bl` of the 29-word function at 0x100000dd0.
        bytes.replaceSubrange(0x17d0..<0x17d4, with: [0x80, 0xfd, 0xff, 0x97])
        XCTAssertEqual(try source(), ["type": "Stored.Panel", "field": "cancel", "optional": false] as NSDictionary)
        // A `bl` of that function becomes `ldraa x10, [x12]`.
        bytes.replaceSubrange(0xdf0..<0xdf4, with: [0x8a, 0x05, 0x20, 0xf8])
        XCTAssertNil(try source())
    }

    func testTheStatedReasons() {
        XCTAssertEqual(["unlikeOnPaths", "notALoad", "offsetNotFromMetadata", "metadataNotProven", "functionNotRead",
                        "flowLimit", "notAFunctionField"].map(SwiftViewTreeSources.stated),
                       ["notProven", "notProven", "notProven", "notProven", "functionNotRead", "flowLimit",
                        "notAFunctionField"])
    }

    // MARK: The programs

    func testSourcesAreNeverWrong() throws {
        for program in ["stored", "slots"] {
            for build in ["o", "onone", "osize", "arm64e"] {
                let name = program + "-" + build
                let rows = try Self.rows(name), truth = try Self.truth(name)
                var stored = 0, found = 0, wrong = 0
                // A row without a title is held against every stored action of the truth.
                func same(_ source: [String: Any], _ action: [String: Any]?) -> Bool {
                    action?["form"] as? String == "stored" && source["type"] as? String == action?["type"] as? String
                        && source["field"] as? String == action?["field"] as? String
                        && source["optional"] as? Bool == action?["optional"] as? Bool
                }
                var reasons: [String: Int] = [:]
                for (key, action) in truth where action["form"] as? String == "stored" { stored += 1; _ = key }
                for row in rows where row["kind"] as? String == "action" {
                    let id = row["id"] as? Int
                    let title = rows.first { $0["parent"] as? Int == id && $0["role"] as? String == "title" }?["value"]
                    let root = (row["parent"] as? Int).flatMap { rows[$0]["type"] as? String } ?? ""
                    let expected = truth[root + " " + (title as? String ?? "")]
                    if let reason = row["sourceUnknown"] as? String {
                        reasons[reason + (expected?["form"] as? String == "stored" ? "(stored)" : ""), default: 0] += 1
                    }
                    guard let source = row["source"] as? [String: Any] else { continue }
                    if title == nil ? truth.values.contains(where: { same(source, $0) }) : same(source, expected) {
                        found += 1
                    } else {
                        wrong += 1
                        print("wrong", name, root, title ?? "", source, expected ?? [:])
                    }
                }
                print("8.9", name, "stored", stored, "found", found, "wrong", wrong, reasons.sorted { $0.key < $1.key })
                XCTAssertEqual(wrong, 0, name)
            }
        }
    }
}
