/// §3, "Where a page goes": whether code takes a register as it is, that is, reads it before a word writes it.
/// The walk goes through functions, over the code words, with a stack of its own.
struct SCTakes {
    private struct Key: Hashable {
        let address: UInt64
        let register: Int
    }

    private let image: SMImage
    private let program: SDProgram
    private let end: UInt64
    private let data: [(start: UInt64, end: UInt64)]
    /// The sections of code words: those of code, stubs left out.
    private let code: [(start: UInt64, length: UInt64, offset: Int)]
    /// The answers so far: of each first word asked, and of each function start that a walk without a read passed.
    private var known: [Key: Bool] = [:]
    /// The cases of the table jumps and open switches of the functions that a walk met a `BR` of.
    private var cases: [Int: [Int: [Int]]] = [:]

    init(_ image: SMImage, _ program: SDProgram, _ end: UInt64, _ data: [(start: UInt64, end: UInt64)]) {
        self.image = image
        self.program = program
        self.end = end
        self.data = data
        code = image.sections.compactMap { section in
            guard section.flags & 0x8000_0400 != 0, section.flags & 0xff != 8, section.size >= 4,
                  let region = image.region(section.address), region.available >= 4 else { return nil }
            return (section.address, min(section.size, UInt64(region.available)), region.offset)
        }
    }

    mutating func takes(_ first: UInt64, _ register: Int, _ flow: SCFlow, _ resolver: inout SMResolver) throws
        -> Bool {
        let asked = Key(address: first, register: register)
        if let answer = known[asked] { return answer }
        var pending = [first], seen: Set<UInt64> = [first], passed: [UInt64] = []
        func go(_ address: UInt64) {
            if seen.insert(address).inserted { pending.append(address) }
        }
        while let address = pending.popLast() {
            try resolver.work.add(1)
            guard address % 4 == 0,
                  let section = code.first(where: { address >= $0.start && address - $0.start <= $0.length - 4 }),
                  !SCImage.isData(address, data) else { continue }
            let holder = SCBuilding.function(containing: address, program, end)
            if let holder, program.starts[holder] == address {
                if let answer = known[Key(address: address, register: register)] {
                    if !answer { continue }
                    known[asked] = true
                    return true
                }
                passed.append(address)
            }
            let word = image.u32(file: section.offset + Int(address - section.start))
            // A refused word reads every register.
            guard let effect = SDBody.effect(word, at: address), !Self.reads(word, effect, register) else {
                known[asked] = true
                return true
            }
            switch effect.kind {
            case .call:
                if let target = effect.target { go(target) }
                go(address &+ 4)
            case .callRegister: go(address &+ 4)
            case .branch: if let target = effect.target { go(target) }
            case .branchIf:
                if let target = effect.target { go(target) }
                go(address &+ 4)
            case .branchRegister:
                guard let holder, SCSite.form(word) == "br" else { break }
                let start = program.starts[holder]
                let list: [Int: [Int]]
                if let found = cases[holder] {
                    list = found
                } else {
                    list = try flow.switches(program.body(holder), &resolver)
                    cases[holder] = list
                }
                for position in list[Int((address - start) / 4)] ?? [] { go(start &+ UInt64(position) &* 4) }
            case .return, .trap: break
            default: if effect.writes & 1 << UInt32(register) == 0 { go(address &+ 4) }
            }
        }
        known[asked] = false
        for start in passed { known[Key(address: start, register: register)] = false }
        return false
    }

    /// Whether the word reads the register, which a store of general registers into the frame (D §4.4) does not
    /// do to those that it stores: that is how a callee saves them.
    private static func reads(_ word: UInt32, _ effect: ARM64Effect, _ register: Int) -> Bool {
        switch effect.kind {
        case .callRegister, .branchRegister, .return:
            return Int(word >> 5 & 31) == register || word >> 24 & 1 != 0 && Int(word & 31) == register
        case .call, .branch, .trap: return false
        case .store:
            let base = Int(word >> 5 & 31)
            // No atomic and no store exclusive, and an offset that is a constant.
            let exclusive = word & 0x3f80_0000 == 0x0800_0000
            if !effect.vector && (base == 31 || base == 29) && effect.offset != nil && !exclusive {
                return base == register
            }
        default: break
        }
        return SCPages.readsUnnamed(word, register) || SCOperands.reads(word, register)
    }
}
