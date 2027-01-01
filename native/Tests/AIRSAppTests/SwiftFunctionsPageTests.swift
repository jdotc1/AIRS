import AppKit
import SwiftUI
import LumenUI
import XCTest
@testable import AIRSCore
import AIRSEntitlements
@testable import AIRSApp

final class SwiftFunctionsPageTests: XCTestCase {
    private let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("fixtures/swift-slot-calls", isDirectory: true)

    private struct Read: Sendable {
        let map: SwiftFunctionMap
        let names: SwiftFunctionNames
        let calls: SwiftSlotCalls
    }

    private func read(_ image: String) throws -> Read {
        let bytes = [UInt8](try Data(contentsOf: fixtures.appendingPathComponent("images/\(image).macho")))
        let tables = try SwiftFunctionMapReader().readWithMetadata(bytes)
        return Read(map: tables.functions, names: SwiftFunctionNames(tables.functions, tables.metadata),
                    calls: try SwiftSlotCallsReader().read(bytes))
    }

    @MainActor
    private func model(_ read: Read) async -> SwiftFunctionsModel {
        let model = SwiftFunctionsModel()
        await model.load(names: read.names, calls: read.calls)
        await model.waitUntilSettled()
        return model
    }

    private func functions(_ items: [SwiftFunctionItem]) -> [UInt64] {
        items.compactMap { if case .function(let address) = $0.id { address } else { nil } }
    }

    @MainActor
    func testRowsAreTheListedAndTheCallingFunctionsAndTheNumbersAreTheDocuments() async throws {
        let read = try read("origins-macos11")
        let model = await model(read)
        let content = try XCTUnwrap(model.content)
        let expected = Set(read.names.addresses).union(read.calls.calls.map(\.function))
        XCTAssertEqual(Set(content.rows.map(\.id)), expected)
        XCTAssertEqual(content.rows.count, expected.count)
        XCTAssertEqual(functions(model.items).count, expected.count)
        XCTAssertEqual(model.selection, functions(model.items).first)
        XCTAssertEqual(model.detail?.address, model.selection)
        if content.groups.contains(where: { $0.id == SwiftFunctionsContent.unlistedGroup }) {
            XCTAssertEqual(content.groups.last?.id, SwiftFunctionsContent.unlistedGroup)
        }

        let counts = read.calls.counts
        XCTAssertEqual(SwiftCallNumbers.values(counts).map(\.value),
                       [counts.sites, counts.state["proven"] ?? 0, counts.likely, counts.state["unknown"] ?? 0])
        XCTAssertGreaterThan(counts.likely, 0)

        model.grouping = .none
        await model.waitUntilSettled()
        XCTAssertFalse(model.items.contains(where: \.isHeader))
        XCTAssertEqual(functions(model.items), expected.sorted())
    }

    @MainActor
    func testProvenLikelyUnknownAndOtherKeepTheFunctionsWithSuchACall() async throws {
        let read = try read("origins-macos11")
        let model = await model(read)
        func callers(_ keeps: (SwiftSlotCalls.Call) -> Bool) -> Set<UInt64> {
            Set(read.calls.calls.filter(keeps).map(\.function))
        }
        let expected: [(SwiftCallShow, Set<UInt64>)] = [
            (.proven, callers { $0.state == "proven" }),
            (.likely, callers { $0.likely != nil }),
            (.unknown, callers { $0.state == "unknown" }),
            (.other, callers { $0.state != "proven" && $0.state != "unknown" })
        ]
        for (show, functionsWithIt) in expected {
            XCTAssertFalse(functionsWithIt.isEmpty, show.title)
            model.show = show
            await model.waitUntilSettled()
            XCTAssertEqual(Set(functions(model.items)), functionsWithIt, show.title)
        }
        // A likely reading belongs to an unknown call.
        XCTAssertTrue(callers { $0.likely != nil }.isSubset(of: callers { $0.state == "unknown" }))
    }

    @MainActor
    func testSearchTakesNameAddressAndImportedSymbolAndALinkLiftsWhatHidesItsTarget() async throws {
        let read = try read("closures-o")
        let model = await model(read)
        let content = try XCTUnwrap(model.content)
        let imported = try XCTUnwrap(read.calls.calls.first { $0.symbol != nil })
        let named = try XCTUnwrap(content.rows.first { !$0.isUnnamed })
        for (text, wanted) in [(try XCTUnwrap(imported.symbol), imported.function),
                               (SwiftFunctionAddress.text(named.id).uppercased(), named.id),
                               (named.full, named.id)] {
            model.filter = text
            await model.waitUntilSettled()
            XCTAssertTrue(functions(model.items).contains(wanted), text)
        }

        model.filter = "no such function"
        await model.waitUntilSettled()
        XCTAssertTrue(model.items.isEmpty)
        XCTAssertTrue(model.isListed)

        let target = try XCTUnwrap(content.rows.last { $0.calls & SwiftCallShow.proven.bit == 0 })
        model.show = .proven
        model.typeFilter = "No.Such.Type"
        await model.waitUntilSettled()
        let reveals = model.reveals
        model.reveal(target.id)
        await model.waitUntilSettled()
        XCTAssertEqual(model.filter, "")
        XCTAssertEqual(model.show, .all)
        XCTAssertNil(model.typeFilter)
        XCTAssertEqual(model.selection, target.id)
        XCTAssertEqual(model.reveals, reveals + 1)
        XCTAssertTrue(functions(model.items).contains(target.id))

        // The type alone, as a type card asks for it.
        let type = try XCTUnwrap(content.rows.compactMap(\.types.first).first)
        model.typeFilter = type
        await model.waitUntilSettled()
        XCTAssertEqual(Set(functions(model.items)), Set(content.rows.filter { $0.types.contains(type) }.map(\.id)))
    }

    @MainActor
    func testAHeaderFoldsItsGroupAndALinkOpensItAgain() async throws {
        let read = try read("closures-o")
        let model = await model(read)
        let group = try XCTUnwrap(model.content?.groups.first)
        let inside = try XCTUnwrap(model.content).rows[group.rows].map(\.id)
        let selected = model.selection
        model.choose(.group(group.id))
        await model.waitUntilSettled()
        XCTAssertEqual(model.items.first?.isCollapsed, true)
        XCTAssertTrue(Set(functions(model.items)).isDisjoint(with: inside))
        XCTAssertEqual(model.selection, selected)
        model.reveal(try XCTUnwrap(inside.last))
        await model.waitUntilSettled()
        XCTAssertTrue(Set(functions(model.items)).isSuperset(of: inside))
    }

    @MainActor
    func testALinkAskedForBeforeTheTablesAreJoinedIsKept() async throws {
        let read = try read("closures-o")
        let target = try XCTUnwrap(read.names.addresses.last)
        let model = SwiftFunctionsModel()
        model.reveal(target)
        await model.load(names: nil, calls: nil)
        await model.load(names: read.names, calls: nil)
        await model.waitUntilSettled()
        XCTAssertEqual(model.selection, target)
        XCTAssertNil(model.detail?.blocks, "Calls that are not read are not an empty list")
        await model.load(names: read.names, calls: read.calls)
        await model.waitUntilSettled()
        XCTAssertEqual(model.selection, target)
        XCTAssertNotNil(model.detail?.blocks)

        // A function that only its calls name has no row until they are read, and a link to it still shows it.
        let unlisted = try XCTUnwrap(read.calls.calls.map(\.function).first { read.names[$0] == nil })
        await model.load(names: read.names, calls: nil)
        model.reveal(unlisted)
        await model.waitUntilSettled()
        XCTAssertEqual(model.selection, unlisted)
        XCTAssertEqual(model.detail?.listed, ["No function table lists it."])
    }

    func testALikelyReadingStandsApartFromWhatIsUnknown() throws {
        var seen = 0, open = 0
        for image in ["origins-macos11", "moved-o", "stacks-onone", "passing-o"] {
            let read = try read(image)
            for call in read.calls.calls {
                let block = SwiftFunctionDetail.block(call, names: read.names)
                guard let likely = call.likely else {
                    XCTAssertNil(block.likelyTitle)
                    XCTAssertTrue(block.likely.isEmpty)
                    continue
                }
                seen += 1
                XCTAssertEqual(block.state, "Unknown")
                // Only a reading that says something under its assumption is called likely.
                let assumption = try XCTUnwrap(SwiftCallWords.assumption(likely.by))
                let isUnknown = block.likely.first?.text == "Unknown"
                XCTAssertEqual(block.likelyTitle, isUnknown ? "If \(assumption):" : "Likely, if \(assumption):")
                if isUnknown { open += 1 }
                XCTAssertFalse(block.likely.contains { $0.text.contains("Proven") })
                XCTAssertFalse(block.lines.contains { $0.text.contains("Likely") })
                XCTAssertFalse(block.likely.isEmpty)
            }
        }
        XCTAssertGreaterThan(seen, 4)
        XCTAssertGreaterThan(open, 0)
        XCTAssertGreaterThan(seen, open)
    }

    func testAProvenRowSaysItsTableAndAnOpenListSaysWhy() throws {
        var call = SwiftSlotCalls.Call(address: 0x100, function: 0x80, form: "blr")
        call.state = "proven"
        call.table = "class"
        call.offset = 0x58
        call.targets = ["0x200", "_symbol"]
        call.closed = false
        call.openReason = "exportedClass"
        call.errorTested = true
        call.errorCleared = true
        let names = try read("closures-o").names
        let block = SwiftFunctionDetail.block(call, names: names)
        XCTAssertEqual(block.state, "Proven · class table +0x58")
        XCTAssertEqual(block.lines.map(\.text), [
            "Calls one of:", "0x200", "_symbol",
            "This list may be incomplete: a class of this family is exported, so another image can subclass it.",
            "The caller tests for a thrown error here.", "The caller clears the error register here."])
        XCTAssertNil(block.lines[1].target, "An address that no table lists is no link")

        call.state = "unknown"
        call.reason = "a code of tomorrow"
        XCTAssertTrue(SwiftFunctionDetail.block(call, names: names).lines.contains {
            $0.text == "Why: A code of tomorrow."
        }, "A code without a sentence is shown as the code")
    }

    func testAnOperationAndItsTypeAreClaimedOnlyWhereTheyAreProven() throws {
        let names = try read("closures-o").names
        func lines(_ call: SwiftSlotCalls.Call) -> [String] {
            SwiftFunctionDetail.block(call, names: names).lines.map(\.text)
        }
        var indicated = SwiftSlotCalls.Call(address: 0x100, function: 0x80, form: "blr")
        indicated.state = "indicated"
        indicated.table = "valueWitness"
        indicated.role = "destroy"
        indicated.metadataFrom = .init(root: "result")
        indicated.metadataAt = 0xf0
        XCTAssertEqual(lines(indicated), ["If it is one, it destroys a value.",
                                          "Its type would come from the result of the call at 0xf0."])

        var proven = indicated
        proven.state = "convention"
        proven.role = nil
        proven.metadataFrom = nil
        proven.metadataAt = nil
        proven.convention = .init(role: "initializeWithCopy", origin: "typeParameter", register: 2,
                                  metadataFrom: .init(root: "argument", register: 20, loads: [16]), kept: [])
        XCTAssertEqual(lines(proven), ["It copies a value into new memory.",
                                       "Its type comes from data behind the value in x20 when the function starts."])

        proven.targets = ["0x200"]
        proven.closed = false
        proven.openReason = "candidateUnknown"
        XCTAssertEqual(lines(proven).prefix(3), ["Calls one of:", "0x200",
            "This list may be incomplete: not every function that can stand here is known."],
                       "What is said of the list stands at the list")

        var pair = SwiftSlotCalls.Call(address: 0x100, function: 0x80, form: "blr")
        pair.state = "function"
        pair.pair = "loaded"
        XCTAssertEqual(lines(pair), ["The function and its context are loaded side by side from memory."])
    }

    func testHowACallIsSignedSaysWhoChecksThePointer() throws {
        let names = try read("closures-o").names
        func line(_ form: String) -> String? {
            var call = SwiftSlotCalls.Call(address: 0x100, function: 0x80, form: form)
            call.signed = .init(key: "IA", constant: 0, address: false)
            return SwiftFunctionDetail.block(call, names: names).lines.last?.text
        }
        XCTAssertEqual(line("blraaz"), "The branch checks the signature with key IA and a zero modifier.")
        XCTAssertEqual(line("blr"), "The pointer was checked before the branch with key IA and a zero modifier.")
        XCTAssertEqual(line("br"), line("blr"))
    }

    /// The codes of every committed call document of the repository.
    func testEveryCodeOfTheFixturesHasASentence() throws {
        var missing: Set<String> = []
        var checked = 0
        func need(_ sentence: String?, _ what: String) {
            checked += 1
            if sentence == nil { missing.insert(what) }
        }
        func check(_ row: [String: Any]) {
            if let code = row["state"] as? String { need(SwiftCallWords.state(code), "state \(code)") }
            if let code = row["reason"] as? String { need(SwiftCallWords.reason(code), "reason \(code)") }
            if let code = row["openReason"] as? String {
                need(SwiftCallWords.openReason(code), "openReason \(code)")
                if code == "notInternal", let number = row["openDetail"] as? NSNumber {
                    need(SwiftCallWords.condition(number.uint64Value), "condition \(number)")
                }
            }
            let convention = row["convention"] as? [String: Any]
            for code in [row["role"], convention?["role"]].compactMap({ $0 as? String }) {
                need(SwiftCallWords.operation(code), "role \(code)")
            }
            if let code = row["table"] as? String { need(SwiftCallWords.table(code), "table \(code)") }
            if let refusal = row["refusal"] as? [String: Any], let code = refusal["by"] as? String {
                need(SwiftCallWords.refusal(code), "refusal \(code)")
                if let number = refusal["condition"] as? NSNumber {
                    need(SwiftCallWords.condition(number.uint64Value), "condition \(number)")
                }
            }
            if let likely = row["likely"] as? [String: Any] {
                if let code = likely["assumption"] as? String {
                    need(SwiftCallWords.assumption(code), "assumption \(code)")
                }
                check(likely)
            }
        }
        let folder = fixtures.appendingPathComponent("expected")
        for file in try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        where file.pathExtension == "json" {
            let document = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
            for row in try XCTUnwrap(document["calls"] as? [[String: Any]]) { check(row) }
        }
        XCTAssertGreaterThan(checked, 1_000)
        XCTAssertEqual(missing, [])
        XCTAssertNotNil(SwiftCallWords.assumption(SwiftLikely.assumption))
        XCTAssertNotNil(SwiftCallWords.assumption(SwiftLikely.tailAssumption))
        XCTAssertNotNil(SwiftCallWords.assumption(SwiftLikely.spillAssumption))
        XCTAssertNotNil(SwiftCallWords.assumption(SwiftLikely.storeAssumption))
    }

    @MainActor
    func testSixtyThousandRowsAreJoinedAndFilteredOffTheMainThread() async throws {
        let small = try read("closures-o")
        var map = small.map
        map.protocols = []
        map.conformances = []
        map.asyncEntries = []
        map.asyncReturns = []
        map.asyncContinuations = []
        map.types = (0..<600).map { number in
            var type = SwiftFunctionMap.NominalType(address: UInt64(0x10_0000 + number * 16), kind: "class",
                                                    name: "Shop.Type\(number)")
            type.methods = (0..<100).map { index in
                var method = SwiftFunctionMap.Method(index: index, address: UInt64(index))
                method.function = .init(function: UInt64(0x100_0000 + (number * 100 + index) * 4))
                return method
            }
            return type
        }
        var calls = SwiftSlotCalls(image: small.calls.image)
        calls.calls = (0..<60_000).filter { $0 % 10 == 0 }.map {
            var call = SwiftSlotCalls.Call(address: UInt64(0x800_0000 + $0 * 4),
                                           function: UInt64(0x100_0000 + $0 * 4), form: "blr")
            call.state = "proven"
            return call
        }
        var metadata = try SwiftFunctionMapReader().readWithMetadata(
            [UInt8](Data(contentsOf: fixtures.appendingPathComponent("images/closures-o.macho")))).metadata
        metadata.types = []
        metadata.conformances = []
        let model = SwiftFunctionsModel()
        var start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        await model.load(names: SwiftFunctionNames(map, metadata), calls: calls)
        await model.waitUntilSettled()
        let joined = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
        XCTAssertEqual(model.items.count, 60_600)

        start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        // Keys typed one after the other: only the last search arrives.
        model.filter = "shop.type59"
        model.filter = "shop.type599"
        XCTAssertEqual(model.items.count, 60_600, "The list changes in one step, after the search")
        await model.waitUntilSettled()
        XCTAssertEqual(functions(model.items).count, 100)
        model.show = .proven
        await model.waitUntilSettled()
        XCTAssertEqual(functions(model.items).count, 10)
        let searched = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
        print("60,000 rows: main thread \(joined) s to join, \(searched) s to search")
        // Building the names is the caller's, on this thread here; the session does it off the main actor.
        XCTAssertLessThan(searched, 0.25)
    }

    // MARK: Pictures

    /// Lays the whole window out without ever ordering it on screen. PNG files are written only when
    /// `AIRS_SWIFT_FUNCTIONS_RENDERS` names a folder.
    @MainActor
    func testEveryStateLaysOutWithoutAWindowOnScreen() async throws {
        let output = ProcessInfo.processInfo.environment["AIRS_SWIFT_FUNCTIONS_RENDERS"]
            .map { URL(fileURLWithPath: $0, isDirectory: true) }
        if let output { try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true) }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("swift-functions-\(UUID())")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        let read = try read("origins-macos11")
        let library = try self.read("callers-o")
        let store = AIRSTheme.makeStore()
        let audit = AuditWorkspace(recents: SettingsReviewRecents(), supportRoot: root, preferences: .standard)
        let entitlements = EntitlementsWorkspace(
            library: EntitlementReportLibrary(root: root.appendingPathComponent("reports")),
            batchHistory: EntitlementBatchHistory(root: root.appendingPathComponent("history")),
            recovery: EntitlementBatchRecovery(root: root.appendingPathComponent("recovery")),
            inspectionLibrary: InspectionLibrary(root: root.appendingPathComponent("inspection")))
        let fileOpen = AIRSFileOpen(hasModal: { false },
            projectStore: InspectionProjectStore(root: root.appendingPathComponent("projects")))

        let likely = try XCTUnwrap(read.calls.calls.first { $0.likely != nil }).function
        let indicated = try XCTUnwrap(read.calls.calls.first { $0.state == "function" && !$0.targets.isEmpty }
            ?? read.calls.calls.first { $0.state == "function" }).function
        // A function whose first call is proven and has targets, so that the picture shows their links.
        let first = Dictionary(grouping: library.calls.calls, by: \.function).compactMapValues(\.first)
        let proven = try XCTUnwrap(first.values.filter { $0.state == "proven" && $0.targets.count > 1 }
            .map(\.function).min())

        let operation = try XCTUnwrap(library.calls.calls.first { $0.convention != nil }).function
        let receivers = try self.read("receivers-o"), stacks = try self.read("stacks-onone")
        let shared = try XCTUnwrap(receivers.calls.calls.first { !$0.ways.isEmpty }).function
        let spilled = try XCTUnwrap(stacks.calls.calls.first { $0.likely?.by == SwiftLikely.spillAssumption }).function

        func session(_ read: Read?, _ calls: SwiftLoad<SwiftSlotCalls> = .notRead, _ route: UInt64? = nil,
                     _ change: (SwiftSession) -> Void = { _ in }) -> SwiftSession {
            let session = SwiftSession()
            if let read {
                session.fileName = "Sample.app"
                session.architecture = "arm64"
                session.functions = .read((read.map, read.names))
                session.calls = calls
                session.route = route.map { .function($0) }
            }
            change(session)
            return session
        }
        let pages: [(String, SwiftSession)] = [
            ("no-file", session(nil)),
            ("calls-read-likely", session(read, .read(read.calls), likely)),
            ("calls-read-function-value", session(read, .read(read.calls), indicated)),
            ("calls-read-proven", session(library, .read(library.calls), proven)),
            ("calls-read-value-table", session(library, .read(library.calls), operation)),
            ("calls-read-ways", session(receivers, .read(receivers.calls), shared)),
            ("calls-read-kept-table", session(stacks, .read(stacks.calls), spilled)),
            ("calls-not-read", session(read, .notRead, likely)),
            ("calls-reading", session(read, .reading(.init(step: "following the functions", done: 300, total: 900)),
                                      likely)),
            ("calls-reading-no-total", session(read, .reading(nil), likely)),
            ("calls-waiting", session(read, .waiting, likely) { $0.running = .views }),
            ("calls-refused", session(read, .failed("The input is too large for this reader."), likely)),
            ("calls-cancelled", session(read, .cancelled, likely)),
            ("type-filter", session(read, .read(read.calls)) {
                $0.typeFilter = read.names.addresses.lazy.compactMap { read.names.places($0).first?.typeName }.first
            }),
            ("tables-reading", session(read) { $0.functions = .reading(nil) }),
            ("tables-refused", session(read) { $0.functions = .failed("The input is not a Mach-O file.") }),
            ("saved-report", session(read) { $0.functions = .unavailable("saved"); $0.isSaved = true }),
            ("no-function", session(read) {
                var map = read.map
                map.types = []; map.protocols = []; map.conformances = []
                map.asyncEntries = []; map.asyncReturns = []; map.asyncContinuations = []
                var metadata = SwiftMetadataDocument(image: map.image)
                metadata.types = []
                $0.functions = .read((map, SwiftFunctionNames(map, metadata)))
            })
        ]
        let size = NSSize(width: 1200, height: 800)
        for dark in [false, true] {
            for (name, session) in pages {
                let route = session.route
                session.route = route
                let navigation = AIRSNavigation()
                navigation.show(.swiftFunctions)
                // The shell's own session is a constant, so the page takes the prepared states.
                copy(session, into: navigation.swiftSession)
                let view = AIRSWindowView(audit: audit, entitlements: entitlements, navigation: navigation,
                                          fileOpen: fileOpen)
                    .lumenMetrics(.standard)
                    .lumenPaletteRoot(store: store, windowChrome: false)
                    .preferredColorScheme(dark ? .dark : .light)
                    .background(Color(nsColor: .windowBackgroundColor))
                let label = "\(name)-\(dark ? "dark" : "light")"
                try await render(view, size: size, dark: dark, to: output?.appendingPathComponent(label + ".png")) {
                    XCTAssertLessThanOrEqual($0.fittingSize.width, size.width + 1, label)
                    XCTAssertLessThanOrEqual($0.fittingSize.height, size.height + 1, label)
                }
                if route != nil { XCTAssertNil(navigation.swiftSession.route, label) }
                session.route = route
            }
        }

        // What the window holds no state for: a search without a match, and a folded group.
        let searched = await model(read)
        searched.filter = "no such function"
        await searched.waitUntilSettled()
        let folded = await model(read)
        folded.choose(folded.content.map { .group($0.groups[0].id) })
        await folded.waitUntilSettled()
        for (name, model) in [("filter-empty", searched), ("group-folded", folded)] {
            let view = SwiftFunctionsView(session: session(read, .read(read.calls)), model: model)
                .lumenMetrics(.standard)
                .lumenPaletteRoot(store: store, windowChrome: false)
                .background(Color(nsColor: .windowBackgroundColor))
            try await render(view, size: NSSize(width: 980, height: 750), dark: false,
                             to: output?.appendingPathComponent(name + "-light.png")) { _ in }
        }
        XCTAssertEqual(store.unknownTokens, [], "Every colour the page asks for is registered")
    }

    @MainActor
    private func copy(_ from: SwiftSession, into session: SwiftSession) {
        session.fileName = from.fileName
        session.architecture = from.architecture
        session.isSaved = from.isSaved
        session.functions = from.functions
        session.calls = from.calls
        session.route = from.route
        session.typeFilter = from.typeFilter
        session.running = from.running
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
        for _ in 0..<6 {
            host.layoutSubtreeIfNeeded()
            try await Task.sleep(nanoseconds: 80_000_000)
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
