import Foundation

/// Typed read access to what a row of the view tree states (SWIFT_VIEW_TREES_CONTRACT.md §8). The rows
/// themselves and their bytes are the reader's.
extension SwiftViewTrees {
    /// What the action of a row without a function is read from (§8.9). It states no function.
    public struct ActionSource: Equatable, Sendable {
        public let type: String
        public let descriptor: UInt64
        public let field: String
        public let optional: Bool
    }

    /// Where the value of an initializer's result goes (§8.10).
    public enum Flow: Equatable, Sendable {
        /// Element `element`, from 0, of a tuple made in `function` starts with the value.
        case slot(element: Int, tupleType: String?, elementType: String?, function: UInt64?, modifiers: [String], conditional: Bool)
        /// The function returns the value.
        case result(function: UInt64?, modifiers: [String])
        case unknown(reason: String)
    }

    /// The number of rows of each kind; `unknown` rows by role, as `unknown:<role>` (§1).
    public var counts: [String: Int] {
        var counts: [String: Int] = [:]
        for row in rows {
            counts[row.kind == "unknown" ? "unknown:" + (row.role ?? "") : row.kind, default: 0] += 1
        }
        return counts
    }
}

extension SwiftViewTrees.Row {
    public var actionSource: SwiftViewTrees.ActionSource? {
        source.map { .init(type: $0.type, descriptor: $0.descriptor, field: $0.field, optional: $0.optional) }
    }

    /// Why what the action is read from is not known.
    public var unknownSourceReason: String? { sourceUnknown }

    public var slotFlow: SwiftViewTrees.Flow? {
        guard let flow else { return nil }
        if flow.key == "slotUnknown" {
            if case .string(let reason) = flow.value { return .unknown(reason: reason) }
            return nil
        }
        guard case .object(let object) = flow.value else { return nil }
        let function = SwiftViewTrees.number(object["function"])
        var modifiers: [String] = []
        if case .array(let path) = object["path"] { modifiers = path.compactMap(SwiftViewTrees.string) }
        if flow.key == "result" { return .result(function: function, modifiers: modifiers) }
        guard case .integer(let element) = object["element"] else { return nil }
        var tuple: [String: SMJSON] = [:]
        if case .object(let value) = object["tuple"] { tuple = value }
        var conditional = false
        if case .bool(let value) = object["conditional"] { conditional = value }
        return .slot(element: Int(element), tupleType: SwiftViewTrees.string(tuple["type"]),
                     elementType: SwiftViewTrees.string(object["elementType"]), function: function,
                     modifiers: modifiers, conditional: conditional)
    }
}

extension SwiftViewTrees.Captures.Capture {
    /// What the code stores into the capture (§8.4.4): `constant`, `string`, `argument`, `address`, `box`,
    /// `result` or `unknown`, with what the row states beside it.
    public struct Stored: Equatable, Sendable {
        public let kind: String
        /// The text of a `string`.
        public let text: String?
        /// The bytes of a `constant`, in hexadecimal.
        public let bytes: String?
        /// The address of an `address`, of the allocating call of a `box`, or of the call of a `result`.
        public let address: UInt64?
        public let isFunction: Bool
        public let symbol: String?
        public let reason: String?
    }

    public var stored: Stored {
        var object: [String: SMJSON] = [:]
        if case .object(let found) = value { object = found }
        var isFunction = false
        if case .bool(let found) = object["function"] { isFunction = found }
        return Stored(
            kind: SwiftViewTrees.string(object["kind"]) ?? "unknown", text: SwiftViewTrees.string(object["text"]),
            bytes: SwiftViewTrees.string(object["bytes"]),
            address: SwiftViewTrees.number(object["address"]) ?? SwiftViewTrees.number(object["allocation"])
                ?? SwiftViewTrees.number(object["call"]),
            isFunction: isFunction, symbol: SwiftViewTrees.string(object["symbol"]),
            reason: SwiftViewTrees.string(object["reason"]))
    }
}

extension SwiftViewTrees {
    fileprivate static func string(_ value: SMJSON?) -> String? {
        if case .string(let text) = value { text } else { nil }
    }

    /// An address as the document writes it, `0x` and hexadecimal.
    fileprivate static func number(_ value: SMJSON?) -> UInt64? {
        guard let text = string(value), text.hasPrefix("0x") else { return nil }
        return UInt64(text.dropFirst(2), radix: 16)
    }
}
