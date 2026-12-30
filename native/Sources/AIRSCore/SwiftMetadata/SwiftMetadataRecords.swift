import Foundation

extension SMReading {
    // MARK: Protocols

    mutating func protocolRecord(_ record: UInt64) throws {
        let value = Int32(bitPattern: try image.word(record))
        guard value != 0 else { throw SMDeclined("nullReference") }
        guard value & 2 == 0 else { throw SMDeclined("protocolRecordBit") }
        var address = try SMImage.add(record, Int(value & ~3))
        if value & 1 != 0 {
            guard case .local(let target) = try resolver.pointers.resolve(address) else {
                throw SMDeclined("importedProtocolRecord")
            }
            address = target
        }
        guard seenProtocols.insert(address).inserted else { throw SMDeclined("duplicateRecord") }
        let context = try resolver.context(address, level: 0)
        guard context.kind == 3 else { throw SMDeclined("contextKind:\(context.kind)") }

        let flags = try image.word(address)
        var entry = SwiftMetadataProtocol(address: address, name: try resolver.graph.text(context.node), flags: flags)
        entry.module = context.module
        entry.private = context.isPrivate
        let specific = flags >> 16
        entry.classConstrained = specific & 1 == 0
        entry.resilient = specific & 2 != 0
        var unrecognized = specific & 0xff00
        if specific >> 2 & 0x3f == 1 { entry.special = "error" } else { unrecognized |= specific & 0xfc }
        var declined: [String] = []
        if unrecognized != 0 {
            entry.unrecognizedFlags = unrecognized << 16
            declined.append("requirementSignature:unrecognizedFlags")
        } else {
            var part = "requirementSignature"
            do {
                let signatureCount = Int(try image.word(address + 12))
                let requirementCount = Int(try image.word(address + 16))
                var position = smStep(address, 24)
                guard signatureCount <= image.bytes.count / 12, image.isMapped(position, signatureCount * 12) else {
                    throw SMDeclined("unmappedAddress")
                }
                entry.requirementSignature = try requirements(position, count: signatureCount)
                position = smStep(position, signatureCount * 12)
                part = "requirements"
                guard requirementCount <= image.bytes.count / 8, image.isMapped(position, requirementCount * 8) else {
                    throw SMDeclined("unmappedAddress")
                }
                try SMBudget.require(requirementCount <= SMBudget.items)
                var early = SMBudget()
                var associated: [Int] = []
                for index in 0..<requirementCount {
                    if index & 63 == 0 { try Task.checkCancellation() }
                    let requirement = try protocolRequirement(position + UInt64(index * 8), index: index)
                    if requirement.kind == "associatedType" { associated.append(index) }
                    try early.add(requirement.json)
                    entry.requirements.append(requirement)
                }
                part = "associatedTypes"
                var names: [String] = []
                if let list = try resolver.direct(address + 20) {
                    let text = try resolver.string(list)
                    if !text.isEmpty {
                        let parts = text.utf8.split(separator: 32, omittingEmptySubsequences: false)
                        try SMBudget.require(parts.count <= SMBudget.items)
                        guard !parts.contains(where: \.isEmpty) else { throw SMDeclined("associatedTypeNames") }
                        names = parts.map { String(decoding: $0, as: UTF8.self) }
                    }
                }
                guard names.count == associated.count else { throw SMDeclined("associatedTypeNames") }
                entry.associatedTypes = names
                for (name, index) in zip(names, associated) { entry.requirements[index].associatedType = name }
            } catch let failure as SMDeclined {
                declined.append(part + ":" + failure.reason)
            }
        }
        entry.declined = Self.sorted(declined)
        try budget.add(entry.json)
        result.protocols.append(entry)
    }

    private mutating func protocolRequirement(_ at: UInt64, index: Int) throws -> SwiftMetadataProtocolRequirement {
        var entry = SwiftMetadataProtocolRequirement(index: index)
        let flags = try image.word(at)
        let kind = Int(flags & 0xf)
        let kinds = ["baseProtocol", "method", "init", "getter", "setter", "readCoroutine", "modifyCoroutine",
                     "associatedType", "associatedConformance"]
        guard kind < kinds.count else { entry.declined = "requirementKind:\(kind)"; return entry }
        entry.kind = kinds[kind]
        entry.instance = flags & 0x10 != 0
        var unrecognized = flags & 0xffc0
        if flags & 0x20 != 0 {
            switch kind {
            case 1...4: entry.async = true
            case 5, 6: entry.calleeAllocated = true
            default: unrecognized |= 0x20
            }
        }
        if unrecognized != 0 {
            entry.unrecognizedFlags = unrecognized
            entry.declined = "unrecognizedFlags"
            return entry
        }
        do {
            guard var target = try resolver.direct(at + 4) else { return entry }
            if kind == 7 && target & 1 != 0 {
                entry.defaultType = try resolver.typeRef(target & ~1)
                return entry
            }
            if kind == 8 { target &= ~1 }
            guard image.isMapped(target, 1) else { throw SMDeclined("unmappedAddress") }
            entry.default = target
        } catch let failure as SMDeclined {
            entry.declined = failure.reason
        }
        return entry
    }

    // MARK: Conformances

    mutating func conformance(_ record: UInt64) throws {
        let value = Int32(bitPattern: try image.word(record))
        guard value != 0 else { throw SMDeclined("nullReference") }
        let address = try SMImage.add(record, Int(value))
        guard seenConformances.insert(address).inserted else { throw SMDeclined("duplicateRecord") }
        try image.requireRecord(address, 16)
        let flags = try image.word(address + 12)
        var entry = SwiftMetadataConformance(address: address, flags: flags)
        var declined: [String] = []
        let protocolWord = Int32(bitPattern: try image.word(address))
        entry.protocol = try resolver.pointedReference(address, value: protocolWord, mask: 1, position: .protocolOnly)
        entry.type = try typeDescriptor(address + 4, kind: Int(flags >> 3 & 7))
        do {
            if let table = try resolver.direct(address + 8) {
                guard image.isMapped(table, 1) else { throw SMDeclined("unmappedAddress") }
                entry.witnessTable = table
            }
        } catch let failure as SMDeclined {
            declined.append("witnessTable:" + failure.reason)
        }
        let traits: [(UInt32, String)] = [(6, "retroactive"), (7, "synthesizedNonunique"), (16, "resilientWitnesses"),
                                          (17, "genericWitnessTable"), (18, "conformanceOfProtocol"),
                                          (19, "globalActorIsolation")]
        entry.traits = Self.sorted(traits.filter { flags & (1 << $0.0) != 0 }.map(\.1))
        let unrecognized = flags & 0x00f0_0007
        if unrecognized != 0 {
            entry.unrecognizedFlags = unrecognized
            declined.append("trailing:unrecognizedFlags")
        } else if let failure = try trailing(&entry, after: smStep(address, 16)) {
            declined.append(failure)
        }
        entry.declined = Self.sorted(declined)
        try budget.add(entry.json)
        result.conformances.append(entry)
    }

    private mutating func typeDescriptor(_ field: UInt64, kind: Int) throws -> SwiftMetadataReference {
        guard kind <= 2 else { return .init(declined: "typeReferenceKind:\(kind)") }
        let value = Int32(bitPattern: try image.word(field))
        guard value != 0 else { return .init(declined: "nullReference") }
        var record = SwiftMetadataReference()
        record.form = kind == 1 ? "indirect" : "direct"
        if kind == 2 { record.kind = "objcClass" }
        do {
            var target = SMSlotTarget.local(try SMImage.add(field, Int(value)))
            guard case .local(let address) = target else { return record }
            if kind == 2 {
                if image.isMapped(address, 1) { record.address = address }
                let name = try resolver.string(address)
                guard !name.isEmpty else { throw SMDeclined("emptyName") }
                record.name = "__C." + name
                return record
            }
            if kind == 1 { target = try resolver.pointers.resolve(address) }
            return try resolver.reference(target, form: kind == 1 ? "indirect" : "direct",
                                          position: .typeDescriptor, level: 0).record
        } catch let failure as SMDeclined {
            record.declined = failure.reason
            return record
        }
    }

    /// The parts that the flags announce. The result is the one part that could not be read.
    private mutating func trailing(_ entry: inout SwiftMetadataConformance, after start: UInt64) throws -> String? {
        let flags = entry.flags
        var position = start
        if flags & 0x40 != 0 {
            guard image.isMapped(position, 4) else { return "trailing:unmappedAddress" }
            let value = Int32(bitPattern: try image.word(position))
            entry.retroactiveContext = try resolver.pointedReference(position, value: value, mask: 1, position: .any)
            position = smStep(position, 4)
        }
        let conditions = Int(flags >> 8 & 0xff)
        if conditions > 0 {
            guard image.isMapped(position, conditions * 12) else { return "conditions:unmappedAddress" }
            entry.conditions = try requirements(position, count: conditions)
            position = smStep(position, conditions * 12)
        }
        position = smStep(position, Int(flags >> 24) * 8)
        if flags & (1 << 16) != 0 {
            guard image.isMapped(position, 4) else { return "witnesses:unmappedAddress" }
            position = smStep(position, 4 + 8 * Int(try image.word(position)))
        }
        if flags & (1 << 17) != 0 { position = smStep(position, 12) }
        if flags & (1 << 19) != 0 {
            guard image.isMapped(position, 8) else { return "globalActor:unmappedAddress" }
            entry.globalActor = try resolver.pointedTypeRef(position)
        }
        return nil
    }

    // MARK: Associated types, built-in layouts and unattached fields

    mutating func associated(_ address: UInt64, count: Int) throws {
        let conforming = try resolver.pointedTypeRef(address)
        let protocolType = try resolver.pointedTypeRef(address + 4, allow: .protocolOnly)
        try SMBudget.require(count <= SMBudget.items)
        var early = SMBudget()
        var types: [SwiftMetadataAssociated] = []
        for index in 0..<count {
            if index & 63 == 0 { try Task.checkCancellation() }
            let at = smStep(address, 16 + index * 8)
            var name: String?
            var declined: String?
            do {
                let text = try resolver.string(try resolver.requiredDirect(at))
                guard !text.isEmpty else { throw SMDeclined("emptyName") }
                name = text
            } catch let failure as SMDeclined {
                declined = failure.reason
            }
            let entry = SwiftMetadataAssociated(name: name, type: try resolver.pointedTypeRef(at + 4), declined: declined)
            try early.add(entry.json)
            types.append(entry)
        }
        let entry = SwiftMetadataAssociatedTypes(address: address, conforming: conforming,
                                                 protocolType: protocolType, types: types)
        try budget.add(entry.json)
        result.associatedTypes.append(entry)
    }

    mutating func builtin(_ address: UInt64) throws {
        let word = try image.word(address + 8)
        guard word & ~0x1_ffff == 0 else { throw SMDeclined("builtinFlags") }
        let entry = SwiftMetadataBuiltinLayout(
            address: address, type: try resolver.pointedTypeRef(address), size: Int(try image.word(address + 4)),
            alignment: Int(word & 0xffff), stride: Int(try image.word(address + 12)),
            extraInhabitants: Int(try image.word(address + 16)), bitwiseTakable: word & 0x1_0000 != 0)
        try budget.add(entry.json)
        result.builtinLayouts.append(entry)
    }

    /// A walked field descriptor whose entries are known to lie inside the section.
    mutating func fieldDescriptor(_ address: UInt64, count: Int) throws {
        let kinds = ["struct", "class", "enum", "multiPayloadEnum", "protocol", "classProtocol", "objcProtocol",
                     "objcClass"]
        let kind = Int(try image.half(address + 8))
        guard kind < kinds.count else { throw SMDeclined("fieldKind") }
        if namedDescriptors.contains(address) { return }
        let type = try resolver.pointedTypeRef(address, allow: .typeOrProtocol)
        let superclass = try image.word(address + 4) == 0 ? nil : try resolver.pointedTypeRef(address + 4)
        let entry = SwiftMetadataUnattachedFields(
            address: address, kind: kinds[kind], type: type, superclass: superclass,
            fields: try fields(smStep(address, 16), count: count, nullTypeAllowed: true))
        try budget.add(entry.json)
        result.unattachedFields.append(entry)
    }
}
