import Foundation

/// The document `airs.swift-dispatch-slots`: the tables of metadata, witnesses and values that an image
/// holds or describes, and what stands in every word of them.
public struct SwiftDispatchSlots: Equatable, Sendable {
    public static let kind = "airs.swift-dispatch-slots"
    public static let schemaVersion = 1
    public static let model = "swift-dispatch-slots-v4"

    /// One object of M's `types`.
    public struct NominalType: Equatable, Sendable {
        public var address: UInt64
        public var kind: String
        public var metadata: [UInt64] = []
        public var reason: String?
        public var valueWitnessTable: UInt64?
        public var valueWitnessSymbol: String?
        public var valueWitnessReason: String?
        public var runtimeName: String?
        public var runtimeNameReason: String?
        public var runtimeNameDetailReason: String?
        public var privateDiscriminator: String?
        public var enclosingPrivateDiscriminator: String?
        public var enclosing: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("kind", .string(kind))
            b.list("metadata", metadata) { .string("0x" + String($0, radix: 16)) }
            b.text("reason", reason); b.address("valueWitnessTable", valueWitnessTable)
            b.text("valueWitnessSymbol", valueWitnessSymbol); b.text("valueWitnessReason", valueWitnessReason)
            b.text("runtimeName", runtimeName); b.text("runtimeNameReason", runtimeNameReason)
            b.text("runtimeNameDetailReason", runtimeNameDetailReason)
            b.text("privateDiscriminator", privateDiscriminator)
            b.text("enclosingPrivateDiscriminator", enclosingPrivateDiscriminator); b.text("enclosing", enclosing)
            return b.json
        }
    }

    /// One word of a witness table pattern whose protocol is in another image (§4). It has no role.
    public struct PatternWord: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var content = "unknown"
        public var reason: String?
        public var function: UInt64?
        public var symbol: String?
        public var target: UInt64?
        public var value: UInt64?
        public var empty = false

        var json: SMJSON {
            var b = SMBuilder()
            b.put("index", .integer(UInt64(index))); b.address("address", address); b.put("content", .string(content))
            b.text("reason", reason); b.address("function", function); b.text("symbol", symbol)
            b.address("target", target)
            if let value { b.put("value", .integer(value)) }
            b.flag("empty", empty)
            return b.json
        }
    }

    public struct Table: Equatable, Sendable {
        public var address: UInt64
        public var kind: String
        public var state = "proven"
        public var reason: String?
        public var provisional = false
        public var dynamic: [String] = []
        /// What the running table has and no row of this document.
        public var unread: [String] = []
        public var start: UInt64?
        public var end: UInt64?
        public var type: UInt64?
        public var typeSymbol: String?
        public var typeName: String?
        public var chain: [UInt64] = []
        public var chainBroken = false
        public var outside: String?
        public var conformance: UInt64?
        public var protocolAddress: UInt64?
        public var protocolSymbol: String?
        public var privateWords: Int?
        public var types: [UInt64] = []
        public var size: UInt64?
        public var stride: UInt64?
        public var flags: UInt32?
        public var extraInhabitants: UInt32?
        public var words: [PatternWord] = []
        public var wordsReason: String?

        var json: SMJSON {
            let hex: @Sendable (UInt64) -> SMJSON = { .string("0x" + String($0, radix: 16)) }
            var b = SMBuilder()
            b.address("address", address); b.put("kind", .string(kind)); b.put("state", .string(state))
            b.text("reason", reason); b.flag("provisional", provisional); b.strings("dynamic", dynamic)
            b.strings("unread", unread); b.flag("chainBroken", chainBroken)
            b.address("start", start); b.address("end", end); b.address("type", type)
            b.text("typeSymbol", typeSymbol); b.text("typeName", typeName)
            b.list("chain", chain, hex); b.text("outside", outside); b.address("conformance", conformance)
            b.address("protocol", protocolAddress); b.text("protocolSymbol", protocolSymbol)
            b.number("privateWords", privateWords); b.list("types", types, hex)
            if let size { b.put("size", .integer(size)) }
            if let stride { b.put("stride", .integer(stride)) }
            b.number("flags", flags.map(Int.init)); b.number("extraInhabitants", extraInhabitants.map(Int.init))
            b.list("words", words) { $0.json }; b.text("wordsReason", wordsReason)
            return b.json
        }
    }

    public struct Slot: Equatable, Sendable {
        public var table: UInt64
        public var tableKind: String
        public var state = "unknown"
        public var reason: String?
        /// As of its table.
        public var provisional = false
        public var offset: Int64?
        public var role: String?
        public var index: Int?
        public var declaring: UInt64?
        public var declaration: UInt64?
        public var declaringSymbol: String?
        public var declarationSymbol: String?
        public var implementing: UInt64?
        public var instance = false
        public var async = false
        public var calleeAllocated = false
        public var from: UInt64
        public var content = "unknown"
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

        var json: SMJSON {
            var b = SMBuilder()
            b.address("table", table); b.put("tableKind", .string(tableKind)); b.put("state", .string(state))
            b.text("reason", reason); b.flag("provisional", provisional)
            if let offset { b.put("offset", offset < 0 ? .negative(offset.magnitude) : .integer(UInt64(offset))) }
            b.text("role", role); b.number("index", index); b.address("declaring", declaring)
            b.address("declaration", declaration); b.text("declaringSymbol", declaringSymbol)
            b.text("declarationSymbol", declarationSymbol); b.address("implementing", implementing)
            b.flag("instance", instance); b.flag("async", async); b.flag("calleeAllocated", calleeAllocated)
            b.address("from", from); b.put("content", .string(content)); b.address("function", function)
            b.address("asyncRecord", asyncRecord); b.number("contextSize", contextSize); b.text("symbol", symbol)
            b.address("target", target)
            if let value { b.put("value", .integer(value)) }
            b.flag("empty", empty); b.address("witnessTable", witnessTable); b.address("typeName", typeName)
            b.address("accessor", accessor)
            return b.json
        }
    }

    public struct Tally: Equatable, Sendable {
        public var proven = 0
        public var unknown = 0
    }

    public struct Counts: Equatable, Sendable {
        public var types: [String: Int] = [:]
        public var tables: [String: Tally] = [:]
        public var slots: [String: Tally] = [:]

        var json: SMJSON {
            func tally(_ values: [String: Tally]) -> SMJSON {
                .object(values.mapValues {
                    .object(["proven": .integer(UInt64($0.proven)), "unknown": .integer(UInt64($0.unknown))])
                })
            }
            return .object(["types": .object(types.mapValues { .integer(UInt64($0)) }),
                            "tables": tally(tables), "slots": tally(slots)])
        }
    }

    public var image: SwiftMetadataImageInfo
    /// The sections that list types, protocols and conformances, with the records that were declined.
    public var sections: [SwiftMetadataSection] = []
    public var counts = Counts()
    public var types: [NominalType] = []
    public var tables: [Table] = []
    public var slots: [Slot] = []

    init(image: SwiftMetadataImageInfo) { self.image = image }

    /// Every key of the document but the three lists.
    private var head: [(key: String, value: SMJSON)] {
        [("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
         ("model", .string(Self.model)), ("metadataModel", .string(SwiftMetadataDocument.model)),
         ("functionModel", .string(SwiftFunctionMap.model)),
         ("pointerModel", .string(SwiftStaticData.pointerModel)), ("image", image.json),
         ("sections", .list(sections) { $0.json }), ("counts", counts.json)]
    }

    var json: SMJSON {
        .fields(head + [("types", .list(types) { $0.json }), ("tables", .list(tables) { $0.json }),
                        ("slots", .list(slots) { $0.json })])
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// The document as JSON lines: one for the image, then one for each type, table and slot.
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
        for type in types { row("type", type.json) }
        for table in tables { row("table", table.json) }
        for slot in slots { row("slot", slot.json) }
        return Data(output)
    }
}
