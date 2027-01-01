import Foundation

/// Reads the dispatch tables of a Swift image. It runs the metadata and function map readers first and
/// walks on from the records that they found.
public struct SwiftDispatchSlotsReader: Sendable {
    /// §3.5 and §4: the bounds of what version 4 adds.
    var nameTextLimit = 4_194_304
    var wordLimit = 65_536
    var wordTextLimit = 4_194_304

    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8]) throws -> SwiftDispatchSlots {
        let parts = try SwiftFunctionMapReader().readResolving(image)
        var building = SSBuilding(resolver: parts.resolver, metadata: parts.metadata, functions: parts.functions)
        building.nameTextLimit = nameTextLimit
        building.wordLimit = wordLimit
        building.wordTextLimit = wordTextLimit
        return try building.document()
    }
}

/// The metadata of a class at one address point: `p` bytes in front of it and `z` in all.
struct SSPoint {
    let address: UInt64
    var p: UInt64 = 0
    var z: UInt64 = 0
}

/// Where the superclass word of a class leads.
private enum SSSuper {
    case none
    case declined
    case next(Int)
    case outside(String?)
}

private struct SSChain {
    /// The class, its superclass and so on, as positions in `types`.
    var classes: [Int] = []
    var outside: String?
    var broken = false
}

struct SSBuilding {
    var resolver: SMResolver
    let metadata: SwiftMetadataDocument
    let functions: SwiftFunctionMap
    var targets = SMTargets()
    var result: SwiftDispatchSlots
    /// Elements of lists and bytes of the strings of the image, so that an image is refused early.
    private var items = 0
    private var strings = 0
    var nameTextLimit = 0, wordLimit = 0, wordTextLimit = 0
    var nameText = 0
    private var wordCount = 0, wordText = 0
    var sectionsOfSegment: [Int: [SMSection]] = [:]
    private var typeIndex: [UInt64: Int] = [:]
    private var protocolIndex: [UInt64: Int] = [:]
    private var supers: [Int: SSSuper] = [:]
    private var points: [[SSPoint]] = []
    /// Why each value witness table is refused; nil for one that passes.
    private var witnesses: [UInt64: String?] = [:]
    /// The descriptors that lead to each value witness table.
    private var values: [UInt64: Set<UInt64>] = [:]
    /// The tables that may list the words of a pattern, as positions in the tables and the conformances.
    private var importedPatterns: [(table: Int, conformance: Int)] = []

    var image: SMImage { resolver.image }

    init(resolver: SMResolver, metadata: SwiftMetadataDocument, functions: SwiftFunctionMap) {
        self.resolver = resolver
        self.metadata = metadata
        self.functions = functions
        result = SwiftDispatchSlots(image: metadata.image)
        let shared: Set = ["__swift5_types", "__swift5_types2", "__swift5_protos", "__swift5_proto"]
        result.sections = metadata.sections.filter { shared.contains($0.name) }.map(\.listedKeys)
        for (index, type) in metadata.types.enumerated() { typeIndex[type.address] = index }
        for (index, item) in metadata.protocols.enumerated() { protocolIndex[item.address] = index }
        points = .init(repeating: [], count: metadata.types.count)
        sectionsOfSegment = Dictionary(grouping: resolver.image.sections, by: \.segment)
    }

    mutating func document() throws -> SwiftDispatchSlots {
        try findMetadata()
        try types()
        for (index, type) in metadata.types.enumerated() where type.kind == "class" {
            try Task.checkCancellation()
            try classTables(index)
        }
        for (position, item) in metadata.conformances.enumerated() {
            try Task.checkCancellation()
            if let table = item.witnessTable {
                try witnessTable(item, functions.conformances[position], at: table)
                if item.flags & (1 << 17) != 0, result.tables.last?.reason == "importedProtocol" {
                    importedPatterns.append((result.tables.count - 1, position))
                }
            }
            if item.flags & (1 << 16) != 0 { try runtimeWitness(item, functions.conformances[position]) }
        }
        for (address, found) in values { try valueTable(address, types: found.sorted()) }
        try importedWords()
        finish()
        var total = 0, bytes = 0
        result.json.measure(items: &total, strings: &bytes)
        // The words and the names have bounds of their own (§7).
        for table in result.tables {
            for row in table.words {
                var inside = 0, text = 0
                row.json.measure(items: &inside, strings: &text)
                total -= inside + 1
                bytes -= text
            }
        }
        for row in result.types {
            let added = [row.runtimeName, row.runtimeNameReason, row.runtimeNameDetailReason, row.privateDiscriminator,
                         row.enclosingPrivateDiscriminator, row.enclosing]
            for value in added { bytes -= value?.utf8.count ?? 0 }
        }
        try SMBudget.require(total <= SMBudget.items && bytes <= SMBudget.strings)
        return result
    }

    private mutating func count(_ amount: Int, _ texts: String?...) throws {
        items += amount
        for text in texts { strings += text?.utf8.count ?? 0 }
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
    }

    /// Adds a slot of `table`.
    private mutating func add(_ slot: SwiftDispatchSlots.Slot, _ table: SwiftDispatchSlots.Table) throws {
        try count(1, slot.symbol, slot.declaringSymbol, slot.declarationSymbol)
        try resolver.work.add(values: 1)
        var slot = slot
        slot.state = slot.offset != nil && slot.content != "unknown" ? "proven" : "unknown"
        slot.provisional = table.provisional
        result.slots.append(slot)
    }

    private mutating func add(_ table: SwiftDispatchSlots.Table) throws {
        try count(1 + table.chain.count + table.types.count + table.dynamic.count + table.unread.count, table.outside, table.typeName,
                  table.typeSymbol, table.protocolSymbol)
        result.tables.append(table)
    }

    private func trait(_ index: Int, _ name: String) -> Bool { metadata.types[index].traits.contains(name) }

    // MARK: Metadata

    private func isData(_ address: UInt64, _ count: Int) -> Bool {
        guard image.isMapped(address, count), let segment = image.segmentIndex(address) else { return false }
        return image.segments[segment].name != Array("__TEXT".utf8)
    }

    private func target(of slot: UInt64, _ resolver: inout SMResolver) throws -> SMSlotTarget? {
        do { return try resolver.resolve(slot) } catch is SMDeclined { return nil }
    }

    /// §2: every pointer slot of every chain, or of the opcodes, is tried.
    private mutating func findMetadata() throws {
        for slot in try resolver.pointers.slots(&resolver.work) {
            try resolver.work.add(values: 1)
            guard case .local(let descriptor)? = try target(of: slot, &resolver),
                  let index = typeIndex[descriptor] else { continue }
            if metadata.types[index].kind == "class" {
                if let point = try classPoint(slot, index) { points[index].append(point) }
            } else if let point = try valuePoint(slot, index) {
                points[index].append(point)
            }
        }
    }

    private mutating func classPoint(_ slot: UInt64, _ index: Int) throws -> SSPoint? {
        guard !trait(index, "resilientSuperclass"), slot >= 64 else { return nil }
        let a = slot - 64
        guard a % 8 == 0, isData(a, 80), try target(of: a, &resolver) != nil,
              case .local(let data)? = try target(of: a + 32, &resolver),
              // A class for iOS before 12.2, in an image without chained fixups, is marked with bit 0.
              data & 3 == 2 || image.fixups.isEmpty && data & 3 == 1 else { return nil }
        let z = UInt64(try image.word(a + 56)), p = UInt64(try image.word(a + 60))
        guard p % 8 == 0, p >= 24, z >= p + 80, (z - p) % 8 == 0, a >= p, image.isMapped(a - p, Int(z)) else {
            return nil
        }
        let descriptor = metadata.types[index].address
        guard image.isMapped(descriptor, 32), p == 8 * UInt64(try image.word(descriptor + 24)),
              z - p == 8 * UInt64(try image.word(descriptor + 28)) else { return nil }
        return .init(address: a, p: p, z: z)
    }

    private mutating func valuePoint(_ slot: UInt64, _ index: Int) throws -> SSPoint? {
        guard slot >= 16 else { return nil }
        let a = slot - 8
        guard a % 8 == 0, isData(a - 8, 24) else { return nil }
        let number = try image.quad(a)
        guard metadata.types[index].kind == "struct" ? number == 0x200 : number == 0x201 || number == 0x202 else {
            return nil
        }
        switch try target(of: a - 8, &resolver) {
        case .symbol(let symbol)?:
            guard symbol.utf8.suffix(2).elementsEqual("WV".utf8) else { return nil }
        case .local(let table)?:
            guard try witnessReason(table) == nil else { return nil }
        case nil: return nil
        }
        return .init(address: a)
    }

    private mutating func types() throws {
        for (index, type) in metadata.types.enumerated() {
            try Task.checkCancellation()
            var row = SwiftDispatchSlots.NominalType(address: type.address, kind: type.kind)
            let generic = trait(index, "generic")
            points[index].sort { $0.address < $1.address }
            let several = !generic && points[index].count > 1
            if several { points[index] = [] }
            row.metadata = points[index].map(\.address)
            if row.metadata.isEmpty {
                row.reason = type.kind == "class" && trait(index, "resilientSuperclass") ? "resilientSuperclass"
                    : several ? "severalMetadata" : generic ? "generic"
                    // No slot resolves, so metadata was not looked for.
                    : metadata.image.pointers.declined != nil ? "pointersNotRead" : "notFound"
            }
            if type.kind != "class" { try valueKeys(&row, index, generic: generic) }
            else { try runtimeKeys(&row, index) }
            try count(1 + row.metadata.count, row.valueWitnessSymbol)
            result.counts.types[row.reason ?? "metadata", default: 0] += 1
            result.types.append(row)
        }
    }

    // MARK: Value witness tables

    /// §5: the keys of a struct or enum, and the descriptors that lead to each table.
    private mutating func valueKeys(_ row: inout SwiftDispatchSlots.NominalType, _ index: Int,
                                    generic: Bool) throws {
        for point in points[index] {
            switch try target(of: point.address - 8, &resolver) {
            case .local(let table)?:
                values[table, default: []].insert(row.address)
                if !generic { row.valueWitnessTable = table }
            case .symbol(let symbol)?:
                if !generic { row.valueWitnessSymbol = symbol }
            case nil: break
            }
        }
        guard generic, !metadata.types[index].declined.contains("trailing:unrecognizedFlags") else { return }
        do {
            guard image.isMapped(smStep(row.address, 28), 8) else { throw SMDeclined("unmappedAddress") }
            // The alignment is checked first, also of an address below 0, so it is taken modulo 2^64.
            let relative = Int64(Int32(bitPattern: try image.word(row.address + 32)))
            guard relative == 0 || (row.address &+ 32 &+ UInt64(bitPattern: relative)) % 4 == 0 else {
                throw SMDeclined("misalignedAddress")
            }
            guard let pattern = try resolver.direct(row.address + 32) else { return }
            guard image.isMapped(pattern, 16) else { throw SMDeclined("unmappedAddress") }
            let value = Int32(bitPattern: try image.word(pattern + 12))
            guard value != 0 else { return }
            switch try resolver.indirectable(pattern + 12, value) {
            case .symbol(let symbol): row.valueWitnessSymbol = symbol
            case .local(let table):
                if let reason = try witnessReason(table) { throw SMDeclined(reason) }
                values[table, default: []].insert(row.address)
                row.valueWitnessTable = table
            }
        } catch let failure as SMDeclined {
            row.valueWitnessReason = failure.reason
        }
    }

    private static let operations: [(offset: UInt64, role: String)] = [
        (0x00, "initializeBufferWithCopyOfBuffer"), (0x08, "destroy"), (0x10, "initializeWithCopy"),
        (0x18, "assignWithCopy"), (0x20, "initializeWithTake"), (0x28, "assignWithTake"),
        (0x30, "getEnumTagSinglePayload"), (0x38, "storeEnumTagSinglePayload"), (0x58, "getEnumTag"),
        (0x60, "destructiveProjectEnumData"), (0x68, "destructiveInjectEnumTag")]

    private mutating func witnessReason(_ table: UInt64) throws -> String? {
        if let known = witnesses[table] { return known }
        try resolver.work.add(values: 16)
        let found = try checkWitnesses(table)
        witnesses[table] = .some(found)
        return found
    }

    private mutating func checkWitnesses(_ table: UInt64) throws -> String? {
        guard table % 8 == 0 else { return "misalignedAddress" }
        guard image.isMapped(table, 88) else { return "unmappedAddress" }
        let flags = try image.word(table + 0x50)
        let isEnum = flags & 0x20_0000 != 0
        guard !isEnum || image.isMapped(table, 112) else { return "unmappedAddress" }
        let mask = UInt64(flags & 0xff)
        guard flags & ~0x03fb_00ff == 0, mask & (mask + 1) == 0 else { return "valueWitnessFlags" }
        if flags & 0x40_0000 == 0 {
            let size = try image.quad(table + 0x40)
            let (sum, overflow) = size.addingReportingOverflow(mask)
            guard !overflow, try image.quad(table + 0x48) == max(1, sum & ~mask) else { return "valueWitnessStride" }
        }
        for entry in Self.operations where entry.offset < 0x58 || isEnum {
            let found = try targets.slot(table + entry.offset, .plain, &resolver)
            guard found.function != nil || found.symbol != nil else { return "valueWitnessFunction" }
        }
        return nil
    }

    private mutating func valueTable(_ address: UInt64, types: [UInt64]) throws {
        try Task.checkCancellation()
        let flags = try image.word(address + 0x50)
        let isEnum = flags & 0x20_0000 != 0
        var table = SwiftDispatchSlots.Table(address: address, kind: "valueWitness")
        table.end = address + (isEnum ? 112 : 88)
        table.types = types
        table.size = try image.quad(address + 0x40)
        table.stride = try image.quad(address + 0x48)
        table.flags = flags
        table.extraInhabitants = try image.word(address + 0x54)
        if flags & 0x40_0000 != 0 { table.provisional = true; table.dynamic = ["incompleteValue"] }
        try add(table)
        for offset in stride(from: UInt64(0), to: isEnum ? 112 : 88, by: 8) {
            let at = address + offset
            var slot = SwiftDispatchSlots.Slot(table: address, tableKind: "valueWitness", from: at)
            slot.offset = Int64(offset)
            if let operation = Self.operations.first(where: { $0.offset == offset }) {
                slot.role = operation.role
                hold(try targets.slot(at, .plain, &resolver), in: &slot)
            } else {
                slot.role = offset == 0x40 ? "size" : offset == 0x48 ? "stride" : "flagsAndExtraInhabitantCount"
                try word(at, into: &slot)
            }
            try add(slot, table)
        }
    }

    // MARK: Content

    /// What a function of F holds.
    private func hold(_ found: SwiftFunctionMap.Function, in slot: inout SwiftDispatchSlots.Slot) {
        if let reason = found.declined {
            slot.content = "unknown"
            if slot.reason == nil { slot.reason = reason }
        } else if let symbol = found.symbol {
            slot.content = "import"; slot.symbol = symbol
        } else if let function = found.function {
            slot.content = "function"; slot.function = function
            slot.asyncRecord = found.asyncRecord; slot.contextSize = found.contextSize
        } else {
            slot.content = "null"; slot.empty = true
        }
    }

    /// §6: a word that no role asks more of.
    private mutating func word(_ at: UInt64, into slot: inout SwiftDispatchSlots.Slot) throws {
        do {
            switch try resolver.resolve(at) {
            case .symbol(let symbol): slot.content = "import"; slot.symbol = symbol
            case .local(let address):
                if let function = targets.target(address, .plain, image).function {
                    slot.content = "function"; slot.function = function
                } else {
                    slot.content = "local"; slot.target = address
                }
            }
        } catch let failure as SMDeclined {
            guard failure.reason == "slotNotAFixup", !resolver.pointers.statesFixup(near: at) else {
                slot.content = "unknown"; slot.reason = failure.reason
                return
            }
            let value = try image.quad(at)
            if value == 0 { slot.content = "null"; slot.empty = true }
            else { slot.content = "integer"; slot.value = value }
        }
    }

    // MARK: Classes

    private mutating func superclass(_ index: Int) throws -> SSSuper {
        if let known = supers[index] { return known }
        let found = try readSuperclass(index)
        supers[index] = found
        return found
    }

    private mutating func readSuperclass(_ index: Int) throws -> SSSuper {
        let type = metadata.types[index]
        guard let name = type.superclass else { return .none }
        guard name.declined == nil else { return .declined }
        do {
            let scanned = try resolver.scan(try resolver.requiredDirect(type.address + 20))
            if case .reference(let position)? = scanned.tokens.first, scanned.references[position].control <= 2,
               position < name.references.count {
                let record = name.references[position]
                if let address = record.address, let next = typeIndex[address], metadata.types[next].kind == "class" {
                    return .next(next)
                }
                if let symbol = record.symbol { return .outside(symbol) }
            }
        } catch is SMDeclined {
            return .declined
        }
        return .outside(name.mangled)
    }

    private mutating func chain(_ index: Int) throws -> SSChain {
        var found = SSChain()
        var seen = Set<Int>()
        var current = index
        while true {
            try resolver.work.add(values: 1)
            found.classes.append(current)
            seen.insert(current)
            switch try superclass(current) {
            case .none: return found
            case .declined: found.broken = true; return found
            case .outside(let name): found.outside = name; return found
            case .next(let next):
                if seen.contains(next) { found.broken = true; return found }
                current = next
            }
        }
    }

    private mutating func classTables(_ index: Int) throws {
        let runtime = trait(index, "generic") || trait(index, "resilientSuperclass")
        let found = points[index]
        let chain = try chain(index)
        if found.isEmpty && !runtime {
            var table = classTable(chain, at: metadata.types[index].address, kind: "class")
            table.state = "unknown"
            table.reason = result.types[index].reason
            try add(table)
            return
        }
        if runtime { try classTable(index, chain, nil) }
        for point in found { try classTable(index, chain, point) }
    }

    /// A table with the keys that it has in every state.
    private func classTable(_ chain: SSChain, at address: UInt64, kind: String) -> SwiftDispatchSlots.Table {
        var table = SwiftDispatchSlots.Table(address: address, kind: kind)
        table.type = metadata.types[chain.classes[0]].address
        table.chain = chain.classes.dropFirst().map { metadata.types[$0].address }
        table.chainBroken = chain.broken
        table.outside = chain.outside
        return table
    }

    /// §3.2: every override of the chain says which slot it fills, and none of a class fills one twice.
    private mutating func overridesResolve(_ chain: SSChain) throws -> Bool {
        var place: [UInt64: Int] = [:]
        for (position, index) in chain.classes.enumerated() { place[functions.types[index].address] = position }
        for (position, index) in chain.classes.enumerated() {
            let overrides = functions.types[index].overrides
            try resolver.work.add(values: 1 + overrides.count)
            var addresses = Set<UInt64>(), symbols = Set<[UInt8]>()
            for entry in overrides {
                if let symbol = entry.method?.symbol {
                    guard entry.class.symbol != nil, symbols.insert(Array(symbol.utf8)).inserted else { return false }
                } else {
                    guard let address = entry.method?.address, entry.method?.index != nil,
                          let owner = entry.class.address, let behind = place[owner], behind > position,
                          addresses.insert(address).inserted else { return false }
                }
            }
        }
        return true
    }

    /// One method slot of §3.3 before its content is read from a table.
    private struct Entry {
        var slot: SwiftDispatchSlots.Slot
        var held: SwiftFunctionMap.Function
        var declaration = SMDeclaration.plain
    }

    private mutating func declaration(_ method: SwiftFunctionMap.Method) throws -> SMDeclaration {
        let flags = try image.word(method.address)
        if method.kind == nil { return .declined("methodKind:\(flags & 0xf)") }
        if method.unrecognizedFlags != nil { return .declined("unrecognizedFlags") }
        return method.calleeAllocated ? .calleeAllocated : method.async ? .async : .plain
    }

    private mutating func entries(_ chain: SSChain, table: UInt64, kind: String) throws -> [Entry] {
        var overrides: [UInt64: (position: Int, entry: SwiftFunctionMap.Override)] = [:]
        for (position, index) in chain.classes.enumerated() {
            let type = functions.types[index]
            try resolver.work.add(values: 1 + type.overrides.count + type.methods.count)
            for entry in type.overrides {
                if let address = entry.method?.address, overrides[address] == nil {
                    overrides[address] = (position, entry)
                }
            }
        }
        var resilient = [Bool](repeating: false, count: chain.classes.count)
        var behind = false
        for position in chain.classes.indices.reversed() {
            behind = behind || trait(chain.classes[position], "resilientSuperclass")
            resilient[position] = behind
        }
        var found: [Entry] = []
        var external = Set<[UInt8]>()
        for (position, index) in chain.classes.enumerated() {
            let type = functions.types[index]
            for method in type.methods {
                let override = overrides[method.address].flatMap { $0.position < position ? $0 : nil }
                var slot = SwiftDispatchSlots.Slot(table: table, tableKind: kind,
                                                   from: override?.entry.address ?? method.address)
                if resilient[position] {
                    slot.reason = "resilientSuperclass"
                } else if let first = type.methodTableOffset {
                    slot.offset = 8 * Int64(first + method.index)
                }
                slot.role = method.kind
                slot.instance = method.instance
                slot.async = method.async
                slot.calleeAllocated = method.calleeAllocated
                slot.declaring = type.address
                slot.declaration = method.address
                slot.index = method.index
                slot.implementing = override.map { functions.types[chain.classes[$0.position]].address }
                found.append(.init(slot: slot, held: override?.entry.function ?? method.function,
                                   declaration: try declaration(method)))
            }
        }
        for index in chain.classes {
            for entry in functions.types[index].overrides {
                guard let owner = entry.class.symbol, let symbol = entry.method?.symbol,
                      external.insert(Array(symbol.utf8)).inserted else { continue }
                var slot = SwiftDispatchSlots.Slot(table: table, tableKind: kind, from: entry.address)
                slot.reason = "outsideImage"
                slot.declaringSymbol = owner
                slot.declarationSymbol = symbol
                try resolver.work.add(values: 1)
                found.append(.init(slot: slot, held: entry.function))
            }
        }
        return found
    }

    private static let fixedRoles: [Int64: String] = [
        -24: "layoutString", -16: "destroy", -8: "valueWitnessTable", 0: "isa", 8: "superclass", 16: "cache",
        24: "cache", 32: "data", 40: "flagsAndInstanceAddressPoint", 48: "instanceSizeAndAlignMask",
        56: "classSizeAndAddressPoint", 64: "descriptor", 72: "ivarDestroyer"]

    /// §3.2: why the table of a chain is unknown, but for what its method slots say.
    private mutating func tableReason(_ chain: SSChain, _ point: SSPoint?) throws -> String? {
        if chain.broken { return "chain" }
        let parts = ["tables:", "resilientSuperclass:", "completion:", "methods:", "overrides:"]
        for index in chain.classes
        where functions.types[index].declined.contains(where: { text in parts.contains { text.hasPrefix($0) } }) {
            return "notLocated"
        }
        if try !overridesResolve(chain) { return "overrideUnresolved" }
        guard let point else {
            return chain.classes.contains { trait($0, "defaultOverrideTable") } ? "defaultOverrides" : nil
        }
        let slot = point.address + 8
        if SMTargets.isEmptySlot(slot, image, resolver.pointers) { return nil }
        let found = try target(of: slot, &resolver)
        if chain.classes.count > 1 {
            guard case .local(let address)? = found,
                  points[chain.classes[1]].contains(where: { $0.address == address }) else {
                return "superclassDisagrees"
            }
        } else {
            switch found {
            case .symbol?: break
            case .local? where chain.outside.map({ SMBytes.begins($0, "So") }) == true: break
            default: return "superclassDisagrees"
            }
        }
        return nil
    }

    /// A table of metadata at `point`, or the one that the runtime builds.
    private mutating func classTable(_ index: Int, _ chain: SSChain, _ point: SSPoint?) throws {
        try resolver.work.add(values: chain.classes.count)
        let kind = point == nil ? "runtimeClass" : "class"
        let address = point?.address ?? metadata.types[index].address
        var table = classTable(chain, at: address, kind: kind)
        var reason = try tableReason(chain, point)
        var methods: [Entry] = []
        if reason == nil {
            methods = try entries(chain, table: address, kind: kind)
            let offsets = methods.compactMap(\.slot.offset)
            let limit = point.map { Int64($0.z - $0.p) } ?? .max
            if point != nil, offsets.contains(where: { $0 < 80 || $0 > limit - 8 }) { reason = "methodOutsideMetadata" }
            else if Set(offsets).count != offsets.count { reason = "methodsOverlap" }
        }
        if let reason {
            table.state = "unknown"
            table.reason = reason
            try add(table)
            return
        }
        if let outside = chain.outside, !outside.isEmpty, !SMBytes.begins(outside, "So") { table.unread = ["outsideMethods"] }
        var dynamic: [String] = []
        if chain.classes.contains(where: { trait($0, "generic") }) { dynamic.append("genericClass") }
        if chain.classes.contains(where: { trait($0, "singletonInitialization") }) {
            dynamic.append("incompleteMetadata")
        }
        if chain.classes.contains(where: { trait($0, "resilientSuperclass") }) {
            dynamic.append("resilientSuperclass")
        }
        table.dynamic = dynamic
        guard let point else {
            try add(table)
            for var entry in methods {
                hold(entry.held, in: &entry.slot)
                try add(entry.slot, table)
            }
            return
        }
        table.provisional = chain.classes.contains { trait($0, "singletonInitialization") || trait($0, "generic") }
        table.start = point.address - point.p
        table.end = point.address - point.p + point.z
        try add(table)
        // The extent is refused before anything is made for it.
        try SMBudget.require(point.z / 8 <= UInt64(SMBudget.items - items))

        var placed = Set<Int64>()
        for var entry in methods {
            if let offset = entry.slot.offset {
                placed.insert(offset)
                entry.slot.from = point.address + UInt64(offset)
                hold(try targets.slot(entry.slot.from, entry.declaration, &resolver), in: &entry.slot)
            } else {
                hold(entry.held, in: &entry.slot)
            }
            try add(entry.slot, table)
        }
        let fields = try named(chain, point)
        for offset in stride(from: -Int64(point.p), to: Int64(point.z - point.p), by: 8) where !placed.contains(offset) {
            let at = offset < 0 ? point.address - offset.magnitude : point.address + UInt64(offset)
            var slot = SwiftDispatchSlots.Slot(table: address, tableKind: kind, from: at)
            slot.offset = offset
            if let role = Self.fixedRoles[offset] {
                slot.role = role
            } else if let found = fields.offsets[offset] ?? fields.arguments[offset], let found {
                slot.role = found.role
                slot.declaring = found.declaring
                slot.index = found.index
            }
            try word(at, into: &slot)
            try add(slot, table)
        }
    }

    private struct Named {
        let role: String
        let declaring: UInt64
        let index: Int
    }

    /// The words that descriptors name. A word that one rule names twice has neither name.
    private mutating func named(_ chain: SSChain, _ point: SSPoint) throws
        -> (offsets: [Int64: Named?], arguments: [Int64: Named?]) {
        var offsets: [Int64: Named?] = [:], arguments: [Int64: Named?] = [:]
        let words = Int((point.z - point.p) / 8)
        var behind = false
        for index in chain.classes.reversed() {
            behind = behind || trait(index, "resilientSuperclass")
            if behind { continue }
            let type = metadata.types[index]
            let d = type.address
            guard image.isMapped(d, 44) else { continue }
            func put(_ table: inout [Int64: Named?], _ role: String, first: Int, amount: Int) throws {
                let start = max(0, -Int(point.p / 8) - first), last = min(amount, max(0, words - first))
                guard last > start else { return }
                try resolver.work.add(values: last - start)
                for position in start..<last {
                    let offset = 8 * Int64(first + position)
                    if table[offset] == nil {
                        table[offset] = .some(.init(role: role, declaring: d, index: position))
                    } else {
                        table.updateValue(nil, forKey: offset)
                    }
                }
            }
            let vector = Int(try image.word(d + 40))
            if vector != 0 {
                try put(&offsets, "fieldOffset", first: vector, amount: Int(try image.word(d + 36)))
            }
            if trait(index, "generic") && !type.declined.contains(where: { $0.hasPrefix("generic:") })
                && image.isMapped(d, 58) {
                let base = Int(try image.word(d + 28)) - Int(try image.word(d + 32))
                try put(&arguments, "genericArgument", first: base, amount: Int(try image.half(d + 56)))
            }
        }
        return (offsets, arguments)
    }

    // MARK: Witness tables

    private func identify(_ table: inout SwiftDispatchSlots.Table, _ item: SwiftMetadataConformance) {
        table.conformance = item.address
        table.protocolAddress = item.protocol.address
        if table.protocolAddress == nil { table.protocolSymbol = item.protocol.symbol }
        if let address = item.type.address { table.type = address }
        else if let symbol = item.type.symbol { table.typeSymbol = symbol }
        else { table.typeName = item.type.name }
    }

    /// M §10: the number of words that the descriptor of a generic table states.
    private func pattern(_ item: SwiftMetadataConformance, requirements: Int) throws
        -> (words: Int, privateWords: Int)? {
        guard let stated = try statedWords(item), stated.words != 0, stated.words <= 1 + requirements else { return nil }
        return stated
    }

    /// The number of words and of private words that the descriptor of a generic pattern states.
    private func statedWords(_ item: SwiftMetadataConformance) throws -> (words: Int, privateWords: Int)? {
        let parts = ["trailing:", "conditions:", "witnesses:"]
        guard !item.declined.contains(where: { text in parts.contains { text.hasPrefix($0) } }) else { return nil }
        var q = smStep(item.address, 16)
        if item.flags & 0x40 != 0 { q = smStep(q, 4) }
        q = smStep(q, Int(item.flags >> 8 & 0xff) * 12)
        q = smStep(q, Int(item.flags >> 24) * 8)
        if item.flags & (1 << 16) != 0 {
            guard q != .max, image.isMapped(q, 4) else { return nil }
            let amount = Int(try image.word(q))
            q = smStep(q, 4 + 8 * amount)
        }
        guard q != .max, image.isMapped(q, 4) else { return nil }
        return (Int(try image.half(q)), Int(try image.half(q + 2) >> 1))
    }

    private mutating func witnessTable(_ item: SwiftMetadataConformance, _ found: SwiftFunctionMap.Conformance,
                                       at address: UInt64) throws {
        var table = SwiftDispatchSlots.Table(address: address, kind: "protocolWitness")
        identify(&table, item)
        func unknown(_ reason: String) throws {
            table.state = "unknown"
            table.reason = reason
            try add(table)
        }
        if let failure = found.declined.first(where: { $0.hasPrefix("witnesses:") }) {
            return try unknown(String(failure.dropFirst("witnesses:".count)))
        }
        // F's checks passed, so the protocol is one of this image whose requirements M read.
        guard let protocolAddress = item.protocol.address, let position = protocolIndex[protocolAddress] else {
            return try unknown("extent")
        }
        let declared = metadata.protocols[position].requirements
        let generic = item.flags & (1 << 17) != 0
        var words = 1 + declared.count
        if generic {
            guard let stated = try pattern(item, requirements: declared.count) else { return try unknown("extent") }
            words = stated.words
            table.privateWords = stated.privateWords
            table.provisional = true
            if words < 1 + declared.count { table.unread = ["requirementsBeyondEnd"] }
        } else if item.flags & (1 << 16) != 0 {
            return try unknown("extent")
        }
        guard image.isMapped(address, words * 8) else { return try unknown("extent") }
        table.dynamic = dynamic(item)
        table.end = address + UInt64(words) * 8
        try add(table)

        var first = SwiftDispatchSlots.Slot(table: address, tableKind: "protocolWitness", from: address)
        first.offset = 0
        first.role = "conformanceDescriptor"
        try word(address, into: &first)
        try add(first, table)
        guard words > 1 else { return }
        // F found the signature and the requirements mapped.
        let signature = Int(try image.word(protocolAddress + 12))
        let start = smStep(protocolAddress, 24 + signature * 12)
        for index in 0..<(words - 1) {
            if index & 63 == 0 { try Task.checkCancellation() }
            let requirement = declared[index]
            let at = address + UInt64(index + 1) * 8
            var slot = SwiftDispatchSlots.Slot(table: address, tableKind: "protocolWitness", from: at)
            slot.offset = Int64(index + 1) * 8
            slot.declaring = protocolAddress
            slot.declaration = smStep(start, index * 8)
            slot.index = index
            if let reason = requirement.declined {
                slot.reason = reason
            } else {
                slot.role = requirement.kind
                slot.instance = requirement.instance
                slot.async = requirement.async
                slot.calleeAllocated = requirement.calleeAllocated
                switch requirement.kind {
                case "baseProtocol", "associatedType", "associatedConformance":
                    try data(at, requirement.kind ?? "", into: &slot)
                default:
                    let declaration: SMDeclaration = requirement.calleeAllocated ? .calleeAllocated
                        : requirement.async ? .async : .plain
                    hold(try targets.slot(at, declaration, &resolver), in: &slot)
                }
            }
            try add(slot, table)
        }
    }

    /// The requirements whose witness is data (§4).
    private mutating func data(_ at: UInt64, _ role: String, into slot: inout SwiftDispatchSlots.Slot) throws {
        if SMTargets.isEmptySlot(at, image, resolver.pointers) {
            slot.content = "null"; slot.empty = true
            return
        }
        do {
            try witness(try resolver.resolve(at), role, into: &slot)
        } catch let failure as SMDeclined {
            slot.content = "unknown"
            slot.reason = failure.reason
        }
    }

    /// What a witness that is data holds, from where its word leads.
    private mutating func witness(_ target: SMSlotTarget, _ role: String,
                                  into slot: inout SwiftDispatchSlots.Slot) throws {
        let form = role == "associatedType" ? "associatedTypeForm" : "associatedConformanceForm"
        switch target {
        case .symbol(let symbol):
            guard role == "baseProtocol" else { throw SMDeclined(form) }
            slot.content = "import"; slot.symbol = symbol
        case .local(let address):
            if role == "baseProtocol" && (slot.tableKind != "runtimeWitness" || address & 1 == 0) {
                guard address % 8 == 0 else { throw SMDeclined("misalignedAddress") }
                slot.witnessTable = address
            } else {
                guard address & 1 != 0 else { throw SMDeclined(form) }
                let name = address - 1
                if role == "associatedType" {
                    let scanned: SMResolver.SMScan
                    do { scanned = try resolver.scan(name) } catch is SMDeclined { throw SMDeclined(form) }
                    guard !scanned.tokens.isEmpty else { throw SMDeclined(form) }
                } else {
                    slot.accessor = try accessor(name)
                    guard slot.accessor != nil else { throw SMDeclined(form) }
                }
                slot.typeName = name
            }
            slot.content = "local"
            slot.target = address
        }
    }

    private mutating func accessor(_ name: UInt64) throws -> UInt64? {
        guard image.isMapped(name, 6), try image.byte(name) == 0xff else { return nil }
        let control = try image.byte(name + 1)
        guard control == 0x07 || control == 0x08 else { return nil }
        let value = Int32(bitPattern: try image.word(name + 2))
        guard value != 0 else { return nil }
        do {
            return targets.target(try SMImage.add(name + 2, Int(value)), .plain, image).function
        } catch is SMDeclined {
            return nil
        }
    }

    private func dynamic(_ item: SwiftMetadataConformance) -> [String] {
        (item.flags & (1 << 17) != 0 ? ["genericWitnessTable"] : [])
            + (item.flags & (1 << 16) != 0 ? ["resilientWitnesses"] : [])
    }

    private mutating func runtimeWitness(_ item: SwiftMetadataConformance,
                                         _ found: SwiftFunctionMap.Conformance) throws {
        var table = SwiftDispatchSlots.Table(address: item.address, kind: "runtimeWitness")
        identify(&table, item)
        var indices = Set<Int>(), symbols = Set<[UInt8]>(), named = 0
        let position = item.protocol.address.flatMap { protocolIndex[$0] }
        let declined = found.declined.contains { $0.hasPrefix("resilientWitnesses:") }
        let pairs = declined ? [] : try dataPairs(item, found, position)
        for pair in pairs {
            if let index = pair.index { indices.insert(index); named += 1 }
            if let symbol = pair.symbol { symbols.insert(Array(symbol.utf8)); named += 1 }
        }
        try resolver.work.add(values: found.resilientWitnesses.count)
        for entry in found.resilientWitnesses {
            if let index = entry.requirement?.index { indices.insert(index); named += 1 }
            if let symbol = entry.requirement?.symbol { symbols.insert(Array(symbol.utf8)); named += 1 }
        }
        if let failure = found.declined.first(where: { $0.hasPrefix("resilientWitnesses:") }) {
            table.reason = String(failure.dropFirst("resilientWitnesses:".count))
        } else if indices.count + symbols.count != named {
            table.reason = "repeatedRequirement"
        }
        if table.reason != nil {
            table.state = "unknown"
            try add(table)
            return
        }
        table.dynamic = dynamic(item)
        // The runtime takes a requirement without an element from the defaults of the protocol.
        let complete = position.map {
            !functions.protocols[$0].declined.contains("defaults:notLocated")
                && metadata.protocols[$0].requirements.count == indices.count
        }
        if complete != true { table.unread = ["requirementDefaults"] }
        try add(table)
        for entry in found.resilientWitnesses {
            var slot = SwiftDispatchSlots.Slot(table: item.address, tableKind: "runtimeWitness", from: entry.address)
            if let index = entry.requirement?.index, let position,
               index < metadata.protocols[position].requirements.count {
                slot.offset = 8 * Int64(index + 1)
                if metadata.protocols[position].requirements[index].declined == nil {
                    slot.role = entry.kind
                    slot.instance = entry.instance
                    slot.async = entry.async
                    slot.calleeAllocated = entry.calleeAllocated
                }
                slot.declaring = item.protocol.address
                slot.declaration = entry.requirement?.address
                slot.index = index
            } else if let symbol = entry.requirement?.symbol {
                slot.declarationSymbol = symbol
                slot.reason = "importedProtocol"
            } else {
                slot.reason = entry.function.declined ?? "requirementDescriptor"
            }
            if let index = entry.requirement?.index, let position,
               index < metadata.protocols[position].requirements.count,
               let reason = metadata.protocols[position].requirements[index].declined {
                slot.reason = reason
                slot.content = "unknown"
            } else {
                hold(entry.function, in: &slot)
            }
            try add(slot, table)
        }
        for pair in pairs {
            var slot = SwiftDispatchSlots.Slot(table: item.address, tableKind: "runtimeWitness", from: pair.from)
            slot.role = pair.role
            var declinedReason: String?
            if let index = pair.index, let position, let address = item.protocol.address {
                slot.offset = 8 * Int64(index + 1)
                slot.declaring = address
                slot.declaration = smStep(try requirementStart(address), index * 8)
                slot.index = index
                let requirement = metadata.protocols[position].requirements[index]
                if requirement.declined == nil {
                    slot.instance = requirement.instance
                    slot.async = requirement.async
                    slot.calleeAllocated = requirement.calleeAllocated
                } else {
                    slot.role = nil
                    declinedReason = requirement.declined
                }
            } else {
                slot.declarationSymbol = pair.symbol
            }
            if let declinedReason {
                slot.reason = declinedReason
                slot.content = "unknown"
            } else {
                try resilientData(pair.from + 4, pair.role, into: &slot)
            }
            if slot.offset == nil, slot.reason == nil { slot.reason = "importedProtocol" }
            try add(slot, table)
        }
    }

    // MARK: Resilient witnesses that are data

    /// A stored pair that the function map does not list, because its requirement is a base protocol, an
    /// associated type or an associated conformance.
    private struct DataPair {
        var from: UInt64
        var role: String
        var symbol: String?
        var index: Int?
    }

    /// Where the requirements of a protocol of the image begin.
    private func requirementStart(_ address: UInt64) throws -> UInt64 {
        smStep(address, 24 + Int(try image.word(address + 12)) * 12)
    }

    private mutating func dataPairs(_ item: SwiftMetadataConformance, _ found: SwiftFunctionMap.Conformance,
                                    _ position: Int?) throws -> [DataPair] {
        var at = smStep(item.address, 16)
        if item.flags & 0x40 != 0 { at = smStep(at, 4) }
        at = smStep(at, Int(item.flags >> 8 & 0xff) * 12)
        at = smStep(at, Int(item.flags >> 24) * 8)
        let listed = Set(found.resilientWitnesses.map(\.address))
        var pairs: [DataPair] = []
        // F read the count and found all its pairs mapped.
        for number in 0..<Int(try image.word(at)) {
            if number & 63 == 0 { try Task.checkCancellation() }
            let element = at + 4 + UInt64(number) * 8
            if listed.contains(element) { continue }
            try resolver.work.add(values: 1)
            let value = Int(Int32(bitPattern: try image.word(element)))
            let target: SMSlotTarget
            if value & 1 != 0 { target = try resolver.resolve(try SMImage.add(element, value & ~1)) }
            else { target = .local(try SMImage.add(element, value)) }
            switch target {
            case .symbol(let symbol):
                let ending = symbol.utf8.suffix(2)
                let role = ending.elementsEqual("Tl".utf8) ? "associatedType"
                    : ending.elementsEqual("Tn".utf8) ? "associatedConformance" : "baseProtocol"
                pairs.append(DataPair(from: element, role: role, symbol: symbol))
            case .local(let address):
                guard let position, let protocolAddress = item.protocol.address else { continue }
                let index = Int((address - (try requirementStart(protocolAddress))) / 8)
                let kind = metadata.protocols[position].requirements[index].kind ?? ""
                pairs.append(DataPair(from: element, role: kind, index: index))
            }
        }
        return pairs
    }

    /// The witness of such a pair: a relative pointer, with the bit of a mangled name as a table has it.
    private mutating func resilientData(_ at: UInt64, _ role: String,
                                        into slot: inout SwiftDispatchSlots.Slot) throws {
        let value = Int(Int32(bitPattern: try image.word(at)))
        guard value != 0 else { slot.reason = "nullReference"; return }
        do {
            let target = try SMImage.add(at, value)
            guard image.isMapped(target & ~1, 1) else { throw SMDeclined("unmappedAddress") }
            try witness(.local(target), role, into: &slot)
        } catch let failure as SMDeclined {
            slot.content = "unknown"
            slot.reason = failure.reason
        }
    }

    // MARK: Order and counts

    private mutating func finish() {
        result.tables.sort {
            ($0.address, $0.kind, $0.conformance ?? 0) < ($1.address, $1.kind, $1.conformance ?? 0)
        }
        result.slots.sort { a, b in
            if a.table != b.table { return a.table < b.table }
            if a.tableKind != b.tableKind { return a.tableKind < b.tableKind }
            if a.offset != b.offset {
                guard let first = a.offset else { return false }
                guard let second = b.offset else { return true }
                return first < second
            }
            return a.from < b.from
        }
        for table in result.tables {
            if table.state == "proven" { result.counts.tables[table.kind, default: .init()].proven += 1 }
            else { result.counts.tables[table.kind, default: .init()].unknown += 1 }
            if result.counts.slots[table.kind] == nil { result.counts.slots[table.kind] = .init() }
        }
        for slot in result.slots {
            if slot.state == "proven" { result.counts.slots[slot.tableKind, default: .init()].proven += 1 }
            else { result.counts.slots[slot.tableKind, default: .init()].unknown += 1 }
        }
    }
}

// MARK: Patterns of imported protocols

extension SSBuilding {
    /// Whether one section of a segment other than __TEXT holds the range.
    private func isInDataSection(_ address: UInt64, _ count: Int) -> Bool {
        guard isData(address, count), let segment = image.segmentIndex(address) else { return false }
        return image.sections.contains { section in
            section.segment == segment && address >= section.address && address - section.address <= section.size
                && UInt64(count) <= section.size - (address - section.address)
        }
    }

    /// The words of each generic pattern whose protocol is in another image. Runs after every table is
    /// listed: another table shows where a stated size is wrong.
    private mutating func importedWords() throws {
        guard !importedPatterns.isEmpty else { return }
        let starts = result.tables.map(\.address).sorted()
        var spans: [(first: UInt64, end: UInt64)] = []
        for table in result.tables where table.state == "proven" {
            if let end = table.end { spans.append((table.start ?? table.address, end)) }
        }
        spans.sort { $0.first < $1.first }
        var reach: [UInt64] = []
        for span in spans { reach.append(max(span.end, reach.last ?? 0)) }
        /// The first position whose element does not satisfy `before`.
        func boundary(_ count: Int, _ before: (Int) -> Bool) -> Int {
            var low = 0, high = count
            while low < high {
                let middle = (low + high) / 2
                if before(middle) { low = middle + 1 } else { high = middle }
            }
            return low
        }
        for (position, conformance) in importedPatterns {
            try Task.checkCancellation()
            guard let stated = try statedWords(metadata.conformances[conformance]), stated.words != 0 else {
                result.tables[position].wordsReason = "extent"
                continue
            }
            result.tables[position].privateWords = stated.privateWords
            let first = result.tables[position].address
            let (sum, overflow) = first.addingReportingOverflow(UInt64(stated.words) * 8)
            let end = overflow ? .max : sum
            let after = boundary(starts.count) { starts[$0] <= first }
            let before = boundary(spans.count) { spans[$0].first < end }
            var reason: String?
            if first % 8 != 0 { reason = "misalignedAddress" }
            else if !image.isMapped(first, stated.words * 8) { reason = "unmappedAddress" }
            else if !isInDataSection(first, stated.words * 8) { reason = "outsideSection" }
            else if (after < starts.count && starts[after] < end) || (before > 0 && reach[before - 1] > first) {
                reason = "tableOverlap"
            }
            if let reason {
                result.tables[position].wordsReason = reason
                continue
            }
            let listed = max(stated.words, 1) - 1
            if wordCount + listed > wordLimit {
                result.tables[position].wordsReason = "wordLimit"
                continue
            }
            var rows: [SwiftDispatchSlots.PatternWord] = []
            var text = 0
            for index in 1..<max(stated.words, 1) {
                if index & 63 == 0 { try Task.checkCancellation() }
                let row = try patternWord(index, at: first + UInt64(index) * 8)
                rows.append(row)
                text += row.symbol?.utf8.count ?? 0
                if wordText + text > wordTextLimit { break }
            }
            if wordText + text > wordTextLimit {
                result.tables[position].wordsReason = "wordLimit"
                continue
            }
            wordCount += rows.count
            wordText += text
            result.tables[position].words = rows
        }
    }

    private mutating func patternWord(_ index: Int, at address: UInt64) throws -> SwiftDispatchSlots.PatternWord {
        var held = SwiftDispatchSlots.Slot(table: address, tableKind: "protocolWitness", from: address)
        try word(address, into: &held)
        try resolver.work.add(values: 1)
        return .init(index: index, address: address, content: held.content, reason: held.reason,
                     function: held.function, symbol: held.symbol, target: held.target, value: held.value,
                     empty: held.empty)
    }
}
