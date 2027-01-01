import Foundation
import AIRSCore

/// What the session takes from a file. A test replaces a closure to hold or fail one job.
struct SwiftSessionReader: Sendable {
    var architectures: @Sendable (URL) async throws -> [String]
    var load: @Sendable (URL, String?) async throws -> SwiftImageSlice
    var types: @Sendable ([UInt8]) async throws -> SwiftMetadataDocument
    var functions: @Sendable ([UInt8]) async throws -> (SwiftFunctionMap, SwiftMetadataDocument)
    var calls: @Sendable ([UInt8], @escaping @Sendable (SwiftReadProgress) -> Void,
                         @escaping @Sendable (SwiftReadPart) -> Void) async throws -> SwiftSlotCalls
    var views: @Sendable ([UInt8]) async throws -> SwiftViewTrees
    var data: @Sendable ([UInt8]) async throws -> SwiftStaticData

    static let live = SwiftSessionReader(
        architectures: { try SwiftMetadataFile.slices(at: $0).map(\.architecture) },
        load: { try SwiftMetadataFile.load($0, architecture: $1) },
        types: { try SwiftMetadataReader().read($0) },
        functions: {
            let read = try SwiftFunctionMapReader().readWithMetadata($0)
            return (read.functions, read.metadata)
        },
        calls: { try SwiftSlotCallsReader().read($0, progress: $1, part: $2) },
        views: { try SwiftViewTreesReader().read($0) },
        data: { try SwiftStaticDataReader().read($0) })
}
