import Foundation

public struct SwiftMetadataDocument: Equatable, Sendable {
    public static let kind = "airs.swift-metadata"
    public static let schemaVersion = 1
    public static let model = "swift-runtime-metadata-v1"
    public static let pointerModel = "swift-metadata-pointer-v1"
    static let maximumBytes = 268_435_456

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

    init(image: SwiftMetadataImageInfo) { self.image = image }

    var json: SMJSON {
        .object([
            "kind": .string(Self.kind), "schemaVersion": .integer(UInt64(Self.schemaVersion)),
            "model": .string(Self.model), "pointerModel": .string(Self.pointerModel), "image": image.json,
            "sections": .array(sections.map(\.json)),
            "uninterpretedSections": .array(uninterpretedSections.map(SMJSON.string)),
            "types": .array(types.map(\.json)), "protocols": .array(protocols.map(\.json)),
            "conformances": .array(conformances.map(\.json)),
            "associatedTypes": .array(associatedTypes.map(\.json)),
            "builtinLayouts": .array(builtinLayouts.map(\.json)),
            "unattachedFields": .array(unattachedFields.map(\.json)),
            "typeReferences": typeReferences.json
        ])
    }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// No declined record, part, name or unrecognized flag anywhere.
    public var isComplete: Bool {
        func complete(_ value: SMJSON) -> Bool {
            switch value {
            case .object(let values):
                values["declined"] == nil && values["unrecognizedFlags"] == nil && values.values.allSatisfy(complete)
            case .array(let values): values.allSatisfy(complete)
            case .string, .integer, .bool: true
            }
        }
        // A type's field descriptor carries its reason in `fieldMetadata` alone.
        return complete(json) && !types.contains { $0.fieldMetadata.hasPrefix("declined:") }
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
        document.sections = try o.list("sections") { try .init(SMObject($0)) }
        document.uninterpretedSections = try o.strings("uninterpretedSections")
        document.types = try o.list("types") { try .init(SMObject($0)) }
        document.protocols = try o.list("protocols") { try .init(SMObject($0)) }
        document.conformances = try o.list("conformances") { try .init(SMObject($0)) }
        document.associatedTypes = try o.list("associatedTypes") { try .init(SMObject($0)) }
        document.builtinLayouts = try o.list("builtinLayouts") { try .init(SMObject($0)) }
        document.unattachedFields = try o.list("unattachedFields") { try .init(SMObject($0)) }
        document.typeReferences = try o.required("typeReferences", SwiftMetadataTypeReferences.init)
        guard document.countsAgree, document.canonicalData() == data else { throw SMJSON.invalid() }
        return document
    }

    /// The counts of §13.6 against the lists they describe.
    private var countsAgree: Bool {
        guard typeReferences == Self.count(writtenTypeReferences) else { return false }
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
        return types.allSatisfy { present.contains($0.section) }
            && (protocols.isEmpty || present.contains("__swift5_protos"))
            && (conformances.isEmpty || present.contains("__swift5_proto"))
            && (associatedTypes.isEmpty || present.contains("__swift5_assocty"))
            && (builtinLayouts.isEmpty || present.contains("__swift5_builtin"))
            && (unattachedFields.isEmpty || present.contains("__swift5_fieldmd"))
    }
}
