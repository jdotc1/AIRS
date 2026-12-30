import Foundation
import XCTest
import AIRSCore
@testable import AIRSApp

final class UnwindSelectionReviewTests: XCTestCase {
    private var project: URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
    }
    @MainActor
    private func workspace() throws -> AuditWorkspace {
        let url = project.appendingPathComponent("examples/before.audit.json")
        let data = try Data(contentsOf: url)
        let workspace = AuditWorkspace()
        workspace.openValidatedReport(try AuditReport.decode(data), data: data, from: url)
        return workspace
    }

    @MainActor
    func testSearchHidingSelectionCanRevealItWithoutReplacingReport() throws {
        let subject = try workspace()
        let finding = try XCTUnwrap(subject.report?.findings.first)
        subject.selection = .finding(finding.id)
        let revision = subject.reportRevision
        subject.search = "no-such-function-for-selection-review"
        XCTAssertTrue(subject.visibleFindings.isEmpty)
        XCTAssertTrue(subject.selectedFindingIsHidden)
        XCTAssertEqual(subject.selectedFinding?.id, finding.id)
        subject.revealSelectedFinding()
        XCTAssertEqual(subject.search, "")
        XCTAssertEqual(subject.selection, .finding(finding.id))
        XCTAssertFalse(subject.selectedFindingIsHidden)
        XCTAssertEqual(subject.reportRevision, revision)
    }

    @MainActor
    func testVerdictAndSearchRecoveryPreservesExactFindingIdentity() throws {
        let subject = try workspace()
        let finding = try XCTUnwrap(subject.report?.findings.first)
        subject.selection = .finding(finding.id)
        subject.verdictFilter = finding.verdict == .agreement ? .unresolved : .agreement
        subject.search = "no-such-function-for-selection-review"
        XCTAssertTrue(subject.selectedFindingIsHidden)
        subject.revealSelectedFinding()
        XCTAssertEqual(subject.verdictFilter, .all)
        XCTAssertEqual(subject.search, "")
        XCTAssertEqual(subject.selectedFinding?.id, finding.id)
        XCTAssertTrue(subject.visibleFindings.contains { $0.id == finding.id })
    }

    @MainActor
    func testOverviewMissingAndVisibleSelectionsDoNotResetFilters() throws {
        let subject = try workspace()
        subject.search = "retained-query"
        for selection: WorkspaceSelection? in [.overview, .finding("missing-id"), nil] {
            subject.selection = selection
            XCTAssertFalse(subject.selectedFindingIsHidden)
            subject.revealSelectedFinding()
            XCTAssertEqual(subject.search, "retained-query")
            XCTAssertEqual(subject.selection, selection)
        }
        let finding = try XCTUnwrap(subject.report?.findings.first)
        subject.selection = .finding(finding.id)
        subject.search = finding.function.address
        XCTAssertFalse(subject.selectedFindingIsHidden)
        subject.revealSelectedFinding()
        XCTAssertEqual(subject.search, finding.function.address)
    }

    /// The list is kept between two changes, and only between them.
    @MainActor
    func testVisibleFindingsFollowEveryChange() throws {
        let subject = try workspace()
        let all = try XCTUnwrap(subject.report?.findings)
        let ids = { subject.visibleFindings.map(\.id) }
        XCTAssertEqual(ids(), all.map(\.id))
        let finding = try XCTUnwrap(all.first)
        subject.search = finding.function.address
        XCTAssertEqual(ids(), all.filter { $0.matches(finding.function.address) }.map(\.id))
        XCTAssertEqual(ids(), ids())
        subject.search = ""
        subject.verdictFilter = .agreement
        XCTAssertEqual(ids(), all.filter { $0.verdict == .agreement }.map(\.id))
        subject.verdictFilter = .all
        XCTAssertEqual(ids(), all.map(\.id))

        let url = project.appendingPathComponent("examples/after.audit.json")
        let data = try Data(contentsOf: url)
        let other = try AuditReport.decode(data)
        subject.openValidatedReport(other, data: data, from: url)
        XCTAssertEqual(ids(), other.findings.map(\.id))
        XCTAssertNotEqual(ids(), all.map(\.id))
    }
}
