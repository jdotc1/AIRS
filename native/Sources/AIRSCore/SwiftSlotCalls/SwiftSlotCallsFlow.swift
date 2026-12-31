/// Slot flow `swift-slot-flow-v3` (contract §3): the blocks, order, meet, stack slots and calls of the
/// static data flow with other values.

struct SCFlow {
    private struct Slot: Equatable { let offset: Int64; var value: SCValue }

    private struct State {
        var registers = InlineArray<32, SCValue>(repeating: SCValue())
        var slots: [Slot] = []
        /// The largest number stands for none.
        var low = Int64.max
        /// `low` below every slot.
        static let below = Int64.min / 2

        mutating func forgetAll() {
            registers = InlineArray<32, SCValue>(repeating: SCValue())
            slots.removeAll()
        }

        mutating func forgetSlotsAboveLow() {
            if low != .max { slots.removeAll { $0.offset > low &- 8 } }
        }

        /// An address of the frame that moves between the two states (§3).
        private func moves(to other: State, _ terms: SCTerms) -> Bool {
            func differ(_ mine: SCValue, _ theirs: SCValue) -> Bool {
                if mine.term == theirs.term { return false }
                if case .stack = terms[mine.term] { return true }
                if case .stack = terms[theirs.term] { return true }
                return false
            }
            return (0..<31).contains { $0 != 29 && differ(registers[$0], other.registers[$0]) }
                || slots.contains { differ($0.value, other.slot($0.offset)) }
                || other.slots.contains { differ($0.value, slot($0.offset)) }
        }

        /// Keeps what both states say. True when this state changed.
        mutating func meet(_ other: State, _ terms: SCTerms) -> Bool {
            var changed = false
            if low != Self.below, moves(to: other, terms) { low = Self.below; changed = true }
            for register in 0..<32 where registers[register].term != 0 && registers[register] != other.registers[register] {
                if registers[register].term != other.registers[register].term {
                    registers[register] = SCValue()
                    changed = true
                } else if registers[register].keep(marksOf: other.registers[register]) {
                    changed = true
                }
            }
            if !slots.isEmpty {
                var kept: [Slot] = []
                var theirs = 0
                for var slot in slots {
                    while theirs < other.slots.count, other.slots[theirs].offset < slot.offset { theirs += 1 }
                    guard theirs < other.slots.count, other.slots[theirs].offset == slot.offset,
                          other.slots[theirs].value.term == slot.value.term else { changed = true; continue }
                    if slot.value.keep(marksOf: other.slots[theirs].value) { changed = true }
                    kept.append(slot)
                }
                slots = kept
            }
            if other.low < low { low = other.low; changed = true }
            return changed
        }

        func slot(_ offset: Int64) -> SCValue { slots.first { $0.offset == offset }?.value ?? SCValue() }

        mutating func forget(from offset: Int64, bytes: Int) {
            slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
        }

        mutating func keep(_ value: SCValue, at offset: Int64) {
            if value.term == 0 { return }
            let position = slots.firstIndex { $0.offset > offset } ?? slots.count
            slots.insert(Slot(offset: offset, value: value), at: position)
        }
    }

    private struct Results {
        var values: [(register: Int, value: SCValue)] = []
        mutating func add(_ register: Int, _ value: SCValue) { values.append((register, value)) }
    }

    private struct Callee {
        let lost: UInt32
        let losesSlots: Bool
        let short: SDBody?
    }

    private let program: SDProgram
    /// The metadata accessors of the descriptors, the symbols of the stubs and the metadata addresses.
    private let accessors: [UInt64: SCType?]
    private let stubs: [UInt64: String]
    private let metadata: [UInt64: SCType]
    /// The descriptors of the classes of this image.
    private let classes: Set<UInt64>
    /// The starts and ends of the proven witness tables, ascending.
    private let witnesses: [(start: UInt64, end: UInt64)]
    /// The table jumps, by the address of the `BR`.
    private let tableJumps: [UInt64: SCTableJump]
    /// The possible cases of each plain `BR` that can be an open switch.
    private let possible: [UInt64: (key: SCCaseKey, targets: [UInt64])]
    /// The functions whose calls are kept.
    private let watched: Set<UInt64>
    /// The open switches of the functions read so far.
    private(set) var openSwitches = Set<UInt64>()
    private(set) var calls: [SCCall] = []
    var terms = SCTerms()
    private(set) var marks: [SCMark] = [SCMark(key: 0, modifier: 0)]
    private var markPositions: [SCMark: Int32] = [:]
    private var callees: [Int: Callee] = [:]
    private var resolved: [UInt64: String?] = [:]
    private var records = false
    private var sites: [SCSite] = []

    init(program: SDProgram, accessors: [UInt64: SCType?], stubs: [UInt64: String], metadata: [UInt64: SCType],
         classes: Set<UInt64>, witnesses: [(start: UInt64, end: UInt64)],
         tableJumps: [UInt64: SCTableJump], possible: [UInt64: (key: SCCaseKey, targets: [UInt64])], watched: Set<UInt64>) {
        self.program = program
        self.accessors = accessors
        self.stubs = stubs
        self.metadata = metadata
        self.classes = classes
        self.witnesses = witnesses
        self.tableJumps = tableJumps
        self.possible = possible
        self.watched = watched
    }

    func isClass(_ type: SCType) -> Bool {
        switch type {
        case .local(let descriptor): classes.contains(descriptor)
        case .symbol(let symbol): symbol.utf8.suffix(3).elementsEqual("CMa".utf8)
        case .unnamed: false
        }
    }

    // MARK: One function and the order of its blocks

    mutating func function(_ index: Int, _ resolver: inout SMResolver) throws -> [SCSite] {
        let body = program.body(index)
        sites = []
        calls = []
        try resolver.work.add(body.instructions.count)
        let count = body.instructions.count
        if count == 0 { return sites }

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
        // Every address that a case of a table jump or an open switch leads to begins a block. The cases are
        // listed once for all the branches that share them.
        let candidates = (0..<count).filter { isPlainJump(body, $0) && tableJumps[body.address($0)] == nil
            && possible[body.address($0)] != nil }
        var opened = Set(candidates.map { body.address($0) })
        var listed: [SCCaseKey: [Int]] = [:]
        var starts: [Int] = []
        var block = [Int](repeating: 0, count: count)
        let plain = leader
        while true {
            leader = plain
            listed = [:]
            for position in 0..<count {
                guard let list = caseList(body, position, opened), listed[list.key] == nil else { continue }
                try resolver.work.add(list.targets.count)
                let positions = list.targets.compactMap { body.index(of: $0) }
                for at in positions { leader[at] = true }
                listed[list.key] = positions
            }
            starts = []
            for position in 0..<count {
                if leader[position] { starts.append(position) }
                block[position] = starts.count - 1
            }
            if opened.isEmpty { break }
            // Open switches only when a path then leads from the start to every block.
            var seen = [Bool](repeating: false, count: starts.count)
            seen[0] = true
            var waiting = [0], found = 1
            var followed = Set<SCCaseKey>()
            while let at = waiting.popLast() {
                let last = (at + 1 < starts.count ? starts[at + 1] : count) - 1
                var next: [Int]
                // The blocks of one list are reached once, whatever the number of its branches.
                if let list = caseList(body, last, opened) {
                    next = followed.insert(list.key).inserted ? listed[list.key]! : []
                } else {
                    next = successors(body, last)
                }
                for position in next {
                    try resolver.work.add(1)
                    let to = block[position]
                    if !seen[to] { seen[to] = true; found += 1; waiting.append(to) }
                }
            }
            if found == starts.count { break }
            opened = []
        }
        openSwitches.formUnion(opened)
        let blocks = starts.count
        if blocks > 1 << 20 { try resolver.work.add(1 << 31) }
        starts.append(count)
        listed = listed.mapValues { $0.map { block[$0] } }

        var states = [State?](repeating: nil, count: blocks)
        var pending = [UInt64](repeating: 0, count: (blocks + 63) / 64)
        var first = 0
        func mark(_ at: Int) {
            pending[at / 64] |= 1 << UInt64(at % 64)
            first = min(first, at / 64)
        }
        records = false
        var entry = State()
        for register in [0, 1, 2, 3, 4, 5, 6, 7, 20, 22] { entry.registers[register].term = terms.number(.arg(register)) }
        entry.registers[31].term = terms.number(.stack(0))
        states[0] = entry
        mark(0)
        var unreached = 1
        while true {
            while first < pending.count {
                if pending[first] == 0 { first += 1; continue }
                let at = first * 64 + pending[first].trailingZeroBitCount
                pending[first] &= pending[first] - 1
                var state = states[at]!
                try walk(body, starts[at]..<starts[at + 1], &state, leader, &resolver)
                let last = starts[at + 1] - 1
                let shared = caseList(body, last, opened).map { listed[$0.key]! }
                // Each case costs a meet of the whole state, and one table can have many branches.
                if let shared { try resolver.work.add(values: shared.count * (32 + state.slots.count)) }
                for to in shared ?? successors(body, last).map({ block[$0] }) {
                    try resolver.work.add(32 + state.slots.count)
                    if states[to] == nil {
                        states[to] = state
                        mark(to)
                    } else if states[to]!.meet(state, terms) {
                        mark(to)
                    }
                }
            }
            while unreached < blocks, states[unreached] != nil { unreached += 1 }
            if unreached == blocks { break }
            states[unreached] = State()
            mark(unreached)
        }
        records = true
        for at in 0..<blocks {
            var state = states[at]!
            try walk(body, starts[at]..<starts[at + 1], &state, leader, &resolver)
        }
        return sites
    }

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

    private func isPlainJump(_ body: SDBody, _ position: Int) -> Bool {
        let instruction = body.instructions[position]
        return !instruction.isData && SCSite.form(instruction.word) == "br"
    }

    /// The cases of the table jump or the open switch at `position`, and what they are listed by.
    private func caseList(_ body: SDBody, _ position: Int, _ opened: Set<UInt64>)
        -> (key: SCCaseKey, targets: [UInt64])? {
        guard isPlainJump(body, position) else { return nil }
        let address = body.address(position)
        if let jump = tableJumps[address] { return (.table(jump.table), jump.targets) }
        guard opened.contains(address), let open = possible[address] else { return nil }
        return (open.key, open.targets)
    }

    /// §3: looked for backwards from the jump in its block, whether its target is a pointer that was loaded
    /// as a whole.
    private func pointerJump(_ body: SDBody, _ site: Int, _ leader: [Bool], _ resolver: inout SMResolver) throws -> Bool {
        var register = Int(body.instructions[site].word >> 5 & 31)
        var position = site
        while register != 31, !leader[position] {
            position -= 1
            try resolver.work.add(1)
            let instruction = body.instructions[position]
            // A data word, a refused word and a call write every register, and none of them leads on.
            guard !instruction.isData, let effect = instruction.effect,
                  effect.kind != .call, effect.kind != .callRegister else { return false }
            let word = instruction.word, operation = word >> 10 & 63
            let pointerWord = word >> 16 == 0xdac1 && operation <= 17 && (operation < 8 || word >> 5 & 31 == 31)
            if pointerWord && Int(word & 31) == register { continue }
            if effect.writes & (1 << UInt32(register)) == 0 { continue }
            // A 64-bit register move.
            if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                register = Int(word >> 16 & 31)
                continue
            }
            guard effect.kind == .load, !effect.vector, effect.width == 8, effect.registerCount <= 2,
                  let base = effect.rn, base != 29, base != 31,
                  (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == register })
            else { return false }
            return !(Self.writesBase(word) && Int(base) == register)
        }
        return false
    }

    private mutating func walk(_ body: SDBody, _ range: Range<Int>, _ state: inout State, _ leader: [Bool],
                               _ resolver: inout SMResolver) throws {
        try resolver.work.add(range.count + state.slots.count)
        for position in range {
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            let address = body.address(position)
            if records, let form = SCSite.form(instruction.word) {
                try resolver.work.add(values: 1)
                var site = SCSite(address: address, form: form)
                let register = Int(instruction.word >> 5 & 31)
                if register != 31 { site.target = state.registers[register] }
                if form == "blraa" || form == "blrab" || form == "braa" || form == "brab" {
                    site.modifier = state.registers[Int(instruction.word & 31)].term
                }
                site.last = SIMD3(state.registers[1].term, state.registers[2].term, state.registers[3].term)
                site.x20 = state.registers[20].term
                site.x21 = state.registers[21].term
                if site.isJump { site.pointerJump = try pointerJump(body, position, leader, &resolver) }
                if !site.isJump { site.errorTested = try tested(body, position, leader, &resolver) }
                sites.append(site)
            }
            // §5.2: the state before the branch.
            if records, let effect = instruction.effect,
               effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
               let target = effect.target, watched.contains(target) {
                try resolver.work.add(values: 1 + SCCall.registers.count)
                calls.append(SCCall(target: target, terms: SCCall.registers.map { register in
                    let value = state.registers[register]
                    return value.marks == SIMD8<Int32>() ? value.term : 0
                }))
            }
            try step(instruction, address, &state, &resolver)
            if state.slots.count > 16 { try resolver.work.add(state.slots.count) }
            guard let effect = instruction.effect else { continue }
            if effect.kind == .call || effect.kind == .callRegister {
                try call(effect.target, depth: 0, &state, &resolver)
            }
        }
    }

    /// §7: a CBZ or CBNZ of x21 stands behind the call in its block, with no call and no write of x21 between.
    private func tested(_ body: SDBody, _ site: Int, _ leader: [Bool], _ resolver: inout SMResolver) throws -> Bool {
        var position = site + 1
        while position < body.instructions.count, !leader[position] {
            try resolver.work.add(1)
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            if instruction.word & 0xfe00_001f == 0xb400_0015 { return true }
            if effect.kind == .call || effect.kind == .callRegister || effect.writes & (1 << 21) != 0 { return false }
            position += 1
        }
        return false
    }

    // MARK: One instruction

    private mutating func addressTerm(_ value: UInt64) -> Int32 {
        if let type = metadata[value] { return terms.number(.metadata(type)) }
        return terms.number(.address(value))
    }

    /// The term `number` plus `change`, as a 64-bit ADD of an immediate gives it.
    mutating func sum(_ source: SCValue, _ change: UInt64) -> SCValue {
        let signed = Int64(bitPattern: change)
        switch terms[source.term] {
        case .unknown: return SCValue()
        case .page(let value), .address(let value): return SCValue(term: addressTerm(value &+ change))
        case .stack(let value): return SCValue(term: terms.number(.stack(value &+ signed)))
        case .plus(let term, let offset):
            return SCValue(term: terms.number(.plus(term, offset &+ signed)), marks: source.unmarked)
        default:
            if change == 0 { return SCValue(term: source.term, marks: source.unmarked) }
            return SCValue(term: terms.number(.plus(source.term, signed)), marks: source.over)
        }
    }

    private mutating func markNumber(_ mark: SCMark) -> Int32 {
        if let known = markPositions[mark] { return known }
        let number = Int32(marks.count)
        marks.append(mark)
        markPositions[mark] = number
        return number
    }

    private mutating func step(_ instruction: SDBody.Instruction, _ address: UInt64, _ state: inout State,
                               _ resolver: inout SMResolver) throws {
        guard let effect = instruction.effect else { state.forgetAll(); return }
        let word = instruction.word
        var results = Results()
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        func general(_ register: Int) -> Int32 { register == 31 ? 0 : state.registers[register].term }
        func give(_ register: Int, _ term: Int32, _ marks: SIMD8<Int32> = SIMD8<Int32>()) {
            if term != 0 { results.add(register, SCValue(term: term, marks: marks)) }
        }

        var sources = Self.computes(word)
        while sources != 0 {
            if case .stack = terms[state.registers[sources.trailingZeroBitCount].term] { state.low = State.below }
            sources &= sources - 1
        }

        switch effect.kind {
        case .constant:
            if word & 0xffff_ffe0 == 0xd280_0000, rd != 31 { give(rd, terms.number(.zero)) }
            if word & 0x1f00_0000 == 0x1000_0000, let value = effect.value, rd != 31 {
                give(rd, word >> 31 != 0 ? terms.number(.page(value)) : addressTerm(value))
            }
        case .move:
            if let to = effect.rd, to != 31, let from = effect.rm {
                if from == 31 { give(Int(to), terms.number(.zero)) }
                else { results.add(Int(to), state.registers[Int(from)]) }
            }
        case .add:
            if let to = effect.rd, let from = effect.rn, let immediate = effect.value {
                let value = sum(state.registers[Int(from)], immediate)
                give(Int(to), value.term, value.marks)
            }
        case .load, .store, .update:
            try memory(effect, word, address, &state, &results, &resolver)
        default:
            break
        }

        if rd != 31 {
            // ADD Xd, Xn, Wm, SXTW.
            if word & 0xffe0_fc00 == 0x8b20_c000, rm != 31 {
                let base = state.registers[rn].term
                if case .half(let of) = terms[general(rm)], of == base, base != 0 {
                    give(rd, terms.number(.code(base)), state.registers[rn].over)
                }
            }
            // ADD Xd, Xn, Xm.
            if word & 0xffe0_fc00 == 0x8b00_0000 {
                let first = general(rn), second = general(rm)
                if case .offset(let of) = terms[first], of == second, second != 0 {
                    give(rd, terms.number(.code(second)), state.registers[rm].over)
                } else if case .offset(let of) = terms[second], of == first, first != 0 {
                    give(rd, terms.number(.code(first)), state.registers[rn].over)
                }
            }
            // AND Xd, Xn, Xm.
            if word & 0xffe0_fc00 == 0x8a00_0000 {
                let first = general(rn), second = general(rm)
                for (register, loaded, other) in [(rn, first, second), (rm, second, first)] {
                    if case .load(let base, 0, let at) = terms[loaded], terms[other] == .mask {
                        give(rd, terms.number(.isa(base, at: at)), state.registers[register].unmarked)
                        break
                    }
                }
            }
            // SXTW Xd, Wn.
            if word & 0xffff_fc00 == 0x9340_7c00, case .half(let of) = terms[general(rn)] {
                give(rd, terms.number(.offset(of)), state.registers[rn].unmarked)
            }
            // MOVK Xd, #k, LSL #48.
            if word & 0xffe0_0000 == 0xf2e0_0000, general(rd) != 0 {
                give(rd, terms.number(.blend(general(rd), UInt64(word >> 5 & 0xffff))), state.registers[rd].over)
            }
            // PAC, AUT and XPAC words.
            let operation = word >> 10 & 63
            if word >> 16 == 0xdac1, operation <= 17, operation < 8 || rn == 31, general(rd) != 0 {
                var value = SCValue(term: general(rd), marks: state.registers[rd].unmarked)
                if operation & 7 >= 4 && operation < 16 {
                    let modifier = operation < 8 ? state.registers[rn].term : terms.number(.zero)
                    value.marks[0] = markNumber(SCMark(key: UInt8(operation & 3), modifier: modifier))
                }
                results.add(rd, value)
            }
        }

        var written = effect.writes
        while written != 0 {
            state.registers[written.trailingZeroBitCount] = SCValue()
            written &= written - 1
        }
        if effect.writesSP { state.registers[31] = SCValue() }
        for result in results.values {
            let once = results.values.filter { $0.register == result.register }.count == 1
            let value = once ? result.value : SCValue()
            state.registers[result.register] = value
            if case .stack(let offset) = terms[value.term], result.register < 31, result.register != 29 {
                state.low = min(state.low, offset)
            }
        }
    }

    /// The symbol that the pointer slot at `address` binds.
    private mutating func bound(_ address: UInt64, _ resolver: inout SMResolver) throws -> String? {
        if let known = resolved[address] { return known }
        var symbol: String?
        do {
            if case .symbol(let name) = try resolver.resolve(address) { symbol = name }
        } catch is SMDeclined {}
        resolved[address] = .some(symbol)
        return symbol
    }

    private func witnessStart(_ address: UInt64) -> UInt64? {
        var low = 0, high = witnesses.count
        while low < high {
            let middle = (low + high) / 2
            if witnesses[middle].start <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && address < witnesses[low - 1].end ? witnesses[low - 1].start : nil
    }

    /// The row of a load of an 8-byte general register.
    private mutating func loaded(_ source: SCValue, _ offset: Int64, at: UInt64,
                                 _ resolver: inout SMResolver) throws -> SCValue {
        var term = source.term
        if case .page(let value) = terms[term] { term = terms.number(.address(value)) }
        switch terms[term] {
        case .unknown:
            return SCValue()
        case .address(let value):
            if let symbol = try bound(value &+ UInt64(bitPattern: offset), &resolver) {
                return SCValue(term: terms.number(.imported(symbol)))
            }
            if let start = witnessStart(value) {
                let table = terms.number(.address(start))
                let from = Int64(bitPattern: value &- start) &+ offset
                return SCValue(term: terms.number(.load(base: table, offset: from, at: at)))
            }
            return SCValue()
        case .imported("swift_isaMask") where offset == 0:
            return SCValue(term: terms.number(.mask))
        case .plus(let inner, let constant):
            return SCValue(term: terms.number(.load(base: inner, offset: constant &+ offset, at: at)),
                           marks: source.unmarked)
        default:
            return SCValue(term: terms.number(.load(base: term, offset: offset, at: at)), marks: source.over)
        }
    }

    private mutating func memory(_ effect: ARM64Effect, _ word: UInt32, _ address: UInt64, _ state: inout State,
                                 _ results: inout Results, _ resolver: inout SMResolver) throws {
        let writes = effect.kind != .load
        guard let rn = effect.rn.map(Int.init) else { return }
        let base = state.registers[rn]
        let single = !effect.vector && effect.width == 8
        var stack: Int64?
        if case .stack(let value) = terms[base.term] { stack = value }
        if stack != nil, writes && effect.offset == nil || effect.step == nil && Self.writesBase(word) {
            state.low = State.below
        }

        if writes {
            if let stack, let displacement = effect.offset {
                let offset = stack &+ Int64(displacement)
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
        } else if let displacement = effect.offset, !effect.vector {
            if single, let stack {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    let value = state.slot(stack &+ Int64(displacement) &+ Int64(index * 8))
                    if value.term != 0 { results.add(effect.register(index), value) }
                }
            } else if single, effect.registerCount <= 2, base.term != 0 {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    let offset = Int64(displacement) &+ Int64(index * 8)
                    let value = try loaded(base, offset, at: address, &resolver)
                    if value.term != 0 { results.add(effect.register(index), value) }
                }
            } else if displacement == 0, base.term != 0, effect.firstRegister != 31 {
                let first = Int(effect.firstRegister)
                // LDRSW and LDURSW, then the loads that do not extend the sign: not LDPSW, LDTRSW and LDAPURSW.
                if word & 0xff80_0000 == 0xb980_0000 || word & 0xff80_0000 == 0xb880_0000 && word & 0xc00 != 0x800 {
                    let term = terms.number(.offset(base.term))
                    if term != 0 { results.add(first, SCValue(term: term, marks: base.over)) }
                } else if effect.width == 4, word & 0xffe0_0c00 != 0xb880_0800, word & 0xffe0_0c00 != 0x9980_0000,
                          word & 0xfe40_0000 != 0x6840_0000 {
                    let term = terms.number(.half(base.term))
                    if term != 0 { results.add(first, SCValue(term: term, marks: base.over)) }
                }
            }
        }

        guard Self.writesBase(word) else { return }
        var value = SCValue()
        let overwritten = !writes && !effect.vector
            && (0..<Int(effect.registerCount)).contains { effect.register($0) == rn }
        if !overwritten, let change = effect.step {
            value = sum(base, UInt64(bitPattern: Int64(change)))
        }
        results.add(rn, value)
    }

    /// §3, addresses that move: the sources of a 64-bit word that computes another value from registers, as bits.
    private static func computes(_ word: UInt32) -> UInt32 {
        guard word >> 31 != 0 else { return 0 }
        let noResult = word & 31 == 31
        func bit(_ shift: UInt32, _ counts31: Bool = false) -> UInt32 {
            let register = word >> shift & 31
            return register != 31 || counts31 ? 1 << register : 0
        }
        if word >> 26 & 7 == 4 {  // with an immediate
            switch word >> 23 & 7 {
            case 2: return word >> 29 & 1 != 0 && !noResult ? bit(5, true) : 0  // ADDS, SUBS
            case 3: return bit(5, true)  // ADDG, SUBG: a result of 31 is SP
            case 4: return noResult && word >> 29 & 3 == 3 ? 0 : bit(5)  // logical, 31 is SP but for ANDS
            case 6: return noResult ? 0 : bit(5)
            case 7: return noResult ? 0 : bit(5) | bit(16)
            default: return 0
            }
        }
        let form = word >> 21 & 0xff
        if noResult, form != 0x59 || word >> 29 & 1 != 0 { return 0 }  // ADD and SUB can give SP
        guard word >> 25 & 7 == 5, word >> 16 != 0xdac1, form != 0xd2 else { return 0 }
        if word & 0xffe0_ffe0 == 0xaa00_03e0 { return 0 }  // MOV of a register
        var sources = bit(5, form == 0x59)  // ADD and SUB with an extended register: 31 is SP
        if form != 0xd6 || word >> 30 & 1 == 0 { sources |= bit(16) }
        if word >> 24 & 31 == 0x1b { sources |= bit(10) }  // MADD, MSUB and their like
        return sources
    }

    /// A pre-index or post-index form.
    private static func writesBase(_ word: UInt32) -> Bool {
        switch word >> 27 & 7 {
        case 5: word >> 23 & 1 != 0
        case 7: word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
        case 1: word >> 26 & 1 != 0 && word >> 23 & 1 != 0
        default: false
        }
    }

    // MARK: Calls

    private mutating func callee(_ index: Int, _ resolver: inout SMResolver) throws -> Callee {
        if let known = callees[index] { return known }
        let body = program.body(index)
        try resolver.work.add(body.instructions.count)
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

    /// Whether `target` is in the callee table, and the term that it leaves in x0 with x0 as it is.
    private mutating func returned(_ target: UInt64, _ x0: Int32) -> (listed: Bool, term: Int32) {
        if let symbol = stubs[target] {
            switch symbol {
            case "swift_allocObject", "swift_initStackObject":
                // An address of class metadata is `metadata(T)` from the start.
                if case .metadata(let type) = terms[x0], isClass(type) { return (true, terms.number(.object(type))) }
                return (true, 0)
            case "swift_getObjectType", "swift_getAssociatedTypeWitness":
                return (true, terms.number(.metadata(.unnamed)))
            case "swift_getWitnessTable", "swift_getAssociatedConformanceWitness":
                return (true, terms.number(.witness))
            default:
                if symbol.utf8.starts(with: "$s".utf8), symbol.utf8.suffix(2).elementsEqual("Ma".utf8) {
                    return (true, terms.number(.metadata(.symbol(symbol))))
                }
                return (false, 0)
            }
        }
        if let type = accessors[target] { return (true, type.map { terms.number(.metadata($0)) } ?? 0) }
        return (false, 0)
    }

    private mutating func call(_ target: UInt64?, depth: Int, _ state: inout State,
                               _ resolver: inout SMResolver) throws {
        let index = target.flatMap { program.function(at: $0) }
        let row = target.map { returned($0, state.registers[0].term) }
        var known: Callee?
        if let index { known = try callee(index, &resolver) }
        if row?.listed != true, depth < 4, let body = known?.short {
            try resolver.work.add(body.instructions.count)
            for (position, instruction) in body.instructions.enumerated() {
                try step(instruction, body.address(position), &state, &resolver)
                guard let effect = instruction.effect else { continue }
                if effect.kind == .call || effect.kind == .callRegister || effect.kind == .branch {
                    try call(effect.target, depth: depth + 1, &state, &resolver)
                }
            }
        } else {
            for register in 0...18 { state.registers[register] = SCValue() }
            state.registers[30] = SCValue()
            state.forgetSlotsAboveLow()
            if let known {
                var lost = known.lost
                while lost != 0 {
                    state.registers[lost.trailingZeroBitCount] = SCValue()
                    lost &= lost - 1
                }
                if known.losesSlots { state.slots.removeAll() }
            }
            if let row { state.registers[0] = SCValue(term: row.term) }
        }
        state.registers[21] = SCValue()
        state.registers[22] = SCValue()
    }
}
