import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

/// The header every page of the open file has: title, file and slice, the slice picker and Back.
struct SwiftPageHeader: View {
    let title: String
    @Bindable var session: SwiftSession
    /// Another part of the app has a job, so this page starts none.
    var blocked = false

    var body: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            header
            if let message = session.errorMessage {
                LumenBanner(message, tone: .warning).textSelection(.enabled)
            }
        }
    }

    private var header: some View {
        LumenPageHeader(title, subtitle: subtitle) {
            if session.choices.count > 1 {
                Picker("Architecture", selection: Binding(
                    get: { session.architecture ?? "" }, set: { session.choose(architecture: $0) }
                )) {
                    ForEach(session.choices, id: \.self) { Text($0).tag($0) }
                }
                .fixedSize().disabled(blocked)
            }
            if session.canGoBack {
                Button("Back", systemImage: "chevron.backward") { session.back() }
            }
        }
    }

    private var subtitle: String? {
        guard let fileName = session.fileName else { return nil }
        return SwiftDeclaration.visible(
            [fileName, session.architecture, session.isSaved ? "saved evidence" : nil]
                .compactMap { $0 }.joined(separator: " · "))
    }
}

/// A glyph-free or glyph-led message in the middle of a pane, with at most one control below it.
private struct SwiftStateMessage<Control: View>: View {
    var systemImage: String?
    let title: String
    var message: String?
    @ViewBuilder var control: Control

    var body: some View {
        ScrollView {
            VStack(spacing: Lumen.Space.s4) {
                if let systemImage, let message {
                    LumenEmptyState(systemImage: systemImage, title: title, message: message)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(title).foregroundStyle(.secondary).multilineTextAlignment(.center)
                }
                control
            }
            .padding(Lumen.Space.s7)
            .frame(maxWidth: .infinity)
        }
    }
}

/// No file is open.
struct SwiftNoFileView: View {
    let session: SwiftSession
    var blocked = false

    var body: some View {
        SwiftStateMessage(systemImage: "curlybraces", title: "Open a Swift app",
                          message: "Open a Swift app, framework binary or library. AIRS reads it as data and never runs it.") {
            Button("Open Binary or App…") { session.chooseInput() }
                .buttonStyle(.borderedProminent).disabled(blocked)
        }
    }
}

/// The first file is being opened, so there is no name for a page yet.
struct SwiftOpeningView: View {
    let session: SwiftSession

    var body: some View {
        SwiftStateMessage(title: session.status) {
            ProgressView().controlSize(.small)
            Button("Cancel") { session.cancelOpening() }
        }
    }
}

/// A document is being read. The bar shows only when a total is known.
struct SwiftReadingView: View {
    let kind: SwiftDocumentKind
    let fileName: String
    var progress: SwiftReadProgress?
    let cancel: () -> Void

    var body: some View {
        SwiftStateMessage(title: title) {
            if let progress, let total = progress.total, total > 0 {
                ProgressView(value: Double(min(progress.done, total)), total: Double(total))
                    .frame(maxWidth: 260)
            } else {
                ProgressView().controlSize(.small)
            }
            Button("Cancel", action: cancel)
        }
    }

    private var title: String {
        if kind == .calls, let progress { return "Reading calls: \(progress.step)" }
        return "Reading \(kind.noun) of \(fileName)…"
    }
}

/// Another document of the file is being read first.
struct SwiftWaitingView: View {
    let other: SwiftDocumentKind
    let fileName: String
    let dontRead: () -> Void

    var body: some View {
        SwiftStateMessage(title: "Waits until the \(other.noun) of \(fileName) are read.") {
            Button("Don't Read", action: dontRead)
        }
    }
}

struct SwiftCancelledView: View {
    let readAgain: () -> Void

    var body: some View {
        SwiftStateMessage(title: "Reading was cancelled. Nothing was kept from it.") {
            Button("Read Again", action: readAgain)
        }
    }
}

/// The reader refused the file. `sentence` is the reader's own.
struct SwiftRefusedBanner: View {
    let kind: SwiftDocumentKind
    let sentence: String
    let readAgain: () -> Void

    var body: some View {
        LumenBanner("AIRS could not read \(kind.noun). \(sentence)", tone: .warning,
                    actionTitle: "Read Again", action: readAgain)
            .textSelection(.enabled)
    }
}

/// The open file is a saved Types report.
struct SwiftSavedOnlyView: View {
    let kind: SwiftDocumentKind

    var body: some View {
        SwiftStateMessage(title: "This saved report holds types only. Open the app or binary to read \(kind.noun).") {
            EmptyView()
        }
    }
}

struct SwiftFilterEmptyView: View {
    let filter: String

    var body: some View {
        SwiftStateMessage(title: "Nothing matches “\(filter)”.") { EmptyView() }
    }
}

/// One document's page body: the content once read, and until then the state it is in.
struct SwiftDocumentState<Value: Sendable, Content: View>: View {
    let session: SwiftSession
    let kind: SwiftDocumentKind
    let load: SwiftLoad<Value>
    /// Asks for the document when the page appears. Calls are only read by a button.
    var readsOnAppear = true
    var blocked = false
    @ViewBuilder let content: (Value) -> Content

    var body: some View {
        Group {
            if session.fileName == nil {
                if session.isOpening {
                    SwiftOpeningView(session: session)
                } else {
                    SwiftNoFileView(session: session, blocked: blocked)
                }
            } else {
                state
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .task(id: session.fileNumber) {
            if readsOnAppear, !blocked, session.fileName != nil, case .notRead = load { session.request(kind) }
        }
    }

    @ViewBuilder private var state: some View {
        let fileName = session.fileName ?? ""
        switch load {
        case .notRead:
            SwiftStateMessage(title: "The \(kind.noun) are not read yet.") {
                Button("Read") { session.request(kind) }.disabled(blocked)
            }
        case .waiting:
            SwiftWaitingView(other: session.running ?? .types, fileName: fileName) { session.cancel(kind) }
        case .reading(let progress):
            SwiftReadingView(kind: kind, fileName: fileName, progress: progress) { session.cancel(kind) }
        case .read(let value):
            content(value)
        case .failed(let sentence):
            SwiftRefusedBanner(kind: kind, sentence: sentence) { session.request(kind) }
                .padding(Lumen.Space.s6)
        case .cancelled:
            SwiftCancelledView { session.request(kind) }
        case .unavailable:
            SwiftSavedOnlyView(kind: kind)
        }
    }
}
