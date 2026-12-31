import Foundation
import XCTest
import AIRSCore
@testable import AIRSEntitlements

/// What is particular to `swift-static-data`. The destination checks and writing are those of
/// `swift-metadata`, whose tests cover them.
final class SwiftStaticDataCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-static-data-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    /// An owned, compile-only image. The bytes are data: nothing is loaded or executed.
    private func image(_ name:String) throws -> Data {
        let project=(0..<4).reduce(URL(fileURLWithPath:#filePath)) {url,_ in url.deletingLastPathComponent()}
        return try Data(contentsOf:project.appendingPathComponent("fixtures/swift-static-data/images/\(name).macho"))
    }
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftStaticDataCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentErrorsNameThisCommand() {
        for arguments in [["--arch","arm64"],["--input","a","--lines","--lines"],["--input","a","--lines","yes"]] {
            XCTAssertThrowsError(try SwiftStaticDataCommand(arguments:arguments,directory:root)) {
                XCTAssertEqual($0.localizedDescription,
                    "Invalid swift-static-data arguments. Use swift-static-data --help; --input is required and --arch is arm64 or arm64e.")
            }
        }
    }

    func testStoppedCaptureWalkExitsTwo() throws {
        try image("synthetic-static").write(to:root.appendingPathComponent("stopped"))
        let result=try run(["--input","stopped"])
        XCTAssertEqual(result.exitStatus,2)
        XCTAssertEqual(result.diagnostic,"Swift static data is incomplete: the capture walk stopped at 0x100000904.")
        XCTAssertFalse(result.standardOutput.isEmpty)
    }

    func testDocumentAndLines() throws {
        let bytes=try image("typenames-o");try bytes.write(to:root.appendingPathComponent("image"))
        let document=try SwiftStaticDataReader().read([UInt8](bytes))
        let result=try run(["--input","image","--output","new.json"])
        XCTAssertEqual(result.exitStatus,0);XCTAssertNil(result.diagnostic)
        XCTAssertEqual(result.standardOutput,document.canonicalData())
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),result.standardOutput)
        XCTAssertEqual(try run(["--lines","--input","image"]).standardOutput,document.lines())
    }
}
