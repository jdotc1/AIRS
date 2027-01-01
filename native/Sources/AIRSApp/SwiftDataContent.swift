import Foundation
import Observation
import AIRSCore

/// What the Constants & Text page shows of one static data document, with the texts of its string literals
/// read from the slice. Nothing here is counted by the page.
struct SwiftDataContent: Sendable {
    enum Show: String, CaseIterable, Identifiable, Sendable {
        case text, records, unknown, notCovered
        var id: Self { self }
        var title: String {
            switch self {
            case .text: "Text"
            case .records: "Records"
            case .unknown: "Unknown"
            case .notCovered: "Not covered"
            }
        }
    }

    struct Row: Identifiable, Sendable, Equatable {
        let id: Int
        /// The position in `records`, or in `unclaimed` for a row that is not covered.
        let index: Int
        let show: Show
        let kind: String?
        let address: UInt64
        let section: String
        /// One line, with line breaks and control characters written out.
        let title: String
        let second: String
        /// The text and the address, in lowercase.
        let key: String
        var isAddressTitle: Bool { show == .unknown || show == .notCovered }
    }

    struct Group: Identifiable, Sendable, Equatable {
        let id: String
        var rows: [Row]
    }

    struct Entry: Sendable, Equatable {
        let name: String
        let count: Int
    }

    struct Detail: Sendable, Equatable {
        let row: Row
        let heading: String
        /// The text, whole.
        var text: String?
        /// What the text is, or why there is none.
        var textNote: String?
        var copy = ""
        var facts: [SwiftPageLine] = []
        var uses: [SwiftPageLine] = []
        var pointsTo: [SwiftPageLine] = []
        var pointedToBy: [SwiftPageLine] = []
    }

    static let literalNote = "Text read from the file at this address."
    static let unreadNote = "These bytes are not valid text."

    let document: SwiftStaticData
    let rows: [Row]
    let kinds: [String]
    let unknownCounts: [Entry]
    let provenCounts: [Entry]
    let banners: [String]
    /// Says that the document holds readings under an assumption, which the lists do not show.
    var likelyNote: String? {
        let count = document.counts.likely
        guard count > 0 else { return nil }
        return "Likely readings: \(count.formatted()). They rest on an assumption and prove nothing; "
            + "the export holds them."
    }
    /// The bytes of the slice are at hand.
    private let hasBytes: Bool
    /// The texts of the string literals that are valid, by position in `records`.
    private let literals: [Int: String]
    /// The positions of the records, ascending by address.
    private let ordered: [Int]
    /// The positions of the references that have a target, ascending by it.
    private let incoming: [Int]
    /// The positions of the references, ascending by the record that holds them.
    private let outgoing: [Int]

    init(_ document: SwiftStaticData, slice: SwiftImageSlice?) {
        self.document = document
        let reader = slice.flatMap(SwiftStaticDataText.init(slice:))
        hasBytes = reader != nil
        var literals: [Int: String] = [:]
        var rows: [Row] = []
        rows.reserveCapacity(document.records.count + document.unclaimed.count)
        for (index, record) in document.records.enumerated() {
            let address = SwiftPageText.address(record.address)
            let kindName = record.kind.map { SwiftReasonWords.word(SwiftReasonWords.recordKinds, $0) }
            var show = Show.records
            var text: String?
            var title = kindName ?? "Record"
            if record.state != "proven" {
                show = .unknown
                title = address
            } else if record.kind == "stringLiteral" {
                show = .text
                text = reader?.text(of: record)
                literals[index] = text
                title = text.map(Self.line) ?? "String literal · \(record.size ?? 0) bytes"
            } else if let stated = record.text ?? record.selector {
                show = .text
                text = stated
                title = Self.line(stated)
            } else if let name = record.name?.text {
                title = Self.line(name)
            }
            let second = show == .text ? address + "  ·  " + (kindName ?? "")
                : show == .unknown ? SwiftReasonWords.word(SwiftReasonWords.recordReasons, record.reason ?? "")
                : record.name?.text == nil ? address : address + "  ·  " + (kindName ?? "")
            rows.append(Row(id: rows.count, index: index, show: show, kind: record.kind, address: record.address,
                            section: record.section, title: title, second: second,
                            key: (text ?? record.name?.text ?? (show == .unknown ? second : title)).lowercased()
                                + "\n" + address))
        }
        for (index, range) in document.unclaimed.enumerated() {
            let address = SwiftPageText.address(range.address)
            let title = address + " – " + SwiftPageText.address(range.end)
            rows.append(Row(id: rows.count, index: index, show: .notCovered, kind: nil, address: range.address,
                            section: range.section, title: title, second: "No record covers these bytes.", key: title))
        }
        self.rows = rows
        self.literals = literals
        kinds = document.counts.proven.keys.sorted {
            SwiftReasonWords.word(SwiftReasonWords.recordKinds, $0) < SwiftReasonWords.word(SwiftReasonWords.recordKinds, $1)
        }
        func entries(_ counts: [String: Int], _ words: [String: String]) -> [Entry] {
            counts.sorted { ($1.value, $0.key) < ($0.value, $1.key) }
                .map { Entry(name: SwiftReasonWords.word(words, $0.key), count: $0.value) }
        }
        unknownCounts = entries(document.counts.unknown, SwiftReasonWords.recordReasonNames)
        provenCounts = entries(document.counts.proven, SwiftReasonWords.recordKinds)
        var banners: [String] = []
        if let declined = document.code.declined {
            let why = SwiftReasonWords.word(SwiftReasonWords.codeDeclined, declined)
            banners.append("The code of this image was not read (\(why)). Records reached only from code are missing.")
        }
        if document.captures.stopped != nil { banners.append("The walk over capture records stopped early.") }
        self.banners = banners
        ordered = document.records.indices.sorted { document.records[$0].address < document.records[$1].address }
        incoming = document.references.indices.filter { document.references[$0].address != nil }
            .sorted { (document.references[$0].address ?? 0, $0) < (document.references[$1].address ?? 0, $1) }
        outgoing = document.references.indices.sorted {
            (document.references[$0].record, $0) < (document.references[$1].record, $1)
        }
    }

    /// A text on one line: line breaks, tabs and characters that cannot be seen are written out. A very long
    /// one is cut here, and the detail holds all of it.
    static func line(_ text: String) -> String {
        var line = ""
        var count = 0
        for scalar in text.unicodeScalars {
            if count == 300 { return line + "…" }
            count += 1
            switch scalar {
            case "\n": line += "\\n"
            case "\r": line += "\\r"
            case "\t": line += "\\t"
            default:
                switch scalar.properties.generalCategory {
                case .control, .format, .lineSeparator, .paragraphSeparator:
                    line += "\\u{" + String(scalar.value, radix: 16) + "}"
                default: line.unicodeScalars.append(scalar)
                }
            }
        }
        return line
    }

    static func filter(_ rows: [Row], show: Show, kind: String?, text: String) -> [Group] {
        let sought = text.lowercased()
        var groups: [Group] = []
        var places: [String: Int] = [:]
        for row in rows where row.show == show {
            if let kind, show == .text || show == .records, row.kind != kind { continue }
            if !sought.isEmpty, !row.key.contains(sought) { continue }
            if let at = places[row.section] {
                groups[at].rows.append(row)
            } else {
                places[row.section] = groups.count
                groups.append(Group(id: row.section, rows: [row]))
            }
        }
        return groups
    }

    /// The first position whose value is not below `sought`.
    private static func first(_ positions: [Int], from sought: UInt64, _ value: (Int) -> UInt64) -> Int {
        var low = 0, high = positions.count
        while low < high {
            let middle = (low + high) / 2
            if value(positions[middle]) < sought { low = middle + 1 } else { high = middle }
        }
        return low
    }

    /// The record that starts at or holds `address`.
    func record(holding address: UInt64) -> SwiftStaticData.Record? {
        var at = Self.first(ordered, from: address, { document.records[$0].address })
        if at < ordered.count, document.records[ordered[at]].address == address { return document.records[ordered[at]] }
        guard at > 0 else { return nil }
        at -= 1
        let record = document.records[ordered[at]]
        return record.end.map { address < $0 } == true ? record : nil
    }

    func row(record address: UInt64) -> Row? {
        guard let record = self.record(holding: address) else { return nil }
        // The rows of the records stand first, in the order of the document.
        let at = Self.first(ordered, from: record.address, { document.records[$0].address })
        return at < ordered.count ? rows[ordered[at]] : nil
    }

    /// `isFunction` tells a listed function from any other address.
    func detail(_ id: Int, isFunction: @Sendable (UInt64) -> Bool, typeNames: Set<String>) -> Detail? {
        guard rows.indices.contains(id) else { return nil }
        let row = rows[id]
        if row.show == .notCovered { return uncovered(row) }
        let record = document.records[row.index]
        let heading = record.kind.map { SwiftReasonWords.word(SwiftReasonWords.recordKinds, $0) } ?? "Unknown record"
        var detail = Detail(row: row, heading: heading)
        if record.kind == "stringLiteral", record.state == "proven" {
            detail.text = literals[row.index]
            detail.textNote = detail.text != nil ? Self.literalNote : hasBytes ? Self.unreadNote : nil
            if let size = record.size { detail.facts.append(SwiftPageLine("\(size) bytes")) }
        } else {
            detail.text = record.text ?? record.selector
        }
        detail.copy = detail.text ?? SwiftPageText.address(record.address)
        let extent = record.end.map { SwiftPageText.address(record.address) + " – " + SwiftPageText.address($0) }
            ?? SwiftPageText.address(record.address)
        detail.facts.insert(SwiftPageLine(
            "\(extent)  ·  \(record.section)  ·  \(record.writable ? "writable" : "constant")"), at: 0)
        if record.state != "proven" {
            let reason = SwiftReasonWords.word(SwiftReasonWords.recordReasons, record.reason ?? "")
            detail.facts.append(SwiftPageLine("Unknown. " + reason))
        }
        if let likely = record.likely {
            let assumption = SwiftReasonWords.word(SwiftReasonWords.likelyAssumptions, likely.by)
            detail.facts.append(SwiftPageLine(
                "Likely, if \(assumption): the export says what it would be. It is not a proof."))
        }
        if let name = record.name?.text {
            let plain = SwiftPageText.withoutArguments(name)
            detail.facts.append(SwiftPageLine("Name: " + SwiftDeclaration.visible(name),
                                              typeNames.contains(plain) ? .type(plain) : nil))
        }
        if let element = record.element { detail.facts.append(SwiftPageLine("Element: " + SwiftDeclaration.visible(element))) }
        if let count = record.count { detail.facts.append(SwiftPageLine("Entries: \(count)")) }
        for use in record.uses {
            let words = SwiftReasonWords.word(SwiftReasonWords.uses, use.by)
            var line = SwiftPageLine(words + " " + SwiftPageText.address(use.from))
            if use.offset != 0 { line.text += ", at +" + SwiftPageText.address(use.offset) }
            if self.record(holding: use.from) != nil {
                line.route = .record(use.from)
            } else if isFunction(use.from) {
                line.route = .function(use.from)
            }
            detail.uses.append(line)
        }
        var at = Self.first(outgoing, from: record.address, { document.references[$0].record })
        while at < outgoing.count, document.references[outgoing[at]].record == record.address {
            detail.pointsTo.append(line(to: document.references[outgoing[at]], isFunction: isFunction))
            at += 1
        }
        var into = Self.first(incoming, from: record.address, { document.references[$0].address ?? 0 })
        while into < incoming.count {
            let reference = document.references[incoming[into]]
            guard let target = reference.address,
                  target == record.address || record.end.map({ target < $0 }) == true else { break }
            var text = "Record " + SwiftPageText.address(reference.record) + ", +" + SwiftPageText.address(reference.offset)
            if target != record.address { text += "  →  +" + SwiftPageText.address(target - record.address) }
            detail.pointedToBy.append(SwiftPageLine(text, .record(reference.record)))
            into += 1
        }
        return detail
    }

    private func line(to reference: SwiftStaticData.Reference, isFunction: (UInt64) -> Bool) -> SwiftPageLine {
        let role = SwiftReasonWords.word(SwiftReasonWords.referenceRoles, reference.role)
        let form = SwiftReasonWords.word(SwiftReasonWords.referenceForms, reference.form)
        var line = SwiftPageLine("+\(SwiftPageText.address(reference.offset))  \(role), \(form)  →  ")
        if let symbol = reference.symbol {
            line.text += SwiftDeclaration.visible(symbol)
        } else if let target = reference.address {
            if let record = self.record(holding: target) {
                line.text += "record " + SwiftPageText.address(target)
                line.route = .record(record.address)
            } else {
                line.text += (reference.targetKind == "code" ? "code " : "") + SwiftPageText.address(target)
                if isFunction(target) { line.route = .function(target) }
            }
        }
        if let declined = reference.declined {
            line.text += "  Not followed: " + (SwiftReasonWords.declinedReference(declined) ?? declined) + "."
        }
        return line
    }

    private func uncovered(_ row: Row) -> Detail {
        let range = document.unclaimed[row.index]
        var detail = Detail(row: row, heading: "Not covered")
        detail.copy = row.title
        detail.facts = [SwiftPageLine("\(row.title)  ·  \(range.section)  ·  \(range.writable ? "writable" : "constant")"),
                        SwiftPageLine("No proven record covers these bytes.")]
        detail.facts += range.metadata.map {
            SwiftPageLine("A \(SwiftReasonWords.word(SwiftReasonWords.metadataStarts, $0.kind)) starts at "
                          + SwiftPageText.address($0.address) + ". Where it ends is not stated.")
        }
        return detail
    }
}

/// The groups as one numbered list: each group's header, then its rows.
struct SwiftDataLines: Sendable {
    enum ID: Hashable, Sendable {
        case section(String)
        case row(Int)
    }

    let groups: [SwiftDataContent.Group]
    let version: Int
    let count: Int
    /// The number of each group's header.
    private let starts: [Int]

    init(_ groups: [SwiftDataContent.Group], _ version: Int) {
        self.groups = groups
        self.version = version
        var starts: [Int] = []
        var count = 0
        for group in groups {
            starts.append(count)
            count = count.advanced(by: group.rows.count.advanced(by: 1))
        }
        self.starts = starts
        self.count = count
    }

    /// The row on a line, or the title of the group that begins there.
    func line(_ number: Int) -> (title: String, row: SwiftDataContent.Row?) {
        var low = 0, high = starts.count
        while high - low > 1 {
            let middle = (low + high) / 2
            if starts[middle] <= number { low = middle } else { high = middle }
        }
        let inside = number - starts[low] - 1
        return (groups[low].id, inside < 0 ? nil : groups[low].rows[inside])
    }

    func id(_ number: Int) -> ID {
        let found = line(number)
        return found.row.map { .row($0.id) } ?? .section(found.title)
    }

    func number(of id: ID) -> Int? {
        guard case .row(let sought) = id else { return nil }
        for (group, start) in zip(groups, starts) {
            if let place = group.rows.firstIndex(where: { $0.id == sought }) { return start + 1 + place }
        }
        return nil
    }
}

/// The list, its filters and the selected record. The content and the details are made off the main actor.
@Observable @MainActor
final class SwiftDataModel {
    private(set) var content: SwiftDataContent?
    var show = SwiftDataContent.Show.text {
        didSet { if show != oldValue { refilter(after: .zero) } }
    }
    var kind: String? {
        didSet { if kind != oldValue { refilter(after: .zero) } }
    }
    var filter = "" {
        didSet { if filter != oldValue { refilter(after: .milliseconds(150)) } }
    }
    private(set) var groups: [SwiftDataContent.Group] = [] { didSet { lines = SwiftDataLines(groups, lines.version + 1) } }
    /// The headers and rows of `groups` as the list numbers them.
    private(set) var lines = SwiftDataLines([], 0)
    var selection: Int? {
        didSet { if selection != oldValue { makeDetail() } }
    }
    private(set) var detail: SwiftDataContent.Detail?
    /// Goes up when a link selected a row that the list has to scroll to.
    private(set) var reveals = 0

    /// Which addresses are listed functions, and which names are types of the image, for the links.
    @ObservationIgnored var isFunction: @Sendable (UInt64) -> Bool = { _ in false }
    @ObservationIgnored var typeNames: Set<String> = []

    @ObservationIgnored private var filtering: Task<Void, Never>?
    @ObservationIgnored private var detailing: Task<Void, Never>?

    func load(_ document: SwiftStaticData, slice: SwiftImageSlice?) async {
        let made = await Task.detached { SwiftDataContent(document, slice: slice) }.value
        content = made
        refilter(after: .zero)
        await filtering?.value
    }

    /// Selects the record of a followed link and lifts the filters that would hide it.
    func select(record address: UInt64) {
        guard let row = content?.row(record: address) else { return }
        filter = ""
        kind = nil
        show = row.show
        filtering?.cancel()
        groups = content.map { SwiftDataContent.filter($0.rows, show: row.show, kind: nil, text: "") } ?? []
        selection = row.id
        reveals += 1
    }

    private func refilter(after delay: Duration) {
        filtering?.cancel()
        guard let rows = content?.rows else { return }
        let show = show, kind = kind, text = filter
        filtering = Task {
            if delay > .zero {
                do { try await Task.sleep(for: delay) } catch { return }
            }
            let found = await Task.detached {
                SwiftDataContent.filter(rows, show: show, kind: kind, text: text)
            }.value
            guard !Task.isCancelled else { return }
            groups = found
            if !found.contains(where: { $0.rows.contains { $0.id == selection } }) {
                selection = found.first?.rows.first?.id
            }
        }
    }

    private func makeDetail() {
        detailing?.cancel()
        guard let content, let id = selection else { detail = nil; return }
        let isFunction = isFunction, typeNames = typeNames
        detailing = Task {
            let made = await Task.detached { content.detail(id, isFunction: isFunction, typeNames: typeNames) }.value
            if !Task.isCancelled { detail = made }
        }
    }

    func waitUntilSettled() async {
        await filtering?.value
        await detailing?.value
    }
}
