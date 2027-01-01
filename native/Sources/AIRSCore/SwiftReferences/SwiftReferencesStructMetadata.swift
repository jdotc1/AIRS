import Foundation

extension SRKind {
    /// §2.10.
    static let structMetadata = SRKind(name: "structMetadata", read: { reading, r in
        try SRMetadataLayout.read(reading, r, isEnum: false)
    })
}
