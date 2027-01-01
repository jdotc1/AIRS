/// Where a `BR` leads when a function is followed for what it writes above its stack pointer (§4.3, rule 2).
extension SDBody {
    /// Whether the function did not compute the address of the `BR` at `position`: on every way to it, the register
    /// was last written by an 8-byte load that does not change it as its base, by a `MOV` from such a register or by
    /// an authentication, or it is an argument or context register as at the start. `before` has the words that run
    /// before each word; a place behind the last word is none and only passes on.
    func takesWhole(_ position: Int, before: [[Int]], _ work: inout SMWork) throws -> Bool {
        var stack = [(position, Int(instructions[position].word >> 5 & 31))]
        var seen = Set<Int>()
        while let (at, register) = stack.popLast() {
            if register == 31 || at == 0 && !(register <= 8 || register == 20 || register == 22) { return false }
            for previous in before[at] where seen.insert(previous << 5 | register).inserted {
                try work.add(1)
                if previous >= instructions.count {
                    stack.append((previous, register))
                    continue
                }
                let instruction = instructions[previous], word = instruction.word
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
                    && effect.registers.contains(where: { Int($0) == register })
                    && !(Self.changesBase(word, effect) && effect.rn.map(Int.init) == register)) {
                    return false
                }
            }
        }
        return true
    }

    /// Whether a load or store changes its base, by zero too.
    private static func changesBase(_ word: UInt32, _ effect: ARM64Effect) -> Bool {
        let family = word >> 27 & 7
        return effect.step != 0 || family == 5 && word >> 23 & 1 != 0
            || family == 7 && word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
    }

    /// The words that run behind each word, as `SDProgram.ways` has them, but a `BR` whose address the function
    /// computed leads to every word that is no data. The `BR`s of each kind lead there through one of two places
    /// behind the last word: the ways are as many as the words, not as the words times the `BR`s.
    func jumpWays(_ work: inout SMWork) throws -> [[Int]] {
        let count = instructions.count
        var ways = SDProgram.ways(self, intoCalls: false)
        var whole = instructions.indices.filter { instructions[$0].effect?.kind == .branchRegister }
        if whole.isEmpty { return ways }
        ways.append(ways[whole[0]])
        ways.append(instructions.indices.filter { !instructions[$0].isData })
        for position in whole { ways[position] = [count] }
        let inside = instructions.contains { instruction in
            guard instruction.word & 0x9f00_0000 == 0x1000_0000, let value = instruction.effect?.value else { return false }
            return start < value && value < address(count)
        }
        var before = [[Int]](repeating: [], count: count + 2)
        for (position, several) in ways.enumerated() {
            for next in several { before[next].append(position) }
        }
        try work.add(2 * count)
        while true {  // a `BR` that leads to more words is a way to the others
            var computed: [Int] = [], left: [Int] = []
            for position in whole {
                if try inside || !takesWhole(position, before: before, &work) {
                    computed.append(position)
                } else {
                    left.append(position)
                }
            }
            if computed.isEmpty { return ways }
            for position in computed { ways[position] = [count + 1] }
            before[count + 1] += computed
            whole = left
            before[count] = left
        }
    }
}
