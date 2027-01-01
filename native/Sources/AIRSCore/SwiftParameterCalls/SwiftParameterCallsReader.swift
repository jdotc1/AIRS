/// Reads the calls through parameters of a Swift image: the slot call reading first, then
/// `swift-parameter-calls-v1` on what it found.
public struct SwiftParameterCallsReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8], progress: ((SwiftReadProgress) -> Void)? = nil) throws -> SwiftParameterCalls {
        var building = try SwiftSlotCallsReader().readyBuilding(image, progress: progress, part: nil)
        var table = SPTable(reading: try SPReading(&building, progress: progress))
        return try table.document()
    }
}

/// A direct call of a function: a `B`, `BL` or conditional branch in a code word that leads to its start.
struct SPDirect {
    let at: UInt64
    /// The number of the function that holds the branch; nil when none does.
    let holder: Int?
    let form: String
}

/// One way into the place in front of a direct call, with the registers that it brings to it.
private struct SPWay {
    let block: Int
    let chain: [Int]
    /// The blocks of the ways that it took the place of, in the order in which they run.
    let behind: [Int]
    /// The addresses of the last words of `block` and of those of `behind`.
    let last: UInt64
    let then: [UInt64]
    var state: SCPassing
    var tried = false
    /// The ways behind it; nil when the place further back is refused.
    var next: [Int]?

    static func precedes(_ first: SPWay, _ second: SPWay) -> Bool {
        first.last != second.last ? first.last < second.last : first.then.lexicographicallyPrecedes(second.then)
    }
}

/// The finished slot call reading, and the direct calls of its functions as §3 reads them.
struct SPReading {
    var building: SCBuilding
    var flow: SCFlow
    let program: SDProgram
    /// The functions with another entry (P §3).
    let entered: Set<Int>
    let strict: Set<Int>
    let graphs: [SCGraph]
    /// The sites of each function.
    let sites: [[SCSite]]
    /// x0 to x7 before each direct branch to a function start, by the address of the branch.
    let passing: [UInt64: SCPassing]
    /// The addresses behind a function's start that a word of the data leads to, ascending.
    private let wordsInto: [UInt64]

    private var directs: [Int: [SPDirect]] = [:]
    private var ways: [SPWay] = []
    /// The ways into the place in front of each direct call that was asked; nil when it is refused.
    private var roots: [UInt64: [Int]?] = [:]
    /// The function whose states `flow` holds.
    private var held: Int?

    init(_ building: inout SCBuilding, progress: ((SwiftReadProgress) -> Void)?) throws {
        let prepared = try building.prepare()
        let ground = prepared.ground
        var flow = prepared.flow
        let starts = Set(ground.program.starts)
        flow.passingTargets = starts
        var reads: [SCRead] = []
        for index in ground.program.starts.indices {
            progress?(.init(step: "functions", done: index + 1, total: ground.program.starts.count))
            reads.append(try building.read(index, strict: false, ground, &flow))
        }
        var strict = Set<Int>()
        building.result.calls = try building.settle(&reads, &strict, ground, &flow, wanted: nil)
        try building.countOutside(ground.program, end: ground.end, data: ground.data)
        building.finish()
        // P refuses an image whose document is over a limit, and so does this model.
        var strings = 0, items = 0
        building.result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= SMBudget.items && strings <= SMBudget.strings)
        // The registers before the direct calls stay out of the flow that §5.5 copies.
        let passing = flow.passing
        flow.passing = [:]
        flow.passingTargets = []
        try building.stateWays(reads, strict, ground, prepared.pointers, flow)
        flow.passingTargets = starts
        flow.keepsStates = true
        flow.program.asked = SDAsked()
        // How a call is signed is P's to say.
        flow.readsSigned = false
        wordsInto = building.entriesReadable ? try building.wordsInto(ground.program, ground, prepared.pointers) : []
        self.passing = passing
        self.flow = flow
        self.strict = strict
        program = ground.program
        entered = building.enteredFunctions
        graphs = reads.map(\.uses.graph)
        sites = reads.map(\.sites)
        self.building = building
    }

    func start(_ function: Int) -> UInt64 { program.starts[function] }

    func isRead(_ function: Int) -> Bool { !entered.contains(function) }

    func known(_ term: Int32) -> Bool { SPTerms.isKnown(term, flow) }

    /// The direct calls of a function, ascending by address.
    mutating func calls(of function: Int) throws -> [SPDirect] {
        if let known = directs[function] { return known }
        let branches = building.branchesTo[start(function)] ?? []
        try building.resolver.work.add(values: 1 + branches.count)
        let found = try branches.sorted { $0.at < $1.at }.map { branch in
            let word = try building.image.word(branch.at)
            let form = word & 0xfc00_0000 == 0x9400_0000 ? "bl" : word & 0xfc00_0000 == 0x1400_0000 ? "b" : "conditional"
            return SPDirect(at: branch.at, holder: branch.holder, form: form)
        }
        directs[function] = found
        return found
    }

    // MARK: §3, way by way

    /// The registers that a direct call of a read function is reached with: those before the branch, or when one
    /// of `registers` is not known there, those of each way. Ways that lack a register are looked at from further
    /// back, for each register in turn.
    mutating func states(_ call: SPDirect, _ holder: Int, _ registers: [Int]) throws -> [SCPassing] {
        let before = passing[call.at] ?? SCPassing()
        try building.resolver.work.add(values: 1)
        if registers.allSatisfy({ known(before.terms[$0]) }) { return [before] }
        guard var current = try first(call.at, holder) else { return [before] }
        var stuck = Set<Int>()
        for register in registers {
            while true {
                try building.resolver.work.add(values: current.count)
                let lacking = current.filter { !stuck.contains($0) && !known(ways[$0].state.terms[register]) }
                    .sorted { SPWay.precedes(ways[$0], ways[$1]) }
                if lacking.isEmpty { break }
                for way in lacking {
                    guard let next = try behind(way, call.at, holder), current.count - 1 + next.count <= 16,
                          let position = current.firstIndex(of: way) else { stuck.insert(way); continue }
                    current.remove(at: position)
                    current += next
                }
            }
        }
        return current.map { ways[$0].state }
    }

    /// The ways into the place in front of the call, by P §5.5.
    private mutating func first(_ at: UInt64, _ holder: Int) throws -> [Int]? {
        if let known = roots[at] { return known }
        var found: [Int]?
        if building.entriesReadable && !isEntered(holder), let position = program.body(holder).index(of: at) {
            let graph = graphs[holder]
            try building.resolver.work.add(values: SCMeeting.cost(graph))
            if let meeting = SCMeeting(graph, from: graph.block(at: position), before: []) {
                found = try add(meeting, behind: [], at, holder)
            }
        }
        roots.updateValue(found, forKey: at)
        return found
    }

    private mutating func behind(_ way: Int, _ at: UInt64, _ holder: Int) throws -> [Int]? {
        if ways[way].tried { return ways[way].next }
        let graph = graphs[holder]
        try building.resolver.work.add(values: SCMeeting.cost(graph))
        var found: [Int]?
        if let meeting = SCMeeting(graph, from: ways[way].block, before: ways[way].chain) {
            found = try add(meeting, behind: [ways[way].block] + ways[way].behind, at, holder)
        }
        ways[way].tried = true
        ways[way].next = found
        return found
    }

    /// Whether a word of the data leads behind the start of the function.
    private func isEntered(_ function: Int) -> Bool {
        var low = 0, high = wordsInto.count
        while low < high {
            let middle = (low + high) / 2
            if wordsInto[middle] <= start(function) { low = middle + 1 } else { high = middle }
        }
        guard low < wordsInto.count else { return false }
        return function + 1 >= program.starts.count || wordsInto[low] < start(function + 1)
    }

    private mutating func add(_ meeting: SCMeeting, behind: [Int], _ at: UInt64, _ holder: Int) throws -> [Int] {
        let graph = graphs[holder]
        func last(_ block: Int) -> UInt64 { program.body(holder).address(graph.end(of: block) - 1) }
        if held != holder {
            try Task.checkCancellation()
            _ = try flow.function(holder, strict: strict.contains(holder), &building.resolver)
            held = holder
        }
        var found: [Int] = []
        for block in meeting.ways {
            flow.passing[at] = nil
            _ = try flow.site(at: at, from: block, through: meeting.chain, &building.resolver)
            let way = SPWay(block: block, chain: meeting.chain, behind: behind, last: last(block),
                            then: behind.map(last), state: flow.passing[at] ?? SCPassing())
            found.append(ways.count)
            ways.append(way)
        }
        return found
    }

    // MARK: Readings

    /// §3: what a direct call passes in x`target`, and with `context` the context that goes with each value (§4).
    mutating func passes(_ call: SPDirect, _ target: Int, context: Int?) throws -> [SPPass] {
        guard let holder = call.holder else { return [SPPass(value: .unknown(.noFunction), from: .none)] }
        if !isRead(holder) { return [SPPass(value: .unknown(.otherEntry), from: .none)] }
        let registers = context.map { [target, $0] } ?? [target]
        let states = try states(call, holder, registers)
        let terms = SPTerms(building: building)
        var found = Set<SPPass>()
        for state in states {
            let marked = state.marked & 1 << UInt8(target) != 0
            if let context {
                for pass in terms.pairs(state.terms[target], marked: marked, state.terms[context], start(holder), flow) {
                    found.insert(pass)
                }
            } else {
                for value in terms.values(state.terms[target], marked: marked, start(holder), flow) {
                    found.insert(SPPass(value: value, from: .none))
                }
            }
            try building.resolver.work.add(values: 1)
        }
        try building.resolver.work.add(values: found.count)
        return found.sorted(by: SPPass.precedes)
    }

    /// §4: what a direct call has for x`register`, read as a context.
    mutating func contexts(_ call: SPDirect, _ register: Int) throws -> [SPFrom] {
        guard let holder = call.holder, isRead(holder) else { return [SPFrom(kind: .unknown)] }
        let states = try states(call, holder, [register])
        let terms = SPTerms(building: building)
        var found = Set<SPFrom>()
        for state in states {
            for from in terms.froms(state.terms[register], flow) { found.insert(from) }
        }
        try building.resolver.work.add(values: 1 + found.count)
        return Array(found)
    }
}
