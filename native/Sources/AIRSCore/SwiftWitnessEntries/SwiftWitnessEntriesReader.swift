/// Reads the protocol witness entries of one thin image. The optional declarations are data
/// supplied by the caller, subject to a slice identity check and agreement with the image.
public struct SwiftWitnessEntriesReader: Sendable {
    public init() {}

    public func read(_ bytes: [UInt8], declarations: [UInt8]? = nil) throws -> SwiftWitnessEntries {
        let parts = try SwiftFunctionMapReader().readResolving(bytes)
        var building = SSBuilding(resolver: parts.resolver, metadata: parts.metadata, functions: parts.functions)
        let limits = SwiftDispatchSlotsReader()
        building.nameTextLimit = limits.nameTextLimit
        building.wordLimit = limits.wordLimit
        building.wordTextLimit = limits.wordTextLimit
        let dispatch = try building.document()
        let supplied = try SWDeclarations.parse(declarations, digest: dispatch.image.sha256)
        let reader = SWInventory(exports: SWExports.read(building.image), supplied: supplied)
        return try reader.document(metadata: parts.metadata, dispatch: dispatch)
    }
}

struct SWInventory {
    typealias Entry = SwiftWitnessEntries.Entry
    let exports: [UInt64: String]
    let supplied: [SWRequirementKey: SWIndexed]

    private struct TableKey: Hashable {
        let kind: String
        let address: UInt64
    }

    private func isWitness(_ kind: String) -> Bool {
        kind == "protocolWitness" || kind == "runtimeWitness"
    }

    func document(metadata: SwiftMetadataDocument, dispatch: SwiftDispatchSlots) throws -> SwiftWitnessEntries {
        var records: [UInt64: SwiftMetadataConformance] = [:]
        for record in metadata.conformances { records[record.address] = record }
        let ambiguous = SwiftMetadataRefusal(code: "ambiguousWitnessTable")
        var groups: [UInt64: [SwiftDispatchSlots.Table]] = [:]
        var owners: [TableKey: UInt64] = [:]
        var patterns: [Entry] = []
        for table in dispatch.tables where isWitness(table.kind) {
            guard let who = table.conformance else { throw ambiguous }
            groups[who, default: []].append(table)
            if table.state == "proven" {
                let key = TableKey(kind: table.kind, address: table.address)
                guard owners.updateValue(who, forKey: key) == nil else { throw ambiguous }
            }
            for word in table.words {
                patterns.append(.init(conformance: who, table: table.address, tableKind: table.kind,
                                      from: word.address, witnessWord: word.address, content: word.content,
                                      wordIndex: word.index, function: word.function, symbol: word.symbol,
                                      target: word.target, value: word.value, empty: word.empty, reason: "untypedPattern"))
            }
        }
        let conformances = metadata.conformances.map { record in
            let tables = groups[record.address] ?? []
            return SwiftWitnessEntries.Conformance(address: record.address, type: record.type,
                                                   protocolReference: record.protocol, tables: tables,
                                                   reason: tables.isEmpty ? record.declined.first ?? "noTable" : nil)
        }
        var entries: [Entry] = []
        for slot in dispatch.slots where isWitness(slot.tableKind) && slot.role != "conformanceDescriptor" {
            if entries.count.isMultiple(of: 1024) { try Task.checkCancellation() }
            let key = TableKey(kind: slot.tableKind, address: slot.table)
            guard let who = owners[key], let owner = records[who] else { throw ambiguous }
            entries.append(entry(slot, owner: owner))
        }
        entries += patterns
        var counts = SwiftWitnessEntries.Counts(conformances: conformances.count, entries: entries.count)
        for row in entries {
            if let reason = row.reason { counts.unknown[reason, default: 0] += 1 }
            else { counts.complete += 1 }
            if row.incoming != nil { counts.incoming += 1 }
        }
        let result = SwiftWitnessEntries(image: dispatch.image, sections: dispatch.sections,
                                         conformances: conformances, entries: entries, counts: counts)
        var items = 0, strings = 0
        result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        return result
    }

    func entry(_ slot: SwiftDispatchSlots.Slot, owner: SwiftMetadataConformance) -> Entry {
        // D checks both words of a resilient pair, and reports the address of the first.
        let witness = slot.tableKind == "runtimeWitness" ? slot.from + 4 : slot.from
        var row = Entry(conformance: owner.address, table: slot.table, tableKind: slot.tableKind,
                        from: slot.from, witnessWord: witness, content: slot.content,
                        declaration: slot.declaration, declarationSymbol: slot.declarationSymbol,
                        index: slot.index, kind: slot.role, function: slot.function,
                        asyncRecord: slot.asyncRecord, contextSize: slot.contextSize, symbol: slot.symbol,
                        target: slot.target, value: slot.value, empty: slot.empty, witnessTable: slot.witnessTable,
                        typeName: slot.typeName, accessor: slot.accessor)
        let reason = resolve(&row, slot: slot, proto: owner.protocol)
        row.reason = reason
        return row
    }

    /// §6. Retain independent evidence even if a later field cannot be established.
    private func resolve(_ row: inout Entry, slot: SwiftDispatchSlots.Slot, proto: SwiftMetadataReference) -> String? {
        if let reason = slot.reason, reason != "importedProtocol" { return reason }
        func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }
        guard let owner = proto.address.map(hex) ?? proto.symbol else { return "protocol" }
        guard let requirement = slot.declaration.map(hex) ?? slot.declarationSymbol else { return "requirement" }
        let local = proto.address != nil
        if local != (slot.declaration != nil) || (slot.declaring != nil && slot.declaring != proto.address) {
            return "declarationMismatch"
        }
        let ownerSymbol = local ? proto.address.flatMap { exports[$0] } : owner
        let memberSymbol = local ? slot.declaration.flatMap { exports[$0] } : requirement
        let known = [SWExports.protocolName(ownerSymbol), SWExports.protocolName(memberSymbol, member: true),
                     proto.name].compactMap { $0 }
        if let first = known.first, known.dropFirst().contains(where: { !$0.utf8.elementsEqual(first.utf8) }) {
            return "declarationMismatch"
        }
        let image = SWExports.declaration(owner: ownerSymbol, requirement: memberSymbol)
        let given: SWIndexed?
        if SWDeclarations.identifier(owner), SWDeclarations.identifier(requirement) {
            given = supplied[SWRequirementKey(owner: owner, requirement: requirement)]
        } else {
            given = nil
        }
        if let given {
            if let image, image != given.declaration { return "declarationMismatch" }
            if let index = slot.index, index != given.index { return "declarationMismatch" }
        }
        let shape = given?.declaration ?? image
        guard let kind = shape?.kind ?? slot.role else { return "requirementKind" }
        if let role = slot.role, kind != role { return "declarationMismatch" }
        if let signature = shape?.signature {
            if local && (slot.instance != (signature.receiver == "instance") || slot.async != signature.asynchronous) {
                return "declarationMismatch"
            }
            if slot.function != nil && (slot.asyncRecord != nil) != signature.asynchronous {
                return "declarationMismatch"
            }
            row.signature = signature
            if slot.function != nil {
                row.incoming = signature.placement(kind: kind, calleeAllocated: slot.calleeAllocated)
            }
        }
        row.kind = kind
        if let given {
            row.basis = "supplied"
            row.index = given.index
        } else if image != nil {
            row.basis = local ? "export" : "import"
        }
        guard row.index != nil else { return "requirementIndex" }
        switch kind {
        case "baseProtocol": return row.witnessTable == nil ? "dataTarget" : nil
        case "associatedType": return row.typeName == nil ? "dataTarget" : nil
        case "associatedConformance": return row.accessor == nil ? "dataTarget" : nil
        default:
            guard row.function != nil else { return "functionAddress" }
            guard row.signature != nil else { return "declarationMissing" }
            return row.incoming == nil ? "unsupportedConvention" : nil
        }
    }
}
