import Foundation

extension SRKind {
    /// §2.2.
    static let structDescriptor = SRKind(name: "structDescriptor", contextKind: 17, read: { reading, r in
        try SRTypeLayout.read(reading, r, isClass: false)
        try SRTypeLayout.reachInitialization(reading, r)
    })
}
