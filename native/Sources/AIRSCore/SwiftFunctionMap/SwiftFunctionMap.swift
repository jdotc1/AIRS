import Foundation

/// The document `airs.swift-function-map`: which function each table of an image holds, and where.
public struct SwiftFunctionMap: Equatable, Sendable {
    public static let kind = "airs.swift-function-map"
    public static let schemaVersion = 1
    public static let model = "swift-function-map-v1"
    static let maximumBytes = 268_435_456

    /// What one entry holds: at most one of `function`, `symbol` and `declined`; none for an empty one.
    public struct Function: Equatable, Sendable {
        public var function: UInt64?
        public var asyncRecord: UInt64?
        public var contextSize: Int?
        public var symbol: String?
        public var declined: String?

        public var isEmpty: Bool { function == nil && symbol == nil && declined == nil }

        init(function: UInt64? = nil, asyncRecord: UInt64? = nil, contextSize: Int? = nil, symbol: String? = nil,
             declined: String? = nil) {
            self.function = function; self.asyncRecord = asyncRecord; self.contextSize = contextSize
            self.symbol = symbol; self.declined = declined
        }
        init(_ o: SMObject) throws {
            function = try o.address("function"); asyncRecord = try o.address("asyncRecord")
            contextSize = try o.number("contextSize"); symbol = try o.text("symbol"); declined = try o.text("declined")
        }
        func put(into b: inout SMBuilder) {
            b.address("function", function); b.address("asyncRecord", asyncRecord); b.number("contextSize", contextSize)
            b.text("symbol", symbol); b.text("declined", declined)
        }
        var json: SMJSON { var b = SMBuilder(); put(into: &b); return b.json }
    }

    public struct Method: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var kind: String?
        public var instance = false
        public var async = false
        public var calleeAllocated = false
        public var unrecognizedFlags: UInt32?
        public var function = Function()

        init(index: Int, address: UInt64) { self.index = index; self.address = address }
        init(_ o: SMObject) throws {
            index = try o.requiredNumber("index"); address = try o.requiredAddress("address"); kind = try o.text("kind")
            instance = try o.flag("instance"); async = try o.flag("async")
            calleeAllocated = try o.flag("calleeAllocated"); unrecognizedFlags = try o.word("unrecognizedFlags")
            function = try Function(o)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("index", index); b.address("address", address); b.text("kind", kind)
            b.flag("instance", instance); b.flag("async", async); b.flag("calleeAllocated", calleeAllocated)
            b.number("unrecognizedFlags", unrecognizedFlags.map(Int.init))
            function.put(into: &b)
            return b.json
        }
    }

    /// The method or requirement that an override or a resilient witness stands for.
    public struct Declaration: Equatable, Sendable {
        public var symbol: String?
        public var address: UInt64?
        public var index: Int?

        init(symbol: String? = nil, address: UInt64? = nil, index: Int? = nil) {
            self.symbol = symbol; self.address = address; self.index = index
        }
        init(_ o: SMObject) throws {
            symbol = try o.text("symbol"); address = try o.address("address"); index = try o.number("index")
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.text("symbol", symbol); b.address("address", address); b.number("index", index)
            return b.json
        }
    }

    public struct Override: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var `class` = SwiftMetadataReference()
        public var method: Declaration?
        public var kind: String?
        public var instance = false
        public var async = false
        public var calleeAllocated = false
        public var function = Function()

        init(index: Int, address: UInt64) { self.index = index; self.address = address }
        init(_ o: SMObject) throws {
            index = try o.requiredNumber("index"); address = try o.requiredAddress("address")
            `class` = try o.required("class", SwiftMetadataReference.init)
            method = try o.object("method", Declaration.init); kind = try o.text("kind")
            instance = try o.flag("instance"); async = try o.flag("async")
            calleeAllocated = try o.flag("calleeAllocated"); function = try Function(o)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("index", index); b.address("address", address); b.put("class", `class`.json)
            if let method { b.put("method", method.json) }
            b.text("kind", kind); b.flag("instance", instance); b.flag("async", async)
            b.flag("calleeAllocated", calleeAllocated)
            function.put(into: &b)
            return b.json
        }
    }

    public struct NominalType: Equatable, Sendable, Identifiable {
        public var address: UInt64
        public var kind: String
        public var name: String
        public var accessor: Function?
        public var completion: Function?
        public var methodTableOffset: Int?
        public var methods: [Method] = []
        public var overrides: [Override] = []
        public var declined: [String] = []
        public var id: UInt64 { address }

        init(address: UInt64, kind: String, name: String) { self.address = address; self.kind = kind; self.name = name }
        init(_ o: SMObject) throws {
            address = try o.requiredAddress("address"); kind = try o.requiredText("kind")
            name = try o.requiredText("name")
            accessor = try o.object("accessor", Function.init); completion = try o.object("completion", Function.init)
            methodTableOffset = try o.number("methodTableOffset")
            methods = try o.list("methods") { try .init(SMObject($0)) }
            overrides = try o.list("overrides") { try .init(SMObject($0)) }
            declined = try o.strings("declined")
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("kind", .string(kind)); b.put("name", .string(name))
            if let accessor { b.put("accessor", accessor.json) }
            if let completion { b.put("completion", completion.json) }
            b.number("methodTableOffset", methodTableOffset)
            b.list("methods", methods) { $0.json }; b.list("overrides", overrides) { $0.json }
            b.strings("declined", declined)
            return b.json
        }
    }

    /// A default implementation of a protocol, or one slot of a witness table.
    public struct Witness: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var kind: String?
        public var instance = false
        public var async = false
        public var calleeAllocated = false
        public var function = Function()

        init(index: Int, address: UInt64) { self.index = index; self.address = address }
        init(_ o: SMObject) throws {
            index = try o.requiredNumber("index"); address = try o.requiredAddress("address"); kind = try o.text("kind")
            instance = try o.flag("instance"); async = try o.flag("async")
            calleeAllocated = try o.flag("calleeAllocated"); function = try Function(o)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("index", index); b.address("address", address); b.text("kind", kind)
            b.flag("instance", instance); b.flag("async", async); b.flag("calleeAllocated", calleeAllocated)
            function.put(into: &b)
            return b.json
        }
    }
    /// The keys of `default` in §8 are those of `witness`.
    public typealias Default = Witness

    public struct ProtocolDefaults: Equatable, Sendable, Identifiable {
        public var address: UInt64
        public var name: String
        public var defaults: [Default] = []
        public var declined: [String] = []
        public var id: UInt64 { address }

        init(address: UInt64, name: String) { self.address = address; self.name = name }
        init(_ o: SMObject) throws {
            address = try o.requiredAddress("address"); name = try o.requiredText("name")
            defaults = try o.list("defaults") { try .init(SMObject($0)) }
            declined = try o.strings("declined")
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("name", .string(name))
            b.list("defaults", defaults) { $0.json }; b.strings("declined", declined)
            return b.json
        }
    }

    public struct ResilientWitness: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var requirement: Declaration?
        public var kind: String?
        public var instance = false
        public var async = false
        public var calleeAllocated = false
        public var function = Function()

        init(index: Int, address: UInt64) { self.index = index; self.address = address }
        init(_ o: SMObject) throws {
            index = try o.requiredNumber("index"); address = try o.requiredAddress("address")
            requirement = try o.object("requirement", Declaration.init); kind = try o.text("kind")
            instance = try o.flag("instance"); async = try o.flag("async")
            calleeAllocated = try o.flag("calleeAllocated"); function = try Function(o)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("index", index); b.address("address", address)
            if let requirement { b.put("requirement", requirement.json) }
            b.text("kind", kind); b.flag("instance", instance); b.flag("async", async)
            b.flag("calleeAllocated", calleeAllocated)
            function.put(into: &b)
            return b.json
        }
    }

    public struct Conformance: Equatable, Sendable, Identifiable {
        public var address: UInt64
        public var type: String?
        public var `protocol`: String?
        public var witnesses: [Witness] = []
        public var resilientWitnesses: [ResilientWitness] = []
        public var declined: [String] = []
        public var id: UInt64 { address }

        init(address: UInt64, type: String?, protocolName: String?) {
            self.address = address; self.type = type; `protocol` = protocolName
        }
        init(_ o: SMObject) throws {
            address = try o.requiredAddress("address"); type = try o.text("type"); `protocol` = try o.text("protocol")
            witnesses = try o.list("witnesses") { try .init(SMObject($0)) }
            resilientWitnesses = try o.list("resilientWitnesses") { try .init(SMObject($0)) }
            declined = try o.strings("declined")
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.text("type", type); b.text("protocol", `protocol`)
            b.list("witnesses", witnesses) { $0.json }
            b.list("resilientWitnesses", resilientWitnesses) { $0.json }; b.strings("declined", declined)
            return b.json
        }
    }

    /// One element of a list of parts of async functions.
    public struct Part: Equatable, Sendable {
        public var index: Int
        public var address: UInt64
        public var function = Function()

        init(index: Int, address: UInt64, function: Function) {
            self.index = index; self.address = address; self.function = function
        }
        init(_ o: SMObject) throws {
            index = try o.requiredNumber("index"); address = try o.requiredAddress("address")
            function = try Function(o)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("index", index); b.address("address", address)
            function.put(into: &b)
            return b.json
        }
    }

    public struct Entries: Equatable, Sendable {
        public var total = 0
        public var functions = 0
        public var imported = 0
        public var empty = 0
        public var declined = 0

        init() {}
        init(_ o: SMObject) throws {
            total = try o.requiredNumber("total"); functions = try o.requiredNumber("functions")
            imported = try o.requiredNumber("imported"); empty = try o.requiredNumber("empty")
            declined = try o.requiredNumber("declined")
        }
        mutating func count(_ function: Function) {
            total += 1
            if function.function != nil { functions += 1 }
            else if function.symbol != nil { imported += 1 }
            else if function.declined != nil { declined += 1 }
            else { empty += 1 }
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.number("total", total); b.number("functions", functions); b.number("imported", imported)
            b.number("empty", empty); b.number("declined", declined)
            return b.json
        }
    }

    public var image: SwiftMetadataImageInfo
    public var sections: [SwiftMetadataSection] = []
    public var types: [NominalType] = []
    public var protocols: [ProtocolDefaults] = []
    public var conformances: [Conformance] = []
    public var asyncEntries: [Part] = []
    public var asyncReturns: [Part] = []
    public var asyncContinuations: [Part] = []
    public var entries = Entries()
    public var declinedParts: [String: Int] = [:]

    init(image: SwiftMetadataImageInfo) { self.image = image }

    var json: SMJSON {
        .object([
            "kind": .string(Self.kind), "schemaVersion": .integer(UInt64(Self.schemaVersion)),
            "model": .string(Self.model), "metadataModel": .string(SwiftMetadataDocument.model),
            "pointerModel": .string(SwiftMetadataDocument.pointerModel), "image": image.json,
            "sections": .list(sections) { $0.json }, "types": .list(types) { $0.json },
            "protocols": .list(protocols) { $0.json }, "conformances": .list(conformances) { $0.json },
            "asyncEntries": .list(asyncEntries) { $0.json }, "asyncReturns": .list(asyncReturns) { $0.json },
            "asyncContinuations": .list(asyncContinuations) { $0.json }, "entries": entries.json,
            "declinedParts": .object(declinedParts.mapValues { .integer(UInt64(max(0, $0))) })
        ])
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// No declined record, part or entry anywhere.
    public var isComplete: Bool {
        let key: Set = ["declined"]
        // `entries` always has a key `declined`, a count.
        return entries.declined == 0 && declinedParts.isEmpty && sections.allSatisfy { $0.declined.isEmpty }
            && types.allSatisfy { $0.json.isFree(of: key) } && protocols.allSatisfy { $0.json.isFree(of: key) }
            && conformances.allSatisfy { $0.json.isFree(of: key) }
    }

    /// Every entry of the document, as §8 counts them.
    var writtenFunctions: [Function] {
        var found: [Function] = []
        for type in types {
            found += [type.accessor, type.completion].compactMap { $0 }
            found += type.methods.map(\.function)
            found += type.overrides.map(\.function)
        }
        for item in protocols { found += item.defaults.map(\.function) }
        for item in conformances {
            found += item.witnesses.map(\.function)
            found += item.resilientWitnesses.map(\.function)
        }
        for list in [asyncEntries, asyncReturns, asyncContinuations] { found += list.map(\.function) }
        return found
    }

    var countedEntries: Entries {
        var result = Entries()
        for function in writtenFunctions { result.count(function) }
        return result
    }

    var countedParts: [String: Int] {
        var result: [String: Int] = [:]
        for list in types.map(\.declined) + protocols.map(\.declined) + conformances.map(\.declined) {
            for part in list { result[part, default: 0] += 1 }
        }
        return result
    }

    public static func decode(_ data: Data) throws -> SwiftFunctionMap {
        guard data.count <= maximumBytes else { throw SwiftMetadataRefusal(code: "documentLimit") }
        var parser = SMJSON.Parser(Array(data))
        let o = try SMObject(parser.value())
        var document = SwiftFunctionMap(image: try o.required("image", SwiftMetadataImageInfo.init))
        document.sections = try o.list("sections") { try section(SMObject($0)) }
        document.types = try o.list("types") { try .init(SMObject($0)) }
        document.protocols = try o.list("protocols") { try .init(SMObject($0)) }
        document.conformances = try o.list("conformances") { try .init(SMObject($0)) }
        document.asyncEntries = try o.list("asyncEntries") { try .init(SMObject($0)) }
        document.asyncReturns = try o.list("asyncReturns") { try .init(SMObject($0)) }
        document.asyncContinuations = try o.list("asyncContinuations") { try .init(SMObject($0)) }
        document.entries = try o.required("entries", Entries.init)
        document.declinedParts = try o.counts("declinedParts")
        guard document.countsAgree, document.canonicalData() == data else { throw SMJSON.invalid() }
        return document
    }

    /// M's section object. The size of a section of async parts that is not mapped is whatever the image says.
    private static func section(_ o: SMObject) throws -> SwiftMetadataSection {
        guard let bytes = try o.unsigned("bytes") else { throw SMJSON.invalid() }
        var section = SwiftMetadataSection(name: try o.requiredText("name"),
                                           address: try o.requiredAddress("address"), bytes: bytes)
        section.records = try o.requiredNumber("records"); section.read = try o.requiredNumber("read")
        section.declined = try o.counts("declined")
        return section
    }

    /// The accounting of §10 against the lists it describes.
    private var countsAgree: Bool {
        guard entries == countedEntries, declinedParts == countedParts else { return false }
        var read: [String: Int] = [:]
        for section in sections {
            var total = section.read
            for count in section.declined.values {
                let (sum, overflow) = total.addingReportingOverflow(count)
                if overflow { return false }
                total = sum
            }
            guard total == section.records, read.updateValue(section.read, forKey: section.name) == nil
            else { return false }
        }
        // Two sections list types, so their reads are added.
        let (typeReads, overflow) = (read["__swift5_types"] ?? 0)
            .addingReportingOverflow(read["__swift5_types2"] ?? 0)
        return !overflow && types.count == typeReads
            && protocols.count == read["__swift5_protos"] ?? 0
            && conformances.count == read["__swift5_proto"] ?? 0
            && asyncEntries.count == read["__swift_as_entry"] ?? 0
            && asyncReturns.count == read["__swift_as_ret"] ?? 0
            && asyncContinuations.count == read["__swift_as_cont"] ?? 0
    }
}
