import Foundation

/// The parts that several descriptors share: the head of a context, a requirement and a generic context.
enum SRGenerics {
    /// MethodDescriptorFlags and ProtocolRequirementFlags: IsAsyncMask, and the kinds of the coroutines, for which
    /// the same bit means a callee-allocated coroutine.
    static let method = (bit: UInt32(0x40), coroutines: [UInt32(4), 5])
    static let requirement = (bit: UInt32(0x20), coroutines: [UInt32(5), 6])

    /// §2.6: flags and parent, and what flags are read. The flags, or nil.
    static func contextHead(_ reading: SRReading, _ r: SRRecord, size: Int, allowed: UInt32) throws -> UInt32? {
        try reading.require(r.address, size)
        let flags = try reading.word(r.address)
        try reading.value(r, 0)
        try reading.context(r, 4, nullable: true)
        if flags & ~allowed != 0 {
            r.noEnd("unrecognizedFlags")
            return nil
        }
        return flags
    }

    /// §2.3: one generic requirement of 12 bytes. The offset behind it.
    static func requirement(_ reading: SRReading, _ r: SRRecord, _ at: Int) throws -> Int {
        let kind = try reading.word(r.address + SRAddress(at)) & 0x1f
        try reading.value(r, at)
        try reading.name(r, at + 4)
        switch kind {
        case 0:
            // Bit 1 says an Objective-C protocol, which is not a context.
            if try reading.word(r.address + SRAddress(at + 8)) & 2 != 0 {
                try reading.indirectable(r, at + 8, mask: 3)
            } else {
                try reading.context(r, at + 8, mask: 3)
            }
        case 1, 2, 4: try reading.name(r, at + 8)
        case 5, 31: try reading.value(r, at + 8)
        default: try reading.notRead(r, at + 8, 4)
        }
        return at + 12
    }

    private static func requirements(_ count: Int, _ reading: SRReading, _ r: SRRecord, _ start: Int) throws -> Int {
        var at = start
        for _ in 0..<count {
            try Task.checkCancellation()
            at = try requirement(reading, r, at)
        }
        return at
    }

    /// §2.3: a generic context from `start`. The offset behind it, or nil.
    static func context(_ reading: SRReading, _ r: SRRecord, _ start: Int, ofType: Bool) throws -> Int? {
        var at = start
        func half(_ offset: Int) throws -> Int { Int(try reading.half(r.address + SRAddress(offset))) }
        func require(_ offset: Int, _ size: Int) throws { try reading.require(r.address + SRAddress(offset), size) }
        if ofType {
            try reading.relative(r, at)  // the instantiation cache
            try reading.relative(r, at + 4, nullable: true)  // the default instantiation pattern
            at += 8
        }
        try require(at, 8)
        let parameters = try half(at), count = try half(at + 2), flags = try half(at + 6)
        try reading.value(r, at, 8)
        at += 8
        if flags & ~7 != 0 {
            r.noEnd("genericFlags")
            return nil
        }
        try require(at, parameters + 12 * count)
        if parameters != 0 { try reading.value(r, at, parameters) }
        at = try reading.pad(r, at + parameters)
        at = try requirements(count, reading, r, at)
        if flags & 1 != 0 {
            try require(at, 2)
            let packs = try half(at)
            try reading.value(r, at, 4)
            at += 4
            if packs != 0 {
                try require(at, 8 * packs)
                try reading.value(r, at, 8 * packs)
                at += 8 * packs
            }
        }
        if flags & 2 != 0 {
            try require(at, 2)
            let protocols = try half(at)
            if protocols == 0 || protocols & ~3 != 0 {
                r.noEnd("invertedProtocols")
                return nil
            }
            try reading.value(r, at, 2)
            at += 2
            var last = 0
            for _ in 0..<protocols.nonzeroBitCount {
                try require(at, 2)
                last = try half(at)
                try reading.value(r, at, 2)
                at += 2
            }
            at = try reading.pad(r, at)
            try require(at, 12 * last)
            at = try requirements(last, reading, r, at)
        }
        if flags & 4 != 0 {
            at = try reading.pad(r, at)
            let values = Int(try reading.word(r.address + SRAddress(at)))
            try require(at, 4 + 4 * values)
            try reading.value(r, at, 4 + 4 * values)
            at += 4 + 4 * values
        }
        return at
    }
}
