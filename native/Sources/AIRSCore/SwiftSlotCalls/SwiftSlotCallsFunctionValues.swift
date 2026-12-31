/// §5.4: calls through function values. Which two words are one value, whether x20 is set for the call, and
/// which functions a value can be.

/// Where a function returns or leaves (the exits of §5.4).
enum SCExit {
    /// A `RET` form, with the terms of x0 and x1; 0 is nothing known, and so is a term with a mark.
    case returns(Int32, Int32)
    /// A branch to the start of another function.
    case goes(UInt64)
    /// A branch that leaves for a stub or for an address that is no function start.
    case unknown
}

/// A load or store of a function at an address in its frame that the flow knows.
struct SCAccess {
    let address: UInt64
    let load: Bool
    let vector: Bool
    let width: Int
    let size: Int
    let registers: [Int]
    let offset: Int64
    /// Whether the base is `SP` or `x29`.
    let framed: Bool
}

/// What a function gives back in x0 or x1.
struct SCResult: Hashable {
    let function: UInt64
    let index: Int
}

/// One unknown of the least solution of `passed` and `results`.
enum SCNode: Hashable {
    case argument(SCArgument)
    case result(SCResult)
}

/// What a term stands for: values, and unknowns that it takes its values from. With `functionsOnly` an unknown
/// that turns out to be of another kind gives nothing known.
struct SCFed {
    var values: [SCPassed] = []
    var nodes: [(node: SCNode, functionsOnly: Bool)] = []
}

/// What the pair search asks about one function.
struct SCPairs {
    let body: SDBody
    let graph: SCGraph
    let before: [[Int]]
}

extension SCBuilding {
    /// `Set(t)` in the flow of the function at `start`.
    func functionSet(_ term: Int32, _ start: UInt64, _ flow: SCFlow, _ fed: inout SCFed) {
        switch flow.terms[term] {
        case .address(let address) where functionAddresses.contains(address):
            fed.values.append(.functions([address]))
        case .either(_, _, let first, let second):
            functionSet(first, start, flow, &fed)
            functionSet(second, start, flow, &fed)
        case .arg(let register) where internalStarts.contains(start) && SCCall.registers.contains(register):
            fed.nodes.append((.argument(SCArgument(function: start, register: register)), true))
        case .returned(let place, let index):
            if let target = flow.returnedTargets[place] {
                fed.nodes.append((.result(SCResult(function: target, index: index)), true))
            } else {
                fed.values.append(.nothing)
            }
        default:
            fed.values.append(.nothing)
        }
    }

    /// The functions that a term can be at the end of the solution; nil for nothing known.
    func solved(_ term: Int32, _ start: UInt64, _ flow: SCFlow) -> Set<UInt64>? {
        var fed = SCFed()
        functionSet(term, start, flow, &fed)
        var all = Set<UInt64>()
        for value in fed.values {
            guard case .functions(let found) = value else { return nil }
            all.formUnion(found)
        }
        for item in fed.nodes {
            let value: SCPassed? = switch item.node {
            case .argument(let argument): passed[argument]
            case .result(let result): returnedValues[result]
            }
            guard case .functions(let found)? = value else { return nil }
            all.formUnion(found)
        }
        return all
    }

    // MARK: Siblings

    /// The name of the line of the table by which `v` and `x` are two words of one value, no name for two arms
    /// none of which is one by a line of its own, and nil when they are none.
    private func siblings(_ v: Int32, _ x: Int32, _ flow: SCFlow) -> String?? {
        func line(_ v: Int32, _ x: Int32) -> String? {
            switch (flow.terms[v], flow.terms[x]) {
            case (.arg(let i), .arg(let j)) where i <= 6 && j == i + 1: return "arguments"
            case (.stackArg(let d), .stackArg(let e)) where e == d + 8: return "stackArguments"
            case (.load(let t, let o, let p), .load(let u, let q, let r)) where t == u && q == o &+ 8 && p == r:
                return "loaded"
            case (.word(let p, 0), .word(let r, 1)) where p == r && !flow.framedLoads.contains(p): return "loaded"
            case (.returned(let p, 0), .returned(let r, 1)) where p == r: return "returned"
            default: return nil
            }
        }
        if let found = line(v, x) { return .some(found) }
        guard case .either(let f, let n, let a, let b) = flow.terms[v],
              case .either(let g, let m, let c, let d) = flow.terms[x], f == g, n == m else { return nil }
        var name: String?
        for (one, other) in [(a, c), (b, d)] {
            if let found = line(one, other) {
                name = name ?? found
                continue
            }
            guard case .address = flow.terms[one] else { return nil }
            switch flow.terms[other] {
            case .zero, .stack, .returned: break
            default: return nil
            }
        }
        return .some(name)
    }

    /// Whether `term` is `load(load(m, -8), o)` with the `o` of a function witness: §5.3 (a) and (b).
    func isWitnessForm(_ term: Int32, _ flow: SCFlow) -> Bool {
        guard case .load(let table, let offset, _) = flow.terms[term], SCTerms.witnesses.contains(offset),
              case .load(_, -8, _) = flow.terms[table] else { return false }
        return true
    }

    /// Whether the term has no mark but, on itself, one of the key IA.
    func plainButIA(_ value: SCValue, _ flow: SCFlow) -> Bool {
        var marks = value.marks
        if marks[0] != 0 && flow.marks[Int(marks[0])].key == 0 { marks[0] = 0 }
        return marks == SIMD8<Int32>()
    }

    /// `contextFrom`: where the function had the word in x20 from, when that is known.
    private func source(_ x: Int32, _ flow: SCFlow) -> String? {
        switch flow.terms[x] {
        case .arg(let register): register < 8 ? "argument" : register == 20 ? "ownContext" : nil
        case .stackArg: "argument"
        case .load: "loaded"
        // A word reloaded from the frame is no loaded context.
        case .word(let p, _): flow.framedLoads.contains(p) ? nil : "loaded"
        case .object: "new"
        default: nil
        }
    }

    // MARK: x20 is set for this call

    /// Notes the sites whose two words are siblings and for which x20 is set.
    mutating func findPairs(_ sites: inout [SCSite], _ tails: Set<UInt64>, _ body: SDBody, _ start: UInt64,
                            _ uses: SCUses, _ flow: inout SCFlow, program: SDProgram, stubs: [UInt64: String]) throws {
        let graph = uses.graph
        var calls: [UInt64: SCSite] = [:]
        for site in sites where !site.isJump || tails.contains(site.address) { calls[site.address] = site }
        var context: SCPairs?
        for position in sites.indices {
            let site = sites[position]
            guard calls[site.address] != nil, !site.x20Marked, plainButIA(site.target, flow),
                  let name = siblings(site.target.term, site.x20, flow),
                  let at = graph.position(of: site.address) else { continue }
            if context == nil {
                var before = [[Int]](repeating: [], count: graph.starts.count)
                for block in graph.starts.indices {
                    for to in graph.successors[block] { before[to].append(block) }
                }
                context = SCPairs(body: body, graph: graph, before: before)
            }
            guard try isSet(at, site, calls, context!, start, uses, &flow, program: program, stubs: stubs) else { continue }
            sites[position].pair = true
            sites[position].pairName = name
        }
    }

    /// Whether the word reads x20 by its operands. A call or jump does not count, and a refused word or a data
    /// word reads it.
    private func readsContext(_ instruction: SDBody.Instruction) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        switch effect.kind {
        case .call, .callRegister, .branch, .branchRegister, .return, .trap: return false
        default: return SCOperands.reads(instruction.word, 20)
        }
    }

    private func writesContext(_ effect: ARM64Effect) -> Bool {
        effect.kind != .call && effect.kind != .callRegister && effect.writes & (1 << 20) != 0
    }

    /// Whether there is a write of x20 on every way to the site, and every user of each of those writes is a
    /// call of the same pair or a call that takes nothing in x20.
    private mutating func isSet(_ at: Int, _ site: SCSite, _ calls: [UInt64: SCSite], _ context: SCPairs,
                                _ start: UInt64, _ uses: SCUses, _ flow: inout SCFlow, program: SDProgram,
                                stubs: [UInt64: String]) throws -> Bool {
        let body = context.body, graph = context.graph
        var writes: [Int] = []
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [(block: graph.block(at: at), end: at)]
        while let (block, end) = waiting.popLast() {
            var found = false
            var position = end - 1
            while position >= graph.starts[block] {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { return false }
                if writesContext(effect) {
                    writes.append(position)
                    found = true
                    break
                }
                position -= 1
            }
            if found { continue }
            // The start of the function, or a block that nothing leads to, comes first.
            if block == 0 || context.before[block].isEmpty { return false }
            for from in context.before[block] where !seen[from] {
                seen[from] = true
                waiting.append((from, graph.end(of: from)))
            }
        }
        if writes.isEmpty { return false }
        for write in Set(writes) {
            var entered = [Bool](repeating: false, count: graph.starts.count)
            var paths = [(block: graph.block(at: write), from: write + 1)]
            while let (block, from) = paths.popLast() {
                var ended = false
                var position = from
                while position < graph.end(of: block) {
                    try resolver.work.add(1)
                    let instruction = body.instructions[position]
                    guard !instruction.isData, let effect = instruction.effect else { return false }
                    let address = body.address(position)
                    let outside = effect.target.map { $0 == body.address(0) || body.index(of: $0) == nil } ?? true
                    let user = switch effect.kind {
                    case .call, .callRegister, .return: true
                    case .branchRegister: tableJumps[address] == nil && !flow.openSwitches.contains(address)
                    case .branch, .branchIf: outside || readsContext(instruction)
                    default: readsContext(instruction)
                    }
                    if user {
                        var allowed = false
                        if let call = calls[address] {
                            allowed = instruction.word >> 5 & 31 != 20 && call.target.term == site.target.term
                                && call.x20 == site.x20
                            // A call of an imported C function through its pointer, or of a value witness, which
                            // has the C convention.
                            if !allowed && effect.kind == .callRegister {
                                allowed = try takesNothing(call, start, uses, &flow)
                            }
                        } else if effect.kind == .call, let target = effect.target {
                            allowed = takesNothing(target, stubs)
                        }
                        if !allowed { return false }
                    }
                    if writesContext(effect) { ended = true; break }
                    position += 1
                }
                if ended { continue }
                for to in graph.successors[block] where !entered[to] {
                    entered[to] = true
                    paths.append((to, graph.starts[to]))
                }
            }
        }
        return true
    }

    /// The C functions that take nothing in x20. The list is closed: `swift_willThrow` takes x20, and so does a
    /// retain or release that is named after that register.
    private static let takingNothing = Set("""
        swift_retain swift_release swift_retain_n swift_release_n swift_bridgeObjectRetain swift_bridgeObjectRelease
        swift_unknownObjectRetain swift_unknownObjectRelease swift_errorRetain swift_errorRelease swift_allocObject
        swift_deallocObject swift_deallocClassInstance swift_initStackObject swift_setDeallocating swift_slowAlloc
        swift_slowDealloc swift_allocBox swift_projectBox swift_isUniquelyReferenced_nonNull_native swift_beginAccess
        swift_endAccess swift_once swift_getObjectType swift_getWitnessTable swift_getAssociatedTypeWitness
        swift_getAssociatedConformanceWitness swift_checkMetadataState swift_getSingletonMetadata swift_getGenericMetadata
        swift_getForeignTypeMetadata swift_getTypeByMangledNameInContext swift_getTypeByMangledNameInContext2
        swift_getTypeByMangledNameInContextInMetadataState swift_getTypeByMangledNameInContextInMetadataState2
        swift_arrayInitWithCopy swift_arrayDestroy swift_dynamicCast objc_retain objc_release objc_opt_self memcpy memmove memset bzero
        __chkstk_darwin __stack_chk_fail
        """.split(whereSeparator: \.isWhitespace).map(String.init))

    /// A transparent `BL`: to a listed C function, to a metadata accessor, or to a function that takes no
    /// context.
    private func takesNothing(_ target: UInt64, _ stubs: [UInt64: String]) -> Bool {
        guard let symbol = stubs[target] else { return contextFree.contains(target) }
        return Self.takingNothing.contains(symbol)
            || symbol.utf8.starts(with: "$s".utf8) && symbol.utf8.suffix(2).elementsEqual("Ma".utf8)
    }

    /// Whether a transparent `BLR` form: of an imported C function, or of a value witness.
    private mutating func takesNothing(_ call: SCSite, _ start: UInt64, _ uses: SCUses, _ flow: inout SCFlow) throws
        -> Bool {
        if case .imported(let symbol) = flow.terms[call.target.term], Self.takingNothing.contains(symbol) {
            return true
        }
        if let known = transparentSites[call.address] { return known }
        let answer = try row(call, start, open: false, uses, &flow).convention != nil
        transparentSites[call.address] = answer
        return answer
    }

    /// A word that reads x20 other than to store it in the frame.
    private func isContextUse(_ instruction: SDBody.Instruction, _ effect: ARM64Effect) -> Bool {
        guard readsContext(instruction) else { return false }
        let word = instruction.word
        guard effect.kind == .store, !effect.vector, let base = effect.rn, base == 29 || base == 31,
              (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == 20 }) else { return true }
        // A register offset in x20 is another read than that of the stored register.
        return word & 0x3b20_0c00 == 0x3820_0800 && word >> 16 & 31 == 20
    }

    /// §5.4, takes a context: whether some way from the start of the function at `index` reaches a context use.
    mutating func usesContext(_ index: Int, _ followed: Set<UInt64>,
                              _ read: (Int) -> (body: SDBody, graph: SCGraph, sites: [SCSite]), _ program: SDProgram,
                              _ flow: SCFlow, stubs: [UInt64: String]) throws -> Bool {
        var seen: [Int: Set<Int>] = [index: [0]]
        var waiting = [(function: index, block: 0)]
        while let (function, block) = waiting.popLast() {
            let (body, graph, sites) = read(function)
            if body.instructions.isEmpty { continue }
            var ended = false
            for position in graph.starts[block]..<graph.end(of: block) {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { ended = true; break }
                if isContextUse(instruction, effect) { return true }
                let address = body.address(position)
                switch effect.kind {
                case .call:
                    if let target = effect.target, let symbol = stubs[target], Self.takingNothing.contains(symbol) {
                        break
                    }
                    ended = true
                case .callRegister:
                    if let site = sites.first(where: { $0.address == address }),
                       case .imported(let symbol) = flow.terms[site.target.term], Self.takingNothing.contains(symbol) {
                        break
                    }
                    ended = true
                case .return, .trap:
                    ended = true
                case .branchRegister:
                    if tableJumps[address] == nil && !flow.openSwitches.contains(address) { ended = true }
                case .branch:
                    // A `B` to the start of another function goes on there; its own start is seen already.
                    if let target = effect.target, body.index(of: target) == nil {
                        ended = true
                        if followed.contains(target), let other = program.function(at: target),
                           seen[other, default: []].insert(0).inserted {
                            waiting.append((other, 0))
                        }
                    }
                default:
                    break
                }
                if ended || writesContext(effect) { ended = true; break }
            }
            if ended { continue }
            for to in graph.successors[block] where seen[function, default: []].insert(to).inserted {
                waiting.append((function, to))
            }
        }
        return false
    }

    /// The positions of the saves of x20 in the function, and their slots.
    private func saves(_ body: SDBody, _ graph: SCGraph, _ accesses: [SCAccess]) -> (words: Set<Int>, slots: Set<Int64>) {
        var found = Set<Int>()
        var slots = Set<Int64>()
        let first = graph.end(of: 0)
        for access in accesses where !access.load && !access.vector && access.width == 8 && access.framed {
            guard access.registers.count(where: { $0 == 20 }) == 1,
                  let index = access.registers.firstIndex(of: 20), let at = graph.position(of: access.address),
                  at < first, !(0..<at).contains(where: {
                      let kind = body.instructions[$0].effect?.kind
                      return kind == .call || kind == .callRegister
                  }) else { continue }
            let slot = access.offset &+ Int64(index * 8)
            var back = false, other = false
            for load in accesses where load.load && load.offset < slot &+ 8 && slot < load.offset &+ Int64(load.size) {
                for (number, register) in load.registers.enumerated() {
                    let from = load.offset &+ Int64(number * load.width)
                    guard from < slot &+ 8 && slot < from &+ Int64(load.width) else { continue }
                    if !load.vector && load.width == 8 && register == 20 && from == slot { back = true }
                    else { other = true }
                }
            }
            if back && !other { found.insert(at); slots.insert(slot) }
        }
        return (found, slots)
    }

    /// A load of 8 bytes into x20 from the slot of a save, or from the frame at an address that the flow does
    /// not know: behind it x20 holds what it held at the start.
    private func isReload(_ effect: ARM64Effect, _ access: SCAccess?, _ slots: Set<Int64>) -> Bool {
        guard effect.kind == .load, !effect.vector, effect.width == 8,
              let index = (0..<Int(effect.registerCount)).first(where: { effect.register($0) == 20 })
        else { return false }
        guard let access else { return effect.rn == 29 || effect.rn == 31 }
        return slots.contains(access.offset &+ Int64(index * 8))
    }

    /// Whether a way from the start of the function reaches a context read of its own, and the functions that
    /// have to take no context for the others.
    mutating func contextNeeds(_ body: SDBody, _ start: UInt64, _ sites: [SCSite], _ uses: SCUses,
                               _ accesses: [SCAccess], entered: Bool, _ flow: inout SCFlow,
                               stubs: [UInt64: String]) throws -> (read: Bool, calls: [UInt64]) {
        let graph = uses.graph
        if body.instructions.isEmpty { return (true, []) }
        let saved = saves(body, graph, accesses)
        var framed: [UInt64: SCAccess] = [:]
        for access in accesses where access.load { framed[access.address] = access }
        var calls: [UInt64] = []
        /// Notes a `BL` or a branch that leaves; false when it is a context read.
        func leads(_ target: UInt64?) -> Bool {
            guard let target else { return false }
            if stubs[target] != nil { return takesNothing(target, stubs) }
            guard functionAddresses.contains(target) else { return false }
            calls.append(target)
            return true
        }
        // On a way x20 is given, as at the start, or replaced; a block is followed once in each state.
        var seen = [[Bool]](repeating: [Bool](repeating: false, count: graph.starts.count), count: 2)
        var waiting = [(block: 0, replaced: false)]
        seen[0][0] = true
        while var (block, replaced) = waiting.popLast() {
            var ended = false
            for position in graph.starts[block]..<graph.end(of: block) {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { return (true, []) }
                let address = body.address(position)
                if !replaced && readsContext(instruction) && !saved.words.contains(position) { return (true, []) }
                switch effect.kind {
                case .call:
                    if !replaced && !leads(effect.target) { return (true, []) }
                case .callRegister:
                    if replaced { break }
                    guard let site = sites.first(where: { $0.address == address }) else { return (true, []) }
                    if case .imported(let symbol) = flow.terms[site.target.term], Self.takingNothing.contains(symbol) {
                        break
                    }
                    guard !entered, try takesNothing(site, start, uses, &flow) else { return (true, []) }
                case .branch, .branchIf:
                    // With x20 replaced a way ends where it leaves.
                    if replaced { break }
                    if let target = effect.target, target != body.address(0), body.index(of: target) == nil,
                       !leads(target) { return (true, []) }
                    if effect.target == nil { return (true, []) }
                case .branchRegister:
                    if flow.openSwitches.contains(address) || !replaced && tableJumps[address] == nil {
                        return (true, [])
                    }
                default:
                    break
                }
                if effect.kind == .return || effect.kind == .trap {
                    ended = true
                    break
                }
                if writesContext(effect) {
                    replaced = !isReload(effect, framed[address], saved.slots)
                    // Without a save nothing gives x20 back.
                    if replaced && saved.words.isEmpty {
                        ended = true
                        break
                    }
                }
            }
            if ended { continue }
            if graph.end(of: block) == body.instructions.count, let last = body.instructions.last?.effect?.kind,
               // A `BL` there does not return: it has been judged as the call that it is.
               ![.return, .branch, .branchRegister, .trap, .call].contains(last) {
                return (true, [])
            }
            let state = replaced ? 1 : 0
            for to in graph.successors[block] where !seen[state][to] {
                seen[state][to] = true
                waiting.append((to, replaced))
            }
        }
        return (false, calls)
    }

    // MARK: The row

    /// Gives the row the state `function` when §5.4 says so. `v` is the term of the target.
    func functionRow(_ call: inout SwiftSlotCalls.Call, _ site: SCSite, _ start: UInt64, _ flow: SCFlow) -> Bool {
        let v = site.target.term
        var block = false
        if case .load(let base, 16, _) = flow.terms[v], case .returned(let place, 0) = flow.terms[base],
           flow.blockCopies.contains(place), site.x0 == base {
            block = true
        }
        let pair = !block && site.pair && !isWitnessForm(v, flow)
        var held = false
        switch flow.terms[v] {
        case .arg, .returned, .either: held = plainButIA(site.target, flow)
        default: break
        }
        let found = held ? solved(v, start, flow) : nil
        let closed = found.map { !$0.isEmpty && $0.count <= 64 } ?? false
        guard block || pair || closed else { return false }
        call.state = "function"
        call.reason = nil
        if block {
            call.call = "block"; call.context = "x0"
        } else if pair {
            call.call = "swift"; call.context = "x20"; call.pair = site.pairName
        } else {
            // What x20 holds does not matter when no target takes a context. Else it is an argument when one of
            // them takes a context, but for a form that signs no context.
            if found?.allSatisfy(contextFree.contains) == true {
                call.call = "unstated"; call.context = "none"
            } else if found?.contains(where: contextTaking.contains) == true,
                      !["blraaz", "blrabz", "braaz", "brabz"].contains(site.form) {
                call.call = "swift"; call.context = "x20"; call.contextBy = "targets"
                if siblings(v, site.x20, flow) == nil { call.contextFrom = source(site.x20, flow) }
            } else {
                call.call = "unstated"
            }
        }
        guard held else { return true }
        call.closed = closed
        /// `v`, or the arms of its selects.
        func arms(_ term: Int32) -> [Int32] {
            if case .either(_, _, let first, let second) = flow.terms[term] { return arms(first) + arms(second) }
            return [term]
        }
        let ends = arms(v)
        if closed, let found {
            call.targets = found.sorted().map { "0x" + String($0, radix: 16) }
            call.basis = ends.contains { if case .arg = flow.terms[$0] { true } else { false } }
                ? "arguments" : "returned"
            return true
        }
        call.openReason = "candidateUnknown"
        guard let leaf = ends.first(where: { solved($0, start, flow) == nil }) else { return true }
        switch flow.terms[leaf] {
        case .arg(let register):
            if internalStarts.contains(start) {
                call.openReason = "callerUnknown"
                call.openDetail = (passingCalls[start] ?? []).filter { item in
                    guard let position = SCCall.registers.firstIndex(of: register) else { return false }
                    let fed = given(item.call.terms[position], item.caller, flow)
                    let values = fed.values.map(Optional.some) + fed.nodes.map { node -> SCPassed? in
                        switch node.node {
                        case .argument(let argument): passed[argument]
                        case .result(let result): returnedValues[result]
                        }
                    }
                    return values.contains { if case .functions? = $0 { false } else { true } }
                }.map(\.call.at).min()
            } else {
                call.openReason = "notInternal"
                call.openDetail = UInt64(notInternal[start] ?? 5)
            }
        case .returned(let place, _):
            call.openReason = "resultUnknown"
            call.openDetail = place
        default: break
        }
        return true
    }
}

/// The general registers that a word of the table of effects reads, by its encoding group. An immediate and a
/// vector register number stand in the same bits and are none.
enum SCOperands {
    static func reads(_ word: UInt32, _ register: Int) -> Bool {
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), third = Int(word >> 10 & 31), rm = Int(word >> 16 & 31)
        let first = rn == register, second = rm == register, own = rd == register
        switch word >> 25 & 15 {
        case 8, 9:  // with an immediate
            switch word >> 23 & 7 {
            case 2, 4: return first
            case 5: return word >> 29 & 3 == 3 && own  // MOVK keeps bits of Xd
            case 6: return first || word >> 29 & 3 == 1 && own  // BFM keeps bits of Xd
            case 7: return first || second
            default: return false
            }
        case 5, 13:  // with registers
            if word >> 28 & 1 == 0 { return first || second }
            // The field of Ra is no operand of SMULH and UMULH.
            if word >> 24 & 1 != 0 { return first || second || word >> 21 & 3 != 2 && third == register }
            switch word >> 21 & 7 {
            case 2: return first || word >> 11 & 1 == 0 && second  // CCMN, CCMP
            case 6 where word >> 30 & 1 != 0: return first || word >> 16 == 0xdac1 && own  // one source
            default: return first || second
            }
        case 7, 15:  // vector: only the words that take a general register
            if word & 0x5e00_0000 == 0x1e00_0000 {
                if word >> 24 & 1 != 0 { return false }
                let opcode = word >> 16 & 7, mode = word >> 19 & 3
                if word >> 21 & 1 == 0 { return mode == 0 && (opcode == 2 || opcode == 3) && first }
                if word >> 10 & 63 != 0 { return false }
                if word >> 22 & 3 == 2 { return opcode == 7 && first }
                return mode == 0 && (opcode == 2 || opcode == 3 || opcode == 7) && first
            }
            return (word & 0xbfe0_fc00 == 0x0e00_0c00 || word & 0xffe0_fc00 == 0x4e00_1c00) && first  // DUP, INS
        case 10, 11:  // branches and system
            if word & 0x7c00_0000 == 0x3400_0000 { return own }  // CBZ, CBNZ, TBZ, TBNZ
            return word >> 20 == 0xd51 && own  // MSR
        default:
            return memory(word, register)
        }
    }

    private static func memory(_ word: UInt32, _ register: Int) -> Bool {
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), third = Int(word >> 10 & 31), rm = Int(word >> 16 & 31)
        let base = rn == register, own = rd == register
        let family = word >> 27 & 7, vector = word >> 26 & 1 != 0, opc = word >> 22 & 3
        if family == 5 {  // pairs
            return base || word >> 22 & 1 == 0 && !vector && (own || third == register)
        }
        if family == 7 {
            var index = false
            if word >> 24 & 1 == 0 && word >> 21 & 1 != 0 {
                if word >> 10 & 3 == 2 { index = rm == register }
                if word >> 10 & 3 == 0 && !vector {  // atomics; LDAPR reads the base only
                    return base || !(word >> 12 & 15 == 12) && rm == register
                }
            }
            return base || index || !vector && opc == 0 && own
        }
        if family == 3 {
            if word >> 24 & 1 == 0 { return false }  // literal
            return base || opc == 0 && own  // STLUR, LDAPUR
        }
        if vector {  // structures, with a register as the post-index
            return base || word >> 23 & 1 != 0 && rm == register
        }
        let ordered = word >> 23 & 1 != 0, load = word >> 22 & 1 != 0, paired = word >> 21 & 1 != 0
        if ordered && !paired { return base || !load && own }
        if ordered { return base || rm == register || own }  // CAS
        if paired && word >> 30 < 2 {  // CASP
            return base || rm == register || rm + 1 == register || own || rd + 1 == register
        }
        return base || !load && (own || paired && third == register)  // STXR, STXP
    }
}
