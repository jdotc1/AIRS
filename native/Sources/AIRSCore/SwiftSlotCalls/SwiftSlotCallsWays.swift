/// §5.5, ways into a shared call: a row of which nothing is known where paths meet is worked out once for each
/// way into that place. No flow and no fact of the finished run changes.

/// The place in front of a block: the blocks with an edge to the block `M` where paths meet, and the chain of
/// blocks from `M` through that block, which each have one block with an edge to them, to the end of `tail`.
private struct SCMeeting {
    let ways: [Int]
    let chain: [Int]

    init?(_ graph: SCGraph, from last: Int, before tail: [Int]) {
        // Two edges from one block are one way.
        var before = [[Int]](repeating: [], count: graph.successors.count)
        for (from, next) in graph.successors.enumerated() {
            for to in next where before[to].last != from { before[to].append(from) }
        }
        var block = last
        var back = [block], seen = Set(tail)
        guard seen.insert(block).inserted, tail.count < 12 else { return nil }
        while before[block].count == 1 {
            block = before[block][0]
            guard seen.insert(block).inserted, tail.count + back.count < 12 else { return nil }
            back.append(block)
        }
        guard (2...16).contains(before[block].count), !seen.contains(0) else { return nil }
        var reached: Set<Int> = [0], waiting = [0]
        while let at = waiting.popLast() {
            for to in graph.successors[at] where reached.insert(to).inserted { waiting.append(to) }
        }
        ways = before[block]
        chain = back.reversed() + tail
        guard chain.allSatisfy(reached.contains), ways.allSatisfy(reached.contains) else { return nil }
    }

    /// The words that finding the place reads.
    static func cost(_ graph: SCGraph) -> Int {
        graph.successors.reduce(1) { $0 + 1 + $1.count }
    }
}

extension SCBuilding {
    /// Proves the rows that are proven on every way into them. Its work counts from 0; over a limit, of the work
    /// or of the document, every row stays as it was.
    mutating func stateWays(_ reads: [SCRead], _ strict: Set<Int>, _ ground: SCGround,
                            _ pointers: [(slot: UInt64, target: UInt64)], _ flow: SCFlow) throws {
        // A row whose `v` is joined counts as untracked here, whatever else it says.
        let wanted = result.calls.indices.filter { Self.isUntracked(result.calls[$0]) }
        // With pointers that are not all read, something that the flow does not see could enter.
        if wanted.isEmpty || !entriesReadable { return }
        var other = self, again = flow
        again.program.asked = SDAsked()
        again.keepsStates = true
        again.readsSigned = false
        other.resolver.work = SMWork()
        other.transparentSites = [:]
        other.refused = SCRefusalContext()
        other.bases = nil
        let found: [(position: Int, row: SwiftSlotCalls.Call)]
        do {
            found = try other.provenByWays(wanted, reads, strict, ground, pointers, &again)
        } catch is SwiftMetadataRefusal {
            return
        }
        if found.isEmpty { return }
        let before = result
        for (position, row) in found {
            if result.calls[position].likely != nil { result.counts.likely -= 1 }
            result.calls[position] = row
        }
        let likely = result.counts.likely
        result.counts = SwiftSlotCalls.Counts()
        result.counts.sites = before.counts.sites
        result.counts.outsideFunctions = before.counts.outsideFunctions
        result.counts.likely = likely
        count()
        result.counts.ways = found.count
        var items = 0, strings = 0
        result.json.measure(items: &items, strings: &strings)
        if items > SMBudget.items || strings > SMBudget.strings { result = before }
    }

    /// The rows at the positions of `wanted`, ascending, that become proven.
    private mutating func provenByWays(_ wanted: [Int], _ reads: [SCRead], _ strict: Set<Int>, _ ground: SCGround,
                                       _ pointers: [(slot: UInt64, target: UInt64)],
                                       _ flow: inout SCFlow) throws -> [(position: Int, row: SwiftSlotCalls.Call)] {
        let program = ground.program
        let entered = try wordsInto(program, ground, pointers)
        var found: [(position: Int, row: SwiftSlotCalls.Call)] = []
        /// The function that was read again last.
        var current: Int?
        for position in wanted {
            let old = result.calls[position]
            guard let index = program.function(at: old.function) else { continue }
            let start = program.starts[index]
            let next = index + 1 < program.starts.count ? program.starts[index + 1] : ground.end
            var low = 0, high = entered.count
            while low < high {
                let middle = (low + high) / 2
                if entered[middle] <= start { low = middle + 1 } else { high = middle }
            }
            if low < entered.count && entered[low] < next { continue }
            let graph = reads[index].uses.graph
            guard let at = program.body(index).index(of: old.address) else { continue }
            try resolver.work.add(values: SCMeeting.cost(graph))
            guard let meeting = SCMeeting(graph, from: graph.block(at: at), before: []) else { continue }
            if current != index {
                try Task.checkCancellation()
                _ = try flow.function(index, strict: strict.contains(index), &resolver)
                current = index
            }
            var rows: [(at: UInt64, then: [UInt64], row: SwiftSlotCalls.Call)] = []
            /// The ways in the order in which they are read, those that others took the place of included; and
            /// the number of those that remain.
            var pending = meeting.ways.map { (way: $0, chain: meeting.chain, then: [Int]()) }
            var remaining = pending.count, read = 0
            func last(_ block: Int) -> UInt64 { program.body(index).address(graph.end(of: block) - 1) }
            while read < pending.count {
                let (way, chain, behind) = pending[read]
                read += 1
                guard var site = try flow.site(at: old.address, from: way, through: chain, &resolver)
                else { break }
                let open = flow.openSwitches.contains(site.address)
                if site.isJump && !open { findAsync(&site, ground.asyncPointers, flow) }
                let row = try row(site, start, open: open, reads[index].uses, &flow)
                if row.state == "proven" && !Self.isJoined(row) {
                    rows.append((last(way), behind.map(last), row))
                    continue
                }
                // Ways behind a way: one of which nothing is known is looked at from further back.
                guard Self.isUntracked(row) else { break }
                try resolver.work.add(values: SCMeeting.cost(graph))
                guard let further = SCMeeting(graph, from: way, before: chain),
                      remaining - 1 + further.ways.count <= 16 else { break }
                remaining += further.ways.count - 1
                pending += further.ways.map { (way: $0, chain: further.chain, then: [way] + behind) }
            }
            // By the address of the way, then by those that it took the place of.
            rows.sort { $0.at != $1.at ? $0.at < $1.at : $0.then.lexicographicallyPrecedes($1.then) }
            if rows.count == remaining, let row = Self.joined(old, rows) {
                found.append((position, row))
            }
        }
        return found
    }

    /// Whether the row's `v` is joined (§3): its loads then list more than one address for one of them.
    private static func isJoined(_ row: SwiftSlotCalls.Call) -> Bool { row.loads.contains { !$0.also.isEmpty } }

    private static func isUntracked(_ row: SwiftSlotCalls.Call) -> Bool {
        row.state == "unknown" && row.reason == "untracked" || isJoined(row)
    }

    /// The addresses of the functions that a pointer slot, or a signed word outside the code words taken from its
    /// own address, leads to, ascending.
    private mutating func wordsInto(_ program: SDProgram, _ ground: SCGround,
                                    _ pointers: [(slot: UInt64, target: UInt64)]) throws -> [UInt64] {
        guard let first = program.starts.first else { return [] }
        var targets = Set<UInt64>()
        try resolver.work.add(values: pointers.count)
        for pointer in pointers where pointer.target > first && pointer.target < ground.end {
            targets.insert(pointer.target)
        }
        try signedWords(ground.data, but: [], fromBase: false, behind: true) { _, target in
            if target > first && target < ground.end { targets.insert(target) }
        }
        try resolver.work.add(values: targets.count)
        return targets.sorted()
    }

    /// The row of what is proven on every way, each with the row of that way, ascending by the address of the
    /// way and then by `then`; nil when the ways do not call through one table in one way.
    static func joined(_ old: SwiftSlotCalls.Call,
                               _ ways: [(at: UInt64, then: [UInt64], row: SwiftSlotCalls.Call)])
        -> SwiftSlotCalls.Call? {
        let rows = ways.map(\.row)
        let first = rows[0]
        func same<Value: Equatable>(_ value: (SwiftSlotCalls.Call) -> Value) -> Bool {
            let one = value(first)
            return rows.allSatisfy { value($0) == one }
        }
        guard same(\.table), same(\.offset), same(\.discriminator), same(\.record) else { return nil }
        var call = SwiftSlotCalls.Call(address: old.address, function: old.function, form: old.form)
        call.state = "proven"
        call.tailCall = old.tailCall
        call.isSelf = old.isSelf
        call.errorCleared = old.errorCleared
        call.errorTested = old.errorTested
        call.signed = old.signed
        call.table = first.table
        call.offset = first.offset
        call.discriminator = first.discriminator
        call.record = first.record
        var each = ways.map { way -> SwiftSlotCalls.Way in
            var each = SwiftSlotCalls.Way(at: way.at)
            each.then = way.then
            return each
        }
        /// Gives each way its own value of a key that the ways do not share.
        func apart<Value: Equatable>(_ value: KeyPath<SwiftSlotCalls.Call, Value>,
                                     _ key: WritableKeyPath<SwiftSlotCalls.Way, Value>) {
            if same({ $0[keyPath: value] }) { return }
            for position in each.indices { each[position][keyPath: key] = rows[position][keyPath: value] }
        }

        // Functions ascending, then symbols by their bytes, as in one row (§6).
        var functions = Set<UInt64>(), symbols: [[UInt8]: String] = [:]
        for target in rows.flatMap(\.targets) {
            if target.hasPrefix("0x"), let address = UInt64(target.dropFirst(2), radix: 16) {
                functions.insert(address)
            } else {
                symbols[Array(target.utf8)] = target
            }
        }
        call.targets = functions.sorted().map { "0x" + String($0, radix: 16) }
            + symbols.keys.sorted { $0.lexicographicallyPrecedes($1) }.map { symbols[$0]! }
        if !same(\.targets) {
            for position in each.indices { each[position].targets = rows[position].targets }
        }

        call.closed = rows.allSatisfy { $0.closed == true }
        if call.closed == false {
            let reasons = Set(rows.filter { $0.closed == false }.map(\.openReason))
            call.openReason = reasons.count == 1 ? reasons.first! : "waysDiffer"
        }
        // The keys of a group count as one: where one differs, each way has all of them that it has.
        if !(same(\.closed) && same(\.openReason)) {
            for (position, row) in rows.enumerated() {
                each[position].closed = row.closed
                each[position].openReason = row.openReason
            }
        }

        call.basis = same(\.basis) ? first.basis : "ways"
        apart(\.basis, \.basis)

        if same(\.base) && same(\.bases) && same(\.baseSymbol) && same(\.baseReason) && same(\.exact) {
            call.base = first.base
            call.bases = first.bases
            call.baseSymbol = first.baseSymbol
            call.baseReason = first.baseReason
            call.exact = first.exact
        } else {
            call.baseReason = "waysDiffer"
            for (position, row) in rows.enumerated() {
                each[position].base = row.base
                each[position].bases = row.bases
                each[position].baseSymbol = row.baseSymbol
                each[position].baseReason = row.baseReason
                each[position].exact = row.exact
            }
        }

        // One convention of all ways; else that of a joined `v`, as the row stood; else one reason of all ways.
        if first.convention != nil && same(\.convention) {
            call.convention = first.convention
            call.conventionReason = same(\.conventionReason) ? first.conventionReason : nil
        } else if isJoined(old), let kept = old.convention {
            call.convention = kept
            call.conventionReason = old.conventionReason
        } else if same(\.conventionReason) && (first.conventionReason != nil || same(\.convention)) {
            call.conventionReason = first.conventionReason
        } else {
            call.conventionReason = "waysDiffer"
            let roles = Set(rows.map { $0.convention?.role })
            if roles.count == 1 { call.role = roles.first! }
        }
        if !(same(\.convention) && same(\.conventionReason)) {
            for (position, row) in rows.enumerated() {
                each[position].convention = row.convention
                each[position].conventionReason = row.conventionReason
            }
        }

        if same(\.loads) { call.loads = first.loads }
        apart(\.loads, \.loads)
        call.ways = each
        return call
    }
}
