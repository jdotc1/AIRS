import Foundation

extension SRKind {
    /// §2.1.
    static let conformanceDescriptor = SRKind(name: "conformanceDescriptor", read: { reading, r in
        try SRConformanceLayout.read(reading, r)
    })
}
