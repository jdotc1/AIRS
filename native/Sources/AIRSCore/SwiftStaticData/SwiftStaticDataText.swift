import Foundation

/// The text of a string literal record, read from the slice at the address and for the size that the static
/// data document proves. No document states it, and nothing here changes one.
public struct SwiftStaticDataText: Sendable {
    private let image: SMImage
    /// The section the literals of the document lie in.
    private let strings: Range<UInt64>?

    public init?(slice: SwiftImageSlice) {
        guard let image = try? SMImage(slice.bytes) else { return nil }
        self.image = image
        strings = image.literalStrings?.range
    }

    /// nil for every record but a proven `stringLiteral`, and when its bytes are not valid UTF-8.
    public func text(of record: SwiftStaticData.Record) -> String? {
        guard record.kind == "stringLiteral", record.state == "proven", let size = record.size else { return nil }
        return text(at: record.address, size: size)
    }

    /// Exactly `size` bytes, all of them in the strings of the image: no end is searched for and no byte repaired.
    public func text(at address: UInt64, size: UInt64) -> String? {
        guard let strings, strings.contains(address), size <= strings.upperBound - address,
              let offset = try? image.offset(address, Int(size)) else { return nil }
        return String(bytes: image.bytes[offset..<(offset + Int(size))], encoding: .utf8)
    }
}
