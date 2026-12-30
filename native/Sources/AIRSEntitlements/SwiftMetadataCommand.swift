import Foundation
import AIRSCore
import EntitlementDiffCore

/// Writes the Swift runtime metadata of one ARM64 slice as a canonical document.
/// The input is read as data and never loaded or executed.
public struct SwiftMetadataCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-metadata --input <binary or app> [--arch arm64|arm64e] [--output <new-file.json>]
    Read the Swift types, protocols and conformances that one ARM64 slice describes.
    An app means its principal executable. --arch is needed only when a file has
    both arm64 and arm64e. The input is read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-metadata JSON on stdout; --output also
    exclusively creates a new file. Existing destinations and destinations inside
    the selected app are refused.
    Exit: 0 complete; 2 something was declined (the document is still written and
    gives the reasons), or any input/output failure (nothing on stdout).
    """
    public let inputURL:URL
    public let architecture:String?
    public let outputURL:URL?
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        var values:[String:String]=[:],index=0
        while index < arguments.count {
            let key=arguments[index]
            guard ["--input","--arch","--output"].contains(key),values[key] == nil,index+1 < arguments.count,
                  !arguments[index+1].isEmpty,!arguments[index+1].hasPrefix("--"),!arguments[index+1].contains("\0") else {throw SwiftMetadataCommandError.arguments}
            values[key]=arguments[index+1];index += 2
        }
        guard let input=values["--input"],["arm64","arm64e",nil].contains(values["--arch"]) else {throw SwiftMetadataCommandError.arguments}
        func resolve(_ path:String)->URL {URL(fileURLWithPath:path.hasPrefix("/") ? path:directory.path+"/"+path).standardizedFileURL}
        inputURL=resolve(input);architecture=values["--arch"];outputURL=values["--output"].map(resolve)
    }
    public struct Result:Sendable {
        public let standardOutput:Data
        public let exitStatus:Int32
        /// One sentence for standard error when something was declined.
        public let diagnostic:String?
    }
    public func run() throws -> Result {
        try run {input,architecture in
            let document=try SwiftMetadataFile.read(input,architecture:architecture).document
            let bytes=document.canonicalData()
            return (bytes,document.isComplete ? nil:Self.diagnostic(for:bytes))
        }
    }
    /// The destination checks, the writing and the status, which `swift-functions` shares.
    /// `read` gives the document and, only when it is incomplete, the diagnostic.
    func run(_ read:(URL,String?) throws -> (document:Data,diagnostic:String?)) throws -> Result {
        try Task.checkCancellation()
        // Refuse a bad destination before the input is read.
        if let outputURL {
            guard (try? FileManager.default.attributesOfItem(atPath:outputURL.path)) == nil else {throw SwiftMetadataCommandError.outputExists}
            try ReportDestination.validate(outputURL,excluding:[inputURL])
        }
        let (bytes,diagnostic)=try read(inputURL,architecture)
        try Task.checkCancellation()
        if let outputURL {try bytes.write(to:outputURL,options:.withoutOverwriting)}
        return .init(standardOutput:bytes,exitStatus:diagnostic == nil ? 0:2,diagnostic:diagnostic)
    }
    static func count(_ value:Int,_ noun:String)->String {"\(value) \(noun)\(value == 1 ? "":"s")"}
    /// Counts from the document: declined section records, and type references without a name.
    static func diagnostic(for document:Data)->String {
        let object=(try? JSONSerialization.jsonObject(with:document)) as? [String:Any]
        func declined(_ value:Any?)->Int {
            ((value as? [String:Any])?["declined"] as? [String:Any])?.values.reduce(0) {$0+(($1 as? NSNumber)?.intValue ?? 0)} ?? 0
        }
        let records=(object?["sections"] as? [Any])?.reduce(0) {$0+declined($1)} ?? 0
        let names=declined(object?["typeReferences"])
        guard records+names > 0 else {
            return "Swift metadata is incomplete: no record or name was declined, but some parts or flags were declined or not recognized; the document gives the reasons."
        }
        return "Swift metadata is incomplete: \(count(records,"record")) and \(count(names,"name")) were declined; the document gives the reasons."
    }
}
public enum SwiftMetadataCommandError:Error,LocalizedError,Sendable {
    case arguments
    case outputExists
    public var errorDescription:String? {
        switch self {
        case .arguments: "Invalid swift-metadata arguments. Use swift-metadata --help; --input is required and --arch is arm64 or arm64e."
        case .outputExists: "The output file already exists and is never replaced."
        }
    }
}
