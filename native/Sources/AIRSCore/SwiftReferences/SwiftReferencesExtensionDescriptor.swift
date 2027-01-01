import Foundation

extension SRKind {
    /// §2.6.
    static let extensionDescriptor = SRKind(name: "extensionDescriptor", contextKind: 1, read: { reading, r in
        let flags = try SRGenerics.contextHead(reading, r, size: 12, allowed: 0xdf)
        try reading.name(r, 8)
        if let flags, flags & 0x80 != 0 { _ = try SRGenerics.context(reading, r, 12, ofType: false) }
    })
}
