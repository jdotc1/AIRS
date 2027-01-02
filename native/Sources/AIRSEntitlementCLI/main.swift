import Foundation
import Darwin
import EntitlementDiffCLIKit
import EntitlementDiffSecurity
import AIRSEntitlements

let arguments = Array(CommandLine.arguments.dropFirst())
if arguments == ["--help"] {
    do { try FileHandle.standardOutput.write(contentsOf: Data((ComparisonCommand.usage.replacingOccurrences(of: "entitlementdiff-cli", with: "airs-entitlements") + "\n\n" + EntitlementBatchCommand.usage + "\n\n" + ReviewPolicyCommand.usage + "\n\n" + PolicyAcknowledgementCommand.usage + "\n\n" + PortableProjectCommand.usage + "\n\n" + PortableSettledProjectCommand.usage + "\n\n" + SwiftMetadataCommand.usage + "\n\n" + SwiftFunctionMapCommand.usage + "\n\n" + SwiftStaticDataCommand.usage + "\n\n" + SwiftDispatchSlotsCommand.usage + "\n\n" + SwiftWitnessEntriesCommand.usage + "\n\n" + SwiftSlotCallsCommand.usage + "\n\n" + SwiftParameterCallsCommand.usage + "\n\n" + SwiftFunctionRegistersCommand.usage + "\n\n" + SwiftViewTreesCommand.usage + "\n\n" + SwiftReferencesCommand.usage + "\n\n" + SwiftCompareCommand.usage + "\n").utf8)) }
    catch { exit(2) }
    exit(0)
}
do {
    if arguments.first == "propose-acknowledgements" {
        if Array(arguments.dropFirst()) == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf:Data((PolicyAcknowledgementCommand.usage+"\n").utf8));exit(0)
        }
        let bytes=try await PolicyAcknowledgementCommand(arguments:Array(arguments.dropFirst())).run()
        try FileHandle.standardOutput.write(contentsOf:bytes)
        exit(0)
    }
    if arguments.first == "project-outcomes" {
        if Array(arguments.dropFirst()) == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf:Data((PortableSettledProjectCommand.usage+"\n").utf8));exit(0)
        }
        let output=try await PortableSettledProjectCommand.run(arguments:Array(arguments.dropFirst()))
        try FileHandle.standardOutput.write(contentsOf:output)
        exit(0)
    }
    if arguments.first == "project" {
        if Array(arguments.dropFirst()) == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf:Data((PortableProjectCommand.usage+"\n").utf8));exit(0)
        }
        let output = try await PortableProjectCommand.run(arguments:Array(arguments.dropFirst()))
        try FileHandle.standardOutput.write(contentsOf:output)
        exit(0)
    }
    if arguments.first == "review" {
        if Array(arguments.dropFirst()) == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf:Data((ReviewPolicyCommand.usage+"\n").utf8));exit(0)
        }
        let result=try await ReviewPolicyCommand(arguments:Array(arguments.dropFirst())).run()
        try FileHandle.standardOutput.write(contentsOf:result.standardOutput)
        exit(result.exitStatus)
    }
    let swiftCommands: [String: (usage: String, run: ([String]) throws -> SwiftMetadataCommand.Result)] = [
        "swift-metadata": (SwiftMetadataCommand.usage, { try SwiftMetadataCommand(arguments:$0).run() }),
        "swift-functions": (SwiftFunctionMapCommand.usage, { try SwiftFunctionMapCommand(arguments:$0).run() }),
        "swift-static-data": (SwiftStaticDataCommand.usage, { try SwiftStaticDataCommand(arguments:$0).run() }),
        "swift-dispatch-slots": (SwiftDispatchSlotsCommand.usage, { try SwiftDispatchSlotsCommand(arguments:$0).run() }),
        "swift-witness-entries": (SwiftWitnessEntriesCommand.usage, { try SwiftWitnessEntriesCommand(arguments:$0).run() }),
        "swift-slot-calls": (SwiftSlotCallsCommand.usage, { try SwiftSlotCallsCommand(arguments:$0).run() }),
        "swift-parameter-calls": (SwiftParameterCallsCommand.usage, { try SwiftParameterCallsCommand(arguments:$0).run() }),
        "swift-function-registers": (SwiftFunctionRegistersCommand.usage, { try SwiftFunctionRegistersCommand(arguments:$0).run() }),
        "swift-view-trees": (SwiftViewTreesCommand.usage, { try SwiftViewTreesCommand(arguments:$0).run() }),
        "swift-references": (SwiftReferencesCommand.usage, { try SwiftReferencesCommand(arguments:$0).run() }),
        "swift-compare": (SwiftCompareCommand.usage, { try SwiftCompareCommand(arguments:$0).run() }),
    ]
    if let name = arguments.first, let command = swiftCommands[name] {
        let rest = Array(arguments.dropFirst())
        if rest == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf:Data((command.usage+"\n").utf8));exit(0)
        }
        let result = try command.run(rest)
        try FileHandle.standardOutput.write(contentsOf:result.standardOutput)
        if let diagnostic=result.diagnostic {
            try FileHandle.standardError.write(contentsOf:Data(("airs-entitlements: "+diagnostic+"\n").utf8))
        }
        exit(result.exitStatus)
    }
    if arguments.first == "batch" {
        if Array(arguments.dropFirst()) == ["--help"] {
            try FileHandle.standardOutput.write(contentsOf: Data((EntitlementBatchCommand.usage + "\n").utf8))
            exit(0)
        }
        let command = try EntitlementBatchCommand(arguments: Array(arguments.dropFirst()))
        let result = try await command.run(reader: SecurityEntitlementReader())
        try FileHandle.standardOutput.write(contentsOf: result.standardOutput)
        if result.exitStatus == 2 {
            try FileHandle.standardError.write(contentsOf: Data("airs-entitlements: batch incomplete; inspect summary.json for per-pair outcomes.\n".utf8))
        }
        exit(result.exitStatus)
    }
    let command = try ComparisonCommand(arguments: arguments)
    let result = try await command.run(reader: SecurityEntitlementReader())
    try FileHandle.standardOutput.write(contentsOf: result.standardOutput)
    exit(result.exitStatus)
} catch {
    // Diagnostics are separate from JSON reports and batch summaries.
    try? FileHandle.standardError.write(contentsOf: Data(("airs-entitlements: " + error.localizedDescription + "\n").utf8))
    exit(2)
}
