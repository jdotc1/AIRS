import Foundation
import XCTest
@testable import AIRSEntitlements

final class SwiftWitnessEntriesCommandTests: XCTestCase {
    private static let root = (0..<4).reduce(URL(fileURLWithPath: #filePath)) { url, _ in
        url.deletingLastPathComponent()
    }.appendingPathComponent("fixtures")

    func testArguments() {
        for args in [[], ["--input", "a", "--declarations"], ["--lines", "--input", "a", "--lines"],
                     ["--input", "a", "--declarations", "b", "--declarations", "c"],
                     ["--input", "a", "--arch", "x86_64"], ["--input", "--lines", "a"]] {
            XCTAssertThrowsError(try SwiftWitnessEntriesCommand(arguments: args))
        }
    }

    func testSuppliedLinesAndProtectedOutput() throws {
        let base = ProcessInfo.processInfo.environment["AIRS_TEST_OUTPUT_ROOT"]
            .map { URL(fileURLWithPath: $0, isDirectory: true) } ?? FileManager.default.temporaryDirectory
        let output = base.appendingPathComponent("entries-" + UUID().uuidString + ".jsonl")
        let args = ["--input", "swift-slot-calls/images/client-o.macho", "--lines", "--arch", "arm64",
                    "--declarations", "swift-witness-entries/declarations/client-o.json", "--output", output.path]
        let command = try SwiftWitnessEntriesCommand(arguments: args, directory: Self.root)
        let result = try command.run()
        defer { try? FileManager.default.removeItem(at: output) }
        XCTAssertEqual(result.exitStatus, 0)
        XCTAssertNil(result.diagnostic)
        XCTAssertEqual(result.standardOutput, try Data(contentsOf: output))
        XCTAssertThrowsError(try command.run()) { error in
            guard case SwiftMetadataCommandError.outputExists = error else { return XCTFail("\(error)") }
        }
        let file = Self.root.appendingPathComponent("swift-witness-entries/expected/client-o-supplied.json")
        var reference = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        let uuid = try XCTUnwrap((reference["image"] as? [String: Any])?["uuid"] as? String)
        let lines = try result.standardOutput.split(separator: 10).map {
            try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0)) as? [String: Any])
        }
        var index = 1
        for (key, label) in [("conformances", "conformance"), ("entries", "entry")] {
            let expected = try XCTUnwrap(reference.removeValue(forKey: key) as? [[String: Any]])
            for var row in expected {
                guard index < lines.count else { return XCTFail("Short document") }
                row["image"] = uuid
                row["row"] = label
                XCTAssertEqual(row as NSDictionary, lines[index] as NSDictionary)
                index += 1
            }
        }
        XCTAssertEqual(lines.count, index)
        reference["row"] = "image"
        XCTAssertEqual(reference as NSDictionary, try XCTUnwrap(lines.first) as NSDictionary)
    }
}
