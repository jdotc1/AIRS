import Foundation
import XCTest
@testable import AIRSCore

final class SwiftTypeTextTests: XCTestCase {
    func testJoiningThePartsGivesEveryTextOfTheFixtureImages() throws {
        let images = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("fixtures/swift-runtime-metadata/images")
        var texts: Set<String> = []
        for name in try FileManager.default.contentsOfDirectory(atPath: images.path) where name.hasSuffix(".macho") {
            let image = try Data(contentsOf: images.appendingPathComponent(name))
            // Some images are made to be refused.
            guard let document = try? SwiftMetadataReader().read([UInt8](image)) else { continue }
            var values: [Any] = [try JSONSerialization.jsonObject(with: document.canonicalData())]
            while let value = values.popLast() {
                if let object = value as? [String: Any] {
                    if let text = object["text"] as? String { texts.insert(text) }
                    values += Array(object.values)
                } else if let list = value as? [Any] {
                    values += list
                }
            }
        }
        XCTAssertGreaterThan(texts.count, 100)
        for text in texts { XCTAssertEqual(SwiftTypeText(text).text, text) }
    }

    func testHandWrittenForms() {
        let forms = [
            "Swift.Int", "Main.Outer<Swift.Int>.Inner", "Main.Box<Swift.Int, Main.Key>?", "Swift.Int!", "[Swift.Int]",
            "[Swift.String : [Main.Item]?]", "()", "(Swift.Int, label: Swift.String, Swift.Int...)", "((Swift.Int) -> ())?",
            "Pack{SwiftUI.Text, A}", "Pack{}", "repeat A", "Swift.Int.Type", "Any", "Main.P & Swift.AnyObject",
            "@Sendable (Swift.Int) async throws -> [A]", "A.Swift.Sequence.Element",
            "(extension in Main):[Swift.Int].Inner<Swift.String>",
            "<<opaque return type in Main.Model>>.0", "<<opaque return type of $s4Main4makeQryFQOMQ>>.1<Swift.Int, Main.Key>",
            "Builtin.Int64", "FixedArray<4, Swift.Int>", "Main.`a type with spaces`", "«$s4Main»", "Swift.Int<", "A -> B)",
        ]
        for text in forms { XCTAssertEqual(SwiftTypeText(text).text, text) }
        XCTAssertEqual(SwiftTypeText("Main.Outer<Swift.Int>.Inner").name, "Main.Outer.Inner")
        XCTAssertEqual(SwiftTypeText("Main.Box<Swift.Int, Main.Key>").arguments.map(\.text), ["Swift.Int", "Main.Key"])
    }

    /// No document holds such texts. They must end quickly, on a small stack, and stay whole.
    func testUnterminatedAndDeepTextsStayWhole() {
        let many = 100_000
        let starts = ["«", "`", "(extension in ", "related decl '", "<<opaque return type "]
        var texts: [String] = starts.flatMap { (start: String) -> [String] in
            [start, "Main." + start, "(Swift.Int, " + start, String(repeating: start, count: many)]
        }
        texts.append("Swift.Int" + String(repeating: "?", count: many))
        texts.append(String(repeating: "[", count: many))
        texts.append(String(repeating: "Main.Box<", count: many) + "Swift.Int" + String(repeating: ">", count: many))
        let finished = expectation(description: "every text is read")
        let thread = Thread { [texts] in
            for text in texts { XCTAssertEqual(SwiftTypeText(text).text, text, String(text.prefix(40))) }
            finished.fulfill()
        }
        thread.stackSize = 512 * 1024
        thread.start()
        wait(for: [finished], timeout: 120)
    }

    /// The name of an extension can hold `?.`, and a saved document any number of them.
    func testAnExtensionNameWithManyOptionalsIsReadInLinearTime() {
        let text = "(extension in M):X" + String(repeating: "?.", count: 1 << 20) + "Y"
        // Under a second here; copying the rest of the name at each `?` takes more than 40.
        XCTAssertLessThan(processorSeconds { XCTAssertEqual(SwiftTypeText(text).text, text) }, 15)
    }

    func testOpaqueFunctionNames() throws {
        func name(_ symbol: String) -> String? { SwiftOpaqueFunctionName.parse(symbol).map { "\($0.type) \($0.name)" } }
        XCTAssertEqual(name("$s7SwiftUI4ViewPAAE3tag_15includeOptionalQrqd___SbtSHRd__lFQOMQ"), "View tag(_:includeOptional:)")
        XCTAssertEqual(name("$s7SwiftUI4ViewPAAE11buttonStyleyQrqd__AA06ButtonE0Rd__lFQOMQ"), "View buttonStyle(_:)")
        XCTAssertEqual(name("$s7Corners5MakerV6opaqueQrvpQOMQ"), "Maker opaque")
        XCTAssertEqual(name("$s4Demo4makeQryFQOMQ"), " make()")
        XCTAssertEqual(SwiftOpaqueFunctionName.parse("$s7SwiftUI4ViewPAAE11buttonStyleyQrqd__AA06ButtonE0Rd__lFQOMQ")?
            .isProtocolExtension, true)
        for symbol in ["", "$s", "QOMQ", "$sQOMQ", "$s7SwiftUI4ViewPAAE99xQrvpQOMQ", "$s4Demo4makeQryFQO",
                       "$s4Demo" + String(repeating: "A999999a", count: 4_000) + "FQOMQ"] {
            XCTAssertNil(SwiftOpaqueFunctionName.parse(symbol), symbol)
        }
    }

    /// Each container level can carry its own run of `?`. The finished type stays as shallow as the parser.
    func testOptionalRunsOfNestedTypesStayShallow() {
        var nested = String(repeating: "[", count: 20) + "A"
        for level in stride(from: 20, through: 1, by: -1) { nested += String(repeating: "?", count: 199 - level) + "]" }
        let fits = "Swift.Int" + String(repeating: "?", count: 200)
        let over = "[Swift.Int" + String(repeating: "?", count: 199) + "]?"
        let finished = expectation(description: "every text is read")
        let thread = Thread { [nested] in
            func height(_ type: SwiftTypeText) -> Int {
                switch type {
                case .optional(let wrapped, _): 1 + height(wrapped)
                case .array(let element): 1 + height(element)
                default: 0
                }
            }
            for text in [nested, fits, over] {
                let parsed = SwiftTypeText.parsed(text)
                XCTAssertEqual(parsed.type.text, text)
                XCTAssertLessThanOrEqual(height(parsed.type), 200)
                XCTAssertEqual(parsed.tooDeep.isEmpty, text == fits)
            }
            XCTAssertEqual(SwiftTypeText(over), .other(over))
            finished.fulfill()
        }
        thread.stackSize = 512 * 1024
        thread.start()
        wait(for: [finished], timeout: 20)
    }
}
