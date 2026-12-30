import Foundation
import AIRSCore

/// Compares what two builds record about their Swift types. An input is a Mach-O file, an app or a
/// saved metadata document; each is read as data and never loaded or executed.
public struct SwiftCompareCommand:Sendable {
    public static let usage="""
    Usage: airs-entitlements swift-compare --before <input> --after <input> [--arch arm64|arm64e] [--output <new-file.json>]
    Compare the Swift types, protocols, conformances, associated types and layouts of
    imported types that two builds record. An input is a binary, an app or a document
    saved by swift-metadata.
    An app means its principal executable. --arch is needed only when a binary has
    both arm64 and arm64e. The inputs are read as data; nothing is loaded or executed.
    Output is the canonical airs.swift-metadata-comparison JSON on stdout; --output
    also exclusively creates a new file. Existing destinations and destinations
    inside a selected app are refused.
    Exit: 0 everything was compared and nothing differs; 1 everything was compared
    and something differs; 2 something could not be compared or a list of one side is
    not complete (the document is still written and says which), or the command failed
    (nothing on stdout).
    """
    public let beforeURL:URL
    public let afterURL:URL
    public let architecture:String?
    public let outputURL:URL?
    public init(arguments:[String],directory:URL=URL(fileURLWithPath:FileManager.default.currentDirectoryPath)) throws {
        guard let values=SwiftMetadataCommand.values(of:arguments,keys:["--before","--after","--arch","--output"]),
              let before=values["--before"],let after=values["--after"] else {throw SwiftCompareCommandError.arguments}
        beforeURL=SwiftMetadataCommand.resolve(before,in:directory);afterURL=SwiftMetadataCommand.resolve(after,in:directory)
        architecture=values["--arch"];outputURL=values["--output"].map {SwiftMetadataCommand.resolve($0,in:directory)}
    }
    public func run() throws -> SwiftMetadataCommand.Result {
        try SwiftMetadataCommand.write(to:outputURL,excluding:[beforeURL,afterURL]) {
            let before=try document(beforeURL,side:"before")
            let comparison=try SwiftMetadataComparison(before:before,after:document(afterURL,side:"after"))
            let complete=comparison.isComplete
            return .init(standardOutput:comparison.canonicalData(),exitStatus:!complete ? 2:comparison.hasDifferences ? 1:0,
                         diagnostic:complete ? nil:Self.diagnostic(for:comparison))
        }
    }
    private func document(_ url:URL,side:String) throws -> SwiftMetadataDocument {
        do {
            // A document starts with a brace, and no Mach-O file does.
            guard Self.isDocument(url) else {return try SwiftMetadataFile.read(url,architecture:architecture).document}
            do {
                let limit=SwiftMetadataDocument.maximumBytes
                return try SwiftMetadataComparison.document(ReportFiles.readBounded(url.resolvingSymlinksInPath(),limit:limit))
            } catch ReportError.tooLarge {throw SwiftMetadataRefusal(code:"documentLimit")}
        }
        catch let error as CancellationError {throw error}
        catch {throw SwiftCompareCommandError.input(side,error.localizedDescription)}
    }
    /// False for whatever cannot be read here: the binary reader then gives the reason.
    private static func isDocument(_ url:URL)->Bool {
        let file=url.resolvingSymlinksInPath()
        guard (try? file.resourceValues(forKeys:[.isRegularFileKey]))?.isRegularFile == true,
              let handle=try? FileHandle(forReadingFrom:file) else {return false}
        defer {try? handle.close()}
        return (try? handle.read(upToCount:1)) == Data("{".utf8)
    }
    /// The differences that were found, and how many entries were not compared in full.
    static func diagnostic(for comparison:SwiftMetadataComparison)->String {
        let rows=comparison.rows
        let differences=rows.count {[.changed,.added,.removed].contains($0.disposition)}
        let open=rows.count {row in
            [.notCompared,.unobserved,.ambiguous].contains(row.disposition) || !row.gaps.isEmpty
                || row.fields.contains {$0.gapBefore != nil || $0.gapAfter != nil}
        }
        let count=SwiftMetadataCommand.count
        let found="Swift comparison is incomplete: \(count(differences,"difference")) found"
        guard open > 0 else {return found+", but some lists are not complete; the document says which."}
        return found+", and \(open) \(open == 1 ? "entry":"entries") could not be compared in full; the document gives the reasons."
    }
}
public enum SwiftCompareCommandError:Error,LocalizedError,Equatable,Sendable {
    case arguments
    case input(String,String)
    public var errorDescription:String? {
        switch self {
        case .arguments: "Invalid swift-compare arguments. Use swift-compare --help; --before and --after are required and --arch is arm64 or arm64e."
        case .input(let side,let reason): "The \(side) input was refused. \(reason)"
        }
    }
}
