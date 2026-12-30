import Foundation

/// The layout of §7.1 up to the parts that are always read.
struct SMGenericLayout {
    var parameters: [UInt8]
    let flags: UInt16
    var requirements: UInt64 = 0
    var requirementCount = 0
    var conditionalProtocols: [String] = []
    /// After the requirements, or after the conditional ones when the context has them.
    var position: UInt64 = 0
}

/// Positions that are only stepped over saturate, so that whatever is read after them is unmapped.
func smStep(_ address: UInt64, _ count: Int) -> UInt64 {
    let (sum, overflow) = address.addingReportingOverflow(UInt64(count))
    return overflow ? .max : sum
}

func smAlign(_ address: UInt64) -> UInt64 {
    address > UInt64.max - 3 ? .max : (address + 3) & ~3
}

extension SMResolver {
    mutating func genericLayout(_ start: UInt64) throws -> SMGenericLayout {
        guard image.isMapped(start, 8) else { throw SMDeclined("unmappedAddress") }
        let parameterCount = Int(try image.half(start))
        let requirementCount = Int(try image.half(start + 2))
        let flags = try image.half(start + 6)
        guard flags & ~7 == 0 else { throw SMDeclined("genericFlags") }
        var layout = SMGenericLayout(parameters: [], flags: flags)
        var position = smStep(start, 8)
        guard image.isMapped(position, parameterCount) else { throw SMDeclined("unmappedAddress") }
        for index in 0..<parameterCount {
            let parameter = try image.byte(smStep(position, index))
            guard parameter & 0x3f <= 2, parameter & 0x40 == 0 else { throw SMDeclined("genericParameter") }
            layout.parameters.append(parameter)
        }
        try work.add(parameterCount)
        position = smAlign(smStep(position, parameterCount))
        layout.requirements = position
        layout.requirementCount = requirementCount
        guard image.isMapped(position, requirementCount * 12) else { throw SMDeclined("unmappedAddress") }
        position = smStep(position, requirementCount * 12)
        if flags & 2 != 0 {
            if flags & 1 != 0 { position = smStep(position, 4 + 8 * Int(try image.half(position))) }
            let set = try image.half(position)
            guard set != 0, set & ~3 == 0 else { throw SMDeclined("invertedProtocols") }
            position = smStep(position, 2)
            var last = 0
            for (bit, name) in ["Copyable", "Escapable"].enumerated() where set & (1 << bit) != 0 {
                let count = Int(try image.half(position))
                guard count >= last else { throw SMDeclined("invertedProtocols") }
                last = count
                position = smStep(position, 2)
                layout.conditionalProtocols.append(name)
            }
            position = smStep(smAlign(position), last * 12)
        }
        layout.position = position
        return layout
    }

    /// The first address after the generic context, needed only by what follows it.
    func genericEnd(_ layout: SMGenericLayout) throws -> UInt64 {
        var position = layout.position
        if layout.flags & 1 != 0 && layout.flags & 2 == 0 {
            position = smStep(position, 4 + 8 * Int(try image.half(position)))
        }
        if layout.flags & 4 != 0 {
            position = smAlign(position)
            position = smStep(position, 4 + 4 * Int(try image.word(position)))
        }
        return smAlign(position)
    }

    /// The names of §7.2, one for each parameter of the record's own context.
    mutating func parameterNames(_ context: SMContext, count: Int) throws -> [String?] {
        if context.endsOutside { return Array(repeating: nil, count: count) }
        var groups: [Int] = []
        var total = 0
        for address in context.chain {
            let flags = try image.word(address)
            let kind = Int(flags & 0x1f)
            guard flags & 0x80 != 0, kind == 1 || kind == 2 || kind >= 16 else { continue }
            let header = smStep(address, (Self.fixedSizes[kind] ?? 0) + (kind >= 16 ? 8 : 0))
            guard image.isMapped(header, 8) else { throw SMDeclined("unmappedAddress") }
            let found = Int(try image.half(header))
            guard found >= total else { throw SMDeclined("genericParameter") }
            if kind == 1 {
                guard let shape = extensionGroups[address] else { throw SMDeclined("genericParameter") }
                if let sizes = shape {
                    let sum = sizes.reduce(total) { min($0 + $1, 1 << 30) }
                    guard sum == found else { throw SMDeclined("genericParameter") }
                    groups += sizes
                } else if found > total {
                    groups.append(found - total)
                }
            } else if found > total {
                groups.append(found - total)
            }
            total = found
        }
        var names: [String?] = []
        for (depth, size) in groups.enumerated() {
            for index in 0..<size where names.count < count {
                names.append(SMGraph.parameterName(depth: depth, index: index))
            }
        }
        while names.count < count { names.append(nil) }
        return names
    }

    /// One entry of §7.3. It declines by itself.
    mutating func requirement(_ at: UInt64) throws -> SwiftMetadataRequirement {
        var entry = SwiftMetadataRequirement()
        let flags = try image.word(at)
        guard flags & ~0x1bf == 0 else { entry.declined = "requirementFlags"; return entry }
        let kind = Int(flags & 0x1f)
        let kinds = [0: "conformance", 1: "sameType", 2: "superclass", 3: "sameConformance", 4: "sameShape",
                     5: "invertedProtocols", 31: "layout"]
        guard let name = kinds[kind] else { entry.declined = "requirementKind:\(kind)"; return entry }
        entry.kind = name
        entry.pack = flags & 0x20 != 0
        entry.key = flags & 0x80 != 0
        entry.value = flags & 0x100 != 0
        entry.subject = try pointedTypeRef(at + 4)
        var tail: String?
        var separator = ""
        switch kind {
        case 0:
            let word = Int32(bitPattern: try image.word(at + 8))
            if word != 0 && word & 2 != 0 { entry.declined = "objcProtocolReference"; break }
            entry.protocol = try pointedReference(at + 8, value: word, mask: 3, position: .protocolOnly)
            separator = ": "
            tail = entry.protocol?.name
        case 1, 2, 4:
            entry.type = try pointedTypeRef(at + 8)
            separator = kind == 2 ? ": " : " == "
            tail = entry.type?.text
            if kind == 4 { separator = ".shape == "; tail = tail.map { $0 + ".shape" } }
        case 3:
            entry.declined = "sameConformance"
        case 5:
            let index = try image.half(at + 8)
            let set = try image.half(at + 10)
            guard index != 0xffff, set != 0, set & ~3 == 0 else { entry.declined = "invertedProtocols"; break }
            entry.protocols = ["Copyable", "Escapable"].enumerated().filter { set & (1 << $0.offset) != 0 }.map(\.element)
        default:
            if try image.word(at + 8) == 0 { entry.layout = "AnyObject" } else { entry.declined = "layoutKind" }
        }
        if entry.declined == nil, let subject = entry.subject?.text {
            var text: String?
            if kind == 5 {
                text = entry.protocols.map { "\(subject): ~Swift.\($0)" }.joined(separator: ", ")
            } else if kind == 31 {
                text = subject + ": AnyObject"
            } else if let tail {
                text = subject + separator + tail
            }
            if let text {
                if text.utf8.count > SMGraph.textLimit { entry.declined = "textLimit" } else { entry.text = text }
                try work.add(text.utf8.count)
            }
        }
        return entry
    }

    /// The typeRef that a direct pointer field names.
    mutating func pointedTypeRef(_ field: UInt64, allow: SMAllow = .type) throws -> SwiftMetadataTypeRef {
        do {
            return try typeRef(try direct(field), allow: allow)
        } catch let declined as SMDeclined {
            return .init(declined: declined.reason)
        }
    }

    /// The reference record of an indirectable pointer field whose word is `value`.
    mutating func pointedReference(_ field: UInt64, value: Int32, mask: Int32,
                                   position: SMPosition) throws -> SwiftMetadataReference {
        if value == 0 { return .init(declined: "nullReference") }
        let form = value & 1 == 0 ? "direct" : "indirect"
        do {
            let target = try indirectable(field, value, mask: mask)
            return try reference(target, form: form, position: position, level: 0).record
        } catch let declined as SMDeclined {
            var record = SwiftMetadataReference(declined: declined.reason)
            record.form = form
            return record
        }
    }
}
