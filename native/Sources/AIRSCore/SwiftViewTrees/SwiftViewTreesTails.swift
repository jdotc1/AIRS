/// Contract 8.8: the functions that a call goes through to reach an initializer's call.
enum SwiftViewTreeTails {
    /// One function of a tail and the position of its one call.
    struct Link {
        let body: SDBody
        let call: Int
    }

    /// From the function that the call at a place names to the one that holds the initializer's call.
    struct Tail {
        let symbol: String
        let links: [Link]
    }

    /// §8.8: the register at c whose value the chain's 64-bit moves bring to `register` at i; nil when it comes
    /// from no register, or when a word of the chain writes memory.
    static func origin(_ register: Int, _ links: [Link]) -> Int? {
        var register = register
        for link in links.reversed() {
            for (position, instruction) in link.body.instructions.enumerated().reversed() where position != link.call {
                guard let effect = instruction.effect, effect.kind != .store, effect.kind != .update else { return nil }
                if position > link.call || effect.writes >> UInt32(register) & 1 == 0 { continue }
                // MOV Xd, Xm
                guard instruction.word & 0xffe0_ffe0 == 0xaa00_03e0, instruction.word >> 16 & 31 != 31 else { return nil }
                register = Int(instruction.word >> 16 & 31)
            }
        }
        return register
    }

    /// The links from the function at `target` to the call at `inner`: each one straight block of at most 16
    /// words with one call, a final `B` counting as one, that ends in `RET` or a final `B`. Four at most.
    static func links(_ program: SDProgram, from target: UInt64, to inner: UInt64) -> [Link]? {
        var links: [Link] = []
        var next = target
        while links.count < 4 {
            guard let index = program.function(at: next) else { return nil }
            let body = program.body(index)
            guard !body.instructions.isEmpty, body.instructions.count <= 16 else { return nil }
            var calls: [Int] = []
            for (position, instruction) in body.instructions.enumerated() {
                guard !instruction.isData, let effect = instruction.effect else { return nil }
                let last = position == body.instructions.count - 1
                switch effect.kind {
                case .call, .callRegister: calls.append(position)
                case .branch:
                    if !last || effect.target.flatMap({ body.index(of: $0) }).map({ $0 != 0 }) == true { return nil }
                    calls.append(position)
                case .return: if !last { return nil }
                case .branchIf, .branchRegister, .trap: return nil
                default: if last { return nil }
                }
                if last && effect.kind != .return && effect.kind != .branch { return nil }
            }
            guard calls.count == 1, let call = calls.first else { return nil }
            links.append(Link(body: body, call: call))
            if body.address(call) == inner { return links }
            guard let following = body.instructions[call].effect?.target else { return nil }
            next = following
        }
        return nil
    }
}
