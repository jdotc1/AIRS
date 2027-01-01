import AppKit
import SwiftUI
import LumenUI
import LumenTokens
import AIRSCore

/// The cards of the selected entry.
struct SwiftTypesDetailColumn: View {
    @Bindable var workspace: SwiftTypesWorkspace

    var body: some View {
        if let detail = workspace.detail {
            ScrollView {
                VStack(alignment: .leading, spacing: Lumen.Space.s5) {
                    title(detail)
                    declaration(detail)
                    ForEach(detail.bodies) { viewStructure($0, of: detail) }
                    SwiftTypesRecordCards(facts: detail.facts, gaps: detail.gaps)
                }
                .padding(Lumen.Space.s6)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // A new entry starts at the top with every row of its outline open.
            .id(detail.id)
        } else {
            LumenEmptyState("Select a type to read its declaration.", prominence: .inline)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func title(_ detail: SwiftTypesDetail) -> some View {
        HStack(alignment: .top, spacing: Lumen.Space.s5) {
            VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                Text(detail.title).font(.title2.weight(.semibold))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .help(SwiftDeclaration.visible(detail.fullName))
                Text([detail.kind.title, detail.module, detail.isPrivate ? "private" : nil]
                        .compactMap { $0 }.joined(separator: " · "))
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let name = functionsType(detail) {
                Button("Show its functions") {
                    workspace.session.showFunctions(of: name)
                }
            }
            Button("Copy", systemImage: "doc.on.doc") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(detail.copyText, forType: .string)
            }
            .help("Copy the whole declaration")
        }
    }

    /// A class has method tables to show, and so may a structure through its conformances.
    private func functionsType(_ detail: SwiftTypesDetail) -> String? {
        !workspace.isSaved && (detail.kind == .class || detail.kind == .structure) ? detail.fullName : nil
    }

    private func declaration(_ detail: SwiftTypesDetail) -> some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s5) {
            HStack(spacing: Lumen.Space.s5) {
                Text("Declaration").font(.headline)
                Spacer(minLength: Lumen.Space.s4)
                Picker("Names:", selection: $workspace.names) {
                    Text("Short").tag(SwiftNameStyle.Choice.short)
                    Text("Full").tag(SwiftNameStyle.Choice.full)
                }
                .fixedSize()
            }
            SwiftTypesCode(declaration: detail.declaration)
            if detail.isCut {
                Text("A long type is cut here. Copy and the export hold all of it.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .lumenCard(padding: Lumen.Space.s6)
    }

    private func viewStructure(_ structure: SwiftTypesDetail.Body, of detail: SwiftTypesDetail) -> some View {
        SectionCard(structure.title) {
            if let failure = structure.failure {
                Text("The type of this body was not read: \(failure).").font(.callout)
            } else {
                SwiftTypesOutline(nodes: structure.nodes, select: workspace.select(linked:))
                if let address = detail.viewDescriptor, !workspace.isSaved {
                    Button("Show in Views & Buttons") {
                        workspace.session.follow(.view(address), from: .type(detail.fullName))
                    }
                    .buttonStyle(.link)
                }
                Text("The image records the type of this view's body. Texts, sizes and colors are not part of a type.")
                    .font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// What the records of the entry say and what of them was not read.
struct SwiftTypesRecordCards: View {
    let facts: [SwiftTypesDetail.Fact]
    let gaps: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: Lumen.Space.s5) {
            // Lazy rows: a type has any number of fields, and there is one line for each that was not read.
            SectionCard("Record") {
                LazyVStack(alignment: .leading, spacing: 14) {
                    ForEach(facts.indices, id: \.self) { index in
                        FactRow(label: facts[index].label, value: facts[index].value, monospaced: true)
                    }
                }
            }
            if !gaps.isEmpty {
                SectionCard("Not read") {
                    LazyVStack(alignment: .leading, spacing: 14) {
                        ForEach(gaps.indices, id: \.self) { index in
                            Text(gaps[index]).font(.callout).textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
            }
        }
    }
}

/// The declaration with syntax colors. A long line scrolls sideways and is never cut by the card.
private struct SwiftTypesCode: View {
    let declaration: SwiftDeclaration
    @Environment(\.lumenPalette) private var palette
    @State private var width: CGFloat = 0

    var body: some View {
        ScrollView(.horizontal) {
            LumenCodeListing(declaration.lines.map { line in
                line.map { LumenCodeRun($0.text, Self.token($0.role)) }
            })
            .frame(minWidth: width, alignment: .leading)
            .background(palette[.bgCanvas])
        }
        .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
        // In the light theme the ground of code is as white as the card, so the area needs an edge.
        .overlay { RoundedRectangle(cornerRadius: 6, style: .continuous).strokeBorder(palette[.borderSubtle]) }
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }

    private static func token(_ role: SwiftDeclaration.Role) -> LumenToken {
        switch role {
        case .keyword: LumenToken.Code.keyword
        case .type: LumenToken.Code.type
        case .name: LumenToken.Code.function
        case .parameter: LumenToken.Code.variable
        case .number: LumenToken.Code.number
        case .comment: LumenToken.Code.comment
        case .plain: LumenToken.Code.punctuation
        }
    }
}

/// The outline of one body as indented rows. A row with children can be closed.
private struct SwiftTypesOutline: View {
    let nodes: [SwiftTypesDetail.Node]
    let select: (String) -> Void
    @State private var closed: Set<Int> = []

    private var shown: [SwiftTypesDetail.Node] {
        var shown: [SwiftTypesDetail.Node] = []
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

    private func row(_ node: SwiftTypesDetail.Node) -> some View {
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
                heading(node)
                if let modifiers = node.modifiers {
                    Text(modifiers).font(.callout).foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .help(node.types ?? modifiers)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // Deep trees stop indenting before the text is squeezed.
        .padding(.leading, CGFloat(min(node.depth, 12)) * 18)
    }

    @ViewBuilder
    private func heading(_ node: SwiftTypesDetail.Node) -> some View {
        let role = Text(node.role.map { $0 + "  " } ?? "").foregroundStyle(.secondary)
        let detail = Text(node.detail.map { "  " + $0 } ?? "").foregroundStyle(.secondary)
        if let link = node.link {
            HStack(alignment: .firstTextBaseline, spacing: 0) {
                role
                Button(node.title) { select(link) }.buttonStyle(.link)
                    .lineLimit(1).truncationMode(.middle).help(node.title)
                detail.lineLimit(1).truncationMode(.middle).help(node.detail ?? node.title)
            }
        } else {
            Text("\(role)\(node.title)\(detail)")
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
