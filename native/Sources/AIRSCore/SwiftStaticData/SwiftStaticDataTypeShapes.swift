/// Existential type shapes, their caches and Objective-C protocol references (contract §5.7 and §5.8).
extension SDShapes {
    /// A name without symbolic references starts at `address`.
    private mutating func isPlainName(_ address: UInt64, _ resolver: inout SMResolver) throws -> Bool {
        if let cached = plainNames[address] { return cached }
        var found = false
        // A name that has a length scans.
        if try nameLength(address, &resolver) != nil { found = try resolver.scan(address).references.isEmpty }
        plainNames[address] = found
        return found
    }

    /// Room for a record of `size` bytes at `address` in `__TEXT,__const`.
    func isConstant(_ address: UInt64, _ size: UInt64) -> Bool {
        guard address % 4 == 0, size <= UInt64(Int.max), let place = places.holding(address),
              place.name == "__TEXT,__const", place.end - address >= size else { return false }
        return image.isMapped(address, Int(size))
    }

    /// The shape at `address`; `unique` is the form of the control byte `0x0a`, the other that of `0x0b`.
    mutating func existentialShape(at address: UInt64, unique: Bool,
                                   _ resolver: inout SMResolver) throws -> SDCandidate? {
        let base: UInt64 = unique ? 0 : 4
        guard isConstant(address, base + 16) else { return nil }
        let flags = try image.word(address + base)
        let special = flags & 0xff
        let generalized = flags & 0x100 != 0, expressed = flags & 0x200 != 0
        guard special <= 2, flags & ~0x1bff == 0, expressed == (special == 2),
              generalized || flags & 0x1000 == 0 else { return nil }
        var at = base + 8
        /// The four u16 of a signature header; the last one is zero.
        func header() throws -> SwiftStaticData.Signature? {
            guard try image.half(address + at + 6) == 0 else { return nil }
            let found = SwiftStaticData.Signature(parameters: Int(try image.half(address + at)),
                                                  requirements: Int(try image.half(address + at + 2)),
                                                  keyArguments: Int(try image.half(address + at + 4)))
            at += 8
            return found
        }
        guard let requirement = try header() else { return nil }
        var signatures = [requirement]
        if generalized {
            guard isConstant(address, base + 24), let found = try header(), found.parameters >= 1 else { return nil }
            signatures.append(found)
        }
        let generalParameters = generalized ? signatures[1].parameters : 0
        guard requirement.parameters == generalParameters + 1 else { return nil }
        let typeExpression = at
        if expressed { at += 4 }
        // The descriptors of each list, or none when its parameters are implicit.
        let stored = [flags & 0x800 == 0 ? requirement.parameters : 0,
                      flags & 0x1000 == 0 ? generalParameters : 0]
        let unaligned = at + UInt64(stored[0] + stored[1])
        let requirementsAt = (unaligned + 3) & ~3
        let count = signatures.reduce(0) { $0 + $1.requirements }
        let size = requirementsAt + 12 * UInt64(count)
        guard isConstant(address, size) else { return nil }

        var result = SDCandidate(address: address, end: address + size,
                                 kind: unique ? "existentialShape" : "nonUniqueExistentialShape")
        result.flags = flags
        result.signatures = signatures
        if !unique {
            guard let cache = direct(address), isZeroCell(cache) else { return nil }
            result.links.append(.init(offset: 0, role: "uniqueCache", target: cache))
        }
        guard let type = direct(address + base + 4), try isPlainName(type, &resolver) else { return nil }
        result.links.append(.init(offset: base + 4, role: "existentialType", target: type))
        if expressed {
            guard let name = direct(address + typeExpression), try isPlainName(name, &resolver),
                  let length = try nameLength(name, &resolver), length >= 2,
                  try image.byte(name) == UInt8(ascii: "x") else { return nil }
            try resolver.work.add(length)
            for index in 1..<length where try image.byte(name + UInt64(index)) != UInt8(ascii: "m") { return nil }
            result.links.append(.init(offset: typeExpression, role: "typeExpression", target: name))
        }

        // The parameters that are key arguments, of each signature.
        var keys = [requirement.parameters, generalParameters]
        for list in 0..<2 where stored[list] > 0 {
            keys[list] = 0
            try resolver.work.add(stored[list])
            for _ in 0..<stored[list] {
                let descriptor = try image.byte(address + at)
                guard descriptor == 0 || descriptor == 0x80 else { return nil }
                if descriptor == 0x80 { keys[list] += 1 }
                at += 1
            }
        }
        try resolver.work.add(Int(requirementsAt - unaligned))
        for offset in unaligned..<requirementsAt where try image.byte(address + offset) != 0 { return nil }

        at = requirementsAt
        for (list, signature) in signatures.enumerated() {
            for _ in 0..<signature.requirements {
                guard let witnessed = try shapeRequirement(at: address, at, parameters: signature.parameters,
                                                           &result.links, &resolver) else { return nil }
                if witnessed { keys[list] += 1 }
                at += 12
            }
            guard signature.keyArguments == keys[list] else { return nil }
        }
        return result
    }

    /// Reads the requirement `at` bytes into the record at `start`; nil when it is not as stated, else whether
    /// it takes a key argument. `parameters` is the count of the signature of a shape; nil for a conditional
    /// requirement of a conformance (§5.9), which may also be a pack, a value or a same-shape requirement.
    mutating func shapeRequirement(at start: UInt64, _ at: UInt64, parameters: Int?, _ links: inout [SDLink],
                                   _ resolver: inout SMResolver) throws -> Bool? {
        try resolver.work.add(values: 1)
        let flags = try image.word(start + at)
        guard let subject = direct(start + at + 4), try nameLength(subject, &resolver) != nil else { return nil }
        links.append(.init(offset: at + 4, role: "requirementSubject", target: subject))
        let field = start + at + 8
        let conditional = parameters == nil
        let base = conditional ? flags & ~0x120 : flags
        // A protocol requirement is never a value requirement.
        if conditional, base == 0x80 || base == 0, flags & 0x100 != 0 { return nil }
        switch base {
        case 0x80, 0x00:
            let word = try image.word(field)
            let objectiveC = base == 0
            // A word whose offset is 0 is null, whatever its tags.
            guard word & ~3 != 0, (word & 2 != 0) == objectiveC,
                  let target = try? SMImage.add(field, Int(Int32(bitPattern: word & ~3))) else { return nil }
            var link: SDLink
            if word & 1 == 0 {
                guard inSegment(target) else { return nil }
                link = .init(offset: at + 8, role: "requirementProtocol", target: target)
            } else {
                guard let found = try indirectLink(at + 8, "requirementProtocol", slot: target, &resolver)
                else { return nil }
                link = found
            }
            if objectiveC { link.tag = 2 }
            links.append(link)
        case 0x01, 0x02, 0x04:
            guard base != 0x04 || conditional else { return nil }
            guard let type = direct(field), try nameLength(type, &resolver) != nil else { return nil }
            links.append(.init(offset: at + 8, role: "requirementType", target: type))
        case 0x05:
            let index = Int(try image.half(field)), set = try image.half(field + 2)
            guard index == 0xffff ? set == 0xfffe || set == 0xfffd
                    : index < (parameters ?? .max) && (1...3).contains(set) else { return nil }
        case 0x1f:
            guard try image.word(field) == 0 else { return nil }
        default: return nil
        }
        return base == 0x80
    }

    func existentialShapeCache(at address: UInt64) -> SDCandidate? {
        isZeroCell(address) ? SDCandidate(address: address, end: address + 8, kind: "existentialShapeCache") : nil
    }

    mutating func objcProtocolReference(at address: UInt64, _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard isConstant(address, 8), let slot = direct(address), slot % 8 == 0,
              try slotTarget(slot, &resolver) != nil, let name = direct(address + 4),
              try isPlainName(name, &resolver) else { return nil }
        var result = SDCandidate(address: address, end: address + 8, kind: "objcProtocolReference")
        result.links = [.init(offset: 0, role: "protocolSlot", target: slot),
                        .init(offset: 4, role: "protocolName", target: name)]
        return result
    }
}
