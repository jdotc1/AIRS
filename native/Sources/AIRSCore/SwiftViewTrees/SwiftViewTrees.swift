import Foundation

/// The document `airs.swift-view-trees`: which types stand where in the static type of each `body`
/// (SWIFT_VIEW_TREES_CONTRACT.md). It says nothing about what is on the screen.
public struct SwiftViewTrees: Sendable {
    public static let kind = "airs.swift-view-trees"
    public static let schemaVersion = 1
    public static let model = AnalysisModels.swiftViewTrees

    public struct Row: Sendable {
        public var kind: String
        public var parent: Int?
        public var role: String?
        public var order: Int?
        public var type: String?
        public var descriptor: UInt64?
        public var substitutions: [String] = []
        public var address: UInt64?
        public var evidence: [String] = []
        public var reason: String?
        public var mayBeEmpty = false
        // The keys of the rows from code (§8).
        public var function: UInt64?
        public var forwarder: UInt64?
        public var branchesTo: UInt64?
        public var box: UInt64?
        /// `"none"`, `"unknown"`, or the types of a box.
        public var captures: Captures?
        /// The string of a `literal` row.
        public var value: String?
        /// What the action of a row without a function is read from, or why that is not known (§8.9).
        var source: SwiftViewTreeSources.Source?
        var sourceUnknown: String?
        /// §8.10: `slot`, `result` or `slotUnknown`, with its value.
        var flow: (key: String, value: SMJSON)?
        /// Which step of the proof of a `slot` or `result` failed first; no document states it.
        var flowDetail: String?
    }

    public enum Captures: Sendable {
        /// One capture of a box, with what the code stores into it (§8.4).
        public struct Capture: Sendable {
            public var type: String
            var value: SMJSON
        }

        case none, unknown
        case types([Capture])

        var json: SMJSON {
            switch self {
            case .none: return .string("none")
            case .unknown: return .string("unknown")
            case .types(let captures):
                return .array(captures.map { .object(["type": .string($0.type), "value": $0.value]) })
            }
        }
    }

    /// A body that is declined as a whole (§7).
    public struct Declined: Sendable {
        /// nil when what is declined is no body: the entry point edges, or the rows from code.
        public var record: UInt64?
        public var descriptor: UInt64?
        public var reason: String
    }

    public var image: SwiftMetadataImageInfo
    /// A row's `id` is its position.
    public var rows: [Row] = []
    public var declined: [Declined] = []

    public func canonicalData() -> Data {
        var counts: [String: Int] = [:]
        for row in rows {
            counts[row.kind == "unknown" ? "unknown:" + (row.role ?? "") : row.kind, default: 0] += 1
        }
        var rowValues: [SMJSON] = []
        for (id, row) in rows.enumerated() {
            var b = SMBuilder()
            b.number("id", id); b.text("kind", row.kind); b.number("parent", row.parent); b.text("role", row.role)
            b.number("order", row.order); b.text("type", row.type); b.address("descriptor", row.descriptor)
            b.strings("substitutions", row.substitutions); b.address("address", row.address)
            b.strings("evidence", row.evidence); b.text("reason", row.reason); if let value = row.value { b.put("value", .string(value)) }; b.flag("mayBeEmpty", row.mayBeEmpty)
            b.address("function", row.function); b.address("forwarder", row.forwarder)
            b.address("branchesTo", row.branchesTo); b.address("box", row.box)
            if let captures = row.captures { b.put("captures", captures.json) }
            if let source = row.source {
                var s = SMBuilder()
                s.text("type", source.type); s.address("descriptor", source.descriptor); s.text("field", source.field)
                s.put("optional", .bool(source.optional))
                b.put("source", s.json)
            }
            b.text("sourceUnknown", row.sourceUnknown)
            if let flow = row.flow { b.put(flow.key, flow.value) }
            rowValues.append(b.json)
        }
        var declinedValues: [SMJSON] = []
        for entry in declined {
            var b = SMBuilder()
            b.address("record", entry.record); b.address("descriptor", entry.descriptor); b.text("reason", entry.reason)
            declinedValues.append(b.json)
        }
        var described = SMBuilder()
        described.put("architecture", .string(image.architecture)); described.put("fileType", .string(image.fileType))
        described.number("bytes", image.bytes); described.put("sha256", .string(image.sha256))
        var tally = SMBuilder()
        for (name, value) in counts { tally.number(name, value) }
        var b = SMBuilder()
        b.put("kind", .string(Self.kind)); b.number("schemaVersion", Self.schemaVersion)
        b.put("model", .string(Self.model)); b.put("metadataModel", .string(SwiftMetadataDocument.model))
        b.put("image", described.json); b.put("rows", .array(rowValues)); b.put("declined", .array(declinedValues))
        b.put("counts", tally.json)
        var output: [UInt8] = []
        b.json.write(into: &output)
        output.append(10)
        return Data(output)
    }
}
