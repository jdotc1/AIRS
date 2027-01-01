import Foundation

/// The limits of §4. The items are the records, the claims and what the document lists, counted as they come.
struct SRLimits {
    var items = SMBudget.items
    var strings = SMBudget.strings
}

/// §1: how often the image is read to settle addresses that two kinds lead to.
private let srClashPasses = 8

/// The walk over the records of one image, and what every kind reads with.
final class SRReading {
    let image: SMImage
    private var slots: SRSlots
    private let limits: SRLimits
    private var items = 0
    private var symbolBytes = 0
    private(set) var records: [SRAddress: SRRecord] = [:]
    private var queue: [SRRecord] = []
    /// Records of late kinds, read when the queue is empty.
    private var waiting: [SRRecord] = []
    /// Ivar offset variables, read when nothing else is left.
    private var last: [SRRecord] = []
    let fixupsKnown: Bool
    /// The records in the order in which they were made, so that those of a declined root can be taken back.
    private var made: [SRAddress] = []
    /// The records that exist before the phase that is read.
    private var stated: Set<SRAddress> = []
    /// The records that the image states are read.
    private var rooted = false
    /// The record that is being read.
    private var current: SRRecord?
    private var givenPhase = false
    /// What a record that the image does not state rests on.
    private(set) var levels: [SRAddress: SRLevel] = [:]
    let readsGaps: Bool
    /// The image has a gap between context descriptors (§2.23), and those that were declined.
    private(set) var foundGaps = false
    private(set) var gapsDeclined: [SRDeclinedGap] = []
    /// While a descriptor of a gap is tried: what it leads to, a context without a kind.
    private var trial: [(address: SRAddress, kind: SRKind?)]?
    private var tried = 0
    private(set) var declined: [SRDeclinedRoot] = []
    /// The kinds that lead to each address that more than one kind leads to.
    private(set) var clashes: [SRAddress: Set<String>] = [:]
    private var clashed = false
    var superclasses = SRSuperclasses()

    init(_ image: SMImage, _ pointers: SMPointers, _ limits: SRLimits, readsGaps: Bool = true) throws {
        self.image = image
        self.readsGaps = readsGaps
        self.limits = limits
        slots = try SRSlots(image, pointers)
        fixupsKnown = SRSlots.allFixupsKnown(image, pointers.declined)
    }

    private func count(_ amount: Int) throws {
        if trial != nil {  // §4: what a trial claims is no part of the document
            tried += amount
            if tried > limits.items { throw SwiftMetadataRefusal(code: "documentLimit") }
            return
        }
        items += amount
        if items > limits.items { throw SwiftMetadataRefusal(code: "documentLimit") }
    }

    // MARK: Addresses of the image

    func inMemory(_ address: SRAddress) -> Bool {
        image.segments.contains { SRAddress($0.address) <= address && address < SRAddress($0.address) + SRAddress($0.size) }
    }

    func section(_ address: SRAddress) -> String? {
        for section in image.sections {
            let start = SRAddress(section.address)
            if start <= address && address < start + SRAddress(section.size) {
                return String(decoding: image.segments[section.segment].name.map { $0 < 0x80 ? $0 : 0xff }, as: UTF8.self)
                    + "," + String(decoding: section.name.map { $0 < 0x80 ? $0 : 0xff }, as: UTF8.self)
            }
        }
        return nil
    }

    private func mappedAddress(_ address: SRAddress, _ size: Int) throws -> UInt64 {
        guard let at = UInt64(exactly: address), image.isMapped(at, size) else { throw SMDeclined("unmappedAddress") }
        return at
    }
    func require(_ address: SRAddress, _ size: Int) throws {
        if size != 0 { _ = try mappedAddress(address, size) }
    }
    func byte(_ address: SRAddress) throws -> UInt8 { try image.byte(mappedAddress(address, 1)) }
    func word(_ address: SRAddress) throws -> UInt32 { try image.word(mappedAddress(address, 4)) }
    func half(_ address: SRAddress) throws -> UInt16 { try image.half(mappedAddress(address, 2)) }
    func signed(_ address: SRAddress) throws -> Int64 { Int64(Int32(bitPattern: try word(address))) }

    // MARK: Claims

    func claim(_ r: SRRecord, _ offset: Int, _ width: Int, _ claim: SRClass) throws {
        r.claimed.append(SRClaim(offset: offset, width: width, claim: claim))
        r.length = max(r.length, offset + width)
        try count(1)
    }
    func value(_ r: SRRecord, _ offset: Int, _ width: Int = 4) throws { try claim(r, offset, width, .value) }
    func notRead(_ r: SRRecord, _ offset: Int, _ width: Int) throws { try claim(r, offset, width, .notRead) }

    private func row(_ r: SRRecord, _ offset: Int, _ width: Int, _ form: String, _ facts: SRFacts) throws {
        try claim(r, offset, width, .reference)
        // Every row is in the document, so its names alone can already pass the limit.
        if trial == nil { symbolBytes += facts.symbol?.utf8.count ?? 0 }
        // The limit is of the document: a reading that two kinds make void has none, and `readSettled` checks the
        // one that stands. Over the limit, long names are not kept. Not while given roots are read: one of them may
        // still be declined, with its rows.
        if !givenPhase && symbolBytes > limits.strings { slots.dropsLongNames = true }
        r.rows[offset] = SRRow(offset: offset, width: width, form: form, facts: facts)
    }

    // MARK: References

    /// A 4-byte reference relative to its place. `mask` is the tag bits; `slot` says by the word whether the
    /// reference goes through a pointer slot. The target, or nil.
    @discardableResult
    func relative(_ r: SRRecord, _ offset: Int, mask: Int64 = 0, slot: (Int64) -> Bool = { _ in false },
                  nullable: Bool = false) throws -> SRAddress? {
        let value = try signed(r.address + SRAddress(offset))
        if value & ~mask == 0 {
            if !nullable { r.reasons.insert("unresolved") }
            try self.value(r, offset)
            return nil
        }
        var facts = SRFacts()
        facts.tag = value & mask
        let target = r.address + SRAddress(offset) + SRAddress(value - (value & mask))
        if UInt64(exactly: target) == nil {  // no address at all
            r.reasons.insert("unresolved")
            try notRead(r, offset, 4)
            return nil
        }
        if !slot(value) {
            if !inMemory(target) { r.reasons.insert("unresolved") }
            facts.address = target
            try row(r, offset, 4, "relative", facts)
            return target
        }
        let found = slots.slot(target)
        if found?.address == nil && found?.symbol == nil { r.reasons.insert("unresolved") }
        facts.slot = target
        facts.address = found?.address
        facts.symbol = found?.symbol
        if let found {
            facts.addend = found.addend
            (facts.ordinal, facts.library) = (found.ordinal, found.library)
            (facts.weak, facts.ordinalOutOfRange) = (found.weak, found.ordinalOutOfRange)
        }
        try row(r, offset, 4, "relativeSlot", facts)
        return nil
    }

    /// An 8-byte fixup slot of the record. `mask` is the tag bits of the layout, `addend` what the layout adds to
    /// the target. The target's address when it is local.
    @discardableResult
    func pointer(_ r: SRRecord, _ offset: Int, mask: UInt64 = 0, addend: Int = 0) throws -> SRAddress? {
        guard var facts = slots.slot(r.address + SRAddress(offset)) else {
            try notRead(r, offset, 8)
            return nil
        }
        var target: SRAddress?
        if let value = facts.address {
            let tag = value & SRAddress(mask)
            let found = value - tag - SRAddress(addend)
            if UInt64(exactly: found) == nil {  // no address at all
                r.reasons.insert("unresolved")
                try notRead(r, offset, 8)
                return nil
            }
            target = found
            facts.address = found
            facts.tag = Int64(truncatingIfNeeded: tag)
            facts.addend = SRAddress(addend)
            if !inMemory(found) { r.reasons.insert("unresolved") }
        }
        try row(r, offset, 8, facts.symbol != nil ? "bind" : "absolute", facts)
        return target
    }

    /// A reference whose bit 0 says that it goes through a slot.
    @discardableResult
    func indirectable(_ r: SRRecord, _ offset: Int, mask: Int64 = 1, nullable: Bool = false) throws -> SRAddress? {
        try relative(r, offset, mask: mask, slot: { $0 & 1 != 0 }, nullable: nullable)
    }

    /// A reference to a context descriptor, which becomes a record when it is in the image. Without `slot`,
    /// bit 0 says whether it goes through a slot.
    func context(_ r: SRRecord, _ offset: Int, mask: Int64 = 1, slot: Bool? = nil, nullable: Bool = false) throws {
        try relative(r, offset, mask: mask, slot: { slot ?? ($0 & 1 != 0) }, nullable: nullable)
        // The target, or what the slot holds.
        guard let address = r.rows[offset]?.facts.address else { return }
        if trial != nil {
            trial?.append((address, nil))  // §2.23: a context, whatever its bytes say
        } else {
            try reachContext(address)
        }
    }

    /// A context descriptor of a kind that is read is a record; another one is a target only.
    func reachContext(_ address: SRAddress) throws {
        guard let word = try? word(address), address % 4 == 0,
              let kind = SRKind.all.first(where: { $0.contextKind == Int(word & 0x1f) }) else { return }
        try reach(address, kind)
    }

    /// A relative reference to a mangled name.
    func name(_ r: SRRecord, _ offset: Int, mask: Int64 = 0, nullable: Bool = false) throws {
        if let target = try relative(r, offset, mask: mask, nullable: nullable) { try lead(to: target, .mangledName) }
    }

    /// The flags of the descriptor that the row at an offset names, 0 when it is not in the image.
    func flags(_ r: SRRecord, _ offset: Int) -> UInt32 {
        guard let address = r.rows[offset]?.facts.address, let word = try? word(address) else { return 0 }
        return word
    }

    /// §2.21: where the flags say so, the implementation is a function pointer and not code. One bit says it, and
    /// the kind of the method or requirement says which pointer.
    func reachPointer(_ target: SRAddress?, _ flags: UInt32, _ layout: (bit: UInt32, coroutines: [UInt32])) throws {
        if flags & layout.bit != 0, let target, inMemory(target) {
            try reach(target, layout.coroutines.contains(flags & 0xf) ? .coroFunctionPointer : .asyncFunctionPointer)
        }
    }

    /// A relative reference to a C string, or to the other kind of strings given.
    func string(_ r: SRRecord, _ offset: Int, _ kind: SRKind = .cString, nullable: Bool = false) throws {
        if let target = try relative(r, offset, nullable: nullable) { try lead(to: target, kind) }
    }

    /// The zero bytes in front of the next aligned part. Bytes that are not zero are not read.
    func pad(_ r: SRRecord, _ offset: Int, alignment: SRAddress = 4) throws -> Int {
        let end = offset + Int((alignment - (r.address + SRAddress(offset)) % alignment) % alignment)
        guard end > offset else { return end }
        try require(r.address + SRAddress(offset), end - offset)
        if try (offset..<end).contains(where: { try byte(r.address + SRAddress($0)) != 0 }) {
            try notRead(r, offset, end - offset)
        } else {
            try value(r, offset, end - offset)
        }
        return end
    }

    // MARK: Records

    /// Makes the target of a name or a string a record, or notes it while a descriptor of a gap is tried.
    private func lead(to address: SRAddress, _ kind: SRKind) throws {
        if trial != nil {
            trial?.append((address, kind))
        } else {
            try reach(address, kind)
        }
    }

    /// §2.23: a record read by itself, and what it leads to, without listing anything.
    func attempt(_ address: SRAddress, _ kind: SRKind) throws
        -> (record: SRRecord, leads: [(address: SRAddress, kind: SRKind?)]) {
        trial = []
        defer { trial = nil }
        let record = SRRecord(address, kind)
        try read(record)
        return (record, trial ?? [])
    }

    @discardableResult
    func reach(_ address: SRAddress, _ kind: SRKind) throws -> SRRecord {
        if let found = records[address] {
            // A given root must not spoil what the image states: the record that asked takes the reason.
            if found.kind.name != kind.name {
                if rooted {
                    (stated.contains(address) ? current ?? found : found).reasons.insert("twoKinds")
                } else if clashes[address]?.contains(kind.name) != true {
                    clashes[address, default: [found.kind.name]].insert(kind.name)
                    clashed = true
                }
            }
            return found
        }
        try count(1)
        // §1: of two kinds the lower name stands, whatever comes first.
        let kinds = clashes[address]?.sorted() ?? []
        let standing = kinds.first.flatMap { name in SRKind.all.first { $0.name == name } } ?? kind
        let record = SRRecord(address, standing)
        if !kinds.isEmpty { record.reasons.insert("twoKinds:" + kinds.joined(separator: ",")) }
        records[address] = record
        switch standing.turn {
        case 2: last.append(record)
        case 1: waiting.append(record)
        default: queue.append(record)
        }
        made.append(address)
        return record
    }

    private func read(_ record: SRRecord) throws {
        current = record
        record.done = true
        do {
            try record.kind.read(self, record)
        } catch is SMDeclined {
            record.noEnd("unmapped")
        }
        if !record.reasons.contains(where: { $0.utf8.starts(with: "noEnd:".utf8) }) {
            record.end = record.address + SRAddress(record.length)
        }
    }

    func drain() throws {
        while let record = queue.popLast() {
            try Task.checkCancellation()
            try read(record)
        }
    }

    /// Reads what is queued, then the records whose reading depends on all that leads to them.
    private func settle() throws {
        while true {
            try drain()
            guard let record = waiting.popLast() ?? last.popLast() else { return }
            try Task.checkCancellation()
            try read(record)
        }
    }

    /// What a record that has been read already cannot take into account. A record that the image states is not
    /// spoiled by a root: the record that asked takes the reason.
    func late(_ found: SRRecord, at address: SRAddress, _ reason: String) {
        (stated.contains(address) ? current ?? found : found).reasons.insert(reason)
    }

    // MARK: What several records lead to

    /// The conformance descriptors of `__swift5_proto` that name a table. Read from the section, so that the
    /// shape of a table does not depend on the order in which records are read.
    private lazy var tableUsers: [SRAddress: Set<SRAddress>] = {
        var users: [SRAddress: Set<SRAddress>] = [:]
        guard let section = image.textSection("__swift5_proto") else { return users }
        for index in 0..<(section.size / 4) {
            let at = SRAddress(section.address) + SRAddress(index * 4)
            guard let entry = try? signed(at), entry != 0, let value = try? signed(at + SRAddress(entry) + 8),
                  value != 0 else { continue }
            let conformance = at + SRAddress(entry)
            users[conformance + 8 + SRAddress(value), default: []].insert(conformance)
        }
        return users
    }()

    func users(ofTable address: SRAddress) -> Set<SRAddress> { tableUsers[address] ?? [] }

    /// The address points of the struct and enum metadata that refer to a descriptor: a word with the metadata
    /// kind and behind it a slot with the descriptor.
    private lazy var described: [SRAddress: [SRAddress]] = {
        var found: [SRAddress: [SRAddress]] = [:]
        for slot in slots.fixed {
            let address = SRAddress(slot)
            guard let word = try? quad(address - 8), word == 0x200 || word == 0x201,
                  let target = slots.slot(address)?.address else { continue }
            found[target, default: []].append(address - 8)
        }
        return found
    }()

    func metadata(of descriptor: SRAddress) -> [SRAddress] { described[descriptor] ?? [] }

    func quad(_ address: SRAddress) throws -> UInt64 { try image.quad(mappedAddress(address, 8)) }

    var fixedSlots: [UInt64] { slots.fixed }
    private lazy var fixedPlaces = Set(slots.fixed)
    func isFixed(_ address: SRAddress) -> Bool { UInt64(exactly: address).map { fixedPlaces.contains($0) } ?? false }

    /// What the fixup slot at an address holds, or nil when it is none.
    func slot(_ address: SRAddress) -> SRFacts? { slots.slot(address) }

    /// Whether any of the mapped bytes is not zero.
    func filled(_ address: SRAddress, _ size: Int) throws -> Bool {
        try require(address, size)
        return try (0..<size).contains { try byte(address + SRAddress($0)) != 0 }
    }

    /// Bytes that are zero in the file, and where the runtime writes are zero at run time.
    func value(_ r: SRRecord, _ offset: Int, _ width: Int, runtime: Bool) throws {
        if try runtime && !filled(r.address + SRAddress(offset), width) {
            try claim(r, offset, width, .zero)
        } else {
            try value(r, offset, width)
        }
    }

    /// An 8-byte place that holds a pointer or nothing. With `runtime` the runtime writes there when the file
    /// holds zero. The target's address when it is local.
    @discardableResult
    func wordOrSlot(_ r: SRRecord, _ offset: Int, runtime: Bool = false) throws -> SRAddress? {
        if slot(r.address + SRAddress(offset)) != nil { return try pointer(r, offset) }
        if try filled(r.address + SRAddress(offset), 8) {
            try notRead(r, offset, 8)
        } else {
            try claim(r, offset, 8, runtime ? .zero : .value)
        }
        return nil
    }

    /// A value witness table of this image, with what leads to it.
    func witnesses(_ address: SRAddress, ofEnum: Bool, runtime: Bool) throws {
        let found = try reach(address, .valueWitnessTable)
        if found.done && found.end != nil && !found.enums.contains(ofEnum), try word(address + 80) == 0 {
            late(found, at: address, "enumWitnesses")  // read already, so its length stays
        }
        found.enums.insert(ofEnum)
        if runtime { found.runtimeFills = true }
    }

    /// Every section of this name in a `__TEXT` segment.
    func textSections(_ name: String) -> [(start: SRAddress, end: SRAddress)] {
        let wanted = Array(name.utf8), text = Array("__TEXT".utf8)
        return image.sections.filter { $0.name == wanted && $0.segmentName == text }
            .map { (SRAddress($0.address), SRAddress($0.address) + SRAddress($0.size)) }
    }

    /// The records of one kind that stand one behind another in a section. With `padded`, zero bytes lie
    /// between them and belong to none.
    private func readThrough(_ section: String, _ kind: SRKind, padded: Bool) throws {
        for bounds in textSections(section) {
            var at = bounds.start
            while at < bounds.end {
                try Task.checkCancellation()
                if padded {
                    guard let first = try? byte(at) else { break }
                    if first == 0 {
                        at += 1
                        continue
                    }
                }
                try reach(at, kind)
                try drain()
                guard let end = records[at]?.end, end > at else { break }
                at = end
            }
        }
    }

    /// §1.1: the consumer's roots, read after everything the image leads to.
    private func addGiven(_ roots: [SwiftReferencesRoot]) throws {
        stated = Set(records.keys)
        rooted = true
        givenPhase = true
        for root in roots {
            try Task.checkCancellation()
            let address = SRAddress(root.address)
            let why: String
            if let kind = SRKind.all.first(where: { $0.name.utf8.elementsEqual(root.kind.utf8) }) {
                if !image.isMapped(root.address, 1) {
                    why = "unmapped"
                } else if section(address) == nil {
                    why = "outsideSections"
                } else if let found = records[address], found.kind.name != kind.name {
                    why = "duplicateKind"
                } else if kind.name == "metadataExtraData" && records[address] == nil {
                    why = "noLength"  // only a pattern states how long it is
                } else {
                    let mark = made.count, counted = items, names = symbolBytes
                    do {
                        try reach(address, kind)
                        try settle()
                        continue
                    } catch is SwiftMetadataRefusal {  // what this root leads to is larger than a document may be
                        for address in made[mark...] { records[address] = nil }
                        made.removeSubrange(mark...)
                        queue.removeAll()
                        waiting.removeAll()
                        last.removeAll()
                        items = counted
                        symbolBytes = names
                        why = "limit"
                    }
                }
            } else {
                why = "unknownKind"
            }
            try count(1)
            declined.append(SRDeclinedRoot(address: address, kind: root.kind, reason: why))
        }
        for address in records.keys where !stated.contains(address) { levels[address] = .given }
    }

    /// §2.23: the gaps of the section of the context descriptors, read after all other records.
    private func addGaps() throws {
        var gaps = SRGaps(self)
        foundGaps = !gaps.runs.isEmpty
        try gaps.read()
        let accepted = gaps.accepted()
        stated = Set(records.keys)
        for one in accepted.descriptors { try reach(one.address, one.kind) }
        try settle()
        for address in records.keys where !stated.contains(address) { levels[address] = .gap }
        try count(accepted.declined.count)
        gapsDeclined = accepted.declined
    }

    /// Whether a fixup slot shares bytes with the range.
    func hasFixup(_ start: SRAddress, _ end: SRAddress) -> Bool {
        let fixed = slots.fixed
        var low = 0, high = fixed.count
        while low < high {
            let middle = (low + high) / 2
            if SRAddress(fixed[middle]) < start - 7 { low = middle + 1 } else { high = middle }
        }
        return low < fixed.count && SRAddress(fixed[low]) < end
    }

    // MARK: Sections

    /// §4: for each section in which a record starts, what belongs to no record.
    func sections(_ found: [SRRecord]) throws -> [SRSectionCover] {
        var covers: [SRSectionCover] = []
        for section in image.sections {
            try Task.checkCancellation()
            let start = SRAddress(section.address), end = start + SRAddress(section.size)
            var low = 0, high = found.count
            while low < high {
                let middle = (low + high) / 2
                if found[middle].address < start { low = middle + 1 } else { high = middle }
            }
            if low == found.count || found[low].address >= end { continue }
            func top(_ r: SRRecord) -> SRAddress { r.end ?? r.address + SRAddress(r.length) }
            // A record that starts before the section can reach into it.
            var at = low > 0 ? max(start, top(found[low - 1])) : start
            var gaps: [(low: SRAddress, top: SRAddress)] = []
            var index = low
            while index < found.count && found[index].address < end {
                if found[index].address > at { gaps.append((at, found[index].address)) }
                at = max(at, top(found[index]))
                index += 1
            }
            if at < end { gaps.append((at, end)) }
            let uncovered = gaps.map { gap in
                SRGap(address: gap.low, size: gap.top - gap.low, zero: isZero(gap.low, gap.top - gap.low))
            }
            try count(1 + uncovered.count)
            covers.append(SRSectionCover(section: self.section(start) ?? "", address: start,
                                         size: SRAddress(section.size), uncovered: uncovered))
        }
        // By address, and those of one address in the order of the load commands.
        return covers.enumerated().sorted { ($0.element.address, $0.offset) < ($1.element.address, $1.offset) }
            .map(\.element)
    }

    private func isZero(_ address: SRAddress, _ size: SRAddress) -> Bool {
        guard let at = UInt64(exactly: address), let count = Int(exactly: size), let region = image.region(at),
              count <= region.available else { return false }
        return !image.bytes[region.offset..<(region.offset + count)].contains { $0 != 0 }
    }

    /// Every record that the section lists, the sections read through and the given roots lead to, ascending by
    /// address.
    func walk(_ roots: [SwiftReferencesRoot]) throws -> [SRRecord] {
        try readSettled { try $0.statedRoots() }
        try addGiven(roots)
        if readsGaps { try addGaps() }
        let found = records.values.sorted { $0.address < $1.address }
        try finish(found)
        return found
    }

    /// Reads what the image states. Where two kinds led to one address, reads again with that settled, so that
    /// nothing of the reading of the other kind remains.
    func readSettled(_ roots: (SRReading) throws -> Void) throws {
        for _ in 0..<srClashPasses {
            clashed = false
            try roots(self)
            try settle()
            if !clashed {
                if symbolBytes > limits.strings { throw SwiftMetadataRefusal(code: "documentLimit") }
                return
            }
            records.removeAll()
            made.removeAll()
            items = 0
            symbolBytes = 0
            slots.forget()
        }
        throw SwiftMetadataRefusal(code: "documentLimit")
    }

    /// The section lists and what they lead to, and the sections that are read through.
    private func statedRoots() throws {
        for kind in SRKind.all {
            for section in kind.listSections {
                for bounds in textSections(section) where bounds.start < bounds.end { try reach(bounds.start, kind) }
            }
        }
        for kind in SRKind.all {
            if let through = kind.through { try readThrough(through.section, kind, padded: through.padded) }
        }
        try SRClassLayout.roots(self)
    }

    // MARK: Finish

    /// §1: what no claim covers, the fixups and the overlaps.
    private func finish(_ found: [SRRecord]) throws {
        let fixed = slots.fixed
        for r in found {
            guard let end = r.end else { continue }
            let size = Int(end - r.address)
            if size != 0 && (try? mappedAddress(r.address, size)) == nil { r.reasons.insert("unmapped") }
            var covered = 0
            for one in r.sortedClaims() {
                if one.offset > covered { try notRead(r, covered, one.offset - covered) }
                covered = max(covered, one.offset + one.width)
            }
        }
        for r in found {
            if r.claimed.contains(where: { $0.claim == .notRead }) { r.reasons.insert("notRead") }
            if !fixupsKnown { r.reasons.insert("fixupsNotRead") }
            // A copy is placed by the alignment.
            if r.address % SRAddress(r.alignment) != 0 { r.reasons.insert("misaligned") }
            if !r.kind.stated { r.reasons.insert("observedLayout") }
            let top = r.end ?? r.address + SRAddress(r.length)
            var low = 0, high = fixed.count
            while low < high {
                let middle = (low + high) / 2
                if SRAddress(fixed[middle]) < r.address - 7 { low = middle + 1 } else { high = middle }
            }
            while low < fixed.count && SRAddress(fixed[low]) < top {
                if r.rows[Int(SRAddress(fixed[low]) - r.address)]?.width != 8 { r.reasons.insert("unclaimedFixup") }
                low += 1
            }
        }
        // The furthest end so far of each level. Of two records of different levels that share bytes, only the later
        // one takes the overlap.
        var reached: [(record: SRRecord, top: SRAddress)?] = [nil, nil, nil]
        for r in found {
            let top = r.address + SRAddress(max(r.length, 1))
            let own = (levels[r.address] ?? .stated).rawValue
            for (level, other) in reached.enumerated() {
                guard let other, r.address < other.top else { continue }
                if own >= level { r.reasons.insert("overlap") }
                if own <= level { other.record.reasons.insert("overlap") }
            }
            if top > reached[own]?.top ?? 0 { reached[own] = (r, top) }
        }
        // `targetRecord` and `targetOffset`: the last record at or below the target, when the target is inside it.
        // A row names no record of a later level, so that no root changes what the image states, and no gap the rest.
        let named = [SRLevel.stated, .given, .gap].map { level in
            found.filter { (levels[$0.address] ?? .stated).rawValue <= level.rawValue }
        }
        var listed = 0
        for r in found {
            let targets = named[(levels[r.address] ?? .stated).rawValue]
            for (offset, row) in r.rows {
                guard let target = row.facts.address else { continue }
                var low = 0, high = targets.count
                while low < high {
                    let middle = (low + high) / 2
                    if targets[middle].address <= target { low = middle + 1 } else { high = middle }
                }
                guard low > 0 else { continue }
                let other = targets[low - 1]
                if let end = other.end, other.address < target, target < end {
                    r.rows[offset]?.targetRecord = other.address
                    r.rows[offset]?.targetOffset = target - other.address
                }
            }
            listed += r.rows.count
        }
        try count(found.count + listed)
    }
}
