import Foundation
import AIRSCore

/// Writes the references of the Swift records of one ARM64 slice as a canonical document. The input is
/// read as data and never loaded or executed.
public struct SwiftReferencesCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-references --input <binary or app> [--arch arm64|arm64e] [--output <new-file.json>]
    Read the Swift records of one ARM64 slice and say, for each, which bytes are references
    and to what, which are values or zero at run time, and which are not read. A record that
    is not complete says why. This command takes no file of given roots.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-references JSON on stdout; --output also
    exclusively creates a new file. Existing destinations and destinations inside
    the selected app are refused.
    Exit: 0 the document was written; 2 the image was refused, or any input/output
    failure (nothing on stdout).
    """
    /// The arguments, the refused destinations and the writing are those of `swift-metadata`.
    private let shared:SwiftMetadataCommand
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        do {shared=try SwiftMetadataCommand(arguments:arguments,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftReferencesCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let image=try SwiftMetadataFile.load(input,architecture:architecture)
            return (try SwiftReferencesReader().read(image.bytes).canonicalData(),nil)
        }
    }
}
public enum SwiftReferencesCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-references arguments. Use swift-references --help; --input is required and --arch is arm64 or arm64e."
    }
}
