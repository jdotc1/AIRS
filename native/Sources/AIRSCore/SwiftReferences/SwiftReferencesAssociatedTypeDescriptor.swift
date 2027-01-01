import Foundation

extension SRKind {
    /// §2.7.
    static let associatedTypeDescriptor = SRKind(name: "associatedTypeDescriptor", through: ("__swift5_assocty", false), read: { reading, r in
        try reading.require(r.address, 16)
        try reading.name(r, 0)
        try reading.name(r, 4)
        let count = Int(try reading.word(r.address + 8)), size = try reading.word(r.address + 12)
        try reading.value(r, 8, 8)
        if size != 8 {
            r.noEnd("recordSize")
            return
        }
        try reading.require(r.address + 16, 8 * count)
        for index in 0..<count {
            try Task.checkCancellation()
            let at = 16 + 8 * index
            try reading.string(r, at)
            try reading.name(r, at + 4)
        }
    })
}
