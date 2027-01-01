/// Contract 8.10: what a function of the image can receive, read from its own words: the registers of x0 to x8 and x20
/// that some path reads, or hands on, before a word writes them, and whether it can reach the stack arguments.
struct SwiftViewTreeReceives {
    struct Takes: Equatable {
        /// Bit n: xn is received.
        var registers: UInt32
        /// How many bytes above its entry `sp` it can read: 0 none, `unbounded` any number.
        var reach: Int64
    }

    static let unbounded: Int64 = 1 << 30
    private static let reachLimit: Int64 = 4_096

    /// x0 to x8 and x20.
    static let arguments: UInt32 = 0x1ff | 1 << 20
    private static let wordLimit = 4_096
    private static let worst = Takes(registers: arguments, reach: unbounded)

    private struct Path: Equatable {
        var alive: UInt32
        var sp: Int64?
        var frame: [Int: Int64]
        /// The registers that hold an address of the frame, not known where.
        var adrift: UInt32 = 0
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

    /// The least fixpoint over the call graph: every function starts with nothing, and one that called a function
    /// whose result has grown is walked again.
    mutating func of(_ target: UInt64, _ work: inout SMWork) throws -> Takes {
        if let found = known[target] { return found }
        let nothing = Takes(registers: 0, reach: 0), done = known
        var open: [UInt64: Takes] = [target: nothing]
        var callers: [UInt64: Set<UInt64>] = [:]
        var pending = [target], queued: Set<UInt64> = [target]
        while let at = pending.popLast() {
            queued.remove(at)
            let found = try walk(at, &work) { to in
                if let settled = done[to] { return settled }
                callers[to, default: []].insert(at)
                if let now = open[to] { return now }
                open[to] = nothing
                pending.append(to)
                queued.insert(to)
                return nothing
            }
            let before = open[at] ?? nothing
            let grown = Takes(registers: before.registers | found.registers, reach: max(before.reach, found.reach))
            if grown != before {
                open[at] = grown
                for caller in (callers[at] ?? []).sorted() where queued.insert(caller).inserted {
                    pending.append(caller)
                }
            }
        }
        known.merge(open) { first, _ in first }
        return known[target] ?? Self.worst
    }

    /// One walk of the function at `target`, with what `asked` says of the functions that it calls.
    private func walk(_ target: UInt64, _ work: inout SMWork, _ asked: (UInt64) -> Takes) throws -> Takes {
        try work.add(1)
        guard let index = program.function(at: target) else { return Self.worst }
        if index + 1 < program.starts.count {
            if (program.starts[index + 1] &- target) / 4 > UInt64(Self.wordLimit) { return Self.worst }
        }
        let body = program.body(index)
        let count = body.instructions.count
        if count > Self.wordLimit { return Self.worst }
        try work.add(count)

        var got: UInt32 = 0, reach: Int64 = 0, steps = 0
        var states: [Int: Path] = [0: Path(alive: Self.arguments, sp: 0, frame: [:])]
        var pending = [0]
        while let first = pending.popLast() {
            guard var path = states[first] else { continue }
            var position = first
            var successors: [Int] = []

            /// So many bytes above the entry `sp` can be read.
            func reaches(_ count: Int64) {
                if count > reach { reach = count <= Self.reachLimit ? count : Self.unbounded }
            }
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
                reaches(Self.unbounded)
            }
            /// An address of the frame goes where it is not followed: the stack cells are within reach, and no
            /// save of x20 holds.
            func exposed() {
                spoiled()
                reaches(Self.unbounded)
                path.low = .min
            }
            /// A callee is handed an address of the frame that is not known in one of the registers that it takes: a
            /// callee on no list, in any of x0 to x28.
            func handed(_ registers: UInt32 = 0x1fff_ffff) {
                if path.adrift & registers != 0 { exposed() }
            }
            func callee(_ to: UInt64?) throws {
                var takes: UInt32 = Self.arguments
                var above = Self.unbounded, own = false
                let name = to.flatMap { stubs[$0] }.map { String($0.drop { $0 == "_" }) }
                if let name, name == SwiftViewTreeSlots.stackProbe {
                    (takes, above) = (0, 0)
                } else if let name, SwiftViewTreeSlots.releases.contains(name)
                            || SwiftViewTreeSlots.retains.contains(name) {
                    (takes, above) = (1, 0)
                    handed(takes)
                } else if let name {
                    let listed = SwiftViewTreeSlots.isAccessorImport(name) ? 4 : SwiftViewTreeSlots.runtime[name]
                    if let listed {
                        (takes, above) = ((1 << UInt32(listed)) &- 1, 0)
                    } else if SwiftViewTreeThinSelf.symbols.contains(name) {
                        takes = Self.arguments & ~(1 << 20)
                    }
                    if listed == nil { handed() } else { handed(takes) }
                } else {
                    handed()
                    if let to {
                        let found = asked(to)
                        (takes, above, own) = (found.registers, found.reach, true)
                    }
                }
                got |= path.alive & takes
                // A helper that reads through its `sp` while ours is below the entry can read what is saved.
                if own && above > 0 && path.sp != 0 { spoiled() }
                guard above > 0 else { return }
                if let sp = path.sp {
                    if own {  // what lies above this body's entry `sp`, and no more
                        reaches(above == Self.unbounded ? above : above &+ sp)
                    } else if sp == 0 {  // an import reads arguments of its own, which are this body's cells
                        reaches(Self.unbounded)
                    }
                } else {
                    reaches(Self.unbounded)
                }
            }

            /// After a call, what it does not keep holds no known address of the frame: one that is not known where
            /// the call was handed such an address, or one was stored or lost before; else none.
            func returned(_ to: UInt64?) throws {
                var changed: UInt32 = 0x7ffff | 1 << 30  // x0 to x18 and x30
                let name = to.flatMap { stubs[$0] }.map { String($0.drop { $0 == "_" }) }
                if name == SwiftViewTreeSlots.stackProbe {
                    changed = 1 << 9 | 1 << 16 | 1 << 17 | 1 << 30
                } else if let name {
                    if SwiftViewTreeSlots.retains.contains(name) { changed &= ~1 }
                } else if let index = to.flatMap({ program.function(at: $0) }) {
                    changed |= try program.viewLosses(index, &work).registers & 0x1ff8_0000
                }
                var held = path.adrift
                for register in path.frame.keys { held |= 1 << UInt32(register) }
                let unknown = held & Self.arguments != 0 || path.low == .min
                for register in 0..<31 where changed >> UInt32(register) & 1 != 0 { path.frame[register] = nil }
                path.adrift = unknown ? path.adrift | changed : path.adrift & ~changed
            }

            while position >= 0 && position < count {
                steps += 1
                if steps > 4 * Self.wordLimit { return Self.worst }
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
                    handed()
                    if path.low != nil { spoiled() }
                    got |= path.alive
                    reaches(Self.unbounded)
                    if kind == .branchRegister { break }
                    try returned(nil)
                    position += 1
                    continue
                }
                if kind == .call {
                    try callee(effect?.target)
                    try returned(effect?.target)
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
                if kind == .branchIf {  // a test gives no address away: the register is not read
                    if let inner = effect?.target.flatMap({ body.index(of: $0) }) {
                        successors.append(inner)
                    } else {
                        try callee(effect?.target)
                    }
                    if position + 1 < count {
                        successors.append(position + 1)
                    } else {
                        everything()
                    }
                    break
                }
                guard let effect else {
                    if !(word & 0xffff_f01f == 0xd503_201f || word >> 16 == 0xdac1) {
                        everything()  // on this path nothing can be added to that
                        break
                    }
                    position += 1
                    continue
                }
                let rn = effect.rn.map(Int.init)
                if kind == .load || kind == .store || kind == .update {
                    // `STLR Xt, [Xn]`, as lazy witness table accessors have it: a store of 8 bytes.
                    if word & 0xffff_fc00 == 0xc89f_fc00, let rn, rn != 31, path.frame[rn] == nil,
                       path.adrift >> UInt32(rn) & 1 == 0 {
                        let rt = Int(word & 31)
                        got |= path.alive & (1 << UInt32(rn) | (rt == 31 ? 0 : 1 << UInt32(rt)))
                        if rt != 31 && (path.frame[rt] != nil || path.adrift >> UInt32(rt) & 1 != 0) { exposed() }
                        position += 1
                        continue
                    }
                    if !Self.modelledAccess(word) {
                        everything()
                        break
                    }
                    let base: Int64? = rn == 31 ? path.sp : rn.flatMap { path.frame[$0] }
                    if let rn, rn != 31 { got |= path.alive & (1 << UInt32(rn)) }
                    if let rn, rn != 31, path.adrift >> UInt32(rn) & 1 != 0 { exposed() }
                    if word & 0x3b20_0c00 == 0x3820_0800 {
                        let indexing = word >> 16 & 31
                        got |= path.alive & (1 << indexing)
                        if indexing != 31 && path.adrift >> indexing & 1 != 0 { exposed() }
                    }
                    let offset = effect.offset.map(Int64.init)
                    let at: Int64? = base.flatMap { held in offset.map { held &+ $0 } }
                    let registers = effect.registers
                    let width = Int64(effect.width)
                    let size = kind == .update ? max(Int64(effect.size), 1) : Int64(registers.count) * width
                    let framed = rn == 31 || base != nil
                    var hits = false
                    if let save = path.save, let at { hits = at < save &+ 8 && save < at &+ size }
                    if kind != .load {
                        if !effect.vector || kind != .store {
                            for register in registers where register != 31
                                && (path.frame[Int(register)] != nil || path.adrift >> UInt32(register) & 1 != 0) {
                                exposed()
                            }
                        }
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
                    if let base { reaches(offset.map { base &+ $0 &+ max(size, 1) } ?? Self.unbounded) }
                    if rn == 31 && effect.step != 0 {
                        if let sp = path.sp, let step = effect.step {
                            path.sp = sp &+ Int64(step)
                        } else {
                            path.sp = nil
                            reaches(Self.unbounded)
                            spoiled()
                        }
                    }
                    let held = rn.map { $0 != 31 && path.adrift >> UInt32($0) & 1 != 0 } ?? false
                    for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 { path.frame[register] = nil }
                    path.adrift &= ~effect.writes
                    // Write-back keeps the base an address of the frame.
                    if let rn, rn != 31, effect.step != 0, effect.writes >> UInt32(rn) & 1 != 0,
                       !(kind == .load && registers.contains { Int($0) == rn }), base != nil || held {
                        if let base, let step = effect.step {
                            let moved = base &+ Int64(step)
                            path.frame[rn] = moved
                            if moved >= 0 { reaches(Self.unbounded) }
                            if rn != 29 {
                                path.low = path.low.map { min($0, moved) } ?? moved
                                if let save = path.save, moved <= save { spoiled() }
                            }
                        } else {
                            path.adrift |= 1 << UInt32(rn)
                        }
                    }
                } else {
                    let read = Self.sources(word, effect.kind)
                    got |= path.alive & read
                    var new: Int64?
                    if read & path.adrift != 0 { exposed() }
                    var framed = read >> 31 & 1 != 0
                    for register in path.frame.keys where read >> UInt32(register) & 1 != 0 { framed = true }
                    framed = framed || read & path.adrift != 0
                    // A word that no offset can follow: what it makes of the address can be anywhere at once.
                    if kind != .add && kind != .move || kind == .add && effect.value == nil, framed { exposed() }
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
                    path.adrift &= ~effect.writes
                    // An address of the frame that no case follows.
                    if framed && new == nil && !effect.writesSP {
                        if effect.writes & 0x7fff_ffff != 0 {
                            path.adrift |= effect.writes & 0x7fff_ffff
                        } else {
                            exposed()
                        }
                    }
                    if effect.writesSP {
                        path.sp = effect.rd == 31 ? new : nil
                        if path.sp == nil {
                            reaches(Self.unbounded)
                            spoiled()
                        }
                    } else if let new, let rd = effect.rd {
                        path.frame[Int(rd)] = new
                        if new >= 0 { reaches(Self.unbounded) }
                        if rd != 29 {  // an address that can be handed on
                            path.low = path.low.map { min($0, new) } ?? new
                            if let save = path.save, new <= save { spoiled() }
                        }
                    }
                }
                position += 1
            }
            if position >= count { everything() }  // it runs off the end
            for successor in successors {
                var merged = path
                let old = states[successor]
                if let old {
                    if let lowest = old.low { merged.low = path.low.map { min($0, lowest) } ?? lowest }
                    if path.save != old.save {  // saved on one path only, or in two places
                        merged.save = nil
                        got |= 1 << 20
                    }
                    merged.alive = old.alive | path.alive
                    if old.sp != path.sp {
                        merged.sp = nil
                        reaches(Self.unbounded)
                    }
                    merged.frame = old.frame.filter { path.frame[$0.key] == $0.value }
                    var drifted = old.adrift | path.adrift
                    for register in Set(old.frame.keys).union(path.frame.keys) where merged.frame[register] == nil {
                        drifted |= 1 << UInt32(register)
                    }
                    merged.adrift = drifted
                }
                if merged != old {
                    states[successor] = merged
                    pending.append(successor)
                }
            }
        }
        return Takes(registers: got & Self.arguments, reach: reach)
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
                || word & 0x7f3e_0000 == 0x1e02_0000  // SCVTF and UCVTF with a number of fraction bits
            return moved ? general(rn) : 0
        }
        if word & 0xfff0_0000 == 0xd510_0000 { return general(rd) }  // MSR of a register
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
