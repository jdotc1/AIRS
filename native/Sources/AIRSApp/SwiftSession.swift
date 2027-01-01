import AppKit
import Observation
import AIRSCore

/// The one open Swift file: its slice and every document read from it. The bytes are read once. Reader
/// jobs run one at a time off the main thread, and the result of a job of an earlier file is dropped.
@Observable @MainActor
final class SwiftSession {
    nonisolated static let maximumSavedBytes = 268_435_456

    var fileName: String?
    var architecture: String?
    var choices: [String] = []
    /// The open file is a saved Types report, so nothing else can be read.
    var isSaved = false
    var types: SwiftLoad<SwiftMetadataDocument> = .notRead
    var functions: SwiftLoad<(SwiftFunctionMap, SwiftFunctionNames)> = .notRead
    var calls: SwiftLoad<SwiftSlotCalls> = .notRead
    var views: SwiftLoad<SwiftViewTrees> = .notRead
    var data: SwiftLoad<SwiftStaticData> = .notRead
    /// Where a followed link leads. The page that selects the target sets it back to nil.
    var route: SwiftRoute?
    /// The full name of the type whose functions alone were asked for.
    var typeFilter: String?
    var canGoBack = false
    /// The reader job in front. The others wait for it.
    var running: SwiftDocumentKind?
    /// The slice the documents of the open file are read from. Nil without a file, for saved evidence and
    /// while another file opens.
    var slice: SwiftImageSlice? { isOpening ? nil : image }

    /// The file is being opened. With an export, this is all that holds back the rest of the app.
    private(set) var isOpening = false
    private(set) var isExporting = false
    private(set) var status = "Open a Swift app, framework binary or library."
    var errorMessage: String?
    /// True while the window asks whether another file may stop the read that runs.
    var asksToStop = false

    let reader: SwiftSessionReader
    /// The Types page: it prepares what it shows off the main thread and hands back the change to make.
    @ObservationIgnored var prepareTypes: ((SwiftMetadataDocument, URL, [String], Bool) async throws -> (() -> Void)?)?
    /// Shows the page a link leads to.
    @ObservationIgnored var showRoute: ((SwiftRoute) -> Void)?
    /// Shows the Functions page.
    @ObservationIgnored var onFunctions: (() -> Void)?
    /// The project store and what was imported into it. An export never replaces these either.
    @ObservationIgnored var projectInputs: () -> [URL] = { [] }

    private(set) var input: URL?
    private var image: SwiftImageSlice?
    @ObservationIgnored private var queue: [SwiftDocumentKind] = []
    @ObservationIgnored private var jobTask: Task<Void, Never>?
    @ObservationIgnored private var cancelJob: (() -> Void)?
    /// Each job and each file has its own number. A result with an older one is dropped.
    @ObservationIgnored private var ticket = 0
    /// Grows with each file or slice that replaces the one before.
    private(set) var fileNumber = 0
    /// The job whose return lets the next one start.
    @ObservationIgnored private var runner = 0
    @ObservationIgnored private var openTask: Task<Void, Never>?
    @ObservationIgnored private var openNumber = 0
    @ObservationIgnored private var exportTask: Task<Void, Never>?
    @ObservationIgnored private var pending: (() -> Void)?
    @ObservationIgnored private var history: [SwiftRoute] = []
    @ObservationIgnored private var quitting = false
    @ObservationIgnored private var exportFailed = false

    init(reader: SwiftSessionReader = .live) { self.reader = reader }

    /// The Types page states what it now shows.
    func report(_ summary: String) { status = summary }

    var hasJob: Bool { running != nil || !queue.isEmpty }
    var isBusy: Bool { isOpening || isExporting }

    /// What the status bar says: the job that runs, or how the last one ended.
    var statusLine: String {
        guard !isBusy, let running, let fileName else { return status }
        if case .reading(let progress?) = state(running), running == .calls {
            let amount = progress.total.map { " \(progress.done) of \($0)" } ?? ""
            return "Reading calls: \(progress.step)\(amount)"
        }
        return "Reading \(running.noun) of \(fileName)…"
    }

    /// What Cancel in the status bar stops, or nil when nothing can be stopped.
    var cancelAction: (() -> Void)? {
        if isOpening { return { [weak self] in self?.cancelOpening() } }
        if !isExporting, let running { return { [weak self] in self?.cancel(running) } }
        return nil
    }

    // MARK: Opening

    func chooseInput() {
        guard !isBusy, !quitting else { return }
        let panel = NSOpenPanel(); panel.title = "Swift Input"; panel.canChooseDirectories = true
        panel.canChooseFiles = true; panel.allowsMultipleSelection = false; panel.treatsFilePackagesAsDirectories = false
        if panel.runModal() == .OK, let url = panel.url { open(url) }
    }

    func chooseSaved() {
        guard !isBusy, !quitting else { return }
        let panel = NSOpenPanel(); panel.title = "Open Saved Swift Types Evidence"; panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.json]
        if panel.runModal() == .OK, let url = panel.url { openSaved(url) }
    }

    func open(_ url: URL) {
        unlessReading { [weak self] in self?.read(url, architecture: nil) }
    }

    func choose(architecture: String) {
        guard let input, !isSaved, architecture != self.architecture else { return }
        unlessReading { [weak self] in self?.read(input, architecture: architecture) }
    }

    func openSaved(_ url: URL) {
        unlessReading { [weak self] in
            self?.start("Opening saved evidence…", unavailable: "Saved evidence not opened.") {
                let access = url.startAccessingSecurityScopedResource()
                defer { if access { url.stopAccessingSecurityScopedResource() } }
                let data = try ReportFiles.readBounded(url, limit: Self.maximumSavedBytes)
                try Task.checkCancellation()
                return Opened(url: url, choices: [], image: nil, document: try SwiftMetadataDocument.decode(data))
            }
        }
    }

    /// Saved evidence that the file-open owner has already decoded and admitted.
    func adopt(_ document: SwiftMetadataDocument, from url: URL) {
        unlessReading { [weak self] in
            self?.start("Opening saved evidence…", unavailable: "Saved evidence not opened.") {
                Opened(url: url, choices: [], image: nil, document: document)
            }
        }
    }

    /// Opening another file would lose what a running read has not finished, so the window asks first.
    private func unlessReading(_ action: @escaping () -> Void) {
        guard !isBusy, !quitting else { return }
        if hasJob { pending = action; asksToStop = true } else { action() }
    }

    func stopAndOpen() {
        asksToStop = false
        guard let action = pending else { return }
        pending = nil
        for kind in queue + [running].compactMap({ $0 }) { cancel(kind) }
        action()
    }

    func keepReading() { asksToStop = false; pending = nil }

    private struct Opened: Sendable {
        let url: URL
        let choices: [String]
        let image: SwiftImageSlice?
        let document: SwiftMetadataDocument
    }

    private func read(_ url: URL, architecture requested: String?) {
        let reader = reader
        start("Reading \(url.lastPathComponent)…", unavailable: "Not read.") {
            let access = url.startAccessingSecurityScopedResource()
            defer { if access { url.stopAccessingSecurityScopedResource() } }
            let found = Set(try await reader.architectures(url))
            // arm64 comes first, so it is the one read when a file has both.
            let choices = ["arm64", "arm64e"].filter(found.contains)
            try Task.checkCancellation()
            // With no ARM64 slice the reader is still asked, so that the sentence of the refusal is its own.
            let image = try await reader.load(url, requested ?? choices.first)
            try Task.checkCancellation()
            return Opened(url: url, choices: choices, image: image, document: try await reader.types(image.bytes))
        }
    }

    private func start(_ message: String, unavailable: String, load: @escaping @Sendable () async throws -> Opened) {
        openNumber += 1
        let number = openNumber
        isOpening = true; errorMessage = nil; status = message
        openTask = Task { [self] in
            defer { if number == openNumber { isOpening = false; openTask = nil; pump() } }
            do {
                let worker = Task.detached(priority: .userInitiated) {
                    let opened = try await load()
                    try Task.checkCancellation()
                    return opened
                }
                let opened = try await withTaskCancellationHandler { try await worker.value } onCancel: { worker.cancel() }
                try Task.checkCancellation()
                let showTypes = try await prepareTypes?(opened.document, opened.url, opened.choices, opened.image == nil)
                try Task.checkCancellation()
                guard number == openNumber, !quitting else { return settleDropped() }
                take(opened)
                showTypes?()
            } catch is CancellationError { settleDropped() }
            catch {
                guard number == openNumber else { return }
                status = unavailable
                errorMessage = error.localizedDescription
            }
        }
    }

    private func settleDropped() {
        status = fileName == nil ? "Cancelled." : "Cancelled. The previous types are still shown."
    }

    /// Replaces the file and everything read from the one before.
    private func take(_ opened: Opened) {
        fileNumber += 1
        for kind in queue + [running].compactMap({ $0 }) { cancel(kind) }
        // A cancelled read of the earlier file may still be returning. The new file does not wait for it.
        queue = []; runner = 0; jobTask = nil; cancelJob = nil; running = nil
        image = opened.image
        input = opened.url
        fileName = opened.url.lastPathComponent
        architecture = opened.document.image.architecture
        choices = opened.choices
        isSaved = opened.image == nil
        route = nil; typeFilter = nil; history = []; canGoBack = false
        types = .read(opened.document)
        if isSaved {
            let reason = "This saved report holds types only."
            functions = .unavailable(reason); calls = .unavailable(reason)
            views = .unavailable(reason); data = .unavailable(reason)
        } else {
            functions = .notRead; calls = .notRead; views = .notRead; data = .notRead
            request(.functions)
        }
    }

    func cancelOpening() {
        guard isOpening else { return }
        status = "Cancelling…"; openTask?.cancel()
    }

    // MARK: Reader jobs

    func request(_ kind: SwiftDocumentKind) {
        guard kind != .types, image != nil, !quitting, !queue.contains(kind) else { return }
        switch state(kind) {
        case .notRead, .failed, .cancelled: break
        case .waiting, .reading, .read, .unavailable: return
        }
        set(kind, .waiting)
        queue.append(kind)
        pump()
    }

    func cancel(_ kind: SwiftDocumentKind) {
        if let position = queue.firstIndex(of: kind) {
            queue.remove(at: position)
            set(kind, .cancelled)
        } else if running == kind {
            // The result is dropped at once; the next job starts when the reader has returned.
            ticket += 1
            cancelJob?()
            switch state(kind) {
            case .reading: set(kind, .cancelled)
            default: break
            }
        }
    }

    private func pump() {
        guard jobTask == nil, !isOpening, !quitting, let image, !queue.isEmpty else { return }
        let kind = queue.removeFirst()
        ticket += 1
        let number = ticket, file = fileNumber
        runner = number
        running = kind
        set(kind, .reading(nil))
        let bytes = image.bytes, reader = reader
        switch kind {
        case .types: break
        case .functions:
            run(number, file, work: {
                let (map, metadata) = try await reader.functions(bytes)
                return (map, SwiftFunctionNames(map, metadata))
            }, done: { session, result in session.functions = Self.load(result) })
        case .calls:
            let throttle = ProgressThrottle()
            let moved: @MainActor @Sendable (SwiftReadProgress) -> Void = { [weak self] progress in
                guard let self, number == self.ticket, file == self.fileNumber, case .reading = self.calls else { return }
                self.calls = .reading(progress)
            }
            let finished: @MainActor @Sendable (Part) -> Void = { [weak self] part in
                guard let self, number == self.ticket, file == self.fileNumber else { return }
                self.keep(part)
            }
            run(number, file, work: {
                try await reader.calls(bytes, { progress in
                    if throttle.passes(progress) { Task { @MainActor in moved(progress) } }
                }, { part in
                    let value = Self.value(part)
                    Task { @MainActor in finished(value) }
                })
            }, done: { session, result in session.calls = Self.load(result) })
        case .views:
            run(number, file, work: { try await reader.views(bytes) },
                done: { session, result in session.views = Self.load(result) })
        case .data:
            run(number, file, work: { try await reader.data(bytes) },
                done: { session, result in session.data = Self.load(result) })
        }
    }

    private func run<T: Sendable>(_ number: Int, _ file: Int, work: @escaping @Sendable () async throws -> T,
                                  done: @escaping (SwiftSession, Result<T, Error>) -> Void) {
        let worker = Task.detached(priority: .userInitiated) {
            let value = try await work()
            try Task.checkCancellation()
            return value
        }
        cancelJob = { worker.cancel() }
        jobTask = Task { [self] in
            let result = await worker.result
            if number == ticket, file == fileNumber { done(self, result) }
            guard number == runner else { return }
            jobTask = nil; cancelJob = nil; running = nil
            pump()
        }
    }

    private static func load<T>(_ result: Result<T, Error>) -> SwiftLoad<T> {
        switch result {
        case .success(let value): .read(value)
        case .failure(let error) where error is CancellationError: .cancelled
        case .failure(let error): .failed(error.localizedDescription)
        }
    }

    /// A part as the session keeps it, with the names made off the main thread.
    private enum Part: Sendable {
        case functions(SwiftFunctionMap, SwiftFunctionNames)
        case data(SwiftStaticData)
    }

    private nonisolated static func value(_ part: SwiftReadPart) -> Part {
        switch part {
        case .functions(let map, let metadata): .functions(map, SwiftFunctionNames(map, metadata))
        case .staticData(let document): .data(document)
        }
    }

    /// A page that has a document keeps it, even when the job that handed it out is cancelled.
    private func keep(_ part: Part) {
        switch part {
        case .functions(let map, let names):
            if functions.value == nil { queue.removeAll { $0 == .functions }; functions = .read((map, names)) }
        case .data(let document):
            if data.value == nil { queue.removeAll { $0 == .data }; data = .read(document) }
        }
    }

    private enum State { case notRead, waiting, reading(SwiftReadProgress?), read, failed, cancelled, unavailable }

    private func state(_ kind: SwiftDocumentKind) -> State {
        func plain<T>(_ load: SwiftLoad<T>) -> State {
            switch load {
            case .notRead: .notRead
            case .waiting: .waiting
            case .reading(let progress): .reading(progress)
            case .read: .read
            case .failed: .failed
            case .cancelled: .cancelled
            case .unavailable: .unavailable
            }
        }
        return switch kind {
        case .types: plain(types)
        case .functions: plain(functions)
        case .calls: plain(calls)
        case .views: plain(views)
        case .data: plain(data)
        }
    }

    private enum Change { case waiting, reading(SwiftReadProgress?), cancelled }

    private func set(_ kind: SwiftDocumentKind, _ change: Change) {
        func load<T>(_: SwiftLoad<T>) -> SwiftLoad<T> {
            switch change {
            case .waiting: .waiting
            case .reading(let progress): .reading(progress)
            case .cancelled: .cancelled
            }
        }
        switch kind {
        case .types: break
        case .functions: functions = load(functions)
        case .calls: calls = load(calls)
        case .views: views = load(views)
        case .data: data = load(data)
        }
    }

    // MARK: Links

    /// `origin` is what the page has selected, and Back returns to it.
    func follow(_ route: SwiftRoute, from origin: SwiftRoute? = nil) {
        if let origin { history.append(origin); canGoBack = true }
        self.route = route
        showRoute?(route)
    }

    /// Opens the Functions page on one type, named by its full name.
    func showFunctions(of type: String) {
        typeFilter = type
        history.append(.type(type)); canGoBack = true
        route = nil
        onFunctions?()
    }

    func back() {
        guard let route = history.popLast() else { return }
        canGoBack = !history.isEmpty
        typeFilter = nil
        self.route = route
        showRoute?(route)
    }

    // MARK: Export

    func export(_ data: @escaping @Sendable () throws -> Data, suggested: String) {
        guard input != nil, !isBusy, !quitting else { return }
        let panel = NSSavePanel(); panel.nameFieldStringValue = suggested
        if panel.runModal() == .OK, let url = panel.url {
            do { try export(data, to: url) }
            catch { errorMessage = error.localizedDescription }
        }
    }

    /// Refuses the destination at once; the text is made and written off the main thread.
    func export(_ data: @escaping @Sendable () throws -> Data, to url: URL) throws {
        guard let input, !isBusy, !quitting else { return }
        try ExportDestination.validate(url, protecting: [input, image?.image].compactMap { $0 } + projectInputs())
        isExporting = true; errorMessage = nil; status = "Exporting…"
        exportTask = Task { [self] in
            defer { isExporting = false; exportTask = nil }
            do {
                try await Task.detached(priority: .userInitiated) {
                    try data().write(to: url, options: .atomic)
                }.value
                status = "Exported \(url.lastPathComponent)."
            } catch {
                exportFailed = true
                errorMessage = "Export failed. \(error.localizedDescription)"
                status = "Export failed."
            }
        }
    }

    /// The name an export proposes: the file's own name and the suffix of the document.
    func exportName(_ suffix: String) -> String {
        var name = fileName ?? "swift"
        if isSaved, name.hasSuffix(SwiftTypesExport.evidence.suffix) {
            name.removeLast(SwiftTypesExport.evidence.suffix.count)
        } else {
            name = (name as NSString).deletingPathExtension
        }
        return name + suffix
    }

    // MARK: Quitting

    /// False when an export that was running could not be written. A read is not waited for.
    func finishBeforeQuit() async -> Bool {
        quitting = true; exportFailed = false
        keepReading()
        let exporting = isExporting
        cancelOpening()
        for kind in queue + [running].compactMap({ $0 }) { cancel(kind) }
        await openTask?.value
        await exportTask?.value
        return !(exporting && exportFailed)
    }

    func resumeAfterCancelledQuit() { quitting = false }

    /// Returns once no file job and no reader job is left.
    func waitUntilSettled() async {
        while openTask != nil || jobTask != nil || exportTask != nil {
            await openTask?.value
            await jobTask?.value
            await exportTask?.value
        }
    }
}

/// Lets a changed step through, and otherwise about ten updates a second.
private final class ProgressThrottle: @unchecked Sendable {
    private let lock = NSLock()
    private var step = ""
    private var last: UInt64 = 0

    func passes(_ progress: SwiftReadProgress) -> Bool {
        lock.lock(); defer { lock.unlock() }
        let now = DispatchTime.now().uptimeNanoseconds
        guard progress.step != step || now &- last >= 100_000_000 else { return false }
        step = progress.step; last = now
        return true
    }
}
