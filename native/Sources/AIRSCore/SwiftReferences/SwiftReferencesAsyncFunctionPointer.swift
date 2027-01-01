import Foundation

extension SRKind {
    /// §2.21.
    static let asyncFunctionPointer = SRKind(name: "asyncFunctionPointer", read: { reading, r in
        r.alignment = 8
        try reading.require(r.address, 8)
        try reading.relative(r, 0)
        try reading.value(r, 4)
    })
}
