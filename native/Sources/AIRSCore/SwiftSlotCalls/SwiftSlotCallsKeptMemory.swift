/// §5.4, kept memory: where a function keeps its own values from one of its parts to the next, unrelated words
/// stand side by side, so that a loaded pair says nothing there unless x20 is set for the call.

/// A load of a loaded pair, with what its base says.
struct SCPairLoad {
    let at: UInt64
    let kinds: SCBaseKinds
}

/// What the ways back from a load reach, as far as its base register goes.
struct SCLastWrites {
    /// Some way reaches the start of the function without a word that writes the register.
    var none = false
    /// The last write on some way is no load and reads SP or x29.
    var fromFrame = false
}

extension SCBuilding {
    /// The least sets of clauses 1 and 3, over the branches from one function to the start of another.
    mutating func findKeptMemory(_ program: SDProgram, _ flow: SCFlow) {
        contextKeepers = spread(program.starts.indices.compactMap { index in
            let start = program.starts[index]
            let keeps = flow.keptNotes[start]?.readsAsyncFlags == true || flow.isAsyncFunction(program.body(index))
            return keeps ? start : nil
        }, flow, handingOn: false)
        coroutineRests = spread(program.starts.filter(codeGiven.contains), flow, handingOn: true)
    }

    /// The functions of `first` and those that their branches lead to; with `handingOn` only the branches with
    /// `arg(x0)` in x0.
    private func spread(_ first: [UInt64], _ flow: SCFlow, handingOn: Bool) -> Set<UInt64> {
        var found = Set(first), waiting = first
        while let start = waiting.popLast() {
            for (target, handsOn) in flow.keptNotes[start]?.branches ?? [:]
            where (handsOn || !handingOn) && found.insert(target).inserted {
                waiting.append(target)
            }
        }
        return found
    }

    /// The loads of a loaded pair `v` and `x` at the word `at`, those of each arm of a select or a meet that is
    /// one.
    mutating func loadsOfPair(_ v: Int32, _ x: Int32, _ start: UInt64, _ flow: SCFlow, at: Int,
                              _ context: SCPairs) throws -> [SCPairLoad] {
        switch (flow.terms[v], flow.terms[x]) {
        case (.load(let base, _, _, let p), .load(_, _, _, let r)):
            let kinds = flow.baseKinds(base)
            return [SCPairLoad(at: p, kinds: kinds), SCPairLoad(at: r, kinds: kinds)]
        case (.word(let p, _), .word(let r, _)):
            let notes = flow.keptNotes[start]
            return [SCPairLoad(at: p, kinds: try wordKinds(p, before: at, context, notes)),
                    SCPairLoad(at: r, kinds: try wordKinds(r, before: at, context, notes))]
        case (.either(_, _, let a, let b), .either(_, _, let c, let d)):
            return try loadsOfPair(a, c, start, flow, at: at, context)
                + loadsOfPair(b, d, start, flow, at: at, context)
        default:
            return []
        }
    }

    /// What the base said of the word that the load at `load` gave, on the ways to the word `at`: each way takes
    /// it from the walk, or the load of its own, that gave the word last.
    private mutating func wordKinds(_ load: UInt64, before at: Int, _ context: SCPairs,
                                    _ notes: SCKeptNotes?) throws -> SCBaseKinds {
        guard let notes else { return [] }
        let body = context.body, graph = context.graph
        var found: SCBaseKinds = []
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [(block: graph.block(at: at), end: at)]
        while let (block, end) = waiting.popLast() {
            var given = false
            var position = end - 1
            while position >= graph.starts[block] {
                try resolver.work.add(1)
                let place = body.address(position)
                if place == load || notes.walks[place]?.contains(where: { $0.contains(load) }) == true {
                    found.formUnion(notes.bases[place]?[load] ?? [])
                    given = true
                    break
                }
                position -= 1
            }
            if given { continue }
            for from in context.before[block] where !seen[from] {
                seen[from] = true
                waiting.append((from, graph.end(of: from)))
            }
        }
        return found
    }

    /// Whether the pair of these loads is out of kept memory for the function at `start`. Clauses 4 and 5 ask its
    /// own words, so a load of a callee is none for them.
    mutating func isOutOfKeptMemory(_ loads: [SCPairLoad], _ context: SCPairs, _ start: UInt64,
                                    _ known: inout [Int: SCLastWrites]) throws -> Bool {
        if contextKeepers.contains(start) { return true }
        var strict: SCBaseKinds = [.context, .lostFrame]
        if coroutineRests.contains(start) { strict.insert(.buffer) }
        for load in loads {
            if !load.kinds.isDisjoint(with: strict) { return true }
            guard let at = context.body.index(of: load.at) else { continue }
            let register = Int(context.body.instructions[at].word >> 5 & 31)
            if known[at] == nil { known[at] = try lastWrites(register, before: at, context) }
            if load.kinds.contains(.unknown) && known[at]!.fromFrame { return true }
            // Clause 5: x0 to x8, x20 and x22 are what a function is handed.
            if register > 8 && register != 20 && register != 22 && known[at]!.none { return true }
        }
        return false
    }

    /// The same for the pair of a site, asked where no search for pairs is at hand.
    mutating func isOutOfKeptMemory(_ site: SCSite, _ body: SDBody, _ start: UInt64, _ uses: SCUses,
                                    _ flow: SCFlow) throws -> Bool {
        guard let at = uses.graph.position(of: site.address) else { return false }
        let context = SCPairs(body: body, graph: uses.graph, before: try predecessors(uses.graph))
        var known: [Int: SCLastWrites] = [:]
        let loads = try loadsOfPair(site.target.term, site.x20, start, flow, at: at, context)
        return try isOutOfKeptMemory(loads, context, start, &known)
    }

    /// The blocks that lead to each block, made once for the refusals of a function.
    mutating func predecessors(_ graph: SCGraph) throws -> [[Int]] {
        if refused.before.isEmpty {
            refused.before = [[Int]](repeating: [], count: graph.starts.count)
            for block in graph.starts.indices {
                try resolver.work.add(values: 1 + graph.successors[block].count)
                for to in graph.successors[block] { refused.before[to].append(block) }
            }
        }
        return refused.before
    }

    private mutating func lastWrites(_ register: Int, before at: Int, _ context: SCPairs) throws -> SCLastWrites {
        let body = context.body, graph = context.graph
        var found = SCLastWrites()
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [(block: graph.block(at: at), end: at)]
        while let (block, end) = waiting.popLast() {
            var written = false
            var position = end - 1
            while position >= graph.starts[block] {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                // A data word and a refused word write every register.
                guard !instruction.isData, let effect = instruction.effect else {
                    written = true
                    break
                }
                if effect.writes >> UInt32(register) & 1 != 0 {
                    // What a load gives is no address of the frame, wherever it was loaded from.
                    if effect.kind != .load && effect.kind != .update && Self.readsFrame(instruction.word) {
                        found.fromFrame = true
                    }
                    written = true
                    break
                }
                position -= 1
            }
            if written { continue }
            if block == 0 { found.none = true }
            for from in context.before[block] where !seen[from] {
                seen[from] = true
                waiting.append((from, graph.end(of: from)))
            }
        }
        return found
    }

    /// Whether the word reads x29, or SP, which register 31 is as the base of a load or a store and in an
    /// addition of an immediate or an extended register.
    private static func readsFrame(_ word: UInt32) -> Bool {
        if SCOperands.reads(word, 29) { return true }
        guard word >> 5 & 31 == 31 else { return false }
        // A load of a literal has no base.
        if word >> 25 & 5 == 4 { return word & 0x3b00_0000 != 0x1800_0000 }
        return word & 0x1f00_0000 == 0x1100_0000 || word & 0x1fe0_0000 == 0x0b20_0000
    }
}
