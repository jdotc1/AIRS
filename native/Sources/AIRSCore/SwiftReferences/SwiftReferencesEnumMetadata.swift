import Foundation

extension SRKind {
    /// §2.10.
    static let enumMetadata = SRKind(name: "enumMetadata", read: { reading, r in
        try SRMetadataLayout.read(reading, r, isEnum: true)
    })
}
