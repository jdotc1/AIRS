/// A returning path carries the last destination width or the incoming alternative.
/// Merge by union, and substitute the caller only for the untouched alternative at a call.
struct FRResults: Equatable, Sendable {
    private static let untouched: UInt8 = 1, full: UInt8 = 2, narrow: UInt8 = 4
    private static let external: UInt8 = 8, opaque: UInt8 = 16
    private static let entry = FRResults(x0: untouched, x1: untouched, d0: untouched)
    static let imported = FRResults(x0: external, x1: external, d0: external)

    private var x0: UInt8 = 0, x1: UInt8 = 0, d0: UInt8 = 0

    private func union(_ other: FRResults) -> FRResults {
        .init(x0: x0 | other.x0, x1: x1 | other.x1, d0: d0 | other.d0)
    }

    private func applying(_ callee: FRResults) -> FRResults {
        func replace(_ prior: UInt8, _ returned: UInt8) -> UInt8 {
            returned & ~Self.untouched | (returned & Self.untouched != 0 ? prior : 0)
        }
        return .init(x0: replace(x0, callee.x0), x1: replace(x1, callee.x1), d0: replace(d0, callee.d0))
    }

    func answers(_ block: FRReason?, conditional: Bool) -> SwiftFunctionRegisters.Results {
        func answer(_ mask: UInt8) -> SwiftFunctionRegisters.ResultWrite {
            let failure: FRReason?
            if let block { failure = block }
            else if mask & Self.external != 0 { failure = .importedResult }
            else if mask & Self.opaque != 0 { failure = .unknownWidth }
            else { failure = nil }
            if let failure {
                return .init(state: "unknown", written: nil, width: nil, reason: failure.rawValue)
            }
            let written = mask & Self.untouched == 0
            let width = mask == Self.full ? "full" : mask == Self.narrow ? "narrow" : "mixed"
            return .init(state: conditional ? "byConvention" : "complete", written: written,
                         width: written ? width : nil, reason: nil)
        }
        return .init(x0: answer(x0), x1: answer(x1), d0: answer(d0))
    }

    /// Inspect explicit destinations even for a self move, a restore or zero writeback.
    private mutating func apply(_ word: UInt32, _ effect: ARM64Effect) {
        if let access = FRAccess(word, effect) {
            if effect.kind == .load {
                var wide = access.width >= 8
                if !effect.vector {
                    // LDRSW literal, LDPSW and the single sign-extending loads into X.
                    if access.base == nil { wide = wide || word >> 30 == 2 }
                    else if effect.registerCount == 2 { wide = wide || word >> 30 == 1 }
                    else { wide = wide || word >> 22 & 3 == 2 }
                }
                let width = wide ? Self.full : Self.narrow
                for i in 0..<Int(effect.registerCount) {
                    let reg = effect.register(i)
                    if effect.vector {
                        if reg == 0 { d0 = width }
                    } else if reg == 0 { x0 = width }
                    else if reg == 1 { x1 = width }
                }
            }
            if access.writeback {
                if access.base == 0 { x0 = Self.full }
                if access.base == 1 { x1 = Self.full }
            }
            return
        }
        let address = word & 0x1f00_0000 == 0x1000_0000
        let crc32 = word & 0x7fe0_e000 == 0x1ac0_4000
        let wide = (address || word >> 31 != 0) && !crc32
        if effect.writes & 1 != 0 { x0 = wide ? Self.full : Self.narrow }
        if effect.writes & 2 != 0 { x1 = wide ? Self.full : Self.narrow }
        if effect.vectorWrites & 1 != 0 {
            if FROperands.vectorInputs(word) == nil { d0 = Self.opaque }
            else { d0 = word >> 22 & 1 != 0 || word & 0xffe0_fc00 == 0x4ea0_1c00 ? Self.full : Self.narrow }
        }
    }

    /// Run only after the frame walk has accepted all reachable edges. The three independent
    /// five-bit sets can add at most 15 alternatives per instruction, including loops.
    static func flow(_ program: FRProgram, _ range: FRRange, _ finished: [FRSummary]) throws -> FRResults {
        var states: [UInt64: FRResults] = [range.start: .entry]
        var queue = [range.start], cursor = 0, returns = FRResults()
        func enqueue(_ address: UInt64, _ value: FRResults) {
            let prior = states[address] ?? FRResults()
            let combined = prior.union(value)
            if combined != prior {
                states[address] = combined
                queue.append(address)
            }
        }
        while cursor < queue.count {
            guard cursor < 15 * Int(range.count) else { throw SwiftMetadataRefusal(code: "workLimit") }
            let pc = queue[cursor]
            cursor += 1
            guard var current = states[pc], let word = program.word(pc),
                  let effect = ARM64Effect.decode(word, at: pc) else { throw FRReason.instruction }
            switch effect.kind {
            case .trap: continue
            case .return:
                returns = returns.union(current)
                continue
            case .branchIf:
                guard let target = effect.target else { throw FRReason.instruction }
                enqueue(target, current)
            case .call, .branch:
                guard let target = effect.target else { throw FRReason.instruction }
                if effect.kind == .branch && range.contains(target) {
                    enqueue(target, current)
                    continue
                }
                guard let callee = program.callee(target, finished) else { throw FRReason.calleeUnknown }
                current = current.applying(callee.results)
                if effect.kind == .branch {
                    returns = returns.union(current)
                    continue
                }
            default:
                current.apply(word, effect)
            }
            enqueue(pc + 4, current)
        }
        return returns
    }
}
