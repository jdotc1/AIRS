import Foundation

extension SRKind {
    /// §2.7.
    static let fieldDescriptor = SRKind(name: "fieldDescriptor", through: ("__swift5_fieldmd", false), read: { reading, r in
        try reading.require(r.address, 16)
        try reading.name(r, 0, nullable: true)
        try reading.name(r, 4, nullable: true)
        let size = try reading.half(r.address + 10)
        let count = Int(try reading.word(r.address + 12))
        try reading.value(r, 8, 8)
        if size != 12 {
            r.noEnd("recordSize")
            return
        }
        try reading.require(r.address + 16, 12 * count)
        for index in 0..<count {
            try Task.checkCancellation()
            let at = 16 + 12 * index
            try reading.value(r, at)
            try reading.name(r, at + 4, nullable: true)
            try reading.string(r, at + 8, nullable: true)
        }
    })
}
