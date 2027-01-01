import Foundation

extension SRKind {
    /// §2.10.
    static let metadataCache = SRKind(name: "metadataCache", read: { reading, r in
        r.alignment = 8
        for at in [0, 8] { try reading.value(r, at, 8, runtime: true) }
    })
}
