/// An exact-state walk of one function. Queue order fixes the first reason when multiple paths stop (§6).
struct FRWalk {
    private struct Cursor: Hashable {
        let address: UInt64
        let frame: FRFrame
    }

    let range: FRRange
    let program: FRProgram
    private var pending: [Cursor] = []
    private var queued = Set<Cursor>()
    private var summary = FRSummary()

    init(range: FRRange, program: FRProgram) {
        self.range = range
        self.program = program
    }

    private mutating func enqueue(_ address: UInt64, _ frame: FRFrame) {
        // The 4097th distinct state already guarantees a refusal unless an earlier step stops the walk.
        guard pending.count <= 4096 else { return }
        let cursor = Cursor(address: address, frame: frame)
        if queued.insert(cursor).inserted { pending.append(cursor) }
    }

    mutating func run(_ finished: [FRSummary], visits: inout Int) throws -> FRSummary {
        summary.borrow = borrower()
        enqueue(range.start, FRFrame())
        var next = 0
        do {
            while next < pending.count {
                let cursor = pending[next]
                guard range.contains(cursor.address) else { throw FRReason.outsideFunction }
                guard next < 4096 else { throw FRReason.functionLimit }
                next += 1
                visits += 1
                if visits > 16_777_216 { throw SwiftMetadataRefusal(code: "workLimit") }
                try step(cursor, finished)
            }
        } catch let reason as FRReason {
            summary.block = reason
        }
        if summary.block == nil, !summary.exits.isEmpty {
            summary.results = try FRResults.flow(program, range, finished)
        }
        return summary
    }

    private func borrower() -> FRBorrow? {
        guard range.count >= 2, let word = program.word(range.start),
              let effect = ARM64Effect.decode(word, at: range.start), effect.kind == .load,
              effect.registerCount == 1, let access = FRAccess(word, effect),
              let base = access.base, base != 31, access.index == nil, !access.writeback,
              program.word(range.start + 4) == 0xd65f_03c0 else { return nil }
        return FRBorrow(base: base, offset: access.offset, width: access.width)
    }

    private mutating func step(_ cursor: Cursor, _ finished: [FRSummary]) throws {
        let pc = cursor.address
        guard let word = program.word(pc) else { throw FRReason.dataInCode }
        guard let effect = ARM64Effect.decode(word, at: pc) else { throw FRReason.instruction }
        var frame = cursor.frame
        switch effect.kind {
        case .trap:
            return
        case .return:
            guard effect.rn == 30 else { throw FRReason.returnState }
            try record(frame)
            return
        case .callRegister, .branchRegister:
            if let target = effect.rn {
                summary.inputs |= frame.intact & FRRegisters.bit(Int(target)) & FRRegisters.inputs
            }
            throw effect.kind == .callRegister ? FRReason.indirectCall : FRReason.indirectBranch
        case .call, .branch:
            guard let target = effect.target else { throw FRReason.instruction }
            if effect.kind == .branch && range.contains(target) {
                enqueue(target, frame)
                return
            }
            guard let callee = program.callee(target, finished) else {
                throw effect.kind == .call ? FRReason.externalCall : FRReason.outsideFunction
            }
            try transfer(callee, from: frame, continuation: effect.kind == .call ? pc + 4 : nil)
            return
        case .branchIf:
            guard let target = effect.target else { throw FRReason.instruction }
            let sources = FROperands.general(word)
            summary.inputs |= frame.intact & sources & FRRegisters.inputs
            if frame.touchesFrame(sources) { throw FRReason.frameAddress }
            enqueue(pc + 4, frame)
            enqueue(target, frame)
            return
        case .store, .load:
            guard let access = FRAccess(word, effect) else { throw FRReason.instruction }
            try access.apply(effect, frame: &frame, inputs: &summary.inputs)
        case .update:
            throw FRReason.instruction
        default:
            try process(word, effect, frame: &frame)
        }
        enqueue(pc + 4, frame)
    }

    private mutating func process(_ word: UInt32, _ effect: ARM64Effect, frame: inout FRFrame) throws {
        if word & 0xffff_f01f == 0xd503_201f && word != 0xd503_201f { throw FRReason.instruction }
        if effect.kind == .none && SwiftViewTreeReceives.modelledAccess(word) { throw FRReason.instruction }
        let sources = FROperands.general(word)
        summary.inputs |= frame.intact & sources & FRRegisters.inputs
        let written = UInt64(effect.writes) | UInt64(effect.vectorWrites) << 32
        if word >> 25 & 7 == 7 {
            if let vectors = FROperands.vectorInputs(word) {
                if frame.touchesFrame(sources) { throw FRReason.frameAddress }
                summary.inputs |= frame.intact & vectors.sources
                if vectors.selfCopy { return }
            } else {
                // An independent gap outranks importedCall, even when the import was seen first.
                summary.inputFailure = .vectorRead
                guard effect.kind == .vector, sources == 0 else { throw FRReason.vectorRead }
            }
            frame.drop(written)
        } else if effect.kind == .add, let rd = effect.rd, let rn = effect.rn, let value = effect.value {
            let address = frame.base(Int(rn)).map { $0 + Int(Int64(bitPattern: value)) }
            if rd == 31 {
                guard let address else { throw FRReason.frameAddress }
                try frame.changeSP(to: address)
            } else if rd != rn || value != 0 {
                frame.replace(Int(rd), withFrameAddress: address)
            }
        } else if effect.kind == .move, let rd = effect.rd, let rm = effect.rm {
            if rd != rm { frame.replace(Int(rd), withFrameAddress: frame.derived[Int(rm)]) }
        } else {
            guard !effect.writesSP, !FROperands.usesSP(word), !frame.touchesFrame(sources) else {
                throw FRReason.frameAddress
            }
            frame.drop(written)
        }
    }

    private func checkReturn(_ frame: FRFrame) throws {
        guard frame.sp == 0, frame.intact & FRRegisters.link != 0 else { throw FRReason.returnState }
    }

    private mutating func record(_ frame: FRFrame) throws {
        try checkReturn(frame)
        if !frame.derived.isEmpty { summary.frameEscapes = true }
        summary.exits.insert(frame.intact)
        if summary.exits.count > 32 { throw FRReason.functionLimit }
    }

    /// The incoming values of a call are those the caller has not overwritten. Keep each distinct
    /// exit mask separately so that a later input can be counted even if only one return preserves it.
    private mutating func transfer(_ callee: FRSummary, from state: FRFrame, continuation: UInt64?) throws {
        guard callee.preservationFailure == nil,
              callee.inputFailure == nil || (callee.conditional && callee.inputFailure == .importedCall)
        else { throw FRReason.calleeUnknown }
        if continuation == nil { try checkReturn(state) }
        if callee.conditional {
            guard state.derived.keys.allSatisfy({ $0 == 29 }) else { throw FRReason.frameEscape }
            summary.conditional = true
            if summary.inputFailure == nil { summary.inputFailure = .importedCall }
        }
        summary.inputs |= callee.inputs & state.intact
        guard !callee.frameEscapes else { throw FRReason.frameEscape }
        var before = state
        if before.touchesFrame(callee.inputs) {
            guard let access = callee.borrow, let base = before.derived[access.base] else {
                throw FRReason.frameEscape
            }
            let first = base + access.offset
            let bytes = first..<(first + access.width)
            try before.check(bytes, newSP: before.sp)
            try before.load(bytes, into: nil, inputs: &summary.inputs)
        }
        for exit in callee.exits.sorted() {
            var frame = before
            frame.drop(~exit)
            if let continuation {
                frame.drop(FRRegisters.link)
                enqueue(continuation, frame)
            } else {
                try record(frame)
            }
        }
    }
}
