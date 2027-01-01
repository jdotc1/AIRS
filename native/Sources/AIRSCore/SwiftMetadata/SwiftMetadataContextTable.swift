import Foundation

/// One row of `contexts` (§6.3).
public struct SwiftMetadataContext: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var kind: String
    public var flags: UInt32
    public var name: String?
    public var parent: UInt64?
    public var parentSymbol: String?
    public var parameters: Int?
    public var parametersReason: String?
    public var scopeParameters: Int?
    public var extends: String?
    public var protocolExtension = false
    public var requirements: Int?
    public var constraints: [String] = []
    public var mangledName: String?
    public var discriminator: String?
    public var discriminatorReason: String?
    public var id: UInt64 { address }

    init(address: UInt64, kind: String, flags: UInt32) {
        self.address = address; self.kind = kind; self.flags = flags
    }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address"); kind = try o.requiredTerm("kind")
        flags = try o.requiredWord("flags"); name = try o.text("name"); parent = try o.address("parent")
        parentSymbol = try o.text("parentSymbol"); parameters = try o.number("parameters")
        parametersReason = try o.term("parametersReason"); scopeParameters = try o.number("scopeParameters")
         extends = try o.text("extends")
        protocolExtension = try o.flag("protocolExtension"); requirements = try o.number("requirements")
        constraints = try o.strings("constraints"); mangledName = try o.text("mangledName")
        discriminator = try o.text("discriminator"); discriminatorReason = try o.term("discriminatorReason")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("kind", .string(kind)); b.number("flags", Int(flags))
        b.text("name", name); b.address("parent", parent); b.text("parentSymbol", parentSymbol)
        b.number("parameters", parameters); b.text("parametersReason", parametersReason); b.number("scopeParameters", scopeParameters)
         b.text("extends", extends)
        b.flag("protocolExtension", protocolExtension); b.number("requirements", requirements)
        b.strings("constraints", constraints); b.text("mangledName", mangledName)
        b.text("discriminator", discriminator); b.text("discriminatorReason", discriminatorReason)
        return b.json
    }
}

/// The additions of §12.4 passed their own bound.
struct SMOverBudget: Error {}

extension SMReading {
    private mutating func spend(_ amount: Int) throws {
        added += amount
        if added > additionLimit { throw SMOverBudget() }
    }

    /// The text of a requirement of an extension, or nil; each address is read and paid for once.
    private mutating func requirementText(_ address: UInt64) throws -> String? {
        if let known = additionTexts[address] { return known }
        try spend(12)
        var text: String?
        do { text = try resolver.requirement(address).text } catch is SMDeclined {}
        try spend(text?.utf8.count ?? 0)
        additionTexts.updateValue(text, forKey: address)
        return text
    }

    /// The address of every context that an entry or a reference record names.
    private var namedContexts: [UInt64] {
        var found = result.types.map(\.address) + result.protocols.map(\.address)
        var references = result.writtenTypeReferences.flatMap(\.references)
        var requirements: [SwiftMetadataRequirement] = []
        for type in result.types { requirements += type.generic?.requirements ?? [] }
        for item in result.protocols { requirements += item.requirementSignature }
        for item in result.conformances {
            requirements += item.conditions
            references += [item.protocol, item.type] + [item.retroactiveContext].compactMap { $0 }
        }
        references += requirements.compactMap(\.protocol)
        let kinds = Set(SMResolver.kindNames.values)
        for reference in references {
            if reference.name != nil, let address = reference.address, let kind = reference.kind, kinds.contains(kind) {
                found.append(address)
            }
        }
        return found
    }

    mutating func contextTable() throws -> [SwiftMetadataContext] {
        /// Each row with the parameter count around what it holds, nil when not known, and whether a generic
        /// anonymous context stands between that count and here.
        var rows: [UInt64: (row: SwiftMetadataContext, total: Int?, scoped: Bool)] = [:]
        for wanted in namedContexts {
            var path: [UInt64] = []
            var seen = Set<UInt64>()
            var next: UInt64? = wanted
            while let address = next, rows[address] == nil, seen.insert(address).inserted {
                path.append(address)
                if case .local(let parent)? = resolver.parts[address]?.parent { next = parent } else { next = nil }
            }
            for address in path.reversed() {
                try Task.checkCancellation()
                guard let part = resolver.parts[address] else { continue }
                try spend(64)
                var total: Int? = 0
                var scoped = false
                var row = SwiftMetadataContext(address: address, kind: SMResolver.kindNames[part.kind] ?? "",
                                               flags: part.flags)
                row.name = part.name
                switch part.parent {
                case .local(let parent)?:
                    row.parent = parent
                    total = rows[parent].flatMap(\.total)
                    scoped = rows[parent]?.scoped ?? false
                case .symbol(let symbol)?:
                    row.parentSymbol = symbol
                    if !symbol.hasSuffix("MXM") { total = nil }
                case nil: break
                }
                let nominal = part.kind >= 16
                if part.kind == 2 {
                    // Its header counts the signature of what it stands for, which is no level of its own.
                    scoped = scoped || part.flags & 0x80 != 0
                } else if part.flags & 0x80 != 0 && (nominal || part.kind == 1) {
                    let header = smStep(address, (SMResolver.fixedSizes[part.kind] ?? 0) + (nominal ? 8 : 0))
                    if let around = total {
                        if !image.isMapped(header, 8) {
                            row.parametersReason = "unmappedAddress"; total = nil
                        } else {
                            let count = Int(try image.half(header))
                            if count < around { row.parametersReason = "genericParameter"; total = nil }
                            else {
                                if count > around && scoped {
                                    row.parametersReason = "anonymousScope"
                                    row.scopeParameters = count - around
                                }
                                else { row.parameters = count - around }
                                total = count
                            }
                        }
                    } else {
                        row.parametersReason = "outerCount"
                    }
                }
                if part.kind != 2 { scoped = false }
                if part.kind == 1 {
                    row.extends = part.extends
                    row.protocolExtension = part.protocolExtension
                    if part.flags & 0x80 != 0 {
                        // §6.2 has read this generic context, so it is there.
                        let layout = try resolver.genericLayout(smStep(address, 12))
                        var texts: [String?] = []
                        for index in 0..<layout.requirementCount {
                            if index & 63 == 0 { try Task.checkCancellation() }
                            texts.append(try requirementText(smStep(layout.requirements, index * 12)))
                        }
                        if !texts.isEmpty {
                            row.requirements = texts.count
                            let known = texts.compactMap { $0 }
                            if known.count == texts.count { row.constraints = known }
                        }
                    }
                }
                if part.kind == 2 {
                    try privateName(&row, flags: part.flags)
                } else if case .symbol(let symbol)? = part.parent, symbol.hasSuffix("MXX") {
                    row.discriminatorReason = "importedContext"
                }
                rows[address] = (row, total, scoped)
            }
        }
        return rows.values.map(\.row).sorted { $0.address < $1.address }
    }

    /// §6.4: the mangled name of an anonymous context, and the discriminator it holds.
    private mutating func privateName(_ row: inout SwiftMetadataContext, flags: UInt32) throws {
        guard flags & 0x1_0000 != 0 else { row.discriminatorReason = "noMangledName"; return }
        do {
            var position = smStep(row.address, 8)
            if flags & 0x80 != 0 {
                let end = try resolver.genericLayout(position).end
                // A context too large for the address space ends at the last address.
                guard end <= UInt64.max - 3 else { throw SMDeclined("unmappedAddress") }
                position = (end + 3) & ~3
            }
            let scanned = try resolver.scan(try resolver.requiredDirect(position))
            guard scanned.references.isEmpty else { throw SMDeclined("symbolicReference") }
            try spend(scanned.mangled.count)
            row.mangledName = String(decoding: scanned.mangled, as: UTF8.self)
            let mark = resolver.graph.count
            defer { resolver.graph.truncate(to: mark) }
            var program = SMProgram(tokens: scanned.grammar, references: [])
            do {
                try program.run(&resolver.graph, &resolver.work)
                guard program.stack.count == 1, program.stack[0].isType else { throw SMProgram.malformed }
            } catch is SMDeclined {
                throw SMDeclined("nameNotRead")
            }
            guard let node = program.discriminators[program.stack[0].node] else { throw SMDeclined("noPrivateName") }
            row.discriminator = try resolver.graph.text(node, &resolver.work)
        } catch let declined as SMDeclined {
            row.discriminatorReason = declined.reason
        }
    }

    /// §12.4: `declinedAt` and then `contexts`, each whole when it still fits under the limits.
    /// `places` holds the addresses of each section, in the order of `sections`.
    mutating func locations(_ places: [[String: [UInt64]]], items: Int, strings: Int) throws {
        var items = items, strings = strings
        let limit = itemLimit
        func fits(_ values: [SMJSON]) -> Bool {
            var more = items, longer = strings
            for value in values { value.measure(items: &more, strings: &longer) }
            guard more <= limit && longer <= SMBudget.strings else { return false }
            items = more
            strings = longer
            return true
        }
        if fits(places.map { SwiftMetadataSection.json($0) }) {
            for index in result.sections.indices { result.sections[index].declinedAt = places[index] }
        } else {
            result.declinedAtDeclined = "documentLimit"
        }
        // The table has its own meters, so that building it never refuses the image.
        let work = resolver.work
        resolver.work = SMWork()
        defer { resolver.work = work }
        var rows: [SwiftMetadataContext] = []
        do {
            rows = try contextTable()
        } catch is SMOverBudget {
            result.contextsDeclined = "workLimit"
        } catch let refusal as SwiftMetadataRefusal where refusal.code == "workLimit" {
            result.contextsDeclined = "workLimit"
        }
        guard result.contextsDeclined == nil else { return }
        if fits([.list(rows) { $0.json }]) {
            result.contexts = rows
        } else {
            result.contextsDeclined = "documentLimit"
        }
    }
}
