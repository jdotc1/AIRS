import Foundation

public struct SwiftMetadataReference: Equatable, Sendable {
    public var form: String?
    public var kind: String?
    public var address: UInt64?
    public var symbol: String?
    public var name: String?
    public var declined: String?

    init() {}
    init(declined: String) { self.declined = declined }
    init(_ o: SMObject) throws {
        form = try o.text("form"); kind = try o.text("kind"); address = try o.address("address")
        symbol = try o.text("symbol"); name = try o.text("name"); declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("form", form); b.text("kind", kind); b.address("address", address)
        b.text("symbol", symbol); b.text("name", name); b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataTypeRef: Equatable, Sendable {
    public var mangled: String?
    public var references: [SwiftMetadataReference]
    public var text: String?
    public var declined: String?

    init(mangled: String? = nil, references: [SwiftMetadataReference] = [], text: String? = nil, declined: String? = nil) {
        self.mangled = mangled; self.references = references; self.text = text; self.declined = declined
    }
    init(_ o: SMObject) throws {
        mangled = try o.text("mangled")
        references = try o.list("references") { try .init(SMObject($0)) }
        text = try o.text("text"); declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("mangled", mangled); b.list("references", references.map(\.json))
        b.text("text", text); b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataParameter: Equatable, Sendable {
    public var name: String?
    public var kind: String
    public var key: Bool

    init(name: String?, kind: String, key: Bool) { self.name = name; self.kind = kind; self.key = key }
    init(_ o: SMObject) throws { name = try o.text("name"); kind = try o.requiredText("kind"); key = try o.flag("key") }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("name", name); b.put("kind", .string(kind)); b.flag("key", key)
        return b.json
    }
}

public struct SwiftMetadataRequirement: Equatable, Sendable {
    public var kind: String?
    public var subject: SwiftMetadataTypeRef?
    public var type: SwiftMetadataTypeRef?
    public var `protocol`: SwiftMetadataReference?
    public var layout: String?
    public var protocols: [String] = []
    public var key = false
    public var pack = false
    public var value = false
    public var text: String?
    public var declined: String?

    init() {}
    init(_ o: SMObject) throws {
        kind = try o.text("kind")
        subject = try o.object("subject", SwiftMetadataTypeRef.init)
        type = try o.object("type", SwiftMetadataTypeRef.init)
        `protocol` = try o.object("protocol", SwiftMetadataReference.init)
        layout = try o.text("layout"); protocols = try o.strings("protocols")
        key = try o.flag("key"); pack = try o.flag("pack"); value = try o.flag("value")
        text = try o.text("text"); declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("kind", kind)
        if let subject { b.put("subject", subject.json) }
        if let type { b.put("type", type.json) }
        if let reference = `protocol` { b.put("protocol", reference.json) }
        b.text("layout", layout); b.strings("protocols", protocols)
        b.flag("key", key); b.flag("pack", pack); b.flag("value", value)
        b.text("text", text); b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataGeneric: Equatable, Sendable {
    public var parameters: [SwiftMetadataParameter]
    public var requirements: [SwiftMetadataRequirement]
    public var conditionalProtocols: [String]

    init(parameters: [SwiftMetadataParameter], requirements: [SwiftMetadataRequirement], conditionalProtocols: [String]) {
        self.parameters = parameters; self.requirements = requirements; self.conditionalProtocols = conditionalProtocols
    }
    init(_ o: SMObject) throws {
        parameters = try o.list("parameters") { try .init(SMObject($0)) }
        requirements = try o.list("requirements") { try .init(SMObject($0)) }
        conditionalProtocols = try o.strings("conditionalProtocols")
    }
    var isEmpty: Bool { parameters.isEmpty && requirements.isEmpty && conditionalProtocols.isEmpty }
    var json: SMJSON {
        var b = SMBuilder()
        b.list("parameters", parameters.map(\.json)); b.list("requirements", requirements.map(\.json))
        b.strings("conditionalProtocols", conditionalProtocols)
        return b.json
    }
}

public struct SwiftMetadataField: Equatable, Sendable {
    public var name: String?
    public var type: SwiftMetadataTypeRef?
    public var mutable = false
    public var `indirect` = false
    public var artificial = false
    public var declined: String?

    init() {}
    init(_ o: SMObject) throws {
        name = try o.text("name"); type = try o.object("type", SwiftMetadataTypeRef.init)
        mutable = try o.flag("mutable"); `indirect` = try o.flag("indirect"); artificial = try o.flag("artificial")
        declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("name", name)
        if let type { b.put("type", type.json) }
        b.flag("mutable", mutable); b.flag("indirect", `indirect`); b.flag("artificial", artificial)
        b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataProtocolRequirement: Equatable, Sendable {
    public var index: Int
    public var kind: String?
    public var instance = false
    public var async = false
    public var calleeAllocated = false
    public var associatedType: String?
    public var defaultType: SwiftMetadataTypeRef?
    public var `default`: UInt64?
    public var unrecognizedFlags: UInt32?
    public var declined: String?

    init(index: Int) { self.index = index }
    init(_ o: SMObject) throws {
        index = try o.requiredNumber("index"); kind = try o.text("kind")
        instance = try o.flag("instance"); async = try o.flag("async"); calleeAllocated = try o.flag("calleeAllocated")
        associatedType = try o.text("associatedType")
        defaultType = try o.object("defaultType", SwiftMetadataTypeRef.init)
        `default` = try o.address("default")
        unrecognizedFlags = try o.word("unrecognizedFlags"); declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.number("index", index); b.text("kind", kind)
        b.flag("instance", instance); b.flag("async", async); b.flag("calleeAllocated", calleeAllocated)
        b.text("associatedType", associatedType)
        if let defaultType { b.put("defaultType", defaultType.json) }
        b.address("default", `default`)
        b.number("unrecognizedFlags", unrecognizedFlags.map(Int.init)); b.text("declined", declined)
        return b.json
    }
}

public struct SwiftMetadataAssociated: Equatable, Sendable {
    public var name: String?
    public var type: SwiftMetadataTypeRef
    public var declined: String?

    init(name: String?, type: SwiftMetadataTypeRef, declined: String?) {
        self.name = name; self.type = type; self.declined = declined
    }
    init(_ o: SMObject) throws {
        name = try o.text("name"); type = try o.required("type", SwiftMetadataTypeRef.init)
        declined = try o.text("declined")
    }
    var json: SMJSON {
        var b = SMBuilder()
        b.text("name", name); b.put("type", type.json); b.text("declined", declined)
        return b.json
    }
}
