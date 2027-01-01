import Foundation
import XCTest
@testable import AIRSCore

/// Each declaration here was compared with the source of its owned image. What differs from that source
/// is what an image does not record: functions, computed properties, default values, marker protocols.
final class SwiftDeclarationTests: XCTestCase {
    private func declaration(_ name: String, _ interface: SwiftInterface,
                             _ choice: SwiftNameStyle.Choice = .short, longest: Int? = nil) throws -> String {
        let entry = try XCTUnwrap(interface.entry(named: name), name)
        return interface.declaration(of: entry, names: choice, longestType: longest).text
    }

    private func check(_ image: String, _ expected: [(String, String)],
                       file: StaticString = #filePath, line: UInt = #line) throws {
        let interface = try SwiftInterfaceFixtures.interface(image)
        for (name, text) in expected {
            XCTAssertEqual(try declaration(name, interface), text, name, file: file, line: line)
        }
    }

    func testStructsClassesAndActors() throws {
        try check("kinds-onone", [
            ("Kinds.Plain", """
            struct Plain {
                let width: Int
                var height: Double
                var label: String
            }
            """),
            ("Kinds.Empty", "struct Empty {}"),
            ("Kinds.Hidden", """
            private struct Hidden {
                var secret: Int
            }
            """),
            ("Kinds.Ledger", """
            actor Ledger: Actor {
                var $defaultActor: Builtin.DefaultActorStorage // added by the compiler
                var total: Int
                var history: [Int]
            }
            """),
            ("Kinds.References", """
            class References {
                weak var weakly: Root?
                unowned var strictly: Root
                unowned(unsafe) var unchecked: Root
                weak var weakObject: AnyObject?
                unowned var maybe: Root?
                weak var weakShape: ClassShape?
                unowned var strictShape: ClassShape
                var $__lazy_storage_$_computed: Int? // storage of lazy var computed
                var _level: Clamped
            }
            """),
            ("Kinds.Cabinet", """
            struct Cabinet: ~Copyable {
                var slot: Slot
                var resource: Resource
            }
            """),
            ("Kinds.FixedDerived", """
            class FixedDerived: GenericBase<Int> {
                var total: Int
            }
            """),
            ("Kinds.GenericDerived", """
            class GenericDerived<A, B>: GenericBase<A> {
                var other: B?
            }
            """)
        ])
    }

    func testCases() throws {
        try check("kinds-onone", [
            ("Kinds.Several", """
            enum Several {
                case pair(first: Int, second: String)
                case point(x: Double, y: Double)
                case plain(Plain)
                case bare
                case other
            }
            """),
            ("Kinds.Tree", """
            enum Tree {
                indirect case node(Tree, value: Int, Tree)
                case leaf
            }
            """),
            ("Kinds.Uninhabited", "enum Uninhabited {}")
        ])
        try check("corners", [
            ("Corners.Payloads", """
            enum Payloads {
                case number(Int)
                case nothing(())
                case bare
                case never(Never)
                case empty(Hollow)
                case last
            }
            """)
        ])
    }

    func testParametersAndRequirementsOfTheirOwn() throws {
        try check("generics", [
            ("Generics.Owner.State", """
            enum Owner.State {
                case busy(A.Element)
                case idle
            }
            """),
            ("Generics.Pairing.With", """
            struct Pairing.With<each A1> {
                var first: (repeat A)
                var second: (repeat A1)
            }
            """),
            ("Generics.FixedBuffer", """
            struct FixedBuffer<let A: Int, B> {
                var storage: InlineArray<A, B>
            }
            """)
        ])
        try check("corners", [
            // Not generic in the source: `A1` belongs to the type that is extended.
            ("(extension in Corners):Corners.Outer.Inner.Choice", """
            enum Outer.Inner.Choice where A1: Equatable {
                case one(A1)
                case two(A)
            }
            """),
            ("(extension in Corners):Corners.Outer.Inner.Third.Same", """
            struct Outer.Inner.Third.Same<A3> where A == A1 {
                var value: (A, A2, A3)
            }
            """),
            ("(extension in Corners):Swift.Dictionary.Title", """
            struct Dictionary.Title<A, B> where A: Hashable, B == String {
                // some parameters can belong to the extended type
                var key: A
            }
            """)
        ])
    }

    func testConformancesAndAssociatedTypes() throws {
        try check("generics", [
            ("Generics.Outer", """
            struct Outer<A>: Keyed {
                var inner: Outer<A>.Inner<Int>?
                var flat: Outer<A>.Flat?
                typealias Key = Int // Keyed
                typealias Value = Outer<[A]>.Inner<A?> // Keyed
            }
            """),
            ("Generics.Three", """
            struct Three<A, B, C> {
                var first: A
                var second: B
                var third: C
            }

            extension Three: Marked where A: Marked, B == Int, C: Sequence, C.Element: Pinned {}
            """),
            ("Generics.Unique", """
            struct Unique<A>: ~Copyable where A: ~Copyable {
                var value: A
            }
            // Copyable under conditions
            """),
            ("Generics.Screen", "class Screen: @MainActor Marked, Pinned {}"),
            ("Swift.Int", """
            extension Int: Identifiable {
                typealias ID = Int // Identifiable
            }
            """),
            ("__C.NSString", "extension NSString: Generics.Marked {}")
        ])
    }

    func testProtocols() throws {
        try check("generics", [
            ("Generics.Refined", "protocol Refined: Marked, Pinned {}"),
            ("Generics.ClassBound", "protocol ClassBound: AnyObject {}"),
            ("Generics.Borrowed", """
            protocol Borrowed: ~Copyable {
                // [0] method, instance
            }
            """),
            ("Generics.Container", """
            protocol Container: Indexed {
                associatedtype Element: Hashable
                // [3] getter, instance
                // [4] getter, instance
                // [5] setter, instance
                // [6] modify coroutine, instance
                // [7] getter
                // [8] method
                // [9] init
                // [10] method, instance
                // [11] method, instance, async
                // [12] method, instance, async
                // [13] method, instance
                // [14] getter, instance
            }
            """)
        ])
        try check("defaults", [
            ("Defaults.Producer", """
            protocol Producer: Root {
                associatedtype Item = Int
                associatedtype Key: Hashable = String
                associatedtype Bag: Collection = [Self.Item]
                associatedtype Pair = (Self.Key, Self.Item?)
                // [7] method, instance, with a default
                // [8] getter, instance, with a default
                // [9] init, with a default
                // [10] getter, with a default
            }
            """)
        ])
    }

    func testOneLineForSeveralProtocolsAndPartsWithoutNames() throws {
        var document = SwiftInterfaceFixtures.document()
        var type = SwiftInterfaceFixtures.type("Main.Store", at: 0x100)
        type.generic = .init(parameters: [.init(name: nil, kind: "type", key: true)], requirements: [],
                             conditionalProtocols: [])
        document.types = [type]
        var unnamed = SwiftInterfaceFixtures.conformance(at: 0x10, type: "Main.Store", typeAddress: 0x100,
                                                         protocolName: "")
        unnamed.protocol.name = nil
        unnamed.protocol.declined = "unmappedAddress"
        document.conformances = [unnamed] + ["Main.Q", "Main.P"].enumerated().map { number, name in
            SwiftInterfaceFixtures.conformance(at: 0x20 + UInt64(number), type: "Main.Store", typeAddress: 0x100,
                                               protocolName: name)
        }
        document.associatedTypes = ["Main.Q", "Main.P"].enumerated().map { number, name in
            .init(address: 0x40 + UInt64(number), conforming: .init(text: "Main.Store"), protocolType: .init(text: name),
                  types: [.init(name: "Item", type: .init(text: "Swift.Int"), declined: nil)])
        }
        let interface = SwiftInterface(document)
        XCTAssertEqual(try declaration("Main.Store", interface), """
        struct Store<_>: P, Q {
            // conforms to a protocol that was not read: points outside the image
            typealias Item = Int // P, Q
        }
        """)
    }

    /// A superclass, two constraints on one member and a constraint that no member holds.
    func testProtocolBasesMembersAndWhereClause() throws {
        func requirement(_ kind: String, _ subject: String, _ written: String, protocolName: String? = nil,
                         type: String? = nil) -> SwiftMetadataRequirement {
            var requirement = SwiftMetadataRequirement()
            requirement.kind = kind
            requirement.subject = .init(text: subject)
            requirement.type = type.map { .init(text: $0) }
            if let protocolName {
                var reference = SwiftMetadataReference()
                reference.name = protocolName
                requirement.protocol = reference
            }
            requirement.text = written
            return requirement
        }
        var item = SwiftMetadataProtocol(address: 0x100, name: "Main.Store", flags: 0)
        item.module = "Main"
        item.associatedTypes = ["Item"]
        item.requirementSignature = [
            requirement("superclass", "A", "A: Main.Base", type: "Main.Base"),
            requirement("conformance", "A.Main.Store.Item", "A.Main.Store.Item: Main.P", protocolName: "Main.P"),
            requirement("conformance", "A.Main.Store.Item", "A.Main.Store.Item: Main.Q", protocolName: "Main.Q"),
            requirement("sameType", "A.Main.Store.Item.Main.P.Key", "A.Main.Store.Item.Main.P.Key == A",
                        type: "A")
        ]
        var document = SwiftInterfaceFixtures.document()
        document.protocols = [item]
        XCTAssertEqual(try declaration("Main.Store", SwiftInterface(document)), """
        protocol Store: Base where Self.Item.Key == Self {
            associatedtype Item: P & Q
        }
        """)
    }

    func testWhatIsMissingSaysSo() throws {
        try check("generics", [
            ("Generics.Copying", """
            struct Copying<A> {
                // requirement on A not read: an Objective-C protocol that cannot be read
                var value: A
            }
            """)
        ])
        try check("corners", [
            // The comment is about the type, so it does not stand against the extension in front of it.
            ("Corners.Both", """
            struct Both<A, B>: ~Copyable where A: ~Copyable, B: ~Copyable {
                var first: A
                var second: B
            }

            extension Both: Equatable where A: Equatable, B: Equatable {}

            // Copyable under conditions
            """)
        ])
        try check("imports", [
            ("Imports.Mixed", """
            protocol Mixed: AnyObject {
                // requirement on Self.Delegate not read: an Objective-C protocol that cannot be read
                associatedtype Delegate
                // [1] getter, instance
            }
            """)
        ])
        try check("older", [
            ("Older.Throwing", """
            struct Throwing {
                var typed: _ // type not read: found by a function at run time, which AIRS does not run
                var asynchronous: _ // type not read: found by a function at run time, which AIRS does not run
            }
            """)
        ])
        try check("names-off", [
            ("Kinds.Chain", """
            enum Chain {
                indirect case _(head: Int, tail: Chain) // name not recorded
                case _ // name not recorded
            }
            """)
        ])
        try check("reflection-off", [
            ("Kinds.Chain", """
            enum Chain {
                // 1 case with a payload and 1 without; names are not recorded
            }
            """),
            ("Kinds.Plain", """
            struct Plain {
                // fields are not recorded
            }
            """)
        ])
    }

    func testFullNamesAndCutTypes() throws {
        let views = try SwiftInterfaceFixtures.interface("views")
        XCTAssertEqual(try declaration("Views.Panel", views, .full), """
        struct Views.Panel<A>: SwiftUI.View where A: SwiftUI.View {
            let heading: Swift.String
            var content: () -> A
            typealias Body = SwiftUI.VStack<SwiftUI.TupleContent<Pack{SwiftUI.Text, A}>> // SwiftUI.View
        }
        """)
        XCTAssertEqual(try declaration("Views.Panel", views, longest: 14), """
        struct Panel<A>: SwiftUI.View where A: SwiftUI.View {
            let heading: String
            var content: () -> A
            typealias Body = SwiftUI.VStack … // SwiftUI.View; 59 characters
        }
        """)
    }

    /// A requirement that gives a type is cut like a type; the protocol of `S: P` is a name and never is.
    func testCutRequirements() throws {
        let generics = try SwiftInterfaceFixtures.interface("generics")
        XCTAssertEqual(try declaration("(extension in Generics):Generics.Outer.Counted", generics, longest: 4), """
        struct Outer.Counted where A == … { // 8 characters
            var number: Int
        }
        """)
        XCTAssertEqual(try declaration("Generics.BoundByProtocol", generics, longest: 4), """
        struct BoundByProtocol<A> where A: ClassBound {
            var value: A
        }
        """)
    }

    func testRunsNameTheirRoles() throws {
        let kinds = try SwiftInterfaceFixtures.interface("generics")
        let entry = try XCTUnwrap(kinds.entry(named: "Generics.FixedBuffer"))
        let lines = kinds.declaration(of: entry, names: .short, longestType: nil).lines
        XCTAssertEqual(lines[0].map(\.text),
                       ["struct", " ", "FixedBuffer", "<", "let", " ", "A", ": ", "Int", ", ", "B", ">", " {"])
        XCTAssertEqual(lines[0].map(\.role), [.keyword, .plain, .name, .plain, .keyword, .plain, .parameter, .plain,
                                              .type, .plain, .parameter, .plain, .plain])
    }

    func testShortNamesKeepWhatWouldMeanSomethingElse() throws {
        var document = SwiftInterfaceFixtures.document()
        document.types = [
            SwiftInterfaceFixtures.type("Main.Result", at: 0x100),
            SwiftInterfaceFixtures.type("Main.User", at: 0x200, fields: [
                ("own", "Main.Result"),
                ("standard", "Swift.Result<Swift.Int, Main.Problem>"),
                ("member", "A.Swift.Sequence.Element"),
                ("extended", "(extension in Main):Swift.Array<Swift.Int>.Inner"),
                ("other", "(extension in Far):Swift.Int.Units"),
                ("quoted", "Main.`Swift.Int`")
            ])
        ]
        // The protocol of `member` is one the document names, so its path is known.
        document.conformances = [SwiftInterfaceFixtures.conformance(at: 0x10, type: "Main.Result", typeAddress: 0x100,
                                                                    protocolName: "Swift.Sequence")]
        let interface = SwiftInterface(document)
        XCTAssertEqual(try declaration("Main.User", interface), """
        struct User {
            var own: Result
            var standard: Swift.Result<Int, Problem>
            var member: A.Element
            var extended: Array<Int>.Inner
            var other: (extension in Far):Int.Units
            var quoted: `Swift.Int`
        }
        """)
        // A short text has no module left to leave out.
        let scope = SwiftNameStyle.Scope(choice: .short, module: "Main")
        for text in ["Result<Int, Problem>", "A.Element", "[Key : Value]", "(label: T?) -> ()"] {
            XCTAssertEqual(SwiftNameStyle.text(text, index: interface.names, scope: scope), text)
        }
    }

    /// The path of a protocol stands between a parameter and its member. Where it ends is known only from
    /// the protocols that the document names, so a path that none of them ends stays whole.
    func testANestedProtocolIsLeftOutWholeOrNotAtAll() {
        var document = SwiftInterfaceFixtures.document()
        document.types = [SwiftInterfaceFixtures.type("Main.User", at: 0x200, fields: [
            ("nested", "A.Main.Space.Feeding.Element"),
            ("twice", "A.Main.Space.Feeding.Element.Swift.Sequence.Element"),
            ("unknown", "A.Main.Other.Eating.Element")
        ])]
        document.conformances = [
            SwiftInterfaceFixtures.conformance(at: 0x10, type: "Main.User", typeAddress: 0x200,
                                               protocolName: "Main.Space.Feeding"),
            SwiftInterfaceFixtures.conformance(at: 0x20, type: "Main.User", typeAddress: 0x200,
                                               protocolName: "Swift.Sequence")
        ]
        let text = (try? declaration("Main.User", SwiftInterface(document))) ?? ""
        XCTAssertTrue(text.contains("var nested: A.Element\n"), text)
        XCTAssertTrue(text.contains("var twice: A.Element.Element\n"), text)
        XCTAssertTrue(text.contains("var unknown: A.Main.Other.Eating.Element\n"), text)
    }

    /// The document cannot tell whether the deepest parameters are the type's own or the extended type's.
    func testATypeInAnExtensionOfAnotherImagesTypeSaysWhoseParametersTheyCanBe() throws {
        var document = SwiftInterfaceFixtures.document()
        var type = SwiftInterfaceFixtures.type("(extension in Main):Lib.Outer.Inner.Tag", at: 0x100)
        type.generic = .init(parameters: [.init(name: "A", kind: "type", key: true), .init(name: "A1", kind: "type", key: true)],
                             requirements: [], conditionalProtocols: [])
        document.types = [type]
        XCTAssertEqual(try declaration(type.name, SwiftInterface(document)), """
        struct Lib.Outer.Inner.Tag<A1> {
            // some parameters can belong to the extended type
        }
        """)
    }

    /// An export is read on its own, without the page's header.
    func testTheExportSaysWhatItDoesNotHold() throws {
        var document = SwiftInterfaceFixtures.document()
        document.sections = [.init(name: "__swift5_types", address: 0x1000, bytes: 16)]
        document.sections[0].records = 4
        document.sections[0].read = 1
        document.sections[0].declined = ["unmappedAddress": 3]
        document.types = [SwiftInterfaceFixtures.type("Main.Kept", at: 0x100)]
        var lost = SwiftMetadataConformance(address: 0x30, flags: 0)
        lost.type.declined = "unmappedAddress"
        lost.protocol.name = "Swift.Sendable"
        document.conformances = [lost]
        document.builtinLayouts = [.init(address: 0x40, type: .init(text: "Other.Thing"), size: 1, alignment: 1,
                                         stride: 1, extraInhabitants: 0, bitwiseTakable: true)]
        let text = try SwiftInterface(document).text(of: "made", names: .short)
        let head = String(text.prefix(upTo: try XCTUnwrap(text.range(of: "struct Kept")).lowerBound))
        XCTAssertTrue(head.contains("3 of 4 records of __swift5_types could not be read: 3 × points outside the image"), head)
        XCTAssertTrue(text.contains("conformance to Swift.Sendable"), text)
        let unlisted = "\n// Not listed, as a complete image holds such records too: "
            + "1 record without a declaration (1 size record).\n"
        XCTAssertTrue(text.hasSuffix("the type was not read: points outside the image\n" + unlisted), text)
        XCTAssertFalse(text.contains("Other.Thing"), "A size of another module's type is nothing missing")
        // With nothing declined and nothing unplaced, nothing is said.
        document.sections = []
        document.conformances = []
        let quiet = try SwiftInterface(document).text(of: "made", names: .short)
        XCTAssertTrue(quiet.hasSuffix("payload.\n\nstruct Kept {}\n" + unlisted), quiet)
        document.builtinLayouts = []
        let silent = try SwiftInterface(document).text(of: "made", names: .short)
        XCTAssertTrue(silent.hasSuffix("payload.\n\nstruct Kept {}\n"), silent)
        let kinds = try SwiftInterfaceFixtures.interface("kinds-no-chained").text(of: "kinds", names: .short)
        XCTAssertTrue(kinds.contains("such records too: 7 records without a declaration ("), String(kinds.suffix(300)))
    }

    /// A saved document can hold one name any number of times. What each costs must not depend on the others.
    func testManyRecordsOfOneNameAreWrittenInLinearTime() throws {
        let count = 20_000
        var document = SwiftInterfaceFixtures.document()
        for number in 0..<count {
            var outer = SwiftInterfaceFixtures.type("Main.Outer", at: UInt64(0x1000 + number))
            outer.generic = .init(parameters: [.init(name: "A", kind: "type", key: true)], requirements: [],
                                  conditionalProtocols: [])
            document.types.append(outer)
        }
        for number in 0..<count {
            document.types.append(SwiftInterfaceFixtures.type("Main.Outer.Inner", at: UInt64(0x10_0000 + number)))
        }
        var item = SwiftMetadataProtocol(address: 0x20_0000, name: "Main.P", flags: 0)
        item.module = "Main"
        item.associatedTypes = Array(repeating: "Item", count: count)
        var requirement = SwiftMetadataRequirement()
        requirement.kind = "conformance"
        requirement.subject = .init(text: "A.Item")
        requirement.protocol = .init()
        requirement.protocol?.name = "Main.Q"
        requirement.text = "A.Item: Main.Q"
        item.requirementSignature = Array(repeating: requirement, count: count)
        document.protocols = [item]
        var text = ""
        // About a second here; each of the three searches took minutes when it began anew for every record.
        XCTAssertLessThan(try processorSeconds { text = try SwiftInterface(document).text(of: "many", names: .short) }, 20)
        XCTAssertEqual(text.components(separatedBy: "struct Outer.Inner").count - 1, count)
        XCTAssertEqual(text.components(separatedBy: "associatedtype Item").count - 1, count)
        XCTAssertEqual(text.components(separatedBy: "& Q").count - 1, count - 1)
    }

    /// Each extension repeats the name of its type.
    func testALongNameWithManyExtensionsIsNotWrittenWithoutEnd() throws {
        var document = SwiftInterfaceFixtures.document()
        document.types = [SwiftInterfaceFixtures.type("Main." + String(repeating: "x", count: 1 << 20), at: 0x100)]
        for number in 0..<100 {
            var conformance = SwiftMetadataConformance(address: UInt64(0x1000 + number), flags: 0)
            conformance.type.address = 0x100
            conformance.protocol.name = "Main.P"
            conformance.traits = ["retroactive"]
            document.conformances.append(conformance)
        }
        let interface = SwiftInterface(document)
        let text = interface.declaration(of: try XCTUnwrap(interface.entries.first), names: .short, longestType: nil).text
        XCTAssertLessThan(text.utf8.count, 20 << 20)
        XCTAssertTrue(text.hasSuffix("\n// 85 more extensions: this declaration is too long"), String(text.suffix(80)))
    }

    func testANameCannotBreakALine() throws {
        var document = SwiftInterfaceFixtures.document()
        document.types = [SwiftInterfaceFixtures.type("Main.Bad\nName", at: 0x100, fields: [("a\u{202E}b", "Swift.Int")])]
        let interface = SwiftInterface(document)
        let entry = try XCTUnwrap(interface.entries.first)
        XCTAssertEqual(interface.declaration(of: entry, names: .short, longestType: nil).text, """
        struct Bad\\u{a}Name {
            var a\\u{202e}b: Int
        }
        """)
    }

    func testALongRunOfMarksIsEscapedAndOrdinaryTextIsNot() throws {
        // Both encodings of an accent, Korean in syllables and in letters, Devanagari, a family and two flags.
        for text in ["Caf\u{E9}", "Cafe\u{301}", "\u{D55C}\u{AD6D}\u{C5B4}", "\u{1112}\u{1161}\u{11AB}",
                     "\u{939}\u{93F}\u{928}\u{94D}\u{926}\u{940}", "\u{915}\u{94D}\u{937}\u{93F}",
                     "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}\u{200D}\u{1F466}", "\u{1F1E8}\u{1F1ED}",
                     "\u{1F3F4}\u{E0067}\u{E0062}\u{E0073}\u{E0063}\u{E0074}\u{E007F}",
                     "a" + String(repeating: "\u{301}", count: 16)] {
            XCTAssertEqual(Array(SwiftDeclaration.visible(text).utf8), Array(text.utf8), text)
        }
        // A mark, an enclosing mark, a spacing mark, a variation selector and a joiner.
        for mark in ["\u{301}", "\u{20DD}", "\u{93F}", "\u{FE0F}", "\u{200D}"] {
            let value = try XCTUnwrap(mark.unicodeScalars.first).value
            let escape = "\\u{" + String(value, radix: 16) + "}"
            let kept = "a" + String(repeating: mark, count: 16)
            let shown = kept + escape + escape + "b" + mark
            let written = SwiftDeclaration.visible("a" + String(repeating: mark, count: 18) + "b" + mark)
            XCTAssertEqual(Array(written.utf8), Array(shown.utf8), escape)
            XCTAssertEqual(Array(SwiftDeclaration.visible(written).utf8), Array(shown.utf8), escape)
        }
    }

    func testTheWholeImage() throws {
        for name in SwiftInterfaceFixtures.names {
            let interface = try SwiftInterfaceFixtures.interface(name)
            for choice in SwiftNameStyle.Choice.allCases {
                let text = try interface.text(of: name, names: choice)
                XCTAssertTrue(text.hasPrefix("// \(name)\n// arm64"), name)
                XCTAssertFalse(text.contains(" …"), name)
                for entry in interface.entries {
                    XCTAssertTrue(text.contains(interface.declaration(of: entry, names: choice, longestType: nil).text),
                                  "\(name) \(entry.name)")
                }
                XCTAssertEqual(text.contains("// MARK: - "), Set(interface.entries.map(\.module)).count > 1, name)
            }
        }
    }

    /// Every reason that the contract writes has words. A word in backticks that is new to this test is
    /// either a reason, which `SwiftMetadataReason` then needs, or belongs in the list of other words.
    func testEveryReasonOfTheContractHasWords() throws {
        var folder = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { folder.deleteLastPathComponent() }
        let contract = try String(contentsOf: folder.appendingPathComponent("docs/swift/SWIFT_RUNTIME_METADATA_CONTRACT.md"),
                                  encoding: .utf8)
        let other = Set("""
        absent accessor actor address anonymous architecture arm64 arm64e artificial associatedConformance
        associatedType associatedTypes async baseProtocol bitwiseTakable bundle bytes calleeAllocated chained class
        classConstrained classProtocol conditionalProtocols conditions conformance conformanceOfProtocol conforming
        constraints contexts contextsDeclined declined declinedAt declinedAtDeclined default defaultActor
        defaultOverrideTable defaultType direct discriminator discriminatorReason dylib emptyCases encoding enum error
        execute extends extension fieldMetadata fieldOffsetVector fields fileprivate fileType flags
        foreignInitialization form formats generic genericWitnessTable getter globalActor globalActorIsolation
        imageBase importCount importInfo importsFormat index indirect init inout instance isolated key kind layout
        layoutString mangled mangledName method minimumOS model modifyCoroutine module multiPayloadEnum mutable name
        negativeImmediateMembers next nominal noncopyable none nonescapable objcClass objcProtocol opaqueType
        overrideTable pack parameters parametersReason parent parentSymbol payloadCases payloadSizeOffset platform
        pointerModel private protocol protocolExtension protocols read readCoroutine records references requirements
        requirementSignature resilient resilientSuperclass resilientWitnesses retroactive retroactiveContext sameShape
        sameType schemaVersion scopeParameters sdk section sections sending setter sha256 singletonInitialization
        singletonMetadataPointer special strip struct subject superclass swiftABI swiftLanguage symbol
        synthesizedNonunique text throws total trailing traits type typeReferences types unattachedFields
        uninterpretedSections unowned uuid value vtable weak where witnesses witnessTable xSg part:reason
        """.split(whereSeparator: \.isWhitespace).map(String.init))
        let pattern = try NSRegularExpression(
            pattern: "`(?:\"declined\":\")?([a-z][A-Za-z0-9]{2,}(?::(?:<[a-z]+>|[a-z][A-Za-z]*))?)\"?`")
        let found = Set(pattern.matches(in: contract, range: NSRange(contract.startIndex..., in: contract)).compactMap {
            Range($0.range(at: 1), in: contract).map { String(contract[$0]) }
        })
        let codes = found.subtracting(other)
        XCTAssertGreaterThan(codes.count, 70)
        for code in codes.sorted() {
            let written = code.replacingOccurrences(of: "<reason>", with: "unmappedAddress")
                .replacingOccurrences(of: "<n>", with: "7").replacingOccurrences(of: "<op>", with: "BW")
            XCTAssertNotEqual(SwiftMetadataReason.words(written), written, code)
        }
        XCTAssertEqual(SwiftMetadataReason.words("unsupportedOperator:BW"), "written in a form AIRS does not know (BW)")
        XCTAssertEqual(SwiftMetadataReason.words("generic:unmappedAddress"), "points outside the image")
        XCTAssertEqual(SwiftMetadataReason.words("nullReference"), "empty in the image")
        XCTAssertEqual(SwiftMetadataReason.words("somethingNew"), "somethingNew")
        XCTAssertEqual(SwiftMetadataReason.words("somethingNew:4"), "somethingNew:4")
    }
}
