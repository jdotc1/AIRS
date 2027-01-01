/// §8.1: `brIsTailCall`. A function with a `BR` that no rule takes stays unknown; beside each of its rows is what
/// that row would say if every such `BR` left the function, when each stands after the frame was given back.

/// What the ways to a word of a function know of its frame. Offsets are from SP at the start.
private struct SCGivenFrame: Equatable {
    var sp: Int64?
    /// x29 as an address of the frame.
    var fp: Int64?
    /// x29 and x30: 0 as at the start, 1 loaded back from where it was stored, else nothing known.
    var x29: Int?
    var x30: Int?
    var saved29 = Set<Int64>()
    var saved30 = Set<Int64>()
    /// The other registers that hold an address of the frame, by number, and where it lies if that is known.
    var copies: [UInt8: Int64?] = [:]

    func meeting(_ other: SCGivenFrame) -> SCGivenFrame {
        var met: [UInt8: Int64?] = [:]
        for register in Set(copies.keys).union(other.copies.keys) {
            let both = copies[register].flatMap { $0 } == other.copies[register].flatMap { $0 }
            met.updateValue(both ? copies[register].flatMap { $0 } : nil, forKey: register)
        }
        return SCGivenFrame(sp: sp == other.sp ? sp : nil, fp: fp == other.fp ? fp : nil,
                            x29: x29 == other.x29 ? x29 : nil, x30: x30 == other.x30 ? x30 : nil,
                            saved29: saved29.intersection(other.saved29),
                            saved30: saved30.intersection(other.saved30), copies: met)
    }

    private func base(_ register: UInt8) -> Int64? {
        register == 31 ? sp : register == 29 ? fp : nil
    }

    /// Whether the register holds an address of the frame, and where that lies if it is known.
    private func place(_ register: UInt8) -> Int64?? {
        register == 31 || register == 29 ? .some(base(register)) : copies[register]
    }

    /// Whether the word changes its base register as an address, by zero too. An atomic word that loads into it does not.
    private static func writesBack(_ word: UInt32, _ effect: ARM64Effect) -> Bool {
        let family = word >> 27 & 7
        return effect.step != 0 || family == 5 && word >> 23 & 1 != 0
            || family == 7 && word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
    }

    /// The copies behind the word. Any other write of a register than an exact one drops it, and so does a call.
    private func copied(_ word: UInt32, _ effect: ARM64Effect) -> [UInt8: Int64?] {
        let called: UInt32 = effect.kind == .call || effect.kind == .callRegister ? 0x4007_ffff : 0
        var left = copies.filter { (effect.writes | called) >> UInt32($0.key) & 1 == 0 }
        switch effect.kind {
        case .add, .move:
            guard let rd = effect.rd, rd != 29, rd != 31, let source = effect.kind == .add ? effect.rn : effect.rm,
                  effect.kind == .add || source != 31, let from = place(source) else { break }
            let value = effect.kind == .add ? effect.value.map { Int64(bitPattern: $0) } : 0
            left.updateValue(from.flatMap { known in value.map { known &+ $0 } }, forKey: rd)
        case .load, .store, .update:
            guard let rn = effect.rn, rn != 29, rn != 31, let from = copies[rn], Self.writesBack(word, effect),
                  let step = effect.step,
                  !(effect.kind == .load && !effect.vector && effect.registers.contains(Int(rn))) else { break }
            left.updateValue(from.map { $0 + Int64(step) }, forKey: rn)
        default: break
        }
        return left
    }

    mutating func step(_ instruction: SDBody.Instruction) {
        if instruction.isData { return }
        guard let effect = instruction.effect else {
            (sp, fp, x29, x30) = (nil, nil, nil, nil)
            copies = [:]
            return
        }
        let left = copied(instruction.word, effect)
        defer { copies = left }
        let word = instruction.word
        let writes29 = effect.writes >> 29 & 1 != 0, writes30 = effect.writes >> 30 & 1 != 0
        if let rn = effect.rn, effect.kind == .load || effect.kind == .store || effect.kind == .update {
            let from = base(rn)
            let at = from.flatMap { known in effect.offset.map { known + Int64($0) } }
            let writeback = Self.writesBack(word, effect)
            var loaded29 = false, loaded30 = false
            if effect.kind != .load {
                // Any other address is taken to lie outside the frame (§10).
                if let near = place(rn) {
                    if let low = near.flatMap({ known in effect.offset.map { known + Int64($0) } }) {
                        let high = low + Int64(effect.size)
                        saved29 = saved29.filter { !($0 < high && $0 + 8 > low) }
                        saved30 = saved30.filter { !($0 < high && $0 + 8 > low) }
                    } else {
                        (saved29, saved30) = ([], [])
                    }
                }
                if let at {
                    if !effect.vector && effect.width == 8 {
                        for (position, register) in effect.registers.enumerated() {
                            if register == 29 && x29 == 0 { saved29.insert(at + Int64(8 * position)) }
                            if register == 30 && x30 == 0 { saved30.insert(at + Int64(8 * position)) }
                        }
                    }
                }
            } else if let at, !effect.vector, effect.width == 8 {
                for (position, register) in effect.registers.enumerated() {
                    if register == 29 && saved29.contains(at + Int64(8 * position)) { loaded29 = true }
                    if register == 30 && saved30.contains(at + Int64(8 * position)) { loaded30 = true }
                }
            }
            let moved = writeback ? from.flatMap { known in effect.step.map { known + Int64($0) } } : nil
            if writes29 { x29 = loaded29 ? 1 : nil; fp = nil }
            if writes30 { x30 = loaded30 ? 1 : nil }
            if writeback && rn == 31 { sp = moved }
            if writeback && rn == 29 { fp = moved; x29 = nil }
        } else if effect.kind == .add && (effect.writesSP || writes29) {
            let moved = effect.rn.flatMap { base($0) }.flatMap { known in
                effect.value.map { known &+ Int64(bitPattern: $0) }
            }
            if effect.writesSP { sp = moved }
            if writes29 { fp = moved; x29 = nil }
        } else {
            let calls = effect.kind == .call || effect.kind == .callRegister
            if effect.writesSP { sp = nil }
            // The mark of an async frame is set in x29 and taken out again, and MOV X29, X29 marks a call.
            let marks = word == 0xb244_03bd || word == 0xaa1d_03fd || word & 0xff80_03ff == 0x9200_03bd
            if writes29 && !marks { x29 = nil; fp = nil }
            // PACIASP, PACIBSP, AUTIASP, AUTIBSP and XPACLRI sign, check or strip x30 where it stands.
            if calls || writes30 && ![0xd503_233f, 0xd503_237f, 0xd503_23bf, 0xd503_23ff, 0xd503_20ff].contains(word) {
                x30 = nil
            }
        }
    }
}

extension SCBuilding {
    /// Whether every `BR` at an address of `exits` stands after the function gave its frame back: on every way to it,
    /// x29 and x30 were stored and are loaded again from where they were stored, and SP holds what it held at the
    /// start. A word that no way reaches, but padding and traps, refuses all of them, and so does a `BR` whose address
    /// the function computed.
    mutating func givesFrameBack(_ body: SDBody, _ exits: [UInt64], cases: (UInt64) -> [UInt64]) throws -> Bool {
        let count = body.instructions.count
        if count == 0 { return false }
        try resolver.work.add(count)
        var states = [SCGivenFrame?](repeating: nil, count: count)
        states[0] = SCGivenFrame(sp: 0, x29: 0, x30: 0)
        var pending = [0]
        var before = [Set<Int>](repeating: [], count: count)
        while let position = pending.popLast() {
            var out = states[position]!
            try resolver.work.add(1 + out.saved29.count + out.saved30.count + out.copies.count)
            let instruction = body.instructions[position]
            out.step(instruction)
            let kind = instruction.effect?.kind
            var after: [Int] = []
            if !instruction.isData && kind != .branch && kind != .branchRegister && kind != .return && kind != .trap
                && position + 1 < count { after.append(position + 1) }
            if kind == .branch || kind == .branchIf,
               let to = instruction.effect?.target.flatMap({ body.index(of: $0) }) { after.append(to) }
            if kind == .branchRegister {
                after += cases(body.address(position)).compactMap { body.index(of: $0) }
            }
            for to in after {
                before[to].insert(position)
                if let held = states[to] {
                    let met = held.meeting(out)
                    if met == held { continue }
                    states[to] = met
                } else {
                    states[to] = out
                }
                pending.append(to)
            }
        }
        for (position, instruction) in body.instructions.enumerated()
        where states[position] == nil && !instruction.isData && instruction.effect?.kind != .trap
            && instruction.word != 0xd503_201f {
            return false
        }
        let jumps = exits.compactMap { body.index(of: $0) }
        guard jumps.count == exits.count, jumps.allSatisfy({ position in
            guard let state = states[position] else { return false }
            return state.sp == 0 && state.x29 == 1 && state.x30 == 1
        }) else { return false }
        let sources = before.map { $0.sorted() }
        return try jumps.allSatisfy { try body.takesWhole($0, before: sources, &resolver.work) }
    }
}
