import Foundation
import Observation
import AIRSCore

/// Which functions the list keeps, by the calls they hold.
enum SwiftCallShow: String, CaseIterable, Identifiable, Sendable {
    case all, proven, likely, unknown, other
    var id: Self { self }
    var title: String {
        switch self {
        case .all: "All"
        case .proven: "Proven"
        case .likely: "Likely"
        case .unknown: "Unknown"
        case .other: "Other"
        }
    }
    /// The bit of a row that says it holds such a call.
    var bit: UInt8 {
        switch self {
        case .all: 0
        case .proven: 1
        case .likely: 2
        case .unknown: 4
        case .other: 8
        }
    }
}

enum SwiftFunctionGrouping: String, CaseIterable, Identifiable, Sendable {
    case type, none
    var id: Self { self }
    var title: String { self == .type ? "Type" : "None" }
}

enum SwiftFunctionAddress {
    static func text(_ address: UInt64) -> String { "0x" + String(address, radix: 16) }

    /// An address written as the documents write it, and nothing for a name.
    static func value(_ text: String) -> UInt64? {
        text.hasPrefix("0x") ? UInt64(text.dropFirst(2), radix: 16) : nil
    }
}

/// One function of the list.
struct SwiftFunctionRow: Identifiable, Equatable, Sendable {
    let id: UInt64
    /// What the row is called under its group.
    let short: String
    /// The same with its owner, for the list without groups.
    let full: String
    /// No table names it, so its name is its address.
    let isUnnamed: Bool
    /// The bits of `SwiftCallShow` of the calls it holds.
    var calls: UInt8 = 0
    /// The full names of the types it is listed under.
    let types: [String]
    /// Lowercase name, address and imported symbols.
    var search: String
}

/// The rows of one group, which stand side by side in `SwiftFunctionsContent.rows`.
struct SwiftFunctionGroup: Equatable, Sendable {
    let id: String
    /// The short name under the header, and what stands in its second line: the module and what encloses it.
    let title: String
    var about: String?
    let rows: Range<Int>
}

/// One line of the list: a group's header or a function.
struct SwiftFunctionItem: Identifiable, Equatable, Sendable {
    enum ID: Hashable, Sendable {
        case group(String)
        case function(UInt64)
    }

    let id: ID
    let title: String
    var subtitle: String?
    var isCollapsed = false

    var isHeader: Bool {
        if case .group = id { true } else { false }
    }
}

/// The function tables of an image joined with its call rows. Made off the main actor.
struct SwiftFunctionsContent: Sendable {
    static let asyncGroup = "Parts of async functions"
    static let unlistedGroup = "Not in any table"

    /// By group, and inside a group in the order of the tables.
    let rows: [SwiftFunctionRow]
    let groups: [SwiftFunctionGroup]
    /// Positions in `rows`, ascending by address: the list without groups.
    let byAddress: [Int]
    let position: [UInt64: Int]
    let names: SwiftFunctionNames
    let calls: SwiftSlotCalls?
    /// The positions of each function's calls in the document.
    let sites: [UInt64: [Int]]

    init(names: SwiftFunctionNames, calls: SwiftSlotCalls?) {
        self.names = names
        self.calls = calls
        var sites: [UInt64: [Int]] = [:]
        for (index, call) in (calls?.calls ?? []).enumerated() { sites[call.function, default: []].append(index) }
        self.sites = sites
        var addresses = Set(names.addresses)
        addresses.formUnion(sites.keys)

        struct Made {
            var row: SwiftFunctionRow
            let group: String
            let title: String
            var about: String?
            var module: [UInt8] = []
            var isOwn = false
            /// Types first, then the parts of async functions, then the rest.
            let rank: Int
            let order: Int
        }
        let ownModules = Set(names.typeModules)
        var made: [Made] = []
        made.reserveCapacity(addresses.count)
        for address in addresses {
            let places = names.places(address)
            let hex = SwiftFunctionAddress.text(address)
            let first = places.first
            let short = first?.short ?? hex
            let full = first.map { place in place.owner.map { "\($0) · \(place.short)" } ?? place.summary } ?? hex
            var search = [full, first?.summary ?? "", hex]
            var bits: UInt8 = 0
            for index in sites[address] ?? [] {
                let call = calls!.calls[index]
                bits |= Self.bits(of: call)
                if let symbol = call.symbol { search.append(symbol) }
                if let symbol = call.baseSymbol { search.append(symbol) }
                search += call.symbols
                search += call.targets.filter { SwiftFunctionAddress.value($0) == nil }
            }
            search += places.compactMap(\.imported)
            var types: [String] = []
            for name in places.compactMap(\.typeName) where !types.contains(name) { types.append(name) }
            let row = SwiftFunctionRow(id: address, short: short, full: full, isUnnamed: first == nil,
                                       calls: bits, types: types,
                                       search: search.joined(separator: "\n").lowercased())
            if let owned = places.first(where: { $0.owner != nil }), let owner = owned.owner,
               first?.owner != nil {
                let module = Self.module(of: owner)
                let name = SwiftTypesName(SwiftTypesName.inModule(owner, module))
                let about = [module, name.outer].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
                made.append(Made(row: row, group: owned.ownerID ?? owner, title: name.short,
                                 about: about.isEmpty ? nil : about, module: module.map { Array($0.utf8) } ?? [],
                                 isOwn: module.map(ownModules.contains) ?? false, rank: 0, order: owned.order))
            } else if let first {
                made.append(Made(row: row, group: Self.asyncGroup, title: Self.asyncGroup, rank: 1,
                                 order: first.order))
            } else {
                made.append(Made(row: row, group: Self.unlistedGroup, title: Self.unlistedGroup, rank: 2, order: 0))
            }
        }
        made.sort {
            if $0.rank != $1.rank { return $0.rank < $1.rank }
            // The modules of the image's own types come first, then modules go by name, as on the Types page.
            if $0.isOwn != $1.isOwn { return $0.isOwn }
            if $0.module != $1.module { return $0.module.lexicographicallyPrecedes($1.module) }
            if $0.group != $1.group {
                let compared = $0.title.compare($1.title, options: [.caseInsensitive, .numeric])
                return compared == .orderedSame ? $0.group < $1.group : compared == .orderedAscending
            }
            if $0.order != $1.order { return $0.order < $1.order }
            return $0.row.id < $1.row.id
        }
        var groups: [SwiftFunctionGroup] = []
        var start = 0
        for index in made.indices where index + 1 == made.count || made[index + 1].group != made[index].group {
            groups.append(SwiftFunctionGroup(id: made[index].group, title: made[index].title, about: made[index].about,
                                             rows: start..<(index + 1)))
            start = index + 1
        }
        let rows = made.map(\.row)
        self.rows = rows
        self.groups = groups
        byAddress = rows.indices.sorted { rows[$0].id < rows[$1].id }
        var position: [UInt64: Int] = [:]
        position.reserveCapacity(rows.count)
        for (index, row) in rows.enumerated() { position[row.id] = index }
        self.position = position
    }

    /// The module of a full type name: its first part, or the module of the extension that declares it.
    static func module(of name: String) -> String? {
        let mark = "(extension in "
        if name.hasPrefix(mark) {
            let rest = name.dropFirst(mark.count)
            return rest.firstIndex(of: ")").map { String(rest[..<$0]) }
        }
        let head = name.prefix { $0 != "<" }
        return head.firstIndex(of: ".").map { String(head[..<$0]) }
    }

    /// An unknown call with a likely reading counts as unknown and as likely, never as proven.
    static func bits(of call: SwiftSlotCalls.Call) -> UInt8 {
        var bits: UInt8 = switch call.state {
        case "proven": SwiftCallShow.proven.bit
        case "unknown": SwiftCallShow.unknown.bit
        default: SwiftCallShow.other.bit
        }
        if call.likely != nil { bits |= SwiftCallShow.likely.bit }
        return bits
    }

    /// The lines of the list under a search, a kind of call and a type. Checks for cancellation as it goes.
    func items(search: String, show: SwiftCallShow, type: String?, grouping: SwiftFunctionGrouping,
               collapsed: Set<String>) throws -> [SwiftFunctionItem] {
        let query = search.lowercased()
        func keeps(_ row: SwiftFunctionRow) -> Bool {
            if show != .all && row.calls & show.bit == 0 { return false }
            if let type, !row.types.contains(type) { return false }
            return query.isEmpty || row.search.contains(query)
        }
        var items: [SwiftFunctionItem] = []
        var seen = 0
        func add(_ row: SwiftFunctionRow, grouped: Bool) {
            items.append(SwiftFunctionItem(
                id: .function(row.id), title: grouped ? row.short : row.full,
                subtitle: row.isUnnamed ? nil : SwiftFunctionAddress.text(row.id)))
        }
        func step() throws {
            seen += 1
            if seen % 1024 == 0 { try Task.checkCancellation() }
        }
        switch grouping {
        case .none:
            for index in byAddress {
                try step()
                if keeps(rows[index]) { add(rows[index], grouped: false) }
            }
        case .type:
            for group in groups {
                let header = items.count
                let folded = collapsed.contains(group.id)
                var any = false
                for index in group.rows {
                    try step()
                    guard keeps(rows[index]) else { continue }
                    if !any {
                        items.insert(SwiftFunctionItem(id: .group(group.id), title: group.title, subtitle: group.about,
                                                       isCollapsed: folded), at: header)
                        any = true
                    }
                    if folded { break }
                    add(rows[index], grouped: true)
                }
            }
        }
        return items
    }
}

// MARK: - The detail of one function

/// One line of a call block. A line with a target is a link to that function.
struct SwiftCallLine: Equatable, Sendable {
    let text: String
    var target: UInt64?
    var isIndented = false
}

struct SwiftCallBlock: Identifiable, Equatable, Sendable {
    let id: UInt64
    let address: String
    let state: String
    let lines: [SwiftCallLine]
    /// "Likely, if …:" and the row it would give; never mixed with the lines above.
    var likelyTitle: String?
    var likely: [SwiftCallLine] = []
}

struct SwiftFunctionDetail: Equatable, Sendable {
    struct Owner: Equatable, Sendable, Identifiable {
        let name: String
        let typeName: String
        var id: String { typeName }
    }

    let address: UInt64
    let title: String
    let subtitle: String
    /// "Where it is listed: …", one line for each table.
    let listed: [String]
    let owners: [Owner]
    /// Nil until the calls are read.
    let blocks: [SwiftCallBlock]?

    init(_ content: SwiftFunctionsContent, address: UInt64) {
        self.address = address
        let places = content.names.places(address)
        let hex = SwiftFunctionAddress.text(address)
        title = places.first.map { place in place.owner.map { "\($0) · \(place.short)" } ?? place.summary } ?? hex
        subtitle = "Function at \(hex)"
        if places.isEmpty {
            listed = ["No function table lists it."]
        } else {
            listed = places.map { place in
                var text = "Where it is listed: \(place.table)"
                if let position = place.position { text += ", position \(position)" }
                if places.count > 1, let owner = place.owner { text += " of \(owner)" }
                return text
            }
        }
        var owners: [Owner] = []
        for place in places {
            guard let name = place.owner, let typeName = place.typeName,
                  !owners.contains(where: { $0.typeName == typeName }) else { continue }
            owners.append(Owner(name: name, typeName: typeName))
        }
        self.owners = owners
        guard let document = content.calls else { blocks = nil; return }
        blocks = (content.sites[address] ?? []).map { Self.block(document.calls[$0], names: content.names) }
    }

    /// What a target is called; a link only for a function that a table lists.
    private static func target(_ text: String, names: SwiftFunctionNames, isIndented: Bool = true) -> SwiftCallLine {
        guard let address = SwiftFunctionAddress.value(text) else {
            return SwiftCallLine(text: SwiftDeclaration.visible(text), isIndented: isIndented)
        }
        guard let place = names.places(address).first else {
            return SwiftCallLine(text: text, isIndented: isIndented)
        }
        let name = place.owner.map { "\($0) · \(place.short)" } ?? "\(place.summary) · \(text)"
        return SwiftCallLine(text: name, target: address, isIndented: isIndented)
    }

    private static func state(_ code: String, as words: String? = nil, table: String?, offset: Int64?) -> String {
        var text = words ?? SwiftCallWords.state(code) ?? code
        if let table {
            text += " · " + (SwiftCallWords.table(table) ?? table)
            if let offset {
                text += offset < 0 ? " −0x" + String(offset.magnitude, radix: 16) : " +0x" + String(offset, radix: 16)
            }
        }
        return text
    }

    private static func sentence(_ words: [String]) -> String {
        words.map { $0.prefix(1).uppercased() + $0.dropFirst() + "." }.joined(separator: " ")
    }

    private static func refusal(_ refusal: SwiftSlotCalls.Refusal) -> String {
        var text = SwiftCallWords.refusal(refusal.by) ?? refusal.by
        if let condition = refusal.condition {
            text += ": " + (SwiftCallWords.condition(condition) ?? String(condition))
        }
        if let at = refusal.at { text += " (at \(SwiftFunctionAddress.text(at)))" }
        return text
    }

    /// Why a set is not closed. With nothing listed there is no list to call incomplete.
    private static func openness(_ reason: String, detail: UInt64?, isListed: Bool) -> String {
        var text = SwiftCallWords.openReason(reason) ?? reason
        if let detail {
            if reason == "notInternal" {
                text += ": " + (SwiftCallWords.condition(detail) ?? String(detail))
            } else {
                text += " (at \(SwiftFunctionAddress.text(detail)))"
            }
        }
        return (isListed ? "This list may be incomplete: " : "Which functions it reaches is not known: ") + "\(text)."
    }

    /// The targets under their heading.
    private static func targets(_ all: [String], heading: String, names: SwiftFunctionNames) -> [SwiftCallLine] {
        guard !all.isEmpty else { return [] }
        return [SwiftCallLine(text: heading)] + all.map { target($0, names: names) }
    }

    /// Where a value comes from. A function or symbol that returned it stands on its own line.
    private static func source(_ source: SwiftSlotCalls.Convention.Source, at call: UInt64?, lead: String,
                               names: SwiftFunctionNames) -> [SwiftCallLine] {
        let lead = lead + (source.loads.isEmpty ? " " : " data behind ")
        switch source.root {
        case "argument":
            guard let register = source.register else { break }
            return [SwiftCallLine(text: lead + "the value in x\(register) when the function starts.")]
        case "stackArgument":
            return [SwiftCallLine(text: lead + "a stack argument of the function.")]
        case "result":
            if let function = source.function {
                return [SwiftCallLine(text: lead + "the result of:"),
                        target(SwiftFunctionAddress.text(function), names: names)]
            }
            if let symbol = source.symbol {
                return [SwiftCallLine(text: lead + "the result of:"), target(symbol, names: names)]
            }
            guard let call else { break }
            return [SwiftCallLine(text: lead + "the result of the call at \(SwiftFunctionAddress.text(call)).")]
        case "import":
            guard let symbol = source.symbol else { break }
            return [SwiftCallLine(text: lead + "an imported symbol:"), target(symbol, names: names)]
        case "address":
            guard let address = source.address else { break }
            return [SwiftCallLine(text: lead + "the record at \(SwiftFunctionAddress.text(address)).")]
        case "word":
            guard let address = source.address else { break }
            return [SwiftCallLine(text: lead + "the value loaded at \(SwiftFunctionAddress.text(address)).")]
        default: break
        }
        return [SwiftCallLine(text: lead + source.root + ".")]
    }

    /// What a call of a value table does and where its type comes from. An indicated row claims neither.
    private static func operation(_ call: SwiftSlotCalls.Call, names: SwiftFunctionNames) -> [SwiftCallLine] {
        // Where the paths into a call differ in the convention, a role stands only when each of them has it.
        let isProven = call.convention != nil || !call.ways.isEmpty && call.role != nil
        var lines: [SwiftCallLine] = []
        if let role = call.convention?.role ?? call.role {
            let words = SwiftCallWords.operation(role) ?? "does \(role)"
            lines.append(SwiftCallLine(text: isProven ? "It \(words)." : "If it is one, it \(words)."))
        }
        if let from = call.convention?.metadataFrom ?? call.metadataFrom {
            lines += source(from, at: call.metadataAt,
                            lead: isProven ? "Its type comes from" : "Its type would come from", names: names)
        }
        if call.pair == "loaded" {
            var text = "The function and its context are loaded side by side from memory."
            if call.contextAlsoRead {
                text += " The function also uses the context value otherwise, "
                    + "so the pair rests on how the two words lie in memory."
            }
            lines.append(SwiftCallLine(text: text))
            if let base = call.contextSource?.base {
                lines += source(base, at: nil, lead: "They are read through", names: names)
            }
        }
        return lines
    }

    static func block(_ call: SwiftSlotCalls.Call, names: SwiftFunctionNames) -> SwiftCallBlock {
        var lines: [SwiftCallLine] = []
        if call.state == "jumpTable" {
            // The cases are places inside the function, not functions.
            if !call.targets.isEmpty {
                lines.append(SwiftCallLine(text: "Jumps to one of:"))
                lines += call.targets.map { SwiftCallLine(text: $0, isIndented: true) }
            }
        } else {
            var all = call.targets
            all += call.symbols.filter { !all.contains($0) }
            lines += targets(all, heading: all.count == 1 && call.closed != false ? "Calls:" : "Calls one of:",
                             names: names)
        }
        if let symbol = call.symbol {
            // The accessor itself is not what is called here.
            let heading = call.reason == "accessorResume" ? "Access begun by:" : "Imported symbol:"
            lines.append(SwiftCallLine(text: heading))
            lines.append(SwiftCallLine(text: SwiftDeclaration.visible(symbol), isIndented: true))
        }
        if let address = call.target {
            lines.append(SwiftCallLine(text: "Goes to:"))
            lines.append(target(SwiftFunctionAddress.text(address), names: names))
        }
        if call.closed == false, let reason = call.openReason {
            lines.append(SwiftCallLine(text: openness(reason, detail: call.openDetail,
                                                      isListed: !call.targets.isEmpty || !call.symbols.isEmpty)))
        }
        if !call.ways.isEmpty {
            lines.append(SwiftCallLine(text: "This call is reached on \(call.ways.count) paths."))
        }
        lines += operation(call, names: names)
        var why: [String] = []
        // The symbol or the address above already says why an imported or fixed branch is no table call.
        let isSaid = call.reason == "importPointer" && call.symbol != nil
            || call.reason == "constantTarget" && call.target != nil
        if let reason = call.reason, !isSaid { why.append(SwiftCallWords.reason(reason) ?? reason) }
        // A refusal that only repeats why the list is open is not said twice.
        if let found = call.refusal, found.by != call.openReason { why.append(refusal(found)) }
        if !why.isEmpty { lines.append(SwiftCallLine(text: "Why: " + sentence(why))) }
        if call.errorTested { lines.append(SwiftCallLine(text: "The caller tests for a thrown error here.")) }
        if call.errorCleared { lines.append(SwiftCallLine(text: "The caller clears the error register here.")) }
        if let signed = call.signed {
            lines.append(SwiftCallLine(text: SwiftCallWords.signed(form: call.form, key: signed.key, constant: signed.constant,
                                                                   address: signed.address,
                                                                   reason: signed.constantReason)))
        }

        var block = SwiftCallBlock(id: call.address, address: SwiftFunctionAddress.text(call.address),
                                   state: state(call.state, table: call.table, offset: call.offset), lines: lines)
        if let likely = call.likely {
            let row = likely.row
            // A reading that stays unknown under its assumption is not called likely.
            let assumption = SwiftCallWords.assumption(likely.by) ?? likely.by
            block.likelyTitle = (row.state ?? call.state) == "unknown" ? "If \(assumption):" : "Likely, if \(assumption):"
            // Nothing under an assumption is called proven.
            let code = row.state ?? call.state
            let outcome = code == "proven" ? "The call goes through a table" : nil
            var more = [SwiftCallLine(text: state(code, as: outcome, table: row.table, offset: row.offset))]
            var all = row.targets
            all += row.symbols.filter { !all.contains($0) }
            more += targets(all, heading: all.count == 1 && row.closed != false ? "Calls:" : "Calls one of:",
                            names: names)
            if let symbol = row.symbol { more.append(SwiftCallLine(text: SwiftDeclaration.visible(symbol))) }
            if row.closed == false, let reason = row.openReason {
                more.append(SwiftCallLine(text: openness(reason, detail: nil, isListed: !all.isEmpty)))
            }
            var why: [String] = []
            if let reason = row.reason { why.append(SwiftCallWords.reason(reason) ?? reason) }
            if let found = row.refusal, found.by != row.openReason { why.append(refusal(found)) }
            if !why.isEmpty { more.append(SwiftCallLine(text: "Why: " + sentence(why))) }
            if row.tailCall { more.append(SwiftCallLine(text: "The jump would be a tail call.")) }
            if !row.at.isEmpty {
                more.append(SwiftCallLine(text: "Jumps taken to leave the function: "
                                          + row.at.joined(separator: ", ")))
            }
            block.likely = more
        }
        return block
    }
}

// MARK: - The page's state

/// What the person has typed and chosen on the page, and what follows from it. Joining, filtering and the
/// detail run off the main actor, and each result arrives in one step.
@Observable @MainActor
final class SwiftFunctionsModel {
    static let typingPause = Duration.milliseconds(150)

    var filter = "" { didSet { if filter != oldValue { refresh(after: Self.typingPause) } } }
    var show = SwiftCallShow.all { didSet { if show != oldValue { refresh() } } }
    var grouping = SwiftFunctionGrouping.type { didSet { if grouping != oldValue { refresh() } } }
    var typeFilter: String? { didSet { if typeFilter != oldValue { refresh() } } }
    private(set) var collapsed: Set<String> = []
    private(set) var content: SwiftFunctionsContent?
    private(set) var items: [SwiftFunctionItem] = [] { didSet { listVersion += 1 } }
    /// Goes up with each new set of lines, so that the list is loaded again without comparing it.
    private(set) var listVersion = 0
    /// The list holds the answer to the present search, so an empty one can say so.
    private(set) var isListed = false
    private(set) var selection: UInt64?
    private(set) var detail: SwiftFunctionDetail?
    /// Counts the selections that a link made, which the list scrolls to.
    private(set) var reveals = 0

    @ObservationIgnored private var joining: Task<SwiftFunctionsContent, Never>?
    @ObservationIgnored private var filtering: Task<Void, Never>?
    @ObservationIgnored private var detailing: Task<Void, Never>?
    /// A function that a link asked for before the tables were joined.
    @ObservationIgnored private var wanted: UInt64?

    /// Joins the documents that are read. Without function tables the page is empty.
    func load(names: SwiftFunctionNames?, calls: SwiftSlotCalls?) async {
        joining?.cancel()
        guard let names else {
            content = nil; items = []; isListed = false; selection = nil; detail = nil; collapsed = []
            return
        }
        let task = Task.detached(priority: .userInitiated) { SwiftFunctionsContent(names: names, calls: calls) }
        joining = task
        let joined = await task.value
        guard !task.isCancelled, joining == task else { return }
        content = joined
        if calls == nil { show = .all }
        if let wanted {
            self.wanted = nil
            reveal(wanted)
        } else {
            refresh()
            describe()
        }
    }

    /// A line of the list was chosen. A header folds or unfolds its group and leaves the selection.
    func choose(_ id: SwiftFunctionItem.ID?) {
        switch id {
        case .function(let address):
            guard address != selection else { return }
            selection = address
            describe()
        case .group(let group):
            if collapsed.remove(group) == nil { collapsed.insert(group) }
            refresh()
        case nil:
            break
        }
    }

    /// Selects the target of a link and lifts what would hide it.
    func reveal(_ address: UInt64) {
        guard let content else { wanted = address; return }
        if let index = content.position[address] {
            let row = content.rows[index]
            if !filter.isEmpty && !row.search.contains(filter.lowercased()) { filter = "" }
            if show != .all && row.calls & show.bit == 0 { show = .all }
            if let typeFilter, !row.types.contains(typeFilter) { self.typeFilter = nil }
            if let group = content.groups.first(where: { $0.rows.contains(index) }) { collapsed.remove(group.id) }
        }
        selection = address
        describe()
        refresh(then: { self.reveals += 1 })
    }

    private func refresh(after pause: Duration? = nil, then: (@MainActor () -> Void)? = nil) {
        filtering?.cancel()
        guard let content else { return }
        let (search, show, type, grouping, collapsed) = (filter, self.show, typeFilter, self.grouping, self.collapsed)
        filtering = Task {
            if let pause { try? await Task.sleep(for: pause) }
            guard !Task.isCancelled else { return }
            let work = Task.detached(priority: .userInitiated) {
                try content.items(search: search, show: show, type: type, grouping: grouping, collapsed: collapsed)
            }
            let found = try? await withTaskCancellationHandler { try await work.value } onCancel: { work.cancel() }
            guard !Task.isCancelled, let found else { return }
            items = found
            isListed = true
            // A selection that the list no longer shows moves to the first function, unless its group is folded.
            // A link can lead to a function that no row stands for; it stays selected.
            if collapsed.isEmpty, selection.map({ content.position[$0] != nil }) ?? true,
               !found.contains(where: { $0.id == selection.map { .function($0) } }),
               let first = found.first(where: { !$0.isHeader }), case .function(let address) = first.id {
                selection = address
                describe()
            }
            then?()
        }
    }

    private func describe() {
        detailing?.cancel()
        guard let content, let selection else { detail = nil; return }
        detailing = Task {
            let made = await Task.detached(priority: .userInitiated) {
                SwiftFunctionDetail(content, address: selection)
            }.value
            guard !Task.isCancelled else { return }
            detail = made
        }
    }

    func waitUntilSettled() async {
        _ = await joining?.value
        // A finished job can start another one.
        for _ in 0..<4 {
            await filtering?.value
            await detailing?.value
        }
    }
}
