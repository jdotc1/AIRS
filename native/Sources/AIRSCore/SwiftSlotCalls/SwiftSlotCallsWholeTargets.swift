/// §3, jumps with a whole target: a `BR` form that no other case accepts and that leaves its function as a tail
/// call does, to an address that is none in the function.

extension SCBuilding {
    /// Conditions (1) and (3): the target was taken whole, and the jump leaves as a tail call does.
    mutating func leavesWithWholeTarget(_ site: SCSite, _ body: SDBody, _ graph: SCGraph,
                                        _ terms: SCTerms) throws -> Bool {
        guard site.stackAtStart, let position = graph.position(of: site.address),
              position < body.instructions.count else { return false }
        let register = Int(body.instructions[position].word >> 5 & 31)
        guard register != 31 else { return false }
        let framed = try frameBases(body, graph)

        /// Whether the load at `address` of this function has a base that holds no frame address. One in a
        /// callee that the flow walked through is not asked and may hold one.
        func unframed(_ address: UInt64) -> Bool {
            guard let at = graph.position(of: address), at < body.instructions.count,
                  let base = body.instructions[at].effect?.rn else { return false }
            return framed[at] & (1 << UInt32(base)) == 0
        }
        func whole(_ term: Int32) -> Bool {
            switch terms[term] {
            case .arg, .stackArg, .returned: true
            case .load(_, _, let at): unframed(at)
            case .word(let at, _): unframed(at)
            default: false
            }
        }
        var before = [[Int]](repeating: [], count: graph.starts.count)
        for (from, successors) in graph.successors.enumerated() {
            try resolver.work.add(values: 1 + successors.count)
            for to in successors { before[to].append(from) }
        }
        if site.target.term != 0 {
            if case .code(let of) = terms[site.target.term] {
                guard whole(of) else { return false }
            } else if !whole(site.target.term) {
                return false
            }
        } else if try !setWhole(register, position, body, graph, before, framed) {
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

    /// §3, a base that holds a frame address: before each word, the registers that can hold one.
    private mutating func frameBases(_ body: SDBody, _ graph: SCGraph) throws -> [UInt32] {
        if let known = bases, known.function == graph.start { return known.masks }
        let count = body.instructions.count
        // A word that no path leads to from the start or from a word that nothing leads to may have any.
        var masks = [UInt32](repeating: .max, count: count)
        var led = [Bool](repeating: false, count: graph.starts.count)
        for successors in graph.successors {
            try resolver.work.add(values: 1 + successors.count)
            for to in successors { led[to] = true }
        }
        let entry: UInt32 = 1 << 31 | 1 << 29
        var stored = false
        while true {
            var found = false
            var at = [UInt32?](repeating: nil, count: graph.starts.count)
            var waiting: [Int] = []
            for block in graph.starts.indices where block == 0 || !led[block] {
                at[block] = entry
                waiting.append(block)
            }
            while let block = waiting.popLast() {
                var held = at[block]!
                for position in graph.starts[block]..<graph.end(of: block) {
                    try resolver.work.add(1)
                    masks[position] = held
                    let instruction = body.instructions[position]
                    guard !instruction.isData, let effect = instruction.effect else { continue }
                    let word = instruction.word
                    let isStore = effect.kind == .store || effect.kind == .update
                    if isStore && !effect.vector
                        && effect.registers.contains(where: { $0 != 31 && held & (1 << UInt32($0)) != 0 }) {
                        found = true
                    }
                    if effect.kind == .call || effect.kind == .callRegister {
                        held &= ~(0x0003_ffff | 1 << 30)
                        continue
                    }
                    let base = effect.rn.map(Int.init)
                    // ADD and SUB of SP, with an immediate or an extended register.
                    let ofStack = word >> 5 & 31 == 31
                        && (word & 0x1f80_0000 == 0x1100_0000 || word & 0x1fe0_0000 == 0x0b20_0000)
                    let computes = effect.kind != .load && !isStore && [5, 10, 16].contains { (shift: UInt32) in
                        let register = word >> shift & 31
                        return register != 31 && held & (1 << register) != 0
                    }
                    let loads = (effect.kind == .load || effect.kind == .update) && stored
                        && base.map { held & (1 << UInt32($0)) != 0 } ?? false
                    var writes = effect.writes & 0x7fff_ffff
                    if Self.writesItsBase(word), let base { writes &= ~(1 << UInt32(base)) }
                    if ofStack || computes || loads { held |= writes } else { held &= ~writes }
                }
                for to in graph.successors[block] {
                    try resolver.work.add(values: 1)
                    let joined = (at[to] ?? 0) | held
                    if joined != at[to] {
                        at[to] = joined
                        waiting.append(to)
                    }
                }
            }
            if stored || !found { break }
            stored = true
        }
        bases = (graph.start, masks)
        return masks
    }

    /// (1) when nothing is known of the target: on every path back the register was last set by a whole load,
    /// by a call, or by the caller.
    private mutating func setWhole(_ register: Int, _ site: Int, _ body: SDBody, _ graph: SCGraph,
                                   _ before: [[Int]], _ framed: [UInt32]) throws -> Bool {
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
                    if register <= 1 { set = true; break }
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
            try signedWords(data, but: sortedSlots) { _, target in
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
