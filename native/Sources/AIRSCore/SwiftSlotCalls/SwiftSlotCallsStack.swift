/// §3, stack blocks: the words that copy the stack pointer to a register and so do not lower `low`.
enum SCStack {
    /// The addresses of the `MOV Xa, SP` words that are for a block, or that write a base register.
    static func quiet(_ body: SDBody, _ leader: [Bool]) -> Set<UInt64> {
        let count = body.instructions.count
        var result = Set<UInt64>()
        var copies: [(position: Int, register: Int)] = []
        for position in 0..<count where !body.instructions[position].isData {
            let word = body.instructions[position].word
            if word & 0xffff_ffe0 == 0x9100_03e0, word & 31 != 31 { copies.append((position, Int(word & 31))) }
        }
        if copies.isEmpty { return result }
        var bases: [Int: Bool] = [:]
        for copy in copies {
            var isBase = false
            if (19...28).contains(copy.register) {
                if let known = bases[copy.register] { isBase = known }
                else {
                    isBase = isBaseRegister(body, copy.register)
                    bases[copy.register] = isBase
                }
            }
            if isBase || isForBlock(body, copy.position, copy.register, leader) {
                result.insert(body.address(copy.position))
            }
        }
        return result
    }

    private static func isForBlock(_ body: SDBody, _ copy: Int, _ register: Int, _ leader: [Bool]) -> Bool {
        let count = body.instructions.count
        var position = copy + 1
        while position < count, !leader[position], !reads(body.instructions[position], register) {
            // Written again before anything read it.
            if names(body.instructions[position], register) { return false }
            position += 1
        }
        guard position < count, !leader[position] else { return false }
        let sub = body.instructions[position]
        // SUB or SUBS with a register, shifted or extended.
        guard !sub.isData, sub.word & 0xdf20_0000 == 0xcb00_0000 || sub.word & 0xdfe0_0000 == 0xcb20_0000,
              Int(sub.word >> 5 & 31) == register else { return false }
        let result = Int(sub.word & 31)
        var rewritten = names(sub, register)
        var next = position + 1
        while !rewritten {
            guard next < count, !leader[next], !reads(body.instructions[next], register) else { return false }
            rewritten = names(body.instructions[next], register)
            next += 1
        }
        // To SP by the SUB itself, which the extended form can name, or by a MOV SP behind it.
        if result == 31 { return sub.word & 0xffe0_0000 == 0xcb20_0000 }
        next = position + 1
        while next < count, !leader[next] {
            let instruction = body.instructions[next]
            if !instruction.isData, instruction.word == 0x9100_001f | UInt32(result) << 5 { return true }
            if names(instruction, result) { return false }
            next += 1
        }
        return false
    }

    /// Whether the effect of the word names the register as written. A call writes none here.
    private static func names(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, let effect = instruction.effect,
              effect.kind != .call, effect.kind != .callRegister else { return false }
        return effect.writes & (1 << UInt32(register)) != 0
    }

    /// Whether the word may read the register. A word that is not understood reads it.
    private static func reads(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        let word = instruction.word
        let first = Int(word >> 5 & 31), second = Int(word >> 16 & 31), third = Int(word >> 10 & 31)
        let own = Int(word & 31)
        let argument = register <= 8 || register == 15 || register == 20
        switch effect.kind {
        case .call, .branch: return effect.kind == .call && argument
        case .callRegister, .branchRegister, .return:
            return argument || first == register || (word >> 24 & 1 != 0 && own == register)
        case .branchIf: return word & 0x7c00_0000 == 0x3400_0000 && own == register
        case .constant: return word & 0x7f80_0000 == 0x7280_0000 && own == register
        case .move: return effect.rm.map(Int.init) == register
        case .add: return effect.rn.map(Int.init) == register
        case .load, .store, .update:
            if effect.rn.map(Int.init) == register { return true }
            if effect.offset == nil && effect.rn != nil && second == register { return true }
            return effect.kind != .load && !effect.vector && effect.registers.contains(register)
        default:
            // BFM and the pointer words read the register that they write.
            if (word & 0x7f80_0000 == 0x3300_0000 || word >> 16 == 0xdac1) && own == register { return true }
            if effect.rn != nil || effect.rm != nil {
                return effect.rn.map(Int.init) == register || effect.rm.map(Int.init) == register
                    // The third source of a multiply.
                    || word & 0x1f00_0000 == 0x1b00_0000 && third == register
            }
            return first == register || second == register
        }
    }

    private static func isBaseRegister(_ body: SDBody, _ register: Int) -> Bool {
        var written = false
        for instruction in body.instructions where !instruction.isData {
            guard let effect = instruction.effect else { return false }
            let word = instruction.word
            if word == 0x9100_03e0 | UInt32(register) { written = true; continue }
            if effect.kind == .call || effect.kind == .callRegister { continue }
            let framed = effect.rn == 29 || effect.rn == 31
            if effect.writes & (1 << UInt32(register)) != 0 {
                // The reload at the end.
                if effect.kind == .load && framed { continue }
                return false
            }
            guard reads(instruction, register) else { continue }
            // The save of what the caller had in it, before the function writes it.
            if !written && effect.kind == .store && framed { continue }
            switch effect.kind {
            case .load, .store, .update:
                if effect.rn.map(Int.init) != register || effect.offset == nil
                    || effect.kind != .load && effect.registers.contains(register) { return false }
            case .add: continue
            default: return false
            }
        }
        return true
    }
}
