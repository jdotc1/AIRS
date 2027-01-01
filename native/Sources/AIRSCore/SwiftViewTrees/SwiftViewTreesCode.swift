import Foundation

/// The rows from code (§8): which closure values the code reached from a root gives to a `Button` or a scene
/// initializer. The values are those of the static data contract's address flow at the call.
struct SwiftViewTreeCode {
    /// §8.2: the initializers that are read, with the registers that hold the function and its context.
    private static let initializers: [String: Entry] = {
        var table: [String: Entry] = [:]
        for line in SwiftViewTreeInitializers.table.split(separator: "\n") {
            let parts = line.split(separator: " ")
            guard parts.count == 6, let function = Int(parts[2]), let context = Int(parts[3]),
                  let identifier = Int(parts[5]), (0..<8).contains(function), (0..<8).contains(context),
                  (-1..<7).contains(identifier) else { continue }
            table[String(parts[0])] = Entry(kind: String(parts[1]), function: function, context: context,
                                            title: parts[4] == "1", identifier: identifier < 0 ? nil : identifier)
        }
        return table
    }()

    private struct Entry: Sendable {
        let kind: String
        let function, context: Int
        let title: Bool
        let identifier: Int?
    }

    /// §8.5: the calls whose strings are read for a root, with the first register.
    private static let literalCalls: [String: Int] = [
        SwiftViewTreeLiterals.key: 0,
        "$s7SwiftUI5ImageV10systemNameACSS_tcfC": 0,
        "$s7SwiftUI5LabelVA2A4TextVRszAA5ImageVRs_rlE_06systemE0ACyAeGGAA18LocalizedStringKeyV_SStcfC": 4,
        "$s7SwiftUI11WindowGroupV2id5title11lazyContentACyxGSSSg_AA4TextVSgxyctcfC": 0,
        "$s7SwiftUI11WindowGroupV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC": 4,
        "$s7SwiftUI6WindowV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC": 4,
    ]

    /// The rows from code would take the document over its limit.
    private struct TooManyRows: Error {}

    private static func add(_ row: SwiftViewTrees.Row, _ result: inout SwiftViewTrees, _ rowLimit: Int) throws {
        guard result.rows.count < rowLimit else { throw TooManyRows() }
        result.rows.append(row)
    }

    /// One call of an initializer, with what it states.
    private struct Stated {
        let site, inner, caller: UInt64
        let symbol, kind: String
        var row: SwiftViewTrees.Row
    }

    private let program: SDProgram
    private let image: SMImage

    /// All the rows of §8, or none of them and one declined entry, whatever stops the reading but a cancellation.
    static func append(to result: inout SwiftViewTrees, _ resolver: inout SMResolver, rowLimit: Int,
                       sources: SwiftMetadataDocument? = nil) throws {
        let mark = result.rows.count
        let reason: String
        do {
            return try rows(to: &result, &resolver, rowLimit, sources)
        } catch is TooManyRows {
            reason = "rowLimit"
        } catch let refusal as SwiftMetadataRefusal {
            reason = refusal.code
        } catch let declined as SMDeclined {
            reason = declined.reason
        }
        result.rows.removeSubrange(mark...)
        result.declined.append(.init(record: nil, descriptor: nil, reason: "code:" + reason))
    }

    private static func rows(to result: inout SwiftViewTrees, _ resolver: inout SMResolver, _ rowLimit: Int,
                             _ metadata: SwiftMetadataDocument?) throws {
        let roots = result.rows.indices.filter { result.rows[$0].parent == nil && result.rows[$0].address != nil }
        if roots.isEmpty { return }
        var reader = try SDCodeReader(&resolver)
        reader.literalUses = false
        var program = reader.program()
        var symbols: [UInt64: String] = [:]
        for (stub, symbol) in reader.stubSymbols {
            if initializers[SMBytes.ascii(symbol)] != nil || isButtonInitializer(symbol) {
                symbols[stub] = symbol
                program.watched.insert(stub)
            }
            if symbol == "swift_allocObject" { program.boxAllocators.insert(stub) }
        }
        program.watchesPlaces = metadata != nil
        let flow = try SDAddressFlow.read(program, &resolver.work)
        let code = SwiftViewTreeCode(program: program, image: resolver.image)
        let captures = SwiftViewTreeCaptures(program: program, image: resolver.image, symbols: reader.stubSymbols)

        var literals = SwiftViewTreeLiterals(program: program, image: resolver.image, symbols: reader.stubSymbols)
        var wanted: [String: [Int]] = [:]
        for (symbol, register) in literalCalls { wanted[symbol, default: []].append(register) }
        for (symbol, entry) in initializers {
            if let register = entry.identifier, wanted[symbol]?.contains(register) != true {
                wanted[symbol, default: []].append(register)
            }
        }
        // §8.8: the places that reach an initializer's call through a tail, by the function that holds them.
        var tails: [SDCode.Place: SwiftViewTreeTails.Tail] = [:]
        var tailsByCaller: [UInt64: [UInt64: SwiftViewTreeTails.Tail]] = [:]
        for (place, call) in flow.placed {
            guard let symbol = symbols[call.target], initializers[symbol] != nil,
                  let direct = program.instruction(at: place.site)?.effect,
                  direct.kind == .call || direct.kind == .branch, let target = direct.target,
                  let links = SwiftViewTreeTails.links(program, from: target, to: place.inner) else { continue }
            tails[place] = SwiftViewTreeTails.Tail(symbol: symbol, links: links)
            tailsByCaller[call.function, default: [:]][place.site] = tails[place]
        }
        let replaced = try onlyTails(program, tails, &resolver.work)
        var read: [UInt64: [SwiftViewTreeLiterals.Call]] = [:]
        func calls(_ function: UInt64, _ work: inout SMWork) throws -> [SwiftViewTreeLiterals.Call] {
            if let known = read[function] { return known }
            let found = try literals.calls(function, wanted: wanted, tails: tailsByCaller[function] ?? [:], &work)
            read[function] = found
            return found
        }

        var sources = metadata.map { SwiftViewTreeSources(program: program, types: $0.types) }
        sources?.stubs = reader.stubSymbols
        var stated: [Stated] = []
        var excluded = Set<UInt64>()
        var places = flow.watched.map { (SDCode.Place(site: $0.key, inner: $0.key), $0.value) }
        places.removeAll { replaced.contains($0.1.function) && initializers[symbols[$0.1.target] ?? ""] != nil }
        places += tails.keys.compactMap { place in flow.placed[place].map { (place, $0) } }
        places.sort { ($0.0.site, $0.0.inner) < ($1.0.site, $1.0.inner) }
        for (place, call) in places {
            let site = place.site
            let through = tails[place]?.links ?? []
            guard let symbol = symbols[call.target] else { continue }
            var row = SwiftViewTrees.Row(kind: initializers[symbol]?.kind ?? "action")
            if let entry = initializers[symbol] {
                try code.values(&row, call.registers[entry.function], call.registers[entry.context], &resolver)
                if case .types(let types) = row.captures, let box = row.box {
                    // §8.8: at a tail they are read at c, from the register that reaches i's context register.
                    let context = SwiftViewTreeTails.origin(entry.context, through)
                    let values = try context.map {
                        try captures.values(function: call.function, site: site, context: $0, metadata: box,
                                            types: types.map(\.type), &resolver.work)
                    } ?? types.map { _ in SwiftViewTreeCaptures.unknown("changedInTail") }
                    row.captures = .types(zip(types, values).map {
                        SwiftViewTrees.Captures.Capture(type: $0.type, value: $1)
                    })
                }
            } else {
                row.captures = .unknown
            }
            // §8.9: not for a row of an initializer that the table does not list.
            if let entry = initializers[symbol], row.function == nil,
               let outcome = try sources?.source(function: call.function, site: site, through: through,
                                                 registers: (entry.function, entry.context), &resolver) {
                switch outcome {
                case .source(let found): row.source = found
                case .unknown(let reason): row.sourceUnknown = SwiftViewTreeSources.stated(reason)
                }
            }
            // §8.1: only what an action row states is not searched; the code of a scene's content is.
            if row.kind == "action" {
                for address in [row.function, row.forwarder, row.address, row.branchesTo] {
                    if let address { excluded.insert(address) }
                }
            }
            stated.append(Stated(site: site, inner: place.inner, caller: call.function, symbol: symbol,
                                 kind: row.kind, row: row))
        }

        let witnesses = Set(roots.compactMap { result.rows[$0].address })
        var reached: [Set<UInt64>] = []
        var times: [UInt64: Int] = [:]
        for root in roots {
            let start = result.rows[root].address!
            let found = try code.reach(start, without: excluded.union(witnesses), &resolver.work)
            reached.append(found)
            for function in found { times[function, default: 0] += 1 }
        }
        // The calls whose key stands under an `action` or `closure` row, by root.
        var tied = [Set<UInt64>](repeating: [], count: roots.count)
        for (position, root) in roots.enumerated() {
            var orders: [String: Int] = [:]
            for entry in stated where reached[position].contains(entry.caller) {
                if entry.kind == "closure" && result.rows[root].kind != "app" { continue }
                var row = entry.row
                row.parent = root
                row.role = entry.kind
                row.order = orders[entry.kind, default: 0]
                orders[entry.kind, default: 0] += 1
                row.evidence = ["call:0x" + String(entry.site, radix: 16), "symbol:" + entry.symbol,
                                "function:0x" + String(entry.caller, radix: 16)]
                if entry.inner != entry.site {
                    row.evidence.insert("through:0x" + String(entry.inner, radix: 16), at: 1)
                }
                if times[entry.caller, default: 0] > 1 { row.evidence.append("sharedFunction") }
                row.evidence += entry.row.source?.evidence ?? []
                try add(row, &result, rowLimit)
                let id = result.rows.count - 1
                // Which node or scene it belongs to is not stated.
                var edge = SwiftViewTrees.Row(kind: "unknown")
                edge.parent = id
                edge.role = entry.kind == "action" ? "node" : "scene"
                edge.order = 0
                edge.reason = "notProven"
                try add(edge, &result, rowLimit)
                guard let known = initializers[entry.symbol] else {
                    edge.role = "closure"
                    edge.reason = "unlistedInitializer"
                    try add(edge, &result, rowLimit)
                    continue
                }
                let found = try calls(entry.caller, &resolver.work)
                guard let call = found.first(where: { $0.address == entry.site }) else { continue }
                if known.title, let site = call.keyCall,
                   let literal = found.first(where: { $0.address == site })?.strings[0] {
                    var title = literalRow(literal, at: site, call: entry.site, symbol: SwiftViewTreeLiterals.key,
                                           function: nil, register: 0)
                    title.parent = id
                    title.role = "title"
                    title.order = 0
                    try add(title, &result, rowLimit)
                    tied[position].insert(site)
                }
                if let register = known.identifier, let literal = call.strings[register] {
                    var row = literalRow(literal, at: entry.site, call: entry.site, symbol: entry.symbol,
                                         function: nil, register: register)
                    row.parent = id
                    row.role = "id"
                    row.order = 0
                    try add(row, &result, rowLimit)
                    // The id is not listed under the root a second time.
                    tied[position].insert(entry.site)
                    tied[position].insert(entry.inner)
                }
            }
        }
        // §8.10.
        if let metadata {
            try SwiftViewTreeSlots.apply(to: &result, from: 0, program: program, stubs: reader.stubSymbols,
                                         types: metadata.types, &resolver)
        }
        // §8.5: the other strings, by root, function, call and register.
        for (position, root) in roots.enumerated() {
            var order = 0
            for function in reached[position].sorted() {
                try Task.checkCancellation()
                for call in try calls(function, &resolver.work).sorted(by: { $0.address < $1.address }) {
                    guard let register = literalCalls[call.symbol], let literal = call.strings[register],
                          !tied[position].contains(call.address) else { continue }
                    var row = literalRow(literal, at: call.address, call: call.address, symbol: call.symbol,
                                         function: function, register: register)
                    if times[function, default: 0] > 1 { row.evidence.append("sharedFunction") }
                    row.parent = root
                    row.role = "literal"
                    row.order = order
                    order += 1
                    try add(row, &result, rowLimit)
                    var edge = SwiftViewTrees.Row(kind: "unknown")
                    edge.parent = result.rows.count - 1
                    edge.role = "node"
                    edge.order = 0
                    edge.reason = "notProven"
                    try add(edge, &result, rowLimit)
                }
            }
        }
    }

    private static func literalRow(_ literal: SwiftViewTreeLiterals.Literal, at address: UInt64, call: UInt64,
                                   symbol: String, function: UInt64?, register: Int) -> SwiftViewTrees.Row {
        var row = SwiftViewTrees.Row(kind: "literal")
        row.value = literal.value
        row.address = address
        row.evidence = ["call:0x" + String(call, radix: 16), "symbol:" + symbol]
        if let function { row.evidence.append("function:0x" + String(function, radix: 16)) }
        row.evidence += ["register:x" + String(register), "form:" + literal.form]
        row.evidence += literal.words.map { "word:0x" + String($0, radix: 16) }
        return row
    }

    private static func isButtonInitializer(_ symbol: String) -> Bool {
        symbol.utf8.starts(with: "$s7SwiftUI6ButtonV".utf8) && symbol.utf8.reversed().starts(with: "Cf".utf8)
    }

    // MARK: Tails

    /// §8.8: the functions that hold the initializer's call of a tail and that nothing else names: each `B`,
    /// `BL`, conditional branch and address formation of them is a recorded place or a link of one.
    private static func onlyTails(_ program: SDProgram, _ tails: [SDCode.Place: SwiftViewTreeTails.Tail],
                                  _ work: inout SMWork) throws -> Set<UInt64> {
        var found: Set<UInt64> = []
        var named: Set<UInt64> = []
        for (place, tail) in tails {
            found.insert(tail.links.last!.body.start)
            named.insert(place.site)
            for link in tail.links.dropLast() { named.insert(link.body.address(link.call)) }
        }
        if found.isEmpty { return [] }
        for index in program.starts.indices {
            let body = program.body(index)
            try work.add(body.instructions.count)
            var pages: [UInt32: UInt64] = [:]
            for (position, instruction) in body.instructions.enumerated() where !instruction.isData {
                let word = instruction.word, at = body.address(position)
                let immediate = UInt64((word >> 5 & 0x7ffff) << 2 | (word >> 29 & 3))
                let signed = immediate >= 1 << 20 ? immediate &- 1 << 21 : immediate
                if let kind = instruction.effect?.kind, kind == .branch || kind == .branchIf || kind == .call,
                   let target = instruction.effect?.target, !named.contains(at),
                   kind == .call || body.index(of: target) == nil {
                    found.remove(target)
                }
                if word & 0x9f00_0000 == 0x1000_0000 { found.remove(at &+ signed) }  // ADR
                var formed: (register: UInt32, page: UInt64)?
                if word & 0x9f00_0000 == 0x9000_0000 {  // ADRP
                    formed = (word & 31, (at & ~0xfff) &+ signed &<< 12)
                } else if word & 0xff80_0000 == 0x9100_0000, let page = pages[word >> 5 & 31] {  // ADD
                    found.remove(page &+ UInt64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0))
                }
                if let writes = instruction.effect?.writes {
                    for register in pages.keys where writes >> register & 1 != 0 { pages[register] = nil }
                }
                if let formed { pages[formed.register] = formed.page }
            }
        }
        return found
    }

    // MARK: The code of a body

    /// §8.1: the root's function and every function that a reached one branches to or forms the address of.
    private func reach(_ start: UInt64, without excluded: Set<UInt64>, _ work: inout SMWork) throws -> Set<UInt64> {
        var found: Set<UInt64> = []
        var pending = [start]
        while let next = pending.popLast() {
            guard let index = program.function(at: next), !found.contains(next) else { continue }
            found.insert(next)
            let body = program.body(index)
            try work.add(body.instructions.count)
            var pages: [UInt32: UInt64] = [:]
            func follow(_ target: UInt64) {
                if !excluded.contains(target) { pending.append(target) }
            }
            for (position, instruction) in body.instructions.enumerated() where !instruction.isData {
                let word = instruction.word, at = body.address(position)
                let immediate = UInt64((word >> 5 & 0x7ffff) << 2 | (word >> 29 & 3))
                let signed = immediate >= 1 << 20 ? immediate &- 1 << 21 : immediate
                if word & 0x7c00_0000 == 0x1400_0000, let target = instruction.effect?.target {
                    follow(target)
                }
                if word & 0x9f00_0000 == 0x1000_0000 { follow(at &+ signed) }  // ADR
                var formed: (register: UInt32, page: UInt64)?
                if word & 0x9f00_0000 == 0x9000_0000 {  // ADRP
                    formed = (word & 31, (at & ~0xfff) &+ signed &<< 12)
                } else if word & 0xff80_0000 == 0x9100_0000, let page = pages[word >> 5 & 31] {  // ADD
                    follow(page &+ UInt64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0))
                }
                if let writes = instruction.effect?.writes {
                    for register in pages.keys where writes >> register & 1 != 0 { pages[register] = nil }
                }
                if let formed { pages[formed.register] = formed.page }
            }
        }
        return found
    }

    // MARK: The function and its captures

    /// §8.3 and §8.4.
    private func values(_ row: inout SwiftViewTrees.Row, _ function: SDValue, _ context: SDValue,
                        _ resolver: inout SMResolver) throws {
        if function.tag == .address, program.function(at: function.bits) != nil { row.function = function.bits }
        row.captures = .unknown
        if context.tag == .constant && context.bits == 0 {
            row.captures = SwiftViewTrees.Captures.none
            row.address = row.function
        } else if context.tag == .box, let types = try boxTypes(context.bits, &resolver) {
            row.captures = .types(types.map { SwiftViewTrees.Captures.Capture(type: $0, value: .string("unknown")) })
            row.box = context.bits
            row.forwarder = row.function
            row.branchesTo = row.function.flatMap { Self.branch($0, program) }
        }
    }

    private func number(_ address: UInt64, _ width: Int) -> UInt64? { program.number(address, width) }

    /// The types of a box: metadata of kind `0x400` with a capture descriptor without metadata sources.
    private func boxTypes(_ metadata: UInt64, _ resolver: inout SMResolver) throws -> [String]? {
        guard metadata <= .max - 24, number(metadata, 8) == 0x400 else { return nil }
        let descriptor: UInt64
        do {
            guard case .local(let target) = try resolver.resolve(metadata + 16) else { return nil }
            descriptor = target
        } catch is SMDeclined {
            return nil
        }
        guard descriptor <= .max - 0x1000, let count = number(descriptor, 4), let sources = number(descriptor + 4, 4),
              sources == 0, count <= 256 else { return nil }
        var types: [String] = []
        for index in 0..<count {
            let field = descriptor + 12 + index * 4
            guard let offset = number(field, 4), offset != 0 else { return nil }
            let name = field &+ UInt64(bitPattern: Int64(Int32(bitPattern: UInt32(offset))))
            guard let text = try resolver.typeRef(name).text else { return nil }
            types.append(text)
        }
        return types
    }

    /// Where a forwarder goes, when it only loads from its context, moves 64-bit registers and branches there.
    static func branch(_ forwarder: UInt64, _ program: SDProgram) -> UInt64? {
        guard let index = program.function(at: forwarder) else { return nil }
        let body = program.body(index)
        var holdsContext = true
        for (position, instruction) in body.instructions.enumerated() {
            let word = instruction.word
            if instruction.isData { return nil }
            if word & 0xfc00_0000 == 0x1400_0000 {
                guard let target = instruction.effect?.target, target != forwarder,
                      program.function(at: target) != nil, position < 32 else { return nil }
                return target
            }
            let single = word & 0xffc0_0000 == 0xf940_0000, pair = word & 0xffc0_0000 == 0xa940_0000
            if single || pair {
                guard holdsContext, word >> 5 & 31 == 20 else { return nil }
                if word & 31 == 20 || pair && word >> 10 & 31 == 20 { holdsContext = false }
            } else if word & 0xffe0_ffe0 == 0xaa00_03e0 {  // MOV
                if word & 31 == 20 { holdsContext = false }
            } else {
                return nil
            }
        }
        return nil
    }
}
