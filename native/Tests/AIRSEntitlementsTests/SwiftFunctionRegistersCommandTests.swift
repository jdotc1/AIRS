import Foundation
import XCTest
@testable import AIRSEntitlements

final class SwiftFunctionRegistersCommandTests: XCTestCase {
    func testRejectsInvalidArguments() {
        for arguments in [[], ["--input", "a", "--lines", "--lines"], ["--input", "a", "--lines", "yes"],
                          ["--input", "a", "--arch", "x86_64"], ["--input", "--lines", "a"]] {
            XCTAssertThrowsError(try SwiftFunctionRegistersCommand(arguments: arguments)) {
                XCTAssertTrue($0 is SwiftFunctionRegistersCommandError)
            }
        }
    }

    func testLinesAndOutputProtection() throws {
        let repository = (0..<4).reduce(URL(fileURLWithPath: #filePath)) { url, _ in url.deletingLastPathComponent() }
        let fixtures = repository.appendingPathComponent("fixtures/swift-function-registers")
        let input = fixtures.appendingPathComponent("images/synthetic-registers.macho")
        let base = ProcessInfo.processInfo.environment["AIRS_TEST_OUTPUT_ROOT"]
            .map { URL(fileURLWithPath: $0, isDirectory: true) } ?? FileManager.default.temporaryDirectory
        let output = base.appendingPathComponent("registers-" + UUID().uuidString + ".jsonl")
        let command = try SwiftFunctionRegistersCommand(arguments: [
            "--arch", "arm64", "--lines", "--input", input.path, "--output", output.path,
        ])
        let result = try command.run()
        defer { try? FileManager.default.removeItem(at: output) }
        XCTAssertEqual(result.exitStatus, 0)
        XCTAssertNil(result.diagnostic)
        XCTAssertEqual(result.standardOutput, try Data(contentsOf: output))
        XCTAssertEqual(result.standardOutput.last, 10)

        let expected = try Data(contentsOf: fixtures.appendingPathComponent("expected/synthetic-registers.json"))
        var header = try XCTUnwrap(JSONSerialization.jsonObject(with: expected) as? [String: Any])
        let rows = try XCTUnwrap(header.removeValue(forKey: "functions") as? [[String: Any]])
        let image = try XCTUnwrap(header["image"] as? [String: Any])
        header["row"] = "image"
        let parsed = try result.standardOutput.split(separator: 10).map { line in
            try XCTUnwrap(JSONSerialization.jsonObject(with: Data(line)) as? NSDictionary)
        }
        XCTAssertEqual(parsed.first, header as NSDictionary)
        XCTAssertEqual(parsed.count, rows.count + 1)
        for (found, original) in zip(parsed.dropFirst(), rows) {
            var row = original
            row["image"] = image["uuid"]
            row["row"] = "function"
            XCTAssertEqual(found, row as NSDictionary)
        }

        let protected = try SwiftFunctionRegistersCommand(arguments: ["--input", input.path, "--output", output.path])
        XCTAssertThrowsError(try protected.run()) { error in
            guard case SwiftMetadataCommandError.outputExists = error else {
                return XCTFail("The command must refuse an existing destination before reading the input.")
            }
        }
    }
}
