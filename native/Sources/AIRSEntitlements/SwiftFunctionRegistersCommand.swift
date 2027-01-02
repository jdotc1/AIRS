import AIRSCore
import Foundation

/// Reads one ARM64 slice and writes the register evidence in canonical or JSON lines form.
public struct SwiftFunctionRegistersCommand: Sendable {
    public static let usage = """
    Usage: airs-entitlements swift-function-registers --input <binary or app> [--arch arm64|arm64e] [--lines] [--output <new-file.json>]
    Report preserved registers, entry values used and last writes to x0, x1 and d0.
    byConvention marks dependence on an imported function's platform convention.
    An unknown answer gives its reason. The model reports arm64e functions as unknown.
    An app selects its principal executable. Use --arch when both slices are present.
    Read the input as data without loading or running it. Write canonical JSON on stdout,
    or use --lines for one image header and one object per function. --output also
    creates a new file. An existing file or a destination inside the input app is refused.
    Exit 0 writes a document. Exit 2 reports an argument or I/O error or a refused image.
    """

    private let shared: SwiftMetadataCommand
    private let lines: Bool

    public init(arguments: [String], directory: URL = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)) throws {
        var rest = arguments
        lines = rest.contains("--lines")
        if let index = rest.firstIndex(of: "--lines") {
            guard index.isMultiple(of: 2) else { throw SwiftFunctionRegistersCommandError.arguments }
            rest.remove(at: index)
        }
        do { shared = try SwiftMetadataCommand(arguments: rest, directory: directory) }
        catch SwiftMetadataCommandError.arguments { throw SwiftFunctionRegistersCommandError.arguments }
    }

    public func run() throws -> SwiftMetadataCommand.Result {
        try shared.run { input, architecture in
            let document = try SwiftMetadataFile.readFunctionRegisters(input, architecture: architecture).registers
            return (lines ? document.lines() : document.canonicalData(), nil)
        }
    }
}

public enum SwiftFunctionRegistersCommandError: Error, LocalizedError, Sendable {
    case arguments
    public var errorDescription: String? {
        "Invalid swift-function-registers arguments. Use swift-function-registers --help for usage."
    }
}
