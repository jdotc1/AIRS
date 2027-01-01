/// Contract 8.10: tuples that move whole or as another type, what lies in a modifier, how far a listed callee writes,
/// and what an unsafe region reaches.
extension SwiftViewTreeSlots {
    /// Is the type that the metadata `moved` names the whole of the tuple: N itself, `TupleView<N>`, or `TupleContent`
    /// of exactly the elements of N, in order?
    func wholeTuple(_ tuple: Base, _ moved: Key) -> Bool {
        if moved == tuple.metadata { return true }
        guard let name = text(tuple.metadata), !name.isEmpty, let spelled = text(moved), !spelled.isEmpty
        else { return false }
        let parts = proofs[tuple.call]?.elements
        for module in ["SwiftUI.", "SwiftUICore."] {
            if spelled == module + "TupleView<" + name + ">" { return true }
            let head = module + "TupleContent<"
            if let parts, parts.count > 1, spelled.utf8.starts(with: head.utf8), spelled.utf8.last == UInt8(ascii: ">") {
                var listed = Array(spelled.utf8.dropFirst(head.utf8.count).dropLast())
                if listed.starts(with: "Pack{".utf8) && listed.last == UInt8(ascii: "}") {
                    listed = Array(listed.dropFirst(5).dropLast())
                }
                if listed == Array(parts.joined(separator: ", ").utf8) { return true }
            }
        }
        return false
    }

    /// The first of a list of generic arguments, at its top level.
    static func firstArgument(_ text: [UInt8]) -> [UInt8] {
        var depth = 0
        for (i, byte) in text.enumerated() {
            let c = Character(UnicodeScalar(byte))
            if "<([{".contains(c) { depth += 1 }
            let previous = i == 0 ? text[text.count - 1] : text[i - 1]
            if ")]}".contains(c) || c == ">" && previous != UInt8(ascii: "-") { depth -= 1 }
            if c == "," && depth == 0 || depth < 0 { return Array(text[..<i]) }
        }
        return text
    }

    /// Is `address` in the modifier of a `ModifiedContent<X, ...>` whose content X is the value that stands at offset 0
    /// of the result region, by its initializer or by its last modifier?
    func beside(_ state: State, _ address: Address) -> Bool {
        guard address.region == .result, address.constant >= 0, address.offsets.count == 1,
              address.offsets[0].at == 0x24 else { return false }
        let head = "SwiftUI.ModifiedContent<"
        guard let value = state.live[Address(region: .result, constant: 0)],
              let identity = text(address.offsets[0].metadata), identity.utf8.starts(with: head.utf8)
        else { return false }
        let content = Self.firstArgument(Array(identity.utf8.dropFirst(head.utf8.count)))
        if let last = value.path.last {
            var symbol = Array(last.utf8.drop { $0 != UInt8(ascii: ":") }.dropFirst())
            if symbol.last == UInt8(ascii: "F") { symbol.removeLast() }
            return content.starts(with: Array("<<opaque return type of ".utf8) + symbol)
        }
        guard let effect = program.instruction(at: value.place)?.effect,
              effect.kind == .call || effect.kind == .branch, let target = effect.target,
              let stub = stubs[target] else { return false }
        let name = Array(stub.utf8.drop { $0 == UInt8(ascii: "_") })
        let prefix = Array("$s7SwiftUI".utf8)
        guard name.starts(with: prefix) else { return false }
        var at = prefix.count, length = 0
        while at < name.count, (48...57).contains(name[at]) {
            length = min(length * 10 + Int(name[at] - 48), 1 << 30)
            at += 1
        }
        if at == prefix.count { return false }
        let end = at + length
        guard end < name.count, name[end] == UInt8(ascii: "V") else { return false }
        return (content + [UInt8(ascii: "<")]).starts(with: Array("SwiftUI.".utf8) + name[at..<end] + [UInt8(ascii: "<")])
    }

    /// Are the 8 bytes at `at` certainly outside [to, to + size)?
    static func outside(_ at: Address, _ to: Address, _ size: Int64) -> Bool {
        var ours: [Loaded: Int] = [:], theirs: [Loaded: Int] = [:]
        for offset in to.offsets { ours[offset, default: 0] += 1 }
        for offset in at.offsets { theirs[offset, default: 0] += 1 }
        let below = at.constant &+ 8 <= to.constant, beyond = at.constant >= to.constant &+ size
        if ours == theirs { return below || beyond }
        if ours.allSatisfy({ $0.value <= theirs[$0.key, default: 0] }) { return beyond }
        return theirs.allSatisfy({ $0.value <= ours[$0.key, default: 0] }) && below
    }

    /// An address leaves what the flow follows: its region's values are lost, and those of the saved addresses that
    /// whoever has it can read.
    mutating func giveAway(_ value: Value?, _ state: inout State) {
        for one in Self.named(value).flatMap(reached) {
            for held in state.live.keys where held.region == one.region { lose(held, "usedByCall", &state) }
        }
    }

    /// §8.5: an unsafe region makes unsafe every region that an address in one of its cells points to.
    mutating func closeUnsafe(_ state: inout State, _ resolver: inout SMResolver) throws {
        while !state.unsafe.isEmpty {
            try resolver.work.add(values: 1 + state.cells.count)
            let more = state.cells.filter { cell, held in
                state.unsafe.contains(cell.region)
                    && Self.named(held).contains { !state.unsafe.contains($0.region) }
            }
            if more.isEmpty { return }
            for held in more.values { escape(held, &state) }
        }
    }

    mutating func loseElements(_ base: Address, _ state: inout State) {
        for address in Array(state.live.keys) where element(address, state)?.base == base {
            lose(address, "notATupleElement", &state)
        }
        state.spent.insert(base)
    }

    /// A tuple that is copied or taken whole as another type does not lend its first element.
    mutating func innerTuple(_ base: Address, _ moved: Value?, _ state: inout State) {
        guard let tuple = state.bases[base] else { return }
        if case .metadata(let key) = moved {
            if wholeTuple(tuple, key) { return }
            if let spelled = text(key), !spelled.isEmpty, spelled == proofs[tuple.call]?.elements?.first { return }
        }
        loseElements(base, &state)
        state.live[base] = nil
    }

    /// `memcpy`, `memmove`, `memset` and `bzero` with a constant length write and read that much.
    mutating func sized(_ name: String, _ state: inout State, _ resolver: inout SMResolver) throws -> Bool {
        guard let register = Self.sizedLengths[name], case .constant(let length) = state.registers[register],
              length < 1 << 31, case .address(let to) = state.registers[0] else { return false }
        var origin: Address?
        if name == "memcpy" || name == "memmove" {
            guard case .address(let from) = state.registers[1] else { return false }
            origin = from
        }
        let n = Int64(length)
        func inside(_ at: Address, _ start: Address) -> Bool {
            at.region == start.region && !Self.outside(at, start, n)
        }
        try resolver.work.add(values: 1 + state.live.count + state.cells.count + saved.count + state.bases.count)
        if let origin {
            for (cell, held) in state.cells where inside(cell, origin) { giveAway(held, &state) }
            for one in saved where inside(one.place, origin) { giveAway(.address(one.value), &state) }
        }
        for start in Array(state.live.keys) where inside(start, to) { lose(start, "writtenOver", &state) }
        for cell in Array(state.cells.keys) where inside(cell, to) { state.cells[cell] = nil }
        let gone = saved.filter { inside($0.place, to) }
        saved.removeAll { inside($0.place, to) }
        for one in gone {
            state.cells[one.place] = nil
            giveAway(.address(one.value), &state)
        }
        if n > 0 { mark(to, (n &+ 7) / 8 * 8, &state) }
        if to.region == .result { state.dirty = true }
        forget(&state)
        state.registers[0] = .address(to)
        return true
    }
}
