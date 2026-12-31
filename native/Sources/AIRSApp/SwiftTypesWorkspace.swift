import AppKit
import Observation
import AIRSCore

/// What the page takes from a file. A test replaces it to hold a job.
struct SwiftTypesReader: Sendable {
    var architectures: @Sendable (URL) async throws -> [String]
    var read: @Sendable (URL, String?) async throws -> SwiftMetadataDocument

    static let live = SwiftTypesReader(
        architectures: { try SwiftMetadataFile.slices(at: $0).map(\.architecture) },
        read: { try SwiftMetadataFile.read($0, architecture: $1).document })
}

enum SwiftTypesExport: Sendable {
    case interface, evidence
    var suffix: String { self == .interface ? ".swiftinterface.txt" : ".swift-metadata.json" }
}

@Observable @MainActor
final class SwiftTypesWorkspace {
    nonisolated static let maximumSavedBytes = 268_435_456

    private(set) var content: SwiftTypesContent?
    private(set) var groups: [SwiftTypesGroup] = []
    private(set) var detail: SwiftTypesDetail?
    /// Grows when the page itself chose the selection, which the list then scrolls to.
    private(set) var reveals = 0
    /// A file job: reading, opening saved evidence or exporting. Filtering and selecting are not jobs.
    private(set) var isBusy = false
    private(set) var isExporting = false
    private(set) var status = "Open a Swift app, framework binary or library."
    var errorMessage: String?
    var filter = "" { didSet { refreshList() } }
    var kind = SwiftTypesKind.all { didSet { refreshList() } }
    var names = SwiftNameStyle.Choice.short { didSet { refreshDetail() } }
    var selection: String? { didSet { refreshDetail() } }

    var interface: SwiftInterface? { content?.interface }
    var fileName: String? { content?.url.lastPathComponent }
    var architecture: String? { content?.architecture }
    var choices: [String] { content?.choices ?? [] }
    var isSaved: Bool { content?.isSaved ?? false }
    var visibleRows: [SwiftTypesRow] { groups.flatMap(\.rows) }
    var canCancel: Bool { isBusy && !isExporting }

    private let reader: SwiftTypesReader
    private var task: Task<Void, Never>?
    private var listTask: Task<Void, Never>?
    private var detailTask: Task<Void, Never>?
    private var revision = UUID()
    private var generation = 0
    private var listKey: ListKey?
    private var detailKey: DetailKey?
    private var protectedInputs: [URL] = []
    /// The project store and what was imported into it. An export never replaces these either.
    var projectInputs: () -> [URL] = { [] }
    private var quitting = false
    private var exportFailed = false

    private struct ListKey: Equatable { let generation: Int; let filter: String; let kind: SwiftTypesKind }
    private struct DetailKey: Equatable { let generation: Int; let selection: String?; let names: SwiftNameStyle.Choice }
    private struct Loaded: Sendable {
        let document: SwiftMetadataDocument
        let choices: [String]
        let isSaved: Bool
    }

    init(reader: SwiftTypesReader = .live) { self.reader = reader }

    // MARK: Jobs

    func chooseInput() {
        guard !isBusy, !quitting else { return }
        let panel = NSOpenPanel(); panel.title = "Swift Types Input"; panel.canChooseDirectories = true
        panel.canChooseFiles = true; panel.allowsMultipleSelection = false; panel.treatsFilePackagesAsDirectories = false
        if panel.runModal() == .OK, let url = panel.url { open(url) }
    }

    func chooseSaved() {
        guard !isBusy, !quitting else { return }
        let panel = NSOpenPanel(); panel.title = "Open Saved Swift Types Evidence"; panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.json]
        if panel.runModal() == .OK, let url = panel.url { openSaved(url) }
    }

    func open(_ url: URL) { read(url, architecture: nil) }

    func choose(architecture: String) {
        guard let content, !content.isSaved, architecture != content.architecture else { return }
        read(content.url, architecture: architecture)
    }

    private func read(_ url: URL, architecture requested: String?) {
        let reader = reader
        start("Reading \(url.lastPathComponent)…", url: url, unavailable: "Not read.") {
            let access = url.startAccessingSecurityScopedResource()
            defer { if access { url.stopAccessingSecurityScopedResource() } }
            let found = Set(try await reader.architectures(url))
            // arm64 comes first, so it is the one read when a file has both.
            let choices = ["arm64", "arm64e"].filter(found.contains)
            try Task.checkCancellation()
            // With no ARM64 slice the reader is still asked, so that the sentence of the refusal is its own.
            let document = try await reader.read(url, requested ?? choices.first)
            return Loaded(document: document, choices: choices, isSaved: false)
        }
    }

    func openSaved(_ url: URL) {
        start("Opening saved evidence…", url: url, unavailable: "Saved evidence not opened.") {
            let access = url.startAccessingSecurityScopedResource()
            defer { if access { url.stopAccessingSecurityScopedResource() } }
            let data = try ReportFiles.readBounded(url, limit: Self.maximumSavedBytes)
            try Task.checkCancellation()
            return Loaded(document: try SwiftMetadataDocument.decode(data), choices: [], isSaved: true)
        }
    }

    /// Saved evidence that the file-open owner has already decoded and admitted.
    func adopt(_ document: SwiftMetadataDocument, from url: URL) {
        start("Opening saved evidence…", url: url, unavailable: "Saved evidence not opened.") {
            Loaded(document: document, choices: [], isSaved: true)
        }
    }

    private func start(_ message: String, url: URL, unavailable: String,
                       load: @escaping @Sendable () async throws -> Loaded) {
        guard !isBusy, !quitting else { return }
        let id = UUID(); revision = id; isBusy = true; errorMessage = nil; status = message
        task = Task { [self] in
            defer { isBusy = false; task = nil }
            do {
                let worker = Task.detached(priority: .userInitiated) {
                    let loaded = try await load()
                    try Task.checkCancellation()
                    return try SwiftTypesContent(loaded.document, url: url, choices: loaded.choices,
                                                 isSaved: loaded.isSaved, check: { try Task.checkCancellation() })
                }
                let next = try await withTaskCancellationHandler { try await worker.value } onCancel: { worker.cancel() }
                try Task.checkCancellation()
                guard revision == id, !quitting else { return settleDropped() }
                await show(next, job: id)
            } catch is CancellationError { settleDropped() }
            catch {
                guard revision == id else { return settleDropped() }
                status = unavailable
                errorMessage = error.localizedDescription
            }
        }
    }

    private func settleDropped() {
        status = content == nil ? "Cancelled." : "Cancelled. The previous types are still shown."
    }

    /// Makes the list and the first declaration off the main thread and then changes everything at once.
    private func show(_ next: SwiftTypesContent, job: UUID) async {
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
        guard revision == job, !quitting else { return settleDropped() }
        generation += 1
        content = next; groups = list; detail = first
        listKey = ListKey(generation: generation, filter: filter, kind: kind)
        detailKey = DetailKey(generation: generation, selection: chosen, names: names)
        protectedInputs = [next.url]
        self.filter = filter; self.kind = kind; selection = chosen
        reveals += 1
        status = next.summary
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

    // MARK: Cancellation and quitting

    func cancel() {
        guard canCancel else { return }
        revision = UUID(); status = "Cancelling…"; task?.cancel()
    }

    /// False when an export that was running could not be written.
    func finishBeforeQuit() async -> Bool {
        quitting = true; exportFailed = false
        let exporting = isExporting
        cancel()
        await task?.value
        return !(exporting && exportFailed)
    }

    func resumeAfterCancelledQuit() { quitting = false }

    func waitUntilSettled() async {
        await task?.value
        await listTask?.value
        await detailTask?.value
    }

    // MARK: Export

    func exportName(_ format: SwiftTypesExport) -> String {
        var name = content?.url.lastPathComponent ?? "types"
        if content?.isSaved == true, name.hasSuffix(SwiftTypesExport.evidence.suffix) {
            name.removeLast(SwiftTypesExport.evidence.suffix.count)
        } else {
            name = (name as NSString).deletingPathExtension
        }
        return name + format.suffix
    }

    func chooseExport(_ format: SwiftTypesExport) {
        guard content != nil, !isBusy, !quitting else { return }
        let panel = NSSavePanel(); panel.nameFieldStringValue = exportName(format)
        if panel.runModal() == .OK, let url = panel.url {
            do { try export(format, to: url) }
            catch { errorMessage = error.localizedDescription }
        }
    }

    /// Refuses the destination at once; the text is made and written off the main thread.
    func export(_ format: SwiftTypesExport, to url: URL) throws {
        guard let content, !isBusy, !quitting else { return }
        try ExportDestination.validate(url, protecting: protectedInputs + projectInputs())
        isBusy = true; isExporting = true; errorMessage = nil; status = "Exporting…"
        let name = content.url.lastPathComponent, names = names
        task = Task { [self] in
            defer { isBusy = false; isExporting = false; task = nil }
            do {
                try await Task.detached(priority: .userInitiated) {
                    let data = format == .evidence ? content.interface.document.canonicalData()
                        : Data(try content.interface.text(of: name, names: names).utf8)
                    try data.write(to: url, options: .atomic)
                }.value
                status = "Exported \(url.lastPathComponent)."
            } catch { exportFailed = true; errorMessage = error.localizedDescription; status = "Export failed." }
        }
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
