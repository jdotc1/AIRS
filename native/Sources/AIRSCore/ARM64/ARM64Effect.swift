/// What one ARM64 instruction word changes; no execution and no value model.
///
/// A closed list of encodings: `decode` returns nil for every word outside it, which is a refusal and
/// never a claim that the word is invalid. Register 31 never appears in `writes`; a write to the stack
/// pointer sets `writesSP`. Vector and scalar SIMD data processing is admitted by group and writes Rd.
/// A value holds no reference, so decoding does not allocate.
struct ARM64Effect: Equatable, Sendable {
    enum Kind: String, CaseIterable, Sendable {
        case none
        case compute
        case constant
        case move
        case add
        case addShifted = "add_shifted"
        case addExtended = "add_extended"
        case logical
        case vector
        case load
        case store
        case update
        case branch
        case branchIf = "branch_if"
        case call
        case callRegister = "call_register"
        case branchRegister = "branch_register"
        case `return`
        case trap
    }

    enum Operation: String, Sendable {
        case unspecified = ""
        case add, sub, and, orr, eor, structure
    }

    let kind: Kind
    /// Bit n: general register n receives a value.
    var writes: UInt32 = 0
    /// Bit n: vector register n receives a value.
    var vectorWrites: UInt32 = 0
    var writesSP = false
    var rd: UInt8?
    var rn: UInt8?
    var rm: UInt8?
    /// A 64-bit pattern; a subtracted immediate of `add` is in two's complement.
    var value: UInt64?
    var operation = Operation.unspecified
    var target: UInt64?
    var registerCount: UInt8 = 0
    var firstRegister: UInt8 = 0
    var secondRegister: UInt8 = 0
    var vector = false
    var width: UInt8 = 0
    var size: UInt8 = 0
    /// nil: the address is not rn plus a constant.
    var offset: Int32?
    /// The change of rn; nil: changed by an unknown amount.
    var step: Int32? = 0

    /// Transferred register `index` of `registerCount`; a third and fourth follow the first in turn.
    func register(_ index: Int) -> Int {
        switch index {
        case 0: Int(firstRegister)
        case 1: Int(secondRegister)
        default: (Int(firstRegister) + index) & 31
        }
    }

    var registers: [Int] { (0..<Int(registerCount)).map(register) }
    var writtenRegisters: [Int] { Self.members(writes) }
    var writtenVectorRegisters: [Int] { Self.members(vectorWrites) }

    private static func members(_ mask: UInt32) -> [Int] { (0..<32).filter { mask >> $0 & 1 != 0 } }

    // MARK: Facts read from the raw word

    struct RegisterAdd: Equatable, Sendable { let rd, rn, rm: UInt8 }
    struct RightShift: Equatable, Sendable { let rd, rn, shift: UInt8 }

    /// ADD Xd|SP, Xn|SP, Wm, SXTW #0.
    static func signedWordOffsetAdd(_ word: UInt32) -> RegisterAdd? {
        guard word & 0xffe0_fc00 == 0x8b20_c000 else { return nil }
        return RegisterAdd(rd: field(word, 0), rn: field(word, 5), rm: field(word, 16))
    }

    /// ASR Xd, Xn, #shift.
    static func arithmeticShiftRight(_ word: UInt32) -> RightShift? {
        guard word & 0xffc0_fc00 == 0x9340_fc00 else { return nil }
        return RightShift(rd: field(word, 0), rn: field(word, 5), shift: UInt8(word >> 16 & 63))
    }

    /// The address that LDR (literal) reads, into a W, X, S, D or Q register. LDRSW and PRFM are not LDR.
    static func literalTarget(_ word: UInt32, at address: UInt64) -> UInt64? {
        let opc = word >> 30
        guard word & 0x3b00_0000 == 0x1800_0000, word >> 26 & 1 != 0 ? opc != 3 : opc < 2 else { return nil }
        return relative(address, word >> 5 & 0x7ffff, bits: 19)
    }

    // MARK: Decoding

    static func decode(_ word: UInt32, at address: UInt64) -> ARM64Effect? {
        if word >> 16 == 0 { return ARM64Effect(kind: .trap) }
        switch word >> 25 & 15 {
        case 8, 9: return immediate(word, address)
        case 5, 13: return dataRegister(word)
        case 7, 15: return simd(word)
        case 10, 11: return control(word, address)
        case 4, 6, 12, 14: return memory(word)
        default: return nil
        }
    }

    private static func field(_ word: UInt32, _ shift: Int) -> UInt8 { UInt8(word >> shift & 31) }

    private static func signed(_ value: UInt32, bits: Int) -> Int32 {
        Int32(bitPattern: value << (32 - bits)) >> (32 - bits)
    }

    private static func relative(_ address: UInt64, _ words: UInt32, bits: Int) -> UInt64 {
        address &+ UInt64(bitPattern: Int64(signed(words, bits: bits)) * 4)
    }

    private static func general(_ register: UInt8) -> UInt32 { (UInt32(1) << register) & 0x7fff_ffff }

    private static func compute(_ rd: UInt8) -> ARM64Effect {
        rd == 31 ? ARM64Effect(kind: .none) : ARM64Effect(kind: .compute, writes: general(rd))
    }

    /// A 32-bit result whose destination 31 is the stack pointer.
    private static func narrow(_ rd: UInt8) -> ARM64Effect {
        ARM64Effect(kind: .compute, writes: general(rd), writesSP: rd == 31)
    }

    /// The value of a logical immediate, or nil for a reserved encoding.
    static func logicalMask(wide: Bool, n: UInt32, immr: UInt32, imms: UInt32) -> UInt64? {
        let combined = n << 6 | (~imms & 63)
        if combined < 2 || (n != 0 && !wide) { return nil }
        let size = 1 << (31 - combined.leadingZeroBitCount)
        let ones = Int(imms) & (size - 1), rotate = Int(immr) & (size - 1)
        if ones == size - 1 { return nil }
        var element = (UInt64(1) << (ones + 1)) - 1
        element = (element >> rotate | element << (size - rotate)) & (UInt64.max >> (64 - size))
        var value: UInt64 = 0
        var position = 0
        while position < (wide ? 64 : 32) {
            value |= element << position
            position += size
        }
        return value
    }

    // MARK: Data processing

    private static func immediate(_ w: UInt32, _ address: UInt64) -> ARM64Effect? {
        let rd = field(w, 0), rn = field(w, 5), wide = w >> 31 != 0
        let opc = w >> 29 & 3
        switch w >> 23 & 7 {
        case 0, 1: // adr, adrp
            let displacement = Int64(signed((w >> 5 & 0x7ffff) << 2 | opc, bits: 21))
            let value = wide ? (address & ~0xfff) &+ UInt64(bitPattern: displacement * 4096)
                : address &+ UInt64(bitPattern: displacement)
            return ARM64Effect(kind: .constant, writes: general(rd), rd: rd, value: value)
        case 2: // add, sub
            let value = UInt64(w >> 10 & 0xfff) << (w >> 22 & 1 != 0 ? 12 : 0)
            if opc & 1 != 0 { return compute(rd) }
            if !wide { return narrow(rd) }
            return ARM64Effect(kind: .add, writes: general(rd), writesSP: rd == 31, rd: rd, rn: rn,
                               value: opc & 2 != 0 ? 0 &- value : value)
        case 4: // and, orr, eor, ands
            guard let mask = logicalMask(wide: wide, n: w >> 22 & 1, immr: w >> 16 & 63, imms: w >> 10 & 63)
            else { return nil }
            if opc == 3 { return compute(rd) }
            if !wide { return narrow(rd) }
            let operation: Operation = opc == 0 ? .and : opc == 1 ? .orr : .eor
            return ARM64Effect(kind: .logical, writes: general(rd), writesSP: rd == 31, rd: rd, rn: rn,
                               value: mask, operation: operation)
        case 5: // movn, movz, movk
            let shift = (w >> 21 & 3) * 16
            if opc == 1 || (!wide && shift > 16) { return nil }
            var value = UInt64(w >> 5 & 0xffff) << shift
            if opc == 3 { return compute(rd) }
            if opc == 0 { value = ~value & (wide ? UInt64.max : 0xffff_ffff) }
            return ARM64Effect(kind: .constant, writes: general(rd), rd: rd, value: value)
        case 6: // sbfm, bfm, ubfm
            if opc == 3 || (w >> 22 & 1 != 0) != wide || (!wide && w & 0x20_8000 != 0) { return nil }
            return compute(rd)
        case 7: // extr
            if opc != 0 || w >> 21 & 1 != 0 || (w >> 22 & 1 != 0) != wide || (!wide && w & 0x8000 != 0) { return nil }
            return compute(rd)
        default:
            return nil
        }
    }

    private static func dataRegister(_ w: UInt32) -> ARM64Effect? {
        let rd = field(w, 0), rn = field(w, 5), rm = field(w, 16), wide = w >> 31 != 0
        let amount = w >> 10 & 63, shift = w >> 22 & 3
        if w >> 28 & 1 == 0 {
            if w >> 24 & 1 == 0 { // logical, shifted register
                if !wide && amount > 31 { return nil }
                if w & 0xffe0_ffe0 == 0xaa00_03e0 {
                    return ARM64Effect(kind: .move, writes: general(rd), rd: rd, rm: rm)
                }
                return compute(rd)
            }
            let operation: Operation = w >> 30 & 1 != 0 ? .sub : .add
            if w >> 21 & 1 != 0 { // add, sub, extended register
                if shift != 0 || amount & 7 > 4 { return nil }
                if w >> 29 & 1 != 0 { return compute(rd) }
                if !wide { return narrow(rd) }
                return ARM64Effect(kind: .addExtended, writes: general(rd), writesSP: rd == 31, rd: rd, rn: rn,
                                   rm: rm, operation: operation)
            }
            if shift == 3 || (!wide && amount > 31) { return nil }
            if w >> 29 & 1 != 0 || !wide || shift != 0 { return compute(rd) }
            return ARM64Effect(kind: .addShifted, writes: general(rd), rd: rd, rn: rn, rm: rm,
                               value: UInt64(amount), operation: operation)
        }
        let family = w >> 21 & 7
        let flags = w >> 29 & 1 != 0
        if w >> 24 & 1 != 0 { // multiply-add
            let negate = w >> 15 & 1 != 0
            let known = family == 0 || (wide && (family == 1 || family == 5 || ((family == 2 || family == 6) && !negate)))
            return w >> 29 & 3 == 0 && known ? compute(rd) : nil
        }
        if family == 0 { return amount == 0 ? compute(rd) : nil } // adc, sbc
        if family == 2 { return flags && w & 0x410 == 0 ? ARM64Effect(kind: .none) : nil } // ccmn, ccmp
        if family == 4 { return !flags && w & 0x800 == 0 ? compute(rd) : nil } // csel, csinc, csinv, csneg
        if family == 6 && !flags {
            if w >> 30 & 1 != 0 { // one source
                let known = amount <= 8 && (amount != 3 || wide)
                return rm == 0 && known ? compute(rd) : nil
            }
            switch amount {
            case 2, 3, 8, 9, 10, 11, 24, 25, 26, 27: return compute(rd) // divide, shift, minimum, maximum
            case 16..<24 where (amount & 3 == 3) == wide: return compute(rd) // crc32
            default: return nil
            }
        }
        return nil
    }

    // MARK: Scalar and vector FP

    private static func simd(_ w: UInt32) -> ARM64Effect? {
        let rd = field(w, 0)
        let written = ARM64Effect(kind: .vector, vectorWrites: UInt32(1) << rd)
        if w & 0x5e00_0000 == 0x1e00_0000 { // scalar floating point
            let type = w >> 22 & 3, wide = w >> 31 != 0
            if w >> 29 & 1 != 0 { return nil }
            if w >> 24 & 1 != 0 { return !wide && type != 2 ? written : nil } // three sources
            let mode = w >> 19 & 3, opcode = w >> 16 & 7, low = w >> 10 & 63
            if w >> 21 & 1 == 0 { // fixed point
                if type == 2 || (!wide && low < 32) { return nil }
                if mode == 0 && (opcode == 2 || opcode == 3) { return written }
                return mode == 3 && opcode <= 1 ? compute(rd) : nil
            }
            if low == 0 { // integer
                if type == 2 { // the upper half of a vector register
                    if !wide || mode != 1 || opcode < 6 { return nil }
                    return opcode == 7 ? written : compute(rd)
                }
                if opcode <= 1 || (mode == 0 && (opcode == 4 || opcode == 5)) { return compute(rd) }
                if mode == 0 && (opcode == 2 || opcode == 3) { return written }
                if mode == 0 && opcode >= 6 && (type == 3 || wide == (type == 1)) {
                    return opcode == 7 ? written : compute(rd)
                }
                if mode == 3 && opcode == 6 && type == 1 && !wide { return compute(rd) } // fjcvtzs
                return nil
            }
            if wide || type == 2 { return nil }
            if low == 8 { return w & 7 == 0 ? ARM64Effect(kind: .none) : nil } // fcmp
            if low & 3 == 1 { return ARM64Effect(kind: .none) } // fccmp
            if low & 3 >= 2 { return low & 3 == 3 || low >> 2 <= 8 ? written : nil } // two sources, fcsel
            if low & 7 == 4 { return w >> 5 & 31 == 0 ? written : nil } // immediate
            if low & 31 == 16 { return written } // one source
            return nil
        }
        if w >> 31 != 0 && w >> 24 != 0xce { return nil }
        if w & 0xbfe0_fc00 == 0x0e00_3c00 || w & 0xbfe0_fc00 == 0x0e00_2c00 { // umov, smov
            let lane = w >> 16 & 31, full = w >> 30 & 1 != 0, signExtends = w & 0x1000 == 0
            if lane & 15 == 0 { return nil }
            let size = lane.trailingZeroBitCount
            let allowed = signExtends ? size < (full ? 3 : 2) : (full ? size == 3 : size < 3)
            return allowed ? compute(rd) : nil
        }
        return written
    }

    // MARK: Branches and system

    private static func control(_ w: UInt32, _ address: UInt64) -> ARM64Effect? {
        let rn = field(w, 5)
        if w & 0x7c00_0000 == 0x1400_0000 {
            let target = relative(address, w & 0x3ff_ffff, bits: 26)
            return w >> 31 != 0 ? ARM64Effect(kind: .call, writes: 1 << 30, target: target)
                : ARM64Effect(kind: .branch, target: target)
        }
        if w >> 24 == 0x54 || w & 0x7e00_0000 == 0x3400_0000 { // b.cond, bc.cond, cbz, cbnz
            return ARM64Effect(kind: .branchIf, target: relative(address, w >> 5 & 0x7ffff, bits: 19))
        }
        if w & 0x7e00_0000 == 0x3600_0000 { // tbz, tbnz
            return ARM64Effect(kind: .branchIf, target: relative(address, w >> 5 & 0x3fff, bits: 14))
        }
        switch w & 0xffff_fc1f {
        case 0xd65f_0000: return ARM64Effect(kind: .return, rn: rn)
        case 0xd61f_0000: return ARM64Effect(kind: .branchRegister, rn: rn)
        case 0xd63f_0000: return ARM64Effect(kind: .callRegister, writes: 1 << 30, rn: rn)
        default: break
        }
        if w & 0xffe0_001f == 0xd420_0000 || w & 0xffe0_001f == 0xd440_0000 { // brk, hlt
            return ARM64Effect(kind: .trap)
        }
        if w & 0xffff_f01f == 0xd503_201f { // hints; some change a return address
            switch w >> 5 & 127 {
            case 0...6, 16...20, 22, 32, 34, 36, 38, 39: return ARM64Effect(kind: .none)
            case 7, 24...31: return ARM64Effect(kind: .compute, writes: 1 << 30)
            case 8, 10, 12, 14: return ARM64Effect(kind: .compute, writes: 1 << 17)
            // A hint without a name changes at most the registers the named ones do.
            case 40: return ARM64Effect(kind: .compute, writes: 1 << 16)
            default: return ARM64Effect(kind: .compute, writes: 1 << 17 | 1 << 30)
            }
        }
        switch w & 0xffff_f0ff { // clrex, dsb, dmb, isb, sb
        case 0xd503_305f, 0xd503_309f, 0xd503_30bf, 0xd503_30df: return ARM64Effect(kind: .none)
        default: break
        }
        if w == 0xd503_30ff { return ARM64Effect(kind: .none) }
        if w >> 20 == 0xd53 { return compute(field(w, 0)) } // mrs
        if w >> 20 == 0xd51 { return ARM64Effect(kind: .none) } // msr (register)
        return nil
    }

    // MARK: Loads and stores

    private static func access(store: Bool, _ first: UInt8, _ second: UInt8 = 0, count: Int = 1, vector: Bool,
                               width: Int, rn: UInt8, offset: Int32?, step: Int32? = 0) -> ARM64Effect {
        let moved = step != 0
        var transferred: UInt32 = 0
        var index = 0
        while index < count {
            let register = index == 0 ? first : index == 1 ? second : (first &+ UInt8(index)) & 31
            transferred |= UInt32(1) << register
            index += 1
        }
        var written: UInt32 = store || vector ? 0 : transferred & 0x7fff_ffff
        if moved { written |= general(rn) }
        return ARM64Effect(kind: store ? .store : .load, writes: written,
                           vectorWrites: vector && !store ? transferred : 0, writesSP: moved && rn == 31, rn: rn,
                           registerCount: UInt8(count), firstRegister: first, secondRegister: second,
                           vector: vector, width: UInt8(width), size: UInt8(width * count), offset: offset, step: step)
    }

    /// Names the base as written even when the encoded step is zero.
    private static func writtenBack(_ effect: ARM64Effect, _ rn: UInt8) -> ARM64Effect {
        var copy = effect
        copy.writes |= general(rn)
        copy.writesSP = rn == 31
        return copy
    }

    private static func update(_ writes: UInt32, rn: UInt8, size: Int) -> ARM64Effect {
        ARM64Effect(kind: .update, writes: writes, rn: rn, size: UInt8(size), offset: 0)
    }

    private static func memory(_ w: UInt32) -> ARM64Effect? {
        let rt = field(w, 0), rn = field(w, 5), rt2 = field(w, 10), rs = field(w, 16)
        let family = w >> 27 & 7, vector = w >> 26 & 1 != 0, size = Int(w >> 30)
        if family == 5 { return pair(w, rt, rt2, rn, vector: vector, size: size) }
        if family == 7 { return single(w, rt, rn, rs, vector: vector, size: size) }
        if family == 3 && w >> 24 & 1 == 0 { // literal
            if vector {
                if size == 3 { return nil }
                let width = UInt8(4 << size)
                return ARM64Effect(kind: .load, vectorWrites: UInt32(1) << rt, registerCount: 1, firstRegister: rt,
                                   vector: true, width: width, size: width)
            }
            if size == 3 { return ARM64Effect(kind: .none) } // prfm
            let width: UInt8 = size == 1 ? 8 : 4
            return ARM64Effect(kind: .load, writes: general(rt), registerCount: 1, firstRegister: rt,
                               width: width, size: width)
        }
        if family == 3 && !vector && w >> 21 & 1 == 0 && w >> 10 & 3 == 0 { // stlur, ldapur
            let opc = w >> 22 & 3
            if (opc == 3 && size >= 2) || (opc == 2 && size == 3) { return nil }
            return access(store: opc == 0, rt, vector: false, width: 1 << size, rn: rn,
                          offset: signed(w >> 12 & 0x1ff, bits: 9))
        }
        if family == 1 && vector { return structure(w, rt, rn, rs) }
        if family == 1 && w >> 24 & 1 == 0 { return ordered(w, rt, rt2, rn, rs, size: size) }
        return nil
    }

    private static func pair(_ w: UInt32, _ rt: UInt8, _ rt2: UInt8, _ rn: UInt8, vector: Bool,
                             size: Int) -> ARM64Effect? {
        let mode = w >> 23 & 3, load = w >> 22 & 1 != 0
        if size == 3 || (!vector && size == 1 && (!load || mode == 0)) { return nil }
        let width = vector ? 4 << size : (size == 2 ? 8 : 4)
        let displacement = signed(w >> 15 & 127, bits: 7) * Int32(width)
        let effect = access(store: !load, rt, rt2, count: 2, vector: vector, width: width, rn: rn,
                            offset: mode == 1 ? 0 : displacement, step: mode & 1 != 0 ? displacement : 0)
        return mode & 1 != 0 ? writtenBack(effect, rn) : effect
    }

    private static func single(_ w: UInt32, _ rt: UInt8, _ rn: UInt8, _ rm: UInt8, vector: Bool,
                               size: Int) -> ARM64Effect? {
        let opc = w >> 22 & 3
        let scale: Int, store: Bool
        if vector {
            if opc & 2 != 0 && size != 0 { return nil }
            scale = opc & 2 != 0 ? 4 : size
            store = opc & 1 == 0
        } else {
            scale = size
            store = opc == 0
            let atomic = w >> 21 & 1 != 0 && w >> 24 & 1 == 0 && w >> 10 & 3 == 0
            if opc == 3 && size >= 2 && !atomic { return nil } // in an atomic these bits are its ordering
        }
        let prefetch = !vector && size == 3 && opc == 2
        let width = 1 << scale
        func plain(_ offset: Int32?) -> ARM64Effect {
            access(store: store, rt, vector: vector, width: width, rn: rn, offset: offset)
        }
        if w >> 24 & 1 != 0 { // unsigned offset
            return prefetch ? ARM64Effect(kind: .none) : plain(Int32((w >> 10 & 0xfff) << scale))
        }
        let form = w >> 10 & 3
        if w >> 21 & 1 == 0 {
            let displacement = signed(w >> 12 & 0x1ff, bits: 9)
            if form == 0 { return prefetch ? ARM64Effect(kind: .none) : plain(displacement) }
            if prefetch || (form == 2 && vector) { return nil }
            if form == 2 { return plain(displacement) } // unprivileged
            return writtenBack(access(store: store, rt, vector: vector, width: width, rn: rn,
                                      offset: form == 1 ? 0 : displacement, step: displacement), rn)
        }
        if form == 2 { // register offset
            if w >> 14 & 1 == 0 { return nil }
            return prefetch ? ARM64Effect(kind: .none) : plain(nil)
        }
        if form == 0 && !vector { // atomic memory operations
            let operation = w >> 12 & 15
            if operation <= 8 { return update(general(rt), rn: rn, size: width) }
            if operation == 12 && w >> 22 & 3 == 2 && rm == 31 { // ldapr
                return access(store: false, rt, vector: false, width: width, rn: rn, offset: 0)
            }
        }
        return nil
    }

    private static func ordered(_ w: UInt32, _ rt: UInt8, _ rt2: UInt8, _ rn: UInt8, _ rs: UInt8,
                                size: Int) -> ARM64Effect? {
        let ordered = w >> 23 & 1 != 0, load = w >> 22 & 1 != 0, paired = w >> 21 & 1 != 0, width = 1 << size
        if ordered && !paired { // stlr, stllr, ldar, ldlar
            return rs == 31 && rt2 == 31
                ? access(store: !load, rt, vector: false, width: width, rn: rn, offset: 0) : nil
        }
        if ordered { return rt2 == 31 ? update(general(rs), rn: rn, size: width) : nil } // cas
        if paired && size < 2 { // casp
            if rt2 != 31 || rs & 1 != 0 || rt & 1 != 0 { return nil }
            return update(general(rs) | general(rs + 1), rn: rn, size: 8 << size)
        }
        if paired { // ldxp, stxp
            if load {
                return rs == 31
                    ? access(store: false, rt, rt2, count: 2, vector: false, width: width, rn: rn, offset: 0) : nil
            }
            return update(general(rs), rn: rn, size: 2 * width)
        }
        if rt2 != 31 || (load && rs != 31) { return nil }
        return load ? access(store: false, rt, vector: false, width: width, rn: rn, offset: 0)
            : update(general(rs), rn: rn, size: width)
    }

    private static func structure(_ w: UInt32, _ rt: UInt8, _ rn: UInt8, _ rm: UInt8) -> ARM64Effect? {
        if w >> 31 != 0 { return nil }
        let full = w >> 30 & 1 != 0, single = w >> 24 & 1 != 0, post = w >> 23 & 1 != 0, load = w >> 22 & 1 != 0
        let size = Int(w >> 10 & 3)
        if !post && rm != 0 { return nil }
        let count: Int, width: Int
        if single {
            let opcode = Int(w >> 13 & 7), part = w >> 12 & 1 != 0
            count = ((opcode & 1) << 1 | Int(w >> 21 & 1)) + 1
            var scale = opcode >> 1
            if scale == 3 { // one element to every lane
                if !load || part { return nil }
                scale = size
            } else if (scale == 1 && size & 1 != 0) || (scale == 2 && (size > 1 || (size != 0 && part))) {
                return nil
            } else if scale == 2 && size != 0 {
                scale = 3
            }
            width = 1 << scale
        } else {
            switch w >> 12 & 15 {
            case 0, 2: count = 4
            case 4, 6: count = 3
            case 7: count = 1
            case 8, 10: count = 2
            default: return nil
            }
            if w >> 21 & 1 != 0 || (size == 3 && !full && w >> 12 & 2 == 0) { return nil }
            width = full ? 16 : 8
        }
        let step: Int32? = !post ? 0 : rm == 31 ? Int32(width * count) : nil
        var effect = access(store: !load, rt, count > 1 ? (rt + 1) & 31 : 0, count: count, vector: true,
                            width: width, rn: rn, offset: 0, step: step)
        effect.operation = .structure
        return effect
    }
}
