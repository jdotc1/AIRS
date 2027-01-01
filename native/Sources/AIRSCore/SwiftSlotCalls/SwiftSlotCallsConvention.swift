/// §5.3: the convention of a value witness call.

/// A term with the number of the source of the metadata or witness table that it is loaded from, 0 for none or
/// for no one source. What two calls gave is one term and two values. `marked` is set when a self argument in the
/// term stands on a mark that it may not have.
private struct SCPlaced: Hashable {
    let term: Int32
    let source: Int32
    let marked: Bool
}

/// One entry of `kept`: a value, by its place among `target`, `table` and `type`, and a load of it.
private struct SCKept: Hashable {
    let load: UInt64
    let slot: Int64
    let name: Int
}

extension SCBuilding {
    static let roles: [Int64: (role: String, register: Int, discriminator: UInt64)] = [
        0x00: ("initializeBufferWithCopyOfBuffer", 2, 0xda4a), 0x08: ("destroy", 1, 0x04f8),
        0x10: ("initializeWithCopy", 2, 0xe3ba), 0x18: ("assignWithCopy", 2, 0x8751),
        0x20: ("initializeWithTake", 2, 0x48d8), 0x28: ("assignWithTake", 2, 0xefda),
        0x30: ("getEnumTagSinglePayload", 2, 0x60f0), 0x38: ("storeEnumTagSinglePayload", 3, 0xa0d1),
        0x58: ("getEnumTag", 1, 0xa3b5), 0x60: ("destructiveProjectEnumData", 1, 0x041d),
        0x68: ("destructiveInjectEnumTag", 2, 0xb2e4)
    ]

    /// Sets `convention` or `conventionReason` when the target has the form of a value witness. With `jump`,
    /// as a witness jump is asked (§3), what callers pass proves nothing.
    mutating func convention(_ call: inout SwiftSlotCalls.Call, _ site: SCSite, _ start: UInt64,
                             _ uses: SCUses, jump: Bool = false, _ flow: inout SCFlow) throws {
        guard case .load(let table, _, let offset, _) = flow.terms[site.target.term],
              let metadata = metadataBehind(table, &flow) else { return }
        try resolver.work.add(values: 1 + uses.used.count + uses.sized.count)
        let arm64e = self.metadata.image.architecture == "arm64e"
        guard let role = Self.roles[offset], !arm64e || signsSlot(site, table, offset, role.discriminator, &flow)
        else { call.conventionReason = "slotNotAFunction"; return }
        if arm64e {
            let mark = site.target.marks[1]
            // For a full record the address of the slot is what the import gave.
            var front = flow.sum(SCValue(term: metadata), UInt64(bitPattern: -8)).term
            if case .plus(let of, 8) = flow.terms[metadata], isFullRecord(of, flow) { front = of }
            guard mark != 0, flow.marks[Int(mark)].key == 2, front != 0,
                  case .blend(let of, 0x2e3f) = flow.terms[flow.marks[Int(mark)].modifier], of == front
            else { call.conventionReason = "typeNotProven"; return }
        } else if site.target.marks[1] != 0 {
            // Outside arm64e the table carries no mark.
            call.conventionReason = "typeNotProven"
            return
        }

        // What a call gave as a witness table is no type metadata, and a joined term is nothing known.
        if flow.terms.isJoined(metadata) { call.conventionReason = "typeNotProven"; return }
        if case .witness = flow.terms[metadata] { call.conventionReason = "typeNotProven"; return }

        let own = valueWitnesses[start]
        var values: [SCPlaced: String?] = [:]
        var proofs: [String: Bool] = [:]
        /// `term`, which stands `lane` lanes down in `value`, with the source of its root, one lane further for
        /// each load.
        func placed(_ term: Int32, _ value: SCValue, _ lane: Int) -> SCPlaced {
            var root = term, lane = lane, marked = false
            while case .load(let base, _, _, _) = flow.terms[root] {
                if isSelfArgument(root, start, flow), !hasPlainMarks(value, lane, flow) { marked = true }
                root = base
                lane += 1
            }
            return SCPlaced(term: term, source: lane < 8 ? value.from[lane] : 0, marked: marked)
        }
        /// Whether the words of what the term points to do not change: metadata or a witness table.
        func holds(_ of: SCPlaced) throws -> Bool {
            switch flow.terms[of.term] {
            case .metadata, .witness: return true
            case .address(let address): return tables.protocolWitness[address] != nil
            case .imported, .plus: if isImportedMetadata(of.term, flow) { return true }
            case .load where isBoxWord(of.term, start, flow): return true
            case .load where !of.marked && isSelfArgument(of.term, start, flow): return true
            case .arg(let register):
                if let own, own.register == register { return true }
                if jump { break }
                switch passed[SCArgument(function: start, register: register)] {
                case .types?, .otherType?, .tables?, .witness?: return true
                default: break
                }
            default: break
            }
            if try genericArgument(of.term, own, flow) != nil { return true }
            // A term that a use proves to be metadata, on every path to the site or behind it.
            guard let wanted = try value(of) else { return false }
            return try proven(wanted)
        }
        /// The value of a term: the same for the same argument, for one load that is once, for what one call
        /// gave, and for loads with the same offsets from the same value out of metadata or a witness table. nil
        /// when it is none of these.
        func value(_ of: SCPlaced) throws -> String? {
            // §3: a joined term is nothing known, so it is the same value as nothing.
            if flow.terms.isJoined(of.term) { return nil }
            if let known = values[of] { return known }
            // No term is out of what it is built on, so a chain that comes back to itself proves nothing.
            values[of] = .some(nil)
            var result: String?
            switch flow.terms[of.term] {
            case .arg(let register): result = "a\(register)"
            case .stackArg(let slot): result = "s\(slot)"
            // By the source: the address, or the one call by its place.
            case .metadata, .witness: if of.source != 0 { result = "m\(of.source)" }
            case .address(let address): result = "w\(address)"
            case .word(let at, let index): if uses.graph.isOnce(at) { result = "d\(at) \(index)" }
            case .imported, .plus:
                if isImportedMetadata(of.term, flow) { result = "i\(of.term)" }
            // The words of a full record are those of the metadata 8 bytes behind it.
            case .load(let base, _, let offset, _) where isFullRecord(base, flow):
                result = "r\(base) \(offset - 8)"
            case .load(_, _, let offset, _) where isBoxWord(of.term, start, flow):
                result = "b\(offset)"
            case .load(_, _, let offset, _) where !of.marked && isSelfArgument(of.term, start, flow):
                result = "g\(offset)"
            case .load(let base, _, let offset, let at):
                // A type is one value only when every load below it is once.
                if flow.terms.contains(of.term, {
                    if case .word(let word, _) = $0 { !uses.graph.isOnce(word) } else { false }
                }) { break }
                let below = SCPlaced(term: base, source: of.source, marked: of.marked)
                if let inner = try value(below), try holds(below) { result = "\(inner) \(offset)" }
                else if uses.graph.isOnce(at) { result = "t\(of.term)" }
            default: break
            }
            values[of] = .some(result)
            return result
        }
        /// Whether every path to the site, or every path from it, goes through a use of the value.
        func proven(_ wanted: String) throws -> Bool {
            if let known = proofs[wanted] { return known }
            proofs[wanted] = false
            var positions: [Int] = [], behind: [Int] = []
            for use in uses.used where !isMarkedImport(use.value, flow) {
                guard try value(placed(use.value.term, use.value, 0)) == wanted else { continue }
                positions.append(use.position)
                if use.behind { behind.append(use.position) }
            }
            for block in uses.sized where try sizedType(block.table) == wanted {
                positions.append(block.position)
                if block.behind { behind.append(block.position) }
            }
            positions.sort()
            behind.sort()
            let cost = uses.cost(positions, behind: behind)
            try resolver.work.add(values: cost)
            let result = uses.covered(positions, behind: behind).covers(site.address)
            proofs[wanted] = result
            return result
        }
        /// The value of the metadata in front of which `table` stands.
        func sizedType(_ table: SCValue) throws -> String? {
            guard let of = metadataBehind(table.term, &flow),
                  !(isImportedMetadata(of, flow) && table.marks[1] != 0) else { return nil }
            return try value(placed(of, table, 1))
        }

        var origin: String?
        if case .metadata = flow.terms[metadata] { origin = "metadata" }
        else if let own, flow.terms[metadata] == .arg(own.register) { origin = "ownMetadata" }
        else if try genericArgument(metadata, own, flow) == true { origin = "genericArgument" }
        else if !jump, case .arg(let register) = flow.terms[metadata] {
            switch passed[SCArgument(function: start, register: register)] {
            case .types?, .otherType?: origin = "passed"
            default: break
            }
        }
        var sized = false
        // The table stands one lane down in the target, and the metadata, or the import under it, two. An
        // import with a mark is no imported metadata.
        let marked = isImportedMetadata(metadata, flow) && site.target.marks[2] != 0
        let wanted = marked ? nil : try value(placed(metadata, site.target, 2))
        if let wanted, try proven(wanted) {
            for block in uses.sized where try sizedType(block.table) == wanted { sized = true }
            if origin == nil {
                for use in uses.used where !isMarkedImport(use.value, flow) {
                    guard try value(placed(use.value.term, use.value, 0)) == wanted else { continue }
                    origin = "typeParameter"
                }
            }
        }
        if origin == nil && sized { origin = "stackSize" }
        if origin == nil && !marked && isImportedMetadata(metadata, flow) { origin = "importedSymbol" }
        if origin == nil && isBoxWord(metadata, start, flow) { origin = "captureDescriptor" }
        if origin == nil && isSelfArgument(metadata, start, flow) && hasPlainMarks(site.target, 2, flow) {
            origin = "selfArgument"
        }
        // On arm64e the table of (b) was authenticated above as the basis `pointerAuth` says.
        if origin == nil && arm64e && wanted != nil { origin = "signedTable" }
        guard let origin else { call.conventionReason = "typeNotProven"; return }

        // A register whose term has itself a mark holds no `m`.
        guard site.last.count == 3, site.last[role.register - 1].marks[0] == 0 else {
            call.conventionReason = "typeNotPassed"
            return
        }
        let passing = site.last[role.register - 1]
        // `m` itself, or the same value, such as a second load of one word out of metadata.
        if isMarkedImport(passing, flow) {
            call.conventionReason = "typeNotPassed"
            return
        }
        if passing.term != metadata {
            guard let wanted, try value(placed(passing.term, passing, 0)) == wanted else {
                call.conventionReason = "typeNotPassed"
                return
            }
        }

        var root = metadata
        var offsets: [Int64] = []
        // An `isa` is a load at 0.
        while true {
            if case .load(let base, _, let offset, _) = flow.terms[root] {
                offsets.append(offset)
                root = base
            } else if case .isa(let base, _) = flow.terms[root] {
                offsets.append(0)
                root = base
            } else {
                break
            }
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
        case .imported, .plus:
            // `loads` is empty for imported metadata, so a word loaded out of it has no source to state.
            var symbol: String?
            if case .imported(let name) = flow.terms[root] { symbol = name.string }
            if case .plus(let of, _) = flow.terms[root], case .imported(let name) = flow.terms[of] { symbol = name.string }
            guard offsets.isEmpty, isImportedMetadata(root, flow), let symbol else {
                call.conventionReason = "typeNotProven"
                return
            }
            source.root = "import"
            source.symbol = symbol
        case .arg(let register): source.root = "argument"; source.register = register
        case .stackArg(let slot): source.root = "stackArgument"; source.slot = slot
        case .word(let at, let index): source.root = "word"; source.address = at; source.index = index
        case .address(let address): source.root = "address"; source.address = address
        case .metadata, .witness:
            // Paths that have it from two places leave no one source to state.
            let number = offsets.count < 8 ? passing.from[offsets.count] : 0
            guard number != 0 else { call.conventionReason = "typeNotProven"; return }
            switch flow.sources[Int(number) - 1] {
            case .address(let address): source.root = "address"; source.address = address
            case .symbol(let symbol, _): source.root = "result"; source.symbol = symbol.string
            case .function(let function, _): source.root = "result"; source.function = function
            }
        default:
            call.conventionReason = "typeNotProven"
            return
        }

        // Each reload of the pointer (lane 0 of the target), of the table (lane 1) and of the metadata, on the
        // way to the load of the table (lane 2) and in the register that the witness takes.
        var found: [SCKept: Set<UInt64>] = [:]
        for (name, number) in [(0, site.target.kept[0]), (1, site.target.kept[1]), (2, site.target.kept[2]),
                               (2, passing.kept[0])] {
            let members = flow.reloads.members(number)
            try resolver.work.add(values: members.count)
            for reload in members {
                let entry = SCKept(load: reload.load, slot: reload.slot, name: name)
                if reload.store == SCReload.none {
                    found[entry] = found[entry] ?? []
                } else {
                    found[entry, default: []].insert(reload.store)
                }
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

extension SCBuilding {
    /// Whether the term is an import that names the start of a full record.
    private func isFullRecord(_ term: Int32, _ flow: SCFlow) -> Bool {
        if case .imported(let symbol) = flow.terms[term] { return metadataImports.fullRecords.contains(symbol) }
        return false
    }

    func isImportedMetadata(_ term: Int32, _ flow: SCFlow) -> Bool {
        switch flow.terms[term] {
        case .imported(let symbol): metadataImports.addressPoints.contains(symbol)
        case .plus(let of, 8): isFullRecord(of, flow)
        default: false
        }
    }

    /// Whether the value is imported metadata whose import has a mark, under `plus` or not.
    private func isMarkedImport(_ value: SCValue, _ flow: SCFlow) -> Bool {
        guard isImportedMetadata(value.term, flow) else { return false }
        if case .plus = flow.terms[value.term] { return value.marks[0] != 0 || value.marks[1] != 0 }
        return value.marks[0] != 0
    }

    /// Whether the term is a metadata word of the context, in the box destroyer at `start`.
    func isBoxWord(_ term: Int32, _ start: UInt64, _ flow: SCFlow) -> Bool {
        guard let words = destroyers[start], case .load(let base, _, let offset, _) = flow.terms[term],
              case .arg(20) = flow.terms[base] else { return false }
        return words.contains(offset)
    }

    /// Whether the term is the table in front of metadata, as §5.3 reads it: `load(m, -8)`, or the first word of
    /// an imported full record.
    func isTypeTable(_ term: Int32, _ flow: SCFlow) -> Bool {
        guard case .load(let base, _, let offset, _) = flow.terms[term] else { return false }
        return offset == -8 || offset == 0 && isFullRecord(base, flow)
    }

    /// The `m` of such a table.
    private func metadataBehind(_ table: Int32, _ flow: inout SCFlow) -> Int32? {
        guard case .load(let base, _, let offset, _) = flow.terms[table], isTypeTable(table, flow) else { return nil }
        return offset == -8 ? base : flow.number(.plus(base, 8))
    }
}
