/// §4 to §7: the row of one site.
extension SCBuilding {
    private struct Proof {
        var table: String
        var basis: String
        /// The type of the base, when the basis states it.
        var type: SCType?
        var exact = true
    }

    /// The rows of the kind `class` for the term `t` with its mark.
    private func classProof(_ t: Int32, _ mark: Int32, _ receiver: SCReceiver?, _ flow: SCFlow) -> Proof? {
        if case .metadata(let type) = flow.terms[t], flow.isClass(type) {
            return Proof(table: "class", basis: "address", type: type)
        }
        var isa: Int32?
        var masked = false
        switch flow.terms[t] {
        case .load(let base, 0, _): isa = base
        case .isa(let base, _): isa = base; masked = true
        default: break
        }
        var authenticated = false
        if let isa, mark != 0, flow.marks[Int(mark)].key == 2,
           case .blend(let of, 0x6ae1) = flow.terms[flow.marks[Int(mark)].modifier], of == isa {
            authenticated = true
        }
        let clean = mark == 0 || authenticated
        if let isa, clean, case .object(let type) = flow.terms[isa] {
            return Proof(table: "class", basis: "allocation", type: type)
        }
        if let receiver, !receiver.instance, flow.terms[t] == .arg(20) {
            return Proof(table: "class", basis: "receiverType", type: .local(receiver.type), exact: false)
        }
        if let receiver, receiver.instance, let isa, clean, flow.terms[isa] == .arg(20) {
            return Proof(table: "class", basis: "receiver", type: .local(receiver.type), exact: false)
        }
        if authenticated { return Proof(table: "class", basis: "isaAuth") }
        if masked && clean { return Proof(table: "class", basis: "isaMask") }
        return nil
    }

    /// §5.1: whether `term` is a generic argument, and then whether it is that of a parameter (metadata)
    /// and not that of a requirement (a witness table).
    private func genericArgument(_ term: Int32, _ own: SCWitness?, _ flow: SCFlow) -> Bool? {
        guard case .load(let metadata, let offset, _) = flow.terms[term], offset >= 16, offset % 8 == 0 else {
            return nil
        }
        var type: UInt64?
        if case .metadata(.local(let found)) = flow.terms[metadata] { type = found }
        else if let own, flow.terms[metadata] == .arg(own.register) { type = own.type }
        guard let type, let held = arguments[type] else { return nil }
        let index = (offset - 16) / 8
        guard index < Int64(held.parameters + held.witnesses) else { return nil }
        return index < Int64(held.parameters)
    }

    private func proof(_ t: Int32, _ mark: Int32, _ baseMark: Int32, _ receiver: SCReceiver?,
                       _ own: SCWitness?, _ flow: inout SCFlow) -> Proof? {
        if let found = classProof(t, mark, receiver, flow) { return found }
        if case .load(let base, -8, _) = flow.terms[t] {
            if case .metadata(let type) = flow.terms[base] {
                return Proof(table: "valueWitness", basis: "metadata", type: type == .unnamed ? nil : type)
            }
            if classProof(base, baseMark, receiver, flow) != nil {
                return Proof(table: "valueWitness", basis: "metadata")
            }
            if let own, flow.terms[base] == .arg(own.register) {
                return Proof(table: "valueWitness", basis: "ownMetadata", type: own.type.map { .local($0) })
            }
            if genericArgument(base, own, flow) == true {
                return Proof(table: "valueWitness", basis: "genericArgument")
            }
            if mark != 0, flow.marks[Int(mark)].key == 2,
               case .blend(let of, 0x2e3f) = flow.terms[flow.marks[Int(mark)].modifier] {
                let front = flow.sum(SCValue(term: base), UInt64(bitPattern: -8)).term
                if front != 0 && of == front { return Proof(table: "valueWitness", basis: "pointerAuth") }
            }
        }
        if case .address(let address) = flow.terms[t], tables.protocolWitness[address] != nil {
            return Proof(table: "protocolWitness", basis: "address")
        }
        if flow.terms[t] == .witness { return Proof(table: "protocolWitness", basis: "runtime") }
        if genericArgument(t, own, flow) == false {
            return Proof(table: "protocolWitness", basis: "genericArgument")
        }
        return nil
    }

    /// The table that the base says, when S has it proven with every offset.
    private func stated(_ proof: Proof, _ t: Int32, _ flow: SCFlow) -> SwiftDispatchSlots.Table? {
        var position: Int?
        if proof.table == "protocolWitness" {
            if proof.basis == "address", case .address(let address) = flow.terms[t],
               let found = tables.protocolWitness[address], found.count == 1 {
                position = found[0]
            }
        } else if case .local(let type)? = proof.type {
            if types[type]?.kind == "class" {
                let found = tables.ofClass[type] ?? []
                let classes = found.filter { tables.all[$0].kind == "class" }
                if !classes.isEmpty { position = classes.min { tables.all[$0].address < tables.all[$1].address } }
                else { position = found.first { tables.all[$0].kind == "runtimeClass" } }
            } else if let address = types[type]?.valueWitnessTable {
                position = tables.valueWitness[address]
            }
        }
        guard let position else { return nil }
        let table = tables.all[position]
        guard table.state == "proven", tables.rows(table).allSatisfy({ $0.offset != nil }) else { return nil }
        return table
    }

    private static let operations: Set<Int64> = [0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x58, 0x60, 0x68]

    private func dispatches(_ slot: SwiftDispatchSlots.Slot) -> Bool {
        guard slot.role != nil, let offset = slot.offset else { return false }
        if slot.tableKind == "valueWitness" { return Self.operations.contains(offset) }
        // Every role of a witness table but that of its descriptor is a requirement's.
        if slot.tableKind == "protocolWitness" { return slot.role != "conformanceDescriptor" }
        return slot.declaration != nil
    }

    /// Whether the word of a stated table disagrees with the modifier `blend(a, k)` of the branch.
    private mutating func disagrees(_ word: UInt64, _ k: UInt64) throws -> Bool {
        do { _ = try resolver.resolve(word) } catch is SMDeclined { return false }
        guard resolver.pointers.chainFormat(word) == 12 else { return true }
        let raw = try image.quad(word)
        return raw >> 63 == 0 || raw >> 32 & 0xffff != k || raw >> 48 & 1 == 0
    }

    mutating func row(_ site: SCSite, _ start: UInt64, _ flow: inout SCFlow) throws -> SwiftSlotCalls.Call {
        var call = SwiftSlotCalls.Call(address: site.address, function: start, form: site.form)
        call.errorCleared = flow.terms[site.x21] == .zero
        call.errorTested = site.errorTested
        var discriminator: UInt64?
        if let modifier = site.modifier, case .blend(_, let k) = flow.terms[modifier] {
            discriminator = k
            call.discriminator = Int(k)
        }

        // §4: the table of the target.
        let v = site.target.term
        /// The steps from `v` to the table.
        var steps = 1
        var gave: Int32 = 0
        var isCode = false
        switch flow.terms[v] {
        case .imported(let symbol):
            call.state = "notSlot"; call.reason = "importPointer"; call.symbol = symbol
        case .address(let address):
            call.state = "notSlot"; call.reason = "constantTarget"; call.target = address
        case .load: gave = v
        case .code(let term):
            isCode = true
            if case .load = flow.terms[term] { gave = term; steps = 2 } else { call.reason = "noTable" }
        case .unknown: call.reason = "untracked"
        case .isa: call.reason = "noTable"
        default: call.reason = "noTable"
        }
        if isCode { call.record = site.isJump ? "async" : "coroutine" }

        var t: Int32 = 0
        var offset: Int64 = 0
        var proven: Proof?
        if gave != 0, case .load(let base, let o, _) = flow.terms[gave] {
            t = base
            offset = o
            let receiver = receivers[start]
            let mark = site.target.marks[steps]
            proven = proof(t, mark, site.target.marks[steps + 1], receiver, valueWitnesses[start], &flow)
            if proven == nil {
                var own = flow.terms[t] == .arg(20)
                if case .load(let inner, 0, _) = flow.terms[t], flow.terms[inner] == .arg(20) { own = true }
                call.reason = own ? "receiverNotProven" : "untypedTable"
            }
        }

        // The checks that can still turn the row unknown.
        if let proof = proven {
            let table = stated(proof, t, flow)
            var reason: String?
            let rows = table.map { tables.rows($0) } ?? []
            try resolver.work.add(values: rows.count)
            let slot = rows.first { $0.offset == offset }
            if offset % 8 != 0 || (table != nil && !(slot.map(dispatches) ?? false))
                || (proof.table == "valueWitness" && !Self.operations.contains(offset)) {
                reason = "noSlot"
            } else if let slot, slot.function != nil, (slot.asyncRecord != nil) != isCode {
                reason = "recordDisagrees"
            } else if let table, table.kind != "runtimeClass", metadata.image.architecture == "arm64e",
                      let k = discriminator,
                      try disagrees(table.address &+ UInt64(bitPattern: offset), k) {
                reason = "discriminatorDisagrees"
            }
            if let reason {
                call.reason = reason
                proven = nil
            }
        }

        // §8: the loads of the term of the target, the innermost first.
        var loads: [SwiftSlotCalls.Load] = []
        var current = v
        while current != 0 {
            let term = flow.terms[current]
            var at: UInt64?, o: Int64 = 0
            if case .load(_, let displacement, let address) = term { at = address; o = displacement }
            if case .isa(_, let address) = term { at = address }
            if let at {
                var kind = "load"
                if current == gave || (current == v && gave == 0) { kind = "slot" }
                else if current == t, proven?.table == "class" { kind = "isa" }
                else if current == t, proven?.table == "valueWitness" { kind = "valueWitnessTable" }
                loads.append(.init(address: at, kind: kind, offset: o))
            }
            current = term.child ?? 0
        }
        call.loads = loads.reversed()

        guard let proof = proven else { return call }
        call.state = "proven"
        call.table = proof.table
        call.basis = proof.basis
        call.offset = offset

        // §5: the base.
        var base: UInt64?
        switch proof.type {
        case .local(let type)?: base = type; call.base = type; call.exact = proof.exact
        case .symbol(let symbol)?: call.baseSymbol = symbol; call.exact = proof.exact
        default: call.baseReason = "notStated"
        }

        // §7: self.
        if proof.table == "class", proof.basis != "address" {
            var from = t
            if proof.basis != "receiverType" {
                if case .load(let inner, 0, _) = flow.terms[t] { from = inner }
                if case .isa(let inner, _) = flow.terms[t] { from = inner }
            }
            call.isSelf = from != 0 && site.x20 == from
        }

        try close(&call, proof, base, stated(proof, t, flow))
        return call
    }

    /// §6: the targets and whether they are all.
    private mutating func close(_ call: inout SwiftSlotCalls.Call, _ proof: Proof, _ base: UInt64?,
                                _ table: SwiftDispatchSlots.Table?) throws {
        guard let offset = call.offset else { return }
        var functionsFound = Set<UInt64>()
        var symbols: [[UInt8]: String] = [:]
        var candidates = 0, lacking = false, runtime = proof.basis == "runtime"

        func take(_ table: SwiftDispatchSlots.Table) throws {
            let rows = tables.rows(table)
            try resolver.work.add(values: 1 + rows.count)
            if table.provisional || table.kind == "runtimeClass" { runtime = true }
            if table.state != "proven" { lacking = true; return }
            let slot = rows.first { $0.offset == offset && $0.state == "proven" }
            if let function = slot?.function { functionsFound.insert(function); candidates += 1 }
            else if let symbol = slot?.symbol, slot?.content == "import" {
                symbols[Array(symbol.utf8)] = symbol
                candidates += 1
            } else { lacking = true }
        }

        var family: [UInt64] = []
        let kind = base.flatMap { types[$0]?.kind }
        if proof.table == "class", let base {
            family = call.exact == true ? [base] : (tables.family[base] ?? [base]).sorted()
            for type in family {
                try resolver.work.add(values: 1)
                let found = tables.ofClass[type] ?? []
                if found.isEmpty { lacking = true }
                for position in found { try take(tables.all[position]) }
            }
        } else if proof.table == "valueWitness", let base, call.exact == true, kind == "struct" || kind == "enum" {
            if let table {
                if generic.contains(base) || table.types.contains(where: { generic.contains($0) }) { runtime = true }
                try take(table)
            }
        } else if proof.table == "protocolWitness", proof.basis == "address", let table {
            try take(table)
        }
        call.targets = functionsFound.sorted().map { "0x" + String($0, radix: 16) }
            + symbols.keys.sorted { $0.lexicographicallyPrecedes($1) }.map { symbols[$0]! }

        let hasBase = call.base != nil || call.baseSymbol != nil
        var reason: String?
        if proof.table != "protocolWitness" && !hasBase { reason = "baseUnknown" }
        else if runtime { reason = "runtimeTable" }
        else if call.baseSymbol != nil || !symbols.isEmpty { reason = "outsideImage" }
        else if candidates == 0 || lacking { reason = "candidateUnknown" }
        else if call.exact == false && !hierarchyKnown { reason = "hierarchyUnknown" }
        else if call.exact == false && family.contains(where: isExported) { reason = "exportedClass" }
        call.closed = reason == nil
        call.openReason = reason
    }
}
