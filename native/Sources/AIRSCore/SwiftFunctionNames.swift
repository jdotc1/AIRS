import Foundation

/// The words for what the function tables say about a function, by its address.
public struct SwiftFunctionNames: Sendable {
    /// One entry of a table that holds the function.
    public struct Place: Equatable, Sendable {
        /// The type or protocol of the entry, as it is shown; none for a part of an async function.
        public let owner: String?
        /// Tells two owners of one name apart.
        public let ownerID: String?
        /// The owner's full name, when it is a type or protocol that this image describes.
        public let typeName: String?
        /// The whole sentence of the role, as in "Method 3 of Shop.Cart".
        public let summary: String
        /// What the entry is inside its owner, as in "method 3".
        public let short: String
        /// The table, as in "method table", and the position that starts at 1, when the table states one.
        public let table: String
        public let position: Int?
        public let imported: String?
        /// The place of the entry among all entries of the document.
        public let order: Int
    }

    private let words: SwiftFunctionRoleWords
    private let map: SwiftFunctionMap
    private let metadata: SwiftMetadataDocument
    private let entries: [UInt64: [SwiftFunctionRoles.Entry]]
    private let typeAddresses: Set<UInt64>
    private let conformanceTypes: [UInt64: UInt64]

    public init(_ map: SwiftFunctionMap, _ metadata: SwiftMetadataDocument) {
        self.map = map
        self.metadata = metadata
        words = SwiftFunctionRoleWords(map: map, metadata: metadata)
        typeAddresses = Set(map.types.map(\.address))
        var owners: [UInt64: UInt64] = [:]
        for item in metadata.conformances { owners[item.address] = item.type.address }
        conformanceTypes = owners

        // One pass over the map, in the order of the document.
        var found: [UInt64: [SwiftFunctionRoles.Entry]] = [:]
        var ordinal: Int32 = 0
        func take(_ function: SwiftFunctionMap.Function, _ kind: SwiftFunctionRole.Kind, _ outer: Int, _ inner: Int) {
            defer { ordinal += 1 }
            guard let address = function.function else { return }
            found[address, default: []].append(.init(ordinal: ordinal, kind: kind, outer: Int32(outer),
                                                     inner: Int32(inner)))
        }
        for (outer, type) in map.types.enumerated() {
            if let accessor = type.accessor { take(accessor, .accessor, outer, 0) }
            if let completion = type.completion { take(completion, .completion, outer, 0) }
            for (inner, method) in type.methods.enumerated() { take(method.function, .method, outer, inner) }
            for (inner, override) in type.overrides.enumerated() { take(override.function, .override, outer, inner) }
        }
        for (outer, item) in map.protocols.enumerated() {
            for (inner, entry) in item.defaults.enumerated() { take(entry.function, .default, outer, inner) }
        }
        for (outer, item) in map.conformances.enumerated() {
            for (inner, entry) in item.witnesses.enumerated() { take(entry.function, .witness, outer, inner) }
            for (inner, entry) in item.resilientWitnesses.enumerated() {
                take(entry.function, .resilientWitness, outer, inner)
            }
        }
        for (inner, part) in map.asyncEntries.enumerated() { take(part.function, .asyncEntry, 0, inner) }
        for (inner, part) in map.asyncReturns.enumerated() { take(part.function, .asyncReturn, 0, inner) }
        for (inner, part) in map.asyncContinuations.enumerated() {
            take(part.function, .asyncContinuation, 0, inner)
        }
        entries = found
    }

    /// The modules of the types that the image describes.
    public var typeModules: [String] { metadata.types.compactMap(\.module) }

    /// Every function that an entry of a table holds, ascending.
    public var addresses: [UInt64] { entries.keys.sorted() }

    public subscript(address: UInt64) -> String? {
        entries[address]?.first.map { words.role($0, detailed: false).summary }
    }

    /// The entries that hold the function at `address`, in the order of the document.
    public func places(_ address: UInt64) -> [Place] {
        (entries[address] ?? []).map(place)
    }

    private func place(_ entry: SwiftFunctionRoles.Entry) -> Place {
        let role = words.role(entry)
        let outer = Int(entry.outer), inner = Int(entry.inner)
        var typeName: String?
        var ownerAddress: UInt64?
        var position: Int?
        var imported: String?
        let short: String
        let table: String
        func visible(_ text: String) -> String { SwiftFunctionRoleWords.visible(text) }
        func numbered(_ method: String?, _ index: Int) -> String {
            let word = switch method {
            case "init": "initializer, method \(index + 1)"
            case "getter": "getter, method \(index + 1)"
            case "setter": "setter, method \(index + 1)"
            case "modifyCoroutine": "modify coroutine, method \(index + 1)"
            case "readCoroutine": "read coroutine, method \(index + 1)"
            default: "method \(index + 1)"
            }
            return word
        }
        func conformance(_ item: SwiftFunctionMap.Conformance) {
            if let address = conformanceTypes[item.address], typeAddresses.contains(address) {
                typeName = item.type
                ownerAddress = address
            }
        }
        switch entry.kind {
        case .accessor, .completion:
            let type = map.types[outer]
            typeName = type.name; ownerAddress = type.address
            short = entry.kind == .accessor ? "accessor" : "metadata completion"
            table = "type descriptor"
        case .method:
            let type = map.types[outer], method = type.methods[inner]
            typeName = type.name; ownerAddress = type.address
            short = numbered(method.kind, method.index)
            table = "method table"; position = method.index + 1
        case .override:
            let type = map.types[outer], override = type.overrides[inner]
            typeName = type.name; ownerAddress = type.address
            let name = override.class.name ?? override.class.symbol
            short = "override of " + (name.map(visible) ?? "a class whose name was not read")
            table = "override table"; position = override.index + 1
            imported = override.method?.symbol.map(visible)
        case .default:
            let item = map.protocols[outer], found = item.defaults[inner]
            typeName = item.name; ownerAddress = item.address
            short = "default for requirement \(found.index + 1)"
            table = "protocol requirements"; position = found.index + 1
        case .witness:
            let item = map.conformances[outer], found = item.witnesses[inner]
            conformance(item)
            short = "witness for requirement \(found.index + 1) of " + visible(item.protocol ?? "a protocol")
            table = "witness table"; position = found.index + 1
        case .resilientWitness:
            let item = map.conformances[outer], found = item.resilientWitnesses[inner]
            conformance(item)
            let which = found.requirement?.index.map { "requirement \($0 + 1)" } ?? "a requirement"
            short = "resilient witness for \(which) of " + visible(item.protocol ?? "a protocol")
            table = "resilient witnesses"; position = found.index + 1
            imported = found.requirement?.symbol.map(visible)
        case .asyncEntry:
            short = "entry part of an async function"; table = "async entry list"
            position = map.asyncEntries[inner].index + 1
        case .asyncReturn:
            short = "return part of an async function"; table = "async return list"
            position = map.asyncReturns[inner].index + 1
        case .asyncContinuation:
            short = "continuation part of an async function"; table = "async continuation list"
            position = map.asyncContinuations[inner].index + 1
        }
        let ownerID = role.owner.map { owner in
            ownerAddress.map { "\(owner)@\($0)" } ?? owner
        }
        return Place(owner: role.owner, ownerID: ownerID, typeName: typeName, summary: role.summary, short: short,
                     table: table, position: position, imported: imported, order: Int(entry.ordinal))
    }
}
