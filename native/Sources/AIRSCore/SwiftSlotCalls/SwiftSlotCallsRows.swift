/// §4 to §7: the row of one site.
extension SCBuilding {
    private struct Proof {
        var table: String
        var basis: String
        /// The type of the base, when the basis states it.
        var type: SCType?
        var exact = true
        /// What is passed, for the bases of §5.2.
        var passed: SCPassed?

        /// The types of `passed`, ascending, each exact or not.
        var elements: [(type: UInt64, exact: Bool)] {
            switch passed {
            case .types(let found)?, .objects(let found)?:
                found.sorted { $0.key < $1.key }.map { (type: $0.key, exact: $0.value) }
            default: []
            }
        }

        /// Whether `passed` has a type that is not known.
        var other: Bool { passed == .otherType }
    }

    /// The rows of the kind `class` for the term `t` with its mark.
    private func classProof(_ t: Int32, _ mark: Int32, _ inner: Int32, _ receiver: SCReceiver?, _ start: UInt64,
                            _ flow: SCFlow) -> Proof? {
        if case .metadata(let type) = flow.terms[t], flow.isClass(type) {
            return Proof(table: "class", basis: "address", type: type)
        }
        var isa: Int32?
        var masked = false
        switch flow.terms[t] {
        case .load(let base, _, 0, _): isa = base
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
        if let isa, clean, inner == 0, let held = held(isa, start, flow), case .objects = held {
            return Proof(table: "class", basis: "passedObject", passed: held)
        }
        if mark == 0, let held = held(t, start, flow), case .types(let found) = held, !found.isEmpty,
           found.keys.allSatisfy({ flow.isClass(.local($0)) }) {
            return Proof(table: "class", basis: "passedType", passed: held)
        }
        if authenticated { return Proof(table: "class", basis: "isaAuth") }
        if masked && clean { return Proof(table: "class", basis: "isaMask") }
        return nil
    }

    /// §5.1: whether `term` is a generic argument, and then whether it is that of a parameter (metadata)
    /// and not that of a requirement (a witness table).
    func genericArgument(_ term: Int32, _ own: SCWitness?, _ flow: SCFlow) -> Bool? {
        guard case .load(let metadata, _, let offset, _) = flow.terms[term], offset >= 16, offset % 8 == 0 else {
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

    /// What is passed in the register that `term` is the `arg` of, to the function at `start` (§5.2).
    private func held(_ term: Int32, _ start: UInt64, _ flow: SCFlow) -> SCPassed? {
        guard case .arg(let register) = flow.terms[term] else { return nil }
        return passed[SCArgument(function: start, register: register)]
    }

    /// `baseMark` is the mark of the term that `t` is built on, and `innerMark` that of the one below it.
    private func proof(_ t: Int32, _ mark: Int32, _ baseMark: Int32, _ innerMark: Int32, _ start: UInt64,
                       _ flow: inout SCFlow) -> Proof? {
        let receiver = receivers[start], own = valueWitnesses[start]
        if let found = classProof(t, mark, baseMark, receiver, start, flow) { return found }
        // A term in front of which the table stands that is joined is nothing known (§3).
        if case .load(let base, _, -8, _) = flow.terms[t], !flow.terms.isJoined(base) {
            if case .metadata(let type) = flow.terms[base] {
                return Proof(table: "valueWitness", basis: "metadata", type: type == .unnamed ? nil : type)
            }
            if classProof(base, baseMark, innerMark, receiver, start, flow) != nil {
                return Proof(table: "valueWitness", basis: "metadata")
            }
            if let own, flow.terms[base] == .arg(own.register) {
                return Proof(table: "valueWitness", basis: "ownMetadata", type: own.type.map { .local($0) })
            }
            if genericArgument(base, own, flow) == true {
                return Proof(table: "valueWitness", basis: "genericArgument")
            }
            var signed = false
            if mark != 0, flow.marks[Int(mark)].key == 2,
               case .blend(let of, 0x2e3f) = flow.terms[flow.marks[Int(mark)].modifier] {
                let front = flow.sum(SCValue(term: base), UInt64(bitPattern: -8)).term
                signed = front != 0 && of == front
            }
            if mark == 0 || signed, baseMark == 0, let held = held(base, start, flow) {
                switch held {
                case .types, .otherType: return Proof(table: "valueWitness", basis: "passedType", passed: held)
                default: break
                }
            }
            if signed { return Proof(table: "valueWitness", basis: "pointerAuth") }
        }
        if case .address(let address) = flow.terms[t], tables.protocolWitness[address] != nil {
            return Proof(table: "protocolWitness", basis: "address")
        }
        if flow.terms[t] == .witness { return Proof(table: "protocolWitness", basis: "runtime") }
        if genericArgument(t, own, flow) == false {
            return Proof(table: "protocolWitness", basis: "genericArgument")
        }
        if mark == 0, let held = held(t, start, flow) {
            switch held {
            case .tables, .witness: return Proof(table: "protocolWitness", basis: "passedTable", passed: held)
            default: break
            }
        }
        return nil
    }

    /// The table of a type, or the witness table at an address, when S has it proven with every offset.
    private func stated(type: UInt64) -> SwiftDispatchSlots.Table? {
        if types[type]?.kind == "class" {
            let found = tables.ofClass[type] ?? []
            let classes = found.filter { tables.all[$0].kind == "class" }
            if !classes.isEmpty { return complete(classes.min { tables.all[$0].address < tables.all[$1].address }) }
            return complete(found.first { tables.all[$0].kind == "runtimeClass" })
        }
        return complete(types[type]?.valueWitnessTable.flatMap { tables.valueWitness[$0] })
    }

    private func stated(witnessTable address: UInt64) -> SwiftDispatchSlots.Table? {
        guard let found = tables.protocolWitness[address], found.count == 1 else { return nil }
        return complete(found[0])
    }

    private func complete(_ position: Int?) -> SwiftDispatchSlots.Table? {
        guard let position else { return nil }
        let table = tables.all[position]
        guard table.state == "proven", tables.rows(table).allSatisfy({ $0.offset != nil }) else { return nil }
        return table
    }

    /// The stated table of each element of the base; one, or none, without a set.
    private func statedTables(_ proof: Proof, _ t: Int32, _ flow: SCFlow) -> [SwiftDispatchSlots.Table?] {
        if case .tables(let found)? = proof.passed { return found.sorted().map { stated(witnessTable: $0) } }
        // For `valueWitness` a class has no stated table: its table is one of the runtime's.
        let witness = proof.table == "valueWitness"
        func held(_ type: UInt64) -> SwiftDispatchSlots.Table? {
            witness && types[type]?.kind == "class" ? nil : stated(type: type)
        }
        if proof.passed != nil { return proof.elements.map { held($0.type) } }
        if proof.table == "protocolWitness" {
            if proof.basis == "address", case .address(let address) = flow.terms[t] {
                return [stated(witnessTable: address)]
            }
        } else if case .local(let type)? = proof.type {
            return [held(type)]
        }
        return [nil]
    }

    private static var operations: Set<Int64> { SCTerms.witnesses }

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

    /// §4, the last row: the call of a value witness by its form alone. `mark` is that of the table.
    private func indicated(_ t: Int32, _ mark: Int32, _ offset: Int64, _ site: SCSite,
                           _ flow: inout SCFlow) -> Bool {
        guard case .load(let metadata, _, -8, _) = flow.terms[t], Self.operations.contains(offset),
              !flow.terms.isJoined(metadata) else { return false }
        switch flow.terms[metadata] {
        case .arg, .load, .word: break
        default: return false
        }
        if mark != 0 {
            guard flow.marks[Int(mark)].key == 2,
                  case .blend(let of, 0x2e3f) = flow.terms[flow.marks[Int(mark)].modifier],
                  of == flow.sum(SCValue(term: metadata), UInt64(bitPattern: -8)).term else { return false }
        }
        // The register of the role of §5.1 at this offset.
        let register = offset == 0x38 ? 3 : offset == 0x08 || offset == 0x58 || offset == 0x60 ? 1 : 2
        return site.last.count == 3 && site.last[register - 1].term == metadata
    }

    /// The loads of the term `v`, the innermost first. `gave` is the load that gave the target or its record,
    /// and `table` the term of the table, of a `proven` row of the kind `kind`.
    private func loads(_ v: Int32, _ flow: SCFlow, gave: Int32 = 0, table t: Int32 = 0, kind proven: String? = nil)
        -> [SwiftSlotCalls.Load] {
        var loads: [SwiftSlotCalls.Load] = []
        // The rounded size of a stack block is no term, and names no load.
        if case .aligned = flow.terms[v] { return loads }
        var current = v
        while current != 0 {
            let term = flow.terms[current]
            var at: UInt64?, o: Int64 = 0
            var also: [UInt64] = []
            if case .load(_, let set, let displacement, let address) = term {
                at = address; o = displacement
                also = Array(flow.terms.addresses(set, address).dropFirst())
            }
            if case .isa(_, let address) = term { at = address }
            if let at {
                var kind = "load"
                if current == gave || (current == v && gave == 0) { kind = "slot" }
                else if current == t, proven == "class" { kind = "isa" }
                else if current == t, proven == "valueWitness" { kind = "valueWitnessTable" }
                loads.append(.init(address: at, also: also, kind: kind, offset: o))
            }
            current = term.child ?? 0
        }
        return loads.reversed()
    }

    /// With `tablesOnly` the row is that of §4 to §7 without §5.3 and §5.4 (§8.1, `contextKeepsTables`).
    mutating func row(_ site: SCSite, _ start: UInt64, open: Bool, _ uses: SCUses, jump: Bool = false,
                      tablesOnly: Bool = false, _ flow: inout SCFlow) throws -> SwiftSlotCalls.Call {
        var call = SwiftSlotCalls.Call(address: site.address, function: start, form: site.form)
        call.errorCleared = flow.terms[site.x21] == .zero
        call.errorTested = site.errorTested
        var discriminator: UInt64?
        if let modifier = site.modifier, case .blend(_, let k) = flow.terms[modifier] {
            discriminator = k
            call.discriminator = Int(k)
        }

        // §3: an async return and a direct async call come before the rows of §4.
        if !open && (site.asyncReturn || site.direct != nil) {
            call.state = "notSlot"
            if let target = site.direct {
                call.reason = "constantTarget"; call.target = target; call.record = "async"
            } else {
                call.reason = "asyncReturn"
            }
            call.loads = loads(site.target.term, flow)
            return call
        }

        // §4: the table of the target.
        let v = site.target.term
        /// The steps from `v` to the table.
        var steps = 1
        var gave: Int32 = 0
        var isCode = false
        switch flow.terms[v] {
        case .imported(let symbol):
            call.state = "notSlot"; call.reason = "importPointer"; call.symbol = symbol.string
        case .resume(let symbol):
            call.state = "notSlot"; call.reason = "accessorResume"; call.symbol = symbol.string
        case .address(let address):
            call.state = "notSlot"; call.reason = "constantTarget"; call.target = address
        case .load: gave = v
        case .code(let term):
            switch flow.terms[term] {
            case .word, .returned, .either: call.reason = "untracked"
            case .load: isCode = true; gave = term; steps = 2
            default: isCode = true; call.reason = "noTable"
            }
        case .unknown, .constant, .aligned, .word, .returned, .either: call.reason = "untracked"
        case .isa: call.reason = "noTable"
        default: call.reason = "noTable"
        }
        if isCode { call.record = site.isJump ? "async" : "coroutine" }
        // An open switch is no call through a table, whatever its term.
        if open {
            call.reason = "tableExtent"
            call.symbol = nil; call.target = nil; call.record = nil
            call.state = "unknown"
            gave = 0
        }

        var t: Int32 = 0
        var offset: Int64 = 0
        var proven: Proof?
        var formOnly = false
        // A table of which only the load, the call or the select is known says nothing: as when nothing is
        // known.
        var opaque = false
        if gave != 0, case .load(let base, _, _, _) = flow.terms[gave] {
            switch flow.terms[base] {
            case .word, .returned, .either:
                call.reason = "untracked"
                call.record = nil
                opaque = true
            default: break
            }
        }
        if !opaque, gave != 0, case .load(let base, _, let o, _) = flow.terms[gave] {
            t = base
            offset = o
            let mark = site.target.marks[steps]
            proven = proof(t, mark, site.target.marks[steps + 1], site.target.marks[steps + 2], start, &flow)
            if proven == nil, !isCode, indicated(t, mark, offset, site, &flow) {
                formOnly = true
            } else if proven == nil {
                var own = flow.terms[t] == .arg(20)
                if case .load(let inner, _, 0, _) = flow.terms[t], flow.terms[inner] == .arg(20) { own = true }
                call.reason = own ? "receiverNotProven" : "untypedTable"
            }
        }

        // The checks that can still turn the row unknown, with the stated table of each element.
        var failed = false
        if let proof = proven {
            var noSlot = offset % 8 != 0 || (proof.table == "valueWitness" && !Self.operations.contains(offset))
            var recordDisagrees = false, discriminatorDisagrees = false
            for table in statedTables(proof, t, flow) {
                guard let table else { continue }
                let rows = tables.rows(table)
                try resolver.work.add(values: 1 + rows.count)
                let slot = rows.first { $0.offset == offset }
                if !(slot.map(dispatches) ?? false) { noSlot = true }
                if let slot, slot.function != nil, (slot.asyncRecord != nil) != isCode { recordDisagrees = true }
                if table.kind != "runtimeClass", metadata.image.architecture == "arm64e", let k = discriminator,
                   try disagrees(table.address &+ UInt64(bitPattern: offset), k) {
                    discriminatorDisagrees = true
                }
            }
            let reason = noSlot ? "noSlot" : recordDisagrees ? "recordDisagrees"
                : discriminatorDisagrees ? "discriminatorDisagrees" : nil
            if let reason {
                call.reason = reason
                proven = nil
                failed = true
            }
        }

        // §8: the loads of the term of the target, the innermost first.
        call.loads = loads(v, flow, gave: gave, table: t, kind: proven?.table)

        // §5.3, whatever proves the row; none for one that a check turned unknown.
        if !tablesOnly, !failed, gave == v, gave != 0 { try convention(&call, site, start, uses, jump: jump, &flow) }
        if call.convention != nil && proven == nil {
            call.state = "convention"
            call.reason = nil
            call.table = "valueWitness"
            call.offset = offset
            return call
        }

        // §5.4, after the lines that prove a table kind.
        if !tablesOnly && proven == nil && !failed && !open && functionRow(&call, site, start, flow) {
            if call.pair == "loaded" { flow.contextSource(site.x20, &call) }
            // A table that is a `word` is nothing known, also for a function row: no load is listed.
            if gave != 0, case .load(let base, _, _, _) = flow.terms[gave], case .word = flow.terms[base] { call.loads = [] }
            return call
        }
        // Such a site with nothing else to say is one with nothing known.
        if opaque { call.loads = [] }

        if formOnly {
            call.state = "indicated"
            call.table = "valueWitness"
            call.basis = "metadataPassed"
            call.offset = offset
            call.role = SCBuilding.roles[offset]?.role
            if case .load(let metadata, _, _, _) = flow.terms[t] { call.metadataFrom = flow.source(of: metadata) }
            if call.metadataFrom == nil { call.metadataFromReason = "baseUnknown" }
            return call
        }
        guard let proof = proven else { return call }
        call.state = "proven"
        call.table = proof.table
        call.basis = proof.basis
        call.offset = offset

        // §5 and §5.2: the base.
        var base: UInt64?
        if proof.passed != nil {
            let found = proof.elements
            if case .tables? = proof.passed {
            } else if proof.other || found.isEmpty {
                call.baseReason = "notStated"
            } else {
                if found.count == 1 { base = found[0].type; call.base = base }
                else { call.bases = found.map(\.type) }
                call.exact = found.allSatisfy(\.exact)
            }
        } else {
            switch proof.type {
            case .local(let type)?: base = type; call.base = type; call.exact = proof.exact
            case .symbol(let symbol)?: call.baseSymbol = symbol.string; call.exact = proof.exact
            default: call.baseReason = "notStated"
            }
        }

        // §7: self.
        if proof.table == "class", proof.basis != "address" {
            var from = t
            if proof.basis != "receiverType" && proof.basis != "passedType" {
                if case .load(let inner, _, 0, _) = flow.terms[t] { from = inner }
                if case .isa(let inner, _) = flow.terms[t] { from = inner }
            }
            call.isSelf = from != 0 && !flow.terms.isJoined(from) && site.x20 == from
        }

        try close(&call, proof, base, proof.passed == nil ? statedTables(proof, t, flow)[0] : nil)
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

        /// The classes that a base which is not exact stands for.
        var family: [UInt64] = []
        /// A class as a base: itself, or those that descend from it too.
        func classes(_ type: UInt64, exact: Bool) throws {
            let found = exact ? [type] : (tables.family[type] ?? [type]).sorted()
            if !exact { family += found }
            for member in found {
                try resolver.work.add(values: 1)
                let positions = tables.ofClass[member] ?? []
                if positions.isEmpty { lacking = true }
                for position in positions { try take(tables.all[position]) }
            }
        }
        /// A struct or enum with its stated table.
        func value(_ type: UInt64, _ table: SwiftDispatchSlots.Table?) throws {
            guard let table else { return }
            if generic.contains(type) || table.types.contains(where: { generic.contains($0) }) { runtime = true }
            try take(table)
        }
        var inexact = false
        if case .tables(let found)? = proof.passed {
            for address in found.sorted() {
                if let table = stated(witnessTable: address) { try take(table) } else { lacking = true }
            }
        } else if proof.passed != nil {
            if proof.passed == .witness { runtime = true }
            for element in proof.elements {
                if !element.exact { inexact = true }
                let kind = types[element.type]?.kind
                if proof.table == "class", kind == "class" {
                    try classes(element.type, exact: element.exact)
                } else if proof.table == "valueWitness", element.exact, kind == "struct" || kind == "enum",
                          let held = stated(type: element.type) {
                    try value(element.type, held)
                } else {
                    lacking = true
                }
            }
        } else if proof.table == "class", let base {
            inexact = call.exact != true
            try classes(base, exact: !inexact)
        } else if proof.table == "valueWitness", let base, call.exact == true,
                  types[base]?.kind == "struct" || types[base]?.kind == "enum" {
            try value(base, table)
        } else if proof.table == "protocolWitness", proof.basis == "address", let table {
            try take(table)
        }
        if proof.passed == nil { inexact = call.exact == false }
        call.targets = functionsFound.sorted().map { "0x" + String($0, radix: 16) }
            + symbols.keys.sorted { $0.lexicographicallyPrecedes($1) }.map { symbols[$0]! }

        let hasBase = call.base != nil || call.baseSymbol != nil || !call.bases.isEmpty
        var reason: String?
        if proof.table != "protocolWitness" && !hasBase { reason = "baseUnknown" }
        else if runtime { reason = "runtimeTable" }
        else if call.baseSymbol != nil || !symbols.isEmpty { reason = "outsideImage" }
        else if candidates == 0 || lacking { reason = "candidateUnknown" }
        else if inexact && !hierarchyKnown { reason = "hierarchyUnknown" }
        else if inexact && family.contains(where: isExported) { reason = "exportedClass" }
        call.closed = reason == nil
        call.openReason = reason
    }
}
