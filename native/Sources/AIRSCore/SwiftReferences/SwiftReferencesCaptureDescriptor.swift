import Foundation

extension SRKind {
    /// §2.15.
    static let captureDescriptor = SRKind(name: "captureDescriptor", through: ("__swift5_capture", false), read: { reading, r in
        try reading.require(r.address, 12)
        let captures = Int(try reading.word(r.address)), sources = Int(try reading.word(r.address + 4))
        for at in [0, 4, 8] { try reading.value(r, at) }
        try reading.require(r.address + 12, 4 * captures + 8 * sources)
        var at = 12
        for _ in 0..<captures {
            try Task.checkCancellation()
            try reading.name(r, at, nullable: true)
            at += 4
        }
        for _ in 0..<sources {
            try Task.checkCancellation()
            try reading.name(r, at, nullable: true)
            try reading.string(r, at + 4, nullable: true)
            at += 8
        }
    })
}
