import Foundation

/// Matching (§4), the rows of pairs (§5, §6) and their accounting and limits (§7).
struct SwiftMetadataComparer {
    typealias Comparison = SwiftMetadataComparison
    typealias Item = SwiftMetadataComparison.Item

    let before: SwiftMetadataDocument
    let after: SwiftMetadataDocument
    /// Whether the reflection metadata of each side is whole (§3).
    private let whole: (before: Bool, after: Bool)
    var rows: [Comparison.Row] = []
    var totals = Comparison.Totals()
    var unkeyedBefore: [Item: Int] = [:]
    var unkeyedAfter: [Item: Int] = [:]
    private var items = 0
    private var stringBytes = 0
    private var steps = 0

    init(before: SwiftMetadataDocument, after: SwiftMetadataDocument) {
        self.before = before
        self.after = after
        whole = (Self.hasWholeReflection(before), Self.hasWholeReflection(after))
    }

    mutating func run() throws {
        try types()
        try simple(.protocol, before.protocols, after.protocols, key: { [$0.name] }, facets: SMFacets.protocol)
        try simple(.conformance, before.conformances, after.conformances, key: {
            guard let type = SMFacets.label($0.type), let kind = SMFacets.label($0.protocol) else { return nil }
            return [type, kind]
        }, facets: SMFacets.conformance)
        try associatedTypes()
        try simple(.layout, before.builtinLayouts, after.builtinLayouts, key: { $0.type.text.map { [$0] } },
                   facets: SMFacets.layout)
    }

    // MARK: Sides

    /// Complete for an item (§3), leaving aside the imported types.
    private func isComplete(_ document: SwiftMetadataDocument, whole: Bool, _ item: Item, unkeyed: Int) -> Bool {
        if unkeyed > 0 { return false }
        if (item == .associatedType || item == .layout) && !whole { return false }
        for name in item.sections {
            if document.sections.contains(where: { $0.name == name && $0.declined.values.contains { $0 > 0 } }) {
                return false
            }
            let suffix = ("," + name).utf8.reversed()
            if document.uninterpretedSections.contains(where: { $0.utf8.reversed().starts(with: suffix) }) {
                return false
            }
        }
        return true
    }

    private static func hasFieldSection(_ document: SwiftMetadataDocument) -> Bool {
        document.sections.contains { $0.name == "__swift5_fieldmd" }
    }

    /// Reflection metadata is left out module by module. A type that always has a field description, and
    /// has none, shows that its module is without it.
    private static func hasWholeReflection(_ document: SwiftMetadataDocument) -> Bool {
        hasFieldSection(document) && !document.types.contains {
            $0.fieldMetadata == "absent" && ($0.kind != "enum" || $0.payloadCases ?? 0 > 0) && !SMFields.isImported($0.name)
        }
    }

    func side(isBefore: Bool) -> Comparison.Side {
        let document = isBefore ? before : after, unkeyed = isBefore ? unkeyedBefore : unkeyedAfter
        var sections = document.sections  // shown with the keys of v1
        for index in sections.indices { sections[index].declinedAt = [:] }
        return Comparison.Side(metadataModel: document.model, image: document.image, sections: sections,
                               complete: Item.allCases.filter {
                                   isComplete(document, whole: isBefore ? whole.before : whole.after, $0,
                                              unkeyed: unkeyed[$0] ?? 0)
                               },
                               unattachedFields: document.unattachedFields.count)
    }

    // MARK: Items

    private struct Key: Hashable, Comparable {
        let parts: [SMBytes]
        static func < (lhs: Key, rhs: Key) -> Bool { lhs.parts.lexicographicallyPrecedes(rhs.parts) }
    }

    /// An item whose key and facets come from the entry alone.
    private mutating func simple<Entry>(_ item: Item, _ old: [Entry], _ new: [Entry], key: (Entry) -> [String]?,
                                        facets: (Entry) -> [SMFacet]) throws {
        func keys(_ entries: [Entry]) throws -> [Key?] {
            try entries.enumerated().map { position, entry in
                if position & 0xff == 0 { try Task.checkCancellation() }
                return key(entry).map { Key(parts: $0.map(SMBytes.init)) }
            }
        }
        try match(item, try keys(old), try keys(new), parts: { $0.parts.map(\.string) },
                  isImported: { _ in false },
                  content: { isBefore, index in Self.content(facets(isBefore ? old[index] : new[index])) },
                  pair: { first, second, row in
                      Self.compare(facets(old[first]), facets(new[second]), into: &row)
                  })
    }

    private mutating func types() throws {
        let old = before.types, new = after.types
        let sections = Self.hasFieldSection(before) && Self.hasFieldSection(after)
        // The keys with an item that has fields to compare, or could have some.
        var described = Set<SMBytes>()
        for type in old where !SMFields.neverHasFields(type) { described.insert(SMBytes(type.name)) }
        for type in new where !SMFields.neverHasFields(type) { described.insert(SMBytes(type.name)) }
        try match(.type, old.map { Key(parts: [SMBytes($0.name)]) }, new.map { Key(parts: [SMBytes($0.name)]) },
                  parts: { $0.parts.map(\.string) },
                  isImported: { SMFields.isImported($0.parts[0].string) },
                  content: { isBefore, index in
                      let type = isBefore ? old[index] : new[index]
                      guard var content = Self.content(SMFacets.type(type)) else { return nil }
                      if type.fieldMetadata != "read" {
                          return sections && !described.contains(SMBytes(type.name)) ? content : nil
                      }
                      Self.append(type.fields.count, to: &content)
                      for field in type.fields {
                          guard let name = field.name, SMFields.gap(field, kind: type.kind) == nil else { return nil }
                          Self.append(SMFields.text(field, kind: type.kind, name: name), to: &content)
                      }
                      return content
                  },
                  pair: { first, second, row in
                      Self.compare(SMFacets.type(old[first]), SMFacets.type(new[second]), into: &row)
                      let fields = try SMFields.compare(old[first], new[second], bothHaveFieldSection: sections)
                      row.changes += fields.changes
                      row.gaps += fields.gaps
                      row.fields = fields.fields
                  })
    }

    /// One item for each entry inside a record. The texts of a record are shared by all its entries, so each
    /// is looked at once and stands in the keys as its place in byte order.
    private mutating func associatedTypes() throws {
        struct Associated: Hashable, Comparable {
            let conforming: Int, kind: Int
            let name: SMBytes
            static func < (lhs: Associated, rhs: Associated) -> Bool {
                if lhs.conforming != rhs.conforming { return lhs.conforming < rhs.conforming }
                if lhs.kind != rhs.kind { return lhs.kind < rhs.kind }
                return lhs.name < rhs.name
            }
        }
        var texts = Set<SMBytes>()
        for record in before.associatedTypes + after.associatedTypes {
            try step()
            if let text = record.conforming.text { texts.insert(SMBytes(text)) }
            if let text = record.protocol.text { texts.insert(SMBytes(text)) }
        }
        let ordered = texts.sorted()
        var place = [SMBytes: Int](minimumCapacity: ordered.count)
        for (position, text) in ordered.enumerated() { place[text] = position }

        func flatten(_ document: SwiftMetadataDocument) throws -> ([SwiftMetadataAssociated], [Associated?]) {
            var entries: [SwiftMetadataAssociated] = []
            var keys: [Associated?] = []
            for record in document.associatedTypes {
                try Task.checkCancellation()
                let conforming = record.conforming.text.flatMap { place[SMBytes($0)] }
                let kind = record.protocol.text.flatMap { place[SMBytes($0)] }
                for entry in record.types {
                    entries.append(entry)
                    if let conforming, let kind, let name = entry.name {
                        keys.append(Associated(conforming: conforming, kind: kind, name: SMBytes(name)))
                    } else {
                        keys.append(nil)
                    }
                }
            }
            return (entries, keys)
        }
        let (old, oldKeys) = try flatten(before)
        let (new, newKeys) = try flatten(after)
        try match(.associatedType, oldKeys, newKeys,
                  parts: { [ordered[$0.conforming].string, ordered[$0.kind].string, $0.name.string] },
                  isImported: { _ in false },
                  content: { isBefore, index in Self.content(SMFacets.associated(isBefore ? old[index] : new[index])) },
                  pair: { first, second, row in
                      Self.compare(SMFacets.associated(old[first]), SMFacets.associated(new[second]), into: &row)
                  })
    }

    // MARK: Matching

    /// `content` is nil for an item with a gap. `pair` fills the changes, gaps and fields of a row.
    private mutating func match<K: Hashable & Comparable>(
        _ item: Item, _ old: [K?], _ new: [K?], parts: (K) -> [String], isImported: (K) -> Bool,
        content: (_ isBefore: Bool, _ index: Int) -> [UInt8]?,
        pair: (_ before: Int, _ after: Int, _ row: inout Comparison.Row) throws -> Void) throws {
        var total = Comparison.Total()
        total.before = old.count
        total.after = new.count
        var groups: [K: (before: [Int], after: [Int])] = [:]
        for (index, key) in old.enumerated() {
            try step()
            if let key { groups[key, default: ([], [])].before.append(index) } else { total.unkeyedBefore += 1 }
        }
        for (index, key) in new.enumerated() {
            try step()
            if let key { groups[key, default: ([], [])].after.append(index) } else { total.unkeyedAfter += 1 }
        }
        unkeyedBefore[item] = total.unkeyedBefore
        unkeyedAfter[item] = total.unkeyedAfter
        let completeBefore = isComplete(before, whole: whole.before, item, unkeyed: total.unkeyedBefore)
        let completeAfter = isComplete(after, whole: whole.after, item, unkeyed: total.unkeyedAfter)

        for key in groups.keys.sorted() {
            try step()
            guard let group = groups[key] else { continue }
            let (b, a) = (group.before.count, group.after.count)
            func row(_ disposition: Comparison.Disposition) -> Comparison.Row {
                Comparison.Row(item: item, key: parts(key), disposition: disposition, before: b, after: a)
            }
            if b == 1 && a == 1 {
                var found = row(.notCompared)
                try pair(group.before[0], group.after[0], &found)
                if !found.changes.isEmpty || found.fields.contains(where: { $0.disposition != .notCompared }) {
                    total.changed += 1
                    try add(found.replacing(.changed))
                } else if !found.gaps.isEmpty || !found.fields.isEmpty {
                    total.notCompared += 1
                    try add(found)
                } else {
                    total.unchanged += 1
                }
            } else if a == 0 {
                if completeAfter && (whole.after || !isImported(key)) {
                    total.removed += b
                    try add(row(.removed))
                } else {
                    total.unobservedBefore += b
                    try add(row(.unobserved))
                }
            } else if b == 0 {
                if completeBefore && (whole.before || !isImported(key)) {
                    total.added += a
                    try add(row(.added))
                } else {
                    total.unobservedAfter += a
                    try add(row(.unobserved))
                }
            } else if b == a, try sameContents(group.before, group.after, content) {
                total.unchanged += b
            } else {
                total.ambiguousBefore += b
                total.ambiguousAfter += a
                try add(row(.ambiguous))
            }
        }
        totals[item] = total
    }

    /// Both sides hold the same contents, each the same number of times, and no item has a gap.
    private mutating func sameContents(_ old: [Int], _ new: [Int],
                                       _ content: (Bool, Int) -> [UInt8]?) throws -> Bool {
        var counts: [[UInt8]: Int] = [:]
        for index in old {
            try step()
            guard let value = content(true, index) else { return false }
            counts[value, default: 0] += 1
        }
        for index in new {
            try step()
            guard let value = content(false, index), let count = counts[value], count > 0 else { return false }
            counts[value] = count - 1
        }
        return true
    }

    private mutating func step() throws {
        steps += 1
        if steps & 0xff == 0 { try Task.checkCancellation() }
    }

    /// Counts a row as it is made, and stops at the first one past a limit.
    private mutating func add(_ row: Comparison.Row) throws {
        items += 1
        row.json.measure(items: &items, strings: &stringBytes)
        guard items <= Comparison.maximumItems, stringBytes <= Comparison.maximumStringBytes else {
            throw SwiftMetadataRefusal(code: "documentLimit")
        }
        rows.append(row)
    }

    // MARK: Facets and contents

    static func compare(_ facet: String, _ old: SMFacetState, _ new: SMFacetState,
                        changes: inout [Comparison.Change], gaps: inout [Comparison.Gap]) {
        switch (old, new) {
        case (.value(let first), .value(let second)):
            if first != second { changes.append(.init(facet: facet, before: first, after: second)) }
        case (.gap(let first), .gap(let second)): gaps.append(.init(facet: facet, before: first, after: second))
        case (.gap(let first), .value): gaps.append(.init(facet: facet, before: first, after: nil))
        case (.value, .gap(let second)): gaps.append(.init(facet: facet, before: nil, after: second))
        }
    }

    private static func compare(_ old: [SMFacet], _ new: [SMFacet], into row: inout Comparison.Row) {
        for (first, second) in zip(old, new) {
            compare(first.name, first.state, second.state, changes: &row.changes, gaps: &row.gaps)
        }
    }

    /// The values of the facets as bytes that no other values give, or nil when one is a gap.
    private static func content(_ facets: [SMFacet]) -> [UInt8]? {
        var result: [UInt8] = []
        for facet in facets {
            guard case .value(let value) = facet.state else { return nil }
            switch value {
            case nil: result.append(0)
            case .string(let text): result.append(1); append(text, to: &result)
            case .integer(let number): result.append(2); append(number, to: &result)
            case .bool(let flag): result.append(flag ? 4 : 3)
            case .list(let list):
                result.append(5)
                append(list.count, to: &result)
                for text in list { append(text, to: &result) }
            }
        }
        return result
    }

    private static func append(_ number: Int, to output: inout [UInt8]) {
        withUnsafeBytes(of: UInt64(bitPattern: Int64(number))) { output.append(contentsOf: $0) }
    }

    private static func append(_ text: String, to output: inout [UInt8]) {
        append(text.utf8.count, to: &output)
        output.append(contentsOf: text.utf8)
    }
}

extension SwiftMetadataComparison.Row {
    fileprivate func replacing(_ disposition: SwiftMetadataComparison.Disposition) -> Self {
        var result = Self(item: item, key: key, disposition: disposition, before: before, after: after)
        result.changes = changes
        result.gaps = gaps
        result.fields = fields
        return result
    }
}
