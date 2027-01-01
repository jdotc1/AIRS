/// §3, jumps with a whole target: a `BR` form that no other case accepts and that leaves its function as a tail
/// call does, to an address that is none in the function.

extension SCBuilding {
    /// Conditions (1) and (3): the target was taken whole, and the jump leaves as a tail call does.
    mutating func leavesWithWholeTarget(_ site: SCSite, _ body: SDBody, _ graph: SCGraph,
                                        _ flow: inout SCFlow) throws -> Bool {
        let terms = flow.terms
        guard site.stackAtStart, let position = graph.position(of: site.address),
              position < body.instructions.count else { return false }
        let register = Int(body.instructions[position].word >> 5 & 31)
        guard register != 31 else { return false }
        let framed = try frameBases(body, graph)

        func whole(_ term: Int32) throws -> Bool {
            switch terms[term] {
            case .arg, .stackArg, .returned: true
            // A joined load (§3) has to be so at each of its addresses.
            case .load(_, let set, _, let at):
                try terms.addresses(set, at).allSatisfy { try isUnframed($0, body, graph) }
            case .word(let at, _): try isUnframed(at, body, graph)
            default: false
            }
        }
        var before = [[Int]](repeating: [], count: graph.starts.count)
        for (from, successors) in ways(body, graph).enumerated() {
            try resolver.work.add(values: 1 + successors.count)
            for to in successors { before[to].append(from) }
        }
        if site.target.term != 0 {
            if case .code(let of) = terms[site.target.term] {
                guard try whole(of) else { return false }
            } else if try !whole(site.target.term) {
                return false
            }
        } else if try !setWhole(register, position, body, graph, before, framed, &flow) {
            return false
        }

        // (3). x29 and x30 always, x19 to x28 when a word of the function stores them in the frame.
        var kept: UInt32 = 1 << 29 | 1 << 30
        try resolver.work.add(body.instructions.count)
        for instruction in body.instructions where !instruction.isData {
            guard let effect = instruction.effect, effect.kind == .store || effect.kind == .update, !effect.vector,
                  effect.rn == 29 || effect.rn == 31 else { continue }
            for saved in 19...28 where effect.registers.contains(saved) { kept |= 1 << UInt32(saved) }
        }
        if site.inAsync { kept &= ~(1 << 22) }
        for saved in 19...30 where kept & (1 << UInt32(saved)) != 0 {
            guard try restored(saved, position, body, graph, before) else { return false }
        }
        return true
    }

    /// The direct branches and falls of the function: those of the flow, and each `B` to its own start, which
    /// the flow does not follow.
    private func ways(_ body: SDBody, _ graph: SCGraph) -> [[Int]] {
        var found = graph.successors
        for block in graph.starts.indices {
            let last = body.instructions[graph.end(of: block) - 1]
            if !last.isData, last.effect?.kind == .branch, last.effect?.target == body.address(0) {
                found[block].append(0)
            }
        }
        return found
    }

    /// §3, a base that holds a frame address: before each word, the registers that can hold one. A word of
    /// the frame can hold one too, named by its base and offset.
    private mutating func frameBases(_ body: SDBody, _ graph: SCGraph) throws -> [UInt32] {
        if let known = bases, known.function == graph.start { return known.masks }
        struct Held: Equatable {
            var registers: UInt32 = 1 << 31 | 1 << 29
            var words = Set<Int64>()
        }
        // A word that no path leads to from the start or from a word that nothing leads to may have any.
        var masks = [UInt32](repeating: .max, count: body.instructions.count)
        var led = [Bool](repeating: false, count: graph.starts.count)
        let ways = ways(body, graph)
        for successors in ways {
            try resolver.work.add(values: 1 + successors.count)
            for to in successors { led[to] = true }
        }
        var at = [Held?](repeating: nil, count: graph.starts.count)
        var waiting: [Int] = []
        for block in graph.starts.indices where block == 0 || !led[block] {
            at[block] = Held()
            waiting.append(block)
        }
        while let block = waiting.popLast() {
            var held = at[block]!
            try resolver.work.add(values: held.words.count)
            for position in graph.starts[block]..<graph.end(of: block) {
                try resolver.work.add(1)
                masks[position] = held.registers
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { continue }
                let word = instruction.word
                if effect.kind == .call || effect.kind == .callRegister {
                    held.registers &= ~(0x0003_ffff | 1 << 30)
                    continue
                }
                var writes = effect.writes & 0x7fff_ffff
                if effect.kind == .load || effect.kind == .store || effect.kind == .update {
                    let base = effect.rn.map(Int.init)
                    let back = Self.writesItsBase(word) ? base : nil
                    if let back { writes &= ~(1 << UInt32(back)) }
                    /// The name of the frame word of register `index`.
                    func name(_ index: Int) -> Int64? {
                        guard let base, base == 29 || base == 31, let offset = effect.offset, !effect.vector
                        else { return nil }
                        return (Int64(offset) + Int64(effect.width) * Int64(index)) * 2 + (base == 29 ? 1 : 0)
                    }
                    for (index, register) in effect.registers.enumerated() {
                        let bit = register == 31 ? 0 : UInt32(1) << UInt32(register)
                        if effect.kind != .load {
                            guard let name = name(index) else { continue }
                            if held.registers & bit != 0 { held.words.insert(name) } else { held.words.remove(name) }
                        } else if !effect.vector && register != back {
                            writes &= ~bit
                            if name(index).map(held.words.contains) ?? false { held.registers |= bit }
                            else { held.registers &= ~bit }
                        }
                    }
                    held.registers &= ~writes
                    continue
                }
                // ADD and SUB of SP, with an immediate or an extended register.
                let ofStack = word >> 5 & 31 == 31
                    && (word & 0x1f00_0000 == 0x1100_0000 || word & 0x1fe0_0000 == 0x0b20_0000)
                let computes = [5, 10, 16].contains { (shift: UInt32) in
                    let register = word >> shift & 31
                    return register != 31 && held.registers & (1 << register) != 0
                }
                if ofStack || computes { held.registers |= writes } else { held.registers &= ~writes }
            }
            for to in ways[block] {
                try resolver.work.add(values: 1 + held.words.count)
                var joined = at[to] ?? held
                joined.registers |= held.registers
                joined.words.formUnion(held.words)
                if joined != at[to] {
                    at[to] = joined
                    waiting.append(to)
                }
            }
        }
        bases = (graph.start, masks)
        return masks
    }

    /// §3: whether the load at `address`, one of the function, has a base that holds no frame address. One in
    /// a callee that the flow walked through is not asked and may hold one.
    mutating func isUnframed(_ address: UInt64, _ body: SDBody, _ graph: SCGraph) throws -> Bool {
        let masks = try frameBases(body, graph)
        guard let at = graph.position(of: address), at < body.instructions.count,
              let base = body.instructions[at].effect?.rn else { return false }
        return masks[at] & (1 << UInt32(base)) == 0
    }

    /// (1) when nothing is known of the target: on every path back the register was last set by a whole load,
    /// by a call, or by the caller.
    private mutating func setWhole(_ register: Int, _ site: Int, _ body: SDBody, _ graph: SCGraph,
                                   _ before: [[Int]], _ framed: [UInt32], _ flow: inout SCFlow) throws -> Bool {
        /// The blocks whose ends were asked, with the register.
        var seen = Set<Int>()
        var waiting: [(block: Int, end: Int, register: Int)] = [(graph.block(at: site), site, register)]
        var found = false
        while let next = waiting.popLast() {
            var position = next.end, register = next.register, set = false
            while position > graph.starts[next.block] {
                position -= 1
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { return false }
                if effect.kind == .call || effect.kind == .callRegister {
                    if register <= 1 {
                        // What a callee that the flow goes through does to the register is known: no call sets it.
                        if effect.kind == .call, let target = effect.target,
                           try flow.goesThrough(target, &resolver) { return false }
                        set = true
                        break
                    }
                    if register <= 18 || register == 30 { return false }
                    continue
                }
                let word = instruction.word
                if Self.isPointerWord(word) && Int(word & 31) == register { continue }
                let written = effect.writes & (1 << UInt32(register)) != 0
                    || Self.writesItsBase(word) && effect.rn.map(Int.init) == register
                if !written { continue }
                // A 64-bit register move.
                if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                    register = Int(word >> 16 & 31)
                    if register == 31 { return false }
                    continue
                }
                guard effect.kind == .load, !effect.vector, effect.width == 8, effect.registerCount <= 2,
                      let base = effect.rn, framed[position] & (1 << UInt32(base)) == 0,
                      (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == register }),
                      !(Self.writesItsBase(word) && Int(base) == register) else { return false }
                set = true
                break
            }
            if set { found = true; continue }
            if next.block == 0 {
                guard register <= 8 || register == 20 || register == 22 else { return false }
                found = true
            } else if before[next.block].isEmpty {
                return false
            }
            for from in before[next.block] where seen.insert(from * 32 + register).inserted {
                try resolver.work.add(values: 1)
                waiting.append((from, graph.end(of: from), register))
            }
        }
        // Paths that only go round set nothing.
        return found
    }

    /// (3) for one register: on every path back the last word that writes it loads it from the frame, or there
    /// is none. For x30 a call writes it.
    private mutating func restored(_ register: Int, _ site: Int, _ body: SDBody, _ graph: SCGraph,
                                   _ before: [[Int]]) throws -> Bool {
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting: [(block: Int, end: Int)] = [(graph.block(at: site), site)]
        while let next = waiting.popLast() {
            var position = next.end, loaded = false
            while position > graph.starts[next.block] {
                position -= 1
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { return false }
                if effect.kind == .call || effect.kind == .callRegister {
                    if register == 30 { return false }
                    continue
                }
                let word = instruction.word
                // PACIASP, PACIBSP, AUTIASP, AUTIBSP and XPACLRI; AND x29, x29, #imm.
                if register == 30 && [0xd503_233f, 0xd503_237f, 0xd503_23bf, 0xd503_23ff, 0xd503_20ff].contains(word) {
                    continue
                }
                if register == 29 && word & 0xff80_03ff == 0x9200_03bd { continue }
                let written = effect.writes & (1 << UInt32(register)) != 0
                    || Self.writesItsBase(word) && effect.rn.map(Int.init) == register
                if !written { continue }
                guard effect.kind == .load, !effect.vector, effect.rn == 29 || effect.rn == 31,
                      effect.registers.contains(register) else { return false }
                loaded = true
                break
            }
            if loaded { continue }
            for from in before[next.block] where !seen[from] {
                seen[from] = true
                try resolver.work.add(values: 1)
                waiting.append((from, graph.end(of: from)))
            }
        }
        return true
    }

    /// Condition (2) but for the function being closed inside: whether no signed 32-bit word outside the code
    /// and the pointer slots leads into the function behind its start.
    mutating func noWordLeadsInside(_ start: UInt64, _ end: UInt64, _ program: SDProgram, _ last: UInt64,
                                    _ data: [(start: UInt64, end: UInt64)]) throws -> Bool {
        let targets: [UInt64]
        if let known = wordTargets {
            targets = known
        } else {
            var found = Set<UInt64>()
            let first = program.starts.first ?? last
            try signedWords(data, but: sortedSlots, behind: true) { _, target in
                if target > first && target < last { found.insert(target) }
            }
            try resolver.work.add(values: found.count)
            targets = found.sorted()
            wordTargets = targets
        }
        var low = 0, high = targets.count
        while low < high {
            let middle = (low + high) / 2
            if targets[middle] <= start { low = middle + 1 } else { high = middle }
        }
        return low == targets.count || targets[low] >= end
    }

    /// A `PAC`, `AUT` or `XPAC` word of one register.
    private static func isPointerWord(_ word: UInt32) -> Bool {
        let operation = word >> 10 & 63
        return word >> 16 == 0xdac1 && operation <= 17 && (operation < 8 || word >> 5 & 31 == 31)
    }

    /// A pre-index or post-index form.
    private static func writesItsBase(_ word: UInt32) -> Bool {
        switch word >> 27 & 7 {
        case 5: word >> 23 & 1 != 0
        case 7: word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
        case 1: word >> 26 & 1 != 0 && word >> 23 & 1 != 0
        default: false
        }
    }
}
