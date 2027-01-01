import Foundation
import XCTest
@testable import AIRSCore

final class SwiftMetadataDocumentTests: XCTestCase {
    private func read(_ name: String) throws -> SwiftMetadataDocument {
        try SwiftMetadataReader().read(SwiftMetadataFixtures.image(name))
    }

    func testEveryImageDecodesToAnEqualDocument() throws {
        for name in SwiftMetadataFixtures.names {
            let document = try read(name)
            let data = document.canonicalData()
            XCTAssertEqual(try SwiftMetadataDocument.decode(data), document, name)
        }
    }

    func testCanonicalForm() throws {
        var document = try read("plain-c")
        document.uninterpretedSections = ["a\"b\\c\n\u{1}\u{e9}\u{1f600}"]
        let text = String(decoding: document.canonicalData(), as: UTF8.self)
        XCTAssertTrue(text.hasPrefix("{\"associatedTypes\":[],\"builtinLayouts\":[],\"conformances\":[],\"contexts\":[],\"image\":{\"architecture\""))
        XCTAssertTrue(text.contains(#""uninterpretedSections":["a\"b\\c\n\u0001\u00e9\ud83d\ude00"]"#))
        XCTAssertTrue(text.contains("\"typeReferences\":{\"read\":0,\"total\":0}"))
        XCTAssertTrue(text.hasSuffix("}\n") && !text.contains(": "))
        XCTAssertEqual(try SwiftMetadataDocument.decode(document.canonicalData()), document)
    }

    func testCompleteness() throws {
        var document = try read("plain-c")
        var type = SwiftMetadataType(address: 4, kind: "struct", name: "M.S", section: "__swift5_types", flags: 17)
        document.types = [type]
        XCTAssertTrue(document.isComplete)
        type.fieldMetadata = "declined:fieldCount"
        document.types = [type]
        XCTAssertFalse(document.isComplete)
    }

    /// §12.1 orders the lists by address and §4 lets no descriptor occur twice; §12.2 gives the kinds.
    func testDecodeRefusesWhatNoReaderWrites() throws {
        var folder = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { folder.deleteLastPathComponent() }
        folder.appendPathComponent("fixtures/swift-runtime-metadata/expected")
        let expected = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        XCTAssertGreaterThan(expected.count, 10)
        for url in expected where url.pathExtension == "json" {
            XCTAssertNoThrow(try SwiftMetadataDocument.decode(Data(contentsOf: url)), url.lastPathComponent)
        }
        let original = try read("views")
        func refused(_ label: String, _ change: (inout SwiftMetadataDocument) -> Void) {
            var document = original
            change(&document)
            document.typeReferences = SwiftMetadataDocument.count(document.writtenTypeReferences)
            for index in document.sections.indices {
                let name = document.sections[index].name
                let listed: Int? = switch name {
                case "__swift5_types": document.types.count
                case "__swift5_protos": document.protocols.count
                case "__swift5_proto": document.conformances.count
                case "__swift5_assocty": document.associatedTypes.count
                default: nil
                }
                guard let listed else { continue }
                document.sections[index].records += listed - document.sections[index].read
                document.sections[index].read = listed
            }
            XCTAssertThrowsError(try SwiftMetadataDocument.decode(document.canonicalData()), label) {
                XCTAssertEqual(($0 as? SwiftMetadataRefusal)?.code, "invalidDocument", label)
            }
        }
        XCTAssertNoThrow(try SwiftMetadataDocument.decode(original.canonicalData()))
        refused("types out of order") { $0.types.swapAt(0, 1) }
        refused("a type twice") { $0.types.insert($0.types[0], at: 0) }
        refused("a conformance twice") { $0.conformances.insert($0.conformances[0], at: 0) }
        refused("conformances out of order") { $0.conformances.swapAt(0, 1) }
        refused("associated types out of order") { $0.associatedTypes.swapAt(0, 1) }
        refused("an unknown kind") { $0.types[0].kind = "somethingElse" }
        var protocols = try read("kinds-onone")
        protocols.protocols.swapAt(0, 1)
        XCTAssertThrowsError(try SwiftMetadataDocument.decode(protocols.canonicalData()), "protocols out of order")
    }

    func testDecodeRefusesAnythingElse() throws {
        let text = String(decoding: try read("generics").canonicalData(), as: UTF8.self)
        func refused(_ changed: String, _ label: String) {
            XCTAssertNotEqual(changed, text, label)
            XCTAssertThrowsError(try SwiftMetadataDocument.decode(Data(changed.utf8)), label) {
                XCTAssertTrue($0 is SwiftMetadataRefusal, label)
            }
        }
        func replacingFirst(_ old: String, _ new: String) -> String {
            guard let range = text.range(of: old) else { return text }
            return text.replacingCharacters(in: range, with: new)
        }
        refused(String(text.dropLast()), "no line feed")
        refused(replacingFirst("\"schemaVersion\":1", "\"schemaVersion\":2"), "changed byte")
        refused(replacingFirst("\"records\":", "\"records\":1"), "wrong count")
        refused(replacingFirst("{", "{\"added\":1,"), "added key")
        refused(replacingFirst("\"kind\":\"airs", "\"kind\": \"airs"), "space")
        refused(replacingFirst("\"associatedTypes\":", "\"associatedTypes\":[],\"associatedTypes\":"), "duplicate key")
        refused("[" + String(repeating: "[", count: 100_000), "deep nesting")
        // Two sections of one name, both with counts that add up. The reader takes the first of each name.
        var document = try read("generics")
        document.sections.append(try XCTUnwrap(document.sections.first { $0.name == "__swift5_proto" }))
        refused(String(decoding: document.canonicalData(), as: UTF8.self), "repeated section")
    }
}
