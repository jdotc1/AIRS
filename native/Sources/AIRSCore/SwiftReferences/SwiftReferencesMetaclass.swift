import Foundation

extension SRKind {
    /// §2.13: an Objective-C class object of five words.
    static let metaclass = SRKind(name: "metaclass", read: { reading, r in
        try SRClassLayout.metaclass(reading, r)
    })
}
