import Foundation

extension SRKind {
    /// §2.11.
    static let valueWitnessTable = SRKind(name: "valueWitnessTable", turn: 1, read: { reading, r in
        r.alignment = 8
        try reading.require(r.address, 88)
        let runtime = r.runtimeFills
        for at in stride(from: 0, to: 64, by: 8) { try reading.wordOrSlot(r, at) }
        for (at, width) in [(64, 8), (72, 8), (80, 4), (84, 4)] {
            try reading.value(r, at, width, runtime: runtime)
        }
        let flags = try reading.word(r.address + 80)
        // What leads to it does not settle its length.
        if flags == 0 && r.enums.count != 1 { r.reasons.insert("enumWitnesses") }
        if flags != 0 ? flags & 0x20_0000 != 0 : r.enums.contains(true) {
            for at in [88, 96, 104] { try reading.wordOrSlot(r, at) }
        }
    })
}
