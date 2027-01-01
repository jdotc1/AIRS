import Foundation

extension SRKind {
    /// §2.8.
    static let protocolList = SRKind(name: "protocolList", listSections: ["__swift5_protos"], read: { reading, r in
        for at in try SRSectionList.entries(reading, r) {
            try Task.checkCancellation()
            try reading.context(r, at)
        }
    })
}
