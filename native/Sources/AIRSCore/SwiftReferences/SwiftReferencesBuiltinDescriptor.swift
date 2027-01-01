import Foundation

extension SRKind {
    /// §2.16.
    static let builtinDescriptor = SRKind(name: "builtinDescriptor", through: ("__swift5_builtin", false), read: { reading, r in
        try reading.require(r.address, 20)
        try reading.name(r, 0, nullable: true)
        try reading.value(r, 4)
        if try reading.word(r.address + 8) & 0xfffe_0000 != 0 {
            try reading.notRead(r, 8, 4)
        } else {
            try reading.value(r, 8)
        }
        try reading.value(r, 12)
        try reading.value(r, 16)
    })
}
