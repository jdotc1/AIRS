/// Address flow `swift-address-flow-v2`: the values that registers and stack slots hold (contract §4).

/// A known value, or nothing known. `bits` is an address, a stack offset or a register number.
struct SDValue: Equatable, Sendable {
    enum Tag: UInt8, Sendable { case unknown, page, address, stack, entry, word, name, length, type }
    var tag: Tag
    var bits: UInt64

    static let unknown = SDValue(tag: .unknown, bits: 0)
}

/// The registers that hold the name and the length of a lookup that a stub leads to.
struct SDStubArguments: Equatable, Sendable { let name, length: Int }

/// One function, decoded.
struct SDBody {
    struct Instruction {
        let word: UInt32
        /// nil for a data word and for a word that the table refuses.
        let effect: ARM64Effect?
        let isData: Bool
    }

    let start: UInt64
    let instructions: [Instruction]

    init(start: UInt64, count: Int, word: (Int) -> UInt32, isData: (Int) -> Bool) {
        self.start = start
        instructions = (0..<count).map { index in
            let value = word(index), data = isData(index)
            let effect = data ? nil : ARM64Effect.decode(value, at: start &+ UInt64(index) &* 4)
            return Instruction(word: value, effect: effect, isData: data)
        }
    }

    func address(_ index: Int) -> UInt64 { start &+ UInt64(index) &* 4 }

    func index(of address: UInt64) -> Int? {
        let delta = address &- start
        return delta % 4 == 0 && delta / 4 < UInt64(instructions.count) ? Int(delta / 4) : nil
    }
}

/// What the flow reads: the functions and the lookup stubs.
struct SDProgram {
    /// Function starts, ascending.
    let starts: [UInt64]
    let body: (Int) -> SDBody
    let stubs: [UInt64: SDStubArguments]
    /// The stubs that allocate with the metadata in x0.
    var allocators = Set<UInt64>()

    func function(at address: UInt64) -> Int? {
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] < address { low = middle + 1 } else { high = middle }
        }
        return low < starts.count && starts[low] == address ? low : nil
    }
}

struct SDAddressFlow {
    private struct Slot: Equatable { let offset: Int64; let value: SDValue }

    private struct State {
        /// x0 to x30, then the stack pointer.
        var registers = InlineArray<32, SDValue>(repeating: .unknown)
        /// By offset. A slot that is not here holds nothing known.
        var slots: [Slot] = []
        /// The largest number stands for none.
        var low = Int64.max

        static var entry: State {
            var state = State()
            for register in 0..<8 { state.registers[register] = SDValue(tag: .entry, bits: UInt64(register)) }
            state.registers[31] = SDValue(tag: .stack, bits: 0)
            return state
        }

        mutating func forgetAll() {
            registers = InlineArray<32, SDValue>(repeating: .unknown)
            slots.removeAll()
        }

        mutating func forgetSlotsAboveLow() {
            if low != .max { slots.removeAll { $0.offset > low &- 8 } }
        }

        /// Keeps what both states say. True when this state changed.
        mutating func meet(_ other: State) -> Bool {
            var changed = false
            for register in 0..<32 where registers[register].tag != .unknown && registers[register] != other.registers[register] {
                registers[register] = .unknown
                changed = true
            }
            if !slots.isEmpty {
                var kept: [Slot] = []
                var theirs = 0
                for slot in slots {
                    while theirs < other.slots.count, other.slots[theirs].offset < slot.offset { theirs += 1 }
                    if theirs < other.slots.count, other.slots[theirs] == slot { kept.append(slot) }
                }
                if kept.count != slots.count { slots = kept; changed = true }
            }
            if other.low < low { low = other.low; changed = true }
            return changed
        }

        func slot(_ offset: Int64) -> SDValue {
            var low = 0, high = slots.count
            while low < high {
                let middle = (low + high) / 2
                if slots[middle].offset < offset { low = middle + 1 } else { high = middle }
            }
            return low < slots.count && slots[low].offset == offset ? slots[low].value : .unknown
        }

        mutating func forget(from offset: Int64, bytes: Int) {
            slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
        }

        mutating func keep(_ value: SDValue, at offset: Int64) {
            if value.tag == .unknown { return }
            let position = slots.firstIndex { $0.offset > offset } ?? slots.count
            slots.insert(Slot(offset: offset, value: value), at: position)
        }
    }

    /// The results of one instruction, at most four transferred registers and a base.
    private struct Results {
        var count = 0
        var registers = InlineArray<5, Int>(repeating: 0)
        var values = InlineArray<5, SDValue>(repeating: .unknown)

        mutating func add(_ register: Int, _ value: SDValue) {
            registers[count] = register
            values[count] = value
            count += 1
        }
    }

    /// A call of the start of a function, with what x0 to x7 held.
    private struct Call {
        let caller: Int, target: Int
        let site: UInt64
        let arguments: InlineArray<8, SDValue>
    }

    /// What a call of a function says, beyond the calling convention.
    private struct Callee {
        /// Bit n: xn of x19 to x28 is written and never saved.
        let lost: UInt32
        let losesSlots: Bool
        /// The body when the flow goes through it.
        let short: SDBody?
    }

    private let program: SDProgram
    private var callees: [Int: Callee] = [:]
    private var calls: [Call] = []
    /// Bit c * 8 + r: the function has the role (c, r).
    private var roles: [Int: UInt64] = [:]
    /// Bit r: the function allocates with the metadata in r.
    private var allocationRoles: [Int: UInt8] = [:]
    private var current = 0
    /// Only the last walk over each block records facts.
    private var records = false
    private var code = SDCode()

    private init(_ program: SDProgram) { self.program = program }

    static func read(_ program: SDProgram, _ work: inout SMWork) throws -> SDCode {
        var flow = SDAddressFlow(program)
        for index in program.starts.indices {
            try Task.checkCancellation()
            try flow.function(index, &work)
        }
        try flow.spreadRoles(&work)
        return flow.code
    }

    // MARK: One function and the order of its blocks

    private mutating func function(_ index: Int, _ work: inout SMWork) throws {
        let body = program.body(index)
        current = index
        code.functions += 1
        code.words += body.instructions.count
        for instruction in body.instructions {
            if instruction.isData { code.data += 1 } else if instruction.effect == nil { code.refused += 1 }
        }
        try work.add(body.instructions.count)
        let count = body.instructions.count
        if count == 0 { return }

        var leader = [Bool](repeating: false, count: count + 1)
        leader[0] = true
        for (position, instruction) in body.instructions.enumerated() {
            if instruction.isData { leader[position + 1] = true; continue }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .branch, .branchIf:
                leader[position + 1] = true
                if let target = effect.target, let at = body.index(of: target) { leader[at] = true }
            case .branchRegister, .return, .trap: leader[position + 1] = true
            default: break
            }
        }
        var starts: [Int] = []
        var block = [Int](repeating: 0, count: count)
        for position in 0..<count {
            if leader[position] { starts.append(position) }
            block[position] = starts.count - 1
        }
        let blocks = starts.count
        if blocks > 1 << 20 { try work.add(1 << 31) }
        starts.append(count)

        var states = [State?](repeating: nil, count: blocks)
        var pending = [UInt64](repeating: 0, count: (blocks + 63) / 64)
        var first = 0
        func mark(_ at: Int) {
            pending[at / 64] |= 1 << UInt64(at % 64)
            first = min(first, at / 64)
        }
        records = false
        states[0] = .entry
        mark(0)
        var frozen = [Bool](repeating: false, count: blocks)
        var fresh = [0]
        var unreached = 1
        while true {
            while first < pending.count {
                if pending[first] == 0 { first += 1; continue }
                let at = first * 64 + pending[first].trailingZeroBitCount
                pending[first] &= pending[first] - 1
                var state = states[at]!
                try walk(body, starts[at]..<starts[at + 1], &state, &work)
                for next in successors(body, starts[at + 1] - 1) {
                    let to = block[next]
                    if frozen[to] { continue }
                    try work.add(32 + state.slots.count)
                    if states[to] == nil {
                        states[to] = state
                        fresh.append(to)
                        mark(to)
                    } else if states[to]!.meet(state) {
                        mark(to)
                    }
                }
            }
            while unreached < blocks, states[unreached] != nil { unreached += 1 }
            if unreached == blocks { break }
            try work.add(32 + fresh.count)
            for at in fresh { frozen[at] = true }
            fresh = [unreached]
            states[unreached] = State()
            mark(unreached)
        }
        records = true
        for at in 0..<blocks {
            var state = states[at]!
            try walk(body, starts[at]..<starts[at + 1], &state, &work)
        }
    }

    /// The instructions that the block ending at `last` passes its state on to.
    private func successors(_ body: SDBody, _ last: Int) -> [Int] {
        let instruction = body.instructions[last]
        let next = last + 1 < body.instructions.count ? [last + 1] : []
        if instruction.isData { return [] }
        guard let effect = instruction.effect else { return next }
        let inside = effect.target.flatMap { body.index(of: $0) }
        switch effect.kind {
        case .branch: return inside.flatMap { $0 == 0 ? nil : [$0] } ?? []
        case .branchIf: return (inside.map { [$0] } ?? []) + next
        case .branchRegister, .return, .trap: return []
        default: return next
        }
    }

    private mutating func walk(_ body: SDBody, _ range: Range<Int>, _ state: inout State,
                               _ work: inout SMWork) throws {
        try work.add(range.count + state.slots.count)
        for position in range {
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            let address = body.address(position)
            step(instruction, address, &state)
            if state.slots.count > 16 { try work.add(state.slots.count) }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .call, .callRegister:
                try call(effect.target, site: address, depth: 0, &state, &work)
            case .branch:
                if records, let target = effect.target, body.index(of: target).map({ $0 == 0 }) ?? true {
                    var copy = state
                    try call(target, site: address, depth: 0, &copy, &work)
                }
            case .branchIf:
                // The state that goes on is the one before this call.
                if records, let target = effect.target, body.index(of: target) == nil {
                    var copy = state
                    try call(target, site: address, depth: 0, &copy, &work)
                }
            default: break
            }
        }
    }

    // MARK: One instruction

    private mutating func use(_ address: UInt64, _ by: SDUse, _ from: UInt64, _ register: Int?) {
        if records { code.uses.insert(.init(address: address, by: by, from: from, register: register.map { UInt8($0) })) }
    }

    private mutating func step(_ instruction: SDBody.Instruction, _ address: UInt64, _ state: inout State) {
        guard let effect = instruction.effect else { state.forgetAll(); return }
        let word = instruction.word
        var results = Results()
        // Register 31 as a source that is the zero register.
        func general(_ register: Int) -> SDValue { register == 31 ? .unknown : state.registers[register] }

        switch effect.kind {
        case .constant:
            // ADR and ADRP, not the MOV forms.
            if word & 0x1f00_0000 == 0x1000_0000, let value = effect.value, let rd = effect.rd, rd != 31 {
                let page = word >> 31 != 0
                results.add(Int(rd), SDValue(tag: page ? .page : .address, bits: value))
                if !page { use(value, .formed, address, Int(rd)) }
            }
        case .move:
            if let rd = effect.rd, rd != 31, let rm = effect.rm { results.add(Int(rd), general(Int(rm))) }
        case .add:
            if let rd = effect.rd, let rn = effect.rn, let immediate = effect.value {
                let base = state.registers[Int(rn)]
                switch base.tag {
                case .page, .address:
                    let sum = base.bits &+ immediate
                    results.add(Int(rd), SDValue(tag: .address, bits: sum))
                    use(sum, base.tag == .page ? .formed : .moved, address, Int(rd))
                case .stack: results.add(Int(rd), SDValue(tag: .stack, bits: base.bits &+ immediate))
                default: break
                }
            }
        case .addExtended:
            if let add = ARM64Effect.signedWordOffsetAdd(word), add.rd != 31, add.rm != 31 {
                let base = state.registers[Int(add.rn)], half = state.registers[Int(add.rm)]
                if base.tag == .entry, half.tag == .word, half.bits == base.bits {
                    results.add(Int(add.rd), SDValue(tag: .name, bits: base.bits))
                }
            }
        case .compute:
            if let shift = ARM64Effect.arithmeticShiftRight(word), shift.shift == 32, shift.rd != 31 {
                let source = general(Int(shift.rn))
                if source.tag == .word { results.add(Int(shift.rd), SDValue(tag: .length, bits: source.bits)) }
            }
        case .logical:
            if effect.operation == .orr, effect.value == 1, let rd = effect.rd, let rn = effect.rn {
                let source = general(Int(rn))
                if source.tag == .type { results.add(Int(rd), source) }
            }
        case .load, .store, .update:
            memory(effect, word, address, &state, &results)
        default:
            break
        }

        var written = effect.writes
        while written != 0 {
            state.registers[written.trailingZeroBitCount] = .unknown
            written &= written - 1
        }
        if effect.writesSP { state.registers[31] = .unknown }
        for index in 0..<results.count {
            let register = results.registers[index]
            var times = 0
            for other in 0..<results.count where results.registers[other] == register { times += 1 }
            let value = times == 1 ? results.values[index] : .unknown
            state.registers[register] = value
            if value.tag == .stack, register < 31, register != 29 {
                state.low = min(state.low, Int64(bitPattern: value.bits))
            }
        }
    }

    private mutating func memory(_ effect: ARM64Effect, _ word: UInt32, _ address: UInt64, _ state: inout State,
                                 _ results: inout Results) {
        let writes = effect.kind != .load
        guard let rn = effect.rn.map(Int.init) else {
            if let target = ARM64Effect.literalTarget(word, at: address) { use(target, .accessed, address, nil) }
            return
        }
        let base = state.registers[rn]
        let single = !effect.vector && effect.width == 8
        let at = effect.offset.map { base.bits &+ UInt64(bitPattern: Int64($0)) }
        if base.tag == .page || base.tag == .address, let at { use(at, .accessed, address, rn) }

        if writes {
            if effect.kind == .store, single, effect.registerCount == 1, base.tag == .entry, effect.offset == 0,
               effect.firstRegister != 31, records {
                let value = state.registers[Int(effect.firstRegister)]
                if value.tag == .type { roles[current, default: 0] |= 1 << (base.bits * 8 + value.bits) }
            }
            if base.tag == .stack, let at {
                let offset = Int64(bitPattern: at)
                state.forget(from: offset, bytes: Int(effect.size))
                if effect.kind == .store, single {
                    for index in 0..<Int(effect.registerCount) {
                        let register = effect.register(index)
                        if register != 31 { state.keep(state.registers[register], at: offset &+ Int64(index * 8)) }
                    }
                }
            } else if rn == 29 || rn == 31 {
                state.slots.removeAll()
            } else {
                state.forgetSlotsAboveLow()
            }
        } else if single {
            if base.tag == .entry, effect.offset == 0, effect.registerCount == 1, effect.firstRegister != 31 {
                results.add(Int(effect.firstRegister), SDValue(tag: .word, bits: base.bits))
            } else if base.tag == .stack, let at {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    results.add(effect.register(index), state.slot(Int64(bitPattern: at) &+ Int64(index * 8)))
                }
            }
        }

        guard Self.writesBase(word) else { return }
        var value = SDValue.unknown
        // A base that the same instruction loads is unknown.
        let loaded = !writes && !effect.vector
            && (0..<Int(effect.registerCount)).contains { effect.register($0) == rn }
        if !loaded, let change = effect.step {
            let sum = base.bits &+ UInt64(bitPattern: Int64(change))
            switch base.tag {
            case .page, .address: value = SDValue(tag: .address, bits: sum)
            case .stack: value = SDValue(tag: .stack, bits: sum)
            default: break
            }
        }
        results.add(rn, value)
    }

    /// A pre-index or post-index form: the base register is changed, if only by zero.
    private static func writesBase(_ word: UInt32) -> Bool {
        switch word >> 27 & 7 {
        case 5: word >> 23 & 1 != 0
        case 7: word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
        case 1: word >> 26 & 1 != 0 && word >> 23 & 1 != 0
        default: false
        }
    }

    // MARK: Calls

    private mutating func callee(_ index: Int, _ work: inout SMWork) throws -> Callee {
        if let known = callees[index] { return known }
        let body = program.body(index)
        try work.add(body.instructions.count)
        var written: UInt32 = 0, saved: UInt32 = 0
        var storesAtSP = false, writesSP = false
        var short = !body.instructions.isEmpty && body.instructions.count <= 16
        var callCount = 0
        for (position, instruction) in body.instructions.enumerated() {
            let last = position == body.instructions.count - 1
            if instruction.isData { short = false; continue }
            guard let effect = instruction.effect else { short = false; continue }
            written |= effect.writes
            if effect.writesSP { writesSP = true }
            if effect.kind == .store || effect.kind == .update {
                if effect.rn == 31 { storesAtSP = true }
                if effect.kind == .store, !effect.vector, effect.width == 8, effect.rn == 29 || effect.rn == 31 {
                    for index in 0..<Int(effect.registerCount) { saved |= 1 << UInt32(effect.register(index)) }
                }
            }
            switch effect.kind {
            case .call, .callRegister: callCount += 1
            case .return: if !last { short = false }
            case .branch:
                if !last || effect.target.flatMap({ body.index(of: $0) }).map({ $0 != 0 }) ?? false { short = false }
            case .branchIf, .branchRegister, .trap: short = false
            default: break
            }
            if last, effect.kind != .return, effect.kind != .branch { short = false }
        }
        if body.instructions.last?.isData == true || callCount > 1 { short = false }
        let result = Callee(lost: written & ~saved & 0x1ff8_0000, losesSlots: storesAtSP && !writesSP,
                            short: short ? body : nil)
        callees[index] = result
        return result
    }

    /// The call of `target` by the instruction at `site` (contract §4.3).
    private mutating func call(_ target: UInt64?, site: UInt64, depth: Int, _ state: inout State,
                               _ work: inout SMWork) throws {
        let index = target.flatMap { program.function(at: $0) }
        var known: Callee?
        if let index {
            if records {
                var arguments = InlineArray<8, SDValue>(repeating: .unknown)
                var any = false
                for register in 0..<8 {
                    let value = state.registers[register]
                    arguments[register] = value
                    if value.tag == .entry || value.tag == .address { any = true }
                }
                if any {
                    try work.add(32)
                    calls.append(Call(caller: current, target: index, site: site, arguments: arguments))
                }
            }
            known = try callee(index, &work)
        }
        if depth < 4, let body = known?.short {
            try work.add(body.instructions.count)
            for (position, instruction) in body.instructions.enumerated() {
                let address = body.address(position)
                step(instruction, address, &state)
                guard let effect = instruction.effect else { continue }
                if effect.kind == .call || effect.kind == .callRegister || effect.kind == .branch {
                    try call(effect.target, site: address, depth: depth + 1, &state, &work)
                }
            }
            return
        }
        var found: SDValue?
        if let target, let stub = program.stubs[target] {
            let name = state.registers[stub.name], length = state.registers[stub.length]
            if name.tag == .name, length.tag == .length, name.bits == length.bits {
                found = SDValue(tag: .type, bits: name.bits)
            }
        }
        if records, let target, program.allocators.contains(target) {
            let metadata = state.registers[0]
            if metadata.tag == .entry { allocationRoles[current, default: 0] |= 1 << UInt8(metadata.bits) }
            if metadata.tag == .address { use(metadata.bits, .allocated, site, 0) }
        }
        for register in 0...18 { state.registers[register] = .unknown }
        state.registers[30] = .unknown
        state.forgetSlotsAboveLow()
        if let known {
            var lost = known.lost
            while lost != 0 {
                state.registers[lost.trailingZeroBitCount] = .unknown
                lost &= lost - 1
            }
            if known.losesSlots { state.slots.removeAll() }
        }
        if let found { state.registers[0] = found }
    }

    // MARK: Allocations

    /// Spreads the allocation functions over the calls, then reads the allocations from them.
    private mutating func allocations(_ callers: [Int: [Int]], _ work: inout SMWork) throws {
        var queue = allocationRoles.keys.sorted()
        while let target = queue.popLast() {
            try Task.checkCancellation()
            for position in callers[target] ?? [] {
                try work.add(64)
                let call = calls[position]
                var added: UInt8 = 0
                var mask = allocationRoles[target]!
                while mask != 0 {
                    let argument = call.arguments[mask.trailingZeroBitCount]
                    mask &= mask - 1
                    if argument.tag == .entry { added |= 1 << UInt8(argument.bits) }
                }
                if added & ~(allocationRoles[call.caller] ?? 0) != 0 {
                    allocationRoles[call.caller, default: 0] |= added
                    queue.append(call.caller)
                }
            }
        }
        for call in calls {
            try work.add(8)
            var mask = allocationRoles[call.target] ?? 0
            while mask != 0 {
                let register = mask.trailingZeroBitCount
                mask &= mask - 1
                let argument = call.arguments[register]
                if argument.tag == .address { use(argument.bits, .allocated, call.site, register) }
            }
        }
    }

    // MARK: Roles and lookups

    /// Spreads the roles over the calls, then reads the lookups from them.
    private mutating func spreadRoles(_ work: inout SMWork) throws {
        var callers: [Int: [Int]] = [:]
        for (position, call) in calls.enumerated() { callers[call.target, default: []].append(position) }
        var queue = roles.keys.sorted()
        while let target = queue.popLast() {
            try Task.checkCancellation()
            for position in callers[target] ?? [] {
                try work.add(64)
                let call = calls[position]
                var added: UInt64 = 0
                var mask = roles[target]!
                while mask != 0 {
                    let bit = mask.trailingZeroBitCount
                    mask &= mask - 1
                    let cell = call.arguments[bit / 8], reference = call.arguments[bit % 8]
                    if cell.tag == .entry, reference.tag == .entry { added |= 1 << (cell.bits * 8 + reference.bits) }
                }
                if added & ~(roles[call.caller] ?? 0) != 0 {
                    roles[call.caller, default: 0] |= added
                    queue.append(call.caller)
                }
            }
        }
        code.lookupFunctions = roles.count
        records = true
        try allocations(callers, &work)
        for call in calls {
            try work.add(8)
            var mask = roles[call.target] ?? 0
            while mask != 0 {
                let bit = mask.trailingZeroBitCount
                mask &= mask - 1
                let cell = call.arguments[bit / 8], reference = call.arguments[bit % 8]
                guard cell.tag == .address, reference.tag == .address else { continue }
                try work.add(32)
                code.lookups.insert(.init(site: call.site, cell: cell.bits, reference: reference.bits))
                use(cell.bits, .cell, call.site, bit / 8)
                use(reference.bits, .reference, call.site, bit % 8)
            }
        }
    }
}
