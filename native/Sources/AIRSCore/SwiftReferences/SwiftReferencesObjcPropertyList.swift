import Foundation

extension SRKind {
    /// §2.14.
    static let objcPropertyList = SRKind(name: "objcPropertyList", read: { reading, r in
        guard let offsets = try SRObjCLayout.entries(reading, r, mask: 0, size: { _ in 16 })?.offsets else { return }
        for at in offsets {
            try Task.checkCancellation()
            try SRObjCLayout.textPointer(reading, r, at)
            try SRObjCLayout.textPointer(reading, r, at + 8)
        }
    })
}
