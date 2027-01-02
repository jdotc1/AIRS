/// Slot flow `swift-slot-flow-v14` (contract §3): the blocks, order, meet, stack slots and calls of the
/// static data flow with other values.

/// The registers x0 to x7 before a direct branch: the term of each, 0 for nothing known, and bit n of `marked`
/// when xn has a mark or is built on a term that has one.
struct SCPassing {
    var terms = SIMD8<Int32>()
    var marked: UInt8 = 0
}

struct SCFlow {
    private struct Slot: Equatable {
        let offset: Int64
        var value: SCValue
        /// The stores that a path ends with, ascending.
        var stores: [UInt64]
    }

    private struct State {
        var registers = InlineArray<32, SCValue>(repeating: SCValue())
        var slots: [Slot] = []
        /// The largest number stands for none.
        var low = Int64.max
        /// `low` below every slot.
        static let below = Int64.min / 2
        /// Bit n: the slot at 8 n still holds the argument that it held at the entry, and is not in `slots`.
        var arguments: UInt64 = 0
        /// §8.1, `contextKeepsTables`: the slots of the async context; empty in every other reading.
        var context = SCContextSlots()
        /// §8.2: set for the second reading alone, and changed with the registers and slots here.
        var signs: SCSigns?

        /// The bit of the slot at `offset`, or 0.
        static func argument(_ offset: Int64) -> UInt64 {
            offset >= 0 && offset < Int64(SCTerms.stackArguments * 8) && offset % 8 == 0 ? 1 << UInt64(offset / 8) : 0
        }

        /// Forgets the arguments on the stack whose slots `lost` says.
        mutating func forgetArguments(_ lost: (Int64) -> Bool) {
            var bits = arguments
            while bits != 0 {
                let index = bits.trailingZeroBitCount
                bits &= bits - 1
                if lost(Int64(index * 8)) { arguments &= ~(1 << UInt64(index)) }
            }
        }

        mutating func forgetSlots() {
            slots.removeAll()
            arguments = 0
            signs?.slots.removeAll()
        }

        private static func entry(_ offset: Int64) -> Slot {
            Slot(offset: offset, value: SCValue(term: SCTerms.stackArgument(Int(offset / 8))), stores: [])
        }

        mutating func forgetAll() {
            registers = InlineArray<32, SCValue>(repeating: SCValue())
            context = SCContextSlots()
            forgetSlots()
            signs?.forgetAll()
        }

        mutating func forgetSlotsAboveLow(keeping kept: Set<Int64> = []) {
            guard low != .max else { return }
            slots.removeAll { $0.offset > low &- 8 && !kept.contains($0.offset) }
            signs?.slots.removeAll { $0.offset > low &- 8 && !kept.contains($0.offset) }
            let first = low &- 8
            if arguments != 0 { forgetArguments { $0 > first } }
        }

        /// A value that may be a frame address moves by `bytes`.
        mutating func lower(_ bytes: Int64) {
            if bytes < 0, low != .max, low != Self.below { low &+= bytes }
        }

        /// Keeps what both states say, and an address of the frame that they do not both hold without its
        /// number (D §4.2). True when this state changed.
        mutating func meet(_ other: State, _ reloads: inout SCReloads, _ terms: inout SCTerms) -> Bool {
            var changed = false
            var lowest = other.low
            let unnumbered = SCValue(term: SCTerms.frame)
            /// Whether the two terms differ and one is of the frame; `lowest` takes their numbers.
            func framed(_ mine: Int32, _ theirs: Int32) -> Bool {
                if mine == theirs { return false }
                var found = false
                for term in [mine, theirs] {
                    if case .stack(let value) = terms[term] { lowest = min(lowest, value); found = true }
                    if term == SCTerms.frame { found = true }
                }
                return found
            }
            for register in 0..<32 {
                if framed(registers[register].term, other.registers[register].term) {
                    if registers[register] != unnumbered { registers[register] = unnumbered; changed = true }
                } else if terms.isContextMix(registers[register].term, other.registers[register].term) {
                    let some = SCValue(term: terms.number(.inContext))
                    if registers[register] != some { registers[register] = some; changed = true }
                } else if registers[register].term != 0, registers[register] != other.registers[register] {
                    let mine = registers[register].term, theirs = other.registers[register].term
                    let term = mine == theirs ? mine : terms.merge(mine, theirs)
                    if term == 0 {
                        registers[register] = SCValue()
                        changed = true
                    } else {
                        if term != mine { registers[register].term = term; changed = true }
                        if registers[register].meet(other.registers[register], &reloads) { changed = true }
                    }
                }
            }
            var mixed: [Int64] = []
            /// The slots that only some paths give an address of the context (§8.1), but none of the frame.
            var some: [Int64] = []
            for slot in slots {
                let theirs = other.slot(slot.offset)?.value.term ?? 0
                if framed(slot.value.term, theirs) { mixed.append(slot.offset) }
                else if terms.isContextMix(slot.value.term, theirs) { some.append(slot.offset) }
            }
            for slot in other.slots where !slots.contains(where: { $0.offset == slot.offset }) {
                let mine = self.slot(slot.offset)?.value.term ?? 0
                if terms.isContextMix(mine, slot.value.term) && !framed(mine, slot.value.term) { some.append(slot.offset) }
            }
            for slot in other.slots where !slots.contains(where: { $0.offset == slot.offset })
                && framed(self.slot(slot.offset)?.value.term ?? 0, slot.value.term) {
                mixed.append(slot.offset)
            }
            for offset in mixed {
                if let position = slots.firstIndex(where: { $0.offset == offset }) {
                    if slots[position].value != unnumbered {
                        slots[position] = Slot(offset: offset, value: unnumbered, stores: [])
                        changed = true
                    }
                } else {
                    let position = slots.firstIndex { $0.offset > offset } ?? slots.count
                    slots.insert(Slot(offset: offset, value: unnumbered, stores: []), at: position)
                    changed = true
                }
                arguments &= ~Self.argument(offset)
            }
            for offset in some {
                let value = SCValue(term: terms.number(.inContext))
                if let position = slots.firstIndex(where: { $0.offset == offset }) {
                    if slots[position].value != value {
                        slots[position] = Slot(offset: offset, value: value, stores: [])
                        changed = true
                    }
                } else {
                    let position = slots.firstIndex { $0.offset > offset } ?? slots.count
                    slots.insert(Slot(offset: offset, value: value, stores: []), at: position)
                    changed = true
                }
                arguments &= ~Self.argument(offset)
            }
            if !slots.isEmpty {
                var kept: [Slot] = []
                var theirs = 0
                for var slot in slots {
                    if slot.value.term == SCTerms.frame || terms[slot.value.term] == .inContext {
                        kept.append(slot)
                        continue
                    }
                    while theirs < other.slots.count, other.slots[theirs].offset < slot.offset { theirs += 1 }
                    var match: Slot?
                    if theirs < other.slots.count, other.slots[theirs].offset == slot.offset {
                        match = other.slots[theirs]
                    } else if other.arguments & Self.argument(slot.offset) != 0 {
                        match = Self.entry(slot.offset)
                    }
                    guard let match else { changed = true; continue }
                    if match.value.term != slot.value.term {
                        let term = terms.merge(slot.value.term, match.value.term)
                        if term == 0 { changed = true; continue }
                        if term != slot.value.term { slot.value.term = term; changed = true }
                    }
                    if slot.value.meet(match.value, &reloads) { changed = true }
                    if slot.stores != match.stores {
                        let joined = Set(slot.stores).union(match.stores).sorted()
                        if joined != slot.stores { slot.stores = joined; changed = true }
                    }
                    kept.append(slot)
                }
                slots = kept
            }
            var alone = arguments & ~other.arguments
            if alone != 0 {
                arguments &= other.arguments
                changed = true
                // A path that stored the same argument there again keeps it.
                while alone != 0 {
                    let offset = Int64(alone.trailingZeroBitCount * 8)
                    alone &= alone - 1
                    let entry = Self.entry(offset)
                    guard let match = other.slots.first(where: { $0.offset == offset }),
                          match.value.term == entry.value.term else { continue }
                    var slot = entry
                    slot.stores = match.stores
                    let position = slots.firstIndex { $0.offset > offset } ?? slots.count
                    slots.insert(slot, at: position)
                }
            }
            if lowest < low { low = lowest; changed = true }
            if !context.slots.isEmpty && context.meet(other.context, &reloads, &terms) { changed = true }
            return changed
        }

        /// §8.1: the slots above `low` that hold a value table, or the metadata's word in front of which it was
        /// loaded.
        func spilledTables(_ terms: SCTerms) -> Set<Int64> {
            guard low != .max else { return [] }
            var found = Set<Int64>()
            for slot in slots where slot.offset > low &- 8 {
                guard case .load(let base, _, let offset, _) = terms[slot.value.term],
                      !terms.isJoined(slot.value.term) else { continue }
                if offset != -8 { guard case .load(_, _, -8, _) = terms[base] else { continue } }
                found.insert(slot.offset)
            }
            return found
        }

        /// Whether a call with these registers is handed the bytes of the slot at `offset`.
        static func isHanded(_ offset: Int64, _ registers: InlineArray<32, SCValue>,
                                     _ terms: SCTerms) -> Bool {
            for register in [0, 1, 2, 3, 4, 5, 6, 7, 20] {
                if case .stack(let address) = terms[registers[register].term], address <= offset,
                   address > offset &- 40 { return true }
            }
            return false
        }

        func slot(_ offset: Int64) -> Slot? {
            slots.first { $0.offset == offset } ?? (arguments & Self.argument(offset) != 0 ? Self.entry(offset) : nil)
        }

        mutating func forget(from offset: Int64, bytes: Int) {
            slots.removeAll { $0.offset > offset &- 8 && $0.offset < offset &+ Int64(bytes) }
            signs?.forget(from: offset, bytes: bytes)
            if arguments != 0 { forgetArguments { $0 > offset &- 8 && $0 < offset &+ Int64(bytes) } }
        }

        mutating func keep(_ value: SCValue, at offset: Int64, store: UInt64) {
            if value.term == 0 { return }
            let position = slots.firstIndex { $0.offset > offset } ?? slots.count
            // Nothing is said of what an address without its number came through.
            slots.insert(Slot(offset: offset, value: value, stores: value.term == SCTerms.frame ? [] : [store]),
                         at: position)
        }
    }

    private struct Results {
        var values: [(register: Int, value: SCValue)] = []
        mutating func add(_ register: Int, _ value: SCValue) { values.append((register, value)) }
    }

    private struct Callee {
        let short: SDBody?
        /// The registers of x19 to x29 that it restores, asked of those that the flow walks through.
        let restores: UInt32
    }

    /// `var` for the switch of §8.1.
    var program: SDProgram
    /// The metadata accessors of the descriptors, the symbols of the stubs and the metadata addresses.
    private let accessors: [UInt64: SCType?]
    private let stubs: [UInt64: String]
    /// The stubs of the coroutine accessors of other images (§3).
    private let resumes: Set<UInt64>
    private let metadata: [UInt64: SCType]
    /// The descriptors of the classes of this image.
    private let classes: Set<UInt64>
    /// The starts and ends of the proven witness tables, ascending.
    private let witnesses: [(start: UInt64, end: UInt64)]
    /// The table jumps, by the address of the `BR`.
    private let tableJumps: [UInt64: SCTableJump]
    /// The possible cases of each plain `BR` that can be an open switch.
    private let possible: [UInt64: (key: SCCaseKey, targets: [UInt64])]
    /// The functions whose calls are kept.
    /// The functions whose calls are noted (§5.2), set once they are known.
    var watched: Set<UInt64> = []
    /// `swift-parameter-calls` §3: the targets of the direct branches before which x0 to x7 are kept, and those
    /// registers by the address of the branch. Both are empty in every other reading.
    var passingTargets: Set<UInt64> = []
    var passing: [UInt64: SCPassing] = [:]
    /// The open switches of the functions read so far.
    private(set) var openSwitches = Set<UInt64>()
    private(set) var calls: [SCCall] = []
    var terms = SCTerms()
    private(set) var marks: [SCMark] = [SCMark(key: 0, modifier: 0)]
    private var markPositions: [SCMark: Int32] = [:]
    private var callees: [Int: Callee] = [:]
    private var resolved: [UInt64: String?] = [:]
    private var records = false
    private var sites: [SCSite] = []
    var reloads = SCReloads()
    private(set) var sources: [SCSource] = []
    private var sourcePositions: [SCSource: Int32] = [:]
    /// The call of the function that is being followed, also inside a short callee of it.
    private var callPlace: UInt64 = 0
    /// The last word of the block that wrote the flags, with no call behind it.
    private var flagPlace: UInt64?
    /// The words whose flags an `either` has been made of.
    private var selectFlags = Set<UInt64>()
    /// The function that each `BL` with `returned` terms leads to, and the `BL`s of `__Block_copy`.
    private(set) var returnedTargets: [UInt64: UInt64] = [:]
    private(set) var blockCopies = Set<UInt64>()
    /// The loads whose base is SP or x29 or holds an address in the frame or in a sized stack block.
    private(set) var framedLoads = Set<UInt64>()
    /// §5.4, kept memory: what is noted of each function, by its start.
    private(set) var keptNotes: [UInt64: SCKeptNotes] = [:]
    /// Those of the function at hand, noted in the recording pass of its run alone, not along one way (§5.5).
    private var runNotes = SCKeptNotes()
    private var notesKept = false
    /// §3: the pairs of loads of the functions read so far, by the address of the first.
    private(set) var paired: [UInt64: SCPairedLoad] = [:]
    /// By the start of a function, the positions that a branch or a case leads to.
    private(set) var led: [UInt64: Set<Int>] = [:]
    /// The address that a metadata term was first read from.
    private(set) var metadataAddresses: [SCType: UInt64] = [:]
    /// Of the function: where it returns or branches to another function (§5.4).
    private(set) var exits: [SCExit] = []
    /// Whether the function is async (§3, async returns).
    private var returnsAsync = false
    /// The functions that F gives an `asyncRecord` or lists as async parts.
    private let asynchronous: Set<UInt64>
    /// The registers in which each metadata accessor of this image takes a type.
    private let generics: [UInt64: Int]
    /// Of the function: the terms that it uses as metadata, and the tables whose size word is the size of a
    /// stack block (§5.3).
    /// A use in a callee that the flow walks through stands at the BL that begins the walk, and counts behind
    /// a site only when no other call stands before it in the walk.
    private(set) var used: [(position: Int, value: SCValue, behind: Bool)] = []
    private(set) var sized: [(position: Int, table: SCValue, behind: Bool)] = []
    private(set) var graph = SCGraph()
    /// Whether the words that are followed are those of a callee, and the functions that are the mangled
    /// name helper.
    private var inCallee = false
    private var walkedCall = false
    /// The numbers of the places of the calls inside walks, by the `BL`s that lead to each and its call word.
    private var walkedPlaces: [[UInt64]: UInt64] = [:]
    /// The words of the functions that the walk at hand has gone through.
    private var walked: [Range<UInt64>] = []
    private let helpers: Set<UInt64>
    private let arm64e: Bool
    private var isAsync = false
    private var kept = SCKeptRegisters()
    private var quiet = Set<UInt64>()
    /// The `SUB` words whose result is written to SP (`SCStack.isBlockWord`).
    private var blockWords = Set<UInt64>()
    private var spared: [UInt64: SCStack.Spared] = [:]
    /// The words of `spared` whose address did serve, and the calls that read the register after all.
    private var served = Set<UInt64>()
    private var reading = Set<UInt64>()
    private var everyCallReadsX8 = false
    /// §8.1, `calleeKeepsSpills`: whether a call leaves the spilled tables, and else the functions whose flow
    /// asked for a call that loses one.
    var keepsSpills = false
    private(set) var spilled = Set<Int>()
    /// §8.1, `storesKeepSpills`: whether a store through an address that is not of the frame leaves the spilled
    /// tables, and else the functions whose flow asked for a store that loses one.
    var keepsStores = false
    private(set) var stored = Set<Int>()
    /// §8.1, `contextKeepsTables`: set for a reading of a part under the assumption, nil in every other.
    var context: SCContextReading?
    /// §5.5: whether the states of the blocks of a run are kept, and those of the last one.
    var keepsStates = false
    /// §8.2: whether the second reading follows the flow. No reading under an assumption has `signed`.
    var readsSigned = true
    /// Of the function and the callees that its flow walks through: an `AUT` word of an instruction key, and an
    /// `XPAC` word.
    private var authenticates = false
    private var strips = false
    /// What the second reading says of each authenticated branch of the function, by its address.
    private var signedBranches: [UInt64: SCSignature] = [:]
    private var held: (body: SDBody, states: [State?], leader: [Bool])?
    private var leaving: [Int: Bool] = [:]
    /// Of the function: the witness calls by which an address did not lower `low`.
    private(set) var witnessSpared: [UInt64] = []

    init(program: SDProgram, accessors: [UInt64: SCType?], stubs: [UInt64: String], metadata: [UInt64: SCType],
         classes: Set<UInt64>, witnesses: [(start: UInt64, end: UInt64)],
         tableJumps: [UInt64: SCTableJump], possible: [UInt64: (key: SCCaseKey, targets: [UInt64])],
         asynchronous: Set<UInt64>, generics: [UInt64: Int], helpers: Set<UInt64>, arm64e: Bool) {
        self.arm64e = arm64e
        self.helpers = helpers
        self.asynchronous = asynchronous
        self.generics = generics
        self.program = program
        self.accessors = accessors
        self.stubs = stubs
        // Each name is read once.
        resumes = Set(stubs.filter { Self.isCoroutineAccessor($0.value) }.keys)
        self.metadata = metadata
        self.classes = classes
        self.witnesses = witnesses
        self.tableJumps = tableJumps
        self.possible = possible
    }

    /// The body of the function that starts at `start`.
    func body(at start: UInt64) -> SDBody? { program.function(at: start).map { program.body($0) } }

    func isClass(_ type: SCType) -> Bool {
        switch type {
        case .local(let descriptor): classes.contains(descriptor)
        case .symbol(let symbol): symbol.string.utf8.suffix(3).elementsEqual("CMa".utf8)
        case .unnamed: false
        }
    }

    // MARK: One function and the order of its blocks

    /// The sites of one function. With `strict` every call reads x8.
    mutating func function(_ index: Int, strict: Bool, _ resolver: inout SMResolver) throws -> [SCSite] {
        program.asked.running = index
        everyCallReadsX8 = strict
        reading = []
        while true {
            let found = try run(index, &resolver)
            var calls: [UInt64: Int] = [:]
            for address in served { calls[spared[address]!.call] = spared[address]!.register }
            var more = false
            witnessSpared = []
            for (call, register) in calls.sorted(by: { $0.key < $1.key }) {
                let target = found.first { $0.address == call }?.target.term ?? 0
                if register == 8 {
                    if isWitness(target) { witnessSpared.append(call); continue }
                } else if terms[target] != .imported(SMBytes("__chkstk_darwin")) {
                    continue
                }
                more = reading.insert(call).inserted || more
            }
            if !more { return found }
        }
    }

    /// `SCStack.leavesX8` of a function, found once.
    private mutating func keepsX8(_ index: Int, _ resolver: inout SMResolver) throws -> Bool {
        if let known = leaving[index] { return known }
        let body = program.body(index)
        try resolver.work.add(body.instructions.count)
        let result = !body.instructions.isEmpty && SCStack.leavesX8(body)
        leaving[index] = result
        return result
    }

    /// Whether `target` is `load(load(m, -8), o)` with the offset of a function witness.
    private func isWitness(_ target: Int32) -> Bool {
        guard case .load(let table, _, let offset, _) = terms[target], case .load(_, _, -8, _) = terms[table] else {
            return false
        }
        return SCTerms.witnesses.contains(offset)
    }

    /// The blocks of a function, with the cases of its table jumps and of its open switches. `plain` are the
    /// leaders that the words alone give.
    private func blocks(_ body: SDBody, _ resolver: inout SMResolver) throws
        -> (leader: [Bool], plain: [Bool], starts: [Int], block: [Int], listed: [SCCaseKey: [Int]],
            opened: Set<UInt64>) {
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
        // Every address that a case of a table jump or an open switch leads to begins a block. The cases are
        // listed once for all the branches that share them.
        let candidates = (0..<count).filter { isPlainJump(body, $0) && tableJumps[body.address($0)] == nil
            && possible[body.address($0)] != nil }
        var opened = Set(candidates.map { body.address($0) })
        var listed: [SCCaseKey: [Int]] = [:]
        var starts: [Int] = []
        var block = [Int](repeating: 0, count: count)
        let plain = leader
        while true {
            leader = plain
            listed = [:]
            for position in 0..<count {
                guard let list = caseList(body, position, opened), listed[list.key] == nil else { continue }
                try resolver.work.add(list.targets.count)
                let positions = list.targets.compactMap { body.index(of: $0) }
                for at in positions { leader[at] = true }
                listed[list.key] = positions
            }
            starts = []
            for position in 0..<count {
                if leader[position] { starts.append(position) }
                block[position] = starts.count - 1
            }
            if opened.isEmpty { break }
            // Open switches only when a path then leads from the start to every block.
            var seen = [Bool](repeating: false, count: starts.count)
            seen[0] = true
            var waiting = [0], found = 1
            var followed = Set<SCCaseKey>()
            while let at = waiting.popLast() {
                let last = (at + 1 < starts.count ? starts[at + 1] : count) - 1
                var next: [Int]
                // The blocks of one list are reached once, whatever the number of its branches.
                if let list = caseList(body, last, opened) {
                    next = followed.insert(list.key).inserted ? listed[list.key]! : []
                } else {
                    next = successors(body, last)
                }
                for position in next {
                    try resolver.work.add(1)
                    let to = block[position]
                    if !seen[to] { seen[to] = true; found += 1; waiting.append(to) }
                }
            }
            if found == starts.count { break }
            opened = []
        }
        return (leader, plain, starts, block, listed, opened)
    }

    /// The case positions of each table jump and open switch of a function, by the position of its `BR`.
    func switches(_ body: SDBody, _ resolver: inout SMResolver) throws -> [Int: [Int]] {
        let positions = body.instructions.indices.filter { isPlainJump(body, $0) }
        var result: [Int: [Int]] = [:]
        if positions.allSatisfy({ tableJumps[body.address($0)] == nil && possible[body.address($0)] == nil }) {
            return result
        }
        let found = try blocks(body, &resolver)
        for position in positions {
            if let list = caseList(body, position, found.opened) { result[position] = found.listed[list.key] }
        }
        return result
    }

    /// §3, async returns: whether the function is async.
    func isAsyncFunction(_ body: SDBody) -> Bool {
        asynchronous.contains(body.address(0))
            || body.instructions.contains { !$0.isData && $0.word == 0xb244_03bd }
    }

    private mutating func run(_ index: Int, _ resolver: inout SMResolver) throws -> [SCSite] {
        let body = program.body(index)
        sites = []
        calls = []
        used = []
        sized = []
        graph = SCGraph()
        inCallee = false
        served = []
        spared = [:]
        authenticates = false
        strips = false
        signedBranches = [:]
        try resolver.work.add(body.instructions.count)
        let count = body.instructions.count
        if count == 0 { return sites }

        let found = try blocks(body, &resolver)
        try noteWords(body, found.leader, found.plain, found.listed, found.opened, &resolver)
        let starts = try layGraph(body, found.starts, found.block, found.listed, found.opened, &resolver)
        try settle(body, found.leader, starts, found.block, found.listed.mapValues { $0.map { found.block[$0] } },
                   found.opened, &resolver)
        return sites
    }

    // A frame of this file is large without optimisation, and a walk into callees stands on all of them that lead
    // to it. So each step of a run is its own function.

    @inline(never)
    private mutating func noteWords(_ body: SDBody, _ leader: [Bool], _ plain: [Bool], _ listed: [SCCaseKey: [Int]],
                                    _ opened: Set<UInt64>, _ resolver: inout SMResolver) throws {
        let count = body.instructions.count
        openSwitches.formUnion(opened)
        var targets = Self.branchTargets(body)
        targets.formUnion(listed.values.joined())
        notePairs(body, targets)
        (checks, behind) = returnChecks(body, leader, Set(listed.values.joined()))
        isAsync = asynchronous.contains(body.address(0))
        returnsAsync = isAsyncFunction(body)
        returnBlocks = returnsAsync ? try layReturnBlocks(body, listed, opened, &resolver) : SCReturnBlocks()
        silentWords = nil
        exits = []
        blockWords = []
        for position in 0..<count where SCStack.isBlockWord(body, position, plain) {
            blockWords.insert(body.address(position))
        }
        try resolver.work.add(count)
        quiet = SCStack.quiet(body)
        var direct = Set<UInt64>()
        if !everyCallReadsX8 {
            for instruction in body.instructions where !instruction.isData {
                guard let effect = instruction.effect, effect.kind == .call, let target = effect.target,
                      stubs[target] == nil, let callee = program.function(at: target),
                      program.starts[callee] == target else { continue }
                if try keepsX8(callee, &resolver) { direct.insert(target) }
            }
        }
        let bases = SCStack.bases(body, plain, { stubs[$0] == "__chkstk_darwin" }, { direct.contains($0) })
        quiet.formUnion(bases.quiet)
        spared = bases.spared.filter { !reading.contains($0.value.call)
            && !(everyCallReadsX8 && $0.value.register == 8) }
    }

    /// Builds `graph` and gives the starts of the blocks with the end of the last.
    @inline(never)
    private mutating func layGraph(_ body: SDBody, _ found: [Int], _ block: [Int], _ cases: [SCCaseKey: [Int]],
                                   _ opened: Set<UInt64>, _ resolver: inout SMResolver) throws -> [Int] {
        let count = body.instructions.count
        var starts = found, listed = cases
        let blocks = starts.count
        if blocks > 1 << 20 { try resolver.work.add(1 << 31) }
        starts.append(count)
        listed = listed.mapValues { $0.map { block[$0] } }

        var edges: [[Int]] = [], ends: [Bool] = []
        for at in 0..<blocks {
            let last = starts[at + 1] - 1
            let shared = caseList(body, last, opened).map { listed[$0.key]! }
            let next = shared ?? successors(body, last).map { block[$0] }
            try resolver.work.add(1 + next.count)
            edges.append(next)
            ends.append(next.isEmpty || leavesByBranch(body, last))
        }
        let transfers = (0..<count).filter {
            guard !body.instructions[$0].isData, let kind = body.instructions[$0].effect?.kind else { return false }
            return kind == .call || kind == .callRegister
        }
        graph = SCGraph(start: body.address(0), starts: Array(starts.dropLast()), count: count, successors: edges,
                        ends: ends, calls: transfers)

        return starts
    }

    @inline(never)
    private mutating func entryState() -> State {
        var entry = State()
        for register in [0, 1, 2, 3, 4, 5, 6, 7, 20, 22] { entry.registers[register].term = terms.number(.arg(register)) }
        entry.registers[31].term = terms.number(.stack(0))
        entry.arguments = .max
        if let reading = context {
            entry.registers[22].term = terms.number(reading.returnPart ? .calledContext : .context(0))
            entry.context = reading.start
            context?.ways = []
        }
        return entry
    }

    /// The flow to its end over the blocks, and one more pass that records.
    @inline(never)
    private mutating func settle(_ body: SDBody, _ leader: [Bool], _ starts: [Int], _ block: [Int],
                                 _ listed: [SCCaseKey: [Int]], _ opened: Set<UInt64>,
                                 _ resolver: inout SMResolver) throws {
        let blocks = starts.count - 1
        var states = [State?](repeating: nil, count: blocks)
        var pending = Pending(blocks)
        // The state of the block that is walked, off the stack.
        let box = Box()
        records = false
        start(&states, &pending)
        var unreached = 1
        // The blocks that start with nothing known: the first, and those that nothing reaches.
        var alone = [0]
        var falls = [Int: Int]()
        while true {
            while let at = pending.next() {
                box.take(states, at)
                try walk(body, starts[at]..<starts[at + 1], &box.state, leader, &resolver)
                let last = starts[at + 1] - 1
                let shared = caseList(body, last, opened).map { listed[$0.key]! }
                // Each case costs a meet of the whole state, and one table can have many branches.
                if let shared {
                    try resolver.work.add(values: shared.count * box.weight)
                }
                for to in shared ?? successors(body, last).map({ block[$0] }) {
                    try pass(box, from: at, to: to, &states, &pending, &falls, &resolver)
                }
            }
            while unreached < blocks, states[unreached] != nil { unreached += 1 }
            if unreached == blocks { break }
            reach(&states, unreached)
            alone.append(unreached)
            pending.mark(unreached)
        }
        if keepsStates { keep(body, states, leader) }
        records = true
        runNotes = SCKeptNotes()
        notesKept = true
        defer { notesKept = false }
        for at in 0..<blocks {
            box.take(states, at)
            try walk(body, starts[at]..<starts[at + 1], &box.state, leader, &resolver)
        }
        keptNotes[body.address(0)] = runNotes
        // The signing walk is no part of the recording pass: it notes nothing of kept memory.
        notesKept = false
        // §8.2, cost: without either there is nothing to say.
        if readsSigned && sites.contains(where: { authenticates || $0.form != "blr" && $0.form != "br" }) {
            try readSigned(body, leader, starts, block, listed, opened, states, alone, &resolver)
        }
    }

    // MARK: How a call is signed

    /// §8.2: the stamps to their end over the blocks and edges of the flow that has ended, and then, where an
    /// `AUT` can give one, the signatures beside them, which hang on the stamps. It counts no work of its own.
    @inline(never)
    private mutating func readSigned(_ body: SDBody, _ leader: [Bool], _ starts: [Int], _ block: [Int],
                                     _ listed: [SCCaseKey: [Int]], _ opened: Set<UInt64>, _ states: [State?],
                                     _ alone: [Int], _ resolver: inout SMResolver) throws {
        let blocks = starts.count - 1
        let work = resolver.work
        defer { resolver.work = work }
        records = false
        let box = Box()
        var signs = [SCSigns?](repeating: nil, count: blocks)
        for follows in authenticates ? [false, true] : [false] {
            try Task.checkCancellation()
            resolver.work = SMWork()
            var pending = Pending(blocks)
            /// Whether a path has brought its signatures to the block.
            var seen = [Bool](repeating: false, count: blocks)
            for at in alone {
                if !follows { signs[at] = SCSigns() }
                seen[at] = true
                pending.mark(at)
            }
            while let at = pending.next() {
                box.take(states, at)
                box.state.signs = signs[at]
                box.state.signs?.follows = follows
                try walk(body, starts[at]..<starts[at + 1], &box.state, leader, &resolver)
                let out = box.state.signs!
                let last = starts[at + 1] - 1
                let shared = caseList(body, last, opened).map { listed[$0.key]! }
                for to in shared ?? successors(body, last).map({ block[$0] }) {
                    try resolver.work.add(32 + out.slots.count)
                    if !follows {
                        if signs[to] == nil { signs[to] = out; pending.mark(to) }
                        else if signs[to]!.meetStamps(out) { pending.mark(to) }
                    } else if !seen[to] {
                        seen[to] = true
                        signs[to]!.takeSignatures(out)
                        pending.mark(to)
                    } else if signs[to]!.meetSignatures(out) {
                        pending.mark(to)
                    }
                }
            }
        }
        for position in sites.indices { sites[position].signed = signedBranches[sites[position].address] }
    }

    /// What the branch at `address` checks its target against, with the state in front of it.
    @inline(never)
    private mutating func noteSigned(_ word: UInt32, _ address: UInt64, _ state: State) {
        guard let form = SCSite.form(word) else { return }
        let target = Int(word >> 5 & 31)
        var found: SCSignature?
        if form == "blr" || form == "br" {
            if target != 31, var signature = state.signs!.signatures[target] {
                var term: Int32 = 0
                let mark = Int(state.registers[target].marks[0])
                if signature.address == true && mark != 0 && marks[mark].key < 2 {
                    let modifier = marks[mark].modifier
                    if case .blend(let of, _) = terms[modifier] { term = of }
                    else if modifier != 0 && (modifier == signature.term || isAddressAsItStands(modifier)) {
                        term = modifier
                    }
                }
                signature.term = term
                found = signature
            }
        } else {
            var signature = form.hasSuffix("z") ? SCSignature.zero
                : modifierReading(Int(word & 31), of: target == 31 ? SCValue() : state.registers[target], state)
            signature.key = UInt8(word >> 10 & 1)
            found = signature
        }
        signedBranches[address] = found
    }

    /// `address(a)`, `stack(d)`, `block`, and a sum on a term that stands for an address.
    private func isAddressAsItStands(_ term: Int32) -> Bool {
        switch terms[term] {
        case .address, .stack, .block: return true
        case .plus(let of, _):
            switch terms[of] {
            case .imported, .metadata, .object, .witness: return true
            default: return false
            }
        default: return false
        }
    }

    /// Whether the modifier, with its term and marks, is the place that the target was loaded from.
    private func isPlaceLoadedFrom(_ term: Int32, _ modifier: SCValue, _ target: SCValue) -> Bool {
        var loaded = target.term, shift = 1
        if case .code(let of) = terms[loaded] { loaded = of; shift = 2 }
        guard case .load(let base, _, let offset, _) = terms[loaded] else { return false }
        /// The steps of the modifier above the base.
        var own = 0
        if term != base || offset != 0 {
            guard case .plus(base, offset) = terms[term], modifier.marks[0] == 0 else { return false }
            own = 1
        }
        if terms.contains(base, { if case .blend = $0 { true } else { false } }) { return false }
        var marked = false
        for step in 0..<8 {
            let mine = step + own < 8 ? modifier.marks[step + own] : 0
            if mine != (step + shift < 8 ? target.marks[step + shift] : 0) { return false }
            if mine != 0 { marked = true }
        }
        return marked || !strips
    }

    /// The reading of a modifier register for a target; the key is the caller's to set.
    private func modifierReading(_ register: Int, of target: SCValue, _ state: State) -> SCSignature {
        let value = asked(state.registers[register])
        let term = terms.isJoined(value.term) ? 0 : value.term
        let formed = term != 0 && (isAddressAsItStands(term) || isPlaceLoadedFrom(term, value, asked(target)))
        var result = SCSignature()
        let stamp = state.signs!.stamps[register]
        switch stamp.kind {
        case .wide: result = .untracked
        case .number, .stamped:
            result.address = stamp.kind == .stamped
            if stamp.constant == SCStamp.differs { result.reason = .differs }
            else { result.constant = stamp.constant }
        case .none:
            if terms[term] == .zero { result = .zero }
            else if formed { result = SCSignature(constant: 0, address: true) }
            else { result = .untracked }
        }
        if result.address == true {
            if case .blend(let of, _) = terms[term] { result.term = of }
            else if formed { result.term = term }
        }
        return result
    }

    /// What the word writes beside registers and slots, read before it changes anything.
    @inline(never)
    private func signedWrite(_ effect: ARM64Effect, _ word: UInt32, _ state: State) -> SCSignedWrite {
        var result = SCSignedWrite()
        let signs = state.signs!
        switch effect.kind {
        case .load, .store:
            // Only whole words go through the frame.
            guard !effect.vector, effect.width == 8, let rn = effect.rn, let displacement = effect.offset,
                  case .stack(let base) = terms[state.registers[Int(rn)].term] else { break }
            let writesBase = Self.writesBase(word)
            for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                let register = effect.register(index)
                // Invalidate the usual destinations, but carry no observation through an ambiguous transfer.
                if writesBase && register == Int(rn) { continue }
                if effect.kind == .load && effect.registerCount == 2 && effect.register(1 - index) == register {
                    continue
                }
                let offset = base &+ Int64(displacement) &+ Int64(index * 8)
                if effect.kind == .store {
                    result.slots.append((offset, signs.stamps[register], signs.signatures[register]))
                } else if let slot = signs.slot(offset) {
                    result.registers.append((register, slot.stamp, slot.signature))
                }
            }
        case .update: break
        default:
            let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
            guard rd == 31 ? effect.writesSP : effect.writes & (1 << UInt32(rd)) != 0 else { break }
            let operation = word >> 10 & 63
            if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                // A 64-bit register move.
                if rm == 31 { result.registers.append((rd, .number(0), nil)) }
                else { result.registers.append((rd, signs.stamps[rm], signs.signatures[rm])) }
            } else if word >> 16 == 0xdac1 && (operation == 4 || operation == 5
                                               || (operation == 12 || operation == 13) && rn == 31) {
                // AUTIA, AUTIB, AUTIZA and AUTIZB.
                guard signs.follows else { break }
                var found = operation < 8 ? modifierReading(rn, of: state.registers[rd], state) : .zero
                found.key = UInt8(operation & 1)
                result.registers.append((rd, .none, found))
            } else {
                result.registers.append((rd, signs.stamp(word), nil))
            }
        }
        return result
    }

    /// Every register that the word writes loses what stood beside it, but for what the word gives.
    private static func apply(_ write: SCSignedWrite, _ effect: ARM64Effect, _ signs: inout SCSigns) {
        signs.drop(effect.writes | (effect.writesSP ? 1 << 31 : 0))
        for item in write.registers { signs.set(item.register, item.stamp, item.signature) }
        for item in write.slots { signs.keep(item.stamp, item.signature, at: item.offset) }
    }

    /// The blocks that are still to walk, taken lowest first.
    private struct Pending {
        private var bits: [UInt64]
        private var first = 0
        init(_ blocks: Int) { bits = [UInt64](repeating: 0, count: (blocks + 63) / 64) }

        mutating func mark(_ at: Int) {
            bits[at / 64] |= 1 << UInt64(at % 64)
            first = min(first, at / 64)
        }

        mutating func next() -> Int? {
            while first < bits.count {
                if bits[first] == 0 { first += 1; continue }
                let at = first * 64 + bits[first].trailingZeroBitCount
                bits[first] &= bits[first] - 1
                return at
            }
            return nil
        }
    }

    private final class Box {
        var state = State()

        @inline(never)
        func take(_ states: [State?], _ at: Int) { state = states[at]! }

        var weight: Int { 32 + state.slots.count + state.context.slots.count }
    }

    @inline(never)
    private mutating func start(_ states: inout [State?], _ pending: inout Pending) {
        states[0] = entryState()
        pending.mark(0)
    }

    @inline(never)
    private func reach(_ states: inout [State?], _ at: Int) { states[at] = State() }

    @inline(never)
    private mutating func keep(_ body: SDBody, _ states: [State?], _ leader: [Bool]) { held = (body, states, leader) }

    /// What the block `at` passes on to the block `to`.
    @inline(never)
    private mutating func pass(_ box: Box, from at: Int, to: Int, _ states: inout [State?], _ pending: inout Pending,
                               _ falls: inout [Int: Int], _ resolver: inout SMResolver) throws {
        try resolver.work.add(box.weight)
        if states[to] == nil {
            states[to] = box.state
            pending.mark(to)
        } else {
            let before = states[to]!.low
            if states[to]!.meet(box.state, &reloads, &terms) {
                // An edge leads back; `low` that falls there a third time goes below every slot.
                if to <= at, before != .max, states[to]!.low < before, states[to]!.low != State.below {
                    falls[to, default: 0] += 1
                    if falls[to]! >= 3 { states[to]!.low = State.below }
                }
                pending.mark(to)
            }
        }
        try resolver.work.add(values: reloads.taken())
    }

    /// §5.5: the site at `address` as it is reached with what the block `way` of the last run passes on, through
    /// the blocks of `chain`.
    mutating func site(at address: UInt64, from way: Int, through chain: [Int],
                       _ resolver: inout SMResolver) throws -> SCSite? {
        guard let held, var state = held.states[way] else { return nil }
        func words(_ block: Int) -> Range<Int> { graph.starts[block]..<graph.end(of: block) }
        records = false
        try walk(held.body, words(way), &state, held.leader, &resolver)
        records = true
        sites = []
        for block in chain { try walk(held.body, words(block), &state, held.leader, &resolver) }
        return sites.first { $0.address == address }
    }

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

    /// A branch that the flow cannot follow, or the end of the function behind a word that goes on.
    private func leavesByBranch(_ body: SDBody, _ last: Int) -> Bool {
        let instruction = body.instructions[last]
        guard !instruction.isData, let effect = instruction.effect else { return last + 1 == body.instructions.count }
        switch effect.kind {
        case .branch, .branchRegister, .return, .trap: return false
        case .branchIf: return effect.target.flatMap { body.index(of: $0) } == nil || last + 1 == body.instructions.count
        default: return last + 1 == body.instructions.count
        }
    }

    private func isPlainJump(_ body: SDBody, _ position: Int) -> Bool {
        let instruction = body.instructions[position]
        return !instruction.isData && SCSite.form(instruction.word) == "br"
    }

    /// The cases of the table jump or the open switch at `position`, and what they are listed by.
    private func caseList(_ body: SDBody, _ position: Int, _ opened: Set<UInt64>)
        -> (key: SCCaseKey, targets: [UInt64])? {
        guard isPlainJump(body, position) else { return nil }
        let address = body.address(position)
        if let jump = tableJumps[address] { return (.table(jump.table), jump.targets) }
        guard opened.contains(address), let open = possible[address] else { return nil }
        return (open.key, open.targets)
    }

    /// §3: looked for backwards from the jump in its block, whether its target is a pointer that was loaded
    /// as a whole.
    /// The words of the checks of the return address that are passed over, and the blocks as the backward
    /// searches see them, in the function at hand.
    private var checks = Set<Int>()
    private var behind: [Bool] = []
    /// The blocks through which the stretches of an async return (§3) go back, in an async function, and the
    /// words whose statements count for nothing there, found once.
    private var returnBlocks = SCReturnBlocks()
    private var silentWords: Set<UInt64>?
    /// Every address that the image states, ascending, as *closed inside* reads it, and whether the pointers
    /// are all read.
    var stated: [SCStated] = []
    var entriesReadable = false

    /// §3, the check of the return address: the positions of its words where the backward searches pass them
    /// over, and the blocks as those searches see them.
    private func returnChecks(_ body: SDBody, _ leader: [Bool], _ cases: Set<Int>) -> (words: Set<Int>, open: [Bool]) {
        var words = Set<Int>(), open = leader
        let check: [UInt32] = [0xd503_23ff, 0xca1e_07d0, 0xb6f0_0050, 0xd438_8e20]
        let count = body.instructions.count
        guard arm64e, count >= 4 else { return (words, open) }
        func matches(_ first: Int) -> Bool {
            (0..<4).allSatisfy { !body.instructions[first + $0].isData && body.instructions[first + $0].word == check[$0] }
        }
        let found = (0...count - 4).filter(matches)
        if found.isEmpty { return (words, open) }
        // Where the branches lead, but for the one inside a check.
        var entered = cases
        for (position, instruction) in body.instructions.enumerated() where !instruction.isData {
            guard let effect = instruction.effect, effect.kind == .branch || effect.kind == .branchIf,
                  let target = effect.target, let at = body.index(of: target) else { continue }
            if instruction.word == check[2] && position >= 2 && position - 2 <= count - 4 && matches(position - 2) {
                continue
            }
            entered.insert(at)
        }
        for first in found where !(first...first + 4).contains(where: entered.contains) {
            words.formUnion(first..<first + 4)
            for position in first + 1...min(first + 4, count) { open[position] = false }
        }
        return (words, open)
    }

    /// §3, the blocks of `behind` with their edges.
    @inline(never)
    private func layReturnBlocks(_ body: SDBody, _ listed: [SCCaseKey: [Int]], _ opened: Set<UInt64>,
                                 _ resolver: inout SMResolver) throws -> SCReturnBlocks {
        var blocks = SCReturnBlocks()
        blocks.stores = SCReturnBlocks.storesFrame(body)
        var first = 0
        for last in body.instructions.indices where last + 1 == body.instructions.count || behind[last + 1] {
            let next = caseList(body, last, opened).map { listed[$0.key]! } ?? successors(body, last)
            try resolver.work.add(1 + next.count)
            blocks.add(first, last, next)
            first = last + 1
        }
        return blocks
    }

    /// §3, whether every stretch of the `BR` form at `site` meets 1 to 4 of an async return.
    @inline(never)
    private mutating func returnsOnEveryWay(_ body: SDBody, _ site: Int, _ resolver: inout SMResolver) throws -> Bool {
        var start = site
        while start > 0 && !behind[start] { start -= 1 }
        var pending = [SCStretch(blocks: [start], words: (start..<site).reversed())]
        var met = 0
        while let stretch = pending.popLast() {
            try resolver.work.add(1 + stretch.words.count)
            switch stretch.asyncReturn(body, site, returnBlocks.stores, checks, arm64e: arm64e) {
            case .met: met += 1
            case .fails: return false
            case .wantsMore:
                // It goes back from its first word.
                let first = stretch.blocks[stretch.blocks.count - 1]
                guard first != 0, stretch.blocks.count < 12, entriesReadable,
                      let before = returnBlocks.before[first], met + pending.count + before.count <= 16,
                      !isStated(body.address(first), silent(body)) else { return false }
                for block in before {
                    guard !stretch.blocks.contains(block), let end = returnBlocks.end[block] else { return false }
                    var longer = stretch
                    longer.blocks.append(block)
                    longer.words += (block..<end).reversed()
                    pending.append(longer)
                }
            }
        }
        return met > 0
    }

    /// The words that form the anchors and tables of the function's own jumps: their statements count for nothing.
    private mutating func silent(_ body: SDBody) -> Set<UInt64> {
        if let silentWords { return silentWords }
        var words = Set<UInt64>()
        for position in body.instructions.indices {
            let address = body.address(position)
            if isPlainJump(body, position) && (tableJumps[address] != nil || openSwitches.contains(address)) {
                SCFormingWords.add(body, address, to: &words)
            }
        }
        silentWords = words
        return words
    }

    /// Whether a statement other than of the words in `silent` names the address.
    private func isStated(_ address: UInt64, _ silent: Set<UInt64>) -> Bool {
        var low = 0, high = stated.count
        while low < high {
            let middle = (low + high) / 2
            if stated[middle].address < address { low = middle + 1 } else { high = middle }
        }
        while low < stated.count, stated[low].address == address {
            let words = stated[low].words
            if words.isEmpty || !words.allSatisfy(silent.contains) { return true }
            low += 1
        }
        return false
    }

    private func pointerJump(_ body: SDBody, _ site: Int, _ leader: [Bool], _ resolver: inout SMResolver) throws -> UInt64? {
        var register = Int(body.instructions[site].word >> 5 & 31)
        var position = site
        while register != 31, !leader[position] {
            position -= 1
            try resolver.work.add(1)
            if checks.contains(position) {
                if register == 16 { return nil }
                continue
            }
            let instruction = body.instructions[position]
            // A data word, a refused word and a call write every register, and none of them leads on.
            guard !instruction.isData, let effect = instruction.effect,
                  effect.kind != .call, effect.kind != .callRegister else { return nil }
            let word = instruction.word, operation = word >> 10 & 63
            let pointerWord = word >> 16 == 0xdac1 && operation <= 17 && (operation < 8 || word >> 5 & 31 == 31)
            if pointerWord && Int(word & 31) == register { continue }
            if effect.writes & (1 << UInt32(register)) == 0 { continue }
            // A 64-bit register move.
            if word & 0xffe0_ffe0 == 0xaa00_03e0 {
                register = Int(word >> 16 & 31)
                continue
            }
            guard effect.kind == .load, !effect.vector, effect.width == 8, effect.registerCount <= 2,
                  let base = effect.rn, base != 29, base != 31,
                  (0..<Int(effect.registerCount)).contains(where: { effect.register($0) == register })
            else { return nil }
            return Self.writesBase(word) && Int(base) == register ? nil : body.address(position)
        }
        return nil
    }

    private mutating func walk(_ body: SDBody, _ range: Range<Int>, _ state: inout State, _ leader: [Bool],
                               _ resolver: inout SMResolver) throws {
        try resolver.work.add(range.count + state.slots.count + state.context.slots.count)
        flagPlace = nil
        for position in range {
            let instruction = body.instructions[position]
            if instruction.isData { continue }
            let address = body.address(position)
            if records, let form = SCSite.form(instruction.word) {
                try noteSite(form, body, position, range.count, leader, &state, &resolver)
            }
            // §5.2: the state before the branch.
            if records, let effect = instruction.effect,
               effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
               let target = effect.target, watched.contains(target) {
                try noteCall(target, address, &state, &resolver)
            }
            if records, !passingTargets.isEmpty, let effect = instruction.effect,
               effect.kind == .branch || effect.kind == .branchIf || effect.kind == .call,
               let target = effect.target, passingTargets.contains(target) {
                try notePassing(address, state, &resolver)
            }
            if records, let effect = instruction.effect { leaves(body, position, effect, &state) }
            if notesKept, !inCallee, let effect = instruction.effect { noteBranch(body, effect, state) }
            if records, context != nil, let effect = instruction.effect { noteContextWay(body, position, effect, &state) }
            if state.signs != nil { noteSigned(instruction.word, address, state) }
            let symbol = imported(instruction, &state)
            if records { uses(instruction, symbol, position, &state) }
            try step(instruction, address, &state, &resolver)
            if state.slots.count > 16 { try resolver.work.add(state.slots.count) }
            guard let effect = instruction.effect else { flagPlace = nil; continue }
            if effect.kind == .call || effect.kind == .callRegister {
                callPlace = address
                flagPlace = nil
                walked = []
                try call(effect.target, symbol: symbol, depth: 0, word: address, linked: true, chain: [], &state,
                         &resolver)
                if notesKept, !walked.isEmpty { runNotes.walks[address] = walked }
                flagPlace = nil
            } else if SCStack.writesFlags(instruction.word) {
                flagPlace = address
            }
        }
    }

    @inline(never)
    private mutating func noteSite(_ form: String, _ body: SDBody, _ position: Int, _ words: Int, _ leader: [Bool],
                                   _ state: inout State, _ resolver: inout SMResolver) throws {
        let instruction = body.instructions[position]
        let address = body.address(position)
                try resolver.work.add(values: 1)
                var site = SCSite(address: address, form: form)
                let register = Int(instruction.word >> 5 & 31)
                if register != 31 { site.target = asked(state.registers[register]) }
                if form == "blraa" || form == "blrab" || form == "braa" || form == "brab" {
                    let modifier = asked(state.registers[Int(instruction.word & 31)]).term
                    site.modifier = terms.isJoined(modifier) ? 0 : modifier
                }
                site.last = [asked(state.registers[1]), asked(state.registers[2]), asked(state.registers[3])]
                site.x0 = asked(state.registers[0]).term
                site.x20 = asked(state.registers[20]).term
                site.x20Marked = state.registers[20].marks != SIMD8<Int32>()
                site.x21 = asked(state.registers[21]).term
                if site.isJump { site.pointerLoad = try pointerJump(body, position, behind, &resolver) }
                if site.isJump {
                    try resolver.work.add(words)
                    site.released = SCStack.released(body, position, checks, &resolver)
                    if case .stack(0) = terms[state.registers[31].term] { site.stackAtStart = true }
                    site.inAsync = returnsAsync
                    if returnsAsync { site.asyncReturn = try returnsOnEveryWay(body, position, &resolver) }
                }
                if !site.isJump { site.errorTested = try tested(body, position, leader, &resolver) }
                sites.append(site)
                }

    @inline(never)
    private mutating func noteCall(_ target: UInt64, _ address: UInt64, _ state: inout State,
                                   _ resolver: inout SMResolver) throws {
                try resolver.work.add(values: 1 + SCCall.registers.count)
                calls.append(SCCall(at: address, target: target, terms: SCCall.registers.map { register in
                    let value = asked(state.registers[register])
                    return value.marks == SIMD8<Int32>() && !terms.hasWord(value.term) ? value.term : 0
                }))
                }

    @inline(never)
    private mutating func notePassing(_ address: UInt64, _ state: State, _ resolver: inout SMResolver) throws {
        try resolver.work.add(values: 8)
        var found = SCPassing()
        for register in 0..<8 {
            let value = asked(state.registers[register])
            found.terms[register] = value.term
            if value.marks != SIMD8<Int32>() { found.marked |= 1 << UInt8(register) }
        }
        passing[address] = found
    }

    /// §5.4, kept memory: a branch that leaves the function, with whether it hands on x0.
    private mutating func noteBranch(_ body: SDBody, _ effect: ARM64Effect, _ state: State) {
        guard effect.kind == .branch || effect.kind == .branchIf, let target = effect.target,
              body.index(of: target) == nil else { return }
        let handsOn = terms[state.registers[0].term] == .arg(0)
        runNotes.branches[target] = handsOn || runNotes.branches[target] == true
    }

    /// §5.4, kept memory: what the base of a load says, and whether the load reads the flags of an async frame.
    private mutating func noteBase(_ word: UInt32, _ address: UInt64, _ effect: ARM64Effect, _ base: Int32,
                                   _ resolver: inout SMResolver) throws {
        let found = baseKinds(base)
        // The base belongs to the walk, which the BL of the function names; a load of its own names itself.
        let place = inCallee ? callPlace : address
        if !found.isEmpty {
            runNotes.bases[place, default: [:]][address] = found
        } else {
            runNotes.bases[place]?[address] = nil
        }
        guard !inCallee, word & 0xffc0_0000 == 0xf940_0000, let offset = effect.offset else { return }
        let value: UInt64
        switch terms[base] {
        case .page(let page): value = page
        case .address(let exact): value = exact
        default: return
        }
        if try bound(value &+ UInt64(bitPattern: Int64(offset)), &resolver)
            == "swift_async_extendedFramePointerFlags" {
            runNotes.readsAsyncFlags = true
        }
    }

    /// §5.4: a `RET` form, or a branch that leaves the function.
    private mutating func leaves(_ body: SDBody, _ position: Int, _ effect: ARM64Effect, _ state: inout State) {
        switch effect.kind {
        case .return:
            exits.append(.returns(state.registers[0].marks == SIMD8<Int32>() ? asked(state.registers[0]).term : 0,
                                  state.registers[1].marks == SIMD8<Int32>() ? asked(state.registers[1]).term : 0))
        case .branch, .branchIf:
            guard let target = effect.target, target != body.address(0), body.index(of: target) == nil else { return }
            if stubs[target] == nil, let other = program.function(at: target), program.starts[other] == target {
                exits.append(.goes(target))
            } else {
                exits.append(.unknown)
            }
        default: break
        }
    }

    /// §8.1, `contextKeepsTables`: a way out of the part, with the slots there.
    private mutating func noteContextWay(_ body: SDBody, _ position: Int, _ effect: ARM64Effect, _ state: inout State) {
        var jump = false
        switch effect.kind {
        case .return: break
        case .branch, .branchIf:
            guard let target = effect.target,
                  body.index(of: target) == nil || effect.kind == .branch && target == body.address(0) else { return }
        case .branchRegister: jump = true
        default: return
        }
        let way = SCContextWay(at: body.address(position), jump: jump, slots: state.context,
                               handed: handedContext(state))
        context?.ways.append(way)
    }

    /// The offsets of the context addresses in x0 to x7 and x20.
    private func handedContext(_ state: State) -> [Int64] {
        var found: [Int64] = []
        for register in [0, 1, 2, 3, 4, 5, 6, 7, 20] {
            if case .context(let offset) = terms[state.registers[register].term] { found.append(offset) }
        }
        return found
    }

    /// §7: a CBZ or CBNZ of x21 stands behind the call in its block, with no call and no write of x21 between.
    private func tested(_ body: SDBody, _ site: Int, _ leader: [Bool], _ resolver: inout SMResolver) throws -> Bool {
        var position = site + 1
        while position < body.instructions.count, !leader[position] {
            try resolver.work.add(1)
            let instruction = body.instructions[position]
            guard !instruction.isData, let effect = instruction.effect else { return false }
            if instruction.word & 0xfe00_001f == 0xb400_0015 { return true }
            if effect.kind == .call || effect.kind == .callRegister || effect.writes & (1 << 21) != 0 { return false }
            position += 1
        }
        return false
    }

    /// The imported symbol that a call or a branch leads to, read before the word.
    private func imported(_ instruction: SDBody.Instruction, _ state: inout State) -> String? {
        guard let effect = instruction.effect else { return nil }
        if let target = effect.target { return stubs[target] }
        let register = Int(instruction.word >> 5 & 31)
        if effect.kind == .callRegister, register != 31,
           case .imported(let symbol) = terms[state.registers[register].term] { return symbol.string }
        return nil
    }

    /// The registers in which a runtime function or a generic accessor of another image takes type metadata.
    private static let metadataArguments: [String: [Int]] = [
        "swift_getTupleTypeMetadata2": [1, 2], "swift_getFunctionTypeMetadata1": [1, 2],
        "swift_getTupleTypeMetadata3": [1, 2, 3], "swift_allocBox": [0], "swift_checkMetadataState": [1],
        "swift_getDynamicType": [1], "swift_getEnumTagSinglePayloadGeneric": [2],
        "swift_storeEnumTagSinglePayloadGeneric": [3], "$sSaMa": [1], "$sSqMa": [1],
        "$ss23_ContiguousArrayStorageCMa": [1], "$ss6ResultOMa": [1, 2], "swift_getMetatypeMetadata": [0],
        "swift_conformsToProtocol": [0], "swift_conformsToProtocol2": [0], "swift_getWitnessTable": [1],
        "swift_getAssociatedTypeWitness": [2], "swift_getAssociatedConformanceWitness": [1, 2],
        "swift_dynamicCast": [2, 3]
    ]

    /// §5.3, `typeParameter`: what a call of the function takes as metadata.
    private mutating func uses(_ instruction: SDBody.Instruction, _ symbol: String?, _ position: Int, _ state: inout State) {
        guard let effect = instruction.effect, effect.kind == .call || effect.kind == .callRegister else { return }
        var registers: [Int] = []
        if let symbol { registers = Self.metadataArguments[symbol] ?? [] }
        else if let target = effect.target, let count = generics[target], count > 0 { registers = Array(1...count) }
        // A register whose term has itself a mark shows no use.
        for register in registers where asked(state.registers[register]).term != 0
            && state.registers[register].marks[0] == 0 {
            used.append((position, state.registers[register], !(inCallee && walkedCall)))
        }
    }

    // MARK: One instruction

    private mutating func sourceNumber(_ source: SCSource) -> Int32 {
        if let known = sourcePositions[source] { return known }
        sources.append(source)
        let number = Int32(sources.count)
        sourcePositions[source] = number
        return number
    }

    private mutating func addressValue(_ value: UInt64) -> SCValue {
        guard let type = metadata[value] else { return SCValue(term: terms.number(.address(value))) }
        if metadataAddresses[type] == nil { metadataAddresses[type] = value }
        var result = SCValue(term: terms.number(.metadata(type)))
        result.from[0] = sourceNumber(.address(value))
        return result
    }

    /// The term `number` plus `change`, as a 64-bit ADD of an immediate gives it.
    mutating func sum(_ source: SCValue, _ change: UInt64) -> SCValue {
        // §3: ADD and SUB, by zero too, give nothing of a joined term.
        if terms.isJoined(source.term) { return SCValue() }
        let signed = Int64(bitPattern: change)
        switch terms[source.term] {
        // §3: a sum on `resume(s)` is nothing known, by zero too.
        case .unknown, .aligned, .calledContext, .signedContext, .resume: return SCValue()
        case .block, .inContext: return SCValue(term: source.term)
        case .context(let value): return SCValue(term: terms.number(.context(value &+ signed)))
        case .constant(let value): return SCValue(term: terms.number(.constant(value &+ change)))
        case .page(let value), .address(let value): return addressValue(value &+ change)
        case .stack(let value): return SCValue(term: terms.number(.stack(value &+ signed)))
        case .plus(let term, let offset): return source.replaced(terms.number(.plus(term, offset &+ signed)))
        default:
            if change == 0 {
                var moved = source
                moved.marks[0] = 0
                return moved
            }
            return source.under(terms.number(.plus(source.term, signed)))
        }
    }

    /// The number of a term that no word of the function gave, such as metadata behind an imported record.
    mutating func number(_ term: SCTerm) -> Int32 { terms.number(term) }

    private mutating func markNumber(_ mark: SCMark) -> Int32 {
        if let known = markPositions[mark] { return known }
        let number = Int32(marks.count)
        marks.append(mark)
        markPositions[mark] = number
        return number
    }

    /// The position of a word of the function that is followed.
    private func position(of address: UInt64) -> Int { graph.position(of: address) ?? 0 }

    /// §3: before a load of one register that runs more than once gives its word, or a load of two registers
    /// its terms, what is built on an older result of it becomes nothing known.
    private mutating func forgetWords(_ address: UInt64, pair: Bool, _ state: inout State,
                                      _ resolver: inout SMResolver) throws {
        if !inCallee && graph.isOnce(address) { return }
        if !pair && !terms.has(.word(at: address, index: 0)) && !terms.has(.word(at: address, index: 1)) { return }
        let sets = terms.addressSets
        try forget(&state, &resolver) {
            switch $0 {
            case .word(address, _): true
            case .load(_, let set, _, let at): pair && SCTerms.stands(address, set, at, sets)
            default: false
            }
        }
    }

    /// Makes nothing known what is built, itself or in the modifier of a mark, on a term that `test` takes.
    private mutating func forget(_ state: inout State, _ resolver: inout SMResolver,
                                 _ test: (SCTerm) -> Bool) throws {
        try resolver.work.add(32 + state.slots.count)
        func isOld(_ value: SCValue) -> Bool {
            if value.term == 0 { return false }
            if terms.contains(value.term, test) { return true }
            return (0..<8).contains { lane in
                let mark = value.marks[lane]
                return mark != 0 && terms.contains(marks[Int(mark)].modifier, test)
            }
        }
        for register in 0..<32 where isOld(state.registers[register]) { state.registers[register] = SCValue() }
        kept.forget(isOld)
        state.slots.removeAll { isOld($0.value) }
        state.context.slots.removeAll { isOld($0.value) }
    }

    /// The value as a rule that asks for one sees it: of a frame address without its number nothing is known.
    private func asked(_ value: SCValue) -> SCValue {
        value.term == SCTerms.frame || context != nil && terms.isOfContext(value.term) ? SCValue() : value
    }

    /// §3, selects: a 64-bit `CSEL`.
    private mutating func select(_ word: UInt32, _ state: inout State) -> SCValue {
        guard let flags = flagPlace else { return SCValue() }
        func arm(_ register: Int) -> SCValue {
            register == 31 ? SCValue(term: terms.number(.zero)) : state.registers[register]
        }
        var first = arm(Int(word >> 5 & 31))
        let second = arm(Int(word >> 16 & 31))
        func isEither(_ term: Int32) -> Bool { if case .either = terms[term] { true } else { false } }
        // An arm with a mark, its own or below, gives nothing, as no term holds the mark.
        for value in [first, second] {
            guard value.marks == SIMD8<Int32>(), !terms.isJoined(value.term) else { return SCValue() }
            switch terms[value.term] {
            case .arg, .address, .zero, .load, .stack, .returned: break
            case .either(_, _, let a, let b): if isEither(a) || isEither(b) { return SCValue() }
            default: return SCValue()
            }
        }
        if first.term == second.term {
            _ = first.meet(second, &reloads)
            return first
        }
        selectFlags.insert(flags)
        return SCValue(term: terms.number(.either(flags: flags, condition: UInt8(word >> 12 & 15), first.term,
                                                  second.term)))
    }

    private mutating func step(_ instruction: SDBody.Instruction, _ address: UInt64, _ state: inout State,
                               _ resolver: inout SMResolver) throws {
        guard let effect = instruction.effect else {
            state.forgetAll()
            // §8.2: the table refuses PACGA, and its own result is wide.
            if !instruction.isData && instruction.word & 0xffe0_fc00 == 0x9ac0_3000 && instruction.word & 31 != 31 {
                state.signs?.stamps[Int(instruction.word & 31)] = .wide
            }
            return
        }
        let word = instruction.word
        let signedWords = state.signs == nil ? nil : signedWrite(effect, word, state)
        let loadsWords = effect.kind == .load && !effect.vector && effect.width == 8 && effect.registerCount <= 2
        if loadsWords { try forgetWords(address, pair: effect.registerCount == 2, &state, &resolver) }
        // §3, pairs of loads: what an earlier run of the second load read belongs to another turn.
        if loadsWords, effect.registerCount == 1, let other = paired[address]?.second {
            let sets = terms.addressSets
            try forget(&state, &resolver) {
                switch $0 {
                case .load(_, let set, _, let at): SCTerms.stands(other, set, at, sets)
                case .isa(_, other), .word(other, _): true
                default: false
                }
            }
        }
        // The flow passes a word of flags again: what was selected by it is of an earlier round.
        if selectFlags.contains(address), inCallee || !graph.isOnce(address) {
            try forget(&state, &resolver) { if case .either(address, _, _, _) = $0 { true } else { false } }
        }
        var results = Results()
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        func general(_ register: Int) -> Int32 { register == 31 ? 0 : asked(state.registers[register]).term }
        func add(_ register: Int, _ value: SCValue) {
            if value.term != 0 { results.add(register, value) }
        }
        func give(_ register: Int, _ term: Int32) { add(register, SCValue(term: term)) }

        switch effect.kind {
        case .constant:
            if word & 0xffff_ffe0 == 0xd280_0000, rd != 31 { give(rd, terms.number(.zero)) }
            if word & 0x1f00_0000 == 0x1000_0000, let value = effect.value, rd != 31 {
                if word >> 31 != 0 { give(rd, terms.number(.page(value))) }
                else { add(rd, addressValue(value)) }
            }
        case .move:
            if let to = effect.rd, to != 31, let from = effect.rm {
                if from == 31 { give(Int(to), terms.number(.zero)) }
                else if state.registers[Int(from)].term == SCTerms.frame, to == 29 { state.low = State.below }
                else { results.add(Int(to), state.registers[Int(from)]) }
            }
        case .add:
            if let to = effect.rd, let from = effect.rn, let immediate = effect.value {
                if state.registers[Int(from)].term != SCTerms.frame {
                    add(Int(to), sum(state.registers[Int(from)], immediate))
                } else if to == 29 || to == 31 {
                    state.low = State.below
                } else {
                    state.lower(Int64(bitPattern: immediate))
                    give(Int(to), SCTerms.frame)
                }
            }
        case .load, .store, .update:
            try memory(effect, word, address, &state, &results, &resolver)
        default:
            break
        }

        if word & 0xffe0_0c00 == 0x9a80_0000, rd != 31 { add(rd, select(word, &state)) }

        // ADD and SUB with a register, shifted or extended, that are a block word.
        var isBlock = false
        let extended = word & 0x1fe0_0000 == 0x0b20_0000
        if extended || word & 0x1f20_0000 == 0x0b00_0000 {
            // Register 31 is SP as the first source of the extended form only.
            let first = rn != 31 || extended ? state.registers[rn].term : 0
            let second = rm != 31 ? state.registers[rm].term : 0
            if blockWords.contains(address), rm != 31, first != 0 {
                switch terms[first] {
                case .block: isBlock = true
                case .stack: isBlock = first == state.registers[31].term
                default: break
                }
                switch terms[second] {
                case .zero, .constant: isBlock = false
                default: break
                }
            }
            if isBlock {
                give(rd, terms.number(.block))
                // As it is: LSL #0, or UXTX without a shift.
                if records, case .aligned(let table) = terms[second],
                   extended ? word & 0xfc00 == 0x6000 : word & 0x00c0_fc00 == 0 {
                    var of = SCValue(term: table)
                    for lane in 0..<7 { of.from[lane] = state.registers[rm].from[lane + 1] }
                    sized.append((position(of: inCallee ? callPlace : address), of, !(inCallee && walkedCall)))
                }
            }
        }
        // Any other word that computes from an address in the frame moves it (§3).
        if !isBlock {
            var sources = SDAddressFlow.computes(word)
            while sources != 0 {
                let term = state.registers[sources.trailingZeroBitCount].term
                if term == SCTerms.frame { state.low = State.below }
                if case .stack = terms[term] { state.low = State.below }
                sources &= sources - 1
            }
            // Every other word that writes a register out of a frame address without its number.
            switch effect.kind {
            case .load, .store, .update, .add, .move: break
            default:
                if effect.writes & 0x7fff_ffff != 0, (0..<31).contains(where: {
                    state.registers[$0].term == SCTerms.frame && SCOperands.reads(word, $0)
                }) { state.low = State.below }
            }
        }
        // A constant, which only the two rules above and that of `x21` ask for.
        if rd != 31 {
            if word & 0x7f80_0000 == 0x5280_0000 || word & 0x7f80_0000 == 0x1280_0000 {
                if word & 0xffff_ffe0 != 0xd280_0000 { give(rd, terms.number(.constant(UInt64(word)  >> 5))) }
            } else if word & 0x7f80_03e0 == 0x3200_03e0 {
                give(rd, terms.number(.constant(UInt64(word >> 10) | 1 << 32)))
            } else if word & 0x7f80_0000 == 0x7280_0000, case .constant(let value) = terms[general(rd)] {
                give(rd, terms.number(.constant(value &* 31 &+ UInt64(word >> 5))))
            }
        }

        if rd != 31 { patterns(word, state, &results) }

        if context != nil { contextWords(word, state, &results) }

        // A register of the load of which nothing else is known holds a word of it.
        if loadsWords {
            if notesKept, let rn = effect.rn.map(Int.init) {
                try noteBase(word, address, effect, state.registers[rn].term, &resolver)
            }
            for index in 0..<Int(effect.registerCount) {
                let register = effect.register(index)
                if register == 31 || results.values.contains(where: { $0.register == register }) { continue }
                if effect.registerCount == 2 && effect.register(1 - index) == register { continue }
                if Self.writesBase(instruction.word) && effect.rn.map(Int.init) == register { continue }
                give(register, terms.number(.word(at: address, index: index)))
            }
        }

        var written = effect.writes
        while written != 0 {
            state.registers[written.trailingZeroBitCount] = SCValue()
            written &= written - 1
        }
        if effect.writesSP { state.registers[31] = SCValue() }
        let silent = quiet.contains(address) || spared[address] != nil
        for result in results.values {
            let once = results.values.filter { $0.register == result.register }.count == 1
            let value = once ? result.value : SCValue()
            state.registers[result.register] = value
            if records, spared[address] != nil, case .stack = terms[value.term] { served.insert(address) }
            if case .stack(let offset) = terms[value.term], result.register < 31, result.register != 29, !silent {
                state.low = min(state.low, offset)
            }
        }
        if let signedWords { Self.apply(signedWords, effect, &state.signs!) }
        // §8.1: the context of the called function gives its parent only before x22 is written.
        if context != nil && effect.writes & (1 << 22) != 0 { forgetCalledContext(&state) }
    }

    /// The words whose result has a form of its own; `Rd` is not 31.
    @inline(never)
    private mutating func patterns(_ word: UInt32, _ state: State, _ results: inout Results) {
        let rd = Int(word & 31), rn = Int(word >> 5 & 31), rm = Int(word >> 16 & 31)
        func general(_ register: Int) -> Int32 { register == 31 ? 0 : asked(state.registers[register]).term }
        func add(_ register: Int, _ value: SCValue) {
            if value.term != 0 { results.add(register, value) }
        }
            // AND Xd, Xn, #~15 of the size word of a table with 15 added.
            if word & 0xffff_fc00 == 0x927c_ec00, case .plus(let inner, 15) = terms[general(rn)],
               !terms.isJoined(inner), case .load(let table, _, 64, _) = terms[inner] {
                // Keeps the sources of the table and of what is below it: each one lane further up.
                var size = SCValue(term: terms.number(.aligned(table)))
                for lane in 1..<7 { size.from[lane] = state.registers[rn].from[lane + 1] }
                add(rd, size)
            }
            // ADD Xd, Xn, Wm, SXTW.
            if word & 0xffe0_fc00 == 0x8b20_c000, rm != 31 {
                let base = state.registers[rn].term
                if case .half(let of) = terms[general(rm)], of == base, base != 0 {
                    add(rd, state.registers[rn].under(terms.number(.code(base))))
                }
            }
            // ADD Xd, Xn, Xm.
            if word & 0xffe0_fc00 == 0x8b00_0000 {
                let first = general(rn), second = general(rm)
                if case .offset(let of) = terms[first], of == second, second != 0 {
                    add(rd, state.registers[rm].under(terms.number(.code(second))))
                } else if case .offset(let of) = terms[second], of == first, first != 0 {
                    add(rd, state.registers[rn].under(terms.number(.code(first))))
                }
            }
            // AND Xd, Xn, Xm.
            if word & 0xffe0_fc00 == 0x8a00_0000 {
                let first = general(rn), second = general(rm)
                for (register, loaded, other) in [(rn, first, second), (rm, second, first)] {
                    if case .load(let base, _, 0, let at) = terms[loaded], !terms.isJoined(loaded), terms[other] == .mask {
                        add(rd, state.registers[register].replaced(terms.number(.isa(base, at: at))))
                        break
                    }
                }
            }
            // SXTW Xd, Wn.
            if word & 0xffff_fc00 == 0x9340_7c00, case .half(let of) = terms[general(rn)] {
                add(rd, state.registers[rn].replaced(terms.number(.offset(of))))
            }
            // MOVK Xd, #k, LSL #48.
            if word & 0xffe0_0000 == 0xf2e0_0000, general(rd) != 0 {
                add(rd, state.registers[rd].under(terms.number(.blend(general(rd), UInt64(word >> 5 & 0xffff)))))
            }
            // PAC, AUT and XPAC words.
            let operation = word >> 10 & 63
            if word >> 16 == 0xdac1 {
                if operation == 4 || operation == 5 || operation == 12 || operation == 13 { authenticates = true }
                if operation == 16 || operation == 17 { strips = true }
            }
            if word >> 16 == 0xdac1, operation <= 17, operation < 8 || rn == 31,
               terms.canBeSigned(general(rd)) {
                var value = state.registers[rd]
                value.marks[0] = 0
                if operation & 7 >= 4 && operation < 16 {
                    // A joined term as the modifier is nothing known.
                    var modifier = operation < 8 ? asked(state.registers[rn]).term : terms.number(.zero)
                    if terms.isJoined(modifier) { modifier = 0 }
                    value.marks[0] = markNumber(SCMark(key: UInt8(operation & 3), modifier: modifier))
                }
                results.add(rd, value)
            }
            }

    private func forgetCalledContext(_ state: inout State) {
        for register in 0..<31 where terms[state.registers[register].term] == .calledContext {
            state.registers[register] = SCValue()
        }
        state.slots.removeAll { terms[$0.value.term] == .calledContext }
    }

    /// §8.1: an `AUT` keeps an address of the context; any other word that computes from one leaves it without its
    /// number.
    private mutating func contextWords(_ word: UInt32, _ state: State, _ results: inout Results) {
        let rd = Int(word & 31)
        guard rd != 31, !results.values.contains(where: { $0.register == rd }) else { return }
        if word >> 16 == 0xdac1 {
            let operation = word >> 10 & 63
            let authenticates = operation < 16 && operation & 7 >= 4
            if authenticates && terms[state.registers[rd].term] == .signedContext {
                results.add(rd, SCValue(term: terms.number(.context(0))))
                return
            }
            guard terms.isContextAddress(state.registers[rd].term) else { return }
            if authenticates { results.add(rd, state.registers[rd]) }
            else { results.add(rd, SCValue(term: terms.number(.inContext))) }
            return
        }
        var sources = SDAddressFlow.computes(word)
        while sources != 0 {
            if terms.isContextAddress(state.registers[sources.trailingZeroBitCount].term) {
                results.add(rd, SCValue(term: terms.number(.inContext)))
                return
            }
            sources &= sources - 1
        }
    }

    /// §8.1, `contextKeepsTables`: what a load or a store does with the slots of the context.
    private mutating func contextMemory(_ effect: ARM64Effect, _ word: UInt32, _ address: UInt64,
                                        _ state: inout State, _ results: inout Results,
                                        _ resolver: inout SMResolver) throws {
        guard let rn = effect.rn.map(Int.init) else { return }
        let base = terms[state.registers[rn].term]
        let single = !effect.vector && effect.width == 8
        if effect.kind == .load {
            guard single, effect.registerCount <= 2, let displacement = effect.offset else { return }
            for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                if case .context(let from) = base {
                    let slot = from &+ Int64(displacement) &+ Int64(index * 8)
                    guard var value = state.context[slot] else { continue }
                    // It came by this load alone, however it came before it was stored (§8.1, *The row*).
                    value.kept = SIMD4<Int32>(reloads.adding(0, slot: slot, load: address, stores: []), 0, 0, 0)
                    try resolver.work.add(values: reloads.taken())
                    results.add(effect.register(index), value)
                } else if base == .calledContext, Int64(displacement) &+ Int64(index * 8) == 0 {
                    // On arm64e only the `AUT` behind the load gives the address.
                    let term = terms.number(arm64e ? .signedContext : .context(0))
                    results.add(effect.register(index), SCValue(term: term))
                }
            }
            return
        }
        // A context address that is stored: no slot is set there.
        if records && single {
            for index in 0..<Int(effect.registerCount) {
                let register = effect.register(index)
                if register != 31, register != 22, case .context(let offset) = terms[state.registers[register].term] {
                    context?.stored.insert(offset)
                }
            }
        }
        if effect.offset == nil && terms[state.registers[Int(word >> 16 & 31)].term] == .inContext {
            state.context = SCContextSlots()
        }
        switch base {
        case .inContext: state.context = SCContextSlots()
        case .context(let from):
            guard let displacement = effect.offset else { state.context = SCContextSlots(); return }
            let offset = from &+ Int64(displacement)
            state.context.remove(from: offset, bytes: Int(effect.size))
            guard effect.kind == .store, single else { return }
            for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                let value = state.registers[effect.register(index)]
                let slot = offset &+ Int64(index * 8)
                guard terms.isContextTable(value.term), context?.isBanned(slot) == false else { continue }
                state.context.set(value, at: slot)
                context?.kept = true
                if state.context.slots.count > SCContextReading.mostSlots { context?.limited = true }
                try resolver.work.add(values: state.context.slots.count)
            }
        default: break
        }
    }

    /// The symbol that the pointer slot at `address` binds.
    private mutating func bound(_ address: UInt64, _ resolver: inout SMResolver) throws -> String? {
        if let known = resolved[address] { return known }
        var symbol: String?
        do {
            if case .symbol(let name) = try resolver.resolve(address) { symbol = name }
        } catch is SMDeclined {}
        resolved[address] = .some(symbol)
        return symbol
    }

    private func witnessStart(_ address: UInt64) -> UInt64? {
        var low = 0, high = witnesses.count
        while low < high {
            let middle = (low + high) / 2
            if witnesses[middle].start <= address { low = middle + 1 } else { high = middle }
        }
        return low > 0 && address < witnesses[low - 1].end ? witnesses[low - 1].start : nil
    }

    /// The row of a load of an 8-byte general register.
    private mutating func loaded(_ source: SCValue, _ offset: Int64, at: UInt64,
                                 _ resolver: inout SMResolver) throws -> SCValue {
        var term = source.term
        if case .page(let value) = terms[term] { term = terms.number(.address(value)) }
        // §3, loads out of a result: as if nothing were known of the base, but for the function of a block.
        let block = if case .returned(let place, 0) = terms[term] { offset == 16 && blockCopies.contains(place) }
            else { false }
        if !block && terms.contains(term, { if case .returned = $0 { true } else if case .either = $0 { true }
                                            else { false } }) { return SCValue() }
        switch terms[term] {
        case .unknown, .block, .constant, .aligned, .context, .inContext, .calledContext, .signedContext:
            return SCValue()
        case .address(let value):
            if let symbol = try bound(value &+ UInt64(bitPattern: offset), &resolver) {
                return SCValue(term: terms.number(.imported(SMBytes(symbol))))
            }
            if let start = witnessStart(value) {
                let table = terms.number(.address(start))
                let from = Int64(bitPattern: value &- start) &+ offset
                return SCValue(term: terms.number(.load(base: table, set: 0, offset: from, at: at)))
            }
            return SCValue()
        case .imported(SMBytes("swift_isaMask")) where offset == 0:
            return SCValue(term: terms.number(.mask))
        case .plus(let inner, let constant):
            return source.replaced(terms.number(.load(base: inner, set: 0, offset: constant &+ offset, at: at)))
        default:
            return source.under(terms.number(.load(base: term, set: 0, offset: offset, at: at)))
        }
    }

    private mutating func memory(_ effect: ARM64Effect, _ word: UInt32, _ address: UInt64, _ state: inout State,
                                 _ results: inout Results, _ resolver: inout SMResolver) throws {
        let writes = effect.kind != .load
        guard let rn = effect.rn.map(Int.init) else { return }
        let unnumbered = state.registers[rn].term == SCTerms.frame
        let base = asked(state.registers[rn])
        let single = !effect.vector && effect.width == 8
        /// The base as the writeback of an address of the context moves it.
        var contextBase: SCValue?
        if context != nil {
            if terms.isContextAddress(state.registers[rn].term) { contextBase = state.registers[rn] }
            try contextMemory(effect, word, address, &state, &results, &resolver)
        }
        var stack: Int64?
        if case .stack(let value) = terms[base.term] { stack = value }
        var framed = stack != nil || rn == 29 || rn == 31
        if case .block = terms[base.term] { framed = true }
        // It stays when a later meet loses the address.
        if !writes && framed { framedLoads.insert(address) }

        let moved = SDAddressFlow.movedByRegister(effect, word) {
            if case .stack = terms[state.registers[$0].term] { true }
            else { state.registers[$0].term == SCTerms.frame }
        }
        if moved { state.low = State.below }
        // D §4.2: one that is stored in part lies below every slot, and one that is the base takes `low` down
        // by what the word reaches below it.
        if writes, !effect.vector, effect.width != 8 || effect.kind == .update,
           (0..<Int(effect.registerCount)).contains(where: {
               effect.register($0) != 31 && state.registers[effect.register($0)].term == SCTerms.frame
           }) || (0..<31).contains(where: {
               $0 != rn && state.registers[$0].term == SCTerms.frame && SCOperands.reads(word, $0)
           }) {
            state.low = State.below
        }
        if unnumbered {
            let step = Self.writesBase(word) ? Int64(effect.step ?? 0) : 0
            state.lower(min(Int64(effect.offset ?? 0), step, 0))
        }

        if case .block = terms[base.term] {
            // A block lies below every slot: a store at it changes none, and a load from it is unknown.
        } else if writes {
            if let stack, let displacement = effect.offset {
                let offset = stack &+ Int64(displacement)
                state.forget(from: offset, bytes: Int(effect.size))
                if effect.kind == .store, single {
                    for index in 0..<Int(effect.registerCount) {
                        let register = effect.register(index)
                        // A constant is no term of §3, so the slot holds nothing known and its reload is a word.
                        if register != 31 {
                            if case .constant = terms[state.registers[register].term] { continue }
                            state.keep(state.registers[register], at: offset &+ Int64(index * 8), store: address)
                        }
                    }
                }
            } else if rn == 29 || rn == 31 {
                state.forgetSlots()
            } else {
                // §8.1: a base or an offset register that holds an address of the frame forgets as always.
                var spills = Set<Int64>()
                if stack == nil && !unnumbered && !moved { spills = state.spilledTables(terms) }
                if !spills.isEmpty && !keepsStores { stored.insert(program.asked.running) }
                state.forgetSlotsAboveLow(keeping: keepsStores ? spills : [])
            }
        } else if let displacement = effect.offset, !effect.vector {
            if single, let stack {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    let offset = stack &+ Int64(displacement) &+ Int64(index * 8)
                    guard let slot = state.slot(offset) else { continue }
                    var value = slot.value
                    // Under `contextKeepsTables` the reloads of a value are those from the context.
                    if value.term == SCTerms.frame || context != nil { results.add(effect.register(index), value); continue }
                    value.kept[0] = reloads.adding(value.kept[0], slot: offset, load: address, stores: slot.stores)
                    try resolver.work.add(values: reloads.taken())
                    results.add(effect.register(index), value)
                }
            } else if single, effect.registerCount <= 2, base.term != 0 {
                for index in 0..<Int(effect.registerCount) where effect.register(index) != 31 {
                    let offset = Int64(displacement) &+ Int64(index * 8)
                    let value = try loaded(base, offset, at: address, &resolver)
                    if value.term != 0 { results.add(effect.register(index), value) }
                }
            } else if displacement == 0, base.term != 0, effect.firstRegister != 31,
                      // Out of a result nothing is known of the base.
                      !terms.contains(base.term, {
                          if case .returned = $0 { true } else if case .either = $0 { true } else { false }
                      }) {
                let first = Int(effect.firstRegister)
                // LDRSW and LDURSW, then the loads that do not extend the sign: not LDPSW, LDTRSW and LDAPURSW.
                if word & 0xff80_0000 == 0xb980_0000 || word & 0xff80_0000 == 0xb880_0000 && word & 0xc00 != 0x800 {
                    let term = terms.number(.offset(base.term))
                    if term != 0 { results.add(first, base.under(term)) }
                } else if effect.width == 4, word & 0xffe0_0c00 != 0xb880_0800, word & 0xffe0_0c00 != 0x9980_0000,
                          word & 0xfe40_0000 != 0x6840_0000 {
                    let term = terms.number(.half(base.term))
                    if term != 0 { results.add(first, base.under(term)) }
                }
            }
        }

        guard Self.writesBase(word) else { return }
        var value = SCValue()
        let overwritten = !writes && !effect.vector
            && (0..<Int(effect.registerCount)).contains { effect.register($0) == rn }
        if !overwritten, let change = effect.step {
            value = unnumbered ? SCValue(term: SCTerms.frame)
                : sum(contextBase ?? base, UInt64(bitPattern: Int64(change)))
        }
        results.add(rn, value)
    }

    /// A pre-index or post-index form.
    private static func writesBase(_ word: UInt32) -> Bool {
        switch word >> 27 & 7 {
        case 5: word >> 23 & 1 != 0
        case 7: word >> 24 & 1 == 0 && word >> 21 & 1 == 0 && word >> 10 & 1 != 0
        case 1: word >> 26 & 1 != 0 && word >> 23 & 1 != 0
        default: false
        }
    }

    // MARK: Calls

    /// Whether the flow goes through the function at `target` (D §4.3): it is short and the table does not list it.
    mutating func goesThrough(_ target: UInt64, _ resolver: inout SMResolver) throws -> Bool {
        guard let other = program.function(at: target), returned(target, 0, 0).listed != true else { return false }
        return try callee(other, &resolver).short != nil
    }

    /// The words of the functions that the flow of the function at `index` walks through (D §4.3).
    mutating func walkedFrom(_ index: Int, _ resolver: inout SMResolver) throws -> [Range<UInt64>] {
        var found = Set<Int>(), front = [index]
        for _ in 0..<4 {
            var next: [Int] = []
            for number in front {
                let body = program.body(number)
                try resolver.work.add(body.instructions.count)
                for instruction in body.instructions {
                    guard let effect = instruction.effect, let target = effect.target,
                          effect.kind == .call || effect.kind == .branch || effect.kind == .branchIf,
                          let other = program.function(at: target), !found.contains(other),
                          try goesThrough(target, &resolver)
                    else { continue }
                    found.insert(other)
                    next.append(other)
                }
            }
            front = next
        }
        return found.map { other in
            let body = program.body(other)
            return body.address(0)..<body.address(body.instructions.count)
        }
    }

    private mutating func callee(_ index: Int, _ resolver: inout SMResolver) throws -> Callee {
        if let known = callees[index] { return known }
        let body = program.body(index)
        try resolver.work.add(body.instructions.count)
        var short = !body.instructions.isEmpty && body.instructions.count <= 16
        var callCount = 0
        for (position, instruction) in body.instructions.enumerated() {
            let last = position == body.instructions.count - 1
            if instruction.isData { short = false; continue }
            guard let effect = instruction.effect else { short = false; continue }
            switch effect.kind {
            case .call, .callRegister: callCount += 1
            case .return: if !last { short = false }
            case .branch:
                if !last || effect.target.flatMap({ body.index(of: $0) }).map({ $0 != 0 }) ?? false { short = false }
            case .branchIf, .branchRegister, .trap: short = false
            default: break
            }
            if last, effect.kind != .return, effect.kind != .branch { short = false }
        }
        if body.instructions.last?.isData == true || callCount > 1 { short = false }
        let restores = short ? try SCRestores(program: program, stubs: stubs).registers(body, &resolver) : 0
        if short { notePairs(body, Self.branchTargets(body)) }
        let result = Callee(short: short ? body : nil, restores: restores)
        callees[index] = result
        return result
    }

    private mutating func notePairs(_ body: SDBody, _ targets: Set<Int>) {
        led[body.address(0)] = targets
        paired.merge(Self.pairedLoads(body, targets)) { _, new in new }
    }

    /// §3: the modify or the read accessor of a variable or a subscript, static or behind a dispatch thunk too,
    /// whose letters belong to nothing else. Linear in the symbol.
    static func isCoroutineAccessor(_ symbol: String) -> Bool {
        let bytes = Array(symbol.utf8)
        guard bytes.starts(with: "$s".utf8), !bytes.contains(UInt8(ascii: ".")) else { return false }
        var end = bytes.count
        if end >= 2 && bytes[end - 2] == UInt8(ascii: "T") && bytes[end - 1] == UInt8(ascii: "j") { end -= 2 }
        if end >= 1 && bytes[end - 1] == UInt8(ascii: "Z") { end -= 1 }
        guard end >= 4, ["vM", "vr", "iM", "ir"].contains(where: { bytes[(end - 2)..<end].elementsEqual($0.utf8) })
        else { return false }
        // No identifier: no number, every end of a run of digits included, counts up to the letters or behind.
        let digits = UInt8(ascii: "0")...UInt8(ascii: "9")
        var behind = end - 2
        while behind > 0 {
            guard digits.contains(bytes[behind - 1]) else { behind -= 1; continue }
            var at = behind, number = 0, power = 1
            while at > 0 && digits.contains(bytes[at - 1]) {
                at -= 1
                // A longer end of the run gives no smaller number, so one beyond the symbol stays beyond it.
                if number <= bytes.count {
                    number += Int(bytes[at] - digits.lowerBound) * power
                    if number >= end - behind && number <= bytes.count - behind { return false }
                    power = min(power * 10, bytes.count + 1)
                }
            }
            behind = at
        }
        // No run of substitutions: an `A` with only digits and lowercase letters between it and the letters.
        var at = end - 2
        while at > 0 && (digits.contains(bytes[at - 1]) || (UInt8(ascii: "a")...UInt8(ascii: "z")).contains(bytes[at - 1])) {
            at -= 1
        }
        return at == 0 || bytes[at - 1] != UInt8(ascii: "A")
    }

    /// Whether `target` is in the callee table, and the term that it leaves in x0 with x0 as it is.
    private mutating func returned(_ target: UInt64, _ x0: Int32, _ place: UInt64) -> (listed: Bool, value: SCValue) {
        func given(_ term: SCTerm, _ source: SCSource) -> (listed: Bool, value: SCValue) {
            var value = SCValue(term: terms.number(term))
            if value.term != 0 { value.from[0] = sourceNumber(source) }
            return (true, value)
        }
        if let symbol = stubs[target] {
            switch symbol {
            case "swift_allocObject", "swift_initStackObject":
                // An address of class metadata is `metadata(T)` from the start.
                if case .metadata(let type) = terms[x0], isClass(type) {
                    return (true, SCValue(term: terms.number(.object(type))))
                }
                return (true, SCValue())
            case "swift_getObjectType", "swift_getAssociatedTypeWitness", "swift_getTupleTypeMetadata",
                 "swift_getTupleTypeMetadata2", "swift_getTupleTypeMetadata3", "swift_getFunctionTypeMetadata",
                 "swift_getFunctionTypeMetadata0", "swift_getFunctionTypeMetadata1",
                 "swift_getFunctionTypeMetadata2", "swift_getFunctionTypeMetadata3", "swift_getMetatypeMetadata",
                 "swift_getExistentialMetatypeMetadata", "swift_getExistentialTypeMetadata",
                 "swift_getGenericMetadata", "swift_getSingletonMetadata", "swift_checkMetadataState",
                 "swift_getDynamicType", "swift_getForeignTypeMetadata", "swift_getOpaqueTypeMetadata",
                 "swift_getOpaqueTypeMetadata2", "swift_getTypeByMangledNameInContext",
                 "swift_getTypeByMangledNameInContext2",
                 "swift_getTypeByMangledNameInContextInMetadataState2":
                return given(.metadata(.unnamed), .symbol(SMBytes(symbol), at: place))
            case "swift_getWitnessTable", "swift_getAssociatedConformanceWitness":
                return given(.witness, .symbol(SMBytes(symbol), at: place))
            default:
                if symbol.utf8.starts(with: "$s".utf8), symbol.utf8.suffix(2).elementsEqual("Ma".utf8) {
                    return given(.metadata(.symbol(SMBytes(symbol))), .symbol(SMBytes(symbol), at: place))
                }
                // §3: what a coroutine accessor returns ends the access that it began.
                if resumes.contains(target) {
                    return (true, SCValue(term: terms.number(.resume(SMBytes(symbol)))))
                }
                return (false, SCValue())
            }
        }
        if helpers.contains(target) { return given(.metadata(.unnamed), .function(target, at: place)) }
        if let type = accessors[target] {
            if let type { return given(.metadata(type), .function(target, at: place)) }
            return (true, SCValue())
        }
        return (false, SCValue())
    }

    /// §3, results of calls: what the `BL` at `callPlace` leaves in x0 and x1.
    private mutating func results(_ target: UInt64, _ index: Int?, _ state: inout State,
                                  _ resolver: inout SMResolver) throws {
        let function = stubs[target] == nil && index.map { program.starts[$0] == target } == true
        let copy = stubs[target] == "_Block_copy"
        guard function || copy else { return }
        let place = callPlace
        if !graph.isOnce(place) {
            // x0 holds what the table of the callees says of this call, which is no older result.
            try forget(&state, &resolver) { if case .returned(place, _) = $0 { true } else { false } }
        }
        if state.registers[0].term == 0 { state.registers[0] = SCValue(term: terms.number(.returned(at: place, index: 0))) }
        if function {
            state.registers[1] = SCValue(term: terms.number(.returned(at: place, index: 1)))
            returnedTargets[place] = target
        } else {
            blockCopies.insert(place)
        }
    }

    /// Whether a term of the value is built on a load word of these functions, or on a select by a word of them.
    private func isFromWalk(_ value: SCValue, _ words: ArraySlice<Range<UInt64>>) -> Bool {
        func within(_ address: UInt64) -> Bool { words.contains { $0.contains(address) } }
        let sets = terms.addressSets
        func built(_ term: Int32) -> Bool {
            terms.contains(term) {
                switch $0 {
                case .load(_, let set, _, let at): set == 0 ? within(at) : sets[Int(set)].contains(where: within)
                case .word(let at, _), .isa(_, let at): within(at)
                case .either(let flags, _, _, _): within(flags)
                default: false
                }
            }
        }
        if built(value.term) { return true }
        return (0..<8).contains { value.marks[$0] != 0 && built(marks[Int(value.marks[$0])].modifier) }
    }

    /// `word` is the call or the branch, `linked` when it is no `B`, and `chain` the `BL`s that lead to it.
    private mutating func call(_ target: UInt64?, symbol: String?, depth: Int, word: UInt64, linked: Bool,
                               chain: [UInt64],
                               _ state: inout State, _ resolver: inout SMResolver) throws {
        // §8.1, `contextKeepsTables`: what a `BL` or `BLR` is handed, and it leaves x22 what it was.
        if records && context != nil && linked {
            let handed = handedContext(state)
            context?.handed.formUnion(handed)
        }
        if context != nil { kept.push(state.registers[22]) }
        defer { if context != nil { state.registers[22] = kept.pop() } }
        // The stack probe keeps everything but these registers.
        if symbol == "__chkstk_darwin" {
            for register in [9, 16, 17, 30] { state.registers[register] = SCValue() }
            state.signs?.drop(1 << 9 | 1 << 16 | 1 << 17 | 1 << 30)
            return
        }
        let index = target.flatMap { program.function(at: $0) }
        var place = word
        if !chain.isEmpty { place = walkedPlace(chain, word) }
        let row = target.map { returned($0, asked(state.registers[0]).term, place) }
        var known: Callee?
        if let index { known = try callee(index, &resolver) }
        if row?.listed != true, depth < 4, let body = known?.short {
            try walkThrough(body, restores: known?.restores ?? 0, depth: depth, word: word, linked: linked,
                            chain: chain, &state, &resolver)
        } else {
            try lose(target, index, row?.value, depth: depth, &state, &resolver)
        }
    }

    @inline(never)
    private mutating func walkedPlace(_ chain: [UInt64], _ word: UInt64) -> UInt64 {
        let number = walkedPlaces[chain + [word]] ?? UInt64(walkedPlaces.count)
        walkedPlaces[chain + [word]] = number
        return 1 << 63 | number
    }

    /// The walk of a callee, which can call this again: it holds as little as it can.
    private mutating func walkThrough(_ body: SDBody, restores: UInt32, depth: Int, word: UInt64, linked: Bool,
                                      chain: [UInt64], _ state: inout State, _ resolver: inout SMResolver) throws {
        let leads = try calleeLeads(body, &resolver)
        let outer = inCallee
        if !outer { walkedCall = false; walked = [] }
        // The words of this function and of those that its walk goes through.
        let since = walked.count
        walked.append(body.address(0)..<body.address(body.instructions.count))
        let held = restores == 0 ? [] : restorable(state)
        let heldSigns = restores == 0 ? nil : state.signs
        inCallee = true
        defer { inCallee = outer }
        let next = linked ? chain + [word] : chain
        for position in body.instructions.indices {
            guard let call = try calleeWord(body, position, leads.contains(position), &state, &resolver) else {
                continue
            }
            // A `B` on the way is no `BL`.
            try self.call(call.target, symbol: call.symbol, depth: depth + 1, word: body.address(position),
                          linked: call.linked, chain: next, &state, &resolver)
        }
        restore(restores, held, walked[since...], &state)
        // §8.2: the bits of x19 to x29 are what they were, whatever their terms were built on.
        if let heldSigns { state.signs?.restore(restores & 0x3ff8_0000, from: heldSigns) }
    }

    /// Where the callee's instruction blocks begin, for the selects of §3; notes its block words.
    @inline(never)
    private mutating func calleeLeads(_ body: SDBody, _ resolver: inout SMResolver) throws -> Set<Int> {
        try resolver.work.add(body.instructions.count)
        let straight = [Bool](repeating: false, count: body.instructions.count)
        for position in body.instructions.indices where SCStack.isBlockWord(body, position, straight) {
            blockWords.insert(body.address(position))
        }
        var leads: Set<Int> = [0]
        for (position, instruction) in body.instructions.enumerated() {
            guard let effect = instruction.effect, !instruction.isData else { leads.insert(position + 1); continue }
            switch effect.kind {
            case .branch, .branchIf, .branchRegister, .return, .trap:
                leads.insert(position + 1)
                if let at = effect.target.flatMap({ body.index(of: $0) }) { leads.insert(at) }
            default: break
            }
        }
        return leads
    }

    /// The flow over one word of a callee, and what it calls or branches to there.
    @inline(never)
    private mutating func calleeWord(_ body: SDBody, _ position: Int, _ leads: Bool, _ state: inout State,
                                     _ resolver: inout SMResolver)
        throws -> (target: UInt64?, symbol: String?, linked: Bool)? {
        let instruction = body.instructions[position]
        let symbol = imported(instruction, &state)
        if records { uses(instruction, symbol, self.position(of: callPlace), &state) }
        // The words of the callee have blocks of their own, for the selects of §3.
        if leads { flagPlace = nil }
        try step(instruction, body.address(position), &state, &resolver)
        guard let effect = instruction.effect else { return nil }
        if effect.kind == .call || effect.kind == .callRegister { walkedCall = true; flagPlace = nil }
        else if SCStack.writesFlags(instruction.word) { flagPlace = body.address(position) }
        guard effect.kind == .call || effect.kind == .callRegister || effect.kind == .branch else { return nil }
        return (effect.target, symbol, effect.kind != .branch)
    }

    @inline(never)
    private func restorable(_ state: State) -> [SCValue] { (19...29).map { state.registers[$0] } }

    /// §3: what the callee restores holds what it held, after all that the walk made unknown.
    @inline(never)
    private mutating func restore(_ restores: UInt32, _ held: [SCValue], _ walked: ArraySlice<Range<UInt64>>,
                                  _ state: inout State) {
        for register in 19...29 where restores & (1 << UInt32(register)) != 0 {
            let value = held[register - 19]
            if !isFromWalk(value, walked) { state.registers[register] = value }
        }
    }

    /// A call that the flow does not walk through.
    @inline(never)
    private mutating func lose(_ target: UInt64?, _ index: Int?, _ value: SCValue?, depth: Int,
                               _ state: inout State, _ resolver: inout SMResolver) throws {
            let passed = state.registers
            for register in 0...18 { state.registers[register] = SCValue() }
            state.registers[30] = SCValue()
            state.signs?.drop(0x4007_ffff)
            let loss = try index.map { try program.losses($0, &resolver.work) }
            if loss?.throughFrame == true { state.low = State.below }  // the frame lies below x29 and above it
            // A call that loses every slot spares no table.
            var spills = Set<Int64>()
            if loss.map({ !$0.throughFrame && !$0.frame }) ?? true {
                // §8.1, `calleeKeepsSpills`: but for those whose bytes this call is handed.
                for offset in state.spilledTables(terms) where !State.isHanded(offset, passed, terms) {
                    spills.insert(offset)
                }
            }
            if !spills.isEmpty && !keepsSpills { spilled.insert(program.asked.running) }
            state.forgetSlotsAboveLow(keeping: keepsSpills ? spills : [])
            if let loss {
                // x21 and x22 have their own rules, below, unless a word of the callee is refused.
                var lost = loss.refused ? loss.registers : loss.registers & ~(1 << 21 | 1 << 22)
                state.signs?.drop(lost)
                while lost != 0 {
                    state.registers[lost.trailingZeroBitCount] = SCValue()
                    lost &= lost - 1
                }
                if loss.frame { state.forgetSlots() }
            }
            if let value { state.registers[0] = value }
            if depth == 0, !inCallee, let target { try results(target, index, &state, &resolver) }
            switch terms[state.registers[21].term] {
            case .zero, .constant: state.registers[21] = SCValue()
            default: break
            }
            if state.signs?.stamps[21].kind == .number { state.signs?.stamps[21] = .none }
            if isAsync { state.registers[22] = SCValue(); state.signs?.drop(1 << 22) }
        }
}
