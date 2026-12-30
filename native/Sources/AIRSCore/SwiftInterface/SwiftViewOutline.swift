/// The structure of a SwiftUI view, read from the text of its `Body` type: containers, conditions,
/// modifiers and the app's own views, in order.
///
/// A type is taken as a view only where a declaration says that it stands for one. What the type does not
/// say is left in `detail` or in a modifier's `typeText`; nothing is guessed from a name.
public struct SwiftViewOutline: Sendable, Equatable {
    public let rows: [Row] // preorder

    public struct Row: Identifiable, Sendable, Equatable {
        public let id: Int // position in `rows`
        public let depth: Int
        public let role: String? // "label", "destination", "else", ".sheet", …; nil for plain content
        public let title: String
        public let detail: String?
        public let typeName: String? // full name of the nominal type, so that a page can link the app's own views
        public let modifiers: [Modifier] // in the order in which they are applied
    }

    public struct Modifier: Sendable, Equatable {
        public let name: String // the modifiers of a row are cut as the one text that they are on a page
        public let typeText: String // the recorded type; a long argument is written `…`
        public let isKnown: Bool // from the table or from a symbol, not just the type's name
    }

    /// A type parameter of a type that SwiftUI does not declare.
    public struct Parameter: Sendable, Equatable {
        public let name: String
        public let holdsViews: Bool

        public init(name: String, holdsViews: Bool) {
            self.name = name
            self.holdsViews = holdsViews
        }
    }

    /// `text` is the text of a `Body` type. `parameters` gives the type parameters of another type by its
    /// full name, outer ones first; without them its arguments stay in `detail`. `isView` says whether the
    /// type of a full name conforms to a view protocol, so that it is a row where a call takes it.
    public init(_ text: String, parameters: (String) -> [Parameter]? = { _ in nil },
                isView: (String) -> Bool = { _ in false }) {
        var builder = SwiftViewOutlineBuilder(textBytes: text.utf8.count)
        if text.isEmpty {
            rows = []
        } else if SwiftViewOutlineBuilder.canTakeApart(text) {
            builder.build(SwiftTypeText(text), parameters, isView)
            rows = builder.rows
        } else {
            rows = [Row(id: 0, depth: 0, role: nil, title: SwiftViewOutlineBuilder.cut(text), detail: nil,
                        typeName: nil, modifiers: [])]
        }
    }
}

private struct SwiftViewOutlineBuilder {
    typealias Child = (role: String?, type: SwiftTypeText)
    typealias Parameter = SwiftViewOutline.Parameter
    typealias Lookup = (String) -> [Parameter]?

    private struct Known: Sendable {
        let functions: [String] // more than one when they return the same type
        let parameters: [Parameter] // empty unless one of them holds views
        var name: String { functions.map { "." + $0 }.joined(separator: " or ") }
    }

    /// A call that the type records as an opaque result of a protocol extension.
    private struct Member {
        let protocolName: String
        let function: String? // nil when the descriptor is in the image and so has no symbol
        let module: String? // that declares the function, when it is not SwiftUI
        let owner: String
        let index: String
        let arguments: [SwiftTypeText]
    }

    private static let rowLimit = 20_000
    private static let shortText = 200
    private static let longestText = 400 // where the page cuts a type of a declaration
    private static let modules = ["SwiftUI.", "SwiftUICore."]
    private static let viewProtocols: Set<SMBytes> = ["View", "Scene", "Commands", "ToolbarContent", "TableRowContent",
        "TableColumnContent", "DynamicViewContent", "Shape", "InsettableShape", "ShapeView"]
    private static let stackLayouts: [SMBytes: String] = ["_VStackLayout": "VStack", "_HStackLayout": "HStack", "_ZStackLayout": "ZStack"]

    // The tables are read on first use.
    private static let containers: [SMBytes: [Parameter]] = Dictionary(SwiftViewNames.containers.map { row in
        let words = row.split(separator: " ")
        return (SMBytes(String(words[0])), words.dropFirst().map(parameter))
    }, uniquingKeysWith: { first, _ in first })
    private static let leaves: Set<SMBytes> = Set(SwiftViewNames.leaves.map { SMBytes($0) })
    private static let modifiers: [SMBytes: Known] = Dictionary(SwiftViewNames.modifiers.map { row in
        let words = row.split(separator: " ")
        return (SMBytes(String(words[0])), Known(functions: words[1].split(separator: "|").map(String.init),
                                        parameters: words.dropFirst(2).map(parameter)))
    }, uniquingKeysWith: { first, _ in first })
    /// `View.name(labels:)` and the number of type parameters, to the mark of each.
    private static let functions: [SMBytes: [Character]] = Dictionary(SwiftViewNames.functions.map { row in
        let words = row.split(separator: " ")
        return (SMBytes("\(words[0]) \(words[1].count)"), Array(words[1]))
    }, uniquingKeysWith: { first, _ in first })

    private static func parameter(_ word: Substring) -> Parameter {
        word.hasPrefix("*") ? Parameter(name: String(word.dropFirst()), holdsViews: true)
            : Parameter(name: String(word), holdsViews: false)
    }

    private(set) var rows: [SwiftViewOutline.Row] = []
    private var pending: [(type: SwiftTypeText, depth: Int, role: String?)] = []
    /// What may still be parsed again of types that were too deep for one pass.
    private var reparseBudget: Int
    private var declaredViews: [SMBytes: Bool] = [:]

    init(textBytes: Int) { reparseBudget = textBytes * 4 }

    /// A text that does not close what it opens, or that stacks `?` without end, can make the parser
    /// slow or exhaust the stack. No compiler writes such a type.
    static func canTakeApart(_ text: String) -> Bool {
        let bytes = Array(text.utf8)
        var open: [UInt8] = []
        var marks = 0, backticks = 0, guillemets = 0, at = 0
        // What the parser searches for, and the end of each. It must come before the next start, or every
        // start would be searched to the end of the text.
        let searched: [(start: [UInt8], end: [UInt8])] = [("<<opaque return type ", ">>."), ("(extension in ", "):"),
            ("related decl '", "' for ")].map { (Array($0.0.utf8), Array($0.1.utf8)) }
        var isAwaited = Array(repeating: false, count: searched.count)
        while at < bytes.count {
            let byte = bytes[at]
            for (index, part) in searched.enumerated() {
                if isAwaited[index], byte == part.end[0], bytes[at...].starts(with: part.end) { isAwaited[index] = false }
                if byte == part.start[0], bytes[at...].starts(with: part.start) {
                    guard !isAwaited[index] else { return false }
                    isAwaited[index] = true
                }
            }
            // Every `?` nests the type once more, and nothing bounds that in the parser.
            if byte == 0x3F || byte == 0x21 { marks += 1 }
            guard marks <= 1_000 else { return false }
            if byte == 0x60 { backticks += 1 }
            if byte == 0xC2, at + 1 < bytes.count, bytes[at + 1] == 0xAB { guillemets += 1 }
            if byte == 0xC2, at + 1 < bytes.count, bytes[at + 1] == 0xBB {
                guillemets -= 1
                guard guillemets >= 0 else { return false }
            }
            if backticks % 2 == 0 {
                if byte == 0x2D, at + 1 < bytes.count, bytes[at + 1] == 0x3E { at += 2; continue } // ->
                switch byte {
                case 0x28: open.append(0x29)
                case 0x5B: open.append(0x5D)
                case 0x7B: open.append(0x7D)
                case 0x3C: open.append(0x3E)
                case 0x29, 0x5D, 0x7D, 0x3E: guard open.popLast() == byte else { return false }
                default: break
                }
            }
            at += 1
        }
        return open.isEmpty && guillemets == 0 && backticks % 2 == 0 && !isAwaited.contains(true)
    }

    /// Cut and marked as a declaration cuts a long type. A character can hold any number of marks, so the
    /// text is made visible first.
    static func cut(_ text: String) -> String {
        let text = SwiftDeclaration.visible(text)
        guard text.utf8.count > longestText else { return text }
        let count = text.count
        return count > longestText ? String(text.prefix(longestText)) + cutMark(count) : text
    }

    private static func cutMark(_ count: Int) -> String { " … // \(count) characters" }

    /// A page writes the modifiers of a row as one text, two spaces between them, so they are cut as one.
    private static func cut(_ modifiers: [SwiftViewOutline.Modifier]) -> [SwiftViewOutline.Modifier] {
        let names = modifiers.map { SwiftDeclaration.visible($0.name) }
        let counts = names.map(\.count)
        let total = counts.reduce(0, +) + 2 * max(0, counts.count - 1)
        var kept: [SwiftViewOutline.Modifier] = [], left = longestText
        for ((modifier, written), count) in zip(zip(modifiers, names), counts) {
            let room = left - (kept.isEmpty ? 0 : 2)
            let fits = total <= longestText || count <= room
            let name = fits ? written : String(written.prefix(max(0, room))) + cutMark(total)
            kept.append(.init(name: name, typeText: cut(modifier.typeText), isKnown: modifier.isKnown))
            guard fits else { break }
            left = room - count
        }
        return kept
    }

    mutating func build(_ type: SwiftTypeText, _ lookup: Lookup, _ isView: (String) -> Bool) {
        pending = [(type, 0, nil)]
        while let item = pending.popLast() {
            if rows.count == Self.rowLimit {
                rows.append(.init(id: rows.count, depth: 0, role: nil, title: "…", detail: nil, typeName: nil, modifiers: []))
                return
            }
            visit(item.type, depth: item.depth, role: item.role, lookup, isView)
        }
    }

    private mutating func visit(_ type: SwiftTypeText, depth: Int, role: String?, _ lookup: Lookup,
                                _ isView: (String) -> Bool) {
        var node = plain(type)
        var applied: [SwiftViewOutline.Modifier] = [] // outermost first
        var added: [[Child]] = []
        while true {
            if let (content, modifier) = modified(node) {
                let (entry, children) = self.modifier(plain(modifier), lookup)
                applied.append(entry)
                added.append(children)
                node = plain(content)
            } else if let member = member(node), let receiver = member.arguments.first {
                let (entry, children) = self.modifier(member, isView)
                applied.append(entry)
                added.append(children)
                node = plain(receiver)
            } else {
                break
            }
        }
        let modifiers = Array(applied.reversed())
        let extra = added.reversed().flatMap { $0 }

        if let elements = elements(node) {
            // A group is a row only when something is applied to it as a whole.
            guard !modifiers.isEmpty else { return push(elements.map { (role, $0) }, depth: depth) }
            return row(depth, role, "Group of \(elements.count)", modifiers: modifiers,
                       children: elements.map { (nil, $0) } + extra)
        }
        if let branches = branches(node) {
            let isPair = branches.count == 2 && branches.allSatisfy(\.isDirect)
            // The number keeps the views of one case together when a case has several.
            let children: [Child] = branches.enumerated().map { index, branch in
                (isPair ? (index == 0 ? "if" : "else") : "branch \(index + 1)", branch.type)
            }
            return row(depth, role, isPair ? "if / else" : "one of \(branches.count)", modifiers: modifiers,
                       children: children + extra)
        }
        switch node {
        case .optional(let wrapped, _):
            row(depth, role, "if", modifiers: modifiers, children: present([(nil, wrapped)]) + extra)
        case .opaque(let owner, _, let arguments):
            row(depth, role, Self.ownerName(owner), detail: Self.list(arguments), modifiers: modifiers, children: extra)
        case .nominal(let levels):
            nominal(levels, depth: depth, role: role, modifiers: modifiers, extra: extra, lookup)
        default:
            row(depth, role, node.text, modifiers: modifiers, children: extra)
        }
    }

    private mutating func nominal(_ levels: [SwiftTypeText.Level], depth: Int, role: String?,
                                  modifiers: [SwiftViewOutline.Modifier], extra: [Child], _ lookup: Lookup) {
        let name = levels.map(\.name).joined(separator: ".")
        let arguments = levels.flatMap(\.arguments)
        let bare = Self.swiftUIName(levels)
        if bare?.isSame("ForEach") == true, arguments.count == 3 {
            return row(depth, role, "ForEach", detail: "over \(arguments[0].text), by \(arguments[1].text)", typeName: name,
                       modifiers: modifiers, children: present([(nil, arguments[2])]) + extra)
        }
        if bare?.isSame("_VariadicView.Tree") == true, arguments.count == 2, let layout = Self.swiftUIName(arguments[0]),
           let title = Self.stackLayouts[SMBytes(layout)] {
            return row(depth, role, title, typeName: name, modifiers: modifiers,
                       children: present([(nil, arguments[1])]) + extra)
        }
        if let bare, let parameters = Self.containers[SMBytes(bare)], parameters.count == arguments.count {
            let single = parameters.count(where: \.holdsViews) == 1
            let (children, rest) = Self.divide(arguments, by: parameters) {
                single && $0 == "Content" ? nil : $0.lowercased()
            }
            return row(depth, role, bare, detail: Self.list(rest), typeName: name, modifiers: modifiers,
                       children: present(children) + extra)
        }
        if let parameters = Self.known(lookup, name, bare, arguments) {
            // The image does not record what the parameters are called in the source.
            let single = parameters.count(where: \.holdsViews) == 1
            let (children, rest) = Self.divide(arguments, by: parameters) { single ? nil : Self.cut($0) }
            return row(depth, role, Self.short(name), detail: Self.list(rest), typeName: name, modifiers: modifiers,
                       children: present(children) + extra)
        }
        let detail = bare?.isSame("AnyView") == true ? "type erased; its content is not recorded" : Self.list(arguments)
        row(depth, role, Self.short(name), detail: detail, typeName: name, modifiers: modifiers, children: extra)
    }

    private mutating func row(_ depth: Int, _ role: String?, _ title: String, detail: String? = nil, typeName: String? = nil,
                              modifiers: [SwiftViewOutline.Modifier], children: [Child]) {
        // A role is cut where it is made, since many rows can share one.
        rows.append(.init(id: rows.count, depth: depth, role: role, title: Self.cut(title), detail: detail.map(Self.cut),
                          typeName: typeName, modifiers: Self.cut(modifiers)))
        push(children, depth: depth + 1)
    }

    private mutating func push(_ children: [Child], depth: Int) {
        for child in children.reversed() { pending.append((child.type, depth, child.role)) }
    }

    /// A part that is `EmptyView` is absent.
    private mutating func present(_ children: [Child]) -> [Child] {
        children.filter { Self.swiftUIName(plain($0.type))?.isSame("EmptyView") != true }
    }

    /// The type that `type` stands for: one type in parentheses is that type, and an optional opaque type
    /// is written `(…)?`.
    private mutating func plain(_ type: SwiftTypeText) -> SwiftTypeText {
        var node = whole(type)
        while case .tuple(let elements) = node, elements.count == 1, let only = elements.first,
              only.label == nil, !only.isVariadic {
            node = whole(only.type)
        }
        return node
    }

    /// A type beyond the parser's depth is kept whole by it; parsed again it opens one more stretch.
    private mutating func whole(_ type: SwiftTypeText) -> SwiftTypeText {
        guard case .other(let text) = type, text.utf8.count <= reparseBudget else { return type }
        reparseBudget -= text.utf8.count
        return SwiftTypeText(text)
    }

    // MARK: The forms

    private func modified(_ type: SwiftTypeText) -> (SwiftTypeText, SwiftTypeText)? {
        guard Self.swiftUIName(type)?.isSame("ModifiedContent") == true, type.arguments.count == 2 else { return nil }
        return (type.arguments[0], type.arguments[1])
    }

    private func member(_ type: SwiftTypeText) -> Member? {
        guard case .opaque(let owner, let index, let arguments) = type else { return nil }
        if owner.begins("of ") {
            guard let symbol = SwiftOpaqueFunctionName.parse(owner.afterBytes(3)), symbol.isProtocolExtension,
                  Self.isSwiftUI(symbol.module) else { return nil }
            return Member(protocolName: symbol.type, function: symbol.name,
                          module: Self.isSwiftUI(symbol.declaringModule) ? nil : symbol.declaringModule,
                          owner: owner, index: index, arguments: arguments)
        }
        // A descriptor in the image names the extension, not the function.
        guard owner.begins("in (extension in "), let end = owner.utf8.firstRange(of: "):".utf8) else { return nil }
        let extended = String(decoding: owner.utf8[end.upperBound...], as: UTF8.self)
        guard let module = Self.modules.first(where: { extended.begins($0) }) else { return nil }
        let protocolName = extended.afterBytes(module.utf8.count)
        guard Self.viewProtocols.contains(SMBytes(protocolName)) else { return nil }
        return Member(protocolName: protocolName, function: nil, module: nil, owner: owner, index: index,
                      arguments: arguments)
    }

    private mutating func elements(_ type: SwiftTypeText) -> [SwiftTypeText]? {
        if case .pack(let types) = type { return types } // the views given to a parameter pack
        let arguments = type.arguments
        let tuple: SwiftTypeText
        switch Self.swiftUIName(type).map({ SMBytes($0) }) {
        case "TupleView"?, "TupleContent"?:
            guard arguments.count == 1 else { return nil }
            tuple = arguments[0]
        case "TupleTableRowContent"?, "TupleTableColumnContent"?:
            guard let last = arguments.last else { return nil }
            tuple = last
        default:
            return nil
        }
        switch whole(tuple) {
        case .pack(let types): return types
        case .tuple(let elements): return elements.map(\.type)
        case let other: return [other]
        }
    }

    /// The ends of conditions that are nested directly in one another. `isDirect` is false below the first level.
    private mutating func branches(_ type: SwiftTypeText) -> [(type: SwiftTypeText, isDirect: Bool)]? {
        guard Self.swiftUIName(type)?.isSame("_ConditionalContent") == true, type.arguments.count == 2 else { return nil }
        var result: [(type: SwiftTypeText, isDirect: Bool)] = []
        var stack: [(SwiftTypeText, Bool)] = type.arguments.reversed().map { ($0, true) }
        while let (next, isDirect) = stack.popLast() {
            let branch = plain(next)
            if Self.swiftUIName(branch)?.isSame("_ConditionalContent") == true, branch.arguments.count == 2 {
                for argument in branch.arguments.reversed() { stack.append((argument, false)) }
            } else {
                result.append((branch, isDirect))
            }
        }
        return result
    }

    // MARK: Modifiers

    /// A modifier that is recorded by its type.
    private mutating func modifier(_ type: SwiftTypeText, _ lookup: Lookup) -> (SwiftViewOutline.Modifier, [Child]) {
        let typeText = Self.abbreviated(type)
        guard case .nominal(let levels) = type else {
            return (.init(name: typeText, typeText: typeText, isKnown: false), [])
        }
        var arguments = type.arguments
        var entry: Known?
        if let bare = Self.swiftUIName(levels) {
            // `_TraitWritingModifier<OnDeleteTraitKey>` has a row of its own: the argument is then said.
            if arguments.count == 1, let argument = Self.tableName(plain(arguments[0])),
               let exact = Self.modifiers[SMBytes("\(bare)<\(argument)>")] {
                entry = exact
                arguments = []
            } else {
                entry = Self.modifiers[SMBytes(bare)]
            }
        }
        guard let entry else {
            let fullName = levels.map(\.name).joined(separator: ".")
            let name = Self.short(fullName)
            let all = levels.flatMap(\.arguments), role = Self.cut(name)
            let parameters = Self.known(lookup, fullName, Self.swiftUIName(levels), all)
            var children: [Child] = [], said = all
            if let parameters { (children, said) = Self.divide(all, by: parameters) { _ in role } }
            return (.init(name: name + Self.parenthesized(said), typeText: typeText, isKnown: false), present(children))
        }
        var children: [Child] = [], said = arguments
        if entry.parameters.count == arguments.count, !arguments.isEmpty {
            (children, said) = Self.divide(arguments, by: entry.parameters) { _ in entry.name }
        }
        return (.init(name: entry.name + Self.parenthesized(said), typeText: typeText, isKnown: true), present(children))
    }

    /// The name under which the table has a row for one argument of a modifier.
    private static func tableName(_ type: SwiftTypeText) -> String? {
        if let bare = swiftUIName(type) { return bare }
        guard type.arguments.isEmpty, let name = type.name, name.begins("Swift.") else { return nil }
        return name
    }

    private static func parenthesized(_ types: [SwiftTypeText]) -> String {
        types.isEmpty ? "" : "(" + types.map(abbreviated).joined(separator: ", ") + ")"
    }

    /// The parameters of a type that SwiftUI does not declare, when one of them holds views.
    private static func known(_ lookup: Lookup, _ name: String, _ bare: String?, _ arguments: [SwiftTypeText]) -> [Parameter]? {
        guard bare == nil, !arguments.isEmpty, let parameters = lookup(name), parameters.count == arguments.count,
              parameters.contains(where: \.holdsViews) else { return nil }
        return parameters
    }

    private static func divide(_ arguments: [SwiftTypeText], by parameters: [Parameter],
                               role: (String) -> String?) -> (views: [Child], others: [SwiftTypeText]) {
        var views: [Child] = [], others: [SwiftTypeText] = []
        for (parameter, argument) in zip(parameters, arguments) {
            if parameter.holdsViews { views.append((role(parameter.name), argument)) } else { others.append(argument) }
        }
        return (views, others)
    }

    /// A modifier that is a call: the first argument is the value it was called on.
    private mutating func modifier(_ member: Member,
                                   _ isView: (String) -> Bool) -> (SwiftViewOutline.Modifier, [Child]) {
        var typeText = "<<opaque return type " + member.owner + ">>." + member.index
        typeText += "<" + member.arguments.map(Self.abbreviated).joined(separator: ", ") + ">"
        let further = member.arguments.dropFirst()
        let base = member.function.map { String(decoding: $0.utf8.prefix { $0 != 0x28 }, as: UTF8.self) } // (
        var marks: [Character]?
        // The table says what SwiftUI declares, so it says nothing about a function of another module.
        if let function = member.function, member.module == nil {
            marks = Self.functions[SMBytes("\(member.protocolName).\(function) \(further.count)")]
        }
        let role = base.map { Self.cut("." + $0) } ?? "argument"
        var children: [Child] = [], said: [SwiftTypeText] = []
        for (position, argument) in further.enumerated() {
            let isRow: Bool
            switch marks?[position] {
            case "*": isRow = true
            case "-", ".": isRow = false
            default: isRow = looksLikeView(argument, isView) // no declaration to go by
            }
            if isRow { children.append((role, argument)) } else { said.append(argument) }
        }
        var name = "unnamed \(member.protocolName) modifier"
        if let function = member.function {
            // The module is empty when the symbol does not say which one it is.
            name = (member.module ?? "") + "." + function
        }
        // An argument that is not a row is named, so that none is lost.
        if !said.isEmpty { name += " " + Self.parenthesized(said) }
        return (.init(name: name, typeText: typeText, isKnown: member.function != nil), present(children))
    }

    /// Whether the type is a view: one of SwiftUI's by the table, another's by what `isView` says.
    private mutating func looksLikeView(_ type: SwiftTypeText, _ isView: (String) -> Bool) -> Bool {
        var type = plain(type)
        while case .optional(let wrapped, _) = type { type = plain(wrapped) }
        if let member = member(type) { return Self.viewProtocols.contains(SMBytes(member.protocolName)) }
        if let bare = Self.swiftUIName(type) {
            return Self.containers[SMBytes(bare)] != nil || Self.leaves.contains(SMBytes(bare))
                || bare.isSame("_VariadicView.Tree")
        }
        guard let name = type.name else { return false }
        if let answer = declaredViews[SMBytes(name)] { return answer }
        let answer = isView(name)
        declaredViews[SMBytes(name)] = answer
        return answer
    }

    // MARK: Names

    private static func isSwiftUI(_ module: String) -> Bool { module.isSame("SwiftUI") || module.isSame("SwiftUICore") }

    /// The name of a top-level type of SwiftUI, or `_VariadicView.Tree`, without the module.
    private static func swiftUIName(_ levels: [SwiftTypeText.Level]) -> String? {
        guard levels.count == 1, let name = levels.first?.name,
              let module = modules.first(where: { name.begins($0) }) else { return nil }
        let bare = name.afterBytes(module.utf8.count)
        return bare.isSame("_VariadicView.Tree") || !bare.utf8.contains(0x2E) ? bare : nil // .
    }

    private static func swiftUIName(_ type: SwiftTypeText) -> String? {
        guard case .nominal(let levels) = type else { return nil }
        return swiftUIName(levels)
    }

    private static func short(_ name: String) -> String {
        for module in modules + ["Swift."] where name.begins(module) { return name.afterBytes(module.utf8.count) }
        return name
    }

    private static func ownerName(_ owner: String) -> String {
        if owner.begins("in ") { return short(owner.afterBytes(3)) }
        let symbol = owner.afterBytes(3)
        guard let parsed = SwiftOpaqueFunctionName.parse(symbol) else { return symbol }
        let parts = [parsed.module.isSame("SwiftUI") ? "" : parsed.module, parsed.type, parsed.name]
        return parts.filter { !$0.isEmpty }.joined(separator: ".") + SwiftOpaqueFunctionName.origin(of: parsed)
    }

    private static func list(_ types: [SwiftTypeText]) -> String? {
        types.isEmpty ? nil : types.map(\.text).joined(separator: ", ")
    }

    /// The text of a type, with `…` for the arguments of a long one. Views are nested in these arguments,
    /// and writing them out at every level would take quadratic time.
    private static func abbreviated(_ type: SwiftTypeText) -> String {
        if isShort(type) { return type.text }
        guard case .nominal(let levels) = type else { return "…" }
        return levels.map { level in
            guard !level.arguments.isEmpty else { return level.name }
            return level.name + "<" + level.arguments.map { isShort($0) ? $0.text : "…" }.joined(separator: ", ") + ">"
        }.joined(separator: ".")
    }

    private static func isShort(_ type: SwiftTypeText) -> Bool {
        var stack = [type], length = 0
        while let next = stack.popLast() {
            switch next {
            case .nominal(let levels):
                for level in levels {
                    length += level.name.utf8.count + 2
                    stack += level.arguments
                }
            case .optional(let wrapped, _): length += 1; stack.append(wrapped)
            case .array(let element): length += 2; stack.append(element)
            case .dictionary(let key, let value): length += 5; stack += [key, value]
            case .tuple(let elements): length += 2 + 2 * elements.count; stack += elements.map(\.type)
            case .pack(let types): length += 6 + 2 * types.count; stack += types
            case .opaque(let owner, _, let arguments): length += 28 + owner.utf8.count; stack += arguments
            case .other(let text): length += text.utf8.count
            }
            if length > shortText { return false }
        }
        return true
    }
}
