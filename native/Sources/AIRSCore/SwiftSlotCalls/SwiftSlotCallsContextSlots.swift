/// §8.1, `contextKeepsTables`: what the flow of a part of an async function knows of its async context.

/// A slot of the context: the 8 bytes at `offset`, with a spilled table as its term.
struct SCContextSlot: Equatable {
    let offset: Int64
    var value: SCValue
}

/// The slots of the context at one place, ascending by offset.
struct SCContextSlots: Equatable {
    var slots: [SCContextSlot] = []

    subscript(offset: Int64) -> SCValue? { slots.first { $0.offset == offset }?.value }

    /// Forgets each slot of which a store of `bytes` at `offset` covers a byte.
    mutating func remove(from offset: Int64, bytes: Int) {
        slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
    }

    mutating func set(_ value: SCValue, at offset: Int64) {
        let position = slots.firstIndex { $0.offset >= offset } ?? slots.count
        if position < slots.count && slots[position].offset == offset { slots[position].value = value }
        else { slots.insert(SCContextSlot(offset: offset, value: value), at: position) }
    }

    /// Keeps what both have. True when this changed.
    mutating func meet(_ other: SCContextSlots, _ reloads: inout SCReloads, _ terms: inout SCTerms) -> Bool {
        var changed = false
        var kept: [SCContextSlot] = []
        var theirs = 0
        for var slot in slots {
            while theirs < other.slots.count, other.slots[theirs].offset < slot.offset { theirs += 1 }
            guard theirs < other.slots.count, other.slots[theirs].offset == slot.offset else { changed = true; continue }
            let match = other.slots[theirs].value
            if match.term != slot.value.term {
                let term = terms.join(slot.value.term, match.term)
                if term == 0 { changed = true; continue }
                if term != slot.value.term { slot.value.term = term; changed = true }
            }
            if slot.value.meet(match, &reloads) { changed = true }
            kept.append(slot)
        }
        slots = kept
        return changed
    }
}

/// A way out of a part: a `RET`, a branch that leaves the function, or a `BR` form, which can also turn out to
/// stay in it or to be an async return.
/// A word of the code that states the address of the start of an async part.
struct SCPartWord {
    let address: UInt64
    let from: UInt64
}

/// §8.1: the x22 of the calls that a walk is in, which each of them leaves what it was. A term that is built on what
/// a call or a load gives that runs again is nothing known here, too.
struct SCKeptRegisters {
    private var values: [SCValue] = []

    mutating func push(_ value: SCValue) { values.append(value) }
    mutating func pop() -> SCValue { values.removeLast() }

    mutating func forget(_ isOld: (SCValue) -> Bool) {
        for position in values.indices where isOld(values[position]) { values[position] = SCValue() }
    }
}

struct SCContextWay {
    let at: UInt64
    let jump: Bool
    let slots: SCContextSlots
    /// The offsets of the context addresses that x0 to x7 and x20 hold there.
    let handed: [Int64]
}

/// What one reading of a part under the assumption is given, and what it gives.
struct SCContextReading {
    var returnPart = false
    var start = SCContextSlots()
    /// No slot is set from `d` to less than `d + 40` for each `d` of `handed`, nor at the offsets of `stored`.
    var handed = Set<Int64>()
    var stored = Set<Int64>()
    var ways: [SCContextWay] = []
    /// Whether any slot was set, and whether one place had more than 512.
    var kept = false
    var limited = false

    static let mostSlots = 512

    func isBanned(_ offset: Int64) -> Bool {
        stored.contains(offset) || handed.contains { offset >= $0 && offset < $0 &+ 40 }
    }
}

extension SCTerms {
    /// An address of the context of the function, with its number or without.
    func isContextAddress(_ term: Int32) -> Bool {
        switch self[term] {
        case .context, .inContext: true
        default: false
        }
    }

    /// A term that every rule that asks for a value takes for nothing known.
    func isOfContext(_ term: Int32) -> Bool { isContextAddress(term) || self[term] == .calledContext }

    /// Whether two terms differ and one is an address of the context, so that only some paths have the number.
    func isContextMix(_ first: Int32, _ second: Int32) -> Bool {
        first != second && (isContextAddress(first) || isContextAddress(second))
    }

    /// The term of two paths: where one has an address of the context and they differ, it has no number; else as
    /// `join`.
    mutating func merge(_ first: Int32, _ second: Int32) -> Int32 {
        if first == second { return first }
        if isContextMix(first, second) { return number(.inContext) }
        return join(first, second)
    }

    /// `load(m, -8)` or `load(load(m, -8), o)` where `m` is metadata.
    func isContextTable(_ term: Int32) -> Bool {
        guard case .load(let base, _, let offset, _) = self[term] else { return false }
        if offset == -8, case .metadata = self[base] { return true }
        guard case .load(let metadata, _, -8, _) = self[base], case .metadata = self[metadata] else { return false }
        return true
    }
}
