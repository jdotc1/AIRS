/// §2 and §4 to §8: the parameters, their context registers, what their callers pass, and their rows.

/// A register of a function in which it is handed a pointer that it calls, or hands on to a function that does.
struct SPParameter {
    let function: Int
    let register: Int
    /// The calls through it, as positions in the sites of the function.
    var calls: [Int] = []
    /// Bit m: xm is one of its context registers.
    var contexts: UInt8 = 0
    /// What each direct call of the function passes.
    var passes: [[SPPass]] = []
    var handedOn: [(at: UInt64, function: Int, register: Int)] = []

    /// §4: the one context register.
    var context: Int? { contexts.nonzeroBitCount == 1 ? contexts.trailingZeroBitCount : nil }
}

/// The lines of the table of `openReason`, in its order.
private enum SPLine: Int {
    case addressTaken, exported, entriesNotListed, pointersNotRead, callerNotRead, noCaller, unknownCaller,
         notFollowed, noSource, limit

    var text: String {
        switch self {
        case .addressTaken: "addressTaken"
        case .exported: "exported"
        case .entriesNotListed: "entriesNotListed"
        case .pointersNotRead: "pointersNotRead"
        case .callerNotRead: "callerNotRead"
        case .noCaller: "noCaller"
        case .unknownCaller: "unknownCaller"
        case .notFollowed: "notFollowed"
        case .noSource: "noSource"
        case .limit: "limit"
        }
    }

    var bit: UInt16 { 1 << UInt16(rawValue) }
}

/// What the callers of one parameter pass, by themselves.
private struct SPLocal {
    /// No more than one target over the limit of a row is kept.
    var functions = Set<UInt64>()
    var symbols = Set<SMBytes>()
    var null = false
    /// Whether a value arrives that is no `parameter`.
    var plain = false
    /// Whether a caller passes `unknown` or the function is not internal.
    var open = false
    var lines: UInt16 = 0
    /// The parameters that a `parameter` value names.
    var edges = Set<Int>()
}

/// The walk of §5 from one parameter: the members of R, and what arrives when the row is within the limits.
private struct SPWalk {
    var over = false
    var open = false
    var plain = false
    var lines: UInt16 = 0
    var functions: [UInt64] = []
    var symbols: [SMBytes] = []
    var null = false
}

/// A triple of §4, or with `target` -1 a step.
private struct SPNode: Hashable {
    let function: Int
    let target: Int
    let register: Int
}

private struct SPContext: Hashable {
    let from: SPKind
    let at: UInt64?
}

private struct SPArrival: Hashable {
    let value: SPValue
    let from: SPKind
    let at: UInt64?
}

/// What one triple or step gives by itself and what it leads to. A set that passes the limit of the pairs is not
/// filled further: a walk that holds the node is over.
private struct SPReach {
    var arrivals = Set<SPArrival>()
    var contexts = Set<SPContext>()
    var nodes = Set<SPNode>()
    /// The steps whose contexts go with these targets.
    var steps: [SPNode: Set<SPValue>] = [:]
    var over = false
}

private let spRowLimit = 64
private let spPairLimit = 256

/// The parameters and what is worked out about them.
struct SPTable {
    var reading: SPReading
    var parameters: [SPParameter] = []
    private var numbers: [Int: Int] = [:]
    private var locals: [SPLocal] = []
    private var walks: [Int: SPWalk] = [:]
    private var nodes: [SPNode: SPReach] = [:]
    private var closures: [SPNode: Set<SPContext>] = [:]
    private var sources: [SPNode: Bool] = [:]

    init(reading: SPReading) { self.reading = reading }

    mutating func document() throws -> SwiftParameterCalls {
        var document = SwiftParameterCalls(image: reading.building.result.image)
        document.counts.sites = reading.building.result.counts.sites
        document.counts.outsideFunctions = reading.building.result.counts.outsideFunctions
        var rows: [UInt64: Int] = [:]
        for (position, row) in reading.building.result.calls.enumerated() { rows[row.address] = position }
        try find(rows, &document.counts)
        try findContexts(rows)
        try readCallers()
        try gather()
        try state(rows, &document)
        var strings = 0, items = 0
        document.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        return document
    }

    private mutating func number(_ function: Int, _ register: Int) -> Int {
        if let known = numbers[function * 8 + register] { return known }
        numbers[function * 8 + register] = parameters.count
        parameters.append(SPParameter(function: function, register: register))
        return parameters.count - 1
    }

    private func existing(_ function: Int, _ register: Int) -> Int? { numbers[function * 8 + register] }

    // MARK: §6 and §2, step 1

    /// Counts every site, notes the calls through parameters and finds what hands on to them.
    mutating func find(_ rows: [UInt64: Int], _ counts: inout SwiftParameterCalls.Counts) throws {
        for function in reading.program.starts.indices {
            for (position, site) in reading.sites[function].enumerated() {
                guard let row = rows[site.address].map({ reading.building.result.calls[$0] }) else { continue }
                try reading.building.resolver.work.add(values: 1)
                switch place(site, row, function) {
                case .call(let register):
                    let found = number(function, register)
                    parameters[found].calls.append(position)
                case .notCovered(let kind): counts.notCovered[kind, default: 0] += 1
                case .elsewhere(let kind): counts.elsewhere[kind, default: 0] += 1
                }
            }
        }
        var next = 0
        while next < parameters.count {
            let parameter = parameters[next]
            next += 1
            for call in try reading.calls(of: parameter.function) {
                guard let holder = call.holder, reading.isRead(holder) else { continue }
                for pass in try reading.passes(call, parameter.register, context: nil) {
                    if case .parameter(let register) = pass.value { _ = number(holder, register) }
                }
            }
        }
    }

    private enum Place {
        case call(Int), notCovered(String), elsewhere(String)
    }

    /// §6: the first line that applies.
    private func place(_ site: SCSite, _ row: SwiftSlotCalls.Call, _ function: Int) -> Place {
        switch row.state {
        case "proven", "convention", "indicated": return .elsewhere("table")
        case "notSlot", "jumpTable": return .elsewhere("notPointer")
        default: break
        }
        if !reading.isRead(function) { return .notCovered("otherEntry") }
        let v = site.target.term, flow = reading.flow
        if !reading.known(v) { return .notCovered("lost") }
        if case .arg(let register) = flow.terms[v], register < 8 { return .call(register) }
        let roots = SPTerms.roots(v, flow)
        let received = roots.contains {
            switch $0 {
            case .arg, .stackArg: true
            default: false
            }
        }
        if received && flow.terms.contains(v, { if case .either = $0 { true } else { false } }) {
            return .notCovered("select")
        }
        if case .stackArg = flow.terms[v] { return .notCovered("stackArgument") }
        if roots.contains(.arg(20)) { return .notCovered("captureBox") }
        if roots.contains(.arg(22)) { return .notCovered("asyncContext") }
        if received { return .notCovered("field") }
        if roots.contains(where: { if case .word = $0 { true } else { false } }) { return .notCovered("lost") }
        return .elsewhere("notReceived")
    }

    // MARK: §4, step 2

    mutating func findContexts(_ rows: [UInt64: Int]) throws {
        var waiting: [(parameter: Int, register: Int)] = []
        func add(_ parameter: Int, _ register: Int) {
            if parameters[parameter].contexts & 1 << UInt8(register) != 0 { return }
            parameters[parameter].contexts |= 1 << UInt8(register)
            waiting.append((parameter, register))
        }
        for position in parameters.indices {
            let parameter = parameters[position]
            for call in parameter.calls {
                let site = reading.sites[parameter.function][call]
                guard parameter.register < 7, let row = rows[site.address],
                      reading.building.result.calls[row].pair == "arguments" else { continue }
                add(position, parameter.register + 1)
            }
        }
        var next = 0
        while next < waiting.count {
            let (position, register) = waiting[next]
            next += 1
            let parameter = parameters[position]
            for call in try reading.calls(of: parameter.function) {
                guard let holder = call.holder, reading.isRead(holder) else { continue }
                for pass in try reading.passes(call, parameter.register, context: register) {
                    guard case .parameter(let handed) = pass.value, pass.from.kind == .argument,
                          pass.from.register >= 0, let target = existing(holder, handed) else { continue }
                    add(target, pass.from.register)
                }
            }
        }
    }

    // MARK: §3, step 3

    mutating func readCallers() throws {
        var items = 0
        for position in parameters.indices {
            let parameter = parameters[position]
            let calls = try reading.calls(of: parameter.function)
            // Ends a document that is too large before it is all made.
            items += 1 + calls.count
            try SMBudget.require(items <= SMBudget.items)
            var passes: [[SPPass]] = []
            passes.reserveCapacity(calls.count)
            for call in calls {
                let found = try reading.passes(call, parameter.register, context: parameter.context)
                passes.append(found)
                guard let holder = call.holder, reading.isRead(holder) else { continue }
                for pass in found {
                    guard case .parameter(let handed) = pass.value, let target = existing(holder, handed) else {
                        continue
                    }
                    parameters[target].handedOn.append((call.at, parameter.function, parameter.register))
                }
            }
            parameters[position].passes = passes
        }
    }

    // MARK: §5, step 4

    /// Why a function is not internal: the condition, its place and the line of the table of `openReason`.
    private func failure(_ function: Int) -> (condition: Int, at: UInt64?, line: SPLine)? {
        let building = reading.building, start = reading.start(function)
        if building.internalStarts.contains(start) { return nil }
        let condition = building.notInternal[start] ?? 5
        switch condition {
        case 1: return (1, building.waysIn[start], .addressTaken)
        case 2:
            let exported = building.exports?[start] != nil || isEntryPoint(start)
            return (2, nil, exported ? .exported : .entriesNotListed)
        case 3: return (3, building.failingWords[start], .addressTaken)
        case 4: return (4, nil, .pointersNotRead)
        default:
            let unread = building.branchesTo[start]?.filter { item in
                item.holder.map(reading.entered.contains) ?? true
            }.map(\.at).min()
            return (5, unread, unread == nil ? .noCaller : .callerNotRead)
        }
    }

    /// Whether `LC_MAIN` names the address.
    private func isEntryPoint(_ address: UInt64) -> Bool {
        let image = reading.building.image
        var offset = 32
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            if command == 0x8000_0028, size >= 16, image.imageBase &+ image.u64(file: offset + 8) == address {
                return true
            }
            offset += size
        }
        return false
    }

    /// What the callers of each parameter pass, by itself.
    mutating func gather() throws {
        locals = try parameters.map { parameter in
            var local = SPLocal()
            if let failed = failure(parameter.function) { local.open = true; local.lines |= failed.line.bit }
            let calls = try reading.calls(of: parameter.function)
            for (call, passes) in zip(calls, parameter.passes) {
                for pass in passes {
                    switch pass.value {
                    case .function(let address):
                        local.plain = true
                        if local.functions.count <= spRowLimit { local.functions.insert(address) }
                    case .symbol(let symbol):
                        local.plain = true
                        if local.symbols.count <= spRowLimit { local.symbols.insert(symbol) }
                    case .null:
                        local.plain = true
                        local.null = true
                    case .unknown(let reason):
                        local.plain = true
                        local.open = true
                        local.lines |= (reason.isNotFollowed ? SPLine.notFollowed : .unknownCaller).bit
                    case .parameter(let register):
                        if let holder = call.holder, let target = existing(holder, register) {
                            local.edges.insert(target)
                        }
                    }
                }
            }
            return local
        }
    }

    private mutating func walk(_ parameter: Int) throws -> SPWalk {
        if let known = walks[parameter] { return known }
        var found = SPWalk()
        var members = [parameter], seen: Set<Int> = [parameter]
        var next = 0
        while next < members.count && !found.over {
            let local = locals[members[next]]
            next += 1
            if local.edges.count > spRowLimit { found.over = true; break }
            try reading.building.resolver.work.add(values: 1 + local.edges.count)
            for other in local.edges where seen.insert(other).inserted { members.append(other) }
            if members.count > spRowLimit { found.over = true }
        }
        var functions = Set<UInt64>(), symbols = Set<SMBytes>()
        if !found.over {
            for member in members {
                let local = locals[member]
                try reading.building.resolver.work.add(values: 1 + local.functions.count + local.symbols.count)
                functions.formUnion(local.functions)
                symbols.formUnion(local.symbols)
                found.null = found.null || local.null
                found.plain = found.plain || local.plain
                found.open = found.open || local.open
                found.lines |= local.lines
                if functions.count + symbols.count > spRowLimit { found.over = true; break }
            }
        }
        if found.over {
            found = SPWalk(over: true)
        } else {
            found.functions = functions.sorted()
            found.symbols = symbols.sorted { $0.string.utf8.lexicographicallyPrecedes($1.string.utf8) }
        }
        walks[parameter] = found
        return found
    }

    // MARK: §4, step 5

    private func isInternal(_ function: Int) -> Bool {
        reading.building.internalStarts.contains(reading.start(function))
    }

    private mutating func reach(_ node: SPNode) throws -> SPReach {
        if let known = nodes[node] { return known }
        var found = SPReach()
        func over() -> Bool {
            found.arrivals.count > spPairLimit || found.contexts.count > spPairLimit
                || found.nodes.count + found.steps.count > spPairLimit || found.steps.values.contains { $0.count > spPairLimit }
        }
        for call in try reading.calls(of: node.function) {
            if found.over { break }
            try reading.building.resolver.work.add(values: 1)
            let holder = call.holder.flatMap { reading.isRead($0) ? $0 : nil }
            if node.target < 0 {
                for from in try reading.contexts(call, node.register) {
                    if from.kind == .argument, from.register >= 0, let holder {
                        found.nodes.insert(SPNode(function: holder, target: -1, register: from.register))
                    } else {
                        found.contexts.insert(SPContext(from: from.kind, at: call.at))
                    }
                }
            } else if let holder {
                for pass in try reading.passes(call, node.target, context: node.register) {
                    let argument = pass.from.kind == .argument && pass.from.register >= 0
                    switch pass.value {
                    case .function, .symbol, .null:
                        if argument {
                            let step = SPNode(function: holder, target: -1, register: pass.from.register)
                            found.steps[step, default: []].insert(pass.value)
                        } else {
                            found.arrivals.insert(SPArrival(value: pass.value, from: pass.from.kind, at: call.at))
                        }
                    case .parameter(let register):
                        if argument {
                            found.nodes.insert(SPNode(function: holder, target: register,
                                                      register: pass.from.register))
                        } else if let target = existing(holder, register) {
                            let arrived = try walk(target)
                            var values = arrived.functions.map(SPValue.function) + arrived.symbols.map(SPValue.symbol)
                            if arrived.null { values.append(.null) }
                            try reading.building.resolver.work.add(values: values.count)
                            for value in values {
                                found.arrivals.insert(SPArrival(value: value, from: pass.from.kind, at: call.at))
                            }
                        }
                    case .unknown:
                        break
                    }
                }
            }
            if over() { found.over = true }
        }
        nodes[node] = found
        return found
    }

    /// The steps that `step` reaches, itself included; each has been reached by a walk within the limit.
    private mutating func closure(_ step: SPNode) throws -> [SPNode] {
        var found = [step], seen: Set<SPNode> = [step]
        var next = 0
        while next < found.count {
            let node = try reach(found[next])
            next += 1
            try reading.building.resolver.work.add(values: 1 + node.nodes.count)
            for other in node.nodes where seen.insert(other).inserted { found.append(other) }
        }
        return found
    }

    /// Whether the step, with all that it reaches, has a context of its own.
    private mutating func hasSource(_ step: SPNode) throws -> Bool {
        if let known = sources[step] { return known }
        var found = false
        for node in try closure(step) where !found {
            found = try !reach(node).contexts.isEmpty || !isInternal(node.function)
        }
        sources[step] = found
        return found
    }

    /// §4: the contexts of a step.
    private mutating func contexts(_ step: SPNode) throws -> Set<SPContext> {
        if let known = closures[step] { return known }
        var found = Set<SPContext>()
        for node in try closure(step) where found.count <= spPairLimit {
            let direct = try reach(node).contexts
            try reading.building.resolver.work.add(values: 1 + direct.count)
            found.formUnion(direct)
            if try !isInternal(node.function) || !hasSource(node) { found.insert(SPContext(from: .unknown, at: nil)) }
        }
        closures[step] = found
        return found
    }

    /// The pairs of one parameter; nil over a limit.
    private mutating func pairs(_ parameter: SPParameter, _ register: Int) throws -> [SwiftParameterCalls.Pair]? {
        let first = SPNode(function: parameter.function, target: parameter.register, register: register)
        var found = [first], seen: Set<SPNode> = [first]
        var arrivals = Set<SPArrival>()
        var steps: [(step: SPNode, values: Set<SPValue>)] = []
        var next = 0
        while next < found.count {
            let node = try reach(found[next])
            next += 1
            if node.over { return nil }
            try reading.building.resolver.work.add(values: 1 + node.arrivals.count + node.nodes.count
                                                   + node.steps.count)
            arrivals.formUnion(node.arrivals)
            for other in node.nodes where seen.insert(other).inserted { found.append(other) }
            for (step, values) in node.steps {
                steps.append((step, values))
                if seen.insert(step).inserted { found.append(step) }
            }
            if found.count > spPairLimit || arrivals.count > spPairLimit { return nil }
        }
        for (step, values) in steps {
            let contexts = try contexts(step)
            for value in values {
                try reading.building.resolver.work.add(values: contexts.count)
                for context in contexts { arrivals.insert(SPArrival(value: value, from: context.from, at: context.at)) }
                if arrivals.count > spPairLimit { return nil }
            }
        }
        let sorted = arrivals.sorted { a, b in
            if a.value != b.value { return SPValue.precedes(a.value, b.value) }
            if a.from != b.from { return a.from.rawValue < b.from.rawValue }
            guard let second = b.at else { return false }
            guard let one = a.at else { return true }
            return one < second
        }
        return sorted.map { arrival in
            var pair = SwiftParameterCalls.Pair(kind: arrival.value.kind, from: arrival.from.text, at: arrival.at)
            if case .function(let address) = arrival.value { pair.address = address }
            if case .symbol(let symbol) = arrival.value { pair.symbol = symbol.string }
            return pair
        }
    }

    // MARK: The document

    mutating func state(_ rows: [UInt64: Int], _ document: inout SwiftParameterCalls) throws {
        var items = 0
        for number in parameters.indices.sorted(by: {
            (parameters[$0].function, parameters[$0].register) < (parameters[$1].function, parameters[$1].register)
        }) {
            let parameter = parameters[number]
            let start = reading.start(parameter.function)
            let failed = failure(parameter.function)
            if document.functions.last?.address != start {
                var function = SwiftParameterCalls.Function(address: start, isInternal: failed == nil)
                function.condition = failed.map { UInt64($0.condition) }
                function.at = failed?.at
                document.functions.append(function)
                document.counts.functions += 1
                if failed == nil { document.counts.internalFunctions += 1 }
            }
            let row = try self.row(number, failed?.line, rows)
            items += row.calls.count + row.callers.count + (row.pairs?.count ?? 0) + row.handedOn.count
            try SMBudget.require(items <= SMBudget.items)
            document.counts.parameters += 1
            document.counts.state[row.state, default: 0] += 1
            for call in row.calls {
                document.counts.calls += 1
                if call.complete { document.counts.callsComplete += 1 }
                else { document.counts.callsOpen[call.openReason ?? "", default: 0] += 1 }
            }
            document.counts.callers += row.callers.count
            for caller in row.callers {
                for passed in caller.passes { document.counts.passes[passed.kind, default: 0] += 1 }
            }
            document.functions[document.functions.count - 1].parameters.append(row)
        }
    }

    private mutating func row(_ number: Int, _ failed: SPLine?, _ rows: [UInt64: Int]) throws
        -> SwiftParameterCalls.Parameter {
        let parameter = parameters[number]
        let arrived = try walk(number)
        var row = SwiftParameterCalls.Parameter(register: parameter.register)
        row.limit = arrived.over
        row.summary.functions = arrived.functions
        row.summary.symbols = arrived.symbols.map(\.string)
        row.summary.null = arrived.null
        row.contextRegister = parameter.context
        row.contextAmbiguous = parameter.contexts.nonzeroBitCount > 1
        row.moreCallers = failed != nil
        if let failed {
            row.state = "notInternal"; row.openReason = failed.text
        } else if arrived.over {
            row.state = "overLimit"; row.openReason = SPLine.limit.text
        } else if arrived.open || !arrived.plain {
            var lines = arrived.lines
            if !arrived.plain { lines |= SPLine.noSource.bit }
            row.state = "unknownCaller"
            row.openReason = SPLine(rawValue: lines.trailingZeroBitCount)?.text
        } else {
            row.state = arrived.symbols.isEmpty ? "closed" : "closedButForImports"
            row.complete = true
        }
        if let register = parameter.context, !arrived.over {
            row.pairs = try pairs(parameter, register)
            row.pairsOverLimit = row.pairs == nil
        }

        var handed = parameter.handedOn.map {
            SwiftParameterCalls.HandedOn(at: $0.at, function: reading.start($0.function), register: $0.register)
        }
        handed.sort { ($0.at, $0.function, $0.register) < ($1.at, $1.function, $1.register) }
        for item in handed where row.handedOn.last != item { row.handedOn.append(item) }

        let sites = reading.sites[parameter.function]
        for position in parameter.calls.sorted(by: { sites[$0].address < sites[$1].address }) {
            let site = sites[position]
            guard let found = rows[site.address].map({ reading.building.result.calls[$0] }) else { continue }
            var call = SwiftParameterCalls.Call(address: site.address, form: site.form)
            call.targetCount = arrived.functions.count + arrived.symbols.count
            call.complete = row.complete
            call.openReason = row.openReason
            call.authenticated = site.form != "blr" && site.form != "br" || site.target.marks[0] != 0
            if found.context == "x20", found.pair != nil {
                call.observed.x20 = "pair"
            } else if found.contextBy == "targets" {
                call.observed.x20 = "targets"
                call.observed.from = found.contextFrom
            }
            if found.pair == "arguments" && parameter.register < 7 { call.contextRegister = parameter.register + 1 }
            call.observed.errorCleared = found.errorCleared
            call.observed.errorTested = found.errorTested
            row.calls.append(call)
        }

        let calls = try reading.calls(of: parameter.function)
        var unknown: [UInt64] = []
        for (call, passes) in zip(calls, parameter.passes) {
            var open = false
            var passed: [SwiftParameterCalls.Passed] = []
            for pass in passes {
                var item = SwiftParameterCalls.Passed(kind: pass.value.kind)
                var none = false
                switch pass.value {
                case .function(let address): item.address = address
                case .symbol(let symbol): item.symbol = symbol.string
                case .null: break
                case .parameter(let register):
                    item.register = register
                    if !arrived.over, let holder = call.holder, let target = existing(holder, register),
                       try walk(target).open { open = true }
                case .unknown(let reason):
                    item.reason = reason.rawValue
                    open = true
                    none = reason == .noFunction || reason == .otherEntry
                }
                if parameter.context != nil && !none {
                    item.context = .init(from: pass.from.kind.text,
                                         register: pass.from.register >= 0 ? pass.from.register : nil)
                }
                passed.append(item)
            }
            if open { unknown.append(call.at) }
            row.callers.append(.init(at: call.at, function: call.holder.map(reading.start), form: call.form,
                                     passes: passed))
        }
        if !arrived.over { row.unknownAt = unknown }
        return row
    }
}
