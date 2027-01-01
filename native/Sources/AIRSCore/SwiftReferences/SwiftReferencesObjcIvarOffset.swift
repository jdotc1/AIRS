import Foundation

extension SRKind {
    /// §2.14.
    static let objcIvarOffset = SRKind(name: "objcIvarOffset", turn: 2, read: { reading, r in
        try SRObjCLayout.ivarOffset(reading, r)
    })
}
