import CryptoKit
import Darwin
import Foundation
import XCTest
@testable import AIRSCore

/// Small images written by the test. None of them is ever loaded or run.
private enum Image {
    static let arm64: (cpu: UInt32, subtype: UInt32) = (0x0100_000c, 0)
    static let arm64e: (cpu: UInt32, subtype: UInt32) = (0x0100_000c, 0x8000_0002)
    static let intel: (cpu: UInt32, subtype: UInt32) = (0x0100_0007, 3)

    static func word(_ value: UInt32, bigEndian: Bool = false) -> Data {
        var ordered = bigEndian ? value.bigEndian : value.littleEndian
        return Data(bytes: &ordered, count: 4)
    }
    /// One `__TEXT` segment over the whole 512 bytes, without any Swift section.
    static func thin(_ type: (cpu: UInt32, subtype: UInt32), fileType: UInt32 = 2) -> Data {
        var bytes = Data()
        for value: UInt32 in [0xfeed_facf, type.cpu, type.subtype, fileType, 1, 72, 0, 0, 0x19, 72] { bytes += word(value) }
        bytes += Data("__TEXT".utf8) + Data(repeating: 0, count: 10)
        for value: UInt64 in [0x1_0000_0000, 0x4000, 0, 512] { bytes += word(UInt32(truncatingIfNeeded: value)) + word(UInt32(value >> 32)) }
        for value: UInt32 in [5, 5, 0, 0] { bytes += word(value) }
        return bytes + Data(repeating: 0, count: 512 - bytes.count)
    }
    static func universal(_ types: [(cpu: UInt32, subtype: UInt32)]) -> Data {
        var bytes = word(0xcafe_babe, bigEndian: true) + word(UInt32(types.count), bigEndian: true)
        for (index, type) in types.enumerated() {
            for field: UInt32 in [type.cpu, type.subtype, UInt32((index + 1) * 4096), 512, 12] { bytes += word(field, bigEndian: true) }
        }
        for (index, type) in types.enumerated() {
            bytes += Data(repeating: 0, count: (index + 1) * 4096 - bytes.count) + thin(type)
        }
        return bytes
    }
}

final class SwiftMetadataFileTests: XCTestCase {
    private var root = URL(fileURLWithPath: "/")

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("airs-swift-metadata-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    }
    override func tearDownWithError() throws { try FileManager.default.removeItem(at: root) }

    private func write(_ data: Data, _ name: String) throws -> URL {
        let url = root.appendingPathComponent(name)
        try data.write(to: url)
        return url
    }
    private func app(_ executable: Data?, name: String? = "Main") throws -> URL {
        let app = root.appendingPathComponent("Owned-\(UUID().uuidString).app")
        let code = app.appendingPathComponent("Contents/MacOS")
        try FileManager.default.createDirectory(at: code, withIntermediateDirectories: true)
        var plist = ["CFBundleIdentifier": "example.metadata"]
        plist["CFBundleExecutable"] = name
        try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
            .write(to: app.appendingPathComponent("Contents/Info.plist"))
        if let executable { try executable.write(to: code.appendingPathComponent("Main")) }
        return app
    }
    /// The document says which bytes the reader was given.
    private func assertDocument(_ document: SwiftMetadataDocument, describes bytes: Data, _ architecture: String,
                                file: StaticString = #filePath, line: UInt = #line) throws {
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: document.canonicalData()) as? [String: Any])
        let image = try XCTUnwrap(object["image"] as? [String: Any])
        XCTAssertEqual(image["architecture"] as? String, architecture, file: file, line: line)
        XCTAssertEqual(image["bytes"] as? Int, bytes.count, file: file, line: line)
        XCTAssertEqual(image["sha256"] as? String, SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined(), file: file, line: line)
    }
    private func assertFails(_ url: URL, _ expected: SwiftMetadataFileError, architecture: String? = nil,
                             file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertThrowsError(try SwiftMetadataFile.read(url, architecture: architecture), file: file, line: line) {
            XCTAssertEqual($0 as? SwiftMetadataFileError, expected, file: file, line: line)
        }
    }

    func testThinFileIsOneSliceAndNeedsNoArchitecture() throws {
        let bytes = Image.thin(Image.arm64), url = try write(bytes, "thin")
        let slice = SwiftMetadataSlice(architecture: "arm64", offset: 0, size: 512)
        XCTAssertEqual(try SwiftMetadataFile.slices(at: url), [slice])
        let result = try SwiftMetadataFile.read(url)
        XCTAssertEqual(result.slice, slice)
        XCTAssertTrue(result.document.isComplete)
        XCTAssertTrue(PathContainment.sameLocation(result.image, url))
        try assertDocument(result.document, describes: bytes, "arm64")
        assertFails(url, .missingArchitecture("arm64e"), architecture: "arm64e")
    }

    func testUniversalFileReadsOnlyTheChosenARM64Slice() throws {
        let url = try write(Image.universal([Image.intel, Image.arm64, Image.arm64e]), "universal")
        XCTAssertEqual(try SwiftMetadataFile.slices(at: url), [
            .init(architecture: "x86_64", offset: 4096, size: 512),
            .init(architecture: "arm64", offset: 8192, size: 512),
            .init(architecture: "arm64e", offset: 12288, size: 512)])
        for (name, type, offset) in [("arm64", Image.arm64, UInt64(8192)), ("arm64e", Image.arm64e, 12288)] {
            let result = try SwiftMetadataFile.read(url, architecture: name)
            XCTAssertEqual(result.slice.offset, offset)
            try assertDocument(result.document, describes: Image.thin(type), name)
        }
        assertFails(url, .architectureRequired)
        assertFails(url, .missingArchitecture("x86_64"), architecture: "x86_64")
    }

    func testOneARM64SliceNeedsNoChoiceAndNoneIsRefused() throws {
        let one = try write(Image.universal([Image.intel, Image.arm64e]), "one")
        XCTAssertEqual(try SwiftMetadataFile.read(one).slice.architecture, "arm64e")
        assertFails(one, .missingArchitecture("arm64"), architecture: "arm64")
        assertFails(try write(Image.thin(Image.intel), "intel"), .noARM64Slice)
        let other = try write(Image.universal([Image.intel, (cpu: 0x0100_0007, subtype: 8)]), "other")
        XCTAssertEqual(try SwiftMetadataFile.slices(at: other).map(\.architecture), ["x86_64", "cpu-16777223-8"])
        assertFails(other, .noARM64Slice)
    }

    func testOnlyTheChosenSliceMustBeUsual() throws {
        var bytes = Image.universal([Image.intel, Image.arm64])
        // The Intel slice becomes an object file with a load-command count that no size allows.
        bytes.replaceSubrange(4096 + 12 ..< 4096 + 20, with: Image.word(1) + Image.word(.max))
        XCTAssertEqual(try SwiftMetadataFile.read(try write(bytes, "unusual")).slice.offset, 8192)
        // A table that calls an arm64e slice arm64 is refused: the choice would name one and read the other.
        bytes.replaceSubrange(8192 + 8 ..< 8192 + 12, with: Image.word(Image.arm64e.subtype))
        assertFails(try write(bytes, "disagreeing"), .invalidUniversal("Universal and thin architecture declarations disagree."))
    }

    func testAppMeansItsPrincipalExecutable() throws {
        let bytes = Image.thin(Image.arm64), bundle = try app(bytes)
        let main = bundle.appendingPathComponent("Contents/MacOS/Main")
        try Image.thin(Image.intel).write(to: bundle.appendingPathComponent("Contents/MacOS/Another"))
        let result = try SwiftMetadataFile.read(bundle)
        XCTAssertTrue(PathContainment.sameLocation(result.image, main))
        try assertDocument(result.document, describes: bytes, "arm64")
        XCTAssertEqual(try SwiftMetadataFile.slices(at: bundle).map(\.architecture), ["arm64"])
        let universal = try app(Image.universal([Image.arm64, Image.arm64e]))
        assertFails(universal, .architectureRequired)
        XCTAssertEqual(try SwiftMetadataFile.read(universal, architecture: "arm64e").slice.offset, 8192)
    }

    func testAppWithoutAUsablePrincipalExecutableIsRefused() throws {
        let unusable = "The principal executable is missing, is a link, cannot be read or is not a Mach-O file in Contents/MacOS."
        assertFails(try app(nil), .invalidApp(unusable))
        assertFails(try app(Data("#!/bin/sh\nexit 0\n".utf8)), .invalidApp(unusable))
        let linked = try app(nil), outside = try write(Image.thin(Image.arm64), "outside")
        try FileManager.default.createSymbolicLink(at: linked.appendingPathComponent("Contents/MacOS/Main"), withDestinationURL: outside)
        assertFails(linked, .invalidApp(unusable))
        assertFails(try app(Image.thin(Image.arm64), name: nil), .invalidApp("Contents/Info.plist names no principal executable."))
        assertFails(try app(nil, name: "../../../outside"), .invalidApp("App Info.plist has no safe principal executable name."))
        let empty = root.appendingPathComponent("Empty.app")
        try FileManager.default.createDirectory(at: empty, withIntermediateDirectories: false)
        assertFails(empty, .invalidApp("Contents/Info.plist could not be read."))
    }

    func testLinkIsResolvedAndItsTargetReported() throws {
        let bytes = Image.thin(Image.arm64), target = try write(bytes, "target")
        let link = root.appendingPathComponent("link")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: target)
        let result = try SwiftMetadataFile.read(link)
        XCTAssertEqual(result.image.lastPathComponent, "target")
        try assertDocument(result.document, describes: bytes, "arm64")
        let appLink = root.appendingPathComponent("shortcut")
        try FileManager.default.createSymbolicLink(at: appLink, withDestinationURL: app(bytes))
        XCTAssertEqual(try SwiftMetadataFile.read(appLink).image.lastPathComponent, "Main")
        let dangling = root.appendingPathComponent("dangling")
        try FileManager.default.createSymbolicLink(at: dangling, withDestinationURL: root.appendingPathComponent("absent"))
        assertFails(dangling, .brokenLink)
    }

    func testFoldersPipesDevicesAndShortFilesAreRefused() throws {
        assertFails(root, .folder)
        let pipe = root.appendingPathComponent("pipe")
        XCTAssertEqual(mkfifo(pipe.path, 0o600), 0)
        assertFails(pipe, .notRegularFile)
        assertFails(URL(fileURLWithPath: "/dev/null"), .notRegularFile)
        for (index, length) in [0, 3, 4, 31].enumerated() {
            assertFails(try write(Image.thin(Image.arm64).prefix(length), "short-\(index)"), .notMachO)
        }
        assertFails(try write(Data(repeating: 0x41, count: 64), "text"), .notMachO)
        assertFails(root.appendingPathComponent("absent"), .cannotOpen("No such file or directory"))
        let truncated = try write(Image.universal([Image.arm64, Image.arm64e]).prefix(8192), "truncated")
        XCTAssertThrowsError(try SwiftMetadataFile.read(truncated)) {
            guard case SwiftMetadataFileError.invalidUniversal = $0 else { return XCTFail("\($0)") }
        }
    }

    func testReaderRefusalPassesThrough() throws {
        let object = try write(Image.thin(Image.arm64, fileType: 1), "object")
        XCTAssertThrowsError(try SwiftMetadataFile.read(object)) {
            XCTAssertEqual($0 as? SwiftMetadataRefusal, SwiftMetadataRefusal(code: "unsupportedFileType"))
        }
    }

    func testSliceAboveTheLimitIsRefusedBeforeItIsRead() throws {
        let url = try write(Image.thin(Image.arm64), "large")
        // A sparse file: the length is set without writing the bytes.
        XCTAssertEqual(truncate(url.path, off_t(SwiftMetadataFile.maximumSliceBytes) + 1), 0)
        assertFails(url, .sliceTooLarge)
    }

    func testAChangeDuringTheReadIsRefused() throws {
        let plain = try write(Image.thin(Image.arm64), "changing"), bundle = try app(Image.thin(Image.arm64))
        for (input, image) in [(plain, plain), (bundle, bundle.appendingPathComponent("Contents/MacOS/Main"))] {
            XCTAssertThrowsError(try SwiftMetadataFile.read(input, architecture: nil, afterReading: {
                XCTAssertEqual(truncate(image.path, 600), 0)
            })) { XCTAssertEqual($0 as? SwiftMetadataFileError, .changed) }
            XCTAssertThrowsError(try SwiftMetadataFile.readWithFunctionMap(input, architecture: nil, afterReading: {
                XCTAssertEqual(truncate(image.path, 500), 0)
            })) { XCTAssertEqual($0 as? SwiftMetadataFileError, .changed) }
        }
    }
}
