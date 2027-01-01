/// §3, "Where a page goes": the 64-bit `ADD`s of an unshifted immediate that the page of an `ADRP` reaches.
enum SCPages {
    /// x0 to x8 and x19 to x29, which must not hold the page where the path leaves the function.
    private static let leaving: UInt32 = 0x1ff | 0x3ff8_0000
    /// x0 to x8, x20 and x22, which must not hold it at a call.
    private static let passed: UInt32 = 0x1ff | 1 << 20 | 1 << 22
    /// x30, which a call writes. A callee can leave any other register as it was.
    private static let linked: UInt32 = 1 << 30

    /// The positions of those `ADD`s, for the `ADRP` at `page`; nil when the page is lost sight of. `cases`
    /// holds the case positions of each table jump and open switch, `handled` is whether the unwind data names a
    /// handler table for the function, and `takes` whether the code at an address takes a register as it is.
    /// `visited` counts the words read.
    static func reached(_ body: SDBody, _ page: Int, _ cases: [Int: [Int]], handled: Bool,
                        _ visited: inout Int, takes: (UInt64, Int) throws -> Bool) rethrows -> Set<Int>? {
        var found = Set<Int>()
        let register = body.instructions[page].word & 31
        if register == 31 { return found }
        /// The registers that hold the page in front of a word, on some path.
        var held: [Int: UInt32] = [:]
        var pending: [Int] = []
        var lost = false
        /// The registers that hold the page where a path falls through the end of the function.
        var fallen: UInt32 = 0
        func go(_ position: Int?, _ holding: UInt32) {
            if holding == 0 { return }
            guard let position, position < body.instructions.count else {
                if holding & leaving != 0 { lost = true }
                // Not nil: a fall-through, which is asked about behind the walk.
                if position != nil { fallen |= holding }
                return
            }
            let known = held[position] ?? 0
            if known | holding == known { return }
            held[position] = known | holding
            pending.append(position)
        }
        func taken(_ target: UInt64, _ registers: UInt32) throws -> Bool {
            var rest = registers
            while rest != 0 {
                if try takes(target, rest.trailingZeroBitCount) { return true }
                rest &= rest - 1
            }
            return false
        }
        go(page + 1, 1 << register)
        while !lost, let position = pending.popLast() {
            visited += 1
            var holding = held[position]!
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return nil }
            let word = instruction.word
            let rn = Int(word >> 5 & 31), rd = Int(word & 31)
            if word & 0xffc0_0000 == 0x9100_0000 {
                if holding & 1 << UInt32(rn) != 0 { found.insert(position) }
                if rd != 31 { holding &= ~(1 << UInt32(rd)) }
            } else if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                let source = word >> 16 & 31
                if rd != 31 {
                    if holding & 1 << source != 0 { holding |= 1 << UInt32(rd) }
                    else { holding &= ~(1 << UInt32(rd)) }
                }
            } else {
                if readsOtherwise(word, effect, holding) { return nil }
                if effect.kind == .call || effect.kind == .callRegister {
                    // A landing pad is entered with x19 to x28 as they were.
                    if holding & passed != 0 || handled && holding != 0 { return nil }
                    holding &= ~linked
                    // An outlined function can finish the address in any other register.
                    if let target = effect.target, try taken(target, holding) { return nil }
                } else {
                    holding &= ~effect.writes
                }
            }
            // So can the code that a direct branch out of the function leads to.
            if effect.kind == .branch || effect.kind == .branchIf, let target = effect.target,
               body.index(of: target) == nil, try taken(target, holding & ~leaving) { return nil }
            switch effect.kind {
            case .branch:
                go(effect.target.flatMap { body.index(of: $0) }, holding)
            case .branchIf:
                go(effect.target.flatMap { body.index(of: $0) }, holding)
                go(position + 1, holding)
            case .branchRegister:
                if let list = cases[position] { for at in list { go(at, holding) } }
                // Its targets can be words of this function, as those of a computed `goto` are.
                else if holding != 0 { return nil }
            case .return:
                if holding & leaving != 0 { return nil }
            case .trap: break
            default: go(position + 1, holding)
            }
        }
        if lost { return nil }
        // x30 included: what follows the function can take it.
        if try taken(body.start &+ UInt64(body.instructions.count) &* 4, fallen) { return nil }
        return found
    }

    /// Whether the word reads a register of `holding` in another way than as the base of a load or store with
    /// a constant offset and no writeback.
    private static func readsOtherwise(_ word: UInt32, _ effect: ARM64Effect, _ holding: UInt32) -> Bool {
        var rest = holding
        while rest != 0 {
            let register = rest.trailingZeroBitCount
            rest &= rest - 1
            switch effect.kind {
            case .callRegister, .branchRegister, .return:
                if Int(word >> 5 & 31) == register || word >> 24 & 1 != 0 && Int(word & 31) == register { return true }
                continue
            case .call, .branch, .trap: continue
            default: break
            }
            if readsUnnamed(word, register) { return true }
            if Int(word >> 5 & 31) == register && plainBase(word) {
                // With the base taken away, whether another field still names it.
                if SCOperands.reads(word | 31 << 5, register) { return true }
            } else if SCOperands.reads(word, register) {
                return true
            }
        }
        return false
    }

    /// Whether the word reads the register although `SCOperands` does not say so: a system word its register,
    /// a PAC or AUT hint and `XPACLRI` what they work on, and `RETAA` and `RETAB` x30.
    static func readsUnnamed(_ word: UInt32, _ register: Int) -> Bool {
        // SYS, such as a cache word, WFET and WFIT.
        if word & 0xfff8_0000 == 0xd508_0000 || word & 0xffff_ffc0 == 0xd503_1000 {
            return Int(word & 31) == register
        }
        if word == 0xd65f_0bff || word == 0xd65f_0fff { return register == 30 }
        guard word & 0xffff_f01f == 0xd503_201f else { return false }
        switch word >> 5 & 127 {
        case 8, 10, 12, 14: return register == 16 || register == 17  // the 1716 forms
        case 7, 24...31: return register == 30
        default: return false
        }
    }

    /// A load or store whose address is its base and a constant, and that leaves the base as it was.
    private static func plainBase(_ word: UInt32) -> Bool {
        guard word >> 25 & 5 == 4 else { return false }
        // `PRFM` and `PRFUM` are no loads.
        if word & 0xffc0_0000 == 0xf980_0000 || word & 0xffe0_0c00 == 0xf880_0000 { return false }
        switch word >> 27 & 7 {
        case 5: return word >> 23 & 1 == 0  // pairs: no post-index and no pre-index
        case 7:
            if word >> 24 & 1 != 0 { return true }  // unsigned offset
            let form = word >> 10 & 3
            // Unscaled, unprivileged, atomics and `LDRAA` without writeback.
            return word >> 21 & 1 == 0 ? form == 0 || form == 2 : form == 0 || form == 1
        case 3:
            if word >> 24 & 1 == 0 { return false }  // a literal
            return word >> 21 & 1 == 0 ? word >> 10 & 3 == 0 : word >> 10 & 1 == 0
        case 1: return !(word >> 26 & 1 != 0 && word >> 23 & 1 != 0)  // no post-indexed structure
        default: return false
        }
    }
}
