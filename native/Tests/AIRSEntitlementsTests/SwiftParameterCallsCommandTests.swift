import Foundation
import XCTest
import AIRSCore
@testable import AIRSEntitlements

/// What is particular to `swift-parameter-calls`. The destination checks and writing are those of
/// `swift-metadata`, whose tests cover them.
final class SwiftParameterCallsCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-parameter-calls-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    /// An owned image with hand-written words. The bytes are data: nothing is loaded or executed.
    private func image() throws -> Data {
        let project=(0..<4).reduce(URL(fileURLWithPath:#filePath)) {url,_ in url.deletingLastPathComponent()}
        return try Data(contentsOf:project.appendingPathComponent("fixtures/swift-parameter-calls/images/synthetic-parameter-calls.macho"))
    }
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftParameterCallsCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentErrorsNameThisCommand() {
        for arguments in [["--arch","arm64"],["--input","a","--lines","--lines"],["--input","a","--lines","yes"]] {
            XCTAssertThrowsError(try SwiftParameterCallsCommand(arguments:arguments,directory:root)) {
                XCTAssertEqual($0.localizedDescription,
                    "Invalid swift-parameter-calls arguments. Use swift-parameter-calls --help; --input is required and --arch is arm64 or arm64e.")
            }
        }
    }

    func testDocumentAndLines() throws {
        let bytes=try image();try bytes.write(to:root.appendingPathComponent("image"))
        let document=try SwiftParameterCallsReader().read([UInt8](bytes))
        let result=try run(["--input","image","--output","new.json"])
        XCTAssertEqual(result.exitStatus,0);XCTAssertNil(result.diagnostic)
        XCTAssertEqual(result.standardOutput,document.canonicalData())
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),result.standardOutput)
        XCTAssertEqual(try run(["--lines","--input","image"]).standardOutput,document.lines())
    }
}
