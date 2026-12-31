import Foundation
import XCTest
@testable import AIRSCore

/// The engine's tests read the same controls, so both validators refuse the same reports.
final class WholeFunctionReportTests: XCTestCase {
    private func controls() throws -> (report: [String: Any], refused: [[String: Any]]) {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "whole-function-report-controls-v1", withExtension: "json", subdirectory: "Fixtures"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        return (try XCTUnwrap(object["report"] as? [String: Any]), try XCTUnwrap(object["refused"] as? [[String: Any]]))
    }

    private func decode(_ object: Any) throws -> AuditReport {
        try AuditReport.decode(JSONSerialization.data(withJSONObject: object))
    }

    /// The value at the path replaced, or taken away if it is null.
    private func changed(_ object: Any, _ path: ArraySlice<Any>, to value: Any) throws -> Any {
        guard let key = path.first else { return value }
        if let index = key as? Int {
            var list = try XCTUnwrap(object as? [Any])
            list[index] = try changed(list[index], path.dropFirst(), to: value)
            return list
        }
        var members = try XCTUnwrap(object as? [String: Any]); let name = try XCTUnwrap(key as? String)
        let member = try XCTUnwrap(members[name])
        members[name] = path.count == 1 && value is NSNull ? nil : try changed(member, path.dropFirst(), to: value)
        return members
    }

    func testCountsOfAssumptionsAndMissingRulesAreRead() throws {
        let report = try decode(controls().report)
        XCTAssertEqual([report.summary.assumedAgreementCount, report.summary.assumedInconsistencyCount, report.summary.noRuleCount], [1, 1, 1])
        XCTAssertEqual(report.assumedCount(.agreement), 1)
        XCTAssertEqual(report.summary.verdictLine, "4 functions · 2 agreement (1 on an assumption) · 1 inconsistency (1 on an assumption) · 1 unresolved (1 without a rule)")
        XCTAssertEqual(report.findings.map(\.assumptions), [[], ["run_time_stack_space", "saved_slots_not_overwritten"], ["point_is_reached"], []])
        XCTAssertNotNil(AnalysisModels.wholeFunction[report.generator.analysisModelVersion])
    }

    func testWhatContradictsTheModelIsRefused() throws {
        let (report, refused) = try controls()
        XCTAssertGreaterThan(refused.count, 15)
        for control in refused {
            let path = try XCTUnwrap(control["path"] as? [Any]), value = try XCTUnwrap(control["value"])
            let wrong = try changed(report, path[...], to: value)
            XCTAssertThrowsError(try decode(wrong), "\(control["name"] ?? "")")
        }
    }

    func testOlderModelsNeedNoneOfTheNewMembers() throws {
        var report = try controls().report
        var summary = try XCTUnwrap(report["summary"] as? [String: Any])
        for key in ["assumed_agreement_count", "assumed_inconsistency_count", "no_rule_count"] { summary[key] = nil }
        var finding = try XCTUnwrap((report["findings"] as? [[String: Any]])?.first)
        finding["assumptions"] = nil
        summary.merge(["function_count": 1, "agreement_count": 1, "inconsistency_count": 0, "unresolved_count": 0, "checked_pc_count": 1]) { $1 }
        report["summary"] = summary; report["findings"] = [finding]
        XCTAssertThrowsError(try decode(report))
        report["generator"] = ["name": "AIRS", "version": "0.0.0", "analysis_model_version": "arm64-bounded-extract-class-v51"]
        let older = try decode(report)
        XCTAssertNil(older.summary.noRuleCount); XCTAssertNil(older.findings[0].assumptions)
        XCTAssertEqual(older.summary.verdictLine, "1 functions · 1 agreement · 0 inconsistency · 0 unresolved")
        for key in ["assumed_agreement_count", "assumed_inconsistency_count", "no_rule_count"] {
            var other = summary; other[key] = 0; report["summary"] = other
            XCTAssertNoThrow(try decode(report), key)
            other[key] = 1; report["summary"] = other
            XCTAssertThrowsError(try decode(report), key)
        }
    }
}
