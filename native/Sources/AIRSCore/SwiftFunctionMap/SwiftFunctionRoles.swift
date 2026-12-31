import Foundation

/// One place in the tables of an image that holds the function a finding starts at.
///
/// A shown position or requirement number starts at 1: it is the index of the function map plus one.
public struct SwiftFunctionRole: Identifiable, Equatable, Sendable {
    public enum Kind: String, CaseIterable, Sendable {
        case accessor, completion, method, override, `default`, witness, resilientWitness
        case asyncEntry, asyncReturn, asyncContinuation
    }

    public struct Fact: Identifiable, Equatable, Sendable {
        public let label: String
        public let value: String
        public var id: String { label }
        public init(label: String, value: String) { self.label = label; self.value = value }
    }

    /// The position of the entry among all entries of the document.
    public let id: Int
    public let kind: Kind
    /// The type or protocol of the entry, as it is shown; none for a part of an async function.
    public let owner: String?
    /// The kind of the owner, when the image says it.
    public let ownerKind: String?
    /// The descriptor of the owner stands in a private context: another one can have the same name.
    public let isPrivateOwner: Bool
    /// One line in sentence case.
    public let summary: String
    public let facts: [Fact]
}

/// The findings that are not eligible, by the source of their boundary. A report can name a great many
/// sources, so only the largest are listed and the others are summed.
public struct SwiftExcludedBoundaries: Equatable, Sendable {
    public struct Source: Equatable, Sendable {
        public let name: String
        public let findings: Int
        public init(name: String, findings: Int) { self.name = name; self.findings = findings }
    }

    static let listLimit = 8

    /// By the number of findings, then by name.
    public let largest: [Source]
    public let otherSources: Int
    public let otherFindings: Int

    public init(_ counts: [String: Int]) {
        let sorted = counts.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }
        largest = sorted.prefix(Self.listLimit).map { Source(name: $0.key, findings: $0.value) }
        let others = sorted.dropFirst(Self.listLimit)
        otherSources = others.count
        otherFindings = others.reduce(0) { $0 + $1.value }
    }
}

/// The entries of a function map beside the findings of an audit of the same image, joined as
/// `SWIFT_FUNCTION_MAP_CONTRACT.md` §9 says: by the start of a function and by nothing else.
public struct SwiftFunctionRoles: Sendable {
    public enum Refusal: Error, Equatable, Sendable { case differentImage, differentArchitecture }

    /// The source of boundaries that entries are joined to.
    static let joinedBoundary = "lc_function_starts"
    /// The bytes of UTF-8 that a search text holds at most.
    static let searchTextLimit = 2_048

    /// An entry by its place in the map, so that words are made only when they are asked for.
    struct Entry: Sendable {
        let ordinal: Int32
        let kind: SwiftFunctionRole.Kind
        let outer: Int32
        let inner: Int32
    }

    /// Findings with a boundary from `lc_function_starts` that have at least one entry.
    public let matched: Int
    /// Findings with a boundary from `lc_function_starts`.
    public let eligible: Int
    /// Entries that lead to a function at which no eligible finding starts.
    public let entriesWithoutFinding: Int
    /// The other findings, by the source of their boundary.
    public let excludedByBoundary: [String: Int]
    public let excludedSummary: SwiftExcludedBoundaries
    public let everyListedTableRead: Bool
    /// The image has at least one section of Swift metadata or of async function records.
    public let hasSwiftSections: Bool

    let words: SwiftFunctionRoleWords
    /// Findings that start at one address share a group and its entries.
    private let groups: [String: Int32]
    /// The entries of group `g` are `entries[bounds[g]..<bounds[g + 1]]`, in document order.
    private let bounds: [Int32]
    private let entries: [Entry]
    private let texts: [String]

    public init(map: SwiftFunctionMap, metadata: SwiftMetadataDocument, report: AuditReport) throws(Refusal) {
        guard map.image.architecture == report.image.architecture,
              metadata.image.architecture == map.image.architecture else { throw .differentArchitecture }
        guard map.image.sha256 == report.image.sliceSHA256, metadata.image.sha256 == map.image.sha256
        else { throw .differentImage }

        var groups: [String: Int32] = [:]
        var starts: [UInt64: Int32] = [:]
        var findingsPerGroup: [Int32] = []
        var excluded: [String: Int] = [:]
        var eligible = 0
        for finding in report.findings {
            guard finding.function.boundarySource == Self.joinedBoundary else {
                excluded[finding.function.boundarySource, default: 0] += 1
                continue
            }
            eligible += 1
            guard let start = try? AuditReport.address(finding.function.address) else { continue }
            let group: Int32
            if let found = starts[start] {
                group = found
                findingsPerGroup[Int(found)] += 1
            } else {
                group = Int32(findingsPerGroup.count)
                starts[start] = group
                findingsPerGroup.append(1)
            }
            groups[finding.id] = group
        }

        // One pass over the map, in the order of the document.
        var found: [(group: Int32, entry: Entry)] = []
        var without = 0
        var ordinal: Int32 = 0
        var unread = map.entries.declined > 0 || !map.declinedParts.isEmpty
            || map.sections.contains { !$0.declined.isEmpty }
        func take(_ function: SwiftFunctionMap.Function, _ kind: SwiftFunctionRole.Kind, _ outer: Int, _ inner: Int) {
            defer { ordinal += 1 }
            guard let address = function.function else { return }
            guard let group = starts[address] else { without += 1; return }
            found.append((group, Entry(ordinal: ordinal, kind: kind, outer: Int32(outer), inner: Int32(inner))))
        }
        for (outer, type) in map.types.enumerated() {
            if let accessor = type.accessor { take(accessor, .accessor, outer, 0) }
            if let completion = type.completion { take(completion, .completion, outer, 0) }
            for (inner, method) in type.methods.enumerated() { take(method.function, .method, outer, inner) }
            for (inner, override) in type.overrides.enumerated() {
                // A class that could not be read is in no count of the map.
                if override.class.declined != nil { unread = true }
                take(override.function, .override, outer, inner)
            }
        }
        for (outer, item) in map.protocols.enumerated() {
            for (inner, entry) in item.defaults.enumerated() { take(entry.function, .default, outer, inner) }
        }
        for (outer, item) in map.conformances.enumerated() {
            for (inner, entry) in item.witnesses.enumerated() { take(entry.function, .witness, outer, inner) }
            for (inner, entry) in item.resilientWitnesses.enumerated() {
                take(entry.function, .resilientWitness, outer, inner)
            }
        }
        for (inner, part) in map.asyncEntries.enumerated() { take(part.function, .asyncEntry, 0, inner) }
        for (inner, part) in map.asyncReturns.enumerated() { take(part.function, .asyncReturn, 0, inner) }
        for (inner, part) in map.asyncContinuations.enumerated() {
            take(part.function, .asyncContinuation, 0, inner)
        }

        // A counting sort by group, which keeps the order of the document inside each.
        var bounds = [Int32](repeating: 0, count: findingsPerGroup.count + 1)
        for item in found { bounds[Int(item.group) + 1] += 1 }
        var matched = 0
        for group in findingsPerGroup.indices {
            if bounds[group + 1] > 0 { matched += Int(findingsPerGroup[group]) }
            bounds[group + 1] += bounds[group]
        }
        var next = bounds
        var entries = [Entry](repeating: Entry(ordinal: 0, kind: .accessor, outer: 0, inner: 0), count: found.count)
        for item in found {
            entries[Int(next[Int(item.group)])] = item.entry
            next[Int(item.group)] += 1
        }

        let words = SwiftFunctionRoleWords(map: map, metadata: metadata)
        self.texts = findingsPerGroup.indices.map { group in
            words.searchText(entries[Int(bounds[group])..<Int(bounds[group + 1])], limit: Self.searchTextLimit)
        }
        self.words = words
        self.groups = groups
        self.bounds = bounds
        self.entries = entries
        self.matched = matched
        self.eligible = eligible
        self.entriesWithoutFinding = without
        self.excludedByBoundary = excluded
        self.excludedSummary = SwiftExcludedBoundaries(excluded)
        self.everyListedTableRead = !unread
        self.hasSwiftSections = !map.sections.isEmpty || !metadata.sections.isEmpty
    }

    private func entries(of findingID: String) -> ArraySlice<Entry> {
        guard let group = groups[findingID] else { return [] }
        return entries[Int(bounds[Int(group)])..<Int(bounds[Int(group) + 1])]
    }

    public func count(_ findingID: String) -> Int { entries(of: findingID).count }

    /// The first `limit` roles of a finding, in document order.
    public func roles(_ findingID: String, limit: Int) -> [SwiftFunctionRole] {
        entries(of: findingID).prefix(max(0, limit)).map { words.role($0) }
    }

    /// What a search for the words of the roles is matched against; capped.
    public func searchText(_ findingID: String) -> String {
        groups[findingID].map { texts[Int($0)] } ?? ""
    }
}

extension Finding {
    /// The name is empty, or is `sub_` and the start of the function in lower-case hexadecimal.
    public var isUnnamed: Bool {
        guard let name = function.name, !name.isEmpty else { return true }
        guard name.hasPrefix("sub_") else { return false }
        let digits = name.utf8.dropFirst(4)
        guard !digits.isEmpty, digits.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              let value = UInt64(String(decoding: digits, as: UTF8.self), radix: 16),
              let start = try? AuditReport.address(function.address) else { return false }
        return value == start
    }
}
