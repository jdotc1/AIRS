import Foundation

extension SRKind {
    /// §2.12.
    static let genericValuePattern = SRKind(name: "genericValuePattern", read: { reading, r in
        try reading.require(r.address, 16)
        try reading.relative(r, 0)
        try reading.relative(r, 4, nullable: true)
        let flags = try reading.word(r.address + 8)
        try reading.value(r, 8)
        if let table = try reading.indirectable(r, 12) {
            // The pattern's metadata kind.
            try reading.witnesses(table, ofEnum: flags >> 21 == 0x201 || flags >> 21 == 0x202, runtime: false)
        }
        if flags & ~0xffe0_0003 != 0 {
            r.noEnd("unrecognizedFlags")
        } else if flags & 1 != 0 {
            _ = try SRPatternLayout.partial(reading, r, 16)
        }
    })
}
