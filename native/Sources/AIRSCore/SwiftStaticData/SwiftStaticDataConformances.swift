/// Protocol conformance descriptors (contract §5.9).
extension SDShapes {
    /// The descriptor at `address`; `traits` are the names that M gives to its flags.
    mutating func conformance(at address: UInt64, traits: [String],
                              fill: (UInt64, Int, inout SMWork) throws -> (reason: String?, rows: [[SDFact.Field]]),
                              _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard isConstant(address, 16) else { return nil }
        let flags = try image.word(address + 12)
        let kind = flags >> 3 & 7
        guard flags & 0x00f0_0007 == 0, kind <= 2 else { return nil }
        let generic = flags & 1 << 17 != 0
        var links: [SDLink] = []

        guard var found = try indirectableLink(address, 0, "protocol", &resolver) else { return nil }
        found.targetKind = "protocolDescriptor"
        links.append(found)

        guard let type = direct(address + 4) else { return nil }
        // A conformance of a protocol belongs to an extension.
        let described = flags & 1 << 18 != 0 ? "contextDescriptor" : "typeDescriptor"
        switch kind {
        case 0:
            guard inSegment(type) else { return nil }
            links.append(.init(offset: 4, role: "conformingType", target: type, targetKind: described))
        case 1:
            guard var link = try indirectLink(4, "conformingType", slot: type, &resolver) else { return nil }
            link.targetKind = described
            links.append(link)
        default:
            do { guard !(try resolver.string(type)).isEmpty else { return nil } } catch is SMDeclined { return nil }
            links.append(.init(offset: 4, role: "conformingType", target: type))
        }

        if try image.word(address + 8) != 0 {
            guard let table = direct(address + 8), inSegment(table) else { return nil }
            links.append(.init(offset: 8, role: "witnessTable", target: table, targetKind: "witnessTable"))
        } else if !generic {
            return nil
        }

        var at: UInt64 = 16
        /// The offset of the next `size` bytes of the record; nil when they are not there.
        func take(_ size: UInt64) -> UInt64? {
            guard isConstant(address, at + size) else { return nil }
            defer { at += size }
            return at
        }

        if flags & 1 << 6 != 0 {
            guard let part = take(4),
                  var link = try indirectableLink(address + part, part, "retroactiveContext", &resolver)
            else { return nil }
            link.targetKind = "contextDescriptor"
            links.append(link)
        }

        let conditions = Int(flags >> 8 & 0xff)
        for _ in 0..<conditions {
            guard let part = take(12),
                  try shapeRequirement(at: address, part, parameters: nil, &links, &resolver) != nil
            else { return nil }
        }

        let packs = Int(flags >> 24)
        for _ in 0..<packs {
            try resolver.work.add(values: 1)
            guard let part = take(8), try image.half(address + part) <= 1,
                  try image.half(address + part + 6) == 0 else { return nil }
        }

        var witnesses = 0
        if flags & 1 << 16 != 0 {
            guard let part = take(4) else { return nil }
            let count = try image.word(address + part)
            // The pairs are all there before any is read.
            guard count >= 1, isConstant(address, at + 8 * UInt64(count)) else { return nil }
            witnesses = Int(count)
            for _ in 0..<witnesses {
                // Overlapping descriptors can share one long list, and each reads all of it.
                try resolver.work.add(values: 4)
                guard let pair = take(8),
                      var requirement = try indirectableLink(address + pair, pair, "witnessRequirement", &resolver)
                else { return nil }
                requirement.targetKind = "protocolRequirement"
                links.append(requirement)
                let field = address + pair + 4
                let word = try image.word(field)
                guard word & ~1 != 0, let witness = try? SMImage.add(field, Int(Int32(bitPattern: word & ~1))),
                      inSegment(witness) else { return nil }
                links.append(.init(offset: pair + 4, role: "witness", target: witness,
                                   tag: word & 1 == 0 ? nil : 1))
            }
        }

        var instantiation: SwiftStaticData.Instantiation?
        if generic {
            guard let part = take(12) else { return nil }
            let words = try image.half(address + part), doubled = try image.half(address + part + 2)
            guard doubled & 1 != 0 else { return nil }
            instantiation = .init(words: Int(words), privateWords: Int(doubled >> 1))
            if try image.word(address + part + 4) != 0 {
                guard let code = direct(address + part + 4), isCode(code) else { return nil }
                links.append(.init(offset: part + 4, role: "instantiator", target: code))
                let found = try fill(code, Int(words), &resolver.work)
                instantiation?.filledReason = found.reason
                if found.reason == nil { instantiation?.filled = found.rows }
            }
            if try image.word(address + part + 8) != 0 {
                guard let data = direct(address + part + 8), inSegment(data) else { return nil }
                links.append(.init(offset: part + 8, role: "privateData", target: data))
            }
        }

        if flags & 1 << 19 != 0 {
            guard let part = take(8), let actor = direct(address + part), try nameLength(actor, &resolver) != nil,
                  var link = try indirectableLink(address + part + 4, part + 4, "globalActorConformance",
                                                  &resolver)
            else { return nil }
            links.append(.init(offset: part, role: "globalActor", target: actor))
            link.targetKind = "conformanceDescriptor"
            links.append(link)
        }

        var result = SDCandidate(address: address, end: address + at, kind: "conformanceDescriptor")
        result.links = links
        result.traits = traits
        result.requirements = conditions == 0 ? nil : conditions
        result.packs = packs == 0 ? nil : packs
        result.witnesses = witnesses == 0 ? nil : witnesses
        result.instantiation = instantiation
        return result
    }
}
