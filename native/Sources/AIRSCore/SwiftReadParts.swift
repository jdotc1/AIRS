import Foundation

/// One ARM64 slice as it was read, for the readers that take its bytes.
public struct SwiftImageSlice: Sendable {
    public let bytes: [UInt8]
    public let slice: SwiftMetadataSlice
    /// The file the bytes came from: the input, or the principal executable of an app.
    public let image: URL

    public init(bytes: [UInt8], slice: SwiftMetadataSlice, image: URL) {
        self.bytes = bytes
        self.slice = slice
        self.image = image
    }
}

/// Where a long read stands. `total` is nil while it is not known.
public struct SwiftReadProgress: Equatable, Sendable {
    public let step: String
    public let done: Int
    public let total: Int?

    public init(step: String, done: Int, total: Int? = nil) {
        self.step = step
        self.done = done
        self.total = total
    }
}

/// A document that a longer read has finished before its own.
public enum SwiftReadPart: Sendable {
    case functions(SwiftFunctionMap, SwiftMetadataDocument)
    case staticData(SwiftStaticData)
}
