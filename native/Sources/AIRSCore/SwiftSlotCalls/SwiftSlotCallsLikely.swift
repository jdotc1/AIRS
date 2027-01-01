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

    func meeting(_ other: SCGivenFrame) -> SCGivenFrame {
        SCGivenFrame(sp: sp == other.sp ? sp : nil, fp: fp == other.fp ? fp : nil,
                     x29: x29 == other.x29 ? x29 : nil, x30: x30 == other.x30 ? x30 : nil,
                     saved29: saved29.intersection(other.saved29), saved30: saved30.intersection(other.saved30))
    }

    private func base(_ register: UInt8) -> Int64? {
        register == 31 ? sp : register == 29 ? fp : nil
    }

    mutating func step(_ instruction: SDBody.Instruction) {
        if instruction.isData { return }
        guard let effect = instruction.effect else {
            (sp, fp, x29, x30) = (nil, nil, nil, nil)
            return
        }
        let word = instruction.word
        let writes29 = effect.writes >> 29 & 1 != 0, writes30 = effect.writes >> 30 & 1 != 0
        if let rn = effect.rn, effect.kind == .load || effect.kind == .store || effect.kind == .update {
            let from = base(rn)
            let at = from.flatMap { known in effect.offset.map { known + Int64($0) } }
            let written = rn == 31 ? effect.writesSP : effect.writes >> UInt32(rn) & 1 != 0
            let writeback = effect.step != 0
                || written && !(effect.kind == .load && !effect.vector && effect.registers.contains(Int(rn)))
            var loaded29 = false, loaded30 = false
            if effect.kind != .load {
                if let at {
                    let high = at + Int64(effect.size)
                    saved29 = saved29.filter { !($0 < high && $0 + 8 > at) }
                    saved30 = saved30.filter { !($0 < high && $0 + 8 > at) }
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
            // The mark of an async frame is set in x29 and taken out again.
            if writes29 && !(word == 0xb244_03bd || word & 0xff80_03ff == 0x9200_03bd) { x29 = nil; fp = nil }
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
            try resolver.work.add(1 + out.saved29.count + out.saved30.count)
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
        return try exits.allSatisfy { address in
            guard let position = body.index(of: address), let state = states[position] else { return false }
            return state.sp == 0 && state.x29 == 1 && state.x30 == 1
        } && (try exits.allSatisfy { address in
            guard let position = body.index(of: address) else { return false }
            return try takesWhole(body, position, before: before)
        })
    }

    /// Whether the function did not compute the address of the `BR` at `position`: on every way to it, the register
    /// was last written by an 8-byte load, by a `MOV` from such a register or by an authentication, or it is an
    /// argument or context register as at the start.
    private mutating func takesWhole(_ body: SDBody, _ position: Int, before: [Set<Int>]) throws -> Bool {
        var stack = [(position, Int(body.instructions[position].word >> 5 & 31))]
        var seen = Set<Int>()
        while let (at, register) = stack.popLast() {
            if register == 31 || at == 0 && !(register <= 8 || register == 20 || register == 22) { return false }
            for previous in before[at].sorted() where seen.insert(previous << 5 | register).inserted {
                try resolver.work.add(1)
                let instruction = body.instructions[previous]
                let word = instruction.word
                guard let effect = instruction.effect else { return false }
                if effect.kind == .call || effect.kind == .callRegister {
                    if register <= 18 || register == 30 { return false }
                    stack.append((previous, register))
                } else if effect.writes >> UInt32(register) & 1 == 0
                    || word >> 16 == 0xdac1 && [4, 5, 6, 7, 12, 13, 14, 15].contains(word >> 10 & 63)
                        && Int(word & 31) == register {
                    stack.append((previous, register))
                } else if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                    stack.append((previous, Int(word >> 16 & 31)))
                } else if !(effect.kind == .load && !effect.vector && effect.width == 8
                    && effect.registers.contains(register) && !(effect.step != 0 && effect.rn.map(Int.init) == register)) {
                    return false
                }
            }
        }
        return true
    }
}
