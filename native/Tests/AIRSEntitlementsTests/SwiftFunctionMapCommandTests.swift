import Foundation
import XCTest
import AIRSCore
@testable import AIRSEntitlements

/// What is particular to `swift-functions`. The arguments, destination checks and writing are those of
/// `swift-metadata`, whose tests cover them.
final class SwiftFunctionMapCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-functions-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    /// An owned, compile-only image. The bytes are data: nothing is loaded or executed.
    private func image(_ name:String) throws -> Data {
        let project=(0..<4).reduce(URL(fileURLWithPath:#filePath)) {url,_ in url.deletingLastPathComponent()}
        return try Data(contentsOf:project.appendingPathComponent("fixtures/swift-function-map/images/\(name).macho"))
    }
    private func write(_ data:Data,_ name:String) throws {try data.write(to:root.appendingPathComponent(name))}
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftFunctionMapCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentErrorNamesThisCommand() {
        XCTAssertThrowsError(try SwiftFunctionMapCommand(arguments:["--arch","arm64"],directory:root)) {
            XCTAssertEqual($0.localizedDescription,
                "Invalid swift-functions arguments. Use swift-functions --help; --input is required and --arch is arm64 or arm64e.")
        }
    }

    func testCompleteDocumentExitsZeroAndOutputHoldsTheSameBytes() throws {
        let bytes=try image("resilient-client");try write(bytes,"complete")
        let result=try run(["--input","complete","--output","new.json"])
        XCTAssertEqual(result.exitStatus,0);XCTAssertNil(result.diagnostic)
        XCTAssertEqual(result.standardOutput,try SwiftFunctionMapReader().read([UInt8](bytes)).canonicalData())
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),result.standardOutput)
    }

    func testDeclinedDocumentIsWrittenAndExitsTwo() throws {
        try write(image("synthetic-witnesses"),"declined")
        let result=try run(["--input","declined","--output","declined.json"])
        XCTAssertEqual(result.exitStatus,2)
        XCTAssertEqual(result.diagnostic,
            "Swift function map is incomplete: 0 records, 12 functions and 2 parts were declined; the document gives the reasons.")
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("declined.json")),result.standardOutput)
        XCTAssertFalse(try SwiftFunctionMap.decode(result.standardOutput).isComplete)
    }

    func testDiagnosticSumsReasonsAndUsesTheSingular() throws {
        var document=try SwiftFunctionMapReader().read([UInt8](image("resilient-client")))
        document.sections[0].declined=["a":1];document.entries.declined=1;document.declinedParts=["c":1]
        XCTAssertEqual(SwiftFunctionMapCommand.diagnostic(for:document),
            "Swift function map is incomplete: 1 record, 1 function and 1 part were declined; the document gives the reasons.")
        document.sections[0].declined=["a":2,"b":1];document.sections[1].declined=["a":1]
        document.entries.declined=0;document.declinedParts=["c":2,"d":3]
        XCTAssertEqual(SwiftFunctionMapCommand.diagnostic(for:document),
            "Swift function map is incomplete: 4 records, 0 functions and 5 parts were declined; the document gives the reasons.")
    }

    /// An override of an imported method whose class reference is zeroed: the method symbol still settles
    /// the entry, so no record, function or part is declined.
    func testDeclinedClassOfAnOverrideAloneMakesTheDocumentIncomplete() throws {
        var bytes=try image("resilient-client")
        let overrides=try SwiftFunctionMapReader().read([UInt8](bytes)).types.flatMap(\.overrides)
        // The image's text segment starts at address zero, so an address is a file offset.
        let offset=Int(try XCTUnwrap(overrides.first {$0.method?.symbol != nil}).address)
        bytes.replaceSubrange(offset..<offset+4,with:Data(count:4))
        try write(bytes,"class")
        let result=try run(["--input","class"])
        let document=try SwiftFunctionMap.decode(result.standardOutput)
        XCTAssertEqual(document.entries.declined,0);XCTAssertEqual(document.declinedParts,[:])
        XCTAssertTrue(document.sections.allSatisfy {$0.declined.isEmpty})
        XCTAssertEqual(document.types.flatMap(\.overrides).compactMap(\.class.declined),["nullReference"])
        XCTAssertEqual(result.exitStatus,2)
        XCTAssertEqual(result.diagnostic,
            "Swift function map is incomplete: no record, function or part was declined, but the class of at least one override was; the document gives the reasons.")
    }

    func testExistingOutputAndOutputInsideTheAppAreRefused() throws {
        let bytes=try image("resilient-client"),code=root.appendingPathComponent("Owned.app/Contents/MacOS")
        try FileManager.default.createDirectory(at:code,withIntermediateDirectories:true)
        try PropertyListSerialization.data(fromPropertyList:["CFBundleExecutable":"Main"],format:.xml,options:0)
            .write(to:root.appendingPathComponent("Owned.app/Contents/Info.plist"))
        try bytes.write(to:code.appendingPathComponent("Main"));try write(Data("kept".utf8),"existing.json")
        XCTAssertThrowsError(try run(["--input","Owned.app","--output","existing.json"])) {
            XCTAssertEqual($0 as? SwiftMetadataCommandError,.outputExists)
        }
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("existing.json")),Data("kept".utf8))
        XCTAssertThrowsError(try run(["--input","Owned.app","--output","Owned.app/Contents/inside.json"]))
        XCTAssertFalse(FileManager.default.fileExists(atPath:root.path+"/Owned.app/Contents/inside.json"))
        XCTAssertEqual(try run(["--input","Owned.app","--output","outside.json"]).exitStatus,0)
    }

    /// Runs the built command, so the dispatch, the streams and the exit codes are the real ones.
    func testExecutableExitCodesAndStreams() throws {
        try write(image("resilient-client"),"complete");try write(image("synthetic-witnesses"),"declined")
        try write(Data("text".utf8),"text")
        let products=Bundle(for:Self.self).bundleURL.deletingLastPathComponent()
        func execute(_ arguments:[String]) throws -> (status:Int32,output:Data,error:String) {
            let output=root.appendingPathComponent("stdout-"+UUID().uuidString),error=root.appendingPathComponent("stderr-"+UUID().uuidString)
            try Data().write(to:output);try Data().write(to:error)
            let task=Process();task.executableURL=products.appendingPathComponent("airs-entitlements")
            task.arguments=arguments;task.currentDirectoryURL=root
            task.standardOutput=try FileHandle(forWritingTo:output);task.standardError=try FileHandle(forWritingTo:error)
            try task.run();task.waitUntilExit()
            return (task.terminationStatus,try Data(contentsOf:output),String(decoding:try Data(contentsOf:error),as:UTF8.self))
        }
        let complete=try execute(["swift-functions","--input","complete"])
        XCTAssertEqual(complete.status,0,complete.error);XCTAssertEqual(complete.error,"")
        XCTAssertEqual(complete.output,try run(["--input","complete"]).standardOutput)
        let declined=try execute(["swift-functions","--input","declined"])
        XCTAssertEqual(declined.status,2);XCTAssertEqual(declined.output,try run(["--input","declined"]).standardOutput)
        XCTAssertEqual(declined.error,
            "airs-entitlements: Swift function map is incomplete: 0 records, 12 functions and 2 parts were declined; the document gives the reasons.\n")
        let failed=try execute(["swift-functions","--input","text"])
        XCTAssertEqual(failed.status,2);XCTAssertTrue(failed.output.isEmpty)
        XCTAssertEqual(failed.error,"airs-entitlements: The input is not a Mach-O file.\n")
        let help=try execute(["swift-functions","--help"])
        XCTAssertEqual(help.status,0);XCTAssertEqual(help.output,Data((SwiftFunctionMapCommand.usage+"\n").utf8))
        let all=try execute(["--help"])
        XCTAssertTrue(String(decoding:all.output,as:UTF8.self).contains(SwiftFunctionMapCommand.usage))
    }
}
