/// What a call of a function of the image does not keep (§4.3, rule 2): its own losses, those of the functions
/// that it ends into by `B`, and those of the functions that these call; and the registers of x19 to x29 that it, or
/// a function that it reaches, reads of the caller. The compiler's outliner makes functions that do not keep the
/// calling convention. Each function is decoded for this once in an image.
final class SDCallLosses {
    struct Loss: Equatable {
        /// The registers of x19 to x28 that are lost, one bit each.
        var registers: UInt32 = 0
        /// Whether the call can write the frame of its caller without being given an address in it.
        var frame = false
        /// Whether a word of the function, or one along its final `B`s, is refused.
        var refused = false
        /// The registers of x19 to x29 that the call receives, one bit each.
        var received: UInt32 = 0
        /// Whether it can write through the x29 that it receives: every slot.
        var throughFrame = false
    }

    /// What the words of one function say.
    private struct Facts {
        /// Its own losses.
        var loss = Loss()
        /// The registers that it stores, and those that it writes only by loading them back from the frame.
        var saved: UInt32 = 0, loaded: UInt32 = 0
        /// Its own losses by another word than such a load.
        var replaced: UInt32 = 0
        var holdsRefusedWord = false
        /// Whether it stores with the stack pointer as the base and none of its words writes it.
        var spills = false
        /// Whether no word but the last is a branch, a return or a trap.
        var straight = true
        /// The function that the final `B` leads to.
        var next: Int?
        /// The registers of x19 to x29 that its words read without a store of the register in it, and bit 30 when
        /// x29 is one of them and not as the base of a load.
        var read: UInt32 = 0
        /// The functions that its `B`s and conditional branches lead to, and those that it calls.
        var leads = Set<Int>(), calls = Set<Int>()
    }

    /// What a function and all that it reaches read, as `Facts.read` has it, what it and all that it calls lose, and
    /// what of it is lost by another word than a load from the frame, on any way.
    private struct Reach: Equatable {
        var read: UInt32 = 0, lost: UInt32 = 0, replaced: UInt32 = 0
    }

    /// x19 to x28.
    static let registers: UInt32 = 0x1ff8_0000
    /// x19 to x29.
    private static let kept: UInt32 = 0x3ff8_0000

    private var losses: [Int: (strict: Loss, assumed: Loss)] = [:]
    private var ends: [Int: (loss: Loss, spills: Bool)] = [:]
    private var facts: [Int: Facts] = [:]
    private var shorts: [Int: SDBody?] = [:]
    private var reached: [Int: Reach] = [:]
    /// The same with the assumption of §7.1.
    private var reachedAssuming: [Int: Reach] = [:]
    private var writes: [Int: SDFrameWrites] = [:]
    private var above: [Int: Int64] = [:]

    /// The loss of a call of the function `index`, and what it is with the assumption of §7.1: no function writes
    /// its caller's frame or replaces a register, except where the words say so without a distance. What is made
    /// for the second only counts from zero, so that the first does not depend on it; nil for it is a limit.
    func of(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws -> (strict: Loss, assumed: Loss?) {
        if let known = losses[index] { return (known.strict, known.assumed) }
        let reach = try reaches(index, program, &work, assuming: false)
        let (end, spills) = try toTheEnd(index, program, &work)
        var loss = end
        loss.registers = reach.lost
        loss.received = reach.read & Self.kept
        loss.throughFrame = reach.read >> 30 & 1 != 0
        let above = try writtenAbove(index, program, &work) > 0
        loss.frame = loss.refused || above
        var separate = SMWork()
        guard let other = try? reaches(index, program, &separate, assuming: true) else { return (loss, nil) }
        var assumed = loss
        assumed.registers = other.lost
        assumed.received = other.read & Self.kept
        assumed.throughFrame = other.read >> 30 & 1 != 0
        assumed.frame = loss.refused || above && spills
        losses[index] = (loss, assumed)
        return (loss, assumed)
    }

    /// The loss of the function `index` and its final `B`s alone, and whether one of them spills.
    private func toTheEnd(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws
        -> (loss: Loss, spills: Bool) {
        if let known = ends[index] { return known }
        var loss = Loss()
        var spills = false
        var next: Int? = index
        var seen = Set<Int>()
        var straight = true
        var saved: UInt32 = 0
        while let current = next, seen.insert(current).inserted {
            try work.add(1)
            let found = try facts(current, program, &work)
            // Behind a function with another branch only one with a refused word counts.
            if straight || found.holdsRefusedWord {
                // What a function before this one stored comes back in the epilogue that they share.
                loss.registers |= found.loss.registers & ~(saved & found.loaded)
                saved |= found.saved
                spills = spills || found.spills
            }
            loss.refused = loss.refused || found.holdsRefusedWord
            straight = straight && found.straight
            next = found.next
        }
        ends[index] = (loss, spills)
        return (loss, spills)
    }

    /// What the function `index` and all that it reaches read and lose, without the registers that a function
    /// before on the way, or the one itself, has stored, but with what one behind a `B` or a conditional branch
    /// replaces: the least solution over those functions. With the assumption of §7.1 nothing counts as replaced.
    private func reaches(_ index: Int, _ program: SDProgram, _ work: inout SMWork, assuming: Bool) throws -> Reach {
        let memo = assuming ? reachedAssuming : reached
        if let known = memo[index] { return known }
        var open: [(index: Int, stored: UInt32, leads: Set<Int>, calls: Set<Int>, next: Int?)] = []
        var found: [Int: Reach] = [:]
        var pending = [index]
        while let current = pending.popLast() {
            if found[current] != nil || memo[current] != nil { continue }
            let own = try facts(current, program, &work)
            // Of a call nothing is open behind a function that stores them all.
            let calls = own.saved & Self.kept == Self.kept ? [] : own.calls
            try work.add(1 + own.leads.count + calls.count)
            found[current] = Reach(read: own.read, lost: try toTheEnd(current, program, &work).loss.registers,
                                   replaced: assuming ? 0 : own.replaced)
            // A function that stores x29 has one of its own.
            open.append((current, own.saved | (own.saved >> 29 & 1) << 30, own.leads, calls,
                         own.straight ? own.next : nil))
            pending += own.leads.union(calls)
        }
        var changed = true
        while changed {
            changed = false
            for (current, stored, leads, calls, next) in open.reversed() {
                try work.add(1 + leads.count + calls.count)
                var reach = found[current] ?? Reach()
                for other in leads {
                    guard let behind = found[other] ?? memo[other] else { continue }
                    reach.read |= behind.read & ~stored
                    reach.lost |= behind.replaced | (other == next ? behind.lost & ~stored : 0)
                    reach.replaced |= behind.replaced
                }
                for other in calls {
                    guard let behind = found[other] ?? memo[other] else { continue }
                    reach.read |= behind.read & ~stored
                    reach.lost |= behind.lost & ~stored
                    reach.replaced |= behind.replaced & ~stored
                }
                if reach != found[current] {
                    found[current] = reach
                    changed = true
                }
            }
        }
        if assuming {
            reachedAssuming.merge(found) { known, _ in known }
        } else {
            reached.merge(found) { known, _ in known }
        }
        return found[index] ?? Reach()
    }

    /// How far above SP at its start the function `index` writes, with the functions that it calls or goes on to:
    /// the least solution over those functions.
    func writtenAbove(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws -> Int64 {
        if let known = above[index] { return known }
        var open: [(index: Int, calls: Set<SDFrameWrites.Call>)] = []
        var found: [Int: Int64] = [:]
        var pending = [index]
        while let current = pending.popLast() {
            if found[current] != nil || above[current] != nil { continue }
            if writes[current] == nil {
                try work.add(program.wordCount(current))
                writes[current] = try SDFrameWrites(current, program, &work)
            }
            let own = writes[current]!
            try work.add(1 + own.calls.count)
            found[current] = own.above
            open.append((current, own.calls))
            pending += own.calls.map(\.function)
        }
        var changed = true
        while changed {
            changed = false
            for (current, calls) in open.reversed() {
                try work.add(1 + calls.count)
                var value = found[current] ?? 0
                for call in calls where value < SDFrameWrites.far {
                    let beyond = found[call.function] ?? above[call.function] ?? 0
                    if beyond == SDFrameWrites.far || beyond > 0 && call.at == nil {
                        value = SDFrameWrites.far
                    } else if beyond > 0, let at = call.at {
                        value = max(value, min(at &+ beyond, SDFrameWrites.far))
                    }
                    // An address in a register that the function reads is given to it.
                    if call.held != 0, try reaches(call.function, program, &work, assuming: false).read & call.held != 0 {
                        value = SDFrameWrites.far
                    }
                }
                if value != found[current] {
                    found[current] = value
                    changed = true
                }
            }
        }
        above.merge(found) { known, _ in known }
        return found[index] ?? 0
    }

    /// The registers of x19 to x29 that a word reads, where an 8-byte store into the frame reads its base only.
    private static func reads(_ word: UInt32, _ effect: ARM64Effect) -> UInt32 {
        let base = (1 as UInt32) << (word >> 5 & 31)
        if effect.kind == .branchRegister || effect.kind == .callRegister || effect.kind == .store && !effect.vector
            && effect.width == 8 && (effect.rn == 29 || effect.rn == 31) { return base & kept }
        // The fields that can name a source; those of a CASP name pairs.
        let pairs = (1 as UInt32) << (word & 31) | 1 << (word >> 16 & 31)
        var named = (base | pairs | pairs << 1 | 1 << (word >> 10 & 31)) & kept, found: UInt32 = 0
        while named != 0 {
            let register = named.trailingZeroBitCount
            named &= named - 1
            if SCOperands.reads(word, register) { found |= 1 << UInt32(register) }
        }
        return found
    }

    /// Whether x29 is the base of this load and nothing else in it.
    private static func loadsFromFrame(_ word: UInt32, _ effect: ARM64Effect) -> Bool {
        effect.kind == .load && effect.rn == 29 && !(word & 0x3b20_0c00 == 0x3820_0800 && word >> 16 & 31 == 29)
    }

    /// The body of a function that the flow goes through (§4.3, rule 1). Each function is decoded for this once.
    func short(_ index: Int, _ program: SDProgram, charge: (Int) throws -> Void) rethrows -> SDBody? {
        if let known = shorts[index] { return known }
        try charge(program.wordCount(index))
        let body = program.body(index)
        let found = SDAddressFlow.isShort(body) ? body : nil
        shorts[index] = .some(found)
        return found
    }

    private func facts(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws -> Facts {
        if let known = facts[index] { return known }
        try work.add(program.wordCount(index))
        let instructions = program.body(index).instructions
        var found = Facts()
        var written: UInt32 = 0, saved: UInt32 = 0, other: UInt32 = 0, read: UInt32 = 0
        var storesAtSP = false, writesSP = false
        for (position, instruction) in instructions.enumerated() where !instruction.isData {
            guard let effect = instruction.effect else {  // it can write every register and every slot
                found.holdsRefusedWord = true
                written = .max
                other = .max
                read = Self.kept | 1 << 30
                continue
            }
            let reads = Self.reads(instruction.word, effect)
            read |= reads
            if reads >> 29 & 1 != 0, !Self.loadsFromFrame(instruction.word, effect) { read |= 1 << 30 }
            if effect.kind == .call || effect.kind == .branch || effect.kind == .branchIf,
               let target = effect.target, let other = program.function(at: target) {
                if effect.kind == .call { found.calls.insert(other) } else { found.leads.insert(other) }
            }
            written |= effect.writes
            let framed = !effect.vector && effect.width == 8 && (effect.rn == 29 || effect.rn == 31)
            if !(effect.kind == .load && framed) { other |= effect.writes }
            if effect.writesSP { writesSP = true }
            if (effect.kind == .store || effect.kind == .update) && effect.rn == 31 { storesAtSP = true }
            let last = position == instructions.count - 1
            switch effect.kind {
            case .store where framed:
                for register in effect.registers { saved |= 1 << UInt32(register) }
            case .branch where last: found.next = effect.target.flatMap { program.function(at: $0) }
            case .branch, .branchIf, .branchRegister, .return, .trap: if !last { found.straight = false }
            default: break
            }
        }
        found.loss = Loss(registers: written & ~saved & Self.registers)
        found.read = read & ~(saved | (saved >> 29 & 1) << 30)
        found.saved = saved
        found.spills = storesAtSP && !writesSP
        found.loaded = written & ~other
        found.replaced = other & ~saved & Self.registers
        facts[index] = found
        return found
    }
}
