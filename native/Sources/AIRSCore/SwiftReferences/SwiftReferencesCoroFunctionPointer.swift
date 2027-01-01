import Foundation

extension SRKind {
    /// §2.21.
    static let coroFunctionPointer = SRKind(name: "coroFunctionPointer", read: { reading, r in
        r.alignment = 8
        try reading.require(r.address, 16)
        try reading.relative(r, 0)
        try reading.value(r, 4)
        try reading.value(r, 8, 8)
    })
}
