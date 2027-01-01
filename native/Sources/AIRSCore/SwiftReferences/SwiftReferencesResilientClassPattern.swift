import Foundation

extension SRKind {
    /// §2.12.
    static let resilientClassPattern = SRKind(name: "resilientClassPattern", read: { reading, r in
        try reading.require(r.address, 24)
        try reading.relative(r, 0, nullable: true)
        try reading.relative(r, 4)
        try reading.relative(r, 8, nullable: true)
        try reading.value(r, 12)
        let data = try reading.relative(r, 16, nullable: true)
        let metaclass = try reading.relative(r, 20, nullable: true)
        // The runtime uses both where they stand: the metadata it makes leads to this class_ro_t and object.
        if let data, data % 8 == 0 {
            try SRObjCLayout.reachClassData(reading, data, foreign: false, swift: true, filled: true)
        }
        if let metaclass, metaclass % 8 == 0, (try? reading.require(metaclass, 40)) != nil,
           !(reading.section(metaclass) ?? "__TEXT,").utf8.starts(with: "__TEXT,".utf8) {
            try reading.reach(metaclass, .metaclass).objcFills = true
        }
    })
}
