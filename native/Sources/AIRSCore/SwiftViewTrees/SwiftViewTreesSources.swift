/// Contract 8.9: what the action of a row without a function is read from. A small flow over one function keeps
/// facts on registers and frame cells; nothing is executed.
struct SwiftViewTreeSources {
    struct Source: Sendable {
        let type: String
        let descriptor: UInt64
        let field: String
        let optional: Bool
        /// The call for the metadata, the load of the offset and the load of the function word.
        let evidence: [String]
    }

    enum Outcome: Sendable {
        case source(Source)
        case unknown(String)
    }

    private enum Kind: Hashable {
        case unknown
        /// Paths that meet give different values.
        case mixed
        case entry(Int)
        case frame(Int64)
        case constant(UInt64)
        case sum(Int, Int)
        /// What the word at `site` adds: a loaded offset to a base, which is no part of the value.
        case indexed(site: UInt64, offset: Int)
        case offset(Int, Int64)
        case load(site: UInt64, address: Int, at: Int64, width: Int, ldrsw: Bool)
        /// x0 of the call at `site`: the metadata of the type of `descriptor`.
        case metadata(site: UInt64, descriptor: UInt64)
        case result(UInt64)
        case opaque(UInt64, Int)
    }

    /// Equal values have one number.
    private struct Values {
        var kinds: [Kind] = [.unknown, .mixed]
        var sizes = [1, 1]
        var numbers: [Kind: Int] = [.unknown: 0, .mixed: 1]

        mutating func number(_ kind: Kind) -> Int {
            if let known = numbers[kind] { return known }
            var size = 1
            var children: [Int] = []
            switch kind {
            case .sum(let a, let b): children = [a, b]
            case .offset(let base, _), .load(_, let base, _, _, _), .indexed(_, let base): children = [base]
            default: break
            }
            for child in children {
                if child == 1 { return 1 }
                if child == 0 { return 0 }
                size += sizes[child]
            }
            if size > 64 { return 0 }
            numbers[kind] = kinds.count
            kinds.append(kind)
            sizes.append(size)
            return kinds.count - 1
        }

        /// Whether the value was made by, or from one made by, the instruction at `site`.
        func stems(_ value: Int, from site: UInt64) -> Bool {
            switch kinds[value] {
            case .sum(let a, let b): stems(a, from: site) || stems(b, from: site)
            case .offset(let base, _): stems(base, from: site)
            case .indexed(_, let offset): stems(offset, from: site)
            case .load(let at, let base, _, _, _): at == site || stems(base, from: site)
            case .metadata(let at, _), .result(let at), .opaque(let at, _): at == site
            default: false
            }
        }
    }

    /// Registers 0 to 30 and the stack pointer, and the 8-byte frame cells as the address flow keeps them.
    private struct State: Equatable {
        var registers = [Int](repeating: 0, count: 32)
        var cells: [Int64: Int] = [:]
        /// The lowest frame address that a register has received; `Int64.min` is below every cell.
        var low = Int64.max
    }

    private static let below = Int64.min
    private static let visitLimit = 10_000

    private var program: SDProgram
    private let types: [SwiftMetadataType]
    private var accessors: [UInt64: UInt64] = [:]
    private var named: [String: UInt64] = [:]
    private var values = Values()
    private var helpers: [UInt64: Bool] = [:]
    /// The states in front of the calls of the functions that were read, nil for a function that is not read.
    private var read: [Int: [Int: State]] = [:]
    private var refused: [Int: String] = [:]

    init(program: SDProgram, types: [SwiftMetadataType]) {
        self.program = program
        self.types = types
        // An accessor or a name of two descriptors names none.
        var shared = Set<UInt64>(), sharedNames = Set<String>()
        for type in types {
            if let accessor = type.accessor, accessors.updateValue(type.address, forKey: accessor) != nil {
                shared.insert(accessor)
            }
            if named.updateValue(type.address, forKey: type.name) != nil { sharedNames.insert(type.name) }
        }
        for accessor in shared { accessors[accessor] = nil }
        for name in sharedNames { named[name] = nil }
    }

    /// The outcome for the call at `site` of the function at `function`, with the registers that hold the
    /// function and its context.
    mutating func source(function: UInt64, site: UInt64, through: [SwiftViewTreeTails.Link] = [],
                         registers: (function: Int, context: Int),
                         _ resolver: inout SMResolver) throws -> Outcome {
        guard let index = program.function(at: function) else { return .unknown("functionNotRead") }
        if read[index] == nil && refused[index] == nil { try flow(index, &resolver) }
        if let reason = refused[index] { return .unknown(reason) }
        let body = program.body(index)
        guard let position = body.index(of: site), let before = read[index]?[position] else {
            return .unknown("functionNotRead")
        }
        var state = before
        // §8.8: the words of the tail up to the initializer's call.
        for link in through {
            for at in 0..<link.call {
                try resolver.work.add(values: 1 + state.cells.count)
                step(link.body.instructions[at], at: link.body.address(at), &state)
            }
        }
        return outcome(state.registers[registers.function], state.registers[registers.context])
    }

    private func outcome(_ function: Int, _ context: Int) -> Outcome {
        if function == 1 || context == 1 { return .unknown("unlikeOnPaths") }
        guard case .load(let fieldSite, let address, let at, 8, _) = values.kinds[function],
              case .load(_, let second, let next, 8, _) = values.kinds[context],
              second == address, next == at &+ 8 else { return .unknown("notALoad") }
        // P = B + o: the offset that is added last.
        guard at == 0, case .indexed(_, let added) = values.kinds[address],
              case .load(let offsetSite, let metadata, let k, 4, true) = values.kinds[added] else {
            return .unknown("offsetNotFromMetadata")
        }
        let offset = (site: offsetSite, base: metadata, k: k)
        guard case .metadata(let call, let descriptor) = values.kinds[offset.base] else {
            return .unknown("metadataNotProven")
        }
        guard let type = types.first(where: { $0.address == descriptor }), type.kind == "struct",
              let vector = type.fieldOffsetVector, vector >= 0, vector < 1 << 32 else {
            return .unknown("notAFunctionField")
        }
        let (distance, overflow) = offset.k.subtractingReportingOverflow(8 * Int64(vector))
        guard !overflow, distance >= 0, distance % 4 == 0, distance / 4 < Int64(type.fields.count),
              let name = type.fields[Int(distance / 4)].name,
              let text = type.fields[Int(distance / 4)].type?.text,
              let optional = Self.functionType(text) else { return .unknown("notAFunctionField") }
        return .source(Source(type: type.name, descriptor: descriptor, field: name, optional: optional, evidence: [
            "metadata:0x" + String(call, radix: 16), "offset:0x" + String(offset.site, radix: 16),
            "field:0x" + String(fieldSite, radix: 16),
        ]))
    }

    /// nil unless the text is a function type or an optional one; true for the optional one.
    static func functionType(_ text: String) -> Bool? {
        var type = SwiftTypeText.parsed(text).type
        var optional = false
        if case .optional(let wrapped, _) = type {
            type = wrapped
            optional = true
        }
        while case .tuple(let elements) = type, elements.count == 1, elements[0].label == nil {
            type = elements[0].type
        }
        guard case .other(let written) = type else { return nil }
        // An arrow that stands in no brackets.
        var depth = 0
        var last: UInt8 = 0
        for byte in written.utf8 {
            if byte == UInt8(ascii: ">") && last == UInt8(ascii: "-") {
                if depth == 0 { return optional }
            } else if byte == UInt8(ascii: "(") || byte == UInt8(ascii: "[") || byte == UInt8(ascii: "<") {
                depth += 1
            } else if byte == UInt8(ascii: ")") || byte == UInt8(ascii: "]") || byte == UInt8(ascii: ">") {
                depth -= 1
            }
            last = byte
        }
        return nil
    }

    // MARK: The flow of one function

    private mutating func flow(_ index: Int, _ resolver: inout SMResolver) throws {
        let body = program.body(index)
        let count = body.instructions.count
        try resolver.work.add(count)
        var leaders = [Bool](repeating: false, count: count + 1)
        leaders[0] = true
        for (position, instruction) in body.instructions.enumerated() {
            if instruction.isData { leaders[position + 1] = true }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .branch, .branchIf:
                leaders[position + 1] = true
                if let at = effect.target.flatMap({ body.index(of: $0) }) { leaders[at] = true }
            // Where an indirect branch goes is not known, so no path is.
            case .branchRegister:
                refused[index] = "functionNotRead"
                return
            case .return, .trap: leaders[position + 1] = true
            default: break
            }
        }
        let entered = try program.enteredFromOutside(index, &resolver.work)
        for at in entered { leaders[at] = true }
        var starts: [Int: State] = [:]
        var entry = State()
        for register in 0..<31 { entry.registers[register] = values.number(.entry(register)) }
        entry.registers[31] = values.number(.frame(0))
        if count > 0 { starts[0] = entry }
        for at in entered where at > 0 { starts[at] = State() }
        var pending = Set(starts.keys)
        var before: [Int: State] = [:]
        var visits = 0
        while let first = pending.min() {
            pending.remove(first)
            visits += 1
            if visits > Self.visitLimit {
                refused[index] = "flowLimit"
                return
            }
            var state = starts[first]!
            var position = first
            var next: [Int] = []
            while position < count {
                let instruction = body.instructions[position]
                try resolver.work.add(values: 1 + state.cells.count)
                if instruction.isData { break }
                let target = instruction.effect?.target.flatMap { body.index(of: $0) }
                let kind = instruction.effect?.kind
                if kind == .call || kind == .callRegister || kind == .branch && (target == nil || target == 0) {
                    before[position] = state
                    try call(instruction.effect?.target, at: body.address(position), &state, &resolver)
                    if kind == .branch { break }
                } else if kind == .branch {
                    next = [target!]
                    break
                } else if kind == .branchIf {
                    if let target { next.append(target) }
                    if position + 1 < count { next.append(position + 1) }
                    break
                } else if kind == .return || kind == .trap {
                    break
                } else {
                    step(instruction, at: body.address(position), &state)
                }
                position += 1
                if position < count && leaders[position] {
                    next = [position]
                    break
                }
            }
            for to in next {
                if let held = starts[to] {
                    let joined = meet(held, state)
                    if joined != held {
                        starts[to] = joined
                        pending.insert(to)
                    }
                } else {
                    starts[to] = state
                    pending.insert(to)
                }
            }
        }
        read[index] = before
    }

    private func isFrame(_ value: Int) -> Bool {
        if case .frame = values.kinds[value] { true } else { false }
    }

    private func meet(_ a: State, _ b: State) -> State {
        var joined = a
        joined.low = min(a.low, b.low)
        for register in 0..<32 where a.registers[register] != b.registers[register] {
            joined.registers[register] = 1
            // A frame address that moves leaves no cell behind a call.
            if register != 29 && register != 31 && (isFrame(a.registers[register]) || isFrame(b.registers[register])) {
                joined.low = Self.below
            }
        }
        for offset in Set(a.cells.keys).union(b.cells.keys) where a.cells[offset] != b.cells[offset] {
            joined.cells[offset] = 1
            if isFrame(a.cells[offset] ?? 0) || isFrame(b.cells[offset] ?? 0) { joined.low = Self.below }
        }
        return joined
    }

    // MARK: One instruction

    private func forgetAboveLow(_ state: inout State) {
        if state.low == Self.below {
            state.cells = [:]
        } else if state.low != .max {
            let low = state.low
            state.cells = state.cells.filter { $0.key <= low &- 8 }
        }
    }

    /// Writes a register; a frame address in one that is not x29 or the stack pointer lowers `low`.
    private func set(_ register: Int, _ value: Int, _ state: inout State) {
        state.registers[register] = value
        if register < 31 && register != 29, case .frame(let offset) = values.kinds[value] {
            state.low = min(state.low, offset)
        }
    }

    /// `base` plus a constant.
    private mutating func adding(_ base: Int, _ amount: Int64) -> Int {
        if amount == 0 { return base }
        switch values.kinds[base] {
        case .unknown: return 0
        case .mixed: return 1
        case .frame(let offset): return values.number(.frame(offset &+ amount))
        case .constant(let value): return values.number(.constant(value &+ UInt64(bitPattern: amount)))
        case .offset(let inner, let held): return adding(inner, held &+ amount)
        default: return values.number(.offset(base, amount))
        }
    }

    /// The sum that the word at `site` makes. With one loaded word among the two it is that offset added there;
    /// with two or none it is the sum.
    private mutating func sum(_ a: Int, _ b: Int, at site: UInt64) -> Int {
        let loaded = [a, b].filter {
            if case .load(_, _, _, 4, true) = values.kinds[$0] { true } else { false }
        }
        if loaded.count == 1 { return values.number(.indexed(site: site, offset: loaded[0])) }
        if a == 1 || b == 1 { return 1 }
        if case .constant(let value) = values.kinds[b] { return adding(a, Int64(bitPattern: value)) }
        if case .constant(let value) = values.kinds[a] { return adding(b, Int64(bitPattern: value)) }
        return values.number(.sum(a, b))
    }

    /// The index register of an extended form: `UXTX` and `SXTX` keep it, `SXTW` keeps a word that `LDRSW` loaded.
    private func extended(_ value: Int, _ option: UInt32) -> Int? {
        if option == 3 || option == 7 || value == 1 { return value }
        if option == 6, case .load(_, _, _, 4, true) = values.kinds[value] { return value }
        return nil
    }

    private mutating func step(_ instruction: SDBody.Instruction, at site: UInt64, _ state: inout State) {
        // What this instruction made the last time round is another value than what it makes now.
        for register in 0..<32 where values.stems(state.registers[register], from: site) { state.registers[register] = 0 }
        for (offset, value) in state.cells where values.stems(value, from: site) { state.cells[offset] = nil }
        let word = instruction.word
        guard let effect = instruction.effect else {
            state.registers = [Int](repeating: 0, count: 32)
            state.cells = [:]
            return
        }
        // Signing, authenticating and stripping leave the pointer that the value stands for.
        if word >> 16 == 0xdac1 && word >> 10 & 63 <= 17 { return }
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        switch effect.kind {
        case .move:
            set(rd == 31 ? 30 : rd, rd == 31 ? state.registers[30] : rm == 31 ? 0 : state.registers[rm], &state)
        case .add:
            let total = adding(state.registers[rn], Int64(bitPattern: effect.value ?? 0))
            set(rd, total, &state)
        case .constant:
            let constant = effect.value.map { values.number(.constant($0)) } ?? 0
            if rd != 31 { set(rd, constant, &state) }
        case .addShifted, .addExtended:
            var result: Int?
            if effect.operation == .add && rm != 31 {
                if effect.kind == .addShifted {
                    if word >> 10 & 63 == 0 && rn != 31 { result = sum(state.registers[rn], state.registers[rm], at: site) }
                } else if word >> 10 & 7 == 0, let index = extended(state.registers[rm], word >> 13 & 7) {
                    result = sum(state.registers[rn], index, at: site)
                }
            }
            computed(effect, word, result, at: site, &state)
        case .load:
            load(effect, word, at: site, &state)
        case .store, .update:
            store(effect, word, at: site, &state)
        default:
            computed(effect, word, nil, at: site, &state)
        }
    }

    /// Any other word that writes: the result, or a value that only this instruction stands for.
    private mutating func computed(_ effect: ARM64Effect, _ word: UInt32, _ result: Int?, at site: UInt64,
                                   _ state: inout State) {
        // A word that computes with a frame address moves it.
        if word >> 31 != 0 && (word >> 25 & 7 == 5 || word >> 26 & 7 == 4) {
            var sources = SDAddressFlow.computes(word)
            while sources != 0 {
                if isFrame(state.registers[sources.trailingZeroBitCount]) { state.low = Self.below }
                sources &= sources - 1
            }
        }
        for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 {
            state.registers[register] = values.number(.opaque(site, register))
        }
        if let result { set(Int(word & 31), result, &state) }
        if result == nil && effect.writesSP { state.registers[31] = 0 }
    }

    private mutating func load(_ effect: ARM64Effect, _ word: UInt32, at site: UInt64, _ state: inout State) {
        let rn = effect.rn.map(Int.init)
        var address = rn.map { state.registers[$0] } ?? 0
        var offset = effect.offset.map(Int64.init)
        if offset == nil, let rn {
            // A register offset.
            let rm = Int(word >> 16 & 31)
            if word >> 12 & 1 == 0 && rm != 31, let index = extended(state.registers[rm], word >> 13 & 7) {
                address = sum(state.registers[rn], index, at: site)
                offset = 0
            }
        }
        // The address as a base and a constant.
        if case .offset(let base, let held) = values.kinds[address], let extra = offset {
            address = base
            offset = held &+ extra
        }
        let ldrsw = effect.registerCount == 1 && word >> 30 == 2 && word >> 27 & 7 == 7 && word >> 22 & 3 == 2
        var results: [(Int, Int)] = []
        for (position, register) in effect.registers.enumerated() where !effect.vector {
            let width = Int64(effect.width)
            var value = 0
            if let at = offset {
                let place = at &+ width * Int64(position)
                if case .frame(let base) = values.kinds[address] {
                    if width == 8, let cell = state.cells[base &+ place] { value = cell }
                    else { value = values.number(.opaque(site, register)) }
                } else if address != 0 {
                    value = values.number(.load(site: site, address: address, at: place, width: Int(width),
                                                ldrsw: ldrsw))
                } else {
                    value = values.number(.opaque(site, register))
                }
            } else {
                value = values.number(.opaque(site, register))
            }
            results.append((register, value))
        }
        writeBack(effect, &state)
        for (register, value) in results where register != 31 { set(register, value, &state) }
    }

    private mutating func writeBack(_ effect: ARM64Effect, _ state: inout State) {
        guard let rn = effect.rn.map(Int.init) else { return }
        if let step = effect.step {
            if step != 0 {
                let moved = adding(state.registers[rn], Int64(step))
                set(rn, moved, &state)
            }
        } else {
            if isFrame(state.registers[rn]) { state.low = Self.below }
            state.registers[rn] = 0
        }
    }

    private mutating func store(_ effect: ARM64Effect, _ word: UInt32, at site: UInt64, _ state: inout State) {
        guard let rn = effect.rn.map(Int.init) else { return }
        let base = state.registers[rn]
        let bytes = Int64(effect.size)
        if case .frame(let held) = values.kinds[base], let offset = effect.offset {
            let start = held &+ Int64(offset)
            state.cells = state.cells.filter { !($0.key > start &- 8 && $0.key < start &+ bytes) }
            if effect.kind == .store && !effect.vector && effect.width == 8 {
                for (position, register) in effect.registers.enumerated() {
                    let value = register == 31 ? 0 : state.registers[register]
                    if value != 0 { state.cells[start &+ 8 * Int64(position)] = value }
                }
            }
        } else {
            if effect.offset == nil && (isFrame(base) || isFrame(state.registers[Int(word >> 16 & 31)])) {
                state.low = Self.below
            }
            if rn == 29 || rn == 31 { state.cells = [:] } else { forgetAboveLow(&state) }
        }
        // An exclusive or atomic word writes its status or the old value.
        for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 && register != rn {
            state.registers[register] = values.number(.opaque(site, register))
        }
        writeBack(effect, &state)
    }

    // MARK: Calls

    /// The words of the function at `target` when the address flow goes through it: at most 16, straight, with
    /// at most one call, ending in `RET` or a `B` that leaves.
    private func short(_ target: UInt64) -> SDBody? {
        guard let index = program.function(at: target) else { return nil }
        let body = program.body(index)
        guard !body.instructions.isEmpty, body.instructions.count <= 16 else { return nil }
        var calls = 0
        for (position, instruction) in body.instructions.enumerated() {
            guard !instruction.isData, let kind = instruction.effect?.kind else { return nil }
            let last = position == body.instructions.count - 1
            switch kind {
            case .call, .callRegister: calls += 1
            case .return: if !last { return nil }
            case .branch:
                let inside = instruction.effect?.target.flatMap { body.index(of: $0) }
                if !last || inside.map({ $0 != 0 }) == true { return nil }
            case .branchIf, .branchRegister, .trap: return nil
            default: if last { return nil }
            }
        }
        return calls <= 1 ? body : nil
    }

    /// What a call leaves: nothing known in x0 to x18 and x30, the cells that the address flow keeps, and in x0
    /// the value of this call.
    private mutating func call(_ target: UInt64?, at site: UInt64, _ state: inout State,
                               _ resolver: inout SMResolver, depth: Int = 0) throws {
        for register in 0..<31 where values.stems(state.registers[register], from: site) { state.registers[register] = 0 }
        for (offset, value) in state.cells where values.stems(value, from: site) { state.cells[offset] = nil }
        var result: Kind = .result(site)
        if let target {
            if let descriptor = accessors[target] {
                result = .metadata(site: site, descriptor: descriptor)
            } else if try isHelper(target, &resolver), case .constant(let cache) = values.kinds[state.registers[0]],
                      let descriptor = try named(cache: cache, &resolver) {
                result = .metadata(site: site, descriptor: descriptor)
            }
        }
        // A call that the flow goes through leaves what its own words leave, each call inside at its own address.
        if let target, depth < 4, let body = short(target) {
            for (position, instruction) in body.instructions.enumerated() {
                try resolver.work.add(values: 1 + state.cells.count)
                let kind = instruction.effect?.kind
                if kind == .return { break }
                if kind == .call || kind == .callRegister || kind == .branch {
                    try call(instruction.effect?.target, at: body.address(position), &state, &resolver, depth: depth + 1)
                } else {
                    step(instruction, at: body.address(position), &state)
                }
            }
            // An accessor that the flow goes through still gives the metadata.
            if case .metadata = result { state.registers[0] = values.number(result) }
            return
        } else {
            forgetAboveLow(&state)
            if let target, let index = program.function(at: target) {
                let body = program.body(index)
                try resolver.work.add(body.instructions.count)
                var written: UInt32 = 0, saved: UInt32 = 0
                var stores = false, moves = false
                for instruction in body.instructions where !instruction.isData {
                    guard let effect = instruction.effect else { continue }
                    written |= effect.writes
                    if effect.writesSP { moves = true }
                    if effect.kind == .store || effect.kind == .update {
                        if effect.rn == 31 { stores = true }
                        if effect.kind == .store && !effect.vector && effect.width == 8
                            && (effect.rn == 29 || effect.rn == 31) {
                            for register in effect.registers { saved |= 1 << UInt32(register) }
                        }
                    }
                }
                for register in 19...28 where written & ~saved & (1 << UInt32(register)) != 0 {
                    state.registers[register] = 0
                }
                if stores && !moves { state.cells = [:] }
            }
        }
        for register in 0..<19 { state.registers[register] = 0 }
        state.registers[30] = 0
        state.registers[0] = values.number(result)
    }

    private mutating func isHelper(_ target: UInt64, _ resolver: inout SMResolver) throws -> Bool {
        if let known = helpers[target] { return known }
        var found = false
        if let index = program.function(at: target) {
            try resolver.work.add(32)
            found = scIsMangledNameHelper(program.body(index), arm64e: true) { stubs[$0] }
                || scIsMangledNameHelper(program.body(index), arm64e: false) { stubs[$0] }
        }
        helpers[target] = found
        return found
    }

    /// The type that the name of a metadata cache reads as: its first word leads to the name.
    private func named(cache: UInt64, _ resolver: inout SMResolver) throws -> UInt64? {
        guard let word = program.number(cache, 4) else { return nil }
        let name = cache &+ UInt64(bitPattern: Int64(Int32(bitPattern: UInt32(truncatingIfNeeded: word))))
        do {
            guard let text = try resolver.typeRef(name).text,
                  let written = SwiftTypeText.parsed(text).type.name else { return nil }
            return named[written]
        } catch is SMDeclined {
            return nil
        }
    }

    var stubs: [UInt64: String] = [:]
}
