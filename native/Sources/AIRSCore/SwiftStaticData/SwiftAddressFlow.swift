/// Address flow `swift-address-flow-v11`: the values that registers and stack slots hold (contract §4).

/// A known value, or nothing known. `bits` is an address (for `size` the one the four bytes are read at), a
/// stack offset, a register number, a number, or
/// for `bound`, `result` and `either` the position in a table of distinct ones.
struct SDValue: Equatable, Sendable {
    enum Tag: UInt8, Sendable {
        case unknown, page, address, stack, entry, word, name, length, type, constant, bound, result, size, signed,
            large, either,
            /// An address of the frame without its number: it is at or above `low` (§4.2, kept frame addresses).
            frame,
            /// What `swift_allocObject` gave for the metadata at `bits`; only where `boxAllocators` are named.
            box,
            /// Only in the walk of an instantiation function (§5.9): the content of the cache, what
            /// `swift_getWitnessTable` gave, what another call gave, the new table, a row that a call gives, and an
            /// address that an instruction signed. `bits` of the last three is a position in a table.
            cached, getterResult, called, newTable, filledRow, authed
    }
    var tag: Tag
    var bits: UInt64

    static let unknown = SDValue(tag: .unknown, bits: 0)
    static let frame = SDValue(tag: .frame, bits: 0)

    var isFrame: Bool { tag == .stack || tag == .frame }
    /// The number of a frame address that has one.
    var number: Int64 { tag == .stack ? Int64(bitPattern: bits) : .max }
}

/// The registers that hold the name and the length of a lookup that a stub leads to.
struct SDStubArguments: Equatable, Sendable { let name, length: Int }

/// Where a stub that hands type layouts to the runtime has them (contract §4.5).
enum SDLayoutArguments: Sendable {
    case registers(ClosedRange<Int>)
    /// The array at x3; x2 states how many, or with `low` its low 16 bits do.
    case array(low: Bool)
}

/// What a pointer slot resolves to, a symbol, plus `offset`.
private struct SDBound: Hashable { let slot, offset: UInt64 }

/// What a call of a function left in x0: the function and the addresses that x0 to x7 held.
private struct SDResult: Hashable {
    let target: Int
    var mask: UInt8 = 0
    var addresses = InlineArray<8, UInt64>(repeating: 0)

    func address(_ register: Int) -> UInt64? { mask >> UInt8(register) & 1 != 0 ? addresses[register] : nil }

    static func == (a: SDResult, b: SDResult) -> Bool {
        a.target == b.target && a.mask == b.mask && (0..<8).allSatisfy { a.addresses[$0] == b.addresses[$0] }
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(target)
        hasher.combine(mask)
        for register in 0..<8 { hasher.combine(addresses[register]) }
    }
}

/// Distinct values, each known by its position, so that a state holds a number for one.
private struct SDTable<Element: Hashable> {
    private(set) var values: [Element] = []
    private var positions: [Element: Int] = [:]

    mutating func position(_ element: Element) -> UInt64 {
        if let known = positions[element] { return UInt64(known) }
        positions[element] = values.count
        values.append(element)
        return UInt64(values.count - 1)
    }
}

/// One function, decoded.
struct SDBody {
    struct Instruction {
        let word: UInt32
        /// nil for a data word and for a word that the table refuses.
        let effect: ARM64Effect?
        let isData: Bool
    }

    let start: UInt64
    let instructions: [Instruction]

    init(start: UInt64, count: Int, word: (Int) -> UInt32, isData: (Int) -> Bool) {
        self.start = start
        instructions = (0..<count).map { index in
            let value = word(index), data = isData(index)
            let effect = data ? nil : Self.effect(value, at: start &+ UInt64(index) &* 4)
            return Instruction(word: value, effect: effect, isData: data)
        }
    }

    /// What a word at `address` changes, by the table that the flows read; nil for a word that it refuses.
    static func effect(_ word: UInt32, at address: UInt64) -> ARM64Effect? {
        authenticated(word) ?? pointerSigning(word) ?? ARM64Effect.decode(word, at: address)
    }

    /// PACIA to AUTDZB, XPACI and XPACD: the effects table refuses them, the flow only loses the register.
    private static func pointerSigning(_ word: UInt32) -> ARM64Effect? {
        guard word >> 16 == 0xdac1, word >> 10 & 63 <= 17 else { return nil }
        return ARM64Effect(kind: .compute, writes: (1 << (word & 31)) & 0x7fff_ffff)
    }

    /// BLRAA to BRABZ, RETAA and RETAB, which the effects table refuses: they count as BLR, BR and RET.
    private static func authenticated(_ word: UInt32) -> ARM64Effect? {
        if word == 0xd65f_0bff || word == 0xd65f_0fff { return ARM64Effect(kind: .return) }
        let register = UInt8(word >> 5 & 31)
        switch word & 0xffff_fc00 {
        case 0xd73f_0800, 0xd73f_0c00: return ARM64Effect(kind: .callRegister, writes: 1 << 30, rn: register)
        case 0xd71f_0800, 0xd71f_0c00: return ARM64Effect(kind: .branchRegister, rn: register)
        default: break
        }
        switch word & 0xffff_fc1f {
        case 0xd63f_081f, 0xd63f_0c1f: return ARM64Effect(kind: .callRegister, writes: 1 << 30, rn: register)
        case 0xd61f_081f, 0xd61f_0c1f: return ARM64Effect(kind: .branchRegister, rn: register)
        default: return nil
        }
    }

    func address(_ index: Int) -> UInt64 { start &+ UInt64(index) &* 4 }

    func index(of address: UInt64) -> Int? {
        let delta = address &- start
        return delta % 4 == 0 && delta / 4 < UInt64(instructions.count) ? Int(delta / 4) : nil
    }
}

/// §7.1: the functions whose flow asked for a call that loses less with the assumption.
final class SDAsked {
    var functions = Set<Int>()
    /// The function whose flow runs.
    var running = 0
    /// A limit was met in what is made for the assumption alone.
    var limited = false

    var differs: Bool { !functions.isEmpty && !limited }
}

/// What the flow reads: the functions and the lookup stubs.
struct SDProgram {
    /// Function starts, ascending.
    let starts: [UInt64]
    let body: (Int) -> SDBody
    let stubs: [UInt64: SDStubArguments]
    /// The symbol that each import stub leads to.
    var stubNames: [UInt64: String] = [:]
    /// The stubs that allocate with the metadata in x0.
    var allocators = Set<UInt64>()
    /// For the view trees: the stubs whose calls are kept in `SDCode.watched`, and those of `swift_allocObject`,
    /// whose result is then `box`. Both are empty for every other reader.
    var watched = Set<UInt64>()
    /// Whether the watched calls inside the functions that the flow goes through are kept in `SDCode.placed`.
    var watchesPlaces = false
    var boxAllocators = Set<UInt64>()
    /// The stubs that initialize the static object in x1.
    var initializers = Set<UInt64>()
    var layouts: [UInt64: SDLayoutArguments] = [:]
    /// The stubs that start a task with the async function pointer in x3, and those that allocate the
    /// context of a task, of the size in x0.
    var taskStarts = Set<UInt64>()
    var taskAllocations = Set<UInt64>()
    /// The pointer slots that resolve to a symbol.
    var symbols: [UInt64: String] = [:]
    /// What each pointer slot that resolves in the image resolves to.
    var slotTargets: [UInt64: UInt64] = [:]
    let returnGivers = SDReturnGivers()
    let outsideEntries = SDOutsideEntries()
    private let callLosses = SDCallLosses()
    /// §7.1: whether a call loses only what it loses with the assumption, and what the flow asked for.
    var assuming = false
    var asked = SDAsked()
    /// The tables that a flow before this one read: they end one another here, too (§4.4).
    var knownTables = Set<UInt64>()
    /// Where the last function ends, when that is known.
    var end: UInt64?
    /// The little-endian number of so many bytes at an address, nil where nothing is mapped (§4.4).
    var number: (UInt64, Int) -> UInt64? = { _, _ in nil }
    /// The stubs that lead to the initializer of a `String` from a literal, and where the strings are (§2).
    var literalUses = false
    var literalStubs = Set<UInt64>()
    /// The pointer slot of the selector of each selector stub, by the start of the stub (§5.16).
    var selectorStubs: [UInt64: UInt64] = [:]
    var strings: Range<UInt64> = 0..<0

    /// What a call of the function `index` does not keep (§4.3, rule 2), remembered for every flow of the image.
    func losses(_ index: Int, _ work: inout SMWork) throws -> SDCallLosses.Loss {
        let found = try callLosses.of(index, self, &work)
        guard let assumed = found.assumed else {
            if assuming { throw SwiftMetadataRefusal(code: "workLimit") }
            asked.limited = true
            return found.strict
        }
        if assumed != found.strict { asked.functions.insert(asked.running) }
        return assuming ? assumed : found.strict
    }

    /// The same for the view trees (their 8.5), where a refused word loses also what its function stores, and a
    /// call that can write through x29 loses the frame.
    func viewLosses(_ index: Int, _ work: inout SMWork) throws -> SDCallLosses.Loss {
        var loss = try losses(index, &work)
        if loss.refused { loss.registers = SDCallLosses.registers }
        if loss.throughFrame { loss.frame = true }
        return loss
    }

    /// The body of the function `index` when the flow goes through it (§4.3, rule 1), remembered in the same way.
    func short(_ index: Int, _ work: inout SMWork) throws -> SDBody? {
        try callLosses.short(index, self) { try work.add($0) }
    }

    /// The same for a flow that asked before, with its work.
    func short(_ index: Int) -> SDBody? { callLosses.short(index, self) { _ in } }

    /// The words of a function, which is not decoded for this.
    func wordCount(_ index: Int) -> Int {
        let next = index + 1 < starts.count ? starts[index + 1] : end ?? starts[index]
        return Int(clamping: (next &- starts[index]) / 4)
    }

    func function(at address: UInt64) -> Int? {
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] < address { low = middle + 1 } else { high = middle }
        }
        return low < starts.count && starts[low] == address ? low : nil
    }

    /// The instruction at `address`, in the function that holds it.
    func instruction(at address: UInt64) -> SDBody.Instruction? {
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] <= address { low = middle + 1 } else { high = middle }
        }
        guard low > 0 else { return nil }
        let body = body(low - 1)
        return body.index(of: address).map { body.instructions[$0] }
    }
}

/// The words behind the start of each function that are entered: by a direct branch of another function, or by a
/// `BL` of any function, its own included. Found once.
final class SDOutsideEntries {
    var found: [Int: Set<Int>]?
}

extension SDProgram {
    /// The positions in the function at `index` to which a `B` or conditional branch of another or a `BL` of any
    /// leads, its start left out.
    func enteredFromOutside(_ index: Int, _ work: inout SMWork) throws -> Set<Int> {
        if let found = outsideEntries.found { return found[index] ?? [] }
        var found: [Int: Set<Int>] = [:]
        for from in starts.indices {
            let body = body(from)
            try work.add(body.instructions.count)
            for instruction in body.instructions {
                guard let effect = instruction.effect,
                      effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
                      let target = effect.target, effect.kind == .call || body.index(of: target) == nil,
                      let other = number(holding: target) else { continue }
                let into = self.body(other)
                if let at = into.index(of: target), at > 0 {
                    found[other, default: []].insert(at)
                }
            }
        }
        outsideEntries.found = found
        return found[index] ?? []
    }
}

struct SDAddressFlow {
    private struct Slot: Equatable { let offset: Int64; let value: SDValue }

    private struct State {
        /// x0 to x30, then the stack pointer.
        var registers = InlineArray<32, SDValue>(repeating: .unknown)
        /// By offset. A slot that is not here holds nothing known.
        var slots: [Slot] = []
        /// The largest number stands for none.
        var low = Int64.max
        /// `low` below every slot.
        static let below = Int64.min / 2

        static var entry: State {
            var state = State()
            for register in 0..<8 { state.registers[register] = SDValue(tag: .entry, bits: UInt64(register)) }
            state.registers[31] = SDValue(tag: .stack, bits: 0)
            return state
        }

        mutating func forgetAll() {
            registers = InlineArray<32, SDValue>(repeating: .unknown)
            slots.removeAll()
        }

        mutating func forgetSlotsAboveLow() {
            if low != .max { slots.removeAll { $0.offset > low &- 8 } }
        }

        /// A value that may be a frame address moves by `bytes`.
        mutating func lower(_ bytes: Int64) {
            if bytes < 0, low != .max, low != Self.below { low &+= bytes }
        }

        /// Keeps what both states say, and an address of the frame that they do not both hold without its
        /// number (§4.2). True when this state changed.
        mutating func meet(_ other: State) -> Bool {
            var changed = false
            var lowest = other.low
            for register in 0..<32 where registers[register] != other.registers[register] {
                let mine = registers[register], theirs = other.registers[register]
                if mine.isFrame || theirs.isFrame {
                    lowest = min(lowest, mine.number, theirs.number)
                    if mine != .frame { registers[register] = .frame; changed = true }
                } else if mine.tag != .unknown {
                    registers[register] = .unknown
                    changed = true
                }
            }
            if !slots.isEmpty || !other.slots.isEmpty {
                var kept: [Slot] = []
                var here = 0, there = 0
                while here < slots.count || there < other.slots.count {
                    let first = here < slots.count ? slots[here].offset : .max
                    let second = there < other.slots.count ? other.slots[there].offset : .max
                    let offset = min(first, second)
                    var mine = SDValue.unknown, theirs = SDValue.unknown
                    if here < slots.count, first == offset { mine = slots[here].value; here += 1 }
                    if there < other.slots.count, second == offset { theirs = other.slots[there].value; there += 1 }
                    if mine == theirs {
                        kept.append(Slot(offset: offset, value: mine))
                    } else if mine.isFrame || theirs.isFrame {
                        lowest = min(lowest, mine.number, theirs.number)
                        kept.append(Slot(offset: offset, value: .frame))
                        if mine != .frame { changed = true }
                    } else if mine.tag != .unknown {
                        changed = true
                    }
                }
                slots = kept
            }
            if lowest < low { low = lowest; changed = true }
            return changed
        }

        /// The meet at a block, along an edge that leads back when `back`: `low` that falls there a third
        /// time goes below every slot.
        mutating func meet(_ other: State, back: Bool, falls: inout Int) -> Bool {
            let before = low
            let changed = meet(other)
            if back, before != .max, low < before, low != Self.below {
                falls += 1
                if falls >= 3 { low = Self.below }
            }
            return changed
        }

        func slot(_ offset: Int64) -> SDValue {
            var low = 0, high = slots.count
            while low < high {
                let middle = (low + high) / 2
                if slots[middle].offset < offset { low = middle + 1 } else { high = middle }
            }
            return low < slots.count && slots[low].offset == offset ? slots[low].value : .unknown
        }

        mutating func forget(from offset: Int64, bytes: Int) {
            slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
        }

        mutating func keep(_ value: SDValue, at offset: Int64) {
            if value.tag == .unknown { return }
            let position = slots.firstIndex { $0.offset > offset } ?? slots.count
            slots.insert(Slot(offset: offset, value: value), at: position)
        }
    }

    /// The results of one instruction, at most four transferred registers and a base.
    private struct Results {
        var count = 0
        var registers = InlineArray<5, Int>(repeating: 0)
        var values = InlineArray<5, SDValue>(repeating: .unknown)

        mutating func add(_ register: Int, _ value: SDValue) {
            registers[count] = register
            values[count] = value
            count += 1
        }
    }

    /// A call of the start of a function, with what x0 to x7 held.
    private struct Call {
        let caller: Int, target: Int
        let site: UInt64
        let arguments: InlineArray<8, SDValue>
    }

    /// One walk that initializes the object at `object` with a result in x0.
    private struct Initialization: Hashable { let object, result: UInt64 }

    private let program: SDProgram
    private var bounds = SDTable<SDBound>()
    private var results = SDTable<SDResult>()
    /// The sets of addresses of `either`, each ascending.
    private var choices = SDTable<[UInt64]>()
    private var initializations = Set<Initialization>()
    private var calls: [Call] = []
    /// The calls that one path into a shared block makes (§4.5): they give lookups and nothing else.
    private var pathCalls: [Call] = []
    /// A block is gone through for one path only: its calls go to `pathCalls` and no other fact is kept.
    private var onePath = false
    /// The most blocks that pass on to a block whose paths are looked at one by one.
    private static let pathLimit = 8
    /// Bit c * 8 + r: the function has the role (c, r).
    private var roles: [Int: UInt64] = [:]
    /// Bit r: the function allocates with the metadata in r.
    private var allocationRoles: [Int: UInt8] = [:]
    private var current = 0
    /// Where the direct branches of the current function lead, built when a table branch first needs it.
    private var targets: Set<Int>?
    /// Only the last walk over each block records facts.
    private var records = false
    /// A walk looks for the tables that are read, and records nothing.
    private var seeking = false
    private var seen: [Seen] = []
    /// The addresses of the tables that any function reads, as far as known, ascending.
    private var readTables: [UInt64] = []
    /// What the functions have read in this run, and each table without a count with the next one used.
    private var tablesSeen = Set<UInt64>()
    private var ends: [UInt64: UInt64] = [:]
    /// A walk collects the uses it would record, and records nothing.
    private var probing = false
    private var probed: [SDCode.Use] = []
    /// The targets of the pointer slots, ascending.
    private lazy var held: [UInt64] = program.slotTargets.values.sorted()
    private var code = SDCode()

    /// A table that a walk reads, with the `ADD` of its `BR` and the register of its anchor.
    private struct Seen: Hashable {
        let table: SDCode.TableBranch
        let add, anchorRegister: Int
        let load, baseRegister: Int
    }

    /// Where the entries of the tables lead (§4.4).
    private struct Ways: Equatable {
        /// By the position of the `BR` of a table with a known count: the words it passes its state on to.
        var passed: [Int: Set<Int>] = [:]
        /// The words that the entries of a table without a count lead to: entries with nothing known.
        var entered = Set<Int>()
        /// Every word that an entry leads to, where a block begins.
        var begun = Set<Int>()
    }

    /// The blocks of one reading of a function and the states they start with (§4.4).
    private struct Reading {
        var starts: [Int] = []
        var states: [State?] = []
        /// For the blocks that hold a call by name: the state that each block last passed on to them; nil when
        /// more than `pathLimit` do.
        var paths = [Int: [Int: State]?]()
    }

    private init(_ program: SDProgram) { self.program = program }

    static func read(_ program: SDProgram, _ work: inout SMWork) throws -> SDCode {
        var known = program.knownTables
        while true {
            var flow = SDAddressFlow(program)
            flow.readTables = known.sorted()
            for index in program.starts.indices {
                try Task.checkCancellation()
                try flow.function(index, &work)
            }
            // §4.4: a table without a count ends before the next table that any function reads. All is read
            // again when a table that was found since ends one of them sooner.
            known.formUnion(flow.tablesSeen)
            let addresses = known.sorted()
            try work.add(flow.ends.count)
            if flow.ends.allSatisfy({ Self.next(addresses, after: $0.key) == $0.value }) {
                try flow.spreadRoles(&work)
                flow.code.knownTables = known
                flow.code.differs = program.asked.differs
                return flow.code
            }
        }
    }

    /// The first of the ascending `addresses` above `table`, or the largest number.
    private static func next(_ addresses: [UInt64], after table: UInt64) -> UInt64 {
        var low = 0, high = addresses.count
        while low < high {
            let middle = (low + high) / 2
            if addresses[middle] <= table { low = middle + 1 } else { high = middle }
        }
        return low < addresses.count ? addresses[low] : .max
    }

    // MARK: One function and the order of its blocks

    private mutating func function(_ index: Int, _ work: inout SMWork) throws {
        let body = program.body(index)
        current = index
        program.asked.running = index
        targets = nil
        code.functions += 1
        code.words += body.instructions.count
        for instruction in body.instructions {
            if instruction.isData { code.data += 1 } else if instruction.effect == nil { code.refused += 1 }
        }
        try work.add(body.instructions.count)
        let count = body.instructions.count
        if count == 0 { return }

        var jumps = false, tables = false
        for instruction in body.instructions where !instruction.isData && instruction.effect?.kind == .branchRegister {
            jumps = true
            if instruction.word & 0xffff_fc1f == 0xd61f_0000 { tables = true }
        }
        var found: [Seen] = []
        var known = Set<Seen>()
        var ways = Ways()
        var uncounted = Set<Int>()
        var reading = Reading()
        // §4.4: the tables are looked for first with what unreached blocks bring held back, then with all of
        // it passed on. Each is repeated until the entries of the tables found give no new way.
        if tables {
            for holdingBack in [true, false] {
                var settled = false
                while !settled {
                    try Task.checkCancellation()
                    reading = try read(body, ways, seeded: !holdingBack, holdingBack: holdingBack, &work)
                    seeking = true
                    seen = []
                    for at in 0..<(reading.starts.count - 1) {
                        let range = reading.starts[at]..<reading.starts[at + 1]
                        guard body.instructions[range.upperBound - 1].effect?.kind == .branchRegister else { continue }
                        var state = reading.states[at]!
                        try walk(body, range, &state, &work)
                    }
                    seeking = false
                    for table in seen {
                        tablesSeen.insert(table.table.table)
                        if table.table.entries == nil, let at = body.index(of: table.table.branch) { uncounted.insert(at) }
                        if known.insert(table).inserted { found.append(table) }
                    }
                    let next = try entries(body, found, uncounted: uncounted, &work)
                    settled = next == ways
                    ways = next
                }
            }
        }
        // The last reading again, with every way that was found.
        reading = try read(body, ways, seeded: true, holdingBack: false, &work)
        let starts = reading.starts, states = reading.states, paths = reading.paths
        let blocks = starts.count - 1
        if jumps, try goesAnywhere(body, reading, &work) {
            // Every word is a block of its own, which starts with nothing known and passes nothing on.
            records = true
            for position in 0..<count {
                var state = State()
                try walk(body, position..<(position + 1), &state, &work)
            }
            records = false
            // A table that an earlier reading saw stays a row without a count.
            records = true
            for seen in found {
                let table = seen.table
                use(table.table, .table, body.address(seen.load), seen.baseRegister)
                try work.add(32)
                code.tables.insert(.init(
                    table: table.table, branch: table.branch, anchor: table.anchor, width: table.width,
                    signed: table.signed, shift: table.shift, entries: nil, clamped: false,
                    function: table.function, functionEnd: table.functionEnd, lost: true))
            }
            records = false
            return
        }
        records = true
        for at in 0..<blocks {
            var state = states[at]!
            try walk(body, starts[at]..<starts[at + 1], &state, &work)
        }
        records = false
        onePath = true
        for at in paths.keys.sorted() {
            guard let held = paths[at] ?? nil, held.count > 1 else { continue }
            for pred in held.keys.sorted() {
                var state = held[pred]!
                try walk(body, starts[at]..<starts[at + 1], &state, &work)
            }
        }
        onePath = false
    }

    /// One reading of the blocks, to its end, along the ways that the entries of the tables give. `seeded`
    /// gives the words behind a table without a count a state with nothing known at the start.
    private mutating func read(_ body: SDBody, _ ways: Ways, seeded: Bool, holdingBack: Bool,
                               _ work: inout SMWork) throws -> Reading {
        let count = body.instructions.count
        var leader = [Bool](repeating: false, count: count + 1)
        leader[0] = true
        for (position, instruction) in body.instructions.enumerated() {
            if instruction.isData { leader[position + 1] = true; continue }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .branch, .branchIf:
                leader[position + 1] = true
                if let target = effect.target, let at = body.index(of: target) { leader[at] = true }
            case .branchRegister, .return, .trap: leader[position + 1] = true
            default: break
            }
        }
        // §4.4: and at a word entered another way, nothing is known.
        let outside = try program.enteredFromOutside(current, &work)
        for at in ways.begun { leader[at] = true }
        for at in outside { leader[at] = true }
        var starts: [Int] = []
        var block = [Int](repeating: 0, count: count)
        for position in 0..<count {
            if leader[position] { starts.append(position) }
            block[position] = starts.count - 1
        }
        let blocks = starts.count
        if blocks > 1 << 20 { try work.add(1 << 31) }
        starts.append(count)

        var states = [State?](repeating: nil, count: blocks)
        var pending = [UInt64](repeating: 0, count: (blocks + 63) / 64)
        var first = 0
        func mark(_ at: Int) {
            pending[at / 64] |= 1 << UInt64(at % 64)
            first = min(first, at / 64)
        }
        states[0] = .entry
        mark(0)
        if seeded {
            for position in ways.entered {
                let at = block[position]
                if at == 0 { _ = states[0]!.meet(State()) } else { states[at] = State() }
                mark(at)
            }
        }
        var frozen = [Bool](repeating: false, count: blocks)
        var fresh = [0]
        for position in outside.sorted() {
            let at = block[position]
            if states[at] == nil { fresh.append(at) }
            states[at] = State()
            mark(at)
        }
        var unreached = 1
        var falls = [Int: Int]()
        var paths = [Int: [Int: State]?]()
        for at in 0..<blocks where Self.callsByName(body, starts[at]..<starts[at + 1]) { paths[at] = .some([:]) }
        while true {
            while first < pending.count {
                if pending[first] == 0 { first += 1; continue }
                let at = first * 64 + pending[first].trailingZeroBitCount
                pending[first] &= pending[first] - 1
                var state = states[at]!
                try walk(body, starts[at]..<starts[at + 1], &state, &work)
                var after = successors(body, starts[at + 1] - 1)
                if let targets = ways.passed[starts[at + 1] - 1] { after = targets.sorted() }
                for next in after {
                    let to = block[next]
                    if let held = paths[to] ?? nil {
                        try work.add(32 + state.slots.count)
                        if held[at] == nil && held.count == Self.pathLimit {
                            paths.updateValue(nil, forKey: to)
                        } else {
                            paths[to]!![at] = state
                        }
                    }
                    if holdingBack && frozen[to] { continue }
                    try work.add(32 + state.slots.count)
                    if states[to] == nil {
                        states[to] = state
                        fresh.append(to)
                        mark(to)
                    } else if states[to]!.meet(state, back: to <= at, falls: &falls[to, default: 0]) {
                        mark(to)
                    }
                }
            }
            while unreached < blocks, states[unreached] != nil { unreached += 1 }
            if unreached == blocks { break }
            try work.add(32 + fresh.count)
            for at in fresh { frozen[at] = true }
            fresh = [unreached]
            states[unreached] = State()
            mark(unreached)
        }
        return Reading(starts: starts, states: states, paths: paths)
    }

    /// Where the entries of the tables lead inside the function (§4.4). When the number of entries is not known,
    /// they end before the next table that any function reads and before the first entry that leads out of
    /// the function.
    private mutating func entries(_ body: SDBody, _ found: [Seen], uncounted: Set<Int>,
                                  _ work: inout SMWork) throws -> Ways {
        var result = Ways()
        var addresses = Set(found.map(\.table.table))
        addresses.formUnion(readTables)
        let sorted = addresses.sorted()
        for seen in found {
            let branch = seen.table
            guard let position = body.index(of: branch.branch) else { continue }
            let width = UInt64(branch.width)
            var count = 4096
            if let known = branch.entries {
                count = min(max(known, 0), 4096)
            } else {
                let next = Self.next(sorted, after: branch.table)
                ends[branch.table] = next
                if next != .max { count = Int(min((next - branch.table) / width, 4096)) }
            }
            for index in 0..<count {
                try work.add(1)
                guard var value = program.number(branch.table &+ UInt64(index) &* width, branch.width) else { break }
                if branch.signed {
                    let spare = UInt64(64 - 8 * branch.width)
                    value = UInt64(bitPattern: Int64(bitPattern: value << spare) >> Int64(spare))
                }
                if let at = body.index(of: branch.anchor &+ value << UInt64(branch.shift)) {
                    if body.instructions[at].isData { continue }
                    result.begun.insert(at)
                    if uncounted.contains(position) {
                        result.entered.insert(at)
                    } else {
                        result.passed[position, default: []].insert(at)
                    }
                } else if branch.entries == nil {
                    break
                }
            }
        }
        return result
    }

    /// §4.4, a `BR` that can go anywhere: a pointer slot holds an address inside the function, a word of it
    /// forms one or gives its start as a value. The starts of the tables that are read and the words that form
    /// their anchors for their jumps are left out.
    private mutating func goesAnywhere(_ body: SDBody, _ reading: Reading, _ work: inout SMWork) throws -> Bool {
        let start = body.start, end = body.address(body.instructions.count)
        probing = true
        seeking = true
        probed = []
        seen = []
        defer {
            probing = false
            seeking = false
            probed = []
        }
        for at in 0..<(reading.starts.count - 1) {
            var state = reading.states[at]!
            try walk(body, reading.starts[at]..<reading.starts[at + 1], &state, &work)
        }
        // The tables that this reading reads.
        var tables = Set<UInt64>()
        var anchors: [UInt64: UInt64] = [:]
        for seen in seen {
            tables.insert(seen.table.table)
            if let at = Self.anchorWord(body, seen.add, seen.anchorRegister) {
                anchors[body.address(at)] = seen.table.anchor
            }
        }
        var low = 0, high = held.count
        while low < high {
            let middle = (low + high) / 2
            if held[middle] <= start { low = middle + 1 } else { high = middle }
        }
        while low < held.count, held[low] < end {
            try work.add(1)
            if !tables.contains(held[low]) { return true }
            low += 1
        }
        // And so does the return address of one of its calls that becomes a value.
        if try program.returnBecomesValue(current, &work) { return true }
        try work.add(probed.count)
        // The words of a callee that the walk goes through (§4.3) count like the function's own.
        for use in probed {
            switch use.by {
            case .formed, .moved:
                if use.address >= start && use.address < end && !tables.contains(use.address)
                    && anchors[use.from] != use.address { return true }
            case .accessed:
                if program.slotTargets[use.address] == start,
                   program.instruction(at: use.from)?.effect?.kind == .load { return true }
            default: break
            }
        }
        return false
    }

    /// The word that forms the anchor for the jump alone: the `ADD` of the `BR` writes its register, or it is
    /// an `ADR` of its own address, and no word between them mentions the register.
    private static func anchorWord(_ body: SDBody, _ add: Int, _ register: Int) -> Int? {
        var at = add - 1
        while at >= 0 {
            let instruction = body.instructions[at]
            guard !instruction.isData, let effect = instruction.effect else { return nil }
            switch effect.kind {
            case .call, .callRegister, .branch, .branchIf, .branchRegister, .return, .trap: return nil
            default: break
            }
            if writes(instruction, register) {
                let own = instruction.word & 0x9f00_0000 == 0x1000_0000 && effect.value == body.address(at)
                return Int(body.instructions[add].word & 31) == register || own ? at : nil
            }
            let value = instruction.word
            for shift in [0, 5, 10, 16] as [UInt32] where Int(value >> shift & 31) == register { return nil }
            at -= 1
        }
        return nil
    }

    /// Whether the words hold a `BL` or a `B` that is a call.
    private static func callsByName(_ body: SDBody, _ range: Range<Int>) -> Bool {
        range.contains { position in
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            switch effect.kind {
            case .call: return true
            case .branch: return effect.target.flatMap { body.index(of: $0) }.map { $0 == 0 } ?? true
            default: return false
            }
        }
    }

    /// The instructions that the block ending at `last` passes its state on to.
    private func successors(_ body: SDBody, _ last: Int) -> [Int] {
        let instruction = body.instructions[last]
        let next = last + 1 < body.instructions.count ? [last + 1] : []
        if instruction.isData { return [] }
        guard let effect = instruction.effect else { return next }
        let inside = effect.target.flatMap { body.index(of: $0) }
        switch effect.kind {
        case .branch: return inside.flatMap { $0 == 0 ? nil : [$0] } ?? []
        case .branchIf: return (inside.map { [$0] } ?? []) + next
        case .branchRegister, .return, .trap: return []
        default: return next
        }
    }

    private mutating func walk(_ body: SDBody, _ range: Range<Int>, _ state: inout State,
                               _ work: inout SMWork) throws {
        try work.add(range.count + state.slots.count)
        var shapes = records || seeking ? try tableShapes(body, range, &work) : []
        for position in range {
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            let address = body.address(position)
            for index in shapes.indices {
                if shapes[index].add == position { shapes[index].anchor = state.registers[shapes[index].anchorRegister] }
                if shapes[index].load == position { shapes[index].table = state.registers[shapes[index].baseRegister] }
            }
            step(instruction, address, &state)
            if state.slots.count > 16 { try work.add(state.slots.count) }
            guard let effect = instruction.effect else { continue }
            switch effect.kind {
            case .call, .callRegister:
                try call(effect.target, site: address, depth: 0, &state, &work)
            case .branch:
                if records || onePath, let target = effect.target, body.index(of: target).map({ $0 == 0 }) ?? true {
                    var copy = state
                    try call(target, site: address, depth: 0, &copy, &work)
                }
            case .branchIf:
                // The state that goes on is the one before this call.
                if records || onePath, let target = effect.target, body.index(of: target) == nil {
                    var copy = state
                    try call(target, site: address, depth: 0, &copy, &work)
                }
            default: break
            }
        }
        // The order of the operands that is given comes first.
        if let found = shapes.first(where: { $0.anchor.tag == .address && $0.table.tag == .address }) {
            let load = body.address(found.load)
            use(found.table.bits, .table, load, found.baseRegister)
            try work.add(32)
            let table = SDCode.TableBranch(
                table: found.table.bits, branch: body.address(range.upperBound - 1), anchor: found.anchor.bits,
                width: found.width, signed: found.signed, shift: found.shift, entries: found.entries,
                clamped: found.clamped, function: body.start,
                functionEnd: body.address(body.instructions.count))
            if records { code.tables.insert(table) }
            if seeking { seen.append(Seen(table: table, add: found.add, anchorRegister: found.anchorRegister,
                                          load: found.load, baseRegister: found.baseRegister)) }
        }
    }

    // MARK: Table branches

    /// What the words of a block say about its `BR`, for one order of the operands of the `ADD`. The flow
    /// fills in what the anchor and the base of the table hold.
    private struct TableShape {
        let add, load: Int
        let anchorRegister, baseRegister: Int
        let width, shift: Int
        let signed: Bool
        /// nil: neither clamped nor checked.
        var entries: Int?
        var clamped = false
        var anchor = SDValue.unknown, table = SDValue.unknown
    }

    private static func writes(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, let effect = instruction.effect else { return true }
        if effect.kind == .call || effect.kind == .callRegister { return true }
        return effect.writes >> UInt32(register) & 1 != 0
    }

    /// The nearest word before `position`, from `start` on, that writes `register`.
    private static func lastWrite(_ body: SDBody, _ register: Int, before position: Int, from start: Int) -> Int? {
        var at = position - 1
        while at >= start {
            if writes(body.instructions[at], register) { return at }
            at -= 1
        }
        return nil
    }

    /// The word of a data or a refused position is never one of the patterns that are looked for.
    private static func word(_ body: SDBody, _ position: Int) -> UInt32? {
        let instruction = body.instructions[position]
        return instruction.isData || instruction.effect == nil ? nil : instruction.word
    }

    private mutating func tableShapes(_ body: SDBody, _ range: Range<Int>, _ work: inout SMWork) throws -> [TableShape] {
        let branch = range.upperBound - 1
        // No table stands behind a signed branch: a sum of an anchor and an entry has no signature (§4.6).
        guard let effect = body.instructions[branch].effect, effect.kind == .branchRegister,
              body.instructions[branch].word & 0xffff_fc1f == 0xd61f_0000,
              let target = effect.rn.map(Int.init), target != 31 else { return [] }
        try work.add(8 * range.count)
        guard let add = Self.lastWrite(body, target, before: branch, from: range.lowerBound),
              let sum = Self.word(body, add), sum & 0xffe0_0000 == 0x8b00_0000, sum >> 10 & 63 <= 3 else { return [] }
        let first = Int(sum >> 5 & 31), second = Int(sum >> 16 & 31), shift = Int(sum >> 10 & 63)
        if first == 31 || second == 31 { return [] }
        var result: [TableShape] = []
        for (anchor, entry) in shift == 0 ? [(first, second), (second, first)] : [(first, second)] {
            guard let load = Self.lastWrite(body, entry, before: add, from: range.lowerBound),
                  let word = Self.word(body, load), word & 0x3f20_0c00 == 0x3820_0800 else { continue }
            let size = Int(word >> 30), opc = word >> 22 & 3, option = word >> 13 & 7
            let base = Int(word >> 5 & 31), index = Int(word >> 16 & 31)
            // LDRB, LDRH, LDR of W, and LDRSB, LDRSH, LDRSW of X; extended by the size of an entry.
            guard size <= 2, opc == 1 || opc == 2, option == 2 || option == 3 || option == 6,
                  size == 0 || word >> 12 & 1 != 0, Int(word & 31) == entry, base != 31, index != 31 else { continue }
            var shape = TableShape(add: add, load: load, anchorRegister: anchor, baseRegister: base,
                                   width: 1 << size, shift: shift, signed: opc == 2)
            if let count = Self.clampedCount(body, range, load: load, index: index, option: option) {
                shape.entries = count
                shape.clamped = true
            } else {
                shape.entries = try checkedCount(body, range, load: load, index: index, option: option, &work)
            }
            result.append(shape)
        }
        return result
    }

    /// `CMP Xm, #n` and `CSEL Xm, Xm, XZR, LS` before a load that takes all of Xm.
    private static func clampedCount(_ body: SDBody, _ range: Range<Int>, load: Int, index: Int,
                                     option: UInt32) -> Int? {
        guard option == 3, let select = lastWrite(body, index, before: load, from: range.lowerBound),
              select > range.lowerBound, let selected = word(body, select),
              selected == 0x9a9f_9000 | UInt32(index) << 5 | UInt32(index),
              let compare = word(body, select - 1), compare & 0xffc0_001f == 0xf100_001f,
              Int(compare >> 5 & 31) == index else { return nil }
        return Int(compare >> 10 & 0xfff) + 1
    }

    /// The count that a `CMP` and a `B.HI` or `B.HS` in front of the block state.
    private mutating func checkedCount(_ body: SDBody, _ range: Range<Int>, load: Int, index: Int, option: UInt32,
                                       _ work: inout SMWork) throws -> Int? {
        let branch = range.lowerBound - 1, compareAt = range.lowerBound - 2
        guard compareAt >= 0, let check = Self.word(body, branch),
              check & 0xff00_001f == 0x5400_0008 || check & 0xff00_001f == 0x5400_0002,
              let compare = Self.word(body, compareAt), compare & 0x7fc0_001f == 0x7100_001f else { return nil }
        if targets == nil {
            try work.add(body.instructions.count)
            var found = try program.enteredFromOutside(current, &work)
            for instruction in body.instructions {
                guard let effect = instruction.effect, effect.kind == .branch || effect.kind == .branchIf,
                      let target = effect.target, let at = body.index(of: target) else { continue }
                found.insert(at)
            }
            targets = found
        }
        let targets = targets!
        if targets.contains(range.lowerBound) || targets.contains(branch) { return nil }
        let checked = Int(compare >> 5 & 31), limit = Int(compare >> 10 & 0xfff), wide = compare >> 31 != 0
        if checked == 31 { return nil }
        // The index is the checked register, or a move of it.
        var moveIsNarrow = false
        if index != checked || Self.lastWrite(body, checked, before: load, from: range.lowerBound) != nil {
            guard let move = Self.lastWrite(body, index, before: load, from: range.lowerBound),
                  let moved = Self.word(body, move), moved & 0x7fe0_ffe0 == 0x2a00_03e0,
                  Int(moved & 31) == index, Int(moved >> 16 & 31) == checked,
                  Self.lastWrite(body, checked, before: move, from: range.lowerBound) == nil else { return nil }
            moveIsNarrow = moved >> 31 == 0
        }
        if !wide, option != 2, !moveIsNarrow {
            // The last write of the register before the CMP, in the block of the CMP.
            var at = compareAt
            var cleared = false
            while at > 0, !targets.contains(at) {
                let previous = body.instructions[at - 1]
                if previous.isData { break }
                if let kind = previous.effect?.kind,
                   [.branch, .branchIf, .branchRegister, .return, .trap].contains(kind) { break }
                at -= 1
                try work.add(1)
                if Self.writes(previous, checked) {
                    cleared = Self.clearsHighHalf(previous, checked)
                    break
                }
            }
            if !cleared { return nil }
        }
        return check & 15 == 8 ? limit + 1 : limit
    }

    /// `LDRB`, `LDRH` or `LDR` of a W register, or a data-processing word with bit 31 clear that is no `ADR`.
    private static func clearsHighHalf(_ instruction: SDBody.Instruction, _ register: Int) -> Bool {
        guard !instruction.isData, instruction.effect != nil else { return false }
        let word = instruction.word
        if word >> 26 & 7 == 4 || word >> 25 & 7 == 5 {
            return word >> 31 == 0 && word & 0x1f00_0000 != 0x1000_0000 && Int(word & 31) == register
        }
        guard Int(word & 31) == register else { return false }
        if word & 0xff00_0000 == 0x1800_0000 { return true } // LDR of a literal
        // Sizes 0 to 2 with opc 01: unsigned offset, pre- or post-index, register offset.
        let loads = word >> 30 <= 2
        let unsigned = word & 0x3fc0_0000 == 0x3940_0000
        let indexed = word & 0x3fe0_0400 == 0x3840_0400 && Int(word >> 5 & 31) != register
        let offset = word & 0x3fe0_0c00 == 0x3860_0800
        return loads && (unsigned || indexed || offset)
    }

    // MARK: One instruction

    private mutating func use(_ address: UInt64, _ by: SDUse, _ from: UInt64, _ register: Int?) {
        if records { code.uses.insert(.init(address: address, by: by, from: from, register: register.map { UInt8($0) })) }
        if probing { probed.append(.init(address: address, by: by, from: from, register: register.map { UInt8($0) })) }
    }

    private mutating func step(_ instruction: SDBody.Instruction, _ address: UInt64, _ state: inout State) {
        guard let effect = instruction.effect else { state.forgetAll(); return }
        let word = instruction.word
        // A word that computes from an address in the frame moves it (§4.2).
        var sources = Self.computes(word)
        while sources != 0 {
            if state.registers[sources.trailingZeroBitCount].isFrame { state.low = State.below }
            sources &= sources - 1
        }
        // Every other word that writes a register out of a frame address without its number (§4.2).
        switch effect.kind {
        case .load, .store, .update, .add, .move: break
        default:
            if effect.writes & 0x7fff_ffff != 0, (0..<31).contains(where: {
                state.registers[$0].tag == .frame && SCOperands.reads(word, $0)
            }) { state.low = State.below }
        }
        var results = Results()
        // Register 31 as a source that is the zero register.
        func general(_ register: Int) -> SDValue { register == 31 ? .unknown : state.registers[register] }

        // ORR of an immediate with the zero register; register 31 as Xd is the stack pointer.
        if word & 0x7f80_0000 == 0x3200_0000, word >> 5 & 31 == 31,
           let value = ARM64Effect.logicalMask(wide: word >> 31 != 0, n: word >> 22 & 1, immr: word >> 16 & 63,
                                               imms: word >> 10 & 63) {
            results.add(Int(word & 31), SDValue(tag: .constant, bits: value))
        }

        switch effect.kind {
        case .constant:
            // MOVZ without a shift.
            if word & 0x7fe0_0000 == 0x5280_0000, let value = effect.value, let rd = effect.rd, rd != 31 {
                results.add(Int(rd), SDValue(tag: .constant, bits: value))
            }
            // ADR and ADRP.
            if word & 0x1f00_0000 == 0x1000_0000, let value = effect.value, let rd = effect.rd, rd != 31 {
                let page = word >> 31 != 0
                results.add(Int(rd), SDValue(tag: page ? .page : .address, bits: value))
                if !page { use(value, .formed, address, Int(rd)) }
            }
        case .move:
            if let rd = effect.rd, rd != 31, let rm = effect.rm {
                let value = general(Int(rm))
                if value.tag == .frame, rd == 29 { state.low = State.below } else { results.add(Int(rd), value) }
            }
        case .add:
            if let rd = effect.rd, let rn = effect.rn, let immediate = effect.value {
                let base = state.registers[Int(rn)]
                switch base.tag {
                case .page, .address:
                    let sum = base.bits &+ immediate
                    results.add(Int(rd), SDValue(tag: .address, bits: sum))
                    // `SUB` of the unshifted immediate 32 from a string is the first step of an object word.
                    let objectWord = base.tag == .address && word & 0xffff_fc00 == 0xd100_8000
                        && program.strings.contains(base.bits)
                    if !objectWord { use(sum, base.tag == .page ? .formed : .moved, address, Int(rd)) }
                case .stack: results.add(Int(rd), SDValue(tag: .stack, bits: base.bits &+ immediate))
                case .frame:
                    if rd == 29 || rd == 31 {
                        state.low = State.below
                    } else {
                        state.lower(Int64(bitPattern: immediate))
                        results.add(Int(rd), .frame)
                    }
                case .bound:
                    let bound = bounds.values[Int(base.bits)]
                    results.add(Int(rd), bind(bound.slot, bound.offset &+ immediate))
                default: break
                }
            }
        case .addExtended:
            if let add = ARM64Effect.signedWordOffsetAdd(word), add.rd != 31, add.rm != 31 {
                let base = state.registers[Int(add.rn)], half = state.registers[Int(add.rm)]
                if base.tag == .entry, half.tag == .word, half.bits == base.bits {
                    results.add(Int(add.rd), SDValue(tag: .name, bits: base.bits))
                }
            }
        case .compute:
            // 64-bit CSEL.
            if word & 0xffe0_0c00 == 0x9a80_0000, word & 31 != 31,
               let value = choice(general(Int(word >> 5 & 31)), general(Int(word >> 16 & 31))) {
                results.add(Int(word & 31), value)
            }
            // PACDA signs the address that its register holds.
            if word & 0xffff_fc00 == 0xdac1_0800, word & 31 != 31 {
                let source = state.registers[Int(word & 31)]
                if source.tag == .address { results.add(Int(word & 31), SDValue(tag: .signed, bits: source.bits)) }
            }
            if let shift = ARM64Effect.arithmeticShiftRight(word), shift.shift == 32, shift.rd != 31 {
                let source = general(Int(shift.rn))
                if source.tag == .word { results.add(Int(shift.rd), SDValue(tag: .length, bits: source.bits)) }
            }
        case .logical:
            if effect.operation == .orr, effect.value == 1, let rd = effect.rd, let rn = effect.rn {
                let source = general(Int(rn))
                if source.tag == .type { results.add(Int(rd), source) }
            }
            // 64-bit ORR of the immediate 0x8000000000000000; register 31 as Xd is the stack pointer.
            if program.literalUses, effect.operation == .orr, effect.value == 1 << 63, word & 0xff80_0000 == 0xb200_0000,
               let rd = effect.rd, rd != 31, let rn = effect.rn {
                largeString(general(Int(rn)), Int(rd), address, &results)
            }
        case .load, .store, .update:
            memory(effect, word, address, &state, &results)
        default:
            break
        }

        var written = effect.writes
        while written != 0 {
            state.registers[written.trailingZeroBitCount] = .unknown
            written &= written - 1
        }
        if effect.writesSP { state.registers[31] = .unknown }
        for index in 0..<results.count {
            let register = results.registers[index]
            var times = 0
            for other in 0..<results.count where results.registers[other] == register { times += 1 }
            let value = times == 1 ? results.values[index] : .unknown
            state.registers[register] = value
            if value.tag == .stack, register < 31, register != 29 {
                state.low = min(state.low, Int64(bitPattern: value.bits))
            }
        }
    }

    /// The addresses that one of two operands holds; nil when either holds none or there are more than 8.
    private mutating func choice(_ first: SDValue, _ second: SDValue) -> SDValue? {
        var found: [UInt64] = []
        for value in [first, second] {
            switch value.tag {
            case .address: found.append(value.bits)
            case .either: found += choices.values[Int(value.bits)]
            default: return nil
            }
        }
        found = Set(found).sorted()
        if found.count == 1 { return SDValue(tag: .address, bits: found[0]) }
        return found.count <= 8 ? SDValue(tag: .either, bits: choices.position(found)) : nil
    }

    /// The object word of a literal (§5.15): its address is 32 less than that of the text.
    private mutating func largeString(_ source: SDValue, _ register: Int, _ from: UInt64, _ results: inout Results) {
        switch source.tag {
        case .address:
            results.add(register, SDValue(tag: .large, bits: source.bits))
            use(source.bits &+ 32, .largeString, from, register)
        case .either:
            for value in choices.values[Int(source.bits)] { use(value &+ 32, .largeString, from, register) }
        default:
            break
        }
    }

    private mutating func bind(_ slot: UInt64, _ offset: UInt64) -> SDValue {
        SDValue(tag: .bound, bits: bounds.position(SDBound(slot: slot, offset: offset)))
    }

    private mutating func memory(_ effect: ARM64Effect, _ word: UInt32, _ address: UInt64, _ state: inout State,
                                 _ results: inout Results) {
        let writes = effect.kind != .load
        guard let rn = effect.rn.map(Int.init) else {
            if let target = ARM64Effect.literalTarget(word, at: address) { use(target, .accessed, address, nil) }
            return
        }
        let base = state.registers[rn]
        let single = !effect.vector && effect.width == 8
        let at = effect.offset.map { base.bits &+ UInt64(bitPattern: Int64($0)) }
        if base.tag == .page || base.tag == .address, let at { use(at, .accessed, address, rn) }

        if Self.movedByRegister(effect, word, inFrame: { state.registers[$0].isFrame }) {
            state.low = State.below
        }
        Self.unnumbered(effect, word, &state)

        if writes {
            if effect.kind == .store, single, effect.registerCount == 1, base.tag == .entry, effect.offset == 0,
               effect.firstRegister != 31, records {
                let value = state.registers[Int(effect.firstRegister)]
                if value.tag == .type { roles[current, default: 0] |= 1 << (base.bits * 8 + value.bits) }
            }
            if base.tag == .stack, let at {
                let offset = Int64(bitPattern: at)
                state.forget(from: offset, bytes: Int(effect.size))
                if effect.kind == .store, single {
                    for index in 0..<Int(effect.registerCount) {
                        let register = effect.register(index)
                        if register != 31 { state.keep(state.registers[register], at: offset &+ Int64(index * 8)) }
                    }
                }
            } else if rn == 29 || rn == 31 {
                state.slots.removeAll()
            } else {
                state.forgetSlotsAboveLow()
            }
        } else if single {
            if base.tag == .entry, effect.offset == 0, effect.registerCount == 1, effect.firstRegister != 31 {
                results.add(Int(effect.firstRegister), SDValue(tag: .word, bits: base.bits))
            } else if base.tag == .stack, let at {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    results.add(effect.register(index), state.slot(Int64(bitPattern: at) &+ Int64(index * 8)))
                }
            } else if base.tag == .page || base.tag == .address, let at, effect.registerCount == 1,
                      effect.firstRegister != 31, program.symbols[at] != nil {
                results.add(Int(effect.firstRegister), bind(at, 0))
            }
        } else if base.tag == .page || base.tag == .address, let at, Self.isWordLoad(word),
                  effect.firstRegister != 31 {
            results.add(Int(effect.firstRegister), SDValue(tag: .size, bits: at))
        } else if base.tag == .page || base.tag == .address, let at, Self.isWordPairLoad(word) {
            for index in 0..<2 where effect.register(index) != 31 {
                results.add(effect.register(index), SDValue(tag: .size, bits: at &+ UInt64(index * 4)))
            }
        }

        guard Self.writesBase(word) else { return }
        var value = SDValue.unknown
        // A base that the same instruction loads is unknown.
        let loaded = !writes && !effect.vector
            && (0..<Int(effect.registerCount)).contains { effect.register($0) == rn }
        if !loaded, let change = effect.step {
            let sum = base.bits &+ UInt64(bitPattern: Int64(change))
            switch base.tag {
            case .page, .address: value = SDValue(tag: .address, bits: sum)
            case .stack: value = SDValue(tag: .stack, bits: sum)
            case .frame: value = .frame
            default: break
            }
        }
        results.add(rn, value)
    }

    /// §4.2, a load or store and frame addresses without their number: one that is stored in part lies below
    /// every slot, and one that is the base takes `low` down by what the word reaches below it.
    private static func unnumbered(_ effect: ARM64Effect, _ word: UInt32, _ state: inout State) {
        guard let rn = effect.rn.map(Int.init) else { return }
        if effect.kind != .load, !effect.vector, effect.width != 8 || effect.kind == .update,
           (0..<Int(effect.registerCount)).contains(where: {
               effect.register($0) != 31 && state.registers[effect.register($0)].tag == .frame
           }) || (0..<31).contains(where: {
               $0 != rn && state.registers[$0].tag == .frame && SCOperands.reads(word, $0)
           }) {
            state.low = State.below
        }
        if state.registers[rn].tag == .frame {
            let step = writesBase(word) ? Int64(effect.step ?? 0) : 0
            state.lower(min(Int64(effect.offset ?? 0), step, 0))
        }
    }

    /// `LDR` of a W register with an unsigned offset, pre-indexed or post-indexed.
    private static func isWordLoad(_ word: UInt32) -> Bool {
        word & 0xffc0_0000 == 0xb940_0000 || word & 0xffe0_0400 == 0xb840_0400
    }

    /// `LDP` of W registers with a signed offset, pre-indexed or post-indexed.
    private static func isWordPairLoad(_ word: UInt32) -> Bool {
        let form = word & 0xffc0_0000
        return form == 0x2940_0000 || form == 0x28c0_0000 || form == 0x29c0_0000
    }

    /// §4.2, addresses that move: the sources of a 64-bit word that computes another value from registers, as bits.
    static func computes(_ word: UInt32) -> UInt32 {
        guard word >> 31 != 0 else { return 0 }
        let noResult = word & 31 == 31
        func bit(_ shift: UInt32, _ counts31: Bool = false) -> UInt32 {
            let register = word >> shift & 31
            return register != 31 || counts31 ? 1 << register : 0
        }
        if word >> 26 & 7 == 4 {  // with an immediate
            // A word that keeps a part of Xd has it as a source: BFM with its aliases, and MOVK below LSL #48.
            let kept = noResult ? 0 : UInt32(1) << (word & 31)
            switch word >> 23 & 7 {
            case 5: return word >> 29 & 3 == 3 && word >> 21 & 3 != 3 ? kept : 0
            case 2: return word >> 29 & 1 != 0 && !noResult ? bit(5, true) : 0  // ADDS, SUBS
            case 3: return bit(5, true)  // ADDG, SUBG: a result of 31 is SP
            case 4: return noResult && word >> 29 & 3 == 3 ? 0 : bit(5)  // logical, 31 is SP but for ANDS
            case 6: return noResult ? 0 : bit(5) | (word >> 29 & 3 == 1 ? kept : 0)
            case 7: return noResult ? 0 : bit(5) | bit(16)
            default: return 0
            }
        }
        let form = word >> 21 & 0xff
        if noResult, form != 0x59 || word >> 29 & 1 != 0 { return 0 }  // ADD and SUB can give SP
        guard word >> 25 & 7 == 5, word >> 16 != 0xdac1, form != 0xd2 else { return 0 }
        if word & 0xffe0_ffe0 == 0xaa00_03e0 { return 0 }  // MOV of a register
        var sources = bit(5, form == 0x59)  // ADD and SUB with an extended register: 31 is SP
        if form != 0xd6 || word >> 30 & 1 == 0 { sources |= bit(16) }
        if word >> 24 & 31 == 0x1b { sources |= bit(10) }  // MADD, MSUB and their like
        return sources
    }

    /// A store whose offset is a register, or a load or store that changes its base by a register, when the base
    /// or that register holds an address in the frame (§4.2, addresses that move).
    static func movedByRegister(_ effect: ARM64Effect, _ word: UInt32, inFrame: (Int) -> Bool) -> Bool {
        let changed = effect.step == nil && writesBase(word)
        let offset = effect.kind != .load && effect.offset == nil
        guard changed || offset, let base = effect.rn.map(Int.init) else { return false }
        if inFrame(base) { return true }
        // A register offset, or the post-index register of a structure; 31 is no register there.
        let index = Int(word >> 16 & 31)
        return (changed || word & 0x3b20_0c00 == 0x3820_0800) && index != 31 && inFrame(index)
    }

    /// A pre-index or post-index form: the base register is changed, if only by zero.
    private static func writesBase(_ word: UInt32) -> Bool {
        switch word >> 27 & 7 {
        case 5: word >> 23 & 1 != 0
        case 7: word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
        case 1: word >> 26 & 1 != 0 && word >> 23 & 1 != 0
        default: false
        }
    }

    // MARK: Calls

    /// §4.3, rule 1: a function that the flow goes through.
    static func isShort(_ body: SDBody) -> Bool {
        guard !body.instructions.isEmpty, body.instructions.count <= 16 else { return false }
        var calls = 0
        for (position, instruction) in body.instructions.enumerated() {
            let last = position == body.instructions.count - 1
            guard !instruction.isData, let effect = instruction.effect else { return false }
            switch effect.kind {
            case .call, .callRegister: calls += 1
            case .return: if !last { return false }
            case .branch:
                if !last || effect.target.flatMap({ body.index(of: $0) }).map({ $0 != 0 }) ?? false { return false }
            case .branchIf, .branchRegister, .trap: return false
            default: break
            }
            if last, effect.kind != .return, effect.kind != .branch { return false }
        }
        return calls <= 1
    }

    /// The call of `target` by the instruction at `site` (contract §4.3).
    private mutating func call(_ target: UInt64?, site: UInt64, depth: Int, _ state: inout State,
                               _ work: inout SMWork, from: UInt64? = nil) throws {
        let index = target.flatMap { program.function(at: $0) }
        if let index {
            if records || onePath {
                var arguments = InlineArray<8, SDValue>(repeating: .unknown)
                var any = false
                for register in 0..<8 {
                    let value = state.registers[register]
                    arguments[register] = value
                    if value.tag == .entry || value.tag == .address { any = true }
                }
                if any {
                    try work.add(32)
                    let call = Call(caller: current, target: index, site: site, arguments: arguments)
                    if onePath { pathCalls.append(call) } else { calls.append(call) }
                }
            }
        }
        // A stub that lies in the code can be a short function, too, so this comes before the flow goes through it.
        if records, let target, let selector = program.selectorStubs[target] { use(selector, .selectorStub, site, 1) }
        if depth < 4, let index, let body = try program.short(index, &work) {
            try work.add(body.instructions.count)
            for (position, instruction) in body.instructions.enumerated() {
                let address = body.address(position)
                step(instruction, address, &state)
                guard let effect = instruction.effect else { continue }
                if effect.kind == .call || effect.kind == .callRegister || effect.kind == .branch {
                    try call(effect.target, site: address, depth: depth + 1, &state, &work, from: from ?? site)
                }
            }
            return
        }
        var found: SDValue?
        // Only a function can have a role, and only with an address is there a lookup to repeat.
        if let index {
            var result = SDResult(target: index)
            for register in 0..<8 where state.registers[register].tag == .address {
                result.mask |= 1 << UInt8(register)
                result.addresses[register] = state.registers[register].bits
            }
            if result.mask != 0 { found = SDValue(tag: .result, bits: results.position(result)) }
        }
        if let target, let stub = program.stubs[target] {
            let name = state.registers[stub.name], length = state.registers[stub.length]
            if name.tag == .name, length.tag == .length, name.bits == length.bits {
                found = SDValue(tag: .type, bits: name.bits)
            }
        }
        if records, let target, program.literalStubs.contains(target), state.registers[0].tag == .address {
            let text = state.registers[0].bits, count = state.registers[1], ascii = state.registers[2]
            use(text, .literalCall, site, 0)
            code.literals.insert(.init(
                address: text, count: count.tag == .constant ? count.bits : nil,
                ascii: ascii.tag == .constant && ascii.bits <= 1 ? ascii.bits == 1 : nil))
        }
        if records, depth == 0, let target, program.watched.contains(target) {
            code.watched[site] = SDCode.Watched(target: target, function: program.starts[current],
                                                registers: (0..<8).map { state.registers[$0] })
        }
        if records, program.watchesPlaces, let from, let target, program.watched.contains(target) {
            code.placed[SDCode.Place(site: from, inner: site)] = SDCode.Watched(
                target: target, function: program.starts[current], registers: (0..<8).map { state.registers[$0] })
        }
        if let target, program.boxAllocators.contains(target), state.registers[0].tag == .address {
            found = SDValue(tag: .box, bits: state.registers[0].bits)
        }
        if records, let target, program.allocators.contains(target) {
            let metadata = state.registers[0]
            if metadata.tag == .entry { allocationRoles[current, default: 0] |= 1 << UInt8(metadata.bits) }
            if metadata.tag == .address { use(metadata.bits, .allocated, site, 0) }
        }
        if records, let target, program.taskStarts.contains(target),
           state.registers[3].tag == .address || state.registers[3].tag == .signed {
            use(state.registers[3].bits, .asyncFunction, site, 3)
        }
        if records, let target, program.taskAllocations.contains(target), state.registers[0].tag == .size {
            // The size is the second word of the pointer.
            use(state.registers[0].bits &- 4, .asyncFunction, site, 0)
        }
        if records, let target, program.initializers.contains(target), state.registers[1].tag == .address {
            let object = state.registers[1].bits, looked = state.registers[0]
            use(object, .initialized, site, 1)
            if looked.tag == .result { initializations.insert(.init(object: object, result: looked.bits)) }
        }
        if records, let target, let arguments = program.layouts[target] {
            try work.add(32 + state.slots.count)
            layouts(arguments, site, state)
        }
        for register in 0...18 { state.registers[register] = .unknown }
        state.registers[30] = .unknown
        // A caller passes null in x21 to a callee that can throw.
        if state.registers[21] == SDValue(tag: .constant, bits: 0) { state.registers[21] = .unknown }
        let loss = try index.map { try program.losses($0, &work) }
        if loss?.throughFrame == true { state.low = State.below }  // the frame lies below x29 and above it
        state.forgetSlotsAboveLow()
        if let loss {
            var lost = loss.registers
            while lost != 0 {
                state.registers[lost.trailingZeroBitCount] = .unknown
                lost &= lost - 1
            }
            if loss.frame { state.slots.removeAll() }
        }
        if let found { state.registers[0] = found }
    }

    // MARK: Layouts and static objects

    private mutating func layouts(_ arguments: SDLayoutArguments, _ site: UInt64, _ state: State) {
        switch arguments {
        case .registers(let range):
            for register in range { layout(state.registers[register], register, site) }
        case .array(let low):
            let array = state.registers[3], count = state.registers[2]
            guard array.tag == .stack, count.tag == .constant else { return }
            let first = Int64(bitPattern: array.bits), elements = low ? count.bits & 0xffff : count.bits
            for slot in state.slots where slot.offset >= first {
                let delta = UInt64(bitPattern: slot.offset &- first)
                if delta % 8 == 0, delta / 8 < elements { layout(slot.value, 3, site) }
            }
        }
    }

    private mutating func layout(_ value: SDValue, _ register: Int, _ site: UInt64) {
        if value.tag == .address { use(value.bits, .layout, site, register) }
        guard value.tag == .bound else { return }
        let bound = bounds.values[Int(value.bits)]
        if bound.offset == 64, program.symbols[bound.slot].map({ SMBytes.ends($0, "WV") }) == true {
            code.imported.insert(.init(from: site, register: register, slot: bound.slot))
        }
    }

    /// The reference of each static object, from the lookups whose results initialize it.
    private mutating func objects(_ work: inout SMWork) throws {
        var references: [UInt64: Set<UInt64>] = [:]
        for initialization in initializations {
            try work.add(64)
            let result = results.values[Int(initialization.result)]
            var named = Set<UInt64>()
            var mask = roles[result.target] ?? 0
            while mask != 0 {
                let bit = mask.trailingZeroBitCount
                mask &= mask - 1
                if result.address(bit / 8) != nil, let reference = result.address(bit % 8) { named.insert(reference) }
            }
            // A walk with two references has none.
            if named.count == 1 { references[initialization.object, default: []].formUnion(named) }
        }
        for (object, found) in references where found.count == 1 { code.references[object] = found.first }
    }

    // MARK: Allocations

    /// Spreads the allocation functions over the calls, then reads the allocations from them.
    private mutating func allocations(_ callers: [Int: [Int]], _ work: inout SMWork) throws {
        var queue = allocationRoles.keys.sorted()
        while let target = queue.popLast() {
            try Task.checkCancellation()
            for position in callers[target] ?? [] {
                try work.add(64)
                let call = calls[position]
                var added: UInt8 = 0
                var mask = allocationRoles[target]!
                while mask != 0 {
                    let argument = call.arguments[mask.trailingZeroBitCount]
                    mask &= mask - 1
                    if argument.tag == .entry { added |= 1 << UInt8(argument.bits) }
                }
                if added & ~(allocationRoles[call.caller] ?? 0) != 0 {
                    allocationRoles[call.caller, default: 0] |= added
                    queue.append(call.caller)
                }
            }
        }
        for call in calls {
            try work.add(8)
            var mask = allocationRoles[call.target] ?? 0
            while mask != 0 {
                let register = mask.trailingZeroBitCount
                mask &= mask - 1
                let argument = call.arguments[register]
                if argument.tag == .address { use(argument.bits, .allocated, call.site, register) }
            }
        }
    }

    // MARK: Roles and lookups

    /// Spreads the roles over the calls, then reads the lookups from them.
    private mutating func spreadRoles(_ work: inout SMWork) throws {
        var callers: [Int: [Int]] = [:]
        for (position, call) in calls.enumerated() { callers[call.target, default: []].append(position) }
        var queue = roles.keys.sorted()
        while let target = queue.popLast() {
            try Task.checkCancellation()
            for position in callers[target] ?? [] {
                try work.add(64)
                let call = calls[position]
                var added: UInt64 = 0
                var mask = roles[target]!
                while mask != 0 {
                    let bit = mask.trailingZeroBitCount
                    mask &= mask - 1
                    let cell = call.arguments[bit / 8], reference = call.arguments[bit % 8]
                    if cell.tag == .entry, reference.tag == .entry { added |= 1 << (cell.bits * 8 + reference.bits) }
                }
                if added & ~(roles[call.caller] ?? 0) != 0 {
                    roles[call.caller, default: 0] |= added
                    queue.append(call.caller)
                }
            }
        }
        code.lookupFunctions = roles.count
        records = true
        try allocations(callers, &work)
        try objects(&work)
        for call in [calls, pathCalls].joined() {
            try work.add(8)
            var mask = roles[call.target] ?? 0
            while mask != 0 {
                let bit = mask.trailingZeroBitCount
                mask &= mask - 1
                let cell = call.arguments[bit / 8], reference = call.arguments[bit % 8]
                guard cell.tag == .address, reference.tag == .address else { continue }
                try work.add(32)
                code.lookups.insert(.init(site: call.site, cell: cell.bits, reference: reference.bits))
                use(cell.bits, .cell, call.site, bit / 8)
                use(reference.bits, .reference, call.site, bit % 8)
            }
        }
    }
}

// MARK: - What an instantiation function stores (§5.9)

/// A fact of a row of `filled`. Texts are compared by their bytes.
indirect enum SDFact: Equatable, Sendable {
    struct Field: Equatable, Sendable {
        var key: String
        var value: SDFact
    }

    /// A text is compared by its bytes: `SMBytes`.
    case text(SMBytes), number(UInt64), list([SDFact]), fields([Field]), bool(Bool), null

    static func string(_ value: String) -> SDFact { .text(SMBytes(value)) }
    static func address(_ value: UInt64) -> SDFact { .string("0x" + String(value, radix: 16)) }
    static func object(_ pairs: [(String, SDFact)]) -> SDFact { .fields(pairs.map { .init(key: $0.0, value: $0.1) }) }

    var json: SMJSON {
        switch self {
        case .text(let value): .string(value.string)
        case .number(let value): .integer(value)
        case .bool(let value): .bool(value)
        case .list(let values): .list(values) { $0.json }
        case .fields(let fields): .fields(fields.map { ($0.key, $0.value.json) })
        case .null: .null
        }
    }
}

/// What the walk needs beside the program.
struct SDFillFacts {
    /// The protocol conformance descriptors of the image.
    let conformances: Set<UInt64>
    let conditions: (UInt64) -> Int
    /// Whether the file holds zero in the writable 8 bytes at an address; nil when they are none.
    let cacheZero: (UInt64) -> Bool?
}

private struct SDSigned: Hashable {
    let address: UInt64
    let key: UInt32
    let discriminator: UInt64?
}

/// A call of a helper before its getter, as a row describes it.
private struct SDHelperCall: Equatable {
    let place: UInt64
    let symbol: SMBytes?
    let target: UInt64
    var arguments: [SDFact.Field] = []

    var fields: [(String, SDFact)] {
        [("call", .address(place)), symbol.map { ("symbol", SDFact.text($0)) } ?? ("address", .address(target)),
         ("arguments", .fields(arguments))]
    }
}

/// What `swift_getWitnessTable` was given on one way through a helper.
private struct SDGetter: Equatable {
    let conformance, metadata, arguments: SDValue?
    let place: UInt64
    let calls: [SDHelperCall]
    let stack: [SDFact]
}

extension SDAddressFlow {
    private static let getterName = "swift_getWitnessTable"
    /// §5.9: instructions of all ways through a helper.
    private static let helperSteps = 256
    /// §5.9: the registers in which a function that a helper calls can receive the table.
    private static let givenRegisters = [0, 1, 2, 3, 4, 5, 6, 7, 8, 20]

    private struct FillTables {
        var signed: [SDSigned] = []
        var calls: [SDHelperCall] = []
        var rows: [[SDFact.Field]] = []

        mutating func signedValue(_ value: SDSigned) -> SDValue {
            let position = signed.firstIndex(of: value) ?? signed.count
            if position == signed.count { signed.append(value) }
            return SDValue(tag: .authed, bits: UInt64(position))
        }

        mutating func call(_ value: SDHelperCall) -> SDValue {
            let position = calls.firstIndex(of: value) ?? calls.count
            if position == calls.count { calls.append(value) }
            return SDValue(tag: .called, bits: UInt64(position))
        }

        mutating func row(_ pairs: [(String, SDFact)]) -> SDValue {
            let value = pairs.map { SDFact.Field(key: $0.0, value: $0.1) }
            let position = rows.firstIndex(of: value) ?? rows.count
            if position == rows.count { rows.append(value) }
            return SDValue(tag: .filledRow, bits: UInt64(position))
        }

        /// The address that a value is, signed or not; nil for every other value, such as the word that was read
        /// at an address (`size`). No other place says when a value is an address.
        func address(_ value: SDValue?) -> UInt64? {
            switch value?.tag {
            case .address?, .signed?: value?.bits
            case .authed?: signed[Int(value!.bits)].address
            default: nil
            }
        }

        /// `PACIA` to `PACDB` with a register, and their forms with zero, keep the address that is signed.
        mutating func sign(_ state: inout State, _ word: UInt32) -> Bool {
            guard word & 0xffff_f000 == 0xdac1_0000 || word & 0xffff_f3e0 == 0xdac1_23e0 else { return false }
            let register = Int(word & 31)
            let held = state.registers[register]
            guard register != 31, held.tag == .address || held.tag == .signed else { return false }
            let modifier = Int(word >> 5 & 31)
            var discriminator: UInt64?
            if word & 0x2000 != 0 {
                discriminator = 0
            } else if modifier != 31, state.registers[modifier].tag == .constant {
                discriminator = state.registers[modifier].bits
            }
            state.registers[register] = signedValue(.init(address: held.bits, key: word >> 10 & 3,
                                                          discriminator: discriminator))
            return true
        }
    }

    private static func endsWithMc(_ symbol: String) -> Bool { symbol.utf8.suffix(2).elementsEqual("Mc".utf8) }

    private static func clearAfterCall(_ state: inout State, _ result: SDValue) {
        for register in 0...18 { state.registers[register] = .unknown }
        state.registers[30] = .unknown
        state.forgetSlotsAboveLow()
        state.registers[0] = result
    }

    /// The symbol that `x0` of a getter is bound to, when it ends in `Mc`.
    private func descriptorSymbol(_ value: SDValue?) -> String? {
        guard let value, value.tag == .bound else { return nil }
        let bound = bounds.values[Int(value.bits)]
        guard bound.offset == 0, let symbol = program.symbols[bound.slot], Self.endsWithMc(symbol) else { return nil }
        return symbol
    }

    /// §5.9: what the local helper at function `number` returns, when every way to a return gives either the
    /// content of one word C that is not zero, or the result of `swift_getWitnessTable` which it stored to C.
    /// `caller` holds the values of x0 to x8 and x20 at the call, by register.
    private mutating func helper(_ number: Int, caller: [SDValue], _ facts: SDFillFacts, _ tables: inout FillTables,
                                 _ work: inout SMWork) throws -> (reason: String?, row: [(String, SDFact)]) {
        let body = program.body(number), count = body.instructions.count
        struct Way {
            var index: Int
            var state: State
            var tested: Bool?
            var given: SDGetter?
            var stored: Bool
            var calls: [SDHelperCall]
        }
        var entry = State.entry
        for register in [8, 20] { entry.registers[register] = SDValue(tag: .entry, bits: UInt64(register)) }
        var pending = [Way(index: 0, state: entry, tested: nil, given: nil, stored: false, calls: [])]
        var steps = 0
        var caches = Set<UInt64>()
        var getters: [SDGetter] = []
        func failed(_ reason: String) -> (String?, [(String, SDFact)]) { (reason, []) }
        /// A value of the helper in terms of the instantiator's.
        func passed(_ value: SDValue?) -> SDValue? {
            guard let value, value.tag != .unknown else { return nil }
            if value.tag == .entry {
                let found = caller[Int(value.bits)]
                return found.tag == .unknown ? nil : found
            }
            return value
        }
        /// A value that the getter is given. What an earlier helper returned says nothing here.
        func asGiven(_ value: SDValue?) -> SDValue? { value?.tag == .filledRow ? SDValue.unknown : value }
        /// A value as a description states it, or nil when it is not proven.
        func stated(_ raw: SDValue?) -> SDFact? {
            guard let value = passed(raw) else { return nil }
            switch value.tag {
            case .constant: return .number(value.bits)
            case .address, .signed, .authed: return tables.address(value).map { SDFact.address($0) }
            case .called: return .object([("resultOf", .address(tables.calls[Int(value.bits)].place))])
            case .entry: return value.bits < 3 ? .string("entry(x\(value.bits))") : nil
            default: return nil
            }
        }
        while var way = pending.popLast() {
            while true {
                steps += 1
                if steps > Self.helperSteps { return failed("helperTooLong") }
                guard way.index >= 0, way.index < count else { return failed("helperLeaves") }
                try work.add(8)
                let instruction = body.instructions[way.index]
                let place = body.address(way.index), word = instruction.word
                let rt = Int(word & 31), rn = Int(word >> 5 & 31)
                way.index += 1
                if !instruction.isData, let effect = instruction.effect {
                    if effect.kind == .return {
                        let value = way.state.registers[0]
                        guard value.tag == .cached && way.tested == false || value.tag == .getterResult && way.stored
                        else { return failed("helperResult") }
                        break
                    }
                    if effect.kind == .trap { break }
                } else {
                    return failed("helperUnreadWord")
                }
                let effect = instruction.effect!
                if effect.kind == .branchRegister { return failed("helperIndirectBranch") }
                if effect.kind == .branch {
                    guard let target = effect.target, let at = body.index(of: target), at > 0 else {
                        return failed("helperLeaves")
                    }
                    way.index = at
                } else if effect.kind == .branchIf {
                    // Only `CBZ` and `CBNZ` of the word that was loaded from C.
                    guard word & 0xfe00_0000 == 0xb400_0000, way.state.registers[rt].tag == .cached,
                          way.tested == nil, let target = effect.target else { return failed("helperBranch") }
                    guard let at = body.index(of: target), at > 0 else { return failed("helperLeaves") }
                    let nonzero = word >> 24 & 1 != 0 ? at : way.index
                    let zero = word >> 24 & 1 != 0 ? way.index : at
                    var empty = way
                    empty.index = zero
                    empty.state.registers[rt] = .unknown
                    empty.tested = true
                    pending.append(empty)
                    way.index = nonzero
                    way.tested = false
                } else if effect.kind == .call || effect.kind == .callRegister {
                    let result: SDValue
                    // A function that gets the table is a reason: no call of the helper may receive it.
                    let handed = Self.givenRegisters.contains { passed(way.state.registers[$0])?.tag == .newTable }
                    if effect.kind == .call, let target = effect.target,
                       program.stubNames[target]?.utf8.elementsEqual(Self.getterName.utf8) == true {
                        if way.tested != true || way.given != nil {
                            return failed(way.tested == nil ? "helperNoTest" : "helperGetterPlace")
                        }
                        let first = passed(way.state.registers[0]), second = way.state.registers[1]
                        if !way.calls.isEmpty && second.tag != .called { return failed("helperMetadata") }
                        let array = asGiven(way.state.registers[2]) ?? .unknown
                        if handed || array.tag == .stack && way.state.slots.contains(where: {
                            $0.offset >= Int64(bitPattern: array.bits) && passed($0.value)?.tag == .newTable
                        }) {
                            return failed("helperTablePassed")
                        }
                        var stack: [SDFact] = []
                        if array.tag == .stack, let known = tables.address(first), facts.conformances.contains(known) {
                            for i in 0..<facts.conditions(known) {
                                let held = way.state.slot(Int64(bitPattern: array.bits) &+ Int64(8 * i))
                                stack.append(stated(held) ?? .null)
                            }
                        }
                        way.given = SDGetter(conformance: asGiven(first), metadata: asGiven(second), arguments: array,
                                             place: place,
                                             calls: way.calls, stack: stack)
                        result = SDValue(tag: .getterResult, bits: 0)
                    } else {
                        let target: SDValue? = effect.kind == .call
                            ? effect.target.map { SDValue(tag: .address, bits: $0) }
                            : passed(way.state.registers[Int(effect.rn ?? 31)])
                        let address = tables.address(target)
                        let symbol = address.flatMap { program.stubNames[$0] }
                        guard let address, symbol != nil || program.function(at: address) != nil else {
                            return failed(effect.kind == .callRegister ? "helperIndirectCall" : "helperOtherCall")
                        }
                        if way.tested != true || way.given != nil {
                            return failed(way.tested == nil ? "helperNoTest" : "helperOtherCall")
                        }
                        if handed { return failed("helperTablePassed") }
                        // No call gets an address of the frame.
                        if (0..<8).contains(where: { way.state.registers[$0].tag == .stack }) {
                            return failed("helperFrameGiven")
                        }
                        var call = SDHelperCall(place: place, symbol: symbol.map { SMBytes($0) }, target: address)
                        for register in 0..<4 {
                            if let value = stated(way.state.registers[register]) {
                                call.arguments.append(.init(key: "x\(register)", value: value))
                            }
                        }
                        way.calls.append(call)
                        result = tables.call(call)
                    }
                    Self.clearAfterCall(&way.state, result)
                } else if word & 0xffff_fc00 == 0xc8df_fc00 || word & 0xffff_fc00 == 0xc89f_fc00
                            || (word & 0xffc0_0000 == 0xf940_0000 || word & 0xffc0_0000 == 0xf900_0000)
                            && way.state.registers[rn].tag != .stack {
                    let load = word & 0x0040_0000 != 0
                    let offset = word & 0x0100_0000 != 0 ? UInt64(word >> 10 & 0xfff) * 8 : 0
                    // A signed address is not one that a load can go through.
                    let base = passed(way.state.registers[rn])
                    let from = base?.tag == .page ? base?.bits : base?.tag == .authed ? nil : tables.address(base)
                    guard let from else { return failed("helperCacheAddress") }
                    caches.insert(from &+ offset)
                    if caches.count > 1 { return failed("helperCacheDiffers") }
                    if load {
                        if way.tested != nil { return failed("helperLoad") }
                        way.state.registers[rt] = SDValue(tag: .cached, bits: 0)
                    } else {
                        if way.state.registers[rt].tag != .getterResult { return failed("helperStore") }
                        way.stored = true
                    }
                } else if [.load, .store, .update].contains(effect.kind),
                          effect.rn.map({ way.state.registers[Int($0)].tag != .stack }) ?? true {
                    return failed(effect.kind != .load ? "helperStore" : "helperLoad")
                } else if word & 0xffff_ffe0 == 0xaa1f_03e0 {
                    way.state.registers[rt] = SDValue(tag: .constant, bits: 0)
                } else if !tables.sign(&way.state, word) {
                    step(instruction, place, &way.state)
                }
            }
            if let given = way.given { getters.append(given) }
        }
        guard let found = getters.first, let cache = caches.first else { return failed("helperNoGetter") }
        if getters.contains(where: { $0 != found }) { return failed("helperGetterDiffers") }
        guard let zero = facts.cacheZero(cache) else { return failed("helperCacheAddress") }
        var keys: [(String, SDFact)] = [
            ("form", .string("cachedWitnessTable")), ("helper", .address(body.start)), ("cache", .address(cache)),
            ("cacheZero", .bool(zero)), ("getter", .address(found.place))]
        if let address = tables.address(found.conformance), facts.conformances.contains(address) {
            keys += [("conformance", .address(address)), ("conditions", .number(UInt64(facts.conditions(address))))]
        } else if let symbol = descriptorSymbol(found.conformance) {
            keys.append(("conformanceSymbol", .string(symbol)))
        }
        if found.calls.count > 1 { keys.append(("calls", .list(found.calls.map { .object($0.fields) }))) }
        let metadata = found.metadata ?? .unknown
        let afterCall = metadata.tag == .called
        if afterCall {
            var fields: [(String, SDFact)] = [("from", .string("accessor"))]
            let call = tables.calls[Int(metadata.bits)]
            fields += call.fields
            if let request = call.arguments.first(where: { $0.key.utf8.elementsEqual("x0".utf8) }), case .number = request.value {
                fields.append(("request", request.value))
            }
            keys.append(("metadata", .object(fields)))
        } else if passed(metadata) == SDValue(tag: .entry, bits: 1) {
            keys.append(("metadata", .object([("from", .string("entry(x1)"))])))
        } else {
            return failed("helperMetadata")
        }
        let arguments = passed(found.arguments)
        if arguments == SDValue(tag: .constant, bits: 0) {
            keys.append(("arguments", .string("none")))
        } else if arguments == SDValue(tag: .entry, bits: 2) {
            keys.append(("arguments", .string("entry(x2)")))
        } else if !found.stack.isEmpty {
            keys += [("arguments", .string("stackArray")), ("argumentWords", .list(found.stack))]
        } else {
            let left = (found.arguments ?? .unknown).tag == .unknown && afterCall
            keys.append(("argumentsReason", .string(left ? "leftByCall" : "notStated")))
        }
        return (nil, keys)
    }

    /// §5.9: what the instantiation function at `start` stores in the words 1 to `words` - 1 of the table that it
    /// receives in x0.
    static func filled(_ program: SDProgram, start: UInt64, words: Int, _ facts: SDFillFacts, _ work: inout SMWork)
        throws -> (reason: String?, rows: [[SDFact.Field]]) {
        var flow = SDAddressFlow(program)
        return try flow.fill(start, words, facts, &work)
    }

    private mutating func fill(_ start: UInt64, _ words: Int, _ facts: SDFillFacts, _ work: inout SMWork)
        throws -> (reason: String?, rows: [[SDFact.Field]]) {
        guard let number = program.function(at: start) else { return ("notAFunction", []) }
        let body = program.body(number), count = body.instructions.count
        let table = SDValue(tag: .entry, bits: 0), metadata = SDValue(tag: .entry, bits: 1)
        var tables = FillTables()
        typealias Stored = [Int: [SDFact.Field]]
        // States are kept where a block starts only; inside a block one state runs on.
        var leaders: Set<Int> = [0], looped = false
        for i in 0..<count {
            let instruction = body.instructions[i]
            guard !instruction.isData, let effect = instruction.effect,
                  effect.kind == .branch || effect.kind == .branchIf else { continue }
            if let target = effect.target {
                if let at = body.index(of: target) { leaders.insert(at) }
                looped = looped || target <= body.address(i)
            }
            if effect.kind == .branchIf { leaders.insert(i + 1) }
        }
        var incoming: [Int: (state: State, stored: Stored)] = [0: (State.entry, [:])]
        var pending = SDLowest()
        pending.insert(0)
        var returned: Stored?
        /// The words that two ways store: a row stands when both have it.
        func joined(_ one: Stored, _ other: Stored) -> Stored {
            var found: Stored = [:]
            for key in Set(one.keys).union(other.keys) {
                if let a = one[key], a == other[key] {
                    found[key] = a
                } else {
                    found[key] = [.init(key: "index", value: .number(UInt64(key))),
                                  .init(key: "reason", value: .string("notOnEveryWay"))]
                }
            }
            return found
        }
        while var index = pending.remove() {
            if index >= count { return ("leaves", []) }
            var (state, stored) = incoming[index]!
            if looped {
                try work.add(state.slots.count + stored.count)
            } else {
                incoming[index] = nil  // every block that leads here was read
            }
            var owned = false  // a copy of `stored` is charged before its first change
            var successors: [Int]?
            while true {
                if index >= count { return ("leaves", []) }
                try work.add(8)
                let instruction = body.instructions[index]
                let place = body.address(index)
                guard !instruction.isData, let effect = instruction.effect else { return ("unreadWord", []) }
                successors = nil
                if effect.kind == .return {
                    if let returned { try work.add(returned.count + stored.count) }
                    returned = returned.map { joined($0, stored) } ?? stored
                    successors = []
                    break
                }
                if effect.kind == .trap {
                    successors = []
                    break
                }
                if effect.kind == .branchRegister || effect.kind == .callRegister { return ("indirectBranch", []) }
                let getter = effect.kind == .call && effect.target.map({
                    program.stubNames[$0]?.utf8.elementsEqual(Self.getterName.utf8) == true }) == true
                if effect.kind == .branch || effect.kind == .branchIf {
                    guard let target = effect.target, let at = body.index(of: target), at > 0 else { return ("leaves", []) }
                    successors = effect.kind == .branch ? [at] : [index + 1, at]
                } else if effect.kind == .call && !getter {
                    guard let target = effect.target, let other = program.function(at: target) else {
                        return ("otherCall", [])
                    }
                    for register in 0..<8 where state.registers[register].tag == .stack {
                        let from = Int64(bitPattern: state.registers[register].bits)
                        if state.slots.contains(where: { $0.offset >= from && $0.value == table }) {
                            return ("otherCall", [])  // the callee gets the table
                        }
                    }
                    // A register may still hold the table. The summary refuses a helper that hands it on.
                    var caller = [SDValue](repeating: .unknown, count: 32)
                    for register in Self.givenRegisters {
                        let value = state.registers[register]
                        caller[register] = value == table ? SDValue(tag: .newTable, bits: 0) : value
                    }
                    let found = try helper(other, caller: caller, facts, &tables, &work)
                    if let reason = found.reason { return (reason, []) }
                    Self.clearAfterCall(&state, tables.row(found.row + [("call", .address(place))]))
                } else if effect.kind == .call {
                    let first = state.registers[0], second = state.registers[1], array = state.registers[2]
                    var leaves = first == table || second == table || array == table
                    if array.tag == .stack {
                        let from = Int64(bitPattern: array.bits)
                        leaves = leaves || state.slots.contains { $0.offset >= from && $0.value == table }
                    }
                    if leaves { return ("tableLeaves", []) }
                    var row: [(String, SDFact)] = []
                    if let address = tables.address(first), facts.conformances.contains(address) {
                        row.append(("conformance", .address(address)))
                    } else if let symbol = descriptorSymbol(first) {
                        row.append(("conformanceSymbol", .string(symbol)))
                    }
                    var result = SDValue.unknown
                    if !row.isEmpty {
                        row += [("form", .string("witnessTable")), ("call", .address(place))]
                        if second == metadata { row.append(("metadata", .string("entry(x1)"))) }
                        result = tables.row(row)
                    }
                    Self.clearAfterCall(&state, result)
                } else if [.load, .store, .update].contains(effect.kind), effect.kind != .load,
                          effect.rn.map({ state.registers[Int($0)].tag != .stack }) ?? true {
                    // A sum with an entry value is not kept, so the table is reached from `entry(x0)` alone.
                    guard let rn = effect.rn, state.registers[Int(rn)] == table, effect.kind == .store, !effect.vector,
                          effect.width == 8, effect.registerCount == 1, effect.step == 0, let offset = effect.offset
                    else { return ("unknownStore", []) }
                    if offset % 8 != 0 || offset < 8 || Int(offset) >= 8 * words { return ("outsidePattern", []) }
                    let register = Int(effect.firstRegister)
                    let value = register == 31 ? SDValue.unknown : state.registers[register]
                    if value == table { return ("tableLeaves", []) }
                    let word = Int(offset) / 8
                    var row: [SDFact.Field] = [.init(key: "index", value: .number(UInt64(word))),
                                               .init(key: "from", value: .address(place))]
                    if value.tag == .filledRow {
                        row += tables.rows[Int(value.bits)]
                    } else {
                        row.append(.init(key: "reason", value: .string("storedValue")))
                    }
                    if !owned {
                        try work.add(stored.count)
                        owned = true
                    }
                    stored[word] = row
                } else if !tables.sign(&state, instruction.word) {
                    step(instruction, place, &state)
                }
                if successors != nil { break }
                index += 1
                if leaders.contains(index) {
                    successors = [index]
                    break
                }
            }
            let next = successors ?? []
            for (n, successor) in next.enumerated() {
                if n + 1 < next.count { try work.add(state.slots.count + stored.count) }
                if var held = incoming[successor] {
                    try work.add(held.state.slots.count + held.stored.count)
                    let merged = joined(held.stored, stored)
                    let changed = held.state.meet(state)
                    if !changed && merged == held.stored { continue }
                    incoming[successor] = (held.state, merged)
                } else {
                    incoming[successor] = (state, stored)
                }
                pending.insert(successor)
            }
        }
        guard let returned else { return ("noReturn", []) }
        return (nil, returned.keys.sorted().map { returned[$0]! })
    }
}

/// Word indexes that are still to be read, each once, lowest first.
private struct SDLowest {
    private var heap: [Int] = []
    private var queued = Set<Int>()

    mutating func insert(_ value: Int) {
        guard queued.insert(value).inserted else { return }
        heap.append(value)
        var child = heap.count - 1
        while child > 0, heap[child] < heap[(child - 1) / 2] {
            heap.swapAt(child, (child - 1) / 2)
            child = (child - 1) / 2
        }
    }

    mutating func remove() -> Int? {
        guard let lowest = heap.first else { return nil }
        queued.remove(lowest)
        let last = heap.removeLast()
        if !heap.isEmpty {
            heap[0] = last
            var parent = 0
            while true {
                var least = parent
                for child in [2 * parent + 1, 2 * parent + 2] where child < heap.count && heap[child] < heap[least] {
                    least = child
                }
                if least == parent { break }
                heap.swapAt(parent, least)
                parent = least
            }
        }
        return lowest
    }
}
