import Foundation

/// The fixup slots of §3: as M §4 reads them, but with their tags, their high byte, their addends and their
/// signature.
struct SRSlots {
    private static let keys = ["IA", "IB", "DA", "DB"]
    private let image: SMImage
    private let opcodes: SMOpcodes?
    /// Every slot with a fixup, ascending.
    let fixed: [UInt64]
    private var found: [SRAddress: SRFacts?] = [:]
    /// Set once the names are over their limit, so that a reading stays small: longer names than any that a
    /// layout compares are then left empty.
    var dropsLongNames = false
    /// The install names that library ordinals count, from 1; nil for one that cannot be read.
    private let libraries: [String?]

    init(_ image: SMImage, _ pointers: SMPointers) throws {
        self.image = image
        libraries = Self.libraries(image)
        var pointers = pointers
        var work = SMWork()
        let slots = try pointers.slots(&work).sorted()
        if image.fixups.isEmpty {
            opcodes = image.opcodeCommands.isEmpty ? nil : SMOpcodes(image)
            fixed = slots
        } else {
            opcodes = nil
            // A chain in bytes that no address reaches states nothing.
            fixed = slots.filter { image.isMapped($0, 8) }
        }
    }

    /// Whether every fixup of the image is known (§3.2). `declined` is why no slot can be read at all.
    static func allFixupsKnown(_ image: SMImage, _ declined: String?) -> Bool {
        if declined != nil { return false }
        if image.fixups.isEmpty { return true }
        let (data, size) = image.fixups[0]
        let starts = Int(image.u32(file: data + 4))
        let linkedit = Array("__LINKEDIT".utf8)
        for index in 0..<Int(image.u32(file: data + starts)) {
            let entry = Int(image.u32(file: data + starts + 4 + 4 * index))
            if entry == 0 { continue }
            let at = starts + entry, segment = image.segments[index]
            guard at + 22 <= size else { return false }
            let format = Int(image.u16(file: data + at + 6)), pages = Int(image.u16(file: data + at + 20))
            let (offset, under) = segment.address.subtractingReportingOverflow(image.imageBase)
            guard at + 22 + 2 * pages <= size, [2, 6, 12].contains(format), image.u16(file: data + at + 4) == 0x4000,
                  !under, image.u64(file: data + at + 8) == offset else { return false }
            for page in 0..<pages {
                let start = Int(image.u16(file: data + at + 22 + 2 * page))
                if start == 0xffff { continue }  // a page without fixups
                let first = UInt64(page) * 0x4000
                if start & 0x8000 != 0 || first >= segment.mappedSize { return false }
                var position = first + UInt64(start)
                let end = min(first + 0x4000, segment.mappedSize)
                var ended = false
                while position + 8 <= end {
                    // No address reaches these bytes, so such a chain cannot be followed.
                    if segment.name == linkedit { return false }
                    let word = image.u64(file: segment.fileOffset + Int(position))
                    let step = format == 12 ? (word >> 51 & 0x7ff) * 8 : (word >> 51 & 0xfff) * 4
                    if step == 0 {
                        ended = true
                        break
                    }
                    if step < 8 { return false }  // the next fixup would lie in this one
                    position += step
                }
                if !ended { return false }  // it left its page, or began outside
            }
        }
        return true
    }

    /// Before another reading: every slot is read again, with its name.
    mutating func forget() {
        found.removeAll()
        dropsLongNames = false
    }

    /// What the fixup slot at `address` holds, or nil when it is none.
    mutating func slot(_ address: SRAddress) -> SRFacts? {
        if let known = found[address] { return known }
        var facts = read(address)
        if dropsLongNames && facts?.symbol.map({ $0.utf8.count > 64 }) == true { facts?.symbol = "" }
        found[address] = .some(facts)
        return facts
    }

    private func read(_ address: SRAddress) -> SRFacts? {
        guard let at = UInt64(exactly: address), at % 4 == 0, let word = try? image.quad(at) else { return nil }
        var facts = SRFacts()
        if image.fixups.isEmpty {
            guard let stated = opcodes?.stated(at) else { return nil }
            guard let name = stated.name else {
                facts.address = SRAddress(word & (1 << 56 - 1))
                facts.high8 = Int(word >> 56)
                return facts
            }
            facts.symbol = Self.symbol(image.bytes[name])
            facts.addend = SRAddress(stated.addend)
            provider(&facts, stated.source?.ordinal, stated.source?.weak ?? false)
            return facts
        }
        var low = 0, high = fixed.count
        while low < high {
            let middle = (low + high) / 2
            if fixed[middle] < at { low = middle + 1 } else { high = middle }
        }
        guard low < fixed.count, fixed[low] == at else { return nil }
        return chained(at, word)
    }

    /// The table and the header have been checked: a chain of this segment reaches the slot.
    private func chained(_ address: UInt64, _ word: UInt64) -> SRFacts? {
        guard let index = image.segmentIndex(address) else { return nil }
        let (data, size) = image.fixups[0]
        func field(_ offset: Int) -> Int { Int(image.u32(file: data + offset)) }
        let starts = field(4), imports = field(8), symbols = field(12), count = field(16), format = field(20)
        let form = Int(image.u16(file: data + starts + field(starts + 4 + index * 4) + 6))
        let arm64e = form == 12
        let signed = arm64e && word >> 63 != 0
        var facts = SRFacts()
        if signed {
            facts.auth = SRAuth(key: Self.keys[Int(word >> 49 & 3)], diversity: Int(word >> 32 & 0xffff),
                                addressDiversity: word >> 48 & 1 != 0)
        }
        if word >> (arm64e ? 62 : 63) & 1 != 0 {
            let ordinal = Int(word & 0xff_ffff)
            var addend: SRAddress = 0
            if !signed { addend = SRAddress(arm64e ? word >> 32 & 0x7ffff : word >> 24 & 0xff) }
            if arm64e && addend & 0x40000 != 0 { addend -= 0x80000 }
            guard ordinal < count else { return nil }
            let entry = data + imports + ordinal * [4, 8, 16][format - 1]
            if format == 3 {
                addend += SRAddress(image.u64(file: entry + 8))
            } else if format == 2 {
                addend += SRAddress(Int32(bitPattern: image.u32(file: entry + 4)))
            }
            let offset = format == 3 ? image.u64(file: entry) >> 32 : UInt64(image.u32(file: entry) >> 9)
            // The name ends at the first zero byte within its limit, and is not empty.
            guard offset < UInt64(size), symbols + Int(offset) < size else { return nil }
            let start = symbols + Int(offset)
            let stop = data + min(size, start + 65_537)
            guard let end = image.bytes[(data + start)..<stop].firstIndex(of: 0), end > data + start else { return nil }
            facts.symbol = Self.symbol(image.bytes[(data + start)..<end])
            facts.addend = addend
            // The first word of the import holds the ordinal, 8 or 16 bits wide, and the weak flag.
            let raw = format == 3 ? image.u64(file: entry) : UInt64(image.u32(file: entry))
            let bits: UInt64 = format == 3 ? 16 : 8
            var named = Int128(raw & (1 << bits - 1))
            // The special ordinals, as dyld reads them.
            if named > 1 << bits - 16 { named -= 1 << bits }
            provider(&facts, named, raw >> bits & 1 != 0)
            return facts
        }
        if signed {
            facts.address = SRAddress(image.imageBase) + SRAddress(word & 0xffff_ffff)
            return facts
        }
        let bits: UInt64 = arm64e ? 43 : 36
        let target = SRAddress(word & (1 << bits - 1))
        facts.address = form == 2 ? target : target + SRAddress(image.imageBase)
        facts.high8 = Int(word >> bits & 0xff)
        return facts
    }

    private func provider(_ facts: inout SRFacts, _ ordinal: Int128?, _ weak: Bool) {
        facts.ordinal = ordinal
        facts.weak = weak
        guard let ordinal, ordinal > 0 else { return }
        if ordinal <= libraries.count {
            facts.library = libraries[Int(ordinal) - 1]
        } else {
            facts.ordinalOutOfRange = true
        }
    }

    /// The names of the load commands that a library ordinal counts. The commands have been checked.
    private static func libraries(_ image: SMImage) -> [String?] {
        let counted: Set<UInt32> = [0x0c, 0x8000_0018, 0x8000_001f, 0x20, 0x8000_0023]
        var found: [String?] = []
        var position = 32
        for _ in 0..<image.u32(file: 16) {
            let size = Int(image.u32(file: position + 4))
            if counted.contains(image.u32(file: position)) {
                let start = size >= 24 ? Int(image.u32(file: position + 8)) : size
                var name = ""
                if start >= 24 && start < size {
                    name = String(decoding: image.bytes[(position + start)..<(position + size)].prefix { $0 != 0 },
                                  as: UTF8.self)
                }
                found.append(name.isEmpty ? nil : name)
            }
            position += size
        }
        return found
    }

    /// Without one leading underscore.
    private static func symbol(_ bytes: ArraySlice<UInt8>) -> String {
        let name = String(decoding: bytes, as: UTF8.self)
        return name.utf8.first == UInt8(ascii: "_") ? String(decoding: name.utf8.dropFirst(), as: UTF8.self) : name
    }
}
