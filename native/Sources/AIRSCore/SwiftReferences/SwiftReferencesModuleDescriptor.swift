import Foundation

extension SRKind {
    /// §2.6.
    static let moduleDescriptor = SRKind(name: "moduleDescriptor", contextKind: 0, read: { reading, r in
        _ = try SRGenerics.contextHead(reading, r, size: 12, allowed: 0x5f)
        try reading.string(r, 8)
    })
}
