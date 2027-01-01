import Foundation

extension SRKind {
    /// §2.19.
    static let keyPathArgumentWitnesses = SRKind(name: "keyPathArgumentWitnesses", read: { reading, r in
        r.alignment = 8
        try reading.require(r.address, 32)
        for at in stride(from: 0, to: 32, by: 8) {
            let place = r.address + SRAddress(at)
            if try reading.slot(place) == nil && !reading.filled(place, 8) {
                try reading.value(r, at, 8)
            } else {
                try reading.pointer(r, at)
            }
        }
    })
}
