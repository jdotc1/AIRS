import CryptoKit
import Foundation
import XCTest
@testable import AIRSEntitlements

/// What is particular to `swift-references`. The destination checks and writing are those of
/// `swift-metadata`, whose tests cover them.
final class SwiftReferencesCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-references-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    /// The owned fixtures. The bytes of an image are data: nothing is loaded or executed.
    private static let fixtures=(0..<4).reduce(URL(fileURLWithPath:#filePath)) {url,_ in url.deletingLastPathComponent()}
        .appendingPathComponent("fixtures")
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftReferencesCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentErrorsNameThisCommand() {
        for arguments in [["--arch","arm64"],["--input","a","--lines"],["--input","a","--roots","b"]] {
            XCTAssertThrowsError(try SwiftReferencesCommand(arguments:arguments,directory:root)) {
                XCTAssertEqual($0.localizedDescription,
                    "Invalid swift-references arguments. Use swift-references --help; --input is required and --arch is arm64 or arm64e.")
            }
        }
    }

    func testDocumentIsTheCommittedOne() throws {
        let name="swift-references/images/classes-o.macho"
        let digests=try JSONDecoder().decode([String:String].self,
            from:Data(contentsOf:Self.fixtures.appendingPathComponent("swift-references/digests.json")))
        try Data(contentsOf:Self.fixtures.appendingPathComponent(name)).write(to:root.appendingPathComponent("image"))
        let result=try run(["--input","image","--output","new.json"])
        XCTAssertEqual(result.exitStatus,0);XCTAssertNil(result.diagnostic)
        XCTAssertEqual(SHA256.hash(data:result.standardOutput).map {String(format:"%02x",$0)}.joined(),
            try XCTUnwrap(digests[name]))
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),result.standardOutput)
    }
}
