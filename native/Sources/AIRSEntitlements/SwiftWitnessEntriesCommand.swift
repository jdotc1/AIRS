import AIRSCore
import Foundation

public struct SwiftWitnessEntriesCommand: Sendable {
    public static let usage = """
    Usage: airs-entitlements swift-witness-entries --input <binary or app> [--arch arm64|arm64e] [--declarations <file.json>] [--lines] [--output <new-file.json>]
    Read stored Swift protocol witnesses and the incoming registers of supported declarations.
    Use --declarations to supply assumptions bound to the selected slice. Unknown entries give
    their reason. An app selects its principal executable. Use --arch to select a slice.
    The input is read as data. Write canonical JSON on stdout, or use --lines for an image
    header followed by the conformances and entries. --output also creates a new file.
    Exit 0 writes a document. Exit 2 reports an argument, input or output error.
    """

    private let input: URL
    private let architecture: String?
    private let declarations: URL?
    private let output: URL?
    private let lines: Bool

    public init(arguments: [String], directory: URL = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)) throws {
        var rest = arguments
        lines = rest.contains("--lines")
        if let index = rest.firstIndex(of: "--lines") {
            guard index.isMultiple(of: 2) else { throw SwiftWitnessEntriesCommandError.arguments }
            rest.remove(at: index)
        }
        let keys: Set<String> = ["--input", "--arch", "--declarations", "--output"]
        guard let options = SwiftMetadataCommand.values(of: rest, keys: keys), let file = options["--input"]
        else { throw SwiftWitnessEntriesCommandError.arguments }
        input = SwiftMetadataCommand.resolve(file, in: directory)
        architecture = options["--arch"]
        declarations = options["--declarations"].map { SwiftMetadataCommand.resolve($0, in: directory) }
        output = options["--output"].map { SwiftMetadataCommand.resolve($0, in: directory) }
    }

    public func run() throws -> SwiftMetadataCommand.Result {
        try SwiftMetadataCommand.write(to: output, excluding: [input, declarations].compactMap { $0 }) {
            let doc = try SwiftMetadataFile.readWitnessEntries(input, architecture: architecture,
                                                                declarations: declarations).witnesses
            return .init(standardOutput: lines ? doc.lines() : doc.canonicalData(), exitStatus: 0, diagnostic: nil)
        }
    }
}

public enum SwiftWitnessEntriesCommandError: Error, LocalizedError, Sendable {
    case arguments
    public var errorDescription: String? {
        "Invalid swift-witness-entries arguments. Use swift-witness-entries --help for usage."
    }
}
