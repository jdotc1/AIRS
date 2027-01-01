import Foundation

extension SRKind {
    /// §2.2.
    static let classDescriptor = SRKind(name: "classDescriptor", contextKind: 16, read: { reading, r in
        try SRTypeLayout.read(reading, r, isClass: true)
        try SRTypeLayout.reachInitialization(reading, r)
    })
}
