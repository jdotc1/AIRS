import Foundation

/// The keys of a `likely` of a slot call, typed, for a reader of the document in memory.
public struct SwiftLikelyRow: Equatable, Sendable {
    public var state: String?
    public var reason: String?
    public var refusal: SwiftSlotCalls.Refusal?
    public var table: String?
    public var offset: Int64?
    public var targets: [String] = []
    public var symbols: [String] = []
    public var symbol: String?
    public var closed: Bool?
    public var openReason: String?
    public var tailCall = false
    /// The branches that `brIsTailCall` takes as jumps that leave.
    public var at: [String] = []
}

extension SwiftLikely {
    public var row: SwiftLikelyRow {
        var row = SwiftLikelyRow()
        guard case .fields(let fields) = json else { return row }
        for field in fields {
            switch (field.key, field.value) {
            case ("state", .string(let value)): row.state = value
            case ("reason", .string(let value)): row.reason = value
            case ("table", .string(let value)): row.table = value
            case ("symbol", .string(let value)): row.symbol = value
            case ("openReason", .string(let value)): row.openReason = value
            case ("offset", .integer(let value)): row.offset = Int64(clamping: value)
            case ("offset", .negative(let value)): row.offset = -Int64(clamping: value)
            case ("closed", .bool(let value)): row.closed = value
            case ("tailCall", .bool(let value)): row.tailCall = value
            case ("targets", .list(let count, let element)): row.targets = Self.texts(count, element)
            case ("symbols", .list(let count, let element)): row.symbols = Self.texts(count, element)
            case ("at", .list(let count, let element)): row.at = Self.texts(count, element)
            case ("refusal", .fields(let found)):
                var refusal = SwiftSlotCalls.Refusal(by: "")
                for item in found {
                    switch (item.key, item.value) {
                    case ("by", .string(let value)): refusal.by = value
                    case ("condition", .integer(let value)): refusal.condition = value
                    case ("at", .string(let value)): refusal.at = UInt64(value.dropFirst(2), radix: 16)
                    default: break
                    }
                }
                row.refusal = refusal
            default: break
            }
        }
        return row
    }

    private static func texts(_ count: Int, _ element: @Sendable (Int) -> SMJSON) -> [String] {
        (0..<count).compactMap { if case .string(let value) = element($0) { value } else { nil } }
    }
}
