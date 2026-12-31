import Foundation
import XCTest
@testable import AIRSCore

/// The owned images of the repository, read as an interface.
/// The processor time of this thread for `work`, which other work on the machine hardly changes.
func processorSeconds(_ work: () throws -> Void) rethrows -> Double {
    let start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
    try work()
    return Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
}

enum SwiftInterfaceFixtures {
    static let names = ["client", "corners", "defaults", "functions", "generics", "imports", "kinds-arm64e",
                        "kinds-no-chained", "kinds-o", "kinds-onone", "legacy", "library", "names-off", "older",
                        "plain-c", "reflection-off", "views"]

    static func interface(_ name: String) throws -> SwiftInterface {
        var folder = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { folder.deleteLastPathComponent() }
        folder.appendPathComponent("fixtures/swift-runtime-metadata")
        if let path = ProcessInfo.processInfo.environment["AIRS_SWIFT_METADATA_FIXTURES"] {
            folder = URL(fileURLWithPath: path)
        }
        let bytes = Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
        return SwiftInterface(try SwiftMetadataReader().read(bytes))
    }

    /// A document built by hand, for what no owned image holds.
    static func document() -> SwiftMetadataDocument {
        SwiftMetadataDocument(image: .init(
            architecture: "arm64", fileType: "dylib", bytes: 0, sha256: "00", uuid: nil, imageBase: 0,
            platform: nil, minimumOS: nil, sdk: nil, swiftABI: nil, swiftLanguage: nil,
            pointers: .init(encoding: "none", formats: [], importsFormat: nil, importCount: nil)))
    }

    static func type(_ name: String, at address: UInt64, fields: [(String, String)] = []) -> SwiftMetadataType {
        var type = SwiftMetadataType(address: address, kind: "struct", name: name, section: "__swift5_types", flags: 0)
        type.module = "Main"
        type.fieldMetadata = "read"
        type.fields = fields.map { name, text in
            var field = SwiftMetadataField()
            field.name = name
            field.type = .init(text: text)
            field.mutable = true
            return field
        }
        return type
    }

    static func conformance(at address: UInt64, type name: String?, typeAddress: UInt64? = nil,
                            protocolName: String) -> SwiftMetadataConformance {
        var conformance = SwiftMetadataConformance(address: address, flags: 0)
        conformance.type.name = name
        conformance.type.address = typeAddress
        conformance.protocol.name = protocolName
        return conformance
    }
}

final class SwiftInterfaceTests: XCTestCase {
    private func entry(_ name: String, _ interface: SwiftInterface) throws -> SwiftInterfaceEntry {
        try XCTUnwrap(interface.entry(named: name), name)
    }

    func testEveryRecordIsInOneEntryOrUnplaced() throws {
        for name in SwiftInterfaceFixtures.names {
            let interface = try SwiftInterfaceFixtures.interface(name)
            let document = interface.document
            func placed(_ record: SwiftInterfaceUnplaced.Record) -> [UInt64] {
                interface.unplaced.filter { $0.record == record }.map(\.address)
            }
            XCTAssertEqual((interface.entries.flatMap { $0.conformances.map(\.address) } + placed(.conformance)).sorted(),
                           document.conformances.map(\.address).sorted(), name)
            XCTAssertEqual((interface.entries.flatMap { $0.associatedTypes.map(\.address) } + placed(.associatedTypes)).sorted(),
                           document.associatedTypes.map(\.address).sorted(), name)
            XCTAssertEqual((interface.entries.compactMap { $0.layout?.address } + placed(.builtinLayout)).sorted(),
                           document.builtinLayouts.map(\.address).sorted(), name)
            XCTAssertEqual(placed(.unattachedFields), document.unattachedFields.map(\.address), name)
            XCTAssertEqual(interface.entries.compactMap(\.type).count, document.types.count, name)
            XCTAssertEqual(interface.entries.compactMap(\.protocol).count, document.protocols.count, name)
            XCTAssertEqual(Set(interface.entries.map(\.id)).count, interface.entries.count, name)
            XCTAssertEqual(interface.entries.map(\.id), SwiftInterface(document).entries.map(\.id), name)
            XCTAssertEqual(interface.modules.reduce(0) { $0 + $1.count }, interface.entries.count { $0.module != nil }, name)
        }
    }

    func testEntriesAndTheirOrder() throws {
        let interface = try SwiftInterfaceFixtures.interface("generics")
        XCTAssertEqual(interface.modules.map(\.name), ["Generics", "__C", "Swift"])
        let order = interface.entries.map { "\($0.module ?? "")\u{0}\($0.name)" }
        XCTAssertEqual(order, order.sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) })

        // The conformance names `Swift.Int` by symbol and the associated type record only by name.
        let int = try entry("Swift.Int", interface)
        XCTAssertEqual(int.kind, .extended)
        XCTAssertNil(int.address)
        XCTAssertEqual(int.module, "Swift")
        XCTAssertEqual(int.conformances.count, 1)
        XCTAssertEqual(int.associatedTypes.count, 1)

        // The address of an Objective-C class is that of its name.
        let string = try entry("__C.NSString", interface)
        XCTAssertEqual(string.kind, .extended)
        XCTAssertNil(string.address)

        let point = try entry("__C.CGPoint", interface)
        XCTAssertEqual(point.kind, .structure)
        XCTAssertEqual(point.layout?.size, 16)
        XCTAssertEqual(point.conformances.count, 1)

        XCTAssertNil(interface.entry(named: "Generics.Nothing"))
    }

    func testKindsViewsAndBodies() throws {
        let kinds = try SwiftInterfaceFixtures.interface("kinds-onone")
        XCTAssertEqual(try entry("Kinds.Ledger", kinds).kind, .actor)
        XCTAssertEqual(try entry("Kinds.Root", kinds).kind, .class)
        XCTAssertEqual(try entry("Kinds.Tree", kinds).kind, .enumeration)
        XCTAssertEqual(try entry("Kinds.Shape", kinds).kind, .protocol)
        XCTAssertTrue(try entry("Kinds.Hidden", kinds).isPrivate)

        let views = try SwiftInterfaceFixtures.interface("views")
        let panel = try entry("Views.Panel", views)
        XCTAssertTrue(panel.isView)
        XCTAssertEqual(panel.bodies.map(\.protocolName), ["SwiftUI.View"])
        XCTAssertEqual(panel.bodies.first?.type.text, "SwiftUI.VStack<SwiftUI.TupleContent<Pack{SwiftUI.Text, A}>>")
        let gallery = try entry("Views.Gallery", views)
        XCTAssertFalse(gallery.isView)
        XCTAssertEqual(gallery.bodies.map(\.protocolName), ["SwiftUI.App"])
        XCTAssertEqual(views.entries.count { $0.isView }, 7)
    }

    func testSearch() throws {
        let kinds = try SwiftInterfaceFixtures.interface("kinds-onone")
        let cafeteria = try entry("Kinds.Caféteria", kinds)
        XCTAssertTrue(cafeteria.matches(""))
        XCTAssertTrue(cafeteria.matches("cafeteria"))
        XCTAssertTrue(cafeteria.matches("NAIVEVALUE"))
        XCTAssertFalse(cafeteria.matches("height"))
        XCTAssertTrue(try entry("Kinds.Tree", kinds).matches("leaf"))
        XCTAssertTrue(try entry("Kinds.Source", kinds).matches("element"))
        XCTAssertTrue(try entry("Kinds.Background", kinds).matches("actortype"))
    }

    func testGaps() throws {
        let older = try SwiftInterfaceFixtures.interface("older")
        XCTAssertEqual(try entry("Older.Throwing", older).gaps, [
            .init(place: "type of field typed", code: "accessorReference"),
            .init(place: "type of field asynchronous", code: "accessorReference")
        ])
        let imports = try SwiftInterfaceFixtures.interface("imports")
        XCTAssertEqual(try entry("Imports.Generic", imports).gaps,
                       [.init(place: "generic requirement 1", code: "objcProtocolReference")])
        XCTAssertEqual(try entry("Imports.Values", imports).gaps, [])
    }

    /// A saved document can be made by anyone, so nothing about its records may cost their square.
    func testRepeatedAddressesGetTheirIdsAtOnce() throws {
        var document = SwiftInterfaceFixtures.document()
        document.types = Array(repeating: SwiftInterfaceFixtures.type("Main.Same", at: 0x1), count: 20_000)
        var made: SwiftInterface?
        XCTAssertLessThan(processorSeconds { made = SwiftInterface(document) }, 5)
        let interface = try XCTUnwrap(made)
        XCTAssertEqual(Set(interface.entries.map(\.id)).count, 20_000)
        XCTAssertEqual(interface.entries.prefix(3).map(\.id), ["type 0x1", "type 0x1 2", "type 0x1 3"])
    }

    /// Names are the image's, of any length and shape. Each of these repeats what a scan looks for the end of.
    func testAHostileNameIsScannedInLinearTime() throws {
        let size = 1 << 18
        for piece in ["(extension in ", "@isolated", "@convention", "(extension in M):X?.?.?.", "?.",
                      " (extension in Main):", "A.Main.x."] {
            let repeated = String(repeating: piece, count: size / piece.utf8.count)
            let name = "Main." + (piece == "?." ? "(extension in M):X" : "") + repeated
            var document = SwiftInterfaceFixtures.document()
            document.types = [SwiftInterfaceFixtures.type(name, at: 0x100, fields: [("value", name)])]
            let elapsed = try processorSeconds {
                let interface = SwiftInterface(document)
                let entry = try XCTUnwrap(interface.entries.first)
                for choice in SwiftNameStyle.Choice.allCases {
                    XCTAssertFalse(interface.declaration(of: entry, names: choice, longestType: 400).text.isEmpty)
                }
                XCTAssertFalse(try interface.text(of: "hostile", names: .short).isEmpty)
            }
            // About a second here. A scan that is not linear takes more than an hour.
            XCTAssertLessThan(elapsed, 20, piece)
        }
    }

    /// The page cancels a join that is under way; other callers give no check and cannot be refused.
    func testTheJoinEndsWhenItsCallerSaysSo() {
        var document = SwiftInterfaceFixtures.document()
        document.types = (1...1_000).map { SwiftInterfaceFixtures.type("Main.T\($0)", at: UInt64($0)) }
        var calls = 0
        XCTAssertThrowsError(try SwiftInterface(document, check: {
            calls += 1
            if calls == 10 { throw CancellationError() }
        })) { XCTAssertTrue($0 is CancellationError) }
        XCTAssertEqual(calls, 10)
    }

    /// The page adds the gaps up, so two declined records never share one.
    func testEveryDeclinedRecordHasAGapOfItsOwn() throws {
        let interface = try SwiftInterfaceFixtures.interface("kinds-no-chained")
        XCTAssertEqual(interface.entries.reduce(0) { $0 + $1.gaps.count }, 34)
    }

    func testANameDoesNotChooseBetweenTwoTypes() {
        var document = SwiftInterfaceFixtures.document()
        document.types = [SwiftInterfaceFixtures.type("Main.Twin", at: 0x100),
                          SwiftInterfaceFixtures.type("Main.Twin", at: 0x200)]
        var declined = SwiftMetadataConformance(address: 0x30, flags: 0)
        declined.type.declined = "unmappedAddress"
        document.conformances = [
            SwiftInterfaceFixtures.conformance(at: 0x10, type: "Main.Twin", typeAddress: 0x200, protocolName: "Main.P"),
            SwiftInterfaceFixtures.conformance(at: 0x20, type: "Main.Twin", protocolName: "Main.P"),
            declined
        ]
        document.builtinLayouts = [.init(address: 0x40, type: .init(text: "Main.Twin"), size: 1, alignment: 1,
                                         stride: 1, extraInhabitants: 0, bitwiseTakable: true),
                                   .init(address: 0x50, type: .init(text: "Other.Thing"), size: 1, alignment: 1,
                                         stride: 1, extraInhabitants: 0, bitwiseTakable: true)]
        let interface = SwiftInterface(document)
        XCTAssertEqual(interface.entries.map { $0.conformances.map(\.address) }, [[], [0x10]])
        XCTAssertNil(interface.entry(named: "Main.Twin"))
        XCTAssertEqual(interface.unplaced.map(\.reason), [
            "more than one type has the name Main.Twin",
            "the type was not read: points outside the image",
            "size of a type whose name more than one entry has",
            "size of a type of another module"
        ])
    }
}
