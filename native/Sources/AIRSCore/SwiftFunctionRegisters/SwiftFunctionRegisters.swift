import Foundation

/// The two independent answers at each listed function entry (§7).
public struct SwiftFunctionRegisters: Equatable, Sendable {
    public static let kind = "airs.swift-function-registers"
    public static let schemaVersion = 1
    public static let model = "swift-function-registers-v1"

    public struct Answer: Equatable, Sendable {
        public let registers: [String]
        public let reason: String?
        public var state: String { reason == nil ? "complete" : "unknown" }

        var json: SMJSON {
            var b = SMBuilder()
            b.put("state", .string(state))
            b.put("registers", .list(registers) { .string($0) })
            b.text("reason", reason)
            return b.json
        }
    }

    public struct Function: Equatable, Sendable {
        public let address: UInt64
        public let preservation: Answer
        public let inputs: Answer

        fileprivate var fields: [(key: String, value: SMJSON)] {
            [("address", .string("0x" + String(address, radix: 16))),
             ("preservation", preservation.json), ("inputs", inputs.json)]
        }
    }

    public struct Counts: Equatable, Sendable {
        public let functions: Int
        public let preservationComplete: Int
        public let inputsComplete: Int

        var json: SMJSON {
            var b = SMBuilder()
            b.number("functions", functions)
            b.number("preservationComplete", preservationComplete)
            b.number("inputsComplete", inputsComplete)
            return b.json
        }
    }

    public let image: SwiftMetadataImageInfo
    public let declined: String?
    public let functions: [Function]
    public let counts: Counts

    init(image: SwiftMetadataImageInfo, declined: String?, functions: [Function]) throws {
        self.image = image
        self.declined = declined
        self.functions = functions
        counts = Counts(functions: functions.count,
                        preservationComplete: functions.count { $0.preservation.reason == nil },
                        inputsComplete: functions.count { $0.inputs.reason == nil })
        var items = 0, strings = 0
        json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
    }

    private var header: [(key: String, value: SMJSON)] {
        var fields: [(key: String, value: SMJSON)] = [
            ("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
            ("model", .string(Self.model)), ("image", image.json), ("counts", counts.json),
        ]
        if let declined { fields.append(("declined", .string(declined))) }
        return fields
    }

    private var json: SMJSON {
        .fields(header + [("functions", .list(functions) { .fields($0.fields) })])
    }

    public func canonicalData() -> Data {
        var bytes: [UInt8] = []
        json.write(into: &bytes)
        bytes.append(10)
        return Data(bytes)
    }

    public func lines() -> Data {
        var bytes: [UInt8] = []
        SMJSON.fields(header + [("row", .string("image"))]).write(into: &bytes)
        bytes.append(10)
        for function in functions {
            var fields = function.fields
            fields.append(("row", .string("function")))
            if let uuid = image.uuid { fields.append(("image", .string(uuid))) }
            SMJSON.fields(fields).write(into: &bytes)
            bytes.append(10)
        }
        return Data(bytes)
    }
}
