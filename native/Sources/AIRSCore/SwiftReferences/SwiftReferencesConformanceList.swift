import Foundation

extension SRKind {
    /// §2.8.
    static let conformanceList = SRKind(name: "conformanceList", listSections: ["__swift5_proto"], read: { reading, r in
        for at in try SRSectionList.entries(reading, r) {
            try Task.checkCancellation()
            if let target = try reading.relative(r, at) { try reading.reach(target, .conformanceDescriptor) }
        }
    })
}
