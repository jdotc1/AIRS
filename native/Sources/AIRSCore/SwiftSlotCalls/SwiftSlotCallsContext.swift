/// §8.1, `contextKeepsTables`: which part of an async function leads to which, the slots of the context that go
/// from part to part, and the rows that they give.

/// The parts of the async functions, by the number of their function.
private struct SCParts {
    var entries = Set<Int>()
    var returns = Set<Int>()
    var all: [Int] = []
    var leads: [Int: Set<Int>] = [:]
    /// The parts that start with no slot: the entry parts and those whose ways in are not known.
    var bare = Set<Int>()
}

extension SCBuilding {
    /// The starts of F's three lists of async parts.
    func partStarts() -> [[UInt64]] {
        [functions.asyncEntries, functions.asyncReturns, functions.asyncContinuations]
            .map { $0.compactMap(\.function.function) }
    }

    /// The uses of the code, of any kind, of the address of the start of a part. `stateSums` adds the words with an
    /// `ADR` or an `ADRP` and an `ADD`.
    func usesOfParts(_ uses: Set<SDCode.Use>) throws -> [SCPartWord] {
        let starts = Set(partStarts().joined())
        return uses.filter { starts.contains($0.address) }.map { SCPartWord(address: $0.address, from: $0.from) }
    }

    /// The most parts that are joined.
    private static var mostParts: Int { 64 }

    /// The number of the function that holds `address`.
    private static func holder(_ address: UInt64, _ ground: SCGround) -> Int? {
        var low = 0, high = ground.program.starts.count
        while low < high {
            let middle = (low + high) / 2
            if ground.program.starts[middle] <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && address < ground.end ? low - 1 : nil
    }

    /// The parts and what leads to what; nil when a function is in two of F's lists.
    private mutating func parts(_ ground: SCGround, _ pointers: [(slot: UInt64, target: UInt64)],
                                _ opened: Set<UInt64>) throws -> SCParts? {
        let program = ground.program
        var lists: [Set<Int>] = []
        for starts in partStarts() {
            try resolver.work.add(values: starts.count)
            var found = Set<Int>()
            for start in starts {
                if let index = Self.holder(start, ground), program.starts[index] == start { found.insert(index) }
            }
            lists.append(found)
        }
        let entries = lists[0], returns = lists[1], continuations = lists[2]
        if !entries.isDisjoint(with: returns) || !entries.isDisjoint(with: continuations)
            || !returns.isDisjoint(with: continuations) { return nil }
        var parts = SCParts()
        parts.entries = entries
        parts.returns = returns
        let all = entries.union(returns).union(continuations)
        parts.all = all.sorted()
        parts.bare = entries.union(enteredFunctions.intersection(all))
        if all.isEmpty { return parts }
        var numbers: [UInt64: Int] = [:]
        for index in all { numbers[program.starts[index]] = index }
        // A pointer that is not read can lead to any part.
        if !entriesReadable { parts.bare = all }
        for pointer in pointers {
            try resolver.work.add(values: 1)
            if let index = numbers[pointer.target] { parts.bare.insert(index) }
        }
        // The words that form the anchor or the table of a part's own jumps state nothing (§3, *closed inside*).
        var silent: [Int: Set<UInt64>] = [:]
        for use in partWords {
            try resolver.work.add(values: 1)
            guard let to = numbers[use.address] else { continue }
            if silent[to] == nil {
                let body = program.body(to)
                var words = Set<UInt64>()
                for position in body.instructions.indices {
                    let address = body.address(position)
                    if tableJumps[address] == nil && !opened.contains(address) { continue }
                    try resolver.work.add(values: body.instructions.count)
                    SCFormingWords.add(body, address, to: &words)
                }
                silent[to] = words
            }
            if silent[to]!.contains(use.from) { continue }
            guard let from = Self.holder(use.from, ground), all.contains(from) else { parts.bare.insert(to); continue }
            parts.leads[from, default: []].insert(to)
        }
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            for instruction in body.instructions where !instruction.isData {
                guard let effect = instruction.effect,
                      effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
                      let target = effect.target, let to = numbers[target] else { continue }
                if effect.kind != .call && all.contains(index) { parts.leads[index, default: []].insert(to) }
                else { parts.bare.insert(to) }
            }
        }
        try noteOutside(ground, numbers, &parts)
        return parts
    }

    /// A branch in code of no function, or an address that it states, leaves the ways into its part not known: each
    /// `ADR` there, and each `ADRP` there with each 64-bit `ADD` of an immediate there.
    private mutating func noteOutside(_ ground: SCGround, _ numbers: [UInt64: Int], _ parts: inout SCParts) throws {
        var named = Set<UInt64>(), pages = Set<UInt64>(), immediates = Set<UInt64>()
        try codeWords(ground.program, ground.end, ground.data) { word, address, inside in
            guard !inside, let effect = ARM64Effect.decode(word, at: address) else { return }
            if let target = effect.target, effect.kind == .branch || effect.kind == .branchIf { named.insert(target) }
            if word & 0x1f00_0000 == 0x1000_0000, let value = effect.value {
                if word >> 31 != 0 { pages.insert(value) } else { named.insert(value) }
            }
            if word & 0xffc0_0000 == 0x9100_0000 { immediates.insert(UInt64(word >> 10 & 0xfff)) }
        }
        let (pairs, overflow) = pages.count.multipliedReportingOverflow(by: immediates.count)
        try resolver.work.add(values: overflow ? 1 << 30 : pairs + named.count)
        for page in pages { for immediate in immediates { named.insert(page &+ immediate) } }
        for address in named { if let part = numbers[address] { parts.bare.insert(part) } }
    }

    /// The parts that are joined by *leads to*, in either direction and not over a way into an entry part, each
    /// group ascending.
    private mutating func groups(_ parts: SCParts) throws -> [[Int]] {
        var joined: [Int: [Int]] = [:]
        for (from, targets) in parts.leads {
            try resolver.work.add(values: targets.count)
            for to in targets where !parts.entries.contains(to) {
                joined[from, default: []].append(to)
                joined[to, default: []].append(from)
            }
        }
        var seen = Set<Int>()
        var found: [[Int]] = []
        for first in parts.all where !seen.contains(first) {
            var group = [first], next = 0
            seen.insert(first)
            while next < group.count {
                for other in joined[group[next]] ?? [] where seen.insert(other).inserted { group.append(other) }
                next += 1
            }
            found.append(group.sorted())
        }
        return found
    }

    /// The sites of the wanted rows of one group, each with its function, as the reading gives them; `flow` keeps
    /// the terms. None when no slot is ever set or a limit of the group is passed.
    private mutating func readGroup(_ group: [Int], _ parts: SCParts, _ strict: Set<Int>, _ ground: SCGround,
                                    _ flow: inout SCFlow, wanted: Set<UInt64>) throws -> [(Int, SCSite)] {
        var shared = SCContextReading()
        var sites: [Int: [SCSite]] = [:]
        var held: [Int: SCContextReading] = [:]

        func read(_ index: Int, _ start: SCContextSlots, _ building: inout SCBuilding,
                  _ flow: inout SCFlow) throws -> SCContextSlots? {
            var reading = SCContextReading()
            reading.returnPart = parts.returns.contains(index)
            reading.start = start
            reading.handed = shared.handed
            reading.stored = shared.stored
            flow.context = reading
            var found = try flow.function(index, strict: strict.contains(index), &building.resolver)
            var out = flow.context!
            var jumps = Set<UInt64>(), returns = Set<UInt64>()
            for position in found.indices where found[position].isJump {
                let site = found[position]
                if site.form == "br", building.tableJumps[site.address] != nil
                    || flow.openSwitches.contains(site.address) { continue }
                building.findAsync(&found[position], ground.asyncPointers, flow)
                if found[position].asyncReturn { returns.insert(site.address) }
                else { jumps.insert(site.address) }
            }
            // An async return is a way out for what goes out, and for no slot that goes on.
            out.ways.removeAll { $0.jump && !jumps.contains($0.at) && !returns.contains($0.at) }
            for way in out.ways { out.handed.formUnion(way.handed) }
            out.ways.removeAll { returns.contains($0.at) }
            sites[index] = found.filter { wanted.contains($0.address) }
            held[index] = out
            var met: SCContextSlots?
            for way in out.ways {
                try building.resolver.work.add(values: 1 + way.slots.slots.count)
                if met == nil { met = way.slots } else { _ = met!.meet(way.slots, &flow.reloads, &flow.terms) }
            }
            // The loads of a slot that `asyncContext` lists are those of the part of the site.
            if met != nil {
                for position in met!.slots.indices { met!.slots[position].value.kept = SIMD4<Int32>() }
            }
            return met
        }

        // The context addresses that go out do not hang on what the slots hold.
        var kept = false
        for index in group {
            _ = try read(index, SCContextSlots(), &self, &flow)
            let out = held[index]!
            shared.handed.formUnion(out.handed)
            shared.stored.formUnion(out.stored)
            kept = kept || out.kept
            if out.limited { return [] }
        }
        if !kept { return [] }

        var starts: [Int: SCContextSlots] = [:]
        var done = Set<Int>()
        // A part is reached when its ways in are not known (an entry part's are not asked), or when a reached part
        // leads to it. One that is not reached starts with no slot, whatever leads to it.
        var reached = Set(group.filter { parts.bare.contains($0) })
        var from = Array(reached)
        while let index = from.popLast() {
            try resolver.work.add(values: 1 + (parts.leads[index]?.count ?? 0))
            for to in parts.leads[index] ?? [] where reached.insert(to).inserted { from.append(to) }
        }
        var pending = group.filter { parts.bare.contains($0) || !reached.contains($0) }
        for index in pending { starts[index] = SCContextSlots() }
        var waiting = Set(pending)
        while true {
            while let index = pending.popLast() {
                waiting.remove(index)
                done.insert(index)
                let out = try read(index, starts[index] ?? SCContextSlots(), &self, &flow)
                if held[index]!.limited { return [] }
                guard let out else { continue }
                for to in (parts.leads[index] ?? []).sorted() where !parts.bare.contains(to) && reached.contains(to) {
                    try resolver.work.add(values: 1 + out.slots.count)
                    if var start = starts[to] {
                        if !start.meet(out, &flow.reloads, &flow.terms) { continue }
                        starts[to] = start
                    } else {
                        starts[to] = out
                    }
                    if waiting.insert(to).inserted { pending.append(to) }
                }
            }
            guard let next = group.first(where: { !done.contains($0) }) else { break }
            // First the parts that lead nowhere back: those that no part leads to.
            let first = group.first { index in
                !done.contains(index) && !group.contains { parts.leads[$0]?.contains(index) ?? false }
            } ?? next
            if starts[first] == nil { starts[first] = SCContextSlots() }
            waiting.insert(first)
            pending.append(first)
        }
        return group.flatMap { index in (sites[index] ?? []).map { (index, $0) } }
    }

    /// §8.1: beside each unknown row of a part that no other assumption gives a `likely`, what it states when the
    /// tables in the context are kept. A limit met here gives nil.
    mutating func contextLikely(_ reads: [SCRead], _ strict: Set<Int>, _ ground: SCGround,
                                _ pointers: [(slot: UInt64, target: UInt64)],
                                _ flow: SCFlow) throws -> [SCLikely]? {
        var positions: [UInt64: Int] = [:]
        for (position, row) in result.calls.enumerated()
        where row.state == "unknown" && row.likely == nil && (row.reason == "untracked" || row.reason == "untypedTable") {
            positions[row.address] = position
        }
        if positions.isEmpty { return [] }
        let wanted = Set(positions.keys)
        var other = self, again = flow
        other.resolver.work = SMWork()
        other.transparentSites = [:]
        var found: [SCLikely] = []
        do {
            guard let parts = try other.parts(ground, pointers, flow.openSwitches) else { return [] }
            for group in try other.groups(parts) where group.count <= Self.mostParts {
                // Only the groups with a wanted row are read.
                let asked = try group.contains { index in
                    try other.resolver.work.add(values: reads[index].sites.count)
                    return reads[index].sites.contains { wanted.contains($0.address) }
                }
                if !asked { continue }
                for (index, site) in try other.readGroup(group, parts, strict, ground, &again, wanted: wanted) {
                    guard let position = positions[site.address] else { continue }
                    let start = ground.program.starts[index]
                    let given = try other.row(site, start, open: again.openSwitches.contains(site.address),
                                              reads[index].uses, tablesOnly: true, &again)
                    // The `likely` has loads of its own, which can lie in other parts.
                    let apart: Set = ["state", "reason", "refusal", "conventionReason", "loads"]
                    guard given.state == "proven", given.table == "valueWitness",
                          var likely = SwiftLikely(beside: result.calls[position].json, given.json, apart: apart,
                                                   assumption: SwiftLikely.contextAssumption)
                    else { continue }
                    var loads: [(load: UInt64, slot: Int64, value: String)] = []
                    for (lane, value) in ["target", "table"].enumerated() {
                        for reload in again.reloads.members(site.target.kept[lane]) {
                            loads.append((reload.load, reload.slot, value))
                        }
                    }
                    // A row that no load from a slot gave is not of this assumption.
                    if loads.isEmpty { continue }
                    loads.sort { ($0.load, $0.slot, $0.value) < ($1.load, $1.slot, $1.value) }
                    try other.resolver.work.add(values: loads.count)
                    likely.add("asyncContext", .list(loads) {
                        .fields([("slot", SwiftSlotCalls.signed($0.slot)),
                                 ("load", .string("0x" + String($0.load, radix: 16))), ("value", .string($0.value))])
                    })
                    if given.baseSymbol != nil { likely.add("importedAccessor", .bool(true)) }
                    found.append((position, likely))
                }
            }
        } catch is SwiftMetadataRefusal {
            return nil
        }
        return found.sorted { $0.row < $1.row }
    }
}
