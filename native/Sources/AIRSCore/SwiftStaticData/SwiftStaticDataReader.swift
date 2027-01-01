import Foundation

/// Reads the static data of a Swift image that code and pointers reach by address.
public struct SwiftStaticDataReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8]) throws -> SwiftStaticData {
        let first = try reading(image, functions: nil, assuming: nil)
        guard let known = first.assumable else { return first.document }
        // §7.1: when the second flow or its document meets a limit, there is no `likely` at all.
        let second: SwiftStaticData
        do {
            second = try reading(image, functions: nil, assuming: known).document
        } catch is SwiftMetadataRefusal {
            return first.document
        }
        return Self.withLikely(first.document, second)
    }

    /// The first document with what the second one states under the assumption (§7.1).
    private static func withLikely(_ first: SwiftStaticData, _ second: SwiftStaticData) -> SwiftStaticData {
        var result = first
        var rows: [UInt64: Int] = [:]
        for (position, record) in first.records.enumerated() { rows[record.address] = position }
        var count = 0
        for var record in second.records where record.state == "proven" {
            guard let position = rows[record.address] else {
                result.likely.append(SwiftLikely(whole: record.json))
                count += 1
                continue
            }
            let here = first.records[position]
            guard here.state == "unknown" else { continue }
            let stated = Set(here.uses)
            record.uses = record.uses.filter { !stated.contains($0) }
            var given = record.json
            if record.uses.isEmpty, case .fields(let fields) = given {
                given = .fields(fields.filter { $0.key != "uses" })
            }
            if let more = SwiftLikely(beside: here.json, given, apart: ["state", "reason", "uses"]) {
                result.records[position].likely = more
                count += 1
            }
        }
        if count == 0 { return first }
        result.counts.likely = count
        var items = 0, strings = 0
        result.json.measure(items: &items, strings: &strings)
        return items <= SMBudget.items && strings <= SMBudget.strings ? result : first
    }

    /// The same document, for a caller that already has the function map of the image.
    /// Also the table branches of §4.6, those of no record included.
    func readWithBranches(_ image: [UInt8], functions known: SwiftFunctionMap?) throws
        -> (document: SwiftStaticData, branches: Set<SDCode.TableBranch>) {
        let found = try reading(image, functions: known, assuming: nil)
        return (found.document, found.branches)
    }

    /// One flow and its document. `assumable` holds the tables of the flow when it asked for a call that loses
    /// less under the assumption of §7.1.
    private func reading(_ image: [UInt8], functions known: SwiftFunctionMap?, assuming: Set<UInt64>?) throws
        -> (document: SwiftStaticData, branches: Set<SDCode.TableBranch>, assumable: Set<UInt64>?) {
        var reading = SMReading(try SMImage(image), pointerVersion: 2)
        let metadata = try reading.document()
        let info = metadata.image
        let slots = try SDSlot.all(&reading.resolver)
        var symbols: [UInt64: String] = [:]
        var targets: [UInt64: UInt64] = [:]
        for slot in slots {
            if case .symbol(let name)? = slot.target { symbols[slot.address] = name }
            if case .local(let target)? = slot.target { targets[slot.address] = target }
        }
        var program: SDProgram?
        let code = try SDCode.read(&reading.resolver, symbols: symbols, slotTargets: targets,
                                   assuming: assuming, keeping: &program)
        // The function map is read by itself, with its own limits and its own pointers.
        var functions = known
        var refused: String?
        if known == nil {
            do { functions = try SwiftFunctionMapReader().read(image) } catch let refusal as SwiftMetadataRefusal {
                refused = refusal.code
            }
        }
        var building = try SDBuilding(resolver: reading.resolver, info: info, slots: slots, symbols: symbols)
        building.result.functionMapDeclined = refused
        building.program = program
        let document = try building.document(code, placed: SDMetadata.placed(metadata),
                                             conformances: metadata.conformances,
                                             asyncRecords: functions.map(SDAsyncRecord.all) ?? [])
        return (document, code.tables, code.differs ? code.knownTables : nil)
    }
}

private struct SDBuilding {
    var resolver: SMResolver
    var result: SwiftStaticData
    let places: SDPlaces
    var shapes: SDShapes
    /// Every reached address with the ways it is reached; `offset` is filled in when the rows are written.
    private var reached: [UInt64: Set<SwiftStaticData.Use>] = [:]
    private var pending: [UInt64] = []
    private var candidates: [SDCandidate] = []
    private var linked = 0
    /// The records and the words of metadata sections that refer to each name and metadata source.
    private var names: [UInt64: Set<UInt64>] = [:]
    private var sources: [UInt64: Set<UInt64>] = [:]
    /// The symbolic references of each type name.
    private var symbolics: [UInt64: (name: SwiftMetadataTypeRef, rows: [SwiftStaticData.Reference])] = [:]
    /// The records that refer to each once token, argument witnesses, generic environment, shape, shape
    /// cache and Objective-C protocol reference.
    private var referrers: [UInt64: Set<UInt64>] = [:]
    /// What a pattern referred to and was tried, by role: each address once.
    private var tried: [String: Set<UInt64>] = [:]
    /// The starts of the capture descriptors, and the calls that allocate with each address.
    private var descriptors = Set<UInt64>()
    private var allocated: [UInt64: Set<UInt64>] = [:]
    private var boxes = Set<UInt64>()
    private var walkStart: UInt64 = 0
    /// What the walk of instantiation functions reads.
    var program: SDProgram?
    /// The word of `__swift5_proto` that lists each conformance descriptor.
    private var listed: [UInt64: UInt64] = [:]
    /// Why each address that is used as a table has no record.
    private var tableReasons: [UInt64: String] = [:]
    /// The addresses in the strings at which a `stringLiteral` is tried.
    private var literalsTried = Set<UInt64>()
    /// The shapes and Objective-C protocol references that symbolic references lead to and are still to be
    /// tried, and the addresses tried for each control byte.
    private var symbolicTargets: [(address: UInt64, control: UInt8)] = []
    private var triedSymbolic: [UInt8: Set<UInt64>] = [:]

    /// Every pointer slot of the image, by address, and those that resolve to a symbol.
    private let slots: [SDSlot]
    private let symbols: [UInt64: String]

    init(resolver: SMResolver, info: SwiftMetadataImageInfo, slots: [SDSlot], symbols: [UInt64: String]) throws {
        self.resolver = resolver
        self.slots = slots
        self.symbols = symbols
        result = SwiftStaticData(image: info)
        places = try SDPlaces(resolver.image, &self.resolver.work)
        shapes = SDShapes(image: resolver.image, places: places, slots: slots.map(\.address))
    }

    var image: SMImage { resolver.image }

    private mutating func reach(_ address: UInt64, _ by: SDUse, from: UInt64, register: UInt8? = nil) throws {
        let use = SwiftStaticData.Use(by: by.rawValue, from: from, register: register.map(Int.init), offset: 0)
        if reached[address] == nil {
            reached[address] = []
            pending.append(address)
            try resolver.work.add(values: 1)
        }
        // Only work is charged here: not every reached address is written, and the limits are the document's.
        if reached[address]!.insert(use).inserted { try resolver.work.add(values: 1) }
    }

    mutating func document(_ code: SDCode, placed: [SwiftStaticData.Start],
                           conformances: [SwiftMetadataConformance],
                           asyncRecords: [SDAsyncRecord]) throws -> SwiftStaticData {
        result.code = .init(functions: code.functions, words: code.words, refused: code.refused, data: code.data,
                            lookupFunctions: code.lookupFunctions, declined: code.declined)
        for use in code.uses { try reach(use.address, use.by, from: use.from, register: use.register) }
        for slot in slots {
            if case .local(let target)? = slot.target { try reach(target, .pointer, from: slot.address) }
        }
        for found in asyncRecords { try reach(found.record, .declaration, from: found.from) }
        try asyncPointers(code, asyncRecords)
        try staticObjects(code)
        try typeLayouts(code)
        try stringLiterals(code)
        try walk()
        for word in try SDMetadata.nameWords(image, &resolver.work) {
            guard let target = shapes.direct(word), try shapes.nameLength(target, &resolver) != nil else { continue }
            try reach(target, .metadata, from: word)
            try refer(toName: target, from: word)
        }
        try conformanceRecords(conformances)
        var objc = places.references.isEmpty ? nil : try SDObjCReferences(image, slots: slots, &resolver.work)
        descriptors = Set(candidates.filter { $0.kind == "captureDescriptor" }.map(\.address))
        for use in code.uses where use.by == .allocated { allocated[use.address, default: []].insert(use.from) }
        while !pending.isEmpty || !symbolicTargets.isEmpty {
            // Queued rather than tried where the name is read: the names of a shape lead to further shapes.
            if let (target, control) = symbolicTargets.popLast() {
                let found = control == 0x0c ? try shapes.objcProtocolReference(at: target, &resolver)
                    : try shapes.existentialShape(at: target, unique: control == 0x0a, &resolver)
                if let found { try recognize(found) }
                continue
            }
            let address = pending.removeLast()
            // Nothing but §5.16 is tried in a reference place.
            if let place = places.reference(holding: address) {
                if let found = try objc?.record(at: address, in: place, slots: slots, &resolver) {
                    try recognize(found)
                }
                continue
            }
            if let candidate = try shapes.pair(at: address, &resolver) { try recognize(candidate) }
            guard places.holding(address) != nil else { continue }
            if let candidate = try shapes.keyPathPattern(at: address, &resolver) { try recognize(candidate) }
            // A box is reached by its start and by its address point.
            for start in [address, address &- 16] where start <= address && boxes.insert(start).inserted {
                if let candidate = try shapes.box(at: start, descriptors: descriptors,
                                                  allocated: allocated[start &+ 16] != nil, &resolver) {
                    try recognize(candidate)
                }
            }
        }
        try jumpTables(code)
        try cells(code.lookups)
        try rows(code)
        // Both lists are ordered by address.
        var next = 0
        for index in result.unclaimed.indices {
            while next < placed.count, placed[next].address < result.unclaimed[index].address { next += 1 }
            let first = next
            while next < placed.count, placed[next].address < result.unclaimed[index].end { next += 1 }
            result.unclaimed[index].metadata = Array(placed[first..<next])
        }

        var items = 0, strings = 0
        result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        return result
    }

    /// The complete arrays at the slots of their metadata, and the objects that code initializes (§5.10).
    private mutating func staticObjects(_ code: SDCode) throws {
        for slot in slots where slot.target == .symbol("$ss20__StaticArrayStorageCN") {
            try resolver.work.add(values: 1)
            if let found = shapes.completeArray(at: slot.address, symbols: symbols) { try recognize(found) }
        }
        var calls: [UInt64: Set<UInt64>] = [:]
        for use in code.uses where use.by == .initialized { calls[use.address, default: []].insert(use.from) }
        for (object, sites) in calls.sorted(by: { $0.key < $1.key }) {
            try resolver.work.add(values: 1)
            if let found = try shapes.initializedObject(at: object, reference: code.references[object],
                                                        calls: sites, slots: slots, symbols: symbols, &resolver) {
                try recognize(found)
            }
        }
    }

    /// Reaches the text of each literal slot, then tries a literal at every address in the strings that is
    /// used as one (§5.15).
    private mutating func stringLiterals(_ code: SDCode) throws {
        guard let strings = places.strings?.range else { return }
        var statements = Dictionary(grouping: code.literals, by: \.address)
        var long = Set<UInt64>(), tried = Set<UInt64>()
        for use in code.uses where use.by == .largeString || use.by == .literalCall {
            tried.insert(use.address)
            if use.by == .largeString { long.insert(use.address) }
        }
        for slot in slots where slot.declined == "taggedPointer" {
            try resolver.work.add(values: 1)
            guard let found = literalSlot(slot.address, strings) else { continue }
            try reach(found.address, .literalSlot, from: slot.address)
            statements[found.address, default: []].append(found)
            long.insert(found.address)
            tried.insert(found.address)
        }
        for address in tried.sorted() where strings.contains(address) {
            try resolver.work.add(values: 1)
            literalsTried.insert(address)
            if let found = try shapes.stringLiteral(at: address, strings: strings, long: long.contains(address),
                                                    statements: statements[address] ?? [], &resolver.work) {
                try recognize(found)
            }
        }
    }

    /// What the object word at `slot` and the count word before it say, when they are a literal slot.
    private func literalSlot(_ slot: UInt64, _ strings: Range<UInt64>) -> SDCode.Literal? {
        guard slot % 8 == 0, slot >= 8, let place = places.holding(slot), !place.inText, slot - place.address >= 8,
              place.end - slot >= 8,
              let rebase = resolver.pointers.taggedRebase(slot), rebase.high == 0x80,
              rebase.target <= .max - 32, strings.contains(rebase.target + 32), !shapes.isFixed(slot - 8),
              let word = try? image.quad(slot - 8), word >> 48 == 0xd000 || word >> 48 == 0x1000 else { return nil }
        return .init(address: rebase.target + 32, count: word & 0xffff_ffff_ffff, ascii: word >> 48 == 0xd000)
    }

    private mutating func typeLayouts(_ code: SDCode) throws {
        var calls: [UInt64: Set<UInt64>] = [:]
        for use in code.uses where use.by == .layout { calls[use.address, default: []].insert(use.from) }
        for (address, sites) in calls.sorted(by: { $0.key < $1.key }) {
            try resolver.work.add(values: 1)
            if let found = shapes.typeLayout(at: address, calls: sites) { try recognize(found) }
        }
    }

    /// The pointers at the addresses that code uses as async functions and that F gives (§5.13).
    private mutating func asyncPointers(_ code: SDCode, _ records: [SDAsyncRecord]) throws {
        var provenBy: [UInt64: Set<UInt64>] = [:]
        for use in code.uses where use.by == .asyncFunction { provenBy[use.address, default: []].insert(use.from) }
        for found in records { provenBy[found.record, default: []].insert(found.from) }
        for (address, sites) in provenBy.sorted(by: { $0.key < $1.key }) {
            try resolver.work.add(values: 1)
            if let found = shapes.asyncFunctionPointer(at: address, starts: code.starts, provenBy: sites) {
                try recognize(found)
            }
        }
    }

    /// The tables of jumps (§5.12). Called once no more addresses are reached: the end of a table depends on
    /// them. What a table leads to is code, so recognizing it reaches no further data. A table that is not
    /// proven reaches nothing; one in the code has no row then.
    private mutating func jumpTables(_ code: SDCode) throws {
        guard !code.tables.isEmpty else { return }
        let branches = Dictionary(grouping: code.tables, by: \.table)
        try resolver.work.add(reached.count)
        // The cases of no table are in here yet.
        let addresses = reached.keys.sorted()
        /// Where the direct branches of the whole code lead, built when a table in the code first needs it.
        var targets: [(target: UInt64, from: UInt64)]?
        var candidates: [SDCandidate] = []
        for (table, found) in branches.sorted(by: { $0.key < $1.key }) {
            try resolver.work.add(16 + found.count)
            let first = found[0]
            let alike = found.allSatisfy {
                $0.width == first.width && $0.signed == first.signed && $0.shift == first.shift
                    && $0.anchor == first.anchor && $0.function == first.function
            }
            var candidate: SDCandidate?
            if places.strings?.range.contains(table) == true || places.reference(holding: table) != nil {
                // No table lies in the strings or a reference place; the reason is for a row there.
                tableReasons[table] = found.contains { $0.entries == nil } ? "tableExtent" : "tableUse"
                continue
            }
            if places.holding(table) == nil {
                guard let text = places.code, table >= text.address, table < text.end, alike,
                      !found.contains(where: \.lost),
                      var proven = try codeTable(table, found, code: code, next: Self.first(in: addresses, after: table))
                else { continue }
                if targets == nil { targets = try branchTargets(code) }
                if try isEntered(table, proven.end, targets!) { continue }
                proven.bounded = isListed(table, found, code)
                candidate = proven
            } else {
                if found.contains(where: { $0.entries == nil }) {
                    tableReasons[table] = "tableExtent"
                    continue
                }
                let clamped = found.contains { $0.clamped }
                let next = Self.first(in: addresses, after: table)
                // No end is looked at when the uses disagree, or outside __TEXT. Else the extent comes first.
                if alike, places.holding(table)!.inText, let count = first.entries, (0...4096).contains(count),
                   found.allSatisfy({ $0.entries == count }) {
                    let (end, overflow) = table.addingReportingOverflow(UInt64(count * first.width))
                    if overflow || next.map({ $0 < end }) == true || !clamped
                        && !shapes.isConfirmedEnd(table: table, end: end, width: UInt64(first.width), next: next) {
                        tableReasons[table] = "tableExtent"
                        continue
                    }
                    candidate = try shapes.jumpTable(first, count: count, inCode: false, code: code, &resolver.work)
                }
                if candidate == nil {
                    tableReasons[table] = "tableUse"
                    continue
                }
            }
            candidate!.clamped = found.contains { $0.clamped }
            candidate!.provenBy = found.map(\.branch).sorted()
            candidates.append(candidate!)
        }
        for candidate in try separated(candidates) { try recognize(candidate) }
    }

    /// The tables but for those with a case that leads into a table in the code, and those tables. Tables in
    /// the code that overlap count as one here.
    private mutating func separated(_ candidates: [SDCandidate]) throws -> [SDCandidate] {
        var ranges: [(low: UInt64, high: UInt64)] = []
        for candidate in candidates where places.holding(candidate.address) == nil {
            if let last = ranges.last, candidate.address < last.high {
                ranges[ranges.count - 1].high = max(last.high, candidate.end)
            } else {
                ranges.append((candidate.address, candidate.end))
            }
        }
        if ranges.isEmpty { return candidates }
        func range(_ address: UInt64) -> Int? {
            var low = 0, high = ranges.count
            while low < high {
                let middle = (low + high) / 2
                if ranges[middle].low <= address { low = middle + 1 } else { high = middle }
            }
            return low > 0 && address < ranges[low - 1].high ? low - 1 : nil
        }
        var entered = Set<Int>(), leading = Set<UInt64>()
        for candidate in candidates {
            for link in candidate.links {
                if let target = link.target, let index = range(target) {
                    entered.insert(index)
                    leading.insert(candidate.address)
                }
            }
        }
        return candidates.filter { candidate in
            let inData = places.holding(candidate.address) != nil
            let kept = !leading.contains(candidate.address)
                && (inData || !(range(candidate.address).map(entered.contains) ?? false))
            if !kept, inData { tableReasons[candidate.address] = "tableUse" }
            return kept
        }
    }

    /// Whether a table in the code starts where the function starts list a range that is not its function's.
    private func isListed(_ table: UInt64, _ found: [SDCode.TableBranch], _ code: SDCode) -> Bool {
        var low = 0, high = code.starts.count
        while low < high {
            let middle = (low + high) / 2
            if code.starts[middle] < table { low = middle + 1 } else { high = middle }
        }
        return low < code.starts.count && code.starts[low] == table && found.allSatisfy { $0.function != table }
    }

    /// A table in the code, but for the branches that lead into it. A listed one ends where the next range
    /// starts; another one is clamped and lies inside its function.
    private mutating func codeTable(_ table: UInt64, _ found: [SDCode.TableBranch], code: SDCode,
                                    next: UInt64?) throws -> SDCandidate? {
        let first = found[0]
        let count: Int
        if isListed(table, found, code) {
            let end = Self.first(in: code.starts, after: table) ?? code.codeEnd
            guard first.width == 4, end >= table, (end - table) / 4 <= 4096 else { return nil }
            count = Int((end - table) / 4)
            // A clamp gives the same number; a check can be wider, but not narrower.
            guard found.allSatisfy({ $0.clamped ? $0.entries == count : $0.entries ?? count >= count })
            else { return nil }
            // Without a clamp, a last entry that is 0 may be what fills the space up to the next start.
            if !found.contains(where: \.clamped), count > 0, image.isMapped(table, 4 * count),
               try image.word(end - 4) == 0 { return nil }
        } else {
            guard let clamp = first.entries, found.allSatisfy({ $0.clamped && $0.entries == clamp }),
                  (1...4096).contains(clamp) else { return nil }
            count = clamp
        }
        if let next, next - table < UInt64(count * first.width) { return nil }
        return try shapes.jumpTable(first, count: count, inCode: !isListed(table, found, code), code: code,
                                    &resolver.work)
    }

    /// Whether a direct branch in a word outside the table leads into it or to its start.
    private mutating func isEntered(_ table: UInt64, _ end: UInt64,
                                    _ targets: [(target: UInt64, from: UInt64)]) throws -> Bool {
        var low = 0, high = targets.count
        while low < high {
            let middle = (low + high) / 2
            if targets[middle].target < table { low = middle + 1 } else { high = middle }
        }
        while low < targets.count, targets[low].target < end {
            try resolver.work.add(1)
            if targets[low].from < table || targets[low].from >= end { return true }
            low += 1
        }
        return false
    }

    /// The first of the ascending `addresses` above `address`.
    private static func first(in addresses: [UInt64], after address: UInt64) -> UInt64? {
        var low = 0, high = addresses.count
        while low < high {
            let middle = (low + high) / 2
            if addresses[middle] <= address { low = middle + 1 } else { high = middle }
        }
        return low < addresses.count ? addresses[low] : nil
    }

    /// Where the `B`, `BL` and conditional branches of the code lead and from where, by target.
    private mutating func branchTargets(_ code: SDCode) throws -> [(target: UInt64, from: UInt64)] {
        let words = Int((code.codeEnd - code.codeAddress) / 4)
        try resolver.work.add(words)
        var found: [(target: UInt64, from: UInt64)] = []
        for index in 0..<words where code.dataWords.isEmpty || !code.dataWords[index] {
            let address = code.codeAddress + 4 * UInt64(index)
            guard let effect = ARM64Effect.decode(image.u32(file: code.codeOffset + 4 * index), at: address),
                  effect.kind == .branch || effect.kind == .call || effect.kind == .branchIf,
                  let target = effect.target else { continue }
            found.append((target, address))
        }
        return found.sorted { $0.target < $1.target }
    }

    /// Whether the file holds zero in the writable 8 bytes at `address`; nil when they are none.
    private static func zeroWord(_ image: SMImage, _ places: SDPlaces, _ address: UInt64) -> Bool? {
        guard let place = places.holding(address), place.end - address >= 8, !place.inText, address % 8 == 0,
              image.isMapped(address, 8), let low = try? image.word(address), let high = try? image.word(address + 4)
        else { return nil }
        return low == 0 && high == 0
    }

    /// Reaches and tries the descriptor of each word of `__swift5_proto` at which M reads one (§5.9). M reads
    /// a descriptor once, at the first word that leads to it.
    private mutating func conformanceRecords(_ read: [SwiftMetadataConformance]) throws {
        guard let section = image.textSection("__swift5_proto"), section.address % 4 == 0 else { return }
        var left = Dictionary(read.map { ($0.address, $0.traits) }, uniquingKeysWith: { first, _ in first })
        let image = image, places = places
        let facts = SDFillFacts(
            conformances: Set(read.map(\.address)),
            conditions: { Int(((try? image.word($0 + 12)) ?? 0) >> 8 & 0xff) },
            cacheZero: { Self.zeroWord(image, places, $0) })
        let program = program
        // Descriptors can share an instantiator: one walk for each instantiator and number of words.
        var walked: [[UInt64]: (reason: String?, rows: [[SDFact.Field]])] = [:]
        for index in 0..<(section.size / 4) {
            try resolver.work.add(values: 1)
            let word = section.address + 4 * index
            guard let target = shapes.direct(word), let traits = left.removeValue(forKey: target) else { continue }
            listed[target] = word
            try reach(target, .metadata, from: word)
            let found = try shapes.conformance(at: target, traits: traits, fill: { start, words, work in
                guard let program else { return ("notAFunction", []) }
                let key = [start, UInt64(words)]
                if let found = walked[key] { return found }
                let found = try SDAddressFlow.filled(program, start: start, words: words, facts, &work)
                walked[key] = found
                return found
            }, &resolver)
            if let found { try recognize(found) }
        }
    }

    /// The capture descriptors, walked from the start of their section (§5.2).
    private mutating func walk() throws {
        guard let section = places.captures else { return }
        walkStart = section.address
        let size = section.end - section.address
        guard section.address % 4 == 0, size <= UInt64(Int.max), image.isMapped(section.address, Int(size)) else {
            result.captures.stopped = section.address
            return
        }
        var at = section.address
        while at < section.end {
            try resolver.work.add(values: 1)
            let left = section.end - at
            var length: UInt64 = 12
            var counts: [Int] = []
            if left >= 12 {
                counts = try (0..<3).map { Int(try image.word(at + 4 * UInt64($0))) }
                length += 4 * UInt64(counts[0]) + 8 * UInt64(counts[1])
            }
            guard length <= left else {
                result.captures.stopped = at
                return
            }
            result.captures.records += 1
            try reach(at, .section, from: section.address)
            try resolver.work.add(counts[0] + 2 * counts[1])
            if let found = try shapes.descriptor(at: at, captures: counts[0], sources: counts[1], size: length,
                                                 &resolver) {
                try recognize(found)
            }
            at += length
        }
    }

    /// Keeps a record and reaches what it refers to. Names and sources are records because it refers to them.
    private mutating func recognize(_ candidate: SDCandidate) throws {
        // Dropped records count too: they are held until the overlaps are known.
        linked += candidate.links.count
        guard linked <= 2_000_000 else { throw SwiftMetadataRefusal(code: "workLimit") }
        candidates.append(candidate)
        try resolver.work.add(values: 1)
        for link in candidate.links {
            guard let target = link.target else { continue }
            try reach(target, .record, from: candidate.address)
            switch link.role {
            case "name", "captureType", "sourceType", "rootType", "valueType", "componentType", "externalArgument",
                 "requirementSubject", "requirementType", "existentialType", "typeExpression", "protocolName",
                 "globalActor":
                try refer(toName: target, from: candidate.address)
            case "witness":
                // A tagged witness is an encoded name, when one starts there.
                if link.tag == 1 { try refer(toName: target, from: candidate.address) }
            case "metadataSource":
                if sources[target] == nil, let length = try shapes.sourceLength(target, &resolver) {
                    candidates.append(.init(address: target, end: target + UInt64(length) + 1,
                                            kind: "metadataSource"))
                }
                sources[target, default: []].insert(candidate.address)
            case "uniqueCache":
                referrers[target, default: []].insert(candidate.address)
                guard tried[link.role, default: []].insert(target).inserted else { continue }
                if let found = shapes.existentialShapeCache(at: target) { try recognize(found) }
            case "onceToken", "argumentWitnesses", "genericEnvironment":
                referrers[target, default: []].insert(candidate.address)
                guard tried[link.role, default: []].insert(target).inserted else { continue }
                let found = switch link.role {
                case "onceToken": shapes.onceToken(at: target)
                case "argumentWitnesses": try shapes.argumentWitnesses(at: target, &resolver)
                default: try shapes.genericEnvironment(at: target, &resolver)
                }
                if let found { try recognize(found) }
            default: break
            }
        }
    }

    private mutating func refer(toName address: UInt64, from source: UInt64) throws {
        if names[address] == nil { try typeName(address) }
        names[address, default: []].insert(source)
    }

    private mutating func typeName(_ address: UInt64) throws {
        guard let length = try shapes.nameLength(address, &resolver) else { return }
        candidates.append(.init(address: address, end: address + UInt64(length) + 1, kind: "typeName"))
        let name = try resolver.typeRef(address)
        let scanned: SMResolver.SMScan
        do { scanned = try resolver.scan(address) } catch is SMDeclined { return }
        var rows: [SwiftStaticData.Reference] = []
        for (reference, found) in zip(scanned.references, name.references) {
            var row = SwiftStaticData.Reference(record: address, offset: reference.address - address, role: "symbolic")
            row.control = Int(reference.control)
            row.address = found.address
            row.symbol = found.symbol
            row.declined = found.declined
            row.targetKind = found.kind.map(Self.targetKind)
            if found.form == "indirect" {
                row.indirect = true
                let word = Int32(bitPattern: try image.word(reference.address))
                row.slot = try? SMImage.add(reference.address, Int(word))
            }
            // M declines a unique shape; here it leads to the target of its word.
            if reference.control == 0x0a, let target = shapes.direct(reference.address), image.isMapped(target, 1) {
                row.address = target
                row.targetKind = "data"
                row.declined = nil
            }
            // So it does the function that gives the witness table of an associated conformance.
            if reference.control == 0x07, let target = shapes.direct(reference.address), shapes.isCode(target) {
                row.address = target
                row.targetKind = "code"
                row.declined = nil
            }
            if let target = row.address { try reach(target, .record, from: address) }
            let target: UInt64? = switch reference.control {
            case 0x0a, 0x0b: shapes.direct(reference.address)
            case 0x0c: row.declined == nil ? row.address : nil
            default: nil
            }
            if let target {
                referrers[target, default: []].insert(address)
                if triedSymbolic[reference.control, default: []].insert(target).inserted {
                    symbolicTargets.append((target, reference.control))
                }
            }
            rows.append(row)
        }
        symbolics[address] = (name, rows)
    }

    private static func targetKind(_ kind: String) -> String {
        switch kind {
        case "class", "struct", "enum", "nominal": "typeDescriptor"
        case "protocol": "protocolDescriptor"
        case "opaqueType": "opaqueTypeDescriptor"
        case "accessor": "code"
        default: "data"
        }
    }

    /// The cells that lookups name: eight zero bytes that every lookup uses for one recognized reference.
    private mutating func cells(_ lookups: Set<SDCode.Lookup>) throws {
        let references = Set(candidates.filter { $0.kind == "typeNameReference" }.map(\.address))
        for (cell, found) in Dictionary(grouping: lookups, by: \.cell) {
            let used = Set(found.map(\.reference))
            guard used.count == 1, references.contains(used.first!), shapes.isZeroCell(cell) else { continue }
            candidates.append(.init(address: cell, end: cell + 8, kind: "typeNameCell"))
        }
    }

    private mutating func rows(_ code: SDCode) throws {
        let lookups = code.lookups
        candidates.sort { ($0.address, $0.kind) < ($1.address, $1.kind) }
        var dropped = SDOverlap.overlapping(candidates)
        // An address that both control bytes of a shape lead to is two kinds, whichever of them fits.
        let both = (triedSymbolic[0x0a] ?? []).intersection(triedSymbolic[0x0b] ?? [])
        for (index, candidate) in candidates.enumerated()
        where candidate.kind.hasSuffix("xistentialShape") && both.contains(candidate.address) {
            dropped[index] = true
        }
        var proven = zip(candidates, dropped).filter { !$0.1 }.map(\.0)
        let overlapped = Set(zip(candidates, dropped).filter { $0.1 }.map(\.0.address))
        let byCell = Dictionary(grouping: lookups, by: \.cell)
        // A cell needs its reference to be proven, so one whose reference was dropped is not.
        let references = Set(proven.filter { $0.kind == "typeNameReference" }.map(\.address))
        proven.removeAll { $0.kind == "typeNameCell" && !references.contains(byCell[$0.address]!.first!.reference) }

        // Each reached address goes to the record that covers it, or to a row of its own.
        var uses = [[SwiftStaticData.Use]](repeating: [], count: proven.count)
        var unknown: [UInt64] = []
        for (address, found) in reached {
            var low = 0, high = proven.count
            while low < high {
                let middle = (low + high) / 2
                if proven[middle].address <= address { low = middle + 1 } else { high = middle }
            }
            if places.strings?.range.contains(address) == true {
                // A literal lists the uses of its own start alone, and nothing covers another address.
                if low > 0, proven[low - 1].address == address, proven[low - 1].kind == "stringLiteral" {
                    uses[low - 1] += found
                } else if literalsTried.contains(address) {
                    unknown.append(address)
                } else {
                    result.elsewhere.other += 1
                }
            } else if low > 0, address < proven[low - 1].end {
                let offset = address - proven[low - 1].address
                uses[low - 1] += found.map { var use = $0; use.offset = offset; return use }
            } else if places.holding(address) != nil {
                unknown.append(address)
            } else if let place = places.reference(holding: address) {
                if place.section == .offsets { result.elsewhere.other += 1 } else { unknown.append(address) }
            } else if let text = places.code, address >= text.address, address < text.end {
                result.elsewhere.code += 1
            } else {
                result.elsewhere.other += 1
            }
        }

        // The kinds that a symbolic reference takes from the record it leads to.
        var symbolicKinds: [UInt64: String] = [:]
        for candidate in proven {
            switch candidate.kind {
            case "existentialShape", "nonUniqueExistentialShape", "objcProtocolReference":
                symbolicKinds[candidate.address] = candidate.kind
            default: break
            }
        }

        for (index, candidate) in proven.enumerated() {
            // Only a jump table can lie in the code.
            let place = places.holding(candidate.address) ?? places.reference(holding: candidate.address)?.place
            let strings = candidate.kind == "stringLiteral" ? places.strings : nil
            var row = SwiftStaticData.Record(
                address: candidate.address, state: "proven", end: candidate.end, kind: candidate.kind,
                section: strings.map { _ in SDPlaces.stringsName } ?? place?.name ?? "__TEXT,__text",
                writable: strings?.writable ?? place?.writable ?? places.codeWritable)
            row.uses = uses[index].sorted(by: SwiftStaticData.Use.precedes)
            switch candidate.kind {
            case "typeNameReference", "selfNamedTypeCell":
                row.provenBy = candidate.links.compactMap(\.target)
            case "typeNameCell":
                let found = byCell[candidate.address]!
                row.lookup = found[0].reference
                row.provenBy = Set(found.map(\.site) + [found[0].reference]).sorted()
            case "captureDescriptor":
                row.provenBy = [walkStart]
                row.captures = Int(try image.word(candidate.address))
                row.sources = Int(try image.word(candidate.address + 4))
                row.bindings = Int(try image.word(candidate.address + 8))
                result.captures.proven += 1
            case "typeName":
                row.provenBy = names[candidate.address]!.sorted()
                row.name = symbolics[candidate.address]?.name
                result.references += (symbolics[candidate.address]?.rows ?? []).map { found in
                    var row = found
                    if let kind = row.address.flatMap({ symbolicKinds[$0] }) { row.targetKind = kind }
                    return row
                }
            case "keyPathPattern":
                row.provenBy = Set(candidate.links.filter { $0.role == "rootType" || $0.role == "valueType" }
                    .compactMap(\.target)).sorted()
                row.components = candidate.components
            case "keyPathOnceToken", "keyPathArgumentWitnesses", "genericEnvironment", "existentialShape",
                 "nonUniqueExistentialShape", "existentialShapeCache", "objcProtocolReference":
                row.provenBy = referrers[candidate.address]!.sorted()
                row.flags = candidate.flags
                row.signatures = candidate.signatures
                row.parameters = candidate.parameters
                row.requirements = candidate.requirements
            case "conformanceDescriptor":
                row.provenBy = [listed[candidate.address]!]
                row.requirements = candidate.requirements
                row.traits = candidate.traits
                row.packs = candidate.packs
                row.witnesses = candidate.witnesses
                row.instantiation = candidate.instantiation
            case "boxMetadata":
                let point = candidate.address + 16
                let descriptor = candidate.links.first { $0.role == "captureDescriptor" }?.target
                row.provenBy = descriptor.map { [$0] } ?? (allocated[point] ?? []).sorted()
                row.addressPoint = point
                row.firstCapture = Int(try image.word(candidate.address + 24))
            case "selectorReference", "classReference", "protocolReference":
                row.provenBy = candidate.provenBy
                row.selector = candidate.selector
            case "stringLiteral":
                let by = Set([SDUse.largeString, .literalCall, .literalSlot].map(\.rawValue))
                row.provenBy = Set(row.uses.filter { by.contains($0.by) }.map(\.from)).sorted()
                row.size = candidate.size
                row.ascii = candidate.ascii
            case "jumpTable", "asyncFunctionPointer":
                row.provenBy = candidate.provenBy
                row.count = candidate.count
                row.stride = candidate.stride
                row.anchor = candidate.anchor
                row.shift = candidate.shift
                row.signed = candidate.signed
                row.clamped = candidate.clamped
                row.bounded = candidate.bounded
                row.contextSize = candidate.contextSize
            case "staticArray", "staticArrayHeader", "staticObjectHeader", "typeLayout":
                row.provenBy = candidate.provenBy
                row.addressPoint = candidate.addressPoint
                row.count = candidate.count
                row.stride = candidate.stride
                row.element = candidate.element
                row.size = candidate.size
                row.flags = candidate.flags
                row.extraInhabitants = candidate.extraInhabitants
            default:
                row.provenBy = sources[candidate.address]!.sorted()
                let start = try image.offset(candidate.address, Int(candidate.end - candidate.address))
                row.text = String(decoding: image.bytes[start..<(start + Int(candidate.end - candidate.address) - 1)],
                                  as: UTF8.self)
            }
            for link in candidate.links {
                var reference = SwiftStaticData.Reference(record: candidate.address, offset: link.offset,
                                                          role: link.role)
                reference.width = link.width
                reference.form = link.form
                reference.indirect = link.indirect
                reference.tag = link.tag
                reference.slot = link.slot
                reference.address = link.target
                reference.symbol = link.symbol
                reference.declined = link.declined
                if candidate.kind == "keyPathArgumentWitnesses" {
                    reference.targetKind = "code"
                } else if let target = link.target {
                    let byRole: String = switch link.role {
                    case "propertyDescriptor": link.role
                    case "requirementProtocol": link.tag == 2 ? "data" : "protocolDescriptor"
                    default: shapes.isCode(target) ? "code" : "data"
                    }
                    reference.targetKind = link.targetKind ?? byRole
                }
                result.references.append(reference)
            }
            result.counts.proven[candidate.kind, default: 0] += 1
            result.records.append(row)
        }

        for address in unknown {
            let row: (section: String, writable: Bool)
            if let strings = places.strings, strings.range.contains(address) {
                row = (SDPlaces.stringsName, strings.writable)
            } else {
                let place = (places.holding(address) ?? places.reference(holding: address)?.place)!
                row = (place.name, place.writable)
            }
            var record = SwiftStaticData.Record(address: address, state: "unknown", section: row.section,
                                                writable: row.writable)
            record.uses = reached[address]!.sorted(by: SwiftStaticData.Use.precedes)
            record.reason = reason(address, overlapped: overlapped.contains(address), lookups: byCell[address] ?? [],
                                   references: references)
            result.counts.unknown[record.reason!, default: 0] += 1
            result.records.append(record)
        }
        result.records.sort { $0.address < $1.address }
        result.references.sort { ($0.record, $0.offset) < ($1.record, $1.offset) }

        for place in places.all.sorted(by: { $0.address < $1.address }) {
            var at = place.address
            func gap(to end: UInt64) {
                guard end > at else { return }
                result.unclaimed.append(.init(address: at, end: end, section: place.name, writable: place.writable))
                result.counts.unclaimedBytes += end - at
            }
            var low = 0, high = proven.count
            while low < high {
                let middle = (low + high) / 2
                if proven[middle].address < place.address { low = middle + 1 } else { high = middle }
            }
            while low < proven.count, proven[low].address < place.end {
                gap(to: proven[low].address)
                at = proven[low].end
                low += 1
            }
            gap(to: place.end)
        }
        result.importedLayouts = code.imported.sorted { ($0.from, $0.register, $0.slot) < ($1.from, $1.register, $1.slot) }
            .map { .init(from: $0.from, register: $0.register, slot: $0.slot, symbol: symbols[$0.slot]!) }
        result.counts.references = result.references.count
        result.counts.unclaimed = result.unclaimed.count
    }

    /// Why a reached address has no record: the first reason of §6.1 that applies.
    private func reason(_ address: UInt64, overlapped: Bool, lookups: [SDCode.Lookup],
                        references: Set<UInt64>) -> String {
        if overlapped { return "overlap" }
        let rest = resolver.pointers.declined == nil ? "notRecognized" : "pointersNotRead"
        let text = literalsTried.contains(address) ? "literalText" : nil
        guard let first = lookups.first else { return tableReasons[address] ?? text ?? rest }
        if !shapes.isZeroCell(address) { return "cellNotZero" }
        if lookups.contains(where: { $0.reference != first.reference }) { return "lookupsDisagree" }
        if let found = tableReasons[address] ?? text { return found }
        return references.contains(first.reference) ? rest : "lookupReference"
    }
}
