import Foundation

/// The stored protocol witnesses of one slice, including those without a known signature.
public struct SwiftWitnessEntries: Equatable, Sendable {
    public static let kind = "airs.swift-witness-entries"
    public static let schemaVersion = 1
    public static let model = "swift-witness-entries-v1"

    public struct Conformance: Equatable, Sendable {
        public let address: UInt64
        public let type: SwiftMetadataReference
        public let protocolReference: SwiftMetadataReference
        public let tables: [SwiftDispatchSlots.Table]
        public let reason: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address)
            b.put("type", type.json)
            b.put("protocol", protocolReference.json)
            b.text("reason", reason)
            b.put("tables", .list(tables) { table in
                var t = SMBuilder()
                t.address("address", table.address)
                t.text("kind", table.kind)
                t.text("reason", table.reason)
                t.flag("provisional", table.provisional)
                t.strings("dynamic", table.dynamic)
                t.strings("unread", table.unread)
                t.text("wordsReason", table.wordsReason)
                return t.json
            })
            return b.json
        }
    }

    public struct Signature: Equatable, Sendable {
        public let receiver: String
        public let parameters: [String]
        public let result: String
        public let effects: String

        var asynchronous: Bool { effects == "async" || effects == "asyncThrows" }

        var json: SMJSON {
            .object(["receiver": .string(receiver), "parameters": .list(parameters, SMJSON.string),
                     "result": .string(result), "effects": .string(effects)])
        }
    }

    public struct Incoming: Equatable, Sendable {
        public let receiver = "x20"
        public let parameters: [String]
        public let metadata: String
        public let witnessTable: String
        public let indirectResult: String?
        public let error: String?
        public let asyncContext: String?
        public let coroutineBuffer: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.text("self", receiver)
            b.put("parameters", .list(parameters, SMJSON.string))
            b.text("metadata", metadata)
            b.text("witnessTable", witnessTable)
            b.text("indirectResult", indirectResult)
            b.text("error", error)
            b.text("asyncContext", asyncContext)
            b.text("coroutineBuffer", coroutineBuffer)
            return b.json
        }
    }

    public struct Entry: Equatable, Sendable {
        public let conformance: UInt64
        public let table: UInt64
        public let tableKind: String
        public let from: UInt64
        public let witnessWord: UInt64
        public let content: String
        public var declaration: UInt64?
        public var declarationSymbol: String?
        public var wordIndex: Int?
        public var index: Int?
        public var kind: String?
        public var function: UInt64?
        public var asyncRecord: UInt64?
        public var contextSize: Int?
        public var symbol: String?
        public var target: UInt64?
        public var value: UInt64?
        public var empty = false
        public var witnessTable: UInt64?
        public var typeName: UInt64?
        public var accessor: UInt64?
        public var basis = "image"
        public var signature: Signature?
        public var incoming: Incoming?
        public var reason: String?
        public var state: String { reason == nil ? "complete" : "unknown" }

        var json: SMJSON {
            var b = SMBuilder()
            b.address("conformance", conformance)
            b.address("table", table)
            b.text("tableKind", tableKind)
            b.address("from", from)
            b.address("witnessWord", witnessWord)
            b.text("content", content)
            b.address("declaration", declaration)
            b.text("declarationSymbol", declarationSymbol)
            b.number("wordIndex", wordIndex)
            b.number("index", index)
            b.text("kind", kind)
            b.address("function", function)
            b.address("asyncRecord", asyncRecord)
            b.number("contextSize", contextSize)
            b.text("symbol", symbol)
            b.address("target", target)
            if let value { b.put("value", .integer(value)) }
            b.flag("empty", empty)
            b.address("witnessTable", witnessTable)
            b.address("typeName", typeName)
            b.address("accessor", accessor)
            b.text("basis", basis)
            if let signature { b.put("signature", signature.json) }
            if let incoming { b.put("incoming", incoming.json) }
            b.text("state", state)
            b.text("reason", reason)
            return b.json
        }
    }

    public struct Counts: Equatable, Sendable {
        public let conformances: Int
        public let entries: Int
        public var complete = 0
        public var incoming = 0
        public var unknown: [String: Int] = [:]

        var json: SMJSON {
            .object(["conformances": .integer(UInt64(conformances)), "entries": .integer(UInt64(entries)),
                     "complete": .integer(UInt64(complete)), "incoming": .integer(UInt64(incoming)),
                     "unknown": .object(unknown.mapValues { .integer(UInt64($0)) })])
        }
    }

    public let image: SwiftMetadataImageInfo
    public let sections: [SwiftMetadataSection]
    public let conformances: [Conformance]
    public let entries: [Entry]
    public let counts: Counts

    private var head: [(key: String, value: SMJSON)] {
        [("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
         ("model", .string(Self.model)), ("metadataModel", .string(SwiftMetadataDocument.model)),
         ("functionModel", .string(SwiftFunctionMap.model)), ("dispatchModel", .string(SwiftDispatchSlots.model)),
         ("pointerModel", .string(SwiftStaticData.pointerModel)), ("image", image.json),
         ("sections", .list(sections) { $0.json }), ("counts", counts.json)]
    }

    var json: SMJSON {
        .fields(head + [("conformances", .list(conformances) { $0.json }),
                        ("entries", .list(entries) { $0.json })])
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    public func lines() -> Data {
        var output: [UInt8] = []
        func line(_ fields: [(key: String, value: SMJSON)]) {
            SMJSON.fields(fields).write(into: &output)
            output.append(10)
        }
        line([("row", .string("image"))] + head)
        func row(_ name: String, _ value: SMJSON) {
            guard case .fields(var fields) = value else { return }
            fields.append(("row", .string(name)))
            if let uuid = image.uuid { fields.append(("image", .string(uuid))) }
            line(fields)
        }
        for conformance in conformances { row("conformance", conformance.json) }
        for entry in entries { row("entry", entry.json) }
        return Data(output)
    }
}
