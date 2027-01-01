import Foundation

public struct SwiftMetadataPointerInfo: Equatable, Sendable {
    public var encoding: String
    public var formats: [Int]
    public var importsFormat: Int?
    public var importCount: Int?
    /// Why no slot resolves; only pointer model version 2 states it.
    public var declined: String?

    init(encoding: String, formats: [Int], importsFormat: Int?, importCount: Int?, declined: String? = nil) {
        self.encoding = encoding; self.formats = formats
        self.importsFormat = importsFormat; self.importCount = importCount; self.declined = declined
    }
    init(_ o: SMObject) throws {
        encoding = try o.requiredTerm("encoding")
        formats = try o.list("formats") {
            guard case .integer(let value) = $0, let number = Int(exactly: value) else { throw SMJSON.invalid() }
            return number
        }
        importsFormat = try o.number("importsFormat"); importCount = try o.number("importCount")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.put("encoding", .string(encoding))
        b.list("formats", formats) { .integer(UInt64(max(0, $0))) }
        b.number("importsFormat", importsFormat); b.number("importCount", importCount)
        b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataImageInfo: Equatable, Sendable {
    public var architecture: String
    public var fileType: String
    public var bytes: Int
    public var sha256: String
    public var uuid: String?
    public var imageBase: UInt64
    public var platform: Int?
    public var minimumOS: String?
    public var sdk: String?
    public var swiftABI: Int?
    public var swiftLanguage: String?
    public var pointers: SwiftMetadataPointerInfo

    init(architecture: String, fileType: String, bytes: Int, sha256: String, uuid: String?, imageBase: UInt64,
         platform: Int?, minimumOS: String?, sdk: String?, swiftABI: Int?, swiftLanguage: String?,
         pointers: SwiftMetadataPointerInfo) {
        self.architecture = architecture; self.fileType = fileType; self.bytes = bytes; self.sha256 = sha256
        self.uuid = uuid; self.imageBase = imageBase; self.platform = platform; self.minimumOS = minimumOS
        self.sdk = sdk; self.swiftABI = swiftABI; self.swiftLanguage = swiftLanguage; self.pointers = pointers
    }
    init(_ o: SMObject) throws {
        architecture = try o.requiredTerm("architecture"); fileType = try o.requiredTerm("fileType")
        bytes = try o.requiredNumber("bytes"); sha256 = try o.requiredTerm("sha256"); uuid = try o.term("uuid")
        imageBase = try o.requiredAddress("imageBase"); platform = try o.number("platform")
        minimumOS = try o.term("minimumOS"); sdk = try o.term("sdk"); swiftABI = try o.number("swiftABI")
        swiftLanguage = try o.term("swiftLanguage"); pointers = try o.required("pointers", SwiftMetadataPointerInfo.init)
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.put("architecture", .string(architecture)); b.put("fileType", .string(fileType))
        b.number("bytes", bytes); b.put("sha256", .string(sha256)); b.text("uuid", uuid)
        b.address("imageBase", imageBase); b.number("platform", platform); b.text("minimumOS", minimumOS)
        b.text("sdk", sdk); b.number("swiftABI", swiftABI); b.text("swiftLanguage", swiftLanguage)
        b.put("pointers", pointers.json)
        return b.json
    }
}

public struct SwiftMetadataSection: Equatable, Sendable, Identifiable {
    public var name: String
    public var address: UInt64
    public var bytes: UInt64
    public var records: Int
    public var read: Int
    public var declined: [String: Int]
    /// The address of each declined record, ascending, by reason (§12.1).
    public var declinedAt: [String: [UInt64]] = [:]
    public var id: UInt64 { address }

    init(name: String, address: UInt64, bytes: UInt64) {
        self.name = name; self.address = address; self.bytes = bytes
        records = 0; read = 0; declined = [:]
    }
    init(_ o: SMObject) throws {
        name = try o.requiredTerm("name"); address = try o.requiredAddress("address")
        bytes = UInt64(try o.requiredNumber("bytes")); records = try o.requiredNumber("records")
        read = try o.requiredNumber("read"); declined = try o.counts("declined")
        declinedAt = try o.addresses("declinedAt")
    }
    /// The row as the function map and the dispatch slots copy it: the keys their contracts list, by name.
    var listedKeys: SwiftMetadataSection {
        var row = SwiftMetadataSection(name: name, address: address, bytes: bytes)
        row.records = records; row.read = read; row.declined = declined
        return row
    }
    mutating func decline(_ reason: String, at address: UInt64) {
        declined[reason, default: 0] += 1
        declinedAt[reason, default: []].append(address)
    }
    static func json(_ places: [String: [UInt64]]) -> SMJSON {
        .object(places.mapValues { .list($0) { .string("0x" + String($0, radix: 16)) } })
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.put("name", .string(name)); b.address("address", address); b.put("bytes", .integer(bytes))
        b.number("records", records); b.number("read", read); b.counts("declined", declined)
        if !declinedAt.isEmpty { b.put("declinedAt", Self.json(declinedAt)) }
        return b.json
    }
}

public struct SwiftMetadataType: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var kind: String
    public var name: String
    public var module: String?
    public var `private` = false
    public var section: String
    public var flags: UInt32
    public var unrecognizedFlags: UInt32?
    public var traits: [String] = []
    public var accessor: UInt64?
    public var generic: SwiftMetadataGeneric?
    public var superclass: SwiftMetadataTypeRef?
    public var fieldMetadata = "absent"
    public var fields: [SwiftMetadataField] = []
    public var payloadCases: Int?
    public var emptyCases: Int?
    public var payloadSizeOffset: Int?
    public var fieldOffsetVector: Int?
    public var declined: [String] = []
    public var id: UInt64 { address }

    init(address: UInt64, kind: String, name: String, section: String, flags: UInt32) {
        self.address = address; self.kind = kind; self.name = name; self.section = section; self.flags = flags
    }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address"); kind = try o.requiredTerm("kind"); name = try o.requiredText("name")
        module = try o.text("module"); `private` = try o.flag("private"); section = try o.requiredTerm("section")
        flags = try o.requiredWord("flags"); unrecognizedFlags = try o.word("unrecognizedFlags")
        traits = try o.terms("traits"); accessor = try o.address("accessor")
        generic = try o.object("generic", SwiftMetadataGeneric.init)
        superclass = try o.object("superclass", SwiftMetadataTypeRef.init)
        fieldMetadata = try o.requiredTerm("fieldMetadata")
        fields = try o.list("fields") { try .init(SMObject($0)) }
        payloadCases = try o.number("payloadCases"); emptyCases = try o.number("emptyCases")
        payloadSizeOffset = try o.number("payloadSizeOffset")
        fieldOffsetVector = try o.number("fieldOffsetVector"); declined = try o.terms("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("kind", .string(kind)); b.put("name", .string(name))
        b.text("module", module); b.flag("private", `private`); b.put("section", .string(section))
        b.number("flags", Int(flags)); b.number("unrecognizedFlags", unrecognizedFlags.map(Int.init))
        b.strings("traits", traits); b.address("accessor", accessor)
        if let generic, !generic.isEmpty { b.put("generic", generic.json) }
        if let superclass { b.put("superclass", superclass.json) }
        b.put("fieldMetadata", .string(fieldMetadata)); b.list("fields", fields) { $0.json }
        b.number("payloadCases", payloadCases); b.number("emptyCases", emptyCases)
        b.number("payloadSizeOffset", payloadSizeOffset)
        b.number("fieldOffsetVector", fieldOffsetVector); b.strings("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataProtocol: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var name: String
    public var module: String?
    public var `private` = false
    public var flags: UInt32
    public var unrecognizedFlags: UInt32?
    public var classConstrained = false
    public var resilient = false
    public var special: String?
    public var associatedTypes: [String] = []
    public var requirementSignature: [SwiftMetadataRequirement] = []
    public var requirements: [SwiftMetadataProtocolRequirement] = []
    public var declined: [String] = []
    public var id: UInt64 { address }

    init(address: UInt64, name: String, flags: UInt32) { self.address = address; self.name = name; self.flags = flags }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address"); name = try o.requiredText("name"); module = try o.text("module")
        `private` = try o.flag("private"); flags = try o.requiredWord("flags")
        unrecognizedFlags = try o.word("unrecognizedFlags"); classConstrained = try o.flag("classConstrained")
        resilient = try o.flag("resilient"); special = try o.term("special")
        associatedTypes = try o.strings("associatedTypes")
        requirementSignature = try o.list("requirementSignature") { try .init(SMObject($0)) }
        requirements = try o.list("requirements") { try .init(SMObject($0)) }
        declined = try o.terms("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("name", .string(name)); b.text("module", module)
        b.flag("private", `private`); b.number("flags", Int(flags))
        b.number("unrecognizedFlags", unrecognizedFlags.map(Int.init))
        b.flag("classConstrained", classConstrained); b.flag("resilient", resilient); b.text("special", special)
        b.strings("associatedTypes", associatedTypes)
        b.list("requirementSignature", requirementSignature) { $0.json }
        b.list("requirements", requirements) { $0.json }; b.strings("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataConformance: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var type = SwiftMetadataReference()
    public var `protocol` = SwiftMetadataReference()
    public var flags: UInt32
    public var unrecognizedFlags: UInt32?
    public var traits: [String] = []
    public var conditions: [SwiftMetadataRequirement] = []
    public var globalActor: SwiftMetadataTypeRef?
    public var witnessTable: UInt64?
    public var retroactiveContext: SwiftMetadataReference?
    public var declined: [String] = []
    public var id: UInt64 { address }

    init(address: UInt64, flags: UInt32) { self.address = address; self.flags = flags }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address")
        type = try o.required("type", SwiftMetadataReference.init)
        `protocol` = try o.required("protocol", SwiftMetadataReference.init)
        flags = try o.requiredWord("flags"); unrecognizedFlags = try o.word("unrecognizedFlags")
        traits = try o.terms("traits")
        conditions = try o.list("conditions") { try .init(SMObject($0)) }
        globalActor = try o.object("globalActor", SwiftMetadataTypeRef.init)
        witnessTable = try o.address("witnessTable")
        retroactiveContext = try o.object("retroactiveContext", SwiftMetadataReference.init)
        declined = try o.terms("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("type", type.json); b.put("protocol", `protocol`.json)
        b.number("flags", Int(flags)); b.number("unrecognizedFlags", unrecognizedFlags.map(Int.init))
        b.strings("traits", traits); b.list("conditions", conditions) { $0.json }
        if let globalActor { b.put("globalActor", globalActor.json) }
        b.address("witnessTable", witnessTable)
        if let retroactiveContext { b.put("retroactiveContext", retroactiveContext.json) }
        b.strings("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataAssociatedTypes: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var conforming: SwiftMetadataTypeRef
    public var `protocol`: SwiftMetadataTypeRef
    public var types: [SwiftMetadataAssociated]
    public var id: UInt64 { address }

    init(address: UInt64, conforming: SwiftMetadataTypeRef, protocolType: SwiftMetadataTypeRef,
         types: [SwiftMetadataAssociated]) {
        self.address = address; self.conforming = conforming; `protocol` = protocolType; self.types = types
    }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address")
        conforming = try o.required("conforming", SwiftMetadataTypeRef.init)
        `protocol` = try o.required("protocol", SwiftMetadataTypeRef.init)
        types = try o.list("types") { try .init(SMObject($0)) }
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("conforming", conforming.json); b.put("protocol", `protocol`.json)
        b.put("types", .list(types) { $0.json })
        return b.json
    }
}

public struct SwiftMetadataBuiltinLayout: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var type: SwiftMetadataTypeRef
    public var size: Int
    public var alignment: Int
    public var stride: Int
    public var extraInhabitants: Int
    public var bitwiseTakable: Bool
    public var id: UInt64 { address }

    init(address: UInt64, type: SwiftMetadataTypeRef, size: Int, alignment: Int, stride: Int,
         extraInhabitants: Int, bitwiseTakable: Bool) {
        self.address = address; self.type = type; self.size = size; self.alignment = alignment
        self.stride = stride; self.extraInhabitants = extraInhabitants; self.bitwiseTakable = bitwiseTakable
    }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address"); type = try o.required("type", SwiftMetadataTypeRef.init)
        size = try o.requiredNumber("size"); alignment = try o.requiredNumber("alignment")
        stride = try o.requiredNumber("stride"); extraInhabitants = try o.requiredNumber("extraInhabitants")
        bitwiseTakable = try o.flag("bitwiseTakable")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("type", type.json); b.number("size", size)
        b.number("alignment", alignment); b.number("stride", stride)
        b.number("extraInhabitants", extraInhabitants); b.flag("bitwiseTakable", bitwiseTakable)
        return b.json
    }
}

public struct SwiftMetadataUnattachedFields: Equatable, Sendable, Identifiable {
    public var address: UInt64
    public var kind: String
    public var type: SwiftMetadataTypeRef
    public var superclass: SwiftMetadataTypeRef?
    public var fields: [SwiftMetadataField]
    public var id: UInt64 { address }

    init(address: UInt64, kind: String, type: SwiftMetadataTypeRef, superclass: SwiftMetadataTypeRef?,
         fields: [SwiftMetadataField]) {
        self.address = address; self.kind = kind; self.type = type; self.superclass = superclass; self.fields = fields
    }
    init(_ o: SMObject) throws {
        address = try o.requiredAddress("address"); kind = try o.requiredTerm("kind")
        type = try o.required("type", SwiftMetadataTypeRef.init)
        superclass = try o.object("superclass", SwiftMetadataTypeRef.init)
        fields = try o.list("fields") { try .init(SMObject($0)) }
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.address("address", address); b.put("kind", .string(kind)); b.put("type", type.json)
        if let superclass { b.put("superclass", superclass.json) }
        b.list("fields", fields) { $0.json }
        return b.json
    }
}

public struct SwiftMetadataTypeReferences: Equatable, Sendable {
    public var total = 0
    public var read = 0
    public var declined: [String: Int] = [:]

    init() {}
    init(_ o: SMObject) throws {
        total = try o.requiredNumber("total"); read = try o.requiredNumber("read"); declined = try o.counts("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.number("total", total); b.number("read", read); b.counts("declined", declined)
        return b.json
    }
}
