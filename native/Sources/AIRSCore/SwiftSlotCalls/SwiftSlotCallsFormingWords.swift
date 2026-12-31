/// §3, "closed inside": the words that form the anchor or the table of a table jump or an open switch for that
/// jump. Such a word states nothing, and where it forms a table the load of the jump names none either.
enum SCFormingWords {
    /// Adds the addresses of those words, and of the loads of the tables they form, for the `BR` at `branch`.
    static func add(_ body: SDBody, _ branch: UInt64, to words: inout Set<UInt64>) {
        guard let last = body.index(of: branch), last > 0, let jump = body.instructions[last].effect,
              jump.kind == .branchRegister, let target = jump.rn.map(Int.init), target != 31 else { return }
        let first = blockStart(body, last)
        guard let add = lastWrite(body, target, before: last, from: first), let sum = word(body, add),
              sum & 0xffe0_0000 == 0x8b00_0000, sum >> 10 & 63 <= 3 else { return }
        let left = Int(sum >> 5 & 31), right = Int(sum >> 16 & 31), written = Int(sum & 31)
        if left == 31 || right == 31 { return }
        for (anchor, entry) in sum >> 10 & 63 == 0 ? [(left, right), (right, left)] : [(left, right)] {
            guard let load = lastWrite(body, entry, before: add, from: first), let loaded = word(body, load),
                  loaded & 0x3f20_0c00 == 0x3820_0800 else { continue }
            let base = Int(loaded >> 5 & 31)
            if base == 31 { continue }
            if let at = lastWrite(body, anchor, before: add, from: first), isForming(body, at),
               written == anchor || isOwnAddress(body, at), !isRead(body, anchor, after: at, before: add) {
                words.insert(body.address(at))
            }
            if Int(loaded & 31) == base, let at = lastWrite(body, base, before: load, from: first),
               isForming(body, at), !isRead(body, base, after: at, before: load) {
                words.insert(body.address(at))
                words.insert(body.address(load))
            }
        }
    }

    /// The first position of the block of `position`, with the leaders of the flow of D.
    private static func blockStart(_ body: SDBody, _ position: Int) -> Int {
        var first = 0
        for (at, instruction) in body.instructions.enumerated() {
            if instruction.isData {
                if at < position { first = max(first, at + 1) }
                continue
            }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .branch, .branchIf:
                if at < position { first = max(first, at + 1) }
                if let target = effect.target, let to = body.index(of: target), to <= position { first = max(first, to) }
            case .branchRegister, .return, .trap:
                if at < position { first = max(first, at + 1) }
            default: break
            }
        }
        return first
    }

    private static func lastWrite(_ body: SDBody, _ register: Int, before position: Int, from first: Int) -> Int? {
        var at = position - 1
        while at >= first {
            if writes(body.instructions[at], register) { return at }
            at -= 1
        }
        return nil
    }

    private static func writes(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        if effect.kind == .call || effect.kind == .callRegister { return true }
        return effect.writes >> UInt32(register) & 1 != 0
    }

    private static func word(_ body: SDBody, _ position: Int) -> UInt32? {
        let instruction = body.instructions[position]
        return instruction.isData || instruction.effect == nil ? nil : instruction.word
    }

    /// An `ADR`, or a 64-bit `ADD` of an unshifted immediate to what an `ADRP` wrote.
    private static func isForming(_ body: SDBody, _ position: Int) -> Bool {
        guard let value = word(body, position) else { return false }
        if value & 0x9f00_0000 == 0x1000_0000 { return true }
        guard value & 0xffc0_0000 == 0x9100_0000,
              let page = lastWrite(body, Int(value >> 5 & 31), before: position, from: 0),
              let before = word(body, page) else { return false }
        return before & 0x9f00_0000 == 0x9000_0000
    }

    private static func isOwnAddress(_ body: SDBody, _ position: Int) -> Bool {
        let instruction = body.instructions[position]
        return instruction.word & 0x9f00_0000 == 0x1000_0000 && instruction.effect?.value == body.address(position)
    }

    /// Whether a word between the two reads `register`: one of its 5-bit fields at bits 0, 5, 10 and 16 holds
    /// the number, or it is a data or refused word, an atomic, a call or a branch. A leader has ended the block.
    private static func isRead(_ body: SDBody, _ register: Int, after: Int, before: Int) -> Bool {
        for at in (after + 1)..<before {
            let instruction = body.instructions[at]
            guard !instruction.isData, let effect = instruction.effect else { return true }
            switch effect.kind {
            case .call, .callRegister, .branch, .branchIf, .branchRegister, .return, .trap: return true
            // CASP and every other atomic.
            case .update: return true
            default: break
            }
            let value = instruction.word
            for shift in [0, 5, 10, 16] as [UInt32] where Int(value >> shift & 31) == register { return true }
        }
        return false
    }
}
