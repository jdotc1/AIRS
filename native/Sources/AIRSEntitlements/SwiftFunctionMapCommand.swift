import Foundation
import AIRSCore

/// Writes the function map of one ARM64 slice as a canonical document: which function
/// each Swift table holds. The input is read as data and never loaded or executed.
public struct SwiftFunctionMapCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-functions --input <binary or app> [--arch arm64|arm64e] [--output <new-file.json>]
    Read which functions the Swift tables of one ARM64 slice hold: type accessors and
    completion functions, class methods and overrides, protocol defaults, witnesses and
    the parts of async functions.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-function-map JSON on stdout; --output also
    exclusively creates a new file. Existing destinations and destinations inside
    the selected app are refused.
    Exit: 0 complete; 2 something was declined (the document is still written and
    gives the reasons), or any input/output failure (nothing on stdout).
    """
    /// The two commands take the same arguments, refuse the same destinations and write alike.
    private let shared:SwiftMetadataCommand
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        do {shared=try SwiftMetadataCommand(arguments:arguments,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftFunctionMapCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readWithFunctionMap(input,architecture:architecture).functions
            return (document.canonicalData(),document.isComplete ? nil:Self.diagnostic(for:document))
        }
    }
    /// Counts from an incomplete document: declined section records, functions and parts.
    static func diagnostic(for document:SwiftFunctionMap)->String {
        let records=document.sections.reduce(0) {$0+$1.declined.values.reduce(0,+)}
        let functions=document.entries.declined,parts=document.declinedParts.values.reduce(0,+)
        // The one other declined value in a function map is the class reference of an override.
        guard records+functions+parts > 0 else {
            return "Swift function map is incomplete: no record, function or part was declined, but the class of at least one override was; the document gives the reasons."
        }
        let count=SwiftMetadataCommand.count
        return "Swift function map is incomplete: \(count(records,"record")), \(count(functions,"function")) and \(count(parts,"part")) were declined; the document gives the reasons."
    }
}
public enum SwiftFunctionMapCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-functions arguments. Use swift-functions --help; --input is required and --arch is arm64 or arm64e."
    }
}
