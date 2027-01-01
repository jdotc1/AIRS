import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

struct SwiftViewsPage: View {
    @Bindable var session: SwiftSession
    /// Another part of the app has a job, so this page starts none.
    var blocked = false

    @State private var prepared: SwiftViewsModel?

    init(session: SwiftSession, blocked: Bool = false) {
        self.session = session
        self.blocked = blocked
    }

    /// The page with a list that a test prepared.
    init(session: SwiftSession, model: SwiftViewsModel) {
        self.session = session
        _prepared = State(initialValue: model)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Once the document is read, the browser draws the top of the page with its numbers.
            if session.fileName == nil || session.views.value == nil {
                SwiftPageTop(title: "Views & Buttons", session: session, blocked: blocked) { EmptyView() }
            }
            SwiftDocumentState(session: session, kind: .views, load: session.views, blocked: blocked) { document in
                SwiftViewsHost(session: session, document: document, blocked: blocked, prepared: prepared)
                    .id(document.image.sha256 + document.image.architecture)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct SwiftViewsHost: View {
    let session: SwiftSession
    let document: SwiftViewTrees
    let blocked: Bool
    @State private var model: SwiftViewsModel

    init(session: SwiftSession, document: SwiftViewTrees, blocked: Bool, prepared: SwiftViewsModel?) {
        self.session = session
        self.document = document
        self.blocked = blocked
        _model = State(initialValue: prepared ?? SwiftViewsModel())
    }

    var body: some View {
        SwiftViewsBrowser(session: session, model: model, blocked: blocked)
            .task {
                if model.content == nil { await model.load(document) }
                follow()
            }
            .onChange(of: session.route) { follow() }
    }

    private func follow() {
        guard model.content != nil, case .view(let descriptor) = session.route else { return }
        model.select(descriptor: descriptor)
        session.route = nil
    }
}

/// A list on the left, its width draggable, and the detail of the selection. `HSplitView` does not keep a
/// starting width, so the divider is the page's.
struct SwiftPageSplit<Listing: View, Detail: View>: View {
    @ViewBuilder let list: Listing
    @ViewBuilder let detail: Detail
    @State private var listWidth: CGFloat = 320
    @State private var draggedFrom: CGFloat?

    var body: some View {
        GeometryReader { geometry in
            let widest = max(300, min(440, geometry.size.width - 440))
            let shown = min(max(listWidth, 300), widest)
            HStack(spacing: 0) {
                list.frame(width: shown)
                Divider()
                    .overlay {
                        Color.clear.frame(width: 9).contentShape(Rectangle())
                            .pointerStyle(.columnResize)
                            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                                .onChanged { drag in
                                    let start = draggedFrom ?? shown
                                    draggedFrom = start
                                    listWidth = min(max(start + drag.translation.width, 300), widest)
                                }
                                .onEnded { _ in draggedFrom = nil })
                    }
                    .zIndex(1)
                detail.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }
}

/// A line that leads somewhere is a link; another one is text that can be selected.
struct SwiftPageLineView: View {
    let line: SwiftPageLine
    let follow: (SwiftRoute) -> Void

    var body: some View {
        if let route = line.route {
            Button { follow(route) } label: {
                Text(line.text + "  ›").multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.link)
        } else {
            Text(line.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The header counts, the roots and the selected one.
struct SwiftViewsBrowser: View {
    let session: SwiftSession
    @Bindable var model: SwiftViewsModel
    var blocked = false
    @State private var showsDeclined = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SwiftPageTop(title: "Views & Buttons", session: session, blocked: blocked) {
                if let content = model.content { counts(content) }
            }
            if let content = model.content {
                if content.roots.isEmpty {
                    empty(content)
                } else {
                    SwiftPageSplit { list(content) } detail: { detail }
                }
            } else {
                ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    @ViewBuilder
    private func counts(_ content: SwiftViewsContent) -> some View {
        if !content.unknownCounts.isEmpty || content.actionCount != nil || !content.declined.isEmpty {
            VStack(alignment: .leading, spacing: Lumen.Space.s4) {
                HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
                    if let actions = content.actionCount {
                        SwiftNumber(number: .init(title: "Button actions", value: actions))
                    }
                    Spacer(minLength: 0)
                    if !content.declined.isEmpty {
                        Button("Details") { showsDeclined = true }
                            .buttonStyle(.link)
                            .popover(isPresented: $showsDeclined, arrowEdge: .bottom) {
                                SwiftViewsDeclinedView(declined: content.declined)
                            }
                    }
                }
                if !content.unknownCounts.isEmpty {
                    SwiftNumberRow(label: "Not known:", numbers: content.unknownCounts.map {
                        .init(title: $0.role, value: $0.count, help: $0.code)
                    })
                }
            }
        }
    }

    private func empty(_ content: SwiftViewsContent) -> some View {
        VStack(spacing: Lumen.Space.s4) {
            Text("No SwiftUI body was read in this image.")
            if !content.declined.isEmpty { Text("Some bodies were declined. See Details.") }
        }
        .foregroundStyle(.secondary)
        .padding(Lumen.Space.s7)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    }

    private func list(_ content: SwiftViewsContent) -> some View {
        VStack(spacing: 0) {
            TextField("Filter by view or text", text: $model.filter)
                .textFieldStyle(.roundedBorder)
                .padding(Lumen.Space.s5)
            ScrollViewReader { proxy in
                Table(of: SwiftViewsContent.Root.self, selection: $model.selection) {
                    TableColumn("View") { root in
                        Text(root.title).lineLimit(1).truncationMode(.middle)
                            .padding(.vertical, Lumen.Space.s2)
                            .help(root.fullName)
                    }
                } rows: {
                    let apps = model.shown.filter(\.isApp), others = model.shown.filter { !$0.isApp }
                    if !apps.isEmpty {
                        Section("App") { ForEach(apps) { TableRow($0) } }
                    }
                    if !others.isEmpty {
                        Section("Views and scenes") { ForEach(others) { TableRow($0) } }
                    }
                }
                .tableColumnHeaders(.hidden)
                .alternatingRowBackgrounds(.disabled)
                .scrollContentBackground(.hidden)
                .onChange(of: model.reveals) {
                    if let id = model.selection { proxy.scrollTo(id) }
                }
            }
            .overlay {
                if model.shown.isEmpty, !model.filter.isEmpty {
                    SwiftFilterEmptyView(filter: SwiftDeclaration.visible(model.filter))
                }
            }
        }
    }

    @ViewBuilder
    private var detail: some View {
        if let detail = model.detail {
            SwiftViewsDetailColumn(detail: detail, follow: { route in
                session.follow(route, from: detail.root.descriptor.map { .view($0) })
            })
            .id(detail.root.id)
        } else {
            LumenEmptyState("Select a view to read what is in it.", prominence: .inline)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

struct SwiftViewsDeclinedView: View {
    let declined: [SwiftViewsContent.Declined]

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: Lumen.Space.s5) {
                Text("Declined").font(.headline)
                ForEach(declined.indices, id: \.self) { index in
                    VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                        Text(declined[index].sentence).fixedSize(horizontal: false, vertical: true)
                        if let place = declined[index].place {
                            Text(place).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .font(.callout)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Lumen.Space.s6)
        }
        .frame(maxHeight: 420).fixedSize(horizontal: false, vertical: true)
        .frame(width: 440)
    }
}

/// The cards of one root.
struct SwiftViewsDetailColumn: View {
    let detail: SwiftViewsContent.Detail
    let follow: (SwiftRoute) -> Void

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: Lumen.Space.s5) {
                title
                SectionCard("What its type holds") {
                    if detail.lacksArguments {
                        Text("Arguments and modifiers are not part of a type.").foregroundStyle(.secondary)
                    }
                    if detail.nodes.isEmpty {
                        Text("The type states nothing to list here.").foregroundStyle(.secondary)
                    } else {
                        SwiftViewsOutline(nodes: detail.nodes, follow: follow)
                    }
                }
                if !detail.actions.isEmpty {
                    SectionCard("Button actions made by this view's code") {
                        actions(detail.actions)
                        Text("Which button above runs which action is not recorded.")
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !detail.closures.isEmpty {
                    SectionCard("Content closures made by this view's code") {
                        actions(detail.closures)
                        Text("Which scene above is given which closure is not recorded.")
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !detail.literals.isEmpty {
                    SectionCard("Text in this view's code") {
                        LazyVStack(alignment: .leading, spacing: Lumen.Space.s4) {
                            ForEach(detail.literals) {
                                Text($0.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Text("Which part of the view shows a text, and whether it is shown, is not recorded.")
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .padding(Lumen.Space.s6)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var title: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
                Text(detail.root.title).font(.title2.weight(.semibold))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .help(detail.root.fullName)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Button("Show type ›") { follow(.type(SwiftPageText.withoutArguments(detail.root.fullName))) }
                    .buttonStyle(.link)
                if let address = detail.root.address {
                    Button("Show body ›") { follow(.function(address)) }.buttonStyle(.link)
                }
            }
            if detail.isShared {
                Text("This code is shared with another view.").font(.callout).foregroundStyle(.secondary)
            }
        }
    }

    private func actions(_ actions: [SwiftViewsContent.Action]) -> some View {
        LazyVStack(alignment: .leading, spacing: Lumen.Space.s6) {
            ForEach(actions) { action in
                HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
                    Text(action.title ?? "No title")
                        .foregroundStyle(action.title == nil ? .secondary : .primary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(width: 130, alignment: .leading)
                    VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                        if let identifier = action.identifier { Text("id " + identifier).textSelection(.enabled) }
                        ForEach(action.runs.indices, id: \.self) {
                            SwiftPageLineView(line: action.runs[$0], follow: follow)
                        }
                        ForEach(action.keeps.indices, id: \.self) {
                            SwiftPageLineView(line: action.keeps[$0], follow: follow)
                        }
                        if !action.position.isEmpty {
                            Text(action.position).foregroundStyle(.secondary)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .font(.callout)
            }
        }
    }
}

/// The tree as indented rows. A row with rows inside can be closed.
private struct SwiftViewsOutline: View {
    let nodes: [SwiftViewsContent.Node]
    let follow: (SwiftRoute) -> Void
    @State private var closed: Set<Int> = []

    private var shown: [SwiftViewsContent.Node] {
        var shown: [SwiftViewsContent.Node] = []
        var hiddenBelow: Int?
        for node in nodes {
            if let depth = hiddenBelow, node.depth > depth { continue }
            hiddenBelow = closed.contains(node.id) ? node.depth : nil
            shown.append(node)
        }
        return shown
    }

    var body: some View {
        LazyVStack(alignment: .leading, spacing: Lumen.Space.s4) {
            ForEach(shown) { row($0) }
        }
    }

    private func row(_ node: SwiftViewsContent.Node) -> some View {
        HStack(alignment: .top, spacing: Lumen.Space.s2) {
            if node.hasChildren {
                Button {
                    if closed.remove(node.id) == nil { closed.insert(node.id) }
                } label: {
                    Image(systemName: closed.contains(node.id) ? "chevron.right" : "chevron.down")
                        .font(.caption)
                        .frame(width: 16, height: 16)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .help(closed.contains(node.id) ? "Show the rows inside" : "Hide the rows inside")
            } else {
                Color.clear.frame(width: 16, height: 1)
            }
            VStack(alignment: .leading, spacing: Lumen.Space.s1) {
                HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s4) {
                    if let role = node.role { Text(role).foregroundStyle(.secondary) }
                    if let route = node.route {
                        Button(node.title + "  ›") { follow(route) }.buttonStyle(.link).help(node.help)
                    } else {
                        Text(node.title).textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true).help(node.help)
                    }
                }
                if let note = node.note {
                    Text(note).font(.caption).foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // Deep trees stop indenting before the text is squeezed.
        .padding(.leading, CGFloat(min(node.depth, 12)) * 18)
    }
}
