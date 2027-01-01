import Foundation

/// The document `airs.swift-static-data`: the records that code reaches by address, what each one refers
/// to, and what no record covers.
public struct SwiftStaticData: Equatable, Sendable {
    public static let kind = "airs.swift-static-data"
    public static let schemaVersion = 1
    public static let model = "swift-static-data-v13"
    public static let flowModel = "swift-address-flow-v10"
    public static let pointerModel = "swift-metadata-pointer-v2"

    /// What was read of the code; only `declined` when it was not read.
    public struct Code: Equatable, Sendable {
        public var functions = 0
        public var words = 0
        public var refused = 0
        public var data = 0
        public var lookupFunctions = 0
        public var declined: String?

        var json: SMJSON {
            var b = SMBuilder()
            if let declined { b.text("declined", declined); return b.json }
            b.number("functions", functions); b.number("words", words); b.number("refused", refused)
            b.number("data", data); b.number("lookupFunctions", lookupFunctions)
            return b.json
        }
    }

    /// The walk over the capture descriptors.
    public struct Captures: Equatable, Sendable {
        public var records = 0
        public var proven = 0
        public var stopped: UInt64?

        var json: SMJSON {
            var b = SMBuilder()
            b.number("records", records); b.number("proven", proven); b.address("stopped", stopped)
            return b.json
        }
    }

    /// Distinct reached addresses that are in no data place.
    public struct Elsewhere: Equatable, Sendable {
        public var code = 0
        public var other = 0

        var json: SMJSON {
            var b = SMBuilder()
            b.number("code", code); b.number("other", other)
            return b.json
        }
    }

    public struct Counts: Equatable, Sendable {
        public var proven: [String: Int] = [:]
        public var unknown: [String: Int] = [:]
        public var references = 0
        public var unclaimed = 0
        public var unclaimedBytes: UInt64 = 0
        /// §7.1: the rows and records with a `likely`; in the counts above they are what they are without it.
        public var likely = 0

        var json: SMJSON {
            func table(_ values: [String: Int]) -> SMJSON { .object(values.mapValues { .integer(UInt64($0)) }) }
            var b = SMBuilder()
            b.put("proven", table(proven)); b.put("unknown", table(unknown))
            b.number("references", references); b.number("unclaimed", unclaimed)
            b.put("unclaimedBytes", .integer(unclaimedBytes))
            if likely > 0 { b.number("likely", likely) }
            return b.json
        }
    }

    /// One way in which a record, or an address in it, is reached.
    public struct Use: Hashable, Sendable {
        public var by: String
        public var from: UInt64
        public var register: Int?
        public var offset: UInt64

        /// The order of §6.1: offset, by, from, register.
        static func precedes(_ a: Use, _ b: Use) -> Bool {
            if a.offset != b.offset { return a.offset < b.offset }
            if a.by != b.by { return a.by < b.by }
            if a.from != b.from { return a.from < b.from }
            return (a.register ?? -1) < (b.register ?? -1)
        }
        var json: SMJSON {
            var b = SMBuilder()
            b.put("by", .string(by)); b.address("from", from); b.number("register", register)
            if offset != 0 { b.put("offset", .integer(offset)) }
            return b.json
        }
    }

    /// A proven record, or a reached address that none covers.
    public struct Record: Equatable, Sendable {
        public var address: UInt64
        public var state: String
        public var end: UInt64?
        public var kind: String?
        public var section: String
        public var writable: Bool
        public var reason: String?
        public var uses: [Use] = []
        public var provenBy: [UInt64] = []
        public var lookup: UInt64?
        public var captures: Int?
        public var sources: Int?
        public var bindings: Int?
        public var addressPoint: UInt64?
        public var firstCapture: Int?
        public var components: [Component] = []
        public var flags: UInt32?
        public var signatures: [Signature] = []
        public var parameters: Int?
        public var requirements: Int?
        public var traits: [String] = []
        public var packs: Int?
        public var witnesses: Int?
        public var instantiation: Instantiation?
        public var count: Int?
        public var stride: UInt64?
        public var element: String?
        public var size: UInt64?
        public var extraInhabitants: Int?
        public var anchor: UInt64?
        public var shift: Int?
        public var signed = false
        public var clamped = false
        public var bounded = false
        public var contextSize: Int?
        public var ascii = false
        public var name: SwiftMetadataTypeRef?
        public var text: String?
        public var selector: String?
        /// §7.1: of an unknown record, what it states under the assumption.
        public var likely: SwiftLikely?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("state", .string(state)); b.address("end", end)
            b.text("kind", kind); b.put("section", .string(section)); b.flag("writable", writable)
            b.text("reason", reason); b.put("uses", .list(uses) { $0.json })
            b.list("provenBy", provenBy) { .string("0x" + String($0, radix: 16)) }
            b.address("lookup", lookup); b.number("captures", captures); b.number("sources", sources)
            b.number("bindings", bindings); b.address("addressPoint", addressPoint)
            b.number("firstCapture", firstCapture); b.list("components", components) { $0.json }
            if let flags { b.put("flags", .string("0x" + String(flags, radix: 16))) }
            b.list("signatures", signatures) { $0.json }
            b.number("parameters", parameters); b.number("requirements", requirements)
            b.strings("traits", traits); b.number("packs", packs); b.number("witnesses", witnesses)
            if let instantiation { b.put("instantiation", instantiation.json) }
            b.number("count", count)
            if let stride { b.put("stride", .integer(stride)) }
            b.text("element", element)
            if let size { b.put("size", .integer(size)) }
            b.number("extraInhabitants", extraInhabitants)
            b.address("anchor", anchor); b.number("shift", shift); b.flag("signed", signed)
            b.flag("clamped", clamped); b.flag("bounded", bounded); b.number("contextSize", contextSize)
            b.flag("ascii", ascii)
            if let name { b.put("name", name.json) }
            b.text("text", text)
            b.text("selector", selector)
            if let likely { b.put("likely", likely.json) }
            return b.json
        }
    }

    /// One component of a key path pattern, `offset` bytes into it.
    public struct Component: Equatable, Sendable {
        public var offset: UInt64
        public var kind: String
        public var header: UInt32

        var json: SMJSON {
            var b = SMBuilder()
            b.put("offset", .integer(offset)); b.put("kind", .string(kind))
            b.put("header", .string("0x" + String(header, radix: 16)))
            return b.json
        }
    }

    /// The counts of one signature of an existential type shape.
    public struct Signature: Equatable, Sendable {
        public var parameters: Int
        public var requirements: Int
        public var keyArguments: Int

        var json: SMJSON {
            var b = SMBuilder()
            b.number("parameters", parameters); b.number("requirements", requirements)
            b.number("keyArguments", keyArguments)
            return b.json
        }
    }

    /// The witness table that the runtime builds for a conformance with a generic witness table.
    public struct Instantiation: Equatable, Sendable {
        public var words: Int
        public var privateWords: Int
        /// The words that the instantiation function stores, or why every word is unknown.
        var filled: [[SDFact.Field]] = []
        public var filledReason: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.number("words", words); b.number("privateWords", privateWords)
            b.list("filled", filled) { SDFact.fields($0).json }
            b.text("filledReason", filledReason)
            return b.json
        }
    }

    /// A reference that a proven record holds.
    public struct Reference: Equatable, Sendable {
        public var record: UInt64
        public var offset: UInt64
        public var width = 4
        public var form = "relative"
        public var role: String
        public var indirect = false
        public var tag: Int?
        public var control: Int?
        public var slot: UInt64?
        public var address: UInt64?
        public var symbol: String?
        public var targetKind: String?
        public var declined: String?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("record", record); b.put("offset", .integer(offset)); b.number("width", width)
            b.put("form", .string(form)); b.put("role", .string(role)); b.flag("indirect", indirect)
            b.number("tag", tag); b.number("control", control); b.address("slot", slot); b.address("address", address)
            b.text("symbol", symbol); b.text("targetKind", targetKind); b.text("declined", declined)
            return b.json
        }
    }

    /// Bytes of a data place that no proven record covers.
    public struct Range: Equatable, Sendable {
        public var address: UInt64
        public var end: UInt64
        public var section: String
        public var writable: Bool
        /// What the metadata document places in the range.
        public var metadata: [Start] = []

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.address("end", end); b.put("section", .string(section))
            b.flag("writable", writable); b.list("metadata", metadata) { $0.json }
            return b.json
        }
    }

    /// A layout that a call takes from a value witness table of the runtime, `offset` bytes into it.
    public struct ImportedLayout: Equatable, Sendable {
        public var from: UInt64
        public var register: Int
        public var slot: UInt64
        public var symbol: String
        public var offset: UInt64 = 64

        var json: SMJSON {
            var b = SMBuilder()
            b.address("from", from); b.number("register", register); b.address("slot", slot)
            b.put("symbol", .string(symbol)); b.put("offset", .integer(offset))
            return b.json
        }
    }

    /// Where a descriptor or a witness table starts. Its end is not stated.
    public struct Start: Hashable, Sendable {
        public var address: UInt64
        public var kind: String

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.put("kind", .string(kind))
            return b.json
        }
    }

    public var image: SwiftMetadataImageInfo
    /// The code of the refusal, only when the function map refuses the image.
    public var functionMapDeclined: String?
    public var code = Code()
    public var captures = Captures()
    public var elsewhere = Elsewhere()
    public var counts = Counts()
    public var records: [Record] = []
    public var references: [Reference] = []
    public var unclaimed: [Range] = []
    public var importedLayouts: [ImportedLayout] = []
    /// §7.1: the records that are there only under the assumption, ascending by address.
    public var likely: [SwiftLikely] = []

    init(image: SwiftMetadataImageInfo) { self.image = image }

    /// Every key of the document but the five lists.
    private var head: [(key: String, value: SMJSON)] {
        let functionMap = functionMapDeclined.map { [("functionMap", SMJSON.fields([("declined", .string($0))]))] } ?? []
        return [("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
         ("model", .string(Self.model)), ("flowModel", .string(Self.flowModel)),
         ("metadataModel", .string(SwiftMetadataDocument.model)),
         ("pointerModel", .string(Self.pointerModel)), ("image", image.json)]
            + functionMap.map { (key: $0.0, value: $0.1) } + [("code", code.json), ("captures", captures.json), ("elsewhere", elsewhere.json), ("counts", counts.json)]
    }

    var json: SMJSON {
        var lists: [(key: String, value: SMJSON)] = [
            ("records", .list(records) { $0.json }), ("references", .list(references) { $0.json }),
            ("unclaimed", .list(unclaimed) { $0.json })]
        if !importedLayouts.isEmpty { lists.append(("importedLayouts", .list(importedLayouts) { $0.json })) }
        if !likely.isEmpty { lists.append(("likely", .list(likely) { $0.json })) }
        return .fields(head + lists)
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// The document as JSON lines: one for the image, then one for each record, reference, range, imported layout and likely record.
    public func lines() -> Data {
        var output: [UInt8] = []
        func line(_ fields: [(key: String, value: SMJSON)]) {
            SMJSON.fields(fields).write(into: &output)
            output.append(10)
        }
        line([("table", .string("image"))] + head)
        func row(_ table: String, _ value: SMJSON) {
            guard case .fields(var fields) = value else { return }
            fields.append(("table", .string(table)))
            if let uuid = image.uuid { fields.append(("image", .string(uuid))) }
            line(fields)
        }
        for record in records { row("record", record.json) }
        for reference in references { row("reference", reference.json) }
        for range in unclaimed { row("range", range.json) }
        for layout in importedLayouts { row("importedLayout", layout.json) }
        for record in likely { row("likely", record.json) }
        return Data(output)
    }

    /// The code was read and the capture walk did not stop early. Unknown rows do not count against it.
    public var isComplete: Bool { code.declined == nil && captures.stopped == nil }
}
