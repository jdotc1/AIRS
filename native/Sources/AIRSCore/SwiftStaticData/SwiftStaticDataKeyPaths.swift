/// Key path patterns and what only they refer to (contract §5.4 and §5.5).
extension SDShapes {
    /// A multiple of 4 inside the code.
    func isCode(_ address: UInt64) -> Bool {
        guard address % 4 == 0, let code = places.code else { return false }
        return address >= code.address && address < code.end
    }

    /// In the memory range of a segment, zero-fill included.
    private func inSegment(_ address: UInt64) -> Bool {
        image.segments.contains { address >= $0.address && address - $0.address < $0.size }
    }

    /// The target of a pointer slot; nil when it does not resolve.
    func slotTarget(_ slot: UInt64, _ resolver: inout SMResolver) throws -> SMSlotTarget? {
        do { return try resolver.resolve(slot) } catch is SMDeclined { return nil }
    }

    /// The name that the tagged name at `field` leads to.
    private mutating func taggedName(_ field: UInt64, _ resolver: inout SMResolver) throws -> UInt64? {
        guard let word = try? image.word(field), word & 1 != 0,
              let target = try? SMImage.add(field, Int(Int32(bitPattern: word & ~1))),
              try nameLength(target, &resolver) != nil else { return nil }
        return target
    }

    /// The reference of a pointer slot that an indirect reference at `offset` names.
    private func indirectLink(_ offset: UInt64, _ role: String, slot: UInt64,
                              _ resolver: inout SMResolver) throws -> SDLink? {
        switch try slotTarget(slot, &resolver) {
        case .local(let target): SDLink(offset: offset, role: role, target: target, indirect: true, slot: slot)
        case .symbol(let name):
            SDLink(offset: offset, role: role, target: nil, symbol: name, indirect: true, slot: slot)
        case nil: nil
        }
    }

    /// An indirectable reference (M §4.2) whose word is not zero.
    private func indirectableLink(_ field: UInt64, _ offset: UInt64, _ role: String,
                                  _ resolver: inout SMResolver) throws -> SDLink? {
        guard let word = try? image.word(field), word != 0,
              let target = try? SMImage.add(field, Int(Int32(bitPattern: word & ~1))) else { return nil }
        if word & 1 == 0 { return inSegment(target) ? SDLink(offset: offset, role: role, target: target) : nil }
        return try indirectLink(offset, role, slot: target, &resolver)
    }

    mutating func keyPathPattern(at address: UInt64, _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard address % 8 == 0, let place = places.holding(address), place.name == "__TEXT,__const",
              place.end - address >= 24, image.isMapped(address, 24) else { return nil }
        let header = try image.word(address + 20)
        let size = UInt64(header & 0xff_ffff)
        // The tags of the two types are looked at first: they rule out most addresses.
        guard header & 0x7f00_0000 == 0, size % 4 == 0, place.end - address >= 24 + size,
              image.isMapped(address, Int(24 + size)),
              try image.word(address + 8) & 1 != 0, try image.word(address + 12) & 1 != 0,
              let root = try taggedName(address + 8, &resolver),
              let value = try taggedName(address + 12, &resolver) else { return nil }
        var result = SDCandidate(address: address, end: address + 24 + size, kind: "keyPathPattern")
        if try image.word(address) != 0 {
            guard let token = direct(address), isZeroCell(token) else { return nil }
            result.links.append(.init(offset: 0, role: "onceToken", target: token))
        }
        if try image.word(address + 4) != 0 {
            guard let environment = direct(address + 4), environment % 4 == 0, let names = places.names,
                  environment >= names.address, environment < names.end else { return nil }
            result.links.append(.init(offset: 4, role: "genericEnvironment", target: environment))
        }
        result.links.append(.init(offset: 8, role: "rootType", target: root, tag: 1))
        result.links.append(.init(offset: 12, role: "valueType", target: value, tag: 1))
        if try image.word(address + 16) != 0 {
            guard let string = direct(address + 16) else { return nil }
            do { _ = try resolver.string(string) } catch is SMDeclined { return nil }
            result.links.append(.init(offset: 16, role: "objcKeyPath", target: string))
        }
        if size == 0 { return result }
        return try components(&result, end: 24 + size, &resolver) ? result : nil
    }

    /// The components from offset 24 to `end`; false when they are not as stated.
    private mutating func components(_ result: inout SDCandidate, end: UInt64,
                                     _ resolver: inout SMResolver) throws -> Bool {
        let start = result.address
        var at: UInt64 = 24
        var external = false
        while true {
            guard end - at >= 4 else { return false }
            let header = try image.word(start + at)
            let kind = header >> 24, payload = header & 0xff_ffff
            guard header >> 31 == 0, !external || (1...3).contains(kind) else { return false }
            try resolver.work.add(values: 1)
            let offset = at
            at += 4
            external = false
            let name: String
            switch kind {
            case 0:
                name = "external"
                external = true
                let arguments = UInt64(payload)
                guard end - at >= 4, arguments <= (end - at - 4) / 4 else { return false }
                if try image.word(start + at) != 0 {
                    guard let link = try indirectableLink(start + at, at, "propertyDescriptor", &resolver)
                    else { return false }
                    result.links.append(link)
                }
                at += 4
                for _ in 0..<arguments {
                    try resolver.work.add(values: 1)
                    guard let type = try taggedName(start + at, &resolver) else { return false }
                    result.links.append(.init(offset: at, role: "externalArgument", target: type, tag: 1))
                    at += 4
                }
            case 1, 3:
                name = kind == 1 ? "struct" : "class"
                let field = payload & 0x7f_ffff
                if field >= 0x7f_fffd {
                    guard end - at >= 4 else { return false }
                    if field == 0x7f_fffd {
                        guard let link = try indirectableLink(start + at, at, "fieldOffset", &resolver)
                        else { return false }
                        result.links.append(link)
                    }
                    at += 4
                }
            case 2:
                name = "computed"
                guard try computed(&result, payload, &at, end: end, &resolver) else { return false }
            case 4:
                switch payload {
                case 0: name = "optionalChain"
                case 1: name = "optionalWrap"
                case 2: name = "optionalForce"
                default: return false
                }
            default: return false
            }
            result.components.append(.init(offset: offset, kind: name, header: header))
            // The component that an external one is followed by has no name before it.
            if external { continue }
            if at == end { return true }
            guard end - at >= 4, let type = try taggedName(start + at, &resolver) else { return false }
            result.links.append(.init(offset: at, role: "componentType", target: type, tag: 1))
            at += 4
        }
    }

    /// The body of a computed component.
    private mutating func computed(_ result: inout SDCandidate, _ flags: UInt32, _ at: inout UInt64, end: UInt64,
                                   _ resolver: inout SMResolver) throws -> Bool {
        let how = flags & 0xf, number = flags & 0x30_0000
        guard flags & ~0xf8_000f == 0, how <= 2, number != 0x30_0000, number == 0 || how == 0 else { return false }
        let start = result.address
        let words = 2 + (flags & 0x40_0000 != 0 ? 1 : 0) + (flags & 0x8_0000 != 0 ? 3 : 0)
        guard end - at >= UInt64(words * 4) else { return false }
        if number == 0 {
            guard let target = direct(start + at) else { return false }
            if how == 2 {
                guard let link = try indirectLink(at, "identifier", slot: target, &resolver) else { return false }
                result.links.append(link)
            } else {
                guard inSegment(target), how == 0 || isCode(target) else { return false }
                result.links.append(.init(offset: at, role: "identifier", target: target))
            }
        }
        at += 4
        func code(_ role: String) -> Bool {
            guard let target = direct(start + at), isCode(target) else { return false }
            result.links.append(.init(offset: at, role: role, target: target))
            at += 4
            return true
        }
        guard code("getter") else { return false }
        if flags & 0x40_0000 != 0 { guard code("setter") else { return false } }
        if flags & 0x8_0000 != 0 {
            guard code("argumentLayout") else { return false }
            if try image.word(start + at) != 0 {
                guard let witnesses = direct(start + at), try argumentWitnesses(at: witnesses, &resolver) != nil
                else { return false }
                result.links.append(.init(offset: at, role: "argumentWitnesses", target: witnesses))
            }
            at += 4
            guard code("argumentInitializer") else { return false }
        }
        return true
    }

    func onceToken(at address: UInt64) -> SDCandidate? {
        isZeroCell(address) ? SDCandidate(address: address, end: address + 8, kind: "keyPathOnceToken") : nil
    }

    func argumentWitnesses(at address: UInt64, _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard address % 8 == 0, let place = places.holding(address), !place.inText, place.end - address >= 32,
              image.isMapped(address, 32) else { return nil }
        var result = SDCandidate(address: address, end: address + 32, kind: "keyPathArgumentWitnesses")
        for (index, role) in ["destroy", "copy", "equals", "hash"].enumerated() {
            let offset = UInt64(index * 8)
            if index == 0, try image.quad(address) == 0 { continue }
            switch try slotTarget(address + offset, &resolver) {
            case .local(let target) where isCode(target):
                result.links.append(.init(offset: offset, role: role, target: target, width: 8, form: "absolute"))
            case .symbol(let name):
                result.links.append(.init(offset: offset, role: role, target: nil, symbol: name, width: 8,
                                          form: "bind"))
            default: return nil
            }
        }
        return result
    }

    mutating func genericEnvironment(at address: UInt64, _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard address % 4 == 0, let names = places.names, address >= names.address, address < names.end,
              names.end - address >= 4, image.isMapped(address, 4) else { return nil }
        let flags = try image.word(address)
        let levels = UInt64(flags & 0xfff), count = UInt64(flags >> 12 & 0xffff)
        let room = names.end - address
        guard levels > 0, flags >> 28 == 0, room >= 4 + 2 * levels,
              image.isMapped(address, Int(4 + 2 * levels)) else { return nil }
        try resolver.work.add(values: Int(levels))
        var parameters: UInt64 = 0
        for level in 0..<levels {
            let found = UInt64(try image.half(address + 4 + 2 * level))
            guard found >= parameters else { return nil }
            parameters = found
        }
        let unaligned = 4 + 2 * levels + parameters
        let requirements = (unaligned + 3) & ~3
        let size = requirements + 12 * count
        guard room >= size, image.isMapped(address, Int(size)) else { return nil }
        try resolver.work.add(Int(parameters))
        for at in unaligned..<requirements where try image.byte(address + at) != 0 { return nil }
        var links: [SDLink] = []
        var last = -1
        var at = requirements
        for _ in 0..<count {
            guard try requirement(at: address, at, &links, &last, &resolver) else { return nil }
            at += 12
        }
        // The requirements that the count leaves out: one for each parameter that suppresses a protocol.
        while room >= at + 12, image.isMapped(address, Int(at + 12)), [5, 0x25].contains(try image.word(address + at)) {
            let index = Int(try image.half(address + at + 8)), set = try image.half(address + at + 10)
            guard index > last, UInt64(index) < parameters, (1...3).contains(set),
                  try requirement(at: address, at, &links, &last, &resolver) else { break }
            at += 12
        }
        var result = SDCandidate(address: address, end: address + at, kind: "genericEnvironment")
        result.links = links
        result.parameters = Int(parameters)
        result.requirements = Int((at - requirements) / 12)
        return result
    }

    /// Reads the requirement `at` bytes into the environment at `start`; false when it does not fit, and then
    /// `links` and `last` keep their values. `last` is the highest parameter that a requirement of kind 5 names.
    private mutating func requirement(at start: UInt64, _ at: UInt64, _ links: inout [SDLink], _ last: inout Int,
                                      _ resolver: inout SMResolver) throws -> Bool {
        try resolver.work.add(values: 1)
        let flags = try image.word(start + at)
        let kind = flags & 0x1f
        guard flags & ~0x1bf == 0, [0, 1, 2, 4, 5, 31].contains(kind), let subject = direct(start + at + 4),
              try nameLength(subject, &resolver) != nil else { return false }
        var second: SDLink?
        switch kind {
        case 1, 2, 4:
            guard let type = direct(start + at + 8), try nameLength(type, &resolver) != nil else { return false }
            second = .init(offset: at + 8, role: "requirementType", target: type)
        case 0:
            guard try image.word(start + at + 8) & 2 == 0,
                  let link = try indirectableLink(start + at + 8, at + 8, "requirementProtocol", &resolver)
            else { return false }
            second = link
        case 5:
            let index = Int(try image.half(start + at + 8))
            if index != 0xffff { last = max(last, index) }
        default: break
        }
        links.append(.init(offset: at + 4, role: "requirementSubject", target: subject))
        if let second { links.append(second) }
        return true
    }
}
