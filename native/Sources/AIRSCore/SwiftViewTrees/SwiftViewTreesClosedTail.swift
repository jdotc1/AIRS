/// Contract 8.10, a last jump through a register: does every `BR` of a function leave it as a tail call does, with the
/// frame closed, and does no address inside the function stand anywhere? From the words alone.
enum SwiftViewTreeClosedTail {
    private enum Held: Equatable {
        /// What the register held at entry.
        case entry(Int)
        case sp(Int64)
        case loaded
        case returned
    }

    private struct Path: Equatable {
        var sp: Int64?
        var registers: [Int: Held]
        var cells: [Int64: Held]
        var lowered = false, called = false, restored = false
    }

    private static func isBranchRegister(_ word: UInt32) -> Bool {
        word & 0xffff_fc1f == 0xd61f_0000 || word & 0xfeff_f800 == 0xd61f_0800
    }

    /// `pointed` are the addresses that the pointer slots of the image hold.
    static func proven(_ body: SDBody, _ pointed: [UInt64], _ work: inout SMWork) throws -> Bool {
        let count = body.instructions.count
        let low = body.start, high = body.address(count)
        try work.add(pointed.count + count)
        if pointed.contains(where: { low < $0 && $0 < high }) { return false }  // an address inside is held by data
        var effects: [ARM64Effect?] = []
        var pages: [UInt8: UInt64] = [:]
        for (position, instruction) in body.instructions.enumerated() {
            let effect = ARM64Effect.decode(instruction.word, at: body.address(position))
            effects.append(effect)
            guard let effect, let value = effect.value else { continue }
            if effect.kind == .constant {
                if low < value && value < high { return false }  // an address inside is formed
                if let rd = effect.rd { pages[rd] = value }
            } else if effect.kind == .add, let rn = effect.rn, let page = pages[rn] {
                let formed = page &+ value
                if low < formed && formed < high { return false }
            }
        }
        var leaders: Set<Int> = [0]
        for (position, effect) in effects.enumerated() {
            guard let effect else { continue }
            if effect.kind == .branch || effect.kind == .branchIf, let inner = effect.target.flatMap({ body.index(of: $0) }) {
                leaders.insert(inner)
                leaders.insert(position + 1)
            }
            if effect.kind == .branchIf { leaders.insert(position + 1) }
        }
        var entry: [Int: Held] = [:]
        for register in 19...30 { entry[register] = .entry(register) }
        var states: [Int: Path] = [0: Path(sp: 0, registers: entry, cells: [:])]
        var pending = [0], rounds = 0
        /// Whether the last walk through each `BR` found the frame closed.
        var closed: [Int: Bool] = [:]
        while var position = pending.popLast() {
            rounds += 1
            if rounds > 20_000 { return false }
            guard var path = states[position] else { continue }
            try work.add(values: 1 + path.cells.count)
            var successors: [Int] = []
            while position >= 0 && position < count {
                try work.add(1)
                let word = body.instructions[position].word, effect = effects[position]
                if word & 0xffff_fc1f == 0xd65f_0000 || word == 0xd65f_0fff || word == 0xd65f_0bff { break }
                if isBranchRegister(word) {
                    let target = Int(word >> 5 & 31)
                    closed[position] = path.sp == 0
                        && (19...30).allSatisfy { path.registers[$0] == .entry($0) }
                        && path.lowered && path.called && path.restored  // a frame was torn down: no leaf
                        && path.registers[target] == .loaded
                    break
                }
                if word & 0xffff_f01f == 0xd503_201f || word >> 16 == 0xdac1 {
                    position += 1
                } else if word & 0xffe0_001f == 0xd420_0000 || effect?.kind == .trap || word == 0 {
                    break
                } else if word & 0xfc00_0000 == 0x9400_0000 || word & 0xffff_fc1f == 0xd63f_0000
                            || word & 0xfeff_f800 == 0xd63f_0800 {
                    for register in 0..<19 { path.registers[register] = nil }
                    path.registers[30] = .returned
                    path.called = true
                    position += 1
                } else {
                    guard let effect else { return false }  // a word that is not modelled
                    let rn = effect.rn.map(Int.init)
                    if effect.kind == .branch {
                        if let inner = effect.target.flatMap({ body.index(of: $0) }) { successors = [inner] }
                        break
                    } else if effect.kind == .branchIf {
                        if let inner = effect.target.flatMap({ body.index(of: $0) }) { successors.append(inner) }
                        if position + 1 < count { successors.append(position + 1) }
                        break
                    } else if effect.kind == .return {
                        break
                    } else if effect.kind == .load || effect.kind == .store || effect.kind == .update {
                        let held: Held? = rn.flatMap { $0 == 31 ? nil : path.registers[$0] }
                        var origin: Int64?
                        if rn == 31 { origin = path.sp } else if case .sp(let from) = held { origin = from }
                        let at: Int64? = origin.flatMap { from in effect.offset.map { from &+ Int64($0) } }
                        let indexed = word & 0x3b20_0c00 == 0x3820_0800
                        var loads: [(Int, Held?)] = []
                        if effect.kind == .load {
                            let plain = effect.width == 8 && !effect.vector && !indexed
                            for (n, register) in effect.registers.enumerated() {
                                var value: Held?
                                if let at { value = plain ? path.cells[at &+ 8 * Int64(n)] : nil }
                                else { value = plain ? .loaded : nil }
                                loads.append((register, value))
                            }
                        } else if let at {
                            let size = effect.kind == .store ? Int64(effect.registers.count) * Int64(effect.width)
                                : max(Int64(effect.size), 1)
                            try work.add(values: path.cells.count)
                            path.cells = path.cells.filter { !($0.key < at &+ size && at < $0.key &+ 8) }
                            if effect.kind == .store && effect.width == 8 && !effect.vector {
                                for (n, register) in effect.registers.enumerated() where register != 31 {
                                    if let value = path.registers[register] { path.cells[at &+ 8 * Int64(n)] = value }
                                }
                            }
                        }
                        for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 {
                            path.registers[register] = nil
                        }
                        for (register, value) in loads where register != 31 && !effect.vector {
                            guard let value else { continue }
                            path.registers[register] = value
                            if register == 30 && value == .entry(30) { path.restored = true }
                        }
                        if let rn, effect.step != 0 {
                            let step = effect.step.map(Int64.init)
                            if rn == 31 {
                                path.sp = path.sp.flatMap { sp in step.map { sp &+ $0 } }
                            } else if case .sp(let from) = held, let step {
                                path.registers[rn] = .sp(from &+ step)
                            } else {
                                path.registers[rn] = nil
                            }
                        }
                        if let sp = path.sp, sp < 0 { path.lowered = true }
                        position += 1
                    } else {
                        var new: Held?
                        if effect.kind == .add, word >> 31 == 1, let value = effect.value {
                            var source: Int64?
                            if rn == 31 { source = path.sp }
                            else if let rn, case .sp(let from) = path.registers[rn] { source = from }
                            new = source.map { .sp($0 &+ Int64(bitPattern: value)) }
                        } else if effect.kind == .move, word >> 31 == 1, let rm = effect.rm, rm != 31 {
                            new = path.registers[Int(rm)]
                        }
                        for register in 0..<31 where effect.writes >> UInt32(register) & 1 != 0 {
                            path.registers[register] = nil
                        }
                        if effect.writesSP {
                            if effect.rd == 31, case .sp(let to) = new { path.sp = to } else { path.sp = nil }
                            if path.sp.map({ $0 < 0 }) ?? true { path.lowered = true }
                        } else if let new, let rd = effect.rd, rd != 31 {
                            path.registers[Int(rd)] = new
                        }
                        position += 1
                    }
                }
                if leaders.contains(position) {
                    successors = [position]
                    break
                }
            }
            for successor in successors {
                var merged = path
                let old = states[successor]
                if let old {
                    try work.add(values: 1 + old.cells.count)
                    if old.sp != path.sp { merged.sp = nil }
                    merged.registers = old.registers.filter { path.registers[$0.key] == $0.value }
                    merged.cells = old.cells.filter { path.cells[$0.key] == $0.value }
                    merged.lowered = old.lowered && path.lowered
                    merged.called = old.called && path.called
                    merged.restored = old.restored && path.restored
                }
                if merged != old {
                    states[successor] = merged
                    if !pending.contains(successor) { pending.append(successor) }
                }
            }
        }
        // A `BR` that no walk reached is not reached by direct branches.
        return body.instructions.indices.allSatisfy {
            !isBranchRegister(body.instructions[$0].word) || closed[$0] == true
        }
    }
}
