/// §3, async returns: the load, the context and the other words, on every way back from the branch.

/// The blocks of one function as the backward searches see them, by their first positions.
struct SCReturnBlocks {
    /// For each first word to which an edge comes, the first words of the blocks with such an edge, each once.
    var before: [Int: [Int]] = [:]
    /// The position behind the last word of each block.
    var end: [Int: Int] = [:]
    /// Whether a word of the function stores x29 or x30.
    var stores = false

    /// Adds the block of the words from `first` to `last`, whose edges go to `next`. Blocks come in ascending order.
    mutating func add(_ first: Int, _ last: Int, _ next: [Int]) {
        end[first] = last + 1
        for to in next where before[to]?.last != first { before[to, default: []].append(first) }
    }

    static func storesFrame(_ body: SDBody) -> Bool {
        body.instructions.contains { instruction in
            guard !instruction.isData, let effect = instruction.effect,
                  effect.kind == .store || effect.kind == .update, !effect.vector else { return false }
            return effect.registers.contains(29) || effect.registers.contains(30)
        }
    }
}

/// One way back from a `BR` form, and what §3 asks of its words.
struct SCStretch {
    /// The first words of its blocks, that of the branch first.
    var blocks: [Int]
    /// The positions of its words, from that in front of the branch backwards.
    var words: [Int]

    enum Found {
        case met, fails
        /// Some condition has not found its word, and more words in front can give it.
        case wantsMore
    }

    /// 1 to 4 of an async return for the `BR` form at `site`.
    func asyncReturn(_ body: SDBody, _ site: Int, _ stores: Bool, _ checks: Set<Int>, arm64e: Bool) -> Found {
        var wants = false
        for found in [authenticates(body, site, checks, arm64e), givesFrameBack(body, stores, checks)] {
            if found == .fails { return .fails }
            if found == .wantsMore { wants = true }
        }
        let loaded = loadsFromContext(body, site, checks)
        return loaded == .met && wants ? .wantsMore : loaded
    }

    /// The effect of a word that is understood and is no call.
    private func effect(_ body: SDBody, _ position: Int) -> ARM64Effect? {
        let instruction = body.instructions[position]
        guard !instruction.isData, let effect = instruction.effect, effect.kind != .call,
              effect.kind != .callRegister else { return nil }
        return effect
    }

    /// Whether no word of `words[range]` writes the register, and each is understood and is no call.
    private func keeps(_ body: SDBody, _ range: Range<Int>, _ register: Int, _ checks: Set<Int>) -> Bool {
        words[range].allSatisfy { position in
            if checks.contains(position) { return register != 16 }
            return effect(body, position).map { $0.writes & (1 << UInt32(register)) == 0 } ?? false
        }
    }

    /// 1: x29 and x30 are stored nowhere, or one of the last 16 words loads both again.
    private func givesFrameBack(_ body: SDBody, _ stores: Bool, _ checks: Set<Int>) -> Found {
        if !stores { return .met }
        var counted = 0
        // The words of a check of the return address count for no number.
        for position in words where !checks.contains(position) {
            if counted == 16 { return .fails }
            counted += 1
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return .fails }
            switch effect.kind {
            case .branch, .branchIf, .branchRegister, .call, .callRegister, .return, .trap: return .fails
            case .load:
                if !effect.vector, effect.registers.contains(29), effect.registers.contains(30) { return .met }
            default: break
            }
        }
        return counted == 16 ? .fails : .wantsMore
    }

    /// 4: the form of the branch and, on arm64e, the last write of its modifier.
    private func authenticates(_ body: SDBody, _ site: Int, _ checks: Set<Int>, _ arm64e: Bool) -> Found {
        let branch = body.instructions[site].word
        if !arm64e { return branch & 0xffff_fc1f == 0xd61f_0000 ? .met : .fails }
        guard branch & 0xffff_fc00 == 0xd71f_0800 else { return .fails }
        let modifier = Int(branch & 31)
        for position in words {
            if checks.contains(position) {
                if modifier == 16 { return .fails }
                continue
            }
            if let found = effect(body, position), found.writes & (1 << UInt32(modifier)) == 0 { continue }
            return body.instructions[position].word == 0xf2fa_e0e0 | UInt32(modifier) ? .met : .fails
        }
        return .wantsMore
    }

    /// 2 and 3: the load of the target and the context that it loads from.
    private func loadsFromContext(_ body: SDBody, _ site: Int, _ checks: Set<Int>) -> Found {
        var register = Int(body.instructions[site].word >> 5 & 31)
        var load: (index: Int, base: Int, unsigned: Bool)?
        for (index, position) in words.enumerated() {
            if register == 31 { return .fails }
            if checks.contains(position) {
                if register == 16 { return .fails }
                continue
            }
            guard let found = effect(body, position) else { return .fails }
            let word = body.instructions[position].word, operation = word >> 10 & 63
            let pointerWord = word >> 16 == 0xdac1 && operation <= 17 && (operation < 8 || word >> 5 & 31 == 31)
            if pointerWord && Int(word & 31) == register { continue }
            if found.writes & (1 << UInt32(register)) == 0 { continue }
            if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                register = Int(word >> 16 & 31)
                continue
            }
            var unsigned = word & 0xffff_fc00 == 0xf940_0400
            let indexed = word & 0xffff_fc00 == 0xf840_8c00
            if !((unsigned || indexed) && Int(word & 31) == register) {
                // One half of an `LDP` with a signed offset: the second word at [Xb] or the first at [Xb, #8]. It
                // counts as the unsigned offset form.
                let offset = word >> 15 & 0x7f, base = Int(word >> 5 & 31)
                let low = Int(word & 31), high = Int(word >> 10 & 31)
                let other = offset == 1 ? high : low
                guard word & 0xffc0_0000 == 0xa940_0000,
                      offset == 1 && low == register || offset == 0 && high == register,
                      other != register, other != base else { return .fails }
                unsigned = true
            }
            load = (index, Int(word >> 5 & 31), unsigned)
            break
        }
        guard let load else { return register == 31 ? .fails : .wantsMore }
        if load.base == 29 || load.base == 31 { return .fails }
        let after = 0..<load.index
        // a: the base is the context.
        if load.base == 22 { return load.unsigned && keeps(body, after, 22, checks) ? .met : .fails }
        // c: the base is the context from here on.
        let move = 0xaa00_03f6 | UInt32(load.base) << 16
        if load.unsigned, let index = after.reversed().first(where: { body.instructions[words[$0]].word == move }),
           keeps(body, index + 1..<load.index, load.base, checks), effect(body, words[index]) != nil,
           keeps(body, 0..<index, 22, checks) { return .met }
        // b: the base was the context.
        for index in load.index + 1..<words.count {
            let position = words[index]
            if checks.contains(position) {
                if load.base == 16 { return .fails }
                continue
            }
            if let found = effect(body, position), found.writes & (1 << UInt32(load.base)) == 0 { continue }
            let taken = body.instructions[position].word == 0xaa16_03e0 | UInt32(load.base)
            return taken && keeps(body, 0..<index, 22, checks) ? .met : .fails
        }
        return keeps(body, words.indices, 22, checks) ? .wantsMore : .fails
    }
}
