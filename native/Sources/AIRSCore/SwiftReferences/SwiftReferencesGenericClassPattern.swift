import Foundation

extension SRKind {
    /// §2.12.
    static let genericClassPattern = SRKind(name: "genericClassPattern", read: { reading, r in
        try reading.require(r.address, 32)
        try reading.relative(r, 0)
        try reading.relative(r, 4, nullable: true)
        let flags = try reading.word(r.address + 8)
        try reading.value(r, 8)
        try reading.relative(r, 12)
        try reading.relative(r, 16, nullable: true)
        try reading.value(r, 20)
        for at in [24, 26, 28, 30] { try reading.value(r, at, 2) }
        if flags & ~0x8000_0003 != 0 {
            r.noEnd("unrecognizedFlags")
            return
        }
        var at = 32
        for bit: UInt32 in [1, 0x8000_0000] where flags & bit != 0 {
            at = try SRPatternLayout.partial(reading, r, at)
        }
        if flags & 1 != 0 { try SRPatternLayout.classData(reading, r) }
    })
}
