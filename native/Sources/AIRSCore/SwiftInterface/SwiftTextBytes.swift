// Names and texts of a document are compared by their UTF-8 bytes. Swift compares and hashes a `String`
// by Unicode equivalence, which takes quadratic time on a long run of combining marks and makes one name
// of two that differ only in how an accent is encoded.

/// Only for our own literals. The type is not `String`, so that `SMBytes.init` stays one function.
extension SMBytes: ExpressibleByStringLiteral {
    init(stringLiteral value: StaticString) { self.init(value.description) }
}

extension StringProtocol {
    func isSame(_ other: some StringProtocol) -> Bool { utf8.elementsEqual(other.utf8) }
    func begins(_ prefix: some StringProtocol) -> Bool { utf8.starts(with: prefix.utf8) }
    /// What follows the first `count` bytes, which end at a character of ours.
    func afterBytes(_ count: Int) -> String { String(decoding: utf8.dropFirst(count), as: UTF8.self) }
}
