import Foundation

/// The words a person searches for, prepared once and then looked for in a great many texts.
///
/// Words and a text that are both ASCII are compared byte by byte, without regard to case. Everything
/// else is left to Foundation, which knows accents and the language of the person.
public struct SearchWords: Sendable {
    public let text: String
    private let bytes: [UInt8]?

    public init(_ query: String) {
        text = query.trimmingCharacters(in: .whitespacesAndNewlines)
        bytes = text.utf8.allSatisfy { $0 < 0x80 } ? text.utf8.map(Self.lowercased) : nil
    }

    public var isEmpty: Bool { text.isEmpty }

    /// Empty words are in every text.
    public func isIn(_ other: String) -> Bool {
        if isEmpty { return true }
        if let bytes {
            var other = other
            if let found = other.withUTF8({ Self.find(bytes, in: $0) }) { return found }
        }
        return other.localizedCaseInsensitiveContains(text)
    }

    /// Nil when the text is not ASCII.
    private static func find(_ words: [UInt8], in text: UnsafeBufferPointer<UInt8>) -> Bool? {
        guard text.allSatisfy({ $0 < 0x80 }) else { return nil }
        guard text.count >= words.count else { return false }
        let first = words[0]
        for start in 0...(text.count - words.count) where lowercased(text[start]) == first {
            var length = 1
            while length < words.count, lowercased(text[start + length]) == words[length] { length += 1 }
            if length == words.count { return true }
        }
        return false
    }

    private static func lowercased(_ byte: UInt8) -> UInt8 {
        (0x41...0x5A).contains(byte) ? byte | 0x20 : byte
    }
}
