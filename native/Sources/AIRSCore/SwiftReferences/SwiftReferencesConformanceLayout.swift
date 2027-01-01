import Foundation

/// §2.1.
enum SRConformanceLayout {
    static func read(_ reading: SRReading, _ r: SRRecord) throws {
        /// Bit 0 of the word says that the reference goes through a slot.
        let indirect: (Int64) -> Bool = { $0 & 1 != 0 }
        if r.address % 4 != 0 {
            r.noEnd("misaligned")
            return
        }
        try reading.require(r.address, 16)
        let flags = try reading.word(r.address + 12)
        try reading.context(r, 0)
        let type = flags >> 3 & 7
        switch type {
        case 0, 1: try reading.context(r, 4, mask: 0, slot: type == 1)
        case 3: try reading.relative(r, 4, slot: { _ in true })
        case 2: try reading.string(r, 4)
        default:
            try reading.notRead(r, 4, 4)
            r.noEnd("typeReferenceKind")
        }
        if let table = try reading.relative(r, 8, nullable: true) {
            try reading.reach(table, .witnessTable).conformances.insert(r.address)
        }
        try reading.value(r, 12)
        if flags & ~0xff0f_fff8 != 0 {
            r.noEnd("unrecognizedFlags")
            return
        }
        var at = 16
        func word(_ offset: Int) throws -> UInt32 { try reading.word(r.address + SRAddress(offset)) }
        if flags & 0x40 != 0 {
            try reading.context(r, at)
            at += 4
        }
        for _ in 0..<(flags >> 8 & 0xff) { at = try SRGenerics.requirement(reading, r, at) }
        for _ in 0..<(flags >> 24) {
            _ = try word(at + 4)
            try reading.value(r, at, 8)
            at += 8
        }
        if flags & 0x10000 != 0 {
            let count = Int(try word(at))
            try reading.value(r, at)
            at += 4
            try reading.require(r.address + SRAddress(at), 8 * count)
            for _ in 0..<count {
                try Task.checkCancellation()
                try reading.relative(r, at, mask: 1, slot: indirect)
                let witness = try reading.signed(r.address + SRAddress(at + 4))
                var tagged: Bool
                if let address = r.rows[at]?.facts.address, let word = try? reading.word(address) {
                    tagged = word & 0xf == 7 || word & 0xf == 8
                } else {  // an imported requirement: the word itself has to say it
                    let name = r.address + SRAddress(at + 4) + SRAddress(witness - 1)
                    tagged = witness & 1 != 0 && reading.section(name) == "__TEXT,__swift5_typeref"
                }
                let target = try reading.relative(r, at + 4, mask: tagged ? 1 : 0, nullable: true)
                if tagged, witness & 1 != 0, let target, reading.section(target) == "__TEXT,__swift5_typeref" {
                    try reading.reach(target, .mangledName)
                } else if !tagged {
                    try reading.reachPointer(target, reading.flags(r, at), SRGenerics.requirement)
                }
                at += 8
            }
        }
        if flags & 0x20000 != 0 {
            _ = try word(at)
            try reading.value(r, at)
            try reading.relative(r, at + 4, nullable: true)
            try reading.relative(r, at + 8, nullable: true)
            at += 12
        }
        if flags & 0x80000 != 0 {
            try reading.name(r, at)
            try reading.relative(r, at + 4, mask: 1, slot: indirect)
        }
    }
}
