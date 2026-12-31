import Foundation
import AIRSCore

/// Writes the dispatch tables of one ARM64 slice as a canonical document, or as JSON lines. The input is
/// read as data and never loaded or executed.
public struct SwiftDispatchSlotsCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-dispatch-slots --input <binary or app> [--arch arm64|arm64e] [--lines] [--output <new-file.json>]
    Read the tables of one ARM64 slice through which Swift code calls: class metadata,
    witness tables and value witness tables, and what stands in every word of them. A
    table or word that is not certain is unknown, with a reason.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-dispatch-slots JSON on stdout, or with --lines one
    JSON object on each line; --output also exclusively creates a new file. Existing
    destinations and destinations inside the selected app are refused.
    Exit: 0 the document was written; 2 any input/output failure (nothing on stdout).
    """
    /// The arguments but `--lines`, the refused destinations and the writing are those of `swift-metadata`.
    private let shared:SwiftMetadataCommand
    private let lines:Bool
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        var rest:[String]=[],lines=false,index=0
        while index < arguments.count {
            if arguments[index] == "--lines" {
                guard !lines else {throw SwiftDispatchSlotsCommandError.arguments}
                lines=true;index += 1
            } else {
                rest += arguments[index..<min(index+2,arguments.count)];index += 2
            }
        }
        self.lines=lines
        do {shared=try SwiftMetadataCommand(arguments:rest,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftDispatchSlotsCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readDispatchSlots(input,architecture:architecture).slots
            return (lines ? document.lines():document.canonicalData(),nil)
        }
    }
}
public enum SwiftDispatchSlotsCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-dispatch-slots arguments. Use swift-dispatch-slots --help; --input is required and --arch is arm64 or arm64e."
    }
}
