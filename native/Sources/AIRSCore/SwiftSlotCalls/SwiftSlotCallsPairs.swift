/// What model v17 adds: pairs of two single loads (§3), the value witness call that is read in the words
/// alone (§4), and the sources that `indicated` rows and rows of a loaded pair state (§4, §5.4, §8).

/// The second load of a pair, by the address of the first, with the offsets of both.
struct SCPairedLoad {
    let second: UInt64
    let firstOffset: Int64
    let secondOffset: Int64
}

/// A 64-bit `LDR` with an unsigned offset, or an `LDUR`.
struct SCOneLoad {
    let rt: Int
    let rn: Int
    let offset: Int64

    init(rt: Int, rn: Int, offset: Int64) { (self.rt, self.rn, self.offset) = (rt, rn, offset) }

    init?(_ word: UInt32) {
        let offset: Int64
        if word & 0xffc0_0000 == 0xf940_0000 {
            offset = Int64(word >> 10 & 0xfff) * 8
        } else if word & 0xffe0_0c00 == 0xf840_0000 {
            offset = Self.signed(word)
        } else {
            return nil
        }
        self.init(rt: Int(word & 31), rn: Int(word >> 5 & 31), offset: offset)
    }

    /// The 9-bit offset of an unscaled or indexed load.
    static func signed(_ word: UInt32) -> Int64 {
        Int64(word >> 12 & 0x1ff) - (word >> 20 & 1 == 0 ? 0 : 0x200)
    }
}

extension SCFlow {
    /// The positions that a direct branch leads to.
    static func branchTargets(_ body: SDBody) -> Set<Int> {
        var found = Set<Int>()
        for instruction in body.instructions where !instruction.isData {
            guard let effect = instruction.effect, effect.kind == .branch || effect.kind == .branchIf,
                  let target = effect.target, let at = body.index(of: target) else { continue }
            found.insert(at)
        }
        return found
    }

    /// §3, pairs of loads: those of a function, where `led` are the positions that something other than the
    /// word before leads to.
    static func pairedLoads(_ body: SDBody, _ led: Set<Int>) -> [UInt64: SCPairedLoad] {
        var found: [UInt64: SCPairedLoad] = [:]
        let count = body.instructions.count
        for index in 0..<count where !body.instructions[index].isData {
            guard let first = SCOneLoad(body.instructions[index].word), first.rn != 29, first.rn != 31,
                  first.rt != first.rn else { continue }
            var other = index + 1
            if other < count, body.instructions[other].word & 0x7e00_0000 == 0x3400_0000 { other += 1 }
            guard other < count, !(index + 1...other).contains(where: { led.contains($0) || body.instructions[$0].isData }),
                  let second = SCOneLoad(body.instructions[other].word), second.rn == first.rn,
                  abs(second.offset - first.offset) == 8 else { continue }
            found[body.address(index)] = SCPairedLoad(second: body.address(other), firstOffset: first.offset,
                                                      secondOffset: second.offset)
        }
        return found
    }

    /// §5.4: whether the loads at `one` (the target) and `two` (x20) are a pair of loads with the second word
    /// 8 behind the first.
    func twoLoads(_ one: UInt64, _ two: UInt64) -> Bool {
        let low = min(one, two), high = max(one, two)
        guard let pair = paired[low], pair.second == high, !framedLoads.contains(one), !framedLoads.contains(two)
        else { return false }
        return (one == low ? pair.secondOffset - pair.firstOffset : pair.firstOffset - pair.secondOffset) == 8
    }

    /// §8: the root of a term and the offsets of the loads from it, or nil when it has no root.
    func source(of number: Int32) -> SwiftSlotCalls.Convention.Source? {
        var current = number
        var offsets: [Int64] = []
        while true {
            if case .load(let base, _, let offset, _) = terms[current] {
                offsets.append(offset)
                current = base
            } else if case .isa(let base, _) = terms[current] {
                offsets.append(0)
                current = base
            } else {
                break
            }
        }
        var source = SwiftSlotCalls.Convention.Source(root: "", loads: offsets.reversed())
        switch terms[current] {
        case .arg(let register): source.root = "argument"; source.register = register
        case .stackArg(let slot): source.root = "stackArgument"; source.slot = slot
        case .word(let at, let index): source.root = "word"; source.address = at; source.index = index
        case .address(let address): source.root = "address"; source.address = address
        case .metadata(let type):
            guard let address = metadataAddresses[type] else { return nil }
            source.root = "address"; source.address = address
        default: return nil
        }
        return source
    }

    /// §8.2: what the row says of a reading. The address is written where its term has a source.
    func signed(_ reading: SCSignature) -> SwiftSlotCalls.Signed {
        var result = SwiftSlotCalls.Signed(key: reading.key == 0 ? "IA" : "IB",
                                           constant: reading.constant.map(Int.init), address: reading.address)
        switch reading.reason {
        case .none: break
        case .untracked: result.constantReason = "untracked"
        case .differs: result.constantReason = "differs"
        case .otherEntry: result.constantReason = "otherEntry"
        }
        var term = reading.term
        var offset: Int64 = 0
        if reading.address == true && term != 0 && !terms.isJoined(term) {
            if case .plus(let of, let added) = terms[term] { term = of; offset = added }
            if let base = source(of: term) { result.addressFrom = .init(offset: offset, base: base) }
        }
        return result
    }

    /// §5.4: where the second word of a loaded pair comes from.
    func contextSource(_ x: Int32, _ call: inout SwiftSlotCalls.Call) {
        switch terms[x] {
        case .load(let base, _, let offset, let at):
            call.contextSource = .init(at: at, offset: offset, base: source(of: base))
        case .word(let at, let index):
            let offset = program.instruction(at: at)?.effect?.offset.map { Int64($0) + Int64(8 * index) }
            call.contextSource = .init(at: at, offset: offset, base: nil)
        default:
            call.contextSourceReason = "twoSources"
            return
        }
        if call.contextSource?.base == nil { call.contextSourceReason = "baseUnknown" }
    }

    /// §4, in the words alone: the witness offset and the position of the call, of a value witness call on the
    /// metadata that the last call left in x0; `led` as for `pairedLoads`.
    func leftInX0(_ body: SDBody, _ index: Int, _ led: Set<Int>, _ site: SCSite) -> (offset: Int64, call: Int)? {
        var block = index
        while block > 0 && !led.contains(block) {
            let before = body.instructions[block - 1]
            if !before.isData, let kind = before.effect?.kind, kind == .branch || kind == .branchIf || kind == .return { break }
            block -= 1
        }

        /// The word that last wrote what `register` holds before the word `before`, moves followed: a load, or
        /// for x0 a call.
        func back(_ register: Int, _ before: Int) -> (at: Int, register: Int, isCall: Bool)? {
            var register = register
            var at = before - 1
            while at >= block {
                let instruction = body.instructions[at]
                at -= 1
                if instruction.isData { return nil }
                guard let effect = instruction.effect else { return nil }
                if effect.kind == .call || effect.kind == .callRegister {
                    return register == 0 ? (at + 1, register, true) : nil
                }
                if effect.writes >> UInt32(register) & 1 == 0 { continue }
                let word = instruction.word
                if effect.kind == .move, word & 0xffe0_ffe0 == 0xaa00_03e0, word >> 16 & 31 != 31 {
                    register = Int(word >> 16 & 31)
                    continue
                }
                // Signing and authenticating words.
                if word >> 16 == 0xdac1, word >> 10 & 63 <= 17 { continue }
                return (at + 1, register, false)
            }
            return nil
        }

        let register = Int(body.instructions[index].word >> 5 & 31)
        guard register != 31, let target = back(register, index), !target.isCall else { return nil }
        let word = body.instructions[target.at].word
        var load = SCOneLoad(word)
        if load == nil, word & 0xffe0_0c00 == 0xf840_0c00 { // LDR, pre-indexed
            load = SCOneLoad(rt: Int(word & 31), rn: Int(word >> 5 & 31), offset: SCOneLoad.signed(word))
        }
        guard let load, load.rt == target.register, let role = SCBuilding.roles[load.offset],
              let table = back(load.rn, target.at), !table.isCall,
              let front = SCOneLoad(body.instructions[table.at].word), front.rt == table.register, front.offset == -8
        else { return nil }
        // What the flow knows of the value stands against the form: a witness table or an object is no metadata.
        let held = site.last[role.register - 1].term
        if held != 0 && !terms.isJoined(held) { guard case .returned = terms[held] else { return nil } }
        guard let came = back(front.rn, table.at), came.isCall, let passed = back(role.register, index),
              passed.isCall, passed.at == came.at else { return nil }
        return (load.offset, came.at)
    }
}
