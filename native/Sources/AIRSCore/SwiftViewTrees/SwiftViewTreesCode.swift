import Foundation

/// The rows from code (§8): which closure values the code reached from a root gives to a `Button` or a scene
/// initializer. The values are those of the static data contract's address flow at the call.
struct SwiftViewTreeCode {
    /// §8.2: the initializers that are read, with the registers that hold the function and its context.
    private static let initializers: [String: (kind: String, function: Int, context: Int)] = {
        var table: [String: (kind: String, function: Int, context: Int)] = [:]
        for line in SwiftViewTreeInitializers.table.split(separator: "\n") {
            let parts = line.split(separator: " ")
            guard parts.count == 4, let function = Int(parts[2]), let context = Int(parts[3]),
                  (0..<8).contains(function), (0..<8).contains(context) else { continue }
            table[String(parts[0])] = (String(parts[1]), function, context)
        }
        return table
    }()

    /// One call of an initializer, with what it states.
    private struct Stated {
        let site, caller: UInt64
        let symbol, kind: String
        var row: SwiftViewTrees.Row
    }

    private let program: SDProgram
    private let image: SMImage

    static func append(to result: inout SwiftViewTrees, _ resolver: inout SMResolver) throws {
        let roots = result.rows.indices.filter { result.rows[$0].parent == nil && result.rows[$0].address != nil }
        if roots.isEmpty { return }
        var reader = try SDCodeReader(&resolver)
        reader.literalUses = false
        var program = reader.program()
        var symbols: [UInt64: String] = [:]
        for (stub, symbol) in reader.stubSymbols {
            if initializers[symbol] != nil || isButtonInitializer(symbol) {
                symbols[stub] = symbol
                program.watched.insert(stub)
            }
            if symbol == "swift_allocObject" { program.boxAllocators.insert(stub) }
        }
        if symbols.isEmpty { return }
        let flow = try SDAddressFlow.read(program, &resolver.work)
        let code = SwiftViewTreeCode(program: program, image: resolver.image)

        var stated: [Stated] = []
        var excluded = Set<UInt64>()
        for site in flow.watched.keys.sorted() {
            guard let call = flow.watched[site], let symbol = symbols[call.target] else { continue }
            var row = SwiftViewTrees.Row(kind: initializers[symbol]?.kind ?? "action")
            if let entry = initializers[symbol] {
                try code.values(&row, call.registers[entry.function], call.registers[entry.context], &resolver)
            } else {
                row.captures = .unknown
            }
            for address in [row.function, row.forwarder, row.address, row.branchesTo] {
                if let address { excluded.insert(address) }
            }
            stated.append(Stated(site: site, caller: call.function, symbol: symbol, kind: row.kind, row: row))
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
                if times[entry.caller, default: 0] > 1 { row.evidence.append("sharedFunction") }
                result.rows.append(row)
                // Which node or scene it belongs to is not stated.
                var edge = SwiftViewTrees.Row(kind: "unknown")
                edge.parent = result.rows.count - 1
                edge.role = entry.kind == "action" ? "node" : "scene"
                edge.order = 0
                edge.reason = "notProven"
                result.rows.append(edge)
                if Self.initializers[entry.symbol] == nil {
                    edge.role = "closure"
                    edge.reason = "unlistedInitializer"
                    result.rows.append(edge)
                }
            }
        }
    }

    private static func isButtonInitializer(_ symbol: String) -> Bool {
        symbol.utf8.starts(with: "$s7SwiftUI6ButtonV".utf8) && symbol.utf8.reversed().starts(with: "Cf".utf8)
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
            row.captures = .types(types)
            row.box = context.bits
            row.forwarder = row.function
            row.branchesTo = row.function.flatMap(branch)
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

    /// Where a forwarder goes, when it only loads from its context, moves registers and branches there.
    private func branch(_ forwarder: UInt64) -> UInt64? {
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
            let single = word & 0xbfc0_0000 == 0xb940_0000, pair = word & 0x7fc0_0000 == 0x2940_0000
            if single || pair {
                guard holdsContext, word >> 5 & 31 == 20 else { return nil }
                if word & 31 == 20 || pair && word >> 10 & 31 == 20 { holdsContext = false }
            } else if word & 0x7fe0_ffe0 == 0x2a00_03e0 {  // MOV
                if word & 31 == 20 { holdsContext = false }
            } else {
                return nil
            }
        }
        return nil
    }
}
