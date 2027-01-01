import Foundation

/// §2.12: what the generic patterns share.
enum SRPatternLayout {
    /// Where in its extra data pattern a class pattern states the `class_ro_t` of the class and the metaclass.
    static func classData(_ reading: SRReading, _ r: SRRecord) throws {
        guard let target = r.rows[32]?.facts.address, let found = reading.records[target],
              found.kind.name == "metadataExtraData" else { return }
        let first = Int(try reading.half(r.address + 36))
        for offset in [24, 28] {
            let place = Int(try reading.half(r.address + SRAddress(offset))) - first
            if place >= 0 { found.classData.insert(place) }
        }
    }

    /// A reference to words that are copied into the metadata, their place and their number. The offset behind.
    static func partial(_ reading: SRReading, _ r: SRRecord, _ at: Int) throws -> Int {
        let words = try reading.half(r.address + SRAddress(at + 6))
        let target = try reading.relative(r, at, nullable: words == 0)
        try reading.value(r, at + 4, 2)
        try reading.value(r, at + 6, 2)
        if let target, words != 0 {
            let found = try reading.reach(target, .metadataExtraData)
            if found.done && !found.words.contains(Int(words)) { reading.late(found, at: target, "twoLengths") }
            found.words.insert(Int(words))
        }
        return at + 8
    }
}
