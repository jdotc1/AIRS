/// What a call of a function of the image does not keep (contract 8.5): the static data contract's rule for one
/// function (its 4.3), along the functions that it ends into by `B`. The compiler's outliner makes functions that
/// do not keep the calling convention, and those are straight.
struct SwiftViewTreeLosses {
    struct Loss: Equatable {
        /// The registers of x19 to x28 that are lost, one bit each.
        var registers: UInt32 = 0
        /// Whether the call can write the frame of its caller without being given an address in it.
        var frame = false
    }

    private static let all: UInt32 = 0x1ff8_0000

    private let program: SDProgram
    private var byCallee: [Int: Loss] = [:]
    private var byBody: [Int: Loss] = [:]

    init(program: SDProgram) { self.program = program }

    /// The loss of a call of the function `index`.
    mutating func of(_ index: Int, _ work: inout SMWork) throws -> Loss {
        if let known = byCallee[index] { return known }
        var loss = Loss()
        var next: Int? = index
        var seen = Set<Int>()
        // Behind a function with another branch only a refused word counts.
        var straight = true
        while let current = next, seen.insert(current).inserted {
            let body = program.body(current)
            try work.add(1)
            if straight {
                let own = try own(current, &work)
                loss.registers |= own.registers
                loss.frame = loss.frame || own.frame
            }
            if body.holdsRefusedWord { loss = Loss(registers: Self.all, frame: true) }
            guard let last = body.instructions.last, !last.isData, last.effect?.kind == .branch,
                  let target = last.effect?.target else { break }
            straight = straight && body.instructions.dropLast().allSatisfy {
                switch $0.isData ? nil : $0.effect?.kind {
                case .branch, .branchIf, .branchRegister, .return, .trap: false
                default: true
                }
            }
            next = program.function(at: target)
        }
        byCallee[index] = loss
        return loss
    }

    private mutating func own(_ index: Int, _ work: inout SMWork) throws -> Loss {
        if let known = byBody[index] { return known }
        let found = try SDAddressFlow.lostRegisters(program, index, &work)
        let loss = Loss(registers: found.registers, frame: found.slots)
        byBody[index] = loss
        return loss
    }
}
