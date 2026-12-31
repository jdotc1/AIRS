import AppKit
import CryptoKit
import SwiftUI
import XCTest
import LumenUI
@testable import AIRSCore
@testable import AIRSApp

/// The Swift tables beside an audit, in the application. Owned fixture images are read as data.
final class SwiftRolesWorkspaceTests: XCTestCase {
    private var scratch: URL!

    override func setUpWithError() throws {
        scratch = FileManager.default.temporaryDirectory.appendingPathComponent("swift-roles-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: false)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: scratch)
    }

    // MARK: - Reading

    @MainActor
    func testReaderChoosesTheSliceByDigestAndRefusesOtherImages() async throws {
        let first = try Data(contentsOf: fixture("tables"))
        var second = first
        second[second.startIndex + 8] = 1 // The other ordinary ARM64 subtype; the same size and name.
        let universal = scratch.appendingPathComponent("universal")
        try Self.universal([(0, first), (1, second)]).write(to: universal)
        let sample = try Sample("tables", bytes: second)
        let worker = SwiftRolesWorker()
        let read = try await worker.read(universal, for: sample.report)
        XCTAssertEqual(read.roles.matched, sample.findingIDs.count)
        XCTAssertEqual(read.image.lastPathComponent, "universal")

        let arm64e = try Sample("tables", bytes: second, architecture: "arm64e")
        await XCTAssertRefused(.otherArchitecture) { try await worker.read(universal, for: arm64e.report) }
        let other = try Sample("tables-o")
        await XCTAssertRefused(.otherImage) { try await worker.read(universal, for: other.report) }
    }

    @MainActor
    func testReadPublishesRolesProtectsTheFileAndReachesRowsAndSearch() async throws {
        let sample = try Sample("tables")
        let image = try copy("tables")
        let workspace = try makeWorkspace()
        try open(sample, in: workspace)
        XCTAssertNoThrow(try workspace.validateExportDestination(image, protectedInputs: []))
        workspace.readSwiftTables(from: image)
        guard case .reading = workspace.swiftRoles else { return XCTFail("Expected a read in progress") }
        XCTAssertFalse(workspace.isBusy)
        XCTAssertThrowsError(try workspace.validateExportDestination(image, protectedInputs: []))
        await workspace.swiftRolesTask?.value
        guard case .read(let roles, let source) = workspace.swiftRoles else { return XCTFail("Expected roles") }
        XCTAssertEqual(source, "tables")
        XCTAssertEqual(roles.matched, sample.findingIDs.count)
        XCTAssertThrowsError(try workspace.validateExportDestination(image, protectedInputs: []))

        // An export started without the panel must not replace the file either.
        let before = try Data(contentsOf: image)
        workspace.exportJSON(Data("{}".utf8), to: image)
        _ = await workspace.finishBeforeQuit()
        XCTAssertEqual(try Data(contentsOf: image), before)

        let finding = try XCTUnwrap(workspace.report?.findings.first)
        let entries = try XCTUnwrap(workspace.swiftFindingRoles(finding.id))
        XCTAssertEqual(entries.count, roles.count(finding.id))
        let summary = try XCTUnwrap(entries.first(1).first?.summary)
        let row = try XCTUnwrap(workspace.swiftSummary(for: finding))
        XCTAssertEqual(row, entries.count == 1 ? summary : "In \(entries.count.formatted()) Swift table entries")
        XCTAssertFalse(finding.matches(summary))
        workspace.search = summary
        workspace.selection = .finding(finding.id)
        XCTAssertTrue(workspace.visibleFindings.contains { $0.id == finding.id })
        XCTAssertFalse(workspace.selectedFindingIsHidden)
    }

    @MainActor
    func testSymbolsKeepTheRolesAndAnotherImageDropsThem() async throws {
        let sample = try Sample("tables")
        let workspace = try makeWorkspace()
        try open(sample, in: workspace)
        workspace.readSwiftTables(from: fixture("tables"))
        await workspace.swiftRolesTask?.value
        // As a symbol attachment applies its result: a new report of the same image.
        let enriched = try Sample("tables", limit: 3)
        workspace.applySymbols(enriched.report, data: enriched.data,
                               symbolInput: scratch.appendingPathComponent("tables.dSYM"))
        XCTAssertEqual(workspace.report?.findings.count, 3)
        guard case .read = workspace.swiftRoles else { return XCTFail("The same image keeps its roles") }
        try open(try Sample("tables-o"), in: workspace)
        guard case .none = workspace.swiftRoles else { return XCTFail("A new report drops the roles") }
        let finding = try XCTUnwrap(workspace.report?.findings.first)
        XCTAssertNil(workspace.swiftFindingRoles(finding.id))

        workspace.readSwiftTables(from: fixture("tables-o"))
        await workspace.swiftRolesTask?.value
        guard case .read = workspace.swiftRoles else { return XCTFail("Expected roles") }
        workspace.applySymbols(sample.report, data: sample.data,
                               symbolInput: scratch.appendingPathComponent("tables.dSYM"))
        guard case .none = workspace.swiftRoles else { return XCTFail("Symbols for another image drop the roles") }
    }

    @MainActor
    func testSavedReportsStartNoRead() async throws {
        let sample = try Sample("tables", path: fixture("tables").path)
        let calls = Calls()
        let workspace = try makeWorkspace { url, _ in
            await calls.add(url)
            throw SwiftRolesReadError.otherImage
        }
        try open(sample, in: workspace)
        let saved = scratch.appendingPathComponent("saved.audit.json")
        try sample.data.write(to: saved)
        workspace.importReport(saved)
        try await settle(workspace)
        XCTAssertTrue(workspace.sourceLabel.hasSuffix("saved.audit.json"), workspace.sourceLabel)
        XCTAssertNil(workspace.swiftRolesTask)
        guard case .none = workspace.swiftRoles else { return XCTFail("A saved report starts no read") }
        let count = await calls.urls.count
        XCTAssertEqual(count, 0)
    }

    @MainActor
    func testLateResultIsDroppedAndQuitIsNotDelayed() async throws {
        let sample = try Sample("tables")
        let read = try await SwiftRolesWorker().read(fixture("tables"), for: sample.report)
        let gate = Gate()
        let workspace = try makeWorkspace { _, _ in
            await gate.wait()
            return read
        }
        try open(sample, in: workspace)
        workspace.readSwiftTables(from: fixture("tables"))
        let late = workspace.swiftRolesTask
        let quits = await workspace.finishBeforeQuit()
        XCTAssertTrue(quits)
        XCTAssertFalse(workspace.requiresQuitSettlement)
        guard case .reading = workspace.swiftRoles else { return XCTFail("The read is still waiting") }
        // The same digest again: only the token tells the old request from a new one.
        let again = try makeWorkspace { _, _ in
            await gate.wait()
            return read
        }
        try open(sample, in: again)
        again.readSwiftTables(from: fixture("tables"))
        let replaced = again.swiftRolesTask
        try open(sample, in: again)
        await gate.release()
        await late?.value
        await replaced?.value
        guard case .none = again.swiftRoles else { return XCTFail("A late result is dropped") }
        XCTAssertFalse(again.showingError)
    }

    @MainActor
    func testRefusalIsAQuietLineAndAnAppSaysWhatToChoose() async throws {
        let workspace = try makeWorkspace()
        try open(try Sample("tables"), in: workspace)
        let status = workspace.status
        let app = scratch.appendingPathComponent("Empty.app")
        try FileManager.default.createDirectory(at: app, withIntermediateDirectories: false)
        workspace.readSwiftTables(from: app)
        await workspace.swiftRolesTask?.value
        guard case .failed(let reason) = workspace.swiftRoles else { return XCTFail("Expected a refusal") }
        XCTAssertTrue(reason.hasSuffix("Choose the executable inside the app instead."), reason)
        XCTAssertFalse(workspace.showingError)
        XCTAssertEqual(workspace.status, status)
        workspace.readSwiftTables(from: fixture("tables-o"))
        await workspace.swiftRolesTask?.value
        guard case .failed(let other) = workspace.swiftRoles else { return XCTFail("Expected a refusal") }
        XCTAssertEqual(other, "This file does not hold the image the report describes.")

        let another = scratch.appendingPathComponent("Other.app")
        let executables = another.appendingPathComponent("Contents/MacOS")
        try FileManager.default.createDirectory(at: executables, withIntermediateDirectories: true)
        try PropertyListSerialization.data(fromPropertyList: ["CFBundleExecutable": "Main"], format: .xml, options: 0)
            .write(to: another.appendingPathComponent("Contents/Info.plist"))
        try FileManager.default.copyItem(at: fixture("tables-o"), to: executables.appendingPathComponent("Main"))
        workspace.readSwiftTables(from: another)
        await workspace.swiftRolesTask?.value
        guard case .failed(let inApp) = workspace.swiftRoles else { return XCTFail("Expected a refusal") }
        XCTAssertEqual(inApp, "The main executable of this app is not the image the report describes. "
            + "Choose the binary inside the app.")
    }

    @MainActor
    func testAnalysisOfTheChosenFileStartsTheRead() async throws {
        let image = try copy("tables")
        let calls = Calls()
        let workspace = try makeWorkspace { url, report in
            await calls.add(url)
            return try await SwiftRolesWorker().read(url, for: report)
        }
        workspace.usesExternalPython = true
        try XCTSkipIf(workspace.setupMessage != nil, "No external Python for the engine: \(workspace.setupMessage ?? "")")
        workspace.analyze(image)
        try await settle(workspace)
        await workspace.swiftRolesTask?.value
        var urls = await calls.urls
        XCTAssertEqual(urls, [image])
        guard case .read(let roles, _) = workspace.swiftRoles else { return XCTFail("Expected roles") }
        XCTAssertGreaterThan(roles.matched, 0)

        // The path a library report stored was not chosen now.
        workspace.keepCurrentReport()
        try await settle(workspace)
        let kept = try XCTUnwrap(workspace.libraryEntries.first)
        workspace.openRetainedReport(kept.id)
        try await settle(workspace)
        XCTAssertNil(workspace.swiftRolesTask)
        guard case .none = workspace.swiftRoles else { return XCTFail("A library report starts no read") }
        urls = await calls.urls
        XCTAssertEqual(urls.count, 1)
    }

    // MARK: - Pictures

    /// Off-screen renders for review. No window is shown. Without `AIRS_SWIFT_ROLES_RENDERS` only one size
    /// and one appearance are drawn.
    @MainActor
    func testRenderSwiftTableStates() async throws {
        let environment = ProcessInfo.processInfo.environment
        let root = environment["AIRS_TEST_OUTPUT_ROOT"].map { URL(fileURLWithPath: $0) }
            ?? URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
                .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("build")
        let output = root.appendingPathComponent("join-pictures", isDirectory: true)
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
        let smallest = NSSize(width: 1000, height: 660), normal = NSSize(width: 1280, height: 820)
        let everything = environment["AIRS_SWIFT_ROLES_RENDERS"] != nil
        let sizes = everything ? [("smallest", smallest), ("normal", normal)] : [("smallest", smallest)]
        let themes = everything ? [("light", false), ("dark", true)] : [("light", false)]

        let sample = try Sample("tables-o", limit: 8)
        let read = try await SwiftRolesWorker().read(fixture("tables-o"), for: sample.report)
        let gate = Gate()
        func state(_ reader: @escaping SwiftRolesReader, starts: Bool = true) async throws -> AuditWorkspace {
            let workspace = try makeWorkspace(reader: reader)
            try open(sample, in: workspace)
            if starts {
                workspace.readSwiftTables(from: fixture("tables-o"))
            }
            return workspace
        }
        let saved = try await state({ _, _ in read }, starts: false)
        let reading = try await state { _, _ in
            await gate.wait()
            return read
        }
        let complete = try await state { _, _ in read }
        await complete.swiftRolesTask?.value
        let failed = try await state { _, _ in throw SwiftRolesReadError.otherImage }
        await failed.swiftRolesTask?.value

        func window(_ workspace: AuditWorkspace) -> some View {
            AIRSWindowView(audit: workspace, entitlements: EntitlementsWorkspace(),
                           navigation: AIRSNavigation(), fileOpen: AIRSFileOpen(hasModal: { false }))
        }
        for (theme, dark) in themes {
            for (label, size) in sizes {
                for (name, workspace) in [("none", saved), ("reading", reading), ("read", complete), ("failed", failed)] {
                    try render(window(workspace), size: size, dark: dark,
                               to: output.appendingPathComponent("overview-\(name)-\(label)-\(theme).png"))
                }
                complete.selection = .finding(sample.findingIDs[0])
                try render(window(complete), size: size, dark: dark,
                           to: output.appendingPathComponent("list-unnamed-\(label)-\(theme).png"))
                complete.selection = .overview

                let detail = NSSize(width: size.width - 250, height: size.height)
                for (name, card) in [
                    ("gaps", SwiftTablesCardState.read(.init(matched: 1204, eligible: 3980,
                        excluded: .init(["compact_unwind": 3, "symbol_table_and_compact_unwind": 1]),
                        everyListedTableRead: false), source: "BadgeApplication")),
                    ("no-eligible", .read(.init(matched: 0, eligible: 0,
                        excluded: .init(["compact_unwind": 412]), everyListedTableRead: true), source: "tables")),
                    ("no-tables", .read(.init(matched: 0, eligible: 57, excluded: .init([:]),
                        everyListedTableRead: true, hasSwiftSections: false), source: "legacy-tool")),
                    ("many-sources", .read(.init(matched: 12, eligible: 40,
                        excluded: .init(Dictionary(uniqueKeysWithValues: (1...12).map { ("source_\($0)", $0) })),
                        everyListedTableRead: true), source: "tables")),
                    ("app-refused", .failed(swiftRolesFailure(SwiftMetadataFileError.invalidApp(
                        "Contents/Info.plist names no principal executable."))))
                ] {
                    try render(VStack { SwiftTablesCard(state: card, read: {}) }.padding(28)
                        .frame(maxHeight: .infinity, alignment: .top),
                        size: NSSize(width: detail.width, height: 560), dark: dark,
                        to: output.appendingPathComponent("card-\(name)-\(label)-\(theme).png"))
                }

                // Summaries longer than the fixture has, in a list as narrow as the sidebar.
                try render(List(Array(sample.report.findings.prefix(4).enumerated()), id: \.element.id) { index, item in
                    FindingRow(finding: item, swiftSummary: [
                        "Getter, method 3 of App.MenuBarManager",
                        "Witness table entry for requirement 2 of Swift.Hashable in App.Item",
                        "Override of a method of UIKit.UIView in App.MenuBarSectionConfigurationController.Badge (private, descriptor 0x10000c1e8)",
                        "In 1,204 Swift table entries"][index])
                }.listStyle(.sidebar), size: NSSize(width: 220, height: 560), dark: dark,
                    to: output.appendingPathComponent("rows-long-\(label)-\(theme).png"))

                let report = sample.report, finding = report.findings[0]
                let alone = try XCTUnwrap(report.findings.first { complete.swiftFindingRoles($0.id)?.count == 1 })
                let single = try XCTUnwrap(complete.swiftFindingRoles(alone.id))
                let hidden = Self.madeRole(0, owner: "App.MenuBarSectionConfigurationController.State", isPrivate: true)
                let long = Self.madeRole(1, owner: "App.Outer.Inner.ExtraordinarilyLongGenericContainerConfiguration", isPrivate: false)
                for (name, roles, height) in [
                    ("one-role", single, CGFloat(1500)),
                    ("private-owner", SwiftFindingRoles(count: 2) { Array([hidden, long].prefix($0)) }, 1700),
                    ("120-roles", SwiftFindingRoles(count: 120) { limit in
                        (0..<min(limit, 120)).map { Self.madeRole($0, owner: "App.MenuBarManager", isPrivate: false) }
                    }, 9800)
                ] {
                    try render(FindingDetailView(report: report, finding: name == "one-role" ? alone : finding, isBusy: false,
                                                 exportHandoff: {}, swiftRoles: roles),
                        size: NSSize(width: detail.width, height: height), dark: dark,
                        to: output.appendingPathComponent("finding-\(name)-\(label)-\(theme).png"))
                }
            }
        }
        await gate.release()
        print("SWIFT_ROLES_PICTURES \(output.path)")
    }

    // MARK: - Support

    private static func madeRole(_ id: Int, owner: String, isPrivate: Bool) -> SwiftFunctionRole {
        var facts = [SwiftFunctionRole.Fact(label: "Table", value: "Method table"),
                     .init(label: "Position", value: String(id + 1)),
                     .init(label: "Table entry address", value: "0x100008a3c"),
                     .init(label: "Instance or static", value: "Instance")]
        if isPrivate { facts.append(.init(label: "Private descriptor", value: "0x10000c1e8")) }
        return SwiftFunctionRole(id: id, kind: .method, owner: owner, ownerKind: "class", isPrivateOwner: isPrivate,
                                 summary: "Getter, method \(id + 1) of \(owner)\(isPrivate ? " (private, descriptor 0x10000c1e8)" : "")",
                                 facts: facts)
    }

    @MainActor
    private func render(_ view: some View, size: NSSize, dark: Bool, to url: URL) throws {
        let host = NSHostingView(rootView: view
            .frame(width: size.width, height: size.height)
            .background(Color(nsColor: .windowBackgroundColor))
            .lumenPaletteRoot(windowChrome: false)
            .lumenMetrics(.standard).lumenDensityRoot()
            .preferredColorScheme(dark ? .dark : .light))
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.contentView = host
        window.setContentSize(size)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.05))
        let bitmap = try XCTUnwrap(host.bitmapImageRepForCachingDisplay(in: host.bounds))
        host.cacheDisplay(in: host.bounds, to: bitmap)
        try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
            .write(to: url, options: .withoutOverwriting)
        window.close()
    }

    @MainActor
    private func makeWorkspace(reader: SwiftRolesReader? = nil) throws -> AuditWorkspace {
        let suite = "swift-roles-" + UUID().uuidString
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { UserDefaults.standard.removePersistentDomain(forName: suite) }
        return AuditWorkspace(recents: NoRecents(), supportRoot: scratch.appendingPathComponent("support"),
                              preferences: preferences, swiftRolesReader: reader)
    }

    @MainActor
    private func settle(_ workspace: AuditWorkspace) async throws {
        while workspace.isBusy { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertFalse(workspace.showingError, workspace.errorMessage)
    }

    @MainActor
    private func open(_ sample: Sample, in workspace: AuditWorkspace) throws {
        workspace.openValidatedReport(sample.report, data: sample.data,
                                      from: scratch.appendingPathComponent("imported.audit.json"))
    }

    private func fixture(_ name: String) -> URL { Sample.fixture(name) }

    private func copy(_ name: String) throws -> URL {
        let url = scratch.appendingPathComponent(name)
        try FileManager.default.copyItem(at: fixture(name), to: url)
        return url
    }

    private static func universal(_ slices: [(UInt32, Data)]) -> Data {
        var header = Data()
        func put(_ value: UInt32) { withUnsafeBytes(of: value.bigEndian) { header.append(contentsOf: $0) } }
        put(0xcafe_babe)
        put(UInt32(slices.count))
        var offsets: [Int] = [], next = 16_384
        for (subtype, bytes) in slices {
            put(0x0100_000c); put(subtype); put(UInt32(next)); put(UInt32(bytes.count)); put(14)
            offsets.append(next)
            next += (bytes.count + 16_383) / 16_384 * 16_384
        }
        var file = header
        for (index, (_, bytes)) in slices.enumerated() {
            file.append(Data(count: offsets[index] - file.count))
            file.append(bytes)
        }
        return file
    }

    @MainActor
    private func XCTAssertRefused(_ expected: SwiftRolesReadError, _ body: () async throws -> SwiftRolesRead,
                                  line: UInt = #line) async {
        do {
            _ = try await body()
            XCTFail("Expected a refusal", line: line)
        } catch { XCTAssertEqual(error as? SwiftRolesReadError, expected, line: line) }
    }
}

/// A report whose findings start where the method tables of an owned image lead.
private struct Sample {
    let report: AuditReport
    let data: Data
    let findingIDs: [String]

    static func fixture(_ name: String) -> URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("fixtures/swift-function-map/images/\(name).macho")
    }

    init(_ name: String, bytes: Data? = nil, architecture: String = "arm64", path: String? = nil,
         limit: Int = 4) throws {
        let image = try bytes ?? Data(contentsOf: Self.fixture(name))
        let read = try SwiftFunctionMapReader().readWithMetadata([UInt8](image))
        let starts = Set(read.functions.types.flatMap(\.methods).compactMap(\.function.function)).sorted()
        let chosen = Array(starts.prefix(limit))
        let digest = SHA256.hash(data: image).map { String(format: "%02x", $0) }.joined()
        let base = read.metadata.image.imageBase
        func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
        findingIDs = chosen.indices.map { "airsf-" + String(repeating: "0", count: 60) + String(format: "%04x", $0) }
        let findings: [[String: Any]] = zip(findingIDs, chosen).map { id, start in
            ["id": id, "function": ["name": "sub_" + String(start, radix: 16), "address": hex(start),
                "end_address": hex(start + 4), "image_offset": hex(start - base), "size": 4,
                "boundary_source": "lc_function_starts"],
             "verdict": "unresolved", "coverage": "none", "mode": "unknown", "scope": "metadata_only",
             "reason_codes": [String](), "checked_pcs": [String](), "instruction_count": 1,
             "evidence": [String](), "limitations": [String]()]
        }
        var identity: [String: Any] = ["display_name": name, "architecture": architecture, "cpu_subtype": 0,
            "container_sha256": digest, "slice_sha256": digest, "slice_offset": 0, "slice_size": image.count,
            "preferred_base": hex(base), "file_type": "dylib"]
        if let path { identity["path"] = path }
        data = try JSONSerialization.data(withJSONObject: [
            "schema_version": 1, "report_kind": "airs.audit",
            "generator": ["name": "airs", "version": "test", "analysis_model_version": "test-model"],
            "image": identity,
            "summary": ["function_count": chosen.count, "agreement_count": 0, "inconsistency_count": 0,
                        "unresolved_count": chosen.count, "metadata_entry_count": 0, "checked_pc_count": 0],
            "issues": [String](), "metadata_ranges": [String](), "findings": findings, "limitations": [String]()
        ] as [String: Any])
        report = try AuditReport.decode(data)
    }
}

private actor Calls {
    private(set) var urls: [URL] = []
    func add(_ url: URL) { urls.append(url) }
}

private actor Gate {
    private var waiters: [CheckedContinuation<Void, Never>] = []
    private var isOpen = false

    func wait() async {
        if !isOpen { await withCheckedContinuation { waiters.append($0) } }
    }

    func release() {
        isOpen = true
        waiters.forEach { $0.resume() }
        waiters = []
    }
}

@MainActor
private final class NoRecents: WorkspaceRecentsRecording {
    var recentDocumentURLs: [URL] { [] }
    func noteRecentDocument(_ url: URL) {}
    func clearRecentDocuments() {}
}
