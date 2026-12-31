/// §5.2, words of proven records: a word whose meaning is known counts from its own address alone.

private struct SCExtent {
    let start: UInt64
    let end: UInt64
    /// The record that the bytes are of: its kind and address. Nil for bytes of no record.
    let record: SCExtentRecord?
}

struct SCExtentRecord: Hashable {
    let kind: UInt8
    let address: UInt64

    static let type: UInt8 = 0, protocolKind: UInt8 = 1, conformance: UInt8 = 2, fields: UInt8 = 3
}

extension SCBuilding {
    /// The addresses of the words of the proven records. `bound` holds the pointer slots that bind a symbol,
    /// `held` those that resolve in the image.
    mutating func provenWords(_ pointers: [(slot: UInt64, target: UInt64)], _ bound: [UInt64: String],
                              _ slots: [UInt64]) throws -> Set<UInt64> {
        var held: [UInt64: UInt64] = [:]
        for pointer in pointers { held[pointer.slot] = pointer.target }
        var proven: [SCExtent] = [], extents: [SCExtent] = []
        var targets = SMTargets()
        var classes = Set<UInt64>()
        for type in metadata.types where type.kind == "class" { classes.insert(type.address) }
        func add(_ start: UInt64, _ length: UInt64, _ record: SCExtentRecord?) {
            let (end, overflow) = start.addingReportingOverflow(length)
            extents.append(SCExtent(start: start, end: overflow ? .max : end, record: record))
        }

        for type in metadata.types {
            try resolver.work.add(values: 1)
            let record = SCExtentRecord(kind: SCExtentRecord.type, address: type.address)
            let size: UInt64 = type.kind == "class" ? 44 : 28
            add(type.address, image.recordEnd(SCExtentRecord.type, type.address) &- type.address, record)
            if let fields = direct(type.address &+ 16), image.isMapped(fields, 16),
               let stride = try? image.half(fields &+ 10), let count = try? image.word(fields &+ 12) {
                add(fields, 16 &+ UInt64(stride) &* UInt64(count),
                    SCExtentRecord(kind: SCExtentRecord.fields, address: fields))
            }
            if let length = headLength(type, size, classes, &targets) {
                proven.append(SCExtent(start: type.address, end: type.address &+ length, record: record))
            }
        }
        for item in metadata.protocols {
            try resolver.work.add(values: 1)
            add(item.address, image.recordEnd(SCExtentRecord.protocolKind, item.address) &- item.address,
                SCExtentRecord(kind: SCExtentRecord.protocolKind, address: item.address))
        }
        for item in metadata.conformances {
            try resolver.work.add(values: 1)
            let record = SCExtentRecord(kind: SCExtentRecord.conformance, address: item.address)
            add(item.address, image.recordEnd(SCExtentRecord.conformance, item.address) &- item.address, record)
            if let length = try conformanceLength(item, held, bound, &targets) {
                proven.append(SCExtent(start: item.address, end: item.address &+ length, record: record))
            }
        }

        let lists: [String: UInt8] = ["__swift5_types": SCExtentRecord.type, "__swift5_types2": SCExtentRecord.type,
                                      "__swift5_protos": SCExtentRecord.protocolKind,
                                      "__swift5_proto": SCExtentRecord.conformance]
        for name in SMImage.recordSections {
            guard let section = image.textSection(name) else { continue }
            add(section.address, section.size, nil)
            // What an entry of a list leads to counts as a record of the list, also when M declines it.
            guard let kind = lists[name] else { continue }
            try resolver.work.add(Int(min(section.size / 4, UInt64(image.bytes.count))))
            var entry = section.address
            let limit = section.address &+ (section.size - section.size % 4)
            while entry < limit {
                defer { entry &+= 4 }
                guard image.isMapped(entry, 4), let word = try? image.word(entry) else { break }
                let value = Int32(bitPattern: word)
                var target: UInt64? = entry &+ UInt64(bitPattern: Int64(value & ~3))
                if value & 3 != 0 { target = target.flatMap { held[$0] } }
                if value != 0, let target { 
                    add(target, image.recordEnd(kind, target) &- target, SCExtentRecord(kind: kind, address: target))
                }
            }
        }
        for slot in slots { add(slot, 8, nil) }
        // An address that M states behind the start of a record is another thing in it.
        let starts = Set(proven.map(\.start))
        var pending = [metadata.json]
        while let item = pending.popLast() {
            try resolver.work.add(1)
            func visit(_ key: String, _ value: SMJSON) {
                if key == "address", case .string(let text) = value, text.hasPrefix("0x"),
                   let at = UInt64(text.dropFirst(2), radix: 16), !starts.contains(at) {
                    add(at, 1, nil)
                }
                pending.append(value)
            }
            switch item {
            case .object(let object): for (key, value) in object { visit(key, value) }
            case .fields(let fields): for field in fields { visit(field.key, field.value) }
            case .array(let values): pending += values
            case .list(let count, let element): for index in 0..<count { pending.append(element(index)) }
            default: break
            }
        }

        extents += proven
        try resolver.work.add(values: extents.count)
        extents.sort { $0.start != $1.start ? $0.start < $1.start : $0.end < $1.end }
        // Two extents that share a byte refuse both, unless they are of one record.
        var refused = Set<SCExtentRecord>()
        var reach: UInt64 = 0
        var before: SCExtentRecord?
        var begun = false
        for extent in extents {
            let over = begun && extent.start < reach
            if over && extent.record != before {
                if let record = extent.record { refused.insert(record) }
                if let before { refused.insert(before) }
            }
            if !begun || extent.end > reach || extent.start >= reach {
                reach = max(extent.end, reach)
                before = extent.record
                begun = true
            }
        }
        var words = Set<UInt64>()
        for extent in proven where extent.record.map(refused.contains) != true {
            try resolver.work.add(Int((extent.end - extent.start) / 4))
            for at in stride(from: extent.start, to: extent.end, by: 4) { words.insert(at) }
        }
        return words
    }

    /// Where the relative word at `at` leads; nil for a null or unmapped word.
    private func direct(_ at: UInt64) -> UInt64? {
        guard image.isMapped(at, 4), let word = try? image.word(at), word != 0 else { return nil }
        return at &+ UInt64(bitPattern: Int64(Int32(bitPattern: word)))
    }

    private func isNull(_ at: UInt64) -> Bool { (try? image.word(at)) == 0 }

    /// Whether the direct word at `at` leads to a function or an async record, or is null where that will do.
    private func leadsToCode(_ at: UInt64, _ targets: inout SMTargets, null: Bool = true) -> Bool {
        guard image.isMapped(at, 4) else { return false }
        if isNull(at) { return null }
        return (try? targets.word(at, .plain, image))?.function != nil
    }

    /// Whether 4 aligned bytes stand in a section without code, or in a data segment behind its bytes in the
    /// file; with `writable` in a data segment.
    private func isInData(_ address: UInt64?, writable: Bool = false) -> Bool {
        guard let address, address % 4 == 0 else { return false }
        for (index, segment) in image.segments.enumerated() {
            guard segment.address <= address, address - segment.address < segment.size,
                  segment.size - (address - segment.address) >= 4 else { continue }
            let data = segment.name.starts(with: "__DATA".utf8)
            if !image.isMapped(address, 4) { return data }
            guard let flags = SMSectionIndex(image, segment: index).flags(at: address - segment.address)
            else { return false }
            return flags & 0x8000_0400 == 0 && (data || !writable)
        }
        return false
    }

    /// The length of the head of a type descriptor when every word of it is proven.
    private mutating func headLength(_ type: SwiftMetadataType, _ fixed: UInt64, _ classes: Set<UInt64>,
                                     _ targets: inout SMTargets) -> UInt64? {
        let at = type.address, traits = Set(type.traits)
        guard type.declined.isEmpty, type.unrecognizedFlags == nil, type.module?.isEmpty == false,
              image.isMapped(at, Int(fixed)), !isNull(at &+ 4), !isNull(at &+ 8),
              leadsToCode(at &+ 12, &targets) else { return nil }
        if !isNull(at &+ 16) && type.fieldMetadata != "read" { return nil }
        if type.kind == "class" {
            if !isNull(at &+ 20) {
                guard let superclass = type.superclass, Self.isWithoutRefusal(superclass.json) else { return nil }
            }
            if traits.contains("resilientSuperclass") {
                guard isInData(direct(at &+ 24)), let kind = try? image.word(at &+ 28), kind <= 1 else { return nil }
            }
        }
        var size = fixed
        if traits.contains("generic") {
            // The two pointers in front of the generic context.
            let second = direct(at &+ size &+ 4)
            guard isInData(direct(at &+ size), writable: true), let pattern = second, isInData(pattern),
                  image.isMapped(pattern, 8), leadsToCode(pattern, &targets, null: false),
                  leadsToCode(pattern &+ 4, &targets) else { return nil }
            return size + 8
        }
        if traits.contains("resilientSuperclass") {
            guard image.isMapped(at &+ size, 4), superclassWord(at &+ size, type.flags >> 25 & 7, classes)
            else { return nil }
            size += 4
        }
        if traits.contains("singletonInitialization") {
            // A cache, the incomplete metadata or its pattern, and the function that completes it.
            guard image.isMapped(at &+ size, 12), isInData(direct(at &+ size), writable: true),
                  isInData(direct(at &+ size &+ 4)), leadsToCode(at &+ size &+ 8, &targets, null: false)
            else { return nil }
            size += 12
        }
        return size
    }

    private mutating func superclassWord(_ at: UInt64, _ kind: UInt32, _ classes: Set<UInt64>) -> Bool {
        guard var target = direct(at), kind <= 1 else { return false }
        if kind == 1 {
            guard let found = try? resolver.resolve(target) else { return false }
            switch found {
            case .symbol(let symbol):
                return symbol.utf8.starts(with: "$s".utf8) && symbol.utf8.suffix(2).elementsEqual("Mn".utf8)
            case .local(let address): target = address
            }
        }
        return classes.contains(target)
    }

    private static func isWithoutRefusal(_ item: SMJSON) -> Bool {
        var pending = [item]
        while let item = pending.popLast() {
            switch item {
            case .object(let object):
                if object["declined"] != nil { return false }
                pending += object.values
            case .fields(let fields):
                for field in fields {
                    if field.key == "declined" { return false }
                    pending.append(field.value)
                }
            case .array(let values): pending += values
            case .list(let count, let element): for index in 0..<count { pending.append(element(index)) }
            default: break
            }
        }
        return true
    }

    /// The length of a conformance descriptor when every word of it is proven.
    private mutating func conformanceLength(_ item: SwiftMetadataConformance, _ held: [UInt64: UInt64],
                                            _ bound: [UInt64: String], _ targets: inout SMTargets) throws
        -> UInt64? {
        let at = item.address, flags = item.flags
        guard Self.isWithoutRefusal(item.json), item.unrecognizedFlags == nil, flags >> 24 == 0,
              flags & 0x80000 == 0, image.isMapped(at, 16) else { return nil }
        if let table = direct(at &+ 8), held[table] != at { return nil }
        var position = at &+ 16 &+ (flags & 0x40 != 0 ? 4 : 0) &+ 12 * UInt64(flags >> 8 & 0xff)
        if flags & 0x10000 != 0 {
            guard image.isMapped(position, 4), let count = try? image.word(position) else { return nil }
            position &+= 4
            guard UInt64(count) * 8 <= UInt64(image.bytes.count), image.isMapped(position, 8 * Int(count))
            else { return nil }
            try resolver.work.add(Int(count))
            for index in 0..<UInt64(count) {
                let pair = position &+ 8 * index
                if !witnessWord(requirementKind(item, pair), pair &+ 4, &targets) { return nil }
            }
            position &+= 8 * UInt64(count)
        }
        if flags & 0x20000 != 0 {
            guard image.isMapped(position, 12), leadsToCode(position &+ 4, &targets) else { return nil }
            if let cache = direct(position &+ 8), !isInData(cache, writable: true) { return nil }
            position &+= 12
        }
        return position &- at
    }

    private enum Requirement {
        case method(SMDeclaration), type, conformance
    }

    /// What the requirement asks for that the word at `at` leads to, by the symbol that its slot binds or by its
    /// place in the protocol of the image.
    private mutating func requirementKind(_ item: SwiftMetadataConformance, _ at: UInt64) -> Requirement? {
        guard let word = try? image.word(at) else { return nil }
        let value = Int64(Int32(bitPattern: word))
        if value & 1 != 0 {
            guard let found = try? resolver.resolve(at &+ UInt64(bitPattern: value & ~1)),
                  case .symbol(let symbol) = found, symbol.utf8.starts(with: "$s".utf8) else { return nil }
            let suffix = String(decoding: symbol.utf8.suffix(2), as: UTF8.self)
            switch suffix {
            case "Tl": return .type
            case "Tb", "Tn": return .conformance
            case "Tq": return .method(SMDeclaration(symbol: symbol))
            default: return nil
            }
        }
        let reference = item.protocol
        guard value != 0, reference.form == "direct", let start = reference.address, image.isMapped(start, 24),
              let signature = try? image.word(start &+ 12), let count = try? image.word(start &+ 16)
        else { return nil }
        let first = start &+ 24 &+ 12 * UInt64(signature)
        let target = at &+ UInt64(bitPattern: value)
        guard target >= first, target - first < 8 * UInt64(count), (target - first) % 8 == 0,
              image.isMapped(target, 4), let flags = try? image.word(target) else { return nil }
        switch flags & 15 {
        case 0, 8: return .conformance
        case 1...4: return .method(.open)
        case 7: return .type
        default: return nil
        }
    }

    /// Whether the word at `at` is a witness of this kind.
    private mutating func witnessWord(_ kind: Requirement?, _ at: UInt64, _ targets: inout SMTargets) -> Bool {
        guard let kind else { return false }
        if case .method(let declaration) = kind {
            guard image.isMapped(at, 4) else { return false }
            return isNull(at) || (try? targets.word(at, declaration, image))?.function != nil
        }
        // The low bit marks a name.
        guard var target = direct(at), target & 1 != 0 else { return false }
        target -= 1
        if case .type = kind { return isName(target) }
        return image.isMapped(target, 6) && (try? image.byte(target)) == 0xff
            && (try? image.byte(target &+ 1)) == 0x07 && leadsToCode(target &+ 2, &targets, null: false)
    }

    /// Whether a mangled name that is not empty stands at `address` and can be read to its end.
    private mutating func isName(_ address: UInt64) -> Bool {
        var at = address
        var length = 0
        while length <= 4096 {
            guard image.isMapped(at, 1), let byte = try? image.byte(at) else { return false }
            if byte == 0 { return length > 0 }
            guard (try? resolver.work.add(1)) != nil else { return false }
            let size: UInt64 = byte <= 0x17 ? 5 : byte <= 0x1f ? 9 : 1
            if byte <= 0x1f && !image.isMapped(at, Int(size)) { return false }
            at &+= size
            length += 1
        }
        return false
    }
}
