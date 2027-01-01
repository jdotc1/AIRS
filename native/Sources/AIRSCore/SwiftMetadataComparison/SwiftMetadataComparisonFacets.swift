import Foundation

/// A string as the contract sees it: its UTF-8 bytes. Swift's own `==` and `<` join two spellings of one character.
struct SMBytes: Hashable, Comparable, Sendable {
    let string: String
    init(_ string: String) { self.string = string }

    /// `hasPrefix`, `hasSuffix` and `==` of `String` read a name by its characters, not by its bytes.
    static func same(_ name: String, _ other: String) -> Bool { name.utf8.elementsEqual(other.utf8) }
    static func begins(_ name: String, _ prefix: String) -> Bool { name.utf8.starts(with: prefix.utf8) }
    static func ends(_ name: String, _ suffix: String) -> Bool {
        name.utf8.reversed().starts(with: suffix.utf8.reversed())
    }
    /// A name to look up in a table of ASCII names: one that is not ASCII is in no such table, although a few
    /// characters are equal to an ASCII one (the Kelvin sign to K).
    static func ascii(_ name: String) -> String { name.utf8.allSatisfy { $0 < 0x80 } ? name : "" }
    /// Without the underscores in front.
    static func bare(_ name: String) -> String { String(decoding: name.utf8.drop { $0 == 0x5f }, as: UTF8.self) }

    static func == (lhs: SMBytes, rhs: SMBytes) -> Bool { lhs.string.utf8.elementsEqual(rhs.string.utf8) }
    static func < (lhs: SMBytes, rhs: SMBytes) -> Bool { lhs.string.utf8.lexicographicallyPrecedes(rhs.string.utf8) }
    func hash(into hasher: inout Hasher) {
        var copy = string
        copy.withUTF8 { hasher.combine(bytes: UnsafeRawBufferPointer($0)) }
        hasher.combine(UInt8(0xff)) // never part of UTF-8
    }
}

/// The facets of §5.1 to §5.4: a value, or the reason why there is none to compare.
enum SMFacetState {
    typealias Value = SwiftMetadataComparison.Value

    case value(Value?)
    case gap(String)

    static func string(_ text: String?) -> SMFacetState { .value(text.map(Value.string)) }
    static func number(_ number: Int?) -> SMFacetState { .value(number.map(Value.integer)) }
    static func flag(_ flag: Bool) -> SMFacetState { .value(.bool(flag)) }
    static func list(_ list: [String]) -> SMFacetState { .value(list.isEmpty ? nil : .list(list)) }
}

struct SMFacet {
    let name: String
    let state: SMFacetState
    init(_ name: String, _ state: SMFacetState) { self.name = name; self.state = state }
}

enum SMFacets {
    static func type(_ type: SwiftMetadataType) -> [SMFacet] {
        let shape = declined(type.declined, "generic", "trailing")
        func shaped(_ state: () -> SMFacetState) -> SMFacetState { shape.map(SMFacetState.gap) ?? state() }
        let kept = ["actor", "defaultActor", "noncopyable", "nonescapable"]
        let isEnum = type.kind == "enum"
        return [
            SMFacet("flags", flags(type.unrecognizedFlags)),
            SMFacet("kind", .string(type.kind)),
            SMFacet("private", .flag(type.private)),
            SMFacet("traits", shaped { .list(type.traits.filter(kept.contains)) }),
            SMFacet("parameters", shaped { .list(parameters(type.generic?.parameters ?? [])) }),
            SMFacet("requirements", shaped { requirements(type.generic?.requirements ?? []) }),
            SMFacet("conditionalProtocols", shaped { .list(type.generic?.conditionalProtocols ?? []) }),
            SMFacet("superclass", type.superclass.map(text) ?? .value(nil)),
            SMFacet("payloadCases", .number(isEnum ? type.payloadCases : nil)),
            SMFacet("emptyCases", .number(isEnum ? type.emptyCases : nil))
        ]
    }

    static func `protocol`(_ item: SwiftMetadataProtocol) -> [SMFacet] {
        func part(_ parts: String..., state: () -> SMFacetState) -> SMFacetState {
            item.declined.first { holds($0, parts) }.map(SMFacetState.gap) ?? state()
        }
        return [
            SMFacet("flags", flags(item.unrecognizedFlags)),
            SMFacet("private", .flag(item.private)),
            SMFacet("classConstrained", .flag(item.classConstrained)),
            SMFacet("resilient", .flag(item.resilient)),
            SMFacet("special", .string(item.special)),
            SMFacet("requirementSignature", part("requirementSignature") { requirements(item.requirementSignature) }),
            SMFacet("requirements", part("requirementSignature", "requirements") {
                protocolRequirements(item.requirements)
            }),
            SMFacet("associatedTypes", part("requirementSignature", "requirements", "associatedTypes") {
                .list(item.associatedTypes)
            })
        ]
    }

    static func conformance(_ item: SwiftMetadataConformance) -> [SMFacet] {
        func part(_ parts: String..., state: () -> SMFacetState) -> SMFacetState {
            item.declined.first { holds($0, parts) }.map(SMFacetState.gap) ?? state()
        }
        let kept = ["retroactive", "conformanceOfProtocol"]
        return [
            SMFacet("flags", flags(item.unrecognizedFlags)),
            SMFacet("traits", .list(item.traits.filter(kept.contains))),
            SMFacet("conditions", part("trailing", "conditions") { requirements(item.conditions) }),
            SMFacet("globalActor", part("trailing", "conditions", "witnesses", "globalActor") {
                item.globalActor.map(text) ?? .value(nil)
            }),
            SMFacet("retroactiveContext", part("trailing") {
                guard let context = item.retroactiveContext else { return .value(nil) }
                guard let label = label(context) else { return .gap(context.declined ?? "noName") }
                return .string(label)
            })
        ]
    }

    static func associated(_ entry: SwiftMetadataAssociated) -> [SMFacet] { [SMFacet("type", text(entry.type))] }

    static func layout(_ layout: SwiftMetadataBuiltinLayout) -> [SMFacet] {
        [SMFacet("size", .number(layout.size)), SMFacet("alignment", .number(layout.alignment)),
         SMFacet("stride", .number(layout.stride)),
         SMFacet("extraInhabitants", .number(layout.extraInhabitants)),
         SMFacet("bitwiseTakable", .flag(layout.bitwiseTakable))]
    }

    static func label(_ reference: SwiftMetadataReference) -> String? { reference.name ?? reference.symbol }

    static func text(_ reference: SwiftMetadataTypeRef) -> SMFacetState {
        reference.text.map { .value(.string($0)) } ?? .gap(reference.declined ?? "noText")
    }

    private static func flags(_ unrecognized: UInt32?) -> SMFacetState {
        unrecognized == nil ? .value(nil) : .gap("unrecognizedFlags")
    }

    /// "Declined P": the first string of the list whose part is one of these.
    private static func declined(_ list: [String], _ parts: String...) -> String? { list.first { holds($0, parts) } }

    private static func holds(_ declined: String, _ parts: [String]) -> Bool {
        let part = declined.utf8.prefix { $0 != UInt8(ascii: ":") }
        return parts.contains { part.elementsEqual($0.utf8) }
    }

    private static func parameters(_ parameters: [SwiftMetadataParameter]) -> [String] {
        parameters.enumerated().map { position, parameter in
            let prefix = parameter.kind == "pack" ? "each " : parameter.kind == "value" ? "let " : ""
            return prefix + (parameter.name ?? "#\(position)")
        }
    }

    private static func requirements(_ list: [SwiftMetadataRequirement]) -> SMFacetState {
        var texts: [String] = []
        texts.reserveCapacity(list.count)
        for requirement in list {
            guard let text = requirement.text else {
                return .gap(requirement.declined ?? requirement.subject?.declined ?? requirement.type?.declined
                    ?? requirement.protocol?.declined ?? "noText")
            }
            texts.append(text)
        }
        return .list(texts)
    }

    private static func protocolRequirements(_ list: [SwiftMetadataProtocolRequirement]) -> SMFacetState {
        var strings: [String] = []
        strings.reserveCapacity(list.count)
        for requirement in list {
            let untyped = requirement.defaultType.map { $0.text == nil } ?? false
            if requirement.declined != nil || requirement.unrecognizedFlags != nil || untyped {
                return .gap(requirement.declined
                    ?? (requirement.unrecognizedFlags != nil ? "unrecognizedFlags" : nil)
                    ?? requirement.defaultType?.declined ?? "noText")
            }
            var words: [String] = []
            if let kind = requirement.kind { words.append(kind) }
            if requirement.instance { words.append("instance") }
            if requirement.async { words.append("async") }
            if requirement.calleeAllocated { words.append("calleeAllocated") }
            if let name = requirement.associatedType { words.append(name) }
            if let text = requirement.defaultType?.text { words.append("= " + text) }
            if requirement.default != nil { words.append("default") }
            strings.append(words.joined(separator: " "))
        }
        return .list(strings)
    }
}
