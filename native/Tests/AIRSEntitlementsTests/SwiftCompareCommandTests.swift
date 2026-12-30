import Foundation
import XCTest
import AIRSCore
@testable import AIRSEntitlements

/// What is particular to `swift-compare`: two inputs of three kinds, and what its status says.
final class SwiftCompareCommandTests:XCTestCase {
    private var root=URL(fileURLWithPath:"/")

    override func setUpWithError() throws {
        root=FileManager.default.temporaryDirectory.appendingPathComponent("AIRS-swift-compare-command-"+UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
    }
    override func tearDownWithError() throws {try FileManager.default.removeItem(at:root)}

    /// Owned, compile-only files. The bytes are data: nothing is loaded or executed.
    private func fixture(_ path:String) throws -> Data {
        let project=(0..<4).reduce(URL(fileURLWithPath:#filePath)) {url,_ in url.deletingLastPathComponent()}
        return try Data(contentsOf:project.appendingPathComponent("fixtures/swift-metadata-comparison/"+path))
    }
    private func write(_ data:Data,_ name:String) throws {try data.write(to:root.appendingPathComponent(name))}
    private func run(_ arguments:[String]) throws -> SwiftMetadataCommand.Result {
        try SwiftCompareCommand(arguments:arguments,directory:root).run()
    }

    func testArgumentsAreRefusedBeforeAnythingIsRead() {
        for arguments in [[],["--before","a"],["--after","a"],["--before","a","--after"],["--input","a","--after","b"],
                          ["--before","a","--after","b","--arch","x86_64"],["--before","a","--before","a","--after","b"]] {
            XCTAssertThrowsError(try SwiftCompareCommand(arguments:arguments,directory:root)) {
                XCTAssertEqual($0 as? SwiftCompareCommandError,.arguments)
            }
        }
    }

    /// A binary, an app and a saved document of the same build are the same input.
    func testEveryKindOfInputGivesTheSameComparison() throws {
        let code=root.appendingPathComponent("After.app/Contents/MacOS")
        try FileManager.default.createDirectory(at:code,withIntermediateDirectories:true)
        try PropertyListSerialization.data(fromPropertyList:["CFBundleExecutable":"Main"],format:.xml,options:0)
            .write(to:root.appendingPathComponent("After.app/Contents/Info.plist"))
        try fixture("images/after.macho").write(to:code.appendingPathComponent("Main"))
        for name in ["before","after"] {
            try write(fixture("images/\(name).macho"),name);try write(fixture("documents/\(name).json"),name+".json")
        }
        let expected=try fixture("expected/before-after.json")
        for (before,after) in [("before","after"),("before.json","after"),("before","After.app"),("before.json","after.json")] {
            XCTAssertEqual(try run(["--before",before,"--after",after]).standardOutput,expected,"\(before) \(after)")
        }
        XCTAssertEqual(try run(["--before","before","--after","after","--output","new.json"]).standardOutput,expected)
        XCTAssertEqual(try Data(contentsOf:root.appendingPathComponent("new.json")),expected)
        XCTAssertThrowsError(try run(["--before","before","--after","After.app","--output","After.app/Contents/new.json"]))
        XCTAssertThrowsError(try run(["--before","before","--after","after","--output","new.json"])) {
            XCTAssertEqual($0 as? SwiftMetadataCommandError,.outputExists)
        }
    }

    func testTheStatusSaysWhetherAnythingDiffersAndWhetherAllWasCompared() throws {
        for name in ["before","after","before-names-off"] {try write(fixture("documents/\(name).json"),name)}
        let same=try run(["--before","before-names-off","--after","before-names-off"])
        XCTAssertEqual(same.exitStatus,2)
        XCTAssertTrue(try XCTUnwrap(same.diagnostic).hasPrefix("Swift comparison is incomplete: 0 differences found, and "))
        let unchanged=try run(["--before","before","--after","before"])
        XCTAssertEqual(unchanged.exitStatus,0);XCTAssertNil(unchanged.diagnostic)
        // One number of an imported type's layout: everything is compared, and one entry differs.
        let text=String(decoding:try fixture("documents/before.json"),as:UTF8.self),key=try XCTUnwrap(text.range(of:"\"stride\":"))
        try write(Data(text.replacingCharacters(in:key,with:"\"stride\":1").utf8),"stride")
        let one=try run(["--before","before","--after","stride"])
        XCTAssertEqual(one.exitStatus,1);XCTAssertNil(one.diagnostic)
        XCTAssertTrue(String(decoding:one.standardOutput,as:UTF8.self).contains("\"facet\":\"stride\""))
        let different=try run(["--before","before","--after","after"])
        XCTAssertEqual(different.exitStatus,2)
        XCTAssertEqual(different.diagnostic,"Swift comparison is incomplete: 58 differences found, and 2 entries could not be compared in full; the document gives the reasons.")
    }

    func testAListThatIsNotCompleteIsSaidSoWithoutAnOpenEntry() throws {
        // No section at all, so nothing is declined and the reflection metadata is not whole.
        let text=String(decoding:try fixture("documents/before.json"),as:UTF8.self)
        var document=try XCTUnwrap(JSONSerialization.jsonObject(with:Data(text.utf8)) as? [String:Any])
        for key in ["sections","types","protocols","conformances","associatedTypes","builtinLayouts","unattachedFields",
                    "uninterpretedSections"] {document[key]=[Any]()}
        document["typeReferences"]=["read":0,"total":0]
        var data=try JSONSerialization.data(withJSONObject:document,options:[.sortedKeys,.withoutEscapingSlashes])
        data.append(10)
        try write(data,"bare")
        let result=try run(["--before","bare","--after","bare"])
        XCTAssertEqual(result.exitStatus,2)
        XCTAssertEqual(result.diagnostic,"Swift comparison is incomplete: 0 differences found, but some lists are not complete; the document says which.")
    }

    func testARefusalNamesTheInput() throws {
        try write(fixture("documents/before.json"),"before");try write(Data("text".utf8),"text");try write(Data("{}\n".utf8),"object")
        try write(Data("{ }".utf8),"loose")
        for (arguments,reason) in [
            (["--before","before","--after","text"],"The after input was refused. The input is not a Mach-O file."),
            (["--before","text","--after","before"],"The before input was refused. The input is not a Mach-O file."),
            (["--before","before","--after","object"],"The after input was refused. The document was not written with the metadata model that this version compares."),
            (["--before","loose","--after","before"],"The before input was refused. The data is not a canonical Swift metadata document."),
        ] {
            XCTAssertThrowsError(try run(arguments)) {XCTAssertEqual($0.localizedDescription,reason)}
        }
        XCTAssertThrowsError(try run(["--before","before","--after","missing"])) {
            XCTAssertTrue($0.localizedDescription.hasPrefix("The after input was refused. "),$0.localizedDescription)
        }
    }

    /// Runs the built command, so the dispatch, the streams and the exit codes are the real ones.
    func testExecutableExitCodesAndStreams() throws {
        for name in ["before","after"] {try write(fixture("images/\(name).macho"),name)}
        try write(Data("text".utf8),"text")
        let products=Bundle(for:Self.self).bundleURL.deletingLastPathComponent()
        func execute(_ arguments:[String]) throws -> (status:Int32,output:Data,error:String) {
            let output=root.appendingPathComponent("stdout-"+UUID().uuidString),error=root.appendingPathComponent("stderr-"+UUID().uuidString)
            try Data().write(to:output);try Data().write(to:error)
            let task=Process();task.executableURL=products.appendingPathComponent("airs-entitlements")
            task.arguments=["swift-compare"]+arguments;task.currentDirectoryURL=root
            task.standardOutput=try FileHandle(forWritingTo:output);task.standardError=try FileHandle(forWritingTo:error)
            try task.run();task.waitUntilExit()
            return (task.terminationStatus,try Data(contentsOf:output),String(decoding:try Data(contentsOf:error),as:UTF8.self))
        }
        let compared=try execute(["--before","before","--after","after"]),direct=try run(["--before","before","--after","after"])
        XCTAssertEqual(compared.status,direct.exitStatus);XCTAssertEqual(compared.output,direct.standardOutput)
        XCTAssertEqual(compared.error,direct.diagnostic.map {"airs-entitlements: \($0)\n"} ?? "")
        let failed=try execute(["--before","before","--after","text"])
        XCTAssertEqual(failed.status,2);XCTAssertTrue(failed.output.isEmpty)
        XCTAssertEqual(failed.error,"airs-entitlements: The after input was refused. The input is not a Mach-O file.\n")
        let help=try execute(["--help"])
        XCTAssertEqual(help.status,0);XCTAssertEqual(help.output,Data((SwiftCompareCommand.usage+"\n").utf8))
    }
}
