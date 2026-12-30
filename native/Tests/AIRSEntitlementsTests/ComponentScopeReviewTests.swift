import CryptoKit
import Foundation
import XCTest
import AIRSCore
import EntitlementDiffCore
@testable import AIRSEntitlements

/// Reviews of small owned bundles captured from disk. Nothing is executed.
final class ComponentScopeReviewTests: XCTestCase {
    private let framework = "Contents/Frameworks/Owned.framework"

    private func thin(libraries: Int = 0) -> Data {
        func word(_ x: UInt32) -> Data { Data((0..<4).map { UInt8(truncatingIfNeeded: x >> ($0 * 8)) }) }
        var commands = Data()
        for value: UInt32 in [0x32, 24, 1, 0x000e0100, 0, 0] { commands.append(word(value)) }
        for index in 0..<libraries {
            for value: UInt32 in [0xc, 72, 24, 0, 0x10000, 0x10000] { commands.append(word(value)) }
            var name = Data(String(format: "@rpath/Framework%04d.framework/Versions/A/Lib", index).utf8)
            name.append(Data(repeating: 0, count: 48 - name.count))
            commands.append(name)
        }
        var data = Data([0xcf, 0xfa, 0xed, 0xfe])
        for value: UInt32 in [0x0100000c, 0, 2, UInt32(libraries + 1), UInt32(commands.count), 0, 0] { data.append(word(value)) }
        data.append(commands)
        return data
    }
    private func bundle(_ app: URL, _ path: String, executable: String, image: Data, plistFolder: String) throws {
        let plist = try PropertyListSerialization.data(fromPropertyList: ["CFBundleExecutable": executable,
            "CFBundleIdentifier": "example." + executable, "CFBundleShortVersionString": "1.0"], format: .xml, options: 0)
        for (name, data) in [(path, image), (plistFolder + "/Info.plist", plist)] {
            let url = app.appendingPathComponent(name)
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: url)
        }
    }
    private func service(_ app: URL, _ name: String) throws {
        let root = "Contents/XPCServices/\(name).xpc/Contents"
        try bundle(app, root + "/MacOS/" + name, executable: name, image: thin(), plistFolder: root)
    }
    /// An app with a versioned framework and its usual links.
    private func app(_ root: URL, _ side: String, libraries: Int = 0) throws -> URL {
        let app = root.appendingPathComponent(side + "/Owned.app")
        try bundle(app, "Contents/MacOS/Main", executable: "Main", image: thin(libraries: libraries), plistFolder: "Contents")
        try bundle(app, framework + "/Versions/A/Owned", executable: "Owned", image: thin(),
                   plistFolder: framework + "/Versions/A/Resources")
        for (link, target) in [("Versions/Current", "A"), ("Owned", "Versions/Current/Owned"), ("Resources", "Versions/Current/Resources")] {
            try FileManager.default.createSymbolicLink(atPath: app.appendingPathComponent(framework + "/" + link).path, withDestinationPath: target)
        }
        return app
    }
    private func temporary() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-source-tests/\(UUID())/scope-review")
    }
    private func relations(_ review: ComponentReview) -> [String: ComponentRelation] {
        Dictionary(uniqueKeysWithValues: review.matching.matches.compactMap { match in
            let record = review.current.components.first { $0.id == match.currentID }
                ?? review.previous.components.first { $0.id == match.previousID }
            return record.map { ($0.relativePath, match.relation) }
        })
    }

    func testFrameworkLinksKeepAddedRemovedAndArchitectureClaims() throws {
        let root = temporary(); defer { try? FileManager.default.removeItem(at: root.deletingLastPathComponent()) }
        let old = try app(root, "previous"), new = try app(root, "current")
        try service(old, "Old"); try service(new, "New")
        let removed = "Contents/XPCServices/Old.xpc/Contents/MacOS/Old", added = "Contents/XPCServices/New.xpc/Contents/MacOS/New"
        let builder = ComponentInventoryBuilder()
        let previous = try builder.build(old), current = try builder.build(new)
        XCTAssertEqual(current.scope.completion, .completeWithinScope)
        XCTAssertEqual(current.scope.exclusions.count, 3)
        let review = try ComponentComparison.review(previous: previous, current: current, architecture: .arm64, entitlementResults: [])
        XCTAssertEqual(relations(review)[removed], .removedWithinScope)
        XCTAssertEqual(relations(review)[added], .addedWithinScope)
        let policy = try ReviewPolicy(rules: [.init(check: .requiredArchitectures, componentRelativePath: "Contents/MacOS/Main", architecture: "arm64")])
        let result = policy.evaluate(review, assessments: [], context: .init(id: UUID(), expectedContentIdentities: [:],
            mode: .historicalRecord, reviewDigest: try ReviewPolicy.reviewDigest(review)))
        XCTAssertEqual(result.status, .passed, result.missingEvidence.joined(separator: "\n"))

        // A review saved while these outcomes were still unproven names them by other IDs.
        let archive = try InspectionArchive.decode(try ComponentReviewArchive.encode(review))
        var earlier: [String: String] = [:]
        for match in review.matching.matches where match.relation != .sameLocation {
            earlier[match.id.uuidString] = try ComponentMatcher.unobservedID(previousInventory: previous.id,
                currentInventory: current.id, match: match).uuidString
        }
        XCTAssertEqual(earlier.count, 2)
        let attachments = try archive.attachments.map { item -> EvidenceAttachment in
            guard item.kind == ComponentReviewArchive.kind else { return item }
            var text = try XCTUnwrap(String(data: item.bytes, encoding: .utf8))
            for (now, before) in earlier { text = text.replacingOccurrences(of: now, with: before) }
            let bytes = Data(text.utf8)
            return .init(id: item.id, kind: item.kind, schemaVersion: item.schemaVersion, mediaType: item.mediaType,
                sha256: SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined(), byteCount: bytes.count, bytes: bytes)
        }
        let reopened = try ComponentReviewArchive.decode(InspectionArchive(attachments: attachments))
        XCTAssertEqual(Set(reopened.entitlementResults.map(\.matchID)), Set(review.matching.matches.map(\.id)))
    }

    func testExcludedAncestorStillDeclinesRemoval() throws {
        let root = temporary(); defer { try? FileManager.default.removeItem(at: root.deletingLastPathComponent()) }
        let old = try app(root, "previous"), new = try app(root, "current")
        try service(old, "Old"); try service(new, "New")
        try FileManager.default.createSymbolicLink(atPath: new.appendingPathComponent("Contents/XPCServices/Old.xpc").path,
                                                   withDestinationPath: "New.xpc")
        let builder = ComponentInventoryBuilder()
        let review = try ComponentComparison.review(previous: try builder.build(old), current: try builder.build(new),
            architecture: .arm64, entitlementResults: [])
        XCTAssertEqual(relations(review)["Contents/XPCServices/Old.xpc/Contents/MacOS/Old"], .unobservedInOtherScope)
        let report = try ComponentSecurityDeltaAnalyzer.analyze(review: review)
        XCTAssertFalse(report.findings.contains { $0.kind == .componentRemoved })
        XCTAssertTrue(report.observations.contains { $0.limitations.contains { $0.code == "inventory_excluded" } })
    }

    func testOversizedLoaderDeclarationsAffectOnlyTheirComponent() throws {
        let root = temporary(); defer { try? FileManager.default.removeItem(at: root.deletingLastPathComponent()) }
        let capture = try ComponentInventoryBuilder().capture(try app(root, "previous", libraries: 600))
        var budget = 1_048_576
        let declarations = try capture.inventory.components.map { record in
            ComponentLoaderDeclarations.capture(try XCTUnwrap(capture.units[record.id]), componentID: record.id,
                architecture: "arm64", budget: &budget)
        }
        let main = try XCTUnwrap(capture.inventory.components.first { $0.relativePath == "Contents/MacOS/Main" })
        let oversized = try XCTUnwrap(declarations.first { $0.componentID == main.id })
        XCTAssertEqual(oversized.state, .unavailable)
        XCTAssertTrue(oversized.issue?.contains("decoded byte count") == true, oversized.issue ?? "")
        XCTAssertTrue(declarations.filter { $0.componentID != main.id }.allSatisfy { $0.state == .present })
        XCTAssertNoThrow(try ComponentComparison.review(previous: capture.inventory, current: capture.inventory,
            architecture: .arm64, entitlementResults: [], previousDeclarations: declarations, currentDeclarations: declarations))
    }
}
