import Foundation
import AIRSCore

/// Writes the calls through parameters of one ARM64 slice as a canonical document, or as JSON lines. The input
/// is read as data and never loaded or executed.
public struct SwiftParameterCallsCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-parameter-calls --input <binary or app> [--arch arm64|arm64e] [--lines] [--output <new-file.json>]
    Read which functions of one ARM64 slice call a pointer that they are handed in a
    register: the calls, who calls the function and what each of them passes. Whether
    that is all that can arrive is said with a state and, when it is not, a reason.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-parameter-calls JSON on stdout, or with --lines
    one JSON object on each line; --output also exclusively creates a new file.
    Existing destinations and destinations inside the selected app are refused.
    Exit: 0 the document was written; 2 any input/output failure (nothing on stdout).
    """
    /// The arguments but `--lines`, the refused destinations and the writing are those of `swift-metadata`.
    private let shared:SwiftMetadataCommand
    private let lines:Bool
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        var rest:[String]=[],lines=false,index=0
        while index < arguments.count {
            if arguments[index] == "--lines" {
                guard !lines else {throw SwiftParameterCallsCommandError.arguments}
                lines=true;index += 1
            } else {
                rest += arguments[index..<min(index+2,arguments.count)];index += 2
            }
        }
        self.lines=lines
        do {shared=try SwiftMetadataCommand(arguments:rest,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftParameterCallsCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readParameterCalls(input,architecture:architecture).calls
            return (lines ? document.lines():document.canonicalData(),nil)
        }
    }
}
public enum SwiftParameterCallsCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-parameter-calls arguments. Use swift-parameter-calls --help; --input is required and --arch is arm64 or arm64e."
    }
}
