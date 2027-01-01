/// The private frame at one word (§4). All displacements are relative to the entry SP.
struct FRFrame: Hashable {
    var intact = FRRegisters.entry
    private(set) var sp = 0
    private(set) var derived: [Int: Int] = [:]
    private var saves: [Int: Int] = [:]     // byte offset to X or V bit position
    private var initialized: [Range<Int>] = []

    func base(_ register: Int) -> Int? {
        register == 31 ? sp : derived[register]
    }

    /// Register 31 in an ordinary data operand means zero.
    mutating func replace(_ register: Int, withFrameAddress address: Int? = nil) {
        guard register != 31 else { return }
        intact &= ~FRRegisters.bit(register)
        if register < 31 { derived[register] = address }
    }

    mutating func drop(_ mask: UInt64) {
        intact &= ~mask
        if !derived.isEmpty { derived = derived.filter { mask & FRRegisters.bit($0.key) == 0 } }
    }

    func touchesFrame(_ mask: UInt64) -> Bool {
        derived.keys.contains { mask & FRRegisters.bit($0) != 0 }
    }

    static func checkSP(_ offset: Int) throws {
        guard (-1_048_576...0).contains(offset), offset.isMultiple(of: 16) else { throw FRReason.frameAddress }
    }

    mutating func changeSP(to offset: Int) throws {
        try Self.checkSP(offset)
        if offset > sp {
            for start in saves.keys where start < offset {
                guard start + 8 <= offset else { throw FRReason.partialSave }
                saves[start] = nil
            }
            initialized = initialized.compactMap { bytes in
                bytes.upperBound > offset ? max(offset, bytes.lowerBound)..<bytes.upperBound : nil
            }
        }
        sp = offset
    }

    /// Check the full access against the private interval, including a pre-index allocation.
    func check(_ bytes: Range<Int>, newSP: Int) throws {
        guard bytes.lowerBound >= min(sp, newSP) else { throw FRReason.frameAddress }
        guard bytes.upperBound <= 0 else { throw FRReason.callerStack }
    }

    /// Record written bytes as sorted disjoint runs, joining adjacent writes.
    private mutating func initialize(_ bytes: Range<Int>) throws {
        var lower = bytes.lowerBound, upper = bytes.upperBound
        var first = 0
        while first < initialized.count && initialized[first].upperBound < lower { first += 1 }
        var last = first
        while last < initialized.count && initialized[last].lowerBound <= upper {
            lower = min(lower, initialized[last].lowerBound)
            upper = max(upper, initialized[last].upperBound)
            last += 1
        }
        initialized.replaceSubrange(first..<last, with: [lower..<upper])
        if initialized.count > 64 { throw FRReason.functionLimit }
    }

    /// Suppress a private save until there is an actual use other than restoring the same register.
    mutating func store(_ from: Int, at bytes: Range<Int>?, inputs: inout UInt64) throws {
        if derived[from] != nil { throw FRReason.frameEscape }
        let source = intact & FRRegisters.bit(from)
        if let bytes {
            for start in saves.keys where bytes.overlaps(start..<(start + 8)) {
                guard bytes.lowerBound <= start, start + 8 <= bytes.upperBound else { throw FRReason.partialSave }
                saves[start] = nil
            }
            try initialize(bytes)
            if bytes.count == 8 && source & FRRegisters.saves != 0 {
                saves[bytes.lowerBound] = from
                if saves.count > 64 { throw FRReason.functionLimit }
                return
            }
        }
        inputs |= source & FRRegisters.inputs
    }

    /// A nil destination is a load through a borrowed address. Such a load never restores the caller.
    mutating func load(_ bytes: Range<Int>, into destination: Int?, inputs: inout UInt64) throws {
        guard initialized.contains(where: {
            $0.lowerBound <= bytes.lowerBound && $0.upperBound >= bytes.upperBound
        }) else { throw FRReason.uninitializedFrame }
        if let destination { replace(destination) }
        for (start, saved) in saves where bytes.overlaps(start..<(start + 8)) {
            let value = FRRegisters.bit(saved)
            if destination == saved && start == bytes.lowerBound && bytes.count == 8 {
                intact |= value
            } else {
                inputs |= value & FRRegisters.inputs
            }
        }
    }
}
