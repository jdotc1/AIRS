/// §8.2, how a call is signed: the stamps and signatures of the second reading, which runs over the flow of a
/// function after that flow has ended and changes nothing in it.

/// What a register or a frame slot was made of.
struct SCStamp: Equatable {
    enum Kind: UInt8 { case none, number, stamped, wide }
    var kind = Kind.none
    /// The constant of 16 bits of a `number` or a `stamped`; `differs` where paths have different ones.
    var constant: Int32 = 0

    static let differs: Int32 = -1
    static let none = SCStamp()
    static let wide = SCStamp(kind: .wide)
    static func number(_ constant: Int32) -> SCStamp { SCStamp(kind: .number, constant: constant) }
    static func stamped(_ constant: Int32) -> SCStamp { SCStamp(kind: .stamped, constant: constant) }

    /// The lowest stamp that stands above both.
    func meeting(_ other: SCStamp) -> SCStamp {
        if self == other { return self }
        if kind == .wide || other.kind == .wide { return .wide }
        if kind == other.kind && kind != .none { return SCStamp(kind: kind, constant: Self.differs) }
        return kind == .number || other.kind == .number ? .wide : .none
    }
}

/// The key and what is known of the modifier, of an `AUT` word beside its register or of a branch.
struct SCSignature: Equatable {
    enum Reason: UInt8 { case none, untracked, differs, otherEntry }
    /// 0 IA, 1 IB.
    var key: UInt8 = 0
    /// Nil where the constant is not known; `reason` then says why.
    var constant: Int32?
    /// Nil where it is not known whether an address is part of the modifier.
    var address: Bool?
    var reason = Reason.none
    /// The term of the address that is part of the modifier, when the flow has one; else 0.
    var term: Int32 = 0

    static let zero = SCSignature(constant: 0, address: false)
    static let untracked = SCSignature(reason: .untracked)

    /// Nil when the keys differ.
    func meeting(_ other: SCSignature) -> SCSignature? {
        if self == other { return self }
        guard key == other.key else { return nil }
        var result = SCSignature(key: key)
        if address == other.address {
            result.address = address
            if constant == other.constant { result.constant = constant }
        }
        if result.constant == nil {
            result.reason = reason == .untracked || other.reason == .untracked ? .untracked : .differs
        }
        if term == other.term { result.term = term }
        return result
    }
}

/// What a word writes, as the second reading follows it.
struct SCSignedWrite {
    var registers: [(register: Int, stamp: SCStamp, signature: SCSignature?)] = []
    var slots: [(offset: Int64, stamp: SCStamp, signature: SCSignature?)] = []
}

/// The stamps and signatures beside the registers and the frame slots.
struct SCSigns {
    struct Slot {
        let offset: Int64
        var stamp: SCStamp
        var signature: SCSignature?
    }

    var stamps = [SCStamp](repeating: .none, count: 32)
    var signatures = [SCSignature?](repeating: nil, count: 32)
    /// The slots that have a stamp or a signature, ascending.
    var slots: [Slot] = []
    /// Whether signatures are followed: not while the stamps are still being worked out.
    var follows = false

    func slot(_ offset: Int64) -> Slot? { slots.first { $0.offset == offset } }

    mutating func keep(_ stamp: SCStamp, _ signature: SCSignature?, at offset: Int64) {
        let position = slots.firstIndex { $0.offset >= offset } ?? slots.count
        if position < slots.count && slots[position].offset == offset { slots.remove(at: position) }
        if stamp != .none || signature != nil {
            slots.insert(Slot(offset: offset, stamp: stamp, signature: signature), at: position)
        }
    }

    mutating func set(_ register: Int, _ stamp: SCStamp, _ signature: SCSignature?) {
        stamps[register] = stamp
        signatures[register] = signature
    }

    /// The registers of `mask` lose what stands beside them.
    mutating func drop(_ mask: UInt32) {
        var left = mask
        while left != 0 {
            set(left.trailingZeroBitCount, .none, nil)
            left &= left - 1
        }
    }

    mutating func forget(from offset: Int64, bytes: Int) {
        slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
    }

    mutating func forgetAll() {
        drop(.max)
        slots.removeAll()
    }

    /// The registers of `mask` hold what they held in `other`.
    mutating func restore(_ mask: UInt32, from other: SCSigns) {
        var left = mask
        while left != 0 {
            let register = left.trailingZeroBitCount
            set(register, other.stamps[register], other.signatures[register])
            left &= left - 1
        }
    }

    /// The stamps where paths meet. True when this changed.
    mutating func meetStamps(_ other: SCSigns) -> Bool {
        var changed = false
        for register in 0..<32 {
            let met = stamps[register].meeting(other.stamps[register])
            if met != stamps[register] { stamps[register] = met; changed = true }
        }
        if slots.isEmpty && other.slots.isEmpty { return changed }
        var met: [Slot] = []
        var mine = 0, theirs = 0
        while mine < slots.count || theirs < other.slots.count {
            let first = mine < slots.count ? slots[mine].offset : .max
            let second = theirs < other.slots.count ? other.slots[theirs].offset : .max
            let offset = min(first, second)
            let here = mine < slots.count && first == offset ? slots[mine].stamp : SCStamp.none
            let there = theirs < other.slots.count && second == offset ? other.slots[theirs].stamp : SCStamp.none
            let stamp = here.meeting(there)
            if stamp != here { changed = true }
            if stamp != .none { met.append(Slot(offset: offset, stamp: stamp, signature: nil)) }
            if mine < slots.count && first == offset { mine += 1 }
            if theirs < other.slots.count && second == offset { theirs += 1 }
        }
        slots = met
        return changed
    }

    /// The signatures of the first path that reaches a block, whose stamps are final.
    mutating func takeSignatures(_ other: SCSigns) {
        signatures = other.signatures
        for slot in other.slots where slot.signature != nil {
            keep(self.slot(slot.offset)?.stamp ?? .none, slot.signature, at: slot.offset)
        }
    }

    /// The signatures where paths meet: a side with none gives none. True when this changed.
    mutating func meetSignatures(_ other: SCSigns) -> Bool {
        var changed = false
        for register in 0..<32 {
            guard let mine = signatures[register] else { continue }
            let met = other.signatures[register].flatMap { mine.meeting($0) }
            if met != mine { signatures[register] = met; changed = true }
        }
        for position in slots.indices.reversed() {
            guard let mine = slots[position].signature else { continue }
            let met = other.slot(slots[position].offset)?.signature.flatMap { mine.meeting($0) }
            if met == mine { continue }
            changed = true
            slots[position].signature = met
            if met == nil && slots[position].stamp == .none { slots.remove(at: position) }
        }
        return changed
    }

    /// The stamp that a word with its own form gives `Rd`; `Rd` is written.
    func stamp(_ word: UInt32) -> SCStamp {
        let rd = Int(word & 31), rn = Int(word >> 5 & 31)
        let immediate = Int32(word >> 5 & 0xffff)
        /// A sum or a MOVK of the low bits on a constant is wide.
        func widened(_ source: Int) -> SCStamp {
            stamps[source].kind == .number || stamps[source].kind == .wide ? .wide : .none
        }
        // MOVZ with no shift, of either width.
        if word & 0x7fe0_0000 == 0x5280_0000 { return .number(immediate) }
        // MOVK Xd, #k, LSL #48, then any other MOVK.
        if word & 0xffe0_0000 == 0xf2e0_0000 { return widened(rd) == .wide ? .wide : .stamped(immediate) }
        if word & 0x7f80_0000 == 0x7280_0000 { return widened(rd) }
        // ADD and SUB of an immediate.
        if word & 0x1f80_0000 == 0x1100_0000 { return widened(rn) }
        // A shifted MOVZ, MOVN, and ORR of an immediate with XZR or WZR.
        if word & 0x7f80_0000 == 0x5280_0000 || word & 0x7f80_0000 == 0x1280_0000
            || word & 0x7f80_03e0 == 0x3200_03e0 { return .wide }
        // The PAC words.
        let operation = word >> 10 & 63
        if word >> 16 == 0xdac1 && (operation < 4 || operation >= 8 && operation < 12 && rn == 31) { return .wide }
        return .none
    }
}
