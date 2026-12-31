/// §3, registers that a walked callee restores: read from the words of the function, taken in order, whatever
/// the flow knows about SP. A distance counts from the SP that the function has at its entry.
struct SCRestores {
    let program: SDProgram
    let stubs: [UInt64: String]

    /// What a word does to SP and to the frame, by the rules that the function and those that it calls share.
    private struct Word {
        /// What it adds to SP.
        let step: Int64
        /// The bytes that it stores with base SP, from the SP before it.
        let stored: (offset: Int64, size: Int)?
    }

    /// Nil for a word that moves SP by no immediate, makes a value from SP, or stores at an offset or of a size
    /// that the word does not say.
    private func word(_ instruction: SDBody.Instruction, _ effect: ARM64Effect) -> Word? {
        let word = instruction.word
        let first = word >> 5 & 31
        let memory = effect.kind == .load || effect.kind == .store || effect.kind == .update
        var step: Int64 = 0
        if effect.writesSP {
            if word & 0xff80_03ff == 0x9100_03ff || word & 0xff80_03ff == 0xd100_03ff {
                // ADD and SUB SP, SP, #imm of 64 bits.
                let value = Int64(word >> 10 & 0xfff) << (word >> 22 & 1 != 0 ? 12 : 0)
                step = word >> 30 & 1 != 0 ? -value : value
            } else if memory, effect.rn == 31, let change = effect.step {
                step = Int64(change)
            } else {
                return nil
            }
        }
        // ADD, SUB, ADDS and SUBS with SP as a source, but for those that move SP and `ADD x29, SP, #k`.
        if first == 31 {
            if word & 0x1f80_0000 == 0x1100_0000 && !effect.writesSP && word & 0xff80_03ff != 0x9100_03fd { return nil }
            if word & 0x1fe0_0000 == 0x0b20_0000 { return nil }
            // PAC and AUT with SP as the modifier.
            if word >> 16 == 0xdac1 && word >> 10 & 63 < 8 { return nil }
        }
        var stored: (offset: Int64, size: Int)?
        if (effect.kind == .store || effect.kind == .update) && effect.rn == 31 {
            guard let offset = effect.offset, effect.size > 0 else { return nil }
            stored = (Int64(offset), Int(effect.size))
        }
        return Word(step: step, stored: stored)
    }

    /// Where the words with base SP keep x29 and what reads the frame there, on one function or way.
    private struct Frame {
        /// The distances at which a word stored x29.
        private var kept: [Int64] = []
        /// The loads and atomic words with base SP, with SP before each.
        private var read: [(effect: ARM64Effect, before: Int64)] = []

        mutating func add(_ effect: ARM64Effect, _ before: Int64) {
            guard effect.rn == 31 else { return }
            if effect.kind == .load || effect.kind == .update { read.append((effect, before)) }
            guard effect.kind == .store, !effect.vector, let offset = effect.offset else { return }
            for index in 0..<Int(effect.registerCount) where effect.register(index) == 29 {
                kept.append(before + Int64(offset) + Int64(index * 8))
            }
        }

        /// Whether a stored x29 comes out of the frame other than to x29 by a 64-bit load, or can.
        func givesAway(_ resolver: inout SMResolver) throws -> Bool {
            if kept.isEmpty { return false }
            let slots = Set(kept).sorted()
            for item in read {
                guard let offset = item.effect.offset, item.effect.size > 0 else { return true }
                let start = item.before + Int64(offset), end = start + Int64(item.effect.size)
                var low = 0, high = slots.count
                while low < high {
                    let middle = (low + high) / 2
                    if slots[middle] + 8 <= start { low = middle + 1 } else { high = middle }
                }
                while low < slots.count && slots[low] < end {
                    try resolver.work.add(1)
                    let effect = item.effect
                    let back = effect.kind == .load && !effect.vector && effect.width == 8
                        && (0..<Int(effect.registerCount)).contains {
                            effect.register($0) == 29 && start + Int64($0 * 8) == slots[low]
                        }
                    if !back { return true }
                    low += 1
                }
            }
            return false
        }
    }

    /// Whether the function leaves its caller's frame alone: it is followed up to its first call, `RET` or branch
    /// other than a `B`.
    private func leavesFrame(_ index: Int, _ resolver: inout SMResolver) throws -> Bool {
        var body = program.body(index)
        var position = 0
        var delta: Int64 = 0
        var followed = Set<UInt64>()
        var frame = Frame()
        /// The way ends here, with SP where it may be.
        func ends(_ passes: Bool) throws -> Bool { try passes && !frame.givesAway(&resolver) }
        while position < body.instructions.count {
            try resolver.work.add(1)
            let instruction = body.instructions[position]
            // x29 can hold an address in the frame of the caller.
            guard !instruction.isData, let effect = instruction.effect, !readsFramePointer(instruction, effect)
            else { return false }
            switch effect.kind {
            case .call, .callRegister, .branchIf, .branchRegister: return try ends(delta <= 0)
            case .return: return try ends(delta == 0)
            case .trap: return false
            case .branch:
                guard followed.insert(body.address(position)).inserted, let target = effect.target else {
                    return false
                }
                if stubs[target] != nil { return try ends(delta == 0) }
                guard let other = program.function(at: target), program.starts[other] == target else { return false }
                body = program.body(other)
                position = 0
            default:
                guard let found = self.word(instruction, effect) else { return false }
                if let stored = found.stored, delta + stored.offset + Int64(stored.size) > 0 { return false }
                frame.add(effect, delta)
                delta += found.step
                position += 1
            }
        }
        return false
    }

    /// The registers of x19 to x29 that the function restores, a bit for each.
    func registers(_ body: SDBody, _ resolver: inout SMResolver) throws -> UInt32 {
        let count = body.instructions.count
        guard count > 0, body.instructions[count - 1].effect?.kind == .return else { return 0 }
        var effects: [ARM64Effect] = []
        var before: [Int64] = []
        var stored: [(position: Int, offset: Int64, size: Int)] = []
        var delta: Int64 = 0
        var frame = Frame()
        var firstCall = count, lastCall = -1
        var framePointerSet = false
        for (position, instruction) in body.instructions.enumerated() {
            try resolver.work.add(1)
            guard !instruction.isData, let effect = instruction.effect,
                  let found = self.word(instruction, effect), !readsFramePointer(instruction, effect) else { return 0 }
            if effect.kind == .call || effect.kind == .callRegister {
                firstCall = min(firstCall, position)
                lastCall = position
            }
            if effect.kind == .call {
                guard let target = effect.target else { return 0 }
                if stubs[target] == nil {
                    guard let other = program.function(at: target), program.starts[other] == target,
                          try leavesFrame(other, &resolver) else { return 0 }
                }
            }
            effects.append(effect)
            before.append(delta)
            if let at = found.stored { stored.append((position, delta + at.offset, at.size)) }
            // What the function stores of x29 is its caller's, never an address in its own frame.
            if framePointerSet && effect.kind == .store && !effect.vector && effect.rn == 31
                && (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == 29 }) { return 0 }
            if effect.writes & 1 << 29 != 0 { framePointerSet = true }
            frame.add(effect, delta)
            delta += found.step
        }
        guard delta == 0, try !frame.givesAway(&resolver) else { return 0 }
        /// The place of the register in a 64-bit load or store with base SP.
        func slot(_ position: Int, _ register: Int) -> Int64? {
            let effect = effects[position]
            guard !effect.vector, effect.width == 8, effect.rn == 31, let offset = effect.offset,
                  let index = (0..<Int(effect.registerCount)).first(where: { effect.register($0) == register })
            else { return nil }
            return before[position] + Int64(offset) + Int64(index * 8)
        }
        var result: UInt32 = 0
        for register in 19...29 {
            let bit = UInt32(1) << UInt32(register)
            guard let first = effects.firstIndex(where: { $0.writes & bit != 0 }),
                  let last = effects.lastIndex(where: { $0.writes & bit != 0 }),
                  last > lastCall, effects[last].kind == .load, let e = slot(last, register), e + 8 <= 0,
                  let save = (0..<min(first, firstCall)).first(where: {
                      effects[$0].kind == .store && slot($0, register) == e
                  })
            else { continue }
            // From the save to the reload SP is never above e, and no other store reaches the slot.
            guard save < last, (save..<last).allSatisfy({ (before[$0 + 1]) <= e }),
                  !stored.contains(where: { $0.position != save && $0.offset < e + 8 && e < $0.offset + Int64($0.size) })
            else { continue }
            result |= bit
        }
        return result
    }

    /// Whether the word reads x29, other than to store the pair x29, x30 with base SP, or has it as its base.
    private func readsFramePointer(_ instruction: SDBody.Instruction, _ effect: ARM64Effect) -> Bool {
        let word = instruction.word
        switch effect.kind {
        case .call, .branch, .trap: return false
        case .callRegister, .branchRegister, .return:
            // The modifier of an authenticated form stands in the low bits.
            let modified = word & 0xffff_f800 == 0xd73f_0800 || word & 0xffff_f800 == 0xd71f_0800
            return effect.rn == 29 || modified && word & 31 == 29
        case .load, .store, .update:
            if effect.rn == 29 { return true }
            fallthrough
        default:
            guard SCOperands.reads(word, 29) else { return false }
            return !(effect.kind == .store && !effect.vector && effect.rn == 31 && effect.registerCount == 2
                     && effect.firstRegister == 29 && effect.secondRegister == 30)
        }
    }
}
