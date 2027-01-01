/// What the words of a function write at or above the stack pointer that they start with (§4.3, rule 2): the
/// frame of the caller, its stack arguments included. Each address made from SP is followed path by path: it lies
/// at most so far above SP at the start.
struct SDFrameWrites {
    /// A frame written this far above SP, or at a distance that is not known.
    static let far: Int64 = 1 << 16
    /// x0 to x8 and x20: the registers in which a callee can be given an address.
    private static let handed: UInt32 = 0x0010_01ff
    /// x9 to x18: those in which only a function of the image itself can.
    private static let between: UInt32 = 0x0007_fe00

    /// A call of a function of the image, or a way out to its start.
    struct Call: Hashable {
        let function: Int
        /// How far above SP at the start SP lies there at most; nil when that is not known.
        let at: Int64?
        /// The registers of x19 to x28 that hold an address at or above SP at the start, or one not known.
        let held: UInt32
    }

    /// How far above SP at the start the words write: 0 when they do not.
    private(set) var above: Int64 = 0
    private(set) var calls = Set<Call>()

    /// What the registers hold before a word. Register 31 is SP.
    private struct State: Equatable {
        /// The registers that hold an address made from SP, and those of them whose bound is not known.
        var addresses: UInt32 = 1 << 31, unknown: UInt32 = 0
        /// The bound of the others; 0 where there is none.
        var distance = [Int64](repeating: 0, count: 32)

        /// The registers whose address is at or above SP at the start, or may be.
        var far: UInt32 {
            var found = unknown, rest = addresses & ~unknown
            while rest != 0 {
                let register = rest.trailingZeroBitCount
                rest &= rest - 1
                if distance[register] >= 0 { found |= 1 << UInt32(register) }
            }
            return found
        }

        func holds(_ register: Int) -> Bool { addresses >> UInt32(register) & 1 != 0 }

        func at(_ register: Int) -> Int64? {
            unknown >> UInt32(register) & 1 != 0 ? nil : distance[register]
        }

        mutating func forget(_ registers: UInt32) {
            var gone = registers & addresses
            addresses &= ~registers
            unknown &= ~registers
            while gone != 0 {
                distance[gone.trailingZeroBitCount] = 0
                gone &= gone - 1
            }
        }

        mutating func set(_ register: Int, _ value: Int64?) {
            addresses |= 1 << UInt32(register)
            if let value {
                unknown &= ~(1 << UInt32(register))
                distance[register] = value
            } else {
                unknown |= 1 << UInt32(register)
                distance[register] = 0
            }
        }

        /// What holds on this way or on the other one: the higher bound of each address.
        func met(_ other: State) -> State {
            var found = self, rest = other.addresses
            while rest != 0 {
                let register = rest.trailingZeroBitCount
                rest &= rest - 1
                if holds(register), let first = at(register), let second = other.at(register) {
                    found.set(register, max(first, second))
                } else {
                    found.set(register, holds(register) ? nil : other.at(register))
                }
            }
            return found
        }

        /// Takes a bound above `limit` for one that is not known.
        mutating func cut(_ limit: Int64) {
            var rest = addresses & ~unknown
            while rest != 0 {
                let register = rest.trailingZeroBitCount
                rest &= rest - 1
                if distance[register] > limit { set(register, nil) }
            }
        }
    }

    init(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws {
        let body = program.body(index), count = body.instructions.count
        if count == 0 { return }
        let ways = try body.jumpWays(&work)
        // What no path reaches without a loop that moves an address up.
        var limit: Int64 = 0
        for instruction in body.instructions {
            if let effect = instruction.effect, let by = Self.constant(instruction.word, effect) {
                limit = min(Self.far, limit + max(0, by))
            }
        }
        var states = [State?](repeating: nil, count: ways.count)
        states[0] = State()
        var pending = [0]
        while let position = pending.popLast() {
            try work.add(1 + ways[position].count)
            guard var state = states[position] else { continue }
            if position < count {  // not a place behind the last word, which only passes on
                pass(body.instructions[position], body, program, &state)
                state.cut(limit)
                if position + 1 == count { runsOn(body.instructions[position], index, program, state) }
            }
            for next in ways[position] {
                let joined = states[next]?.met(state) ?? state
                if joined != states[next] {
                    states[next] = joined
                    pending.append(next)
                }
            }
        }
    }

    /// What a path that leaves the last word goes on to: the next function.
    private mutating func runsOn(_ last: SDBody.Instruction, _ index: Int, _ program: SDProgram, _ state: State) {
        if last.isData { return }
        if let kind = last.effect?.kind, [.branch, .branchRegister, .return, .trap].contains(kind) { return }
        if index + 1 == program.starts.count || state.far & 0x7fff_ffff != 0 {
            above = Self.far
        } else {
            calls.insert(Call(function: index + 1, at: state.at(31), held: 0))
        }
    }

    private mutating func pass(_ instruction: SDBody.Instruction, _ body: SDBody, _ program: SDProgram,
                               _ state: inout State) {
        if instruction.isData {  // a path into words that are no code
            above = Self.far
            return
        }
        let word = instruction.word
        guard let effect = instruction.effect else {  // it can write anywhere
            above = Self.far
            state.forget(.max)
            state.set(31, nil)
            return
        }
        switch effect.kind {
        case .call, .callRegister, .branchRegister, .branch, .branchIf:
            let inside = effect.target.flatMap { body.index(of: $0) } != nil
            if (effect.kind == .branch || effect.kind == .branchIf) && inside { return }
            let far = state.far
            if far & Self.handed != 0 { above = Self.far }
            if let target = effect.target {
                if let other = program.function(at: target) {
                    if far & Self.between != 0 { above = Self.far }
                    calls.insert(Call(function: other, at: state.at(31), held: far & SDCallLosses.registers))
                } else if effect.kind != .call, program.number(holding: target) != nil {
                    above = Self.far  // behind the start of a function
                }
            }
            if effect.kind == .call || effect.kind == .callRegister { state.forget(0x4007_ffff) }
        case .return, .trap: return
        case .load, .store, .update: move(word, effect, &state)
        // Signing, authenticating and stripping leave the address what it is.
        case .compute where word >> 16 == 0xdac1 && word >> 10 & 63 <= 17: return
        default: form(word, effect, &state)
        }
    }

    /// A load or a store.
    private mutating func move(_ word: UInt32, _ effect: ARM64Effect, _ state: inout State) {
        guard let rn = effect.rn.map(Int.init) else { return state.forget(effect.writes) }
        let framed = state.holds(rn), base = state.at(rn)
        if effect.kind != .load {
            let index = Int(word >> 16 & 31)
            if framed {
                if let base, let offset = effect.offset {
                    above = max(above, min(base &+ Int64(offset) &+ Int64(effect.size), Self.far))
                } else {
                    above = Self.far
                }
            } else if effect.offset == nil, word & 0x3b20_0c00 == 0x3820_0800, index != 31, state.holds(index) {
                above = Self.far
            }
            // An address that is stored can be read back.
            if state.far & 0x7fff_ffff & Self.stored(word, effect) != 0 { above = Self.far }
        }
        state.forget(effect.writes & 0x7fff_ffff)
        // SP is loaded by none: LDR xzr, [sp], #16 moves it.
        let loaded = effect.kind == .load && !effect.vector && rn != 31 && effect.registers.contains(rn)
        if framed, effect.step != 0, !loaded {
            if let base, let step = effect.step { state.set(rn, base &+ Int64(step)) } else { state.set(rn, nil) }
        } else if framed, !loaded, effect.writes >> UInt32(rn) & 1 != 0 {
            state.set(rn, base)  // changed by zero
        }
    }

    /// The general registers that a word puts into memory, one bit each.
    private static func stored(_ word: UInt32, _ effect: ARM64Effect) -> UInt32 {
        let d = word & 31, a = word >> 10 & 31, m = word >> 16 & 31
        if effect.vector { return 0 }
        if effect.kind == .store { return effect.registers.reduce(0) { $0 | 1 << UInt32($1) } }
        if effect.kind != .update { return 0 }
        if word >> 27 & 7 == 7 { return 1 << m }  // an atomic memory operation
        if word >> 23 & 1 != 0 || word >> 21 & 1 == 0 { return 1 << d }  // CAS, STXR
        return 1 << d | (word >> 31 == 0 ? 2 << d : 1 << a)  // CASP, STXP
    }

    /// A word that computes.
    private func form(_ word: UInt32, _ effect: ARM64Effect, _ state: inout State) {
        let written = effect.writes & 0x7fff_ffff | (effect.writesSP ? 1 << 31 : 0)
        if written == 0 { return }
        let (isAddress, value) = Self.result(word, effect, state)
        state.forget(written)
        if isAddress {
            for register in 0..<32 where written >> UInt32(register) & 1 != 0 { state.set(register, value) }
        }
        if !state.holds(31) { state.set(31, nil) }
    }

    /// Whether a word that computes has an address made from SP as a source, and how far above SP at the start
    /// its result lies at most, nil when that is not known.
    private static func result(_ word: UInt32, _ effect: ARM64Effect, _ state: State) -> (Bool, Int64?) {
        let first = Int(word >> 5 & 31), second = Int(word >> 16 & 31)
        if effect.kind == .move {
            guard word >> 31 != 0, let rm = effect.rm.map(Int.init), rm != 31, state.holds(rm) else { return (false, nil) }
            return (true, state.at(rm))
        }
        if let by = constant(word, effect), effect.kind == .add, state.holds(first) {
            return (true, state.at(first).map { $0 &+ by })
        }
        let sources = SDAddressFlow.computes(word) & state.addresses
        if sources == 0 { return (false, nil) }
        if sources & state.unknown != 0 { return (true, nil) }
        if word & 0xffe0_0c00 == 0x9a80_0000 {  // CSEL gives one of the two
            return (true, [first, second].filter { sources >> UInt32($0) & 1 != 0 }.compactMap(state.at).max())
        }
        // SUB and SUBS of a register: with LSL or LSR, or with an extension by zeros.
        let shifted = word & 0xdf20_0000 == 0xcb00_0000 && word >> 22 & 3 < 2
        let extended = word & 0xdfe0_0000 == 0xcb20_0000 && word >> 15 & 1 == 0
        var down = (shifted || extended) && sources == 1 << UInt32(first) && first != second
        if word & 0xff80_0000 == 0x9200_0000, let mask = effect.value {  // AND that clears low bits only
            down = ~mask & (~mask &+ 1) == 0
        }
        return (true, down ? state.at(first) : nil)
    }

    /// The constant by which a word moves an address: of ADD and SUB, or the step of a load or store.
    private static func constant(_ word: UInt32, _ effect: ARM64Effect) -> Int64? {
        switch effect.kind {
        case .add: word >> 31 != 0 ? effect.value.map { Int64(bitPattern: $0) } : nil
        case .load, .store, .update: effect.step.map(Int64.init)
        default: nil
        }
    }
}
