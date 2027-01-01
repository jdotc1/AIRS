import Foundation

extension SRKind {
    /// The walk of M §5 (§2.2).
    static let mangledName = SRKind(name: "mangledName", read: { reading, r in
        /// The control bytes whose 4 bytes are a direct reference.
        let direct: Set<UInt8> = [0x01, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0x0c]
        // A pointer to a name says by bit 0 what it leads to.
        r.alignment = 2
        var at = 0
        while true {
            let byte = try reading.byte(r.address + SRAddress(at))
            if byte == 0 {
                try reading.value(r, at, 1)
                return
            }
            if (0x01...0x17).contains(byte) {
                try reading.value(r, at, 1)
                if byte == 1 || byte == 2 {
                    try reading.context(r, at + 1, mask: 0, slot: byte == 2)
                } else if direct.contains(byte) {
                    try reading.relative(r, at + 1)
                } else {
                    try reading.require(r.address + SRAddress(at + 1), 4)
                    try reading.notRead(r, at + 1, 4)
                }
                at += 5
            } else if (0x18...0x1f).contains(byte) {
                try reading.require(r.address + SRAddress(at + 1), 8)
                try reading.value(r, at, 1)
                try reading.notRead(r, at + 1, 8)
                at += 9
            } else {
                try reading.value(r, at, 1)
                at += 1
            }
            if at > 65_536 {
                r.noEnd("mangledNameLimit")
                return
            }
        }
    })
}
