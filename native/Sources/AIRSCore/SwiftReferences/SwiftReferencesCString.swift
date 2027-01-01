import Foundation

extension SRKind {
    /// Bytes to the first zero byte.
    static let cString = SRKind(name: "cString", through: ("__swift5_reflstr", true), read: { reading, r in
        r.alignment = 1
        for at in 0...65_536 {
            let byte = try reading.byte(r.address + SRAddress(at))
            try reading.value(r, at, 1)
            if byte == 0 { return }
        }
        r.noEnd("stringLimit")
    })
}
