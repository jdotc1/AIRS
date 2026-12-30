import Foundation
import XCTest
@testable import AIRSCore

final class SwiftMetadataComparisonTests: XCTestCase {
    private let pairs = [("library", "client"), ("kinds-onone", "kinds-o"), ("kinds-onone", "names-off"),
                         ("kinds-onone", "reflection-off"), ("generics", "views")]

    private func data(_ name: String) throws -> Data {
        try Data(contentsOf: SwiftMetadataFixtures.folder.appendingPathComponent("expected/\(name).json"))
    }

    private func object(_ comparison: SwiftMetadataComparison) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: comparison.canonicalData()) as? [String: Any])
    }

    /// The document with its sides exchanged, as §8.4 words it.
    private func mirrored(_ value: Any) -> Any {
        let names = ["before": "after", "after": "before", "added": "removed", "removed": "added",
                     "gapBefore": "gapAfter", "gapAfter": "gapBefore", "unobservedBefore": "unobservedAfter",
                     "unobservedAfter": "unobservedBefore", "ambiguousBefore": "ambiguousAfter",
                     "ambiguousAfter": "ambiguousBefore", "unkeyedBefore": "unkeyedAfter",
                     "unkeyedAfter": "unkeyedBefore"]
        if let list = value as? [Any] { return list.map(mirrored) }
        guard let object = value as? [String: Any] else { return value }
        var result: [String: Any] = [:]
        for (key, entry) in object {
            let swapped = key == "disposition" ? (entry as? String).flatMap { names[$0] } : nil
            result[names[key] ?? key] = swapped ?? mirrored(entry)
        }
        return result
    }

    func testIdentityAndSymmetry() throws {
        for (first, second) in pairs {
            for name in [first, second] {
                let same = try SwiftMetadataComparison(before: try data(name), after: try data(name))
                XCTAssertFalse(same.hasDifferences, name)
                XCTAssertFalse(same.rows.contains { $0.disposition == .unobserved }, name)
            }
            let forward = try SwiftMetadataComparison(before: try data(first), after: try data(second))
            let backward = try SwiftMetadataComparison(before: try data(second), after: try data(first))
            XCTAssertEqual(try object(backward) as NSDictionary, mirrored(try object(forward)) as? NSDictionary,
                           "\(first) \(second)")
            for item in SwiftMetadataComparison.Item.allCases {
                let total = forward.totals[item]
                let paired = total.unchanged + total.changed + total.notCompared
                XCTAssertEqual(total.before, paired + total.removed + total.unobservedBefore
                    + total.ambiguousBefore + total.unkeyedBefore)
                XCTAssertEqual(total.after, paired + total.added + total.unobservedAfter
                    + total.ambiguousAfter + total.unkeyedAfter)
            }
        }
    }

    func testBothInitializersAgree() throws {
        for (first, second) in pairs {
            let fromData = try SwiftMetadataComparison(before: try data(first), after: try data(second))
            let fromDocuments = try SwiftMetadataComparison(
                before: try SwiftMetadataDocument.decode(try data(first)),
                after: try SwiftMetadataDocument.decode(try data(second)))
            XCTAssertEqual(fromData.canonicalData(), fromDocuments.canonicalData(), "\(first) \(second)")
        }
    }

    // MARK: Small documents

    private func document(_ edit: (inout SwiftMetadataDocument) -> Void) throws -> SwiftMetadataDocument {
        var document = try SwiftMetadataDocument.decode(try data("plain-c"))
        document.sections = ["__swift5_types", "__swift5_protos", "__swift5_fieldmd"].enumerated().map {
            SwiftMetadataSection(name: $0.element, address: UInt64($0.offset * 4), bytes: 0)
        }
        edit(&document)
        return document
    }

    private func type(_ name: String, at address: UInt64 = 4, fields: [String] = [],
                      superclass: String? = nil) -> SwiftMetadataType {
        var type = SwiftMetadataType(address: address, kind: "class", name: name, section: "__swift5_types",
                                     flags: 16)
        type.fieldMetadata = "read"
        type.superclass = superclass.map { SwiftMetadataTypeRef(text: $0) }
        type.fields = fields.map {
            var field = SwiftMetadataField()
            field.name = $0
            field.type = SwiftMetadataTypeRef(text: "Swift.Int")
            return field
        }
        return type
    }

    func testStringsAreTheirBytes() throws {
        let composed = "\u{e9}", decomposed = "e\u{301}"
        XCTAssertEqual(composed, decomposed, "Swift calls them equal; the contract does not")
        let before = try document {
            $0.types = [type("M." + composed), type("M.S", at: 8, fields: [composed], superclass: composed)]
        }
        let after = try document {
            $0.types = [type("M." + decomposed), type("M.S", at: 8, fields: [decomposed], superclass: decomposed)]
        }
        let result = try SwiftMetadataComparison(before: before, after: after)
        XCTAssertEqual(result.rows.map(\.disposition), [.changed, .added, .removed])
        // "M.S" < "M.e\u{301}" < "M.\u{e9}" by bytes.
        XCTAssertEqual(result.rows.map { Array($0.key[0].utf8) },
                       ["M.S", "M." + decomposed, "M." + composed].map { Array($0.utf8) })
        XCTAssertEqual(result.rows[0].changes.map(\.facet), ["superclass"])
        XCTAssertEqual(result.rows[0].fields.map(\.disposition), [.added, .removed])
        XCTAssertEqual(result.totals.type.changed, 1)
        XCTAssertNotEqual(result, try SwiftMetadataComparison(before: after, after: before))
    }

    // MARK: Limits

    private func refusal(_ before: SwiftMetadataDocument, _ after: SwiftMetadataDocument) -> String? {
        do {
            _ = try SwiftMetadataComparison(before: before, after: after)
            return nil
        } catch {
            return (error as? SwiftMetadataRefusal)?.code ?? "\(error)"
        }
    }

    private func withNames(_ names: [String]) throws -> SwiftMetadataDocument {
        try document {
            var item = SwiftMetadataProtocol(address: 4, name: "P", flags: 3)
            item.associatedTypes = names
            $0.protocols = [item]
        }
    }

    func testItemLimit() throws {
        // The row, its key, its one change and the elements of the two lists.
        let before = try withNames(Array(repeating: "a", count: 1_000_000))
        XCTAssertNil(refusal(before, try withNames(Array(repeating: "b", count: 999_997))))
        XCTAssertEqual(refusal(before, try withNames(Array(repeating: "b", count: 999_998))), "documentLimit")
    }

    func testByteLimit() throws {
        // "protocol", "P", "changed" and "associatedTypes" are 31 bytes.
        let first = 67_108_864, second = 134_217_728 - 31 - first
        let before = try withNames([String(repeating: "a", count: first)])
        XCTAssertNil(refusal(before, try withNames([String(repeating: "b", count: second)])))
        XCTAssertEqual(refusal(before, try withNames([String(repeating: "b", count: second + 1)])),
                       "documentLimit")
    }

    // MARK: Input

    /// Hashing or comparing one of these strings as a `String` takes minutes.
    func testLongRunsOfCombiningMarksTakeLinearTime() throws {
        let hostile = "a" + String(repeating: "\\u0301\\u0316", count: 200_000)
        func canonical(_ edit: (inout SwiftMetadataDocument) -> Void) throws -> String {
            String(decoding: try document(edit).canonicalData(), as: UTF8.self)
        }
        func compare(_ text: String, line: UInt = #line) -> (result: SwiftMetadataComparison?, refusal: String?) {
            let data = Data(text.utf8)
            let start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
            defer {
                let spent = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start
                XCTAssertLessThan(spent, 5_000_000_000, "CPU nanoseconds", line: line)
            }
            do {
                return (try SwiftMetadataComparison(before: data, after: data), nil)
            } catch {
                return (nil, (error as? SwiftMetadataRefusal)?.code ?? "\(error)")
            }
        }
        XCTAssertEqual(compare("{\"\(hostile)\":1}\n").refusal, "modelMismatch")

        let declined = try canonical {
            $0.sections[1].records = 1
            $0.sections[1].declined = ["MARKS": 1]
        }
        XCTAssertNil(compare(declined).refusal)
        XCTAssertEqual(compare(declined.replacingOccurrences(of: "MARKS", with: hostile)).refusal, "invalidDocument")

        // The value of one type reference; the key that counts it stays short.
        let reference = try canonical {
            var item = type("M.A")
            item.superclass = SwiftMetadataTypeRef(declined: "MARKS")
            $0.types = [item]
            $0.sections[0].records = 1
            $0.sections[0].read = 1
            $0.typeReferences.total = 1
            $0.typeReferences.declined = ["MARKS": 1]
        }
        XCTAssertNil(compare(reference).refusal)
        let value = try XCTUnwrap(reference.range(of: "\"declined\":\"MARKS\""))
        XCTAssertEqual(compare(reference.replacingCharacters(in: value, with: "\"declined\":\"\(hostile)\"")).refusal,
                       "invalidDocument")

        let metadata = try canonical {
            var item = type("M.A")
            item.fieldMetadata = "MARKS"
            $0.types = [item]
            $0.sections[0].records = 1
            $0.sections[0].read = 1
        }
        XCTAssertEqual(compare(metadata.replacingOccurrences(of: "MARKS", with: hostile)).refusal, "invalidDocument")

        let named = try canonical {
            $0.types = [type("MARKS")]
            $0.sections[0].records = 1
            $0.sections[0].read = 1
        }
        let same = compare(named.replacingOccurrences(of: "MARKS", with: hostile))
        XCTAssertNil(same.refusal)
        XCTAssertEqual(same.result?.totals.type.unchanged, 1)
    }

    func testInputRefusals() throws {
        let good = try data("plain-c")
        let text = String(decoding: good, as: UTF8.self)
        func code(_ input: Data) -> String? {
            do {
                _ = try SwiftMetadataComparison(before: input, after: good)
                return nil
            } catch {
                return (error as? SwiftMetadataRefusal)?.code ?? "\(error)"
            }
        }
        XCTAssertNil(code(good))
        XCTAssertEqual(code(Data(count: 268_435_457)), "documentLimit")
        XCTAssertEqual(code(good.dropLast()), "invalidDocument")
        XCTAssertEqual(code(Data("[]\n".utf8)), "modelMismatch")
        XCTAssertEqual(code(Data("[ ]\n".utf8)), "invalidDocument")
        XCTAssertEqual(code(Data(text.replacingOccurrences(of: "runtime-metadata-v1", with: "runtime-metadata-v2").utf8)),
                       "modelMismatch")
        let unordered = try document { $0.types = [type("M.B", at: 8), type("M.A")] }
        XCTAssertThrowsError(try SwiftMetadataDocument.decode(unordered.canonicalData()))
        let unknown = try document {
            var item = type("M.A")
            item.kind = "actor"
            $0.types = [item]
        }
        XCTAssertThrowsError(try SwiftMetadataDocument.decode(unknown.canonicalData()))
    }
}
