import Foundation

extension SRKind {
    /// §2.14.
    static let objcIvarList = SRKind(name: "objcIvarList", read: { reading, r in
        try SRObjCLayout.ivars(reading, r)
    })
}
