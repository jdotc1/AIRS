import Foundation

/// The records of one metadata document joined into entries a person browses. Everything here is a
/// function of the document: nothing is read from a binary, and nothing is claimed that it does not hold.
public struct SwiftInterface: Sendable {
    public let document: SwiftMetadataDocument
    /// By module, then name, by UTF-8 bytes; address last.
    public let entries: [SwiftInterfaceEntry]
    /// The modules of the entries, most entries first, then by name.
    public let modules: [(name: String, count: Int)]
    /// Records that belong to no entry.
    public let unplaced: [SwiftInterfaceUnplaced]

    let names: SwiftNameStyle.Index
    private let byName: [SMBytes: [Int]]
    /// The first entry of a name that has a type.
    private let firstType: [SMBytes: Int]
    /// The types of a name from the last to the first, each with fewer parameters than those before it.
    private let typesByName: [SMBytes: [(parameters: Int, position: Int)]]

    public init(_ document: SwiftMetadataDocument) {
        self.init(document, check: {})
    }

    /// `check` is called while the records are joined; what it throws, such as a cancellation, ends the join.
    public init(_ document: SwiftMetadataDocument, check: () throws -> Void) rethrows {
        self.document = document
        var join = SwiftInterfaceJoin(document)
        try join.run(check)
        entries = try join.drafts.enumerated().map { position, draft in
            if position & 255 == 0 { try check() }
            return draft.entry()
        }.enumerated().sorted { left, right in
            Self.precedes(left.element, left.offset, right.element, right.offset)
        }.map(\.element)
        try check()
        unplaced = join.unplaced
        var counts: [SMBytes: Int] = [:]
        var byName: [SMBytes: [Int]] = [:]
        var firstType: [SMBytes: Int] = [:]
        for (position, entry) in entries.enumerated() {
            if let module = entry.module { counts[SMBytes(module), default: 0] += 1 }
            let name = SMBytes(entry.name)
            byName[name, default: []].append(position)
            if entry.type != nil, firstType[name] == nil { firstType[name] = position }
        }
        self.byName = byName
        self.firstType = firstType
        var typesByName: [SMBytes: [(parameters: Int, position: Int)]] = [:]
        for (position, entry) in entries.enumerated().reversed() {
            guard let type = entry.type else { continue }
            let count = type.generic?.parameters.count ?? 0
            let name = SMBytes(entry.name)
            if let fewest = typesByName[name]?.last?.parameters, fewest <= count { continue }
            typesByName[name, default: []].append((count, position))
        }
        self.typesByName = typesByName
        modules = counts.map { (name: $0.key.string, count: $0.value) }.sorted {
            $0.count != $1.count ? $0.count > $1.count : $0.name.utf8.lexicographicallyPrecedes($1.name.utf8)
        }
        names = try Self.index(of: document, check)
    }

    /// `nil` when there is none or more than one.
    public func entry(named fullName: String) -> SwiftInterfaceEntry? {
        guard let found = byName[SMBytes(fullName)], found.count == 1 else { return nil }
        return entries[found[0]]
    }

    /// The type of this name. Two private types can share one: then the last whose parameters can all
    /// be among `count` of a type inside it.
    func type(named fullName: String, parametersAtMost count: Int) -> SwiftMetadataType? {
        let name = SMBytes(fullName)
        if let found = typesByName[name]?.first(where: { $0.parameters <= count }) { return entries[found.position].type }
        return firstType[name].flatMap { entries[$0].type }
    }

    /// The outline of a body. The views that a type of this image takes as arguments are rows of their
    /// own where its generic signature asks for a view, and so is a view of this image that a call takes.
    public func outline(of body: String) -> SwiftViewOutline {
        SwiftViewOutline(body, parameters: { name in
            guard let generic = entry(named: name)?.type?.generic else { return nil }
            var views: Set<SMBytes> = []
            for requirement in generic.requirements where requirement.kind?.isSame("conformance") == true {
                guard let subject = requirement.subject?.text, let bound = requirement.protocol?.name,
                      Self.contentProtocols.contains(SMBytes(bound)) else { continue }
                views.insert(SMBytes(subject))
            }
            return generic.parameters.map {
                .init(name: $0.name ?? "_", holdsViews: $0.name.map { views.contains(SMBytes($0)) } ?? false)
            }
        }, isView: { name in
            // Private types can share a name: the name stands for a view when all of them are views.
            let found = byName[SMBytes(name)] ?? []
            return !found.isEmpty && found.allSatisfy { position in
                entries[position].conformances.contains {
                    $0.protocol.name.map { Self.contentProtocols.contains(SMBytes($0)) } ?? false
                }
            }
        })
    }

    /// A text of an outline in the chosen style. A short one leaves out the modules of SwiftUI too,
    /// since nearly every name in an outline is from there.
    public func outlineText(_ text: String, of entry: SwiftInterfaceEntry, names choice: SwiftNameStyle.Choice) -> String {
        SwiftNameStyle.text(text, index: names, scope: .init(choice: choice, module: entry.module,
                                                             further: ["SwiftUI", "SwiftUICore"]))
    }

    /// The protocols whose values are part of a structure: not the shapes, which are drawn.
    private static let contentProtocols: Set<SMBytes> = Set(["SwiftUI.", "SwiftUICore."].flatMap { module in
        ["View", "Scene", "Commands", "ToolbarContent", "TableRowContent", "TableColumnContent", "DynamicViewContent"]
            .map { SMBytes(module + $0) }
    })

    private static func precedes(_ left: SwiftInterfaceEntry, _ leftOrder: Int,
                                 _ right: SwiftInterfaceEntry, _ rightOrder: Int) -> Bool {
        for (a, b) in [(left.module ?? "", right.module ?? ""), (left.name, right.name)] where !a.utf8.elementsEqual(b.utf8) {
            return a.utf8.lexicographicallyPrecedes(b.utf8)
        }
        let a = left.address ?? 0, b = right.address ?? 0
        return a != b ? a < b : leftOrder < rightOrder
    }

    private static func index(of document: SwiftMetadataDocument,
                              _ check: () throws -> Void) rethrows -> SwiftNameStyle.Index {
        var index = SwiftNameStyle.Index()
        var references: [SwiftMetadataReference] = []
        for (position, type) in document.types.enumerated() {
            if position & 255 == 0 { try check() }
            if let module = type.module { index.add(module: module) }
            index.add(type.name, isName: true)
            references += (type.generic?.requirements ?? []).compactMap(\.protocol)
        }
        for item in document.protocols {
            if let module = item.module { index.add(module: module) }
            index.add(item.name, isName: true)
            index.add(protocol: item.name)
            references += item.requirementSignature.compactMap(\.protocol)
        }
        for item in document.conformances {
            try check()
            references += [item.type, item.protocol]
            references += item.conditions.compactMap(\.protocol)
            if let name = item.protocol.name { index.add(protocol: name) }
        }
        for name in document.associatedTypes.compactMap(\.protocol.text) { index.add(protocol: name) }
        let typeReferences = document.writtenTypeReferences
        references += typeReferences.flatMap(\.references)
        for (position, reference) in references.enumerated() {
            if position & 255 == 0 { try check() }
            if let name = reference.name { index.add(name, isName: true) }
        }
        // What a requirement or a type names as a protocol also says where such a path ends.
        let requirements = document.types.flatMap { $0.generic?.requirements ?? [] }
            + document.protocols.flatMap(\.requirementSignature) + document.conformances.flatMap(\.conditions)
        for name in requirements.compactMap(\.protocol?.name) {
            try check()
            index.add(protocol: name)
        }
        for reference in references where reference.kind?.isSame("protocol") == true {
            if let name = reference.name { index.add(protocol: name) }
        }
        for (position, reference) in typeReferences.enumerated() {
            if position & 255 == 0 { try check() }
            if let text = reference.text { index.add(text) }
        }
        return index
    }
}

public struct SwiftInterfaceEntry: Identifiable, Sendable {
    public enum Kind: String, CaseIterable, Sendable {
        case structure, enumeration, `class`, actor, `protocol`, extended
    }

    /// Unique in the image and the same for the same document.
    public let id: String
    public let kind: Kind
    public let name: String
    public let module: String?
    public let isPrivate: Bool
    /// The descriptor; `nil` for a type of another module.
    public let address: UInt64?
    /// Conforms to `View` of SwiftUI or SwiftUICore.
    public let isView: Bool
    /// The associated type `Body` of the protocols of SwiftUI, SwiftUICore and WidgetKit.
    public let bodies: [SwiftInterfaceBody]
    public let conformances: [SwiftMetadataConformance]
    public let associatedTypes: [SwiftMetadataAssociatedTypes]
    public let type: SwiftMetadataType?
    public let `protocol`: SwiftMetadataProtocol?
    public let layout: SwiftMetadataBuiltinLayout?
    /// Every declined part of this entry's records.
    public let gaps: [SwiftInterfaceGap]

    /// The names a search looks in, as they are shown and already folded.
    let searchText: String

    /// Looks in the name, the fields, the cases and the associated types; case and diacritics are ignored.
    public func matches(_ query: String) -> Bool {
        query.isEmpty || searchText.range(of: Self.folded(SwiftDeclaration.visible(query)), options: .literal) != nil
    }

    static func folded(_ text: String) -> String {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
    }
}

public struct SwiftInterfaceBody: Sendable {
    public let protocolName: String
    public let type: SwiftMetadataTypeRef
}

public struct SwiftInterfaceGap: Sendable, Hashable {
    /// Where, in words.
    public let place: String
    public let code: String
}

public struct SwiftInterfaceUnplaced: Sendable, Hashable {
    public enum Record: String, Sendable { case conformance, associatedTypes, builtinLayout, unattachedFields }
    public let record: Record
    public let address: UInt64
    /// The type the record is about, as far as the record says.
    public let subject: String
    public let reason: String
    /// The protocol of a conformance or of associated types, when it was read.
    let protocolName: String?
    /// The reasons of every declined part of the record.
    let declined: [String]

    /// A part of the record was declined; otherwise it was only not placed.
    public var isUnread: Bool { !declined.isEmpty }
    /// A size record or a field description without an entry, which a complete image holds too.
    public var isExpected: Bool { !isUnread && (record == .builtinLayout || record == .unattachedFields) }

    /// The record and why it is where it is, as the page and the export write it.
    public var line: String {
        var words = switch record {
        case .conformance: "conformance"
        case .associatedTypes: "associated types"
        case .builtinLayout: "size record"
        case .unattachedFields: "field description"
        }
        if !subject.isEmpty { words += " of " + subject }
        if let protocolName { words += (record == .conformance ? " to " : " for ") + protocolName }
        words += " (record 0x\(String(address, radix: 16))): " + reason
        let further = declined.map(SwiftMetadataReason.words).filter { reason.utf8.firstRange(of: $0.utf8) == nil }
        if !further.isEmpty { words += "; not read: " + further.joined(separator: ", ") }
        return SwiftDeclaration.visible(words)
    }

    init(_ record: Record, address: UInt64, subject: String, reason: String, protocolName: String? = nil,
         json: SMJSON) {
        self.record = record; self.address = address; self.subject = subject; self.reason = reason
        self.protocolName = protocolName
        var codes: Set<SMBytes> = []
        Self.collect(json, into: &codes, isReason: false)
        declined = codes.sorted().map(\.string)
    }

    /// The reasons under `declined`, one or a list of them, anywhere in a record.
    private static func collect(_ value: SMJSON, into codes: inout Set<SMBytes>, isReason: Bool) {
        switch value {
        case .object(let fields):
            for (key, field) in fields { collect(field, into: &codes, isReason: key.isSame("declined")) }
        case .fields(let fields):
            for (key, field) in fields { collect(field, into: &codes, isReason: key.isSame("declined")) }
        case .array(let list):
            for item in list { collect(item, into: &codes, isReason: isReason) }
        case .list(let count, let element):
            for position in 0..<count { collect(element(position), into: &codes, isReason: isReason) }
        case .string(let code): if isReason { codes.insert(SMBytes(code)) }
        case .integer, .negative, .bool, .null: break
        }
    }
}

/// Joins the records. A record with an address or a symbol is placed before one that only has a name,
/// so that the name then finds what is already there.
private struct SwiftInterfaceJoin {
    struct Draft {
        let id: String
        let name: String
        var module: String?
        var address: UInt64?
        var type: SwiftMetadataType?
        var item: SwiftMetadataProtocol?
        var layout: SwiftMetadataBuiltinLayout?
        var conformances: [SwiftMetadataConformance] = []
        var associated: [SwiftMetadataAssociatedTypes] = []

        func entry() -> SwiftInterfaceEntry {
            var kind = SwiftInterfaceEntry.Kind.extended
            if let type {
                switch SMBytes(type.kind) {
                case "struct": kind = .structure
                case "enum": kind = .enumeration
                default:
                    let isActor = type.traits.contains { $0.isSame("actor") || $0.isSame("defaultActor") }
                    kind = isActor ? .actor : .class
                }
            } else if item != nil {
                kind = .protocol
            }
            let views: Set<SMBytes> = ["SwiftUI.View", "SwiftUICore.View"]
            var bodies: [SwiftInterfaceBody] = []
            for record in associated {
                guard let name = record.protocol.text,
                      ["SwiftUI.", "SwiftUICore.", "WidgetKit."].contains(where: { name.begins($0) }) else { continue }
                for member in record.types where member.name?.isSame("Body") == true {
                    bodies.append(.init(protocolName: name, type: member.type))
                }
            }
            var searched = [name]
            searched += (type?.fields ?? []).compactMap(\.name)
            searched += item?.associatedTypes ?? []
            searched += associated.flatMap(\.types).compactMap(\.name)
            return .init(
                id: id, kind: kind, name: name, module: module,
                isPrivate: type?.private ?? item?.private ?? false, address: address,
                isView: conformances.contains { $0.protocol.name.map { views.contains(SMBytes($0)) } ?? false },
                bodies: bodies, conformances: conformances, associatedTypes: associated, type: type,
                protocol: item, layout: layout, gaps: gaps(),
                searchText: SwiftInterfaceEntry.folded(searched.map(SwiftDeclaration.visible).joined(separator: "\n")))
        }

        private func gaps() -> [SwiftInterfaceGap] {
            // One for each declined thing, also where two have the same words: the page adds them up.
            var found: [SwiftInterfaceGap] = []
            func add(_ place: String, _ code: String?) {
                if let code { found.append(.init(place: place, code: code)) }
            }
            func at(_ address: UInt64) -> String { "at 0x" + String(address, radix: 16) }
            func part(_ entry: String, _ prefix: String = "") {
                let words: [SMBytes: String] = [
                    "accessor": "accessor", "generic": "generic signature", "trailing": "rest of the descriptor",
                    "requirementSignature": "requirement signature", "requirements": "requirements",
                    "associatedTypes": "associated type names", "witnessTable": "witness table",
                    "conditions": "conditions", "witnesses": "witnesses", "globalActor": "global actor"
                ]
                guard let colon = entry.utf8.firstIndex(of: 0x3A) else { return add(prefix + "record", entry) }
                let name = String(decoding: entry.utf8[..<colon], as: UTF8.self)
                add(prefix + (words[SMBytes(name)] ?? name),
                    String(decoding: entry.utf8[entry.utf8.index(after: colon)...], as: UTF8.self))
            }
            func requirements(_ list: [SwiftMetadataRequirement], _ place: String) {
                for (number, requirement) in list.enumerated() {
                    add("\(place) \(number + 1)", requirement.declined)
                    add("subject of \(place) \(number + 1)", requirement.subject?.declined)
                    add("type of \(place) \(number + 1)", requirement.type?.declined)
                    add("protocol of \(place) \(number + 1)", requirement.protocol?.declined)
                }
            }
            if let type {
                type.declined.forEach { part($0) }
                if type.fieldMetadata.begins("declined:") { add("fields", type.fieldMetadata.afterBytes(9)) }
                add("superclass", type.superclass?.declined)
                requirements(type.generic?.requirements ?? [], "generic requirement")
                let isEnum = type.kind.isSame("enum")
                for (number, field) in type.fields.enumerated() {
                    let name = field.name ?? "number \(number + 1)"
                    add("\(isEnum ? "case" : "field") \(name)", field.declined)
                    add("\(isEnum ? "payload of case" : "type of field") \(name)", field.type?.declined)
                }
            }
            if let item {
                item.declined.forEach { part($0) }
                requirements(item.requirementSignature, "signature requirement")
                for requirement in item.requirements {
                    add("requirement [\(requirement.index)]", requirement.declined)
                    add("default type of requirement [\(requirement.index)]", requirement.defaultType?.declined)
                }
            }
            for conformance in conformances {
                let name = conformance.protocol.name.map { "conformance to \($0)" }
                    ?? "the conformance \(at(conformance.address))"
                conformance.declined.forEach { part($0, name + ": ") }
                add("protocol of " + name, conformance.protocol.declined)
                add("type of " + name, conformance.type.declined)
                requirements(conformance.conditions, name + ": condition")
                add("global actor of " + name, conformance.globalActor?.declined)
                add("context of " + name, conformance.retroactiveContext?.declined)
            }
            for record in associated {
                let owner = record.protocol.text ?? "a protocol"
                add("protocol of the associated types \(at(record.address))", record.protocol.declined)
                add("conforming type of associated types of \(owner)", record.conforming.declined)
                for member in record.types {
                    add("name of an associated type of \(owner)", member.declined)
                    add("associated type \(member.name ?? "without a name") of \(owner)", member.type.declined)
                }
            }
            if let layout { add("size record", layout.type.declined) }
            return found
        }
    }

    /// What a record says about its type.
    private enum Target {
        case address(UInt64, name: String?)
        case symbol(String, name: String)
        case name(String)
        case none(String)
    }

    let document: SwiftMetadataDocument
    var drafts: [Draft] = []
    var unplaced: [SwiftInterfaceUnplaced] = []
    private var ids: Set<SMBytes> = []
    /// The next number to try for an id that was taken.
    private var numbers: [SMBytes: Int] = [:]
    private var typeAt: [UInt64: Int] = [:]
    private var typesNamed: [SMBytes: [Int]] = [:]
    private var extended: [SMBytes: Int] = [:]
    private var extendedNamed: [SMBytes: [Int]] = [:]

    init(_ document: SwiftMetadataDocument) { self.document = document }

    mutating func run(_ check: () throws -> Void) rethrows {
        for type in document.types {
            try check()
            let position = add("type " + Self.hex(type.address), name: type.name, module: type.module) {
                $0.type = type
                $0.address = type.address
            }
            typeAt[type.address] = position
            typesNamed[SMBytes(type.name), default: []].append(position)
        }
        for item in document.protocols {
            try check()
            _ = add("protocol " + Self.hex(item.address), name: item.name, module: item.module) {
                $0.item = item
                $0.address = item.address
            }
        }
        let conformances = try document.conformances.map { try check(); return ($0, target($0.type)) }
        let associated = try document.associatedTypes.map { try check(); return ($0, target($0.conforming)) }
        for byName in [false, true] {
            for (record, target) in conformances where Self.isName(target) == byName {
                try check()
                let (position, reason) = place(target)
                if let position { drafts[position].conformances.append(record) }
                else {
                    unplaced.append(.init(.conformance, address: record.address,
                                          subject: record.type.name ?? record.type.symbol ?? "", reason: reason,
                                          protocolName: record.protocol.name, json: record.json))
                }
            }
            for (record, target) in associated where Self.isName(target) == byName {
                try check()
                let (position, reason) = place(target)
                if let position { drafts[position].associated.append(record) }
                else {
                    unplaced.append(.init(.associatedTypes, address: record.address,
                                          subject: record.conforming.text ?? record.conforming.mangled ?? "",
                                          reason: reason, protocolName: record.protocol.text, json: record.json))
                }
            }
        }
        // The two passes above changed the order; lists keep that of the document, which is by address.
        for position in drafts.indices {
            drafts[position].conformances.sort { $0.address < $1.address }
            drafts[position].associated.sort { $0.address < $1.address }
        }
        unplaced.sort { $0.record == $1.record ? $0.address < $1.address : $0.record == .conformance }
        try layouts(check)
        for record in document.unattachedFields {
            try check()
            let isProtocol = record.kind.lowercased().utf8.reversed().starts(with: "protocol".utf8.reversed())
            unplaced.append(.init(
                .unattachedFields, address: record.address,
                subject: record.type.text ?? record.type.mangled ?? "",
                reason: isProtocol ? "a protocol, which has no fields"
                    : "fields of a type that is not listed",
                json: record.json))
        }
    }

    private mutating func layouts(_ check: () throws -> Void) rethrows {
        var named: [SMBytes: [Int]] = [:]
        for (position, draft) in drafts.enumerated() { named[SMBytes(draft.name), default: []].append(position) }
        let ownModules = Set(document.types.compactMap(\.module).map { SMBytes($0) })
        for record in document.builtinLayouts {
            try check()
            func decline(_ reason: String) {
                unplaced.append(.init(.builtinLayout, address: record.address,
                                      subject: record.type.text ?? record.type.mangled ?? "", reason: reason,
                                      json: record.json))
            }
            guard let text = record.type.text else {
                decline("size of a type that was not read: " + SwiftMetadataReason.words(record.type.declined ?? "nullReference"))
                continue
            }
            guard case .nominal(let levels) = SwiftTypeText(text), levels.allSatisfy({ $0.arguments.isEmpty }) else {
                decline("size of a type with arguments or without a name")
                continue
            }
            let name = levels.map(\.name).joined(separator: ".")
            let found = named[SMBytes(name)] ?? []
            if found.count > 1 {
                decline("size of a type whose name more than one entry has")
            } else if let position = found.first {
                if let address = record.type.references.first?.address, let own = drafts[position].address, own != address {
                    decline("size of another type with the same name")
                } else if drafts[position].layout != nil {
                    decline("a second size for one type")
                } else {
                    drafts[position].layout = record
                }
            } else if let module = Self.module(of: name), ownModules.contains(SMBytes(module)) {
                decline("size of a type that has no entry here")
            } else {
                decline("size of a type of another module")
            }
        }
    }

    private mutating func add(_ id: String, name: String, module: String?, _ fill: (inout Draft) -> Void) -> Int {
        var unique = id
        if !ids.insert(SMBytes(unique)).inserted {
            var number = numbers[SMBytes(id)] ?? 2
            repeat {
                unique = "\(id) \(number)"
                number += 1
            } while !ids.insert(SMBytes(unique)).inserted
            numbers[SMBytes(id)] = number
        }
        var draft = Draft(id: unique, name: name, module: module)
        fill(&draft)
        drafts.append(draft)
        return drafts.count - 1
    }

    /// An id holds an address or a number and no text of the document: a view compares it as a `String`.
    private mutating func addExtended(_ key: String, name: String, isAddress: Bool = false) -> Int {
        if let position = extended[SMBytes(key)] { return position }
        let id = "extended " + (isAddress ? key : String(extended.count + 1))
        let position = add(id, name: name, module: Self.module(of: name)) { _ in }
        extended[SMBytes(key)] = position
        extendedNamed[SMBytes(name), default: []].append(position)
        return position
    }

    private func target(_ reference: SwiftMetadataReference, name: String? = nil) -> Target {
        let name = reference.name ?? name
        // The address of an Objective-C class is that of its name, not of a descriptor.
        if reference.kind?.isSame("objcClass") != true {
            if let address = reference.address { return .address(address, name: name) }
            if let symbol = reference.symbol, let name { return .symbol(symbol, name: name) }
        }
        if let name { return .name(name) }
        return .none(reference.declined.map { "the type was not read: " + SwiftMetadataReason.words($0) }
            ?? "the record does not name its type")
    }

    private func target(_ conforming: SwiftMetadataTypeRef) -> Target {
        let name = conforming.text.flatMap(Self.nominalName)
        if conforming.mangled?.begins("_____") == true, let reference = conforming.references.first {
            return target(reference, name: name)
        }
        if let name { return .name(name) }
        return .none(conforming.declined.map { "the type was not read: " + SwiftMetadataReason.words($0) }
            ?? "the conforming type has no name")
    }

    private mutating func place(_ target: Target) -> (Int?, String) {
        switch target {
        case .address(let address, let name):
            if let position = typeAt[address] { return (position, "") }
            guard let name else { return (nil, "the type at \(Self.hex(address)) is not listed and has no name") }
            return (addExtended(Self.hex(address), name: name, isAddress: true), "")
        case .symbol(let symbol, let name):
            return (addExtended(symbol, name: name), "")
        case .name(let name):
            let types = typesNamed[SMBytes(name)] ?? []
            let others = extendedNamed[SMBytes(name)] ?? []
            if types.count == 1 { return (types[0], "") }
            if types.count > 1 || others.count > 1 { return (nil, "more than one type has the name \(name)") }
            return (others.first ?? addExtended(name, name: name), "")
        case .none(let reason):
            return (nil, reason)
        }
    }

    private static func isName(_ target: Target) -> Bool {
        if case .name = target { return true }
        return false
    }

    private static func nominalName(_ text: String) -> String? {
        switch SwiftTypeText(text) {
        case .nominal(let levels): levels.map(\.name).joined(separator: ".")
        case .optional(_, let unwrapped): unwrapped ? "Swift.ImplicitlyUnwrappedOptional" : "Swift.Optional"
        case .array: "Swift.Array"
        case .dictionary: "Swift.Dictionary"
        default: nil
        }
    }

    /// The first component of a full name, or the module of the extension that declares it.
    private static func module(of name: String) -> String? {
        let tokens = SwiftNameScanner.tokens(name)
        switch tokens.first {
        case .extensionOf(let module): return module
        case .path(let parts, _) where parts.count > 1: return parts[0]
        default: return nil
        }
    }

    private static func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
}
