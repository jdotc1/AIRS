import Foundation
import AIRSCore

/// Writes the static data of one ARM64 slice as a canonical document, or as JSON lines: the records
/// that code reaches by address. The input is read as data and never loaded or executed.
public struct SwiftStaticDataCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-static-data --input <binary or app> [--arch arm64|arm64e] [--lines] [--output <new-file.json>]
    Read the records of one ARM64 slice that code and pointers reach by address: type name
    references, cells and strings, and capture descriptors. Each proven record has its end
    and its references; other reached addresses are unknown, and the rest of each data
    section is listed as unclaimed.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-static-data JSON on stdout, or with --lines one JSON
    object on each line; --output also exclusively creates a new file. Existing destinations
    and destinations inside the selected app are refused.
    Exit: 0 complete; 2 the code was not read or the capture walk stopped early (the document
    is still written and says which), or any input/output failure (nothing on stdout).
    """
    /// The arguments but `--lines`, the refused destinations and the writing are those of `swift-metadata`.
    private let shared:SwiftMetadataCommand
    private let lines:Bool
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        var rest:[String]=[],lines=false,index=0
        while index < arguments.count {
            if arguments[index] == "--lines" {
                guard !lines else {throw SwiftStaticDataCommandError.arguments}
                lines=true;index += 1
            } else {
                rest += arguments[index..<min(index+2,arguments.count)];index += 2
            }
        }
        self.lines=lines
        do {shared=try SwiftMetadataCommand(arguments:rest,directory:directory)}
        catch SwiftMetadataCommandError.arguments {throw SwiftStaticDataCommandError.arguments}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run {input,architecture in
            let document=try SwiftMetadataFile.readStaticData(input,architecture:architecture).data
            return (lines ? document.lines():document.canonicalData(),
                    document.isComplete ? nil:Self.diagnostic(for:document))
        }
    }
    static func diagnostic(for document:SwiftStaticData)->String {
        var causes:[String]=[]
        if let reason=document.code.declined {causes.append("the code was not read (\(reason))")}
        if let address=document.captures.stopped {causes.append("the capture walk stopped at 0x\(String(address,radix:16))")}
        return "Swift static data is incomplete: \(causes.joined(separator:" and "))."
    }
}
public enum SwiftStaticDataCommandError:Error,LocalizedError,Sendable {
    case arguments
    public var errorDescription:String? {
        "Invalid swift-static-data arguments. Use swift-static-data --help; --input is required and --arch is arm64 or arm64e."
    }
}
