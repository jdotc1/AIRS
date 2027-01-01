import Foundation

extension SRKind {
    /// §2.8.
    static let typeList = SRKind(name: "typeList", listSections: ["__swift5_types", "__swift5_types2"], read: { reading, r in
        for at in try SRSectionList.entries(reading, r) {
            try Task.checkCancellation()
            if try reading.word(r.address + SRAddress(at)) & 2 != 0 {
                try reading.notRead(r, at, 4)
            } else {
                try reading.context(r, at)
            }
        }
    })
}
