import Foundation

/// A record that a consumer knows from its own analysis of the code (§1.1).
public struct SwiftReferencesRoot: Equatable, Sendable {
    public let address: UInt64
    public let kind: String
    public init(address: UInt64, kind: String) {
        self.address = address
        self.kind = kind
    }
}

/// The native reader of `docs/swift/SWIFT_REFERENCES_CONTRACT.md`. The image is read as data and is never run.
public struct SwiftReferencesReader: Sendable {
    private let limits: SRLimits

    public init() { limits = SRLimits() }

    init(limits: SRLimits) { self.limits = limits }

    /// One thin Mach-O image: exactly the bytes of the selected slice.
    /// `rootsSource` says what made the list of roots; the document repeats it.
    public func read(_ image: [UInt8], roots: [SwiftReferencesRoot] = [],
                     rootsSource: String? = nil) throws -> SwiftReferencesDocument {
        let metadata = SMReading(try SMImage(image), pointerVersion: 2)
        func document(_ reading: SRReading) throws -> SwiftReferencesDocument {
            try SwiftReferencesDocument(image: metadata.result.image.json, records: try reading.walk(roots),
                                        reading: reading, rootsSource: roots.isEmpty ? nil : rootsSource, limits: limits)
        }
        let reading = try SRReading(metadata.image, metadata.resolver.pointers, limits)
        do {
            return try document(reading)
        } catch let refusal as SwiftMetadataRefusal {
            guard reading.foundGaps else { throw refusal }
        }
        // §2.23: the gaps refuse nothing that is read without them.
        return try document(try SRReading(metadata.image, metadata.resolver.pointers, limits, readsGaps: false))
    }
}
