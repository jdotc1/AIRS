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
/// The users of one write of x20, found once for all the sites that the write reaches.
struct SCUsers {
    /// Whether one of them is no call that a site can share the write with.
    var other = false
    /// The words of x0 and x20 of the calls among them that are not transparent.
    var pairs = Set<SIMD2<Int32>>()
}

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

    // MARK: Every caller states the pointer

    /// The imports and functions that the callers of the function at `start` pass in `register`, over the
    /// callers that hand on an argument of their own; nil when one of them states nothing.
    private func statedByCallers(_ register: Int, _ start: UInt64,
                                 _ flow: SCFlow) -> (symbols: Set<SMBytes>, functions: Set<UInt64>)? {
        var symbols = Set<SMBytes>(), functions = Set<UInt64>()
        var seen = Set<SCArgument>()
        var waiting: [SCArgument] = []
        func ask(_ start: UInt64, _ register: Int) -> Bool {
            guard internalStarts.contains(start), SCCall.registers.contains(register) else { return false }
            let argument = SCArgument(function: start, register: register)
            if seen.insert(argument).inserted { waiting.append(argument) }
            return true
        }
        guard ask(start, register) else { return nil }
        while let next = waiting.popLast() {
            guard let position = SCCall.registers.firstIndex(of: next.register),
                  let calls = passingCalls[next.function] else { return nil }
            for item in calls {
                var terms = [item.call.terms[position]]
                var asked = Set<Int32>()
                while let term = terms.popLast() {
                    guard asked.insert(term).inserted else { continue }
                    switch flow.terms[term] {
                    case .either(_, _, let first, let second): terms += [first, second]
                    case .imported(let symbol) where metadataImports.fixed.contains(symbol): symbols.insert(symbol)
                    case .address(let address) where functionAddresses.contains(address): functions.insert(address)
                    case .arg(let own): if !ask(item.caller, own) { return nil }
                    default: return nil
                    }
                }
            }
        }
        return (symbols, functions)
    }

    // MARK: Siblings

    /// The name of the line of the table by which `v` and `x` are two words of one value, no name for two arms
    /// none of which is one by a line of its own, and nil when they are none.
    func siblings(_ v: Int32, _ x: Int32, _ flow: SCFlow) -> String?? {
        func line(_ v: Int32, _ x: Int32) -> String? {
            switch (flow.terms[v], flow.terms[x]) {
            case (.arg(let i), .arg(let j)) where i <= 6 && j == i + 1: return "arguments"
            case (.stackArg(let d), .stackArg(let e)) where e == d + 8: return "stackArguments"
            case (.load(let t, 0, let o, let p), .load(let u, _, let q, let r))
                where t == u && q == o &+ 8 && (p == r || flow.twoLoads(p, r)) && !flow.terms.isJoined(x):
                return "loaded"
            case (.word(let p, 0), .word(let r, 1)) where p == r && !flow.framedLoads.contains(p): return "loaded"
            case (.word(let p, 0), .word(let r, 0)) where p != r && flow.twoLoads(p, r): return "loaded"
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
        guard case .load(let table, _, let offset, _) = flow.terms[term], SCTerms.witnesses.contains(offset),
              isTypeTable(table, flow) else { return false }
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
        if flow.terms.isJoined(x) { return nil }
        return switch flow.terms[x] {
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
        var users: [Int: SCUsers] = [:]
        for position in sites.indices {
            let site = sites[position]
            guard calls[site.address] != nil, !site.x20Marked, plainButIA(site.target, flow),
                  let name = siblings(site.target.term, site.x20, flow),
                  let at = graph.position(of: site.address) else { continue }
            // §5.4: the second word of the same pair is where a context belongs, whatever else reads it.
            if name == "loaded" {
                sites[position].pair = true
                sites[position].pairName = name
                continue
            }
            if context == nil {
                var before = [[Int]](repeating: [], count: graph.starts.count)
                for block in graph.starts.indices {
                    for to in graph.successors[block] { before[to].append(block) }
                }
                context = SCPairs(body: body, graph: graph, before: before)
            }
            guard try isSet(at, site, calls, context!, &users, start, uses, &flow, program: program, stubs: stubs)
            else { continue }
            sites[position].pair = true
            sites[position].pairName = name
        }
    }

    /// A load into x20 from the frame, at whatever address: it can give back what x20 held at the start.
    private static func takesFromFrame(_ effect: ARM64Effect) -> Bool {
        (effect.kind == .load || effect.kind == .update) && !effect.vector && effect.writes & (1 << 20) != 0
            && (effect.rn == 29 || effect.rn == 31)
    }

    /// Whether the word reads x20 by its operands. A call or jump does not count, and a refused word or a data
    /// word reads it.
    private static func readsContext(_ instruction: SDBody.Instruction) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        switch effect.kind {
        case .call, .callRegister, .branch, .branchRegister, .return, .trap: return false
        default: return SCOperands.reads(instruction.word, 20)
        }
    }

    private static func writesContext(_ effect: ARM64Effect) -> Bool {
        effect.kind != .call && effect.kind != .callRegister && effect.writes & (1 << 20) != 0
    }

    /// §5.4: whether x20 is not set for a call whose two words are siblings, and then the lowest write of x20
    /// that has a user which is no call of the same pair and no transparent one, none when a way from the start
    /// of the function has no write.
    mutating func unsetContext(_ site: SCSite, _ body: SDBody, _ start: UInt64,
                               _ uses: SCUses, _ flow: inout SCFlow,
                               stubs: [UInt64: String]) throws -> (unset: Bool, write: UInt64?) {
        let graph = uses.graph
        guard let at = graph.position(of: site.address) else { return (true, nil) }
        if refused.before.isEmpty {
            refused.before = [[Int]](repeating: [], count: graph.starts.count)
            for block in graph.starts.indices {
                try resolver.work.add(values: 1 + graph.successors[block].count)
                for to in graph.successors[block] { refused.before[to].append(block) }
            }
        }
        let before = refused.before
        let context = SCPairs(body: body, graph: graph, before: before)
        var writes = Set<Int>()
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [(block: graph.block(at: at), end: at)]
        while let (block, end) = waiting.popLast() {
            var found = false
            var position = end - 1
            while position >= graph.starts[block] {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                if !instruction.isData, let effect = instruction.effect, Self.writesContext(effect) {
                    writes.insert(position)
                    found = true
                    break
                }
                position -= 1
            }
            if found { continue }
            if block == 0 || before[block].isEmpty { return (true, nil) }
            for from in before[block] where !seen[from] {
                seen[from] = true
                waiting.append((from, graph.end(of: from)))
            }
        }
        let pair = SIMD2(site.target.term, site.x20)
        for write in writes.sorted() {
            if refused.users[write] == nil {
                refused.users[write] = try users(of: write, refused.calls, context, start, uses, &flow, stubs: stubs)
            }
            let found = refused.users[write]!
            if found.other || found.pairs.contains(where: { $0 != pair }) { return (true, body.address(write)) }
        }
        return (writes.isEmpty, nil)
    }

    /// Whether there is a write of x20 on every way to the site, and every user of each of those writes is a
    /// call of the same pair or a call that takes nothing in x20.
    private mutating func isSet(_ at: Int, _ site: SCSite, _ calls: [UInt64: SCSite], _ context: SCPairs,
                                _ known: inout [Int: SCUsers], _ start: UInt64, _ uses: SCUses, _ flow: inout SCFlow, program: SDProgram,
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
                if Self.writesContext(effect) {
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
        let pair = SIMD2(site.target.term, site.x20)
        for write in Set(writes) {
            if known[write] == nil {
                known[write] = try users(of: write, calls, context, start, uses, &flow, stubs: stubs)
            }
            let found = known[write]!
            if found.other || found.pairs.contains(where: { $0 != pair }) { return false }
        }
        return true
    }

    private mutating func users(of write: Int, _ calls: [UInt64: SCSite], _ context: SCPairs, _ start: UInt64,
                                _ uses: SCUses, _ flow: inout SCFlow, stubs: [UInt64: String]) throws -> SCUsers {
        let body = context.body, graph = context.graph
        var found = SCUsers()
        var entered = [Bool](repeating: false, count: graph.starts.count)
        var paths = [(block: graph.block(at: write), from: write + 1)]
        while let (block, from) = paths.popLast() {
            var ended = false
            var position = from
            while position < graph.end(of: block) {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else {
                    found.other = true
                    return found
                }
                let address = body.address(position)
                let outside = effect.target.map { $0 == body.address(0) || body.index(of: $0) == nil } ?? true
                let user = switch effect.kind {
                case .call, .callRegister, .return: true
                case .branchRegister: tableJumps[address] == nil && !flow.openSwitches.contains(address)
                case .branch, .branchIf: outside || Self.readsContext(instruction)
                default: Self.readsContext(instruction)
                }
                if user {
                    if let call = calls[address] {
                        // A call of an imported C function through its pointer, or of a value witness, which
                        // has the C convention, takes nothing. Another has to be a call of the pair.
                        if try !(effect.kind == .callRegister && takesNothing(call, start, uses, &flow)) {
                            if instruction.word >> 5 & 31 == 20 {
                                found.other = true
                                return found
                            }
                            found.pairs.insert(SIMD2(call.target.term, call.x20))
                        }
                    } else if !(effect.kind == .call && effect.target.map({ takesNothing($0, stubs) }) == true) {
                        found.other = true
                        return found
                    }
                }
                if Self.writesContext(effect) { ended = true; break }
                position += 1
            }
            if ended { continue }
            for to in graph.successors[block] where !entered[to] {
                entered[to] = true
                paths.append((to, graph.starts[to]))
            }
        }
        return found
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
        return Self.takingNothing.contains(SMBytes.ascii(symbol))
            || symbol.utf8.starts(with: "$s".utf8) && symbol.utf8.suffix(2).elementsEqual("Ma".utf8)
    }

    /// Whether a transparent `BLR` form: of an imported C function, or of a value witness.
    private mutating func takesNothing(_ call: SCSite, _ start: UInt64, _ uses: SCUses, _ flow: inout SCFlow) throws
        -> Bool {
        if case .imported(let symbol) = flow.terms[call.target.term], Self.takingNothing.contains(SMBytes.ascii(symbol.string)) {
            return true
        }
        if let known = transparentSites[call.address] { return known }
        let answer = try row(call, start, open: false, uses, &flow).convention != nil
        transparentSites[call.address] = answer
        return answer
    }

    /// A word that reads x20 other than to store it in the frame.
    private func isContextUse(_ instruction: SDBody.Instruction, _ effect: ARM64Effect) -> Bool {
        guard Self.readsContext(instruction) else { return false }
        let word = instruction.word
        guard effect.kind == .store, !effect.vector, let base = effect.rn, base == 29 || base == 31,
              (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == 20 }) else { return true }
        // A register offset in x20 is another read than that of the stored register.
        return word & 0x3b20_0c00 == 0x3820_0800 && word >> 16 & 31 == 20
    }

    /// §5.4, takes a context, as far as the function at `index` says it itself: whether some way from its start
    /// reaches a context use in it, and else the functions whose starts its ways go on to by a `B`. Each function
    /// is walked once.
    mutating func contextWays(_ index: Int, _ followed: Set<UInt64>, _ body: SDBody, _ graph: SCGraph,
                              _ sites: [SCSite], _ program: SDProgram, _ flow: SCFlow,
                              stubs: [UInt64: String]) throws -> (use: Bool, goes: [Int]) {
        if body.instructions.isEmpty { return (false, []) }
        var targets: [UInt64: Int32] = [:]
        for site in sites { targets[site.address] = site.target.term }
        /// Whether a way goes on behind a call of the C function.
        func returns(_ symbol: String) -> Bool {
            Self.takingNothing.contains(SMBytes.ascii(symbol)) && symbol != "__stack_chk_fail"
        }
        var goes: [Int] = []
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [0]
        seen[0] = true
        while let block = waiting.popLast() {
            var ended = false
            for position in graph.starts[block]..<graph.end(of: block) {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { ended = true; break }
                if isContextUse(instruction, effect) { return (true, []) }
                let address = body.address(position)
                switch effect.kind {
                case .call:
                    if let target = effect.target, let symbol = stubs[target], returns(symbol) { break }
                    ended = true
                case .callRegister:
                    if let target = targets[address], case .imported(let symbol) = flow.terms[target],
                       returns(symbol.string) { break }
                    ended = true
                case .return, .trap:
                    ended = true
                case .branchRegister:
                    if tableJumps[address] == nil && !flow.openSwitches.contains(address) { ended = true }
                case .branch:
                    // A `B` to the start of another function goes on there; its own start is seen already.
                    if let target = effect.target, body.index(of: target) == nil {
                        ended = true
                        if followed.contains(target), let other = program.function(at: target), other != index {
                            goes.append(other)
                        }
                    }
                default:
                    break
                }
                if ended || Self.writesContext(effect) { ended = true; break }
            }
            if ended { continue }
            for to in graph.successors[block] where !seen[to] {
                seen[to] = true
                waiting.append(to)
            }
        }
        return (false, goes)
    }

    /// Whether a way from the start of the function reaches a context read of its own, and the functions that
    /// have to take no context for the others.
    mutating func contextNeeds(_ body: SDBody, _ start: UInt64, _ sites: [SCSite], _ uses: SCUses,
                               entered: Bool, _ flow: inout SCFlow,
                               stubs: [UInt64: String]) throws -> (read: Bool, calls: [UInt64]) {
        let graph = uses.graph
        if body.instructions.isEmpty { return (true, []) }
        var calls: [UInt64] = []
        /// Notes a `BL` or a branch that leaves; false when it is a context read.
        func leads(_ target: UInt64?) -> Bool {
            guard let target else { return false }
            if stubs[target] != nil { return takesNothing(target, stubs) }
            guard functionAddresses.contains(target) else { return false }
            calls.append(target)
            return true
        }
        // Plain reachability: a way goes on behind every write of x20.
        var seen = [Bool](repeating: false, count: graph.starts.count)
        var waiting = [0]
        seen[0] = true
        while let block = waiting.popLast() {
            var ended = false
            for position in graph.starts[block]..<graph.end(of: block) {
                try resolver.work.add(1)
                let instruction = body.instructions[position]
                guard !instruction.isData, let effect = instruction.effect else { return (true, []) }
                let address = body.address(position)
                if Self.readsContext(instruction) || Self.takesFromFrame(effect) { return (true, []) }
                switch effect.kind {
                case .call:
                    if !leads(effect.target) { return (true, []) }
                case .callRegister:
                    guard let site = sites.first(where: { $0.address == address }) else { return (true, []) }
                    if case .imported(let symbol) = flow.terms[site.target.term], Self.takingNothing.contains(SMBytes.ascii(symbol.string)) {
                        break
                    }
                    guard !entered, try takesNothing(site, start, uses, &flow) else { return (true, []) }
                case .branch, .branchIf:
                    if let target = effect.target, target != body.address(0), body.index(of: target) == nil,
                       !leads(target) { return (true, []) }
                    if effect.target == nil { return (true, []) }
                case .branchRegister:
                    if flow.openSwitches.contains(address) || tableJumps[address] == nil { return (true, []) }
                default:
                    break
                }
                if effect.kind == .return || effect.kind == .trap {
                    ended = true
                    break
                }
            }
            if ended { continue }
            if graph.end(of: block) == body.instructions.count, let last = body.instructions.last?.effect?.kind,
               // A `BL` there does not return: it has been judged as the call that it is.
               ![.return, .branch, .branchRegister, .trap, .call].contains(last) {
                return (true, [])
            }
            for to in graph.successors[block] where !seen[to] {
                seen[to] = true
                waiting.append(to)
            }
        }
        return (false, calls)
    }

    // MARK: The row

    /// Gives the row the state `function` when §5.4 says so. `v` is the term of the target.
    func functionRow(_ call: inout SwiftSlotCalls.Call, _ site: SCSite, _ start: UInt64, _ flow: SCFlow) -> Bool {
        let v = site.target.term
        var block = false
        if case .load(let base, _, 16, _) = flow.terms[v], case .returned(let place, 0) = flow.terms[base],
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
        // Every caller states the pointer, one of them an import: what the row would leave open is listed.
        if !block && !pair && !closed, site.form == "blr" || site.form == "br",
           site.target.marks == SIMD8<Int32>(), case .arg(let register) = flow.terms[v],
           let stated = statedByCallers(register, start, flow), !stated.symbols.isEmpty,
           stated.functions.count + stated.symbols.count <= 64 {
            call.state = "function"
            call.reason = nil
            call.call = "unstated"
            call.basis = "arguments"
            call.targets = stated.functions.sorted().map { "0x" + String($0, radix: 16) }
            call.symbols = stated.symbols.sorted().map(\.string)
            call.complete = true
            return true
        }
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
                // A word with a mark is no sibling.
                if site.x20Marked || siblings(v, site.x20, flow) == nil { call.contextFrom = source(site.x20, flow) }
            } else {
                call.call = "unstated"
            }
        }
        guard held else { return true }
        call.closed = closed
        let ends = arms(v, flow)
        if closed, let found {
            call.targets = found.sorted().map { "0x" + String($0, radix: 16) }
            call.basis = ends.contains { if case .arg = flow.terms[$0] { true } else { false } }
                ? "arguments" : "returned"
            return true
        }
        let open = openness(v, start, flow)
        call.openReason = open.reason
        call.openDetail = open.detail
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
            // DUP and INS of an allocated lane: a lane of eight bytes fills two.
            let lane = rm & 15
            if word & 0xbfe0_fc00 == 0x0e00_0c00 { return lane != 0 && (lane != 8 || word >> 30 & 1 != 0) && first }
            return word & 0xffe0_fc00 == 0x4e00_1c00 && lane != 0 && first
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
