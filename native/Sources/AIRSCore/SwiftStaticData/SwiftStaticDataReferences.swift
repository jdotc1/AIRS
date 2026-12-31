/// A section through whose slots code reaches selectors, classes and protocols (contract §2).
struct SDReferencePlace {
    enum Section: String, CaseIterable {
        case selectors = "__objc_selrefs", classes = "__objc_classrefs", superclasses = "__objc_superrefs",
             protocols = "__objc_protorefs", offsets = "__got"
    }

    let section: Section
    let place: SDPlace
}

/// The Objective-C references of an image (contract §5.16).
struct SDObjCReferences {
    /// The first `__objc_methname` of `__TEXT`, when it holds zero-terminated strings and all of it is mapped.
    private let names: Range<UInt64>?
    /// What the lists of the image list, each with the lowest slot that does.
    private var classes: [UInt64: UInt64] = [:]
    private var protocols: [UInt64: UInt64] = [:]
    /// The first eight bytes of a listed class, each with the lowest list slot of its classes.
    private var metaclasses: [UInt64: UInt64] = [:]
    /// The selector that starts at each address that was looked at, or nil.
    private var selectors: [UInt64: String?] = [:]

    init(_ image: SMImage, slots: [SDSlot], _ work: inout SMWork) throws {
        names = image.zeroTerminatedStrings("__objc_methname")?.range
        let text = Array("__TEXT".utf8)
        let classLists = [Array("__objc_classlist".utf8), Array("__objc_nlclslist".utf8)]
        let protocolList = Array("__objc_protolist".utf8)
        for section in image.sections where section.segmentName != text {
            let isClass = classLists.contains(section.name)
            let segment = image.segments[section.segment]
            guard isClass || section.name == protocolList, section.size > 0,
                  section.size <= .max - section.address, section.address >= segment.address,
                  section.address - segment.address <= segment.size,
                  section.size <= segment.size - (section.address - segment.address) else { continue }
            let end = section.address + section.size
            var index = Self.first(slots, from: section.address)
            while index < slots.count, slots[index].address < end {
                try work.add(values: 1)
                let slot = slots[index]
                index += 1
                guard (slot.address - section.address) % 8 == 0, end - slot.address >= 8,
                      case .local(let target)? = slot.target else { continue }
                if isClass {
                    classes[target] = min(classes[target] ?? .max, slot.address)
                } else {
                    protocols[target] = min(protocols[target] ?? .max, slot.address)
                }
            }
        }
        // With authentication or without.
        for (listed, list) in classes {
            try work.add(values: 1)
            let index = Self.first(slots, from: listed)
            guard index < slots.count, slots[index].address == listed,
                  case .local(let target)? = slots[index].target else { continue }
            metaclasses[target] = min(metaclasses[target] ?? .max, list)
        }
    }

    /// The position of the first slot at or after `address`.
    private static func first(_ slots: [SDSlot], from address: UInt64) -> Int {
        var low = 0, high = slots.count
        while low < high {
            let middle = (low + high) / 2
            if slots[middle].address < address { low = middle + 1 } else { high = middle }
        }
        return low
    }

    /// The record of the eight bytes at `address` in `found`, when they are a slot as §5.16 states it.
    mutating func record(at address: UInt64, in found: SDReferencePlace, slots: [SDSlot],
                         _ resolver: inout SMResolver) throws -> SDCandidate? {
        let image = resolver.image
        guard address % 8 == 0, found.place.end - address >= 8, image.isMapped(address, 8) else { return nil }
        let index = Self.first(slots, from: address)
        guard index < slots.count, slots[index].address == address,
              index == 0 || address - slots[index - 1].address >= 8,
              index + 1 == slots.count || slots[index + 1].address - address >= 8,
              let slot = slots[index].target else { return nil }
        // The top bit of a slot of the format 12 says that it is signed.
        if resolver.pointers.chainFormat(address) == 12, try image.quad(address) >> 63 != 0 { return nil }

        var kind = "classReference", role = "class"
        var bound: String?
        var reached: UInt64?
        var provenBy: [UInt64] = []
        var selector: String?
        switch slot {
        case .symbol(let symbol):
            func begins(_ prefix: String) -> Bool {
                symbol.utf8.starts(with: prefix.utf8) && symbol.utf8.count > prefix.utf8.count
            }
            switch found.section {
            case .classes, .offsets:
                guard begins("OBJC_CLASS_$_") else { return nil }
            case .superclasses:
                if begins("OBJC_METACLASS_$_") {
                    role = "metaclass"
                } else if !begins("OBJC_CLASS_$_") {
                    return nil
                }
            case .selectors, .protocols:
                return nil
            }
            bound = symbol
        case .local(let target):
            switch found.section {
            case .selectors:
                guard let text = try self.selector(at: target, image, &resolver.work) else { return nil }
                (kind, role, selector) = ("selectorReference", "selector", text)
            case .classes:
                guard let list = classes[target] else { return nil }
                provenBy = [list]
            case .superclasses:
                if let list = metaclasses[target] {
                    (role, provenBy) = ("metaclass", [list])
                } else if let list = classes[target] {
                    provenBy = [list]
                } else {
                    return nil
                }
            case .protocols:
                guard let list = protocols[target] else { return nil }
                (kind, role, provenBy) = ("protocolReference", "protocol", [list])
            case .offsets:
                return nil
            }
            reached = target
        }
        var link = SDLink(offset: 0, role: role, target: reached, width: 8, form: bound == nil ? "absolute" : "bind")
        link.symbol = bound
        // A symbol has no kind.
        link.targetKind = reached == nil ? nil : "data"
        var result = SDCandidate(address: address, end: address + 8, kind: kind)
        result.links = [link]
        result.provenBy = provenBy
        result.selector = selector
        return result
    }

    /// The text from `address` to the first zero byte, when it is a selector. Each byte of one that starts as
    /// a selector is a unit of work, once, and no two such texts share a byte.
    private mutating func selector(at address: UInt64, _ image: SMImage, _ work: inout SMWork) throws -> String? {
        if let known = selectors[address] { return known }
        var found: String?
        if let names, names.contains(address),
           address == names.lowerBound || (try? image.byte(address - 1)) == 0 {
            var end = address
            var text: [UInt8] = []
            while end < names.upperBound, let byte = try? image.byte(end) {
                try work.add(1)
                if byte == 0 {
                    if !text.isEmpty { found = String(validating: text, as: UTF8.self) }
                    break
                }
                text.append(byte)
                end += 1
            }
        }
        selectors[address] = .some(found)
        return found
    }
}
