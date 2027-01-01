/// What a call of a function of the image does not keep (§4.3, rule 2): its own losses and those of the functions
/// that it ends into by `B`. The compiler's outliner makes functions that do not keep the calling convention, and
/// those are straight. Each function is decoded for this once in an image.
final class SDCallLosses {
    struct Loss: Equatable {
        /// The registers of x19 to x28 that are lost, one bit each.
        var registers: UInt32 = 0
        /// Whether the call can write the frame of its caller without being given an address in it.
        var frame = false
        /// Whether a word of the function, or one along its final `B`s, is refused.
        var refused = false
    }

    /// What the words of one function say.
    private struct Facts {
        /// Its own losses.
        var loss = Loss()
        /// The registers that it stores, and those that it writes only by loading them back from the frame.
        var saved: UInt32 = 0, loaded: UInt32 = 0
        var holdsRefusedWord = false
        /// Whether no word but the last is a branch, a return or a trap.
        var straight = true
        /// The function that the final `B` leads to.
        var next: Int?
    }

    /// x19 to x28.
    static let registers: UInt32 = 0x1ff8_0000

    private var losses: [Int: Loss] = [:]
    private var facts: [Int: Facts] = [:]
    private var shorts: [Int: SDBody?] = [:]

    /// The loss of a call of the function `index`.
    func of(_ index: Int, _ program: SDProgram, _ work: inout SMWork) throws -> Loss {
        if let known = losses[index] { return known }
        var loss = Loss()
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
                loss.frame = loss.frame || found.loss.frame
            }
            loss.refused = loss.refused || found.holdsRefusedWord
            straight = straight && found.straight
            next = found.next
        }
        losses[index] = loss
        return loss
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
        var written: UInt32 = 0, saved: UInt32 = 0, other: UInt32 = 0
        var storesAtSP = false, writesSP = false
        for (position, instruction) in instructions.enumerated() where !instruction.isData {
            guard let effect = instruction.effect else {  // it can write every register and every slot
                found.holdsRefusedWord = true
                written = .max
                other = .max
                continue
            }
            written |= effect.writes
            let framed = !effect.vector && effect.width == 8 && (effect.rn == 29 || effect.rn == 31)
            if !(effect.kind == .load && framed) { other |= effect.writes }
            if effect.writesSP { writesSP = true }
            let last = position == instructions.count - 1
            switch effect.kind {
            case .store, .update:
                if effect.rn == 31 { storesAtSP = true }
                if effect.kind == .store, framed {
                    for register in effect.registers { saved |= 1 << UInt32(register) }
                }
            case .branch where last: found.next = effect.target.flatMap { program.function(at: $0) }
            case .branch, .branchIf, .branchRegister, .return, .trap: if !last { found.straight = false }
            default: break
            }
        }
        found.loss = Loss(registers: written & ~saved & Self.registers,
                          frame: found.holdsRefusedWord || storesAtSP && !writesSP)
        found.saved = saved
        found.loaded = written & ~other
        facts[index] = found
        return found
    }
}
