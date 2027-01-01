import Foundation

extension SRKind {
    /// §2.14.
    static let objcMethodList = SRKind(name: "objcMethodList", read: { reading, r in
        try SRObjCLayout.methods(reading, r)
    })
}
