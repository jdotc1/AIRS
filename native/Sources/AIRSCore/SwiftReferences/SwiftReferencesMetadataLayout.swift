import Foundation

/// §2.10: struct and enum metadata.
enum SRMetadataLayout {
    /// The record starts at the layout string word, 16 bytes in front of the address point.
    static func read(_ reading: SRReading, _ r: SRRecord, isEnum: Bool) throws {
        r.alignment = 8
        try reading.require(r.address, 32)
        let descriptor = reading.slot(r.address + 24)?.address
        let flags = try descriptor.map { try reading.word($0) }
        let word = try reading.quad(r.address + 16)
        guard let descriptor, let flags, flags & 0x1f == (isEnum ? 18 : 17), word == (isEnum ? 0x201 : 0x200),
              flags & 0x80 == 0 else {
            r.noEnd("metadataKind")
            return
        }
        let runtime = flags >> 16 & 3 == 1
        try reading.wordOrSlot(r, 0, runtime: runtime)  // the layout string
        if let table = try reading.wordOrSlot(r, 8, runtime: runtime) {
            try reading.witnesses(table, ofEnum: isEnum, runtime: runtime)
        }
        try reading.value(r, 16, 8)
        try reading.pointer(r, 24)
        try reading.reachContext(descriptor)
        if isEnum {
            // The payload size word, in words from the address point.
            let size = Int(try reading.word(descriptor + 20) >> 24)
            if size != 0 {
                if size < 2 {
                    r.noEnd("payloadSizeOffset")
                    return
                }
                try reading.value(r, 16 + 8 * size, 8, runtime: runtime)
            }
            return
        }
        let fields = Int(try reading.word(descriptor + 20)), vector = Int(try reading.word(descriptor + 24))
        if vector == 0 { return }
        if vector < 2 {
            r.noEnd("fieldOffsetVector")
            return
        }
        var at = 16 + 8 * vector
        try reading.require(r.address + SRAddress(at), 4 * fields)
        for _ in 0..<fields {
            try Task.checkCancellation()
            try reading.value(r, at, 4, runtime: runtime)
            at += 4
        }
        _ = try reading.pad(r, at, alignment: 8)
    }
}
