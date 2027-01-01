import Foundation

extension SRKind {
    /// §2.5.
    static let protocolDescriptor = SRKind(name: "protocolDescriptor", contextKind: 3, read: { reading, r in
        try reading.require(r.address, 24)
        let flags = try reading.word(r.address)
        try reading.value(r, 0)
        try reading.context(r, 4)
        try reading.string(r, 8)
        let signature = Int(try reading.word(r.address + 12)), requirements = Int(try reading.word(r.address + 16))
        try reading.value(r, 12, 8)
        try reading.string(r, 20, nullable: true)
        if flags & 0xff00_ffa0 != 0 {
            r.noEnd("unrecognizedFlags")
            return
        }
        var at = 24
        try reading.require(r.address + SRAddress(at), 12 * signature + 8 * requirements)
        for _ in 0..<signature {
            try Task.checkCancellation()
            at = try SRGenerics.requirement(reading, r, at)
        }
        for _ in 0..<requirements {
            try Task.checkCancellation()
            let requirement = try reading.word(r.address + SRAddress(at)) & 0xf
            let tagged = requirement == 7 || requirement == 8
            try reading.value(r, at)
            let word = try reading.signed(r.address + SRAddress(at + 4))
            let target = try reading.relative(r, at + 4, mask: tagged ? 1 : 0, nullable: true)
            if tagged, word & 1 != 0, let target, reading.section(target) == "__TEXT,__swift5_typeref" {
                try reading.reach(target, .mangledName)
            } else if !tagged {
                let flags = try reading.word(r.address + SRAddress(at))
                try reading.reachPointer(target, flags, SRGenerics.requirement)
            }
            at += 8
        }
    })
}
