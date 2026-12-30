import Foundation
import XCTest
@testable import AIRSCore

/// The join of a function map with the findings of an audit. The reports are made here from the function
/// starts of owned images; what each table holds comes from the compiler's truth files.
final class SwiftFunctionRolesTests: XCTestCase {
    private typealias Documents = (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap)

    private struct Function {
        var start: String
        var name: String? = nil
        var boundary = "lc_function_starts"
    }

    private var folder: URL {
        SwiftMetadataFixtures.folder.deletingLastPathComponent().appendingPathComponent("swift-function-map")
    }

    private func read(_ image: String) throws -> Documents {
        let data = try Data(contentsOf: folder.appendingPathComponent("images/\(image).macho"))
        return try SwiftFunctionMapReader().readWithMetadata(Array(data))
    }

    private func report(_ functions: [Function], sha256: String, architecture: String = "arm64") throws
        -> AuditReport {
        let findings: [[String: Any]] = functions.enumerated().map { index, function in
            var info: [String: Any] = ["address": function.start, "end_address": "0xffffffff",
                                       "image_offset": function.start, "size": 4,
                                       "boundary_source": function.boundary]
            info["name"] = function.name ?? ""
            return ["id": "finding-\(index)", "function": info, "verdict": "unresolved", "coverage": "none",
                    "mode": "none", "scope": "metadata_only", "reason_codes": [String](),
                    "checked_pcs": [String](), "instruction_count": 1, "evidence": [String](),
                    "limitations": [String]()]
        }
        let object: [String: Any] = [
            "schema_version": 1, "report_kind": "airs.audit",
            "generator": ["name": "airs", "version": "0", "analysis_model_version": "test"],
            "image": ["display_name": "owned", "architecture": architecture, "cpu_subtype": 0,
                      "container_sha256": sha256, "slice_sha256": sha256, "slice_offset": 0, "slice_size": 1,
                      "preferred_base": "0x0", "file_type": "dylib"],
            "summary": ["function_count": findings.count, "agreement_count": 0, "inconsistency_count": 0,
                        "unresolved_count": findings.count, "metadata_entry_count": 0, "checked_pc_count": 0],
            "issues": [String](), "metadata_ranges": [String](), "findings": findings, "limitations": [String]()]
        // Decoded without the checks of an import, which a report made of starts alone does not pass.
        return try JSONDecoder().decode(AuditReport.self,
                                        from: JSONSerialization.data(withJSONObject: object))
    }

    private func roles(_ documents: Documents, _ functions: [Function]) throws -> SwiftFunctionRoles {
        try SwiftFunctionRoles(map: documents.functions, metadata: documents.metadata,
                               report: report(functions, sha256: documents.functions.image.sha256,
                                              architecture: documents.functions.image.architecture))
    }

    private func hex(_ address: UInt64) -> String { "0x" + String(address, radix: 16) }

    // MARK: Truth

    /// Every entry that the truth files name, as "kind address owner number".
    private func truth(_ image: String) throws -> (expected: [String], starts: [String]) {
        let file = try Data(contentsOf: folder.appendingPathComponent("truth/\(image).json"))
        let truth = try XCTUnwrap(JSONSerialization.jsonObject(with: file) as? [String: Any])
        let symbols = try XCTUnwrap(truth["symbols"] as? [String: Any])
        let records = truth["records"] as? [String: [Any]] ?? [:]
        func address(_ symbol: Any?) -> String? {
            guard let symbol = symbol as? String else { return nil }
            return symbols[records[symbol]?.first as? String ?? symbol] as? String
        }
        func list(_ object: [String: Any], _ key: String) -> [[String: Any]] {
            object[key] as? [[String: Any]] ?? []
        }
        var expected: [String] = []
        func expect(_ kind: String, _ symbol: Any?, _ owner: String, _ number: Int) {
            if let address = address(symbol) { expected.append("\(kind) \(address) \(owner) \(number)") }
        }
        for type in list(truth, "types") {
            let name = try XCTUnwrap(type["name"] as? String)
            expect("accessor", type["accessor"], name, 0)
            expect("completion", type["completion"], name, 0)
            for (index, method) in list(type, "methods").enumerated() {
                expect("method", method["function"], name, index + 1)
            }
            for (index, override) in list(type, "overrides").enumerated() {
                expect("override", override["function"], name, index + 1)
            }
        }
        var requirements: [String: [Int]] = [:]
        for item in list(truth, "protocols") {
            let name = try XCTUnwrap(item["name"] as? String)
            let flags = list(item, "requirements").map { $0["flags"] as? Int ?? -1 }
            requirements[name] = flags
            for (index, requirement) in list(item, "requirements").enumerated()
            where (1...6).contains(flags[index] & 0xf) {
                expect("default", requirement["default"], name, index + 1)
            }
        }
        for item in list(truth, "conformances") {
            let type = item["type"] as? String ?? "", name = item["protocol"] as? String ?? ""
            if item["protocolAddress"] is String, let flags = requirements[name],
               let slots = (item["witnessTable"] as? [String: Any])?["slots"] as? [Any] {
                for (index, flag) in flags.enumerated() where (1...6).contains(flag & 0xf) {
                    expect("witness", slots[index + 1], type, index + 1)
                }
            }
            for (index, witness) in list(item, "resilient").enumerated() where witness["listed"] as? Bool == true {
                expect("resilientWitness", witness["function"], type, index + 1)
            }
        }
        for (key, kind) in [("asyncEntries", "asyncEntry"), ("asyncReturns", "asyncReturn"),
                            ("asyncContinuations", "asyncContinuation")] {
            for (index, part) in (truth[key] as? [[String]] ?? []).enumerated() {
                expect(kind, part[1], "-", index + 1)
            }
        }
        let starts = Set(symbols.values.compactMap { $0 as? String }).sorted()
        return (expected.sorted(), starts)
    }

    private func number(_ role: SwiftFunctionRole) -> Int {
        let label = role.kind == .default || role.kind == .witness ? "Requirement" : "Position"
        let value = role.facts.first { $0.label == label }?.value ?? "0"
        return Int(value.prefix { $0.isNumber }) ?? -1
    }

    func testRolesAreThoseOfTheCompilersTruth() throws {
        var kinds: Set<SwiftFunctionRole.Kind> = []
        for image in ["tables", "tables-arm64e", "resilient", "resilient-client", "linked"] {
            let documents = try read(image)
            let (expected, starts) = try truth(image)
            let joined = try roles(documents, starts.map { Function(start: $0) })
            var found: [String] = []
            for (index, start) in starts.enumerated() {
                let id = "finding-\(index)"
                let all = joined.roles(id, limit: .max)
                XCTAssertEqual(all.count, joined.count(id), image)
                XCTAssertEqual(all.map(\.id), all.map(\.id).sorted(), "document order in \(image)")
                XCTAssertEqual(joined.searchText(id).isEmpty, all.isEmpty, image)
                XCTAssertLessThanOrEqual(joined.searchText(id).utf8.count, SwiftFunctionRoles.searchTextLimit)
                for role in all {
                    kinds.insert(role.kind)
                    found.append("\(role.kind.rawValue) \(start) \(role.owner ?? "-") \(number(role))")
                }
            }
            XCTAssertEqual(found.sorted(), expected, image)
            XCTAssertEqual(joined.entriesWithoutFinding, 0, image)
            XCTAssertEqual(joined.eligible, starts.count, image)
            XCTAssertEqual(joined.matched, Set(expected.map { $0.split(separator: " ")[1] }).count, image)
            XCTAssertEqual(joined.everyListedTableRead, documents.functions.isComplete, image)
        }
        XCTAssertEqual(kinds, Set(SwiftFunctionRole.Kind.allCases))
    }

    // MARK: Words

    func testSummariesAndFacts() throws {
        let documents = try read("tables")
        let (_, starts) = try truth("tables")
        let joined = try roles(documents, starts.map { Function(start: $0) })
        let all = starts.indices.flatMap { joined.roles("finding-\($0)", limit: .max) }
        func first(_ pattern: String) throws -> SwiftFunctionRole {
            try XCTUnwrap(all.first { $0.summary.range(of: pattern, options: .regularExpression) != nil }, pattern)
        }
        let getter = try first("^Getter, method [0-9]+ of Tables\\.Shape$")
        XCTAssertEqual(getter.ownerKind, "class")
        XCTAssertFalse(getter.isPrivateOwner)
        XCTAssertTrue(getter.facts.contains { $0.label == "Instance or static" && $0.value == "Instance" })
        _ = try first("^Method [0-9]+ of Tables\\.Shape$")
        let override = try first("^Override of a method of Tables\\.Shape in Tables\\.Square$")
        XCTAssertTrue(override.facts.contains { $0.label == "Overridden class" && $0.value == "Tables.Shape" })
        _ = try first("^Metadata accessor of Tables\\.Shape$")
        _ = try first("^Witness table entry for requirement [0-9]+ of Tables\\.[A-Za-z]+ in Tables\\.[A-Za-z]+$")
        let part = try first("^Entry part of an async function$")
        XCTAssertNil(part.owner)
        let asynchronous = try XCTUnwrap(all.first { role in
            role.kind == .method && role.facts.contains { $0.label == "Async" } })
        XCTAssertTrue(asynchronous.facts.contains { $0.label == "Part named" })
        XCTAssertFalse(all.contains { $0.summary.contains("implement") })
        for role in all {
            XCTAssertEqual(Set(role.facts.map(\.label)).count, role.facts.count, role.summary)
        }
        // Two private types of one name are told apart by their descriptors.
        let hidden = all.filter { $0.isPrivateOwner && $0.kind == .accessor }
        XCTAssertGreaterThan(hidden.count, 1)
        for role in hidden {
            XCTAssertTrue(role.summary.contains("(private, descriptor 0x"), role.summary)
            XCTAssertTrue(role.facts.contains { $0.label == "Private descriptor" })
        }

        var renamed = documents
        let twins = renamed.metadata.types.indices.filter { renamed.metadata.types[$0].private }.prefix(2)
        XCTAssertEqual(twins.count, 2)
        for index in twins {
            let address = renamed.metadata.types[index].address
            let at = try XCTUnwrap(renamed.functions.types.firstIndex { $0.address == address })
            renamed.functions.types[at].name = "Tables.\u{202e}Twin\n"
        }
        let marked = try roles(renamed, starts.map { Function(start: $0) })
        let summaries = Set(starts.indices.flatMap { marked.roles("finding-\($0)", limit: .max) }
            .filter { $0.kind == .accessor && $0.summary.contains("Twin") }.map(\.summary))
        XCTAssertEqual(summaries.count, 2, "\(summaries)")
        XCTAssertTrue(summaries.allSatisfy { $0.hasPrefix("Metadata accessor of Tables.\\u{202e}Twin\\u{a} (") })
    }

    func testNamesAreMadeVisibleAndCut() {
        XCTAssertEqual(SwiftFunctionRoleWords.visible("App.Item"), "App.Item")
        XCTAssertEqual(SwiftFunctionRoleWords.visible("Größe"), "Größe")
        XCTAssertEqual(SwiftFunctionRoleWords.visible("a\u{0}b\u{7f}\u{85}\u{200f}\u{2066}\u{61c}"),
                       "a\\u{0}b\\u{7f}\\u{85}\\u{200f}\\u{2066}\\u{61c}")
        XCTAssertEqual(SwiftFunctionRoleWords.visible("abcdef", limit: 3), "abc\u{2026}")
        // The cut goes by scalars, so a name with accents that fits is whole.
        XCTAssertEqual(SwiftFunctionRoleWords.visible("Größe", limit: 5), "Größe")
        let marked = SwiftFunctionRoleWords.visible("a" + String(repeating: "\u{301}", count: 30), limit: 18)
        XCTAssertEqual(Array(marked.utf8), Array(("a" + String(repeating: "\u{301}", count: 16) + "\\u{301}\u{2026}").utf8))
    }

    // MARK: The join

    func testAnotherImageAndAnotherArchitectureAreRefused() throws {
        let documents = try read("tables")
        let sha = documents.functions.image.sha256
        func refusal(_ report: AuditReport) -> SwiftFunctionRoles.Refusal? {
            do {
                _ = try SwiftFunctionRoles(map: documents.functions, metadata: documents.metadata, report: report)
                return nil
            } catch { return error }
        }
        XCTAssertNil(refusal(try report([], sha256: sha)))
        XCTAssertEqual(refusal(try report([], sha256: String(repeating: "0", count: 64))), .differentImage)
        XCTAssertEqual(refusal(try report([], sha256: sha, architecture: "arm64e")), .differentArchitecture)
        let other = try read("tables-arm64e")
        XCTAssertEqual(refusal(try report([], sha256: other.functions.image.sha256, architecture: "arm64e")),
                       .differentArchitecture)
    }

    func testOnlyTheStartOfAFunctionWithItsOwnBoundaryIsJoined() throws {
        let documents = try read("tables")
        let method = try XCTUnwrap(documents.functions.types.lazy.flatMap(\.methods).first)
        let start = try XCTUnwrap(method.function.function)
        let padded = "0x" + String(repeating: "0", count: 16 - String(start, radix: 16).count)
            + String(start, radix: 16)
        let joined = try roles(documents, [
            Function(start: padded), Function(start: hex(start)), Function(start: hex(start + 4)),
            Function(start: hex(start), boundary: "lc_function_starts_text_end")])
        XCTAssertGreaterThan(joined.count("finding-0"), 0)
        XCTAssertEqual(joined.roles("finding-0", limit: .max), joined.roles("finding-1", limit: .max))
        XCTAssertEqual(joined.roles("finding-0", limit: 1).count, 1)
        XCTAssertEqual(joined.roles("finding-0", limit: 0), [])
        XCTAssertEqual(joined.count("finding-2"), 0, "an address inside a function")
        XCTAssertEqual(joined.count("finding-3"), 0, "another boundary source")
        XCTAssertEqual(joined.count("no such finding"), 0)
        XCTAssertEqual(joined.matched, 2)
        XCTAssertEqual(joined.eligible, 3)
        XCTAssertEqual(joined.excludedByBoundary, ["lc_function_starts_text_end": 1])
        XCTAssertEqual(joined.entriesWithoutFinding,
                       documents.functions.entries.functions - joined.count("finding-0"))
    }

    func testManyEntriesOnOneStartAndTablesThatWereNotRead() throws {
        var documents = try read("tables")
        let at = try XCTUnwrap(documents.functions.types.firstIndex { !$0.methods.isEmpty })
        let one = documents.functions.types[at].methods[0]
        documents.functions.types[at].methods = (0..<5_000).map { index in
            var method = one
            method.index = index
            return method
        }
        let start = hex(try XCTUnwrap(one.function.function))
        let joined = try roles(documents, [Function(start: start)])
        XCTAssertGreaterThanOrEqual(joined.count("finding-0"), 5_000)
        XCTAssertEqual(joined.roles("finding-0", limit: 50).count, 50)
        XCTAssertLessThanOrEqual(joined.searchText("finding-0").utf8.count, SwiftFunctionRoles.searchTextLimit)
        XCTAssertTrue(joined.searchText("finding-0").contains(documents.functions.types[at].name))

        XCTAssertTrue(joined.everyListedTableRead)
        documents.functions.declinedParts = ["methods:unmappedAddress": 1]
        XCTAssertFalse(try roles(documents, []).everyListedTableRead)
    }

    /// Twelve overrides of imported methods on one start: each is found by the name it imports.
    func testSearchTakesEveryImportedName() throws {
        var documents = try read("tables")
        let at = try XCTUnwrap(documents.functions.types.firstIndex { !$0.overrides.isEmpty })
        let one = documents.functions.types[at].overrides[0]
        let names = (0..<12).map { "_imported\($0)x" }
        documents.functions.types[at].overrides = names.enumerated().map { index, name in
            var override = one
            override.index = index
            override.method = .init(symbol: name)
            return override
        }
        let joined = try roles(documents, [Function(start: hex(try XCTUnwrap(one.function.function)))])
        for name in names {
            XCTAssertTrue(joined.searchText("finding-0").contains(name), name)
        }
    }

    func testOnlyTheLargestBoundarySourcesAreListed() throws {
        var sources = ["b", "a"]
        sources += (0..<10).flatMap { Array(repeating: "source\($0)", count: $0 == 7 ? 3 : 2) }
        let joined = try roles(try read("tables"), sources.map { Function(start: "0x1000", boundary: $0) })
        let excluded = joined.excludedSummary
        XCTAssertEqual(excluded.largest.map(\.name), ["source7", "source0", "source1", "source2", "source3",
                                                      "source4", "source5", "source6"])
        XCTAssertEqual(excluded.largest.map(\.findings), [3, 2, 2, 2, 2, 2, 2, 2])
        XCTAssertEqual(excluded.otherSources, 4)
        XCTAssertEqual(excluded.otherFindings, 6)
        XCTAssertEqual(SwiftExcludedBoundaries(["b": 1, "a": 1]).largest.map(\.name), ["a", "b"])
        XCTAssertEqual(SwiftExcludedBoundaries(["a": 1]).otherSources, 0)
    }

    func testUnnamedFindings() throws {
        let names: [String?] = ["", "sub_100004f3c", "sub_0100004f3c", "sub_100004f3d", "sub_100004F3C", "sub_",
                                "sub_+100004f3c", "_main", nil]
        let report = try report(names.map { Function(start: "0x0000000100004f3c", name: $0) },
                                sha256: String(repeating: "a", count: 64))
        XCTAssertEqual(report.findings.map(\.isUnnamed), [true, true, true, false, false, false, false, false, true])
    }

    /// A slice of a program in another language joins with nothing, and says that it holds no such tables.
    func testAnImageWithoutSwiftSectionsSaysSo() throws {
        let file = SwiftMetadataFixtures.folder.appendingPathComponent("images/plain-c.macho")
        let documents = try SwiftFunctionMapReader().readWithMetadata(Array(Data(contentsOf: file)))
        let joined = try roles(documents, [Function(start: "0x1000")])
        XCTAssertFalse(joined.hasSwiftSections)
        XCTAssertEqual(joined.matched, 0)
        XCTAssertEqual(joined.eligible, 1)
        XCTAssertTrue(try roles(try read("tables"), []).hasSwiftSections)
    }

    /// Many entries share each start here. The time must follow their number.
    func testCostOfALargeMap() throws {
        var documents = try read("tables")
        var map = SwiftFunctionMap(image: documents.functions.image)
        let types = 200, methods = 1_000, starts = 6_000
        map.types = (0..<types).map { type in
            var entry = SwiftFunctionMap.NominalType(address: UInt64(0x1000 + type * 8), kind: "class",
                                                     name: "Made.Type\(type)")
            entry.methods = (0..<methods).map { index in
                var method = SwiftFunctionMap.Method(index: index, address: UInt64(index * 8))
                method.kind = "method"
                method.function.function = UInt64(0x100000 + (type * methods + index) % starts * 4)
                return method
            }
            return entry
        }
        documents.functions = map
        let report = try report((0..<starts).map { Function(start: hex(UInt64(0x100000 + $0 * 4))) },
                                sha256: map.image.sha256)
        // The processor time of this thread, which other work on the machine hardly changes.
        let begin = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        let joined = try SwiftFunctionRoles(map: documents.functions, metadata: documents.metadata, report: report)
        let seconds = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - begin) / 1e9
        XCTAssertEqual(joined.matched, starts)
        XCTAssertLessThan(seconds, 20, "Under a second here")
    }
}
