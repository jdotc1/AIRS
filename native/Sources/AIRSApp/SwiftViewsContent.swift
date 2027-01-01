import Foundation
import Observation
import AIRSCore

/// Names and addresses as the pages of part of the file write them.
enum SwiftPageText {
    static func address(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }

    /// A spelled name without its generic arguments.
    static func withoutArguments(_ name: String) -> String {
        var depth = 0
        var kept = String.UnicodeScalarView()
        var before: Unicode.Scalar = " "
        for scalar in name.unicodeScalars {
            if scalar == "<" { depth += 1 } else if scalar == ">" && before != "-" { depth -= 1 } else if depth <= 0 { kept.append(scalar) }
            before = scalar
        }
        return String(kept)
    }

    /// The short name of a spelled type. The opaque result of a method of `View` is the method's name.
    static func short(_ type: String) -> String {
        if type.hasPrefix("<<opaque"), let found = type.range(of: "SwiftUI.View.", options: .backwards) {
            let method = type[found.upperBound...].prefix { $0.isLetter || $0.isNumber || $0 == "_" }
            if !method.isEmpty { return "." + method }
        }
        let plain = withoutArguments(type)
        return SwiftDeclaration.visible(SwiftTypesName(plain.isEmpty ? type : plain).short)
    }

    /// `(Text, Button, Text)` of a spelled tuple type; nil when the text is no tuple.
    static func tuple(_ type: String) -> String? {
        guard type.hasPrefix("("), type.hasSuffix(")") else { return nil }
        var depth = 0
        var parts = [String.UnicodeScalarView()]
        var before: Unicode.Scalar = " "
        for scalar in type.unicodeScalars.dropFirst().dropLast() {
            if "<([".unicodeScalars.contains(scalar) { depth += 1 }
            if ">)]".unicodeScalars.contains(scalar) && before != "-" { depth -= 1 }
            if scalar == "," && depth == 0 {
                parts.append(String.UnicodeScalarView())
            } else {
                parts[parts.count - 1].append(scalar)
            }
            before = scalar
        }
        return "(" + parts.map { short(String($0).trimmingCharacters(in: .whitespaces)) }.joined(separator: ", ") + ")"
    }
}

/// One line of a detail, with the place it leads to.
struct SwiftPageLine: Sendable, Equatable {
    var text: String
    var route: SwiftRoute?

    init(_ text: String, _ route: SwiftRoute? = nil) {
        self.text = text
        self.route = route
    }
}

/// What the Views & Buttons page shows of one view tree document. Nothing here is counted by the page.
struct SwiftViewsContent: Sendable {
    struct Root: Identifiable, Sendable, Equatable {
        /// The id of the root row.
        let id: Int
        let isApp: Bool
        let descriptor: UInt64?
        let address: UInt64?
        let title: String
        let fullName: String
        /// The names, literals and titles under the root, in lowercase.
        let key: String
    }

    struct Count: Sendable, Equatable {
        let role: String
        /// The role as the document writes it.
        let code: String
        let count: Int
    }

    struct Declined: Sendable, Equatable {
        let sentence: String
        let place: String?
    }

    struct Node: Identifiable, Sendable, Equatable {
        let id: Int
        let depth: Int
        let role: String?
        let title: String
        /// What the type does not say about this place, or why it is unknown.
        let note: String?
        let help: String
        let route: SwiftRoute?
        var hasChildren: Bool
    }

    struct Action: Identifiable, Sendable, Equatable {
        let id: Int
        var title: String?
        var identifier: String?
        var runs: [SwiftPageLine] = []
        var keeps: [SwiftPageLine] = []
        var position = ""
        var isShared = false
    }

    struct Literal: Identifiable, Sendable, Equatable {
        let id: Int
        let text: String
    }

    struct Detail: Sendable, Equatable {
        let root: Root
        var nodes: [Node] = []
        var actions: [Action] = []
        var closures: [Action] = []
        var literals: [Literal] = []
        var isShared = false
        /// Some node has no arguments or modifiers, which no type records.
        var lacksArguments = false
    }

    let document: SwiftViewTrees
    let roots: [Root]
    let unknownCounts: [Count]
    let actionCount: Int?
    let declined: [Declined]
    private let children: [Int: [Int]]

    init(_ document: SwiftViewTrees) {
        self.document = document
        var children: [Int: [Int]] = [:]
        // A row follows its parent, so the root of the parent is known.
        var rootOf = [Int](repeating: 0, count: document.rows.count)
        var words: [Int: [String]] = [:]
        for (id, row) in document.rows.enumerated() {
            if let parent = row.parent, parent >= 0, parent < id {
                children[parent, default: []].append(id)
                rootOf[id] = rootOf[parent]
            } else {
                rootOf[id] = id
            }
            if let value = row.value { words[rootOf[id], default: []].append(value) }
        }
        self.children = children
        roots = document.rows.indices.compactMap { id in
            let row = document.rows[id]
            guard row.parent == nil, let type = row.type else { return nil }
            let full = SwiftDeclaration.visible(type)
            return Root(id: id, isApp: row.kind == "app", descriptor: row.descriptor, address: row.address,
                        title: SwiftPageText.short(type), fullName: full,
                        key: ([full] + (words[id] ?? [])).joined(separator: "\n").lowercased())
        }
        let counts = document.counts
        unknownCounts = counts.keys.filter { $0.hasPrefix("unknown:") }.sorted().map {
            let code = String($0.dropFirst(8))
            return Count(role: SwiftReasonWords.word(SwiftReasonWords.unknownPlaces, code), code: code,
                         count: counts[$0] ?? 0)
        }
        actionCount = counts["action"]
        declined = document.declined.map {
            Declined(sentence: SwiftReasonWords.declinedBody($0.reason),
                     place: $0.descriptor.map { "Type at " + SwiftPageText.address($0) }
                        ?? $0.record.map { "Record at " + SwiftPageText.address($0) })
        }
    }

    func root(descriptor: UInt64) -> Root? { roots.first { $0.descriptor == descriptor } }

    static func filter(_ roots: [Root], _ text: String) -> [Root] {
        let sought = text.lowercased()
        return sought.isEmpty ? roots : roots.filter { $0.key.contains(sought) }
    }

    func detail(_ id: Int) -> Detail? {
        guard let root = roots.first(where: { $0.id == id }) else { return nil }
        var detail = Detail(root: root)
        detail.isShared = document.rows[id].evidence.contains("sharedFunction")
        tree(under: id, depth: 0, into: &detail.nodes)
        detail.lacksArguments = hasFoldedArguments(under: id)
        for child in children[id] ?? [] {
            let row = document.rows[child]
            switch row.kind {
            case "action": detail.actions.append(action(child))
            case "closure": detail.closures.append(action(child))
            case "literal":
                detail.literals.append(Literal(id: child, text: Self.quoted(row.value ?? "")))
            default: break
            }
        }
        if !detail.isShared {
            detail.isShared = (detail.actions + detail.closures).contains(where: \.isShared)
        }
        return detail
    }

    static func quoted(_ text: String) -> String { "“" + SwiftDeclaration.visible(text) + "”" }

    private static let roleOrder = ["label", "icon", "body", "content", "case", "generic", "modifier"]
    /// The unknown edges that every node of a kind has: they are a note of the node and no row of their own.
    private static let folded = ["arguments", "modifiers", "condition", "count"]

    private static func isCode(_ kind: String) -> Bool { kind == "action" || kind == "closure" || kind == "literal" }

    private func isFolded(_ row: SwiftViewTrees.Row) -> Bool {
        row.kind == "unknown" && row.reason == "notInType" && Self.folded.contains(row.role ?? "")
    }

    private func hasFoldedArguments(under id: Int) -> Bool {
        (children[id] ?? []).contains { child in
            let row = document.rows[child]
            if isFolded(row) { return row.role == "arguments" || row.role == "modifiers" }
            return hasFoldedArguments(under: child)
        }
    }

    private func treeChildren(_ id: Int) -> [Int] {
        (children[id] ?? []).filter { !Self.isCode(document.rows[$0].kind) && !isFolded(document.rows[$0]) }
            .sorted { first, second in
                let a = document.rows[first], b = document.rows[second]
                let left = Self.roleOrder.firstIndex(of: a.role ?? "") ?? Self.roleOrder.count
                let right = Self.roleOrder.firstIndex(of: b.role ?? "") ?? Self.roleOrder.count
                return (left, a.order ?? 0, first) < (right, b.order ?? 0, second)
            }
    }

    private func tree(under id: Int, depth: Int, into nodes: inout [Node]) {
        for child in treeChildren(id) {
            let row = document.rows[child]
            let missing = (children[child] ?? []).map { document.rows[$0] }.filter(isFolded).compactMap(\.role)
            var notes: [String] = []
            // Arguments and modifiers are said once for the whole card.
            if missing.contains("condition") { notes.append("Its condition is not part of the type") }
            if missing.contains("count") { notes.append("Its repeat count is not part of the type") }
            let title: String
            switch row.kind {
            case "unknown":
                title = "Unknown: " + SwiftReasonWords.word(SwiftReasonWords.unknownRows, row.reason ?? "")
                if let type = row.type { notes.append(SwiftDeclaration.visible(type)) }
            case "choice":
                title = row.mayBeEmpty ? "One of these, or nothing:" : "One of:"
            case "foreach":
                title = "Repeated for each item"
            default:
                title = row.type.map(SwiftPageText.short)
                    ?? SwiftReasonWords.word(SwiftReasonWords.treeKinds, row.kind)
            }
            let role = row.role == "body" ? nil : row.role.map { SwiftReasonWords.word(SwiftReasonWords.roles, $0) }
            let linked = (row.kind == "view" || row.kind == "scene") && row.descriptor != nil
            nodes.append(Node(
                id: child, depth: depth, role: role, title: title,
                note: notes.isEmpty ? nil : notes.joined(separator: "\n"),
                help: SwiftDeclaration.visible(row.type ?? title),
                route: linked ? row.type.map { .type(SwiftPageText.withoutArguments($0)) } : nil,
                hasChildren: !treeChildren(child).isEmpty))
            tree(under: child, depth: depth + 1, into: &nodes)
        }
    }

    private func action(_ id: Int) -> Action {
        let row = document.rows[id]
        var action = Action(id: id)
        action.isShared = row.evidence.contains("sharedFunction")
        var unlisted = false
        for child in children[id] ?? [] {
            let under = document.rows[child]
            if under.kind == "literal", under.role == "title" { action.title = Self.quoted(under.value ?? "") }
            if under.kind == "literal", under.role == "id" { action.identifier = Self.quoted(under.value ?? "") }
            if under.kind == "unknown", under.reason == "unlistedInitializer" { unlisted = true }
        }
        func link(_ text: String, _ address: UInt64) -> SwiftPageLine {
            SwiftPageLine(text + " " + SwiftPageText.address(address), .function(address))
        }
        if let function = row.function {
            action.runs.append(link(row.forwarder == nil ? "Runs function" : "Enters function", function))
            if row.forwarder != nil {
                action.runs.append(SwiftPageLine("It takes the captured values first"))
            }
            if let target = row.branchesTo { action.runs.append(link("It goes on to function", target)) }
        } else if let source = row.actionSource {
            let name = SwiftPageText.short(source.type) + "." + SwiftDeclaration.visible(source.field)
            action.runs.append(SwiftPageLine("Runs the function stored in \(name); which value of it is not known.",
                                             .type(SwiftPageText.withoutArguments(source.type))))
        } else {
            let why = row.unknownSourceReason.map { SwiftReasonWords.word(SwiftReasonWords.sourceUnknown, $0) }
                ?? (unlisted ? SwiftReasonWords.word(SwiftReasonWords.unknownRows, "unlistedInitializer") : nil)
            action.runs.append(SwiftPageLine(why.map { "Function not known: \($0)" } ?? "Function not known"))
        }
        switch row.captures {
        case nil: break
        case .some(.none): action.keeps.append(SwiftPageLine("Keeps nothing"))
        case .some(.unknown): action.keeps.append(SwiftPageLine("What it keeps is not known"))
        case .some(.types(let captures)): action.keeps = captures.map(Self.keeps)
        }
        let made = row.kind == "closure" ? "scene" : "button"
        switch row.slotFlow {
        case .slot(let element, let tupleType, _, _, let modifiers, let conditional)?:
            let tuple = tupleType.flatMap(SwiftPageText.tuple) ?? "a tuple"
            action.position = "Position: item \(element + 1) of \(tuple)"
                + (modifiers.isEmpty ? "" : ", with modifiers applied")
                + (conditional ? ", when the \(made) is made" : "")
        case .result(let function, let modifiers)?:
            action.position = "Position: what "
                + (function.map { "function " + SwiftPageText.address($0) } ?? "the function") + " returns"
                + (modifiers.isEmpty ? "" : ", with modifiers applied")
        case .unknown(let reason)?:
            action.position = "Position not known: " + SwiftReasonWords.word(SwiftReasonWords.slotUnknown, reason)
        case nil:
            break
        }
        return action
    }

    private static func keeps(_ capture: SwiftViewTrees.Captures.Capture) -> SwiftPageLine {
        let stored = capture.stored
        let start = "Keeps " + SwiftPageText.short(capture.type)
        let at = stored.address.map(SwiftPageText.address) ?? "an unstated address"
        switch stored.kind {
        case "constant": return SwiftPageLine(start + ": the constant bytes " + (stored.bytes ?? ""))
        case "string": return SwiftPageLine(start + ": " + quoted(stored.text ?? ""))
        case "argument": return SwiftPageLine(start + ": from the function's own arguments")
        case "address":
            return SwiftPageLine(start + ": the address " + at,
                                 stored.isFunction ? stored.address.map { .function($0) } : nil)
        case "box": return SwiftPageLine(start + ": a box made at " + at)
        case "result":
            return SwiftPageLine(start + ": what the call of "
                + (stored.symbol.map(SwiftDeclaration.visible) ?? "the function called") + " at " + at + " gives")
        default:
            let why = SwiftReasonWords.word(SwiftReasonWords.captureUnknown, stored.reason ?? "")
            return SwiftPageLine(start + ": value not known, " + why)
        }
    }
}

/// The list, its filter and the selected view. The content and the details are made off the main actor.
@Observable @MainActor
final class SwiftViewsModel {
    private(set) var content: SwiftViewsContent?
    var filter = "" {
        didSet { if filter != oldValue { refilter(after: .milliseconds(150)) } }
    }
    private(set) var shown: [SwiftViewsContent.Root] = [] {
        didSet {
            let apps = shown.filter(\.isApp), others = shown.filter { !$0.isApp }
            lines = SwiftSectionLines([("App", apps), ("Views and scenes", others)].filter { !$0.1.isEmpty },
                                      lines.version + 1)
        }
    }
    /// The titles and roots of `shown` as the list numbers them.
    private(set) var lines = SwiftSectionLines<SwiftViewsContent.Root>([], 0)
    var selection: Int? {
        didSet { if selection != oldValue { makeDetail() } }
    }
    private(set) var detail: SwiftViewsContent.Detail?
    /// Goes up when a link selected a row that the list has to scroll to.
    private(set) var reveals = 0

    @ObservationIgnored private var filtering: Task<Void, Never>?
    @ObservationIgnored private var detailing: Task<Void, Never>?

    func load(_ document: SwiftViewTrees) async {
        let made = await Task.detached { SwiftViewsContent(document) }.value
        content = made
        shown = made.roots
        selection = made.roots.first?.id
    }

    /// Selects the root of a followed link and lifts a filter that would hide it.
    func select(descriptor: UInt64) {
        guard let root = content?.root(descriptor: descriptor) else { return }
        filter = ""
        filtering?.cancel()
        shown = content?.roots ?? []
        selection = root.id
        reveals += 1
    }

    private func refilter(after delay: Duration) {
        filtering?.cancel()
        guard let roots = content?.roots else { return }
        let text = filter
        filtering = Task {
            do { try await Task.sleep(for: delay) } catch { return }
            let found = await Task.detached { SwiftViewsContent.filter(roots, text) }.value
            guard !Task.isCancelled else { return }
            shown = found
            if !found.contains(where: { $0.id == selection }), let first = found.first { selection = first.id }
        }
    }

    private func makeDetail() {
        detailing?.cancel()
        guard let content, let id = selection else { detail = nil; return }
        detailing = Task {
            let made = await Task.detached { content.detail(id) }.value
            if !Task.isCancelled { detail = made }
        }
    }

    func waitUntilSettled() async {
        await filtering?.value
        await detailing?.value
    }
}
