/// Contract 8.10: what a function of the image can receive, read from its own words: the registers of x0 to x8 and x20
/// that some path reads, or hands on, before a word writes them, and whether it can reach the stack arguments.
struct SwiftViewTreeReceives {
    struct Takes: Equatable {
        /// Bit n: xn is received.
        var registers: UInt32
        /// Whether the cells at `sp` are.
        var stack: Bool
    }

    /// x0 to x8 and x20.
    static let arguments: UInt32 = 0x1ff | 1 << 20
    private static let wordLimit = 4_096, depthLimit = 8

    private struct Path: Equatable {
        var alive: UInt32
        var sp: Int64?
        var frame: [Int: Int64]
        /// Where x20 stands saved, and the lowest address of the frame that a register was given.
        var save: Int64?
        var low: Int64?
    }

    private let program: SDProgram
    private let stubs: [UInt64: String]
    private var known: [UInt64: Takes] = [:]

    init(program: SDProgram, stubs: [UInt64: String]) {
        self.program = program
        self.stubs = stubs
    }

    mutating func of(_ target: UInt64, _ work: inout SMWork) throws -> Takes {
        try walk(target, [], &work)
    }

    private mutating func walk(_ target: UInt64, _ seen: [UInt64], _ work: inout SMWork) throws -> Takes {
        let all = Takes(registers: Self.arguments, stack: true)
        if let found = known[target] { return found }
        try work.add(1)
        if seen.contains(target) || seen.count >= Self.depthLimit { return all }
        guard let index = program.function(at: target) else { return all }
        if index + 1 < program.starts.count {
            let words = (program.starts[index + 1] &- target) / 4
            if words > UInt64(Self.wordLimit) { return all }
            try work.add(Int(words))
        }
        let body = program.body(index)
        let count = body.instructions.count
        if count > Self.wordLimit { return all }
        if index + 1 >= program.starts.count { try work.add(count) }

        var got: UInt32 = 0, stack = false, steps = 0
        var states: [Int: Path] = [0: Path(alive: Self.arguments, sp: 0, frame: [:])]
        var pending = [0]
        while let first = pending.popLast() {
            guard var path = states[first] else { continue }
            var position = first
            var successors: [Int] = []

            /// The save is no longer certain to come back: x20 counts as read.
            func spoiled() {
                if path.save != nil {
                    got |= 1 << 20
                    path.save = nil
                }
            }
            func everything() {
                spoiled()
                got |= path.alive
                stack = true
            }
            func callee(_ to: UInt64?) throws {
                var takes: UInt32 = Self.arguments
                var reads = true
                let name = to.flatMap { stubs[$0] }.map { String($0.drop { $0 == "_" }) }
                if let name, name == SwiftViewTreeSlots.stackProbe {
                    (takes, reads) = (0, false)
                } else if let name, SwiftViewTreeSlots.releases.contains(name)
                            || SwiftViewTreeSlots.retains.contains(name) {
                    (takes, reads) = (1, false)
                } else if let name {
                    let listed = SwiftViewTreeSlots.isAccessorImport(name) ? 4 : SwiftViewTreeSlots.runtime[name]
                    if let listed {
                        takes = (1 << UInt32(listed)) &- 1
                    } else if SwiftViewTreeThinSelf.symbols.contains(name) {
                        takes = Self.arguments & ~(1 << 20)
                    }
                    reads = listed == nil
                } else if let to {
                    let found = try walk(to, seen + [target], &work)
                    (takes, reads) = (found.registers, found.stack)
                }
                got |= path.alive & takes
                if reads, let sp = path.sp, sp != 0 { reads = false }  // its stack arguments are this body's own cells
                stack = stack || reads
            }

            while position >= 0 && position < count {
                steps += 1
                if steps > 4 * Self.wordLimit {
                    known[target] = all
                    return all
                }
                try work.add(1)
                let instruction = body.instructions[position]
                let word = instruction.word
                // Signing and authentication are no effect here.
                let signing = word & 0xffff_c000 == 0xdac1_0000 && word >> 10 & 63 <= 17
                let effect = signing ? nil : instruction.effect
                let kind = effect?.kind
                if kind == .return || kind == .trap { break }
                if instruction.isData {
                    everything()
                    break
                }
                if kind == .branchRegister || kind == .callRegister {  // the callee is not known
                    if path.low != nil { spoiled() }
                    got |= path.alive
                    stack = stack || path.sp == nil || path.sp == 0
                    if kind == .branchRegister { break }
                    position += 1
                    continue
                }
                if kind == .call {
                    try callee(effect?.target)
                    position += 1
                    continue
                }
                if kind == .branch {
                    if let inner = effect?.target.flatMap({ body.index(of: $0) }) {
                        successors = [inner]
                    } else {
                        try callee(effect?.target)
                    }
                    break
                }
                if kind == .branchIf {
                    got |= path.alive & Self.sources(word, .branchIf)
                    if let inner = effect?.target.flatMap({ body.index(of: $0) }) {
                        successors.append(inner)
                    } else {
                        try callee(effect?.target)
                    }
                    if position + 1 < count {
                        successors.append(position + 1)
                    } else {
                        try callee(body.address(position + 1))
                    }
                    break
                }
                guard let effect else {
                    if !(word & 0xffff_f01f == 0xd503_201f || word >> 16 == 0xdac1) {
                        everything()
                        break
                    }
                    position += 1
                    continue
                }
                let rn = effect.rn.map(Int.init)
                if kind == .load || kind == .store || kind == .update {
                    if !Self.modelledAccess(word) {  // it ends a save only where a frame address can reach it
                        if rn == 31 || rn.map({ path.frame[$0] != nil }) ?? false || path.low != nil { spoiled() }
                        got |= path.alive
                        stack = true
                        break
                    }
                    let base: Int64? = rn == 31 ? path.sp : rn.flatMap { path.frame[$0] }
                    if let rn, rn != 31 { got |= path.alive & (1 << UInt32(rn)) }
                    if word & 0x3b20_0c00 == 0x3820_0800 { got |= path.alive & (1 << (word >> 16 & 31)) }
                    let offset = effect.offset.map(Int64.init)
                    let at: Int64? = base.flatMap { held in offset.map { held &+ $0 } }
                    let registers = effect.registers
                    let width = Int64(effect.width)
                    let size = kind == .update ? max(Int64(effect.size), 1) : Int64(registers.count) * width
                    let framed = rn == 31 || base != nil
                    var hits = false
                    if let save = path.save, let at { hits = at < save &+ 8 && save < at &+ size }
                    if kind != .load {
                        if hits || path.save != nil && framed && at == nil { spoiled() }
                        for (i, register) in registers.enumerated() where path.alive >> UInt32(register) & 1 != 0 {
                            if register == 20, kind == .store, width == 8, !effect.vector, let at, path.save == nil,
                               path.low.map({ $0 > at &+ 8 * Int64(i) }) ?? true {
                                path.save = at &+ 8 * Int64(i)
                            } else {
                                got |= 1 << UInt32(register)
                            }
                        }
                        var written = effect.writes
                        for register in registers { written &= ~(1 << UInt32(register)) }
                        path.alive &= ~written
                    } else {
                        var restored: UInt32 = 0
                        if path.save != nil && framed && at == nil {
                            spoiled()
                        } else if hits, let save = path.save, let at {
                            for (i, register) in registers.enumerated() {
                                let place = at &+ Int64(i) * width
                                if register == 20 && width == 8 && !effect.vector && at &+ 8 * Int64(i) == save {
                                    restored |= 1 << 20
                                } else if place < save &+ 8 && save < place &+ width {
                                    got |= 1 << 20
                                }
                            }
                        }
                        path.alive &= ~(effect.writes & ~restored)
                        path.alive |= restored
                    }
                    // A load or store at or above the entry SP.
                    if let base, offset.map({ base &+ $0 &+ max(size, 1) > 0 }) ?? true { stack = true }
                    if rn == 31 && effect.step != 0 {
                        if let sp = path.sp, let step = effect.step {
                            path.sp = sp &+ Int64(step)
                        } else {
                            path.sp = nil
                            spoiled()
                        }
                    }
                    for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 { path.frame[register] = nil }
                } else {
                    let read = Self.sources(word, effect.kind)
                    got |= path.alive & read
                    var new: Int64?
                    if kind != .add && kind != .move || kind == .add && effect.value == nil {
                        var framed = read >> 31 & 1 != 0
                        for register in path.frame.keys where read >> UInt32(register) & 1 != 0 { framed = true }
                        if framed {
                            path.low = .min  // an address of the frame that is not known
                            stack = true
                            spoiled()
                        }
                    }
                    if (kind == .add || kind == .move) && word >> 31 == 1 {
                        if kind == .add, let value = effect.value {
                            let source: Int64? = rn == 31 ? path.sp : rn.flatMap { path.frame[$0] }
                            new = source.map { $0 &+ Int64(bitPattern: value) }
                        } else if kind == .move, let rm = effect.rm, rm != 31 {
                            new = path.frame[Int(rm)]
                        }
                    }
                    path.alive &= ~effect.writes
                    for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 { path.frame[register] = nil }
                    if effect.writesSP {
                        path.sp = effect.rd == 31 ? new : nil
                        if path.sp == nil {
                            stack = true
                            spoiled()
                        }
                    } else if let new, let rd = effect.rd {
                        path.frame[Int(rd)] = new
                        if new >= 0 { stack = true }
                        if rd != 29 {  // an address that can be handed on
                            path.low = path.low.map { min($0, new) } ?? new
                            if let save = path.save, new <= save { spoiled() }
                        }
                    }
                }
                position += 1
            }
            for successor in successors {
                var merged = path
                let old = states[successor]
                if let old {
                    try work.add(values: 1 + old.frame.count)
                    if let lowest = old.low { merged.low = path.low.map { min($0, lowest) } ?? lowest }
                    if path.save != old.save {  // saved on one path only, or in two places
                        merged.save = nil
                        got |= 1 << 20
                    }
                    merged.alive = old.alive | path.alive
                    if old.sp != path.sp {
                        merged.sp = nil
                        stack = true
                    }
                    merged.frame = old.frame.filter { path.frame[$0.key] == $0.value }
                }
                if merged != old {
                    states[successor] = merged
                    pending.append(successor)
                }
            }
        }
        let found = Takes(registers: got & Self.arguments, stack: stack)
        if seen.isEmpty { known[target] = found }
        return found
    }

    /// Is this load or store one of the listed ones: `LDR`, `LDUR`, `LDP`, `LDPSW`, `LDRS*`, the literal forms, `STR`,
    /// `STUR` and `STP`, of general or vector registers, with any addressing form?
    static func modelledAccess(_ word: UInt32) -> Bool {
        if word & 0x3b00_0000 == 0x1800_0000 { return true }  // literal
        if word & 0x3a00_0000 == 0x2800_0000 { return word >> 23 & 3 != 0 }  // pair; not LDNP and STNP
        if word & 0x3a00_0000 != 0x3800_0000 { return false }  // exclusives, ordered forms, vector structures
        if word >> 24 & 1 != 0 { return true }  // unsigned offset
        if word >> 21 & 1 != 0 { return word >> 10 & 3 == 2 }  // register offset; not atomics
        return word >> 10 & 3 != 2  // not the unprivileged LDTR and STTR
    }

    /// The general registers that a word of data processing reads, one bit each; bit 31 stands for `sp`, only where
    /// the word takes `sp`. A word that only sets flags has none.
    static func sources(_ word: UInt32, _ kind: ARM64Effect.Kind) -> UInt32 {
        let rd = word & 31, rn = word >> 5 & 31, rm = word >> 16 & 31, ra = word >> 10 & 31
        func one(_ register: UInt32) -> UInt32 { 1 << register }
        func general(_ registers: UInt32...) -> UInt32 {
            registers.reduce(0) { $1 == 31 ? $0 : $0 | 1 << $1 }
        }
        if kind == .vector || word >> 25 & 7 == 7 {  // a general register moved into a vector one
            let moved = word & 0x7f3f_fc00 == 0x1e27_0000 || word & 0x7f3e_fc00 == 0x1e22_0000
                || word & 0xbfe0_fc00 == 0x0e00_0c00 || word & 0xffe0_fc00 == 0x4e00_1c00
                || word & 0xffff_fc00 == 0x9eaf_0000
            return moved ? general(rn) : 0
        }
        let group = word >> 25 & 15
        if group == 8 || group == 9 {
            switch word >> 23 & 7 {
            case 2: return word >> 29 & 1 != 0 && rd == 31 ? 0 : one(rn)  // add, sub: `sp` as rn
            case 4: return word >> 29 & 3 == 3 && rd == 31 ? 0 : general(rn)
            case 5: return word >> 29 & 3 == 3 ? general(rd) : 0
            case 6: return word >> 29 & 3 == 1 ? general(rn, rd) : general(rn)
            case 7: return general(rn, rm)
            default: return 0
            }
        }
        if group != 5 && group != 13 { return 0 }
        if word >> 28 & 1 == 0 {
            if word >> 29 & 1 != 0 && rd == 31 { return 0 }  // TST, CMP, CMN
            if word >> 24 & 1 != 0 && word >> 21 & 1 != 0 { return one(rn) | general(rm) }  // extended: `sp` as rn
            return general(rn, rm)
        }
        if word >> 24 & 1 != 0 { return general(rn, rm, ra) }
        let family = word >> 21 & 7
        if family == 2 { return 0 }  // CCMN, CCMP
        if family == 6 && word >> 30 & 1 != 0 { return general(rn) }
        return general(rn, rm)
    }
}
