import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

/// What each function of the open file does and calls.
struct SwiftFunctionsView: View {
    @Bindable var session: SwiftSession
    /// Another part of the app has a job, so this page starts none.
    var blocked = false
    @State private var model = SwiftFunctionsModel()
    @State private var listWidth: CGFloat = 300
    @State private var draggedFrom: CGFloat?

    init(session: SwiftSession, blocked: Bool = false) {
        self.session = session
        self.blocked = blocked
    }

    /// The page with a state that a test prepared.
    init(session: SwiftSession, model: SwiftFunctionsModel) {
        self.session = session
        _model = State(initialValue: model)
    }

    /// Changes when a document that the page joins arrives or goes.
    private var documents: String {
        "\(session.fileName ?? "") \(session.architecture ?? "") "
            + "\(session.functions.value != nil) \(session.calls.value != nil)"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: Lumen.Space.s5) {
                SwiftPageHeader(title: "Functions & Calls", session: session, blocked: blocked)
                if session.fileName != nil, session.functions.value != nil {
                    if let calls = session.calls.value { SwiftCallNumbers(counts: calls.counts) }
                    controls
                }
            }
            .padding(.horizontal, Lumen.Space.s6)
            .padding(.vertical, Lumen.Space.s5)
            Divider()
            SwiftDocumentState(session: session, kind: .functions, load: session.functions, blocked: blocked) { _ in
                if let content = model.content {
                    if content.rows.isEmpty {
                        message("The function tables of this image list no function.")
                    } else {
                        columns
                    }
                } else {
                    ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .task(id: documents) {
            await model.load(names: session.functions.value?.1, calls: session.calls.value)
        }
        .onChange(of: session.route, initial: true) {
            guard case .function(let address) = session.route else { return }
            model.reveal(address)
            session.route = nil
        }
        .onChange(of: session.typeFilter, initial: true) { model.typeFilter = session.typeFilter }
        .onChange(of: model.typeFilter) {
            if model.typeFilter == nil { session.typeFilter = nil }
        }
    }

    private func message(_ text: String) -> some View {
        Text(text).foregroundStyle(.secondary).multilineTextAlignment(.center)
            .padding(Lumen.Space.s7)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var controls: some View {
        HStack(spacing: Lumen.Space.s7) {
            Picker("Show:", selection: $model.show) {
                ForEach(SwiftCallShow.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.segmented)
            .fixedSize()
            .disabled(session.calls.value == nil)
            .help(session.calls.value == nil ? "Read the function calls to choose by them." : "")
            Picker("Group by", selection: $model.grouping) {
                ForEach(SwiftFunctionGrouping.allCases) { Text($0.title).tag($0) }
            }
            .fixedSize()
        }
    }

    /// The list and the function. The divider is the page's, as on the Types page.
    private var columns: some View {
        GeometryReader { geometry in
            let widest = max(300, min(440, geometry.size.width - 420))
            let shown = min(max(listWidth, 300), widest)
            HStack(spacing: 0) {
                SwiftFunctionsList(model: model)
                    .frame(width: shown)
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
                SwiftFunctionColumn(session: session, model: model, blocked: blocked)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
    }
}

/// The numbers of the calls document, as it counts them.
struct SwiftCallNumbers: View {
    let counts: SwiftSlotCalls.Counts

    static func values(_ counts: SwiftSlotCalls.Counts) -> [(title: String, value: Int)] {
        [("Call sites", counts.sites), ("Proven", counts.state["proven"] ?? 0), ("Likely", counts.likely),
         ("Unknown", counts.state["unknown"] ?? 0)]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s3) {
            HStack(spacing: Lumen.Space.s7) {
                ForEach(Self.values(counts), id: \.title) {
                    SwiftNumber(number: .init(title: $0.title, value: $0.value))
                }
            }
            VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                if counts.likely > 0 { Text("Likely readings belong to unknown calls and prove nothing.") }
                if counts.outsideFunctions > 0 {
                    Text("\(counts.outsideFunctions.formatted()) indirect branches are in no function and are not listed.")
                }
                Text("Direct calls are not listed.")
            }
            .font(.caption).foregroundStyle(.secondary)
        }
    }

}

/// The left column: the filter and the functions. A table, so that only the rows on screen are built.
private struct SwiftFunctionsList: View {
    @Bindable var model: SwiftFunctionsModel

    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: Lumen.Space.s4) {
                TextField("Filter by name, address", text: $model.filter)
                    .textFieldStyle(.roundedBorder)
                if let type = model.typeFilter {
                    HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s4) {
                        Text("Functions of \(SwiftDeclaration.visible(type))")
                            .font(.callout).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Button("Show All") { model.typeFilter = nil }.buttonStyle(SwiftLinkStyle())
                    }
                }
            }
            .padding(Lumen.Space.s5)
            table
            .overlay {
                if model.isListed, model.items.isEmpty { empty }
            }
        }
    }

    private var table: some View {
        let items = model.items, isGrouped = model.grouping == .type
        return SwiftRowTable(
            version: model.listVersion, count: items.count, id: { items[$0].id },
            index: { id in items.firstIndex { $0.id == id } }, isSelectable: { !items[$0].isHeader },
            selection: model.selection.map { .function($0) }, reveals: model.reveals,
            choose: { model.choose($0) }
        ) { SwiftFunctionCell(item: items[$0], isGrouped: isGrouped) }
    }

    @ViewBuilder private var empty: some View {
        if !model.filter.isEmpty {
            SwiftFilterEmptyView(filter: SwiftDeclaration.visible(model.filter))
        } else {
            Text(model.show != .all ? "No function has a call of this kind." : "No function of this type is listed.")
                .foregroundStyle(.secondary).multilineTextAlignment(.center)
                .padding(Lumen.Space.s6)
        }
    }
}

private struct SwiftFunctionCell: View {
    let item: SwiftFunctionItem
    let isGrouped: Bool

    var body: some View {
        if item.isHeader {
            HStack(spacing: Lumen.Space.s3) {
                Image(systemName: item.isCollapsed ? "chevron.right" : "chevron.down")
                    .font(.caption).foregroundStyle(.secondary).frame(width: 12)
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.title).fontWeight(.semibold).lineLimit(3).fixedSize(horizontal: false, vertical: true)
                    if let about = item.subtitle {
                        Text(about).font(.caption).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.middle)
                    }
                }
            }
            .padding(.vertical, Lumen.Space.s3)
            .help(item.title)
        } else {
            VStack(alignment: .leading, spacing: 2) {
                Text(item.title).lineLimit(3).fixedSize(horizontal: false, vertical: true)
                if let subtitle = item.subtitle {
                    Text(subtitle).font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
                }
            }
            .padding(.leading, isGrouped ? Lumen.Space.s6 : 0)
            .padding(.vertical, Lumen.Space.s2)
            .help(item.title)
        }
    }
}

/// The right column: where the function is listed and its calls, or how far the calls are.
private struct SwiftFunctionColumn: View {
    let session: SwiftSession
    let model: SwiftFunctionsModel
    var blocked = false

    var body: some View {
        if session.calls.value != nil {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Lumen.Space.s5) {
                    if let detail = model.detail {
                        SwiftFunctionHead(session: session, detail: detail)
                        if let blocks = detail.blocks { calls(blocks) }
                    } else {
                        Text("Select a function to see its calls.").foregroundStyle(.secondary)
                    }
                }
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Lumen.Space.s6)
            }
        } else {
            VStack(alignment: .leading, spacing: 0) {
                if let detail = model.detail {
                    SwiftFunctionHead(session: session, detail: detail)
                        .textSelection(.enabled)
                        .padding(Lumen.Space.s6)
                    Divider()
                }
                pending.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    @ViewBuilder private func calls(_ blocks: [SwiftCallBlock]) -> some View {
        Text("CALLS").font(.caption).fontWeight(.semibold).foregroundStyle(.secondary)
            .padding(.top, Lumen.Space.s4)
        if blocks.isEmpty {
            VStack(alignment: .leading, spacing: Lumen.Space.s3) {
                Text("This function has no call through a register or a table.")
                Text("Direct calls are not listed.").font(.caption).foregroundStyle(.secondary)
            }
        } else {
            ForEach(blocks) { SwiftCallBlockView(session: session, function: model.detail?.address, block: $0) }
        }
    }

    /// Everything the calls can be before they are read.
    @ViewBuilder private var pending: some View {
        let fileName = session.fileName ?? ""
        switch session.calls {
        case .notRead:
            ScrollView {
                VStack(spacing: Lumen.Space.s5) {
                    Text("Calls are not read yet.").font(.headline)
                    Text("Reading the calls of a large app can take several minutes. You can use the other pages while it runs.")
                        .foregroundStyle(.secondary).multilineTextAlignment(.center)
                        .frame(maxWidth: 360)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Read Function Calls") { session.request(.calls) }
                        .buttonStyle(.borderedProminent).disabled(blocked)
                }
                .padding(Lumen.Space.s7)
                .frame(maxWidth: .infinity)
            }
        case .waiting:
            SwiftWaitingView(other: session.running ?? .types, fileName: fileName) { session.cancel(.calls) }
        case .reading(let progress):
            SwiftReadingView(kind: .calls, fileName: fileName, progress: progress) { session.cancel(.calls) }
        case .failed(let sentence):
            SwiftRefusedBanner(kind: .calls, sentence: sentence) { session.request(.calls) }
                .padding(Lumen.Space.s6)
                .frame(maxHeight: .infinity, alignment: .top)
        case .cancelled:
            SwiftCancelledView { session.request(.calls) }
        case .unavailable:
            SwiftSavedOnlyView(kind: .calls)
        case .read:
            EmptyView()
        }
    }
}

private struct SwiftFunctionHead: View {
    let session: SwiftSession
    let detail: SwiftFunctionDetail

    var body: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s4) {
            Text(detail.title).font(.title2).fontWeight(.semibold)
                .fixedSize(horizontal: false, vertical: true)
            Text(detail.subtitle).font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                // By position: two entries can be listed in the same words.
                ForEach(detail.listed.indices, id: \.self) {
                    Text(detail.listed[$0]).fixedSize(horizontal: false, vertical: true)
                }
            }
            ForEach(detail.owners) { owner in
                // The title has the name, which can be long.
                Button(detail.owners.count == 1 ? "Show its type ›" : "Show type \(owner.name) ›") {
                    session.follow(.type(owner.typeName), from: .function(detail.address))
                }
                .buttonStyle(SwiftLinkStyle())
                .multilineTextAlignment(.leading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One call site: its address, then what is proven or unknown, then, apart, what is only likely.
private struct SwiftCallBlockView: View {
    let session: SwiftSession
    let function: UInt64?
    let block: SwiftCallBlock

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
            Text(block.address).font(.system(.callout, design: .monospaced))
                .frame(minWidth: 96, alignment: .leading)
                .fixedSize()
            VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                Text(block.state).fontWeight(.medium).fixedSize(horizontal: false, vertical: true)
                lines(block.lines)
                if let title = block.likelyTitle {
                    VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                        Text(title).fixedSize(horizontal: false, vertical: true)
                        lines(block.likely).padding(.leading, Lumen.Space.s5)
                    }
                    .foregroundStyle(.secondary)
                    .padding(.leading, Lumen.Space.s5)
                    .padding(.top, Lumen.Space.s3)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.bottom, Lumen.Space.s3)
    }

    private func lines(_ lines: [SwiftCallLine]) -> some View {
        // Lazy: a call can reach a great many functions. By position: two lines can have the same words.
        LazyVStack(alignment: .leading, spacing: Lumen.Space.s2) {
            ForEach(lines.indices, id: \.self) { index in
                let line = lines[index]
                Group {
                    if let target = line.target {
                        Button("\(line.text) ›") {
                            session.follow(.function(target), from: function.map { .function($0) })
                        }
                        .buttonStyle(SwiftLinkStyle())
                        .multilineTextAlignment(.leading)
                    } else {
                        Text(line.text)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, line.isIndented ? Lumen.Space.s5 : 0)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}
