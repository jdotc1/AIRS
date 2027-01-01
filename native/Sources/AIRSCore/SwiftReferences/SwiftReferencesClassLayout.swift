import Foundation

/// §2.13: class metadata and the metaclass.
enum SRClassLayout {
    /// Static metadata of the non-generic classes whose descriptors were read. A pointer slot that leads to such
    /// a descriptor from 64 bytes behind an address point gives a candidate.
    static func roots(_ reading: SRReading) throws {
        try reading.drain()
        var descriptors: Set<SRAddress> = []
        for (address, record) in reading.records where record.kind.name == "classDescriptor" && record.end != nil {
            let flags = try reading.word(address)
            if flags & 0x80 == 0 && flags >> 16 & 0x2000 == 0 { descriptors.insert(address) }
        }
        // In the order in which the slots first lead to each.
        var order: [SRAddress] = []
        var candidates: [SRAddress: [SRAddress]] = [:]
        for slot in reading.fixedSlots {
            let place = SRAddress(slot)
            guard let descriptor = reading.slot(place)?.address, descriptors.contains(descriptor),
                  isAddressPoint(reading, place - 64) else { continue }
            if candidates[descriptor] == nil { order.append(descriptor) }
            candidates[descriptor, default: []].append(place - 64)
        }
        for descriptor in order {
            guard let points = candidates[descriptor], points.count == 1 else { continue }  // none is taken
            let point = points[0]
            let before = Int(try reading.word(descriptor + 24)), after = Int(try reading.word(descriptor + 28))
            if before < 2 || after < 10 { continue }
            let start = point - SRAddress(8 * before), size = 8 * (before + after)
            guard (try? reading.require(start, size)) != nil else { continue }
            try reading.reach(start, .classMetadata).metadata = (point, 8 * before, size)
        }
    }

    /// Whether the bytes at `point` have the shape of a Swift class's address point.
    private static func isAddressPoint(_ reading: SRReading, _ point: SRAddress) -> Bool {
        if point % 8 != 0 || (try? reading.require(point, 80)) == nil
            || (reading.section(point) ?? "__TEXT,").utf8.starts(with: "__TEXT,".utf8) { return false }
        guard reading.slot(point) != nil, let data = reading.slot(point + 32)?.address else { return false }
        // Bit 1 marks a Swift class; before iOS 12.2, whose pointers are opcodes, bit 0.
        return data & 3 == 2 || (reading.image.fixups.isEmpty && data & 3 == 1)
    }

    /// Whether a superclass of the class at `start` stands in another image.
    private static func hasForeignSuperclass(_ reading: SRReading, _ start: SRAddress) throws -> Bool {
        try reading.superclasses.isForeign(start) { point in
            guard let found = reading.slot(point + 8) else { return .nothing }
            if let symbol = found.symbol { return .symbol(symbol) }
            guard let next = found.address else { return .nothing }
            return .point(next, mapped: (try? reading.require(next, 16)) != nil)
        }
    }

    static func metadata(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        guard let stated = r.metadata else {
            r.noEnd("noAddressPoint")  // a given root: only a descriptor slot says where the address point is
            return
        }
        let point = stated.point
        // Singleton initialization: the runtime's class initialization fills words.
        var filled = false
        if let descriptor = reading.slot(point + 64)?.address {
            filled = try reading.word(descriptor) >> 16 & 3 == 1
        }
        let start = Int(point - r.address)
        try reading.require(r.address, stated.size)
        if try reading.word(point + 60) != stated.before || reading.word(point + 56) != stated.size {
            r.noEnd("sizesDisagree")
        }
        func slot(_ offset: Int, filled: Bool = false) throws {
            try SRObjCLayout.wordSlot(reading, r, offset, filled: filled)
        }
        for offset in stride(from: 0, to: start, by: 8) {  // layout string, destroyer and value witness table
            try Task.checkCancellation()
            try slot(offset)
        }
        if let isa = try SRObjCLayout.wordSlot(reading, r, start), (try? reading.require(isa, 40)) != nil {
            try reading.reach(isa, .metaclass)
        }
        try slot(start + 8, filled: filled)  // superclass
        for offset in [16, 24] { try slot(start + offset) }  // cache
        let data = try SRObjCLayout.wordSlot(reading, r, start + 32, mask: 3)
        let foreign = try hasForeignSuperclass(reading, point)
        if foreign { r.relies.insert("superclassOfOtherImage") }
        if let data {
            let swift = (r.rows[start + 32]?.facts.tag ?? 0) & 3 != 0
            try SRObjCLayout.reachClassData(reading, data, foreign: foreign, swift: swift, filled: filled)
        }
        for offset in [40, 44] { try reading.value(r, start + offset) }  // flags and instance address point
        try reading.value(r, start + 48, 4, runtime: filled)  // instance size
        try reading.value(r, start + 52, 2, runtime: filled)  // instance alignment mask
        try reading.value(r, start + 54, 2)
        try reading.value(r, start + 56)
        try reading.value(r, start + 60)
        for offset in stride(from: start + 64, to: stated.size, by: 8) {  // descriptor, ivar destroyer, members
            try Task.checkCancellation()
            try slot(offset, filled: filled && offset >= start + 80)
        }
    }

    static func metaclass(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        try reading.require(r.address, 40)
        for offset in [0, 8, 16, 24] {  // the runtime can set the superclass of a metaclass it relocates
            try SRObjCLayout.wordSlot(reading, r, offset, filled: offset == 8 && r.objcFills)
        }
        if let data = try SRObjCLayout.wordSlot(reading, r, 32, mask: 3) {
            let swift = (r.rows[32]?.facts.tag ?? 0) & 3 != 0
            try SRObjCLayout.reachClassData(reading, data, foreign: false, swift: swift, filled: false)
        }
    }
}
