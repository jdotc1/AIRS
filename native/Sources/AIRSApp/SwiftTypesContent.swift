import Foundation
import AIRSCore

/// Values the Swift Types page shows. All of them are made off the main thread from one document
/// and say nothing that the document does not.

enum SwiftTypesKind: String, CaseIterable, Identifiable, Sendable {
    case all, structures, enumerations, classes, actors, protocols, views, extended
    var id: Self { self }

    var title: String {
        switch self {
        case .all: "All"
        case .structures: "Structures"
        case .enumerations: "Enumerations"
        case .classes: "Classes"
        case .actors: "Actors"
        case .protocols: "Protocols"
        case .views: "SwiftUI Views"
        case .extended: "Extended Types"
        }
    }

    func includes(_ entry: SwiftInterfaceEntry) -> Bool {
        switch self {
        case .all: true
        case .structures: entry.kind == .structure
        case .enumerations: entry.kind == .enumeration
        case .classes: entry.kind == .class
        case .actors: entry.kind == .actor
        case .protocols: entry.kind == .protocol
        case .views: entry.isView
        case .extended: entry.kind == .extended
        }
    }
}

extension SwiftInterfaceEntry.Kind {
    var title: String {
        switch self {
        case .structure: "Structure"
        case .enumeration: "Enumeration"
        case .class: "Class"
        case .actor: "Actor"
        case .protocol: "Protocol"
        case .extended: "Extended type"
        }
    }

    var symbol: String {
        switch self {
        case .structure: "s.square"
        case .enumeration: "e.square"
        case .class: "c.square"
        case .actor: "a.square"
        case .protocol: "p.square"
        case .extended: "puzzlepiece.extension"
        }
    }
}

/// A full name split into what a row shows: its last component and what that stands in.
struct SwiftTypesName: Sendable, Equatable {
    let short: String
    let outer: String

    /// Splits at the last `.` that is outside parentheses, angle brackets, guillemets and backticks. It goes
    /// by bytes: comparing a character that holds a long run of marks takes long.
    init(_ name: String) {
        var depth = 0, quoted = false
        var before: UInt8 = 0
        var last: String.Index?
        for index in name.utf8.indices {
            let byte = name.utf8[index]
            switch byte {
            case 0x60: quoted.toggle() // `
            case 0x28, 0x3C, 0x5B: if !quoted { depth += 1 } // ( < [
            case 0x29, 0x3E, 0x5D: if !quoted { depth -= 1 } // ) > ]
            case 0xAB where before == 0xC2: if !quoted { depth += 1 } // «
            case 0xBB where before == 0xC2: if !quoted { depth -= 1 } // »
            case 0x2E: if !quoted, depth == 0 { last = index } // .
            default: break
            }
            before = byte
        }
        if let last {
            short = String(decoding: name.utf8[name.utf8.index(after: last)...], as: UTF8.self)
            outer = String(decoding: name.utf8[..<last], as: UTF8.self)
        } else {
            short = name
            outer = ""
        }
    }

    /// The name as a row writes it: without its own module, `Swift` or `__C`, and without the mark of
    /// an extension that its own module declares. A help tag always has the full name.
    static func inModule(_ name: String, _ module: String?) -> String {
        var bytes = name.utf8[...]
        func drop(_ prefix: String) -> Bool {
            guard bytes.starts(with: prefix.utf8) else { return false }
            bytes = bytes.dropFirst(prefix.utf8.count)
            return true
        }
        if let module { _ = drop("(extension in \(module)):") }
        for prefix in [module, "Swift", "__C"].compactMap({ $0 }) where drop(prefix + ".") { break }
        return String(decoding: bytes, as: UTF8.self)
    }
}

struct SwiftTypesRow: Identifiable, Sendable, Equatable {
    let id: String
    let kind: SwiftInterfaceEntry.Kind
    let name: String
    /// The enclosing type and what the records hold. The kind is the row's symbol, the module its group.
    let about: String
    /// As it is shown, like the name.
    let fullName: String

    init(_ entry: SwiftInterfaceEntry) {
        id = entry.id; kind = entry.kind; fullName = SwiftDeclaration.visible(entry.name)
        let inside = SwiftTypesName(SwiftTypesName.inModule(entry.name, entry.module))
        name = SwiftDeclaration.visible(inside.short)
        about = SwiftDeclaration.visible([inside.outer, entry.isView ? "View" : "", Self.contents(entry)]
            .filter { !$0.isEmpty }.joined(separator: " · "))
    }

    /// A count only where the image has the records to count.
    private static func contents(_ entry: SwiftInterfaceEntry) -> String {
        func some(_ count: Int, _ word: String) -> String { "\(count == 0 ? "no" : "\(count)") \(word)\(count == 1 ? "" : "s")" }
        if let item = entry.protocol {
            if item.declined.contains(where: { $0.utf8.starts(with: "requirements:".utf8) }) { return "requirements not read" }
            // A base protocol and the conformance of an associated type have a record, but declare nothing.
            func declares(_ kind: String?) -> Bool {
                !["baseProtocol", "associatedConformance"].contains { kind?.utf8.elementsEqual($0.utf8) == true }
            }
            return some(item.requirements.count { declares($0.kind) }, "requirement")
        }
        guard let type = entry.type else { return some(entry.conformances.count, "conformance") }
        let word = type.kind.utf8.elementsEqual("enum".utf8) ? "case" : "field"
        if type.fieldMetadata.utf8.elementsEqual("read".utf8) { return some(type.fields.count, word) }
        if let payload = type.payloadCases, let empty = type.emptyCases { return some(payload + empty, word) }
        return "\(word)s not \(type.fieldMetadata.utf8.starts(with: "declined:".utf8) ? "read" : "recorded")"
    }
}

/// The visible rows of one module.
struct SwiftTypesGroup: Identifiable, Sendable, Equatable {
    /// The number of the module among those of the image: two names can be one identity as a `String`.
    let id: Int
    /// As it is shown.
    let module: String?
    var rows: [SwiftTypesRow]
    var title: String { module ?? "No module" }

    /// Modules keep the interface's order. Inside one, rows go by the name they show, not by the full
    /// name, which would put every extension first.
    static func make(_ interface: SwiftInterface, filter: String, kind: SwiftTypesKind) -> [SwiftTypesGroup] {
        var groups: [SwiftTypesGroup] = []
        var number = -1
        var module: [UInt8]?
        for entry in interface.entries {
            // The entries of a module stand together, by the bytes of its name.
            let next = entry.module.map { Array($0.utf8) }
            if number < 0 || next != module { number += 1; module = next }
            guard kind.includes(entry), entry.matches(filter) else { continue }
            let row = SwiftTypesRow(entry)
            if let last = groups.indices.last, groups[last].id == number {
                groups[last].rows.append(row)
            } else {
                groups.append(.init(id: number, module: entry.module.map(SwiftDeclaration.visible), rows: [row]))
            }
        }
        for index in groups.indices {
            groups[index].rows.sort {
                let order = $0.name.localizedStandardCompare($1.name)
                return order == .orderedSame ? $0.fullName.utf8.lexicographicallyPrecedes($1.fullName.utf8)
                    : order == .orderedAscending
            }
        }
        return groups
    }
}

/// What was declined, by section and by the records that were read.
struct SwiftTypesDeclined: Sendable, Equatable {
    struct Section: Identifiable, Sendable, Equatable {
        let id: Int
        let name: String
        let records: Int
        let read: Int
        let reasons: [String]
    }

    /// Declined records of the sections, declined parts of the records that were read, and records
    /// with a declined part that are not with any entry.
    let count: Int
    /// Conformances and associated types that were read whole and are not with any entry.
    let notPlaced: Int
    let isComplete: Bool
    let sections: [Section]
    let parts: [String]
    /// The records that are not with any declaration, each with its reason.
    let unplaced: [String]
    /// Size records and field descriptions without an entry, which a complete image holds too.
    let expected: [String]

    var sentence: String? {
        var said: [String] = []
        if count > 0 { said.append(count == 1 ? "1 part could not be read." : "\(count) parts could not be read.") }
        if notPlaced > 0 {
            said.append(notPlaced == 1 ? "1 record could not be placed." : "\(notPlaced) records could not be placed.")
        }
        if count == 0, !isComplete { said.insert("Some parts could not be read or were not recognized.", at: 0) }
        return said.isEmpty ? nil : said.joined(separator: " ")
    }

    init(_ interface: SwiftInterface) {
        let document = interface.document
        var parts: [[UInt8]: Int] = [:]
        for entry in interface.entries {
            for gap in entry.gaps { parts[Array(SwiftMetadataReason.words(gap.code).utf8), default: 0] += 1 }
        }
        sections = document.sections.enumerated().map { position, section in
            Section(id: position, name: SwiftDeclaration.visible(section.name), records: section.records,
                    read: section.read,
                    reasons: SwiftMetadataReason.counted(section.declined).map(SwiftDeclaration.visible))
        }
        let unread = interface.unplaced.count { $0.isUnread }
        count = document.sections.reduce(0) { $0 + $1.declined.values.reduce(0, +) } + parts.values.reduce(0, +) + unread
        notPlaced = interface.unplaced.count { !$0.isUnread && !$0.isExpected }
        unplaced = interface.unplaced.filter { !$0.isExpected }.map(\.line)
        expected = interface.unplaced.filter(\.isExpected).map(\.line)
        isComplete = document.isComplete
        self.parts = Self.lines(parts)
    }

    private static func lines(_ counts: [[UInt8]: Int]) -> [String] {
        counts.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key.lexicographicallyPrecedes($1.key) }
            .map { SwiftDeclaration.visible("\($0.value) × \(String(decoding: $0.key, as: UTF8.self))") }
    }
}

/// One document as the page holds it, replaced as a whole.
struct SwiftTypesContent: Sendable {
    let interface: SwiftInterface
    let url: URL
    let architecture: String
    let choices: [String]
    let isSaved: Bool
    let counts: [SwiftTypesKind: Int]
    let declined: SwiftTypesDeclined
    private let positions: [String: Int]

    init(_ document: SwiftMetadataDocument, url: URL, choices: [String], isSaved: Bool,
         check: () throws -> Void) rethrows {
        let interface = try SwiftInterface(document, check: check)
        self.interface = interface
        self.url = url; self.choices = choices; self.isSaved = isSaved
        architecture = document.image.architecture
        var counts: [SwiftTypesKind: Int] = [:]
        var positions: [String: Int] = [:]
        for (position, entry) in interface.entries.enumerated() {
            positions[entry.id] = position
            for kind in SwiftTypesKind.allCases where kind.includes(entry) { counts[kind, default: 0] += 1 }
        }
        self.counts = counts
        self.positions = positions
        declined = SwiftTypesDeclined(interface)
    }

    func entry(_ id: String) -> SwiftInterfaceEntry? { positions[id].map { interface.entries[$0] } }

    var summary: String {
        func some(_ count: Int, _ word: String) -> String { "\(count.formatted()) \(word)\(count == 1 ? "" : "s")" }
        let document = interface.document
        let counts = "\(some(document.types.count, "type")), \(some(document.protocols.count, "protocol")) and \(some(document.conformances.count, "conformance"))."
        return [counts, declined.sentence].compactMap { $0 }.joined(separator: " ")
    }
}

/// The selected entry: its declaration, the structure of its bodies and what its records say.
struct SwiftTypesDetail: Sendable, Equatable {
    /// The address of the type's descriptor when the entry is a SwiftUI view.
    let viewDescriptor: UInt64?
    struct Fact: Sendable, Equatable {
        let label: String
        let value: String
    }

    struct Node: Identifiable, Sendable, Equatable {
        let id: Int
        let depth: Int
        let hasChildren: Bool
        let role: String?
        let title: String
        let detail: String?
        let modifiers: String?
        /// The recorded types of the modifiers, for the help tag.
        let types: String?
        /// The entry of this image that the row's type is.
        let link: String?
    }

    struct Body: Identifiable, Sendable, Equatable {
        let id: Int
        let title: String
        let nodes: [Node]
        /// Why the type of the body was not read.
        let failure: String?
    }

    let id: String
    /// The name as the document has it, to find the entry again. It is held as bytes, so that two details
    /// are compared by them.
    private let nameBytes: [UInt8]
    var fullName: String { String(decoding: nameBytes, as: UTF8.self) }
    let title: String
    let kind: SwiftInterfaceEntry.Kind
    let module: String?
    let isPrivate: Bool
    let declaration: SwiftDeclaration
    /// The declaration with nothing cut, for the pasteboard.
    let copyText: String
    let isCut: Bool
    let bodies: [Body]
    let facts: [Fact]
    let gaps: [String]

    static let longestType = 400

    init(_ interface: SwiftInterface, _ entry: SwiftInterfaceEntry, names: SwiftNameStyle.Choice) {
        viewDescriptor = entry.isView ? entry.type?.address : nil
        id = entry.id; nameBytes = Array(entry.name.utf8); kind = entry.kind; isPrivate = entry.isPrivate
        module = entry.module.map(SwiftDeclaration.visible)
        declaration = interface.declaration(of: entry, names: names, longestType: Self.longestType)
        // The declaration's own name run is the short name by the interface's rules.
        let written = declaration.lines.first?.first { $0.role == .name }?.text
        title = names == .full ? SwiftDeclaration.visible(entry.name)
            : written ?? SwiftDeclaration.visible(SwiftTypesName.inModule(entry.name, entry.module))
        let whole = interface.declaration(of: entry, names: names, longestType: nil)
        copyText = whole.text
        isCut = whole != declaration
        bodies = entry.bodies.enumerated().map { position, body in
            let owner = SwiftDeclaration.visible(SwiftTypesName(body.protocolName).short)
            let title = owner.utf8.elementsEqual("View".utf8) ? "View structure" : "\(owner) structure"
            guard let text = body.type.text else {
                return Body(id: position, title: title, nodes: [],
                            failure: SwiftDeclaration.visible(SwiftMetadataReason.words(body.type.declined ?? "nullReference")))
            }
            let rows = interface.outline(of: text).rows
            func written(_ text: String) -> String { interface.outlineText(text, of: entry, names: names) }
            let nodes = rows.indices.map { index in
                let row = rows[index]
                let target = row.typeName.flatMap { interface.entry(named: $0) }
                return Node(id: index, depth: row.depth,
                            hasChildren: index + 1 < rows.count && rows[index + 1].depth > row.depth,
                            role: row.role.map(written), title: written(row.title), detail: row.detail.map(written),
                            modifiers: row.modifiers.isEmpty ? nil : row.modifiers.map { written($0.name) }.joined(separator: "  "),
                            types: row.modifiers.isEmpty ? nil
                                : row.modifiers.map { SwiftDeclaration.visible($0.typeText) }.joined(separator: "\n"),
                            link: target.flatMap { $0.id == entry.id ? nil : $0.id })
            }
            return Body(id: position, title: title, nodes: nodes, failure: nil)
        }
        facts = Self.facts(entry)
        gaps = entry.gaps.map { SwiftDeclaration.visible("\($0.place): \(SwiftMetadataReason.words($0.code))") }
    }

    private static func facts(_ entry: SwiftInterfaceEntry) -> [Fact] {
        var facts: [Fact] = []
        func add(_ label: String, _ value: String) {
            facts.append(.init(label: label, value: SwiftDeclaration.visible(value)))
        }
        func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
        add("Descriptor", entry.address.map(hex) ?? "none in this image")
        if let section = entry.type?.section ?? (entry.protocol == nil ? nil : "__swift5_protos") { add("Section", section) }
        if let layout = entry.layout { add("Field size", "\(layout.size) bytes, alignment \(layout.alignment), stride \(layout.stride)") }
        var traits = entry.type?.traits ?? []
        if let item = entry.protocol {
            if item.classConstrained { traits.append("classConstrained") }
            if item.resilient { traits.append("resilient") }
            if let special = item.special { traits.append(special) }
        }
        if !traits.isEmpty { add("Traits", traits.joined(separator: ", ")) }
        for conformance in entry.conformances where conformance.protocol.name == nil {
            let reason = conformance.protocol.declined.map(SwiftMetadataReason.words) ?? "the record does not name it"
            add("Conformance", "record at \(hex(conformance.address)) to a protocol without a name: \(reason)")
        }
        return facts
    }
}
