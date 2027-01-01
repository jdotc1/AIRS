import Foundation

/// What the code stores into a box between its allocation and an initializer's call (§8.4.1 to §8.4.4). Only the
/// straight run of the call's block is followed; nothing is executed.
struct SwiftViewTreeCaptures {
    private static let initializer = "$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC"
    private static let retains: Set = ["swift_retain", "objc_retain", "swift_unknownObjectRetain",
                                       "swift_bridgeObjectRetain"]
    private static let releases: Set = ["swift_release", "objc_release", "swift_unknownObjectRelease",
                                        "swift_bridgeObjectRelease"]
    /// §8.4.3: size and alignment.
    private static let layouts: [String: (size: Int64, alignment: Int64)] = {
        var table: [String: (size: Int64, alignment: Int64)] = [:]
        for name in ["Swift.Int", "Swift.UInt", "Swift.Int64", "Swift.UInt64", "Swift.Double", "CoreGraphics.CGFloat",
                     "CoreFoundation.CGFloat", "Builtin.NativeObject"] { table[name] = (8, 8) }
        for name in ["Swift.Int32", "Swift.UInt32", "Swift.Float"] { table[name] = (4, 4) }
        for name in ["Swift.Int16", "Swift.UInt16"] { table[name] = (2, 2) }
        for name in ["Swift.Int8", "Swift.UInt8", "Swift.Bool"] { table[name] = (1, 1) }
        table["Swift.String"] = (16, 8)
        return table
    }()

    private enum Value: Equatable {
        case unknown
        case constant(UInt64)
        case address(UInt64)
        case frame(Int64)
        case box(Int, Int64)
        /// The argument of a register, or with `offset` what is loaded through it.
        case argument(Int, offset: Int64?, width: Int)
        case result(call: UInt64, symbol: SMBytes?, target: UInt64?)
        /// One of the two words of the result of the string literal initializer.
        case half(call: UInt64, second: Bool)
        /// The sixteen bytes of a SIMD register.
        case bytes([UInt8])
    }

    private struct Store {
        let offset: Int64
        let width: Int
        let value: Value
        let at: UInt64
    }

    private struct Box {
        let metadata, size: UInt64?
        let allocation: UInt64
        var stores: [Store] = []
        var escape: String?
    }

    private struct State {
        var registers = [Value](repeating: .unknown, count: 31)
        var vectors = [Value](repeating: .unknown, count: 32)
        var stack = Value.frame(0)
        var frame: [Int64: (width: Int, value: Value)] = [:]
        /// The frame address has been given or stored away.
        var given = false
    }

    /// What ends the reading of a function that is read through.
    private struct Lost: Error {}

    /// The state of one run.
    private struct Run {
        var state = State()
        var boxes: [Box] = []
        var allocators = Set<UInt64>()
        var strings: [UInt64: (start: UInt64, count: UInt64, ascii: UInt64?)] = [:]
    }

    private let program: SDProgram
    private let image: SMImage
    private let symbols: [UInt64: String]

    init(program: SDProgram, image: SMImage, symbols: [UInt64: String]) {
        self.program = program
        self.image = image
        self.symbols = symbols
    }

    /// The `value` of each capture of `types`, in the box of `metadata` that register `context` holds at the call
    /// at `site` in the function at `function`.
    func values(function: UInt64, site: UInt64, context: Int, metadata: UInt64, types: [String],
                _ work: inout SMWork) throws -> [SMJSON] {
        func all(_ reason: String) -> [SMJSON] { types.map { _ in Self.unknown(reason) } }
        guard let index = program.function(at: function) else { return all("noCall") }
        let body = program.body(index)
        guard let call = body.index(of: site), !body.instructions[call].isData,
              let kind = body.instructions[call].effect?.kind, kind == .call || kind == .callRegister else {
            return all("noCall")
        }
        try work.add(body.instructions.count)
        if let reason = unread(body) { return all(reason) }
        var start = 0
        for (position, instruction) in body.instructions.enumerated() {
            var leaders: [Int] = []
            if instruction.isData { leaders = [position + 1] }
            if let effect = instruction.effect {
                let target = effect.target.flatMap { body.index(of: $0) }
                switch effect.kind {
                case .branch: leaders = [position + 1] + (target.map { [$0] } ?? [])
                case .branchIf:
                    if let target, body.instructions[target].effect?.kind == .trap { break }
                    leaders = [position + 1] + (target.map { [$0] } ?? [])
                case .return, .trap: leaders = [position + 1]
                default: break
                }
            }
            for leader in leaders where leader <= call { start = max(start, leader) }
        }

        var run = Run()
        if start == 0 {
            for register in [0, 1, 2, 3, 4, 5, 6, 7, 8, 20] {
                run.state.registers[register] = .argument(register, offset: nil, width: 8)
            }
        }
        for position in start..<call {
            let instruction = body.instructions[position]
            var reason = "instructionNotModelled"
            var followed = false
            if !instruction.isData, let effect = instruction.effect {
                switch effect.kind {
                case .call, .callRegister:
                    do {
                        try self.call(effect.target, at: body.address(position), outer: body.address(position),
                                      level: 0, &run, &work)
                        followed = true
                    } catch is Lost {
                        reason = "calleeNotRead"
                    }
                case .branchIf:
                    followed = effect.target.flatMap { body.index(of: $0) }
                        .map { body.instructions[$0].effect?.kind == .trap } ?? false
                case .branch, .branchRegister, .return, .trap: break
                default: followed = step(instruction.word, at: body.address(position), &run)
                }
            } else if !instruction.isData {
                followed = step(instruction.word, at: body.address(position), &run)
            }
            if !followed {
                if !run.boxes.isEmpty { return all(reason) }
                run = Run()
            }
        }

        let number: Int
        switch run.state.registers[context] {
        case .box(let found, 0): number = found
        case .constant(0): return all("noContext")
        case .result, .half: return all("resultOfACall")
        case .argument: return all("referenceNotABox")
        default: return all("notABoxAllocatedInThisBlock")
        }
        let box = run.boxes[number]
        if let escape = box.escape { return all(escape) }
        if box.metadata != metadata { return all("anotherBox") }

        // §8.4.3: the offsets.
        var ranges: [(offset: Int64, size: Int64)?] = []
        var end: Int64 = 16
        for type in types {
            if ranges.count == ranges.compactMap({ $0 }).count, let layout = Self.layouts[type] {
                let offset = (end + layout.alignment - 1) / layout.alignment * layout.alignment
                ranges.append((offset, layout.size))
                end = offset + layout.size
            } else {
                ranges.append(nil)
            }
        }
        guard let size = box.size else { return all("sizeNotKnown") }
        if !ranges.contains(where: { $0 == nil }) && UInt64(end) != size { return all("sizeMismatch") }
        try work.add(types.count * (box.stores.count + 1))
        return zip(types, ranges).map { type, range in
            guard let range else { return Self.unknown("typeOfUnknownSizeAtOrBefore") }
            return value(type, range.offset, range.size, box.stores, run)
        }
    }

    /// Why the literal reader reads no function like this one.
    private func unread(_ body: SDBody) -> String? {
        var reached = [Bool](repeating: false, count: body.instructions.count)
        var pending = [0]
        while let position = pending.popLast() {
            if position >= reached.count || reached[position] { continue }
            reached[position] = true
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            guard let effect = instruction.effect else { pending.append(position + 1); continue }
            let target = effect.target.flatMap { body.index(of: $0) }
            switch effect.kind {
            case .branch: if let target { pending.append(target) }
            case .branchIf: pending.append(position + 1); if let target { pending.append(target) }
            case .branchRegister: return "indirectBranch"
            case .return, .trap: break
            default: pending.append(position + 1)
            }
        }
        for (position, instruction) in body.instructions.enumerated() where !reached[position] {
            let word = instruction.word
            if !instruction.isData && word != 0xd503_201f && word & 0xffe0_001f != 0xd420_0000 {
                return "unreachedCode"
            }
        }
        return nil
    }

    // MARK: Calls

    private static func escape(_ value: Value, _ reason: String, _ run: inout Run) {
        if case .box(let number, _) = value, run.boxes[number].escape == nil { run.boxes[number].escape = reason }
    }

    /// The call of `target`: read through when it looks outlined, else by what the contract keeps.
    private func call(_ target: UInt64?, at address: UInt64, outer: UInt64, level: Int, _ run: inout Run,
                      _ work: inout SMWork) throws {
        let symbol = target.flatMap { symbols[$0] }
        var lost = SDCallLosses.Loss()
        if symbol == nil, let target, let index = program.function(at: target) {
            try work.add(program.wordCount(index))
            let body = program.body(index)
            let outlined = body.instructions.allSatisfy { instruction in
                guard let effect = instruction.effect else { return true }
                if effect.kind == .branchIf { return false }
                return !(effect.kind == .branch && effect.target.flatMap { body.index(of: $0) } != nil)
            }
            if outlined {
                if level > 2 { throw Lost() }
                run.state.registers[30] = .unknown
                for (position, instruction) in body.instructions.enumerated() {
                    if instruction.isData { throw Lost() }
                    let here = body.address(position)
                    switch instruction.effect?.kind {
                    case .return: return
                    case .branch:
                        return try call(instruction.effect?.target, at: here, outer: outer, level: level + 1, &run, &work)
                    case .call, .callRegister:
                        try call(instruction.effect?.target, at: here, outer: outer, level: level + 1, &run, &work)
                    case .branchRegister, .trap, .branchIf: throw Lost()
                    default: if !step(instruction.word, at: here, &run) { throw Lost() }
                    }
                }
                throw Lost()
            }
            lost = try program.viewLosses(index, &work)
        }

        let name = symbol.map(SMBytes.bare)
        let before = run.state.registers
        let retain = name.map(Self.retains.contains) ?? false
        if !retain && !(name.map(Self.releases.contains) ?? false) {
            var framed = lost.frame  // §8.5: it is given the address in sp
            let received = (19...29).filter { lost.received >> UInt32($0) & 1 != 0 }
            for register in [0, 1, 2, 3, 4, 5, 6, 7, 8, 20] + received {
                Self.escape(before[register], "givenToACall", &run)
                if case .frame = before[register] { framed = true }
            }
            if framed { run.state.given = true }
        }
        if run.state.given {  // whoever is called may have found a box there
            for slot in run.state.frame.values { Self.escape(slot.value, "givenToACall", &run) }
            run.state.frame = [:]
        }
        for register in 0...18 { run.state.registers[register] = .unknown }
        for register in 19...28 where lost.registers >> UInt32(register) & 1 != 0 {
            run.state.registers[register] = .unknown
        }
        run.state.registers[30] = .unknown
        // A caller passes null in x21 to a callee that can throw.
        if run.state.registers[21] == .constant(0) { run.state.registers[21] = .unknown }
        run.state.vectors = [Value](repeating: .unknown, count: 32)
        if retain {
            run.state.registers[0] = before[0]
        } else if name == "swift_allocObject" {
            if !run.allocators.insert(outer).inserted { throw Lost() }
            var metadata: UInt64?, size: UInt64?
            switch before[0] {
            case .address(let found), .constant(let found): metadata = found
            default: break
            }
            if case .constant(let found) = before[1] { size = found }
            run.state.registers[0] = .box(run.boxes.count, 0)
            run.boxes.append(Box(metadata: metadata, size: size, allocation: outer))
        } else if symbol == Self.initializer, let start = Self.number(before[0]), let count = Self.number(before[1]) {
            run.strings[address] = (start, count, Self.number(before[2]))
            run.state.registers[0] = .half(call: address, second: false)
            run.state.registers[1] = .half(call: address, second: true)
        } else if name.map({ !Self.releases.contains($0) }) ?? true {
            run.state.registers[0] = .result(call: address, symbol: name.map { SMBytes($0) }, target: target)
        }
    }

    private static func number(_ value: Value) -> UInt64? {
        switch value {
        case .constant(let found), .address(let found): return found
        default: return nil
        }
    }

    // MARK: One word

    /// Follows one word that is no branch; false when the contract does not list it.
    private func step(_ word: UInt32, at address: UInt64, _ run: inout Run) -> Bool {
        if word & 0xffff_f01f == 0xd503_201f { return true }  // hints
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        let wide = word >> 31 == 1
        let registers = run.state.registers
        func read(_ register: Int) -> Value { register == 31 ? .constant(0) : registers[register] }
        /// A 32-bit write keeps the low half of a constant or address and no pointer.
        func narrow(_ value: Value) -> Value {
            switch value {
            case .constant(let held): return .constant(held & 0xffff_ffff)
            case .address(let held): return .address(held & 0xffff_ffff)
            case .argument: return value
            default: return .unknown
            }
        }
        func write(_ value: Value) { if rd != 31 { run.state.registers[rd] = wide ? value : narrow(value) } }
        /// Arithmetic on the registers: the result is not known, and a pointer that goes in is gone.
        func arithmetic(_ sources: [Int]) -> Bool {
            for source in sources {
                let value = read(source)
                Self.escape(value, "computedWith", &run)
                if case .frame = value { run.state.given = true }
            }
            if rd != 31 { run.state.registers[rd] = .unknown }
            return true
        }

        if word & 0x1f80_0000 == 0x1280_0000 {  // MOVN, MOVZ, MOVK
            let operation = word >> 29 & 3, shift = UInt64(word >> 21 & 3) * 16
            let immediate = UInt64(word >> 5 & 0xffff) << shift
            switch operation {
            case 0: write(.constant(~immediate))
            case 2: write(.constant(immediate))
            case 3:
                if case .constant(let held) = read(rd) {
                    write(.constant(held & ~(0xffff << shift) | immediate))
                } else {
                    write(.unknown)
                }
            default: return false
            }
            return true
        }
        if word & 0x1f00_0000 == 0x1000_0000 {  // ADR, ADRP
            let immediate = UInt64((word >> 5 & 0x7ffff) << 2 | (word >> 29 & 3))
            let signed = immediate >= 1 << 20 ? immediate &- 1 << 21 : immediate
            let value = wide ? (address & ~0xfff) &+ signed &<< 12 : address &+ signed
            if rd != 31 { run.state.registers[rd] = .address(value) }
            return true
        }
        if word & 0x1f80_0000 == 0x1100_0000 {  // ADD, SUB with an immediate
            let immediate = UInt64(word >> 10 & 0xfff) << (word >> 22 & 1 == 1 ? 12 : 0)
            let negate = word >> 30 & 1 == 1, flags = word >> 29 & 1 == 1
            let source = rn == 31 ? run.state.stack : registers[rn]
            let delta = negate ? 0 &- immediate : immediate
            var result = Value.unknown
            if immediate == 0 && !negate {
                result = source
            } else {
                switch source {
                case .constant(let held): result = .constant(held &+ delta)
                case .address(let held): result = .address(held &+ delta)
                case .frame(let held): result = .frame(held &+ Int64(bitPattern: delta))
                case .box(let number, let held): result = .box(number, held &+ Int64(bitPattern: delta))
                default: break
                }
            }
            if !wide { result = narrow(result) }
            if flags { Self.escape(source, "computedWith", &run) }
            if flags, case .frame = source { run.state.given = true }
            if flags {
                if rd != 31 { run.state.registers[rd] = .unknown }
            } else if rd != 31 {
                run.state.registers[rd] = result
            } else {
                run.state.stack = result
            }
            return true
        }
        if word & 0x1f80_0000 == 0x1200_0000 {  // AND, ORR, EOR, ANDS with an immediate
            guard let immediate = SwiftViewTreeLiterals.bitMask(word) else { return false }
            let operation = word >> 29 & 3
            if operation == 1, let held = Self.number(read(rn)) {
                if rd != 31 { run.state.registers[rd] = .constant(wide ? held | immediate : (held | immediate) & 0xffff_ffff) }
                return true
            }
            let value = read(rn)
            Self.escape(value, "computedWith", &run)
            if rd == 31 && operation != 3 { run.state.stack = .unknown; return true }
            if rd != 31 { run.state.registers[rd] = .unknown }
            return true
        }
        if word & 0x1f00_0000 == 0x0a00_0000 {  // logical with a shifted register
            let operation = word >> 29 & 3, negated = word >> 21 & 1 == 1
            let shift = word >> 22 & 3, amount = UInt64(word >> 10 & 63)
            if operation == 1 && !negated {
                if rn == 31 && shift == 0 && amount == 0 { write(read(rm)); return true }
                if rm == 31 && shift == 0 && amount == 0 { write(read(rn)); return true }
                if shift == 0, let first = Self.number(read(rn)), let second = Self.number(read(rm)) {
                    write(.constant(first | second << amount))
                    return true
                }
            }
            return arithmetic([rn, rm])
        }
        if word & 0x1f00_0000 == 0x0b00_0000 { return arithmetic([rn, rm]) }  // ADD, SUB with a register
        if word & 0x1f80_0000 == 0x1300_0000 {  // bit fields
            return word >> 29 & 3 == 3 ? false : arithmetic(word >> 29 & 3 == 1 ? [rn, rd] : [rn])
        }
        if word & 0x3fe0_0800 == 0x1a80_0000 { return arithmetic([rn, rm]) }  // selects
        if word & 0xffff_c000 == 0xdac1_0000 {  // PAC, AUT, XPAC of one register
            guard word >> 10 & 63 <= 17 else { return false }
            if rd != 31, case .address = registers[rd] { return true }
            if rd != 31 { Self.escape(registers[rd], "computedWith", &run); run.state.registers[rd] = .unknown }
            return true
        }
        if word & 0x7f3e_fc00 == 0x1e26_0000 {  // FMOV to a general register
            var value = Value.unknown
            if case .bytes(let held) = run.state.vectors[rn], word >> 19 & 1 == 0 {
                var number: UInt64 = 0
                for index in 0..<(wide ? 8 : 4) { number |= UInt64(held[index]) << UInt64(index * 8) }
                value = .constant(number)
            }
            if rd != 31 { run.state.registers[rd] = value }
            return true
        }
        if word & 0x9ff8_0400 == 0x0f00_0400 {  // a vector's modified immediate: only MOVI's zero is followed
            let zero = word >> 29 & 1 == 0 && word >> 12 & 15 == 14 && word & 0x0007_03e0 == 0 && word >> 11 & 1 == 0
            run.state.vectors[rd] = zero ? .bytes([UInt8](repeating: 0, count: 16)) : .unknown
            return true
        }
        if word & 0x3a00_0000 == 0x3800_0000 { return single(word, at: address, &run) }
        if word & 0x3a00_0000 == 0x2800_0000 { return pair(word, at: address, &run) }
        return false
    }

    private static func signed(_ value: UInt32, _ bits: UInt32) -> Int64 {
        let number = Int64(value & ((1 << bits) - 1))
        return number >= 1 << (bits - 1) ? number - (1 << bits) : number
    }

    /// A load or store of one register.
    private func single(_ word: UInt32, at site: UInt64, _ run: inout Run) -> Bool {
        let rt = Int(word & 31), rn = Int(word >> 5 & 31)
        let size = word >> 30, operation = word >> 22 & 3, vector = word >> 26 & 1 == 1
        var width = 1 << Int(size)
        let load: Bool, extends: Bool
        if vector {
            if operation >= 2 { guard size == 0 else { return false }; width = 16 }
            load = operation & 1 == 1
            extends = false
        } else {
            guard !(size == 3 && operation >= 2), !(size == 2 && operation == 3) else { return false }
            load = operation != 0
            extends = operation >= 2
        }
        guard let (base, writeback, indexed) = currentAddress(word, rn, width, run) else { return false }
        if indexed {
            let index = Int(word >> 16 & 31)
            let values = [rn == 31 ? run.state.stack : run.state.registers[rn],
                          index == 31 ? .constant(0) : run.state.registers[index]]
            if values.contains(where: { if case .frame = $0 { return true }; return false }) {
                // It can be any pointer in it.
                for slot in run.state.frame.values {
                    Self.escape(slot.value, "computedWith", &run)
                    if case .frame = slot.value { run.state.given = true }
                }
                for register in [rn, index] where register != 31 {
                    if case .frame = run.state.registers[register] { run.state.given = true }
                }
                if !load { run.state.frame = [:] }
            }
            for value in values { Self.escape(value, "computedWith", &run) }
            if load {
                if vector { run.state.vectors[rt] = .unknown } else if rt != 31 { run.state.registers[rt] = .unknown }
            } else if !vector && rt != 31 {
                Self.escape(run.state.registers[rt], "storedElsewhere", &run)
            }
            return true
        }
        transfer(rt, base, width, load: load, vector: vector, extends: extends, site: site, &run)
        if let writeback { rewrite(rn, writeback, &run) }
        return true
    }

    /// The address of a load or store of one register: the base it goes through, what the base register holds
    /// after it, and whether the offset is a register.
    private func currentAddress(_ word: UInt32, _ rn: Int, _ width: Int, _ run: Run) -> (Value, Value?, Bool)? {
        let base = rn == 31 ? run.state.stack : run.state.registers[rn]
        if word >> 24 & 1 == 1 {
            return (Self.moved(base, Int64(word >> 10 & 0xfff) * Int64(width)), nil, false)
        }
        let mode = word >> 10 & 3
        if word >> 21 & 1 == 1 { return mode == 2 ? (base, nil, true) : nil }
        let offset = Self.signed(word >> 12, 9)
        switch mode {
        case 0: return (Self.moved(base, offset), nil, false)
        case 1: return (base, Self.moved(base, offset), false)
        case 3: return (Self.moved(base, offset), Self.moved(base, offset), false)
        default: return nil
        }
    }

    /// A pointer with a number added; an argument with one is only good for a load through it.
    private static func moved(_ value: Value, _ offset: Int64) -> Value {
        if offset == 0 { return value }
        switch value {
        case .address(let held): return .address(held &+ UInt64(bitPattern: offset))
        case .constant(let held): return .constant(held &+ UInt64(bitPattern: offset))
        case .frame(let held): return .frame(held &+ offset)
        case .box(let number, let held): return .box(number, held &+ offset)
        case .argument(let register, nil, _): return .argument(register, offset: offset, width: 0)
        case .argument(let register, let from?, 0): return .argument(register, offset: from &+ offset, width: 0)
        default: return .unknown
        }
    }

    /// A base register written back; an argument with a number added is not known.
    private func rewrite(_ register: Int, _ value: Value, _ run: inout Run) {
        var written = value
        if case .argument(_, _?, 0) = value { written = .unknown }
        if register == 31 { run.state.stack = written } else { run.state.registers[register] = written }
    }

    private func pair(_ word: UInt32, at site: UInt64, _ run: inout Run) -> Bool {
        let rt = Int(word & 31), rn = Int(word >> 5 & 31), second = Int(word >> 10 & 31)
        let operation = word >> 30, vector = word >> 26 & 1 == 1, mode = word >> 23 & 3
        let load = word >> 22 & 1 == 1
        guard mode != 0, operation != 3, vector || operation != 1 else { return false }
        let width = vector ? 4 << Int(operation) : (operation == 0 ? 4 : 8)
        let base = rn == 31 ? run.state.stack : run.state.registers[rn]
        let moved = Self.moved(base, Self.signed(word >> 15, 7) * Int64(width))
        let start = mode == 1 ? base : moved
        transfer(rt, start, width, load: load, vector: vector, extends: false, site: site, &run)
        // A load through an argument is read before the first register can replace the base.
        transfer(second, Self.moved(start, Int64(width)), width, load: load, vector: vector, extends: false,
                 site: site, &run)
        if mode != 2 { rewrite(rn, moved, &run) }
        return true
    }

    private static func moveOut(_ value: Value, _ run: inout Run) {
        escape(value, "storedElsewhere", &run)
        if case .frame = value { run.state.given = true }
    }

    /// One register loaded or stored at `base`.
    private func transfer(_ register: Int, _ base: Value, _ width: Int, load: Bool, vector: Bool, extends: Bool,
                          site: UInt64, _ run: inout Run) {
        if load {
            var value = Value.unknown
            switch base {
            case .frame(let offset):
                if !vector, let slot = run.state.frame[offset], slot.width == width {
                    value = slot.value
                } else {
                    // A pointer that a vector register or a part of it takes along is not followed.
                    for (at, slot) in run.state.frame
                    where at < offset &+ Int64(width) && offset < at &+ Int64(slot.width) {
                        Self.escape(slot.value, "computedWith", &run)
                        if case .frame = slot.value { run.state.given = true }
                    }
                }
            case .argument(let source, nil, _): value = .argument(source, offset: 0, width: width)
            case .argument(let source, let offset?, 0): value = .argument(source, offset: offset, width: width)
            case .address(let address):
                if vector, width == 16, let held = bytes(address, 16) { value = .bytes(held) }
            default: break
            }
            if extends { value = .unknown }
            if vector {
                run.state.vectors[register] = value
            } else if register != 31 {
                run.state.registers[register] = value
            }
            return
        }
        let held = vector ? run.state.vectors[register]
            : (register == 31 ? .constant(0) : run.state.registers[register])
        // A SIMD store of known bytes is one constant store for each 8 bytes.
        var parts: [(offset: Int, width: Int, value: Value)] = []
        if case .bytes(let all) = held {
            for start in stride(from: 0, to: width, by: 8) {
                let size = min(8, width - start)
                var number: UInt64 = 0
                for index in 0..<size { number |= UInt64(all[start + index]) << UInt64(index * 8) }
                parts.append((start, size, .constant(number)))
            }
        } else {
            var value = held
            switch held {
            case .constant(let number):
                value = width <= 8 ? .constant(width == 8 ? number : number & (1 << UInt64(width * 8) - 1)) : .unknown
            case .argument(_, let offset, let loaded): if offset != nil && loaded == 0 { value = .unknown }
            case .unknown, .bytes: break
            case .address, .frame, .box, .half, .result: if width != 8 { value = .unknown }
            }
            parts = [(0, width, value)]
        }
        switch base {
        case .frame(let offset):
            for part in parts {
                let at = offset &+ Int64(part.offset)
                run.state.frame = run.state.frame.filter {
                    $0.key &+ Int64($0.value.width) <= at || $0.key >= at &+ Int64(part.width)
                }
                run.state.frame[at] = (part.width, part.value)
            }
        case .box(let number, let offset):
            Self.escape(held, "storedInAnObject", &run)
            if case .frame = held { run.state.given = true }
            for part in parts {
                run.boxes[number].stores.append(Store(offset: offset &+ Int64(part.offset), width: part.width,
                                                      value: part.value, at: site))
            }
        default:
            Self.moveOut(held, &run)
        }
    }

    // MARK: §8.4.4

    static func unknown(_ reason: String) -> SMJSON {
        .object(["kind": .string("unknown"), "reason": .string(reason)])
    }

    private static func hex(_ value: UInt64) -> String { "0x" + String(value, radix: 16) }

    private func value(_ type: String, _ offset: Int64, _ size: Int64, _ stores: [Store], _ run: Run) -> SMJSON {
        let over = stores.enumerated()
            .filter { $0.element.offset < offset + size && $0.element.offset &+ Int64($0.element.width) > offset }
            .sorted { ($0.element.offset, $0.offset) < ($1.element.offset, $1.offset) }
            .map(\.element)
        var cover = [Int](repeating: 0, count: Int(size))
        for store in over {
            for at in max(store.offset, offset)..<min(store.offset + Int64(store.width), offset + size) {
                cover[Int(at - offset)] += 1
            }
        }
        if cover.contains(where: { $0 > 1 }) { return Self.unknown("writtenTwice") }
        if cover.contains(0) { return Self.unknown(over.isEmpty ? "notWritten" : "partlyWritten") }
        let evidence = SMJSON.array(over.map { .string(Self.hex($0.at)) })
        func stated(_ kind: String, _ keys: [String: SMJSON]) -> SMJSON {
            var object = keys
            object["kind"] = .string(kind)
            object["evidence"] = evidence
            return .object(object)
        }

        let constants = over.allSatisfy { if case .constant = $0.value { return true }; return false }
        if constants && type != "Swift.String" {
            var bytes = [UInt8](repeating: 0, count: Int(size))
            for store in over {
                guard case .constant(let number) = store.value else { continue }
                for index in 0..<store.width {
                    let at = store.offset + Int64(index) - offset
                    if at >= 0 && at < size { bytes[Int(at)] = UInt8(truncatingIfNeeded: number >> UInt64(index * 8)) }
                }
            }
            let digits = Array("0123456789abcdef")
            var text = ""
            for byte in bytes { text.append(digits[Int(byte >> 4)]); text.append(digits[Int(byte & 15)]) }
            return stated("constant", ["bytes": .string(text), "width": .integer(UInt64(size))])
        }
        if over.contains(where: { $0.value == .unknown }) { return Self.unknown("valueNotKnown") }
        if over.contains(where: { $0.offset < offset || $0.offset + Int64($0.width) > offset + size }) {
            return Self.unknown("storeSpansFields")
        }
        var arguments: [SMJSON] = []
        var widths = true
        for store in over {
            guard case .argument(let register, let from, let loaded) = store.value else { break }
            if from != nil ? loaded != store.width : store.width > 8 { widths = false }
            var part: [String: SMJSON] = ["register": .integer(UInt64(register)),
                                          "at": .integer(UInt64(store.offset - offset)),
                                          "width": .integer(UInt64(store.width))]
            if let from { part["offset"] = from < 0 ? .negative(UInt64(-from)) : .integer(UInt64(from)) }
            arguments.append(.object(part))
        }
        let argument = arguments.count == over.count

        if type == "Swift.String" {
            guard over.count == 2, over.allSatisfy({ $0.width == 8 }), over[1].offset == offset + 8 else {
                return Self.unknown("valueNotKnown")
            }
            if let first = Self.number(over[0].value), let second = Self.number(over[1].value) {
                let (text, reason) = string(first, second)
                if let text { return stated("string", ["text": .string(text)]) }
                return Self.unknown(reason)
            }
            if case .half(let one, false) = over[0].value, case .half(let two, true) = over[1].value, one == two,
               let given = run.strings[one] {
                let (text, reason) = literal(given.start, given.count, ascii: given.ascii)
                if let text { return stated("string", ["text": .string(text)]) }
                return Self.unknown(reason)
            }
        }
        if argument {
            return widths ? stated("argument", ["parts": .array(arguments)]) : Self.unknown("valueNotKnown")
        }
        if type != "Swift.String", over.count == 1, over[0].width == 8 {
            switch over[0].value {
            case .address(let address):
                return stated("address", ["address": .string(Self.hex(address)),
                                          "function": .bool(program.function(at: address)
                                              .map { program.starts[$0] == address } ?? false)])
            case .box(let number, 0):
                return stated("box", ["allocation": .string(Self.hex(run.boxes[number].allocation))])
            case .result(let call, let symbol, let target):
                if let symbol {
                    return stated("result", ["call": .string(Self.hex(call)), "symbol": .string(symbol.string)])
                }
                if let target {
                    return stated("result", ["call": .string(Self.hex(call)), "target": .string(Self.hex(target))])
                }
            default: break
            }
        }
        return Self.unknown("valueNotKnown")
    }

    // MARK: The strings

    /// `count` bytes at `address` in `__TEXT`, which nothing writes.
    private func bytes(_ address: UInt64, _ count: Int) -> [UInt8]? {
        guard image.sections.contains(where: {
                  $0.segmentName == Array("__TEXT".utf8) && address >= $0.address && address - $0.address < $0.size
                      && UInt64(count) <= $0.size - (address - $0.address)
              }),
              let at = try? image.offset(address, count) else { return nil }
        return Array(image.bytes[at..<(at + count)])
    }

    /// The last two checks of every form.
    private func text(_ bytes: [UInt8], ascii: Bool?) -> (String?, String) {
        if let ascii, bytes.allSatisfy({ $0 < 0x80 }) != ascii { return (nil, "asciiFlag") }
        guard let value = String(bytes: bytes, encoding: .utf8) else { return (nil, "notUtf8") }
        return (value, "")
    }

    /// `count` bytes at `address` that a zero byte, and no earlier one, ends.
    private func literal(_ address: UInt64, _ count: UInt64, ascii: UInt64?) -> (String?, String) {
        if count >= 1 << 20 || ascii.map({ $0 > 1 }) ?? false { return (nil, "notInAConstantSection") }
        guard let held = bytes(address, Int(count) + 1) else { return (nil, "notInAConstantSection") }
        guard held.last == 0, !held.dropLast().contains(0) else { return (nil, "notTerminatedAtCount") }
        return text(Array(held.dropLast()), ascii: ascii.map { $0 == 1 })
    }

    /// The `String` that two constant words are; the second one decides the form.
    private func string(_ first: UInt64, _ second: UInt64) -> (String?, String) {
        let top = second >> 56
        if top >> 4 == 0xe || top >> 4 == 0xa {
            let count = Int(top & 15)
            let all = (0..<15).map { UInt8(truncatingIfNeeded: ($0 < 8 ? first : second) >> UInt64(($0 % 8) * 8)) }
            guard all[count...].allSatisfy({ $0 == 0 }) else { return (nil, "unusedBytesNotZero") }
            return text(Array(all[0..<count]), ascii: top >> 4 == 0xe)
        }
        guard top == 0x80 else { return (nil, "notAString") }
        let flags = first >> 48, count = first & 0xffff_ffff_ffff
        if flags & 0x2fff != 0 || flags & 0x1000 == 0 || flags & 0x8000 != 0 && flags & 0x4000 == 0 {
            return (nil, "flags")
        }
        if count <= 15 { return (nil, "count") }
        return literal((second & 0x00ff_ffff_ffff_ffff) &+ 32, count, ascii: flags >> 15)
    }
}
