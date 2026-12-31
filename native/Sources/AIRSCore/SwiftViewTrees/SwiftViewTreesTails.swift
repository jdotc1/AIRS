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
