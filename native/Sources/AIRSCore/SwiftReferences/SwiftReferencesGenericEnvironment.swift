import Foundation

extension SRKind {
    /// §2.20.
    static let genericEnvironment = SRKind(name: "genericEnvironment", read: { try SREnvironment.read($0, $1) })
}

private enum SREnvironment {
    static func read(_ reading: SRReading, _ r: SRRecord) throws {
        try reading.require(r.address, 4)
        let flags = try reading.word(r.address)
        let levels = Int(flags & 0xfff), count = Int(flags >> 12 & 0xffff)
        try reading.value(r, 0)
        if flags >> 28 != 0 || levels == 0 {
            r.noEnd("environmentFlags")
            return
        }
        // All counts are read before any is claimed.
        try reading.require(r.address + 4, 2 * levels)
        let counts = try (0..<levels).map { Int(try reading.half(r.address + SRAddress(4 + 2 * $0))) }
        for index in 0..<levels { try reading.value(r, 4 + 2 * index, 2) }
        if zip(counts, counts.dropFirst()).contains(where: { $0 > $1 }) {
            r.noEnd("environmentCounts")
            return
        }
        let parameters = counts[levels - 1]
        var at = 4 + 2 * levels
        try reading.require(r.address + SRAddress(at), parameters)
        if parameters != 0 { try reading.value(r, at, parameters) }
        at = try reading.pad(r, at + parameters)
        try reading.require(r.address + SRAddress(at), 12 * count)
        var last = -1  // the highest parameter of a requirement of kind 5

        func requirement(_ at: Int) throws -> Int {
            if try reading.word(r.address + SRAddress(at)) & 31 == 5 {
                let index = Int(try reading.half(r.address + SRAddress(at + 8)))
                if index != 0xffff { last = max(last, index) }
            }
            return try SRGenerics.requirement(reading, r, at)
        }

        for _ in 0..<count {
            try Task.checkCancellation()
            at = try requirement(at)
        }
        // Behind the counted requirements the compiler writes one for each parameter that suppresses.
        while (try? reading.require(r.address + SRAddress(at), 12)) != nil {
            try Task.checkCancellation()
            let place = r.address + SRAddress(at)
            let flags = try reading.word(place), subject = try reading.signed(place + 4)
            let index = Int(try reading.half(place + 8)), suppressed = try reading.half(place + 10)
            let name = place + 4 + SRAddress(subject)
            if (flags != 5 && flags != 0x25) || !(last < index && index < parameters) || !(1...3).contains(suppressed)
                || reading.section(name) != "__TEXT,__swift5_typeref" {
                break
            }
            at = try requirement(at)
            r.reasons.insert("observedLayout")  // nothing states how many of these there are
        }
    }
}
