import SwiftUI
import LumenTokens
import LumenUI
import AIRSCore

/// The counts the overview shows after a read.
struct SwiftTablesSummary: Equatable {
    let matched: Int
    let eligible: Int
    let excluded: SwiftExcludedBoundaries
    let everyListedTableRead: Bool
    var hasSwiftSections = true
}

extension SwiftTablesSummary {
    init(_ roles: SwiftFunctionRoles) {
        self.init(matched: roles.matched, eligible: roles.eligible,
                  excluded: roles.excludedSummary, everyListedTableRead: roles.everyListedTableRead,
                  hasSwiftSections: roles.hasSwiftSections)
    }
}

enum SwiftTablesCardState: Equatable {
    case none
    case reading
    case read(SwiftTablesSummary, source: String)
    case failed(String)

    init(_ state: SwiftRolesState) {
        switch state {
        case .none: self = .none
        case .reading: self = .reading
        case .read(let roles, let source): self = .read(SwiftTablesSummary(roles), source: source)
        case .failed(let reason): self = .failed(reason)
        }
    }
}

struct SwiftTablesCard: View {
    let state: SwiftTablesCardState
    let read: () -> Void

    var body: some View {
        SectionCard("Swift tables") {
            switch state {
            case .none:
                note("A Swift binary lists some of its functions in tables. Read them from the binary this report describes to see them beside its functions.")
                readButton
            case .reading:
                HStack(spacing: Lumen.Space.s3) {
                    ProgressView().controlSize(.small)
                    note("Reading Swift tables…")
                }
            case .read(let summary, let source):
                if summary.hasSwiftSections {
                    counts(summary, source: source)
                } else {
                    FactRow(label: "Read from", value: source)
                    note("This image has no Swift tables.")
                }
            case .failed(let reason):
                Text("No Swift tables were read. \(reason)")
                    .font(.callout).foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                readButton
            }
        }
    }

    private var readButton: some View {
        Button("Read Swift Tables from Binary…", action: read)
    }

    private func note(_ text: String) -> some View {
        Text(text).font(.callout).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func functions(_ count: Int) -> String {
        "\(count.formatted()) \(count == 1 ? "function" : "functions")"
    }

    @ViewBuilder
    private func counts(_ summary: SwiftTablesSummary, source: String) -> some View {
        FactRow(label: "Read from", value: source)
        FactRow(label: "Matched", value: summary.eligible == 0 ? "No eligible functions"
                : "\(summary.matched.formatted()) of \(summary.eligible.formatted()) eligible \(summary.eligible == 1 ? "function" : "functions")")
        ForEach(summary.excluded.largest, id: \.name) { source in
            FactRow(label: "Not eligible", value: "\(functions(source.findings)) with boundary source \(readableToken(source.name))")
        }
        if summary.excluded.otherSources > 0 {
            let others = summary.excluded.otherSources
            FactRow(label: "Not eligible", value: "\(functions(summary.excluded.otherFindings)) with \(others.formatted()) other boundary \(others == 1 ? "source" : "sources")")
        }
        if !summary.everyListedTableRead {
            note("Some tables or entries were not read.")
        }
        note("A function is eligible when its boundary comes from LC_FUNCTION_STARTS and its section has no embedded data and no relocations. A function without an entry may still be a method or a witness.")
    }
}

/// The entries of one finding, made only as far as they are shown.
struct SwiftFindingRoles {
    let count: Int
    let first: (Int) -> [SwiftFunctionRole]
}

struct SwiftRolesCard: View {
    static let step = 50
    let roles: SwiftFindingRoles
    @State private var limit = SwiftRolesCard.step

    var body: some View {
        SectionCard("Swift tables") {
            let shown = roles.first(limit)
            if roles.count > 1 {
                Text("\(roles.count.formatted()) entries lead to the start of this function, in document order. None is preferred.")
                    .font(.callout).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            LazyVStack(alignment: .leading, spacing: Lumen.Space.s6) {
                ForEach(shown) { role in
                    if role.id != shown.first?.id { Divider() }
                    VStack(alignment: .leading, spacing: Lumen.Space.s5) {
                        Text(role.summary)
                            .font(.callout.weight(.semibold))
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        ForEach(role.facts) { fact in
                            FactRow(label: fact.label, value: fact.value, monospaced: fact.value.hasPrefix("0x"))
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if roles.count > shown.count {
                HStack(spacing: Lumen.Space.s4) {
                    Button("Show More") { limit += Self.step }
                    Text("Showing \(shown.count.formatted()) of \(roles.count.formatted())")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}
