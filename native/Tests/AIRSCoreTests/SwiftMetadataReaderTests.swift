import Foundation
import XCTest
@testable import AIRSCore

/// The owned images of the repository.
enum SwiftMetadataFixtures {
    static let names = ["client", "corners", "defaults", "functions", "generics", "imports", "kinds-arm64e",
                        "kinds-no-chained", "kinds-o", "kinds-onone", "legacy", "library", "names-off", "older",
                        "plain-c", "reflection-off", "views"]

    static var folder: URL {
        let project = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        return project.appendingPathComponent("fixtures/swift-runtime-metadata")
    }

    static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }
}

final class SwiftMetadataReaderTests: XCTestCase {
    private func read(_ name: String) throws -> SwiftMetadataDocument {
        try SwiftMetadataReader().read(SwiftMetadataFixtures.image(name))
    }

    private func type(_ name: String, in document: SwiftMetadataDocument) throws -> SwiftMetadataType {
        try XCTUnwrap(document.types.first { $0.name == name }, name)
    }

    private func texts(_ type: SwiftMetadataType) -> [String: String] {
        Dictionary(type.fields.compactMap { field in
            field.name.flatMap { name in field.type?.text.map { (name, $0) } }
        }, uniquingKeysWith: { first, _ in first })
    }

    func testEveryImageReadsAndAccounts() throws {
        for name in SwiftMetadataFixtures.names {
            let document = try read(name)
            for section in document.sections {
                XCTAssertEqual(section.records, section.read + section.declined.values.reduce(0, +), "\(name) \(section.name)")
            }
            XCTAssertEqual(document.typeReferences.total,
                           document.typeReferences.read + document.typeReferences.declined.values.reduce(0, +), name)
        }
        let plain = try read("plain-c")
        XCTAssertTrue(plain.sections.isEmpty && plain.types.isEmpty)
        XCTAssertTrue(plain.isComplete)
    }

    func testTypesAndFields() throws {
        for name in ["kinds-onone", "kinds-o", "kinds-arm64e"] {
            let document = try read(name)
            let plain = try type("Kinds.Plain", in: document)
            XCTAssertEqual(plain.kind, "struct", name)
            XCTAssertEqual(plain.module, "Kinds")
            XCTAssertEqual(plain.fields.map(\.name), ["width", "height", "label"])
            XCTAssertEqual(plain.fields.map { $0.type?.text }, ["Swift.Int", "Swift.Double", "Swift.String"])
            XCTAssertEqual(plain.fields.map(\.mutable), [false, true, true])
            XCTAssertTrue(try type("Kinds.Hidden", in: document).private)
            XCTAssertEqual(texts(try type("Kinds.Keeper", in: document))["hidden"], "Kinds.Hidden")
            XCTAssertEqual(texts(try type("Kinds.Outer", in: document))["middle"], "Kinds.Outer.Middle")
            let containers = texts(try type("Kinds.Containers", in: document))
            XCTAssertEqual(containers["result"], "Swift.Result<Swift.Int, Kinds.Failure>", name)
            XCTAssertEqual(containers["inline"], "Swift.InlineArray<4, Swift.UInt8>")
            XCTAssertEqual(texts(try type("Kinds.Functions", in: document))["cFunction"], "@convention(c) (Swift.Int32) -> Swift.Int32")
        }
        XCTAssertEqual(try read("kinds-arm64e").image.architecture, "arm64e")
        XCTAssertEqual(try read("kinds-arm64e").image.pointers.formats, [12])
        XCTAssertEqual(try read("legacy").image.pointers.formats, [2])
    }

    func testMissingPointersAndMetadata() throws {
        let unchained = try read("kinds-no-chained")
        XCTAssertEqual(unchained.image.pointers.encoding, "none")
        XCTAssertNotNil(unchained.typeReferences.declined["reference:noChainedFixups"])
        XCTAssertFalse(unchained.isComplete)
        XCTAssertTrue(try read("reflection-off").types.allSatisfy { $0.fieldMetadata == "absent" })
        XCTAssertTrue(try read("names-off").types.flatMap(\.fields).contains { $0.name == nil })
        XCTAssertEqual(try read("older").typeReferences.declined["accessorReference"], 2)
    }

    func testGenericsProtocolsAndConformances() throws {
        let document = try read("generics")
        let unique = try type("Generics.Unique", in: document)
        XCTAssertEqual(unique.generic?.parameters.map(\.name), ["A"])
        XCTAssertEqual(unique.generic?.requirements.map(\.text), ["A: ~Swift.Copyable"])
        XCTAssertEqual(unique.generic?.conditionalProtocols, ["Copyable"])
        XCTAssertTrue(unique.traits.contains("noncopyable"))
        XCTAssertEqual(try type("Generics.Level.Next.Last", in: document).generic?.parameters.map(\.name), ["A", "A1", "A2"])
        let refined = try XCTUnwrap(document.protocols.first { $0.name == "Generics.Refined" })
        XCTAssertEqual(refined.requirementSignature.prefix(2).map(\.text), ["A: Generics.Marked", "A: Generics.Pinned"])
        XCTAssertTrue(document.conformances.contains {
            $0.type.name == "Generics.DynamicProducer" && $0.protocol.name == "Generics.Producing"
        })
        XCTAssertTrue(document.associatedTypes.contains { !$0.types.isEmpty && $0.protocol.text != nil })
        XCTAssertEqual(document.types.count, 57)
        XCTAssertEqual(document.protocols.count, 11)
        XCTAssertEqual(document.conformances.count, 19)
    }

    func testImportedAndUnnamedShapes() throws {
        let client = try read("client")
        XCTAssertTrue(client.types.flatMap(\.fields).contains {
            $0.type?.text == "(<<opaque return type of $s7Library6VeiledV7produceQryFQOMQ>>.0)?"
        })
        let corners = try read("corners")
        XCTAssertTrue(corners.types.contains { $0.name.hasPrefix("(extension in Corners):Swift.Dictionary.") })
        XCTAssertEqual(try read("imports").builtinLayouts.count, 17)
    }

    /// Cut and changed images end in a document or a refusal, on threads as small as the app's: 512 KB of stack.
    func testHostileImages() throws {
        let images = try SwiftMetadataFixtures.names.map { ($0, try SwiftMetadataFixtures.image($0)) }
        DispatchQueue.concurrentPerform(iterations: images.count) { index in
            let (name, bytes) = images[index]
            var state = 0x9e37_79b9_7f4a_7c15 + UInt64(index)
            func random(_ bound: Int) -> Int {
                state ^= state << 13; state ^= state >> 7; state ^= state << 17
                return Int(state % UInt64(bound))
            }
            func attempt(_ bytes: [UInt8], _ label: String) {
                let start = Date()
                do { _ = try SwiftMetadataReader().read(bytes) }
                catch is SwiftMetadataRefusal {}
                catch { XCTFail("\(label): \(error)") }
                XCTAssertLessThan(Date().timeIntervalSince(start), 5, label)
            }
            for cut in 0..<40 { attempt(Array(bytes.prefix(bytes.count * cut / 40)), "\(name) cut \(cut)") }
            guard let image = try? SMImage(bytes) else { return XCTFail(name) }
            let ranges = image.sections.filter { $0.name.starts(with: Array("__swift".utf8)) && $0.size > 0 }.map {
                (image.segments[$0.segment].fileOffset + Int($0.address - image.segments[$0.segment].address), Int($0.size))
            }
            if ranges.isEmpty { return }
            for _ in 0..<200 {
                let (offset, size) = ranges[random(ranges.count)]
                var copy = bytes
                let at = offset + random(size)
                copy[at] = UInt8(random(256))
                attempt(copy, "\(name) byte \(at)")
            }
        }
    }

    func testRefusals() throws {
        let bytes = try SwiftMetadataFixtures.image("plain-c")
        func code(_ change: (inout [UInt8]) -> Void) -> String? {
            var copy = bytes
            change(&copy)
            do { _ = try SwiftMetadataReader().read(copy); return nil }
            catch let refusal as SwiftMetadataRefusal {
                XCTAssertNotNil(refusal.errorDescription)
                return refusal.code
            } catch { return "other" }
        }
        XCTAssertEqual(code { $0 = [] }, "notMachO64")
        XCTAssertEqual(code { $0[4] = 7 }, "unsupportedCPU")
        XCTAssertEqual(code { $0[12] = 1 }, "unsupportedFileType")
        XCTAssertEqual(code { $0[36] = 4 }, "malformedLoadCommands")
    }

    func testImageSizeLimit() {
        var bytes = [UInt8](repeating: 0, count: 536_870_913)
        func code() -> String? {
            do { _ = try SwiftMetadataReader().read(bytes); return nil }
            catch { return (error as? SwiftMetadataRefusal)?.code }
        }
        XCTAssertEqual(code(), "imageTooLarge")
        bytes.removeLast()
        XCTAssertEqual(code(), "notMachO64")
    }
}
