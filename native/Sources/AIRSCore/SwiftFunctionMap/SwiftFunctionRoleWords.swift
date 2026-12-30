import Foundation

/// The words of a role, made from the entry of the map and the records of the metadata document.
struct SwiftFunctionRoleWords: Sendable {
    typealias Role = SwiftFunctionRole
    typealias Fact = SwiftFunctionRole.Fact

    /// The scalars of one name that are shown, and that a search text takes.
    static let nameLimit = 1_024
    static let searchNameLimit = 256

    /// A type or protocol as it is shown.
    private struct Owner {
        var name: String?
        var kind: String?
        var privateDescriptor: UInt64?
        /// What stands for the name when the image gives none.
        var unread = ""

        var phrase: String {
            guard let name else { return unread }
            guard let privateDescriptor else { return name }
            return "\(name) (private, descriptor \(SwiftFunctionRoleWords.hex(privateDescriptor)))"
        }
    }

    private let map: SwiftFunctionMap
    private let metadata: SwiftMetadataDocument
    private let types: [UInt64: Int]
    private let protocols: [UInt64: Int]
    private let conformances: [UInt64: Int]

    init(map: SwiftFunctionMap, metadata: SwiftMetadataDocument) {
        self.map = map
        self.metadata = metadata
        types = Dictionary(metadata.types.enumerated().map { ($1.address, $0) }, uniquingKeysWith: { a, _ in a })
        protocols = Dictionary(metadata.protocols.enumerated().map { ($1.address, $0) },
                               uniquingKeysWith: { a, _ in a })
        conformances = Dictionary(metadata.conformances.enumerated().map { ($1.address, $0) },
                                  uniquingKeysWith: { a, _ in a })
    }

    static func hex(_ address: UInt64) -> String { "0x" + String(address, radix: 16) }

    /// A name as it can be shown (`SwiftDeclaration.visible`). One longer than `limit` scalars is cut and
    /// marked with an ellipsis.
    static func visible(_ text: String, limit: Int = nameLimit) -> String {
        guard text.utf8.count > limit else { return SwiftDeclaration.visible(text) }
        let scalars = text.unicodeScalars
        guard let end = scalars.index(scalars.startIndex, offsetBy: limit, limitedBy: scalars.endIndex),
              end < scalars.endIndex else { return SwiftDeclaration.visible(text) }
        return SwiftDeclaration.visible(String(scalars[..<end])) + "\u{2026}"
    }

    // MARK: Owners

    private func typeOwner(at address: UInt64, name: String, limit: Int) -> Owner {
        let type = types[address].map { metadata.types[$0] }
        return Owner(name: Self.visible(name, limit: limit), kind: type?.kind,
                     privateDescriptor: type?.private == true ? address : nil)
    }

    private func protocolOwner(at address: UInt64, name: String, limit: Int) -> Owner {
        let isPrivate = protocols[address].map { metadata.protocols[$0].private } ?? false
        return Owner(name: Self.visible(name, limit: limit), kind: "protocol",
                     privateDescriptor: isPrivate ? address : nil)
    }

    /// The type or protocol that a reference record of the image leads to.
    private func referenced(_ reference: SwiftMetadataReference?, name: String?, limit: Int,
                            unread: String) -> Owner {
        var owner = Owner(kind: reference?.kind, unread: unread)
        owner.name = (name ?? reference?.name ?? reference?.symbol).map { Self.visible($0, limit: limit) }
        if let address = reference?.address {
            if let index = types[address], metadata.types[index].private { owner.privateDescriptor = address }
            if let index = protocols[address], metadata.protocols[index].private {
                owner.privateDescriptor = address
            }
        }
        return owner
    }

    /// The type and the protocol of a conformance.
    private func parties(_ item: SwiftFunctionMap.Conformance, limit: Int) -> (type: Owner, protocolOwner: Owner) {
        let record = conformances[item.address].map { metadata.conformances[$0] }
        var protocolOwner = referenced(record?.protocol, name: item.protocol, limit: limit,
                                       unread: "a protocol whose name was not read")
        protocolOwner.kind = "protocol"
        return (referenced(record?.type, name: item.type, limit: limit, unread: "a type whose name was not read"),
                protocolOwner)
    }

    // MARK: Words

    private static func methodWords(_ kind: String?) -> (title: String, article: String) {
        switch kind {
        case "init": ("Initializer", "an initializer")
        case "getter": ("Getter", "a getter")
        case "setter": ("Setter", "a setter")
        case "modifyCoroutine": ("Modify coroutine", "a modify coroutine")
        case "readCoroutine": ("Read coroutine", "a read coroutine")
        default: ("Method", "a method")
        }
    }

    /// What a method or requirement is, and that an entry of it names no more than its first part.
    private static func traits(kind: String?, instance: Bool, async: Bool, calleeAllocated: Bool,
                               function: SwiftFunctionMap.Function) -> [Fact] {
        var facts: [Fact] = []
        if let kind, kind != "init" {
            facts.append(Fact(label: "Instance or static", value: instance ? "Instance" : "Static"))
        }
        let isAsync = async || function.asyncRecord != nil
        let isCoroutine = calleeAllocated || kind == "modifyCoroutine" || kind == "readCoroutine"
        if isAsync { facts.append(Fact(label: "Async", value: "Yes")) }
        if isCoroutine { facts.append(Fact(label: "Coroutine", value: "Yes")) }
        if isAsync || isCoroutine {
            facts.append(Fact(label: "Part named", value: "The first part only"))
        }
        return facts
    }

    private static func tableFacts(_ table: String, position: Int?, address: UInt64?) -> [Fact] {
        var facts = [Fact(label: "Table", value: table)]
        if let position { facts.append(Fact(label: "Position", value: String(position))) }
        if let address { facts.append(Fact(label: "Table entry address", value: hex(address))) }
        return facts
    }

    private static func privateFacts(_ owner: Owner, label: String = "Private descriptor") -> [Fact] {
        owner.privateDescriptor.map { [Fact(label: label, value: hex($0))] } ?? []
    }

    private static func make(_ entry: SwiftFunctionRoles.Entry, _ owner: Owner?, _ summary: String,
                             detailed: Bool, _ facts: () -> [Fact]) -> Role {
        Role(id: Int(entry.ordinal), kind: entry.kind, owner: owner.map { $0.name ?? $0.unread },
             ownerKind: owner?.kind, isPrivateOwner: owner?.privateDescriptor != nil, summary: summary,
             facts: detailed ? facts() : [])
    }

    /// Without `detailed` a role has no facts, which is all that a search text needs.
    func role(_ entry: SwiftFunctionRoles.Entry, limit: Int = nameLimit, detailed: Bool = true) -> Role {
        let outer = Int(entry.outer), inner = Int(entry.inner)
        switch entry.kind {
        case .accessor, .completion:
            let type = map.types[outer]
            let owner = typeOwner(at: type.address, name: type.name, limit: limit)
            let accessor = entry.kind == .accessor
            let summary = (accessor ? "Metadata accessor of " : "Metadata completion function of ") + owner.phrase
            return Self.make(entry, owner, summary, detailed: detailed) {
                // The accessor's field is the fourth word of the descriptor; where the other one stands the
                // map does not say.
                Self.tableFacts("Type descriptor", position: nil, address: accessor ? type.address + 12 : nil)
                    + Self.privateFacts(owner)
            }

        case .method:
            let type = map.types[outer], method = type.methods[inner]
            let owner = typeOwner(at: type.address, name: type.name, limit: limit)
            let title = Self.methodWords(method.kind).title
            let summary = method.kind == "method" || method.kind == nil
                ? "Method \(method.index + 1) of \(owner.phrase)"
                : "\(title), method \(method.index + 1) of \(owner.phrase)"
            return Self.make(entry, owner, summary, detailed: detailed) {
                Self.tableFacts("Method table", position: method.index + 1, address: method.address)
                    + Self.traits(kind: method.kind, instance: method.instance, async: method.async,
                                  calleeAllocated: method.calleeAllocated, function: method.function)
                    + Self.privateFacts(owner)
            }

        case .override:
            let type = map.types[outer], override = type.overrides[inner]
            let owner = typeOwner(at: type.address, name: type.name, limit: limit)
            let overridden = referenced(override.class, name: override.class.name, limit: limit,
                                        unread: "a class whose name was not read")
            let summary = "Override of \(Self.methodWords(override.kind).article) of \(overridden.phrase)"
                + " in \(owner.phrase)"
            return Self.make(entry, owner, summary, detailed: detailed) {
                var facts = Self.tableFacts("Override table", position: override.index + 1,
                                            address: override.address)
                facts.append(Fact(label: "Overridden class", value: overridden.phrase))
                if let position = override.method?.index {
                    facts.append(Fact(label: "Overridden method position", value: String(position + 1)))
                }
                if let symbol = override.method?.symbol {
                    facts.append(Fact(label: "Imported name", value: Self.visible(symbol, limit: limit)))
                }
                facts += Self.traits(kind: override.kind, instance: override.instance, async: override.async,
                                     calleeAllocated: override.calleeAllocated, function: override.function)
                return facts + Self.privateFacts(owner)
            }

        case .default:
            let item = map.protocols[outer], found = item.defaults[inner]
            let owner = protocolOwner(at: item.address, name: item.name, limit: limit)
            let number = found.index + 1
            let summary = "Protocol default for requirement \(number) of \(owner.phrase)"
            return Self.make(entry, owner, summary, detailed: detailed) {
                var facts = Self.tableFacts("Protocol requirements", position: nil, address: found.address)
                facts.append(Fact(label: "Requirement", value: String(number)))
                if let kind = found.kind {
                    facts.append(Fact(label: "Requirement kind", value: Self.methodWords(kind).title))
                }
                facts += Self.traits(kind: found.kind, instance: found.instance, async: found.async,
                                     calleeAllocated: found.calleeAllocated, function: found.function)
                return facts + Self.privateFacts(owner)
            }

        case .witness:
            let item = map.conformances[outer], found = item.witnesses[inner]
            let (owner, required) = parties(item, limit: limit)
            let number = found.index + 1
            let summary = "Witness table entry for requirement \(number) of \(required.phrase)"
                + " in \(owner.phrase)"
            return Self.make(entry, owner, summary, detailed: detailed) {
                var facts = Self.tableFacts("Witness table", position: nil, address: found.address)
                facts.append(Fact(label: "Requirement", value: "\(number) of \(required.phrase)"))
                if let kind = found.kind {
                    facts.append(Fact(label: "Requirement kind", value: Self.methodWords(kind).title))
                }
                facts += Self.traits(kind: found.kind, instance: found.instance, async: found.async,
                                     calleeAllocated: found.calleeAllocated, function: found.function)
                facts += Self.privateFacts(owner)
                facts += Self.privateFacts(required, label: "Private protocol descriptor")
                return facts
            }

        case .resilientWitness:
            let item = map.conformances[outer], found = item.resilientWitnesses[inner]
            let (owner, required) = parties(item, limit: limit)
            let number = found.requirement?.index.map { $0 + 1 }
            let which = number.map { "requirement \($0)" } ?? "a requirement"
            let summary = "Resilient witness for \(which) of \(required.phrase) in \(owner.phrase)"
            return Self.make(entry, owner, summary, detailed: detailed) {
                var facts = Self.tableFacts("Resilient witnesses", position: found.index + 1,
                                            address: found.address)
                facts.append(Fact(label: "Requirement", value: number.map { "\($0) of \(required.phrase)" }
                                  ?? "A requirement of \(required.phrase)"))
                if let kind = found.kind {
                    facts.append(Fact(label: "Requirement kind", value: Self.methodWords(kind).title))
                }
                if let symbol = found.requirement?.symbol {
                    facts.append(Fact(label: "Imported name", value: Self.visible(symbol, limit: limit)))
                }
                facts += Self.traits(kind: found.kind, instance: found.instance, async: found.async,
                                     calleeAllocated: found.calleeAllocated, function: found.function)
                facts += Self.privateFacts(owner)
                facts += Self.privateFacts(required, label: "Private protocol descriptor")
                return facts
            }

        case .asyncEntry:
            return part(entry, map.asyncEntries[inner], "Entry", "Async entry list", detailed)
        case .asyncReturn:
            return part(entry, map.asyncReturns[inner], "Return", "Async return list", detailed)
        case .asyncContinuation:
            return part(entry, map.asyncContinuations[inner], "Continuation", "Async continuation list", detailed)
        }
    }

    private func part(_ entry: SwiftFunctionRoles.Entry, _ part: SwiftFunctionMap.Part, _ word: String,
                      _ table: String, _ detailed: Bool) -> Role {
        Self.make(entry, nil, "\(word) part of an async function", detailed: detailed) {
            Self.tableFacts(table, position: part.index + 1, address: part.address)
        }
    }

    private func importedName(_ entry: SwiftFunctionRoles.Entry) -> String? {
        let outer = Int(entry.outer), inner = Int(entry.inner)
        let symbol: String? = switch entry.kind {
        case .override: map.types[outer].overrides[inner].method?.symbol
        case .resilientWitness: map.conformances[outer].resilientWitnesses[inner].requirement?.symbol
        default: nil
        }
        return symbol.map { Self.visible($0, limit: Self.searchNameLimit) }
    }

    /// What makes an entry worth a line of a search text after the first few.
    private struct SearchKey: Hashable {
        let kind: SwiftFunctionRole.Kind
        let outer: Int32
        let imported: String?
        var overriddenAddress: UInt64?
        var overriddenName: String?
    }

    private func searchKey(_ entry: SwiftFunctionRoles.Entry, imported: String?) -> SearchKey {
        var key = SearchKey(kind: entry.kind, outer: entry.outer, imported: imported)
        if entry.kind == .override {
            let overridden = map.types[Int(entry.outer)].overrides[Int(entry.inner)].class
            key.overriddenAddress = overridden.address
            key.overriddenName = (overridden.name ?? overridden.symbol).map { Self.visible($0, limit: Self.searchNameLimit) }
        }
        return key
    }

    /// The summaries and imported names of some entries, a line for each different one, up to `limit` bytes.
    /// After the first few, an entry is taken only if its kind, its owner, its imported name or the class it
    /// overrides is new: the others would say little more than a position, and a great many entries must stay
    /// cheap.
    func searchText(_ entries: ArraySlice<SwiftFunctionRoles.Entry>, limit: Int) -> String {
        var text = ""
        var size = 0
        var seen: Set<String> = []
        var keys: Set<SearchKey> = []
        for (position, entry) in entries.prefix(512).enumerated() {
            let imported = importedName(entry)
            guard keys.insert(searchKey(entry, imported: imported)).inserted || position < 8 else { continue }
            var line = role(entry, limit: Self.searchNameLimit, detailed: false).summary
            if let imported { line += " " + imported }
            guard seen.insert(line).inserted else { continue }
            if size > 0 { text += "\n"; size += 1 }
            let bytes = line.utf8.count
            if size + bytes > limit {
                // Cut between scalars.
                for scalar in line.unicodeScalars {
                    size += UTF8.width(scalar)
                    if size > limit { break }
                    text.unicodeScalars.append(scalar)
                }
                break
            }
            text += line
            size += bytes
        }
        return text
    }
}
