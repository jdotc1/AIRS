import Foundation

extension SRKind {
    /// §2.9.
    static let witnessTable = SRKind(name: "witnessTable", read: { reading, r in
        try SRWitnessLayout.read(reading, r)
    })
}
