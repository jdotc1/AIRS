import AppKit
import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

struct SwiftDataPage: View {
    @Bindable var session: SwiftSession
    /// Another part of the app has a job, so this page starts none.
    var blocked = false

    @State private var prepared: SwiftDataModel?

    init(session: SwiftSession, blocked: Bool = false) {
        self.session = session
        self.blocked = blocked
    }

    /// The page with a list that a test prepared.
    init(session: SwiftSession, model: SwiftDataModel) {
        self.session = session
        _prepared = State(initialValue: model)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Once the document is read, the browser draws the top of the page with its numbers.
            if session.fileName == nil || session.data.value == nil {
                SwiftPageTop(title: "Constants & Text", session: session, blocked: blocked) { EmptyView() }
            }
            SwiftDocumentState(session: session, kind: .data, load: session.data, blocked: blocked) { document in
                SwiftDataHost(session: session, document: document, blocked: blocked, prepared: prepared)
                    .id((document.image.sha256) + document.image.architecture)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct SwiftDataHost: View {
    let session: SwiftSession
    let document: SwiftStaticData
    let blocked: Bool
    @State private var model: SwiftDataModel

    init(session: SwiftSession, document: SwiftStaticData, blocked: Bool, prepared: SwiftDataModel?) {
        self.session = session
        self.document = document
        self.blocked = blocked
        _model = State(initialValue: prepared ?? SwiftDataModel())
    }

    var body: some View {
        SwiftDataBrowser(session: session, model: model, blocked: blocked)
            .task {
                if model.content == nil {
                    let names = session.functions.value?.1
                    model.isFunction = { names?[$0] != nil }
                    model.typeNames = Set(session.types.value?.types.map(\.name) ?? [])
                    await model.load(document, slice: session.slice)
                }
                follow()
            }
            .onChange(of: session.route) { follow() }
    }

    private func follow() {
        guard model.content != nil, case .record(let address) = session.route else { return }
        model.select(record: address)
        session.route = nil
    }
}

/// The counts of the document, the records and the selected one.
struct SwiftDataBrowser: View {
    let session: SwiftSession
    @Bindable var model: SwiftDataModel
    var blocked = false
    @State private var showsKinds = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SwiftPageTop(title: "Constants & Text", session: session, blocked: blocked) {
                if let content = model.content {
                    ForEach(content.banners, id: \.self) { LumenBanner($0, tone: .warning).textSelection(.enabled) }
                    counts(content)
                    if !content.rows.isEmpty { controls(content) }
                }
            }
            if let content = model.content {
                if content.rows.isEmpty {
                    Text("No record was read in this image.")
                        .foregroundStyle(.secondary)
                        .padding(Lumen.Space.s7)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                } else {
                    SwiftPageSplit { list } detail: { detail }
                }
            } else {
                ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    private func counts(_ content: SwiftDataContent) -> some View {
        let counts = content.document.counts
        return VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            if !content.unknownCounts.isEmpty {
                SwiftNumberRow(label: "Unknown:", numbers: content.unknownCounts.map {
                    .init(title: $0.name, value: $0.count)
                })
            }
            HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s7) {
                SwiftNumber(number: .init(title: "References", value: counts.references))
                SwiftNumber(number: .init(title: "Not covered", value: counts.unclaimed,
                                          note: "(\(counts.unclaimedBytes.formatted()) bytes)"))
                Spacer(minLength: 0)
                if !content.provenCounts.isEmpty {
                    Button("By kind") { showsKinds = true }
                        .buttonStyle(SwiftLinkStyle())
                        .popover(isPresented: $showsKinds, arrowEdge: .bottom) {
                            SwiftDataKindsView(entries: content.provenCounts)
                        }
                }
            }
            if let note = content.likelyNote {
                Text(note).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    /// In one line where it fits; a narrow window gets the kind, which has long names, on a line of its own.
    private func controls(_ content: SwiftDataContent) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Lumen.Space.s6) {
                showChoice
                Spacer(minLength: Lumen.Space.s4)
                kindChoice(content).fixedSize()
            }
            VStack(alignment: .leading, spacing: Lumen.Space.s4) {
                showChoice
                kindChoice(content).frame(maxWidth: 360, alignment: .leading)
            }
        }
    }

    private var showChoice: some View {
        Picker("Show:", selection: $model.show) {
            ForEach(SwiftDataContent.Show.allCases) { Text($0.title).tag($0) }
        }
        .pickerStyle(.segmented)
        .fixedSize()
    }

    /// Only the proven records have a kind to choose by.
    @ViewBuilder private func kindChoice(_ content: SwiftDataContent) -> some View {
        if model.show == .text || model.show == .records {
            Picker("Kind:", selection: $model.kind) {
                Text("All").tag(String?.none)
                ForEach(content.kinds, id: \.self) {
                    Text(SwiftReasonWords.word(SwiftReasonWords.recordKinds, $0)).tag(String?.some($0))
                }
            }
        }
    }

    private var list: some View {
        VStack(spacing: 0) {
            TextField("Filter by text, address", text: $model.filter)
                .textFieldStyle(.roundedBorder)
                .padding(Lumen.Space.s5)
            table
            .overlay { emptyMessage }
        }
    }

    private var table: some View {
        let lines = model.lines
        return SwiftRowTable(
            version: lines.version, count: lines.count, id: lines.id, index: lines.number(of:),
            isSelectable: { lines.line($0).row != nil }, selection: model.selection.map { .row($0) },
            reveals: model.reveals,
            choose: { id in
                if case .row(let row) = id { model.selection = row } else if id == nil { model.selection = nil }
            }
        ) { SwiftDataCell(line: lines.line($0), isFirst: $0 == 0) }
    }

    @ViewBuilder
    private var emptyMessage: some View {
        if model.groups.isEmpty {
            if !model.filter.isEmpty {
                SwiftFilterEmptyView(filter: SwiftDeclaration.visible(model.filter))
            } else {
                Text("Nothing of this sort was read in this image.")
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(Lumen.Space.s6)
            }
        }
    }

    @ViewBuilder
    private var detail: some View {
        if let detail = model.detail {
            SwiftDataDetailColumn(detail: detail, follow: { route in
                session.follow(route, from: .record(detail.row.address))
            })
            .id(detail.row.id)
        } else {
            LumenEmptyState("Select a record to read why it is here.", prominence: .inline)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

struct SwiftDataKindsView: View {
    let entries: [SwiftDataContent.Entry]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Lumen.Space.s5) {
                Text("Proven records by kind").font(.headline)
                Grid(alignment: .leading, horizontalSpacing: Lumen.Space.s7, verticalSpacing: Lumen.Space.s4) {
                    ForEach(entries, id: \.name) { entry in
                        GridRow {
                            Text(entry.name)
                            Text(entry.count.formatted()).gridColumnAlignment(.trailing)
                        }
                    }
                }
            }
            .font(.callout)
            .textSelection(.enabled)
            .padding(Lumen.Space.s6)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxHeight: 420).fixedSize(horizontal: false, vertical: true)
        .frame(width: 400)
    }
}

/// The cards of one record or uncovered range.
struct SwiftDataDetailColumn: View {
    let detail: SwiftDataContent.Detail
    let follow: (SwiftRoute) -> Void

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: Lumen.Space.s5) {
                HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
                    Text(detail.heading).font(.title2.weight(.semibold))
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Button("Copy", systemImage: "doc.on.doc") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(detail.copy, forType: .string)
                    }
                    .help(detail.text == nil ? "Copy the address" : "Copy the whole text")
                }
                if detail.text != nil || detail.textNote != nil {
                    SectionCard("Text") {
                        if let text = detail.text {
                            Text(text).font(.system(.body, design: .monospaced))
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if let note = detail.textNote {
                            Text(note).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                card("Record", detail.facts)
                card("Why this is here", detail.uses)
                card("Points to", detail.pointsTo)
                card("Pointed to by", detail.pointedToBy)
            }
            .padding(Lumen.Space.s6)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func card(_ title: String, _ lines: [SwiftPageLine]) -> some View {
        if !lines.isEmpty {
            SectionCard(title) {
                LazyVStack(alignment: .leading, spacing: Lumen.Space.s4) {
                    ForEach(lines.indices, id: \.self) { SwiftPageLineView(line: lines[$0], follow: follow) }
                }
                .font(.callout)
            }
        }
    }
}

/// One line of the list: a group's title or a record.
private struct SwiftDataCell: View {
    let line: (title: String?, row: SwiftDataContent.Row?)
    let isFirst: Bool

    var body: some View {
        if let row = line.row {
            VStack(alignment: .leading, spacing: Lumen.Space.s1) {
                Text(row.title)
                    .font(.system(.body, design: row.isAddressTitle ? .monospaced : .default))
                    .lineLimit(1)
                // A reason is a sentence and takes the lines it needs.
                Text(row.second).font(.caption).foregroundStyle(.secondary)
                    .lineLimit(row.show == .unknown ? 3 : 1)
                    .fixedSize(horizontal: false, vertical: row.show == .unknown)
            }
            .truncationMode(.tail)
            .padding(.vertical, Lumen.Space.s2)
        } else {
            SwiftSectionTitle(title: line.title ?? "", isFirst: isFirst)
        }
    }
}
