import Foundation

/// The flags of the first section, in load-command order, that holds four bytes at an address of a segment.
/// Built once for each segment, so that looking a target up never walks the section list.
struct SMSectionIndex {
    /// Offsets in the segment where the answer may change, ascending.
    private let bounds: [UInt64]
    /// The flags from each bound to the next; nil where no section holds the address.
    private let flags: [UInt32?]

    init(_ image: SMImage, segment: Int) {
        let base = image.segments[segment].address, length = image.segments[segment].fileSize
        var ranges: [(low: UInt64, high: UInt64, flags: UInt32)] = []
        // Sections are listed segment by segment, so a segment's own are found without walking the others.
        var start = 0, end = image.sections.count
        while start < end {
            let middle = (start + end) / 2
            if image.sections[middle].segment < segment { start = middle + 1 } else { end = middle }
        }
        for section in image.sections[start...].prefix(while: { $0.segment == segment }) where section.size >= 4 {
            // The offsets in the segment at which four bytes lie inside the section.
            let span = section.size - 4
            let low: UInt64, last: UInt64
            if section.address >= base {
                low = section.address - base
                let (sum, overflow) = low.addingReportingOverflow(span)
                last = overflow ? .max : sum
            } else {
                let before = base - section.address
                if before > span { continue }
                low = 0
                last = span - before
            }
            let high = last < length ? last + 1 : length
            if low < high { ranges.append((low, high, section.flags)) }
        }
        let bounds = Set(ranges.flatMap { [$0.low, $0.high] }).sorted()
        var flags = [UInt32?](repeating: nil, count: bounds.count)
        // The next interval that no earlier section has taken.
        var free = Array(0...bounds.count)
        func next(_ start: Int) -> Int {
            var at = start
            while free[at] != at {
                free[at] = free[free[at]]
                at = free[at]
            }
            return at
        }
        for range in ranges {
            var at = next(Self.position(range.low, in: bounds))
            while at < bounds.count && bounds[at] < range.high {
                flags[at] = range.flags
                free[at] = at + 1
                at = next(at + 1)
            }
        }
        self.bounds = bounds
        self.flags = flags
    }

    /// The first index whose bound is not below `value`.
    private static func position(_ value: UInt64, in bounds: [UInt64]) -> Int {
        var low = 0, high = bounds.count
        while low < high {
            let middle = (low + high) / 2
            if bounds[middle] < value { low = middle + 1 } else { high = middle }
        }
        return low
    }

    func flags(at offset: UInt64) -> UInt32? {
        var index = Self.position(offset, in: bounds)
        if index == bounds.count || bounds[index] != offset { index -= 1 }
        return index < 0 ? nil : flags[index]
    }
}

/// What an entry's word or slot must lead to (§3.1).
enum SMDeclaration {
    case declined(String)
    case calleeAllocated
    case plain
    case async
    case open

    /// An imported method or requirement descriptor.
    init(symbol: String) {
        let bytes = symbol.utf8
        guard bytes.starts(with: "$s".utf8), bytes.suffix(2).elementsEqual("Tq".utf8) else {
            self = .declined("importedSymbolKind")
            return
        }
        var rest = bytes.dropLast(2)
        if rest.last == UInt8(ascii: "Z") { rest = rest.dropLast() }
        let coroutine = ["vx", "vy", "ix", "iy"].contains { rest.count >= 2 && rest.suffix(2).elementsEqual($0.utf8) }
        self = coroutine ? .calleeAllocated : .open
    }
}

/// §3: from a word or a slot to the function it holds.
struct SMTargets {
    private var sections: [Int: SMSectionIndex] = [:]

    private mutating func code(_ address: UInt64, _ image: SMImage) throws {
        guard address % 4 == 0 else { throw SMDeclined("misalignedAddress") }
        guard let segment = image.segmentIndex(address), image.isMapped(address, 4) else {
            throw SMDeclined("unmappedAddress")
        }
        if sections[segment] == nil { sections[segment] = SMSectionIndex(image, segment: segment) }
        guard let flags = sections[segment]?.flags(at: address - image.segments[segment].address),
              flags & 0x8000_0400 != 0 else { throw SMDeclined("notCode") }
        guard flags & 0xff != 8 else { throw SMDeclined("stub") }
    }

    private mutating func asyncRecord(_ address: UInt64, _ image: SMImage) throws -> SwiftFunctionMap.Function {
        try image.requireRecord(address, 8)
        let value = Int32(bitPattern: try image.word(address))
        guard value != 0 else { throw SMDeclined("nullReference") }
        let target = try SMImage.add(address, Int(value))
        try code(target, image)
        return .init(function: target, asyncRecord: address, contextSize: Int(try image.word(address + 4)))
    }

    mutating func target(_ address: UInt64, _ declaration: SMDeclaration,
                         _ image: SMImage) -> SwiftFunctionMap.Function {
        do {
            switch declaration {
            case .declined(let reason): return .init(declined: reason)
            case .calleeAllocated: return .init(declined: "calleeAllocated")
            case .async: return try asyncRecord(address, image)
            case .plain:
                try code(address, image)
                return .init(function: address)
            case .open:
                do {
                    try code(address, image)
                    return .init(function: address)
                } catch let failure as SMDeclined where failure.reason == "notCode" {
                    do { return try asyncRecord(address, image) }
                    catch is SMDeclined { return .init(declined: "notCode") }
                }
            }
        } catch let failure as SMDeclined {
            return .init(declined: failure.reason)
        } catch {
            // Nothing above throws anything else.
            return .init(declined: "unmappedAddress")
        }
    }

    /// A direct word that the caller has found mapped.
    mutating func word(_ field: UInt64, _ declaration: SMDeclaration,
                       _ image: SMImage) throws -> SwiftFunctionMap.Function {
        if case .declined(let reason) = declaration { return .init(declined: reason) }
        let value = Int32(bitPattern: try image.word(field))
        if value == 0 { return .init() }
        if case .calleeAllocated = declaration { return .init(declined: "calleeAllocated") }
        do {
            return target(try SMImage.add(field, Int(value)), declaration, image)
        } catch let failure as SMDeclined {
            return .init(declined: failure.reason)
        }
    }

    /// A slot that is all zero is empty, whatever chained fixups say of it. With opcodes, which only
    /// version 2 of the pointers reads, a slot that they state a fixup at or near is not (F §3).
    static func isEmptySlot(_ slot: UInt64, _ image: SMImage, _ pointers: SMPointers) -> Bool {
        slot % 4 == 0 && image.isMapped(slot, 8) && (try? image.quad(slot)) == 0 && !pointers.statesFixup(near: slot)
    }

    mutating func slot(_ slot: UInt64, _ declaration: SMDeclaration,
                       _ resolver: inout SMResolver) throws -> SwiftFunctionMap.Function {
        if case .declined(let reason) = declaration { return .init(declined: reason) }
        if Self.isEmptySlot(slot, resolver.image, resolver.pointers) { return .init() }
        if case .calleeAllocated = declaration { return .init(declined: "calleeAllocated") }
        do {
            switch try resolver.resolve(slot) {
            case .symbol(let symbol): return .init(symbol: symbol)
            case .local(let address): return target(address, declaration, resolver.image)
            }
        } catch let failure as SMDeclined {
            return .init(declined: failure.reason)
        }
    }
}
