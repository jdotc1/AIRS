import Foundation

extension SRKind {
    /// §2.17.
    static let multiPayloadDescriptor = SRKind(name: "multiPayloadDescriptor", through: ("__swift5_mpenum", false), read: { reading, r in
        try reading.require(r.address, 8)
        try reading.name(r, 0, nullable: true)
        let word = try reading.word(r.address + 4)
        let size = Int(word >> 16), flags = word & 0xffff
        if size == 0 {
            try reading.value(r, 4)
            r.noEnd("size")
            return
        }
        try reading.require(r.address + 4, 4 * size)
        if flags & 0xfffe != 0 {
            try reading.notRead(r, 4, 4)
        } else {
            try reading.value(r, 4)
        }
        for at in stride(from: 8, to: 4 + 4 * size, by: 4) {
            try Task.checkCancellation()
            try reading.value(r, at)
        }
    })
}
