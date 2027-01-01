import Foundation

/// §2.9.
enum SRWitnessLayout {
    private enum Shape: Hashable {
        case sized(words: Int, protocol: SRAddress?)
        case unknown(String)
    }

    /// The protocol descriptor of a conformance when it stands in this image, else the reason.
    private static func protocolOf(_ reading: SRReading, _ conformance: SRAddress) throws
        -> (address: SRAddress?, why: String) {
        let value = try reading.signed(conformance)
        var target = conformance + SRAddress(value)
        if value & 1 != 0 {
            guard let found = reading.slot(conformance + SRAddress(value & ~1)) else { return (nil, "protocolUnresolved") }
            guard let address = found.address else { return (nil, "importedProtocol") }
            target = address
        }
        guard (try? reading.require(target, 24)) != nil, try reading.word(target) & 0x1f == 3 else {
            return (nil, "protocolUnresolved")
        }
        return (target, "")
    }

    /// The words of the table that a conformance names and its protocol, or why it has no length.
    private static func shape(_ reading: SRReading, _ conformance: SRAddress) throws -> Shape {
        func word(_ offset: Int) throws -> UInt32 { try reading.word(conformance + SRAddress(offset)) }
        let flags = try word(12)
        let found = try protocolOf(reading, conformance)
        if flags & 0x20000 == 0 {
            guard let address = found.address else { return .unknown(found.why) }
            return .sized(words: 1 + Int(try reading.word(address + 16)), protocol: address)
        }
        if flags & ~0xff0f_fff8 != 0 { return .unknown("unrecognizedFlags") }
        var at = 16 + (flags & 0x40 != 0 ? 4 : 0) + 12 * Int(flags >> 8 & 0xff) + 8 * Int(flags >> 24)
        if flags & 0x10000 != 0 { at += 4 + 8 * Int(try word(at)) }
        let words = try reading.half(conformance + SRAddress(at))
        return words != 0 ? .sized(words: Int(words), protocol: found.address) : .unknown("noWordCount")
    }

    /// One word of a witness table. `requirement` is its kind, nil when the protocol is elsewhere.
    private static func word(_ reading: SRReading, _ r: SRRecord, _ offset: Int, _ requirement: UInt32?) throws {
        guard let found = reading.slot(r.address + SRAddress(offset)) else {
            if try reading.filled(r.address + SRAddress(offset), 8) {
                try reading.notRead(r, offset, 8)
            } else {
                try reading.value(r, offset, 8)
            }
            return
        }
        // Of an associated type or conformance, bit 0 marks a mangled name. Without the protocol the place of
        // the names tells: nothing else that a witness word leads to is odd.
        var tagged = false
        if let target = found.address, target & 1 != 0 {
            if let requirement {
                tagged = requirement == 7 || requirement == 8
            } else {
                tagged = reading.section(target) == "__TEXT,__swift5_typeref"
            }
        }
        let target = try reading.pointer(r, offset, mask: tagged ? 1 : 0)
        if tagged, let target { try reading.reach(target, .mangledName) }
    }

    static func read(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        if r.address % 8 != 0 {
            r.noEnd("misaligned")
            return
        }
        var shapes: Set<Shape> = []
        for conformance in r.conformances.union(reading.users(ofTable: r.address)) {
            try Task.checkCancellation()
            shapes.insert(try shape(reading, conformance))
        }
        let only: Shape = shapes.count == 1 ? shapes.first! : .unknown(shapes.isEmpty ? "noConformance" : "twoShapes")
        guard case .sized(let words, let proto) = only else {
            if case .unknown(let why) = only { r.noEnd(why) }
            try word(reading, r, 0, nil)  // the conformance descriptor
            return
        }
        try reading.require(r.address, 8 * words)
        var kinds: [UInt32] = []
        if let proto {
            let signature = Int(try reading.word(proto + 12)), count = Int(try reading.word(proto + 16))
            let first = proto + SRAddress(24 + 12 * signature)
            try reading.require(first, 8 * count)
            kinds = try (0..<max(0, min(count, words - 1))).map { try reading.word(first + SRAddress(8 * $0)) & 0xf }
            if words > 1 + count { r.noEnd("wordsBeyondRequirements") }
        }
        for index in 0..<words {
            try Task.checkCancellation()
            try word(reading, r, 8 * index, index > 0 && index <= kinds.count ? kinds[index - 1] : nil)
        }
    }
}
