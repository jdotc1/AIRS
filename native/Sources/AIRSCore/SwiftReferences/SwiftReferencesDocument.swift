import Foundation

/// The document of `airs.swift-references`, in the canonical form of M §12.1.
public struct SwiftReferencesDocument: Equatable, Sendable {
    public static let kind = "airs.swift-references"
    public static let schemaVersion = 1
    public static let model = "swift-references-v2"

    public let records: Int
    public let complete: Int
    public let references: Int
    private let data: Data

    public func canonicalData() -> Data { data }

    /// Writes the records, which are finished and ascending.
    init(image: SMJSON, records found: [SRRecord], reading: SRReading, rootsSource: String?,
         limits: SRLimits) throws {
        let covers = try reading.sections(found)
        var out = SRText()
        var items = 0
        image.measure(items: &items, strings: &out.strings)
        var tally: [String: (records: Int, complete: Int)] = [:]
        var rows = 0
        for r in found {
            var one = tally[r.kind.name] ?? (0, 0)
            one.records += 1
            if r.reasons.isEmpty { one.complete += 1 }
            tally[r.kind.name] = one
            rows += r.rows.count
        }
        records = found.count
        complete = tally.values.reduce(0) { $0 + $1.complete }
        references = rows

        out.raw("{\"counts\":{\"complete\":\(complete),\"kinds\":{")
        for (position, name) in tally.keys.sorted().enumerated() {
            if position > 0 { out.raw(",") }
            out.raw("\"\(name)\":{\"complete\":\(tally[name]!.complete),\"records\":\(tally[name]!.records)}")
        }
        out.raw("},\"records\":\(records),\"references\":\(references)}")
        if !reading.fixupsKnown {
            out.raw(",\"fixups\":")
            out.string("notRead")
        }
        if !reading.readsGaps { out.raw(",\"gaps\":\"notRead\"") }  // §4: not counted
        if !reading.gapsDeclined.isEmpty {
            out.raw(",\"gapsDeclined\":[")
            for (position, gap) in reading.gapsDeclined.enumerated() {
                if position > 0 { out.raw(",") }
                out.raw("{\"address\":")
                out.string(srHex(gap.address))
                out.raw(",\"reason\":")
                out.string(gap.reason)
                out.raw(",\"size\":\(gap.size)}")
                try out.require(limits)
            }
            out.raw("]")
        }
        out.raw(",\"image\":")
        image.write(into: &out.bytes)
        out.raw(",\"kind\":")
        out.string(Self.kind)
        out.raw(",\"metadataModel\":")
        out.string(SwiftMetadataDocument.model)
        out.raw(",\"model\":")
        out.string(Self.model)
        out.raw(",\"pointerModel\":")
        out.string("swift-metadata-pointer-v2")
        out.raw(",\"records\":[")
        for (position, r) in found.enumerated() {
            try Task.checkCancellation()
            if position > 0 { out.raw(",") }
            out.raw("{\"address\":")
            out.string(srHex(r.address))
            out.raw(",\"alignment\":\(r.alignment),\"complete\":\(r.reasons.isEmpty)")
            if let end = r.end {
                out.raw(",\"end\":")
                out.string(srHex(end))
            }
            out.raw(",\"kind\":")
            out.string(r.kind.name)
            out.ranges("notRead", r.merged(.notRead))
            if !r.reasons.isEmpty {
                out.raw(",\"reasons\":[")
                for (index, reason) in r.reasons.sorted().enumerated() {
                    if index > 0 { out.raw(",") }
                    out.string(reason)
                }
                out.raw("]")
            }
            if !r.relies.isEmpty {
                out.raw(",\"relies\":[")
                for (index, what) in r.relies.sorted().enumerated() {
                    if index > 0 { out.raw(",") }
                    out.string(what)
                }
                out.raw("]")
            }
            if let level = reading.levels[r.address], level != .stated {
                out.raw(",\"root\":")
                out.string(level == .given ? "given" : "gap")
            }
            if let section = reading.section(r.address), !section.isEmpty {
                out.raw(",\"section\":")
                out.string(section)
            }
            out.ranges("zero", r.merged(.zero))
            out.raw("}")
            try out.require(limits)
        }
        out.raw("],\"references\":[")
        var first = true
        for r in found {
            try Task.checkCancellation()
            let record = srHex(r.address)
            for offset in r.rows.keys.sorted() {
                guard let row = r.rows[offset] else { continue }
                if !first { out.raw(",") }
                first = false
                out.row(row, of: record)
                try out.require(limits)
            }
        }
        out.raw("]")
        if !reading.declined.isEmpty {
            out.raw(",\"rootsDeclined\":[")
            for (position, root) in reading.declined.enumerated() {
                if position > 0 { out.raw(",") }
                out.raw("{\"address\":")
                out.string(srHex(root.address))
                out.raw(",\"kind\":")
                out.string(root.kind)
                out.raw(",\"reason\":")
                out.string(root.reason)
                out.raw("}")
                try out.require(limits)
            }
            out.raw("]")
        }
        if let rootsSource, !rootsSource.isEmpty {
            out.raw(",\"rootsSource\":")
            out.string(rootsSource)
        }
        out.raw(",\"schemaVersion\":\(Self.schemaVersion),\"sections\":[")
        for (position, cover) in covers.enumerated() {
            if position > 0 { out.raw(",") }
            out.raw("{\"address\":")
            out.string(srHex(cover.address))
            out.raw(",\"section\":")
            out.string(cover.section)
            out.raw(",\"size\":\(cover.size)")
            if !cover.uncovered.isEmpty {
                out.raw(",\"uncovered\":[")
                for (index, gap) in cover.uncovered.enumerated() {
                    if index > 0 { out.raw(",") }
                    out.raw("{\"address\":")
                    out.string(srHex(gap.address))
                    out.raw(",\"size\":\(gap.size)")
                    if gap.zero { out.raw(",\"zero\":true") }
                    out.raw("}")
                }
                out.raw("]")
            }
            out.raw("}")
            try out.require(limits)
        }
        out.raw("]}\n")
        try out.require(limits)
        data = Data(out.bytes)
    }
}

/// The bytes of a document as they are written, and the bytes of its strings.
private struct SRText {
    var bytes: [UInt8] = []
    var strings = 0

    mutating func raw(_ text: String) { bytes.append(contentsOf: text.utf8) }

    mutating func string(_ value: String) {
        strings += value.utf8.count
        SMJSON.string(value).write(into: &bytes)
    }

    func require(_ limits: SRLimits) throws {
        if strings > limits.strings { throw SwiftMetadataRefusal(code: "documentLimit") }
    }

    mutating func ranges(_ key: String, _ value: [(offset: Int, width: Int)]) {
        if value.isEmpty { return }
        raw(",\"\(key)\":[")
        for (position, range) in value.enumerated() {
            if position > 0 { raw(",") }
            raw("{\"offset\":\(range.offset),\"width\":\(range.width)}")
        }
        raw("]")
    }

    /// The keys in byte order. What is absent, false, empty or zero is left out, unless §4 marks the key.
    mutating func row(_ row: SRRow, of record: String) {
        let facts = row.facts
        var open = "{"
        func key(_ name: String) {
            raw(open + "\"" + name + "\":")
            open = ","
        }
        if let addend = facts.addend, addend != 0 { key("addend"); raw(String(addend)) }
        if let address = facts.address { key("address"); string(srHex(address)) }
        if let auth = facts.auth {
            key("auth")
            raw("{\"addressDiversity\":\(auth.addressDiversity),\"diversity\":\(auth.diversity),\"key\":")
            string(auth.key)
            raw("}")
        }
        key("form"); string(row.form)
        if let high8 = facts.high8, high8 != 0 { key("high8"); raw(String(high8)) }
        if let library = facts.library, !library.isEmpty { key("library"); string(library) }
        key("offset"); raw(String(row.offset))
        if let ordinal = facts.ordinal { key("ordinal"); raw(String(ordinal)) }
        if facts.ordinalOutOfRange { key("ordinalOutOfRange"); raw("true") }
        key("record"); string(record)
        if let slot = facts.slot { key("slot"); string(srHex(slot)) }
        if let symbol = facts.symbol, !symbol.isEmpty { key("symbol"); string(symbol) }
        if let tag = facts.tag, tag != 0 { key("tag"); raw(String(tag)) }
        if let targetOffset = row.targetOffset { key("targetOffset"); raw(String(targetOffset)) }
        if let targetRecord = row.targetRecord { key("targetRecord"); string(srHex(targetRecord)) }
        if facts.weak { key("weak"); raw("true") }
        key("width"); raw(String(row.width))
        raw("}")
    }
}
