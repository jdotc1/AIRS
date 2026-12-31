import Foundation
import AIRSCore

/// Writes the view tree of one ARM64 slice as a canonical document. The input is read as data and never
/// loaded or executed.
public struct SwiftViewTreesCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-view-trees --input <binary or app> [--arch arm64|arm64e] [--output <new-file.json>]
    Read which types stand where in the static type of each SwiftUI body of one ARM64
    slice. It does not say what is on the screen; what the types do not say is unknown.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-view-trees JSON on stdout; --output also
    exclusively creates a new file. Existing destinations and destinations inside
    the selected app are refused.
    Exit: 0 complete; 2 a body was declined (the document is still written and gives
    the reason), or any input/output failure (nothing on stdout).
    """
    /// The arguments, the refused destinations and the writing are those of `swift-metadata`.
    private let shared:SwiftMetadataCommand
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        do {shared=try SwiftMetadataCommand(arguments:arguments,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftViewTreesCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readViewTrees(input,architecture:architecture).trees
            return (document.canonicalData(),document.declined.isEmpty ? nil:
                "Swift view trees are incomplete: at least one body was declined; the document gives the reasons.")
        }
    }
}
public enum SwiftViewTreesCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-view-trees arguments. Use swift-view-trees --help; --input is required and --arch is arm64 or arm64e."
    }
}
