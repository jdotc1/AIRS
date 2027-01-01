import Foundation

/// The document `airs.swift-parameter-calls`: for each function and each register in which it was handed a
/// pointer, where it calls it, who calls the function, what each of them passes and whether that is all.
public struct SwiftParameterCalls: Equatable, Sendable {
    public static let kind = "airs.swift-parameter-calls"
    public static let schemaVersion = 1
    public static let model = "swift-parameter-calls-v1"

    /// §8, `summary`: what arrives, without the contexts.
    public struct Summary: Equatable, Sendable {
        public var functions: [UInt64] = []
        public var symbols: [String] = []
        public var null = false

        var json: SMJSON {
            var b = SMBuilder()
            b.put("functions", .list(functions) { .string(SwiftParameterCalls.hex($0)) })
            b.put("symbols", .list(symbols) { .string($0) })
            b.flag("null", null)
            return b.json
        }
    }

    /// §4: a pointer with the context that one chain of calls brings with it.
    public struct Pair: Equatable, Sendable {
        public var kind: String
        public var address: UInt64?
        public var symbol: String?
        public var from: String
        public var at: UInt64?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("kind", .string(kind)); b.address("address", address); b.text("symbol", symbol)
            b.put("from", .string(from)); b.address("at", at)
            return b.json
        }
    }

    /// §7: what the words around a call do with registers of the Swift convention.
    public struct Observed: Equatable, Sendable {
        public var x20: String?
        public var from: String?
        public var errorCleared = false
        public var errorTested = false

        var isEmpty: Bool { x20 == nil && from == nil && !errorCleared && !errorTested }

        var json: SMJSON {
            var b = SMBuilder()
            b.put("basis", .string("proven")); b.text("x20", x20); b.text("from", from)
            b.flag("errorCleared", errorCleared); b.flag("errorTested", errorTested)
            return b.json
        }
    }

    /// A call through the parameter. What its parameter says of targets is written with it.
    public struct Call: Equatable, Sendable {
        public var address: UInt64
        public var form: String
        public var targetCount = 0
        public var complete = false
        public var openReason: String?
        public var contextRegister: Int?
        public var authenticated = false
        public var observed = Observed()

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("form", .string(form))
            b.number("targetCount", targetCount); b.put("complete", .bool(complete)); b.text("openReason", openReason)
            b.number("contextRegister", contextRegister); b.flag("authenticated", authenticated)
            if !observed.isEmpty { b.put("observed", observed.json) }
            return b.json
        }
    }

    public struct HandedOn: Equatable, Sendable {
        public var at: UInt64
        public var function: UInt64
        public var register: Int

        var json: SMJSON {
            var b = SMBuilder()
            b.address("at", at); b.address("function", function); b.number("register", register)
            return b.json
        }
    }

    /// Where a caller had the context from.
    public struct Context: Equatable, Sendable {
        public var from: String
        public var register: Int?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("from", .string(from)); b.number("register", register)
            return b.json
        }
    }

    public struct Passed: Equatable, Sendable {
        public var kind: String
        public var address: UInt64?
        public var symbol: String?
        public var register: Int?
        public var reason: String?
        public var context: Context?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("kind", .string(kind)); b.address("address", address); b.text("symbol", symbol)
            b.number("register", register); b.text("reason", reason)
            if let context { b.put("context", context.json) }
            return b.json
        }
    }

    /// One direct call of the function, with what it passes in the parameter.
    public struct Caller: Equatable, Sendable {
        public var at: UInt64
        public var function: UInt64?
        public var form: String
        public var passes: [Passed]

        var json: SMJSON {
            var b = SMBuilder()
            b.address("at", at); b.address("function", function); b.put("form", .string(form))
            b.put("passes", .list(passes) { $0.json })
            return b.json
        }
    }

    public struct Parameter: Equatable, Sendable {
        public var register: Int
        public var state = "closed"
        public var complete = false
        public var openReason: String?
        public var limit = false
        public var pairsOverLimit = false
        public var summary = Summary()
        /// Nil for a parameter without one context register, and over a limit.
        public var pairs: [Pair]?
        public var calls: [Call] = []
        public var handedOn: [HandedOn] = []
        public var callers: [Caller] = []
        public var contextRegister: Int?
        public var contextAmbiguous = false
        public var moreCallers = false
        public var unknownAt: [UInt64] = []

        var json: SMJSON {
            var b = SMBuilder()
            b.number("register", register); b.put("state", .string(state)); b.put("complete", .bool(complete))
            b.text("openReason", openReason); b.flag("limit", limit); b.flag("pairsOverLimit", pairsOverLimit)
            b.put("summary", summary.json)
            if let pairs { b.put("pairs", .list(pairs) { $0.json }) }
            b.put("calls", .list(calls) { $0.json })
            b.put("handedOn", .list(handedOn) { $0.json })
            b.put("callers", .list(callers) { $0.json })
            b.number("contextRegister", contextRegister); b.flag("contextAmbiguous", contextAmbiguous)
            b.flag("moreCallers", moreCallers)
            b.list("unknownAt", unknownAt) { .string(SwiftParameterCalls.hex($0)) }
            return b.json
        }
    }

    public struct Function: Equatable, Sendable {
        public var address: UInt64
        public var isInternal: Bool
        public var condition: UInt64?
        public var at: UInt64?
        public var parameters: [Parameter] = []

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("internal", .bool(isInternal))
            if let condition { b.put("condition", .integer(condition)) }
            b.address("at", at)
            b.put("parameters", .list(parameters) { $0.json })
            return b.json
        }
    }

    public struct Counts: Equatable, Sendable {
        public var sites = 0
        public var outsideFunctions = 0
        public var calls = 0
        public var callsComplete = 0
        public var callsOpen: [String: Int] = [:]
        public var notCovered: [String: Int] = [:]
        public var elsewhere: [String: Int] = [:]
        public var functions = 0
        public var internalFunctions = 0
        public var parameters = 0
        public var state: [String: Int] = [:]
        public var callers = 0
        public var passes: [String: Int] = [:]

        var json: SMJSON {
            func map(_ values: [String: Int]) -> SMJSON { .object(values.mapValues { .integer(UInt64($0)) }) }
            func number(_ value: Int) -> SMJSON { .integer(UInt64(value)) }
            return .object(["sites": number(sites), "outsideFunctions": number(outsideFunctions), "calls": number(calls),
                            "callsComplete": number(callsComplete), "callsOpen": map(callsOpen),
                            "notCovered": map(notCovered), "elsewhere": map(elsewhere), "functions": number(functions),
                            "internal": number(internalFunctions), "parameters": number(parameters), "state": map(state),
                            "callers": number(callers), "passes": map(passes)])
        }
    }

    public var image: SwiftMetadataImageInfo
    public var counts = Counts()
    public var functions: [Function] = []

    init(image: SwiftMetadataImageInfo) { self.image = image }

    static func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }

    private var head: [(key: String, value: SMJSON)] {
        [("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
         ("model", .string(Self.model)), ("slotCallModel", .string(SwiftSlotCalls.model)),
         ("flowModel", .string(SwiftSlotCalls.flowModel)), ("slotModel", .string(SwiftDispatchSlots.model)),
         ("metadataModel", .string(SwiftMetadataDocument.model)), ("functionModel", .string(SwiftFunctionMap.model)),
         ("image", image.json), ("counts", counts.json)]
    }

    var json: SMJSON { .fields(head + [("functions", .list(functions) { $0.json })]) }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// The document as JSON lines: one for the image, then one for each function.
    public func lines() -> Data {
        var output: [UInt8] = []
        func line(_ fields: [(key: String, value: SMJSON)]) {
            SMJSON.fields(fields).write(into: &output)
            output.append(10)
        }
        line([("row", .string("image"))] + head)
        for function in functions {
            guard case .fields(var fields) = function.json else { continue }
            fields.append(("row", .string("function")))
            if let uuid = image.uuid { fields.append(("image", .string(uuid))) }
            line(fields)
        }
        return Data(output)
    }
}
