import Foundation
import XCTest
@testable import AIRSCore

final class ObservationRuleTests: XCTestCase {
    private let oldID = "airsf-" + String(repeating: "a", count: 64)
    private let newID = "airsf-" + String(repeating: "b", count: 64)

    /// The table the Python tests read, so that both sides are held to one rule.
    func testSharedTableHoldsBothRules() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        let data = try Data(contentsOf: root.appendingPathComponent("fixtures/moved-functions/observation-rule.json"))
        let table = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let base = try XCTUnwrap(table["base"] as? [String: Any])
        let cases = try XCTUnwrap(table["cases"] as? [[String: Any]])
        XCTAssertFalse(cases.isEmpty)
        func finding(_ replacements: Any?) throws -> Finding {
            let replaced = base.merging(try XCTUnwrap(replacements as? [String: Any])) { _, new in new }
            return try JSONDecoder().decode(Finding.self, from: JSONSerialization.data(withJSONObject: replaced))
        }
        for item in cases {
            let name = try XCTUnwrap(item["name"] as? String)
            let before = try finding(item["before"]), after = try finding(item["after"])
            for (rule, key) in [(ComparisonObservationRule?.none, "equal_v1"), (.some(.findingObservationV2), "equal_v2")] {
                let expected = try XCTUnwrap(item[key] as? Bool, "\(name): \(key)")
                let equal = try FindingObservationSignature(before, rule: rule)
                    == FindingObservationSignature(after, rule: rule)
                XCTAssertEqual(equal, expected, "\(name): \(key)")
            }
        }
    }

    func testCanonicallyEquivalentTextStaysDifferent() throws {
        func finding(_ observed: String) throws -> Finding {
            let data = try JSONSerialization.data(withJSONObject: self.finding(start: 0x1000, id: oldID, observed: observed))
            return try JSONDecoder().decode(Finding.self, from: data)
        }
        let composed = try finding("\u{00E9}"), decomposed = try finding("e\u{0301}")
        for rule in [ComparisonObservationRule?.none, .findingObservationV2] {
            XCTAssertNotEqual(try FindingObservationSignature(composed, rule: rule),
                              try FindingObservationSignature(decomposed, rule: rule))
        }
    }

    func testDocumentWithoutTheKeyIsJudgedByTheOldRule() throws {
        let (before, after) = try movedPair()
        for basis in ["unique_symbol", "manual_review"] {
            let changed = try comparison(basis: basis, change: "changed")
            XCTAssertNil(changed.comparison.observationRule)
            XCTAssertNoThrow(try changed.validateMatchedChangeLabels(baselineData: before, currentData: after))
            let unchanged = try comparison(basis: basis, change: "unchanged")
            XCTAssertThrowsError(try unchanged.validateMatchedChangeLabels(baselineData: before, currentData: after))
        }
    }

    func testDocumentNamingTheRuleReadsAMovedFunctionAsUnchanged() throws {
        let (before, after) = try movedPair()
        for basis in ["unique_symbol", "manual_review"] {
            let unchanged = try comparison(basis: basis, change: "unchanged", rule: "finding-observation-v2")
            XCTAssertNoThrow(try unchanged.validateMatchedChangeLabels(baselineData: before, currentData: after))
            let changed = try comparison(basis: basis, change: "changed", rule: "finding-observation-v2")
            XCTAssertThrowsError(try changed.validateMatchedChangeLabels(baselineData: before, currentData: after))
        }
    }

    func testRuleSurvivesARoundTripAndAnAbsentKeyStaysAbsent() throws {
        for rule in [String?.none, "finding-observation-v2"] {
            let report = try comparison(basis: "unique_symbol", change: "unchanged", rule: rule.map { $0 as Any })
            let encoded = try JSONEncoder().encode(report)
            let object = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
            let context = try XCTUnwrap(object["comparison"] as? [String: Any])
            XCTAssertEqual(context["observation_rule"] as? String, rule)
            XCTAssertEqual(context.keys.contains("observation_rule"), rule != nil)
            XCTAssertEqual(try ComparisonReport.decode(encoded).comparison.observationRule?.rawValue, rule)
        }
    }

    func testUnknownRuleIsRefused() throws {
        let unknown: [Any] = ["finding-observation-v3", "finding-observation-v1", "Finding-Observation-V2",
                              "finding-observation-v2 ", "", 2, true, NSNull(), ["finding-observation-v2"]]
        for rule in unknown {
            XCTAssertThrowsError(try comparison(basis: "unique_symbol", change: "unchanged", rule: rule), "\(rule)")
        }
    }

    private func finding(start: UInt64, id: String, observed: String) -> [String: Any] {
        func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
        return ["id": id, "function": ["name": "work", "address": hex(start), "end_address": hex(start + 16),
                                       "image_offset": hex(start - 0x1000), "size": 16, "boundary_source": "lc_function_starts"],
                "verdict": "agreement", "coverage": "compact", "mode": "frame", "scope": "synchronous_call_sites",
                "encoding": "0x04000000", "checked_pcs": [hex(start + 8)], "instruction_count": 4,
                "assumptions": [String](), "reason_codes": ["supported_model_agreement"], "limitations": [],
                "evidence": [["code": "cfg_call_site", "message": "Synthetic call site", "address": hex(start + 4),
                              "expected": "constant " + hex(start + 8), "observed": observed]]]
    }

    private func source(start: UInt64, id: String, digest: String) throws -> Data {
        let range = ["start": "0x" + String(start, radix: 16), "end": "0x" + String(start + 16, radix: 16),
                     "encoding": "0x04000000", "mode": "frame"]
        let value: [String: Any] = [
            "schema_version": 1, "report_kind": "airs.audit",
            "generator": ["name": "AIRS", "version": "0.3.3", "analysis_model_version": AnalysisModels.current],
            "image": ["display_name": "owned", "architecture": "arm64", "file_type": "dylib", "preferred_base": "0x1000",
                      "container_sha256": String(repeating: "0", count: 64), "slice_sha256": String(repeating: digest, count: 64),
                      "cpu_subtype": 0, "slice_offset": 0, "slice_size": 16],
            "summary": ["function_count": 1, "agreement_count": 1, "inconsistency_count": 0, "unresolved_count": 0,
                        "metadata_entry_count": 1, "checked_pc_count": 1,
                        "assumed_agreement_count": 0, "assumed_inconsistency_count": 0, "no_rule_count": 0],
            "issues": [], "limitations": ["Synthetic observation-rule test"], "metadata_ranges": [range],
            "findings": [finding(start: start, id: id, observed: "constant 0x" + String(start + 8, radix: 16))]]
        return try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    }

    /// The same function, moved by 0x1000: only its absolute text differs.
    private func movedPair() throws -> (Data, Data) {
        (try source(start: 0x1000, id: oldID, digest: "1"), try source(start: 0x2000, id: newID, digest: "2"))
    }

    private func comparison(basis: String, change: String, rule: Any? = nil) throws -> ComparisonReport {
        func image(_ digest: String) -> [String: Any] {
            ["display_name": "owned", "slice_sha256": String(repeating: digest, count: 64), "architecture": "arm64"]
        }
        var context: [String: Any] = ["baseline_image": image("1"), "current_image": image("2"),
            "same_image": false, "model_compatible": true, "matching_policy": "exact_digest_then_unique_symbol"]
        if basis == "manual_review" {
            context["matching_policy"] = "manual_then_unique_symbol"
            context["manual_pairs"] = [["baseline_id": oldID, "current_id": newID]]
        }
        if let rule { context["observation_rule"] = rule }
        let value: [String: Any] = ["schema_version": 1, "report_kind": "airs.diff", "comparison": context,
            "summary": ["matched_count": 1, "changed_count": change == "changed" ? 1 : 0,
                        "unchanged_count": change == "unchanged" ? 1 : 0, "added_count": 0,
                        "removed_count": 0, "ambiguous_count": 0],
            "changes": [["key": "symbol:work", "match_basis": basis, "function_name": "work",
                         "baseline_id": oldID, "current_id": newID, "change": change,
                         "before_verdict": "agreement", "after_verdict": "agreement",
                         "before_scope": "synchronous_call_sites", "after_scope": "synchronous_call_sites",
                         "notes": ["Review candidate"]]],
            "limitations": []]
        return try ComparisonReport.decode(JSONSerialization.data(withJSONObject: value))
    }
}
