/// The operand restrictions specific to the function register contract (§§3–4).
enum FROperands {
    /// SCOperands supplies the architectural general sources. For the admitted non-memory
    /// instructions, every candidate is named in one of four fields.
    static func general(_ word: UInt32) -> UInt64 {
        var mask: UInt64 = 0
        for shift in [0, 5, 10, 16] {
            let register = Int(word >> shift & 31)
            if register < 31 && SCOperands.reads(word, register) {
                mask |= FRRegisters.bit(register)
            }
        }
        return mask
    }

    static func usesSP(_ word: UInt32) -> Bool {
        word >> 5 & 31 == 31 && (word & 0x1f00_0000 == 0x1100_0000 || word & 0x1fe0_0000 == 0x0b20_0000)
    }

    /// Returns the explicit vector sources, including an empty set for a move from a general register.
    static func vectorInputs(_ word: UInt32) -> (sources: UInt64, selfCopy: Bool)? {
        let rn = word >> 5 & 31
        let first = FRRegisters.bit(32 + Int(rn))
        // MOV.16B is the alias of ORR.16B with two identical operands.
        if word & 0xffe0_fc00 == 0x4ea0_1c00 && rn == word >> 16 & 31 {
            return (first, rn == word & 31)
        }
        switch word & 0xffff_fc00 {
        case 0x1e26_0000, 0x9e66_0000: return (first, false) // FMOV W,S and X,D
        case 0x1e27_0000, 0x9e67_0000: return (0, false)     // FMOV S,W and D,X
        default: break
        }
        // FMUL, FDIV, FADD, FSUB of two S or two D registers.
        if word & 0xffa0_cc00 == 0x1e20_0800 {
            return (first | FRRegisters.bit(32 + Int(word >> 16 & 31)), false)
        }
        return nil
    }
}

/// A standard single or paired load or store, or a literal load. Writeback is explicit even at step zero.
struct FRAccess {
    let base: Int?
    let index: Int?
    let writeback: Bool
    let width: Int
    let offset: Int
    let step: Int

    init?(_ word: UInt32, _ effect: ARM64Effect) {
        guard effect.kind == .load || effect.kind == .store, SwiftViewTreeReceives.modelledAccess(word),
              let step = effect.step else { return nil }
        base = effect.rn.map(Int.init)
        if base == nil {
            writeback = false
            index = nil
        } else if effect.registerCount == 2 {
            if effect.kind == .load && effect.firstRegister == effect.secondRegister { return nil }
            writeback = word >> 23 & 1 != 0
            index = nil
        } else {
            writeback = word & 0x0120_0400 == 0x0000_0400
            index = effect.offset == nil ? Int(word >> 16 & 31) : nil
        }
        if writeback, let base, base != 31, !effect.vector, effect.registers.contains(base) { return nil }
        width = Int(effect.width)
        offset = Int(effect.offset ?? 0)
        self.step = Int(step)
    }

    func apply(_ effect: ARM64Effect, frame: inout FRFrame, inputs: inout UInt64) throws {
        let origin = base.flatMap { frame.base($0) }
        if let base { inputs |= frame.intact & FRRegisters.bit(base) & FRRegisters.inputs }
        if let index {
            inputs |= frame.intact & FRRegisters.bit(index) & FRRegisters.inputs
            if origin != nil || frame.derived[index] != nil { throw FRReason.frameAddress }
        }
        let movedSP = writeback && base == 31
        let newSP = frame.sp + (movedSP ? step : 0)
        if movedSP { try FRFrame.checkSP(newSP) }
        if let origin {
            let first = origin + offset
            try frame.check(first..<(first + Int(effect.size)), newSP: newSP)
        }
        for i in 0..<Int(effect.registerCount) {
            let register = effect.register(i) + (effect.vector ? 32 : 0)
            let bytes = origin.map { address -> Range<Int> in
                let start = address + offset + i * width
                return start..<(start + width)
            }
            if effect.kind == .store {
                try frame.store(register, at: bytes, inputs: &inputs)
            } else if let bytes {
                try frame.load(bytes, into: register, inputs: &inputs)
            } else {
                frame.replace(register)
            }
        }
        if movedSP {
            try frame.changeSP(to: newSP)
        } else if writeback, let base {
            frame.replace(base, withFrameAddress: origin.map { $0 + step })
        }
    }
}
