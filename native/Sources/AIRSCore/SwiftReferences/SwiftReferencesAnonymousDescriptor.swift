import Foundation

extension SRKind {
    /// §2.6.
    static let anonymousDescriptor = SRKind(name: "anonymousDescriptor", contextKind: 2, read: { reading, r in
        guard let flags = try SRGenerics.contextHead(reading, r, size: 8, allowed: 0x100df) else { return }
        var at: Int? = 8
        if flags & 0x80 != 0 { at = try SRGenerics.context(reading, r, 8, ofType: false) }
        if let at, flags & 0x10000 != 0 { try reading.name(r, at) }
    })
}
