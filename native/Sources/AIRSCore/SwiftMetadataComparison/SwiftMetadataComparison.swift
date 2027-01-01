import Foundation

/// The document of the comparison contract: what two `airs.swift-metadata` documents say differently.
public struct SwiftMetadataComparison: Equatable, Sendable {
    public static let kind = "airs.swift-metadata-comparison"
    public static let schemaVersion = 1
    public static let model = "swift-metadata-comparison-v1"
    static let maximumItems = 2_000_000
    static let maximumStringBytes = 134_217_728

    /// In the order of §3, which is the order of the rows.
    public enum Item: String, CaseIterable, Sendable {
        case type, `protocol`, conformance, associatedType, layout

        /// The sections whose declined records make a side incomplete for this item.
        var sections: [String] {
            switch self {
            case .type: ["__swift5_types", "__swift5_types2"]
            case .protocol: ["__swift5_protos"]
            case .conformance: ["__swift5_proto"]
            case .associatedType: ["__swift5_assocty"]
            case .layout: ["__swift5_builtin"]
            }
        }
    }

    public enum Disposition: String, Sendable {
        case changed, notCompared, added, removed, unobserved, ambiguous
    }

    /// The value of a facet. "None" is the absence of a value, never an empty list.
    public enum Value: Equatable, Sendable {
        case string(String), integer(Int), bool(Bool), list([String])

        public static func == (lhs: Value, rhs: Value) -> Bool {
            switch (lhs, rhs) {
            case (.string(let a), .string(let b)): SMBytes(a) == SMBytes(b)
            case (.integer(let a), .integer(let b)): a == b
            case (.bool(let a), .bool(let b)): a == b
            case (.list(let a), .list(let b)): a.count == b.count && zip(a, b).allSatisfy { SMBytes($0) == SMBytes($1) }
            default: false
            }
        }

        var json: SMJSON {
            switch self {
            case .string(let value): .string(value)
            case .integer(let value): .integer(UInt64(max(0, value)))
            case .bool(let value): .bool(value)
            case .list(let value): .list(value) { .string($0) }
            }
        }
    }

    public struct Side: Sendable {
        /// The model of this side's document; written only when the two differ.
        public let metadataModel: String
        public let image: SwiftMetadataImageInfo
        public let sections: [SwiftMetadataSection]
        public let complete: [Item]
        public let unattachedFields: Int

        func json(_ mixed: Bool) -> SMJSON {
            var b = SMBuilder()
            if mixed { b.put("metadataModel", .string(metadataModel)) }
            b.put("image", image.json)
            b.put("sections", .list(sections) { $0.json })
            b.put("complete", .list(complete) { .string($0.rawValue) })
            b.number("unattachedFields", unattachedFields)
            return b.json
        }
    }

    public struct Total: Equatable, Sendable {
        public var before = 0, after = 0, unchanged = 0, changed = 0, notCompared = 0, added = 0, removed = 0
        public var unobservedBefore = 0, unobservedAfter = 0, ambiguousBefore = 0, ambiguousAfter = 0
        public var unkeyedBefore = 0, unkeyedAfter = 0

        var json: SMJSON {
            var b = SMBuilder()
            b.number("before", before); b.number("after", after); b.number("unchanged", unchanged)
            b.number("changed", changed); b.number("notCompared", notCompared); b.number("added", added)
            b.number("removed", removed); b.number("unobservedBefore", unobservedBefore)
            b.number("unobservedAfter", unobservedAfter); b.number("ambiguousBefore", ambiguousBefore)
            b.number("ambiguousAfter", ambiguousAfter); b.number("unkeyedBefore", unkeyedBefore)
            b.number("unkeyedAfter", unkeyedAfter)
            return b.json
        }
    }

    public struct Totals: Equatable, Sendable {
        public var type = Total(), `protocol` = Total(), conformance = Total()
        public var associatedType = Total(), layout = Total()

        public subscript(item: Item) -> Total {
            get {
                switch item {
                case .type: type
                case .protocol: `protocol`
                case .conformance: conformance
                case .associatedType: associatedType
                case .layout: layout
                }
            }
            set {
                switch item {
                case .type: type = newValue
                case .protocol: `protocol` = newValue
                case .conformance: conformance = newValue
                case .associatedType: associatedType = newValue
                case .layout: layout = newValue
                }
            }
        }

        var json: SMJSON {
            .fields(Item.allCases.map { ($0.rawValue, self[$0].json) })
        }
    }

    public struct Change: Sendable {
        public let facet: String
        public let before: Value?
        public let after: Value?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("facet", .string(facet))
            // Written whenever there is a value: `false` and an empty string are values here.
            if let before { b.put("before", before.json) }
            if let after { b.put("after", after.json) }
            return b.json
        }
    }

    public struct Gap: Sendable {
        public let facet: String
        public let before: String?
        public let after: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("facet", .string(facet)); b.text("before", before); b.text("after", after)
            return b.json
        }
    }

    public struct Field: Sendable {
        public let name: String
        public let disposition: Disposition
        public let before: String?
        public let after: String?
        public let gapBefore: String?
        public let gapAfter: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("name", .string(name)); b.put("disposition", .string(disposition.rawValue))
            b.text("before", before); b.text("after", after)
            b.text("gapBefore", gapBefore); b.text("gapAfter", gapAfter)
            return b.json
        }
    }

    public struct Row: Sendable {
        public let item: Item
        public let key: [String]
        public let disposition: Disposition
        public let before: Int
        public let after: Int
        public var changes: [Change] = []
        public var gaps: [Gap] = []
        public var fields: [Field] = []

        var json: SMJSON {
            var b = SMBuilder()
            b.put("item", .string(item.rawValue)); b.put("key", .list(key) { .string($0) })
            b.put("disposition", .string(disposition.rawValue))
            b.number("before", before); b.number("after", after)
            b.list("changes", changes) { $0.json }; b.list("gaps", gaps) { $0.json }
            b.list("fields", fields) { $0.json }
            return b.json
        }
    }

    public let before: Side
    public let after: Side
    public let totals: Totals
    public let rows: [Row]

    /// Steps 1 to 4 of §2 for both inputs, then the comparison. Throws `SwiftMetadataRefusal`.
    public init(before: Data, after: Data) throws {
        let first = try Self.document(before)
        try self.init(before: first, after: try Self.document(after))
    }

    /// Two documents already in hand: they passed `decode` or came from the reader.
    public init(before: SwiftMetadataDocument, after: SwiftMetadataDocument) throws {
        var comparer = SwiftMetadataComparer(before: before, after: after)
        try comparer.run()
        self.before = comparer.side(isBefore: true)
        self.after = comparer.side(isBefore: false)
        totals = comparer.totals
        rows = comparer.rows
    }

    /// Steps 1 to 4 of §2 for one input. Throws `SwiftMetadataRefusal`.
    public static func document(_ data: Data) throws -> SwiftMetadataDocument {
        do {
            return try SwiftMetadataDocument.decode(data)
        } catch let refusal as SwiftMetadataRefusal where refusal.code == "invalidDocument" {
            // `decode` accepts only the four model keys of this reader, so only a failure needs a second look.
            throw try isOtherModel(data) ? SwiftMetadataRefusal(code: "modelMismatch") : refusal
        }
    }

    /// Step 3: a value in the right form whose model keys are not the four expected. Throws for a wrong form.
    private static func isOtherModel(_ data: Data) throws -> Bool {
        var parser = SMJSON.Parser(Array(data))
        let value = try parser.value()
        if let o = try? SMObject(value), o.holds("kind", SwiftMetadataDocument.kind),
           case .integer(UInt64(SwiftMetadataDocument.schemaVersion))? = o["schemaVersion"],
           SwiftMetadataDocument.readableModels.contains(where: { o.holds("model", $0) }),
           o.holds("pointerModel", SwiftMetadataDocument.pointerModel) { return false }
        var written: [UInt8] = []
        value.write(into: &written)
        written.append(10)
        return written.elementsEqual(data)
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        let mixed = before.metadataModel != after.metadataModel
        SMJSON.object([
            "kind": .string(Self.kind), "schemaVersion": .integer(UInt64(Self.schemaVersion)),
            "model": .string(Self.model),
            "metadataModel": .string(mixed ? SwiftMetadataDocument.model : before.metadataModel),
            "pointerModel": .string(SwiftMetadataDocument.pointerModel),
            "before": before.json(mixed), "after": after.json(mixed), "totals": totals.json,
            "rows": .list(rows) { $0.json }
        ]).write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// By bytes, as every string of the contract.
    public static func == (lhs: SwiftMetadataComparison, rhs: SwiftMetadataComparison) -> Bool {
        lhs.canonicalData() == rhs.canonicalData()
    }

    /// Some row is `changed`, `added` or `removed`.
    public var hasDifferences: Bool {
        rows.contains { $0.disposition == .changed || $0.disposition == .added || $0.disposition == .removed }
    }

    /// Both sides complete for all five items, no row without an answer and no gap in any row.
    public var isComplete: Bool {
        before.complete.count == Item.allCases.count && after.complete.count == Item.allCases.count
            && rows.allSatisfy { row in
                row.disposition != .notCompared && row.disposition != .unobserved && row.disposition != .ambiguous
                    && row.gaps.isEmpty && row.fields.allSatisfy { $0.gapBefore == nil && $0.gapAfter == nil }
            }
    }
}
