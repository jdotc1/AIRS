import Foundation

/// Preservation, incoming uses and last writes at each listed function entry (§7).
public struct SwiftFunctionRegisters: Equatable, Sendable {
    public static let kind = "airs.swift-function-registers"
    public static let schemaVersion = 1
    public static let model = "swift-function-registers-v2"

    public struct Answer: Equatable, Sendable {
        public let registers: [String]
        public let reason: String?
        let conditional: Bool
        public var state: String { reason != nil ? "unknown" : conditional ? "byConvention" : "complete" }

        var json: SMJSON {
            var b = SMBuilder()
            b.put("state", .string(state))
            b.put("registers", .list(registers) { .string($0) })
            b.text("reason", reason)
            return b.json
        }
    }

    public struct ResultWrite: Equatable, Sendable {
        public let state: String
        public let written: Bool?
        public let width: String?
        public let reason: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("state", .string(state))
            if let written { b.put("written", .bool(written)) }
            b.text("width", width)
            b.text("reason", reason)
            return b.json
        }
    }

    public struct Results: Equatable, Sendable {
        public let x0, x1, d0: ResultWrite

        var known: Bool { x0.written != nil && x1.written != nil && d0.written != nil }
        var json: SMJSON { .fields([("x0", x0.json), ("x1", x1.json), ("d0", d0.json)]) }
    }

    public struct Function: Equatable, Sendable {
        public let address: UInt64
        public let usesConvention: Bool
        public let preservation: Answer
        public let inputs: Answer
        public let results: Results

        fileprivate var fields: [(key: String, value: SMJSON)] {
            var values: [(key: String, value: SMJSON)] = [
                ("address", .string("0x" + String(address, radix: 16))),
                ("preservation", preservation.json), ("inputs", inputs.json), ("results", results.json),
            ]
            if usesConvention { values.append(("usesConvention", .bool(true))) }
            return values
        }
    }

    public struct Counts: Equatable, Sendable {
        public let functions: Int
        public let preservationComplete: Int
        public let preservationByConvention: Int
        public let inputsComplete: Int
        public let resultsComplete: Int
        public let resultsByConvention: Int

        var json: SMJSON {
            var b = SMBuilder()
            b.number("functions", functions)
            b.number("preservationComplete", preservationComplete)
            b.number("preservationByConvention", preservationByConvention)
            b.number("inputsComplete", inputsComplete)
            b.number("resultsComplete", resultsComplete)
            b.number("resultsByConvention", resultsByConvention)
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
                        preservationComplete: functions.count { $0.preservation.state == "complete" },
                        preservationByConvention: functions.count { $0.preservation.state == "byConvention" },
                        inputsComplete: functions.count { $0.inputs.reason == nil },
                        resultsComplete: functions.count { $0.results.known && !$0.usesConvention },
                        resultsByConvention: functions.count { $0.results.known && $0.usesConvention })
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
