/// §8.1, `contextKeepsTables`: which part of an async function leads to which, the slots of the context that go
/// from part to part, and the rows that they give.

/// The parts of the async functions, by the number of their function.
private struct SCParts {
    var returns = Set<Int>()
    var all: [Int] = []
    var leads: [Int: Set<Int>] = [:]
    /// The parts that start with no slot: the entry parts and those whose ways in are not known.
    var bare = Set<Int>()
}

extension SCBuilding {
    /// The starts of F's three lists of async parts.
    private func partStarts() -> [[UInt64]] {
        [functions.asyncEntries, functions.asyncReturns, functions.asyncContinuations]
            .map { $0.compactMap(\.function.function) }
    }

    /// The uses of the code that give the address of the start of a part.
    func usesOfParts(_ uses: Set<SDCode.Use>) throws -> [SDCode.Use] {
        let starts = Set(partStarts().joined())
        return uses.filter { ($0.by == .formed || $0.by == .moved) && starts.contains($0.address) }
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
    private mutating func parts(_ ground: SCGround, _ pointers: [(slot: UInt64, target: UInt64)]) throws -> SCParts? {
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
        for use in partUses {
            try resolver.work.add(values: 1)
            guard let to = numbers[use.address] else { continue }
            guard let from = Self.holder(use.from, ground), all.contains(from) else { parts.bare.insert(to); continue }
            if !entries.contains(to) { parts.leads[from, default: []].insert(to) }
        }
        for index in program.starts.indices {
            let body = program.body(index)
            try resolver.work.add(body.instructions.count)
            for instruction in body.instructions where !instruction.isData {
                guard let effect = instruction.effect, effect.kind == .branch || effect.kind == .branchIf,
                      let target = effect.target, let to = numbers[target] else { continue }
                if all.contains(index) { parts.leads[index, default: []].insert(to) }
                else { parts.bare.insert(to) }
            }
        }
        return parts
    }

    /// The parts that are joined by *leads to*, in either direction, each group ascending.
    private mutating func groups(_ parts: SCParts) throws -> [[Int]] {
        var joined: [Int: [Int]] = [:]
        for (from, targets) in parts.leads {
            try resolver.work.add(values: targets.count)
            for to in targets {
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
            var jumps = Set<UInt64>()
            for position in found.indices where found[position].isJump {
                let site = found[position]
                if site.form == "br", building.tableJumps[site.address] != nil
                    || flow.openSwitches.contains(site.address) { continue }
                building.findAsync(&found[position], ground.asyncPointers, flow)
                if !found[position].asyncReturn { jumps.insert(site.address) }
            }
            out.ways.removeAll { $0.jump && !jumps.contains($0.at) }
            for way in out.ways { out.handed.formUnion(way.handed) }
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
        var pending = group.filter { parts.bare.contains($0) }
        for index in pending { starts[index] = SCContextSlots() }
        var waiting = Set(pending)
        while true {
            while let index = pending.popLast() {
                waiting.remove(index)
                done.insert(index)
                let out = try read(index, starts[index] ?? SCContextSlots(), &self, &flow)
                if held[index]!.limited { return [] }
                guard let out else { continue }
                for to in (parts.leads[index] ?? []).sorted() where !parts.bare.contains(to) {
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
            guard let parts = try other.parts(ground, pointers) else { return [] }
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
                    // The loads of this reading can lie in other parts, and stand here when they differ.
                    var apart: Set = ["state", "reason", "refusal", "conventionReason"]
                    if given.loads != result.calls[position].loads { apart.insert("loads") }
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
