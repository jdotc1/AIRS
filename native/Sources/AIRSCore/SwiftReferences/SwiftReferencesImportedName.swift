import Foundation

extension SRKind {
    /// §2.4: strings up to an empty one.
    static let importedName = SRKind(name: "importedName", read: { reading, r in
        r.alignment = 1
        var start = 0
        for at in 0...65_536 {
            let byte = try reading.byte(r.address + SRAddress(at))
            try reading.value(r, at, 1)
            if byte == 0 {
                if at == start { return }
                start = at + 1
            }
        }
        r.noEnd("stringLimit")
    })
}
