import Foundation
import XCTest
@testable import AIRSCore

final class SwiftWitnessEntriesTests: XCTestCase {
    private static let root = SwiftMetadataFixtures.folder.deletingLastPathComponent()
    private static let examples = root.appendingPathComponent("swift-witness-entries")

    private static func bytes(_ relative: String) throws -> [UInt8] {
        [UInt8](try Data(contentsOf: examples.appendingPathComponent(relative)))
    }

    private static func compare(_ name: String, supplied: Bool) throws {
        let image = root.appendingPathComponent("swift-slot-calls/images/\(name).macho")
        let data = try Data(contentsOf: image)
        let assumptions = supplied ? try bytes("declarations/\(name).json") : nil
        let doc = try SwiftWitnessEntriesReader().read(Array(data), declarations: assumptions)
        let key = name + (supplied ? "-supplied" : "")
        let expected = try Data(contentsOf: examples.appendingPathComponent("expected/\(key).json"))
        let actual = doc.canonicalData()
        if actual != expected {
            let found = try XCTUnwrap(JSONSerialization.jsonObject(with: actual) as? [String: Any])
            let reference = try XCTUnwrap(JSONSerialization.jsonObject(with: expected) as? [String: Any])
            for list in ["entries", "conformances"] {
                let a = try XCTUnwrap(found[list] as? [NSDictionary])
                let b = try XCTUnwrap(reference[list] as? [NSDictionary])
                for (x, y) in zip(a, b) where x != y {
                    return XCTFail("\(key) \(list) \(x) expected \(y)")
                }
            }
        }
        XCTAssertEqual(actual, expected, key)
        XCTAssertEqual(doc.counts.complete + doc.counts.unknown.values.reduce(0, +), doc.entries.count)
        for entry in doc.entries {
            XCTAssertEqual(entry.witnessWord, entry.from + (entry.tableKind == "runtimeWitness" ? 4 : 0))
            if entry.function == nil { XCTAssertNil(entry.incoming) }
        }
    }

    func testCompilerFixturesOnSmallStack() {
        let done = expectation(description: "read witnesses on a small stack")
        let thread = Thread {
            defer { done.fulfill() }
            do {
                for name in ["drawing-o", "drawing-arm64e", "client-o", "client-onone"] {
                    try Self.compare(name, supplied: false)
                    try Self.compare(name, supplied: true)
                }
            } catch {
                XCTFail("\(error)")
            }
        }
        thread.stackSize = 448 * 1024
        thread.start()
        wait(for: [done], timeout: 60)
    }

    func testDeclarationsAreCanonicalAndBound() throws {
        let bytes = try Self.bytes("declarations/client-o.json")
        let wrong = String(repeating: "0", count: 64)
        func refuse(_ input: [UInt8], _ code: String = "invalidDeclarations") {
            XCTAssertThrowsError(try SWDeclarations.parse(input, digest: wrong)) {
                XCTAssertEqual(($0 as? SwiftMetadataRefusal)?.code, code)
            }
        }
        refuse(bytes, "declarationImage")
        refuse(bytes + [10])
        refuse(Array(bytes.dropLast()))
        refuse([UInt8](repeating: 91, count: 256))
        refuse([UInt8](repeating: 32, count: SWDeclarations.maximumBytes + 1))
        let text = String(decoding: bytes, as: UTF8.self)
        for (before, after) in [("\"index\":0", "\"index\":0,\"index\":0"),
                                ("\"index\":1", "\"index\":0"), ("\"index\":0", "\"index\":true"),
                                ("\"index\":0", "\"function\":\"0x4\",\"index\":0"),
                                ("\"parameters\":[]", "\"parameters\":[\"String\"]"),
                                ("\"receiver\":\"instance\"", "\"receiver\":\"class\"")] {
            let changed = text.replacingOccurrences(of: before, with: after)
            XCTAssertNotEqual(text, changed)
            refuse(Array(changed.utf8))
        }
    }

    func testRoleAndPlacementNeedAgreement() throws {
        var owner = SwiftMetadataConformance(address: 0x10, flags: 0)
        owner.protocol.address = 0x20
        var slot = SwiftDispatchSlots.Slot(table: 0x100, tableKind: "protocolWitness", role: "method",
                                           index: 0, declaring: 0x20, declaration: 0x38, instance: true,
                                           from: 0x108, content: "function", function: 0x200)
        let key = SWRequirementKey(owner: "0x20", requirement: "0x38")
        let shape = SwiftWitnessEntries.Signature(receiver: "instance", parameters: ["Int"], result: "Int", effects: "sync")
        let given = SWIndexed(index: 0, declaration: .init(kind: "method", signature: shape))
        let bare = SWInventory(exports: [:], supplied: [:])
        let reader = SWInventory(exports: [:], supplied: [key: given])
        XCTAssertEqual(bare.entry(slot, owner: owner).reason, "declarationMissing")
        XCTAssertEqual(reader.entry(slot, owner: owner).incoming?.witnessTable, "x2")
        let mismatch = SWInventory(exports: [0x20: "$s4Demo5ShapeMp", 0x38: "$s4Demo5ShapeP4areaSiyFTq"],
                                   supplied: [key: given]).entry(slot, owner: owner)
        XCTAssertEqual(mismatch.reason, "declarationMismatch")
        XCTAssertEqual(mismatch.function, 0x200)
        XCTAssertNil(mismatch.incoming)
        slot.async = true
        XCTAssertEqual(reader.entry(slot, owner: owner).reason, "declarationMismatch")
        slot.reason = "unrecognizedFlags"
        XCTAssertEqual(reader.entry(slot, owner: owner).reason, "unrecognizedFlags")
        let modify = SwiftWitnessEntries.Signature(receiver: "instance", parameters: [], result: "Void", effects: "sync")
        XCTAssertNil(modify.placement(kind: "readCoroutine", calleeAllocated: false))
        XCTAssertNil(modify.placement(kind: "modifyCoroutine", calleeAllocated: true))
        XCTAssertEqual(modify.placement(kind: "modifyCoroutine", calleeAllocated: false)?.coroutineBuffer, "x0")
    }

    func testExportBoundsAndExactNames() throws {
        let proto = "$s4Demo5ShapeMp", symbol = "$s4Demo5ShapeP4areaSiyFTq"
        let edge = Array(("_" + proto).utf8)
        let trie: [UInt8] = [0, 1] + edge + [0, UInt8(edge.count + 4), 2, 0, 32, 0]
        XCTAssertEqual(try SWExports.trie(trie, base: 4096), [4128: proto])
        XCTAssertThrowsError(try SWExports.trie(trie, base: .max))
        for bad: [UInt8] in [[], [0], [0, 1, 65, 0, 0], [0, 1, 0, 4, 0, 0], [0, 1, 65, 0, 3, 0, 0],
                             [0, 1, 65, 0, 8], [1, 0, 0], Array(repeating: 128, count: 11)] {
            XCTAssertThrowsError(try SWExports.trie(bad, base: 0))
        }
        XCTAssertEqual(SWExports.declaration(owner: proto, requirement: symbol)?.kind, "method")
        XCTAssertNil(SWExports.declaration(owner: proto, requirement: symbol + "X"))
    }

    func testConflictingIdentityCannotBeSupplied() {
        var owner = SwiftMetadataConformance(address: 0x10, flags: 0)
        owner.protocol.address = 0x20
        owner.protocol.name = "Demo.Other"
        let slot = SwiftDispatchSlots.Slot(table: 0x100, tableKind: "protocolWitness", role: "method",
                                          index: 0, declaring: 0x20, declaration: 0x38, instance: true,
                                          from: 0x108, content: "function", function: 0x200)
        let key = SWRequirementKey(owner: "0x20", requirement: "0x38")
        let signature = SwiftWitnessEntries.Signature(receiver: "instance", parameters: [], result: "Int", effects: "sync")
        let item = SWIndexed(index: 0, declaration: .init(kind: "method", signature: signature))
        for exports: [UInt64: String] in [
            [0x20: "$s4Demo5ShapeMp", 0x38: "$s4Demo5ShapeP4areaSiyFTq"],
            [0x20: "$s4Demo5OtherMp", 0x38: "$s4Demo5ShapeP4areaSiyFTq"],
            [0x20: "$s4Demo5ShapeMp"]
        ] {
            let reader = SWInventory(exports: exports, supplied: [key: item])
            let row = reader.entry(slot, owner: owner)
            XCTAssertEqual(row.reason, "declarationMismatch")
            XCTAssertEqual(row.function, 0x200)
            XCTAssertNil(row.signature)
            XCTAssertNil(row.incoming)
        }
    }
}
