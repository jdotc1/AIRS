import Foundation

extension SRKind {
    /// §2.2.
    static let enumDescriptor = SRKind(name: "enumDescriptor", contextKind: 18, read: { reading, r in
        try SRTypeLayout.read(reading, r, isClass: false)
        try SRTypeLayout.reachInitialization(reading, r)
    })
}
