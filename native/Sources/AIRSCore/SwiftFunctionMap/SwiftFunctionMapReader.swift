import Foundation

/// Reads the tables of a Swift image that lead to its functions. It runs the metadata reader first and
/// walks on from the records that one found.
public struct SwiftFunctionMapReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8]) throws -> SwiftFunctionMap {
        try readWithMetadata(image).functions
    }

    /// Both documents from one pass over the image.
    public func readWithMetadata(_ image: [UInt8]) throws
        -> (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap) {
        var reading = SMReading(try SMImage(image))
        let metadata = try reading.document()
        var mapping = SMMapping(resolver: reading.resolver, metadata: metadata)
        return (metadata, try mapping.document())
    }

    /// Both documents and the resolver that read them, for a reader that goes on from there. They are read
    /// with version 2 of the pointers, which for an image with chained fixups says what version 1 does.
    func readResolving(_ image: [UInt8]) throws
        -> (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap, resolver: SMResolver) {
        var reading = SMReading(try SMImage(image), pointerVersion: 2)
        let metadata = try reading.document()
        var mapping = SMMapping(resolver: reading.resolver, metadata: metadata)
        let functions = try mapping.document()
        return (metadata, functions, mapping.resolver)
    }
}

/// Where the method table of a class stands, once it has been read.
private struct SMMethodTable {
    let type: Int
    let first: UInt64
    let count: Int
}

/// The override table of a class, read after every method table.
private struct SMOverrideTable {
    let type: Int
    let first: UInt64
    let count: Int
}

/// What a requirement of M says about an entry.
private struct SMRequirementKeys {
    var kind: String?
    var instance = false
    var async = false
    var calleeAllocated = false
    var declaration = SMDeclaration.plain

    init(_ requirement: SwiftMetadataProtocolRequirement) {
        kind = requirement.kind
        if let reason = requirement.declined {
            declaration = .declined(reason)
            return
        }
        instance = requirement.instance
        async = requirement.async
        calleeAllocated = requirement.calleeAllocated
        declaration = calleeAllocated ? .calleeAllocated : async ? .async : .plain
    }
}

/// A protocol whose requirements M could place.
private struct SMRequirements {
    let index: Int
    let first: UInt64
}

private struct SMMapping {
    var resolver: SMResolver
    let metadata: SwiftMetadataDocument
    var targets = SMTargets()
    var result: SwiftFunctionMap
    /// Items and the unbounded strings so far, so that an image can be refused before it is read through.
    private var items = 0
    private var strings = 0
    /// Counted slots of witness tables and resilient rows that are not listed.
    private var unlisted = 0
    private var methodTables: [UInt64: SMMethodTable] = [:]
    private var overrideTables: [SMOverrideTable] = []
    private var protocols: [UInt64: SMRequirements] = [:]

    var image: SMImage { resolver.image }

    init(resolver: SMResolver, metadata: SwiftMetadataDocument) {
        self.resolver = resolver
        self.metadata = metadata
        result = SwiftFunctionMap(image: metadata.image)
    }

    mutating func document() throws -> SwiftFunctionMap {
        let shared = ["__swift5_types", "__swift5_types2", "__swift5_protos", "__swift5_proto"]
        result.sections = metadata.sections.filter { shared.contains($0.name) }.map(\.listedKeys)
        for section in result.sections { try count(section.records) }
        for type in metadata.types {
            try Task.checkCancellation()
            try add(type)
        }
        for table in overrideTables { try overrides(table) }
        for item in metadata.protocols {
            try Task.checkCancellation()
            try add(item)
        }
        for item in metadata.conformances {
            try Task.checkCancellation()
            try add(item)
        }
        result.asyncEntries = try asyncParts("__swift_as_entry")
        result.asyncReturns = try asyncParts("__swift_as_ret")
        result.asyncContinuations = try asyncParts("__swift_as_cont")
        result.entries = result.countedEntries
        result.declinedParts = result.countedParts

        var total = unlisted, bytes = 0
        for section in result.sections { total += section.records }
        result.json.measure(items: &total, strings: &bytes)
        try SMBudget.require(total <= SMBudget.items && bytes <= SMBudget.strings)
        return result
    }

    private mutating func count(_ amount: Int) throws {
        items += amount
        try SMBudget.require(items <= SMBudget.items)
    }

    private mutating func written(_ text: String?) throws {
        strings += text?.utf8.count ?? 0
        try SMBudget.require(strings <= SMBudget.strings)
    }

    // MARK: Types

    /// The accessor, the completion function and the method table; overrides wait for every method table.
    private mutating func add(_ type: SwiftMetadataType) throws {
        var entry = SwiftFunctionMap.NominalType(address: type.address, kind: type.kind, name: type.name)
        let address = type.address
        let accessor = try targets.word(address + 12, .plain, image)
        if !accessor.isEmpty { entry.accessor = accessor }

        if type.declined.contains(where: { $0.hasPrefix("generic:") || $0 == "trailing:unrecognizedFlags" }) {
            entry.declined = ["tables:notLocated"]
        } else {
            try tables(&entry, type)
        }
        entry.declined = SMReading.sorted(entry.declined)
        result.types.append(entry)
    }

    /// The first address after the fixed part and the generic context of a type, from a multiple of 4.
    private mutating func afterContext(_ type: SwiftMetadataType) throws -> UInt64 {
        let fixed = type.kind == "class" ? 44 : 28
        guard type.flags & 0x80 != 0 else { return smAlign(smStep(type.address, fixed)) }
        // M has read this context; a generic type has two pointers in front of it.
        return try resolver.genericLayout(smStep(type.address, fixed + 8)).end
    }

    private mutating func tables(_ entry: inout SwiftFunctionMap.NominalType,
                                 _ type: SwiftMetadataType) throws {
        let specific = type.flags >> 16
        let isClass = type.kind == "class"
        var position = try afterContext(type)
        func mapped(_ count: Int) -> Bool { position != .max && image.isMapped(position, count) }

        if isClass && specific & (1 << 13) != 0 {
            guard mapped(4) else { entry.declined = ["resilientSuperclass:unmappedAddress"]; return }
            position = smStep(position, 4)
        }
        let initialization = specific & 3 == 2 ? 4 : specific & 3 == 1 ? 12 : 0
        if initialization > 0 {
            guard mapped(initialization) else { entry.declined = ["completion:unmappedAddress"]; return }
            let completion = try targets.word(position + UInt64(initialization - 4), .plain, image)
            if !completion.isEmpty { entry.completion = completion }
            position = smStep(position, initialization)
        }
        if isClass && specific & (1 << 15) != 0 {
            guard mapped(8) else { entry.declined = ["methods:unmappedAddress"]; return }
            let offset = Int(try image.word(position))
            let amount = Int(try image.word(position + 4))
            guard amount <= image.bytes.count / 8, mapped(8 + amount * 8) else {
                entry.declined = ["methods:unmappedAddress"]; return
            }
            try count(amount)
            entry.methodTableOffset = offset
            let first = smStep(position, 8)
            for index in 0..<amount {
                if index & 63 == 0 { try Task.checkCancellation() }
                let at = first + UInt64(index * 8)
                var method = SwiftFunctionMap.Method(index: index, address: at)
                let declaration = describe(&method, flags: try image.word(at))
                method.function = try targets.word(at + 4, declaration, image)
                entry.methods.append(method)
            }
            methodTables[type.address] = .init(type: result.types.count, first: first, count: amount)
            position = smStep(position, 8 + amount * 8)
        }
        if isClass && specific & (1 << 14) != 0 {
            guard mapped(4) else { entry.declined = ["overrides:unmappedAddress"]; return }
            let amount = Int(try image.word(position))
            guard amount <= image.bytes.count / 12, mapped(4 + amount * 12) else {
                entry.declined = ["overrides:unmappedAddress"]; return
            }
            try count(amount)
            overrideTables.append(.init(type: result.types.count, first: smStep(position, 4), count: amount))
        }
    }

    /// The keys that the flags of a method give, and what they say its word leads to.
    private func describe(_ method: inout SwiftFunctionMap.Method, flags: UInt32) -> SMDeclaration {
        let kinds = ["method", "init", "getter", "setter", "modifyCoroutine", "readCoroutine"]
        let kind = Int(flags & 0xf)
        guard kind < kinds.count else { return .declined("methodKind:\(kind)") }
        method.kind = kinds[kind]
        let unrecognized = flags & 0xffa0
        if unrecognized != 0 {
            method.unrecognizedFlags = unrecognized
            return .declined("unrecognizedFlags")
        }
        method.instance = flags & 0x10 != 0
        guard flags & 0x40 != 0 else { return .plain }
        if kind >= 4 {
            method.calleeAllocated = true
            return .calleeAllocated
        }
        method.async = true
        return .async
    }

    private mutating func overrides(_ table: SMOverrideTable) throws {
        var found: [SwiftFunctionMap.Override] = []
        for index in 0..<table.count {
            if index & 63 == 0 { try Task.checkCancellation() }
            let at = table.first + UInt64(index * 12)
            var entry = SwiftFunctionMap.Override(index: index, address: at)
            entry.class = try classReference(at)
            try written(entry.class.symbol)
            try written(entry.class.name)

            var declaration: SMDeclaration
            do {
                let value = Int32(bitPattern: try image.word(at + 4))
                switch try resolver.indirectable(at + 4, value) {
                case .symbol(let symbol):
                    try written(symbol)
                    entry.method = .init(symbol: symbol)
                    declaration = .init(symbol: symbol)
                case .local(let address):
                    if let owner = entry.class.address, let methods = methodTables[owner],
                       address >= methods.first, (address - methods.first) % 8 == 0,
                       (address - methods.first) / 8 < UInt64(methods.count) {
                        let position = Int((address - methods.first) / 8)
                        entry.method = .init(address: address, index: position)
                        var method = SwiftFunctionMap.Method(index: position, address: address)
                        declaration = describe(&method, flags: try image.word(address))
                        entry.kind = method.kind
                        entry.instance = method.instance
                        entry.async = method.async
                        entry.calleeAllocated = method.calleeAllocated
                    } else {
                        entry.method = .init(address: address)
                        declaration = .declined("methodDescriptor")
                    }
                }
            } catch let failure as SMDeclined {
                declaration = .declined(failure.reason)
            }
            entry.function = try targets.word(at + 8, declaration, image)
            try written(entry.function.symbol)
            found.append(entry)
        }
        result.types[table.type].overrides = found
    }

    /// M's reference record in a position that only a class may fill.
    private mutating func classReference(_ field: UInt64) throws -> SwiftMetadataReference {
        let value = Int32(bitPattern: try image.word(field))
        var record = try resolver.pointedReference(field, value: value, mask: 1, position: .typeDescriptor)
        if record.declined == nil && record.symbol == nil, record.kind != "class" {
            // `.typeDescriptor` also admits structs and enums.
            record.declined = "contextKind:\(record.kind == "enum" ? 18 : 17)"
            record.name = nil
        }
        return record
    }

    // MARK: Protocols

    private mutating func add(_ item: SwiftMetadataProtocol) throws {
        var entry = SwiftFunctionMap.ProtocolDefaults(address: item.address, name: item.name)
        if item.declined.contains(where: { $0.hasPrefix("requirementSignature:") || $0.hasPrefix("requirements:") }) {
            entry.declined = ["defaults:notLocated"]
        } else {
            // M found the whole list mapped, so these additions stay inside the image.
            let signature = Int(try image.word(item.address + 12))
            let first = smStep(item.address, 24 + signature * 12)
            protocols[item.address] = .init(index: result.protocols.count, first: first)
            let listed = ["method", "init", "getter", "setter", "readCoroutine", "modifyCoroutine"]
            for (index, requirement) in item.requirements.enumerated()
            where requirement.kind.map(listed.contains) ?? true {
                if index & 63 == 0 { try Task.checkCancellation() }
                let at = smStep(first, index * 8)
                guard try image.word(at + 4) != 0 else { continue }
                try count(1)
                let keys = SMRequirementKeys(requirement)
                var found = SwiftFunctionMap.Default(index: index, address: at)
                found.kind = keys.kind
                found.instance = keys.instance
                found.async = keys.async
                found.calleeAllocated = keys.calleeAllocated
                found.function = try targets.word(at + 4, keys.declaration, image)
                entry.defaults.append(found)
            }
        }
        result.protocols.append(entry)
    }

    // MARK: Conformances

    private mutating func add(_ item: SwiftMetadataConformance) throws {
        var entry = SwiftFunctionMap.Conformance(address: item.address, type: item.type.name,
                                                 protocolName: item.protocol.name)
        // The protocol whose requirements the slots and witnesses are counted against.
        let known = item.protocol.address.flatMap { protocols[$0] }
        if let failure = item.declined.first(where: { $0.hasPrefix("witnessTable:") }) {
            entry.declined.append("witnesses:" + failure.dropFirst("witnessTable:".count))
        } else if let table = item.witnessTable {
            if let reason = try witnessTable(&entry, item, table: table, known: known) {
                entry.declined.append("witnesses:" + reason)
            }
        }
        if item.flags & (1 << 16) != 0, let reason = try resilient(&entry, item, known: known) {
            entry.declined.append("resilientWitnesses:" + reason)
        }
        entry.declined = SMReading.sorted(entry.declined)
        result.conformances.append(entry)
    }

    private mutating func witnessTable(_ entry: inout SwiftFunctionMap.Conformance, _ item: SwiftMetadataConformance,
                                       table: UInt64, known: SMRequirements?) throws -> String? {
        if SMTargets.isEmptySlot(table, image, resolver.pointers) { return "witnessTableHeader" }
        do {
            guard try resolver.resolve(table) == .local(item.address) else { return "witnessTableHeader" }
        } catch let failure as SMDeclined {
            return failure.reason
        }
        guard item.protocol.symbol == nil else { return "importedProtocol" }
        guard let known else { return "notLocated" }
        let requirements = metadata.protocols[known.index].requirements
        guard image.isMapped(table, (requirements.count + 1) * 8) else { return "unmappedAddress" }
        try count(requirements.count)
        let others = ["baseProtocol", "associatedType", "associatedConformance"]
        for (index, requirement) in requirements.enumerated() {
            if index & 63 == 0 { try Task.checkCancellation() }
            if let kind = requirement.kind, others.contains(kind) {
                unlisted += 1
                continue
            }
            let at = smStep(table, (index + 1) * 8)
            let keys = SMRequirementKeys(requirement)
            var found = SwiftFunctionMap.Witness(index: index, address: at)
            found.kind = keys.kind
            found.instance = keys.instance
            found.async = keys.async
            found.calleeAllocated = keys.calleeAllocated
            found.function = try targets.slot(at, keys.declaration, &resolver)
            try written(found.function.symbol)
            entry.witnesses.append(found)
        }
        return nil
    }

    private mutating func resilient(_ entry: inout SwiftFunctionMap.Conformance, _ item: SwiftMetadataConformance,
                                    known: SMRequirements?) throws -> String? {
        if item.declined.contains(where: { $0.hasPrefix("trailing:") || $0.hasPrefix("conditions:") }) {
            return "notLocated"
        }
        // Parts 1 to 3 of M §10: the retroactive context, the conditions and the pack descriptors.
        var position = smStep(item.address, 16)
        if item.flags & 0x40 != 0 { position = smStep(position, 4) }
        position = smStep(position, Int(item.flags >> 8 & 0xff) * 12)
        position = smStep(position, Int(item.flags >> 24) * 8)
        guard position != .max, image.isMapped(position, 4) else { return "unmappedAddress" }
        let amount = Int(try image.word(position))
        guard amount <= image.bytes.count / 8, image.isMapped(position, 4 + amount * 8) else {
            return "unmappedAddress"
        }
        try count(amount)
        for index in 0..<amount {
            if index & 63 == 0 { try Task.checkCancellation() }
            let at = position + 4 + UInt64(index * 8)
            if let found = try resilientWitness(index, at: at, known: known) {
                entry.resilientWitnesses.append(found)
            } else {
                unlisted += 1
            }
        }
        return nil
    }

    /// Nil for a witness that is not listed: one that stands for no function.
    private mutating func resilientWitness(_ index: Int, at: UInt64,
                                           known: SMRequirements?) throws -> SwiftFunctionMap.ResilientWitness? {
        var entry = SwiftFunctionMap.ResilientWitness(index: index, address: at)
        var declaration: SMDeclaration
        do {
            let value = Int32(bitPattern: try image.word(at))
            switch try resolver.indirectable(at, value) {
            case .symbol(let symbol):
                if symbol.utf8.starts(with: "$s".utf8),
                   ["Tl", "Tn", "Tb"].contains(where: { symbol.utf8.suffix(2).elementsEqual($0.utf8) }) { return nil }
                try written(symbol)
                entry.requirement = .init(symbol: symbol)
                declaration = .init(symbol: symbol)
            case .local(let address):
                if let known, address >= known.first, (address - known.first) % 8 == 0,
                   (address - known.first) / 8 < UInt64(metadata.protocols[known.index].requirements.count) {
                    let position = Int((address - known.first) / 8)
                    let requirement = metadata.protocols[known.index].requirements[position]
                    if let kind = requirement.kind,
                       ["baseProtocol", "associatedType", "associatedConformance"].contains(kind) { return nil }
                    let keys = SMRequirementKeys(requirement)
                    entry.requirement = .init(address: address, index: position)
                    entry.kind = keys.kind
                    entry.instance = keys.instance
                    entry.async = keys.async
                    entry.calleeAllocated = keys.calleeAllocated
                    declaration = keys.declaration
                } else {
                    entry.requirement = .init(address: address)
                    declaration = .declined("requirementDescriptor")
                }
            }
        } catch let failure as SMDeclined {
            declaration = .declined(failure.reason)
        }
        entry.function = try targets.word(at + 4, declaration, image)
        try written(entry.function.symbol)
        return entry
    }

    // MARK: Parts of async functions

    private mutating func asyncParts(_ name: String) throws -> [SwiftFunctionMap.Part] {
        guard let section = image.textSection(name) else { return [] }
        var summary = SwiftMetadataSection(name: name, address: section.address, bytes: section.size)
        var found: [SwiftFunctionMap.Part] = []
        let size = Int(exactly: section.size)
        if section.address % 4 != 0 || size.map({ !image.isMapped(section.address, $0) }) ?? true {
            summary.records = 1
            summary.declined = [section.address % 4 != 0 ? "misalignedAddress" : "unmappedAddress": 1]
            try count(1)
        } else if let size {
            let whole = size / 4
            summary.records = whole + (size % 4 == 0 ? 0 : 1)
            summary.read = whole
            if size % 4 != 0 { summary.declined = ["partialRecord": 1] }
            // Each element is a record of its section and an element of its list.
            try count(summary.records)
            try count(whole)
            for index in 0..<whole {
                if index & 63 == 0 { try Task.checkCancellation() }
                let at = section.address + UInt64(index * 4)
                found.append(.init(index: index, address: at, function: try targets.word(at, .plain, image)))
            }
        }
        result.sections.append(summary)
        return found
    }
}
