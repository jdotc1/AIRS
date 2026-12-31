/// §3, stack blocks and frame addresses that only serve as a base: the words whose frame address does not
/// lower `low`.
enum SCStack {
    /// A frame address that does not lower `low` unless the call that ends its use turns out to read the
    /// register: x8, which only a witness call does not read, or x9, which only the stack probe reads.
    struct Spared {
        let call: UInt64
        let register: Int
    }

    /// Whether the function leaves x8 alone: on every way from its first word a word that writes all of x8
    /// without reading it comes before one that may read it and before any way out other than a return.
    static func leavesX8(_ body: SDBody) -> Bool {
        let count = body.instructions.count
        var seen = [Bool](repeating: false, count: count)
        var waiting = [0]
        while let position = waiting.popLast() {
            guard position < count else { return false }
            if seen[position] { continue }
            seen[position] = true
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            switch effect.kind {
            case .call, .callRegister, .branchRegister: return false
            case .return, .trap: continue
            case .branch, .branchIf:
                if effect.kind == .branchIf && instruction.word & 0x7c00_0000 == 0x3400_0000
                    && instruction.word & 31 == 8 { return false }
                // A branch to the start is a call, and so is one that leaves the function.
                guard let at = effect.target.flatMap({ body.index(of: $0) }),
                      at != 0 || effect.kind == .branchIf else { return false }
                waiting.append(at)
                if effect.kind == .branchIf { waiting.append(position + 1) }
            default:
                if reads(instruction, 8) { return false }
                if effect.writes & (1 << 8) == 0 { waiting.append(position + 1) }
            }
        }
        return true
    }

    /// The words whose `ADD` or `SUB` with a constant writes an address that only serves as a base: those for
    /// which that holds, and those for which it holds with what a `BLR` behind them does.
    static func bases(_ body: SDBody, _ leader: [Bool], _ probes: (UInt64) -> Bool, _ keeps: (UInt64) -> Bool)
        -> (quiet: Set<UInt64>, spared: [UInt64: Spared]) {
        let count = body.instructions.count
        var quiet = Set<UInt64>(), spared: [UInt64: Spared] = [:]
        for position in 0..<count where !body.instructions[position].isData {
            let word = body.instructions[position].word
            // ADD and SUB with a constant, 64 bits wide.
            guard word & 0x9f00_0000 == 0x9100_0000, word & 31 != 31 else { continue }
            let register = Int(word & 31), address = body.address(position)
            var next = position + 1
            scan: while next < count, !leader[next] {
                let instruction = body.instructions[next]
                guard !instruction.isData, let effect = instruction.effect else { break }
                let word = instruction.word
                switch effect.kind {
                case .call, .callRegister, .branchRegister:
                    let indirect = effect.kind != .call
                    // The target of the call and the modifier that authenticates it.
                    if indirect && (Int(word >> 5 & 31) == register
                                    || word >> 24 & 1 != 0 && Int(word & 31) == register) { break scan }
                    if register == 8 && effect.kind == .callRegister {
                        spared[address] = Spared(call: body.address(next), register: 8)
                    }
                    if register == 8, effect.kind == .call, effect.target.map(keeps) ?? false {
                        quiet.insert(address)
                        break scan
                    }
                    if register <= 8 || register == 15 || register == 20 { break scan }
                    if register == 9, effect.target.map(probes) ?? false { break scan }
                    if register == 9, effect.kind == .callRegister {
                        spared[address] = Spared(call: body.address(next), register: 9)
                    } else if (9...14).contains(register) || register == 16 || register == 17 {
                        quiet.insert(address)
                    } else {
                        next += 1
                        continue
                    }
                    break scan
                default:
                    if reads(instruction, register) {
                        switch effect.kind {
                        case .load, .store, .update:
                            guard effect.rn.map(Int.init) == register, !writesBase(word),
                                  effect.offset != nil || Int(word >> 16 & 31) != register,
                                  effect.kind == .load || effect.vector || !effect.registers.contains(register)
                            else { break scan }
                        default:
                            // A SUB that makes a block, with the address as its first source.
                            guard isBlockWord(body, next, leader),
                                  Int(word >> 5 & 31) == register, Int(word >> 16 & 31) != register
                            else { break scan }
                        }
                    }
                    if effect.writes & (1 << UInt32(register)) != 0 {
                        quiet.insert(address)
                        break scan
                    }
                    next += 1
                }
            }
        }
        return (quiet, spared)
    }

    /// Whether the word can write the flags. A word of the vector length extension counts.
    static func writesFlags(_ word: UInt32) -> Bool {
        let sets = word >> 29 & 1 != 0, logical = word >> 29 & 3 == 3
        if word & 0x1f80_0000 == 0x1100_0000 || word & 0x1f00_0000 == 0x0b00_0000 { return sets }
        if word & 0x1f80_0000 == 0x1200_0000 || word & 0x1f00_0000 == 0x0a00_0000 { return logical }
        // ADC, SBC, RMIF, SETF, CCMN and CCMP.
        if word & 0x1fe0_0000 == 0x1a00_0000 || word & 0x1fe0_0000 == 0x1a40_0000 { return sets }
        return word & 0xff20_fc07 == 0x1e20_2000 || word & 0xff20_0c00 == 0x1e20_0400  // FCMP, FCCMP
            || word & 0x7ffe_fc00 == 0x1e7e_0000  // FJCVTZS
            || word & 0xffe0_fc00 == 0xbac0_0000  // SUBPS
            || word & 0xfff0_0000 == 0xd510_0000 || word & 0xffff_ff1f == 0xd500_401f  // MSR, CFINV and its like
            || word & 0xffff_ffc0 == 0xd53b_2400  // MRS of a random number
            || word & 0x3b20_0c00 == 0x1900_0400  // the memory copy and set words
            || word & 0x1e00_0000 == 0x0400_0000
    }

    /// Whether the function has released its frame at `position` (§3): it stores x29 and x30 nowhere, or loads
    /// both again in one word of the 16 in front, with no branch, call or return between.
    static func released(_ body: SDBody, _ position: Int, _ checks: Set<Int>, _ resolver: inout SMResolver) -> Bool {
        var stored = false
        for instruction in body.instructions where !instruction.isData {
            guard let effect = instruction.effect, effect.kind == .store || effect.kind == .update, !effect.vector
            else { continue }
            if effect.registers.contains(29) || effect.registers.contains(30) { stored = true }
        }
        if !stored { return true }
        var back = position, counted = 0
        while back > 0 && counted < 16 {
            back -= 1
            // The words of a check of the return address count for no number.
            if checks.contains(back) { continue }
            counted += 1
            let instruction = body.instructions[back]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            switch effect.kind {
            case .branch, .branchIf, .branchRegister, .call, .callRegister, .return, .trap: return false
            case .load:
                if !effect.vector, effect.registers.contains(29), effect.registers.contains(30) { return true }
            default: break
            }
        }
        return false
    }

    /// The words of an async return (§3, 2 to 4) in the block of the `BR` form at `site`.
    static func asyncReturn(_ body: SDBody, _ site: Int, _ leader: [Bool], _ checks: Set<Int>, arm64e: Bool)
        -> Bool {
        let branch = body.instructions[site].word
        var first = site
        while first > 0 && !leader[first] { first -= 1 }
        /// The effect of a word that is understood and is no call.
        func effect(_ position: Int) -> ARM64Effect? {
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect, effect.kind != .call,
                  effect.kind != .callRegister else { return nil }
            return effect
        }
        /// Whether no word of the range writes the register, and each is understood and is no call.
        func keeps(_ range: Range<Int>, _ register: Int) -> Bool {
            range.allSatisfy { position in
                if checks.contains(position) { return register != 16 }
                return effect(position).map { $0.writes & (1 << UInt32(register)) == 0 } ?? false
            }
        }

        if arm64e {
            guard branch & 0xffff_fc00 == 0xd71f_0800 else { return false }
            let modifier = Int(branch & 31)
            var position = site - 1
            while position >= first {
                if checks.contains(position) {
                    if modifier == 16 { return false }
                } else {
                    guard let found = effect(position), found.writes & (1 << UInt32(modifier)) == 0 else { break }
                }
                position -= 1
            }
            guard position >= first, body.instructions[position].word == 0xf2fa_e0e0 | UInt32(modifier) else {
                return false
            }
        } else {
            guard branch & 0xffff_fc1f == 0xd61f_0000 else { return false }
        }

        var register = Int(branch >> 5 & 31)
        var position = site - 1
        var load: (position: Int, base: Int, unsigned: Bool)?
        while position >= first, register != 31 {
            if checks.contains(position) {
                if register == 16 { return false }
                position -= 1
                continue
            }
            guard let found = effect(position) else { return false }
            let word = body.instructions[position].word, operation = word >> 10 & 63
            let pointerWord = word >> 16 == 0xdac1 && operation <= 17 && (operation < 8 || word >> 5 & 31 == 31)
            if pointerWord && Int(word & 31) == register { position -= 1; continue }
            if found.writes & (1 << UInt32(register)) == 0 { position -= 1; continue }
            if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                register = Int(word >> 16 & 31)
                position -= 1
                continue
            }
            var unsigned = word & 0xffff_fc00 == 0xf940_0400
            let indexed = word & 0xffff_fc00 == 0xf840_8c00
            if !((unsigned || indexed) && Int(word & 31) == register) {
                // One half of an `LDP` with a signed offset: the second word at [Xb] or the first at [Xb, #8]. It
                // counts as the unsigned offset form.
                let offset = word >> 15 & 0x7f, base = Int(word >> 5 & 31)
                let low = Int(word & 31), high = Int(word >> 10 & 31)
                let other = offset == 1 ? high : low
                guard word & 0xffc0_0000 == 0xa940_0000, offset == 1 && low == register || offset == 0 && high == register,
                      other != register, other != base else { return false }
                unsigned = true
            }
            load = (position, Int(word >> 5 & 31), unsigned)
            break
        }
        guard let load, load.base != 29, load.base != 31 else { return false }
        let after = load.position + 1..<site
        if load.base == 22 { return load.unsigned && keeps(after, 22) }
        // b: the base was the context.
        var back = load.position - 1
        while back >= first {
            if checks.contains(back) {
                if load.base == 16 { back = first - 1; break }
            } else {
                guard let found = effect(back), found.writes & (1 << UInt32(load.base)) == 0 else { break }
            }
            back -= 1
        }
        if back >= first, body.instructions[back].word == 0xaa16_03e0 | UInt32(load.base),
           keeps(back + 1..<site, 22) { return true }
        // c: the base is the context from here on.
        guard load.unsigned,
              let move = after.first(where: { body.instructions[$0].word == 0xaa00_03f6 | UInt32(load.base) << 16 })
        else { return false }
        return keeps(load.position + 1..<move, load.base) && effect(move) != nil && keeps(move + 1..<site, 22)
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
            // x20 carries the struct that a method changes, and x21 and x22 are passed on too.
            if copy.register == 19 || (23...28).contains(copy.register) {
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
        guard position < count, !leader[position], isBlockWord(body, position, leader),
              Int(body.instructions[position].word >> 5 & 31) == register else { return false }
        var rewritten = names(body.instructions[position], register)
        var next = position + 1
        while !rewritten {
            guard next < count, !leader[next], !reads(body.instructions[next], register) else { return false }
            rewritten = names(body.instructions[next], register)
            next += 1
        }
        return true
    }

    /// What a block word is by its words alone: a 64-bit `SUB` or `SUBS` with a register whose result is
    /// written to SP in the same instruction block. What its sources hold, the flow says.
    static func isBlockWord(_ body: SDBody, _ position: Int, _ leader: [Bool]) -> Bool {
        let sub = body.instructions[position]
        let extended = sub.word & 0xdfe0_0000 == 0xcb20_0000
        guard !sub.isData, extended || sub.word & 0xdf20_0000 == 0xcb00_0000 else { return false }
        let result = Int(sub.word & 31)
        // Register 31 is SP only in the extended form that sets no flags.
        if result == 31 { return extended && sub.word & 0x2000_0000 == 0 }
        var next = position + 1
        while next < body.instructions.count, !leader[next] {
            let instruction = body.instructions[next]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            if instruction.word == 0x9100_001f | UInt32(result) << 5 { return true }
            if effect.writesSP || names(instruction, result) { return false }
            if effect.kind == .call || effect.kind == .callRegister, result <= 18 || result == 30 { return false }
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
    static func reads(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        let word = instruction.word
        let first = Int(word >> 5 & 31), second = Int(word >> 16 & 31), third = Int(word >> 10 & 31)
        let own = Int(word & 31)
        let argument = register <= 8 || register == 15 || register == 20
        // MOVN, MOVZ and MOVK, whose other fields are the number. Only MOVK reads its register.
        if word & 0x1f80_0000 == 0x1280_0000 { return word & 0x7f80_0000 == 0x7280_0000 && own == register }
        // ADR and ADRP read none.
        if word & 0x1f00_0000 == 0x1000_0000 { return false }
        switch effect.kind {
        case .call, .branch: return effect.kind == .call && argument
        case .callRegister, .branchRegister, .return:
            return argument || first == register || (word >> 24 & 1 != 0 && own == register)
        case .branchIf: return word & 0x7c00_0000 == 0x3400_0000 && own == register
        case .constant: return false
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
