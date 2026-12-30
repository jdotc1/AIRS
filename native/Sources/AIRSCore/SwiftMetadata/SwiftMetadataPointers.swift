import Foundation

enum SMSlotTarget: Equatable {
    case local(UInt64)
    case symbol(String)
}

/// Pointer slots of `swift-metadata-pointer-v1`: chained fixups only.
struct SMPointers {
    private struct Header {
        let data: Int, size: Int, starts: Int, imports: Int, symbols: Int, count: Int, format: UInt32
    }
    private let image: SMImage
    private var header: Header?
    private var headerFailure: String?
    /// Per segment record offsets; nil when the per-image table is unusable.
    private var table: [Int]?
    private var pages: [Int: [Int: Set<Int>]] = [:]
    let encoding: String
    private(set) var formats: [Int] = []
    private(set) var importsFormat: Int?
    private(set) var importCount: Int?

    init(_ image: SMImage) {
        self.image = image
        encoding = image.fixups.isEmpty ? "none" : "chained"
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

    mutating func resolve(_ slot: UInt64) throws -> SMSlotTarget {
        try image.requireRecord(slot, 8)
        if let headerFailure { throw SMDeclined(headerFailure) }
        guard let header, let table else { throw SMDeclined("fixupSegment") }
        guard let index = image.segments.firstIndex(where: { slot >= $0.address && slot - $0.address < $0.fileSize })
        else { throw SMDeclined("unmappedAddress") }
        let segment = image.segments[index]
        guard index < table.count, table[index] != 0 else { throw SMDeclined("slotNotAFixup") }
        let record = header.starts + table[index]
        guard record <= header.size - 22 else { throw SMDeclined("fixupSegment") }
        let base = header.data + record
        let pageCount = Int(image.u16(file: base + 20))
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
        guard pages[index]?[page]?.contains(inPage) == true else { throw SMDeclined("slotNotAFixup") }
        return try decode(image.quad(slot), format: format, header: header)
    }

    private func chain(_ segment: SMSegment, page: Int, start: Int, format: Int) -> Set<Int> {
        var reached = Set<Int>()
        var position = start
        let first = UInt64(page) * 0x4000
        while position <= 0x4000 - 8 {
            let at = first + UInt64(position)
            guard at <= segment.fileSize, segment.fileSize - at >= 8 else { break }
            reached.insert(position)
            let value = image.u64(file: segment.fileOffset + Int(at))
            let next = format == 12 ? Int(value >> 51 & 0x7ff) * 8 : Int(value >> 51 & 0xfff) * 4
            if next == 0 { break }
            position += next
        }
        return reached
    }

    private func decode(_ value: UInt64, format: Int, header: Header) throws -> SMSlotTarget {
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
        let start = header.data + header.symbols + nameOffset
        let limit = min(room - nameOffset, 65_537)
        var length = 0
        while length < limit, image.bytes[start + length] != 0 { length += 1 }
        guard length < limit,
              var name = String(validating: image.bytes[start..<(start + length)], as: UTF8.self)
        else { throw SMDeclined("importName") }
        if name.utf8.first == UInt8(ascii: "_") { name = String(decoding: name.utf8.dropFirst(), as: UTF8.self) }
        guard !name.isEmpty else { throw SMDeclined("importName") }
        guard addend == 0 else { throw SMDeclined("boundAddend") }
        return .symbol(name)
    }
}
