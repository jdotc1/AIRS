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
        XCTAssertTrue(text.hasPrefix("{\"associatedTypes\":[],\"builtinLayouts\":[],\"conformances\":[],\"image\":{\"architecture\""))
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
