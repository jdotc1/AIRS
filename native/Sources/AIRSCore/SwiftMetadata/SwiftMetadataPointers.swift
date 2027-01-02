import Foundation

enum SMSlotTarget: Equatable {
    case local(UInt64)
    case symbol(String)
}

/// Pointer slots of `swift-metadata-pointer-v1`, chained fixups only, and of version 2, which reads the
/// opcodes of an image that has no chained fixups.
struct SMPointers {
    private struct Header {
        let data: Int, size: Int, starts: Int, imports: Int, symbols: Int, count: Int, format: UInt32
    }
    private let image: SMImage
    private var header: Header?
    private var headerFailure: String?
    /// Per segment record offsets; nil when the per-image table is unusable.
    private var table: [Int]?
    /// The fixups of an image whose pointers are opcodes; nil when they are not read.
    private var opcodes: SMOpcodes?
    private let version: Int
    private let requireCompleteChains: Bool
    /// Per segment and page, one bit for each byte offset that the chain reaches.
    private var pages: [Int: [Int: [UInt64]]] = [:]
    let encoding: String
    private(set) var formats: [Int] = []
    private(set) var importsFormat: Int?
    private(set) var importCount: Int?

    init(_ image: SMImage, version: Int = 1, requireCompleteChains: Bool = false) {
        self.image = image
        self.version = version
        self.requireCompleteChains = requireCompleteChains
        let stated = version == 2 && image.fixups.isEmpty
        encoding = !image.fixups.isEmpty ? "chained" : stated && !image.opcodeCommands.isEmpty ? "opcodes" : "none"
        if stated {
            guard !image.opcodeCommands.isEmpty else { headerFailure = "noFixups"; return }
            opcodes = SMOpcodes(image)
            if opcodes == nil { headerFailure = "fixupOpcodes" }
            return
        }
        guard !image.fixups.isEmpty else { headerFailure = "noChainedFixups"; return }
        guard image.fixups.count == 1, let header = Self.header(image, image.fixups[0]) else {
            headerFailure = "fixupHeader"; return
        }
        self.header = header
        guard header.size - header.starts >= 4 else { return }
        let count = Int(image.u32(file: header.data + header.starts))
        guard count <= image.segments.count, count * 4 <= header.size - header.starts - 4 else { return }
        let entries = (0..<count).map { Int(image.u32(file: header.data + header.starts + 4 + $0 * 4)) }
        table = entries
        importsFormat = Int(header.format)
        importCount = header.count
        var found = Set<Int>()
        for entry in entries where entry != 0 {
            let record = header.starts + entry
            if record <= header.size - 22 { found.insert(Int(image.u16(file: header.data + record + 6))) }
        }
        formats = found.sorted()
    }

    /// The reason that declines every slot, as version 2 states it.
    var declined: String? {
        version == 2 ? headerFailure ?? (opcodes == nil && table == nil ? "fixupSegment" : nil) : nil
    }

    private static func header(_ image: SMImage, _ command: (offset: Int, size: Int)) -> Header? {
        let (offset, size) = command
        guard offset <= image.bytes.count, size <= image.bytes.count - offset, size >= 28 else { return nil }
        let starts = Int(image.u32(file: offset + 4)), imports = Int(image.u32(file: offset + 8))
        let symbols = Int(image.u32(file: offset + 12)), count = Int(image.u32(file: offset + 16))
        let format = image.u32(file: offset + 20)
        guard image.u32(file: offset) == 0, (1...3).contains(format), image.u32(file: offset + 24) == 0,
              starts < size, symbols < size, imports <= size,
              count <= (size - imports) / [4, 8, 16][Int(format) - 1] else { return nil }
        return .init(data: offset, size: size, starts: starts, imports: imports, symbols: symbols, count: count, format: format)
    }

    /// Whether the opcodes state a fixup less than 8 bytes from `address`, where the file can hold zeros that
    /// the loader writes over. False where no opcodes are read.
    func statesFixup(near address: UInt64) -> Bool {
        guard let fixups = opcodes?.fixups else { return false }
        var low = 0, high = fixups.count
        while low < high {
            let middle = (low + high) / 2
            if fixups[middle].address < address, address - fixups[middle].address >= 8 { low = middle + 1 }
            else { high = middle }
        }
        return low < fixups.count && (fixups[low].address <= address || fixups[low].address - address < 8)
    }

    mutating func resolve(_ slot: UInt64, _ work: inout SMWork) throws -> SMSlotTarget {
        try image.requireRecord(slot, 8)
        if let headerFailure { throw SMDeclined(headerFailure) }
        if let opcodes { return try opcodes.resolve(slot, image, &work) }
        guard let header, let table else { throw SMDeclined("fixupSegment") }
        guard let index = image.segmentIndex(slot) else { throw SMDeclined("unmappedAddress") }
        let segment = image.segments[index]
        guard index < table.count, table[index] != 0 else { throw SMDeclined("slotNotAFixup") }
        let record = header.starts + table[index]
        guard record <= header.size - 22 else { throw SMDeclined("fixupSegment") }
        let base = header.data + record
        let pageCount = Int(image.u16(file: base + 20))
        if requireCompleteChains {
            // The page array must belong to this segment record, before the import table.
            let length = Int(image.u32(file: base))
            guard header.starts >= 28, table[index] >= 4 + 4 * table.count,
                  length >= 22 + 2 * pageCount, record + length <= header.imports,
                  header.imports + 4 * header.count <= header.symbols else { throw SMDeclined("fixupSegment") }
        }
        let (delta, under) = segment.address.subtractingReportingOverflow(image.imageBase)
        guard pageCount * 2 <= header.size - record - 22, !under, image.u64(file: base + 8) == delta,
              image.u16(file: base + 4) == 0x4000 else { throw SMDeclined("fixupSegment") }
        let format = Int(image.u16(file: base + 6))
        guard [2, 6, 12].contains(format) else { throw SMDeclined("fixupFormat:\(format)") }
        let position = slot - segment.address
        let page = Int(position / 0x4000), inPage = Int(position % 0x4000)
        guard page < pageCount else { throw SMDeclined("slotNotAFixup") }
        let start = Int(image.u16(file: base + 22 + page * 2))
        guard start & 0x8000 == 0 else { throw SMDeclined("slotNotAFixup") }
        if pages[index]?[page] == nil {
            pages[index, default: [:]][page] = chain(segment, page: page, start: start, format: format)
        }
        guard let reached = pages[index]?[page], reached[inPage / 64] >> UInt64(inPage % 64) & 1 != 0 else {
            throw SMDeclined("slotNotAFixup")
        }
        return try decode(image.quad(slot), format: format, header: header, &work)
    }

    /// Every address that a chain of the image reaches, by segment and page, or that has a fixup of the
    /// opcodes. `resolve` judges each one.
    mutating func slots(_ work: inout SMWork) throws -> [UInt64] {
        if let opcodes {
            try work.add(values: opcodes.fixups.count)
            return opcodes.fixups.map(\.address)
        }
        guard let header, let table else { return [] }
        var slots: [UInt64] = []
        for (index, entry) in table.enumerated() where entry != 0 && index < image.segments.count {
            let segment = image.segments[index]
            let record = header.starts + entry
            guard record <= header.size - 22 else { continue }
            let base = header.data + record
            let pageCount = Int(image.u16(file: base + 20)), format = Int(image.u16(file: base + 6))
            guard pageCount * 2 <= header.size - record - 22, [2, 6, 12].contains(format) else { continue }
            for page in 0..<pageCount where UInt64(page) * 0x4000 < segment.mappedSize {
                try work.add(1)
                let start = Int(image.u16(file: base + 22 + page * 2))
                guard start & 0x8000 == 0 else { continue }
                for (word, bits) in chain(segment, page: page, start: start, format: format).enumerated() where bits != 0 {
                    for bit in 0..<64 where bits >> UInt64(bit) & 1 != 0 {
                        try work.add(values: 1)
                        slots.append(segment.address + UInt64(page) * 0x4000 + UInt64(word * 64 + bit))
                    }
                }
            }
        }
        return slots
    }

    /// The format of the chain that holds a slot which `resolve` has accepted.
    func chainFormat(_ slot: UInt64) -> Int? {
        guard let header, let table, let index = image.segmentIndex(slot), index < table.count, table[index] != 0,
              header.starts + table[index] <= header.size - 22 else { return nil }
        return Int(image.u16(file: header.data + header.starts + table[index] + 6))
    }

    /// The high byte and the target of a rebase that `resolve` declines as `taggedPointer`.
    func taggedRebase(_ slot: UInt64) -> (high: UInt8, target: UInt64)? {
        guard let value = try? image.quad(slot) else { return nil }
        if opcodes != nil { return (UInt8(truncatingIfNeeded: value >> 56), value & (1 << 56 - 1)) }
        guard let format = chainFormat(slot), [2, 6, 12].contains(format) else { return nil }
        let bits: UInt64 = format == 12 ? 43 : 36
        var target = value & (1 << bits - 1)
        if format != 2 {
            let (sum, overflow) = image.imageBase.addingReportingOverflow(target)
            if overflow { return nil }
            target = sum
        }
        return (UInt8(truncatingIfNeeded: value >> bits), target)
    }

    private func chain(_ segment: SMSegment, page: Int, start: Int, format: Int) -> [UInt64] {
        var reached = [UInt64](repeating: 0, count: 0x4000 / 64)
        var position = start
        let first = UInt64(page) * 0x4000
        while position <= 0x4000 - 8 {
            let at = first + UInt64(position)
            guard at <= segment.mappedSize, segment.mappedSize - at >= 8 else { break }
            reached[position / 64] |= 1 << UInt64(position % 64)
            let value = image.u64(file: segment.fileOffset + Int(at))
            let next = format == 12 ? Int(value >> 51 & 0x7ff) * 8 : Int(value >> 51 & 0xfff) * 4
            if next == 0 { return reached }
            if requireCompleteChains && next < 8 { break }
            position += next
        }
        return requireCompleteChains ? [UInt64](repeating: 0, count: reached.count) : reached
    }

    private func decode(_ value: UInt64, format: Int, header: Header, _ work: inout SMWork) throws -> SMSlotTarget {
        let authenticated = format == 12 && value >> 63 != 0
        let bind = format == 12 ? value >> 62 & 1 != 0 : value >> 63 != 0
        if !bind {
            var target: UInt64
            if format == 12 {
                if !authenticated && value >> 43 & 0xff != 0 { throw SMDeclined("taggedPointer") }
                target = authenticated ? value & 0xffff_ffff : value & ((1 << 43) - 1)
            } else {
                if value >> 36 & 0xff != 0 { throw SMDeclined("taggedPointer") }
                target = value & ((1 << 36) - 1)
            }
            if format != 2 {
                let (sum, overflow) = image.imageBase.addingReportingOverflow(target)
                if overflow { throw SMDeclined("unmappedAddress") }
                target = sum
            }
            guard image.isMapped(target, 1) else { throw SMDeclined("unmappedAddress") }
            return .local(target)
        }
        let ordinal = Int(value & 0xff_ffff)
        guard ordinal < header.count else { throw SMDeclined("importIndex") }
        var addend: UInt64 = 0
        if format != 12 {
            addend = value >> 24 & 0xff
        } else if !authenticated {
            addend = UInt64(bitPattern: Int64(bitPattern: value << 13) >> 45)
        }
        let width = [4, 8, 16][Int(header.format) - 1]
        let entry = header.data + header.imports + ordinal * width
        let nameOffset: Int
        if header.format == 3 {
            nameOffset = Int(image.u64(file: entry) >> 32)
            addend &+= image.u64(file: entry + 8)
        } else {
            nameOffset = Int(image.u32(file: entry) >> 9)
            if header.format == 2 {
                addend &+= UInt64(bitPattern: Int64(Int32(bitPattern: image.u32(file: entry + 4))))
            }
        }
        let room = header.size - header.symbols
        guard nameOffset < room else { throw SMDeclined("importName") }
        guard var name = try image.text(file: header.data + header.symbols + nameOffset, room: room - nameOffset, &work)
        else { throw SMDeclined("importName") }
        if name.utf8.first == UInt8(ascii: "_") { name = String(decoding: name.utf8.dropFirst(), as: UTF8.self) }
        guard !name.isEmpty else { throw SMDeclined("importName") }
        guard addend == 0 else { throw SMDeclined("boundAddend") }
        return .symbol(name)
    }
}

/// The fixups that the rebase, bind, weak bind and lazy bind opcodes state (metadata contract §4.2).
struct SMOpcodes {
    struct Fixup {
        let address: UInt64
        /// The order in which the loader applies the fixups: a later one replaces an earlier one.
        let order: UInt32
        /// An index into `bindings`; -1 for a rebase.
        let binding: Int32
    }
    /// A symbol, as a range of the file without its zero byte, and an addend.
    private struct Binding {
        let name: Range<Int>, addend: UInt64
        /// The library ordinal and the weak flag of the import; nil where none is stated.
        let source: Source?
        /// Made by the weak bind stream, which states no library.
        let isWeakBind: Bool
    }
    /// For the reference reader; nothing else reads it.
    struct Source { let ordinal: Int128, weak: Bool }
    private enum Stream { case rebase, bind, lazy, weak }
    private struct Unreadable: Error {}

    /// By address, one for each.
    private(set) var fixups: [Fixup] = []
    private var bindings: [Binding] = []

    /// Nil when the command or a stream cannot be read.
    init?(_ image: SMImage) {
        guard image.opcodeCommands.count == 1, image.opcodeCommands[0].size >= 48 else { return nil }
        let command = image.opcodeCommands[0].at
        var left = min(image.bytes.count / 4, 1 << 24)
        for (field, kind) in [(0, Stream.rebase), (1, .bind), (3, .lazy), (2, .weak)] {
            let offset = Int(image.u32(file: command + 8 + field * 8))
            let size = Int(image.u32(file: command + 12 + field * 8))
            if size == 0 { continue }
            guard offset <= image.bytes.count, size <= image.bytes.count - offset,
                  (try? read(offset..<(offset + size), kind, image, &left)) != nil else { return nil }
        }
        fixups.sort { ($0.address, $0.order) < ($1.address, $1.order) }
        var kept = 0
        // What the binds of one address have said, in their order: a weak bind of the same name leaves it.
        var source: Source?
        for index in fixups.indices {
            let here = fixups[index]
            let before = index > 0 && fixups[index - 1].address == here.address ? fixups[index - 1].binding : -1
            if here.binding < 0 {
                source = nil
            } else if !bindings[Int(here.binding)].isWeakBind {
                source = bindings[Int(here.binding)].source
            } else if before < 0 || !same(bindings[Int(before)].name, bindings[Int(here.binding)].name, image) {
                source = nil
            }
            guard index + 1 == fixups.count || fixups[index + 1].address != here.address else { continue }
            fixups[kept] = here
            if here.binding >= 0, bindings[Int(here.binding)].isWeakBind, let source {
                let binding = bindings[Int(here.binding)]
                fixups[kept] = .init(address: here.address, order: here.order, binding: Int32(bindings.count))
                bindings.append(.init(name: binding.name, addend: binding.addend, source: source, isWeakBind: true))
            }
            kept += 1
        }
        fixups.removeSubrange(kept...)
    }

    private func same(_ first: Range<Int>, _ second: Range<Int>, _ image: SMImage) -> Bool {
        first == second || image.bytes[first].elementsEqual(image.bytes[second])
    }

    private mutating func read(_ stream: Range<Int>, _ kind: Stream, _ image: SMImage, _ left: inout Int) throws {
        var at = stream.lowerBound
        var type = kind == .lazy ? 1 : 0
        var segment: SMSegment?
        var name: Range<Int>?
        var address: UInt64 = 0, addend: UInt64 = 0
        /// The entry of `bindings` for the symbol and addend in force, once a fixup has used them.
        var binding: Int32?
        var ordinal: Int128 = 0, weak = false

        /// ULEB128 or SLEB128 of at most 10 bytes; bits above the 64th are dropped.
        func number(signed: Bool = false) throws -> UInt64 {
            var value: UInt64 = 0, shift = 0, byte: UInt8 = 0
            repeat {
                guard at < stream.upperBound, shift < 70 else { throw Unreadable() }
                byte = image.bytes[at]
                at += 1
                value |= UInt64(byte & 0x7f) << UInt64(shift)
                shift += 7
            } while byte & 0x80 != 0
            if signed && byte & 0x40 != 0 && shift < 64 { value |= .max << UInt64(shift) }
            return value
        }
        /// `count` fixups, `step` bytes apart.
        func fix(_ count: UInt64, _ step: UInt64) throws {
            guard count <= UInt64(left) else { throw Unreadable() }
            if count == 0 { return }
            left -= Int(count)
            guard type == 1, let segment, segment.size >= 8 else { throw Unreadable() }
            var index: Int32 = -1
            if kind != .rebase {
                guard let name else { throw Unreadable() }
                if binding == nil {
                    binding = Int32(bindings.count)
                    bindings.append(.init(name: name, addend: addend,
                                          source: kind == .weak ? nil : .init(ordinal: ordinal, weak: weak),
                                          isWeakBind: kind == .weak))
                }
                index = binding!
            }
            for _ in 0..<count {
                guard address &- segment.address <= segment.size - 8 else { throw Unreadable() }
                fixups.append(.init(address: address, order: UInt32(fixups.count), binding: index))
                address &+= step
            }
        }

        while at < stream.upperBound {
            var opcode = image.bytes[at] & 0xf0
            let immediate = UInt64(image.bytes[at] & 0x0f)
            at += 1
            if opcode == 0 {
                if kind == .lazy { continue }
                return
            }
            if kind != .rebase {
                // The binds have opcodes of their own; the others do what a rebase opcode does.
                switch opcode {
                case 0x10:
                    ordinal = Int128(immediate)
                    binding = nil
                    continue
                case 0x30:
                    ordinal = immediate == 0 ? 0 : Int128(immediate | 0xf0) - 0x100
                    binding = nil
                    continue
                case 0x20:
                    ordinal = Int128(try number())
                    binding = nil
                    continue
                case 0x40:
                    guard let end = image.bytes[at..<stream.upperBound].firstIndex(of: 0) else { throw Unreadable() }
                    name = at..<end
                    weak = image.bytes[at - 1] & 1 != 0
                    binding = nil
                    at = end + 1
                    continue
                case 0x60:
                    addend = try number(signed: true)
                    binding = nil
                    continue
                case 0x50: opcode = 0x10
                case 0x70: opcode = 0x20
                case 0x80: opcode = 0x30
                case 0x90: try fix(1, 8); continue
                case 0xa0: opcode = 0x70
                case 0xb0: try fix(1, 8 &+ 8 * immediate); continue
                case 0xc0: opcode = 0x80
                default: throw Unreadable()
                }
            }
            switch opcode {
            case 0x10: type = Int(immediate)
            case 0x20:
                guard Int(immediate) < image.segments.count else { throw Unreadable() }
                segment = image.segments[Int(immediate)]
                address = image.segments[Int(immediate)].address &+ (try number())
            case 0x30: address &+= try number()
            case 0x40: address &+= 8 * immediate
            case 0x50: try fix(immediate, 8)
            case 0x60: try fix(try number(), 8)
            case 0x70:
                try fix(1, 8)
                address &+= try number()
            case 0x80:
                let count = try number()
                try fix(count, 8 &+ (try number()))
            default: throw Unreadable()
            }
        }
    }

    /// What the loader writes at `address`: nil when no fixup can be told, and for a rebase no name.
    func stated(_ address: UInt64) -> (name: Range<Int>?, addend: UInt64, source: Source?)? {
        var low = 0, high = fixups.count
        while low < high {
            let middle = (low + high) / 2
            if fixups[middle].address < address { low = middle + 1 } else { high = middle }
        }
        guard low < fixups.count, fixups[low].address == address,
              low == 0 || address - fixups[low - 1].address >= 8,
              low + 1 == fixups.count || fixups[low + 1].address - address >= 8 else { return nil }
        guard fixups[low].binding >= 0 else { return (nil, 0, nil) }
        let binding = bindings[Int(fixups[low].binding)]
        return (binding.name, binding.addend, binding.source)
    }

    /// The slot is aligned and mapped.
    func resolve(_ slot: UInt64, _ image: SMImage, _ work: inout SMWork) throws -> SMSlotTarget {
        var low = 0, high = fixups.count
        while low < high {
            let middle = (low + high) / 2
            if fixups[middle].address < slot { low = middle + 1 } else { high = middle }
        }
        guard low < fixups.count, fixups[low].address == slot,
              low == 0 || slot - fixups[low - 1].address >= 8,
              low + 1 == fixups.count || fixups[low + 1].address - slot >= 8 else { throw SMDeclined("slotNotAFixup") }
        guard fixups[low].binding >= 0 else {
            let target = try image.quad(slot)
            guard target >> 56 == 0 else { throw SMDeclined("taggedPointer") }
            guard image.isMapped(target, 1) else { throw SMDeclined("unmappedAddress") }
            return .local(target)
        }
        let binding = bindings[Int(fixups[low].binding)]
        guard var name = try image.text(file: binding.name.lowerBound, room: binding.name.count + 1, &work)
        else { throw SMDeclined("importName") }
        if name.utf8.first == UInt8(ascii: "_") { name = String(decoding: name.utf8.dropFirst(), as: UTF8.self) }
        guard !name.isEmpty else { throw SMDeclined("importName") }
        guard binding.addend == 0 else { throw SMDeclined("boundAddend") }
        return .symbol(name)
    }
}
