import Foundation

extension SRKind {
    /// §2.12. The runtime copies these words, so a reference among them is a pointer.
    static let metadataExtraData = SRKind(name: "metadataExtraData", turn: 1, read: { reading, r in
        r.alignment = 8
        if r.words.count > 1 { r.reasons.insert("twoLengths") }
        let words = r.words.max() ?? 0
        try reading.require(r.address, 8 * words)
        for index in 0..<words {
            try Task.checkCancellation()
            if reading.slot(r.address + SRAddress(8 * index)) != nil {
                try reading.pointer(r, 8 * index)
            } else {
                try reading.value(r, 8 * index, 8)
            }
        }
        for data in r.classData.sorted() where data + 9 <= words {
            try SRObjCLayout.lists(reading, r, 8 * data)
        }
    })
}
