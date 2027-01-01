/// §5.3, the arguments of self: the generic arguments that a method reads out of the class metadata of the object
/// in x20.

extension SCBuilding {
    /// The methods with a receiver object whose class has argument words, each with those words.
    mutating func findSelfArguments(_ program: SDProgram, _ end: UInt64, _ data: [(start: UInt64, end: UInt64)],
                                    pointerSlots: [UInt64]) throws {
        var traits: [UInt64: Int] = [:]
        for (index, type) in metadata.types.enumerated() { traits[type.address] = index }
        var ofClass: [UInt64: Set<Int64>] = [:]
        var found: [UInt64: Set<Int64>] = [:]
        for (function, receiver) in receivers where receiver.instance {
            try resolver.work.add(values: 1)
            let words: Set<Int64>
            if let known = ofClass[receiver.type] {
                words = known
            } else {
                words = try argumentWords(receiver.type, traits)
                ofClass[receiver.type] = words
            }
            if !words.isEmpty { found[function] = words }
        }
        if found.isEmpty { return }
        // The relative words that lead to a method. Those of its own entries say what it is.
        var implementations = Set<UInt64>()
        for type in functions.types {
            try resolver.work.add(values: 1 + type.methods.count + type.overrides.count)
            for method in type.methods { implementations.insert(method.address &+ 4) }
            for entry in type.overrides { implementations.insert(entry.address &+ 8) }
        }
        for function in try worded(Set(found.keys), program, end, data, but: pointerSlots.sorted(),
                                   except: implementations).keys {
            found[function] = nil
        }
        selfArguments = found
    }

    /// The offsets in the class metadata of an object of `type`, or of a subclass, that hold metadata.
    private mutating func argumentWords(_ type: UInt64, _ positions: [UInt64: Int]) throws -> Set<Int64> {
        // The classes above a broken chain are not known.
        guard let first = tables.ofClass[type]?.first, !tables.all[first].chainBroken else { return [] }
        var parameters = Set<Int64>(), others = Set<Int64>()
        for address in [type] + tables.all[first].chain {
            try resolver.work.add(values: 1)
            guard types[address]?.kind == "class", let position = positions[address] else { return [] }
            let item = metadata.types[position]
            guard !item.traits.contains("resilientSuperclass"), !item.traits.contains("negativeImmediateMembers")
            else { return [] }
            guard let context = item.generic, !item.declined.contains(where: { $0.hasPrefix("generic:") })
            else { continue }
            try resolver.work.add(values: context.parameters.count + context.requirements.count)
            guard context.parameters.allSatisfy({ $0.kind != "pack" }),
                  context.requirements.allSatisfy({
                      $0.declined == "objcProtocolReference" || $0.declined == nil && $0.protocol?.declined == nil
                  }),
                  image.isMapped(address, 36) else { continue }
            let start = 8 * (Int64(try image.word(address + 28)) - Int64(try image.word(address + 32)))
            guard start >= 16, start <= 8 << 20 else { continue }
            var next = start
            for parameter in context.parameters where parameter.key {
                if parameter.kind == "type" { parameters.insert(next) } else { others.insert(next) }
                next += 8
            }
            for requirement in context.requirements
            where requirement.kind == "conformance" && requirement.key
                && requirement.declined != "objcProtocolReference" {
                others.insert(next)
                next += 8
            }
        }
        return parameters.subtracting(others)
    }

    /// Whether the term is `load(c, a)` with the class of self as `c` and an argument word `a`, in the method at
    /// `start`. The marks of the value are asked apart.
    func isSelfArgument(_ term: Int32, _ start: UInt64, _ flow: SCFlow) -> Bool {
        guard let words = selfArguments[start], case .load(let base, _, let offset, _) = flow.terms[term],
              words.contains(offset) else { return false }
        switch flow.terms[base] {
        case .load(let object, _, 0, _), .isa(let object, _): return flow.terms[object] == .arg(20)
        default: return false
        }
    }

    /// Whether the self argument `lane` steps down in `value` has no mark, and its class none but that of an isa.
    func hasPlainMarks(_ value: SCValue, _ lane: Int, _ flow: SCFlow) -> Bool {
        guard lane < 7, value.marks[lane] == 0 else { return false }
        let mark = value.marks[lane + 1]
        if mark == 0 { return true }
        guard flow.marks[Int(mark)].key == 2,
              case .blend(let of, 0x6ae1) = flow.terms[flow.marks[Int(mark)].modifier] else { return false }
        return flow.terms[of] == .arg(20)
    }
}
