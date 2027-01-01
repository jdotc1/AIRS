import Foundation

extension SRKind {
    /// §2.13.
    static let classMetadata = SRKind(name: "classMetadata", read: { reading, r in
        try SRClassLayout.metadata(reading, r)
    })
}
