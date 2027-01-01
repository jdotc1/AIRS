import Foundation

/// §2.23: what stands between the listed context descriptors of their section, read as context descriptors. That the
/// section holds nothing else is assumed. A gap counts as a whole: it is accepted, or declined with one reason.
struct SRGaps {
    struct Descriptor {
        let address: SRAddress
        let kind: SRKind
        /// The word at the parent is not zero, and what it leads to in this image.
        let hasParent: Bool
        let parent: SRAddress?
        /// Every context that it or a name that it refers to leads to.
        let contexts: [SRAddress]
    }

    struct Run {
        let low: SRAddress, top: SRAddress
        var found: [Descriptor] = []
        var reason: String?
    }

    private static let section = "__constg_swiftt"
    /// The kinds that may stand in a gap, with the flags that they may have.
    private static let flags: [(kind: SRKind, allowed: UInt32)] = [
        (.moduleDescriptor, 0), (.extensionDescriptor, 0xc0), (.anonymousDescriptor, 0x1_00c0),
        (.opaqueTypeDescriptor, 0xffff_00e0)
    ]
    /// The contexts that can be a parent.
    private static let parents: Set<String> = [
        "moduleDescriptor", "extensionDescriptor", "anonymousDescriptor", "classDescriptor", "structDescriptor",
        "enumDescriptor"
    ]

    private let reading: SRReading
    private let bounds: [(start: SRAddress, end: SRAddress)]
    private(set) var runs: [Run] = []

    init(_ reading: SRReading) {
        self.reading = reading
        // Ranges that share bytes are one.
        var joined: [(start: SRAddress, end: SRAddress)] = []
        for one in reading.textSections(Self.section).sorted(by: { ($0.start, $0.end) < ($1.start, $1.end) }) {
            if let last = joined.last, one.start < last.end {
                joined[joined.count - 1].end = max(last.end, one.end)
            } else if one.start < one.end {
                joined.append(one)
            }
        }
        bounds = joined
        guard !bounds.isEmpty else { return }
        let known = reading.records.keys.sorted()
        for range in bounds {
            let inside = known[Self.first(known, range.start)..<Self.first(known, range.end)]
            runs += gaps(range.start, range.end, inside)
        }
    }

    /// Reads the gaps, and settles which of them stand.
    mutating func read() throws {
        for index in runs.indices where runs[index].reason == nil {
            try Task.checkCancellation()
            try read(&runs[index])
        }
        ground()
    }

    func accepted() -> (descriptors: [Descriptor], declined: [SRDeclinedGap]) {
        (runs.filter { $0.reason == nil }.flatMap(\.found),
         runs.compactMap { run in
             run.reason.map { SRDeclinedGap(address: run.low, size: run.top - run.low, reason: $0) }
         })
    }

    /// The place of the first address that is not below `address`.
    private static func first(_ sorted: [SRAddress], _ address: SRAddress) -> Int {
        var low = 0, high = sorted.count
        while low < high {
            let middle = (low + high) / 2
            if sorted[middle] < address { low = middle + 1 } else { high = middle }
        }
        return low
    }

    private func isZero(_ start: SRAddress, _ end: SRAddress) throws -> Bool {
        guard start < end else { return true }
        try reading.require(start, Int(end - start))  // all of them in one segment
        var at = start
        while at < end {
            if try reading.byte(at) != 0 { return false }
            at += 1
        }
        return true
    }

    private static func aligned(_ address: SRAddress) -> SRAddress { (address + 3) / 4 * 4 }

    /// What stands between two context descriptors, or between one and an edge of the section. Zero bytes up to a
    /// multiple of 4 are padding and no gap.
    private func gaps(_ start: SRAddress, _ end: SRAddress, _ inside: ArraySlice<SRAddress>) -> [Run] {
        let listed = inside.compactMap { reading.records[$0] }
        let other = listed.contains { $0.kind.contextKind == nil }
        var found: [Run] = []
        var at = start
        var why: String?
        func gap(to next: SRAddress) {
            guard next > at else { return }
            var low = min(Self.aligned(at), next)
            let padded = (try? isZero(at, low)) ?? false
            if !padded { low = at }
            if next > low {
                found.append(Run(low: low, top: next,
                                 reason: other ? "otherRecord" : why ?? (padded ? nil : "padding")))
            }
        }
        for r in listed {
            gap(to: r.address)
            let top = r.end ?? r.address + SRAddress(max(r.length, 1))
            if r.address < at || r.end == nil {
                why = "boundary"  // nothing says where it ends: no end, or bytes shared with another record
            } else if top > at {
                why = nil
            }
            at = max(at, top)
        }
        gap(to: end)
        return found
    }

    private static func isDoubtful(_ r: SRRecord) -> Bool {
        !r.reasons.isEmpty || r.claimed.contains { $0.claim == .notRead }
    }

    /// The descriptors of a gap, one behind another, or why there are none.
    private func read(_ run: inout Run) throws {
        var at = run.low
        while at < run.top {
            if run.top - at < 8 {
                run.reason = "overshoot"
                return
            }
            guard let word = try? reading.word(at) else {
                run.reason = "layout"
                return
            }
            guard let (kind, allowed) = Self.flags.first(where: { $0.kind.contextKind == Int(word & 0x1f) }) else {
                run.reason = "kind"
                return
            }
            if word & ~(0x1f | allowed) != 0 {
                run.reason = "flags"
                return
            }
            let (r, leads) = try reading.attempt(at, kind)
            guard let end = r.end else {
                run.reason = "layout"
                return
            }
            if end > run.top {
                run.reason = "overshoot"
                return
            }
            if Self.isDoubtful(r) || reading.hasFixup(at, end) {
                run.reason = "layout"
                return
            }
            // The name of an anonymous context itself, behind its generic context, is an ordinary string.
            let named = kind.name == "anonymousDescriptor" && word & 0x1_0000 != 0
            let own = named ? r.rows[r.length - 4]?.facts.address : nil
            guard let contexts = try names(leads, own: own) else {
                run.reason = "name"
                return
            }
            run.found.append(Descriptor(address: at, kind: kind, hasParent: r.rows[4] != nil,
                                        parent: r.rows[4]?.facts.address, contexts: contexts))
            at = min(Self.aligned(end), run.top)
            guard let zero = try? isZero(end, at) else {
                run.reason = "layout"
                return
            }
            if !zero {
                run.reason = "padding"
                return
            }
        }
    }

    /// The contexts among the targets and those that the names lead to, or nil when one of the names is not read.
    private func names(_ leads: [(address: SRAddress, kind: SRKind?)], own: SRAddress?) throws -> [SRAddress]? {
        var contexts = leads.filter { $0.kind == nil }.map(\.address)
        for (address, kind) in leads {
            guard let kind else { continue }
            let (name, further) = try reading.attempt(address, kind)
            if name.length < 2 || Self.isDoubtful(name) { return nil }
            if kind.name == "mangledName" && address != own && reading.section(address) != "__TEXT,__swift5_typeref" {
                return nil
            }
            let end = address + SRAddress(name.length)
            if bounds.contains(where: { address < $0.end && $0.start < end }) { return nil }
            contexts += further.map(\.address)
        }
        return contexts
    }

    /// Declines each gap with a descriptor whose parent is no listed context and none of an accepted gap, or that
    /// leads into the section to anything else than the start of such a context.
    private mutating func ground() {
        var owner: [SRAddress: (run: Int, kind: String)] = [:]
        var parents: [SRAddress: SRAddress] = [:]
        for (index, run) in runs.enumerated() where run.reason == nil {
            for one in run.found {
                owner[one.address] = (index, one.kind.name)
                parents[one.address] = one.parent
            }
        }
        var users: [Int: Set<Int>] = [:]
        var bad: [Int] = []
        for (index, run) in runs.enumerated() where run.reason == nil {
            for one in run.found {
                let parent = one.parent.flatMap { owner[$0]?.kind ?? reading.records[$0]?.kind.name }
                var fits = switch one.kind.name {
                case "moduleDescriptor": !one.hasParent
                case "extensionDescriptor": parent == "moduleDescriptor"
                default: parent.map(Self.parents.contains) ?? false
                }
                for target in one.contexts {
                    if let place = owner[target] {
                        users[place.run, default: []].insert(index)
                    } else if reading.records[target]?.kind.contextKind == nil &&
                                bounds.contains(where: { $0.start <= target && target < $0.end }) {
                        fits = false
                    }
                }
                if !fits { bad.append(index) }
            }
        }
        bad += Self.loops(parents).compactMap { owner[$0]?.run }
        while let index = bad.popLast() {
            if runs[index].reason != nil { continue }
            runs[index].reason = "context"
            bad += users[index] ?? []
        }
    }

    /// The descriptors whose chain of parents comes back to themselves.
    private static func loops(_ parents: [SRAddress: SRAddress]) -> [SRAddress] {
        var found: [SRAddress] = []
        var walked: [SRAddress: Int] = [:]  // the walk that came here
        for (number, start) in parents.keys.enumerated() {
            var path: [SRAddress] = []
            var at = start
            while let next = parents[at], walked[at] == nil {
                walked[at] = number
                path.append(at)
                at = next
            }
            if walked[at] == number, let head = path.firstIndex(of: at) { found += path[head...] }
        }
        return found
    }
}
