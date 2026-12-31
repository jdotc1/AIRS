import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

/// The types, protocols and conformances of one image. Everything shown comes from the workspace's
/// document; the views add no reading of their own.
struct SwiftTypesView: View {
    @Bindable var workspace: SwiftTypesWorkspace
    /// Another part of the app has a job, so this page starts none.
    var blocked = false
    @State private var showsDeclined = false
    @State private var listWidth: CGFloat = 300
    @State private var draggedFrom: CGFloat?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
                .padding(.horizontal, Lumen.Space.s6)
                .padding(.vertical, Lumen.Space.s5)
            if let content = workspace.content {
                Divider()
                columns(content)
            } else {
                emptyState
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    /// The list and the cards. `HSplitView` does not keep a starting width, so the divider is the page's.
    private func columns(_ content: SwiftTypesContent) -> some View {
        GeometryReader { geometry in
            // The cards keep room to be read, however far the divider is dragged.
            let widest = max(240, min(440, geometry.size.width - 380))
            let shown = min(max(listWidth, 240), widest)
            HStack(spacing: 0) {
                SwiftTypesList(workspace: workspace, content: content)
                    .frame(width: shown)
                Divider()
                    .overlay {
                        Color.clear.frame(width: 9).contentShape(Rectangle())
                            .pointerStyle(.columnResize)
                            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                                .onChanged { drag in
                                    let start = draggedFrom ?? shown
                                    draggedFrom = start
                                    listWidth = min(max(start + drag.translation.width, 240), widest)
                                }
                                .onEnded { _ in draggedFrom = nil })
                    }
                    .zIndex(1)
                SwiftTypesDetailColumn(workspace: workspace)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            LumenPageHeader("Swift Types", subtitle: subtitle) {
                if let content = workspace.content {
                    if content.choices.count > 1 {
                        Picker("Architecture", selection: Binding(
                            get: { content.architecture }, set: { workspace.choose(architecture: $0) }
                        )) {
                            ForEach(content.choices, id: \.self) { Text($0).tag($0) }
                        }
                        .fixedSize().disabled(workspace.isBusy || blocked)
                    }
                    Button("Open…", action: workspace.chooseInput).disabled(workspace.isBusy || blocked)
                    Menu("Export") {
                        Button("Interface as Swift Text…") { workspace.chooseExport(.interface) }
                        Button("Evidence as JSON…") { workspace.chooseExport(.evidence) }
                    }
                    .fixedSize().disabled(workspace.isBusy || blocked)
                }
            }
            if let declined = workspace.content?.declined, declined.sentence != nil || !declined.expected.isEmpty {
                HStack(spacing: Lumen.Space.s4) {
                    if let sentence = declined.sentence { Text(sentence).foregroundStyle(.secondary) }
                    // A complete image has nothing to report and still has records to list.
                    Button(declined.sentence == nil ? "Records without a declaration" : "Details") { showsDeclined = true }
                        .buttonStyle(.link)
                        .popover(isPresented: $showsDeclined, arrowEdge: .bottom) {
                            SwiftTypesDeclinedView(declined: declined)
                        }
                }
                .font(.callout)
            }
            if let message = workspace.errorMessage {
                LumenBanner(message, tone: .warning).textSelection(.enabled)
            }
        }
    }

    private var subtitle: String? {
        guard let content = workspace.content else { return nil }
        return SwiftDeclaration.visible(
            [content.url.lastPathComponent, content.architecture, content.isSaved ? "saved evidence" : nil]
                .compactMap { $0 }.joined(separator: " · "))
    }

    private var emptyState: some View {
        ScrollView {
            VStack(spacing: Lumen.Space.s2) {
                LumenEmptyState(systemImage: "curlybraces", title: "Read the types of an app",
                    message: "Open a Swift app, framework binary or library. AIRS reads its type records as data and never runs it.")
                    .fixedSize(horizontal: false, vertical: true)
                if workspace.isBusy {
                    ProgressView(workspace.status).controlSize(.small)
                } else {
                    Button("Open Binary or App…", action: workspace.chooseInput)
                        .buttonStyle(.borderedProminent).disabled(blocked)
                }
            }
            .padding(Lumen.Space.s7)
            .padding(.top, Lumen.Space.s7)
            .frame(maxWidth: .infinity)
        }
    }
}

/// The left column: filter, kind and the entries of the image.
private struct SwiftTypesList: View {
    @Bindable var workspace: SwiftTypesWorkspace
    let content: SwiftTypesContent

    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: Lumen.Space.s4) {
                TextField("Filter by name, field or case", text: $workspace.filter)
                    .textFieldStyle(.roundedBorder)
                Picker("Kind", selection: $workspace.kind) {
                    ForEach(SwiftTypesKind.allCases) { kind in
                        Text("\(kind.title) (\(content.counts[kind, default: 0]))").tag(kind)
                    }
                }
                .labelsHidden()
            }
            .padding(Lumen.Space.s5)
            ScrollViewReader { proxy in
                List(selection: $workspace.selection) {
                    if workspace.groups.count > 1 {
                        ForEach(workspace.groups) { group in
                            Section(group.title) { rows(group.rows) }
                        }
                    } else {
                        rows(workspace.groups.first?.rows ?? [])
                    }
                }
                .listStyle(.inset)
                .scrollContentBackground(.hidden)
                .onChange(of: workspace.reveals) {
                    if let id = workspace.selection { proxy.scrollTo(id) }
                }
            }
            .overlay {
                if workspace.groups.isEmpty {
                    Text(emptyMessage).foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(Lumen.Space.s6)
                }
            }
        }
    }

    private var emptyMessage: String {
        if !workspace.filter.isEmpty { return "No type matches “\(SwiftDeclaration.visible(workspace.filter))”" }
        return content.interface.entries.isEmpty ? "No types are recorded" : "No type of this kind"
    }

    private func rows(_ rows: [SwiftTypesRow]) -> some View {
        ForEach(rows) { row in
            HStack(spacing: Lumen.Space.s4) {
                Image(systemName: row.kind.symbol)
                    .foregroundStyle(.secondary)
                    .frame(width: 20)
                    .help(row.kind.title)
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.name)
                    Text(row.about).font(.caption).foregroundStyle(.secondary)
                }
                .lineLimit(1)
                .truncationMode(.middle)
            }
            .padding(.vertical, 3)
            .help(row.fullName)
            .tag(row.id)
        }
    }
}

/// The table behind "Details": what each section held and why parts of it were declined.
struct SwiftTypesDeclinedView: View {
    let declined: SwiftTypesDeclined

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Lumen.Space.s6) {
                group("Sections and records") { sections }
                if !declined.parts.isEmpty {
                    group("Inside records that were read") { reasons(declined.parts) }
                }
                if !declined.unplaced.isEmpty {
                    group("Records that are not with any declaration") { reasons(declined.unplaced) }
                }
                if !declined.expected.isEmpty {
                    group("Size records and field descriptions without a declaration") {
                        Text("A complete image holds such records too, for example for types of other modules.")
                            .foregroundStyle(.secondary).font(.caption)
                            .fixedSize(horizontal: false, vertical: true)
                        reasons(declined.expected)
                    }
                }
            }
            .font(.callout)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Lumen.Space.s6)
        }
        .frame(maxHeight: 420).fixedSize(horizontal: false, vertical: true)
        .frame(width: 480)
    }

    private func group(_ title: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            Text(title).font(.headline)
            content()
        }
    }

    /// The reasons of a section stand closer to it than the next section does.
    private var sections: some View {
        Grid(alignment: .topLeading, horizontalSpacing: Lumen.Space.s6, verticalSpacing: Lumen.Space.s2) {
            GridRow {
                Text("Section")
                Text("Records").gridColumnAlignment(.trailing)
                Text("Read").gridColumnAlignment(.trailing)
            }
            .foregroundStyle(.secondary)
            Divider()
            ForEach(declined.sections) { section in
                GridRow {
                    Text(section.name).font(.system(.callout, design: .monospaced))
                    Text("\(section.records)")
                    Text("\(section.read)")
                }
                .padding(.top, Lumen.Space.s3)
                if !section.reasons.isEmpty {
                    VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                        // By position: two reasons can be one identity as a `String`.
                        ForEach(section.reasons.indices, id: \.self) {
                            Text(section.reasons[$0]).foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .gridCellColumns(3)
                }
            }
        }
    }

    /// Lazy: there is a line for each record, and two records can have the same words.
    private func reasons(_ lines: [String]) -> some View {
        // Wider than a wrapped line's own spacing, so that one record can be told from the next.
        LazyVStack(alignment: .leading, spacing: Lumen.Space.s4) {
            ForEach(lines.indices, id: \.self) {
                Text(lines[$0]).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}
