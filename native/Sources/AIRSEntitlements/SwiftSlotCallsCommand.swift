import Foundation
import AIRSCore

/// Writes the slot calls of one ARM64 slice as a canonical document, or as JSON lines. The input is read as
/// data and never loaded or executed.
public struct SwiftSlotCallsCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-slot-calls --input <binary or app> [--arch arm64|arm64e] [--lines] [--output <new-file.json>]
    Read which instructions of one ARM64 slice call through the dispatch tables of Swift
    code: the kind of table, the offset and the functions that can be reached. What is
    not certain is unknown or open, with a reason.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-slot-calls JSON on stdout, or with --lines one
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
                guard !lines else {throw SwiftSlotCallsCommandError.arguments}
                lines=true;index += 1
            } else {
                rest += arguments[index..<min(index+2,arguments.count)];index += 2
            }
        }
        self.lines=lines
        do {shared=try SwiftMetadataCommand(arguments:rest,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftSlotCallsCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readSlotCalls(input,architecture:architecture).calls
            return (lines ? document.lines():document.canonicalData(),nil)
        }
    }
}
public enum SwiftSlotCallsCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-slot-calls arguments. Use swift-slot-calls --help; --input is required and --arch is arm64 or arm64e."
    }
}
