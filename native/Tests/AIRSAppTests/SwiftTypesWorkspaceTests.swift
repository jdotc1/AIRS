import AppKit
import SwiftUI
import LumenUI
import XCTest
@testable import AIRSCore
import AIRSEntitlements
@testable import AIRSApp

/// Holds a read until the test lets it go.
private actor ReadHold {
    private var waiting: [CheckedContinuation<Void, Never>] = []
    private var open = false
    func wait() async {
        if open { return }
        await withCheckedContinuation { waiting.append($0) }
    }
    func release() {
        open = true
        waiting.forEach { $0.resume() }
        waiting = []
    }
}

final class SwiftTypesWorkspaceTests: XCTestCase {
    private let images = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("fixtures/swift-runtime-metadata/images", isDirectory: true)

    private func image(_ name: String) -> URL { images.appendingPathComponent(name + ".macho") }

    private func scratch() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("swift-types-\(UUID())", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    /// A session whose opening of one file is held and which otherwise reads as the app does.
    @MainActor
    private func session(holding name: String, with hold: ReadHold) -> SwiftSession {
        var reader = SwiftSessionReader.live
        reader.load = { url, architecture in
            if url.lastPathComponent == name { await hold.wait() }
            return try await SwiftSessionReader.live.load(url, architecture)
        }
        return SwiftSession(reader: reader)
    }

    @MainActor
    private func opened(_ name: String) async -> SwiftTypesWorkspace {
        let workspace = SwiftTypesWorkspace()
        workspace.open(image(name))
        await workspace.waitUntilSettled()
        return workspace
    }

    @MainActor
    private func row(_ name: String, in workspace: SwiftTypesWorkspace) throws -> SwiftTypesRow {
        try XCTUnwrap(workspace.visibleRows.first { $0.name == name }, name)
    }

    @MainActor
    private func environment(_ root: URL) -> (AuditWorkspace, EntitlementsWorkspace) {
        (AuditWorkspace(recents: SettingsReviewRecents(), supportRoot: root, preferences: .standard),
         EntitlementsWorkspace(library: EntitlementReportLibrary(root: root.appendingPathComponent("reports")),
            batchHistory: EntitlementBatchHistory(root: root.appendingPathComponent("history")),
            recovery: EntitlementBatchRecovery(root: root.appendingPathComponent("recovery")),
            inspectionLibrary: InspectionLibrary(root: root.appendingPathComponent("inspection"))))
    }

    @MainActor
    func testReadFiltersByNameAndFieldCountsKindsAndKeepsTheSelection() async throws {
        let workspace = await opened("views")
        XCTAssertNil(workspace.errorMessage)
        let content = try XCTUnwrap(workspace.content)
        XCTAssertFalse(workspace.isSaved)
        XCTAssertEqual(workspace.architecture, "arm64")
        XCTAssertEqual(workspace.fileName, "views.macho")
        XCTAssertTrue(workspace.status.hasPrefix("\(content.interface.document.types.count) types, "), workspace.status)
        XCTAssertEqual(workspace.selection, workspace.visibleRows.first?.id)

        let entries = content.interface.entries
        XCTAssertEqual(content.counts[.all], entries.count)
        XCTAssertEqual(content.counts[.views, default: 0], entries.filter(\.isView).count)
        XCTAssertGreaterThan(content.counts[.views, default: 0], 3)
        let byShape: [SwiftTypesKind] = [.structures, .enumerations, .classes, .actors, .protocols, .extended]
        XCTAssertEqual(byShape.reduce(0) { $0 + content.counts[$1, default: 0] }, entries.count)

        let sidebar = try row("Sidebar", in: workspace)
        workspace.selection = sidebar.id
        await workspace.waitUntilSettled()
        let detail = try XCTUnwrap(workspace.detail)
        XCTAssertTrue(detail.declaration.text.hasPrefix("struct Sidebar: SwiftUI.View {"), detail.declaration.text)
        XCTAssertEqual(detail.title, "Sidebar")
        XCTAssertEqual(detail.bodies.map(\.title), ["View structure"])

        workspace.names = .full
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.detail?.title, "Views.Sidebar")

        workspace.filter = "side"
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.visibleRows.map(\.name), ["Sidebar"])
        XCTAssertEqual(workspace.selection, sidebar.id)

        // A field name finds its type; a selection the list no longer shows moves to the first row.
        workspace.filter = "showsEditor"
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.visibleRows.map(\.name), ["Detail"])
        XCTAssertEqual(workspace.detail?.fullName, "Views.Detail")
        let nodes = try XCTUnwrap(workspace.detail?.bodies.first).nodes
        XCTAssertEqual(nodes.first?.title, "Views.Panel")
        XCTAssertEqual(nodes.map(\.depth), [0, 1, 1, 2, 3, 2, 3, 1])
        let linked = nodes.compactMap(\.link).compactMap { content.entry($0)?.name }
        XCTAssertEqual(linked, ["Views.Panel", "Views.Editor"])
        let link = try XCTUnwrap(nodes.compactMap(\.link).last)

        workspace.filter = "nothing of this name"
        await workspace.waitUntilSettled()
        XCTAssertTrue(workspace.visibleRows.isEmpty)
        XCTAssertEqual(workspace.detail?.fullName, "Views.Detail")

        workspace.filter = ""
        workspace.kind = .views
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.visibleRows.count, content.counts[.views])

        // A link lifts the filter that would hide its target.
        workspace.kind = .protocols
        await workspace.waitUntilSettled()
        let reveals = workspace.reveals
        workspace.select(linked: link)
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.kind, .all)
        XCTAssertEqual(workspace.detail?.fullName, "Views.Editor")
        XCTAssertEqual(workspace.reveals, reveals + 1)

        workspace.names = .short
        workspace.selection = try row("Detail", in: workspace).id
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.detail?.bodies.first?.nodes.first?.title, "Panel")
        XCTAssertEqual(workspace.reveals, reveals + 1, "A row that was clicked is on screen")
    }

    @MainActor
    func testRowsSayWhatTheRecordsHold() async throws {
        func about(_ image: String) async throws -> [String: String] {
            let workspace = await opened(image)
            return Dictionary(workspace.visibleRows.map { ($0.fullName, $0.about) }, uniquingKeysWith: { first, _ in first })
        }
        let views = try await about("views")
        XCTAssertEqual(views["Views.Sidebar"], "View · 2 fields")
        for (image, name) in [("kinds-onone", "Kinds"), ("reflection-off", "Kinds")] {
            let rows = try await about(image)
            XCTAssertFalse(rows.values.contains { $0.isEmpty }, image)
            XCTAssertEqual(rows.keys.contains { $0.hasPrefix(name + ".") }, true)
        }
        let unrecorded = try await about("reflection-off")
        XCTAssertTrue(unrecorded.values.contains("fields not recorded"))
        XCTAssertFalse(unrecorded.values.contains { $0.hasSuffix("no fields") }, "An image without field records does not say that there are none")
    }

    @MainActor
    func testTwoARM64SlicesOfferAChoiceAndArm64IsReadFirst() async throws {
        let plain = image("views"), other = image("kinds-arm64e")
        var reader = SwiftSessionReader.live
        reader.architectures = { _ in ["x86_64", "arm64e", "arm64"] }
        reader.load = { _, architecture in
            try await SwiftSessionReader.live.load(architecture == "arm64e" ? other : plain, nil)
        }
        let workspace = SwiftTypesWorkspace(session: SwiftSession(reader: reader))
        workspace.open(plain)
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.choices, ["arm64", "arm64e"])
        XCTAssertEqual(workspace.architecture, "arm64")
        workspace.choose(architecture: "arm64e")
        XCTAssertTrue(workspace.isBusy)
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.architecture, "arm64e")
        XCTAssertNotNil(workspace.detail)
    }

    func testRowsLeaveOutTheModuleAndItsOwnExtensionMark() {
        for (full, module, written) in [("Views.Row", "Views", "Row"), ("Swift.Int", "Swift", "Int"),
            ("(extension in Generics):Generics.Outer.Counted", "Generics", "Outer.Counted"),
            ("(extension in Generics):Swift.Int.Units", "Generics", "Int.Units"),
            ("(extension in Other):Swift.Int.Units", "Generics", "(extension in Other):Swift.Int.Units")] {
            XCTAssertEqual(SwiftTypesName.inModule(full, module), written, full)
        }
        XCTAssertEqual(SwiftTypesName("Box<Swift.Int>.(Item in $1a).Inner").outer, "Box<Swift.Int>.(Item in $1a)")
    }

    @MainActor
    func testACancelledReadIsDroppedAndARefusalKeepsTheContent() async throws {
        let hold = ReadHold()
        let workspace = SwiftTypesWorkspace(session: session(holding: "generics.macho", with: hold))
        workspace.open(image("views"))
        await workspace.waitUntilSettled()
        let before = workspace.visibleRows
        XCTAssertFalse(before.isEmpty)

        workspace.open(image("generics"))
        XCTAssertTrue(workspace.isBusy)
        XCTAssertTrue(workspace.canCancel)
        workspace.open(image("library"))  // one job at a time
        workspace.cancel()
        await hold.release()
        await workspace.waitUntilSettled()
        XCTAssertFalse(workspace.isBusy)
        XCTAssertNil(workspace.errorMessage)
        XCTAssertEqual(workspace.fileName, "views.macho")
        XCTAssertEqual(workspace.visibleRows, before)
        XCTAssertTrue(workspace.status.hasPrefix("Cancelled."), workspace.status)

        let other = try scratch().appendingPathComponent("notes.txt")
        try Data("not an image".utf8).write(to: other)
        workspace.open(other)
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.errorMessage, "The input is not a Mach-O file.")
        XCTAssertEqual(workspace.fileName, "views.macho")
        XCTAssertEqual(workspace.visibleRows, before)
    }

    @MainActor
    func testSavedEvidenceRoundTripAndOpenReportRoutesToThePage() async throws {
        let root = try scratch()
        let workspace = await opened("views")
        let json = root.appendingPathComponent(workspace.exportName(.evidence))
        let text = root.appendingPathComponent(workspace.exportName(.interface))
        XCTAssertEqual(json.lastPathComponent, "views.swift-metadata.json")
        XCTAssertEqual(text.lastPathComponent, "views.swiftinterface.txt")
        try workspace.export(.evidence, to: json)
        await workspace.waitUntilSettled()
        try workspace.export(.interface, to: text)
        await workspace.waitUntilSettled()
        let document = try XCTUnwrap(workspace.interface).document
        XCTAssertEqual(try Data(contentsOf: json), document.canonicalData())
        XCTAssertTrue(try String(contentsOf: text, encoding: .utf8).contains("struct Sidebar: SwiftUI.View {"))

        let saved = SwiftTypesWorkspace()
        saved.openSaved(json)
        await saved.waitUntilSettled()
        XCTAssertNil(saved.errorMessage)
        XCTAssertTrue(saved.isSaved)
        XCTAssertEqual(saved.architecture, "arm64")
        XCTAssertEqual(saved.interface?.document, document)
        XCTAssertEqual(saved.visibleRows, workspace.visibleRows)
        XCTAssertEqual(saved.exportName(.interface), "views.swiftinterface.txt")

        let (audit, entitlements) = environment(root)
        let navigation = AIRSNavigation()
        let fileOpen = AIRSFileOpen(hasModal: { false }, projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        let task = try XCTUnwrap(fileOpen.open([json], audit: audit, entitlements: entitlements, navigation: navigation))
        await task.value
        await navigation.swiftTypes.waitUntilSettled()
        XCTAssertNil(fileOpen.errorMessage)
        XCTAssertEqual(navigation.page, .swiftTypes)
        XCTAssertTrue(navigation.swiftTypes.isSaved)
        XCTAssertEqual(navigation.swiftTypes.interface?.document, document)
    }

    @MainActor
    func testExportRefusesTheInputAndAPlaceInsideTheSelectedApp() async throws {
        let root = try scratch()
        let app = root.appendingPathComponent("Owned.app", isDirectory: true)
        let executables = app.appendingPathComponent("Contents/MacOS", isDirectory: true)
        try FileManager.default.createDirectory(at: executables, withIntermediateDirectories: true)
        try FileManager.default.copyItem(at: image("views"), to: executables.appendingPathComponent("Owned"))
        let info = try PropertyListSerialization.data(fromPropertyList: ["CFBundleExecutable": "Owned",
            "CFBundleIdentifier": "dev.airs.owned", "CFBundlePackageType": "APPL"], format: .xml, options: 0)
        try info.write(to: app.appendingPathComponent("Contents/Info.plist"))

        let workspace = SwiftTypesWorkspace()
        workspace.open(app)
        await workspace.waitUntilSettled()
        XCTAssertNil(workspace.errorMessage)
        XCTAssertEqual(workspace.exportName(.evidence), "Owned.swift-metadata.json")
        let alias = root.appendingPathComponent("alias")
        try FileManager.default.createSymbolicLink(at: alias, withDestinationURL: app)
        for refused in [app, app.appendingPathComponent("Contents/types.json"),
                        executables.appendingPathComponent("Owned"), alias.appendingPathComponent("Contents/types.json")] {
            XCTAssertThrowsError(try workspace.export(.evidence, to: refused), refused.path)
        }
        XCTAssertFalse(workspace.isBusy)

        let binary = root.appendingPathComponent("copy.macho")
        try FileManager.default.copyItem(at: image("views"), to: binary)
        workspace.open(binary)
        await workspace.waitUntilSettled()
        XCTAssertThrowsError(try workspace.export(.interface, to: binary))
        XCTAssertEqual(try Data(contentsOf: binary), try Data(contentsOf: image("views")))
        try workspace.export(.interface, to: root.appendingPathComponent("beside.txt"))
        await workspace.waitUntilSettled()
        XCTAssertTrue(FileManager.default.fileExists(atPath: root.appendingPathComponent("beside.txt").path))
    }

    @MainActor
    func testAJobOnThisPageBlocksWhatAFlowJobBlocksAndAFailedExportRefusesTheQuit() async throws {
        let root = try scratch()
        let (audit, entitlements) = environment(root)
        let hold = ReadHold()
        let workspace = SwiftTypesWorkspace(session: session(holding: "views.macho", with: hold))
        let navigation = AIRSNavigation(swiftTypes: workspace)
        let fileOpen = AIRSFileOpen(hasModal: { false }, projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        let delegate = AIRSApplicationDelegate()
        delegate.configureFileOpening(audit: audit, entitlements: entitlements, navigation: navigation, fileOpen: fileOpen)
        navigation.show(.swiftTypes)
        workspace.open(image("views"))
        XCTAssertTrue(navigation.isSwiftBusy)
        XCTAssertFalse(navigation.canSelectDestination(audit: audit, entitlements: entitlements, fileOpen: fileOpen))
        XCTAssertFalse(navigation.allowsEntitlementNavigation(audit: audit, fileOpen: fileOpen))
        navigation.select(.audit, audit: audit, entitlements: entitlements, fileOpen: fileOpen)
        navigation.performAudit { XCTFail("No audit command during a Swift job") }
        XCTAssertNil(fileOpen.open([URL(fileURLWithPath: "/missing/New.app")], audit: audit, entitlements: entitlements, navigation: navigation))
        delegate.receiveOpenURLs([URL(fileURLWithPath: "/missing/report.json")])
        XCTAssertNil(fileOpen.intakeReview)
        XCTAssertNil(fileOpen.errorMessage)
        XCTAssertTrue(fileOpen.status.contains("Finish the current action"))
        XCTAssertEqual(navigation.page, .swiftTypes)
        workspace.cancel()
        await hold.release()
        await workspace.waitUntilSettled()
        XCTAssertFalse(navigation.isSwiftBusy)

        workspace.open(image("views"))
        await workspace.waitUntilSettled()
        navigation.show(.unwind)
        try workspace.export(.evidence, to: root.appendingPathComponent("missing/folder/types.json"))
        let quit = await delegate.settleBeforeQuit()
        XCTAssertFalse(quit)
        XCTAssertEqual(navigation.page, .swiftTypes)
        XCTAssertNotNil(workspace.errorMessage)
        // The refused quit leaves the page able to work.
        workspace.open(image("library"))
        await workspace.waitUntilSettled()
        XCTAssertEqual(workspace.fileName, "library.macho")
    }

    /// A small document to change by hand, made from an owned image.
    private func document() throws -> SwiftMetadataDocument {
        var document = try SwiftMetadataReader().read([UInt8](Data(contentsOf: image("views"))))
        document.protocols = []
        document.associatedTypes = []
        document.builtinLayouts = []
        document.unattachedFields = []
        return document
    }

    func testRowsAndTitlesMakeHiddenCharactersVisible() throws {
        var document = try document()
        document.types = [document.types[0]]
        document.types[0].name = "Mo\u{202E}d.Out\u{202E}er.Safe\u{202E}live"
        document.types[0].module = "Mo\u{202E}d"
        document.conformances = []
        let interface = SwiftInterface(document)
        let group = try XCTUnwrap(SwiftTypesGroup.make(interface, filter: "", kind: .all).first)
        let row = try XCTUnwrap(group.rows.first)
        XCTAssertEqual(group.title, "Mo\\u{202e}d")
        XCTAssertEqual(row.name, "Safe\\u{202e}live")
        XCTAssertTrue(row.about.hasPrefix("Out\\u{202e}er"), row.about)
        let entry = try XCTUnwrap(interface.entries.first)
        for names in SwiftNameStyle.Choice.allCases {
            let detail = SwiftTypesDetail(interface, entry, names: names)
            XCTAssertFalse(detail.title.unicodeScalars.contains("\u{202E}"), detail.title)
            XCTAssertFalse((detail.module ?? "").unicodeScalars.contains("\u{202E}"))
        }
    }

    private func type(_ name: String, at address: UInt64, field: String, of text: String) -> SwiftMetadataType {
        var type = SwiftMetadataType(address: address, kind: "struct", name: name, section: "__swift5_types", flags: 0)
        type.module = "Views"
        type.fieldMetadata = "read"
        var value = SwiftMetadataField()
        value.name = field
        value.type = .init(text: text)
        type.fields = [value]
        return type
    }

    func testNamesThatDifferOnlyInTheEncodingOfAnAccentStayTwo() throws {
        let names = ["Views.Caf\u{E9}", "Views.Cafe\u{301}"]
        var document = try document()
        document.types = names.enumerated().map {
            type($0.element, at: UInt64(0x100 * ($0.offset + 1)), field: "value\($0.offset)", of: "Swift.Int")
        } + [type("Views.Page", at: 0x300, field: "title", of: "Swift.String")]
        let body = "SwiftUI.TupleView<(\(names[0]), \(names[1]))>"
        document.associatedTypes = [.init(
            address: 0x400, conforming: .init(text: "Views.Page"), protocolType: .init(text: "SwiftUI.View"),
            types: [.init(name: "Body", type: .init(text: body), declined: nil)])]
        // Two types of other modules, whose modules differ in the same way.
        document.conformances = ["Caf\u{E9}.Other", "Cafe\u{301}.Other"].enumerated().map {
            var conformance = SwiftMetadataConformance(address: UInt64(0x500 + $0.offset), flags: 0)
            conformance.type.name = $0.element
            conformance.protocol.name = "Swift.Sendable"
            return conformance
        }
        let interface = SwiftInterface(document)
        let entries = try names.map { try XCTUnwrap(interface.entry(named: $0)) }
        for (position, entry) in entries.enumerated() {
            XCTAssertEqual(Array(entry.name.utf8), Array(names[position].utf8))
            let written = interface.declaration(of: entry, names: .short, longestType: nil).text
            XCTAssertTrue(written.contains("let value\(position): Int"), written)
            XCTAssertFalse(written.contains("value\(1 - position)"), written)
        }
        let page = try XCTUnwrap(interface.entry(named: "Views.Page"))
        let detail = SwiftTypesDetail(interface, page, names: .short)
        XCTAssertEqual(detail.bodies.first?.nodes.compactMap(\.link), entries.map(\.id))
        XCTAssertNotEqual(entries[0].id, entries[1].id)
        let groups = SwiftTypesGroup.make(interface, filter: "", kind: .all)
        XCTAssertEqual(groups.count, 3)
        XCTAssertEqual(Set(groups.map(\.id)).count, 3)
        XCTAssertEqual(interface.modules.count, 3)
        XCTAssertEqual(Set(groups.flatMap(\.rows).map(\.id)).count, 5)
    }

    func testNamesWithLongRunsOfMarksTakeLittleTime() throws {
        let run = String(repeating: "\u{301}\u{323}", count: 15_000)
        var document = try document()
        document.types = (0..<4).map {
            type("Views.S" + run + "\($0)", at: UInt64(4 * ($0 + 1)), field: "value" + run,
                 of: "Views.S" + run + "\(($0 + 1) % 4)")
        }
        document.conformances = []
        let start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        let interface = SwiftInterface(document)
        let rows = SwiftTypesGroup.make(interface, filter: "", kind: .all).flatMap(\.rows)
        let found = SwiftTypesGroup.make(interface, filter: "value" + run, kind: .all).flatMap(\.rows)
        let detail = SwiftTypesDetail(interface, try XCTUnwrap(interface.entries.first), names: .short)
        let exported = try interface.text(of: "made", names: .short)
        let seconds = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
        XCTAssertLessThan(seconds, 5)
        XCTAssertEqual(rows.count, 4)
        XCTAssertEqual(found.count, 4)
        XCTAssertTrue(detail.copyText.contains("\\u{301}"))
        XCTAssertTrue(exported.contains("\\u{323}"))
    }

    func testWhatCouldNotBeReadOrPlacedIsCounted() throws {
        var document = try document()
        document.sections = document.sections.filter { ["__swift5_types", "__swift5_proto"].contains($0.name) }
        let whole = SwiftTypesDeclined(SwiftInterface(document))
        XCTAssertNil(whole.sentence)

        document.conformances[0].type = .init(declined: "unmappedAddress")
        let lost = SwiftTypesDeclined(SwiftInterface(document))
        XCTAssertEqual(lost.count, 1)
        XCTAssertEqual(lost.notPlaced, 0)
        XCTAssertEqual(lost.sentence, "1 part could not be read.")
        XCTAssertEqual(lost.unplaced.count, 1)
        XCTAssertTrue(lost.unplaced.first?.hasSuffix("the type was not read: points outside the image") == true,
                      "\(lost.unplaced)")

        // Read whole and not placed, and a size that a complete image holds for another module's type.
        let apart = SwiftTypesDeclined(SwiftInterface(try notPlaced()))
        XCTAssertEqual(apart.count, 0)
        XCTAssertEqual(apart.notPlaced, 1)
        XCTAssertEqual(apart.sentence, "1 record could not be placed.")
        XCTAssertEqual(apart.unplaced.count, 1)
        XCTAssertEqual(apart.expected.count, 1)
        XCTAssertTrue(apart.expected.first?.contains("Other.Thing") == true, "\(apart.expected)")
    }

    private func notPlaced() throws -> SwiftMetadataDocument {
        var document = try document()
        document.sections = document.sections.filter { ["__swift5_types", "__swift5_proto"].contains($0.name) }
        var twin = document.types[0]
        twin.address += 4
        document.types.insert(twin, at: 1)
        var named = SwiftMetadataConformance(address: 0x20, flags: 0)
        named.type.name = twin.name
        named.protocol.name = "Swift.Sendable"
        document.conformances.insert(named, at: 0)
        document.builtinLayouts = [.init(address: 0x40, type: .init(text: "Other.Thing"), size: 1, alignment: 1,
                                         stride: 1, extraInhabitants: 0, bitwiseTakable: true)]
        return document
    }

    /// One row for each declined field, and there is no limit on the fields of a type.
    @MainActor
    func testTheRecordCardsBuildOnlyWhatIsShown() async throws {
        let gaps = (0..<20_000).map { "type of field \($0): points outside the image" }
        let view = ScrollView { SwiftTypesRecordCards(facts: [], gaps: gaps) }
            .lumenPaletteRoot(store: AIRSTheme.makeStore(), windowChrome: false)
        // The processor time of the main thread, which other work on the machine hardly changes.
        let start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        try await render(view, size: NSSize(width: 600, height: 400), dark: false, to: nil) { _ in }
        let elapsed = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
        XCTAssertLessThan(elapsed, 5, "Building every row takes about 20 seconds")
    }

    /// Lays the whole window out without ever ordering it on screen. PNG files are written only when
    /// `AIRS_SWIFT_TYPES_RENDERS` names a folder.
    @MainActor
    func testPageLaysOutAtTheSmallestAndALargeSizeWithoutAWindowOnScreen() async throws {
        let root = try scratch()
        let output = ProcessInfo.processInfo.environment["AIRS_SWIFT_TYPES_RENDERS"].map { URL(fileURLWithPath: $0, isDirectory: true) }
        if let output { try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true) }
        let store = AIRSTheme.makeStore()
        let (audit, entitlements) = environment(root)
        let fileOpen = AIRSFileOpen(hasModal: { false }, projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))
        let views = await opened("views")
        let generics = await opened("generics")
        views.selection = try row("Sidebar", in: views).id
        await views.waitUntilSettled()
        let constrained = try XCTUnwrap(generics.interface?.entries.first {
            generics.interface?.declaration(of: $0, names: .short, longestType: nil).text.contains(" where ") == true
        })
        generics.selection = constrained.id
        await generics.waitUntilSettled()
        for group in try SwiftTypesGroup.make(XCTUnwrap(generics.interface), filter: "", kind: .all) {
            XCTAssertEqual(group.rows.map(\.name),
                           group.rows.map(\.name).sorted { $0.localizedStandardCompare($1) == .orderedAscending })
        }
        let detail = await opened("views")
        detail.selection = try row("Detail", in: detail).id
        await detail.waitUntilSettled()

        let older = await opened("older")
        older.selection = try row("Throwing", in: older).id
        await older.waitUntilSettled()

        // A complete image that has records without a declaration: the header offers them without a warning.
        let complete = await opened("functions")

        let small = NSSize(width: 1000, height: 660), large = NSSize(width: 1600, height: 1100)
        let pages: [(String, SwiftTypesWorkspace, NSSize)] = [
            ("views-sidebar-small", views, small), ("views-detail-small", detail, small),
            ("views-detail-large", detail, large), ("generics-large", generics, large),
            ("generics-small", generics, small), ("older-gaps-small", older, small),
            ("older-gaps-large", older, large), ("functions-small", complete, small), ("empty-small", SwiftTypesWorkspace(), small)
        ]
        for dark in [false, true] {
            for (name, workspace, size) in pages {
                let navigation = AIRSNavigation(swiftTypes: workspace)
                navigation.show(.swiftTypes)
                let view = AIRSWindowView(audit: audit, entitlements: entitlements, navigation: navigation, fileOpen: fileOpen)
                    .lumenMetrics(.standard)
                    .lumenPaletteRoot(store: store, windowChrome: false)
                    .preferredColorScheme(dark ? .dark : .light)
                    // A window's own ground is not part of what is cached from its content.
                    .background(Color(nsColor: .windowBackgroundColor))
                let label = "\(name)-\(dark ? "dark" : "light")"
                try await render(view, size: size, dark: dark, to: output?.appendingPathComponent(label + ".png")) { host in
                    XCTAssertLessThanOrEqual(host.fittingSize.width, size.width + 1, label)
                    XCTAssertLessThanOrEqual(host.fittingSize.height, size.height + 1, label)
                    guard workspace.content != nil else { return }
                    // The page's list is the only visible table: the sidebar is not one.
                    let lists = tables(in: host)
                    XCTAssertEqual(lists.count, 1, label)
                    guard let list = lists.first else { return }
                    // The list runs on under the sidebar, so its column starts where the sidebar ends.
                    guard let sidebar = splitViews(in: host).first?.arrangedSubviews.first else { return XCTFail(label) }
                    let frame = list.convert(list.bounds, to: host)
                    let start = sidebar.convert(sidebar.bounds, to: host).maxX
                    XCTAssertEqual(frame.maxX - start, 300, accuracy: 2, label)
                    XCTAssertGreaterThanOrEqual(size.width - frame.maxX, 379.5, label)
                }
            }
        }
        XCTAssertEqual(store.unknownTokens, [], "Every colour the page asks for is registered")

        // The table behind "Details" with records that are not with any declaration.
        var made = try notPlaced()
        made.conformances[1].type = .init(declined: "unmappedAddress")
        if let index = made.sections.firstIndex(where: { $0.name == "__swift5_types" }) {
            made.sections[index].records += 3
            made.sections[index].declined = ["unmappedAddress": 3]
        }
        let records = SwiftTypesDeclinedView(declined: SwiftTypesDeclined(SwiftInterface(made)))
            .lumenPaletteRoot(store: store, windowChrome: false)
            .background(Color(nsColor: .windowBackgroundColor))
        try await render(records, size: NSSize(width: 480, height: 420), dark: false,
                         to: output?.appendingPathComponent("declined-records.png")) { _ in }

        // The table behind "Details", for the first owned image with a declined part.
        for url in try FileManager.default.contentsOfDirectory(at: images, includingPropertiesForKeys: nil)
            .sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) where url.pathExtension == "macho" {
            let workspace = SwiftTypesWorkspace()
            workspace.open(url)
            await workspace.waitUntilSettled()
            guard let declined = workspace.content?.declined, declined.count > 0 else { continue }
            XCTAssertTrue(workspace.status.hasSuffix("could not be read."), workspace.status)
            let view = SwiftTypesDeclinedView(declined: declined).lumenPaletteRoot(store: store, windowChrome: false)
                .background(Color(nsColor: .windowBackgroundColor))
            try await render(view, size: NSSize(width: 480, height: 420), dark: false,
                             to: output?.appendingPathComponent("declined-\(url.deletingPathExtension().lastPathComponent).png")) { _ in }
            break
        }
    }

    @MainActor
    private func splitViews(in view: NSView) -> [NSSplitView] {
        (view as? NSSplitView).map { [$0] } ?? [] + view.subviews.flatMap { splitViews(in: $0) }
    }

    @MainActor
    private func tables(in view: NSView) -> [NSScrollView] {
        if view.isHidden { return [] }
        if let scroll = view as? NSScrollView, scroll.documentView is NSTableView { return [scroll] }
        return view.subviews.flatMap { tables(in: $0) }
    }

    @MainActor
    private func render(_ view: some View, size: NSSize, dark: Bool, to file: URL?,
                        check: @MainActor (NSView) -> Void) async throws {
        let host = NSHostingView(rootView: view)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentView = host
        window.setContentSize(size)
        defer { window.contentView = nil; window.close() }
        for _ in 0..<4 {
            host.layoutSubtreeIfNeeded()
            try await Task.sleep(nanoseconds: 60_000_000)
        }
        XCTAssertFalse(window.isVisible)
        check(host)
        let bitmap = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: bitmap)
        if let file {
            try XCTUnwrap(bitmap.representation(using: .png, properties: [:])).write(to: file)
        }
    }
}
