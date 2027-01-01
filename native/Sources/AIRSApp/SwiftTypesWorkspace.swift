import AppKit
import Observation
import AIRSCore

enum SwiftTypesExport: Sendable {
    case interface, evidence
    var suffix: String { self == .interface ? ".swiftinterface.txt" : ".swift-metadata.json" }
}

@Observable @MainActor
final class SwiftTypesWorkspace {
    private(set) var content: SwiftTypesContent?
    private(set) var groups: [SwiftTypesGroup] = [] {
        didSet {
            // One module needs no header.
            let titled = groups.count > 1
            lines = SwiftSectionLines(groups.map { (titled ? $0.title : nil, $0.rows) }, lines.version + 1)
        }
    }
    /// The modules' names and entries as the list numbers them.
    private(set) var lines = SwiftSectionLines<SwiftTypesRow>([], 0)
    private(set) var detail: SwiftTypesDetail?
    /// Grows when the page itself chose the selection, which the list then scrolls to.
    private(set) var reveals = 0
    var filter = "" { didSet { refreshList() } }
    var kind = SwiftTypesKind.all { didSet { refreshList() } }
    var names = SwiftNameStyle.Choice.short { didSet { refreshDetail() } }
    var selection: String? { didSet { refreshDetail() } }

    /// The file and its document. This page reads no file itself.
    let session: SwiftSession

    var interface: SwiftInterface? { content?.interface }
    var fileName: String? { content?.url.lastPathComponent }
    var architecture: String? { content?.architecture }
    var choices: [String] { content?.choices ?? [] }
    var isSaved: Bool { content?.isSaved ?? false }
    var visibleRows: [SwiftTypesRow] { groups.flatMap(\.rows) }
    /// A file job: opening or exporting. Filtering, selecting and reading another document are not.
    var isBusy: Bool { session.isBusy }
    var isExporting: Bool { session.isExporting }
    var canCancel: Bool { session.isOpening }
    var status: String { session.status }
    var errorMessage: String? {
        get { session.errorMessage }
        set { session.errorMessage = newValue }
    }
    var projectInputs: () -> [URL] {
        get { session.projectInputs }
        set { session.projectInputs = newValue }
    }

    private var listTask: Task<Void, Never>?
    private var detailTask: Task<Void, Never>?
    private var generation = 0
    private var listKey: ListKey?
    private var detailKey: DetailKey?

    private struct ListKey: Equatable { let generation: Int; let filter: String; let kind: SwiftTypesKind }
    private struct DetailKey: Equatable { let generation: Int; let selection: String?; let names: SwiftNameStyle.Choice }

    init(session: SwiftSession? = nil) {
        self.session = session ?? SwiftSession()
        self.session.prepareTypes = { [weak self] document, url, choices, isSaved in
            try await self?.prepare(document, url: url, choices: choices, isSaved: isSaved)
        }
    }

    // MARK: Jobs of the session

    func chooseInput() { session.chooseInput() }
    func chooseSaved() { session.chooseSaved() }
    func open(_ url: URL) { session.open(url) }
    func choose(architecture: String) { session.choose(architecture: architecture) }
    func openSaved(_ url: URL) { session.openSaved(url) }
    func adopt(_ document: SwiftMetadataDocument, from url: URL) { session.adopt(document, from: url) }

    /// Makes the list and the first declaration off the main thread. The returned step changes everything at once.
    private func prepare(_ document: SwiftMetadataDocument, url: URL, choices: [String],
                         isSaved: Bool) async throws -> () -> Void {
        let worker = Task.detached(priority: .userInitiated) {
            try SwiftTypesContent(document, url: url, choices: choices, isSaved: isSaved,
                                  check: { try Task.checkCancellation() })
        }
        let next = try await withTaskCancellationHandler { try await worker.value } onCancel: { worker.cancel() }
        let sameFile = content?.url == next.url
        let filter = sameFile ? self.filter : ""
        let kind = sameFile ? self.kind : .all
        let names = self.names
        let previousName = sameFile ? detail?.fullName : nil
        let (list, chosen, first) = await Task.detached(priority: .userInitiated) {
            let list = SwiftTypesGroup.make(next.interface, filter: filter, kind: kind)
            let kept = previousName.flatMap { next.interface.entry(named: $0)?.id }
            let chosen = kept ?? list.first?.rows.first?.id
            let first = chosen.flatMap(next.entry).map { SwiftTypesDetail(next.interface, $0, names: names) }
            return (list, chosen, first)
        }.value
        return { [self] in
            generation += 1
            content = next; groups = list; detail = first
            listKey = ListKey(generation: generation, filter: filter, kind: kind)
            detailKey = DetailKey(generation: generation, selection: chosen, names: names)
            self.filter = filter; self.kind = kind; selection = chosen
            reveals += 1
            session.report(next.summary)
        }
    }

    // MARK: List and selection

    private func refreshList() {
        guard let content else { return }
        let key = ListKey(generation: generation, filter: filter, kind: kind)
        guard key != listKey else { return }
        listKey = key
        listTask?.cancel()
        listTask = Task { [self] in
            let list = await Task.detached(priority: .userInitiated) {
                SwiftTypesGroup.make(content.interface, filter: key.filter, kind: key.kind)
            }.value
            guard key == listKey else { return }
            groups = list
            // A selection the list still shows stays; with nothing shown the last declaration stays too.
            if !list.contains(where: { $0.rows.contains { $0.id == selection } }), let first = list.first?.rows.first {
                selection = first.id
            }
        }
    }

    private func refreshDetail() {
        guard let content else { return }
        let key = DetailKey(generation: generation, selection: selection, names: names)
        guard key != detailKey else { return }
        detailKey = key
        detailTask?.cancel()
        guard let entry = selection.flatMap(content.entry) else { detail = nil; return }
        detailTask = Task { [self] in
            // The previous declaration stays on the page until this one is there.
            let next = await Task.detached(priority: .userInitiated) {
                SwiftTypesDetail(content.interface, entry, names: key.names)
            }.value
            guard key == detailKey else { return }
            detail = next
        }
    }

    /// A link of an outline. The filter is lifted when it would hide the type that was asked for.
    func select(linked id: String) {
        if !visibleRows.contains(where: { $0.id == id }) { kind = .all; filter = "" }
        selection = id
        let list = listTask
        Task { [self] in
            await list?.value
            if selection == id { reveals += 1 }
        }
    }

    /// The type a link names, by its full name.
    func select(named name: String) {
        if let id = content?.interface.entry(named: name)?.id { select(linked: id) }
    }

    // MARK: Cancellation and quitting

    func cancel() { session.cancelOpening() }

    /// False when an export that was running could not be written.
    func finishBeforeQuit() async -> Bool { await session.finishBeforeQuit() }

    func resumeAfterCancelledQuit() { session.resumeAfterCancelledQuit() }

    func waitUntilSettled() async {
        await session.waitUntilSettled()
        await waitUntilShown()
    }

    /// The list and the declaration alone, while another document may still be read.
    func waitUntilShown() async {
        await listTask?.value
        await detailTask?.value
    }

    // MARK: Export

    func exportName(_ format: SwiftTypesExport) -> String { session.exportName(format.suffix) }

    func chooseExport(_ format: SwiftTypesExport) {
        guard let content else { return }
        let name = content.url.lastPathComponent, names = names
        session.export({ try Self.data(format, content, name: name, names: names) }, suggested: exportName(format))
    }

    func export(_ format: SwiftTypesExport, to url: URL) throws {
        guard let content else { return }
        let name = content.url.lastPathComponent, names = names
        try session.export({ try Self.data(format, content, name: name, names: names) }, to: url)
    }

    private nonisolated static func data(_ format: SwiftTypesExport, _ content: SwiftTypesContent,
                                         name: String, names: SwiftNameStyle.Choice) throws -> Data {
        format == .evidence ? content.interface.document.canonicalData()
            : Data(try content.interface.text(of: name, names: names).utf8)
    }
}

/// An export never replaces an input and never writes inside a selected app or the project store.
enum ExportDestination {
    static func validate(_ url: URL, protecting sources: [URL]) throws {
        let dest = url.resolvingSymlinksInPath().standardizedFileURL
        for source in sources {
            let src = source.resolvingSymlinksInPath().standardizedFileURL
            let sourceAttributes = try? FileManager.default.attributesOfItem(atPath: src.path)
            let destAttributes = try? FileManager.default.attributesOfItem(atPath: dest.path)
            let sameInode = sourceAttributes?[.systemFileNumber] as? NSNumber == destAttributes?[.systemFileNumber] as? NSNumber && sourceAttributes?[.systemNumber] as? NSNumber == destAttributes?[.systemNumber] as? NSNumber && sourceAttributes != nil && destAttributes != nil
            let aliased = PathContainment.isSameOrInside(url, source)
            if dest == src || dest.path.hasPrefix(src.path + "/") || sameInode || aliased {
                throw EngineError.configuration("Export cannot replace an input or write inside the selected app or the project store.")
            }
        }
    }
}
