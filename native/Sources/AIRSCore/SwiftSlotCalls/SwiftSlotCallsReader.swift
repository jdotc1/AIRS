import Foundation

/// Reads the calls through dispatch tables of a Swift image. It runs the metadata, function map and slot
/// readers first, then the flow over every function.
public struct SwiftSlotCallsReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8]) throws -> SwiftSlotCalls {
        let parts = try SwiftFunctionMapReader().readResolving(image)
        var tables = SSBuilding(resolver: parts.resolver, metadata: parts.metadata, functions: parts.functions)
        let slots = try tables.document()
        var building = SCBuilding(resolver: tables.resolver, metadata: parts.metadata, functions: parts.functions,
                                  slots: slots)
        return try building.document()
    }
}

/// Why a function has a receiver, and of which class.
struct SCReceiver {
    let type: UInt64
    let instance: Bool
}

/// The tables of S by what the rows ask of them.
struct SCTables {
    var all: [SwiftDispatchSlots.Table] = []
    var slots: [String: [SwiftDispatchSlots.Slot]] = [:]
    /// The positions of the tables of the kinds `class` and `runtimeClass` of each class.
    var ofClass: [UInt64: [Int]] = [:]
    /// Each class and those whose chain holds it.
    var family: [UInt64: Set<UInt64>] = [:]
    var valueWitness: [UInt64: Int] = [:]
    var protocolWitness: [UInt64: [Int]] = [:]

    static func key(_ table: SwiftDispatchSlots.Table) -> String {
        "\(table.kind) \(table.address) \(table.conformance ?? 0)"
    }

    /// The slots of one table; those of two tables at one address are both here.
    func rows(_ table: SwiftDispatchSlots.Table) -> [SwiftDispatchSlots.Slot] {
        slots["\(table.kind) \(table.address)"] ?? []
    }
}

struct SCBuilding {
    var resolver: SMResolver
    let metadata: SwiftMetadataDocument
    let functions: SwiftFunctionMap
    let slots: SwiftDispatchSlots
    var result: SwiftSlotCalls
    var tables = SCTables()
    var types: [UInt64: SwiftDispatchSlots.NominalType] = [:]
    var generic = Set<UInt64>()
    private var accessorOfType: [UInt64: UInt64] = [:]
    private var exports: [UInt64: Int]?
    private var imports = Set<[UInt8]>()
    var hierarchyKnown = true
    var receivers: [UInt64: SCReceiver] = [:]

    var image: SMImage { resolver.image }

    init(resolver: SMResolver, metadata: SwiftMetadataDocument, functions: SwiftFunctionMap,
         slots: SwiftDispatchSlots) {
        self.resolver = resolver
        self.metadata = metadata
        self.functions = functions
        self.slots = slots
        result = SwiftSlotCalls(image: metadata.image)
    }

    mutating func document() throws -> SwiftSlotCalls {
        try index()
        var symbols: [UInt64: String] = [:]
        var pointers: [(slot: UInt64, target: UInt64)] = []
        for slot in try resolver.pointers.slots(&resolver.work) {
            try resolver.work.add(values: 1)
            do {
                switch try resolver.resolve(slot) {
                case .symbol(let name): symbols[slot] = name; imports.insert(Array(name.utf8))
                case .local(let target): pointers.append((slot, target))
                }
            } catch is SMDeclined {}
        }
        exports = try SCImage.exports(image, &resolver.work)
        hierarchyKnown = isHierarchyKnown()

        var reader = try SDCodeReader(&resolver)
        reader.symbols = symbols
        reader.extendedTable = true
        reader.literalUses = false
        let program = reader.program()
        let end = reader.functionsEnd
        let data = try SCImage.data(image, &resolver.work)
        // The facts of the static data contract, with the larger table.
        let code = try reader.read(&resolver)
        try findReceivers(program, end: end, data: data, uses: code.uses.map(\.address), pointers: pointers)

        var accessors: [UInt64: SCType?] = [:]
        for type in functions.types {
            guard let accessor = type.accessor?.function else { continue }
            // Two descriptors with one accessor name no type.
            accessors[accessor] = accessors[accessor] == nil ? .some(.local(type.address)) : .some(nil)
        }
        var points: [UInt64: SCType] = [:]
        for type in slots.types { for point in type.metadata { points[point] = .local(type.address) } }
        for table in slots.tables where table.kind == "class" {
            if let type = table.type, type != table.address { points[table.address] = .local(type) }
        }
        let witnessRanges = tables.protocolWitness.keys.sorted().compactMap { address in
            tables.protocolWitness[address]!.compactMap { tables.all[$0].end }.min().map { (start: address, end: $0) }
        }
        var flow = SCFlow(program: program, accessors: accessors, stubs: reader.stubSymbols, metadata: points,
                          classes: Set(metadata.types.filter { $0.kind == "class" }.map(\.address)),
                          witnesses: witnessRanges)

        var entered = try otherEntries(program, end: end, data: data)
        for index in program.starts.indices {
            try Task.checkCancellation()
            let found = try flow.function(index, &resolver)
            let start = program.starts[index]
            let next = index + 1 < program.starts.count ? program.starts[index + 1] : end
            for site in found where site.isJump {
                var table = false
                switch flow.terms[site.target.term] {
                case .imported, .load: break
                case .code(let term): if case .load = flow.terms[term] {} else { table = true }
                case .address(let address): table = address >= start && address < next
                default: table = true
                }
                if table { entered.insert(index) }
            }
            for site in found {
                try resolver.work.add(values: 1)
                try SMBudget.require(result.calls.count < SMBudget.items)
                if entered.contains(index) {
                    var call = SwiftSlotCalls.Call(address: site.address, function: start, form: site.form)
                    call.reason = "otherEntry"
                    result.calls.append(call)
                } else {
                    result.calls.append(try row(site, start, &flow))
                }
            }
        }
        try countOutside(program, end: end, data: data)
        finish()
        var items = 0, strings = 0
        result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        return result
    }

    private mutating func index() throws {
        for type in slots.types { types[type.address] = type }
        for type in metadata.types {
            if type.traits.contains("generic") { generic.insert(type.address) }
            if let accessor = type.accessor { accessorOfType[type.address] = accessor }
        }
        tables.all = slots.tables
        for slot in slots.slots {
            try resolver.work.add(values: 1)
            tables.slots["\(slot.tableKind) \(slot.table)", default: []].append(slot)
        }
        for (position, table) in slots.tables.enumerated() {
            try resolver.work.add(values: 1 + table.chain.count)
            switch table.kind {
            case "class", "runtimeClass":
                guard let type = table.type else { continue }
                tables.ofClass[type, default: []].append(position)
                tables.family[type, default: []].insert(type)
                for behind in table.chain { tables.family[behind, default: []].insert(type) }
            case "valueWitness": tables.valueWitness[table.address] = position
            case "protocolWitness":
                if table.state == "proven" { tables.protocolWitness[table.address, default: []].append(position) }
            default: break
            }
        }
    }

    private func isHierarchyKnown() -> Bool {
        for table in slots.tables where table.kind == "class" || table.kind == "runtimeClass" {
            if table.state != "proven" || table.chainBroken { return false }
            if let outside = table.outside, !imports.contains(Array(outside.utf8)), !outside.hasPrefix("So") {
                return false
            }
        }
        return !slots.sections.contains { section in
            (section.name == "__swift5_types" || section.name == "__swift5_types2")
                && (!section.declined.isEmpty || section.read < section.records)
        }
    }

    func isExported(_ type: UInt64) -> Bool {
        guard let exports else { return true }
        var addresses = [type]
        addresses += types[type]?.metadata ?? []
        for position in tables.ofClass[type] ?? [] where tables.all[position].kind == "class" {
            addresses.append(tables.all[position].address)
        }
        if let accessor = accessorOfType[type] { addresses.append(accessor) }
        return addresses.contains { exports[$0] != nil }
    }

    // MARK: Other entries and words outside functions

    private static func function(containing address: UInt64, _ program: SDProgram, _ end: UInt64) -> Int? {
        var low = 0, high = program.starts.count
        while low < high {
            let middle = (low + high) / 2
            if program.starts[middle] <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && address < end ? low - 1 : nil
    }

    /// The functions that another function or the unwinder can enter at any word.
    private mutating func otherEntries(_ program: SDProgram, end: UInt64,
                                       data: [(start: UInt64, end: UInt64)]) throws -> Set<Int> {
        var found = Set<Int>()
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            for instruction in body.instructions {
                guard let effect = instruction.effect, let target = effect.target,
                      effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
                      let other = Self.function(containing: target, program, end), other != index,
                      program.starts[other] != target else { continue }
                found.insert(other)
            }
        }
        if let handled = try SCImage.handled(image, &resolver.work) {
            for address in handled {
                if let index = Self.function(containing: address, program, end) { found.insert(index) }
            }
        } else if image.sections.contains(where: { $0.name == Array("__gcc_except_tab".utf8) && $0.size > 0 }) {
            found.formUnion(program.starts.indices)
        }
        return found
    }

    /// Every word at a multiple of 4 of the code sections, stubs and data words left out, once, with its address
    /// and whether a function holds it.
    private mutating func codeWords(_ program: SDProgram, _ end: UInt64, _ data: [(start: UInt64, end: UInt64)],
                                    _ body: (UInt32, UInt64, Bool) -> Void) throws {
        var seen: [(low: UInt64, high: UInt64)] = []  // ascending ranges that do not touch
        for section in image.sections where section.flags & 0x8000_0400 != 0 && section.flags & 0xff != 8 {
            guard section.size >= 4, let region = image.region(section.address) else { continue }
            let length = min(section.size, UInt64(region.available))
            try resolver.work.add(Int(length) + seen.count)
            let start = section.address, limit = start + length
            var low = 0, high = seen.count
            while low < high {
                let middle = (low + high) / 2
                if seen[middle].high < start { low = middle + 1 } else { high = middle }
            }
            var next = low, at = start, whole = (low: start, high: limit)
            func visit(until stop: UInt64) {
                for address in stride(from: at + (4 - at % 4) % 4, to: stop, by: 4)
                where limit - address >= 4 && !SCImage.isData(address, data) {
                    body(image.u32(file: region.offset + Int(address - start)), address,
                         Self.function(containing: address, program, end) != nil)
                }
            }
            while next < seen.count, seen[next].low <= limit {
                if seen[next].low > at { visit(until: seen[next].low) }
                at = max(at, seen[next].high)
                whole = (min(whole.low, seen[next].low), max(whole.high, seen[next].high))
                next += 1
            }
            if at < limit { visit(until: limit) }
            seen.replaceSubrange(low..<next, with: [whole])
        }
    }

    private mutating func countOutside(_ program: SDProgram, end: UInt64,
                                       data: [(start: UInt64, end: UInt64)]) throws {
        var count = 0
        try codeWords(program, end, data) { word, _, inside in
            if !inside && SCSite.form(word) != nil { count += 1 }
        }
        result.counts.outsideFunctions = count
    }

    // MARK: Receivers (§5)

    private mutating func findReceivers(_ program: SDProgram, end: UInt64, data: [(start: UInt64, end: UInt64)],
                                        uses: [UInt64], pointers: [(slot: UInt64, target: UInt64)]) throws {
        var declared: [UInt64: (count: Int, receiver: SCReceiver?)] = [:]
        var other = Set<UInt64>()
        var entries: [(low: UInt64, high: UInt64)] = []
        for type in functions.types {
            try resolver.work.add(values: 1 + type.methods.count + type.overrides.count)
            for method in type.methods {
                entries.append((method.address, method.address &+ 8))
                guard let f = method.function.function else { continue }
                let receiver = method.kind.map { $0 != "init" } == true
                    ? SCReceiver(type: type.address, instance: method.instance) : nil
                declared[f] = ((declared[f]?.count ?? 0) + 1, receiver)
            }
            for entry in type.overrides {
                entries.append((entry.address, entry.address &+ 12))
                guard let f = entry.function.function else { continue }
                let receiver = entry.kind.map { $0 != "init" } == true
                    ? SCReceiver(type: type.address, instance: entry.instance) : nil
                declared[f] = ((declared[f]?.count ?? 0) + 1, receiver)
            }
            for held in [type.accessor, type.completion] { if let f = held?.function { other.insert(f) } }
        }
        for type in metadata.types { if let accessor = type.accessor { other.insert(accessor) } }
        for item in functions.protocols {
            try resolver.work.add(values: 1 + item.defaults.count)
            for entry in item.defaults { if let f = entry.function.function { other.insert(f) } }
        }
        for item in functions.conformances {
            try resolver.work.add(values: 1 + item.witnesses.count + item.resilientWitnesses.count)
            for entry in item.witnesses { if let f = entry.function.function { other.insert(f) } }
            for entry in item.resilientWitnesses { if let f = entry.function.function { other.insert(f) } }
        }
        for slot in slots.slots where slot.tableKind == "valueWitness" {
            if let f = slot.function { other.insert(f) }
        }

        /// The address and, when it is a record, what its word leads to.
        func led(_ address: UInt64) -> [UInt64] {
            guard image.isMapped(address, 4), let value = try? image.word(address) else { return [address] }
            return [address, address &+ UInt64(bitPattern: Int64(Int32(bitPattern: value)))]
        }
        var extents: [(low: UInt64, high: UInt64)] = entries
        for table in slots.tables where table.kind == "class" && table.state == "proven" {
            if let low = table.start, let high = table.end { extents.append((low, high)) }
        }
        extents.sort { $0.low < $1.low }
        var joined: [(low: UInt64, high: UInt64)] = []
        for extent in extents {
            if let last = joined.last, extent.low <= last.high { joined[joined.count - 1].high = max(last.high, extent.high) }
            else { joined.append(extent) }
        }
        func exempt(_ slot: UInt64) -> Bool {
            var low = 0, high = joined.count
            while low < high {
                let middle = (low + high) / 2
                if joined[middle].high <= slot { low = middle + 1 } else { high = middle }
            }
            return low < joined.count && joined[low].low <= slot
        }
        var taken = Set<UInt64>()
        for pointer in pointers where !exempt(pointer.slot) {
            try resolver.work.add(values: 1)
            taken.formUnion(led(pointer.target))
        }
        for address in uses {
            try resolver.work.add(values: 1)
            taken.formUnion(led(address))
        }
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            var pages = Set<UInt64>(), immediates = Set<UInt64>()
            for instruction in body.instructions where !instruction.isData {
                let word = instruction.word
                if word & 0x1f00_0000 == 0x1000_0000, let value = instruction.effect?.value {
                    if word >> 31 != 0 { pages.insert(value) } else { taken.formUnion(led(value)) }
                }
                if word & 0xffc0_0000 == 0x9100_0000 { immediates.insert(UInt64(word >> 10 & 0xfff)) }
            }
            let (pairs, overflow) = pages.count.multipliedReportingOverflow(by: immediates.count)
            try resolver.work.add(values: overflow ? 1 << 30 : pairs)
            for page in pages { for immediate in immediates { taken.formUnion(led(page &+ immediate)) } }
        }
        try codeWords(program, end, data) { word, address, _ in
            guard let effect = ARM64Effect.decode(word, at: address), let target = effect.target,
                  effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call else { return }
            // A branch of the function itself does not count.
            let own = Self.function(containing: address, program, end).map { program.starts[$0] == target } ?? false
            if !own { taken.insert(target) }
        }

        guard let exports else { return }
        for (f, entry) in declared {
            guard entry.count == 1, let receiver = entry.receiver, !other.contains(f), !taken.contains(f),
                  exports[f] ?? 0 <= 1 else { continue }
            receivers[f] = receiver
        }
    }

    // MARK: Order and counts

    private mutating func finish() {
        result.calls.sort { $0.address < $1.address }
        result.counts.sites = result.calls.count
        for call in result.calls {
            result.counts.state[call.state, default: 0] += 1
            if let reason = call.reason { result.counts.reason[reason, default: 0] += 1 }
            if let table = call.table { result.counts.table[table, default: 0] += 1 }
            if let closed = call.closed {
                if closed { result.counts.closed += 1 } else { result.counts.open += 1 }
            }
        }
    }
}
