import Foundation

extension SRKind {
    /// §2.14.
    static let objcProtocol = SRKind(name: "objcProtocol", read: { reading, r in
        try SRObjCLayout.protocolRecord(reading, r)
    })
}
