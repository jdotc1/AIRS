import Foundation

public struct SwiftMetadataDocument: Equatable, Sendable {
    public static let kind = "airs.swift-metadata"
    public static let schemaVersion = 1
    public static let model = AnalysisModels.swiftMetadata
    /// `model` and the models before it, of which it only adds keys: a saved document of each still opens.
    public static let readableModels = ["swift-runtime-metadata-v1", model]
    public static let pointerModel = "swift-metadata-pointer-v1"
    public static let maximumBytes = 268_435_456

    /// The model the document states.
    public var model = Self.model
    public var image: SwiftMetadataImageInfo
    public var sections: [SwiftMetadataSection] = []
    public var uninterpretedSections: [String] = []
    public var types: [SwiftMetadataType] = []
    public var protocols: [SwiftMetadataProtocol] = []
    public var conformances: [SwiftMetadataConformance] = []
    public var associatedTypes: [SwiftMetadataAssociatedTypes] = []
    public var builtinLayouts: [SwiftMetadataBuiltinLayout] = []
    public var unattachedFields: [SwiftMetadataUnattachedFields] = []
    public var typeReferences = SwiftMetadataTypeReferences()
    public var contexts: [SwiftMetadataContext] = []
    public var contextsDeclined: String?
    public var declinedAtDeclined: String?

    init(image: SwiftMetadataImageInfo) { self.image = image }

    var json: SMJSON {
        var fields: [String: SMJSON] = [
            "kind": .string(Self.kind), "schemaVersion": .integer(UInt64(Self.schemaVersion)),
            "model": .string(model), "pointerModel": .string(Self.pointerModel), "image": image.json,
            "sections": .list(sections) { $0.json },
            "uninterpretedSections": .list(uninterpretedSections) { .string($0) },
            "types": .list(types) { $0.json }, "protocols": .list(protocols) { $0.json },
            "conformances": .list(conformances) { $0.json },
            "associatedTypes": .list(associatedTypes) { $0.json },
            "builtinLayouts": .list(builtinLayouts) { $0.json },
            "unattachedFields": .list(unattachedFields) { $0.json },
            "typeReferences": typeReferences.json
        ]
        if model == Self.model {
            fields["contexts"] = .list(contexts) { $0.json }
            if let contextsDeclined { fields["contextsDeclined"] = .string(contextsDeclined) }
            if let declinedAtDeclined { fields["declinedAtDeclined"] = .string(declinedAtDeclined) }
        }
        return .object(fields)
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// No declined record, part, name or unrecognized flag anywhere.
    public var isComplete: Bool {
        // A type's field descriptor carries its reason in `fieldMetadata` alone.
        json.isFree(of: ["declined", "unrecognizedFlags", "contextsDeclined", "declinedAtDeclined"]) && !types.contains { $0.fieldMetadata.hasPrefix("declined:") }
    }

    /// Every typeRef, once for each time it is written.
    var writtenTypeReferences: [SwiftMetadataTypeRef] {
        var found: [SwiftMetadataTypeRef] = []
        func add(_ requirements: [SwiftMetadataRequirement]) {
            for requirement in requirements { found += [requirement.subject, requirement.type].compactMap { $0 } }
        }
        for type in types {
            add(type.generic?.requirements ?? [])
            if let superclass = type.superclass { found.append(superclass) }
            found += type.fields.compactMap(\.type)
        }
        for item in protocols {
            add(item.requirementSignature)
            found += item.requirements.compactMap(\.defaultType)
        }
        for item in conformances {
            add(item.conditions)
            if let actor = item.globalActor { found.append(actor) }
        }
        for item in associatedTypes {
            found += [item.conforming, item.protocol]
            found += item.types.map(\.type)
        }
        found += builtinLayouts.map(\.type)
        for item in unattachedFields {
            found.append(item.type)
            if let superclass = item.superclass { found.append(superclass) }
            found += item.fields.compactMap(\.type)
        }
        return found
    }

    static func count(_ references: [SwiftMetadataTypeRef]) -> SwiftMetadataTypeReferences {
        var result = SwiftMetadataTypeReferences()
        for reference in references {
            result.total += 1
            if let reason = reference.declined { result.declined[reason, default: 0] += 1 } else { result.read += 1 }
        }
        return result
    }

    public static func decode(_ data: Data) throws -> SwiftMetadataDocument {
        guard data.count <= maximumBytes else { throw SwiftMetadataRefusal(code: "documentLimit") }
        var parser = SMJSON.Parser(Array(data))
        let o = try SMObject(parser.value())
        var document = SwiftMetadataDocument(image: try o.required("image", SwiftMetadataImageInfo.init))
        let model = try o.requiredTerm("model")
        guard readableModels.contains(model) else { throw SMJSON.invalid() }
        document.model = model
        if model == Self.model {
            guard o["contexts"] != nil else { throw SMJSON.invalid() }
            document.contexts = try o.list("contexts") { try .init(SMObject($0)) }
            document.contextsDeclined = try o.term("contextsDeclined")
            document.declinedAtDeclined = try o.term("declinedAtDeclined")
        }
        document.sections = try o.list("sections") { try .init(SMObject($0)) }
        document.uninterpretedSections = try o.strings("uninterpretedSections")
        document.types = try o.list("types") { try .init(SMObject($0)) }
        document.protocols = try o.list("protocols") { try .init(SMObject($0)) }
        document.conformances = try o.list("conformances") { try .init(SMObject($0)) }
        document.associatedTypes = try o.list("associatedTypes") { try .init(SMObject($0)) }
        document.builtinLayouts = try o.list("builtinLayouts") { try .init(SMObject($0)) }
        document.unattachedFields = try o.list("unattachedFields") { try .init(SMObject($0)) }
        document.typeReferences = try o.required("typeReferences", SwiftMetadataTypeReferences.init)
        // The writer leaves the keys of a later model out, so one in an older document fails the comparison.
        guard document.countsAgree, document.isOrdered,
              model == Self.model || document.sections.allSatisfy({ $0.declinedAt.isEmpty })
                && document.types.allSatisfy({ $0.payloadSizeOffset == nil }),
              document.types.allSatisfy({ ["struct", "enum", "class"].contains($0.kind) }),
              document.canonicalData() == data else { throw SMJSON.invalid() }
        return document
    }

    /// Records are listed by address (§12.1), and each descriptor once.
    private var isOrdered: Bool {
        func rises(_ addresses: [UInt64], strictly: Bool) -> Bool {
            zip(addresses, addresses.dropFirst()).allSatisfy { strictly ? $0 < $1 : $0 <= $1 }
        }
        return rises(types.map(\.address), strictly: true) && rises(protocols.map(\.address), strictly: true)
            && rises(contexts.map(\.address), strictly: true)
            && rises(conformances.map(\.address), strictly: true)
            && rises(associatedTypes.map(\.address), strictly: false)
            && rises(builtinLayouts.map(\.address), strictly: false)
            && rises(unattachedFields.map(\.address), strictly: false)
    }

    /// The counts of §13.6 against the lists they describe.
    private var countsAgree: Bool {
        let references = writtenTypeReferences
        guard references.allSatisfy({ ($0.text == nil) != ($0.declined == nil) }),
              typeReferences == Self.count(references) else { return false }
        // Only the first section of each name is read.
        let present = Set(sections.map(\.name))
        guard present.count == sections.count else { return false }
        for section in sections {
            var total = section.read
            for count in section.declined.values {
                let (sum, overflow) = total.addingReportingOverflow(count)
                if overflow { return false }
                total = sum
            }
            guard total == section.records else { return false }
            let listed: Int? = switch section.name {
            case "__swift5_types", "__swift5_types2": types.count { $0.section == section.name }
            case "__swift5_protos": protocols.count
            case "__swift5_proto": conformances.count
            case "__swift5_assocty": associatedTypes.count
            case "__swift5_builtin": builtinLayouts.count
            default: nil
            }
            if let listed, listed != section.read { return false }
        }
        // A list without its section cannot have come from an image.
        return types.allSatisfy {
            ["__swift5_types", "__swift5_types2"].contains($0.section) && present.contains($0.section)
        }
            && (protocols.isEmpty || present.contains("__swift5_protos"))
            && (conformances.isEmpty || present.contains("__swift5_proto"))
            && (associatedTypes.isEmpty || present.contains("__swift5_assocty"))
            && (builtinLayouts.isEmpty || present.contains("__swift5_builtin"))
            && (unattachedFields.isEmpty || present.contains("__swift5_fieldmd"))
    }
}
