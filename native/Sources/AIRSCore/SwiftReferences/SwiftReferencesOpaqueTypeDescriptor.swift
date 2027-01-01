import Foundation

extension SRKind {
    /// §2.6.
    static let opaqueTypeDescriptor = SRKind(name: "opaqueTypeDescriptor", contextKind: 4, read: { reading, r in
        guard let flags = try SRGenerics.contextHead(reading, r, size: 8, allowed: 0xffff_00ff) else { return }
        var at = 8
        if flags & 0x80 != 0 {
            guard let end = try SRGenerics.context(reading, r, at, ofType: false) else { return }
            at = end
        }
        try reading.require(r.address + SRAddress(at), 4 * Int(flags >> 16))
        for _ in 0..<(flags >> 16) {
            try reading.name(r, at)
            at += 4
        }
        if flags & 0x20 != 0 {
            try reading.require(r.address + SRAddress(at), 2)
            try reading.value(r, at, 2)
        }
    })
}
