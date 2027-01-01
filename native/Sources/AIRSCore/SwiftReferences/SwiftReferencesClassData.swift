import Foundation

extension SRKind {
    /// §2.14.
    static let classData = SRKind(name: "classData", read: { reading, r in
        try SRObjCLayout.classData(reading, r)
    })
}
