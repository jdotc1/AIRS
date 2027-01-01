import Foundation

/// The literal strings that a function passes to its calls (§8.5), and which `LocalizedStringKey` an
/// initializer is given (§8.6). Only the words that form constants are followed; nothing is run.
struct SwiftViewTreeLiterals {
    static let key = "$s7SwiftUI18LocalizedStringKeyV13stringLiteralACSS_tcfC"
    private static let initializer = "$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC"

    /// One literal `String`: how it is built and the addresses that make it.
    struct Literal: Equatable, Sendable {
        let value, form: String
        let words: [UInt64]
    }

    /// What one call of a function is given.
    struct Call: Sendable {
        let address: UInt64
        let symbol: String
        /// By first register: the strings that are proven there.
        var strings: [Int: Literal] = [:]
        /// The call of the key constructor whose four result words are in x0 to x3.
        var keyCall: UInt64?
    }

    /// The most instructions that may form one word.
    private static let wordLimit = 64

    private enum Value: Equatable {
        case unknown
        case number(UInt64, Set<UInt64>)
        /// One of the two words of the result of the string literal initializer.
        case half(Literal, call: UInt64, second: Bool, Set<UInt64>)
        /// One of the four result words of a key constructor.
        case key(call: UInt64, index: Int)
        /// An address in the frame, from the stack pointer at the function's start.
        case frame(Int64)
    }

    /// The registers and the frame, as the static data contract follows them (its 4.1 and 4.2).
    private struct State: Equatable {
        /// x0 to x30, then the stack pointer.
        var registers = [Value](repeating: .unknown, count: 32)
        /// By offset from the stack pointer at the function's start.
        var slots: [Int64: Value] = [:]
        /// The lowest address in the frame that a register but x29 and the stack pointer has received.
        var low = Int64.max
        /// `low` below every slot.
        static let below = Int64.min / 2

        static var entry: State {
            var state = State()
            state.registers[31] = .frame(0)
            return state
        }

        func isFrame(_ register: Int) -> Bool {
            if case .frame = registers[register] { true } else { false }
        }

        mutating func set(_ register: Int, _ value: Value) {
            registers[register] = value
            if register < 29 || register == 30, case .frame(let offset) = value { low = min(low, offset) }
        }

        mutating func forgetAboveLow() {
            if low != .max { slots = slots.filter { $0.key <= low &- 8 } }
        }

        mutating func meet(_ other: State) {
            func moves(_ mine: Value, _ theirs: Value) -> Bool {
                if mine == theirs { return false }
                if case .frame = mine { return true }
                if case .frame = theirs { return true }
                return false
            }
            let moved = (0..<31).contains { $0 != 29 && moves(registers[$0], other.registers[$0]) }
                || slots.contains { moves($0.value, other.slots[$0.key] ?? .unknown) }
                || other.slots.contains { moves($0.value, slots[$0.key] ?? .unknown) }
            for register in 0..<32 where registers[register] != other.registers[register] {
                registers[register] = .unknown
            }
            slots = slots.filter { other.slots[$0.key] == $0.value }
            low = moved ? Self.below : min(low, other.low)
        }
    }

    private let program: SDProgram
    private let image: SMImage
    private let symbols: [UInt64: String]
    /// The same for the calls inside the short functions that are gone through, by target.
    private var lostByTarget: [UInt64: SDCallLosses.Loss] = [:]

    init(program: SDProgram, image: SMImage, symbols: [UInt64: String]) {
        self.program = program
        self.image = image
        self.symbols = symbols
    }

    /// The calls of imported symbols in the function that starts at `function`, each with the strings at
    /// the registers of `wanted`. Empty when no constant of the function is stated.
    mutating func calls(_ function: UInt64, wanted: [String: [Int]], tails: [UInt64: SwiftViewTreeTails.Tail] = [:],
                        _ work: inout SMWork) throws -> [Call] {
        try Task.checkCancellation()
        guard let index = program.function(at: function) else { return [] }
        let body = program.body(index)
        let count = body.instructions.count
        if count == 0 { return [] }
        try work.add(count)

        // What each call of a function of the image does not keep, by the position of the call.
        var lost: [Int: SDCallLosses.Loss] = [:]
        for (position, instruction) in body.instructions.enumerated() where !instruction.isData {
            guard instruction.effect?.kind == .call, let target = instruction.effect?.target,
                  let callee = program.function(at: target) else { continue }
            lost[position] = try program.viewLosses(callee, &work)
        }
        for instruction in body.instructions where !instruction.isData {
            guard let effect = instruction.effect, effect.kind == .call || effect.kind == .branch,
                  let target = effect.target else { continue }
            try lostInside(target, depth: 0, &work)
        }

        var leaders: Set<Int> = [0]
        for (position, instruction) in body.instructions.enumerated() {
            if instruction.isData { leaders.insert(position + 1); continue }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .branch, .branchIf:
                if let target = effect.target, let at = body.index(of: target) {
                    leaders.insert(at)
                } else if effect.kind == .branchIf {
                    leaders.insert(position + 1)
                    continue
                }
                leaders.insert(position + 1)
            case .branchRegister: return []
            case .return, .trap: leaders.insert(position + 1)
            default: break
            }
        }
        let starts = leaders.filter { $0 < count }.sorted()
        var ends: [Int: Int] = [:]
        for (place, start) in starts.enumerated() { ends[start] = place + 1 < starts.count ? starts[place + 1] : count }

        var states: [Int: State] = [0: .entry]
        var pending: Set<Int> = [0]
        var steps = 0
        while let start = pending.min() {
            pending.remove(start)
            var state = states[start]!
            let end = ends[start]!
            try work.add(end - start + state.slots.count)
            steps += 1
            if steps & 15 == 0 { try Task.checkCancellation() }
            if steps > 64 * starts.count { return [] }
            for position in start..<end { step(body, position, &state, lost[position] ?? .init(), nil) }
            for next in successors(body, end - 1) {
                var passed = state
                // A key is followed only on a straight line.
                passed.registers = passed.registers.map { if case .key = $0 { return .unknown }; return $0 }
                if var held = states[next] {
                    let before = held
                    held.meet(passed)
                    if held != before { states[next] = held; pending.insert(next) }
                } else {
                    states[next] = passed
                    pending.insert(next)
                }
            }
        }
        // A block that no direct way leads to could bring other values to a call.
        if starts.contains(where: { states[$0] == nil && !isPadding(body, $0..<ends[$0]!) }) { return [] }

        var found: [Call] = []
        let reader = self
        for start in starts {
            guard var state = states[start] else { continue }
            for position in start..<ends[start]! {
                if let tail = tails[body.address(position)] {
                    found.append(reader.call(tail, body.address(position), state, wanted: wanted))
                }
                reader.step(body, position, &state, lost[position] ?? .init()) { address, symbol, before in
                    var call = Call(address: address, symbol: symbol)
                    reader.read(before, wanted: wanted[SMBytes.ascii(symbol)] ?? [], into: &call)
                    found.append(call)
                }
            }
        }
        return found
    }

    private func read(_ state: State, wanted: [Int], into call: inout Call) {
        for register in wanted {
            if let literal = string(state.registers[register], state.registers[register + 1]) {
                call.strings[register] = literal
            }
        }
        if case .key(let site, 0) = state.registers[0],
           (1..<4).allSatisfy({ state.registers[$0] == .key(call: site, index: $0) }) {
            call.keyCall = site
        }
    }

    /// §8.8: what the initializer's call inside a tail is given, from what the call at `site` starts with. It
    /// stands under `site`; a tail that changes one of x0 to x3 gives no key.
    private func call(_ tail: SwiftViewTreeTails.Tail, _ site: UInt64, _ state: State,
                      wanted: [String: [Int]]) -> Call {
        var state = state
        var writes: UInt32 = 0
        for link in tail.links {
            for at in 0..<link.call {
                writes |= link.body.instructions[at].effect?.writes ?? .max
                step(link.body, at, &state, .init(), nil)
            }
        }
        var call = Call(address: site, symbol: tail.symbol)
        read(state, wanted: wanted[SMBytes.ascii(tail.symbol)] ?? [], into: &call)
        if writes & 0xf != 0 { call.keyCall = nil }
        return call
    }

    /// What the calls inside a short function do not keep.
    private mutating func lostInside(_ target: UInt64, depth: Int, _ work: inout SMWork) throws {
        guard depth < 4, symbols[target] == nil, let index = program.function(at: target),
              let body = try program.short(index, &work) else { return }
        try work.add(body.instructions.count)
        for instruction in body.instructions {
            guard let effect = instruction.effect, effect.kind == .call || effect.kind == .branch,
                  let inner = effect.target else { continue }
            // A branch out of a short function loses what the function that it goes on to does.
            if let callee = program.function(at: inner) {
                lostByTarget[inner] = try program.viewLosses(callee, &work)
            }
            try lostInside(inner, depth: depth + 1, &work)
        }
    }

    /// The function at `target` when it is one of the image that the static data contract's flow goes through.
    private func short(_ target: UInt64) -> SDBody? {
        guard symbols[target] == nil, let index = program.function(at: target) else { return nil }
        return program.short(index)
    }

    /// Of x19 to x28, what a function saves in a frame of its own before it writes it and loads back.
    private static func restored(_ body: SDBody) -> [Int] {
        var written: UInt32 = 0, stored: UInt32 = 0, loaded: UInt32 = 0
        var framed = false
        for instruction in body.instructions {
            let word = instruction.word
            framed = framed || instruction.effect?.writesSP == true
            let pair = word & 0xfc00_0000 == 0xa800_0000
            let single = word & 0xffc0_0000 == 0xf900_0000 || word & 0xffc0_0000 == 0xf940_0000
                || word & 0xffa0_0000 == 0xf800_0000
            let base = word >> 5 & 31
            if (pair || single) && (base == 29 || base == 31) {
                var mask: UInt32 = 1 << (word & 31)
                if pair { mask |= 1 << (word >> 10 & 31) }
                if word >> 22 & 1 == 1 { loaded |= mask } else { stored |= mask & ~written }
            }
            written |= instruction.effect?.writes ?? 0
        }
        let both = framed ? stored & loaded : 0
        return (19..<29).filter { both >> UInt32($0) & 1 != 0 }
    }

    /// Words that nothing runs into: `NOP` and `BRK`.
    private func isPadding(_ body: SDBody, _ range: Range<Int>) -> Bool {
        range.allSatisfy {
            let word = body.instructions[$0].word
            return word == 0xd503_201f || word & 0xffe0_001f == 0xd420_0000
        }
    }

    private func successors(_ body: SDBody, _ last: Int) -> [Int] {
        let instruction = body.instructions[last]
        let next = last + 1 < body.instructions.count ? [last + 1] : []
        if instruction.isData { return [] }
        guard let effect = instruction.effect else { return next }
        let target = effect.target.flatMap { body.index(of: $0) }
        switch effect.kind {
        case .branch: return target.map { [$0] } ?? []
        case .branchIf: return next + (target.map { [$0] } ?? [])
        case .branchRegister, .return, .trap: return []
        default: return next
        }
    }

    // MARK: One word

    private func step(_ body: SDBody, _ position: Int, _ state: inout State, _ lost: SDCallLosses.Loss,
                      _ visit: ((UInt64, String, State) -> Void)?, depth: Int = 0) {
        let instruction = body.instructions[position]
        if instruction.isData { return }
        let word = instruction.word, address = body.address(position)
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        let wide = word >> 31 == 1
        let mask: UInt64 = wide ? .max : 0xffff_ffff
        func read(_ register: Int) -> Value { register == 31 ? .number(0, []) : state.registers[register] }
        func write(_ value: Value) { if rd != 31 { state.set(rd, value) } }
        func constant(_ value: UInt64, _ from: Set<UInt64>) -> Value {
            let words = from.union([address])
            return words.count > Self.wordLimit ? .unknown : .number(value & mask, words)
        }

        if let effect = instruction.effect,
           effect.kind == .call || effect.kind == .callRegister || effect.kind == .branch {
            let inside = effect.kind == .branch && effect.target.flatMap { body.index(of: $0) } != nil
            if !inside { call(effect.target, address, &state, lost, visit, depth: depth) }
            return
        }
        // A word that computes with an address in the frame moves it.
        if instruction.effect != nil {
            var sources = SDAddressFlow.computes(word)
            while sources != 0 {
                if state.isFrame(sources.trailingZeroBitCount) { state.low = State.below }
                sources &= sources - 1
            }
        }
        if word & 0x1f80_0000 == 0x1280_0000 {  // MOVN, MOVZ, MOVK
            let operation = word >> 29 & 3, shift = UInt64(word >> 21 & 3) * 16
            let immediate = UInt64(word >> 5 & 0xffff) << shift
            switch operation {
            case 0: return write(constant(~immediate, []))
            case 2: return write(constant(immediate, []))
            case 3:
                guard case .number(let held, let from) = read(rd) else { return write(.unknown) }
                return write(constant(held & ~(0xffff << shift) | immediate, from))
            default: return write(.unknown)
            }
        }
        if word & 0x1f80_0000 == 0x1200_0000 {  // AND, ORR, EOR, ANDS with an immediate
            let operation = word >> 29 & 3
            let source = read(rn)
            if instruction.effect?.writesSP == true { state.registers[31] = .unknown }
            guard operation < 2, let immediate = Self.bitMask(word) else { return write(.unknown) }
            if !wide, operation == 0, immediate == 1, case .key(_, 2) = source { return write(source) }
            guard case .number(let held, let from) = source else { return write(.unknown) }
            return write(constant(operation == 0 ? held & immediate : held | immediate, from))
        }
        if word & 0x7f20_0000 == 0x2a00_0000 {  // ORR with a shifted register
            let shift = word >> 22 & 3, amount = UInt64(word >> 10 & 63)
            if rn == 31, shift == 0, amount == 0 {
                switch read(rm) {
                case .number(let held, let from): return write(constant(held, from))
                // A 32-bit move clears the upper half: only a 64-bit one carries a part of a result.
                case let other: return write(wide ? other : .unknown)
                }
            }
            guard shift == 0, case .number(let first, let one) = read(rn),
                  case .number(let second, let two) = read(rm), amount < 64 else { return write(.unknown) }
            return write(constant(first | second << amount, one.union(two)))
        }
        if word & 0x3f80_0000 == 0x1100_0000 {  // ADD, SUB with an immediate
            let immediate = UInt64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0)
            if wide, case .frame(let held) = state.registers[rn] {
                let amount = Int64(immediate)
                return state.set(rd, .frame(word >> 30 & 1 == 1 ? held &- amount : held &+ amount))
            }
            if rd == 31 { state.registers[31] = .unknown; return }
            guard rn != 31, case .number(let held, let from) = read(rn) else { return write(.unknown) }
            return write(constant(word >> 30 & 1 == 1 ? held &- immediate : held &+ immediate, from))
        }
        if word & 0x1f00_0000 == 0x1000_0000 {  // ADR, ADRP
            let immediate = UInt64((word >> 5 & 0x7ffff) << 2 | (word >> 29 & 3))
            let signed = immediate >= 1 << 20 ? immediate &- 1 << 21 : immediate
            let value = word >> 31 == 1 ? (address & ~0xfff) &+ signed &<< 12 : address &+ signed
            return write(.number(value, [address]))
        }
        guard let effect = instruction.effect else {
            // What a register held before is not known to have stayed in the frame, or out of it.
            let low = state.low
            state = State()
            state.low = low
            return
        }
        if effect.kind == .load || effect.kind == .store || effect.kind == .update {
            return memory(effect, word, &state)
        }
        for register in 0..<31 where effect.writes >> register & 1 != 0 { state.registers[register] = .unknown }
        if effect.writesSP { state.registers[31] = .unknown }
    }

    /// Words stored in the frame and loaded from it again, as the static data contract has them (its 4.2).
    private func memory(_ effect: ARM64Effect, _ word: UInt32, _ state: inout State) {
        func forgetWritten() {
            for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 {
                state.registers[register] = .unknown
            }
        }
        guard let rn = effect.rn.map(Int.init) else { return forgetWritten() }
        if SDAddressFlow.movedByRegister(effect, word, inFrame: { state.isFrame($0) }) { state.low = State.below }
        let base = state.registers[rn]
        var place: Int64?
        if case .frame(let held) = base, let offset = effect.offset { place = held &+ Int64(offset) }
        let registers = effect.registers.map { Int($0) }
        let whole = !effect.vector && effect.width == 8 && effect.kind != .update
        let held = registers.map { $0 == 31 ? Value.unknown : state.registers[$0] }
        forgetWritten()
        if effect.kind != .load {
            if let place {
                let end = place &+ Int64(effect.size)
                state.slots = state.slots.filter { $0.key >= end || $0.key &+ 8 <= place }
                if whole {
                    for (position, value) in held.enumerated() {
                        // §8.6: a key that goes through the stack is not followed.
                        switch value {
                        case .unknown, .key: break
                        default: state.slots[place &+ 8 * Int64(position)] = value
                        }
                    }
                }
            } else if rn == 29 || rn == 31 {
                state.slots.removeAll()
            } else {
                state.forgetAboveLow()
            }
        }
        let loads = effect.kind == .load && !effect.vector
        if loads, whole, let place {
            for (position, register) in registers.enumerated()
            where register != 31 && registers.filter({ $0 == register }).count == 1 {
                state.set(register, state.slots[place &+ 8 * Int64(position)] ?? .unknown)
            }
        }
        // The base that the same word changes, unless it loads it, too.
        if loads && registers.contains(rn) {
            if effect.step != 0 { state.registers[rn] = .unknown }
        } else if let step = effect.step {
            if case .frame(let from) = base { state.set(rn, .frame(from &+ Int64(step))) }
        } else {
            state.registers[rn] = .unknown
        }
    }

    private func call(_ target: UInt64?, _ address: UInt64, _ state: inout State, _ lost: SDCallLosses.Loss,
                      _ visit: ((UInt64, String, State) -> Void)?, depth: Int) {
        // §8.5: the words of a short function are gone through, so what it does not write is kept.
        if depth < 4, let target, let body = short(target) {
            goThrough(body, &state, depth: depth + 1)
            // §8.6: a key survives a call in x19 to x28 only, a short one included.
            for register in 0...18 { if case .key = state.registers[register] { state.registers[register] = .unknown } }
            return
        }
        let symbol = target.flatMap { symbols[$0] }
        let before = state
        if let symbol { visit?(address, symbol, before) }
        for register in 0...18 { state.registers[register] = .unknown }
        state.registers[30] = .unknown
        // A caller passes null in x21 to a callee that can throw.
        if case .number(0, _) = state.registers[21] { state.registers[21] = .unknown }
        for register in 19...28 where lost.registers >> UInt32(register) & 1 != 0 {
            state.registers[register] = .unknown
        }
        if lost.throughFrame { state.low = State.below }
        state.forgetAboveLow()
        if lost.frame { state.slots.removeAll() }
        if symbol.map({ SMBytes.same($0, Self.key) }) == true {
            for index in 0..<4 { state.registers[index] = .key(call: address, index: index) }
        }
        if symbol == Self.initializer, case .number(let start, let one) = before.registers[0],
           case .number(let length, let two) = before.registers[1],
           let value = text(start, length) {
            let words = one.union(two).union([address, start])
            let literal = Literal(value: value, form: "initializer", words: words.sorted())
            state.registers[0] = .half(literal, call: address, second: false, words)
            state.registers[1] = .half(literal, call: address, second: true, words)
        }
    }

    private func goThrough(_ body: SDBody, _ state: inout State, depth: Int) {
        let restored = Self.restored(body)
        let held = restored.map { state.registers[$0] }
        // A final `B` runs after the loads.
        func close() {
            for (register, value) in zip(restored, held) { state.registers[register] = value }
        }
        for (position, instruction) in body.instructions.enumerated() {
            let effect = instruction.effect
            if effect?.kind == .return { break }
            if effect?.kind == .call || effect?.kind == .callRegister || effect?.kind == .branch {
                let lost = effect?.target.flatMap { lostByTarget[$0] } ?? .init()
                if effect?.kind == .branch { close() }
                call(effect?.target, body.address(position), &state, lost, nil, depth: depth)
                if effect?.kind == .branch { return }
            } else {
                step(body, position, &state, .init(), nil, depth: depth)
            }
        }
        close()
    }

    static func bitMask(_ word: UInt32) -> UInt64? {
        let n = word >> 22 & 1, immr = word >> 16 & 63, imms = word >> 10 & 63
        if word >> 31 == 0 && n == 1 { return nil }
        let pattern = n << 6 | (~imms & 63)
        guard pattern > 1 else { return nil }
        let size = UInt32(1) << UInt32(31 - pattern.leadingZeroBitCount)
        let ones = imms & (size - 1), rotate = immr & (size - 1)
        if ones == size - 1 { return nil }
        let full: UInt64 = size == 64 ? .max : (1 << UInt64(size)) - 1
        var element: UInt64 = (1 << UInt64(ones + 1)) - 1
        if rotate != 0 { element = (element >> UInt64(rotate) | element << UInt64(size - rotate)) & full }
        var result: UInt64 = 0
        for offset in stride(from: 0, to: 64, by: Int(size)) { result |= element << UInt64(offset) }
        return word >> 31 == 1 ? result : result & 0xffff_ffff
    }

    // MARK: The strings

    /// `count` bytes at `address` in a section that is not written, ended by the first zero byte, as UTF-8.
    private func text(_ address: UInt64, _ count: UInt64) -> String? {
        guard count <= 65_536, image.sections.contains(where: {
                  $0.segmentName == Array("__TEXT".utf8) && address >= $0.address && address - $0.address < $0.size
                      && count < $0.size - (address - $0.address)
              }),
              let at = try? image.offset(address, Int(count) + 1) else { return nil }
        let bytes = image.bytes[at..<(at + Int(count))]
        guard image.bytes[at + Int(count)] == 0, !bytes.contains(0) else { return nil }
        return String(bytes: bytes, encoding: .utf8)
    }

    /// The `String` that two words are: the small form or the large form of a literal.
    private func string(_ first: Value, _ second: Value) -> Literal? {
        if case .half(let literal, let one, false, let from) = first,
           case .half(_, let two, true, let other) = second, one == two {
            return Literal(value: literal.value, form: literal.form, words: from.union(other).sorted())
        }
        guard case .number(let low, let one) = first, case .number(let high, let two) = second else { return nil }
        let words = one.union(two)
        let top = high >> 56
        if top & 0xf0 == 0xe0 || top & 0xf0 == 0xa0 {
            let count = Int(top & 15)
            let all = (0..<15).map { UInt8(truncatingIfNeeded: ($0 < 8 ? low : high) >> UInt64(($0 % 8) * 8)) }
            let bytes = all[0..<count]
            guard all[count...].allSatisfy({ $0 == 0 }), bytes.allSatisfy({ $0 < 0x80 }) == (top & 0xf0 == 0xe0),
                  let value = String(bytes: bytes, encoding: .utf8) else { return nil }
            return Literal(value: value, form: "small", words: words.sorted())
        }
        let flags = low >> 48, count = low & 0xffff_ffff_ffff
        guard flags == 0xd000 || flags == 0x1000, high >> 56 == 0x80, count > 15 else { return nil }
        let start = (high & 0x00ff_ffff_ffff_ffff) &+ 32
        guard let value = text(start, count), value.utf8.allSatisfy({ $0 < 0x80 }) == (flags == 0xd000) else {
            return nil
        }
        return Literal(value: value, form: "large", words: words.union([start]).sorted())
    }
}
