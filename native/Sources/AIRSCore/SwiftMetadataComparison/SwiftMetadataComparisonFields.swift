import Foundation

/// The fields of §6.
enum SMFields {
    struct Result {
        var changes: [SwiftMetadataComparison.Change] = []
        var gaps: [SwiftMetadataComparison.Gap] = []
        var fields: [SwiftMetadataComparison.Field] = []
    }

    static func isImported(_ name: String) -> Bool { name.utf8.starts(with: "__C.".utf8) }

    /// An image never records the fields of an imported enum or class. It does record those of an imported struct.
    static func neverHasFields(_ type: SwiftMetadataType) -> Bool {
        type.fieldMetadata == "absent" && type.kind != "struct" && isImported(type.name)
    }

    /// Why a field has no text, or nil when it has one.
    static func gap(_ field: SwiftMetadataField, kind: String) -> String? {
        if let reason = field.declined { return reason }
        if let type = field.type { return type.text == nil ? type.declined ?? "noText" : nil }
        // Only a case can be without a type.
        return kind == "enum" ? nil : "noText"
    }

    /// The text of a field that has no gap.
    static func text(_ field: SwiftMetadataField, kind: String, name: String) -> String {
        var result = field.artificial ? "artificial " : ""
        if kind == "enum" {
            if field.indirect { result += "indirect " }
            result += "case " + name
            if let type = field.type?.text { result += "(" + type + ")" }
        } else {
            result += (field.mutable ? "var " : "let ") + name + ": " + (field.type?.text ?? "")
        }
        return result
    }

    static func compare(_ before: SwiftMetadataType, _ after: SwiftMetadataType,
                        bothHaveFieldSection: Bool) throws -> Result {
        var result = Result()
        guard before.fieldMetadata == "read", after.fieldMetadata == "read" else {
            if bothHaveFieldSection, neverHasFields(before), neverHasFields(after) { return result }
            result.gaps.append(.init(facet: "fields",
                                     before: before.fieldMetadata == "read" ? nil : before.fieldMetadata,
                                     after: after.fieldMetadata == "read" ? nil : after.fieldMetadata))
            return result
        }
        if let old = try positions(before.fields), let new = try positions(after.fields) {
            try byName(before, after, old, new, into: &result)
        } else {
            try byPosition(before, after, into: &result)
        }
        return result
    }

    /// Where each name stands, when fields can be matched by name.
    private static func positions(_ fields: [SwiftMetadataField]) throws -> [SMBytes: Int]? {
        var result = [SMBytes: Int](minimumCapacity: fields.count)
        for (position, field) in fields.enumerated() {
            if position & 0xff == 0 { try Task.checkCancellation() }
            guard let name = field.name, field.declined == nil,
                  result.updateValue(position, forKey: SMBytes(name)) == nil else { return nil }
        }
        return result
    }

    private static func byName(_ before: SwiftMetadataType, _ after: SwiftMetadataType,
                               _ old: [SMBytes: Int], _ new: [SMBytes: Int], into result: inout Result) throws {
        var entries: [(key: SMBytes, field: SwiftMetadataComparison.Field)] = []
        func entry(_ name: String, _ disposition: SwiftMetadataComparison.Disposition,
                   _ first: SwiftMetadataField?, _ second: SwiftMetadataField?) {
            let gapBefore = first.flatMap { gap($0, kind: before.kind) }
            let gapAfter = second.flatMap { gap($0, kind: after.kind) }
            let oldText = gapBefore == nil ? first.map { text($0, kind: before.kind, name: name) } : nil
            let newText = gapAfter == nil ? second.map { text($0, kind: after.kind, name: name) } : nil
            if disposition == .changed, gapBefore == nil, gapAfter == nil,
               SMBytes(oldText ?? "") == SMBytes(newText ?? "") { return }
            let found = disposition == .changed && (gapBefore != nil || gapAfter != nil) ? .notCompared : disposition
            entries.append((SMBytes(name), .init(name: name, disposition: found, before: oldText, after: newText,
                                                 gapBefore: gapBefore, gapAfter: gapAfter)))
        }
        for (position, field) in before.fields.enumerated() {
            if position & 0xff == 0 { try Task.checkCancellation() }
            let name = field.name ?? "_"
            if let other = new[SMBytes(name)] {
                entry(name, .changed, field, after.fields[other])
            } else {
                entry(name, .removed, field, nil)
            }
        }
        for (position, field) in after.fields.enumerated() {
            if position & 0xff == 0 { try Task.checkCancellation() }
            let name = field.name ?? "_"
            if old[SMBytes(name)] == nil { entry(name, .added, nil, field) }
        }
        result.fields = entries.sorted { $0.key < $1.key }.map(\.field)

        // The order of the names that both sides have; in an enum a case that moved between the groups is left out.
        let enums = before.kind == "enum" && after.kind == "enum"
        let payloadBefore = before.payloadCases ?? 0, payloadAfter = after.payloadCases ?? 0
        func order(_ type: SwiftMetadataType) -> [String] {
            var payload: [String] = [], others: [String] = []
            for field in type.fields {
                guard let name = field.name, let first = old[SMBytes(name)], let second = new[SMBytes(name)] else {
                    continue
                }
                if !enums { others.append(name); continue }
                let carried = first < payloadBefore
                guard carried == (second < payloadAfter) else { continue }
                if carried { payload.append(name) } else { others.append(name) }
            }
            return payload + others
        }
        let first = SMFacetState.list(order(before)), second = SMFacetState.list(order(after))
        if case .value(let a) = first, case .value(let b) = second, a != b {
            result.changes.append(.init(facet: "fieldOrder", before: a, after: b))
        }
    }

    private static func byPosition(_ before: SwiftMetadataType, _ after: SwiftMetadataType,
                                   into result: inout Result) throws {
        let namelessBefore = before.fields.contains { $0.name == nil }
        let namelessAfter = after.fields.contains { $0.name == nil }
        let nameless = namelessBefore || namelessAfter
        if nameless {
            result.gaps.append(.init(facet: "fieldNames", before: namelessBefore ? "noName" : nil,
                                     after: namelessAfter ? "noName" : nil))
        }
        func list(_ type: SwiftMetadataType) throws -> SMFacetState {
            var texts: [String] = []
            texts.reserveCapacity(type.fields.count)
            for (position, field) in type.fields.enumerated() {
                if position & 0xff == 0 { try Task.checkCancellation() }
                if let reason = gap(field, kind: type.kind) { return .gap(reason) }
                texts.append(text(field, kind: type.kind, name: nameless ? "_" : field.name ?? "_"))
            }
            return .list(texts)
        }
        SwiftMetadataComparer.compare("fieldList", try list(before), try list(after),
                                      changes: &result.changes, gaps: &result.gaps)
    }
}
