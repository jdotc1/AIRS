/// What the reader takes from the load commands and sections: the export trie (§6), the handler index of the
/// unwind data (§3) and the data words.
enum SCImage {
    /// The number of names at each address; nil without a command or when the trie is declined.
    static func exports(_ image: SMImage, _ work: inout SMWork) throws -> [UInt64: Int]? {
        var offset = 32
        var found: (at: Int, size: Int, command: UInt32)?
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            if found == nil, command == 0x8000_0033 || command == 0x22 || command == 0x8000_0022 {
                found = (offset, size, command)
            }
            offset += size
        }
        guard let found else { return nil }
        let field = found.command == 0x8000_0033 ? 8 : 40
        guard found.size >= field + 8 else { return nil }
        let start = Int(image.u32(file: found.at + field)), size = Int(image.u32(file: found.at + field + 4))
        guard start <= image.bytes.count, size <= image.bytes.count - start else { return nil }
        if size == 0 { return [:] }
        try work.add(values: size)

        func number(_ position: inout Int, _ end: Int) -> UInt64? {
            var value: UInt64 = 0
            for length in 0..<10 {
                guard position < end else { return nil }
                let byte = image.bytes[start + position]
                position += 1
                if length == 9 && byte & 0x7e != 0 { return nil }
                value |= UInt64(byte & 0x7f) << UInt64(7 * length)
                if byte & 0x80 == 0 { return value }
            }
            return nil
        }
        var names: [UInt64: Int] = [:]
        var seen: Set<Int> = [0]
        var pending = [0]
        func name(_ value: UInt64) {
            names[image.imageBase &+ value, default: 0] += 1
        }
        while var position = pending.popLast() {
            guard let length = number(&position, size), length <= UInt64(size - position) else { return nil }
            let end = position + Int(length)
            if length != 0 {
                guard let flags = number(&position, end) else { return nil }
                if flags & 8 == 0 {
                    guard let first = number(&position, end) else { return nil }
                    if flags & 16 != 0 {
                        guard let second = number(&position, end) else { return nil }
                        name(first)
                        if second != first { name(second) }
                    } else if flags & 3 != 2 {
                        name(first)
                    }
                }
            }
            position = end
            guard position < size else { return nil }
            let children = image.bytes[start + position]
            position += 1
            for _ in 0..<children {
                while position < size && image.bytes[start + position] != 0 { position += 1 }
                guard position < size else { return nil }
                position += 1
                guard let child = number(&position, size), child < UInt64(size),
                      seen.insert(Int(child)).inserted else { return nil }
                pending.append(Int(child))
            }
        }
        return names
    }

    /// §3: whether the pointers of the image are read and no chain has a format or a start that M §4.1
    /// declines. A page without a chain states 0xFFFF, which is no start.
    static func chainsReadable(_ image: SMImage, _ pointers: SMPointers, _ work: inout SMWork) throws -> Bool {
        // M states the imports format only when the header and the per-image table hold.
        guard pointers.importsFormat != nil, let command = image.fixups.first else { return false }
        let data = command.offset, size = command.size
        let starts = Int(image.u32(file: data + 4)), count = Int(image.u32(file: data + starts))
        for (index, segment) in image.segments.enumerated().prefix(count) {
            let entry = Int(image.u32(file: data + starts + 4 + index * 4))
            if entry == 0 { continue }
            let record = starts + entry
            guard record <= size - 22 else { return false }
            let base = data + record, pages = Int(image.u16(file: base + 20))
            let (delta, under) = segment.address.subtractingReportingOverflow(image.imageBase)
            guard pages * 2 <= size - record - 22, !under, image.u64(file: base + 8) == delta,
                  image.u16(file: base + 4) == 0x4000, [2, 6, 12].contains(image.u16(file: base + 6)) else { return false }
            try work.add(values: pages)
            for page in 0..<pages {
                // The eight bytes at a start are wholly in the page and in the file-backed part of the segment.
                let start = image.u16(file: base + 22 + page * 2)
                if start != 0xffff && UInt64(page) * 0x4000 + UInt64(start) + 8
                    > min(UInt64(page + 1) * 0x4000, segment.mappedSize) { return false }
            }
        }
        return true
    }

    /// The function addresses of the handler index; nil when it cannot be read.
    static func handled(_ image: SMImage, _ work: inout SMWork) throws -> [UInt64]? {
        guard let section = image.textSection("__unwind_info") else { return nil }
        func part(_ offset: UInt64, _ count: UInt64) -> Bool {
            offset <= section.size && count <= section.size - offset && section.address <= .max - section.size
                && count <= UInt64(Int.max) && image.isMapped(section.address + offset, Int(count))
        }
        func word(_ offset: UInt64) throws -> UInt32 { try image.word(section.address + offset) }
        guard part(0, 28), try word(0) == 1 else { return nil }
        let index = UInt64(try word(20)), count = UInt64(try word(24))
        guard count != 0, part(index, 12 * count) else { return nil }
        let first = UInt64(try word(index + 8)), last = UInt64(try word(index + 12 * (count - 1) + 8))
        guard last >= first, (last - first) % 8 == 0, part(first, last - first) else { return nil }
        var found: [UInt64] = []
        for offset in stride(from: first, to: last, by: 8) {
            try work.add(values: 1)
            found.append(image.imageBase &+ UInt64(try word(offset)))
        }
        return found
    }

    /// The ranges of the data-in-code entries, as addresses, ascending and joined.
    static func data(_ image: SMImage, _ work: inout SMWork) throws -> [(start: UInt64, end: UInt64)] {
        var offset = 32
        var ranges: [(start: UInt64, end: UInt64)] = []
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            if command == 0x29 {
                guard size >= 16 else { break }
                let start = Int(image.u32(file: offset + 8)), length = Int(image.u32(file: offset + 12))
                guard start <= image.bytes.count, length <= image.bytes.count - start else { break }
                for entry in stride(from: start, to: start + length - 7, by: 8) {
                    try work.add(8)
                    let (first, overflow) = image.imageBase.addingReportingOverflow(UInt64(image.u32(file: entry)))
                    let bytes = UInt64(image.u16(file: entry + 4))
                    if !overflow && bytes != 0 { ranges.append((first, first > .max - bytes ? .max : first + bytes)) }
                }
                break
            }
            offset += size
        }
        var joined: [(start: UInt64, end: UInt64)] = []
        for range in ranges.sorted(by: { $0.start < $1.start }) {
            if let last = joined.last, range.start <= last.end { joined[joined.count - 1].end = max(last.end, range.end) }
            else { joined.append(range) }
        }
        return joined
    }

    /// Whether the word at `address` overlaps a range.
    static func isData(_ address: UInt64, _ ranges: [(start: UInt64, end: UInt64)]) -> Bool {
        var low = 0, high = ranges.count
        while low < high {
            let middle = (low + high) / 2
            if ranges[middle].end <= address { low = middle + 1 } else { high = middle }
        }
        return low < ranges.count && ranges[low].start < address &+ 4
    }
}
