/// §5.3: the convention of a value witness call.

/// What a function says about the metadata that it handles.
struct SCUses {
    /// The terms that it uses as metadata at a call.
    var used: [Int32] = []
    /// The tables whose size word is the size of a stack block of it.
    var sized: [Int32] = []
}

/// One entry of `kept`: a value, by its place among `target`, `table` and `type`, and a load of it.
private struct SCKept: Hashable {
    let load: UInt64
    let slot: Int64
    let name: Int
}

extension SCBuilding {
    private static let roles: [Int64: (role: String, register: Int, discriminator: UInt64)] = [
        0x00: ("initializeBufferWithCopyOfBuffer", 2, 0xda4a), 0x08: ("destroy", 1, 0x04f8),
        0x10: ("initializeWithCopy", 2, 0xe3ba), 0x18: ("assignWithCopy", 2, 0x8751),
        0x20: ("initializeWithTake", 2, 0x48d8), 0x28: ("assignWithTake", 2, 0xefda),
        0x30: ("getEnumTagSinglePayload", 2, 0x60f0), 0x38: ("storeEnumTagSinglePayload", 3, 0xa0d1),
        0x58: ("getEnumTag", 1, 0xa3b5), 0x60: ("destructiveProjectEnumData", 1, 0x041d),
        0x68: ("destructiveInjectEnumTag", 2, 0xb2e4)
    ]

    /// Sets `convention` or `conventionReason` when the target has the form of a value witness.
    mutating func convention(_ call: inout SwiftSlotCalls.Call, _ site: SCSite, _ start: UInt64,
                             _ uses: SCUses, _ flow: inout SCFlow) throws {
        guard case .load(let table, let offset, _) = flow.terms[site.target.term],
              case .load(let metadata, -8, _) = flow.terms[table] else { return }
        try resolver.work.add(values: 1 + uses.used.count + uses.sized.count)
        let arm64e = self.metadata.image.architecture == "arm64e"
        guard let role = Self.roles[offset], !arm64e || signsSlot(site, table, offset, role.discriminator, &flow)
        else { call.conventionReason = "slotNotAFunction"; return }
        if arm64e {
            let mark = site.target.marks[1]
            let front = flow.sum(SCValue(term: metadata), UInt64(bitPattern: -8)).term
            guard mark != 0, flow.marks[Int(mark)].key == 2, front != 0,
                  case .blend(let of, 0x2e3f) = flow.terms[flow.marks[Int(mark)].modifier], of == front
            else { call.conventionReason = "typeNotProven"; return }
        } else if site.target.marks[1] != 0 {
            // Outside arm64e the table carries no mark.
            call.conventionReason = "typeNotProven"
            return
        }

        let own = valueWitnesses[start]
        let used = Set(uses.used)
        /// Whether the words of what `term` points to do not change: metadata or a witness table.
        func holds(_ term: Int32) -> Bool {
            switch flow.terms[term] {
            case .metadata, .witness: return true
            case .address(let address): return tables.protocolWitness[address] != nil
            case .arg(let register):
                if let own, own.register == register { return true }
                switch passed[SCArgument(function: start, register: register)] {
                case .types?, .otherType?, .tables?, .witness?: return true
                default: break
                }
            default: break
            }
            return used.contains(term) || genericArgument(term, own, flow) != nil
        }
        /// The value of a term, whichever load gave it; nil when it is not the same value each time.
        func value(_ term: Int32) -> String? {
            switch flow.terms[term] {
            case .arg(let register): return "a\(register)"
            case .stackArg(let slot): return "s\(slot)"
            case .metadata, .witness: return "t\(term)"
            case .address(let address): return "w\(address)"
            case .load(let base, let offset, _):
                guard holds(base), let inner = value(base) else { return nil }
                return "\(inner) \(offset)"
            default: return nil
            }
        }

        var origin: String?
        if case .metadata = flow.terms[metadata] { origin = "metadata" }
        else if let own, flow.terms[metadata] == .arg(own.register) { origin = "ownMetadata" }
        else if genericArgument(metadata, own, flow) == true { origin = "genericArgument" }
        else if case .arg(let register) = flow.terms[metadata] {
            switch passed[SCArgument(function: start, register: register)] {
            case .types?, .otherType?: origin = "passed"
            default: break
            }
        }
        var sized = false
        if let wanted = value(metadata) {
            sized = uses.sized.contains { table in
                guard case .load(let of, -8, _) = flow.terms[table] else { return false }
                return value(of) == wanted
            }
            if origin == nil, uses.used.contains(where: { value($0) == wanted }) { origin = "typeParameter" }
        }
        if origin == nil && sized { origin = "stackSize" }
        guard let origin else { call.conventionReason = "typeNotProven"; return }

        guard site.last.count == 3, site.last[role.register - 1].term == metadata else {
            call.conventionReason = "typeNotPassed"
            return
        }
        let passing = site.last[role.register - 1]

        var root = metadata
        var offsets: [Int64] = []
        while case .load(let base, let offset, _) = flow.terms[root] {
            offsets.append(offset)
            root = base
        }
        // Two calls of an accessor give one term and can give two types: the pointer, two loads further from
        // the metadata, and the register must come from the same one source.
        if case .metadata = flow.terms[root] {
            let number = offsets.count < 6 ? passing.from[offsets.count] : 0
            guard number != 0, site.target.from[offsets.count + 2] == number else {
                call.conventionReason = "typeNotPassed"
                return
            }
        }
        // The one source of the metadata, and the loads from there to it.
        var source = SwiftSlotCalls.Convention.Source(root: "", loads: offsets.reversed())
        switch flow.terms[root] {
        case .arg(let register): source.root = "argument"; source.register = register
        case .stackArg(let slot): source.root = "stackArgument"; source.slot = slot
        case .address(let address): source.root = "address"; source.address = address
        case .metadata, .witness:
            // Paths that have it from two places leave no one source to state.
            let number = offsets.count < 8 ? passing.from[offsets.count] : 0
            guard number != 0 else { call.conventionReason = "typeNotProven"; return }
            switch flow.sources[Int(number) - 1] {
            case .address(let address): source.root = "address"; source.address = address
            case .symbol(let symbol, _): source.root = "result"; source.symbol = symbol
            case .function(let function, _): source.root = "result"; source.function = function
            }
        default:
            call.conventionReason = "typeNotProven"
            return
        }

        // Each reload of the pointer (lane 0 of the target), of the table (lane 1) and of the metadata, on the
        // way to the load of the table (lane 2) and in the register that the witness takes.
        var found: [SCKept: Set<UInt64>] = [:]
        for (name, first) in [(0, site.target.kept[0]), (1, site.target.kept[1]), (2, site.target.kept[2]),
                              (2, passing.kept[0])] {
            var number = first
            while number != 0 {
                try resolver.work.add(values: 1)
                let reload = flow.reloads[number]
                found[SCKept(load: reload.load, slot: reload.slot, name: name), default: []].formUnion(reload.stores)
                number = reload.before
            }
        }
        let names = ["target", "table", "type"]
        let kept = found.sorted {
            ($0.key.load, $0.key.slot, $0.key.name) < ($1.key.load, $1.key.slot, $1.key.name)
        }.map {
            SwiftSlotCalls.Convention.Kept(value: names[$0.key.name], slot: $0.key.slot, stores: $0.value.sorted(),
                                           load: $0.key.load)
        }
        call.convention = .init(role: role.role, origin: origin, stackSize: sized, register: role.register,
                                metadataFrom: source, kept: kept)
    }

    /// Whether the pointer is authenticated as the ABI says: with the key IA and the address of its slot with
    /// the discriminator of the witness.
    private func signsSlot(_ site: SCSite, _ table: Int32, _ offset: Int64, _ discriminator: UInt64,
                           _ flow: inout SCFlow) -> Bool {
        let slot = flow.sum(SCValue(term: table), UInt64(bitPattern: offset)).term
        func isSlot(_ modifier: Int32) -> Bool {
            if case .blend(let of, discriminator) = flow.terms[modifier] { return of == slot && slot != 0 }
            return false
        }
        if site.form == "blraa" || site.form == "braa" { return site.modifier.map(isSlot) ?? false }
        let mark = site.target.marks[0]
        return (site.form == "blr" || site.form == "br") && mark != 0 && flow.marks[Int(mark)].key == 0
            && isSlot(flow.marks[Int(mark)].modifier)
    }
}
