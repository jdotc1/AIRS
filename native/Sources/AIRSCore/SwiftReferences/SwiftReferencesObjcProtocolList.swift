import Foundation

extension SRKind {
    /// §2.14.
    static let objcProtocolList = SRKind(name: "objcProtocolList", read: { reading, r in
        r.alignment = 8
        let count = try reading.quad(r.address)
        try reading.value(r, 0, 8)
        guard count <= UInt64(reading.image.bytes.count) else { throw SMDeclined("unmappedAddress") }
        try reading.require(r.address + 8, 8 * Int(count))
        for index in 0..<Int(count) {
            try Task.checkCancellation()
            if let target = try SRObjCLayout.wordSlot(reading, r, 8 + 8 * index) {
                try SRObjCLayout.dataRecord(reading, target, .objcProtocol)
            }
        }
    })
}
