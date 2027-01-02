import Foundation
import XCTest
import AIRSCore
@testable import AIRSEntitlements

final class SwiftMetadataCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-metadata-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    private func word(_ value:UInt32,bigEndian:Bool=false)->Data {
        var ordered=bigEndian ? value.bigEndian:value.littleEndian
        return Data(bytes:&ordered,count:4)
    }
    /// One `__TEXT` segment over 512 bytes. With `declined`, it names a type section
    /// whose address is not a multiple of four, which is one declined record.
    private func image(subtype:UInt32=0,declined:Bool=false)->Data {
        let base:UInt64=0x1_0000_0000,commandBytes:UInt32=declined ? 152:72
        func wide(_ value:UInt64)->Data {word(UInt32(truncatingIfNeeded:value))+word(UInt32(value>>32))}
        func name(_ text:String)->Data {Data(text.utf8)+Data(repeating:0,count:16-text.utf8.count)}
        var bytes=Data()
        for value:UInt32 in [0xfeed_facf,0x0100_000c,subtype,2,1,commandBytes,0,0,0x19,commandBytes] {bytes+=word(value)}
        bytes+=name("__TEXT")+wide(base)+wide(0x4000)+wide(0)+wide(512)
        for value:UInt32 in [5,5,declined ? 1:0,0] {bytes+=word(value)}
        if declined {bytes+=name("__swift5_types")+name("__TEXT")+wide(base+0x101)+wide(4)+Data(repeating:0,count:32)}
        return bytes+Data(repeating:0,count:512-bytes.count)
    }
    private func write(_ data:Data,_ name:String) throws -> URL {
        let url=root.appendingPathComponent(name);try data.write(to:url);return url
    }
    private func app(_ executable:Data) throws -> URL {
        let app=root.appendingPathComponent("Owned.app"),code=app.appendingPathComponent("Contents/MacOS")
        try FileManager.default.createDirectory(at:code,withIntermediateDirectories:true)
        try PropertyListSerialization.data(fromPropertyList:["CFBundleExecutable":"Main"],format:.xml,options:0)
            .write(to:app.appendingPathComponent("Contents/Info.plist"))
        try executable.write(to:code.appendingPathComponent("Main"));return app
    }
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftMetadataCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentsAreStrict() throws {
        for arguments in [[],["--arch","arm64"],["--input"],["--input",""],["--input","--arch"],["--input","a","--input","b"],
                          ["--input","a","--arch","x86_64"],["--input","a","--other","b"],["--input","a","extra"]] {
            XCTAssertThrowsError(try SwiftMetadataCommand(arguments:arguments,directory:root),arguments.joined(separator:" ")) {
                XCTAssertTrue($0 is SwiftMetadataCommandError)
            }
        }
        let command=try SwiftMetadataCommand(arguments:["--input","a","--arch","arm64e","--output","b.json"],directory:root)
        XCTAssertEqual(command.inputURL.lastPathComponent,"a");XCTAssertEqual(command.architecture,"arm64e")
        XCTAssertEqual(command.outputURL?.lastPathComponent,"b.json")
    }

    func testCompleteDocumentExitsZeroAndOutputHoldsTheSameBytes() throws {
        _=try write(image(),"thin")
        let result=try run(["--input","thin","--output","new.json"])
        XCTAssertEqual(result.exitStatus,0);XCTAssertNil(result.diagnostic)
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),result.standardOutput)
        XCTAssertTrue(try SwiftMetadataDocument.decode(result.standardOutput).isComplete)
        XCTAssertEqual(try run(["--input","thin"]).standardOutput,result.standardOutput)
    }

    func testDeclinedDocumentIsWrittenAndExitsTwo() throws {
        _=try write(image(declined:true),"declined")
        let result=try run(["--input","declined","--output","declined.json"])
        XCTAssertEqual(result.exitStatus,2)
        XCTAssertEqual(result.diagnostic,"Swift metadata is incomplete (0 section records read, 1 section record declined).")
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("declined.json")),result.standardOutput)
        XCTAssertFalse(try SwiftMetadataDocument.decode(result.standardOutput).isComplete)
    }

    func testDiagnosticCountsRecordsAndNamesByReason() throws {
        var document = try SwiftMetadataReader().read(Array(image(declined:true)))
        var section = try XCTUnwrap(document.sections.first)
        section.read = 4
        section.records = 4
        section.declined = [:]
        section.declinedAt = [:]
        document.sections = [section]
        document.typeReferences.total = 4
        document.typeReferences.read = 3
        document.typeReferences.declined = ["textLimit": 1]
        XCTAssertEqual(SwiftMetadataCommand.diagnostic(for: document),
            "Swift metadata is incomplete (4 section records read, 1 type name declined).")
        section.records = 8
        section.declined = ["a": 3, "b": 1]
        document.sections.append(section)
        XCTAssertEqual(SwiftMetadataCommand.diagnostic(for: document),
            "Swift metadata is incomplete (8 section records read, 4 section records declined, 1 type name declined).")
        document.sections.removeLast()
        document.typeReferences.read = 4
        document.typeReferences.declined = [:]
        document.contextsDeclined = "workLimit"
        XCTAssertTrue(SwiftMetadataCommand.diagnostic(for: document).contains("some parts or flags"))
    }

    func testArchitectureIsRequiredOnlyForTwoARM64Slices() throws {
        var universal=word(0xcafe_babe,bigEndian:true)+word(2,bigEndian:true)
        let slices:[(UInt32,Data)]=[(0,image()),(0x8000_0002,image(subtype:0x8000_0002))]
        for (index,slice) in slices.enumerated() {
            for field:UInt32 in [0x0100_000c,slice.0,UInt32((index+1)*4096),512,12] {universal+=word(field,bigEndian:true)}
        }
        for (index,slice) in slices.enumerated() {universal+=Data(repeating:0,count:(index+1)*4096-universal.count)+slice.1}
        _=try write(universal,"universal")
        XCTAssertThrowsError(try run(["--input","universal","--output","none.json"])) {
            XCTAssertEqual($0 as? SwiftMetadataFileError,.architectureRequired)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath:root.appendingPathComponent("none.json").path))
        XCTAssertEqual(try run(["--input","universal","--arch","arm64"]).exitStatus,0)
        XCTAssertEqual(try run(["--input","universal","--arch","arm64e"]).exitStatus,0)
    }

    func testExistingOutputIsNeverReplaced() throws {
        let input=try write(image(),"thin"),existing=try write(Data("kept".utf8),"existing.json")
        for output in ["existing.json","thin"] {
            XCTAssertThrowsError(try run(["--input","thin","--output",output])) {
                XCTAssertEqual($0 as? SwiftMetadataCommandError,.outputExists)
            }
        }
        let dangling=root.appendingPathComponent("dangling.json")
        try FileManager.default.createSymbolicLink(at:dangling,withDestinationURL:root.appendingPathComponent("absent.json"))
        XCTAssertThrowsError(try run(["--input","thin","--output","dangling.json"]))
        XCTAssertFalse(FileManager.default.fileExists(atPath:root.appendingPathComponent("absent.json").path))
        XCTAssertEqual(try Data(contentsOf:existing),Data("kept".utf8))
        XCTAssertEqual(try Data(contentsOf:input),image())
    }

    func testOutputInsideTheSelectedAppIsRefused() throws {
        let bundle=try app(image())
        let alias=root.appendingPathComponent("alias"),appLink=root.appendingPathComponent("linked-app")
        try FileManager.default.createSymbolicLink(at:alias,withDestinationURL:bundle.appendingPathComponent("Contents"))
        try FileManager.default.createSymbolicLink(at:appLink,withDestinationURL:bundle)
        for input in ["Owned.app","linked-app"] {
            for output in ["Owned.app/inside.json","Owned.app/Contents/MacOS/inside.json","alias/inside.json"] {
                XCTAssertThrowsError(try run(["--input",input,"--output",output]),input+" "+output)
                XCTAssertFalse(FileManager.default.fileExists(atPath:root.path+"/"+output))
            }
        }
        XCTAssertEqual(try run(["--input","Owned.app","--output","outside.json"]).exitStatus,0)
    }

    /// Runs the built command, so the dispatch, the streams and the exit codes are the real ones.
    func testExecutableExitCodesAndStreams() throws {
        _=try write(image(),"thin");_=try write(image(declined:true),"declined");_=try write(Data("text".utf8),"text")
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
        let complete=try execute(["swift-metadata","--input","thin"])
        XCTAssertEqual(complete.status,0,complete.error);XCTAssertEqual(complete.error,"")
        XCTAssertEqual(complete.output,try run(["--input","thin"]).standardOutput)
        let declined=try execute(["swift-metadata","--input","declined"])
        XCTAssertEqual(declined.status,2);XCTAssertEqual(declined.output,try run(["--input","declined"]).standardOutput)
        XCTAssertEqual(declined.error,"airs-entitlements: Swift metadata is incomplete (0 section records read, 1 section record declined).\n")
        let failed=try execute(["swift-metadata","--input","text"])
        XCTAssertEqual(failed.status,2);XCTAssertTrue(failed.output.isEmpty)
        XCTAssertEqual(failed.error,"airs-entitlements: The input is not a Mach-O file.\n")
        let help=try execute(["swift-metadata","--help"])
        XCTAssertEqual(help.status,0);XCTAssertEqual(help.output,Data((SwiftMetadataCommand.usage+"\n").utf8))
        let all=try execute(["--help"])
        XCTAssertTrue(String(decoding:all.output,as:UTF8.self).contains(SwiftMetadataCommand.usage))
    }
}
