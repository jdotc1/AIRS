/// Contract D §4.4, the return address: whether the address behind a `BL` or `BLR` of a function, which no
/// word states, can become a value in it.

/// The functions that hand out their return address, found once for a program.
final class SDReturnGivers {
    var found: Set<Int>?
}

extension SDProgram {
    /// Whether a return address of the function at `index` becomes a value: a `BL` of it goes to a function
    /// that hands its own out, or a word of it reads x30 behind one of its own calls.
    func returnBecomesValue(_ index: Int, _ work: inout SMWork) throws -> Bool {
        let body = body(index)
        try work.add(body.instructions.count)
        let calls = Self.calls(body)
        let givers = calls.isEmpty ? [] : try returnAddressGivers(&work)
        for position in calls where body.instructions[position].effect?.kind == .call {
            if let target = body.instructions[position].effect?.target, let other = number(holding: target),
               givers.contains(other) { return true }
        }
        let behind = try behindCalls(index, &work)
        return body.instructions.indices.contains { behind[$0] && Self.linkRead(body.instructions[$0]) != .none }
    }

    /// The words of a function before which x30 can hold what one of its own calls put there. Where another
    /// function enters it, nothing is known of x30.
    func behindCalls(_ index: Int, _ work: inout SMWork) throws -> [Bool] {
        let body = body(index), entered = try enteredFromOutside(index, &work)
        var seen = [Bool](repeating: false, count: body.instructions.count)
        let calls = Self.calls(body)
        if calls.isEmpty && entered.isEmpty { return seen }
        let ways = Self.ways(body, intoCalls: true)
        var pending = calls.flatMap { ways[$0] } + entered
        while let position = pending.popLast() {
            if seen[position] { continue }
            seen[position] = true
            try work.add(1)
            let instruction = body.instructions[position]
            if let effect = instruction.effect {
                if effect.kind == .call || effect.kind == .callRegister { continue }
                // A `PAC`, `AUT` or `XPAC` word of x30, a hint too, writes it with the same address.
                let signs = instruction.word >> 16 == 0xdac1 || instruction.word & 0xffff_f01f == 0xd503_201f
                if effect.writes & (1 << 30) != 0 && !signs { continue }
            }
            pending += ways[position]
        }
        return seen
    }

    private static func calls(_ body: SDBody) -> [Int] {
        body.instructions.indices.filter { position in
            let kind = body.instructions[position].effect?.kind
            return kind == .call || kind == .callRegister
        }
    }

    /// The function that holds `address`.
    func number(holding address: UInt64) -> Int? {
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && body(low - 1).index(of: address) != nil ? low - 1 : nil
    }

    private func returnAddressGivers(_ work: inout SMWork) throws -> Set<Int> {
        if let found = returnGivers.found { return found }
        var found = Set<Int>()
        /// The functions that a `B` or a conditional branch of another leads into, with those others.
        var into: [Int: [Int]] = [:]
        for index in starts.indices {
            let body = body(index)
            try work.add(body.instructions.count)
            let entered = try enteredFromOutside(index, &work)
            if try Self.handsOut(body, entered, &work) { found.insert(index) }
            for instruction in body.instructions {
                guard let effect = instruction.effect, effect.kind == .branch || effect.kind == .branchIf,
                      let target = effect.target, body.index(of: target) == nil,
                      let other = number(holding: target) else { continue }
                into[other, default: []].append(index)
            }
        }
        var pending = Array(found)
        while let other = pending.popLast() {
            for index in into[other] ?? [] where found.insert(index).inserted { pending.append(index) }
        }
        returnGivers.found = found
        return found
    }

    private enum LinkRead { case none, keeps, other }

    /// How a word reads x30: not at all or for nobody, to store it in the frame, or otherwise.
    private static func linkRead(_ instruction: SDBody.Instruction) -> LinkRead {
        if instruction.isData || instruction.word == 0xca1e_07d0 { return .none }
        let word = instruction.word
        let first = word >> 5 & 31
        guard let effect = instruction.effect else {
            return [word & 31, first, word >> 10 & 31, word >> 16 & 31].contains(30) ? .other : .none
        }
        switch effect.kind {
        case .return, .branch, .call, .trap: return .none
        // `CBZ`, `CBNZ`, `TBZ` and `TBNZ` read their register; `B.cond` reads none.
        case .branchIf where word & 0x7c00_0000 != 0x3400_0000: return .none
        case .branchRegister, .callRegister:
            // The target, and the modifier of the signed forms.
            return first == 30 || word >> 24 & 1 != 0 && word & 31 == 30 ? .other : .none
        default: break
        }
        // `PAC`, `AUT` and `XPAC` change Rd.
        if word >> 16 == 0xdac1 && word >> 10 & 63 <= 17 { return first == 30 ? .other : .none }
        guard SCOperands.reads(word, 30) else { return .none }
        let stored = effect.kind == .store && !effect.vector && (effect.rn == 29 || effect.rn == 31)
            && effect.offset != nil
        return stored ? .keeps : .other
    }

    /// The words of a function that run behind each of its words. A `BR` leads to every word that nothing else
    /// leads to; with `intoCalls` a `BL` into the function leads there, too.
    private static func ways(_ body: SDBody, intoCalls: Bool) -> [[Int]] {
        let count = body.instructions.count
        var ways = [[Int]](repeating: [], count: count)
        var led = [Bool](repeating: false, count: count)
        for (position, instruction) in body.instructions.enumerated() {
            let kind = instruction.effect?.kind
            if position + 1 < count && !instruction.isData && kind != .branch && kind != .branchRegister
                && kind != .return && kind != .trap {
                ways[position].append(position + 1)
            }
            if kind == .branch || kind == .branchIf || intoCalls && kind == .call,
               let at = instruction.effect?.target.flatMap({ body.index(of: $0) }) {
                ways[position].append(at)
            }
            for to in ways[position] { led[to] = true }
        }
        let free = (1..<max(count, 1)).filter { !led[$0] && !body.instructions[$0].isData }
        for (position, instruction) in body.instructions.enumerated()
        where instruction.effect?.kind == .branchRegister {
            ways[position] = free
        }
        return ways
    }

    /// What a base holds, as its distance from SP at the start.
    private enum Distance: Equatable {
        case at(Int64), unknown
        /// x29 with the frame of a caller.
        case other
    }

    private struct Frame: Equatable {
        var sp = Distance.unknown, fp = Distance.unknown

        func base(_ register: UInt8?) -> Distance {
            register == 31 ? sp : register == 29 ? fp : .unknown
        }
    }

    private static func frames(_ body: SDBody, _ entered: Set<Int>, _ work: inout SMWork) throws -> [Frame?] {
        let ways = ways(body, intoCalls: false)
        var places = [Frame?](repeating: nil, count: body.instructions.count)
        places[0] = Frame(sp: .at(0), fp: .other)
        // At a word entered from outside nothing is known.
        for position in entered { places[position] = Frame() }
        var pending = [0] + entered.sorted()
        while let position = pending.popLast() {
            try work.add(1)
            var frame = places[position]!
            let instruction = body.instructions[position]
            let word = instruction.word
            if !instruction.isData, let effect = instruction.effect {
                switch effect.kind {
                case .branch, .branchIf, .branchRegister, .return, .trap, .call, .callRegister: break
                default:
                    var formed = Distance.unknown
                    // `ADD` and `SUB` of an immediate.
                    if word & 0xbf80_0000 == 0x9100_0000 && (word >> 5 & 31 == 29 || word >> 5 & 31 == 31),
                       case .at(let from) = word >> 5 & 31 == 31 ? frame.sp : frame.fp {
                        let by = Int64(word >> 10 & 0xfff) << (word >> 22 & 1 != 0 ? 12 : 0)
                        formed = .at(word >> 30 & 1 != 0 ? from &- by : from &+ by)
                    }
                    let moves = (effect.kind == .load || effect.kind == .store) && effect.step != 0
                    var stepped = Distance.unknown
                    if moves, case .at(let from) = frame.base(effect.rn), let step = effect.step {
                        stepped = .at(from &+ Int64(step))
                    }
                    if effect.writesSP { frame.sp = moves && effect.rn == 31 ? stepped : formed }
                    if effect.kind == .load && !effect.vector && effect.registers.contains(29) {
                        frame.fp = .other
                    } else if moves && effect.rn == 29 {
                        frame.fp = stepped
                    } else if effect.writes & (1 << 29) != 0 {
                        frame.fp = formed
                    }
                }
            }
            for to in ways[position] {
                var joined = frame
                if let before = places[to] {
                    if before.sp != frame.sp { joined.sp = .unknown }
                    if before.fp != frame.fp { joined.fp = .unknown }
                }
                if joined != places[to] {
                    places[to] = joined
                    pending.append(to)
                }
            }
        }
        return places
    }

    /// Whether the words of a function hand out its return address.
    private static func handsOut(_ body: SDBody, _ entered: Set<Int>, _ work: inout SMWork) throws -> Bool {
        var stores: [Int] = []
        for (position, instruction) in body.instructions.enumerated() {
            switch linkRead(instruction) {
            case .other: return true
            case .keeps: stores.append(position)
            case .none: break
            }
        }
        if stores.isEmpty { return false }
        let loads = body.instructions.indices.filter { position in
            guard let effect = body.instructions[position].effect else { return false }
            return (effect.kind == .load || effect.kind == .update) && (effect.rn == 29 || effect.rn == 31)
        }
        if loads.isEmpty { return false }
        let places = try frames(body, entered, &work)
        /// Where x30 stands.
        var kept = Set<Int64>(), anywhere = false
        for position in stores {
            guard let effect = body.instructions[position].effect, let offset = effect.offset else { continue }
            for (index, register) in effect.registers.enumerated() where register == 30 {
                if case .at(let from) = (places[position] ?? Frame()).base(effect.rn) {
                    kept.insert(from &+ Int64(offset) &+ Int64(effect.width) * Int64(index))
                } else {
                    anywhere = true
                }
            }
        }
        for position in loads {
            guard let effect = body.instructions[position].effect else { continue }
            let base = (places[position] ?? Frame()).base(effect.rn)
            if base == .other { continue }
            var parts: [(at: Int64, size: Int64)] = []
            if effect.vector || effect.kind == .update {
                parts = [(0, Int64(effect.size))]
            } else {
                for (index, register) in effect.registers.enumerated() where register != 30 && register != 31 {
                    parts.append((Int64(effect.width) * Int64(index), Int64(effect.width)))
                }
            }
            if parts.isEmpty { continue }
            guard case .at(let from) = base, let offset = effect.offset, !anywhere else { return true }
            try work.add(parts.count * kept.count)
            for part in parts {
                let low = from &+ Int64(offset) &+ part.at
                if kept.contains(where: { low < $0 &+ 8 && $0 < low &+ part.size }) { return true }
            }
        }
        return false
    }
}
